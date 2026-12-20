"""Process-lifetime cache for hook modules loaded by path. Stdlib only."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType


def _part_loader() -> ModuleType:
    helper = (Path(__file__).resolve().parents[1] / "hooks" / "_part_loader.py").resolve()
    cached = sys.modules.get("_ce_part_loader")
    cached_file = getattr(cached, "__file__", None) if cached is not None else None
    if cached is not None and cached_file is not None and Path(cached_file).resolve() == helper:
        return cached
    spec = importlib.util.spec_from_file_location("_ce_part_loader", helper)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {helper}")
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
    return module


def load_module(
    module_name: str,
    path: Path | str,
    *,
    cache: bool = True,
    check_mtime: bool = True,
    cache_key: str | None = None,
) -> ModuleType:
    """Load ``path`` into ``module_name`` with sys.modules registration and rollback."""
    return _part_loader().load_module(
        module_name,
        path,
        cache=cache,
        check_mtime=check_mtime,
        cache_key=cache_key,
    )


def load_optional(
    module_name: str,
    path: Path | str,
    *,
    cache: bool = True,
    check_mtime: bool = True,
    cache_key: str | None = None,
) -> ModuleType | None:
    """Return loaded module or ``None`` if missing/failing (traced when CE_HOOK_TRACE is set)."""
    return _part_loader().load_optional(
        module_name,
        path,
        cache=cache,
        check_mtime=check_mtime,
        cache_key=cache_key,
    )


def load_cached(module_name: str, path: Path | str) -> ModuleType:
    """Return the module for ``path``, compiling it once per process."""
    return _part_loader().load_cached(module_name, path)


def trace_load_error(module_name: str, path: Path | str, exc: BaseException) -> None:
    """Append one redacted single-line diagnostic when CE_HOOK_TRACE is a file path."""
    _part_loader().trace_load_error(module_name, path, exc)
