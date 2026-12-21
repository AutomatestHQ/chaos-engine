"""Hook exit-2 / hard-block fidelity across five hosts (#5579)."""

from __future__ import annotations

import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import ensure_import_path, hooks_root, installer_entry, references_root  # noqa: E402
ensure_import_path(ROOT)
MATRIX = references_root(ROOT) / "host-parity-matrix.md"
CONTRACT_HOSTS = ("claude", "codex", "gemini", "grok", "copilot", "cursor")
_PRETOOL_STDIN = frozenset({"PreToolUse", "preToolUse", "BeforeTool"})

def _json_object(text: str) -> dict:
    stripped = text.strip()
    if not stripped:
        return {}
    for line in reversed(stripped.splitlines()):
        candidate = line.strip()
        if not candidate.startswith("{"):
            continue
        try:
            value = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            return value
    return {}

def effective_block(host: str, exit_code: int, stdout: str, stderr: str) -> bool:
    """Host PreToolUse parser. Codex exit 2 blocks only when stderr has text."""
    stdout_payload = _json_object(stdout)
    stderr_payload = _json_object(stderr)
    if host == "codex":
        specific = stdout_payload.get("hookSpecificOutput")
        if not isinstance(specific, dict):
            specific = {}
        if exit_code == 0 and specific.get("permissionDecision") == "deny":
            return True
        return exit_code == 2 and bool(stderr.strip())
    if host == "claude":
        if exit_code == 2:
            return True
        decision = stdout_payload.get("decision") or stderr_payload.get("decision")
        return decision in {"block", "deny"}
    if host in {"gemini", "grok"}:
        if exit_code == 2:
            return True
        return stdout_payload.get("decision") in {"block", "deny"}
    if host == "copilot":
        if exit_code != 0:
            return True
        return stdout_payload.get("permissionDecision") == "deny"
    if host == "cursor":
        if exit_code == 2:
            return True
        return stdout_payload.get("permission") == "deny"
    return False

def load_module(name: str, relative: str):
    if relative.startswith("hooks/"):
        path = hooks_root(ROOT) / relative.split("/", 1)[1]
    elif relative == "install.py":
        path = installer_entry(ROOT, "install.py")
    else:
        path = ROOT / relative
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {relative}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module

