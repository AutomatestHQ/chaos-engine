"""Facade. The implementation lives in the sibling package."""
from __future__ import annotations

import importlib._bootstrap as _bootstrap
import importlib.machinery
import sys
from pathlib import Path

_PACKAGE = "craft_qc_pkg"

def _load() -> None:
    here = Path(__file__).resolve()
    engine = here.parent / _PACKAGE / "engine.py"
    loader = importlib.machinery.SourceFileLoader(_PACKAGE + "_engine", str(engine))
    code = loader.get_code(_PACKAGE + "_engine")
    namespace = {
        "__name__": __name__,
        "__file__": str(here),
        "__package__": __package__,
    }
    _bootstrap._call_with_frames_removed(eval, code, namespace)
    globals().update({key: value for key, value in namespace.items() if not key.startswith("__")})

_load()

if __name__ == "__main__":
    raise SystemExit(main())
