"""Arabic harakat split detection (#1194)."""
from __future__ import annotations
import sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "design_qc_pkg"))
import arabic_harakat_lint as lint

class HarakatTests(unittest.TestCase):
    def test_split_and_clean(self):
        self.assertTrue(lint.lint_text("ب</span>َ"))
        self.assertFalse(lint.lint_text("بَ"))
