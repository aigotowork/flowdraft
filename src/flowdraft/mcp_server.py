"""Official MCP 2.x Server for FlowDraft (derived from registry.OPERATIONS + InspectService).

Exposes all core Workbench operations and the 7 multimodal `inspect.*` tools over `stdio` or
`streamable-http` using the official `mcp.server.mcpserver.MCPServer` SDK.
"""

from __future__ import annotations

import inspect
import json
import os
import sys
import time
from contextlib import AbstractContextManager, contextmanager
from typing import Annotated, Any, Callable, Iterator, Literal

import anyio
from mcp.server.mcpserver import Context, Image, MCPServer
from mcp.types import CallToolResult, TextContent, ToolAnnotations
from pydantic import BaseModel, Field
from pydantic_core import PydanticUndefined

from . import __version__
from .errors import error_payload
from .inspect_service import INSPECT_SPECS, InspectService, InspectToolSpec
from .operations import Workbench
from .providers import ImageProviderFactory
from .registry import OPERATIONS, Operation, to_tool_name
from .repository import SqliteWorkspaceRepository
from .serialization import compact_tool_result, json_default

_PROGRESS_INTERVAL_S: float = 5.0

MCP_INSTRUCTIONS = (
    "FlowDraft Visual Design Compiler & Clickable Prototype Studio MCP Server. "
    "Tool names use double underscores (`ai__plan_product` == `ai.plan_product`). "
    "Start with `inspect__workspace` or `project__summary` to inspect readiness gates (G1–G5) "
    "and follow `next_recommended_steps`. Use `inspect__artboard(include_image=true)` to visually "
    "inspect rendered screens (set `with_grid=true` for 10% coordinate ruler alignment)."
)


@contextmanager
def _default_workbench_scope() -> Iterator[Workbench]:
    repo = SqliteWorkspaceRepository()
    try:
        yield Workbench(repo, ImageProviderFactory())
    finally:
        repo.close()


def _make_workbench_scope(
    workbench: Workbench | None,
) -> Callable[[], AbstractContextManager[Workbench]]:
    if workbench is None:
        return _default_workbench_scope

    @contextmanager
    def _bound_scope() -> Iterator[Workbench]:
        yield workbench

    return _bound_scope


def _extract_job_id(exc: BaseException, context: dict[str, Any] | None = None) -> str | None:
    seen: set[int] = set()
    cur: BaseException | None = exc
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        jid = getattr(cur, "job_id", None)
        if isinstance(jid, str) and jid.strip():
            return jid.strip()
        cur = cur.__cause__ or cur.__context__
    if context:
        for key in ("job_id", "job"):
            val = context.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
    return None


def _error_result(exc: Exception, op_name: str, *, job_id: str | None = None) -> CallToolResult:
    err = error_payload(exc, op_name, surface="mcp").to_dict()
    body: dict[str, Any] = {"ok": False, **err}
    resolved_job_id = job_id or _extract_job_id(exc)
    if resolved_job_id:
        body["job_id"] = resolved_job_id
    return CallToolResult(
        content=[TextContent(type="text", text=json.dumps(body, default=json_default, ensure_ascii=False))],
        is_error=True,
    )


async def _safe_report_progress(
    ctx: Context | None,
    *,
    progress: float,
    total: float | None,
    message: str,
) -> None:
    if ctx is None:
        return
    try:
        await ctx.report_progress(progress=progress, total=total, message=message)
    except Exception:
        # Outside an active MCP request context or client without progress support.
        pass


async def _run_with_progress_heartbeat(
    op_name: str,
    ctx: Context | None,
    fn: Callable[[], Any],
) -> Any:
    start = time.monotonic()
    tick = 0

    async def _heartbeat() -> None:
        nonlocal tick
        while True:
            await anyio.sleep(_PROGRESS_INTERVAL_S)
            tick += 1
            elapsed = time.monotonic() - start
            await _safe_report_progress(
                ctx,
                progress=float(tick),
                total=None,
                message=f"{op_name} running ({elapsed:.0f}s)",
            )

    result: Any = None
    caught: BaseException | None = None
    async with anyio.create_task_group() as tg:
        tg.start_soon(_heartbeat)
        try:
            result = await anyio.to_thread.run_sync(fn)
        except BaseException as exc:
            caught = exc
        finally:
            tg.cancel_scope.cancel()

    if caught is not None:
        raise caught

    elapsed = time.monotonic() - start
    await _safe_report_progress(
        ctx,
        progress=float(tick + 1),
        total=float(tick + 1),
        message=f"{op_name} completed ({elapsed:.0f}s)",
    )
    return result


