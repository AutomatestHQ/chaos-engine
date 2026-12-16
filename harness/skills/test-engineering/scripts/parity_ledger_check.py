#!/usr/bin/env python3
"""Fail-closed validator for characterization parity ledgers (stdlib only)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PROOF_LEVELS = (
    "unit",
    "component",
    "contract",
    "e2e",
    "prod-like",
    "outside-check",
)
_PROOF_ALIASES = {
    "ui": "e2e",
    "end-to-end": "e2e",
    "end_to_end": "e2e",
    "production-like": "prod-like",
    "prod_like": "prod-like",
    "outside": "outside-check",
}
_PROOF_RANK = {name: idx for idx, name in enumerate(PROOF_LEVELS)}
CASE_KINDS = frozenset({"works", "refuses", "bad-input", "cancel", "shutdown"})
STATUSES = frozenset({"met", "not_met", "not_yet_testable"})
REQUIRED_FIELDS = (
    "expectation_id",
    "behavior",
    "owner",
    "case_kind",
    "min_proof_level",
    "status",
    "reason",
)
_PASS_RESULTS = frozenset({"pass", "passed", "ok", "true"})


def normalize_proof_level(value: object) -> str:
    if not isinstance(value, str):
        return ""
    folded = value.strip().casefold()
    folded = _PROOF_ALIASES.get(folded, folded)
    return folded if folded in _PROOF_RANK else ""


def validate_ledger(data: object) -> list[str]:
    """Validate a parity ledger dict; empty list means valid."""
    if not isinstance(data, dict):
        return ["ledger root must be a JSON object"]
    rows = data.get("rows") if "rows" in data else data.get("expectations")
    if not isinstance(rows, list) or not rows:
        return ["ledger must define a non-empty 'rows' list"]

    errors: list[str] = []
    seen_ids: set[str] = set()

    for idx, row in enumerate(rows):
        label = f"row[{idx}]"
        if not isinstance(row, dict):
            errors.append(f"{label}: row must be an object")
            continue
        exp_id = str(row.get("expectation_id") or "").strip()
        if exp_id:
            label = f"row[{exp_id}]"
            if exp_id in seen_ids:
                errors.append(f"{label}: duplicate expectation_id")
            seen_ids.add(exp_id)

        for field in REQUIRED_FIELDS:
            val = row.get(field)
            if not isinstance(val, str) or not val.strip():
                errors.append(f"{label}: missing required field '{field}'")

        case_kind = str(row.get("case_kind") or "").strip()
        if case_kind and case_kind not in CASE_KINDS:
            errors.append(f"{label}: unknown case_kind {case_kind!r}")

        min_raw = row.get("min_proof_level")
        min_norm = normalize_proof_level(min_raw)
        if isinstance(min_raw, str) and min_raw.strip() and not min_norm:
            errors.append(f"{label}: unknown min_proof_level {min_raw!r}")

        status = str(row.get("status") or "").strip()
        if status and status not in STATUSES:
            errors.append(f"{label}: unknown status {status!r}")

        if status == "met":
            proof_raw = row.get("proof_level")
            proof_norm = normalize_proof_level(proof_raw)
            if not isinstance(proof_raw, str) or not proof_raw.strip():
                errors.append(f"{label}: 'met' row missing required field 'proof_level'")
            elif not proof_norm:
                errors.append(f"{label}: unknown proof_level {proof_raw!r}")
            elif min_norm and _PROOF_RANK[proof_norm] < _PROOF_RANK[min_norm]:
                errors.append(
                    f"{label}: proof_level {proof_norm!r} is below min_proof_level {min_norm!r}"
                )

            verifier = row.get("verifier")
            if not isinstance(verifier, str) or not verifier.strip():
                errors.append(f"{label}: 'met' row missing required 'verifier' command/id")

            result = row.get("verifier_result")
            if isinstance(result, bool):
                if result is not True:
                    errors.append(f"{label}: 'met' row verifier_result must pass")
            elif not isinstance(result, str) or result.strip().casefold() not in _PASS_RESULTS:
                errors.append(f"{label}: 'met' row missing passing verifier_result")

    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate a characterization parity ledger JSON file.")
    parser.add_argument("ledger", type=Path, help="Path to parity ledger JSON.")
    args = parser.parse_args(argv)
    if not args.ledger.is_file():
        print(f"parity_ledger_check: file not found: {args.ledger}", file=sys.stderr)
        return 2
    try:
        payload = json.loads(args.ledger.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        print(f"parity_ledger_check: bad JSON: {exc}", file=sys.stderr)
        return 2
    errors = validate_ledger(payload)
    for err in errors:
        print(f"parity_ledger_check: {err}", file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
