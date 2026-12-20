"""Unified workspace path resolution shared by CLI and HTTP server."""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass
from pathlib import Path


def atomic_write_bytes(path: Path, data: bytes, *, mode: int | None = None) -> Path:
    """Atomically write bytes to *path* via a same-directory temporary file and os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as tmp:
            tmp_path = Path(tmp.name)
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
        if mode is not None:
            os.chmod(tmp_path, mode)
        os.replace(tmp_path, path)
        return path
    except BaseException:
        if tmp_path is not None:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
        raise


def resolve_config_path() -> Path:
    """Keep config with the Studio workspace, independent of other CLI tools."""
    explicit = os.environ.get("FLOWDRAFT_CONFIG", "").strip()
    if explicit:
        return Path(explicit).expanduser().resolve()
    return (_workspace_home() / "config.toml").resolve()


def _workspace_home() -> Path:
    return Path(os.environ.get("FLOWDRAFT_HOME") or "~/.flowdraft").expanduser().resolve()


@dataclass(frozen=True)
class WorkspacePaths:
    home: Path
    db: Path
    output: Path
    config: Path

    @classmethod
    def resolve(cls) -> WorkspacePaths:
        home = _workspace_home()
        db = Path(os.environ.get("FLOWDRAFT_DB", home / "studio.sqlite3")).expanduser().resolve()
        output = Path(os.environ.get("FLOWDRAFT_OUTPUT", home / "files")).expanduser().resolve()
        config = resolve_config_path()
        return cls(home=home, db=db, output=output, config=config)

    def ensure(self) -> WorkspacePaths:
        self.home.mkdir(parents=True, exist_ok=True)
        self.db.parent.mkdir(parents=True, exist_ok=True)
        self.output.mkdir(parents=True, exist_ok=True)
        return self

    def job_dir(self, job_id: str) -> Path:
        path = self.output / "jobs" / job_id
        path.mkdir(parents=True, exist_ok=True)
        return path

    def extracted_dir(self, parent_id: str) -> Path:
        path = self.output / "extracted" / parent_id
        path.mkdir(parents=True, exist_ok=True)
        return path

    def export_dir(self, export_id: str) -> Path:
        path = self.output / "exports" / export_id
        path.mkdir(parents=True, exist_ok=True)
        return path

    def upload_dir(self) -> Path:
        path = self.output / "uploads"
        path.mkdir(parents=True, exist_ok=True)
        return path
