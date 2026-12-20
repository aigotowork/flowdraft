"""LAN-accessible FastAPI + Uvicorn HTTP server (0.0.0.0 / 127.0.0.1, zero auth) for Web Studio & Agent API."""

from __future__ import annotations

from contextlib import asynccontextmanager
import inspect
import json
import mimetypes
import os
import socket
import threading
import time
from pathlib import Path
from typing import Any, AsyncIterator, Iterator, Optional
from urllib.parse import unquote

import uvicorn
from fastapi import Body, FastAPI, Header, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import __version__
from .config import resolve_effective_config
from .contracts import AgentChatRequest
from .domain import TERMINAL_JOB_STATUSES
from .errors import ErrorPayload, error_payload
from .intelligence import IntelligenceProviderFactory
from .job_runner import JobExecutor, get_default_job_executor, set_default_job_executor
from .mcp_server import create_mcp_server
from .operations import CATALOG, OPERATIONS, JsonValueEncoder, Operation, Workbench
from .paths import WorkspacePaths
from .ports import IntelligenceError, ProviderError
from .providers import ImageProviderFactory
from .repository import SqliteWorkspaceRepository
from .serialization import to_plain

DEFAULT_PUBLIC_HOST = "127.0.0.1"
DEFAULT_MAX_UPLOAD_MB = 25.0


class CatalogOperationSpec(BaseModel):
    """Operation metadata entry returned in GET /api/catalog."""

    model_config = ConfigDict(populate_by_name=True)

    name: str
    summary: str
    schema_: dict[str, Any] = Field(alias="schema")
    example: dict[str, Any] = Field(default_factory=dict)


class CatalogResponse(BaseModel):
    """Typed response contract for GET /api/catalog."""

    version: str
    provider: str
    model: str
    intelligence: str
    intelligence_model: str
    openapi_url: str | None = None
    mcp_url: str
    operations: dict[str, CatalogOperationSpec]


class UploadResponse(BaseModel):
    """Typed response contract for POST /api/upload (imported Artboard)."""

    id: str
    project_id: str
    parent_id: str | None = None
    job_id: str | None = None
    kind: str
    name: str
    status: str
    image_path: str | None = None
    source_url: str | None = None
    width: int
    height: int
    aspect_ratio: str
    canvas_bg: str | None = None
    prompt: str
    x: float
    y: float
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: str
    semantic: dict[str, Any] | None = None
    page_id: str | None = None
    style_id: str | None = None


def _max_upload_bytes() -> int:
    effective, _, _ = resolve_effective_config()
    return int(float(effective.workspace.max_upload_mb) * 1024 * 1024)


def _static_root() -> Path:
    return Path(__file__).with_name("static").resolve()


def _json_response(data: Any, status_code: int = 200) -> Response:
    body = json.dumps(data, cls=JsonValueEncoder, ensure_ascii=False).encode("utf-8")
    return Response(
        content=body,
        status_code=status_code,
        media_type="application/json; charset=utf-8",
        headers={"Cache-Control": "no-store"},
    )


def _operation_from_request(request: Request) -> str | None:
    path = request.url.path
    if not path.startswith("/api/"):
        return None
    op = unquote(path.removeprefix("/api/"))
    if op == "agent.stream":
        return "agent.chat"
    return op or None


def _request_validation_payload(exc: RequestValidationError, operation: str | None) -> ErrorPayload:
    errs = list(exc.errors())
    target = f" {operation}" if operation else ""
    if errs:
        first = errs[0]
        loc_parts = [str(p) for p in first.get("loc", ()) if p != "body"]
        loc = ".".join(loc_parts) or "(root)"
        msg = first.get("msg", "参数不合法")
        hint = f"字段 `{loc}` 不合法：{msg}；运行 flowdraft schema{target} 查看完整参数契约"
    else:
        hint = f"运行 flowdraft schema{target} 查看完整参数契约"
    details = [{k: str(v) for k, v in err.items() if k in {"loc", "msg", "type"}} for err in errs]
    return ErrorPayload("validation_error", "参数校验失败", 422, hint, details)


