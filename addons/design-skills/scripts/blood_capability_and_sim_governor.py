#!/usr/bin/env python3
"""Clean-room Blood v0.0.30 & Psychoscript v0.23.0 Agentic Runtime Patterns."""

from __future__ import annotations

import ast
from dataclasses import dataclass, field
import hashlib
import hmac
from typing import Callable, Iterable, Mapping, Sequence

BANNED_LEXICON_SUFFIXES: tuple[str, ...] = ("Ctx", "Ctrl", "Err")


def splitmix64(seed: int) -> int:
    z = (seed + 0x9E3779B97F4A7C15) & 0xFFFFFFFFFFFFFFFF
    z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & 0xFFFFFFFFFFFFFFFF
    z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & 0xFFFFFFFFFFFFFFFF
    return (z ^ (z >> 31)) & 0xFFFFFFFFFFFFFFFF


@dataclass
class SimLog:
    """Zero-I/O in-memory structured simulation log inspired by Blood std.Log.Sim."""

    events: list[dict[str, object]] = field(default_factory=list)

    def record(self, span: str, event: str, **fields: object) -> None:
        self.events.append({"span": span, "event": event, "fields": dict(fields)})


class CapabilityEnvironment:
    """Explicit needs/provide DI verifier with fail-closed tls.Disabled mode."""

    def __init__(self, provided: Mapping[str, str]) -> None:
        self._provided = dict(provided)

    def verify_needs(self, required: Iterable[str]) -> None:
        for cap in required:
            impl = self._provided.get(cap)
            if not isinstance(impl, str) or not impl.strip():
                raise PermissionError(f"MISSING_CAPABILITY:{cap}")
            if cap == "tls.Tls" and impl.strip() == "tls.Disabled":
                raise PermissionError("TLS_DISABLED_FAIL_CLOSED")


def run_seeded_fiber_trial(seed: int, tasks: Mapping[str, Callable[[SimLog], None]]) -> tuple[list[str], SimLog]:
    names = sorted(tasks.keys())
    state = seed & 0xFFFFFFFFFFFFFFFF
    ordered: list[str] = []
    pool = list(names)
    while pool:
        state = splitmix64(state)
        idx = state % len(pool)
        pick = pool.pop(idx)
        ordered.append(pick)
    sim_log = SimLog()
    for name in ordered:
        tasks[name](sim_log)
    return ordered, sim_log


def lint_python_lexicon_knobs(source_code: str) -> list[str]:
    tree = ast.parse(source_code)
    violations: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            if any(node.name.endswith(sfx) for sfx in BANNED_LEXICON_SUFFIXES):
                violations.append(f"class:{node.name}:{node.lineno}")
        elif isinstance(node, ast.arg):
            low = node.arg
            if any(low.endswith(sfx.lower()) or low.endswith(sfx) for sfx in BANNED_LEXICON_SUFFIXES):
                violations.append(f"arg:{node.arg}:{getattr(node, 'lineno', 0)}")
    return sorted(violations)


def compute_semantic_api_diff(before_sigs: Mapping[str, str], after_sigs: Mapping[str, str]) -> dict[str, int]:
    removed = sum(1 for k in before_sigs if k not in after_sigs)
    added = sum(1 for k in after_sigs if k not in before_sigs)
    changed = sum(1 for k in before_sigs if k in after_sigs and before_sigs[k] != after_sigs[k])
    return {"removed": removed, "changed": changed, "added": added, "compatible": int(removed == 0 and changed == 0)}


class SnapshotError(RuntimeError):
    """Raised when a suspended Psychoscript-style snapshot build header mismatches."""


class ConfinedHostBoundary:
    """Clean-room Host.observe, static globals allowlist, and build-pinned resume check."""

    def __init__(self, build_id: str, allowed_globals: Sequence[str]) -> None:
        self.build_hash = hashlib.sha256(build_id.encode("utf-8")).hexdigest()[:16]
        self.allowed_globals = frozenset(allowed_globals)
        self.audit_trail: list[tuple[str, str]] = []

    def check_static_globals(self, source_code: str) -> list[str]:
        tree = ast.parse(source_code)
        assigned: set[str] = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
                assigned.add(n.id)
            elif isinstance(n, ast.arg):
                assigned.add(n.arg)
            elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                assigned.add(n.name)
            elif isinstance(n, ast.ExceptHandler) and n.name is not None:
                assigned.add(n.name)
        forbidden: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
                if node.id not in assigned and node.id not in self.allowed_globals:
                    forbidden.add(node.id)
        return sorted(forbidden)

    def invoke_observed(self, fn_name: str, fn: Callable[[], object], *, idempotent: bool, suspend_requested: bool = False) -> object:
        self.audit_trail.append(("before", fn_name))
        if suspend_requested and not idempotent:
            self.audit_trail.append(("interrupted_non_idempotent", fn_name))
            raise RuntimeError(f"NON_IDEMPOTENT_SUSPEND_FORBIDDEN:{fn_name}")
        try:
            out = fn()
        except Exception:
            self.audit_trail.append(("failure", fn_name))
            raise
        self.audit_trail.append(("success", fn_name))
        return out

    def seal_snapshot(self, payload_json: str) -> bytes:
        return f"{self.build_hash}:{payload_json}".encode("utf-8")

    def resume_snapshot(self, raw: bytes) -> str:
        try:
            decoded = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise SnapshotError("INVALID_SNAPSHOT_ENCODING") from exc
        prefix, sep, body = decoded.partition(":")
        if not sep or not hmac.compare_digest(prefix, self.build_hash):
            raise SnapshotError("BUILD_PIN_MISMATCH")
        return body
