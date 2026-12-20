"""Domain-neutral pull-based inspection service for FlowDraft (shared by Design Copilot & MCP Server).

Decouples multimodal workspace/artboard inspection and 10% coordinate ruler rendering from any specific
Agent SDK (openai-agents ToolOutputImage or MCP Image).
"""

from __future__ import annotations

import base64
import io
import json
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PIL import Image
from pydantic import BaseModel, ConfigDict, Field

from .context_graph import DesignContextGraph
from .intelligence import _overlay_coordinate_grid
from .linter import DesignLinter
from .playbook import PLAYBOOK
from .serialization import json_default

if TYPE_CHECKING:
    from .operations import Workbench


class _InspectContract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class InspectWorkspaceRequest(_InspectContract):
    project: str | None = Field(default=None, description="项目 ID；省略则列出全部项目。")


class InspectProductSpecRequest(_InspectContract):
    project: str = Field(description="项目 ID。")


class InspectStyleDnaRequest(_InspectContract):
    project: str = Field(description="项目 ID。")
    style_id: str | None = Field(default=None, description="可选 StyleDNA ID；省略读取当前 active_style。")
    include_image: bool = Field(default=False, description="是否直接查看风格锚点图片（多模态视觉）。")


class InspectArtboardRequest(_InspectContract):
    artboards: list[str] = Field(min_length=1, max_length=4, description="要检查的画板 ID 列表（1–4 张）。")
    include_image: bool = Field(
        default=True,
        description="是否把画板图片附带返回供亲自视觉审阅（强烈建议评审、修改、定位问题前设为 true）。",
    )
    with_grid: bool = Field(
        default=False,
        description="看图时是否叠加 10% 百分比坐标标尺（精准定位 pins 或热区时设为 true）。",
    )


class InspectPrototypeFlowRequest(_InspectContract):
    project: str = Field(description="项目 ID。")


class InspectAssetsRequest(_InspectContract):
    project: str = Field(description="项目 ID。")
    category: str | None = Field(
        default=None,
        description="可选按类别过滤（icon/widget/illustration/tutorial/component）。",
    )


class InspectPlaybookRequest(_InspectContract):
    pass


class InspectScreenContextRequest(_InspectContract):
    project: str = Field(description="项目 ID。")
    page_or_artboard: str = Field(description="页面 ID、页面名称或画板 ID。")
    include_image: bool = Field(
        default=False,
        description="若该页已有主画板图，是否同时以多模态图片返回供视觉核验。",
    )
    with_grid: bool = Field(
        default=False,
        description="看图时是否叠加 10% 百分比坐标标尺（精准定位 pins 或热区时设为 true）。",
    )


class InspectFlowContextRequest(_InspectContract):
    project: str = Field(description="项目 ID。")
    flow: str | None = Field(
        default=None,
        description="可选 UserFlow ID 或名称；省略则返回项目全部业务流切片。",
    )


class InspectDesignMemoryRequest(_InspectContract):
    project: str = Field(description="项目 ID。")
    compare_artboards: list[str] = Field(
        default_factory=list,
        max_length=4,
        description="可选传入 1–4 张画板 ID（例如同页多版本或探索方向），一并附带多模态视觉图供横向对比与决策。",
    )
    include_block_images: bool = Field(
        default=False,
        description="是否将已绑定视觉真源的 canonical 业务块画板图（最多 2 张）一并返回供核验。",
    )


@dataclass(frozen=True)
class InspectToolSpec:
    """Declarative specification for a read-only inspect.* tool."""

    op: str
    model: type[BaseModel]
    description: str

    def schema(self) -> dict[str, Any]:
        return self.model.model_json_schema()


