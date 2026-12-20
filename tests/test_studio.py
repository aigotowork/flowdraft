"""End-to-end tests for FlowDraft Visual Design Compiler & Asset Production Studio."""

from __future__ import annotations

from pathlib import Path

import httpx
import numpy as np
import pytest
from PIL import Image, ImageDraw

from flowdraft.operations import CATALOG, Workbench
from flowdraft.providers import ImageProviderFactory
from flowdraft.repository import SqliteWorkspaceRepository
from flowdraft.vision import LocalVisionEngine
from flowdraft.web import RunningServer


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


def test_variable_size_region_detection_and_alpha_matting(tmp_path: Path):
    img_path = tmp_path / "mixed_sheet.png"
    canvas = Image.new("RGB", (900, 700), "#EEF1F5")
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((40, 40, 260, 420), fill="#1E293B")
    draw.rectangle((310, 40, 560, 650), fill="#2563EB")
    draw.rectangle((610, 40, 850, 320), fill="#059669")
    canvas.save(img_path)

    engine = LocalVisionEngine()
    boxes = engine.detect_regions(img_path, labels=["首页", "长列表", "详情"])
    assert len(boxes) == 3
    assert [b.name for b in boxes] == ["首页", "长列表", "详情"]
    assert boxes[1].height > boxes[0].height * 1.4

    icon_path = tmp_path / "icon.png"
    icon = Image.new("RGB", (200, 200), "#FFFFFF")
    idraw = ImageDraw.Draw(icon)
    idraw.ellipse((30, 30, 170, 170), fill="#2563EB")
    idraw.ellipse((70, 70, 130, 130), fill="#FFFFFF")
    icon.save(icon_path)

    alpha_path = tmp_path / "icon_alpha.png"
    engine.remove_background(icon_path, alpha_path)
    rgba = np.asarray(Image.open(alpha_path).convert("RGBA"))
    assert rgba[0, 0, 3] == 0
    assert rgba[100, 100, 3] == 255
    assert rgba[50, 100, 3] == 255


def test_full_four_stage_4k_sheet_pipeline_and_pin_feedback(workspace: Workbench):
    # Playbook v5 available for Agents with full ontology, recipes & quality gates
    pb = workspace.invoke("studio.playbook", {})
    assert len(pb["ontology"]["entities"]) == 11
    assert "Deliverable" in pb["ontology"]["entities"]
    assert len(pb["scenario_recipes"]) >= 4
    assert len(pb["quality_gates"]) >= 5

    proj = workspace.invoke(
        "project.create",
        {
            "name": "动脉 PulseRun",
            "brief": "面向跑步与力量训练者的极简专业运动 APP",
            "platform": "mobile",
            "constraints": ["首页一键开跑"],
        },
    )
    # 1. 4K Sheet-first exploration -> 1 sheet + 3 extracted directions
    exp = workspace.invoke("studio.explore", {"project": proj.id, "count": 3, "mode": "sheet", "auto_extract": True})
    assert len(exp["artboards"]) == 1
    assert exp["artboards"][0].kind == "explore_sheet"
    assert len(exp["extracted_artboards"]) == 3

    # 2. Anchor StyleDNA
    anchored = workspace.invoke(
        "studio.anchor",
        {"project": proj.id, "artboard": exp["extracted_artboards"][0].id, "name": "专业运动风"},
    )
    assert len(anchored["style"].palette) >= 2

    # 3. 4K Multi-screen variable-height prototype sheet + auto-extract
    proto = workspace.invoke(
        "studio.prototype",
        {
            "project": proj.id,
            "screens": [
                {"name": "今日概览", "brief": "运动圆环与一键开跑", "extent": "viewport"},
                {"name": "训练计划", "brief": "长滑屏课程列表", "extent": "scroll"},
                {"name": "运动记录", "brief": "配速与心率统计", "extent": "viewport"},
            ],
            "auto_extract": True,
        },
    )
    assert len(proto["extracted_artboards"]) == 3
    home_screen = proto["extracted_artboards"][0]

    # 4. Figma-style feedback pin + pin-based iteration
    pinned_board = workspace.invoke(
        "studio.feedback",
        {"artboard": home_screen.id, "x_pct": 50.0, "y_pct": 82.0, "comment": "把底部开跑按钮放大为高对比胶囊"},
    )
    assert len(pinned_board.metadata["feedback_pins"]) == 1
    it = workspace.invoke(
        "studio.iterate",
        {
            "artboard": home_screen.id,
            "pins": [{"x_pct": 50.0, "y_pct": 82.0, "comment": "把底部开跑按钮放大为高对比胶囊"}],
            "states": ["empty", "dark"],
        },
    )
    assert len(it["artboards"]) == 3
    assert "bottom-center" in it["artboards"][0].prompt

    # 5. Design system board
    sys_res = workspace.invoke("studio.system", {"project": proj.id})
    assert sys_res["artboards"][0].kind == "system_board"

    # 6. Tutorial asset sheet -> auto-extract + auto-matting -> bundle & sprite
    asset_res = workspace.invoke(
        "studio.assets",
        {
            "project": proj.id,
            "category": "tutorial",
            "items": ["深蹲标准姿势", "平板支撑", "弓步压腿", "跑步摆臂"],
            "auto_extract": True,
            "remove_bg": True,
        },
    )
    assert len(asset_res["extracted_assets"]) == 4
    for a in asset_res["extracted_assets"]:
        assert a.transparent_path and Path(a.transparent_path).is_file()

    bundle = workspace.invoke("studio.export", {"project": proj.id, "format": "bundle"})
    assert Path(bundle["zip_path"]).is_file()
    assert bundle["count"] == 4


