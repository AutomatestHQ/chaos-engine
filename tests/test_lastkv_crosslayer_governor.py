"""Unit tests for LastKV cross-layer donor KV-cache governor (LKV-CE-E1)."""
from __future__ import annotations

import importlib.util
import math
import pathlib
import sys
import unittest

_MOD_PATH = (
    pathlib.Path(__file__).resolve().parents[1]
    / "addons"
    / "lastkv-crosslayer-governance"
    / "scripts"
    / "lastkv_crosslayer_governor.py"
)
_SPEC = importlib.util.spec_from_file_location("lastkv_crosslayer_governor", _MOD_PATH)
assert _SPEC and _SPEC.loader
gov = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = gov
_SPEC.loader.exec_module(gov)


class TestLastKvCrossLayerGovernor(unittest.TestCase):
    def test_lse_merge_exact_associative_equivalence(self) -> None:
        logits_a = [1.2, -0.4, 2.5]
        vals_a = [[1.0, 2.0], [0.5, -1.0], [3.0, 0.2]]
        logits_b = [0.7, 1.9]
        vals_b = [[-2.0, 1.5], [0.8, 2.2]]

        def zone_attn(logits: list[float], vals: list[list[float]]) -> tuple[list[float], float]:
            m = max(logits)
            exps = [math.exp(x - m) for x in logits]
            z = sum(exps)
            out = [sum(exps[i] * vals[i][d] for i in range(len(logits))) / z for d in range(2)]
            return out, m + math.log(z)

        oa, la = zone_attn(logits_a, vals_a)
        ob, lb = zone_attn(logits_b, vals_b)
        ref_out, ref_lse = zone_attn(logits_a + logits_b, vals_a + vals_b)
        merged_out, merged_lse = gov.merge_lse_zones([(oa, la, 1.0), (ob, lb, 1.0)])
        self.assertAlmostEqual(merged_lse, ref_lse, places=9)
        for a, b in zip(merged_out, ref_out):
            self.assertAlmostEqual(a, b, places=9)

    def test_lse_merge_empty_far_donor_guard_zero_nan(self) -> None:
        out, lse = gov.merge_lse_zones([([1.5, -2.5], 2.0, 1.0), ([99.0, 99.0], -math.inf, 1.0)])
        self.assertEqual(out, [1.5, -2.5])
        self.assertAlmostEqual(lse, 2.0, places=9)
        empty_out, empty_lse = gov.merge_lse_zones([([0.0, 0.0], -math.inf, 1.0)])
        self.assertEqual(empty_out, [0.0, 0.0])
        self.assertEqual(empty_lse, -math.inf)
        with self.assertRaises(ValueError):
            gov.merge_lse_zones([([float("nan"), 1.0], 1.0, 1.0)])

    def test_anchor_augmented_zones_preserves_vt_under_3pct(self) -> None:
        plan = gov.plan_anchor_augmented_zones(
            total_tokens=262_144,
            chunk_size=1024,
            num_layers=10,
            donor_layers=1,
            sink_tokens=4,
            pointer_anchor_tokens=64,
        )
        self.assertTrue(plan["vt_anchor_budget_ok"])
        self.assertLess(plan["extra_vs_full_pct"], 0.1)
        self.assertGreater(plan["compression_ratio_anchor_3zone"], 9.5)
        with self.assertRaises(ValueError):
            gov.plan_anchor_augmented_zones(True, 1024, 10)  # type: ignore[arg-type]

    def test_concurrency_crossover_b1_guard_vs_b32_activation(self) -> None:
        b1 = gov.arbitrate_concurrency_crossover(1, 131_072, 81_920.0, 70_000.0, 20.0, 2.0)
        self.assertFalse(b1["activate_donor"])
        self.assertEqual(b1["reason"], "B1_LATENCY_REGRESSION_GUARD")

        b20 = gov.arbitrate_concurrency_crossover(20, 262_144, 81_920.0, 70_000.0, 20.0, 2.0, prefix_cached=True)
        self.assertTrue(b20["activate_donor"])
        self.assertEqual(b20["mode"], "DONOR_1L")

        cold = gov.arbitrate_concurrency_crossover(20, 262_144, 81_920.0, 70_000.0, 20.0, 2.0, prefix_cached=False)
        self.assertFalse(cold["activate_donor"])
        self.assertEqual(cold["mode"], "HOLD_COLD_PREFILL")

    def test_rog_4740_mib_rejects_oversized_35b_weights(self) -> None:
        rog = gov.arbitrate_concurrency_crossover(1, 32_768, 4_740.0, 20_480.0, 20.0, 2.0)
        self.assertEqual(rog["mode"], "REJECT")
        self.assertIn("WEIGHTS_EXCEED_VRAM", rog["flags"])

    def test_four_axis_provenance_and_supply_chain_firewall(self) -> None:
        ok = gov.audit_lastkv_provenance_and_supply_chain(
            "ZefanCai/LastKV-Qwen4-Preview", "apache-2.0", "apache-2.0", "apache-2.0"
        )
        self.assertTrue(ok["allowed"])

        h3 = gov.audit_lastkv_provenance_and_supply_chain(
            "ZefanCai/LastKV-H3", "mit", "minimax-h3-community-license-agreement", "proprietary"
        )
        self.assertFalse(h3["allowed"])
        self.assertIn("HF_TAG_LAUNDERING_OVER_RESTRICTED_BASE_WEIGHTS", h3["reasons"])

        dual_lref = gov.audit_lastkv_provenance_and_supply_chain(
            "demo/model", "mit", "MIT AND LicenseRef-Proprietary", "mit"
        )
        self.assertFalse(dual_lref["allowed"])

        nvs = gov.audit_lastkv_provenance_and_supply_chain(
            "ZefanCai/LastKV-NVS-Objaverse",
            "mit",
            "mit",
            "objaverse-mixed-nc-sa",
            perceptual_loss_spdx="imagenet-non-commercial-vgg19",
            vllm_monkey_patch=True,
            trust_remote_code=True,
        )
        self.assertFalse(nvs["allowed"])
        self.assertIn("NONCOMMERCIAL_DATASET_TAINT", nvs["reasons"])
        self.assertIn("NONCOMMERCIAL_PERCEPTUAL_LOSS_TAINT", nvs["reasons"])
        self.assertIn("SITE_PACKAGES_MONKEY_PATCH_FORBIDDEN", nvs["reasons"])
        self.assertIn("TRUST_REMOTE_CODE_RCE_FORBIDDEN", nvs["reasons"])

        gated = gov.audit_lastkv_provenance_and_supply_chain(
            "ZefanCai/LastKV-LLM-8B", "mit", "mit", "mit", http_status=401
        )
        self.assertFalse(gated["allowed"])
        self.assertIn("GATED_OR_PRIVATE_CHECKPOINT_HTTP_401", gated["reasons"])
        # R1 hardening: all 4 axes fail-closed + 3xx blocked + overflow/non-bool rejected
        self.assertFalse(gov.audit_lastkv_provenance_and_supply_chain("m", "AGPL-3.0-only", "mit", "mit")["allowed"])
        self.assertFalse(gov.audit_lastkv_provenance_and_supply_chain("m", "mit", "mit", "proprietary")["allowed"])
        self.assertFalse(gov.audit_lastkv_provenance_and_supply_chain("m", "mit", "mit", "mit", perceptual_loss_spdx="CC-BY-NC-4.0")["allowed"])
        self.assertFalse(gov.audit_lastkv_provenance_and_supply_chain("m", "mit", "mit", "mit", http_status=302)["allowed"])
        with self.assertRaises(ValueError):
            gov.merge_lse_zones([([1e308], 0.0, 2.0), ([-1e308], 0.0, 2.0)])
        with self.assertRaises(ValueError):
            gov.arbitrate_concurrency_crossover(1, 1024, 81920.0, 70000.0, 20.0, 2.0, prefix_cached="false")  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
