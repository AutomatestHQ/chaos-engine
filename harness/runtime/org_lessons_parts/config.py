"""Org-hub.json config loading, validation, and per-repo opt-out (REQ-1 / REQ-2)."""
from __future__ import annotations
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from runtime.org_lessons_parts.constants import (
    CONFIG_FIELDS,
    CONFIG_REQUIRED,
    ENV_OPT_OUT,
    FORBIDDEN_CONFIG_FIELDS,
    ORG_HUB_FILENAME,
    SCHEMA_VERSION,
)
from runtime import user_overlay
HUB_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_USERINFO_RE = re.compile(r"(://)([^/@:\s]+)(:([^/@\s]*))?@")
_SCP_USERINFO_RE = re.compile(r"^([A-Za-z0-9._~-]+)@([A-Za-z0-9.-]+:)")
class ConfigError(ValueError):
    """org-hub.json is invalid. Nothing else changes."""
@dataclass
class HubConfig:
    schema: int
    hubId: str
    url: str
    branch: str = "main"
    packRef: str = "latest-tag"
    contribute: bool = False
    consume: bool = False
    requireSigned: bool = False
    allowEnforce: bool = False
    syncOnUpgrade: bool = True
    allowedHosts: tuple[str, ...] = ()
    source_path: Path | None = None
    # Per-repo raw opt-out flags read before full validation.
    raw_contribute: bool | None = None
    raw_consume: bool | None = None
def _read_json(path: Path) -> dict:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        raise ConfigError(f"unreadable config: {error.__class__.__name__}") from error
    try:
        document = json.loads(text)
    except (json.JSONDecodeError, ValueError) as error:
        raise ConfigError("invalid JSON") from error
    if not isinstance(document, dict):
        raise ConfigError("config must be a JSON object")
    return document
def _bool(value: object, name: str) -> bool:
    if isinstance(value, bool):
        return value
    raise ConfigError(f"field {name} must be a boolean")
def strip_userinfo(url: str) -> str:
    """Remove ``user:token@`` userinfo from a URL for printing (REQ-18)."""
    text = str(url or "")
    text = _USERINFO_RE.sub(r"\1", text)
    text = _SCP_USERINFO_RE.sub(r"\2", text)
    return text
def _compare_url(url: str) -> str:
    """Normalized URL for equality with the configured hub URL."""
    text = strip_userinfo(str(url or "").strip()).rstrip("/")
    if text.endswith(".git"):
        text = text[: -len(".git")]
    return text.rstrip("/").lower()
def _validate_document(document: dict, *, source: Path) -> HubConfig:
    for key in document:
        key_name = str(key)
        lowered = key_name.lower()
        if lowered in {name.lower() for name in FORBIDDEN_CONFIG_FIELDS} or "token" in lowered or "auth" in lowered or "secret" in lowered or "password" in lowered:
            raise ConfigError(f"forbidden field: {key_name}; no auth/token field allowed")
        if key_name not in CONFIG_FIELDS:
            raise ConfigError(f"unknown field: {key_name}")
    for required in CONFIG_REQUIRED:
        if required not in document:
            raise ConfigError(f"missing required field: {required}")
    if document.get("schema") != SCHEMA_VERSION:
        raise ConfigError("field schema must be 1")
    hub_id = document.get("hubId")
    if not isinstance(hub_id, str) or not HUB_ID_RE.fullmatch(hub_id) or ".." in hub_id:
        raise ConfigError("field hubId is invalid")
    url = document.get("url")
    if not isinstance(url, str) or not url.strip():
        raise ConfigError("field url must be a non-empty string")
    branch = document.get("branch", "main")
    if not isinstance(branch, str) or not branch.strip():
        raise ConfigError("field branch must be a non-empty string")
    pack_ref = document.get("packRef", "latest-tag")
    if not isinstance(pack_ref, str) or not pack_ref.strip():
        raise ConfigError("field packRef must be a non-empty string")
    contribute = _bool(document.get("contribute", False), "contribute")
    consume = _bool(document.get("consume", False), "consume")
    require_signed = _bool(document.get("requireSigned", False), "requireSigned")
    allow_enforce = _bool(document.get("allowEnforce", False), "allowEnforce")
    sync_on_upgrade = _bool(document.get("syncOnUpgrade", True), "syncOnUpgrade")
    allowed = document.get("allowedHosts", [])
    if not isinstance(allowed, list) or any(not isinstance(item, str) for item in allowed):
        raise ConfigError("field allowedHosts must be a list of strings")
    return HubConfig(
        schema=SCHEMA_VERSION,
        hubId=hub_id,
        url=url.strip(),
        branch=branch.strip(),
        packRef=pack_ref.strip(),
        contribute=contribute,
        consume=consume,
        requireSigned=require_signed,
        allowEnforce=allow_enforce,
        syncOnUpgrade=sync_on_upgrade,
        allowedHosts=tuple(item.strip().lower() for item in allowed if item.strip()),
        source_path=source,
    )
def config_paths(project: Path) -> tuple[Path, Path]:
    """(project overlay path, user-scope path)."""
    project = Path(project)
    project_path = user_overlay.project_overlay(project) / ORG_HUB_FILENAME
    user_path = user_overlay.user_scope_overlay() / ORG_HUB_FILENAME
    return project_path, user_path
def _env_opted_out() -> bool:
    return os.environ.get(ENV_OPT_OUT, "").strip().lower() == "off"
def load_config(project: Path) -> HubConfig | None:
    """Load org-hub.json. ``None`` when feature is off. Raises ``ConfigError``.

    Project overlay wins over user-scope. Per-repo opt-out (contribute/consume
    false or CHAOS_ENGINE_ORG_HUB=off) overrides user-scope opt-in.
    """
    project_path, user_path = config_paths(project)
    project_exists = project_path.is_file()
    user_exists = user_path.is_file()
    if not project_exists and not user_exists:
        return None
    source = project_path if project_exists else user_path
    document = _read_json(source)
    raw_contribute = document.get("contribute") if isinstance(document.get("contribute"), bool) else None
    raw_consume = document.get("consume") if isinstance(document.get("consume"), bool) else None
    cfg = _validate_document(document, source=source)
    cfg.raw_contribute = raw_contribute
    cfg.raw_consume = raw_consume
    return cfg
def env_opted_out() -> bool:
    return _env_opted_out()
def contribute_allowed(cfg: HubConfig, project: Path) -> bool:
    if _env_opted_out():
        return False
    if cfg.raw_contribute is False:
        return False
    if not cfg.contribute:
        return False
    return True
def consume_allowed(cfg: HubConfig, project: Path) -> bool:
    if _env_opted_out():
        return False
    if cfg.raw_consume is False:
        return False
    if not cfg.consume:
        return False
    return True
def url_matches(cfg: HubConfig, remote_url: str) -> bool:
    return _compare_url(remote_url) == _compare_url(cfg.url)
def config_safe_url(cfg: HubConfig) -> str:
    return strip_userinfo(cfg.url)
def safe_url(url: str) -> str:
    return strip_userinfo(url)
