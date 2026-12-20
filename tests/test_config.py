"""Tests for ~/.flowdraft/config.toml SSOT, ENV precedence, key preservation, and workbench config ops."""

from __future__ import annotations

import os
import stat
import tomllib
from pathlib import Path

import pytest

from flowdraft.config import (
    get_config_snapshot,
    get_toml_provider_api_key,
    reset_config_sections,
    resolve_effective_config,
    save_config_patch,
)
from flowdraft.operations import Workbench
from flowdraft.paths import WorkspacePaths
from flowdraft.providers import ImageProviderFactory
from flowdraft.repository import SqliteWorkspaceRepository


def test_separate_workspace(monkeypatch, tmp_path):
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.delenv('FLOWDRAFT_HOME', raising=False)
    monkeypatch.delenv('FLOWDRAFT_CONFIG', raising=False)
    other = tmp_path / '.config/other-cli/config.toml'
    other.parent.mkdir(parents=True)
    other.write_text('[provider]\nmodel="other-cli"')
    monkeypatch.setenv('OTHER_CLI_CONFIG', str(other))
    monkeypatch.setenv('XDG_CONFIG_HOME', str(other.parent.parent))
    assert WorkspacePaths.resolve().config == tmp_path / '.flowdraft/config.toml'
    assert resolve_effective_config()[1].provider.model != 'other-cli'
    save_config_patch({'ui': {'theme': 'dark'}})
    assert other.read_text() == '[provider]\nmodel="other-cli"'
    monkeypatch.setenv('FLOWDRAFT_HOME', str(tmp_path / 'custom'))
    assert WorkspacePaths.resolve().config == tmp_path / 'custom/config.toml'


@pytest.fixture()
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    cfg = tmp_path / "config.toml"
    monkeypatch.setenv("FLOWDRAFT_CONFIG", str(cfg))
    monkeypatch.setenv("FLOWDRAFT_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("FLOWDRAFT_DB", str(tmp_path / "studio.sqlite3"))
    monkeypatch.setenv("FLOWDRAFT_OUTPUT", str(tmp_path / "files"))
    for var in (
        "FLOWDRAFT_PROVIDER",
        "FLOWDRAFT_MODEL",
        "OPENAI_BASE_URL",
        "FLOWDRAFT_API_KEY_FILE",
        "FLOWDRAFT_INTELLIGENCE",
        "FLOWDRAFT_LLM_BASE_URL",
        "FLOWDRAFT_LLM_MODEL",
        "FLOWDRAFT_TEXT_MODEL",
        "FLOWDRAFT_VISION_MODEL",
        "FLOWDRAFT_LLM_MAX_TOKENS",
        "FLOWDRAFT_VISION",
        "FLOWDRAFT_REMBG_MODEL",
        "FLOWDRAFT_VISION_OFFLINE",
        "FLOWDRAFT_MAX_UPLOAD_MB",
        "OPENAI_API_KEY",
        "FLOWDRAFT_LLM_API_KEY",
    ):
        monkeypatch.delenv(var, raising=False)
    return cfg


def test_toml_preserves_api_key_and_unknown_sections_with_0600_mode(isolated_env: Path):
    isolated_env.write_text(
        '[provider]\nbase_url = "https://kaiyuncode.com/v1"\napi_key = "sk-secret-value"\n\n'
        '[gallery]\nhost = "0.0.0.0"\nport = 8765\nlan_ip = ""\n',
        encoding="utf-8",
    )
    save_config_patch(
        {
            "ui": {"theme": "dark", "canvas_surface": "neutral"},
            "provider": {"name": "api", "model": "gpt-image-2.6-flare", "api_key": "should-be-ignored"},
        },
        isolated_env,
    )
    mode = stat.S_IMODE(os.stat(isolated_env).st_mode)
    assert mode == 0o600

    parsed = tomllib.loads(isolated_env.read_text(encoding="utf-8"))
    assert parsed["provider"]["api_key"] == "sk-secret-value"
    assert parsed["provider"]["name"] == "api"
    assert parsed["ui"]["theme"] == "dark"
    assert parsed["ui"]["canvas_surface"] == "neutral"
    assert parsed["gallery"] == {"host": "0.0.0.0", "port": 8765, "lan_ip": ""}
    assert get_toml_provider_api_key(isolated_env) == "sk-secret-value"

    snap = get_config_snapshot(isolated_env)
    assert "sk-secret-value" not in str(snap)
    assert snap["credentials"]["image_provider_ready"] is True


def test_env_overrides_take_precedence_and_are_reported(isolated_env: Path, monkeypatch: pytest.MonkeyPatch):
    save_config_patch(
        {
            "provider": {"name": "mock", "model": "custom-toml-model"},
            "intelligence": {"text_model": "toml-text", "max_tokens": 16384},
            "workspace": {"max_upload_mb": 50},
        },
        isolated_env,
    )
    monkeypatch.setenv("FLOWDRAFT_MODEL", "env-override-model")
    monkeypatch.setenv("FLOWDRAFT_MAX_UPLOAD_MB", "80")

    effective, stored, overrides = resolve_effective_config(isolated_env)
    assert stored.provider.model == "custom-toml-model"
    assert effective.provider.model == "env-override-model"
    assert effective.intelligence.text_model == "toml-text"
    assert effective.intelligence.max_tokens == 16384
    assert effective.workspace.max_upload_mb == 80
    assert overrides["provider.model"] == "FLOWDRAFT_MODEL"
    assert overrides["workspace.max_upload_mb"] == "FLOWDRAFT_MAX_UPLOAD_MB"


def test_workbench_config_operations_and_reset(isolated_env: Path):
    isolated_env.write_text('[provider]\napi_key = "keep-me"\n\n[gallery]\nport = 8765\n', encoding="utf-8")
    repo = SqliteWorkspaceRepository()
    try:
        wb = Workbench(repo, ImageProviderFactory())
        updated = wb.invoke(
            "config.update",
            {
                "ui": {"theme": "dark", "show_minimap": False},
                "defaults": {"platform": "web", "image_size": "2K", "explore_count": 4},
            },
        )
        assert updated["effective"]["ui"]["theme"] == "dark"
        assert updated["effective"]["ui"]["show_minimap"] is False
        assert updated["effective"]["defaults"]["platform"] == "web"
        assert updated["effective"]["defaults"]["image_size"] == "2K"

        reset = wb.invoke("config.reset", {"section": "ui"})
        assert reset["effective"]["ui"]["theme"] == "system"
        assert reset["effective"]["defaults"]["platform"] == "web"
        assert get_toml_provider_api_key(isolated_env) == "keep-me"
        assert tomllib.loads(isolated_env.read_text(encoding="utf-8"))["gallery"]["port"] == 8765

        probe = wb.invoke("config.test", {"target": "provider"})
        assert probe["provider"]["ok"] is True
        assert probe["provider"]["mode"] == "mock"
    finally:
        repo.close()


def test_http_cannot_redirect_credentials(isolated_env: Path):
    import httpx
    from flowdraft.web import RunningServer

    with RunningServer() as server:
        for section, key in [('provider', 'base_url'), ('provider', 'api_key_file'), ('intelligence', 'base_url')]:
            resp = httpx.post(server.base_url + '/api/config.update', json={section: {key: 'untrusted'}})
            assert 400 <= resp.status_code < 500
        assert not isolated_env.exists()
