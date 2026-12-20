"""Regression tests for M15 (first-class UserFlow, DesignLinter, DesignContextGraph & FlowSliceReadiness)."""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from flowdraft.context_graph import DesignContextGraph
from flowdraft.operations import Workbench
from flowdraft.providers import ImageProviderFactory
from flowdraft.repository import SqliteWorkspaceRepository


def _make_wb(tmp_path: Path, monkeypatch) -> tuple[Workbench, SqliteWorkspaceRepository]:
    monkeypatch.setenv("FLOWDRAFT_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("FLOWDRAFT_DB", str(tmp_path / "studio.sqlite3"))
    monkeypatch.setenv("FLOWDRAFT_OUTPUT", str(tmp_path / "files"))
    monkeypatch.setenv("FLOWDRAFT_PROVIDER", "mock")
    monkeypatch.setenv("FLOWDRAFT_INTELLIGENCE", "mock")
    repo = SqliteWorkspaceRepository()
    return Workbench(repo, ImageProviderFactory()), repo


def _png(path: Path, color: tuple[int, int, int] = (240, 244, 248)) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (390, 844), color).save(path)
    return str(path)


def test_m15_user_flow_crud_bootstrap_and_design_linter(tmp_path: Path, monkeypatch):
    wb, repo = _make_wb(tmp_path, monkeypatch)
    try:
        assert repo.schema_version == 8
        planned = wb.invoke("ai.plan_product", {"idea": "极简手冲咖啡计时与豆单记录", "create_project": True})
        proj_id = planned["project"].id

        # Auto-bootstrapped first-class UserFlows from ProductSpec.journeys
        flows = wb.invoke("flow.list", {"project": proj_id})
        assert len(flows) >= 1
        assert flows[0].priority == "P0"
        assert len(flows[0].transitions) >= 1

        pages = wb.invoke("page.list", {"project": proj_id})
        p0, p1, p2 = pages[0], pages[1], pages[2]

        # Upsert a branching flow with missing guard -> DesignLinter flags DECISION_BRANCH_MISSING_GUARD
        flw = wb.invoke(
            "flow.upsert",
            {
                "project": proj_id,
                "name": "分享拦截闭环",
                "goal": "分享时未登录弹出登录，已登录直接生成海报",
                "priority": "P0",
                "entry_page": p0.id,
                "transitions": [
                    {"source_page": p0.id, "target_page": p1.id, "action_label": "分享到社区", "condition": ""},
                    {"source_page": p0.id, "target_page": p2.id, "action_label": "分享到社区", "condition": "logged_in"},
                    {"source_page": p2.id, "target_page": p0.id, "action_label": "导出海报", "condition": ""},
                ],
            },
        )
        assert flw.id.startswith("flw_")
        assert len(flw.transitions) == 3

        lint_bad = wb.invoke("design.lint", {"project": proj_id})
        assert lint_bad["passed"] is False
        assert any(i["code"] == "DECISION_BRANCH_MISSING_GUARD" for i in lint_bad["issues"])
        assert any(i["code"] == "ACTION_UNDECLARED_ON_PAGE" for i in lint_bad["issues"])

        # Fix guard conditions -> lint passes with 0 errors
        wb.invoke(
            "flow.upsert",
            {
                "project": proj_id,
                "flow": flw.id,
                "name": "分享拦截闭环",
                "goal": "分享时未登录弹出登录，已登录直接生成海报",
                "priority": "P0",
                "entry_page": p0.id,
                "transitions": [
                    {"source_page": p0.id, "target_page": p1.id, "action_label": "分享到社区", "condition": "!logged_in", "data_payload": ["recipe_id"]},
                    {"source_page": p0.id, "target_page": p2.id, "action_label": "分享到社区", "condition": "logged_in", "data_payload": ["recipe_id"]},
                ],
            },
        )
        lint_ok = wb.invoke("design.lint", {"project": proj_id})
        assert lint_ok["passed"] is True
        assert lint_ok["error_count"] == 0

        # Delete flow cleanly
        deleted = wb.invoke("flow.delete", {"flow": flw.id})
        assert deleted["deleted"] == flw.id
    finally:
        repo.close()


