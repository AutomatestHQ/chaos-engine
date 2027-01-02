#!/usr/bin/env python3
"""ADR-SKH-001/002 corpus frontmatter normalizer, addon de-nester, and 67-slot packing governor.

Pure Python stdlib (+0 B L1 always-loaded-budget growth).
"""
from __future__ import annotations

import math
import re
from typing import Any
import unicodedata

L1_BUDGET_BYTES: int = 7083
MAX_ZIP_ENTRIES: int = 88
MAX_DESC_CHARS: int = 195
MAX_TRIGGER_LEAD_CHARS: int = 57
TARGET_CATALOG_SLOTS: int = 67
MAX_ACTIVE_SLOTS_RATCHET: int = 75
MAX_REF_BYTES: int = 51200

RETIRED_RESERVE_SLOTS: frozenset[str] = frozenset({
    "codebase-onboarding",
    "requirements-intake",
    "ai-video-restore-relight",
    "ultracave",
    "learn-from-external-harnesses",
})

SUBSKILL_PACK_MAP: dict[str, tuple[str, ...]] = {
    "presenter-plate-cleanup": (
        "presenter-matting",
        "presenter-framing-vertical",
        "aroll-edit-conform",
        "presenter-dereverb-shift-right",
    ),
    "broll-fair-use-sourcing": ("no-source-documentary-broll", "camera-moves"),
    "brand-video-pipeline": (
        "motion-title-openers",
        "pixel-transform-intro",
        "end-card-stinger",
        "ambient-background-package",
    ),
    "avatar-likeness-voice-acceptance": (
        "anime-portrait-talking-rig",
        "avatar-pixel-companion",
        "avatar-realistic-digital-twin",
        "ai-generated-asset-provenance",
        "asset-licences-log",
    ),
    "vp-rog-hardware-audio-and-tts": (
        "bgm-vocal-pocket-mix",
        "loudness-mastering",
        "earshot-sfx",
        "motion-sfx-transitions",
        "automatest-bgm-composer",
    ),
    "presenter-voiceover-from-script": (
        "presenter-voice-narration",
        "expressive-voice-recording-script",
        "meaning-first-dub-localization",
    ),
    "automatest-course-assistant": ("course-studio", "technical-presentations"),
    "owned-channel-comms": ("match-my-writing-style", "presenter-speaking-style"),
    "chaosengine-arch-epic": ("chaosengine-mega-pr-prompt",),
    "skill-forge": ("eval-studio",),
    "ci-cd": ("github-pr-ci-triage",),
    "pre-done-self-review": ("external-review-triage",),
}

NEW_TOP_LEVEL_SLOTS: tuple[str, ...] = ("chaos-vr", "mcp-governance", "automatest-docs")

_ACTION_VERB_RE = re.compile(
    r"^(Use when|Audit|Build|Clean|Compose|Configure|Convene|Create|Delegate|Deliver|Design|"
    r"Draft|Edit|Enforce|Execute|Explore|Frame|Manage|Operate|Optimize|Pick|Plan|Probe|"
    r"Produce|Refresh|Remove|Render|Route|Run|Select|Synthesize|Turn)\b"
)
_BLOCK_SCALAR_RE = re.compile(r"^[>|](?:[+-]\d?|\d[+-]?)?(?:\s+|$)")
_INVISIBLE_RE = re.compile(
    r"[\x01-\x08\x0b\x0c\x0e-\x1f\x7f\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180e"
    r"\u200b-\u200f\u202a-\u202e\u2060-\u206f\u3164\ufe00-\ufe0f\ufeff\uffa0\U000e0100-\U000e01ef]"
)


def _strip_invisible(text: str) -> str:
    return "".join(ch for ch in _INVISIBLE_RE.sub("", text) if unicodedata.category(ch) != "Cf")


def normalize_description(raw_desc: str) -> str:
    """Normalize a YAML skill description into single-line unquoted UTF-8."""
    if not isinstance(raw_desc, str):
        raise TypeError("raw_desc must be a str")
    if "\x00" in raw_desc:
        raise ValueError("raw_desc must not contain NUL bytes")
    s = _strip_invisible(raw_desc).strip()
    if _BLOCK_SCALAR_RE.match(s):
        s = _BLOCK_SCALAR_RE.sub("", s, count=1).strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in ('"', "'"):
        s = s[1:-1].strip()
    return re.sub(r"\s+", " ", s)


def _check_nonneg_int(val: Any, name: str) -> int:
    if isinstance(val, bool) or not isinstance(val, int) or val < 0:
        raise ValueError(f"{name} must be a non-negative integer")
    return val


