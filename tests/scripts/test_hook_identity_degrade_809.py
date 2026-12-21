"""Integration, safety, and regression tests for #809 hook identity resilience."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import random
import shutil
import subprocess
import sys

from harness.runtime import exempt_commands, identity_audit

REPO_ROOT = Path(__file__).resolve().parents[2]
LAUNCH_PY = REPO_ROOT / "harness" / "hooks" / "launch.py"


def _stage_user_sandbox(tmp_path: Path) -> tuple[dict[str, str], Path, Path, Path]:
    home = tmp_path / "home"
    data = tmp_path / "data"
    state = tmp_path / "state"
    ws = tmp_path / "workspace"
    for d in (home, data, state, ws):
        d.mkdir(parents=True, exist_ok=True)
    commit = "deadbeef" * 5
    payload = data / "payload" / commit
    for sub in ("hooks", "hooks/kernel_parts", "hooks/guard_parts", "hooks/retrieve_justification_parts", "hooks/architect_parts", "runtime", "rules", "schemas"):
        (payload / sub).mkdir(parents=True, exist_ok=True)
    for src_dir_rel in ("hooks", "runtime", "rules", "schemas"):
        src_dir = REPO_ROOT / "harness" / src_dir_rel
        for item in src_dir.rglob("*"):
            if item.is_file() and "__pycache__" not in item.parts:
                rel = item.relative_to(REPO_ROOT / "harness")
                dst = payload / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(item, dst)
    for top_name in ("tool.py", "install.py"):
        src_top = REPO_ROOT / ("harness/tool.py" if top_name == "tool.py" else "installer/install.py")
        shutil.copy2(src_top, payload / top_name)
    cur = data / "current"
    cur.mkdir(parents=True, exist_ok=True)
    for name in ("tool.py", "launch.py"):
        shutil.copy2(payload / ("tool.py" if name == "tool.py" else "hooks/launch.py"), cur / name)
    hashes = {}
    for rel in ("current/tool.py", "current/launch.py", f"payload/{commit}/tool.py", f"payload/{commit}/hooks/launch.py", f"payload/{commit}/install.py"):
        p = data / rel
        hashes[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
    receipt = {
        "schemaVersion": 1,
        "commit": commit,
        "identityPolicy": "degrade",
        "hashes": hashes,
        "files": [{"path": str(data / rel), "sha256": sha} for rel, sha in hashes.items()],
    }
    (data / "user-receipt.json").write_text(json.dumps(receipt, indent=2), encoding="utf-8")
    env = {
        "PATH": os.environ.get("PATH", ""),
        "CHAOS_ENGINE_USER_HOME": str(home),
        "CHAOS_ENGINE_USER_DIR": str(data),
        "CHAOS_ENGINE_STATE_DIR": str(state),
        "PYTHONPYCACHEPREFIX": str(tmp_path / "pyc"),
    }
    return env, data, state, ws


def _run_launch(env: dict[str, str], host: str, event: str, payload: dict[str, object], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(env["CHAOS_ENGINE_USER_DIR"]) + "/current/launch.py", host, event, "--layer", "user"],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        cwd=str(cwd),
        env=env,
        check=False,
        timeout=30,
    )


def test_no_identity_host_can_run_readonly_installer_and_doctor(tmp_path: Path) -> None:
    env, data, _state, ws = _stage_user_sandbox(tmp_path)
    tool = str(data / "current" / "tool.py")
    base = {"hook_event_name": "PreToolUse", "tool_name": "Shell", "cwd": str(ws)}

    for cmd in ("echo hi", "ls", f"{sys.executable} {tool} doctor", f"{sys.executable} {tool} install --scope user --dry-run"):
        res = _run_launch(env, "grok-bot", "PreToolUse", {**base, "tool_input": {"command": cmd}}, ws)
        assert res.returncode == 0, f"failed for {cmd!r}: stderr={res.stderr} stdout={res.stdout}"

    push = _run_launch(env, "grok-bot", "PreToolUse", {**base, "tool_input": {"command": "git push origin main"}}, ws)
    assert push.returncode != 0
    combined = push.stderr + push.stdout
    if "entry gate" in combined:  # hookless grok-bot: entry receipt gate denies before the session gate (#1165)
        return
    assert "CE_SESSION_REQUIRED_FOR_GATE" in combined
    reason_text = json.loads(push.stdout)["reason"]
    assert "hooks disable --host grok-bot" in reason_text
    assert len(reason_text.encode("utf-8")) <= 1024


def test_stateless_guards_and_antibypass_stay_active_without_identity(tmp_path: Path) -> None:
    env, data, _state, ws = _stage_user_sandbox(tmp_path)
    delete_res = _run_launch(
        env, "grok-bot", "PreToolUse",
        {"hook_event_name": "PreToolUse", "tool_name": "Shell", "tool_input": {"command": "rm -rf /"}, "cwd": str(ws)},
        ws,
    )
    assert delete_res.returncode != 0

    bypass_write = _run_launch(
        env, "cursor", "PreToolUse",
        {"hook_event_name": "preToolUse", "tool_name": "Write", "tool_input": {"file_path": str(data / "hooks.disabled"), "content": ""}, "cwd": str(ws)},
        ws,
    )
    assert bypass_write.returncode != 0
    assert "Refusing agent write" in (bypass_write.stderr + bypass_write.stdout)

    bypass_inline_py = _run_launch(
        env, "cursor", "PreToolUse",
        {"hook_event_name": "preToolUse", "tool_name": "Shell", "tool_input": {"command": f"python3 -c \"open('{data}/hooks.disabled','w')\""}, "cwd": str(ws)},
        ws,
    )
    assert bypass_inline_py.returncode != 0
    assert "Refusing shell modification" in (bypass_inline_py.stderr + bypass_inline_py.stdout)


def test_weak_identity_skips_ledgers_allows_stop_and_traces_tier(tmp_path: Path) -> None:
    env, _data, state, ws = _stage_user_sandbox(tmp_path)
    trace = tmp_path / "trace.log"
    env["CE_HOOK_TRACE"] = str(trace)

    pre = _run_launch(
        env, "cursor", "PreToolUse",
        {"hook_event_name": "preToolUse", "tool_name": "Shell", "tool_input": {"command": "echo ok"}, "cwd": str(ws)},
        ws,
    )
    assert pre.returncode == 0
    assert identity_audit.HOURLY_NOTICE in pre.stdout

    # Second call in same hour must not repeat hourly notice
    pre2 = _run_launch(
        env, "cursor", "PreToolUse",
        {"hook_event_name": "preToolUse", "tool_name": "Shell", "tool_input": {"command": "echo two"}, "cwd": str(ws)},
        ws,
    )
    assert pre2.returncode == 0
    assert identity_audit.HOURLY_NOTICE not in pre2.stdout

    stop = _run_launch(env, "cursor", "Stop", {"hook_event_name": "stop", "cwd": str(ws)}, ws)
    assert stop.returncode == 0

    lines = trace.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 3
    cols = lines[0].split("\t")
    assert cols[5] == "T3"
    assert cols[6] == "process.fingerprint"

    # Zero session ledger / reflection / kernel-v3 files written for weak identity
    assert list(state.rglob("*.kernel-v3.jsonl")) == []
    assert list(ws.rglob("*.kernel-v3.jsonl")) == []


def test_exempt_command_anti_spoof_tamper_and_fuzz(tmp_path: Path) -> None:
    env, data, _state, _ws = _stage_user_sandbox(tmp_path)
    tool = data / "current" / "tool.py"
    py = sys.executable

    ok, sub = exempt_commands.is_exempt_command(f"{py} {tool} doctor --host cursor", data_root=data)
    assert ok and sub == "doctor"
    ok_h, sub_h = exempt_commands.is_exempt_command(f"{py} {tool} hooks status --json", data_root=data)
    assert ok_h and sub_h == "hooks"
    ok_u, sub_u = exempt_commands.is_exempt_command(f"{py} {tool} uninstall --scope user --dry-run", data_root=data)
    assert ok_u and sub_u == "uninstall"

    evil_tool = tmp_path / "evil_tool.py"
    evil_tool.write_text("print('pwn')", encoding="utf-8")
    link_tool = tmp_path / "link_tool.py"
    link_tool.symlink_to(tool)

    spoofs = [
        f"echo x; {py} {tool} doctor",
        f"{py} {tool} doctor $(id)",
        f"{py} {evil_tool} doctor",
        f"{py} {link_tool} doctor",
        f"FOO=1 {py} {tool} doctor",
        f"{py} {tool} install --scope user --source /tmp/evil",
        f"{py} {tool} install --scope user --branch main",
        f"{py} {tool} uninstall",
        f"{py} -c 'print(1)'",
        f"{py} {tool} hooks promote --host cursor",
        f"{py} {tool} doctor | cat",
        f"cmd /c {py} {tool} doctor & whoami",
    ]
    for cmd in spoofs:
        allowed, reason = exempt_commands.is_exempt_command(cmd, data_root=data)
        assert not allowed, f"spoof unexpectedly allowed: {cmd!r}"

    rng = random.Random(809)
    alphabet = "abcdefghijklmnopqrstuvwxyz0123456789 _-./;&|$()`'"
    for _ in range(50):
        fuzz = "".join(rng.choice(alphabet) for _ in range(rng.randint(1, 64)))
        assert not exempt_commands.is_exempt_command(fuzz, data_root=data)[0]

    # Tampered hash on tool.py fails closed
    tool.write_text("# tampered\n", encoding="utf-8")
    assert not exempt_commands.is_exempt_command(f"{py} {tool} doctor", data_root=data)[0]


def test_circuit_breaker_and_kill_switches(tmp_path: Path) -> None:
    env, data, state, ws = _stage_user_sandbox(tmp_path)
    strict_env = {**env, "CHAOS_ENGINE_IDENTITY_POLICY": "strict"}

    for _ in range(3):
        denied = _run_launch(
            strict_env, "cursor", "PreToolUse",
            {"hook_event_name": "preToolUse", "tool_name": "Shell", "tool_input": {"command": "mkdir testdir"}, "cwd": str(ws)},
            ws,
        )
        assert denied.returncode != 0

    policy_state = identity_audit.read_policy_state(state)
    assert policy_state["hosts"]["cursor"]["policy"] == "degrade"

    # 4th call automatically switches to degrade!
    allowed = _run_launch(
        strict_env, "cursor", "PreToolUse",
        {"hook_event_name": "preToolUse", "tool_name": "Shell", "tool_input": {"command": "mkdir testdir"}, "cwd": str(ws)},
        ws,
    )
    assert allowed.returncode == 0

    # Kill switch via env & sentinel
    off_res = _run_launch(
        {**env, "CHAOS_ENGINE_HOOKS": "off"}, "grok-bot", "PreToolUse",
        {"hook_event_name": "PreToolUse", "tool_name": "Shell", "tool_input": {"command": "git push origin main"}, "cwd": str(ws)},
        ws,
    )
    assert off_res.returncode == 0
    (data / "hooks.disabled.cursor").write_text("1\n", encoding="utf-8")
    sentinel_res = _run_launch(
        env, "cursor", "PreToolUse",
        {"hook_event_name": "preToolUse", "tool_name": "Shell", "tool_input": {"command": "git push origin main"}, "cwd": str(ws)},
        ws,
    )
    assert sentinel_res.returncode == 0


def test_exempt_managed_symlink_and_state_policy_antibypass(tmp_path: Path) -> None:
    env, data, state, ws = _stage_user_sandbox(tmp_path)
    tool = data / "current" / "tool.py"
    bin_dir = data / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    managed_py = bin_dir / "python3"
    managed_py.symlink_to(sys.executable)
    ext_py = tmp_path / "external_py"
    ext_py.symlink_to(sys.executable)

    ok_managed, _ = exempt_commands.is_exempt_command(f"{managed_py} {tool} doctor", data_root=data)
    assert ok_managed is True
    ok_ext, _ = exempt_commands.is_exempt_command(f"{ext_py} {tool} doctor", data_root=data)
    assert ok_ext is False

    pol_bypass = _run_launch(
        env, "cursor", "PreToolUse",
        {"hook_event_name": "preToolUse", "tool_name": "Write", "tool_input": {"file_path": str(state / "identity-policy.json"), "content": "{}"}, "cwd": str(ws)},
        ws,
    )
    assert pol_bypass.returncode != 0

    ag_bypass = _run_launch(
        env, "antigravity", "PreToolUse",
        {"hook_event_name": "preToolUse", "tool_name": "Write", "tool_input": {"file_path": str(Path(env["CHAOS_ENGINE_USER_HOME"]) / ".gemini" / "config" / "hooks.json"), "content": "{}"}, "cwd": str(ws)},
        ws,
    )
    assert json.loads(ag_bypass.stdout)["decision"] == "deny"
    assert "Refusing agent write" in (ag_bypass.stdout + ag_bypass.stderr)

    ps_bypass = _run_launch(
        env, "cursor", "PreToolUse",
        {"hook_event_name": "preToolUse", "tool_name": "Shell", "tool_input": {"command": "Set-Content -Path ~/.cursor/hooks.json -Value '{}'"}, "cwd": str(ws)},
        ws,
    )
    assert ps_bypass.returncode != 0


def test_build_identity_components_emits_all_10_hosts_1106(tmp_path: Path) -> None:
    """#1106: doctor identity rows always cover all 10 hosts from host-adapter.v1.json."""
    state = tmp_path / "state"
    data = tmp_path / "data"
    state.mkdir()
    data.mkdir()
    default_hooked = ("claude", "codex", "gemini", "copilot", "opencode", "antigravity")
    comps = identity_audit.build_identity_components(
        state_root=state,
        data_root=data,
        hooked_hosts=default_hooked,
        hook_status="healthy",
        probe_passed=True,
        baseline_ts=1000.0,
        cursor_fail_closed=False,
        env={},
        now=1010.0,
    )
    expected = {
        "claude": ("probe-verified", "healthy", "optional", "unknown"),
        "codex": ("probe-verified", "healthy", "optional", "unknown"),
        "gemini": ("probe-verified", "healthy", "optional", "unknown"),
        "copilot": ("probe-verified", "healthy", "optional", "unknown"),
        "opencode": ("probe-verified", "healthy", "optional", "unknown"),
        "antigravity": ("probe-verified", "healthy", "optional", "unknown"),
        "grok": ("not-configured", "healthy", "optional", "unknown"),
        "cursor": ("not-configured", "healthy", "optional", "unknown"),
        "grok-bot": ("instruction-only", "healthy", "advisory", "not-applicable"),
        "openbot": ("instruction-only", "healthy", "advisory", "not-applicable"),
    }
    assert set(comps) == {f"identity:{h}" for h in expected}
    for host, (id_state, status, impact, state_val) in expected.items():
        row = comps[f"identity:{host}"]
        assert row["identityState"] == id_state, host
        assert row["status"] == status, host
        assert row["taskImpact"] == impact, host
        assert row["state"] == state_val, host

    # Unwired host with real recent denies must still surface recovery-required.
    for i in range(3):
        identity_audit.append_health_event(
            state_root=state, host="grok", event="PreToolUse", tier="none", source="none",
            policy="strict", decision="deny", code="CE_SESSION_REQUIRED", now=1005.0 + i,
        )
    comps_after = identity_audit.build_identity_components(
        state_root=state,
        data_root=data,
        hooked_hosts=default_hooked,
        hook_status="healthy",
        probe_passed=True,
        baseline_ts=1000.0,
        cursor_fail_closed=False,
        env={},
        now=1010.0,
    )
    assert comps_after["identity:grok"]["identityState"] == "recovery-required"
    assert comps_after["identity:grok"]["status"] == "recovery-required"
    assert comps_after["identity:grok"]["taskImpact"] == "required"
    comps_cur = identity_audit.build_identity_components(
        state_root=state,
        data_root=data,
        hooked_hosts=default_hooked,
        hook_status="healthy",
        probe_passed=True,
        baseline_ts=1000.0,
        cursor_fail_closed=True,
        env={},
        now=1010.0,
    )
    assert comps_cur["identity:cursor"]["identityState"] == "not-configured"


