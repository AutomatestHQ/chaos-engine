"""Cross-OS per-session hook worker. CE_HOOK_DAEMON=1. Idle cutoff is 5 minutes.
The clock is an argument. Tests advance it. The process does not sleep for the cutoff.
POSIX uses AF_UNIX sockets (0600); Windows uses authenticated 127.0.0.1 loopback.
"""
from __future__ import annotations
import contextlib
import hashlib
import hmac
import importlib.util
import io
import json
import os
import secrets
import socket
import sys
import time
from collections.abc import Callable, Mapping
from pathlib import Path
_LINEAGE_ENV_EXACT = frozenset({
    "ANTIGRAVITY_SOURCE_METADATA",
    "ANTIGRAVITY_CONVERSATION_ID",
    "ANTIGRAVITY_ROOT_CONVERSATION_ID",
    "CHAOS_ENGINE_PARENT_SESSION_ID",
})
_TERMINAL_ENV_EXACT = frozenset({
    "TMUX",
    "TMUX_PANE",
    "WEZTERM_PANE",
    "WT_SESSION",
    "ITERM_SESSION_ID",
    "TERM_PROGRAM",
    "DISPLAY",
    "WAYLAND_DISPLAY",
}) | _LINEAGE_ENV_EXACT
_TERMINAL_ENV_PREFIXES = ("ZELLIJ", "KITTY_", "CHAOS_ENGINE_PLAN_")
def _is_forwarded_terminal_env(key: str) -> bool:
    return key in _TERMINAL_ENV_EXACT or key.startswith(_TERMINAL_ENV_PREFIXES)
def _caller_terminal_env(environ: Mapping[str, str] | None = None) -> dict[str, str]:
    source = os.environ if environ is None else environ
    return {str(k): str(v) for k, v in source.items() if _is_forwarded_terminal_env(str(k))}
def _ce_loader_mod():
    try:
        from hooks import _part_loader
        return _part_loader
    except ImportError:
        _r = str(Path(__file__).resolve().parents[1])
        if _r not in sys.path:
            sys.path.insert(0, _r)
        try:
            from hooks import _part_loader
            return _part_loader
        except ImportError:
            _h = str(Path(__file__).resolve().parent)
            if _h not in sys.path:
                sys.path.insert(0, _h)
            import _part_loader
            return _part_loader
def _ce_load_module(module_name: str, path, *, cache: bool = True, check_mtime: bool = True):
    return _ce_loader_mod().load_module(module_name, path, cache=cache, check_mtime=check_mtime)
IDLE_S = 300.0
def idle_expired(last: float, now: float, idle_s: float = IDLE_S) -> bool:
    """True when the worker has been idle for the cutoff. Equal to the cutoff exits."""
    return (now - last) >= idle_s
def _tracked_mtimes(hooks_dir: Path, project: Path | None = None) -> tuple[tuple[str, int], ...]:
    watched: list[Path] = []
    for sub in ("guard.py", "fast_path.py", "kernel.py"):
        watched.append(hooks_dir / sub)
    runtime_dir = hooks_dir.parent / "runtime"
    parts_dirs = [hooks_dir / "guard_parts", hooks_dir / "guard_policies", hooks_dir / "delegation_gate_parts", hooks_dir / "kernel_parts", hooks_dir / "retrieve_justification_parts"]
    if runtime_dir.is_dir():
        parts_dirs.extend(sorted(d for d in runtime_dir.glob("*_parts") if d.is_dir()))
    for parts_dir in parts_dirs:
        if parts_dir.is_dir():
            watched.extend(sorted(parts_dir.glob("*.py")))
    if project is not None:
        watched.append(project / ".chaos-engine-hosts.json")
    sig: list[tuple[str, int]] = []
    for path in watched:
        try:
            sig.append((str(path), path.stat().st_mtime_ns))
        except OSError:
            sig.append((str(path), -1))
    return tuple(sig)
