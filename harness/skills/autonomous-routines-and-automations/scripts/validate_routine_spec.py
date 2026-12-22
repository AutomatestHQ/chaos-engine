#!/usr/bin/env python3
from __future__ import annotations
import argparse
import json
import sys
from pathlib import Path
IRREVERSIBLE_5 = frozenset({"send", "publish", "buy", "delete", "sign"})
REQUIRED = ("trigger", "instructions", "execution", "state_file", "tools")
def validate_spec(spec: dict[str, object]) -> list[str]:
    errs = [f"missing '{k}'" for k in REQUIRED if k not in spec]
    inst, exe, tools = spec.get("instructions"), spec.get("execution"), spec.get("tools")
    if isinstance(inst, dict):
        errs.extend(f"instructions missing '{c}'" for c in ("no_change_policy", "missing_source_policy") if not str(inst.get(c) or "").strip())
    if isinstance(exe, dict) and (not isinstance(exe.get("max_turns"), int) or int(exe["max_turns"]) <= 0):
        errs.append("execution.max_turns must be > 0")
    if isinstance(tools, dict):
        bad = sorted({str(x).lower() for x in (tools.get("allowed") or [])} & IRREVERSIBLE_5)
        if bad:
            errs.append(f"tools.allowed grants Irreversible-5: {bad}")
    return errs
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("spec_json", type=Path)
    errs = validate_spec(json.loads(ap.parse_args(argv).spec_json.read_text(encoding="utf-8")))
    for e in errs:
        print(e, file=sys.stderr)
    return 1 if errs else 0
if __name__ == "__main__":
    raise SystemExit(main())
