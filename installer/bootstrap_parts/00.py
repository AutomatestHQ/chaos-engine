#!/usr/bin/env python3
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


def _is_link_or_junction(path: Path) -> bool:
    try:
        if path.is_symlink():
            return True
        is_j = getattr(path, "is_junction", None)
        return bool(callable(is_j) and is_j())
    except OSError:
        return True


def _resolve_user_state_dir_aligned() -> Path:
    ce_state = os.environ.get("CHAOS_ENGINE_STATE_DIR", "").strip()
    if ce_state:
        return Path(os.path.expandvars(os.path.expanduser(ce_state)))
    user_home_ov = os.environ.get("CHAOS_ENGINE_USER_HOME", "").strip()
    home = Path(os.path.expandvars(os.path.expanduser(user_home_ov))) if user_home_ov else Path(os.path.expanduser("~"))
    if os.name == "nt":
        local = os.environ.get("LOCALAPPDATA", "").strip()
        root = Path(os.path.expandvars(os.path.expanduser(local))) if local else home / "AppData" / "Local"
        return root / "chaos-engine" / "state"
    if sys.platform == "darwin":
        return home / "Library" / "Application Support" / "chaos-engine" / "state"
    xdg = os.environ.get("XDG_STATE_HOME", "").strip()
    root = Path(os.path.expandvars(os.path.expanduser(xdg))) if xdg else home / ".local" / "state"
    return root / "chaos-engine"


def _safe_write_failure_file(path: Path, text: str, *, stop: Path | None = None) -> None:
    import secrets as _secrets
    cur = Path(os.path.abspath(str(path)))
    lim = Path(os.path.abspath(str(stop))) if stop is not None else None
    for _ in range(32):
        if lim is not None and cur == lim: break
        if _is_link_or_junction(cur): raise PermissionError(f"Refusing symlink/junction path: {cur}")
        if cur.parent == cur: break
        cur = cur.parent
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}.{_secrets.token_hex(6)}")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh: fh.write(text)
    except BaseException:
        try: tmp.unlink()
        except OSError: pass
        raise
    os.replace(tmp, path)


def write_failure_artifacts(
    project: Path,
    reporter: InstallReporter | None,
    error: BaseException,
    *,
    scope: str | None = None,
) -> tuple[str, str]:
    """Write console and doctor copies under .chaos-engine-state/ (or user state dir when scope=user).

    The filed issue already contains the redacted text. These files are the
    local copy, not something the operator has to attach.
    """
    eff_scope = scope or getattr(reporter, "scope", None) or os.environ.get("CHAOS_ENGINE_SCOPE", "")
    if str(eff_scope).strip().lower() == "user":
        state = _resolve_user_state_dir_aligned() / "failures"
    else:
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
    _safe_write_failure_file(state / "install-console.log", console_body, stop=state.parent)
    sid = getattr(reporter, "session_id", None) if reporter is not None else None
    if isinstance(sid, str) and sid:
        log_path = install_session_log_path(state, sid)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        _safe_write_failure_file(log_path, console_body, stop=state.parent)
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
    _safe_write_failure_file(state / "doctor-failure.json", doctor_body, stop=state.parent)
    if str(eff_scope).strip().lower() == "user":
        return (
            str(state / "install-console.log"),
            str(state / "doctor-failure.json"),
        )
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
_TRUECOLOR_TERM_PROGRAMS = frozenset({"vscode", "warpterminal", "alacritty", "hyper", "tabby", "rio", "contour", "konsole", "ghostty", "wezterm", "iterm.app"})
def _is_truecolor_env(environ) -> bool:
    ct = (environ.get("COLORTERM") or "").casefold()
    if "truecolor" in ct or "24bit" in ct or bool(environ.get("WT_SESSION")) or bool(environ.get("KONSOLE_VERSION")):
        return True
    vte = (environ.get("VTE_VERSION") or "").strip()
    return (vte.isascii() and vte.isdigit() and int(vte) >= 5000) or (environ.get("TERM_PROGRAM") or "").casefold() in _TRUECOLOR_TERM_PROGRAMS
def color_level(environ=None, *, enabled: bool) -> str:
    """``none``, ``16``, ``256``, or ``truecolor``."""
    if not enabled:
        return "none"
    environ = _environ(environ)
    if _is_truecolor_env(environ):
        return "truecolor"
    if "256color" in (environ.get("TERM") or ""):
        return "256"
    return "16"
