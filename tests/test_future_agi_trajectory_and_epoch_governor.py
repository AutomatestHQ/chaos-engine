import unittest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addons" / "design-skills" / "scripts"))
import future_agi_trajectory_and_epoch_governor as mod


class TestFutureAgiTrajectoryAndEpochGovernor(unittest.TestCase):
    def test_atql_direct_eventual_and_loop(self):
        spans = [
            mod.TrajectorySpan("s1", "AGENT", "OK"),
            mod.TrajectorySpan("s2", "TOOL", "ERROR"),
            mod.TrajectorySpan("s3", "TOOL", "ERROR"),
            mod.TrajectorySpan("s4", "TOOL", "OK"),
            mod.TrajectorySpan("s5", "LLM", "OK"),
        ]
        ok, ids = mod.match_atql(spans, "AGENT -> TOOL(ERROR){>=2} >> LLM")
        self.assertTrue(ok)
        self.assertEqual(ids, ["s1", "s2", "s3", "s5"])
        ok2, _ = mod.match_atql(spans, "AGENT -> TOOL(ERROR){>=3} >> LLM")
        self.assertFalse(ok2)
        long_spans = [mod.TrajectorySpan(f"t{i}", "TOOL", "ERROR") for i in range(40)]
        ok_deep, _ = mod.match_atql(long_spans, "TOOL(ERROR){>=1} >> TOOL(ERROR){>=1} >> TOOL(ERROR){>=1} >> LLM")
        self.assertFalse(ok_deep)

    def test_merkle_prefix_cache_bust_detection(self):
        base = ["sys", "tool_defs", "turn1", "turn2"]
        cand_hit = ["sys", "tool_defs", "turn1", "turn2_new"]
        res = mod.analyze_merkle_prefix_cache(base, cand_hit, "CE-EPOCH-a1b2c3d4")
        self.assertEqual(res["shared_prefix_turns"], 3)
        self.assertEqual(res["cache_hit_ratio"], 0.75)
        self.assertEqual(res["first_bust_turn_index"], 3)
        self.assertTrue(res["busted"])
        with self.assertRaises(ValueError):
            mod.analyze_merkle_prefix_cache(base, cand_hit, "CE-EPOCH-a1b2c3d4\n")

    def test_release_proof_honest_unknown_cost_and_siblings(self):
        spans_unknown = [
            mod.TrajectorySpan("a", "TOOL", "OK", parallel_group_id="g1", signature="sigA", cost_usd=None, cost_kind="unknown"),
            mod.TrajectorySpan("b", "TOOL", "OK", parallel_group_id="g1", signature="sigB", cost_usd=0.01, cost_kind="known"),
        ]
        res = mod.evaluate_release_proof_v1([True] * 10, spans_unknown)
        self.assertTrue(res["approved"])
        self.assertEqual(res["cost_kind"], "unknown")
        self.assertIsNone(res["total_cost_usd"])

        spans_bad_sib = [
            mod.TrajectorySpan("a", "TOOL", "OK", parallel_group_id="g1", signature=""),
        ]
        res_bad = mod.evaluate_release_proof_v1([True] * 10, spans_bad_sib)
        self.assertFalse(res_bad["approved"])
        self.assertIn("g1:a:missing_signature", res_bad["reasons"])
        with self.assertRaises(ValueError):
            mod.evaluate_release_proof_v1([True] * 10, [mod.TrajectorySpan("x", "LLM", "OK", cost_usd=-0.01, cost_kind="known")])
        with self.assertRaises(ValueError):
            mod.evaluate_release_proof_v1([False] * 10, spans_unknown, min_pass_rate=float("nan"))
        with self.assertRaises(ValueError):
            mod.evaluate_release_proof_v1([True] * 10, spans_unknown, min_trials=float("nan"))
        with self.assertRaises(ValueError):
            mod.evaluate_release_proof_v1([True] * 10, [mod.TrajectorySpan("x", "LLM", "OK", cost_usd=True, cost_kind="known")])
        res_upper = mod.evaluate_release_proof_v1([True] * 10, [mod.TrajectorySpan("x", "LLM", "OK", cost_usd=0.0, cost_kind="other")])
        self.assertEqual(res_upper["cost_kind"], "unknown")
        self.assertIsNone(res_upper["total_cost_usd"])

    def test_license_ee_and_telemetry_governor(self):
        ok, v = mod.enforce_license_ee_and_telemetry_governor(
            ["src/core.py"],
            env={"FUTURE_AGI_TELEMETRY_DISABLED": "true", "AGENT_LEARNING_TELEMETRY": "off"},
            bind_host="127.0.0.1",
        )
        self.assertTrue(ok)
        self.assertEqual(v, [])

        ok_bad, v_bad = mod.enforce_license_ee_and_telemetry_governor(
            ["packages/ee/secret.py", "vendor/LICENSE-EE", "vendor/LICENSE_EE"],
            env={},
            bind_host="0.0.0.0",
        )
        self.assertFalse(ok_bad)
        self.assertTrue(any("license_ee_path_rejected:packages/ee/secret.py" == x for x in v_bad))
        self.assertTrue(any("license_ee_path_rejected:vendor/LICENSE-EE" == x for x in v_bad))
        self.assertTrue(any("license_ee_path_rejected:vendor/LICENSE_EE" == x for x in v_bad))
        self.assertTrue(any("non_loopback_bind_rejected" in x for x in v_bad))
        self.assertTrue(any("FUTURE_AGI_TELEMETRY_DISABLED" in x for x in v_bad))


if __name__ == "__main__":
    unittest.main()
