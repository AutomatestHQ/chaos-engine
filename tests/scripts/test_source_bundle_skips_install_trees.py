"""source_bundle skips install trees, including .chaos-engine."""
from __future__ import annotations
from tests.support import ROOT, _TD, load_mod, _wt
import unittest
from pathlib import Path
from runtime.repo_layout import ensure_import_path, evals_experiments_root  # noqa: E402
ensure_import_path(ROOT)
SCORE = evals_experiments_root(ROOT) / "harness-ab" / "score.py"
def _score():
    module = load_mod('harness_ab_score', SCORE, register=False)
    return module
class SourceBundleSkipTest(unittest.TestCase):
    def test_bundle_skips_install_trees_and_existing_strip_dirs(self):
        score = _score()
        with _TD() as temporary:
            project = Path(temporary)
            (project / ".chaos-engine").mkdir()
            (project / ".agents").mkdir()
            (project / ".memory").mkdir()
            (project / ".git").mkdir()
            _wt(project / ".chaos-engine" / "install.md", "chaos-engine-install-tree\n")
            _wt(project / ".agents" / "a.md", "agents-install-tree\n")
            _wt(project / ".memory" / "b.md", "memory-install-tree\n")
            _wt(project / ".git" / "note.md", "git-should-stay-skipped\n")
            _wt(project / "pom.xml", "<project>pom-marker</project>\n")
            bundle = score.source_bundle(project)
        self.assertIn("pom.xml", bundle)
        self.assertIn("pom-marker", bundle)
        self.assertNotIn("chaos-engine-install-tree", bundle)
        self.assertNotIn(str(Path(".chaos-engine") / "install.md"), bundle)
        self.assertNotIn("agents-install-tree", bundle)
        self.assertNotIn("memory-install-tree", bundle)
        self.assertNotIn(str(Path(".agents") / "a.md"), bundle)
        self.assertNotIn(str(Path(".memory") / "b.md"), bundle)
        self.assertNotIn("git-should-stay-skipped", bundle)
        self.assertNotIn(str(Path(".git") / "note.md"), bundle)
if __name__ == "__main__":
    unittest.main()
