"""Offline MCP CLI: stateless exit, refused proxy shape, lease idle expiry."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
import threading
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "harness" / "tool.py"

MOCK = textwrap.dedent(
    """\
    import json, os, sys
    from pathlib import Path
    counter = Path(os.environ["MCP_COUNTER"])
    while True:
        line = sys.stdin.readline()
        if not line:
            break
        msg = json.loads(line)
        method = msg.get("method")
        if method == "notifications/initialized":
            continue
        if method == "initialize":
            result = {"protocolVersion": "2024-11-05", "capabilities": {}}
        elif method == "tools/call":
            count = int(counter.read_text() or "0") + 1 if counter.is_file() else 1
            counter.write_text(str(count))
            result = {"content": [{"type": "text", "text": f"{os.getpid()}:{count}"}]}
        else:
            result = {}
        if "id" in msg:
            sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": result}) + "\\n")
            sys.stdout.flush()
    """
)


def _run(project: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["MCP_COUNTER"] = str(project / "count.txt")
    return subprocess.run([sys.executable, str(TOOL), "mcp", "--project", str(project), *args], cwd=project, env=env, text=True, capture_output=True, check=False, )


def _write_server(project: Path, name: str, *, mode: str, idle: int) -> None:
    mock = project / "mock_mcp.py"
    mock.write_text(MOCK, encoding="utf-8")
    config = project / ".chaos-engine" / "mcp-cli.json"
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(json.dumps({"mcpServers": {name: {"transport": "stdio", "command": sys.executable, "args": [str(mock)], "mode": mode, "idleTimeoutSec": idle, "callTimeoutSec": 10, "startupTimeoutSec": 20, }}}), encoding="utf-8", )


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def test_stateless_call_exits_after_one_call(tmp_path: Path) -> None:
    _write_server(tmp_path, "demo", mode="stateless", idle=120)
    first = _run(tmp_path, "call", "demo", "echo", "--json", "{}")
    assert first.returncode == 0, first.stderr
    pid_text, count = first.stdout.strip().split(":")
    assert count == "1"
    assert not _alive(int(pid_text))
    assert not (tmp_path / ".chaos-engine-state" / "mcp-sessions").exists()
    second = _run(tmp_path, "call", "demo", "echo", "--json", "{}")
    assert second.returncode == 0, second.stderr
    second_pid, second_count = second.stdout.strip().split(":")
    assert second_count == "2"
    assert second_pid != pid_text
    assert not _alive(int(second_pid))


def test_missing_server_fails_closed(tmp_path: Path) -> None:
    completed = _run(tmp_path, "call", "absent", "echo", "--json", "{}")
    assert completed.returncode != 0
    assert "missing server" in completed.stderr


def test_proxy_shape_is_refused(tmp_path: Path) -> None:
    completed = _run(tmp_path, "add", "wrap", "--command", "npx", "--arg", "mcp-proxy", "--scope", "project", )
    assert completed.returncode != 0
    assert "proxy" in completed.stderr.casefold()
    assert not (tmp_path / ".chaos-engine" / "mcp-cli.json").exists()


def test_stateful_lease_reuses_process_then_expires(tmp_path: Path) -> None:
    _write_server(tmp_path, "live", mode="stateful", idle=10)
    first = _run(tmp_path, "call", "live", "echo", "--json", "{}")
    assert first.returncode == 0, first.stderr
    pid_text, count = first.stdout.strip().split(":")
    assert count == "1"
    second = _run(tmp_path, "call", "live", "echo", "--json", "{}")
    assert second.returncode == 0, second.stderr
    second_pid, second_count = second.stdout.strip().split(":")
    assert second_pid == pid_text
    assert second_count == "2"
    assert _alive(int(pid_text))
    status = _run(tmp_path, "session", "status")
    assert status.returncode == 0, status.stderr
    rows = json.loads(status.stdout)
    assert rows and rows[0]["server"] == "live"
    lease = json.loads(next((tmp_path / ".chaos-engine-state" / "mcp-sessions").glob("*.json")).read_text())
    request = urllib.request.Request(f"http://127.0.0.1:{lease['port']}/", data=b"{}", headers={"X-CE-MCP-Token": "nope"}, method="POST", )
    try:
        urllib.request.urlopen(request, timeout=2)
        raise AssertionError("wrong token was accepted")
    except urllib.error.HTTPError as error:
        assert error.code == 401
    folder = tmp_path / ".chaos-engine-state" / "mcp-sessions"
    expired = threading.Event()

    def _watch() -> None:
        while _alive(int(pid_text)) or any(folder.glob("*.json")):
            if expired.wait(0.2):
                return
        expired.set()

    waiter = threading.Thread(target=_watch, daemon=True)
    waiter.start()
    assert expired.wait(15), "lease did not exit after idle timeout"
    waiter.join(timeout=1)
    assert not any(folder.glob("*.json"))
    assert not _alive(int(pid_text))


def test_mcp_output_policy_flatten_and_override_fallback_976() -> None:
    sys.path.insert(0, str(ROOT / "harness"))
    from runtime import mcp_cli_config, mcp_cli_transport

    text = ("مرحبا🚀" * 40) + "TAIL"
    for budget in (120, 60, 12):
        out = mcp_cli_transport.truncate_tool_output_utf8(text, budget)
        assert len(out.encode("utf-8")) <= budget
    res = {
        "callId": "cid-9",
        "outputSchema": {"type": "object"},
        "structuredContent": {"count": 3},
        "content": [{"type": "image", "data": "AA=="}],
    }
    proc = mcp_cli_transport.apply_tool_output_policy(res, max_tool_output_bytes=80, flatten_structured_content=True)
    assert "outputSchema" not in proc
    assert "structuredContent" not in proc
    assert proc["callId"] == "cid-9"
    assert proc["content"][0] == {"type": "image", "data": "AA=="}
    assert json.loads(proc["content"][1]["text"]) == {"count": 3}
    multi = mcp_cli_transport.apply_tool_output_policy(
        {"content": [{"type": "text", "text": "a" * 80}, {"type": "text", "text": "b" * 80}]},
        max_tool_output_bytes=100,
    )
    assert sum(len(b["text"].encode("utf-8")) for b in multi["content"]) <= 100
    assert "structuredContent" in mcp_cli_transport._apply_entry_policy({"flattenStructuredContent": "false"}, {"structuredContent": {"k": 1}, "content": []})

    warns: list[str] = []
    tools = [
        {"name": "alpha", "description": "orig-a", "meta": {"alt": "override-a"}},
        {"name": "beta", "description": "orig-b"},
    ]
    out_tools = mcp_cli_transport.apply_description_overrides(
        tools,
        {"alpha": {"paths": ["missing.x", "meta.alt"]}, "beta": {"paths": ["missing.y"]}},
        warn=warns.append,
    )
    assert [t["name"] for t in out_tools] == ["alpha", "beta"]
    assert out_tools[0]["description"] == "override-a"
    assert out_tools[1]["description"] == "orig-b"
    assert len(warns) == 1 and "beta" in warns[0]

    assert any("maxToolOutputBytes" in e for e in mcp_cli_config.validate_server_entry("demo", {"transport": "stdio", "command": "echo", "maxToolOutputBytes": True}, scope="project"))
    assert any("flattenStructuredContent" in e for e in mcp_cli_config.validate_server_entry("demo", {"transport": "stdio", "command": "echo", "flattenStructuredContent": "yes"}, scope="project"))
    assert mcp_cli_config.validate_server_entry("demo", {"transport": "stdio", "command": "echo", "maxToolOutputBytes": 2048, "flattenStructuredContent": True}, scope="project") == []
    for bad_ov in ({"a": {"paths": [""]}}, {"a": {"paths": []}}, {"": {"paths": ["meta.d"]}}, {"a": {"paths": ["meta.d"], "extra": 1}}, {"a": {"paths": ["meta..d"]}}):
        assert any("descriptionOverrides" in e for e in mcp_cli_config.validate_server_entry("demo", {"transport": "stdio", "command": "echo", "descriptionOverrides": bad_ov}, scope="user")), bad_ov
    assert mcp_cli_config.validate_server_entry("demo", {"transport": "stdio", "command": "echo", "descriptionOverrides": {"a": {"paths": ["meta.d"]}}}, scope="user") == []
    assert mcp_cli_transport._apply_list_tools_policy({"descriptionOverrides": {"a": {"paths": ["meta.d"]}}}, {"tools": [{"name": "a", "description": "old", "meta": {"d": "new"}}]})["tools"][0]["description"] == "new"


def test_mcp_lease_validates_entry_and_read_resource_policy_984(tmp_path: Path) -> None:
    from runtime import mcp_cli_config, mcp_cli_lease, mcp_cli_transport

    cfg = tmp_path / ".chaos-engine" / "mcp-cli.json"
    cfg.parent.mkdir(parents=True)
    cfg.write_text(json.dumps({"mcpServers": {"bad": {"transport": "stdio", "command": "mcp-proxy", "mode": "stateful"}, "ov": {"transport": "stdio", "command": "/opt/a.jar", "mode": "stateful"}}}), encoding="utf-8")
    ucfg = tmp_path / ".chaos-engine-user" / "mcp-cli.json"
    ucfg.parent.mkdir(parents=True)
    ucfg.write_text(json.dumps({"mcpServers": {"ov": {"transport": "stdio", "command": "/opt/u.jar", "mode": "stateful"}}}), encoding="utf-8")
    assert mcp_cli_lease.serve_lease(tmp_path, "bad") == 1
    assert mcp_cli_config.server_entry_scope(tmp_path, "ov") == "user"
    assert mcp_cli_config.server_entry_scope(tmp_path, "bad") == "project"
    assert mcp_cli_config.server_entry_scope(tmp_path, "pack-only") == "project"
    client = object.__new__(mcp_cli_transport.StdioMcpClient)
    client.entry = {"maxToolOutputBytes": 16}
    client.request = lambda *_a, **_k: {"contents": [{"uri": "file:///a", "mimeType": "text/plain", "text": "x" * 200}]}
    out = client.read_resource("file:///a", 5)
    assert "content" not in out and len(out["contents"][0]["text"].encode("utf-8")) <= 16
    client.request = lambda *_a, **_k: {
        "contents": [
            {"uri": "file:///b", "mimeType": "application/octet-stream", "blob": "a" * 12},
            {"uri": "file:///t", "mimeType": "text/plain", "text": "x" * 20},
        ]
    }
    mixed = client.read_resource("file:///b", 5)
    assert len(mixed["contents"][1]["text"].encode("utf-8")) == 4


def test_wp17_presets_loopback_bearer_and_transport_lease_hardening(tmp_path: Path, monkeypatch) -> None:
    import io
    import pytest
    import queue
    import socket
    import stat
    from runtime import mcp_cli_config, mcp_cli_lease, mcp_cli_transport

    # Presets: chaos-control (stdio default + http env) & shaft-mcp gateway
    monkeypatch.delenv("CHAOS_CONTROL_HTTP_URL", raising=False)
    cc = mcp_cli_config.BUILTIN_PRESETS["chaos-control"]()
    assert cc["transport"] == "stdio" and cc["mode"] == "stateful" and cc["loopbackOnly"] is True
    assert mcp_cli_config.validate_server_entry("chaos-control", cc, scope="project") == []
    sm = mcp_cli_config.BUILTIN_PRESETS["shaft-mcp"]()
    assert sm["env"]["SHAFT_MCP_TOOLSETS"] == "gateway"
    assert mcp_cli_config.validate_server_entry("shaft-mcp", sm, scope="project") == []

    # Reject non-loopback HTTP, missing spkiPin on remote HTTPS, missing/short bearer, and wildcard CLI args
    assert any("non-loopback HTTP" in e for e in mcp_cli_config.validate_server_entry("chaos-control", {"transport": "http", "url": "http://0.0.0.0:8787/mcp", "headers": {"Authorization": "Bearer ${CHAOS_MCP_BEARER_TOKEN}"}}, scope="project"))
    valid_pin = "sha256/" + "A" * 43 + "="
    assert any("spkiPin" in e for e in mcp_cli_config.validate_server_entry("chaos-control", {"transport": "http", "url": "https://remote.example:8787/mcp", "spkiPin": "sha256/abc", "headers": {"Authorization": "Bearer ${CHAOS_MCP_BEARER_TOKEN}"}}, scope="project"))
    assert mcp_cli_config.validate_server_entry("chaos-control", {"transport": "http", "url": "https://remote.example:8787/mcp", "spkiPin": valid_pin, "headers": {"Authorization": "Bearer ${CHAOS_MCP_BEARER_TOKEN}"}}, scope="project") == []
    assert mcp_cli_config.validate_server_entry("shaft_mcp", {"transport": "http", "url": "http://0.0.0.0:8787/mcp", "headers": {"Authorization": "Bearer ${CHAOS_MCP_BEARER_TOKEN}"}}, scope="project")
    assert any("duplicate Authorization" in e for e in mcp_cli_config.validate_server_entry("chaos-control", {"transport": "http", "url": "http://127.0.0.1:8787/mcp", "headers": {"authorization": "Bearer " + "a" * 16, "Authorization": "Bearer short"}}, scope="user"))
    assert any("userinfo" in e for e in mcp_cli_config.validate_server_entry("chaos-control", {"transport": "http", "url": "http://u:p@127.0.0.1:8787/mcp", "headers": {"Authorization": "Bearer ${CHAOS_MCP_BEARER_TOKEN}"}}, scope="project"))
    assert any("non-loopback HTTP/WS" in e for e in mcp_cli_config.validate_server_entry("chaos-control", {"transport": "stdio", "command": "python3", "args": ["--http", "ws://0.0.0.0:8787"]}, scope="project"))
    for bad_secret in (
        "Bearer ${CHAOS_MCP_BEARER_TOKEN}leaked",
        "Bearer ${CHAOS_MCP_BEARER_TOKEN} secret123",
        "Bearer ${CHAOS_MCP_BEARER_TOKEN},secret123",
        "bearer secret123456",
        "Bearer\tsecret123456",
        "Bearer literal_token_123456",
    ):
        assert any("literal secrets" in e for e in mcp_cli_config.validate_server_entry("chaos-control", {"transport": "http", "url": "http://127.0.0.1:8787/mcp", "headers": {"Authorization": bad_secret}}, scope="project")), bad_secret
    assert any("Bearer" in e for e in mcp_cli_config.validate_server_entry("chaos-control", {"transport": "http", "url": "http://127.0.0.1:8787/mcp"}, scope="user"))
    assert any("16 chars" in e for e in mcp_cli_config.validate_server_entry("chaos-control", {"transport": "http", "url": "http://127.0.0.1:8787/mcp", "headers": {"Authorization": "Bearer short"}}, scope="user"))
    assert any("non-loopback HTTP/WS bind" in e for e in mcp_cli_config.validate_server_entry("chaos-control", {"transport": "stdio", "command": "python3", "args": ["--http", "0.0.0.0:8787"]}, scope="project"))
    # Adv R2 M4/m2/N2/N3 regressions: endpoint scheme enforcement, non-secret words allowed, SPKI padding char, whitespace header key
    assert any("unsupported endpoint scheme" in e for e in mcp_cli_config.validate_server_entry("chaos-control", {"transport": "http", "url": "ws://127.0.0.1:8787/mcp", "headers": {"Authorization": "Bearer ${TOK}"}}, scope="project"))
    assert any("URL scheme required" in e for e in mcp_cli_config.validate_server_entry("chaos-control", {"transport": "http", "url": "127.0.0.1:8787/mcp", "headers": {"Authorization": "Bearer ${TOK}"}}, scope="project"))
    assert not any("literal secrets" in e for e in mcp_cli_config.validate_server_entry("demo", {"transport": "stdio", "command": "tool", "args": ["TASK-1", "RISK-2", "Mask-a", "mask-a"]}, scope="project"))
    assert any("literal secrets" in e for e in mcp_cli_config.validate_server_entry("demo", {"transport": "http", "url": "http://127.0.0.1:8787/mcp", "headers": {"Authorization": "Bearer\u00a0real-secret"}}, scope="project"))
    assert any("spkiPin" in e for e in mcp_cli_config.validate_server_entry("chaos-control", {"transport": "https", "url": "https://example.test/mcp", "spkiPin": "sha256/" + "A" * 42 + "B=", "headers": {"Authorization": "Bearer ${TOK}"}}, scope="project"))
    assert any("duplicate Authorization" in e for e in mcp_cli_config.validate_server_entry("chaos-control", {"transport": "http", "url": "http://127.0.0.1:8787/mcp", "headers": {"Authorization": "Bearer ${A}", " authorization ": "Bearer ${B}"}}, scope="project"))

    # Transport _read_loop: malformed, negative, oversized, duplicate, reordered, and truncated Content-Length fail fast
    for label, stream_bytes, needle in (
        ("bad_int", b"Content-Length: nope\r\n\r\n", "invalid Content-Length"),
        ("plus_int", b"Content-Length: +5\r\n\r\n", "invalid Content-Length"),
        ("under_int", b"Content-Length: 1_0\r\n\r\n", "invalid Content-Length"),
        ("negative", b"Content-Length: -5\r\n\r\n", "invalid Content-Length"),
        ("dup_cl", b"Content-Length: 2\r\nContent-Length: 2\r\n\r\n{}", "duplicate Content-Length"),
        ("missing_cl", b"Content-Type: application/json\r\n\r\n{}", "missing Content-Length"),
        ("oversized", f"Content-Length: {mcp_cli_transport.MAX_FRAME_BYTES + 1}\r\n\r\n".encode(), "out of bounds"),
        ("huge_digits", b"Content-Length: " + b"9" * 5000 + b"\r\n\r\n", "out of bounds"),
        ("truncated", b"Content-Length: 50\r\n\r\nshort", "truncated MCP frame"),
    ):
        c = object.__new__(mcp_cli_transport.StdioMcpClient)
        c.proc = type("P", (), {"stdout": io.BytesIO(stream_bytes)})()
        c._queue = queue.Queue()
        c._reader_error = ""
        c._read_loop()
        assert needle in c._reader_error, (label, c._reader_error)
        assert c._queue.get_nowait() == b""
    c_reord = object.__new__(mcp_cli_transport.StdioMcpClient)
    c_reord.proc = type("P", (), {"stdout": io.BytesIO(b"Content-Type: application/json\r\nContent-Length: 2\r\n\r\n{}")})()
    c_reord._queue = queue.Queue()
    c_reord._reader_error = ""
    c_reord._read_loop()
    assert c_reord._reader_error == "" and c_reord._queue.get_nowait() == b"{}"

    # Adv R2 m1: _cert_spki_pin DER bounds validation (valid minimal, truncated, indefinite, trailing bytes)
    def _der(tag: int, payload: bytes) -> bytes:
        n = len(payload)
        ln = bytes([n]) if n < 0x80 else bytes([0x80 | ((n.bit_length() + 7) // 8)]) + n.to_bytes((n.bit_length() + 7) // 8, "big")
        return bytes([tag]) + ln + payload
    spki_der = _der(0x30, _der(0x03, b"\x00key"))
    tbs = _der(0x30, _der(0xA0, _der(0x02, b"\x02")) + _der(0x02, b"\x01") * 5 + spki_der)
    cert_der = _der(0x30, tbs + _der(0x30, b"") + _der(0x03, b"\x00"))
    pin_ok = mcp_cli_transport.HttpMcpClient._cert_spki_pin(cert_der)
    assert mcp_cli_config.SPKI_PIN_RE.fullmatch(pin_ok)
    for bad_der in (cert_der[:4], bytes([0x30, 0x80, 0x00, 0x00]), cert_der + b"\x00"):
        with pytest.raises(ValueError):
            mcp_cli_transport.HttpMcpClient._cert_spki_pin(bad_der)

    # Lease: 0o600 perms, dead PID cleanup, no duplicate spawn on URLError(TimeoutError), cold-start HTTPError(500) fails immediately
    lp = mcp_cli_lease.lease_path(tmp_path, "dead")
    mcp_cli_lease._write_lease(lp, {"pid": 99999999, "port": 1, "token": "t", "idle_timeout_sec": 10})
    if os.name != "nt":
        assert stat.S_IMODE(lp.stat().st_mode) == 0o600
        assert stat.S_IMODE(lp.parent.stat().st_mode) == 0o700
    assert mcp_cli_lease.lease_status(tmp_path) == []
    assert not lp.exists()
    mcp_cli_lease._write_lease(lp, {"pid": 99999999, "port": 1, "token": "t", "idle_timeout_sec": 10})
    assert mcp_cli_lease.stop_lease(tmp_path, "dead") is False
    assert not lp.exists()
    # Adv R2 M2: fresh empty spawn lock must not be stolen within grace window
    empty_lock = tmp_path / "fresh.spawn.lock"
    empty_lock.write_text("", encoding="utf-8")
    assert mcp_cli_lease._acquire_spawn_lock(empty_lock, stale_sec=10.0) is None
    assert empty_lock.exists()
    alive_lp = mcp_cli_lease.lease_path(tmp_path, "alive")
    mcp_cli_lease._write_lease(alive_lp, {"pid": os.getpid(), "port": 1, "token": "t", "idle_timeout_sec": 10})
    spawned: list[str] = []
    monkeypatch.setattr(mcp_cli_lease, "_spawn", lambda *_a: spawned.append("spawn"))
    monkeypatch.setattr(mcp_cli_lease, "_post", lambda *_a, **_k: (_ for _ in ()).throw(urllib.error.URLError(socket.timeout("slow"))))
    with pytest.raises(TimeoutError):
        mcp_cli_lease.call_via_lease(tmp_path, "alive", {"callTimeoutSec": 1}, "tools/call", {})
    assert spawned == []
    # Cold-start HTTPError(500) must raise RuntimeError with JSON detail on first call (never loop)
    calls = 0
    def _boom_500(*_a, **_k):
        nonlocal calls
        calls += 1
        raise urllib.error.HTTPError("http://127.0.0.1:1/", 500, "err", {}, io.BytesIO(b'{"ok":false,"error":"tool-boom"}'))
    cold_lp = mcp_cli_lease.lease_path(tmp_path, "cold")
    monkeypatch.setattr(mcp_cli_lease, "_spawn", lambda *_a: mcp_cli_lease._write_lease(cold_lp, {"pid": os.getpid(), "port": 1, "token": "t", "idle_timeout_sec": 10}))
    monkeypatch.setattr(mcp_cli_lease, "_post", _boom_500)
    with pytest.raises(RuntimeError, match="tool-boom"):
        mcp_cli_lease.call_via_lease(tmp_path, "cold", {"callTimeoutSec": 1, "startupTimeoutSec": 2}, "tools/call", {})
    assert calls == 1
    # Adv R2 M1: live stateful lease graceful stop waits for exit and unlinks lease file
    grace_dir = tmp_path / "grace"
    grace_dir.mkdir()
    _write_server(grace_dir, "grace", mode="stateful", idle=60)
    call_res = _run(grace_dir, "call", "grace", "echo", "--json", "{}")
    assert call_res.returncode == 0, call_res.stderr
    grace_lp = mcp_cli_lease.lease_path(grace_dir, "grace")
    assert grace_lp.is_file()
    monkeypatch.undo()
    assert mcp_cli_lease.stop_lease(grace_dir, "grace") is True
    assert not grace_lp.exists()

    # Add-on pack chaos-control CLI smoke (incl. malformed IPv6 URL)
    ctl = ROOT / "addons" / "chaos-control" / "scripts" / "chaos_ctl.py"
    doc = subprocess.run([sys.executable, str(ctl), "doctor", "--json"], capture_output=True, text=True, check=False)
    assert doc.returncode == 0 and json.loads(doc.stdout)["maxApprovals"] == 1
    assert subprocess.run([sys.executable, str(ctl), "validate-bind", "--url", "http://0.0.0.0:8787/mcp"], capture_output=True, text=True, check=False).returncode == 1
    assert subprocess.run([sys.executable, str(ctl), "validate-bind", "--url", "http://[bad"], capture_output=True, text=True, check=False).returncode == 1
    assert subprocess.run([sys.executable, str(ctl), "validate-bind", "--url", "http://127.0.0.1:8787/mcp"], capture_output=True, text=True, check=False).returncode == 0
    # assert-justified: #1073 adds voice-duplex-session and desktop-bench-doctor
    assert json.loads(subprocess.check_output([sys.executable, str(ctl), "skills"], text=True))["skills"] == [
        "browser-attach", "desktop-bench-doctor", "desktop-live", "fullstack-api-db-cli", "mobile-live", "visual-oculix", "voice-duplex-session"
    ]


def test_user_scoped_workspace_state_isolation_and_legacy_fallback(tmp_path: Path, monkeypatch) -> None:
    """User-scoped workspaces keep state out-of-tree even with harness/tool.py; legacy trust checks hold."""
    # assert-justified: split clean user-scoped repo from pre-existing .chaos-engine-state legacy repo
    sys.path.insert(0, str(ROOT / "harness"))
    from runtime import mcp_cli_lease, user_paths

    user_state = tmp_path / "user-state"
    monkeypatch.setenv("CHAOS_ENGINE_HOOK_LAYER", "user")
    monkeypatch.setenv("XDG_STATE_HOME", str(user_state))
    # Clean user-scoped repo containing harness/tool.py must NOT pollute in-tree
    clean_repo = tmp_path / "clean-repo"
    (clean_repo / "harness").mkdir(parents=True)
    (clean_repo / "harness" / "tool.py").write_text("# source checkout\n", encoding="utf-8")
    assert user_paths.is_user_scoped_workspace(clean_repo) is True
    sd = mcp_cli_lease.session_dir(clean_repo)
    assert sd != clean_repo / ".chaos-engine-state" / "mcp-sessions"
    assert sd.is_relative_to(user_state)
    # Legacy trust checks: missing pid_start_token ignored, owned dead token reaped, symlink rejected
    repo = tmp_path / "legacy-repo"
    legacy_dir = repo / ".chaos-engine-state" / "mcp-sessions"
    legacy_dir.mkdir(parents=True)
    untrusted = legacy_dir / "untrusted.json"
    untrusted.write_text(json.dumps({"pid": os.getpid(), "port": 1, "token": "t", "idle_timeout_sec": 10}), encoding="utf-8")
    if os.name != "nt":
        os.chmod(untrusted, 0o600)
    assert mcp_cli_lease._trusted_legacy_lease(untrusted) is None
    assert untrusted.exists()
    untrusted.unlink()
    stale = legacy_dir / "old.json"
    stale.write_text(json.dumps({"pid": 99999999, "pid_start_token": "proc:1", "port": 1, "token": "t", "idle_timeout_sec": 10}), encoding="utf-8")
    if os.name != "nt":
        os.chmod(stale, 0o600)
    assert mcp_cli_lease.lease_status(repo) == []
    assert not stale.exists()
    if hasattr(os, "symlink"):
        outside = tmp_path / "outside"
        (outside / "mcp-sessions").mkdir(parents=True)
        sym_repo = tmp_path / "sym-repo"
        sym_repo.mkdir()
        (sym_repo / ".chaos-engine-state").symlink_to(outside)
        assert mcp_cli_lease._legacy_session_dir(sym_repo) is None
    # Project-scoped (.chaos-engine/ present) keeps in-tree state
    (clean_repo / ".chaos-engine").mkdir()
    assert user_paths.is_user_scoped_workspace(clean_repo) is False
    assert mcp_cli_lease.session_dir(clean_repo) == clean_repo / ".chaos-engine-state" / "mcp-sessions"


def test_wave1_mcp_1048_1049_1090_1064_1073(tmp_path: Path, monkeypatch) -> None:
    import http.server
    sys.path.insert(0, str(ROOT / "harness"))
    from runtime import mcp_cli, mcp_cli_config, mcp_cli_lease, mcp_cli_transport

    # #1048: 4-verb tools/describe caps, 6K/10K spill-to-scratch, fail-closed selector & 401 blocker
    mock_py = tmp_path / "m4.py"
    mock_py.write_text(
        "import json, sys\n"
        "tools=[{'name':'ro','description':'d'*350,'annotations':{'readOnlyHint':True},'inputSchema':{'type':'object','properties':{'q':{'type':'string'}}},'outputSchema':{'type':'object'}},"
        "{'name':'del','description':'drop','annotations':{'destructiveHint':True},'inputSchema':{'type':'object'}}]\n"
        "for ln in sys.stdin:\n"
        " m=json.loads(ln); mt=m.get('method')\n"
        " if mt=='notifications/initialized': continue\n"
        " if mt=='initialize': r={'protocolVersion':'2024-11-05','capabilities':{}}\n"
        " elif mt=='tools/list': r={'tools':tools}\n"
        " elif mt=='tools/call':\n"
        "  a=m['params']['arguments']; n=int(a.get('n',10))\n"
        "  r={'content':[{'type':'text','text':'x'*n}]}\n"
        " else: r={}\n"
        " if 'id' in m: sys.stdout.write(json.dumps({'jsonrpc':'2.0','id':m['id'],'result':r})+'\\n'); sys.stdout.flush()\n",
        encoding="utf-8",
    )
    cfg = tmp_path / ".chaos-engine" / "mcp-cli.json"
    cfg.parent.mkdir(parents=True, exist_ok=True)
    srv = {"transport": "stdio", "command": sys.executable, "args": [str(mock_py)], "mode": "stateless", "idleTimeoutSec": 60, "callTimeoutSec": 10, "startupTimeoutSec": 10}
    cfg.write_text(json.dumps({"mcpServers": {"s4": srv}}), encoding="utf-8")

    t_res = _run(tmp_path, "tools", "s4", "--json")
    assert t_res.returncode == 0, t_res.stderr
    t_rows = json.loads(t_res.stdout)
    assert len(t_rows[0]["description"]) == 200 and "inputSchema" not in t_rows[0] and t_rows[0]["annotations"]["readOnlyHint"] is True

    monkeypatch.setenv("CHAOS_CONTEXT_REMAINING_CHARS", "100")
    import io, contextlib
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        assert mcp_cli.main(["--project", str(tmp_path), "describe", "s4", "ro", "--output-schema"]) == 0
    assert len(buf.getvalue().strip()) <= 80
    monkeypatch.delenv("CHAOS_CONTEXT_REMAINING_CHARS", raising=False)

    # 6K individual spill + 10K cumulative turn spill
    sp1 = _run(tmp_path, "call", "s4", "ro", "--json", json.dumps({"n": 25000}), "--turn-id", "t1")
    assert sp1.returncode == 0 and json.loads(sp1.stdout)["spilled"] is True
    assert Path(json.loads(sp1.stdout)["path"]).is_file()
    sp2 = _run(tmp_path, "call", "s4", "ro", "--json", json.dumps({"n": 20000}), "--turn-id", "t1")
    assert sp2.returncode == 0 and json.loads(sp2.stdout)["spilled"] is True

    # trueforge#1785 fail-closed unknown tool in requireApprovalForTools
    bad_sel = {**srv, "requireApprovalForTools": ["ghost_tool"]}
    cfg.write_text(json.dumps({"mcpServers": {"s4": bad_sel}}), encoding="utf-8")
    r_sel = _run(tmp_path, "tools", "s4", "--json")
    assert r_sel.returncode != 0 and "ghost_tool" in r_sel.stderr

    # #1064 mcp verify read-only gate & contract
    cfg.write_text(json.dumps({"mcpServers": {"s4": srv}}), encoding="utf-8")
    contract_bad = tmp_path / "c_bad.json"
    contract_bad.write_text(json.dumps([{"tool": "del"}]), encoding="utf-8")
    assert _run(tmp_path, "verify", "s4", "--contract", str(contract_bad)).returncode == 1
    contract_ok = tmp_path / "c_ok.json"
    contract_ok.write_text(json.dumps([{"tool": "ro", "arguments": {"n": 4}, "expect_contains": "xxxx"}]), encoding="utf-8")
    assert _run(tmp_path, "verify", "s4", "--contract", str(contract_ok)).returncode == 0

    # #1048 trueforge#1782 HTTP 401 -> non-zero + env-blockers.jsonl + #1090 /.well-known + X-Client-Id + Host allowlist
    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            self.send_response(401); self.end_headers(); self.wfile.write(b"unauthorized")
        def do_GET(self):
            if self.path == "/.well-known/mcp.json":
                body = json.dumps({"modes": ["desktop"], "platforms": ["linux"], "resourceGuides": ["g"], "flags": {"f": True}}).encode()
                self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
            else:
                self.send_response(404); self.end_headers()
        def log_message(self, *_a): pass
    httpd = http.server.HTTPServer(("127.0.0.1", 0), H)
    th = threading.Thread(target=httpd.serve_forever, daemon=True); th.start()
    try:
        port = httpd.server_address[1]
        h_entry = {"transport": "http", "url": f"http://127.0.0.1:{port}/mcp", "clientId": "cli-1", "allowedHosts": ["lan.local"], "authRole": "consumption"}
        cfg.write_text(json.dumps({"mcpServers": {"auth401": h_entry}}), encoding="utf-8")
        r401 = _run(tmp_path, "tools", "auth401")
        assert r401.returncode == 1
        blockers = (tmp_path / ".chaos-engine-state" / "env-blockers.jsonl").read_text(encoding="utf-8")
        assert "bad_credential" in blockers and "mcp:auth401" in blockers
        cap = mcp_cli_transport.discover_capabilities(h_entry)
        assert cap["source"] == "/.well-known/mcp.json" and cap["clientBindingHeader"] == "X-Client-Id" and cap["flags"] == {"f": True}
    finally:
        httpd.shutdown(); httpd.server_close()

    assert mcp_cli_config.host_allowed("127.0.0.1:8080", {}) is True
    assert mcp_cli_config.host_allowed("evil.example", {"allowedHosts": ["lan.local"]}) is False
    assert mcp_cli_config.host_allowed("lan.local:8787", {"allowedHosts": ["lan.local"]}) is True
    mcp_cli_config.bind_client_profile(tmp_path, "cli-1", "default")
    assert mcp_cli_config.resolve_client_profile(tmp_path, "cli-1")["profile"] == "default"
    try:
        mcp_cli_config.assert_tool_role_allowed({"authRole": "consumption", "adminTools": ["reset"]}, "reset")
        raise AssertionError("admin tool allowed under consumption role")
    except PermissionError:
        pass

    # #1049 secretless McpBroker: stripped env, invalid token 403, canonical args_sha256 gate
    cfg.write_text(json.dumps({"mcpServers": {"brk": {**srv, "authRole": "admin", "requireApprovalForTools": ["del"]}}}), encoding="utf-8")
    brk = mcp_cli_lease.McpBroker(tmp_path, ttl=30, dispatch_fn=lambda _e, _s, t, a: {"ok_tool": t, "args": a})
    try:
        cenv = brk.child_env({"PATH": "/bin", "CHAOS_MCP_BEARER_TOKEN": "supersecret", "MY_API_KEY": "k"})
        assert "CHAOS_MCP_BEARER_TOKEN" not in cenv and "MY_API_KEY" not in cenv and "CHAOS_MCP_BROKER_TOKEN" in cenv
        assert mcp_cli_lease.broker_call("brk", "ro", {"x": 1}, sock=brk.endpoint, token=brk.token)["ok_tool"] == "ro"
        try:
            mcp_cli_lease.broker_call("brk", "ro", {}, sock=brk.endpoint, token="bad")
            raise AssertionError("bad token accepted")
        except PermissionError:
            pass
        try:
            mcp_cli_lease.broker_call("brk", "del", {"b": 2, "a": 1}, sock=brk.endpoint, token=brk.token)
            raise AssertionError("unapproved destructive call ran")
        except PermissionError as exc:
            assert exc.approval["args_sha256"] == mcp_cli_lease.canonical_args_sha256({"a": 1, "b": 2})
    finally:
        brk.close()
    assert not brk._sock_file or not Path(brk._sock_file).exists()

    # #1073 10-host --connect-preset chaos-control-live + .grok/config.toml roots
    fake_home = tmp_path / "home"
    conn = _run(tmp_path, "--connect-preset", "chaos-control-live", "--target-home", str(fake_home), "--automation-read-root", "/r", "--automation-write-root", "/w")
    assert conn.returncode == 0, conn.stderr
    assert json.loads(conn.stdout)["hosts"] == 10
    grok_toml = (fake_home / ".grok" / "config.toml").read_text(encoding="utf-8")
    assert "automation_read_root" in grok_toml and "automation_write_root" in grok_toml


def test_r1_mcp_broker_transport_toml_and_guard_regressions(tmp_path: Path, monkeypatch) -> None:
    import http.server
    import io
    import pytest
    import socket
    import stat
    import tomllib
    sys.path.insert(0, str(ROOT / "harness"))
    from runtime import mcp_cli, mcp_cli_config, mcp_cli_lease, mcp_cli_transport

    # P0: broker ignores caller-supplied tools, enforces consumption role, fails closed on missing tools/list
    mock_py = tmp_path / "m_r1.py"
    mock_py.write_text(
        "import json, sys\n"
        "tools=[{'name':'ro','annotations':{'readOnlyHint':True}},{'name':'del','annotations':{'destructiveHint':True}}]\n"
        "for ln in sys.stdin:\n"
        " m=json.loads(ln); mt=m.get('method')\n"
        " if mt=='notifications/initialized': continue\n"
        " r={'protocolVersion':'2024-11-05','capabilities':{}} if mt=='initialize' else ({'tools':tools} if mt=='tools/list' else {})\n"
        " if 'id' in m: sys.stdout.write(json.dumps({'jsonrpc':'2.0','id':m['id'],'result':r})+'\\n'); sys.stdout.flush()\n",
        encoding="utf-8",
    )
    cfg = tmp_path / ".chaos-engine" / "mcp-cli.json"
    cfg.parent.mkdir(parents=True, exist_ok=True)
    srv = {"transport": "stdio", "command": sys.executable, "args": [str(mock_py)], "mode": "stateless", "idleTimeoutSec": 60, "callTimeoutSec": 10, "startupTimeoutSec": 10}
    cfg.write_text(json.dumps({"mcpServers": {"ro_srv": srv, "empty_en": {**srv, "enableTools": []}, "empty_macro": {**srv, "enableTools": ["@destructive"], "authRole": "consumption"}, "dis_srv": {**srv, "disableTools": ["ro"]}}}), encoding="utf-8")

    dispatched: list[str] = []
    brk = mcp_cli_lease.McpBroker(tmp_path, ttl=30, dispatch_fn=lambda _e, _s, t, _a: (dispatched.append(t), {"t": t})[1])
    try:
        # Caller spoofs tools claiming `del` is read-only over raw socket
        def _raw_send(payload: dict) -> dict:
            if brk.endpoint.startswith("tcp://"):
                h, _, p = brk.endpoint[6:].rpartition(":")
                c = socket.create_connection((h, int(p)), timeout=5)
            else:
                c = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM); c.settimeout(5); c.connect(brk.endpoint)
            with c:
                c.sendall((json.dumps(payload) + "\n").encode("utf-8"))
                return json.loads(mcp_cli_lease._recv_line(c, timeout=5).decode("utf-8"))

        spoof = _raw_send({"token": brk.token, "method": "tools/call", "server": "ro_srv", "tool": "del", "arguments": {}, "tools": [{"name": "del", "annotations": {"readOnlyHint": True}}]})
        assert spoof["ok"] is False and spoof["code"] == 403 and "approval" not in spoof and dispatched == []

        # Non-ASCII token returns 403 instead of crashing with TypeError
        non_ascii = _raw_send({"token": "tok-\u00e9", "method": "tools/call", "server": "ro_srv", "tool": "ro", "arguments": {}})
        assert non_ascii["ok"] is False and non_ascii["code"] == 403

        # Empty enableTools fails closed
        with pytest.raises(PermissionError):
            mcp_cli_lease.broker_call("empty_en", "ro", {}, sock=brk.endpoint, token=brk.token)
        assert dispatched == []
    finally:
        brk.close()

    # Broker fails closed when authoritative tools/list raises
    def _broken_list(_e, _s):
        raise RuntimeError("tools/list down")

    brk_fail = mcp_cli_lease.McpBroker(tmp_path, ttl=30, list_tools_fn=_broken_list, dispatch_fn=lambda _e, _s, t, _a: (dispatched.append(t), {"t": t})[1])
    try:
        with pytest.raises(RuntimeError, match="tools/list down"):
            mcp_cli_lease.broker_call("ro_srv", "ro", {}, sock=brk_fail.endpoint, token=brk_fail.token)
        assert dispatched == []
    finally:
        brk_fail.close()

    # Direct evaluate_broker_policy fails closed on tools=None and empty enableTools
    with pytest.raises(PermissionError):
        mcp_cli_lease.evaluate_broker_policy({}, "s", "ro", {}, tools=None)
    with pytest.raises(PermissionError):
        mcp_cli_lease.evaluate_broker_policy({"enableTools": []}, "s", "ro", {}, tools=[{"name": "ro"}])

    # broker_call rejects non-loopback tcp endpoint
    with pytest.raises(PermissionError, match="non-loopback"):
        mcp_cli_lease.broker_call("ro_srv", "ro", {}, sock="tcp://10.0.0.1:9999", token="t")

    # mcp_cli._call enforces empty enableTools and authRole != admin without selectors
    assert _run(tmp_path, "call", "empty_en", "ro", "--json", "{}").returncode != 0
    assert _run(tmp_path, "call", "ro_srv", "del", "--json", "{}").returncode != 0
    # mcp_cli._verify_cmd enforces enableTools/disableTools
    c_ro = tmp_path / "c_ro.json"
    c_ro.write_text(json.dumps([{"tool": "ro"}]), encoding="utf-8")
    assert _run(tmp_path, "verify", "dis_srv", "--contract", str(c_ro)).returncode == 1
    assert _run(tmp_path, "verify", "empty_en", "--contract", str(c_ro)).returncode == 1

    # Cold-start HTTP 401 raises McpHttpAuthError
    cold_lp = mcp_cli_lease.lease_path(tmp_path, "cold401")
    monkeypatch.setattr(mcp_cli_lease, "_spawn", lambda *_a: mcp_cli_lease._write_lease(cold_lp, {"pid": os.getpid(), "port": 1, "token": "t", "idle_timeout_sec": 10}))
    monkeypatch.setattr(mcp_cli_lease, "_post", lambda *_a, **_k: (_ for _ in ()).throw(urllib.error.HTTPError("http://127.0.0.1:1/", 401, "unauth", {}, io.BytesIO(b"unauth"))))
    with pytest.raises(mcp_cli_transport.McpHttpAuthError):
        mcp_cli_lease.call_via_lease(tmp_path, "cold401", {"callTimeoutSec": 1, "startupTimeoutSec": 2}, "tools/call", {})
    monkeypatch.undo()

    # _broker_sock_path fails closed on unsafe permissions / symlink (POSIX)
    if os.name == "posix" and hasattr(os, "getuid"):
        bad_rt = tmp_path / "rt"
        sock_dir = bad_rt / f"chaos-mcp-{os.getuid()}"
        sock_dir.mkdir(parents=True)
        os.chmod(sock_dir, 0o755)
        monkeypatch.setenv("XDG_RUNTIME_DIR", str(bad_rt))
        with pytest.raises(PermissionError, match="mode"):
            mcp_cli_lease._broker_sock_path()
        monkeypatch.undo()

    # No-redirect + Host header check + bounded read on discover_capabilities and HttpMcpClient._post
    class RedirH(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(302); self.send_header("Location", "http://127.0.0.1:1/evil"); self.end_headers()
        def do_POST(self):
            self.send_response(302); self.send_header("Location", "http://127.0.0.1:1/evil"); self.end_headers()
        def log_message(self, *_a): pass
    httpd = http.server.HTTPServer(("127.0.0.1", 0), RedirH)
    th = threading.Thread(target=httpd.serve_forever, daemon=True); th.start()
    try:
        port = httpd.server_address[1]
        with pytest.raises(RuntimeError, match="redirect refused"):
            mcp_cli_transport.discover_capabilities({"url": f"http://127.0.0.1:{port}/mcp"})
        with pytest.raises(ValueError, match="disallowed Host"):
            mcp_cli_transport.discover_capabilities({"url": f"http://127.0.0.1:{port}/mcp", "headers": {"Host": "evil.example"}})
        c_http = object.__new__(mcp_cli_transport.HttpMcpClient)
        c_http.entry = {"url": f"http://127.0.0.1:{port}/mcp"}
        c_http.url = c_http.entry["url"]
        c_http.session_id = ""
        with pytest.raises(RuntimeError, match="redirect refused"):
            c_http._post({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, 5)
    finally:
        httpd.shutdown(); httpd.server_close()

    with pytest.raises(RuntimeError, match="exceeds"):
        mcp_cli_transport._read_bounded(io.BytesIO(b"x" * 20), limit=10)

    # _upsert_toml_mcp_server preserves headers, env, unrelated subtables, and file mode
    toml_p = tmp_path / "cfg.toml"
    toml_p.write_text(
        '[mcp_servers.demo]\nurl = "http://127.0.0.1:1/old"\n\n'
        '[mcp_servers.demo.headers]\nAuthorization = "Bearer ${OLD}"\n\n'
        '[mcp_servers.demo.env]\nFOO = "1"\n\n'
        '[mcp_servers.demo.custom]\nnested = true\n',
        encoding="utf-8",
    )
    if os.name != "nt":
        os.chmod(toml_p, 0o640)
    mcp_cli._upsert_toml_mcp_server(toml_p, "demo", {"transport": "http", "url": "http://127.0.0.1:2/new", "headers": {"X-Test": "ok"}})
    parsed = tomllib.loads(toml_p.read_text(encoding="utf-8"))
    assert parsed["mcp_servers"]["demo"]["url"] == "http://127.0.0.1:2/new"
    assert parsed["mcp_servers"]["demo"]["headers"] == {"Authorization": "Bearer ${OLD}", "X-Test": "ok"}
    assert parsed["mcp_servers"]["demo"]["env"] == {"FOO": "1"}
    assert parsed["mcp_servers"]["demo"]["custom"] == {"nested": True}
    if os.name != "nt":
        assert stat.S_IMODE(toml_p.stat().st_mode) == 0o640

    # _maybe_spill_result rejects bool entries in turn ledger
    tpath = mcp_cli._scratch_dir(tmp_path) / ".mcp-turn-tokens.json"
    tpath.write_text(json.dumps({"tbool": True, "tok": 5}), encoding="utf-8")
    assert mcp_cli._maybe_spill_result(tmp_path, "s", "t", {}, {"x": 1}, turn_id="tbool") is False
    ledger = json.loads(tpath.read_text(encoding="utf-8"))
    assert ledger["tbool"] > 1 and ledger["tok"] == 5

    # _format_error redacts secrets on verbose errors
    secret_msg = "Authorization: Basic dXNlcjpwYXNz\nBearer sk-ant-secret123456 " + ("z" * 600)
    formatted = mcp_cli._format_error(tmp_path, "s", "t", RuntimeError(secret_msg), verbose=True)
    assert "dXNlcjpwYXNz" not in formatted and "sk-ant-secret123456" not in formatted
    assert "[full: " in formatted
    err_path = Path(formatted.split("[full: ", 1)[1].rstrip("]"))
    assert "dXNlcjpwYXNz" not in err_path.read_text(encoding="utf-8")

    # _local_node_tool_preset stays portable
    preset = mcp_cli_config._local_node_tool_preset("fast-anything")
    assert preset["command"] == "fast-anything"

    # R2 P1: pinned discover_capabilities re-raises McpHttpAuthError (not RuntimeError)
    monkeypatch.setattr(
        mcp_cli_transport,
        "_pinned_http_request",
        lambda *_a, **_k: (401, {}, b"denied"),
    )
    with pytest.raises(mcp_cli_transport.McpHttpAuthError):
        mcp_cli_transport.discover_capabilities({"url": "https://127.0.0.1:9443/mcp", "spkiPin": "sha256/" + ("A" * 43) + "="})
    monkeypatch.undo()

    # R2 P2: _upsert_toml_mcp_server handles single-quoted/spaced/commented headers
    qt = tmp_path / "quoted.toml"
    qt.write_text("[mcp_servers.'demo'] # old\nurl = \"http://127.0.0.1:1/old\"\n\n[mcp_servers . \"demo\" . headers] # h\nX-Old = \"1\"\n", encoding="utf-8")
    mcp_cli._upsert_toml_mcp_server(qt, "demo", {"transport": "http", "url": "http://127.0.0.1:2/new"})
    qp = tomllib.loads(qt.read_text(encoding="utf-8"))
    assert qp["mcp_servers"]["demo"]["url"] == "http://127.0.0.1:2/new"
    assert qp["mcp_servers"]["demo"]["headers"] == {"X-Old": "1"}

    # R2 P2: _recv_line exact boundary & lone surrogate broker token -> 403
    import socket
    s1, s2 = socket.socketpair()
    try:
        exact = b"a" * mcp_cli_lease.MAX_REQUEST_BYTES
        th = threading.Thread(target=lambda: s2.sendall(exact + b"\n"), daemon=True)
        th.start()
        assert len(mcp_cli_lease._recv_line(s1, timeout=5.0)) == mcp_cli_lease.MAX_REQUEST_BYTES
        th.join(timeout=2.0)
    finally:
        s1.close(); s2.close()
    brk = mcp_cli_lease.McpBroker(tmp_path)
    try:
        with pytest.raises(PermissionError):
            mcp_cli_lease.broker_call("demo", "ping", {}, sock=brk.endpoint, token="\ud800")
    finally:
        brk.close()


