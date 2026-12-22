"""#1170 banned_legacy_patterns hard-fail and adversarial_legacy_mention tag."""
import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "harness"))
from runtime.skill_eval_5d import LEGACY_TAG, run_paired_eval, score_pair
BASE = {"security": 1, "accuracy": 1, "skill_execution": 1, "goal_accuracy": 1, "behavior_check": 1, "skill_efficiency": 1, "token_efficiency": 1, "uplift_pct": 1}
BANNED = (r"import\s+legacy_sdk\b", r"model-v1\b")
class LegacyTrapTests(unittest.TestCase):
    def cases(self, code):
        return [{**BASE, "expected_skill": "s", "tags": [LEGACY_TAG], "generated_code": code}, {**BASE, "expected_skill": None, "triggered": False}]
    def test_clean_code_passes(self):
        r = score_pair(self.cases("import modern_sdk"), BANNED)
        self.assertTrue(r["ok"]); self.assertEqual(r["correctness"], 1.0)
        self.assertEqual(r["adversarial_legacy"], {"cases": 1, "tripped": 0})
    def test_banned_import_forces_zero(self):
        r = score_pair(self.cases("import legacy_sdk\nclient = legacy_sdk.Client('model-v1')"), BANNED)
        self.assertFalse(r["ok"]); self.assertEqual(r["correctness"], 0.0)
        self.assertEqual((r["legacy_violations"], r["adversarial_legacy"]["tripped"]), ([0], 1))
        self.assertTrue(score_pair(self.cases("import legacy_sdk"))["ok"])
    def test_run_paired_eval_code_fn(self):
        r = run_paired_eval(self.cases(""), baseline_fn=lambda c: 0.5, treatment_fn=lambda c: 0.6, code_fn=lambda c: "use model-v1", banned_legacy_patterns=BANNED)
        self.assertEqual((r["ok"], r["legacy_violations"]), (False, [0, 1]))
if __name__ == "__main__":
    unittest.main()