def _bind_model_signature(
    fn: Callable[..., Any],
    model: type[BaseModel],
    tool_name: str,
    *,
    include_context: bool = False,
) -> Callable[..., Any]:
    """Attach a flat inspect.Signature derived from a Pydantic model so MCP tools/list exposes clean schemas."""
    params: list[inspect.Parameter] = []
    annotations: dict[str, Any] = {}
    for fname, finfo in model.model_fields.items():
        ann = finfo.annotation if finfo.annotation is not None else Any
        if finfo.description:
            ann = Annotated[ann, Field(description=finfo.description)]
        annotations[fname] = ann
        if finfo.is_required():
            default = inspect.Parameter.empty
        elif finfo.default is not PydanticUndefined:
            default = finfo.default
        else:
            default = finfo.get_default(call_default_factory=True)
        params.append(
            inspect.Parameter(
                fname,
                inspect.Parameter.KEYWORD_ONLY,
                default=default,
                annotation=ann,
            )
        )
    if include_context:
        ctx_ann = Context | None
        annotations["ctx"] = ctx_ann
        params.append(
            inspect.Parameter(
                "ctx",
                inspect.Parameter.KEYWORD_ONLY,
                default=None,
                annotation=ctx_ann,
            )
        )
    fn.__name__ = tool_name
    fn.__signature__ = inspect.Signature(parameters=params)  # type: ignore[attr-defined]
    fn.__annotations__ = annotations
    return fn


def _build_inspect_handler(
    spec: InspectToolSpec,
    scope_factory: Callable[[], AbstractContextManager[Workbench]],
) -> Callable[..., Any]:
    tool_name = to_tool_name(spec.op)

    def _call(**kwargs: Any) -> Any:
        try:
            validated = spec.model.model_validate(kwargs)
            args = validated.model_dump(exclude_none=True)
            with scope_factory() as wb:
                result = InspectService(wb).run(spec.op, args)
            text_part = TextContent(
                type="text",
                text=json.dumps(result.payload, default=json_default, ensure_ascii=False),
            )
            if result.images:
                parts: list[Any] = [text_part]
                for img in result.images:
                    label = img.label.strip() if img.label else "image"
                    parts.append(TextContent(type="text", text=f"[Image: {label}]"))
                    parts.append(Image(data=img.data, format=img.format))
                return parts
            return [text_part]
        except Exception as exc:
            return _error_result(exc, spec.op, job_id=_extract_job_id(exc, kwargs))

    return _bind_model_signature(_call, spec.model, tool_name)


def _build_operation_handler(
    op: Operation,
    scope_factory: Callable[[], AbstractContextManager[Workbench]],
) -> Callable[..., Any]:
    tool_name = op.tool_name

    async def _call(ctx: Context | None = None, **kwargs: Any) -> Any:
        def _invoke() -> Any:
            with scope_factory() as wb:
                return wb.invoke(op.name, kwargs)

        try:
            result = await _run_with_progress_heartbeat(op.name, ctx, _invoke)
            payload = result if op.read_only else compact_tool_result(op.name, result)
            return json.dumps(payload, default=json_default, ensure_ascii=False)
        except Exception as exc:
            return _error_result(exc, op.name, job_id=_extract_job_id(exc, kwargs))

    return _bind_model_signature(_call, op.model, tool_name, include_context=True)


def create_mcp_server(
    workbench: Workbench | None = None,
    *,
    include_agent_ops: bool = False,
    expose_all: bool = False,
) -> MCPServer:
    """Create a configured FlowDraft MCPServer exposing inspect.* and curated (or all) registry operations."""
    server = MCPServer(
        name="flowdraft",
        version=__version__,
        instructions=MCP_INSTRUCTIONS,
    )
    scope_factory = _make_workbench_scope(workbench)

    for spec in INSPECT_SPECS:
        tool_name = to_tool_name(spec.op)
        server.add_tool(
            _build_inspect_handler(spec, scope_factory),
            name=tool_name,
            description=f"[{spec.op}] {spec.description}",
            annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False),
        )

    for op in OPERATIONS:
        if not expose_all:
            if not op.mcp_exposed and not (include_agent_ops and op.name.startswith("agent.")):
                continue
        elif not include_agent_ops and op.name.startswith("agent."):
            continue
        server.add_tool(
            _build_operation_handler(op, scope_factory),
            name=op.tool_name,
            description=f"[{op.name}] {op.summary}",
            annotations=ToolAnnotations(readOnlyHint=op.read_only, destructiveHint=op.destructive),
        )

    return server


def serve_mcp(
    *,
    transport: Literal["stdio", "streamable-http"] = "stdio",
    host: str = "0.0.0.0",
    port: int = 8768,
) -> None:
    """Run the FlowDraft MCP server over stdio (default) or streamable-http."""
    server = create_mcp_server()
    if transport == "stdio":
        server.run(transport="stdio")
        return
    public_host = os.environ.get("FLOWDRAFT_PUBLIC_HOST", "127.0.0.1")
    print(
        f"FlowDraft MCP v{__version__} listening at http://{public_host}:{port}/mcp "
        f"(bound {host}:{port}, transport={transport}, no auth)",
        file=sys.stderr,
        flush=True,
    )
    server.run(transport="streamable-http", host=host, port=port)
