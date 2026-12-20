"""Core domain model: Project, Page (SiteMap), StyleDNA, Artboard DAG, PrototypeLink, Asset, and Job."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from pydantic import ValidationError

from .contracts import ArtboardSemantic, DesignTokens, PageBlueprint, ProductSpec


_STATE_KEY_SPLIT = re.compile(r"[：:·]")
_PAGE_LEVEL_KINDS: frozenset[str] = frozenset({"screen", "state", "imported"})


def normalize_state_key(raw: str | None) -> str:
    """Canonical state key used to match Page.required_states against state Artboards.

    Accepts both short keys ("empty", "completed") and descriptive requirements written as
    "状态名：具体说明" (e.g. "初始：圆环为零，未建计划时提供自由训练入口" -> "初始"). Both sides of
    every comparison go through this function, so coverage never depends on wording around the key.
    """
    text = str(raw or "").strip()
    if not text:
        return ""
    head = _STATE_KEY_SPLIT.split(text, maxsplit=1)[0].strip()
    if head and len(head) <= 24:
        return head.lower()
    return text.lower()


class TaskStatus(StrEnum):
    PLANNED = "planned"
    SUBMITTING = "submitting"
    PENDING = "pending"
    COMPLETED = "completed"
    FAILED = "failed"
    UNKNOWN = "unknown"
    CANCELLED = "cancelled"


class JobStatus(StrEnum):
    PLANNED = "planned"
    PENDING = "pending"
    COMPLETED = "completed"
    PARTIAL = "partial"
    FAILED = "failed"
    UNKNOWN = "unknown"
    CANCELLED = "cancelled"


TERMINAL_TASK_STATUSES: frozenset[TaskStatus] = frozenset(
    {TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.UNKNOWN, TaskStatus.CANCELLED}
)
TERMINAL_JOB_STATUSES: frozenset[JobStatus] = frozenset(
    {JobStatus.COMPLETED, JobStatus.PARTIAL, JobStatus.FAILED, JobStatus.UNKNOWN, JobStatus.CANCELLED}
)
ACTIVE_TASK_STATUSES: frozenset[TaskStatus] = frozenset(
    {TaskStatus.PENDING, TaskStatus.SUBMITTING, TaskStatus.UNKNOWN}
)
ACTIVE_JOB_STATUS_VALUES: frozenset[str] = frozenset({"pending", "submitting", "unknown"})


class PageStatus(StrEnum):
    PLANNED = "planned"
    DESIGNED = "designed"
    REVIEWED = "reviewed"
    APPROVED = "approved"


@dataclass(frozen=True)
class BoundingBox:
    name: str
    x: int
    y: int
    width: int
    height: int


@dataclass(frozen=True)
class Project:
    id: str
    name: str
    brief: str
    platform: str
    constraints: tuple[str, ...]
    active_style_id: str | None
    created_at: str
    product_spec: dict[str, Any] | None = None

    @property
    def has_product_spec(self) -> bool:
        return isinstance(self.product_spec, dict) and bool(self.product_spec)

    def spec_model(self) -> ProductSpec | None:
        if not self.has_product_spec:
            return None
        try:
            return ProductSpec.model_validate(self.product_spec)
        except ValidationError:
            return None

    def is_active_style(self, style_id: str | None) -> bool:
        return bool(self.active_style_id and style_id and self.active_style_id == style_id)


@dataclass(frozen=True)
class Page:
    """First-class logical product screen (SiteMap node) decoupling page identity from artboard versions/states."""

    id: str
    project_id: str
    name: str
    module: str
    role: str
    extent: str
    brief: str
    key_actions: tuple[str, ...]
    navigates_to: tuple[str, ...]
    required_states: tuple[str, ...]
    primary_artboard_id: str | None
    status: str
    created_at: str
    blueprint: dict[str, Any] | None = None

    @property
    def is_designed(self) -> bool:
        return bool(self.primary_artboard_id)

    @property
    def is_approved(self) -> bool:
        return self.status == PageStatus.APPROVED.value

    def blueprint_model(self) -> PageBlueprint | None:
        if not isinstance(self.blueprint, dict) or not self.blueprint:
            return None
        try:
            return PageBlueprint.model_validate(self.blueprint)
        except ValidationError:
            return None

    def normalized_required_states(self) -> list[tuple[str, str]]:
        """Deduplicated (canonical_key, raw_label) pairs preserving declaration order."""
        required: list[tuple[str, str]] = []
        seen_keys: set[str] = set()
        for raw_state in self.required_states:
            raw = str(raw_state).strip()
            key = normalize_state_key(raw)
            if key and key not in seen_keys:
                seen_keys.add(key)
                required.append((key, raw))
        return required

    def artboard_required_states(self) -> tuple[list[tuple[str, str]], list[str]]:
        """Return (states_requiring_artboard, pattern_covered_keys) to avoid state-artboard explosion."""
        bp = self.blueprint_model()
        if bp and bp.states:
            required: list[tuple[str, str]] = []
            pattern_covered: list[str] = []
            seen: set[str] = set()
            for st in bp.states:
                key = normalize_state_key(st.key)
                if not key or key in seen:
                    continue
                seen.add(key)
                if st.requires_artboard:
                    label = f"{st.key}：{st.title}" if st.title else st.key
                    required.append((key, label))
                else:
                    pattern_covered.append(key)
            return required, pattern_covered
        return self.normalized_required_states(), []


@dataclass(frozen=True)
class StyleDNA:
    id: str
    project_id: str
    name: str
    anchor_artboard_id: str
    rules: str
    palette: tuple[str, ...]
    created_at: str
    tokens: dict[str, Any] | None = None

    @property
    def has_tokens(self) -> bool:
        return isinstance(self.tokens, dict) and bool(self.tokens)

    def tokens_model(self) -> DesignTokens | None:
        if not self.has_tokens:
            return None
        try:
            return DesignTokens.model_validate(self.tokens)
        except ValidationError:
            return None


@dataclass(frozen=True)
class Artboard:
    id: str
    project_id: str
    parent_id: str | None
    job_id: str | None
    kind: str
    name: str
    status: str
    image_path: str | None
    source_url: str | None
    width: int
    height: int
    aspect_ratio: str
    canvas_bg: str | None
    prompt: str
    x: float
    y: float
    metadata: dict[str, Any]
    created_at: str
    semantic: dict[str, Any] | None = None
    page_id: str | None = None
    style_id: str | None = None
    compile_fingerprint: dict[str, str] = field(default_factory=dict)

    @property
    def is_archived(self) -> bool:
        return self.status == "archived"

    @property
    def is_pinned(self) -> bool:
        return self.status == "pinned"

    @property
    def is_page_level(self) -> bool:
        return self.kind in _PAGE_LEVEL_KINDS

    def semantic_model(self) -> ArtboardSemantic | None:
        if not isinstance(self.semantic, dict) or not self.semantic:
            return None
        try:
            return ArtboardSemantic.model_validate(self.semantic)
        except ValidationError:
            return None

    @property
    def critique_score(self) -> float | None:
        if not isinstance(self.semantic, dict):
            return None
        critique = self.semantic.get("critique")
        if not isinstance(critique, dict):
            return None
        score = critique.get("score")
        if isinstance(score, bool) or not isinstance(score, (int, float)):
            return None
        return float(score)

    @property
    def high_issues_count(self) -> int:
        if not isinstance(self.semantic, dict):
            return 0
        critique = self.semantic.get("critique")
        if not isinstance(critique, dict):
            return 0
        issues = critique.get("issues")
        if not isinstance(issues, list):
            return 0
        return sum(
            1
            for item in issues
            if isinstance(item, dict) and str(item.get("severity", "")).strip().lower() == "high"
        )

    @property
    def state_key(self) -> str:
        raw = self.metadata.get("state") if isinstance(self.metadata, dict) else None
        if not raw or not str(raw).strip():
            raw = self.name.split(" · ")[-1]
        return normalize_state_key(str(raw))


@dataclass(frozen=True)
class PrototypeLink:
    id: str
    project_id: str
    source_artboard_id: str
    target_artboard_id: str | None
    hotspot_id: str
    label: str
    trigger: str
    transition: str
    x_pct: float
    y_pct: float
    w_pct: float
    h_pct: float
    target_screen_name: str | None
    created_at: str
    target_page_id: str | None = None
    transition_id: str | None = None


@dataclass(frozen=True)
class FlowTransition:
    """First-class directed interaction edge inside a UserFlow (expected interaction contract)."""

    id: str
    flow_id: str
    project_id: str
    source_page_id: str
    target_page_id: str | None
    action_label: str
    trigger: str = "tap"
    source_state_key: str = "default"
    target_state_key: str = "default"
    condition: str = ""
    data_payload: tuple[str, ...] = ()
    transition_kind: str = "push"
    order_index: int = 0


@dataclass(frozen=True)
class UserFlow:
    """First-class product scenario & directed interaction flow (slice unit for complex product delivery)."""

    id: str
    project_id: str
    name: str
    goal: str
    persona: str = ""
    priority: str = "P0"
    entry_page_id: str | None = None
    transitions: tuple[FlowTransition, ...] = ()
    created_at: str = ""

    @property
    def involved_page_ids(self) -> tuple[str, ...]:
        ordered: list[str] = []
        if self.entry_page_id:
            ordered.append(self.entry_page_id)
        for tr in self.transitions:
            if tr.source_page_id and tr.source_page_id not in ordered:
                ordered.append(tr.source_page_id)
            if tr.target_page_id and tr.target_page_id not in ordered:
                ordered.append(tr.target_page_id)
        return tuple(ordered)


@dataclass(frozen=True)
class Asset:
    id: str
    project_id: str
    source_artboard_id: str
    category: str
    name: str
    raw_path: str
    transparent_path: str | None
    width: int
    height: int
    bbox: dict[str, int]
    metadata: dict[str, Any]
    created_at: str
    style_id: str | None = None


@dataclass(frozen=True)
class CompiledTask:
    index: int
    label: str
    kind: str
    prompt: str
    image_size: str
    aspect_ratio: str
    canvas_bg: str | None
    reference_paths: tuple[str, ...] = ()
    reference_urls: tuple[str, ...] = ()
    parent_artboard_id: str | None = None
    expected_labels: tuple[str, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)
    page_id: str | None = None
    style_id: str | None = None

    def to_provider_payload(self) -> dict[str, Any]:
        return {
            "label": self.label,
            "kind": self.kind,
            "prompt": self.prompt,
            "image_size": self.image_size,
            "aspect_ratio": self.aspect_ratio,
            "canvas_bg": self.canvas_bg,
            "reference_paths": list(self.reference_paths),
            "reference_urls": list(self.reference_urls),
            "expected_labels": list(self.expected_labels),
            "metadata": self.metadata,
            "page_id": self.page_id,
            "style_id": self.style_id,
        }


@dataclass(frozen=True)
class DesignSnapshot:
    id: str
    project_id: str
    label: str
    note: str
    summary: dict[str, Any]
    payload: dict[str, Any]
    created_at: str


@dataclass(frozen=True)
class CompiledPlan:
    operation: str
    project_id: str
    request: dict[str, Any]
    tasks: tuple[CompiledTask, ...]


@dataclass(frozen=True)
class JobTask:
    id: str
    job_id: str
    task_index: int
    label: str
    payload: dict[str, Any]
    status: TaskStatus
    idempotency_key: str
    provider_task_id: str | None
    artboard_id: str | None
    error: str | None


@dataclass(frozen=True)
class Job:
    id: str
    project_id: str
    operation: str
    provider: str
    status: JobStatus
    request: dict[str, Any]
    tasks: tuple[JobTask, ...]
    created_at: str

    @property
    def is_active(self) -> bool:
        raw_status = (self.status.value if hasattr(self.status, "value") else str(self.status)).lower()
        if raw_status in ACTIVE_JOB_STATUS_VALUES:
            return True
        return any(t.status in ACTIVE_TASK_STATUSES for t in self.tasks)

    @property
    def effective_status(self) -> str:
        raw_status = self.status.value if hasattr(self.status, "value") else str(self.status)
        if raw_status.lower() in ACTIVE_JOB_STATUS_VALUES:
            return raw_status
        task_statuses = {t.status for t in self.tasks}
        if TaskStatus.UNKNOWN in task_statuses:
            return TaskStatus.UNKNOWN.value
        if TaskStatus.SUBMITTING in task_statuses:
            return TaskStatus.SUBMITTING.value
        if TaskStatus.PENDING in task_statuses:
            return TaskStatus.PENDING.value
        return raw_status


@dataclass(frozen=True)
class AgentSession:
    """Persistent Design Copilot session metadata (conversation items owned by openai-agents SQLiteSession)."""

    id: str
    project_id: str | None
    title: str
    model: str
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class Deliverable:
    """A recorded export artifact (clickable prototype package or asset bundle/sprite) for delivery tracking."""

    id: str
    project_id: str
    kind: str
    export_id: str
    format: str
    path: str
    manifest_path: str | None
    summary: dict[str, Any]
    created_at: str


@dataclass(frozen=True)
class DesignBlock:
    """First-class reusable business block / component contract with optional visual truth artboard."""

    id: str
    project_id: str
    name: str
    category: str = "business_block"
    description: str = ""
    bound_entities: tuple[str, ...] = ()
    slots: tuple[str, ...] = ()
    variants: tuple[str, ...] = ()
    states: tuple[str, ...] = ()
    usage_rules: str = ""
    reference_artboard_id: str | None = None
    crop_bbox: dict[str, float] | None = None
    crop_image_path: str | None = None
    status: str = "draft"
    created_at: str = ""
    updated_at: str = ""


@dataclass(frozen=True)
class DesignReview:
    """First-class visual critique, human/agent feedback, and persisted design decision memory."""

    id: str
    project_id: str
    summary: str
    artboard_id: str | None = None
    page_id: str | None = None
    block_id: str | None = None
    author: str = "human"
    kind: str = "critique"
    severity: str = "medium"
    status: str = "open"
    rationale: str = ""
    x_pct: float | None = None
    y_pct: float | None = None
    resolved_by_artboard_id: str | None = None
    created_at: str = ""
    resolved_at: str | None = None


@dataclass(frozen=True)
class WorkspaceSnapshot:
    project: Project
    styles: tuple[StyleDNA, ...]
    artboards: tuple[Artboard, ...]
    assets: tuple[Asset, ...]
    jobs: tuple[Job, ...]
    links: tuple[PrototypeLink, ...] = ()
    pages: tuple[Page, ...] = ()
    deliverables: tuple[Deliverable, ...] = ()
    flows: tuple[UserFlow, ...] = ()
    blocks: tuple[DesignBlock, ...] = ()
    reviews: tuple[DesignReview, ...] = ()


@dataclass(frozen=True)
class ProviderArtifact:
    content: bytes | None = None
    url: str | None = None
    media_type: str = "image/png"
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ProviderSubmission:
    status: TaskStatus
    provider_task_id: str | None = None
    artifacts: tuple[ProviderArtifact, ...] = ()
    error: str | None = None
    outcome_unknown: bool = False
