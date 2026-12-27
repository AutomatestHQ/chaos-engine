"""Test."""
from __future__ import annotations
from tests.support import ROOT
import unittest
class VersionBumpGateTest(unittest.TestCase):
    def test_requires_version_when_harness_changes(self) -> None:
        from scripts.ci.overlay_pre_push import ce_version_bump_failures
        hits = ce_version_bump_failures(ROOT, ["references/bot-entry.md"])
        self.assertTrue(hits)
        self.assertIn("ce-version-bump", hits[0])
    def test_pass_when_version_in_paths(self) -> None:
        from scripts.ci.overlay_pre_push import ce_version_bump_failures
        hits = ce_version_bump_failures(ROOT, ["references/bot-entry.md", "VERSION"], )
        self.assertEqual([], hits)
if __name__ == "__main__":
    unittest.main()
