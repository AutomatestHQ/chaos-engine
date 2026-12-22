#!/usr/bin/env python3
"""Repo doctor: userns preflight plus budget confirmation."""
from __future__ import annotations
import subprocess, sys
from pathlib import Path

def main() -> int:
    root = Path(__file__).resolve().parents[1]
    checks = [
        [sys.executable, str(root / "scripts/doctor/check_linux_userns_sandbox.py")],
        [sys.executable, str(root / "scripts/check_budgets.py")],
    ]
    rc = 0
    for cmd in checks:
        rc = subprocess.call(cmd, cwd=root) or rc
    return rc

if __name__ == "__main__":
    raise SystemExit(main())
