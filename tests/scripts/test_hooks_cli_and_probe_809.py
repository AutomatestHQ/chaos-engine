"""Installer, probe, doctor, CLI, upgrade, and rollback tests for #809."""

from __future__ import annotations

import json
import os
from pathlib import Path
import importlib.util
import io
import shutil
import subprocess
import sys
from unittest import mock

import pytest

from harness.runtime import identity_audit, user_layer

REPO_ROOT = Path(__file__).resolve().parents[2]
TOOL_PY = REPO_ROOT / "harness" / "tool.py"


def _isolated_env(tmp_path: Path, **extra: str) -> tuple[dict[str, str], Path, Path, Path]:
    home = tmp_path / "home"
    data = tmp_path / "data"
    state = tmp_path / "state"
    ws = tmp_path / "ws"
    for d in (home, data, state, ws):
        d.mkdir(parents=True, exist_ok=True)
    env = {
        "PATH": os.environ.get("PATH", ""),
        "CHAOS_ENGINE_USER_HOME": str(home),
        "CHAOS_ENGINE_USER_DIR": str(data),
        "CHAOS_ENGINE_STATE_DIR": str(state),
        "PYTHONPYCACHEPREFIX": str(tmp_path / "pyc"),
        **extra,
    }
    return env, home, data, state


def test_default_install_writes_no_cursor_or_grok_hooks_and_none_writes_zero_hooks(
    tmp_path: Path, monkeypatch,
) -> None:
    home = tmp_path / "home"
    data = tmp_path / "data"
    state = tmp_path / "state"
    proj = tmp_path / "proj"
    for d in (home, data, state, proj):
        d.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("CHAOS_ENGINE_USER_HOME", str(home))
    monkeypatch.setenv("CHAOS_ENGINE_USER_DIR", str(data))
    monkeypatch.setenv("CHAOS_ENGINE_STATE_DIR", str(state))
    monkeypatch.delenv("CHAOS_ENGINE_USER_HOOKS", raising=False)

    res = user_layer.install_user_layer(home=home, project=proj, source=REPO_ROOT, commit="a" * 40, hooks=True)
    assert res["status"] == "installed"
    assert (home / ".claude" / "settings.json").is_file()
    assert not (home / ".cursor" / "hooks.json").exists()
    assert not (home / ".grok" / "hooks" / "chaos-engine-user.json").exists()

    # --user-hooks none writes zero hooks even if prior install had hooks
    home2 = tmp_path / "home2"
    data2 = tmp_path / "data2"
    state2 = tmp_path / "state2"
    for d in (home2, data2, state2):
        d.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("CHAOS_ENGINE_USER_HOME", str(home2))
    monkeypatch.setenv("CHAOS_ENGINE_USER_DIR", str(data2))
    monkeypatch.setenv("CHAOS_ENGINE_STATE_DIR", str(state2))
    res2 = user_layer.install_user_layer(
        home=home2, project=proj, source=REPO_ROOT, commit="b" * 40, hooks=True, user_hooks="none",
    )
    assert res2["status"] == "installed"
    assert not (home2 / ".claude" / "settings.json").exists()
    assert not (home2 / ".cursor" / "hooks.json").exists()
    assert not (home2 / ".codex" / "hooks.json").exists()


def test_probe_refuses_blocking_launcher_and_leaves_files_untouched(tmp_path: Path) -> None:
    home = tmp_path / "home"
    bad_payload = tmp_path / "bad_payload"
    (bad_payload / "hooks").mkdir(parents=True, exist_ok=True)
    (bad_payload / "runtime").mkdir(parents=True, exist_ok=True)
    launcher = bad_payload / "hooks" / "launch.py"
    launcher.write_text("#!/usr/bin/env python3\nimport sys\nprint('blocked all', file=sys.stderr)\nsys.exit(2)\n", encoding="utf-8")

    probe = user_layer.probe_user_hooks(("cursor",), payload_root=bad_payload, launch=launcher, home=home)
    assert probe["passed"] is False
    assert probe["failedHost"] == "cursor"
    assert probe["failedShape"] == "a_echo_with_id"
    assert not (home / ".cursor" / "hooks.json").exists()


