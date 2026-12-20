"""Fast test-harness helpers (#724): tmpfs cache, lazy overlay proxy, JUnit LPT, in-proc CLI."""

from __future__ import annotations

import contextlib
import hashlib
import io
import os
import shutil
import site
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from collections.abc import Mapping, MutableMapping
from pathlib import Path

_PARENT_USER_BASE = (
    site.getuserbase()
    if site.ENABLE_USER_SITE and Path(site.getusersitepackages()).is_dir()
    else None
)


def _shm_is_executable(shm: Path) -> bool:
    if os.name == "nt" or not (shm.is_dir() and os.access(shm, os.W_OK | os.X_OK)):
        return False
    noexec = getattr(os, "ST_NOEXEC", 0)
    if noexec and hasattr(os, "statvfs"):
        try:
            if os.statvfs(shm).f_flag & noexec:
                return False
        except OSError:
            return False
    return True


def _non_shm_tempdir() -> Path:
    raw = Path(tempfile.gettempdir())
    if os.name != "nt" and (raw == Path("/dev/shm") or str(raw).startswith("/dev/shm/")) and not _shm_is_executable(Path("/dev/shm")):
        tmp = Path("/tmp")
        if tmp.is_dir() and os.access(tmp, os.W_OK | os.X_OK):
            return tmp
    return raw


def select_fast_temp_and_pycache(
    min_free_bytes: int = 2 * 1024 * 1024 * 1024,
    *,
    create: bool = True,
) -> dict[str, str]:
    """Use /dev/shm tmpfs when >= 2 GiB free (else system temp) for TMPDIR and PYTHONPYCACHEPREFIX.

    Eliminates the -B exec_module penalty on large modules while keeping
    scripts/ci/check_repo_hygiene.py banned_tracked == 0 inside the repo checkout.
    """
    base = _non_shm_tempdir()
    shm = Path("/dev/shm")
    if _shm_is_executable(shm):
        try:
            if shutil.disk_usage(shm).free >= min_free_bytes:
                base = shm
        except OSError:
            pass
    uid_tag = str(os.getuid()) if hasattr(os, "getuid") else os.environ.get("USERNAME", "user")
    tmp_root = base / f"ce-pytest-{uid_tag}"
    pyc_root = base / f"ce-pyc-{uid_tag}"
    if create:
        tmp_root.mkdir(parents=True, exist_ok=True)
    pyc_root.mkdir(parents=True, exist_ok=True)
    return {
        "TMPDIR": str(tmp_root),
        "TEMP": str(tmp_root),
        "TMP": str(tmp_root),
        "PYTHONPYCACHEPREFIX": str(pyc_root),
    }


@contextlib.contextmanager
def atomic_file_lock(lock_path: Path, *, timeout_s: float = 120.0):
    """Cross-platform exclusive lock on ``lock_path`` (flock on POSIX, lockfile on Windows)."""
    lock_path = Path(lock_path)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        import fcntl

        with lock_path.open("a+", encoding="utf-8") as handle:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        return
    deadline = time.monotonic() + timeout_s
    fd: int | None = None
    while True:
        try:
            fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_RDWR)
            break
        except FileExistsError:
            if time.monotonic() >= deadline:
                raise TimeoutError(f"timed out waiting for lock {lock_path}")
            time.sleep(0.05)
    try:
        yield
    finally:
        if fd is not None:
            os.close(fd)
        lock_path.unlink(missing_ok=True)


