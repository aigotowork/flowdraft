"""Unit tests for core domain entity behaviors, typed views, and invariants."""

from __future__ import annotations

from flowdraft.serialization import compact_tool_result
from flowdraft.contracts import ArtboardSemantic, DesignTokens, ProductSpec
from flowdraft.domain import (
    Artboard,
    Job,
    JobStatus,
    JobTask,
    Page,
    PageStatus,
    Project,
    StyleDNA,
    TaskStatus,
)


def _make_project(**overrides) -> Project:
    base = dict(
        id="prj_1",
        name="Stride",
        brief="Urban running app",
        platform="mobile",
        constraints=("high contrast",),
        active_style_id="sty_1",
        created_at="2026-12-17T00:00:00Z",
        product_spec=None,
    )
    base.update(overrides)
    return Project(**base)


def _make_page(**overrides) -> Page:
    base = dict(
        id="pg_1",
        project_id="prj_1",
        name="首页",
        module="核心模块",
        role="home",
        extent="viewport",
        brief="主界面",
        key_actions=("开始跑步",),
        navigates_to=("记录页",),
        required_states=("empty", "loading", "error"),
        primary_artboard_id=None,
        status=PageStatus.PLANNED.value,
        created_at="2026-12-17T00:00:00Z",
    )
    base.update(overrides)
    return Page(**base)


def _make_style(**overrides) -> StyleDNA:
    base = dict(
        id="sty_1",
        project_id="prj_1",
        name="Swiss Editorial",
        anchor_artboard_id="ab_anchor",
        rules="Clean editorial grid",
        palette=("#FFFFFF", "#111111"),
        created_at="2026-12-17T00:00:00Z",
        tokens=None,
    )
    base.update(overrides)
    return StyleDNA(**base)


def _make_artboard(**overrides) -> Artboard:
    base = dict(
        id="ab_1",
        project_id="prj_1",
        parent_id=None,
        job_id=None,
        kind="screen",
        name="首页",
        status="pinned",
        image_path=None,
        source_url=None,
        width=390,
        height=844,
        aspect_ratio="9:16",
        canvas_bg=None,
        prompt="home screen",
        x=0.0,
        y=0.0,
        metadata={},
        created_at="2026-12-17T00:00:00Z",
        semantic=None,
        page_id="pg_1",
        style_id="sty_1",
    )
    base.update(overrides)
    return Artboard(**base)


def _make_task(status: TaskStatus, index: int = 0) -> JobTask:
    return JobTask(
        id=f"jt_{index}",
        job_id="job_1",
        task_index=index,
        label=f"task-{index}",
        payload={},
        status=status,
        idempotency_key=f"idem_{index}",
        provider_task_id=None,
        artboard_id=None,
        error=None,
    )


def _make_job(status: JobStatus, task_statuses: tuple[TaskStatus, ...] = ()) -> Job:
    return Job(
        id="job_1",
        project_id="prj_1",
        operation="studio.prototype",
        provider="mock",
        status=status,
        request={},
        tasks=tuple(_make_task(st, idx) for idx, st in enumerate(task_statuses)),
        created_at="2026-12-17T00:00:00Z",
    )


def test_project_domain_methods():
    p_none = _make_project(product_spec=None, active_style_id=None)
    assert not p_none.has_product_spec
    assert p_none.spec_model() is None
    assert not p_none.is_active_style("sty_1")
    assert not p_none.is_active_style(None)

    p_empty = _make_project(product_spec={})
    assert not p_empty.has_product_spec
    assert p_empty.spec_model() is None

    p_invalid = _make_project(product_spec={"unexpected": 123})
    assert p_invalid.has_product_spec
    assert p_invalid.spec_model() is None

    valid_spec = {
        "name": "Stride",
        "tagline": "Run smarter",
        "brief": "Urban running coach",
        "platform": "mobile",
        "modules": [{"name": "Run", "purpose": "Track runs", "key_screens": ["首页"]}],
    }
    p_valid = _make_project(product_spec=valid_spec, active_style_id="sty_1")
    assert p_valid.has_product_spec
    spec = p_valid.spec_model()
    assert isinstance(spec, ProductSpec)
    assert spec.name == "Stride"
    assert len(spec.modules) == 1
    assert p_valid.is_active_style("sty_1")
    assert not p_valid.is_active_style("sty_2")
    assert not p_valid.is_active_style(None)


def test_page_domain_methods():
    planned = _make_page(primary_artboard_id=None, status=PageStatus.PLANNED.value)
    assert not planned.is_designed
    assert not planned.is_approved

    approved = _make_page(
        primary_artboard_id="ab_1",
        status=PageStatus.APPROVED.value,
        required_states=(
            "  ",
            "初始：圆环为零，无计划",
            "初始: 重复描述应去重",
            "Empty：暂无记录",
            "empty",
            "loading",
        ),
    )
    assert approved.is_designed
    assert approved.is_approved
    assert approved.normalized_required_states() == [
        ("初始", "初始：圆环为零，无计划"),
        ("empty", "Empty：暂无记录"),
        ("loading", "loading"),
    ]


