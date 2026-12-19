#!/usr/bin/env python3
"""Plan and verify ChaosEngine-owned runtime dependencies."""

from __future__ import annotations

import argparse
from collections.abc import Collection
from contextlib import ExitStack, closing, contextmanager, nullcontext
import ctypes.wintypes
import errno
import hashlib
import json
import math
import os
import platform
import re
import secrets
import shlex
import shutil
import sqlite3
import ssl
import stat
import subprocess  # nosec B404 - fixed list-form dependency commands from tracked spec.
import sys
import tarfile
import time
import urllib.error
import urllib.request
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path, PurePosixPath, PureWindowsPath

if "_ce_load_module" not in globals():
    try:
        from hooks._part_loader import (
            load_cached as _ce_load_cached,
            load_module as _ce_load_module,
            load_optional as _ce_load_optional,
        )
    except ImportError:
        _ce_root = str(Path(__file__).resolve().parents[2])
        if _ce_root not in sys.path:
            sys.path.insert(0, _ce_root)
        from hooks._part_loader import (
            load_cached as _ce_load_cached,
            load_module as _ce_load_module,
            load_optional as _ce_load_optional,
        )

def _load_common():
    try:
        import runtime.common as module
        if hasattr(module, "KG_COMPANION_FILES") and hasattr(module, "is_kg_only_palace"):
            return module
    except ImportError:
        pass
    here = Path(__file__).resolve()
    path = (here.parents[1] if here.parent.name.endswith("_parts") else here.parent) / "common.py"
    return _ce_load_module(f"_ce_common_{hashlib.sha256(str(path).encode()).hexdigest()[:12]}", path, cache=True)

is_link_or_reparse = _load_common().is_link_or_reparse


RECEIPT_SCHEMA = 1
RUNTIME_CONTRACT_VERSION = 2
STALE_AFTER = timedelta(hours=24)
RECEIPT_NAME = "receipt.json"
LOCK_MAGIC = b"chaos-engine-dependencies-lock-v1\n"
UV_TOOLS_LOCK_NAME = ".chaos-engine-uv-tools.lock"
UV_TOOL_INSTALL_ATTEMPTS = 5
UV_TOOL_INSTALL_RETRY_SLEEP_S = 0.5


def python_cli() -> str:
    return "py -3" if os.name == "nt" else "python3"


APP_CONTROL_FIX_NEXT = (
    "Windows Smart App Control / WDAC blocked an unsigned Python child process. "
    "Install a signed python.org CPython 3.14 from "
    "https://www.python.org/downloads/windows/, set "
    "UV_PYTHON_PREFERENCE=only-system, then rerun the ChaosEngine install "
    "one-liner. Do not retry the failed repair in a loop."
)


_PROBE_TIMEOUT_ENV = "CHAOS_ENGINE_PROBE_TIMEOUT_SECONDS"
_DEFAULT_PROBE_TIMEOUT_SECONDS = 30.0
_PROBE_SECRET_ASSIGNMENT = re.compile(
    r"(?i)\b(token|secret|password|passwd|api[_-]?key|authorization)\b"
    r"(\s*[=:]\s*)([^\s'\";]+)"
)


def _probe_timeout_seconds(value: object = None) -> float:
    """Bounded positive probe timeout. Invalid input falls back to 30 seconds."""
    raw = os.environ.get(_PROBE_TIMEOUT_ENV) if value is None else value
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return _DEFAULT_PROBE_TIMEOUT_SECONDS
    try:
        seconds = float(raw)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return _DEFAULT_PROBE_TIMEOUT_SECONDS
    if not math.isfinite(seconds) or seconds <= 0:
        return _DEFAULT_PROBE_TIMEOUT_SECONDS
    return seconds


def _probe_text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return str(value)


_PROBE_PROVIDER_TOKEN = re.compile(
    r"\b(?:ghp_[A-Za-z0-9]{10,}|github_pat_[A-Za-z0-9_]{10,}|gho_[A-Za-z0-9]{10,}|sk-[A-Za-z0-9_-]{12,}|xox[baprs]-[A-Za-z0-9-]{10,}|AKIA[0-9A-Z]{16})\b"
)
_PROBE_JWT = re.compile(r"\beyJ[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}\b")
_PROBE_BEARER = re.compile(r"(?i)(\bbearer\s+)[^\s\"']+")
_PROBE_URL_USERINFO = re.compile(r"(https?://)([^/@\s:]+:[^/@\s]+@)")
_PROBE_PROFILE_PREFIX = re.compile(
    r"(?i)(?:[A-Z]:[/\\]Users[/\\][^/\\\s\"']+|/(?:Users|home)/[^/\s\"']+)"
)


def _redact_probe_text(text: object) -> str:
    """Strip user home paths, tokens, JWTs, and credential assignments from probe text."""
    rendered = _probe_text(text)
    homes: set[str] = set()
    try:
        home = _user_home()
        homes.update({str(home), str(home.resolve())})
    except (OSError, RuntimeError):
        pass
    for account_home in sorted(homes, key=len, reverse=True):
        if not account_home:
            continue
        for variant in {account_home, account_home.replace("\\", "/")}:
            rendered = re.sub(re.escape(variant), "<home>", rendered, flags=re.IGNORECASE)
    rendered = _PROBE_PROFILE_PREFIX.sub("<home>", rendered)
    for key in ("GITHUB_TOKEN", "GH_TOKEN", "CHAOS_ENGINE_TOKEN", "UV_INDEX_PASSWORD"):
        secret = os.environ.get(key)
        if secret and len(secret) >= 4:
            rendered = rendered.replace(secret, "<redacted>")
    rendered = _PROBE_URL_USERINFO.sub(r"\1<redacted>@", rendered)
    rendered = _PROBE_JWT.sub("<redacted>", rendered)
    rendered = _PROBE_PROVIDER_TOKEN.sub("<redacted>", rendered)
    rendered = _PROBE_BEARER.sub(r"\1<redacted>", rendered)
    rendered = _PROBE_SECRET_ASSIGNMENT.sub(r"\1\2<redacted>", rendered)
    return rendered


def _python_candidate_argv(candidate: object) -> list[str] | None:
    """Normalize a Path, str path, argv tuple/list, or command string into argv."""
    if isinstance(candidate, os.PathLike):
        raw = os.fspath(candidate).strip()
        return [raw] if raw else None
    if isinstance(candidate, (list, tuple)):
        values = [os.fspath(part) if isinstance(part, os.PathLike) else str(part) for part in candidate]
        return values or None
    if isinstance(candidate, str):
        raw = candidate.strip()
        if not raw:
            return None
        if (
            "\\" in raw
            or re.match(r"^[A-Za-z]:[/\\]", raw)
            or raw.lower().endswith(".exe")
            or Path(raw).is_file()
        ):
            return [raw]
        values = shlex.split(raw, posix=(os.name != "nt"))
        return values or None
    return None


