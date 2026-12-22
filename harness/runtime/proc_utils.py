"""Cross-OS process liveness and tree termination helpers (#696).
Stdlib only. Avoids raw ``os.kill(pid, 0)`` / ``SIGTERM`` pitfalls on Windows
(where ``os.kill(pid, 0)`` terminates or raises and ``install_parts`` leaked
snapshots by hardcoding ``True``) and handles POSIX zombie states cleanly.
"""
from __future__ import annotations
import contextlib
import os
import shutil
import signal
import subprocess  # nosec B404 - fixed argv taskkill/ps only.
import sys
import time
from pathlib import Path
def unattended_env(base=None):
  from runtime.cob_crush import headless_env
  return headless_env(base)
def sanitize_terminal_display(text: str) -> str:
    raw = str(text or "")
    out: list[str] = []
    i = 0
    while i < len(raw):
        ch = raw[i]
        if ch == "\x1b":
            i += 1
            if i < len(raw) and raw[i] in "]P^_":
                i += 1
                while i < len(raw) and raw[i] not in "\x07\x1b":
                    i += 1
                if i < len(raw) and raw[i] == "\x07":
                    i += 1
                elif i < len(raw) and raw[i] == "\x1b" and i + 1 < len(raw) and raw[i + 1] == "\\":
                    i += 2
                continue
            if i < len(raw) and raw[i] == "[":
                i += 1
                while i < len(raw) and not ("@" <= raw[i] <= "~"):
                    i += 1
                i += 1
                continue
            i += 1
            continue
        code = ord(ch)
        if (code < 32 and ch not in "\t\n") or 0x7F <= code <= 0x9F:
            i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)
def _terminfo_present(name: str) -> bool:
    if not name:
        return False
    try:
        probe = subprocess.run(["infocmp", name], capture_output=True, timeout=2, check=False)  # nosec B603 B607
    except (OSError, subprocess.TimeoutExpired):
        return False
    return probe.returncode == 0
def term_fallback(term: str | None = None, *, terminfo_ok: bool | None = None) -> str:
    name = str(term if term is not None else os.environ.get("TERM") or "")
    missing = terminfo_ok is False or (terminfo_ok is None and not _terminfo_present(name))
    if missing or name in {"", "dumb", "xterm-ghostty"}:
        return "xterm-256color"
    return name
def python_safe_argv(args: list[str] | tuple[str, ...]) -> list[str]:
    return [sys.executable, "-P", *[str(a) for a in args]]
def python_safe_env(base: dict | None = None) -> dict:
    env = dict(os.environ if base is None else base)
    env["PYTHONSAFEPATH"] = "1"
    return env
_STILL_ACTIVE = 259
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_MAX_PID = 0x7FFFFFFF
_HOOK_DAEMON_MARKERS = ("hook_daemon", "hook-daemon")
def _coerce_pid(pid: object) -> int | None:
    if isinstance(pid, bool):
        return None
    try:
        number = int(pid)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if 0 < number <= _MAX_PID else None
def _read_proc_stat(pid: int, *, proc_root: Path | None = None) -> list[str]:
    if proc_root is None and os.name == "nt":
        return []
    try:
        proot = Path("/proc") if proc_root is None else Path(proc_root)
        stat = (proot / str(pid) / "stat").read_text(encoding="utf-8", errors="replace")
    except (OSError, NotImplementedError, TypeError):
        return []
    rparen = stat.rfind(")")
    if rparen < 0:
        return []
    return stat[rparen + 2 :].split()
