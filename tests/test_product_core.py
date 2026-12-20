"""Product-core invariants for M1: readiness gates, site-map single source, primary-driven flow, semantics preservation."""

from __future__ import annotations

import io
import json
from pathlib import Path

import httpx
import pytest
from PIL import Image

from flowdraft import __version__
from flowdraft.domain import ProviderArtifact, ProviderSubmission, TaskStatus
from flowdraft.operations import CATALOG, Workbench
from flowdraft.providers import ImageProviderFactory
from flowdraft.repository import SqliteWorkspaceRepository
from flowdraft.web import RunningServer

IDEA = "面向城市跑步者的极简 AI 体能训练与配速分析 APP"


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


def _create_planned_project(workspace: Workbench) -> str:
    planned = workspace.invoke("ai.plan_product", {"idea": IDEA, "create_project": True})
    return planned["project"].id


def _anchor_first_exploration(workspace: Workbench, project_id: str) -> tuple[str, str]:
    exp = workspace.invoke(
        "ai.plan_explore",
        {"project": project_id, "count": 3, "execute_generation": True},
    )
    artboard_id = exp["execution"]["extracted_artboards"][0].id
    anchored = workspace.invoke(
        "studio.anchor",
        {"project": project_id, "artboard": artboard_id, "analyze": True},
    )
    return artboard_id, anchored["style"].id


# ---------------------------------------------------------------------------
# T1.1 ProjectReadiness: gates + executable NextAction
# ---------------------------------------------------------------------------


def test_readiness_gates_drive_actionable_next_steps(workspace: Workbench):
    planned = workspace.invoke("ai.plan_product", {"idea": IDEA, "create_project": True})
    pid = planned["project"].id

    summary = workspace.invoke("project.summary", {"project": pid})
    readiness = summary["readiness"]
    gates = {g["key"]: g for g in readiness["gates"]}
    assert set(gates) == {"G1", "G2", "G3", "G4", "G5"}
    assert gates["G1"]["status"] == "passed"
    assert gates["G2"]["status"] != "passed"
    assert 0 <= readiness["completion"] < 100

    # Every recommended step carries an executable payload.
    for step in summary["next_recommended_steps"]:
        assert step["operation"] in CATALOG
        assert isinstance(step["payload"], dict)
        assert step["reason"]

    explore_step = next(s for s in summary["next_recommended_steps"] if s["operation"] == "ai.plan_explore")
    assert explore_step["payload"]["project"] == pid
    assert explore_step["payload"].get("execute_generation") is True

    exp = workspace.invoke("ai.plan_explore", {"project": pid, "count": 3, "execute_generation": True})
    summary = workspace.invoke("project.summary", {"project": pid})
    anchor_step = next(s for s in summary["next_recommended_steps"] if s["operation"] == "studio.anchor")
    candidate_ids = {b["id"] for b in summary["artboards"] if b["kind"] == "exploration"}
    assert anchor_step["payload"]["artboard"] in candidate_ids
    assert anchor_step["payload"]["project"] == pid
    assert anchor_step["payload"]["analyze"] is True

    workspace.invoke(
        "studio.anchor",
        {"project": pid, "artboard": anchor_step["payload"]["artboard"], "analyze": True},
    )
    summary = workspace.invoke("project.summary", {"project": pid})
    gates = {g["key"]: g for g in summary["readiness"]["gates"]}
    assert gates["G2"]["status"] == "passed"
    prototype_step = next(s for s in summary["next_recommended_steps"] if s["operation"] == "ai.plan_prototype")
    assert prototype_step["payload"]["project"] == pid
    assert len(prototype_step["payload"]["pages"]) >= 1
    assert prototype_step["payload"].get("execute_generation") is True

    # Summary stays compact enough for an Agent context window.
    compact = json.dumps(summary, ensure_ascii=False)
    assert len(compact.encode("utf-8")) < 16_000


def test_pending_candidate_and_style_drift_are_detected(workspace: Workbench):
    pid = _create_planned_project(workspace)
    _, style_id = _anchor_first_exploration(workspace, pid)
    proto = workspace.invoke(
        "studio.prototype",
        {
            "project": pid,
            "screens": [{"name": "今日概览", "brief": "首页", "extent": "viewport"}],
            "mode": "single",
        },
    )
    primary = proto["artboards"][0]
    assert primary.style_id == style_id

    # A new iteration candidate is created but not adopted yet.
    rev = workspace.invoke("studio.iterate", {"artboard": primary.id, "change": "优化按钮层级"})
    candidate = rev["artboards"][0]

    summary = workspace.invoke("project.summary", {"project": pid})
    gates = {g["key"]: g for g in summary["readiness"]["gates"]}
    pending = gates["G3"]["evidence"]["pending_candidates"]
    assert any(c["artboard_id"] == candidate.id for c in pending)
    adopt_step = next(
        (s for s in summary["next_recommended_steps"] if s["operation"] == "page.adopt"),
        None,
    )
    assert adopt_step is not None
    assert adopt_step["payload"]["artboard"] == candidate.id

    # Anchoring a different style makes the old primary (style_id != active) drift.
    exp2 = workspace.invoke(
        "studio.explore",
        {"project": pid, "count": 2, "mode": "individual"},
    )
    workspace.invoke(
        "studio.anchor",
        {"project": pid, "artboard": exp2["artboards"][0].id, "name": "改版风格"},
    )
    summary2 = workspace.invoke("project.summary", {"project": pid})
    drift_pages = {d["page_id"] for d in summary2["style_drift"]}
    pages = {p.name: p for p in workspace.invoke("page.list", {"project": pid})}
    assert pages["今日概览"].id in drift_pages


