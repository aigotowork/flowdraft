"""Unit tests for unified tool naming, InspectService, and official MCP 2.x server."""

from __future__ import annotations

import asyncio
import base64
import json
import os
import re
import sys
from pathlib import Path

import pytest
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.types import ImageContent, TextContent
from typer.testing import CliRunner

from flowdraft.cli import app
from flowdraft.inspect_service import INSPECT_OPS, INSPECT_SPECS, InspectService
from flowdraft.mcp_server import create_mcp_server
from flowdraft.operations import Workbench
from flowdraft.providers import ImageProviderFactory
from flowdraft.registry import (
    CATALOG,
    MCP_EXPOSED_OPS,
    OPERATIONS,
    from_tool_name,
    to_tool_name,
)
from flowdraft.repository import SqliteWorkspaceRepository

TOOL_NAME_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")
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


def test_tool_name_mapping_is_lossless_and_llm_safe():
    all_ops = [op.name for op in OPERATIONS] + sorted(INSPECT_OPS)
    for op_name in all_ops:
        tname = to_tool_name(op_name)
        assert TOOL_NAME_RE.match(tname), f"invalid tool name {tname!r} for {op_name!r}"
        assert "." not in tname
        assert from_tool_name(tname) == op_name
    for op in OPERATIONS:
        assert op.tool_name == to_tool_name(op.name)


def test_mcp_server_curates_surface_and_annotations(workspace: Workbench):
    server = create_mcp_server(workspace)
    assert server.name == "flowdraft"

    tools = asyncio.run(server.list_tools())
    by_name = {t.name: t for t in tools}

    # Curated default MCP surface must stay compact (<= 36 tools total).
    assert len(tools) <= 36, f"expected <= 36 default MCP tools, got {len(tools)}"
    assert len(tools) == len(INSPECT_SPECS) + len(MCP_EXPOSED_OPS)

    # All 9 inspect.* tools must be present and marked read-only & non-destructive.
    assert "inspect__screen_context" in by_name
    assert "inspect__flow_context" in by_name
    for spec in INSPECT_SPECS:
        tname = to_tool_name(spec.op)
        assert tname in by_name, f"missing inspect tool {tname}"
        tool = by_name[tname]
        assert tool.description and tool.description.startswith(f"[{spec.op}]")
        assert tool.annotations is not None
        assert tool.annotations.read_only_hint is True
        assert tool.annotations.destructive_hint is False
        assert tool.input_schema.get("type") == "object"

    # Playbook-forbidden snapshot, UI-only agent.*, and redundant/parallel entries must be excluded by default.
    excluded_by_default = {
        "project.snapshot",
        "project.list",
        "page.list",
        "prototype.flow",
        "studio.playbook",
        "studio.detect",
        "studio.explore",
        "studio.prototype",
        "studio.iterate",
        "studio.assets",
        *(op.name for op in OPERATIONS if op.name.startswith("agent.")),
    }
    for op_name in excluded_by_default:
        assert to_tool_name(op_name) not in by_name, f"{op_name} should not be exposed in default MCP surface"

    # Every exposed operation must accurately reflect read_only & destructive ToolAnnotations.
    for op_name in MCP_EXPOSED_OPS:
        op = CATALOG[op_name]
        tool = by_name[op.tool_name]
        assert tool.description and tool.description.startswith(f"[{op.name}]")
        assert "payload" not in (tool.input_schema.get("properties") or {})
        assert tool.annotations is not None
        assert tool.annotations.read_only_hint is op.read_only, op.name
        assert tool.annotations.destructive_hint is op.destructive, op.name

    # Spot-check key read-only and destructive annotations in the default surface.
    for ro_op in ("project__summary", "job__get"):
        assert by_name[ro_op].annotations.read_only_hint is True
        assert by_name[ro_op].annotations.destructive_hint is False
    for dest_op in ("page__adopt", "prototype__link_delete", "job__cancel"):
        assert by_name[dest_op].annotations.read_only_hint is False
        assert by_name[dest_op].annotations.destructive_hint is True

    # expose_all=True exposes all non-agent operations with accurate annotations.
    full_server = create_mcp_server(workspace, expose_all=True)
    full_by_name = {t.name: t for t in asyncio.run(full_server.list_tools())}
    assert "project__snapshot" in full_by_name
    assert full_by_name["project__snapshot"].annotations.read_only_hint is True
    assert full_by_name["project__list"].annotations.read_only_hint is True
    assert full_by_name["page__list"].annotations.read_only_hint is True
    assert full_by_name["prototype__flow"].annotations.read_only_hint is True
    assert full_by_name["studio__detect"].annotations.read_only_hint is True
    assert full_by_name["studio__playbook"].annotations.read_only_hint is True
    assert full_by_name["studio__accept_style"].annotations.destructive_hint is True
    assert full_by_name["artboard__batch"].annotations.destructive_hint is True
    assert "agent__chat" not in full_by_name


