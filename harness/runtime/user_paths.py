"""One resolver for ChaosEngine config, data, state, and cache directories.

Linux and macOS config stay under ``~/.config`` (``delete_guard`` already reads
that tree). Data, state, and cache use the platform directories. An existing
tree at the previous Linux-style path is kept in place; nothing is moved here.
"""

from __future__ import annotations

import hashlib
import os
import re
import sys
from pathlib import Path


def _windows() -> bool:
    return os.name == "nt"


def _darwin() -> bool:
    return sys.platform == "darwin"


def _expand(value: str) -> Path:
    return Path(os.path.expandvars(os.path.expanduser(value)))


def home_dir(*, strict: bool = False) -> Path:
    """Host home. ``CHAOS_ENGINE_USER_HOME`` isolates a test or a contract cell."""
    override = os.environ.get("CHAOS_ENGINE_USER_HOME", "").strip()
    if override:
        return _expand(override)
    try:
        return Path.home()
    except RuntimeError:
        if strict:
            raise
        for key in ("HOME", "USERPROFILE"):
            val = os.environ.get(key, "").strip()
            if val:
                return _expand(val)
        drive = os.environ.get("HOMEDRIVE", "").strip()
        path = os.environ.get("HOMEPATH", "").strip()
        if drive or path:
            return Path(f"{drive}{path}")
        import tempfile

        return Path(tempfile.gettempdir()) / "chaos-engine-home"


def config_dir() -> Path:
    """User config directory. ``CHAOS_ENGINE_CONFIG_HOME`` replaces the default."""
    override = os.environ.get("CHAOS_ENGINE_CONFIG_HOME", "").strip()
    if override:
        return _expand(override)
    if _windows():
        base = os.environ.get("APPDATA", "").strip()
        root = _expand(base) if base else home_dir() / "AppData" / "Roaming"
        return root / "chaos-engine"
    if _darwin():
        return home_dir() / ".config" / "chaos-engine"
    xdg = os.environ.get("XDG_CONFIG_HOME", "").strip()
    root = _expand(xdg) if xdg else home_dir() / ".config"
    return root / "chaos-engine"


def data_dir() -> Path:
    """User data directory. ``CHAOS_ENGINE_USER_DIR`` replaces the default."""
    override = os.environ.get("CHAOS_ENGINE_USER_DIR", "").strip()
    if override:
        return _expand(override)
    if _windows():
        base = os.environ.get("LOCALAPPDATA", "").strip()
        root = _expand(base) if base else home_dir() / "AppData" / "Local"
        return root / "chaos-engine"
    if _darwin():
        return home_dir() / "Library" / "Application Support" / "chaos-engine"
    xdg = os.environ.get("XDG_DATA_HOME", "").strip()
    root = _expand(xdg) if xdg else home_dir() / ".local" / "share"
    return root / "chaos-engine"


def state_dir() -> Path:
    """User state directory. ``CHAOS_ENGINE_STATE_DIR`` replaces the default."""
    override = os.environ.get("CHAOS_ENGINE_STATE_DIR", "").strip()
    if override:
        return _expand(override)
    if _windows():
        base = os.environ.get("LOCALAPPDATA", "").strip()
        root = _expand(base) if base else home_dir() / "AppData" / "Local"
        return root / "chaos-engine" / "state"
    if _darwin():
        return home_dir() / "Library" / "Application Support" / "chaos-engine" / "state"
    xdg = os.environ.get("XDG_STATE_HOME", "").strip()
    root = _expand(xdg) if xdg else home_dir() / ".local" / "state"
    return root / "chaos-engine"


def cache_dir() -> Path:
    """User cache directory. ``CHAOS_ENGINE_CACHE_DIR`` replaces the default."""
    override = os.environ.get("CHAOS_ENGINE_CACHE_DIR", "").strip()
    if override:
        return _expand(override)
    if _windows():
        base = os.environ.get("LOCALAPPDATA", "").strip()
        root = _expand(base) if base else home_dir() / "AppData" / "Local"
        return root / "chaos-engine" / "cache"
    if _darwin():
        return home_dir() / "Library" / "Caches" / "chaos-engine"
    xdg = os.environ.get("XDG_CACHE_HOME", "").strip()
    root = _expand(xdg) if xdg else home_dir() / ".cache"
    return root / "chaos-engine"


def legacy_config_dir() -> Path:
    return home_dir() / ".config" / "chaos-engine"


def legacy_data_dir() -> Path:
    return home_dir() / ".local" / "share" / "chaos-engine"


def legacy_state_dir() -> Path:
    return home_dir() / ".local" / "state" / "chaos-engine"


