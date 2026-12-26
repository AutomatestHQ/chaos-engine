#!/usr/bin/env python3
"""Tests for issue #587: reject a small-context brief pasting a doc without trailing newline."""
from __future__ import annotations
import importlib.util
import sys
import unittest
from pathlib import Path
from tests.support.io_helpers import load_mod
ROOT = Path(__file__).resolve().parents[2]
_DISPATCH_PATH = ROOT / "harness/skills/local-agency/scripts/dispatch.py"
def _load_dispatch() -> importlib.util.ModuleType:
 mod = load_mod('ce_dispatch_587', _DISPATCH_PATH)
 return mod
class SmallContextBriefNewlineTests(unittest.TestCase):
 def test_pasted_doc_without_trailing_newline_is_rejected(self):
  dispatch = _load_dispatch()
  text = ("FILES docs/guide.md\n" "VERIFY python3 -m pytest -q tests/scripts/test_issue_587_brief_newline.py\n" "docs/guide.md\n" "```\n" "# guide```")
  result = dispatch.validate_small_context_brief(text, 65536, root=ROOT)
  self.assertFalse(result["ok"])
  self.assertIn("does not end with a newline", result["reason"])
 def test_pasted_doc_with_trailing_newline_is_ok(self):
  dispatch = _load_dispatch()
  text = ("FILES docs/guide.md\n" "VERIFY python3 -m pytest -q tests/scripts/test_issue_587_brief_newline.py\n" "docs/guide.md\n" "```\n" "# guide\n" "```")
  result = dispatch.validate_small_context_brief(text, 65536, root=ROOT)
  self.assertTrue(result["ok"], result.get("reason"))
 def test_brief_without_fence_is_ok(self):
  dispatch = _load_dispatch()
  text = ("FILES docs/guide.md\n" "VERIFY python3 -m pytest -q tests/scripts/test_issue_587_brief_newline.py\n")
  result = dispatch.validate_small_context_brief(text, 65536, root=ROOT)
  self.assertTrue(result["ok"], result.get("reason"))
if __name__ == "__main__":
 unittest.main()