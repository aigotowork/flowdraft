"""Failure-path contract tests (T4.1): actionable error payloads and provider failure persistence."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from pydantic import ValidationError

from flowdraft.errors import error_payload
from flowdraft.operations import CATALOG, Workbench
from flowdraft.ports import IntelligenceError, ProviderError
from flowdraft.providers import ImageProviderFactory
from flowdraft.repository import SqliteWorkspaceRepository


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


def test_error_payloads_map_failures_to_actionable_hints():
    try:
        CATALOG["project.create"].validate({})
    except ValidationError as exc:
        invalid = error_payload(exc, "project.create")
    assert invalid.code == "validation_error" and invalid.status == 422
    assert "flowdraft schema project.create" in invalid.hint
    assert invalid.details

    missing = error_payload(KeyError("Project not found: proj_x"), "project.summary")
    assert missing.status == 404 and "project.summary" in missing.hint
    assert "project.snapshot" not in missing.hint

    unknown_outcome = error_payload(ProviderError("gateway timeout", outcome_unknown=True), "studio.prototype")
    assert unknown_outcome.status == 502
    assert "job.get" in unknown_outcome.hint and "切勿重复创建任务" in unknown_outcome.hint
    failed = error_payload(ProviderError("rejected", outcome_unknown=False), "studio.prototype")
    assert "job.get" not in failed.hint

    intel = error_payload(IntelligenceError("模型超时"), "ai.plan_product")
    assert intel.status == 502 and "FLOWDRAFT_INTELLIGENCE=mock" in intel.hint
    generic = error_payload(RuntimeError("boom"))
    assert generic.status == 500 and "flowdraft doctor" in generic.hint


def test_error_hints_only_reference_registered_operations():
    cases: list[tuple[Exception, str]] = [
        (KeyError("x"), "project.summary"),
        (ValueError("x"), "studio.anchor"),
        (RuntimeError("x"), "project.create"),
        (IntelligenceError("x"), "ai.plan_product"),
    ]
    try:
        CATALOG["project.create"].validate({})
    except ValidationError as exc:
        cases.append((exc, "project.create"))
    namespaces = {name.split(".", 1)[0] for name in CATALOG}
    for exc, op in cases:
        hint = error_payload(exc, op).hint
        referenced = {tok for tok in re.findall(r"\b([a-z]+\.[a-z_]+)\b", hint) if tok.split(".", 1)[0] in namespaces}
        unknown = referenced - set(CATALOG)
        assert not unknown, f"hint references unknown operations: {sorted(unknown)} ({hint})"


def test_mcp_surface_error_hints_use_double_underscore_and_avoid_cli_commands():
    try:
        CATALOG["project.create"].validate({})
    except ValidationError as exc:
        invalid = error_payload(exc, "project.create", surface="mcp")
    assert "project__create" in invalid.hint
    assert "flowdraft " not in invalid.hint

    missing = error_payload(KeyError("Project not found: proj_x"), "project.summary", surface="mcp")
    assert "inspect__workspace" in missing.hint and "project__summary" in missing.hint
    assert "project.snapshot" not in missing.hint and "project__snapshot" not in missing.hint
    assert "flowdraft " not in missing.hint

    unknown_outcome = error_payload(
        ProviderError("gateway timeout", outcome_unknown=True),
        "studio.prototype",
        surface="mcp",
    )
    assert "job__get" in unknown_outcome.hint and "job.get" not in unknown_outcome.hint
    assert "flowdraft " not in unknown_outcome.hint

    bad_req = error_payload(ValueError("bad state"), "page.adopt", surface="mcp")
    assert "inspect__workspace" in bad_req.hint and "project__summary" in bad_req.hint
    assert "flowdraft " not in bad_req.hint

    generic = error_payload(RuntimeError("boom"), surface="mcp")
    assert "inspect__workspace" in generic.hint
    assert "flowdraft " not in generic.hint


def test_unknown_outcome_provider_failure_is_recorded_and_not_blindly_retried(workspace: Workbench):
    project = workspace.invoke("project.create", {"name": "失败注入", "brief": "验证 Provider 失败落库与重试契约"})

    class TimeoutProvider:
        name = "mock"

        def submit(self, task_payload, idempotency_key):
            raise ProviderError("网关超时", outcome_unknown=True)

        def poll(self, provider_task_id):
            raise AssertionError("poll should not run for a synchronous submit failure")

    workspace.studio.providers = type("Factory", (), {"create": lambda self, name=None: TimeoutProvider()})()
    result = workspace.invoke("studio.explore", {"project": project.id, "count": 2, "mode": "individual"})
    job = workspace.invoke("job.get", {"job": result["job"].id})
    task = job.tasks[0]
    assert task.status == "unknown"
    assert "网关超时" in (task.error or "")
    assert job.status == "unknown"
    # Unknown-outcome tasks must not be retried blindly (would risk duplicate provider charges).
    with pytest.raises(ValueError, match="没有可重试的失败项"):
        workspace.invoke("job.retry", {"job": job.id})
