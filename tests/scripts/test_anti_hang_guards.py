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

from runtime import aider_host, architect_intake, bot_paste, bounded_exec, liveness, proc_utils, verify_turn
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
    assert "CE-CMD-BOUND-001" in _check_w2(host, tool, {}, "timeout 30 pytest tests/")
    assert _check_w2(host, tool, {}, "timeout 30 pytest tests/ < /dev/null") == ""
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
    owned_cookie = "a1b2c3d4e5f60718293a4b5c6d7e8f90"
    owned = subprocess.Popen(hang, env={**os.environ, "CE_RUN_COOKIE": owned_cookie}, **kw)
    unrelated = subprocess.Popen(hang, **kw)
    try:
        liveness.record_heartbeat(p2, "unowned", host="claude", in_flight_tool="Bash", pgid=unowned.pid, pid=unowned.pid, owner="", start_token="bad", now=100.0)
        liveness.record_heartbeat(p2, "mismatch", host="hookless", in_flight_tool="run", pgid=unowned.pid, pid=unowned.pid, owner=liveness.OWNER_TAG, start_token="proc:0", run_cookie="deadbeef", now=100.0)
        utok = liveness.pid_start_token(unrelated.pid)
        liveness.record_heartbeat(p2, "bad-cookie", host="hookless", in_flight_tool="run", pgid=unrelated.pid, pid=unrelated.pid, owner=liveness.OWNER_TAG, start_token=utok, run_cookie="wrongcookie0000000000000000000000", now=100.0)
        tok = liveness.pid_start_token(owned.pid)
        assert tok
        liveness.record_heartbeat(p2, "owned", host="hookless", in_flight_tool="run", pgid=owned.pid, pid=owned.pid, owner=liveness.OWNER_TAG, start_token=tok, run_cookie=owned_cookie, now=100.0)
        by_id = {r["session_id"]: r for r in liveness.reap_stale(p2, stale_seconds=60.0, now=200.0)}
        assert by_id["unowned"]["action"] == "skipped" and by_id["unowned"]["reason"] == "unowned"
        assert by_id["mismatch"]["action"] == "skipped" and by_id["mismatch"]["reason"] == "pid-reuse-mismatch"
        if os.name != "nt" and Path("/proc").is_dir():
            assert by_id["bad-cookie"]["action"] == "skipped" and by_id["bad-cookie"]["reason"] == "cookie-mismatch"
            assert proc_utils.pid_alive(unrelated.pid) is True
        assert by_id["owned"]["action"] == "reaped" and by_id["owned"]["killed"] is True
        assert proc_utils.pid_alive(unowned.pid) is True
        assert proc_utils.pid_alive(owned.pid) is False
        st = subprocess.run([sys.executable, str(HARNESS / "tool.py"), "agents", "status", "--json", "--project", str(p2)], capture_output=True, text=True, timeout=10, check=False)
        assert st.returncode == 0
        assert any(r["session_id"] == "owned" and r["status"] == "reaped" for r in json.loads(st.stdout)["sessions"])
    finally:
        for p in (unowned, owned, unrelated):
            if p.poll() is None:
                proc_utils.terminate_process(p.pid, tree=True, pgid=None if os.name == "nt" else p.pid, force=True)
                p.wait(timeout=2)


