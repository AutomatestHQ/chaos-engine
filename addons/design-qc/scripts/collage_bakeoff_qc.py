#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Clean-room 14-arc narrative storyboard QC and 4-axis style bake-off / 5-cliche scorer.

Pure Python 3.14 stdlib CLI script (+0 B L1). Zero external dependencies, zero copied upstream code.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

NARRATIVE_ARCS: frozenset[str] = frozenset(
    {
        "hook_payoff",
        "pas",
        "bab",
        "aida",
        "storybrand",
        "how_it_works",
        "timeline",
        "man_in_hole",
        "story_spine",
        "origin",
        "myth_buster",
        "listicle",
        "three_act",
        "story_circle",
    }
)
HOOK_TOKENS_9: frozenset[str] = frozenset(
    {
        "mistake_callout",
        "pain_point",
        "surprising_stat",
        "direct_question",
        "urgent_warning",
        "secret_reveal",
        "experiment_story",
        "pattern_interrupt",
        "outcome_tease",
    }
)

MAX_HOOK_SECONDS = 3.0
MIN_WCAG_CONTRAST = 4.5
MIN_DELTA_L = 0.25
MAX_SAFE_ZONE_CLUTTER = 0.35

_CLICHE_TERRACOTTA_BG = {"#f4f1ea", "#f5f2eb", "#f3efe6"}
_CLICHE_TERRACOTTA_ACCENT = {"#d97757", "#da7756", "#cc6b49"}
_CLICHE_ACID_ACCENTS = {"#ccff00", "#00ff88", "#a3ff12", "#39ff14"}
_CLICHE_NEAR_BLACK_BG = {"#0a0a0a", "#0b0b0c", "#0f0f10", "#111111", "#050505"}


def _parse_hex_rgb(hex_color: str) -> tuple[float, float, float]:
    s = hex_color.strip().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    if len(s) != 6:
        raise ValueError(f"Invalid hex color: {hex_color!r}")
    return int(s[0:2], 16) / 255.0, int(s[2:4], 16) / 255.0, int(s[4:6], 16) / 255.0


def _relative_luminance(hex_color: str) -> float:
    def _lin(c: float) -> float:
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = _parse_hex_rgb(hex_color)
    return 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)


def wcag_contrast_ratio(fg_hex: str, bg_hex: str) -> float:
    l1, l2 = _relative_luminance(fg_hex), _relative_luminance(bg_hex)
    hi, lo = (l1, l2) if l1 >= l2 else (l2, l1)
    return round((hi + 0.05) / (lo + 0.05), 2)


def validate_storyboard(storyboard: dict[str, Any]) -> dict[str, Any]:
    """Validate 14-arc narrative storyboard, hook timing, camera anti-monotony, C-roll lock & A-roll continuity."""
    errors: list[str] = []
    arc = str(storyboard.get("arc") or "").strip()
    if arc not in NARRATIVE_ARCS:
        errors.append(f"INVALID_ARC:{arc}")

    # Enforce single canonical style_world key (eliminating theme vs collage_style drift)
    if "theme" in storyboard and "collage_style" in storyboard and storyboard["theme"] != storyboard["collage_style"]:
        errors.append("CONFLICTING_THEME_AND_COLLAGE_STYLE")

    beats = storyboard.get("beats")
    if not isinstance(beats, list) or not beats:
        errors.append("EMPTY_BEATS")
        return {"ok": False, "arc": arc, "errors": errors, "beat_count": 0}

    expected_a_roll = storyboard.get("expected_a_roll_ids")
    seen_a_roll: set[str] = set()
    prev_move: str | None = None

    for idx, beat in enumerate(beats):
        if not isinstance(beat, dict):
            errors.append(f"BEAT_INVALID:{idx}")
            continue
        is_payoff = bool(beat.get("is_payoff")) or (idx == len(beats) - 1)
        move = str(beat.get("camera_move") or "").strip().lower()
        duration = float(beat.get("duration_s", 0.0))

        if idx == 0:
            if duration <= 0 or duration > MAX_HOOK_SECONDS:
                errors.append(f"HOOK_DURATION_INVALID:{duration}")
            hook_kind = str(beat.get("hook_token") or "").strip()
            if hook_kind and hook_kind not in HOOK_TOKENS_9:
                errors.append(f"INVALID_HOOK_TOKEN:{hook_kind}")

        if prev_move is not None and move and move == prev_move:
            errors.append(f"ADJACENT_CAMERA_MOVE_REPEAT:{idx}:{move}")
        if move == "static" and not is_payoff:
            errors.append(f"STATIC_RESERVED_FOR_PAYOFF:{idx}")
        if move:
            prev_move = move

        if str(beat.get("mode") or beat.get("track") or "").strip().lower() in {"c_roll", "croll"}:
            if not str(beat.get("anchor_freeze") or "").strip():
                errors.append(f"C_ROLL_MISSING_ANCHOR_FREEZE:{idx}")

        aid = beat.get("a_roll_id")
        if isinstance(aid, str) and aid.strip():
            seen_a_roll.add(aid.strip())

    if isinstance(expected_a_roll, list):
        missing = [str(x) for x in expected_a_roll if str(x) not in seen_a_roll]
        if missing:
            errors.append(f"DROPPED_A_ROLL_BEATS:{','.join(missing)}")

    return {"ok": len(errors) == 0, "arc": arc, "errors": errors, "beat_count": len(beats)}


