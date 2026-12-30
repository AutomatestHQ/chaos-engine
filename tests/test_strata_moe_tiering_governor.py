"""Unit tests for strata_moe_tiering_governor."""
import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addons/design-skills/scripts"))
from strata_moe_tiering_governor import evaluate_strata_plan, normalize_effort

class TestStrataGovernor(unittest.TestCase):
  def test_rog_swift_qwen4_ok(self) -> None:
    p = evaluate_strata_plan(
      model_id="ukisai/Swift-Qwen4-35B-A3B", license_id="Apache-2.0",
      vram_mib=4367, host_ram_gib=22.87, resident_budget_gib=11.0,
      nvme_ple_gb=21.76, reasoning_effort="medium", kld_mean=0.02,
    )
    self.assertTrue(p.ok)
    self.assertEqual(p.reasoning_effort, "high")
    self.assertFalse(p.preserve_thinking)
    self.assertTrue(p.arena_mmap_readonly)

  def test_firewall_blocks_non_permissive_and_basalt(self) -> None:
    p = evaluate_strata_plan(
      model_id="mistralai/NemoChonk-Nano-95B-A7B-Preview",
      license_id="Mistral-5-Ecosystem", is_basalt=True,
      vram_mib=4200, host_ram_gib=22.87, resident_budget_gib=11.0,
    )
    self.assertIn("blocked_model_firewall", p.reasons)
    self.assertIn("blocked_license_spdx", p.reasons)

  def test_hazards_and_vram_ram_gates(self) -> None:
    p = evaluate_strata_plan(
      model_id="Qwen/Qwen4-35B-A3B", license_id="Apache-2.0",
      vram_mib=5470, host_ram_gib=22.87, resident_budget_gib=20.0,
      speculative_draft=False, kv_q4_0_with_draft=True,
      arena_mmap_writable=True, preserve_thinking=True,
      kld_mean=0.08, high_conf_flip_rate=0.01,
    )
    self.assertFalse(p.ok)
    for tag in (
      "vram_cap_exceeded", "earlyoom_headroom_low",
      "speculative_draft_required", "hazard_12265_kv_q4_0_draft",
      "hazard_4044_mmap_writable", "hazard_804_preserve_thinking",
      "golden36_quality_fail",
    ):
      self.assertIn(tag, p.reasons)
    self.assertEqual(normalize_effort("MEDIUM"), "high")
    b = evaluate_strata_plan(model_id="Qwen/Qwen4-35B-A3B", license_id="Apache-2.0", vram_mib=True, host_ram_gib=22.87, resident_budget_gib=-1.0, nvme_ple_gb=-5.0, kld_mean=float("nan"))
    self.assertFalse(b.ok)
    self.assertTrue({"vram_cap_exceeded", "earlyoom_headroom_low", "nvme_ple_invalid", "golden36_quality_fail"} <= set(b.reasons))

if __name__ == "__main__":
  unittest.main()