def test_m15_context_graph_slices_refs_impact_and_flow_readiness(tmp_path: Path, monkeypatch):
    wb, repo = _make_wb(tmp_path, monkeypatch)
    try:
        planned = wb.invoke("ai.plan_product", {"idea": "极简手冲咖啡计时", "create_project": True})
        proj_id = planned["project"].id
        pages = wb.invoke("page.list", {"project": proj_id})
        p0, p1 = pages[0], pages[1]

        # Anchor style + bind p0 primary artboard
        anchor = repo.create_artboard(
            project_id=proj_id,
            parent_id=None,
            job_id=None,
            kind="exploration",
            name="风格锚点",
            image_path=_png(tmp_path / "anchor.png"),
            source_url=None,
            width=390,
            height=844,
            aspect_ratio="9:16",
            canvas_bg=None,
            prompt="anchor",
            x=0,
            y=0,
            metadata={},
        )
        style = repo.create_style(proj_id, "极简风", anchor.id, "Clean", ["#F8FAFC"])
        repo.set_active_style(proj_id, style.id)
        b0 = repo.create_artboard(
            project_id=proj_id,
            parent_id=None,
            job_id=None,
            kind="screen",
            name=p0.name,
            image_path=_png(tmp_path / "p0.png"),
            source_url=None,
            width=390,
            height=844,
            aspect_ratio="9:16",
            canvas_bg=None,
            prompt="p0",
            x=200,
            y=0,
            metadata={},
            page_id=p0.id,
            style_id=style.id,
        )
        repo.set_page_primary(p0.id, b0.id, status="designed")

        flw = wb.invoke(
            "flow.upsert",
            {
                "project": proj_id,
                "name": "主路径",
                "goal": "从首页进列表",
                "priority": "P0",
                "entry_page": p0.id,
                "transitions": [{"source_page": p0.id, "target_page": p1.id, "action_label": "查看计划"}],
            },
        )

        project = repo.get_project(proj_id)
        graph = DesignContextGraph(
            project,
            repo.list_pages(proj_id),
            repo.list_user_flows(proj_id),
            repo.list_styles(proj_id),
            repo.list_artboards(proj_id),
            repo.list_prototype_links(proj_id),
        )

        # Screen slice & deterministic reference resolution for p1 (inherits STYLE_ANCHOR + NAV_SHELL/FLOW_PREDECESSOR)
        s_slice = graph.screen_slice(p1.id)
        assert len(s_slice.incoming_transitions) >= 1
        roles = [r.role for r in s_slice.recommended_refs]
        assert "STYLE_ANCHOR" in roles
        assert any(r in roles for r in ("NAV_SHELL", "FLOW_PREDECESSOR"))

        # Flow slice shows 1 missing transition before grounding
        f_slice = graph.flow_slice(flw.id)
        assert f_slice.transitions_total == 1
        assert f_slice.grounded_transitions == 0
        assert len(f_slice.missing_transitions) == 1

        # Impact radius for flow_id
        impact = graph.impact_radius(flow_id=flw.id)
        assert p0.id in impact["page_ids"] and p1.id in impact["page_ids"]
        assert b0.id in impact["artboard_ids"]

        # project.summary exposes flow_slices (S1-S4) and G1 flow_count/lint_errors
        summary = wb.invoke("project.summary", {"project": proj_id})
        g1 = next(g for g in summary["readiness"]["gates"] if g["key"] == "G1")
        assert g1["evidence"]["flow_count"] >= 1
        assert g1["evidence"]["lint_errors"] == 0
        assert summary["readiness"]["flow_slices"]
        sl = next(s for s in summary["readiness"]["flow_slices"] if s["flow_id"] == flw.id)
        assert sl["s1_blueprint"] == "passed"
        assert sl["s2_visual"] == "partial"
        assert p1.name in sl["missing_pages"]
    finally:
        repo.close()


def test_m20_page_blueprint_persistence_state_tiering_and_overlay_lint(tmp_path: Path, monkeypatch):
    wb, repo = _make_wb(tmp_path, monkeypatch)
    try:
        planned = wb.invoke("ai.plan_product", {"idea": "手冲咖啡计时与配方", "create_project": True})
        proj_id = planned["project"].id
        pages = wb.invoke("page.list", {"project": proj_id})
        host_page = pages[0]

        # 1. Overlay page with missing host_screen triggers OVERLAY_HOST_MISSING lint error
        bad_overlay = wb.invoke(
            "page.upsert",
            {
                "project": proj_id,
                "name": "粉水比调节抽屉",
                "module": "核心工作台",
                "role": "modal",
                "brief": "调节粉量与总注水量",
                "blueprint": {
                    "surface_type": "bottom_sheet",
                    "host_screen": "不存在的宿主页",
                    "states": [
                        {"key": "adjusting", "title": "参数调节中", "category": "business", "requires_artboard": True},
                        {"key": "loading", "title": "通用加载", "category": "data", "requires_artboard": False, "pattern_ref": "standard_skeleton"},
                    ],
                },
            },
        )
        assert bad_overlay.blueprint is not None
        assert bad_overlay.blueprint["surface_type"] == "bottom_sheet"
        lint_bad = wb.invoke("design.lint", {"project": proj_id})
        assert any(i["code"] == "OVERLAY_HOST_MISSING" for i in lint_bad["issues"])

        # 2. Fix host_screen -> lint passes & G4 state tiering skips pattern-covered loading state
        fixed_overlay = wb.invoke(
            "page.upsert",
            {
                "project": proj_id,
                "page": bad_overlay.id,
                "name": "粉水比调节抽屉",
                "module": "核心工作台",
                "role": "modal",
                "brief": "调节粉量与总注水量",
                "blueprint": {
                    "surface_type": "bottom_sheet",
                    "host_screen": host_page.name,
                    "zones": [{"zone": "main_content", "layout": "2-col slider", "content_copy": ["15g / 225g"], "triggers": ["应用参数"]}],
                    "states": [
                        {"key": "adjusting", "title": "参数调节中", "category": "business", "requires_artboard": True},
                        {"key": "loading", "title": "通用加载", "category": "data", "requires_artboard": False, "pattern_ref": "standard_skeleton"},
                    ],
                },
            },
        )
        lint_ok = wb.invoke("design.lint", {"project": proj_id})
        assert not any(i["code"] == "OVERLAY_HOST_MISSING" for i in lint_ok["issues"])

        req_states, pat_states = fixed_overlay.artboard_required_states()
        assert [k for k, _ in req_states] == ["adjusting"]
        assert pat_states == ["loading"]
    finally:
        repo.close()
