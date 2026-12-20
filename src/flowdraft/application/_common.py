"""Shared imports and constants for the StudioService mixins."""

from __future__ import annotations

import shutil
import time
from dataclasses import replace
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
from PIL import Image as PILImage

from flowdraft.compiler import PromptCompiler
from flowdraft.context import DesignContextCompiler
from flowdraft.contracts import (
    AcceptStyleRequest,
    AnalyzeArtboardRequest,
    AnalyzeStyleRequest,
    AnchorStyleRequest,
    ArtboardImportRequest,
    ArtboardKind,
    ArtboardSemantic,
    ArtboardUpdateRequest,
    AssetSheetRequest,
    AuditFlowRequest,
    BatchArtboardActionRequest,
    BatchTransformRequest,
    BlockDeleteRequest,
    BlockListRequest,
    BlockUpsertRequest,
    DetectRequest,
    DesignLintRequest,
    DesignRecompileStaleRequest,
    DesignResolveCritiquesRequest,
    DesignStaleNodesRequest,
    ExploreRequest,
    ExportRequest,
    ExtractRequest,
    FeedbackAddRequest,
    FlowDeleteRequest,
    FlowListRequest,
    FlowUpsertRequest,
    IterateRequest,
    MattingRequest,
    PageAdoptRequest,
    PageListRequest,
    PageUpsertRequest,
    PlanAssetsRequest,
    PlanExploreRequest,
    PlanIterateRequest,
    PlanProductRequest,
    PlannedScreenItem,
    PlannedStateSpec,
    PlanPrototypeRequest,
    PrototypeLinkResolveRequest,
    PlanSiteMapRequest,
    PlanStatesRequest,
    ProjectCreate,
    ProjectSummaryRequest,
    PrototypeExportRequest,
    PrototypeFlowRequest,
    PrototypeLinkDeleteRequest,
    PrototypeLinkUpsertRequest,
    PrototypePlanOutput,
    PrototypeRequest,
    ReviewListRequest,
    ReviewRecordRequest,
    ReviewResolveRequest,
    ReviewVerifyImplementationRequest,
    ScreenExtent,
    ScreenSpec,
    SnapshotCreateRequest,
    SnapshotDiffRequest,
    SnapshotListRequest,
    SnapshotRestoreRequest,
    StateDirectiveInput,
    StudioLayoutRequest,
    SystemBoardRequest,
)
from flowdraft.domain import (
    Artboard,
    Asset,
    BoundingBox,
    CompiledPlan,
    CompiledTask,
    Deliverable,
    DesignBlock,
    DesignReview,
    DesignSnapshot,
    Job,
    JobStatus,
    Page,
    Project,
    PrototypeLink,
    StyleDNA,
    TaskStatus,
    UserFlow,
    WorkspaceSnapshot,
    normalize_state_key,
)
from flowdraft.context_graph import DesignContextGraph
from flowdraft.handoff import HandoffExporter
from flowdraft.intelligence import IntelligenceProviderFactory
from flowdraft.layout import CanvasLayoutEngine
from flowdraft.linter import DesignLinter
from flowdraft.snapshots import DesignSnapshotEngine
from flowdraft.staleness import DesignStalenessAnalyzer
from flowdraft.paths import WorkspacePaths
from flowdraft.playbook import PLAYBOOK
from flowdraft.readiness import ProjectReadinessEvaluator
from flowdraft.ports import (
    IntelligenceFactory,
    ProviderError,
    ProviderFactory,
    VisionEnginePort,
    WorkspaceRepository,
)
from flowdraft.vision import LocalVisionEngine, VisionEngineFactory

# Clean horizontal-flow Figma-like canvas layout coordinates: (base_x, base_y, horizontal_spacing)
STAGE_POS = {
    ArtboardKind.IMPORTED.value: (80.0, 90.0, 270.0),
    ArtboardKind.EXPLORE_SHEET.value: (80.0, 90.0, 440.0),
    ArtboardKind.EXPLORATION.value: (80.0, 450.0, 270.0),
    ArtboardKind.FLOW_SHEET.value: (980.0, 90.0, 460.0),
    ArtboardKind.SCREEN.value: (980.0, 620.0, 270.0),
    ArtboardKind.STATE.value: (980.0, 1420.0, 270.0),
    ArtboardKind.SYSTEM_BOARD.value: (80.0, 1020.0, 440.0),
    ArtboardKind.ASSET_SHEET.value: (80.0, 1460.0, 400.0),
    ArtboardKind.COMPONENT.value: (540.0, 1460.0, 280.0),
}
