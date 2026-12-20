"""Regression tests for M14 (v6 context engineering, role-tagged references & contract grounding)."""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from flowdraft.application import StudioService
from flowdraft.compiler import PromptCompiler
from flowdraft.context import DesignContextCompiler
from flowdraft.contracts import (
    BatchTransformRequest,
    FeedbackPin,
    IterateRequest,
    PlanExploreRequest,
    PlanProductRequest,
    PlanPrototypeRequest,
    ProjectSummaryRequest,
    PrototypeRequest,
    ScreenExtent,
    ScreenSpec,
)
from flowdraft.providers import ImageProviderFactory
from flowdraft.repository import SqliteWorkspaceRepository


def _make_svc(tmp_path: Path, monkeypatch) -> StudioService:
    monkeypatch.setenv("FLOWDRAFT_HOME", str(tmp_path))
    monkeypatch.setenv("FLOWDRAFT_PROVIDER", "mock")
    monkeypatch.setenv("FLOWDRAFT_INTELLIGENCE", "mock")
    repo = SqliteWorkspaceRepository(tmp_path / "studio.sqlite3")
    return StudioService(repo, ImageProviderFactory())


def _dummy_png(path: Path, color: tuple[int, int, int] = (240, 244, 248)) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (390, 844), color).save(path)
    return str(path)


