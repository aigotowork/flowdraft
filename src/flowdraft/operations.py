"""Workbench gateway: thin dispatcher over the declarative operation registry."""

from __future__ import annotations

from typing import Any, Callable

from .agent import DesignCopilotAgent
from .application import StudioService
from .config import (
    get_config_snapshot,
    reset_config_sections,
    save_config_patch,
    test_engine_connections,
)
from .contracts import Contract
from .intelligence import IntelligenceProviderFactory
from .ports import IntelligenceFactory, ProviderFactory, WorkspaceRepository
from .registry import AGENT_ACTION_OPS, CATALOG, OPERATIONS, Operation, get_operation
from .serialization import JsonValueEncoder

__all__ = [
    "AGENT_ACTION_OPS",
    "CATALOG",
    "Contract",
    "JsonValueEncoder",
    "OPERATIONS",
    "Operation",
    "Workbench",
    "get_operation",
]


class Workbench:
    """Single dispatch gateway shared by CLI, HTTP server and Agent tools."""

    def __init__(
        self,
        repository: WorkspaceRepository,
        providers: ProviderFactory,
        intelligence: IntelligenceFactory | None = None,
    ):
        self.repo = repository
        self.studio = StudioService(
            repository,
            providers,
            intelligence=intelligence or IntelligenceProviderFactory(),
        )
        self.handlers: dict[str, Callable[[Any], Any]] = {
            name: self._bind_handler(op) for name, op in CATALOG.items()
        }
        self.copilot = DesignCopilotAgent(self)

    def _bind_handler(self, op: Operation) -> Callable[[Any], Any]:
        target = getattr(self, op.handler, None)
        if target is None:
            target = getattr(self.studio, op.handler, None)
        if not callable(target):
            raise AttributeError(f"操作 {op.name} 的处理函数不存在: {op.handler}")
        if not op.takes_request:
            return lambda _req: target()
        if op.arg:
            return lambda req: target(getattr(req, op.arg))
        return target

    # ---- Agent session operations (delegated to the Design Copilot) ----

    def _agent_session_create(self, req: Any) -> Any:
        return self.copilot.create_session(project_id=req.project, title=req.title)

    def _agent_session_list(self, req: Any) -> Any:
        return self.copilot.list_sessions(project_id=req.project)

    def _agent_session_get(self, req: Any) -> Any:
        return self.copilot.get_session_detail(req.session)

    def _agent_session_delete(self, req: Any) -> Any:
        return self.copilot.delete_session(req.session)

    def _agent_chat(self, req: Any) -> Any:
        return self.copilot.chat(
            req.message,
            session_id=req.session,
            project_id=req.project,
            selected_artboards=list(req.selected_artboards),
            stage=req.stage,
            max_turns=req.max_turns,
        )

    # ---- Configuration operations (backed by ~/.flowdraft/config.toml) ----

    def _config_get(self) -> dict[str, Any]:
        return get_config_snapshot()

    def _config_update(self, req: Any) -> dict[str, Any]:
        patch = req.model_dump(mode="python", exclude_none=True)
        save_config_patch(patch)
        return get_config_snapshot()

    def _config_reset(self, req: Any) -> dict[str, Any]:
        reset_config_sections(req.section)
        return get_config_snapshot()

    def _config_test(self, req: Any) -> dict[str, Any]:
        return test_engine_connections(req.target)

    def invoke(self, operation: str, payload: dict[str, Any] | None = None) -> Any:
        op = get_operation(operation)
        req = op.validate(payload)
        return self.handlers[operation](req)
