"""#1132 5d uplift ratchet and skill card."""
import sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "harness"))
from runtime.skill_eval_5d import score_pair, skill_card, write_card

class SkillEval5dTests(unittest.TestCase):
    def test_decoy_required_and_negative_uplift_fails(self):
        base = {"security": 1, "accuracy": 1, "skill_execution": 1, "goal_accuracy": 1, "behavior_check": 1, "skill_efficiency": 1, "token_efficiency": 1, "hook_ran": True, "mcp_ran": True}
        with self.assertRaises(ValueError):
            score_pair([{**base, "expected_skill": "demo", "uplift_pct": 1}])
        bad = score_pair([{**base, "expected_skill": "demo", "uplift_pct": -1}, {**base, "expected_skill": None, "triggered": False, "uplift_pct": -1, "baseline_decoy": 0}])
        self.assertFalse(bad["ok"])
        good = score_pair([{**base, "expected_skill": "demo", "uplift_pct": 2}, {**base, "expected_skill": None, "triggered": False, "uplift_pct": 2, "baseline_decoy": 0.5}])
        self.assertTrue(good["ok"])
        with tempfile.TemporaryDirectory() as tmp:
            path = write_card(Path(tmp) / "skill-card.json", {"owner": "ce", "spdx_license": "MIT"})
            self.assertTrue(path.is_file())
            self.assertEqual("MIT", skill_card({"spdx_license": "MIT"})["spdx_license"])

if __name__ == "__main__":
    unittest.main()