def test_style_drift_governance_offers_adopt_batch_redraw_and_accept(workspace: Workbench):
    pid = _create_planned_project(workspace)
    _, style_a = _anchor_first_exploration(workspace, pid)
    proto = workspace.invoke(
        "studio.prototype",
        {
            "project": pid,
            "screens": [
                {"name": "今日概览", "brief": "首页", "extent": "viewport"},
                {"name": "计划列表", "brief": "计划列表", "extent": "viewport"},
            ],
            "mode": "sheet",
        },
    )
    primaries = proto["extracted_artboards"]
    assert len(primaries) == 2
    assert all(b.style_id == style_a for b in primaries)
    designed = {p.name: p for p in workspace.invoke("page.list", {"project": pid}) if p.primary_artboard_id}
    assert {"今日概览", "计划列表"} <= set(designed)

    # Switching the active StyleDNA makes every old primary drift (G2 partial + explicit drifted list).
    exp2 = workspace.invoke("studio.explore", {"project": pid, "count": 2, "mode": "individual"})
    anchored2 = workspace.invoke(
        "studio.anchor", {"project": pid, "artboard": exp2["artboards"][0].id, "name": "改版风格", "analyze": True}
    )
    style_b = anchored2["style"].id
    summary = workspace.invoke("project.summary", {"project": pid})
    g2 = next(g for g in summary["readiness"]["gates"] if g["key"] == "G2")
    assert g2["status"] == "partial"
    drifted = {d["page_id"]: d for d in g2["evidence"]["drifted"]}
    assert set(drifted) == {designed["今日概览"].id, designed["计划列表"].id}
    assert all(d["active_candidates"] == [] for d in drifted.values())

    # No active-style candidate yet -> one 4K batch redraw (adopt=true) covering all drifted pages.
    redraw = next(s for s in summary["next_recommended_steps"] if s["operation"] == "studio.batch_transform")
    CATALOG["studio.batch_transform"].validate(redraw["payload"])
    assert redraw["gate"] == "G2"
    assert redraw["payload"]["adopt"] is True
    assert set(redraw["payload"]["artboards"]) == {b.id for b in primaries}

    # A candidate already rendered in the active style is preferred: adopt first, redraw the rest.
    rev = workspace.invoke("studio.iterate", {"artboard": primaries[0].id, "change": "按新风格重绘"})
    candidate = rev["artboards"][0]
    assert candidate.style_id == style_b
    page1_id = next(
        d["page_id"] for d in drifted.values() if d["artboard_id"] == primaries[0].id
    )
    summary = workspace.invoke("project.summary", {"project": pid})
    g2 = next(g for g in summary["readiness"]["gates"] if g["key"] == "G2")
    drift_entry = next(d for d in g2["evidence"]["drifted"] if d["page_id"] == page1_id)
    assert drift_entry["active_candidates"] == [candidate.id]
    steps = summary["next_recommended_steps"]
    adopt_step = next(s for s in steps if s["operation"] == "page.adopt" and s["gate"] == "G2")
    assert adopt_step["payload"] == {"artboard": candidate.id, "page": page1_id}
    redraw = next(s for s in steps if s["operation"] == "studio.batch_transform")
    assert redraw["payload"]["artboards"] == [primaries[1].id]

    # Executing the gate's adopt step clears that page from drift.
    after_adopt = workspace.invoke("page.adopt", adopt_step["payload"])
    assert after_adopt["page"].primary_artboard_id == candidate.id
    summary = workspace.invoke("project.summary", {"project": pid})
    assert [d["page_id"] for d in summary["style_drift"]] == [designed["计划列表"].id]

    # The remaining drifted page is redrawn in one batch (up to 4) and auto-adopted -> G2 passes.
    redraw = next(s for s in summary["next_recommended_steps"] if s["operation"] == "studio.batch_transform")
    assert redraw["payload"]["artboards"] == [primaries[1].id]
    batch_res = workspace.invoke("studio.batch_transform", redraw["payload"])
    assert len(batch_res["adopted"]) == 1
    assert batch_res["adopted"][0]["artboard"].style_id == style_b
    summary = workspace.invoke("project.summary", {"project": pid})
    g2 = next(g for g in summary["readiness"]["gates"] if g["key"] == "G2")
    assert g2["status"] == "passed"
    assert summary["style_drift"] == []

    # Switching the active style again lets explicit accept-as-same-style clear drift without redrawing.
    exp3 = workspace.invoke("studio.explore", {"project": pid, "count": 2, "mode": "individual"})
    anchored3 = workspace.invoke(
        "studio.anchor", {"project": pid, "artboard": exp3["artboards"][0].id, "name": "第三版风格", "analyze": True}
    )
    style_c = anchored3["style"].id
    summary = workspace.invoke("project.summary", {"project": pid})
    assert len(summary["style_drift"]) == 2
    accepted = workspace.invoke(
        "studio.accept_style", {"project": pid, "pages": [designed["今日概览"].id, designed["计划列表"].id]}
    )
    assert accepted["count"] == 2
    assert accepted["style_id"] == style_c
    assert all(item["style_id"] == style_c for item in accepted["accepted"])
    summary = workspace.invoke("project.summary", {"project": pid})
    g2 = next(g for g in summary["readiness"]["gates"] if g["key"] == "G2")
    assert g2["status"] == "passed"
    assert summary["style_drift"] == []

    # Idempotent re-accept of an already conforming page succeeds without side effects.
    again = workspace.invoke("studio.accept_style", {"project": pid, "pages": [designed["今日概览"].id]})
    assert again["count"] == 1

    # Contract failures: unknown/foreign page, undesigned page, or a project without a StyleDNA.
    with pytest.raises(KeyError):
        workspace.invoke("studio.accept_style", {"project": pid, "pages": ["pg_missing"]})
    undesigned = next(
        p for p in workspace.invoke("page.list", {"project": pid}) if not p.primary_artboard_id
    )
    with pytest.raises(ValueError):
        workspace.invoke("studio.accept_style", {"project": pid, "pages": [undesigned.id]})
    other_pid = _create_planned_project(workspace)
    other_page = workspace.invoke("page.list", {"project": other_pid})[0]
    with pytest.raises(ValueError):
        workspace.invoke("studio.accept_style", {"project": pid, "pages": [other_page.id]})
    with pytest.raises(ValueError):
        workspace.invoke("studio.accept_style", {"project": other_pid, "pages": [other_page.id]})


