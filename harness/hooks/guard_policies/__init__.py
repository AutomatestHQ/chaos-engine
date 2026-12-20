"""Registry and lazy loader for pure-stdlib guard policy modules."""

from __future__ import annotations

from pathlib import Path

_POLICY_DIR = Path(__file__).resolve().parent
PRETOOL_POLICY_ORDER = (
    "scout_taint",
    "delete_guard",
    "direct_memory_write",
    "scope_freeze",
    "anti_bypass",
)
_CACHE: dict[str, tuple[int, object]] = {}


def load_policy(name: str, load_module_fn, host_globals: dict | None = None):
    """Lazily load one sibling policy module with mtime check and bind *host_globals*."""
    path = _POLICY_DIR / f"{name}.py"
    try:
        mtime = path.stat().st_mtime_ns
    except OSError:
        mtime = -1
    cached = _CACHE.get(name)
    if cached is not None and cached[0] == mtime:
        module = cached[1]
    else:
        module = load_module_fn(f"_ce_guard_policy_{name}", path)
        _CACHE[name] = (mtime, module)
    if host_globals is not None:
        module._G = host_globals
    return module


def evaluate_pretool_policies(handlers: dict[str, object]) -> str:
    """Run registered PreToolUse policy checks in fixed security-first order."""
    for name in PRETOOL_POLICY_ORDER:
        check = handlers.get(name)
        if callable(check):
            reason = check()
            if reason:
                return str(reason)
    return ""
