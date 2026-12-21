"""Delivery phase gates + opt-in research-before-mutation (#5583)."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess  # nosec B404 - fixed interpreter and hook.
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import hooks_root, references_root  # noqa: E402
DOC = references_root(ROOT) / "work-github-playbook.md"

def load_module(name: str, relative: str):
    if relative.startswith("hooks/"):
        path = hooks_root(ROOT) / relative.removeprefix("hooks/")
    else:
        path = ROOT / relative
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module

class DeliveryPhaseGatesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reflection = load_module("ce_reflection_gates", "hooks/reflection.py")

    def test_documentation_maps_phases_and_enforcement_env(self):
        text = DOC.read_text(encoding="utf-8")
        self.assertIn("Research receipt", text)
        self.assertIn("CHAOS_ENGINE_ENFORCE_RESEARCH_RECEIPT", text)
        self.assertIn("research-preflight", text)

    def test_research_preflight_marker_round_trip(self):
        with tempfile.TemporaryDirectory() as temporary:
            with unittest.mock.patch.dict(os.environ, {"TMPDIR": temporary, "TEMP": temporary}):
                session = "research-gate-session"
                self.assertFalse(self.reflection.has_research_preflight(session))
                self.assertTrue(self.reflection.record_research_preflight(session))
                self.assertTrue(self.reflection.has_research_preflight(session))

    def test_guard_denies_mutation_until_preflight_when_enforced(self):
        # Load guard after reflection helpers exist
        guard = load_module("ce_guard_gates", "hooks/guard.py")
        with tempfile.TemporaryDirectory() as temporary:
            env = {**os.environ, "TMPDIR": temporary, "TEMP": temporary, "CHAOS_ENGINE_ENFORCE_RESEARCH_RECEIPT": "1", "CHAOS_ENGINE_HOST": "claude", }
            event = {"hook_event_name": "PreToolUse", "session_id": "enforce-research", "tool_name": "Bash", "tool_input": {"command": "echo changed > out.txt"}, }
            with unittest.mock.patch.dict(os.environ, env, clear=False):
                code = guard._run_event(event, "claude")
                self.assertEqual(2, code)
                self.reflection.record_research_preflight("enforce-research")
                # After preflight, catastrophic/other rules may still apply; echo redirect
                # is a mutation but should pass research gate. Capture stdout.
                import io
                from contextlib import redirect_stdout

                buf = io.StringIO()
                with redirect_stdout(buf):
                    code2 = guard._run_event(event, "claude")
                # May still deny for session/worktree reasons; ensure reason is NOT research
                if code2 == 2:
                    payload = json.loads(buf.getvalue().strip().splitlines()[-1])
                    self.assertNotIn("Research receipt required", payload.get("reason", ""))

    def test_receipt_accepts_an_http_route_and_rejects_a_machine_path(self):
        safe = self.reflection._safe_text
        self.assertEqual("POST /upload/policies returned 201", safe("proof", "POST /upload/policies returned 201"), )
        self.assertEqual("user: the owner", safe("proof", "user: the owner"))
        with self.assertRaises(ValueError):
            safe("proof", "wrote /home/ada/notes")
        with self.assertRaises(ValueError):
            safe("proof", r"wrote C:\Users\ada\notes")
        with self.assertRaises(ValueError):
            safe("proof", "token: s3cret-value")

    def test_hook_copies_match_the_source_controllers(self):
        root_resolved = ROOT.resolve()
        for name in ("reflection.py", "guard.py"):
            source = (hooks_root(ROOT) / name).read_bytes()
            for copy in (ROOT / "plugins/chaos-engine/hooks" / name, ROOT / ".chaos-engine/hooks" / name, ):
                if not copy.is_file() or not copy.resolve().is_relative_to(root_resolved):
                    continue
                self.assertEqual(source, copy.read_bytes(), str(copy))

    def test_pure_receipt_is_not_blocked_by_proof_words(self):
        hook = hooks_root(ROOT) / "guard.py"
        controller = hooks_root(ROOT) / "reflection.py"
        session = "receipt-route"
        with tempfile.TemporaryDirectory() as temporary:
            environment = {**os.environ, "TMPDIR": temporary, "TEMP": temporary, "CHAOS_ENGINE_STORE_REFRESH": "0", }
            failure = {"hook_event_name": "PostToolUse", "cwd": temporary, "tool_name": "Bash", "tool_input": {"command": "python3 -m unittest focused"}, "tool_response": {"status": "failed", "exit_code": 1}, "session_id": session, }

            def run(event: dict) -> subprocess.CompletedProcess[str]:
                return subprocess.run(  # nosec B603 - fixed interpreter and hook.
                    [sys.executable, str(hook)],
                    input=json.dumps(event),
                    capture_output=True,
                    text=True,
                    check=False,
                    env=environment,
                )

            for _ in range(3):
                run(failure)
            receipt = (
                f"{sys.executable} {controller} receipt --session-id {session} "
                "--assumption 'The route was a filesystem path.' "
                "--alternative 'Keep the route in the proof.' "
                "--change 'Allow the receipt command.' "
                "--proof 'POST /upload/policies returned 201 and token: s3cret-value' "
                "--outcome 'The receipt command is allowed.'"
            )
            allowed = run({"hook_event_name": "PreToolUse", "cwd": temporary, "tool_name": "Bash", "tool_input": {"command": receipt}, "session_id": session, })
            self.assertEqual(0, allowed.returncode, allowed.stdout + allowed.stderr)
            self.assertNotIn("operation boundary", (allowed.stdout + allowed.stderr).casefold())
            self.assertNotIn("Reflection required", allowed.stdout)
            joined = run({"hook_event_name": "PreToolUse", "cwd": temporary, "tool_name": "Bash", "tool_input": {"command": receipt + "; git commit -m fix"}, "session_id": session, })
            self.assertNotEqual(0, joined.returncode, joined.stdout + joined.stderr)
            refused = joined.stdout + joined.stderr
            folded = refused.casefold()
            self.assertTrue("Reflection required" in refused or "operation boundary" in folded or "architect escalation active" in folded, refused, )

    def test_reflection_receipt_cwd_and_quoted_cd(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("ce_guard_cwd", hooks_root(ROOT) / "guard.py")
        guard = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(guard)
        spec2 = importlib.util.spec_from_file_location("ce_arch_cwd", ROOT / "harness/runtime/architect_intake.py")
        arch = importlib.util.module_from_spec(spec2)
        spec2.loader.exec_module(arch)
        self.assertEqual("receipt", guard.reflection_recovery("python3 hooks/reflection.py receipt --session-id s1", cwd=hooks_root(ROOT).parent))
        self.assertIsNotNone(arch._REFLECTION_RECEIPT.match('cd "my repo" && python3 -u -B hooks/reflection.py receipt --session-id s1'))

if __name__ == "__main__":
    unittest.main()
