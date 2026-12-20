"""Unified TOML configuration (~/.flowdraft/config.toml) with ENV > TOML > Default resolution."""

from __future__ import annotations

import json
import os
import time
import tomllib
from pathlib import Path
from typing import Annotated, Any, Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field

from .paths import WorkspacePaths, atomic_write_bytes, resolve_config_path

DEFAULT_IMAGE_BASE_URL = "https://kaiyuncode.com/v1"
DEFAULT_IMAGE_MODEL = "gpt-image-2.6-flare"
DEFAULT_LLM_GATEWAY_URL = "http://127.0.0.1:8317/v1"
DEFAULT_TEXT_MODEL = "gpt-6.2-sol"
DEFAULT_VISION_MODEL = "gemini-4-neon"
DEFAULT_REMBG_MODEL = "isnet-general-use"


class UIConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")

    theme: Literal["system", "light", "dark"] = "system"
    canvas_surface: Literal["auto", "light", "neutral", "dark"] = "auto"
    canvas_grid: Literal["dots", "none"] = "dots"
    show_proto_links: bool = True
    show_sheets: bool = False
    show_minimap: bool = True
    auto_fit_on_stage_switch: bool = True


class DefaultsConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")

    platform: Literal["mobile", "web", "desktop"] = "mobile"
    image_size: Literal["4K", "2K", "1K"] = "4K"
    explore_count: Annotated[int, Field(ge=2, le=4)] = 3
    explore_mode: Literal["sheet", "individual"] = "sheet"
    auto_extract: bool = True
    async_mode: bool = True
    default_states: list[str] = Field(default_factory=lambda: ["empty", "loading", "error", "dark"])
    copy_language: Literal["zh-CN", "en-US", "auto"] = "zh-CN"


class ProviderConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: Literal["mock", "api"] = "mock"
    model: str = DEFAULT_IMAGE_MODEL
    base_url: str = DEFAULT_IMAGE_BASE_URL
    api_key_file: str | None = None


class IntelligenceConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")

    mode: Literal["auto", "openai", "mock"] = "auto"
    base_url: str = DEFAULT_LLM_GATEWAY_URL
    text_model: str = DEFAULT_TEXT_MODEL
    vision_model: str = DEFAULT_VISION_MODEL
    max_tokens: Annotated[int, Field(ge=4096, le=131072)] = 32768
    copilot_max_turns: Annotated[int, Field(ge=4, le=30)] = 12
    copilot_temperature: Annotated[float, Field(ge=0.0, le=1.0)] = 0.25


class VisionConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")

    mode: Literal["auto", "pillow", "enhanced"] = "auto"
    rembg_model: str = DEFAULT_REMBG_MODEL
    offline: bool = False


class WorkspaceConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")

    max_upload_mb: Annotated[float, Field(ge=1, le=200)] = 25.0


class AppConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")

    ui: UIConfig = Field(default_factory=UIConfig)
    defaults: DefaultsConfig = Field(default_factory=DefaultsConfig)
    provider: ProviderConfig = Field(default_factory=ProviderConfig)
    intelligence: IntelligenceConfig = Field(default_factory=IntelligenceConfig)
    vision: VisionConfig = Field(default_factory=VisionConfig)
    workspace: WorkspaceConfig = Field(default_factory=WorkspaceConfig)


CONFIG_SECTIONS = ("ui", "defaults", "provider", "intelligence", "vision", "workspace")


