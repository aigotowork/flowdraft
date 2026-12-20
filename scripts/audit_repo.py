#!/usr/bin/env python3
"""Batch repository audit script: checks doc drift, MCP/readiness contract alignment, frontend integration, M10 invariants, and TODOs."""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from flowdraft.registry import CATALOG, MCP_EXPOSED_OPS  # noqa: E402


def _extract_readiness_ops(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    ops: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "NextAction":
            for kw in node.keywords:
                if kw.arg == "operation" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                    ops.add(kw.value.value)
    return ops


def main() -> int:
    errors: list[str] = []
    op_count = len(CATALOG)

    # 1. Readiness operations must be subset of MCP_EXPOSED_OPS
    readiness_ops = _extract_readiness_ops(ROOT / "src/flowdraft/readiness.py")
    missing_mcp = sorted(readiness_ops - set(MCP_EXPOSED_OPS))
    if missing_mcp:
        errors.append(f"MCP_EXPOSED_OPS missing readiness ops: {missing_mcp}")

    # 2. Docs must not carry stale operation counts
    stale_re = re.compile(r"\b(\d{2})\s*(?:个(?:正交|高内聚)?)?(?:操作|operations)", flags=re.I)
    for rel in ("README.md", "AGENTS.md", ".pm/charter.md"):
        if rel != "README.md" and not (ROOT / rel).exists():
            continue
        txt = (ROOT / rel).read_text(encoding="utf-8")
        for m in stale_re.finditer(txt):
            found = int(m.group(1))
            if found != op_count and found >= 40:
                errors.append(f"Doc count drift in {rel}: found {m.group(0)!r}, expected {op_count}")

    # 3. Frontend integration check for key backend contracts
    types_ts = (ROOT / "web/src/domain/types.ts").read_text(encoding="utf-8")
    readiness_modal = (ROOT / "web/src/components/modals/ReadinessModal.tsx").read_text(encoding="utf-8")
    gen_modals = (ROOT / "web/src/components/modals/GenerationModals.tsx").read_text(encoding="utf-8")
    checks = [
        ("types.ts:active_jobs", "active_jobs" in types_ts),
        ("types.ts:quality_warnings", "quality_warnings" in types_ts),
        ("ReadinessModal:step.mode", "step.mode" in readiness_modal),
        ("ReadinessModal:quality_warnings", "quality_warnings" in readiness_modal),
        ("ReadinessModal:active_jobs", "active_jobs" in readiness_modal),
        ("ExploreModal:reference_artboards", "reference_artboards" in gen_modals.split("export function PrototypeModal")[0]),
        ("JobStreamClient", (ROOT / "web/src/services/JobStreamClient.ts").is_file()),
        ("JobProgressBar", (ROOT / "web/src/components/layout/JobProgressBar.tsx").is_file()),
    ]
    for label, ok in checks:
        if not ok:
            errors.append(f"Frontend integration gap: {label}")

    # 4. M10 invariants: async_mode, /mcp mount, vite manualChunks
    gen_py = (ROOT / "src/flowdraft/application/generation.py").read_text(encoding="utf-8")
    web_py = (ROOT / "src/flowdraft/web.py").read_text(encoding="utf-8")
    vite_cfg = (ROOT / "web/vite.config.ts").read_text(encoding="utf-8")
    if "wait=not req.async_mode" not in gen_py:
        errors.append("generation.py missing async_mode -> wait=not req.async_mode")
    if "mcp_url" not in web_py:
        errors.append("web.py missing /mcp mount & catalog mcp_url")
    if "manualChunks" not in vite_cfg:
        errors.append("web/vite.config.ts missing manualChunks")

    # 5. Zero TODO/FIXME/HACK/XXX in source
    marker_re = re.compile(r"\b(TODO|FIXME|HACK|XXX)\b")
    for p in list((ROOT / "src/flowdraft").rglob("*.py")) + list((ROOT / "web/src").rglob("*.ts*")):
        if "generated" in p.name:
            continue
        for idx, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            if marker_re.search(line):
                errors.append(f"Leftover marker {p.relative_to(ROOT)}:{idx}: {line.strip()[:80]}")

    print(f"audit_repo: CATALOG={op_count}, MCP_EXPOSED_OPS={len(MCP_EXPOSED_OPS)}, readiness_ops={len(readiness_ops)}, errors={len(errors)}")
    for err in errors:
        print(f"  [FAIL] {err}")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