class _GuardDispatcher:
    """In-memory cached guard runner with mtime invalidation."""
    def __init__(self, hooks_dir: Path | None = None) -> None:
        self.hooks_dir = hooks_dir or Path(__file__).resolve().parent
        self._mtimes: tuple[tuple[str, int], ...] = ()
        self._code = None
        self._guard_mod = None
        self._fast_mod = None
    def _ensure_loaded(self, project: Path | None = None) -> None:
        sig = _tracked_mtimes(self.hooks_dir, project)
        if (self._guard_mod is not None or self._code is not None) and sig == self._mtimes:
            return
        overlay_root = str(self.hooks_dir.parent)
        if overlay_root not in sys.path:
            sys.path.insert(0, overlay_root)
        self._guard_mod = None
        self._code = None
        guard_path = self.hooks_dir / "guard.py"
        if guard_path.is_file():
            raw = guard_path.read_bytes()
            if b"def main(" in raw or b"guard_parts" in raw:
                try:
                    mod = _ce_load_module("_ce_daemon_guard", guard_path, cache=False, check_mtime=False)
                    if callable(getattr(mod, "main", None)):
                        self._guard_mod = mod
                except Exception:
                    self._guard_mod = None
            if self._guard_mod is None:
                self._code = compile(raw, str(guard_path), "exec")
        fast_path = self.hooks_dir / "fast_path.py"
        if fast_path.is_file():
            try:
                self._fast_mod = _ce_load_module("_ce_daemon_fast_path", fast_path, cache=False, check_mtime=False)
            except Exception:
                self._fast_mod = None
        else:
            self._fast_mod = None
        self._mtimes = sig
    def is_stale(self, project: Path | None = None) -> bool:
        return bool(self._mtimes) and _tracked_mtimes(self.hooks_dir, project) != self._mtimes
    def run(
        self,
        raw_payload: str,
        *,
        cwd: str | None = None,
        host: str = "",
        event: str = "",
        env_overrides: Mapping[str, str] | None = None,
    ) -> tuple[int, str, str]:
        if cwd:
            project = Path(cwd)
        else:
            try:
                project = Path.cwd()
            except OSError:
                project = self.hooks_dir.parent
        self._ensure_loaded(project)
        if self._guard_mod is None and self._code is None:
            return 1, "", "ChaosEngine guard.py missing"
        overlay_root = str(self.hooks_dir.parent)
        if overlay_root not in sys.path:
            sys.path.insert(0, overlay_root)
        out_buf = io.StringIO()
        err_buf = io.StringIO()
        old_stdin, old_stdout, old_stderr = sys.stdin, sys.stdout, sys.stderr
        try:
            old_cwd: str | None = os.getcwd()
        except OSError:
            old_cwd = None
        tracked_keys = {"CHAOS_ENGINE_HOST", "CHAOS_ENGINE_HOOK_EVENT"} | _LINEAGE_ENV_EXACT
        if env_overrides is not None:
            tracked_keys.update(_TERMINAL_ENV_EXACT)
            tracked_keys.update(k for k in os.environ if _is_forwarded_terminal_env(k))
            tracked_keys.update(str(k) for k in env_overrides)
        old_env = {k: os.environ.get(k) for k in tracked_keys}
        code = 0
        try:
            if cwd and Path(cwd).is_dir():
                os.chdir(cwd)
            if env_overrides is None:
                for key in _LINEAGE_ENV_EXACT:
                    os.environ.pop(key, None)
            else:
                for key in list(os.environ):
                    if _is_forwarded_terminal_env(key) and key not in env_overrides:
                        os.environ.pop(key, None)
                for key, val in env_overrides.items():
                    key_s = str(key)
                    if _is_forwarded_terminal_env(key_s):
                        if isinstance(val, str):
                            os.environ[key_s] = val
                        else:
                            os.environ.pop(key_s, None)
            if host:
                os.environ["CHAOS_ENGINE_HOST"] = host
            if event:
                os.environ["CHAOS_ENGINE_HOOK_EVENT"] = event
            if self._fast_mod is not None and raw_payload:
                fn = getattr(self._fast_mod, "handled", None)
                if callable(fn) and fn(raw_payload, project):
                    budget_note = ""
                    with contextlib.suppress(Exception):
                        ctx_mod = self.hooks_dir.parent / "runtime" / "context_budget.py"
                        if ctx_mod.is_file():
                            cmod = _ce_load_module("_ce_daemon_ctx", ctx_mod)
                            budget_note = str(getattr(cmod, "fast_read_note", lambda *_a, **_k: "")(project) or "")
                    if budget_note:
                        return 0, json.dumps({"additionalContext": budget_note}) + "\n", ""
                    if host.strip().casefold() == "antigravity":
                        return 0, json.dumps({"decision": "allow"}) + "\n", ""
                    return 0, "{}\n", ""
            sys.stdin = io.StringIO(raw_payload)
            sys.stdout = out_buf
            sys.stderr = err_buf
            guard_path = self.hooks_dir / "guard.py"
            try:
                if self._guard_mod is not None:
                    ret = self._guard_mod.main()
                    code = int(ret) if isinstance(ret, int) else 0
                else:
                    main_globals = {
                        "__name__": "__main__",
                        "__file__": str(guard_path),
                        "__package__": None,
                    }
                    exec(self._code, main_globals)  # noqa: S102
            except SystemExit as exc:
                raw_code = exc.code
                if raw_code is None:
                    code = 0
                elif isinstance(raw_code, int):
                    code = int(raw_code)
                else:
                    err_buf.write(str(raw_code) + "\n")
                    code = 1
        except Exception as exc:
            err_buf.write(f"hook_daemon error: {exc}\n")
            code = 1
        finally:
            sys.stdin, sys.stdout, sys.stderr = old_stdin, old_stdout, old_stderr
            if old_cwd is not None:
                with contextlib.suppress(OSError):
                    os.chdir(old_cwd)
            for key, prior in old_env.items():
                if prior is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = prior
        return code, out_buf.getvalue(), err_buf.getvalue()
