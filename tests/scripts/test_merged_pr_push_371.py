"""Issue 371: git push to a merged or closed pull request is denied by the guard."""

from __future__ import annotations

import importlib.util
import io
import os
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import hooks_root  # noqa: E402
GUARD_PATH = hooks_root(ROOT) / "guard.py"

def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

class MergedPrPush371(unittest.TestCase):
    def setUp(self) -> None:
        self.guard = _load("guard_371", GUARD_PATH)

    def _reason(self, command: str, state):
        def lookup(branch: str):
            self.branch = branch
            if isinstance(state, BaseException):
                raise state
            return state

        return self.guard.merged_pr_push_reason((command,), lookup=lookup, head_branch="feature", )

    def test_merged_and_closed_deny_with_new_pr_instruction(self) -> None:
        for state in ("MERGED", "CLOSED"):
            reason = self._reason("git push origin feature", state)
            self.assertIn(state, reason)
            self.assertIn("feature", reason)
            self.assertIn("default branch", reason.casefold())
            self.assertIn("new pull request", reason.casefold())

    def test_open_and_missing_pr_allow_the_push(self) -> None:
        self.assertEqual("", self._reason("git push origin feature", "OPEN"))
        self.assertEqual("", self._reason("git push origin feature", None))
        self.assertEqual("", self._reason("git push", None))

    def test_gh_outage_allows_and_warns_with_the_branch(self) -> None:
        buffer = io.StringIO()
        with redirect_stderr(buffer):
            reason = self._reason("git push -u origin feature", "unavailable")
        self.assertEqual("", reason)
        warning = buffer.getvalue()
        self.assertIn("feature", warning)
        self.assertIn("WARNING", warning)
        buffer = io.StringIO()
        with redirect_stderr(buffer):
            reason = self._reason("git push origin feature", OSError("network down"))
        self.assertEqual("", reason)
        self.assertIn("feature", buffer.getvalue())

    def test_printing_merged_is_not_a_check(self) -> None:
        self.assertEqual("", self._reason("echo MERGED", "MERGED"))
        self.assertEqual("", self._reason("printf MERGED", "CLOSED"))

    def test_guard_itself_denies_merged_push(self) -> None:
        # The merged-push decision is the contract. A suite worker can leave
        # the live checkout's generated docs drifted; that is a different check.
        previous = Path.cwd()
        with tempfile.TemporaryDirectory(prefix="ce-merged-push-") as raw:
            os.chdir(raw)
            try:
                self.guard.read_pull_request_state.inject = lambda branch: "MERGED"
                self.guard._push_head_branch.inject = lambda: "feature"
                _receipt, _mutation, reason = self.guard._command_guard_state(
                    {"hook_event_name": "PreToolUse", "cwd": raw, "session_id": "s371"},
                    "PreToolUse",
                    ("git push origin feature",),
                    "Bash",
                    {"command": "git push origin feature"},
                    "",
                    "",
                    "s371",
                )
                self.assertIn("MERGED", reason)
                self.assertIn("default branch", reason.casefold())
                self.guard.read_pull_request_state.inject = lambda branch: "OPEN"
                _receipt, _mutation, open_reason = self.guard._command_guard_state(
                    {"hook_event_name": "PreToolUse", "cwd": raw, "session_id": "s371"},
                    "PreToolUse",
                    ("git push origin feature",),
                    "Bash",
                    {"command": "git push origin feature"},
                    "",
                    "",
                    "s371",
                )
                self.assertNotIn("MERGED", open_reason)
                self.assertNotIn("CLOSED", open_reason)
            finally:
                os.chdir(previous)

if __name__ == "__main__":
    unittest.main()
