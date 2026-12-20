"""Autonomous Design Copilot powered by OpenAI Agents SDK (Responses API + SQLiteSession + Multimodal Tools)."""

from __future__ import annotations

import asyncio
import json
import os
import queue
import re
import threading
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Iterator

from agents import (
    Agent,
    FunctionTool,
    ModelSettings,
    OpenAIResponsesModel,
    Runner,
    SQLiteSession,
    ToolOutputImage,
    ToolOutputText,
    set_tracing_disabled,
)
from openai import AsyncOpenAI

from .config import resolve_effective_config
from .domain import AgentSession
from .errors import error_payload
from .inspect_service import INSPECT_OPS, INSPECT_TOOL_SPECS, InspectService
from .intelligence import _resolve_llm_credentials
from .ports import IntelligenceError
from .registry import AGENT_ACTION_OPS, REGISTRY_READ_ONLY_OPS, from_tool_name, to_tool_name
from .serialization import compact_tool_result, json_default

if TYPE_CHECKING:
    from .operations import Workbench

set_tracing_disabled(True)

SDK_SESSIONS_TABLE = "agent_sdk_sessions"
SDK_MESSAGES_TABLE = "agent_sdk_messages"

READ_ONLY_OPS = set(REGISTRY_READ_ONLY_OPS) | set(INSPECT_OPS)

SYSTEM_INSTRUCTIONS = "\n".join(
    [
        "You are FlowDraft Design Copilot — an autonomous Principal Product Designer & Design Systems Director inside FlowDraft Studio.",
        "You operate inside a persistent multi-turn design session with full tool autonomy.",
        "CORE OPERATING PRINCIPLES:",
        "1. PULL CONTEXT ON DEMAND: Never guess about product specs, pages, flows, style tokens, or visual details. Prefer one-hop graph slices (`inspect__screen_context` for one screen's contract + upstream/downstream flow + recommended refs; `inspect__flow_context` for flow transition coverage + static lint) before deciding or acting.",
        "2. LOOK AT THE ACTUAL PIXELS: Whenever the user asks to critique, refine, iterate, fix layout/contrast, or check consistency of specific artboards, call `inspect__artboard(artboards=[...], include_image=true)` or `inspect__screen_context(..., include_image=true)` so you can visually inspect the real screens before acting.",
        "3. VERIFY CONTRACTS BEFORE & AFTER PIXELS: Run `design__lint` to catch glossary/navigation/branching issues at zero pixel cost; after `ai__analyze_artboard`, inspect `missing_triggers` and `contract_violations` and fix gaps via `ai__plan_iterate` / `studio__iterate`.",
        "3. EXECUTE END-TO-END: Do not stop at advice when the user asks to design, generate, transform, adopt, or organize. Chain multiple tool calls cleanly (e.g., inspect -> plan/generate -> layout -> verify) until the goal is genuinely achieved.",
        "4. CHOOSE THE RIGHT GRANULARITY:",
        "   - Cross-page uniform changes or shared states (2–4 screens): `studio__batch_transform`.",
        "   - Single-page localized fixes or pin-based edits: `ai__plan_iterate` / `studio__iterate`.",
        "   - New screens inheriting existing UI: pass `reference_artboards` to `ai__plan_prototype` or `studio__prototype`.",
        "   - Multi-page visual/data consistency check: `ai__audit_flow` (or `inspect__artboard` with images).",
        "5. PREFER `execute_generation=true` on `ai__plan_*` tools when the user clearly wants artifacts generated immediately; keep `false` only if they ask for a proposal/plan first.",
        "6. Reply in crisp, structured Chinese. Cite concrete findings, screen names, and actions taken without dumping raw JSON.",
    ]
)

_CTX_PREFIX_RE = re.compile(r"^\[Canvas Context: [^\]]*\]\n")


