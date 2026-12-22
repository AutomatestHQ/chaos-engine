#!/usr/bin/env python3
"""Plan-only text for a harness pull-request gate."""

from __future__ import annotations

import json

def classify_paths(paths: list[str]) -> dict[str, object]:
    return {"status": "planned", "paths": list(paths)}

def render_json(plan: dict[str, object], *, head_sha: str, budget_seconds: int) -> str:
    payload = {**plan, "head": head_sha, "budgetSeconds": budget_seconds}
    return json.dumps(payload)

def render_text(payload: dict[str, object]) -> str:
    return f"status={payload['status']}\n"
