#!/usr/bin/env python3
"""CI and pre-push: validate every tracked *.stage-gates.json."""
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_ROOT / "harness" / "runtime"))
import stage_gates  # noqa: E402

def main(argv=None):
    target = str(argv[0]) if argv else str(_ROOT)
    return stage_gates.main(["scan", target])

if __name__ == "__main__":
    sys.exit(main())
