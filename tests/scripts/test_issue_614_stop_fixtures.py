"""#614: Stop-close tests share one payment grammar module."""

from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent

def _fixtures():
    path = HERE / "stop_close_fixtures.py"
    spec = importlib.util.spec_from_file_location("stop_close_fixtures_614", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module

class Issue614StopFixturesTest(unittest.TestCase):
    def test_shared_grammar_and_importers(self) -> None:
        fixtures = _fixtures()
        self.assertTrue(fixtures.PAID_NOTE.startswith(fixtures.ENHANCEMENTS))
        self.assertIn(fixtures.AWAITING, fixtures.PAID_NOTE)
        self.assertTrue(fixtures.paid_disposition(f"{fixtures.AWAITING} session lesson draft"))
        self.assertFalse(fixtures.paid_disposition(fixtures.NOTHING_ACTIONABLE))
        for name in ("test_issue_593_one_stop_close.py", "test_issue_602_learning_session_tickets.py", ):
            text = (HERE / name).read_text(encoding="utf-8")
            self.assertIn("stop_close_fixtures", text)