def test_summary_board_digest_is_bounded_and_keeps_referenced_candidates(workspace: Workbench):
    pid = _create_planned_project(workspace)
    _anchor_first_exploration(workspace, pid)
    proto = workspace.invoke(
        "studio.prototype",
        {
            "project": pid,
            "screens": [
                {"name": "今日概览", "brief": "首页", "extent": "viewport"},
                {"name": "计划列表", "brief": "列表", "extent": "viewport"},
            ],
            "mode": "sheet",
        },
    )
    primary_a = proto["extracted_artboards"][0]
    cand1 = workspace.invoke("studio.iterate", {"artboard": primary_a.id, "change": "第一版改稿"})["artboards"][0]
    cand2 = workspace.invoke("studio.iterate", {"artboard": primary_a.id, "change": "第二版改稿"})["artboards"][0]

    # Pending candidates referenced by the gate stay in the digest, ready to be adopted directly.
    summary = workspace.invoke("project.summary", {"project": pid})
    digest_ids = {b["id"] for b in summary["artboards"]}
    adopt_step = next(s for s in summary["next_recommended_steps"] if s["operation"] == "page.adopt")
    referenced = adopt_step["payload"]["artboard"]
    assert referenced in {cand1.id, cand2.id}
    assert referenced in digest_ids

    # Once a newer version is adopted, superseded drafts stop inflating the summary digest.
    workspace.invoke("page.adopt", adopt_step["payload"])
    stale = cand2 if referenced == cand1.id else cand1
    summary = workspace.invoke("project.summary", {"project": pid})
    digest_ids = {b["id"] for b in summary["artboards"]}
    assert referenced in digest_ids
    assert stale.id not in digest_ids
    assert summary["artboards_total"] > len(summary["artboards"])

    # An active-style candidate referenced by G2 drift remains visible while stale drafts stay hidden.
    exp2 = workspace.invoke("studio.explore", {"project": pid, "count": 2, "mode": "individual"})
    workspace.invoke(
        "studio.anchor", {"project": pid, "artboard": exp2["artboards"][0].id, "name": "改版风格", "analyze": True}
    )
    rev = workspace.invoke("studio.iterate", {"artboard": referenced, "change": "按新风格重绘"})["artboards"][0]
    summary = workspace.invoke("project.summary", {"project": pid})
    digest_ids = {b["id"] for b in summary["artboards"]}
    assert rev.id in digest_ids
    assert stale.id not in digest_ids
    drifted = next(d for d in summary["style_drift"] if d["artboard_id"] == referenced)
    assert rev.id in drifted["active_candidates"]


# ---------------------------------------------------------------------------
# T1.2 SiteMap single source of truth + exact binding + no exploration pollution
# ---------------------------------------------------------------------------


def test_sitemap_single_source_exact_binding_and_no_exploration_pollution(workspace: Workbench):
    pid = _create_planned_project(workspace)
    workspace.invoke(
        "page.upsert",
        {
            "project": pid,
            "name": "今日概览详情",
            "module": "今日",
            "role": "detail",
            "brief": "从首页卡片进入的训练详情页",
        },
    )
    # Exploration boards must never be promoted into product pages by site-map planning.
    workspace.invoke("studio.explore", {"project": pid, "count": 3, "mode": "sheet", "auto_extract": True})
    workspace.invoke("ai.plan_sitemap", {"project": pid, "sync_to_project": True})

    pages = workspace.invoke("page.list", {"project": pid})
    names = {p.name for p in pages}
    assert not any(n.startswith("方向") for n in names)
    assert "今日概览详情" in names

    # Exact-name binding: a screen named 今日概览 binds to 今日概览, never to 今日概览详情.
    proto = workspace.invoke(
        "studio.prototype",
        {
            "project": pid,
            "screens": [{"name": "今日概览", "brief": "首页", "extent": "viewport"}],
            "mode": "single",
        },
    )
    home = proto["artboards"][0]
    pages_by_name = {p.name: p for p in workspace.invoke("page.list", {"project": pid})}
    assert home.page_id == pages_by_name["今日概览"].id
    assert pages_by_name["今日概览"].primary_artboard_id == home.id
    assert pages_by_name["今日概览详情"].primary_artboard_id is None

    # A newer screen with the same exact name binds to the page but never silently replaces the primary.
    proto2 = workspace.invoke(
        "studio.prototype",
        {
            "project": pid,
            "screens": [{"name": "今日概览", "brief": "首页新版", "extent": "viewport"}],
            "mode": "single",
        },
    )
    newer = proto2["artboards"][0]
    pages_by_name = {p.name: p for p in workspace.invoke("page.list", {"project": pid})}
    assert newer.page_id == pages_by_name["今日概览"].id
    assert pages_by_name["今日概览"].primary_artboard_id == home.id

    # product_spec.site_map is a read-only projection of pages and is never written back by sync.
    raw_spec = workspace.repo.get_project(pid).product_spec or {}
    raw_names = {n.get("name") for n in (raw_spec.get("site_map") or [])}
    assert "今日概览详情" not in raw_names

    snap = workspace.invoke("project.snapshot", {"project": pid})
    projected = snap.project.product_spec["site_map"]
    assert {n["name"] for n in projected} == set(pages_by_name)

    summary = workspace.invoke("project.summary", {"project": pid})
    assert summary["sitemap"]["total"] == len(pages_by_name)


# ---------------------------------------------------------------------------
# T1.3 Semantic preservation in extraction / retry + precise page targeting
# ---------------------------------------------------------------------------


