"""Opt-in per-server lease. Loopback only. The process exits at idle timeout."""

from __future__ import annotations

import sys
from pathlib import Path

_HARNESS = Path(__file__).resolve().parents[1]
if str(_HARNESS) not in sys.path:
    sys.path.insert(0, str(_HARNESS))

import contextlib
import errno
import json
import os
import re
import secrets
import socket
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from runtime import atomic_io, proc_utils, user_paths
from runtime.mcp_cli_config import load_merged_servers, server_entry_scope, validate_server_entry
from runtime.mcp_cli_transport import open_client

MAX_REQUEST_BYTES = 4 * 1024 * 1024
_ASCII_DIGITS = re.compile(r"^[0-9]+$")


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
                # Re-verify staleness immediately before unlinking to avoid racing a fresh writer.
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
            supplied = self.headers.get("X-CE-MCP-Token", "")
            if not secrets.compare_digest(supplied.encode("utf-8", "surrogateescape"), token.encode("utf-8")):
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
                raise RuntimeError(_http_error_detail(exc, f"lease HTTP error {exc.code} for {name}")) from exc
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
                    raise RuntimeError(_http_error_detail(exc, f"lease HTTP error {exc.code} for {name}")) from exc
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
    return stopped


def main(argv: list[str]) -> int:
    if len(argv) >= 4 and argv[0] == "--serve-lease":
        name = argv[1]
        if argv[2] != "--project":
            return 2
        return serve_lease(Path(argv[3]), name)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