def _payload_too_large_response(limit: int) -> Response:
    return _json_response(
        {
            "error": "payload_too_large",
            "message": f"上传体积超过上限 {limit // (1024 * 1024)} MB",
            "hint": "压缩图片，或调高环境变量 FLOWDRAFT_MAX_UPLOAD_MB",
        },
        status_code=413,
    )


def _make_operation_endpoint(op: Operation) -> Any:
    all_optional = all(not field.is_required() for field in op.model.model_fields.values())

    def endpoint(body: Any = None) -> Response:
        payload = body.model_dump(by_alias=True) if body is not None else {}
        if op.name == "config.update":
            for section, keys in (("provider", ("api_key_file", "base_url")), ("intelligence", ("base_url",))):
                if any(k in (payload.get(section) or {}) for k in keys):
                    raise ValueError("网关和密钥文件只能由主机上的 config.toml 或环境变量设置")
        repo = SqliteWorkspaceRepository()
        try:
            wb = Workbench(repo, ImageProviderFactory())
            result = wb.invoke(op.name, payload)
            return _json_response(result, 200)
        finally:
            repo.close()

    annotation = Optional[op.model] if all_optional else op.model
    default = Body(default=None) if all_optional else Body(...)
    endpoint.__name__ = f"op_{op.name.replace('.', '_')}"
    endpoint.__qualname__ = endpoint.__name__
    endpoint.__doc__ = op.summary
    endpoint.__annotations__ = {"body": annotation, "return": Response}
    endpoint.__signature__ = inspect.Signature(  # type: ignore[attr-defined]
        parameters=[
            inspect.Parameter(
                "body",
                inspect.Parameter.POSITIONAL_OR_KEYWORD,
                default=default,
                annotation=annotation,
            )
        ],
        return_annotation=Response,
    )
    return endpoint


def _sse_frame(event_type: str, payload: Any) -> bytes:
    data = json.dumps(payload, cls=JsonValueEncoder, ensure_ascii=False)
    return f"event: {event_type}\ndata: {data}\n\n".encode("utf-8")


@asynccontextmanager
async def _app_lifespan(app: FastAPI) -> AsyncIterator[None]:
    executor = JobExecutor()
    app.state.job_executor = executor
    set_default_job_executor(executor)
    try:
        executor.recover_stale_jobs()
    except Exception:
        pass
    mcp_server = getattr(app.state, "mcp_server", None)
    try:
        if mcp_server is not None:
            async with mcp_server.session_manager.run():
                yield
        else:
            yield
    finally:
        executor.shutdown(wait=True)
        set_default_job_executor(None)