def load_raw_toml(path: Path | None = None) -> dict[str, Any]:
    cfg_path = path or resolve_config_path()
    if not cfg_path.is_file():
        return {}
    try:
        data = tomllib.loads(cfg_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def get_toml_provider_api_key(path: Path | None = None) -> str | None:
    raw = load_raw_toml(path)
    prov = raw.get("provider")
    if isinstance(prov, dict):
        val = prov.get("api_key")
        if isinstance(val, str) and val.strip():
            return val.strip()
    return None


def load_stored_config(path: Path | None = None) -> AppConfig:
    raw = load_raw_toml(path)
    cleaned = {k: v for k, v in raw.items() if k in CONFIG_SECTIONS and isinstance(v, dict)}
    try:
        return AppConfig.model_validate(cleaned)
    except Exception:
        return AppConfig()


def _parse_bool_env(val: str) -> bool:
    return val.strip().lower() in {"1", "true", "yes", "on"}


def resolve_effective_config(path: Path | None = None) -> tuple[AppConfig, AppConfig, dict[str, str]]:
    """Return (effective, stored, env_overrides) applying ENV > config.toml > defaults."""
    stored = load_stored_config(path)
    data = stored.model_dump(mode="python")
    overrides: dict[str, str] = {}

    def _set_str(sec: str, key: str, *env_names: str) -> None:
        for env in env_names:
            val = os.environ.get(env)
            if val is not None and val.strip():
                data[sec][key] = val.strip()
                overrides[f"{sec}.{key}"] = env
                return

    _set_str("provider", "name", "FLOWDRAFT_PROVIDER")
    _set_str("provider", "model", "FLOWDRAFT_MODEL")
    _set_str("provider", "base_url", "OPENAI_BASE_URL")
    _set_str("provider", "api_key_file", "FLOWDRAFT_API_KEY_FILE")

    _set_str("intelligence", "mode", "FLOWDRAFT_INTELLIGENCE")
    _set_str("intelligence", "base_url", "FLOWDRAFT_LLM_BASE_URL", "OPENAI_BASE_URL")
    _set_str("intelligence", "text_model", "FLOWDRAFT_TEXT_MODEL", "FLOWDRAFT_LLM_MODEL")
    _set_str("intelligence", "vision_model", "FLOWDRAFT_VISION_MODEL", "FLOWDRAFT_LLM_MODEL")

    max_tok_env = os.environ.get("FLOWDRAFT_LLM_MAX_TOKENS")
    if max_tok_env is not None and max_tok_env.strip():
        try:
            data["intelligence"]["max_tokens"] = max(4096, min(131072, int(max_tok_env.strip())))
            overrides["intelligence.max_tokens"] = "FLOWDRAFT_LLM_MAX_TOKENS"
        except ValueError:
            pass

    _set_str("vision", "mode", "FLOWDRAFT_VISION")
    _set_str("vision", "rembg_model", "FLOWDRAFT_REMBG_MODEL")
    offline_env = os.environ.get("FLOWDRAFT_VISION_OFFLINE")
    if offline_env is not None and offline_env.strip():
        data["vision"]["offline"] = _parse_bool_env(offline_env)
        overrides["vision.offline"] = "FLOWDRAFT_VISION_OFFLINE"

    upload_env = os.environ.get("FLOWDRAFT_MAX_UPLOAD_MB")
    if upload_env is not None and upload_env.strip():
        try:
            data["workspace"]["max_upload_mb"] = max(1.0, min(200.0, float(upload_env.strip())))
            overrides["workspace.max_upload_mb"] = "FLOWDRAFT_MAX_UPLOAD_MB"
        except ValueError:
            pass

    try:
        effective = AppConfig.model_validate(data)
    except Exception:
        effective = stored
    return effective, stored, overrides


def _toml_value(val: Any) -> str:
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, int):
        return str(val)
    if isinstance(val, float):
        return repr(val)
    if isinstance(val, str):
        return json.dumps(val, ensure_ascii=False)
    if isinstance(val, list):
        return "[" + ", ".join(_toml_value(item) for item in val) + "]"
    raise TypeError(f"Unsupported TOML value type: {type(val)!r}")


