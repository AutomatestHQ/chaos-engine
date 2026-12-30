# SPDX-License-Identifier: MIT
import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addons" / "design-skills" / "scripts"))
import agent_trace_eval_and_lifecycle_governor as g


class TestGov(unittest.TestCase):
    def test_fw(self):
        f = g.check_ovm_spdx_and_telemetry_firewall
        self.assertTrue(f("MIT", "ok"))
        self.assertRaises(ValueError, f, "AGPL-3.0", "ok")
        self.assertRaises(ValueError, f, "MIT", "sandbox", True)
        self.assertRaises(ValueError, f, "MIT", "workflows/")
        self.assertRaises(ValueError, f, "", "ok")
        self.assertRaises(ValueError, f, "SSPL-1.0", "ok")
        self.assertRaises(ValueError, f, "MIT", "overmind-core/overmind:frontend")
        self.assertRaises(ValueError, f, "MIT", "workflows\\train.py")
        self.assertRaises(ValueError, f, "MIT", "overmind/analytics/posthog")
        self.assertRaises(ValueError, f, "MIT", "foo / overbae / bar")
        self.assertRaises(ValueError, f, "MIT", "")

    def test_deliv(self):
        s0 = {"unit_kind": "run", "provenance": "user", "capability_id": "a-b"}
        s1 = {"unit_kind": "turn", "parent_id": "r", "provenance": "harness", "capability_id": "a-b", "kind": "delivery"}
        self.assertTrue(g.validate_grounded_delivery([s0, s1]))
        self.assertRaises(ValueError, g.validate_grounded_delivery, [s0, dict(s1, capability_id="Bad")])
        self.assertRaises(ValueError, g.validate_grounded_delivery, [s0, dict(s1, capability_id="a-b\n")])

    def test_part(self):
        f, r = g.verify_group_disjoint_partitions, [{"source_group_id": "g1", "partition": "train"}]
        self.assertTrue(f(r))
        self.assertRaises(ValueError, f, r + [{"conversation_id": "g1", "partition": "dev"}])
        self.assertRaises(ValueError, f, [{"source_group_id": "g1", "conversation_id": "c1", "partition": "train"}, {"source_group_id": "g2", "conversation_id": "c1", "partition": "held_out_final"}])
        self.assertRaises(ValueError, f, [{"source_group_id": "   ", "partition": "train"}])
        self.assertRaises(ValueError, f, [{"source_group_id": "g1", "partition": "train", "input_determines_label": True}])
        self.assertRaises(ValueError, f, r, held_out_final_reused_for_recipe_selection=True)

    def test_prob(self):
        self.assertAlmostEqual(g.score_calibrated_decision([0.5, 0.5], [2, 4])["entropy_bits"], 1.0)
        self.assertRaises(ValueError, g.score_calibrated_decision, [0.7, 0.7], [1, 2])
        self.assertRaises(ValueError, g.score_calibrated_decision, [float("nan"), 1.0], [1, 2])
        self.assertRaises(ValueError, g.score_calibrated_decision, [0.5, 0.5], [1, float("inf")])

    def test_life(self):
        f = g.validate_lifecycle_and_budget
        k = dict(active_switched=True, benchmark_passed=True, spent_credits=4, budget_credits=10, next_tool_cost_credits=5)
        self.assertTrue(f(g.LIFECYCLE[:7], **k))
        self.assertRaises(ValueError, f, ("prepared", "active"), **k)
        self.assertRaises(ValueError, f, g.LIFECYCLE[:7], **{**k, "next_tool_cost_credits": 7})
        self.assertRaises(ValueError, f, g.LIFECYCLE[:7], **{**k, "next_tool_cost_credits": -1})
        self.assertRaises(ValueError, f, g.LIFECYCLE[:7], **{**k, "active_switched": False, "benchmark_passed": False})


if __name__ == "__main__":
    unittest.main()
