"""Architecture invariants: single operation registry, generated frontend contract, idempotent doctor."""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import pytest
from pydantic import ValidationError

from flowdraft.codegen import (
    render_openapi_json,
    render_web_operations,
    web_openapi_path,
    web_openapi_types_path,
    web_operations_path,
)
from flowdraft.contracts import ArtboardKind
from flowdraft.doctor import WorkspaceDoctor
from flowdraft.layout import DISPLAY_WIDTH, STAGE_BY_KIND
from flowdraft.operations import CATALOG, OPERATIONS, Workbench
from flowdraft.providers import ImageProviderFactory
from flowdraft.registry import AGENT_ACTION_OPS, MCP_EXPOSED_OPS
from flowdraft.repository import SqliteWorkspaceRepository
from flowdraft.web import create_app

ROOT = Path(__file__).resolve().parents[1]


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


def test_registry_is_the_single_source_for_catalog_handlers_and_agent_tools(workspace: Workbench):
    assert len(OPERATIONS) == len(CATALOG) == len(workspace.handlers) == 71
    assert [op.name for op in OPERATIONS] == list(CATALOG)
    for op in OPERATIONS:
        assert op.summary.strip(), op.name
        assert isinstance(op.example, dict), op.name
        # Every catalog example an Agent reads must itself satisfy the operation's request contract.
        op.validate(op.example)
        assert callable(workspace.handlers[op.name]), op.name
        desc = op.describe()
        assert desc["schema"]["type"] == "object"
    # Agent action tools are derived from the registry (never a hand-maintained tuple).
    assert set(AGENT_ACTION_OPS) == {op.name for op in OPERATIONS if op.agent_action}
    for op in ("studio.export", "studio.matting", "studio.feedback", "prototype.link_delete", "artboard.update"):
        assert op in AGENT_ACTION_OPS


def test_frontend_operation_names_are_generated_and_never_drift():
    openapi_json = web_openapi_path(ROOT)
    assert openapi_json.is_file()
    raw_openapi = openapi_json.read_text(encoding="utf-8")
    assert raw_openapi == render_openapi_json()
    parsed_openapi = json.loads(raw_openapi)
    assert parsed_openapi == create_app().openapi()
    openapi_paths = parsed_openapi.get("paths", {})
    for name in CATALOG:
        assert f"/api/{name}" in openapi_paths, name
        assert "post" in openapi_paths[f"/api/{name}"], name

    openapi_ts = web_openapi_types_path(ROOT)
    assert openapi_ts.is_file()
    openapi_ts_text = openapi_ts.read_text(encoding="utf-8")
    assert "export interface paths" in openapi_ts_text
    for name in CATALOG:
        assert f'"/api/{name}":' in openapi_ts_text, name

    generated = web_operations_path(ROOT)
    assert generated.is_file()
    text = generated.read_text(encoding="utf-8")
    assert text == render_web_operations()
    assert 'from "./openapi.generated"' in text
    assert "export type OperationPayloads" in text

    pattern = re.compile(r"""invoke(?:<[^>]*>)?\(\s*["']([a-z]+\.[a-z_]+)["']""")
    used: set[str] = set()
    for path in (ROOT / "web" / "src").rglob("*.ts*"):
        used.update(pattern.findall(path.read_text(encoding="utf-8")))
    assert used, "expected frontend API calls"
    unknown = used - set(CATALOG)
    assert not unknown, f"frontend invokes unknown operations: {sorted(unknown)}"


def test_unknown_operation_and_invalid_payload_raise_typed_errors(workspace: Workbench):
    with pytest.raises(KeyError):
        workspace.invoke("nope.missing", {})
    with pytest.raises(ValidationError):
        workspace.invoke("project.create", {"name": "缺少 brief"})


def test_doctor_detects_and_idempotently_repairs_exploration_pseudo_page(workspace: Workbench):
    planned = workspace.invoke("ai.plan_product", {"idea": "面向城市跑步者的极简 AI 体能训练 APP", "create_project": True})
    pid = planned["project"].id
    exp = workspace.invoke("studio.explore", {"project": pid, "count": 2, "mode": "individual"})
    exploration = exp["artboards"][0]
    pseudo = workspace.repo.upsert_page(
        project_id=pid,
        name=exploration.name,
        module="核心模块",
        role="screen",
        extent="viewport",
        brief="历史误建的探索伪页面",
        key_actions=[],
        navigates_to=[],
        required_states=[],
        primary_artboard_id=exploration.id,
        status="designed",
    )
    doctor = WorkspaceDoctor(workspace.studio)
    before = doctor.check(pid)
    assert any(f.code == "pseudo_exploration_page" and pseudo.id in f.detail for f in before.findings)
    assert not before.to_dict()["healthy"]

    fixed = doctor.fix(pid)
    assert fixed.to_dict()["healthy"]
    assert all(p.id != pseudo.id for p in workspace.repo.list_pages(pid))
    assert workspace.repo.get_artboard(exploration.id).page_id is None

    # Idempotent: running fix again keeps the workspace healthy and removes nothing else.
    again = doctor.fix(pid)
    assert again.to_dict()["healthy"]
    assert not any(f.code == "pseudo_exploration_page" for f in again.findings)


