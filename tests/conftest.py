"""Suite-wide Grok home sandbox (ShaftHQ/SHAFT_ENGINE#8070).

Tests must never write the developer's real ``~/.grok/config.toml``. Every
process, including an xdist worker, gets its own ``GROK_HOME``. A tripwire
refuses writes under the real Grok home. The session fails when that log is
not empty or the real ``config.toml`` bytes change.
"""

from __future__ import annotations

import atexit
import os
import shutil
import sys
import tempfile
import uuid
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
_HARNESS = _ROOT / "harness"
if _HARNESS.is_dir() and str(_HARNESS) not in sys.path:
    sys.path.insert(0, str(_HARNESS))
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import pytest

if sys.pycache_prefix is None and not sys.dont_write_bytecode:
    _tmp_pyc = Path(tempfile.gettempdir())
    _shm_pyc = Path("/dev/shm")
    if os.name != "nt" and _shm_pyc.is_dir() and os.access(_shm_pyc, os.W_OK | os.X_OK):
        try:
            if shutil.disk_usage(_shm_pyc).free >= 2 * 1024 * 1024 * 1024:
                _tmp_pyc = _shm_pyc
        except OSError:
            pass
    sys.pycache_prefix = str(_tmp_pyc / f"ce-pyc-{os.getuid() if hasattr(os, 'getuid') else 'user'}")

from tests.support.fast_harness import (
    fast_temp_base,
    is_ambient_isolated_env_key,
    select_fast_temp_and_pycache,
    strip_ambient_harness_env,
)

_STATE: dict[str, object] = {}


def _real_grok_home() -> Path:
    env = os.environ.get("GROK_HOME")
    return Path(env).expanduser() if env else Path.home() / ".grok"


