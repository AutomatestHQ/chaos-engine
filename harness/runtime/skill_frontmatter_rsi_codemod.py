"""Deterministic ADR-SKE-001/003/005 frontmatter sanitizer & Zero-Local-Skill verifier."""
from __future__ import annotations

import re
from typing import Any

MAX_TRIGGER_PREFIX_CHARS = 57
MAX_DESC_UTF16_UNITS = 200


def sanitize_frontmatter_description(raw_desc: str, *, negative_trigger: str = "") -> str:
    """Flatten block scalars, strip outer quote wrappers, and append negative trigger if needed."""
    lines = [ln.strip() for ln in raw_desc.strip().splitlines() if ln.strip() not in (">", ">-", "|", "|-")]
    flat = re.sub(r"\s+", " ", " ".join(lines)).strip()
    if len(flat) >= 2 and flat[0] == flat[-1] and flat[0] in ("'", '"'):
        flat = flat[1:-1].strip()
    flat = flat.replace('"', "'")
    if negative_trigger and "do not use for" not in flat.lower():
        flat = f"{flat.rstrip('.')} (Do not use for {negative_trigger})."
    return flat


def audit_description_portability(desc: str) -> list[str]:
    """Verify <=57-char trigger clause, <=200 UTF-16 units, and zero outer quote wrappers."""
    issues: list[str] = []
    if not desc:
        return ["EMPTY_DESCRIPTION"]
    if len(desc) >= 2 and desc[0] == desc[-1] and desc[0] in ("'", '"'):
        issues.append("OUTER_QUOTE_WRAPPER")
    utf16_units = len(desc.encode("utf-16-le")) // 2
    if utf16_units > MAX_DESC_UTF16_UNITS:
        issues.append(f"UTF16_OVER_200:{utf16_units}")
    first_clause = re.split(r"[.;(]| - ", desc, maxsplit=1)[0].strip()
    if len(first_clause) > MAX_TRIGGER_PREFIX_CHARS:
        issues.append(f"TRIGGER_CLAUSE_OVER_57:{len(first_clause)}")
    return issues


def verify_zero_untracked_local_skills(
    enabled_gemini_skills: set[str],
    upstream_repo_skill_map: dict[str, str],
    disabled_reserve_slots: set[str] | None = None,
) -> dict[str, Any]:
    """Enforce ADR-SKE-005: 0 enabled Gemini skills may exist without an active upstream repo path."""
    reserves = disabled_reserve_slots or set()
    active = enabled_gemini_skills - reserves
    untracked = sorted(s for s in active if not upstream_repo_skill_map.get(s))
    return {
        "zero_local_compliant": len(untracked) == 0,
        "active_count": len(active),
        "mapped_count": len(active) - len(untracked),
        "untracked_local_skills": untracked,
    }
