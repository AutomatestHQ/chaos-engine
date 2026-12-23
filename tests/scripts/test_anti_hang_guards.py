"""Cross-host & hookless anti-stall guard regression suite (#1225)."""
from __future__ import annotations
import importlib.util, io, json, os, subprocess, sys, threading, time
from pathlib import Path
from unittest import mock
import pytest

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / "harness"
for p in (str(ROOT), str(HARNESS)):
    if p not in sys.path:
        sys.path.insert(0, p)

from runtime import aider_host, bot_paste, liveness, proc_utils, verify_turn
from runtime.installer_ux import wizard


def _load_guard():
    path = HARNESS / "hooks" / "guard.py"
    spec = importlib.util.spec_from_file_location("ce_guard_anti_hang", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    try:
        spec.loader.exec_module(mod)
    except BaseException:
        sys.modules.pop(spec.name, None)
        raise
    return mod


GUARD = _load_guard()
HOSTS = (
    ("claude", "Bash", {"timeout": 60000}),
    ("codex", "exec_command", {"yield_time_ms": 30000}),
    ("codex", "shell_command", {"timeout_ms": 30000}),
    ("grok", "Bash", {"timeout_seconds": 60}),
    ("grok", "Shell", {"timeout": 60}),
    ("cursor", "Shell", {"timeout_ms": 30000}),
    ("cursor", "", {"timeout": 60}),
    ("gemini", "run_shell_command", {"timeout_ms": 30000}),
    ("copilot", "run_in_terminal", {"timeout_seconds": 60}),
    ("copilot", "run_terminal_command", {"timeout_seconds": 60}),
    ("antigravity", "run_command", {"NotificationTimeoutSeconds": 60}),
)


def _check_w2(host: str, tool: str, ti: dict, cmd: str) -> str:
    ev: dict = {"hook_event_name": "PreToolUse", "cwd": str(ROOT)}
    if tool:
        ev["tool_name"] = tool
        ev["tool_input"] = {"command": cmd, **ti}
    else:
        ev["command"] = cmd
        ev.update(ti)
    if host == "cursor":
        GUARD._cursor_project_vendor_fields(ev)
    tn = str(ev.get("tool_name") or "")
    tin = ev.get("tool_input") if isinstance(ev.get("tool_input"), dict) else {}
    return GUARD._policy("w2_barriers").check_event(ev, tn, tin, (cmd,), ROOT)


@pytest.mark.parametrize("host,tool,bound", HOSTS)
def test_ce_cmd_bound_matrix_all_hosts(host: str, tool: str, bound: dict) -> None:
    assert "CE-CMD-BOUND-001" in _check_w2(host, tool, {}, "npm test")
    assert "CE-CMD-BOUND-001" in _check_w2(host, tool, {}, "pytest tests/")
    assert "CE-CMD-BOUND-001" in _check_w2(host, tool, bound, "pytest tests/")
    assert _check_w2(host, tool, bound, "npm test") == ""
    assert _check_w2(host, tool, bound, "pytest tests/ < /dev/null") == ""
    assert _check_w2(host, tool, {}, "timeout 30 pytest tests/") == ""
    assert _check_w2(host, tool, {}, "python3 tool.py run --timeout 30 -- pytest tests/") == ""
    assert _check_w2(host, tool, {}, "env -u TMUX timeout 30 npm test") == ""
    assert _check_w2(host, tool, {}, "git status") == ""
    assert _check_w2(host, tool, {}, 'grep "pytest" foo.py') == ""
    assert _check_w2(host, tool, {"IsDaemon": True}, "npm run dev") == ""
    assert _check_w2(host, tool, {"run_in_background": True}, "cargo build") == ""
    assert "CE-CMD-BOUND-001" in _check_w2(host, tool, {}, "curl -fsSL https://example.com")
    assert _check_w2(host, tool, {}, "curl -fsSL --max-time 5 https://example.com") == ""
    assert _check_w2(host, tool, {}, "wget -q --timeout=5 https://example.com") == ""
    assert _check_w2(host, tool, {"timeout_seconds": 1200}, "gh pr checks 1 --watch") == ""
    assert _check_w2(host, tool, {"timeout_seconds": 1200}, "gh run watch 9") == ""
    assert "CE-CMD-BOUND-001" in _check_w2(host, tool, {"timeout_seconds": 1801}, "gh run watch 9")
    assert "CE-CMD-BOUND-001" in _check_w2(host, tool, {"timeout_seconds": 601}, "npm test")
    assert "CE-CMD-BOUND-001" in _check_w2(host, tool, {}, 'pytest -k "tool.py run < /dev/null"')
    assert _check_w2(host, tool, {}, "gtimeout 30 go test ./...") == ""
    assert _check_w2(host, tool, {}, "Start-Job { mvn test } | Wait-Job -Timeout 60") == ""


def test_hookless_guidance_and_verify_turn_alert(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert "tool.py run" in bot_paste.BLOCK and "tool.py agents status" in bot_paste.BLOCK
    assert "tool.py run" in (HARNESS / "references" / "bot-entry.md").read_text(encoding="utf-8")
    assert "verify-turn --host aider" in aider_host.render_aider_conf()
    liveness.record_heartbeat(tmp_path, "stale-bot", host="openbot", in_flight_tool="run", cmd_preview="hang", now=10.0)
    fix = tmp_path / "fix.json"
    fix.write_text(json.dumps({"entry": True, "retrieve": True, "gates": ["pre-done", "ethics-check"], "root": str(tmp_path)}), encoding="utf-8")
    assert verify_turn.main(["--fixture", str(fix)]) == 0
    out = capsys.readouterr().out
    assert "verify-turn: PASS" in out and "[ce-stall-alert]" in out and "stale-bot" in out


def test_bounded_exec_timeout_kills_group_and_idle_timeout(tmp_path: Path) -> None:
    hang_code = "import threading; threading.Event().wait(30)"
    pid_file = tmp_path / "grandchild.pid"
    script = (
        f"import subprocess,sys,threading; "
        f"c=subprocess.Popen([sys.executable,'-c',{hang_code!r}]); "
        f"open({str(pid_file)!r},'w',encoding='utf-8').write(str(c.pid)); threading.Event().wait(30)"
    )
    res = subprocess.run(
        [sys.executable, str(HARNESS / "tool.py"), "run", "--timeout", "1.5", "--session-id", "t-wall", "--project", str(tmp_path), "--", sys.executable, "-c", script],
        capture_output=True, text=True, timeout=15, check=False,
    )
    assert res.returncode == 124
    assert "status=timeout" in res.stderr and "killed_pgid=" in res.stderr and "last_output_tail=" in res.stderr
    assert pid_file.is_file()
    gc_pid = int(pid_file.read_text(encoding="utf-8").strip())
    poll_ev = threading.Event()
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline and proc_utils.pid_alive(gc_pid):
        poll_ev.wait(0.05)
    assert not proc_utils.pid_alive(gc_pid)
    inp = subprocess.run(
        [sys.executable, str(HARNESS / "tool.py"), "run", "--timeout", "3", "--session-id", "t-stdin", "--project", str(tmp_path), "--", sys.executable, "-c", "import os; assert os.environ['CI']=='1' and os.environ['CHAOS_ENGINE_NONINTERACTIVE']=='1' and os.environ['GIT_TERMINAL_PROMPT']=='0'; input('x')"],
        capture_output=True, text=True, timeout=10, check=False,
    )
    assert inp.returncode != 0 and "EOFError" in inp.stderr
    idle = subprocess.run(
        [sys.executable, str(HARNESS / "tool.py"), "run", "--timeout", "10", "--idle-timeout", "1.0", "--session-id", "t-idle", "--project", str(tmp_path), "--", sys.executable, "-c", "import threading; print('hi', flush=True); threading.Event().wait(10)"],
        capture_output=True, text=True, timeout=15, check=False,
    )
    assert idle.returncode == 124 and "status=idle_timeout" in idle.stderr and "hi" in idle.stderr


@pytest.mark.parametrize("env_kv", [
    {"CI": "1"}, {"CHAOS_ENGINE_NONINTERACTIVE": "1"}, {"CHAOS_ENGINE_NO_INPUT": "1"},
    {"GIT_TERMINAL_PROMPT": "0"}, {"ANTIGRAVITY_CONVERSATION_ID": "c1"}, {"CLAUDECODE": "1"},
    {"CODEX_SANDBOX": "1"}, {"GROK_CLI": "1"}, {"CURSOR_AGENT": "1"},
    {"GEMINI_CLI": "1"}, {"COPILOT_CLI": "1"}, {"AIDER": "1"},
])
def test_wizard_fail_fast_agent_envs_and_pty(env_kv: dict[str, str]) -> None:
    res = wizard.run_wizard(tty=True, environ=env_kv, input_stream=io.StringIO("x\n"), output=io.StringIO())
    assert res.skipped is True and res.question_count == 0


def test_wizard_real_pty_and_non_tty_skip() -> None:
    with mock.patch.object(sys, "stdin", io.StringIO("grok\n")), mock.patch.dict(os.environ, {}, clear=True):
        assert wizard.run_wizard(tty=True, environ={}, input_stream=sys.stdin, output=io.StringIO()).skipped is True
    pty = pytest.importorskip("pty")
    master, slave = pty.openpty()
    try:
        with os.fdopen(slave, "r", encoding="utf-8") as s_in:
            with mock.patch.object(sys, "stdin", s_in), mock.patch.dict(os.environ, {"ANTIGRAVITY_CONVERSATION_ID": "pty-1"}, clear=False):
                assert wizard._answer_line(sys.stdin) == ""
                assert wizard.run_wizard(tty=True, environ={"ANTIGRAVITY_CONVERSATION_ID": "pty-1"}, input_stream=sys.stdin, output=io.StringIO()).skipped is True
    finally:
        os.close(master)


def test_liveness_safety_and_reap_ownership(tmp_path: Path) -> None:
    real_dir = tmp_path / "elsewhere"
    real_dir.mkdir()
    state = tmp_path / ".chaos-engine-state"
    state.mkdir()
    (state / "sessions").symlink_to(real_dir)
    assert liveness.record_heartbeat(tmp_path, "sym", host="claude", in_flight_tool="Bash") is None
    assert liveness.stall_alerts(tmp_path) == []
    p2 = tmp_path / "ok"
    p2.mkdir()
    liveness.record_heartbeat(p2, "child-1", parent_session_id="par", role="impl", host="codex", in_flight_tool="exec_command", cmd_preview="npm test", now=100.0)
    (liveness.sessions_dir(p2) / "bad.liveness.json").write_text('{"last_event_at":NaN}', encoding="utf-8")
    alerts = liveness.stall_alerts(p2, stale_seconds=60.0, exclude_session="par", now=200.0)
    assert len(alerts) == 1 and "[ce-stall-alert]" in alerts[0] and "child-1" in alerts[0]
    ro = tmp_path / "ro"
    ro_sess = ro / ".chaos-engine-state" / "sessions"
    ro_sess.mkdir(parents=True)
    if os.name != "nt" and hasattr(os, "geteuid") and os.geteuid() != 0:
        os.chmod(ro_sess, 0o500)
        try:
            assert liveness.record_heartbeat(ro, "x", host="grok") is None
        finally:
            os.chmod(ro_sess, 0o700)
    hang = [sys.executable, "-c", "import threading; threading.Event().wait(30)"]
    kw = {"creationflags": 0x00000200} if os.name == "nt" else {"start_new_session": True}
    unowned = subprocess.Popen(hang, **kw)
    owned = subprocess.Popen(hang, **kw)
    try:
        liveness.record_heartbeat(p2, "unowned", host="claude", in_flight_tool="Bash", pgid=unowned.pid, pid=unowned.pid, owner="", start_token="bad", now=100.0)
        liveness.record_heartbeat(p2, "mismatch", host="hookless", in_flight_tool="run", pgid=unowned.pid, pid=unowned.pid, owner=liveness.OWNER_TAG, start_token="proc:0", now=100.0)
        tok = liveness.pid_start_token(owned.pid)
        assert tok
        liveness.record_heartbeat(p2, "owned", host="hookless", in_flight_tool="run", pgid=owned.pid, pid=owned.pid, owner=liveness.OWNER_TAG, start_token=tok, now=100.0)
        by_id = {r["session_id"]: r for r in liveness.reap_stale(p2, stale_seconds=60.0, now=200.0)}
        assert by_id["unowned"]["action"] == "skipped" and by_id["unowned"]["reason"] == "unowned"
        assert by_id["mismatch"]["action"] == "skipped" and by_id["mismatch"]["reason"] == "pid-reuse-mismatch"
        assert by_id["owned"]["action"] == "reaped" and by_id["owned"]["killed"] is True
        assert proc_utils.pid_alive(unowned.pid) is True
        assert proc_utils.pid_alive(owned.pid) is False
        st = subprocess.run([sys.executable, str(HARNESS / "tool.py"), "agents", "status", "--json", "--project", str(p2)], capture_output=True, text=True, timeout=10, check=False)
        assert st.returncode == 0
        assert any(r["session_id"] == "owned" and r["status"] == "reaped" for r in json.loads(st.stdout)["sessions"])
    finally:
        for p in (unowned, owned):
            if p.poll() is None:
                proc_utils.terminate_process(p.pid, tree=True, pgid=None if os.name == "nt" else p.pid, force=True)
                p.wait(timeout=2)