def test_doctor_detects_orphan_exploration_page_without_primary_artboard(workspace: Workbench):
    planned = workspace.invoke("ai.plan_product", {"idea": "面向城市跑步者的极简 AI 体能训练 APP", "create_project": True})
    pid = planned["project"].id
    exp = workspace.invoke("studio.explore", {"project": pid, "count": 2, "mode": "individual"})
    exploration = exp["artboards"][0]
    pseudo = workspace.repo.upsert_page(
        project_id=pid,
        name=exploration.name,
        module="核心模块",
        role="screen",
        extent="viewport",
        brief="历史误建的探索伪页面（主版本已清空）",
        key_actions=[],
        navigates_to=[],
        required_states=[],
        primary_artboard_id=None,
        status="planned",
    )
    # The orphan still has an exploration artboard pointing at it via page_id.
    workspace.repo.update_artboard(exploration.id, page_id=pseudo.id)
    doctor = WorkspaceDoctor(workspace.studio)
    before = doctor.check(pid)
    assert any(f.code == "pseudo_exploration_page" and pseudo.id in f.detail for f in before.findings)
    fixed = doctor.fix(pid)
    assert fixed.to_dict()["healthy"]
    assert all(p.id != pseudo.id for p in workspace.repo.list_pages(pid))


def test_layout_kind_meta_matches_frontend_constants():
    constants_path = ROOT / "web" / "src" / "domain" / "constants.ts"
    text = constants_path.read_text(encoding="utf-8")
    block_match = re.search(
        r"export const KIND_META\s*:[^=]+=\s*\{(?P<body>.*?)\n\};",
        text,
        re.DOTALL,
    )
    assert block_match, "KIND_META block not found in web/src/domain/constants.ts"
    entry_re = re.compile(r"^\s*(?P<kind>[a-z_]+)\s*:\s*\{(?P<props>[^}]+)\}", re.MULTILINE)
    frontend_meta: dict[str, tuple[str, float]] = {}
    for m in entry_re.finditer(block_match.group("body")):
        props = m.group("props")
        stage_m = re.search(r'stage:\s*"([a-z]+)"', props)
        width_m = re.search(r"width:\s*(\d+(?:\.\d+)?)", props)
        assert stage_m and width_m, f"incomplete KIND_META entry for {m.group('kind')}"
        frontend_meta[m.group("kind")] = (stage_m.group(1), float(width_m.group(1)))

    expected_kinds = {k.value for k in ArtboardKind}
    assert set(DISPLAY_WIDTH) == expected_kinds
    assert set(STAGE_BY_KIND) == expected_kinds
    assert set(frontend_meta) == expected_kinds
    for kind in sorted(expected_kinds):
        fe_stage, fe_width = frontend_meta[kind]
        assert STAGE_BY_KIND[kind] == fe_stage, f"stage mismatch for {kind}: {STAGE_BY_KIND[kind]} != {fe_stage}"
        assert DISPLAY_WIDTH[kind] == fe_width, f"width mismatch for {kind}: {DISPLAY_WIDTH[kind]} != {fe_width}"


def test_readiness_next_actions_are_all_mcp_exposed():
    readiness_path = ROOT / "src" / "flowdraft" / "readiness.py"
    tree = ast.parse(readiness_path.read_text(encoding="utf-8"), filename=str(readiness_path))
    referenced: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func_name = (
            node.func.id
            if isinstance(node.func, ast.Name)
            else node.func.attr
            if isinstance(node.func, ast.Attribute)
            else None
        )
        if func_name != "NextAction":
            continue
        op_node = next((kw.value for kw in node.keywords if kw.arg == "operation"), None)
        if op_node is None and node.args:
            op_node = node.args[0]
        assert isinstance(op_node, ast.Constant) and isinstance(op_node.value, str), (
            f"NextAction.operation must be a static string literal at line {node.lineno}"
        )
        referenced.add(op_node.value)

    assert referenced, "expected NextAction(operation=...) declarations in readiness.py"
    missing_from_catalog = referenced - set(CATALOG)
    assert not missing_from_catalog, f"NextAction operations missing from CATALOG: {sorted(missing_from_catalog)}"
    missing_from_mcp = referenced - set(MCP_EXPOSED_OPS)
    assert not missing_from_mcp, f"NextAction operations missing from MCP_EXPOSED_OPS: {sorted(missing_from_mcp)}"


def test_docs_operation_count_matches_registry():
    expected = len(CATALOG)
    pattern = re.compile(r"\b(\d+)\s*(?:(?:个[^\s，。、）\)]{0,6})?操作|operations\b)", re.IGNORECASE)
    for rel_path in ("README.md", "AGENTS.md", ".pm/charter.md"):
        if rel_path != "README.md" and not (ROOT / rel_path).exists():
            continue
        text = (ROOT / rel_path).read_text(encoding="utf-8")
        counts = [int(m.group(1)) for m in pattern.finditer(text) if int(m.group(1)) >= 40]
        assert counts, f"expected operation count (>= 40) in {rel_path}"
        mismatched = [c for c in counts if c != expected]
        assert not mismatched, f"{rel_path} operation counts {mismatched} != len(CATALOG) ({expected})"
