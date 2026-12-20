"""Concurrency foundation (T6.0) + UNKNOWN recovery, cancellation & async Job SSE (T6.5) tests."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import io
import json
from pathlib import Path
import threading
import time

from fastapi.testclient import TestClient
from PIL import Image
import pytest

from flowdraft.domain import CompiledPlan, CompiledTask, JobStatus, ProviderArtifact, ProviderSubmission, TaskStatus
from flowdraft.job_runner import JobExecutor
from flowdraft.operations import Workbench
from flowdraft.paths import atomic_write_bytes
from flowdraft.ports import ProviderError
from flowdraft.providers import ImageProviderFactory
from flowdraft.repository import SqliteWorkspaceRepository
from flowdraft.web import create_app


def _png_bytes(color: tuple[int, int, int] = (48, 120, 220)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), color).save(buf, format="PNG")
    return buf.getvalue()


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


def test_sqlite_pragmas_and_transaction_rollback(workspace: Workbench):
    repo = workspace.repo
    journal_mode = repo.conn.execute("PRAGMA journal_mode").fetchone()[0]
    busy_timeout = int(repo.conn.execute("PRAGMA busy_timeout").fetchone()[0])
    foreign_keys = int(repo.conn.execute("PRAGMA foreign_keys").fetchone()[0])
    assert str(journal_mode).lower() == "wal"
    assert busy_timeout >= 10000
    assert foreign_keys == 1

    with pytest.raises(RuntimeError, match="abort"):
        with repo.transaction():
            repo.create_project("会回滚的项目", "测试事务回滚", "mobile", [])
            raise RuntimeError("abort")
    assert repo.list_projects() == []


def test_sqlite_concurrent_multithreaded_writes_do_not_lock(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_path = tmp_path / "concurrent.sqlite3"
    monkeypatch.setenv("FLOWDRAFT_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("FLOWDRAFT_DB", str(db_path))
    monkeypatch.setenv("FLOWDRAFT_OUTPUT", str(tmp_path / "files"))

    seed = SqliteWorkspaceRepository(db_path)
    project = seed.create_project("并发压测", "验证 WAL + busy_timeout 多线程并发写入", "mobile", [])
    seed.close()

    def _writer(idx: int) -> str:
        r = SqliteWorkspaceRepository(db_path)
        try:
            job = r.create_job(project.id, "studio.explore", "mock", {"idx": idx}, [{"label": f"T{idx}"}])
            r.update_job_task(job.tasks[0].id, status=TaskStatus.COMPLETED)
            r.update_job_status(job.id, JobStatus.COMPLETED)
            return job.id
        finally:
            r.close()

    with ThreadPoolExecutor(max_workers=8) as pool:
        job_ids = list(pool.map(_writer, range(24)))

    assert len(set(job_ids)) == 24
    verify = SqliteWorkspaceRepository(db_path)
    try:
        listed = verify.list_jobs(project.id)
        assert len(listed) == 24
    finally:
        verify.close()


def test_atomic_write_bytes_replaces_cleanly_without_temp_residue(tmp_path: Path):
    target = tmp_path / "nested" / "sample.png"
    payload = _png_bytes((20, 180, 90))
    atomic_write_bytes(target, payload)
    assert target.read_bytes() == payload
    assert list(target.parent.glob(".*.tmp")) == []

    # Overwrite existing file atomically
    payload2 = _png_bytes((220, 40, 60))
    atomic_write_bytes(target, payload2)
    assert target.read_bytes() == payload2
    assert list(target.parent.glob(".*.tmp")) == []


def test_unknown_task_can_be_polled_to_completion_and_explicitly_retried(workspace: Workbench):
    project = workspace.invoke("project.create", {"name": "UNKNOWN 恢复", "brief": "测试 UNKNOWN 轮询与显式重试"})
    png = _png_bytes()

    # Case 1: UNKNOWN task WITH provider_task_id recovers via job.poll
    class PollRecoverProvider:
        name = "mock"

        def submit(self, task_payload, idempotency_key):
            return ProviderSubmission(status=TaskStatus.PENDING, provider_task_id="pt_recover_1")

        def poll(self, provider_task_id):
            assert provider_task_id == "pt_recover_1"
            return ProviderSubmission(
                status=TaskStatus.COMPLETED,
                provider_task_id=provider_task_id,
                artifacts=(ProviderArtifact(content=png),),
            )

    workspace.studio.providers = type("Factory", (), {"create": lambda self, name=None: PollRecoverProvider()})()
    job = workspace.repo.create_job(
        project.id,
        "studio.explore",
        "mock",
        {"project": project.id},
        [
            {
                "label": "探索 A",
                "kind": "exploration",
                "prompt": "test",
                "image_size": "1K",
                "aspect_ratio": "9:16",
            }
        ],
    )
    workspace.repo.update_job_task(
        job.tasks[0].id,
        status=TaskStatus.UNKNOWN,
        provider_task_id="pt_recover_1",
        error="poll timeout",
    )
    workspace.repo.update_job_status(job.id, JobStatus.UNKNOWN)

    polled = workspace.invoke("job.poll", {"job": job.id})
    assert polled["job"].status == JobStatus.COMPLETED
    assert len(polled["artboards"]) == 1

    # Case 2: UNKNOWN task WITHOUT provider_task_id can be retried when include_unknown=True
    class FlakyThenOkProvider:
        name = "mock"
        calls = 0

        def submit(self, task_payload, idempotency_key):
            FlakyThenOkProvider.calls += 1
            if FlakyThenOkProvider.calls == 1:
                raise ProviderError("网络抖动超时", outcome_unknown=True)
            return ProviderSubmission(status=TaskStatus.COMPLETED, artifacts=(ProviderArtifact(content=png),))

        def poll(self, provider_task_id):
            raise AssertionError("unexpected poll")

    workspace.studio.providers = type("Factory", (), {"create": lambda self, name=None: FlakyThenOkProvider()})()
    first = workspace.invoke("studio.explore", {"project": project.id, "count": 1, "mode": "individual"})
    assert first["job"].status == JobStatus.UNKNOWN

    with pytest.raises(ValueError, match="没有可重试的失败项"):
        workspace.invoke("job.retry", {"job": first["job"].id})

    retried = workspace.invoke("job.retry", {"job": first["job"].id, "include_unknown": True})
    assert retried["job"].status == JobStatus.COMPLETED
    assert len(retried["artboards"]) == 1


def test_job_cancel_aborts_async_job_and_marks_cancelled(workspace: Workbench):
    project = workspace.invoke("project.create", {"name": "异步取消", "brief": "测试运行中任务取消"})
    submitted_evt = threading.Event()

    class SlowPendingProvider:
        name = "mock"

        def submit(self, task_payload, idempotency_key):
            submitted_evt.set()
            return ProviderSubmission(status=TaskStatus.PENDING, provider_task_id="pt_slow_1")

        def poll(self, provider_task_id):
            return ProviderSubmission(status=TaskStatus.PENDING, provider_task_id=provider_task_id)

    workspace.studio.providers = type("Factory", (), {"create": lambda self, name=None: SlowPendingProvider()})()
    plan = CompiledPlan(
        operation="studio.explore",
        project_id=project.id,
        request={"project": project.id},
        tasks=(
            CompiledTask(
                index=0,
                label="慢任务",
                kind="exploration",
                prompt="slow",
                image_size="1K",
                aspect_ratio="9:16",
                canvas_bg=None,
            ),
        ),
    )
    started = workspace.studio._execute_plan(plan, wait=False, poll_interval=5.0)
    job_id = started["job"].id
    assert started["stream_url"] == f"/api/jobs/{job_id}/stream"
    assert submitted_evt.wait(timeout=3.0)

    cancelled = workspace.invoke("job.cancel", {"job": job_id})
    assert cancelled["cancelled"] is True
    assert cancelled["job"].status == JobStatus.CANCELLED

    # Worker should wake up immediately and finish with CANCELLED
    workspace.studio._job_executor().wait(job_id, timeout=3.0)
    final_job = workspace.invoke("job.get", {"job": job_id})
    assert final_job.status == JobStatus.CANCELLED
    assert final_job.tasks[0].status == TaskStatus.CANCELLED


def test_recover_stale_jobs_marks_leftover_submitting_and_pending_unknown(workspace: Workbench):
    project = workspace.invoke("project.create", {"name": "僵尸恢复", "brief": "启动恢复遗留任务"})
    job = workspace.repo.create_job(
        project.id,
        "studio.prototype",
        "mock",
        {},
        [{"label": "页1"}, {"label": "页2"}],
    )
    workspace.repo.update_job_task(job.tasks[0].id, status=TaskStatus.SUBMITTING)
    workspace.repo.update_job_task(job.tasks[1].id, status=TaskStatus.PENDING, provider_task_id="pt_zombie")
    workspace.repo.update_job_status(job.id, JobStatus.PENDING)

    executor = JobExecutor()
    try:
        recovered = executor.recover_stale_jobs(workspace.repo)
        assert len(recovered) == 1
        assert recovered[0].id == job.id
        assert recovered[0].status == JobStatus.UNKNOWN
        assert all(t.status == TaskStatus.UNKNOWN for t in recovered[0].tasks)
        assert recovered[0].tasks[1].provider_task_id == "pt_zombie"
    finally:
        executor.shutdown(wait=True)


def _parse_sse_events(body: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    for block in body.strip().split("\n\n"):
        if not block.strip():
            continue
        ev_type = "message"
        data_lines: list[str] = []
        for line in block.splitlines():
            if line.startswith("event:"):
                ev_type = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                data_lines.append(line.split(":", 1)[1].strip())
        if data_lines:
            events.append((ev_type, json.loads("\n".join(data_lines))))
    return events


def test_sse_job_stream_endpoint_handles_terminal_and_live_jobs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("FLOWDRAFT_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("FLOWDRAFT_DB", str(tmp_path / "studio.sqlite3"))
    monkeypatch.setenv("FLOWDRAFT_OUTPUT", str(tmp_path / "files"))
    monkeypatch.setenv("FLOWDRAFT_PROVIDER", "mock")
    monkeypatch.setenv("FLOWDRAFT_INTELLIGENCE", "mock")

    with TestClient(create_app()) as client:
        proj = client.post("/api/project.create", json={"name": "SSE 测试", "brief": "验证 SSE 端点"}).json()
        explored = client.post(
            "/api/studio.explore",
            json={"project": proj["id"], "count": 1, "mode": "individual"},
        ).json()
        done_job_id = explored["job"]["id"]

        # 1. Terminal job streams snapshot + terminal event and closes immediately
        resp = client.get(f"/api/jobs/{done_job_id}/stream")
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("text/event-stream")
        events = _parse_sse_events(resp.text)
        event_types = [t for t, _ in events]
        assert event_types[0] == "job.snapshot"
        assert event_types[-1] == "job.completed"

        # 2. Live in-progress job streams incremental events until completion
        repo = SqliteWorkspaceRepository()
        try:
            live_job = repo.create_job(proj["id"], "studio.explore", "mock", {}, [{"label": "实时页"}])
            repo.update_job_status(live_job.id, JobStatus.PENDING)
        finally:
            repo.close()

        executor: JobExecutor = client.app.state.job_executor

        def _publish_async() -> None:
            time.sleep(0.05)
            executor.bus.publish(live_job.id, "task.submitting", {"task_index": 0})
            executor.bus.publish(live_job.id, "task.completed", {"task_index": 0})
            executor.bus.publish(live_job.id, "job.completed", {"status": "completed"}, close=True)

        t = threading.Thread(target=_publish_async, daemon=True)
        t.start()
        live_resp = client.get(f"/api/jobs/{live_job.id}/stream")
        t.join(timeout=2.0)
        assert live_resp.status_code == 200
        live_types = [ev for ev, _ in _parse_sse_events(live_resp.text)]
        assert live_types == ["job.snapshot", "task.submitting", "task.completed", "job.completed"]

        # 3. Unknown job id returns 404 JSON
        missing = client.get("/api/jobs/job_does_not_exist/stream")
        assert missing.status_code == 404


def test_async_mode_explore_and_prototype_complete_slicing_and_page_binding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("FLOWDRAFT_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("FLOWDRAFT_DB", str(tmp_path / "studio.sqlite3"))
    monkeypatch.setenv("FLOWDRAFT_OUTPUT", str(tmp_path / "files"))
    monkeypatch.setenv("FLOWDRAFT_PROVIDER", "mock")
    monkeypatch.setenv("FLOWDRAFT_INTELLIGENCE", "mock")

    with TestClient(create_app()) as client:
        proj = client.post("/api/project.create", json={"name": "异步闭环", "brief": "测试 async_mode 全链路"}).json()
        pid = proj["id"]

        # 1. studio.explore(async_mode=True) returns immediately with stream_url & slices in background
        exp_resp = client.post(
            "/api/studio.explore",
            json={"project": pid, "count": 2, "mode": "sheet", "auto_extract": True, "async_mode": True},
        )
        assert exp_resp.status_code == 200
        exp_data = exp_resp.json()
        exp_job_id = exp_data["job"]["id"]
        assert exp_data["async"] is True
        assert exp_data["stream_url"] == f"/api/jobs/{exp_job_id}/stream"
        assert exp_data["artboards"] == []
        assert exp_data["extracted_artboards"] == []

        sse_exp = client.get(exp_data["stream_url"])
        assert sse_exp.status_code == 200
        exp_events = [ev for ev, _ in _parse_sse_events(sse_exp.text)]
        assert exp_events[-1] == "job.completed"

        snap_after_exp = client.post("/api/project.snapshot", json={"project": pid}).json()
        explorations = [b for b in snap_after_exp["artboards"] if b["kind"] == "exploration"]
        assert len(explorations) == 2

        # Pre-register logical Pages so background prototype post_process binds primary_artboard_id
        client.post("/api/page.upsert", json={"project": pid, "name": "首页", "brief": "核心首页"})
        client.post("/api/page.upsert", json={"project": pid, "name": "详情页", "brief": "详情内容"})

        # 2. studio.prototype(async_mode=True) returns immediately, slices screens and binds Pages
        proto_resp = client.post(
            "/api/studio.prototype",
            json={
                "project": pid,
                "screens": [
                    {"name": "首页", "brief": "核心首页"},
                    {"name": "详情页", "brief": "详情内容"},
                ],
                "mode": "sheet",
                "auto_extract": True,
                "async_mode": True,
            },
        )
        assert proto_resp.status_code == 200
        proto_data = proto_resp.json()
        proto_job_id = proto_data["job"]["id"]
        assert proto_data["async"] is True
        assert proto_data["stream_url"] == f"/api/jobs/{proto_job_id}/stream"
        assert proto_data["artboards"] == []
        assert proto_data["extracted_artboards"] == []

        sse_proto = client.get(proto_data["stream_url"])
        assert sse_proto.status_code == 200
        proto_events = [ev for ev, _ in _parse_sse_events(sse_proto.text)]
        assert proto_events[-1] == "job.completed"

        snap_after_proto = client.post("/api/project.snapshot", json={"project": pid}).json()
        screens = [b for b in snap_after_proto["artboards"] if b["kind"] == "screen"]
        assert len(screens) == 2
        pages = snap_after_proto["pages"]
        bound_pages = [p for p in pages if p.get("primary_artboard_id")]
        assert len(bound_pages) >= 2
        assert {p["name"] for p in bound_pages} >= {"首页", "详情页"}


def test_catalog_exposes_mcp_url_and_mounted_mcp_endpoint_responds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("FLOWDRAFT_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("FLOWDRAFT_DB", str(tmp_path / "studio.sqlite3"))
    monkeypatch.setenv("FLOWDRAFT_OUTPUT", str(tmp_path / "files"))
    monkeypatch.setenv("FLOWDRAFT_PROVIDER", "mock")
    monkeypatch.setenv("FLOWDRAFT_INTELLIGENCE", "mock")

    with TestClient(create_app()) as client:
        catalog = client.get("/api/catalog")
        assert catalog.status_code == 200
        assert catalog.json()["mcp_url"] == "/mcp"

        # Streamable HTTP MCP initialize handshake over /mcp on the same app/port
        init_resp = client.post(
            "/mcp",
            headers={
                "Accept": "application/json, text/event-stream",
                "Content-Type": "application/json",
            },
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {},
                    "clientInfo": {"name": "pytest-client", "version": "0.1.0"},
                },
            },
        )
        assert init_resp.status_code == 200
        assert "mcp-session-id" in {k.lower() for k in init_resp.headers}
        assert "flowdraft" in init_resp.text


def test_ai_plan_explore_and_plan_prototype_async_mode_complete_slicing_and_page_binding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("FLOWDRAFT_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("FLOWDRAFT_DB", str(tmp_path / "studio.sqlite3"))
    monkeypatch.setenv("FLOWDRAFT_OUTPUT", str(tmp_path / "files"))
    monkeypatch.setenv("FLOWDRAFT_PROVIDER", "mock")
    monkeypatch.setenv("FLOWDRAFT_INTELLIGENCE", "mock")

    with TestClient(create_app()) as client:
        proj = client.post("/api/project.create", json={"name": "AI 规划异步", "brief": "测试 ai.plan_* 透传 async_mode"}).json()
        pid = proj["id"]

        # 1. ai.plan_explore(execute_generation=True, async_mode=True) returns immediately & slices in background
        exp_resp = client.post(
            "/api/ai.plan_explore",
            json={"project": pid, "count": 2, "execute_generation": True, "async_mode": True},
        )
        assert exp_resp.status_code == 200
        exp_exec = exp_resp.json()["execution"]
        assert exp_exec is not None
        exp_job_id = exp_exec["job"]["id"]
        assert exp_exec["async"] is True
        assert exp_exec["stream_url"] == f"/api/jobs/{exp_job_id}/stream"
        assert exp_exec["artboards"] == []
        assert exp_exec["extracted_artboards"] == []

        sse_exp = client.get(exp_exec["stream_url"])
        assert sse_exp.status_code == 200
        exp_events = [ev for ev, _ in _parse_sse_events(sse_exp.text)]
        assert exp_events[-1] == "job.completed"

        snap_after_exp = client.post("/api/project.snapshot", json={"project": pid}).json()
        explorations = [b for b in snap_after_exp["artboards"] if b["kind"] == "exploration"]
        assert len(explorations) == 2

        # Register 2 logical Pages and verify sitemap-driven ai.plan_prototype(async_mode=True)
        p1 = client.post("/api/page.upsert", json={"project": pid, "name": "首页", "brief": "核心首页"}).json()
        p2 = client.post("/api/page.upsert", json={"project": pid, "name": "详情页", "brief": "详情内容"}).json()

        proto_resp = client.post(
            "/api/ai.plan_prototype",
            json={
                "project": pid,
                "pages": [p1["id"], p2["id"]],
                "execute_generation": True,
                "async_mode": True,
            },
        )
        assert proto_resp.status_code == 200
        proto_exec = proto_resp.json()["execution"]
        assert proto_exec is not None
        proto_job_id = proto_exec["job"]["id"]
        assert proto_exec["async"] is True
        assert proto_exec["stream_url"] == f"/api/jobs/{proto_job_id}/stream"
        assert proto_exec["artboards"] == []
        assert proto_exec["extracted_artboards"] == []

        sse_proto = client.get(proto_exec["stream_url"])
        assert sse_proto.status_code == 200
        proto_events = [ev for ev, _ in _parse_sse_events(sse_proto.text)]
        assert proto_events[-1] == "job.completed"

        snap_after_proto = client.post("/api/project.snapshot", json={"project": pid}).json()
        screens = [b for b in snap_after_proto["artboards"] if b["kind"] == "screen"]
        assert len(screens) == 2
        bound_pages = [p for p in snap_after_proto["pages"] if p.get("primary_artboard_id")]
        assert {p["name"] for p in bound_pages} >= {"首页", "详情页"}
