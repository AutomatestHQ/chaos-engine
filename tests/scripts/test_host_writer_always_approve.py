"""OpenCode argv: shipped auto and pure flags."""
from __future__ import annotations
import unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import ensure_import_path, skills_root  # noqa: E402
ensure_import_path(ROOT)
from hooks._part_loader import load_module as _load_mod
CHOSEN = {"opencode_model": "local/example"}
class HostWriterLaunchTest(unittest.TestCase):
    def test_opencode_argv_auto_and_pure(self) -> None:
        dispatch = _load_mod("ce_dispatch_always_approve", skills_root(ROOT) / "local-agency" / "scripts" / "dispatch.py")
        auto = dispatch.opencode_argv(CHOSEN, prompt="do the task", auto=True, pure=True)
        off = dispatch.opencode_argv(CHOSEN, prompt="do the task", auto=False, pure=True)
        plain = dispatch.opencode_argv(CHOSEN, prompt="do the task", auto=False, pure=False)
        self.assertIn("--auto", auto)
        self.assertNotIn("--auto", off)
        self.assertIn("--pure", auto)
        self.assertIn("--pure", off)
        self.assertNotIn("--pure", plain)
        self.assertNotIn("--always-approve", auto)
        self.assertNotIn("--always-approve", off)
        self.assertNotIn("--always-approve", plain)
        self.assertIn("--auto", auto)
        self.assertNotIn("--auto", off)
if __name__ == "__main__":
    unittest.main()