def test_upgrade_from_c8b8938_keeps_foreign_hooks_and_strips_unselected(
    tmp_path: Path, monkeypatch,
) -> None:
    home = tmp_path / "home"
    data = tmp_path / "data"
    state = tmp_path / "state"
    proj = tmp_path / "proj"
    for d in (home, data, state, proj):
        d.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("CHAOS_ENGINE_USER_HOME", str(home))
    monkeypatch.setenv("CHAOS_ENGINE_USER_DIR", str(data))
    monkeypatch.setenv("CHAOS_ENGINE_STATE_DIR", str(state))
    monkeypatch.delenv("CHAOS_ENGINE_USER_HOOKS", raising=False)

    # Seed c8b8938-style Cursor hooks with failClosed: true + a foreign hook
    cursor_hooks = home / ".cursor" / "hooks.json"
    cursor_hooks.parent.mkdir(parents=True, exist_ok=True)
    cursor_hooks.write_text(
        json.dumps({
            "version": 1,
            "hooks": {
                "preToolUse": [
                    {"command": "python3 /opt/chaos-engine/current/launch.py cursor PreToolUse --layer user", "failClosed": True},
                    {"command": "./foreign-hook.sh"},
                ]
            },
        }),
        encoding="utf-8",
    )

    user_layer.install_user_layer(home=home, project=proj, source=REPO_ROOT, commit="c" * 40, hooks=True)
    updated_cursor = json.loads(cursor_hooks.read_text(encoding="utf-8"))
    cmds = [item["command"] for item in updated_cursor["hooks"]["preToolUse"]]
    assert "./foreign-hook.sh" in cmds
    assert not any("launch.py" in c for c in cmds)
    receipt = json.loads((data / "user-receipt.json").read_text(encoding="utf-8"))
    assert "cursor" in receipt["removedHooks"]


def test_doctor_identity_four_states_and_incident_repro(tmp_path: Path, monkeypatch) -> None:
    home = tmp_path / "home"
    data = tmp_path / "data"
    state = tmp_path / "state"
    proj = tmp_path / "proj"
    for d in (home, data, state, proj):
        d.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("CHAOS_ENGINE_USER_HOME", str(home))
    monkeypatch.setenv("CHAOS_ENGINE_USER_DIR", str(data))
    monkeypatch.setenv("CHAOS_ENGINE_STATE_DIR", str(state))
    monkeypatch.delenv("CHAOS_ENGINE_USER_HOOKS", raising=False)

    user_layer.install_user_layer(
        home=home, project=proj, source=REPO_ROOT, commit="d" * 40, hooks=True, user_hooks=("claude", "cursor"),
    )

    # 1. probe-verified healthy baseline on fresh install (raw health log still unknown until live session)
    assert identity_audit.summarize_host_health(state, "claude")["state"] == "unknown"
    doc_fresh = user_layer.doctor_user_scope(proj, probe_hooks=False)
    assert doc_fresh["status"] == "healthy"
    assert doc_fresh["components"]["identity:claude"]["identityState"] == "probe-verified"
    assert doc_fresh["components"]["identity:claude"]["status"] == "healthy"

    # 2. healthy state after strong T0 allow
    identity_audit.append_health_event(
        state_root=state, host="claude", event="PreToolUse", tier="T0", source="payload.session_id",
        policy="strict", decision="allow", code="CE_OK", raw_fields=("session_id", "tool_name"),
    )
    assert identity_audit.summarize_host_health(state, "claude")["state"] == "healthy"

    # 3. degraded state after weak T3 event
    identity_audit.append_health_event(
        state_root=state, host="cursor", event="PreToolUse", tier="T3", source="process.fingerprint",
        policy="degrade", decision="allow", code="CE_IDENTITY_DEGRADED", raw_fields=("cwd", "tool_name"),
    )
    assert identity_audit.summarize_host_health(state, "cursor")["state"] == "degraded"

    # 4. recovery-required after 3 CE_SESSION_REQUIRED* denies in 1 hour
    for _ in range(3):
        identity_audit.append_health_event(
            state_root=state, host="cursor", event="PreToolUse", tier="none", source="none",
            policy="strict", decision="deny", code="CE_SESSION_REQUIRED", raw_fields=("cwd", "tool_name"),
        )
    doc_fail = user_layer.doctor_user_scope(proj, probe_hooks=False)
    assert doc_fail["components"]["identity:cursor"]["identityState"] == "recovery-required"
    assert doc_fail["status"] == "recovery-required"