def serialize_toml(data: dict[str, Any]) -> str:
    lines: list[str] = []
    top_scalars = [(k, v) for k, v in data.items() if not isinstance(v, dict) and v is not None]
    for k, v in top_scalars:
        lines.append(f"{k} = {_toml_value(v)}")
    if top_scalars:
        lines.append("")
    for sec, body in data.items():
        if not isinstance(body, dict):
            continue
        lines.append(f"[{sec}]")
        for k, v in body.items():
            if v is None:
                continue
            if isinstance(v, dict):
                continue
            lines.append(f"{k} = {_toml_value(v)}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def save_config_patch(patch: dict[str, Any], path: Path | None = None) -> Path:
    """Merge partial section updates into config.toml while preserving unknown sections and provider.api_key."""
    cfg_path = path or resolve_config_path()
    raw = load_raw_toml(cfg_path)
    stored = load_stored_config(cfg_path).model_dump(mode="python")
    for sec in CONFIG_SECTIONS:
        if sec in patch and isinstance(patch[sec], dict):
            merged = {**stored[sec], **{k: v for k, v in patch[sec].items() if k != "api_key" and v is not None}}
            # Allow explicitly clearing api_key_file with empty string
            if sec == "provider" and "api_key_file" in patch[sec] and not (patch[sec]["api_key_file"] or "").strip():
                merged["api_key_file"] = None
            stored[sec] = merged
    validated = AppConfig.model_validate(stored).model_dump(mode="python")

    out: dict[str, Any] = {}
    for sec in CONFIG_SECTIONS:
        sec_dict = dict(validated[sec])
        if sec == "provider":
            existing_key = get_toml_provider_api_key(cfg_path)
            if existing_key:
                sec_dict = {"base_url": sec_dict["base_url"], "api_key": existing_key, **{k: v for k, v in sec_dict.items() if k != "base_url"}}
        out[sec] = sec_dict
    for k, v in raw.items():
        if k not in CONFIG_SECTIONS:
            out[k] = v

    atomic_write_bytes(cfg_path, serialize_toml(out).encode("utf-8"), mode=0o600)
    return cfg_path


def reset_config_sections(section: str | None = None, path: Path | None = None) -> Path:
    """Reset one section or all AppConfig sections to defaults, preserving provider.api_key and unknown sections."""
    cfg_path = path or resolve_config_path()
    defaults = AppConfig().model_dump(mode="python")
    if section:
        if section not in CONFIG_SECTIONS:
            raise ValueError(f"未知配置段: {section}（可选: {', '.join(CONFIG_SECTIONS)}）")
        return save_config_patch({section: defaults[section]}, cfg_path)
    return save_config_patch(defaults, cfg_path)


def inspect_credentials(effective: AppConfig, path: Path | None = None) -> dict[str, Any]:
    """Return masked credential readiness for image provider and LLM intelligence (never exposes secrets)."""
    cfg_path = path or resolve_config_path()
    img_source: str | None = None
    if os.environ.get("FLOWDRAFT_IMAGE_API_KEY"):
        img_source = "env:FLOWDRAFT_IMAGE_API_KEY"
    elif os.environ.get("OPENAI_API_KEY") and os.environ.get("OPENAI_BASE_URL"):
        img_source = "env:OPENAI_API_KEY"
    elif effective.provider.api_key_file and Path(effective.provider.api_key_file).expanduser().is_file():
        img_source = f"file:{effective.provider.api_key_file}"
    elif get_toml_provider_api_key(cfg_path):
        img_source = f"toml:{cfg_path}"

    llm_source: str | None = None
    if os.environ.get("FLOWDRAFT_LLM_API_KEY"):
        llm_source = "env:FLOWDRAFT_LLM_API_KEY"
    elif os.environ.get("OPENAI_API_KEY"):
        llm_source = "env:OPENAI_API_KEY"

    return {
        "image_provider_ready": img_source is not None,
        "image_provider_source": img_source,
        "intelligence_ready": llm_source is not None,
        "intelligence_source": llm_source,
    }


def get_config_snapshot(path: Path | None = None) -> dict[str, Any]:
    from .vision import VisionEngineFactory

    cfg_path = path or resolve_config_path()
    effective, stored, env_overrides = resolve_effective_config(cfg_path)
    wp = WorkspacePaths.resolve()
    try:
        vision_status = VisionEngineFactory.probe(effective.vision.mode).to_dict()
    except Exception as exc:
        vision_status = {"mode": effective.vision.mode, "active_backend": "unavailable", "degraded": True, "reason": str(exc)}
    return {
        "config_path": str(cfg_path),
        "exists": cfg_path.is_file(),
        "effective": effective.model_dump(mode="json"),
        "stored": stored.model_dump(mode="json"),
        "env_overrides": env_overrides,
        "credentials": inspect_credentials(effective, cfg_path),
        "vision_status": vision_status,
        "paths": {
            "config": str(cfg_path),
            "home": str(wp.home),
            "db": str(wp.db),
            "output": str(wp.output),
            "public_host": os.environ.get("FLOWDRAFT_PUBLIC_HOST") or "127.0.0.1",
        },
    }


def test_engine_connections(target: Literal["all", "provider", "intelligence"] = "all") -> dict[str, Any]:
    """Probe image provider and/or LLM gateway reachability and latency."""
    effective, _, _ = resolve_effective_config()
    creds = inspect_credentials(effective)
    results: dict[str, Any] = {}

    if target in ("all", "provider"):
        if effective.provider.name == "mock":
            results["provider"] = {"ok": True, "mode": "mock", "latency_ms": 0, "detail": "Mock 离线生图引擎就绪"}
        elif not creds["image_provider_ready"]:
            results["provider"] = {"ok": False, "mode": "api", "latency_ms": 0, "detail": "未找到生图 API 凭据"}
        else:
            t0 = time.perf_counter()
            try:
                url = effective.provider.base_url.rstrip("/") + "/models"
                r = httpx.get(url, timeout=8.0)
                ms = round((time.perf_counter() - t0) * 1000)
                ok = r.status_code < 500
                results["provider"] = {
                    "ok": ok,
                    "mode": "api",
                    "status_code": r.status_code,
                    "latency_ms": ms,
                    "detail": f"HTTP {r.status_code} ({effective.provider.base_url})",
                }
            except Exception as exc:
                ms = round((time.perf_counter() - t0) * 1000)
                results["provider"] = {"ok": False, "mode": "api", "latency_ms": ms, "detail": str(exc)}

    if target in ("all", "intelligence"):
        if effective.intelligence.mode == "mock" or (effective.intelligence.mode == "auto" and not creds["intelligence_ready"]):
            results["intelligence"] = {"ok": True, "mode": "mock", "latency_ms": 0, "detail": "Mock 离线智能引擎就绪"}
        elif not creds["intelligence_ready"]:
            results["intelligence"] = {"ok": False, "mode": effective.intelligence.mode, "latency_ms": 0, "detail": "未找到 LLM API 凭据"}
        else:
            t0 = time.perf_counter()
            try:
                url = effective.intelligence.base_url.rstrip("/") + "/models"
                r = httpx.get(url, timeout=8.0)
                ms = round((time.perf_counter() - t0) * 1000)
                ok = r.status_code < 500
                results["intelligence"] = {
                    "ok": ok,
                    "mode": "openai",
                    "status_code": r.status_code,
                    "latency_ms": ms,
                    "detail": f"HTTP {r.status_code} ({effective.intelligence.base_url})",
                }
            except Exception as exc:
                ms = round((time.perf_counter() - t0) * 1000)
                results["intelligence"] = {"ok": False, "mode": "openai", "latency_ms": ms, "detail": str(exc)}

    return results
