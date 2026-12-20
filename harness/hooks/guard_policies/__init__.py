"""Registry and lazy loader for pure-stdlib guard policy modules."""

from __future__ import annotations

from pathlib import Path

_POLICY_DIR = Path(__file__).resolve().parent
PRETOOL_POLICY_ORDER = (
    "scout_taint",
    "w2_pre",
    "delete_guard",
    "direct_memory_write",
    "scope_freeze",
    "anti_bypass",
    "w2_barriers",
)
def load_policy(name: str, load_module_fn, host_globals: dict | None = None):
    """Load one sibling policy module via mtime-checked *load_module_fn* and bind *host_globals*."""
    module = load_module_fn(f"_ce_guard_policy_{name}", _POLICY_DIR / f"{name}.py")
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
