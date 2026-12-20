"""Hexagonal port interfaces for Repository, ImageProvider, VisionEngine, and DesignIntelligence."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol

from .context import (
    ArtboardAnalysisContextPacket,
    AssetContextPacket,
    ExploreContextPacket,
    FlowAuditContextPacket,
    IterateContextPacket,
    PrototypeContextPacket,
    SiteMapContextPacket,
    StateExpansionContextPacket,
    StyleAnalysisContextPacket,
)
from .contracts import (
    ArtboardSemantic,
    AssetPlanOutput,
    DesignTokens,
    ExplorePlanOutput,
    FlowAuditOutput,
    IteratePlanOutput,
    Platform,
    ProductSpec,
    PrototypePlanOutput,
    SiteMapSpec,
    StateExpansionPlanOutput,
)
from .domain import (
    AgentSession,
    Artboard,
    Asset,
    BoundingBox,
    DesignBlock,
    DesignReview,
    DesignSnapshot,
    Job,
    JobStatus,
    JobTask,
    Page,
    Project,
    PrototypeLink,
    ProviderSubmission,
    StyleDNA,
    TaskStatus,
    UserFlow,
)


class ProviderError(RuntimeError):
    def __init__(self, message: str, *, outcome_unknown: bool = False):
        super().__init__(message)
        self.outcome_unknown = outcome_unknown


class IntelligenceError(RuntimeError):
    """Raised when a structured LLM/VLM intelligence call fails."""


class ImageProvider(Protocol):
    name: str

    def submit(self, task: dict[str, Any], idempotency_key: str) -> ProviderSubmission: ...

    def poll(self, provider_task_id: str) -> ProviderSubmission: ...


class ProviderFactory(Protocol):
    def create(self, name: str | None = None) -> ImageProvider: ...


class DesignIntelligencePort(Protocol):
    """Structured LLM/VLM product design intelligence engine (Isolated Context Packet -> Typed Schema)."""

    name: str
    model: str

    def plan_product(self, idea: str, *, platform: Platform | None = None) -> ProductSpec: ...

    def plan_sitemap(self, ctx: SiteMapContextPacket) -> SiteMapSpec: ...

    def plan_explore(self, ctx: ExploreContextPacket) -> ExplorePlanOutput: ...

    def analyze_style(self, ctx: StyleAnalysisContextPacket) -> DesignTokens: ...

    def plan_prototype(self, ctx: PrototypeContextPacket) -> PrototypePlanOutput: ...

    def plan_states(self, ctx: StateExpansionContextPacket) -> StateExpansionPlanOutput: ...

    def analyze_artboard(self, ctx: ArtboardAnalysisContextPacket) -> ArtboardSemantic: ...

    def audit_flow(self, ctx: FlowAuditContextPacket) -> FlowAuditOutput: ...

    def plan_iterate(self, ctx: IterateContextPacket) -> IteratePlanOutput: ...

    def plan_assets(self, ctx: AssetContextPacket) -> AssetPlanOutput: ...


class IntelligenceFactory(Protocol):
    def create(self, name: str | None = None) -> DesignIntelligencePort: ...


class VisionEnginePort(Protocol):
    def extract_palette(self, image_path: Path, count: int = 6) -> list[str]: ...

    def detect_regions(
        self,
        image_path: Path,
        *,
        tolerance: int = 24,
        min_area_ratio: float = 0.003,
        merge_gap: int = 8,
        labels: list[str] | None = None,
        layout: str = "free",
    ) -> list[BoundingBox]: ...

    def remove_background(
        self,
        image_path: Path,
        output_path: Path,
        *,
        tolerance: int = 26,
        feather: int = 14,
    ) -> Path: ...

    def crop_region(
        self,
        image_path: Path,
        box: BoundingBox,
        output_path: Path,
        *,
        pad: int = 2,
    ) -> tuple[int, int]: ...

    def export_bundle(
        self,
        items: list[dict[str, Any]],
        export_dir: Path,
    ) -> dict[str, Any]: ...

    def export_sprite(
        self,
        items: list[dict[str, Any]],
        export_dir: Path,
        *,
        cell_size: int = 256,
        columns: int = 4,
    ) -> dict[str, Any]: ...


class WorkspaceRepository(Protocol):
    db_path: Path

    def close(self) -> None: ...
    def create_project(
        self,
        name: str,
        brief: str,
        platform: str,
        constraints: list[str],
        product_spec: dict[str, Any] | None = None,
    ) -> Project: ...
    def update_project_spec(self, project_id: str, product_spec: dict[str, Any]) -> Project: ...
    def upsert_page(
        self,
        *,
        project_id: str,
        name: str,
        module: str,
        role: str,
        extent: str,
        brief: str,
        key_actions: list[str],
        navigates_to: list[str],
        required_states: list[str],
        page_id: str | None = None,
        primary_artboard_id: str | None = None,
        status: str | None = None,
        blueprint: dict[str, Any] | None = None,
    ) -> Page: ...
    def get_page(self, page_id: str) -> Page: ...
    def list_pages(self, project_id: str) -> list[Page]: ...
    def set_page_primary(
        self,
        page_id: str,
        primary_artboard_id: str | None,
        *,
        status: str | None = None,
    ) -> Page: ...
    def upsert_user_flow(
        self,
        *,
        project_id: str,
        name: str,
        goal: str,
        persona: str = "",
        priority: str = "P0",
        entry_page_id: str | None = None,
        transitions: list[dict[str, Any]] | None = None,
        flow_id: str | None = None,
    ) -> UserFlow: ...
    def get_user_flow(self, flow_id: str) -> UserFlow: ...
    def list_user_flows(self, project_id: str) -> list[UserFlow]: ...
    def delete_user_flow(self, flow_id: str) -> None: ...
    def upsert_design_block(
        self,
        *,
        project_id: str,
        name: str,
        category: str = "business_block",
        description: str = "",
        bound_entities: list[str] | None = None,
        slots: list[str] | None = None,
        variants: list[str] | None = None,
        states: list[str] | None = None,
        usage_rules: str = "",
        reference_artboard_id: str | None = None,
        crop_bbox: dict[str, float] | None = None,
        crop_image_path: str | None = None,
        status: str = "canonical",
        block_id: str | None = None,
    ) -> DesignBlock: ...
    def get_design_block(self, block_id: str) -> DesignBlock: ...
    def list_design_blocks(self, project_id: str, *, status: str | None = None) -> list[DesignBlock]: ...
    def delete_design_block(self, block_id: str) -> None: ...
    def create_design_review(
        self,
        *,
        project_id: str,
        summary: str,
        artboard_id: str | None = None,
        page_id: str | None = None,
        block_id: str | None = None,
        author: str = "human",
        kind: str = "critique",
        severity: str = "medium",
        status: str = "open",
        rationale: str = "",
        x_pct: float | None = None,
        y_pct: float | None = None,
    ) -> DesignReview: ...
    def get_design_review(self, review_id: str) -> DesignReview: ...
    def list_design_reviews(
        self,
        project_id: str,
        *,
        status: str | None = None,
        kind: str | None = None,
        artboard_id: str | None = None,
        page_id: str | None = None,
    ) -> list[DesignReview]: ...
    def resolve_design_review(
        self,
        review_id: str,
        *,
        status: str = "resolved",
        resolved_by_artboard_id: str | None = None,
        rationale: str | None = None,
    ) -> DesignReview: ...
    def list_projects(self) -> list[Project]: ...
    def get_project(self, project_id: str) -> Project: ...
    def set_active_style(self, project_id: str, style_id: str) -> Project: ...
    def create_style(
        self,
        project_id: str,
        name: str,
        anchor_artboard_id: str,
        rules: str,
        palette: list[str],
        tokens: dict[str, Any] | None = None,
    ) -> StyleDNA: ...
    def update_style_tokens(
        self,
        style_id: str,
        tokens: dict[str, Any],
        *,
        rules: str | None = None,
        name: str | None = None,
    ) -> StyleDNA: ...
    def list_styles(self, project_id: str) -> list[StyleDNA]: ...
    def get_style(self, style_id: str) -> StyleDNA: ...
    def create_artboard(
        self,
        *,
        project_id: str,
        parent_id: str | None,
        job_id: str | None,
        kind: str,
        name: str,
        image_path: str | None,
        source_url: str | None,
        width: int,
        height: int,
        aspect_ratio: str,
        canvas_bg: str | None,
        prompt: str,
        x: float,
        y: float,
        metadata: dict[str, Any],
        status: str = "candidate",
        semantic: dict[str, Any] | None = None,
        page_id: str | None = None,
        style_id: str | None = None,
        compile_fingerprint: dict[str, str] | None = None,
    ) -> Artboard: ...
    def get_artboard(self, artboard_id: str) -> Artboard: ...
    def list_artboards(self, project_id: str) -> list[Artboard]: ...
    def update_artboard(
        self,
        artboard_id: str,
        *,
        name: str | None = None,
        status: str | None = None,
        x: float | None = None,
        y: float | None = None,
        metadata: dict[str, Any] | None = None,
        semantic: dict[str, Any] | None = None,
        page_id: str | None = None,
        style_id: str | None = None,
        compile_fingerprint: dict[str, str] | None = None,
    ) -> Artboard: ...
    def upsert_prototype_link(
        self,
        *,
        project_id: str,
        source_artboard_id: str,
        target_artboard_id: str | None,
        hotspot_id: str,
        label: str,
        trigger: str,
        transition: str,
        x_pct: float,
        y_pct: float,
        w_pct: float,
        h_pct: float,
        target_screen_name: str | None,
        target_page_id: str | None = None,
    ) -> PrototypeLink: ...
    def list_prototype_links(self, project_id: str) -> list[PrototypeLink]: ...
    def delete_prototype_link(self, link_id: str) -> None: ...
    def replace_artboard_links(
        self,
        project_id: str,
        source_artboard_id: str,
        links: list[dict[str, Any]],
    ) -> list[PrototypeLink]: ...
    def create_asset(
        self,
        *,
        project_id: str,
        source_artboard_id: str,
        category: str,
        name: str,
        raw_path: str,
        transparent_path: str | None,
        width: int,
        height: int,
        bbox: dict[str, int],
        metadata: dict[str, Any],
        style_id: str | None = None,
    ) -> Asset: ...
    def get_asset(self, asset_id: str) -> Asset: ...
    def list_assets(self, project_id: str) -> list[Asset]: ...
    def update_asset_transparent(self, asset_id: str, transparent_path: str) -> Asset: ...
    def create_job(
        self,
        project_id: str,
        operation: str,
        provider: str,
        request: dict[str, Any],
        tasks: list[dict[str, Any]],
    ) -> Job: ...
    def get_job(self, job_id: str) -> Job: ...
    def list_jobs(self, project_id: str) -> list[Job]: ...
    def update_job_task(
        self,
        task_id: str,
        *,
        status: TaskStatus,
        provider_task_id: str | None = None,
        artboard_id: str | None = None,
        error: str | None = None,
    ) -> JobTask: ...
    def update_job_status(self, job_id: str, status: JobStatus) -> Job: ...
    # ---- Agent Sessions (conversation items persisted by openai-agents SQLiteSession) ----
    def create_agent_session(
        self,
        *,
        project_id: str | None,
        title: str,
        model: str = "",
    ) -> AgentSession: ...
    def get_agent_session(self, session_id: str) -> AgentSession: ...
    def list_agent_sessions(self, project_id: str | None = None) -> list[AgentSession]: ...
    def update_agent_session(
        self,
        session_id: str,
        *,
        title: str | None = None,
        model: str | None = None,
    ) -> AgentSession: ...
    def delete_agent_session(self, session_id: str) -> None: ...
    # ---- Design Snapshots (M32 immutable project baselines) ----
    def create_design_snapshot(
        self,
        *,
        project_id: str,
        label: str,
        note: str = "",
        summary: dict[str, Any],
        payload: dict[str, Any],
    ) -> DesignSnapshot: ...
    def get_design_snapshot(self, snapshot_id: str) -> DesignSnapshot: ...
    def list_design_snapshots(self, project_id: str) -> list[DesignSnapshot]: ...
