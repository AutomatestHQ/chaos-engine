#!/usr/bin/env python3
"""Fail if a job-search skill tree contains personal-data patterns.

Owner/brand literals stay out of this portable file (distribution policy).
Those are enforced by the skill tests and optional
CE_NEUTRAL_TERMS_FILE / ~/.config/chaos-engine/neutral-terms.txt.
Phone matches that are an ISO date (YYYY-MM-DD) are skipped.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

EMAIL = re.compile(r"(?<![<\w])[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
PHONE = re.compile(r"(?:\+|00)?\d[\d().\s-]{7,}\d")
ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
YEARS = re.compile(r"\b(I have|I've)\s+\d+\+?\s+(years?|yrs)\b", re.I)

def _neutral_terms() -> tuple[str, ...]:
    configured = os.environ.get("CE_NEUTRAL_TERMS_FILE", "").strip()
    path = Path(configured) if configured else Path.home() / ".config/chaos-engine/neutral-terms.txt"
    if not path.is_file():
        return ()
    lines = (line.split("#", 1)[0].strip().casefold() for line in path.read_text(encoding="utf-8").splitlines())
    return tuple(line for line in lines if line)

def main(root: Path | None = None) -> int:
    skill = Path(root) if root is not None else Path(__file__).resolve().parents[1]
    skip = {
        Path(__file__).resolve(),
        (skill / "scripts" / "check_abstraction.py").resolve(),
        (skill / "scripts" / "check_abstraction.sh").resolve(),
    }
    files = [
        path
        for path in sorted(skill.rglob("*"))
        if path.is_file()
        and path.resolve() not in skip
        and path.suffix.lower() in {".md", ".py", ".sh"}
    ]
    failures: list[str] = []
    for path in files:
        text = path.read_text(encoding="utf-8")
        rel = path.relative_to(skill).as_posix()
        for label, pattern in (("email", EMAIL), ("phone", PHONE), ("applicant-stats", YEARS)):
            for match in pattern.finditer(text):
                if label == "phone" and ISO_DATE.fullmatch(match.group(0)):
                    continue
                line = text.count("\n", 0, match.start()) + 1
                failures.append(f"{rel}:{line}: {label}: {match.group(0)!r}")
        lower = text.casefold()
        for term in _neutral_terms():
            if term and term in lower:
                failures.append(f"{rel}: banned-term: {term!r}")
    if failures:
        print("check_abstraction: FAIL", file=sys.stderr)
        for row in failures:
            print(row, file=sys.stderr)
        return 1
    print(f"check_abstraction: ok ({len(files)} files)")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