def test_hooks_cli_status_disable_enable_and_promote(tmp_path: Path) -> None:
    env, home, data, state = _isolated_env(tmp_path)
    proj = tmp_path / "proj"
    proj.mkdir()
    py314 = shutil.which("python3.14") or sys.executable
    subprocess.run(
        [py314, str(REPO_ROOT / "installer" / "install.py"), "install", "--project", str(proj), "--scope", "user", "--user-hooks", "claude,cursor", "--yes"],
        env=env, check=True, capture_output=True, text=True,
    )

    st = subprocess.run([py314, str(TOOL_PY), "hooks", "status", "--json"], env=env, capture_output=True, text=True, check=True)
    st_doc = json.loads(st.stdout)
    assert st_doc["hosts"]["cursor"]["hooksWired"] is True
    assert st_doc["hosts"]["cursor"]["promotedFailClosed"] is False

    # promote refused before strong identity
    pr_ref = subprocess.run([py314, str(TOOL_PY), "hooks", "promote", "--host", "cursor"], env=env, capture_output=True, text=True)
    assert pr_ref.returncode != 0

    # record strong T0 event -> promote succeeds and sets failClosed=true
    identity_audit.append_health_event(
        state_root=state, host="cursor", event="PreToolUse", tier="T0", source="payload.conversation_id",
        policy="degrade", decision="allow", code="CE_OK",
    )
    pr_ok = subprocess.run([py314, str(TOOL_PY), "hooks", "promote", "--host", "cursor", "--json"], env=env, capture_output=True, text=True, check=True)
    assert json.loads(pr_ok.stdout)["status"] == "promoted"
    cur_hooks = json.loads((home / ".cursor" / "hooks.json").read_text(encoding="utf-8"))
    assert cur_hooks["hooks"]["preToolUse"][0]["failClosed"] is True

    # disable with owner-code gate required
    req_env = {**env, "CHAOS_ENGINE_HOOKS_DISABLE_OWNER_CODE": "1", "CHAOS_ENGINE_OWNER_CONFIRM_TOKEN": "owner-42"}
    dis_fail = subprocess.run([py314, str(TOOL_PY), "hooks", "disable", "--host", "cursor"], env=req_env, capture_output=True, text=True)
    assert dis_fail.returncode == 2
    dis_ok = subprocess.run([py314, str(TOOL_PY), "hooks", "disable", "--host", "cursor", "--code", "owner-42"], env=req_env, capture_output=True, text=True, check=True)
    assert (data / "hooks.disabled.cursor").is_file()

    en_ok = subprocess.run([py314, str(TOOL_PY), "hooks", "enable", "--host", "cursor", "--json"], env=env, capture_output=True, text=True, check=True)
    assert not (data / "hooks.disabled.cursor").exists()

    # Owner code gate fails closed when neither hash file nor env token exists
    no_secret_env = {**env, "CHAOS_ENGINE_HOOKS_DISABLE_OWNER_CODE": "1"}
    no_secret_env.pop("CHAOS_ENGINE_OWNER_CONFIRM_TOKEN", None)
    dis_closed = subprocess.run([py314, str(TOOL_PY), "hooks", "disable", "--host", "cursor", "--code", "abcd"], env=no_secret_env, capture_output=True, text=True)
    assert dis_closed.returncode == 2
    assert not (data / "hooks.disabled.cursor").exists()


