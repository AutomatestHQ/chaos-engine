#!/usr/bin/env python3
"""Course preflight (AI disclosure, coupon window, audio/caption completeness & 1920x1080 deck WCAG) (#711)."""
from __future__ import annotations

import argparse
import datetime as dt
import json
from pathlib import Path
from typing import Any

def _contrast(fg: str, bg: str) -> float:
    def lum(h: str) -> float:
        s = h.strip().lstrip("#")
        rgb = [int(s[i:i + 2], 16) / 255.0 for i in (0, 2, 4)]
        lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
        return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]

    l1, l2 = lum(fg), lum(bg)
    return (max(l1, l2) + 0.05) / (min(l1, l2) + 0.05)

def check_course_preflight(meta: dict[str, Any], *, today: str | None = None) -> dict[str, Any]:
    """Verify AI disclosure, pricing/coupon validity window, loudness/captions, and 1920x1080 deck coherence."""
    errors: list[str] = []
    if not meta.get("ai_disclosure_present"):
        errors.append("missing AI disclosure statement")
    pricing = meta.get("pricing") or {}
    if pricing.get("coupon_expires"):
        exp = dt.date.fromisoformat(str(pricing["coupon_expires"]))
        ref = dt.date.fromisoformat(today) if today else dt.date.today()
        if exp < ref:
            errors.append(f"coupon expired on {exp} (< {ref})")
    if float(pricing.get("amount", 0.0)) < 0:
        errors.append("negative price amount")

    for ch in meta.get("chapters") or []:
        cid = ch.get("id", "?")
        if not ch.get("caption_path"):
            errors.append(f"chapter {cid}: missing caption file")
        lufs = float(ch.get("lufs", -16.0))
        if not (-18.0 <= lufs <= -12.0):
            errors.append(f"chapter {cid}: loudness {lufs} LUFS out of [-18, -12]")
        deck = ch.get("deck") or {}
        if deck:
            if (deck.get("width"), deck.get("height")) != (1920, 1080):
                errors.append(f"chapter {cid}: deck dimensions must be 1920x1080")
            if _contrast(str(deck.get("fg", "#FFFFFF")), str(deck.get("bg", "#0D1117"))) < 4.5:
                errors.append(f"chapter {cid}: deck contrast < 4.5:1")

    return {"status": "FAIL" if errors else "PASS", "errors": errors}

def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("manifest", type=Path)
    p.add_argument("--today", default=None)
    a = p.parse_args(argv)
    res = check_course_preflight(json.loads(a.manifest.read_text(encoding="utf-8")), today=a.today)
    print(json.dumps(res, indent=2))
    return 2 if res["status"] == "FAIL" else 0

if __name__ == "__main__":
    raise SystemExit(main())