INSPECT_SPECS: tuple[InspectToolSpec, ...] = (
    InspectToolSpec(
        op="inspect.workspace",
        model=InspectWorkspaceRequest,
        description="按需读取项目总览（产品定位、Active Style、站点地图覆盖率、画板清单、风格漂移与推荐下一步）；若未传 project 则列出所有项目。",
    ),
    InspectToolSpec(
        op="inspect.product_spec",
        model=InspectProductSpecRequest,
        description="按需读取完整 ProductSpec（目标用户、模块、核心旅程、全局约束）与全部一等 Page (SiteMap) 列表及其主画板映射。",
    ),
    InspectToolSpec(
        op="inspect.style_dna",
        model=InspectStyleDnaRequest,
        description="按需读取项目 StyleDNA 风格规范、色板、完整 DesignTokens，可选附带风格锚点画板图片供视觉核验。",
    ),
    InspectToolSpec(
        op="inspect.artboard",
        model=InspectArtboardRequest,
        description="按需深入检查 1–4 张画板的详情：元数据、Prompt、待处理定位批注 (pins)、VLM 语义/评审/热区、父子血缘，并支持 include_image=true 直接用视觉看图。",
    ),
    InspectToolSpec(
        op="inspect.prototype_flow",
        model=InspectPrototypeFlowRequest,
        description="按需读取项目可点击原型跳转图（入口画板、全部热区连线、断链/缺失页面建议）。",
    ),
    InspectToolSpec(
        op="inspect.assets",
        model=InspectAssetsRequest,
        description="按需读取项目素材库中已提取的透明 PNG 图标/组件/教学图清单。",
    ),
    InspectToolSpec(
        op="inspect.playbook",
        model=InspectPlaybookRequest,
        description="按需查阅 FlowDraft 产品设计方法论、质量验收门禁与跨页协作决策规则。",
    ),
    InspectToolSpec(
        op="inspect.screen_context",
        model=InspectScreenContextRequest,
        description="一跳获取单个页面的完整上下文切片：页面契约、入边/出边 FlowTransition、已绑定 PrototypeLink、导航壳、领域实体与按 STYLE_ANCHOR > NAV_SHELL > FLOW_PREDECESSOR 排序的推荐参考图；可选附带主画板图。",
    ),
    InspectToolSpec(
        op="inspect.flow_context",
        model=InspectFlowContextRequest,
        description="一跳获取指定（或全部）UserFlow 的业务流拓扑切片：涉及页面、预期 FlowTransition 与实际 PrototypeLink 落地覆盖率（grounded_transitions / missing_transitions）以及相关 DesignLinter 静态问题。",
    ),
    InspectToolSpec(
        op="inspect.design_memory",
        model=InspectDesignMemoryRequest,
        description="一跳读取项目的设计决策记忆与复用资产：业务块/组件契约 (DesignBlock)、已拍板决策/偏好/硬规则 (active_decisions)、待解决视觉反馈 (open_critiques) 与多版本对比组，可选附带对比画板图片。",
    ),
)

INSPECT_OPS: frozenset[str] = frozenset(spec.op for spec in INSPECT_SPECS)

# Compatibility view matching the dict shape consumed by OpenAI Agents FunctionTool builders.
INSPECT_TOOL_SPECS: tuple[dict[str, Any], ...] = tuple(
    {"op": spec.op, "description": spec.description, "schema": spec.schema()} for spec in INSPECT_SPECS
)


@dataclass(frozen=True)
class InspectImage:
    """Domain-neutral encoded image attachment returned by InspectService."""

    data: bytes
    mime_type: str = "image/jpeg"
    format: str = "jpeg"
    label: str = ""

    @property
    def data_url(self) -> str:
        b64 = base64.b64encode(self.data).decode("ascii")
        return f"data:{self.mime_type};base64,{b64}"


@dataclass(frozen=True)
class InspectResult:
    """Domain-neutral result of an inspect.* operation: JSON-ready payload + optional multimodal images."""

    payload: dict[str, Any]
    images: tuple[InspectImage, ...] = ()


def _encode_inspect_image(
    image_path: str | Path,
    *,
    max_side: int = 1024,
    with_grid: bool = False,
    label: str = "",
) -> InspectImage | None:
    """Resize a 4K artboard to a crisp VLM-friendly JPEG byte buffer, optionally with a 10% coordinate ruler."""
    path = Path(image_path)
    if not path.is_file():
        return None
    with Image.open(path) as img:
        rgb = img.convert("RGB")
        w, h = rgb.size
        if max(w, h) > max_side:
            scale = max_side / max(w, h)
            rgb = rgb.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.Resampling.LANCZOS)
        if with_grid:
            rgb = _overlay_coordinate_grid(rgb)
        buf = io.BytesIO()
        rgb.save(buf, format="JPEG", quality=88)
    return InspectImage(data=buf.getvalue(), mime_type="image/jpeg", format="jpeg", label=label)


def _normalize_payload(value: Any) -> dict[str, Any]:
    raw = json.loads(json.dumps(value, default=json_default, ensure_ascii=False))
    return raw if isinstance(raw, dict) else {"data": raw}