def _read(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except OSError:
        return None


def grok_sandbox_env(environ: dict[str, str], *, worker_id: str | None, real_home: Path) -> dict[str, str]:
    """Return env updates. Workers do not share the controller sandbox."""
    updated = dict(environ)
    if not updated.get("CHAOS_ENGINE_PROTECTED_GROK_HOME"):
        updated["CHAOS_ENGINE_PROTECTED_GROK_HOME"] = str(real_home)
    tag = worker_id or "main"
    sandbox = Path(tempfile.mkdtemp(prefix=f"ce-test-grok-home-{tag}-"))
    updated["GROK_HOME"] = str(sandbox)
    if not updated.get("CHAOS_ENGINE_PROTECTED_GROK_HOME_LOG"):
        updated["CHAOS_ENGINE_PROTECTED_GROK_HOME_LOG"] = str(sandbox.parent / f"{sandbox.name}.tripwire.log")
    return updated


def grok_byte_problems(before: bytes | None, after: bytes | None, log: bytes) -> list[str]:
    """A real config.toml byte change fails the session. It is not advisory."""
    problems = [
        f"blocked write to the real Grok home: {line}"
        for line in log.decode("utf-8", "replace").splitlines()
        if line
    ]
    if before != after:
        problems.append("real Grok config.toml bytes changed during the run")
    return problems


_HARNESS_ENV_EXACT = frozenset({
    "CHAOS_ENGINE_SECRET_GUARD",
    "CHAOS_ENGINE_TOKEN_BUDGET",
    "CHAOS_ENGINE_APPLY_UPDATE",
    "CHAOS_ENGINE_VERSION",
    "CHAOS_ENGINE_COPY_PROMPT",
    "CHAOS_ENGINE_JSON",
    "CHAOS_ENGINE_QUIET",
    "CHAOS_ENGINE_DRY_RUN",
    "CHAOS_ENGINE_OFFLINE",
    "CHAOS_ENGINE_SKIP_TOOLS",
    "CHAOS_ENGINE_NO_AUTO_ADDONS",
    "CHAOS_ENGINE_ADDON_PATHS",
    "CHAOS_ENGINE_OVERWRITE_EDITS",
    "CHAOS_ENGINE_FORCE",
    "CHAOS_ENGINE_SHAFT_FIXTURE_ORIGIN",
    "CHAOS_ENGINE_SHAFT_SKILLS_VERSION",
    "CHAOS_ENGINE_SHAFT_AUTO_TOOLS",
    "CHAOS_ENGINE_SHAFT_FORCE",
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "ALL_PROXY",
    "http_proxy",
    "https_proxy",
    "all_proxy",
    "NO_COLOR",
    "CI",
    "JAVA_HOME",
    "TMPDIR",
    "TEMP",
    "TMP",
})


def _harness_env_key(name: str) -> bool:
    """Harness toggles a test may set. Never the Grok-home sandbox keys."""
    if name == "GROK_HOME" or name.startswith("CHAOS_ENGINE_PROTECTED_GROK_HOME"):
        return False
    if (
        name in _HARNESS_ENV_EXACT
        or name.startswith("CHAOS_ENGINE_TEST_")
        or is_ambient_isolated_env_key(name)
    ):
        return True
    return False


@pytest.fixture(autouse=True)
def _isolate_harness_env():
    """Restore harness toggles after each test so one test cannot leak them."""
    before = {key: os.environ[key] for key in os.environ if _harness_env_key(key)}
    try:
        yield
    finally:
        for key in [key for key in os.environ if _harness_env_key(key)]:
            if key not in before:
                os.environ.pop(key, None)
        os.environ.update(before)


@pytest.fixture(autouse=True)
def _reset_test_sandbox_dirs():
    """Keep per-worker sandbox data/state/config/cache clean between tests (#934)."""
    yield
    sandbox = os.environ.get("CHAOS_ENGINE_TEST_SANDBOX", "").strip()
    if not sandbox:
        return
    sb = Path(sandbox)
    if not sb.is_dir():
        return
    for sub in ("home", "data", "state", "config", "cache"):
        target = sb / sub
        shutil.rmtree(target, ignore_errors=True)
        target.mkdir(parents=True, exist_ok=True)
    for ce_sub in ("data", "state", "config", "cache"):
        (sb / ce_sub / "chaos-engine").mkdir(parents=True, exist_ok=True)


def _temp_prefixes() -> tuple[str, ...]:
    raw = tempfile.gettempdir()
    candidates = {os.path.normcase(os.path.abspath(raw))}
    try:
        candidates.add(os.path.normcase(str(Path(raw).resolve())))
    except OSError:
        pass
    return tuple(p if p.endswith(os.sep) else p + os.sep for p in candidates)


def _path_in_temp(candidate: object, prefixes: tuple[str, ...]) -> bool:
    if not isinstance(candidate, (str, os.PathLike)):
        return False
    try:
        norm = os.path.normcase(os.path.abspath(os.fspath(candidate)))
    except (OSError, TypeError, ValueError):
        return False
    return norm.startswith(prefixes)


def _protected_runtime_prefixes() -> tuple[str, ...]:
    import sysconfig

    roots: set[str] = set()
    candidates = [
        _ROOT,
        sys.prefix,
        sys.base_prefix,
        sys.exec_prefix,
        sys.base_exec_prefix,
        *sysconfig.get_paths().values(),
    ]
    for item in candidates:
        if not item:
            continue
        try:
            roots.add(os.path.normcase(os.path.abspath(os.fspath(item))))
            roots.add(os.path.normcase(str(Path(item).resolve())))
        except OSError:
            continue
    return tuple(p if p.endswith(os.sep) else p + os.sep for p in roots)

_PROTECTED_IMPORT_PREFIXES = _protected_runtime_prefixes()

def _module_from_temp(
    module: object,
    prefixes: tuple[str, ...],
    protected: tuple[str, ...] = _PROTECTED_IMPORT_PREFIXES,
) -> bool:
    mod_dict = getattr(module, "__dict__", None)
    if not isinstance(mod_dict, dict):
        return False
    mod_file = mod_dict.get("__file__")
    if mod_file is None:
        return False
    if protected and _path_in_temp(mod_file, protected):
        return False
    return _path_in_temp(mod_file, prefixes)

@pytest.fixture(autouse=True)
def _isolate_temp_imports():
    """Drop temp-dir sys.path entries and sys.modules cached from temporary overlays."""
    saved_path = list(sys.path)
    preloaded = set(sys.modules)
    try:
        yield
    finally:
        prefixes = _temp_prefixes()
        sys.path[:] = saved_path
        for name, module in list(sys.modules.items()):
            if name in preloaded:
                continue
            if _module_from_temp(module, prefixes):
                sys.modules.pop(name, None)
                parent_name, _, attr = name.rpartition(".")
                parent = sys.modules.get(parent_name) if parent_name else None
                if parent is not None and getattr(parent, attr, None) is module:
                    try:
                        delattr(parent, attr)
                    except AttributeError:
                        pass

PYTHON_314_UV_HINT = (
    "uv run --no-project --offline --python 3.14 "
    "--with pytest --with pyyaml --with pytest-xdist "
    "python -m pytest -q -n auto tests"
)
PYTHON_314_UV_ONLINE_HINT = (
    "uv run --no-project --python 3.14 "
    "--with pytest --with pyyaml --with pytest-xdist "
    "python -m pytest -q -n auto tests"
)


def _python_version_is_314_plus(exe: Path) -> bool:
    """Fast check whether *exe* is an executable Python 3.14+ interpreter."""
    import subprocess

    try:
        out = subprocess.check_output(
            [str(exe), "-c", "import sys; print(f'{sys.version_info[0]}.{sys.version_info[1]}')"],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=5,
        ).strip()
        major, minor = (int(part) for part in out.split(".", 1))
        return (major, minor) >= (3, 14)
    except (OSError, subprocess.SubprocessError, ValueError):
        return False


def _detect_python_314_executable(root: Path) -> str | None:
    """Locate an existing local Python 3.14+ interpreter for pytest guidance."""
    candidates: list[Path] = [
        root / ".venv314" / ("Scripts/python.exe" if os.name == "nt" else "bin/python"),
        root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python"),
    ]
    which_py314 = shutil.which("python3.14")
    if which_py314:
        candidates.append(Path(which_py314))
    uv_dir_env = os.environ.get("UV_PYTHON_INSTALL_DIR", "").strip()
    uv_dirs = [Path(uv_dir_env)] if uv_dir_env else [Path.home() / ".local" / "share" / "uv" / "python"]
    for uv_dir in uv_dirs:
        if uv_dir.is_dir():
            rel_exe = "python.exe" if os.name == "nt" else "bin/python3"
            for entry in sorted(uv_dir.glob("cpython-3.14*"), reverse=True):
                candidates.append(entry / rel_exe)
    seen: set[str] = set()
    for candidate in candidates:
        key = str(candidate)
        if key in seen or not candidate.is_file():
            continue
        seen.add(key)
        if _python_version_is_314_plus(candidate):
            return key
    return None


def _python_314_warning_message(found: str, root: Path) -> str:
    """Return actionable Python 3.14+ warning preserving uv run contract and offline fallback."""
    local_exe = _detect_python_314_executable(root)
    if local_exe:
        return (
            f"ChaosEngine installer and hook suites require Python 3.14+ (running {found}). "
            f"Run with detected 3.14 ({local_exe} -m pytest -q -n auto tests) or uv run: "
            f"{PYTHON_314_UV_ONLINE_HINT} (or offline once cached: {PYTHON_314_UV_HINT})"
        )
    return (
        f"ChaosEngine installer and hook suites require Python 3.14+ (running {found}). "
        f"Run with uv-managed Python 3.14: {PYTHON_314_UV_ONLINE_HINT} "
        f"(or --offline once cached: {PYTHON_314_UV_HINT})"
    )

def _real_user_home() -> Path:
    if os.name != "nt" and hasattr(os, "getuid"):
        try:
            import pwd

            return Path(pwd.getpwuid(os.getuid()).pw_dir)
        except (ImportError, KeyError, OSError):
            pass
    return Path.home()


def _schedule_home_snapshot(home: Path) -> dict[str, bytes | None]:
    rels = (
        "Library/LaunchAgents/com.chaosengine.stores.refresh.plist",
        ".config/systemd/user/chaosengine-stores.timer",
        ".config/systemd/user/chaosengine-stores.service",
        "AppData/Local/chaos-engine/stores-refresh.cmd",
        "AppData/Local/ChaosEngine/stores-refresh.cmd",
    )
    return {rel: _read(home / rel) for rel in rels}


def _schedule_home_problems(before: dict[str, bytes | None], after: dict[str, bytes | None]) -> list[str]:
    problems: list[str] = []
    for rel, prior in before.items():
        curr = after.get(rel)
        if curr != prior:
            state = "created" if prior is None else ("deleted" if curr is None else "modified")
            problems.append(f"real home timer file {state} during pytest: ~/{rel}")
    return problems


def _real_user_data_dir(home: Path) -> Path:
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA", "").strip()
        root = Path(os.path.expandvars(os.path.expanduser(base))) if base else home / "AppData" / "Local"
        return root / "chaos-engine"
    if sys.platform == "darwin":
        return home / "Library" / "Application Support" / "chaos-engine"
    xdg = os.environ.get("XDG_DATA_HOME", "").strip()
    root = Path(os.path.expandvars(os.path.expanduser(xdg))) if xdg else home / ".local" / "share"
    return root / "chaos-engine"


def _user_data_snapshot(data_root: Path) -> dict[str, bytes | None]:
    return {
        name: _read(data_root / name)
        for name in ("user-install-manifest.json", "user-receipt.json", "user-receipt.prev.json", "user.properties")
    }


def _user_data_problems(before: dict[str, bytes | None], after: dict[str, bytes | None], data_root: Path) -> list[str]:
    problems: list[str] = []
    for name, prior in before.items():
        curr = after.get(name)
        if curr != prior:
            state = "created" if prior is None else ("deleted" if curr is None else "modified")
            problems.append(f"real user data file {state} during pytest: {data_root / name}")
    return problems


def pytest_configure(config):
    real_user_home = _real_user_home()
    schedule_before = _schedule_home_snapshot(real_user_home)
    strip_ambient_harness_env(os.environ)
    try:
        user_data_home = Path.home()
    except RuntimeError:
        user_data_home = real_user_home
    real_user_data = _real_user_data_dir(user_data_home)
    user_data_before = _user_data_snapshot(real_user_data)
    if os.environ.get("CHAOS_ENGINE_ALLOW_TEST_STORE_SCHEDULE") != "1":
        os.environ["CHAOS_ENGINE_STORE_SCHEDULE"] = "0"
    fast_env = select_fast_temp_and_pycache(create=False)
    if sys.pycache_prefix is None and not sys.dont_write_bytecode:
        sys.pycache_prefix = fast_env["PYTHONPYCACHEPREFIX"]
    worker = getattr(config, "workerinput", None)
    worker_id = None
    if isinstance(worker, dict):
        worker_id = str(worker.get("workerid") or "worker")
    base_tmp = fast_temp_base(create=False)
    run_tmp: str | None = None
    if worker is None:
        base_parent = os.path.dirname(base_tmp)
        tmp_parent = (
            base_parent
            if os.path.basename(base_tmp).startswith("ce-pytest-")
            and base_parent
            and os.access(base_parent, os.W_OK | os.X_OK)
            else base_tmp
        )
        os.makedirs(tmp_parent, exist_ok=True)
        run_tmp = tempfile.mkdtemp(prefix="ce-r-", dir=tmp_parent)
        for key in ("TMPDIR", "TEMP", "TMP"):
            os.environ[key] = run_tmp
        atexit.register(shutil.rmtree, run_tmp, ignore_errors=True)
    tempfile.tempdir = None
    real = _real_grok_home()
    updated = grok_sandbox_env(dict(os.environ), worker_id=worker_id, real_home=real)
    os.environ.update(updated)
    if worker is None:
        if sys.version_info < (3, 14):
            import warnings

            found = ".".join(str(part) for part in sys.version_info[:3])
            warnings.warn(
                _python_314_warning_message(found, _ROOT),
                UserWarning,
                stacklevel=1,
            )
        if not os.environ.get("CE_OVERLAY_SESSION_ID"):
            os.environ["CE_OVERLAY_SESSION_ID"] = f"{os.getpid()}-{uuid.uuid4().hex[:8]}"
        if "real" not in _STATE:
            _STATE.update(
                real=real,
                log=Path(updated["CHAOS_ENGINE_PROTECTED_GROK_HOME_LOG"]),
                before=_read(real / "config.toml"),
                real_user_home=real_user_home,
                real_user_data=real_user_data,
                user_data_before=user_data_before,
                schedule_before=schedule_before,
                overlay_session_id=os.environ.get("CE_OVERLAY_SESSION_ID", ""),
                run_tmp=run_tmp,
            )


def pytest_sessionfinish(session, exitstatus):
    if hasattr(session.config, "workerinput") or "real" not in _STATE:
        return
    overlay_sid = str(_STATE.get("overlay_session_id") or "")
    if overlay_sid:
        safe_id = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in overlay_sid)[:48]
        for stale in Path(tempfile.gettempdir()).glob(f"ce-shared-overlay-{safe_id}-*"):
            shutil.rmtree(stale, ignore_errors=True)
    log = _STATE["log"]
    hits = _read(log) or b""  # type: ignore[arg-type]
    real_config = _STATE["real"] / "config.toml"  # type: ignore[operator]
    problems = grok_byte_problems(_STATE["before"], _read(real_config), hits)  # type: ignore[arg-type]
    if problems:
        session.config._grok_home_problems = problems
        session.exitstatus = 1
    sched_home = _STATE.get("real_user_home")
    sched_before = _STATE.get("schedule_before")
    if isinstance(sched_home, Path) and isinstance(sched_before, dict):
        sched_problems = _schedule_home_problems(sched_before, _schedule_home_snapshot(sched_home))
        if sched_problems:
            session.config._store_schedule_problems = sched_problems
            session.exitstatus = 1
    user_data_dir = _STATE.get("real_user_data")
    user_data_before = _STATE.get("user_data_before")
    if isinstance(user_data_dir, Path) and isinstance(user_data_before, dict):
        ud_problems = _user_data_problems(user_data_before, _user_data_snapshot(user_data_dir), user_data_dir)
        if ud_problems:
            session.config._user_data_problems = ud_problems
            session.exitstatus = 1


def pytest_terminal_summary(terminalreporter, exitstatus, config):
    problems = getattr(config, "_grok_home_problems", None)
    if problems:
        terminalreporter.section("grok home sandbox (#8070)", red=True)
        for item in problems:
            terminalreporter.line(f"  {item}", red=True)
    sched_problems = getattr(config, "_store_schedule_problems", None)
    if sched_problems:
        terminalreporter.section("store-refresh home sandbox (#806)", red=True)
        for item in sched_problems:
            terminalreporter.line(f"  {item}", red=True)
    ud_problems = getattr(config, "_user_data_problems", None)
    if ud_problems:
        terminalreporter.section("user data sandbox (#933)", red=True)
        for item in ud_problems:
            terminalreporter.line(f"  {item}", red=True)


def pytest_unconfigure(config):
    if hasattr(config, "workerinput"):
        return
    run_tmp = _STATE.pop("run_tmp", None)
    if isinstance(run_tmp, str) and run_tmp:
        shutil.rmtree(run_tmp, ignore_errors=True)
