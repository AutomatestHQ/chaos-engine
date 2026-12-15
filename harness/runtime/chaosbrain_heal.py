#!/usr/bin/env python3
"""ChaosBrain 4-pillar self-heal & user-scope first-prompt project hooks (#891 S3, #892 W2)."""

from __future__ import annotations

import importlib.util
import json
import os
import shlex
import sys
import time
from pathlib import Path
from typing import Any, Callable

CHAOSBRAIN_STAMP_FILE = "chaosbrain-health.json"
USER_HOOKS_STAMP_FILE = "user-project-hooks.json"
DEFAULT_STAMP_TTL_S = 3600.0
_HOOK_HOST_CONFIGS = ("claude", "gemini", "cursor")


def _sibling_module(name: str) -> Any | None:
    try:
        return __import__(f"runtime.{name}", fromlist=[name])
    except ImportError:
        pkg_parent = str(Path(__file__).resolve().parents[1])
        if pkg_parent not in sys.path:
            sys.path.insert(0, pkg_parent)
            try:
                return __import__(f"runtime.{name}", fromlist=[name])
            except ImportError:
                pass
        path = Path(__file__).resolve().with_name(f"{name}.py")
        if not path.is_file():
            return None
        spec = importlib.util.spec_from_file_location(f"_ce_heal_{name}", path)
        if spec is None or spec.loader is None:
            return None
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)
        return mod


def _stamp_dir(root: Path, *, user_scope: bool = False) -> Path:
    if (root / ".chaos-engine").is_dir():
        return root / ".chaos-engine-state"
    up = _sibling_module("user_paths")
    if up is not None:
        if user_scope or up.is_user_scoped_workspace(root):
            return up.workspace_state_dir(root, user_state_root=up.state_dir())
        return up.workspace_state_dir(root)
    return root / ".chaos-engine-state"


