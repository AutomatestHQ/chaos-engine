"""One Stop receipt pays the Learning Session and the terminal reflection (#593)."""

from __future__ import annotations

import importlib.util
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from runtime.repo_layout import hooks_root  # noqa: E402

HOOK = hooks_root(ROOT) / "guard.py"

def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

_FIXTURES = _load("stop_close_fixtures_593", Path(__file__).with_name("stop_close_fixtures.py"))
PAID_NOTE = _FIXTURES.PAID_NOTE

class OneStopCloseTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self._previous = {key: os.environ.get(key) for key in ("TMPDIR", "TEMP", "TMP", "HOME", "XDG_STATE_HOME")}
        os.environ["TMPDIR"] = self._tmp.name
        os.environ["TEMP"] = self._tmp.name
        os.environ["TMP"] = self._tmp.name
        os.environ["HOME"] = self._tmp.name
        os.environ["XDG_STATE_HOME"] = str(Path(self._tmp.name) / "xdg")
        self.guard = _load("ce_guard_593", HOOK)
        self.sid = "issue-593"
        self.project = Path(self._tmp.name) / "project"
        self.project.mkdir()
        self.guard.reflection.record_session_start(self.sid, "2020-01-01T00:00:00+00:00")
        self.guard.reflection.record_activity(self.sid, "delivery-complete")

    def tearDown(self) -> None:
        for key, value in self._previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self._tmp.cleanup()

    def _event(self, **extra: object) -> dict:
        event = {"hook_event_name": "Stop", "cwd": str(self.project), "session_id": self.sid}
        event.update(extra)
        return event

    def test_both_unpaid_demands_one_combined_close(self) -> None:
        reason = self.guard._stop_block_reason(self._event(), self.sid)
        self.assertEqual(self.guard._ONE_CLOSE, reason)
        self.assertEqual(1, reason.count("\n## "))
        self.assertIn("Learning Session", reason)
        self.assertIn("Terminal reflection required", reason)

    def test_paid_once_second_stop_is_quiet(self) -> None:
        paid = self.guard._stop_block_reason(self._event(last_assistant_message=PAID_NOTE), self.sid)
        later = self.guard._stop_block_reason(self._event(last_assistant_message="remove the worktree"), self.sid)
        self.assertEqual("", paid)
        self.assertEqual("", later)
        self.assertIn("retrospective-close-paid", {item.get("activity") for item in self.guard.reflection.entries(self.sid) if item.get("kind") == "task-activity"}, )

    def test_learning_session_is_not_demanded_again_after_payment(self) -> None:
        """#591: a later owner turn does not owe the Learning Session again."""
        first = self.guard._stop_block_reason(self._event(), self.sid)
        retry = self.guard._stop_block_reason(self._event(stop_hook_active=True), self.sid)
        paid = self.guard._stop_block_reason(self._event(stop_hook_active=True, last_assistant_message=PAID_NOTE), self.sid)
        owner = self.guard._stop_block_reason(self._event(last_assistant_message="worktree removal continues"), self.sid)
        self.assertTrue(first.strip())
        self.assertEqual(first, retry)
        self.assertEqual("", paid)
        self.assertEqual("", owner)
        self.assertIsNone(self.guard.learning_session_reason(self.sid, self._event()))
        self.assertEqual("", self.guard._terminal_reflection_reason(self._event(), self.sid))