def _tool_failure(exc: Exception, op: str, args: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Build the shared failure contract for Agent tool calls: UI/CLI receipt + structured payload returned to the model."""
    err = error_payload(exc, op)
    message = f"{err.message}；修复建议：{err.hint}" if err.hint else err.message
    receipt = {"operation": op, "arguments": args, "ok": False, "result": {}, "error": message}
    payload = {"ok": False, "error": err.message, "hint": err.hint, "code": err.code}
    return receipt, payload


@dataclass(frozen=True)
class ToolReceipt:
    operation: str
    arguments: dict[str, Any]
    ok: bool
    result: dict[str, Any] = field(default_factory=dict)
    error: str | None = None


@dataclass(frozen=True)
class AgentChatResult:
    session_id: str
    reply: str
    model: str
    tool_calls: tuple[ToolReceipt, ...] = ()
    mutated: bool = False


@dataclass
class _RunTracker:
    effective_project: str | None
    event_queue: queue.Queue[dict[str, Any] | None]
    receipts: list[dict[str, Any]] = field(default_factory=list)
    mutated: bool = False
    created_project_id: str | None = None


def _extract_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for p in content:
            if isinstance(p, dict) and p.get("text"):
                parts.append(str(p["text"]))
        return "\n".join(parts)
    return ""


def _sdk_items_to_ui_messages(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Convert raw openai-agents SQLiteSession items into clean UI chat turns with attached tool receipts."""
    ui_msgs: list[dict[str, Any]] = []
    pending_calls: dict[str, dict[str, Any]] = {}
    turn_receipts: list[dict[str, Any]] = []

    for item in items:
        itype = item.get("type")
        role = item.get("role")
        if role == "user":
            raw_text = _extract_text(item.get("content"))
            clean = _CTX_PREFIX_RE.sub("", raw_text, count=1).strip()
            turn_receipts = []
            pending_calls = {}
            if clean:
                ui_msgs.append({"role": "user", "content": clean, "receipts": []})
        elif itype == "function_call":
            cid = str(item.get("call_id") or "")
            op = from_tool_name(str(item.get("name") or ""))
            try:
                args = json.loads(item.get("arguments") or "{}")
            except ValueError:
                args = {}
            rec = {"operation": op, "arguments": args, "ok": True, "error": None}
            pending_calls[cid] = rec
            turn_receipts.append(rec)
        elif itype == "function_call_output":
            cid = str(item.get("call_id") or "")
            rec = pending_calls.get(cid)
            if rec:
                out_text = _extract_text(item.get("output")) if not isinstance(item.get("output"), str) else str(item.get("output"))
                try:
                    parsed = json.loads(out_text)
                    if isinstance(parsed, dict) and parsed.get("ok") is False:
                        rec["ok"] = False
                        rec["error"] = str(parsed.get("error") or "error")
                except ValueError:
                    pass
        elif role == "assistant":
            text = _extract_text(item.get("content")).strip()
            if text:
                ui_msgs.append({"role": "assistant", "content": text, "receipts": list(turn_receipts)})
                turn_receipts = []
    return ui_msgs


class DesignCopilotAgent:
    """Session-persistent autonomous Design Copilot backed by openai-agents (Responses API + SQLiteSession)."""

    def __init__(self, workbench: Workbench, *, default_max_turns: int = 12):
        self.workbench = workbench
        self.default_max_turns = default_max_turns
        self.inspect_service = InspectService(workbench)

    def _sdk_session(self, session_id: str) -> SQLiteSession:
        return SQLiteSession(
            session_id,
            db_path=self.workbench.repo.db_path,
            sessions_table=SDK_SESSIONS_TABLE,
            messages_table=SDK_MESSAGES_TABLE,
        )

    # ---- Session Lifecycle ----

    def create_session(self, *, project_id: str | None = None, title: str = "新设计会话") -> AgentSession:
        _, _, text_model, _ = _resolve_llm_credentials()
        return self.workbench.repo.create_agent_session(project_id=project_id, title=title, model=text_model)

    def list_sessions(self, *, project_id: str | None = None) -> list[AgentSession]:
        return self.workbench.repo.list_agent_sessions(project_id=project_id)

    def get_session_detail(self, session_id: str) -> dict[str, Any]:
        session = self.workbench.repo.get_agent_session(session_id)
        sdk_ses = self._sdk_session(session_id)
        try:
            items = asyncio.run(sdk_ses.get_items())
        finally:
            sdk_ses.close()
        return {"session": session, "messages": _sdk_items_to_ui_messages(items), "item_count": len(items)}

    def delete_session(self, session_id: str) -> dict[str, Any]:
        self.workbench.repo.delete_agent_session(session_id)
        return {"deleted": True, "session_id": session_id}

    # ---- Pull-Based Inspect Implementation (Multimodal ToolOutput) ----

    def _run_inspect_tool(
        self,
        op: str,
        args: dict[str, Any],
        *,
        default_project_id: str | None,
    ) -> tuple[dict[str, Any], list[ToolOutputImage]]:
        res = self.inspect_service.run(op, args, default_project_id=default_project_id)
        images = [ToolOutputImage(image_url=img.data_url, detail="high") for img in res.images]
        return res.payload, images

    # ---- SDK FunctionTool Factory ----

    def _build_sdk_tools(self, tracker: _RunTracker) -> list[FunctionTool]:
        from .operations import CATALOG

        tools: list[FunctionTool] = []

        def make_tool(op: str, description: str, schema: dict[str, Any]) -> FunctionTool:
            async def _invoke(_ctx: Any, args_json: str) -> Any:
                try:
                    args = json.loads(args_json or "{}")
                    if not isinstance(args, dict):
                        args = {}
                except ValueError:
                    args = {}
                tracker.event_queue.put({"type": "tool_start", "operation": op, "arguments": args})
                try:
                    if op.startswith("inspect."):
                        compact, images = self._run_inspect_tool(
                            op, args, default_project_id=tracker.effective_project
                        )
                        rec = {"operation": op, "arguments": args, "ok": True, "result": compact, "error": None}
                        tracker.receipts.append(rec)
                        tracker.event_queue.put({"type": "tool_end", **rec, "mutated": tracker.mutated})
                        text_out = ToolOutputText(text=json.dumps(compact, ensure_ascii=False))
                        return [text_out, *images] if images else text_out

                    if tracker.effective_project and "project" not in args and op not in {
                        "ai.analyze_artboard",
                        "ai.plan_states",
                        "ai.plan_iterate",
                        "studio.iterate",
                        "page.adopt",
                        "ai.plan_product",
                    }:
                        args["project"] = tracker.effective_project
                    raw_res = self.workbench.invoke(op, args)
                    compact = compact_tool_result(op, raw_res)
                    if op == "ai.plan_product" and compact.get("project", {}).get("id"):
                        tracker.created_project_id = compact["project"]["id"]
                        tracker.effective_project = tracker.created_project_id
                    if op not in READ_ONLY_OPS:
                        tracker.mutated = True
                    rec = {"operation": op, "arguments": args, "ok": True, "result": compact, "error": None}
                    tracker.receipts.append(rec)
                    tracker.event_queue.put({"type": "tool_end", **rec, "mutated": tracker.mutated})
                    return json.dumps(compact, ensure_ascii=False)
                except Exception as exc:
                    rec, failure = _tool_failure(exc, op, args)
                    tracker.receipts.append(rec)
                    tracker.event_queue.put({"type": "tool_end", **rec, "mutated": tracker.mutated})
                    return json.dumps(failure, ensure_ascii=False)

            return FunctionTool(
                name=to_tool_name(op),
                description=f"[{op}] {description}",
                params_json_schema=schema,
                on_invoke_tool=_invoke,
                strict_json_schema=False,
            )

        for spec in INSPECT_TOOL_SPECS:
            tools.append(make_tool(spec["op"], spec["description"], spec["schema"]))
        for op in AGENT_ACTION_OPS:
            if op in CATALOG:
                spec_obj = CATALOG[op]
                tools.append(make_tool(op, spec_obj.summary, spec_obj.describe()["schema"]))
        return tools

    def _format_turn_pointer(
        self,
        message: str,
        *,
        project_id: str | None,
        selected_artboards: list[str],
        stage: str | None,
    ) -> str:
        pointers: list[str] = []
        if project_id:
            try:
                proj = self.workbench.repo.get_project(project_id)
                pointers.append(f"project={proj.id} ({proj.name}, {proj.platform})")
            except Exception:
                pointers.append(f"project={project_id}")
        else:
            pointers.append("project=none")
        if stage:
            pointers.append(f"stage={stage}")
        if selected_artboards:
            names: list[str] = []
            for aid in selected_artboards[:8]:
                try:
                    b = self.workbench.repo.get_artboard(aid)
                    names.append(f"{b.id}:{b.name}")
                except Exception:
                    names.append(aid)
            pointers.append("selected_artboards=[" + ", ".join(names) + "]")
        return f"[Canvas Context: {' | '.join(pointers)}]\n{message}"

    # ---- Synchronous & Streaming Entry Points ----

    def chat(
        self,
        message: str,
        *,
        session_id: str | None = None,
        project_id: str | None = None,
        selected_artboards: list[str] | None = None,
        stage: str | None = None,
        max_turns: int | None = None,
    ) -> AgentChatResult:
        final_result: AgentChatResult | None = None
        for ev in self.chat_stream(
            message,
            session_id=session_id,
            project_id=project_id,
            selected_artboards=selected_artboards,
            stage=stage,
            max_turns=max_turns,
        ):
            if ev["type"] == "done":
                final_result = AgentChatResult(
                    session_id=ev["session_id"],
                    reply=ev["reply"],
                    model=ev["model"],
                    tool_calls=tuple(
                        ToolReceipt(
                            operation=t["operation"],
                            arguments=t["arguments"],
                            ok=t["ok"],
                            result=t.get("result", {}),
                            error=t.get("error"),
                        )
                        for t in ev.get("tool_calls", [])
                    ),
                    mutated=bool(ev.get("mutated", False)),
                )
            elif ev["type"] == "error":
                raise IntelligenceError(ev["message"])
        assert final_result is not None
        return final_result

    def chat_stream(
        self,
        message: str,
        *,
        session_id: str | None = None,
        project_id: str | None = None,
        selected_artboards: list[str] | None = None,
        stage: str | None = None,
        max_turns: int | None = None,
    ) -> Iterator[dict[str, Any]]:
        selected = list(selected_artboards or [])
        effective_cfg, _, _ = resolve_effective_config()
        turns_limit = max_turns or effective_cfg.intelligence.copilot_max_turns or self.default_max_turns
        copilot_temp = effective_cfg.intelligence.copilot_temperature
        mode = effective_cfg.intelligence.mode.lower()
        api_key, base_url, text_model, _ = _resolve_llm_credentials()
        use_mock = mode == "mock" or (mode == "auto" and not api_key)
        active_model = "mock-copilot-v3" if use_mock else text_model

        if session_id:
            session = self.workbench.repo.get_agent_session(session_id)
            effective_project = project_id or session.project_id
            if session.title == "新设计会话" and message.strip():
                session = self.workbench.repo.update_agent_session(
                    session.id, title=message.strip().replace("\n", " ")[:26], model=active_model
                )
        else:
            title = message.strip().replace("\n", " ")[:26] or "新设计会话"
            session = self.workbench.repo.create_agent_session(
                project_id=project_id, title=title, model=active_model
            )
            effective_project = project_id

        yield {"type": "session", "session": session}

        prompt_input = self._format_turn_pointer(
            message,
            project_id=effective_project,
            selected_artboards=selected,
            stage=stage,
        )

        if use_mock:
            yield from self._mock_chat_stream(
                session=session,
                prompt_input=prompt_input,
                message=message,
                project_id=effective_project,
                selected_artboards=selected,
            )
            return
        if not api_key:
            raise IntelligenceError("未找到 LLM API Key，无法启动 Design Copilot")

        ev_q: queue.Queue[dict[str, Any] | None] = queue.Queue()
        tracker = _RunTracker(effective_project=effective_project, event_queue=ev_q)
        sdk_tools = self._build_sdk_tools(tracker)

        def _runner_thread() -> None:
            async def _run() -> None:
                client = AsyncOpenAI(base_url=base_url, api_key=api_key, timeout=120.0, max_retries=0)
                sdk_ses = self._sdk_session(session.id)
                try:
                    model = OpenAIResponsesModel(model=text_model, openai_client=client)
                    agent = Agent(
                        name="FlowDraft Design Copilot",
                        instructions=SYSTEM_INSTRUCTIONS,
                        model=model,
                        model_settings=ModelSettings(temperature=copilot_temp),
                        tools=sdk_tools,
                    )
                    streamed = Runner.run_streamed(agent, prompt_input, session=sdk_ses, max_turns=turns_limit)
                    async for ev in streamed.stream_events():
                        if ev.type == "raw_response_event":
                            etype = getattr(ev.data, "type", "")
                            if etype == "response.output_text.delta":
                                delta = getattr(ev.data, "delta", "")
                                if delta:
                                    ev_q.put({"type": "text_delta", "delta": delta})
                    reply = str(streamed.final_output or "已完成操作。").strip()
                    self.workbench.repo.update_agent_session(session.id, model=text_model)
                    ev_q.put(
                        {
                            "type": "done",
                            "session_id": session.id,
                            "reply": reply,
                            "model": text_model,
                            "tool_calls": tracker.receipts,
                            "mutated": tracker.mutated,
                            "created_project_id": tracker.created_project_id,
                        }
                    )
                except Exception as exc:
                    ev_q.put({"type": "error", "message": str(exc)})
                finally:
                    sdk_ses.close()
                    await client.close()
                    ev_q.put(None)

            asyncio.run(_run())

        worker = threading.Thread(target=_runner_thread, daemon=True)
        worker.start()
        while True:
            item = ev_q.get()
            if item is None:
                break
            yield item
        worker.join(timeout=5.0)

    def _mock_chat_stream(
        self,
        *,
        session: AgentSession,
        prompt_input: str,
        message: str,
        project_id: str | None,
        selected_artboards: list[str],
    ) -> Iterator[dict[str, Any]]:
        """Deterministic offline Copilot loop persisting standard items into SQLiteSession."""
        text = message.lower()
        receipts: list[dict[str, Any]] = []
        sdk_items: list[dict[str, Any]] = [{"role": "user", "content": prompt_input}]
        mutated = False
        created_project_id: str | None = None

        def run_step(op: str, args: dict[str, Any]) -> Any:
            nonlocal mutated, created_project_id
            cid = f"mock_{len(receipts) + 1}"
            yield {"type": "tool_start", "operation": op, "arguments": args}
            try:
                if op.startswith("inspect."):
                    compact, _ = self._run_inspect_tool(op, args, default_project_id=project_id)
                    raw = compact
                else:
                    raw = self.workbench.invoke(op, args)
                    compact = compact_tool_result(op, raw)
                    if op not in READ_ONLY_OPS:
                        mutated = True
                    if op == "ai.plan_product" and compact.get("project", {}).get("id"):
                        created_project_id = compact["project"]["id"]
            except Exception as exc:
                rec, failure = _tool_failure(exc, op, args)
                receipts.append(rec)
                sdk_items.append(
                    {
                        "type": "function_call",
                        "call_id": cid,
                        "name": to_tool_name(op),
                        "arguments": json.dumps(args, ensure_ascii=False),
                    }
                )
                sdk_items.append(
                    {
                        "type": "function_call_output",
                        "call_id": cid,
                        "output": json.dumps(failure, ensure_ascii=False),
                    }
                )
                yield {"type": "tool_end", **rec, "mutated": mutated}
                return None
            rec = {"operation": op, "arguments": args, "ok": True, "result": compact, "error": None}
            receipts.append(rec)
            sdk_items.append(
                {
                    "type": "function_call",
                    "call_id": cid,
                    "name": to_tool_name(op),
                    "arguments": json.dumps(args, ensure_ascii=False),
                }
            )
            sdk_items.append(
                {
                    "type": "function_call_output",
                    "call_id": cid,
                    "output": json.dumps(compact, ensure_ascii=False),
                }
            )
            yield {"type": "tool_end", **rec, "mutated": mutated}
            return raw

        def failure_reply() -> str:
            return f"操作未完成：{receipts[-1]['error']}" if receipts else "操作未完成。"

        if project_id and ("整理" in message or "布局" in message or "layout" in text):
            res = yield from run_step("studio.layout", {"project": project_id, "stage": "all"})
            reply = (
                f"已按设计阶段与父子状态自动整理画布（共更新 {res['updated_count']} 个画板）。"
                if res is not None
                else failure_reply()
            )
        elif project_id and len(selected_artboards) >= 2 and ("审计" in message or "一致" in message or "audit" in text):
            yield from run_step("inspect.artboard", {"artboards": selected_artboards[:4], "include_image": True})
            res = yield from run_step("ai.audit_flow", {"project": project_id, "artboards": selected_artboards[:6]})
            reply = (
                f"已查看画板图像并完成 {len(selected_artboards)} 页跨页一致性审计，评分 {res['report'].overall_score:.1f}/10：{res['report'].summary}"
                if res is not None
                else failure_reply()
            )
        elif project_id and len(selected_artboards) >= 1 and ("深色" in message or "dark" in text):
            yield from run_step("inspect.artboard", {"artboards": selected_artboards[:4], "include_image": True})
            res = yield from run_step(
                "studio.batch_transform",
                {"project": project_id, "artboards": selected_artboards[:4], "state": "dark", "mode": "sheet"},
            )
            reply = (
                f"已审阅选中画板并批量生成 {len(selected_artboards)} 页统一深色模式。"
                if res is not None
                else failure_reply()
            )
        elif project_id and selected_artboards:
            res = yield from run_step("inspect.artboard", {"artboards": selected_artboards[:4], "include_image": True})
            if res is None:
                reply = failure_reply()
            else:
                names = ", ".join(a["name"] for a in res.get("artboards", []))
                reply = f"已按需拉取并审阅画板「{names}」的图像与语义元数据。请告诉我具体修改或扩展方向。"
        elif project_id:
            res = yield from run_step("inspect.workspace", {"project": project_id})
            if res is None:
                reply = failure_reply()
            else:
                next_ops = ", ".join(x["operation"] for x in res.get("next_recommended_steps", [])) or "prototype.export"
                reply = f"已按需读取项目「{res['project']['name']}」状态（{res['sitemap']['total']} 个站点页面）。建议下一步：{next_ops}。"
        else:
            res = yield from run_step("ai.plan_product", {"idea": message, "create_project": True})
            reply = (
                f"已为你梳理产品架构并创建项目「{res['project'].name}」。"
                if res is not None
                else failure_reply()
            )

        sdk_items.append({"role": "assistant", "content": reply})
        sdk_ses = self._sdk_session(session.id)
        try:
            asyncio.run(sdk_ses.add_items(sdk_items))
        finally:
            sdk_ses.close()
        self.workbench.repo.update_agent_session(session.id, model="mock-copilot-v3")
        yield {"type": "text_delta", "delta": reply}
        yield {
            "type": "done",
            "session_id": session.id,
            "reply": reply,
            "model": "mock-copilot-v3",
            "tool_calls": receipts,
            "mutated": mutated,
            "created_project_id": created_project_id,
        }
