"""Dependency Staleness Graph & Compile Fingerprint Analyzer (ADR-015 / M30).

Computes deterministic upstream fingerprints for each logical Page so any mutation
to StyleDNA, PageBlueprint, DesignBlock, or DesignReview decisions immediately flags
affected primary artboards as stale and enables surgical incremental recompilation.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

from .domain import Artboard, DesignBlock, DesignReview, Page, Project, StyleDNA

REASON_LABELS: dict[str, str] = {
    "style_changed": "StyleDNA 风格/Token 已更新",
    "blueprint_changed": "页面蓝图或核心交互已变更",
    "block_changed": "引用的业务块(DesignBlock)契约或真源已更新",
    "decision_changed": "全局或本页设计决策(DesignReview)已更新",
}


def _short_hash(payload: Any) -> str:
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]


@dataclass(frozen=True)
class StaleArtboardItem:
    page_id: str
    page_name: str
    artboard_id: str
    reasons: tuple[str, ...]
    details: tuple[str, ...]
    stored_fingerprint: dict[str, str]
    current_fingerprint: dict[str, str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "page_id": self.page_id,
            "page_name": self.page_name,
            "artboard_id": self.artboard_id,
            "reasons": list(self.reasons),
            "details": list(self.details),
            "stored_fingerprint": dict(self.stored_fingerprint),
            "current_fingerprint": dict(self.current_fingerprint),
        }


@dataclass(frozen=True)
class StalenessReport:
    project_id: str
    total_designed: int
    fresh_count: int
    stale_count: int
    untracked_count: int
    items: tuple[StaleArtboardItem, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "project_id": self.project_id,
            "total_designed": self.total_designed,
            "fresh_count": self.fresh_count,
            "stale_count": self.stale_count,
            "untracked_count": self.untracked_count,
            "stale_artboard_ids": [item.artboard_id for item in self.items],
            "items": [item.to_dict() for item in self.items],
        }


class DesignStalenessAnalyzer:
    """Pure domain analyzer comparing stored compile fingerprints against live graph state."""

    @staticmethod
    def compute_fingerprint(
        *,
        page: Page,
        style: StyleDNA | None,
        blocks: list[DesignBlock],
        reviews: list[DesignReview],
    ) -> dict[str, str]:
        style_payload = (
            {
                "id": style.id,
                "anchor_artboard_id": style.anchor_artboard_id,
                "palette": list(style.palette),
                "tokens": style.tokens,
            }
            if style
            else None
        )
        page_payload = {
            "name": page.name,
            "brief": page.brief,
            "extent": page.extent,
            "key_actions": list(page.key_actions),
            "navigates_to": list(page.navigates_to),
            "blueprint": page.blueprint or {},
        }
        used_block_names: set[str] = set()
        if isinstance(page.blueprint, dict):
            for bn in page.blueprint.get("used_blocks") or []:
                if isinstance(bn, str) and bn.strip():
                    used_block_names.add(bn.strip().lower())
        relevant_blocks = [
            {
                "id": b.id,
                "name": b.name,
                "category": b.category,
                "description": b.description,
                "slots": list(b.slots),
                "variants": list(b.variants),
                "usage_rules": b.usage_rules,
                "reference_artboard_id": b.reference_artboard_id,
                "crop_bbox": b.crop_bbox,
                "crop_image_path": b.crop_image_path,
                "status": b.status,
            }
            for b in sorted(blocks, key=lambda item: item.id)
            if b.name.strip().lower() in used_block_names
        ]
        decision_kinds = {"decision", "preference", "directive"}
        relevant_decisions = [
            {
                "id": r.id,
                "kind": r.kind,
                "summary": r.summary,
                "rationale": r.rationale,
            }
            for r in sorted(reviews, key=lambda item: item.id)
            if r.status == "open"
            and r.kind in decision_kinds
            and (r.page_id is None or r.page_id == page.id)
        ]
        return {
            "style_hash": _short_hash(style_payload),
            "page_hash": _short_hash(page_payload),
            "blocks_hash": _short_hash(relevant_blocks),
            "decisions_hash": _short_hash(relevant_decisions),
        }

    def analyze(
        self,
        *,
        project: Project,
        pages: list[Page],
        artboards: list[Artboard],
        active_style: StyleDNA | None,
        blocks: list[DesignBlock],
        reviews: list[DesignReview],
    ) -> StalenessReport:
        board_by_id = {b.id: b for b in artboards}
        items: list[StaleArtboardItem] = []
        total_designed = 0
        fresh_count = 0
        untracked_count = 0

        for page in pages:
            if not page.primary_artboard_id:
                continue
            board = board_by_id.get(page.primary_artboard_id)
            if board is None or board.is_archived:
                continue
            total_designed += 1
            current = self.compute_fingerprint(
                page=page,
                style=active_style,
                blocks=blocks,
                reviews=reviews,
            )
            stored = dict(board.compile_fingerprint or {})
            if not stored:
                # Legacy artboards without compile_fingerprint: still flag explicit style_id drift.
                if active_style and board.style_id and board.style_id != active_style.id:
                    items.append(
                        StaleArtboardItem(
                            page_id=page.id,
                            page_name=page.name,
                            artboard_id=board.id,
                            reasons=("style_changed",),
                            details=(REASON_LABELS["style_changed"],),
                            stored_fingerprint=stored,
                            current_fingerprint=current,
                        )
                    )
                else:
                    untracked_count += 1
                continue

            reasons: list[str] = []
            details: list[str] = []
            checks = (
                ("style_hash", "style_changed"),
                ("page_hash", "blueprint_changed"),
                ("blocks_hash", "block_changed"),
                ("decisions_hash", "decision_changed"),
            )
            for key, reason in checks:
                if stored.get(key) != current.get(key):
                    reasons.append(reason)
                    details.append(REASON_LABELS[reason])
            if reasons:
                items.append(
                    StaleArtboardItem(
                        page_id=page.id,
                        page_name=page.name,
                        artboard_id=board.id,
                        reasons=tuple(reasons),
                        details=tuple(details),
                        stored_fingerprint=stored,
                        current_fingerprint=current,
                    )
                )
            else:
                fresh_count += 1

        return StalenessReport(
            project_id=project.id,
            total_designed=total_designed,
            fresh_count=fresh_count,
            stale_count=len(items),
            untracked_count=untracked_count,
            items=tuple(items),
        )
