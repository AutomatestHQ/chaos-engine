"""Issue 586: VERSION bump fails only when a harness path omits VERSION."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

_FAILURE = ("ce-version-bump: harness paths changed without VERSION; " "bump VERSION or add <!-- chaos-engine:no-version-bump --> / label ce-no-version-bump")

class VersionPathRuleTest(unittest.TestCase):
    def test_empty_list_passes(self) -> None:
        from scripts.ci.overlay_pre_push import ce_version_bump_failures

        self.assertEqual([], ce_version_bump_failures(ROOT, []))

    def test_version_in_list_passes(self) -> None:
        from scripts.ci.overlay_pre_push import ce_version_bump_failures

        self.assertEqual([], ce_version_bump_failures(ROOT, ["runtime/ce_ui.py", "VERSION"]))

    def test_waiver_file_passes(self) -> None:
        from scripts.ci.overlay_pre_push import ce_version_bump_failures

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            state = root / ".chaos-engine-state"
            state.mkdir()
            (state / "no-version-bump").write_text("", encoding="utf-8")
            self.assertEqual([], ce_version_bump_failures(root, ["references/bot-entry.md"]))

    def test_harness_path_without_version_fails(self) -> None:
        from scripts.ci.overlay_pre_push import ce_version_bump_failures

        hits = ce_version_bump_failures(ROOT, ["references/bot-entry.md"])
        self.assertEqual([_FAILURE], hits)

    def test_tests_and_docs_only_pass(self) -> None:
        from scripts.ci.overlay_pre_push import ce_version_bump_failures

        hits = ce_version_bump_failures(ROOT, ["tests/scripts/test_issue_586_version_paths.py", "docs/guides/overview.md", "tests", "docs"], )
        self.assertEqual([], hits)

    def test_mixed_docs_and_harness_fails(self) -> None:
        from scripts.ci.overlay_pre_push import ce_version_bump_failures

        hits = ce_version_bump_failures(ROOT, ["docs/guides/overview.md", "scripts/ci/overlay_pre_push.py"])
        self.assertEqual([_FAILURE], hits)

if __name__ == "__main__":
    unittest.main()
