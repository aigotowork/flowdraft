"""Shared serialization helpers (single implementation used by CLI, HTTP, Agent receipts)."""

from __future__ import annotations

import json
from dataclasses import asdict, is_dataclass
from enum import Enum
from pathlib import Path
from typing import Any


def to_plain(value: Any) -> Any:
    """Convert domain objects (dataclass / pydantic / Enum / Path) into JSON-friendly primitives.

    Returns the value unchanged when it is already plain, so callers can detect non-convertible objects.
    """
    if is_dataclass(value) and not isinstance(value, type):
        return asdict(value)
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, Path):
        return str(value)
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    return value


def json_default(value: Any) -> Any:
    """`json.dumps(default=...)` hook: convert known domain types, stringify anything else."""
    plain = to_plain(value)
    return plain if plain is not value else str(value)


class JsonValueEncoder(json.JSONEncoder):
    """JSON encoder for domain objects and pydantic models."""

    def default(self, value: Any) -> Any:
        plain = to_plain(value)
        if plain is value:
            return super().default(value)
        return plain


_COMPACT_PASSTHROUGH_OPS: frozenset[str] = frozenset(
    {
        "project.summary",
        "project.snapshot",
        "playbook.get",
        "studio.playbook",
        "job.get",
    }
)

_COMPACT_SCALAR_KEYS: tuple[str, ...] = (
    "updated_count",
    "count",
    "retargeted_links",
    "export_id",
    "prototype_url",
    "tokens_css_url",
    "tokens_w3c_url",
    "design_system_url",
    "handoff_url",
    "download_url",
    "stream_url",
    "model",
    "job_id",
    "async_mode",
    "status",
    "deleted",
    "screen_count",
    "link_count",
)


def _compact_board_list(items: Any, limit: int) -> list[dict[str, Any]]:
    if not isinstance(items, list):
        return []
    return [
        {
            "id": b.get("id"),
            "name": b.get("name"),
            "kind": b.get("kind"),
            "page_id": b.get("page_id"),
        }
        for b in items[:limit]
        if isinstance(b, dict)
    ]


def compact_tool_result(op: str, result: Any) -> dict[str, Any]:
    """Compress action tool outputs into high-signal receipts; keep inspect.* and explicit queries intact."""
    raw = json.loads(json.dumps(result, default=json_default, ensure_ascii=False))
    if op.startswith("inspect.") or op in _COMPACT_PASSTHROUGH_OPS:
        return raw if isinstance(raw, dict) else {"ok": True, "data": raw}
    if not isinstance(raw, dict):
        return {"ok": True, "count": len(raw) if isinstance(raw, list) else 1}

    summary: dict[str, Any] = {"ok": True, "operation": op}
    for key in _COMPACT_SCALAR_KEYS:
        if key in raw and raw[key] is not None:
            summary[key] = raw[key]
    if "async_mode" not in summary and "async" in raw and raw["async"] is not None:
        summary["async_mode"] = bool(raw["async"])
    if "job" in raw and isinstance(raw["job"], dict):
        job = raw["job"]
        if "job_id" not in summary and job.get("id") is not None:
            summary["job_id"] = job.get("id")
        if "status" not in summary and job.get("status") is not None:
            summary["status"] = job.get("status")

    if "id" in raw and isinstance(raw["id"], str) and "project" not in summary and "page" not in summary and "artboard" not in summary:
        summary["id"] = raw["id"]
        for k in ("name", "priority", "entry_page_id", "category", "status", "kind", "severity", "summary", "reference_artboard_id"):
            if raw.get(k) is not None:
                summary[k] = raw[k]
        if isinstance(raw.get("transitions"), list):
            summary["transitions_count"] = len(raw["transitions"])

    if "project" in raw and isinstance(raw["project"], dict):
        summary["project"] = {"id": raw["project"].get("id"), "name": raw["project"].get("name")}
    if "page" in raw and isinstance(raw["page"], dict):
        summary["page"] = {
            "id": raw["page"].get("id"),
            "name": raw["page"].get("name"),
            "status": raw["page"].get("status"),
        }
    if "style" in raw and isinstance(raw["style"], dict):
        summary["style"] = {"id": raw["style"].get("id"), "name": raw["style"].get("name")}
    if "artboard" in raw and isinstance(raw["artboard"], dict):
        b = raw["artboard"]
        summary["artboard"] = {
            "id": b.get("id"),
            "name": b.get("name"),
            "kind": b.get("kind"),
            "status": b.get("status"),
            "page_id": b.get("page_id"),
        }
    if "artboards" in raw and isinstance(raw["artboards"], list):
        summary["artboards"] = _compact_board_list(raw["artboards"], 10)
    if "extracted_artboards" in raw and isinstance(raw["extracted_artboards"], list):
        summary["extracted_artboards"] = _compact_board_list(raw["extracted_artboards"], 10)
    if "extracted_assets" in raw and isinstance(raw["extracted_assets"], list):
        summary["extracted_assets"] = [
            {"id": a.get("id"), "name": a.get("name")}
            for a in raw["extracted_assets"][:10]
            if isinstance(a, dict)
        ]
    if "link" in raw and isinstance(raw["link"], dict):
        lnk = raw["link"]
        summary["link"] = {
            "id": lnk.get("id"),
            "label": lnk.get("label"),
            "source_artboard_id": lnk.get("source_artboard_id"),
            "target_artboard_id": lnk.get("target_artboard_id"),
            "target_page_id": lnk.get("target_page_id"),
        }
    if "links" in raw and isinstance(raw["links"], list):
        summary["links_count"] = len(raw["links"])
    if "report" in raw and isinstance(raw["report"], dict):
        summary["report"] = raw["report"]
    if "semantic" in raw and isinstance(raw["semantic"], dict):
        sem = raw["semantic"]
        summary["semantic"] = {
            "screen_role": sem.get("screen_role"),
            "summary": sem.get("summary"),
            "hotspots": len(sem.get("hotspots") or []),
            "critique": sem.get("critique"),
            "missing_screens": sem.get("missing_screens") or [],
            "missing_triggers": sem.get("missing_triggers") or [],
            "contract_violations": sem.get("contract_violations") or [],
            "suggested_states": sem.get("suggested_states") or [],
            "next_actions": [
                {"operation": a.get("operation"), "title": a.get("title"), "reason": a.get("reason")}
                for a in (sem.get("next_actions") or [])[:4]
                if isinstance(a, dict)
            ],
        }
    if "plan" in raw and isinstance(raw["plan"], dict):
        summary["plan"] = raw["plan"]
    if "execution" in raw and isinstance(raw["execution"], dict):
        ex = raw["execution"]
        ex_summary: dict[str, Any] = {
            "artboards": _compact_board_list(ex.get("artboards"), 8),
            "extracted_artboards": _compact_board_list(ex.get("extracted_artboards"), 8),
            "extracted_assets": len(ex.get("extracted_assets") or []),
        }
        ex_job = ex.get("job")
        if isinstance(ex_job, dict):
            if ex_job.get("id") is not None:
                ex_summary["job_id"] = ex_job.get("id")
            if ex_job.get("status") is not None:
                ex_summary["status"] = ex_job.get("status")
        if ex.get("async_mode") is not None or ex.get("async") is not None:
            ex_summary["async_mode"] = bool(ex.get("async_mode", ex.get("async")))
        if ex.get("stream_url") is not None:
            ex_summary["stream_url"] = ex.get("stream_url")
        summary["execution"] = ex_summary
    return summary
