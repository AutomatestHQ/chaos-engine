#!/usr/bin/env python3
"""CLI wrapper for skill-overlay-loader."""
from __future__ import annotations
import sys
from pathlib import Path

_H = Path(__file__).resolve().parents[3]
if str(_H) not in sys.path:
    sys.path.insert(0, str(_H))
from runtime import skill_overlay  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(skill_overlay.main())
