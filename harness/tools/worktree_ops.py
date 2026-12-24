#!/usr/bin/env python3
"""Scoped per-worktree PID/socket disposal, multi-root warnings, ACP -32003 quota fallback & env_secrets guard."""
from __future__ import annotations

import json
import os
import signal
from pathlib import Path
from typing import Any

ACP_QUOTA_ERROR_CODE = -32003
DEPRECATED_SECRET_PATHS = ("/secret", "env_secrets")


def register_worktree_worker(registry_path: Path, worktree: Path, *, pid: int, socket_path: str = "") -> dict[str, Any]:
    """Record a spawned worker PID/socket keyed strictly by worktree realpath."""
    reg = Path(registry_path)
    data: dict[str, list[dict[str, Any]]] = {}
    if reg.is_file():
        try:
            loaded = json.loads(reg.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data = loaded
        except (OSError, json.JSONDecodeError):
            data = {}
    key = str(Path(worktree).resolve())
    entries = [e for e in data.get(key, []) if e.get("pid") != pid]
    entries.append({"pid": int(pid), "socket": str(socket_path or "")})
    data[key] = entries
    reg.parent.mkdir(parents=True, exist_ok=True)
    reg.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return {"worktree": key, "count": len(entries)}


def dispose_worktree_workers(registry_path: Path, worktree: Path, *, dry_run: bool = False) -> dict[str, Any]:
    """Dispose only workers bound to *worktree* without disrupting sibling worktree agents."""
    reg = Path(registry_path)
    key = str(Path(worktree).resolve())
    if not reg.is_file():
        return {"worktree": key, "disposed_pids": [], "removed_sockets": [], "siblings_untouched": 0}
    data = json.loads(reg.read_text(encoding="utf-8"))
    mine = data.pop(key, []) if isinstance(data, dict) else []
    disposed: list[int] = []
    removed_socks: list[str] = []
    for entry in mine:
        pid = int(entry.get("pid") or 0)
        sock = str(entry.get("socket") or "")
        if pid > 0:
            if not dry_run:
                try:
                    os.kill(pid, signal.SIGTERM)
                except OSError:
                    pass
            disposed.append(pid)
        if sock:
            sp = Path(sock)
            if not dry_run and sp.exists():
                try:
                    sp.unlink()
                except OSError:
                    pass
            removed_socks.append(sock)
    if not dry_run:
        reg.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return {
        "worktree": key,
        "disposed_pids": disposed,
        "removed_sockets": removed_socks,
        "siblings_untouched": sum(len(v) for v in data.values()) if isinstance(data, dict) else 0,
    }


def check_multiroot_scope(workspace_roots: list[Path] | tuple[Path, ...]) -> str | None:
    """Emit an explicit warning when multi-root CLI scoping defaults to the first workspace folder."""
    if len(workspace_roots) > 1:
        first = Path(workspace_roots[0]).resolve()
        return f"multi-root workspace detected ({len(workspace_roots)} folders); scoped to first folder: {first}"
    return None


def classify_acp_error(error_code: int) -> dict[str, Any]:
    """Map ACP -32003 quota error immediately to free-to-paid fallback without burning Two-Strike retries."""
    if int(error_code) == ACP_QUOTA_ERROR_CODE:
        return {"action": "fallback_paid_tier", "consume_two_strike": False, "code": ACP_QUOTA_ERROR_CODE}
    return {"action": "standard_error", "consume_two_strike": True, "code": int(error_code)}


def reject_deprecated_env_secrets(payload_text: str) -> str | None:
    """Block deprecated OpenCode /secret or env_secrets storage directives."""
    lowered = str(payload_text or "").casefold()
    for tok in DEPRECATED_SECRET_PATHS:
        if tok in lowered:
            return f"DENY_DEPRECATED_ENV_SECRETS:{tok}"
    return None
