"""Tests for structured CSS design tokens compilation and CSS/JSON single-source handoff (T7.2 / B-67)."""

from __future__ import annotations

import json
from pathlib import Path
import re

from fastapi.testclient import TestClient
from PIL import Image
import pytest

from flowdraft.domain import Artboard, FlowTransition, Page, Project, PrototypeLink, StyleDNA, UserFlow
from flowdraft.handoff import DesignTokenCssCompiler, HandoffExporter, LiveDesignSystemRenderer, _build_tokens_css
from flowdraft.repository import SqliteWorkspaceRepository
from flowdraft.web import create_app


def _parse_css_custom_properties(css_text: str) -> dict[str, str]:
    """Extract all --var: value; declarations from a CSS :root block."""
    props: dict[str, str] = {}
    for match in re.finditer(r"^\s*(--[a-z0-9-]+)\s*:\s*([^;]+);", css_text, flags=re.MULTILINE):
        props[match.group(1)] = match.group(2).strip()
    return props


def _make_project(name: str = "PulseRun") -> Project:
    return Project(
        id="proj_1",
        name=name,
        brief="AI 跑步训练助手",
        platform="mobile",
        constraints=(),
        active_style_id="sty_1",
        created_at="2026-01-01T00:00:00Z",
    )


def _make_style(
    style_id: str,
    project_id: str,
    name: str,
    palette: tuple[str, ...],
    tokens: dict,
) -> StyleDNA:
    return StyleDNA(
        id=style_id,
        project_id=project_id,
        name=name,
        anchor_artboard_id="ab_anchor",
        rules="",
        palette=palette,
        created_at="2026-01-01T00:00:00Z",
        tokens=tokens,
    )


def _make_screen(tmp_path: Path) -> Artboard:
    img_path = tmp_path / "home.png"
    Image.new("RGB", (90, 160), "#F8FAFC").save(img_path, format="PNG")
    return Artboard(
        id="ab_1",
        project_id="proj_1",
        parent_id=None,
        job_id=None,
        kind="screen",
        name="今日概览",
        status="pinned",
        image_path=str(img_path),
        source_url=None,
        width=90,
        height=160,
        aspect_ratio="9:16",
        canvas_bg=None,
        prompt="",
        x=0.0,
        y=0.0,
        metadata={},
        created_at="2026-01-01T00:00:00Z",
    )


