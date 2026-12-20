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
import secrets
import socket
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from runtime import atomic_io, proc_utils
from runtime.mcp_cli_config import load_merged_servers, server_entry_scope, validate_server_entry
from runtime.mcp_cli_transport import open_client

MAX_REQUEST_BYTES = 4 * 1024 * 1024


def session_dir(project: Path) -> Path:
    return Path(project) / ".chaos-engine-state" / "mcp-sessions"


def lease_path(project: Path, name: str) -> Path:
    safe = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in name)
    return session_dir(project) / f"{safe}.json"


def _write_lease(path: Path, payload: dict) -> None:
    atomic_io.atomic_write_json(path, payload, indent=None)
    if os.name != "nt":
        with contextlib.suppress(OSError):
            os.chmod(path, 0o600)


def _pid_alive(pid: object) -> bool:
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        return False
    if os.name == "nt":
        if hasattr(proc_utils, "pid_alive"):
            return bool(proc_utils.pid_alive(pid))
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _acquire_spawn_lock(lock_path: Path, stale_sec: float) -> int | None:
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    for _ in range(2):
        try:
            fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            try:
                if time.time() - lock_path.stat().st_mtime > stale_sec:
                    lock_path.unlink(missing_ok=True)
                    continue
            except OSError:
                continue
            return None
        os.write(fd, str(os.getpid()).encode("ascii"))
        return fd
    return None


def _release_spawn_lock(fd: int, lock_path: Path) -> None:
    with contextlib.suppress(OSError):
        os.close(fd)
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
            if not secrets.compare_digest(supplied, token):
                self.send_response(401)
                self.end_headers()
                return
            raw_len = (self.headers.get("Content-Length") or "0").strip()
            try:
                length = int(raw_len)
            except ValueError:
                self._reply(400, {"ok": False, "error": "invalid Content-Length"})
                return
            if length < 0 or length > MAX_REQUEST_BYTES:
                self._reply(413, {"ok": False, "error": "request body exceeds limit"})
                return
            try:
                raw_body = self.rfile.read(length) if length else b"{}"
                body = json.loads(raw_body.decode("utf-8")) if raw_body else {}
            except (UnicodeDecodeError, json.JSONDecodeError):
                self._reply(400, {"ok": False, "error": "invalid JSON body"})
                return
            if not isinstance(body, dict):
                self._reply(400, {"ok": False, "error": "JSON body must be an object"})
                return
            with call_lock:
                state["last"] = time.monotonic()
                record = _read_lease(path) or {}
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
    lease = _read_lease(path)
    timeout = float(params.get("timeout") or entry.get("callTimeoutSec") or 30)
    startup = int(entry.get("startupTimeoutSec") or 20)
    if lease is not None:
        if not _pid_alive(lease.get("pid")):
            path.unlink(missing_ok=True)
            lease = None
        else:
            try:
                payload = _post(lease, {"method": method, "params": params}, timeout)
            except (TimeoutError, socket.timeout) as exc:
                raise TimeoutError(f"lease call timed out for {name}: {method}") from exc
            except urllib.error.HTTPError as exc:
                raise RuntimeError(f"lease HTTP error {exc.code} for {name}") from exc
            except Exception as exc:  # noqa: BLE001 - re-spawn only on dead/refused transport
                if not _is_connect_failure(exc):
                    raise
                if _pid_alive(lease.get("pid")):
                    raise
                path.unlink(missing_ok=True)
            else:
                if payload.get("ok"):
                    return payload.get("result")
                raise RuntimeError(str(payload.get("error") or "lease call failed"))
    lock_fd = _acquire_spawn_lock(lock_path, stale_sec=max(10.0, float(startup)))
    try:
        if lock_fd is not None:
            fresh = _read_lease(path)
            if fresh is None or not _pid_alive(fresh.get("pid")):
                if fresh is not None:
                    path.unlink(missing_ok=True)
                _spawn(project, name)
        deadline = time.monotonic() + startup
        while time.monotonic() < deadline:
            lease = _read_lease(path)
            if lease and lease.get("port") and lease.get("token"):
                if not _pid_alive(lease.get("pid")):
                    path.unlink(missing_ok=True)
                    time.sleep(0.05)
                    continue
                try:
                    payload = _post(lease, {"method": method, "params": params}, timeout)
                except (TimeoutError, socket.timeout) as exc:
                    raise TimeoutError(f"lease call timed out for {name}: {method}") from exc
                except Exception:
                    time.sleep(0.05)
                    continue
                if payload.get("ok"):
                    return payload.get("result")
                raise RuntimeError(str(payload.get("error") or "lease call failed"))
            time.sleep(0.05)
        raise TimeoutError(f"lease for {name} did not start")
    finally:
        if lock_fd is not None:
            _release_spawn_lock(lock_fd, lock_path)


def lease_status(project: Path) -> list[dict]:
    folder = session_dir(project)
    rows = []
    if not folder.is_dir():
        return rows
    for path in sorted(folder.glob("*.json")):
        lease = _read_lease(path)
        if not lease:
            continue
        if not _pid_alive(lease.get("pid")):
            path.unlink(missing_ok=True)
            continue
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
    targets = list(session_dir(project).glob("*.json")) if name == "--all" else [lease_path(project, name)]
    stopped = False
    for path in targets:
        lease = _read_lease(path)
        if not lease:
            path.unlink(missing_ok=True)
            continue
        pid = lease.get("pid")
        if not _pid_alive(pid):
            path.unlink(missing_ok=True)
            continue
        try:
            _post(lease, {"method": "shutdown", "params": {}}, 2)
        except Exception:
            if isinstance(pid, int):
                proc_utils.terminate_process(pid, tree=False, timeout=0.5)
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