def test_mcp_calls_workspace_plan_product_and_multimodal_artboard(workspace: Workbench):
    server = create_mcp_server(workspace)

    # 1. Empty workspace listing
    ws_empty = asyncio.run(server.call_tool("inspect__workspace", {}))
    assert not ws_empty.is_error
    assert len(ws_empty.content) == 1 and isinstance(ws_empty.content[0], TextContent)
    empty_data = json.loads(ws_empty.content[0].text)
    assert empty_data["projects"] == []

    # 2. Plan & create a project via ai__plan_product
    plan_res = asyncio.run(
        server.call_tool(
            "ai__plan_product",
            {"idea": "面向城市跑步者的极简 AI 体能训练 APP", "create_project": True},
        )
    )
    assert not plan_res.is_error
    plan_data = json.loads(plan_res.content[0].text)
    project_id = plan_data["project"]["id"]
    assert project_id.startswith("proj_")

    # 3. Inspect workspace with project_id returns summary
    ws_proj = asyncio.run(server.call_tool("inspect__workspace", {"project": project_id}))
    assert not ws_proj.is_error
    ws_data = json.loads(ws_proj.content[0].text)
    assert ws_data["project"]["id"] == project_id
    assert "readiness" in ws_data

    # 4. Generate 2 mock artboards on disk, delete the 1st image file to verify label-to-image pairing prevents index drift
    exp = workspace.invoke("studio.explore", {"project": project_id, "count": 2, "mode": "individual"})
    board_missing = exp["artboards"][0]
    board_ok = exp["artboards"][1]
    Path(board_missing.image_path).unlink()

    ab_res = asyncio.run(
        server.call_tool(
            "inspect__artboard",
            {"artboards": [board_missing.id, board_ok.id], "include_image": True, "with_grid": True},
        )
    )
    assert not ab_res.is_error
    # Content order must be: [JSON payload, TextContent(label for board_ok), ImageContent(board_ok)]
    assert len(ab_res.content) == 3
    assert isinstance(ab_res.content[0], TextContent)
    assert isinstance(ab_res.content[1], TextContent)
    assert isinstance(ab_res.content[2], ImageContent)

    ab_payload = json.loads(ab_res.content[0].text)
    assert ab_payload["images_attached"] == 1
    assert ab_payload["artboards"][0]["id"] == board_missing.id
    assert ab_payload["artboards"][0]["image_attached"] is False
    assert ab_payload["artboards"][1]["id"] == board_ok.id
    assert ab_payload["artboards"][1]["image_attached"] is True

    # The label TextContent immediately before the ImageContent explicitly binds board_ok.id.
    assert board_ok.id in ab_res.content[1].text
    assert board_missing.id not in ab_res.content[1].text

    img_content = ab_res.content[2]
    assert img_content.mime_type == "image/jpeg"
    raw_bytes = base64.b64decode(img_content.data)
    assert raw_bytes.startswith(b"\xff\xd8\xff")  # valid JPEG header

    # Domain-neutral InspectService produces the same payload & data_url directly
    direct = InspectService(workspace).run("inspect.artboard", {"artboards": [board_ok.id], "include_image": True})
    assert len(direct.images) == 1
    assert direct.images[0].data_url.startswith("data:image/jpeg;base64,")