def test_full_design_tokens_compile_to_structured_css_variables():
    project = _make_project("PulseRun")
    style = _make_style(
        style_id="sty_1",
        project_id=project.id,
        name="瑞士极简专业风",
        palette=("#F8FAFC", "#FFFFFF", "#2563EB", "#0F172A"),
        tokens={
            "color_roles": [
                {"role": "background", "hex": "#F8FAFC", "usage": "全局画布底色"},
                {"role": "surface", "hex": "#FFFFFF", "usage": "内容卡片与浮层容器"},
                {"role": "primary", "hex": "#2563EB", "usage": "主行动按钮与关键高亮"},
                {"role": "text", "hex": "#0F172A", "usage": "主标题与核心数据"},
                {"role": "muted", "hex": "#64748B", "usage": "辅助说明与次级标签"},
            ],
            "typography_rules": "无衬线现代字体 Inter；大号加粗等宽数字用于核心指标，正文 14px/1.5 行高，层级对比明确。",
            "spacing_and_radius": "8px 基准网格；外层卡片圆角 16px，按钮圆角 12px，区块间距 16-20px。",
            "surface_and_elevation": "浅灰底托起纯白卡片，配合 1px 低透明描边与克制柔影，避免厚重阴影。",
            "icon_and_graphic_style": "2px 等宽圆头线性图标",
        },
    )

    compiled = DesignTokenCssCompiler(project, style).compile()
    css = compiled.to_css()
    props = _parse_css_custom_properties(css)

    # Color tokens + normalized semantic aliases
    assert props["--color-background"] == "#F8FAFC"
    assert props["--color-surface"] == "#FFFFFF"
    assert props["--color-primary"] == "#2563EB"
    assert props["--color-text"] == "#0F172A"
    assert props["--color-muted"] == "#64748B"
    assert props["--bg-canvas"] == "var(--color-background)"
    assert props["--bg-surface"] == "var(--color-surface)"
    assert props["--brand-primary"] == "var(--color-primary)"
    assert props["--text-primary"] == "var(--color-text)"
    assert props["--text-muted"] == "var(--color-muted)"

    # Typography tokens parsed from Chinese/English rules + font detection
    assert props["--font-family-sans"].startswith("Inter,")
    assert props["--font-size-body"] == "14px"
    assert props["--font-size-caption"] == "12px"
    assert props["--font-size-title"] == "20px"
    assert props["--font-size-display"] == "32px"
    assert props["--font-weight-heading"] == "700"
    assert props["--line-height-body"] == "1.5"

    # Spacing (8px grid) & Radius (card 16px, button 12px)
    assert props["--space-xs"] == "4px"
    assert props["--space-sm"] == "8px"
    assert props["--space-md"] == "16px"
    assert props["--space-lg"] == "24px"
    assert props["--space-xl"] == "32px"
    assert props["--radius-sm"] == "8px"
    assert props["--radius-md"] == "12px"
    assert props["--radius-lg"] == "16px"
    assert props["--radius-pill"] == "9999px"

    # Elevation & Surface (restrained soft shadow, not misread as heavy shadow)
    assert props["--shadow-card"] == "0 2px 8px rgba(15, 23, 42, 0.06)"
    assert props["--shadow-float"] == "0 12px 28px rgba(15, 23, 42, 0.12)"
    assert props["--border-width-hairline"] == "1px"

    # Original source rule comments are preserved for developers
    assert "正文 14px/1.5 行高" in css
    assert "外层卡片圆角 16px" in css
    assert "克制柔影" in css
    assert "FlowDraft v5" in css
    assert _build_tokens_css(project, style) == css


def test_palette_only_without_tokens_emits_palette_and_baseline_scales():
    project = _make_project("PaletteOnly")
    style = _make_style(
        style_id="sty_2",
        project_id=project.id,
        name="纯色板锚点",
        palette=("#0F172A", "#1E293B", "#10B981"),
        tokens={},
    )

    compiled = DesignTokenCssCompiler(project, style).compile()
    css = compiled.to_css()
    props = _parse_css_custom_properties(css)

    assert props["--palette-1"] == "#0F172A"
    assert props["--palette-2"] == "#1E293B"
    assert props["--palette-3"] == "#10B981"
    assert "--color-primary" not in props

    # Baseline typography / spacing / radius / dark-surface elevation fallbacks still work
    assert props["--font-size-body"] == "14px"
    assert props["--space-sm"] == "8px"
    assert props["--radius-lg"] == "16px"
    assert props["--radius-pill"] == "9999px"
    assert "rgba(0, 0, 0," in props["--shadow-card"]
    assert "rgba(255, 255, 255," in props["--border-color-subtle"]


