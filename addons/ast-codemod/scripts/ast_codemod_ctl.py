#!/usr/bin/env python3
"""Opt-in AST scan and dry-run rewrite."""
from __future__ import annotations
import argparse, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts"))
import ast_rules  # noqa: E402

def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--scan", action="store_true")
    p.add_argument("--rewrite", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("path")
    args = p.parse_args()
    src = Path(args.path).read_text(encoding="utf-8")
    hits = ast_rules.evaluate(src, {"id": "calls", "rule": {"kind": "Call"}})
    if args.scan or args.dry_run or args.rewrite:
        for hit in hits:
            print(f"{hit.rule_id}:{hit.lineno}")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