class _LazyOverlaySubpath:
    """Deferred subpath beneath a LazyOverlayProxy so `/` at import time stays zero-cost."""

    def __init__(self, root_proxy: LazyOverlayProxy, parts: tuple[str, ...]) -> None:
        object.__setattr__(self, "_root_proxy", root_proxy)
        object.__setattr__(self, "_parts", parts)

    def _resolve(self) -> Path:
        base = object.__getattribute__(self, "_root_proxy")._get()
        for part in object.__getattribute__(self, "_parts"):
            base = base / part
        return base

    def __truediv__(self, other) -> _LazyOverlaySubpath:
        parts = object.__getattribute__(self, "_parts")
        return _LazyOverlaySubpath(
            object.__getattribute__(self, "_root_proxy"),
            (*parts, os.fspath(other)),
        )

    def __fspath__(self) -> str:
        return os.fspath(self._resolve())

    def __str__(self) -> str:
        return str(self._resolve())

    def __repr__(self) -> str:
        parts = "/".join(object.__getattribute__(self, "_parts"))
        return f"_LazyOverlaySubpath({parts!r})"

    def __eq__(self, other) -> bool:
        return self._resolve() == other

    def __hash__(self) -> int:
        return hash(self._resolve())

    def __getattr__(self, name: str):
        return getattr(self._resolve(), name)


class LazyOverlayProxy:
    """Lazily materializes session_overlay(root) on first actual Path access."""

    def __init__(self, builder) -> None:
        object.__setattr__(self, "_builder", builder)
        object.__setattr__(self, "_resolved", None)

    def _get(self) -> Path:
        resolved = object.__getattribute__(self, "_resolved")
        if resolved is None:
            resolved = Path(object.__getattribute__(self, "_builder")())
            object.__setattr__(self, "_resolved", resolved)
        return resolved

    def __truediv__(self, other) -> _LazyOverlaySubpath:
        return _LazyOverlaySubpath(self, (os.fspath(other),))

    def __fspath__(self) -> str:
        return os.fspath(self._get())

    def __str__(self) -> str:
        return str(self._get())

    def __repr__(self) -> str:
        resolved = object.__getattribute__(self, "_resolved")
        return f"LazyOverlayProxy({resolved!r})"

    def __eq__(self, other) -> bool:
        return self._get() == other

    def __hash__(self) -> int:
        return hash(self._get())

    def __getattr__(self, name: str):
        return getattr(self._get(), name)


def invoke_cli_inproc(
    main_fn,
    argv: list[str],
    *,
    stdin_text: str = "",
    env_overrides: dict[str, str] | None = None,
) -> tuple[int, str, str]:
    """In-process CLI/hook invoker avoiding 40-80ms Python subprocess spawns for contract tests."""
    out_buf, err_buf = io.StringIO(), io.StringIO()
    in_buf = io.StringIO(stdin_text)
    old_stdin = sys.stdin
    old_env = os.environ.copy()
    rc = 0
    try:
        if env_overrides:
            os.environ.update(env_overrides)
        sys.stdin = in_buf
        with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
            try:
                res = main_fn(argv)
                rc = int(res) if isinstance(res, int) else 0
            except SystemExit as exc:
                rc = exc.code if isinstance(exc.code, int) else (1 if exc.code else 0)
    finally:
        sys.stdin = old_stdin
        os.environ.clear()
        os.environ.update(old_env)
    return rc, out_buf.getvalue(), err_buf.getvalue()


def _resolve_classname_file(classname: str, root: Path) -> str:
    """Resolve pytest JUnit classname (e.g. ``tests.scripts.test_foo.MyTest``) to real ``.py`` path."""
    parts = [p for p in classname.split(".") if p]
    for end in range(len(parts), 0, -1):
        cand = Path(*parts[: end - 1], f"{parts[end - 1]}.py")
        if (root / cand).is_file():
            return cand.as_posix()
    return "/".join(parts) + ".py" if parts else ""


def parse_junit_durations(xml_paths: list[Path], *, root: Path | None = None) -> dict[str, float]:
    """Aggregate recorded per-file pytest durations (seconds) from JUnit XML reports for LPT sharding."""
    repo_root = Path(root).resolve() if root is not None else Path(__file__).resolve().parents[2]
    totals: dict[str, float] = {}
    for xml_path in xml_paths:
        if not xml_path.is_file():
            continue
        try:
            tree = ET.parse(xml_path)
        except ET.ParseError:
            continue
        for case in tree.getroot().iter("testcase"):
            file_attr = (case.attrib.get("file") or "").replace("\\", "/").strip()
            if not file_attr:
                classname = case.attrib.get("classname") or ""
                if classname.startswith("tests.") or classname.startswith("harness."):
                    file_attr = _resolve_classname_file(classname, repo_root)
            if not file_attr:
                continue
            try:
                sec = float(case.attrib.get("time") or 0.0)
            except ValueError:
                sec = 0.0
            totals[file_attr] = totals.get(file_attr, 0.0) + max(0.0, sec)
    return totals