def test_http_api_lan_no_auth_and_upload(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("FLOWDRAFT_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("FLOWDRAFT_DB", str(tmp_path / "studio.sqlite3"))
    monkeypatch.setenv("FLOWDRAFT_OUTPUT", str(tmp_path / "files"))
    monkeypatch.setenv("FLOWDRAFT_PROVIDER", "mock")

    with RunningServer() as srv:
        base = srv.base_url
        cat = httpx.get(f"{base}/api/catalog").json()
        assert len(cat["operations"]) == len(CATALOG)

        openapi_resp = httpx.get(f"{base}/openapi.json")
        assert openapi_resp.status_code == 200
        openapi = openapi_resp.json()
        for op_name in CATALOG:
            assert f"/api/{op_name}" in openapi["paths"]

        # Empty request body works for operations with no required fields.
        assert httpx.post(f"{base}/api/project.list").status_code == 200

        proj = httpx.post(
            f"{base}/api/project.create",
            json={"name": "测试产品", "brief": "局域网画布测试", "platform": "web"},
        ).json()
        img = Image.new("RGB", (120, 120), "#FF6600")
        buf_path = tmp_path / "ref.png"
        img.save(buf_path)
        up = httpx.post(
            f"{base}/api/upload?project={proj['id']}&filename=ref.png",
            content=buf_path.read_bytes(),
        )
        assert up.status_code == 200
        board = up.json()
        assert httpx.get(f"{base}/files/artboard/{board['id']}").status_code == 200


def test_v3_semantic_intelligence_and_clickable_prototype_flow(workspace: Workbench):
    # 1. AI Product Architect -> structured ProductSpec + auto-create project
    planned = workspace.invoke(
        "ai.plan_product",
        {"idea": "做一个面向跑步者的极简 AI 体能训练 APP", "create_project": True},
    )
    assert planned["project"] is not None
    assert planned["project"].product_spec is not None
    assert len(planned["spec"].modules) >= 2
    proj_id = planned["project"].id

    # 2. AI Explore Planner -> execute 4K explore sheet
    exp_plan = workspace.invoke(
        "ai.plan_explore",
        {"project": proj_id, "count": 3, "execute_generation": True},
    )
    assert len(exp_plan["plan"].directions) == 3
    extracted_dirs = exp_plan["execution"]["extracted_artboards"]
    assert len(extracted_dirs) == 3

    # 3. Anchor StyleDNA with VLM DesignTokens extraction
    anchored = workspace.invoke(
        "studio.anchor",
        {"project": proj_id, "artboard": extracted_dirs[0].id, "analyze": True},
    )
    assert anchored["style"].tokens is not None
    assert len(anchored["style"].tokens["color_roles"]) >= 3

    # 4. AI Prototype Planner -> execute 4K multi-screen prototype sheet
    proto_plan = workspace.invoke(
        "ai.plan_prototype",
        {"project": proj_id, "count": 3, "execute_generation": True},
    )
    screens = proto_plan["execution"]["extracted_artboards"]
    assert len(screens) == 3

    # 5. VLM Artboard Semantic Analysis -> components, hotspots, critique, synced links
    analyzed = workspace.invoke(
        "ai.analyze_artboard",
        {"artboard": screens[0].id, "sync_links": True},
    )
    assert analyzed["artboard"].semantic is not None
    assert len(analyzed["semantic"].hotspots) >= 1
    assert analyzed["semantic"].critique is not None
    assert len(analyzed["links"]) >= 1

    # 6. Manual PrototypeLink upsert & delete + Prototype Flow graph
    custom_link = workspace.invoke(
        "prototype.link_upsert",
        {
            "project": proj_id,
            "source_artboard": screens[0].id,
            "target_artboard": screens[1].id,
            "label": "底部 Tab 切换计划",
            "x_pct": 35.0,
            "y_pct": 90.0,
            "w_pct": 30.0,
            "h_pct": 8.0,
        },
    )
    assert custom_link.target_artboard_id == screens[1].id

    flow = workspace.invoke("prototype.flow", {"project": proj_id})
    assert flow["entry_artboard_id"] is not None
    assert len(flow["links"]) >= 2

    workspace.invoke("prototype.link_delete", {"link": custom_link.id})
    snap = workspace.invoke("project.snapshot", {"project": proj_id})
    assert all(l.id != custom_link.id for l in snap.links)

    # 7. AI Iterate Planner & AI Asset Planner
    iter_plan = workspace.invoke(
        "ai.plan_iterate",
        {"artboard": screens[0].id, "idea": "顶部卡片太拥挤，补充空状态", "execute_generation": True},
    )
    assert len(iter_plan["plan"].pins) >= 1
    assert len(iter_plan["execution"]["artboards"]) >= 1

    ast_plan = workspace.invoke(
        "ai.plan_assets",
        {"project": proj_id, "idea": "运动图标与徽章", "count": 4, "execute_generation": True},
    )
    assert len(ast_plan["execution"]["extracted_assets"]) == 4

    # 8. Auto-reconcile unresolved hotspot link when missing screen is generated
    unresolved_link = workspace.invoke(
        "prototype.link_upsert",
        {
            "project": proj_id,
            "source_artboard": screens[0].id,
            "target_artboard": None,
            "target_screen_name": "会员设置",
            "label": "进入会员设置",
            "x_pct": 80.0,
            "y_pct": 5.0,
            "w_pct": 15.0,
            "h_pct": 6.0,
        },
    )
    assert unresolved_link.target_artboard_id is None
    workspace.invoke(
        "studio.prototype",
        {
            "project": proj_id,
            "screens": [{"name": "会员设置", "brief": "订阅方案与通知偏好", "extent": "viewport"}],
            "mode": "single",
        },
    )
    snap2 = workspace.invoke("project.snapshot", {"project": proj_id})
    reconciled = next(l for l in snap2.links if l.id == unresolved_link.id)
    assert reconciled.target_artboard_id is not None

    # 9. Update existing project's ProductSpec in place
    updated_spec = workspace.invoke(
        "ai.plan_product",
        {"idea": "升级版跑步与铁人三项训练平台", "project": proj_id},
    )
    assert updated_spec["project"].id == proj_id
    assert "铁人三项" in updated_spec["project"].product_spec["brief"]

    # 10. Standalone clickable HTML prototype & Design Tokens handoff export
    exp_proto = workspace.invoke("prototype.export", {"project": proj_id})
    assert Path(exp_proto["html_path"]).is_file()
    assert Path(exp_proto["css_path"]).is_file()
    assert Path(exp_proto["handoff_path"]).is_file()
    assert "--color-" in Path(exp_proto["css_path"]).read_text(encoding="utf-8")
    assert exp_proto["screen_count"] >= 4

    # 11. SiteMap planning, isolated State Expansion & Deterministic Canvas Auto-Layout
    sm = workspace.invoke("ai.plan_sitemap", {"project": proj_id, "sync_to_project": True})
    assert len(sm["sitemap"].nodes) >= 4
    assert sm["project"].product_spec["site_map"]

    st_plan = workspace.invoke(
        "ai.plan_states",
        {"artboard": screens[0].id, "idea": "补齐首次空态与夜间深色模式", "execute_generation": True},
    )
    assert len(st_plan["plan"].states) >= 2
    assert len(st_plan["execution"]["artboards"]) == len(st_plan["plan"].states)

    layout_res = workspace.invoke("studio.layout", {"project": proj_id, "stage": "all"})
    assert layout_res["updated_count"] >= 6

    # 12. First-class Page entity: adopt iterated version -> auto-retarget PrototypeLinks + style_drift
    pages = workspace.invoke("page.list", {"project": proj_id})
    assert len(pages) >= 4
    target_page = next((p for p in pages if p.primary_artboard_id), pages[0])
    old_prim = target_page.primary_artboard_id
    # Create a link pointing to this page's old primary artboard
    other_screen = next(s for s in screens if s.id != old_prim)
    lnk = workspace.invoke(
        "prototype.link_upsert",
        {
            "project": proj_id,
            "source_artboard": other_screen.id,
            "target_artboard": old_prim,
            "label": "进入主页",
            "x_pct": 10.0,
            "y_pct": 10.0,
            "w_pct": 20.0,
            "h_pct": 8.0,
        },
    )
    assert lnk.target_page_id == target_page.id
    # Iterate old_prim -> adopt new revision as canonical primary -> link auto-retargets!
    revised = workspace.invoke(
        "studio.iterate",
        {"artboard": old_prim, "change": "优化顶部间距与主按钮对比度"},
    )
    new_ver = revised["artboards"][0]
    adopted = workspace.invoke("page.adopt", {"artboard": new_ver.id, "approve": True})
    assert adopted["page"].primary_artboard_id == new_ver.id
    assert adopted["page"].status == "approved"
    assert adopted["retargeted_links"] >= 1
    snap_after = workspace.invoke("project.snapshot", {"project": proj_id})
    updated_lnk = next(l for l in snap_after.links if l.id == lnk.id)
    assert updated_lnk.target_artboard_id == new_ver.id

    # 13. Agent-first compact project.summary (<8KB digest + style_drift + next-step guidance)
    # Anchor a second style to trigger style_drift detection
    workspace.invoke("studio.anchor", {"project": proj_id, "artboard": extracted_dirs[1].id, "name": "新改版风格"})
    summary = workspace.invoke("project.summary", {"project": proj_id})
    assert summary["project"]["has_product_spec"] is True
    assert summary["sitemap"]["approved"] >= 1
    assert len(summary["style_drift"]) >= 1
    assert len(summary["next_recommended_steps"]) >= 1

    # 14. Cross-page multi-reference prototype, flow audit, batch transform & batch governance
    multi_ref = workspace.invoke(
        "studio.prototype",
        {
            "project": proj_id,
            "screens": [{"name": "课程详情", "brief": "承接计划卡片的课程步骤与开练按钮", "extent": "scroll"}],
            "reference_artboards": [screens[0].id, screens[1].id],
            "mode": "single",
        },
    )
    assert "VISUAL REFERENCE MANIFEST:" in multi_ref["artboards"][0].prompt
    assert "[NAV_SHELL:" in multi_ref["artboards"][0].prompt

    audit = workspace.invoke(
        "ai.audit_flow",
        {"project": proj_id, "artboards": [screens[0].id, screens[1].id, screens[2].id]},
    )
    assert audit["report"].overall_score >= 1.0
    assert len(audit["audited_artboards"]) == 3

    batch_tx = workspace.invoke(
        "studio.batch_transform",
        {
            "project": proj_id,
            "artboards": [screens[0].id, screens[1].id],
            "state": "dark",
            "mode": "sheet",
            "auto_extract": True,
        },
    )
    assert len(batch_tx["extracted_artboards"]) == 2
    assert all(b.kind == "state" for b in batch_tx["extracted_artboards"])

    batch_gov = workspace.invoke(
        "artboard.batch",
        {"project": proj_id, "artboards": [extracted_dirs[2].id], "action": "archive"},
    )
    assert batch_gov["count"] == 1
    assert batch_gov["results"][0]["status"] == "archived"

    # 15. Session-Persistent Design Copilot Agent (agent.session_* + agent.chat + pull inspect.*)
    ses = workspace.invoke("agent.session_create", {"project": proj_id, "title": "跨页一致性评审"})
    assert ses.id.startswith("ses_")
    chat_res = workspace.invoke(
        "agent.chat",
        {
            "session": ses.id,
            "project": proj_id,
            "selected_artboards": [screens[0].id, screens[1].id],
            "message": "帮我审计选中页面的跨页一致性",
        },
    )
    assert chat_res.session_id == ses.id
    assert chat_res.reply
    ops_called = [t.operation for t in chat_res.tool_calls]
    assert "inspect.artboard" in ops_called
    assert "ai.audit_flow" in ops_called
    detail = workspace.invoke("agent.session_get", {"session": ses.id})
    assert len(detail["messages"]) == 2
    assert detail["messages"][1]["role"] == "assistant"
    assert len(detail["messages"][1]["receipts"]) >= 2
    assert detail["item_count"] >= 6
    sessions = workspace.invoke("agent.session_list", {"project": proj_id})
    assert any(s.id == ses.id for s in sessions)