def test_style_dna_domain_methods():
    s_none = _make_style(tokens=None)
    assert not s_none.has_tokens
    assert s_none.tokens_model() is None

    s_empty = _make_style(tokens={})
    assert not s_empty.has_tokens
    assert s_empty.tokens_model() is None

    s_invalid = _make_style(tokens={"style_name": "Only Name"})
    assert s_invalid.has_tokens
    assert s_invalid.tokens_model() is None

    valid_tokens = {
        "style_name": "Swiss Editorial",
        "aesthetic_summary": "Crisp high-contrast grid",
        "color_roles": [{"role": "primary", "hex": "#111111", "usage": "Main ink"}],
        "typography_rules": "Inter + tabular numerals",
        "spacing_and_radius": "8pt grid, 12px cards",
        "surface_and_elevation": "Flat white cards with hairline borders",
        "icon_and_graphic_style": "1.5px geometric line icons",
        "compiled_rules": "Swiss editorial flat light UI",
    }
    s_valid = _make_style(tokens=valid_tokens)
    assert s_valid.has_tokens
    tokens = s_valid.tokens_model()
    assert isinstance(tokens, DesignTokens)
    assert tokens.style_name == "Swiss Editorial"
    assert tokens.color_roles[0].hex == "#111111"


def test_artboard_domain_methods():
    ab_screen = _make_artboard(kind="screen", status="pinned")
    assert ab_screen.is_pinned
    assert not ab_screen.is_archived
    assert ab_screen.is_page_level
    assert ab_screen.semantic_model() is None
    assert ab_screen.critique_score is None
    assert ab_screen.high_issues_count == 0

    ab_archived = _make_artboard(kind="exploration", status="archived", semantic={})
    assert ab_archived.is_archived
    assert not ab_archived.is_pinned
    assert not ab_archived.is_page_level
    assert ab_archived.semantic_model() is None

    ab_state = _make_artboard(kind="state", name="首页 · 弱网加载：骨架屏", metadata={})
    assert ab_state.is_page_level
    assert ab_state.state_key == "弱网加载"

    ab_state_meta = _make_artboard(
        kind="state",
        name="首页 · 忽略名称",
        metadata={"state": "Empty：首次使用无数据"},
    )
    assert ab_state_meta.state_key == "empty"

    ab_state_blank_meta = _make_artboard(
        kind="state",
        name="首页 · Error",
        metadata={"state": "   "},
    )
    assert ab_state_blank_meta.state_key == "error"

    ab_imported = _make_artboard(kind="imported")
    assert ab_imported.is_page_level

    ab_invalid_sem = _make_artboard(
        semantic={
            "critique": {
                "score": True,
                "issues": [
                    {"severity": "HIGH", "problem": "Contrast too low"},
                    {"severity": "low", "problem": "Minor padding"},
                    {"severity": "high", "problem": "Overlapping CTA"},
                ],
            }
        }
    )
    assert ab_invalid_sem.semantic_model() is None
    assert ab_invalid_sem.critique_score is None
    assert ab_invalid_sem.high_issues_count == 2

    valid_sem = {
        "summary": "跑步首页",
        "screen_role": "home",
        "critique": {
            "score": 8.5,
            "strengths": ["Clear CTA"],
            "issues": [
                {
                    "severity": "high",
                    "area": "header",
                    "x_pct": 10.0,
                    "y_pct": 5.0,
                    "problem": "Title clips on narrow viewport",
                    "suggestion": "Reduce font size by 2px",
                }
            ],
        },
    }
    ab_valid_sem = _make_artboard(semantic=valid_sem)
    sem = ab_valid_sem.semantic_model()
    assert isinstance(sem, ArtboardSemantic)
    assert sem.screen_role == "home"
    assert ab_valid_sem.critique_score == 8.5
    assert ab_valid_sem.high_issues_count == 1


def test_job_active_and_effective_status():
    j_done = _make_job(JobStatus.COMPLETED, (TaskStatus.COMPLETED,))
    assert not j_done.is_active
    assert j_done.effective_status == "completed"

    j_pending = _make_job(JobStatus.PENDING, (TaskStatus.PENDING,))
    assert j_pending.is_active
    assert j_pending.effective_status == "pending"

    j_unknown = _make_job(JobStatus.UNKNOWN, (TaskStatus.FAILED,))
    assert j_unknown.is_active
    assert j_unknown.effective_status == "unknown"

    # Partial/completed parent job with an active child task derives precedence: unknown > submitting > pending.
    j_child_unknown = _make_job(
        JobStatus.PARTIAL,
        (TaskStatus.COMPLETED, TaskStatus.PENDING, TaskStatus.SUBMITTING, TaskStatus.UNKNOWN),
    )
    assert j_child_unknown.is_active
    assert j_child_unknown.effective_status == "unknown"

    j_child_submitting = _make_job(
        JobStatus.PARTIAL,
        (TaskStatus.COMPLETED, TaskStatus.PENDING, TaskStatus.SUBMITTING),
    )
    assert j_child_submitting.is_active
    assert j_child_submitting.effective_status == "submitting"

    j_child_pending = _make_job(JobStatus.PARTIAL, (TaskStatus.COMPLETED, TaskStatus.PENDING))
    assert j_child_pending.is_active
    assert j_child_pending.effective_status == "pending"


def test_agent_compact_tool_result_uses_pure_screen_role():
    res_new = compact_tool_result("ai.analyze_artboard", {"semantic": {"screen_role": "detail", "summary": "ok"}})
    assert res_new["semantic"]["screen_role"] == "detail"

    res_legacy = compact_tool_result("ai.analyze_artboard", {"semantic": {"screen_type": "detail", "summary": "ok"}})
    assert res_legacy["semantic"]["screen_role"] is None