def _win_process_creation_token(pid: int) -> str:
    """Return Windows process creation FILETIME token via kernel32, or ''."""
    if os.name != "nt":
        return ""
    try:
        import ctypes
        from ctypes import wintypes
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        kernel32.GetProcessTimes.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(wintypes.FILETIME),
            ctypes.POINTER(wintypes.FILETIME),
            ctypes.POINTER(wintypes.FILETIME),
            ctypes.POINTER(wintypes.FILETIME),
        ]
        kernel32.GetProcessTimes.restype = wintypes.BOOL
        handle = kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return ""
        try:
            creation = wintypes.FILETIME()
            exit_t = wintypes.FILETIME()
            kernel_t = wintypes.FILETIME()
            user_t = wintypes.FILETIME()
            if kernel32.GetProcessTimes(
                handle,
                ctypes.byref(creation),
                ctypes.byref(exit_t),
                ctypes.byref(kernel_t),
                ctypes.byref(user_t),
            ):
                stamp = (int(creation.dwHighDateTime) << 32) | int(creation.dwLowDateTime)
                return f"win:{stamp}" if stamp > 0 else ""
        finally:
            kernel32.CloseHandle(handle)
    except Exception:
        return ""
    return ""
def _win_process_image(pid: int) -> str:
    """Return lowercase executable path for Windows *pid*, or ''."""
    if os.name != "nt":
        return ""
    try:
        import ctypes
        from ctypes import wintypes
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        kernel32.QueryFullProcessImageNameW.argtypes = [
            wintypes.HANDLE,
            wintypes.DWORD,
            wintypes.LPWSTR,
            ctypes.POINTER(wintypes.DWORD),
        ]
        kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
        handle = kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return ""
        try:
            size = wintypes.DWORD(32768)
            buf = ctypes.create_unicode_buffer(size.value)
            if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                return str(buf.value or "").strip()
        finally:
            kernel32.CloseHandle(handle)
    except Exception:
        return ""
    return ""
def pid_start_token(pid: object, *, proc_root: Path | None = None) -> str:
    """Return kernel process start-time fingerprint when available (guards against PID recycling)."""
    number = _coerce_pid(pid)
    if number is None:
        return ""
    if proc_root is None and os.name == "nt":
        return _win_process_creation_token(number)
    fields = _read_proc_stat(number, proc_root=proc_root)
    if len(fields) >= 20 and fields[19].isdigit():
        return f"proc:{fields[19]}"
    return ""
def _parent_pid(pid: int, *, proc_root: Path | None = None) -> int | None:
    fields = _read_proc_stat(pid, proc_root=proc_root)
    if len(fields) >= 2:
        return _coerce_pid(fields[1])
    if proc_root is None and os.name != "nt":
        ps = shutil.which("ps")
        if ps:
            with contextlib.suppress(OSError, subprocess.TimeoutExpired):
                res = subprocess.run(  # nosec B603 - fixed ps argv.
                    [ps, "-o", "ppid=", "-p", str(pid)],
                    capture_output=True,
                    text=True,
                    timeout=1.5,
                    check=False,
                )
                if res.returncode == 0:
                    return _coerce_pid((res.stdout or "").strip())
    return None
def _ancestor_pids(*, proc_root: Path | None = None) -> set[int]:
    """Return self, parent, and reachable ancestor PIDs so cleanup never signals the caller tree."""
    ancestors: set[int] = set()
    self_pid = _coerce_pid(os.getpid())
    if self_pid is not None:
        ancestors.add(self_pid)
    ppid = _coerce_pid(os.getppid())
    if ppid is not None:
        ancestors.add(ppid)
    cur = ppid if ppid is not None else self_pid
    for _ in range(64):
        if cur is None or cur <= 1:
            break
        parent = _parent_pid(cur, proc_root=proc_root)
        if parent is None or parent in ancestors:
            break
        ancestors.add(parent)
        cur = parent
    return ancestors