def test_sheet_extraction_and_job_retry_preserve_page_and_style_metadata(workspace: Workbench):
    pid = _create_planned_project(workspace)
    exp = workspace.invoke("studio.explore", {"project": pid, "count": 3, "mode": "sheet", "auto_extract": True})
    anchor_id = exp["extracted_artboards"][0].id
    style = workspace.invoke("studio.anchor", {"project": pid, "artboard": anchor_id, "analyze": False})["style"]

    proto = workspace.invoke(
        "studio.prototype",
        {
            "project": pid,
            "screens": [
                {"name": "今日概览", "brief": "首页", "extent": "viewport"},
                {"name": "计划列表", "brief": "计划", "extent": "scroll"},
            ],
            "mode": "sheet",
            "auto_extract": True,
        },
    )
    extracted = proto["extracted_artboards"]
    assert len(extracted) == 2
    for board in extracted:
        assert board.style_id == style.id
        assert board.page_id is not None

    page = next(p for p in workspace.invoke("page.list", {"project": pid}) if p.name == "今日概览")
    payload = {
        "label": "重试页",
        "kind": "screen",
        "prompt": "retry prompt",
        "image_size": "4K",
        "aspect_ratio": "9:16",
        "canvas_bg": None,
        "reference_paths": [],
        "reference_urls": [],
        "expected_labels": [],
        "metadata": {},
        "page_id": page.id,
        "style_id": style.id,
    }
    job = workspace.repo.create_job(pid, "studio.prototype", "fake", {}, [payload])
    task = workspace.repo.get_job(job.id).tasks[0]
    workspace.repo.update_job_task(task.id, status=TaskStatus.FAILED, error="boom")

    class FakeProvider:
        name = "fake"

        def submit(self, task_payload, idempotency_key):
            buf = io.BytesIO()
            Image.new("RGB", (90, 160), "#ffffff").save(buf, format="PNG")
            return ProviderSubmission(TaskStatus.COMPLETED, artifacts=(ProviderArtifact(content=buf.getvalue()),))

        def poll(self, provider_task_id):
            raise AssertionError("should not poll")

    workspace.studio.providers = type("Factory", (), {"create": lambda self, name=None: FakeProvider()})()
    retried = workspace.invoke("job.retry", {"job": job.id})
    board = retried["artboards"][0]
    assert board.page_id == page.id
    assert board.style_id == style.id


def test_plan_prototype_targets_pages_precisely(workspace: Workbench):
    pid = _create_planned_project(workspace)
    _anchor_first_exploration(workspace, pid)
    pages = workspace.invoke("page.list", {"project": pid})
    target = pages[1]

    res = workspace.invoke(
        "ai.plan_prototype",
        {"project": pid, "pages": [target.id], "execute_generation": True},
    )
    assert res["engine"] == "sitemap"
    assert [s.name for s in res["plan"].screens] == [target.name]
    produced = res["execution"]["extracted_artboards"] or res["execution"]["artboards"]
    assert produced[0].name == target.name

    page_after = next(p for p in workspace.invoke("page.list", {"project": pid}) if p.id == target.id)
    assert page_after.primary_artboard_id == produced[0].id


# ---------------------------------------------------------------------------
# T1.4 Primary-driven prototype flow / export / deliverables
# ---------------------------------------------------------------------------


def test_prototype_flow_and_export_are_primary_driven_and_record_deliverables(workspace: Workbench):
    pid = _create_planned_project(workspace)
    _, _ = _anchor_first_exploration(workspace, pid)
    proto = workspace.invoke(
        "studio.prototype",
        {
            "project": pid,
            "screens": [
                {"name": "今日概览", "brief": "首页", "extent": "viewport"},
                {"name": "计划列表", "brief": "计划", "extent": "scroll"},
            ],
            "mode": "sheet",
            "auto_extract": True,
        },
    )
    screens = proto["extracted_artboards"]
    home = next(b for b in screens if b.name == "今日概览")
    pages = {p.name: p for p in workspace.invoke("page.list", {"project": pid})}
    assert pages["今日概览"].primary_artboard_id == home.id
    assert pages["计划列表"].primary_artboard_id == next(b for b in screens if b.name == "计划列表").id

    workspace.invoke("ai.analyze_artboard", {"artboard": home.id, "sync_links": True})
    rev = workspace.invoke("studio.iterate", {"artboard": home.id, "change": "优化间距"})
    candidate = rev["artboards"][0]
    assert candidate.page_id == pages["今日概览"].id

    state_res = workspace.invoke("studio.iterate", {"artboard": home.id, "states": ["empty"]})
    state = state_res["artboards"][0]
    assert state.kind == "state"
    assert state.page_id == pages["今日概览"].id

    flow = workspace.invoke("prototype.flow", {"project": pid})
    ids = {b.id for b in flow["screens"]}
    assert home.id in ids
    assert state.id in ids
    assert candidate.id not in ids
    assert all(b.kind != "exploration" for b in flow["screens"])
    assert all(b.status != "archived" for b in flow["screens"])
    assert flow["entry_artboard_id"] == home.id
    assert all(l.source_artboard_id in ids for l in flow["links"])
    assert all(l.target_artboard_id is None or l.target_artboard_id in ids for l in flow["links"])

    export = workspace.invoke("prototype.export", {"project": pid})
    handoff = json.loads(Path(export["handoff_path"]).read_text(encoding="utf-8"))
    assert {s["id"] for s in handoff["screens"]} == ids
    assert handoff["pages"]
    html_doc = Path(export["html_path"]).read_text(encoding="utf-8")
    assert "FlowDraft v5" in Path(export["css_path"]).read_text(encoding="utf-8")
    assert candidate.id not in html_doc

    summary = workspace.invoke("project.summary", {"project": pid})
    assert summary["deliverables"][-1]["kind"] == "prototype"
    gates = {g["key"]: g for g in summary["readiness"]["gates"]}
    assert gates["G5"]["status"] in {"passed", "partial"}
    assert gates["G5"]["evidence"]["prototype_export_id"] == export["export_id"]


# ---------------------------------------------------------------------------
# T1.6 Agent compact receipts + tool coverage
# ---------------------------------------------------------------------------


