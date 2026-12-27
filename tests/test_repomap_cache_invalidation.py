"""#1169 RepoMap JSON/SQLite cache: st_mtime + sha256 + git HEAD invalidation, no pickle."""
import sys as _s; from pathlib import Path as _P; _s.path.insert(0, str(_P(__file__).resolve().parents[1]))  # noqa: E402,E702
from tests.support import _TD, _wt  # noqa: E402
import os, sys, tempfile, unittest
from pathlib import Path
from unittest import mock
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "harness"))
from runtime import repomap
class RepoMapCacheTests(unittest.TestCase):
    def test_invalidation(self):
        with _TD() as t:
            r = Path(t); f = r / "a.py"
            _wt(f, "def alpha():\n  pass\n")
            st = f.stat()
            self.assertEqual(repomap.collect_tags(r)["a.py"]["defs"], ["alpha"])
            _wt(f, "def bravo():\n  pass\n")
            os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns))
            self.assertEqual(repomap.collect_tags(r)["a.py"]["defs"], ["bravo"])
            with mock.patch.object(repomap, "_tags", side_effect=AssertionError("reparsed")):
                self.assertEqual(repomap.collect_tags(r)["a.py"]["defs"], ["bravo"])
            calls = []
            orig = repomap._tags
            with mock.patch.object(repomap, "_git_head", return_value="deadbeef"), mock.patch.object(repomap, "_tags", side_effect=lambda p: calls.append(p) or orig(p)):
                repomap.collect_tags(r)
            self.assertEqual(len(calls), 1)
            self.assertFalse(list(r.rglob("*.pkl")) or list(r.rglob("*.pickle")))
    def test_git_head(self):
        with _TD() as t:
            g = Path(t) / ".git"; (g / "refs/heads").mkdir(parents=True)
            (g / "HEAD").write_text("ref: refs/heads/main\n"); (g / "refs/heads/main").write_text("abc123\n")
            self.assertEqual(repomap._git_head(Path(t)), "abc123")
            self.assertEqual(repomap._git_head(Path(t) / "none"), "")
if __name__ == "__main__":
    unittest.main()