def test_mcp_error_payload_includes_actionable_hint(workspace: Workbench):
    server = create_mcp_server(workspace)

    # Missing project ID triggers structured not_found error with MCP-aligned hint (no CLI commands, no project.snapshot)
    res = asyncio.run(server.call_tool("project__summary", {"project": "proj_does_not_exist"}))
    assert res.is_error is True
    assert len(res.content) == 1 and isinstance(res.content[0], TextContent)
    err = json.loads(res.content[0].text)
    assert err["ok"] is False
    assert err["error"] == "not_found"
    assert "inspect__workspace" in err["hint"] and "project__summary" in err["hint"]
    assert "project.snapshot" not in err["hint"] and "flowdraft " not in err["hint"]

    # Inspect error also returns structured MCP-aligned hint
    bad_inspect = asyncio.run(server.call_tool("inspect__artboard", {"artboards": ["ab_missing"]}))
    assert bad_inspect.is_error is True
    err2 = json.loads(bad_inspect.content[0].text)
    assert err2["ok"] is False
    assert "inspect__workspace" in err2["hint"]
    assert "flowdraft " not in err2["hint"]


def test_cli_mcp_help_and_invalid_transport():
    help_res = runner.invoke(app, ["mcp", "--help"])
    assert help_res.exit_code == 0
    # Rich styles the two hyphens separately on GitHub Actions.
    help_text = re.sub(r"\x1b\[[0-9;]*m", "", help_res.output)
    assert "--transport" in help_text
    assert "--host" in help_text
    assert "--port" in help_text

    bad = runner.invoke(app, ["mcp", "--transport", "bogus"])
    assert bad.exit_code == 2


def test_mcp_stdio_end_to_end_convergence_and_multimodal_inspect(tmp_path: Path):
    flowdraft_bin = Path(sys.executable).with_name("flowdraft")
    assert flowdraft_bin.is_file(), f"expected flowdraft CLI at {flowdraft_bin}"

    env = {
        **os.environ,
        "FLOWDRAFT_HOME": str(tmp_path / "home"),
        "FLOWDRAFT_DB": str(tmp_path / "studio.sqlite3"),
        "FLOWDRAFT_OUTPUT": str(tmp_path / "files"),
        "FLOWDRAFT_PROVIDER": "mock",
        "FLOWDRAFT_INTELLIGENCE": "mock",
    }
    server_params = StdioServerParameters(
        command=str(flowdraft_bin),
        args=["mcp", "--transport", "stdio"],
        env=env,
    )

    async def _run() -> None:
        async with stdio_client(server_params) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()

                listed = await session.list_tools()
                tool_names = {t.name for t in listed.tools}
                assert "ai__analyze_style" in tool_names

                plan_res = await session.call_tool(
                    "ai__plan_product",
                    {"idea": "面向城市跑步者的极简 AI 体能训练 APP", "create_project": True},
                )
                assert plan_res.is_error is False
                plan_data = json.loads(plan_res.content[0].text)
                project_id = plan_data["project"]["id"]
                assert project_id.startswith("proj_")

                max_index_bytes = 0
                completion = 0
                last_index: dict = {}
                for _ in range(30):
                    summary_res = await session.call_tool(
                        "project__summary",
                        {"project": project_id, "detail": "index"},
                    )
                    assert summary_res.is_error is False
                    raw_text = summary_res.content[0].text
                    max_index_bytes = max(max_index_bytes, len(raw_text.encode("utf-8")))
                    last_index = json.loads(raw_text)
                    completion = last_index["readiness"]["completion"]
                    if completion == 100:
                        break
                    steps = last_index.get("next_recommended_steps") or []
                    assert steps, f"stuck before completion=100: {last_index['readiness']}"
                    step = steps[0]
                    step_res = await session.call_tool(
                        to_tool_name(step["operation"]),
                        step.get("payload") or {},
                    )
                    assert step_res.is_error is False, (
                        f"{step['operation']} failed: {step_res.content[0].text if step_res.content else step_res}"
                    )

                assert completion == 100, f"did not converge to 100%, stopped at {completion}%"
                assert max_index_bytes < 4096, f"project.summary(index) exceeded 4096 bytes: {max_index_bytes}"

                # Fetch primary artboard IDs from sitemap.nodes and verify paired multimodal inspect__artboard output.
                artboard_ids = [
                    node["primary_artboard_id"]
                    for node in (last_index.get("sitemap", {}).get("nodes") or [])
                    if node.get("primary_artboard_id")
                ]
                assert artboard_ids, "expected at least one primary artboard after convergence"

                target_ids = artboard_ids[:2]
                inspect_res = await session.call_tool(
                    "inspect__artboard",
                    {"artboards": target_ids, "include_image": True, "with_grid": True},
                )
                assert inspect_res.is_error is False
                content_types = [c.type for c in inspect_res.content]
                expected_types = ["text"] + ["text", "image"] * len(target_ids)
                assert content_types == expected_types, f"unexpected content types: {content_types}"
                assert target_ids[0] in inspect_res.content[1].text
                raw_img = base64.b64decode(inspect_res.content[2].data)
                assert raw_img.startswith(b"\xff\xd8\xff")

    asyncio.run(_run())