def download_cache_dir() -> Path:
    """Artifact cache. Linux stays ``~/.cache/chaos-engine/downloads``.

    Windows used to put downloads directly under ``%LOCALAPPDATA%\\chaos-engine``.
    That tree is still read when it is the one that exists.
    """
    preferred = cache_dir() / "downloads"
    if _windows() and not os.environ.get("CHAOS_ENGINE_CACHE_DIR", "").strip():
        base = os.environ.get("LOCALAPPDATA", "").strip()
        root = _expand(base) if base else home_dir() / "AppData" / "Local"
        return prefer_existing(preferred, root / "chaos-engine" / "downloads")
    return preferred


def prefer_existing(preferred: Path, legacy: Path) -> Path:
    """Use ``legacy`` when it already exists and ``preferred`` does not."""
    if preferred == legacy:
        return preferred
    try:
        if legacy.exists() and not preferred.exists():
            return legacy
    except OSError:
        return preferred
    return preferred


SESSION_ID_ENV_KEYS = (
    "CHAOS_ENGINE_SESSION_ID",
    "CODEX_THREAD_ID",
    "OPENCODE_SESSION_ID",
    "ANTIGRAVITY_CONVERSATION_ID",
    "CLAUDE_SESSION_ID",
    "CURSOR_CONVERSATION_ID",
    "GROK_SESSION_ID",
)


def resolve_env_session_id(
    explicit: str | None = None,
    *,
    include_host_env: bool = True,
    strong_tiers_only: bool = False,
) -> str:
    """Resolve explicit session id, else host/harness session env vars."""
    text = str(explicit or "").strip()
    if text:
        return text
    keys = SESSION_ID_ENV_KEYS if include_host_env else SESSION_ID_ENV_KEYS[:1]
    for key in keys:
        val = os.environ.get(key, "").strip()
        if val:
            return val
    resolved = os.environ.get("CHAOS_ENGINE_RESOLVED_IDENTITY", "").strip()
    if ":" in resolved:
        tier, _, sid = resolved.partition(":")
        tier_text = tier.strip()
        sid_text = sid.strip()
        if strong_tiers_only:
            if tier_text in {"T0", "T1"} and sid_text:
                return sid_text
        elif tier_text.casefold() != "none" and sid_text:
            return sid_text
    elif resolved and not strong_tiers_only and resolved.casefold() != "none":
        return resolved
    return ""


def _safe_resolve(path: Path) -> Path:
    try:
        return Path(path).resolve() if not isinstance(path, Path) else path.resolve()
    except (NotImplementedError, OSError):
        return path


def is_user_scoped_workspace(project: Path) -> bool:
    """True when mutable state for *project* should live outside the repo under user state."""
    resolved = _safe_resolve(project)
    if (resolved / ".chaos-engine").is_dir() or (resolved / "harness" / "tool.py").is_file():
        return False
    if (resolved / ".chaos-engine-state").is_dir():
        return False
    if os.environ.get("CHAOS_ENGINE_HOOK_LAYER") == "user":
        return True
    if os.environ.get("CHAOS_ENGINE_USER_PAYLOAD", "").strip():
        return True
    if os.environ.get("CHAOS_ENGINE_SCOPE", "").strip().casefold() in {"user", "both"}:
        return True
    try:
        if os.environ.get("CHAOS_ENGINE_USER_DIR", "").strip() and (data_dir() / "user-receipt.json").is_file():
            return True
        payload_root = _safe_resolve(data_dir() / "payload")
        here = _safe_resolve(Path(__file__))
        if here.is_relative_to(payload_root):
            return True
    except (NotImplementedError, OSError):
        pass
    return False


def workspace_state_dir(project: Path, *, user_state_root: Path | None = None) -> Path:
    """Use in-repo `.chaos-engine-state` when project-scoped; else isolate under user state."""
    resolved = _safe_resolve(project)
    if (resolved / ".chaos-engine").is_dir():
        return resolved / ".chaos-engine-state"
    if user_state_root is None and not is_user_scoped_workspace(resolved):
        return resolved / ".chaos-engine-state"
    base_state = _safe_resolve(Path(user_state_root)) if user_state_root is not None else state_dir()
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", resolved.name or "workspace").strip("-")[:32] or "workspace"
    digest = hashlib.sha256(os.path.normcase(str(resolved)).encode("utf-8")).hexdigest()[:12]
    return base_state / "workspaces" / f"{slug}-{digest}"


def is_user_payload_root(installed_root: Path) -> bool:
    """True when *installed_root* lives under the global user-scope data tree."""
    try:
        resolved = Path(installed_root).resolve()
    except OSError:
        resolved = Path(installed_root)
    if resolved.name in {".chaos-engine", "harness"}:
        return False
    try:
        data = data_dir().resolve()
        if resolved == (data / "current") or resolved.is_relative_to(data / "payload"):
            return True
    except OSError:
        pass
    return resolved.parent.name == "payload" and (resolved / "tool.py").is_file() and (resolved / "install.py").is_file()