def test_m14_prototype_preserves_page_actions_navigation_shell_and_ref_manifest(tmp_path: Path, monkeypatch):
    svc = _make_svc(tmp_path, monkeypatch)
    try:
        planned = svc.plan_product(PlanProductRequest(idea="极简手冲咖啡计时与豆单记录", create_project=True))
        project = svc.repo.get_project(planned["project"].id)
        pages = svc.repo.list_pages(project.id)
        assert pages

        # Anchor a style + create a reference screen
        anchor_img = _dummy_png(tmp_path / "anchor.png", (248, 250, 252))
        ref_img = _dummy_png(tmp_path / "nav_ref.png", (245, 247, 250))
        anchor = svc.repo.create_artboard(
            project_id=project.id,
            parent_id=None,
            job_id=None,
            kind="exploration",
            name="风格锚点",
            image_path=anchor_img,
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
        style = svc.repo.create_style(project.id, "极简仪器风", anchor.id, "Clean light UI", ["#F8FAFC", "#2563EB"])
        svc.repo.set_active_style(project.id, style.id)
        nav_ref = svc.repo.create_artboard(
            project_id=project.id,
            parent_id=None,
            job_id=None,
            kind="screen",
            name="今日概览",
            image_path=ref_img,
            source_url=None,
            width=390,
            height=844,
            aspect_ratio="9:16",
            canvas_bg=None,
            prompt="ref",
            x=100,
            y=0,
            metadata={},
            style_id=style.id,
        )

        # 1. Context packet retains key_actions & navigates_to
        ctx = DesignContextCompiler().for_prototype(project, style, [anchor, nav_ref], pages=pages)
        assert any(n["key_actions"] for n in ctx.planned_sitemap_nodes)
        assert any(n["navigates_to"] for n in ctx.planned_sitemap_nodes)
        assert ctx.product.entities_summary
        assert ctx.product.navigation_shells_summary

        # 2. PromptCompiler emits role-tagged manifest, shell lock, domain glossary, and clickable controls
        plan = PromptCompiler().compile_prototype(
            project,
            PrototypeRequest(
                project=project.id,
                screens=[
                    ScreenSpec(
                        name="计划列表",
                        brief="多阶段计划卡片流",
                        extent=ScreenExtent.SCROLL,
                        key_actions=["筛选分类", "查看详情"],
                        navigates_to=["任务详情", "今日概览"],
                        active_nav_item="计划列表",
                        forbidden_elements=["浮动广告条"],
                    )
                ],
                mode="single",
                execute=False,
            ),
            style,
            anchor,
            extra_refs=[nav_ref],
            pages=pages,
        )
        prompt = plan.tasks[0].prompt
        assert "VISUAL REFERENCE MANIFEST:" in prompt
        assert "Reference Image 1 [STYLE_ANCHOR:" in prompt
        assert "Reference Image 2 [NAV_SHELL:" in prompt
        assert "NAVIGATION SHELL LOCK:" in prompt
        assert "DOMAIN DATA & GLOSSARY:" in prompt
        assert "MUST render clickable controls: 筛选分类, 查看详情" in prompt
        assert "ACTIVE highlighted nav item: '计划列表'" in prompt
        assert "FORBIDDEN on this screen: 浮动广告条" in prompt

        # 3. plan_prototype(pages=[...], execute_generation=False) propagates actions/navs without dropping
        res = svc.plan_prototype(PlanPrototypeRequest(project=project.id, pages=[pages[0].id], execute_generation=False))
        assert res["plan"].screens[0].key_actions
        assert res["plan"].screens[0].navigates_to
    finally:
        svc.repo.close()


def test_m14_iterate_and_batch_transform_eliminate_image1_style_conflict(tmp_path: Path, monkeypatch):
    svc = _make_svc(tmp_path, monkeypatch)
    try:
        project = svc.repo.create_project("测试产品", "极简工具", "mobile", [])
        anchor = svc.repo.create_artboard(
            project_id=project.id,
            parent_id=None,
            job_id=None,
            kind="exploration",
            name="新风格锚点",
            image_path=_dummy_png(tmp_path / "new_style.png", (15, 23, 42)),
            source_url=None,
            width=390,
            height=844,
            aspect_ratio="9:16",
            canvas_bg=None,
            prompt="new style",
            x=0,
            y=0,
            metadata={},
        )
        new_style = svc.repo.create_style(project.id, "深色仪器风", anchor.id, "Dark matte UI", ["#0F172A", "#10B981"])
        svc.repo.set_active_style(project.id, new_style.id)

        old_a = svc.repo.create_artboard(
            project_id=project.id,
            parent_id=None,
            job_id=None,
            kind="screen",
            name="首页",
            image_path=_dummy_png(tmp_path / "old_a.png", (250, 250, 250)),
            source_url=None,
            width=390,
            height=844,
            aspect_ratio="9:16",
            canvas_bg=None,
            prompt="old a",
            x=100,
            y=0,
            metadata={},
            style_id="sty_old",
        )
        old_b = svc.repo.create_artboard(
            project_id=project.id,
            parent_id=None,
            job_id=None,
            kind="screen",
            name="详情",
            image_path=_dummy_png(tmp_path / "old_b.png", (245, 245, 245)),
            source_url=None,
            width=390,
            height=844,
            aspect_ratio="9:16",
            canvas_bg=None,
            prompt="old b",
            x=500,
            y=0,
            metadata={},
            style_id="sty_old",
        )

        compiler = PromptCompiler()
        # Iterate on drifted screen: Image 1 = ITERATE_PARENT, Image 2 = STYLE_ANCHOR, no contradictory Image 1 palette rule
        it_plan = compiler.compile_iterate(
            project,
            old_a,
            IterateRequest(artboard=old_a.id, pins=[FeedbackPin(x_pct=50, y_pct=80, comment="加大主按钮")], execute=False),
            style=new_style,
            anchor_board=anchor,
            protected_hotspots=["底部导航 -> 详情"],
        )
        it_task = it_plan.tasks[0]
        assert len(it_task.reference_paths) == 2
        assert "Reference Image 1 [ITERATE_PARENT: 首页]" in it_task.prompt
        assert "Reference Image 2 [STYLE_ANCHOR: 新风格锚点]" in it_task.prompt
        assert "Inherit color palette, typography scale, corner radius, icon stroke, and surface treatment from Reference Image 1" not in it_task.prompt
        assert "PRESERVE EXISTING INTERACTIVE CONTROLS" in it_task.prompt

        # Batch transform sheet restyling drifted screens: Image 1 = STYLE_ANCHOR, Image 2/3 = ITERATE_PARENT
        bt_plan = compiler.compile_batch_transform(
            project,
            [old_a, old_b],
            BatchTransformRequest(project=project.id, artboards=[old_a.id, old_b.id], change="统一换肤", mode="sheet", execute=False),
            style=new_style,
            anchor_board=anchor,
        )
        bt_task = bt_plan.tasks[0]
        assert len(bt_task.reference_paths) == 3
        assert "Reference Image 1 [STYLE_ANCHOR: 新风格锚点]" in bt_task.prompt
        assert "Reference Image 2 [ITERATE_PARENT: 首页]" in bt_task.prompt
        assert "Reference Image 3 [ITERATE_PARENT: 详情]" in bt_task.prompt
        assert "transformed version of Reference Image 2 ('首页')" in bt_task.prompt
        assert "transformed version of Reference Image 3 ('详情')" in bt_task.prompt
    finally:
        svc.repo.close()


def test_m14_artboard_analysis_injects_page_contract_and_flow_audit_unblocks_8_screens(tmp_path: Path, monkeypatch):
    svc = _make_svc(tmp_path, monkeypatch)
    try:
        planned = svc.plan_product(PlanProductRequest(idea="手冲咖啡记录", create_project=True))
        project = svc.repo.get_project(planned["project"].id)
        pages = svc.repo.list_pages(project.id)
        boards = []
        for i in range(6):
            b = svc.repo.create_artboard(
                project_id=project.id,
                parent_id=None,
                job_id=None,
                kind="screen",
                name=pages[0].name if i == 0 else f"页面{i}",
                image_path=_dummy_png(tmp_path / f"s{i}.png"),
                source_url=None,
                width=390,
                height=844,
                aspect_ratio="9:16",
                canvas_bg=None,
                prompt=f"p{i}",
                x=i * 100,
                y=0,
                metadata={},
                page_id=pages[0].id if i == 0 else None,
            )
            boards.append(b)
        style = svc.repo.create_style(project.id, "极简风", boards[0].id, "Clean", ["#FFFFFF"])
        compiler = DesignContextCompiler()

        ana_ctx = compiler.for_artboard_analysis(project, boards[0], boards, pages=pages, style=style)
        assert ana_ctx.page_contract is not None
        assert ana_ctx.page_contract["id"] == pages[0].id
        assert ana_ctx.page_contract["key_actions"] == list(pages[0].key_actions)
        assert ana_ctx.style is not None and ana_ctx.style.name == "极简风"

        audit_ctx = compiler.for_flow_audit(project, style, boards, [])
        assert len(audit_ctx.screens) == 6

        # M18: auto-derive active_nav_item & forbidden_elements from navigation_shells
        from flowdraft.contracts import PlannedScreenItem
        from flowdraft.readiness import _quality_warnings
        from flowdraft.serialization import compact_tool_result

        root_spec = svc._build_screen_spec(
            project,
            PlannedScreenItem(name="今日概览", role="home", brief="首页", extent=ScreenExtent.VIEWPORT),
        )
        assert root_spec.active_nav_item == "今日概览"
        assert root_spec.forbidden_elements == []
        detail_spec = svc._build_screen_spec(
            project,
            PlannedScreenItem(name="任务详情", role="detail", brief="详情", extent=ScreenExtent.SCROLL),
        )
        assert detail_spec.active_nav_item is None
        assert "bottom tab bar" in detail_spec.forbidden_elements
        secondary_list_spec = svc._build_screen_spec(
            project,
            PlannedScreenItem(name="配方列表", role="feed", brief="二级配方列表", extent=ScreenExtent.SCROLL),
        )
        assert secondary_list_spec.active_nav_item is None
        assert "bottom tab bar" in secondary_list_spec.forbidden_elements

        # M18: missing_triggers & contract_violations surface in quality_warnings and compact_tool_result
        b0 = svc.repo.update_artboard(
            boards[0].id,
            semantic={
                "screen_role": "home",
                "summary": "首页",
                "critique": {"score": 8.5, "strengths": [], "issues": []},
                "missing_triggers": ["新建计划按钮"],
                "contract_violations": ["底部高亮 Tab 错误"],
            },
        )
        svc.repo.set_page_primary(pages[0].id, b0.id, status="reviewed")
        warnings = _quality_warnings(svc.repo.list_pages(project.id), {b0.id: b0})
        assert len(warnings) == 1
        assert warnings[0]["missing_triggers"] == ["新建计划按钮"]
        assert warnings[0]["contract_violations"] == ["底部高亮 Tab 错误"]
        compacted = compact_tool_result("ai.analyze_artboard", {"semantic": b0.semantic})
        assert compacted["semantic"]["missing_triggers"] == ["新建计划按钮"]
        assert compacted["semantic"]["contract_violations"] == ["底部高亮 Tab 错误"]

        # M19: PlanExploreRequest supports individual anti-bleed mode
        exp_ind = svc.plan_explore(PlanExploreRequest(project=project.id, count=2, mode="individual", execute_generation=False))
        assert len(exp_ind["plan"].directions) == 2

        # M19: _resolve_style prefers layout-neutral system_board (Style Tile) over business screen anchor
        svc.repo.set_active_style(project.id, style.id)
        _, resolved_before = svc._resolve_style(svc.repo.get_project(project.id), None)
        assert resolved_before is not None and resolved_before.id == style.anchor_artboard_id
        tile = svc.repo.create_artboard(
            project_id=project.id,
            parent_id=style.anchor_artboard_id,
            job_id=None,
            kind="system_board",
            name="风格基准砖",
            image_path=_dummy_png(tmp_path / "style_tile.png"),
            source_url=None,
            width=1200,
            height=900,
            aspect_ratio="4:3",
            canvas_bg="#F8F9FB",
            prompt="style tile",
            x=0,
            y=1000,
            metadata={},
            style_id=style.id,
        )
        _, resolved_after = svc._resolve_style(svc.repo.get_project(project.id), None)
        assert resolved_after is not None and resolved_after.id == tile.id

        # M19: readiness emits executable ai.plan_iterate self-heal action for contract violations
        summary = svc.project_summary(ProjectSummaryRequest(project=project.id))
        heal_steps = [s for s in summary["next_recommended_steps"] if s["operation"] == "ai.plan_iterate"]
        assert heal_steps, "expected self-heal ai.plan_iterate action for contract violations"
        assert heal_steps[0]["mode"] == "review"
        assert heal_steps[0]["payload"]["artboard"] == b0.id
    finally:
        svc.repo.close()