def test_mcp_long_running_tool_emits_progress_heartbeats_without_task_leak(
    workspace: Workbench, monkeypatch: pytest.MonkeyPatch
):
    import time

    from flowdraft import mcp_server

    monkeypatch.setattr(mcp_server, "_PROGRESS_INTERVAL_S", 0.02)

    orig_invoke = workspace.invoke

    def _slow_invoke(op_name: str, payload: dict):
        if op_name == "ai.plan_product":
            time.sleep(0.09)
        return orig_invoke(op_name, payload)

    monkeypatch.setattr(workspace, "invoke", _slow_invoke)
    server = create_mcp_server(workspace)

    # Ensure `ctx` is injected internally and never leaked into public inputSchema.
    tools = {t.name: t for t in asyncio.run(server.list_tools())}
    assert "ctx" not in (tools["ai__plan_product"].input_schema.get("properties") or {})

    progress_events: list[tuple[float, float | None, str | None]] = []

    class _SpyContext:
        async def report_progress(
            self,
            progress: float,
            total: float | None = None,
            message: str | None = None,
        ) -> None:
            progress_events.append((progress, total, message))

    async def _run() -> None:
        before_tasks = {t for t in asyncio.all_tasks() if not t.done()}
        tool_result = await server._tool_manager.call_tool(
            "ai__plan_product",
            {"idea": "测试心跳进度", "create_project": True},
            context=_SpyContext(),  # type: ignore[arg-type]
            convert_result=True,
        )
        await asyncio.sleep(0.05)
        after_tasks = {t for t in asyncio.all_tasks() if not t.done()}
        assert after_tasks <= before_tasks, f"leaked background tasks: {after_tasks - before_tasks}"
        assert tool_result is not None

    asyncio.run(_run())

    # Expect >=2 running heartbeats plus final completion progress event.
    running_events = [e for e in progress_events if e[1] is None and e[2] and "running" in e[2]]
    completed_events = [e for e in progress_events if e[1] is not None and e[2] and "completed" in e[2]]
    assert len(running_events) >= 2, f"expected >=2 heartbeat events, got {progress_events}"
    assert len(completed_events) == 1, f"expected 1 completion event, got {progress_events}"
    assert completed_events[0][0] == completed_events[0][1]

    # Wait briefly after completion to confirm no further heartbeat ticks fire.
    count_after = len(progress_events)
    time.sleep(0.05)
    assert len(progress_events) == count_after


def test_mcp_error_payload_exposes_job_id_from_exception_or_context(
    workspace: Workbench, monkeypatch: pytest.MonkeyPatch
):
    server = create_mcp_server(workspace)

    # 1. Context carries `job` -> error payload includes `job_id`.
    missing_job = asyncio.run(server.call_tool("job__get", {"job": "job_missing_456"}))
    assert missing_job.is_error is True
    err_ctx = json.loads(missing_job.content[0].text)
    assert err_ctx["ok"] is False
    assert err_ctx["error"] == "not_found"
    assert err_ctx["job_id"] == "job_missing_456"

    # 2. Exception carries `job_id` attribute -> error payload includes `job_id`.
    from flowdraft.ports import ProviderError

    def _failing_invoke(op_name: str, payload: dict):
        exc = ProviderError("upstream timeout", outcome_unknown=True)
        setattr(exc, "job_id", "job_fail_789")
        raise exc

    monkeypatch.setattr(workspace, "invoke", _failing_invoke)
    failed_res = asyncio.run(
        server.call_tool("ai__plan_product", {"idea": "触发失败并暴露 job_id"})
    )
    assert failed_res.is_error is True
    err_exc = json.loads(failed_res.content[0].text)
    assert err_exc["ok"] is False
    assert err_exc["error"] == "provider_error"
    assert err_exc["job_id"] == "job_fail_789"


