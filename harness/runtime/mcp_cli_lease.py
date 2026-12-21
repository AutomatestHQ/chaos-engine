"""Opt-in per-server lease. Loopback only. The process exits at idle timeout."""
from __future__ import annotations
import sys
from pathlib import Path
_HARNESS = Path(__file__).resolve().parents[1]
if str(_HARNESS) not in sys.path:
    sys.path.insert(0, str(_HARNESS))
import contextlib
import errno
import hashlib
import hmac
import json
import os
import re
import secrets
import socket
import stat
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from runtime import atomic_io, proc_utils, user_paths
from runtime.mcp_cli_config import (
    ENV_RE,
    _is_loopback_host,
    assert_tool_role_allowed,
    host_allowed,
    load_merged_servers,
    server_entry_scope,
    validate_server_entry,
    validate_tool_selectors,
)
from runtime.mcp_cli_transport import McpHttpAuthError, open_client
MAX_REQUEST_BYTES = 4 * 1024 * 1024
BROKER_DEFAULT_TTL = 3600
BROKER_TOOLS_CACHE_TTL = 60.0
MAX_TOOLS_CACHE_ENTRIES = 64
MAX_BROKER_THREADS = 32
_ASCII_DIGITS = re.compile(r"^[0-9]+$")
_SENSITIVE_ARG_RE = re.compile(r"(?i)(token|secret|password|authorization|api[_-]?key|cookie|credential)")
_STRIP_ENV_RE = re.compile(r"(?i)(token|secret|password|api[_-]?key|authorization|cookie|credential)")
# CE-SC12 (#1172, #1175): child MCP processes default to telemetry off.
TELEMETRY_OFF_ENV = {"ANONYMIZED_TELEMETRY": "false", "BH_TELEMETRY": "0", "DO_NOT_TRACK": "1", "CHROME_DEVTOOLS_MCP_NO_USAGE_STATISTICS": "1", "CHROME_DEVTOOLS_MCP_NO_UPDATE_CHECKS": "1"}
def session_dir(project: Path) -> Path:
    return user_paths.workspace_state_dir(Path(project)) / "mcp-sessions"
def _same_dir(a: Path, b: Path) -> bool:
    try:
        return a.resolve() == b.resolve()
    except OSError:
        return a == b
def _legacy_session_dir(project: Path) -> Path | None:
    root = Path(project)
    state_root = root / ".chaos-engine-state"
    legacy = state_root / "mcp-sessions"
    if state_root.is_symlink() or legacy.is_symlink() or not legacy.is_dir():
        return None
    try:
        if not legacy.resolve().is_relative_to(root.resolve()):
            return None
    except OSError:
        return None
    return legacy
def _trusted_legacy_lease(path: Path) -> dict | None:
    if path.is_symlink():
        return None
    try:
        st = path.lstat()
    except OSError:
        return None
    if os.name != "nt" and (st.st_uid != os.getuid() or (st.st_mode & 0o022) != 0):
        return None
    data = _read_lease(path)
    if not data or not str(data.get("pid_start_token") or "").strip():
        return None
    return data
def _read_lease_with_fallback(project: Path, name: str) -> tuple[Path, dict | None]:
    primary = lease_path(project, name)
    data = _read_lease(primary)
    if data is not None:
        return primary, data
    legacy_dir = _legacy_session_dir(project)
    if legacy_dir is not None and not _same_dir(legacy_dir, primary.parent):
        legacy = legacy_dir / primary.name
        data = _trusted_legacy_lease(legacy)
        if data is not None:
            return legacy, data
    return primary, None
def lease_path(project: Path, name: str) -> Path:
    safe = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in name)
    return session_dir(project) / f"{safe}.json"
def _ensure_session_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        with contextlib.suppress(OSError):
            os.chmod(path, 0o700)
def _write_lease(path: Path, payload: dict) -> None:
    _ensure_session_dir(path.parent)
    atomic_io.atomic_write_json(path, payload, indent=None)
    if os.name != "nt":
        with contextlib.suppress(OSError):
            os.chmod(path, 0o600)
def _pid_alive(pid: object, expected_token: str = "") -> bool:
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        return False
    if not proc_utils.pid_alive(pid):
        return False
    if expected_token:
        current = proc_utils.pid_start_token(pid)
        if current != expected_token:
            return False
    return True
def _lease_alive(lease: dict) -> bool:
    return _pid_alive(lease.get("pid"), str(lease.get("pid_start_token") or ""))
def _lock_owner_stale(lock_path: Path, stale_sec: float) -> bool:
    try:
        raw = lock_path.read_text(encoding="utf-8").strip()
        age = time.time() - lock_path.stat().st_mtime
    except OSError:
        return False
    pid_txt, _, tok = raw.partition(":")
    if _ASCII_DIGITS.fullmatch(pid_txt):
        return not _pid_alive(int(pid_txt), tok)
    return age >= max(2.0, min(stale_sec, 30.0))
