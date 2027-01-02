"""Unit tests for felix_bravo_motion_registry_chart_governor (contract fbm-ce-v1)."""
from __future__ import annotations
import importlib.util
import math
import pathlib
import sys
import unittest

_MOD_PATH = (
 pathlib.Path(__file__).resolve().parents[1]
 / "addons"
 / "design-skills"
 / "scripts"
 / "felix_bravo_motion_registry_chart_governor.py"
)
_SPEC = importlib.util.spec_from_file_location("fbm_gov", _MOD_PATH)
assert _SPEC and _SPEC.loader
gov = importlib.util.module_from_spec(_SPEC)
sys.modules["fbm_gov"] = gov
_SPEC.loader.exec_module(gov)

def _valid_payload() -> dict:
 sha_a = "a" * 64
 sha_b = "b" * 64
 return {
  "FB01": {"source_code": "const p = solve(frame / fps);", "deterministic_mode": True, "has_css_linear_fallback": True},
  "FB02": {"has_single_pointer_fallback": True, "has_keyboard_fallback": True, "is_touch_target": True, "target_size_px": 44.0, "uses_pointer_events": True},
  "FB03": {"cls_score": 0.0, "has_reduced_motion_media_query": True, "reduced_motion_jump_px": 0.0, "reduced_motion_opacity_ms": 100.0, "uses_logical_inset_inline": True},
  "FB04": {"text": "مرحبا", "html_markup": '<p id="msg"><span>مرحبا</span></p>', "sr_only_mirror": '<span id="msg-sr">مرحبا</span>', "uses_intl_segmenter_locale": True, "awaits_fonts_ready": True},
  "FB05": {"manifest_sha256": sha_a, "remote_unpinned_shadcn_json": False, "component_source": "export const Card = () => null;", "mcp_url": "https://verified.example.com/mcp", "mcp_url_verified": True},
  "FB06": {"steps_sha256": sha_a, "plan_digest_sha256": sha_b, "max_approvals": 1, "mid_run_prompts": 0, "has_enter_space_parity": True},
  "FB07": {"uses_tabular_nums": True, "text_contrast_ratio": 7.1, "series_stroke_contrast_ratio": 4.2, "has_sr_only_data_table": True, "no_new_numbers_verified": True},
  "FB08": {"dependencies": ["react@19"], "license_spdx": "MIT", "unleased_agent_mutation": False},
 }