def test_round2_anti_bypass_and_liveness_hardening(tmp_path: Path) -> None:
    ab = GUARD._policy("anti_bypass")
    assert ab.match_anti_bypass_marker("echo x > .chaos-engine-state/sessions/a.liveness.json")
    assert ab.match_anti_bypass_marker("echo x > .chaos-engine-state/sessions/.a.liveness.lock")
    assert ab.match_anti_bypass_marker("echo x > .chaos-engine-state/sessions/.stall-alerts.json")
    assert ab.match_anti_bypass_marker("echo x > .chaos-engine-state/sessions/.stall-alerts.lock")
    assert ab.match_anti_bypass_marker("rm -rf .chaos-engine-state/sessions")
    assert ab.match_anti_bypass_marker("echo x", cwd=tmp_path / ".chaos-engine-state" / "sessions")
    assert ab.match_anti_bypass_marker('echo x > a.live""ness.json')
    assert ab.inline_python_anti_bypass_safe('python3 -c "open(\'.live\'+\'ness.json\',\'w\').write(\'{}\')"', tmp_path, "/nonexistent", "", ab._PROTECTED_MARKERS) is False
    assert "Refusing agent write" in ab.anti_bypass_target_reason("Write", {"file_path": str(tmp_path / ".chaos-engine-state/sessions/x.liveness.json"), "content": "{}"}, (), tmp_path)
    real_root = tmp_path / "real_proj"
    real_root.mkdir()
    link_root = tmp_path / "link_proj"
    link_root.symlink_to(real_root)
    assert liveness.record_heartbeat(link_root, "linked-ok", host="claude", in_flight_tool="Bash", timeout_s=30, pgid=99999, pid=99999, owner=liveness.OWNER_TAG, start_token="proc:1", cmd_preview="curl https://user:s3cret@example.com -H 'Authorization: Bearer secret123456'\r\n\x1b[31m--token=abcd1234\x1b[0m", now=100.0) is not None
    rec_path = liveness.liveness_path(link_root, "linked-ok")
    assert rec_path is not None
    row = liveness._read_json(rec_path, link_root)
    assert row is not None and "\r" not in str(row["cmd_preview"]) and "\x1b" not in str(row["cmd_preview"]) and "secret123456" not in str(row["cmd_preview"]) and "abcd1234" not in str(row["cmd_preview"]) and "s3cret" not in str(row["cmd_preview"])
    # Replacing in_flight_tool clears stale timeout/pgid/owner/token.
    upd = liveness.record_heartbeat(link_root, "linked-ok", event="PreToolUse", in_flight_tool="Read", now=101.0)
    assert upd is not None and upd["timeout_s"] is None and upd["pgid"] is None and upd["owner"] == "" and upd["pid_start_token"] == ""
    # Reject symlink inside .chaos-engine-state/ even under symlinked project root.
    (real_root / ".chaos-engine-state" / "sessions" / "bad.liveness.json").symlink_to(tmp_path / "nope")
    assert liveness._has_link_in_chain(liveness.sessions_dir(link_root) / "bad.liveness.json", link_root) is True
    # Reject group/world-writable liveness file and non-regular lock file.
    if os.name != "nt" and hasattr(os, "getuid"):
        os.chmod(rec_path, 0o666)
        assert liveness._read_json(rec_path, link_root) is None
        os.chmod(rec_path, 0o600)
        with mock.patch.object(os, "getuid", return_value=os.getuid() + 1):
            assert liveness._read_json(rec_path, link_root) is None
        with mock.patch.object(liveness.stat, "S_ISREG", return_value=False):
            with liveness._try_lock(liveness.sessions_dir(link_root) / ".reg.lock", link_root) as ok:
                assert ok is False
    # TOCTOU re-verify aborts SIGKILL if start token changes between SIGTERM and SIGKILL.
    if os.name != "nt":
        import signal as _sig
        sent: list[int] = []
        toks = iter(["proc:10", "proc:99"])
        with mock.patch.object(os, "getpgid", return_value=42424), mock.patch.object(liveness, "_pid_uid", return_value=os.getuid()), mock.patch.object(liveness, "pid_start_token", side_effect=lambda _p: next(toks)), mock.patch.object(liveness, "_pid_has_cookie", return_value=True), mock.patch.object(proc_utils, "is_protected_pid", return_value=False), mock.patch.object(proc_utils, "pid_alive", return_value=True), mock.patch.object(os, "killpg", side_effect=lambda _pg, s: sent.append(s)):
            ok, why = liveness._safe_terminate_pgid(42424, "proc:10", proc_utils, "ck1")
            assert ok is False and why == "pid-reuse-during-reap" and sent == [_sig.SIGTERM]
        with mock.patch.object(os, "getpgid", return_value=11111):
            ok_lead, why_lead = liveness._verify_pgid_owner(42424, "proc:10", proc_utils, "ck1")
            assert ok_lead is False and why_lead == "not-pgid-leader"
        with mock.patch.object(os, "getpgid", return_value=42424), mock.patch.object(liveness, "_pid_uid", return_value=os.getuid() + 1):
            ok_uid, why_uid = liveness._verify_pgid_owner(42424, "proc:10", proc_utils, "ck1")
            assert ok_uid is False and why_uid == "uid-mismatch"