def test_chinese_px_pt_parsing_and_structured_overrides():
    project = _make_project("EditorialApp")
    style = _make_style(
        style_id="sty_3",
        project_id=project.id,
        name="暖纸编辑风",
        palette=("#FAF7F2", "#D97706"),
        tokens={
            "color_roles": [
                {"role": "背景", "hex": "#FAF7F2", "usage": "暖米白底"},
                {"role": "brand", "hex": "#D97706", "usage": "琥珀强调色"},
                {"role": "主文字", "hex": "#292524", "usage": "炭棕正文"},
            ],
            "typography_rules": "使用 PingFang SC，超大标题 36px，主标题 24pt，正文 16px，辅助说明 12px，行高 1.6，半粗 600。",
            "spacing_and_radius": "4px 基准网格；卡片圆角 20px，按钮圆角 10px，标签圆角 6px。",
            "surface_and_elevation": "扁平无影，2px 描边分隔。",
        },
    )

    compiled = DesignTokenCssCompiler(project, style).compile()
    props = _parse_css_custom_properties(compiled.to_css())

    # Chinese & alias color role normalization
    assert props["--color-background"] == "#FAF7F2"
    assert props["--color-brand"] == "#D97706"
    assert props["--color-primary"] == "var(--color-brand)"
    assert props["--brand-primary"] == "var(--color-primary)"
    assert props["--color-text"] == "#292524"
    assert props["--text-primary"] == "var(--color-text)"

    # Chinese + px/pt typography extraction
    assert '"PingFang SC"' in props["--font-family-sans"]
    assert props["--font-size-display"] == "36px"
    assert props["--font-size-title"] == "24px"
    assert props["--font-size-body"] == "16px"
    assert props["--font-size-caption"] == "12px"
    assert props["--line-height-body"] == "1.6"
    assert props["--font-weight-heading"] == "600"

    # 4px base grid & explicit radii
    assert props["--space-xs"] == "4px"
    assert props["--space-sm"] == "8px"
    assert props["--space-md"] == "12px"
    assert props["--space-lg"] == "16px"
    assert props["--space-xl"] == "24px"
    assert props["--radius-sm"] == "6px"
    assert props["--radius-md"] == "10px"
    assert props["--radius-lg"] == "20px"
    assert props["--shadow-card"] == "none"
    assert props["--border-width-hairline"] == "2px"


def test_handoff_json_css_tokens_matches_design_tokens_css_single_source(tmp_path: Path):
    project = _make_project("SyncCheck")
    screen = _make_screen(tmp_path)
    style = _make_style(
        style_id="sty_4",
        project_id=project.id,
        name="结构化扩展风",
        palette=("#F8FAFC", "#2563EB"),
        tokens={
            "color_roles": [
                {"role": "background", "hex": "#F8FAFC", "usage": "背景"},
                {"role": "primary", "hex": "#2563EB", "usage": "主色"},
            ],
            "typography": {
                "font_family_sans": '"DM Sans", sans-serif',
                "display": 40,
                "title": "24px",
                "body": 15,
                "caption": 12,
                "line_height_body": "1.6",
            },
            "spacing": {"base": 8, "md": "16px"},
            "radius": {"sm": 6, "md": 12, "lg": 18},
            "elevation": {"card": "0 3px 10px rgba(0, 0, 0, 0.08)"},
            "typography_rules": "DM Sans 几何无衬线",
            "spacing_and_radius": "8px 网格，18px 卡片圆角",
        },
    )

    export_dir = tmp_path / "export"
    res = HandoffExporter().export(
        project=project,
        style=style,
        screens=[screen],
        links=[],
        entry_artboard_id=screen.id,
        export_dir=export_dir,
    )

    css_text = Path(res["css_path"]).read_text(encoding="utf-8")
    handoff_json = json.loads(Path(res["handoff_path"]).read_text(encoding="utf-8"))

    css_props = _parse_css_custom_properties(css_text)
    json_tokens = handoff_json["css_tokens"]

    # Exact 1-to-1 single-source equivalence between design-tokens.css and handoff.json["css_tokens"]
    assert json_tokens["flat"] == css_props
    merged_categories = {}
    for category in ("colors", "typography", "spacing", "radius", "elevation"):
        merged_categories.update(json_tokens[category])
    assert merged_categories == css_props

    # Future structured fields are honored
    assert css_props["--font-family-sans"] == '"DM Sans", sans-serif'
    assert css_props["--font-size-display"] == "40px"
    assert css_props["--font-size-body"] == "15px"
    assert css_props["--radius-lg"] == "18px"
    assert css_props["--shadow-card"] == "0 3px 10px rgba(0, 0, 0, 0.08)"


