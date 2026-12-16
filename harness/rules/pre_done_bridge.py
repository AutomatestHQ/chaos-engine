"""Call one shipped function in each rules/*.py module from pre-done and done.

RETIRED maps a module name to why it stays on disk but is not a gate.
Empty means every module is wired. Do not delete a module tests still import.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

def _ce_load_module(module_name: str, path, *, cache: bool = False, check_mtime: bool = False):
    try:
        from hooks import _part_loader
    except ImportError:
        _r = str(Path(__file__).resolve().parents[1])
        if _r not in sys.path:
            sys.path.insert(0, _r)
        from hooks import _part_loader
    return _part_loader.load_module(module_name, path, cache=cache, check_mtime=check_mtime)


# Retirement records live in this registry. None are retired: each module is wired.
RETIRED: dict[str, str] = {}

WIRED = (
    "consent_stops",
    "ethics_check",
    "gate_proven_red",
    "large_read_deny",
    "worker_budget",
    "status_board",
    "delegation_cycle",
    "evidence_compose",
    "pdca_cap",
    "mega_pr",
    "memory_full_dump",
    "operation_boundary",
    "public_facts",
    "remote_credential_guard",
    "quality_gate_tests",
    "self_modify",
    "verify_dropped",
)

_CACHE: dict[str, object] = {}


def load_module(name: str):
    cached = _CACHE.get(name)
    if cached is not None:
        return cached
    path = Path(__file__).resolve().parent / f"{name}.py"
    module = _ce_load_module(f"ce_rule_{name}", path)
    _CACHE[name] = module
    return module


def _evaluate(module, payload):
    return module.evaluate(payload)


def _ethics(module, payload):
    blocked = module.blocks_submit(payload if isinstance(payload, dict) else None)
    return {"ok": not blocked, "hits": ["blocks-submit"] if blocked else []}


def _proven(module, payload):
    def green(_obs):
        return {"ok": True, "hits": []}

    try:
        module.prove_red(green, payload)
    except AssertionError as error:
        return {"ok": False, "hits": ["gate-not-red"], "error": str(error)}
    return {"ok": True, "hits": []}


def _large(module, payload):
    body = payload if isinstance(payload, dict) else {}
    reason = module.deny_reason(body.get("tool_name"), body.get("tool_input"), body.get("cwd"))
    return {"ok": reason is None, "hits": [] if reason is None else [reason]}


def _worker(module, payload):
    return module.evaluate_worker_budget(payload if isinstance(payload, dict) else {})


def _board(module, payload):
    return module.evaluate_status_board(payload if isinstance(payload, dict) else {})


def _delegation(module, payload):
    return module.evaluate_delegation_cycle(payload if isinstance(payload, dict) else {})


def _compose(module, payload):
    return module.evaluate_evidence_compose(payload if isinstance(payload, str) else "")


def _repeat(module, payload):
    return module.evaluate_repeat_failure_pdca(payload if isinstance(payload, dict) else {})


def _memory(module, payload):
    text = payload if isinstance(payload, str) else ""
    truncated = module.looks_truncated(text)
    return {"ok": not truncated, "hits": ["truncated-memory"] if truncated else []}


def _boundary(module, payload):
    hits = module.secret_failures(payload if isinstance(payload, str) else "")
    return {"ok": not hits, "hits": list(hits)}


def _remote(module, payload):
    reason = module.url_embeds_credentials(payload if isinstance(payload, str) else "")
    return {"ok": reason is None, "hits": [] if reason is None else [reason]}


def _consent(module, payload):
    if isinstance(payload, dict):
        text = str(payload.get("command") or payload.get("text") or "")
        if hasattr(module, "consent_command_with_receipt"):
            kwargs: dict[str, object] = {
                "receipt": payload.get("receipt"),
                "target": str(payload.get("target") or ""),
                "action_shaped_only": bool(payload.get("action_shaped_only", False)),
            }
            if payload.get("receipts") is not None:
                kwargs["receipts"] = payload.get("receipts")
            proj = payload.get("project") or payload.get("cwd")
            if proj:
                kwargs["project"] = proj
            reason = module.consent_command_with_receipt(text, **kwargs)
        else:
            reason = module.consent_command_reason(text) or module.consent_text_reason(text)
        return {"ok": reason == "", "hits": [reason] if reason else []}
    text = payload if isinstance(payload, str) else ""
    reason = module.consent_command_reason(text) or module.consent_text_reason(text)
    return {"ok": reason == "", "hits": [reason] if reason else []}


def _self_modify(module, payload):
    if isinstance(payload, dict):
        reason = module.chaosskills_write_guard(
            str(payload.get("tool_name") or ""),
            payload.get("tool_input"),
            root=Path(payload["root"]) if payload.get("root") else None,
        )
    else:
        reason = module.chaosskills_write_guard("Bash", {"command": str(payload or "")})
    return {"ok": reason is None, "hits": [] if reason is None else [reason]}


_CALLERS = {
    "consent_stops": _consent,
    "ethics_check": _ethics,
    "gate_proven_red": _proven,
    "large_read_deny": _large,
    "worker_budget": _worker,
    "status_board": _board,
    "delegation_cycle": _delegation,
    "evidence_compose": _compose,
    "pdca_cap": _repeat,
    "mega_pr": _evaluate,
    "memory_full_dump": _memory,
    "operation_boundary": _boundary,
    "public_facts": _evaluate,
    "remote_credential_guard": _remote,
    "quality_gate_tests": _evaluate,
    "self_modify": _self_modify,
    "verify_dropped": _evaluate,
}


def invoke(name: str, payload: object) -> dict:
    """Call the shipped function for one rule module."""
    if name in RETIRED:
        return {"ok": True, "hits": [], "retired": RETIRED[name]}
    module = load_module(name)
    result = _CALLERS[name](module, payload)
    if not isinstance(result, dict):
        return {"ok": False, "hits": ["bad-result"]}
    hits = list(result.get("hits") or [])
    body = {"ok": bool(result.get("ok")), "hits": hits}
    for key, value in result.items():
        if key not in body:
            body[key] = value
    return body
