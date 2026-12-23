#!/usr/bin/env python3
"""Universal bounded subprocess runner for hooked hosts and hookless bots (#1225)."""
from __future__ import annotations
import collections, contextlib, json, math, os, secrets, select, signal, subprocess, sys, threading, time
from pathlib import Path

DEFAULT_TIMEOUT_SECONDS = 300.0
TIMEOUT_EXIT_CODE = 124
_TAIL_BYTES = 2048
_HEARTBEAT_INTERVAL_S = 2.0
NONINTERACTIVE_ENV: dict[str, str] = {
    "CI": "1",
    "CHAOS_ENGINE_NONINTERACTIVE": "1",
    "GIT_TERMINAL_PROMPT": "0",
    "DEBIAN_FRONTEND": "noninteractive",
    "PIP_NO_INPUT": "1",
    "NPM_CONFIG_YES": "true",
}


def _load_liveness():
    try:
        from runtime import liveness
        return liveness
    except ImportError:
        rt_dir = str(Path(__file__).resolve().parent)
        if rt_dir not in sys.path:
            sys.path.insert(0, rt_dir)
        import liveness
        return liveness


def _resolve_session_id(explicit: str) -> str:
    if explicit.strip():
        return explicit.strip()
    try:
        from runtime import user_paths
        if sid := user_paths.resolve_env_session_id():
            return sid
    except Exception:
        pass
    return f"run-{os.getpid()}"


def _kill_process_group(proc: subprocess.Popen, pgid: int) -> None:
    if os.name == "nt":  # pragma: no cover - Windows only
        with contextlib.suppress(OSError, subprocess.TimeoutExpired):
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], stdin=subprocess.DEVNULL, capture_output=True, timeout=5.0, check=False)  # nosec B603 B607
        return
    if pgid > 1:
        with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
            os.killpg(pgid, signal.SIGTERM)
    deadline = time.monotonic() + 0.4
    wait_ev = threading.Event()
    while time.monotonic() < deadline and proc.poll() is None:
        wait_ev.wait(0.02)
    if pgid > 1:
        with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
            os.killpg(pgid, signal.SIGKILL)
    with contextlib.suppress(OSError, subprocess.TimeoutExpired):
        proc.wait(timeout=1.0)


def _valid_pos_finite(val: object) -> bool:
    return not isinstance(val, bool) and isinstance(val, (int, float)) and math.isfinite(float(val)) and float(val) > 0


def _format_tail(chunks: collections.deque[bytes]) -> str:
    return b"".join(chunks)[-_TAIL_BYTES:].decode("utf-8", errors="replace").replace("\r", " ").strip()


