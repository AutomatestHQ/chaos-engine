"""Opt-in per-server lease. Loopback only. The process exits at idle timeout."""

from __future__ import annotations

import sys
from pathlib import Path

_HARNESS = Path(__file__).resolve().parents[1]
if str(_HARNESS) not in sys.path:
    sys.path.insert(0, str(_HARNESS))

import json
import os
import secrets
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from runtime import atomic_io, proc_utils
from runtime.mcp_cli_config import load_merged_servers, validate_server_entry
from runtime.mcp_cli_transport import open_client


def session_dir(project: Path) -> Path:
    return Path(project) / ".chaos-engine-state" / "mcp-sessions"


def lease_path(project: Path, name: str) -> Path:
    safe = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in name)
    return session_dir(project) / f"{safe}.json"


def _write_lease(path: Path, payload: dict) -> None:
    atomic_io.atomic_write_json(path, payload, indent=None)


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
    scope = "user"
    proj_file = Path(project) / ".chaos-engine" / "mcp-cli.json"
    if proj_file.is_file():
        try:
            if name in (json.loads(proj_file.read_text(encoding="utf-8")).get("mcpServers") or {}):
                scope = "project"
        except (OSError, ValueError):
            pass
    errors = validate_server_entry(name, entry, scope=scope)
    if errors:
        print("; ".join(errors), file=sys.stderr)
        return 1
    client = open_client(entry)
    token = secrets.token_hex(32)
    idle = int(entry.get("idleTimeoutSec") or 120)
    state = {"last": time.monotonic()}
    path = lease_path(project, name)

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            supplied = self.headers.get("X-CE-MCP-Token", "")
            if not secrets.compare_digest(supplied, token):
                self.send_response(401)
                self.end_headers()
                return
            length = int(self.headers.get("Content-Length") or "0")
            body = json.loads(self.rfile.read(length) or b"{}")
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


def call_via_lease(project: Path, name: str, entry: dict, method: str, params: dict):
    project = Path(project)
    path = lease_path(project, name)
    lease = _read_lease(path)
    timeout = float(params.get("timeout") or entry.get("callTimeoutSec") or 30)
    if lease is not None:
        try:
            payload = _post(lease, {"method": method, "params": params}, timeout)
        except Exception:
            payload = None
        else:
            if payload.get("ok"):
                return payload.get("result")
            raise RuntimeError(str(payload.get("error") or "lease call failed"))
    _spawn(project, name)
    deadline = time.monotonic() + int(entry.get("startupTimeoutSec") or 20)
    while time.monotonic() < deadline:
        lease = _read_lease(path)
        if lease and lease.get("port") and lease.get("token"):
            try:
                payload = _post(lease, {"method": method, "params": params}, timeout)
            except Exception:
                time.sleep(0.05)
                continue
            if payload.get("ok"):
                return payload.get("result")
            raise RuntimeError(str(payload.get("error") or "lease call failed"))
        time.sleep(0.05)
    raise TimeoutError(f"lease for {name} did not start")


def lease_status(project: Path) -> list[dict]:
    folder = session_dir(project)
    rows = []
    if not folder.is_dir():
        return rows
    for path in sorted(folder.glob("*.json")):
        lease = _read_lease(path)
        if not lease:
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
            continue
        try:
            _post(lease, {"method": "shutdown", "params": {}}, 2)
        except Exception:
            pid = lease.get("pid")
            if isinstance(pid, int):
                proc_utils.terminate_process(pid, tree=False, timeout=0.5)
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