def _probe_python_candidate(argv: list[str]) -> tuple[str | None, str | None]:
    """Return (executable, version) for one interpreter argv, best effort."""
    launcher = argv[0]
    try:
        result = subprocess.run(
            [
                *argv,
                "-c",
                "import sys; print(sys.version.split()[0]); print(sys.executable)",
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=15,
        )
    except (OSError, subprocess.SubprocessError):
        return (None, None)
    lines = [line.strip() for line in (result.stdout or "").splitlines() if line.strip()]
    if getattr(result, "returncode", 1) != 0:
        return (None, None)
    version = lines[0] if lines else _python_version_from_name(" ".join(argv))
    executable = lines[1] if len(lines) > 1 else launcher
    if not Path(executable).is_file():
        executable = launcher
    return (executable if Path(executable).is_file() else None, version)


def _python_version_from_name(text: str) -> str | None:
    """Infer a CPython major.minor from a candidate path such as Python314."""
    match = re.search(r"(?<!\d)(\d)\.(\d{1,2})(?!\d)", text)
    if match:
        return f"{match.group(1)}.{match.group(2)}"
    match = re.search(r"(?i)python(\d)(\d{1,2})(?!\d)", text)
    if match:
        return f"{match.group(1)}.{match.group(2)}"
    return None


def _signature_status_text(value: object) -> str | None:
    if isinstance(value, dict):
        value = value.get("Status", value.get("status"))
    if isinstance(value, bool):
        return "Valid" if value else "Invalid"
    if value is None:
        return None
    return str(value).strip()


_SIGNED_PYTHON_PROBE_ERROR: str | None = None
_SIGNED_PYTHON_FALLBACK_SERIES = ("3.14",)


def _powershell_probe_order() -> list[tuple[str, bool]]:
    """pwsh first. Windows PowerShell 5.1 must not inherit PSModulePath."""
    order: list[tuple[str, bool]] = []
    pwsh = shutil.which("pwsh")
    if pwsh:
        order.append((pwsh, False))
    powershell = shutil.which("powershell") or shutil.which("powershell.exe")
    if powershell and powershell not in {item[0] for item in order}:
        order.append((powershell, True))
    return order


def _powershell_child_env(strip_ps_module_path: bool) -> dict[str, str] | None:
    if not strip_ps_module_path:
        return None
    return {
        key: value
        for key, value in os.environ.items()
        if key.casefold() != "psmodulepath"
    }


def _probe_authenticode_signature(executable: str) -> tuple[str | None, str | None]:
    """Return ``(status, probe_error)``. A failed shell is not an unsigned binary."""
    shells = _powershell_probe_order()
    if not shells:
        return None, None
    script = (
        "(Get-AuthenticodeSignature -LiteralPath '"
        + executable.replace("'", "''")
        + "').Status"
    )
    last_error = ""
    for shell, strip_ps_module_path in shells:
        try:
            result = subprocess.run(
                [shell, "-NoProfile", "-NonInteractive", "-Command", script],
                capture_output=True,
                text=True,
                check=False,
                timeout=20,
                env=_powershell_child_env(strip_ps_module_path),
            )
        except (OSError, subprocess.SubprocessError) as error:
            last_error = str(error).strip() or "Authenticode probe failed"
            continue
        if getattr(result, "returncode", 1) == 0:
            status = (result.stdout or "").strip()
            if status:
                return status, None
            last_error = "empty Authenticode status"
            continue
        last_error = (
            (result.stderr or result.stdout or f"exit-{result.returncode}").strip()
        )
    return None, (last_error or "Authenticode probe failed")[:500]


def _authenticode_signature_status(executable: str) -> str | None:
    """Authenticode status from PowerShell. Missing tooling is not a failure."""
    status, _probe_error = _probe_authenticode_signature(executable)
    return status


def _signed_python_candidates(pin_series: str) -> list[object]:
    candidates: list[object] = []
    launcher = shutil.which("py") or shutil.which("py.exe")
    if launcher:
        candidates.append([launcher, f"-{pin_series}"])
    for name in ("python.exe", "python"):
        found = shutil.which(name)
        if found:
            candidates.append(found)
    series_number = pin_series.replace(".", "")
    local_appdata = os.environ.get("LOCALAPPDATA", "").strip()
    roots = []
    if local_appdata:
        candidates.append(Path(local_appdata) / "chaos-engine" / "python" / f"signed-{pin_series}" / "tools" / "python.exe")
        roots.append(Path(local_appdata) / "Programs" / "Python")
    roots.extend((Path("C:/Program Files"), Path("C:/Program Files (x86)")))
    for root in roots:
        candidates.append(root / f"Python{series_number}" / "python.exe")
    candidates.append(Path(f"C:/Python{series_number}/python.exe"))
    return candidates


def find_signed_system_python(
    pin_series: str = "3.14",
    *,
    candidates: object = None,
    signature_checker=None,
) -> str | None:
    """Return a signed Windows CPython path that satisfies ``pin_series``.

    Candidates may be paths, argv lists, or shlex strings. On non-Windows hosts
    the default candidate list is empty; callers may still inject candidates and
    a checker for deterministic tests.
    """
    global _SIGNED_PYTHON_PROBE_ERROR
    series = str(pin_series or "3.14").strip()
    widen = candidates is None
    if candidates is None:
        if os.name != "nt":
            _SIGNED_PYTHON_PROBE_ERROR = None
            return None
        series_order = [series]
        for item in _SIGNED_PYTHON_FALLBACK_SERIES:
            if item not in series_order:
                series_order.append(item)
        candidates = []
        for item in series_order:
            candidates.extend(_signed_python_candidates(item))
    else:
        series_order = [series]
    if isinstance(candidates, (str, Path)):
        candidates = [candidates]
    try:
        iterable = list(candidates)  # type: ignore[arg-type]
    except TypeError:
        _SIGNED_PYTHON_PROBE_ERROR = None
        return None
    probe_errors: list[str] = []
    saw_status = False
    for wanted in series_order:
        expected = wanted.split(".", 1)
        for candidate in iterable:
            argv = _python_candidate_argv(candidate)
            if argv is None:
                continue
            executable, version = _probe_python_candidate(argv)
            if not executable:
                continue
            if expected and len(expected) == 2:
                if not isinstance(version, str) or not (
                    version == wanted or version.startswith(wanted + ".")
                ):
                    continue
            if callable(signature_checker):
                status = _signature_status_text(signature_checker(executable))
                probe_error = None
            else:
                status, probe_error = _probe_authenticode_signature(executable)
            if probe_error and not status:
                probe_errors.append(probe_error)
                continue
            saw_status = True
            if status is not None and status.casefold() == "valid":
                _SIGNED_PYTHON_PROBE_ERROR = None
                return executable
        if not widen:
            break
    _SIGNED_PYTHON_PROBE_ERROR = None if saw_status or not probe_errors else probe_errors[-1]
    return None


def uv_tools_dir_for(system: str, env: dict[str, str], home: Path) -> Path:
    """uv tool root. Windows uses APPDATA; POSIX uses ~/.local/share."""
    if system == "nt":
        appdata = env.get("APPDATA") or str(Path(home) / "AppData" / "Roaming")
        return Path(appdata) / "uv" / "tools"
    return Path(home) / ".local" / "share" / "uv" / "tools"


def uv_tool_executable(tools: Path, package: str, name: str, system: str | None = None) -> Path:
    """Launcher inside a uv tool tree. Windows is Scripts/<name>.exe."""
    system = system or os.name
    if system == "nt":
        return Path(tools) / package / "Scripts" / f"{name}.exe"
    return Path(tools) / package / "bin" / name


def _user_home() -> Path:
    """Home from user_paths so the override stays in one module."""
    cached = sys.modules.get("runtime.user_paths")
    if cached is not None and hasattr(cached, "home_dir"):
        return cached.home_dir()
    import importlib.util

    path = Path(__file__).resolve().parent / "user_paths.py"
    module = _ce_load_module("chaos_engine_dependencies_user_paths", path, cache=True)
    return module.home_dir()


def default_uv_tools_dir() -> Path:
    """Shared account uv tools directory (concurrent bots race here)."""
    override = os.environ.get("UV_TOOL_DIR")
    if override:
        return Path(override).expanduser()
    return uv_tools_dir_for(os.name, dict(os.environ), _user_home())


@contextmanager
def uv_tools_dir_lock(tools_root: Path | None = None):
    """Exclusive lock for account-scoped ``uv tool install`` mutations."""
    root = Path(tools_root) if tools_root is not None else default_uv_tools_dir()
    root.mkdir(parents=True, exist_ok=True)
    lock = root / UV_TOOLS_LOCK_NAME
    flags = os.O_RDWR | getattr(os, "O_BINARY", 0)
    created = False
    try:
        descriptor = os.open(lock, flags | os.O_CREAT | os.O_EXCL, 0o600)
        created = True
    except FileExistsError:
        descriptor = os.open(lock, flags)
    try:
        stream = os.fdopen(descriptor, "r+b", closefd=True)
    except (Exception, KeyboardInterrupt, SystemExit):
        os.close(descriptor)
        raise
    deadline = time.monotonic() + 60.0
    locked = False
    try:
        while True:
            try:
                if os.name == "nt":
                    import msvcrt

                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                locked = True
                break
            except (OSError, BlockingIOError):
                if time.monotonic() >= deadline:
                    stream.close()
                    raise RuntimeError(f"uv tools directory is locked: {root}") from None
                time.sleep(UV_TOOL_INSTALL_RETRY_SLEEP_S)
        if created:
            stream.seek(0)
            stream.write(b'chaos-engine-uv-tools-lock-v1\n')
            stream.truncate()
            stream.flush()
        yield root
    finally:
        try:
            if locked:
                if os.name == "nt":
                    stream.seek(0)
                    msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
        finally:
            stream.close()


def _uv_tool_race_error(error: BaseException) -> bool:
    """True when uv failed removing a tool env during a concurrent install."""
    blob = f"{error}".casefold()
    if hasattr(error, "stderr"):
        blob += f" {getattr(error, 'stderr', '')}".casefold()
    if hasattr(error, "full_output"):
        blob += f" {getattr(error, 'full_output', '')}".casefold()
    return "directory not empty" in blob or "failed to remove" in blob


def is_uv_tool_install_command(command: list[str]) -> bool:
    """True for ``… uv tool install …`` argv (account or project runtime)."""
    lowered = [str(part).casefold() for part in command]
    for index in range(len(lowered) - 2):
        if lowered[index].endswith("uv") or lowered[index].endswith("uv.exe"):
            if lowered[index + 1] == "tool" and lowered[index + 2] == "install":
                return True
    return False


def run_uv_tool_install_with_lock(
    command: list[str],
    project: Path,
    *,
    runner=subprocess.run,
    run_command=None,
) -> subprocess.CompletedProcess[str]:
    """Serialize ``uv tool install`` on the shared tools dir; retry remove races."""
    execute = run_command or _run_account_command
    last_error: BaseException | None = None
    is_mempalace = any("mempalace" in str(arg) for arg in command)
    prev_constraint = os.environ.get("UV_CONSTRAINT")
    constraint_file: Path | None = None
    if is_mempalace and not prev_constraint:
        import tempfile

        fd, raw_path = tempfile.mkstemp(prefix="ce-mempalace-constraint-", suffix=".txt")
        os.close(fd)
        constraint_file = Path(raw_path)
        constraint_file.write_text("tokenizers<1.0\n", encoding="utf-8")
        os.environ["UV_CONSTRAINT"] = str(constraint_file)
    try:
        with uv_tools_dir_lock():
            for attempt in range(1, UV_TOOL_INSTALL_ATTEMPTS + 1):
                try:
                    return execute(command, project, runner=runner)
                except Exception as error:  # noqa: BLE001 - bounded retry on known race only
                    last_error = error
                    if attempt >= UV_TOOL_INSTALL_ATTEMPTS or not _uv_tool_race_error(error):
                        raise
                    time.sleep(UV_TOOL_INSTALL_RETRY_SLEEP_S * attempt)
    finally:
        if constraint_file is not None:
            if prev_constraint is None:
                os.environ.pop("UV_CONSTRAINT", None)
            else:
                os.environ["UV_CONSTRAINT"] = prev_constraint
            constraint_file.unlink(missing_ok=True)
    assert last_error is not None
    raise last_error

BUILD_MARKER_MAGIC = "chaos-engine-dependencies-build-v1\n"
BUILD_MARKER_OWNED_SUFFIX = ".owned"
POINTER_NAME = ".chaos-engine-runtime-current.json"
POINTER_REMOVING_NAME = f"{POINTER_NAME}.removing"
POINTER_SCHEMA = 1
GENERATIONS_NAME = ".chaos-engine-runtime-generations"
TRANSACTIONS_NAME = ".chaos-engine-runtime-transactions"
MAX_CONTROL_BYTES = 4 * 1024 * 1024
# Pinned uv 0.11.29 + Graphify/MemPalace ownership is ~6.74 MiB compact.
MAX_RECEIPT_BYTES = 8 * 1024 * 1024
MAX_EXECUTABLE_BYTES = 256 * 1024 * 1024
MAX_RUNTIME_ARCHIVE_BYTES = 256 * 1024 * 1024
MAX_RUNTIME_EXPANDED_BYTES = 1024 * 1024 * 1024
HEX_ID = re.compile(r"[0-9a-f]{32}")
HEX_DIGEST = re.compile(r"[0-9a-f]{64}")
REQUIRED_DISPATCHES = {
    "uv",
    "mempalace",
    "mempalace-mcp",
    "graphify",
    "memory",
    "memory-mcp",
}
def _specification_path() -> Path:
    """dependencies.json at the harness root.

    A ``runtime/`` module sits one level under that root. A flat copy sits
    beside the file, which is how older overlays and some fixtures load it.
    """
    here = Path(__file__).resolve()
    if str(here.parents[1] if here.parent.name == "runtime" else here.parents[2]) not in sys.path:
        root = here.parents[1] if here.parent.name == "runtime" else here.parents[2]
        sys.path.insert(0, str(root))
    from runtime.repo_layout import find_manifest

    return find_manifest(here, "dependencies.json")


def _load_schema3_tools() -> dict[str, dict[str, object]]:
    """Load the schema v3 tool contract from the dependency file beside this module."""
    path = _specification_path()
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError as error:
        cli = python_cli()
        raise ValueError(
            "ChaosEngine dependency specification is missing "
            "(wiped or incomplete `.chaos-engine` runtime). fix-next: run the "
            "ChaosEngine install one-liner from INSTALL.md, then "
            f"`{cli} .chaos-engine/install.py doctor --project .`"
        ) from error
    document = json.loads(raw)
    tools = document.get("tools")
    if not isinstance(tools, dict):
        raise ValueError("tool dependency specification is invalid")
    loaded: dict[str, dict[str, object]] = {}
    for name, record in tools.items():
        if not isinstance(name, str) or not isinstance(record, dict):
            raise ValueError("tool dependency specification is invalid")
        loaded[name] = {
            key: list(value) if isinstance(value, list) else value
            for key, value in record.items()
        }
    return loaded


SCHEMA3_TOOLS = _load_schema3_tools()
PINNED_MEMPALACE_PACKAGE = str(SCHEMA3_TOOLS["mempalace"]["package"])
PINNED_MEMPALACE_WITH = tuple(SCHEMA3_TOOLS["mempalace"]["with"])
# Opt-in CLIs are never provisioned. A missing binary must not block account setup.
OPTIONAL_ACCOUNT_DEPENDENCIES: frozenset[str] = frozenset()
WINDOWS_UV_JUNCTION_TAG = 0xA0000003
WINDOWS_UV_ALIAS = re.compile(
    r"uv-python/cpython-(?P<version>3\.\d+)-windows-(?P<arch>x86_64|aarch64)-none"
)
CANDIDATE_TRUST_BOUNDARY = (
    "A same-user trusted subprocess has ambient write authority and this stdlib "
    "controller cannot sandbox it. Held handles and no-follow operations contain "
    "concurrent path substitution by other actors; command output remains untrusted."
)
PYTHON_DISPATCH = (
    "import importlib.metadata as m,sys;"
    "e=next(e for e in m.distribution(sys.argv[1]).entry_points "
    "if e.group=='console_scripts' and e.name==sys.argv[2]);"
    "sys.argv=[sys.argv[2],*sys.argv[3:]];raise SystemExit(e.load()())"
)
SUPPORTED_PLATFORMS = (
    "windows-x64", "windows-arm64", "linux-x64", "linux-arm64",
    "macos-x64", "macos-arm64",
)
ACCOUNT_RECEIPT_SCHEMA = 2
ACCOUNT_RECEIPT_NAME = ".chaos-engine-dependencies.json"
DEPENDENCY_ACTIONS = frozenset({"reused", "installed", "upgraded", "repaired", "blocked"})
ACCOUNT_COMMAND_TIMEOUT_SECONDS = 900
# A fresh repository mine can embed tens of thousands of drawers on CPU, far past
# the synchronous budget, so install hands it to a detached incremental runner.
MEMPALACE_MINE_MODE_ENV = "CHAOS_ENGINE_MEMPALACE_MINE"
# Installer-owned paths the project palace must never mine (#6540). Mining the
# installed harness copies cost ~150 s per install and crowded retrieval.
HOST_EXCLUDE_PREFIXES = (
    ".agents/",
    ".claude/",
    ".codex/",
    ".cursor/",
    ".gemini/",
    ".github/hooks/",
    ".grok/",
    ".opencode/",
    "plugins/",
)
MEMPALACE_OWNED_EXCLUDES = (
    "mempalace.yaml",
    ".memory/**",
    "graphify-out/**",
    ".chaos-engine/**",
    ".chaos-engine-runtime/**",
    ".chaos-engine-state/**",
    ".chaos-engine.backup/**",
    ".chaos-engine.backup.*/**",
    ".chaos-engine-*.json",
    ".chaos-engine.*",
    "plugins/chaos-engine/**",
    "plugins/caveman/**",
    "plugins/ponytail/**",
    "plugins/icm-architect/**",
    "**/skills/chaos-engine/**",
    ".claude/agents/chaos-engine-*",
    ".codex/agents/chaos-engine-*",
    # #7314: rollback journals and generated minified/embedded bundles are
    # huge single files that dominate mining time and carry no project knowledge.
    ".chaos-engine-account-rollback/**",
    "**/*.min.js",
    "**/*.min.css",
    "**/*.bundle.js",
    "**/*-embedded.html",
)
MEMPALACE_INDEX_SUBCOMMAND = "mempalace-index"
# Full re-index only on: no index, unreadable index, schema or embedder change,
# or an explicit request (CHAOS_ENGINE_MEMPALACE_FULL=1). Otherwise MemPalace
# mines incrementally (it skips files whose mtime is already recorded).
MEMPALACE_FULL_ENV = "CHAOS_ENGINE_MEMPALACE_FULL"
MEMPALACE_INDEX_SCHEMA = 1
# Beside (never inside) the palace: doctor quarantines unknown palace files.
MEMPALACE_INDEX_META_NAME = "mempalace-index-meta.json"
_LAST_MINE_EMBEDDER: dict[str, str] = {}
MEMPALACE_NESTED_MARKER = "  # chaos-engine: nested repositories (managed)"
MEMPALACE_INDEX_STATUS_NAME = "mempalace-index.json"
MEMPALACE_INDEX_LOG_NAME = "mempalace-index.log"
TRANSIENT_MEMPALACE_TLS_EOF = "[SSL: UNEXPECTED_EOF_WHILE_READING]"
_UNSTABLE_VERSION = re.compile(
    r"(?:alpha|beta|rc|pre|preview|dev|snapshot|nightly)", re.IGNORECASE
)
_SECRET_KEY = re.compile(
    r"authorization|credential|password|private.?key|secret|token|api.?key",
    re.IGNORECASE,
)


def version_key(value: str) -> tuple[int, ...]:
    """Return a comparable stable numeric version without accepting prereleases."""
    normalized = value.strip().lstrip("v")
    if not normalized or _UNSTABLE_VERSION.search(normalized):
        raise ValueError(f"dependency version is not stable: {value}")
    release = normalized.split("+", 1)[0]
    parts = re.findall(r"\d+", release)
    if not parts:
        raise ValueError(f"dependency version is invalid: {value}")
    return tuple(int(part) for part in parts)


def version_at_least(actual: str | int, minimum: str | int) -> bool:
    """True when actual is higher than or equal to the supported minimum floor."""
    if isinstance(actual, int) and isinstance(minimum, int):
        return actual >= minimum
    return version_key(str(actual)) >= version_key(str(minimum))


def _within_maximum_series(key: tuple[int, ...], maximum_series: str | None) -> bool:
    """True when ``key`` is not newer than a major.minor series such as ``3.14``."""
    if not maximum_series:
        return True
    series = version_key(maximum_series)
    prefix = key[:len(series)]
    if len(prefix) < len(series):
        prefix = prefix + (0,) * (len(series) - len(prefix))
    return prefix <= series


def latest_compatible_stable(
    candidates: list[dict[str, object]], *, minimum: str, maximum_series: str | None = None
) -> str:
    """Select newest non-yanked stable candidate satisfying the minimum version."""
    minimum_key = version_key(minimum)
    accepted: list[tuple[tuple[int, ...], str]] = []
    for candidate in candidates:
        value = candidate.get("version")
        if not isinstance(value, str) or candidate.get("yanked") is True:
            continue
        try:
            key = version_key(value)
        except ValueError:
            continue
        if key >= minimum_key and _within_maximum_series(key, maximum_series):
            accepted.append((key, value.lstrip("v")))
    if not accepted:
        raise ValueError("no compatible stable dependency version is available")
    return max(accepted)[1]


def dependency_action(
    *,
    installed_version: str | None,
    resolved_version: str | None,
    healthy: bool,
    latest_version_verified: bool,
) -> str:
    """Classify one dependency; a healthy install survives an unreachable stable channel."""
    if installed_version is None:
        return "installed" if latest_version_verified and resolved_version else "blocked"
    if not healthy:
        return "repaired" if latest_version_verified and resolved_version else "blocked"
    if not latest_version_verified or resolved_version is None:
        # Registry unreachable: keep the healthy install; doctor warns (unverified).
        return "reused"
    return (
        "reused"
        if installed_version.lstrip("v") == resolved_version.lstrip("v")
        else "upgraded"
    )


def graphify_import_action(
    action: str,
    *,
    installed_version: str | None,
    resolved_version: str | None,
    extra_import_ok: bool | None,
) -> str:
    """A reused graphify install is a repair when anyio did not import.

    ``graphify --version`` can succeed without importing the query extra.
    An unverified registry (no resolved version) stays reused. A verified
    resolved version repairs even when the installed string is missing or
    formatted differently from the registry version.
    """
    del installed_version
    verified = isinstance(resolved_version, str) and bool(resolved_version.strip())
    if action == "reused" and extra_import_ok is False and verified:
        return "repaired"
    return action


def apply_graphify_extra_repair(actions: dict[str, dict[str, object]]) -> None:
    """Reinstall graphify/mempalace when an extra import failed, even if the registry is down.

    ``graphify_import_action`` keeps that unverified row reused. The installer
    still has to put the pinned extras back before verification.
    """
    for name in ("graphify", "mempalace"):
        record = actions.get(name)
        if not isinstance(record, dict):
            continue
        if record.get("healthy") is not True or record.get("extraImport") is not False:
            continue
        if record.get("action") != "reused":
            continue
        record["action"] = "repaired"


def _user_path_publish_enabled() -> bool:
    """Publish during a real install. Unit tests opt in with CHAOS_ENGINE_USER_PATHS=1.

    pytest-xdist workers do not keep ``pytest`` in ``sys.argv``. The worker
    environment is the signal, so a test cannot write the developer's
    ``user.properties``.
    """
    flag = os.environ.get("CHAOS_ENGINE_USER_PATHS", "").strip().casefold()
    if flag in {"0", "false", "no", "off"}:
        return False
    argv = " ".join(sys.argv)
    under_test = any(token in argv for token in ("unittest", "pytest", "tests/scripts"))
    if os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("PYTEST_XDIST_WORKER"):
        under_test = True
    if under_test:
        return flag in {"1", "true", "yes", "on"}
    return True


def user_data_dir() -> Path:
    """Per-user ChaosEngine directory. Not the project checkout and not a secret store."""
    from runtime.user_paths import data_dir

    return data_dir()


def account_runtime_root(kind: str) -> Path:
    """Portable Java or Node tree for this user. Installing it does not need admin rights."""
    if kind not in {"java", "node"}:
        raise ValueError(f"unknown account runtime: {kind}")
    return user_data_dir() / kind


def account_runtime_roots(kind: str) -> list[Path]:
    """New user-data root, then the older Linux ``~/.local/share`` tree."""
    roots = [account_runtime_root(kind)]
    legacy = _user_home() / ".local" / "share" / "chaos-engine" / kind
    if legacy != roots[0]:
        roots.append(legacy)
    return roots


def load_greenlit_commands() -> dict[str, str]:
    """Paths the installer recorded. ``name.version`` lines are not commands."""
    path = user_data_dir() / "user.properties"
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return {}
    commands: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if (
            not key
            or not value
            or key.endswith(".version")
            or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", key) is None
        ):
            continue
        commands[key] = value
    return commands


def greenlit_version(name: str) -> str | None:
    """Version the installer greenlit. Callers that launch a tool do not compare it."""
    path = user_data_dir() / "user.properties"
    prefix = f"{name}.version="
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    for raw in lines:
        line = raw.strip()
        if line.startswith(prefix):
            version = line[len(prefix):].strip()
            return version or None
    return None


def usable_executable(path: str) -> str | None:
    """A regular file the current OS can launch. A directory or a missing path is not."""
    try:
        candidate = Path(path)
        if not candidate.is_file():
            return None
        if os.name != "nt" and not os.access(candidate, os.X_OK):
            return None
    except OSError:
        return None
    return str(candidate)


def resolve_greenlit_command(name: str) -> str | None:
    """Absolute path from the installer record. No version comparison."""
    recorded = load_greenlit_commands().get(name)
    if not recorded:
        return None
    return usable_executable(recorded)


def tool_argv(executable: str, args: list[str]) -> list[str]:
    """Launch ``executable`` without a shell. Windows ``.cmd`` stubs need ``cmd /c``."""
    if os.name == "nt" and executable.lower().endswith((".cmd", ".bat")):
        return ["cmd", "/c", executable, *args]
    return [executable, *args]


def _prints_python3(executable: str, runner, prefix: tuple[str, ...]) -> bool:
    try:
        result = runner(
            [executable, *prefix, "--version"],
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
    except (OSError, TypeError, subprocess.SubprocessError):
        return False
    output = f"{getattr(result, 'stdout', '') or ''}\n{getattr(result, 'stderr', '') or ''}"
    return "Python 3" in output


def _python3_from_python(which, search_path: str, runner) -> str | None:
    """Use ``python`` or the ``py -3`` launcher when ``python3`` is not a command."""
    for command, prefix in (
        ("python", ()),
        ("python.exe", ()),
        ("py", ("-3",)),
        ("py.exe", ("-3",)),
    ):
        found = which(command, path=search_path)
        if isinstance(found, str) and found.strip() and _prints_python3(found, runner, prefix):
            return found
    return None


def _which_account_command(command: str, *, which, search_path: str, runner) -> str | None:
    found = which(command, path=search_path)
    if found or command != "python3":
        return found
    return _python3_from_python(which, search_path, runner)


def _probe_path(executable_path: str):
    """Pure path for a probe file name.

    ``pathlib.Path`` on Python 3.11 follows ``os.name`` and refuses to construct
    ``WindowsPath`` on POSIX. The ``.cmd`` probe sets ``os.name`` to ``nt`` there.
    """
    if os.name == "nt":
        return PureWindowsPath(executable_path)
    return PurePosixPath(executable_path)


def _shim_arguments(target: Path | PurePosixPath | PureWindowsPath) -> tuple[str, ...]:
    """The Windows ``py`` launcher selects Python 3 only with ``-3``."""
    if target.name.lower() in {"py", "py.exe"}:
        return ("-3",)
    return ()


def _write_python3_shim(directory: Path, target: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    arguments = _shim_arguments(target)
    extra = " ".join(arguments)
    tail = f"{extra} %*".strip()
    cmd = directory / "python3.cmd"
    cmd.write_text(f'@echo off\r\n"{target}" {tail}\r\n', encoding="utf-8")
    if os.name == "nt":
        return cmd
    shim = directory / "python3"
    if shim.exists() or shim.is_symlink():
        shim.unlink()
    if arguments:
        shim.write_text(
            f'#!/bin/sh\nexec "{target}" {" ".join(arguments)} "$@"\n',
            encoding="utf-8",
        )
        shim.chmod(0o755)
        return shim
    shim.symlink_to(target)
    return shim


def _write_memory_shim(
    directory: Path, target: Path, *, node: Path | None = None
) -> Path:
    """Publish a user-facing ``memory`` shim in ``directory`` for clean-PATH shells."""
    directory.mkdir(parents=True, exist_ok=True)
    try:
        resolved = target.resolve()
    except (OSError, RuntimeError):
        resolved = Path(target)
    cmd = directory / "memory.cmd"
    javascript = resolved.suffix.lower() == ".js" and node is not None
    try:
        cmd_is_target = (cmd.exists() or cmd.is_symlink()) and cmd.resolve() == resolved
    except (OSError, RuntimeError):
        cmd_is_target = False
    if not cmd_is_target:
        if javascript:
            cmd.write_text(f'@echo off\r\n"{node}" "{resolved}" %*\r\n', encoding="utf-8")
        else:
            cmd.write_text(f'@echo off\r\n"{resolved}" %*\r\n', encoding="utf-8")
    if os.name == "nt":
        return cmd
    shim = directory / "memory"
    if javascript:
        script = f'#!/bin/sh\nexec "{node}" "{resolved}" "$@"\n'
        try:
            current = (
                shim.read_text(encoding="utf-8")
                if shim.is_file() and not shim.is_symlink()
                else None
            )
        except OSError:
            current = None
        if current != script:
            if shim.exists() or shim.is_symlink():
                shim.unlink()
            shim.write_text(script, encoding="utf-8")
            shim.chmod(0o755)
        return shim
    try:
        if (shim.exists() or shim.is_symlink()) and shim.resolve() == resolved:
            return shim
    except (OSError, RuntimeError):
        pass
    if shim.exists() or shim.is_symlink():
        shim.unlink()
    shim.symlink_to(resolved)
    return shim


def _prepend_process_path(directories: list[str]) -> None:
    current = os.environ.get("PATH", "")
    parts = [part for part in current.split(os.pathsep) if part]
    for directory in reversed(directories):
        if directory not in parts:
            parts.insert(0, directory)
    os.environ["PATH"] = os.pathsep.join(parts)


def _persist_windows_user_path(directories: list[str]) -> None:
    """Prepend tool directories to the user PATH. The process PATH is not copied in."""
    if os.name != "nt":
        return
    try:
        import winreg
    except ImportError:
        return
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_READ | winreg.KEY_SET_VALUE
        ) as key:
            try:
                current, _kind = winreg.QueryValueEx(key, "Path")
            except FileNotFoundError:
                current = ""
            existing = [part for part in str(current).split(os.pathsep) if part]
            prepend = [directory for directory in directories if directory not in existing]
            if not prepend:
                return
            winreg.SetValueEx(
                key, "Path", 0, winreg.REG_EXPAND_SZ, os.pathsep.join([*prepend, *existing])
            )
    except OSError:
        return


def publish_user_tool_paths(
    commands: dict[str, str], versions: dict[str, str] | None = None
) -> Path | None:
    """Record the paths and versions the installer greenlit.

    Writes ``user.properties`` under the ChaosEngine user directory. A later
    hook reads the path and does not compare the version. On Windows the user
    PATH gains the shim directory. A unit test does not write unless
    ``CHAOS_ENGINE_USER_PATHS=1``.
    """
    if not _user_path_publish_enabled():
        return None
    root = user_data_dir()
    root.mkdir(parents=True, exist_ok=True)
    bindir = root / "bin"
    # The install receipt keeps the discovered executables. The shim is only
    # the user-facing python3 command and must not add keys to that receipt.
    recorded = {
        name: value for name, value in commands.items() if isinstance(value, str) and value
    }
    python_path = recorded.get("python") or recorded.get("python3")
    python3 = recorded.get("python3")
    if python_path and python3 and Path(python3).name.lower() not in {"python3", "python3.exe", "python3.cmd"}:
        shim = _write_python3_shim(bindir, Path(python3))
        recorded["python3"] = str(shim)
        recorded.setdefault("python", python_path)
    elif python_path and not python3:
        shim = _write_python3_shim(bindir, Path(python_path))
        recorded["python3"] = str(shim)
        recorded.setdefault("python", python_path)
    memory_path = recorded.get("memory")
    if memory_path:
        node_value = recorded.get("node") or shutil.which("node")
        node_path = Path(node_value) if node_value else None
        _write_memory_shim(bindir, Path(memory_path), node=node_path)
    recorded = dict(sorted(recorded.items()))
    destination = root / "user.properties"
    lines: list[str] = []
    for name, value in recorded.items():
        lines.append(f"{name}={value}\n")
        version = (versions or {}).get(name)
        if isinstance(version, str) and version.strip():
            lines.append(f"{name}.version={version.strip()}\n")
    destination.write_text("".join(lines), encoding="utf-8")
    if bindir.is_dir() and any(bindir.iterdir()):
        _prepend_process_path([str(bindir)])
        _persist_windows_user_path([str(bindir)])
    return destination


def discover_executables(names: list[str], *, which=shutil.which) -> dict[str, dict[str, str]]:
    """Resolve every required sibling independently from the invoking user's PATH."""
    result: dict[str, dict[str, str]] = {}
    for name in names:
        selected = which(name)
        if not selected:
            result[name] = {"status": "missing"}
            continue
        path = Path(selected).expanduser()
        try:
            resolved = path.resolve(strict=True)
        except OSError:
            result[name] = {"status": "invalid"}
            continue
        if any(part.startswith(".chaos-engine-runtime") for part in resolved.parts):
            result[name] = {"status": "invalid"}
            continue
        executable_ok = resolved.is_file() and (
            os.name == "nt" or os.access(resolved, os.X_OK)
        )
        result[name] = (
            {"status": "healthy", "executable": str(resolved)}
            if executable_ok
            else {"status": "invalid"}
        )
    return result


def sanitize_receipt(value: object, *, home: Path | None = None) -> object:
    """Remove credential-shaped fields and replace the account home prefix."""
    lexical_home = home or _user_home()
    account_homes = tuple(dict.fromkeys((
        str(lexical_home),
        str(lexical_home.resolve()),
    )))
    if isinstance(value, dict):
        return {
            str(key): sanitize_receipt(item, home=lexical_home)
            for key, item in value.items()
            if not _SECRET_KEY.search(str(key))
        }
    if isinstance(value, list):
        return [sanitize_receipt(item, home=lexical_home) for item in value]
    if isinstance(value, tuple):
        return [sanitize_receipt(item, home=lexical_home) for item in value]
    if isinstance(value, str):
        rendered = value
        for account_home in account_homes:
            rendered = rendered.replace(account_home, "<home>")
            rendered = rendered.replace(account_home.replace("\\", "/"), "<home>")
        return rendered
    if value is None or type(value) in {bool, int, float}:
        return value
    return type(value).__name__



_CE_UV_TOOL_SHIMS = (
    # launcher name → uv tools package directory name
    ("mempalace", "mempalace"),
    ("mempalace-mcp", "mempalace"),
    ("graphify", "graphifyy"),
)


def dangling_ce_uv_tool_shims(
    *,
    bin_dir: Path | None = None,
    tools_root: Path | None = None,
) -> list[str]:
    """Return CE-owned ~/.local/bin uv shim names whose tool tree target is missing (#7557).

    Only ChaosEngine `uv tool install` launchers are considered. Foreign binaries
    in the same bin dir are ignored. Never deletes paths (delete_guard).
    """
    root = bin_dir if bin_dir is not None else _user_home() / ".local/bin"
    tools = tools_root if tools_root is not None else _user_home() / ".local/share/uv/tools"
    found: list[str] = []
    for name, package in _CE_UV_TOOL_SHIMS:
        shim = root / name
        try:
            if not shim.exists() and not shim.is_symlink():
                continue
            if shim.is_symlink():
                try:
                    target = shim.resolve(strict=True)
                    missing = False
                except (OSError, RuntimeError):
                    missing = True
                else:
                    missing = not target.is_file()
            else:
                # Rare non-link occupant with a CE launcher name: only treat as
                # stale when the uv tools package tree for that launcher is gone.
                expected = uv_tool_executable(tools, package, name)
                missing = not expected.is_file()
            if missing:
                found.append(name)
        except OSError:
            continue
    return found


def _python_series_at_least(version: str, major: int, minor: int) -> bool:
    match = re.match(r"v?(\d+)\.(\d+)", version.strip())
    if match is None:
        return False
    return (int(match.group(1)), int(match.group(2))) >= (major, minor)


def _mempalace_interpreter_pin(version: str, host: tuple[str, str]) -> str:
    """MemPalace on macOS x86_64 stays on CPython 3.13 when the pin is 3.14+.

    onnxruntime, which chromadb imports, publishes no cp314 wheel for that
    pair. No network call and no wheel probe: the platform pair is the decision.
    """
    system, machine = host[0], host[1]
    if system.casefold() != "darwin":
        return version
    if machine.casefold() not in {"x86_64", "i386"}:
        return version
    if not _python_series_at_least(version, 3, 14):
        return version
    return "3.13"


def account_tool_plan(
    project: Path,
    specification: dict[str, object],
    *,
    actions: dict[str, str],
    executables: dict[str, str],
    resolved_versions: dict[str, str | None] | None = None,
    platform_pair: tuple[str, str] | None = None,
    python_executable: str | None = None,
    python_preference: str | None = None,
    disabled_components: Collection[str] = (),
) -> dict[str, list[list[str]]]:
    """Render user-scope tool commands; project initialization is a separate phase."""
    del project
    validate_runtime_specification(specification)
    disabled = {
        str(name).strip().casefold()
        for name in disabled_components
        if str(name).strip()
    }
    actions = {
        name: action
        for name, action in actions.items()
        if name.casefold() not in disabled
    }
    host_platform = (
        platform_pair
        if platform_pair is not None
        else (sys.platform, platform.machine())
    )
    uv = executables["uv"]
    npm = executables["npm"]

    def resolved_package(name: str, package: str, separator: str) -> str:
        version = (resolved_versions or {}).get(name)
        if not version or name == "mempalace":
            return package
        return f"{package.rsplit(separator, 1)[0]}{separator}{version}"

    def uv_commands(
        name: str, package: str, extra: tuple[str, ...] = ()
    ) -> list[list[str]]:
        action = actions.get(name)
        options = [item for dependency in extra for item in ("--with", dependency)]
        if action in {"installed", "upgraded", "repaired"}:
            # Always --force: action "installed" still hits leftover ~/.local/bin
            # uv shims after a tools wipe (mempalace/graphify; #7557).
            force = ["--force"]
            python_pin: list[str] = []
            if name in {"mempalace", "graphify"}:
                python_version = (resolved_versions or {}).get("python")
                if not isinstance(python_version, str) or not python_version.strip():
                    python_version = _pinned_runtime_version(specification, "python")
                if not isinstance(python_version, str) or not python_version.strip():
                    raise ValueError("account tool install requires the resolved Python version")
                # Pin the interpreter. An unpinned install follows the newest CPython ABI,
                # and chromadb/onnxruntime have no wheel for that ABI (#6780).
                # macOS x86_64 has no cp314 onnxruntime wheel, so MemPalace uses 3.13 (#196).
                pinned = python_version.strip()
                if name == "mempalace":
                    pinned = _mempalace_interpreter_pin(pinned, host_platform)
                if python_executable:
                    python_pin = ["--python", python_executable]
                else:
                    python_pin = ["--python", pinned]
                if python_preference:
                    python_pin.extend(["--python-preference", python_preference])
            return [[
                uv, "tool", "install", *force, *python_pin, *options,
                resolved_package(name, package, "=="),
            ]]
        return []

    def npm_commands(name: str, package: str) -> list[list[str]]:
        return (
            [[npm, "install", "-g", resolved_package(name, package, "@")]]
            if actions.get(name) in {"installed", "upgraded", "repaired"}
            else []
        )

    return {
        "mempalace": uv_commands(
            "mempalace", str(specification["tools"]["mempalace"]["package"]),
            tuple(specification["tools"]["mempalace"].get("with", [])),
        ),
        "graphify": uv_commands(
            "graphify", str(specification["tools"]["graphify"]["package"]),
            tuple(specification["tools"]["graphify"].get("with", [])),
        ),
        "memory": npm_commands(
            "memory", str(specification["tools"]["memory"]["package"])
        ),
        "context7": npm_commands("context7", "ctx7@latest"),
    }


def resolve_account_launcher(
    command: str, *, which=shutil.which, search_path: str | None = None
) -> str:
    """Resolve one CreateProcess-safe launcher (Windows PATHEXT / pwsh→powershell) (#5629)."""
    if not command:
        raise ValueError("dependency launcher is empty")
    # Absolute or explicit path forms: pass through so mocked/account receipt
    # paths are not re-resolved (and missing fixtures stay FileNotFound at exec).
    if (
        os.path.isabs(command)
        or "/" in command
        or "\\" in command
        or (os.name == "nt" and len(command) >= 3 and command[1:3] in {":\\", ":/"})
    ):
        return command
    kwargs = {}
    if search_path is not None:
        kwargs["path"] = search_path
    if os.name == "nt" and command.casefold() in {"pwsh", "powershell"}:
        for candidate in ("pwsh", "powershell", "pwsh.exe", "powershell.exe"):
            selected = which(candidate, **kwargs)
            if selected:
                return selected
        raise FileNotFoundError("pwsh")
    selected = which(command, **kwargs)
    if selected:
        return selected
    if os.name == "nt":
        for suffix in (".exe", ".cmd", ".bat", ".com"):
            selected = which(f"{command}{suffix}", **kwargs)
            if selected:
                return selected
    raise FileNotFoundError(command)


def missing_executable_diagnostic(command: str | Path, error: BaseException | None = None) -> str:
    """CE diagnostic naming the missing executable + fix-next for WinError 2 / ENOENT."""
    name = Path(str(command)).name or str(command)
    winerror = getattr(error, "winerror", None) if error is not None else None
    errno_value = getattr(error, "errno", None) if error is not None else None
    suffix = ""
    if winerror == 2 or errno_value == errno.ENOENT or isinstance(error, FileNotFoundError):
        suffix = " (system could not find the executable)"
    return (
        f"dependency launcher not found: {name}{suffix}. "
        f"fix-next: install `{name}` on PATH "
        f"(Windows: ensure `.exe`/`.cmd` or the `py`/`powershell` launcher is available), "
        f"then rerun the ChaosEngine install one-liner"
    )


def prerequisite_command_plan(
    system: str, provider: str, actions: dict[str, str], *, node_major: int = 22,
    node_version: str | None = None, python_version: str = "3.14.0",
    uv_version: str = "0.12.0", which=shutil.which,
) -> dict[str, list[list[str]]]:
    """Render dry platform prerequisite commands with tightly scoped elevation."""
    wanted = lambda name: actions.get(name) in {"installed", "upgraded", "repaired"}
    plan: dict[str, list[list[str]]] = {"uv": [], "python": [], "node": [], "java": []}
    if wanted("uv"):
        if system == "windows":
            shell = None
            for candidate in ("pwsh", "powershell", "pwsh.exe", "powershell.exe"):
                shell = which(candidate)
                if shell:
                    break
            shell = shell or "powershell"
            plan["uv"] = [[
                shell, "-NoProfile", "-ExecutionPolicy", "ByPass", "-c",
                f"$ErrorActionPreference='Stop'; $env:UV_INSTALL_DIR=Join-Path $HOME '.local/bin'; $env:UV_NO_MODIFY_PATH='1'; irm https://github.com/astral-sh/uv/releases/download/{uv_version}/uv-installer.ps1 | iex",
            ]]
        else:
            plan["uv"] = [["bash", "-o", "pipefail", "-c", f"curl -fsSL https://github.com/astral-sh/uv/releases/download/{uv_version}/uv-installer.sh | env UV_INSTALL_DIR=\"$HOME/.local/bin\" UV_NO_MODIFY_PATH=1 sh"]]
    if wanted("python"):
        plan["python"] = [["uv", "python", "install", python_version, "--no-progress"]]
    return plan



UV_PYTHON_VERSION = re.compile(r"(\d+)\.(\d+)\.(\d+)")


def _uv_python_listing(
    uv_command: str, project: Path, series: str | None, *, runner=subprocess.run
) -> list[object] | None:
    """Ask uv which CPython builds it can download; ``None`` when uv cannot be asked."""
    command = [uv_command, "python", "list", "--only-downloads", "--all-versions", "--output-format", "json"]
    try:
        result = _run_account_command(
            command + ([series] if series else []), project, runner=runner, timeout=120,
        )
        entries = json.loads(result.stdout or "[]")
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
        return None
    return entries if isinstance(entries, list) else None


def _eligible_uv_python(entries: list[object], requested: str, minimum: str) -> str | None:
    """Newest stable default CPython in ``entries`` within the minimum and the request."""
    candidates = {
        str(entry.get("version"))
        for entry in entries
        if isinstance(entry, dict)
        and entry.get("implementation") == "cpython"
        and entry.get("variant", "default") == "default"
        and UV_PYTHON_VERSION.fullmatch(str(entry.get("version")))
    }
    eligible = [
        version for version in candidates
        if version_key(version) <= version_key(requested) and version_at_least(version, minimum)
    ]
    return max(eligible, key=version_key) if eligible else None


def uv_downloadable_python(
    uv_command: str, requested: str, minimum: str, project: Path, *, runner=subprocess.run
) -> str | None:
    """#6325: newest CPython uv can download, never newer than the stable channel.

    python.org can publish a patch (for example 3.14.8) days before uv's
    download metadata knows it, and ``uv python install 3.14.8`` then fails.
    A whole new minor can lag the same way: uv may list only a release
    candidate for it, so the search widens to the older minors that still
    satisfy the minimum. Returns ``None`` when uv cannot be asked, so callers
    keep the request.
    """
    match = UV_PYTHON_VERSION.fullmatch(requested or "")
    if match is None:
        return None
    series = f"{match.group(1)}.{match.group(2)}"
    entries = _uv_python_listing(uv_command, project, series, runner=runner)
    if entries is None:
        return None
    found = _eligible_uv_python(entries, requested, minimum)
    if found is not None:
        return found
    wider = _uv_python_listing(uv_command, project, None, runner=runner)
    return _eligible_uv_python(wider, requested, minimum) if wider else None


def clamp_python_to_uv_downloads(
    record: dict[str, object], uv_command: str, project: Path, *, minimum: str,
    runner=subprocess.run,
) -> str:
    """#6325: lower a python.org-resolved request to what uv can download now."""
    action = str(record.get("action"))
    requested = str(record.get("resolvedVersion") or "")
    if action not in {"installed", "upgraded", "repaired"}:
        return action
    available = uv_downloadable_python(uv_command, requested, minimum, project, runner=runner)
    if available is None or version_key(available) >= version_key(requested):
        return action
    record["upstreamResolvedVersion"] = requested
    record["resolvedVersion"] = available
    record["downloadLag"] = f"python.org lists {requested}; uv downloads {available}"
    installed = record.get("installedVersion")
    if (
        record.get("healthy") is True
        and isinstance(installed, str)
        and installed.lstrip("v") == available
    ):
        record["action"] = "reused"
    return str(record["action"])



def plan_downloadable_python(
    record: dict[str, object], specification: dict[str, object], uv_command: str,
    project: Path, *, runner=subprocess.run,
) -> tuple[str, list[list[str]]]:
    """#6325: return the python action and its uv command after the download clamp."""
    contract = specification["dependencies"]["python"]  # type: ignore[index]
    action = clamp_python_to_uv_downloads(
        record, uv_command, project,
        minimum=str(contract.get("minimumVersion") or "0"),  # type: ignore[union-attr]
        runner=runner,
    )
    if action == "reused":
        return action, []
    version = str(record.get("resolvedVersion") or "")
    return action, [["uv", "python", "install", version, "--no-progress"]]


_GH_CLI_TOKEN: list[str | None] = []


def _github_api_token() -> str | None:
    """#6235: same order as bootstrap: GITHUB_TOKEN, GH_TOKEN, bounded `gh auth token`."""
    for key in ("GITHUB_TOKEN", "GH_TOKEN"):
        value = os.environ.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    if os.environ.get("CHAOS_ENGINE_GH_AUTH", "").strip().casefold() in {"0", "false", "no", "off"}:
        return None
    if not _GH_CLI_TOKEN:
        token = None
        executable = shutil.which("gh")
        if executable:
            try:
                completed = subprocess.run(  # nosec B603 - resolved gh binary, fixed argv.
                    [executable, "auth", "token", "--hostname", "github.com"],
                    stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=5, check=False,
                )
                value = (completed.stdout or "").strip()
                if completed.returncode == 0 and value and not any(c.isspace() for c in value):
                    token = value
            except (OSError, subprocess.SubprocessError, ValueError):
                token = None
        _GH_CLI_TOKEN.append(token)
    return _GH_CLI_TOKEN[0]


NETWORK_ATTEMPTS = 3
NETWORK_BACKOFF_SECONDS = 2.0


def _bootstrap_helpers():
    cached = getattr(_bootstrap_helpers, "module", None)
    if cached is not None:
        return cached
    import importlib.util

    here = Path(__file__).resolve()
    # Parts execute with __file__ set to harness/runtime/dependencies.py.
    if here.parent.name == "runtime" and here.parents[1].name == "harness":
        repo = here.parents[2]
        installer = repo / "installer" / "bootstrap.py"
        path = installer if installer.is_file() else repo / "bootstrap.py"
    else:
        path = here.parents[1] / "bootstrap.py"
    module = _ce_load_module("ce_dependency_bootstrap", path)
    _bootstrap_helpers.module = module  # type: ignore[attr-defined]
    return module


def _with_http_detail(error: urllib.error.HTTPError) -> urllib.error.HTTPError:
    error.msg = _bootstrap_helpers().http_error_detail(error)
    return error


def _retry_http_once(opener, target, *, timeout: float, sleeper, error: urllib.error.HTTPError):
    """Retry this request once when ``bootstrap.retry_delay`` would wait.

    That is a 403 with Retry-After, or a 429. A rate-limit 403/429 that names
    ``X-RateLimit-Reset`` and not Retry-After waits once, then fails.
    Returns None when the caller should keep its own decision.
    """
    headers = error.headers
    retry_after = None if headers is None else headers.get("Retry-After")
    reset = None if headers is None else headers.get("X-RateLimit-Reset")
    maybe_reset = error.code in {403, 429} and retry_after is None and reset not in (None, "")
    single = error.code == 429 or (error.code == 403 and retry_after is not None)
    if not maybe_reset and not single:
        return None
    helpers = _bootstrap_helpers()
    if maybe_reset:
        reset_delay = helpers.rate_limit_reset_delay(error)
        if reset_delay is not None:
            sleeper(reset_delay)
            raise _with_http_detail(error)
    if not single:
        return None
    delay = helpers.retry_delay(error, 0)
    if delay is None:
        return None
    sleeper(delay)
    try:
        return opener(target, timeout=timeout)
    except urllib.error.HTTPError as again:
        raise _with_http_detail(again) from again


def _open_with_retry(opener, target, *, timeout: float, sleeper=None):
    """Open one URL, retrying transient network failures so a single blip cannot fail setup."""
    sleeper = time.sleep if sleeper is None else sleeper
    last_error: OSError | None = None
    for attempt in range(NETWORK_ATTEMPTS):
        if attempt:
            sleeper(NETWORK_BACKOFF_SECONDS * attempt)
        try:
            return opener(target, timeout=timeout)
        except urllib.error.HTTPError as error:
            retried = _retry_http_once(
                opener, target, timeout=timeout, sleeper=sleeper, error=error
            )
            if retried is not None:
                return retried
            if error.code < 500 and error.code != 429:
                raise
            last_error = error
        except OSError as error:
            last_error = error
    assert last_error is not None
    raise last_error


def _read_json_url(url: str, *, opener=urllib.request.urlopen) -> object:
    headers = {"Accept": "application/json", "User-Agent": "ChaosEngine-installer"}
    github_token = _github_api_token() if url.startswith("https://api.github.com/") else None
    if github_token:
        headers["Authorization"] = f"Bearer {github_token}"
    request = urllib.request.Request(
        url,
        headers=headers,
    )
    with _open_with_retry(opener, request, timeout=30) as response:
        payload = response.read(MAX_CONTROL_BYTES + 1)
    if len(payload) > MAX_CONTROL_BYTES:
        raise ValueError("stable-channel response exceeds the size limit")
    return json.loads(payload)


def resolve_stable_version(
    name: str, contract: dict[str, object], *, opener=urllib.request.urlopen
) -> str:
    """Resolve one stable version from its official channel."""
    url = contract.get("stableChannel")
    minimum = contract.get("minimumVersion")
    if not isinstance(url, str) or not url.startswith("https://") or not isinstance(minimum, str):
        raise ValueError(f"dependency stable-channel contract is invalid: {name}")
    payload = _read_json_url(url, opener=opener)
    candidates: list[dict[str, object]] = []
    if name == "node":
        if not isinstance(payload, list):
            raise ValueError("Node stable-channel response is invalid")
        candidates = [
            {"version": item.get("version"), "yanked": False}
            for item in payload
            if isinstance(item, dict) and item.get("lts") not in (False, None, "")
        ]
    elif name == "python":
        if not isinstance(payload, list):
            raise ValueError("Python stable-channel response is invalid")
        for item in payload:
            release_name = item.get("name") if isinstance(item, dict) else None
            match = re.fullmatch(r"Python (3\.\d+\.\d+)", release_name or "")
            if match:
                candidates.append({
                    "version": match.group(1),
                    "yanked": bool(item.get("pre_release"))
                    or item.get("is_published") is not True,
                })
    elif name in {"mempalace", "graphify"}:
        releases = payload.get("releases") if isinstance(payload, dict) else None
        if not isinstance(releases, dict):
            raise ValueError(f"{name} stable-channel response is invalid")
        for version, files in releases.items():
            if not isinstance(version, str) or not isinstance(files, list) or not files:
                continue
            candidates.append({
                "version": version,
                "yanked": all(
                    isinstance(item, dict) and item.get("yanked") is True
                    for item in files
                ),
            })
    elif name in {"memory", "context7"}:
        version = payload.get("version") if isinstance(payload, dict) else None
        candidates = [{"version": version, "yanked": False}]
    elif name == "java":
        releases = payload.get("versions") if isinstance(payload, dict) else None
        if not isinstance(releases, list):
            raise ValueError("JDK stable-channel response is invalid")
        candidates = [
            {"version": match.group(0), "yanked": False}
            for item in releases
            if isinstance(item, dict)
            and item.get("major") == 25
            and (match := re.match(r"\d+\.\d+(?:\.\d+)+\+\d+", str(item.get("semver"))))
        ]
    else:
        tag = payload.get("tag_name") if isinstance(payload, dict) else None
        prerelease = payload.get("prerelease") if isinstance(payload, dict) else True
        draft = payload.get("draft") if isinstance(payload, dict) else True
        candidates = [{"version": tag, "yanked": bool(prerelease or draft)}]
    maximum = contract.get("maximumSeries")
    maximum_series = maximum if isinstance(maximum, str) and maximum else None
    return latest_compatible_stable(
        candidates, minimum=minimum, maximum_series=maximum_series
    )


def _version_from_output(output: str) -> str | None:
    if _UNSTABLE_VERSION.search(output):
        return None
    match = re.search(r"(?<!\d)(\d+(?:\.\d+){1,3}(?:[+._-]\d+)?)", output)
    return match.group(1).replace("_", ".") if match else None


def _cert_hint() -> str:
    """The macOS certificate command is only a fix on darwin."""
    if sys.platform == "darwin":
        return (
            " — on macOS python.org builds run "
            '"/Applications/Python 3.x/Install Certificates.command", or set SSL_CERT_FILE'
        )
    return " — set SSL_CERT_FILE to a CA bundle this Python trusts"


def _cert_verify_failed(error: BaseException) -> bool:
    current: object = error
    for _ in range(5):
        if not isinstance(current, BaseException):
            return False
        if isinstance(current, ssl.SSLCertVerificationError):
            return True
        if "CERTIFICATE_VERIFY_FAILED" in str(current):
            return True
        reason = getattr(current, "reason", None)
        if isinstance(reason, BaseException) and reason is not current:
            current = reason
            continue
        cause = getattr(current, "__cause__", None)
        if isinstance(cause, BaseException) and cause is not current:
            current = cause
            continue
        return False
    return False


def _failure_detail(error: BaseException) -> str:
    reason = getattr(error, "reason", None)
    if isinstance(reason, BaseException) and reason is not error:
        detail = str(reason).strip()
    elif isinstance(reason, str) and reason.strip():
        detail = reason.strip()
    else:
        detail = str(error).strip()
    name = type(error).__name__
    if not detail or detail == name:
        return name
    if detail.startswith(name):
        return detail
    return f"{name}: {detail}"


def _failure_text(error: BaseException) -> str:
    """Keep the verifier reason. Name the macOS certificate command only on darwin."""
    detail = _failure_detail(error)
    if not _cert_verify_failed(error):
        return detail
    if "certificate" not in detail.casefold():
        detail = "SSL certificate verification failed: " + detail
    return detail + _cert_hint()