def test_live_design_system_html_renders_single_source_tokens_specimens_and_escaping(tmp_path: Path):
    project = Project(
        id="proj_ds",
        name='Pulse<Run> & "Lab"',
        brief="AI 跑步训练助手",
        platform="mobile",
        constraints=("单手拇指可达主操作",),
        active_style_id="sty_ds",
        created_at="2026-01-01T00:00:00Z",
    )
    screen = _make_screen(tmp_path)
    page = Page(
        id="pg_home",
        project_id=project.id,
        name="今日概览 <Home>",
        module="核心训练",
        role="home",
        extent="viewport",
        brief="展示今日跑量与配速",
        key_actions=("开始跑步",),
        navigates_to=(),
        required_states=("empty", "loading"),
        primary_artboard_id=screen.id,
        status="approved",
        created_at="2026-01-01T00:00:00Z",
    )
    style = _make_style(
        style_id="sty_ds",
        project_id=project.id,
        name="瑞士极简 <Pro>",
        palette=("#F8FAFC", "#FFFFFF", "#2563EB", "#0F172A"),
        tokens={
            "aesthetic_summary": "克制现代的高对比运动数据语言 & <safe> 留白体系",
            "do_rules": ["保持单页只有一个高对比主 CTA", "卡片留白 >= 16px"],
            "dont_rules": ["禁止高饱和渐变", "<script>alert('xss')</script>"],
            "color_roles": [
                {"role": "background", "hex": "#F8FAFC", "usage": "全局画布底色"},
                {"role": "surface", "hex": "#FFFFFF", "usage": "内容卡片与浮层容器"},
                {"role": "primary", "hex": "#2563EB", "usage": "主行动按钮与关键高亮"},
                {"role": "text", "hex": "#0F172A", "usage": "主标题与核心数据"},
                {"role": "muted", "hex": "#64748B", "usage": "辅助说明与次级标签"},
            ],
            "typography_rules": "无衬线现代字体 Inter；正文 14px/1.5 行高，加粗标题。",
            "spacing_and_radius": "8px 基准网格；外层卡片圆角 16px，按钮圆角 12px。",
            "surface_and_elevation": "浅灰底托起纯白卡片，配合 1px 描边与克制柔影。",
            "icon_and_graphic_style": "2px 等宽圆头线性图标",
        },
    )

    export_dir = tmp_path / "export_ds"
    res = HandoffExporter().export(
        project=project,
        style=style,
        screens=[screen],
        links=[],
        entry_artboard_id=screen.id,
        export_dir=export_dir,
        pages=[page],
    )

    ds_path = Path(res["design_system_path"])
    assert ds_path.is_file()
    ds_html = ds_path.read_text(encoding="utf-8")
    assert ds_html.strip()

    # Single-source equivalence: inline <style id="design-tokens-css"> matches design-tokens.css
    css_text = Path(res["css_path"]).read_text(encoding="utf-8")
    style_match = re.search(r'<style id="design-tokens-css">(.*?)</style>', ds_html, flags=re.DOTALL)
    assert style_match is not None
    assert _parse_css_custom_properties(style_match.group(1)) == _parse_css_custom_properties(css_text)

    # Zero external CDN dependencies
    assert not re.search(r'<(?:link|script)[^>]+(?:https?://)', ds_html, flags=re.IGNORECASE)

    # Core specimen sections & interactive controls
    for marker in (
        'id="overview"',
        'id="colors"',
        'id="typography"',
        'id="spacing-radius"',
        'id="elevation"',
        'id="pages"',
        "Color Palette &amp; Semantic Swatches",
        "Typography Scale Specimens",
        "Spacing &amp; Radius Scale",
        "Surface &amp; Elevation",
        "Pages Coverage",
        'id="copy-css-btn"',
        'href="design-tokens.css"',
        "--color-primary",
        "#2563EB",
        'data-copy="#2563EB"',
        "--font-family-sans",
        "--font-size-display",
        "--font-size-title",
        "--font-size-body",
        "--font-size-caption",
        "--space-md",
        "--radius-lg",
        "--shadow-card",
        "--shadow-float",
        "保持单页只有一个高对比主 CTA",
        "禁止高饱和渐变",
        "核心训练",
        "已定稿",
    ):
        assert marker in ds_html, f"missing marker: {marker}"

    # HTML escaping safety
    assert "<script>alert('xss')</script>" not in ds_html
    assert "&lt;script&gt;alert(&#x27;xss&#x27;)&lt;/script&gt;" in ds_html
    assert "Pulse&lt;Run&gt; &amp; &quot;Lab&quot;" in ds_html
    assert "瑞士极简 &lt;Pro&gt;" in ds_html
    assert "今日概览 &lt;Home&gt;" in ds_html

    # Direct LiveDesignSystemRenderer smoke check
    compiled = DesignTokenCssCompiler(project, style).compile()
    direct_html = LiveDesignSystemRenderer(
        project=project,
        style=style,
        compiled_tokens=compiled,
        pages=[],
        screens=[screen],
    ).render()
    assert "已交付画板" in direct_html


