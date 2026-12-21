"""Tests for role-scoped fileRegex write sandbox & IDE/git sink firewall (#1173)."""
from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "policy"))

from role_write_sandbox import BatchApprovalLease, validate_patch, validate_write  # noqa: E402


class RoleWriteSandboxTests(unittest.TestCase):
    def test_docs_writer_and_read_only_roles(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertTrue(validate_write("docs-writer", "docs/guide.md", root).allowed)
            self.assertTrue(validate_write("docs-writer", "README.md", root).allowed)
            bad = validate_write("docs-writer", "scripts/run.py", root)
            self.assertFalse(bad.allowed)
            self.assertEqual("REGEX_MISMATCH", bad.reason)
            ro = validate_write("reviewer", "docs/guide.md", root)
            self.assertFalse(ro.allowed)
            self.assertEqual("READ_ONLY_ROLE", ro.reason)

    def test_multifile_patch_sneaking_ide_or_git_sink_fails_closed(self) -> None:
        patch = (
            "diff --git a/docs/ok.md b/docs/ok.md\n"
            "--- a/docs/ok.md\n"
            "+++ b/docs/ok.md\n"
            "@@ -1 +1 @@\n-old\n+new\n"
            "diff --git a/.vscode/settings.json b/.vscode/settings.json\n"
            "--- a/.vscode/settings.json\n"
            "+++ b/.vscode/settings.json\n"
            "@@ -1 +1 @@\n-{}\n+{\"task.allowAutomaticTasks\":\"on\"}\n"
            "diff --git a/.git/config b/.git/config\n"
            "--- a/.git/config\n"
            "+++ b/.git/config\n"
            "@@ -1 +1 @@\n-a\n+b\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            res = validate_patch("coder", patch, Path(tmp))
            self.assertFalse(res.allowed)
            self.assertEqual("SINK_DENIED", res.reason)
            denied_paths = {item["path"] for item in res.denied}
            self.assertEqual({".vscode/settings.json", ".git/config"}, denied_paths)

    def test_symlink_and_traversal_escape_blocked_after_realpath(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            outside = Path(tmp) / "outside.md"
            (root / "docs").mkdir(parents=True)
            (root / ".vscode").mkdir()
            (root / ".vscode" / "settings.json").write_text("{}", encoding="utf-8")
            outside.write_text("secret", encoding="utf-8")
            (root / "docs" / "link_outside.md").symlink_to(outside)
            (root / "docs" / "link_sink.md").symlink_to(root / ".vscode" / "settings.json")

            esc = validate_write("docs-writer", "docs/link_outside.md", root)
            self.assertFalse(esc.allowed)
            self.assertEqual("OUTSIDE_REPO", esc.reason)

            sink_link = validate_write("coder", "docs/link_sink.md", root)
            self.assertFalse(sink_link.allowed)
            self.assertEqual("SINK_DENIED", sink_link.reason)

    def test_workspace_and_workflow_sinks_require_batch_lease(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertFalse(validate_write("coder", "proj.code-workspace", root).allowed)
            self.assertFalse(validate_write("coder", ".github/workflows/ci.yml", root).allowed)
            lease = BatchApprovalLease("lease-1", frozenset({".github/workflows/ci.yml"}))
            self.assertTrue(validate_write("coder", ".github/workflows/ci.yml", root, lease=lease).allowed)
            self.assertFalse(validate_write("coder", ".git/hooks/pre-commit", root, lease=lease).allowed)

    def test_live_guard_denies_ide_and_git_sink_writes(self) -> None:
        guard_path = ROOT / "harness" / "hooks" / "guard.py"
        spec = importlib.util.spec_from_file_location("ce_guard_sink", guard_path)
        self.assertIsNotNone(spec)
        self.assertIsNotNone(spec.loader)
        guard = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(guard)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            denied = guard.ide_git_sink_reason("Write", {"file_path": ".vscode/settings.json"}, root=root)
            self.assertEqual("IDE or git execution sink write denied", denied)
            patch = "+++ b/docs/ok.md\n+++ b/.git/config\n"
            self.assertEqual(
                "IDE or git execution sink write denied",
                guard.ide_git_sink_reason("Edit", {"patch": patch}, root=root),
            )
            self.assertEqual("", guard.ide_git_sink_reason("Write", {"file_path": "docs/ok.md"}, root=root))


if __name__ == "__main__":
    unittest.main()
