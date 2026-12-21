#!/usr/bin/env python3
"""Remaining new-file budget for a writer brief.

Hygiene no longer carries ``FILE_CAP``. Issue 541 still states the writer
budget as 1400 tracked files: 1399 tracked files means one new file is allowed.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

FILE_BUDGET = 1400

def _tracked_count(root: Path) -> int:
    try:
        completed = subprocess.run(
            ["git", "-C", str(root), "ls-files", "-z"],
            capture_output=True,
            check=False,
        )
    except OSError:
        completed = None
    if completed is not None and completed.returncode == 0:
        return sum(1 for item in completed.stdout.split(b"\0") if item)
    count = 0
    for path in root.rglob("*"):
        if ".git" in path.parts or not path.is_file():
            continue
        count += 1
    return count

def remaining_new_files(root: Path) -> int:
    """How many new tracked files still fit under ``FILE_BUDGET``. Never negative."""
    return max(0, FILE_BUDGET - _tracked_count(Path(root)))