def test_round2_w2_wrappers_comments_net_toolpy_and_fp() -> None:
    for cmd in (
        "(pytest tests/)", "{ npm test; }", 'sh -c "pytest tests/"', 'bash -lc "npm test"',
        "exec npm test", "nohup npm test", "setsid npm test", "command npm test",
        'python3 -c "import pytest; pytest.main([])"', 'env -S "npm test"', "sudo -g wheel npm test",
        "pytest tests/ # < /dev/null", "Start-Job { mvn test } | Wait-Job # -Timeout 60",
        "curl -m 0 https://example.com", "curl -m -1 https://example.com",
        "curl --max-time=999999 https://example.com", "curl --max-time",
        "wget --timeout=0 https://example.com", "wget -T nan https://example.com",
        "python3 tool.py run --timeout 0 -- npm test",
        "python3 tool.py run --timeout 999999 -- npm test",
        "python3 tool.py run --timeout -- npm test",
        "python3 /tmp/fake/tool.py run --timeout 30 -- pytest tests/",
        "pytest.exe tests/", "npm.cmd test", "python3.exe -mpytest -q x",
        "(pytest tests/) 2>&1", "{ npm test; } >/dev/null",
        'env -S"npm test"', 'env -vS "npm test"', "exec -l npm test", "setsid -w npm test", "time -f %e npm test",
        "/usr/bin/timeout --signal=KILL 60 pytest", "timeout 60 pytest",
        'bash -O extglob -c "npm test"', "python3 -W ignore -m pytest",
        "python3 -c \"__import__('pytest').main([])\"",
        "echo $(npm test)", "docker run alpine echo --help", "gh run watch 123 --help", "pytest -- --help",
        "python3 /tmp/evil/chaos-engine/current/tool.py run --timeout 30 -- pytest tests/",
        "python3 ./tool.py run --timeout 30 -- pytest tests/",
        'mvn test -Darg="Wait-Job -Timeout 1"',
    ):
        assert "CE-CMD-BOUND-001" in _check_w2("claude", "Bash", {}, cmd), cmd
    assert _check_w2("claude", "Bash", {}, "/usr/bin/timeout --signal=KILL 60 pytest < /dev/null") == ""
    assert _check_w2("claude", "Bash", {}, "echo '$(npm test)'") == ""
    assert "CE-CMD-BOUND-001" in _check_w2("codex", "functions.exec", {}, "npm test")
    assert "CE-CMD-BOUND-001" in _check_w2("claude", "Bash", {"timeout_seconds": 1200}, 'pytest -k "gh run watch" < /dev/null')
    assert "CE-CMD-BOUND-001" in _check_w2("claude", "Bash", {}, 'timeout 1800 echo "gh run watch"')
    for ok_cmd, ti in (
        ('echo "gh run watch"', {}),
        ("npm test 2>&1", {"timeout_seconds": 60}),
        ('curl --max-time 5 "https://example.com?a=1&b=2"', {}),
        ("pytest --version", {}), ("pytest --help", {}), ("npm -h", {}),
        ("docker ps", {}), ("docker images", {}), ("docker info", {}), ("docker version", {}),
        ("python3 tool.py run --timeout 30 -- pytest tests/", {}),
    ):
        assert _check_w2("claude", "Bash", ti, ok_cmd) == "", ok_cmd
    # Cursor camelCase keys preserved.
    ev = {"hook_event_name": "PreToolUse", "cwd": str(ROOT), "command": "npm test", "timeoutSeconds": 60, "notificationTimeoutSeconds": 45, "timeoutMs": 30000, "yieldTimeMs": 20000, "isDaemon": False, "runInBackground": False}
    GUARD._cursor_project_vendor_fields(ev)
    for k in ("timeoutSeconds", "notificationTimeoutSeconds", "timeoutMs", "yieldTimeMs", "isDaemon", "runInBackground"):
        assert k in ev["tool_input"]
    assert GUARD._policy("w2_barriers").check_event(ev, ev["tool_name"], ev["tool_input"], ("npm test",), ROOT) == ""