def shared_overlay_root(origin: Path, session_id: str) -> Path:
    """Deterministic shared overlay base directory for a pytest/xdist session."""
    digest = hashlib.sha256(str(origin.resolve()).encode("utf-8")).hexdigest()[:10]
    safe_id = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in session_id)[:48]
    return Path(tempfile.gettempdir()) / f"ce-shared-overlay-{safe_id}-{digest}"


AMBIENT_ISOLATION_EXACT = frozenset({
    "ANTIGRAVITY_CONVERSATION_ID",
    "CHAOS_ENGINE_CACHE_DIR",
    "CHAOS_ENGINE_CONFIG_HOME",
    "CHAOS_ENGINE_DERIVED_VERSION",
    "CHAOS_ENGINE_GRAPHIFY_OUT",
    "CHAOS_ENGINE_HOOK_EVENT",
    "CHAOS_ENGINE_HOOK_LAYER",
    "CHAOS_ENGINE_HOOK_PAYLOAD",
    "CHAOS_ENGINE_HOOK_SOURCE",
    "CHAOS_ENGINE_HOST",
    "CHAOS_ENGINE_MEMPALACE",
    "CHAOS_ENGINE_MEMPALACE_BACKEND",
    "CHAOS_ENGINE_MEMORY",
    "CHAOS_ENGINE_PLAN_AUTO_PANE",
    "CHAOS_ENGINE_PLAN_MUX",
    "CHAOS_ENGINE_PLAN_PANE_MODE",
    "CHAOS_ENGINE_PLAN_TASK",
    "CHAOS_ENGINE_PLAN_TERMINAL_KEY",
    "CHAOS_ENGINE_PROJECT_DIR",
    "CHAOS_ENGINE_RUN_RECEIPT",
    "CHAOS_ENGINE_SCOPE",
    "CHAOS_ENGINE_SESSION_ID",
    "CHAOS_ENGINE_SESSION_WORKTREE",
    "CHAOS_ENGINE_STATE_DIR",
    "CHAOS_ENGINE_STICKY_CHECKLIST",
    "CHAOS_ENGINE_STORE_REGISTRY",
    "CHAOS_ENGINE_TASKS_DIR",
    "CHAOS_ENGINE_TOOL_PY",
    "CHAOS_ENGINE_USER_DIR",
    "CHAOS_ENGINE_USER_HOME",
    "CHAOS_ENGINE_USER_OVERLAY",
    "CHAOS_ENGINE_USER_PAYLOAD",
    "CHAOS_SESSION_WORKTREE",
    "SHAFT_GRAPHIFY_OUT",
    "SHAFT_MEMPALACE",
    "XDG_CACHE_HOME",
    "XDG_CONFIG_HOME",
    "XDG_DATA_HOME",
    "XDG_STATE_HOME",
    "CODEX_THREAD_ID",
    "CODEX_HOME",
    "OPENCODE_SESSION_ID",
    "OPENCODE_PID",
    "GROK_SESSION_ID",
    "GROK_HOOK_EVENT",
    "CLAUDE_CODE_ENTRYPOINT",
    "CLAUDE_CONFIG_DIR",
    "CLAUDE_PLUGIN_ROOT",
    "CLAUDE_PROJECT_DIR",
    "CLAUDE_SESSION_ID",
    "COPILOT_HOME",
    "CURSOR_AGENT",
    "CURSOR_CONVERSATION_ID",
    "CURSOR_REQUEST_ID",
    "GEMINI_HOME",
    "GEMINI_PROJECT_DIR",
    "TMUX",
    "TMUX_PANE",
    "ZELLIJ",
    "ZELLIJ_PANE_ID",
    "ZELLIJ_SESSION_NAME",
    "KITTY_WINDOW_ID",
    "WEZTERM_PANE",
    "WT_SESSION",
    "ITERM_SESSION_ID",
    "TERM_SESSION_ID",
    "KONSOLE_DBUS_SESSION",
    "KONSOLE_DBUS_SERVICE",
    "TILIX_ID",
})
AMBIENT_ISOLATION_PREFIXES = ("ANTIGRAVITY_",)


