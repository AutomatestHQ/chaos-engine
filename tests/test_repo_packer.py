"""Repo packer tier degradation and symlink skip (#1191)."""
from __future__ import annotations
import sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "harness"))
from runtime.repo_packer import pack

class PackerTests(unittest.TestCase):
    def test_tiers_and_symlink_skip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.py").write_text("def foo():\n    return 1\n" + ("x" * 400), encoding="utf-8")
            (root / "link.py").symlink_to(root / "a.py")
            full = pack(root, 10_000)
            self.assertEqual(full["tier"], "full")
            self.assertTrue(all("link.py" not in item for item in full["items"]))
            tiny = pack(root, 1)
            self.assertEqual(tiny["tier"], "tree_only")
            git = root / ".git"
            git.mkdir()
            (git / "config").write_text("[core]\n", encoding="utf-8")
            packed = pack(root, 10_000)
            self.assertTrue(all(".git/" not in item and item != ".git/config" for item in packed["items"]))