def create_app() -> FastAPI:
    """Create a side-effect-free FastAPI application for FlowDraft Studio & OpenAPI codegen."""
    app = FastAPI(title="FlowDraft Studio", version=__version__, lifespan=_app_lifespan)
    # ---- Global exception handlers (unified errors.error_payload JSON contract) ----

    @app.exception_handler(RequestValidationError)
    async def handle_request_validation(request: Request, exc: RequestValidationError) -> Response:
        payload = _request_validation_payload(exc, _operation_from_request(request))
        return _json_response(payload.to_dict(), payload.status)

    @app.exception_handler(ValidationError)
    async def handle_pydantic_validation(request: Request, exc: ValidationError) -> Response:
        payload = error_payload(exc, _operation_from_request(request))
        return _json_response(payload.to_dict(), payload.status)

    for domain_exc in (KeyError, ValueError, ProviderError, IntelligenceError):
        @app.exception_handler(domain_exc)
        async def handle_domain_exception(request: Request, exc: Exception) -> Response:
            payload = error_payload(exc, _operation_from_request(request))
            return _json_response(payload.to_dict(), payload.status)

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(request: Request, exc: StarletteHTTPException) -> Response:
        code = "not_found" if exc.status_code == 404 else f"http_{exc.status_code}"
        detail = exc.detail if isinstance(exc.detail, str) else str(exc.detail)
        return _json_response(
            {"error": code, "message": detail, "hint": "可访问 /api/catalog 或 /openapi.json 查看接口契约"},
            exc.status_code,
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_exception(request: Request, exc: Exception) -> Response:
        payload = error_payload(exc, _operation_from_request(request))
        return _json_response(payload.to_dict(), payload.status)

    # ---- Metadata & special API routes ----

    @app.get(
        "/api/catalog",
        tags=["meta"],
        summary="返回服务版本、模型配置与操作目录",
        response_model=CatalogResponse,
    )
    def get_catalog() -> Response:
        try:
            intel = IntelligenceProviderFactory().create()
            intel_name, intel_model = intel.name, intel.model
        except Exception:
            intel_name, intel_model = "mock", "offline"
        effective_cfg, _, _ = resolve_effective_config()
        payload = CatalogResponse(
            version=__version__,
            provider=effective_cfg.provider.name,
            model=effective_cfg.provider.model,
            intelligence=intel_name,
            intelligence_model=intel_model,
            openapi_url=app.openapi_url,
            mcp_url="/mcp",
            operations={
                name: CatalogOperationSpec.model_validate(spec.describe())
                for name, spec in CATALOG.items()
            },
        )
        return _json_response(payload.model_dump(mode="json", by_alias=True))

    @app.post(
        "/api/upload",
        tags=["files"],
        summary="流式上传参考图片到项目画布",
        response_model=UploadResponse,
    )
    async def post_upload(
        request: Request,
        project: str = "",
        filename: str = "upload.png",
        x_filename: str | None = Header(default=None, alias="X-Filename"),
    ) -> Response:
        limit = _max_upload_bytes()
        content_length = request.headers.get("content-length")
        if content_length is not None:
            try:
                declared = int(content_length)
            except ValueError:
                return _json_response(
                    {"error": "bad_request", "message": "非法的 Content-Length", "hint": "请发送合法的 Content-Length 头"},
                    400,
                )
            if declared > limit:
                return _payload_too_large_response(limit)

        buf = bytearray()
        async for chunk in request.stream():
            buf.extend(chunk)
            if len(buf) > limit:
                return _payload_too_large_response(limit)

        resolved_name = unquote(x_filename or filename or "upload.png")
        if not project or not buf:
            return _json_response({"error": "bad_request", "message": "需要 project 参数和图片数据"}, 400)

        def _import() -> Any:
            repo = SqliteWorkspaceRepository()
            try:
                wb = Workbench(repo, ImageProviderFactory())
                return wb.studio.import_uploaded_bytes(project, resolved_name, bytes(buf))
            finally:
                repo.close()

        board = await run_in_threadpool(_import)
        payload = UploadResponse.model_validate(to_plain(board))
        return _json_response(payload.model_dump(mode="json"), 200)

    @app.post("/api/agent.stream", tags=["agent"], summary="Design Copilot 流式 SSE 对话")
    def post_agent_stream(body: AgentChatRequest) -> StreamingResponse:
        def event_generator() -> Iterator[bytes]:
            repo = SqliteWorkspaceRepository()
            try:
                wb = Workbench(repo, ImageProviderFactory())
                for event in wb.copilot.chat_stream(
                    body.message,
                    session_id=body.session,
                    project_id=body.project,
                    selected_artboards=list(body.selected_artboards),
                    stage=body.stage,
                    max_turns=body.max_turns,
                ):
                    data = json.dumps(event, cls=JsonValueEncoder, ensure_ascii=False)
                    yield f"event: {event['type']}\ndata: {data}\n\n".encode("utf-8")
            except Exception as exc:
                err_payload = json.dumps({"type": "error", "message": str(exc)}, ensure_ascii=False)
                yield f"event: error\ndata: {err_payload}\n\n".encode("utf-8")
            finally:
                repo.close()

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream; charset=utf-8",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.get("/api/jobs/{job_id}/stream", tags=["job"], summary="订阅异步生成任务的实时 SSE 进度流")
    def stream_job_events(job_id: str) -> StreamingResponse:
        repo = SqliteWorkspaceRepository()
        try:
            job = repo.get_job(job_id)
        finally:
            repo.close()

        executor: JobExecutor = getattr(app.state, "job_executor", None) or get_default_job_executor()
        terminal_events = {f"job.{status.value}" for status in TERMINAL_JOB_STATUSES}

        def event_generator() -> Iterator[bytes]:
            yield _sse_frame("job.snapshot", {"type": "job.snapshot", "job": job})
            if job.status in TERMINAL_JOB_STATUSES:
                yield _sse_frame(f"job.{job.status.value}", {"type": f"job.{job.status.value}", "job": job})
                return
            for ev in executor.bus.subscribe(job_id, replay=True, heartbeat_interval=15.0):
                yield _sse_frame(ev.type, ev.to_payload())
                if ev.type in terminal_events:
                    break

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream; charset=utf-8",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    # ---- Dynamically registered typed operation routes (single source: registry.OPERATIONS) ----

    for op in OPERATIONS:
        app.add_api_route(
            f"/api/{op.name}",
            _make_operation_endpoint(op),
            methods=["POST"],
            operation_id=op.name,
            summary=op.summary,
            tags=[op.name.split(".", 1)[0]],
        )

    @app.api_route("/api/{path:path}", methods=["GET", "POST"], include_in_schema=False)
    def unknown_api_route(path: str) -> Response:
        return _json_response(
            {"error": "not_found", "message": f"未知路径 /api/{path}", "hint": "可访问 /api/catalog 或 /openapi.json"},
            404,
        )

    # ---- File & export routes ----

    @app.get("/files/artboard/{artboard_id}", tags=["files"], summary="读取画板图片文件")
    def get_artboard_image(artboard_id: str) -> Response:
        repo = SqliteWorkspaceRepository()
        try:
            board = repo.get_artboard(artboard_id)
            if not board.image_path or not Path(board.image_path).is_file():
                return _json_response({"error": "not_found", "message": "图片文件不存在"}, 404)
            file_path = Path(board.image_path)
            mime = mimetypes.guess_type(file_path.name)[0] or "image/png"
            return FileResponse(file_path, media_type=mime, headers={"Cache-Control": "no-cache"})
        finally:
            repo.close()

    @app.get("/files/block/{block_id}", tags=["files"], summary="读取业务块局部高清真源图")
    def get_block_image(block_id: str) -> Response:
        repo = SqliteWorkspaceRepository()
        try:
            blk = repo.get_design_block(block_id)
            chosen: str | None = blk.crop_image_path
            if (not chosen or not Path(chosen).is_file()) and blk.reference_artboard_id:
                try:
                    chosen = repo.get_artboard(blk.reference_artboard_id).image_path
                except KeyError:
                    chosen = None
            if not chosen or not Path(chosen).is_file():
                return _json_response({"error": "not_found", "message": "业务块图片不存在"}, 404)
            return FileResponse(Path(chosen), media_type="image/png", headers={"Cache-Control": "no-cache"})
        finally:
            repo.close()

    @app.get("/files/asset/{asset_id}", tags=["files"], summary="读取素材图片文件")
    def get_asset_image(asset_id: str, transparent: str = "1") -> Response:
        want_transparent = transparent != "0"
        repo = SqliteWorkspaceRepository()
        try:
            asset = repo.get_asset(asset_id)
            chosen = (
                asset.transparent_path
                if (want_transparent and asset.transparent_path and Path(asset.transparent_path).is_file())
                else asset.raw_path
            )
            file_path = Path(chosen)
            if not file_path.is_file():
                return _json_response({"error": "not_found", "message": "素材文件不存在"}, 404)
            return FileResponse(file_path, media_type="image/png", headers={"Cache-Control": "no-cache"})
        finally:
            repo.close()

    @app.get("/files/export/{path:path}", tags=["files"], summary="下载或预览导出交付文件")
    def get_export_file(path: str) -> Response:
        raw_parts = [p for p in path.split("/") if p]
        parts = [unquote(p) for p in raw_parts]
        if len(parts) != 2 or any(p in {".", ".."} or "/" in p or "\\" in p for p in parts):
            return _json_response({"error": "bad_path", "message": "非法的导出路径"}, 400)
        export_id, fname = parts
        exports_root = (WorkspacePaths.resolve().output / "exports").resolve()
        target = (exports_root / export_id / fname).resolve()
        if exports_root not in target.parents:
            return _json_response({"error": "bad_path", "message": "非法的导出路径"}, 400)
        if not target.is_file():
            return _json_response({"error": "not_found", "message": "导出文件不存在"}, 404)
        mime = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        headers = {"Cache-Control": "no-cache"}
        if fname.endswith(".zip"):
            headers["Content-Disposition"] = f'attachment; filename="{target.name}"'
        return FileResponse(target, media_type=mime, headers=headers)

    @app.get("/favicon.ico", include_in_schema=False)
    def get_favicon() -> Response:
        favicon = _static_root() / "favicon.svg"
        if favicon.is_file():
            return FileResponse(favicon, media_type="image/svg+xml", headers={"Cache-Control": "no-cache"})
        return Response(status_code=204)

    # ---- Streamable HTTP MCP endpoint (/mcp, co-hosted on the same port) ----

    mcp_server = create_mcp_server()
    mcp_app = mcp_server.streamable_http_app(streamable_http_path="/mcp", host="0.0.0.0")
    app.state.mcp_server = mcp_server
    app.router.routes.extend(mcp_app.routes)

    # ---- Static frontend & SPA fallback ----

    @app.get("/{full_path:path}", include_in_schema=False)
    def get_static(full_path: str) -> Response:
        static_root = _static_root()
        rel = "index.html" if full_path in {"", "/"} else full_path.lstrip("/")
        target = (static_root / rel).resolve()
        if static_root not in target.parents:
            return _json_response({"error": "not_found", "message": "资源不存在"}, 404)
        if target.is_file():
            mime = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
            return FileResponse(target, media_type=mime, headers={"Cache-Control": "no-cache"})
        # SPA client-side route fallback (never fallback for missing file extensions or reserved prefixes)
        if not rel.startswith(("api/", "files/", "mcp/")) and rel != "mcp" and "." not in Path(rel).name:
            index_html = static_root / "index.html"
            if index_html.is_file():
                return FileResponse(index_html, media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-cache"})
        return _json_response({"error": "not_found", "message": "资源不存在"}, 404)

    return app


class RunningServer:
    """Background Uvicorn server context manager binding an ephemeral port for tests."""

    def __init__(self, app: FastAPI | None = None, *, host: str = "127.0.0.1", port: int = 0) -> None:
        self.app = app or create_app()
        self.host = host
        self.port = port
        self._sock: socket.socket | None = None
        self._server: uvicorn.Server | None = None
        self._thread: threading.Thread | None = None

    @property
    def base_url(self) -> str:
        return f"http://{self.host}:{self.port}"

    def __enter__(self) -> RunningServer:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((self.host, self.port))
        sock.listen(128)
        self.port = sock.getsockname()[1]
        self._sock = sock

        config = uvicorn.Config(
            self.app,
            host=self.host,
            port=self.port,
            log_level="warning",
            access_log=False,
        )
        server = uvicorn.Server(config)
        server.install_signal_handlers = lambda: None  # type: ignore[method-assign]
        self._server = server

        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        self._thread = thread

        deadline = time.monotonic() + 10.0
        while not server.started:
            if not thread.is_alive():
                raise RuntimeError("Uvicorn server exited before starting")
            if time.monotonic() > deadline:
                raise TimeoutError("Timed out waiting for Uvicorn server to start")
            time.sleep(0.01)
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if self._server is not None:
            self._server.should_exit = True
        if self._thread is not None:
            self._thread.join(timeout=5.0)
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass


def serve_studio(host: str = "0.0.0.0", port: int = 8767) -> None:
    public_host = os.environ.get("FLOWDRAFT_PUBLIC_HOST") or DEFAULT_PUBLIC_HOST
    print(
        f"FlowDraft Studio v{__version__} running at http://{public_host}:{port} (bound {host}:{port}, no auth)",
        flush=True,
    )
    http_log = os.environ.get("FLOWDRAFT_HTTP_LOG") == "true"
    uvicorn.run(
        create_app(),
        host=host,
        port=port,
        log_level="info" if http_log else "warning",
        access_log=http_log,
    )
