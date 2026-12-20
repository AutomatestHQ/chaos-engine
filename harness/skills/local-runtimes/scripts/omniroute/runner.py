"""Facade. The runner body lives in runner_pkg.engine."""
from __future__ import annotations
import importlib._bootstrap as _bootstrap
import importlib.machinery
from pathlib import Path
def _load() -> None:
    here = Path(__file__).resolve()
    engine = here.parent / "runner_pkg" / "engine.py"
    loader = importlib.machinery.SourceFileLoader("omniroute_runner_engine", str(engine))
    code = loader.get_code("omniroute_runner_engine")
    namespace = {"__name__": __name__, "__file__": str(here), "__package__": __package__}
    _bootstrap._call_with_frames_removed(eval, code, namespace)
    globals().update({key: value for key, value in namespace.items() if not key.startswith("__")})
_load()
if __name__ == "__main__":
    raise SystemExit(main())