def run_bounded(
    command: list[str],
    *,
    timeout_s: float = DEFAULT_TIMEOUT_SECONDS,
    idle_timeout_s: float | None = None,
    tty: bool = False,
    session_id: str = "",
    project: Path | None = None,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
) -> int:
    if not command:
        print("usage: tool.py run --timeout S [--idle-timeout S] [--tty] [--session-id ID] -- CMD...", file=sys.stderr)
        return 2
    if not _valid_pos_finite(timeout_s):
        print("run: --timeout must be a positive finite number", file=sys.stderr)
        return 2
    if idle_timeout_s is not None and not _valid_pos_finite(idle_timeout_s):
        print("run: --idle-timeout must be a positive finite number", file=sys.stderr)
        return 2
    lv = _load_liveness()
    proj = lv.resolve_project(project)
    sid = _resolve_session_id(session_id)
    host = os.environ.get("CHAOS_ENGINE_HOST", "").strip() or "hookless"
    child_env = dict(os.environ if env is None else env)
    if not tty:
        child_env.update(NONINTERACTIVE_ENV)
    run_cookie = secrets.token_hex(16)
    child_env["CE_RUN_COOKIE"] = run_cookie
    kw: dict[str, object] = {
        "cwd": str(cwd) if cwd is not None else None, "env": child_env,
        "stdin": None if tty else subprocess.DEVNULL,
        "stdout": subprocess.PIPE, "stderr": subprocess.PIPE, "bufsize": 0,
    }
    if os.name == "nt":  # pragma: no cover - Windows only
        kw["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
    else:
        kw["start_new_session"] = True
    try:
        proc = subprocess.Popen(command, **kw)  # nosec B603 - explicit operator argv, no shell.
    except FileNotFoundError as exc:
        print(f"[ce-run] error=not_found cmd={command[0]!r} detail={exc}", file=sys.stderr)
        return 127
    except OSError as exc:
        print(f"[ce-run] error=exec_failed cmd={command[0]!r} detail={exc}", file=sys.stderr)
        return 126
    pgid = proc.pid
    if os.name != "nt":
        with contextlib.suppress(OSError):
            pgid = os.getpgid(proc.pid)
    start_mono = time.monotonic()
    lock = threading.Lock()
    stop_ev = threading.Event()
    stop_pump = threading.Event()
    sigterm_hit = False
    prev_sigterm = None
    install_sigterm = threading.current_thread() is threading.main_thread() and hasattr(signal, "SIGTERM")

    def _on_sigterm(_signum, _frame) -> None:
        nonlocal sigterm_hit
        sigterm_hit = True
        stop_ev.set()

    if install_sigterm:
        prev_sigterm = signal.getsignal(signal.SIGTERM)
        signal.signal(signal.SIGTERM, _on_sigterm)
    state = {"last_out": start_mono, "last_hb": start_mono, "tail_sz": 0}
    tail: collections.deque[bytes] = collections.deque()
    lv.record_heartbeat(proj, sid, event="run:start", host=host, in_flight_tool="run", cmd_preview=" ".join(command)[:120], timeout_s=timeout_s, pgid=pgid, pid=proc.pid, owner=lv.OWNER_TAG, start_token=lv.pid_start_token(pgid), run_cookie=run_cookie, status="running")

    def _pump(pipe, sink) -> None:
        if pipe is None:
            return
        fd = pipe.fileno()
        while True:
            if os.name != "nt":
                try:
                    ready, _, _ = select.select([fd], [], [], 0.05)
                except (OSError, ValueError):
                    break
                if not ready:
                    if stop_pump.is_set():
                        break
                    continue
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            with contextlib.suppress(OSError, ValueError):
                sink.write(chunk)
                sink.flush()
            now_m, need_hb = time.monotonic(), False
            with lock:
                state["last_out"] = now_m
                tail.append(chunk)
                state["tail_sz"] += len(chunk)
                while state["tail_sz"] > _TAIL_BYTES and len(tail) > 1:
                    state["tail_sz"] -= len(tail.popleft())
                if now_m - state["last_hb"] >= _HEARTBEAT_INTERVAL_S:
                    state["last_hb"] = now_m
                    need_hb = True
            if need_hb:
                lv.record_heartbeat(proj, sid, event="run:output", status="running")

    t_out = threading.Thread(target=_pump, args=(proc.stdout, getattr(sys.stdout, "buffer", sys.stdout)), daemon=True)
    t_err = threading.Thread(target=_pump, args=(proc.stderr, getattr(sys.stderr, "buffer", sys.stderr)), daemon=True)
    t_out.start()
    t_err.start()
    status = "done"
    try:
        while proc.poll() is None:
            if sigterm_hit:
                status = "terminated"
                break
            now_m = time.monotonic()
            elapsed = now_m - start_mono
            if elapsed >= timeout_s:
                status = "timeout"
                break
            with lock:
                idle_elapsed = now_m - state["last_out"]
            if idle_timeout_s is not None and idle_elapsed >= idle_timeout_s:
                status = "idle_timeout"
                break
            stop_ev.wait(min(0.05, max(0.005, timeout_s - elapsed)))
        if sigterm_hit and status == "done":
            status = "terminated"
    except KeyboardInterrupt:
        status = "interrupted"
    finally:
        if install_sigterm:
            with contextlib.suppress(ValueError, OSError):
                signal.signal(signal.SIGTERM, prev_sigterm)
    elapsed_s = time.monotonic() - start_mono
    if status != "done":
        _kill_process_group(proc, pgid)
    else:
        with contextlib.suppress(OSError, subprocess.TimeoutExpired):
            proc.wait(timeout=1.0)
    stop_pump.set()
    t_out.join(timeout=1.0)
    t_err.join(timeout=1.0)
    for pipe, thr in ((proc.stdout, t_out), (proc.stderr, t_err)):
        if pipe is not None and not thr.is_alive():
            with contextlib.suppress(OSError):
                pipe.close()
    lv.record_heartbeat(proj, sid, event=f"run:{status}", in_flight_tool="", cmd_preview="", clear_timeout=True, clear_pgid=True, status="done" if status in {"done", "interrupted", "terminated"} else status)
    if status == "terminated":
        return 143
    if status == "interrupted":
        return 130
    if status != "done":
        with lock:
            tail_text = _format_tail(tail)
        sys.stderr.write(f"[ce-run] status={status} elapsed_s={elapsed_s:.2f} killed_pgid={pgid} last_output_tail={json.dumps(tail_text)}\n")
        sys.stderr.flush()
        return TIMEOUT_EXIT_CODE
    rc = proc.returncode if proc.returncode is not None else 1
    return rc if rc >= 0 else 128 + abs(rc)


def _parse_argv(argv: list[str]) -> tuple[float, float | None, bool, str, Path | None, list[str]]:
    timeout_s, idle_s, tty, sid, project, cmd, idx = DEFAULT_TIMEOUT_SECONDS, None, False, "", None, [], 0
    while idx < len(argv):
        tok = argv[idx]
        if tok == "--":
            cmd = argv[idx + 1 :]
            break
        if tok in {"-h", "--help"}:
            raise SystemExit(0)
        if tok == "--tty":
            tty = True
            idx += 1
        elif tok in {"--timeout", "--idle-timeout", "--session-id", "--project"} and idx + 1 < len(argv):
            val = argv[idx + 1]
            if tok == "--timeout":
                timeout_s = float(val)
            elif tok == "--idle-timeout":
                idle_s = float(val)
            elif tok == "--session-id":
                sid = val
            else:
                project = Path(val)
            idx += 2
        elif "=" in tok and tok.startswith(("--timeout=", "--idle-timeout=", "--session-id=", "--project=")):
            key, val = tok.split("=", 1)
            if key == "--timeout":
                timeout_s = float(val)
            elif key == "--idle-timeout":
                idle_s = float(val)
            elif key == "--session-id":
                sid = val
            else:
                project = Path(val)
            idx += 1
        elif tok.startswith("-"):
            raise ValueError(f"unknown option: {tok}")
        else:
            cmd = argv[idx:]
            break
    return timeout_s, idle_s, tty, sid, project, cmd


def main(argv: list[str] | None = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    usage = "usage: tool.py run [--timeout S] [--idle-timeout S] [--tty] [--session-id ID] [--project DIR] -- CMD..."
    try:
        timeout_s, idle_s, tty, sid, project, cmd = _parse_argv(raw)
    except SystemExit:
        print(usage)
        return 0
    except ValueError as exc:
        print(f"run: {exc}\n{usage}", file=sys.stderr)
        return 2
    return run_bounded(cmd, timeout_s=timeout_s, idle_timeout_s=idle_s, tty=tty, session_id=sid, project=project)


if __name__ == "__main__":
    raise SystemExit(main())