class Worker:
    """In-process worker. ``clock`` returns seconds. ``poll`` stops it at the cutoff."""
    def __init__(
        self,
        clock: Callable[[], float],
        idle_s: float = IDLE_S,
        *,
        token: str = "",
        hooks_dir: Path | None = None,
    ) -> None:
        self.clock = clock
        self.idle_s = idle_s
        self.token = token
        self.last = clock()
        self.alive = True
        self.dispatcher = _GuardDispatcher(hooks_dir)
    def poll(self) -> bool:
        if idle_expired(self.last, self.clock(), self.idle_s):
            self.alive = False
        return self.alive
    def handle(self, payload: str) -> str:
        if not self.poll():
            return ""
        self.last = self.clock()
        stripped = payload.lstrip()
        if not stripped.startswith("{"):
            return payload
        try:
            doc = json.loads(payload)
        except ValueError:
            return payload
        if not isinstance(doc, dict):
            return payload
        if doc.get("__ce_daemon_v1__"):
            if self.token and not hmac.compare_digest(str(doc.get("token") or ""), self.token):
                return json.dumps({"exit_code": 2, "stdout": "", "stderr": "unauthorized hook daemon token"})
            raw_payload = str(doc.get("payload") or "")
            cwd = doc.get("cwd")
            host = str(doc.get("host") or "")
            event = str(doc.get("event") or "")
            raw_env = doc.get("env")
            env_overrides = raw_env if isinstance(raw_env, dict) else None
        elif "hook_event_name" in doc or "hookEventName" in doc:
            if self.token:
                return json.dumps({"exit_code": 2, "stdout": "", "stderr": "unauthorized hook daemon token"})
            raw_payload = payload
            cwd = doc.get("cwd")
            host = ""
            event = str(doc.get("hook_event_name") or doc.get("hookEventName") or "")
            env_overrides = None
        else:
            return payload
        code, stdout, stderr = self.dispatcher.run(
            raw_payload,
            cwd=str(cwd) if isinstance(cwd, str) and cwd else None,
            host=host,
            event=event,
            env_overrides=env_overrides,
        )
        return json.dumps({"exit_code": code, "stdout": stdout, "stderr": stderr})