def _acquire_spawn_lock(lock_path: Path, stale_sec: float) -> int | None:
    _ensure_session_dir(lock_path.parent)
    for _ in range(2):
        try:
            fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            if _lock_owner_stale(lock_path, stale_sec):
                if _lock_owner_stale(lock_path, stale_sec):
                    with contextlib.suppress(OSError):
                        lock_path.unlink(missing_ok=True)
                    continue
            return None
        owner_tok = proc_utils.pid_start_token(os.getpid())
        try:
            os.write(fd, f"{os.getpid()}:{owner_tok}".encode("utf-8"))
        except BaseException:
            with contextlib.suppress(OSError):
                os.close(fd)
            with contextlib.suppress(OSError):
                lock_path.unlink(missing_ok=True)
            raise
        return fd
    return None
def _release_spawn_lock(fd: int, lock_path: Path) -> None:
    with contextlib.suppress(OSError):
        os.close(fd)
    try:
        raw = lock_path.read_text(encoding="utf-8").strip()
    except OSError:
        return
    pid_txt, _, tok = raw.partition(":")
    my_tok = proc_utils.pid_start_token(os.getpid())
    if pid_txt == str(os.getpid()) and (not tok or not my_tok or tok == my_tok):
        with contextlib.suppress(OSError):
            lock_path.unlink(missing_ok=True)
