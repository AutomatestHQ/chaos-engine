#!/usr/bin/env python3
"""Confirm L1 budget and SIZE_CAP hygiene."""
from __future__ import annotations
import json, subprocess, sys
from pathlib import Path

def main() -> int:
    root = Path(__file__).resolve().parents[1]
    n = int(json.loads((root / "harness/manifests/always-loaded-budget.json").read_text(encoding="utf-8"))["bytes"])
    print(f"always-loaded-budget.json {n} B")
    if n != 7086:
        return 1
    rc = subprocess.call([sys.executable, str(root / "scripts/ci/check_repo_hygiene.py")], cwd=root)
    return rc

if __name__ == "__main__":
    raise SystemExit(main())