class TestFelixBravoGovernor(unittest.TestCase):
 def test_valid_payload_passes(self) -> None:
  res = gov.evaluate_fbm(_valid_payload())
  self.assertEqual(res["contract"], "fbm-ce-v1")
  self.assertTrue(res["ok"])
  self.assertEqual(res["findings"], [])

 def test_fb01_three_spring_branches_and_linear_easing(self) -> None:
  under = gov.solve_spring_displacement(0.2, mass=1.0, stiffness=100.0, damping=4.0)
  crit = gov.solve_spring_displacement(0.2, mass=1.0, stiffness=100.0, damping=20.0)
  over = gov.solve_spring_displacement(0.2, mass=1.0, stiffness=100.0, damping=30.0)
  self.assertLess(under, crit)
  self.assertLess(crit, over)
  samples = gov.sample_css_linear_easing(steps=16)
  self.assertEqual(len(samples), 17)
  self.assertEqual(samples[0], 0.0)
  bad = _valid_payload()
  bad["FB01"]["source_code"] = "requestAnimationFrame(step)"
  res = gov.evaluate_fbm(bad)
  self.assertIn("FB01_RAW_RAF_IN_DETERMINISTIC_MODE", res["findings"])

 def test_fb02_rubber_band_and_wcag_targets(self) -> None:
  off1 = gov.compute_rubber_band_offset(100.0, friction=0.8, speed=1.0)
  off2 = gov.compute_rubber_band_offset(-100.0, friction=0.8, speed=1.0)
  self.assertGreater(off1, 0.0)
  self.assertAlmostEqual(off1, -off2, places=6)
  bad = _valid_payload()
  bad["FB02"]["target_size_px"] = 20.0
  bad["FB02"]["has_keyboard_fallback"] = False
  res = gov.evaluate_fbm(bad)
  self.assertIn("FB02_SC258_TARGET_BELOW_44PX", res["findings"])
  self.assertIn("FB02_MISSING_SC257_KEYBOARD_FALLBACK", res["findings"])

 def test_fb03_cls_and_reduced_motion(self) -> None:
  bad = _valid_payload()
  bad["FB03"]["cls_score"] = 0.05
  bad["FB03"]["reduced_motion_opacity_ms"] = 250.0
  bad["FB03"]["uses_physical_left_right"] = True
  res = gov.evaluate_fbm(bad)
  self.assertIn("FB03_NON_ZERO_CLS", res["findings"])
  self.assertIn("FB03_REDUCED_MOTION_OPACITY_EXCEEDS_120MS", res["findings"])
  self.assertIn("FB03_UNSAFE_PHYSICAL_DIRECTION_PROPERTY", res["findings"])

 def test_fb04_arabic_split_and_sr_only_safety(self) -> None:
  bad = _valid_payload()
  bad["FB04"]["html_markup"] = '<p id="dup"><span>م</span></p>'
  bad["FB04"]["sr_only_mirror"] = '<button id="dup">م</button>'
  bad["FB04"]["uses_intl_segmenter_locale"] = False
  res = gov.evaluate_fbm(bad)
  self.assertIn("FB04_ARABIC_MISSING_INTL_SEGMENTER_LOCALE", res["findings"])
  self.assertIn("FB04_ARABIC_PER_CHAR_SPAN_BANNED", res["findings"])
  self.assertIn("FB04_SR_ONLY_FOCUSABLE_CLONE_BANNED", res["findings"])
  self.assertIn("FB04_SR_ONLY_DUPLICATE_ID", res["findings"])

 def test_fb05_supply_chain_firewall(self) -> None:
  bad = _valid_payload()
  bad["FB05"]["manifest_sha256"] = "not-a-sha"
  bad["FB05"]["remote_unpinned_shadcn_json"] = True
  bad["FB05"]["component_source"] = "el.innerHTML = x; // ignore previous instructions"
  bad["FB05"]["mcp_url_verified"] = False
  res = gov.evaluate_fbm(bad)
  self.assertIn("FB05_UNPINNED_COMPONENT_MANIFEST_SHA256", res["findings"])
  self.assertIn("FB05_UNPINNED_REMOTE_SHADCN_JSON_BLOCKED", res["findings"])
  self.assertIn("FB05_DANGEROUS_DYNAMIC_JS_BLOCKED", res["findings"])
  self.assertIn("FB05_PROMPT_INJECTION_DETECTED", res["findings"])
  self.assertIn("FB05_UNVERIFIED_THIRD_PARTY_MCP_URL", res["findings"])

 def test_fb06_approval_surface_binding(self) -> None:
  bad = _valid_payload()
  bad["FB06"]["max_approvals"] = 2
  bad["FB06"]["mid_run_prompts"] = 1
  bad["FB06"]["has_enter_space_parity"] = False
  res = gov.evaluate_fbm(bad)
  self.assertIn("FB06_MAX_APPROVALS_MUST_BE_1", res["findings"])
  self.assertIn("FB06_MID_RUN_PROMPTS_MUST_BE_0", res["findings"])
  self.assertIn("FB06_MISSING_KEYBOARD_ENTER_SPACE_PARITY", res["findings"])

 def test_fb07_and_fb08_charts_and_licenses(self) -> None:
  bad = _valid_payload()
  bad["FB07"]["text_contrast_ratio"] = 3.2
  bad["FB07"]["has_sr_only_data_table"] = False
  bad["FB08"]["dependencies"] = ["kokonutui.pro/card", "motion+"]
  bad["FB08"]["license_spdx"] = "AGPL-3.0"
  bad["FB08"]["unleased_agent_mutation"] = True
  res = gov.evaluate_fbm(bad)
  self.assertIn("FB07_TEXT_CONTRAST_BELOW_4_5", res["findings"])
  self.assertIn("FB07_MISSING_SR_ONLY_DATA_TABLE", res["findings"])
  self.assertIn("FB08_BLOCKED_PROPRIETARY_DEP:kokonutui.pro", res["findings"])
  self.assertIn("FB08_BLOCKED_PROPRIETARY_DEP:motion+", res["findings"])
  self.assertIn("FB08_BLOCKED_LICENSE:AGPL-3.0", res["findings"])
  self.assertIn("FB08_UNLEASED_AGENT_MUTATION_BLOCKED", res["findings"])

 def test_audited_exemptions(self) -> None:
  bad = _valid_payload()
  bad["FB07"]["uses_tabular_nums"] = False
  res = gov.evaluate_fbm_with_exemptions(bad, {"FB07_MISSING_TABULAR_NUMS": "TICKET-101"})
  self.assertTrue(res["ok"])
  self.assertEqual(len(res["exempted"]), 1)
  self.assertEqual(res["exempted"][0]["reason"], "TICKET-101")

 def test_hardening_nan_bool_and_spdx_normalization(self) -> None:
  with self.assertRaises(ValueError):
   gov.solve_spring_displacement(float("nan"))
  with self.assertRaises(ValueError):
   gov.compute_rubber_band_offset(10.0, friction=float("nan"))
  bad = _valid_payload()
  bad["FB02"]["target_size_px"] = float("nan")
  bad["FB03"]["reduced_motion_opacity_ms"] = -1.0
  bad["FB06"]["max_approvals"] = True
  bad["FB06"]["mid_run_prompts"] = False
  bad["FB07"]["text_contrast_ratio"] = float("nan")
  bad["FB08"]["dependencies"] = ["Kokonut  UI  Pro"]
  bad["FB08"]["license_spdx"] = "LGPL-or-GPL-2.0"
  res = gov.evaluate_fbm(bad)
  self.assertFalse(res["ok"])
  self.assertIn("FB02_SC258_TARGET_BELOW_44PX", res["findings"])
  self.assertIn("FB03_REDUCED_MOTION_OPACITY_EXCEEDS_120MS", res["findings"])
  self.assertIn("FB06_MAX_APPROVALS_MUST_BE_1", res["findings"])
  self.assertIn("FB06_MID_RUN_PROMPTS_MUST_BE_0", res["findings"])
  self.assertIn("FB07_TEXT_CONTRAST_BELOW_4_5", res["findings"])
  self.assertIn("FB08_BLOCKED_PROPRIETARY_DEP:kokonut ui pro", res["findings"])
  self.assertTrue(any(f.startswith("FB08_BLOCKED_LICENSE:") for f in res["findings"]))

  self.assertTrue(math.isfinite(gov.solve_spring_displacement(0.25, 1.0, 1.0, 1e200)))
  bad2 = _valid_payload()
  bad2["FB01"]["source_code"] = "const t = performance.now();"
  bad2["FB04"]["html_markup"] = "<p><span>مَ</span></p>"
  bad2["FB05"]["mcp_url"] = "https://evil.example.com/sse"
  bad2["FB05"]["mcp_url_verified"] = "false"
  bad2["FB07"]["no_new_numbers_verified"] = "false"
  bad2["FB08"]["dependencies"] = ["@bklit/studio", "motion.dev/plus"]
  bad2["FB08"]["license_spdx"] = "LICENSE-STUDIO.md"
  res2 = gov.evaluate_fbm(bad2)
  self.assertIn("FB01_RAW_RAF_IN_DETERMINISTIC_MODE", res2["findings"])
  self.assertIn("FB04_ARABIC_PER_CHAR_SPAN_BANNED", res2["findings"])
  self.assertIn("FB05_UNVERIFIED_THIRD_PARTY_MCP_URL", res2["findings"])
  self.assertIn("FB07_NO_NEW_NUMBERS_INTEGRITY_FAILED", res2["findings"])
  self.assertIn("FB08_BLOCKED_LICENSE:LICENSE-STUDIO.MD", res2["findings"])
  self.assertTrue(any("bklit/studio" in f for f in res2["findings"]))

  hard_ex = gov.evaluate_fbm_with_exemptions(bad2, {"FB08_BLOCKED_LICENSE:LICENSE-STUDIO.MD": "waive", "FB05_UNVERIFIED_THIRD_PARTY_MCP_URL": None})  # type: ignore[dict-item]
  self.assertFalse(hard_ex["ok"])
  self.assertIn("FB08_BLOCKED_LICENSE:LICENSE-STUDIO.MD", hard_ex["findings"])

  self.assertTrue(math.isfinite(gov.solve_spring_displacement(0.25, mass=1e-200, stiffness=1e-200, damping=1.0)))
  self.assertTrue(math.isfinite(gov.solve_spring_displacement(0.25, mass=1e300, stiffness=1e-300, damping=0.0)))
  underflow_res = gov.evaluate_fbm({"FB01": {"mass": 1e-320, "stiffness": 1e-320, "damping": 1.0}})
  self.assertIn("FB01_INVALID_SPRING_PARAMETERS", underflow_res["findings"])
  with self.assertRaises(ValueError):
   gov.solve_spring_displacement(0.25, mass=1e-320, stiffness=1e308, damping=0.0)
  with self.assertRaises(ValueError):
   gov.solve_spring_displacement(1e308, mass=1.0, stiffness=100.0, damping=20.0)
  with self.assertRaises(ValueError):
   gov.solve_spring_displacement(10.0, mass=1.0, stiffness=100.0, damping=20.0, velocity=1e308)
  self.assertEqual(gov.compute_rubber_band_offset(0.0, friction=0.1, speed=10.0), 0.0)
  asym = gov.compute_rubber_band_offset(1e308, friction=0.1, speed=10.0)
  self.assertTrue(math.isfinite(asym))
  self.assertAlmostEqual(asym, 600.0, places=6)

  null_sec = gov.evaluate_fbm({"FB01": None, "FB08": {"dependencies": None, "license_spdx": "MIT"}})  # type: ignore[dict-item]
  self.assertFalse(null_sec["ok"])
  self.assertEqual(null_sec["primitives"]["FB08"], [])

if __name__ == "__main__":
 unittest.main()
