#!/usr/bin/env python3
"""Confirm always-loaded-budget.json stays 7085 B."""
from __future__ import annotations
import json, sys
from pathlib import Path

def main() -> int:
    root = Path(__file__).resolve().parents[2]
    data = json.loads((root / "harness/manifests/always-loaded-budget.json").read_text(encoding="utf-8"))
    n = int(data["bytes"])
    print(f"always-loaded-budget.json {n} B")
    return 0 if n == 7085 and n <= 9500 else 1

if __name__ == "__main__":
    raise SystemExit(main())