def test_mcp_write_operations_return_compact_receipts(workspace: Workbench):
    from flowdraft.serialization import compact_tool_result

    full_server = create_mcp_server(workspace, expose_all=True)

    # Setup project + anchored style
    plan_res = workspace.invoke(
        "ai.plan_product",
        {"idea": "城市骑行路线规划与社交互动 APP", "create_project": True},
    )
    project_id = plan_res["project"].id
    pages = workspace.repo.list_pages(project_id)
    assert len(pages) >= 2
    exp = workspace.invoke("studio.explore", {"project": project_id, "count": 1, "mode": "individual"})
    anchor = exp["artboards"][0]
    workspace.invoke("ai.analyze_style", {"project": project_id, "artboard": anchor.id, "name": "Urban Neon"})

    # 1. studio__prototype returns compact receipt (no verbose prompt/metadata/image_path)
    proto_res = asyncio.run(
        full_server.call_tool(
            "studio__prototype",
            {
                "project": project_id,
                "screens": [
                    {"name": pages[0].name, "brief": pages[0].brief or "首页"},
                    {"name": pages[1].name, "brief": pages[1].brief or "详情"},
                ],
                "mode": "sheet",
                "auto_extract": True,
            },
        )
    )
    assert not proto_res.is_error
    proto_data = json.loads(proto_res.content[0].text)
    assert proto_data["ok"] is True
    assert proto_data["operation"] == "studio.prototype"
    assert proto_data["job_id"].startswith("job_")
    assert proto_data["status"] == "completed"
    assert proto_data["artboards"]
    assert proto_data["extracted_artboards"]
    for b in proto_data["artboards"] + proto_data["extracted_artboards"]:
        assert set(b.keys()) == {"id", "name", "kind", "page_id"}
        assert "prompt" not in b and "metadata" not in b and "image_path" not in b

    # 2. Async studio__prototype preserves async_mode / job_id / status / stream_url
    async_res = asyncio.run(
        full_server.call_tool(
            "studio__prototype",
            {
                "project": project_id,
                "screens": [{"name": pages[0].name, "brief": "异步测试"}],
                "mode": "single",
                "async_mode": True,
            },
        )
    )
    assert not async_res.is_error
    async_data = json.loads(async_res.content[0].text)
    assert async_data["ok"] is True
    assert async_data["async_mode"] is True
    assert async_data["job_id"].startswith("job_")
    assert async_data["status"]
    assert async_data["stream_url"]

    # 3. ai__analyze_artboard returns compact semantic summary without raw artboard dump
    screen_id = proto_data["extracted_artboards"][0]["id"]
    analyze_res = asyncio.run(
        full_server.call_tool("ai__analyze_artboard", {"artboard": screen_id})
    )
    assert not analyze_res.is_error
    analyze_data = json.loads(analyze_res.content[0].text)
    assert analyze_data["ok"] is True
    assert analyze_data["operation"] == "ai.analyze_artboard"
    sem = analyze_data["semantic"]
    assert sem["screen_role"]
    assert sem["summary"]
    assert isinstance(sem["hotspots"], int)
    assert "critique" in sem
    if "artboard" in analyze_data:
        assert "prompt" not in analyze_data["artboard"]
        assert "image_path" not in analyze_data["artboard"]

    # 4. Read-only job__get is NOT compacted (returns full Job payload directly)
    job_res = asyncio.run(full_server.call_tool("job__get", {"job": proto_data["job_id"]}))
    assert not job_res.is_error
    job_data = json.loads(job_res.content[0].text)
    assert "ok" not in job_data
    assert job_data["id"] == proto_data["job_id"]
    assert isinstance(job_data.get("tasks"), list)

    # 5. design_system_url is preserved by compact_tool_result
    export_compact = compact_tool_result(
        "studio.export",
        {
            "export_id": "exp_1",
            "prototype_url": "/files/export/exp_1/prototype.html",
            "design_system_url": "/files/export/exp_1/design-system.html",
            "tokens_css_url": "/files/export/exp_1/design-tokens.css",
            "handoff_url": "/files/export/exp_1/handoff.json",
        },
    )
    assert export_compact["design_system_url"] == "/files/export/exp_1/design-system.html"