def test_940_heal_user_scope_hookscli_exclusion_recovery_and_handoff(tmp_path: Path) -> None:
    """#940: Antigravity hook path, HooksCLI exclusion, T3->T0 heal, heal_user_scope, and handoff prompt."""
    env, home, data, state = _isolated_env(tmp_path)
    proj = tmp_path / "proj940"
    proj.mkdir()
    assert identity_audit._HOST_HOOK_FILES_DISPLAY["antigravity"] == "~/.gemini/config/hooks.json"

    # Unbalanced CHAOSENGINE block in ~/.claude/CLAUDE.md should produce a handoff without clobbering user content
    claude_dir = home / ".claude"
    claude_dir.mkdir(parents=True, exist_ok=True)
    claude_md = claude_dir / "CLAUDE.md"
    user_note = "<!-- CHAOSENGINE:START -->\nUser custom notes only\n"
    claude_md.write_text(user_note, encoding="utf-8")

    with mock.patch.dict(os.environ, env, clear=False):
        res = user_layer.install_user_layer(
            home=home, project=proj, source=REPO_ROOT, commit="e" * 40, hosts=("claude",), hooks=True, user_hooks=("claude",),
        )
        assert res["handoffs"], res
        assert claude_md.read_text(encoding="utf-8") == user_note

        # HooksCLI non-session event must not poison host health
        identity_audit.append_health_event(
            state_root=state, host="claude", event="HooksCLI", tier="none", source="cli", policy="degrade", decision="allow", code="CE_OK",
        )
        assert identity_audit.summarize_host_health(state, "claude")["state"] == "unknown"

        # Weak T3 recovers cleanly after a subsequent strong T0 event
        identity_audit.append_health_event(
            state_root=state, host="claude", event="PreToolUse", tier="T3", source="fingerprint", policy="degrade", decision="allow", code="CE_WEAK",
        )
        assert identity_audit.summarize_host_health(state, "claude")["state"] == "degraded"
        identity_audit.append_health_event(
            state_root=state, host="claude", event="PreToolUse", tier="T0", source="payload.session_id", policy="strict", decision="allow", code="CE_OK",
        )
        assert identity_audit.summarize_host_health(state, "claude")["state"] == "healthy"

        # Delete shim and skill, then run deterministic heal_user_scope
        shim = data / "bin" / ("chaosengine-harness.cmd" if os.name == "nt" else "chaosengine-harness")
        skill = home / ".claude" / "skills" / "chaos-engine" / "SKILL.md"
        shim.unlink()
        skill.unlink()
        heal_res = user_layer.heal_user_scope(proj, re_probe=False)
        assert str(shim) in heal_res["healed"]
        assert str(skill) in heal_res["healed"]
        assert shim.is_file() and skill.is_file()
        assert claude_md.read_text(encoding="utf-8") == user_note

        doc = user_layer.doctor_user_scope(proj, probe_hooks=False)
        assert any(k.startswith("handoff:") for k in doc["components"])
        handoff_path = user_layer.write_user_heal_handoff(proj, doc, state_root=state)
        assert handoff_path is not None and handoff_path.is_file()
        prompt = user_layer.consolidated_user_heal_prompt(doc, handoff_path)
        assert "chaosengine-harness doctor --scope user --json" in prompt
        assert "CLAUDE.md" in prompt

        py314 = shutil.which("python3.14") or sys.executable
        fix_doc = subprocess.run(
            [py314, str(REPO_ROOT / "installer" / "install.py"), "doctor", "--project", str(proj), "--scope", "user", "--fix", "--json"],
            env=env, capture_output=True, text=True, check=False,
        )
        assert fix_doc.returncode == 1, fix_doc.stderr
        fix_json = json.loads(fix_doc.stdout)
        assert fix_json["status"] == "recovery-required"
        assert fix_json["heal"]["status"] in {"clean", "healed"}
        heal_prompt = subprocess.run(
            [py314, str(REPO_ROOT / "installer" / "install.py"), "heal", "--project", str(proj), "--scope", "user", "--print-prompt"],
            env=env, capture_output=True, text=True, check=True,
        )
        assert "CLAUDE.md" in heal_prompt.stdout


def _load_bootstrap():
    spec = importlib.util.spec_from_file_location("ce_boot_943", REPO_ROOT / "installer" / "bootstrap.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["ce_boot_943"] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize(
    "name,row,expected_non_actionable",
    [
        ("core", {"status": "healthy", "taskImpact": "required", "detail": "ok"}, True),
        ("legacy", {"status": "compatible-legacy", "taskImpact": "required", "detail": "ok"}, True),
        ("opt", {"status": "absent", "taskImpact": "optional", "detail": "none"}, True),
        ("req-absent", {"status": "absent", "taskImpact": "required", "detail": "missing"}, False),
        ("identity:claude", {"status": "advisory", "taskImpact": "optional", "identityState": "degraded", "detail": "weak"}, False),
        ("origin-drift", {"status": "advisory", "taskImpact": "optional", "detail": "behind"}, False),
        ("adv-req", {"status": "advisory", "taskImpact": "required", "detail": "needs fix"}, False),
        ("mem", {"status": "warn", "taskImpact": "advisory", "detail": "soft"}, True),
        ("dual-layer", {"status": "warn", "taskImpact": "advisory", "detail": "commit skew"}, False),
        ("graphify", {"status": "sync-advisory", "taskImpact": "required-when-indexed", "detail": "not current for this worktree"}, True),
        ("graphify", {"status": "sync-advisory", "taskImpact": "required-when-indexed", "detail": "stale"}, False),
        ("mempalace", {"status": "degraded", "taskImpact": "advisory", "detail": "degraded"}, False),
        ("hooks", {"status": "recovery-required", "taskImpact": "required", "detail": "broken"}, False),
        ("blank", {"status": "advisory", "taskImpact": "optional", "detail": "", "fixNext": ""}, False),
    ],
)
def test_943_actionability_predicate_parity_and_report_invariant(
    tmp_path: Path, name: str, row: dict[str, object], expected_non_actionable: bool,
) -> None:
    """#943: bootstrap and user_layer share one predicate and (healthy < total) == bool(attention)."""
    boot = _load_bootstrap()
    assert boot.is_non_actionable_doctor_component(name, row) is expected_non_actionable
    assert user_layer.is_non_actionable_doctor_component(name, row) is expected_non_actionable

    components = {"core": {"status": "healthy", "taskImpact": "required", "detail": "ok"}, name: row}
    healthy, total, _ = boot.doctor_component_counts(components)
    attention = boot._grouped_attention_items(components)
    unresolved = user_layer._unresolved_user_items({"components": components})

    assert (healthy < total) == bool(attention) == bool(unresolved)
    if not expected_non_actionable:
        report = boot.format_install_report(
            project=tmp_path,
            doctor_status="healthy",
            healthy=healthy,
            total=total,
            attention=attention,
            commit="a" * 40,
            clients={},
            repository="AutomatestHQ/chaos-engine",
            source_label=None,
            elapsed="00:01",
        )
        assert "needs attention)" in report
        assert f"{name} " in report or "Needs attention:" in report
        assert "Fix:" in report or "Needs attention:" in report