def score_theme_candidate(candidate: dict[str, Any]) -> dict[str, Any]:
    """Automated 4-axis style bake-off rubric + frontend-design 5-cliche anti-slop detector."""
    bg = str(candidate.get("bg_hex") or "#0b1120").strip().lower()
    fg = str(candidate.get("fg_hex") or "#f8fafc").strip().lower()
    accent = str(candidate.get("accent_hex") or "#38bdf8").strip().lower()
    clutter = float(candidate.get("safe_zone_clutter", 0.0))
    brand_locked = bool(candidate.get("brand_locked", False))
    eyebrow = str(candidate.get("eyebrow") or "")

    contrast = wcag_contrast_ratio(fg, bg)
    delta_l = round(abs(_relative_luminance(accent) - _relative_luminance(bg)), 3)

    penalties: list[dict[str, Any]] = []
    if not brand_locked:
        if bg in _CLICHE_TERRACOTTA_BG and accent in _CLICHE_TERRACOTTA_ACCENT:
            penalties.append({"code": "CLICHE_TERRACOTTA_DEFAULT", "points": 25})
        if bg in _CLICHE_NEAR_BLACK_BG and accent in _CLICHE_ACID_ACCENTS:
            penalties.append({"code": "CLICHE_ACID_ON_NEAR_BLACK", "points": 25})
        if eyebrow and eyebrow == eyebrow.upper() and any(ch.isalpha() for ch in eyebrow):
            penalties.append({"code": "CLICHE_ALL_CAPS_EYEBROW", "points": 12})
        if bool(candidate.get("broadsheet_hairline_default")):
            penalties.append({"code": "CLICHE_BROADSHEET_HAIRLINE", "points": 12})
        if bool(candidate.get("uniform_saas_card_kit")):
            penalties.append({"code": "CLICHE_UNIFORM_SAAS_CARD_KIT", "points": 15})

    hard_fails: list[str] = []
    if contrast < MIN_WCAG_CONTRAST:
        hard_fails.append(f"WCAG_CONTRAST_LOW:{contrast}")
    if delta_l < MIN_DELTA_L:
        hard_fails.append(f"PALETTE_DELTA_L_LOW:{delta_l}")
    if clutter > MAX_SAFE_ZONE_CLUTTER:
        hard_fails.append(f"SAFE_ZONE_CLUTTER_HIGH:{clutter}")

    score = max(0, min(100, 100 - sum(p["points"] for p in penalties) - len(hard_fails) * 20))
    return {
        "ok": len(hard_fails) == 0 and score >= 75,
        "score": score,
        "axes": {
            "wcag_contrast": contrast,
            "palette_delta_l": delta_l,
            "safe_zone_clutter": clutter,
            "cliche_penalty_total": sum(p["points"] for p in penalties),
        },
        "penalties": penalties,
        "hard_fails": hard_fails,
    }


def rank_bakeoff_candidates(candidates: list[dict[str, Any]]) -> dict[str, Any]:
    scored = [
        {"theme_id": str(c.get("theme_id") or f"candidate_{i}"), **score_theme_candidate(c)}
        for i, c in enumerate(candidates)
    ]
    scored.sort(key=lambda item: (-int(item["ok"]), -int(item["score"]), item["axes"]["safe_zone_clutter"]))
    winner = scored[0]["theme_id"] if scored and scored[0]["ok"] else None
    return {"ok": winner is not None, "winner": winner, "ranked": scored}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_sb = sub.add_parser("check-storyboard")
    p_sb.add_argument("path", type=Path)
    p_bo = sub.add_parser("rank-bakeoff")
    p_bo.add_argument("path", type=Path)
    args = ap.parse_args(argv)
    data = json.loads(args.path.read_text(encoding="utf-8"))
    res = validate_storyboard(data) if args.cmd == "check-storyboard" else rank_bakeoff_candidates(data["candidates"])
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