def test_agent_compaction_semantic_fields_and_delivery_tool_coverage(workspace: Workbench):
    from flowdraft.agent import AGENT_ACTION_OPS
    from flowdraft.serialization import compact_tool_result

    for op in ("studio.export", "studio.matting", "studio.feedback", "prototype.link_delete", "artboard.update"):
        assert op in AGENT_ACTION_OPS

    compact = compact_tool_result(
        "ai.analyze_artboard",
        {
            "semantic": {
                "screen_role": "home",
                "summary": "首页",
                "hotspots": [{}, {}],
                "critique": {"score": 8.0},
                "missing_screens": [{"name": "设置"}],
                "suggested_states": ["empty", "dark"],
                "next_actions": [{"operation": "ai.plan_states", "title": "扩展状态", "reason": "补齐"}],
            }
        },
    )
    assert compact["semantic"]["screen_role"] == "home"
    assert compact["semantic"]["hotspots"] == 2
    assert compact["semantic"]["suggested_states"] == ["empty", "dark"]
    assert compact["semantic"]["next_actions"][0]["operation"] == "ai.plan_states"


# ---------------------------------------------------------------------------
# T1.5 Web hardening & version / LAN / favicon
# ---------------------------------------------------------------------------


def test_http_catalog_version_export_path_safety_favicon_and_upload_limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("FLOWDRAFT_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("FLOWDRAFT_DB", str(tmp_path / "studio.sqlite3"))
    monkeypatch.setenv("FLOWDRAFT_OUTPUT", str(tmp_path / "files"))
    monkeypatch.setenv("FLOWDRAFT_PROVIDER", "mock")
    monkeypatch.setenv("FLOWDRAFT_INTELLIGENCE", "mock")
    monkeypatch.setenv("FLOWDRAFT_MAX_UPLOAD_MB", "1")

    with RunningServer() as srv:
        base = srv.base_url
        cat = httpx.get(f"{base}/api/catalog").json()
        assert cat["version"] == __version__ == "5.0.0"
        assert cat["openapi_url"] == "/openapi.json"

        openapi_resp = httpx.get(f"{base}/openapi.json")
        assert openapi_resp.status_code == 200
        openapi_paths = openapi_resp.json()["paths"]
        assert len(CATALOG) == 71
        for op_name in CATALOG:
            assert f"/api/{op_name}" in openapi_paths

        fav = httpx.get(f"{base}/favicon.ico")
        assert fav.status_code in {200, 204}

        trav = httpx.get(f"{base}/files/export/..%2F..%2Fstudio.sqlite3")
        assert trav.status_code in {400, 404}
        assert b"SQLite" not in trav.content

        proj = httpx.post(
            f"{base}/api/project.create",
            json={"name": "安全测试", "brief": "上传大小限制与导出路径校验", "platform": "web"},
        ).json()
        big = httpx.post(
            f"{base}/api/upload?project={proj['id']}&filename=big.png",
            content=b"\x89PNG\r\n" + b"0" * (1024 * 1024 + 64),
        )
        assert big.status_code == 413
        assert big.json()["error"] == "payload_too_large"

        # Artboard images are fetchable over HTTP through the image_url exposed in project.summary.
        planned = httpx.post(
            f"{base}/api/ai.plan_product",
            json={"idea": "面向独立咖啡店的会员与订单管理小程序", "create_project": True},
        ).json()
        pid = planned["project"]["id"]
        httpx.post(f"{base}/api/studio.explore", json={"project": pid, "count": 2, "mode": "individual"})
        summary = httpx.post(f"{base}/api/project.summary", json={"project": pid}).json()
        with_image = next(b for b in summary["artboards"] if b["image_url"])
        img = httpx.get(f"{base}{with_image['image_url']}")
        assert img.status_code == 200
        assert img.headers["content-type"].startswith("image/png")


# ---------------------------------------------------------------------------
# T3.1 Agent autonomy: next_recommended_steps must converge to a complete project
# ---------------------------------------------------------------------------


def test_next_recommended_steps_converge_to_complete_without_loops(workspace: Workbench):
    planned = workspace.invoke("ai.plan_product", {"idea": IDEA, "create_project": True})
    project = planned["project"]
    pid = getattr(project, "id", None) or project["id"]

    executed: set[tuple[str, str]] = set()
    trace: list[str] = []
    for _ in range(40):
        summary = workspace.invoke("project.summary", {"project": pid})
        steps = summary["next_recommended_steps"]
        if not steps:
            break
        step = steps[0]
        # Every recommended payload must satisfy its operation contract as-is (no re-derivation needed).
        CATALOG[step["operation"]].validate(step["payload"])
        key = (step["operation"], json.dumps(step["payload"], sort_keys=True, ensure_ascii=False))
        assert key not in executed, f"next action looped: {step['operation']} {step['payload']}"
        executed.add(key)
        trace.append(step["operation"])
        workspace.invoke(step["operation"], step["payload"])
    else:
        raise AssertionError(f"agent loop did not converge: {trace}")

    summary = workspace.invoke("project.summary", {"project": pid})
    assert summary["readiness"]["completion"] == 100
    assert all(g["status"] == "passed" for g in summary["readiness"]["gates"])
    assert any(d["kind"] == "prototype" for d in summary["deliverables"])
    assert "ai.plan_explore" in trace and "prototype.export" in trace
    # Token economy: the Agent's primary digest stays compact even for a fully delivered project.
    from flowdraft.serialization import JsonValueEncoder

    assert len(json.dumps(summary, cls=JsonValueEncoder, ensure_ascii=False).encode("utf-8")) < 8 * 1024
    assert all(
        b["image_url"] == f"/files/artboard/{b['id']}" for b in summary["artboards"] if b.get("image_url")
    )


def test_plan_product_accepts_name_override_and_mock_names_are_readable(workspace: Workbench):
    coffee = workspace.invoke("ai.plan_product", {"idea": "面向独立咖啡店的会员与订单管理小程序", "create_project": True})
    coffee_name = coffee["project"]["name"] if isinstance(coffee["project"], dict) else coffee["project"].name
    assert coffee_name == "会员与订单管理"
    assert "…" not in coffee_name

    named = workspace.invoke(
        "ai.plan_product",
        {"idea": "面向独立咖啡店的会员与订单管理小程序", "name": "晨间咖啡会员", "create_project": True},
    )
    named_project = named["project"]
    named_name = named_project["name"] if isinstance(named_project, dict) else named_project.name
    assert named_name == "晨间咖啡会员"
    assert named["spec"].name == "晨间咖啡会员"


def test_completion_advances_inside_partial_gates(workspace: Workbench):
    pid = _create_planned_project(workspace)
    _anchor_first_exploration(workspace, pid)
    workspace.invoke("ai.plan_prototype", {"project": pid, "execute_generation": True})
    summary = workspace.invoke("project.summary", {"project": pid})
    gates = {g["key"]: g for g in summary["readiness"]["gates"]}
    assert gates["G3"]["status"] == "partial"
    before = summary["readiness"]["completion"]
    step = next(s for s in summary["next_recommended_steps"] if s["operation"] == "ai.analyze_artboard")
    workspace.invoke(step["operation"], step["payload"])
    after = workspace.invoke("project.summary", {"project": pid})["readiness"]["completion"]
    assert after > before, "analyzing a primary inside a partial G3 gate must move completion"


def test_descriptive_required_states_are_covered_after_plan_states(workspace: Workbench):
    pid = _create_planned_project(workspace)
    _, style_id = _anchor_first_exploration(workspace, pid)
    assert style_id
    page = workspace.invoke(
        "page.upsert",
        {
            "project": pid,
            "name": "训练详情",
            "module": "训练",
            "extent": "viewport",
            "brief": "展示今日训练处方与开始按钮",
            "required_states": [
                "初始：圆环为零，未建计划时提供自由训练入口",
                "已完成：保存后更新圆环，训练卡可进入复盘",
            ],
        },
    )
    workspace.invoke("ai.plan_prototype", {"project": pid, "pages": [page.id], "execute_generation": True})

    summary = workspace.invoke("project.summary", {"project": pid})
    gates = {g["key"]: g for g in summary["readiness"]["gates"]}
    assert gates["G4"]["status"] == "partial"
    assert gates["G4"]["evidence"]["missing"][0]["missing"] == [
        "初始：圆环为零，未建计划时提供自由训练入口",
        "已完成：保存后更新圆环，训练卡可进入复盘",
    ]
    state_step = next(s for s in summary["next_recommended_steps"] if s["operation"] == "ai.plan_states")
    assert state_step["payload"]["states"] == [
        "初始：圆环为零，未建计划时提供自由训练入口",
        "已完成：保存后更新圆环，训练卡可进入复盘",
    ]
    workspace.invoke("ai.plan_states", state_step["payload"])

    summary = workspace.invoke("project.summary", {"project": pid})
    gates = {g["key"]: g for g in summary["readiness"]["gates"]}
    assert gates["G4"]["status"] == "passed", gates["G4"]
    # Re-planning the same page is now a no-op: existing states are never regenerated.
    again = workspace.invoke(
        "ai.plan_states",
        {"artboard": state_step["payload"]["artboard"], "execute_generation": False},
    )
    assert again["plan"].states == []


def test_unresolved_link_targets_become_actionable_pages_and_bind(workspace: Workbench):
    pid = _create_planned_project(workspace)
    _anchor_first_exploration(workspace, pid)
    page = workspace.invoke(
        "page.upsert",
        {"project": pid, "name": "今日概览", "module": "核心", "extent": "viewport", "brief": "首页"},
    )
    workspace.invoke("ai.plan_prototype", {"project": pid, "pages": [page.id], "execute_generation": True})
    pages = {p.name: p for p in workspace.invoke("page.list", {"project": pid})}
    primary_id = pages["今日概览"].primary_artboard_id
    assert primary_id

    workspace.invoke(
        "prototype.link_upsert",
        {
            "project": pid,
            "source_artboard": primary_id,
            "target_screen_name": "应用设置",
            "label": "点击设置",
            "x_pct": 10.0,
            "y_pct": 10.0,
            "w_pct": 20.0,
            "h_pct": 8.0,
        },
    )
    summary = workspace.invoke("project.summary", {"project": pid})
    gates = {g["key"]: g for g in summary["readiness"]["gates"]}
    assert "应用设置" in gates["G3"]["evidence"]["unresolved_screens"]
    assert "应用设置" in gates["G3"]["evidence"]["unresolved_without_page"]
    resolve_step = next(s for s in summary["next_recommended_steps"] if s["operation"] == "prototype.link_resolve")
    assert "应用设置" in resolve_step["payload"]["targets"]

    res = workspace.invoke("prototype.link_resolve", resolve_step["payload"])
    assert [p.name for p in res["created_pages"]] == ["应用设置"]

    summary = workspace.invoke("project.summary", {"project": pid})
    gates = {g["key"]: g for g in summary["readiness"]["gates"]}
    assert "应用设置" in [p["name"] for p in gates["G3"]["evidence"]["undesigned_pages"]]
    new_page = next(p for p in workspace.invoke("page.list", {"project": pid}) if p.name == "应用设置")
    workspace.invoke("ai.plan_prototype", {"project": pid, "pages": [new_page.id], "execute_generation": True})

    flow = workspace.invoke("prototype.flow", {"project": pid})
    bound = [l for l in flow["links"] if l.target_screen_name == "应用设置"]
    assert bound and bound[0].target_artboard_id
    assert "应用设置" not in flow["unresolved_screens"]


def test_non_product_boards_never_enter_summary_stats_or_flow(workspace: Workbench):
    """B-32: exploration / system / asset boards are visual references and never count as product pages."""
    pid = _create_planned_project(workspace)
    exp = workspace.invoke("studio.explore", {"project": pid, "count": 2, "mode": "individual"})
    exploration_ids = {b.id for b in exp["artboards"]}
    assert exploration_ids
    workspace.invoke("studio.anchor", {"project": pid, "artboard": exp["artboards"][0].id, "analyze": True})
    workspace.invoke("ai.plan_prototype", {"project": pid, "execute_generation": True})
    system = workspace.invoke("studio.system", {"project": pid})
    system_ids = {b.id for b in system["artboards"]}
    assert system_ids
    assets = workspace.invoke("studio.assets", {"project": pid, "category": "icon", "items": ["首页", "我的"]})
    asset_ids = {b.id for b in assets.get("artboards", [])} | {
        b.id for b in (assets.get("execution") or {}).get("artboards", [])
    }
    non_product = exploration_ids | system_ids | asset_ids

    pages = workspace.invoke("page.list", {"project": pid})
    primary_ids = {p.primary_artboard_id for p in pages if p.primary_artboard_id}
    summary = workspace.invoke("project.summary", {"project": pid})
    gates = {g["key"]: g for g in summary["readiness"]["gates"]}
    g3 = gates["G3"]["evidence"]
    assert g3["primary_screens"] == len(primary_ids)
    assert g3["analyzed_primaries"] == 0  # non-product boards are never counted as analyzed pages
    undesigned_ids = {item["id"] for item in g3["undesigned_pages"]}
    assert undesigned_ids <= {p.id for p in pages if not p.primary_artboard_id}
    assert not (primary_ids & non_product)
    for step in summary["next_recommended_steps"]:
        payload = step["payload"]
        assert payload.get("artboard") not in non_product
        assert not (set(payload.get("pages") or []) & non_product)

    flow = workspace.invoke("prototype.flow", {"project": pid})
    assert not ({b.id for b in flow["screens"]} & non_product)
    assert all(b.kind in {"screen", "state", "imported"} for b in flow["screens"])


def test_style_anchor_screen_never_leaks_page_ownership_to_new_screens(workspace: Workbench):
    """A style anchored on a page screen is a visual reference only: newly designed or transformed screens
    must belong to the page they were designed for (exact-name binding), never to the anchor's page."""
    pid = _create_planned_project(workspace)
    pages = workspace.invoke("page.list", {"project": pid})
    first, second = pages[0], pages[1]

    # Design the first page, then anchor the active StyleDNA on that screen artboard (it carries page_id).
    seeded = workspace.invoke("ai.plan_prototype", {"project": pid, "pages": [first.id], "execute_generation": True})
    anchor_screen = (seeded["execution"]["extracted_artboards"] or seeded["execution"]["artboards"])[0]
    assert anchor_screen.page_id == first.id
    style = workspace.invoke("studio.anchor", {"project": pid, "artboard": anchor_screen.id, "analyze": True})["style"]

    # AI prototype planning for the remaining page must bind the produced screen to that page.
    planned = workspace.invoke("ai.plan_prototype", {"project": pid, "pages": [second.id], "execute_generation": True})
    produced = (planned["execution"]["extracted_artboards"] or planned["execution"]["artboards"])[0]
    assert produced.name == second.name
    assert produced.page_id == second.id
    assert produced.parent_id != anchor_screen.id
    pages_after = {p.id: p for p in workspace.invoke("page.list", {"project": pid})}
    assert pages_after[second.id].primary_artboard_id == produced.id
    assert pages_after[second.id].status in {"designed", "reviewed"}
    assert pages_after[first.id].primary_artboard_id == anchor_screen.id

    # The previously looping step must disappear: G3 now moves on to the pages that are still undesigned.
    summary = workspace.invoke("project.summary", {"project": pid})
    g3 = next(g for g in summary["readiness"]["gates"] if g["key"] == "G3")
    assert "2 个页面尚未生成主原型" in g3["summary"]
    remaining = [p.id for p in pages if p.id not in {first.id, second.id}]
    plan_steps = [s for s in summary["next_recommended_steps"] if s["operation"] == "ai.plan_prototype"]
    assert plan_steps and set(plan_steps[0]["payload"]["pages"]) == set(remaining)

    # A flow sheet designed against a screen anchor belongs to no single page; its children bind by name.
    sheet = workspace.invoke(
        "studio.prototype",
        {
            "project": pid,
            "screens": [
                {"name": first.name, "brief": "首页", "extent": "viewport"},
                {"name": second.name, "brief": "列表", "extent": "viewport"},
            ],
            "mode": "sheet",
            "auto_extract": True,
        },
    )
    sheet_board = sheet["artboards"][0]
    assert sheet_board.kind == "flow_sheet"
    assert sheet_board.page_id is None
    assert sheet_board.style_id == style.id
    by_name = {b.name: b for b in sheet["extracted_artboards"]}
    assert by_name[first.name].page_id == first.id
    assert by_name[second.name].page_id == second.id


def test_digest_hides_unreferenced_state_candidates_but_canvas_snapshot_keeps_them(workspace: Workbench):
    pid = _create_planned_project(workspace)
    _anchor_first_exploration(workspace, pid)
    proto = workspace.invoke(
        "studio.prototype",
        {
            "project": pid,
            "screens": [
                {"name": "今日概览", "brief": "首页", "extent": "viewport"},
                {"name": "计划列表", "brief": "列表", "extent": "viewport"},
            ],
            "mode": "sheet",
            "auto_extract": True,
        },
    )
    primary = next(b for b in proto["extracted_artboards"] if b.name == "今日概览")  # Artboard model
    assert hasattr(primary, "id")
    primary_id = primary.id
    ws = workspace.invoke(
        "ai.plan_states",
        {"artboard": primary_id, "states": ["empty", "loading", "dark"], "execute_generation": True},
    )
    state_ids = {b.id for b in ws["execution"]["artboards"]}
    assert len(state_ids) == 3

    summary = workspace.invoke("project.summary", {"project": pid})
    digest_ids = {b["id"] for b in summary["artboards"]}
    assert not (state_ids & digest_ids)
    assert summary["artboards_total"] > len(summary["artboards"])
    assert primary_id in digest_ids

    snapshot = workspace.invoke("project.snapshot", {"project": pid})
    assert state_ids <= {b.id for b in snapshot.artboards}


# ---------------------------------------------------------------------------
# T7.3 & T7.5: Moodboard exploration, visual decision gate, summary layering
# ---------------------------------------------------------------------------


def test_explore_moodboard_reference_artboards_and_domain_divergence(workspace: Workbench):
    pid = _create_planned_project(workspace)

    # Without hints, compile_explore uses product brief & brand_keywords rather than hardcoded generic axes.
    dry = workspace.invoke("studio.explore", {"project": pid, "count": 3, "execute": False})
    prompt = dry["plan"].tasks[0].prompt
    assert "高能运动张力" not in prompt
    assert "暗黑数据仪表" not in prompt
    assert "NO outer drop shadow" not in prompt
    assert "orthogon" in prompt.lower()

    # Generate initial exploration boards and fuse two of them as moodboard references.
    exp = workspace.invoke("studio.explore", {"project": pid, "count": 3, "mode": "sheet", "auto_extract": True})
    extracted = exp["extracted_artboards"]
    assert len(extracted) == 3

    fused = workspace.invoke(
        "studio.explore",
        {
            "project": pid,
            "count": 2,
            "reference_artboards": [extracted[0].id, extracted[1].id],
            "execute": False,
        },
    )
    fused_task = fused["plan"].tasks[0]
    assert len(fused_task.reference_paths) == 2
    assert "Moodboard fusion" in fused_task.prompt
    assert fused_task.metadata["reference_artboards"] == [extracted[0].id, extracted[1].id]

    # Foreign-project reference_artboards must be rejected.
    other_pid = _create_planned_project(workspace)
    other_exp = workspace.invoke("studio.explore", {"project": other_pid, "count": 1, "mode": "individual"})
    with pytest.raises(ValueError):
        workspace.invoke(
            "studio.explore",
            {"project": pid, "count": 2, "reference_artboards": [other_exp["artboards"][0].id], "execute": False},
        )


def test_summary_keeps_all_explorations_decision_modes_active_jobs_warnings_and_index_detail(workspace: Workbench):
    pid = _create_planned_project(workspace)
    exp = workspace.invoke("studio.explore", {"project": pid, "count": 3, "mode": "sheet", "auto_extract": True})
    exp_ids = [b.id for b in exp["extracted_artboards"]]
    assert len(exp_ids) == 3

    # B-79: all non-archived exploration boards must appear in project.summary.artboards, and G2 uses mode='decide'.
    summary = workspace.invoke("project.summary", {"project": pid})
    summary_board_ids = {b["id"] for b in summary["artboards"]}
    assert set(exp_ids) <= summary_board_ids
    g2 = next(g for g in summary["readiness"]["gates"] if g["key"] == "G2")
    assert g2["evidence"]["exploration_ids"] == exp_ids
    assert g2["evidence"]["requires_visual_choice"] is True
    anchor_step = next(s for s in summary["next_recommended_steps"] if s["operation"] == "studio.anchor")
    assert anchor_step["mode"] == "decide"

    # Anchor style, create a primary screen, an iteration candidate (mode='review'), and a low-score critique.
    workspace.invoke("studio.anchor", {"project": pid, "artboard": exp_ids[1], "analyze": True})
    proto = workspace.invoke(
        "studio.prototype",
        {
            "project": pid,
            "screens": [{"name": "今日概览", "brief": "首页", "extent": "viewport"}],
            "mode": "single",
        },
    )
    primary = proto["artboards"][0]
    workspace.invoke("studio.iterate", {"artboard": primary.id, "change": "增强视觉层次"})
    workspace.repo.update_artboard(
        primary.id,
        semantic={
            "summary": "首页",
            "screen_role": "home",
            "critique": {
                "score": 6.4,
                "strengths": [],
                "issues": [
                    {
                        "severity": "high",
                        "area": "顶部栏",
                        "x_pct": 12.0,
                        "y_pct": 8.0,
                        "problem": "主标题对比度不足",
                        "suggestion": "提高文字对比度",
                    }
                ],
            },
        },
    )

    # Seed active jobs (PENDING and UNKNOWN) alongside already completed jobs.
    pending_job = workspace.repo.create_job(pid, "studio.prototype", "mock", {}, [{"label": "pending"}])
    workspace.repo.update_job_task(pending_job.tasks[0].id, status=TaskStatus.PENDING)
    unknown_job = workspace.repo.create_job(pid, "studio.iterate", "mock", {}, [{"label": "unknown"}])
    workspace.repo.update_job_task(unknown_job.tasks[0].id, status=TaskStatus.UNKNOWN, error="timeout")

    full_summary = workspace.invoke("project.summary", {"project": pid, "detail": "full"})
    adopt_step = next(s for s in full_summary["next_recommended_steps"] if s["operation"] == "page.adopt")
    assert adopt_step["mode"] == "review"

    assert len(full_summary["quality_warnings"]) == 1
    assert full_summary["quality_warnings"][0]["artboard_id"] == primary.id
    assert full_summary["quality_warnings"][0]["score"] == 6.4
    assert full_summary["quality_warnings"][0]["high_issues_count"] == 1
    g3 = next(g for g in full_summary["readiness"]["gates"] if g["key"] == "G3")
    assert g3["evidence"]["quality_warnings"] == full_summary["quality_warnings"]

    active_by_id = {j["id"]: j for j in full_summary["active_jobs"]}
    assert pending_job.id in active_by_id
    assert unknown_job.id in active_by_id
    assert set(active_by_id[pending_job.id]) == {"id", "operation", "status", "created_at"}
    assert active_by_id[unknown_job.id]["status"] == "unknown"

    # detail='index' omits verbose static fields & duplicate top-level style_drift and is notably smaller.
    index_summary = workspace.invoke("project.summary", {"project": pid, "detail": "index"})
    assert "brief" not in index_summary["project"]
    assert "constraints" not in index_summary["project"]
    assert "style_drift" not in index_summary
    assert index_summary["active_jobs"] == full_summary["active_jobs"]
    assert index_summary["quality_warnings_count"] == len(full_summary["quality_warnings"])
    assert index_summary["quality_warnings"][0]["artboard_id"] == primary.id
    assert "top_issues" not in index_summary["quality_warnings"][0]
    full_size = len(json.dumps(full_summary, ensure_ascii=False).encode("utf-8"))
    index_size = len(json.dumps(index_summary, ensure_ascii=False).encode("utf-8"))
    assert index_size < full_size
    assert index_size < 4096
