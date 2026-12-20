#!/usr/bin/env python3
"""Classify a test already recorded red on origin/main.

Reads ``.chaos-engine-state/known-red.json``. Does not run pytest and does not
create a worktree. A missing record is ``unclassified``.
"""
from __future__ import annotations

import json
from pathlib import Path

def _names(row: object) -> list[str]:
    if not isinstance(row, dict):
        return []
    tests = row.get("tests")
    if not isinstance(tests, list):
        return []
    return [item for item in tests if isinstance(item, str) and item]

def _matches(recorded: str, test_name: str) -> bool:
    if recorded == test_name:
        return True
    return recorded.endswith("::" + test_name) or recorded.endswith("/" + test_name)

def classify(root: Path, test_name: str) -> str:
    """``known-red`` when ``origin/main`` lists ``test_name``. Otherwise ``unclassified``."""
    path = Path(root) / ".chaos-engine-state" / "known-red.json"
    if not path.is_file():
        return "unclassified"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "unclassified"
    if not isinstance(payload, dict):
        return "unclassified"
    for recorded in _names(payload.get("origin/main")):
        if _matches(recorded, test_name):
            return "known-red"
    return "unclassified"
