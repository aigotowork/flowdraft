"""Regression tests for M22 (v7 DesignBlock, DesignReview, COMPONENT_PATTERN & inspect.design_memory)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from mcp.types import ImageContent, TextContent
from PIL import Image

from flowdraft.mcp_server import create_mcp_server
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


def _png(path: Path, color: tuple[int, int, int] = (242, 240, 236)) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (390, 844), color).save(path)
    return str(path)


def test_m22_design_blocks_reviews_component_pattern_and_handoff(tmp_path: Path, monkeypatch):
    wb, repo = _make_wb(tmp_path, monkeypatch)
    try:
        assert repo.schema_version == 8
        planned = wb.invoke("ai.plan_product", {"idea": "复杂咖啡手冲与豆单烘焙管理平台", "create_project": True})
        proj_id = planned["project"].id
        pages = wb.invoke("page.list", {"project": proj_id})
        p0, p1 = pages[0], pages[1]

        anchor = repo.create_artboard(
            project_id=proj_id,
            parent_id=None,
            job_id=None,
            kind="exploration",
            name="风格锚点",
            image_path=_png(tmp_path / "anchor.png", (248, 246, 242)),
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
        style = repo.create_style(proj_id, "暖纸仪器风", anchor.id, "Warm paper craft", ["#F8F6F2", "#B45309"])
        repo.set_active_style(proj_id, style.id)

        block_truth = repo.create_artboard(
            project_id=proj_id,
            parent_id=None,
            job_id=None,
            kind="screen",
            name="配方卡视觉真源",
            image_path=_png(tmp_path / "block_truth.png", (235, 228, 218)),
            source_url=None,
            width=390,
            height=844,
            aspect_ratio="9:16",
            canvas_bg=None,
            prompt="truth",
            x=420,
            y=0,
            metadata={},
            page_id=p0.id,
            style_id=style.id,
        )
        repo.set_page_primary(p0.id, block_truth.id, status="reviewed")

        # 1. Create canonical DesignBlock bound to entity + visual truth artboard
        blk = wb.invoke(
            "block.upsert",
            {
                "project": proj_id,
                "name": "冲煮配方卡片",
                "category": "business_block",
                "description": "展示豆种、粉水比与一键冲煮入口的核心业务块",
                "bound_entities": ["冲煮配方"],
                "slots": ["bean_title", "ratio_badge", "brew_cta"],
                "variants": ["compact", "featured"],
                "states": ["default", "selected"],
                "usage_rules": "卡片左上角固定豆名，右下角固定开始冲煮按钮",
                "reference_artboard": block_truth.id,
                "status": "canonical",
            },
        )
        assert blk.id.startswith("blk_")
        assert blk.reference_artboard_id == block_truth.id
        assert len(wb.invoke("block.list", {"project": proj_id})) == 1

        # 2. Reference block in p1 PageBlueprint
        wb.invoke(
            "page.upsert",
            {
                "project": proj_id,
                "page": p1.id,
                "name": p1.name,
                "module": p1.module,
                "role": p1.role,
                "brief": p1.brief,
                "blueprint": {"used_blocks": [blk.name]},
            },
        )

        # 3. Record persistent design decision + open critique
        dec = wb.invoke(
            "review.record",
            {
                "project": proj_id,
                "summary": "全站数字参数统一使用等宽字体并保留留白呼吸感",
                "kind": "directive",
                "author": "human",
                "rationale": "多轮对比后确认等宽数字显著提升读数效率",
            },
        )
        crit = wb.invoke(
            "review.record",
            {
                "project": proj_id,
                "artboard": block_truth.id,
                "summary": "右上角筛选标签对比度偏低",
                "kind": "critique",
                "severity": "high",
                "x_pct": 82.0,
                "y_pct": 12.0,
            },
        )
        assert dec.id.startswith("rev_")
        assert crit.page_id == p0.id

        # 4. Dry-run studio.prototype on p1 -> verifies COMPONENT_PATTERN ref + decision injection
        proto_plan = wb.invoke(
            "studio.prototype",
            {
                "project": proj_id,
                "screens": [{"name": p1.name, "brief": p1.brief}],
                "mode": "single",
                "execute": False,
            },
        )["plan"]
        prompt = proto_plan.tasks[0].prompt
        assert "COMPONENT_PATTERN" in prompt
        assert "冲煮配方卡片" in prompt
        assert "PERSISTED DESIGN DECISIONS" in prompt
        assert "全站数字参数统一使用等宽字体" in prompt
        assert block_truth.image_path in proto_plan.tasks[0].reference_paths

        # 5. Dry-run studio.iterate on block_truth -> verifies active decisions injected
        iter_plan = wb.invoke(
            "studio.iterate",
            {
                "artboard": block_truth.id,
                "change": "提高右上角筛选标签对比度",
                "execute": False,
            },
        )["plan"]
        assert "PERSISTED DESIGN DECISIONS" in iter_plan.tasks[0].prompt

        # 6. Resolve critique & verify project.summary + handoff.json export
        resolved = wb.invoke("review.resolve", {"review": crit.id, "status": "resolved", "resolved_by_artboard": block_truth.id})
        assert resolved.status == "resolved"
        assert resolved.resolved_by_artboard_id == block_truth.id

        summary = wb.invoke("project.summary", {"project": proj_id})
        assert summary["design_memory"]["canonical_blocks"] == 1
        assert summary["design_memory"]["active_decisions"] == 1
        assert summary["design_memory"]["open_critiques"] == 0

        exp = wb.invoke("prototype.export", {"project": proj_id})
        handoff = json.loads(Path(exp["handoff_path"]).read_text(encoding="utf-8"))
        assert len(handoff["design_graph"]["design_blocks"]) == 1
        assert handoff["design_graph"]["design_blocks"][0]["name"] == "冲煮配方卡片"
        assert len(handoff["design_graph"]["design_decisions"]) == 2

        # 7. MCP inspect__design_memory + block__upsert + review__record
        server = create_mcp_server(wb)
        mem_res = asyncio.run(
            server.call_tool(
                "inspect__design_memory",
                {"project": proj_id, "compare_artboards": [block_truth.id], "include_block_images": True},
            )
        )
        assert not mem_res.is_error
        assert isinstance(mem_res.content[0], TextContent)
        assert any(isinstance(c, ImageContent) for c in mem_res.content[1:])
        mem_data = json.loads(mem_res.content[0].text)
        assert mem_data["blocks_count"] == 1
        assert mem_data["active_decisions_count"] == 1
        assert mem_data["resolved_reviews_count"] == 1

        rec_res = asyncio.run(
            server.call_tool(
                "review__record",
                {"project": proj_id, "summary": "移动端主按钮固定高度 48px", "kind": "directive", "author": "agent"},
            )
        )
        assert not rec_res.is_error
        rec_data = json.loads(rec_res.content[0].text)
        assert rec_data["ok"] is True
        assert rec_data["id"].startswith("rev_")
    finally:
        repo.close()


def test_m25_desktop_geometry_context_budget_hydration_and_batch_analyze(tmp_path: Path, monkeypatch):
    wb, repo = _make_wb(tmp_path, monkeypatch)
    try:
        # F-3: ai.plan_product hydrates initial PageBlueprint & aligns default flows -> 0 lint warnings
        planned = wb.invoke(
            "ai.plan_product",
            {"idea": "跨平台摄影后期与胶片调色工作台", "platform": "desktop", "create_project": True},
        )
        proj_id = planned["project"].id
        pages = wb.invoke("page.list", {"project": proj_id})
        assert all(p.blueprint is not None for p in pages)
        lint_init = wb.invoke("design.lint", {"project": proj_id})
        assert not any(i["code"] == "ACTION_UNDECLARED_ON_PAGE" for i in lint_init["issues"])

        # F-1 & F-2 & F-6: desktop scroll -> 4:5 (not 1:2); desktop multi-screen auto -> individual; dedup actions
        plan_multi = wb.invoke(
            "studio.prototype",
            {
                "project": proj_id,
                "screens": [
                    {"name": pages[0].name, "brief": "主工作台", "extent": "scroll", "key_actions": ["导出", "导出", "撤销"]},
                    {"name": pages[1].name, "brief": "调色预设", "extent": "viewport", "key_actions": ["应用预设"]},
                ],
                "mode": "auto",
                "execute": False,
            },
        )["plan"]
        assert len(plan_multi.tasks) == 2
        assert plan_multi.tasks[0].aspect_ratio == "4:5"
        assert plan_multi.tasks[0].kind == "screen"
        assert "at most ONE primary solid CTA" in plan_multi.tasks[0].prompt

        # F-7 & F-8: page.adopt on unanalyzed board returns needs_semantic_analysis=True; concurrent batch analyze works
        b0 = repo.create_artboard(
            project_id=proj_id,
            parent_id=None,
            job_id=None,
            kind="screen",
            name=pages[0].name,
            image_path=_png(tmp_path / "d0.png"),
            source_url=None,
            width=1440,
            height=900,
            aspect_ratio="16:9",
            canvas_bg=None,
            prompt="d0",
            x=0,
            y=0,
            metadata={},
            page_id=pages[0].id,
        )
        b1 = repo.create_artboard(
            project_id=proj_id,
            parent_id=None,
            job_id=None,
            kind="screen",
            name=pages[1].name,
            image_path=_png(tmp_path / "d1.png"),
            source_url=None,
            width=1440,
            height=900,
            aspect_ratio="16:9",
            canvas_bg=None,
            prompt="d1",
            x=1500,
            y=0,
            metadata={},
            page_id=pages[1].id,
        )
        adopt_res = wb.invoke("page.adopt", {"artboard": b0.id, "page": pages[0].id, "approve": True})
        assert adopt_res["needs_semantic_analysis"] is True
        assert "ai.analyze_artboard" in adopt_res["next_hint"]

        batch_res = wb.invoke("artboard.batch", {"project": proj_id, "artboards": [b0.id, b1.id], "action": "analyze"})
        assert batch_res["count"] == 2

        # F-4: project.summary(detail='index') stays compact and includes design_memory + capped warnings/steps
        idx_summary = wb.invoke("project.summary", {"project": proj_id, "detail": "index"})
        assert "design_memory" in idx_summary
        assert len(idx_summary["quality_warnings"]) <= 3
        assert len(idx_summary["next_recommended_steps"]) <= 3
        assert len(json.dumps(idx_summary, ensure_ascii=False).encode("utf-8")) < 6000

        # F-5: inspect.design_memory includes attached_images mapping
        server = create_mcp_server(wb)
        mem_res = asyncio.run(
            server.call_tool("inspect__design_memory", {"project": proj_id, "compare_artboards": [b0.id, b1.id]})
        )
        assert not mem_res.is_error
        mem_data = json.loads(mem_res.content[0].text)
        assert len(mem_data["attached_images"]) == 2
        assert mem_data["attached_images"][0]["artboard_id"] == b0.id
    finally:
        repo.close()


def test_m27_state_whitelist_overlay_host_mobile_3up_ratio_and_iterate_violations(tmp_path: Path, monkeypatch):
    wb, repo = _make_wb(tmp_path, monkeypatch)
    try:
        planned = wb.invoke(
            "ai.plan_product",
            {"idea": "户外徒步路线发现、离线轨迹导航与路标打卡 App", "platform": "mobile", "create_project": True},
        )
        proj_id = planned["project"].id
        pages = wb.invoke("page.list", {"project": proj_id})
        p0, p1, p2 = pages[0], pages[1], pages[2]

        anchor = repo.create_artboard(
            project_id=proj_id,
            parent_id=None,
            job_id=None,
            kind="exploration",
            name="风格锚点",
            image_path=_png(tmp_path / "m27_anchor.png", (240, 244, 240)),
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
        style = repo.create_style(proj_id, "深林地形风", anchor.id, "Forest topo", ["#1B4332", "#F6F5EF"])
        repo.set_active_style(proj_id, style.id)

        # C-3: Mobile 3-screen flow_sheet with scroll never collapses to 1:1 square
        sheet_plan = wb.invoke(
            "studio.prototype",
            {
                "project": proj_id,
                "screens": [
                    {"name": p0.name, "brief": p0.brief, "extent": "scroll"},
                    {"name": p1.name, "brief": p1.brief, "extent": "scroll"},
                    {"name": p2.name, "brief": p2.brief, "extent": "viewport"},
                ],
                "mode": "sheet",
                "execute": False,
            },
        )["plan"]
        assert sheet_plan.tasks[0].aspect_ratio in {"3:2", "16:9"}

        # C-2: bottom_sheet overlay promotes host_screen primary to HOST_BACKGROUND
        host_board = repo.create_artboard(
            project_id=proj_id,
            parent_id=None,
            job_id=None,
            kind="screen",
            name=p0.name,
            image_path=_png(tmp_path / "m27_host.png", (20, 60, 45)),
            source_url=None,
            width=390,
            height=844,
            aspect_ratio="9:16",
            canvas_bg=None,
            prompt="host",
            x=420,
            y=0,
            metadata={},
            page_id=p0.id,
            style_id=style.id,
            semantic={"summary": "导航", "contract_violations": ["蓝标位置与偏航虚线不一致"], "missing_triggers": ["收起"]},
        )
        repo.set_page_primary(p0.id, host_board.id, status="reviewed")
        sheet_page = wb.invoke(
            "page.upsert",
            {
                "project": proj_id,
                "name": "路标打卡抽屉",
                "module": "行中",
                "role": "bottom_sheet",
                "brief": "快速选择打卡类型并保存",
                "blueprint": {"surface_type": "bottom_sheet", "host_screen": p0.name},
            },
        )
        overlay_plan = wb.invoke(
            "studio.prototype",
            {
                "project": proj_id,
                "screens": [{"name": sheet_page.name, "brief": sheet_page.brief}],
                "mode": "single",
                "execute": False,
            },
        )["plan"]
        assert "Reference Image 1 [HOST_BACKGROUND:" in overlay_plan.tasks[0].prompt
        assert host_board.image_path == overlay_plan.tasks[0].reference_paths[0]

        # C-1: ai.plan_states respects explicit states whitelist strictly
        st_res = wb.invoke(
            "ai.plan_states",
            {"artboard": host_board.id, "states": ["offline_cached", "route_closed"], "execute_generation": False},
        )
        assert [s.state_key for s in st_res["plan"].states] == ["offline_cached", "route_closed"]

        # C-6: for_iterate injects source contract_violations & missing_triggers
        from flowdraft.context import DesignContextCompiler
        it_ctx = DesignContextCompiler().for_iterate(repo.get_project(proj_id), style, host_board, page=p0, idea="修正偏航")
        assert it_ctx.prior_critique is not None
        assert "蓝标位置与偏航虚线不一致" in it_ctx.prior_critique.get("contract_violations", [])
        assert "收起" in it_ctx.prior_critique.get("missing_triggers", [])

        # C-7: HotspotTransition accepts bottom_sheet / drawer / dismiss
        flw = wb.invoke(
            "flow.upsert",
            {
                "project": proj_id,
                "name": "打卡弹层流",
                "entry_page": p0.id,
                "transitions": [
                    {"source_page": p0.id, "target_page": sheet_page.id, "action_label": "打卡", "transition_kind": "bottom_sheet"},
                    {"source_page": sheet_page.id, "target_page": p0.id, "action_label": "关闭", "transition_kind": "dismiss"},
                ],
            },
        )
        assert [t.transition_kind for t in flw.transitions] == ["bottom_sheet", "dismiss"]
    finally:
        repo.close()


def test_m28_design_block_crop_bbox_and_component_pattern_png(tmp_path: Path, monkeypatch):
    wb, repo = _make_wb(tmp_path, monkeypatch)
    try:
        assert repo.schema_version == 8
        planned = wb.invoke("ai.plan_product", {"idea": "极简户外徒步路线与装备卡片", "create_project": True})
        proj_id = planned["project"].id
        pages = wb.invoke("page.list", {"project": proj_id})
        p0, p1 = pages[0], pages[1]

        src_img = _png(tmp_path / "m28_full.png", (28, 72, 54))
        board = repo.create_artboard(
            project_id=proj_id,
            parent_id=None,
            job_id=None,
            kind="screen",
            name=p0.name,
            image_path=src_img,
            source_url=None,
            width=390,
            height=844,
            aspect_ratio="9:16",
            canvas_bg=None,
            prompt="src",
            x=0,
            y=0,
            metadata={},
            page_id=p0.id,
        )
        repo.set_page_primary(p0.id, board.id, status="reviewed")

        blk = wb.invoke(
            "block.upsert",
            {
                "project": proj_id,
                "name": "海拔剖面卡片",
                "category": "business_block",
                "bound_entities": ["路线"],
                "slots": ["elevation_chart", "difficulty_badge"],
                "reference_artboard": board.id,
                "crop_bbox": {"x_pct": 10, "y_pct": 40, "w_pct": 80, "h_pct": 25},
                "status": "canonical",
            },
        )
        assert blk.crop_bbox == {"x_pct": 10.0, "y_pct": 40.0, "w_pct": 80.0, "h_pct": 25.0}
        assert blk.crop_image_path is not None and Path(blk.crop_image_path).is_file()
        with Image.open(blk.crop_image_path) as cropped:
            assert cropped.size[0] < 390 and cropped.size[1] < 844

        wb.invoke(
            "page.upsert",
            {
                "project": proj_id,
                "page": p1.id,
                "name": p1.name,
                "module": p1.module,
                "role": p1.role,
                "brief": p1.brief,
                "blueprint": {"used_blocks": [blk.name]},
            },
        )
        plan = wb.invoke(
            "studio.prototype",
            {"project": proj_id, "screens": [{"name": p1.name, "brief": p1.brief}], "mode": "single", "execute": False},
        )["plan"]
        assert blk.crop_image_path in plan.tasks[0].reference_paths
        assert "COMPONENT_PATTERN" in plan.tasks[0].prompt

        # M29: prototype.export emits Tailwind v4 @theme + strict TypeScript design-ir.d.ts
        exp = wb.invoke("prototype.export", {"project": proj_id})
        tw_css = Path(exp["theme_tailwind_path"]).read_text(encoding="utf-8")
        ir_dts = Path(exp["design_ir_ts_path"]).read_text(encoding="utf-8")
        assert "@theme {" in tw_css
        assert "export type PageId =" in ir_dts
        assert "export type DesignBlockName =" in ir_dts
        assert blk.name in ir_dts
        assert exp["theme_tailwind_url"].endswith("/theme.tailwind.css")
        assert exp["design_ir_ts_url"].endswith("/design-ir.d.ts")
    finally:
        repo.close()


def test_m30_staleness_graph_and_incremental_recompile(tmp_path: Path, monkeypatch):
    wb, repo = _make_wb(tmp_path, monkeypatch)
    try:
        assert repo.schema_version == 8
        planned = wb.invoke("ai.plan_product", {"idea": "咖啡烘焙与质检桌面工作台", "create_project": True})
        proj_id = planned["project"].id
        pages = wb.invoke("page.list", {"project": proj_id})
        p0, p1 = pages[0], pages[1]

        blk = wb.invoke(
            "block.upsert",
            {
                "project": proj_id,
                "name": "批次曲线卡",
                "category": "business_block",
                "slots": ["curve", "temp"],
                "status": "canonical",
            },
        )
        wb.invoke(
            "page.upsert",
            {
                "project": proj_id,
                "page": p0.id,
                "name": p0.name,
                "module": p0.module,
                "role": p0.role,
                "brief": p0.brief,
                "blueprint": {"used_blocks": [blk.name]},
            },
        )
        # Render p0 and p1 via studio.prototype so compile_fingerprint is stamped automatically.
        res = wb.invoke(
            "studio.prototype",
            {
                "project": proj_id,
                "screens": [{"name": p0.name, "brief": p0.brief}, {"name": p1.name, "brief": p1.brief}],
                "mode": "single",
                "execute": True,
            },
        )
        assert len(res["artboards"]) >= 2
        stale0 = wb.invoke("design.stale_nodes", {"project": proj_id})
        assert stale0["stale_count"] == 0
        assert stale0["fresh_count"] >= 2

        # Mutate DesignBlock used only by p0 -> only p0 becomes stale with block_changed!
        wb.invoke(
            "block.upsert",
            {
                "project": proj_id,
                "block": blk.id,
                "name": blk.name,
                "category": "business_block",
                "slots": ["curve", "temp", "ror_delta"],
                "status": "canonical",
            },
        )
        stale1 = wb.invoke("design.stale_nodes", {"project": proj_id})
        assert stale1["stale_count"] == 1
        assert stale1["items"][0]["page_id"] == p0.id
        assert "block_changed" in stale1["items"][0]["reasons"]

        # Mutate global directive -> both p0 and p1 flag decision_changed.
        wb.invoke(
            "review.record",
            {"project": proj_id, "kind": "directive", "summary": "所有数据卡片统一采用等宽数字字体"},
        )
        stale2 = wb.invoke("design.stale_nodes", {"project": proj_id})
        assert stale2["stale_count"] == 2
        assert all("decision_changed" in it["reasons"] for it in stale2["items"])

        # Incremental recompile clears staleness to 0.
        rec = wb.invoke("design.recompile_stale", {"project": proj_id})
        assert rec["recompiled_count"] == 2
        stale3 = wb.invoke("design.stale_nodes", {"project": proj_id})
        assert stale3["stale_count"] == 0
    finally:
        repo.close()


def test_m31_async_plan_product_and_analyze_artboard(tmp_path: Path, monkeypatch):
    import time

    wb, repo = _make_wb(tmp_path, monkeypatch)
    try:
        queued = wb.invoke(
            "ai.plan_product",
            {"idea": "面向精酿酒吧的酒单与库存管理系统", "create_project": True, "async_mode": True},
        )
        assert queued["job"].operation == "ai.plan_product"
        assert queued["stream_url"].endswith("/stream")
        proj_id = queued["project"].id
        for _ in range(40):
            j = wb.invoke("job.get", {"job": queued["job"].id})
            if j.status == "completed":
                break
            time.sleep(0.05)
        assert j.status == "completed"
        pages = wb.invoke("page.list", {"project": proj_id})
        assert len(pages) >= 3

        proto = wb.invoke(
            "studio.prototype",
            {"project": proj_id, "screens": [{"name": pages[0].name, "brief": pages[0].brief}], "mode": "single", "execute": True},
        )
        bid = proto["artboards"][0].id
        an_q = wb.invoke("ai.analyze_artboard", {"artboard": bid, "async_mode": True})
        assert an_q["job"].operation == "ai.analyze_artboard"
        for _ in range(40):
            j2 = wb.invoke("job.get", {"job": an_q["job"].id})
            if j2.status == "completed":
                break
            time.sleep(0.05)
        assert j2.status == "completed"
        updated = repo.get_artboard(bid)
        assert updated.semantic is not None
    finally:
        repo.close()


def test_m32_design_snapshot_diff_and_restore(tmp_path: Path, monkeypatch):
    wb, repo = _make_wb(tmp_path, monkeypatch)
    try:
        assert repo.schema_version == 8
        planned = wb.invoke("ai.plan_product", {"idea": "极简播客剪辑与分轨协作工具", "create_project": True})
        proj_id = planned["project"].id
        pages = wb.invoke("page.list", {"project": proj_id})
        p0 = pages[0]
        proto = wb.invoke(
            "studio.prototype",
            {"project": proj_id, "screens": [{"name": p0.name, "brief": p0.brief}], "mode": "single", "execute": True},
        )
        v1_board_id = proto["artboards"][0].id

        snap1 = wb.invoke("snapshot.create", {"project": proj_id, "label": "v1.0", "note": "首版冻结"})
        assert snap1.label == "v1.0"
        assert len(wb.invoke("snapshot.list", {"project": proj_id})) == 1

        # Mutate page brief, iterate & adopt new primary, add a block
        wb.invoke(
            "page.upsert",
            {
                "project": proj_id,
                "page": p0.id,
                "name": p0.name,
                "module": p0.module,
                "role": p0.role,
                "brief": "升级为多轨波形与 AI 降噪主界面",
            },
        )
        it = wb.invoke("studio.iterate", {"artboard": v1_board_id, "change": "升级多轨波形布局", "execute": True})
        v2_board_id = it["artboards"][0].id
        wb.invoke("page.adopt", {"page": p0.id, "artboard": v2_board_id})
        wb.invoke("block.upsert", {"project": proj_id, "name": "波形轨道条", "category": "business_block"})

        diff = wb.invoke("snapshot.diff", {"project": proj_id, "base_snapshot": snap1.id})
        assert diff["has_changes"] is True
        assert any(v["page_id"] == p0.id and v["from_artboard_id"] == v1_board_id and v["to_artboard_id"] == v2_board_id for v in diff["visual_primary_changed"])
        assert any(b["name"] == "波形轨道条" and b["change"] == "added" for b in diff["blocks_changed"])
        assert "Design Handoff Diff" in diff["markdown"]

        # Restore v1.0 brings primary_artboard_id back to v1_board_id
        restored = wb.invoke("snapshot.restore", {"project": proj_id, "snapshot": snap1.id})
        assert restored["restored_snapshot_id"] == snap1.id
        assert repo.get_page(p0.id).primary_artboard_id == v1_board_id
    finally:
        repo.close()


def test_m33_sync_cli_and_verify_implementation(tmp_path: Path, monkeypatch):
    from typer.testing import CliRunner
    from flowdraft.cli import app as cli_app

    wb, repo = _make_wb(tmp_path, monkeypatch)
    try:
        planned = wb.invoke("ai.plan_product", {"idea": "极简个人记账与预算管理移动应用", "create_project": True})
        proj_id = planned["project"].id
        pages = wb.invoke("page.list", {"project": proj_id})
        p0 = pages[0]
        wb.invoke(
            "studio.prototype",
            {"project": proj_id, "screens": [{"name": p0.name, "brief": p0.brief}], "mode": "single", "execute": True},
        )
        snap = wb.invoke("snapshot.create", {"project": proj_id, "label": "v1.0"})

        # Reverse visual verification against a frontend screenshot
        impl_img = _png(tmp_path / "frontend_home.png", (245, 245, 248))
        ver = wb.invoke(
            "review.verify_implementation",
            {"project": proj_id, "page": p0.id, "image_path": impl_img, "record_critiques": True},
        )
        assert ver["page_id"] == p0.id
        assert isinstance(ver["overall_score"], (int, float))
        assert ver["dimensions"]["implementation"] == [390, 844]

        # Forward sync CLI into a frontend repo directory
        sync_dir = tmp_path / "frontend_design"
        runner = CliRunner()
        res = runner.invoke(cli_app, ["sync", proj_id, "--target", str(sync_dir), "--base-snapshot", snap.id])
        assert res.exit_code == 0, res.output
        for fname in ("theme.tailwind.css", "design-tokens.css", "tokens.w3c.json", "design-ir.d.ts", "handoff.json", "handoff-diff.md"):
            assert (sync_dir / fname).is_file(), f"missing synced file: {fname}"
    finally:
        repo.close()


def test_m34_resolve_critiques_macro_workflow(tmp_path: Path, monkeypatch):
    wb, repo = _make_wb(tmp_path, monkeypatch)
    try:
        planned = wb.invoke("ai.plan_product", {"idea": "极简习惯追踪与打卡应用", "create_project": True})
        proj_id = planned["project"].id
        p0 = wb.invoke("page.list", {"project": proj_id})[0]
        proto = wb.invoke(
            "studio.prototype",
            {"project": proj_id, "screens": [{"name": p0.name, "brief": p0.brief}], "mode": "single", "execute": True},
        )
        b0 = proto["artboards"][0].id

        wb.invoke(
            "review.record",
            {"project": proj_id, "artboard": b0, "kind": "critique", "summary": "主 CTA 按钮对比度偏低", "x_pct": 50, "y_pct": 88},
        )
        wb.invoke(
            "review.record",
            {"project": proj_id, "artboard": b0, "kind": "critique", "summary": "卡片内边距偏紧"},
        )
        dry = wb.invoke("design.resolve_critiques", {"project": proj_id, "dry_run": True})
        assert dry["planned_artboards"] == 1
        assert dry["items"][0]["critique_count"] == 2

        res = wb.invoke("design.resolve_critiques", {"project": proj_id, "auto_adopt": True})
        assert res["resolved_reviews"] == 2
        new_id = res["results"][0]["new_artboard_id"]
        assert new_id and new_id != b0
        assert repo.get_page(p0.id).primary_artboard_id == new_id
        remaining = wb.invoke("review.list", {"project": proj_id, "status": "open", "kind": "critique"})
        assert remaining == []
    finally:
        repo.close()
