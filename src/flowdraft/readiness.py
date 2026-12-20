"""Project readiness model: five quality gates (G1-G5) that turn project state into executable NextActions.

This is the single source of truth for "what should happen next" across CLI, HTTP, Web Studio and the
Design Copilot. Every NextAction carries the exact operation name and a validated payload so a user click
or an Agent tool call can execute it without re-deriving arguments.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .domain import Artboard, Asset, Deliverable, Page, Project, PrototypeLink, StyleDNA, UserFlow
from .linter import LintReport

PASSED = "passed"
PARTIAL = "partial"
BLOCKED = "blocked"

STAGE_BY_GATE: dict[str, str] = {
    "G1": "architecture",
    "G2": "style",
    "G3": "prototype",
    "G4": "states",
    "G5": "delivery",
}


@dataclass(frozen=True)
class NextAction:
    """One executable recommendation: operation in CATALOG + payload that the operation contract accepts."""

    operation: str
    reason: str
    payload: dict[str, Any] = field(default_factory=dict)
    gate: str = ""
    mode: str = "execute"

    def to_dict(self) -> dict[str, Any]:
        return {
            "operation": self.operation,
            "reason": self.reason,
            "payload": dict(self.payload),
            "gate": self.gate,
            "mode": self.mode,
        }


@dataclass(frozen=True)
class GateResult:
    key: str
    title: str
    status: str
    summary: str
    evidence: dict[str, Any] = field(default_factory=dict)
    next_actions: tuple[NextAction, ...] = ()
    progress: float | None = None

    @property
    def score(self) -> float:
        if self.status == PASSED:
            return 1.0
        if self.status == PARTIAL:
            return 0.5 if self.progress is None else max(0.05, min(0.95, self.progress))
        return 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "title": self.title,
            "status": self.status,
            "summary": self.summary,
            "evidence": self.evidence,
        }


@dataclass(frozen=True)
class FlowSliceReadiness:
    """Per-UserFlow vertical slice readiness (S1 Blueprint -> S2 Visual -> S3 States -> S4 Delivery)."""

    flow_id: str
    flow_name: str
    priority: str
    page_count: int
    s1_blueprint: str
    s2_visual: str
    s3_states: str
    s4_delivery: str
    completion: int
    missing_pages: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "flow_id": self.flow_id,
            "flow_name": self.flow_name,
            "priority": self.priority,
            "page_count": self.page_count,
            "s1_blueprint": self.s1_blueprint,
            "s2_visual": self.s2_visual,
            "s3_states": self.s3_states,
            "s4_delivery": self.s4_delivery,
            "completion": self.completion,
            "missing_pages": list(self.missing_pages),
        }


@dataclass(frozen=True)
class ProjectReadiness:
    gates: tuple[GateResult, ...]
    next_steps: tuple[NextAction, ...]
    flow_slices: tuple[FlowSliceReadiness, ...] = ()

    @property
    def completion(self) -> int:
        total = sum(_WEIGHTS.get(g.key, 10) for g in self.gates)
        if total <= 0:
            return 0
        earned = sum(_WEIGHTS.get(g.key, 10) * g.score for g in self.gates)
        return int(round(100.0 * earned / total))

    @property
    def current_stage(self) -> str:
        for g in self.gates:
            if g.status != PASSED:
                return STAGE_BY_GATE.get(g.key, "delivery")
        return "complete"

    def gate(self, key: str) -> GateResult:
        return next(g for g in self.gates if g.key == key)

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "completion": self.completion,
            "current_stage": self.current_stage,
            "gates": [g.to_dict() for g in self.gates],
        }
        if self.flow_slices:
            out["flow_slices"] = [s.to_dict() for s in self.flow_slices]
        return out


_WEIGHTS = {"G1": 15, "G2": 20, "G3": 25, "G4": 15, "G5": 25}

_PROTOTYPE_KINDS = {"screen", "state", "imported"}


def _quality_warnings(pages: list[Page], board_by_id: dict[str, Artboard]) -> list[dict[str, Any]]:
    """Primary artboards whose VLM critique score < 7.5, carry high issues, or fail contract grounding."""
    warnings: list[dict[str, Any]] = []
    for p in pages:
        if not p.is_designed or p.primary_artboard_id not in board_by_id:
            continue
        b = board_by_id[p.primary_artboard_id]
        if b.is_archived or not isinstance(b.semantic, dict):
            continue
        score = b.critique_score
        high_count = b.high_issues_count
        low_score = score is not None and score < 7.5
        missing_triggers = [str(t) for t in (b.semantic.get("missing_triggers") or []) if str(t).strip()]
        contract_violations = [str(v) for v in (b.semantic.get("contract_violations") or []) if str(v).strip()]
        if low_score or high_count > 0 or missing_triggers or contract_violations:
            critique = b.semantic.get("critique")
            issues = critique.get("issues") if isinstance(critique, dict) else None
            high_issues = [
                i for i in (issues or [])
                if isinstance(i, dict) and str(i.get("severity", "")).strip().lower() == "high"
            ]
            warnings.append({
                "page_id": p.id,
                "page_name": p.name,
                "artboard_id": b.id,
                "score": score,
                "high_issues_count": high_count,
                "top_issues": [str(i.get("problem")) for i in high_issues[:3] if i.get("problem")],
                "missing_triggers": missing_triggers[:6],
                "contract_violations": contract_violations[:6],
            })
    return warnings


def _pending_candidates(pages: list[Page], artboards: list[Artboard]) -> list[dict[str, Any]]:
    """Non-primary screen/state revisions belonging to a logical Page that await page.adopt."""
    page_by_id = {p.id: p for p in pages}
    pending: list[dict[str, Any]] = []
    for b in artboards:
        if b.status != "candidate" or b.kind != "screen" or not b.page_id:
            continue
        page = page_by_id.get(b.page_id)
        if page is None or page.primary_artboard_id == b.id:
            continue
        # Only revisions derived from the current primary (or screens of an undesigned Page) await page.adopt.
        if page.primary_artboard_id and b.parent_id != page.primary_artboard_id:
            continue
        pending.append({
            "artboard_id": b.id,
            "name": b.name,
            "kind": b.kind,
            "page_id": page.id,
            "page_name": page.name,
        })
    return pending


def _state_coverage(pages: list[Page], artboards: list[Artboard]) -> dict[str, Any]:
    live_states = [b for b in artboards if b.kind == "state" and not b.is_archived]
    covered_keys: dict[str, set[str]] = {}
    for st in live_states:
        key = st.state_key
        if not key:
            continue
        if st.page_id:
            covered_keys.setdefault(st.page_id, set()).add(key)
        if st.parent_id:
            covered_keys.setdefault(f"parent:{st.parent_id}", set()).add(key)
    missing: list[dict[str, Any]] = []
    required_total = 0
    covered_total = 0
    pattern_covered_total = 0
    primaries = 0
    full = 0
    for p in pages:
        if not p.is_designed:
            continue
        primaries += 1
        required, pattern_covered = p.artboard_required_states()
        pattern_covered_total += len(pattern_covered)
        have = set(covered_keys.get(p.id, set())) | set(covered_keys.get(f"parent:{p.primary_artboard_id}", set()))
        covered_keys_for_page = [key for key, _ in required if key in have]
        # Missing entries carry the original human wording so plan_states can write real copy from it.
        missing_states = [raw for key, raw in required if key not in have]
        required_total += len(required)
        covered_total += len(covered_keys_for_page)
        if missing_states:
            missing.append({
                "page_id": p.id,
                "page_name": p.name,
                "primary_artboard_id": p.primary_artboard_id,
                "missing": missing_states,
                "missing_keys": [key for key, _ in required if key not in have],
            })
        else:
            full += 1
    return {
        "pages_with_primary": primaries,
        "pages_with_full_states": full,
        "required_states": required_total,
        "covered_states": covered_total,
        "pattern_covered_states": pattern_covered_total,
        "missing": missing,
    }


class ProjectReadinessEvaluator:
    """Evaluates G1 Architecture -> G2 Style -> G3 Prototype loop -> G4 States -> G5 Delivery."""

    MAX_NEXT_STEPS = 6

    def evaluate(
        self,
        *,
        project: Project,
        pages: list[Page],
        styles: list[StyleDNA],
        active_style: StyleDNA | None,
        artboards: list[Artboard],
        links: list[PrototypeLink],
        assets: list[Asset],
        deliverables: list[Deliverable],
        flow: dict[str, Any],
        style_drift: list[dict[str, Any]],
        flows: list[UserFlow] | None = None,
        lint_report: LintReport | None = None,
    ) -> ProjectReadiness:
        board_by_id = {b.id: b for b in artboards}
        gates = (
            self._gate_architecture(project, pages, flows=flows, lint_report=lint_report),
            self._gate_style(project, active_style, pages, artboards, style_drift),
            self._gate_prototype(project, pages, active_style, board_by_id, flow),
            self._gate_states(project, pages, artboards, active_style),
            self._gate_delivery(project, pages, artboards, links, assets, deliverables, flow),
        )
        slices = self._evaluate_flow_slices(flows or [], pages, artboards, deliverables, lint_report)
        # Attach the active_style prerequisite: prototype actions only make sense once a style exists.
        return ProjectReadiness(gates=gates, next_steps=self._ordered_steps(gates), flow_slices=slices)

    @staticmethod
    def _evaluate_flow_slices(
        flows: list[UserFlow],
        pages: list[Page],
        artboards: list[Artboard],
        deliverables: list[Deliverable],
        lint_report: LintReport | None,
    ) -> tuple[FlowSliceReadiness, ...]:
        if not flows:
            return ()
        page_by_id = {p.id: p for p in pages}
        has_proto_export = any(d.kind == "prototype" for d in deliverables)
        slices: list[FlowSliceReadiness] = []
        for flw in flows:
            pids = flw.involved_page_ids
            slice_pages = [page_by_id[pid] for pid in pids if pid in page_by_id]
            flow_lint_errors = (
                sum(1 for i in lint_report.errors if i.target_id == flw.id or i.target_id in set(pids))
                if lint_report
                else 0
            )
            s1 = PASSED if (slice_pages and flow_lint_errors == 0) else (PARTIAL if slice_pages else BLOCKED)
            missing_pages = tuple(p.name for p in slice_pages if not p.is_designed)
            designed_cnt = len(slice_pages) - len(missing_pages)
            if not slice_pages or designed_cnt == 0:
                s2 = BLOCKED
            elif not missing_pages:
                s2 = PASSED
            else:
                s2 = PARTIAL
            cov = _state_coverage(slice_pages, artboards)
            if cov["pages_with_primary"] == 0:
                s3 = BLOCKED
            elif not cov["missing"]:
                s3 = PASSED
            else:
                s3 = PARTIAL
            s4 = PASSED if (has_proto_export and s2 == PASSED) else (PARTIAL if has_proto_export else BLOCKED)
            score_map = {PASSED: 1.0, PARTIAL: 0.5, BLOCKED: 0.0}
            comp = int(round(100.0 * (score_map[s1] * 0.2 + score_map[s2] * 0.4 + score_map[s3] * 0.2 + score_map[s4] * 0.2)))
            slices.append(
                FlowSliceReadiness(
                    flow_id=flw.id,
                    flow_name=flw.name,
                    priority=flw.priority,
                    page_count=len(slice_pages),
                    s1_blueprint=s1,
                    s2_visual=s2,
                    s3_states=s3,
                    s4_delivery=s4,
                    completion=comp,
                    missing_pages=missing_pages,
                )
            )
        return tuple(slices)

    # ---- G1 Architecture ----

    @staticmethod
    def _gate_architecture(
        project: Project,
        pages: list[Page],
        *,
        flows: list[UserFlow] | None = None,
        lint_report: LintReport | None = None,
    ) -> GateResult:
        has_spec = project.has_product_spec
        spec = project.product_spec or {}
        actions: list[NextAction] = []
        if not has_spec:
            status = BLOCKED
            summary = "尚未定义结构化产品规格（ProductSpec 与站点地图）"
            actions.append(
                NextAction(
                    operation="ai.plan_product",
                    reason="先把一句想法编译为结构化 ProductSpec 并自动建立 Page 站点地图",
                    payload={"project": project.id, "idea": project.brief},
                    gate="G1",
                )
            )
        elif not pages:
            status = PARTIAL
            summary = "已有 ProductSpec，但尚未建立一等 Page 站点地图"
            actions.append(
                NextAction(
                    operation="ai.plan_sitemap",
                    reason="梳理完整站点地图并同步为一等 Page 节点",
                    payload={"project": project.id, "sync_to_project": True},
                    gate="G1",
                )
            )
        else:
            status = PASSED
            summary = f"产品规格就绪：{len(pages)} 个逻辑页面"
        return GateResult(
            key="G1",
            title="架构定义",
            status=status,
            summary=summary,
            evidence={
                "has_product_spec": has_spec,
                "page_count": len(pages),
                "module_count": len(spec.get("modules") or []) if isinstance(spec, dict) else 0,
                "flow_count": len(flows or []),
                "lint_errors": len(lint_report.errors) if lint_report else 0,
                "lint_warnings": len(lint_report.warnings) if lint_report else 0,
            },
            next_actions=tuple(actions),
        )

    # ---- G2 Style ----

    @staticmethod
    def _gate_style(
        project: Project,
        active_style: StyleDNA | None,
        pages: list[Page],
        artboards: list[Artboard],
        style_drift: list[dict[str, Any]],
    ) -> GateResult:
        explorations = [
            b for b in artboards if b.kind == "exploration" and not b.is_archived
        ]
        actions: list[NextAction] = []
        progress: float | None = None
        if active_style is None:
            status = BLOCKED
            summary = "尚未锚定 StyleDNA 视觉风格"
            if explorations:
                pick = next((b for b in explorations if b.is_pinned), explorations[0])
                exploration_ids = [b.id for b in explorations]
                reason = (
                    f"先看图对比 {len(explorations)} 个探索方向（{', '.join(exploration_ids)}），择优锚定最契合产品气质的一张为 StyleDNA 并提炼 DesignTokens（切勿盲选第 1 张）"
                    if len(explorations) > 1
                    else "确认探索方向的视觉效果后锚定为 StyleDNA 并提炼 DesignTokens"
                )
                actions.append(
                    NextAction(
                        operation="studio.anchor",
                        reason=reason,
                        payload={"project": project.id, "artboard": pick.id, "analyze": True},
                        gate="G2",
                        mode="decide",
                    )
                )
            else:
                actions.append(
                    NextAction(
                        operation="ai.plan_explore",
                        reason="先发散 3 个正交视觉方向，找到产品的视觉基调",
                        payload={"project": project.id, "count": 3, "execute_generation": True},
                        gate="G2",
                    )
                )
        elif not active_style.has_tokens:
            status = PARTIAL
            progress = 0.45
            summary = f"StyleDNA「{active_style.name}」已锚定，但尚未提炼结构化 DesignTokens"
            actions.append(
                NextAction(
                    operation="ai.analyze_style",
                    reason="用 VLM 从风格锚点图提炼色板角色、字阶与间距规范，注入后续全部生成",
                    payload={"project": project.id, "artboard": active_style.anchor_artboard_id},
                    gate="G2",
                )
            )
        elif style_drift:
            status = PARTIAL
            designed = sum(1 for p in pages if p.is_designed)
            progress = 0.5 + 0.45 * (1.0 - min(1.0, len(style_drift) / max(designed, 1)))
            summary = f"{len(style_drift)} 个页面的主版本仍停留在旧风格"
            # Cheapest path first: pages that already have a candidate rendered in the active style.
            adoptable = [d for d in style_drift if d.get("active_candidates")]
            for d in adoptable[:2]:
                actions.append(
                    NextAction(
                        operation="page.adopt",
                        reason=f"「{d['page_name']}」已有符合当前 StyleDNA 的候选版本，先对比确认无退化后采纳为主版本即可消除漂移",
                        payload={"artboard": d["active_candidates"][0], "page": d["page_id"]},
                        gate="G2",
                        mode="review",
                    )
                )
            # Remaining drifted pages are redrawn together in one 4K batch (up to 4) and adopted.
            redraw = [d for d in style_drift if not d.get("active_candidates")]
            if redraw:
                batch = redraw[:4]
                names = "、".join(f"「{d['page_name']}」" for d in batch)
                actions.append(
                    NextAction(
                        operation="studio.batch_transform",
                        reason=(
                            f"{names} 落后于当前 StyleDNA：一次 4K 合图批量重绘为当前风格并自动采纳为主版本"
                            "（若这些页面已是期望效果，可由用户用 studio.accept_style 接受为同风格）"
                        ),
                        payload={
                            "project": project.id,
                            "artboards": [d["artboard_id"] for d in batch],
                            "change": "按当前 active StyleDNA 统一重绘视觉风格，保持信息结构、文案与功能不变",
                            "mode": "sheet",
                            "adopt": True,
                        },
                        gate="G2",
                    )
                )
        else:
            status = PASSED
            summary = f"StyleDNA「{active_style.name}」已锚定并含完整 DesignTokens"
        return GateResult(
            key="G2",
            title="风格锚定",
            status=status,
            summary=summary,
            evidence={
                "active_style_id": active_style.id if active_style else None,
                "has_tokens": active_style.has_tokens if active_style else False,
                "exploration_count": len(explorations),
                "exploration_ids": [b.id for b in explorations],
                "requires_visual_choice": active_style is None and len(explorations) > 1,
                "drift_pages": len(style_drift),
                "drifted": [
                    {
                        "page_id": d["page_id"],
                        "page_name": d["page_name"],
                        "artboard_id": d["artboard_id"],
                        "artboard_style_id": d.get("artboard_style_id"),
                        "active_candidates": list(d.get("active_candidates") or []),
                    }
                    for d in style_drift[:12]
                ],
            },
            next_actions=tuple(actions),
            progress=progress,
        )

    # ---- G3 Prototype loop ----

    @staticmethod
    def _gate_prototype(
        project: Project,
        pages: list[Page],
        active_style: StyleDNA | None,
        board_by_id: dict[str, Artboard],
        flow: dict[str, Any],
    ) -> GateResult:
        primaries = [
            (p, board_by_id[p.primary_artboard_id])
            for p in pages
            if p.is_designed and p.primary_artboard_id in board_by_id
            and not board_by_id[p.primary_artboard_id].is_archived
        ]
        pending = _pending_candidates(pages, list(board_by_id.values()))
        undesigned = [p for p in pages if not p.is_designed]
        unanalyzed = [(p, b) for p, b in primaries if not b.semantic]
        unresolved = flow.get("unresolved_screens") or []
        flow_links = flow.get("links") or []
        bound_links = [l for l in flow_links if l.target_artboard_id]
        screens = flow.get("screens") or []
        page_names = {p.name.strip().lower() for p in pages}
        unresolved_without_page = [n for n in unresolved if n.strip().lower() not in page_names]

        actions: list[NextAction] = []
        progress: float | None = None
        if not primaries:
            status = BLOCKED
            summary = "尚无页面的主视觉原型"
            if active_style is not None:
                planned = [p.id for p in pages if not p.primary_artboard_id][:3] or [p.id for p in pages][:3]
                if planned:
                    actions.append(
                        NextAction(
                            operation="ai.plan_prototype",
                            reason=f"为 {len(planned)} 个待设计页面生成符合当前 StyleDNA 的高保真主视觉原型",
                            payload={"project": project.id, "pages": planned, "execute_generation": True},
                            gate="G3",
                        )
                    )
        elif unanalyzed or pending or unresolved or undesigned or not bound_links:
            status = PARTIAL
            page_total = max(len(pages), 1)
            designed_ratio = (len(pages) - len(undesigned)) / page_total
            analyzed_ratio = (len(primaries) - len(unanalyzed)) / page_total
            closed = not pending and not unresolved and bool(bound_links)
            progress = 0.3 + 0.6 * ((designed_ratio + analyzed_ratio + (1.0 if closed else 0.0)) / 3.0)
            parts = []
            if unanalyzed:
                parts.append(f"{len(unanalyzed)} 个主画板未做 VLM 语义解析")
            if pending:
                parts.append(f"{len(pending)} 个迭代候选版本待采纳")
            if undesigned:
                parts.append(f"{len(undesigned)} 个页面尚未生成主原型")
            if unresolved:
                parts.append(f"{len(unresolved)} 个跳转目标页面缺失")
            if not bound_links:
                parts.append("尚无已绑定的可点击热区")
            summary = "原型闭环待完善：" + "；".join(parts)
            if active_style is not None:
                for p, b in unanalyzed[:1]:
                    actions.append(
                        NextAction(
                            operation="ai.analyze_artboard",
                            reason=f"解析「{p.name}」的组件、可点击热区与 UX 评审，并同步跳转图",
                            payload={"artboard": b.id, "sync_links": True},
                            gate="G3",
                        )
                    )
                for cand in pending[:2]:
                    actions.append(
                        NextAction(
                            operation="page.adopt",
                            reason=f"先看图对比当前主版本与迭代候选「{cand['name']}」，确认更优后采纳为「{cand['page_name']}」的主版本并自动重绑跳转热区",
                            payload={"artboard": cand["artboard_id"], "page": cand["page_id"]},
                            gate="G3",
                            mode="review",
                        )
                    )
                if undesigned:
                    unresolved_norm = {n.strip().lower() for n in unresolved}
                    ordered = sorted(
                        undesigned,
                        key=lambda p: (0 if p.name.strip().lower() in unresolved_norm else 1),
                    )
                    batch = [p.id for p in ordered[:3]]
                    names = "、".join(f"「{p.name}」" for p in ordered[:3])
                    actions.append(
                        NextAction(
                            operation="ai.plan_prototype",
                            reason=f"为尚未生成主原型的页面 {names} 生成符合当前 StyleDNA 的高保真原型并绑定主版本",
                            payload={"project": project.id, "pages": batch, "execute_generation": True},
                            gate="G3",
                        )
                    )
                if unresolved and unresolved_without_page:
                    # Hotspots point at screens that exist neither as Artboards nor as Pages: make them real
                    # planned Pages (then the next cycle generates them) or let the user/Agent unbind them.
                    targets = unresolved_without_page[:8]
                    actions.append(
                        NextAction(
                            operation="prototype.link_resolve",
                            reason=f"为热区指向但站点地图中不存在的目标（{'、'.join(targets)}）补建 Page；若不想要这些页面，可用 mode=unbind 移除无效热区",
                            payload={"project": project.id, "mode": "create_pages", "targets": targets},
                            gate="G3",
                        )
                    )
        else:
            status = PASSED
            summary = f"原型闭环就绪：{len(primaries)} 个主页面、{len(bound_links)} 个已绑定热区"
        quality_warnings = _quality_warnings(pages, board_by_id)
        if active_style is not None and quality_warnings:
            pending_parent_ids = {
                b.parent_id
                for b in board_by_id.values()
                if b.status == "candidate" and b.kind == "screen" and b.parent_id
            }
            for w in quality_warnings[:1]:
                aid = str(w["artboard_id"])
                if aid in pending_parent_ids:
                    continue
                fix_parts: list[str] = []
                if w.get("missing_triggers"):
                    fix_parts.append(f"补齐漏画交互入口：{'; '.join(w['missing_triggers'][:3])}")
                if w.get("contract_violations"):
                    fix_parts.append(f"修正契约违规：{'; '.join(w['contract_violations'][:3])}")
                if w.get("top_issues"):
                    fix_parts.append(f"解决高危问题：{'; '.join(w['top_issues'][:2])}")
                if not fix_parts and w.get("score") is not None and float(w["score"]) < 7.5:
                    fix_parts.append(f"当前 VLM 评分 {w['score']} < 7.5，按评审建议优化层级与视觉质量")
                if fix_parts:
                    actions.append(
                        NextAction(
                            operation="ai.plan_iterate",
                            reason=f"「{w['page_name']}」存在契约或质量缺口：{'；'.join(fix_parts[:2])}（精修后对比采纳）",
                            payload={
                                "artboard": aid,
                                "idea": "；".join(fix_parts),
                                "execute_generation": True,
                            },
                            gate="G3",
                            mode="review",
                        )
                    )
        return GateResult(
            key="G3",
            title="原型闭环",
            status=status,
            summary=summary,
            evidence={
                "primary_screens": len(primaries),
                "analyzed_primaries": len(primaries) - len(unanalyzed),
                "undesigned_pages": [{"id": p.id, "name": p.name} for p in undesigned[:10]],
                "flow_screens": len(screens),
                "links": len(flow_links),
                "bound_links": len(bound_links),
                "unresolved_screens": list(unresolved)[:10],
                "unresolved_without_page": unresolved_without_page[:10],
                "pending_candidates": pending,
                "quality_warnings": quality_warnings,
            },
            next_actions=tuple(actions),
            progress=progress,
        )

    # ---- G4 States ----

    @staticmethod
    def _gate_states(
        project: Project,
        pages: list[Page],
        artboards: list[Artboard],
        active_style: StyleDNA | None,
    ) -> GateResult:
        cov = _state_coverage(pages, artboards)
        actions: list[NextAction] = []
        progress: float | None = None
        if cov["pages_with_primary"] == 0:
            status = BLOCKED
            summary = "尚无主页面，暂无法评估状态完整度"
        elif cov["missing"]:
            status = PARTIAL
            covered_ratio = cov["covered_states"] / max(cov["required_states"], 1)
            progress = 0.3 + 0.6 * covered_ratio
            first = cov["missing"][0]
            missing_total = sum(len(m["missing"]) for m in cov["missing"])
            summary = (
                f"{len(cov['missing'])} 个页面共缺 {missing_total} 项交互状态，"
                f"如「{first['page_name']}」缺 {len(first['missing'])} 项"
            )
            if active_style is not None:
                actions.append(
                    NextAction(
                        operation="ai.plan_states",
                        reason=f"为「{first['page_name']}」补齐 {len(first['missing'])} 个交互状态并生成画板",
                        payload={
                            "artboard": first["primary_artboard_id"],
                            "states": first["missing"][:3],
                            "execute_generation": True,
                        },
                        gate="G4",
                    )
                )
        else:
            status = PASSED
            summary = f"{cov['pages_with_full_states']} 个主页面已覆盖全部必需状态"
        return GateResult(
            key="G4",
            title="状态完整度",
            status=status,
            summary=summary,
            evidence={**cov, "missing": cov["missing"][:6]},
            next_actions=tuple(actions),
            progress=progress,
        )

    # ---- G5 Delivery ----

    @staticmethod
    def _gate_delivery(
        project: Project,
        pages: list[Page],
        artboards: list[Artboard],
        links: list[PrototypeLink],
        assets: list[Asset],
        deliverables: list[Deliverable],
        flow: dict[str, Any],
    ) -> GateResult:
        proto_deliverables = [d for d in deliverables if d.kind == "prototype"]
        asset_deliverables = [d for d in deliverables if d.kind == "assets"]
        latest = proto_deliverables[-1] if proto_deliverables else None
        actions: list[NextAction] = []
        progress: float | None = None
        primaries = [p for p in pages if p.is_designed]
        pending = _pending_candidates(pages, artboards)
        unresolved = flow.get("unresolved_screens") or []
        if latest is None:
            status = BLOCKED
            summary = "尚未导出可点击原型交付包"
            if primaries:
                actions.append(
                    NextAction(
                        operation="prototype.export",
                        reason="导出离线可点击原型 HTML、Design Tokens CSS 与研发交付规范 JSON",
                        payload={"project": project.id},
                        gate="G5",
                    )
                )
        elif pending or unresolved:
            status = PARTIAL
            progress = 0.85
            summary = "已导出过原型交付包，但项目有了新的候选版本或未闭合跳转，需要重新导出"
            actions.append(
                NextAction(
                    operation="prototype.export",
                    reason="采纳/补齐变更后重新导出最新原型交付包",
                    payload={"project": project.id},
                    gate="G5",
                )
            )
        else:
            status = PASSED
            summary = "原型交付包已导出且与当前主版本一致"
        return GateResult(
            key="G5",
            title="交付",
            status=status,
            summary=summary,
            evidence={
                "prototype_export_id": latest.export_id if latest else None,
                "prototype_exports": len(proto_deliverables),
                "asset_exports": len(asset_deliverables),
                "assets_count": len(assets),
                "links_count": len(links),
            },
            next_actions=tuple(actions),
            progress=progress,
        )

    # ---- Ordered, deduplicated next actions ----

    def _ordered_steps(self, gates: tuple[GateResult, ...]) -> tuple[NextAction, ...]:
        steps: list[NextAction] = []
        seen: set[tuple[str, str]] = set()
        for gate in gates:
            for action in gate.next_actions:
                key = (action.operation, str(sorted(action.payload.items())))
                if key in seen:
                    continue
                seen.add(key)
                steps.append(action)
                if len(steps) >= self.MAX_NEXT_STEPS:
                    return tuple(steps)
        return tuple(steps)
