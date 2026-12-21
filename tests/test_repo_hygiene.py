"""#1114 layer DAG fail-closed fixtures and live zero-violation check."""
import json, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "ci"))
from module_layers import layer_failures

class RepoHygieneLayerTests(unittest.TestCase):
    def test_live_repo_has_zero_layer_violations(self):
        self.assertEqual([], layer_failures(ROOT))

    def test_unlisted_and_upward_fixtures_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "harness" / "runtime").mkdir(parents=True)
            (root / "harness" / "manifests").mkdir(parents=True)
            (root / "harness" / "runtime" / "low.py").write_text("from runtime.high import VALUE\n", encoding="utf-8")
            (root / "harness" / "runtime" / "high.py").write_text("VALUE = 1\n", encoding="utf-8")
            (root / "harness" / "runtime" / "orphan.py").write_text("X = 1\n", encoding="utf-8")
            (root / "harness" / "manifests" / "module-layers.json").write_text(json.dumps({
                "layers": {"harness/runtime/low.py": 1, "harness/runtime/high.py": 3},
                "departures": [],
            }), encoding="utf-8")
            bad = layer_failures(root)
            self.assertTrue(any(item.startswith("UNLISTED_MODULE_LAYER:") for item in bad))
            self.assertTrue(any(item.startswith("UPWARD_LAYER:") for item in bad))

if __name__ == "__main__":
    unittest.main()
