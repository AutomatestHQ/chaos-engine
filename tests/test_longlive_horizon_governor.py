import importlib.util
import pathlib
import sys
import unittest

MOD_PATH = (
    pathlib.Path(__file__).resolve().parents[1]
    / "addons/longlive-horizon-governance/scripts/longlive_horizon_governor.py"
)
SPEC = importlib.util.spec_from_file_location("longlive_horizon_governor", MOD_PATH)
MOD = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
sys.modules[SPEC.name] = MOD
SPEC.loader.exec_module(MOD)


class TestLongLiveHorizonGovernor(unittest.TestCase):
    def test_spdx_allows_clean_apache_stack(self):
        res = MOD.evaluate_split_spdx("Apache-2.0", "Apache-2.0", "CC0-1.0", "a" * 40)
        self.assertTrue(res.allowed)
        self.assertEqual(res.reasons, ())

    def test_spdx_blocks_minimax_community_weights(self):
        res = MOD.evaluate_split_spdx("Apache-2.0", "minimax-h3-community-license-agreement", "CC0-1.0", "b" * 40)
        self.assertFalse(res.allowed)
        self.assertTrue(any("BLOCKED_WEIGHTS_SPDX" in r for r in res.reasons))

    def test_spdx_blocks_cc_by_4_and_bad_sha(self):
        res = MOD.evaluate_split_spdx("MIT", "MIT", "CC-BY-4.0", "main")
        self.assertFalse(res.allowed)
        self.assertIn("UNVERIFIED_COMMIT_SHA", res.reasons)
        self.assertTrue(any("BLOCKED_DATASET_SPDX" in r for r in res.reasons))

    def test_halo_shard_planner_within_budget(self):
        plan = MOD.plan_balanced_halo_shards(160, 4, halo_frames=2, clean_ratio=0.5)
        self.assertTrue(plan["within_budget"])
        self.assertEqual(plan["total_halo_frames"], 12)
        self.assertEqual(plan["shards"][0]["core_end"], 40)

    def test_halo_shard_planner_rejects_excess_halo(self):
        plan = MOD.plan_balanced_halo_shards(32, 4, halo_frames=4)
        self.assertFalse(plan["within_budget"])

    def test_checkpoint_auditor_catches_unsafe_flags(self):
        res = MOD.audit_checkpoint_and_config_parity(
            {"weights_only": False, "merge_lora": True, "lora_ckpt": "x.pt", "cast_quantized_buffers_to_dtype": True},
            {"TORCH_FORCE_NO_WEIGHTS_ONLY_LOAD": "1"},
            {"sink_size": 8, "local_attn_size": 32, "num_frame_per_block": 8},
            {"sink_size": 8},
        )
        self.assertFalse(res.allowed)
        self.assertGreaterEqual(len(res.reasons), 5)

    def test_checkpoint_auditor_passes_clean_copy(self):
        cfg = {"sink_size": 8, "local_attn_size": 32, "num_frame_per_block": 8}
        res = MOD.audit_checkpoint_and_config_parity(
            {"weights_only": True, "merge_lora": False, "lora_ckpt": ""},
            {},
            cfg,
            dict(cfg),
        )
        self.assertTrue(res.allowed)

    def test_hardening_missing_weights_only_and_nan_shard_bounds(self):
        cfg = {"sink_size": 8, "local_attn_size": 32, "num_frame_per_block": 8}
        missing = MOD.audit_checkpoint_and_config_parity({}, {"TORCH_FORCE_NO_WEIGHTS_ONLY_LOAD": "true"}, cfg, dict(cfg))
        self.assertFalse(missing.allowed)
        self.assertIn("UNSAFE_WEIGHTS_ONLY_FALSE", missing.reasons)
        self.assertIn("UNSAFE_ENV_FORCE_NO_WEIGHTS_ONLY", missing.reasons)
        with self.assertRaises(ValueError):
            MOD.plan_balanced_halo_shards(16, 4, 1, clean_ratio=float("nan"))
        with self.assertRaises(ValueError):
            MOD.plan_balanced_halo_shards(16, 4, 1, max_halo_cost_ratio=float("inf"))
        with self.assertRaises(ValueError):
            MOD.plan_balanced_halo_shards(2, 4, 0)
        for minimax_lic in (
            "minimax-h3-community-license-agreement",
            "MiniMax H3 Community License Agreement",
            "minimax_h3_community_license_agreement",
        ):
            non_comm = MOD.evaluate_split_spdx("MIT", minimax_lic, "CC0-1.0", "a" * 40, commercial_target=False)
            self.assertFalse(non_comm.allowed, msg=minimax_lic)
        clamped = MOD.plan_balanced_halo_shards(10, 2, halo_frames=20)
        self.assertEqual(clamped["total_halo_frames"], 10)
        mutated = MOD.audit_checkpoint_and_config_parity(
            {"weights_only": True, "merge_lora": "true", "lora_ckpt": "x.pt", "cast_quantized_buffers_to_dtype": 1},
            {"torch_force_no_weights_only_load": "y"},
            {**cfg, "kv_quant": True},
            {**cfg, "sink_size": None, "kv_quant": False},
        )
        self.assertFalse(mutated.allowed)
        self.assertIn("UNSAFE_ENV_FORCE_NO_WEIGHTS_ONLY", mutated.reasons)
        self.assertIn("DOUBLE_LORA_MERGE_AND_CKPT", mutated.reasons)
        self.assertIn("QUANTIZED_BUFFER_DTYPE_CORRUPTION", mutated.reasons)
        self.assertTrue(any(r.startswith("MUTATED_COPY_KEYS:") for r in mutated.reasons))
        self.assertTrue(any(r.startswith("MISSING_REQUIRED_KEYS:") for r in mutated.reasons))


if __name__ == "__main__":
    unittest.main()