def active_user_payload_dir() -> Path | None:
    """Return active global user-scope payload directory when installed."""
    import json

    data = data_dir()
    receipt = data / "user-receipt.json"
    commit = ""
    if receipt.is_file():
        try:
            loaded = json.loads(receipt.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                commit = str(loaded.get("commit") or "").strip()
        except (OSError, ValueError):
            commit = ""
    if commit:
        candidate = data / "payload" / commit
        if (candidate / "tool.py").is_file():
            return candidate
    payload_dir = data / "payload"
    try:
        if payload_dir.is_dir():
            ranked: list[tuple[float, Path]] = []
            for p in payload_dir.iterdir():
                try:
                    if p.is_dir() and (p / "tool.py").is_file():
                        ranked.append((p.stat().st_mtime, p))
                except OSError:
                    continue
            if ranked:
                ranked.sort(key=lambda item: item[0], reverse=True)
                return ranked[0][1]
        current = data / "current"
        return current if (current / "tool.py").is_file() else None
    except OSError:
        return None


def invocation_project_root(installed_root: Path) -> Path:
    """Resolve consumer workspace root even when *installed_root* is a user payload dir."""
    resolved = _safe_resolve(installed_root)
    if resolved.name == ".chaos-engine" or (resolved.name == "harness" and (resolved / "tool.py").is_file()):
        return resolved.parent
    env_project = os.environ.get("CHAOS_ENGINE_PROJECT_DIR", "").strip()
    if env_project:
        try:
            cand = Path(env_project).expanduser().resolve()
            if cand.is_dir():
                return cand
        except OSError:
            pass
    try:
        cwd = Path.cwd().resolve()
    except OSError:
        return Path(".")
    for candidate in (cwd, *cwd.parents):
        try:
            if (candidate / ".chaos-engine").is_dir() or (candidate / ".git").exists():
                return candidate
        except OSError:
            continue
    return cwd


def entry_stamp_path(installed_root: Path, project: Path | None = None) -> Path:
    """Return path to `entry-stamp`, keeping uninitialized user-scope workspaces clean."""
    if installed_root.name == ".chaos-engine":
        return installed_root / "runtime" / "entry-stamp"
    proj = Path(project).resolve() if project is not None else invocation_project_root(installed_root)
    forced_state = state_dir() if is_user_payload_root(installed_root) else None
    return workspace_state_dir(proj, user_state_root=forced_state) / "entry-stamp"


_REWRITE_TOOL_RE = re.compile(r"(?<![/\w.-])\.chaos-engine/tool\.py\b")
_REWRITE_INSTALL_RE = re.compile(r"(?<![/\w.-])\.chaos-engine/install\.py\b")
_REWRITE_ENV_DOCTOR_RE = re.compile(r"(?<![/\w.-])\.chaos-engine/scripts/ci/env_doctor\.py\b")


def _running_from_user_payload() -> bool:
    try:
        data_resolved = _safe_resolve(data_dir())
        here = _safe_resolve(Path(__file__))
        if here.is_relative_to(data_resolved / "payload") or here.is_relative_to(data_resolved / "current"):
            return True
    except (NotImplementedError, OSError):
        pass
    parents = Path(__file__).resolve().parents
    return len(parents) >= 3 and parents[2].name == "payload" and (parents[1] / "tool.py").is_file()


def has_active_user_cli(installed_root: Path | None = None, project: Path | None = None) -> bool:
    """True when `.chaos-engine/tool.py` is absent in *project* and a user-scope CLI is active."""
    proj = _safe_resolve(
        Path(project)
        if project is not None
        else (invocation_project_root(installed_root) if installed_root is not None else Path.cwd())
    )
    if (proj / ".chaos-engine" / "tool.py").is_file() or (
        installed_root is not None and installed_root.name == ".chaos-engine"
    ):
        return False
    if (proj / "harness" / "tool.py").is_file() and not (
        installed_root is not None and is_user_payload_root(installed_root)
    ):
        return False
    if os.environ.get("CHAOS_ENGINE_TOOL_PY", "").strip():
        return True
    if installed_root is not None and is_user_payload_root(installed_root):
        return True
    if os.environ.get("CHAOS_ENGINE_HOOK_LAYER") == "user":
        return True
    if os.environ.get("CHAOS_ENGINE_USER_PAYLOAD", "").strip():
        return True
    if os.environ.get("CHAOS_ENGINE_SCOPE", "").strip().casefold() in {"user", "both"}:
        return True
    if os.environ.get("CHAOS_ENGINE_USER_DIR", "").strip() and (
        (data_dir() / "user-receipt.json").is_file()
        or (data_dir() / "current" / "tool.py").is_file()
        or active_user_payload_dir() is not None
    ):
        return True
    return _running_from_user_payload()


def tool_cli_for_root(installed_root: Path | None = None, project: Path | None = None) -> str:
    """Render `.chaos-engine/tool.py` for project installs or active user-scope `tool.py`."""
    proj = _safe_resolve(
        Path(project)
        if project is not None
        else (invocation_project_root(installed_root) if installed_root is not None else Path.cwd())
    )
    if not has_active_user_cli(installed_root, proj):
        return ".chaos-engine/tool.py"
    env_tool = os.environ.get("CHAOS_ENGINE_TOOL_PY", "").strip()
    if env_tool:
        return Path(env_tool).expanduser().as_posix()
    current = data_dir() / "current" / "tool.py"
    if current.is_file():
        return current.as_posix()
    env_payload = os.environ.get("CHAOS_ENGINE_USER_PAYLOAD", "").strip()
    if env_payload and (Path(env_payload) / "tool.py").is_file():
        return (Path(env_payload) / "tool.py").as_posix()
    if installed_root is not None and (installed_root / "tool.py").is_file():
        return (installed_root / "tool.py").as_posix()
    payload = active_user_payload_dir()
    if payload is not None and (payload / "tool.py").is_file():
        return (payload / "tool.py").as_posix()
    here_tool = Path(__file__).resolve().parents[1] / "tool.py"
    if here_tool.is_file() and is_user_payload_root(here_tool.parent):
        return here_tool.as_posix()
    return current.as_posix()


def _payload_rel_cli(rel: str, installed_root: Path | None = None, project: Path | None = None) -> str:
    """Render `.chaos-engine/<rel>` for project installs or active user-scope payload."""
    proj = _safe_resolve(
        Path(project)
        if project is not None
        else (invocation_project_root(installed_root) if installed_root is not None else Path.cwd())
    )
    default_cli = f".chaos-engine/{rel}"
    if (proj / ".chaos-engine" / rel).is_file() or not has_active_user_cli(installed_root, proj):
        return default_cli
    env_payload = os.environ.get("CHAOS_ENGINE_USER_PAYLOAD", "").strip()
    if env_payload and (Path(env_payload) / rel).is_file():
        return (Path(env_payload) / rel).as_posix()
    if installed_root is not None and (installed_root / rel).is_file():
        return (installed_root / rel).as_posix()
    payload = active_user_payload_dir()
    if payload is not None and (payload / rel).is_file():
        return (payload / rel).as_posix()
    current_target = data_dir() / "current" / rel
    if current_target.is_file():
        return current_target.as_posix()
    here_target = Path(__file__).resolve().parents[1] / rel
    if here_target.is_file() and is_user_payload_root(Path(__file__).resolve().parents[1]):
        return here_target.as_posix()
    return current_target.as_posix()


def install_cli_for_root(installed_root: Path | None = None, project: Path | None = None) -> str:
    """Render `.chaos-engine/install.py` for project installs or active user-scope `install.py`."""
    return _payload_rel_cli("install.py", installed_root=installed_root, project=project)


def env_doctor_cli_for_root(installed_root: Path | None = None, project: Path | None = None) -> str:
    """Render `.chaos-engine/scripts/ci/env_doctor.py` for project or active user-scope installs."""
    return _payload_rel_cli("scripts/ci/env_doctor.py", installed_root=installed_root, project=project)


def rewrite_cli_paths(
    text: str,
    *,
    installed_root: Path | None = None,
    project: Path | None = None,
) -> str:
    """Rewrite `.chaos-engine/{tool,install,scripts/ci/env_doctor}.py` prompts when user scope is active."""
    if ".chaos-engine/" not in text:
        return text
    tool_cli = tool_cli_for_root(installed_root=installed_root, project=project)
    install_cli = install_cli_for_root(installed_root=installed_root, project=project)
    doctor_cli = env_doctor_cli_for_root(installed_root=installed_root, project=project)
    out = text
    if tool_cli != ".chaos-engine/tool.py":
        out = _REWRITE_TOOL_RE.sub(lambda _m: tool_cli, out)
    if install_cli != ".chaos-engine/install.py":
        out = _REWRITE_INSTALL_RE.sub(lambda _m: install_cli, out)
    if doctor_cli != ".chaos-engine/scripts/ci/env_doctor.py":
        out = _REWRITE_ENV_DOCTOR_RE.sub(lambda _m: doctor_cli, out)
    return out


def project_root(start: Path | None = None) -> Path:
    """Resolve the enclosing ChaosEngine project root (overlay, source checkout, or legacy)."""
    here = _safe_resolve(Path(start) if start is not None else Path.cwd())
    for candidate in (here, *here.parents):
        if (
            (candidate / ".chaos-engine").is_dir()
            or (candidate / "harness" / "tool.py").is_file()
            or (candidate / "installer" / "install.py").is_file()
            or (candidate / "chaos-engine" / "install.py").is_file()
        ):
            return candidate
    return here
