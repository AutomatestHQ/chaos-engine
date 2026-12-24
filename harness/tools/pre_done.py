#!/usr/bin/env python3
"""Clean-room pre-done diff hunk prioritization, 2-pass self-reflection, and Epic checklist verifier.

Inspired behaviorally by The-PR-Agent/pr-agent (MIT, 0 copied lines).
"""
from __future__ import annotations

from dataclasses import dataclass
import re

CHECKBOX_RE = re.compile(r"^\s*-\s*\[(?P<state>[ xX])\]\s+(?P<item>.+?)\s*$", re.MULTILINE)
CLOSES_RE = re.compile(r"(?i)\b(?:closes|fixes|resolves)\s+#(\d+)\b")
_LOW_PRIORITY_FILES = (
    "package-lock.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "poetry.lock",
    "uv.lock",
    "Cargo.lock",
    ".min.js",
    ".map",
)
_HIGH_PRIORITY_HINTS = ("security", "guard", "auth", "hook", "verify", "supply_chain", "sandbox", "taint")


@dataclass(frozen=True, slots=True)
class ReviewSuggestion:
    file_path: str
    start_line: int
    category: str  # "security" | "correctness" | "regression" | "nitpick"
    reflection_score: int  # 0..10 from Pass-2 self-reflection
    summary: str


def route_review_tier(task_kind: str) -> str:
    """3-tier review routing: weak (summary), default (diff audit), reasoning (reflection)."""
    k = str(task_kind or "").strip().casefold()
    if k in {"summary", "triage", "describe", "label"}:
        return "weak"
    if k in {"reflection", "security", "architecture", "compliance"}:
        return "reasoning"
    return "default"


def prioritize_diff_hunks(unified_diff: str, *, max_chars: int = 24_000) -> str:
    """Compress unified diff by prioritizing authored logic/security hunks over lockfiles/generated noise."""
    sections = re.split(r"(?m)(?=^diff --git )", str(unified_diff or ""))
    blocks = [s for s in sections if s.strip()]
    if not blocks:
        return ""

    def _priority(block: str) -> tuple[int, int, str]:
        first = block.splitlines()[0] if block else ""
        lowered = first.casefold()
        if any(tok in lowered for tok in _LOW_PRIORITY_FILES):
            rank = 3
        elif any(tok in lowered for tok in _HIGH_PRIORITY_HINTS):
            rank = 0
        elif "/tests/" in lowered or "test_" in lowered or lowered.endswith(".md"):
            rank = 2
        else:
            rank = 1
        return (rank, len(block), first)

    out: list[str] = []
    used = 0
    for blk in sorted(blocks, key=_priority):
        if used + len(blk) <= max_chars:
            out.append(blk)
            used += len(blk)
        elif not out and max_chars > 0:
            out.append(blk[:max_chars])
            break
    return "".join(out)


def filter_reflected_findings(
    candidates: list[ReviewSuggestion],
    *,
    min_score: int = 7,
) -> list[ReviewSuggestion]:
    """Drop low-signal nitpicks below min_score while keeping security/correctness >= min(min_score, 5)."""
    sec_floor = min(min_score, 5)
    return [
        c
        for c in candidates
        if c.reflection_score >= min_score
        or (c.category in ("security", "correctness") and c.reflection_score >= sec_floor)
    ]


def extract_epic_acceptance_items(issue_body: str) -> list[tuple[bool, str]]:
    """Parse markdown task checkboxes from a linked issue/Epic body."""
    return [(m.group("state").lower() == "x", m.group("item")) for m in CHECKBOX_RE.finditer(issue_body)]


def extract_linked_issue_numbers(pr_body: str) -> list[int]:
    """Return unique sorted issue numbers referenced by Closes/Fixes/Resolves #N."""
    return sorted({int(m.group(1)) for m in CLOSES_RE.finditer(str(pr_body or ""))})


def build_epic_checklist_compliance(
    issue_body: str,
    verified_items: dict[str, bool] | None = None,
) -> dict[str, object]:
    """Return binary compliance table over extracted Epic acceptance checkboxes."""
    items = extract_epic_acceptance_items(issue_body)
    overrides = verified_items or {}
    rows: list[dict[str, object]] = []
    for checked, text in items:
        satisfied = bool(overrides.get(text, checked))
        rows.append({"item": text, "checked_in_issue": checked, "satisfied": satisfied})
    ok = all(bool(r["satisfied"]) for r in rows) if rows else True
    return {"ok": ok, "total": len(rows), "satisfied": sum(1 for r in rows if r["satisfied"]), "rows": rows}