def is_ambient_isolated_env_key(name: str) -> bool:
    """True for ambient host/session/mux/store overrides stripped for CI parity (#794)."""
    return name in AMBIENT_ISOLATION_EXACT or name.startswith(AMBIENT_ISOLATION_PREFIXES)


def strip_ambient_harness_env(environ: MutableMapping[str, str]) -> list[str]:
    """Remove ambient host/session/mux/store env vars from *environ* in place."""
    removed = sorted(key for key in list(environ) if is_ambient_isolated_env_key(key))
    for key in removed:
        environ.pop(key, None)
    return removed


def fast_temp_base(*, create: bool = True) -> str:
    """Return a fast executable base temp dir (``/dev/shm/ce-pytest-<uid>`` when viable)."""
    fast_env = select_fast_temp_and_pycache(create=create)
    base_tmp = fast_env["TMPDIR"]
    if (
        os.name != "nt"
        and base_tmp.startswith("/dev/shm/")
        and not _shm_is_executable(Path("/dev/shm"))
    ):
        return str(_non_shm_tempdir())
    return base_tmp


def isolated_worker_env(
    environ: Mapping[str, str],
    *,
    temp_root: Path,
    grok_home: Path | None = None,
    worker_home: Path | None = None,
) -> dict[str, str]:
    """Build a CI-parity worker env with ambient overrides stripped and temp isolated (#794)."""
    worker_env = dict(environ)
    strip_ambient_harness_env(worker_env)
    fast_env = select_fast_temp_and_pycache(create=False)
    worker_env["CHAOS_ENGINE_STORE_REFRESH"] = "0"
    worker_env["CHAOS_ENGINE_SKIP_UPDATE_CHECK"] = "1"
    worker_env["PYTHONPYCACHEPREFIX"] = fast_env["PYTHONPYCACHEPREFIX"]
    worker_env.pop("PYTHONDONTWRITEBYTECODE", None)
    temp_dir = str(temp_root)
    worker_env["TMPDIR"] = temp_dir
    worker_env["TEMP"] = temp_dir
    worker_env["TMP"] = temp_dir
    if grok_home is not None:
        grok_home.mkdir(parents=True, exist_ok=True)
        worker_env["CHAOS_ENGINE_PROTECTED_GROK_HOME"] = str(grok_home)
        worker_env["GROK_HOME"] = str(grok_home)
        worker_env["CHAOS_ENGINE_PROTECTED_GROK_HOME_LOG"] = str(
            temp_root / "grok-home.tripwire.log"
        )
    if worker_home is not None:
        worker_home.mkdir(parents=True, exist_ok=True)
        xdg_dirs = {
            "XDG_CONFIG_HOME": worker_home / "xdg-config",
            "XDG_DATA_HOME": worker_home / "xdg-data",
            "XDG_STATE_HOME": worker_home / "xdg-state",
            "XDG_CACHE_HOME": worker_home / "xdg-cache",
            "LOCALAPPDATA": worker_home / "localappdata",
        }
        for path in xdg_dirs.values():
            path.mkdir(parents=True, exist_ok=True)
        worker_env["HOME"] = str(worker_home)
        worker_env["USERPROFILE"] = str(worker_home)
        if _PARENT_USER_BASE and "PYTHONUSERBASE" not in worker_env:
            worker_env["PYTHONUSERBASE"] = _PARENT_USER_BASE
        for key, path in xdg_dirs.items():
            worker_env[key] = str(path)
    return worker_env
