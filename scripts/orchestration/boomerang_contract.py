#!/usr/bin/env python3
"""Orphan-proof Boomerang subtask handoff contract & ledger (#1173)."""
from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

MAX_DELEGATION_DEPTH = 1
RECOVERABLE_IO_MISS = "RECOVERABLE_IO_MISS"
VALID_STATUSES = frozenset({"ok", "blocked", "failed", RECOVERABLE_IO_MISS})


class ContractError(ValueError):
    """Raised on malformed Boomerang handoff, role drift, or depth violation."""


def canonical_role(payload: Mapping[str, Any] | str) -> str:
    """Resolve unified `role` key, rejecting conflicting `mode`/`mode_slug` drift."""
    if isinstance(payload, str):
        role = payload.strip().lower()
        if not role:
            raise ContractError("MISSING_ROLE")
        return role
    vals = {
        k: str(payload[k]).strip().lower()
        for k in ("role", "mode", "mode_slug")
        if payload.get(k) is not None and str(payload[k]).strip()
    }
    unique = set(vals.values())
    if not unique:
        raise ContractError("MISSING_ROLE")
    if len(unique) > 1:
        raise ContractError(f"ROLE_CONFLICT:{sorted(vals.items())}")
    return next(iter(unique))


@dataclass(frozen=True)
class BoomerangSummary:
    task_id: str
    parent_id: str
    role: str
    status: str
    verified_facts: tuple[str, ...] = ()
    file_anchors: tuple[str, ...] = ()
    unverified_gaps: tuple[str, ...] = ()
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "parent_id": self.parent_id,
            "role": self.role,
            "status": self.status,
            "verified_facts": list(self.verified_facts),
            "file_anchors": list(self.file_anchors),
            "unverified_gaps": list(self.unverified_gaps),
            "error": self.error,
        }


def _str_tuple(raw: Any, field_name: str) -> tuple[str, ...]:
    if not isinstance(raw, (list, tuple)):
        raise ContractError(f"INVALID_FIELD:{field_name}")
    return tuple(str(x) for x in raw)


def validate_summary(payload: Mapping[str, Any]) -> BoomerangSummary:
    role = canonical_role(payload)
    task_id = str(payload.get("task_id") or "").strip()
    parent_id = str(payload.get("parent_id") or "").strip()
    status = str(payload.get("status") or "").strip()
    if not task_id or not parent_id:
        raise ContractError("MISSING_TASK_OR_PARENT_ID")
    if status not in VALID_STATUSES:
        raise ContractError(f"INVALID_STATUS:{status}")
    return BoomerangSummary(
        task_id=task_id,
        parent_id=parent_id,
        role=role,
        status=status,
        verified_facts=_str_tuple(payload.get("verified_facts", ()), "verified_facts"),
        file_anchors=_str_tuple(payload.get("file_anchors", ()), "file_anchors"),
        unverified_gaps=_str_tuple(payload.get("unverified_gaps", ()), "unverified_gaps"),
        error=str(payload.get("error") or ""),
    )


@dataclass(frozen=True)
class LedgerEntry:
    task_id: str
    parent_id: str | None
    role: str
    depth: int
    status: str
    summary: BoomerangSummary | None = None


@dataclass
class BoomerangLedger:
    """Append-only parent-child ledger; never deletes parent/child on I/O miss."""

    entries: dict[str, LedgerEntry] = field(default_factory=dict)

    def register_root(self, task_id: str, role: str | Mapping[str, Any]) -> LedgerEntry:
        tid = task_id.strip()
        if not tid:
            raise ContractError("MISSING_TASK_ID")
        if tid in self.entries:
            raise ContractError(f"DUPLICATE_TASK_ID:{tid}")
        entry = LedgerEntry(tid, None, canonical_role(role), 0, "active")
        self.entries[tid] = entry
        return entry

    def spawn_child(self, parent_id: str, child_id: str, role: str | Mapping[str, Any]) -> LedgerEntry:
        pid, cid = parent_id.strip(), child_id.strip()
        if pid not in self.entries:
            raise ContractError(f"UNKNOWN_PARENT:{pid}")
        if not cid:
            raise ContractError("MISSING_TASK_ID")
        if cid in self.entries:
            raise ContractError(f"DUPLICATE_TASK_ID:{cid}")
        parent = self.entries[pid]
        if parent.depth >= MAX_DELEGATION_DEPTH:
            raise ContractError(f"DEPTH_LIMIT_EXCEEDED:{parent.depth + 1}>{MAX_DELEGATION_DEPTH}")
        entry = LedgerEntry(cid, pid, canonical_role(role), parent.depth + 1, "active")
        self.entries[cid] = entry
        return entry

    def complete_child(self, payload: Mapping[str, Any]) -> LedgerEntry:
        summary = validate_summary(payload)
        cur = self.entries.get(summary.task_id)
        if cur is None or cur.parent_id != summary.parent_id:
            raise ContractError(f"ORPHAN_OR_UNKNOWN_CHILD:{summary.task_id}")
        updated = LedgerEntry(cur.task_id, cur.parent_id, cur.role, cur.depth, summary.status, summary)
        self.entries[summary.task_id] = updated
        return updated

    def recover_child_read(self, child_id: str, reader: Callable[[str], Mapping[str, Any]]) -> LedgerEntry:
        """Read child result; on transient I/O errors mark RECOVERABLE_IO_MISS without deleting."""
        cur = self.entries.get(child_id)
        if cur is None or cur.parent_id is None:
            raise ContractError(f"UNKNOWN_CHILD:{child_id}")
        try:
            return self.complete_child(reader(child_id))
        except (OSError, TimeoutError, ValueError) as exc:
            miss = BoomerangSummary(
                cur.task_id, cur.parent_id, cur.role, RECOVERABLE_IO_MISS,
                unverified_gaps=(f"io_miss:{type(exc).__name__}",), error=str(exc),
            )
            updated = LedgerEntry(cur.task_id, cur.parent_id, cur.role, cur.depth, RECOVERABLE_IO_MISS, miss)
            self.entries[cur.task_id] = updated
            return updated