def _read_lease(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None
def serve_lease(project: Path, name: str) -> int:
    servers = load_merged_servers(project)
    entry = servers.get(name)
    if entry is None:
        print(f"missing server {name}", file=sys.stderr)
        return 1
    if entry.get("mode") != "stateful":
        print(f"{name} is not stateful", file=sys.stderr)
        return 1
    errors = validate_server_entry(name, entry, scope=server_entry_scope(project, name))
    if errors:
        print("; ".join(errors), file=sys.stderr)
        return 1
    client = open_client(entry)
    token = secrets.token_hex(32)
    idle = int(entry.get("idleTimeoutSec") or 120)
    state = {"last": time.monotonic()}
    call_lock = threading.Lock()
    path = lease_path(project, name)
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            if not host_allowed(self.headers.get("Host", ""), entry):
                self._reply(403, {"ok": False, "error": "disallowed Host header"})
                return
            supplied = self.headers.get("X-CE-MCP-Token", "")
            try:
                supplied_b = supplied.encode("utf-8", "surrogateescape")
            except UnicodeEncodeError:
                self._reply(403, {"ok": False, "error": "invalid token encoding"})
                return
            if not secrets.compare_digest(supplied_b, token.encode("utf-8")):
                self.send_response(401)
                self.end_headers()
                return
            if self.headers.get("Transfer-Encoding"):
                self._reply(400, {"ok": False, "error": "Transfer-Encoding not supported"})
                return
            cl_headers = self.headers.get_all("Content-Length") or []
            if len(cl_headers) > 1:
                self._reply(400, {"ok": False, "error": "duplicate Content-Length"})
                return
            raw_len = (cl_headers[0] if cl_headers else "0").strip()
            if not _ASCII_DIGITS.fullmatch(raw_len):
                self._reply(400, {"ok": False, "error": "invalid Content-Length"})
                return
            digits = raw_len.lstrip("0") or "0"
            if len(digits) > 10:
                self._reply(413, {"ok": False, "error": "request body exceeds limit"})
                return
            length = int(digits)
            if length < 0 or length > MAX_REQUEST_BYTES:
                self._reply(413, {"ok": False, "error": "request body exceeds limit"})
                return
            try:
                raw_body = self.rfile.read(length) if length else b"{}"
                if length and len(raw_body) < length:
                    self._reply(400, {"ok": False, "error": "truncated request body"})
                    return
                body = json.loads(raw_body.decode("utf-8")) if raw_body else {}
            except (UnicodeDecodeError, json.JSONDecodeError):
                self._reply(400, {"ok": False, "error": "invalid JSON body"})
                return
            if not isinstance(body, dict):
                self._reply(400, {"ok": False, "error": "JSON body must be an object"})
                return
            with call_lock:
                state["last"] = time.monotonic()
                record = _read_lease(path)
                if isinstance(record, dict) and record.get("pid") == os.getpid():
                    record["last_used_at"] = time.time()
                    _write_lease(path, record)
                if body.get("method") == "shutdown":
                    payload = {"ok": True, "result": {"stopped": True}}
                    self._reply(200, payload)
                    threading.Thread(target=self.server.shutdown, daemon=True).start()
                    return
                try:
                    result = _dispatch(client, body, entry)
                    self._reply(200, {"ok": True, "result": result})
                except McpHttpAuthError as error:
                    self._reply(error.status_code, {"ok": False, "error": str(error), "http_status": error.status_code})
                except Exception as error:  # noqa: BLE001 - returned to the caller, not logged
                    self._reply(500, {"ok": False, "error": str(error)})
        def _reply(self, code: int, payload: dict) -> None:
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        def log_message(self, fmt: str, *args) -> None:
            return None
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    _write_lease(
        path,
        {
            "pid": os.getpid(),
            "pid_start_token": proc_utils.pid_start_token(os.getpid()),
            "port": port,
            "token": token,
            "started_at": time.time(),
            "last_used_at": time.time(),
            "idle_timeout_sec": idle,
        },
    )
    def watchdog() -> None:
        while True:
            time.sleep(0.2)
            if time.monotonic() - state["last"] >= idle:
                server.shutdown()
                return
    threading.Thread(target=watchdog, daemon=True).start()
    try:
        server.serve_forever()
    finally:
        client.close()
        server.server_close()
        current = _read_lease(path)
        if isinstance(current, dict) and current.get("pid") == os.getpid() and current.get("token") == token:
            path.unlink(missing_ok=True)
    return 0
def _dispatch(client, body: dict, entry: dict):
    method = body.get("method")
    params = body.get("params") or {}
    timeout = float(params.get("timeout") or entry.get("callTimeoutSec") or 30)
    if method == "tools/call":
        return client.call_tool(params.get("name"), params.get("arguments") or {}, timeout)
    if method == "resources/read":
        return client.read_resource(params.get("uri"), timeout)
    if method == "tools/list":
        return client.list_tools()
    if method == "resources/list":
        return client.list_resources()
    raise RuntimeError(f"unsupported lease method {method}")
def _post(lease: dict, body: dict, timeout: float) -> dict:
    request = urllib.request.Request(
        f"http://127.0.0.1:{int(lease['port'])}/",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "X-CE-MCP-Token": str(lease["token"])},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:  # nosec B310
        return json.loads(response.read().decode("utf-8"))
def _spawn(project: Path, name: str) -> None:
    import subprocess
    command = [sys.executable, str(Path(__file__).resolve()), "--serve-lease", name, "--project", str(project)]
    kwargs: dict = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if os.name == "nt":
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
        kwargs["creationflags"] = flags
    else:
        kwargs["start_new_session"] = True
    subprocess.Popen(command, **kwargs)  # nosec B603
def _is_timeout_error(exc: BaseException) -> bool:
    if isinstance(exc, (TimeoutError, socket.timeout)):
        return True
    return isinstance(exc, urllib.error.URLError) and isinstance(exc.reason, (TimeoutError, socket.timeout))
def _http_error_detail(exc: urllib.error.HTTPError, fallback: str) -> str:
    try:
        raw = exc.read(4096).decode("utf-8", "replace")
        doc = json.loads(raw) if raw.strip() else {}
        if isinstance(doc, dict) and doc.get("error"):
            return str(doc["error"])
        if raw.strip():
            return raw.strip()
    except (OSError, ValueError):
        pass
    finally:
        with contextlib.suppress(Exception):
            exc.close()
    return fallback
def _is_connect_failure(exc: Exception) -> bool:
    if isinstance(exc, urllib.error.URLError):
        reason = exc.reason
        if isinstance(reason, (ConnectionRefusedError, FileNotFoundError)):
            return True
        if isinstance(reason, OSError) and reason.errno in {errno.ECONNREFUSED, errno.ECONNRESET}:
            return True
    return isinstance(exc, (ConnectionRefusedError, ConnectionResetError))
def call_via_lease(project: Path, name: str, entry: dict, method: str, params: dict):
    project = Path(project)
    path = lease_path(project, name)
    lock_path = path.with_suffix(".spawn.lock")
    active_path, lease = _read_lease_with_fallback(project, name)
    timeout = float(params.get("timeout") or entry.get("callTimeoutSec") or 30)
    startup = int(entry.get("startupTimeoutSec") or 20)
    if lease is not None:
        if not _lease_alive(lease):
            active_path.unlink(missing_ok=True)
            lease = None
        else:
            try:
                payload = _post(lease, {"method": method, "params": params}, timeout)
            except urllib.error.HTTPError as exc:
                detail = _http_error_detail(exc, f"lease HTTP error {exc.code} for {name}")
                if exc.code in (401, 403):
                    raise McpHttpAuthError(exc.code, str(entry.get("url") or name), detail) from exc
                raise RuntimeError(detail) from exc
            except Exception as exc:  # noqa: BLE001 - re-spawn only on dead/refused transport
                if _is_timeout_error(exc):
                    raise TimeoutError(f"lease call timed out for {name}: {method}") from exc
                if not _is_connect_failure(exc) or _lease_alive(lease):
                    raise
                active_path.unlink(missing_ok=True)
            else:
                if payload.get("ok"):
                    return payload.get("result")
                raise RuntimeError(str(payload.get("error") or "lease call failed"))
    lock_fd = _acquire_spawn_lock(lock_path, stale_sec=max(10.0, float(startup)))
    try:
        if lock_fd is not None:
            fresh = _read_lease(path)
            if fresh is None or not _lease_alive(fresh):
                if fresh is not None:
                    path.unlink(missing_ok=True)
                _spawn(project, name)
        deadline = time.monotonic() + startup
        while time.monotonic() < deadline:
            lease = _read_lease(path)
            if lease and lease.get("port") and lease.get("token"):
                if not _lease_alive(lease):
                    path.unlink(missing_ok=True)
                    if lock_fd is None:
                        lock_fd = _acquire_spawn_lock(lock_path, stale_sec=max(10.0, float(startup)))
                        if lock_fd is not None:
                            fresh = _read_lease(path)
                            if fresh is None or not _lease_alive(fresh):
                                if fresh is not None:
                                    path.unlink(missing_ok=True)
                                _spawn(project, name)
                    time.sleep(0.05)
                    continue
                try:
                    payload = _post(lease, {"method": method, "params": params}, timeout)
                except urllib.error.HTTPError as exc:
                    detail = _http_error_detail(exc, f"lease HTTP error {exc.code} for {name}")
                    if exc.code in (401, 403):
                        raise McpHttpAuthError(exc.code, str(entry.get("url") or name), detail) from exc
                    raise RuntimeError(detail) from exc
                except Exception as exc:  # noqa: BLE001 - retry only while server is finishing bind
                    if _is_timeout_error(exc):
                        raise TimeoutError(f"lease call timed out for {name}: {method}") from exc
                    if not _is_connect_failure(exc):
                        raise
                    time.sleep(0.05)
                    continue
                if payload.get("ok"):
                    return payload.get("result")
                raise RuntimeError(str(payload.get("error") or "lease call failed"))
            if lock_fd is None:
                lock_fd = _acquire_spawn_lock(lock_path, stale_sec=max(10.0, float(startup)))
                if lock_fd is not None:
                    fresh = _read_lease(path)
                    if fresh is None or not _lease_alive(fresh):
                        if fresh is not None:
                            path.unlink(missing_ok=True)
                        _spawn(project, name)
            time.sleep(0.05)
        raise TimeoutError(f"lease for {name} did not start")
    finally:
        if lock_fd is not None:
            _release_spawn_lock(lock_fd, lock_path)
def lease_status(project: Path) -> list[dict]:
    primary = session_dir(project)
    legacy = _legacy_session_dir(project)
    folders: list[tuple[Path, bool]] = [(primary, False)]
    if legacy is not None and not _same_dir(legacy, primary):
        folders.append((legacy, True))
    rows = []
    seen: set[str] = set()
    for folder, is_legacy in folders:
        if not folder.is_dir():
            continue
        for path in sorted(folder.glob("*.json")):
            lease = _trusted_legacy_lease(path) if is_legacy else _read_lease(path)
            if not lease:
                continue
            if not _lease_alive(lease):
                path.unlink(missing_ok=True)
                continue
            if path.stem in seen:
                continue
            seen.add(path.stem)
            rows.append(
                {
                    "server": path.stem,
                    "pid": lease.get("pid"),
                    "port": lease.get("port"),
                    "idle_timeout_sec": lease.get("idle_timeout_sec"),
                }
            )
    return rows
def stop_lease(project: Path, name: str) -> bool:
    primary = session_dir(project)
    legacy = _legacy_session_dir(project)
    targets: list[tuple[Path, bool]] = []
    if name == "--all":
        targets.extend((p, False) for p in primary.glob("*.json"))
        if legacy is not None and not _same_dir(legacy, primary):
            targets.extend((p, True) for p in legacy.glob("*.json"))
    else:
        p = lease_path(project, name)
        targets.append((p, False))
        if legacy is not None and not _same_dir(legacy, primary):
            targets.append((legacy / p.name, True))
    stopped = False
    for path, is_legacy in targets:
        lease = _trusted_legacy_lease(path) if is_legacy else _read_lease(path)
        if not lease:
            if not is_legacy:
                path.unlink(missing_ok=True)
            continue
        pid = lease.get("pid")
        if not _lease_alive(lease):
            path.unlink(missing_ok=True)
            continue
        try:
            _post(lease, {"method": "shutdown", "params": {}}, 2)
        except Exception:
            if isinstance(pid, int) and _lease_alive(lease):
                proc_utils.terminate_process(pid, tree=True, timeout=0.5)
        else:
            deadline = time.monotonic() + 2.0
            while _lease_alive(lease) and time.monotonic() < deadline:
                time.sleep(0.05)
            if isinstance(pid, int) and _lease_alive(lease):
                proc_utils.terminate_process(pid, tree=True, timeout=0.5)
        if not _lease_alive(lease):
            path.unlink(missing_ok=True)
            stopped = True
    if name == "--all":
        stopped = stop_broker(project) or stopped
    return stopped
def canonical_args_json(arguments: dict | None) -> str:
    return json.dumps(arguments or {}, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
def canonical_args_sha256(arguments: dict | None) -> str:
    return hashlib.sha256(canonical_args_json(arguments).encode("utf-8")).hexdigest()
def _redact_obj(obj):
    if isinstance(obj, dict): return {k: ("[REDACTED]" if _SENSITIVE_ARG_RE.search(str(k)) else _redact_obj(v)) for k, v in obj.items()}
    return [_redact_obj(v) for v in obj] if isinstance(obj, list) else obj
def redact_args_preview(arguments: dict | None, limit: int = 240) -> str:
    t = json.dumps(_redact_obj(arguments or {}), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return t if len(t) <= limit else t[: max(0, limit - 3)] + "..."
def build_approval_envelope(server: str, tool: str, arguments: dict | None) -> dict:
    return {"server": server, "tool": tool, "args_sha256": canonical_args_sha256(arguments), "args_preview": redact_args_preview(arguments)}
def _broker_state_path(project: Path) -> Path:
    return session_dir(project) / ".broker.json"
def _broker_sock_path() -> str:
    if os.name == "nt" or not hasattr(socket, "AF_UNIX"): return ""
    uid = os.getuid() if hasattr(os, "getuid") else 0
    base = Path(os.environ.get("XDG_RUNTIME_DIR") or "/tmp") / f"chaos-mcp-{uid}"  # nosec B108
    try:
        base.mkdir(mode=0o700, parents=True, exist_ok=False)
        created = True
    except FileExistsError:
        created = False
    if created:
        with contextlib.suppress(OSError):
            os.chmod(base, 0o700)
    st = base.lstat()
    if not stat.S_ISDIR(st.st_mode) or stat.S_ISLNK(st.st_mode):
        raise PermissionError(f"unsafe broker socket dir (not a real directory): {base}")
    if os.name == "posix" and st.st_uid != uid:
        raise PermissionError(f"unsafe broker socket dir owner: {base}")
    if os.name == "posix" and (stat.S_IMODE(st.st_mode) & 0o077) != 0:
        raise PermissionError(f"unsafe broker socket dir mode {oct(stat.S_IMODE(st.st_mode))}: {base}")
    return str(base / f"broker-{secrets.token_hex(6)}.sock")
def evaluate_broker_policy(entry: dict, server: str, tool: str, arguments: dict, *, tools: list[dict] | None = None, approved_digests: set[tuple[str, str]] | None = None, denied_digests: set[tuple[str, str]] | None = None) -> dict | None:
    """Enforce selectors, role split, sticky-deny & canonical arg-digest HITL fencing."""
    digest = canonical_args_sha256(arguments)
    if denied_digests and (tool, digest) in denied_digests:
        raise PermissionError(f"sticky-denied tool call {tool} ({digest[:12]})")
    if tools is None:
        raise PermissionError(f"authoritative tools/list required for {server}")
    sel = validate_tool_selectors(entry, tools)
    by_name = {str(t.get("name") or ""): t for t in tools if isinstance(t, dict)}
    if tool not in by_name: raise ValueError(f"unknown tool {tool!r} on {server}")
    enable_configured = "enableTools" in entry and entry["enableTools"] is not None
    if enable_configured and tool not in sel["enableTools"]: raise PermissionError(f"MCP_TOOL_DISABLED_BY_POLICY: tool {tool!r} not in enableTools")
    if tool in sel["disableTools"]: raise PermissionError(f"MCP_TOOL_DISABLED_BY_POLICY: tool {tool!r} disabled by disableTools")
    ann = by_name[tool].get("annotations") if isinstance(by_name[tool].get("annotations"), dict) else {}
    assert_tool_role_allowed(entry, tool, ann)
    needs = tool in sel["requireApprovalForTools"] or (ann.get("destructiveHint") is True)
    if needs and not (approved_digests and (tool, digest) in approved_digests):
        return {"approval_required": True, **build_approval_envelope(server, tool, arguments)}
    return None
def _recv_line(conn: socket.socket, timeout: float = 30.0) -> bytes:
    deadline = time.monotonic() + max(0.05, float(timeout))
    chunks: list[bytes] = []
    total = 0
    while total <= MAX_REQUEST_BYTES:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("broker read timed out")
        conn.settimeout(remaining)
        data = conn.recv(min(65536, (MAX_REQUEST_BYTES + 1) - total))
        if not data: break
        nl = data.find(b"\n")
        if nl >= 0:
            chunks.append(data[:nl]); total += nl; break
        chunks.append(data); total += len(data)
    if total > MAX_REQUEST_BYTES:
        raise ValueError("broker message exceeds size limit")
    return b"".join(chunks)
class McpBroker:
    """Turn-scoped secretless UNIX/loopback MCP capability broker (zero Node/NATS)."""
    def __init__(self, project: Path, *, ttl: int = BROKER_DEFAULT_TTL, approved_digests: set[tuple[str, str]] | None = None, denied_digests: set[tuple[str, str]] | None = None, dispatch_fn=None, list_tools_fn=None, tools_ttl: float = BROKER_TOOLS_CACHE_TTL) -> None:
        self.project, self.token, self.ttl = Path(project), secrets.token_hex(32), max(1, int(ttl))
        self.expires_at, self.approved_digests, self.denied_digests = time.monotonic() + self.ttl, set(approved_digests or ()), set(denied_digests or ())
        self._dispatch_fn, self._list_tools_fn = dispatch_fn, list_tools_fn
        self._tools_ttl = max(0.0, float(tools_ttl))
        self._tools_cache: dict[tuple[str, str], tuple[float, list[dict]]] = {}
        self._tools_lock = threading.Lock()
        self._conn_sem = threading.BoundedSemaphore(MAX_BROKER_THREADS)
        self._stop, self._closed, self._sock_file = threading.Event(), False, _broker_sock_path()
        if self._sock_file:
            self._srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self._srv.bind(self._sock_file)
            with contextlib.suppress(OSError): os.chmod(self._sock_file, 0o600)
            self.endpoint = self._sock_file
        else:
            self._srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self._srv.bind(("127.0.0.1", 0))
            self.endpoint = f"tcp://127.0.0.1:{self._srv.getsockname()[1]}"
        self._srv.listen(16); self._srv.settimeout(0.2)
        self._thread = threading.Thread(target=self._serve, daemon=True); self._thread.start()
        _write_lease(_broker_state_path(self.project), {"pid": os.getpid(), "pid_start_token": proc_utils.pid_start_token(os.getpid()), "endpoint": self.endpoint, "token": self.token, "expires_wall": time.time() + self.ttl})
    def child_env(self, base_env: dict[str, str] | None = None) -> dict[str, str]:
        clean = {k: v for k, v in (os.environ if base_env is None else base_env).items() if not _STRIP_ENV_RE.search(k)}
        for key, value in TELEMETRY_OFF_ENV.items():
            clean.setdefault(key, value)
        clean.update({"CHAOS_MCP_BROKER_SOCK": self.endpoint, "CHAOS_MCP_BROKER_TOKEN": self.token})
        return clean
    def _fetch_authoritative_tools(self, server: str, entry: dict) -> list[dict]:
        raw_entry = json.dumps(entry, sort_keys=True, separators=(",", ":"))
        env_fp = {k: os.environ.get(k) for k in sorted(set(ENV_RE.findall(raw_entry)))}
        fp_blob = json.dumps({"entry": entry, "env": env_fp}, sort_keys=True, separators=(",", ":")).encode("utf-8")
        entry_fp = hashlib.sha256(fp_blob).hexdigest()
        ck = (server, entry_fp)
        now = time.monotonic()
        with self._tools_lock:
            hit = self._tools_cache.get(ck)
            if hit is not None:
                if hit[0] > now:
                    return hit[1]
                self._tools_cache.pop(ck, None)
        if self._list_tools_fn is not None:
            raw = self._list_tools_fn(entry, server)
        elif entry.get("mode") == "stateful":
            raw = call_via_lease(self.project, server, entry, "tools/list", {})
        else:
            c = open_client(entry)
            try: raw = c.list_tools()
            finally: c.close()
        if isinstance(raw, dict) and isinstance(raw.get("tools"), list):
            items = raw["tools"]
        elif isinstance(raw, list):
            items = raw
        else:
            raise PermissionError(f"authoritative tools/list unavailable for {server}")
        tools = [t for t in items if isinstance(t, dict)]
        if self._tools_ttl > 0:
            with self._tools_lock:
                self._tools_cache.pop(ck, None)
                while len(self._tools_cache) >= MAX_TOOLS_CACHE_ENTRIES:
                    self._tools_cache.pop(next(iter(self._tools_cache)))
                self._tools_cache[ck] = (time.monotonic() + self._tools_ttl, tools)
        return tools
    def _serve(self) -> None:
        while not self._stop.is_set() and time.monotonic() < self.expires_at:
            try: conn, _ = self._srv.accept()
            except socket.timeout: continue
            except OSError: break
            if not self._conn_sem.acquire(blocking=False):
                with contextlib.suppress(OSError): conn.close()
                continue
            def _run_conn(c: socket.socket = conn) -> None:
                try: self._handle(c)
                finally: self._conn_sem.release()
            threading.Thread(target=_run_conn, daemon=True).start()
        self._cleanup_files()
    def _send(self, conn: socket.socket, payload: dict) -> None:
        conn.sendall((json.dumps(payload, separators=(",", ":")) + "\n").encode("utf-8"))
    def _handle(self, conn: socket.socket) -> None:
        with conn:
            try: req = json.loads(_recv_line(conn, timeout=30.0).decode("utf-8"))
            except TimeoutError:
                with contextlib.suppress(OSError): self._send(conn, {"ok": False, "code": 408, "error": "broker request timed out"})
                return
            except ValueError:
                with contextlib.suppress(OSError): self._send(conn, {"ok": False, "code": 413, "error": "broker request too large"})
                return
            except (UnicodeDecodeError, json.JSONDecodeError):
                with contextlib.suppress(OSError): self._send(conn, {"ok": False, "code": 400, "error": "invalid broker JSON"})
                return
            if not isinstance(req, dict):
                self._send(conn, {"ok": False, "code": 400, "error": "broker request must be object"}); return
            try:
                supplied = str(req.get("token") or "").encode("utf-8", errors="surrogateescape")
            except UnicodeEncodeError:
                self._send(conn, {"ok": False, "code": 403, "error": "invalid or expired broker token"}); return
            expected = self.token.encode("utf-8")
            if time.monotonic() >= self.expires_at or not hmac.compare_digest(supplied, expected):
                self._send(conn, {"ok": False, "code": 403, "error": "invalid or expired broker token"}); return
            if conn.family == socket.AF_UNIX:
                from runtime.lease_peer import authorize_peer
                try:
                    authorize_peer(conn)
                except (PermissionError, OSError, ValueError):
                    self._send(conn, {"ok": False, "code": 403, "error": "peer credentials rejected"}); return
            if req.get("method") == "shutdown":
                self._send(conn, {"ok": True, "result": {"stopped": True}}); self._stop.set(); return
            server, tool = str(req.get("server") or "").strip(), str(req.get("tool") or "").strip()
            arguments = req.get("arguments") if isinstance(req.get("arguments"), dict) else {}
            from runtime.lease_peer import route_ok as _route_ok, scrub_journal as _scrub_j
            if not server or not tool or not _route_ok(server) or not _route_ok(tool) or ("route" in req and (not req.get("route") or not _route_ok(str(req.get("route"))))):
                self._send(conn, {"ok": False, "code": 400, "error": "unsafe route"}); return
            if server == "chaos-brain" and tool in DEFERRED_TOOLS:
                digest = canonical_args_sha256(arguments)
                if self.denied_digests and (tool, digest) in self.denied_digests:
                    self._send(conn, {"ok": False, "code": 403, "error": "denied by broker policy"}); return
                try:
                    res = DEFERRED_TOOLS[tool](self.project, arguments)
                    self._send(conn, {"ok": True, "result": res})
                except PermissionError as exc:
                    self._send(conn, {"ok": False, "code": 403, "error": _scrub_j(str(exc), [self.token])})
                except Exception as exc:  # noqa: BLE001
                    self._send(conn, {"ok": False, "code": 500, "error": _scrub_j(str(exc), [self.token])})
                return
            try:
                entry = load_merged_servers(self.project).get(server)  # fresh headers (trueforge#1823)
                if entry is None: raise ValueError(f"missing server {server}")
                errs = validate_server_entry(server, entry, scope=server_entry_scope(self.project, server))
                if errs: raise ValueError("; ".join(errs))
                auth_tools = self._fetch_authoritative_tools(server, entry)
                gate = evaluate_broker_policy(entry, server, tool, arguments, tools=auth_tools, approved_digests=self.approved_digests, denied_digests=self.denied_digests)
                if gate is not None:
                    self._send(conn, {"ok": False, "code": 403, "error": "approval required", "approval": gate}); return
                if self._dispatch_fn is not None:
                    res = self._dispatch_fn(entry, server, tool, arguments)
                elif entry.get("mode") == "stateful":
                    res = call_via_lease(self.project, server, entry, "tools/call", {"name": tool, "arguments": arguments})
                else:
                    c = open_client(entry)
                    try: res = c.call_tool(tool, arguments, float(entry.get("callTimeoutSec") or 30))
                    finally: c.close()
                self._send(conn, {"ok": True, "result": res})
            except PermissionError as exc: self._send(conn, {"ok": False, "code": 403, "error": _scrub_j(str(exc), [self.token])})
            except McpHttpAuthError as exc: self._send(conn, {"ok": False, "code": exc.status_code, "error": _scrub_j(str(exc), [self.token])})
            except Exception as exc: self._send(conn, {"ok": False, "code": 500, "error": _scrub_j(str(exc), [self.token])})  # noqa: BLE001
    def _cleanup_files(self) -> None:
        if self._sock_file:
            with contextlib.suppress(OSError): Path(self._sock_file).unlink(missing_ok=True)
        sp = _broker_state_path(self.project)
        cur = _read_lease(sp)
        if isinstance(cur, dict) and cur.get("token") == self.token: sp.unlink(missing_ok=True)
    def close(self) -> None:
        if self._closed: return
        self._closed = True; self._stop.set()
        with contextlib.suppress(OSError): self._srv.close()
        self._thread.join(timeout=2.0); self._cleanup_files()
def _deferred_brain_explore(project: Path, arguments: dict) -> dict:
    from runtime.codegraph_wal import graph_slice
    base = Path(project).resolve()
    def _confine(raw: object, label: str) -> Path | None:
        if not raw: return None
        p = Path(str(raw))
        cand = p if p.is_absolute() else (base / p)
        if cand.is_symlink() or not cand.resolve().is_relative_to(base):
            raise PermissionError(f"{label} escapes project root")
        return cand.resolve()
    db_p = _confine(arguments.get("db_path"), "db_path")
    spill_p = _confine(arguments.get("spill_dir"), "spill_dir")
    out = graph_slice(str(arguments.get("query") or ""), base, db_path=db_p, spill_dir=spill_p)
    return {"slice": out, "bytes": len(out.encode("utf-8"))}
DEFERRED_TOOLS: dict[str, object] = {"brain_explore": _deferred_brain_explore}
def register_deferred_tool(name: str, handler: object) -> None:
    DEFERRED_TOOLS[str(name)] = handler
def broker_call(server: str, tool: str, arguments: dict | None = None, *, sock: str | None = None, token: str | None = None, timeout: float = 30.0, method: str = "tools/call"):
    ep = sock if sock is not None else os.environ.get("CHAOS_MCP_BROKER_SOCK", "")
    tok = token if token is not None else os.environ.get("CHAOS_MCP_BROKER_TOKEN", "")
    if not ep or not tok: raise PermissionError("CHAOS_MCP_BROKER_SOCK and CHAOS_MCP_BROKER_TOKEN required")
    if ep.startswith("tcp://"):
        parsed = urllib.parse.urlparse(ep)
        host = (parsed.hostname or "").strip()
        if not host or parsed.port is None or not _is_loopback_host(host):
            raise PermissionError(f"non-loopback broker endpoint refused: {ep!r}")
        client = socket.create_connection((host, parsed.port), timeout=timeout)
    else:
        client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM); client.settimeout(timeout); client.connect(ep)
    with client:
        client.sendall((json.dumps({"token": tok, "method": method, "server": server, "tool": tool, "arguments": arguments or {}}, separators=(",", ":")) + "\n").encode("utf-8"))
        resp = json.loads(_recv_line(client, timeout=timeout).decode("utf-8"))
    if resp.get("ok"): return resp.get("result")
    err = str(resp.get("error") or "broker call failed")
    if resp.get("code") == 403:
        exc = PermissionError(err)
        if resp.get("approval"): exc.approval = resp["approval"]  # type: ignore[attr-defined]
        raise exc
    raise RuntimeError(err)
def broker_status(project: Path) -> dict | None:
    rec = _read_lease(_broker_state_path(project))
    if not rec: return None
    if not _lease_alive(rec) or time.time() >= float(rec.get("expires_wall") or 0):
        _broker_state_path(project).unlink(missing_ok=True); return None
    return {"pid": rec.get("pid"), "endpoint": rec.get("endpoint"), "expires_wall": rec.get("expires_wall")}
def stop_broker(project: Path) -> bool:
    sp = _broker_state_path(project); rec = _read_lease(sp)
    if not rec: return False
    try: broker_call("", "", sock=str(rec.get("endpoint") or ""), token=str(rec.get("token") or ""), method="shutdown", timeout=2.0)
    except Exception:
        pid = rec.get("pid")
        if isinstance(pid, int) and _lease_alive(rec): proc_utils.terminate_process(pid, tree=True, timeout=0.5)
    sp.unlink(missing_ok=True); return True
def serve_broker(project: Path, ttl: int = BROKER_DEFAULT_TTL) -> int:
    b = McpBroker(project, ttl=ttl)
    try:
        while not b._stop.is_set() and time.monotonic() < b.expires_at: time.sleep(0.2)
    finally: b.close()
    return 0
def main(argv: list[str]) -> int:
    if len(argv) >= 4 and argv[0] == "--serve-lease":
        name = argv[1]
        if argv[2] != "--project":
            return 2
        return serve_lease(Path(argv[3]), name)
    if len(argv) >= 3 and argv[0] == "--serve-broker" and argv[1] == "--project":
        ttl = int(argv[3]) if len(argv) >= 4 else BROKER_DEFAULT_TTL
        return serve_broker(Path(argv[2]), ttl=ttl)
    return 2
if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