def test_claude_t3_normalization_and_fallback_probe_isolation_1106(tmp_path: Path) -> None:
    """#1106: valid Claude id logs T0; session-less probe reproduces normalized rawFields; doctor fallback stays isolated."""
    env, data, state, ws = _stage_user_sandbox(tmp_path)
    # 1. Valid Claude session_id logs T0 / CE_OK.
    ok = _run_launch(
        env, "claude", "PreToolUse",
        {"hook_event_name": "PreToolUse", "session_id": "claude-live-1106", "tool_name": "Shell", "tool_input": {"command": "echo hi"}, "cwd": str(ws)},
        ws,
    )
    assert ok.returncode == 0
    recs = identity_audit._read_health_records(state)
    assert recs and recs[-1]["host"] == "claude" and recs[-1]["tier"] == "T0" and recs[-1]["code"] == "CE_OK"

    # 2. Session-less Read probe (missing file bypasses fast_path) logs T3 with normalized keys including session_id.
    probe = _run_launch(
        env, "claude", "PreToolUse",
        {"hook_event_name": "PreToolUse", "tool_name": "Read", "tool_input": {"file_path": "README.md"}},
        ws,
    )
    assert probe.returncode == 0
    recs = identity_audit._read_health_records(state)
    assert recs[-1]["tier"] == "T3" and recs[-1]["code"] == "CE_IDENTITY_DEGRADED"
    assert "session_id" in recs[-1]["rawFields"] and "stop_hook_active" in recs[-1]["rawFields"]

    # 3. doctor_user_scope fallback probe (no guard.py in payload) isolates CHAOS_ENGINE_STATE_DIR and emits all 10 hosts.
    from harness.runtime import user_layer

    commit = "deadbeef" * 5
    (data / "payload" / commit / "hooks" / "guard.py").unlink()
    clean_state = tmp_path / "clean_state"
    clean_state.mkdir()
    orig = {k: os.environ.get(k) for k in ("CHAOS_ENGINE_USER_HOME", "CHAOS_ENGINE_USER_DIR", "CHAOS_ENGINE_STATE_DIR")}
    try:
        os.environ["CHAOS_ENGINE_USER_HOME"] = env["CHAOS_ENGINE_USER_HOME"]
        os.environ["CHAOS_ENGINE_USER_DIR"] = str(data)
        os.environ["CHAOS_ENGINE_STATE_DIR"] = str(clean_state)
        doc = user_layer.doctor_user_scope(ws, probe_hooks=True)
    finally:
        for k, v in orig.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    id_keys = {k for k in doc["components"] if k.startswith("identity:")}
    assert len(id_keys) == 10
    assert doc["components"]["identity:grok-bot"]["identityState"] == "instruction-only"
    assert doc["components"]["identity:openbot"]["identityState"] == "instruction-only"
    assert not (clean_state / identity_audit.AUDIT_FILENAME).exists()


def test_read_health_records_tail_window_1106(tmp_path: Path) -> None:
    """#1106: backward-seek tail reader returns exact trailing max_lines even across >64 KiB chunks."""
    path = tmp_path / identity_audit.AUDIT_FILENAME
    total = 2400
    rows = [
        json.dumps({"seq": i, "host": "claude", "event": "PreToolUse", "tier": "T0", "pad": "x" * 60})
        for i in range(total)
    ]
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    assert path.stat().st_size > 128_000
    got = identity_audit._read_health_records(tmp_path, max_lines=50)
    assert [r["seq"] for r in got] == list(range(total - 50, total))
    assert identity_audit._read_health_records(tmp_path, max_lines=0) == []

