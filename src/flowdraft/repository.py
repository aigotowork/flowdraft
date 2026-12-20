"""SQLite repository adapter for projects, style DNAs, artboard DAG, prototype links, assets, and jobs."""

from __future__ import annotations

from contextlib import contextmanager
import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator
from uuid import uuid4

from .domain import (
    AgentSession,
    Artboard,
    Asset,
    Deliverable,
    DesignBlock,
    DesignReview,
    DesignSnapshot,
    FlowTransition,
    Job,
    JobStatus,
    JobTask,
    Page,
    Project,
    PrototypeLink,
    StyleDNA,
    TaskStatus,
    UserFlow,
)
from .paths import WorkspacePaths

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    brief TEXT NOT NULL,
    platform TEXT NOT NULL,
    constraints_json TEXT NOT NULL,
    active_style_id TEXT,
    created_at TEXT NOT NULL,
    product_spec_json TEXT
);

CREATE TABLE IF NOT EXISTS pages (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id),
    name TEXT NOT NULL,
    module TEXT NOT NULL,
    role TEXT NOT NULL,
    extent TEXT NOT NULL,
    brief TEXT NOT NULL,
    key_actions_json TEXT NOT NULL,
    navigates_to_json TEXT NOT NULL,
    required_states_json TEXT NOT NULL,
    primary_artboard_id TEXT,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS style_dnas (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id),
    name TEXT NOT NULL,
    anchor_artboard_id TEXT NOT NULL,
    rules TEXT NOT NULL,
    palette_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    tokens_json TEXT
);

CREATE TABLE IF NOT EXISTS artboards (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id),
    parent_id TEXT,
    job_id TEXT,
    kind TEXT NOT NULL,
    name TEXT NOT NULL,
    status TEXT NOT NULL,
    image_path TEXT,
    source_url TEXT,
    width INTEGER NOT NULL,
    height INTEGER NOT NULL,
    aspect_ratio TEXT NOT NULL,
    canvas_bg TEXT,
    prompt TEXT NOT NULL,
    x REAL NOT NULL,
    y REAL NOT NULL,
    metadata_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    semantic_json TEXT
);

CREATE TABLE IF NOT EXISTS prototype_links (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id),
    source_artboard_id TEXT NOT NULL,
    target_artboard_id TEXT,
    hotspot_id TEXT NOT NULL,
    label TEXT NOT NULL,
    trigger TEXT NOT NULL,
    transition TEXT NOT NULL,
    x_pct REAL NOT NULL,
    y_pct REAL NOT NULL,
    w_pct REAL NOT NULL,
    h_pct REAL NOT NULL,
    target_screen_name TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS assets (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id),
    source_artboard_id TEXT NOT NULL,
    category TEXT NOT NULL,
    name TEXT NOT NULL,
    raw_path TEXT NOT NULL,
    transparent_path TEXT,
    width INTEGER NOT NULL,
    height INTEGER NOT NULL,
    bbox_json TEXT NOT NULL,
    metadata_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id),
    operation TEXT NOT NULL,
    provider TEXT NOT NULL,
    status TEXT NOT NULL,
    request_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS job_tasks (
    id TEXT PRIMARY KEY,
    job_id TEXT NOT NULL REFERENCES jobs(id),
    task_index INTEGER NOT NULL,
    label TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    status TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    provider_task_id TEXT,
    artboard_id TEXT,
    error TEXT
);