def process_cmdline(pid: object, *, proc_root: Path | None = None) -> str:
    """Return space-joined command line for *pid*, or empty string when unavailable."""
    number = _coerce_pid(pid)
    if number is None:
        return ""
    if proc_root is None and os.name == "nt":
        return _win_process_image(number)
    try:
        proot = Path("/proc") if proc_root is None else Path(proc_root)
        raw = (proot / str(number) / "cmdline").read_bytes()
        text = raw.replace(b"\x00", b" ").decode("utf-8", errors="replace").strip()
        if text:
            return text
    except (OSError, NotImplementedError, TypeError):
        pass
    if proc_root is None and os.name != "nt":
        ps = shutil.which("ps")
        if ps:
            with contextlib.suppress(OSError, subprocess.TimeoutExpired):
                res = subprocess.run(  # nosec B603 - fixed ps argv.
                    [ps, "-o", "command=", "-p", str(number)],
                    capture_output=True,
                    text=True,
                    timeout=1.5,
                    check=False,
                )
                if res.returncode == 0:
                    return (res.stdout or "").strip()
    return ""
def is_protected_pid(
    pid: object,
    *,
    pgid: int | None = None,
    proc_root: Path | None = None,
) -> bool:
    """True when *pid* (or *pgid*) targets self, an ancestor, or the caller's process group."""
    number = _coerce_pid(pid)
    if number is None:
        return True
    if number in _ancestor_pids(proc_root=proc_root):
        return True
    if os.name != "nt":
        with contextlib.suppress(OSError):
            caller_pgrp = os.getpgrp()
            if pgid is not None and pgid == caller_pgrp:
                return True
            if number == caller_pgrp:
                return True
    return False
def process_matches_daemon(
    pid: object,
    *,
    markers: tuple[str, ...] = _HOOK_DAEMON_MARKERS,
    expected_start_token: str = "",
    proc_root: Path | None = None,
) -> bool:
    """Verify *pid* is an alive, non-ancestor hook-daemon worker (guards against PID reuse)."""
    number = _coerce_pid(pid)
    if number is None or is_protected_pid(number, proc_root=proc_root):
        return False
    if proc_root is None:
        if not pid_alive(number):
            return False
    elif not (Path(proc_root) / str(number)).is_dir():
        return False
    if expected_start_token:
        actual_token = pid_start_token(number, proc_root=proc_root)
        if actual_token != expected_start_token:
            return False
    if proc_root is None and os.name == "nt":
        image = _win_process_image(number).casefold()
        base = os.path.basename(image)
        if not expected_start_token and "python" not in base and "hook_daemon" not in image:
            return False
        if image and "python" not in base and "hook_daemon" not in image and "chaos" not in image:
            return False
        return True
    cmdline = process_cmdline(number, proc_root=proc_root)
    if not cmdline or not any(marker in cmdline for marker in markers):
        return False
    return True
def _posix_zombie(pid: int) -> bool:
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return stat.rsplit(")", 1)[-1].split()[:1] == ["Z"]
def _windows_pid_alive(pid: int) -> bool:  # pragma: no cover - Windows only
    if sys.platform != "win32" or not (0 < pid <= _MAX_PID):
        return False
    try:
        import ctypes
        import ctypes.wintypes
    except ImportError:
        return False
    dll_factory = getattr(ctypes, "WinDLL", None)
    if dll_factory is None:
        return True
    kernel32 = dll_factory("kernel32", use_last_error=True)
    kernel32.OpenProcess.argtypes = [
        ctypes.wintypes.DWORD,
        ctypes.wintypes.BOOL,
        ctypes.wintypes.DWORD,
    ]
    kernel32.OpenProcess.restype = ctypes.wintypes.HANDLE
    kernel32.GetExitCodeProcess.argtypes = [
        ctypes.wintypes.HANDLE,
        ctypes.POINTER(ctypes.wintypes.DWORD),
    ]
    kernel32.GetExitCodeProcess.restype = ctypes.wintypes.BOOL
    kernel32.CloseHandle.argtypes = [ctypes.wintypes.HANDLE]
    kernel32.CloseHandle.restype = ctypes.wintypes.BOOL
    try:
        handle = kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    except ( ctypes.ArgumentError, OverflowError, OSError, SystemError ):
        return False
    if not handle:
        return ctypes.get_last_error() == 5  # ERROR_ACCESS_DENIED => process exists
    code = ctypes.wintypes.DWORD(0)
    try:
        ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
    finally:
        kernel32.CloseHandle(handle)
    return bool(ok) and code.value == _STILL_ACTIVE
