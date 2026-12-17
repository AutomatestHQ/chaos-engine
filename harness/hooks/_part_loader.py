"""Load ordered sibling part files as modules without a compile/exec shim."""

from __future__ import annotations

import importlib._bootstrap as _bootstrap
import importlib.machinery
import importlib.util
import os
import sys
from pathlib import Path
from types import ModuleType

_MISSING = object()
_TRACE_FLAGS = frozenset({"0", "1", "true", "false", "yes", "no", "on", "off"})
_MTIME_CACHE: dict[str, tuple[Path, tuple[tuple[str, int, int, int, int], ...], ModuleType]] = {}
_LOADED_PATHS: set[Path] = set()


def safe_home() -> Path | None:
    """Return user home directory or None when unset/unresolvable."""
    override = os.environ.get("CHAOS_ENGINE_USER_HOME", "").strip()
    if override:
        try:
            return Path(os.path.expandvars(os.path.expanduser(override)))
        except (OSError, RuntimeError):
            pass
    try:
        return Path.home()
    except (OSError, RuntimeError):
        for key in ("HOME", "USERPROFILE"):
            val = os.environ.get(key, "").strip()
            if val:
                try:
                    return Path(os.path.expandvars(os.path.expanduser(val)))
                except (OSError, RuntimeError):
                    continue
        drive = os.environ.get("HOMEDRIVE", "").strip()
        hpath = os.environ.get("HOMEPATH", "").strip()
        if drive or hpath:
            return Path(f"{drive}{hpath}")
        return None


def non_project_host_roots() -> frozenset[Path]:
    """User home and host-config roots that must never be mistaken for project repos (#937)."""
    raw: list[Path] = []
    home = safe_home()
    if home is not None:
        raw.append(home)
        for rel in (
            ".gemini",
            ".claude",
            ".codex",
            ".copilot",
            ".cursor",
            ".grok",
            ".agents",
            ".config",
            ".config/opencode",
            ".config/chaos-engine",
            ".local/share/chaos-engine",
            ".local/state/chaos-engine",
            "Library/Application Support/chaos-engine",
            "Library/Application Support/chaos-engine/state",
            "AppData/Local/chaos-engine",
            "AppData/Roaming/chaos-engine",
        ):
            raw.append(home / rel)
    for key in ("CHAOS_ENGINE_USER_DIR", "CHAOS_ENGINE_STATE_DIR", "CHAOS_ENGINE_CONFIG_HOME"):
        val = os.environ.get(key, "").strip()
        if val:
            raw.append(Path(os.path.expandvars(os.path.expanduser(val))))
    for key, sub in (
        ("XDG_DATA_HOME", "chaos-engine"),
        ("XDG_STATE_HOME", "chaos-engine"),
        ("XDG_CONFIG_HOME", "chaos-engine"),
        ("XDG_CONFIG_HOME", "opencode"),
        ("LOCALAPPDATA", "chaos-engine"),
        ("APPDATA", "chaos-engine"),
    ):
        val = os.environ.get(key, "").strip()
        if val:
            raw.append(Path(os.path.expandvars(os.path.expanduser(val))) / sub)
    resolved: set[Path] = set()
    for item in raw:
        try:
            resolved.add(item.resolve())
        except (OSError, RuntimeError):
            resolved.add(item)
    return frozenset(resolved)


def _stat_sig(resolved: Path) -> tuple[tuple[str, int, int, int, int], ...]:
    st = resolved.stat()
    entries: list[tuple[str, int, int, int, int]] = [(resolved.name, st.st_mtime_ns, st.st_size, st.st_ino, st.st_ctime_ns)]
    parts_dir = resolved.with_name(f"{resolved.stem}_parts")
    if parts_dir.is_dir():
        for part in sorted(parts_dir.glob("*.py")):
            try:
                pst = part.stat()
                entries.append((part.name, pst.st_mtime_ns, pst.st_size, pst.st_ino, pst.st_ctime_ns))
            except OSError:
                continue
    return tuple(entries)


def _redact_trace(text: str) -> str:
    single = " ".join(str(text).splitlines()).replace("\t", " ")
    home_path = safe_home()
    home = str(home_path) if home_path is not None else ""
    if home and home != "~":
        single = single.replace(home, "~")
    return single[:180]


def trace_load_error(module_name: str, path: Path | str, exc: BaseException) -> None:
    """Append one redacted single-line diagnostic when CE_HOOK_TRACE is a file path."""
    trace_path = os.environ.get("CE_HOOK_TRACE", "").strip()
    if not trace_path or trace_path.casefold() in _TRACE_FLAGS:
        return
    display = _redact_trace(str(path))
    msg = _redact_trace(str(exc))
    line = f"load_error\t{module_name}\t{display}\t{os.getpid()}\t{type(exc).__name__}\t{msg}\n"
    try:
        with open(trace_path, "a", encoding="utf-8") as handle:
            handle.write(line)
    except OSError:
        return