def _safe_session(session: str) -> str:
    return "".join(char for char in session if char.isalnum() or char in "-_")[:80] or "session"
def _user_runtime_dir() -> Path:
    import stat, tempfile
    base = Path(tempfile.gettempdir()) / (f"ce-uid-{os.getuid()}" if hasattr(os, "getuid") else "ce-user")
    if not os.path.lexists(base): os.makedirs(base, mode=0o700, exist_ok=True)
    if hasattr(os, "getuid"):
        flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
        try: fd = os.open(str(base), flags)
        except OSError as exc: raise PermissionError(f"unsafe dir: {base}") from exc
        try:
            st = os.fstat(fd)
            if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid(): raise PermissionError(f"unsafe dir: {base}")
            if stat.S_IMODE(st.st_mode) != 0o700:
                if hasattr(os, "fchmod"): os.fchmod(fd, 0o700)
                else: os.chmod(base, 0o700)
        finally: os.close(fd)
    return base
def socket_path(session: str, root: Path | None = None) -> Path:
    if root is not None: base = root
    elif (x := os.environ.get("XDG_RUNTIME_DIR", "").strip()): base = Path(x)
    else: base = _user_runtime_dir()
    c = base / f"ce-hook-{_safe_session(session)}.sock"
    return base / f"ce-{hashlib.sha256(session.encode('utf-8')).hexdigest()[:16]}.sock" if len(str(c).encode("utf-8")) >= 96 else c
def endpoint_path(session: str, project: Path | None = None) -> Path:
    safe = _safe_session(session)
    if project is not None:
        return Path(project) / ".chaos-engine-state" / f"hook-daemon-{safe}.json"
    return _user_runtime_dir() / f"ce-hook-{safe}.json"
def _write_endpoint(path: Path, *, port: int, token: str, pid: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload: dict[str, object] = {"host": "127.0.0.1", "port": port, "token": token, "pid": pid}
    proc_utils = None
    try:
        from runtime import proc_utils as _pu
        proc_utils = _pu
    except ImportError:
        pu_path = Path(__file__).resolve().parents[1] / "runtime" / "proc_utils.py"
        if pu_path.is_file():
            with contextlib.suppress(Exception):
                proc_utils = _ce_load_module("runtime.proc_utils", pu_path, cache=True)
    if proc_utils is not None:
        start_tok = proc_utils.pid_start_token(pid)
        if start_tok:
            payload["startToken"] = start_tok
    body = json.dumps(payload).encode("utf-8")
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    try:
        try:
            v, i = memoryview(body), 0
            while i < len(body):
                n = os.write(fd, v[i:])
                if n <= 0: raise OSError("short write")
                i += n
        finally: os.close(fd)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError): os.unlink(tmp)
        raise