def test_943_pre_probe_vs_post_probe_identity_telemetry_and_handoff(tmp_path: Path) -> None:
    """#943: pre-probe weak telemetry is superseded by hooksProbe.probedAt; post-probe stays visible."""
    boot = _load_bootstrap()
    env, home, data, state = _isolated_env(tmp_path)
    proj = tmp_path / "proj943"
    proj.mkdir()

    with mock.patch.dict(os.environ, env, clear=False):
        user_layer.install_user_layer(
            home=home, project=proj, source=REPO_ROOT, commit="f" * 40, hosts=("claude",), hooks=True, user_hooks=("claude",),
        )
        receipt = json.loads((data / "user-receipt.json").read_text(encoding="utf-8"))
        probed_at = float(receipt["hooksProbe"]["probedAt"])
        assert receipt["hooksProbe"]["passed"] is True
        assert probed_at > 0.0

        # 1. Pre-probe weak T3 event (including subsecond ts < probedAt) is superseded -> healthy (0 attention)
        identity_audit.append_health_event(
            state_root=state, host="claude", event="PreToolUse", tier="T3",
            source="fingerprint", policy="degrade", decision="allow", code="CE_WEAK", now=probed_at - 0.05,
        )
        doc_pre = user_layer.doctor_user_scope(proj, probe_hooks=False)
        assert doc_pre["components"]["identity:claude"]["identityState"] == "probe-verified"
        assert doc_pre["components"]["identity:claude"]["status"] == "healthy"
        h_pre, t_pre, _ = boot.doctor_component_counts(doc_pre["components"])
        assert h_pre == t_pre
        assert boot._grouped_attention_items(doc_pre["components"]) == ()
        assert user_layer._unresolved_user_items(doc_pre) == []

        # 2. Post-probe weak T3 event (including subsecond ts > probedAt) remains advisory/degraded even with probe_hooks=True
        identity_audit.append_health_event(
            state_root=state, host="claude", event="PreToolUse", tier="T3",
            source="fingerprint", policy="degrade", decision="allow", code="CE_WEAK", now=probed_at + 0.05,
        )
        for do_probe in (False, True):
            doc_post = user_layer.doctor_user_scope(proj, probe_hooks=do_probe)
            assert doc_post["components"]["identity:claude"]["identityState"] == "degraded"
            assert doc_post["components"]["identity:claude"]["status"] == "advisory"
        h_post, t_post, _ = boot.doctor_component_counts(doc_post["components"])
        assert h_post == t_post - 1
        grouped = boot._grouped_attention_items(doc_post["components"])
        assert grouped and grouped[0][0] == "identity:claude"
        handoff = user_layer.write_user_heal_handoff(proj, doc_post, state_root=state)
        assert handoff is not None and handoff.is_file()
        stream = io.StringIO()
        reporter = boot.InstallReporter(stream=stream, clock=lambda: 1.0, environ={"TERM": "dumb"})
        reporter.success(proj, doc_post, {"claude": {"active": True}}, repository="AutomatestHQ/chaos-engine", scope="user", state_root=state)
        rendered = stream.getvalue()
        assert "1 needs attention)" in rendered
        assert "identity:claude advisory:" in rendered
        assert "Heal handoff" in rendered
        assert "chaosengine-harness doctor --scope user --json" in rendered

        # 3. Re-probing via heal_user_scope updates probedAt and clears the stale post-probe record
        heal_res = user_layer.heal_user_scope(proj, re_probe=True)
        assert heal_res["status"] in {"clean", "healed"}
        receipt_after = json.loads((data / "user-receipt.json").read_text(encoding="utf-8"))
        assert float(receipt_after["hooksProbe"]["probedAt"]) > probed_at
        doc_healed = user_layer.doctor_user_scope(proj, probe_hooks=False)
        assert doc_healed["components"]["identity:claude"]["identityState"] == "probe-verified"
        assert doc_healed["components"]["identity:claude"]["status"] == "healthy"