class _SourceOnlyLoader(importlib.machinery.SourceFileLoader):
    """Compile directly from source so sub-second reloads skip 1s-granularity .pyc caches."""

    def get_code(self, fullname: str):  # type: ignore[override]
        return self.source_to_code(self.get_data(self.path), self.path)


def load_module(
    module_name: str,
    path: Path | str,
    *,
    cache: bool = True,
    check_mtime: bool = True,
    cache_key: str | None = None,
) -> ModuleType:
    """Load ``path`` into ``module_name`` with sys.modules registration, mtime cache, and rollback."""
    resolved = Path(path).resolve()
    key = cache_key or module_name
    sig: tuple[tuple[str, int, int, int, int], ...] = ()
    reloading = resolved in _LOADED_PATHS
    if cache:
        if check_mtime:
            try:
                sig = _stat_sig(resolved)
            except OSError as exc:
                trace_load_error(module_name, resolved, exc)
                raise
            hit = _MTIME_CACHE.get(key)
            if hit is not None and hit[0] == resolved and hit[1] == sig and sys.modules.get(module_name) is hit[2]:
                return hit[2]
            if hit is not None:
                reloading = True
        else:
            cached = sys.modules.get(module_name)
            cached_file = getattr(cached, "__file__", None) if cached is not None else None
            if cached is not None and cached_file is not None:
                try:
                    if Path(cached_file).resolve() == resolved:
                        return cached
                except OSError:
                    pass
    loader = _SourceOnlyLoader(module_name, str(resolved)) if reloading else None
    spec = importlib.util.spec_from_file_location(module_name, resolved, loader=loader)
    if spec is None or spec.loader is None:
        err = ImportError(f"cannot load {resolved}")
        trace_load_error(module_name, resolved, err)
        raise err
    module = importlib.util.module_from_spec(spec)
    prior = sys.modules.get(spec.name, _MISSING)
    sys.modules[spec.name] = module
    prev_dont_write = sys.dont_write_bytecode
    if reloading:
        sys.dont_write_bytecode = True
    try:
        spec.loader.exec_module(module)
    except BaseException as exc:
        if prior is _MISSING:
            sys.modules.pop(spec.name, None)
        else:
            sys.modules[spec.name] = prior  # type: ignore[assignment]
        if isinstance(exc, Exception):
            trace_load_error(spec.name, resolved, exc)
        raise
    finally:
        sys.dont_write_bytecode = prev_dont_write
    _LOADED_PATHS.add(resolved)
    if cache and check_mtime and sig:
        _MTIME_CACHE[key] = (resolved, sig, module)
    return module


def load_optional(
    module_name: str,
    path: Path | str,
    *,
    cache: bool = True,
    check_mtime: bool = True,
    cache_key: str | None = None,
) -> ModuleType | None:
    """Return loaded module or ``None`` if missing/failing (traced when CE_HOOK_TRACE is set)."""
    target = Path(path)
    if not target.is_file():
        return None
    try:
        return load_module(module_name, target, cache=cache, check_mtime=check_mtime, cache_key=cache_key)
    except Exception:
        return None


def load_cached(module_name: str, path: Path | str) -> ModuleType:
    """Return the module for ``path``, compiling it once per process."""
    return load_module(module_name, path, cache=True, check_mtime=False)


class _PartLoader(importlib.machinery.SourceFileLoader):
    def __init__(self, name: str, path: str, parent_name: str, parent_file: str) -> None:
        super().__init__(name, path)
        self._parent_name = parent_name
        self._parent_file = parent_file

    def exec_module(self, module):  # noqa: A003 - importlib API name
        code_name = module.__name__
        if code_name == "__main__":
            module.__name__ = self.name
            code_name = self.name
        code = self.get_code(code_name)
        module.__name__ = self._parent_name
        module.__file__ = self._parent_file
        _bootstrap._call_with_frames_removed(eval, code, module.__dict__)


def load_parts(parent: dict, directory: Path, module_name: str) -> None:
    """Run each part in the parent globals so later parts see earlier names."""
    for part in sorted(path for path in directory.glob("*.py") if path.name != "__init__.py"):
        name = f"{module_name}_{part.stem}"
        resolved_part = part.resolve()
        loader_cls = _SourceOnlyLoader if resolved_part in _LOADED_PATHS else importlib.machinery.SourceFileLoader
        loader = loader_cls(name, str(resolved_part))
        code = loader.get_code(name)
        _LOADED_PATHS.add(resolved_part)
        _bootstrap._call_with_frames_removed(eval, code, parent)
