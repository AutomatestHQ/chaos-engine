# SPDX-License-Identifier: MIT
"""Unit tests for dory2_elastic_loop_governor (DRY-CE-E1)."""
from __future__ import annotations

import pathlib, sys, unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "addons" / "elastic-loop-governance" / "scripts"))
import dory2_elastic_loop_governor as gov  # noqa: E402


class TestDory2ElasticLoopGovernor(unittest.TestCase):
    def test_last_loop_kv_invariance_and_rog_vram_admission(self) -> None:
        k1 = gov.compute_dory2_memory_budget(weights_mib=2612.0, context_tokens=65536, loops=1, kv_mode="last_loop")
        k4 = gov.compute_dory2_memory_budget(weights_mib=2612.0, context_tokens=65536, loops=4, kv_mode="last_loop")
        self.assertEqual((k1.kv_mib, k4.fa_slots, k4.gdp_slots, k4.effective_depth, k4.admitted_shared_rog), (k4.kv_mib, 6, 23, 124, True))
        per4 = gov.compute_dory2_memory_budget(weights_mib=2612.0, context_tokens=65536, loops=4, kv_mode="per_loop")
        self.assertGreater(per4.kv_mib, k4.kv_mib * 2.4)
        self.assertFalse(gov.compute_dory2_memory_budget(weights_mib=7861.7, context_tokens=16384, loops=2).admitted_shared_rog)

    def test_reject_max_loops_override_below_4(self) -> None:
        with self.assertRaises(ValueError):
            gov.compute_dory2_memory_budget(weights_mib=2612.0, context_tokens=16384, loops=1, conditioning_max_loops=1)

    def test_loop_aware_quant_floors(self) -> None:
        good = {"loop_cond_up.weight": 8.5, "blk.19.attn_q.weight": 6.6, "blk.14.ssm_out.weight": 5.7, "blk.15.ffn.weight": 4.5}
        self.assertTrue(gov.audit_loop_quant_recipe(good, loops=4)["ok"])
        bad = {"loop_cond_up.weight": 4.5, "blk.19.attn_q.weight": 4.5, "blk.14.ssm_out.weight": 4.5, "blk.15.ffn.weight": 3.1}
        self.assertEqual(len(gov.audit_loop_quant_recipe(bad, loops=4)["violations"]), 4)

    def test_k2_crossover_k4_speculation_and_escalation(self) -> None:
        steps = {1: 10.0, 2: 14.6, 3: 19.2, 4: 23.8}
        k2 = gov.arbitrate_elastic_loop_and_draft(step_ms_by_k=steps, solve_prob_by_k={1: 0.203, 2: 0.324, 3: 0.352, 4: 0.352}, prompt_tokens=1024, base_output_tokens=4096)
        self.assertEqual((k2["loops"], k2["loop_draft"], k2["exit_code"]), (2, False, 75))
        k4 = gov.arbitrate_elastic_loop_and_draft(step_ms_by_k=steps, solve_prob_by_k={1: 0.10, 2: 0.16, 3: 0.24, 4: 0.42}, prompt_tokens=1024, base_output_tokens=4096)
        self.assertEqual((k4["loops"], k4["loop_draft"], k4["exit_code"]), (4, True, 0))
        self.assertEqual(gov.arbitrate_elastic_loop_and_draft(step_ms_by_k=steps, solve_prob_by_k={1: 0.5, 2: 0.6, 3: 0.65, 4: 0.66}, prompt_tokens=2048, base_output_tokens=2048, broad_world_knowledge_or_large_repo=True)["route"], "escalate_30b_plus")

    def test_oecp_prefix_isolation_and_jinja_bool_null_fix(self) -> None:
        keys = {gov.compute_loop_keyed_oecp_sha256(model_sha="a" * 40, probe_token_ids=(1, 12), loops=k, conditioning_max_loops=4, kv_mode=m) for k, m in ((2, "last_loop"), (4, "last_loop"), (4, "per_loop"))}
        self.assertEqual(len(keys), 3)
        fix = gov.sanitize_gguf_tool_call_xml("<parameter=enabled>True</parameter><parameter=note>None</parameter>")
        self.assertEqual((fix["remediated_count"], ">true<" in fix["sanitized"], ">null<" in fix["sanitized"]), (2, True, True))

    def test_depth_distillation_and_spdx_firewall(self) -> None:
        self.assertTrue(gov.verify_depth_distillation_and_spdx({1: 43.3, 2: 55.0, 3: 57.8, 4: 58.6}, model_spdx="OpenMDW-1.1")["ok"])
        bad = gov.verify_depth_distillation_and_spdx({1: 43.3, 2: 55.0, 3: 52.0, 4: 58.6}, model_spdx="GPL-3.0", datasets=["nvidia/nemotron-post-training-v3"], sibling_binary_isolated=False)
        self.assertEqual(len(bad["errors"]), 4)

    def test_hardening_nan_bool_and_zero_token_guards(self) -> None:
        with self.assertRaises(ValueError):
            gov.compute_dory2_memory_budget(weights_mib=float("nan"), context_tokens=1024, loops=2)
        with self.assertRaises(ValueError):
            gov.compute_dory2_memory_budget(weights_mib=2000.0, context_tokens=1024, loops=True)  # type: ignore[arg-type]
        nan_quant = gov.audit_loop_quant_recipe({"loop_cond.weight": float("nan")}, loops=2)
        self.assertFalse(nan_quant["ok"])
        with self.assertRaises(ValueError):
            gov.arbitrate_elastic_loop_and_draft(
                step_ms_by_k={1: 10.0, 2: 14.0, 3: 18.0, 4: 22.0},
                solve_prob_by_k={1: 0.2, 2: 0.3, 3: 0.4, 4: 0.5},
                prompt_tokens=0,
                base_output_tokens=0,
            )
        nan_distill = gov.verify_depth_distillation_and_spdx({1: 10.0, 2: float("nan"), 3: 30.0, 4: 40.0}, model_spdx="MIT")
        self.assertFalse(nan_distill["ok"])

        k2_no_draft = gov.arbitrate_elastic_loop_and_draft(
            step_ms_by_k={1: 10.0, 2: 16.0, 3: 24.0, 4: 32.0},
            solve_prob_by_k={1: 0.2, 2: 0.5, 3: 0.5, 4: 0.5},
            prompt_tokens=1024,
            base_output_tokens=4096,
        )
        self.assertEqual((k2_no_draft["loops"], k2_no_draft["loop_draft"]), (2, False))
        self.assertFalse(gov.audit_loop_quant_recipe({"LOOP_COND_UP.weight": 4.5, "BLK.19.ATTN_Q.weight": 4.5}, loops=4)["ok"])
        self.assertFalse(gov.verify_depth_distillation_and_spdx({1: 10, 2: 20, 3: 30, 4: 40}, model_spdx="MIT", datasets="nvidia/nemotron-post-training-v3")["ok"])  # type: ignore[arg-type]
        self.assertFalse(gov.verify_depth_distillation_and_spdx({1: 10, 2: 20, 3: 30, 4: 40}, model_spdx="MIT", datasets=["https://huggingface.co/datasets/nvidia/nemotron-post-training-v3"])["ok"])
        fix_nested = gov.sanitize_gguf_tool_call_xml("<parameter=flag> True </parameter><parameter=opts>{'a': True, 'b': None}</parameter>")
        self.assertEqual(fix_nested["remediated_count"], 2)
        self.assertIn('"b": null', fix_nested["sanitized"])
        with self.assertRaises(ValueError):
            gov.compute_loop_keyed_oecp_sha256(model_sha="", probe_token_ids=(), loops=1, conditioning_max_loops=4, kv_mode="last_loop")
        non_json = gov.sanitize_gguf_tool_call_xml("<parameter=x>{'s': {1, 2}}</parameter>")
        self.assertEqual((non_json["had_python_literals"], non_json["remediated_count"]), (False, 0))
        inf_gain = gov.verify_depth_distillation_and_spdx({1: -1e308, 2: 0.0, 3: 0.0, 4: 1e308}, model_spdx="MIT")
        self.assertFalse(inf_gain["ok"])
        self.assertIn("PALETTE_OR_NUMERIC_VIOLATION", inf_gain["errors"])
        self.assertEqual(inf_gain["k4_minus_k1_gain"], 0.0)


if __name__ == "__main__":
    unittest.main()