def pid_alive(pid: object) -> bool:
    """Return True while *pid* is an active non-zombie process."""
    number = _coerce_pid(pid)
    if number is None:
        return False
    if os.name == "nt":
        return _windows_pid_alive(number)
    try:
        os.kill(number, 0)
    except (ProcessLookupError, OverflowError):
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return not _posix_zombie(number)
def _signal_posix(
    pid: int,
    sig: int,
    *,
    tree: bool,
    pgid: int | None,
    proc_root: Path | None = None,
) -> None:
    if pid in _ancestor_pids(proc_root=proc_root):
        return
    caller_pgrp = -1
    with contextlib.suppress(OSError):
        caller_pgrp = os.getpgrp()
    if pgid and pgid > 1 and pgid != caller_pgrp:
        with contextlib.suppress(ProcessLookupError, PermissionError, OSError, OverflowError):
            os.killpg(pgid, sig)
    elif tree and pid != caller_pgrp:
        with contextlib.suppress(ProcessLookupError, PermissionError, OSError, OverflowError):
            if os.getpgid(pid) == pid and pid != caller_pgrp:
                os.killpg(pid, sig)
    if pid != caller_pgrp:
        with contextlib.suppress(ProcessLookupError, PermissionError, OSError, OverflowError):
            os.kill(pid, sig)
def terminate_process(
    pid: object,
    *,
    tree: bool = True,
    pgid: int | None = None,
    timeout: float = 2.0,
    force: bool = False,
    proc_root: Path | None = None,
) -> bool:
    """Terminate *pid* (and optionally its process tree) across Windows and POSIX."""
    number = _coerce_pid(pid)
    if number is None or number in _ancestor_pids(proc_root=proc_root):
        return False
    if os.name == "nt":
        taskkill = shutil.which("taskkill")
        if not taskkill:
            return not pid_alive(number)
        argv = [taskkill, "/PID", str(number)]
        if tree:
            argv.append("/T")
        if force:
            argv.append("/F")
        with contextlib.suppress(OSError, subprocess.TimeoutExpired):
            subprocess.run(argv, capture_output=True, check=False, timeout=max(1.0, float(timeout) + 5.0))  # nosec B603
        if not force and timeout > 0 and pid_alive(number):
            deadline = time.monotonic() + float(timeout)
            while time.monotonic() < deadline and pid_alive(number):
                time.sleep(0.05)
            if pid_alive(number):
                force_argv = [taskkill, "/PID", str(number), *(["/T"] if tree else []), "/F"]
                with contextlib.suppress(OSError, subprocess.TimeoutExpired):
                    subprocess.run(force_argv, capture_output=True, check=False, timeout=5.0)  # nosec B603
        return not pid_alive(number)
    if is_protected_pid(number, pgid=pgid, proc_root=proc_root):
        return False
    sig = signal.SIGKILL if force else signal.SIGTERM
    _signal_posix(number, sig, tree=tree, pgid=pgid, proc_root=proc_root)
    if force or timeout <= 0:
        return not pid_alive(number)
    deadline = time.monotonic() + float(timeout)
    while time.monotonic() < deadline:
        if not pid_alive(number):
            return True
        time.sleep(0.05)
    _signal_posix(number, signal.SIGKILL, tree=tree, pgid=pgid, proc_root=proc_root)
    short_wait = time.monotonic() + 0.5
    while time.monotonic() < short_wait and pid_alive(number):
        time.sleep(0.02)
    return not pid_alive(number)
def apply_task_write_guard(task_dir: Path | str, *, enabled: bool | None = None) -> dict:
    from runtime.lease_peer import guard_task_writes
    active = (os.environ.get("CHAOS_ENGINE_LANDLOCK_SELF", "").strip() == "1") if enabled is None else bool(enabled)
    return guard_task_writes(str(task_dir), enabled=active)