def test_inspect_artboard_includes_incoming_links_page_contract_and_style_drift(
    workspace: Workbench,
):
    server = create_mcp_server(workspace)

    plan_res = workspace.invoke(
        "ai.plan_product",
        {"idea": "播客笔记与片段剪藏工具", "create_project": True},
    )
    project_id = plan_res["project"].id
    pages = workspace.repo.list_pages(project_id)
    assert len(pages) >= 2
    page_a, page_b = pages[0], pages[1]

    # Anchor initial style1 on exploration board 1
    exp = workspace.invoke("studio.explore", {"project": project_id, "count": 2, "mode": "individual"})
    explore_1, explore_2 = exp["artboards"][0], exp["artboards"][1]
    workspace.invoke(
        "ai.analyze_style",
        {"project": project_id, "artboard": explore_1.id, "name": "Paper Warm"},
    )

    # Generate two screens bound to page_a and page_b under style1
    proto = workspace.invoke(
        "studio.prototype",
        {
            "project": project_id,
            "screens": [
                {"name": page_a.name, "brief": page_a.brief or "页面 A"},
                {"name": page_b.name, "brief": page_b.brief or "页面 B"},
            ],
            "mode": "sheet",
            "auto_extract": True,
        },
    )
    extracted = proto["extracted_artboards"]
    assert len(extracted) >= 2
    screen_a = next(b for b in extracted if b.page_id == page_a.id)
    screen_b = next(b for b in extracted if b.page_id == page_b.id)

    # Create incoming links to screen_b: one by target_artboard_id, one by target_page_id (target_artboard=None)
    link_by_board = workspace.invoke(
        "prototype.link_upsert",
        {
            "project": project_id,
            "source_artboard": screen_a.id,
            "target_artboard": screen_b.id,
            "label": "进入详情",
            "trigger": "tap",
            "x_pct": 10.0,
            "y_pct": 20.0,
            "w_pct": 30.0,
            "h_pct": 10.0,
        },
    )
    link_by_page = workspace.repo.upsert_prototype_link(
        project_id=project_id,
        source_artboard_id=screen_a.id,
        target_artboard_id=None,
        target_page_id=page_b.id,
        hotspot_id="hs_page_ref",
        label="按页跳转",
        trigger="tap",
        transition="push",
        x_pct=50.0,
        y_pct=20.0,
        w_pct=30.0,
        h_pct=10.0,
        target_screen_name=page_b.name,
    )

    # Inspect screen_b before style change: style_drift must be False
    res_before = asyncio.run(
        server.call_tool(
            "inspect__artboard",
            {"artboards": [screen_b.id], "include_image": False},
        )
    )
    assert not res_before.is_error
    ab_before = json.loads(res_before.content[0].text)["artboards"][0]
    assert ab_before["style_drift"] is False
    assert ab_before["incoming_links"] == [
        {
            "id": link_by_board.id,
            "source_artboard_id": screen_a.id,
            "label": "进入详情",
            "trigger": "tap",
        },
        {
            "id": link_by_page.id,
            "source_artboard_id": screen_a.id,
            "label": "按页跳转",
            "trigger": "tap",
        },
    ]
    contract = ab_before["page_contract"]
    assert contract is not None
    assert contract["id"] == page_b.id
    assert contract["name"] == page_b.name
    assert contract["module"] == page_b.module
    assert contract["role"] == page_b.role
    assert contract["extent"] == page_b.extent
    assert contract["brief"] == page_b.brief
    assert contract["key_actions"] == list(page_b.key_actions)
    assert contract["navigates_to"] == list(page_b.navigates_to)
    assert contract["required_states"] == list(page_b.required_states)
    assert contract["status"] == workspace.repo.get_page(page_b.id).status

    # Switch active style to style2 anchored on explore_2 -> screen_b drifts, explore_1 (non-page-level) does not
    style2 = workspace.repo.create_style(
        project_id,
        "Midnight Slate",
        explore_2.id,
        "Dark slate UI",
        ["#0F172A", "#38BDF8"],
    )
    workspace.repo.set_active_style(project_id, style2.id)
    res_after = asyncio.run(
        server.call_tool(
            "inspect__artboard",
            {"artboards": [screen_b.id, explore_1.id], "include_image": False},
        )
    )
    assert not res_after.is_error
    boards_after = json.loads(res_after.content[0].text)["artboards"]
    assert boards_after[0]["id"] == screen_b.id
    assert boards_after[0]["style_drift"] is True
    assert boards_after[1]["id"] == explore_1.id
    assert boards_after[1]["style_drift"] is False
    assert boards_after[1]["page_contract"] is None