# >>> generated: brand_mark
# Scan of docs/brand/symbol-primary.svg (caliber-v1). Regenerate: python3 scripts/ci/render_brand_mark.py --write
BRAND_MARK_WIDE = (
    ('   ▄██████ ███▄  ', '           cccc  '),
    (' ▄████████ █████▄', '           cccccc'),
    ('████▀        ████', '             cccc'),
    ('████   ▄██▄      ', '       cccc      '),
    ('████   █████     ', '       ccccc     '),
    ('████   ▀██▀      ', '       cccc      '),
    ('████▄        ████', '                 '),
    (' ▀██████████████▀', '                 '),
    ('   ▀██████████▀  ', '                 '),
)
BRAND_MARK_STACK = (
    ('   ▄██████ ███▄  ', '           cccc  '),
    (' ▄████████ █████▄', '           cccccc'),
    ('████▀        ████', '             cccc'),
    ('████   ▄██▄      ', '       cccc      '),
    ('████   █████     ', '       ccccc     '),
    ('████   ▀██▀      ', '       cccc      '),
    ('████▄        ████', '                 '),
    (' ▀██████████████▀', '                 '),
    ('   ▀██████████▀  ', '                 '),
)
# Wordmark scan of docs/brand/lockup-light.svg. Strokes are steel, not garnet.
BRAND_WORDMARK_WIDE = (
    ('█▀▀▀ ▐▌ ▐▌  ▐▛█▖ ▐▛▀▀█▌▐▛▀▀▀   ▐▛▀▀▘ █▙ ▐▌ █▀▀▀▘ █ ▐█▖▐█ ▐▛▀▀', '                                                             '),
    ('█    ▐███▌ ▗█▙█▙ ▐▌  ▐▌▝███▙   ▐███  █▜▙▟▌ █ ▄▄▖ █ ▐▛█▟█ ▐███', '                                                             '),
    ('█▄▄▄ ▐▌ ▐▌ ▟▌  █▖▐▙▄▄█▌▗▄▄▟█   ▐▙▄▄▖ █ ▀█▌ █▄▄▟▌ █ ▐▌▝██ ▐▙▄▄', '                                                             '),
)
BRAND_WORDMARK_ROW = 3
# <<< generated: brand_mark
# Cyber Garnet #C4162A (Caliber v2.0). Truecolor uses RGB; 256-color uses 160; 16-color uses ANSI red.
CYBERNETIC_RED = "\x1b[38;2;196;22;42m"
CYBER_GARNET = CYBERNETIC_RED
ANSI_256_RED = "\x1b[38;5;160m"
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
    if vte.isascii() and vte.isdigit() and int(vte) >= 5000:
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


def _ce_ui_is_link(p: Path) -> bool: return p.is_symlink() or bool(getattr(p, "is_junction", lambda: False)())
_CE_UI_MOD_CACHE: dict[tuple[str, str], object] = {}
def _load_sibling_runtime_mod(mod_name: str, filename: str):
    import importlib.util, stat as _s
    roots = [Path(s) for s in (globals().get("_CE_UI_SOURCE_ROOT"),) if isinstance(s, (str, Path))]
    if callable(cr := globals().get("checkout_root")):
        try: roots.append(Path(cr()))
        except Exception: pass
    here = Path(__file__).parent
    for base, path in ((here, here / filename), *((r, r / s / filename) for r in roots for s in ("harness/runtime", "runtime"))):
        try:
            if _ce_ui_is_link(base) or _ce_ui_is_link(path): continue
            rel = path.relative_to(base)
            if any(_ce_ui_is_link(base.joinpath(*rel.parts[:i])) for i in range(1, len(rel.parts) + 1)): continue
            st = path.lstat()
            if not _s.S_ISREG(st.st_mode): continue
            rb, rp = base.resolve(), path.resolve()
            if not rp.is_relative_to(rb): continue
            key = (mod_name, f"{rp}:{st.st_dev}:{st.st_ino}:{st.st_mtime_ns}:{st.st_size}")
            if key in _CE_UI_MOD_CACHE: return _CE_UI_MOD_CACHE[key]
            sp = importlib.util.spec_from_file_location(mod_name, rp)
            if sp is None or sp.loader is None: continue
            mod, prev = importlib.util.module_from_spec(sp), sys.modules.get(mod_name)
            sys.modules[mod_name] = mod
            try: sp.loader.exec_module(mod)
            except BaseException:
                if prev is None: sys.modules.pop(mod_name, None)
                else: sys.modules[mod_name] = prev
                raise
            finally:
                if prev is None: sys.modules.pop(mod_name, None)
                else: sys.modules[mod_name] = prev
            _CE_UI_MOD_CACHE[key] = mod; return mod
        except OSError: continue
    return None
def _load_hidpi_module():
    try: from runtime import ce_ui_hidpi as m; return m
    except Exception: return _load_sibling_runtime_mod("_ce_ui_hidpi_inline", "ce_ui_hidpi.py")
def load_hidpi_caps(*, environ: dict[str, str] | None = None, probe: bool = False):
    try: from runtime.ce_ui_ignition import detect_display_caps as fn
    except Exception:
        fn = getattr(_load_sibling_runtime_mod("_ce_ui_ignition_inline", "ce_ui_ignition.py"), "detect_display_caps", None)
        if not callable(fn): return None
    return fn(environ=environ, probe=probe)