def test_prototype_export_returns_accessible_design_system_url(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("FLOWDRAFT_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("FLOWDRAFT_DB", str(tmp_path / "studio.sqlite3"))
    monkeypatch.setenv("FLOWDRAFT_OUTPUT", str(tmp_path / "files"))
    monkeypatch.setenv("FLOWDRAFT_PROVIDER", "mock")
    monkeypatch.setenv("FLOWDRAFT_INTELLIGENCE", "mock")

    with TestClient(create_app()) as client:
        planned_resp = client.post(
            "/api/ai.plan_product",
            json={"idea": "面向城市跑步者的极简 AI 体能训练与配速分析 APP", "create_project": True},
        )
        assert planned_resp.status_code == 200
        planned = planned_resp.json()
        pid = planned["project"]["id"]
        project_name = planned["project"]["name"]

        explored_resp = client.post(
            "/api/studio.explore",
            json={"project": pid, "count": 1, "mode": "individual"},
        )
        assert explored_resp.status_code == 200
        anchor_id = explored_resp.json()["artboards"][0]["id"]

        anchor_resp = client.post(
            "/api/studio.anchor",
            json={"project": pid, "artboard": anchor_id, "analyze": True},
        )
        assert anchor_resp.status_code == 200

        proto_resp = client.post(
            "/api/studio.prototype",
            json={
                "project": pid,
                "screens": [{"name": "今日概览", "brief": "首页", "extent": "viewport"}],
                "mode": "single",
            },
        )
        assert proto_resp.status_code == 200

        export_resp = client.post("/api/prototype.export", json={"project": pid})
        assert export_resp.status_code == 200
        export_data = export_resp.json()
        export_id = export_data["export_id"]

        expected_url = f"/files/export/{export_id}/design-system.html"
        assert export_data["design_system_url"] == expected_url
        assert Path(export_data["design_system_path"]).is_file()

        # Accessible via HTTP static export route & tokens match design-tokens.css
        ds_http = client.get(expected_url)
        assert ds_http.status_code == 200
        assert "text/html" in ds_http.headers["content-type"]
        assert project_name in ds_http.text
        assert "Color Palette &amp; Semantic Swatches" in ds_http.text

        css_http = client.get(export_data["tokens_css_url"])
        assert css_http.status_code == 200
        style_match = re.search(r'<style id="design-tokens-css">(.*?)</style>', ds_http.text, flags=re.DOTALL)
        assert style_match is not None
        assert _parse_css_custom_properties(style_match.group(1)) == _parse_css_custom_properties(css_http.text)

        # Deliverable summary persisted in repository includes design_system_url
        repo = SqliteWorkspaceRepository()
        try:
            deliverables = repo.list_deliverables(pid)
        finally:
            repo.close()
        proto_deliv = next(d for d in deliverables if d.export_id == export_id)
        assert proto_deliv.summary["design_system_url"] == expected_url

        # W3C Design Tokens (tokens.w3c.json) & v6 Design IR (handoff.json) via HTTP
        expected_w3c_url = f"/files/export/{export_id}/tokens.w3c.json"
        assert export_data["tokens_w3c_url"] == expected_w3c_url
        assert Path(export_data["tokens_w3c_path"]).is_file()
        assert proto_deliv.summary["tokens_w3c_url"] == expected_w3c_url

        w3c_http = client.get(expected_w3c_url)
        assert w3c_http.status_code == 200
        w3c_payload = w3c_http.json()
        for group in ("color", "typography", "spacing", "borderRadius", "shadow"):
            assert group in w3c_payload
            leaf_tokens = {k: v for k, v in w3c_payload[group].items() if not k.startswith("$")}
            assert leaf_tokens, f"W3C group {group} should not be empty"
            for token_name, token_obj in leaf_tokens.items():
                assert "$type" in token_obj and "$value" in token_obj, f"invalid W3C token {group}.{token_name}"

        handoff_http = client.get(export_data["handoff_url"])
        assert handoff_http.status_code == 200
        handoff_payload = handoff_http.json()
        assert handoff_payload["schema_version"] == "6.0"
        graph = handoff_payload["design_graph"]
        assert isinstance(graph["domain_entities"], list)
        assert isinstance(graph["navigation_shells"], list)
        assert isinstance(graph["glossary"], list)
        assert isinstance(graph["user_flows"], list)
        assert "passed" in graph["lint"] and "issues" in graph["lint"]
        assert graph["tokens_w3c"]["file"] == "tokens.w3c.json"
        assert graph["tokens_w3c"]["format"] == "w3c-dtcg"


def test_w3c_design_tokens_and_v6_design_ir_handoff(tmp_path: Path):
    project = Project(
        id="proj_v6",
        name="PulseRun",
        brief="AI 跑步训练助手",
        platform="mobile",
        constraints=("单手操作",),
        active_style_id="sty_v6",
        created_at="2026-01-01T00:00:00Z",
        product_spec={
            "domain_entities": [
                {
                    "name": "RunSession",
                    "fields": ["distance_km", "pace_min_km"],
                    "glossary_banned": ["速度"],
                }
            ],
            "navigation_shells": [
                {
                    "id": "shell_bottom",
                    "name": "BottomTab",
                    "items": [{"label": "今日", "target_screen": "今日概览"}],
                }
            ],
            "glossary": ["统一使用『配速』，禁用『速度』"],
        },
    )
    screen = _make_screen(tmp_path)
    page_home = Page(
        id="pg_home",
        project_id=project.id,
        name="今日概览",
        module="核心训练",
        role="home",
        extent="viewport",
        brief="查看今日训练配速",
        key_actions=("开始跑步",),
        navigates_to=("训练详情",),
        required_states=("empty",),
        primary_artboard_id=screen.id,
        status="approved",
        created_at="2026-01-01T00:00:00Z",
    )
    page_detail = Page(
        id="pg_detail",
        project_id=project.id,
        name="训练详情",
        module="核心训练",
        role="detail",
        extent="viewport",
        brief="查看本次跑步轨迹与配速",
        key_actions=("返回",),
        navigates_to=("今日概览",),
        required_states=(),
        primary_artboard_id=None,
        status="planned",
        created_at="2026-01-01T00:00:00Z",
    )
    flow = UserFlow(
        id="flow_1",
        project_id=project.id,
        name="发起跑步训练",
        goal="从首页发起一次跑步记录并进入详情",
        persona="城市跑者",
        priority="P0",
        entry_page_id=page_home.id,
        transitions=(
            FlowTransition(
                id="tr_1",
                flow_id="flow_1",
                project_id=project.id,
                source_page_id=page_home.id,
                target_page_id=page_detail.id,
                action_label="开始跑步",
                trigger="tap",
                source_state_key="default",
                target_state_key="default",
                condition="gps_ready == true",
                data_payload=("session_id", "target_pace"),
                transition_kind="push",
                order_index=0,
            ),
        ),
    )
    style = _make_style(
        style_id="sty_v6",
        project_id=project.id,
        name="瑞士极简",
        palette=("#F8FAFC", "#2563EB"),
        tokens={
            "color_roles": [
                {"role": "background", "hex": "#F8FAFC", "usage": "全局背景"},
                {"role": "brand", "hex": "#2563EB", "usage": "主品牌色"},
            ],
            "typography_rules": "Inter 无衬线字体，正文 14px/1.5 行高，标题加粗。",
            "spacing_and_radius": "8px 基准网格；卡片圆角 16px，按钮圆角 12px。",
            "surface_and_elevation": "浅灰底配克制柔影与 1px 描边。",
        },
    )

    compiler = DesignTokenCssCompiler(project, style)
    w3c_direct = compiler.to_w3c_tokens_json()
    assert w3c_direct["color"]["background"] == {
        "$type": "color",
        "$value": "#F8FAFC",
        "$description": "全局背景",
    }
    assert w3c_direct["color"]["primary"]["$value"] == "{color.brand}"
    assert w3c_direct["typography"]["font-size-body"] == {"$type": "dimension", "$value": "14px"}
    assert w3c_direct["typography"]["font-weight-heading"] == {"$type": "fontWeight", "$value": 700}
    assert w3c_direct["spacing"]["md"] == {"$type": "dimension", "$value": "16px"}
    assert w3c_direct["borderRadius"]["lg"] == {"$type": "dimension", "$value": "16px"}
    assert w3c_direct["shadow"]["card"]["$type"] == "shadow"

    export_dir = tmp_path / "export_v6"
    res = HandoffExporter().export(
        project=project,
        style=style,
        screens=[screen],
        links=[],
        entry_artboard_id=screen.id,
        export_dir=export_dir,
        pages=[page_home, page_detail],
        flows=[flow],
    )

    w3c_path = Path(res["tokens_w3c_path"])
    assert w3c_path.is_file()
    assert json.loads(w3c_path.read_text(encoding="utf-8")) == w3c_direct

    handoff_json = json.loads(Path(res["handoff_path"]).read_text(encoding="utf-8"))
    assert handoff_json["schema_version"] == "6.0"
    graph = handoff_json["design_graph"]
    assert graph["domain_entities"][0]["name"] == "RunSession"
    assert graph["navigation_shells"][0]["id"] == "shell_bottom"
    assert graph["glossary"] == ["统一使用『配速』，禁用『速度』"]
    assert len(graph["user_flows"]) == 1
    exported_flow = graph["user_flows"][0]
    assert exported_flow["id"] == "flow_1"
    assert exported_flow["transitions"][0]["action_label"] == "开始跑步"
    assert exported_flow["transitions"][0]["data_payload"] == ["session_id", "target_pace"]
    assert graph["lint"]["passed"] is True
    assert graph["lint"]["error_count"] == 0
    assert graph["tokens_w3c"]["total_tokens"] > 0


def test_offline_prototype_html_includes_flows_surface_type_and_overlay_support(tmp_path: Path):
    project = _make_project("OverlayFlowApp")
    host_img = tmp_path / "host.png"
    sheet_img = tmp_path / "sheet.png"
    Image.new("RGB", (90, 160), "#F8FAFC").save(host_img, format="PNG")
    Image.new("RGB", (90, 120), "#FFFFFF").save(sheet_img, format="PNG")

    host_screen = Artboard(
        id="ab_host",
        project_id=project.id,
        parent_id=None,
        job_id=None,
        kind="screen",
        name="今日概览",
        status="pinned",
        image_path=str(host_img),
        source_url=None,
        width=90,
        height=160,
        aspect_ratio="9:16",
        canvas_bg=None,
        prompt="",
        x=0.0,
        y=0.0,
        metadata={},
        created_at="2026-01-01T00:00:00Z",
        page_id="pg_host",
    )
    sheet_screen = Artboard(
        id="ab_sheet",
        project_id=project.id,
        parent_id=None,
        job_id=None,
        kind="screen",
        name="快速筛选抽屉",
        status="pinned",
        image_path=str(sheet_img),
        source_url=None,
        width=90,
        height=120,
        aspect_ratio="3:4",
        canvas_bg=None,
        prompt="",
        x=120.0,
        y=0.0,
        metadata={},
        created_at="2026-01-01T00:00:00Z",
        page_id="pg_sheet",
    )
    page_host = Page(
        id="pg_host",
        project_id=project.id,
        name="今日概览",
        module="核心",
        role="home",
        extent="viewport",
        brief="首页",
        key_actions=("筛选",),
        navigates_to=("快速筛选抽屉",),
        required_states=(),
        primary_artboard_id=host_screen.id,
        status="approved",
        created_at="2026-01-01T00:00:00Z",
        blueprint={"surface_type": "screen"},
    )
    page_sheet = Page(
        id="pg_sheet",
        project_id=project.id,
        name="快速筛选抽屉",
        module="核心",
        role="modal",
        extent="viewport",
        brief="底部筛选浮层",
        key_actions=("确认",),
        navigates_to=(),
        required_states=(),
        primary_artboard_id=sheet_screen.id,
        status="approved",
        created_at="2026-01-01T00:00:00Z",
        blueprint={"surface_type": "bottom_sheet", "host_screen": "今日概览"},
    )
    link = PrototypeLink(
        id="lnk_modal",
        project_id=project.id,
        source_artboard_id=host_screen.id,
        target_artboard_id=sheet_screen.id,
        target_screen_name="快速筛选抽屉",
        hotspot_id="hs_modal",
        label="打开筛选",
        trigger="tap",
        transition="modal",
        x_pct=10.0,
        y_pct=80.0,
        w_pct=80.0,
        h_pct=12.0,
        created_at="2026-01-01T00:00:00Z",
        target_page_id=page_sheet.id,
    )
    flow = UserFlow(
        id="flow_filter",
        project_id=project.id,
        name="筛选训练计划",
        goal="在首页呼出底部筛选抽屉",
        persona="城市跑者",
        priority="P0",
        entry_page_id=page_host.id,
        transitions=(
            FlowTransition(
                id="tr_filter",
                flow_id="flow_filter",
                project_id=project.id,
                source_page_id=page_host.id,
                target_page_id=page_sheet.id,
                action_label="打开筛选",
                trigger="tap",
                source_state_key="default",
                target_state_key="default",
                condition="",
                data_payload=(),
                transition_kind="modal",
                order_index=0,
            ),
        ),
    )

    res = HandoffExporter().export(
        project=project,
        style=None,
        screens=[host_screen, sheet_screen],
        links=[link],
        entry_artboard_id=host_screen.id,
        export_dir=tmp_path / "export_overlay",
        pages=[page_host, page_sheet],
        flows=[flow],
    )

    proto_html = Path(res["html_path"]).read_text(encoding="utf-8")
    # Zero external CDN dependencies
    assert not re.search(r'<(?:link|script)[^>]+(?:https?://)', proto_html, flags=re.IGNORECASE)

    # Embedded DATA JSON includes flows & per-screen surface_type
    match = re.search(r"const DATA = (\{.*?\});\n", proto_html, flags=re.DOTALL)
    assert match is not None
    embedded = json.loads(match.group(1).replace("<\\/", "</"))
    screens_by_id = {s["id"]: s for s in embedded["screens"]}
    assert screens_by_id["ab_host"]["surface_type"] == "screen"
    assert screens_by_id["ab_sheet"]["surface_type"] == "bottom_sheet"
    assert len(embedded["flows"]) == 1
    assert embedded["flows"][0]["id"] == "flow_filter"
    assert embedded["flows"][0]["priority"] == "P0"

    # UI markers for UserFlow walkthrough & Overlay backdrop
    for marker in (
        'id="flow-select"',
        'id="flow-bar"',
        'id="overlay"',
        'id="overlay-close"',
        "OVERLAY_SURFACES",
        "openOverlay",
        "closeOverlay",
    ):
        assert marker in proto_html, f"missing marker: {marker}"
