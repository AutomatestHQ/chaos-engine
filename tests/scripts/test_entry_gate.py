"""The ChaosEngine entry gate blocks mutating tools until the session is injected and acked (#629)."""

from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from runtime.repo_layout import hooks_root  # noqa: E402


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ENTRY_GATE = _load("ce_entry_gate_test", hooks_root(ROOT) / "entry_gate.py")


class EntryGateTest(unittest.TestCase):
    def setUp(self) -> None:
        self._temporary = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary.name)

    def tearDown(self) -> None:
        self._temporary.cleanup()

    def test_state_file_path_is_hashed_under_sessions(self) -> None:
        path = ENTRY_GATE.entry_state_path(self.root, "sess-hash-me")
        self.assertEqual(path.parent, self.root / ".chaos-engine-state" / "sessions")
        self.assertTrue(path.name.endswith(".entry.json"))
        self.assertEqual(24, len(ENTRY_GATE.session_hash("sess-hash-me")))

    def test_mutating_tool_blocked_before_injection_and_ack(self) -> None:
        reason = ENTRY_GATE.check_pretool("Edit", {"file_path": "harness/hooks/entry_gate.py"}, session_id="sess-block", root=self.root)
        self.assertIsNotNone(reason)
        self.assertIn("entry gate", reason)

    def test_mutating_bash_blocked_before_entry(self) -> None:
        reason = ENTRY_GATE.check_pretool("Bash", {"command": "git commit -m wip"}, session_id="sess-bash", root=self.root)
        self.assertIsNotNone(reason)

    def test_read_only_tools_never_blocked(self) -> None:
        for tool in ("Read", "View", "List", "Grep", "Glob", "Find", "Cat"):
            with self.subTest(tool=tool):
                self.assertIsNone(ENTRY_GATE.check_pretool(tool, {"file_path": "x"}, session_id="sess-ro", root=self.root), tool)

    def test_protected_entry_tools_never_blocked(self) -> None:
        for tool in ("entry", "retrieve", "brain", "graphify", "memory", "plan"):
            with self.subTest(tool=tool):
                self.assertIsNone(ENTRY_GATE.check_pretool(tool, {}, session_id="sess-prot", root=self.root), tool)

    def test_read_only_bash_command_not_blocked(self) -> None:
        self.assertIsNone(ENTRY_GATE.check_pretool("Bash", {"command": "ls -la"}, session_id="sess-bashro", root=self.root))

    def test_allowed_after_injected_and_acked(self) -> None:
        ENTRY_GATE.mark_session_injected("sess-ack", root=self.root, now=1_000.0)
        blocked = ENTRY_GATE.check_pretool("Write", {"file_path": "x"}, session_id="sess-ack", root=self.root, now=1_000.0)
        self.assertIsNotNone(blocked)
        state = ENTRY_GATE.mark_entrypoint_acked("sess-ack", root=self.root, now=2_000.0)
        self.assertTrue(state["acked"])
        self.assertTrue(state["injected"])
        self.assertIsNone(ENTRY_GATE.check_pretool("Write", {"file_path": "x"}, session_id="sess-ack", root=self.root, now=2_000.0))

    def test_mark_session_injected_writes_state_file(self) -> None:
        state = ENTRY_GATE.mark_session_injected("sess-mark", root=self.root, now=1_000.0)
        self.assertTrue(state["injected"])
        self.assertFalse(state["acked"])
        path = ENTRY_GATE.entry_state_path(self.root, "sess-mark")
        self.assertTrue(path.is_file())
        payload = json.loads(path.read_text(encoding="utf-8"))
        self.assertTrue(payload["injected"])
        self.assertFalse(payload["acked"])
        self.assertEqual(1_000.0, float(payload["updatedAt"]))

    def test_mark_entrypoint_acked_writes_state_file(self) -> None:
        ENTRY_GATE.mark_session_injected("sess-ack2", root=self.root, now=1_000.0)
        state = ENTRY_GATE.mark_entrypoint_acked("sess-ack2", root=self.root, now=2_000.0)
        self.assertTrue(state["acked"])
        self.assertTrue(state["injected"])
        payload = json.loads(ENTRY_GATE.entry_state_path(self.root, "sess-ack2").read_text(encoding="utf-8"))
        self.assertTrue(payload["acked"])
        self.assertTrue(payload["injected"])

    def test_fail_closed_on_unreadable_state(self) -> None:
        path = ENTRY_GATE.entry_state_path(self.root, "sess-corrupt")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{not json", encoding="utf-8")
        reason = ENTRY_GATE.check_pretool("Edit", {"file_path": "x"}, session_id="sess-corrupt", root=self.root)
        self.assertIsNotNone(reason)

    def test_blank_session_id_does_not_deny_mutation(self) -> None:
        edit = {"file_path": "harness/hooks/entry_gate.py"}
        self.assertIsNone(ENTRY_GATE.check_pretool("Edit", edit, root=self.root))
        self.assertIsNone(ENTRY_GATE.check_pretool("Edit", edit, session_id="", root=self.root))
        self.assertIsNone(ENTRY_GATE.check_pretool("Edit", edit, session_id="   ", root=self.root))
        self.assertIsNone(ENTRY_GATE.check_pretool("Bash", {"command": "git commit -m wip"}, session_id="", root=self.root))

    def test_blank_session_ignores_unacked_state_file(self) -> None:
        state = ENTRY_GATE.mark_session_injected("   ", root=self.root, now=1_000.0)
        self.assertTrue(state["injected"])
        self.assertFalse(state["acked"])
        self.assertIsNone(ENTRY_GATE.check_pretool("Write", {"file_path": "x"}, session_id="", root=self.root))
        self.assertIsNone(ENTRY_GATE.check_pretool("Write", {"file_path": "x"}, session_id="   ", root=self.root))

    def test_cross_host_and_windows_quoted_entry_parity(self) -> None:
        for tool in ("read_file", "view_file", "read_many_files", "grep_search", "list_dir", "find_by_name"):
            self.assertIsNone(ENTRY_GATE.check_pretool(tool, {"path": "x"}, session_id="sess-ro2", root=self.root), tool)
        for tool, payload in (("write_to_file", {"TargetFile": "x.py"}), ("replace_file_content", {"TargetFile": "x.py"}), ("multi_replace_file_content", {"TargetFile": "x.py"}), ("PowerShell", {"CommandLine": "Set-Content a.txt hi"}), ):
            reason = ENTRY_GATE.check_pretool(tool, payload, session_id="sess-mut2", root=self.root)
            self.assertIsNotNone(reason, tool)
            self.assertIn("SKILL.md", reason)
            self.assertIn("tool.py entry", reason)

        quoted = r'py -3 "C:\Users\clean\update\.chaos-engine\tool.py" entry --full'
        self.assertTrue(ENTRY_GATE.is_protected_shell_command({"CommandLine": quoted}))
        self.assertIsNone(ENTRY_GATE.check_pretool("PowerShell", {"CommandLine": quoted}, session_id="sess-win", root=self.root))
        self.assertFalse(ENTRY_GATE.is_protected_shell_command({"command": "rm -rf . && python3 tool.py entry"}))
        self.assertIsNotNone(ENTRY_GATE.check_pretool("Bash", {"command": "rm -rf . && python3 tool.py entry"}, session_id="sess-win", root=self.root))
        for sneaky in (
            "python3 .chaos-engine/tool.py entry | tee foo.txt",
            "python3 .chaos-engine/tool.py entry > out.txt",
            "python3 .chaos-engine/tool.py entry $(touch x)",
            "echo ok && python3 .chaos-engine/tool.py entry `id`",
            "rm -rf / # tool.py entry",
        ):
            self.assertFalse(ENTRY_GATE.is_protected_shell_command({"command": sneaky}), sneaky)
        self.assertTrue(ENTRY_GATE.is_protected_shell_command({"command": 'python3 .chaos-engine/tool.py brain skill "a | b > c"'}))

        for tool, inp, ev, expected in (
            ("read_file", {"AbsolutePath": r"C:\repo\.chaos-engine\skills\chaos-engine\SKILL.md"}, "PreToolUse", True),
            ("Edit", {"file_path": "harness/skills/chaos-engine/SKILL.md"}, "PreToolUse", False),
            ("read_file", {"AbsolutePath": "docs/not-skill.md"}, "PreToolUse", False),
            ("PowerShell", {"CommandLine": quoted}, "PreToolUse", True),
            ("Bash", {"command": quoted}, "PostToolUse", True),
        ):
            self.assertEqual(expected, ENTRY_GATE.is_entrypoint_ack(tool, inp, event_name=ev), (tool, ev))

    def test_resolve_entry_root_and_reset_ack(self) -> None:
        repo = self.root / "repo"
        (repo / ".git").mkdir(parents=True)
        agents = repo / ".agents" / "skills"
        agents.mkdir(parents=True)
        sub = repo / "src" / "pkg"
        sub.mkdir(parents=True)
        self.assertEqual(repo, ENTRY_GATE.resolve_entry_root(agents))
        self.assertEqual(repo, ENTRY_GATE.resolve_entry_root(sub))
        ENTRY_GATE.mark_session_injected("sess-keep", root=repo, now=1.0)
        ENTRY_GATE.mark_entrypoint_acked("sess-keep", root=repo, now=2.0)
        kept = ENTRY_GATE.mark_session_injected("sess-keep", root=sub, now=3.0, reset_ack=False)
        self.assertTrue(kept["acked"])
        cleared = ENTRY_GATE.mark_session_injected("sess-keep", root=sub, now=4.0, reset_ack=True)
        self.assertFalse(cleared["acked"])


def test_entry_gate_wiring_and_antigravity_parity_629(monkeypatch, tmp_path):
    lifecycle = _load("ce_q_lifecycle", ROOT / "harness/hooks/lifecycle.py")
    guard = _load("ce_q_guard", ROOT / "harness/hooks/guard.py")
    fast_path = _load("ce_q_fast_path", ROOT / "harness/hooks/fast_path.py")
    brain_cli = _load("ce_q_brain_cli", ROOT / "harness/runtime/brain_cli.py")
    deleg = _load("ce_q_deleg_675", ROOT / "harness/hooks/delegation_gate.py")

    monkeypatch.setenv("CHAOS_ENGINE_HOOK_EVENT", "SessionStart")
    pane_calls = []
    with monkeypatch.context() as mp:
        mp.setattr(lifecycle, "_launch_plan_pane", lambda *a, **kw: pane_calls.append(kw))
        lifecycle.session_start_context("token", "activation", session_id="  sid-pad  ", project=tmp_path)
        lifecycle.session_start_context("token", "activation", session_id="   ", project=tmp_path)
    assert pane_calls == [{"session_id": "sid-pad"}, {}]
    fwd_sids = []
    fake_pane = type("Pane", (), {"maybe_launch_watch_pane": staticmethod(lambda _proj, session_id="": fwd_sids.append(session_id))})()
    (tmp_path / "dummy.py").write_text("", encoding="utf-8")
    with monkeypatch.context() as mp:
        mp.setattr(lifecycle, "_overlay_module", lambda name: tmp_path / "dummy.py")
        mp.setattr(lifecycle, "_ce_load_module", lambda name, path: fake_pane)
        lifecycle._launch_plan_pane(tmp_path, session_id="  sid-pad  ")
        lifecycle._launch_plan_pane(tmp_path, session_id="   ")
    assert fwd_sids == ["sid-pad", ""]
    monkeypatch.setattr(lifecycle, "_launch_plan_pane", lambda project, session_id="": None)
    text = lifecycle.session_start_context("token", "activation", session_id="sess-q", project=tmp_path)
    state = ENTRY_GATE.load_entry_state(tmp_path, "sess-q")
    assert state["injected"] is True and state["acked"] is False
    assert "caveman=ultra" in text and "ponytail=ultra" in text and "radio silence" in text and "MemPalace" in text and "Graphify" in text and "brain-map" in text

    seen = []
    monkeypatch.setattr(lifecycle, "_launch_plan_pane", lambda project, session_id="": seen.append(project))
    monkeypatch.setenv("CHAOS_ENGINE_HOOK_EVENT", "SubagentStart")
    lifecycle.session_start_context("token", "activation", session_id="sess-sub", project=tmp_path)
    assert seen == [] and ENTRY_GATE.load_entry_state(tmp_path, "sess-sub")["injected"] is True

    guard.note_entrypoint_ack({"hook_event_name": "PostToolUse", "session_id": "sess-ack", "cwd": str(tmp_path), "tool_name": "Read", "tool_input": {"file_path": "harness/skills/chaos-engine/SKILL.md"}}, "PostToolUse")
    assert ENTRY_GATE.load_entry_state(tmp_path, "sess-ack")["acked"] is True
    guard._open_pr_pretool({"hook_event_name": "PostToolUse", "session_id": "sess-entry", "cwd": str(tmp_path), "tool_name": "Bash", "tool_input": {"command": "python3 tool.py entry --full"}}, "PostToolUse", ("python3 tool.py entry --full",))
    assert ENTRY_GATE.load_entry_state(tmp_path, "sess-entry")["acked"] is True

    edit = {"hook_event_name": "PreToolUse", "session_id": "sess-block", "cwd": str(tmp_path), "tool_name": "Edit", "tool_input": {"file_path": "harness/hooks/lifecycle.py"}}
    assert "entry gate" in (guard._open_pr_pretool(edit, "PreToolUse", ())[0] or "")
    assert guard.entry_gate_pretool_reason(dict(edit, tool_name="Read", tool_input={"file_path": "README.md"}), "PreToolUse") == ""
    for tool in ("entry", "retrieve", "brain", "graphify", "memory", "plan"):
        assert guard.entry_gate_pretool_reason(dict(edit, tool_name=tool, tool_input={}), "PreToolUse") == ""
    assert guard.entry_gate_pretool_reason(dict(edit, tool_name="Bash", tool_input={"command": "python3 tool.py entry"}), "PreToolUse") == ""
    ENTRY_GATE.mark_session_injected("sess-block", root=tmp_path)
    assert guard._open_pr_pretool(edit, "PreToolUse", ())[0]
    ENTRY_GATE.mark_entrypoint_acked("sess-block", root=tmp_path)
    assert guard._open_pr_pretool(edit, "PreToolUse", ())[0] == ""

    r_boot, _ = guard._open_pr_pretool({"hook_event_name": "PreToolUse", "cwd": str(tmp_path), "session_id": "sess-unacked", "tool_name": "Write", "tool_input": {"path": "installer/bootstrap.py"}}, "PreToolUse", ())
    assert r_boot and "bootstrap_parts" in r_boot and "entry gate" not in r_boot
    blank_edit = {"hook_event_name": "PreToolUse", "cwd": str(tmp_path), "tool_name": "Edit", "tool_input": {"file_path": "a.py"}}
    assert guard.entry_gate_pretool_reason(blank_edit, "PreToolUse") == ""
    assert "entry gate" not in (guard._open_pr_pretool(blank_edit, "PreToolUse", ())[0] or "")
    assert guard.entry_gate_pretool_reason(dict(blank_edit, session_id="   "), "PreToolUse") == ""
    assert "entry gate" in guard.entry_gate_pretool_reason(dict(blank_edit, session_id="sess-still-closed"), "PreToolUse")

    (tmp_path / ".chaos-engine-state").mkdir(exist_ok=True)
    (tmp_path / ".chaos-engine-state" / "brain-map.md").write_text("symbol: Widget\n", encoding="utf-8")
    monkeypatch.setenv("CHAOS_ENGINE_HOOK_EVENT", "SessionStart")
    monkeypatch.setattr(lifecycle, "_launch_plan_pane", lambda project, session_id="": None)
    bmap_text = lifecycle.session_start_context("token", "activation", session_id="sess-map", project=tmp_path)
    assert "symbol: Widget" in bmap_text and "tool.py brain explain" in bmap_text

    (tmp_path / ".git").mkdir()
    skill_file = tmp_path / "harness" / "skills" / "chaos-engine" / "SKILL.md"
    skill_file.parent.mkdir(parents=True)
    skill_file.write_text("# skill\n", encoding="utf-8")
    assert fast_path.safe_read({"hook_event_name": "PreToolUse", "tool_name": "Read", "tool_input": {"file_path": "harness/skills/chaos-engine/SKILL.md"}}, cwd=tmp_path) is False
    r_deny, _ = guard._open_pr_pretool({"hook_event_name": "PreToolUse", "session_id": "sess-deny", "cwd": str(tmp_path), "tool_name": "Write", "tool_input": {"path": "installer/bootstrap.py", "content": "SKILL.md"}}, "PreToolUse", ())
    assert r_deny and ENTRY_GATE.load_entry_state(tmp_path, "sess-deny")["acked"] is False
    agents_dir, sub_dir = tmp_path / ".agents", tmp_path / "sub"
    agents_dir.mkdir(); sub_dir.mkdir()
    lifecycle.session_start_context("tok", "act", session_id="sess-agy", project=agents_dir)
    assert guard._open_pr_pretool({"hook_event_name": "PreToolUse", "session_id": "sess-agy", "cwd": str(sub_dir), "tool_name": "read_file", "tool_input": {"AbsolutePath": str(skill_file)}}, "PreToolUse", ())[0] == ""
    assert ENTRY_GATE.load_entry_state(tmp_path, "sess-agy")["acked"] is True
    lifecycle.session_start_context("tok", "act", session_id="sess-agy", project=tmp_path)
    assert ENTRY_GATE.load_entry_state(tmp_path, "sess-agy")["acked"] is True
    monkeypatch.setenv("CHAOS_ENGINE_COMPACT_REACK", "1")
    lifecycle.session_start_context("tok", "act", session_id="sess-agy", project=tmp_path)
    assert ENTRY_GATE.load_entry_state(tmp_path, "sess-agy")["acked"] is False

    win_cmd = r'py -3 "C:\Users\clean\.chaos-engine\tool.py" entry --full'
    guard._open_pr_pretool({"hook_event_name": "PostToolUse", "session_id": "sess-win", "cwd": str(tmp_path), "tool_name": "PowerShell", "tool_input": {"CommandLine": win_cmd}}, "PostToolUse", (win_cmd,))
    assert ENTRY_GATE.load_entry_state(tmp_path, "sess-win")["acked"] is True
    monkeypatch.setenv("CHAOS_ENGINE_SESSION_ID", "sess-cli")
    brain_cli.entry_command(tmp_path / "harness", ["--full"], lambda *a: {}, lambda *a: tmp_path, lambda *a: {}, lambda args: (True, str(tmp_path), "", "", "", ""), lambda *a, **kw: "ok\n")
    assert ENTRY_GATE.load_entry_state(tmp_path, "sess-cli")["acked"] is True
    monkeypatch.delenv("CHAOS_ENGINE_SESSION_ID", raising=False)
    lifecycle.session_start_context("tok", "act", session_id="sess-latest-675", project=tmp_path)
    assert ENTRY_GATE.read_latest_session(tmp_path) == "sess-latest-675"
    brain_cli.entry_command(tmp_path / "harness", ["--full", "--direct"], lambda *a: {}, lambda *a: tmp_path, lambda *a: {}, lambda args: (True, str(tmp_path), "", "", "", ""), lambda *a, **kw: "ok\n")
    assert ENTRY_GATE.load_entry_state(tmp_path, "sess-latest-675")["acked"] is True
    assert deleg.receipt_path(tmp_path, session_id="sess-latest-675").is_file() and deleg.execution_mode(tmp_path, session_id="sess-latest-675") == "single"


if __name__ == "__main__":
    unittest.main()
