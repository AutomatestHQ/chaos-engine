#!/usr/bin/env python3
"""Turn vague-task session fixtures into a results CSV and check the schema."""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SCHEMA_PATH = ROOT / "results-schema.json"
COLUMNS = [
    "run_id",
    "arm",
    "start_time",
    "exit_code",
    "stop_reason",
    "wall_time_s",
    "total_tokens",
    "usage_is_incomplete",
    "usage_lower_bound",
    "calls",
    "calls_before_first_product_edit",
    "harness_only_calls",
    "harness_chars",
    "acceptance_score",
    "lizard_average_ccn",
    "tests_present",
    "requirements_file_present",
]
BOOLS = {
    "usage_is_incomplete",
    "usage_lower_bound",
    "tests_present",
    "requirements_file_present",
}
INTS = {
    "exit_code",
    "calls",
    "calls_before_first_product_edit",
    "harness_only_calls",
    "harness_chars",
}
NUMBERS = INTS | {"wall_time_s", "total_tokens", "acceptance_score", "lizard_average_ccn"}

def load_schema(path: Path | None = None) -> dict:
    return json.loads((path or SCHEMA_PATH).read_text(encoding="utf-8"))

def _parse_bool(value: str) -> bool:
    if value == "true":
        return True
    if value == "false":
        return False
    raise ValueError(value)

def row_from_csv(raw: dict[str, str]) -> dict:
    row: dict = {}
    for key, value in raw.items():
        if key in BOOLS:
            row[key] = _parse_bool(value)
        elif key in INTS:
            row[key] = int(value)
        elif key in NUMBERS:
            row[key] = float(value)
        else:
            row[key] = value
    return row

def validate_row(row: dict, schema: dict | None = None) -> list[str]:
    schema = schema or load_schema()
    errors: list[str] = []
    for key in schema["required"]:
        if key not in row or row[key] is None or row[key] == "":
            errors.append(f"missing {key}")
    props = schema["properties"]
    for key, spec in props.items():
        if key not in row:
            continue
        value = row[key]
        kind = spec["type"]
        if kind == "number" and isinstance(value, bool) or kind == "number" and not isinstance(value, (int, float)):
            errors.append(f"{key} not number")
        elif kind == "integer" and (isinstance(value, bool) or not isinstance(value, int)):
            errors.append(f"{key} not integer")
        elif kind == "boolean" and not isinstance(value, bool):
            errors.append(f"{key} not boolean")
        elif kind == "string" and not isinstance(value, str):
            errors.append(f"{key} not string")
        if "enum" in spec and value not in spec["enum"]:
            errors.append(f"{key} not in enum")
    if schema.get("incomplete_requires_lower_bound"):
        if row.get("usage_is_incomplete") is True and row.get("usage_lower_bound") is not True:
            errors.append("usage_is_incomplete without lower bound")
    return errors

def session_to_row(path: Path) -> dict:
    events = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    row: dict = {
        "calls": 0,
        "calls_before_first_product_edit": 0,
        "harness_only_calls": 0,
        "harness_chars": 0,
    }
    seen_product = False
    before = 0
    for event in events:
        kind = event["type"]
        if kind == "start":
            row["arm"] = event["arm"]
            row["run_id"] = event["run_id"]
            row["start_time"] = event["start_time"]
        elif kind == "tool":
            row["calls"] += 1
            if event.get("product_edit"):
                seen_product = True
            elif not seen_product:
                before += 1
            if event.get("harness_only"):
                row["harness_only_calls"] += 1
                row["harness_chars"] += int(event.get("chars") or 0)
        elif kind == "usage":
            row["total_tokens"] = event["total_tokens"]
            row["usage_is_incomplete"] = bool(event["usage_is_incomplete"])
            row["usage_lower_bound"] = bool(event["usage_lower_bound"])
        elif kind == "acceptance":
            row["acceptance_score"] = event["score"]
        elif kind == "quality":
            row["lizard_average_ccn"] = event["lizard_average_ccn"]
            row["tests_present"] = bool(event["tests_present"])
            row["requirements_file_present"] = bool(event["requirements_file_present"])
        elif kind == "stop":
            row["exit_code"] = int(event["exit_code"])
            row["stop_reason"] = event["stop_reason"]
            row["wall_time_s"] = event["wall_time_s"]
    row["calls_before_first_product_edit"] = before if seen_product else row["calls"]
    return row

def _cell(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)

def write_csv(rows: list[dict], dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        for row in rows:
            writer.writerow({key: _cell(row[key]) for key in COLUMNS})

def dry_run(fixtures: Path, dest: Path) -> list[dict]:
    paths = sorted(fixtures.glob("*.jsonl"))
    rows = [session_to_row(path) for path in paths]
    schema = load_schema()
    for row in rows:
        errors = validate_row(row, schema)
        if errors:
            raise SystemExit(f"fixture row invalid: {errors}")
    write_csv(rows, dest)
    return rows

def manifest_hashes(root: Path | None = None) -> dict[str, str]:
    import hashlib

    root = root or ROOT
    manifest = json.loads((root / "MANIFEST.json").read_text(encoding="utf-8"))
    live = {}
    for rel in manifest["files"]:
        data = (root / rel).read_bytes()
        live[rel] = hashlib.sha256(data).hexdigest()
    return {"recorded": manifest["files"], "live": live}

def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--fixtures", type=Path, default=ROOT / "fixtures")
    parser.add_argument("--output", type=Path, default=Path("results.csv"))
    args = parser.parse_args()
    if not args.dry_run:
        raise SystemExit("pass --dry-run; a live model run is out of scope")
    dry_run(args.fixtures, args.output)

if __name__ == "__main__":
    main()
