"""Shared test I/O, repo roots, module loader, and temp-directory helpers."""
from __future__ import annotations
import importlib.util
import sys
import tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / "harness"
for _p in (str(HARNESS), str(ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)
from runtime.repo_layout import hooks_root, installer_entry, references_root, runtime_root, skills_root  # noqa: E402,F401
_TD = tempfile.TemporaryDirectory
class _TDP:
    """Context manager yielding a temporary directory as a ``Path``."""
    def __init__(self) -> None:
        self._t = _TD()
    def __enter__(self) -> Path:
        return Path(self._t.__enter__())
    def __exit__(self, *exc: object) -> bool | None:
        return self._t.__exit__(*exc)
def _wt(path: Path, text: str) -> int:
    return path.write_text(text, encoding="utf-8")
def _rt(path: Path) -> str:
    return path.read_text(encoding="utf-8")
def _mk(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
def load_mod(name: str, path: Path | str, *, register: bool = True):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load module from {path}")
    mod = importlib.util.module_from_spec(spec)
    had_prev = name in sys.modules
    prev = sys.modules.get(name)
    if register:
        sys.modules[name] = mod
    try:
        spec.loader.exec_module(mod)
    except BaseException:
        if register:
            if had_prev:
                sys.modules[name] = prev  # type: ignore[assignment]
            else:
                sys.modules.pop(name, None)
        raise
    return mod
def load_path_mod(path: Path | str, name: str, *, register: bool = True):
    return load_mod(name, path, register=register)
def load_nr(name: str, path: Path | str):
    return load_mod(name, path, register=False)
def load_path_nr(path: Path | str, name: str):
    return load_mod(name, path, register=False)
