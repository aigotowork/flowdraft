"""Structured, actionable errors shared by the HTTP adapter, CLI and Design Copilot.

Every failure is normalized into an ErrorPayload: stable machine code, human message, HTTP status and a
concrete `hint` that tells the user/Agent how to fix the request or workspace state.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import ValidationError

from .ports import IntelligenceError, ProviderError

ErrorSurface = Literal["http", "cli", "mcp"]


@dataclass(frozen=True)
class ErrorPayload:
    code: str
    message: str
    status: int = 400
    hint: str = ""
    details: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"error": self.code, "message": self.message, "hint": self.hint}
        if self.details:
            payload["details"] = self.details
        return payload


def _fmt_op(op: str, surface: ErrorSurface) -> str:
    return op.replace(".", "__") if surface == "mcp" else op


def _validation_hint(exc: ValidationError, operation: str | None = None, surface: ErrorSurface = "http") -> str:
    errors = exc.errors()
    if surface == "mcp":
        op_label = f" `{_fmt_op(operation, surface)}`" if operation else ""
        if not errors:
            return f"请对照 MCP 工具{op_label} 的 inputSchema 检查参数契约"
        first = errors[0]
        loc = ".".join(str(p) for p in first.get("loc", ())) or "(root)"
        msg = first.get("msg", "参数不合法")
        return f"字段 `{loc}` 不合法：{msg}；请对照 MCP 工具{op_label} 的 inputSchema 修正参数"
    target = f" {operation}" if operation else ""
    if not errors:
        return f"运行 flowdraft schema{target} 查看完整参数契约"
    first = errors[0]
    loc = ".".join(str(p) for p in first.get("loc", ())) or "(root)"
    msg = first.get("msg", "参数不合法")
    return f"字段 `{loc}` 不合法：{msg}；运行 flowdraft schema{target} 查看完整参数契约"


def error_payload(
    exc: Exception,
    operation: str | None = None,
    *,
    surface: ErrorSurface = "http",
) -> ErrorPayload:
    """Normalize any exception into an actionable error payload tailored to the transport surface."""
    if isinstance(exc, ValidationError):
        return ErrorPayload(
            "validation_error",
            "参数校验失败",
            422,
            _validation_hint(exc, operation, surface),
            [{k: str(v) for k, v in err.items() if k in {"loc", "msg", "type"}} for err in exc.errors()],
        )
    if isinstance(exc, KeyError):
        message = str(exc.args[0]) if exc.args else str(exc)
        hint = (
            "确认对象 ID 是否存在：可调用 inspect__workspace 或 project__summary 获取当前 ID，并通过 MCP tools/list 查看可用工具"
            if surface == "mcp"
            else "确认对象 ID 是否存在：可调用 project.summary 获取当前 ID；未知操作可运行 flowdraft ops"
        )
        return ErrorPayload("not_found", message, 404, hint)
    if isinstance(exc, ProviderError):
        job_op = _fmt_op("job.get", surface)
        hint = "模型服务暂不可用：稍后重试，或检查 FLOWDRAFT_PROVIDER / 网关连通性" + (
            f"；该任务结果未知，可用 {job_op} 查看 job 状态后重试，切勿重复创建任务" if exc.outcome_unknown else ""
        )
        return ErrorPayload("provider_error", str(exc), 502, hint)
    if isinstance(exc, IntelligenceError):
        return ErrorPayload(
            "intelligence_error",
            str(exc),
            502,
            "语义引擎失败：稍后重试，或检查 FLOWDRAFT_INTELLIGENCE / 网关配置；离线场景可设置 FLOWDRAFT_INTELLIGENCE=mock",
        )
    if isinstance(exc, ValueError):
        hint = (
            "检查请求参数或当前项目状态；可先调用 inspect__workspace 或 project__summary 读取 readiness"
            if surface == "mcp"
            else "检查请求参数或当前项目状态；可先读取 project.summary 的 readiness"
        )
        return ErrorPayload("invalid_request", str(exc), 400, hint)
    generic_hint = (
        "服务端内部异常：可先调用 inspect__workspace 检查工作区状态后重试"
        if surface == "mcp"
        else "可运行 flowdraft doctor 检查工作区数据健康度"
    )
    return ErrorPayload(type(exc).__name__, str(exc), 500, generic_hint)


def error_hint(exc: Exception, operation: str | None = None, *, surface: ErrorSurface = "http") -> str:
    return error_payload(exc, operation, surface=surface).hint
