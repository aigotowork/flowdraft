"""CLI & Agent contract tests: streaming chat, actionable errors, help epilog, playbook/gate alignment."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from typer.testing import CliRunner

from flowdraft.cli import app
from flowdraft.operations import CATALOG, Workbench
from flowdraft.playbook import PLAYBOOK
from flowdraft.providers import ImageProviderFactory
from flowdraft.repository import SqliteWorkspaceRepository

runner = CliRunner()


@pytest.fixture()
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("FLOWDRAFT_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("FLOWDRAFT_DB", str(tmp_path / "studio.sqlite3"))
    monkeypatch.setenv("FLOWDRAFT_OUTPUT", str(tmp_path / "files"))
    monkeypatch.setenv("FLOWDRAFT_PROVIDER", "mock")
    monkeypatch.setenv("FLOWDRAFT_INTELLIGENCE", "mock")
    repo = SqliteWorkspaceRepository()
    wb = Workbench(repo, ImageProviderFactory())
    yield wb
    repo.close()


def _combined(result) -> str:
    return (result.output or "") + (getattr(result, "stderr", "") or "")


def test_cli_help_lists_commands_and_agent_loop_epilog(workspace: Workbench):
    res = runner.invoke(app, ["--help"])
    assert res.exit_code == 0, _combined(res)
    text = " ".join(_combined(res).split())
    assert "chat" in text and "run" in text and "doctor" in text
    assert "next_recommended_steps" in text
    assert "project.summary" in text
    assert "flowdraft ops" in text


def test_cli_run_errors_include_actionable_hints(workspace: Workbench):
    invalid = runner.invoke(app, ["run", "project.create", "--json", '{"name": "缺少 brief"}', "--compact"])
    assert invalid.exit_code == 2
    payload = json.loads(invalid.output)
    assert payload["error"] == "validation_error"
    assert "flowdraft schema project.create" in payload["hint"]

    unknown = runner.invoke(app, ["run", "nope.missing", "--compact"])
    assert unknown.exit_code == 1
    payload = json.loads(unknown.output)
    assert payload["error"] == "not_found"
    assert "flowdraft ops" in payload["hint"]


def test_cli_chat_streams_events_and_persists_session(workspace: Workbench):
    created = runner.invoke(
        app,
        [
            "run",
            "ai.plan_product",
            "--json",
            json.dumps({"idea": "面向城市跑步者的极简 AI 体能训练 APP", "create_project": True}),
            "--compact",
        ],
    )
    assert created.exit_code == 0, created.output
    project_id = json.loads(created.output)["project"]["id"]

    res = runner.invoke(app, ["chat", "看一下当前进度", "--project", project_id, "--json"])
    assert res.exit_code == 0, _combined(res)
    events = [json.loads(line) for line in res.output.splitlines() if line.strip()]
    types = [e["type"] for e in events]
    assert types[0] == "session"
    assert "tool_start" in types and "tool_end" in types and "text_delta" in types
    assert types[-1] == "done"
    done = events[-1]
    session_id = done["session_id"]
    assert session_id.startswith("ses_")
    assert done["tool_calls"][0]["operation"] == "inspect.workspace"
    assert done["tool_calls"][0]["ok"] is True
    assert done["reply"]

    # Human mode: streamed reply on stdout, tool progress + summary on stderr, same session continues.
    res2 = runner.invoke(app, ["chat", "再看一次", "--project", project_id, "--session", session_id])
    assert res2.exit_code == 0, _combined(res2)
    combined = _combined(res2)
    assert "→ inspect.workspace" in combined
    assert "✓ inspect.workspace" in combined
    assert session_id in combined
    assert "已按需读取项目" in combined

    detail = workspace.invoke("agent.session_get", {"session": session_id})
    assert [m["role"] for m in detail["messages"]] == ["user", "assistant", "user", "assistant"]


def test_agent_tool_failure_receipt_and_reply_carry_fix_hint(workspace: Workbench):
    events = list(workspace.copilot.chat_stream("看一下进度", project_id="proj_missing"))
    ends = [e for e in events if e["type"] == "tool_end"]
    assert ends and ends[0]["ok"] is False
    assert "修复建议" in ends[0]["error"]
    done = events[-1]
    assert done["type"] == "done"
    assert done["tool_calls"][0]["ok"] is False
    assert "操作未完成" in done["reply"]
    assert "修复建议" in done["reply"]
    # The persisted session keeps the failure receipt for later audit.
    detail = workspace.invoke("agent.session_get", {"session": done["session_id"]})
    receipts = detail["messages"][1]["receipts"]
    assert receipts and receipts[0]["ok"] is False


def test_playbook_references_only_registered_operations_and_gate_loop():
    text = json.dumps(PLAYBOOK, ensure_ascii=False, separators=(",", ":"))
    tokens = set(re.findall(r"\b([a-z]+\.[a-z_]+)\b", text))
    namespaces = {name.split(".", 1)[0] for name in CATALOG}
    candidates = {t for t in tokens if t.split(".", 1)[0] in namespaces}
    artifact_names = {"prototype.html", "design-tokens.css", "handoff.json", "manifest.json"}
    unknown = candidates - set(CATALOG) - artifact_names
    assert not unknown, f"playbook references unknown operations: {sorted(unknown)}"

    loop = PLAYBOOK.get("operating_loop")
    assert isinstance(loop, list) and len(loop) >= 3
    loop_text = " ".join(loop)
    assert "next_recommended_steps" in loop_text
    assert "project.summary" in loop_text
    assert "deliverables" in loop_text

    gates_text = " ".join(g["criteria"] for g in PLAYBOOK["quality_gates"])
    for expected in ("ai.analyze_artboard", "prototype.link_resolve", "normalize_state_key", "prototype.export"):
        assert expected in gates_text or expected in text
