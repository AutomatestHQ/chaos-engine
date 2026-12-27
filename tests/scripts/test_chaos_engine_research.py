"""Dated ChaosEngine research/adoption matrix tests (#4797)."""
from __future__ import annotations
import sys as _s; from pathlib import Path as _P; _s.path.insert(0, str(_P(__file__).resolve().parents[2]))  # noqa: E402,E702
from tests.support import ROOT, _rt  # noqa: E402
import re
import unittest
import sys
if str(ROOT / "harness") not in sys.path:
    sys.path.insert(0, str(ROOT / "harness"))
from runtime.repo_layout import agent_plugins_root  # noqa: E402
MATRIX = ROOT / "docs/research.md"
class ChaosEngineResearchTest(unittest.TestCase):
    def test_deepseek_harness_adoption_is_pinned_selective_and_dated(self):
        content = _rt(MATRIX)
        self.assertIn("Accessed: 2026-08-15", content)
        self.assertIn("47f943859bef60e4160492346772ded9b24f765a", content)
        for adopted in ("capability ownership", "declarative composition", "orthogonal outcomes", "bounded asynchronous behavior", "quiescent teardown", ):
            self.assertIn(adopted, content.lower())
        for rejected in ("node runtime", "agent loop", "session log", "goals/todos", "everything is a plugin", ):
            self.assertIn(rejected, content.lower())
    def test_token_first_adoption_is_dated_and_rejects_auto_loaded_companions(self):
        content = _rt(MATRIX)
        lowered = content.lower()
        self.assertIn("Accessed: 2026-08-17", content)
        self.assertIn("context-economy", content)
        self.assertIn("script-first", content)
        self.assertIn("auto-load companion bodies every mutation", lowered)
        self.assertIn("rejected", lowered)
        self.assertNotIn("load on invoke", lowered)
        self.assertIn("sessionstart", lowered)
        self.assertIn("ultra", lowered)
    def test_top_ten_matrix_is_dated_primary_sourced_and_actionable(self):
        content = _rt(MATRIX)
        self.assertRegex(content, r"(?m)^Accessed: 20\d\d-\d\d-\d\d\.")
        rows = [line for line in content.splitlines() if re.match(r"^\| [1-9][0-9]? \|", line)]
        self.assertEqual(10, len(rows))
        for row in rows:
            self.assertRegex(row, r"https://")
            self.assertRegex(row, r"\| (Adopted|Retained|Rejected) \|")
            self.assertIn("`", row)
    def test_matrix_names_the_selected_and_rejected_complete_approaches(self):
        content = _rt(MATRIX)
        self.assertIn("Selected approach", content)
        self.assertIn("Marketplace-only alternative", content)
        self.assertIn("Private-runtime alternative", content)
        self.assertIn("latest-main", content)
if __name__ == "__main__":
    unittest.main()
