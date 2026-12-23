#!/usr/bin/env python3
# GENERATED-BUNDLE-OK: scripts/ci/build_bootstrap.py
"""Resolve and install the latest portable ChaosEngine from a GitHub branch."""

from __future__ import annotations

import argparse
import atexit
import base64
from collections import deque
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
import datetime as dt
import email.utils
import hashlib
import importlib.util
import io
import json
import os
import platform
import socket
import fnmatch
import re
import shlex
import secrets
import signal
import runpy
import shutil
import ssl
import subprocess  # nosec B404 - fixed `gh auth token` argv, never a shell.
import sys
import tarfile
import tempfile
import textwrap
import threading
import time
import traceback
import types
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path, PurePosixPath


def checkout_root() -> Path:
    """Repo root when this file lives in installer/; overlay root otherwise."""
    here = Path(__file__).resolve().parent
    if here.name == "installer":
        return here.parent
    return here


# packs/shaft/sync.py does ``import bootstrap``. Origin bootstrap now lives under
# installer/, so alias this module when it is already registered.
_this = sys.modules.get(__name__)
if _this is not None:
    sys.modules.setdefault("bootstrap", _this)


def installed_host_probes(project: Path) -> dict[str, dict]:
    """Grok trust and Codex hook state for the install card. Empty when core is absent."""
    path = runtime_module(project / ".chaos-engine", "hosts.py")
    if not path.is_file():
        return {}
    import importlib.util

    spec = importlib.util.spec_from_file_location("ce_install_host_probes", path)
    if spec is None or spec.loader is None:
        return {}
    module = importlib.util.module_from_spec(spec)
    _prev = sys.modules.get(spec.name)
    sys.modules[spec.name] = module
    try:
        try:
            spec.loader.exec_module(module)
        except BaseException:
            if _prev is None:
                sys.modules.pop(spec.name, None)
            else:
                sys.modules[spec.name] = _prev
            raise
    except (OSError, SyntaxError, ImportError):
        return {}
    probes: dict[str, dict] = {}
    try:
        grok = module.grok_runtime_status(project)
    except (OSError, RuntimeError, ValueError, TypeError):
        grok = None
    if isinstance(grok, dict) and grok.get("status") not in {None, "not-detected"}:
        probes["grok"] = grok
    texts: list[str] = []
    candidates = [project / ".codex" / "config.toml"]
    home = os.environ.get("CODEX_HOME")
    candidates.append((Path(home) if home else _bootstrap_home_dir() / ".codex") / "config.toml")
    for candidate in candidates:
        if not candidate.is_file():
            continue
        try:
            texts.append(candidate.read_text(encoding="utf-8"))
        except (OSError, UnicodeError):
            continue
    try:
        codex = module.codex_hook_status(project, config_texts=tuple(texts))
    except (OSError, RuntimeError, ValueError, TypeError):
        codex = None
    if isinstance(codex, dict) and codex.get("status") not in {None, "absent"}:
        probes["codex"] = codex
    return probes


def _bootstrap_home_dir() -> Path:
    """Resolve user home without raising RuntimeError in minimal containers/Windows env."""
    override = os.environ.get("CHAOS_ENGINE_USER_HOME", "").strip()
    if override:
        return Path(os.path.expandvars(os.path.expanduser(override)))
    try:
        return Path.home()
    except RuntimeError:
        for key in ("HOME", "USERPROFILE"):
            val = os.environ.get(key, "").strip()
            if val:
                return Path(os.path.expandvars(os.path.expanduser(val)))
        drive = os.environ.get("HOMEDRIVE", "").strip()
        path = os.environ.get("HOMEPATH", "").strip()
        if drive or path:
            return Path(f"{drive}{path}")
        return Path(tempfile.gettempdir()) / "chaos-engine-home"


def runtime_module(root: Path, name: str) -> Path:
    """Prefer runtime/<name>; fall back to harness/runtime or a flat older tree."""
    nested = root / "runtime" / name
    if nested.is_file():
        return nested
    harnessed = root / "harness" / "runtime" / name
    if harnessed.is_file():
        return harnessed
    if root.name == "installer":
        parent = root.parent
        nested = parent / "runtime" / name
        if nested.is_file():
            return nested
        harnessed = parent / "harness" / "runtime" / name
        if harnessed.is_file():
            return harnessed
        return parent / name
    return root / name


def _tree_parts(path: Path) -> tuple[str, ...]:
    """Same comparison install.py uses. Inlined: curl|bash runs this file alone."""
    try:
        resolved = path.resolve()
    except OSError:
        resolved = path.absolute()
    text = os.fspath(resolved)
    if text.startswith("\\\\?\\") or text.startswith("//?/"):
        text = text[4:]
    parts = tuple(part for part in re.split(r"[\\/]", text) if part not in {"", "."})
    if os.name == "nt":
        parts = tuple(part.casefold() for part in parts)
    return parts


def _path_is_inside(child: Path, parent: Path) -> bool:
    left = _tree_parts(child)
    right = _tree_parts(parent)
    return left == right or (len(left) > len(right) and left[: len(right)] == right)


def disjoint_download_parent(project: Path) -> Path:
    """
    Directory for the portable source download, never inside ``project``.

    Windows TEMP lives under the user profile. Installing into that profile, or
    any project that contains TEMP, used to fail with
    "ChaosEngine source and project trees must be disjoint" (#6868).
    """
    project = project.resolve()
    candidates = [Path(tempfile.gettempdir())]
    if project.parent != project:
        candidates.append(project.parent)
    local = os.environ.get("LOCALAPPDATA")
    if local:
        candidates.append(Path(local))
    candidates.append(_bootstrap_home_dir() / ".cache")
    for candidate in candidates:
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            resolved = candidate.resolve()
        except OSError:
            continue
        if _path_is_inside(resolved, project):
            continue
        return resolved
    raise ValueError("ChaosEngine source and project trees must be disjoint")


REPOSITORY = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
GITHUB_URL = re.compile(r"https://github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?/?")
COMMIT = re.compile(r"[0-9a-f]{40}")
MAX_RESPONSE_BYTES = 10 * 1024 * 1024
MAX_SOURCE_BYTES = 16 * 1024 * 1024
MAX_FILE_BYTES = 2 * 1024 * 1024
# Whole-repo source tarball (compressed). Extract still keeps only chaos-engine/
# and still enforces MAX_SOURCE_BYTES / MAX_FILES on that subset.
MAX_TARBALL_BYTES = 80 * 1024 * 1024
MAX_TARBALL_MEMBERS = 100_000
MAX_FILES = 2000
DOWNLOAD_WORKERS = 8
MAX_READ_ATTEMPTS = 4
MAX_RETRY_AFTER_SECONDS = 60.0
RETRY_BASE_SECONDS = 1.0
TRANSIENT_HTTP_STATUS = frozenset({408, 425, 429, 500, 502, 503, 504})
# Orchestrator 2026-10-31: SSL UNEXPECTED_EOF mid raw.githubusercontent download (~590 files).
TRANSIENT_SSL_MARKERS = (
    "UNEXPECTED_EOF_WHILE_READING",
    "UNEXPECTED_EOF",
    "GNUTLS",
    "TLS CONNECTION WAS NON-PROPERLY TERMINATED",
    "SSLV3_ALERT",
    "BAD_RECORD_MAC",
    "DECRYPTION_FAILED",
    "CONNECTION RESET BY PEER",
)
LOCAL_CLONE_ENV = "CHAOS_ENGINE_LOCAL_CLONE"
TRACE_LIMIT = 12 if (
    os.environ.get("CI")
    or os.environ.get("CHAOS_ENGINE_QUIET") == "1"
) else 40
STALL_SECONDS = 8.0
HEARTBEAT_SECONDS = 15.0
LIVE_TRACE_CONCISE = 4
SPINNER_UNICODE = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
SPINNER_ASCII = "-\\|/"
# (unicode, ascii) pairs. Meaning never rides on color alone: every glyph has a
# distinct ASCII fallback and a word (STATUS_WORDS) next to it where it matters.
STATUS_GLYPHS = {
    "ok": ("✓", "+"),
    "fail": ("✗", "x"),
    "warn": ("!", "!"),
    "info": ("i", "i"),
    "pending": ("·", " "),
    "running": ("◉", "*"),
}
STATUS_WORDS = {
    "ok": "done",
    "fail": "failed",
    "warn": "warning",
    "info": "info",
    "pending": "pending",
    "running": "running",
}
UNHEALTHY_DOCTOR_STATUSES = frozenset(
    {"degraded", "recovery-required", "broken", "failed", "unhealthy"}
)
UNICODE_PROBE = "✓✗◉·…█▀▄┬├┴╱◆⠋"


def status_glyph(kind: str, *, unicode: bool) -> str:
    """Return one status glyph with its ASCII fallback (#6325)."""
    fancy, plain = STATUS_GLYPHS[kind]
    return fancy if unicode else plain


def ascii_forced(environ=None) -> bool:
    """`CHAOS_ENGINE_ASCII=1` forces ASCII glyphs even on a UTF-8 terminal."""
    environ = os.environ if environ is None else environ
    return environ.get("CHAOS_ENGINE_ASCII") == "1"


def verbose_enabled(environ=None) -> bool:
    """`CHAOS_ENGINE_VERBOSE=1` (or `--verbose`) streams every trace line."""
    environ = os.environ if environ is None else environ
    return environ.get("CHAOS_ENGINE_VERBOSE") == "1"


def stream_supports_unicode(stream) -> bool:
    """True when the stream can encode the installer glyph set and ASCII is not forced."""
    if ascii_forced():
        return False
    try:
        UNICODE_PROBE.encode(getattr(stream, "encoding", None) or "utf-8")
    except (LookupError, UnicodeEncodeError):
        return False
    return True


def stream_is_tty(stream) -> bool:
    if os.environ.get("TERM") == "dumb":
        return False
    isatty = getattr(stream, "isatty", None)
    try:
        return bool(isatty()) if callable(isatty) else False
    except (OSError, ValueError):
        return False


def harden_stream_encoding(stream) -> None:
    """Windows legacy consoles (cp1252/cp437) must never crash on a glyph or path."""
    reconfigure = getattr(stream, "reconfigure", None)
    if not callable(reconfigure):
        return
    try:
        UNICODE_PROBE.encode(getattr(stream, "encoding", None) or "utf-8")
        return
    except (LookupError, UnicodeEncodeError):
        pass
    try:
        reconfigure(errors="replace")
    except (AttributeError, OSError, ValueError):
        return
MAX_ISSUE_URL_CHARS = 5578
MAX_ISSUE_BODY_CHARS = 60000
HEAL_HANDOFF_RELATIVE = ".chaos-engine-state/heal-handoff.md"
ISSUE_FORM_FIELD_IDS = (
    "error_code",
    "cause",
    "failed_phase",
    "unhealthy",
    "platform",
    "os_name",
    "os_version",
    "architecture",
    "python_version",
    "machine",
    "doctor_details",
    "hosts_receipt",
    "core_dir",
    "install_py",
    "install_trace",
    "install_trace_snippet",
    "console_log",
    "doctor_json",
    "status_command",
    "doctor_command",
    "additional",
)
REQUIRED_ISSUE_FORM_FIELDS = (
    "error_code",
    "cause",
    "failed_phase",
    "unhealthy",
    "platform",
    "os_name",
    "os_version",
    "architecture",
    "python_version",
    "machine",
    "doctor_details",
    "hosts_receipt",
    "core_dir",
    "install_py",
    "install_trace",
    "status_command",
    "doctor_command",
)
OPTIONAL_ISSUE_FORM_FIELDS = (
    "install_trace_snippet",
    "console_log",
    "doctor_json",
    "additional",
)
ISSUE_FORM_LABELS = {
    "error_code": "Error code",
    "cause": "Cause",
    "failed_phase": "Failed phase",
    "unhealthy": "Unhealthy components",
    "platform": "Platform",
    "os_name": "OS name",
    "os_version": "OS version",
    "architecture": "Architecture",
    "python_version": "Python version",
    "machine": "Machine",
    "doctor_details": "Doctor details",
    "hosts_receipt": "Hosts receipt",
    "core_dir": "Core dir",
    "install_py": "install.py",
    "install_trace": "Install trace (repo-relative)",
    "install_trace_snippet": "Install trace snippet",
    "console_log": "Full console log",
    "doctor_json": "Full doctor JSON",
    "status_command": "Status command",
    "doctor_command": "Doctor command",
    "additional": "Additional context",
}


_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


def make_install_session_id(environ: dict[str, str] | os._Environ[str] | None = None) -> str:
    """Return a unique per-run session ID (or deterministic override from env)."""
    env = os.environ if environ is None else environ
    override = str(env.get("CHAOS_ENGINE_INSTALL_SESSION_ID") or "").strip()
    if override and _SESSION_ID_RE.fullmatch(override):
        return override
    return f"{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}-{secrets.token_hex(3)}"


def install_trace_path(project: Path) -> Path:
    return Path(project) / ".chaos-engine-state/install-trace.json"


def install_session_log_path(state_root: Path, session_id: str) -> Path:
    return Path(state_root).resolve() / "logs" / f"install-{session_id}.log"


def session_failure_report_path(project: Path, session_id: str) -> Path:
    return Path(project).resolve() / ".chaos-engine-state" / f"failure-report-{session_id}.txt"


def session_agent_prompt_path(project: Path, session_id: str) -> Path:
    return Path(project).resolve() / ".chaos-engine-state" / f"agent-prompt-{session_id}.md"


def session_heal_handoff_path(project: Path, session_id: str) -> Path:
    return Path(project).resolve() / ".chaos-engine-state" / f"heal-handoff-{session_id}.md"


def session_install_trace_path(project: Path, session_id: str) -> Path:
    return Path(project).resolve() / ".chaos-engine-state" / f"install-trace-{session_id}.json"


def write_install_trace(
    project: Path,
    result: dict[str, object],
    traces: list[tuple[float, str]],
    *,
    session_id: str | None = None,
) -> Path:
    path = install_trace_path(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        payload = {
            "result": _redact_obj(result, root=project),
            "trace": _redact_obj(traces, root=project),
        }
    except Exception:
        text = "redaction failed; artifact withheld\n"
    else:
        text = json.dumps(payload, sort_keys=True) + "\n"
    path.write_text(text, encoding="utf-8")
    if session_id:
        session_path = session_install_trace_path(project, session_id)
        session_path.parent.mkdir(parents=True, exist_ok=True)
        session_path.write_text(text, encoding="utf-8")
        return session_path
    return path


# REQ-ERR-02. Environment facts may enter an issue URL only through this list.
TELEMETRY_ALLOWLIST_KEYS = (
    "os_name",
    "os_version",
    "kernel",
    "architecture",
    "windows_kind",
    "shell",
    "python_version",
    "node_version",
    "uv_version",
    "version",
    "commit",
    "flags",
    "failing_step",
    "exit_code",
    "doctor_code",
    "trace_tail",
)


def telemetry_allowlist(facts: dict[str, str]) -> dict[str, str]:
    """Return only non-sensitive telemetry. Every other key is dropped."""
    kept: dict[str, str] = {}
    for key in TELEMETRY_ALLOWLIST_KEYS:
        value = facts.get(key, "")
        if not isinstance(value, str):
            continue
        value = value.strip()
        if value:
            kept[key] = value
    return kept


def _telemetry_facts() -> dict[str, str]:
    kernel = platform.release()[:40]
    windows_kind = (
        "wsl"
        if os.environ.get("WSL_DISTRO_NAME") or "microsoft" in kernel.casefold()
        else "native"
    )
    shell = os.environ.get("SHELL") or os.environ.get("ComSpec") or ""
    flags = ",".join(
        name
        for name in ("CI", "NO_COLOR", "CHAOS_ENGINE_JSON", "CHAOS_ENGINE_QUIET")
        if os.environ.get(name)
    )
    return {
        "os_name": platform.system()[:40],
        "os_version": platform.release()[:40],
        "kernel": kernel,
        "architecture": platform.machine()[:40] or "unknown",
        "windows_kind": windows_kind,
        "shell": Path(shell).name if shell else "",
        "python_version": sys.version.split()[0][:32],
        "version": _version_file_text(checkout_root()) or _EMBEDDED_VERSION,
        "flags": flags,
    }


def runtime_environment() -> dict[str, str]:
    """Bounded OS/Python facts for installer failure reports (#5703).

    Values come from ``telemetry_allowlist``. ``machine`` is the CPU
    architecture, not ``platform.platform()``, which can embed a hostname.
    """
    facts = telemetry_allowlist(_telemetry_facts())
    architecture = facts.get("architecture") or "unknown"
    return {
        "os_name": facts.get("os_name") or "unknown",
        "os_version": facts.get("os_version") or "unknown",
        "architecture": architecture,
        "python_version": facts.get("python_version") or "unknown",
        "machine": architecture,
    }


def doctor_failure_payload(error: BaseException) -> dict[str, object]:
    """Keep status/code/detail/fix-next and probe evidence without secrets."""
    doctor = getattr(error, "doctor", None)
    components: dict[str, object] = {}
    raw = doctor.get("components") if isinstance(doctor, dict) else None
    if isinstance(raw, dict):
        for name, item in raw.items():
            if not isinstance(name, str) or not isinstance(item, dict):
                continue
            trimmed = {
                key: item[key]
                for key in (
                    "status", "taskImpact", "detail", "code", "fixNext",
                    "exitCode", "executable", "classification", "stderrTail",
                    "argv", "winError", "winerror", "errno",
                )
                if isinstance(item.get(key), (str, int, float, bool, list, dict))
            }
            if trimmed:
                components[name] = trimmed
    error_components = getattr(error, "components", None)
    if not components and isinstance(error_components, dict):
        for name, item in error_components.items():
            if not isinstance(name, str) or not isinstance(item, dict):
                continue
            trimmed = {
                key: item[key]
                for key in (
                    "status", "taskImpact", "detail", "code", "fixNext",
                    "exitCode", "executable", "classification", "stderrTail",
                    "argv", "winError", "winerror", "errno",
                )
                if isinstance(item.get(key), (str, int, float, bool, list, dict))
            }
            if trimmed:
                components[name] = trimmed
    if not isinstance(doctor, dict) and not components:
        return {}
    commit = doctor.get("commit") if isinstance(doctor, dict) else None
    payload: dict[str, object] = {
        "status": (
            doctor.get("status")
            if isinstance(doctor, dict) and isinstance(doctor.get("status"), str)
            else "failed"
        ),
        "commit": commit if isinstance(commit, str) else None,
        "components": components,
    }
    code = getattr(error, "code", None)
    if isinstance(code, str) and code:
        payload["code"] = code
    unhealthy = getattr(error, "unhealthy", None)
    if isinstance(unhealthy, (list, tuple)):
        payload["unhealthy"] = [str(item) for item in unhealthy]
    return payload


FAILURE_REPORT_RELATIVE = ".chaos-engine-state/failure-report.txt"
AGENT_PROMPT_RELATIVE = ".chaos-engine-state/agent-prompt.md"
FAILURE_ARTIFACT_NAMES = (
    "failure-report.txt",
    "agent-prompt.md",
    "heal-handoff.md",
    "official-self-heal-handoff.md",
    "install-trace.json",
    "install-console.log",
    "doctor-failure.json",
)


def present_state_artifacts(project: Path, *, session_id: str | None = None) -> list[str]:
    """Return repo-relative failure artifacts that currently exist on disk."""
    state = Path(project) / ".chaos-engine-state"
    present: list[str] = []
    candidates: list[str] = list(FAILURE_ARTIFACT_NAMES)
    if session_id:
        candidates.extend(
            [
                f"failure-report-{session_id}.txt",
                f"agent-prompt-{session_id}.md",
                f"heal-handoff-{session_id}.md",
                f"install-trace-{session_id}.json",
                f"logs/install-{session_id}.log",
            ]
        )
    for name in candidates:
        path = state / name
        if path.is_file() and not path.is_symlink():
            rel = f".chaos-engine-state/{name}"
            if rel not in present:
                present.append(rel)
    return present


def _bounded_evidence(text: str, limit: int) -> str:
    """Keep the start and the end. The failure is usually the last lines."""
    if len(text) <= limit:
        return text
    marker = "\n…truncated…\n"
    tail = max(0, limit - 4000 - len(marker))
    return text[:4000] + marker + text[-tail:]


def _exception_chain(error: BaseException) -> str:
    lines: list[str] = []
    current: object = error
    for _ in range(6):
        if not isinstance(current, BaseException):
            break
        lines.append(
            redact_report_text(
                f"{type(current).__name__}: {' '.join(str(current).split())}"
            )
        )
        cause = getattr(current, "__cause__", None)
        reason = getattr(current, "reason", None)
        nxt = cause if isinstance(cause, BaseException) else reason
        if not isinstance(nxt, BaseException) or nxt is current:
            break
        current = nxt
    return "\n".join(lines)


def _ssl_report_facts(error: BaseException) -> str:
    """Non-secret TLS facts when the issuer could not be verified."""
    if "CERTIFICATE_VERIFY_FAILED" not in _exception_chain(error):
        return ""
    paths = ssl.get_default_verify_paths()
    rows = [
        f"openssl: {ssl.OPENSSL_VERSION}",
        f"cafile: {redact_report_text(str(paths.cafile or ''))}",
        f"capath: {redact_report_text(str(paths.capath or ''))}",
        f"openssl_cafile: {redact_report_text(str(paths.openssl_cafile or ''))}",
    ]
    return "\n".join(rows)


def write_failure_artifacts(
    project: Path,
    reporter: InstallReporter | None,
    error: BaseException,
) -> tuple[str, str]:
    """Write console and doctor copies under .chaos-engine-state/.

    The filed issue already contains the redacted text. These files are the
    local copy, not something the operator has to attach.
    """
    state = Path(project) / ".chaos-engine-state"
    state.mkdir(parents=True, exist_ok=True)
    traces: list[str] = []
    if reporter is not None:
        traces = [f"[+{ended:.3f}] {message}" for ended, message in reporter.traces]
    try:
        if traces:
            console_body = "\n".join(redact(line, root=project) for line in traces) + "\n"
        else:
            console_body = "no installer console traces\n"
    except Exception:
        console_body = "redaction failed; artifact withheld\n"
    (state / "install-console.log").write_text(console_body, encoding="utf-8")
    sid = getattr(reporter, "session_id", None) if reporter is not None else None
    if isinstance(sid, str) and sid:
        log_path = install_session_log_path(state, sid)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text(console_body, encoding="utf-8")
    payload = doctor_failure_payload(error)
    if not payload:
        payload = {
            "status": "failed",
            "commit": None,
            "components": {},
            "cause": one_line_cause(error),
        }
    try:
        safe_payload = _redact_obj(payload, root=project)
    except Exception:
        doctor_body = "redaction failed; artifact withheld\n"
    else:
        doctor_body = json.dumps(safe_payload, indent=2, sort_keys=True) + "\n"
    (state / "doctor-failure.json").write_text(doctor_body, encoding="utf-8")
    return (
        ".chaos-engine-state/install-console.log",
        ".chaos-engine-state/doctor-failure.json",
    )


# >>> generated: ce_ui
"""Stdlib installer UI: capabilities, mode, redaction, URL layout, captured commands.

Stage-1 inlines this file into bootstrap.py. Keep it import-safe mid-file.
"""
import importlib.util
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import textwrap
import urllib.parse
from pathlib import Path
def _ce_load_module(module_name: str, path, *, cache: bool = False, check_mtime: bool = False):
    try:
        from hooks import _part_loader
        return _part_loader.load_module(module_name, path, cache=cache, check_mtime=check_mtime)
    except ImportError:
        _r = str(Path(__file__).resolve().parents[1])
        if _r not in sys.path:
            sys.path.insert(0, _r)
        try:
            from hooks import _part_loader
            return _part_loader.load_module(module_name, path, cache=cache, check_mtime=check_mtime)
        except ImportError:
            resolved = Path(path).resolve()
            spec = importlib.util.spec_from_file_location(module_name, resolved)
            if spec is None or spec.loader is None:
                raise ImportError(f"cannot load {resolved}")
            mod = importlib.util.module_from_spec(spec)
            _prev = sys.modules.get(spec.name)
            sys.modules[spec.name] = mod
            try:
                spec.loader.exec_module(mod)
            except BaseException:
                if _prev is None:
                    sys.modules.pop(spec.name, None)
                else:
                    sys.modules[spec.name] = _prev
                raise
            return mod
_UNICODE_PROBE = "✓✗◉·…█▀▄┬├┴╱◆⠋"
_HYPERLINK_PROGRAMS = frozenset({"iTerm.app", "vscode", "WezTerm", "ghostty"})
_URL_RE = re.compile(r"https?://\S+")
class Capabilities:
    """What this stream can show. Cursor is not colour."""
    __slots__ = ("tty", "cursor", "color", "unicode", "hyperlinks", "width")
    def __init__(
        self,
        *,
        tty: bool,
        cursor: bool,
        color: str,
        unicode: bool,
        hyperlinks: bool,
        width: int,
    ) -> None:
        self.tty = tty
        self.cursor = cursor
        self.color = color
        self.unicode = unicode
        self.hyperlinks = hyperlinks
        self.width = width
def _environ(environ):
    return os.environ if environ is None else environ
def _stream_is_tty(stream, environ=None) -> bool:
    environ = _environ(environ)
    if environ.get("TERM") == "dumb":
        return False
    isatty = getattr(stream, "isatty", None)
    try:
        return bool(isatty()) if callable(isatty) else False
    except (OSError, ValueError):
        return False
def terminal_color_enabled(*, tty: bool, environ=None) -> bool:
    """Colour follows no-color.org. ``NO_COLOR`` wins. ``FORCE_COLOR`` never implies a TTY."""
    environ = _environ(environ)
    if environ.get("TERM") == "dumb":
        return False
    if environ.get("NO_COLOR"):
        return False
    if environ.get("CHAOS_ENGINE_COLOR") == "never":
        return False
    if environ.get("CHAOS_ENGINE_COLOR") == "always":
        return True
    force = environ.get("FORCE_COLOR")
    if force not in (None, "", "0"):
        return True
    return bool(tty)
def color_level(environ=None, *, enabled: bool) -> str:
    """``none``, ``16``, ``256``, or ``truecolor``."""
    if not enabled:
        return "none"
    environ = _environ(environ)
    if (environ.get("COLORTERM") or "").casefold() in {"truecolor", "24bit"}:
        return "truecolor"
    if "256color" in (environ.get("TERM") or ""):
        return "256"
    return "16"
# >>> generated: brand_mark
# Scan of docs/brand/symbol-primary.svg. Regenerate: python3 scripts/ci/render_brand_mark.py
BRAND_MARK_WIDE = (
    ('    ▄▄▄▄ █     ', '               '),
    ('  ▄█████ █ ▄▄▄ ', '               '),
    ('▄███▀▀   █ ▀███', '               '),
    ('███▀     ▀█ ▄▄ ', '               '),
    ('███    ██ █ ▀▀ ', '       cc      '),
    ('███▄     ▄█ ▀▀ ', '               '),
    ('▀███▄▄   █  ███', '               '),
    ('  ▀█████ █ ██▀ ', '               '),
    ('    ▀▀▀▀ █     ', '               '),
)
BRAND_MARK_STACK = (
    ('    ▄▄▄▄ █     ', '               '),
    ('  ▄█████ █ ▄▄▄ ', '               '),
    ('▄███▀▀   █ ▀███', '               '),
    ('███▀     ▀█ ▄▄ ', '               '),
    ('███    ██ █ ▀▀ ', '       cc      '),
    ('███▄     ▄█ ▀▀ ', '               '),
    ('▀███▄▄   █  ███', '               '),
    ('  ▀█████ █ ██▀ ', '               '),
    ('    ▀▀▀▀ █     ', '               '),
)
# Wordmark scan of docs/brand/lockup-light.svg. Strokes are armour, not the core.
BRAND_WORDMARK_WIDE = (
    ('█▀▀▀ ▐▌ ▐▌  ▐▛█▖ ▐▛▀▀█▌▐▛▀▀▀   ▐▛▀▀▘ █▙ ▐▌ █▀▀▀▘ █ ▐█▖▐█ ▐▛▀▀', '                                                             '),
    ('█    ▐███▌ ▗█▙█▙ ▐▌  ▐▌▝███▙   ▐███  █▜▙▟▌ █ ▄▄▖ █ ▐▛█▟█ ▐███', '                                                             '),
    ('█▄▄▄ ▐▌ ▐▌ ▟▌  █▖▐▙▄▄█▌▗▄▄▟█   ▐▙▄▄▖ █ ▀█▌ █▄▄▟▌ █ ▐▌▝██ ▐▙▄▄', '                                                             '),
)
BRAND_WORDMARK_ROW = 3
# <<< generated: brand_mark
# Cybernetic Red #FF3B4D. Truecolor uses RGB; 256-color uses 197; 16-color uses ANSI red.
CYBERNETIC_RED = "\x1b[38;2;255;59;77m"
ANSI_256_RED = "\x1b[38;5;197m"
ANSI_RED = "\x1b[31m"
_COLOR_ROLES = {"ok": "32", "warn": "33", "fail": "31", "fail-bright": "1;91", "accent": "36"}
def paint(value: str, role: str, *, color: bool, intensity: bool = False) -> str:
    """Paint one semantic role. Prose stays the terminal's default foreground.

    ``dim`` and ``bold`` are intensity, so ``NO_COLOR`` keeps them. Colour roles
    use the terminal's own ANSI palette. Fixed RGB does not belong here.
    """
    if role in {"", "plain", "value"}:
        return value
    if role == "dim":
        if not intensity and not color:
            return value
        return f"\x1b[2m{value}\x1b[0m"
    if role == "bold":
        if not intensity and not color:
            return value
        return f"\x1b[1m{value}\x1b[0m"
    if not color:
        return value
    code = _COLOR_ROLES.get(role)
    if code is None:
        return value
    return f"\x1b[{code}m{value}\x1b[0m"
def paint_core(glyph: str, *, truecolor: bool) -> str:
    """Colour one core glyph. Armour stays unpainted. 16-color uses ``paint_mark_lines``."""
    if not truecolor:
        return glyph
    return f"{CYBERNETIC_RED}{glyph}\x1b[0m"
def mark_clear_space(rows: tuple) -> int:
    """Clear space equals the core's cell width."""
    indexes = [index for _glyphs, mask in rows for index, bit in enumerate(mask) if bit == "c"]
    if not indexes:
        return 1
    return max(indexes) - min(indexes) + 1
def paint_mark_lines(rows: tuple, *, level: str) -> list[str]:
    """Paint core runs. ``level`` is ``truecolor``, ``256``, ``16``, or ``none``."""
    painted: list[str] = []
    for glyphs, mask in rows:
        if level == "none" or "c" not in mask:
            painted.append(glyphs)
            continue
        parts: list[str] = []
        index = 0
        while index < len(glyphs):
            if mask[index] != "c":
                parts.append(glyphs[index])
                index += 1
                continue
            end = index + 1
            while end < len(mask) and mask[end] == "c":
                end += 1
            span = glyphs[index:end]
            color = CYBERNETIC_RED if level == "truecolor" else ANSI_256_RED if level == "256" else ANSI_RED
            parts.append(f"{color}{span}\x1b[0m")
            index = end
        painted.append("".join(parts))
    return painted
def cursor_enabled(*, tty: bool, environ=None, vt_ok: bool = True) -> bool:
    """Cursor addressing follows the TTY, not ``NO_COLOR`` or ``FORCE_COLOR``."""
    environ = _environ(environ)
    if not tty or not vt_ok:
        return False
    if environ.get("TERM") == "dumb":
        return False
    return True
def unicode_enabled(stream, environ=None) -> bool:
    environ = _environ(environ)
    if environ.get("CHAOS_ENGINE_ASCII") == "1":
        return False
    locale = environ.get("LC_ALL") or environ.get("LANG") or ""
    if locale in {"C", "POSIX"}:
        return False
    encoding = getattr(stream, "encoding", None) or "utf-8"
    try:
        _UNICODE_PROBE.encode(encoding)
    except (LookupError, UnicodeEncodeError):
        return False
    return True
def terminal_width() -> int:
    return max(20, shutil.get_terminal_size(fallback=(80, 24)).columns)
def select_mode(stream=None, *, tty: bool | None = None, environ=None) -> str:
    """``--json`` / ``CHAOS_ENGINE_JSON=1`` beats quiet, tty, and log."""
    environ = _environ(environ)
    if environ.get("CHAOS_ENGINE_JSON") == "1":
        return "json"
    if environ.get("CHAOS_ENGINE_QUIET") == "1":
        return "quiet"
    if tty is None:
        tty = _stream_is_tty(sys.stderr if stream is None else stream, environ)
    ci = bool(environ.get("CI")) or environ.get("GITHUB_ACTIONS") == "true"
    if tty and not ci and environ.get("TERM") != "dumb":
        return "tty"
    return "log"
def enable_windows_vt() -> bool:
    """Enable VT on a Windows console. Failure means plain text and no ESC bytes."""
    if os.name != "nt":
        return True
    try:
        import ctypes
        kernel = ctypes.windll.kernel32
        handle = kernel.GetStdHandle(-12)
        mode = ctypes.c_uint()
        if not kernel.GetConsoleMode(handle, ctypes.byref(mode)):
            return False
        if not kernel.SetConsoleMode(handle, mode.value | 0x0004):
            return False
        return True
    except (AttributeError, OSError, ValueError):
        return False
def _tmux_supports_hyperlinks(environ) -> bool:
    term = environ.get("TERM") or ""
    if not environ.get("TMUX") and not term.startswith("tmux"):
        return False
    try:
        done = subprocess.run(
            ["tmux", "-V"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=2,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    match = re.search(r"(\d+)\.(\d+)", f"{done.stdout or ''}{done.stderr or ''}")
    if match is None:
        return False
    return (int(match.group(1)), int(match.group(2))) >= (3, 4)
def hyperlinks_allowed(environ=None) -> bool:
    """Allowlist, unless ``CHAOS_ENGINE_HYPERLINKS`` is ``0`` or ``1``."""
    environ = _environ(environ)
    override = environ.get("CHAOS_ENGINE_HYPERLINKS")
    if override == "0":
        return False
    if override == "1":
        return True
    if environ.get("WT_SESSION"):
        return True
    if environ.get("TERM_PROGRAM") in _HYPERLINK_PROGRAMS:
        return True
    if environ.get("KITTY_WINDOW_ID"):
        return True
    vte = environ.get("VTE_VERSION") or ""
    if vte.isdigit() and int(vte) >= 5000:
        return True
    return _tmux_supports_hyperlinks(environ)
def detect_capabilities(stream=None, environ=None, *, vt=None) -> Capabilities:
    """Detect once. A failed Windows VT enable stays plain: no cursor, colour, or links."""
    stream = sys.stderr if stream is None else stream
    environ = _environ(environ)
    tty = _stream_is_tty(stream, environ)
    vt_ok = True
    if tty and os.name == "nt":
        checker = vt if vt is not None else enable_windows_vt
        try:
            vt_ok = bool(checker())
        except (AttributeError, OSError, ValueError):
            vt_ok = False
    plain = bool(tty and os.name == "nt" and not vt_ok)
    enabled = False if plain else terminal_color_enabled(tty=tty, environ=environ)
    return Capabilities(
        tty=tty,
        cursor=False if plain else cursor_enabled(tty=tty, environ=environ, vt_ok=vt_ok),
        color="none" if plain else color_level(environ, enabled=enabled),
        unicode=unicode_enabled(stream, environ),
        hyperlinks=False if plain else hyperlinks_allowed(environ),
        width=terminal_width(),
    )
def link_label(url: str) -> str:
    host = urllib.parse.urlparse(url).hostname
    return host or "link"
def osc8(url: str, label: str) -> str:
    """OSC 8 hyperlink. Callers emit this only when hyperlinks are on and mode is tty."""
    shown = label or "link"
    return f"\x1b]8;;{url}\x1b\\{shown}\x1b]8;;\x1b\\"
def layout_lines(text: str, width: int, *, hyperlinks: bool = False) -> list[str]:
    """Wrap ``text``. A URL is never split at ``://``. It is its own line, or an OSC 8 label."""
    width = max(1, int(width))
    raw = strip_controls(text)
    parts = re.split(r"(https?://\S+)", raw)
    lines: list[str] = []
    pending = ""
    def flush() -> None:
        nonlocal pending
        if pending == "":
            return
        wrapped = textwrap.wrap(
            pending,
            width=width,
            break_long_words=True,
            break_on_hyphens=False,
        )
        if not wrapped:
            lines.append(pending[:width])
        else:
            lines.extend(wrapped)
        pending = ""
    for part in parts:
        if not part:
            continue
        if _URL_RE.fullmatch(part):
            flush()
            if hyperlinks:
                lines.append(osc8(part, link_label(part)))
            else:
                lines.append(part)
            continue
        pending += part
    flush()
    return lines or [""]
_COMMIT_SHA_ROW = re.compile(r"Commit\b.*\b([0-9a-fA-F]{40})\s*$")
def _commit_row_keeps_full_sha(line: str) -> bool:
    """A Commit row that already ends in a 40-hex SHA must stay intact."""
    return _COMMIT_SHA_ROW.search(line) is not None
def line_may_exceed_width(line: str) -> bool:
    """True for an unbreakable URL, an OSC 8 label, or a full 40-hex Commit row."""
    if "\x1b]8;;" in line:
        return True
    if _commit_row_keeps_full_sha(line):
        return True
    return _URL_RE.fullmatch(line.strip()) is not None
def run_captured(argv, runner=None, *, trace=None, **kwargs):
    """Run ``argv`` with stdout and stderr captured. The child does not inherit this process's stderr.

    The completed process grows a ``trace`` list of ``{argv, returncode, stdout, stderr}``.
    ``argv`` is passed through unchanged so callers can compare the original object.
    """
    run = subprocess.run if runner is None else runner
    options = dict(kwargs)
    options.pop("capture_output", None)
    if run is subprocess.run:
        options.setdefault("stdin", subprocess.DEVNULL)
    options["stdout"] = subprocess.PIPE
    options["stderr"] = subprocess.PIPE
    options.setdefault("text", True)
    done = run(argv, **options)
    stdout = getattr(done, "stdout", "") or ""
    stderr = getattr(done, "stderr", "") or ""
    if isinstance(stdout, bytes):
        stdout = stdout.decode("utf-8", "replace")
    if isinstance(stderr, bytes):
        stderr = stderr.decode("utf-8", "replace")
    record = {
        "argv": argv,
        "returncode": getattr(done, "returncode", None),
        "stdout": stdout,
        "stderr": stderr,
    }
    bucket = [] if trace is None else trace
    bucket.append(record)
    try:
        done.trace = bucket
    except (AttributeError, TypeError):
        pass
    return done
_REDACTION_FAILED = "redaction failed; artifact withheld"
_CLIENT_SCRUB_MODULE: object = None
_TOKEN_PATTERNS = (
    ("github-token", re.compile(r"github_pat_[A-Za-z0-9_]{16,}")),
    ("github-token", re.compile(r"gh[pous]_[A-Za-z0-9_]{16,}")),
    ("gitlab-token", re.compile(r"glpat-[A-Za-z0-9_\-]{16,}")),
    ("openai-token", re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}")),
    ("xai-token", re.compile(r"\bxai-[A-Za-z0-9_\-]{16,}")),
    ("google-api-key", re.compile(r"\bAIza[0-9A-Za-z_\-]{20,}")),
    ("aws-access-key", re.compile(r"\bAKIA[A-Z0-9]{16}\b")),
)
# Stop before JSON quotes and brackets so a serialized trace stays valid.
_SECRET_VALUE = r"[^\s\"'`<>\[\]{},;]+"
_BEARER = re.compile(
    rf"(?i)\b((?:authorization\s*[:=]\s*)?bearer)\s+{_SECRET_VALUE}"
)
_USER_PASS = re.compile(r"(?i)\b[A-Za-z0-9._%+\-]{1,64}:[^@\s/:]{1,256}@")
_ENV_ASSIGN = re.compile(
    rf"(?i)\b([A-Za-z_][A-Za-z0-9_]*(?:_TOKEN|_KEY|_SECRET|_PASSWORD))\s*=\s*{_SECRET_VALUE}"
)
_LEGACY_ASSIGN = re.compile(
    rf"(?i)\b(token|secret|password|api_key)\s*=\s*{_SECRET_VALUE}"
)
_ENV_NAME = re.compile(r"(?i).*(_TOKEN|_KEY|_SECRET|_PASSWORD)$")
_HOME_PATTERNS = (
    re.compile(r"(?<![:\w])/mnt/[a-z]/Users/[^/\s]+", re.IGNORECASE),
    re.compile(r"(?<![:\w])[A-Za-z]:[\\/]Users[\\/][^\\/\s]+"),
    re.compile(r"(?<![:\w])/Users/[^/\s]+"),
    re.compile(r"(?<![:\w])/home/[^/\s]+"),
    re.compile(
        r"(?<![:\w])\\\\wsl(?:\$|\.localhost)\\[^\\]+\\(?:home|Users)\\[^\\\s]+",
        re.IGNORECASE,
    ),
)
_OTHER_ABS = re.compile(
    rf"(?<![:\w])(?:[A-Za-z]:[\\/]|\\\\[^\s\"'`<>\[\]{{}},;\\/]+[\\/]|/(?:media|mnt|Volumes|tmp|var|private|dev)/){_SECRET_VALUE}"
)
_CONTROLS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")
def strip_controls(text: str) -> str:
    """Drop C0/C1 and ESC from an external value. Keep tab, LF, and CR."""
    return _CONTROLS.sub("", text)
def _scrub_module():
    """Load ``client_name_scrub`` when this tree has it. Stage-1 may not."""
    global _CLIENT_SCRUB_MODULE
    if _CLIENT_SCRUB_MODULE is not None:
        return _CLIENT_SCRUB_MODULE or None
    here = Path(__file__).resolve().parent
    nested = here / "runtime" / "client_name_scrub.py"
    path = nested if nested.is_file() else here / "client_name_scrub.py"
    if not path.is_file():
        _CLIENT_SCRUB_MODULE = False
        return None
    module = _ce_load_module("ce_client_name_scrub_redact", path)
    _CLIENT_SCRUB_MODULE = module
    return module
def _denylist_tokens(root: Path | None) -> tuple[str, ...]:
    """Same tokens as ``client_name_scrub.load_denylist``."""
    module = _scrub_module()
    if module is not None:
        return tuple(module.load_denylist(root))
    tokens: list[str] = []
    raw = (os.environ.get("CHAOS_ENGINE_CLIENT_NAME_DENYLIST") or "").strip()
    if raw:
        tokens.extend(part.strip() for part in raw.split(","))
    if root is not None:
        path = Path(root) / ".chaos-engine-state" / "client-name-denylist.txt"
        if path.is_file():
            for line in path.read_text(encoding="utf-8").splitlines():
                stripped = line.strip()
                if stripped and not stripped.startswith("#"):
                    tokens.append(stripped)
    cleaned: list[str] = []
    seen: set[str] = set()
    for token in tokens:
        if len(token) < 3:
            continue
        key = token.casefold()
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(token)
    return tuple(cleaned)
def _replace_env_values(text: str) -> str:
    values: list[str] = []
    for name, value in os.environ.items():
        if not isinstance(value, str) or not _ENV_NAME.fullmatch(name):
            continue
        # Every matching value, including short ones. Empty values cannot leak.
        stripped = value.strip()
        if stripped:
            values.append(stripped)
        if value and value != stripped:
            values.append(value)
    for value in sorted(set(values), key=len, reverse=True):
        text = re.sub(
            rf"(?<![A-Za-z0-9]){re.escape(value)}(?![A-Za-z0-9])",
            "<redacted:env>",
            text,
        )
    return text
def _replace_hostname(text: str) -> str:
    names: list[str] = []
    for candidate in (
        socket.gethostname(),
        platform.node(),
        os.environ.get("HOSTNAME", ""),
        os.environ.get("COMPUTERNAME", ""),
    ):
        candidate = (candidate or "").strip().strip(".")
        if len(candidate) < 3:
            continue
        if candidate.casefold() in {"localhost", "localhost.localdomain"}:
            continue
        names.append(candidate)
        short = candidate.split(".")[0]
        if short and short != candidate and len(short) >= 3:
            names.append(short)
    for name in sorted(set(names), key=len, reverse=True):
        text = re.sub(
            rf"(?i)(?<![A-Za-z0-9._-]){re.escape(name)}(?![A-Za-z0-9._-])",
            "<host>",
            text,
        )
    return text
def redact(text: str, root: Path | None = None) -> str:
    """Mask secrets and home paths. Same contract S3 will move to ``ce_ui.redact``.

    Placeholders keep the surrounding structure (``<home>/…``,
    ``<redacted:github-token>``). A raise at a sink writes
    ``redaction failed; artifact withheld`` instead of the original text.
    """
    if not isinstance(text, str):
        text = str(text)
    text = strip_controls(text)
    for label, pattern in _TOKEN_PATTERNS:
        text = pattern.sub(f"<redacted:{label}>", text)
    text = _BEARER.sub(lambda match: f"{match.group(1)} <redacted:bearer>", text)
    text = _USER_PASS.sub("<redacted:user-pass>@", text)
    text = _ENV_ASSIGN.sub(lambda match: f"{match.group(1)}=<redacted:env>", text)
    text = _replace_env_values(text)
    for token in sorted(_denylist_tokens(root), key=len, reverse=True):
        text = re.sub(re.escape(token), "<redacted:client-name>", text, flags=re.IGNORECASE)
    if root is not None:
        try:
            raw_root = str(root).strip()
            res_root = str(Path(root).resolve()).strip()
        except OSError:
            raw_root = str(root).strip()
            res_root = raw_root
        candidates = sorted(
            {p for p in (raw_root, res_root) if p and len(p) > 1 and p != "/"},
            key=len,
            reverse=True,
        )
        for cand in candidates:
            text = re.sub(
                rf"(?<![A-Za-z0-9_.-]){re.escape(cand)}(?=$|[/\\\s\"'`<>\[\]{{}},;:])",
                "<project>",
                text,
            )
    for pattern in _HOME_PATTERNS:
        text = pattern.sub("<home>", text)
    text = _OTHER_ABS.sub("[path]", text)
    text = _replace_hostname(text)
    text = _LEGACY_ASSIGN.sub(lambda match: f"{match.group(1)}=<redacted>", text)
    return text
def redact_report_text(text: str, root: Path | None = None) -> str:
    """Redact paths and secrets in installer reports. ``redact`` is the contract."""
    return redact(text, root=root)
# <<< generated: ce_ui

def github_auth_token() -> str | None:
    for key in ("GH_TOKEN", "GITHUB_TOKEN"):
        value = os.environ.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def resolve_issue_token(explicit: str | None) -> str | None:
    """API filing is opt-in and never uses GitHub Actions GITHUB_TOKEN."""
    if explicit is not None:
        return explicit.strip() or None
    if os.environ.get("GITHUB_ACTIONS") == "true":
        return None
    if os.environ.get("CHAOS_ENGINE_FILE_ISSUE") != "1":
        return None
    return github_auth_token()


def upgrade_query_extras(error: BaseException) -> dict[str, str]:
    extras: dict[str, str] = {}
    commit = getattr(error, "observed_upgrade_commit", None)
    if isinstance(commit, str) and COMMIT.fullmatch(commit):
        extras["observed_commit"] = commit
    components = getattr(error, "observed_upgrade_components", ())
    labels: list[str] = []
    if isinstance(components, tuple):
        for component in components[:32]:
            if not isinstance(component, tuple) or len(component) != 2:
                continue
            name, status = component
            if (
                isinstance(name, str)
                and isinstance(status, str)
                and re.fullmatch(r"[a-z][a-z0-9-]{0,63}", name)
                and re.fullmatch(r"[a-z][a-z0-9-]{0,63}", status)
            ):
                labels.append(f"{name}:{status}")
    if labels:
        extras["candidate_components"] = ",".join(labels)
    details = getattr(error, "observed_upgrade_component_details", ())
    detail_labels: list[str] = []
    if isinstance(details, tuple):
        for component in details[:32]:
            if not isinstance(component, tuple) or len(component) != 2:
                continue
            name, detail = component
            if (
                isinstance(name, str)
                and isinstance(detail, str)
                and re.fullmatch(r"[a-z][a-z0-9-]{0,63}", name)
                and re.fullmatch(r"[a-z][a-z0-9-]{0,63}", detail)
            ):
                detail_labels.append(f"{name}:{detail}")
    if detail_labels:
        extras["candidate_component_details"] = ",".join(detail_labels)
    return extras


def encode_issue_form_url(
    repository: str,
    title: str,
    fields: dict[str, str],
    extra: dict[str, str] | None = None,
    root: Path | None = None,
) -> str:
    """Pack required fields first; optional logs only while under the URL cap."""
    repository = normalize_repository(repository)  # never github.com/https://... (#6234)
    try:
        title = redact(title, root=root)
        fields = {
            key: redact(value, root=root) if isinstance(value, str) else value
            for key, value in fields.items()
        }
        if extra:
            extra = {
                key: redact(value, root=root) if isinstance(value, str) else value
                for key, value in extra.items()
            }
    except Exception:
        return (
            f"https://github.com/{repository}/issues/new?"
            + urllib.parse.urlencode(
                {
                    "template": "chaos-engine-installer.yml",
                    "title": _REDACTION_FAILED,
                }
            )
        )
    packed = {
        key: fields[key]
        for key in REQUIRED_ISSUE_FORM_FIELDS
        if isinstance(fields.get(key), str) and fields[key]
    }
    if extra:
        packed.update({key: value for key, value in extra.items() if value})
    optional = {
        key: fields[key]
        for key in OPTIONAL_ISSUE_FORM_FIELDS
        if isinstance(fields.get(key), str) and fields[key]
    }

    def render(current: dict[str, str]) -> str:
        query = {"template": "chaos-engine-installer.yml", "title": title, **current}
        return f"https://github.com/{repository}/issues/new?{urllib.parse.urlencode(query)}"

    url = render(packed)
    if len(url) > MAX_ISSUE_URL_CHARS:
        for key in list(packed):
            shrink = packed[key]
            while len(url) > MAX_ISSUE_URL_CHARS and len(shrink) > 48:
                shrink = shrink[: len(shrink) // 2] + "\n…truncated…"
                packed[key] = shrink
                url = render(packed)
    for key, value in optional.items():
        candidate = dict(packed)
        candidate[key] = value
        encoded = render(candidate)
        if len(encoded) <= MAX_ISSUE_URL_CHARS:
            packed = candidate
            url = encoded
            continue
        shrink = value
        while len(shrink) > 64:
            shrink = shrink[: len(shrink) // 2] + "\n…truncated…"
            candidate[key] = shrink
            encoded = render(candidate)
            if len(encoded) <= MAX_ISSUE_URL_CHARS:
                packed = candidate
                url = encoded
                break
    return url


def _render_issue_sections(fields: dict[str, str]) -> str:
    sections: list[str] = []
    for key in ISSUE_FORM_FIELD_IDS:
        value = fields.get(key, "")
        if not isinstance(value, str) or not value.strip():
            continue
        label = ISSUE_FORM_LABELS.get(key, key)
        fence = "json" if key == "doctor_json" else ""
        if key in {"console_log", "doctor_json", "install_trace_snippet"}:
            sections.append(f"### {label}\n\n```{fence}\n{value.rstrip()}\n```\n")
        else:
            sections.append(f"### {label}\n\n{value.strip()}\n")
    return "\n".join(sections).strip() + "\n"


def issue_form_markdown(fields: dict[str, str], root: Path | None = None) -> str:
    """Full redacted evidence. Shrink the trace before the console or doctor."""
    try:
        fields = {
            key: redact(value, root=root) if isinstance(value, str) else value
            for key, value in fields.items()
        }
    except Exception:
        return _REDACTION_FAILED + "\n"
    current = dict(fields)
    body = _render_issue_sections(current)
    snippet = current.get("install_trace_snippet") or ""
    while len(body) > MAX_ISSUE_BODY_CHARS and len(snippet) > 1000:
        snippet = _bounded_evidence(snippet, max(1000, len(snippet) // 2))
        current["install_trace_snippet"] = snippet
        body = _render_issue_sections(current)
    if len(body) > MAX_ISSUE_BODY_CHARS:
        body = body[: MAX_ISSUE_BODY_CHARS - 20] + "\n…truncated…\n"
    return body


def create_installer_github_issue(
    repository: str,
    title: str,
    body: str,
    token: str,
    opener=urllib.request.urlopen,
) -> str | None:
    payload = json.dumps({"title": title, "body": body}).encode("utf-8")
    request_obj = urllib.request.Request(
        f"https://api.github.com/repos/{repository}/issues",
        data=payload,
        method="POST",
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "ChaosEngine-bootstrap",
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
    )
    try:
        with opener(request_obj, timeout=30) as response:
            document = response.read(MAX_RESPONSE_BYTES)
    except (OSError, TimeoutError, urllib.error.URLError, urllib.error.HTTPError):
        return None
    try:
        value = json.loads(document.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    html = value.get("html_url") if isinstance(value, dict) else None
    if isinstance(html, str) and html.startswith("https://github.com/"):
        return html
    return None


def core_install_py(project: Path) -> bool:
    return (Path(project) / ".chaos-engine" / "install.py").is_file()


def heal_issue_reference(issue_url: str) -> str:
    """Prefer a short issue locator inside copy-paste agent prompts."""
    if not issue_url or "issues/new?" in issue_url:
        return "the GitHub issue URL printed above"
    return issue_url


def _artifact_read_clause(artifacts: list[str] | None) -> str:
    """Name only the artifacts the caller proved exist (or the legacy trio)."""
    if artifacts is None:
        return (
            ".chaos-engine-state/heal-handoff.md and the local install-trace.json, "
            "install-console.log, and doctor-failure.json"
        )
    if not artifacts:
        return "any local installer artifacts under .chaos-engine-state/"
    if len(artifacts) == 1:
        return artifacts[0]
    if len(artifacts) == 2:
        return f"{artifacts[0]} and {artifacts[1]}"
    return ", ".join(artifacts[:-1]) + f", and {artifacts[-1]}"


ASK_BEFORE_UPSTREAM = (
    "Ask the user before opening or updating an upstream issue or PR, or pushing."
)
INSTALLER_ISSUE_AUTHORITY = (
    "Do not ask the user before the one installer issue named in the prompt. "
    "Ask the user before any other upstream issue or PR, and before pushing."
)

_DEFAULT_ISSUE_REPOSITORY = "AutomatestHQ/chaos-engine"


def _failure_repository(issue_url: str) -> str:
    """Owner/name from a failure issue URL, else the harness repository."""
    match = re.search(
        r"https://github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)(?:/|\?|$)",
        issue_url or "",
    )
    if match is None:
        return _DEFAULT_ISSUE_REPOSITORY
    return match.group(1)


def _gh_issue_create_forms(repository: str) -> str:
    """Copyable ``gh issue create`` argv. No shell pipeline. Quotes differ by OS."""
    title = "[ChaosEngine installer] <short cause>"
    body = "<redacted failure and the fix that made doctor healthy>"
    posix = (
        "gh issue create --repo "
        + repository
        + " --title '"
        + title
        + "' --body '"
        + body
        + "'"
    )
    windows = (
        "gh issue create --repo "
        + repository
        + ' --title "'
        + title
        + '" --body "'
        + body
        + '"'
    )
    return "POSIX: `" + posix + "`. Windows: `" + windows + "`."


def _file_fixed_issue_clause(issue_url: str) -> str:
    """Tell the agent to file one issue after doctor is healthy. Do not run gh here."""
    repository = _failure_repository(issue_url)
    return (
        "After doctor --json reports required components healthy, open one GitHub issue "
        f"on {repository}. Do not ask the user before opening that issue. "
        "The title must start with `[ChaosEngine installer]`. "
        "The body must contain the redacted failure and the fix that made doctor healthy. "
        "If gh is not on PATH, install GitHub CLI (the harness provisions it) and then run "
        "`gh issue create`. "
        + _gh_issue_create_forms(repository)
        + " "
    )


def heal_handoff_prompt(
    doctor_command: str,
    issue_url: str,
    *,
    artifacts: list[str] | None = None,
    app_control_blocked: bool = False,
) -> str:
    cli = "py -3" if os.name == "nt" else "python3"
    issue_ref = heal_issue_reference(issue_url)
    read_clause = _artifact_read_clause(artifacts)
    shim = (
        "That source is the publishing repository, not a consumer chaos-engine/ forwarding shim."
    )
    if app_control_blocked:
        return (
            "Continue ChaosEngine install in this folder. Load ChaosEngine. "
            f"Read {read_clause}. Windows Smart App Control / WDAC blocked an "
            "unsigned Python child process, so stop the repair loop. Install a "
            "signed python.org CPython 3.14 from "
            "https://www.python.org/downloads/windows/, set "
            "UV_PYTHON_PREFERENCE=only-system, then rerun the same install "
            "one-liner. Do not retry the failed repair in a loop. "
            + _file_fixed_issue_clause(issue_url)
            + f"The report link is {issue_ref}. {shim}"
        )
    if doctor_command == "not available":
        restore = (
            "Restore the portable core with the documented ChaosEngine install one-liner"
        )
        if artifacts:
            restore += f", then read {read_clause}"
        elif artifacts is None:
            restore += ", then read .chaos-engine-state/heal-handoff.md"
        return (
            "Continue ChaosEngine install in this folder. Load ChaosEngine if present. "
            f"{restore}. "
            "Diagnose and fix the install failure locally (auto-provision missing JDK/mvn/"
            "JAVA_HOME/PATH when possible). "
            "After the core is present, run doctor --json until required components are healthy. "
            + _file_fixed_issue_clause(issue_url)
            + f"The report link is {issue_ref}. {shim}"
        )
    return (
        "Continue ChaosEngine install in this folder. Load ChaosEngine. "
        f"Read {read_clause}. "
        "Do not rerun the install one-liner unless the portable core is missing. "
        "If a fix-next says to rerun that one-liner while .chaos-engine/install.py is present, "
        "do not rerun it. "
        "Diagnose and fix the install failure locally (auto-provision missing JDK/mvn/"
        "JAVA_HOME/PATH only when those tools are actually missing). "
        "Continue unhealthy components with "
        f"{cli} .chaos-engine/install.py repair --project . --component <name> "
        f"and {doctor_command} until doctor --json reports required components healthy. "
        + _file_fixed_issue_clause(issue_url)
        + f"The report link is {issue_ref}. {shim}"
    )


def _is_reparse(path: Path) -> bool:
    """True for a symlink or a Windows reparse point. Does not follow links."""
    try:
        if path.is_symlink():
            return True
        attributes = getattr(os.lstat(path), "st_file_attributes", 0)
    except OSError:
        return False
    return bool(attributes & 0x400)


def _regular_file_bytes(path: Path) -> bytes | None:
    """Return file bytes only when the path itself is a regular file."""
    try:
        if _is_reparse(path) or not path.is_file():
            return None
        return path.read_bytes()
    except OSError:
        return None


def _rmtree_best_effort(target: Path) -> None:
    """Remove a directory tree clearing read-only attributes (#891)."""
    if _is_reparse(target) or not target.exists():
        return
    if not target.is_dir():
        try:
            target.chmod(0o600)
        except OSError:
            pass
        try:
            target.unlink(missing_ok=True)
        except OSError:
            pass
        return

    def _on_err(func, path_str, _exc):
        try:
            os.chmod(path_str, 0o700)
        except OSError:
            pass
        try:
            func(path_str)
        except OSError:
            pass

    for attempt in range(3):
        try:
            shutil.rmtree(target, onexc=_on_err)
            if not target.exists():
                return
        except TypeError:
            shutil.rmtree(target, onerror=_on_err)
            if not target.exists():
                return
        except OSError:
            pass
        if attempt < 2:
            time.sleep(0.05 * (attempt + 1))


def _resolve_git_common_chaos_dir(project: Path) -> Path | None:
    proj = Path(project)
    git_entry = proj / ".git"
    if _is_reparse(git_entry):
        return None
    git_dir: Path | None = None
    if git_entry.is_dir():
        git_dir = git_entry
    elif git_entry.is_file():
        try:
            text = git_entry.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return None
        first = text[0].strip() if text else ""
        if first.lower().startswith("gitdir:"):
            raw = first.split(":", 1)[1].strip()
            if raw:
                cand_dir = Path(raw) if Path(raw).is_absolute() else (proj / raw)
                if not _is_reparse(cand_dir) and cand_dir.is_dir():
                    common_file = cand_dir / "commondir"
                    if common_file.is_file() and not _is_reparse(common_file):
                        try:
                            rel = common_file.read_text(encoding="utf-8").strip()
                            if rel:
                                common_path = (cand_dir / rel).resolve()
                                if not _is_reparse(common_path) and common_path.is_dir():
                                    cand_dir = common_path
                        except OSError:
                            pass
                    git_dir = cand_dir
    if git_dir is None:
        return None
    cand = git_dir / "chaos-engine"
    return cand if cand.is_dir() and not _is_reparse(cand) else None


def clear_stale_install_failure_artifacts(
    project: Path,
    *,
    keep_backup: bool = False,
) -> None:
    """Drop prior failure handoffs, session logs, and superseded install backups after healthy install."""
    proj = Path(project)
    state = proj / ".chaos-engine-state"
    if _is_reparse(state):
        return
    try:
        if state.is_dir():
            patterns = (
                "agent-prompt*.md",
                "heal-handoff*.md",
                "official-self-heal-handoff*.md",
                "failure-report*.txt",
                "install-trace-*.json",
                "doctor-failure.json",
                "install-console.log",
                "install-rollback.json",
            )
            for pattern in patterns:
                for path in state.glob(pattern):
                    try:
                        if _is_reparse(path) or not path.is_file():
                            continue
                        path.unlink()
                    except OSError:
                        continue
            logs_dir = state / "logs"
            if logs_dir.is_dir() and not _is_reparse(logs_dir):
                for log_file in logs_dir.glob("install-*.log"):
                    try:
                        if _is_reparse(log_file) or not log_file.is_file():
                            continue
                        log_file.unlink()
                    except OSError:
                        continue
                try:
                    if not any(logs_dir.iterdir()):
                        logs_dir.rmdir()
                except OSError:
                    pass
            if not keep_backup:
                backups_dir = state / "install-backups"
                if backups_dir.is_dir() and not _is_reparse(backups_dir):
                    for child in list(backups_dir.iterdir()):
                        _rmtree_best_effort(child)
    except OSError:
        pass
    if not keep_backup:
        try:
            for core_bak in proj.glob(".chaos-engine.backup*"):
                # Preserve committed rollback generation (used by install rollback) while sweeping
                # stale rotation leftovers (.old/.next) and incomplete .chaos-engine.backup dirs.
                if (
                    core_bak.name == ".chaos-engine.backup"
                    and core_bak.is_dir()
                    and not _is_reparse(core_bak)
                    and (core_bak / "manifest.json").is_file()
                ):
                    continue
                _rmtree_best_effort(core_bak)
        except OSError:
            pass
        chaos_git = _resolve_git_common_chaos_dir(proj)
        if chaos_git is not None:
            sqlite_ok = (chaos_git / "mempalace" / "sqlite_exact.sqlite3").is_file()
            if sqlite_ok:
                for prev in chaos_git.glob("mempalace.previous-*"):
                    _rmtree_best_effort(prev)


INSTALL_ROLLBACK_RELATIVE = ".chaos-engine-state/install-rollback.json"


def installed_core_commit(project: Path) -> str | None:
    """Read the installed core commit straight from `.chaos-engine/manifest.json`."""
    raw = _regular_file_bytes(Path(project) / ".chaos-engine" / "manifest.json")
    if raw is None:
        return None
    try:
        manifest = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    source = manifest.get("source") if isinstance(manifest, dict) else None
    commit = source.get("commit") if isinstance(source, dict) else None
    return commit if isinstance(commit, str) and COMMIT.fullmatch(commit) else None


def record_install_rollback(project: Path, requested: str, restored: str) -> None:
    """Persist a verify-failure rollback so status/doctor can name it (#6338)."""
    target = Path(project) / INSTALL_ROLLBACK_RELATIVE
    try:
        if _is_reparse(target.parent) or _is_reparse(target):
            return
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(
                {
                    "schemaVersion": 1,
                    "status": "rolled-back",
                    "requestedCommit": requested,
                    "restoredCommit": restored,
                },
                sort_keys=True,
            )
            + "\n",
            encoding="utf-8",
        )
    except OSError:
        # Best-effort evidence; the failure output still names the rollback.
        return


def install_rollback_summary(error: BaseException) -> str | None:
    """One line saying a failed install rolled the core back, and to which commit."""
    restored = getattr(error, "rolled_back_to", None)
    if not isinstance(restored, str) or COMMIT.fullmatch(restored) is None:
        return None
    requested = getattr(error, "rolled_back_from", None)
    requested_text = (
        f"requested core {requested[:12]}"
        if isinstance(requested, str) and COMMIT.fullmatch(requested)
        else "the new core"
    )
    return (
        f"Rolled back: {requested_text} was not kept; the previous core "
        f"{restored[:12]} is installed again, so status/doctor report {restored[:12]}."
    )


def _inexact_prior_rollback(error: BaseException) -> bool:
    """True when rollback cannot restore an exact prior receipt."""
    return isinstance(error, ValueError) and "no exact prior" in str(error)


def write_heal_handoff(
    project: Path,
    fields: dict[str, str],
    issue_url: str,
    *,
    session_id: str | None = None,
) -> Path:
    target = Path(project) / HEAL_HANDOFF_RELATIVE
    target.parent.mkdir(parents=True, exist_ok=True)
    session_rel = (
        f".chaos-engine-state/heal-handoff-{session_id}.md"
        if session_id
        else HEAL_HANDOFF_RELATIVE
    )
    existing = [
        rel
        for rel in present_state_artifacts(project, session_id=session_id)
        if rel not in {HEAL_HANDOFF_RELATIVE, session_rel}
    ]
    listed = [HEAL_HANDOFF_RELATIVE, *([session_rel] if session_rel != HEAL_HANDOFF_RELATIVE else []), *existing]
    cause = str(fields.get("cause") or "").strip()
    fix_next = str(fields.get("fix_next") or "").strip()
    lines = [
        "# Heal handoff",
        "",
        "The portable core is installed. Continue with one agent step.",
        "",
        f"Issue: {issue_url}",
        "",
        f"Error code: {fields.get('error_code', '')}",
        f"Failed phase: {fields.get('failed_phase', '')}",
        f"Unhealthy: {fields.get('unhealthy', '')}",
        f"Doctor details: {fields.get('doctor_details', '')}",
        f"Doctor: `{fields.get('doctor_command', '')}`",
    ]
    if cause:
        lines.extend(["", f"Cause: {cause}"])
    if fix_next:
        lines.extend(["", f"Fix-next: {fix_next}"])
    lines.extend(
        [
            "",
            "Local artifacts:",
            "",
            *[f"- `{rel}`" for rel in listed],
            "",
            "Do not rerun the install one-liner unless `.chaos-engine/install.py` is missing.",
            "",
            INSTALLER_ISSUE_AUTHORITY,
            "",
        ]
    )
    try:
        text = redact("\n".join(lines), root=project)
    except Exception:
        text = "redaction failed; artifact withheld"
    if not text.endswith("\n"):
        text += "\n"
    target.write_text(text, encoding="utf-8")
    if session_id:
        session_target = session_heal_handoff_path(project, session_id)
        session_target.parent.mkdir(parents=True, exist_ok=True)
        session_target.write_text(text, encoding="utf-8")
    return target


def source_tree_url(repository: str, commit: str, *, root_layout: bool) -> str:
    """Source link printed after layout resolution. Root layout has no ``/chaos-engine`` segment."""
    url = f"https://github.com/{repository}/tree/{commit}"
    if not root_layout:
        url = f"{url}/chaos-engine"
    return url


# install.sh copies this file alone and draws the header before the repository
# download, so the sibling VERSION file is not there yet. Keep this equal to VERSION.
_EMBEDDED_VERSION = "2.0.0"

_MAJOR_VERSION = 1
_LAUNCH_VERSION = "2.0.0"
_DERIVED_VERSION_ENV = "CHAOS_ENGINE_DERIVED_VERSION"
_COMMIT_VERSION_RE = re.compile(r"^[1-9]\d*\.\d{8}\.\d+$")
_EXTERNAL_DERIVED_VERSION: str | None = None
_DERIVED_VERSION_FROM_STARTUP = False
_DERIVED_VERSION_STATE_STACK: list[tuple[str | None, bool]] = []


def valid_commit_version(value: object) -> bool:
    """Fail-closed check for ``<major>.<YYYYMMDD>.<index>`` versions."""
    if not isinstance(value, str):
        return False
    match = _COMMIT_VERSION_RE.fullmatch(value.strip())
    if match is None:
        return False
    text = value.strip().split(".")
    try:
        dt.date(int(text[1][:4]), int(text[1][4:6]), int(text[1][6:8]))
    except ValueError:
        return False
    return True


def derived_version_override() -> str | None:
    """A propagated derived version, or None when the override is absent/invalid."""
    value = (os.environ.get(_DERIVED_VERSION_ENV) or "").strip()
    return value if valid_commit_version(value) else None


def derive_commit_version(root: Path, *, major: int = _MAJOR_VERSION, ref: str = "HEAD") -> str:
    """``<major>.<UTC YYYYMMDD>.<0-based first-parent index on that UTC day>``.

    Self-contained stdlib equivalent of scripts/ci/ce_version.py: install.sh
    downloads bootstrap.py on its own, with no sibling scripts or packages.
    """
    if major == _MAJOR_VERSION:
        pin = _version_file_text(root)
        if pin == _LAUNCH_VERSION or pin.startswith("2."):
            major = 2
    if major < 1:
        raise ValueError("major must be >= 1")
    git = shutil.which("git")
    if git is None:
        raise ValueError("git is unavailable")
    env = {**os.environ, "TZ": "UTC"}

    def git_output(*arguments: str) -> tuple[int, str]:
        completed = subprocess.run(  # nosec B603 B607 - fixed argv, no shell.
            [git, "-C", str(root), *arguments],
            capture_output=True,
            text=True,
            check=False,
            env=env,
            timeout=15,
        )
        return completed.returncode, (completed.stdout or "").strip()

    status, shallow = git_output("rev-parse", "--is-shallow-repository")
    if status == 0 and shallow == "true":
        raise ValueError("shallow checkout has no reliable first-parent history")
    status, shown = git_output("show", "-s", "--format=%ct", ref)
    if status != 0 or not shown:
        raise ValueError("git show failed for the requested ref")
    target_day = f"{dt.datetime.fromtimestamp(int(shown), dt.timezone.utc):%Y%m%d}"
    status, log = git_output("log", "--first-parent", "--format=%ct", ref)
    if status != 0:
        raise ValueError("git log failed for the requested ref")
    same_day = 0
    for line in log.splitlines():
        if not line.strip():
            continue
        day = f"{dt.datetime.fromtimestamp(int(line.strip()), dt.timezone.utc):%Y%m%d}"
        if day < target_day:
            break
        if day == target_day:
            same_day += 1
    index = same_day - 1
    if index < 0:
        raise ValueError(f"no commit on {target_day} for {ref}")
    return f"{major}.{target_day}.{index}"


def commit_version_or_none(root: Path, ref: str = "HEAD") -> str | None:
    """Derive a commit version, or None for shallow/non-git/unreadable history."""
    try:
        value = derive_commit_version(root, ref=ref)
    except (ValueError, OSError, subprocess.TimeoutExpired):
        return None
    return value if valid_commit_version(value) else None


def _version_file_text(root: Path) -> str:
    try:
        return (Path(root) / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _directory_is_git_root(root: Path) -> bool:
    """True only when ``root`` itself is the work tree. A parent repo does not count."""
    git = shutil.which("git")
    if not git:
        return False
    try:
        completed = subprocess.run(  # nosec B603 B607 - fixed argv, no shell.
            [git, "-C", str(root), "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            check=False,
            timeout=15,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    if completed.returncode != 0:
        return False
    try:
        return Path((completed.stdout or "").strip()).resolve() == Path(root).resolve()
    except OSError:
        return False


def _repo_is_shallow(root: Path) -> bool:
    """True for a shallow clone, whose first-parent history cannot index HEAD."""
    git_path = Path(root) / ".git"
    try:
        if git_path.is_dir():
            return (git_path / "shallow").is_file()
        if git_path.is_file():
            line = git_path.read_text(encoding="utf-8").strip()
            if not line.startswith("gitdir:"):
                return False
            raw = Path(line.split(":", 1)[1].strip())
            git_dir = raw if raw.is_absolute() else (Path(root) / raw).resolve()
            return (git_dir / "shallow").is_file()
    except OSError:
        return False
    return False


def _local_git_version(root: Path) -> str | None:
    """``derive(HEAD)`` when ``root`` itself is a full-history git work tree, else None."""
    if not _directory_is_git_root(root) or _repo_is_shallow(root):
        return None
    return commit_version_or_none(Path(root))


def _manifest_stamp(root: Path) -> str:
    """Install-time ``manifest.json`` ``source.version`` of an overlay, else empty (#475)."""
    try:
        document = json.loads((Path(root) / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        return ""
    source = document.get("source") if isinstance(document, dict) else None
    version = source.get("version") if isinstance(source, dict) else None
    if valid_commit_version(version) or (isinstance(version, str) and version.strip() == _LAUNCH_VERSION):
        return version.strip()
    return ""


def startup_commit_version() -> str | None:
    """Version of the checkout running bootstrap, before any network access.

    Only a full-history git root knows its own version (``derive(HEAD)``).
    A sibling VERSION file is a fallback label, not a startup version: it
    may be a stale committed pin (#475), and propagating it as the derived
    override would let it beat the remote derivation. ``git show``/``git log``
    are purely local, so offline installs launched from a checkout still know
    their own version. ``CHAOS_ENGINE_OFFLINE`` only blocks the network
    derivation in ``derive_remote_commit_version``.
    """
    return _local_git_version(checkout_root())


def _iso_day(value: object) -> str | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        moment = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=dt.timezone.utc)
    return f"{moment.astimezone(dt.timezone.utc):%Y%m%d}"


def _commit_stamp(commit: object) -> str | None:
    """Committer ISO timestamp (matches ``git show --format=%ct``), falling back to author."""
    if not isinstance(commit, dict):
        return None
    for role in ("committer", "author"):
        actor = commit.get(role)
        if isinstance(actor, dict):
            date = actor.get("date")
            if isinstance(date, str) and date:
                return date
    return None


def _count_remote_same_day(listing: list[object], sha: str, day: str) -> int | None:
    """Count same-day first-parent commits up to and including ``sha``.

    GitHub's ``/commits?sha=<sha>`` endpoint returns commits newest-first so
    ``sha`` is normally ``listing[0]``. When ``parents`` links are present, walk
    the first-parent chain (matching ``git log --first-parent``) so merge commits
    do not inflate the daily index. When minimal fixtures omit ``parents``, count
    all same-day entries from ``sha`` onward (or up to ``sha`` if oldest-first).
    """
    entries = [item for item in listing if isinstance(item, dict) and isinstance(item.get("sha"), str)]
    by_sha = {str(item["sha"]): item for item in entries}
    target = by_sha.get(sha)
    if target is None or _iso_day(_commit_stamp(target.get("commit"))) != day:
        return None
    has_parents = any(isinstance(item.get("parents"), list) and item.get("parents") for item in entries)
    if has_parents:
        count = 0
        current = sha
        seen: set[str] = set()
        while current and current not in seen:
            if current not in by_sha:
                # A full API page means the walk can end before reaching the
                # previous day. Counting only the page would under-index (#253).
                return None if len(entries) >= 100 else count
            seen.add(current)
            item = by_sha[current]
            if _iso_day(_commit_stamp(item.get("commit"))) != day:
                break
            count += 1
            parents = item.get("parents")
            if isinstance(parents, list) and parents and isinstance(parents[0], dict):
                nxt = parents[0].get("sha")
                current = nxt if isinstance(nxt, str) else ""
            else:
                break
        return count
    same_day = [item for item in entries if _iso_day(_commit_stamp(item.get("commit"))) == day]
    return len(same_day)


def _remote_version_headers() -> dict[str, str]:
    """Bearer only for GITHUB_TOKEN or GH_TOKEN. The token is never logged."""
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "chaosengine-harness-installer",
    }
    token = (os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _next_link(header: str) -> str:
    for part in (header or "").split(","):
        if 'rel="next"' in part:
            return part.split(";", 1)[0].strip().strip("<>")
    return ""


def _load_github_json(opener, url: str) -> tuple[object, str]:
    request = urllib.request.Request(url, headers=_remote_version_headers())
    with opener(request, timeout=60) as response:
        payload = response.read()
        link = ""
        hdrs = getattr(response, "headers", None)
        if hdrs is not None:
            link = hdrs.get("Link") or hdrs.get("link") or ""
        if not link and callable(getattr(response, "getheader", None)):
            link = response.getheader("Link") or ""
    return json.loads(payload.decode("utf-8")), str(link)


def derive_remote_commit_version(
    repository: str, ref: str, *, major: int = _MAJOR_VERSION, fetcher=None
) -> str | None:
    """Commit-date version from GitHub metadata; None on any offline/invalid reply.

    Looks back 24 hours so the previous UTC day's boundary commit is in the
    window, and follows Link rel=next for at most 3 pages. A bearer token is
    attached only when GITHUB_TOKEN or GH_TOKEN is set, and it is never logged.
    """
    if major < 1:
        return None
    try:
        normalized = normalize_repository(repository)
        components = normalized.split("/")
        if (
            REPOSITORY.fullmatch(normalized) is None
            or len(components) != 2
            or any(component in {".", ".."} for component in components)
        ):
            return None
        if COMMIT.fullmatch(ref) is None and not valid_branch(ref):
            return None
        opener = urllib.request.urlopen if fetcher is None else fetcher
        base = f"https://api.github.com/repos/{normalized}"
        document, _commit_link = _load_github_json(
            opener, f"{base}/commits/{urllib.parse.quote(ref, safe='')}"
        )
        if not isinstance(document, dict):
            return None
        sha = document.get("sha")
        if not isinstance(sha, str) or COMMIT.fullmatch(sha) is None:
            return None
        stamp = _commit_stamp(document.get("commit"))
        day = _iso_day(stamp)
        if day is None or not isinstance(stamp, str):
            return None
        start = dt.datetime(int(day[:4]), int(day[4:6]), int(day[6:8]), tzinfo=dt.timezone.utc)
        start = start - dt.timedelta(hours=24)
        since = f"{start:%Y-%m-%dT%H:%M:%SZ}"
        query = (
            f"since={urllib.parse.quote(since, safe=':-')}"
            f"&until={urllib.parse.quote(stamp, safe=':-')}"
            f"&sha={sha}&per_page=100"
        )
        url = f"{base}/commits?{query}"
        listing: list[object] = []
        count: int | None = None
        for _page in range(3):
            page, link = _load_github_json(opener, url)
            if not isinstance(page, list):
                return None
            listing.extend(page)
            count = _count_remote_same_day(listing, sha, day)
            if count is not None:
                break
            url = _next_link(link)
            if not url:
                return None
        if count is None or count < 1:
            return None
        value = f"{major}.{day}.{count - 1}"
        return value if valid_commit_version(value) else None
    except Exception:  # nosec B110 - an advisory version never fails the install.
        return None


def product_version_info(source_root: Path | None = None) -> tuple[str, bool]:
    """``(version, is_fallback)``. Fallback is the static pin, surfaced separately."""
    root = Path(source_root) if source_root is not None else checkout_root()
    static = _version_file_text(root)
    if static and not valid_commit_version(static):
        return static, False
    override = derived_version_override()
    if override:
        return override, False
    local = _local_git_version(root)
    if local:
        return local, False
    stamped = _manifest_stamp(root)
    if stamped:
        return stamped, False
    return (static or _EMBEDDED_VERSION), True


def product_version(source_root: Path | None = None) -> str:
    """Version string shown by this bootstrap (#253 scheme, #475 precedence).

    1. A non-empty legacy (non commit-date) VERSION stays authoritative.
    2. The version derived for the commit being installed wins: the
       propagated override (GitHub metadata or the startup derivation), then
       ``derive(HEAD)`` when ``root`` is a full-history git root.
    3. An installed overlay's manifest stamp (derived at install time).
    4. Only then the payload VERSION, then the embedded copy, as an offline
       fallback. A stale pin never beats a derivation.
    """
    return product_version_info(source_root)[0]


def brand_lockup() -> str:
    """Plain-text wordmark. The symbol is the scanned mark, not this line."""
    version = product_version()
    return f"ChaosEngine  chaosengine-harness {version}".rstrip()


def identity_line(*, version: str, repository: str = "", ref: str = "", sha: str = "") -> str:
    """One line for ASCII, ``TERM=dumb``, and terminals under 60 columns."""
    text = f"[ChaosEngine {version}]".rstrip()
    if repository and ref:
        text += f" {repository}@{ref}"
    elif repository:
        text += f" {repository}"
    if sha:
        text += f" ({sha[:12]})"
    return text


_ANSI_CSI_OSC_RE = re.compile(
    r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)"
)


def strip_ansi_and_controls(text: str) -> str:
    """Strip ANSI CSI/OSC sequences and non-printable C0/C1 control characters."""
    clean = _ANSI_CSI_OSC_RE.sub("", text)
    return "".join(ch for ch in clean if ch >= " " or ch in "\t\n")


def _truncate_ansi_cells(text: str, width: int, *, unicode: bool) -> str:
    """Truncate ``text`` to ``width`` visible cells while preserving CSI/OSC spans."""
    if width <= 0:
        return ""
    plain = strip_ansi_and_controls(text)
    if len(plain) <= width:
        return text
    suffix = "…" if unicode else "..."
    if len(suffix) > width:
        return suffix[:width]
    keep = max(0, width - len(suffix))
    out: list[str] = []
    vis_count = 0
    open_sgr = False
    pos = 0
    length = len(text)
    while pos < length:
        match = _ANSI_CSI_OSC_RE.match(text, pos)
        if match is not None:
            token = match.group(0)
            out.append(token)
            if token.startswith("\x1b[") and token.endswith("m"):
                open_sgr = token not in {"\x1b[0m", "\x1b[m"}
            pos = match.end()
            continue
        ch = text[pos]
        pos += 1
        if ch < " " and ch not in "\t\n":
            continue
        if vis_count >= keep:
            break
        out.append(ch)
        vis_count += 1
    if open_sgr:
        out.append("\x1b[0m")
    out.append(suffix)
    return "".join(out)


def _fit_visible(line: str, width: int, *, unicode: bool) -> str:
    return _truncate_ansi_cells(line, width, unicode=unicode)


def brand_lines(
    *,
    width: int = 80,
    color: bool = False,
    unicode: bool = False,
    lockup: bool = True,
    truecolor: bool = False,
    color_level: str | None = None,
    repository: str = "",
    ref: str = "",
    sha: str = "",
    header: list[str] | None = None,
    show_mark: bool = True,
) -> list[str]:
    """Unified 9x15 half-block mark beside header at width >= 64, stacked at 32..63."""
    del lockup
    version = product_version()
    if not show_mark:
        rows = list(header or [])
        return [_fit_visible(row, width, unicode=unicode) for row in rows]
    if not unicode or width < 32:
        line = identity_line(version=version, repository=repository, ref=ref, sha=sha)
        return [_fit_visible(line, width, unicode=unicode)]
    if not color:
        level = "none"
    elif color_level in {"truecolor", "256", "16"}:
        level = color_level
    else:
        level = "truecolor" if truecolor else "16"
    table = BRAND_MARK_WIDE if width >= 64 else BRAND_MARK_STACK
    mark = paint_mark_lines(table, level=level)
    mark_width = len(table[0][0])
    word = f"ChaosEngine {version}".rstrip()
    rights = [word]
    if header:
        rights.extend(header)
    clear = mark_clear_space(table)
    gutter = "  "
    if width >= 64 and len(gutter) + mark_width + clear < width:
        gap = " " * clear
        budget = width - len(gutter) - mark_width - clear
        top_pad = max(0, (len(mark) - len(rights)) // 2)
        lines = []
        for index, left in enumerate(mark):
            right_index = index - top_pad
            if 0 <= right_index < len(rights):
                lines.append(gutter + left + gap + _fit_visible(rights[right_index], budget, unicode=True))
            else:
                lines.append(gutter + left)
        for extra in rights[len(mark) - top_pad:]:
            lines.append(" " * (len(gutter) + mark_width) + gap + _fit_visible(extra, budget, unicode=True))
        return lines
    lines = [*mark, word, *(header or [])]
    return [_fit_visible(line, width, unicode=True) for line in lines]


def _component_blocks_health(value: object) -> bool:
    if not isinstance(value, dict):
        return False
    status = value.get("status")
    if status in {"healthy", "compatible-legacy", "sync-advisory"}:
        return False
    impact = value.get("taskImpact")
    if impact == "optional" and status in {"absent", "degraded", "skipped"}:
        return False
    if status == "degraded":
        return value.get("severity") == "error" or value.get("escalates") is True
    return impact == "required"


def observed_blocking_components(components: object) -> tuple[tuple[str, str], ...]:
    """Keep only bounded, path-free status labels for a failed upgrade report."""
    if not isinstance(components, dict):
        return ()
    result: list[tuple[str, str]] = []
    for name, value in components.items():
        status = value.get("status") if isinstance(value, dict) else None
        if (
            not isinstance(name, str)
            or not isinstance(status, str)
            or re.fullmatch(r"[a-z][a-z0-9-]{0,63}", name) is None
            or re.fullmatch(r"[a-z][a-z0-9-]{0,63}", status) is None
            or not _component_blocks_health(value)
        ):
            continue
        result.append((name, status))
        if len(result) == 32:
            break
    return tuple(sorted(result))


def observed_blocking_component_details(components: object) -> tuple[tuple[str, str], ...]:
    """Keep only fixed outcome codes for required failed upgrade components."""
    if not isinstance(components, dict):
        return ()
    result: list[tuple[str, str]] = []
    for name, value in components.items():
        detail = value.get("detail") if isinstance(value, dict) else None
        if (
            not isinstance(name, str)
            or not isinstance(detail, str)
            or re.fullmatch(r"[a-z][a-z0-9-]{0,63}", name) is None
            or re.fullmatch(r"[a-z][a-z0-9-]{0,63}", detail) is None
            or not _component_blocks_health(value)
        ):
            continue
        result.append((name, detail))
        if len(result) == 32:
            break
    return tuple(sorted(result))


def _required_install_unhealthy(doctor: dict[str, object]) -> bool:
    if not isinstance(doctor, dict):
        return False
    escalating = doctor.get("escalatingChecks")
    if isinstance(escalating, list) and any(
        isinstance(item, dict) and item.get("name") for item in escalating
    ):
        return True
    components = doctor.get("components")
    if isinstance(components, dict):
        if any(_component_blocks_health(value) for value in components.values()):
            return True
        if doctor.get("status") in {"recovery-required", "broken", "failed", "invalid"}:
            for value in components.values():
                if (
                    isinstance(value, dict)
                    and value.get("taskImpact") == "required-when-indexed"
                    and value.get("status") in {"degraded", "recovery-required", "broken", "failed", "invalid"}
                ):
                    return True
    for key in ("kernel", "hosts", "dependencies"):
        item = doctor.get(key)
        if isinstance(item, dict) and item.get("status") not in {None, "healthy", "absent"}:
            return True
    return False


def wants_maven_tools(project: Path, *, skip_tools: bool, requested: bool) -> bool:
    if skip_tools:
        return False
    return requested or (Path(project) / "pom.xml").is_file()


class InstallCancelled(RuntimeError):
    """Raised before an operation when interactive confirmation is declined."""


class InstallHealthError(RuntimeError):
    """Preserve bounded doctor context for recovery output."""

    def __init__(self, phase: str, doctor: dict[str, object]):
        """Capture the failed phase and names of unhealthy components."""
        components = doctor.get("components", {})
        unhealthy = tuple(
            name
            for name, value in components.items()
            if _component_blocks_health(value)
        ) if isinstance(components, dict) else ()
        cli = "py -3" if os.name == "nt" else "python3"
        blocker_text = ""
        try:
            rows = doctor_blocker_rows(doctor)
        except Exception:
            rows = []
        if rows:
            blocker_text = "; ".join(
                f"{row['name']} ({row['reason']})" for row in rows if row.get("name")
            )
        if unhealthy or blocker_text:
            detail = ", ".join(unhealthy)
            extra = f" Blockers: {blocker_text}." if blocker_text else ""
            shown = f" (unhealthy: {detail})." if detail else ""
            super().__init__(
                f"ChaosEngine doctor did not report a healthy installation"
                f"{shown}{extra} Run: {cli} .chaos-engine/install.py doctor "
                f"--project . --json"
            )
        else:
            super().__init__(
                "ChaosEngine doctor did not report a healthy installation. "
                f"Run: {cli} .chaos-engine/install.py doctor --project . --json"
            )
        self.phase = phase
        self.unhealthy = unhealthy
        commit = doctor.get("commit")
        self.observed_commit = commit if isinstance(commit, str) and COMMIT.fullmatch(commit) else None
        self.observed_components = observed_blocking_components(components)
        self.observed_component_details = observed_blocking_component_details(components)
        self.doctor = doctor if isinstance(doctor, dict) else {}



def safe_command_trace(command: list[str] | tuple[str, ...]) -> str:
    """Format a command for installer traces without leaking secret-looking values."""
    redacted: list[str] = []
    secret = re.compile(
        r"(?i)(token|secret|password|passwd|api[_-]?key|authorization|bearer)\s*[=:]\s*\S+"
    )
    hexish = re.compile(r"^[0-9a-fA-F]{32,}$")
    for part in command:
        value = str(part)
        if secret.search(value):
            value = secret.sub(
                lambda match: match.group(0).split("=", 1)[0].split(":", 1)[0] + "=***",
                value,
            )
        elif hexish.fullmatch(value):
            value = "***"
        redacted.append(value)
    return " ".join(shlex.quote(item) for item in redacted)


_ANSI_VISIBLE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][\s\S]*?(?:\x07|\x1b\\)")
_LIVE_REPORTERS: list["InstallReporter"] = []
_LIVE_SIGNALS: dict[int, object] = {}
_LIVE_SIGNAL_CLEANUPS: list[object] = []
_LIVE_EXCEPTHOOK = None
_LIVE_HOOKS = False
_RAIL_INDENT = "      "


def register_live_signal_cleanup(callback) -> None:
    """Register an idempotent cleanup callback across bootstrap and dynamically loaded installer modules."""
    if not callable(callback):
        return
    if callback not in _LIVE_SIGNAL_CLEANUPS:
        _LIVE_SIGNAL_CLEANUPS.append(callback)
    shared = sys.__dict__.setdefault("_ce_live_signal_cleanups", [])
    if callback not in shared:
        shared.append(callback)


def _signal_user_state_dir() -> Path:
    override = os.environ.get("CHAOS_ENGINE_STATE_DIR", "").strip()
    if override:
        return Path(os.path.expandvars(os.path.expanduser(override)))
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA", "").strip()
        root = Path(os.path.expandvars(os.path.expanduser(base))) if base else Path.home() / "AppData" / "Local"
        return root / "chaos-engine" / "state"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "chaos-engine" / "state"
    xdg = os.environ.get("XDG_STATE_HOME", "").strip()
    root = Path(os.path.expandvars(os.path.expanduser(xdg))) if xdg else Path.home() / ".local" / "state"
    return root / "chaos-engine"


def _record_signal_trace(signum: int) -> None:
    """Persist structured signal diagnostics before process termination."""
    try:
        sig_name = signal.Signals(signum).name
    except (ValueError, AttributeError):
        sig_name = f"SIG{signum}"
    for reporter in reversed(_LIVE_REPORTERS):
        phase = getattr(reporter, "current_operation", None)
        if not phase:
            in_flight = getattr(reporter, "_in_flight", ())
            phase = in_flight[-1] if in_flight else None
        substep = getattr(reporter, "detail", None)
        cause = f"interrupted by {sig_name}"
        if phase:
            cause += f" during {phase}"
        if substep:
            cause += f" ({substep})"
        result = {
            "status": "interrupted",
            "signal": sig_name,
            "exitCode": 128 + signum,
            "activePhase": str(phase or ""),
            "activeSubstep": str(substep or ""),
            "cause": cause,
        }
        traces = list(getattr(reporter, "traces", ()) or ())
        user_scope = bool(getattr(reporter, "user_scope", False))
        project_root = getattr(reporter, "project_root", None)
        trace_path = getattr(reporter, "trace_path", None)
        try:
            if user_scope:
                target = _signal_user_state_dir() / "install-trace.json"
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(
                    json.dumps({"result": result, "trace": traces}, sort_keys=True) + "\n",
                    encoding="utf-8",
                )
                continue
            writer = globals().get("write_install_trace")
            if project_root and callable(writer):
                writer(Path(project_root), result, traces)
                continue
            if trace_path:
                target = Path(trace_path)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(
                    json.dumps({"result": result, "trace": traces}, sort_keys=True) + "\n",
                    encoding="utf-8",
                )
        except Exception:
            pass


def fit_visible_cells(text: str, width: int, *, unicode: bool) -> str:
    """Truncate to ``width`` visible cells while preserving ANSI CSI/OSC sequences."""
    return _truncate_ansi_cells(text, width, unicode=unicode)


def _shutdown_live_reporters() -> None:
    for reporter in reversed(_LIVE_REPORTERS):
        reporter._remove_stderr_proxy()
        reporter._restore_cursor()


def _disarm_live_hooks() -> None:
    global _LIVE_EXCEPTHOOK, _LIVE_HOOKS
    if not _LIVE_HOOKS:
        return
    if _LIVE_EXCEPTHOOK is not None:
        sys.excepthook = _LIVE_EXCEPTHOOK
        _LIVE_EXCEPTHOOK = None
    for signum, previous in list(_LIVE_SIGNALS.items()):
        try:
            signal.signal(signum, previous)
        except (ValueError, OSError):
            pass
    _LIVE_SIGNALS.clear()
    try:
        atexit.unregister(_shutdown_live_reporters)
    except (ValueError, TypeError):
        pass
    _LIVE_HOOKS = False


def _on_live_exception(exc_type, exc, tb) -> None:
    if exc_type is KeyboardInterrupt:
        _shutdown_live_reporters()
    hook = _LIVE_EXCEPTHOOK
    if hook is not None:
        hook(exc_type, exc, tb)


def _on_live_signal(signum: int, frame) -> None:
    _record_signal_trace(signum)
    _shutdown_live_reporters()
    shared = list(sys.__dict__.get("_ce_live_signal_cleanups") or ())
    seen: list[object] = []
    for cleanup in [*_LIVE_SIGNAL_CLEANUPS, *shared]:
        if cleanup in seen:
            continue
        seen.append(cleanup)
        try:
            cleanup()
        except Exception:
            pass
    snap_cleanup = globals().get("_cleanup_live_snapshots")
    if callable(snap_cleanup) and snap_cleanup not in seen:
        try:
            snap_cleanup()
        except Exception:
            pass
    previous = _LIVE_SIGNALS.get(signum, signal.SIG_DFL)
    _disarm_live_hooks()
    if callable(previous) and previous not in {signal.SIG_DFL, signal.SIG_IGN}:
        previous(signum, frame)
        return
    if signum == signal.SIGINT:
        raise KeyboardInterrupt
    signal.signal(signum, signal.SIG_DFL)
    os.kill(os.getpid(), signum)


def _arm_live_reporter(reporter: "InstallReporter") -> None:
    global _LIVE_EXCEPTHOOK, _LIVE_HOOKS
    if reporter not in _LIVE_REPORTERS:
        _LIVE_REPORTERS.append(reporter)
    if _LIVE_HOOKS:
        return
    _LIVE_HOOKS = True
    _LIVE_EXCEPTHOOK = sys.excepthook
    sys.excepthook = _on_live_exception
    atexit.register(_shutdown_live_reporters)
    if threading.current_thread() is not threading.main_thread():
        return
    for signum in (signal.SIGINT, signal.SIGTERM):
        try:
            _LIVE_SIGNALS[signum] = signal.getsignal(signum)
            signal.signal(signum, _on_live_signal)
        except (ValueError, OSError):
            pass


def _release_live_reporter(reporter: "InstallReporter") -> None:
    if reporter in _LIVE_REPORTERS:
        _LIVE_REPORTERS.remove(reporter)
    if not _LIVE_REPORTERS:
        _disarm_live_hooks()


class _StderrProxy:
    """Line-buffered stderr stand-in. One note, then the frame is drawn again."""

    def __init__(self, reporter: "InstallReporter", original) -> None:
        self._reporter = reporter
        self._original = original
        self._pending = ""

    def write(self, data) -> int:
        text = data if isinstance(data, str) else str(data)
        lines: list[str] = []
        with self._reporter._lock:
            if self._reporter._in_note:
                return self._original.write(data)
            self._pending += text
            while "\n" in self._pending:
                line, self._pending = self._pending.split("\n", 1)
                if line.strip():
                    lines.append(line)
        for line in lines:
            self._reporter.note(line)
        return len(text)

    def flush(self) -> None:
        pending_line: str | None = None
        with self._reporter._lock:
            if self._pending.strip() and not self._reporter._in_note:
                pending_line = self._pending
                self._pending = ""
        if pending_line is not None:
            self._reporter.note(pending_line)
        flush = getattr(self._original, "flush", None)
        if callable(flush):
            flush()

    def isatty(self) -> bool:
        fn = getattr(self._original, "isatty", None)
        try:
            return bool(fn()) if callable(fn) else False
        except (OSError, ValueError):
            return False

    @property
    def encoding(self):
        return getattr(self._original, "encoding", None) or "utf-8"

    def fileno(self):
        fn = getattr(self._original, "fileno", None)
        if callable(fn):
            return fn()
        raise OSError("stderr has no fileno")


def _format_scope_label(scope: str) -> str:
    return {
        "user": "user-scoped (global)",
        "project": "project-scoped",
        "both": "project + user-scoped",
    }.get(scope, scope)


class InstallReporter:
    """Dependency-free installer status renderer; UX always goes to stderr."""

    def __init__(self, *, stream=None, clock=time.monotonic, environ=None, session_id: str | None = None):
        """Initialize reporting against the supplied output stream and clock."""
        self.stream = sys.stderr if stream is None else stream
        self._env = os.environ if environ is None else environ
        self.session_id = session_id or make_install_session_id(self._env)
        self.clock = clock
        self.started = clock()
        self.completed_operations: list[str] = []
        self.remaining_operations: tuple[str, ...] = ()
        self._planned_total: int = 0
        self.current_operation: str | None = None
        self._in_flight: list[str] = []
        self._elapsed_as_current: dict[str, float] = {}
        self._completed_elapsed: dict[str, float] = {}
        self.history: list[tuple[float, str, str, float]] = []
        self.traces: list[tuple[float, str]] = []
        self.trace_count = 0
        self._current_started: float | None = None
        self.project_root: str | None = None
        self.trace_path: Path | None = None
        self.source_label: str | None = None
        self._download_total: int | None = None
        self._downloaded = 0
        self._download_samples = deque(maxlen=30)
        self.detail: str | None = None
        self.step_details: dict[str, str] = {}
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lines = 0
        self._cursor_hidden = False
        self._progress_shown = False
        self._stderr_proxy: _StderrProxy | None = None
        self._in_note = False
        self._caps = detect_capabilities(self.stream, self._env, vt=self._enable_windows_vt)
        self.mode = select_mode(tty=self._caps.tty, environ=self._env)
        self._tty = self.mode == "tty"
        # Auto colour follows tty mode. always and FORCE_COLOR also paint a pipe.
        # A failed Windows VT enable stays in _caps.color. JSON stays plain.
        # Cursor stays on a TTY, including when colour is off.
        self._color = (
            self.mode != "json"
            and self._caps.color != "none"
            and (self._tty or terminal_color_enabled(tty=False, environ=self._env))
        )
        self.cursor = self._tty and self._caps.cursor
        # JetBrains, tmux/screen, and very narrow panes duplicate cursor-up redraws.
        term_name = str(self._env.get("TERM") or "")
        if (
            self._env.get("TERM_PROGRAM") == "JetBrains-JediTerm"
            or bool(self._env.get("TMUX"))
            or term_name.startswith(("tmux", "screen"))
            or self._width() < 50
        ):
            self.cursor = False
        # Dim and bold are intensity, not colour. A TTY keeps them when colour
        # is off. Dumb, JSON, quiet, a failed VT enable, and a plain log do not.
        self._intensity = self.mode not in {"json", "quiet"} and (
            self._color or (self._tty and self._caps.cursor)
        )
        self._unicode = self._caps.unicode
        self._hyperlinks = self._tty and self._caps.hyperlinks
        self._verbose = verbose_enabled(self._env)
        self._frame = 0
        self._last_heartbeat: float | None = None
        self._last_progress_at = self.started
        self.failed_operation: str | None = None
        self._failed_at_index: int | None = None
        self._last_rendered_lines: list[str] | None = None
        self.failure_cause: str | None = None
        self.commit_label: str | None = None
        self.commit_full: str | None = None
        self._commit_logged = False
        self._log_header_sent = False
        self.user_scope: bool = False
        self.scope: str | None = None

    def _stderr_is_tty(self) -> bool:
        if self._env.get("TERM") == "dumb":
            return False
        isatty = getattr(self.stream, "isatty", None)
        if callable(isatty):
            return bool(isatty())
        try:
            return self.stream is sys.stderr and os.isatty(2)
        except (AttributeError, OSError, ValueError):
            return False

    def announce(self, project: Path, repository: str, branch: str) -> None:
        self.project_root = str(Path(project).resolve())
        self.trace_path = install_trace_path(Path(project).resolve())
        self.source_label = f"{repository}@{branch}"
        _arm_live_reporter(self)
        if self._env.get("CHAOS_ENGINE_QUIET") == "1":
            return
        if self.cursor:
            with self._lock:
                self._render_locked()
        else:
            self._emit_log_header()

    def note_substep(self, operation: str, detail: str) -> None:
        text = " ".join(str(detail).split())
        if not text:
            return
        with self._lock:
            now = self.clock()
            self._last_progress_at = now
            self.step_details[operation] = text
            self.traces.append((now - self.started, f"STEP {operation}: {text}"))
            self.trace_count += 1
            if self._env.get("CHAOS_ENGINE_QUIET") == "1":
                return
            if self.cursor:
                self._render_locked()
            elif self._verbose:
                self.stream.write(self._truncate(f"  {operation}: {text}") + "\n")
                self.stream.flush()

    def trace(self, message: str) -> None:
        with self._lock:
            self._last_progress_at = self.clock()
            self.traces.append((self.clock() - self.started, message))
            self.trace_count += 1
            if self._env.get("CHAOS_ENGINE_QUIET") == "1":
                return
            if self.cursor:
                self._render_locked()
            elif self._verbose:
                self.stream.write(self._truncate(f"  {message}") + "\n")
                self.stream.flush()

    def _enable_windows_vt(self) -> bool:
        return enable_windows_vt()

    def _encodable(self, value: str) -> bool:
        try:
            value.encode(getattr(self.stream, "encoding", None) or "utf-8")
            return True
        except (LookupError, UnicodeEncodeError):
            return False

    def _width(self) -> int:
        return max(20, shutil.get_terminal_size(fallback=(80, 24)).columns)

    def _truncate(self, value: str) -> str:
        if _commit_row_keeps_full_sha(value):
            return value
        width = self._width()
        if len(value) <= width:
            return value
        suffix = "…" if self._unicode else "..."
        return value[: max(0, width - len(suffix))] + suffix

    def _aligned_live_row(self, label: str, value: str, *, indent: str = "  ") -> str:
        plain = self._truncate(_align_report(label, value, indent=indent))
        prefix = f"{indent}{label:<10} "
        if not plain.startswith(prefix):
            return plain
        return _align_report(
            label,
            plain[len(prefix) :],
            color=self._color,
            intensity=self._intensity,
            indent=indent,
        )

    def _wrap(self, value: str) -> list[str]:
        return layout_lines(value, self._width(), hyperlinks=self._hyperlinks)

    def _duration(self, seconds: float) -> str:
        seconds = max(0, round(seconds))
        minutes, seconds = divmod(seconds, 60)
        return f"{minutes:02d}:{seconds:02d}"

    def _pause_current(self, now: float) -> None:
        if self.current_operation is None or self._current_started is None:
            return
        name = self.current_operation
        self._elapsed_as_current[name] = self._elapsed_as_current.get(name, 0.0) + max(
            0.0, now - self._current_started
        )
        self._current_started = None

    def start(
        self, operation: str, *, remaining: tuple[str, ...] | None = None,
        detail: str | None = None,
    ) -> None:
        with self._lock:
            now = self.clock()
            self._pause_current(now)
            if operation not in {
                "Download source",
                "Install tools",
                "Maven tools",
                "Provision dependencies",
                "Install Maven Tools",
            }:
                self._download_total = None
                self._downloaded = 0
                self._download_samples.clear()
            if remaining is not None:
                kept = tuple(
                    item
                    for item in self._in_flight
                    if item not in remaining
                    and item != operation
                    and item not in self.completed_operations
                )
                self.remaining_operations = kept + tuple(
                    item for item in remaining if item != operation
                )
            self.current_operation = operation
            if operation not in self._in_flight:
                self._in_flight.append(operation)
            if operation != "Roll back":
                self._planned_total = max(self._planned_total, len(self._operations()))
            self._current_started = now
            self._last_progress_at = now
            self.detail = detail
            _arm_live_reporter(self)
            if self._env.get("CHAOS_ENGINE_QUIET") == "1":
                return
            if not self.cursor:
                self._emit_log_header()
            if self.cursor:
                self._render_locked()
            is_alive = getattr(self._thread, "is_alive", None)
            if self.mode != "json" and (
                self._thread is None or (callable(is_alive) and not is_alive())
            ):
                thread_name = "chaos-engine-installer" if self.cursor else "chaos-engine-heartbeat"
                self._thread = threading.Thread(
                    target=self._ticker, name=thread_name, daemon=True
                )
                self._thread.start()

    def complete(self, operation: str, *, remaining: tuple[str, ...] = ()) -> None:
        with self._lock:
            now = self.clock()
            self._last_progress_at = now
            already = operation in self.completed_operations
            if self.current_operation == operation:
                self._pause_current(now)
                self.current_operation = None
            if operation in self._in_flight:
                self._in_flight.remove(operation)
            if not already:
                self.completed_operations.append(operation)
            self._completed_elapsed[operation] = self._elapsed_as_current.get(operation, 0.0)
            duration = self._completed_elapsed[operation]
            self.history.append((now - self.started, "PASS", operation, duration))
            self.traces.append((now - self.started, f"PASS {operation} ({self._duration(duration)})"))
            self.trace_count += 1
            self.remaining_operations = remaining
            self.detail = None
            if self._env.get("CHAOS_ENGINE_QUIET") == "1":
                return
            if self.cursor:
                self._render_locked()
            elif not already:
                sub = self.step_details.get(operation)
                suffix = f"  {sub}" if sub else ""
                self.stream.write(
                    f"{self._step_label(operation)}{self._style('DONE', 'ok')}  {operation}{suffix}\n"
                )
                self.stream.flush()

    @property
    def color_enabled(self) -> bool:
        """Whether this reporter paints ANSI color. Cursor is a separate TTY decision."""
        return self._color

    def enable_verbose(self) -> None:
        """Stream every trace line (`--verbose`)."""
        self._verbose = True

    def fail(self, cause: str | None = None) -> None:
        """Mark the running step failed so the last frame never says `running` (#6325)."""
        with self._lock:
            if cause and not (self.failed_operation and self.failure_cause):
                self.failure_cause = " ".join(str(cause).split())
            self._last_progress_at = self.clock()
            if self.failed_operation is not None:
                return
            operation = self.current_operation or (self._in_flight[-1] if self._in_flight else None)
            if operation is None:
                return
            self._pause_current(self.clock())
            if self.current_operation == operation:
                self.current_operation = None
            if operation in self._in_flight:
                self._in_flight.remove(operation)
            self.failed_operation = operation
            self._failed_at_index = len(self.completed_operations)
            self.history.append((self.clock() - self.started, "FAIL", operation, 0.0))
            self.traces.append((self.clock() - self.started, f"FAIL {operation}"))
            self.trace_count += 1
            if self._env.get("CHAOS_ENGINE_QUIET") == "1":
                self.stream.write(f"FAIL  {operation}\n")
                self.stream.flush()
                return
            if self.cursor:
                self._render_locked()
            else:
                self.stream.write(
                    f"{self._step_label(operation)}{self._style('FAIL', 'fail')}  {operation}\n"
                )
                self.stream.flush()

    def begin_download(self, total: int | None, *, detail: str | None = None) -> None:
        with self._lock:
            now = self.clock()
            self._last_progress_at = now
            self._download_total = total if isinstance(total, int) and total > 0 else None
            self._downloaded = 0
            self._download_samples.clear()
            self._download_samples.append((now, 0))
            if detail:
                self.detail = detail
            if self.cursor:
                self._render_locked()
            elif (
                self._download_total is not None
                and self._env.get("CHAOS_ENGINE_QUIET") != "1"
            ):
                # A pipe has no live frame. One line, not a tick per chunk (#67).
                self.stream.write(
                    self._truncate(f"  ... download {self._byte_size(self._download_total)}") + "\n"
                )
                self.stream.flush()
            is_alive = getattr(self._thread, "is_alive", None)
            if (
                self.mode != "json"
                and self._env.get("CHAOS_ENGINE_QUIET") != "1"
                and (self._thread is None or (callable(is_alive) and not is_alive()))
            ):
                thread_name = "chaos-engine-installer" if self.cursor else "chaos-engine-heartbeat"
                self._thread = threading.Thread(
                    target=self._ticker, name=thread_name, daemon=True
                )
                self._thread.start()

    def downloaded(self, count: int) -> None:
        if count <= 0:
            return
        with self._lock:
            now = self.clock()
            self._last_progress_at = now
            self._downloaded += count
            self._download_samples.append((now, self._downloaded))
            while (
                len(self._download_samples) > 2
                and now - self._download_samples[0][0] > 8.0
            ):
                self._download_samples.popleft()
            if self.cursor:
                self._render_locked()

    def _ticker(self) -> None:
        while not self._stop.wait(1.0):
            with self._lock:
                self._frame += 1
                try:
                    if self.cursor:
                        self._render_locked()
                    else:
                        if self.current_operation is None and not self._in_flight and self._download_total is None:
                            return
                        self._heartbeat_locked()
                except StopIteration:
                    return

    def _heartbeat_locked(self) -> None:
        """Pipes/CI get one plain line per stall window, never ANSI redraw frames."""
        if self._env.get("CHAOS_ENGINE_QUIET") == "1" or self.mode in {"quiet", "json"}:
            return
        now = self.clock()
        if self._transfer_stalled(now):
            reason = "waiting for data"
        elif self.current_operation is not None and now - self._last_progress_at >= HEARTBEAT_SECONDS:
            reason = "working"
        else:
            return
        if self._last_heartbeat is not None and now - self._last_heartbeat < HEARTBEAT_SECONDS:
            return
        self._last_heartbeat = now
        operation = self.current_operation or "install"
        self.stream.write(
            self._truncate(
                f"  ... {reason} ({operation}, +{self._duration(now - self.started)})"
            )
            + "\n"
        )
        self.stream.flush()

    def _operations(self) -> list[str]:
        completed = list(self.completed_operations)
        if self.failed_operation and self.failed_operation not in completed:
            idx = (
                len(completed)
                if self._failed_at_index is None
                else max(0, min(self._failed_at_index, len(completed)))
            )
            completed.insert(idx, self.failed_operation)
        return list(
            dict.fromkeys(
                [
                    *completed,
                    *self._in_flight,
                    *([self.current_operation] if self.current_operation else []),
                    *self.remaining_operations,
                ]
            )
        )

    def _step_label(self, operation: str) -> str:
        if operation == "Roll back":
            return "[↺] " if (self._unicode and self._encodable("↺")) else "[~] "
        operations = [op for op in self._operations() if op != "Roll back"]
        if operation not in operations:
            return ""
        denom = max(self._planned_total, len(operations))
        return f"[{operations.index(operation) + 1}/{denom}] "

    def _transfer_stalled(self, now: float) -> bool:
        return bool(
            self._download_total is not None
            and self._download_samples
            and now - self._download_samples[-1][0] > STALL_SECONDS
        )

    def _download_rate(self) -> float | None:
        if len(self._download_samples) < 2:
            return None
        started, first = self._download_samples[0]
        ended, last = self._download_samples[-1]
        elapsed = ended - started
        transferred = last - first
        if elapsed < 1.0 or transferred <= 0 or self.clock() - ended > STALL_SECONDS:
            return None
        return transferred / elapsed

    @staticmethod
    def _byte_size(total: int) -> str:
        if total < 1024:
            return f"{total} B"
        val = float(total)
        for unit in ("KiB", "MiB", "GiB"):
            val /= 1024.0
            if val < 1024.0 or unit == "GiB":
                return f"{val:.1f} {unit} ({total} bytes)"
        return f"{total} B"

    @staticmethod
    def _size(value: float) -> str:
        units = ("B/s", "KiB/s", "MiB/s", "GiB/s")
        for unit in units[:-1]:
            if value < 1024:
                return f"{value:.0f} {unit}"
            value /= 1024
        return f"{value:.1f} {units[-1]}"

    def _remember_commit(self, commit: str) -> None:
        self.commit_full = commit
        self.commit_label = commit

    def note_commit(self, commit: str | None) -> None:
        """Update the header Commit cell in place. Log mode prints that line once."""
        if not isinstance(commit, str) or len(commit) != 40:
            return
        self._remember_commit(commit)
        if self._env.get("CHAOS_ENGINE_QUIET") == "1" or self.mode == "quiet":
            return
        if self.cursor:
            with self._lock:
                self._render_locked()
        elif not self._commit_logged:
            self.stream.write(self._aligned_live_row("Commit", self.commit_label or "") + "\n")
            self.stream.flush()
            self._commit_logged = True

    def _emit_log_header(self) -> None:
        if self._log_header_sent or self.cursor or self.mode == "quiet":
            return
        if self._env.get("CHAOS_ENGINE_QUIET") == "1":
            return
        for line in self._brand_header():
            self.stream.write(line + "\n")
        self.stream.flush()
        self._log_header_sent = True

    def _header_lines(self) -> list[str]:
        lines: list[str] = []
        if self.scope and self._env.get("CHAOS_ENGINE_HEADER_SHOWN") != "1":
            lines.append(self._aligned_live_row("Scope", _format_scope_label(strip_controls(self.scope)), indent=""))
        if self.project_root and getattr(self, "scope", None) != "user":
            lines.append(self._aligned_live_row("Project", strip_controls(self.project_root), indent=""))
        if self.source_label:
            lines.append(self._aligned_live_row("Source", strip_controls(self.source_label), indent=""))
        if self.commit_label:
            shown = strip_controls(self.commit_label)
            if not self._verbose and len(shown) > 12:
                shown = shown[:12]
            root = (self.project_root or "").rstrip("/\\")
            if root.endswith(("chaos-engine", "chaosengine-harness")):
                shown = f"{shown} (self-host)"
            lines.append(self._aligned_live_row("Commit", shown, indent=""))
        return lines

    def _brand_header(self) -> list[str]:
        repository = ref = ""
        label = self.source_label or ""
        if "@" in label:
            repository, ref = label.rsplit("@", 1)
        elif label:
            repository = label
        wide = self._unicode and self._env.get("TERM") != "dumb" and self._width() >= 32
        header_rows = self._header_lines() if (wide or self._env.get("CHAOS_ENGINE_HEADER_SHOWN") == "1") else None
        return brand_lines(
            width=self._width(),
            color=self._color,
            unicode=self._unicode and self._env.get("TERM") != "dumb",
            lockup=self._tty,
            truecolor=self._caps.color == "truecolor",
            color_level=self._caps.color,
            repository=repository,
            ref=ref,
            sha=self.commit_full or "",
            header=header_rows,
            show_mark=(self._env.get("CHAOS_ENGINE_BRAND_SHOWN") != "1"),
        )

    def _style(self, value: str, role: str) -> str:
        return paint(value, role, color=self._color, intensity=self._intensity)

    def _badge(self, glyph: str) -> str:
        """Three cells: brackets around one status cell, for every spinner frame."""
        cell = glyph[:1] if glyph else " "
        return f"[{cell}]"

    def _checklist_row(self, item: str, *, name_width: int, active: str, check: str, empty: str) -> str:
        sub = self.step_details.get(item)
        sub_suffix = f"  {sub}" if sub else ""
        if item in self.completed_operations:
            mark = self._badge(check)
            duration = self._duration(self._completed_elapsed.get(item, 0.0))
            plain = self._truncate(f"  {mark} {item:<{name_width}}  {duration}{sub_suffix}")
            return plain.replace(mark, self._style(mark, "ok"), 1)
        if item == self.failed_operation:
            mark = self._badge(status_glyph("fail", unicode=self._unicode))
            plain = self._truncate(f"  {mark} {item:<{name_width}}  failed{sub_suffix}")
            painted = plain.replace(mark, self._style(mark, "fail"), 1)
            if not sub and painted.endswith("failed"):
                painted = painted[:-6] + self._style("failed", "fail")
            return painted
        if item == self.current_operation or item in self._in_flight:
            mark = self._badge(active)
            plain = self._truncate(f"  {mark} {item:<{name_width}}  running{sub_suffix}")
            painted = plain.replace(mark, self._style(mark, "accent"), 1)
            if not sub and painted.endswith("running"):
                painted = painted[:-7] + self._style("running", "accent")
            return painted
        return self._style(self._truncate(f"  {self._badge(empty)} {item}"), "dim")

    def _rail_prefix(self) -> str:
        branch = "└─ " if self._unicode else "+- "
        return _RAIL_INDENT + branch

    def _rail_lines(self, now: float, elapsed: float) -> list[str]:
        """At most two detail lines under the running step. No Trace or Status row."""
        prefix = self._rail_prefix()
        operations = [op for op in self._operations() if op != "Roll back"]
        done = sum(1 for item in operations if item in self.completed_operations)
        total = max(self._planned_total, len(operations))
        separator = " · " if self._unicode else " | "
        metrics = [f"{done}/{total}", f"Elapsed {self._duration(elapsed)}"]
        if self._transfer_stalled(now):
            metrics.append("waiting for data")
        else:
            rate = self._download_rate()
            if rate is not None:
                metrics.append(self._size(rate))
        rows: list[str] = []
        if self.detail:
            for line in layout_lines(strip_controls(self.detail), self._width(), hyperlinks=self._hyperlinks):
                shown = prefix + line
                rows.append(shown if line_may_exceed_width(line) else self._truncate(shown))
                if len(rows) >= 2:
                    return rows[:2]
        if len(rows) < 2:
            rows.append(self._truncate(prefix + separator.join(metrics)))
        return rows[:2]

    def _hide_cursor(self) -> None:
        if self._cursor_hidden or not self.cursor:
            return
        self.stream.write("\x1b[?25l")
        self._cursor_hidden = True
        _arm_live_reporter(self)

    def _restore_cursor(self) -> None:
        clear_progress = self._progress_shown
        restore_cursor = self._cursor_hidden
        if not clear_progress and not restore_cursor:
            return
        self._progress_shown = False
        self._cursor_hidden = False
        try:
            if clear_progress:
                self.stream.write("\x1b]9;4;0\x07")
            if restore_cursor:
                self.stream.write("\x1b[?25h")
            self.stream.flush()
        except (OSError, ValueError):
            return

    def _install_stderr_proxy(self) -> None:
        if self._stderr_proxy is not None or sys.stderr is not self.stream:
            return
        proxy = _StderrProxy(self, self.stream)
        self._stderr_proxy = proxy
        sys.stderr = proxy

    def _remove_stderr_proxy(self) -> None:
        proxy = self._stderr_proxy
        if proxy is None:
            return
        if sys.stderr is proxy:
            sys.stderr = proxy._original
        self._stderr_proxy = None

    def note(self, text: str) -> None:
        """One stray stderr line above the live frame. Log mode appends it once."""
        if self.mode in {"quiet", "json"}:
            return
        message = " ".join(str(text).split())
        if not message:
            return
        with self._lock:
            self._last_progress_at = self.clock()
            if not self.cursor or self._lines <= 0:
                self.stream.write(message + "\n")
                self.stream.flush()
                return
            self._in_note = True
            try:
                self.stream.write(f"\x1b[{self._lines}F\x1b[J")
                self._lines = 0
                shown = fit_visible_cells(message, max(1, self._width() - 1), unicode=self._unicode)
                self.stream.write(shown + "\n")
                self._render_locked()
            finally:
                self._in_note = False

    def _render_locked(self) -> None:
        if self._env.get("CHAOS_ENGINE_QUIET") == "1" or self.mode == "quiet":
            return
        operations = self._operations()
        now = self.clock()
        elapsed = max(0.0, now - self.started)
        frames = SPINNER_UNICODE if self._unicode else SPINNER_ASCII
        active = frames[self._frame % len(frames)]
        check = status_glyph("ok", unicode=self._unicode)
        empty = status_glyph("pending", unicode=self._unicode)
        name_width = max((len(item) for item in operations), default=0)
        lines = [""]
        header = self._brand_header()
        if header:
            lines.extend(header)
            lines.append("")
        for item in operations:
            lines.append(
                self._checklist_row(item, name_width=name_width, active=active, check=check, empty=empty)
            )
            if item == self.failed_operation and self.failure_cause:
                cause_line = self._cause_line()
                if cause_line:
                    lines.append(cause_line)
            elif item == self.current_operation:
                lines.extend(self._rail_lines(now, elapsed))
        budget = max(1, self._width() - 1)
        lines = [
            line
            if _commit_row_keeps_full_sha(line)
            else fit_visible_cells(line, budget, unicode=self._unicode)
            for line in lines
        ]
        if self.cursor and self._lines and self._last_rendered_lines == lines:
            return
        self._last_rendered_lines = list(lines)
        self._hide_cursor()
        if self.cursor and self._env.get("TERM") != "dumb":
            self.stream.write("\x1b]9;4;1;50\x07")
            self._progress_shown = True
            self.stream.write("\x1b[?2026h")
        if self.cursor and self._lines:
            self.stream.write(f"\x1b[{self._lines}F")
        suffix = "\x1b[K" if self.cursor else ""
        self.stream.write("\n".join(line + suffix for line in lines) + "\n")
        if self.cursor:
            self.stream.write("\x1b[J")
            self._install_stderr_proxy()
            if self._env.get("TERM") != "dumb":
                self.stream.write("\x1b[?2026l")
        self.stream.flush()
        self._lines = len(lines)

    def success(
        self,
        project: Path,
        doctor: dict[str, object],
        clients: dict[str, object],
        *,
        repository: str,
        include_heal_handoff: bool = False,
        scope: str = "project",
        state_root: Path | None = None,
        coexistence: str = "",
    ) -> None:
        commit = doctor.get("commit") if isinstance(doctor, dict) else None
        if not isinstance(commit, str) or len(commit) != 40:
            commit = None
        doctor_status = doctor.get("status") if isinstance(doctor, dict) else None
        if not isinstance(doctor_status, str) or not doctor_status:
            doctor_status = "unknown"
        if doctor_status == "healthy" and not include_heal_handoff and scope != "user":
            clear_stale_install_failure_artifacts(project, keep_backup=True)
        components = doctor.get("components") if isinstance(doctor, dict) else None
        healthy, _legacy_total, _legacy_att = doctor_component_counts(components)
        total = len([v for v in components.values() if isinstance(v, dict)]) if isinstance(components, dict) else _legacy_total
        attention = _grouped_attention_items(components)
        blockers = doctor_blocker_rows(doctor)
        if doctor_status == "recovery-required" and blockers and total and healthy >= total:
            healthy = max(0, total - len(blockers))
        elapsed = self._duration(max(0.0, self.clock() - self.started))
        extra: list[str] = []
        published_url: str | None = None
        handoff = (
            (Path(state_root) / "merge-handoff.md")
            if state_root is not None
            else (Path(project) / ".chaos-engine-state" / "merge-handoff.md")
        )
        user_heal = (Path(state_root) / "heal-handoff.md") if (scope == "user" and state_root is not None) else None
        if user_heal is not None and user_heal.is_file() and not user_heal.is_symlink():
            u_prompt = _user_heal_prompt_from_doctor(doctor, user_heal)
            if u_prompt:
                extra.extend(
                    [
                        "Heal handoff",
                        f"Details: {user_heal.as_posix()} (or run `chaosengine-harness heal`)",
                        "Launch your agent with this prompt:",
                        f"`{u_prompt}`",
                    ]
                )
        upgrade_report = (
            (Path(state_root) / "upgrade-report.md")
            if state_root is not None
            else (Path(project) / ".chaos-engine-state" / "upgrade-report.md")
        )
        if upgrade_report.is_file() and not upgrade_report.is_symlink():
            extra.extend(["Upgrade report", "Details: " + upgrade_report.as_posix()])
        if scope != "user" and handoff.is_file() and not handoff.is_symlink():
            doctor_cli = "py -3" if os.name == "nt" else "python3"
            doctor_command = f"{doctor_cli} .chaos-engine/install.py doctor --project ."
            prompt = (
                "Merge ChaosEngine host configuration using "
                ".chaos-engine-state/merge-handoff.md. Follow "
                "chaos-engine/references/installer-program.md deterministic merge. "
                "Preserve every foreign handler and MCP server. Apply only the listed "
                f"owned blocks. Then run {doctor_command} and follow each fix-next."
            )
            extra.extend(
                [
                    "Merge handoff",
                    "Core is installed. Some host files were left unchanged. Details: "
                    + handoff.as_posix(),
                    f"`{prompt}`",
                ]
            )
        overlay_handoff = project / ".chaos-engine-state" / "overlay-handoff.md"
        if overlay_handoff.is_file() and not overlay_handoff.is_symlink():
            doctor_cli = "py -3" if os.name == "nt" else "python3"
            doctor_command = f"{doctor_cli} .chaos-engine/install.py doctor --project ."
            prompt = (
                "Heal ChaosEngine overlay using .chaos-engine-state/overlay-handoff.md. "
                "Copy only the listed owned files from chaos-engine/ to .chaos-engine/ "
                "(byte-identical; create parents as needed). Preserve every foreign "
                "overlay bit. Rewrite .chaos-engine/manifest.json files digests to match "
                f"the overlay. Then run {doctor_command} and follow each fix-next."
            )
            extra.extend(
                [
                    "Overlay handoff",
                    "Core is installed. Owned overlay bytes still diverge from local SOURCE. "
                    "Details: .chaos-engine-state/overlay-handoff.md",
                    "Launch your agent with this prompt:",
                    f"`{prompt}`",
                ]
            )
        heal = project / HEAL_HANDOFF_RELATIVE
        if include_heal_handoff and heal.is_file() and not heal.is_symlink():
            issue_url = "the GitHub issue linked in .chaos-engine-state/heal-handoff.md"
            try:
                for line in heal.read_text(encoding="utf-8").splitlines():
                    if line.startswith("Issue: "):
                        issue_url = line.split("Issue: ", 1)[1].strip()
                        break
            except OSError:
                # Keep the fallback issue locator when the handoff file cannot be read.
                pass
            if issue_url.startswith("https://"):
                published_url = issue_url
            doctor_cli = "py -3" if os.name == "nt" else "python3"
            doctor_command = f"{doctor_cli} .chaos-engine/install.py doctor --project ."
            prompt = heal_handoff_prompt(
                doctor_command,
                issue_url,
                artifacts=present_state_artifacts(project),
            )
            extra.extend(
                [
                    "Heal handoff",
                    "Core is installed. Continue with one agent step. Details: "
                    + HEAL_HANDOFF_RELATIVE,
                    "Open issue:" if "issues/new?" in issue_url else "GitHub issue:",
                    issue_url,
                    "Launch your agent with this prompt:",
                    f"`{prompt}`",
                ]
            )
        if commit is not None and not self.commit_label:
            self._remember_commit(commit)
        client_map = clients if isinstance(clients, dict) else {}
        trace_path = (
            (Path(state_root) / "install-trace.json").as_posix()
            if state_root is not None
            else install_trace_path(Path(project)).as_posix()
        )
        version_root = (
            (Path(project) / ".chaos-engine")
            if (Path(project) / ".chaos-engine").is_dir()
            else Path(state_root or project)
        )
        self.install_receipt = install_receipt_document(
            commit=commit,
            doctor_status=doctor_status,
            healthy=healthy,
            total=total,
            clients=client_map,
            trace=trace_path,
            version=product_version(version_root if (version_root / "VERSION").is_file() else None),
        )
        self.close()
        write_install_receipt(Path(project), self.install_receipt, state_root=state_root)
        if doctor_status in UNHEALTHY_DOCTOR_STATUSES:
            # #134/#722: a non-healthy doctor after the steps is the failure panel;
            # never leave Verify marked green above the failure headline.
            for verify_label in ("Verify", "Verify installation"):
                if verify_label in self.completed_operations:
                    self.completed_operations.remove(verify_label)
            if not self.failed_operation:
                self.failed_operation = "Verify" if "Verify" in self._operations() else "Verify installation"
            self.summary_printed = True
            if not self.failure_cause:
                ratio = f" ({healthy}/{total})" if total else ""
                note = ""
                if blockers:
                    note = f" — {len(blockers)} blocking check(s) failed"
                    extra_lines = []
                    for row in blockers:
                        extra_lines.append(f"! {row['name']}: {row['reason']}")
                        if row.get("fixNext"):
                            extra_lines.append(f"Fix: {row['fixNext']}")
                    note = note + "\n" + "\n".join(extra_lines)
                self.failure_cause = f"Doctor {doctor_status}{ratio}{note}"
            emit_install_failure(
                "CE-INSTALL-FAILED",
                InstallHealthError(
                    self.failed_operation or "Verify installation",
                    doctor if isinstance(doctor, dict) else {},
                ),
                repository,
                reporter=self,
                project=Path(project),
                published_url=published_url,
            )
            return
        if (
            self._env.get("CHAOS_ENGINE_QUIET") == "1"
            or self._env.get("CHAOS_ENGINE_JSON") == "1"
            or self.mode in {"quiet", "json"}
        ):
            return
        report = format_install_report(
            project=project,
            doctor_status=doctor_status,
            healthy=healthy,
            total=total,
            attention=attention,
            commit=commit,
            clients=client_map,
            repository=repository,
            source_label=self.source_label,
            elapsed=elapsed,
            extra_blocks=extra,
            color=self._color,
            intensity=self._intensity,
            unicode=self._unicode,
            width=self._width(),
            probes={} if scope == "user" else installed_host_probes(project),
            hyperlinks=self._hyperlinks,
            verbose=self._verbose,
            show_receipt_lines=self.mode != "tty",
            blockers=blockers if doctor_status == "recovery-required" else None,
            scope=scope,
            state_root=state_root,
            coexistence=coexistence,
        )
        self.summary_printed = True
        if self.cursor:
            block = self._brand_header()
            if block:
                block.append("")
            frames = SPINNER_UNICODE if self._unicode else SPINNER_ASCII
            active = frames[self._frame % len(frames)]
            check = status_glyph("ok", unicode=self._unicode)
            empty = status_glyph("pending", unicode=self._unicode)
            operations = self._operations()
            name_width = max((len(item) for item in operations), default=0)
            block.extend(
                self._checklist_row(item, name_width=name_width, active=active, check=check, empty=empty)
                for item in operations
            )
            budget = max(1, self._width() - 1)
            block = [
                line
                if _commit_row_keeps_full_sha(line)
                else fit_visible_cells(line, budget, unicode=self._unicode)
                for line in block
            ]
            if block:
                self.stream.write("\n".join(block) + "\n")
        elif self.commit_label and not self._commit_logged:
            self.stream.write(self._aligned_live_row("Commit", self.commit_label) + "\n")
            self._commit_logged = True
        self.stream.write(report)
        self.stream.flush()

    def _cause_line(self) -> str | None:
        if not self.failure_cause:
            return None
        prefix = self._rail_prefix()
        cause = strip_controls(self.failure_cause)
        shown = prefix + cause
        return shown if line_may_exceed_width(cause) else self._truncate(shown)

    def show_failure_panel(self, panel: str) -> None:
        """Reprint the checklist on a TTY, then the failure panel. Log mode appends."""
        self.summary_printed = True
        if self.cursor and self.mode not in {"quiet", "json"}:
            block = self._brand_header()
            if block:
                block.append("")
            frames = SPINNER_UNICODE if self._unicode else SPINNER_ASCII
            active = frames[self._frame % len(frames)]
            check = status_glyph("ok", unicode=self._unicode)
            empty = status_glyph("pending", unicode=self._unicode)
            operations = self._operations()
            name_width = max((len(item) for item in operations), default=0)
            for item in operations:
                block.append(
                    self._checklist_row(
                        item, name_width=name_width, active=active, check=check, empty=empty
                    )
                )
                if item == self.failed_operation:
                    cause_line = self._cause_line()
                    if cause_line:
                        block.append(cause_line)
            budget = max(1, self._width() - 1)
            block = [
                line
                if _commit_row_keeps_full_sha(line)
                else fit_visible_cells(line, budget, unicode=self._unicode)
                for line in block
            ]
            if block:
                self.stream.write("\n".join(block) + "\n")
        self.stream.write(panel)
        self.stream.flush()

    def close(self) -> None:
        self._stop.set()
        thread = self._thread
        if (
            thread is not None
            and thread is not threading.current_thread()
            and thread.ident is not None
        ):
            thread.join(timeout=1.5)
        self._thread = None
        with self._lock:
            if self._progress_shown:
                self._progress_shown = False
                try:
                    self.stream.write("\x1b]9;4;0\x07")
                except (OSError, ValueError):
                    pass
            if self.cursor and self._lines:
                self.stream.write(f"\x1b[{self._lines}F\x1b[J")
                self.stream.flush()
            self._lines = 0
            self._restore_cursor()
            self._remove_stderr_proxy()
            _release_live_reporter(self)



def _report_style(value: str, role: str, *, enabled: bool, intensity: bool = False) -> str:
    mapped = {"2": "dim", "32": "ok", "31": "fail", "1;91": "fail-bright", "33": "warn", "36": "accent"}.get(role, role)
    return paint(value, mapped, color=enabled, intensity=intensity)


def _align_report(
    label: str,
    value: str,
    *,
    color: bool = False,
    intensity: bool = False,
    indent: str = "  ",
) -> str:
    painted = _report_style(f"{label:<10}", "dim", enabled=color, intensity=intensity)
    return f"{indent}{painted} {value}"


def format_first_session_brief(*, clients: dict[str, object] | None = None) -> str:
    """Return the First-session brief heading followed by three numbered next steps."""
    client_names = sorted(clients) if isinstance(clients, dict) else []
    if client_names:
        open_host = (
            "Open one activated host ("
            + ", ".join(client_names)
            + ") in this project."
        )
    else:
        open_host = (
            "Open any supported host in this project "
            "(Codex, Claude Code, Grok, Gemini, or GitHub Copilot)."
        )
    lines = [
        "First-session brief:",
        "  To get started:",
        f"    1. {open_host}",
        "    2. Ask the agent to load / use the `chaos-engine` skill.",
        "    3. Run a small sample task (for example: ask doctor status, or a one-file reversible edit).",
    ]
    return "\n".join(lines) + "\n"


def format_landed_untracked_lines() -> list[str]:
    """Return Landed/Untracked receipt lines (folded under Guide/Trace)."""
    return [
        "  Landed: portable core (`.chaos-engine/`), lifecycle hooks, five host adapters,",
        "    Caveman + Ponytail companions, self-improve skill, Memory / MemPalace / Graphify store tooling.",
        "  Untracked: generated indexes, caches, receipts, and runtimes",
        "    (`.chaos-engine-runtime*`, dependency/host receipts, `graphify-out`, local tool caches).",
        "    Canonical adapters and config stay trackable.",
    ]


def doctor_blocker_rows(doctor: object) -> list[dict[str, str]]:
    """Escalating checks, else unhealthy components. Empty when doctor is not a dict."""
    if not isinstance(doctor, dict):
        return []
    rows: list[dict[str, str]] = []
    raw = doctor.get("escalatingChecks")
    if isinstance(raw, list):
        for item in raw:
            if not isinstance(item, dict) or not item.get("name"):
                continue
            rows.append({
                "name": str(item.get("name")),
                "reason": str(item.get("reason") or item.get("detail") or item.get("status") or ""),
                "fixNext": str(item.get("fixNext") or ""),
            })
    if rows:
        return rows
    components = doctor.get("components")
    if isinstance(components, dict):
        for name, item in components.items():
            if not isinstance(item, dict):
                continue
            status = str(item.get("status") or "")
            if status not in {"recovery-required", "broken", "failed", "invalid"}:
                continue
            rows.append({
                "name": str(name),
                "reason": str(item.get("detail") or item.get("reason") or status),
                "fixNext": str(item.get("fixNext") or ""),
            })
    return rows


def is_non_actionable_doctor_component(name: str, row: Mapping[str, object]) -> bool:
    """Return True when a doctor component row requires no attention (#943)."""
    status = str(row.get("status") or "").strip().lower()
    impact = str(row.get("taskImpact") or "").strip().lower()
    detail = str(row.get("detail") or "").strip().lower()
    fix_next = str(row.get("fixNext") or "").strip().lower()
    return (
        status in {"healthy", "compatible-legacy"}
        or (status == "absent" and impact == "optional")
        or (
            status == "sync-advisory"
            and (
                "not current for this worktree" in detail
                or "not current for this worktree" in fix_next
            )
        )
        or (status == "warn" and impact == "advisory" and str(name) != "dual-layer")
    )


def doctor_component_counts(components: object) -> tuple[int, int, tuple[str, ...]]:
    """Count components the way `install.py doctor` does (#6493, #943).

    A component is healthy when ``is_non_actionable_doctor_component`` holds.
    Remaining actionable rows are named in ``attention``.
    """
    healthy = 0
    total = 0
    attention: list[str] = []
    if isinstance(components, dict):
        for name in sorted(str(item) for item in components):
            item = components[name]
            if not isinstance(item, dict):
                continue
            total += 1
            status = str(item.get("status") or "unknown")
            if is_non_actionable_doctor_component(name, item):
                healthy += 1
            else:
                attention.append(f"{name} {status}")
    return healthy, total, tuple(attention)


def _grouped_attention_items(components: object) -> tuple[object, ...]:
    """Return grouped 4-tuples `(label, status, detail, fix_next)` for actionable issues (#940, #943)."""
    if not isinstance(components, dict):
        return ()
    grouped: dict[tuple[str, str, str], list[str]] = {}
    passthrough: list[object] = []
    for name in sorted(str(item) for item in components):
        item = components[name]
        if not isinstance(item, dict):
            continue
        if is_non_actionable_doctor_component(name, item):
            continue
        status = str(item.get("status") or "unknown")
        detail = str(item.get("detail") or "")
        fix_next = str(item.get("fixNext") or "")
        if name.startswith("identity:") and detail:
            grouped.setdefault((status, detail, fix_next), []).append(name.split(":", 1)[1])
        else:
            passthrough.append(
                (
                    name,
                    status,
                    detail or f"{name} reported status={status}",
                    fix_next or "Run `chaosengine-harness heal`.",
                )
            )
    items: list[object] = []
    for (status, detail, fix_next), hosts in grouped.items():
        label = f"identity:{','.join(hosts)}"
        items.append((label, status, detail, fix_next or "Run `chaosengine-harness heal`."))
    items.extend(passthrough)
    return tuple(items)


def _user_heal_prompt_from_doctor(doctor: object, handoff_path: Path) -> str:
    components = doctor.get("components") if isinstance(doctor, dict) else None
    grouped = _grouped_attention_items(components)
    if not grouped:
        return ""
    summary_parts = []
    for entry in grouped:
        if isinstance(entry, tuple) and len(entry) >= 3:
            summary_parts.append(f"{entry[0]} ({entry[1]}): {entry[2]}")
        else:
            summary_parts.append(str(entry))
    return (
        "Heal ChaosEngine user install issues ("
        + "; ".join(summary_parts)
        + f"). Details: `{handoff_path.as_posix()}`. Then verify with `chaosengine-harness doctor --scope user --json`."
    )


def final_install_doctor(target: Path, project: Path, fallback: dict[str, object]) -> dict[str, object]:
    """Run `install.py doctor`'s exact checks from the installed core (#6493).

    The downloaded installer's folder is already deleted at this point, so its
    sibling probes (companions, identity, overlay, shared-store freshness) would
    be skipped silently and the summary would count fewer, healthier components.
    """
    run = installed_core_doctor(target)
    if run is None:
        return fallback
    try:
        document = run(project, probe_retrieve=True)
    except (OSError, RuntimeError, ValueError, TypeError, ImportError, subprocess.SubprocessError):
        return fallback
    return document if isinstance(document, dict) else fallback


def installed_core_doctor(target: Path):
    """Return the installed core's ``doctor_with_dependencies``, or None (#6499).

    The downloaded installer's folder is gone after install, so only the installed
    core still sees every sibling probe that ``install.py doctor`` runs.
    """
    core = Path(target) / "install.py"
    if not core.is_file():
        return None
    try:
        run = runpy.run_path(str(core)).get("doctor_with_dependencies")
    except (OSError, RuntimeError, ValueError, TypeError, ImportError, SyntaxError):
        return None
    return run if callable(run) else None


def verify_gate_doctor(installer, target: Path, project: Path) -> dict[str, object]:
    """Verify gate from the installed core so it checks what ``install.py doctor`` does (#6499)."""
    run = installed_core_doctor(target) or installer.doctor_with_dependencies
    return run(project, verify_clients=False)


def install_receipt_document(
    *,
    commit: str | None,
    doctor_status: str,
    healthy: int,
    total: int,
    clients: dict[str, object],
    trace: str,
    version: str | None = None,
) -> dict[str, object]:
    """Machine receipt. The same object is written to disk and added to ``--json``."""
    document: dict[str, object] = {
        "commit": commit,
        "doctorStatus": doctor_status,
        "doctorHealthy": int(healthy),
        "doctorTotal": int(total),
        "clients": dict(clients) if isinstance(clients, dict) else {},
        "trace": trace,
    }
    if valid_commit_version(version) or (isinstance(version, str) and version.strip() == _LAUNCH_VERSION):
        document["version"] = str(version).strip()
    return document


def attach_install_receipt(result: dict[str, object], reporter: object) -> dict[str, object]:
    """Add the receipt object to an install result. Existing keys stay put."""
    receipt = getattr(reporter, "install_receipt", None)
    if not isinstance(receipt, dict):
        return result
    merged = dict(result)
    merged["installReceipt"] = receipt
    return merged


def write_install_receipt(
    project: Path, document: dict[str, object], *, state_root: Path | None = None
) -> Path | None:
    """Write ``install-receipt.json`` under *state_root* or ``.chaos-engine-state``."""
    if state_root is not None:
        path = Path(state_root) / "install-receipt.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        return path
    root = Path(project)
    try:
        if not root.is_dir():
            return None
    except OSError:
        return None
    path = root / ".chaos-engine-state" / "install-receipt.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


_CODEX_TRUST_STATUSES = frozenset({"configured", "disabled", "unsupported"})


def summarize_install_hosts(
    *,
    detected: list[tuple[str, str, bool]],
    activated: dict[str, object],
    probes: dict[str, dict] | None,
    verbose: bool,
) -> tuple[list[str], list[str]]:
    """Active host phrases, plus action lines. Inactive hosts stay hidden unless verbose."""
    detected_map = {host_id: found for host_id, _label, found in detected}
    activated_names = {str(name).casefold() for name in activated}
    probe_map = probes or {}
    phrases: list[str] = []
    actions: list[str] = []
    for host_id, _command, label in HOST_DETECT_COMMANDS:
        found = bool(detected_map.get(host_id))
        turned_on = host_id in activated_names or any(
            name == host_id or name.startswith(f"{host_id}-") for name in activated_names
        )
        probe = probe_map.get(host_id)
        probe = probe if isinstance(probe, dict) else None
        needs_trust = (
            host_id == "codex"
            and probe is not None
            and probe.get("status") in _CODEX_TRUST_STATUSES
        )
        grok_action = (
            host_id == "grok"
            and probe is not None
            and probe.get("status") not in {None, "healthy", "absent"}
            and (found or turned_on)
        )
        if not (found or turned_on or needs_trust) and not verbose:
            continue
        if needs_trust:
            state = "needs /hooks trust"
        elif host_id == "copilot" and found and not turned_on:
            state = "IDE"
        elif turned_on or (
            host_id == "grok" and probe is not None and probe.get("status") == "healthy"
        ):
            state = "active"
        elif found:
            state = "on PATH"
        else:
            state = "not on PATH"
        phrases.append(f"{host_id} ({state})")
        if needs_trust:
            actions.append(f"{label}: run /hooks once to trust .codex/hooks.json")
        elif grok_action:
            actions.append(f"{label}: run /hooks-trust, then reload hooks")
    known_ids = {host_id for host_id, _command, _label in HOST_DETECT_COMMANDS}
    for extra in sorted(activated_names):
        if extra in known_ids or any(extra.startswith(f"{hid}-") for hid in known_ids):
            continue
        phrases.append(f"{extra} (active)")
    return phrases, actions


def _summary_readiness(
    *,
    unhealthy: bool,
    doctor_status: str,
    healthy: int,
    total: int,
    elapsed: str,
    unicode: bool,
    color: bool,
    intensity: bool,
    has_attention: bool = False,
    blocking: int = 0,
) -> str:
    """One readiness line. An unhealthy doctor is not a success headline."""
    attention_count = 0
    if has_attention and total:
        attention_count = max(total - healthy, 1)
    if unhealthy:
        glyph = status_glyph("fail" if doctor_status == "recovery-required" else "warn", unicode=unicode)
        text = f"Doctor {doctor_status}"
        if total:
            text += f" ({healthy}/{total})"
        if doctor_status == "recovery-required" and blocking:
            text += f" — {blocking} blocking check(s) failed"
        role = "31" if doctor_status == "recovery-required" else "33"
    elif has_attention or (total and healthy < total):
        glyph = status_glyph("warn", unicode=unicode)
        sep = " · " if unicode else " - "
        ratio = f"{healthy}/{total}" if total else doctor_status
        note = f" ({attention_count} needs attention)" if attention_count else ""
        text = f"Installed in {elapsed}{sep}Doctor {ratio}{note}"
        role = "33"
    else:
        glyph = status_glyph("ok", unicode=unicode)
        sep = " · " if unicode else " - "
        ratio = f" ({healthy}/{total})" if total else ""
        text = f"Installed in {elapsed}{sep}Doctor {doctor_status}{ratio}"
        role = "32"
    return (
        "  "
        + _report_style(glyph, role, enabled=color, intensity=intensity)
        + " "
        + _report_style(text, role, enabled=color, intensity=intensity)
    )


def _active_next_hosts(
    clients: dict[str, object],
    probes: dict[str, dict] | None,
) -> list[str]:
    """Active host ids from activated clients and healthy probes."""
    names: set[str] = set()
    if isinstance(clients, dict):
        names.update(str(name) for name in clients)
    if isinstance(probes, dict):
        for host, probe in probes.items():
            if isinstance(probe, dict) and probe.get("status") == "healthy":
                names.add(str(host))
    return sorted(names)


PLAIN_NEXT_HOST_LINE = (
    "Open your AI coding host in this folder "
    "(Claude Code, Codex, GitHub Copilot, Grok, Gemini CLI, Cursor, OpenCode, or Antigravity) "
    "and invoke `/chaos-engine`."
)


def _summary_next_lines(
    project: Path,
    clients: dict[str, object],
    *,
    color: bool,
    intensity: bool,
    detected: list[tuple[str, str, bool]] | None = None,
    probes: dict[str, dict] | None = None,
    scope: str = "project",
    coexistence: str = "",
) -> list[str]:
    heading = "  " + _report_style("Next", "dim", enabled=color, intensity=intensity)
    if scope == "user":
        out = [heading, f"    1. {PLAIN_NEXT_HOST_LINE}"]
        if coexistence == "project-wins":
            out.append("    2. This folder has .chaos-engine/. The project install wins over the user layer.")
        return out
    names = _active_next_hosts(clients, probes)
    detected_list = detect_install_hosts() if detected is None else detected
    any_detected = any(found for _host, _label, found in detected_list)
    doctor = installer_cli_prefix(project)
    if doctor is None:
        doctor = "py -3 .chaos-engine/install.py" if os.name == "nt" else "python3 .chaos-engine/install.py"
    if names:
        opened = "Open " + ", ".join(names) + " in this project and invoke /chaos-engine"
        second = f"Run {doctor} doctor --project . anytime"
    elif any_detected:
        opened = "Open a host in this project and invoke /chaos-engine"
        second = f"Run {doctor} doctor --project . anytime"
    else:
        opened = (
            "No supported AI agent was detected. Install or open a supported host "
            "(Claude Code, Codex, Cursor, Grok, Gemini CLI, OpenCode, or Antigravity) in this project"
        )
        second = f"Run {doctor} doctor --project . to verify and register hosts once installed"
    return [heading, f"    1. {opened}", f"    2. {second}"]


def _linked_or_plain(path: Path, label: str, *, hyperlinks: bool) -> str:
    if not hyperlinks:
        return label
    try:
        target = path.resolve().as_uri()
    except (OSError, ValueError):
        return label
    return osc8(target, label)


def format_install_report(
    *,
    project: Path,
    doctor_status: str,
    healthy: int,
    total: int,
    commit: str | None,
    clients: dict[str, object],
    attention: tuple[str, ...] = (),
    repository: str,
    source_label: str | None,
    elapsed: str,
    extra_blocks: list[str] | None = None,
    color: bool = False,
    intensity: bool = False,
    unicode: bool = False,
    width: int = 80,
    probes: dict[str, dict] | None = None,
    hyperlinks: bool = False,
    verbose: bool = False,
    show_receipt_lines: bool = True,
    blockers: list | None = None,
    scope: str = "project",
    state_root: Path | None = None,
    coexistence: str = "",
) -> str:
    """Render the finish summary. Project, Source, and Commit stay in the header.

    ``show_receipt_lines`` keeps the four receipt text lines (log mode). A TTY
    shows a receipt link instead. The long brief and host cards are verbose-only.
    """
    unhealthy = doctor_status in UNHEALTHY_DOCTOR_STATUSES
    blocker_rows = [row for row in (blockers or []) if isinstance(row, dict)]
    if doctor_status == "recovery-required" and blocker_rows and total and healthy >= total:
        healthy = max(0, total - len(blocker_rows))
    client_names = sorted(clients) if isinstance(clients, dict) else []
    detected = detect_install_hosts()
    phrases, actions = summarize_install_hosts(
        detected=detected,
        activated=clients if isinstance(clients, dict) else {},
        probes=probes,
        verbose=verbose,
    )
    separator = " · " if unicode else " | "
    lines = [
        "",
        _summary_readiness(
            unhealthy=unhealthy,
            doctor_status=doctor_status,
            healthy=healthy,
            total=total,
            elapsed=elapsed,
            unicode=unicode,
            color=color,
            intensity=intensity,
            has_attention=bool(attention) or bool(total and healthy < total),
            blocking=len(blocker_rows) if doctor_status == "recovery-required" else 0,
        ),
    ]
    for row in blocker_rows:
        lines.append(f"  ! {row.get('name')}: {row.get('reason')}")
        if row.get("fixNext"):
            lines.append(f"    Fix: {row.get('fixNext')}")
    plain_notes: list[str] = []
    for item in attention:
        if isinstance(item, tuple) and len(item) >= 4:
            component, status, reason, fix_next = item[:4]
            lines.append(f"  {component} {status}: {reason}")
            lines.append(f"    Fix: {fix_next}")
        else:
            plain_notes.append(str(item))
    if plain_notes:
        lines.append("  Needs attention: " + ", ".join(plain_notes))
    host_fallback = (
        "none detected (no supported AI agent on PATH; harness files installed)"
        if not any(found for _h, _l, found in detected)
        else "none active"
    )
    joined = separator.join(phrases) if phrases else host_fallback
    stack_hosts = bool(phrases) and (
        width < 75 or len(phrases) >= 3 or len(joined) + 13 > width
    )
    if not stack_hosts:
        lines.append(_align_report("Hosts", joined, color=color, intensity=intensity))
    else:
        mark_active = "●" if unicode else "*"
        mark_trust = "◐" if unicode else "~"
        mark_path = "○" if unicode else "-"
        first = True
        for phrase in phrases:
            if "needs" in phrase:
                mark = mark_trust
            elif "active" in phrase:
                mark = mark_active
            else:
                mark = mark_path
            label = "Hosts" if first else ""
            lines.append(
                _align_report(label, f"{mark} {phrase}", color=color, intensity=intensity)
            )
            first = False
    if scope == "user":
        lines.append(
            _align_report(
                "Scope",
                "Global (user — active in every folder)"
                if unicode
                else "Global (user - active in every folder)",
                color=color,
                intensity=intensity,
            )
        )
    elif scope == "both":
        lines.append(
            _align_report(
                "Scope",
                "Project + user-scoped (overlay + global)",
                color=color,
                intensity=intensity,
            )
        )
    else:
        lines.append(
            _align_report(
                "Scope",
                "Project-scoped (.chaos-engine in this workspace)",
                color=color,
                intensity=intensity,
            )
        )
    guide = installer_user_guide_url(repository)
    for action in actions:
        lines.append(_align_report("Action", action, color=color, intensity=intensity))
        # The doc link stays on the action, not only on the Guide row.
        # One line keeps the URL whole when the action sentence already fills width 80.
        shown = osc8(guide, guide) if hyperlinks else guide
        lines.append("             " + shown)
    if extra_blocks:
        lines.append("")
        handoff_roles = {
            "Merge handoff": "accent",
            "Heal handoff": "fail",
            "Overlay handoff": "warn",
        }
        in_handoff = False
        for block in extra_blocks:
            if block in handoff_roles:
                in_handoff = True
                lines.append("  " + _report_style(block, handoff_roles[block], enabled=color, intensity=intensity))
            elif in_handoff and block and not block.startswith("  "):
                lines.append("  " + block)
            else:
                lines.append(block)
    trace_path = (
        (Path(state_root) / "install-trace.json")
        if state_root is not None
        else install_trace_path(Path(project))
    )
    trace = trace_path.as_posix()
    trace_shown = trace if state_root is not None else ".chaos-engine-state/install-trace.json"
    if not show_receipt_lines:
        plain_trace = _align_report("Trace", trace_shown, color=False)
        if len(plain_trace) <= width:
            shown = _linked_or_plain(trace_path, trace_shown, hyperlinks=hyperlinks)
            lines.append(_align_report("Trace", shown, color=color, intensity=intensity))
        else:
            label = _align_report("Trace", "", color=color, intensity=intensity).rstrip()
            label = re.sub(r" +(\x1b\[0m)?$", r"\1", label)
            lines.append(label)
            # A path stays whole. Wrapping it splits install-trace.json.
            lines.append("  " + _linked_or_plain(trace_path, trace_shown, hyperlinks=hyperlinks))
    if hyperlinks:
        lines.append(
            _align_report("Guide", osc8(guide, link_label(guide)), color=color, intensity=intensity)
        )
    else:
        plain = _align_report("Guide", guide, color=False)
        if len(plain) <= width:
            lines.append(_align_report("Guide", guide, color=color, intensity=intensity))
        else:
            label = _align_report("Guide", "", color=color, intensity=intensity).rstrip()
            label = re.sub(r" +(\x1b\[0m)?$", r"\1", label)
            lines.append(label)
            lines.extend("  " + item for item in layout_lines(guide, max(10, width - 2), hyperlinks=False))
    if show_receipt_lines:
        # Stable machine-readable receipt lines (agents and tests parse these).
        receipt = []
        if commit is not None:
            receipt.append(f"Resolved commit: {commit}")
        if total:
            receipt.append(f"Doctor: {doctor_status} ({healthy}/{total} components healthy)")
        else:
            receipt.append(f"Doctor: {doctor_status}")
        if client_names:
            receipt.append(f"Clients: {', '.join(client_names)}")
        receipt.append(f"Full install trace: {trace}")
        lines.append(
            _align_report(
                "Receipt",
                _report_style(receipt[0], "dim", enabled=color, intensity=intensity),
                color=color,
                intensity=intensity,
            )
        )
        lines.extend(
            "             " + _report_style(item, "dim", enabled=color, intensity=intensity)
            for item in receipt[1:]
        )
    else:
        receipt_path = (
            (Path(state_root) / "install-receipt.json")
            if state_root is not None
            else (Path(project) / ".chaos-engine-state" / "install-receipt.json")
        )
        receipt_label = receipt_path.as_posix() if state_root is not None else ".chaos-engine-state/install-receipt.json"
        plain_receipt = _align_report("Receipt", receipt_label, color=False)
        if len(plain_receipt) <= width:
            lines.append(
                _align_report(
                    "Receipt",
                    _linked_or_plain(
                        receipt_path,
                        receipt_label,
                        hyperlinks=hyperlinks,
                    ),
                    color=color,
                    intensity=intensity,
                )
            )
        else:
            label = _align_report("Receipt", "", color=color, intensity=intensity).rstrip()
            label = re.sub(r" +(\x1b\[0m)?$", r"\1", label)
            lines.append(label)
            lines.append("  " + _linked_or_plain(receipt_path, receipt_label, hyperlinks=hyperlinks))
    if verbose:
        lines.append("")
        started = format_first_session_brief(clients=clients).rstrip("\n")
        if color or intensity:
            started = started.replace(
                "To get started:",
                _report_style("To get started:", "dim", enabled=color, intensity=True),
                1,
            )
        lines.append(started)
        lines.append("")
        lines.append(
            format_host_onboarding_cards(
                detected=detected,
                activated=clients,
                color=color,
                intensity=intensity,
                probes=probes,
            ).rstrip("\n")
        )
        lines.extend(format_landed_untracked_lines())
    lines.append("")
    lines.extend(
        _summary_next_lines(
            Path(project),
            clients if isinstance(clients, dict) else {},
            color=color,
            intensity=intensity,
            detected=detected,
            probes=probes,
            scope=scope,
            coexistence=coexistence,
        )
    )
    if width < 75:
        folded: list[str] = []
        for line in lines:
            folded.extend(_wrap_report_line(line, width, unicode=unicode, hyperlinks=hyperlinks))
        lines = folded
    return "\n".join(lines) + "\n"


def _wrap_report_line(
    line: str, width: int, *, unicode: bool, hyperlinks: bool
) -> list[str]:
    """Wrap narrow report lines while keeping ANSI SGR prefixes and OSC 8 URLs intact."""
    visible = strip_ansi_and_controls(line)
    if len(visible) <= width or line_may_exceed_width(line):
        return [line]
    if "\x1b" not in line:
        return layout_lines(line, width, hyperlinks=hyperlinks) or [line[:width]]
    wrapped_plain = layout_lines(visible, width, hyperlinks=hyperlinks)
    if not wrapped_plain:
        return [fit_visible_cells(line, width, unicode=unicode)]
    prefix_match = re.match(r"^(\s*(?:\x1b\[[0-9;]*m)+[^\x1b\n]+\x1b\[0m)\s+", line)
    if prefix_match:
        styled_prefix = prefix_match.group(1)
        plain_prefix = strip_ansi_and_controls(styled_prefix)
        if wrapped_plain[0].startswith(plain_prefix):
            wrapped_plain[0] = styled_prefix + wrapped_plain[0][len(plain_prefix) :]
        return wrapped_plain
    full_sgr = re.match(r"^(\s*)((?:\x1b\[[0-9;]*m)+)([^\x1b]+)(\x1b\[0m)$", line)
    if full_sgr:
        indent, lead, _body, reset = full_sgr.groups()
        out_lines: list[str] = []
        for idx, part in enumerate(wrapped_plain):
            if idx == 0 and indent and part.startswith(indent):
                out_lines.append(f"{indent}{lead}{part[len(indent):]}{reset}")
            else:
                out_lines.append(f"{lead}{part}{reset}")
        return out_lines
    return [fit_visible_cells(line, width, unicode=unicode)]


def confirm_operation(operation: str, *, input_stream, output) -> None:
    """Confirm one step. ``CI=1`` or ``--yes`` answers without reading stdin."""
    if os.environ.get("CI") == "1" or os.environ.get("CHAOS_ENGINE_NO_INPUT") == "1":
        return
    output.write(f"Confirm {operation}? [y/N] ")
    output.flush()
    if input_stream.readline().strip().casefold() not in {"y", "yes"}:
        raise InstallCancelled(f"ChaosEngine installation cancelled before {operation}")


HOST_DETECT_COMMANDS = (
    ("claude", "claude", "Claude Code"),
    ("codex", "codex", "Codex"),
    ("grok", "grok", "Grok"),
    ("gemini", "gemini", "Gemini"),
    ("copilot", "gh", "GitHub Copilot"),
    ("antigravity", "agy", "Antigravity"),
)

HOST_NEXT_ACTIONS = {
    "claude": "Open Claude Code in this project and ask it to use the chaos-engine skill.",
    "codex": "Start a Codex session in this project and ask it to use chaos-engine.",
    "grok": "Open Grok in this project and ask it to follow AGENTS.md / chaos-engine.",
    "gemini": "Open Gemini CLI in this project and ask it to use the chaos-engine skill.",
    "copilot": "Open this repo in an IDE with GitHub Copilot and ask Copilot to use chaos-engine.",
    "antigravity": "Open Antigravity (agy) in this project and ask it to use the chaos-engine skill.",
}


HOST_ONBOARDING_CARDS = {
    "claude": {
        "label": "Claude Code",
        "path": "marketplace/plugin",
        "how": (
            "Install registers a path-unique local marketplace and installs the "
            "`chaos-engine` (+ companions) plugins at project scope. Restart Claude "
            "Code, then ask it to use the chaos-engine skill."
        ),
        "gap": "Requires the `claude` CLI on PATH for automatic marketplace activation.",
    },
    "codex": {
        "label": "Codex",
        "path": "marketplace/plugin",
        "how": (
            "Install registers a path-unique local marketplace and installs the "
            "`chaos-engine` (+ companions) plugins. Restart Codex so it reloads the "
            "plugin cache, then ask it to use chaos-engine."
        ),
        "gap": "Requires the `codex` CLI on PATH for automatic marketplace activation.",
    },
    "grok": {
        "label": "Grok",
        "path": "file/hook injection",
        "how": (
            "Install writes AGENTS.md guidance and project hooks under `.grok/`. "
            "Open Grok in this project, run `grok inspect --json`, and if "
            "`projectTrusted` is false run `/hooks-trust`, then reload hooks."
        ),
        "gap": (
            "Hook trust is host-gated; doctor stays healthy and reports sync-advisory "
            "until the operator runs `/hooks-trust` when using Grok."
        ),
    },
    "gemini": {
        "label": "Gemini",
        "path": "file/hook injection",
        "how": (
            "Install writes GEMINI.md / `.gemini/settings.json` and the Node "
            "`hooks/launch.js` launcher. Open Gemini CLI in this project and ask it "
            "to use the chaos-engine skill."
        ),
        "gap": (
            "Needs Node.js for the Gemini hook launcher; unsupported native events "
            "stay explicit capability gaps."
        ),
    },
    "copilot": {
        "label": "GitHub Copilot",
        "path": "file/hook injection",
        "how": (
            "Install writes `.github/copilot-instructions.md` and "
            "`.github/hooks/chaos-engine.json`. Open this repo in an IDE with "
            "GitHub Copilot (or Copilot cloud agent) and ask Copilot to use chaos-engine."
        ),
        "gap": (
            "Copilot is IDE/cloud hosted; CLI detection is soft (`gh` / `code` / `cursor`)."
        ),
    },
    "antigravity": {
        "label": "Antigravity",
        "path": "file/hook injection",
        "how": (
            "Install writes AGENTS.md / GEMINI.md, `.agents/skills/chaos-engine/SKILL.md`, "
            "and named lifecycle hooks in `.agents/hooks.json`. Start a new `agy` session "
            "in this project to load the hooks."
        ),
        "gap": (
            "Antigravity treats non-zero hook exits as fail-open; ChaosEngine denies via "
            "exit-0 JSON decisions."
        ),
    },
}


def format_host_onboarding_cards(
    *,
    detected: list[tuple[str, str, bool]] | None = None,
    activated: dict[str, object] | None = None,
    color: bool = False,
    intensity: bool = False,
    targets: tuple[str, ...] | None = None,
    probes: dict[str, dict] | None = None,
) -> str:
    """Render a rustup-style host table; how/gap only for one actionable host."""
    detected_map = {
        host_id: found for host_id, _label, found in (detected or [])
    }
    activated_names = {
        str(name).casefold() for name in (activated or {})
    }
    probe_map = probes or {}

    def _probe(host_id: str) -> dict | None:
        row = probe_map.get(host_id)
        return row if isinstance(row, dict) else None

    def _is_activated(host_id: str) -> bool:
        return host_id in activated_names or any(
            name == host_id or name.startswith(f"{host_id}-")
            for name in activated_names
        )

    def _row_ready(host_id: str) -> bool:
        """Marketplace activation, or a trusted Grok hook load. A Codex file is not ready."""
        probe = _probe(host_id)
        if host_id == "grok" and isinstance(probe, dict) and probe.get("status") == "healthy":
            return True
        if host_id == "codex" and isinstance(probe, dict) and probe.get("status") in {
            "configured", "disabled", "unsupported",
        }:
            return False
        return _is_activated(host_id)

    actionable: str | None = None
    for host_id, _command, _label in HOST_DETECT_COMMANDS:
        if detected_map.get(host_id) and not _row_ready(host_id):
            actionable = host_id
            break
    if actionable is None:
        for host_id, _command, _label in HOST_DETECT_COMMANDS:
            if not detected_map.get(host_id) and not _row_ready(host_id):
                actionable = host_id
                break
    heading = _report_style("Hosts", "dim", enabled=color, intensity=intensity)
    lines = ["Host onboarding cards:", f"  {heading}"]
    for host_id, _command, _label in HOST_DETECT_COMMANDS:
        card = HOST_ONBOARDING_CARDS[host_id]
        found = bool(detected_map.get(host_id))
        probe = _probe(host_id)
        if host_id == "codex" and isinstance(probe, dict) and probe.get("status") in {
            "configured", "disabled", "unsupported",
        }:
            status = str(probe["status"])
        elif _row_ready(host_id):
            status = "activated"
        elif host_id == "copilot" and found:
            status = "IDE signal"
        elif found:
            status = "detected"
        else:
            status = "not on PATH"
        status_cell = f"{status:<14}"
        if color and status == "activated":
            status_cell = _report_style(status_cell, "ok", enabled=True, intensity=True)
        elif color or intensity:
            status_cell = _report_style(status_cell, "dim", enabled=color, intensity=intensity)
        path = card["path"].replace("file/hook injection", "file/hook")
        lines.append(f"    {card['label']:<16} {status_cell} {path}")
        if host_id == actionable:
            lines.append(f"      how: {card['how']}")
            gap = card["gap"]
            if (
                isinstance(probe, dict)
                and probe.get("detail")
                and probe.get("status") not in {None, "healthy", "absent"}
            ):
                gap = str(probe["detail"])
            lines.append(f"      gap: {gap}")
        elif (
            host_id == "codex"
            and isinstance(probe, dict)
            and probe.get("detail")
            and probe.get("status") not in {None, "healthy", "absent"}
        ):
            lines.append(f"      hook: {probe['detail']}")
    if targets and "grok-bot" in targets:
        lines.extend(_grok_bot_onboarding_lines())
    if targets and "openbot" in targets:
        lines.extend(_openbot_onboarding_lines())
    return "\n".join(lines) + "\n"


def _grok_bot_onboarding_lines() -> list[str]:
    """Point the Grok Bot card at hosts.INSTRUCTION_ONLY_HOSTS, not a receipt shim."""
    import importlib.util

    path = runtime_module(checkout_root(), "hosts.py")
    spec = importlib.util.spec_from_file_location("ce_bootstrap_hosts_card", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("hosts.py is required for the Grok Bot card")
    module = importlib.util.module_from_spec(spec)
    _prev = sys.modules.get(spec.name)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        if _prev is None:
            sys.modules.pop(spec.name, None)
        else:
            sys.modules[spec.name] = _prev
        raise
    entry = module.INSTRUCTION_ONLY_HOSTS["grok-bot"]
    instructions = str(entry["instructions"])
    gap = str(entry["gap"])
    commands = (
        "entry --full, retrieve, delete-check, ethics-check, "
        "pre-done, dod, checkpoint, resume, maintain"
    )
    return [
        f"    {'Grok Bot':<16} {'instruction-only':<14} {instructions}",
        f"      how: Read {instructions} at task start. No receipt shim is installed.",
        f"      gap: {gap}",
        f"      self: tool.py {commands}. Residual risk GAP-BOT-ENTRY.",
    ]


def _openbot_onboarding_lines() -> list[str]:
    """Point the OpenBot card at hosts.INSTRUCTION_ONLY_HOSTS['openbot'] (canonical router)."""
    import importlib.util

    path = runtime_module(checkout_root(), "hosts.py")
    spec = importlib.util.spec_from_file_location("ce_bootstrap_openbot_card", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("hosts.py is required for the OpenBot card")
    module = importlib.util.module_from_spec(spec)
    _prev = sys.modules.get(spec.name)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        if _prev is None:
            sys.modules.pop(spec.name, None)
        else:
            sys.modules[spec.name] = _prev
        raise
    entry = module.INSTRUCTION_ONLY_HOSTS["openbot"]
    instructions = str(entry["instructions"])
    skill = str(entry.get("skill") or ".chaos-engine/skills/chaos-engine/SKILL.md")
    gap = str(entry["gap"])
    commands = (
        "entry --full, retrieve, delete-check, ethics-check, "
        "pre-done, dod, checkpoint, resume, maintain"
    )
    return [
        f"    {'OpenBot':<16} {'instruction-only':<14} {instructions}",
        f"      how: Read {instructions} and load {skill} directly. No hook runtime is installed.",
        f"      gap: {gap} (explicit retrieve receipt substitutes for read gate)",
        f"      self: tool.py {commands}.",
    ]



# Install-time client ids. Instruction-only ids stay out of HOST_CAPABILITIES.
INSTALL_HOST_IDS = (
    "claude",
    "codex",
    "grok",
    "gemini",
    "copilot",
    "opencode",
    "cursor",
    "antigravity",
    "grok-bot",
    "openbot",
)
_INSTALL_HOST_ALIASES = {
    "agy": "antigravity",
}
# Signals already read by this repository on 2026-11-08. Not detect_host(), and
# not PATH, GROK_SESSION_ID, GEMINI_HOME, GEMINI_PROJECT_DIR, or COPILOT_HOME.
IMPLICIT_CLIENT_SIGNALS = (
    ("CLAUDE_CODE_ENTRYPOINT", "claude"),
    ("CLAUDE_PLUGIN_ROOT", "claude"),
    ("CODEX_HOME", "codex"),
    ("GROK_HOOK_EVENT", "grok"),
    ("CURSOR_AGENT", "cursor"),
    ("CURSOR_CONVERSATION_ID", "cursor"),
)
PRECHECK_HOSTS = ("claude", "codex", "grok", "gemini")
CLIENT_QUESTION = "Which clients should this install complete?"


class InstallHostError(ValueError):
    """Explicit or implicit client selection failed closed."""


class InstallHostResolution:
    """Selected clients, and whether the interactive wizard may ask."""

    __slots__ = ("hosts", "prompt")

    def __init__(self, hosts: tuple[str, ...], prompt: bool) -> None:
        self.hosts = hosts
        self.prompt = prompt


def parse_install_hosts(raw: str) -> tuple[str, ...]:
    """Parse a comma- or whitespace-separated host list. Unknown ids fail closed."""
    parts = [
        _INSTALL_HOST_ALIASES.get(part.strip().casefold(), part.strip().casefold())
        for part in re.split(r"[\s,]+", raw.strip())
        if part.strip()
    ]
    known = ", ".join(INSTALL_HOST_IDS)
    if not parts:
        raise InstallHostError(f"missing ChaosEngine host (choose from: {known})")
    unknown = [part for part in parts if part not in INSTALL_HOST_IDS]
    if unknown:
        raise InstallHostError(
            "unknown ChaosEngine host: " + ", ".join(unknown) + f" (choose from: {known})"
        )
    return tuple(host for host in INSTALL_HOST_IDS if host in parts)


def resolve_install_hosts(
    *, explicit: str | None = None, environ: dict[str, str] | None = None
) -> InstallHostResolution:
    """Map --hosts / CHAOS_ENGINE_HOST, else exactly one implicit client signal.

    An empty result means no client. The prompt flag is true only then, so the
    interactive wizard may ask. This function does not call detect_host().
    """
    env = os.environ if environ is None else environ
    flag = explicit.strip() if isinstance(explicit, str) else ""
    configured = str(env.get("CHAOS_ENGINE_HOST") or "").strip()
    if flag or configured:
        chosen = parse_install_hosts(flag or configured)
        if flag and configured and chosen != parse_install_hosts(configured):
            known = ", ".join(INSTALL_HOST_IDS)
            raise InstallHostError(
                f"CHAOS_ENGINE_HOST={configured} conflicts with --hosts {flag} (choose from: {known})"
            )
        return InstallHostResolution(chosen, False)
    found: list[str] = []
    for key, host in IMPLICIT_CLIENT_SIGNALS:
        value = env.get(key)
        if isinstance(value, str) and value.strip() and host not in found:
            found.append(host)
    if len(found) > 1:
        raise InstallHostError("multiple ChaosEngine clients are active: " + " and ".join(found))
    if found:
        return InstallHostResolution((found[0],), False)
    return InstallHostResolution((), True)


def prechecked_completion_hosts(*, which=shutil.which) -> tuple[str, ...]:
    """PATH pre-check for the interactive empty answer. Not Copilot and not Cursor."""
    return tuple(host for host in PRECHECK_HOSTS if which(host))


def ask_completion_hosts(*, input_stream, output, which=shutil.which) -> tuple[str, ...]:
    """Ask once. An empty answer is the pre-checked set. An unknown id does not continue."""
    prechecked = prechecked_completion_hosts(which=which)
    known = ", ".join(INSTALL_HOST_IDS)
    marked = ", ".join(prechecked) if prechecked else "none"
    output.write(f"{CLIENT_QUESTION} [{known}]\n")
    output.write(f"Pre-checked (empty answer selects these only): {marked}\n")
    output.write("Clients: ")
    output.flush()
    answer = input_stream.readline()
    if not answer.strip():
        return prechecked
    try:
        return parse_install_hosts(answer)
    except InstallHostError:
        output.write(f"Unknown client. Choose from: {known}\n")
        raise


def detect_install_hosts(*, which=shutil.which) -> list[tuple[str, str, bool]]:
    """Return (id, label, detected) for the detected CLI hosts."""
    detected: list[tuple[str, str, bool]] = []
    for host_id, command, label in HOST_DETECT_COMMANDS:
        found = which(command) is not None
        if host_id == "copilot" and not found:
            # Copilot is IDE-hosted; treat a present `code`/`cursor` CLI as a soft signal.
            found = which("code") is not None or which("cursor") is not None
        detected.append((host_id, label, found))
    return detected


def run_first_run_wizard(
    *,
    project: Path,
    repository: str,
    with_maven_tools: bool,
    input_stream,
    output,
    which=shutil.which,
    ask_clients: bool = False,
    resolved_hosts: tuple[str, ...] = (),
) -> tuple[str, ...] | None:
    """Guide a first-time interactive install before any network work."""
    hosts = detect_install_hosts(which=which)
    present = [label for _host_id, label, found in hosts if found]
    absent = [label for _host_id, label, found in hosts if not found]
    unicode = stream_supports_unicode(output)
    found_glyph = status_glyph("ok", unicode=unicode)
    missing_glyph = status_glyph("pending", unicode=unicode)
    caps = detect_capabilities(output)
    color_on = caps.color != "none"
    intensity = color_on or bool(caps.tty and caps.cursor)
    output.write("ChaosEngine first-run wizard\n")
    output.write(_align_report("Project", str(project), color=color_on, intensity=intensity) + "\n")
    output.write(_align_report("Source", repository, color=color_on, intensity=intensity) + "\n")
    output.write("\n  " + paint("1. What gets installed", "dim", color=color_on, intensity=intensity) + "\n")
    output.write(
        "     The portable ChaosEngine core, lifecycle hooks, Memory, MemPalace,\n"
        "     Graphify CLI, host adapters, and the Caveman + Ponytail companion\n"
        "     skills (on by default; your off-switches still win).\n"
    )
    if with_maven_tools:
        output.write("     Maven Tools MCP will also be installed for this project.\n")
    output.write("\n  " + paint("2. Hosts", "dim", color=color_on, intensity=intensity) + "\n")
    if present:
        output.write("     Detected host CLIs: " + ", ".join(present) + "\n")
    else:
        output.write(
            "     No host CLIs detected yet (Claude Code, Codex, Grok, Gemini, or IDE).\n"
            "     Adapters still install for all supported hosts.\n"
        )
    if absent:
        output.write("     Not detected on PATH: " + ", ".join(absent) + "\n")
    for _host_id, label, found in hosts:
        glyph = found_glyph if found else missing_glyph
        status = "on PATH" if found else "not on PATH"
        role = "ok" if found else "dim"
        output.write(
            f"       {paint(glyph, role, color=color_on, intensity=intensity)} "
            f"{label:<16} {paint(status, role, color=color_on, intensity=intensity)}\n"
        )
    output.write("\n  " + paint("3. Next after install", "dim", color=color_on, intensity=intensity) + "\n")
    for host_id, label, found in hosts:
        glyph = found_glyph if found else missing_glyph
        role = "ok" if found else "dim"
        output.write(
            f"     {paint(glyph, role, color=color_on, intensity=intensity)} "
            f"{label}: {HOST_NEXT_ACTIONS[host_id]}\n"
        )
    if resolved_hosts:
        selected: tuple[str, ...] | None = tuple(resolved_hosts)
    elif ask_clients:
        selected = ask_completion_hosts(input_stream=input_stream, output=output, which=which) or None
    else:
        selected = None
    output.write("\n")
    output.flush()
    confirm_operation("Install companions (Caveman + Ponytail) with the core", input_stream=input_stream, output=output)
    confirm_operation("Continue ChaosEngine install", input_stream=input_stream, output=output)
    return selected


@contextmanager
def interactive_terminal():
    path = "CONIN$" if os.name == "nt" else os.path.join(os.sep, "dev", "tty")
    try:
        with open(path, "r", encoding="utf-8") as stream:  # noqa: PTH123 - controlling terminal path.
            yield stream
    except OSError as error:
        raise RuntimeError("interactive mode requires a usable controlling terminal") from error


def parse_retry_after(value: str) -> float | None:
    try:
        delay = float(value)
    except ValueError:
        try:
            parsed = email.utils.parsedate_to_datetime(value)
        except (TypeError, ValueError, OverflowError):
            return None
        if parsed is None or parsed.tzinfo is None:
            return None
        delay = max(0.0, parsed.timestamp() - time.time())
    if not 0 <= delay <= MAX_RETRY_AFTER_SECONDS:
        return None
    return delay


GITHUB_TOKEN_HOSTS = frozenset(
    {"api.github.com", "github.com", "codeload.github.com", "raw.githubusercontent.com"}
)
GH_AUTH_TIMEOUT_SECONDS = 5
RATE_LIMIT_FAILURE = "GitHub API rate limit reached"
_GH_CLI_TOKEN: list[str | None] = []
_GH_CLI_LOCK = threading.Lock()


def _gh_cli_token() -> str | None:
    """`gh auth token` once per process, bounded; None when gh is absent or signed out."""
    if os.environ.get("CHAOS_ENGINE_GH_AUTH", "").strip().casefold() in {"0", "false", "no", "off"}:
        return None
    with _GH_CLI_LOCK:
        if not _GH_CLI_TOKEN:
            _GH_CLI_TOKEN.append(_read_gh_cli_token())
        return _GH_CLI_TOKEN[0]


def _read_gh_cli_token() -> str | None:
    executable = shutil.which("gh")
    if not executable:
        return None
    try:
        completed = subprocess.run(  # nosec B603 - resolved gh binary, fixed argv.
            [executable, "auth", "token", "--hostname", "github.com"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=GH_AUTH_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    token = (completed.stdout or "").strip()
    if completed.returncode != 0 or not token or any(character.isspace() for character in token):
        return None
    return token


def github_request_token() -> tuple[str | None, str]:
    """#6235: GITHUB_TOKEN, then GH_TOKEN, then `gh auth token`, else anonymous.

    Returns the token and the name of its source. The value is only ever put
    in an Authorization header; it is never printed, traced, or written.
    """
    for key in ("GITHUB_TOKEN", "GH_TOKEN"):
        value = os.environ.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip(), key
    token = _gh_cli_token()
    return (token, "gh auth token") if token else (None, "anonymous")


def request(url: str) -> urllib.request.Request:
    url = _rewrite_fixture_url(url)
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "ChaosEngine-bootstrap"}
    if (urllib.parse.urlsplit(url).hostname or "").casefold() in GITHUB_TOKEN_HOSTS:
        token, _source = github_request_token()
        if token:
            headers["Authorization"] = f"Bearer {token}"
    return urllib.request.Request(url, headers=headers)


def _header(headers, name: str) -> str:
    if headers is None:
        return ""
    try:
        value = headers.get(name)
    except (AttributeError, TypeError):
        return ""
    if value is None:
        return ""
    return " ".join(str(value).split())[:80]


def _read_http_error_body(error: urllib.error.HTTPError) -> str:
    fp = getattr(error, "fp", None)
    if fp is None:
        return ""
    try:
        raw = fp.read(4096)
    except (OSError, ValueError, AttributeError):
        return ""
    if isinstance(raw, bytes):
        return raw.decode("utf-8", "replace")
    return str(raw or "")


def _remember_http_body(error: urllib.error.HTTPError) -> None:
    if getattr(error, "_ce_body", None) is not None:
        return
    error._ce_body = _read_http_error_body(error)


def _http_mentions_rate_limit(error: urllib.error.HTTPError) -> bool:
    if getattr(error, "_ce_body", None) is None:
        _remember_http_body(error)
    text = f"{getattr(error, 'msg', '') or ''}\n{getattr(error, '_ce_body', '') or ''}"
    return "rate limit" in text.casefold()


def http_error_detail(error: urllib.error.HTTPError) -> str:
    """Status, reason phrase, safe path, and rate-limit headers. No query or token."""
    url = str(getattr(error, "filename", None) or getattr(error, "url", "") or "")
    phrase = " ".join(str(getattr(error, "msg", "") or "").split())[:200]
    parts = [f"HTTP {error.code}"]
    if phrase:
        parts.append(phrase)
    parts.append(safe_url_path(url))
    extras = [
        f"{name}: {value}"
        for name in ("Retry-After", "X-RateLimit-Remaining", "X-RateLimit-Reset")
        if (value := _header(getattr(error, "headers", None), name))
    ]
    text = " ".join(parts)
    if extras:
        text += " (" + "; ".join(extras) + ")"
    return text


def rate_limit_failure(error: BaseException, url: str) -> str | None:
    """Actionable message for a GitHub 403/429 that is rate limited, else None.

    Quota is described as spent only when ``X-RateLimit-Remaining`` is ``0``.
    A reason phrase or body that says "rate limit" still names the status and path.
    """
    if not isinstance(error, urllib.error.HTTPError) or error.code not in {403, 429}:
        return None
    headers = error.headers
    remaining = _header(headers, "X-RateLimit-Remaining")
    if remaining != "0" and not _http_mentions_rate_limit(error):
        return None
    detail = http_error_detail(error)
    if remaining != "0":
        return (
            f"{RATE_LIMIT_FAILURE}: {detail}. "
            'Fix: export GITHUB_TOKEN="$(gh auth token)" '
            "(PowerShell: $env:GITHUB_TOKEN = gh auth token), or run `gh auth login` "
            "so the installer uses your GitHub login automatically; then rerun the same install command."
        )
    reset = _header(headers, "X-RateLimit-Reset")
    when = ""
    if reset.isdigit():
        minutes = max(0, round((int(reset) - time.time()) / 60))
        when = f"; it resets at {time.strftime('%H:%M UTC', time.gmtime(int(reset)))} (in about {minutes} min)"
    host = urllib.parse.urlsplit(url).hostname or "GitHub"
    _token, source = github_request_token()
    if source == "anonymous":
        quota = (
            f"{RATE_LIMIT_FAILURE}: the anonymous quota for {host} is spent{when}. "
            'Fix: export GITHUB_TOKEN="$(gh auth token)" '
            "(PowerShell: $env:GITHUB_TOKEN = gh auth token), or run `gh auth login` "
            "so the installer uses your GitHub login automatically; then rerun the same install command."
        )
    else:
        quota = (
            f"{RATE_LIMIT_FAILURE}: the quota of the token from {source} for {host} is spent{when}. "
            "Fix: wait for the reset, or export GITHUB_TOKEN with a different token; "
            "then rerun the same install command."
        )
    return f"{quota} Request: {detail}."


def valid_branch(branch: str) -> bool:
    parts = branch.split("/")
    return (
        re.fullmatch(r"[^\x00-\x20\x7f~^:?*\\\[\]]+", branch) is not None
        and not branch.startswith(("-", "/"))
        and not branch.endswith(("/", "."))
        and "//" not in branch
        and ".." not in branch
        and "@{" not in branch
        and branch != "HEAD"
        and all(part and not part.startswith(".") and not part.endswith(".lock") for part in parts)
    )


def is_transient_network_error(error: BaseException) -> bool:
    """True for blips worth a bounded exponential backoff (SSL EOF, GnuTLS, resets)."""
    if isinstance(error, urllib.error.HTTPError):
        retry_after = error.headers.get("Retry-After") if error.headers is not None else None
        return error.code in TRANSIENT_HTTP_STATUS or (
            error.code == 403 and retry_after is not None
        )
    if isinstance(error, (ConnectionError, TimeoutError, urllib.error.URLError)):
        return True
    if isinstance(error, ssl.SSLError):
        return True
    blob = f"{type(error).__name__}: {error}".upper()
    return any(marker in blob for marker in TRANSIENT_SSL_MARKERS)


def retry_delay(error: BaseException, attempt: int) -> float | None:
    """Per-attempt backoff; None means do not retry.

    CE 2026.10.31.8: ``ssl.SSLEOFError`` / UNEXPECTED_EOF used to return None
    (bare OSError path) and abort a 590-file raw download mid-tree. Treat SSL
    and marker-matched OSErrors as transient with exponential backoff.
    """
    if isinstance(error, urllib.error.HTTPError):
        retry_after = error.headers.get("Retry-After") if error.headers is not None else None
        if error.code not in TRANSIENT_HTTP_STATUS and not (
            error.code == 403 and retry_after is not None
        ):
            return None
        if retry_after is not None:
            delay = parse_retry_after(retry_after)
            if delay is None:
                return None
            return delay
        if error.code == 429:
            return MAX_RETRY_AFTER_SECONDS
        return RETRY_BASE_SECONDS * (2**attempt)
    if not is_transient_network_error(error):
        return None
    return RETRY_BASE_SECONDS * (2**attempt)


def rate_limit_reset_delay(error: BaseException) -> float | None:
    """One wait for a 403/429 that names ``X-RateLimit-Reset`` and not ``Retry-After``.

    The ceiling is ``MAX_RETRY_AFTER_SECONDS``, the same cap ``parse_retry_after`` uses.
    Callers sleep once and then fail; they do not open the request again.
    """
    if not isinstance(error, urllib.error.HTTPError) or error.code not in {403, 429}:
        return None
    headers = error.headers
    if headers is None or headers.get("Retry-After") is not None:
        return None
    if not _http_mentions_rate_limit(error):
        return None
    reset = _header(headers, "X-RateLimit-Reset")
    if not reset.isdigit():
        return None
    delay = max(0.0, int(reset) - time.time())
    if delay > MAX_RETRY_AFTER_SECONDS:
        return MAX_RETRY_AFTER_SECONDS
    return delay


class UpstreamReadError(RuntimeError):
    """A bounded upstream read failed. ``url_path`` is the path only, never a secret."""

    def __init__(self, message: str, *, url_path: str, http_status: int | None) -> None:
        super().__init__(message)
        self.url_path = url_path
        self.http_status = http_status


def safe_url_path(url: str) -> str:
    """Path of ``url`` with query, fragment, and userinfo removed."""
    path = urllib.parse.urlsplit(url).path or "/"
    if ".." in path.split("/"):
        return "/"
    path = re.sub(
        r"(?i)(token|secret|password|api_key)(=|/)[^/]+",
        r"\1\2<redacted>",
        path,
    )
    return path[:400]


def infer_read_purpose(url: str, purpose: str | None) -> str:
    """``download`` for source fetches; everything else stays a resolve read."""
    if purpose in {"download", "resolve"}:
        return purpose
    split = urllib.parse.urlsplit(url)
    host = (split.hostname or "").casefold()
    path = split.path.casefold()
    if host in {"raw.githubusercontent.com", "codeload.github.com"}:
        return "download"
    if (
        "git/trees/" in path
        or "/tarball/" in path
        or "/tar.gz/" in path
        or path.endswith(".tar.gz")
    ):
        return "download"
    return "resolve"


def upstream_read_failure_message(
    url: str, error: BaseException, attempts: int, purpose: str | None
) -> str:
    """Phase-specific cause. Resolve keeps the historical string; download names the HTTP status."""
    if infer_read_purpose(url, purpose) != "download":
        return "unable to resolve latest ChaosEngine from the configured upstream"
    status = error.code if isinstance(error, urllib.error.HTTPError) else None
    path = urllib.parse.urlsplit(url).path.casefold()
    label = (
        "tree"
        if "git/trees/" in path or "/tarball/" in path or "/tar.gz/" in path or path.endswith(".tar.gz")
        else "file"
    )
    status_text = f"HTTP {status} " if isinstance(status, int) else ""
    noun = "attempt" if attempts == 1 else "attempts"
    return (
        f"unable to download ChaosEngine source {label} "
        f"({status_text}after {attempts} {noun}): {safe_url_path(url)}"
    )


def _certificate_verify_failed(error: BaseException) -> bool:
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


def _system_ca_context() -> ssl.SSLContext | None:
    """OS trust store. Verification stays required. Never an unverified context."""
    context = ssl.create_default_context()
    loaded = False
    if sys.platform == "darwin":
        chunks: list[bytes] = []
        for keychain in (
            "/System/Library/Keychains/SystemRootCertificates.keychain",
            "/Library/Keychains/System.keychain",
        ):
            if not os.path.isfile(keychain):
                continue
            try:
                chunks.append(
                    subprocess.check_output(  # nosec B603 - fixed security argv, no shell.
                        ["/usr/bin/security", "find-certificate", "-a", "-p", keychain],
                        stderr=subprocess.DEVNULL,
                        timeout=15,
                    )
                )
            except (OSError, subprocess.SubprocessError):
                continue
        blob = b"".join(chunks)
        if b"BEGIN CERTIFICATE" in blob:
            # Bytes cadata is DER. PEM from `security -p` must be str.
            context.load_verify_locations(cadata=blob.decode("ascii"))
            loaded = True
    else:
        for candidate in (
            "/etc/ssl/certs/ca-certificates.crt",
            "/etc/pki/tls/certs/ca-bundle.crt",
            "/etc/ssl/cert.pem",
            "/etc/ssl/certs/ca-bundle.crt",
        ):
            if os.path.isfile(candidate):
                context.load_verify_locations(cafile=candidate)
                loaded = True
                break
    if not loaded or context.verify_mode != ssl.CERT_REQUIRED or not context.check_hostname:
        return None
    return context


def _open_request(opener, built, timeout: float):
    """Open once. On a missing issuer, retry once with the OS trust store.

    A caller-supplied opener is not replaced. Other errors are not retried.
    """
    try:
        try:
            return opener(built, timeout=timeout)
        except TypeError:
            return opener(built)
    except urllib.error.URLError as error:
        if opener is not urllib.request.urlopen or not _certificate_verify_failed(error):
            raise
        system = _system_ca_context()
        if system is None:
            raise
        return urllib.request.urlopen(built, timeout=timeout, context=system)


def read_response(
    opener,
    url: str,
    *,
    limit: int = MAX_RESPONSE_BYTES,
    sleeper=None,
    progress=None,
    purpose: str | None = None,
) -> bytes:
    sleeper = time.sleep if sleeper is None else sleeper
    for attempt in range(MAX_READ_ATTEMPTS):
        try:
            with _open_request(opener, request(url), 30) as response:
                chunks = []
                total = 0
                while chunk := response.read(min(64 * 1024, limit + 1 - total)):
                    chunks.append(chunk)
                    total += len(chunk)
                    if progress is not None:
                        progress(len(chunk))
                    if total > limit:
                        break
                value = b"".join(chunks)
            break
        except (OSError, TimeoutError, urllib.error.URLError) as error:
            try:
                delay = retry_delay(error, attempt)
            finally:
                if isinstance(error, urllib.error.HTTPError):
                    _remember_http_body(error)
                    error.close()
            if delay is None or attempt + 1 == MAX_READ_ATTEMPTS:
                limited = rate_limit_failure(error, url)
                if limited is not None:
                    raise RuntimeError(limited) from error
                status = error.code if isinstance(error, urllib.error.HTTPError) else None
                raise UpstreamReadError(
                    upstream_read_failure_message(url, error, attempt + 1, purpose),
                    url_path=safe_url_path(url),
                    http_status=status if isinstance(status, int) else None,
                ) from error
            sleeper(delay)
    if len(value) > limit:
        raise ValueError("ChaosEngine upstream response exceeds the download limit")
    return value


def normalize_repository(value: str) -> str:
    """Accept `owner/name` or `https://github.com/owner/name[.git]` (#6230).

    Anything else is returned unchanged so `resolve_latest` rejects it.
    """
    match = GITHUB_URL.fullmatch(value.strip())
    return match.group(1) if match else value


def _pinned_local_head() -> str | None:
    """HEAD of an explicit local clone. Used only after the network resolve fails."""
    env = os.environ.get(LOCAL_CLONE_ENV, "").strip()
    if not env:
        return None
    root = resolve_local_clone(env)
    if root is None:
        return None
    try:
        completed = subprocess.run(  # nosec B603 B607 - fixed git argv, checkout from the env.
            ["git", "-C", str(root), "rev-parse", "HEAD"],
            check=False,
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            timeout=15,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    commit = (completed.stdout or "").strip()
    if completed.returncode != 0 or COMMIT.fullmatch(commit) is None:
        return None
    return commit


def resolve_latest(repository: str, branch: str | None, opener=urllib.request.urlopen) -> tuple[str, str]:
    repository = normalize_repository(repository)
    components = repository.split("/")
    if (
        REPOSITORY.fullmatch(repository) is None
        or len(components) != 2
        or any(component in {".", ".."} for component in components)
    ):
        raise ValueError("repository must be an explicit GitHub owner/repository")
    if branch is None:
        try:
            repository_document = read_response(
                opener,
                f"https://api.github.com/repos/{repository}",
                purpose="resolve",
            )
        except (OSError, urllib.error.URLError, TimeoutError, RuntimeError):
            pinned = _pinned_local_head()
            if pinned is None:
                raise
            return pinned, "main"
        try:
            repository_value = json.loads(repository_document)
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ValueError("GitHub returned invalid repository metadata") from error
        branch = repository_value.get("default_branch") if isinstance(repository_value, dict) else None
        if not isinstance(branch, str):
            raise ValueError("GitHub returned invalid repository metadata")
    if not valid_branch(branch):
        raise ValueError("branch is invalid")
    if COMMIT.fullmatch(branch) is not None:
        return branch, branch
    encoded_branch = urllib.parse.quote(branch, safe="")
    try:
        document = read_response(
            opener,
            f"https://api.github.com/repos/{repository}/commits/{encoded_branch}",
            purpose="resolve",
        )
    except (OSError, urllib.error.URLError, TimeoutError, RuntimeError):
        pinned = _pinned_local_head()
        if pinned is None:
            raise
        return pinned, branch
    try:
        value = json.loads(document)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError("GitHub returned an invalid ChaosEngine revision") from error
    commit = value.get("sha") if isinstance(value, dict) else None
    if not isinstance(commit, str) or COMMIT.fullmatch(commit) is None:
        raise ValueError("GitHub returned an invalid ChaosEngine revision")
    return commit, branch


def is_pack_path(path: PurePosixPath) -> bool:
    """A project pack or add-on manifest file that ships beside the core.

    `<dir>/ce-pack/...` is a project pack; `<dir>/ce-addons/...` holds optional
    add-on manifests. Files an add-on includes from elsewhere are fetched only
    after the user selected it (`download_addon_files`).
    """
    return len(path.parts) >= 3 and path.parts[1] in {"ce-pack", "ce-addons"}


ADDON_FLAG = re.compile(r"--(with|without)-([a-z][a-z0-9-]*)")


def split_addon_flags(arguments: list[str]) -> tuple[set[str], set[str], list[str]]:
    """`--with-<addon>` / `--without-<addon>` are validated against manifests after download."""
    requested: set[str] = set()
    removed: set[str] = set()
    rest: list[str] = []
    for argument in arguments:
        match = ADDON_FLAG.fullmatch(argument)
        if match is None:
            rest.append(argument)
            continue
        (requested if match.group(1) == "with" else removed).add(match.group(2))
    return requested, removed, rest


def _select_addon_blobs(
    tree: list, destination: Path, patterns: list[tuple[PurePosixPath, str]]
) -> tuple[list[PurePosixPath], set[PurePosixPath]]:
    """Add-on blobs still missing under ``destination``, and which of them are ``100755``."""
    selected: list[PurePosixPath] = []
    executable: set[PurePosixPath] = set()
    for entry in tree:
        path = PurePosixPath(str(entry.get("path", "")))
        if entry.get("type") != "blob" or ".." in path.parts or path.is_absolute():
            continue
        if destination.joinpath(*path.parts).is_file():
            continue
        if not any(
            path.is_relative_to(base) and fnmatch.fnmatchcase(path.relative_to(base).as_posix(), pattern)
            for base, pattern in patterns
        ):
            continue
        size = entry.get("size")
        if not isinstance(size, int) or size < 0 or size > MAX_FILE_BYTES:
            raise ValueError("ChaosEngine source file exceeds the download limit")
        selected.append(path)
        if entry.get("mode") == "100755":
            executable.add(path)
    return selected, executable


def download_addon_files(
    repository: str,
    commit: str,
    destination: Path,
    source: Path,
    addons: tuple[str, ...],
    *,
    opener=urllib.request.urlopen,
    reporter: InstallReporter | None = None,
) -> int:
    """Fetch files selected repository-shipped add-ons include from outside their folder."""
    catalog_path = runtime_module(source, "addon_catalog.py")
    if not addons or not catalog_path.is_file():
        return 0
    catalog = types.SimpleNamespace(**runpy.run_path(str(catalog_path)))
    found = catalog.discover(source)
    patterns = []
    for name in addons:
        entry = found[name]
        if entry["internal"] or not entry["manifest"].get("include"):
            continue
        manifest_path = PurePosixPath(Path(entry["root"]).relative_to(destination).as_posix()) / catalog.MANIFEST
        patterns.extend(catalog.repository_paths(manifest_path, entry["manifest"]))
    if not patterns:
        return 0
    encoded_repository = "/".join(urllib.parse.quote(part, safe="") for part in repository.split("/"))
    document = read_response(
        opener,
        f"https://api.github.com/repos/{encoded_repository}/git/trees/{commit}?recursive=1",
        purpose="download",
    )
    value = json.loads(document)
    if not isinstance(value, dict) or value.get("truncated") is not False:
        raise ValueError("GitHub returned an incomplete ChaosEngine source tree")
    selected, executable = _select_addon_blobs(value.get("tree", []), destination, patterns)
    if len(selected) > MAX_FILES:
        raise ValueError("ChaosEngine add-on contains too many files")
    for path in selected:
        encoded_path = "/".join(urllib.parse.quote(part, safe="") for part in path.parts)
        content = read_response(
            opener,
            f"https://raw.githubusercontent.com/{encoded_repository}/{commit}/{encoded_path}",
            limit=MAX_FILE_BYTES,
            purpose="download",
        )
        target = destination.joinpath(*path.parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        if path in executable:
            mark_executable(target)
    if reporter is not None:
        reporter.trace(f"download {len(selected)} add-on files")
    return len(selected)


INSTALL_SOURCE_RECORD = ".chaos-engine-state/install-source.json"


def record_install_source(project: Path, repository: str, branch: str | None) -> None:
    """Keep the plain install source in local, untracked state for `maintain`.

    A portable manifest stores only digests and a consumer repository's origin is not
    the harness source, so `maintain` needs this record to rebuild the reinstall command.
    """
    path = Path(project) / INSTALL_SOURCE_RECORD
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {"repository": normalize_repository(repository), "branch": branch or ""}
    path.write_text(json.dumps(record) + "\n", encoding="utf-8")


def git_blob_sha1(content: bytes) -> str:
    """Git blob oid for *content* (sha1 of blob header + NUL + bytes)."""
    digest = hashlib.sha1()
    digest.update(b"blob " + str(len(content)).encode("ascii") + bytes([0]))
    digest.update(content)
    return digest.hexdigest()


def git_tree_sha1(entries: list[tuple[str, str, str]]) -> str:
    """Git tree oid. Each entry is ``(mode, name, hex_sha)``; directories use mode ``40000``."""

    def sort_key(item: tuple[str, str, str]) -> str:
        mode, name, _hexsha = item
        return name + "/" if mode == "40000" else name

    body = b"".join(
        f"{mode} {name}".encode("utf-8") + b"\0" + bytes.fromhex(hexsha)
        for mode, name, hexsha in sorted(entries, key=sort_key)
    )
    return hashlib.sha1(f"tree {len(body)}\0".encode("ascii") + body).hexdigest()


def source_directory_tree_sha(files: dict[str, tuple[bytes, bool]]) -> str:
    """Tree oid of one directory. Keys are relative posix paths; values are ``(bytes, executable)``."""
    nested: dict = {}
    for raw, (content, executable) in files.items():
        parts = PurePosixPath(raw).parts
        if not parts or any(part in {"", ".", ".."} for part in parts):
            raise ValueError("ChaosEngine source tree contains an unsafe path")
        node = nested
        for part in parts[:-1]:
            child = node.get(part)
            if child is None:
                child = {}
                node[part] = child
            elif not isinstance(child, dict):
                raise ValueError("ChaosEngine source tree has an unexpected layout")
            node = child
        if isinstance(node.get(parts[-1]), dict):
            raise ValueError("ChaosEngine source tree has an unexpected layout")
        node[parts[-1]] = (content, executable)
    return _hash_source_tree(nested)


def _hash_source_tree(node: dict) -> str:
    entries: list[tuple[str, str, str]] = []
    for name, value in node.items():
        if isinstance(value, dict):
            entries.append(("40000", name, _hash_source_tree(value)))
        else:
            content, executable = value
            entries.append(("100755" if executable else "100644", name, git_blob_sha1(content)))
    return git_tree_sha1(entries)



ORIGIN_ONLY_ROOT_FILES = frozenset(
    {
        "CONTRIBUTING.md",
        "CONTRIBUTORS.md",
        "CODE_OF_CONDUCT.md",
        "SECURITY.md",
        "CHANGELOG.md",
        "ROADMAP.md",
    }
)


REMOTE_MANIFEST_NAME = "chaosengine-manifest.json"
RELEASE_VERSION = re.compile(r"^v?\d+(?:\.\d+)?\.\d{8}(?:\.\d+)?$")
_SYNC_ACTIONS = frozenset({"unchanged", "update", "add", "restore", "edited", "stray", "remove"})


def normalize_payload(content: bytes) -> bytes:
    """Line-ending-only differences compare equal. The stored form is LF."""
    return content.replace(b"\r\n", b"\n").replace(b"\r", b"\n")


def payload_sha256(content: bytes) -> str:
    return hashlib.sha256(normalize_payload(content)).hexdigest()


def assert_safe_sync_path(path: str) -> PurePosixPath:
    relative = PurePosixPath(path)
    if (
        relative.is_absolute()
        or not relative.parts
        or ".." in relative.parts
        or any(part in {"", ".", ".."} for part in relative.parts)
    ):
        raise ValueError(f"CE-INSTALL-FAILED: unsafe path {path}")
    return relative


def plan_file_actions(
    remote_files: dict[str, dict[str, object]],
    base_files: dict[str, str],
    local_sha: dict[str, str],
) -> list[dict[str, object]]:
    """Compare remote manifest, installed base, and on-disk sha256.

    ``local_sha`` values are newline-normalized. A missing path is absent from the dict.
    """
    actions: list[dict[str, object]] = []
    paths = set(remote_files) | set(base_files) | set(local_sha)
    for path in sorted(paths):
        assert_safe_sync_path(path)
        remote = remote_files.get(path)
        base = base_files.get(path)
        local = local_sha.get(path)
        if path not in remote_files and path.startswith("addons/"):
            # Add-on payloads are published by the add-on step, not the core manifest.
            continue
        if path not in remote_files and path not in base_files:
            actions.append({"path": path, "action": "stray"})
            continue
        if path not in remote_files:
            actions.append({"path": path, "action": "remove", "edited": local is not None and local != base})
            continue
        remote_sha = str(remote.get("sha256") or "") if isinstance(remote, dict) else ""
        if local is None:
            actions.append({"path": path, "action": "add" if path not in base_files else "restore"})
            continue
        if base is not None and local == base and remote_sha == base:
            actions.append({"path": path, "action": "unchanged"})
            continue
        if base is not None and local == base and remote_sha != base:
            actions.append({"path": path, "action": "update"})
            continue
        if base is not None and local != base:
            actions.append({"path": path, "action": "edited", "remote": remote_sha})
            continue
        if local == remote_sha:
            actions.append({"path": path, "action": "unchanged"})
            continue
        actions.append({"path": path, "action": "add" if base is None else "update"})
    return actions


def sync_counts(actions: list[dict[str, object]]) -> dict[str, int]:
    counts = {name: 0 for name in sorted(_SYNC_ACTIONS)}
    for row in actions:
        action = str(row.get("action") or "")
        if action in counts:
            counts[action] += 1
    counts["updated"] = counts["update"]
    counts["added"] = counts["add"] + counts["restore"]
    return counts


def format_sync_counts(actions: list[dict[str, object]]) -> str:
    counts = sync_counts(actions)
    return f"{counts['updated']} updated, {counts['added']} added, {counts['unchanged']} unchanged"


def core_blob_cache_root() -> Path:
    """Same root as ``dependencies.download_cache_root``. Inlined: curl|bash has no package path."""
    override = os.environ.get("CHAOS_ENGINE_CACHE_DIR")
    if override:
        base = Path(override)
    elif os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or _bootstrap_home_dir() / "AppData/Local") / "chaos-engine"
    elif sys.platform == "darwin":
        base = _bootstrap_home_dir() / "Library/Caches/chaos-engine"
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME") or _bootstrap_home_dir() / ".cache") / "chaos-engine"
    return base / "downloads"


def cached_git_blob(sha: str) -> bytes | None:
    """Bytes previously stored under their git blob oid."""
    if not re.fullmatch(r"[0-9a-fA-F]{40}", sha or ""):
        return None
    path = core_blob_cache_root() / "git" / sha.casefold()
    try:
        if path.is_file() and not path.is_symlink():
            return path.read_bytes()
    except OSError:
        return None
    return None


def _store_cache_bytes(root: Path, name: str, content: bytes) -> None:
    """Best-effort cache write. A same-key race or a full disk must not fail the download."""
    temporary: Path | None = None
    try:
        root.mkdir(parents=True, exist_ok=True)
        target = root / name
        if target.exists():
            return
        temporary = root / f".{name}.{os.getpid()}.{threading.get_ident()}.tmp"
        temporary.write_bytes(content)
        os.replace(temporary, target)
        temporary = None
    except OSError:
        return
    finally:
        if temporary is not None:
            try:
                temporary.unlink()
            except OSError:
                pass


def store_git_blob(sha: str, content: bytes) -> None:
    if not re.fullmatch(r"[0-9a-fA-F]{40}", sha or ""):
        return
    _store_cache_bytes(core_blob_cache_root() / "git", sha.casefold(), content)


def cached_blob(digest: str) -> bytes | None:
    if not re.fullmatch(r"[0-9a-f]{64}", digest or ""):
        return None
    path = core_blob_cache_root() / digest
    try:
        if path.is_file() and not path.is_symlink():
            return path.read_bytes()
    except OSError:
        return None
    return None


def store_cached_blob(digest: str, content: bytes) -> None:
    if not re.fullmatch(r"[0-9a-f]{64}", digest or ""):
        return
    _store_cache_bytes(core_blob_cache_root(), digest, content)


def kept_edits_root(project: Path, stamp: str) -> Path:
    return project / ".chaos-engine-state" / "kept-edits" / stamp


def read_installed_file_index(project: Path) -> tuple[dict[str, str], dict[str, str]]:
    """Return ``(base sha256 by path, normalized local sha256 by path)`` for ``.chaos-engine``."""
    target = project / ".chaos-engine"
    base: dict[str, str] = {}
    manifest_path = target / "manifest.json"
    if manifest_path.is_file() and not manifest_path.is_symlink():
        try:
            document = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            document = {}
        files = document.get("files") if isinstance(document, dict) else None
        if isinstance(files, dict):
            base = {str(key): str(value) for key, value in files.items() if isinstance(value, str)}
    local: dict[str, str] = {}
    if not target.is_dir():
        return base, local
    for path in sorted(target.rglob("*")):
        if path.is_symlink() or not path.is_file():
            if path.is_symlink():
                raise ValueError(f"CE-INSTALL-FAILED: link in installed tree: {path}")
            continue
        relative = path.relative_to(target).as_posix()
        if relative == "manifest.json" or "__pycache__" in PurePosixPath(relative).parts or relative.endswith(".pyc"):
            continue
        if relative in {"runtime/entry-stamp", ".overlay-materialize.json"}:
            continue
        local[relative] = payload_sha256(path.read_bytes())
    return base, local


def _downloaded_tree_index(source: Path) -> dict[str, str]:
    if not source.is_dir():
        return {}
    index: dict[str, str] = {}
    for path in sorted(source.rglob("*")):
        if path.is_symlink() or not path.is_file():
            continue
        relative = path.relative_to(source).as_posix()
        parts = PurePosixPath(relative).parts
        if "__pycache__" in parts or relative.endswith(".pyc") or relative == "manifest.json":
            continue
        assert_safe_sync_path(relative)
        index[relative] = payload_sha256(path.read_bytes())
    return index


def _dry_run_runtime_module(project: Path, source: Path, name: str, module_name: str):
    """Load one runtime file by path. curl|bash must not import the runtime package."""
    for root in (source, project / ".chaos-engine", checkout_root()):
        path = runtime_module(root, name)
        if not path.is_file() or path.is_symlink():
            continue
        spec = importlib.util.spec_from_file_location(module_name, path)
        if spec is None or spec.loader is None:
            continue
        module = importlib.util.module_from_spec(spec)
        _prev = sys.modules.get(spec.name)
        sys.modules[spec.name] = module
        try:
            try:
                spec.loader.exec_module(module)
            except BaseException:
                if _prev is None:
                    sys.modules.pop(spec.name, None)
                else:
                    sys.modules[spec.name] = _prev
                raise
        except (OSError, SyntaxError, ImportError, ValueError):
            continue
        return module
    return None


def _dry_run_hosts_module(project: Path, source: Path):
    """Load hosts.py by path; curl|bash must not import the runtime package."""
    return _dry_run_runtime_module(project, source, "hosts.py", "ce_dry_run_receipts")


def _retired_receipt_removals(project: Path, hosts) -> list[str]:
    try:
        receipt, _raw = hosts.read_receipt(project)
        previous_after = receipt.get("after")
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return []
    if not isinstance(previous_after, dict):
        return []
    if previous_after and any(isinstance(item, str) for item in previous_after.values()):
        try:
            previous_after = hosts.decode_images(previous_after, nullable=True)
        except (OSError, ValueError, TypeError, AttributeError):
            return []
    try:
        retired = hosts.retired_receipt_paths(previous_after)
    except (OSError, ValueError, TypeError, AttributeError):
        return []
    removals: list[str] = []
    for relative in retired:
        expected = previous_after.get(relative)
        if not isinstance(relative, str) or not isinstance(expected, bytes):
            continue
        path = project / relative
        try:
            current = path.read_bytes() if path.is_file() and not path.is_symlink() else None
        except OSError:
            current = None
        if current == expected:
            removals.append(relative)
    return removals


def plan_dry_run_file_actions(
    project: Path, source: Path
) -> tuple[list[dict[str, object]], str | None]:
    """Diff a downloaded tree against the installed overlay without writing anything."""
    try:
        remote = _downloaded_tree_index(source)
    except (OSError, ValueError):
        return [], "downloaded tree could not be compared"
    if not remote:
        return [], "downloaded tree could not be compared"
    base, local = read_installed_file_index(project)
    remote_files = {path: {"sha256": digest} for path, digest in remote.items()}
    try:
        actions = plan_file_actions(remote_files, base, local)
    except (OSError, ValueError):
        return [], "downloaded tree could not be compared"
    hosts = _dry_run_hosts_module(project, source)
    if hosts is not None:
        planned = {str(row.get("path")) for row in actions}
        for relative in _retired_receipt_removals(project, hosts):
            if relative not in planned:
                actions.append({"path": relative, "action": "remove", "retired": True})
                planned.add(relative)
    return actions, None


# uninstall name None: hosts.install writes the path on every upgrade. A host
# flag does not uninstall it. Shim hosts still uninstall when they are not selected.
_HOST_SURFACE_FILES = (
    ("cursor", ".cursor/hooks.json", "uninstall_cursor"),
    ("opencode", ".opencode/plugins/chaos-engine/index.js", "uninstall_opencode"),
    ("antigravity", ".agents/hooks.json", "uninstall_antigravity"),
    ("claude", ".claude/settings.json", None),
    ("codex", ".codex/hooks.json", None),
    ("copilot", ".github/hooks/chaos-engine.json", None),
    ("gemini", ".gemini/settings.json", None),
    ("grok", ".grok/hooks/lifecycle.json", None),
)
_OPENCODE_LEGACY_PLUGIN = ".opencode/plugins/chaos-engine-receipt.js"
# install RECEIPT_SHIM_TARGETS. Receipt-owned means this set and managed_paths.
_RECEIPT_SHIM_RELATIVES = (
    ".cursor/hooks.json",
    ".opencode/plugins/chaos-engine/index.js",
    ".agents/hooks.json",
)


def _hook_surfaces_module(project: Path, source: Path):
    """Load hook_surfaces.py by path. curl|bash must not import the runtime package."""
    for root in (source, project / ".chaos-engine", checkout_root()):
        path = runtime_module(root, "hook_surfaces.py")
        if not path.is_file() or path.is_symlink():
            continue
        spec = importlib.util.spec_from_file_location("ce_dry_run_hook_surfaces", path)
        if spec is None or spec.loader is None:
            continue
        module = importlib.util.module_from_spec(spec)
        _prev = sys.modules.get(spec.name)
        sys.modules[spec.name] = module
        try:
            try:
                spec.loader.exec_module(module)
            except BaseException:
                if _prev is None:
                    sys.modules.pop(spec.name, None)
                else:
                    sys.modules[spec.name] = _prev
                raise
        except (OSError, SyntaxError, ImportError, ValueError):
            continue
        return module
    return None


def _uninstall_would_unlink(project: Path, relative: str, uninstall) -> bool:
    """True when the real uninstall would unlink this file. The project is not written."""
    target = project / relative
    if not target.is_file() or target.is_symlink():
        return False
    with tempfile.TemporaryDirectory() as temporary:
        copy_root = Path(temporary)
        copy = copy_root / relative
        copy.parent.mkdir(parents=True, exist_ok=True)
        copy.write_bytes(target.read_bytes())
        try:
            uninstall(copy_root)
        except (OSError, ValueError, TypeError):
            return False
        return not copy.exists()


def _consumer_tracked_shims(project: Path, source: Path, relatives: tuple[str, ...]) -> set[str]:
    """Paths completion restore will not rewrite because consumer mode keeps them tracked."""
    module = _dry_run_runtime_module(
        project, source, "consumer_mode.py", "ce_dry_run_consumer_mode"
    )
    if module is None:
        return set()
    try:
        if not module.enabled(project):
            return set()
        tracked = module.tracked(project, relatives)
    except (OSError, ValueError, TypeError, AttributeError):
        return set()
    if not isinstance(tracked, (set, list, tuple, frozenset)):
        return set()
    return {item for item in tracked if isinstance(item, str)}


def _receipt_restored_shims(project: Path, source: Path) -> frozenset[str]:
    """Shim paths completion restore would write back after unwire.

    Omit a dry-run remove only for these. Cursor and OpenCode are not managed,
    so an uninstall that unlinks them stays a real removal.
    """
    hosts = _dry_run_hosts_module(project, source)
    if hosts is None:
        return frozenset()
    try:
        managed = hosts.managed_paths()
    except (OSError, ValueError, AttributeError, TypeError):
        return frozenset()
    if not isinstance(managed, (tuple, list, set, frozenset)):
        return frozenset()
    candidates = tuple(
        relative for relative in _RECEIPT_SHIM_RELATIVES if relative in managed
    )
    if not candidates:
        return frozenset()
    tracked = _consumer_tracked_shims(project, source, candidates)
    candidates = tuple(relative for relative in candidates if relative not in tracked)
    if not candidates:
        return frozenset()
    try:
        receipt, raw = hosts.read_receipt(project)
    except (OSError, ValueError, TypeError, AttributeError, KeyError):
        return frozenset()
    if not isinstance(receipt, dict) or receipt.get("phase") != "installed":
        return frozenset()
    # read_receipt backfills missing paths from the live tree. Restore runs
    # after unwire, so only keys stored in the receipt after-image count.
    try:
        document = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError, TypeError, AttributeError):
        return frozenset()
    stored_after = document.get("after") if isinstance(document, dict) else None
    if not isinstance(stored_after, dict):
        return frozenset()
    try:
        after = hosts.decode_images(receipt.get("after"), nullable=True)
    except (OSError, ValueError, TypeError, AttributeError):
        return frozenset()
    if not isinstance(after, dict):
        return frozenset()
    return frozenset(
        relative
        for relative in candidates
        if relative in stored_after and isinstance(after.get(relative), bytes)
    )


def dry_run_host_surface_actions(
    project: Path, source: Path, hosts: tuple[str, ...] | None
) -> list[dict[str, object]]:
    """Plan host-surface adds, updates, and owned removals without writing the project."""
    surfaces = _hook_surfaces_module(project, source)
    if surfaces is None:
        return []
    # No host flag wires every shim. An explicit set unwires the others.
    if hosts is None:
        selected = {host for host, _relative, _uninstall in _HOST_SURFACE_FILES}
    else:
        selected = set(hosts)
    rows: list[dict[str, object]] = []
    restored = frozenset()
    if any(
        host not in selected and uninstall_name is not None
        for host, _relative, uninstall_name in _HOST_SURFACE_FILES
    ):
        restored = _receipt_restored_shims(project, source)
    explicit_hosts = hosts is not None
    for host, relative, uninstall_name in _HOST_SURFACE_FILES:
        target = project / relative
        if host in selected or (not explicit_hosts and uninstall_name is None):
            exists = target.is_file() and not target.is_symlink()
            rows.append({"path": relative, "action": "update" if exists else "add", "host_surface": True})
            continue
        if not uninstall_name:
            continue
        uninstall = getattr(surfaces, uninstall_name, None)
        if not callable(uninstall):
            continue
        if _uninstall_would_unlink(project, relative, uninstall):
            if relative in restored:
                continue
            rows.append({
                "path": relative,
                "action": "remove",
                "untracked": True,
                "host_surface": True,
            })
    legacy_uninstall = getattr(surfaces, "uninstall_opencode", None)
    if callable(legacy_uninstall) and _uninstall_would_unlink(
        project, _OPENCODE_LEGACY_PLUGIN, legacy_uninstall
    ):
        rows.append({
            "path": _OPENCODE_LEGACY_PLUGIN,
            "action": "remove",
            "untracked": True,
            "host_surface": True,
        })
    return rows


def _is_addon_receipt_path(path: str) -> bool:
    parts = PurePosixPath(path).parts
    return len(parts) == 3 and parts[0] == "addons" and parts[2] == "receipt.json"


def _is_retro_export_path(path: str) -> bool:
    return path.replace("\\", "/") in {"retro/rules.json", "retro/ledger.jsonl"}


def verify_named_paths(target: Path) -> list[str]:
    """Owned paths whose raw bytes differ from the manifest digest.

    The manifest stores ``file_sha256`` of the original bytes. A newline-normalized
    hash false-positives a CR checkout. Add-on receipts and retro exports are not ownership.
    """
    project = target.parent if target.name == ".chaos-engine" else target
    base, _local = read_installed_file_index(project)
    root = project / ".chaos-engine"
    drifted: list[str] = []
    for path, digest in base.items():
        if _is_addon_receipt_path(path) or _is_retro_export_path(path):
            continue
        file = root / path
        if file.is_symlink() or not file.is_file():
            drifted.append(path)
            continue
        if hashlib.sha256(file.read_bytes()).hexdigest() != digest:
            drifted.append(path)
    return sorted(drifted)


class SyncKeepEdits(SystemExit):
    """``--keep-edits`` found user edits. Exit 3 and do not publish."""

    def __init__(self, paths: list[str]):
        super().__init__(3)
        self.paths = list(paths)


class DryRunDone(Exception):
    """The plan was printed and nothing under the project was published."""

    def __init__(
        self,
        actions: list[dict[str, object]],
        commit: str,
        *,
        missing_reason: str | None = None,
    ):
        super().__init__("dry-run")
        self.actions = actions
        self.commit = commit
        self.missing_reason = missing_reason


def omitted_source_relative(relative: PurePosixPath) -> bool:
    """Brand masters, research notes, repo community files, CI and repo tests are not part of the portable core."""
    return (
        relative.parts[:2] == ("assets", "brand")
        or relative.parts[:1] in {(".github",), (".agents",), (".grok",), ("tests",), ("experiments",), ("graphify-out",), ("docs",)}
        or relative.as_posix() in ORIGIN_ONLY_ROOT_FILES
        or relative.as_posix() == REMOTE_MANIFEST_NAME
    )


def _select_source_blobs(
    tree: list,
) -> tuple[list[tuple[PurePosixPath, int, str]], int, set[PurePosixPath]]:
    """Bounded ChaosEngine and pack blobs to download, their total size, and the ``100755`` ones.

    Each selected row is ``(path, size, blob_sha)`` so ``fetch_blob`` can verify
    content against the tree oid after download/retry (not size alone).
    """
    selected: list[tuple[PurePosixPath, int, str]] = []
    executable: set[PurePosixPath] = set()
    total = 0
    for entry in tree:
        if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
            raise ValueError("GitHub returned an invalid ChaosEngine source tree")
        path = PurePosixPath(entry["path"])
        if path.is_absolute() or ".." in path.parts or not path.parts:
            raise ValueError("ChaosEngine source tree contains an unsafe path")
        if path.parts[0] != "chaos-engine" and not is_pack_path(path):
            continue
        if entry.get("type") == "tree":
            continue
        if entry.get("type") != "blob" or entry.get("mode") not in {"100644", "100755"}:
            raise ValueError("ChaosEngine source tree contains an unsupported entry")
        # Omit before the size gate. An experiments blob over MAX_FILE_BYTES is not installed.
        # Pack blobs stay on the size gate: they are not chaos-engine relative paths.
        if path.parts[0] == "chaos-engine" and not is_pack_path(path):
            relative = PurePosixPath(*path.parts[1:])
            if not relative.parts:
                raise ValueError("ChaosEngine source tree has an unexpected layout")
            if omitted_source_relative(relative):
                continue
        size = entry.get("size")
        if not isinstance(size, int) or size < 0 or size > MAX_FILE_BYTES:
            raise ValueError("ChaosEngine source file exceeds the download limit")
        sha = entry.get("sha")
        if not isinstance(sha, str) or len(sha) != 40:
            raise ValueError("ChaosEngine source tree entry is missing a blob sha")
        if entry.get("mode") == "100755":
            executable.add(path)
        if is_pack_path(path):
            selected.append((path, size, sha))
            total += size
            continue
        selected.append((path, size, sha))
        total += size
    return selected, total, executable


def mark_executable(path: Path) -> None:
    """Keep a Git ``100755`` blob runnable; raw downloads arrive as plain files."""
    mode = path.stat().st_mode
    path.chmod(mode | ((mode & 0o444) >> 2))


def resolve_local_clone(explicit: str | Path | None = None) -> Path | None:
    """Return a usable local repo root containing ``chaos-engine/``, or None.

    Order: explicit arg → ``CHAOS_ENGINE_LOCAL_CLONE`` env → this source tree.
    No absolute machine paths are embedded (portable-core guard).
    """
    candidates: list[Path] = []
    if explicit is not None:
        candidates.append(Path(explicit))
    env = os.environ.get(LOCAL_CLONE_ENV, "").strip()
    if env:
        candidates.append(Path(env))
    # The checkout that shipped this bootstrap.py (same repo the bot is in).
    # A repository-root source checkout ships bootstrap.py at its root (#8057 R1).
    # Only a git checkout qualifies, so an installed overlay is never a source.
    # It is tried before the parent directory so a sibling tree never wins.
    here = checkout_root()
    if (here / ".git").exists() and _portable_skill(here).is_file():
        candidates.append(here)
    candidates.append(checkout_root().parent)
    seen: set[Path] = set()
    for candidate in candidates:
        try:
            root = candidate.resolve()
        except OSError:
            continue
        if root in seen:
            continue
        seen.add(root)
        # Root layout first, then the legacy nested folder (#8057 R1).
        has_install = (root / "install.py").is_file() or (root / "installer" / "install.py").is_file()
        if _portable_skill(root).is_file() and has_install and (root / "VERSION").is_file():
            return root
        ce = root / "chaos-engine"
        if not ce.is_dir():
            # Allow pointing straight at chaos-engine/
            nested_install = (root / "install.py").is_file() or (root / "installer" / "install.py").is_file()
            if nested_install and (root / "VERSION").is_file():
                return root.parent if (root.name == "chaos-engine" and not (root / ".git").exists() and not (root / "harness").is_dir()) else root
            continue
        if (ce / "install.py").is_file() or (ce / "installer" / "install.py").is_file():
            if (ce / "VERSION").is_file() or (root / "VERSION").is_file():
                return root
    return None


def copy_source_from_local_clone(
    local_root: Path,
    destination: Path,
    *,
    reporter: InstallReporter | None = None,
) -> Path:
    """Copy the bounded ChaosEngine subtree from a local clone (network fallback)."""
    local_root = Path(local_root).resolve()
    if _portable_skill(local_root).is_file():
        # Repository-root layout wins over a nested folder (#8057 R1).
        source_src = local_root
    else:
        source_src = local_root / "chaos-engine"
    if not source_src.is_dir():
        raise ValueError(f"local clone missing chaos-engine/: {local_root}")
    source = destination / "chaos-engine"
    if source.exists():
        shutil.rmtree(source)
    caches = shutil.ignore_patterns("__pycache__", ".pytest_cache", "*.pyc", ".git")

    def ignore(directory: str, names: list[str]) -> set[str]:
        # Same omit rule as the remote download, applied to source-relative paths.
        skipped = set(caches(directory, names))
        # A symlink that leaves the clone is not source. Follow it and relative_to raises.
        try:
            base = Path(directory).resolve().relative_to(source_src.resolve())
        except ValueError:
            return set(names)
        for name in list(names):
            candidate = Path(directory) / name
            try:
                if candidate.is_symlink() and not candidate.resolve().is_relative_to(source_src.resolve()):
                    skipped.add(name)
            except OSError:
                skipped.add(name)
        # relative_to(self) is '.'; that prefix must not hide root omit rules.
        parts = () if base.parts == (".",) else base.parts
        for name in names:
            relative = PurePosixPath(*parts, name)
            if omitted_source_relative(relative):
                skipped.add(name)
        if not parts:
            # A repo-root tempfile directory is not source.
            skipped.update(name for name in names if name.startswith("tmp"))
        return skipped

    try:
        shutil.copytree(source_src, source, ignore=ignore)
    except shutil.Error as error:
        rows = error.args[0] if error.args else []
        vanished_temp = rows and all(
            isinstance(row, tuple)
            and len(row) >= 3
            and Path(str(row[0])).name.startswith("tmp")
            and "No such file or directory" in str(row[2])
            for row in rows
        )
        if not vanished_temp:
            raise
    has_flat = (source / "skills/chaos-engine/SKILL.md").is_file()
    has_harness = (source / "harness/skills/chaos-engine/SKILL.md").is_file()
    if not has_flat and not has_harness:
        raise ValueError("local ChaosEngine clone is incomplete")
    if reporter is not None:
        reporter.trace("local-clone fallback")
    return source


def _rewrite_fixture_url(url: str) -> str:
    origin = os.environ.get("CHAOS_ENGINE_FIXTURE_ORIGIN", "").strip().rstrip("/")
    if not origin:
        return url
    for prefix in (
        "https://raw.githubusercontent.com",
        "https://api.github.com",
        "https://codeload.github.com",
        "https://github.com",
    ):
        if url.startswith(prefix):
            return origin + url[len(prefix) :]
    return url


def _opening(opener, url: str, timeout: float = 60, *, rewrite: bool = True):
    target = _rewrite_fixture_url(url) if rewrite else url
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "ChaosEngine-bootstrap"}
    host = (urllib.parse.urlsplit(target).hostname or "").casefold()
    if host in GITHUB_TOKEN_HOSTS:
        token, _source = github_request_token()
        if token:
            headers["Authorization"] = f"Bearer {token}"
    built = urllib.request.Request(target, headers=headers)
    return _open_request(opener, built, timeout)


def _read_url_bytes(opener, url: str, *, limit: int = 8_000_000, rewrite: bool = True) -> bytes:
    with _opening(opener, url, rewrite=rewrite) as response:
        payload = response.read(limit + 1)
    if len(payload) > limit:
        raise ValueError("CE-INSTALL-FAILED: response exceeds the download limit")
    return payload


def _manifest_document(payload: bytes) -> dict[str, object] | None:
    try:
        document = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(document, dict) or not isinstance(document.get("files"), dict):
        return None
    return document


def fetch_remote_manifest(repository: str, commit: str, opener) -> dict[str, object] | None:
    """One manifest request. ``None`` when this revision does not publish one."""
    encoded = "/".join(urllib.parse.quote(part, safe="") for part in repository.split("/"))
    url = f"https://raw.githubusercontent.com/{encoded}/{commit}/{REMOTE_MANIFEST_NAME}"
    try:
        payload = _read_url_bytes(opener, url)
    except (OSError, urllib.error.URLError, ValueError, KeyError, TypeError):
        return None
    return _manifest_document(payload)


def verify_release_manifest(repository: str, version: str, opener) -> dict[str, object]:
    """Check the release ``.sha256`` before any blob download. A mismatch refuses the pin."""
    tag = version if version.startswith("v") else f"v{version}"
    encoded = "/".join(urllib.parse.quote(part, safe="") for part in repository.split("/"))
    base = f"https://github.com/{encoded}/releases/download/{urllib.parse.quote(tag, safe='')}"
    manifest_bytes = _read_url_bytes(opener, f"{base}/{REMOTE_MANIFEST_NAME}")
    digest_bytes = _read_url_bytes(opener, f"{base}/{REMOTE_MANIFEST_NAME}.sha256")
    expected = digest_bytes.decode("utf-8", "replace").strip().split()[0].lower()
    actual = hashlib.sha256(manifest_bytes).hexdigest()
    if expected != actual:
        raise ValueError("CE-INSTALL-FAILED: release manifest sha256 does not match")
    attestation = f"{base}/{REMOTE_MANIFEST_NAME}.intoto.jsonl"
    try:
        evidence = _read_url_bytes(opener, attestation)
    except (OSError, urllib.error.URLError, ValueError):
        evidence = b""
    if evidence and actual not in evidence.decode("utf-8", "replace"):
        raise ValueError("CE-INSTALL-FAILED: release attestation does not match the manifest")
    document = _manifest_document(manifest_bytes)
    if document is None:
        raise ValueError("CE-INSTALL-FAILED: release manifest is invalid")
    return document


def _stage_dir(project: Path, commit: str) -> Path:
    return project / ".chaos-engine-state" / "stage" / commit


def _blob_matches(content: bytes, digest: str, blob_sha: str) -> bool:
    if digest and payload_sha256(content) != digest and hashlib.sha256(content).hexdigest() != digest:
        return False
    if blob_sha and git_blob_sha1(normalize_payload(content)) != blob_sha and git_blob_sha1(content) != blob_sha:
        return False
    return True


def _copy_kept(project: Path, stamp: str, relative: str, source: Path) -> None:
    destination = kept_edits_root(project, stamp) / relative
    destination.parent.mkdir(parents=True, exist_ok=True)
    if source.is_symlink():
        raise ValueError(f"CE-INSTALL-FAILED: refusing to keep a link: {relative}")
    shutil.copy2(source, destination)


def materialize_manifest_sync(
    project: Path,
    destination: Path,
    manifest: dict[str, object],
    *,
    opener,
    repository: str,
    offline: bool = False,
    keep_edits: bool = False,
    force: bool = False,
    dry_run: bool = False,
) -> tuple[Path, list[dict[str, object]]]:
    """Build a source tree from the remote manifest, downloading only add/update/restore."""
    commit = str(manifest.get("commit") or "")
    if COMMIT.fullmatch(commit) is None:
        raise ValueError("CE-INSTALL-FAILED: manifest commit is invalid")
    remote_files = manifest.get("files")
    if not isinstance(remote_files, dict):
        raise ValueError("CE-INSTALL-FAILED: manifest files are invalid")
    typed: dict[str, dict[str, object]] = {}
    for key, value in remote_files.items():
        assert_safe_sync_path(str(key))
        if not isinstance(value, dict):
            raise ValueError("CE-INSTALL-FAILED: manifest entry is invalid")
        mode = str(value.get("mode") or "100644")
        if mode not in {"100644", "100755"}:
            raise ValueError("CE-INSTALL-FAILED: unsupported manifest mode")
        typed[str(key)] = value
    base, local = read_installed_file_index(project)
    actions = plan_file_actions(typed, base, local)
    edited = [str(row["path"]) for row in actions if row["action"] == "edited"]
    if keep_edits and edited:
        raise SyncKeepEdits(edited)
    materialize_manifest_sync.downloads = 0  # type: ignore[attr-defined]
    if os.environ.get("CHAOS_ENGINE_QUIET") != "1":
        print("Will do: " + format_sync_counts(actions), file=sys.stderr)
    if dry_run:
        return destination / "chaos-engine", actions
    installed = project / ".chaos-engine"
    stage = _stage_dir(project, commit)
    encoded_repo = "/".join(urllib.parse.quote(part, safe="") for part in repository.split("/"))
    root_layout = manifest.get("rootLayout") is not False
    missing: list[str] = []
    for row in actions:
        action = str(row["action"])
        if action in {"unchanged", "stray", "remove"}:
            continue
        path = str(row["path"])
        meta = typed[path]
        digest = str(meta.get("sha256") or "")
        blob_sha = str(meta.get("gitBlobSha1") or "")
        staged = stage / path
        if staged.is_file() and not staged.is_symlink() and _blob_matches(staged.read_bytes(), digest, blob_sha):
            continue
        cached = cached_blob(digest) if digest else None
        if cached is not None and _blob_matches(cached, digest, blob_sha):
            continue
        missing.append(path)
    if offline and missing:
        raise ValueError("CE-INSTALL-FAILED: offline cache miss: " + ", ".join(missing))
    payloads: dict[str, bytes] = {}
    downloads = 0
    for row in actions:
        action = str(row["action"])
        if action in {"unchanged", "stray", "remove"}:
            continue
        path = str(row["path"])
        installed_path = installed / path
        if installed_path.is_symlink() or (stage / path).is_symlink():
            raise ValueError(f"CE-INSTALL-FAILED: link: {path}")
        meta = typed[path]
        digest = str(meta.get("sha256") or "")
        blob_sha = str(meta.get("gitBlobSha1") or "")
        content: bytes | None = None
        staged = stage / path
        if staged.is_file() and not staged.is_symlink() and _blob_matches(staged.read_bytes(), digest, blob_sha):
            content = staged.read_bytes()
        if content is None and digest:
            cached = cached_blob(digest)
            if cached is not None and _blob_matches(cached, digest, blob_sha):
                content = cached
        if content is None:
            if offline:
                raise ValueError(f"CE-INSTALL-FAILED: offline cache miss: {path}")
            remote_path = path if root_layout else f"chaos-engine/{path}"
            url = f"https://raw.githubusercontent.com/{encoded_repo}/{commit}/{remote_path}"
            content = _read_url_bytes(opener, url)
            downloads += 1
            if not _blob_matches(content, digest, blob_sha):
                raise ValueError(f"CE-INSTALL-FAILED: sha256 mismatch: {path}")
            staged.parent.mkdir(parents=True, exist_ok=True)
            if staged.is_symlink():
                raise ValueError(f"CE-INSTALL-FAILED: link: {path}")
            staged.write_bytes(content)
            if digest:
                store_cached_blob(digest, normalize_payload(content))
        payloads[path] = content
    materialize_manifest_sync.downloads = downloads  # type: ignore[attr-defined]
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    if not force:
        for row in actions:
            action = str(row["action"])
            if action not in {"edited", "stray", "remove"}:
                continue
            path = str(row["path"])
            installed_path = installed / path
            if installed_path.is_symlink():
                raise ValueError(f"CE-INSTALL-FAILED: link: {path}")
            if installed_path.is_file():
                _copy_kept(project, stamp, path, installed_path)
    source = destination / "chaos-engine"
    if source.exists():
        shutil.rmtree(source)
    source.mkdir(parents=True, exist_ok=True)
    for row in actions:
        path = str(row["path"])
        action = str(row["action"])
        if action in {"stray", "remove"}:
            continue
        meta = typed[path]
        target = source / path
        target.parent.mkdir(parents=True, exist_ok=True)
        if action == "unchanged" and (installed / path).is_file():
            raw = (installed / path).read_bytes()
            shutil.copy2(installed / path, target)
            if normalize_payload(raw) != raw:
                target.write_bytes(normalize_payload(raw))
            continue
        content = payloads[path]
        target.write_bytes(normalize_payload(content))
        if str(meta.get("mode")) == "100755":
            mark_executable(target)
    if os.environ.get("CHAOS_ENGINE_QUIET") != "1":
        print(format_sync_counts(actions), file=sys.stderr)
        edited = [str(row["path"]) for row in actions if row["action"] == "edited"]
        if edited and not force:
            print("kept edits: " + ", ".join(edited), file=sys.stderr)
            print(kept_edits_root(project, stamp).as_posix(), file=sys.stderr)
    has_flat = (source / "skills/chaos-engine/SKILL.md").is_file()
    has_harness = (source / "harness/skills/chaos-engine/SKILL.md").is_file()
    if not has_flat and not has_harness:
        raise ValueError("ChaosEngine source tree is incomplete")
    return source, actions


def download_source(
    repository: str,
    commit: str,
    destination: Path,
    *,
    opener=urllib.request.urlopen,
    reporter: InstallReporter | None = None,
    local_clone: str | Path | None = None,
    project: Path | None = None,
) -> Path:
    """Per-file download with SSL retries; fall back to a local clone on network failure."""
    download_source.last_root_layout = True  # type: ignore[attr-defined]
    download_source.last_actions = []  # type: ignore[attr-defined]
    download_source.last_manifest_used = False  # type: ignore[attr-defined]
    if project is not None and (project / ".chaos-engine" / "manifest.json").is_file():
        try:
            manifest = fetch_remote_manifest(repository, commit, opener)
            if manifest is not None and str(manifest.get("commit") or commit) in {commit, str(manifest.get("commit"))}:
                if manifest.get("commit") in {None, ""}:
                    manifest = dict(manifest)
                    manifest["commit"] = commit
                source, actions = materialize_manifest_sync(
                    project,
                    destination,
                    manifest,
                    opener=opener,
                    repository=repository,
                    offline=os.environ.get("CHAOS_ENGINE_OFFLINE") == "1",
                    keep_edits=os.environ.get("CHAOS_ENGINE_KEEP_EDITS") == "1",
                    force=os.environ.get("CHAOS_ENGINE_FORCE") == "1",
                    dry_run=os.environ.get("CHAOS_ENGINE_DRY_RUN") == "1",
                )
                download_source.last_root_layout = manifest.get("rootLayout") is not False  # type: ignore[attr-defined]
                download_source.last_actions = actions  # type: ignore[attr-defined]
                download_source.last_manifest_used = True  # type: ignore[attr-defined]
                download_source.last_downloads = int(getattr(materialize_manifest_sync, "downloads", 0))  # type: ignore[attr-defined]
                if reporter is not None:
                    reporter.trace(format_sync_counts(actions))
                return source
        except SyncKeepEdits:
            raise
        except ValueError as error:
            if str(error).startswith("CE-INSTALL-FAILED"):
                raise
        except (OSError, urllib.error.URLError, KeyError, TypeError):
            pass
    try:
        source = download_source_remote(
            repository, commit, destination, opener=opener, reporter=reporter, project=project
        )
        download_source.last_root_layout = bool(getattr(download_source_remote, "last_root_layout", True))  # type: ignore[attr-defined]
        return source
    except (RuntimeError, OSError, urllib.error.URLError) as error:
        blob = f"{type(error).__name__}: {error}".upper()
        networkish = (
            is_transient_network_error(error)
            or "UNABLE TO RESOLVE" in blob
            or any(marker in blob for marker in TRANSIENT_SSL_MARKERS)
            or isinstance(error, RuntimeError)
        )
        if not networkish:
            raise
        trace_upstream_failure(reporter, error)
        root = resolve_local_clone(local_clone)
        if root is None:
            raise
        if reporter is not None:
            reporter.trace(
                f"download failed ({type(error).__name__}); falling back to local clone"
            )
        return copy_source_from_local_clone(root, destination, reporter=reporter)


def _parse_git_tree(document: bytes) -> list:
    try:
        value = json.loads(document)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError("GitHub returned an invalid ChaosEngine source tree") from error
    if not isinstance(value, dict) or value.get("truncated") is not False:
        raise ValueError("GitHub returned an incomplete ChaosEngine source tree")
    tree = value.get("tree")
    if not isinstance(tree, list):
        raise ValueError("GitHub returned an invalid ChaosEngine source tree")
    return tree


def _tree_lists_chaos_engine_paths(tree: list) -> bool:
    """True when paths are already repository-relative (fixture or expanded tree).

    A non-recursive root listing names ``chaos-engine`` itself as a tree and is not expanded.
    """
    for entry in tree:
        if not isinstance(entry, dict):
            continue
        path = entry.get("path")
        if not isinstance(path, str):
            continue
        if path == "chaos-engine" and entry.get("type") == "tree":
            continue
        if path == "chaos-engine" or path.startswith("chaos-engine/"):
            return True
    return False


def _tree_sha(entry: dict | None) -> str | None:
    if not isinstance(entry, dict):
        return None
    sha = entry.get("sha")
    if isinstance(sha, str) and COMMIT.fullmatch(sha):
        return sha
    return None


def _read_git_tree(opener, encoded_repository: str, sha: str, *, recursive: bool) -> list:
    suffix = "?recursive=1" if recursive else ""
    url = f"https://api.github.com/repos/{encoded_repository}/git/trees/{sha}{suffix}"
    return _parse_git_tree(read_response(opener, url, purpose="download"))


def _prefix_tree(tree: list, prefix: str) -> list:
    """Prefix a subtree so selectors keep repository-relative paths."""
    prefixed = []
    for entry in tree:
        if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
            raise ValueError("GitHub returned an invalid ChaosEngine source tree")
        path = entry["path"]
        copied = dict(entry)
        if path == prefix or path.startswith(prefix + "/"):
            copied["path"] = path
        else:
            copied["path"] = f"{prefix}/{path}" if path else prefix
        prefixed.append(copied)
    return prefixed


class ResolvedTreeUnavailable(Exception):
    """A recursive fetch failed after pack discovery had already finished."""

    def __init__(self, tree_shas: dict[str, str], *, root_layout: bool = False):
        super().__init__("ChaosEngine source tree listing failed")
        self.tree_shas = dict(tree_shas)
        self.root_layout = root_layout


def _discover_pack_trees(root: list, opener, encoded_repository: str, tree_shas: dict[str, str]) -> None:
    """Record ``<dir>/ce-pack`` and ``<dir>/ce-addons`` oids from one-level listings.

    Only those two child trees are fetched recursively. The parent directory and
    the rest of the repository are not.
    """
    for item in root:
        if not isinstance(item, dict) or item.get("type") != "tree":
            continue
        name = item.get("path")
        if not isinstance(name, str) or name == "chaos-engine" or "/" in name or name in {"", ".", ".."}:
            continue
        parent_sha = _tree_sha(item)
        if parent_sha is None:
            raise ValueError("GitHub returned an invalid ChaosEngine source tree")
        children = _read_git_tree(opener, encoded_repository, parent_sha, recursive=False)
        for child in children:
            if not isinstance(child, dict) or child.get("type") != "tree":
                continue
            child_name = child.get("path")
            if child_name not in {"ce-pack", "ce-addons"}:
                continue
            child_sha = _tree_sha(child)
            if child_sha is None:
                raise ValueError("GitHub returned an invalid ChaosEngine source tree")
            tree_shas[f"{name}/{child_name}"] = child_sha


ROOT_SKILL_PATH = "skills/chaos-engine/SKILL.md"


def _portable_skill(root: Path) -> Path:
    """Flat skills/ or harness/skills/ (#528 dual-layout)."""
    flat = root / ROOT_SKILL_PATH
    if flat.is_file():
        return flat
    return root / "harness" / ROOT_SKILL_PATH

NESTED_PREFIX = "chaos-engine"


def _root_tree_has_layout_hint(root: list) -> bool:
    """A one-level listing that could be a repository-root ChaosEngine tree."""
    names = {
        (item.get("path"), item.get("type"))
        for item in root
        if isinstance(item, dict)
    }
    return (
        ("skills", "tree") in names and ("install.py", "blob") in names
    ) or ("harness", "tree") in names


def _has_root_skill(entries: list) -> bool:
    """Flat ``skills/`` or ``harness/skills/`` portable skill (#528)."""
    accepted = {ROOT_SKILL_PATH, f"harness/{ROOT_SKILL_PATH}"}
    return any(
        isinstance(entry, dict)
        and entry.get("path") in accepted
        and entry.get("type") == "blob"
        for entry in entries
    )


def remote_source_path(repository_path: PurePosixPath, *, root_layout: bool) -> PurePosixPath:
    """Path in the upstream repository for an internal ``chaos-engine/...`` path.

    Internally every core path is ``chaos-engine/<relative>``. A repository-root
    layout (the standalone repo, #8057 R1) stores the same file at ``<relative>``.
    """
    if root_layout and repository_path.parts[:1] == (NESTED_PREFIX,):
        relative = PurePosixPath(*repository_path.parts[1:])
        if not relative.parts:
            raise ValueError("ChaosEngine source tree has an unexpected layout")
        return relative
    return repository_path


def fetch_chaos_engine_source(
    encoded_repository: str, commit: str, opener
) -> tuple[list, dict[str, str], bool]:
    """Core entries, tree identities, and whether the source sits at the repository root.

    Prefix order (#8057 R1): a root-level ``skills/chaos-engine/SKILL.md`` makes
    the repository root the source; else a nested ``chaos-engine/`` tree keeps the
    legacy filter; else fail closed. Root-layout entries are re-keyed under
    ``chaos-engine/`` so the selectors and verifiers stay layout-agnostic.
    """
    root_url = f"https://api.github.com/repos/{encoded_repository}/git/trees/{commit}"
    document = read_response(opener, root_url, purpose="download")
    root = _parse_git_tree(document)
    if _tree_lists_chaos_engine_paths(root):
        return root, {}, False
    if _root_tree_has_layout_hint(root):
        try:
            root_sha = json.loads(document).get("sha")
        except (UnicodeDecodeError, json.JSONDecodeError, AttributeError):
            root_sha = None
        if not isinstance(root_sha, str) or COMMIT.fullmatch(root_sha) is None:
            raise ValueError("GitHub returned an invalid ChaosEngine source tree")
        tree_shas = {NESTED_PREFIX: root_sha}
        try:
            expanded = _read_git_tree(opener, encoded_repository, root_sha, recursive=True)
        except (UpstreamReadError, OSError, TimeoutError, urllib.error.URLError) as error:
            raise ResolvedTreeUnavailable(tree_shas, root_layout=True) from error
        if _has_root_skill(expanded):
            prefixed = []
            for entry in expanded:
                if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
                    raise ValueError("GitHub returned an invalid ChaosEngine source tree")
                copied = dict(entry)
                copied["path"] = f"{NESTED_PREFIX}/{entry['path']}"
                prefixed.append(copied)
            return prefixed, tree_shas, True
    entries, tree_shas = _fetch_nested_tree(root, encoded_repository, opener)
    return entries, tree_shas, False


def fetch_chaos_engine_tree(
    encoded_repository: str, commit: str, opener
) -> tuple[list, dict[str, str]]:
    """Compatibility wrapper: entries and tree identities, without the layout flag."""
    entries, tree_shas, _root_layout = fetch_chaos_engine_source(encoded_repository, commit, opener)
    return entries, tree_shas


def _fetch_nested_tree(
    root: list, encoded_repository: str, opener
) -> tuple[list, dict[str, str]]:
    """Core blobs plus sibling ce-pack/ce-addons. Never ``git/trees/<commit>?recursive=1``.

    The map is complete before any recursive fetch: ``chaos-engine`` plus every
    ``<dir>/ce-pack`` and ``<dir>/ce-addons`` the one-level scan found. An
    already-expanded fixture returns an empty map. A recursive fetch of an
    already-discovered tree keeps that complete map so the tarball can be
    checked against every identity. A parent or pack listing that fails before
    the scan finishes is the original download error, not a partial map.
    """
    core_sha = _tree_sha(
        next(
            (
                item
                for item in root
                if isinstance(item, dict)
                and item.get("path") == "chaos-engine"
                and item.get("type") == "tree"
            ),
            None,
        )
    )
    if core_sha is None:
        raise ValueError("ChaosEngine source tree has an unexpected layout")
    tree_shas = {"chaos-engine": core_sha}
    # Discovery must finish. A 504 here is a download failure, not a core-only tarball.
    _discover_pack_trees(root, opener, encoded_repository, tree_shas)
    try:
        entries = _prefix_tree(
            _read_git_tree(opener, encoded_repository, core_sha, recursive=True),
            "chaos-engine",
        )
        for rel, sha in tree_shas.items():
            if rel == "chaos-engine":
                continue
            entries.extend(
                _prefix_tree(
                    _read_git_tree(opener, encoded_repository, sha, recursive=True),
                    rel,
                )
            )
    except (UpstreamReadError, OSError, TimeoutError, urllib.error.URLError) as error:
        raise ResolvedTreeUnavailable(tree_shas) from error
    return entries, tree_shas


def _tarball_fallback_allowed(error: BaseException) -> bool:
    """Transient read failures can use the commit tarball. Integrity and tree-shape errors cannot."""
    if RATE_LIMIT_FAILURE in str(error):
        return False
    return isinstance(error, (UpstreamReadError, OSError, TimeoutError, urllib.error.URLError))


def source_tar_repo_path(name: str, *, root_layout: bool = False) -> PurePosixPath | None:
    """Repo-relative path to keep, or None. Keeps ``chaos-engine/**`` and ``*/ce-pack|ce-addons/**``.

    In a root layout every member is core and is re-keyed under ``chaos-engine/``.
    """
    if not isinstance(name, str) or not name or name.startswith(("/", "\\")) or "\\" in name:
        raise ValueError("ChaosEngine source tarball contains an unsafe path")
    parts = PurePosixPath(name).parts
    if not parts or any(part in {"", ".", ".."} for part in parts):
        raise ValueError("ChaosEngine source tarball contains an unsafe path")
    if root_layout:
        if len(parts) < 2:
            return None
        return PurePosixPath(NESTED_PREFIX, *parts[1:])
    if len(parts) < 3:
        return None
    repo = PurePosixPath(*parts[1:])
    if repo.parts[0] == "chaos-engine" or is_pack_path(repo):
        return repo
    return None


def _pack_root(path: PurePosixPath) -> str:
    return f"{path.parts[0]}/{path.parts[1]}"


def _accept_tarball_prefix(name: str, prefix: str | None) -> str:
    member_prefix = PurePosixPath(name).parts[0]
    if prefix is None:
        return member_prefix
    if member_prefix != prefix:
        raise ValueError("ChaosEngine source tarball has an unexpected layout")
    return prefix


def _regular_tar_member(member: tarfile.TarInfo) -> bool:
    return bool(member.isfile() and not member.issym() and not member.islnk())


def _keep_source_member(
    repo_path: PurePosixPath,
    expected: list[tuple[PurePosixPath, int, str]] | None,
    expected_by_repo: dict[PurePosixPath, tuple[int, str]] | None,
    identities: dict[str, str],
) -> bool:
    if repo_path.parts[0] == "chaos-engine":
        return True
    listed = expected_by_repo is not None and repo_path in expected_by_repo
    identified = expected is None and _pack_root(repo_path) in identities
    return listed or identified


def _read_tar_member(archive: tarfile.TarFile, member: tarfile.TarInfo) -> tuple[bytes, bool]:
    size = member.size
    if not isinstance(size, int) or size < 0 or size > MAX_FILE_BYTES:
        raise ValueError("ChaosEngine source file exceeds the download limit")
    extracted = archive.extractfile(member)
    if extracted is None:
        raise ValueError("ChaosEngine source tarball is invalid")
    content = extracted.read(MAX_FILE_BYTES + 1)
    if len(content) != size:
        raise ValueError("ChaosEngine source file does not match the resolved tree")
    return content, bool(member.mode & 0o111)


def _store_source_member(
    repo_path: PurePosixPath,
    content: bytes,
    file_executable: bool,
    core_files: dict[str, tuple[bytes, bool]],
    pack_files: dict[str, dict[str, tuple[bytes, bool]]],
) -> bool:
    """Store one kept member. Return whether it counts toward the install limit."""
    if repo_path.parts[0] == "chaos-engine":
        relative = PurePosixPath(*repo_path.parts[1:])
        if not relative.parts:
            raise ValueError("ChaosEngine source tarball has an unexpected layout")
        key = relative.as_posix()
        if key in core_files:
            raise ValueError("ChaosEngine source tarball has an unexpected layout")
        core_files[key] = (content, file_executable)
        return not omitted_source_relative(relative)
    root_key = _pack_root(repo_path)
    relative_key = PurePosixPath(*repo_path.parts[2:]).as_posix()
    bucket = pack_files.setdefault(root_key, {})
    if relative_key in bucket:
        raise ValueError("ChaosEngine source tarball has an unexpected layout")
    bucket[relative_key] = (content, file_executable)
    return True


def _collect_tarball_files(
    archive: tarfile.TarFile,
    *,
    expected: list[tuple[PurePosixPath, int, str]] | None,
    expected_by_repo: dict[PurePosixPath, tuple[int, str]] | None,
    identities: dict[str, str],
    root_layout: bool = False,
) -> tuple[dict[str, tuple[bytes, bool]], dict[str, dict[str, tuple[bytes, bool]]]]:
    core_files: dict[str, tuple[bytes, bool]] = {}
    pack_files: dict[str, dict[str, tuple[bytes, bool]]] = {}
    total = 0
    kept = 0
    prefix: str | None = None
    inspected = 0
    for member in archive:
        inspected += 1
        if inspected > MAX_TARBALL_MEMBERS:
            raise ValueError("ChaosEngine source tarball contains too many files")
        repo_path = source_tar_repo_path(member.name, root_layout=root_layout)
        if repo_path is None:
            continue
        prefix = _accept_tarball_prefix(member.name, prefix)
        if not _regular_tar_member(member):
            continue
        if not _keep_source_member(repo_path, expected, expected_by_repo, identities):
            continue
        # In-limit omitted members still have to be read: the fallback tree oid includes them.
        # An omitted member over MAX_FILE_BYTES is dropped here, before that read raises.
        if repo_path.parts[0] == "chaos-engine":
            relative = PurePosixPath(*repo_path.parts[1:])
            size = member.size
            if (
                relative.parts
                and omitted_source_relative(relative)
                and (not isinstance(size, int) or size < 0 or size > MAX_FILE_BYTES)
            ):
                continue
        content, file_executable = _read_tar_member(archive, member)
        if not _store_source_member(repo_path, content, file_executable, core_files, pack_files):
            continue
        total += len(content)
        kept += 1
        if total > MAX_SOURCE_BYTES or kept > MAX_FILES:
            raise ValueError("ChaosEngine source tree exceeds the download limit")
    return core_files, pack_files


def extract_chaos_engine_tarball(
    payload: bytes,
    destination: Path,
    *,
    expected: list[tuple[PurePosixPath, int, str]] | None,
    executable: set[PurePosixPath] | None,
    tree_shas: dict[str, str] | None = None,
    root_layout: bool = False,
) -> Path:
    """Write the core and shipped packs from a commit tarball.

    Blob SHAs are checked when the listing produced ``expected``. Otherwise the
    archive must reproduce every resolved tree SHA (core, ce-pack, ce-addons),
    including files the install itself omits. Bytes that lack either check are
    not written.
    """
    identities = tree_shas or {}
    if expected is None and "chaos-engine" not in identities:
        raise ValueError("ChaosEngine source tarball cannot be verified")
    try:
        archive = tarfile.open(fileobj=io.BytesIO(payload), mode="r:gz")  # nosec B202 - members are filtered, never extractall
    except (tarfile.TarError, EOFError, OSError) as error:
        raise ValueError("ChaosEngine source tarball is invalid") from error
    expected_by_repo = {path: (size, sha) for path, size, sha in expected} if expected is not None else None
    try:
        core_files, pack_files = _collect_tarball_files(
            archive,
            expected=expected,
            expected_by_repo=expected_by_repo,
            identities=identities,
            root_layout=root_layout,
        )
    finally:
        archive.close()
    if expected_by_repo is not None:
        _verify_tarball_blobs(core_files, pack_files, expected_by_repo)
    else:
        _verify_tarball_trees(core_files, pack_files, identities)
    return _write_verified_tarball(
        destination,
        core_files,
        pack_files,
        expected=expected,
        executable=executable,
    )


def _verify_tarball_blobs(
    core_files: dict[str, tuple[bytes, bool]],
    pack_files: dict[str, dict[str, tuple[bytes, bool]]],
    expected_by_repo: dict[PurePosixPath, tuple[int, str]],
) -> None:
    seen: set[PurePosixPath] = set()
    for key, (content, _executable) in core_files.items():
        relative = PurePosixPath(key)
        if omitted_source_relative(relative):
            continue
        repo_path = PurePosixPath("chaos-engine", *relative.parts)
        spec = expected_by_repo.get(repo_path)
        if spec is None or spec[0] != len(content) or git_blob_sha1(content).casefold() != spec[1].casefold():
            raise ValueError("ChaosEngine source tarball does not match the resolved tree")
        seen.add(repo_path)
    for root_key, files in pack_files.items():
        root = PurePosixPath(root_key)
        for key, (content, _executable) in files.items():
            repo_path = PurePosixPath(*root.parts, *PurePosixPath(key).parts)
            spec = expected_by_repo.get(repo_path)
            if spec is None or spec[0] != len(content) or git_blob_sha1(content).casefold() != spec[1].casefold():
                raise ValueError("ChaosEngine source tarball does not match the resolved tree")
            seen.add(repo_path)
    missing = [path.as_posix() for path in expected_by_repo if path not in seen]
    if missing:
        raise ValueError("ChaosEngine source tarball does not match the resolved tree")


def _verify_tarball_trees(
    core_files: dict[str, tuple[bytes, bool]],
    pack_files: dict[str, dict[str, tuple[bytes, bool]]],
    tree_shas: dict[str, str],
) -> None:
    core_sha = tree_shas.get("chaos-engine")
    if not isinstance(core_sha, str) or source_directory_tree_sha(core_files).casefold() != core_sha.casefold():
        raise ValueError("ChaosEngine source tarball does not match the resolved tree")
    for key, sha in tree_shas.items():
        if key == "chaos-engine":
            continue
        files = pack_files.get(key, {})
        if source_directory_tree_sha(files).casefold() != sha.casefold():
            raise ValueError("ChaosEngine source tarball does not match the resolved tree")


def _write_verified_tarball(
    destination: Path,
    core_files: dict[str, tuple[bytes, bool]],
    pack_files: dict[str, dict[str, tuple[bytes, bool]]],
    *,
    expected: list[tuple[PurePosixPath, int, str]] | None,
    executable: set[PurePosixPath] | None,
) -> Path:
    source = destination / "chaos-engine"
    source.mkdir()
    for key, (content, file_executable) in core_files.items():
        relative = PurePosixPath(key)
        if omitted_source_relative(relative):
            continue
        _write_verified_file(
            source.joinpath(*relative.parts),
            source,
            content,
            file_executable=file_executable,
            repo_path=PurePosixPath("chaos-engine", *relative.parts),
            expected=expected,
            executable=executable,
        )
    for root_key, files in pack_files.items():
        root = PurePosixPath(root_key)
        for key, (content, file_executable) in files.items():
            relative = PurePosixPath(key)
            repo_path = PurePosixPath(*root.parts, *relative.parts)
            _write_verified_file(
                destination.joinpath(*repo_path.parts),
                destination,
                content,
                file_executable=file_executable,
                repo_path=repo_path,
                expected=expected,
                executable=executable,
            )
    has_flat = (source / "skills/chaos-engine/SKILL.md").is_file()
    has_harness = (source / "harness/skills/chaos-engine/SKILL.md").is_file()
    if not has_flat and not has_harness:
        raise ValueError("ChaosEngine source tree is incomplete")
    return source


def _write_verified_file(
    target: Path,
    parent: Path,
    content: bytes,
    *,
    file_executable: bool,
    repo_path: PurePosixPath,
    expected: list[tuple[PurePosixPath, int, str]] | None,
    executable: set[PurePosixPath] | None,
) -> None:
    if not _path_is_inside(target, parent):
        raise ValueError("ChaosEngine source tarball contains an unsafe path")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)
    if expected is not None:
        if executable is not None and repo_path in executable:
            mark_executable(target)
    elif file_executable:
        mark_executable(target)


def _tarball_cache_dir() -> Path:
    """Commit tarball cache. Three newest files stay; older files are removed."""
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or str(_bootstrap_home_dir())
        return Path(base) / "ce" / "cache" / "tarballs"
    return _bootstrap_home_dir() / ".cache" / "chaos-engine" / "tarballs"


def _cached_tarball(commit: str) -> bytes | None:
    path = _tarball_cache_dir() / f"{commit}.tar.gz"
    digest_path = _tarball_cache_dir() / f"{commit}.sha256"
    try:
        data = path.read_bytes()
    except OSError:
        return None
    if len(data) < 2 or data[:2] != b"\x1f\x8b":
        return None
    try:
        recorded = digest_path.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    if recorded != hashlib.sha256(data).hexdigest():
        return None
    return data


def _evict_tarball(commit: str) -> None:
    directory = _tarball_cache_dir()
    for name in (f"{commit}.tar.gz", f"{commit}.sha256", f"{commit}.tar.gz.tmp"):
        try:
            (directory / name).unlink(missing_ok=True)
        except OSError:
            pass


def _store_tarball(commit: str, data: bytes) -> None:
    directory = _tarball_cache_dir()
    directory.mkdir(parents=True, exist_ok=True)
    temporary = directory / f"{commit}.tar.gz.tmp"
    final = directory / f"{commit}.tar.gz"
    temporary.write_bytes(data)
    os.replace(temporary, final)
    (directory / f"{commit}.sha256").write_text(
        hashlib.sha256(data).hexdigest() + "\n", encoding="utf-8"
    )
    kept = sorted(directory.glob("*.tar.gz"), key=lambda item: item.stat().st_mtime, reverse=True)
    for old in kept[3:]:
        old.unlink(missing_ok=True)
        (directory / f"{old.name[:-7]}.sha256").unlink(missing_ok=True)


def _extract_verified_tarball(
    payload: bytes,
    commit: str,
    destination: Path,
    *,
    expected: list[tuple[PurePosixPath, int, str]] | None,
    executable: set[PurePosixPath] | None,
    tree_shas: dict[str, str] | None,
    root_layout: bool,
) -> Path:
    """Full blob or tree check. A mismatch evicts the commit cache and raises."""
    try:
        return extract_chaos_engine_tarball(
            payload,
            destination,
            expected=expected,
            executable=executable,
            tree_shas=tree_shas,
            root_layout=root_layout,
        )
    except ValueError:
        _evict_tarball(commit)
        raise


def download_source_tarball(
    encoded_repository: str,
    commit: str,
    destination: Path,
    *,
    opener,
    reporter: InstallReporter | None,
    expected: list[tuple[PurePosixPath, int, str]] | None,
    executable: set[PurePosixPath] | None,
    tree_shas: dict[str, str] | None = None,
    root_layout: bool = False,
) -> Path:
    """Verified fallback: codeload tarball, then the GitHub tarball API.

    A fetched payload is checked before it is cached. The cache is used only
    when every URL fails, and that copy is checked the same way.
    """
    if COMMIT.fullmatch(commit) is None:
        raise ValueError("GitHub returned an invalid ChaosEngine revision")
    if expected is None and (not tree_shas or "chaos-engine" not in tree_shas):
        raise ValueError("ChaosEngine source tarball cannot be verified")
    urls = (
        f"https://codeload.github.com/{encoded_repository}/tar.gz/{commit}",
        f"https://api.github.com/repos/{encoded_repository}/tarball/{commit}",
    )
    kwargs = {
        "expected": expected,
        "executable": executable,
        "tree_shas": tree_shas,
        "root_layout": root_layout,
    }
    last: BaseException | None = None
    for url in urls:
        try:
            payload = read_response(opener, url, limit=MAX_TARBALL_BYTES, purpose="download")
        except (UpstreamReadError, OSError, TimeoutError, urllib.error.URLError, RuntimeError) as error:
            trace_upstream_failure(reporter, error)
            last = error
            continue
        source = _extract_verified_tarball(payload, commit, destination, **kwargs)
        try:
            _store_tarball(commit, payload)
        except OSError:
            pass
        return source
    cached = _cached_tarball(commit)
    if cached is not None:
        return _extract_verified_tarball(cached, commit, destination, **kwargs)
    if last is not None:
        raise last
    raise RuntimeError("unable to download ChaosEngine source tree (after 0 attempts): /")


def _clear_partial_source(destination: Path) -> None:
    """Drop a half-written core and any sibling pack trees in the download directory."""
    core = destination / "chaos-engine"
    if core.exists():
        shutil.rmtree(core, ignore_errors=True)
    if not destination.is_dir():
        return
    for child in list(destination.iterdir()):
        if not child.is_dir():
            continue
        for name in ("ce-pack", "ce-addons"):
            pack = child / name
            if pack.exists():
                shutil.rmtree(pack, ignore_errors=True)


def _manifest_file_digest(project: Path, relative: str) -> str | None:
    manifest_path = project / ".chaos-engine" / "manifest.json"
    try:
        document = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    files = document.get("files") if isinstance(document, dict) else None
    digest = files.get(relative) if isinstance(files, dict) else None
    return digest if isinstance(digest, str) else None


def _reuse_selected_blob(
    project: Path | None, repository_path: PurePosixPath, expected_sha: str
) -> bytes | None:
    """Installed project bytes for this path. None means download.

    The home git-oid cache is not a witness for the tarball fallback. A warm
    ``downloads/git/<oid>`` hit would skip the archive the tree must be checked
    against.
    """
    if project is None or repository_path.parts[:1] != ("chaos-engine",):
        return None
    relative = PurePosixPath(*repository_path.parts[1:])
    if not relative.parts:
        return None
    installed = project / ".chaos-engine" / relative
    if installed.is_file() and not installed.is_symlink():
        raw = installed.read_bytes()
        if git_blob_sha1(raw).casefold() == expected_sha.casefold():
            return raw
    digest = _manifest_file_digest(project, relative.as_posix())
    if digest:
        blob = cached_blob(digest)
        if blob is not None and git_blob_sha1(blob).casefold() == expected_sha.casefold():
            return blob
    return None


def _write_selected_blobs(
    selected: list[tuple[PurePosixPath, int, str]],
    total: int,
    executable: set[PurePosixPath],
    *,
    encoded_repository: str,
    commit: str,
    destination: Path,
    opener,
    reporter: InstallReporter | None,
    root_layout: bool = False,
    project: Path | None = None,
) -> Path:
    if reporter is not None:
        reporter.begin_download(total, detail=f"{len(selected)} source files")
        reporter.trace(f"download {len(selected)} files ({total} bytes)")
    source = destination / "chaos-engine"
    source.mkdir()
    mkdir_lock = threading.Lock()

    def fetch_blob(item: tuple[PurePosixPath, int, str]) -> None:
        repository_path, expected_size, expected_sha = item
        content = _reuse_selected_blob(project, repository_path, expected_sha)
        if content is None:
            remote_path = remote_source_path(repository_path, root_layout=root_layout)
            encoded_path = "/".join(urllib.parse.quote(part, safe="") for part in remote_path.parts)
            content = read_response(
                opener,
                f"https://raw.githubusercontent.com/{encoded_repository}/{commit}/{encoded_path}",
                limit=MAX_FILE_BYTES,
                progress=None if reporter is None else reporter.downloaded,
                purpose="download",
            )
            store_git_blob(expected_sha, content)
            store_cached_blob(hashlib.sha256(content).hexdigest(), content)
        elif reporter is not None:
            reporter.downloaded(len(content))
        if len(content) != expected_size:
            raise ValueError("ChaosEngine source file does not match the resolved tree")
        actual_sha = git_blob_sha1(content)
        if actual_sha.casefold() != expected_sha.casefold():
            raise ValueError("ChaosEngine source file hash does not match the resolved tree")
        target = destination.joinpath(*repository_path.parts)
        with mkdir_lock:
            target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        if repository_path in executable:
            mark_executable(target)

    workers = max(1, min(DOWNLOAD_WORKERS, len(selected)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(fetch_blob, item) for item in selected]
        for future in as_completed(futures):
            future.result()
    has_flat = (source / "skills/chaos-engine/SKILL.md").is_file()
    has_harness = (source / "harness/skills/chaos-engine/SKILL.md").is_file()
    if not has_flat and not has_harness:
        raise ValueError("ChaosEngine source tree is incomplete")
    return source


def download_source_remote(
    repository: str,
    commit: str,
    destination: Path,
    *,
    opener=urllib.request.urlopen,
    reporter: InstallReporter | None = None,
    project: Path | None = None,
) -> Path:
    """Download the core and sibling packs. A tarball is used only when its bytes are bound to a resolved tree."""
    encoded_repository = "/".join(
        urllib.parse.quote(part, safe="") for part in repository.split("/")
    )
    tree_shas: dict[str, str] = {}
    expected: list[tuple[PurePosixPath, int, str]] | None = None
    executable: set[PurePosixPath] | None = None
    root_layout = False
    download_source_remote.last_root_layout = False  # type: ignore[attr-defined]
    try:
        try:
            tree, tree_shas, root_layout = fetch_chaos_engine_source(encoded_repository, commit, opener)
        except ResolvedTreeUnavailable as incomplete:
            tree_shas = incomplete.tree_shas
            root_layout = incomplete.root_layout
            cause = incomplete.__cause__
            if cause is None:
                raise
            raise cause
        selected, total, executable = _select_source_blobs(tree)
        if not selected:
            raise ValueError("ChaosEngine source tree has an unexpected layout")
        if len(selected) > MAX_FILES:
            raise ValueError("ChaosEngine source tree contains too many files")
        if total > MAX_SOURCE_BYTES:
            raise ValueError("ChaosEngine source tree exceeds the download limit")
        expected = selected
        download_source_remote.last_root_layout = root_layout  # type: ignore[attr-defined]
        return _write_selected_blobs(
            selected,
            total,
            executable,
            encoded_repository=encoded_repository,
            commit=commit,
            destination=destination,
            opener=opener,
            reporter=reporter,
            root_layout=root_layout,
            project=project,
        )
    except (RuntimeError, OSError, urllib.error.URLError, ValueError) as error:
        if not _tarball_fallback_allowed(error):
            raise
        if expected is None and "chaos-engine" not in tree_shas:
            raise
        trace_upstream_failure(reporter, error)
        if reporter is not None:
            reporter.trace("download falling back to source tarball")
        download_source_remote.last_root_layout = root_layout  # type: ignore[attr-defined]
        _clear_partial_source(destination)
        try:
            return download_source_tarball(
                encoded_repository,
                commit,
                destination,
                opener=opener,
                reporter=reporter,
                expected=expected,
                executable=executable,
                tree_shas=tree_shas if expected is None else None,
                root_layout=root_layout,
            )
        except (RuntimeError, OSError, urllib.error.URLError, ValueError):
            _clear_partial_source(destination)
            raise


def load_installer(source: Path):
    nested = Path(source) / "installer" / "install.py"
    path = nested if nested.is_file() else Path(source) / "install.py"
    return types.SimpleNamespace(**runpy.run_path(str(path)))


def resolve_distribution(installer, project: Path, source: Path, requested: str | None) -> str:
    if isinstance(requested, str) and requested.strip():
        return requested.strip()
    detect = getattr(installer, "detect_distribution", None)
    if callable(detect):
        guessed = detect(project, source)
        if isinstance(guessed, str) and guessed.strip():
            return guessed.strip()
    return "portable"


def _walk_upstream(error: BaseException):
    current: BaseException | None = error
    seen: set[int] = set()
    while current is not None and id(current) not in seen and len(seen) < 8:
        seen.add(id(current))
        yield current
        current = current.__cause__ or current.__context__


def upstream_url_path(error: BaseException) -> str | None:
    """First recorded URL path on this failure. Path only; no query, userinfo, or local path."""
    for item in _walk_upstream(error):
        path = getattr(item, "url_path", None)
        if isinstance(path, str) and path.startswith("/") and ".." not in path.split("/"):
            return path[:400]
    return None


def upstream_http_status(error: BaseException) -> int | None:
    for item in _walk_upstream(error):
        status = getattr(item, "http_status", None)
        if isinstance(status, int):
            return status
    return None


def trace_upstream_failure(reporter: InstallReporter | None, error: BaseException) -> None:
    if reporter is None:
        return
    path = upstream_url_path(error)
    if path is None:
        return
    message = f"upstream failed path={path}"
    if any(item[1] == message for item in reporter.traces):
        return
    reporter.trace(message)


def _failure_before_install_core(reporter: InstallReporter) -> bool:
    if reporter.current_operation == "Install core":
        return False
    if "Install core" in reporter.completed_operations or "Install core" in reporter._in_flight:
        return False
    return True


def _is_network_download_error(error: BaseException) -> bool:
    """True only for genuine HTTP/network download failures (#477-B)."""
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if upstream_http_status(current) is not None:
            return True
        if isinstance(current, (urllib.error.URLError, TimeoutError, ConnectionError)):
            return True
        lowered = str(current).casefold()
        if type(current) is OSError or any(
            marker in lowered
            for marker in (
                "unable to download",
                "unable to resolve",
                "offline",
                "timed out",
                "name or service not known",
                "connection refused",
                "connection reset",
                "tls",
                "ssl",
            )
        ):
            if not isinstance(current, (PermissionError, FileNotFoundError, IsADirectoryError, UnicodeError)):
                return True
        current = current.__cause__ or current.__context__
    return False


def _defer_installed_upgrade(
    prior_install: bool, reporter: InstallReporter, error: BaseException
) -> bool:
    """A transient resolve/download failure must not hard-fail a core that is already installed."""
    if not prior_install or isinstance(error, (KeyboardInterrupt, SystemExit, InstallCancelled)):
        return False
    return _failure_before_install_core(reporter)


def _redact_report_value(value: object, root: Path | None = None) -> object:
    if isinstance(value, str):
        return redact(value, root=root)
    if isinstance(value, dict):
        return {
            str(key): _redact_report_value(item, root=root) for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [_redact_report_value(item, root=root) for item in value]
    return value


def _redact_obj(value: object, root: Path | None = None) -> object:
    return _redact_report_value(value, root=root)


def _bounded_doctor(doctor: dict) -> dict[str, object]:
    wrapped = RuntimeError("doctor")
    wrapped.doctor = doctor  # type: ignore[attr-defined]
    report = doctor_failure_payload(wrapped)
    redacted = _redact_report_value(report)
    return redacted if isinstance(redacted, dict) else {}


def existing_core_doctor(project: Path) -> dict[str, object]:
    """Run the installed core's doctor. A doctor failure leaves that core in place."""
    commit = installed_core_commit(project)
    fallback: dict[str, object] = {"status": "unknown", "commit": commit, "components": {}}
    run = installed_core_doctor(project / ".chaos-engine")
    if not callable(run):
        return fallback
    try:
        document = run(project, verify_clients=False)
    except Exception:
        return fallback
    if not isinstance(document, dict):
        return fallback
    report = _bounded_doctor(document)
    if not isinstance(report.get("commit"), str):
        report["commit"] = commit
    if not isinstance(report.get("components"), dict):
        report["components"] = {}
    if not isinstance(report.get("status"), str) or not report.get("status"):
        report["status"] = "unknown"
    return report


_DEFERRED_HEALTHY_STATUSES = frozenset({"healthy", "compatible-legacy", "sync-advisory"})


def _unhealthy_deferred_components(
    components: dict[str, object], cli_prefix: str
) -> list[tuple[str, str, str]]:
    """Return [(name, status, fix_next)] for unhealthy components only (#477-B)."""
    rows: list[tuple[str, str, str]] = []
    for name in sorted(str(k) for k in components):
        item = components[name]
        if not isinstance(item, dict):
            continue
        status = str(item.get("status") or "unknown")
        impact = str(item.get("taskImpact") or "required")
        if status in _DEFERRED_HEALTHY_STATUSES:
            continue
        if status == "absent" and (impact == "optional" or item.get("intentionalSkip") is True):
            continue
        fix = item.get("fixNext")
        fix_text = (
            str(fix).strip()
            if isinstance(fix, str) and fix.strip()
            else f"Run `{cli_prefix} repair --project . --component {name}`, then `{cli_prefix} doctor --project .`."
        )
        rows.append((name, status, fix_text))
    return rows


def emit_upgrade_deferred(
    reporter: InstallReporter,
    report: dict[str, object],
    error: BaseException,
    *,
    project: Path | None = None,
) -> None:
    commit = report.get("commit") if isinstance(report.get("commit"), str) else None
    status = report.get("status") if isinstance(report.get("status"), str) else "unknown"
    components = report.get("components") if isinstance(report.get("components"), dict) else {}
    is_network = _is_network_download_error(error)
    http_status = upstream_http_status(error)
    cause = redact(one_line_cause(error), root=project)
    header = "CE-UPGRADE-DEFERRED" if is_network else "CE-UPGRADE-FAILED"
    if is_network:
        reason = (
            f"GitHub returned HTTP {http_status} ({cause})"
            if http_status is not None
            else f"the upgrade could not be downloaded: {cause}"
        )
        action_suffix = " Rerun the installer later."
    else:
        reason = f"the upgrade failed before install: {cause}"
        action_suffix = ""
    subject = f"ChaosEngine {commit}" if commit else "ChaosEngine"
    if status == "healthy" and commit:
        state = f"Your installed {subject} is unchanged and working."
    else:
        state = f"Your installed {subject} is unchanged."
    cli_prefix = (
        installer_cli_prefix(project)
        if project is not None
        else None
    ) or ("py -3 .chaos-engine/install.py" if os.name == "nt" else "python3 .chaos-engine/install.py")
    lines = [
        header,
        state,
        f"{reason}.{action_suffix}" if not reason.endswith(".") else f"{reason}{action_suffix}",
    ]
    if status != "healthy":
        unhealthy = _unhealthy_deferred_components(components, cli_prefix)
        unhealthy_names = ", ".join(name for name, _st, _fx in unhealthy) or "unknown"
        lines.append(
            f"Doctor status {status}; commit {commit or 'unknown'}; unhealthy components: {unhealthy_names}."
        )
        for name, comp_status, fix_text in unhealthy:
            lines.append(f"  - {name} ({comp_status}): fix-next: {fix_text}")
        first_target = unhealthy[0][0] if unhealthy else "hosts"
        lines.append("Next:")
        lines.append(f"  1. {cli_prefix} repair --project . --component {first_target}")
        lines.append(f"  2. {cli_prefix} doctor --project .")
    else:
        names = ", ".join(sorted(str(name) for name in components)) or "none"
        lines.append(f"Doctor status {status}; commit {commit or 'unknown'}; components {names}.")
    lines.append("")
    reporter.stream.write("\n".join(lines))
    reporter.stream.flush()
    reporter.summary_printed = True
    reporter.trace(f"upgrade deferred {header}: {cause}")


def installed_upgrade_deferred(
    project: Path, reporter: InstallReporter, error: BaseException
) -> dict[str, object]:
    report = existing_core_doctor(project)
    is_network = _is_network_download_error(error)
    emit_upgrade_deferred(reporter, report, error, project=project)
    commit = report.get("commit") if isinstance(report.get("commit"), str) else None
    components = report.get("components") if isinstance(report.get("components"), dict) else {}
    return {
        "status": "upgrade-skipped" if is_network else "upgrade-failed",
        "error": "CE-UPGRADE-DEFERRED" if is_network else "CE-UPGRADE-FAILED",
        "cause": redact(one_line_cause(error), root=project),
        "commit": commit,
        "components": components,
        "doctor": report,
        "root": ".chaos-engine",
    }


def _open_install_terminal(interactive: bool, terminal_factory):
    try:
        terminal_context = terminal_factory() if interactive else None
        if terminal_context is not None:
            return terminal_context, terminal_context.__enter__()
        return None, None
    except OSError as error:
        raise RuntimeError("interactive mode requires a usable controlling terminal") from error


def _install_operations(skip_tools: bool, with_maven_tools: bool, *, user_scope: bool = False) -> list[str]:
    if user_scope:
        operations = [
            "Check project",
            "Resolve source",
            "Download source",
            "Plan changes",
            "Back up",
            "Install core",
        ]
        if not skip_tools:
            operations.append("Install tools")
        operations.extend(["Activate clients", "Verify installation"])
        if not skip_tools:
            operations.append("Optimize")
        operations.append("Clean up")
        return operations
    operations = [
        "Check project",
        "Resolve source",
        "Download source",
        "Plan changes",
        "Back up",
        "Install core",
        "Git hooks",
        "Configure agents",
    ]
    if not skip_tools:
        operations = [
            "Check project",
            "Resolve source",
            "Download source",
            "Plan changes",
            "Back up",
            "Install core",
            "Install tools",
            "Git hooks",
            "Configure agents",
            "Activate clients",
            "Verify",
            "Optimize",
            "Clean up",
        ]
    else:
        operations.append("Clean up")
    if with_maven_tools:
        anchor = "Git hooks"
        operations.insert(operations.index(anchor), "Maven tools")
    return operations


def _optimizer_module(project: Path):
    """Load setup_optimizer from the installed overlay. Ambient sys.path is not required."""
    import importlib.util

    candidates = (
        Path(project) / ".chaos-engine" / "runtime" / "setup_optimizer.py",
        Path(project) / ".chaos-engine-user" / "runtime" / "setup_optimizer.py",
    )
    path = next((item for item in candidates if item.is_file()), None)
    if path is None:
        return None
    spec = importlib.util.spec_from_file_location("ce_setup_optimizer_install", path)
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    runtime = str(path.parent)
    inserted = runtime not in sys.path
    if inserted:
        sys.path.insert(0, runtime)
    _prev = sys.modules.get(spec.name)
    sys.modules[spec.name] = module
    try:
        try:
            spec.loader.exec_module(module)
        except BaseException:
            if _prev is None:
                sys.modules.pop(spec.name, None)
            else:
                sys.modules[spec.name] = _prev
            raise
    finally:
        if inserted:
            try:
                sys.path.remove(runtime)
            except ValueError:
                pass
    return module


def _run_optimize_existing(
    project: Path,
    *,
    reporter=None,
    remaining=None,
    scope: str = "user",
    phase: str = "mcp",
    complete: bool = True,
    backup_dir: Path | None = None,
    post_verify: bool = True,
) -> None:
    """Post-verify debris healing and CLI MCP optimization. Never fails the install."""
    label = "Optimize"
    rem = remaining(label) if callable(remaining) else ()
    skipped = os.environ.get("CHAOS_ENGINE_NO_OPTIMIZE", "").strip() in {"1", "true", "yes"}
    if reporter is not None:
        reporter.start(label, remaining=rem)
        if skipped:
            reporter.detail = "skipped (--no-optimize)"
            if complete:
                reporter.complete(label, remaining=rem)
            return
    if skipped:
        return
    try:
        module = _optimizer_module(project)
        if module is None:
            from runtime.setup_optimizer import convert_host_mcps_to_cli, heal_upgrade_debris
        else:
            convert_host_mcps_to_cli = module.convert_host_mcps_to_cli
            heal_upgrade_debris = module.heal_upgrade_debris
        heal_upgrade_debris(Path(project), backup_dir=backup_dir, post_verify=post_verify)
        if phase == "heal":
            if reporter is not None and complete:
                reporter.complete(label, remaining=rem)
            return
        converted = convert_host_mcps_to_cli(Path(project), scope=scope, backup_dir=backup_dir)
        tools = sum(int(item.get("tool_count") or 0) for item in converted.get("converted") or [])
        if reporter is not None:
            reporter.detail = f"converted {len(converted.get('converted') or [])} MCP ({tools} tools) -> tool.py mcp"
    except Exception as error:
        if reporter is not None:
            reporter.detail = f"skipped: {error}"
    if reporter is not None and complete:
        reporter.complete(label, remaining=rem)


_AUTO_REPAIR = frozenset({
    "hosts",
    "plugins",
    "policy-overlay",
    "mempalace-config",
    "companion-caveman",
    "companion-ponytail",
    "companion-icm-architect",
    "git-hooks",
    "hooks",
    "core",
    "mcps",
    "skills",
    "roles",
    "tools",
    "maven-tools-mcp",
    "memory",
    "graphify",
    "mempalace",
    "retrieval-config",
    "mcp-bindings",
    "secret-guard",
})
_AUTO_REPAIR_COMPONENT = {
    "mempalace-config": "mempalace",
    "companion-caveman": "caveman",
    "companion-ponytail": "ponytail",
    "companion-icm-architect": "icm-architect",
    "git-hooks": "hooks",
    "retrieval-config": "mempalace",
    "retrieve-mempalace": "mempalace",
    "retrieve-graphify": "graphify",
    "mempalace-owned-excludes": "mempalace",
    "mempalace-backend": "hosts",
    "mcp-bindings": "mcps",
}


def _blocker_names(doctor: dict) -> list[str]:
    rows = doctor.get("escalatingChecks")
    names: list[str] = []
    if isinstance(rows, list):
        for row in rows:
            if isinstance(row, dict) and row.get("name"):
                names.append(str(row["name"]))
    if names:
        return names
    components = doctor.get("components")
    if isinstance(components, dict):
        for name, item in components.items():
            if isinstance(item, dict) and str(item.get("status") or "") in {
                "recovery-required", "broken", "failed", "invalid",
            }:
                names.append(str(name))
    return names


def _mapped_repair_name(installer, name: str) -> str | None:
    """Map a doctor blocker onto REPAIRABLE_COMPONENTS. None when it cannot be repaired."""
    mapped = _AUTO_REPAIR_COMPONENT.get(name)
    if mapped:
        return mapped
    mapper = getattr(installer, "doctor_check_repair_component", None)
    if callable(mapper):
        try:
            choice = mapper(name)
        except Exception:
            choice = None
        if isinstance(choice, str) and choice:
            return choice
    repairable = getattr(installer, "REPAIRABLE_COMPONENTS", None)
    if isinstance(repairable, (set, frozenset)) and name in repairable:
        return name
    if name in _AUTO_REPAIR:
        return name
    return None


def _one_shot_repair(project: Path, installer, names: list[str]) -> None:
    """One pass: heal debris first, rebind drift, repair mapped components, align mempalace."""
    _run_optimize_existing(project, phase="heal", post_verify=False)
    rebind = getattr(installer, "_rebind_contract_drift", None)
    if not callable(rebind):
        rebind = globals().get("_rebind_contract_drift")
    if callable(rebind):
        try:
            rebind(project)
        except Exception:
            pass
    repair = getattr(installer, "repair_component", None)
    if callable(repair):
        seen: set[str] = set()
        for name in names:
            target = _mapped_repair_name(installer, name)
            if not target or target in seen:
                continue
            seen.add(target)
            try:
                repair(project, target)
            except Exception:
                continue
    try:
        from runtime.stores import ensure_mempalace_project_config
    except Exception:
        ensure_mempalace_project_config = None
    if callable(ensure_mempalace_project_config):
        try:
            ensure_mempalace_project_config(Path(project))
        except Exception:
            pass


def _finish_host_completion(installer, project: Path, targets, *, already_wired: bool) -> None:
    """Keep PATH shims from a locked install. A selected set replaces that wiring."""
    if targets is None:
        clear = getattr(installer, "clear_completion_targets", None)
        if already_wired and callable(clear):
            clear(project)
        return
    if already_wired:
        unwire = getattr(installer, "unwire_receipt_shims", None)
        if callable(unwire):
            unwire(project)
    apply = getattr(installer, "apply_install_host_completion", None)
    if callable(apply):
        apply(project, targets)


def _load_shaft_pack_module(project: Path, source: Path, filename: str, mod_name: str):
    import importlib.util

    try:
        from runtime.repo_layout import packs_root
    except ImportError:
        packs_root = lambda repo: (repo / "harness" / "packs" if (repo / "harness" / "packs").is_dir() else repo / "packs")
    pack_dir = "s" + "haft"
    candidates = (
        packs_root(Path(source)) / pack_dir / filename,
        Path(source) / "packs" / pack_dir / filename,
        packs_root(checkout_root()) / pack_dir / filename,
        checkout_root() / "packs" / pack_dir / filename,
        project / ".chaos-engine" / "packs" / pack_dir / filename,
        project / ".chaos-engine" / "packs" / "engine_skills" / filename,
    )
    module_path = next((item for item in candidates if item.is_file()), None)
    if module_path is None:
        return None
    spec = importlib.util.spec_from_file_location(mod_name, module_path)
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    holder = sys.modules.get(__name__)
    if holder is None:
        holder = types.ModuleType("bootstrap")
        holder.__dict__.update({key: value for key, value in globals().items() if key != "__builtins__"})
    _prev_bs = sys.modules.get("bootstrap")
    _prev = sys.modules.get(mod_name)
    sys.modules["bootstrap"] = holder
    sys.modules[mod_name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        if _prev is None:
            sys.modules.pop(mod_name, None)
        else:
            sys.modules[mod_name] = _prev
        if _prev_bs is None:
            sys.modules.pop("bootstrap", None)
        else:
            sys.modules["bootstrap"] = _prev_bs
        raise
    return module


def _load_shaft_sync_module(project: Path, source: Path):
    return _load_shaft_pack_module(project, source, "sync.py", "ce_shaft_sync")


def _load_shaft_provision_module(project: Path, source: Path):
    return _load_shaft_pack_module(project, source, "provision.py", "ce_shaft_provision")


def _prepare_shaft_addons(
    project: Path,
    source: Path,
    opener,
    *,
    requested: set[str] | None,
    removed: set[str] | None,
) -> None:
    """Version-pinned SHAFT skills. Empty projects do not touch the network."""
    module = _load_shaft_sync_module(project, source)
    if module is None:
        return
    module.prepare(
        project,
        source,
        opener,
        requested=set(requested or ()),
        removed=set(removed or ()),
    )


def _provision_shaft_agentic_tools(
    project: Path,
    source: Path,
    opener,
    *,
    skip_tools: bool,
    skip_pack_post_install: bool,
    clients: tuple[str, ...] | list[str] | None = None,
    scope: str = "project",
    requested: set[str] | None = None,
    removed: set[str] | None = None,
) -> dict | None:
    """Idempotently install/update ``shaft-cli`` & ``shaft-mcp`` in SHAFT-detected projects."""
    try:
        prov = _load_shaft_provision_module(project, source)
        if prov is not None and callable(getattr(prov, "ensure_shaft_provisioned", None)):
            res = prov.ensure_shaft_provisioned(
                project,
                trigger="installer",
                scope=scope,
                source=source,
                opener=opener,
                skip_tools=skip_tools,
                skip_pack_post_install=skip_pack_post_install,
                clients=clients,
                requested=requested,
                removed=removed,
                quiet_stdout=bool(os.environ.get("CHAOS_ENGINE_JSON") == "1"),
            )
            return res if isinstance(res, dict) else None
        module = _load_shaft_sync_module(project, source)
        fn = getattr(module, "provision_agentic_tools", None) if module is not None else None
        if callable(fn):
            fn(
                project,
                opener,
                skip_tools=skip_tools,
                skip_pack_post_install=skip_pack_post_install,
                clients=clients,
            )
    except Exception as error:  # noqa: BLE001 - optional agentic tool provisioning must not fail core install.
        print(f"warning: SHAFT agentic tools provisioning skipped ({error}).", file=sys.stderr)


def _install_args_user_scope(install_args: object | None) -> bool:
    if install_args is None:
        return False
    return bool(
        getattr(install_args, "_user_scope", False)
        or (
            getattr(install_args, "_resolved_scope", None) == "user"
            and not getattr(install_args, "_user_scope_also", False)
        )
    )


def _bootstrap_scope_mode(installer, install_args, project: Path, commit: str, *, source: Path | None = None, reporter: InstallReporter | None = None) -> str | None:
    """Apply one-liner scope and mode. ``user`` means the project install is skipped."""
    if install_args is None:
        return None
    install_args.project = project
    install_args.commit = commit
    if source is not None:
        install_args.source = source
    mode = getattr(install_args, "_resolved_mode", None) or "merge"
    scope = getattr(install_args, "_resolved_scope", None) or "project"
    if mode == "replace" and scope != "user":
        replace = getattr(installer, "_instruction_replace", None)
        if not callable(replace):
            raise RuntimeError("CE_MODE_REPLACE_UNSUPPORTED")
        outcome = replace(install_args)
        if outcome == "dry-run":
            raise DryRunDone([], commit)
    if scope == "user" or getattr(install_args, "_user_scope", False):
        user_install = getattr(installer, "_install_user_scope", None)
        if not callable(user_install):
            raise RuntimeError("CE_SCOPE_USER_UNSUPPORTED")
        progress_cb = (lambda msg: reporter.note_substep("Install core", msg)) if reporter is not None else None
        import inspect
        sig_params = inspect.signature(user_install).parameters
        has_varkw = any(p.kind is inspect.Parameter.VAR_KEYWORD for p in sig_params.values())
        call_kwargs: dict[str, object] = {}
        if has_varkw or "defer_cleanup" in sig_params:
            call_kwargs["defer_cleanup"] = True
        if has_varkw or "progress_cb" in sig_params:
            call_kwargs["progress_cb"] = progress_cb
        install_args._user_layer_result = user_install(install_args, **call_kwargs)
        return "user"
    return None


def _resolve_announced_version(repository: str, branch: str | None, opener, install_args) -> None:
    """F6: a standalone one-liner announces the remote branch version.

    A checkout knows its own version from local git, and an explicit override
    wins everywhere. Only a lone ``bootstrap.py`` (no git, no override, online)
    needs this bounded pre-header lookup; any failure falls back to the
    embedded version.
    """
    if (
        _EXTERNAL_DERIVED_VERSION is not None
        or derived_version_override() is not None
        or startup_commit_version() is not None
        or os.environ.get("CHAOS_ENGINE_OFFLINE") == "1"
        or opener is not urllib.request.urlopen
        or getattr(install_args, "from_bundle", None) is not None
    ):
        return
    version = derive_remote_commit_version(repository, branch or "main", fetcher=opener)
    if version is not None:
        os.environ[_DERIVED_VERSION_ENV] = version


def _resolve_remote_install_version(repository: str, commit: str, opener) -> None:
    """F5: the downloaded commit's version wins over a local startup version."""
    if (
        _EXTERNAL_DERIVED_VERSION is not None
        or os.environ.get("CHAOS_ENGINE_OFFLINE") == "1"
        or opener is not urllib.request.urlopen
    ):
        return
    remote_version = derive_remote_commit_version(repository, commit, fetcher=opener)
    if remote_version is not None:
        os.environ[_DERIVED_VERSION_ENV] = remote_version
    elif _DERIVED_VERSION_FROM_STARTUP:
        os.environ.pop(_DERIVED_VERSION_ENV, None)


class _RefusedTargetError(ValueError):
    def __init__(self, message: str, *, fix_next: str, exit_code: int = 2) -> None:
        self.fix_next = fix_next
        self.exit_code = exit_code
        super().__init__(message)


class _SigTermAbort(KeyboardInterrupt):
    signal_exit_code = 143


def _load_install_backup_mod(source: Path | None = None):
    cands = []
    if source is not None:
        cands.extend((source / "harness" / "runtime" / "install_backup.py", source / "runtime" / "install_backup.py"))
    root = checkout_root()
    cands.extend((root / "harness" / "runtime" / "install_backup.py", root / "runtime" / "install_backup.py"))
    path = next((item for item in cands if item.is_file() and not item.is_symlink()), None)
    if path is None:
        return None
    base = str(path.parents[1])
    if base not in sys.path:
        sys.path.insert(0, base)
    spec = importlib.util.spec_from_file_location("ce_install_backup_bs", path)
    if spec is None or spec.loader is None:
        return None
    mod = importlib.util.module_from_spec(spec)
    _prev = sys.modules.get("ce_install_backup_bs")
    sys.modules["ce_install_backup_bs"] = mod
    try:
        spec.loader.exec_module(mod)
    except BaseException:
        if _prev is None:
            sys.modules.pop("ce_install_backup_bs", None)
        else:
            sys.modules["ce_install_backup_bs"] = _prev
        raise
    return mod


def _requested_source_version(source: Path) -> str:
    for cand in (source / "VERSION", source / "harness" / "VERSION"):
        if cand.is_file() and not cand.is_symlink():
            try:
                return cand.read_text(encoding="utf-8").strip()
            except OSError:
                pass
    return ""


def _pre_download_check_project(project: Path, *, scope: str, allow_non_project: bool, enforce_markers: bool) -> str:
    if scope == "user" or allow_non_project:
        return ""
    resolved = Path(project).expanduser().resolve()
    home_ov = os.environ.get("CHAOS_ENGINE_USER_HOME", "").strip()
    r_home = Path(home_ov).expanduser().resolve() if home_ov else Path.home().resolve()
    sys_win = {"c:\\windows", "c:\\program files", "c:\\program files (x86)", "c:\\programdata"}
    sys_posix = {"/", "/tmp", "/private/tmp", "/usr", "/etc", "/bin", "/sbin", "/lib", "/lib64", "/opt", "/var", "/System", "/Library", "/Applications"}
    is_sys = str(resolved).rstrip("\\/").casefold() in sys_win if os.name == "nt" else str(resolved) in sys_posix
    if resolved == resolved.parent or os.path.ismount(resolved) or resolved == r_home or is_sys:
        raise _RefusedTargetError(f"{resolved} is not a project (refused root/home/system directory)", fix_next="cd into your project folder and rerun, or pass --allow-non-project")
    has_git = any((p / ".git").exists() for p in (resolved, *resolved.parents))
    markers = (".git", ".chaos-engine", ".chaos-engine-user", ".chaos-engine.toml", ".chaos-engine.local.toml", "package.json", "pyproject.toml", "pom.xml", "build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts", "go.mod", "Cargo.toml", "AGENTS.md")
    if enforce_markers and not has_git and not any((resolved / m).exists() for m in markers) and not any(list(resolved.glob(g)) for g in ("build.gradle*", "settings.gradle*", "*.csproj", "*.sln")):
        raise _RefusedTargetError(f"{resolved} is not a project (no git repo or project files)", fix_next="cd into your project folder and rerun, or pass --allow-non-project")
    git = shutil.which("git")
    if git and has_git:
        try:
            top = subprocess.run([git, "-C", str(resolved), "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=False, timeout=10)
            if top.returncode == 0 and top.stdout.strip() and Path(top.stdout.strip()).resolve() != resolved:
                return f'not at git top-level; consider cd "{Path(top.stdout.strip()).resolve()}"'
        except (OSError, subprocess.TimeoutExpired):
            pass
    return ""


def _run_install_rollback(
    project: Path,
    scratch: dict,
    error: BaseException,
    *,
    prior_install: bool = False,
    installer=None,
    commit: str = "",
    reporter: InstallReporter | None = None,
) -> None:
    if isinstance(error, InstallHealthError) and prior_install:
        error.observed_upgrade_commit = error.observed_commit
        error.observed_upgrade_components = error.observed_components
        error.observed_upgrade_component_details = error.observed_component_details
    if scratch.get("_rolled_back"):
        return
    backup = scratch.get("backup")
    backup_mod = scratch.get("backup_mod")
    has_core_backup = prior_install and (project / ".chaos-engine.backup").exists() and installer is not None
    if backup is None and not has_core_backup:
        return
    scratch["_rolled_back"] = True
    if reporter is not None:
        try:
            reporter.start("Roll back", remaining=())
        except Exception:
            pass
    if has_core_backup:
        _rollback_replaced_core(project, error, prior_install=prior_install, installer=installer, commit=commit)
    rb_ok = True
    if backup is not None and backup_mod is not None:
        try:
            rb = backup_mod.restore_install_backup(backup.backup_dir)
            if reporter is not None and rb is not None:
                reporter.note_substep("Roll back", f"{rb.restored} restored, {rb.removed} removed")
        except Exception as rb_err:
            rb_ok = False
            sys.stderr.write(f"Rollback warning: {rb_err} (backup kept at {backup.backup_dir})\n")
            if reporter is not None:
                try:
                    reporter.note_substep("Roll back", "incomplete (backup kept)")
                except Exception:
                    pass
    if reporter is not None and rb_ok:
        try:
            reporter.complete("Roll back", remaining=())
        except Exception:
            pass


def _finish_cleanup(project: Path, scratch: dict, install_args: object | None, reporter: InstallReporter, remaining) -> None:
    rem = remaining("Clean up") if callable(remaining) else ()
    reporter.start("Clean up", remaining=rem)
    backup = scratch.get("backup")
    backup_mod = scratch.get("backup_mod")
    keep_backup = bool(getattr(install_args, "keep_backup", False) or os.environ.get("CHAOS_ENGINE_KEEP_BACKUP") == "1")
    if backup is not None and backup_mod is not None:
        removed = backup_mod.cleanup_install_backup(backup.backup_dir, keep_backup=keep_backup)
        if keep_backup:
            reporter.note_substep("Clean up", f"kept {backup.backup_dir}")
        elif removed:
            reporter.note_substep("Clean up", "backup removed")
    layer = getattr(install_args, "_user_layer_result", None) if install_args is not None else None
    if isinstance(layer, dict) and layer.get("deferred_finalize"):
        try:
            import runtime.user_layer as _ul
            from runtime.user_paths import home_dir as _home_dir
            _ul.finalize_user_layer_upgrade(
                home=_home_dir(),
                data_root=Path(layer["dataRoot"]),
                commit=str(layer["commit"]),
                previous_commit=str(layer.get("previousCommit") or ""),
            )
        except Exception:
            pass
    if project is not None and not getattr(reporter, "user_scope", False):
        clear_stale_install_failure_artifacts(project, keep_backup=keep_backup)
    reporter.complete("Clean up", remaining=rem)


def _run_core_install(
    project: Path,
    scratch: dict,
    *,
    repository: str,
    branch: str | None,
    skip_tools: bool,
    with_maven_tools: bool,
    maven_tools_mode: str,
    distribution: str | None,
    opener,
    provisioner,
    reporter: InstallReporter,
    bundle_options: dict[str, bool] | None,
    addons_requested: set[str] | None,
    addons_removed: set[str] | None,
    confirm,
    remaining,
    completion_targets: tuple[str, ...] | None = None,
    install_args: object | None = None,
    check_project: bool = False,
) -> tuple[Path, str, object]:
    confirm("Resolve source")
    reporter.start("Resolve source", remaining=remaining("Resolve source"))
    commit, resolved_branch = resolve_latest(repository, branch, opener=opener)
    _resolve_remote_install_version(repository, commit, opener)
    note_commit = getattr(reporter, "note_commit", None)
    if callable(note_commit):
        note_commit(commit)
    reporter.complete("Resolve source", remaining=remaining("Resolve source"))
    scratch["temporary"] = tempfile.TemporaryDirectory(
        prefix="chaos-engine-bootstrap-", dir=disjoint_download_parent(project)
    )
    temporary = scratch["temporary"]
    confirm("Download source")
    reporter.start("Download source", remaining=remaining("Download source"))
    source = download_source(
        repository,
        commit,
        Path(temporary.name),
        opener=opener,
        reporter=reporter,
        project=project,
    )
    root_layout = bool(getattr(download_source, "last_root_layout", False))
    user_scope = _install_args_user_scope(install_args)
    effective_user = user_scope or (install_args is not None and getattr(install_args, "_resolved_scope", None) == "user")
    resolved_scope = (
        "user"
        if effective_user
        else ("both" if (install_args is not None and (getattr(install_args, "_user_scope_also", False) or getattr(install_args, "_resolved_scope", None) == "both")) else "project")
    )
    reporter.user_scope = bool(effective_user)
    source_url = source_tree_url(repository, commit, root_layout=root_layout)
    reporter.detail = source_url
    backup_mod = _load_install_backup_mod(source)
    scratch["backup_mod"] = backup_mod
    allow_non_project = bool(getattr(install_args, "allow_non_project", False) or os.environ.get("CHAOS_ENGINE_ALLOW_NON_PROJECT") == "1")
    allow_downgrade = bool(getattr(install_args, "allow_downgrade", False) or os.environ.get("CHAOS_ENGINE_ALLOW_DOWNGRADE") == "1")
    keep_edits = not bool(getattr(install_args, "overwrite_edits", False) or os.environ.get("CHAOS_ENGINE_OVERWRITE_EDITS") == "1")
    req_ver = _requested_source_version(source)
    if backup_mod is not None and (req_ver or check_project):
        backup_mod.check_project_target(project, scope=resolved_scope, allow_non_project=allow_non_project, requested_commit=commit, requested_version=req_ver or None, allow_downgrade=allow_downgrade, enforce_markers=check_project)
    if not effective_user:
        _prepare_shaft_addons(project, source, opener, requested=addons_requested, removed=addons_removed)
    reporter.complete("Download source", remaining=remaining("Download source"))
    confirm("Plan changes")
    reporter.start("Plan changes", remaining=remaining("Plan changes"))
    dry_run_mode = os.environ.get("CHAOS_ENGINE_DRY_RUN") == "1"
    plan = None
    if backup_mod is not None:
        plan_opts = {"scope": resolved_scope, "commit": commit, "keep_edits": keep_edits, "hosts": completion_targets}
        if dry_run_mode:
            try:
                plan = backup_mod.plan_install_changes(project, source, plan_opts)
            except Exception:
                plan = None
        else:
            plan = backup_mod.plan_install_changes(project, source, plan_opts)
        if plan is not None:
            scratch["plan"] = plan
            counts = plan.summary_counts()
            reporter.note_substep("Plan changes", f"+{counts['create']} ~{counts['modify']} -{counts['delete']}")
    if dry_run_mode and effective_user:
        user_actions = [
            {"path": "user-receipt.json", "action": "create"},
            {"path": "current/launch.py", "action": "create"},
            {"path": "current/tool.py", "action": "create"},
            {"path": "bin/chaosengine-harness", "action": "create"},
        ]
        reporter.complete("Plan changes", remaining=remaining("Plan changes"))
        raise DryRunDone(user_actions, commit)
    if dry_run_mode and not effective_user:
        if getattr(download_source, "last_manifest_used", False):
            actions, reason = list(getattr(download_source, "last_actions", []) or []), None
        else:
            actions, reason = plan_dry_run_file_actions(project, source)
        if reason is not None:
            reporter.complete("Plan changes", remaining=remaining("Plan changes"))
            raise DryRunDone([], commit, missing_reason=reason)
        planned = {str(r.get("path")) for r in actions}
        for row in dry_run_host_surface_actions(project, source, completion_targets):
            if str(row.get("path")) not in planned:
                actions.append(row); planned.add(str(row.get("path")))
        if plan is not None:
            skip_surf = {rel for _h, rel, _u in _HOST_SURFACE_FILES} | {_OPENCODE_LEGACY_PLUGIN}
            for row in plan.dry_run_rows():
                rp = str(row.get("path") or "")
                if rp and rp not in planned and rp not in skip_surf and rp != ".chaos-engine" and not rp.startswith(".chaos-engine/"):
                    actions.append(row); planned.add(rp)
        reporter.complete("Plan changes", remaining=remaining("Plan changes"))
        raise DryRunDone(actions, commit)
    reporter.complete("Plan changes", remaining=remaining("Plan changes"))
    confirm("Back up")
    reporter.start("Back up", remaining=remaining("Back up"))
    if backup_mod is not None and plan is not None and os.environ.get("CHAOS_ENGINE_DRY_RUN") != "1":
        backup = backup_mod.create_install_backup(plan)
        scratch["backup"], scratch["backup_dir"] = backup, backup.backup_dir
        if install_args is not None:
            setattr(install_args, "_backup_dir", backup.backup_dir)
        reporter.note_substep("Back up", f"{backup.file_count} files")
    else:
        reporter.note_substep("Back up", "skipped")
    reporter.complete("Back up", remaining=remaining("Back up"))
    if os.environ.get("CHAOS_ENGINE_KEEP_EDITS") == "1":
        drifted = verify_named_paths(project / ".chaos-engine")
        if drifted:
            raise SyncKeepEdits(drifted)
    installer = load_installer(source)
    scratch["installer"] = installer
    scratch["commit"] = commit
    if effective_user:
        label = "Install core"
        confirm(label)
        rem = remaining(label)
        reporter.start(label, remaining=rem)
        reporter.trace(f"install core commit={commit} scope=user")
        if _bootstrap_scope_mode(installer, install_args, project, commit, source=source, reporter=reporter) != "user":
            raise RuntimeError("CE_SCOPE_USER_UNSUPPORTED")
        _prepare_shaft_addons(
            project,
            source,
            opener,
            requested=addons_requested,
            removed=addons_removed,
        )
        shaft_res = _provision_shaft_agentic_tools(
            project,
            source,
            opener,
            skip_tools=skip_tools,
            skip_pack_post_install=bool(getattr(install_args, "skip_pack_post_install", False)),
            clients=completion_targets,
            scope="user",
            requested=addons_requested,
            removed=addons_removed,
        )
        if isinstance(shaft_res, dict) and install_args is not None:
            setattr(install_args, "_shaft_provision", shaft_res)
        reporter.complete(label, remaining=rem)
        scratch["_bootstrap_user_only"] = True
        return source, commit, installer
    if _bootstrap_scope_mode(installer, install_args, project, commit, source=source) == "user":
        _provision_shaft_agentic_tools(
            project,
            source,
            opener,
            skip_tools=skip_tools,
            skip_pack_post_install=bool(getattr(install_args, "skip_pack_post_install", False)),
            clients=completion_targets,
            scope="user",
            requested=addons_requested,
            removed=addons_removed,
        )
        scratch["_bootstrap_user_only"] = True
        return source, commit, installer
    addons: tuple[str, ...] = ()
    plan = getattr(installer, "plan_install", None)
    planned = plan(project, source, addons_requested or set(), addons_removed or set()) if callable(plan) else None
    if isinstance(planned, tuple) and len(planned) == 2 and isinstance(planned[0], str):
        distribution = distribution or planned[0]
        addons = tuple(planned[1])
        if addons:
            download_addon_files(
                repository, commit, Path(temporary.name), source, addons, opener=opener, reporter=reporter
            )
    elif addons_requested or addons_removed:
        raise ValueError("this ChaosEngine revision does not support optional add-ons")
    distribution = resolve_distribution(installer, project, source, distribution)
    addon_options = {"addons": addons} if addons else {}
    if distribution == "portable":
        provenance = {"kind": "git-digest", "repositorySha256": hashlib.sha256(repository.casefold().encode()).hexdigest(), "branchSha256": hashlib.sha256(resolved_branch.encode()).hexdigest(), "commit": commit}
    else:
        provenance = {"kind": "git", "repository": repository, "branch": resolved_branch, "commit": commit}
    legacy_layout = getattr(installer, "legacy_profile_layout", None)
    legacy_packs = legacy_layout(project / ".chaos-engine") if callable(legacy_layout) else []
    pre_shaft_clients: tuple[str, ...] | None = completion_targets
    if pre_shaft_clients is None:
        sync_mod = _load_shaft_sync_module(project, source)
        detect_fn = getattr(sync_mod, "_detect_host_clients", None) if sync_mod is not None else None
        if callable(detect_fn):
            pre_shaft_clients = tuple(detect_fn(project, os.environ))
    fn = getattr(installer, "record_completion_targets" if completion_targets is not None else "clear_completion_targets", None)
    if callable(fn):
        fn(project, completion_targets) if completion_targets is not None else fn(project)
    confirm("Install core")
    reporter.start("Install core", remaining=remaining("Install core"))
    reporter.trace(f"install core commit={commit} distribution={distribution}")
    if skip_tools:
        target = installer.install(
            project, source, commit, source_record=provenance, distribution=distribution,
            **addon_options,
        )
        reporter.complete("Install core", remaining=remaining("Install core"))
        # Tool provisioning is skipped. Host adapters still bind so doctor can
        # see a receipt for the core that just installed.
        hosts_py = runtime_module(Path(target), "hosts.py")
        if hosts_py.is_file() and not hosts_py.is_symlink():
            host_controller = installer.load_installed_controller(Path(target), "hosts")
            manifest = json.loads((Path(target) / "manifest.json").read_text(encoding="utf-8"))
            digest = manifest.get("capabilityPolicySha256")
            install_kw = {"core_commit": commit, "capability_policy_digest": digest if isinstance(digest, str) else None}
            try:
                host_controller.install(project, **install_kw, keep_edits=keep_edits)
            except TypeError:
                host_controller.install(project, **install_kw)
        mark = getattr(installer, "mark_tools_skipped", None)
        if callable(mark):
            mark(target)
    else:
        confirm("Install tools")
        if with_maven_tools:
            confirm("Maven tools")
        target = installer.install_with_dependencies(project, source, commit, provisioner=provisioner, source_record=provenance, distribution=distribution, with_maven_tools=with_maven_tools, maven_tools_mode=maven_tools_mode, reporter=reporter, confirmer=confirm, bundle_options=bundle_options, **addon_options)
        _complete_dependency_steps(reporter, remaining, with_maven_tools=with_maven_tools)
    reporter.start("Git hooks", remaining=remaining("Git hooks"))
    _wire_post_install_side_effects(installer, project)
    reporter.complete("Git hooks", remaining=remaining("Git hooks"))
    reporter.start("Configure agents", remaining=remaining("Configure agents"))
    _provision_shaft_agentic_tools(
        project,
        source,
        opener,
        skip_tools=skip_tools,
        skip_pack_post_install=bool(getattr(install_args, "skip_pack_post_install", False)),
        clients=pre_shaft_clients,
        scope=resolved_scope,
        requested=addons_requested,
        removed=addons_removed,
    )
    _finish_host_completion(installer, project, completion_targets, already_wired=not skip_tools)
    reporter.complete("Configure agents", remaining=remaining("Configure agents"))
    if scratch.get("backup") is not None and backup_mod is not None:
        try:
            backup_mod.record_created_hashes(scratch["backup"].backup_dir, project)
        except OSError:
            pass
    suggest = getattr(installer, "suggest_addons", None)
    tips = suggest(project, source, addons) if callable(suggest) else []
    if tips:
        print(installer.addon_tip(tips), file=sys.stderr)
    if legacy_packs:
        # CE-10 hard cut: name the replaced profiles/<name> layout once.
        replaced = not legacy_layout(project / ".chaos-engine")
        print(installer.hard_cut_message(legacy_packs, replaced=replaced), file=sys.stderr)
    if install_args is not None and getattr(install_args, "_user_scope_also", False):
        install_args.project = project
        install_args.commit = commit
        extra = getattr(installer, "_install_user_scope", None)
        if not callable(extra):
            raise RuntimeError("CE_SCOPE_USER_UNSUPPORTED")
        try:
            install_args._user_layer_result = extra(install_args, defer_cleanup=True)
        except TypeError:
            install_args._user_layer_result = extra(install_args)
    return target, commit, installer


def _wire_post_install_side_effects(installer, project: Path) -> None:
    """Re-wire the git secret guard and store timer, as ``install.py install`` does.

    The one-liner upgrade path calls ``install_with_dependencies`` directly, so
    without this the hooks under ``.git/chaos-engine-hooks`` keep the previous
    release's ``secret_guard.py`` and doctor reports ``secret-guard: fail``.
    """
    wire = getattr(installer, "_install_store_schedule", None)
    if callable(wire):
        wire(project)


def _complete_dependency_steps(reporter: InstallReporter, remaining, *, with_maven_tools: bool) -> None:
    def _rem(name: str, alt: str | None = None) -> tuple[str, ...]:
        for cand in (name, alt):
            if not cand:
                continue
            try:
                return tuple(remaining(cand))
            except (ValueError, KeyError):
                continue
        return ()

    for prov_label in ("Install tools", "Provision dependencies"):
        if prov_label in getattr(reporter, "_in_flight", ()) or reporter.current_operation == prov_label:
            prov_rem = _rem(prov_label, "Provision dependencies" if prov_label == "Install tools" else "Install tools")
            if with_maven_tools and (
                "Maven tools" in getattr(reporter, "completed_operations", ())
                or "Install Maven Tools" in getattr(reporter, "completed_operations", ())
            ):
                prov_rem = tuple(op for op in prov_rem if op not in {"Maven tools", "Install Maven Tools"})
            reporter.complete(prov_label, remaining=prov_rem)
    if with_maven_tools:
        completed = set(getattr(reporter, "completed_operations", ()))
        if "Install Maven Tools" in getattr(reporter, "_in_flight", ()) or "Install Maven Tools" in getattr(reporter, "remaining_operations", ()):
            reporter.complete("Install Maven Tools", remaining=_rem("Install Maven Tools", "Maven tools"))
        elif "Maven tools" in getattr(reporter, "_in_flight", ()) or ("Maven tools" not in completed and "Install Maven Tools" not in completed):
            try:
                remaining("Maven tools")
                target_label = "Maven tools"
            except (ValueError, KeyError):
                target_label = "Install Maven Tools"
            reporter.complete(target_label, remaining=_rem(target_label))
    if "Install core" in getattr(reporter, "_in_flight", ()) or (
        reporter.current_operation == "Install core"
    ):
        reporter.complete("Install core", remaining=_rem("Install core"))


def _publish_heal_handoff(
    project: Path,
    *,
    repository: str,
    commit: str,
    target: Path,
    installer,
    host_controller,
    reporter: InstallReporter,
    remaining,
    confirm,
    interactive: bool,
    terminal_context,
    doctor: dict,
    health_error: BaseException,
    completion_targets: tuple[str, ...] | None = None,
    clients: dict | None = None,
) -> dict[str, object]:
    reporter.complete("Verify", remaining=remaining("Verify"))
    if clients is None:
        try:
            confirm("Activate clients")
            reporter.start("Activate clients", remaining=remaining("Activate clients"))
            clients = _activate_resolved_clients(
                installer, host_controller, project, completion_targets, confirm, interactive=interactive
            )
            reporter.complete("Activate clients", remaining=())
        except Exception:
            clients = {"clients": {}}
    prefix = installer_cli_prefix(project) or _installer_cli_text()
    fields = installer_issue_fields(
        "CE-INSTALL-FAILED",
        health_error,
        reporter,
        project,
        f"{prefix} status --project . --json",
        f"{prefix} doctor --project . --json",
    )
    issue_url = publish_installer_issue(repository, "CE-INSTALL-FAILED", fields, root=project)
    write_heal_handoff(project, fields, issue_url)
    doctor["clients"] = clients.get("clients", {})
    if terminal_context is not None:
        terminal_context.__exit__(None, None, None)
    reporter.success(
        project,
        doctor,
        doctor["clients"],
        repository=repository,
        include_heal_handoff=True,
    )
    reporter.close()
    return attach_install_receipt(
        {
            "status": "heal-handoff",
            "root": str(target),
            "commit": commit,
            "clients": clients,
            "doctor": doctor,
            "issueUrl": issue_url,
        },
        reporter,
    )


def _rollback_failed_verify(
    project: Path,
    error: BaseException,
    *,
    prior_install: bool,
    installer,
    commit: str,
    terminal_context,
) -> None:
    if isinstance(error, InstallHealthError) and prior_install:
        error.observed_upgrade_commit = error.observed_commit
        error.observed_upgrade_components = error.observed_components
        error.observed_upgrade_component_details = error.observed_component_details
    if not isinstance(error, (KeyboardInterrupt, InstallCancelled)):
        _rollback_replaced_core(project, error, prior_install=prior_install, installer=installer, commit=commit)
    if terminal_context is not None:
        terminal_context.__exit__(*sys.exc_info())
    raise


def _rollback_replaced_core(
    project: Path,
    error: BaseException,
    *,
    prior_install: bool,
    installer,
    commit: str,
) -> None:
    backup = project / ".chaos-engine.backup"
    keep_core = False
    if prior_install and backup.exists():
        probe = getattr(installer, "account_rollback_has_exact_prior_host_receipt", None)
        if callable(probe):
            try:
                keep_core = probe(project) is False
            except (OSError, ValueError):
                # A probe failure must not replace the verify error.
                keep_core = True
    if prior_install and backup.exists() and not keep_core:
        _swap_back_previous_core(project, error, installer=installer, commit=commit)


def _swap_back_previous_core(project: Path, error: BaseException, *, installer, commit: str) -> None:
    core_marker = project / ".chaos-engine" / "install.py"
    core_before = _regular_file_bytes(core_marker)
    try:
        installer.rollback(project)
    except ValueError as rollback_error:
        # A missing receipt raised before any swap keeps the new core.
        # A swap that already replaced the core must stay visible.
        core_unchanged = core_before is not None and _regular_file_bytes(core_marker) == core_before
        if not (_inexact_prior_rollback(rollback_error) and core_unchanged):
            raise
    else:
        # #6338: say which core is installed after the rollback.
        restored = installed_core_commit(project)
        if restored is not None:
            error.rolled_back_to = restored  # type: ignore[attr-defined]
            error.rolled_back_from = commit  # type: ignore[attr-defined]
            record_install_rollback(project, commit, restored)


def _activate_resolved_clients(installer, host_controller, project: Path, targets, confirm, *, interactive: bool):
    """Today's activation when unattended; selected Claude/Codex only when targets are set."""
    if targets is None:
        if interactive:
            return host_controller.activate_detected_plugins(project, confirmer=confirm)
        return host_controller.activate_detected_plugins(project)
    activate = getattr(installer, "activate_completion_targets", None)
    if not callable(activate):
        return {"clients": {}}
    return activate(
        project,
        targets,
        host_controller=host_controller,
        confirmer=confirm if interactive else None,
    )


def _write_blocker_lines(reporter, rows: list[dict], names: list[str]) -> None:
    """Print each failing component and its reason. Never a bare healthy/total count."""
    stream = reporter.stream
    if rows:
        for row in rows:
            reason = row.get("reason") or "unhealthy"
            stream.write(f"{row['name']}: {reason}\n")
    else:
        for name in names:
            stream.write(f"{name}: unhealthy\n")
    stream.flush()


def _verify_and_activate(
    project: Path,
    *,
    repository: str,
    commit: str,
    target: Path,
    installer,
    reporter: InstallReporter,
    remaining,
    confirm,
    interactive: bool,
    prior_install: bool,
    terminal_context,
    completion_targets: tuple[str, ...] | None = None,
    scope: str = "user",
    install_args: object | None = None,
    scratch: dict | None = None,
) -> dict[str, object]:
    host_controller = installer.load_installed_controller(target, "hosts")
    try:
        confirm("Activate clients")
        reporter.start("Activate clients", remaining=remaining("Activate clients"))
        clients = _activate_resolved_clients(
            installer, host_controller, project, completion_targets, confirm, interactive=interactive
        )
        reporter.complete("Activate clients", remaining=remaining("Activate clients"))
        reporter.start("Verify", remaining=remaining("Verify"))
        migrate = getattr(host_controller, "migrate_legacy_memory_store", None)
        if callable(migrate):
            migrate(project)
        doctor = verify_gate_doctor(installer, target, project)
        if _required_install_unhealthy(doctor):
            before = doctor_blocker_rows(doctor if isinstance(doctor, dict) else {})
            names = [row["name"] for row in before] or _blocker_names(doctor if isinstance(doctor, dict) else {})
            reporter.start("Self-heal failed checks", remaining=remaining("Verify"))
            _write_blocker_lines(reporter, before, names)
            _one_shot_repair(project, installer, names)
            doctor = verify_gate_doctor(installer, target, project)
            after = (
                doctor_blocker_rows(doctor)
                if _required_install_unhealthy(doctor)
                else []
            )
            still = {row["name"] for row in after}
            repaired = [name for name in names if name not in still]
            left = [row["name"] for row in after]
            reporter.stream.write(
                "Self-heal repaired: "
                + (", ".join(repaired) or "none")
                + "; remaining: "
                + (", ".join(left) or "none")
                + "\n"
            )
            reporter.stream.flush()
            reporter.complete("Self-heal failed checks", remaining=remaining("Verify"))
        if _required_install_unhealthy(doctor):
            health_error = InstallHealthError("Verify", doctor)
            if not prior_install and core_install_py(project):
                return _publish_heal_handoff(
                    project,
                    repository=repository,
                    commit=commit,
                    target=target,
                    installer=installer,
                    host_controller=host_controller,
                    reporter=reporter,
                    remaining=remaining,
                    confirm=confirm,
                    interactive=interactive,
                    terminal_context=terminal_context,
                    doctor=doctor,
                    health_error=health_error,
                    completion_targets=completion_targets,
                    clients=clients,
                )
            raise health_error
        reporter.detail = "verifying final doctor health"
        doctor = final_install_doctor(target, project, doctor)
        components = doctor.get("components") if isinstance(doctor, dict) else None
        if (
            isinstance(components, dict)
            and isinstance(components.get("mempalace-config"), dict)
            and components["mempalace-config"].get("status") == "degraded"
        ):
            reporter.detail = "repairing mempalace config"
            _one_shot_repair(project, installer, ["mempalace"])
            doctor = final_install_doctor(target, project, doctor)
            components = doctor.get("components") if isinstance(doctor, dict) else None
        if (
            isinstance(components, dict)
            and isinstance(components.get("graphify"), dict)
            and components["graphify"].get("status") in {"sync-advisory", "degraded"}
            and "not current for this worktree" not in str(components["graphify"].get("detail") or "")
        ):
            reporter.detail = "refreshing graphify index"
            _one_shot_repair(project, installer, ["graphify"])
            doctor = final_install_doctor(target, project, doctor)
        if _required_install_unhealthy(doctor):
            final_blockers = doctor_blocker_rows(doctor if isinstance(doctor, dict) else {})
            final_names = [row["name"] for row in final_blockers] or _blocker_names(
                doctor if isinstance(doctor, dict) else {}
            )
            if "graphify" in final_names:
                reporter.detail = "repairing graphify"
                _one_shot_repair(project, installer, ["graphify"])
                doctor = final_install_doctor(target, project, doctor)
            if "mempalace" in final_names or "mempalace-config" in final_names:
                reporter.detail = "repairing mempalace"
                _one_shot_repair(project, installer, ["mempalace"])
                doctor = final_install_doctor(target, project, doctor)
        if _required_install_unhealthy(doctor):
            reporter.failed_operation = "Verify"
            raise InstallHealthError("Verify", doctor)
        comp_map = doctor.get("components") if isinstance(doctor, dict) else None
        if isinstance(comp_map, dict) and comp_map:
            ok_count = sum(1 for v in comp_map.values() if isinstance(v, dict) and v.get("status") == "healthy")
            reporter.note_substep("Verify", f"doctor {ok_count}/{len(comp_map)}")
        reporter.complete("Verify", remaining=remaining("Verify"))
        _run_optimize_existing(project, reporter=reporter, remaining=remaining, scope=scope, phase="mcp", complete=True, backup_dir=(scratch or {}).get("backup_dir"), post_verify=True)
        doctor["clients"] = clients.get("clients", {})
    except BaseException as error:
        if isinstance(error, KeyboardInterrupt):
            note_keyboard_interrupt(reporter.current_operation or "install")
        elif reporter is not None:
            reporter.fail(one_line_cause(error, root=project))
        reporter.close()
        _run_install_rollback(
            project,
            scratch if scratch is not None else {},
            error,
            prior_install=prior_install,
            installer=(scratch or {}).get("installer") or installer,
            commit=str((scratch or {}).get("commit") or commit or ""),
            reporter=reporter,
        )
        if terminal_context is not None:
            terminal_context.__exit__(*sys.exc_info())
        raise
    pack_state: dict[str, object] = {"commit": commit}
    post_install_fn = globals().get("post_install_packs")
    pack_list_fn = globals().get("pack_post_installs")
    if install_args is not None and callable(post_install_fn):
        entries = pack_list_fn(project) if callable(pack_list_fn) else []
        skip_pack = bool(getattr(install_args, "skip_pack_post_install", False))
        if entries and not skip_pack:
            reporter.start("Pack tools", remaining=())
        pack_code = post_install_fn(install_args, pack_state)
        if entries and not skip_pack:
            reporter.complete("Pack tools", remaining=())
        setattr(install_args, "_pack_post_install_done", True)
        setattr(install_args, "_pack_post_install_code", pack_code)
    _finish_cleanup(project, scratch if scratch is not None else {}, install_args, reporter, remaining)
    if terminal_context is not None:
        terminal_context.__exit__(None, None, None)
    reporter.success(project, doctor, doctor["clients"], repository=repository)
    reporter.close()
    payload: dict[str, object] = {
        "status": "installed",
        "root": str(target),
        "commit": commit,
        "clients": clients,
        "doctor": doctor,
    }
    if isinstance(pack_state.get("packPostInstall"), dict):
        payload["packPostInstall"] = pack_state["packPostInstall"]
    return attach_install_receipt(
        payload,
        reporter,
    )


def lift_consumer_project(project: Path) -> Path:
    """Return the given project directory. The installer does not climb to a parent.

    Standalone curl|bash file: same rule as install.py, without importing it.
    """
    return Path(project).resolve()


def install_latest(
    project: Path,
    *,
    repository: str,
    branch: str | None = None,
    skip_tools: bool = False,
    with_maven_tools: bool = False,
    maven_tools_mode: str = "native",
    distribution: str | None = None,
    opener=urllib.request.urlopen,
    provisioner=None,
    interactive: bool = False,
    reporter: InstallReporter | None = None,
    terminal_factory=interactive_terminal,
    bundle_options: dict[str, bool] | None = None,
    addons_requested: set[str] | None = None,
    addons_removed: set[str] | None = None,
    hosts: str | None = None,
    install_args: object | None = None,
    check_project: bool = False,
) -> dict[str, object]:
    if skip_tools and with_maven_tools:
        raise ValueError("--with-maven-tools cannot be combined with --skip-tools")
    resolution = resolve_install_hosts(explicit=hosts)
    project = lift_consumer_project(Path(project))
    if not project.is_dir():
        raise ValueError(f"project is not a directory: {project}")
    with_maven_tools = wants_maven_tools(
        project, skip_tools=skip_tools, requested=with_maven_tools
    )
    reporter = reporter or InstallReporter()
    guard_scope = str(getattr(install_args, "_resolved_scope", None) or ("user" if _install_args_user_scope(install_args) else "project"))
    resolved_scope = str(getattr(install_args, "_resolved_scope", None) or guard_scope)
    reporter.scope = resolved_scope
    reporter.user_scope = guard_scope == "user"
    allow_non_project = bool((install_args is not None and getattr(install_args, "allow_non_project", False)) or os.environ.get("CHAOS_ENGINE_ALLOW_NON_PROJECT") == "1")
    warn_msg = _pre_download_check_project(project, scope=guard_scope, allow_non_project=allow_non_project, enforce_markers=check_project)
    reporter.announce(project, repository, branch or "default")
    _resolve_announced_version(repository, branch, opener, install_args)
    terminal_context, terminal_input = _open_install_terminal(interactive, terminal_factory)
    if terminal_input is not None:
        completion_targets = run_first_run_wizard(
            project=project,
            repository=repository,
            with_maven_tools=with_maven_tools,
            input_stream=terminal_input,
            output=reporter.stream,
            ask_clients=not resolution.hosts,
            resolved_hosts=resolution.hosts,
        )
    else:
        completion_targets = resolution.hosts or None

    def confirm(name: str) -> None:
        if terminal_input is not None:
            confirm_operation(name, input_stream=terminal_input, output=reporter.stream)

    effective_user = (guard_scope == "user") and not bool(getattr(install_args, "_user_scope_also", False))
    operations = _install_operations(skip_tools, with_maven_tools, user_scope=effective_user)
    remaining = lambda name: tuple(operations[operations.index(name) + 1 :])
    prior_install = core_install_py(project) or (project / ".chaos-engine.backup").is_dir()
    scratch: dict = {"temporary": None}
    prev_term_handler = None
    on_main_thread = threading.current_thread() is threading.main_thread()
    if on_main_thread and hasattr(signal, "SIGTERM"):
        try:
            prev_term_handler = signal.getsignal(signal.SIGTERM)
            def _handle_sigterm(_signum, _frame):
                raise _SigTermAbort("terminated by SIGTERM")
            signal.signal(signal.SIGTERM, _handle_sigterm)
        except (ValueError, OSError):
            prev_term_handler = None
    user_only = False
    try:
        reporter.start("Check project", remaining=remaining("Check project"))
        if warn_msg:
            reporter.note(f"Warning: {warn_msg}")
            reporter.note_substep("Check project", warn_msg)
        else:
            reporter.note_substep("Check project", f"scope={guard_scope}")
        reporter.complete("Check project", remaining=remaining("Check project"))
        target, commit, installer = _run_core_install(
            project,
            scratch,
            repository=repository,
            branch=branch,
            skip_tools=skip_tools,
            with_maven_tools=with_maven_tools,
            maven_tools_mode=maven_tools_mode,
            distribution=distribution,
            opener=opener,
            provisioner=provisioner,
            reporter=reporter,
            bundle_options=bundle_options,
            addons_requested=addons_requested,
            addons_removed=addons_removed,
            confirm=confirm,
            remaining=remaining,
            completion_targets=completion_targets,
            install_args=install_args,
            check_project=check_project,
        )
        user_only = bool(scratch.get("_bootstrap_user_only"))
        if not user_only and scratch["temporary"] is not None:
            scratch["temporary"].cleanup()
            scratch["temporary"] = None
    except DryRunDone as done:
        if scratch["temporary"] is not None:
            scratch["temporary"].cleanup()
        if terminal_context is not None:
            terminal_context.__exit__(None, None, None)
        reporter.close()
        if done.missing_reason is not None:
            summary = f"File plan was not produced: {done.missing_reason}"
            if os.environ.get("CHAOS_ENGINE_QUIET") != "1":
                print(summary, file=sys.stderr)
            return {
                "status": "manifest-missing",
                "commit": done.commit,
                "root": str(project / ".chaos-engine"),
                "summary": summary,
                "message": summary,
            }
        summary = format_sync_counts(done.actions)
        retired = [str(row["path"]) for row in done.actions if row.get("retired")]
        if retired:
            summary += "; retired receipts: " + ", ".join(retired)
        updated_files = [str(row["path"]) for row in done.actions if row.get("action") in {"update", "edited"}]
        if updated_files:
            summary += "; updated files: " + ", ".join(updated_files)
        host_files = [str(row["path"]) for row in done.actions if row.get("host_surface")]
        detected_packs: list[str] = []
        if any((project / m).is_file() for m in ("pom.xml", "build.gradle", "build.gradle.kts", "gradle/libs.versions.toml")):
            for candidate in ("pom.xml", "build.gradle", "build.gradle.kts", "gradle/libs.versions.toml"):
                cp = project / candidate
                try:
                    if cp.is_file() and "shaft" in cp.read_text(encoding="utf-8", errors="ignore").casefold():
                        detected_packs.append("shaft")
                        break
                except OSError:
                    pass
        detected_hosts = [label for _hid, label, found in detect_install_hosts() if found]
        if host_files:
            summary += "; host files: " + ", ".join(host_files)
        summary += (
            f"; os={sys.platform}, scope={guard_scope}"
            + (f", hosts={','.join(detected_hosts)}" if detected_hosts else "")
            + (f", packs={','.join(detected_packs)}" if detected_packs else "")
            + ", update_check=daily-first-prompt"
        )
        if os.environ.get("CHAOS_ENGINE_QUIET") != "1":
            print(summary, file=sys.stderr)
        return {
            "status": "dry-run",
            "commit": done.commit,
            "root": str(project / ".chaos-engine"),
            "scope": guard_scope,
            "os": sys.platform,
            "hosts": detected_hosts,
            "detectedPacks": detected_packs,
            "updateCheck": "daily-first-prompt",
            "summary": summary,
            "sync": sync_counts(done.actions),
            "plan": done.actions,
        }
    except BaseException as error:
        if isinstance(error, SystemExit):
            if scratch["temporary"] is not None:
                scratch["temporary"].cleanup()
            if terminal_context is not None:
                terminal_context.__exit__(*sys.exc_info())
            reporter.close()
            if prev_term_handler is not None:
                with_sig = getattr(signal, "SIGTERM", None)
                if with_sig is not None:
                    signal.signal(with_sig, prev_term_handler)
            raise
        if getattr(error, "exit_code", None) == 2 and hasattr(error, "fix_next"):
            if scratch["temporary"] is not None:
                scratch["temporary"].cleanup()
            if terminal_context is not None:
                terminal_context.__exit__(*sys.exc_info())
            reporter.close()
            if prev_term_handler is not None and hasattr(signal, "SIGTERM"):
                signal.signal(signal.SIGTERM, prev_term_handler)
            raise
        if not isinstance(error, KeyboardInterrupt) and reporter is not None:
            cause_root = None if _install_args_user_scope(install_args) else project
            reporter.fail(one_line_cause(error, root=cause_root))
        _run_install_rollback(project, scratch, error, prior_install=prior_install, installer=scratch.get("installer"), commit=str(scratch.get("commit") or ""), reporter=reporter)
        if not _install_args_user_scope(install_args):
            try:
                write_last_install_failure(project, error, step=getattr(reporter, "current", "") or "install")
            except Exception:
                pass
        trace_upstream_failure(reporter, error)
        defer = _defer_installed_upgrade(prior_install, reporter, error)
        reporter.close()
        if scratch["temporary"] is not None:
            scratch["temporary"].cleanup()
        if terminal_context is not None:
            terminal_context.__exit__(*sys.exc_info())
        if prev_term_handler is not None and hasattr(signal, "SIGTERM"):
            signal.signal(signal.SIGTERM, prev_term_handler)
        if defer:
            return installed_upgrade_deferred(project, reporter, error)
        raise
    if user_only:
        try:
            finish = getattr(installer, "complete_user_scope_install", None)
            if not callable(finish):
                _finish_cleanup(project, scratch, install_args, reporter, remaining)
                reporter.close()
                return {"status": "installed", "scope": "user", "root": str(project), "commit": commit}
            res = finish(project, source=target, commit=commit, installer=installer, reporter=reporter, remaining=remaining, skip_tools=skip_tools, provisioner=provisioner, bundle_options=bundle_options, install_args=install_args, repository=repository)
            backup = scratch.get("backup")
            backup_mod = scratch.get("backup_mod")
            if backup is not None and backup_mod is not None and not getattr(install_args, "_backup_cleaned", False):
                keep_backup = bool(getattr(install_args, "keep_backup", False) or os.environ.get("CHAOS_ENGINE_KEEP_BACKUP") == "1")
                backup_mod.cleanup_install_backup(backup.backup_dir, keep_backup=keep_backup)
            return res
        except BaseException as error:
            if not isinstance(error, KeyboardInterrupt) and reporter is not None:
                cause_root = None if _install_args_user_scope(install_args) else project
                reporter.fail(one_line_cause(error, root=cause_root))
            _run_install_rollback(project, scratch, error, prior_install=prior_install, installer=scratch.get("installer") or installer, commit=str(scratch.get("commit") or commit or ""), reporter=reporter)
            raise
        finally:
            if prev_term_handler is not None and hasattr(signal, "SIGTERM"):
                signal.signal(signal.SIGTERM, prev_term_handler)
            if terminal_context is not None:
                terminal_context.__exit__(None, None, None)
            if scratch["temporary"] is not None:
                scratch["temporary"].cleanup()
    if skip_tools or provisioner is not None:
        try:
            _finish_cleanup(project, scratch, install_args, reporter, remaining)
            if terminal_context is not None:
                terminal_context.__exit__(None, None, None)
            reporter.close()
            return {"status": "installed", "root": str(target), "commit": commit}
        finally:
            if prev_term_handler is not None and hasattr(signal, "SIGTERM"):
                signal.signal(signal.SIGTERM, prev_term_handler)
    try:
        return _verify_and_activate(
            project,
            repository=repository,
            commit=commit,
            target=target,
            installer=installer,
            reporter=reporter,
            remaining=remaining,
            confirm=confirm,
            interactive=interactive,
            prior_install=prior_install,
            terminal_context=terminal_context,
            completion_targets=completion_targets,
            scope=(
                getattr(install_args, "_resolved_scope", None) or "user"
                if install_args is not None
                else "user"
            ),
            install_args=install_args,
            scratch=scratch,
        )
    finally:
        if prev_term_handler is not None and hasattr(signal, "SIGTERM"):
            signal.signal(signal.SIGTERM, prev_term_handler)


# >>> generated: install_catalog
_INSTALL_CATALOG_EMBED = {'ce_user_paths': 'z:c-rM$ZFAek5&q6!am7q#K$V0NXWD6%FddG>SZY*JL()!MSp^~RC?W;{3;^mSuKU}&yN5d*-U!H%>rSE%5(V78+}`f9dwVAthA|B|i+K|IcRXh6FlNUaCrl>6tp_jMFj#xH1GaKfXTXxwN%?>|!HT(#yWwo*#oSH9*yD-SJNJU!1HIfj?sT5fBGDt;1uNjbT>j_K5|5WlW-ga2?(>w}w>u|Z!4t=ixwCp?_&w>R8z*IH%z58pC-w4o31=z%jC>~r)wczO*f?PP!Anvvxa}byhWv1J%<sH#moU<Jn52(BJap0x^Ah%sM=A3HWa;v6SP-TgpvO1c@Q$z8hR59M8HUkY$KjUQ_Ij7@Vs6{a+eTrWf_6aTq+S>#z3kD(NjAQBBYzFmi<rw#$zviIq8>0-a=V0Idn>+X_PrOZ!u!PRv*CB_CJg<f9)qu#gZKb=T7k3WY&2p<kQ#zy<-|bMKmighWj7=fqcc+e5P_M^JICMgBQShSOi-Hw6MSHTY}DEkG<Qy%lpet{#e!A8-zWZ?aLa92Eb{<YHTK-}h%{s)_PygLyd(|GeHtbyky+qI$EV}z+@4&#JiD0KujZ4PeLDTe1U$$CKL#I3n8V;Zm^y|};Bjf}xG8hF?_0QZ$P-pGj=dF_42{QwJ1-6c>z1dcQP18OfF6Ad)s4(P@$lA)jZjoGjWnSgASlxKu`&|pY2nl|uKdA8C!Fnq)Z6k&9EWjE10pknsYk@h@e;0{U>LvSkLbsyA$7-zT+XK7pPf&Pevum1rfLRYP@S=+1`rjw)Jz`6<aDdpyQ?!dDtIzGdtGN?{G!mTC%YUkP8+B|Lm?1s5h+iqF}=Aq-qXkr?{VA*L*pTWFy-55?fJZJ;Y|4wmBP>H)%`v@WQL1CI^=|;LtI}GTLJ*d`>SsL3PMF9rv$Udipw8QFTOu}DV;v%1Xc-w8%S_=e)?oL*H}J_qkB4J<uo@=Qm4xJ^73T77&k0s9EK?nNkPb?j{=Ap2e`=bgbY89B1{+tex8NS769BRYfU^$i)1LxC303KTNIQfGozl-!|JwXsz05)Y%z9ey1<5Ji|lG9D|P6#P7a+96Zt;Z!}og}kHGNcZ1!AUC;5E_mph*xkIz4y-<^l9<9`~jJNIs4Cw??Ck-q0rxxwbU2;u6<-iQ`>CSUYv*7z~mI5F?&lvLO4^GX`9$1UfJ@nZ6veyJG#t{s!s5l#Q;U9=>s*;&QPJiE8%qFcR{wjO)acVTZ-lfB2sr_buGisA3xTgmjl%3F_-L-O>DPD}7i2|b@gt26ri)^Q*0=9=<}b&JNcsZ^-vSVsQ6tQ!Hpl{dv{LunJ<2Y%?R?0o?`j#F<<dqEszi539$D3Yu_fzJ<h?uU|bvRqok=SLA8*nU{CG-S~(Rnn6z@cq2$@r52EU%Y**GnXtEve|*1h9vcTpSmFIe!~OirT7#PA`GzM0Yj;=kyvtC^fQY28Uh(~8WlhatfjOwsv%DOlpst$3S<61@j+O^mfasyS!U1-9l446y$UNJB_C^Kd_-<G$Q)e!R+}EcAH)~{f4R7_?<E$M)?>L;tYP3PgbV>oq%woI)>nHZ#n#&am9O+3JQ<9ZkgEBCqEfGF_s)V`?^sOdrDjE~8kL9h$$Wk`y|B+tz}a5gKTO`t!5vItv|?GNMjC_c_4H)&lf5{dO~xnM<LTw(0$<foj4u{vFK6S|XNxzu4|_eC&Bu!p)ARAGTH51Rv-xz^MD}tv{h>%Cnq66U)rPpR6P_ec2-)7s1b2tJ$V;ic#{SJNFt|tbgFFYGD#w`#7EIExj1Tj`rLz!8(nCPr0A8rKAdz7|PWesBA28H_wGxm0k(#0bM^+XRANEQOrkd5u>7LeDs%t7`lHqygJY<MfTS+vV%%|tCC+HIsSn$Q0`qIcaGH?!(Yc4wVcsyYCfF&Nvk^`*Bfdqo3tO=wA&5=T~hb)rtb?C1ks{Vi-*$_bn;|thTp;Pb5=I=#h`QAF8G;&a?)XAu<m>jJ~o{{x<6KBosY=B8EvO3sm>R1v*-;(r%*oYop;suaT16S}IWIV}9sVA%`bm%ZI!t`t#`FzWRl&=U!1`<%J^;;y{;$C87ciB$dFybrwK8)Wbk%O}1@Mn%~Wi_R|0}j!!h<9Az?{=3uH$KnynCRFC8SMc}HsQ`+F`wFqyEMUC9MdpV?O~SQcWQsCf=u(#l8psl<$b0aNi~_Ck@^<Qj51zj?$jV}XE7ADQddTMqv>=C$aX${GnpBEIxE0gSDg)w+KC^veJ;mu&Zpy(rh4M3Jm<#%`bB1Xh(MIT7iz<hn=suNADU&AGv!D0uqakdt%g1nRvSWb$h|1Feon$btPXaM8{j}`B>LcwRNu;aso+~hN!d^hq43<QLPT+FlLEHgFTfd{bAfU(_hIV}*((iAU4a&TpBUDWlO(;0Yhr+_h}Jd@h1edjg8>s5Km$-Y@unuHR;n>C7*a4VYhouW&@yR50WseQB+Cw(J{t(Mg}vlnG7Rn`$R@JZYs60};3Gw2?JnfjJ6%bye!oFk)R7b>t84p4l9KqlTguK>vb!;3<LY1I;Xj?>FJBJ-YT3i<KVnD@;hV~tbViB=kD928SQyy9I{Ny>b?H3`T6wp4oH&w4xfX14U;OFM>YOtO<1K=XiItTyT^~@x4OiSWcIkTf7Xuz__=DhOg0Qb%T<cD++3Zl$fSM6&<2_FH!|=Tz|6ml-pB|Ye<zL_DD=ilGWx#_X!2#vFBy(*{cej3c1BD#H7deVJCcy1#URf5)1m*m++C>5V`VydK_pq0Xbn)Wi63!RH2%I1*jB7AIPlAOR&;&=?aY;$%l59+h1i`em+`+acNFh~%Cn@bpSSklAr0#^L6&sa-Q!i9Ohx}52lq2$z9>Xbkg%v&Oxu`lQvwdkC`Jm&{oC<zeXuf1PtZimURY6zdTp5$RgPLuW<?`pdU~xQ)nY35CXqjaw;bt%D^Dqr`!|m3?arq`&4ywu01$V(O)R~+WIa<_8FeN?i?`_;YnS=;la63|%P(D}J3TVM{0G4pe3AdmyqK+6V>J#xoIAGmIOJ?WHod)bRUd|{d<p!IGNBJ-poW)xSq%V6ld=|s?pfPibdiSdh1x3`;Yav+X8nLxSoJLZUSH&fY;2pMdd@o6_(jAm7S8E_i#UAGR8YEp^7btMM5YcrZoq5XR8t%1DqwA-%65$thvQAZh%ZVZ$tV}bqFqxRR{Pq^Fk_=c>a<_fZQgnkL^#ZLHmGL1g)@#rtf$+rb{>XQ>H!FvMWwuB3{p!nWOv`sXPWT8>uHST(M6iPKS6}6}&mdM?dI`E^e3v81@3PMgphqPJB2|~37LB769NdNCbj!|4yOu0ms6l082MnC-wvcaC+83Qluu#yDr9HgmM3tuonC<mvr!0yYqnJbyO3dmYnOHlemF8M9OIO11!JV{ZTbJi@HvRkLc+q_HrSaN>+z2hQ$j~VI`t`NC0zd*HjA=lW5`Oi%#GFd$1wGw+siFlR&F(c+-mo#OY(I#om18ho5(Ad7kAm;nLL~bVT?N9Mb}i&H#gVs|mKyrXjbPtqu>v|t4)>yC50i=Mz-b%VQMHPcd&t6;vTfry%bQSm{Iet(Lz1x^uy>qCcx7}Kc!8ICj_>^f5uw#Ld1cRBpF4rx)h}w-6pWSiEs~+7V{v<sjy5#?<VjKZvvhdn?1fIA48Y13tQ*`ZKXc)M+y?5WeqN`&OBs{1**5hADt&;Fu0g+I3VSyBadx(t*o*1(9DWg7Nhnw%gsa#v|Mu-4t`6VcTf^)A+rkPQBD%c=czb&TF{SvNUCbBb^Cz;(rd;KQ?evrB@nSlA8pFf|3`~<l*E>WsTZLFeEB4g-1@8dwytVPlabXq8mxU{vBD*oM<Yo8scAbh+^(_<POD77oBl|Q>s|+(`M5(FeAthn8S2#ZlOo_JayAk`Ea%lGC>cw@_-c649>bfD#iW}BWV(U9I*Y|3nuZVT+K-kbjSXRRWv|3V;a+6R27HExioQR`i;_>+zjU|n({6w2@s^~t-{ss6dRQgr$%JT>UirEpxs)$?##5^Sn9rDH=X<tc?P1Psn%6t;dLeX^HvV>5l<@`V@sS3G09Rbv#yN(^;y^Dr>3qS(y%QsIrLwE+QKmLs3_jZo*YmQD7)2AGwC?breBAv_uO`xe!Hg~kjh_c7d@{Zk}R7*gOx*$5+P^&cW9G?o)#mfWYB2oiHQx8KTrVyRvR?tCuDQSKi0FA@i)1<I<b)k(~a~f(3n~FbYdOCdRd)HKD+wx{kzAbH1VLDNmcn=wyVxMGxFsS~XcvshOD)v;$!f5N9wIW6z3tWYrd&Z3LAm5#fr~TIUSf*_oWoZ`eIl`>&wmRvtkF2CbZpKC|>J{6XRW0R<uIkl}FX@HVw)E__TDMf7_Oue8Sd@y3+RU2|7EEhy@~ROfRhxa4c0fuDC-gPpCtbuEu>TGGehUJ>dkXkw3jYS6H@oJJW`_x^OF;S_4D-QgFQQ>sseJx*c&=&nnb52_qi#4xG|zxwZL;eLJ}GLosZ<(SpZV<6iDAL^B|xAqrM`@)Jp;;twJ0eCcf(0d3yr)BMt0!e1e>+mw@y)<dXPVSj>0uRihfe<s*!1jB%($yCj<SsyPOb4b#MamM+$94+gUc=K8J~FJAf5~)!Io~vE4>ZLO#-BF~5(!l#{uzv!0mh#<EDv^y`86(ZP%=Nj8{r(5o>fsZh4&dn_*onaDxyv_Ft>LE08xiH?}K6DDk0X>8%u<Dw8lT*nGpE?&#sB21!f<JfL?&5{|<4q@GmZSMQPwOcTBV;t@fQ<Xiud;?9lpzAkfxjhAWx$#fe$FehOdwZl<4sd)qsW!;cAfr)Sem+o^sPQfe)eKpc*%*S28WheH%1Y$2G#%tW7}=%SU%+T3A?O@;J~I;s-FTmj2d)pfB)Bd7uNetTRAA8GB>K+dfF<EBb~$r5+<ga13=p=&pPuwpI5i(LkcNHnUo+rSdx=^-8%5>=c0dOW)zeX|Q45C(-Ht{JB$Z>*mS*gJVi`uUvFGB}UJjLhbqkX&7k0F|qxWBEy|Bg', 'ce_install_options': 'z:c-qZfZFA$ek^b&qfm5oo(wwRBW;e-|Q%;>m){J!{ONu0CGMU<<X%UjRrbvdQ?9p!azh8F)e3L+mr0Kbv54#o#0^LtH8jVH+Xti2HCkPGO=00=1&~hENG~l<pW`<+3aKqWkHr4@qaKjDbPU!EM=UPq}uwY~OynA+k|KPe|5c-DK_4fDo^xgfvC8~u-O#TV4mheAzx!O6)%X`B#b@@i8ChoB=P4l_u23F|$NnM)e`R>nr8Nw6zV9$U`q%1`a{5C@7K05)v*>=xbt=8GfcehN}SG#cMb6scF)^q(3Ds|k@Kwg8h=#jtn3_sw}Z#NJhn}EgAHiCc$(bw@KQNlCAjcq+dZ>R9{>}E1w=)>zdyJGD#2LD>{!OrBZbNS0P`Pb;j+IJu0zxmd3tfZJ{*=`v9bUp6im+|YJAGm(>%Wy(#?Hf;4xKG!tJ!C5oKRbfN-e}mH50K1XWhLu<>+-O!-_C~P`C@k0UkoQ>eKH<>)*}WlS-A6T{sp9e&br<1PsnkqUDmQ3lS8v6h$?y%k<mHpPj07^@nF2r$GzJ@3a%~Rg8U=8;g@IF#*!zD8Q#WP#RWXq*@uQ@$H*8@d}}z-Piwi=41c+?LQo;%zIS~MtYjo)^1xa<TJUJuc92K_Fy>ki?o7*#k@mx-Z>&Ns*g=hP(T(8-+R_D;bYnt(b|18WW81L|o*iy#P}p&}4aK+HxUqnPM7j2`*90x`^9?q}owem~Z5MDq$i7*+@RiA*xDCkC%g)(tf2z+1v%e2!2YQH9%Br#;AH2x|j%@L-;h&Sjp!(Ek=(={GZI>Q3+aC>uf_xl&##W(+{KB1phi$1~roY$yUCi2^$GrR;xQW14IwG{@X7ps``b5odz}jH;VW5wOpn-X<fN6og-Q|w)U?+71U{iR|jg+Sg4Ecr*K*M8E^?cBu4X9eERo6wA*7bG^3Us<4Ea;EC?YBbrkvsnedHFp2w+E)++4aqTKXL%`__N`M@nkmWLr3eJ{da6U+Jfk-g}>vSGkV0NC7zHOz7#~aS`&xICfRqNyI>EYC9s4RnL4(Z+>RJL`3nQ7g?skA;lesXVJrhO(Ok#gchMqZoly1?%&1R4OujO9c6iC$2Q;vv0Cd`<gpHaNB)>P@_L5)Rc~TmIPV`ofYlFv<0y6gnpMm~|2cH;A0wsD#vJ`KY8`oO$qUx|Y{mHO*JYo~xja`RJ8c|F1Q#8q93euLgr6a(XFh;sIJb!Q4fv9`S{WVuU4~-|oKd1=DU+3T%U#)=N)I$&$)1hSh&6~$(7`B3lrw-Hps!}1)(Vg#P-^3qx82cRy_Z|=_I>Hxts^Np5L`$gjfE0}PZEC=_g78bGuAgKx?lX|0cnxHK`ANvZ^_gRAIXDFD!1RkcBH6<ySgs4M09v7TOT%$PZ*}5Q*jm@{aAax65Ak1?&CDyQ`&X-0!c_NHZ0I*>BGUh4$Dj^+{1%n^s)ce@d@6d(RqJj#QoP0f12oKe$X2KjEOeP^1*lz7qtIWOAgs$Y?b!-9?k?2C6ZTd<lE1r(CP<gB+N;*#$F1{@iqjwjf@DekSNyF)M0CL`(f9NaaLH*}^tCHe_u~@j{+7^KL}04xNjme1q&{>7J_dle3l#-Khbk|CgDMgg?4)}a>LYcShn;1cy0q7#%LtQ_QA}Z6ViP}j;^4>P(5|hFrRA)pE8b<-f}VhFjc~akvu?%yIwHXwm%-?~ves+`gHvqe3%g^?0~wOD!w%94!0lO5_miIZ0SHmwX!UlX3zUH@ZvOUGctFC1IQT$x7qDRm&y${V@Pax?>w^{E>>gM`2RiuNe@n)J_3Xf9{hQuot`Ei^hU0-g8%!tj;bJoTd?+>;h_2eLoWe&+7Y$n~l7)hOM=Ji^!Dm9XzIy@LsTxx>of6Y3Pd;12avBo_FtozH63y%soV=U$#{HWT;ERHlfR_dX?8Sp`IOtJ#4!H*V(28Ex5L$T#>xc>Zcwo6so~Uf<M$HIo#%*qZVY}%5*!>LuZf~!zyJH5!ufcx2&^G)l!<mN_s#t_M!yG1hC4?wT)|6t5hf<94t?nHua0yv9!hanZ%XwYp?kIfNYC^vAU@`$y1JUFq!^)9GUoc-ne(+;F9*hd)r=%+pVa%>lglaIPyAIzAG+0X#-0D=8^C<`_iO}I8OyeHA?rLQpk6@7u6;4gAFBl7Oq!u7(D9#&bR9_lP_%G0|X&6@09(ImtD@TjT`}ZUGe+l`@k_GZr5S>Uj20|%aHB2Xc#FT${>{&~Zqw{7tc`|<)YPD2CRGZhUl|356g4NVvA^>HgG4_k)srYz5o80Q}?#9=nG8&L7UDHaZV9ikkETJnAlC#{a)<1{S>PEae9<^k<H1uyG-s#{rVg={Hi_skXjF7{qAzl4r-uk_WGdB2&F(qy?BVhCSNbe733;q4DloG_%)Kr0`QLF%Y2*%<E)~k#EweYH?BrrA8*BhPUemQz_Y|T!O3pvi4VY2mx89SKWQHunC33CYBHO!!!W%|R7-n(1eTwO4nhz1PYSTM~c)IxrEVsy}=8L`5ar_43XwR3&3CfKPYwa9-DmadoEt#P(p!xvMD>^RKS`n2Ib&&(yTy-UVvroVD+6W7}?PHW-Zez`$Q*OtU}x~z3vrCb8L6yJy{&cz}euG9JM4p3gBPm4=+mrRzYB{Xcjo2|2RQbFeZ$#hWPIh5!tO@>M`iDM`!N8eCLiM5cW8V=%1#qeUxYw0aAwzYoYuWo5}4x7lfn6U!mO8(mu_|zD8bX+Z>q|mk`B2RshBY4NvbGWPGIVzm+a<-@@!?mQi#U<1bSaEfQt$E3OLMhB!_X&7%82@SoA%+kmU6k}-FF-mN^*z<_c{}_t>n#TQVxr&82eYg1OAI0h-_)IINUXHb)dW^b<taw=WmAu65$A+%<xWc~!e2|HL~Pj%>?Y@?>fplAu|mtRp(nhhR#_i|yYGCQU{8J5+yQ65XYY0a7|bAG*YgpxjXm}!>Q!J~afMYCK)V}`u5~D1O1<LJbrp+<*9bBOKP_O3eyKx;Ir#qHYSuf#A7{HIfRD6|1Yj*G$)%pMnV`qM^{@*IVwUJ*<FZM`sHIxvu2T&%%Ty`P^>DtJ4d2}@%Ec$s#cR%evM4CErU0lC9!gcNYsnHk6#dBxtOv_Z(u0nq8T!WZF;17L;uNcAyt2M?jL-0|OM7R6)6`zNPO#g8s%~AApC3%%Cgb_tEe<`MGV@wly2wS9jpfg6;{xibt@`^a2B8(Pe#B6E85Br~;qNF53WC%!N?hmoJxkiH?l!+na+Ouo-w~cccbjCl9mmcwm7-4Yd{lDEcH=(dARYSL2$NylSaU}V;xUyXt0S2vTmmQDqqIYE{1tPzt?|gk5IUgcQ8MSAZ*2{jhM2wu=DN#dw!<ZR0QA|;JI7KEAYk*5i|Q3sV~dg1Pqpw}zycn!w!^s@fN#6!fyfMU+)xBk$n)i$%G1Kz$@L3ng+j#2&XxvQSExd2<v{2HE*%hL)m6MXX*VU>m&>tsw<FrNz<KV-;Cj`2o_ds*Gjf^7AW2{kwhOofRv4%Tz*PF_T%V45{lV>EyeKh3s6VW)ylK?56l$l{IS=BL<wlGt&=I=Z`k{^{fURV}H*OFfrdl2<P`jhj9!yTDX0=;=+oBE%T_ME0m#s$~sEw<+h8A$ozzL$+>9PUkLR!v>`%2a^gSmtTVX-2837&G5g@DP?4f#&#REVs$96gB=uPduZ!^qW85vsAlkXGKr6<VQgfUPo0(HC0<o-E&WunWpi578r}R5f%y9KRpT2#EO$!snT|S&Ewc&>0odi<IXzqh}33TSIN4Ii`;3Z9(1$1*2wTBb0AJ$B3Gxth#`fEO2Bdn#eDvHE3z};0F&%=*@I8TlC(I1}9bL#5fcYSEw&Ba4LOC#vMWqW((4Q*BE%};#ET#aA!%^=7ytZ_GvT{2+Ipf5LX|dVYwV>vbC}0+8g1qZ4Gkz1UV{mIU4lF`iI%%qdxyQ9F69s;$DXz)eV0kR2pr^iSSaY3L%Qc)UdvOQpc;nTtmNnz6PfRY^-PRpuwQQ;cAq#*ee=jecTd8y!L6U7?Tu8iy9H8$;VYktl8khaK3;+YdX4v2aOF|hjitST_>RZCd)sKfUQ=mH<_IhC)G{4L+RDrW|8`B*bJK0D9#A1jw~FW#q8Et`fd=&dQ{zuHq6aSD4Hl($z>)IRDp9jM#Y=;s;3Y&#djrBB4umrLRUAr+;iBF8OaHqQ!C7f7o9v~`6!hc$<PEzRgK1Yg1H!z(=sKKVL4CS4~vXNij;giL9j)IzPX90g=8h|zzTyd?c9{3t$rdi9NTSVg=K!zd%uulC<~3XO5v%D978Llf~!8Ox#S`?wF)XvB#D<mv4oYV4NDEVd*Eh7yWShL3ZvZo4iSw^beSOq!zdd@L!3PgUugJ3i&v|wS&C_|{}E<47@HW+7roJ_5&uF>Tb?dJVI2$W1sH#;B$FmkucTeurPuX#58xYY8chz!$z>HS(bi)Aubl;eVQ}fTKV<>;pK=06pN5MY9m<r@r>JP%c@OO<q)q8cU7;<6V$XVW^PHmvy=d#DijK^pUbOS_n4&UsrxyyNvYN?CU)yI*=%=71t$9cd$6f8}4B+J0gEGEqs&vg5FW{lYc&KxhmY%LgEKZLG&o(DIlRd?u^1$|D2rKKx)_CHMPG>@#nA_AbM>(1z?JB#)#@PZJNA1to`rh9MV|_81jOL|HQS!;lOcIi)5k7^cDS`2uhhkoW=8N>DXz|}MaE-IE%#<{5{>}+4^}gH`YqaWJ#-tp4@`8o(L{*9w%~J>#ubD>>vX<#CAGu#6(pwj{YJRfsVyY4tCzbv;AAy@j?Xlg{Ih*cbD0a@-m{MG#6R_mTF_Gg&gjIEsVeT+3WkF6&q!SW~JmHrbkGkG(GjP__7|-WEx<G*y7AzIzO{eQvl4-idOWfq*p3}yEKRm}NrAKQY35BumpZ*R8X&b-`=z}t|t=V8U_}krZK3oi5u!?j{Na56~0NYCWa9CUZY7_~F5_?>qc7TZDERk{z!}SVMsyO!#H#ERmt39Qz>x%t@jc@Ph(-B(K<0$id+FRV<W|vP;9Uh+}qFRC~4GF4h(!jV6-+$Jz-lo<QQq<&!2qlmT48Mhidm*ef6z9Qmbkp)1+n}lr4sNV1gI0h?*WasSV8dJedN_+xM0R*6B1JlEBV4)uHX^B1yin9t_XH5j(FhTB9={T=c)mr=Rt^$22u}?appEXYuLRd}SEk%pU&wF2*S{GM!)3N0%d$-$wNsDa8UnzB`(7XaJ2WWRR52&G)v6@&QPHM>uS#hp$Vr$mIsB?`A94V{P~mMk;Y-wgX?S=v-L3Vm%PufNvU6-}3uC_tefr4~8I|xDQ*TAqZE4lN?fpZ)eODlaW74Z@e+~L8iG`aMC1lywGItZn()IS55m;t(x%#O(Dfc>HNC;*T;aRF8;RsW#S7325l^a~N2Mz|8%d~4u?4}g!wx;3t8u3wPhsnpmV5$$UhlROXNtL<7Rl10B#KHo)s*XyYwSXYkw@!<OMTM(7)2}3rN}7mi^gA!;Vg)&x_=l<%LcL~+`vkUzvuC17JbrrXQ4TG(ebmoNY-#NEKi*AAwJMo|l=DNBXo7dO14Jcs1v;@4G_G!KDne07ptwVA<GQ#qPN(YX>z(17O=b(LP0J@sCe4dx88wUhDqP&w&jd-rqZcJKQKD+_M;t8t;jTBkZfdHOrYC={Q~+meTT(@I;HUX1QzIx>(kI;Z07I2ng4Lf5P%o(2b<Di5&<~9`6m!uA_6cm0(qPkT!L%Er{k`_5i;Ipji*eHbsDJ7W7pO6l@pYL6ilc9u_A;7hs$ym)YKPEH667{dhCskYGgkitsUL9*4%ODOZA+>TYhP&8j+$5M;ey%QGQ!K0Z(48-aZ&9cL=oE!z#lbt_NyOZ60KIDKAMJQ??rG~1OEfa*f3n9@FUYgZz9SnoAAYChG*j346g4+gT{<_hNc2DPX1pGs^4bwM>9abM45CWcZcG|50~HnvFhQe>Nz1X7qPV@<A%(!o14qqTV>!UqZxW{QCXYdo5lkp4X{y1R<cFibzr~^3ep;z%%K-d8t9SQa(PK)JHR7B1itda!^6e|%d^4z*<fDd1hvfPuYZo(t8iJXKhm8&#s1Xye`v;`5~f6$9#CJv2gfqmwpxvQqfrI-DO0|2*Xf1i*O5-%{U(iMYpLC(0k*_G$cE)j5_mIG$bH;Zaf`|JrZ}&j_7569on9jf27f_iT+*#fV6nD%k`mqFRC1p{2|2tHfpx?a->uW#=ASa$YUUj9TfUuATMXNxb32p?8-v?v4|jj-x8)8N&VJDJ&{dD>m&sza%gx7bTo%|Cu~y90`@7Mok}U9p*ONsRs$V9HrEB9td%=!~rX`ZJSj=31G8zr~B~PDHefE0dslh@uDG3h){5w1YNGBgeH;sMX`2Xid)@PvpD0-YYIf4WXHWC%;8#VAWA{tBw`gQN~ywn!SgKrvNt!a*%N}}6Y-PA!bufAov7d%E>a$~uP54FL|>BM<-1?Q`z$jmuZC6AHU&x}3ISXHq+asL6Yh{;_|1Mg#N*bN<1-1^tf;^8?Hl~T%+AmC^jGg&jDPjI;?qJ*{NH-{@nu@wI$j#?C7DupO3t-sKvs^Dn*MMP)e){D4M)y|xcWmP2r%kBCNCo8J+!Jwg?Fa4?U1c!pjjFK`bYD08@3+yl#cMKTzGuSI-9tD0^>U=&Z_kzns1THz}@*QJ#oJ1&CAnnBipKGjjHVau*%`k$cWxcw+evemcvfjKu9I~~&_crQ{(D=U8*%ef>?k)+*vQp?OI9}iCSA(aLh*4>5W8W=E25oiIx2kEmht^kieldSX6HE4zjC3MTACJYOb6RY9q3G5Ecg0zEm6oza0Jqd9?KRL+c__uTPOpDHa-Z5sl0c*OqYL}w&4OzylpzFWg*n&>?aKl0rR|hQ?g^{Y3pU|2cShHMMqoC12rSbw9J~b?x`2hxeB=2o`%f^bkJelE=(x`|H`kmIaq=XX?JhLLLAGKY**7dZVC~=i>4!gd3Lrkd4Kl*`+mLfw5)|LXuoGs!_1644e|GglGs~Qr83~?U?%DX~%D{8W;|WQmYCl}m=>0EgqC{?{Z8+T^w3d&1Jb$I&49i;k4b@=-%lB~w9KOTL?U4kL%HTSj$*UhFEnPNQtuQ49V~N;@=^jWt&@-SLCAux;!Cf|<Z&k!p8O!lXWLA{PhA$r#;pErI<e_88ka`;?hb(S6N>iZ7$i#`*JP5iE`yW5+{hLAmBVH_ibx~^JAp21@mq#J$9IQ&&u-D_hq`>Le7SC|_>q~m#(V7=&^fO(Hi|yjNO1Ry9J!ijg+qQnDIhov(!4}-#T8?2Ktc*=Zy|FmrX4)GMt}dc$fK{WlY9ChS^V;&ygRYd|zdaZw6#~g9awqCeZS#(#Kmdq!Y%|*9B~H^lXMqO;w1z(BIZoFA25}}~xx-Bm7{uh%j^1M@JSF8kJdUTW@(5tu`xcXpzXaj<7bfX-Di6g?Ky)a4lDFyab$^F<d1go3OczhxUK8(~gz+faA>)uc^-N~WabeV<89*{KbVO7Mn$obT&UtkELfp1$DtI*gOK#&3KM!VrsU3qSX!}ly#2&XsRzu<1rF?v_(_0Tl;y%nGsW}54JL!lh_(~>pYisM#<(D)pr)JKg>F6+7Zx<#Q(aEv+q+yU=K)M>fp98nD7EM5(|7SiKGt*t}(3@eD2VsKA%mO4Tk3o@bH3~=(EozRfmA<6?gl1K~$9P$lm@%hsg-<5gh7D6|b1!a=ms`=~HN_cRtd$m%5Tlc!t5J+zLbn>j6-H>P!Z#Bq@<*E&`U5Sse}Typc^K|>h&C*A*#a+tlly1HO$O1y{#isNK{1#SfsNwWFatU2>CojLy6rA0_+JU)Pnb=SZ3ZyF(3#Ak@VFn)@r-Y})PUSPlGRQ@fhH+P6!d_yMzO6+xf(=JZ}%DZ4&pjbBM?G;;K_?v7Ybi=)gZd)FgpBS0VjQ{Nm^nsvlM;{C@XPL(Cu|ur!Fi6P|GWuf*w(mrI8%yP4;3B@P@=OfWj}7MhUMFQT2aK)})DInxHIe6LP3;Q~*tIrxt)CuHh5=cB+CN<r8BK8okY2yONw0g2ys~mkPGbaplGlu_GV@xg#zP)Fdrw*C#_`qtL#b2Q{!nG2QCcm1no76ZSGmdg-;Dc*hzYyYIpnfHAjF1dgd(?hai#j~)@t+d&*3SbumhT1o~|0P;k7DFBJS;NtL#i{oo84i@E7d(Y}JRRZFy`c{URDi9~$r|F{U6F9=WfWXPe6R1Oha;Rt3Ua9j(sJGuFxVMl}oHCRWzzbQ<aW+iwn5}Rh?=Vhc1twqn2JKtTh6u7@foRa=#-kQhMx-)P<0X^zAengW-ZIQVe|S9@FNTZH`gAfH_CFtpfadv;A0pe)W1^D@eL{6hv{ry`38JGbsAA0ND$!1g88xoL)W~R#P6yifJkTk~t1l@cQOb7XB0}svQzbG`ymXzF<!>nmhGB(K!2e$8iER2F4-E@)5GTdJs}AXYjLD}lC`(_4TaF@W@hv(~yB;x?;V0i~E=PD2HdisAMmY(3d6?2;WoEKTOs9nYPAvx=c?vw>a?@oTqX}K_ocY#z6H-sJ`6^F=lbF?XG9N~%hdDZ&#HUiECu*F;qvRb`L;?PR1SC2g1)q|D(*Yx_EvkxO$ufkMb-Jw+;QH=!+E{;oah_iMQsOD^vSs)w*(^cDTWDO+MlrGWkJ^t=*#(8gIwxVBO+Fo3W<kLrq>|tqi0aXH0;7O#*G?UkaT1~=G)RQB6Dr8OEb)N0Hp%HNiRmwrmXk2ehyNUuf=SYxr%74*Vv+<E8h#wG?=O7zmi>6K%tHt-YJczzXSu=C%vRRdOth}uO1Z;tiD;!8kb;eTYtV2}DT^u<10!A~Xf4@v7Q~kOGVO7{%~P^>v);IWgQvW`AO2&Y9{+Q2dNDz{xM7gbMbn^*x_K#=DTURH+uR8F+qj~LNXOU$h5Reudh$}K=}c12e$Q-FI*$Fq+>2$cyb)wNo7_&&(n$cTA(uy9RnjDYKhb}Ej(e?Gxbtk@M$PS<^?QrnX!7AwJp3Z35aObWbJp#4e_~fmTtvMz;FY^>ch25@);|tD!;4>`k}k;P68iy375@*jIa%#*XG_}%0;bPt8$E3Ro~%}F!(V%bAMkFEe8J8ok=JUq?(dIw-QVBGp||_{+*1s$F7EHUP{Em8(_uQ$Yumcs4!FHKXVjd3E~M+xte+qcgamMVAowiK`f3dBqNE4^1w1su&~K-{!wS1-FU}dx$2xIY7Y`YxyT`s19Jhdgwk}#{NTgw!(aG>4Q?xDUykrSN{+dF!Q^~*^RH4uZ$bsMv)Behk;uyf5Dd%__!{^Bjo>X}k0HkjLQVY=p?<Is<3=bZF?C$Sn@eGu<Xpgbq;b5?#Uls_%=Syxq$#WC{ov2AbjK171J>XRE(?v$NyKo1U?{&JuH-K;Pj;Ed176=||Pa*|t#iXXOD?l%Oy8LBkZ3%Dcz#*;;Mb7b?PIht21(W0K_+iBa4-*7*)0w+DwMW_%H;`h}kOE5<BE`MVD{GxvxQg#{hR25|2S#QL1)DsL%$8x&k_E-0NWS>QT_rhLqS7u5n0B;OmQN&}yGfB1usz}4<5yFl<vdG*Y<fhI#dM4&6LBhRBg%tQR{Z0Iw&7o++C0lSQCXDfnioIGUX|7x&xef4ciGSp*QA2-n!fRj={|crc$^t*vG{zt*$p7%+m@3byU8q~am<yQ%=_%WSn_32D_NEC_L^ABO6f*nf@zcs=<P`xR)%Hod@dKn1e+o}49v3jK}PWOGYwhOMe4TmLOew57MIp!Qb#c+BJd}RYBX1j%~P~I03-X`t>Hi7B>}AxjhirUisrN@o0g5?@`G!eoHFET%L^q-JNy}%DQ=X`hZ3g^6*u@1uVj|T62-}-%vj;@9PE}$OsXqx3TdJh-sqgJqUI)1VG;U^mS9pnRfgU>H0m6fv4X({3SF{{PjE2er0r*7D<7Ys#^4fIUxr^`fPpdg0i}*Z->)q+eJ%1B<S5!gF60yZ^S49uELbPgpW;4in?;*nTB58NWmARYvfMtdR7RpsS11cA%Sp>d1reaa7LU$2I@$Jt3#BaX;Qy%f#Yqw=vT{tLoMx-ZkuT}{RN<;{1pKnvCz3YQ7D5kQUtL_wm;)RRWmFFiXNUF3L&wx#%9k;Z@^@TT)nDJleE|HkH=?Fax__iy3JSwV-pqgGdNYN?1O9t+Sg|72Csl;HTD83jWL%<7naa62%V<n4Z&&~Cd874Aas=>#HU4C|JG|3Ax~+$aa9t+fhzuw#(1`iMNspZjCiui?2Y-s)bYV=Htb;{2JkrJk@WVx&_xI;atSjS~g=yeE3>>(oPTqXvqOV-&372sjptta6%BhxS$8sXvb@3$C$*GF&&NGdWx5e9TW?B>^el+>)Q5DeGTF#Kf6R_rbrbO$U`f?}T2{Q$<-4F?0ZeY5J^cIvmqMANZ5-n%FRQl|H0Rt9+pa', 'ce_install_config': 'z:c-rkfYjfi`a^LkUxXgzo_he<JQk6>SqEvhy@2)Q%douRy<;v@#X$i8prbrb@*`spw-_s8O1PD-;=T*B`nW|k&cr+S~Mt7sT0fk|Bnr=iTW<gfeO`7MT3Z`W-&+f*-JWub2fhZn^!Kx~M6Vv7(FQ;j)zYc?SEvjKK6Z3SPH>1IiSuW}ztweBn{`NG8Zf=@#ndjN<%}qQC4ufS@*I98F%%NQ{U8KbwG%w0#0fksk<+*qe`5;}b@(h6m_hJ*2MZO6h7orH7McQza?`!zmG=Okc1NKk@FjJUAc^6dWBaZ&z=7v!m+}yl_&l>NWo746y&k7K{xv9h|Pp1Ov=4A!nkto%A+GJ%>kCx>OYqEM!i8+9s1@o$027pVoVbpI0bQ6qYeV?sH!O`i-0U-~wAS_dEi8RXY3TQnWJZ8-T${*9JKspS<FdPu%B$=<9btRG{$d;?JYJ#)?YNdqEKo<R0mxcOV>e6~sGmIHfWSXaS4YZVXx@ZWvh<wHkS820=l~Rq~!Ph}kZN`HD{!xo+T{PKJj3lQd<%$qdJtAs}|Nip#<iC#pKGffj4lfT+&wnxsPEV5avr}qzVHBUgeRqC#e0G_f9lkv_Dt<n{xJ(XDPYy4f(vvqv$=l=iKOHBhCs1xfzBoR5e|%|Ub;8p)r&(}u>`oThCqdeH<~dEL3z5vSss+k>$1X#9+a<ZUOQ)N}*H~8d_5qxm&X_A;M?g}1%<2XhsIBO<jR)f6RIHldgeG!aRb@2}f`1CcM=@PDil1>GLC-sJ@H)6H%LaBpx(dYd7Fbo2XDX6DHb98YW+ldw!T+Jy0_N@Eh~6px;W&ikLU2UG5`#p)r1@IV$CzaSh^Iq23n|D+DuM6|SZL2sl1`PdRQz-cEt~RQ6eE;xG;1*j5tkKNlO$0s^7$~pUSnuYN~KA&oW8`t!G8p2Wg*5b;?R7At%C`5YAe<&QAP1c1D=OZ*kBtxF~n^c5B^h&Ksn*}qAv3XG2;OqaLV;Km}S%EijXO9QBhn|ZC$Rbsa*~K<2otBp)v<jW92m<NK!VES~8iZ)26I86KoM{LNsMkFUm)v1I^bNyq!Ghl1XrNtxHf_q0R#ZBX?EXTJ;#g>WE?%Srz#2$tj^_hCbmKp^o6w(BFnA1+5a)Lb$|)|A+~ACHr2-J-wNd(49I-y6RqTr>#{I>u;3+Em;Ilh;j|!@Xs&^)nbIa8jPAMjJE?MJ8fpU%WzLe;v=x|G;7AB0fYY~z5`<8A2Norsw}!|Z#Sdm!`{3G**s7{aXa8vv3Xgd|IQpf)?Il-f6o$3k1C^0Alr@ZL=%NaKOdf7B*$kzotzyfN9Sihp8S;jeE#-01geDb2vE*eQA<A<MnSUK#>A|wM@XO%V3-!OhqS6YMM%m>!HMHI_~#&G%8t+q<UKDTwsI|U+u^!M)67~LS;i~VA+m|7Y)61cU}cu|fhg{>LKyJL<om+V38pay3)e3?#sR?$4U*x;<KfypNZW5L<pvGIA2mN_H7W06D%%c&X1&Tq?C>P*8)_1pNKy$83Wo%+!HZ~CPS;COG`uy2q;j&4B))+=f$Mh2G=$-iw$Sg1w>*kB6hb^ON;x&$C~L&BjttC;bcy=`#6F|29X&zUZHV*cl0f7&s-!A{3Tqd*bU~zIds85`qxA|@h=}y`Wpf-nZb9NeZs#j(g|lNa8g#{4CTk_qS%Rz-A>$Yf(?ddOiOAy?!%QDx4BDUs?RL|MI?{p#szDH>Ra4{nBf1TL{V3+Ye!RVf|K_2|3IqrKfAue8);RiDKwreihU-T&ftof7*UkLk-$EWqnw%es4C~%d3$iAHv<?KBpvFiUER1P<ghyI_ot*swrrsM6VYsv~tL+%A4`3`lg<*RaySz+iVAxI+Wky&~M~JkApQ^@l>$gA>768S$!ElVJ!*QQBoXJ!SnAr*rv&~|o1cWlJz{=013gdyvPE!o3)Wv9;)^NTBOGfh$x64rVzDC^w;06BOh#LQZWZF6+<+74IZ})$N9p)))82nI_)PFwr0QeCbnG;03d3w|Op*uGcY`kGcqtUe`YpD)4Sk<UGlBB@`L`u#c6f&sPA*>-v5TkJ{2VIEieNu}lKt+in?bpt}ZHWs|(4_$b@PQ~`;TB9lOx6HwnTFjtoBgm^A)3dsx`!1>Zr8;OR@~bo7wH^U5qga(IgJs}^>uu8@cLT8Y|lWWTBOx<5n;C&v2v?WVD8DA+}UJJmcxo_r2uO$0%LF7IdTP-`f>=_QDtN;X2p!?f{bjC!Yk3SP3$#uT5<d-8}CWlt=lm6;+7T7UZ^4AJEB2W1B5Q(pNXT1r(`WKV(!7LljhfB3TG%_?XsBFVE{%Rq4qlXcPSh2!@s_I_0_RjlqFzww@#}W<Fqu;dDTTHdG(c0l7j?a0lLG3CjXFx1gU~T5kZ(z(bXi9T~Gpky@gS1P3X{4Sjxh?!O-M-!C8Xs&N$waNQljJQD##S?nxcoYAAt5+^ue>!JUf0sEohyn$u<k^LwAkkSjq64v?gg(F6@-IbBq4_*E;nufZQ^kAu>&-3(WztB%g7*v_yhhC!#mgYC5iQqoE-9gs^o{;XzX>vxYaw)?<_WRqlF+!y5|+Co=^i-{CZ6(u<qxE$l)D}jw2$Ho_ACbnq^HE9KY25i#QXg?-sRvJf<VerFHI>My6<MDiT&MRz*DXoqTuE(Y=Oxr)Jc_{ZNDvyGebx#Hv_o_F`JS*;_&tz%Ce3mDJ^NX*05>O{uV6o1rkI`V05Nh?2ms~v3QbcP`5mC1MZW6rybR;F*SRc$0ukImV)|Oy<j(4x{t}{Fxq@DA-Vdgs4u=JldSz#DzjsealW88&^zELy4K+@l~#8Lk9$1C(ej;48*VDzrTREpP?M|B>`P+kBXbhs}ddzW-K?-X;ldS`+j+=)bhR=Mk+AQx}laRTnfNC~h{LWqrYJU$!tx?I5?DzmBEiJG#3prJt%8E6e(uv_0BzdJpIuRp#&f1CVxa(e7LTePtdiVOqyg=kBJ;~@M%))O1H`2C&nokPG_dKzwt^h_aZdTq2>d17f=ve=OS6rQg4T_I;x{><_1;E5q`)rg?j%SSPLZqaC4691wamPA+5+VTugOGC)B!xG(yT~Ys!C*3=u7bh)!L#@XQy+n~HrsWLgK2dHhOFI~2cVw>FDw0ZM=<$OMdF;PloSzw`@i+85DKdOX-_!qVtv|fhQlgPV4!;-G^&+hPxcUpQ0afHG6+#45*B4MX7A2L=IsG!qCiE?nt96!XbuX$U#}u^M6CK+_y}WEYS7nK!!3wfb#d5mBAO=?Nh`C{;<N%t6N_fF%pHgG0gjl;;--60qghU_oedD6@yvI-2Agz;CS!W-kSgk)0xdwq%?SYVLdO%#Nuu`QvP?O0!qr0q09zYk|W_i|Z7|Rf}R=%FW;+wc?pf1AfgWdyOZg?OwhGgtgBF%L^lr5v6UvEnQ&uVV3UiRwX-cc#ypkYzab>`?gS<Z2Tes#+p3Jap$Uc&LmBGKoA0Z&vDcAAvyWkAg@+bWz<n#j*GDhb=40xV;1$_8`K9Qbaz0*s5M9z9{dEpra_G?_-OiOVvsED*&*LW0>F6X;32Fd_n0081J<C>^1v@{Gx^3HsL@3skQF$2-k@3fb@K)wLNtRq70(b1;=dNT?pde(=)Ur0`&qp{d*+2F%`$oq)$Gt!h?xGSCMwV%wgk23|$Hx6K6@u$PEw;&DRpFgvk6km*nd6f^u|P9ZBEMAiHbk>>-~&Iu@S{yW6J)j!6dBqhV9N~iZw(Lb&F!QDv|7uJ*Ub+dzWj>3^}pjBk-N=Kcvsgj=4+h-EVbBuE*?}>hN!yBfga$VM6ZB6$PX7@s@4#X^L>fa+%a?ZcYlGAdvIY{eF*<Wr_0vyNs6<b=NSH(%y>S{A=W-1(|&Ss)+p4Bxe9c75dd>jb7**&1;;H+FlILuH39&$QkH~s`&yxYUFVK7mmlLp(#S5;vY2OM=Bfdz*L7uvfRIK<|jSYVsOQOBM+%g8C5d=izM!bk3egUOu~6X@JW3bJkdaZPN5mt_(=gFy2*+E)oep&jTBV6^a$^Gu$DC&NZ{Y0=V_9rJCQMbkHklqM`Sj9C0S8-d!p1$zz-482H%+(vGSmyXeMJn0|JQVc$xWE$+l={nADY&Y3^FUyV=n)q&(p~$;kBPSx~-Bw`GFYpr(r-s60l~F~#Nasyb-)DJVC$cWw8sTV1y7i20hvl8-xQ}*bbK(KFTsLTpN4re!o-9PybhcBG|8{cu^ZAEMPD38pBE`)duwBD+RInX$>NKPEyB#XWTB+i8o{jd@5~L)&(}@TBosXQ%wf6W^@dX5#EzH4l%O4^Y0w=})z<*5Lp;FY@?YvK#x@;;F&J%U(&y)5(pf$JeNQ7Z13*-ejb@dLj&4SYuLn7?gq1^Jv3gmYn(kjoO0)W=~8VDZHCP7(`bgH|R^-hS8$dZLSE?P(p(|dmd*++_*vD~Y42=UyX*zUUPVZjL{kgyjDCA6>2<iJjfn-xj_VHkj2eg|JEFH^FO=MD_|pRggx3F#8<Ty^R=q1RQ#4h*J{cGQwnIqpj8PMARUc5}sD@T`>O_pbj#!{MwITH4Owp!=&-p}8wzoqO|eEZF?5`-dV5&TKZKbP<KU<8M)R3nA(CvY7cG628})!gb0;+Zs7mV|kZGx>$Lt+;LZ)x!udQOVmXhS;=3OG?qfgf8Rt$Lv$7u2Ng*O+s<6e#TvT-6B2N18TqiGS;MU;1j#ixjGb2$_1@o+h2%MkL3mRXxN{LH+HuPyHiE@QH;@0#B1l<fcUi#%u@h(1Bqsc)jj2xbl_Wove3as0q@bAi_kKLsA4?<h+k0yz-XG<!jV=+j_X<y}N!<zWe~Sr-+_>*0vD<Sq`KS5L!_~$NiLbxK#N0?|*IM)p*&XgV8*0}*M#n3oJ;vxAu-wPI>$~n5Z>-*q*SDAMk{-j`8wJ~)>+Rrb#v*makfTyQUqpZQEhUKR)05YU)1N0v{j5NPMkPYPO38ZUkvSb!Nlt>NR%ce0r?1pb_0*u_y%RBw<@%P%m^++C{aMm}dQ*BX2V-QJKatv``wO$FTe_NF6x^Wdim%Cwp4llOfo1gR`7NtmU&QsMAB-Je7Qx!a`)xW4b=?_c41Ctevh8f1xzsU+rEWdpKT4q1Qa#r`kxC~uyyLz}@K9H;QdmXv5H?ijI4~&HI32?sPCZBEY6Bcvs1S(mB&{|$9yKLhn+MqBYYg;o`qZ?G?9y7AXu!_hYLo7&^~5;I^m-V*E1{NH57)W>-Q5<hKeD?udTyoi&40fG$H?)H_mbA1<{{jLg7y;Gp10U1j}4!n_YCm@kDDJQ%c<D<uasLZc4d0r8Fp_c+=~!Uo;q4`gZFUP?n27)eQK5G@o#<xegFcUr=N=k!uUKa46)V26SydRE6U{7(DoVj(4+OWT-p9PdExJ;4~OsHkjE-~74Ef{TAydHkF)Cx_4_;>+eKTOPy7Ny7!FO(&9=)%N`!gb6J6YQZDsO0d57P!8^N=)cM=D2!w{Z(VRIK6q~BYwZQP=yvqql5VW+I>rtjGDn;p37uBpVEd_`d!fbD3Qo<851$^}<Uj;XHj*<N{zP|`Ku(hJ*+j20@N3(3SKQUU1OvCmDdy+-?@*_qv(37QTs)y}Z<beZv(hp{U!E>4r9<M)@GCx|;ycks4<fBfGcjxR1RlB2`qFCWg{?A7V){LOK4{6ClP53w5#cd<vW55FX5hnFY694D8j+&+BG4^ZGUKx>?^YXs5EMY^2m_fag1=v@UTrZypwh&_|fxUgF(SU?N-M!P+oi)M3BiP?IJugS?JRhAK)NZC4u@o+io4amr5CaUV|7)~Vil&i?OQqYlTE1YRG50$rF-?o}OweNTI*-`P9vjFt<jUhe2G=UkLzCewd`M!fn$qHj1LXNOBFqE(=u`C}1zn~F)FQI)OZ{_QIaK`vE*{sX7nc{nX?2)e98HVnIJ_`Gx=V2e|Zy=vvpSBy?5g*?sC-=4veUiTRZE9-vU9bLdmW`H-o-2?`;&2Qun7cxICG3%o4}4LiFF9LzMt;&$Hawm$X5&wx2g;0DiH~6=z$140FNHz&e{HEJ9%;FZ^eJo7jkf7$A?1J*`M2+;hwpBNdV&hwr)zw2ik_cBLSjBCe5VfdWEmPm^b}c05ub=^;;o}}bc}1CQM!*^IZ)&PEIiv-Sq~%i?YL*S>#DEcb<gHvbW{kWchuj<-r<Nzzm%{iqi;Z<Jf@nx7LuDHYtV=7pr`#Rt?O_rpLHphc>;$sQKh-(^(SDm9Zx@X9>i!fD%PCsWZ0YXftG$)_(X*^>h>L~la=5F+~<%~*j|Ofp8_P`=(jQ}B1-3;t(U9X2&;MSzhkFsD{rgQQ#lln%revf7PWOfu8rzqCX?sALNHAJM&WN1S`;2XDwmi6&KY^AG*Kwxd$t+Ix(iHNukrb?jW%lf@7LIOYXY`z^c|p})uPrlqEEkS^<=+s^30tX$_Vk^m-#YxWwdvZ{A9Q`rjHRuH?R4)mw@`8R50VqhHJ?LSBOViFqq!2?LCIRi;f&=N%P(}xzs&~@Yf2!;fkp)wv;i4t<=DDjsv|r(VccZ?$v#~OZTx}@H(ioJ9QV{@*@!bKybY3u)N1d{P;^f;R`PG&S+BJPi$w394yp#17Ew?n<+BIj2@<*bmW_{8qcQ&7;;4ppR8B4s2aXzk7Yv+YpL<tyd*_uMQG>EGyF4>oE>qSA@M?NlyVu?G2~Uc!Qh_iPM1_VZ>AA_DPu-5NOu82Y)LRg0wf*HRuwY0_r#x_km1#}eCffnhn##>CF4HlU8Zl7)BF5e8E%UFrzM1c#YAv-5<Q9FeQ(B?4>{^QIV&In1-$&-jUm_B&~I{!v`S7}7L<T1-x||Tjm73GWYj`GJjU+<1G*!rvAKE-^|BXiy;^M&f=DG&R)X!5-4*gS7ElSt*iu%OL~$FM>4h|!9eD?GiH}3pxD-Of%MkdaBMsx`-(s;TQuUzhGwQ3Jgr4Xr4RJ*np#P+uOmBKCNDn3xV~1voDLbiD*_|yoH;H`*oCWA3x^p-WubzltTWJ~5w9H#?FQQ*dJAFNhhw9kQau9-R)!c%nyw`>_HFE@m9E1%jCNFT3KZa@%D>UDXFe@0x_=}QQPy%Z%RGm#s&V?`TM8uQ)Q}B9dG&W{I(^`=PHCf5`uCHopxq_}jHqvz^ASSD>Lnq=qduCM>^RUxRj>aNj!mka!@}kClCL|v`EA;IC*n{A_XkZ_JT#H~P!=Srz&j2yZetPk}>!jHATJ+9D>GIKjBr8%{xi_ILHnPwn!%?#<ht1bT=R)=8PsQf5_v+}WAyF~|9zn0H<#-C|208j4@UMEQj$IsNG-LV?T87xywvx9_Qk{f>&151+t=q5$;iGT0F4Pp@#J@~&b9QgkfR@$=G5$#pjB2hna%J(A`XyM5$Q1O`8l&Jn&6%IB2cp2ypN?a2^4143Ihu2$AhfYDQr%T%r3_bey0r^RwWvL%n(n@dqDMwkdQm=h-yrC9bGccC((mPlJMDC{iGPZ;zA`*B?0K5qd#NU*i{JjMF0FUbIEiaVjCv)X65zmA!4LtTGGgb|Hy5tq`gb8-@$2!|{=ltrc%mV8^*yxw{(3v%FJvpj*C68WY-U42?1^V13exbl&~SZyzR_i?aquKRX@_bX<cNJj@>L%Lb?%9HsqYhj!{B+Icy5uN!wm?V;Vau6{6LYx*ge~bo}i&UhgR86+30;QqxZ&I=S0OwIEkj-Ow7R!2Iyb+PhWHH8J73q%jgXUzYeMSO%O-Kv7m1yoApK(^_a+nYtOV$qEB2kw+A~7oQ#ZiH2tnu-+;SVVHaTeFjybhekHnxJlgl-5!2fV^qbB|&aCVZ5r4shRw?#Y^N)9M10M%z#r-liT4r~65IB%#g0F8P+en$R5%mOJ1YHFA8FAJU@e6`6E&3c<*|A?FLaztL#&Om_C!fl6?pC*Z;cA%t#*H=AABMpO?-TJ;&!%yL(bbMk*!iU&)Ozh_)3)pW@(*X)>Mx$A<_~ZTt)JttjK5W$76sW7S5cXR{alDg_M@wBbjO8I$6pc2XBZyAV&n$+I%112YNG;BsSB^I7vgxV?lMYI5Lj$AR=*k-G$jr1I(J^_)0K&8&mi-jQJ$dh7MJM>`fu$!iyJf3dMB>4YI6XFY7k+}CO9~No`^Tz9FO}DSHI)7ST|X|-&ByYFZasw2qQ$Msf1{kxqI!~T)0p4W=Xn?iL9m@y6a!Feu8Z#asjMNp+NmZc=$Y3g1TBd@C@N#{=At5)$Ak>X}!PPg?H}F=G|8x%}S(MyemN7Wr$qN8_8P{&n}?Z#m_yrB^Rq&s-?0d&MW@u92g_1#8hOfCh8nQ(XMHOQVUVxoy_SXAn#$NlXbEJAK<|4mC9cg0~i1jf47Q%-7v!gQI_X2^`nhbIj2RYfI0`-KSUPUV#p(#OxYEp@aq9&%1B3ST0r<UDnArUfVx7}f<r&;CgJFxdDG%^JNQ3zo(n7'}
# <<< generated: install_catalog

def _catalog_source(module_name: str) -> str:
    """Sibling runtime file when this checkout is executed in place."""
    filename = {
        "ce_user_paths": "user_paths.py",
        "ce_install_options": "install_options.py",
        "ce_install_config": "install_config.py",
    }[module_name]
    root = checkout_root()
    sibling = root / "harness" / "runtime" / filename
    if not sibling.is_file():
        sibling = root / "runtime" / filename
    if sibling.is_file():
        return sibling.read_text(encoding="utf-8")
    embedded = globals().get("_INSTALL_CATALOG_EMBED", {})
    if module_name not in embedded:
        raise RuntimeError(f"missing install catalog module {filename}")
    raw = embedded[module_name]
    if isinstance(raw, str) and raw.startswith("z:"):
        import base64
        import zlib

        return zlib.decompress(base64.b85decode(raw[2:].encode("ascii"))).decode("utf-8")
    return raw


def _load_install_catalog():
    """Exec the shared catalog. This file must not import the runtime package."""
    if "ce_install_options" in sys.modules and "ce_install_config" in sys.modules:
        return sys.modules["ce_install_options"], sys.modules["ce_install_config"]

    def load(module_name: str) -> types.ModuleType:
        filename = module_name.removeprefix("ce_") + ".py"
        if module_name == "ce_user_paths":
            filename = "user_paths.py"
        elif module_name == "ce_install_options":
            filename = "install_options.py"
        elif module_name == "ce_install_config":
            filename = "install_config.py"
        module = types.ModuleType(module_name)
        module.__file__ = filename
        sys.modules[module_name] = module
        exec(compile(_catalog_source(module_name), filename, "exec"), module.__dict__)
        return module

    user = load("ce_user_paths")
    sys.modules["runtime.user_paths"] = user
    options = load("ce_install_options")
    sys.modules["runtime.install_options"] = options
    return options, load("ce_install_config")


def run_preflight(project: Path) -> dict[str, object]:
    """Stage-0 checks. Silent callers ignore the dict. Nothing here raises."""
    root = Path(project)
    writable = True
    try:
        probe = root / ".chaos-engine-state" / ".preflight-write"
        probe.parent.mkdir(parents=True, exist_ok=True)
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except OSError:
        writable = False
    version, fallback = product_version_info(root)
    onedrive = bool(re.search(r"(?i)[\\/]OneDrive(\s*-|[\\/])", str(root)))
    return {
        "writable": writable,
        "git": shutil.which("git") is not None,
        "python": sys.version_info >= (3, 14),
        "version": version,
        "source": "offline-fallback" if fallback else "derived",
        "long_paths": os.name != "nt",
        "onedrive": onedrive,
        "sac": False,
    }


def write_last_install_failure(project: Path, error: BaseException, *, step: str = "install") -> Path:
    """Sanitized diagnostic. Tokens and the user profile path are redacted."""
    text = " ".join(str(error).split()) or error.__class__.__name__
    for name in ("GITHUB_TOKEN", "GH_TOKEN"):
        secret = (os.environ.get(name) or "").strip()
        if secret:
            text = text.replace(secret, "<redacted>")
    home = str(_bootstrap_home_dir())
    if home:
        text = text.replace(home, "<USER>")
    version, fallback = product_version_info()
    try:
        version, fallback = product_version_info(project)
    except Exception:
        pass
    winerror = getattr(error, "winerror", "")
    body = "\n".join(
        [
            f"os={os.name}/{os.uname().machine if hasattr(os, 'uname') else ''}",
            f"python={sys.version.split()[0]}",
            f"version={version}",
            f"source={'offline-fallback' if fallback else 'derived'}",
            f"step={step or 'install'}",
            f"winerror={winerror}",
            "fix-next=python3 .chaos-engine/install.py doctor --project .",
            text,
        ]
    )
    path = Path(project) / ".chaos-engine-state" / "last-install-failure.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body + "\n", encoding="utf-8")
    return path


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument("--project", type=Path, default=Path.cwd())
    result.add_argument("--preflight", action="store_true", help="Run stage-0 checks and exit.")
    result.add_argument("--repository", required=True, type=normalize_repository)
    options, _config = _load_install_catalog()
    options.add_install_flags(result, entry="bootstrap")
    result.epilog = (
        "Optional add-ons stay opt-in (--with-<addon> / --without-<addon>, or "
        "CHAOS_ENGINE_ADDONS=a,b). The one-liner reidentifies a project pack: "
        "the pack home gets that distribution, a matching project gets its user "
        "skills, and every other project stays portable. "
        "Uninstall remains: " + _installer_cli_text() + " uninstall --project ."
    )
    return result


def installer_help_url(repository: str) -> str:
    del repository
    return "https://docs.automatest.org/chaos/#installer-errors"


def installer_user_guide_url(repository: str) -> str:
    del repository
    return "https://docs.automatest.org/chaos/"


def _installer_cli_text() -> str:
    """User-visible install.py command. Windows spells the launcher py -3."""
    command = "py -3" if os.name == "nt" else "python3"
    return f"{command} .chaos-engine/install.py"


def installer_cli_prefix(project: Path | None = None) -> str | None:
    root = Path(project) if project is not None else Path.cwd()
    cli = root / ".chaos-engine" / "install.py"
    if not cli.is_file():
        return None
    return _installer_cli_text()


def failed_install_result(error: BaseException) -> dict[str, object]:
    """Failure payload. ``cause`` is the child reason, not only the error code."""
    result: dict[str, object] = {
        "status": "failed",
        "error": classify_install_error(error),
        "cause": one_line_cause(error),
    }
    components = getattr(error, "components", None)
    if isinstance(components, dict) and components:
        result["components"] = {
            str(name): dict(item)
            for name, item in components.items()
            if isinstance(item, dict)
        }
    unhealthy = getattr(error, "unhealthy", None)
    if isinstance(unhealthy, (list, tuple)):
        result["unhealthy"] = [str(item) for item in unhealthy]
    code = getattr(error, "code", None)
    if isinstance(code, str) and code:
        result["code"] = code
    return result


def app_control_blocked(error: BaseException, code: str | None = None) -> bool:
    """True when the failure is an OS code-integrity block, not a tool bug."""
    if code == "CE-OS-APP-CONTROL-BLOCKED":
        return True
    if getattr(error, "code", None) == "CE-OS-APP-CONTROL-BLOCKED":
        return True
    components = getattr(error, "components", None)
    if isinstance(components, dict):
        for item in components.values():
            if isinstance(item, dict) and item.get("classification") == "code-integrity-blocked":
                return True
    detail = str(error).casefold()
    return any(
        marker in detail
        for marker in (
            "application control policy has blocked",
            "os error 4551",
            "os error 1260",
            "error_system_integrity_policy_violation",
            "error_access_disabled_by_policy",
            "failed to spawn python child process",
        )
    )


def _plugin_list_timeout(error: BaseException) -> bool:
    """True when ``plugin list --available --json`` is still running past its wait."""
    if not isinstance(error, subprocess.TimeoutExpired):
        return False
    command = error.cmd if isinstance(error.cmd, (list, tuple)) else str(error.cmd).split()
    return {"plugin", "list", "--available", "--json"} <= {str(part) for part in command}


def note_keyboard_interrupt(operation: str | None, stream=None) -> int:
    """Restore the cursor, clear tab progress, and say how to resume. Exit 130."""
    out = sys.stderr if stream is None else stream
    label = operation or "install"
    try:
        out.write("\x1b[?25h\x1b]9;4;0\x07")
        out.write(
            f"Interrupted during {label} — rerun the same command to resume from cache.\n"
        )
        out.flush()
    except (OSError, ValueError):
        return 130
    return 130


def classify_install_error(error: BaseException) -> str:
    if isinstance(error, (KeyboardInterrupt, InstallCancelled)):
        return "CE-INSTALL-CANCELLED"
    # A still-running plugin list is not a failed install (#7826). The upgrade
    # path swallows it; this keeps a bubbled timeout out of CE-INSTALL-FAILED.
    if _plugin_list_timeout(error):
        return "CE-INSTALL-PLUGIN-LIST-RUNNING"
    if app_control_blocked(error):
        return "CE-OS-APP-CONTROL-BLOCKED"
    detail = str(error)
    if "Claude marketplace collision" in detail or "Claude plugin collision" in detail:
        return "CE-CLAUDE-MARKETPLACE-CONFLICT"
    if "interactive mode requires" in detail:
        return "CE-INTERACTIVE-TERMINAL"
    if "checksum" in detail:
        return "CE-INSTALL-CHECKSUM"
    if "unsupported platform" in detail:
        return "CE-INSTALL-UNSUPPORTED-PLATFORM"
    if "entrypoint probe failed" in detail:
        return "CE-INSTALL-PROBE-FAILED"
    if RATE_LIMIT_FAILURE in detail:
        return "CE-GITHUB-RATE-LIMIT"
    return "CE-INSTALL-FAILED"



_BARE_LAUNCHER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]*$")

def _internal_missing_path(value: str) -> bool:
    name = PurePosixPath(value.replace("\\", "/")).name.casefold()
    return "chaos-engine-write-claim" in name or name == "skill.md" or name.endswith((".json", ".py"))

def _spawned_command(error: BaseException) -> bool:
    frame = error.__traceback__
    while frame:
        mod = frame.tb_frame.f_globals.get("__name__", "")
        if mod == "subprocess" or mod.startswith("subprocess."):
            return True
        frame = frame.tb_next
    return False

def _missing_launcher(error: BaseException) -> str | None:
    if not isinstance(error, FileNotFoundError) and getattr(error, "winerror", None) != 2:
        return None
    filename = getattr(error, "filename", None)
    raw = os.fsdecode(filename) if isinstance(filename, bytes) else (str(filename) if filename else (str(error.args[-1]) if error.args else ""))
    if not raw or _internal_missing_path(raw) or (("/" in raw or "\\" in raw) and not _spawned_command(error)):
        return None
    name = PurePosixPath(raw.replace("\\", "/")).name
    return name if name and not _internal_missing_path(name) and _BARE_LAUNCHER.fullmatch(name) else None


def one_line_cause(error: BaseException, *, root: Path | None = None) -> str:
    text = str(error).strip() or error.__class__.__name__
    cause = getattr(error, "__cause__", None)
    if isinstance(cause, BaseException):
        extra = str(cause).strip() or cause.__class__.__name__
        if extra and extra not in text:
            text = f"{text} | cause: {extra}"
    missing = _missing_launcher(error)
    if missing and "dependency launcher not found" not in text:
        text = (
            f"dependency launcher not found: {missing} "
            f"(WinError 2 / file not found). fix-next: install `{missing}` on PATH "
            f"then rerun the ChaosEngine install one-liner"
        )
    text = " ".join(text.split())
    try:
        return redact(text, root=root)
    except Exception:
        return _REDACTION_FAILED


def installer_issue_fields(
    code: str,
    error: BaseException,
    reporter: InstallReporter | None,
    project: Path | None,
    status_command: str,
    doctor_command: str,
) -> dict[str, str]:
    """Build every installer issue-form field from local, redacted evidence."""
    runtime = runtime_environment()
    payload = doctor_failure_payload(error)
    doctor_details = "not reported"
    if payload.get("components"):
        labels: list[str] = []
        components = payload["components"]
        if isinstance(components, dict):
            for name, item in components.items():
                if not isinstance(item, dict):
                    continue
                mark = item.get("code") or item.get("detail") or item.get("status")
                if isinstance(mark, str):
                    label = f"{name}:{mark}"
                    evidence = [
                        f"{key}={item[key]}"
                        for key in (
                            "detail", "exitCode", "classification",
                            "executable", "argv", "stderrTail",
                        )
                        if item.get(key) not in (None, "")
                    ]
                    if evidence:
                        label += " [" + " ".join(evidence) + "]"
                    labels.append(label)
        if labels:
            doctor_details = _bounded_evidence(",".join(labels), 8000)
    hosts_receipt = "unknown"
    core_dir = "unknown"
    install_py = "unknown"
    install_trace = "not available"
    install_trace_snippet = ""
    console_log = ""
    doctor_json = ""
    if project is not None:
        try:
            root = Path(project).resolve()
            hosts_receipt = (
                "present" if (root / ".chaos-engine-hosts.json").is_file() else "absent"
            )
            core_dir = "present" if (root / ".chaos-engine").is_dir() else "absent"
            install_py = (
                "present" if (root / ".chaos-engine" / "install.py").is_file() else "absent"
            )
            trace = install_trace_path(root)
            if trace.is_file():
                install_trace = ".chaos-engine-state/install-trace.json"
                raw = redact_report_text(trace.read_text(encoding="utf-8"), root=root)
                install_trace_snippet = _bounded_evidence(raw, 40000)
            console_rel, doctor_rel = write_failure_artifacts(root, reporter, error)
            console_path = root / console_rel
            if console_path.is_file():
                console_log = redact_report_text(console_path.read_text(encoding="utf-8"), root=root)
            if doctor_rel != "not available":
                doctor_path = root / doctor_rel
                if doctor_path.is_file():
                    doctor_json = redact_report_text(
                        doctor_path.read_text(encoding="utf-8"), root=root
                    )
        except OSError:
            # Keep default field values when install artifacts cannot be read.
            pass
    return {
        "error_code": code,
        "cause": _bounded_evidence(one_line_cause(error), 4000),
        "failed_phase": getattr(error, "phase", None)
        or (reporter.current_operation if reporter else "unknown")
        or "unknown",
        "unhealthy": ", ".join(getattr(error, "unhealthy", ())) or "not reported",
        "platform": sys.platform,
        "os_name": runtime["os_name"] or "unknown",
        "os_version": runtime["os_version"] or "unknown",
        "architecture": runtime["architecture"] or "unknown",
        "python_version": runtime["python_version"] or "unknown",
        "machine": runtime["machine"] or "unknown",
        "doctor_details": doctor_details or "not reported",
        "hosts_receipt": hosts_receipt,
        "core_dir": core_dir,
        "install_py": install_py,
        "install_trace": install_trace,
        "install_trace_snippet": install_trace_snippet,
        "console_log": console_log,
        "doctor_json": doctor_json,
        "status_command": status_command,
        "doctor_command": doctor_command,
        "additional": "\n".join(
            part
            for part in (
                "Auto-filled by the ChaosEngine installer.",
                "The redacted trace, console log, and doctor JSON are in this issue.",
                json.dumps(
                    telemetry_allowlist(
                        {
                            **_telemetry_facts(),
                            "failing_step": str(
                                getattr(error, "phase", None)
                                or (reporter.current_operation if reporter else "")
                                or ""
                            )[:80],
                            "doctor_code": (
                                doctor_details if doctor_details != "not reported" else ""
                            ),
                            "commit": (
                                payload.get("commit")
                                if isinstance(payload.get("commit"), str)
                                and re.fullmatch(r"[0-9a-fA-F]{40}", payload.get("commit", ""))
                                else ""
                            ),
                            "trace_tail": "\n".join(
                                str(message)[:200]
                                for _ended, message in (
                                    reporter.traces[-15:] if reporter is not None else []
                                )
                            ),
                        }
                    ),
                    sort_keys=True,
                ),
                install_rollback_summary(error),
                _exception_chain(error),
                _ssl_report_facts(error),
            )
            if part
        ),
    }


def publish_installer_issue(
    repository: str,
    code: str,
    fields: dict[str, str],
    *,
    opener=urllib.request.urlopen,
    token: str | None = None,
    extra: dict[str, str] | None = None,
    root: Path | None = None,
) -> str:
    title = f"[ChaosEngine installer] {code}"
    repository = normalize_repository(repository)
    resolved = resolve_issue_token(token)
    if resolved:
        created = create_installer_github_issue(
            repository,
            title,
            issue_form_markdown(fields, root=root),
            resolved,
            opener=opener,
        )
        if created:
            return created
    return encode_issue_form_url(repository, title, fields, extra=extra, root=root)


def _process_text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return str(value)


def _graphify_uv_install_timeout(error: BaseException) -> bool:
    """True when ``uv`` was installing graphifyy and the wait expired.

    Prepared, Installed, Downloading, or empty output still means the process
    was killed while work was in progress. That is not a network outage.
    ``TimeoutExpired`` keeps the captured text off ``str(error)``.
    """
    if not isinstance(error, subprocess.TimeoutExpired):
        return False
    command = error.cmd
    text = command if isinstance(command, str) else " ".join(str(part) for part in command)
    folded = text.casefold()
    return "graphifyy" in folded and "uv" in folded and "install" in folded


def _still_unpacking_account_timeout(error: BaseException) -> bool:
    """True when a graphify account command timed out while work was still running.

    A graphifyy ``uv`` install that times out is over budget even when the
    captured text says Prepared, Installed, or Downloading, and when the
    output is empty because the process was killed while still running.
    Other graphify timeouts still need unpacking or wheel output.
    ``TimeoutExpired`` keeps the still-running output off ``str(error)``.
    """
    if _graphify_uv_install_timeout(error):
        return True
    chunks: list[str] = []
    if isinstance(error, subprocess.TimeoutExpired):
        command = error.cmd
        chunks.append(
            command if isinstance(command, str) else " ".join(str(part) for part in command)
        )
        chunks.append(_process_text(error.output))
        chunks.append(_process_text(getattr(error, "stderr", None)))
    else:
        chunks.append(str(error))
        for attr in ("output", "stdout", "stderr", "full_output"):
            chunks.append(_process_text(getattr(error, attr, None)))
    blob = "\n".join(chunks).casefold()
    if "graphifyy" not in blob:
        return False
    if "unpack" not in blob and "wheel" not in blob:
        return False
    if isinstance(error, subprocess.TimeoutExpired):
        return True
    return "exceeded its budget" in blob and "still in progress" in blob


def next_fix_hint(code: str, error: BaseException, prefix: str | None) -> str:
    """Return exactly one actionable fix-next for every failure (#6325)."""
    cause = one_line_cause(error).casefold()
    rerun = "then rerun the same install one-liner."
    if app_control_blocked(error, code):
        return (
            "Windows Smart App Control / WDAC blocked an unsigned Python child "
            "process. Install a signed python.org CPython 3.14 from "
            "https://www.python.org/downloads/windows/, set "
            "UV_PYTHON_PREFERENCE=only-system, then rerun the same install "
            "one-liner. Do not retry the failed repair in a loop."
        )
    if (
        _certificate_verify_failed(error)
        or "certificate_verify_failed" in cause
        or "ssl certificate verification failed" in cause
    ):
        if sys.platform == "darwin":
            hint = (
                "on macOS python.org builds run "
                '"/Applications/Python 3.x/Install Certificates.command", or set SSL_CERT_FILE, '
            )
        else:
            hint = "set SSL_CERT_FILE to a CA bundle this Python trusts, "
        return "SSL certificate verification failed (" + one_line_cause(error) + ") — " + hint + rerun
    if _still_unpacking_account_timeout(error):
        return (
            "the command exceeded its budget while work was still in progress; "
            f"retry when the machine is less busy, {rerun}"
        )
    rules = (
        (
            isinstance(error, InstallHealthError) or "doctor did not report" in cause,
            "paste the heal prompt below into any supported host in this folder.",
        ),
        (
            code == "CE-GITHUB-RATE-LIMIT",
            'export GITHUB_TOKEN="$(gh auth token)" '
            "(PowerShell: $env:GITHUB_TOKEN = gh auth token) "
            "(or GH_TOKEN, or run "
            f"`gh auth login`), {rerun}",
        ),
        (
            "java_home" in cause
            or "environment variable is needed" in cause
            or "mvn path unresolved" in cause
            or "auto-provision" in cause
            or ("jdk" in cause and "javac" in cause and "fix-next" in cause),
            (
                "ChaosEngine already tried to auto-provision JDK/mvn/JAVA_HOME/PATH; "
                "open the prefilled issue link and launch your agent with the printed "
                "prompt so it can fix the install locally. "
                + INSTALLER_ISSUE_AUTHORITY
            ),
        ),
        (
            "maven tools" in cause
            and any(token in cause for token in ("checksum", "crc", "receipt validation")),
            f"run `{prefix or _installer_cli_text()} repair --project . "
            "--component maven-tools-mcp` (discards the corrupt cached JAR, then reuses "
            "a healthy version or reinstalls), then rerun doctor.",
        ),
        ("checksum" in cause, f"check network/proxy interference, {rerun}"),
        (
            "timed out" in cause or "temporary failure" in cause or "network" in cause,
            f"restore network connectivity, {rerun}",
        ),
        (
            "python" in cause and ("not found" in cause or "required" in cause),
            "install Python 3 (or leave it absent so the wrapper bootstraps uv), "
            + rerun,
        ),
        (
            "core is missing" in cause or "ce_core_missing" in cause,
            "rerun the same install one-liner so ChaosEngine can restore "
            ".chaos-engine under the existing host receipt (or uninstall, then install).",
        ),
        (
            "no download found" in cause,
            "the requested runtime is not downloadable yet; update ChaosEngine "
            f"(newer releases fall back to the newest downloadable patch), {rerun}",
        ),
    )
    for matched, hint in rules:
        if matched:
            return hint
    if prefix:
        return f"run `{prefix} doctor --project .` and follow each fix-next, {rerun}"
    return (
        "the issue below already contains the redacted trace, console log, "
        f"and doctor JSON, {rerun}"
    )


def terminal_issue_link(
    issue_url: str,
    *,
    saved: bool,
    live: bool,
    handoff_path: str | None = None,
) -> str:
    """Keep a multi-kilobyte prefilled URL off an interactive screen (#6325)."""
    if not live or not saved or len(issue_url) <= 300:
        return issue_url
    label = issue_url.split("?", 1)[0] + " (prefilled installer report)"
    target_path = handoff_path or HEAL_HANDOFF_RELATIVE
    return (
        f"\x1b]8;;{issue_url}\x1b\\{label}\x1b]8;;\x1b\\\n"
        f"Full URL: {target_path}"
    )


def _clipboard_argv(platform_name: str, finder) -> list[str] | None:
    """Native clipboard tool for this OS. The command is spawned only when copy is opted in."""
    if platform_name == "darwin":
        return ["pbcopy"] if finder("pbcopy") else None
    if platform_name == "win32":
        if finder("clip"):
            return ["clip"]
        ps_exe = finder("pwsh") or finder("powershell")
        if ps_exe:
            return [ps_exe, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", "Set-Clipboard"]
        return None
    if finder("wl-copy"):
        return ["wl-copy"]
    if finder("xclip"):
        return ["xclip", "-selection", "clipboard"]
    if finder("xsel"):
        return ["xsel", "--clipboard"]
    return None


def copy_prompt_mode(environ=None, *, tty: bool) -> str:
    """``off``, ``native``, or ``osc52``. CI and a non-TTY never copy."""
    environ = os.environ if environ is None else environ
    if environ.get("CI") or environ.get("GITHUB_ACTIONS") == "true":
        return "off"
    if not tty:
        return "off"
    value = environ.get("CHAOS_ENGINE_COPY_PROMPT", "")
    if value == "osc52":
        return "osc52"
    if value == "1":
        return "native"
    return "off"


def copy_install_prompt(text: str, *, mode: str, stream) -> bool:
    """Copy the prompt. OSC 52 only for ``CHAOS_ENGINE_COPY_PROMPT=osc52``."""
    if mode == "osc52":
        encoded = base64.b64encode(text.encode("utf-8")).decode("ascii")
        stream.write(f"\x1b]52;c;{encoded}\x1b\\")
        stream.flush()
        return True
    if mode != "native":
        return False
    argv = _clipboard_argv(sys.platform, shutil.which)
    if not argv:
        return False
    try:
        run_env = None
        if sys.platform == "win32" and argv and Path(argv[0]).stem.casefold() in {"powershell", "pwsh"}:
            run_env = {k: v for k, v in os.environ.items() if k.casefold() != "psmodulepath"}
        subprocess.run(
            argv,
            input=text.encode("utf-8"),
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
            **({"env": run_env} if run_env is not None else {}),
        )  # nosec B603 - fixed argv
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return False
    return True


def _gh_issue_hint(repository: str, *, report_path: str = FAILURE_REPORT_RELATIVE) -> str | None:
    """Printed hint. This function never runs ``gh``."""
    if shutil.which("gh") is None:
        return None
    quoted = f'"{report_path}"' if " " in report_path else report_path
    return (
        "gh issue create --repo "
        + repository
        + " --template chaos-engine-installer.yml --body-file "
        + quoted
    )


def _failure_step(reporter: InstallReporter | None) -> tuple[int, int, str]:
    if reporter is None:
        return 0, 0, ""
    name = reporter.failed_operation or ""
    operations = [op for op in reporter._operations() if op != "Roll back"]
    denom = max(getattr(reporter, "_planned_total", 0), len(operations))
    if name and name in operations:
        return operations.index(name) + 1, denom, name
    return 0, denom, name


def _write_named_artifact(project: Path, relative: str, text: str) -> None:
    path = Path(project) / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    if not text.endswith("\n"):
        text += "\n"
    path.write_text(text, encoding="utf-8")


def format_install_failure_panel(
    *,
    step_index: int,
    step_total: int,
    step_name: str,
    cause: str,
    cause_on_checklist: bool,
    issue_url: str,
    repository: str,
    project: Path | None,
    prompt: str,
    unicode: bool,
    color: bool,
    intensity: bool,
    hyperlinks: bool,
    copied: bool,
    session_id: str | None = None,
) -> str:
    """Failure panel: headline, report option, and a prompt between horizontal rules."""
    glyph = status_glyph("fail", unicode=unicode)
    if step_index and step_total and step_name:
        headline = f"Installation failed at step {step_index}/{step_total}: {step_name}"
    elif step_name:
        headline = f"Installation failed: {step_name}"
    else:
        headline = "Installation failed"
    lines = [
        "",
        "  "
        + _report_style(glyph, "1;91", enabled=color, intensity=intensity)
        + " "
        + _report_style(headline, "1;91", enabled=color, intensity=intensity),
        "",
    ]
    if cause and not cause_on_checklist and step_name != cause:
        prefix = "  └─ " if unicode else "  +- "
        lines.append(prefix + strip_controls(cause.splitlines()[0]))
        lines.append("")
    if step_name != cause:
        for extra in cause.splitlines()[1:] if cause else []:
            if extra.startswith("!") or extra.startswith("Fix:"):
                lines.append("  " + strip_controls(extra))
    short = (
        f"https://github.com/{repository}/issues/new?template=chaos-engine-installer.yml"
    )
    if project is not None:
        if session_id:
            report_display = str(session_failure_report_path(project, session_id))
            prompt_display = str(session_agent_prompt_path(project, session_id))
        else:
            report_display = str((Path(project).resolve() / FAILURE_REPORT_RELATIVE).resolve())
            prompt_display = str((Path(project).resolve() / AGENT_PROMPT_RELATIVE).resolve())
    else:
        report_display = FAILURE_REPORT_RELATIVE
        prompt_display = AGENT_PROMPT_RELATIVE
    if "issues/new?" not in issue_url:
        lines.append("  1. GitHub issue:")
        lines.append(issue_url)
        if project is not None:
            lines.append("     " + report_display)
    elif hyperlinks:
        link = osc8(issue_url, "Open pre-filled GitHub issue")
        lines.append("  1. Report upstream: " + link)
        lines.append("     " + report_display)
    elif project is None:
        lines.append("  1. Report upstream:")
        lines.append(issue_url)
    else:
        lines.append("  1. Report upstream: " + short)
        lines.append("     " + report_display)
        hint = _gh_issue_hint(repository, report_path=report_display)
        if hint:
            lines.append("     " + hint)
    option_head = "2. Fix locally with your agent"
    if copied:
        option_head += " · copied to clipboard" if unicode else " | copied to clipboard"
    option_head += " · paste" if unicode else " | paste"
    if os.name == "nt":
        rerun_hint = "(re-run with '$env:CHAOS_ENGINE_COPY_PROMPT=1' or --copy-prompt to print inline)"
    else:
        rerun_hint = "(re-run with '... | bash -s -- --copy-prompt' or CHAOS_ENGINE_COPY_PROMPT=1 to print inline)"
    term_width = max(40, shutil.get_terminal_size(fallback=(80, 24)).columns)
    lines.extend(
        textwrap.wrap(
            option_head,
            width=term_width,
            initial_indent="  ",
            subsequent_indent="     ",
            break_long_words=False,
            break_on_hyphens=False,
        )
        or ["  " + option_head]
    )
    # Keep resolved absolute path on one unwrapped line so directory spaces never split it.
    lines.append("     " + prompt_display)
    lines.extend(
        textwrap.wrap(
            rerun_hint,
            width=term_width,
            initial_indent="     ",
            subsequent_indent="     ",
            break_long_words=False,
            break_on_hyphens=False,
        )
        or ["     " + rerun_hint]
    )
    inline = os.environ.get("CHAOS_ENGINE_VERBOSE") == "1" or os.environ.get(
        "CHAOS_ENGINE_COPY_PROMPT", ""
    ) in {"1", "inline", "osc52"}
    if inline:
        rule = ("─" if unicode else "-") * 72
        body = prompt if prompt.endswith("\n") else prompt + "\n"
        lines.append(rule)
        lines.append(body.rstrip("\n"))
        lines.append(rule)
    if color and lines:
        lines[-1] = lines[-1] + "\x1b[0m"
    lines.append("")
    return "\n".join(lines)


# detect_install_hosts is defined canonically in bootstrap_parts/03.py.

def emit_install_failure(
    code: str,
    error: BaseException,
    repository: str,
    reporter: InstallReporter | None = None,
    project: Path | None = None,
    opener=urllib.request.urlopen,
    token: str | None = None,
    published_url: str | None = None,
) -> str | None:
    """Print the failure panel. Cancellation stays a short resume hint with no report."""
    stream = reporter.stream if reporter is not None else sys.stderr
    unicode = reporter._unicode if reporter is not None else stream_supports_unicode(stream)
    color = reporter._color if reporter is not None else False
    intensity = reporter._intensity if reporter is not None else False
    tty = reporter._tty if reporter is not None else stream_is_tty(stream)
    hyperlinks = reporter._hyperlinks if reporter is not None else False
    if code == "CE-INSTALL-CANCELLED":
        print("Installation interrupted. Last verified generation was kept.", file=stream)
        print("Rerun the same install command to continue.", file=stream)
        if os.environ.get("CHAOS_ENGINE_DEBUG") == "1":
            traceback.print_exc()
        return None
    prefix = installer_cli_prefix(project)
    status_command = f"{prefix} status --project . --json" if prefix else "not available"
    doctor_command = f"{prefix} doctor --project . --json" if prefix else "not available"
    fields = installer_issue_fields(
        code,
        error,
        reporter,
        project,
        status_command,
        doctor_command,
    )
    fields["fix_next"] = next_fix_hint(code, error, prefix)
    if published_url:
        # The heal-handoff path already published this URL. Do not file again.
        issue_url = published_url
    else:
        issue_url = publish_installer_issue(
            repository,
            code,
            fields,
            opener=opener,
            token=token,
            extra=upgrade_query_extras(error),
            root=project,
        )
    blocked = app_control_blocked(error, code)
    prompt = heal_handoff_prompt(
        fields["doctor_command"],
        issue_url,
        artifacts=[],
        app_control_blocked=blocked,
    )
    sid = (
        getattr(reporter, "session_id", None)
        if reporter is not None
        else None
    ) or make_install_session_id()
    if project is not None:
        try:
            report = "Issue: " + issue_url + "\n\n" + issue_form_markdown(fields, root=project)
            _write_named_artifact(project, FAILURE_REPORT_RELATIVE, report)
            session_report = session_failure_report_path(project, sid)
            session_report.parent.mkdir(parents=True, exist_ok=True)
            session_report.write_text(report if report.endswith("\n") else report + "\n", encoding="utf-8")
            log_file = install_session_log_path(Path(project).resolve() / ".chaos-engine-state", sid)
            if not log_file.is_file():
                traces = [f"[+{ended:.3f}] {message}" for ended, message in (reporter.traces if reporter is not None else ())]
                log_lines = [redact(line, root=project) for line in traces]
                if not log_lines:
                    log_lines = [redact(one_line_cause(error), root=project)]
                log_file.parent.mkdir(parents=True, exist_ok=True)
                log_file.write_text("\n".join(log_lines) + "\n", encoding="utf-8")
            artifacts = present_state_artifacts(project, session_id=sid)
            for relative in (
                FAILURE_REPORT_RELATIVE,
                AGENT_PROMPT_RELATIVE,
                f".chaos-engine-state/failure-report-{sid}.txt",
                f".chaos-engine-state/agent-prompt-{sid}.md",
            ):
                if relative not in artifacts:
                    artifacts.append(relative)
            if core_install_py(project):
                for h_rel in (HEAL_HANDOFF_RELATIVE, f".chaos-engine-state/heal-handoff-{sid}.md"):
                    if h_rel not in artifacts:
                        artifacts.append(h_rel)
            prompt = heal_handoff_prompt(
                fields["doctor_command"],
                issue_url,
                artifacts=artifacts,
                app_control_blocked=blocked,
            )
            _write_named_artifact(project, AGENT_PROMPT_RELATIVE, prompt)
            session_prompt = session_agent_prompt_path(project, sid)
            session_prompt.parent.mkdir(parents=True, exist_ok=True)
            session_prompt.write_text(prompt if prompt.endswith("\n") else prompt + "\n", encoding="utf-8")
            if core_install_py(project):
                write_heal_handoff(project, fields, issue_url, session_id=sid)
        except OSError:
            pass
    local_cause = one_line_cause(error, root=project)
    if reporter is not None and not reporter.failure_cause:
        reporter.failure_cause = local_cause
    cause = reporter.failure_cause if reporter is not None and reporter.failure_cause else local_cause
    environ = reporter._env if reporter is not None else os.environ
    mode = copy_prompt_mode(environ, tty=tty)
    copied = copy_install_prompt(prompt, mode=mode, stream=stream)
    step_index, step_total, step_name = _failure_step(reporter)
    if not step_name and cause.startswith("Doctor "):
        step_name = "Verify"
    panel = format_install_failure_panel(
        step_index=step_index,
        step_total=step_total,
        step_name=step_name,
        cause=cause,
        cause_on_checklist=bool(reporter is not None and reporter._tty and reporter.failed_operation),
        issue_url=issue_url,
        repository=repository,
        project=project,
        prompt=prompt,
        unicode=unicode,
        color=color,
        intensity=intensity,
        hyperlinks=hyperlinks,
        copied=copied,
        session_id=sid,
    )
    if reporter is not None:
        reporter.show_failure_panel(panel)
    else:
        stream.write(panel)
        stream.flush()
    if os.environ.get("CHAOS_ENGINE_DEBUG") == "1":
        traceback.print_exc()
    return issue_url


def _post_install_entry(profile: Path) -> dict | None:
    try:
        document = json.loads(profile.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(document, dict):
        return None
    value = document.get("postInstall")
    script = value.get("script") if isinstance(value, dict) else None
    arguments = value.get("args", []) if isinstance(value, dict) else []
    script_path = PurePosixPath(script) if isinstance(script, str) else None
    if not (
        isinstance(script, str)
        and script_path is not None
        and not script_path.is_absolute()
        and script_path.parts[:1] != ("/",)
        and re.fullmatch(r"[A-Za-z0-9_./-]+\.py", script)
        and ".." not in script.split("/")
        and isinstance(arguments, list)
        and all(isinstance(item, str) and item.startswith("--") for item in arguments)
    ):
        return None
    name = document.get("name") if isinstance(document.get("name"), str) else profile.parent.name
    repository = document.get("repository") if isinstance(document.get("repository"), str) else ""
    ref = document.get("defaultBranch") if isinstance(document.get("defaultBranch"), str) else ""
    return {"pack": name, "script": script, "args": arguments, "repository": repository, "ref": ref}


def pack_post_installs(project: Path) -> list[dict]:
    """``postInstall`` entries of the project packs the installer selected.

    The pack home distribution installs that pack, so its ``postInstall`` runs.
    A portable install does not include the pack. Optional add-ons have no
    ``postInstall``. A ShaftHQ/SHAFT_ENGINE checkout keeps the profile in its
    own ``shaft-skills/ce-pack`` tree, which is the source when the harness
    checkout is not nested beside that pack. That home profile is marked
    ``home`` and may only run a script already in the checkout.
    """
    profiles = [(path, False) for path in (project / ".chaos-engine" / "packs").glob("*/profile.json")]
    homes = [
        path
        for path in sorted(project.glob("*/ce-pack/profile.json"))
        if (path.parent / "entrypoint.md").is_file() and not path.is_symlink()
    ]
    if len(homes) == 1:
        profiles.append((homes[0], True))
    found = []
    seen: set[tuple[str, tuple[str, ...]]] = set()
    for profile, home in profiles:
        entry = _post_install_entry(profile)
        if entry is None:
            continue
        key = (entry["script"], tuple(entry["args"]))
        if key in seen:
            continue
        seen.add(key)
        entry["home"] = home
        found.append(entry)
    return found


RAW_GITHUB_ORIGIN = "https://raw.githubusercontent.com"


def _format_migrate_to_user_hint(repository: str = "AutomatestHQ/chaos-engine") -> str:
    if os.name == "nt":
        raw_ps1 = f"{RAW_GITHUB_ORIGIN}/{repository}/main/install.ps1"
        pipe_cmd = f'$env:CHAOS_ENGINE_MIGRATE_TO_USER=1; irm "{raw_ps1}" | iex'
    else:
        raw_sh = f"{RAW_GITHUB_ORIGIN}/{repository}/main/install.sh"
        pipe_cmd = f'curl -fsSL "{raw_sh}" | bash -s -- --migrate-to-user'
    if shutil.which("chaosengine-harness"):
        cmd = f"chaosengine-harness --migrate-to-user\n    # or: {pipe_cmd}"
    else:
        cmd = pipe_cmd
    return (
        "Existing .chaos-engine/ detected; keeping project scope.\n"
        f"  To switch this project to global user scope, run:\n    {cmd}"
    )


def _pack_script_invocation(script_path: Path, entry: dict) -> tuple[list[str], dict[str, str]]:
    args = list(entry.get("args") or ())
    env = dict(os.environ)
    if PurePosixPath(entry["script"]).name == "install_shaft_agentic_tools.py":
        try:
            script_text = script_path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            script_text = ""
        if "--ensure-up-to-date" in script_text:
            if "--ensure-up-to-date" not in args:
                args.append("--ensure-up-to-date")
            if "--json" not in args:
                args.append("--json")
            env["SHAFT_MCP_BOOTSTRAP_BANNER_SHOWN"] = "1"
    return [sys.executable, str(script_path), *args], env


def _write_pack_post_install_log(project: Path, pack: str, stdout: str | None, stderr: str | None) -> Path | None:
    safe_pack = re.sub(r"[^A-Za-z0-9._-]+", "-", str(pack or "pack")).strip("-") or "pack"
    log_path = project / ".chaos-engine-state" / "logs" / f"pack-post-install-{safe_pack}.log"
    chunks = [part for part in (stdout or "", stderr or "") if part]
    if not chunks:
        return None
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text("\n".join(chunks), encoding="utf-8")
        return log_path
    except OSError:
        return None


def _run_pack_command(
    runner,
    argv: list[str],
    *,
    cwd: Path,
    env: dict[str, str],
    capture: bool,
    pack: str,
    verbose: bool,
):
    if runner is subprocess.run and capture:
        try:
            completed = runner(  # nosec B603 - fixed interpreter, validated pack script and flag list.
                argv,
                cwd=cwd,
                check=False,
                capture_output=True,
                text=True,
                env=env,
                stdin=subprocess.DEVNULL,
                timeout=300,
            )
        except subprocess.TimeoutExpired:
            completed = subprocess.CompletedProcess(
                argv, returncode=124, stdout="", stderr="pack postInstall timed out after 300s"
            )
        stdout = getattr(completed, "stdout", None)
        stderr = getattr(completed, "stderr", None)
        _write_pack_post_install_log(cwd, pack, stdout, stderr)
        if verbose:
            if stdout:
                sys.stdout.write(stdout)
                sys.stdout.flush()
            if stderr:
                sys.stderr.write(stderr)
                sys.stderr.flush()
        elif int(getattr(completed, "returncode", 0)) != 0 and stderr:
            tail = "\n".join(stderr.strip().splitlines()[-10:])
            if tail:
                print(tail, file=sys.stderr)
        return completed
    if runner is subprocess.run:
        try:
            return runner(  # nosec B603 - fixed interpreter, project script, validated flag list.
                argv,
                cwd=cwd,
                check=False,
                stdin=subprocess.DEVNULL,
                timeout=300,
            )
        except subprocess.TimeoutExpired:
            return subprocess.CompletedProcess(
                argv, returncode=124, stdout="", stderr="pack postInstall timed out after 300s"
            )
    return runner(  # nosec B603 - fixed interpreter, project script, validated flag list.
        argv,
        cwd=cwd,
        check=False,
    )


def run_pack_post_install(
    project: Path,
    repository: str,
    commit: str,
    entry: dict,
    *,
    opener=urllib.request.urlopen,
    runner=subprocess.run,
    capture: bool = True,
    verbose: bool = False,
) -> int:
    """Run the local pack installer, or a sealed script from this install commit."""
    relative = PurePosixPath(entry["script"])
    if relative.is_absolute() or ".." in relative.parts or not relative.parts or relative.parts[0] == "/":
        raise ValueError("CE-INSTALL-FAILED: pack postInstall script escapes the project")
    local = project.joinpath(*relative.parts)
    try:
        if not local.resolve().is_relative_to(project.resolve()):
            raise ValueError("CE-INSTALL-FAILED: pack postInstall script escapes the project")
    except OSError:
        pass
    pack_name = str(entry.get("pack") or "pack")
    if local.is_file() and not local.is_symlink():
        argv, env = _pack_script_invocation(local, entry)
        completed = _run_pack_command(
            runner,
            argv,
            cwd=project,
            env=env,
            capture=capture,
            pack=pack_name,
            verbose=verbose,
        )
        return int(completed.returncode)
    if os.environ.get("CHAOS_ENGINE_OFFLINE") == "1":
        raise ValueError("CE-INSTALL-FAILED: offline pack postInstall has no local script")
    # A home profile is not sealed payload. Its repository and defaultBranch
    # must not choose a URL. The script runs only when it is already local.
    if entry.get("home"):
        raise ValueError("CE-INSTALL-FAILED: pack postInstall has no local script")
    # Sealed pack payload downloads from this install's commit only.
    if COMMIT.fullmatch(str(commit)) is None:
        raise ValueError("CE-INSTALL-FAILED: pack postInstall ref is invalid")
    encoded_repository = "/".join(urllib.parse.quote(part, safe="") for part in str(repository).split("/"))
    encoded_ref = urllib.parse.quote(str(commit), safe="")
    content = read_response(
        opener,
        f"https://raw.githubusercontent.com/{encoded_repository}/{encoded_ref}/{entry['script']}",
        purpose="download",
    )
    with tempfile.TemporaryDirectory(prefix="ce-pack-post-install-") as temporary:
        script = Path(temporary) / Path(entry["script"]).name
        script.write_bytes(content)
        argv, env = _pack_script_invocation(script, entry)
        completed = _run_pack_command(
            runner,
            argv,
            cwd=project,
            env=env,
            capture=capture,
            pack=pack_name,
            verbose=verbose,
        )
    return int(completed.returncode)


def _run_framework_offers(project: Path) -> dict[str, object] | None:
    """Offer add-on agentic installers after the core is in place.

    ``--skip-tools`` skips dependency provisioning only. The consumer offer
    still runs, and it defaults to No in CI and without a TTY.
    """
    path = runtime_module(project / ".chaos-engine", "prerequisites.py")
    if not path.is_file() or path.is_symlink():
        return None
    import importlib.util

    spec = importlib.util.spec_from_file_location("ce_prerequisites_offer", path)
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    _prev = sys.modules.get(spec.name)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        if _prev is None:
            sys.modules.pop(spec.name, None)
        else:
            sys.modules[spec.name] = _prev
        raise
    runner = getattr(module, "run", None)
    if not callable(runner):
        return None
    try:
        out = runner(project, install_ok=True)
        return out if isinstance(out, dict) else None
    except Exception as error:  # noqa: BLE001 - the offer never fails the core install.
        print(f"ChaosEngine prerequisite offer failed: {error}", file=sys.stderr)
        return None


def post_install_packs(args, result: dict) -> int:
    project = Path(args.project).resolve()
    commit = str(result.get("commit") or args.branch or "main")
    verbose = bool(getattr(args, "verbose", False))
    worst = 0
    for entry in pack_post_installs(project):
        if args.skip_pack_post_install:
            print(f"Skipped {entry['pack']} pack postInstall (--skip-pack-post-install).", file=sys.stderr)
            continue
        if verbose:
            print(f"Running {entry['pack']} pack postInstall: {entry['script']}", file=sys.stderr)
        try:
            code = run_pack_post_install(
                project,
                args.repository,
                commit,
                entry,
                capture=True,
                verbose=verbose,
            )
        except (OSError, ValueError, urllib.error.URLError, RuntimeError) as error:
            code = 1
            print(f"{entry['pack']} pack postInstall could not start: {error}", file=sys.stderr)
        result.setdefault("packPostInstall", {})[entry["pack"]] = code
        if code:
            print(f"{entry['pack']} pack postInstall failed (exit {code}); ChaosEngine itself is installed. "
                  f"Rerun the installer, or run {entry['script']} {' '.join(entry['args'])}.", file=sys.stderr)
        worst = worst or code
    return worst


MINIMUM_PYTHON = (3, 14)


def python_floor_message(version: tuple[int, ...] | None = None) -> str:
    """What is missing, why, and the one fix (#7766)."""
    found = ".".join(str(part) for part in (version or sys.version_info)[:3])
    return (
        f"ChaosEngine requires Python {MINIMUM_PYTHON[0]}.{MINIMUM_PYTHON[1]} or newer; found {found}. "
        "Hooks and the installer refuse an older interpreter. "
        "Rerun the install one-liner, which provisions a supported Python through uv before any prompt.\n"
    )


def _run_bundled_install(args) -> int:
    """Install from a verified bundle without a blob download."""
    import zipfile

    bundle = Path(args.from_bundle)
    with zipfile.ZipFile(bundle) as archive:
        raw = archive.read("install.py")
    work = Path(tempfile.mkdtemp(prefix="ce-bundle-installer-"))
    script = work / "install.py"
    script.write_bytes(raw)
    argv = [
        str(script),
        "install",
        "--from-bundle",
        str(bundle),
        "--project",
        str(args.project),
        "--skip-tools",
    ]
    for flag, attr in (
        ("--dry-run", "dry_run"),
        ("--yes", "yes"),
        ("--quiet", "quiet"),
        ("--json", "json"),
        ("--allow-non-project", "allow_non_project"),
        ("--allow-downgrade", "allow_downgrade"),
        ("--keep-backup", "keep_backup"),
        ("--overwrite-edits", "overwrite_edits"),
        ("--build-dsl", "build_dsl"),
    ):
        if getattr(args, attr, False):
            argv.append(flag)
    if getattr(args, "scope", None) or getattr(args, "_explicit_scope", False):
        argv.extend(["--scope", str(getattr(args, "scope", None) or getattr(args, "_resolved_scope", "project"))])
    old = sys.argv
    try:
        sys.argv = argv
        runpy.run_path(str(script), run_name="__main__")
    except SystemExit as error:
        code = error.code
        return int(code) if isinstance(code, int) else (0 if code is None else 1)
    finally:
        sys.argv = old
    return 0


def apply_install_flags(args) -> dict[str, str | None]:
    """Copy one-liner flags into the environment the download plan already reads."""
    global _EXTERNAL_DERIVED_VERSION, _DERIVED_VERSION_FROM_STARTUP, _DERIVED_VERSION_STATE_STACK
    previous: dict[str, str | None] = {}
    _DERIVED_VERSION_STATE_STACK.append(
        (_EXTERNAL_DERIVED_VERSION, _DERIVED_VERSION_FROM_STARTUP)
    )

    def assign(key: str, value: str | None) -> None:
        if key not in previous:
            previous[key] = os.environ.get(key)
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value

    if getattr(args, "quiet", False):
        assign("CHAOS_ENGINE_QUIET", "1")
    color = getattr(args, "color", None)
    if getattr(args, "no_color", False) or color == "never":
        assign("NO_COLOR", "1")
        assign("CHAOS_ENGINE_COLOR", "never")
    elif color == "always":
        assign("CHAOS_ENGINE_COLOR", "always")
    elif color == "auto":
        assign("CHAOS_ENGINE_COLOR", "auto")
    if getattr(args, "ascii", False):
        assign("CHAOS_ENGINE_ASCII", "1")
    if getattr(args, "no_hyperlinks", False):
        assign("CHAOS_ENGINE_HYPERLINKS", "0")
    if getattr(args, "copy_prompt", False) and os.environ.get("CHAOS_ENGINE_COPY_PROMPT") != "osc52":
        assign("CHAOS_ENGINE_COPY_PROMPT", "1")
    if getattr(args, "dry_run", False):
        assign("CHAOS_ENGINE_DRY_RUN", "1")
    if getattr(args, "keep_edits", False):
        assign("CHAOS_ENGINE_KEEP_EDITS", "1")
    if getattr(args, "offline", False):
        assign("CHAOS_ENGINE_OFFLINE", "1")
    if getattr(args, "force", False):
        assign("CHAOS_ENGINE_FORCE", "1")
    if getattr(args, "no_input", False) or os.environ.get("CI") == "1":
        assign("CHAOS_ENGINE_NO_INPUT", "1")
    if getattr(args, "json", False):
        assign("CHAOS_ENGINE_JSON", "1")
    if getattr(args, "no_auto_addons", False):
        assign("CHAOS_ENGINE_NO_AUTO_ADDONS", "1")
    if getattr(args, "allow_non_project", False):
        assign("CHAOS_ENGINE_ALLOW_NON_PROJECT", "1")
    if getattr(args, "allow_downgrade", False):
        assign("CHAOS_ENGINE_ALLOW_DOWNGRADE", "1")
    if getattr(args, "keep_backup", False):
        assign("CHAOS_ENGINE_KEEP_BACKUP", "1")
    if getattr(args, "overwrite_edits", False):
        assign("CHAOS_ENGINE_OVERWRITE_EDITS", "1")
    if getattr(args, "build_dsl", False):
        assign("CHAOS_ENGINE_BUILD_DSL", "1")
    if getattr(args, "no_store_schedule", False):
        assign("CHAOS_ENGINE_STORE_SCHEDULE", "0")
    skills = getattr(args, "shaft_skills_version", None)
    if isinstance(skills, str) and skills.strip():
        assign("CHAOS_ENGINE_SHAFT_SKILLS_VERSION", skills.strip())
    external = derived_version_override()
    if _EXTERNAL_DERIVED_VERSION is None:
        _EXTERNAL_DERIVED_VERSION = external
    startup = None if _EXTERNAL_DERIVED_VERSION else startup_commit_version()
    assign(_DERIVED_VERSION_ENV, _EXTERNAL_DERIVED_VERSION or startup)
    _DERIVED_VERSION_FROM_STARTUP = bool(startup) and not bool(_EXTERNAL_DERIVED_VERSION)
    return previous


def restore_install_flags(previous: dict[str, str | None]) -> None:
    global _EXTERNAL_DERIVED_VERSION, _DERIVED_VERSION_FROM_STARTUP, _DERIVED_VERSION_STATE_STACK
    for key, value in previous.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value
    if _DERIVED_VERSION_STATE_STACK:
        _EXTERNAL_DERIVED_VERSION, _DERIVED_VERSION_FROM_STARTUP = _DERIVED_VERSION_STATE_STACK.pop()
    else:
        _EXTERNAL_DERIVED_VERSION, _DERIVED_VERSION_FROM_STARTUP = None, False


def resolve_version_pin(repository: str, pin: str | None, opener) -> str | None:
    """A release pin checks ``.sha256`` before any blob download. A 40-hex pin is the commit."""
    chosen = (pin or os.environ.get("CHAOS_ENGINE_VERSION") or "").strip()
    if not chosen:
        return None
    if COMMIT.fullmatch(chosen):
        return chosen
    if RELEASE_VERSION.fullmatch(chosen):
        document = verify_release_manifest(repository, chosen, opener)
        commit = str(document.get("commit") or "")
        if COMMIT.fullmatch(commit) is None:
            raise ValueError("CE-INSTALL-FAILED: release manifest commit is invalid")
        return commit
    raise ValueError("version must be 1.YYYYMMDD.N (or 0.4.YYYYMMDD.N) or a 40-hex commit")


def utf8_text_stream(stream) -> None:
    """cp1252 pipes encode U+2192 as ANSI unless the stream is UTF-8 first."""
    reconfigure = getattr(stream, "reconfigure", None)
    if callable(reconfigure):
        try:
            reconfigure(encoding="utf-8")
        except (AttributeError, OSError, ValueError):
            pass



def _log():
 try:return load_installer(checkout_root()).user_scope_paths()[2]
 except Exception:_load_install_catalog();return sys.modules["ce_user_paths"].state_dir()
def _trace(result, traces, *, session_id: str | None = None):
 try:
  written = load_installer(checkout_root()).write_user_scope_trace(result, traces)
  if session_id:
   sp = _log() / f"install-trace-{session_id}.json"
   sp.parent.mkdir(parents=True, exist_ok=True)
   sp.write_text(json.dumps({"result": result, "trace": list(traces)}, sort_keys=True, default=str) + "\n", encoding="utf-8")
  return written
 except Exception:
  try:
   p=_log()/"install-trace.json"
   p.parent.mkdir(parents=True,exist_ok=True)
   text = json.dumps({"result":result,"trace":list(traces)},sort_keys=True,default=str)+"\n"
   p.write_text(text,encoding="utf-8")
   if session_id:
    (_log() / f"install-trace-{session_id}.json").write_text(text, encoding="utf-8")
   return p
  except Exception:return

def _bootstrap_data_and_state_roots() -> tuple[list[Path], list[Path]]:
    raw_home = next((os.environ.get(k, "").strip() for k in ("CHAOS_ENGINE_USER_HOME", "HOME", "USERPROFILE") if os.environ.get(k, "").strip()), "")
    home = Path(os.path.expandvars(os.path.expanduser(raw_home))) if raw_home else Path(os.path.expanduser("~"))
    xdg_data = os.environ.get("XDG_DATA_HOME", "").strip()
    xdg_state = os.environ.get("XDG_STATE_HOME", "").strip()
    local_app = os.environ.get("LOCALAPPDATA", "").strip()
    data_roots: list[Path] = []
    state_roots: list[Path] = []
    if os.name == "nt":
        data_roots.append(Path(local_app) / "chaos-engine" if local_app else home / "AppData" / "Local" / "chaos-engine")
        state_roots.append(Path(local_app) / "chaos-engine" / "state" if local_app else home / "AppData" / "Local" / "chaos-engine" / "state")
    elif sys.platform == "darwin":
        data_roots.append(home / "Library" / "Application Support" / "chaos-engine")
        state_roots.append(home / "Library" / "Application Support" / "chaos-engine" / "state")
    data_roots.append(Path(xdg_data) / "chaos-engine" if xdg_data else home / ".local" / "share" / "chaos-engine")
    state_roots.append(Path(xdg_state) / "chaos-engine" if xdg_state else home / ".local" / "state" / "chaos-engine")
    if os.environ.get("CHAOS_ENGINE_USER_DIR", "").strip():
        data_roots.insert(0, Path(os.environ["CHAOS_ENGINE_USER_DIR"].strip()))
    if os.environ.get("CHAOS_ENGINE_STATE_DIR", "").strip():
        state_roots.insert(0, Path(os.environ["CHAOS_ENGINE_STATE_DIR"].strip()))
    return data_roots, state_roots


def _bootstrap_find_or_install_py314() -> str | None:
    """Resolve or auto-provision managed Python 3.14+ via stdlib before failing floor (#906)."""
    data_roots, state_roots = _bootstrap_data_and_state_roots()

    cands: list[str] = []
    for st in [Path.cwd() / ".chaos-engine-state", *state_roots]:
        ptr = st / "hook-python"
        if ptr.is_file() and not ptr.is_symlink():
            try:
                raw = ptr.read_text(encoding="utf-8").strip()
                if raw:
                    cands.append(raw)
            except OSError:
                pass
    for dr in data_roots:
        for exe in ("python3.14", "python3", "python", "python.exe"):
            cands.append(str(dr / "bin" / exe))
        if (dr / "python").is_dir():
            for exe in ("python.exe", "python3", "python"):
                cands.extend(str(m) for m in sorted((dr / "python").rglob(exe)))
    for exe in ("python3.14", "python3", "python"):
        if w := shutil.which(exe):
            cands.append(w)

    def _usable(exe: str) -> bool:
        if not exe or "\\microsoft\\windowsapps\\" in exe.replace("/", "\\").lower() or not Path(exe).is_file():
            return False
        if os.path.realpath(exe) == os.path.realpath(sys.executable):
            return False
        try:
            r = subprocess.run([exe, "-c", "import sys; raise SystemExit(0 if sys.version_info >= (3, 14) else 1)"], capture_output=True, timeout=15, check=False)
            return r.returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False

    for cand in cands:
        if _usable(cand):
            return cand
    uv_bin = next((str(dr / "bin" / n) for dr in data_roots for n in ("uv.exe", "uv") if (dr / "bin" / n).is_file()), None) or shutil.which("uv")
    if uv_bin:
        try:
            if subprocess.run([uv_bin, "python", "install", "3.14", "--no-progress"], capture_output=True, timeout=300, check=False).returncode == 0:
                found = subprocess.run([uv_bin, "python", "find", "3.14"], capture_output=True, text=True, timeout=30, check=False)
                resolved = found.stdout.strip().splitlines()[0].strip() if found.returncode == 0 and found.stdout.strip() else ""
                if resolved and _usable(resolved):
                    for st in state_roots[:1]:
                        try:
                            st.mkdir(parents=True, exist_ok=True)
                            (st / "hook-python").write_text(resolved + "\n", encoding="utf-8")
                        except OSError:
                            pass
                    return resolved
        except (OSError, subprocess.SubprocessError):
            pass
    return None


def main() -> int:
    global _EXTERNAL_DERIVED_VERSION, _DERIVED_VERSION_FROM_STARTUP
    _EXTERNAL_DERIVED_VERSION = derived_version_override()
    _DERIVED_VERSION_FROM_STARTUP = False
    utf8_text_stream(sys.stdout)
    harden_stream_encoding(sys.stderr)
    if sys.version_info < MINIMUM_PYTHON:
        if __name__ == "__main__" and not os.environ.get("CHAOS_ENGINE_REEXEC_PY") and not os.environ.get("PYTEST_CURRENT_TEST"):
            py314 = _bootstrap_find_or_install_py314()
            if py314:
                os.environ["CHAOS_ENGINE_REEXEC_PY"] = os.path.realpath(py314)
                if os.name == "nt":
                    return int(subprocess.run([py314, *sys.argv], check=False).returncode)
                os.execv(py314, [py314, *sys.argv])  # nosec B606 - managed Python 3.14 + this argv
        sys.stderr.write(python_floor_message())
        return 2
    if os.environ.get("CHAOS_ENGINE_ARGV_ONLY") == "1":
        print(json.dumps(sys.argv[1:]))
        return 0
    args, extra = parser().parse_known_args()
    _options, config = _load_install_catalog()
    try:
        resolved = config.resolve_config(
            Path(args.project),
            args=args,
            explicit_config=getattr(args, "config_path", None),
        )
    except config.ConfigError as error:
        print(str(error), file=sys.stderr)
        return 1
    config.apply_namespace(args, resolved)
    config.announce(resolved)
    mode = str(resolved.values.get("instructions.mode") or "merge")
    mode_source = str(resolved.sources.get("instructions.mode") or "default")
    scope = str(resolved.values.get("install.scope") or "user")
    scope_source = str(resolved.sources.get("install.scope") or "default")
    migrate = bool(getattr(args, "migrate_to_user", False)) or bool(resolved.values.get("install.migrate_to_user"))
    overlay = (Path(args.project) / ".chaos-engine").is_dir()
    if scope_source == "default" and overlay and not migrate:
        scope = "project"
        print(
            _format_migrate_to_user_hint(getattr(args, "repository", None) or "AutomatestHQ/chaos-engine"),
            file=sys.stderr,
        )
    elif migrate:
        scope = "user"
        scope_source = "cli"
    elif overlay and scope == "user" and not getattr(args, "quiet", False) and not getattr(args, "json", False):
        print(
            "Note: unpinned .chaos-engine/ overlay present alongside user scope; "
            "run --migrate-to-user or `tool.py upgrade --scope project` if versions skew.",
            file=sys.stderr,
        )
    args._resolved_mode = mode
    args._resolved_scope = scope
    args._explicit_scope = scope_source != "default"
    args._user_scope = scope == "user" and (scope_source != "default" or migrate)
    args._user_scope_also = scope == "both" and scope_source != "default"
    if resolved.values.get("install.optimize") is False:
        os.environ["CHAOS_ENGINE_NO_OPTIMIZE"] = "1"
    if mode == "replace" and os.environ.get("CI") == "1":
        args.no_input = True
    if mode == "replace" and scope == "user" and scope_source == "default":
        scope = "project"
        args._resolved_scope = scope
        args._user_scope = False
        print(
            "Replace mode keeps project scope; pass --scope user only for merge installs.",
            file=sys.stderr,
        )
    if mode == "replace" and scope == "user":
        print("CE_MODE_SCOPE_CONFLICT", file=sys.stderr)
        return 2
    if (
        mode == "replace"
        and mode_source != "default"
        and not getattr(args, "dry_run", False)
        and not getattr(args, "no_input", False)
        and not sys.stdin.isatty()
    ):
        print("CE_MODE_REPLACE_NEEDS_YES", file=sys.stderr)
        return 2
    addons_requested, addons_removed, unknown = split_addon_flags(extra)
    if unknown:
        parser().parse_args()  # argparse reports the unrecognized arguments and exits
    if (
        args.interactive
        and not args.no_input
        and os.environ.get("CI") != "1"
        and not sys.stdin.isatty()
    ):
        print("a prompt is required. fix-next: pass --yes or --no-input", file=sys.stderr)
        return 2
    flag_env = apply_install_flags(args)
    post_install_code = 0
    reporter = InstallReporter()
    if getattr(args, "verbose", False):
        reporter.enable_verbose()
    if getattr(args, "consumer", False):
        os.environ["CHAOS_ENGINE_CONSUMER"] = "1"
    try:
        args.project = lift_consumer_project(Path(args.project))
        if args.from_bundle is not None:
            return _run_bundled_install(args)
        allow_non_proj = bool(getattr(args, "allow_non_project", False) or os.environ.get("CHAOS_ENGINE_ALLOW_NON_PROJECT") == "1")
        eff_scope = str(getattr(args, "_resolved_scope", "user") or "user")
        if not args._user_scope and eff_scope != "user":
            _pre_download_check_project(Path(args.project), scope=eff_scope, allow_non_project=allow_non_proj, enforce_markers=True)
        pinned = resolve_version_pin(args.repository, args.version_pin, urllib.request.urlopen)
        if pinned:
            args.branch = pinned
        bundle_options = {}
        for name in (
            "memory",
            "mempalace",
            "graphify",
            "ponytail",
            "caveman",
            "icm-architect",
        ):
            attr = name.replace("-", "_")
            if getattr(args, f"without_{attr}", False):
                bundle_options[f"without_{name}"] = True
            if getattr(args, f"with_{attr}", False):
                bundle_options[f"with_{name}"] = True
        result = install_latest(
            args.project,
            repository=args.repository,
            branch=args.branch,
            skip_tools=args.skip_tools or os.environ.get("CHAOS_ENGINE_SKIP_TOOLS") == "1",
            with_maven_tools=args.with_maven_tools,
            maven_tools_mode=args.maven_tools_mode or "native",
            distribution=args.distribution,
            interactive=args.interactive and os.environ.get("CHAOS_ENGINE_NO_INPUT") != "1",
            reporter=reporter,
            bundle_options=bundle_options,
            addons_requested=addons_requested,
            addons_removed=addons_removed,
            hosts=",".join(args.hosts) if args.hosts else None,
            install_args=args,
            check_project=not bool(getattr(args, "allow_non_project", False)),
        )
        user=isinstance(result,dict)and result.get("scope")=="user"
        if not user and isinstance(result,dict)and result.get("status")not in{"upgrade-skipped","upgrade-failed","dry-run","manifest-missing"}:
            if getattr(args,"_pack_post_install_done",False):
                post_install_code=int(getattr(args,"_pack_post_install_code",0))
            else:
                post_install_code=post_install_packs(args,result)
            offers=_run_framework_offers(Path(args.project).resolve())
            if isinstance(offers,dict):
                result["frameworkOffers"]=offers
        if user:_trace(result,reporter.traces)
        elif not(isinstance(result,dict)and result.get("status")in{"dry-run","manifest-missing"}):
            root=Path(args.project).resolve();write_install_trace(root,result,reporter.traces);record_install_source(root,args.repository,args.branch)
        want_dsl = bool(getattr(args, "build_dsl", False)) or os.environ.get("CHAOS_ENGINE_BUILD_DSL", "").strip().casefold() in {"1", "true", "yes"}
        if want_dsl and isinstance(result, dict) and result.get("status") not in {"upgrade-skipped", "upgrade-failed", "dry-run", "manifest-missing"}:
            proj_path = Path(args.project).resolve()
            if (proj_path / ".git").exists():
                try:
                    import importlib.util as _ilu
                    heal_cands: list[Path] = []
                    if isinstance(result.get("payload"), str) and result["payload"]:
                        heal_cands.append(Path(result["payload"]) / "runtime" / "chaosbrain_heal.py")
                    heal_cands.append(proj_path / ".chaos-engine" / "runtime" / "chaosbrain_heal.py")
                    for dr in _bootstrap_data_and_state_roots()[0]:
                        rcp = dr / "user-receipt.json"
                        if rcp.is_file():
                            try:
                                cmt = str(json.loads(rcp.read_text(encoding="utf-8")).get("commit", "")).strip()
                                if cmt:
                                    heal_cands.append(dr / "payload" / cmt / "runtime" / "chaosbrain_heal.py")
                            except (OSError, ValueError):
                                pass
                    heal_file = next((p for p in heal_cands if p.is_file()), None)
                    if heal_file is not None:
                        _sp = _ilu.spec_from_file_location("_ce_cb_heal_boot", heal_file)
                        if _sp is not None and _sp.loader is not None:
                            _cb_heal = _ilu.module_from_spec(_sp)
                            _prev = sys.modules.get(_sp.name)
                            sys.modules[_sp.name] = _cb_heal
                            try:
                                _sp.loader.exec_module(_cb_heal)
                            except BaseException:
                                if _prev is None:
                                    sys.modules.pop(_sp.name, None)
                                else:
                                    sys.modules[_sp.name] = _prev
                                raise
                            _cb_heal.probe_and_heal_pillars(proj_path, auto_heal=True)
                    else:
                        import runtime.chaosbrain_heal as _cb_heal
                        _cb_heal.probe_and_heal_pillars(proj_path, auto_heal=True)
                except Exception as exc:  # noqa: BLE001 - optional post-verify DSL step never fails core install
                    if not getattr(args, "quiet", False):
                        print(f"Note: --build-dsl deferred: {exc}", file=sys.stderr)
    except SyncKeepEdits as error:
        reporter.close()
        for path in error.paths:
            print(path, file=sys.stderr)
        print("fix-next: review those files, then rerun without --keep-edits", file=sys.stderr)
        sid = getattr(reporter, "session_id", None) or make_install_session_id()
        state_base = Path(getattr(reporter, "state_root", None) or (Path(args.project).resolve() / ".chaos-engine-state"))
        log_file = install_session_log_path(state_base, sid)
        try:
            log_file.parent.mkdir(parents=True, exist_ok=True)
            if not log_file.is_file():
                log_file.write_text("\n".join(str(p) for p in error.paths) + "\n", encoding="utf-8")
        except OSError:
            pass
        print(f"log: {log_file.resolve()}", file=sys.stderr)
        return 3
    except BaseException as error:
        if isinstance(error, SystemExit):
            raise
        if getattr(error, "exit_code", None) == 2 and hasattr(error, "fix_next"):
            reporter.close()
            sys.stderr.write(f"ChaosEngine: refused — {error}\nfix-next: {error.fix_next}\n")
            sys.stderr.flush()
            return 2
        if isinstance(error, KeyboardInterrupt):
            reporter.close()
            if stream_is_tty(sys.stderr):
                sys.stderr.write("\x1b]9;4;0\x07\r\x1b[2K\x1b[?25h")
            code_sig = getattr(error, "signal_exit_code", 130)
            msg = (
                "ChaosEngine: terminated (exit 143). Previous installation was restored.\n"
                if code_sig == 143
                else "ChaosEngine: interrupted (exit 130). Last verified generation was kept.\n"
            )
            sys.stderr.write(msg)
            sys.stderr.flush()
            return int(code_sig)
        user=_install_args_user_scope(args)
        root=None if user else Path(args.project).resolve()
        reporter.fail(one_line_cause(error, root=root))
        reporter.close()
        code = classify_install_error(error)
        failed=failed_install_result(error)
        sid = getattr(reporter, "session_id", None) or make_install_session_id()
        (_trace(failed, reporter.traces, session_id=sid) if user else write_install_trace(root, failed, reporter.traces, session_id=sid))
        emit_install_failure(code,error,args.repository,reporter=reporter,project=root)
        try:
            state_dir = _log() if user else (Path(args.project).resolve() / ".chaos-engine-state")
            log_file = install_session_log_path(state_dir, sid)
            if not log_file.is_file():
                log_file.parent.mkdir(parents=True, exist_ok=True)
                lines = [redact(f"[+{ended:.3f}] {message}", root=root) for ended, message in reporter.traces]
                if not lines:
                    lines = [redact(one_line_cause(error), root=root)]
                log_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
            print(f"log: {log_file.resolve()}", file=sys.stderr)
        except Exception:
            if not user:raise
        return 1
    finally:
        restore_install_flags(flag_env)
    reporter.close()
    if isinstance(result, dict):
        actions = list(getattr(download_source, "last_actions", []) or [])
        if actions and "summary" not in result:
            result = dict(result)
            result["summary"] = format_sync_counts(actions)
            result["sync"] = sync_counts(actions)
    isatty = getattr(sys.stdout, "isatty", None)
    stdout_tty = bool(isatty()) if callable(isatty) else True
    json_mode = bool(args.json) or os.environ.get("CHAOS_ENGINE_JSON") == "1"
    quiet_mode = bool(args.quiet) or os.environ.get("CHAOS_ENGINE_QUIET") == "1"
    want_json = json_mode or not stdout_tty
    if want_json:
        print(json.dumps(result, sort_keys=True))
    elif isinstance(result,dict)and result.get("scope")=="user"and result.get("status")=="installed"and not quiet_mode and not getattr(reporter,"summary_printed",False):
        print("Next:",file=sys.stderr)
        print(f"  1. {PLAIN_NEXT_HOST_LINE}",file=sys.stderr)
        if result.get("coexistence")=="project-wins":
            print("  2. This folder has .chaos-engine/. The project install wins over the user layer.",file=sys.stderr)
    elif not quiet_mode and not getattr(reporter, "summary_printed", False):
        detected_hosts = detect_install_hosts()
        any_agent = any(found for _host, _label, found in detected_hosts) or bool(
            isinstance(result, dict) and result.get("clients")
        )
        doctor_cli = "py -3 .chaos-engine/install.py" if os.name == "nt" else "python3 .chaos-engine/install.py"
        print("Next:", file=sys.stderr)
        if any_agent:
            print("  1. open a host and invoke `/chaos-engine`", file=sys.stderr)
            print("  2. doctor anytime", file=sys.stderr)
        else:
            print(
                "  1. No supported AI agent was detected. Install or open a supported host "
                "(Claude Code, Codex, Cursor, Grok, Gemini CLI, OpenCode, or Antigravity) in this project.",
                file=sys.stderr,
            )
            print(
                f"  2. Run `{doctor_cli} doctor --project .` to verify and register hosts once installed.",
                file=sys.stderr,
            )
    if isinstance(result, dict):
        status_val = result.get("status")
        doctor_status = (
            result.get("doctor", {}).get("status")
            if isinstance(result.get("doctor"), dict)
            else None
        )
        if status_val == "upgrade-failed":
            return 1
        if status_val == "upgrade-skipped" and doctor_status not in {None, "healthy"}:
            return 1
    return 1 if post_install_code else 0


def _rebind_shared_helpers() -> None:
    """Use runtime.common when the tree is present. A lone curl|bash file keeps its copies."""
    root = checkout_root()
    common = root / "runtime" / "common.py"
    if not common.is_file():
        common = root / "harness" / "runtime" / "common.py"
    if not common.is_file():
        return
    harness = root / "harness"
    if harness.is_dir() and str(harness) not in sys.path:
        sys.path.insert(0, str(harness))
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    from runtime.common import python_floor_message as _floor
    from runtime.common import runtime_module as _runtime_module
    from runtime.common import valid_branch as _valid_branch

    globals()["python_floor_message"] = _floor
    globals()["runtime_module"] = _runtime_module
    globals()["valid_branch"] = _valid_branch


_rebind_shared_helpers()


if __name__ == "__main__":
    raise SystemExit(main())
