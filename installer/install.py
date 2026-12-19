"""Ordered parts of this module. Edit the part files, not this loader."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_REPO = _HERE.parent if _HERE.name == "installer" else _HERE
_PARTS = _HERE / "install_parts"
def _part_loader() -> Path:
    preferred = _REPO / "harness" / "hooks" / "_part_loader.py"
    if preferred.is_file():
        return preferred
    return _REPO / "hooks" / "_part_loader.py"


_HELPER = _part_loader()


def _load_parts() -> None:
    spec = importlib.util.spec_from_file_location("_ce_part_loader", _HELPER)
    if spec is None or spec.loader is None:
        raise ImportError(_HELPER)
    module = importlib.util.module_from_spec(spec)
    prev = sys.modules.get(spec.name)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        if prev is None:
            sys.modules.pop(spec.name, None)
        else:
            sys.modules[spec.name] = prev
        raise
    module.load_parts(globals(), _PARTS, __name__)


_load_parts()
