"""#1128 dirty overlay isolation and immutable base graph."""
import subprocess, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "harness"))
from runtime.dirty_graph_overlay import code_answer, overlay_dirty
class OverlayTests(unittest.TestCase):
    def test_dirty_shadow_leaves_base_db(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "wt"
            repo.mkdir()
            subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.email", "ce@example.test"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.name", "ce"], cwd=repo, check=True)
            (repo / "app.py").write_text("def old():\n    return 1\n", encoding="utf-8")
            subprocess.run(["git", "add", "app.py"], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-m", "base"], cwd=repo, check=True, capture_output=True)
            base = Path(tmp) / "base.db"
            base.write_bytes(b"base-graph")
            (repo / "app.py").write_text("def edited():\n    return 2\n", encoding="utf-8")
            base_head = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
            nested = repo / ".claude" / "worktrees" / "side"
            nested.parent.mkdir(parents=True)
            subprocess.run(["git", "-C", str(repo), "worktree", "add", "-b", "side", str(nested), base_head], check=True, capture_output=True)
            (nested / "branch_mod.py").write_text("def branched():\n    return 3\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(nested), "add", "branch_mod.py"], check=True)
            subprocess.run(["git", "-C", str(nested), "commit", "-m", "branch"], check=True, capture_output=True)
            (nested / "dirty_side.py").write_text("def side_dirty():\n    return 4\n", encoding="utf-8")
            report = overlay_dirty(nested, base, Path(tmp) / "overlay.db", indexed_sha=base_head)
            self.assertTrue(report["base_unchanged"])
            self.assertEqual(b"base-graph", base.read_bytes())
            self.assertIn("branched", report["shadowed"])
            self.assertIn("side_dirty", report["shadowed"])
            self.assertNotEqual(str(repo.resolve()), str(nested.resolve()))
            cold = code_answer(None, indexed=False)
            self.assertIn("rg", cold["fallback"])
            ok = code_answer({"completeness_signal": {"verified_scip_pct": 100}}, indexed=True)
            self.assertIn("completeness_signal", ok)
            with self.assertRaises(Exception):
                code_answer({"value": 1}, indexed=True)
if __name__ == "__main__":
    unittest.main()
