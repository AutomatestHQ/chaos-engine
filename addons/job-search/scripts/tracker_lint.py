#!/usr/bin/env python3
"""Lint tracker rows for the company + role + route duplicate key. Offline."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

def lint(rows: list[dict]) -> list[str]:
    failures: list[str] = []
    seen_keys: dict[tuple[str, str, str], int] = {}
    seen_opening: dict[tuple[str, str], int] = {}
    for index, row in enumerate(rows, start=1):
        company = str(row.get("company", "")).strip()
        role = str(row.get("role", "")).strip()
        route = str(row.get("route", "")).strip()
        if not company or not role or not route:
            failures.append(f"row {index}: company, role, and route are required")
            continue
        key = (company.casefold(), role.casefold(), route.casefold())
        opening = (company.casefold(), role.casefold())
        if key in seen_keys:
            failures.append(
                f"row {index}: duplicate company+role+route (also row {seen_keys[key]})"
            )
        else:
            seen_keys[key] = index
            prior = seen_opening.get(opening)
            if prior is not None and str(row.get("reapply", "")).strip() != "owner-requested":
                failures.append(
                    f"row {index}: same company+role on a different route needs reapply: owner-requested"
                )
        seen_opening.setdefault(opening, index)
    return failures

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Tracker duplicate-key lint")
    parser.add_argument("rows", nargs="?", type=Path, help="JSON array of tracker rows")
    args = parser.parse_args(argv)
    raw = args.rows.read_text(encoding="utf-8") if args.rows else sys.stdin.read()
    rows = json.loads(raw)
    if not isinstance(rows, list):
        print("tracker_lint: expected a JSON array", file=sys.stderr)
        return 2
    failures = lint(rows)
    if failures:
        print("tracker_lint: FAIL", file=sys.stderr)
        for row in failures:
            print(row, file=sys.stderr)
        return 1
    print(f"tracker_lint: ok ({len(rows)} rows)")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