def test_mcp_inspect_screen_context_and_flow_context_end_to_end(workspace: Workbench):
    server = create_mcp_server(workspace)

    # 1. Plan project (creates pages + auto-bootstrapped UserFlows + navigation_shells/domain_entities)
    plan_res = workspace.invoke(
        "ai.plan_product",
        {"idea": "极简手冲咖啡计时与豆单记录 APP", "create_project": True},
    )
    project_id = plan_res["project"].id
    pages = workspace.repo.list_pages(project_id)
    assert len(pages) >= 3
    p0, p1, p2 = pages[0], pages[1], pages[2]

    # 2. Anchor active style on exploration board
    exp = workspace.invoke("studio.explore", {"project": project_id, "count": 1, "mode": "individual"})
    anchor = exp["artboards"][0]
    workspace.invoke(
        "ai.analyze_style",
        {"project": project_id, "artboard": anchor.id, "name": "Warm Pour-Over"},
    )

    # 3. Generate primary screens for p0 and p1
    proto = workspace.invoke(
        "studio.prototype",
        {
            "project": project_id,
            "screens": [
                {"name": p0.name, "brief": p0.brief or "首页"},
                {"name": p1.name, "brief": p1.brief or "列表页"},
            ],
            "mode": "sheet",
            "auto_extract": True,
        },
    )
    extracted = proto["extracted_artboards"]
    screen_0 = next(b for b in extracted if b.page_id == p0.id)
    screen_1 = next(b for b in extracted if b.page_id == p1.id)

    # 4. Upsert a branching flow with 2 transitions:
    #    - p0 -> p1 (will be grounded by PrototypeLink)
    #    - p0 -> p2 (left ungrounded -> missing_transitions, and missing guard -> DesignLinter issue)
    flw = workspace.invoke(
        "flow.upsert",
        {
            "project": project_id,
            "name": "冲煮分享闭环",
            "goal": "从首页触发分享，按登录状态分流",
            "priority": "P0",
            "entry_page": p0.id,
            "transitions": [
                {"source_page": p0.id, "target_page": p1.id, "action_label": "分享到社区", "condition": ""},
                {"source_page": p0.id, "target_page": p2.id, "action_label": "分享到社区", "condition": "logged_in"},
            ],
        },
    )
    workspace.invoke(
        "prototype.link_upsert",
        {
            "project": project_id,
            "source_artboard": screen_0.id,
            "target_artboard": screen_1.id,
            "label": "分享到社区",
            "trigger": "tap",
            "x_pct": 10.0,
            "y_pct": 80.0,
            "w_pct": 35.0,
            "h_pct": 8.0,
        },
    )

    # 5. Call inspect__screen_context on p1 via artboard ID with include_image=True & with_grid=True
    screen_res = asyncio.run(
        server.call_tool(
            "inspect__screen_context",
            {
                "project": project_id,
                "page_or_artboard": screen_1.id,
                "include_image": True,
                "with_grid": True,
            },
        )
    )
    assert not screen_res.is_error
    assert len(screen_res.content) == 3
    assert isinstance(screen_res.content[0], TextContent)
    assert isinstance(screen_res.content[1], TextContent)
    assert isinstance(screen_res.content[2], ImageContent)
    assert screen_1.id in screen_res.content[1].text
    raw_img = base64.b64decode(screen_res.content[2].data)
    assert raw_img.startswith(b"\xff\xd8\xff")

    screen_data = json.loads(screen_res.content[0].text)
    assert screen_data["page"]["id"] == p1.id
    assert screen_data["primary_artboard_id"] == screen_1.id
    assert screen_data["image_attached"] is True
    assert screen_data["images_attached"] == 1
    assert any(
        tr["source_page_id"] == p0.id and tr["target_page_id"] == p1.id
        for tr in screen_data["incoming_transitions"]
    )
    roles = [r["role"] for r in screen_data["recommended_refs"]]
    assert roles[0] == "STYLE_ANCHOR"
    assert any(r in roles for r in ("NAV_SHELL", "FLOW_PREDECESSOR"))

    # Also verify inspect__screen_context on p0 returns bound_links & outgoing_transitions without image
    p0_res = asyncio.run(
        server.call_tool(
            "inspect__screen_context",
            {"project": project_id, "page_or_artboard": p0.id, "include_image": False},
        )
    )
    assert not p0_res.is_error
    assert len(p0_res.content) == 1
    p0_data = json.loads(p0_res.content[0].text)
    assert p0_data["page"]["id"] == p0.id
    assert p0_data["image_attached"] is False
    assert len(p0_data["bound_links"]) == 1
    assert p0_data["bound_links"][0]["target_artboard_id"] == screen_1.id
    assert len(p0_data["outgoing_transitions"]) >= 2

    # 6. Call inspect__flow_context for the specific flow -> verifies grounded vs missing transitions + lint_issues
    flow_res = asyncio.run(
        server.call_tool(
            "inspect__flow_context",
            {"project": project_id, "flow": flw.id},
        )
    )
    assert not flow_res.is_error
    assert len(flow_res.content) == 1 and isinstance(flow_res.content[0], TextContent)
    flow_data = json.loads(flow_res.content[0].text)
    f_slice = flow_data["flow"]
    assert f_slice["flow_id"] == flw.id
    assert f_slice["transitions_total"] == 2
    assert f_slice["grounded_transitions"] == 1
    assert len(f_slice["missing_transitions"]) == 1
    assert f_slice["missing_transitions"][0]["target_page_id"] == p2.id
    lint_codes = {i["code"] for i in f_slice["lint_issues"]}
    assert "DECISION_BRANCH_MISSING_GUARD" in lint_codes
    assert flow_data["lint_summary"]["passed"] is False
    assert "flows" not in flow_data

    # 6.5. Verify flow__upsert returns compact receipt with id & transitions_count
    upsert_res = asyncio.run(
        server.call_tool(
            "flow__upsert",
            {
                "project": project_id,
                "name": "紧凑回执验证流",
                "goal": "验证新建流程返回 id",
                "priority": "P1",
                "entry_page": p0.id,
                "transitions": [{"source_page": p0.id, "target_page": p1.id, "action_label": "查看"}],
            },
        )
    )
    assert not upsert_res.is_error
    upsert_data = json.loads(upsert_res.content[0].text)
    assert upsert_data["ok"] is True
    assert upsert_data["id"].startswith("flw_")
    assert upsert_data["transitions_count"] == 1

    # 7. Call inspect__flow_context without flow -> returns all project flows + project lint_issues
    all_flows_res = asyncio.run(
        server.call_tool(
            "inspect__flow_context",
            {"project": project_id},
        )
    )
    assert not all_flows_res.is_error
    all_flows_data = json.loads(all_flows_res.content[0].text)
    assert all_flows_data["flow_count"] >= 2
    assert any(f["flow_id"] == flw.id for f in all_flows_data["flows"])
    assert any(i["code"] == "DECISION_BRANCH_MISSING_GUARD" for i in all_flows_data["lint_issues"])