class InspectService:
    """Pull-based read/visual inspection service over a Workbench."""

    def __init__(self, workbench: Workbench):
        self.workbench = workbench

    def run(
        self,
        op: str,
        args: dict[str, Any] | None = None,
        *,
        default_project_id: str | None = None,
    ) -> InspectResult:
        params = dict(args or {})
        repo = self.workbench.repo
        proj_id = params.get("project") or default_project_id
        images: list[InspectImage] = []

        if op == "inspect.workspace":
            if not proj_id:
                projs = repo.list_projects()
                return InspectResult(
                    payload={
                        "projects": [
                            {"id": p.id, "name": p.name, "platform": p.platform, "brief": p.brief[:120]}
                            for p in projs[:20]
                        ]
                    }
                )
            summary = self.workbench.invoke("project.summary", {"project": proj_id})
            return InspectResult(payload=_normalize_payload(summary))

        if op == "inspect.product_spec":
            if not proj_id:
                raise ValueError("需要 project ID")
            proj = repo.get_project(proj_id)
            pages = repo.list_pages(proj_id)
            return InspectResult(
                payload=_normalize_payload(
                    {
                        "project": {
                            "id": proj.id,
                            "name": proj.name,
                            "platform": proj.platform,
                            "brief": proj.brief,
                            "constraints": list(proj.constraints),
                        },
                        "product_spec": proj.product_spec,
                        "pages": [
                            {
                                "id": p.id,
                                "name": p.name,
                                "module": p.module,
                                "role": p.role,
                                "extent": p.extent,
                                "status": p.status,
                                "brief": p.brief,
                                "key_actions": list(p.key_actions),
                                "navigates_to": list(p.navigates_to),
                                "required_states": list(p.required_states),
                                "primary_artboard_id": p.primary_artboard_id,
                            }
                            for p in pages
                        ],
                    }
                )
            )

        if op == "inspect.style_dna":
            if not proj_id:
                raise ValueError("需要 project ID")
            proj = repo.get_project(proj_id)
            styles = repo.list_styles(proj_id)
            target_id = params.get("style_id") or proj.active_style_id
            active = next((s for s in styles if s.id == target_id), styles[0] if styles else None)
            if not active:
                return InspectResult(payload={"active_style": None, "styles_count": 0})
            if bool(params.get("include_image", False)) and active.anchor_artboard_id:
                try:
                    anchor = repo.get_artboard(active.anchor_artboard_id)
                    if anchor.image_path:
                        encoded = _encode_inspect_image(
                            anchor.image_path,
                            max_side=1024,
                            with_grid=False,
                            label=f"style_anchor:{anchor.id}",
                        )
                        if encoded is not None:
                            images.append(encoded)
                except Exception:
                    pass
            return InspectResult(
                payload=_normalize_payload(
                    {
                        "active_style": {
                            "id": active.id,
                            "name": active.name,
                            "anchor_artboard_id": active.anchor_artboard_id,
                            "rules": active.rules,
                            "palette": list(active.palette),
                            "tokens": active.tokens,
                        },
                        "all_styles": [{"id": s.id, "name": s.name} for s in styles],
                        "images_attached": len(images),
                    }
                ),
                images=tuple(images),
            )

        if op == "inspect.artboard":
            ids = list(params.get("artboards") or [])[:4]
            if not ids:
                raise ValueError("请提供至少 1 个画板 ID")
            include_img = bool(params.get("include_image", True))
            with_grid = bool(params.get("with_grid", False))
            items: list[dict[str, Any]] = []
            projects_cache: dict[str, Any] = {}
            links_cache: dict[str, list[Any]] = {}
            artboards_cache: dict[str, list[Any]] = {}
            pages_cache: dict[str, dict[str, Any]] = {}
            for aid in ids:
                board = repo.get_artboard(aid)
                pid = board.project_id
                if pid not in projects_cache:
                    projects_cache[pid] = repo.get_project(pid)
                    links_cache[pid] = repo.list_prototype_links(pid)
                    artboards_cache[pid] = repo.list_artboards(pid)
                    pages_cache[pid] = {p.id: p for p in repo.list_pages(pid)}
                project = projects_cache[pid]
                all_links = links_cache[pid]
                outgoing = [l for l in all_links if l.source_artboard_id == board.id]
                incoming = [
                    l
                    for l in all_links
                    if l.target_artboard_id == board.id
                    or (board.page_id is not None and l.target_page_id == board.page_id)
                ]
                children = [b for b in artboards_cache[pid] if b.parent_id == board.id]
                page = pages_cache[pid].get(board.page_id) if board.page_id else None
                page_contract = (
                    {
                        "id": page.id,
                        "name": page.name,
                        "module": page.module,
                        "role": page.role,
                        "extent": page.extent,
                        "brief": page.brief,
                        "key_actions": list(page.key_actions),
                        "navigates_to": list(page.navigates_to),
                        "required_states": list(page.required_states),
                        "status": page.status,
                    }
                    if page is not None
                    else None
                )
                style_drift = bool(
                    project.active_style_id
                    and board.is_page_level
                    and board.style_id != project.active_style_id
                )
                has_img = False
                if include_img and board.image_path:
                    encoded = _encode_inspect_image(
                        board.image_path,
                        max_side=1024,
                        with_grid=with_grid,
                        label=f"{board.id}:{board.name}",
                    )
                    if encoded is not None:
                        has_img = True
                        images.append(encoded)
                items.append(
                    {
                        "id": board.id,
                        "name": board.name,
                        "kind": board.kind,
                        "status": board.status,
                        "page_id": board.page_id,
                        "style_id": board.style_id,
                        "style_drift": style_drift,
                        "parent_id": board.parent_id,
                        "size": f"{board.width}x{board.height}",
                        "aspect_ratio": board.aspect_ratio,
                        "prompt": board.prompt[:600],
                        "feedback_pins": board.metadata.get("feedback_pins", []),
                        "semantic": board.semantic,
                        "page_contract": page_contract,
                        "outgoing_links": [
                            {
                                "id": l.id,
                                "label": l.label,
                                "target_artboard_id": l.target_artboard_id,
                                "target_screen_name": l.target_screen_name,
                                "bbox_pct": [l.x_pct, l.y_pct, l.w_pct, l.h_pct],
                            }
                            for l in outgoing
                        ],
                        "incoming_links": [
                            {
                                "id": l.id,
                                "source_artboard_id": l.source_artboard_id,
                                "label": l.label,
                                "trigger": l.trigger,
                            }
                            for l in incoming
                        ],
                        "children": [{"id": c.id, "name": c.name, "kind": c.kind} for c in children[:8]],
                        "image_attached": has_img,
                    }
                )
            return InspectResult(
                payload=_normalize_payload({"artboards": items, "images_attached": len(images)}),
                images=tuple(images),
            )

        if op == "inspect.prototype_flow":
            if not proj_id:
                raise ValueError("需要 project ID")
            flow = self.workbench.invoke("prototype.flow", {"project": proj_id})
            return InspectResult(payload=_normalize_payload(flow))

        if op == "inspect.assets":
            if not proj_id:
                raise ValueError("需要 project ID")
            cat = params.get("category")
            assets = repo.list_assets(proj_id)
            if cat:
                assets = [a for a in assets if a.category == cat]
            return InspectResult(
                payload={
                    "count": len(assets),
                    "assets": [
                        {
                            "id": a.id,
                            "name": a.name,
                            "category": a.category,
                            "size": f"{a.width}x{a.height}",
                            "transparent": bool(a.transparent_path),
                            "source_artboard_id": a.source_artboard_id,
                            "style_id": a.style_id,
                        }
                        for a in assets[:30]
                    ],
                }
            )

        if op == "inspect.playbook":
            return InspectResult(payload={"playbook": PLAYBOOK})

        if op == "inspect.screen_context":
            if not proj_id:
                raise ValueError("需要 project ID")
            target_ref = str(params.get("page_or_artboard") or "").strip()
            if not target_ref:
                raise ValueError("需要 page_or_artboard（页面 ID、页面名称或画板 ID）")
            graph = self._build_context_graph(proj_id)
            page_id = self._resolve_page_id(graph, target_ref)
            screen_slice = graph.screen_slice(page_id)
            include_img = bool(params.get("include_image", False))
            with_grid = bool(params.get("with_grid", False))
            image_attached = False
            if include_img and screen_slice.primary_artboard_id:
                board = graph.board_by_id.get(screen_slice.primary_artboard_id)
                if board and board.image_path:
                    encoded = _encode_inspect_image(
                        board.image_path,
                        max_side=1024,
                        with_grid=with_grid,
                        label=f"{board.id}:{board.name}",
                    )
                    if encoded is not None:
                        image_attached = True
                        images.append(encoded)
            payload = {
                **screen_slice.to_dict(),
                "image_attached": image_attached,
                "images_attached": len(images),
            }
            return InspectResult(payload=_normalize_payload(payload), images=tuple(images))

        if op == "inspect.flow_context":
            if not proj_id:
                raise ValueError("需要 project ID")
            graph = self._build_context_graph(proj_id)
            lint_report = DesignLinter().lint(graph.project, graph.pages, graph.flows)
            lint_summary = {
                "passed": lint_report.passed,
                "error_count": len(lint_report.errors),
                "warning_count": len(lint_report.warnings),
            }
            flow_ref = str(params.get("flow") or "").strip()
            if flow_ref:
                target_flow = self._resolve_flow(graph, flow_ref)
                flow_slice = graph.flow_slice(target_flow.id, lint_issues=lint_report.issues).to_dict()
                return InspectResult(
                    payload=_normalize_payload(
                        {
                            "project_id": proj_id,
                            "flow_count": 1,
                            "flow": flow_slice,
                            "lint_summary": lint_summary,
                        }
                    )
                )
            slices = [
                graph.flow_slice(f.id, lint_issues=lint_report.issues).to_dict()
                for f in graph.flows
            ]
            return InspectResult(
                payload=_normalize_payload(
                    {
                        "project_id": proj_id,
                        "flow_count": len(slices),
                        "flows": slices,
                        "lint_summary": lint_summary,
                        "lint_issues": [i.to_dict() for i in lint_report.issues],
                    }
                )
            )

        if op == "inspect.design_memory":
            if not proj_id:
                raise ValueError("需要 project ID")
            graph = self._build_context_graph(proj_id)
            memory = graph.design_memory_slice()
            compare_ids = [str(x).strip() for x in (params.get("compare_artboards") or []) if str(x).strip()][:4]
            seen_img_ids: set[str] = set()
            attached_images: list[dict[str, Any]] = []
            for bid in compare_ids:
                board = graph.board_by_id.get(bid)
                if board and board.image_path and bid not in seen_img_ids:
                    encoded = _encode_inspect_image(board.image_path, max_side=1024, label=f"{board.id}:{board.name}")
                    if encoded is not None:
                        seen_img_ids.add(bid)
                        images.append(encoded)
                        attached_images.append({"index": len(images), "artboard_id": board.id, "name": board.name, "role": "compare"})
            if bool(params.get("include_block_images", False)):
                for blk in graph.blocks:
                    if len(images) >= 4:
                        break
                    if blk.status == "canonical" and blk.reference_artboard_id and blk.reference_artboard_id not in seen_img_ids:
                        board = graph.board_by_id.get(blk.reference_artboard_id)
                        if board and board.image_path:
                            encoded = _encode_inspect_image(board.image_path, max_side=1024, label=f"block:{blk.name}:{board.id}")
                            if encoded is not None:
                                seen_img_ids.add(blk.reference_artboard_id)
                                images.append(encoded)
                                attached_images.append({"index": len(images), "artboard_id": board.id, "name": board.name, "role": "block", "block_name": blk.name})
            payload = {**memory, "images_attached": len(images), "attached_images": attached_images}
            return InspectResult(payload=_normalize_payload(payload), images=tuple(images))

        raise KeyError(f"未知检查工具: {op}")

    def _build_context_graph(self, proj_id: str) -> DesignContextGraph:
        repo = self.workbench.repo
        project = repo.get_project(proj_id)
        return DesignContextGraph(
            project,
            repo.list_pages(proj_id),
            repo.list_user_flows(proj_id),
            repo.list_styles(proj_id),
            repo.list_artboards(proj_id),
            repo.list_prototype_links(proj_id),
            blocks=repo.list_design_blocks(proj_id),
            reviews=repo.list_design_reviews(proj_id),
        )

    @staticmethod
    def _resolve_page_id(graph: DesignContextGraph, page_or_artboard: str) -> str:
        if page_or_artboard in graph.page_by_id:
            return page_or_artboard
        board = graph.board_by_id.get(page_or_artboard)
        if board is not None:
            if board.page_id and board.page_id in graph.page_by_id:
                return board.page_id
            for page in graph.pages:
                if page.primary_artboard_id == board.id:
                    return page.id
            raise ValueError(f"画板 {board.id} 未关联任何页面")
        needle = page_or_artboard.lower()
        for page in graph.pages:
            if page.name.strip().lower() == needle:
                return page.id
        raise KeyError(f"未找到页面或画板: {page_or_artboard}")

    @staticmethod
    def _resolve_flow(graph: DesignContextGraph, flow_ref: str):
        for flow in graph.flows:
            if flow.id == flow_ref:
                return flow
        needle = flow_ref.lower()
        for flow in graph.flows:
            if flow.name.strip().lower() == needle:
                return flow
        raise KeyError(f"未找到业务流: {flow_ref}")
