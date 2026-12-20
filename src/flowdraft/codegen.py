"""Generate typed frontend OpenAPI & operation contracts from FastAPI (single source of truth)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from .registry import CATALOG


def web_openapi_path(project_root: Path) -> Path:
    return project_root / "web" / "openapi.generated.json"


def web_openapi_types_path(project_root: Path) -> Path:
    return project_root / "web" / "src" / "domain" / "openapi.generated.ts"


def web_operations_path(project_root: Path) -> Path:
    return project_root / "web" / "src" / "domain" / "operations.generated.ts"


def build_openapi_schema() -> dict[str, Any]:
    """Build the OpenAPI 3.1 schema offline directly from FastAPI without starting a server."""
    from .web import create_app

    return create_app().openapi()


def render_openapi_json() -> str:
    """Deterministic JSON serialization of the FastAPI OpenAPI 3.1 schema."""
    return json.dumps(build_openapi_schema(), ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def render_web_operations() -> str:
    """Thin TypeScript projection over openapi.generated.ts preserving Studio operation symbols."""
    names = " | ".join(json.dumps(name) for name in CATALOG)
    groups: dict[str, list[str]] = {}
    for name in CATALOG:
        groups.setdefault(name.split(".", 1)[0], []).append(name)
    group_lines = "\n".join(
        f"  {namespace}: [{', '.join(json.dumps(n) for n in members)}]," for namespace, members in groups.items()
    )
    return (
        "// AUTO-GENERATED from FastAPI OpenAPI via `flowdraft codegen`. Do not edit by hand.\n"
        "import type { paths } from \"./openapi.generated\";\n\n"
        "type JsonRequestBody<P extends keyof paths> = paths[P] extends {\n"
        "  post: { requestBody?: infer RB };\n"
        "}\n"
        "  ? NonNullable<RB> extends { content: { \"application/json\": infer T } }\n"
        "    ? [NonNullable<T>] extends [Record<string, never>]\n"
        "      ? Record<string, unknown>\n"
        "      : NonNullable<T>\n"
        "    : Record<string, unknown>\n"
        "  : Record<string, unknown>;\n\n"
        f"export type OperationName = {names};\n\n"
        "export const OPERATION_NAMES: readonly OperationName[] = [\n"
        + "".join(f"  {json.dumps(name)},\n" for name in CATALOG)
        + "];\n\n"
        "export const OPERATION_GROUPS = {\n"
        + group_lines
        + "\n} as const;\n\n"
        "// Request payload type of every operation, projected from OpenAPI 3.1 paths.\n"
        "export type OperationPayloads = {\n"
        "  [K in OperationName]: JsonRequestBody<`/api/${K}`>;\n"
        "};\n"
    )


def write_web_operations(project_root: Path) -> Path:
    """End-to-end offline codegen: OpenAPI JSON -> openapi-typescript -> operations.generated.ts."""
    openapi_json = web_openapi_path(project_root)
    openapi_json.parent.mkdir(parents=True, exist_ok=True)
    openapi_json.write_text(render_openapi_json(), encoding="utf-8")

    openapi_ts = web_openapi_types_path(project_root)
    openapi_ts.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "pnpm",
            "--dir",
            str(project_root / "web"),
            "exec",
            "openapi-typescript",
            "openapi.generated.json",
            "-o",
            "src/domain/openapi.generated.ts",
            "--default-non-nullable=false",
        ],
        check=True,
    )

    target = web_operations_path(project_root)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(render_web_operations(), encoding="utf-8")
    return target
