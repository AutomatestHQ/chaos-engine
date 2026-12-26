"""#614: Stop-close tests share one payment grammar module."""
from __future__ import annotations
import unittest
from pathlib import Path
from tests.support.io_helpers import load_mod
HERE = Path(__file__).resolve().parent
def _fixtures():
    path = HERE / "stop_close_fixtures.py"
    module = load_mod('stop_close_fixtures_614', path, register=False)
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
