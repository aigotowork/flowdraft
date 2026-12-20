"""Project-level immutable DesignSnapshot capture, structural+visual Diff & handoff-diff.md compiler (ADR-015 / M32)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .domain import Artboard, DesignBlock, Page, Project, StyleDNA, UserFlow


@dataclass(frozen=True) 
class SnapshotDiffReport:
    base_label: str
    target_label: str
    style_changed: bool
    style_diff: dict[str, Any]
    pages_added: tuple[dict[str, Any], ...]
    pages_removed: tuple[dict[str, Any], ...]
    pages_modified: tuple[dict[str, Any], ...]
    visual_primary_changed: tuple[dict[str, Any], ...]
    blocks_changed: tuple[dict[str, Any], ...]
    flows_changed: tuple[dict[str, Any], ...]
    markdown: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "base_label": self.base_label,
            "target_label": self.target_label,
            "style_changed": self.style_changed,
            "style_diff": dict(self.style_diff),
            "pages_added": list(self.pages_added),
            "pages_removed": list(self.pages_removed),
            "pages_modified": list(self.pages_modified),
            "visual_primary_changed": list(self.visual_primary_changed),
            "blocks_changed": list(self.blocks_changed),
            "flows_changed": list(self.flows_changed),
            "has_changes": bool(
                self.style_changed
                or self.pages_added
                or self.pages_removed
                or self.pages_modified
                or self.visual_primary_changed
                or self.blocks_changed
                or self.flows_changed
            ),
            "markdown": self.markdown,
        }


class DesignSnapshotEngine:
    """Pure domain engine for capturing immutable project baselines and computing structural+visual diffs."""

    @staticmethod
    def capture(
        *,
        project: Project,
        active_style: StyleDNA | None,
        pages: list[Page],
        flows: list[UserFlow],
        blocks: list[DesignBlock],
        artboards: list[Artboard],
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        board_by_id = {b.id: b for b in artboards}
        payload: dict[str, Any] = {
            "project": {
                "id": project.id,
                "name": project.name,
                "platform": project.platform,
                "brief": project.brief,
                "active_style_id": project.active_style_id,
            },
            "active_style": (
                {
                    "id": active_style.id,
                    "name": active_style.name,
                    "anchor_artboard_id": active_style.anchor_artboard_id,
                    "palette": list(active_style.palette),
                    "rules": active_style.rules,
                }
                if active_style
                else None
            ),
            "pages": [
                {
                    "id": p.id,
                    "name": p.name,
                    "module": p.module,
                    "role": p.role,
                    "extent": p.extent,
                    "brief": p.brief,
                    "key_actions": list(p.key_actions),
                    "navigates_to": list(p.navigates_to),
                    "required_states": list(p.required_states),
                    "status": p.status,
                    "primary_artboard_id": p.primary_artboard_id,
                    "primary_image_path": (
                        board_by_id[p.primary_artboard_id].image_path
                        if p.primary_artboard_id and p.primary_artboard_id in board_by_id
                        else None
                    ),
                    "blueprint": p.blueprint,
                }
                for p in pages
            ],
            "flows": [
                {
                    "id": fl.id,
                    "name": fl.name,
                    "goal": fl.goal,
                    "priority": fl.priority,
                    "entry_page_id": fl.entry_page_id,
                    "transitions": [
                        {
                            "source_page_id": tr.source_page_id,
                            "target_page_id": tr.target_page_id,
                            "action_label": tr.action_label,
                            "condition": tr.condition,
                            "transition_kind": tr.transition_kind,
                        }
                        for tr in fl.transitions
                    ],
                }
                for fl in flows
            ],
            "blocks": [
                {
                    "id": blk.id,
                    "name": blk.name,
                    "category": blk.category,
                    "description": blk.description,
                    "bound_entities": list(blk.bound_entities),
                    "slots": list(blk.slots),
                    "variants": list(blk.variants),
                    "states": list(blk.states),
                    "usage_rules": blk.usage_rules,
                    "reference_artboard_id": blk.reference_artboard_id,
                    "crop_bbox": blk.crop_bbox,
                    "crop_image_path": blk.crop_image_path,
                    "status": blk.status,
                }
                for blk in blocks
            ],
        }
        summary = {
            "pages_total": len(pages),
            "pages_designed": sum(1 for p in pages if p.primary_artboard_id),
            "flows_total": len(flows),
            "blocks_total": len(blocks),
            "active_style_id": project.active_style_id,
        }
        return payload, summary

    @classmethod
    def diff(
        cls,
        *,
        base_label: str,
        base_payload: dict[str, Any],
        target_label: str,
        target_payload: dict[str, Any],
    ) -> SnapshotDiffReport:
        base_style = base_payload.get("active_style")
        target_style = target_payload.get("active_style")
        style_changed = base_style != target_style
        style_diff = {
            "from": base_style.get("name") if isinstance(base_style, dict) else None,
            "to": target_style.get("name") if isinstance(target_style, dict) else None,
            "from_palette": base_style.get("palette", []) if isinstance(base_style, dict) else [],
            "to_palette": target_style.get("palette", []) if isinstance(target_style, dict) else [],
        }

        base_pages = {p["id"]: p for p in base_payload.get("pages") or []}
        target_pages = {p["id"]: p for p in target_payload.get("pages") or []}

        pages_added = [{"id": pid, "name": p["name"], "module": p.get("module", "")} for pid, p in target_pages.items() if pid not in base_pages]
        pages_removed = [{"id": pid, "name": p["name"], "module": p.get("module", "")} for pid, p in base_pages.items() if pid not in target_pages]
        pages_modified: list[dict[str, Any]] = []
        visual_primary_changed: list[dict[str, Any]] = []

        for pid, tp in target_pages.items():
            bp = base_pages.get(pid)
            if bp is None:
                continue
            changed_fields = [
                k
                for k in ("name", "brief", "extent", "key_actions", "navigates_to", "required_states", "blueprint", "status")
                if bp.get(k) != tp.get(k)
            ]
            if changed_fields:
                pages_modified.append({"id": pid, "name": tp["name"], "changed_fields": changed_fields})
            if bp.get("primary_artboard_id") != tp.get("primary_artboard_id"):
                visual_primary_changed.append(
                    {
                        "page_id": pid,
                        "page_name": tp["name"],
                        "from_artboard_id": bp.get("primary_artboard_id"),
                        "to_artboard_id": tp.get("primary_artboard_id"),
                    }
                )

        base_blocks = {b["id"]: b for b in base_payload.get("blocks") or []}
        target_blocks = {b["id"]: b for b in target_payload.get("blocks") or []}
        blocks_changed: list[dict[str, Any]] = []
        for bid, tb in target_blocks.items():
            bb = base_blocks.get(bid)
            if bb is None:
                blocks_changed.append({"id": bid, "name": tb["name"], "change": "added"})
            elif bb != tb:
                blocks_changed.append({"id": bid, "name": tb["name"], "change": "modified"})
        for bid, bb in base_blocks.items():
            if bid not in target_blocks:
                blocks_changed.append({"id": bid, "name": bb["name"], "change": "removed"})

        base_flows = {f["id"]: f for f in base_payload.get("flows") or []}
        target_flows = {f["id"]: f for f in target_payload.get("flows") or []}
        flows_changed: list[dict[str, Any]] = []
        for fid, tf in target_flows.items():
            bf = base_flows.get(fid)
            if bf is None:
                flows_changed.append({"id": fid, "name": tf["name"], "change": "added"})
            elif bf != tf:
                flows_changed.append({"id": fid, "name": tf["name"], "change": "modified"})
        for fid, bf in base_flows.items():
            if fid not in target_flows:
                flows_changed.append({"id": fid, "name": bf["name"], "change": "removed"})

        md_lines: list[str] = [
            f"# Design Handoff Diff: `{base_label}` → `{target_label}`",
            "",
            f"- **StyleDNA 变更**：{'是' if style_changed else '否'}{f' ({style_diff["from"]} → {style_diff["to"]})' if style_changed else ''}",
            f"- **页面变更**：+{len(pages_added)} 新增 / -{len(pages_removed)} 删除 / {len(pages_modified)} 规格变更 / {len(visual_primary_changed)} 主视觉替换",
            f"- **业务块变更**：{len(blocks_changed)} 项；**用户流程变更**：{len(flows_changed)} 项",
            "",
        ]
        if pages_added:
            md_lines.append("## 新增页面")
            md_lines.extend(f"- `{p['id']}` **{p['name']}** ({p['module']})" for p in pages_added)
            md_lines.append("")
        if pages_modified:
            md_lines.append("## 页面规格变更")
            md_lines.extend(f"- `{p['id']}` **{p['name']}**：变更字段 `{', '.join(p['changed_fields'])}`" for p in pages_modified)
            md_lines.append("")
        if visual_primary_changed:
            md_lines.append("## 主视觉版本替换")
            md_lines.extend(
                f"- `{v['page_id']}` **{v['page_name']}**：`{v['from_artboard_id']}` → `{v['to_artboard_id']}`"
                for v in visual_primary_changed
            )
            md_lines.append("")
        if blocks_changed:
            md_lines.append("## 业务块（DesignBlock）变更")
            md_lines.extend(f"- [{b['change']}] **{b['name']}** (`{b['id']}`)" for b in blocks_changed)
            md_lines.append("")
        if flows_changed:
            md_lines.append("## 用户流程（UserFlow）变更")
            md_lines.extend(f"- [{f['change']}] **{f['name']}** (`{f['id']}`)" for f in flows_changed)
            md_lines.append("")

        return SnapshotDiffReport(
            base_label=base_label,
            target_label=target_label,
            style_changed=style_changed,
            style_diff=style_diff,
            pages_added=tuple(pages_added),
            pages_removed=tuple(pages_removed),
            pages_modified=tuple(pages_modified),
            visual_primary_changed=tuple(visual_primary_changed),
            blocks_changed=tuple(blocks_changed),
            flows_changed=tuple(flows_changed),
            markdown="\n".join(md_lines).strip() + "\n",
        )
