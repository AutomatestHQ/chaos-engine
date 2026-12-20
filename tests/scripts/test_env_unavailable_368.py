"""Issue 368: a missing executable is env-unavailable and does not count as a fix attempt."""

from __future__ import annotations

import importlib.util
import io
import json
import os
import shutil
import subprocess
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import hooks_root, runtime_root  # noqa: E402
GUARD_PATH = hooks_root(ROOT) / "guard.py"
REFLECTION_PATH = hooks_root(ROOT) / "reflection.py"
PRE_DONE_PATH = runtime_root(ROOT) / "pre_done_review.py"

def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

class EnvUnavailable368(unittest.TestCase):
    def setUp(self) -> None:
        self.ledger_root = Path("/tmp") / "ce-413-ledger" / self.id().replace(".", "_")
        shutil.rmtree(self.ledger_root, ignore_errors=True)
        self.ledger_root.mkdir(parents=True)
        os.environ["TMPDIR"] = str(self.ledger_root)
        self.guard = _load("guard_368", GUARD_PATH)
        self.reflection = _load("reflection_368", REFLECTION_PATH)
        self.guard.reflection = self.reflection
        self.session = "session-368"

    def _record(self, command: str, exit_code: int, stderr: str, observation: str, errno: int | None = None, ) -> str:
        response: dict = {"exit_code": exit_code, "stderr": stderr, "status": "failed"}
        if errno is not None:
            response["errno"] = errno
        event = {"hook_event_name": "PostToolUseFailure", "tool_name": "Bash", "session_id": self.session, "tool_use_id": observation, "tool_input": {"command": command}, "tool_response": response, }
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            self.guard._record_failed_result(event, "PostToolUseFailure", (command,), "Bash", self.session)
        return buffer.getvalue()

    def test_exit_127_fixture_is_unchecked_and_skips_counters(self) -> None:
        shell_missing = subprocess.run(  # nosec B603 - fixed missing command, no interpolation
            "definitely-missing-tool-368",
            shell=True,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(127, shell_missing.returncode)
        tool = self.reflection.classify_env_unavailable(exit_code=127, stderr=shell_missing.stderr, command="definitely-missing-tool-368", )
        self.assertEqual("definitely-missing-tool-368", tool)

        self._record("pytest tests/scripts/test_env_unavailable_368.py", 1, "AssertionError", "real-1")
        before = self.reflection.attempted_failure_count(self.session)
        self.assertEqual(1, before)
        stdout = self._record("ffmpeg -i clip.mp4", 127, "ffmpeg: command not found", "miss-1")
        self.assertEqual(before, self.reflection.attempted_failure_count(self.session))
        self.assertIsNone(self.reflection.pending_checkpoint(self.session))
        rows = [item for item in self.reflection.entries(self.session) if item.get("kind") == "task-failure"]
        missed = rows[-1]
        self.assertEqual("env-unavailable", missed["failureClass"])
        self.assertIs(False, missed["attempted"])
        self.assertIn("unchecked: ffmpeg", self.reflection.unchecked_report(self.session))
        self.assertNotIn("third-fix", stdout)
        self.assertNotIn("repeated-fingerprint", stdout)

    def test_exit_1_and_139_still_advance(self) -> None:
        self._record("pytest a.py", 1, "AssertionError: expected 1", "a1")
        self._record("pytest b.py", 139, "Segmentation fault", "a2")
        self._record("pytest c.py", 1, "failed", "a3")
        classes = [item.get("failureClass") for item in self.reflection.entries(self.session) if item.get("kind") == "task-failure"]
        self.assertNotIn("env-unavailable", classes)
        self.assertEqual(3, self.reflection.attempted_failure_count(self.session))
        checkpoint = self.reflection.pending_checkpoint(self.session)
        self.assertIsNotNone(checkpoint)
        self.assertIn(checkpoint["trigger"], {"third-fix", "repeated-fingerprint"})

    def test_enoent_and_short_message_are_env_unavailable(self) -> None:
        try:
            subprocess.run(  # nosec B603 - missing argv0 proves ENOENT
                ["definitely-missing-tool-368"],
                capture_output=True,
                check=False,
            )
        except FileNotFoundError as error:
            self.assertEqual(2, error.errno)
        self.assertEqual("yt-dlp", self.reflection.classify_env_unavailable(exit_code=None, stderr="", errno_name="ENOENT", command="yt-dlp --version"), )
        failure_class, tool = self.guard.classify_result_failure({"exitCode": None, "stderr": "sh: 1: ffmpeg: not found"}, ("ffmpeg -version",), )
        self.assertEqual("env-unavailable", failure_class)
        self.assertEqual("ffmpeg", tool)

    def test_three_missing_records_note_the_owner(self) -> None:
        notes = [self._record("ffmpeg -i in.mp4", 127, "ffmpeg: command not found", f"m{index}") for index in range(3)]
        self.assertIsNone(self.reflection.pending_checkpoint(self.session))
        self.assertEqual("", "".join(notes[:2]))
        payload = json.loads(notes[2])
        text = payload["additionalContext"]
        self.assertIn("owner", text.casefold())
        self.assertIn("ffmpeg", text)
        self.assertIn("unchecked: ffmpeg", text)
        self.assertIn("retry", text.casefold())

    def test_pre_done_lists_unchecked_and_does_not_call_it_pass(self) -> None:
        spec = importlib.util.spec_from_file_location("pre_done_368", PRE_DONE_PATH)
        pre_done = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(pre_done)
        status = pre_done.norm("unchecked: ffmpeg")
        self.assertNotIn(status, {"pass", "passed", "done"})
        self.assertIn("unchecked", status)
        report = "| ID | Status |\n| --- | --- |\n| V1 | unchecked: ffmpeg |\n"
        rows = pre_done.parse_table(report)
        self.assertEqual(1, len(rows))
        self.assertIn("unchecked: ffmpeg", rows[0]["status"])
        self.assertNotIn(rows[0]["status"], {"pass", "passed", "done"})

    def test_issue_791_enotconn_is_env_unavailable_and_stop_safe(self) -> None:
        import errno
        import io
        import sys
        import tempfile
        from unittest import mock

        lifecycle = _load("ce_lifecycle_791", hooks_root(ROOT) / "lifecycle.py")
        cont_gate = _load("ce_cont_791", hooks_root(ROOT) / "continuation_gate.py")

        # 1. ENOTCONN / Transport endpoint is not connected classifies as env-unavailable even with exit_code=1
        self.assertEqual(
            "stat",
            self.reflection.classify_env_unavailable(
                exit_code=1,
                stderr="stat: Transport endpoint is not connected",
                errno_name="ENOTCONN",
                command="stat AGENTS.md",
            ),
        )
        failure_class, tool = self.guard.classify_result_failure(
            {"exitCode": 1, "errno": errno.ENOTCONN, "stderr": "OSError: [Errno 107] Transport endpoint is not connected"},
            ("git status",),
        )
        self.assertEqual("env-unavailable", failure_class)
        self.assertEqual("git", tool)

        # 2. shares_git_directory handles ENOTCONN without raising OSError
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            (p / ".git").mkdir()
            with mock.patch.object(Path, "is_file", side_effect=OSError(errno.ENOTCONN, "Transport endpoint is not connected")):
                self.assertFalse(self.guard.shares_git_directory(p))

        # 3. lifecycle.run_hook_protocol maps ENOTCONN on Stop to exit 0 (not HOOK_PROTOCOL_ERROR / continue)
        def raise_enotconn(_event, _host):
            raise OSError(errno.ENOTCONN, "Transport endpoint is not connected")

        buf = io.StringIO()
        with mock.patch.object(sys, "stdout", buf):
            rc = lifecycle.run_hook_protocol(
                json.dumps({"hook_event_name": "Stop", "session_id": "s791"}),
                {"Stop": raise_enotconn},
                host_for_input=lambda _raw: "claude",
            )
        self.assertEqual(0, rc)
        self.assertEqual({}, json.loads(buf.getvalue().strip() or "{}"))

        buf_pre = io.StringIO()
        buf_err = io.StringIO()
        with mock.patch.object(sys, "stdout", buf_pre), mock.patch.object(sys, "stderr", buf_err):
            rc_pre = lifecycle.run_hook_protocol(
                json.dumps({"hook_event_name": "PreToolUse", "session_id": "s791", "tool_name": "Read"}),
                {"PreToolUse": raise_enotconn},
                host_for_input=lambda _raw: "claude",
            )
        self.assertEqual(2, rc_pre)
        self.assertIn("unavailable", (buf_pre.getvalue() + buf_err.getvalue()).casefold())

        # 4. continuation_gate halts cleanly on env_unavailable
        res = cont_gate.evaluate_continuation(
            ledger_active=True,
            open_items=[{"id": "1", "status": "in-progress"}],
            env_unavailable=True,
        )
        self.assertFalse(res["continue_loop"])
        self.assertEqual(0, res["exit_code"])
        self.assertEqual("blocked: env_unavailable", res["reason"])

        # 5. launch.py & launch.js Stop/SubagentStop on CWD_UNAVAILABLE exit 0 with {} (Finding #3)
        import subprocess

        launch_py = ROOT / "harness" / "hooks" / "launch.py"
        for host, ev in (
            ("claude", "Stop"),
            ("claude", "SubagentStop"),
            ("antigravity", "Stop"),
            ("copilot", "agentStop"),
            ("cursor", "stop"),
            ("gemini", "AfterAgent"),
        ):
            env = {**os.environ, "CHAOS_ENGINE_HOST": host, "CHAOS_ENGINE_HOOK_EVENT": ev}
            env.pop("CHAOS_ENGINE_HOOK_PAYLOAD", None)
            proc = subprocess.run(
                [sys.executable, "-c", f"import importlib.util; s=importlib.util.spec_from_file_location('l', {str(launch_py)!r}); m=importlib.util.module_from_spec(s); s.loader.exec_module(m); m.deny(m.CWD_UNAVAILABLE)"],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(0, proc.returncode, (host, ev, proc.stderr))
            self.assertEqual({}, json.loads(proc.stdout.strip() or "{}"))

if __name__ == "__main__":
    unittest.main()
