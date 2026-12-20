"""Ordered parts of this module. Edit the part files, not this loader."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

_PARTS = Path(__file__).resolve().parent / "delegation_gate_parts"


def _load_parts() -> None:
    helper = Path(__file__).resolve().with_name("_part_loader.py").resolve()
    module = sys.modules.get("_ce_part_loader")
    if module is None or getattr(module, "__file__", None) != str(helper):
        spec = importlib.util.spec_from_file_location("_ce_part_loader", helper)
        if spec is None or spec.loader is None:
            raise ImportError(helper)
        module = importlib.util.module_from_spec(spec)
        _had = spec.name in sys.modules
        _prev = sys.modules.get(spec.name)
        sys.modules[spec.name] = module
        try:
            spec.loader.exec_module(module)
        except BaseException:
            if _had:
                sys.modules[spec.name] = _prev
            else:
                sys.modules.pop(spec.name, None)
            raise
    module.load_parts(globals(), _PARTS, __name__)


_load_parts()
