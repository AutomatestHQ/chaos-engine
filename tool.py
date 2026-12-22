#!/usr/bin/env python3
"""Root forwarder for harness/tool.py (SHIM_POLICY)."""

from __future__ import annotations

import runpy
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_TARGET = _HERE / "harness" / "tool.py"
_HARNESS = _HERE / "harness"
if _HARNESS.is_dir() and str(_HARNESS) not in sys.path:
    sys.path.insert(0, str(_HARNESS))

if __name__ == "__main__":
    runpy.run_path(str(_TARGET), run_name="__main__")
else:
    globals()["__file__"] = str(_TARGET)
    exec(compile(_TARGET.read_text(encoding="utf-8"), str(_TARGET), "exec"), globals())
