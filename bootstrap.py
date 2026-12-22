#!/usr/bin/env python3
"""Root forwarder for installer/bootstrap.py (SHIM_POLICY)."""

from __future__ import annotations

import runpy
from pathlib import Path

_TARGET = Path(__file__).resolve().parent / "installer" / "bootstrap.py"

if __name__ == "__main__":
    runpy.run_path(str(_TARGET), run_name="__main__")
else:
    globals()["__file__"] = str(_TARGET)
    exec(compile(_TARGET.read_text(encoding="utf-8"), str(_TARGET), "exec"), globals())
