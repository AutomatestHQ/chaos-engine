#!/usr/bin/env python3
"""Verification-Driven Coding (VDC) 3-state post-condition engine and S:M output_identity receipts.

Stdlib only (CPython 3.14+). Enforces fail-closed not_measured, explicit unverified
propagation, attribution='unresolved' anti-blind-retry law, and O_NOFOLLOW size:mtime_ns checks.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
import hashlib
import os
from typing import Any, Literal

VdcStatus = Literal["measured", "not_measured", "unverified"]
VdcProvenance = Literal[
    "specification",
    "user_specified",
    "independent_measurement",
    "input_premeasurement",
]


@dataclass(frozen=True, slots=True)
class VdcCheckRow:
    property: str
    expected: Any
    measured: Any
    status: VdcStatus
    ok: bool
    provenance: VdcProvenance
    delta: float | None = None
    tolerance: float | None = None
    attribution: str | None = None
    reason: str | None = None


def compute_output_identity(path: Path) -> str:
    """Return '{size}:{mtime_ns}' via O_NOFOLLOW fstat without following symlinks."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    fd = os.open(path, flags)
    try:
        st = os.fstat(fd)
    finally:
        os.close(fd)
    if not (st.st_mode & 0o170000 == 0o100000):
        raise ValueError(f"not_regular_file:{path}")
    return f"{st.st_size}:{st.st_mtime_ns}"


def compute_head_tail_fingerprint(path: Path, window: int = 65536) -> dict[str, Any]:
    """Fast plan-input fingerprint ('sha256_head_tail' + 'size') to detect plan_inputs_changed."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    fd = os.open(path, flags)
    try:
        st = os.fstat(fd)
        h = hashlib.sha256()
        head = os.pread(fd, window, 0)
        h.update(head)
        if st.st_size > window:
            tail_off = max(window, st.st_size - window)
            h.update(os.pread(fd, st.st_size - tail_off, tail_off))
        return {
            "size": st.st_size,
            "mtime_ns": st.st_mtime_ns,
            "sha256_head_tail": h.hexdigest(),
        }
    finally:
        os.close(fd)


def verify_expect_identity(path: Path, expected_identity: str) -> VdcCheckRow:
    """Fail closed when output file is stale, mutated, missing, or unreadable between write & check."""
    try:
        actual = compute_output_identity(path)
    except (OSError, ValueError) as exc:
        return VdcCheckRow(
            property="output_identity",
            expected=expected_identity,
            measured=None,
            status="not_measured",
            ok=False,
            provenance="independent_measurement",
            attribution="unresolved",
            reason=f"not_measured:{exc.__class__.__name__}",
        )
    matched = actual == expected_identity
    return VdcCheckRow(
        property="output_identity",
        expected=expected_identity,
        measured=actual,
        status="measured",
        ok=matched,
        provenance="independent_measurement",
        attribution=None if matched else "unresolved",
        reason=None if matched else "identity_mismatch_stale_or_mutated",
    )


def normalize_vdc_row(row: VdcCheckRow | dict[str, Any]) -> dict[str, Any]:
    """Normalize a VdcCheckRow or raw dict, forcing ok=False on not_measured and attribution='unresolved' on failure."""
    d = asdict(row) if isinstance(row, VdcCheckRow) else dict(row)
    status = str(d.get("status") or "not_measured")
    ok = bool(d.get("ok"))
    if status == "not_measured":
        ok = False
    if not ok and not d.get("attribution"):
        d["attribution"] = "unresolved"
    d["status"] = status
    d["ok"] = ok
    return d


def evaluate_vdc_rows(
    rows: list[VdcCheckRow | dict[str, Any]] | tuple[VdcCheckRow | dict[str, Any], ...],
    *,
    unverified: list[str] | tuple[str, ...] = (),
) -> dict[str, Any]:
    """Evaluate VDC rows fail-closed: any not_measured or failed row blocks pass; blind retry blocked on unresolved."""
    normalized = [normalize_vdc_row(r) for r in rows]
    failed = [r for r in normalized if not r["ok"]]
    not_measured = [r for r in normalized if r["status"] == "not_measured"]
    unresolved = [r for r in failed if r.get("attribution") == "unresolved"]
    unverified_list = [str(u) for u in unverified if str(u).strip()]
    for r in normalized:
        if r["status"] == "unverified":
            prop = str(r.get("property") or "").strip()
            if prop and prop not in unverified_list:
                unverified_list.append(prop)
    return {
        "ok": len(failed) == 0,
        "status": "ok" if len(failed) == 0 else "failed",
        "block_blind_retry": len(unresolved) > 0,
        "not_measured_count": len(not_measured),
        "failed_count": len(failed),
        "verification": normalized,
        "unverified": unverified_list,
    }