def _read_endpoint(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(doc, dict):
        return None
    if not isinstance(doc.get("port"), int) or not isinstance(doc.get("token"), str):
        return None
    return doc
def worker_up(path: Path) -> bool:
    if path.suffix == ".json":
        info = _read_endpoint(path)
        if not info or not (1 <= int(info["port"]) <= 65535):
            return False
        try:
            with socket.create_connection(("127.0.0.1", int(info["port"])), timeout=1.0):
                return True
        except OSError:
            return False
    if not path.exists() or not hasattr(socket, "AF_UNIX"):
        return False
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(1.0)
            client.connect(str(path))
    except OSError:
        return False
    return True
def ask(path: Path, payload: str, *, tcp_port: int | None = None, connect_timeout: float = 2.0, io_timeout: float = 15.0) -> str | None:
    """Send one payload. None when the worker is absent, so the caller cold-starts."""
    data = payload.encode("utf-8")
    for attempt in range(2):
        client, sent = None, False
        try:
            if tcp_port is not None:
                client = socket.create_connection(("127.0.0.1", int(tcp_port)), timeout=connect_timeout)
            elif path.suffix == ".json":
                info = _read_endpoint(path)
                if not info:
                    return None
                client = socket.create_connection(("127.0.0.1", int(info["port"])), timeout=connect_timeout)
            else:
                if not hasattr(socket, "AF_UNIX"):
                    return None
                client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                client.settimeout(connect_timeout)
                client.connect(str(path))
            client.settimeout(io_timeout)
            client.sendall(data)
            sent = True
            with contextlib.suppress(OSError):
                client.shutdown(socket.SHUT_WR)
            chunks = []
            total = 0
            while True:
                piece = client.recv(65536)
                if not piece:
                    break
                total += len(piece)
                if total > 2_097_152:
                    return None
                chunks.append(piece)
            return b"".join(chunks).decode("utf-8")
        except (ConnectionRefusedError, ConnectionResetError, BrokenPipeError):
            if attempt == 0 and not sent:
                time.sleep(0.025)
                continue
            return None
        except (OSError, UnicodeDecodeError):
            return None
        finally:
            if client is not None:
                with contextlib.suppress(OSError):
                    client.close()
    return None
def serve(
    path: Path,
    clock: Callable[[], float] | None = None,
    *,
    token: str = "",
    use_tcp: bool | None = None,
    hooks_dir: Path | None = None,
    ready_event=None,
) -> None:
    """One session worker. Stops after the idle cutoff with no request."""
    clock = clock or time.monotonic
    tcp_mode = (os.name == "nt" or not hasattr(socket, "AF_UNIX") or path.suffix == ".json") if use_tcp is None else use_tcp
    path.parent.mkdir(parents=True, exist_ok=True)
    bound_id: tuple[int, int] | None = None
    if tcp_mode:
        if os.path.lexists(path):
            if worker_up(path):
                return
            with contextlib.suppress(OSError):
                path.unlink()
        auth_token = token or secrets.token_hex(24)
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        with contextlib.suppress(OSError):
            server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind(("127.0.0.1", 0))
        server.listen(64)
        server.settimeout(0.05)
        port = int(server.getsockname()[1])
        _write_endpoint(path, port=port, token=auth_token, pid=os.getpid())
        with contextlib.suppress(OSError):
            st = os.lstat(path)
            bound_id = (st.st_dev, st.st_ino)
        worker = Worker(clock, token=auth_token, hooks_dir=hooks_dir)
    else:
        if os.path.lexists(path):
            if worker_up(path):
                return
            with contextlib.suppress(OSError):
                path.unlink()
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        tmp_dir: Path | None = None
        tmp_sock: Path | None = None
        try:
            import tempfile
            cand_dir = Path(tempfile.mkdtemp(dir=str(path.parent), prefix=".ce-"))
            tmp_dir = cand_dir
            cand_sock = cand_dir / "s"
            if len(str(cand_sock).encode("utf-8")) < 100:
                tmp_sock = cand_sock
                server.bind(str(tmp_sock))
                with contextlib.suppress(OSError):
                    os.chmod(tmp_sock, 0o600)
                server.listen(64)
                os.replace(tmp_sock, path)
                tmp_sock = None
            else:
                server.bind(str(path))
                with contextlib.suppress(OSError):
                    os.chmod(path, 0o600)
                server.listen(64)
        except Exception:
            server.close()
            raise
        finally:
            if tmp_sock is not None:
                with contextlib.suppress(OSError):
                    tmp_sock.unlink()
            if tmp_dir is not None:
                with contextlib.suppress(OSError):
                    tmp_dir.rmdir()
        with contextlib.suppress(OSError):
            st = os.lstat(path)
            bound_id = (st.st_dev, st.st_ino)
        server.settimeout(0.05)
        worker = Worker(clock, token=token, hooks_dir=hooks_dir)
    if ready_event is not None:
        ready_event.set()
    try:
        while worker.poll():
            try:
                conn, _addr = server.accept()
            except socket.timeout:
                continue
            try:
                conn.settimeout(15.0)
                chunks: list[bytes] = []
                size = 0
                too_big = False
                while True:
                    piece = conn.recv(65536)
                    if not piece:
                        break
                    size += len(piece)
                    if size > 2_097_152:
                        too_big = True
                        break
                    chunks.append(piece)
                if too_big or size == 0:
                    continue
                data = b"".join(chunks)
                conn.sendall(worker.handle(data.decode("utf-8")).encode("utf-8"))
            except (OSError, UnicodeDecodeError):
                continue
            finally:
                with contextlib.suppress(OSError):
                    conn.close()
    finally:
        server.close()
        if bound_id is not None:
            with contextlib.suppress(OSError):
                st = os.lstat(path)
                if (st.st_dev, st.st_ino) == bound_id:
                    path.unlink()
def _safe_cwd_str() -> str:
    try:
        return str(Path.cwd())
    except OSError:
        return ""
def dispatch_via_daemon(
    raw: str,
    *,
    cwd: Path | None = None,
    host: str = "",
    event: str = "",
) -> tuple[int, str, str] | None:
    """Query active daemon socket/endpoint if CE_HOOK_DAEMON=1. Fail open (None) on miss."""
    if os.environ.get("CE_HOOK_DAEMON") != "1" or not raw:
        return None
    session = os.environ.get("CE_HOOK_SESSION") or "session"
    explicit = os.environ.get("CE_HOOK_DAEMON_SOCK")
    if explicit:
        path = Path(explicit)
    elif os.name == "nt":
        path = endpoint_path(session, cwd)
    else:
        path = socket_path(session)
        if not path.exists() and cwd is not None:
            alt = endpoint_path(session, cwd)
            if alt.is_file():
                path = alt
    token = ""
    if path.suffix == ".json":
        info = _read_endpoint(path)
        if not info:
            return None
        token = str(info.get("token") or "")
    envelope = json.dumps(
        {
            "__ce_daemon_v1__": True,
            "token": token,
            "payload": raw,
            "cwd": str(cwd) if cwd is not None else _safe_cwd_str(),
            "host": host or os.environ.get("CHAOS_ENGINE_HOST", ""),
            "event": event or os.environ.get("CHAOS_ENGINE_HOOK_EVENT", ""),
            "env": _caller_terminal_env(),
        }
    )
    answer = ask(path, envelope)
    if answer is None or not answer.strip():
        return None
    try:
        resp = json.loads(answer)
    except ValueError:
        return None
    if not isinstance(resp, dict) or "exit_code" not in resp:
        return None
    return int(resp["exit_code"]), str(resp.get("stdout") or ""), str(resp.get("stderr") or "")
def handled(raw: str) -> bool:
    """When the daemon is requested and a worker answers, the cold path is skipped."""
    if os.environ.get("CE_HOOK_DAEMON") != "1" or not raw:
        return False
    res = dispatch_via_daemon(raw)
    if res is None:
        session = os.environ.get("CE_HOOK_SESSION") or "session"
        if os.environ.get("CE_HOOK_DAEMON_SOCK"):
            path = Path(os.environ["CE_HOOK_DAEMON_SOCK"])
        elif not hasattr(socket, "AF_UNIX") or os.name == "nt":
            path = endpoint_path(session)
        else:
            path = socket_path(session)
        answer = ask(path, raw)
        if answer is None:
            return False
        if answer and not answer.lstrip().startswith("{"):
            sys.stdout.write(answer)
            return True
        return False
    code, stdout, stderr = res
    if stdout:
        sys.stdout.write(stdout)
    if stderr:
        sys.stderr.write(stderr)
    if code != 0:
        raise SystemExit(code)
    return True
