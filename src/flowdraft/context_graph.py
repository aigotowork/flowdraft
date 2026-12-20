"""Unified Design Context Graph & Context Resolver (v6 single graph-slicing engine)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .domain import (
    Artboard,
    DesignBlock,
    DesignReview,
    FlowTransition,
    Page,
    Project,
    PrototypeLink,
    StyleDNA,
    UserFlow,
)
from .linter import DesignLinter, LintIssue


@dataclass(frozen=True)
class RecommendedRef:
    role: str  # STYLE_ANCHOR | NAV_SHELL | COMPONENT_PATTERN | FLOW_PREDECESSOR
    artboard_id: str
    name: str
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "role": self.role,
            "artboard_id": self.artboard_id,
            "name": self.name,
            "reason": self.reason,
        }


@dataclass(frozen=True)
class ScreenContextSlice:
    page: dict[str, Any]
    primary_artboard_id: str | None
    state_artboard_ids: tuple[str, ...]
    incoming_transitions: tuple[dict[str, Any], ...]
    outgoing_transitions: tuple[dict[str, Any], ...]
    bound_links: tuple[dict[str, Any], ...]
    navigation_shells: tuple[dict[str, Any], ...]
    domain_entities: tuple[dict[str, Any], ...]
    recommended_refs: tuple[RecommendedRef, ...]
    design_blocks: tuple[dict[str, Any], ...] = ()
    open_reviews: tuple[dict[str, Any], ...] = ()
    active_decisions: tuple[dict[str, Any], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "page": self.page,
            "primary_artboard_id": self.primary_artboard_id,
            "state_artboard_ids": list(self.state_artboard_ids),
            "incoming_transitions": list(self.incoming_transitions),
            "outgoing_transitions": list(self.outgoing_transitions),
            "bound_links": list(self.bound_links),
            "navigation_shells": list(self.navigation_shells),
            "domain_entities": list(self.domain_entities),
            "design_blocks": list(self.design_blocks),
            "open_reviews": list(self.open_reviews),
            "active_decisions": list(self.active_decisions),
            "recommended_refs": [r.to_dict() for r in self.recommended_refs],
        }


@dataclass(frozen=True)
class FlowContextSlice:
    flow_id: str
    name: str
    goal: str
    priority: str
    entry_page_id: str | None
    involved_pages: tuple[dict[str, Any], ...]
    transitions_total: int
    grounded_transitions: int
    missing_transitions: tuple[dict[str, Any], ...]
    lint_issues: tuple[dict[str, Any], ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        return {
            "flow_id": self.flow_id,
            "name": self.name,
            "goal": self.goal,
            "priority": self.priority,
            "entry_page_id": self.entry_page_id,
            "involved_pages": list(self.involved_pages),
            "transitions_total": self.transitions_total,
            "grounded_transitions": self.grounded_transitions,
            "missing_transitions": list(self.missing_transitions),
            "lint_issues": list(self.lint_issues),
        }


class DesignContextGraph:
    """In-memory read-only graph indexing Concept, Entities, Shells, Flows, Pages, Artboards & Links."""

    def __init__(
        self,
        project: Project,
        pages: list[Page],
        flows: list[UserFlow],
        styles: list[StyleDNA],
        artboards: list[Artboard],
        links: list[PrototypeLink],
        blocks: list[DesignBlock] | None = None,
        reviews: list[DesignReview] | None = None,
    ):
        self.project = project
        self.pages = pages
        self.flows = flows
        self.styles = styles
        self.artboards = artboards
        self.links = links
        self.blocks = list(blocks or [])
        self.reviews = list(reviews or [])
        self.page_by_id = {p.id: p for p in pages}
        self.board_by_id = {b.id: b for b in artboards}
        self.active_style = next((s for s in styles if project.is_active_style(s.id)), None)
        self._spec = project.product_spec if isinstance(project.product_spec, dict) else {}

    def _transition_dict(self, tr: FlowTransition) -> dict[str, Any]:
        src = self.page_by_id.get(tr.source_page_id)
        tgt = self.page_by_id.get(tr.target_page_id) if tr.target_page_id else None
        return {
            "id": tr.id,
            "flow_id": tr.flow_id,
            "source_page_id": tr.source_page_id,
            "source_page_name": src.name if src else None,
            "target_page_id": tr.target_page_id,
            "target_page_name": tgt.name if tgt else None,
            "action_label": tr.action_label,
            "trigger": tr.trigger,
            "condition": tr.condition,
            "data_payload": list(tr.data_payload),
            "transition_kind": tr.transition_kind,
        }

    def _is_transition_grounded(self, tr: FlowTransition) -> bool:
        src_page = self.page_by_id.get(tr.source_page_id)
        if not src_page or not src_page.primary_artboard_id:
            return False
        tgt_page = self.page_by_id.get(tr.target_page_id) if tr.target_page_id else None
        for lnk in self.links:
            if lnk.source_artboard_id != src_page.primary_artboard_id:
                continue
            if tr.transition_id_matches(lnk) if hasattr(tr, "transition_id_matches") else (lnk.transition_id == tr.id):
                return True
            if tr.target_page_id and lnk.target_page_id == tr.target_page_id:
                return True
            if tgt_page and tgt_page.primary_artboard_id and lnk.target_artboard_id == tgt_page.primary_artboard_id:
                return True
            if tgt_page and lnk.target_screen_name and lnk.target_screen_name.strip().lower() == tgt_page.name.strip().lower():
                return True
        return False

    def _matching_blocks_for_page(self, page: Page | None) -> list[DesignBlock]:
        if not page or not self.blocks:
            return []
        bp = page.blueprint_model()
        used = {x.strip().lower() for x in (bp.used_blocks if bp else []) if x.strip()}
        bound = {x.strip().lower() for x in (bp.bound_entities if bp else []) if x.strip()}
        haystack = f"{page.name} {page.brief} {' '.join(page.key_actions)}".lower()
        matched: list[DesignBlock] = []
        for blk in self.blocks:
            if blk.status == "deprecated":
                continue
            is_explicit = blk.id.lower() in used or blk.name.strip().lower() in used
            is_entity_overlap = any(ent.strip().lower() in bound or ent.strip().lower() in haystack for ent in blk.bound_entities if ent.strip())
            if is_explicit or is_entity_overlap:
                matched.append(blk)
        matched.sort(key=lambda b: (0 if b.status == "canonical" else 1, 0 if b.reference_artboard_id else 1, b.name))
        return matched

    def resolve_references_for_page(self, page_id: str, *, limit: int = 4) -> tuple[RecommendedRef, ...]:
        """Deterministically select role-tagged visual references (STYLE_ANCHOR > NAV_SHELL > COMPONENT_PATTERN > FLOW_PREDECESSOR)."""
        refs: list[RecommendedRef] = []
        seen: set[str] = set()
        page = self.page_by_id.get(page_id)

        def _add(role: str, board: Artboard | None, reason: str) -> None:
            if not board or board.id in seen or board.is_archived or not board.image_path:
                return
            if page and board.id == page.primary_artboard_id:
                return
            if len(refs) >= limit:
                return
            seen.add(board.id)
            refs.append(RecommendedRef(role=role, artboard_id=board.id, name=board.name, reason=reason))

        if self.active_style:
            _add("STYLE_ANCHOR", self.board_by_id.get(self.active_style.anchor_artboard_id), "Active StyleDNA visual anchor")

        # Pick canonical DesignBlock visual truth artboards as COMPONENT_PATTERN references (higher specificity than generic NAV_SHELL)
        for blk in self._matching_blocks_for_page(page):
            if blk.status == "canonical" and blk.reference_artboard_id:
                _add(
                    "COMPONENT_PATTERN",
                    self.board_by_id.get(blk.reference_artboard_id),
                    f"Canonical business block '{blk.name}' ({blk.category})",
                )

        # Pick one reviewed/approved primary screen (preferably home) as NAV_SHELL reference
        nav_candidates = sorted(
            (
                p
                for p in self.pages
                if p.id != page_id and p.is_designed and p.primary_artboard_id in self.board_by_id
            ),
            key=lambda p: (0 if p.role == "home" else 1, 0 if p.is_approved else 1, p.created_at),
        )
        if nav_candidates:
            nav_board = self.board_by_id.get(nav_candidates[0].primary_artboard_id or "")
            _add("NAV_SHELL", nav_board, f"Navigation chrome reference from '{nav_candidates[0].name}'")

        # Pick direct flow predecessors as FLOW_PREDECESSOR references
        for flow in self.flows:
            for tr in flow.transitions:
                if tr.target_page_id == page_id and tr.source_page_id in self.page_by_id:
                    src_page = self.page_by_id[tr.source_page_id]
                    if src_page.primary_artboard_id:
                        _add(
                            "FLOW_PREDECESSOR",
                            self.board_by_id.get(src_page.primary_artboard_id),
                            f"Upstream screen in flow '{flow.name}' via '{tr.action_label}'",
                        )
        return tuple(refs)

    def screen_slice(self, page_id: str) -> ScreenContextSlice:
        page = self.page_by_id[page_id]
        incoming = tuple(
            self._transition_dict(tr)
            for flow in self.flows
            for tr in flow.transitions
            if tr.target_page_id == page_id
        )
        outgoing = tuple(
            self._transition_dict(tr)
            for flow in self.flows
            for tr in flow.transitions
            if tr.source_page_id == page_id
        )
        state_ids = tuple(
            b.id
            for b in self.artboards
            if b.kind == "state" and not b.is_archived and (b.page_id == page_id or (page.primary_artboard_id and b.parent_id == page.primary_artboard_id))
        )
        bound_links = tuple(
            {
                "id": l.id,
                "label": l.label,
                "target_page_id": l.target_page_id,
                "target_artboard_id": l.target_artboard_id,
                "target_screen_name": l.target_screen_name,
                "transition_id": l.transition_id,
            }
            for l in self.links
            if page.primary_artboard_id and l.source_artboard_id == page.primary_artboard_id
        )
        all_shells = [s for s in (self._spec.get("navigation_shells") or []) if isinstance(s, dict)]
        bp = page.blueprint_model()
        if bp and bp.shell_id:
            filtered_shells = [
                s for s in all_shells if str(s.get("id") or s.get("name") or "").strip() == bp.shell_id.strip()
            ]
            shells = tuple(filtered_shells or all_shells)
        else:
            shells = tuple(all_shells)
        matched_blocks_raw = self._matching_blocks_for_page(page)
        matched_blocks = tuple(
            {
                "id": b.id,
                "name": b.name,
                "category": b.category,
                "bound_entities": list(b.bound_entities),
                "slots": list(b.slots),
                "variants": list(b.variants),
                "usage_rules": b.usage_rules,
                "reference_artboard_id": b.reference_artboard_id,
                "status": b.status,
            }
            for b in matched_blocks_raw
        )
        # Scope domain_entities to entities relevant to this screen/blocks/transitions to keep screen_context compact.
        all_entities = [e for e in (self._spec.get("domain_entities") or []) if isinstance(e, dict)]
        entity_hints: set[str] = set()
        if bp:
            entity_hints.update(x.strip().lower() for x in bp.bound_entities if x.strip())
        for blk in matched_blocks_raw:
            entity_hints.update(x.strip().lower() for x in blk.bound_entities if x.strip())
        for tr in (*incoming, *outgoing):
            for pld in tr.get("data_payload") or []:
                if str(pld).strip():
                    entity_hints.add(str(pld).strip().lower())
        page_text = f"{page.name} {page.brief} {' '.join(page.key_actions)}".lower()
        scoped_entities = [
            e
            for e in all_entities
            if str(e.get("id") or "").strip().lower() in entity_hints
            or str(e.get("name") or "").strip().lower() in entity_hints
            or (str(e.get("name") or "").strip() and str(e.get("name")).strip().lower() in page_text)
        ]
        def _compact_entity(ent: dict[str, Any]) -> dict[str, Any]:
            return {
                "id": ent.get("id"),
                "name": ent.get("name"),
                "fields": [
                    f"{f.get('name', '')}{('=' + str(f['sample'])) if f.get('sample') else ''}"
                    for f in (ent.get("fields") or [])[:8]
                    if isinstance(f, dict) and f.get("name")
                ],
                **({"glossary_banned": list(ent["glossary_banned"])[:5]} if ent.get("glossary_banned") else {}),
            }

        entities = tuple(
            _compact_entity(e) for e in (scoped_entities[:5] if scoped_entities else all_entities[:5])
        )
        open_reviews = tuple(
            {
                "id": r.id,
                "author": r.author,
                "kind": r.kind,
                "severity": r.severity,
                "summary": r.summary,
                "rationale": r.rationale,
                "artboard_id": r.artboard_id,
                "x_pct": r.x_pct,
                "y_pct": r.y_pct,
            }
            for r in self.reviews
            if r.status == "open"
            and r.kind == "critique"
            and (r.page_id == page_id or (page.primary_artboard_id and r.artboard_id == page.primary_artboard_id))
        )
        active_decisions = tuple(
            {
                "id": r.id,
                "author": r.author,
                "kind": r.kind,
                "summary": r.summary,
                "rationale": r.rationale,
                "page_id": r.page_id,
            }
            for r in self.reviews
            if r.status == "open"
            and r.kind in {"decision", "preference", "directive"}
            and (r.page_id in (None, page_id))
        )
        return ScreenContextSlice(
            page={
                "id": page.id,
                "name": page.name,
                "module": page.module,
                "role": page.role,
                "extent": page.extent,
                "brief": page.brief,
                "key_actions": list(page.key_actions),
                "navigates_to": list(page.navigates_to),
                "required_states": list(page.required_states),
                "blueprint": page.blueprint,
                "status": page.status,
            },
            primary_artboard_id=page.primary_artboard_id,
            state_artboard_ids=state_ids,
            incoming_transitions=incoming,
            outgoing_transitions=outgoing,
            bound_links=bound_links,
            navigation_shells=shells,
            domain_entities=entities,
            design_blocks=matched_blocks,
            open_reviews=open_reviews,
            active_decisions=active_decisions,
            recommended_refs=self.resolve_references_for_page(page_id),
        )

    def flow_slice(self, flow_id: str, *, lint_issues: tuple[LintIssue, ...] = ()) -> FlowContextSlice:
        flow = next(f for f in self.flows if f.id == flow_id)
        involved = []
        for pid in flow.involved_page_ids:
            p = self.page_by_id.get(pid)
            if p:
                involved.append(
                    {
                        "id": p.id,
                        "name": p.name,
                        "status": p.status,
                        "primary_artboard_id": p.primary_artboard_id,
                    }
                )
        grounded = 0
        missing: list[dict[str, Any]] = []
        for tr in flow.transitions:
            if self._is_transition_grounded(tr):
                grounded += 1
            else:
                missing.append(self._transition_dict(tr))
        flow_lint = tuple(
            i.to_dict()
            for i in lint_issues
            if i.target_id == flow.id or i.target_id in set(flow.involved_page_ids)
        )
        return FlowContextSlice(
            flow_id=flow.id,
            name=flow.name,
            goal=flow.goal,
            priority=flow.priority,
            entry_page_id=flow.entry_page_id,
            involved_pages=tuple(involved),
            transitions_total=len(flow.transitions),
            grounded_transitions=grounded,
            missing_transitions=tuple(missing),
            lint_issues=flow_lint,
        )

    def impact_radius(
        self,
        *,
        entity_name: str | None = None,
        shell_id: str | None = None,
        flow_id: str | None = None,
    ) -> dict[str, Any]:
        """Compute minimal blast radius (affected pages & primary artboards) for targeted revalidation."""
        affected_page_ids: set[str] = set()
        if entity_name:
            needle = entity_name.strip().lower()
            for p in self.pages:
                if needle in f"{p.name} {p.brief} {' '.join(p.key_actions)}".lower():
                    affected_page_ids.add(p.id)
        if shell_id:
            for sh in self._spec.get("navigation_shells") or []:
                if isinstance(sh, dict) and str(sh.get("id") or sh.get("name")) == shell_id:
                    targets = {str(it.get("target_screen") or "").strip().lower() for it in (sh.get("items") or []) if isinstance(it, dict)}
                    for p in self.pages:
                        if p.name.strip().lower() in targets or p.role in {"home", "feed", "analytics", "profile"}:
                            affected_page_ids.add(p.id)
        if flow_id:
            flow = next((f for f in self.flows if f.id == flow_id), None)
            if flow:
                affected_page_ids.update(flow.involved_page_ids)
        affected_pages = [p for p in self.pages if p.id in affected_page_ids]
        affected_artboards = [p.primary_artboard_id for p in affected_pages if p.primary_artboard_id]
        return {
            "page_ids": [p.id for p in affected_pages],
            "page_names": [p.name for p in affected_pages],
            "artboard_ids": affected_artboards,
        }

    def design_memory_slice(self) -> dict[str, Any]:
        """One-hop project decision memory: canonical DesignBlocks, active decisions/directives, open critiques & multi-version candidates."""
        blocks = [
            {
                "id": b.id,
                "name": b.name,
                "category": b.category,
                "description": b.description,
                "bound_entities": list(b.bound_entities),
                "slots": list(b.slots),
                "variants": list(b.variants),
                "states": list(b.states),
                "usage_rules": b.usage_rules,
                "reference_artboard_id": b.reference_artboard_id,
                "status": b.status,
            }
            for b in self.blocks
        ]
        active_decisions = [
            {
                "id": r.id,
                "author": r.author,
                "kind": r.kind,
                "severity": r.severity,
                "summary": r.summary,
                "rationale": r.rationale,
                "page_id": r.page_id,
                "artboard_id": r.artboard_id,
                "block_id": r.block_id,
                "created_at": r.created_at,
            }
            for r in self.reviews
            if r.status == "open" and r.kind in {"decision", "preference", "directive"}
        ]
        open_critiques = [
            {
                "id": r.id,
                "author": r.author,
                "severity": r.severity,
                "summary": r.summary,
                "rationale": r.rationale,
                "page_id": r.page_id,
                "artboard_id": r.artboard_id,
                "block_id": r.block_id,
                "x_pct": r.x_pct,
                "y_pct": r.y_pct,
                "created_at": r.created_at,
            }
            for r in self.reviews
            if r.status == "open" and r.kind == "critique"
        ]
        version_groups: list[dict[str, Any]] = []
        for p in self.pages:
            versions = [
                {
                    "id": b.id,
                    "name": b.name,
                    "status": b.status,
                    "score": b.critique_score,
                    "is_primary": b.id == p.primary_artboard_id,
                }
                for b in self.artboards
                if b.page_id == p.id and b.kind != "state"
            ]
            if len(versions) >= 2:
                version_groups.append({"page_id": p.id, "page_name": p.name, "versions": versions})
        return {
            "project_id": self.project.id,
            "blocks_count": len(blocks),
            "blocks": blocks,
            "active_decisions_count": len(active_decisions),
            "active_decisions": active_decisions,
            "open_critiques_count": len(open_critiques),
            "open_critiques": open_critiques,
            "resolved_reviews_count": sum(1 for r in self.reviews if r.status in {"resolved", "superseded"}),
            "version_groups": version_groups,
        }

    def lint(self) -> dict[str, Any]:
        return DesignLinter().lint(self.project, self.pages, self.flows).to_dict()
