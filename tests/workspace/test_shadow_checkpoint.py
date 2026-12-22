"""Shadow checkpoint create/diff/restore and symlink reject (#1186)."""
from __future__ import annotations
import sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from scripts.workspace.shadow_checkpoint import ShadowError, create, restore

class ShadowTests(unittest.TestCase):
    def test_roundtrip_and_symlink_reject(self):
        with tempfile.TemporaryDirectory() as tmp:
            work, state = Path(tmp) / "w", Path(tmp) / "s"
            work.mkdir()
            (work / "a.txt").write_text("one", encoding="utf-8")
            sha = create(work, state, "first")
            (work / "a.txt").write_text("two", encoding="utf-8")
            restore(work, state, sha)
            self.assertEqual((work / "a.txt").read_text(encoding="utf-8"), "one")
            (work / "link").symlink_to(work / "a.txt")
            with self.assertRaises(ShadowError):
                create(work, state, "bad")