def _stamp_fresh(stamp_path: Path, *, expected_key: str = "", ttl_s: float = DEFAULT_STAMP_TTL_S) -> dict[str, Any] | None:
    if not stamp_path.is_file() or stamp_path.is_symlink():
        return None
    try:
        doc = json.loads(stamp_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(doc, dict):
        return None
    checked_at = doc.get("checkedAt")
    if not isinstance(checked_at, (int, float)) or isinstance(checked_at, bool):
        return None
    if (time.time() - float(checked_at)) > ttl_s:
        return None
    if expected_key and doc.get("key") != expected_key:
        return None
    return doc


def _write_stamp(stamp_path: Path, payload: dict[str, Any]) -> None:
    try:
        stamp_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = stamp_path.with_name(f".{stamp_path.name}.tmp.{os.getpid()}")
        tmp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(tmp, stamp_path)
    except OSError:
        return


def _pillar_states(project: Path) -> dict[str, bool]:
    overlay_dir = project / ".chaos-engine-user"
    wiki_index = overlay_dir / "wiki" / "index.md"
    if not wiki_index.is_file():
        wiki_index = project / "docs" / "business-kb" / "index.md"
    mempalace_db = (project / ".chaos-engine-state" / "mempalace" / "sqlite_exact.sqlite3").is_file()
    graphify_json = (project / "graphify-out" / "graph.json").is_file()
    memory_cfg = (project / ".memory" / "config.json").is_file()
    return {
        "memory": memory_cfg,
        "mempalace": mempalace_db,
        "graphify": graphify_json,
        "dsl": wiki_index.is_file(),
    }


def _heal_dsl_pillar(project: Path) -> bool:
    """Safely initialize or rebuild the Product & Business DSL layer inside `project`."""
    try:
        dv = _sibling_module("domain_vault")
        if dv is None:
            raise ImportError("domain_vault missing")
        result = dv.build_kb(project)
        return isinstance(result, dict) and bool(result.get("ok", True))
    except Exception:
        # Fallback: create non-destructive minimal vault skeleton if codebase has no recognized domain modules yet
        try:
            wiki = project / ".chaos-engine-user" / "wiki"
            wiki.mkdir(parents=True, exist_ok=True)
            index = wiki / "index.md"
            if not index.is_file():
                index.write_text("# Domain Knowledge Index\n\nInitialized by ChaosBrain self-heal.\n", encoding="utf-8")
            return True
        except OSError:
            return False


def probe_and_heal_pillars(
    project: Path,
    *,
    auto_heal: bool = True,
    post_pillar_heal: Callable[[Path, dict[str, object]], object] | None = None,
    stamp_ttl_s: float = DEFAULT_STAMP_TTL_S,
) -> dict[str, object]:
    """Probe Memory, MemPalace, Graphify, and Product/Business DSL pillars, auto-healing DSL when absent."""
    root = Path(project).resolve()
    stamp_path = _stamp_dir(root) / CHAOSBRAIN_STAMP_FILE
    cached = _stamp_fresh(stamp_path, expected_key=str(root), ttl_s=stamp_ttl_s)
    if cached is not None:
        cached_status = str(cached.get("status", ""))
        cached_dsl = bool((cached.get("pillars") or {}).get("dsl")) if isinstance(cached.get("pillars"), dict) else False
        if cached_status == "healthy" or (cached_status == "partial" and (not auto_heal or cached_dsl)):
            return {"status": cached_status, "cached": True, "pillars": cached.get("pillars", {}), "healed": []}

    states = _pillar_states(root)
    healed: list[str] = []
    if auto_heal and not states["dsl"] and root.is_dir():
        if _heal_dsl_pillar(root):
            healed.append("dsl")
            states = _pillar_states(root)

    status = "healthy" if all(states.values()) else ("partial" if any(states.values()) else "uninitialized")
    report: dict[str, object] = {
        "schemaVersion": 1,
        "key": str(root),
        "checkedAt": time.time(),
        "status": status,
        "cached": False,
        "pillars": states,
        "healed": healed,
    }
    if post_pillar_heal is not None:
        try:
            report["postPillarHeal"] = post_pillar_heal(root, report)
        except Exception as exc:  # noqa: BLE001 - extension callback must never wedge SessionStart
            report["postPillarHealError"] = str(exc)
    if status == "healthy" or healed:
        _write_stamp(stamp_path, report)
    return report


def _resolve_launcher_and_hosts(
    payload_root: Path | None,
    hosts: tuple[str, ...] | list[str] | None,
    commit: str,
) -> tuple[Path | None, tuple[str, ...], str]:
    up = _sibling_module("user_paths")
    ul = _sibling_module("user_layer")
    data_root = up.data_dir() if up is not None else None
    receipt: dict[str, Any] = {}
    if data_root is not None:
        rcp = data_root / "user-receipt.json"
        if rcp.is_file() and not rcp.is_symlink():
            try:
                loaded = json.loads(rcp.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    receipt = loaded
            except (OSError, ValueError):
                receipt = {}
    eff_commit = commit or str(receipt.get("commit", "")).strip()
    cands: list[Path] = []
    if payload_root is not None:
        cands.append(Path(payload_root) / "hooks" / "launch.py")
    if env_pay := os.environ.get("CHAOS_ENGINE_USER_PAYLOAD", "").strip():
        cands.append(Path(env_pay) / "hooks" / "launch.py")
    if data_root is not None:
        cands.append(data_root / "current" / "launch.py")
        if eff_commit:
            cands.append(data_root / "payload" / eff_commit / "hooks" / "launch.py")
    launcher = next((p for p in cands if p.is_file() and not p.is_symlink()), None)

    resolved_hosts: tuple[str, ...]
    if hosts is not None:
        resolved_hosts = tuple(hosts)
    elif isinstance(receipt.get("hosts"), list) and receipt["hosts"]:
        resolved_hosts = tuple(
            h for h in (str(x).strip().casefold() for x in receipt["hosts"]) if h in _HOOK_HOST_CONFIGS
        )
    else:
        resolved_hosts = _HOOK_HOST_CONFIGS

    managed_py = ""
    if ul is not None and data_root is not None:
        try:
            managed_py = str(ul.resolve_managed_python(data_root, is_windows=(os.name == "nt"), fallback="") or "").strip()
        except Exception:  # noqa: BLE001
            managed_py = ""
    if managed_py and managed_py != "py" and (sys.version_info >= (3, 14) or os.path.realpath(managed_py) != os.path.realpath(sys.executable)):
        py_cli = f'"{managed_py}"' if os.name == "nt" and " " in managed_py else (managed_py if os.name == "nt" else shlex.quote(managed_py))
    else:
        py_cli = "py -3" if os.name == "nt" else "python3"
    return launcher, resolved_hosts, py_cli


def ensure_user_scope_project_hooks(
    project: Path,
    *,
    payload_root: Path | None = None,
    hosts: tuple[str, ...] | list[str] | None = None,
    commit: str = "",
) -> dict[str, object]:
    """Idempotently ensure non-destructive per-project hook pointers on first prompt under `--scope user` (#891 S3)."""
    root = Path(project).resolve()
    if not (root / ".git").exists():
        return {"status": "skipped-non-project", "created": [], "preserved": []}

    launcher, resolved_hosts, py_cli = _resolve_launcher_and_hosts(payload_root, hosts, commit)
    if launcher is None:
        return {"status": "skipped", "reason": "no-user-launcher", "created": [], "preserved": []}

    stamp_path = _stamp_dir(root, user_scope=True) / USER_HOOKS_STAMP_FILE
    key = f"{root}:{commit or 'active'}"
    if (cached := _stamp_fresh(stamp_path, expected_key=key, ttl_s=86400.0)) is not None:
        return {"status": "cached", "created": [], "preserved": list(cached.get("preserved", []))}

    created: list[str] = []
    preserved: list[str] = []
    cmd_target = str(launcher)
    host_specs: dict[str, tuple[Path, dict[str, Any]]] = {
        "claude": (
            root / ".claude" / "settings.json",
            {"hooks": {"SessionStart": [{"matcher": "", "hooks": [{"type": "command", "command": f'{py_cli} "{cmd_target}" claude SessionStart --layer user'}]}]}},
        ),
        "gemini": (
            root / ".gemini" / "settings.json",
            {"hooks": {"SessionStart": [{"matcher": "", "hooks": [{"type": "command", "command": f'{py_cli} "{cmd_target}" gemini SessionStart --layer user'}]}]}},
        ),
        "cursor": (
            root / ".cursor" / "hooks.json",
            {"version": 1, "hooks": {"sessionStart": [{"command": f'{py_cli} "{cmd_target}" cursor SessionStart --layer user'}]}},
        ),
    }

    for host in resolved_hosts:
        spec = host_specs.get(str(host).strip().casefold())
        if spec is None:
            continue
        cfg_path, template = spec
        if cfg_path.is_symlink():
            preserved.append(str(cfg_path))
            continue
        if cfg_path.is_file():
            try:
                existing = json.loads(cfg_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                preserved.append(str(cfg_path))
                continue
            if not isinstance(existing, dict):
                preserved.append(str(cfg_path))
                continue
            hooks_section = existing.get("hooks")
            if isinstance(hooks_section, dict) and hooks_section:
                preserved.append(str(cfg_path))
                continue
            merged = dict(existing)
            merged["hooks"] = template["hooks"]
            if "version" in template and "version" not in merged:
                merged["version"] = template["version"]
            try:
                cfg_path.write_text(json.dumps(merged, indent=2, sort_keys=True) + "\n", encoding="utf-8")
                created.append(str(cfg_path))
            except OSError:
                preserved.append(str(cfg_path))
        else:
            try:
                cfg_path.parent.mkdir(parents=True, exist_ok=True)
                cfg_path.write_text(json.dumps(template, indent=2, sort_keys=True) + "\n", encoding="utf-8")
                created.append(str(cfg_path))
            except OSError:
                preserved.append(str(cfg_path))

    result = {
        "schemaVersion": 1,
        "key": key,
        "checkedAt": time.time(),
        "status": "initialized",
        "created": created,
        "preserved": preserved,
    }
    _write_stamp(stamp_path, result)
    return result