CALIBER_GEOMETRY = "caliber-v1"
CALIBER_PALETTE = {"bg": "#FFFFFF", "titanium": "#526378", "navy": "#00335C", "garnet": "#C4162A"}
CALIBER_SYNC_BEGIN, CALIBER_SYNC_END = "\x1b[?2026h", "\x1b[?2026l"
_CALIBER_PNG_B64 = "iVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAIAAAD8GO2jAAAAnUlEQVR42u3WsQ2AMAwEwJ+CIWjZhJqOJRiQvSBlBMn7cQyiSOSO8IeIjcDx8kIH/g7M61asdGkfxlRNQC09B0wDjvQLwA040u8AMeBILwI1A0p67ekUwwb4GbYC8XPAAbE1nYDYNs5PhdgzNoBpyes7IOwVESDmkDkQ0KYXwDTMzTZADGUnlNvEejAHUels0ELSjUluT+//RR0IWSfIVOxdc7fnIwAAAABJRU5ErkJggg=="
_CALIBER_QUAD_FG = {"t": "\x1b[38;2;82;99;120m", "n": "\x1b[38;2;0;51;92m", "g": CYBERNETIC_RED}
_CALIBER_QUAD_GRID = (
    ("                 ", "                 "),
    ("     ▄▄▄▄▖▄▖     ", "     tttttgg     "),
    ("   ▄█████▌██▙▖   ", "   tttttttgggg   "),
    ("   ██▌  ▄▖ ▀▀▘   ", "   ttt  gg ggg   "),
    ("   ▄▄▖ ███▌      ", "   nnn gggg      "),
    ("   ██▌  ▀▘ ▄▄▖   ", "   nnn  gg nnn   "),
    ("   ▀████████▛▘   ", "   nnnnnnnnnnn   "),
    ("     ▀▀▀▀▀▀▘     ", "     nnnnnnn     "),
    ("                 ", "                 "),
)


def _caliber_dark_bg(environ=None) -> bool:
    e = _environ(environ); t = (e.get("CHAOS_ENGINE_THEME") or "").strip().casefold()
    if t in {"light", "dark"}: return t == "dark"
    b = (e.get("COLORFGBG") or "").rsplit(";", 1)[-1].strip()
    return not (b.isascii() and b.isdigit() and (int(b) == 7 or 9 <= int(b) <= 15))
def detect_caliber_hidpi_tier(environ=None, *, tty: bool = False, probe: bool = False) -> int:
    env = _environ(environ)
    force_tty = env.get("CHAOS_ENGINE_FORCE_TTY") == "1" and env.get("CHAOS_ENGINE_QUIET") != "1" and env.get("CHAOS_ENGINE_JSON") != "1"
    eff_tty = True if force_tty else tty
    if not eff_tty or not terminal_color_enabled(tty=eff_tty, environ=env) or env.get("CI") or env.get("CHAOS_ENGINE_JSON") == "1" or env.get("CHAOS_ENGINE_QUIET") == "1": return 5
    if (caps := load_hidpi_caps(environ=env, probe=probe)) is not None: return int(caps.tier)
    tm, term, prog = bool(env.get("TMUX")), (env.get("TERM") or "").casefold(), (env.get("TERM_PROGRAM") or "").casefold()
    if not tm and (env.get("KITTY_WINDOW_ID") or "kitty" in term or prog == "ghostty"): return 1
    if not tm and prog in {"iterm.app", "wezterm"}: return 2
    if "sixel" in term or prog == "mlterm": return 3
    return 4 if _is_truecolor_env(env) else 5
def render_caliber_hidpi_emblem(*, tier: int = 4, environ=None, dark_bg: bool | None = None) -> list[str]:
    hidpi = _load_hidpi_module()
    if hidpi is not None:
        if tier == 1: return [hidpi.render_kitty()]
        if tier == 2: return [hidpi.render_iterm2()]
        if tier == 3: return [hidpi.render_sixel()]
        if tier == 4: return hidpi.render_quadrant24(environ=environ, dark_bg=dark_bg).splitlines()
    if tier == 1: return [f"\x1b_Ga=T,f=100,t=d,q=2,C=1,c=9,m=0;{_CALIBER_PNG_B64}\x1b\\"]
    if tier == 2: return [f"\x1b]1337;File=inline=1;width=9;size=214;preserveAspectRatio=1:{_CALIBER_PNG_B64}\x07"]
    if tier == 3: return ["\x1bP0;1;q#0;2;100;100;100#1;2;32;39;47#2;2;0;20;36#3;2;77;9;16#0!32~-#1!10~#2!12~#3!10~\x1b\\"]
    if tier == 4:
        bg = "" if (_caliber_dark_bg(environ) if dark_bg is None else dark_bg) else "\x1b[48;2;255;255;255m"
        return ["".join(f"{bg}{_CALIBER_QUAD_FG[m]}{g}\x1b[0m" if m in _CALIBER_QUAD_FG else (f"{bg}{g}\x1b[0m" if bg else g) for g, m in zip(gs, ms)) for gs, ms in _CALIBER_QUAD_GRID]
    return paint_mark_lines(BRAND_MARK_WIDE, level="none")
def caliber_osc94_progress(percent: int | None = None, *, enabled: bool = False) -> str:
    return "" if not enabled else ("\x1b]9;4;0\x07" if percent is None else f"\x1b]9;4;1;{max(0, min(100, int(percent)))}\x07")
def caliber_sync_wrap(frame: str, *, enabled: bool = False) -> str:
    return f"{CALIBER_SYNC_BEGIN}{frame}{CALIBER_SYNC_END}" if enabled else frame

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

