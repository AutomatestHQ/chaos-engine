#!/usr/bin/env python3
"""Sample, label, rank, and pin a cohort as a regression task. No model."""

from __future__ import annotations

import random
import re
from typing import Any

VERDICTS = frozenset({"acceptable", "problematic", "uncertain"})
TOKEN = re.compile(r"eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}")
ASSIGNMENT = re.compile(
    r"(?i)(client_?secret|access_?key|password|api_?key|session_?id)[\"']?\s*[:=]\s*[\"']?"
    r"[A-Za-z0-9._~+/=-]{16,}"
)


def sample(sessions: list[dict[str, Any]], *, n: int = 30, seed: int = 0, preset: str = "random") -> dict[str, Any]:
    if preset not in {"errors", "long", "denied", "random"}:
        raise ValueError("preset must be errors|long|denied|random")
    if n < 1:
        raise ValueError("n must be >= 1")
    chosen: list[str] = []
    dropped: list[dict[str, str]] = []
    for row in sessions:
        sid = str(row.get("id") or "")
        if not sid:
            dropped.append({"id": "", "reason": "missing-id"})
            continue
        if preset == "errors" and not row.get("error"):
            dropped.append({"id": sid, "reason": "preset"})
            continue
        if preset == "long" and int(row.get("tool_calls") or 0) < 8:
            dropped.append({"id": sid, "reason": "preset"})
            continue
        if preset == "denied" and not row.get("denied"):
            dropped.append({"id": sid, "reason": "preset"})
            continue
        chosen.append(sid)
    ordered = list(chosen)
    random.Random(seed).shuffle(ordered)
    return {"sessions": ordered[:n], "dropped": dropped, "preset": preset, "seed": seed}


def _label_error(sid: str, labels: dict[str, dict[str, Any]]) -> str | None:
    label = labels.get(sid)
    if not isinstance(label, dict):
        return "unlabeled"
    verdict = str(label.get("verdict") or "")
    if verdict not in VERDICTS:
        return "verdict"
    if verdict == "problematic" and not str(label.get("critique") or "").strip():
        return "critique"
    if verdict == "problematic" and not str(label.get("first_failure_span") or "").strip():
        return "first-failure"
    return None


def build_cohort(
    name: str,
    session_ids: list[str],
    labels: dict[str, dict[str, Any]],
    *,
    severity: int,
) -> dict[str, Any]:
    if not isinstance(severity, int) or isinstance(severity, bool) or severity < 1 or severity > 3:
        raise ValueError("severity must be 1, 2, or 3")
    for sid in session_ids:
        reason = _label_error(sid, labels)
        if reason:
            raise ValueError(f"{sid}: {reason}")
    return {"name": name, "sessions": list(session_ids), "severity": severity}


def rank(cohorts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    def score(cohort: dict[str, Any]) -> int:
        return len(cohort.get("sessions") or []) * int(cohort.get("severity") or 0)

    return sorted(cohorts, key=lambda cohort: (-score(cohort), str(cohort.get("name") or "")))


def pin(name: str, evaluator: str, session: dict[str, Any], fixing_pr: str) -> dict[str, Any]:
    """One redacted session plus a code evaluator, as a regression task."""
    blob = str(session)
    if TOKEN.search(blob) or ASSIGNMENT.search(blob):
        raise ValueError("fixture still matches a secret pattern")
    slug = re.sub(r"[^a-z0-9]+", "-", name.casefold()).strip("-") or "cohort"
    return {
        "id": f"reg-cohort-{slug}",
        "set": "regression",
        "source": f"cohort:{name}",
        "evaluator": evaluator,
        "fixture": session,
        "fixing_pr": fixing_pr,
    }


ASSERTION_CLASSES = (
    "always_pass_both",
    "always_fail_both",
    "treatment_regresses",
    "discriminating_gain",
    "high_variance",
    "insufficient_data",
)


def _validate_token_usage(token_usage: dict[str, Any] | None) -> dict[str, int | float | None] | None:
    import math

    if token_usage is None:
        return None
    if not isinstance(token_usage, dict):
        raise ValueError("token_usage must be a mapping or None")
    out: dict[str, int | float | None] = {}
    for key, val in token_usage.items():
        if not isinstance(key, str):
            raise ValueError(f"token_usage key {key!r} must be a string")
        if val is not None and (
            isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val) or val < 0
        ):
            raise ValueError(f"token_usage[{key!r}] must be finite non-negative number or None")
        out[key] = val
    return out


def classify_paired_assertions(
    treatment_runs: dict[str, list[bool]],
    baseline_runs: dict[str, list[bool]],
    *,
    token_usage: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Classify paired treatment vs baseline assertion pass lists without coercing None usage.

    `non_discriminating` tracks `always_pass_both` assertions (matching calibration review guidance);
    `always_fail_both` is tracked separately in `summary`.
    """
    if not isinstance(treatment_runs, dict) or not isinstance(baseline_runs, dict):
        raise ValueError("treatment_runs and baseline_runs must be dicts")
    if any(not isinstance(k, str) for k in (*treatment_runs, *baseline_runs)):
        raise ValueError("assertion names must be strings")
    validated_usage = _validate_token_usage(token_usage)
    assertions: dict[str, dict[str, Any]] = {}
    counts: dict[str, int] = {label: 0 for label in ASSERTION_CLASSES}
    non_discriminating: list[str] = []
    for name in sorted(set(treatment_runs) | set(baseline_runs)):
        raw_t = treatment_runs.get(name, ())
        raw_b = baseline_runs.get(name, ())
        if not isinstance(raw_t, (list, tuple)) or not isinstance(raw_b, (list, tuple)):
            raise ValueError(f"{name}: run outcomes must be list or tuple of booleans")
        t_vals = list(raw_t)
        b_vals = list(raw_b)
        for side, seq in (("treatment", t_vals), ("baseline", b_vals)):
            if any(not isinstance(v, bool) for v in seq):
                raise ValueError(f"{name}: {side} values must be booleans")
        if not t_vals or not b_vals or len(t_vals) != len(b_vals):
            label = "insufficient_data"
            t_rate: float | None = (sum(t_vals) / len(t_vals)) if t_vals else None
            b_rate: float | None = (sum(b_vals) / len(b_vals)) if b_vals else None
        else:
            n = len(t_vals)
            t_ok = sum(t_vals)
            b_ok = sum(b_vals)
            t_rate = t_ok / n
            b_rate = b_ok / n
            t_mixed = 0 < t_ok < n
            b_mixed = 0 < b_ok < n
            if t_ok == n and b_ok == n:
                label = "always_pass_both"
            elif t_ok == 0 and b_ok == 0:
                label = "always_fail_both"
            elif t_ok == b_ok or ((t_mixed or b_mixed) and n >= 2 and 2 * abs(t_ok - b_ok) < n):
                label = "high_variance"
            elif t_ok < b_ok:
                label = "treatment_regresses"
            else:
                label = "discriminating_gain"
        counts[label] += 1
        if label == "always_pass_both":
            non_discriminating.append(name)
        assertions[name] = {
            "classification": label,
            "treatment_rate": t_rate,
            "baseline_rate": b_rate,
            "treatment_n": len(t_vals),
            "baseline_n": len(b_vals),
        }
    return {
        "assertions": assertions,
        "summary": counts,
        "non_discriminating": non_discriminating,
        "token_usage": validated_usage,
    }