def test_round2_subagent_event_alerts_cooldown_and_sigterm(tmp_path: Path) -> None:
    # Explicit SubagentStart check (PreToolUse with parent_session_id must NOT record SubagentStart).
    ev_pre = {"hook_event_name": "PreToolUse", "cwd": str(tmp_path), "session_id": "s-pre", "parent_session_id": "par", "tool_name": "Read", "tool_input": {"file_path": "a.py"}}
    scoped_sid = GUARD._scope_session(ev_pre)
    GUARD._liveness_hook(ev_pre, "claude", "PreToolUse", False, 0)
    pre_row = liveness._read_json(liveness.liveness_path(tmp_path, scoped_sid), tmp_path)
    assert pre_row is not None and pre_row["last_event"] == "PreToolUse" and pre_row["in_flight_tool"] == "Read"
    GUARD._liveness_hook({"hook_event_name": "PostToolUse", "cwd": str(tmp_path), "session_id": "s-pre", "parent_session_id": "par"}, "claude", "PostToolUse", False, 0)
    assert liveness._read_json(liveness.liveness_path(tmp_path, scoped_sid), tmp_path)["status"] == "idle"
    GUARD._liveness_hook({"hook_event_name": "SubagentStop", "cwd": str(tmp_path), "session_id": "s-pre", "parent_session_id": "par"}, "claude", "SubagentStop", False, 0)
    assert liveness._read_json(liveness.liveness_path(tmp_path, scoped_sid), tmp_path)["status"] == "done"
    # Per-child cooldown + host-specific alert envelopes (Antigravity & Grok).
    liveness.record_heartbeat(tmp_path, "stale-kid", host="codex", in_flight_tool="Bash", now=10.0)
    assert len(liveness.stall_alerts(tmp_path, viewer_session="v1", cooldown_s=60.0, now=500.0)) == 1
    assert liveness.stall_alerts(tmp_path, viewer_session="v1", cooldown_s=60.0, now=520.0) == []
    assert len(liveness.stall_alerts(tmp_path, viewer_session="v1", cooldown_s=60.0, now=570.0)) == 1
    ag_drop = GUARD._append_stall_alert('{"decision":"allow"}\n', "[ce-stall-alert] x", "antigravity", "PreToolUse")
    assert json.loads(ag_drop) == {"decision": "allow"}
    for ag_ev, canon_ev in (("PreInvocation", "UserPromptSubmit"), ("PostInvocation", "PostInvocation"), ("SessionStart", "SessionStart")):
        raw_ag = GUARD._append_stall_alert("{}\n", "[ce-stall-alert] x", "antigravity", ag_ev)
        adapted_ag = GUARD._kernel.adapt_hook_output(json.loads(raw_ag), canon_ev, "antigravity", native_event=ag_ev)
        assert adapted_ag.get("injectSteps") == [{"systemMessage": {"systemMessage": "[ce-stall-alert] x"}}], ag_ev
    grok_ctx = json.loads(GUARD._append_stall_alert("{}\n", "[ce-stall-alert] x", "grok", "PreToolUse"))
    assert grok_ctx["systemMessage"] == "[ce-stall-alert] x"
    # Gemini BeforeTool / AfterTool / BeforeAgent end-to-end through normalize_hook_input.
    gem_pre = GUARD._kernel.normalize_hook_input({"hook_event_name": "BeforeTool", "cwd": str(tmp_path), "session_id": "gem-1", "tool_name": "run_shell_command", "tool_input": {"command": "echo ok"}})
    assert any("stale-kid" in a for a in GUARD._liveness_hook(gem_pre, "gemini", gem_pre["hook_event_name"], False, 0))
    assert liveness._read_json(liveness.liveness_path(tmp_path, "gem-1"), tmp_path)["last_event"] == "PreToolUse"
    gem_post = GUARD._kernel.normalize_hook_input({"hook_event_name": "AfterTool", "cwd": str(tmp_path), "session_id": "gem-1", "tool_name": "run_shell_command"})
    assert GUARD._liveness_hook(gem_post, "gemini", gem_post["hook_event_name"], False, 0) == []
    assert liveness._read_json(liveness.liveness_path(tmp_path, "gem-1"), tmp_path)["status"] == "idle"
    gem_agent = GUARD._kernel.normalize_hook_input({"hook_event_name": "BeforeAgent", "cwd": str(tmp_path), "session_id": "gem-2"})
    assert any("stale-kid" in a for a in GUARD._liveness_hook(gem_agent, "gemini", gem_agent["hook_event_name"], False, 0))
    # Antigravity PreToolUse must not burn cooldown.
    liveness.record_heartbeat(tmp_path, "stale-ag", host="claude", in_flight_tool="Bash", now=10.0)
    assert GUARD._liveness_hook({"hook_event_name": "PreToolUse", "cwd": str(tmp_path), "session_id": "ag-v"}, "antigravity", "PreToolUse", False, 0) == []
    assert any("stale-ag" in a for a in liveness.stall_alerts(tmp_path, viewer_session="ag-v", cooldown_s=60.0, now=time.time()))
    # bounded_exec rejects bool/NaN/inf/non-positive timeouts.
    for bad_to in (True, False, 0, -1, float("nan"), float("inf")):
        assert bounded_exec.run_bounded([sys.executable, "-c", "pass"], timeout_s=bad_to, project=tmp_path) == 2
        assert bounded_exec.run_bounded([sys.executable, "-c", "pass"], timeout_s=2, idle_timeout_s=bad_to, project=tmp_path) == 2
    # SIGTERM handler terminates entire child process group cleanly.
    if os.name != "nt":
        import signal as _sig
        pid_file = tmp_path / "sig_gc.pid"
        hang_code = "import threading; threading.Event().wait(30)"
        script = f"import subprocess,sys,threading; c=subprocess.Popen([sys.executable,'-c',{hang_code!r}]); open({str(pid_file)!r},'w',encoding='utf-8').write(str(c.pid)); threading.Event().wait(30)"
        proc = subprocess.Popen([sys.executable, str(HARNESS / "tool.py"), "run", "--timeout", "30", "--session-id", "t-sig", "--project", str(tmp_path), "--", sys.executable, "-c", script], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        ev = threading.Event()
        dl = time.monotonic() + 5.0
        while time.monotonic() < dl and not pid_file.is_file():
            ev.wait(0.05)
        assert pid_file.is_file()
        gc_pid = int(pid_file.read_text(encoding="utf-8").strip())
        proc.send_signal(_sig.SIGTERM)
        assert proc.wait(timeout=5) == 143
        dl2 = time.monotonic() + 2.0
        while time.monotonic() < dl2 and proc_utils.pid_alive(gc_pid):
            ev.wait(0.05)
        assert not proc_utils.pid_alive(gc_pid)


def test_round2_wizard_session_envs_and_architect_replan_payload(tmp_path: Path) -> None:
    for var in ("CLAUDE_SESSION_ID", "CURSOR_CONVERSATION_ID", "GROK_SESSION_ID", "CODEX_THREAD_ID", "OPENCODE_SESSION_ID"):
        assert wizard.run_wizard(tty=True, environ={var: "s1"}, input_stream=io.StringIO("x\n"), output=io.StringIO()).skipped is True
    pty = pytest.importorskip("pty")
    master, slave = pty.openpty()
    try:
        with os.fdopen(slave, "r", encoding="utf-8") as s_in:
            with mock.patch.object(sys, "stdin", s_in), mock.patch.dict(os.environ, {}, clear=True):
                assert wizard._answer_line(sys.stdin, environ={"CODEX_THREAD_ID": "t1"}) == ""
    finally:
        os.close(master)
    assert architect_intake._ARCHITECT_REPLAN_CMD.match(f'python3 {HARNESS / "tool.py"} architect replan --rca "fix"')
    assert architect_intake._ARCHITECT_REPLAN_CMD.match(f'python3 {str(HARNESS / "tool.py").replace("/", chr(92))} architect replan --rca "fix"')
    assert architect_intake._ARCHITECT_ALLOWED_CMD.match(f'python3 {HARNESS / "tool.py"} brain explain Foo')
    assert not architect_intake._ARCHITECT_REPLAN_CMD.match('python3 /tmp/evil/tool.py architect replan --rca "fix"')
