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