CREATE TABLE IF NOT EXISTS deliverables (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id),
    kind TEXT NOT NULL,
    export_id TEXT NOT NULL,
    format TEXT NOT NULL,
    path TEXT NOT NULL,
    manifest_path TEXT,
    summary_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS agent_sessions (
    id TEXT PRIMARY KEY,
    project_id TEXT,
    title TEXT NOT NULL,
    model TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _uid(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex[:10]}"


def _loads_opt(raw: str | None) -> dict[str, Any] | None:
    if not raw:
        return None
    return json.loads(raw)


def _migration_v1_baseline(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA_SQL)


def _migration_v2_evolved_columns(conn: sqlite3.Connection) -> None:
    additions = (
        ("projects", "product_spec_json", "TEXT"),
        ("style_dnas", "tokens_json", "TEXT"),
        ("artboards", "semantic_json", "TEXT"),
        ("artboards", "page_id", "TEXT"),
        ("artboards", "style_id", "TEXT"),
        ("prototype_links", "target_page_id", "TEXT"),
        ("assets", "style_id", "TEXT"),
    )
    for table, column, col_type in additions:
        cols = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
        if column not in cols:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {col_type}")


def _migration_v3_user_flows(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS user_flows (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL REFERENCES projects(id),
            name TEXT NOT NULL,
            goal TEXT NOT NULL,
            persona TEXT NOT NULL DEFAULT '',
            priority TEXT NOT NULL DEFAULT 'P0',
            entry_page_id TEXT,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS flow_transitions (
            id TEXT PRIMARY KEY,
            flow_id TEXT NOT NULL REFERENCES user_flows(id) ON DELETE CASCADE,
            project_id TEXT NOT NULL REFERENCES projects(id),
            source_page_id TEXT NOT NULL,
            source_state_key TEXT NOT NULL DEFAULT 'default',
            target_page_id TEXT,
            target_state_key TEXT NOT NULL DEFAULT 'default',
            trigger TEXT NOT NULL DEFAULT 'tap',
            action_label TEXT NOT NULL,
            condition TEXT NOT NULL DEFAULT '',
            data_payload_json TEXT NOT NULL DEFAULT '[]',
            transition_kind TEXT NOT NULL DEFAULT 'push',
            order_index INTEGER NOT NULL DEFAULT 0
        );
        """
    )
    cols = {row["name"] for row in conn.execute("PRAGMA table_info(prototype_links)").fetchall()}
    if "transition_id" not in cols:
        conn.execute("ALTER TABLE prototype_links ADD COLUMN transition_id TEXT")


def _migration_v4_page_blueprint(conn: sqlite3.Connection) -> None:
    cols = {row["name"] for row in conn.execute("PRAGMA table_info(pages)").fetchall()}
    if "blueprint_json" not in cols:
        conn.execute("ALTER TABLE pages ADD COLUMN blueprint_json TEXT")


def _migration_v5_blocks_and_reviews(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS design_blocks (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL REFERENCES projects(id),
            name TEXT NOT NULL,
            category TEXT NOT NULL DEFAULT 'business_block',
            description TEXT NOT NULL DEFAULT '',
            bound_entities_json TEXT NOT NULL DEFAULT '[]',
            slots_json TEXT NOT NULL DEFAULT '[]',
            variants_json TEXT NOT NULL DEFAULT '[]',
            states_json TEXT NOT NULL DEFAULT '[]',
            usage_rules TEXT NOT NULL DEFAULT '',
            reference_artboard_id TEXT,
            status TEXT NOT NULL DEFAULT 'canonical',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS design_reviews (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL REFERENCES projects(id),
            artboard_id TEXT,
            page_id TEXT,
            block_id TEXT,
            author TEXT NOT NULL DEFAULT 'human',
            kind TEXT NOT NULL DEFAULT 'critique',
            severity TEXT NOT NULL DEFAULT 'medium',
            status TEXT NOT NULL DEFAULT 'open',
            summary TEXT NOT NULL,
            rationale TEXT NOT NULL DEFAULT '',
            x_pct REAL,
            y_pct REAL,
            resolved_by_artboard_id TEXT,
            created_at TEXT NOT NULL,
            resolved_at TEXT
        );
        """
    )


def _migration_v6_block_crop(conn: sqlite3.Connection) -> None:
    cols = {row["name"] for row in conn.execute("PRAGMA table_info(design_blocks)").fetchall()}
    if "crop_bbox_json" not in cols:
        conn.execute("ALTER TABLE design_blocks ADD COLUMN crop_bbox_json TEXT")
    if "crop_image_path" not in cols:
        conn.execute("ALTER TABLE design_blocks ADD COLUMN crop_image_path TEXT")


def _migration_v7_compile_fingerprint(conn: sqlite3.Connection) -> None:
    cols = {row["name"] for row in conn.execute("PRAGMA table_info(artboards)").fetchall()}
    if "compile_fingerprint_json" not in cols:
        conn.execute("ALTER TABLE artboards ADD COLUMN compile_fingerprint_json TEXT")


def _migration_v8_design_snapshots(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS design_snapshots (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL REFERENCES projects(id),
            label TEXT NOT NULL,
            note TEXT NOT NULL DEFAULT '',
            summary_json TEXT NOT NULL DEFAULT '{}',
            payload_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_design_snapshots_project ON design_snapshots(project_id, created_at);
        """
    )


# Ordered schema migrations. Never edit an applied migration; append a new version instead.
MIGRATIONS: tuple[tuple[int, str, Callable[[sqlite3.Connection], None]], ...] = (
    (1, "baseline workspace schema", _migration_v1_baseline),
    (2, "evolved domain columns (product_spec/tokens/semantic/page_id/style_id/target_page_id)", _migration_v2_evolved_columns),
    (3, "first-class user_flows, flow_transitions, and prototype_links.transition_id", _migration_v3_user_flows),
    (4, "structured PageBlueprint persistence (pages.blueprint_json)", _migration_v4_page_blueprint),
    (5, "first-class design_blocks (business blocks/components) and design_reviews (decision memory)", _migration_v5_blocks_and_reviews),
    (6, "component-level DesignBlock crop_bbox and crop_image_path", _migration_v6_block_crop),
    (7, "artboard compile_fingerprint_json for dependency staleness graph", _migration_v7_compile_fingerprint),
    (8, "first-class project design_snapshots table", _migration_v8_design_snapshots),
)
SCHEMA_VERSION = MIGRATIONS[-1][0]

_MIGRATION_LOCK = threading.Lock()
_MIGRATED_DB_KEYS: set[tuple[Path, int]] = set()


class SqliteWorkspaceRepository:
    def __init__(self, db_path: Path | None = None):
        paths = WorkspacePaths.resolve().ensure()
        self.db_path = (db_path or paths.db).expanduser().resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.db_path, timeout=15.0, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self._in_transaction = False
        self._configure_connection()
        self._ensure_migrated()

    def _configure_connection(self) -> None:
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.conn.execute("PRAGMA busy_timeout=10000")
        self.conn.execute("PRAGMA foreign_keys=ON")

    def _ensure_migrated(self) -> None:
        """Run schema migrations at most once per (resolved_path, inode) in this process."""
        try:
            inode = self.db_path.stat().st_ino
        except OSError:
            inode = 0
        key = (self.db_path, inode)
        if key in _MIGRATED_DB_KEYS:
            return
        with _MIGRATION_LOCK:
            if key in _MIGRATED_DB_KEYS:
                return
            self._migrate()
            try:
                inode = self.db_path.stat().st_ino
            except OSError:
                inode = 0
            _MIGRATED_DB_KEYS.add((self.db_path, inode))

    def _migrate(self) -> None:
        """Apply versioned, idempotent schema migrations tracked by PRAGMA user_version."""
        current = int(self.conn.execute("PRAGMA user_version").fetchone()[0])
        applied = False
        for version, _label, apply in MIGRATIONS:
            if version > current:
                apply(self.conn)
                self.conn.execute(f"PRAGMA user_version = {version}")
                applied = True
        if applied:
            self.conn.commit()

    def _commit(self) -> None:
        if not self._in_transaction:
            self.conn.commit()

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """Explicit BEGIN IMMEDIATE write transaction with automatic commit/rollback (re-entrant)."""
        if self._in_transaction:
            yield
            return
        self.conn.execute("BEGIN IMMEDIATE")
        self._in_transaction = True
        try:
            yield
            self.conn.commit()
        except BaseException:
            self.conn.rollback()
            raise
        finally:
            self._in_transaction = False

    @property
    def schema_version(self) -> int:
        return int(self.conn.execute("PRAGMA user_version").fetchone()[0])

    def close(self) -> None:
        self.conn.close()

    @staticmethod
    def _project(row: sqlite3.Row) -> Project:
        return Project(
            id=row["id"],
            name=row["name"],
            brief=row["brief"],
            platform=row["platform"],
            constraints=tuple(json.loads(row["constraints_json"])),
            active_style_id=row["active_style_id"],
            created_at=row["created_at"],
            product_spec=_loads_opt(row["product_spec_json"]),
        )

    @staticmethod
    def _style(row: sqlite3.Row) -> StyleDNA:
        return StyleDNA(
            id=row["id"],
            project_id=row["project_id"],
            name=row["name"],
            anchor_artboard_id=row["anchor_artboard_id"],
            rules=row["rules"],
            palette=tuple(json.loads(row["palette_json"])),
            created_at=row["created_at"],
            tokens=_loads_opt(row["tokens_json"]),
        )

    @staticmethod
    def _page(row: sqlite3.Row) -> Page:
        keys = set(row.keys())
        return Page(
            id=row["id"],
            project_id=row["project_id"],
            name=row["name"],
            module=row["module"],
            role=row["role"],
            extent=row["extent"],
            brief=row["brief"],
            key_actions=tuple(json.loads(row["key_actions_json"])),
            navigates_to=tuple(json.loads(row["navigates_to_json"])),
            required_states=tuple(json.loads(row["required_states_json"])),
            primary_artboard_id=row["primary_artboard_id"],
            status=row["status"],
            created_at=row["created_at"],
            blueprint=_loads_opt(row["blueprint_json"]) if "blueprint_json" in keys else None,
        )

    @staticmethod
    def _artboard(row: sqlite3.Row) -> Artboard:
        keys = set(row.keys())
        return Artboard(
            id=row["id"],
            project_id=row["project_id"],
            parent_id=row["parent_id"],
            job_id=row["job_id"],
            kind=row["kind"],
            name=row["name"],
            status=row["status"],
            image_path=row["image_path"],
            source_url=row["source_url"],
            width=row["width"],
            height=row["height"],
            aspect_ratio=row["aspect_ratio"],
            canvas_bg=row["canvas_bg"],
            prompt=row["prompt"],
            x=row["x"],
            y=row["y"],
            metadata=json.loads(row["metadata_json"]),
            created_at=row["created_at"],
            semantic=_loads_opt(row["semantic_json"]),
            page_id=row["page_id"] if "page_id" in keys else None,
            style_id=row["style_id"] if "style_id" in keys else None,
            compile_fingerprint=json.loads(row["compile_fingerprint_json"])
            if ("compile_fingerprint_json" in keys and row["compile_fingerprint_json"])
            else {},
        )

    @staticmethod
    def _link(row: sqlite3.Row) -> PrototypeLink:
        keys = set(row.keys())
        return PrototypeLink(
            id=row["id"],
            project_id=row["project_id"],
            source_artboard_id=row["source_artboard_id"],
            target_artboard_id=row["target_artboard_id"],
            hotspot_id=row["hotspot_id"],
            label=row["label"],
            trigger=row["trigger"],
            transition=row["transition"],
            x_pct=row["x_pct"],
            y_pct=row["y_pct"],
            w_pct=row["w_pct"],
            h_pct=row["h_pct"],
            target_screen_name=row["target_screen_name"],
            created_at=row["created_at"],
            target_page_id=row["target_page_id"] if "target_page_id" in keys else None,
            transition_id=row["transition_id"] if "transition_id" in keys else None,
        )

    @staticmethod
    def _asset(row: sqlite3.Row) -> Asset:
        keys = set(row.keys())
        return Asset(
            id=row["id"],
            project_id=row["project_id"],
            source_artboard_id=row["source_artboard_id"],
            category=row["category"],
            name=row["name"],
            raw_path=row["raw_path"],
            transparent_path=row["transparent_path"],
            width=row["width"],
            height=row["height"],
            bbox=json.loads(row["bbox_json"]),
            metadata=json.loads(row["metadata_json"]),
            created_at=row["created_at"],
            style_id=row["style_id"] if "style_id" in keys else None,
        )

    @staticmethod
    def _task(row: sqlite3.Row) -> JobTask:
        return JobTask(
            id=row["id"],
            job_id=row["job_id"],
            task_index=row["task_index"],
            label=row["label"],
            payload=json.loads(row["payload_json"]),
            status=TaskStatus(row["status"]),
            idempotency_key=row["idempotency_key"],
            provider_task_id=row["provider_task_id"],
            artboard_id=row["artboard_id"],
            error=row["error"],
        )

    def create_project(
        self,
        name: str,
        brief: str,
        platform: str,
        constraints: list[str],
        product_spec: dict[str, Any] | None = None,
    ) -> Project:
        pid = _uid("proj")
        now = _now()
        spec_json = json.dumps(product_spec, ensure_ascii=False) if product_spec is not None else None
        self.conn.execute(
            "INSERT INTO projects (id, name, brief, platform, constraints_json, active_style_id, created_at, product_spec_json) "
            "VALUES (?, ?, ?, ?, ?, NULL, ?, ?)",
            (pid, name, brief, platform, json.dumps(constraints, ensure_ascii=False), now, spec_json),
        )
        self._commit()
        return self.get_project(pid)

    def update_project_spec(self, project_id: str, product_spec: dict[str, Any]) -> Project:
        self.get_project(project_id)
        self.conn.execute(
            "UPDATE projects SET product_spec_json = ? WHERE id = ?",
            (json.dumps(product_spec, ensure_ascii=False), project_id),
        )
        self._commit()
        return self.get_project(project_id)

    def list_projects(self) -> list[Project]:
        rows = self.conn.execute("SELECT * FROM projects ORDER BY created_at DESC").fetchall()
        return [self._project(r) for r in rows]

    def get_project(self, project_id: str) -> Project:
        row = self.conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        if not row:
            raise KeyError(f"Project not found: {project_id}")
        return self._project(row)

    def set_active_style(self, project_id: str, style_id: str) -> Project:
        self.conn.execute("UPDATE projects SET active_style_id = ? WHERE id = ?", (style_id, project_id))
        self._commit()
        return self.get_project(project_id)

    # ---- Pages (First-class SiteMap Nodes) ----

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
    ) -> Page:
        existing = None
        if page_id:
            existing = self.conn.execute("SELECT * FROM pages WHERE id = ?", (page_id,)).fetchone()
        if not existing:
            existing = self.conn.execute(
                "SELECT * FROM pages WHERE project_id = ? AND lower(name) = lower(?)",
                (project_id, name.strip()),
            ).fetchone()
        if existing:
            pid = existing["id"]
            next_primary = primary_artboard_id if primary_artboard_id is not None else existing["primary_artboard_id"]
            next_status = status if status is not None else existing["status"]
            next_bp_json = (
                json.dumps(blueprint, ensure_ascii=False)
                if blueprint is not None
                else existing["blueprint_json"]
            )
            self.conn.execute(
                "UPDATE pages SET name = ?, module = ?, role = ?, extent = ?, brief = ?, "
                "key_actions_json = ?, navigates_to_json = ?, required_states_json = ?, "
                "primary_artboard_id = ?, status = ?, blueprint_json = ? WHERE id = ?",
                (
                    name.strip(),
                    module,
                    role,
                    extent,
                    brief,
                    json.dumps(key_actions, ensure_ascii=False),
                    json.dumps(navigates_to, ensure_ascii=False),
                    json.dumps(required_states, ensure_ascii=False),
                    next_primary,
                    next_status,
                    next_bp_json,
                    pid,
                ),
            )
        else:
            pid = page_id or _uid("pg")
            next_status = status or ("designed" if primary_artboard_id else "planned")
            bp_json = json.dumps(blueprint, ensure_ascii=False) if blueprint is not None else None
            self.conn.execute(
                "INSERT INTO pages (id, project_id, name, module, role, extent, brief, "
                "key_actions_json, navigates_to_json, required_states_json, primary_artboard_id, status, created_at, blueprint_json) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    pid,
                    project_id,
                    name.strip(),
                    module,
                    role,
                    extent,
                    brief,
                    json.dumps(key_actions, ensure_ascii=False),
                    json.dumps(navigates_to, ensure_ascii=False),
                    json.dumps(required_states, ensure_ascii=False),
                    primary_artboard_id,
                    next_status,
                    _now(),
                    bp_json,
                ),
            )
        self._commit()
        return self.get_page(pid)

    def get_page(self, page_id: str) -> Page:
        row = self.conn.execute("SELECT * FROM pages WHERE id = ?", (page_id,)).fetchone()
        if not row:
            raise KeyError(f"Page not found: {page_id}")
        return self._page(row)

    def list_pages(self, project_id: str) -> list[Page]:
        rows = self.conn.execute(
            "SELECT * FROM pages WHERE project_id = ? ORDER BY created_at ASC", (project_id,)
        ).fetchall()
        return [self._page(r) for r in rows]

    def delete_page(self, page_id: str) -> None:
        row = self.conn.execute("SELECT id FROM pages WHERE id = ?", (page_id,)).fetchone()
        if not row:
            raise KeyError(f"Page not found: {page_id}")
        with self.transaction():
            self.conn.execute("UPDATE pages SET primary_artboard_id = NULL WHERE id = ?", (page_id,))
            self.conn.execute("UPDATE artboards SET page_id = NULL WHERE page_id = ?", (page_id,))
            self.conn.execute("DELETE FROM pages WHERE id = ?", (page_id,))

    def set_page_primary(
        self,
        page_id: str,
        primary_artboard_id: str | None,
        *,
        status: str | None = None,
    ) -> Page:
        page = self.get_page(page_id)
        next_status = status if status is not None else (page.status if primary_artboard_id else "planned")
        self.conn.execute(
            "UPDATE pages SET primary_artboard_id = ?, status = ? WHERE id = ?",
            (primary_artboard_id, next_status, page_id),
        )
        self._commit()
        return self.get_page(page_id)

    # ---- UserFlows (First-class Interaction Flows) ----

    @staticmethod
    def _flow_transition(row: sqlite3.Row) -> FlowTransition:
        return FlowTransition(
            id=row["id"],
            flow_id=row["flow_id"],
            project_id=row["project_id"],
            source_page_id=row["source_page_id"],
            target_page_id=row["target_page_id"],
            action_label=row["action_label"],
            trigger=row["trigger"],
            source_state_key=row["source_state_key"],
            target_state_key=row["target_state_key"],
            condition=row["condition"],
            data_payload=tuple(json.loads(row["data_payload_json"] or "[]")),
            transition_kind=row["transition_kind"],
            order_index=int(row["order_index"]),
        )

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
    ) -> UserFlow:
        with self.transaction():
            existing = None
            if flow_id:
                existing = self.conn.execute("SELECT * FROM user_flows WHERE id = ?", (flow_id,)).fetchone()
            if not existing:
                existing = self.conn.execute(
                    "SELECT * FROM user_flows WHERE project_id = ? AND lower(name) = lower(?)",
                    (project_id, name.strip()),
                ).fetchone()
            if existing:
                fid = existing["id"]
                self.conn.execute(
                    "UPDATE user_flows SET name = ?, goal = ?, persona = ?, priority = ?, entry_page_id = ? WHERE id = ?",
                    (name.strip(), goal, persona, priority, entry_page_id, fid),
                )
            else:
                fid = flow_id or _uid("flw")
                self.conn.execute(
                    "INSERT INTO user_flows (id, project_id, name, goal, persona, priority, entry_page_id, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (fid, project_id, name.strip(), goal, persona, priority, entry_page_id, _now()),
                )
            if transitions is not None:
                self.conn.execute("DELETE FROM flow_transitions WHERE flow_id = ?", (fid,))
                for idx, tr in enumerate(transitions):
                    tid = str(tr.get("id") or _uid("ftr"))
                    self.conn.execute(
                        "INSERT INTO flow_transitions (id, flow_id, project_id, source_page_id, source_state_key, "
                        "target_page_id, target_state_key, trigger, action_label, condition, data_payload_json, "
                        "transition_kind, order_index) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            tid,
                            fid,
                            project_id,
                            str(tr["source_page_id"]),
                            str(tr.get("source_state_key") or "default"),
                            tr.get("target_page_id"),
                            str(tr.get("target_state_key") or "default"),
                            str(tr.get("trigger") or "tap"),
                            str(tr.get("action_label") or ""),
                            str(tr.get("condition") or ""),
                            json.dumps(list(tr.get("data_payload") or []), ensure_ascii=False),
                            str(tr.get("transition_kind") or "push"),
                            int(tr.get("order_index", idx)),
                        ),
                    )
        return self.get_user_flow(fid)

    def get_user_flow(self, flow_id: str) -> UserFlow:
        row = self.conn.execute("SELECT * FROM user_flows WHERE id = ?", (flow_id,)).fetchone()
        if not row:
            raise KeyError(f"UserFlow not found: {flow_id}")
        trs = self.conn.execute(
            "SELECT * FROM flow_transitions WHERE flow_id = ? ORDER BY order_index ASC, id ASC",
            (flow_id,),
        ).fetchall()
        return UserFlow(
            id=row["id"],
            project_id=row["project_id"],
            name=row["name"],
            goal=row["goal"],
            persona=row["persona"],
            priority=row["priority"],
            entry_page_id=row["entry_page_id"],
            transitions=tuple(self._flow_transition(t) for t in trs),
            created_at=row["created_at"],
        )

    def list_user_flows(self, project_id: str) -> list[UserFlow]:
        rows = self.conn.execute(
            "SELECT * FROM user_flows WHERE project_id = ? ORDER BY priority ASC, created_at ASC",
            (project_id,),
        ).fetchall()
        result: list[UserFlow] = []
        for row in rows:
            trs = self.conn.execute(
                "SELECT * FROM flow_transitions WHERE flow_id = ? ORDER BY order_index ASC, id ASC",
                (row["id"],),
            ).fetchall()
            result.append(
                UserFlow(
                    id=row["id"],
                    project_id=row["project_id"],
                    name=row["name"],
                    goal=row["goal"],
                    persona=row["persona"],
                    priority=row["priority"],
                    entry_page_id=row["entry_page_id"],
                    transitions=tuple(self._flow_transition(t) for t in trs),
                    created_at=row["created_at"],
                )
            )
        return result

    def delete_user_flow(self, flow_id: str) -> None:
        row = self.conn.execute("SELECT id FROM user_flows WHERE id = ?", (flow_id,)).fetchone()
        if not row:
            raise KeyError(f"UserFlow not found: {flow_id}")
        with self.transaction():
            self.conn.execute("UPDATE prototype_links SET transition_id = NULL WHERE transition_id IN (SELECT id FROM flow_transitions WHERE flow_id = ?)", (flow_id,))
            self.conn.execute("DELETE FROM flow_transitions WHERE flow_id = ?", (flow_id,))
            self.conn.execute("DELETE FROM user_flows WHERE id = ?", (flow_id,))

    @staticmethod
    def _design_block(row: sqlite3.Row) -> DesignBlock:
        keys = set(row.keys())
        return DesignBlock(
            id=row["id"],
            project_id=row["project_id"],
            name=row["name"],
            category=row["category"],
            description=row["description"],
            bound_entities=tuple(json.loads(row["bound_entities_json"] or "[]")),
            slots=tuple(json.loads(row["slots_json"] or "[]")),
            variants=tuple(json.loads(row["variants_json"] or "[]")),
            states=tuple(json.loads(row["states_json"] or "[]")),
            usage_rules=row["usage_rules"],
            reference_artboard_id=row["reference_artboard_id"],
            crop_bbox=_loads_opt(row["crop_bbox_json"]) if "crop_bbox_json" in keys else None,
            crop_image_path=row["crop_image_path"] if "crop_image_path" in keys else None,
            status=row["status"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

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
    ) -> DesignBlock:
        existing = None
        if block_id:
            existing = self.conn.execute("SELECT * FROM design_blocks WHERE id = ?", (block_id,)).fetchone()
        if not existing:
            existing = self.conn.execute(
                "SELECT * FROM design_blocks WHERE project_id = ? AND lower(name) = lower(?)",
                (project_id, name.strip()),
            ).fetchone()
        now = _now()
        with self.transaction():
            if existing:
                bid = existing["id"]
                next_ref = reference_artboard_id if reference_artboard_id is not None else existing["reference_artboard_id"]
                next_bbox_json = (
                    json.dumps(crop_bbox, ensure_ascii=False)
                    if crop_bbox is not None
                    else existing["crop_bbox_json"]
                )
                next_crop_path = crop_image_path if crop_image_path is not None else existing["crop_image_path"]
                self.conn.execute(
                    "UPDATE design_blocks SET name = ?, category = ?, description = ?, bound_entities_json = ?, "
                    "slots_json = ?, variants_json = ?, states_json = ?, usage_rules = ?, reference_artboard_id = ?, "
                    "crop_bbox_json = ?, crop_image_path = ?, status = ?, updated_at = ? WHERE id = ?",
                    (
                        name.strip(),
                        category,
                        description,
                        json.dumps(list(bound_entities or []), ensure_ascii=False),
                        json.dumps(list(slots or []), ensure_ascii=False),
                        json.dumps(list(variants or []), ensure_ascii=False),
                        json.dumps(list(states or []), ensure_ascii=False),
                        usage_rules,
                        next_ref,
                        next_bbox_json,
                        next_crop_path,
                        status,
                        now,
                        bid,
                    ),
                )
            else:
                bid = block_id or _uid("blk")
                self.conn.execute(
                    "INSERT INTO design_blocks (id, project_id, name, category, description, bound_entities_json, "
                    "slots_json, variants_json, states_json, usage_rules, reference_artboard_id, crop_bbox_json, crop_image_path, status, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        bid,
                        project_id,
                        name.strip(),
                        category,
                        description,
                        json.dumps(list(bound_entities or []), ensure_ascii=False),
                        json.dumps(list(slots or []), ensure_ascii=False),
                        json.dumps(list(variants or []), ensure_ascii=False),
                        json.dumps(list(states or []), ensure_ascii=False),
                        usage_rules,
                        reference_artboard_id,
                        json.dumps(crop_bbox, ensure_ascii=False) if crop_bbox is not None else None,
                        crop_image_path,
                        status,
                        now,
                        now,
                    ),
                )
        return self.get_design_block(bid)

    def get_design_block(self, block_id: str) -> DesignBlock:
        row = self.conn.execute("SELECT * FROM design_blocks WHERE id = ?", (block_id,)).fetchone()
        if not row:
            raise KeyError(f"DesignBlock not found: {block_id}")
        return self._design_block(row)

    def list_design_blocks(self, project_id: str, *, status: str | None = None) -> list[DesignBlock]:
        if status:
            rows = self.conn.execute(
                "SELECT * FROM design_blocks WHERE project_id = ? AND status = ? ORDER BY updated_at DESC, created_at ASC",
                (project_id, status),
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT * FROM design_blocks WHERE project_id = ? ORDER BY updated_at DESC, created_at ASC",
                (project_id,),
            ).fetchall()
        return [self._design_block(r) for r in rows]

    def delete_design_block(self, block_id: str) -> None:
        row = self.conn.execute("SELECT id FROM design_blocks WHERE id = ?", (block_id,)).fetchone()
        if not row:
            raise KeyError(f"DesignBlock not found: {block_id}")
        with self.transaction():
            self.conn.execute("UPDATE design_reviews SET block_id = NULL WHERE block_id = ?", (block_id,))
            self.conn.execute("DELETE FROM design_blocks WHERE id = ?", (block_id,))

    @staticmethod
    def _design_review(row: sqlite3.Row) -> DesignReview:
        return DesignReview(
            id=row["id"],
            project_id=row["project_id"],
            summary=row["summary"],
            artboard_id=row["artboard_id"],
            page_id=row["page_id"],
            block_id=row["block_id"],
            author=row["author"],
            kind=row["kind"],
            severity=row["severity"],
            status=row["status"],
            rationale=row["rationale"],
            x_pct=row["x_pct"],
            y_pct=row["y_pct"],
            resolved_by_artboard_id=row["resolved_by_artboard_id"],
            created_at=row["created_at"],
            resolved_at=row["resolved_at"],
        )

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
    ) -> DesignReview:
        rid = _uid("rev")
        now = _now()
        with self.transaction():
            self.conn.execute(
                "INSERT INTO design_reviews (id, project_id, artboard_id, page_id, block_id, author, kind, "
                "severity, status, summary, rationale, x_pct, y_pct, resolved_by_artboard_id, created_at, resolved_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    rid,
                    project_id,
                    artboard_id,
                    page_id,
                    block_id,
                    author,
                    kind,
                    severity,
                    status,
                    summary.strip(),
                    rationale.strip(),
                    x_pct,
                    y_pct,
                    None,
                    now,
                    None,
                ),
            )
        return self.get_design_review(rid)

    def get_design_review(self, review_id: str) -> DesignReview:
        row = self.conn.execute("SELECT * FROM design_reviews WHERE id = ?", (review_id,)).fetchone()
        if not row:
            raise KeyError(f"DesignReview not found: {review_id}")
        return self._design_review(row)

    def list_design_reviews(
        self,
        project_id: str,
        *,
        status: str | None = None,
        kind: str | None = None,
        artboard_id: str | None = None,
        page_id: str | None = None,
    ) -> list[DesignReview]:
        clauses = ["project_id = ?"]
        params: list[Any] = [project_id]
        if status:
            clauses.append("status = ?")
            params.append(status)
        if kind:
            clauses.append("kind = ?")
            params.append(kind)
        if artboard_id:
            clauses.append("artboard_id = ?")
            params.append(artboard_id)
        if page_id:
            clauses.append("page_id = ?")
            params.append(page_id)
        sql = f"SELECT * FROM design_reviews WHERE {' AND '.join(clauses)} ORDER BY created_at DESC"
        rows = self.conn.execute(sql, tuple(params)).fetchall()
        return [self._design_review(r) for r in rows]

    def resolve_design_review(
        self,
        review_id: str,
        *,
        status: str = "resolved",
        resolved_by_artboard_id: str | None = None,
        rationale: str | None = None,
    ) -> DesignReview:
        existing = self.get_design_review(review_id)
        next_rationale = rationale.strip() if rationale is not None else existing.rationale
        next_resolved_at = _now() if status in {"resolved", "superseded"} else None
        next_resolved_board = resolved_by_artboard_id if resolved_by_artboard_id is not None else existing.resolved_by_artboard_id
        with self.transaction():
            self.conn.execute(
                "UPDATE design_reviews SET status = ?, resolved_by_artboard_id = ?, rationale = ?, resolved_at = ? WHERE id = ?",
                (status, next_resolved_board, next_rationale, next_resolved_at, review_id),
            )
        return self.get_design_review(review_id)

    def create_style(
        self,
        project_id: str,
        name: str,
        anchor_artboard_id: str,
        rules: str,
        palette: list[str],
        tokens: dict[str, Any] | None = None,
    ) -> StyleDNA:
        sid = _uid("dna")
        now = _now()
        tokens_json = json.dumps(tokens, ensure_ascii=False) if tokens is not None else None
        self.conn.execute(
            "INSERT INTO style_dnas (id, project_id, name, anchor_artboard_id, rules, palette_json, created_at, tokens_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (sid, project_id, name, anchor_artboard_id, rules, json.dumps(palette, ensure_ascii=False), now, tokens_json),
        )
        self._commit()
        return self.get_style(sid)

    def update_style_tokens(
        self,
        style_id: str,
        tokens: dict[str, Any],
        *,
        rules: str | None = None,
        name: str | None = None,
    ) -> StyleDNA:
        style = self.get_style(style_id)
        self.conn.execute(
            "UPDATE style_dnas SET tokens_json = ?, rules = ?, name = ? WHERE id = ?",
            (
                json.dumps(tokens, ensure_ascii=False),
                rules if rules is not None else style.rules,
                name if name is not None else style.name,
                style_id,
            ),
        )
        self._commit()
        return self.get_style(style_id)

    def list_styles(self, project_id: str) -> list[StyleDNA]:
        rows = self.conn.execute(
            "SELECT * FROM style_dnas WHERE project_id = ? ORDER BY created_at DESC", (project_id,)
        ).fetchall()
        return [self._style(r) for r in rows]

    def get_style(self, style_id: str) -> StyleDNA:
        row = self.conn.execute("SELECT * FROM style_dnas WHERE id = ?", (style_id,)).fetchone()
        if not row:
            raise KeyError(f"StyleDNA not found: {style_id}")
        return self._style(row)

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
    ) -> Artboard:
        aid = _uid("ab")
        now = _now()
        sem_json = json.dumps(semantic, ensure_ascii=False) if semantic is not None else None
        fp_json = json.dumps(compile_fingerprint, ensure_ascii=False) if compile_fingerprint else None
        self.conn.execute(
            "INSERT INTO artboards (id, project_id, parent_id, job_id, kind, name, status, image_path, source_url, "
            "width, height, aspect_ratio, canvas_bg, prompt, x, y, metadata_json, created_at, semantic_json, page_id, style_id, compile_fingerprint_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                aid,
                project_id,
                parent_id,
                job_id,
                kind,
                name,
                status,
                image_path,
                source_url,
                width,
                height,
                aspect_ratio,
                canvas_bg,
                prompt,
                x,
                y,
                json.dumps(metadata, ensure_ascii=False),
                now,
                sem_json,
                page_id,
                style_id,
                fp_json,
            ),
        )
        self._commit()
        return self.get_artboard(aid)

    def get_artboard(self, artboard_id: str) -> Artboard:
        row = self.conn.execute("SELECT * FROM artboards WHERE id = ?", (artboard_id,)).fetchone()
        if not row:
            raise KeyError(f"Artboard not found: {artboard_id}")
        return self._artboard(row)

    def list_artboards(self, project_id: str) -> list[Artboard]:
        rows = self.conn.execute(
            "SELECT * FROM artboards WHERE project_id = ? ORDER BY created_at ASC", (project_id,)
        ).fetchall()
        return [self._artboard(r) for r in rows]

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
    ) -> Artboard:
        board = self.get_artboard(artboard_id)
        new_meta = {**board.metadata, **(metadata or {})}
        new_sem = semantic if semantic is not None else board.semantic
        new_fp = compile_fingerprint if compile_fingerprint is not None else board.compile_fingerprint
        self.conn.execute(
            "UPDATE artboards SET name = ?, status = ?, x = ?, y = ?, metadata_json = ?, semantic_json = ?, page_id = ?, style_id = ?, compile_fingerprint_json = ? WHERE id = ?",
            (
                name if name is not None else board.name,
                status if status is not None else board.status,
                x if x is not None else board.x,
                y if y is not None else board.y,
                json.dumps(new_meta, ensure_ascii=False),
                json.dumps(new_sem, ensure_ascii=False) if new_sem is not None else None,
                page_id if page_id is not None else board.page_id,
                style_id if style_id is not None else board.style_id,
                json.dumps(new_fp, ensure_ascii=False) if new_fp else None,
                artboard_id,
            ),
        )
        self._commit()
        return self.get_artboard(artboard_id)

    # ---- Prototype Links ----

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
    ) -> PrototypeLink:
        existing = self.conn.execute(
            "SELECT id FROM prototype_links WHERE source_artboard_id = ? AND hotspot_id = ?",
            (source_artboard_id, hotspot_id),
        ).fetchone()
        if existing:
            lid = existing["id"]
            self.conn.execute(
                "UPDATE prototype_links SET target_artboard_id = ?, label = ?, trigger = ?, transition = ?, "
                "x_pct = ?, y_pct = ?, w_pct = ?, h_pct = ?, target_screen_name = ?, target_page_id = ? WHERE id = ?",
                (
                    target_artboard_id,
                    label,
                    trigger,
                    transition,
                    x_pct,
                    y_pct,
                    w_pct,
                    h_pct,
                    target_screen_name,
                    target_page_id,
                    lid,
                ),
            )
        else:
            lid = _uid("lnk")
            self.conn.execute(
                "INSERT INTO prototype_links (id, project_id, source_artboard_id, target_artboard_id, hotspot_id, "
                "label, trigger, transition, x_pct, y_pct, w_pct, h_pct, target_screen_name, created_at, target_page_id) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    lid,
                    project_id,
                    source_artboard_id,
                    target_artboard_id,
                    hotspot_id,
                    label,
                    trigger,
                    transition,
                    x_pct,
                    y_pct,
                    w_pct,
                    h_pct,
                    target_screen_name,
                    _now(),
                    target_page_id,
                ),
            )
        self._commit()
        row = self.conn.execute("SELECT * FROM prototype_links WHERE id = ?", (lid,)).fetchone()
        return self._link(row)

    def list_prototype_links(self, project_id: str) -> list[PrototypeLink]:
        rows = self.conn.execute(
            "SELECT * FROM prototype_links WHERE project_id = ? ORDER BY created_at ASC", (project_id,)
        ).fetchall()
        return [self._link(r) for r in rows]

    def delete_prototype_link(self, link_id: str) -> None:
        cur = self.conn.execute("DELETE FROM prototype_links WHERE id = ?", (link_id,))
        if cur.rowcount == 0:
            raise KeyError(f"PrototypeLink not found: {link_id}")
        self._commit()

    def replace_artboard_links(
        self,
        project_id: str,
        source_artboard_id: str,
        links: list[dict[str, Any]],
    ) -> list[PrototypeLink]:
        self.conn.execute(
            "DELETE FROM prototype_links WHERE project_id = ? AND source_artboard_id = ?",
            (project_id, source_artboard_id),
        )
        created: list[PrototypeLink] = []
        for item in links:
            lid = _uid("lnk")
            self.conn.execute(
                "INSERT INTO prototype_links (id, project_id, source_artboard_id, target_artboard_id, hotspot_id, "
                "label, trigger, transition, x_pct, y_pct, w_pct, h_pct, target_screen_name, created_at, target_page_id, transition_id) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    lid,
                    project_id,
                    source_artboard_id,
                    item.get("target_artboard_id"),
                    item["hotspot_id"],
                    item["label"],
                    item.get("trigger", "tap"),
                    item.get("transition", "push"),
                    float(item["x_pct"]),
                    float(item["y_pct"]),
                    float(item["w_pct"]),
                    float(item["h_pct"]),
                    item.get("target_screen_name"),
                    _now(),
                    item.get("target_page_id"),
                    item.get("transition_id"),
                ),
            )
            row = self.conn.execute("SELECT * FROM prototype_links WHERE id = ?", (lid,)).fetchone()
            created.append(self._link(row))
        self._commit()
        return created

    # ---- Assets ----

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
    ) -> Asset:
        asset_id = _uid("ast")
        now = _now()
        self.conn.execute(
            "INSERT INTO assets (id, project_id, source_artboard_id, category, name, raw_path, transparent_path, "
            "width, height, bbox_json, metadata_json, created_at, style_id) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                asset_id,
                project_id,
                source_artboard_id,
                category,
                name,
                raw_path,
                transparent_path,
                width,
                height,
                json.dumps(bbox, ensure_ascii=False),
                json.dumps(metadata, ensure_ascii=False),
                now,
                style_id,
            ),
        )
        self._commit()
        return self.get_asset(asset_id)

    def get_asset(self, asset_id: str) -> Asset:
        row = self.conn.execute("SELECT * FROM assets WHERE id = ?", (asset_id,)).fetchone()
        if not row:
            raise KeyError(f"Asset not found: {asset_id}")
        return self._asset(row)

    def list_assets(self, project_id: str) -> list[Asset]:
        rows = self.conn.execute(
            "SELECT * FROM assets WHERE project_id = ? ORDER BY created_at DESC", (project_id,)
        ).fetchall()
        return [self._asset(r) for r in rows]

    def update_asset_transparent(self, asset_id: str, transparent_path: str) -> Asset:
        self.conn.execute("UPDATE assets SET transparent_path = ? WHERE id = ?", (transparent_path, asset_id))
        self._commit()
        return self.get_asset(asset_id)

    # ---- Jobs ----

    def create_job(
        self,
        project_id: str,
        operation: str,
        provider: str,
        request: dict[str, Any],
        tasks: list[dict[str, Any]],
    ) -> Job:
        jid = _uid("job")
        now = _now()
        with self.transaction():
            self.conn.execute(
                "INSERT INTO jobs VALUES (?, ?, ?, ?, ?, ?, ?)",
                (jid, project_id, operation, provider, JobStatus.PLANNED.value, json.dumps(request, ensure_ascii=False), now),
            )
            for idx, payload in enumerate(tasks):
                tid = _uid("tsk")
                self.conn.execute(
                    "INSERT INTO job_tasks VALUES (?, ?, ?, ?, ?, ?, ?, NULL, NULL, NULL)",
                    (
                        tid,
                        jid,
                        idx,
                        payload.get("label", f"Task {idx + 1}"),
                        json.dumps(payload, ensure_ascii=False),
                        TaskStatus.PLANNED.value,
                        f"{jid}:{idx}",
                    ),
                )
        return self.get_job(jid)

    def get_job(self, job_id: str) -> Job:
        row = self.conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if not row:
            raise KeyError(f"Job not found: {job_id}")
        t_rows = self.conn.execute(
            "SELECT * FROM job_tasks WHERE job_id = ? ORDER BY task_index ASC", (job_id,)
        ).fetchall()
        return Job(
            id=row["id"],
            project_id=row["project_id"],
            operation=row["operation"],
            provider=row["provider"],
            status=JobStatus(row["status"]),
            request=json.loads(row["request_json"]),
            tasks=tuple(self._task(r) for r in t_rows),
            created_at=row["created_at"],
        )

    def list_jobs(self, project_id: str) -> list[Job]:
        rows = self.conn.execute(
            "SELECT id FROM jobs WHERE project_id = ? ORDER BY created_at DESC LIMIT 40", (project_id,)
        ).fetchall()
        return [self.get_job(r["id"]) for r in rows]

    def list_active_jobs(self) -> list[Job]:
        rows = self.conn.execute(
            "SELECT DISTINCT j.id FROM jobs j "
            "LEFT JOIN job_tasks t ON t.job_id = j.id "
            "WHERE j.status = ? OR t.status IN (?, ?) "
            "ORDER BY j.created_at ASC",
            (JobStatus.PENDING.value, TaskStatus.SUBMITTING.value, TaskStatus.PENDING.value),
        ).fetchall()
        return [self.get_job(r["id"]) for r in rows]

    def update_job_task(
        self,
        task_id: str,
        *,
        status: TaskStatus,
        provider_task_id: str | None = None,
        artboard_id: str | None = None,
        error: str | None = None,
    ) -> JobTask:
        row = self.conn.execute("SELECT * FROM job_tasks WHERE id = ?", (task_id,)).fetchone()
        if not row:
            raise KeyError(f"JobTask not found: {task_id}")
        self.conn.execute(
            "UPDATE job_tasks SET status = ?, provider_task_id = ?, artboard_id = ?, error = ? WHERE id = ?",
            (
                status.value,
                provider_task_id if provider_task_id is not None else row["provider_task_id"],
                artboard_id if artboard_id is not None else row["artboard_id"],
                error,
                task_id,
            ),
        )
        self._commit()
        updated = self.conn.execute("SELECT * FROM job_tasks WHERE id = ?", (task_id,)).fetchone()
        return self._task(updated)

    def update_job_status(self, job_id: str, status: JobStatus) -> Job:
        self.conn.execute("UPDATE jobs SET status = ? WHERE id = ?", (status.value, job_id))
        self._commit()
        return self.get_job(job_id)

    # ---- Deliverables (recorded exports) ----

    @staticmethod
    def _deliverable(row: sqlite3.Row) -> Deliverable:
        return Deliverable(
            id=row["id"],
            project_id=row["project_id"],
            kind=row["kind"],
            export_id=row["export_id"],
            format=row["format"],
            path=row["path"],
            manifest_path=row["manifest_path"],
            summary=json.loads(row["summary_json"]),
            created_at=row["created_at"],
        )

    def record_deliverable(
        self,
        *,
        project_id: str,
        kind: str,
        export_id: str,
        format: str,
        path: str,
        manifest_path: str | None = None,
        summary: dict[str, Any] | None = None,
    ) -> Deliverable:
        did = _uid("dlv")
        self.conn.execute(
            "INSERT INTO deliverables (id, project_id, kind, export_id, format, path, manifest_path, summary_json, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                did,
                project_id,
                kind,
                export_id,
                format,
                path,
                manifest_path,
                json.dumps(summary or {}, ensure_ascii=False),
                _now(),
            ),
        )
        self._commit()
        row = self.conn.execute("SELECT * FROM deliverables WHERE id = ?", (did,)).fetchone()
        return self._deliverable(row)

    def list_deliverables(self, project_id: str, *, limit: int = 30) -> list[Deliverable]:
        rows = self.conn.execute(
            "SELECT * FROM deliverables WHERE project_id = ? ORDER BY created_at ASC, rowid ASC LIMIT ?",
            (project_id, limit),
        ).fetchall()
        return [self._deliverable(r) for r in rows]

    # ---- Design Snapshots ----

    @staticmethod
    def _design_snapshot(row: sqlite3.Row) -> DesignSnapshot:
        return DesignSnapshot(
            id=row["id"],
            project_id=row["project_id"],
            label=row["label"],
            note=row["note"] or "",
            summary=json.loads(row["summary_json"] or "{}"),
            payload=json.loads(row["payload_json"] or "{}"),
            created_at=row["created_at"],
        )

    def create_design_snapshot(
        self,
        *,
        project_id: str,
        label: str,
        note: str = "",
        summary: dict[str, Any],
        payload: dict[str, Any],
    ) -> DesignSnapshot:
        sid = _uid("snap")
        now = _now()
        self.conn.execute(
            "INSERT INTO design_snapshots (id, project_id, label, note, summary_json, payload_json, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                sid,
                project_id,
                label.strip() or f"snapshot-{sid[-4:]}",
                note.strip(),
                json.dumps(summary, ensure_ascii=False),
                json.dumps(payload, ensure_ascii=False),
                now,
            ),
        )
        self._commit()
        return self.get_design_snapshot(sid)

    def get_design_snapshot(self, snapshot_id: str) -> DesignSnapshot:
        row = self.conn.execute("SELECT * FROM design_snapshots WHERE id = ?", (snapshot_id,)).fetchone()
        if not row:
            raise KeyError(f"DesignSnapshot not found: {snapshot_id}")
        return self._design_snapshot(row)

    def list_design_snapshots(self, project_id: str) -> list[DesignSnapshot]:
        rows = self.conn.execute(
            "SELECT * FROM design_snapshots WHERE project_id = ? ORDER BY created_at DESC, rowid DESC",
            (project_id,),
        ).fetchall()
        return [self._design_snapshot(r) for r in rows]

    # ---- Agent Sessions (conversation items persisted by openai-agents SQLiteSession) ----

    @staticmethod
    def _agent_session(row: sqlite3.Row) -> AgentSession:
        return AgentSession(
            id=row["id"],
            project_id=row["project_id"],
            title=row["title"],
            model=row["model"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def create_agent_session(
        self,
        *,
        project_id: str | None,
        title: str,
        model: str = "",
    ) -> AgentSession:
        sid = _uid("ses")
        now = _now()
        self.conn.execute(
            "INSERT INTO agent_sessions (id, project_id, title, model, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
            (sid, project_id, title.strip() or "新设计会话", model, now, now),
        )
        self._commit()
        return self.get_agent_session(sid)

    def get_agent_session(self, session_id: str) -> AgentSession:
        row = self.conn.execute("SELECT * FROM agent_sessions WHERE id = ?", (session_id,)).fetchone()
        if not row:
            raise KeyError(f"AgentSession not found: {session_id}")
        return self._agent_session(row)

    def list_agent_sessions(self, project_id: str | None = None) -> list[AgentSession]:
        if project_id:
            rows = self.conn.execute(
                "SELECT * FROM agent_sessions WHERE project_id = ? ORDER BY updated_at DESC LIMIT 40",
                (project_id,),
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT * FROM agent_sessions ORDER BY updated_at DESC LIMIT 40"
            ).fetchall()
        return [self._agent_session(r) for r in rows]

    def update_agent_session(
        self,
        session_id: str,
        *,
        title: str | None = None,
        model: str | None = None,
    ) -> AgentSession:
        ses = self.get_agent_session(session_id)
        now = _now()
        self.conn.execute(
            "UPDATE agent_sessions SET title = ?, model = ?, updated_at = ? WHERE id = ?",
            (
                title if title is not None else ses.title,
                model if model is not None else ses.model,
                now,
                session_id,
            ),
        )
        self._commit()
        return self.get_agent_session(session_id)

    def delete_agent_session(self, session_id: str) -> None:
        for tbl in ("agent_sdk_messages", "agent_sdk_sessions"):
            exists = self.conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (tbl,)
            ).fetchone()
            if exists:
                self.conn.execute(f"DELETE FROM {tbl} WHERE session_id = ?", (session_id,))
        cur = self.conn.execute("DELETE FROM agent_sessions WHERE id = ?", (session_id,))
        if cur.rowcount == 0:
            raise KeyError(f"AgentSession not found: {session_id}")
        self._commit()