class Exit2FidelityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.kernel = load_module("ce_kernel_exit2", "hooks/kernel.py")
        cls.lifecycle = load_module("ce_lifecycle_exit2", "hooks/lifecycle.py")

    def test_host_capability_declares_blocking_contract(self):
        expected_honored = {"claude": True, "codex": True, "gemini": True, "grok": True, "copilot": False, "cursor": False, "opencode": False, "antigravity": False, }
        expected_mechanism = {
            "claude": "exit_2",
            "codex": "permission_decision",
            "gemini": "decision_json",
            "grok": "decision_json",
            "copilot": "permission_decision",
            "cursor": "permission_decision",
            "opencode": "throw",
            "antigravity": "decision_json",
        }
        expected_exit = {"claude": 2, "codex": 2, "gemini": 2, "grok": 2, "copilot": 2, "cursor": 2, "opencode": 2, "antigravity": 0, }
        for host, capability in self.kernel.HOST_CAPABILITIES.items():
            with self.subTest(host=host):
                self.assertEqual(expected_exit[host], capability.deny_exit_code)
                self.assertEqual(expected_mechanism[host], capability.hard_block_mechanism)
                self.assertEqual(expected_honored[host], capability.process_exit2_honored)
                if capability.process_exit2_honored:
                    self.assertEqual("", capability.blocking_gap)
                else:
                    self.assertIn("GAP-EXIT2", capability.blocking_gap)

    def test_protocol_deny_returns_exit_two_with_native_payload(self):
        expected_deny = {
            "codex": {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": "fixture-deny", }},
            "claude": {"decision": "block", "reason": "fixture-deny"},
            "gemini": {"decision": "block", "reason": "fixture-deny"},
            "grok": {"decision": "block", "reason": "fixture-deny"},
            "copilot": {"permissionDecision": "deny", "permissionDecisionReason": "fixture-deny", },
            "cursor": {"permission": "deny", "user_message": "fixture-deny", "agent_message": "fixture-deny", },
            "opencode": {"decision": "block", "reason": "fixture-deny"},
            "antigravity": {"decision": "deny", "reason": "fixture-deny"},
        }

        def deny_callback(_event, _host):
            print(json.dumps({"decision": "block", "reason": "fixture-deny"}))
            return 2

        for host in self.kernel.HOST_CAPABILITIES:
            with self.subTest(host=host):
                stdout = io.StringIO()
                stderr = io.StringIO()
                with redirect_stdout(stdout), redirect_stderr(stderr):
                    code = self.lifecycle.run_hook_protocol(
                        json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "true"}, }),
                        {"PreToolUse": deny_callback},
                        normalize=self.kernel.normalize_hook_input,
                        host_for_input=lambda _raw, selected=host: selected,
                        adapt_output=self.kernel.adapt_hook_output,
                    )
                # The protocol returns the callback code. Antigravity's process
                # exit 0 is applied in guard.main so the host reads the JSON.
                self.assertEqual(2, code)
                rendered = stderr.getvalue() if host == "claude" else stdout.getvalue()
                self.assertTrue(rendered.strip(), msg=f"empty payload host={host}")
                payload = json.loads(rendered.strip().splitlines()[-1])
                self.assertEqual(expected_deny[host], payload)

    def test_matrix_documents_gap_exit2_for_thin_hosts(self):
        text = MATRIX.read_text(encoding="utf-8")
        self.assertIn("GAP-EXIT2", text)
        self.assertIn("process_exit2_honored", text)
        self.assertIn("test_chaos_engine_exit2_fidelity.py", text)
        marker = "GAP-EXIT2-SENTENCE:"
        sentence = next(line[len(marker):].strip() for line in text.splitlines() if line.startswith(marker))
        self.assertEqual(sentence, self.kernel._GAP_EXIT2_FALLBACK)
        self.assertEqual(sentence, self.kernel.gap_exit2_sentence())

    def test_doctor_surfaces_blocking_gap_warnings(self):
        install = load_module("ce_install_exit2", "install.py")
        document = {
            "kind": "doctor",
            "status": "healthy",
            "commit": "deadbeef",
            "components": {},
            "kernel": {"status": "healthy", "capabilities": {host: {"processExit2Honored": cap.process_exit2_honored, "blockingGap": cap.blocking_gap, } for host, cap in self.kernel.HOST_CAPABILITIES.items()}, },
        }
        rendered = install.format_health_report(document)
        self.assertIn("GAP-EXIT2", rendered)
        self.assertNotIn("host/grok", rendered)
        self.assertIn("host/copilot", rendered)

    def test_exit2_capability_has_three_states_and_only_unsupported_warns(self):
        install = load_module("ce_install_exit2_probe", "install.py")
        caps = self.kernel.HOST_CAPABILITIES
        self.assertEqual("verified", install.exit2_capability(caps["claude"], which=lambda _: None))
        self.assertEqual("verified", install.exit2_capability(caps["grok"], which=lambda _: None))
        self.assertEqual("verified", install.exit2_capability(caps["grok"], which=lambda cli: "/usr/bin/" + cli))
        self.assertEqual("unknown", install.exit2_capability(caps["copilot"], which=lambda _: None))
        self.assertEqual("unsupported", install.exit2_capability(caps["cursor"], which=lambda cli: "/usr/bin/" + cli))
        document = {"kernel": {"capabilities": {
            host: {"processExit2Honored": caps[host].process_exit2_honored, "blockingGap": caps[host].blocking_gap, "exit2": state}
            for host, state in (("claude", "verified"), ("cursor", "unsupported"), ("copilot", "unknown"))
        }}}
        lines = install.format_blocking_fidelity_warnings(document)
        self.assertEqual(2, len(lines))
        self.assertTrue(lines[0].startswith("[info] host/copilot"))
        self.assertTrue(lines[1].startswith("[warning] host/cursor"))

    def test_codex_exit2_without_stderr_is_not_a_block(self):
        stdout = json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": "fixture-deny", }})
        self.assertFalse(effective_block("codex", 2, stdout, ""))
        self.assertFalse(effective_block("codex", 2, stdout, " \n"))
        self.assertTrue(effective_block("codex", 2, stdout, "fixture-deny"))
        self.assertTrue(effective_block("codex", 0, stdout, ""))

    def test_protocol_exit2_writes_a_stderr_reason(self):
        def deny_callback(_event, _host):
            print(json.dumps({"decision": "block", "reason": "fixture-deny"}))
            return 2

        for host in CONTRACT_HOSTS:
            with self.subTest(host=host):
                stdout = io.StringIO()
                stderr = io.StringIO()
                with redirect_stdout(stdout), redirect_stderr(stderr):
                    code = self.lifecycle.run_hook_protocol(
                        json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "true"}, }),
                        {"PreToolUse": deny_callback},
                        normalize=self.kernel.normalize_hook_input,
                        host_for_input=lambda _raw, selected=host: selected,
                        adapt_output=self.kernel.adapt_hook_output,
                    )
                self.assertEqual(2, code)
                self.assertTrue(stderr.getvalue().strip(), msg=host)
                if host == "claude":
                    payload = json.loads(stderr.getvalue())
                    self.assertEqual("fixture-deny", payload["reason"])
                    self.assertEqual("", stdout.getvalue().strip())
                else:
                    self.assertIn("fixture-deny", stderr.getvalue())
                    payload = json.loads(stdout.getvalue())
                    self.assertTrue(payload)

    def test_pretool_bad_stdin_fails_closed_and_other_events_allow(self):
        previous_host = os.environ.get("CHAOS_ENGINE_HOST")
        previous_event = os.environ.get("CHAOS_ENGINE_HOOK_EVENT")
        os.environ["CHAOS_ENGINE_HOST"] = "codex"
        try:
            for event, raw, needle in (("PreToolUse", "", "empty stdin"), ("PreToolUse", "{", "unparseable stdin"), ("BeforeTool", "[]", "unparseable stdin"), ):
                with self.subTest(event=event, raw=raw):
                    os.environ["CHAOS_ENGINE_HOOK_EVENT"] = event
                    stdout = io.StringIO()
                    stderr = io.StringIO()
                    with redirect_stdout(stdout), redirect_stderr(stderr):
                        code = self.lifecycle.run_hook_protocol(raw, {"PreToolUse": lambda _e, _h: 0})
                    self.assertIn(event, _PRETOOL_STDIN)
                    self.assertEqual(2, code)
                    self.assertIn(needle, stderr.getvalue())
                    self.assertEqual("block", json.loads(stdout.getvalue())["decision"])
            for event, raw in (("SessionStart", ""), ("PostToolUse", "{"), ("", "not-json")):
                with self.subTest(event=event or "unset", raw=raw):
                    if event:
                        os.environ["CHAOS_ENGINE_HOOK_EVENT"] = event
                    else:
                        os.environ.pop("CHAOS_ENGINE_HOOK_EVENT", None)
                    stdout = io.StringIO()
                    stderr = io.StringIO()
                    with redirect_stdout(stdout), redirect_stderr(stderr):
                        code = self.lifecycle.run_hook_protocol(raw, {})
                    self.assertEqual(0, code)
                    self.assertEqual({}, json.loads(stdout.getvalue()))
        finally:
            if previous_host is None:
                os.environ.pop("CHAOS_ENGINE_HOST", None)
            else:
                os.environ["CHAOS_ENGINE_HOST"] = previous_host
            if previous_event is None:
                os.environ.pop("CHAOS_ENGINE_HOOK_EVENT", None)
            else:
                os.environ["CHAOS_ENGINE_HOOK_EVENT"] = previous_event

    def test_pretool_protocol_error_fails_closed_on_codex(self):
        def boom(_event, _host):
            raise RuntimeError("boom")

        stdout = io.StringIO()
        stderr = io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = self.lifecycle.run_hook_protocol(json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash"}), {"PreToolUse": boom}, host_for_input=lambda _raw: "codex", adapt_output=self.kernel.adapt_hook_output, )
        self.assertEqual(2, code)
        self.assertTrue(stderr.getvalue().strip())
        specific = json.loads(stdout.getvalue())["hookSpecificOutput"]
        self.assertEqual("deny", specific["permissionDecision"])
        self.assertIn(self.lifecycle.HOOK_PROTOCOL_ERROR, specific["permissionDecisionReason"])

    def _launch(self, host: str, event: str, payload: str, cwd: str, *, find_guard: bool) -> subprocess.CompletedProcess[str]:
        env = os.environ.copy()
        env.pop("CHAOS_ENGINE_HOOK_PAYLOAD", None)
        env.pop("CE_HOOK_TRACE", None)
        # The repo overlay at .chaos-engine/hooks is not this edit. Point locate
        # at a tree whose only guard is the source harness/hooks copy.
        if find_guard:
            link_parent = Path(cwd) / "harness"
            link_parent.mkdir(parents=True, exist_ok=True)
            link = link_parent / "hooks"
            if not link.exists():
                link.symlink_to(hooks_root(ROOT), target_is_directory=True)
            env["CLAUDE_PROJECT_DIR"] = cwd
        else:
            env.pop("CLAUDE_PROJECT_DIR", None)
        return subprocess.run([sys.executable, str(hooks_root(ROOT) / "launch.py"), host, event], input=payload, capture_output=True, text=True, cwd=cwd, env=env, check=False, timeout=90, )

    def test_launch_missing_guard_deny_writes_stderr(self):
        launch = (hooks_root(ROOT) / "launch.py").read_text(encoding="utf-8")
        deny = launch.split("def deny(", 1)[1].split("\ndef ", 1)[0]
        self.assertIn("file=sys.stderr", deny)
        self.assertLess(deny.index("file=sys.stderr"), deny.index("SystemExit(2)"))
        with tempfile.TemporaryDirectory() as temporary:
            completed = self._launch("codex", "PreToolUse", "{}", temporary, find_guard=False)
        self.assertEqual(2, completed.returncode)
        self.assertTrue(completed.stderr.strip())
        self.assertEqual("block", json.loads(completed.stdout)["decision"])

    def test_launch_pretool_deny_blocks_every_contract_host(self):
        with tempfile.TemporaryDirectory() as temporary:
            payload = json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "git reset --hard"}, "cwd": temporary, "session_id": "exit2-contract", "tool_use_id": "call-exit2", })
            for host in CONTRACT_HOSTS:
                with self.subTest(host=host):
                    completed = self._launch(host, "PreToolUse", payload, temporary, find_guard=True)
                    self.assertEqual(2, completed.returncode, completed.stdout + completed.stderr)
                    self.assertTrue(completed.stderr.strip(), msg=host)
                    self.assertTrue(effective_block(host, completed.returncode, completed.stdout, completed.stderr), msg=f"stdout={completed.stdout!r} stderr={completed.stderr!r}", )
                    if host == "codex":
                        specific = _json_object(completed.stdout).get("hookSpecificOutput")
                        self.assertIsInstance(specific, dict)
                        self.assertEqual("deny", specific.get("permissionDecision"))
                    if host == "claude":
                        self.assertEqual("block", json.loads(completed.stderr)["decision"])

    def test_post_tool_use_warns_when_that_call_was_denied(self):
        with tempfile.TemporaryDirectory() as temporary:
            denied = self._launch(
                "codex",
                "PreToolUse",
                json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "git reset --hard"}, "cwd": temporary, "session_id": "deny-not-enforced", "tool_use_id": "call-denied", }),
                temporary,
                find_guard=True,
            )
            self.assertEqual(2, denied.returncode, denied.stdout + denied.stderr)
            followed = self._launch(
                "codex",
                "PostToolUse",
                json.dumps({"hook_event_name": "PostToolUse", "tool_name": "Bash", "tool_input": {"command": "true"}, "cwd": temporary, "session_id": "deny-not-enforced", "tool_use_id": "call-denied", }),
                temporary,
                find_guard=True,
            )
        self.assertEqual(0, followed.returncode, followed.stdout + followed.stderr)
        visible = followed.stderr + followed.stdout
        self.assertIn("deny not enforced", visible)
        self.assertNotEqual("deny", _json_object(followed.stdout).get("permissionDecision"))

if __name__ == "__main__":
    unittest.main()
