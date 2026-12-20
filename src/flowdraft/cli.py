"""Agent-first CLI surface for FlowDraft Studio."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path
from typing import Any

import typer
from pydantic import ValidationError

from .codegen import write_web_operations
from .doctor import WorkspaceDoctor
from .errors import error_payload
from .mcp_server import serve_mcp
from .operations import CATALOG, JsonValueEncoder, Workbench
from .providers import ImageProviderFactory
from .repository import SqliteWorkspaceRepository
from .web import serve_studio

AGENT_LOOP_EPILOG = (
    "典型 Agent 循环（最少 token）：\n"
    "  1. flowdraft run project.summary --json '{\"project\":\"proj_...\"}' -c\n"
    "  2. 读取 readiness.next_recommended_steps[0]，原样执行其 operation + payload\n"
    "  3. 再次读取摘要并执行，直到 readiness.completion == 100，核对 deliverables\n"
    "检索：flowdraft ops ｜ flowdraft guide ｜ flowdraft schema <operation>\n"
    "对话：flowdraft chat \"把选中页面统一成深色模式\" --project proj_... --artboard ab_..."
)

app = typer.Typer(
    help="FlowDraft — Context-Isolated Visual Design Compiler & Clickable Prototype Studio",
    epilog=AGENT_LOOP_EPILOG,
    no_args_is_help=True,
)


def _emit(data: Any, *, compact: bool = False) -> None:
    if compact:
        typer.echo(json.dumps(data, cls=JsonValueEncoder, ensure_ascii=False, separators=(",", ":")))
    else:
        typer.echo(json.dumps(data, cls=JsonValueEncoder, ensure_ascii=False, indent=2))


def _load_json(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    if raw == "-":
        return json.loads(sys.stdin.read())
    if raw.startswith("@"):
        return json.loads(Path(raw[1:]).read_text(encoding="utf-8"))
    return json.loads(raw)


@app.command("ops")
def list_ops() -> None:
    """紧凑列出全部意图操作（按命名空间分组，适合 Agent 快速检索）。"""
    grouped: dict[str, dict[str, str]] = {}
    for name, spec in CATALOG.items():
        ns = name.split(".", 1)[0]
        grouped.setdefault(ns, {})[name] = spec.summary
    _emit(grouped)


@app.command("guide")
def guide() -> None:
    """输出专业产品设计 Playbook 及全部高内聚意图操作与示例。"""
    from .playbook import PLAYBOOK
    _emit(
        {
            "playbook": PLAYBOOK,
            "operations": {name: {"summary": spec.summary, "example": spec.example} for name, spec in CATALOG.items()},
        }
    )


@app.command("schema")
def show_schema(operation: str = typer.Argument(..., help="操作名，例如 studio.prototype")) -> None:
    """输出指定操作的完整 JSON Schema。"""
    if operation not in CATALOG:
        typer.echo(f"未知操作: {operation}（运行 flowdraft ops 查看全部操作）", err=True)
        raise typer.Exit(2)
    _emit(CATALOG[operation].describe())


@app.command("run")
def run_op(
    operation: str = typer.Argument(..., help="操作名，例如 project.summary、ai.plan_product、studio.prototype"),
    json_payload: str | None = typer.Option(None, "--json", "-j", help="JSON 字符串、@文件路径 或 - 标准输入"),
    compact: bool = typer.Option(False, "--compact", "-c", help="输出单行紧凑 JSON，节省 Agent token"),
) -> None:
    """执行任意 Studio 意图操作。"""
    repo = SqliteWorkspaceRepository()
    try:
        wb = Workbench(repo, ImageProviderFactory())
        payload = _load_json(json_payload)
        result = wb.invoke(operation, payload)
        _emit(result, compact=compact)
    except ValidationError as exc:
        _emit(error_payload(exc, operation, surface="cli").to_dict(), compact=compact)
        raise typer.Exit(2)
    except Exception as exc:
        payload = error_payload(exc, operation, surface="cli")
        _emit(payload.to_dict(), compact=compact)
        raise typer.Exit(2 if payload.status in {400, 422} else 1)
    finally:
        repo.close()


@app.command("chat")
def chat(
    message: str = typer.Argument(..., help="给 Design Copilot 的自然语言设计指令或问题"),
    project: str | None = typer.Option(None, "--project", "-p", help="当前项目 ID（省略则视为新项目意向）"),
    session: str | None = typer.Option(None, "--session", "-s", help="继续已有会话 ID；省略则创建新会话"),
    artboard: list[str] | None = typer.Option(None, "--artboard", "-a", help="当前选中的画板 ID，可重复传入"),
    stage: str | None = typer.Option(None, "--stage", help="当前画布分区：explore / prototype / system / assets / all"),
    max_turns: int = typer.Option(12, "--max-turns", help="单轮最大自主工具步数（1–20）"),
    json_events: bool = typer.Option(False, "--json", help="以 NDJSON 逐行输出原始事件流（Agent / 管道友好）"),
) -> None:
    """与 Design Copilot 流式对话：实时输出工具调用进度与回复（等价于 /api/agent.stream）。"""
    repo = SqliteWorkspaceRepository()
    streamed_text = False
    try:
        wb = Workbench(repo, ImageProviderFactory())
        for event in wb.copilot.chat_stream(
            message,
            session_id=session,
            project_id=project,
            selected_artboards=list(artboard or []),
            stage=stage,
            max_turns=max_turns,
        ):
            etype = event.get("type")
            if json_events:
                typer.echo(json.dumps(event, cls=JsonValueEncoder, ensure_ascii=False, separators=(",", ":")))
            elif etype == "session":
                typer.echo(f"会话 {event['session'].id}", err=True)
            elif etype == "tool_start":
                args_text = json.dumps(event.get("arguments") or {}, ensure_ascii=False)
                typer.echo(f"→ {event['operation']} {args_text}", err=True)
            elif etype == "tool_end":
                if event.get("ok"):
                    typer.echo(f"✓ {event['operation']}", err=True)
                else:
                    typer.echo(f"✗ {event['operation']}: {event.get('error') or '失败'}", err=True)
            elif etype == "text_delta":
                delta = event.get("delta", "")
                if delta:
                    typer.echo(delta, nl=False)
                    streamed_text = True
            elif etype == "done":
                if not streamed_text and event.get("reply"):
                    typer.echo(event["reply"], nl=False)
                    streamed_text = True
                if streamed_text:
                    typer.echo("")
                calls = len(event.get("tool_calls") or [])
                typer.echo(f"— 会话 {event['session_id']} · 模型 {event['model']} · {calls} 次工具调用", err=True)
            elif etype == "error":
                typer.echo(f"错误：{event.get('message') or '未知错误'}", err=True)
                raise typer.Exit(1)
    except typer.Exit:
        raise
    except Exception as exc:
        payload = error_payload(exc, "agent.chat", surface="cli")
        if json_events:
            typer.echo(json.dumps({"type": "error", **payload.to_dict()}, ensure_ascii=False, separators=(",", ":")))
        else:
            text = f"错误：{payload.message}；修复建议：{payload.hint}" if payload.hint else f"错误：{payload.message}"
            typer.echo(text, err=True)
        raise typer.Exit(2 if payload.status in {400, 422} else 1)
    finally:
        repo.close()


@app.command("doctor")
def doctor(
    fix: bool = typer.Option(False, "--fix", help="自动修复可重复执行的数据漂移（探索伪页面、主版本/热区对齐）"),
    project: str | None = typer.Option(None, "--project", help="仅检查指定项目 ID"),
) -> None:
    """检查（并可修复）工作区数据健康度：Page 主版本、探索伪页面、悬空热区目标。"""
    repo = SqliteWorkspaceRepository()
    try:
        wb = Workbench(repo, ImageProviderFactory())
        doc = WorkspaceDoctor(wb.studio)
        report = doc.fix(project) if fix else doc.check(project)
        _emit(report.to_dict())
        if not report.to_dict()["healthy"] and not fix:
            raise typer.Exit(1)
    finally:
        repo.close()


@app.command("codegen")
def codegen() -> None:
    """由操作注册表重新生成前端类型化操作名（web/src/domain/operations.generated.ts）。"""
    root = Path(__file__).resolve().parents[2]
    target = write_web_operations(root)
    _emit({"generated": str(target), "operations": len(CATALOG)})


@app.command("sync")
def sync_to_repo(
    project: str = typer.Argument(..., help="项目 ID，例如 proj_xxx"),
    target: Path = typer.Option(..., "--target", "-t", help="目标前端代码库契约目录，例如 ./frontend/src/design"),
    base_snapshot: str | None = typer.Option(
        None,
        "--base-snapshot",
        "-b",
        help="可选基线快照 ID（snap_xxx）；省略时若存在最新快照则自动生成 handoff-diff.md",
    ),
) -> None:
    """一键将最新设计 Tokens、Tailwind v4 @theme、TS 领域契约与跨版本 Diff 幂等同步到目标前端代码库。"""
    repo = SqliteWorkspaceRepository()
    try:
        wb = Workbench(repo, ImageProviderFactory())
        exp = wb.invoke("prototype.export", {"project": project})
        out_dir = target.expanduser().resolve()
        out_dir.mkdir(parents=True, exist_ok=True)
        synced: dict[str, str] = {}
        file_map = (
            ("theme.tailwind.css", exp.get("theme_tailwind_path")),
            ("design-tokens.css", exp.get("css_path")),
            ("tokens.w3c.json", exp.get("tokens_w3c_path")),
            ("design-ir.d.ts", exp.get("design_ir_ts_path")),
            ("handoff.json", exp.get("handoff_path")),
        )
        for filename, src in file_map:
            if src and Path(src).is_file():
                dst = out_dir / filename
                shutil.copy2(src, dst)
                synced[filename] = str(dst)

        snap_id = base_snapshot
        if not snap_id:
            snaps = wb.invoke("snapshot.list", {"project": project})
            if snaps:
                snap_id = snaps[0]["id"]
        diff_summary: dict[str, Any] | None = None
        if snap_id:
            diff = wb.invoke("snapshot.diff", {"project": project, "base_snapshot": snap_id})
            diff_path = out_dir / "handoff-diff.md"
            diff_path.write_text(diff["markdown"], encoding="utf-8")
            synced["handoff-diff.md"] = str(diff_path)
            diff_summary = {
                "base_snapshot": snap_id,
                "has_changes": diff["has_changes"],
            }
        _emit(
            {
                "project_id": project,
                "target_dir": str(out_dir),
                "export_id": exp["export_id"],
                "synced_files": synced,
                "diff": diff_summary,
            }
        )
    except Exception as exc:
        payload = error_payload(exc, "sync", surface="cli")
        typer.echo(json.dumps(payload.to_dict(), ensure_ascii=False, indent=2), err=True)
        raise typer.Exit(1)
    finally:
        repo.close()


@app.command("serve")
def serve(
    host: str = typer.Option("0.0.0.0", "--host", help="监听地址，默认 0.0.0.0（支持局域网无认证直连）"),
    port: int = typer.Option(8767, "--port", "-p", help="监听端口"),
) -> None:
    """启动 FlowDraft 可视化画布工作台（局域网无认证直连）。"""
    serve_studio(host=host, port=port)


@app.command("mcp")
def mcp_command(
    transport: str = typer.Option(
        "stdio",
        "--transport",
        "-t",
        help="MCP 传输协议：stdio（默认，供本地 Agent 直连）或 streamable-http",
    ),
    host: str = typer.Option("0.0.0.0", "--host", help="streamable-http 监听地址（默认 0.0.0.0）"),
    port: int = typer.Option(8768, "--port", "-p", help="streamable-http 监听端口（默认 8768）"),
) -> None:
    """启动 FlowDraft 本地 MCP Server（支持多模态看图与全部核心设计操作）。"""
    if transport not in ("stdio", "streamable-http"):
        typer.echo(f"不支持的 MCP transport: {transport}（可选：stdio | streamable-http）", err=True)
        raise typer.Exit(2)
    serve_mcp(transport=transport, host=host, port=port)


def main() -> None:
    app()


if __name__ == "__main__":
    main()