def audit_skill_frontmatter(
    *,
    slug: str,
    raw_description: str,
    has_author_metadata: bool,
    has_tags_metadata: bool,
    zip_entry_count: int = 1,
    has_nested_ancestor_skill_md: bool = False,
    uses_claude_only_dmi: bool = False,
    l1_bytes: int = L1_BUDGET_BYTES,
    high_cosine_collision: bool = False,
    max_ref_bytes: int = 0,
) -> dict[str, Any]:
    """Audit a single skill's frontmatter and packaging invariants against ADR-SKH-001/002."""
    if not isinstance(slug, str) or not slug.strip() or "\x00" in slug:
        raise ValueError("slug must be a non-empty string without NUL bytes")
    if not isinstance(raw_description, str) or "\x00" in raw_description:
        raise ValueError("raw_description must be a string without NUL bytes")
    for bname, bval in (
        ("has_author_metadata", has_author_metadata),
        ("has_tags_metadata", has_tags_metadata),
        ("has_nested_ancestor_skill_md", has_nested_ancestor_skill_md),
        ("uses_claude_only_dmi", uses_claude_only_dmi),
        ("high_cosine_collision", high_cosine_collision),
    ):
        if not isinstance(bval, bool):
            raise ValueError(f"{bname} must be a bool")
    _check_nonneg_int(zip_entry_count, "zip_entry_count")
    _check_nonneg_int(l1_bytes, "l1_bytes")
    _check_nonneg_int(max_ref_bytes, "max_ref_bytes")

    issues: list[str] = []
    stripped = _strip_invisible(raw_description).strip()
    is_block = bool(_BLOCK_SCALAR_RE.match(stripped))
    has_multiline = "\n" in stripped or "\r" in stripped
    if is_block or has_multiline:
        issues.append("SKH_FM_BLOCK_SCALAR")
        after_block = _BLOCK_SCALAR_RE.sub("", stripped, count=1).strip() if is_block else stripped
        if len(after_block) >= 2 and after_block[0] == after_block[-1] and after_block[0] in ('"', "'"):
            issues.append("SKH_FM_OUTER_QUOTES")
    elif len(stripped) >= 2 and stripped[0] == stripped[-1] and stripped[0] in ('"', "'"):
        issues.append("SKH_FM_OUTER_QUOTES")

    clean = normalize_description(raw_description)
    if not clean:
        issues.append("SKH_FM_EMPTY_DESC")
    if len(clean) > MAX_DESC_CHARS:
        issues.append("SKH_FM_DESC_OVER_195")
    head = clean[:MAX_TRIGGER_LEAD_CHARS]
    if not _ACTION_VERB_RE.search(head):
        issues.append("SKH_FM_LATE_TRIGGER_VERB")
    if high_cosine_collision and "do not use for" not in clean.lower():
        issues.append("SKH_FM_MISSING_NEGATIVE_TRIGGER")
    if not (has_author_metadata and has_tags_metadata):
        issues.append("SKH_FM_MISSING_METADATA")
    if zip_entry_count > MAX_ZIP_ENTRIES:
        issues.append("SKH_ZIP_OVER_88")
    if max_ref_bytes > MAX_REF_BYTES:
        issues.append("SKH_REF_OVER_51200")
    if has_nested_ancestor_skill_md:
        issues.append("SKH_NESTED_ANCESTOR_WRAPPER")
    if uses_claude_only_dmi:
        issues.append("SKH_CLAUDE_ONLY_DMI")
    if l1_bytes > L1_BUDGET_BYTES:
        issues.append("SKH_L1_BUDGET_EXCEEDED")
    return {
        "slug": slug.strip(),
        "ok": not issues,
        "issues": issues,
        "normalized_description": clean,
    }


def compute_slot_plan(initial_total: int = 100, abba_recall_drop: float = 0.0) -> dict[str, Any]:
    """Compute the deterministic ADR-SKH-001 catalog packing plan (100 -> 67 slots)."""
    if isinstance(initial_total, bool) or not isinstance(initial_total, int) or initial_total <= 0:
        raise ValueError("initial_total must be a positive integer")
    if (
        isinstance(abba_recall_drop, bool)
        or not isinstance(abba_recall_drop, (int, float))
        or not math.isfinite(abba_recall_drop)
        or float(abba_recall_drop) < 0.0
    ):
        raise ValueError("abba_recall_drop must be a finite non-negative number")
    folded_count = sum(len(v) for v in SUBSKILL_PACK_MAP.values())
    deleted_disabled = len(RETIRED_RESERVE_SLOTS)
    added_new = len(NEW_TOP_LEVEL_SLOTS)
    target = initial_total - deleted_disabled - folded_count + added_new
    revisit = float(abba_recall_drop) > 0.03
    return {
        "initial_slots": initial_total,
        "deleted_disabled": deleted_disabled,
        "folded_subskills": folded_count,
        "added_slots": added_new,
        "target_slots": target,
        "free_slots": initial_total - target,
        "within_ratchet": target <= MAX_ACTIVE_SLOTS_RATCHET,
        "revisit_standalone": revisit,
    }
