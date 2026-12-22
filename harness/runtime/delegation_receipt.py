"""Print one local-run receipt. No network (#576)."""
from __future__ import annotations
import argparse
import json
import statistics
import sys
from pathlib import Path
def _median(record: dict) -> object:
    rates = record.get("generation_tok_s")
    if isinstance(rates, list) and rates:
        return statistics.median([float(item) for item in rates])
    if isinstance(rates, (int, float)) and not isinstance(rates, bool):
        return rates
    value = record.get("median_tok_s")
    return 0 if value is None else value
def _show(value: object) -> str:
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)
def format_report(record: dict) -> str:
    wall = record.get("wall_time", record.get("wall_seconds", 0))
    lines = (
        f"wall time: {_show(wall)}",
        f"requests: {_show(record.get('requests', 0))}",
        f"prompt tokens: {_show(record.get('prompt_tokens', 0))}",
        f"generated tokens: {_show(record.get('generated_tokens', 0))}",
        f"median tok/s: {_show(_median(record))}",
        f"max context: {_show(record.get('max_context', 0))}",
        f"outcome: {_show(record.get('outcome', ''))}",
    )
    return "\n".join(lines) + "\n"
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="delegation_receipt", description=__doc__)
    parser.add_argument("record", help="JSON file of one local run")
    args = parser.parse_args(argv)
    payload = json.loads(Path(args.record).read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        print("record must be an object", file=sys.stderr)
        return 2
    sys.stdout.write(format_report(payload))
    if "initiator_kind" in payload or "watched" in payload:
        sys.stdout.write(json.dumps(attributed_receipt(str(payload.get("initiator_kind") or "unknown"), bool(payload.get("watched"))), sort_keys=True) + "\n")
    return 0
def attributed_receipt(initiator_kind, watched):
    from runtime.cob_openbot import receipt_ok
    return receipt_ok(initiator_kind, watched)
