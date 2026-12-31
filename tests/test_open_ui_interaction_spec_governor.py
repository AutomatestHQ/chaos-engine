"""Unit tests for open_ui_interaction_spec_governor (#1466 OUI-CE-E1)."""

from __future__ import annotations

import math
import unittest
from tests.support import ROOT, load_path_mod

gov = load_path_mod(
 ROOT / "addons" / "design-skills" / "scripts" / "open_ui_interaction_spec_governor.py",
 "open_ui_interaction_spec_governor",
)
caliber = load_path_mod(
 ROOT / "addons" / "design-skills" / "scripts" / "caliber_v2_motion_and_component_governor.py",
 "caliber_v2_motion_and_component_governor",
)


class TestOpenUiInteractionSpecGovernor(unittest.TestCase):
 def test_split_license_and_recording_firewall(self) -> None:
  ok = gov.check_open_ui_spdx_and_firewall("21ar/open-ui", "MIT")
  self.assertTrue(ok["ok"])
  self.assertEqual(ok["status"], "ALLOW")

  rec = gov.check_open_ui_spdx_and_firewall(
   "21ar/open-ui", "MIT", bundles_third_party_recordings=True
  )
  self.assertIn("THIRD_PARTY_RECORDING_ASSET_BLOCKED", rec["violations"])

  logo = gov.check_open_ui_spdx_and_firewall(
   "21ar/open-ui", "MIT", bundles_third_party_logos=True
  )
  self.assertIn("THIRD_PARTY_TRADEMARK_LOGO_BLOCKED", logo["violations"])

  fence = gov.check_open_ui_spdx_and_firewall(
   "21ar/open-ui", "MIT", catalog_data_fence_present=False
  )
  self.assertIn("UNTRUSTED_CATALOG_PROMPT_FENCE_MISSING", fence["violations"])

  for bad_copied in (1, -1, True, 0.0):
   copied = gov.check_open_ui_spdx_and_firewall("21ar/open-ui", "MIT", copied_lines=bad_copied)  # type: ignore[arg-type]
   self.assertIn("COPIED_UPSTREAM_LINES_FORBIDDEN", copied["violations"])

  raw_main = gov.check_open_ui_spdx_and_firewall(
   "21ar/open-ui", "MIT", upstream_url="https://raw.githubusercontent.com/21ar/open-ui/main?v=1"
  )
  self.assertIn("UNPINNED_MUTABLE_BRANCH_INDEX_BLOCKED", raw_main["violations"])

 def test_mcp_pinning_cold_start_and_remote_lol_firewall(self) -> None:
  sha = "9cb21bd0893fb6e12565da8be80d875f61234567"
  ok = gov.check_open_ui_spdx_and_firewall(
   "khodossss/open-ui-mcp",
   "Apache-2.0",
   pinned_commit_sha40=sha,
   cold_start_index_bytes=32768,
   upstream_url=f"https://raw.githubusercontent.com/21ar/open-ui/{sha}/guides/index.json",
  )
  self.assertTrue(ok["ok"])

  for bad_url in (
   "https://raw.githubusercontent.com/21ar/open-ui/main/guides/index.json",
   "https://raw.githubusercontent.com/21ar/open-ui/main?v=1",
   "https://raw.githubusercontent.com/21ar/open-ui/dev/guides/index.json",
   "https://raw.githubusercontent.com/21ar/open-ui/0000000000000000000000000000000000000000/guides/index.json",
  ):
   unpinned = gov.check_open_ui_spdx_and_firewall(
    "khodossss/open-ui-mcp",
    "Apache-2.0",
    pinned_commit_sha40=sha,
    cold_start_index_bytes=1024,
    upstream_url=bad_url,
   )
   self.assertIn("UNPINNED_MUTABLE_BRANCH_INDEX_BLOCKED", unpinned["violations"], bad_url)

  huge = gov.check_open_ui_spdx_and_firewall(
   "khodossss/open-ui-mcp",
   "Apache-2.0",
   pinned_commit_sha40=sha,
   cold_start_index_bytes=21_000_000,
  )
  self.assertIn("COLD_START_INDEX_BUDGET_EXCEEDED", huge["violations"])

  lol = gov.check_open_ui_spdx_and_firewall("openui.lol", "MIT")
  self.assertIn("UNVERIFIED_REMOTE_MCP_LOGIN_BLOCKED", lol["violations"])
  sub_lol = gov.check_open_ui_spdx_and_firewall(
   "21ar/open-ui", "MIT", upstream_url="https://api.openui.lol/mcp"
  )
  self.assertIn("UNVERIFIED_REMOTE_MCP_LOGIN_BLOCKED", sub_lol["violations"])

 def test_denylist_blocks_ref_or_app_slug(self) -> None:
  res = gov.check_open_ui_spdx_and_firewall(
   "21ar/open-ui", "MIT", ref_code="1641945550", denylist=("1641945550",)
  )
  self.assertIn("DENYLISTED_REFERENCE_BLOCKED", res["violations"])

  by_app = gov.check_open_ui_spdx_and_firewall(
   "21ar/open-ui", "MIT", app_slug="duolingo", denylist=("Duolingo",)
  )
  self.assertIn("DENYLISTED_REFERENCE_BLOCKED", by_app["violations"])

  bare_str = gov.check_open_ui_spdx_and_firewall(
   "21ar/open-ui", "MIT", app_slug="duolingo", denylist="duolingo"
  )
  self.assertIn("DENYLISTED_REFERENCE_BLOCKED", bare_str["violations"])

 def test_reference_code_normalization_and_traversal_guard(self) -> None:
  c = gov.normalize_open_ui_reference_code("1641945550")
  self.assertEqual(c["kind"], "canonical_10d")
  self.assertEqual(c["normalized_id"], "1641945550")

  leg = gov.normalize_open_ui_reference_code("shots/415")
  self.assertEqual(leg["normalized_id"], "shots/0415")

  for bad in (
   "../etc/passwd",
   "https://openui.lol/1",
   "shots/0",
   "unknown/12",
   "",
   "/etc/hosts",
   "\u0661\u0662\u0663\u0664\u0665\u0666\u0667\u0668\u0669\u0660",
   "shots/\u0664\u0661\u0665",
  ):
   with self.assertRaises(ValueError, msg=bad):
    gov.normalize_open_ui_reference_code(bad)

 def test_validate_interaction_design_guide(self) -> None:
  base_spec = {
   "design_md_text": "Trigger: swipe. Anchored: header.",
   "trigger": "swipe",
   "anchored_elements": ["header.top-nav", "div.avatar-ring"],
   "settle_profile": {
    "duration_ms": 240.0,
    "exit_ratio": 0.75,
    "keyboard_or_high_freq_ms": 0.0,
   },
   "a11y_checklist": {
    "touch_target_px": 48,
    "keyboard_alternative": True,
    "reduced_motion_tested": True,
   },
  }
  self.assertTrue(gov.validate_interaction_design_guide(base_spec)["ok"])

  for bad_est in (-5, True, "abc", float("nan")):
   res = gov.validate_interaction_design_guide({**base_spec, "estimated_tokens": bad_est})
   self.assertIn("DESIGN_MD_TOKEN_CAP_EXCEEDED", res["violations"], repr(bad_est))

  bad_zero_ratio = gov.validate_interaction_design_guide(
   {**base_spec, "settle_profile": {"duration_ms": 0.0, "exit_ratio": 999.0, "keyboard_or_high_freq_ms": 0.0}}
  )
  self.assertIn("EXIT_RATIO_OUT_OF_RANGE", bad_zero_ratio["violations"])

  invalid = gov.validate_interaction_design_guide(
   {
    "estimated_tokens": 5200,
    "trigger": "telepathy",
    "anchored_elements": [],
    "settle_profile": {"duration_ms": 650.0, "exit_ratio": 1.1, "keyboard_or_high_freq_ms": 80.0},
    "a11y_checklist": {"touch_target_px": 24, "keyboard_alternative": False, "reduced_motion_tested": False},
   }
  )
  self.assertFalse(invalid["ok"])
  self.assertEqual(len(invalid["violations"]), 9)

 def test_four_phase_keyframe_strip_catches_frame0_blind_spot_and_drift(self) -> None:
  base_anchor = {"header": {"x": 0, "y": 0, "w": 390, "h": 56}}
  good_frames = [
   {"phase": "t0_idle", "t_ms": 0, "anchors": base_anchor, "active": {"x": 20, "y": 200}},
   {"phase": "t1_trigger_onset", "t_ms": 60, "anchors": base_anchor, "active": {"x": 45, "y": 200}},
   {"phase": "t2_mid_flight_peak", "t_ms": 160, "anchors": base_anchor, "active": {"x": 140, "y": 200}},
   {"phase": "t3_settled", "t_ms": 260, "anchors": base_anchor, "active": {"x": 132, "y": 200}},
  ]
  palette = [{"fg": "#F8FAFC", "bg": "#0F172A", "role": "text"}]
  ok = gov.audit_four_phase_keyframe_strip(good_frames, palette)
  self.assertTrue(ok["ok"])

  # Empty anchors, NaN coords, empty palette, and banned Caliber hexes all fail closed
  no_anchors = [{**f, "anchors": {}} for f in good_frames]
  self.assertIn("MISSING_ANCHOR_SAMPLE", gov.audit_four_phase_keyframe_strip(no_anchors, palette)["violations"])
  nan_active = [good_frames[0], good_frames[1], {**good_frames[2], "active": {"x": math.nan, "y": 200}}, good_frames[3]]
  self.assertIn("INVALID_ACTIVE_SAMPLE", gov.audit_four_phase_keyframe_strip(nan_active, palette)["violations"])
  missing_coord = [good_frames[0], {**good_frames[1], "anchors": {"header": {"x": 0, "y": 0}}}, good_frames[2], good_frames[3]]
  self.assertIn("INVALID_ANCHOR_SAMPLE", gov.audit_four_phase_keyframe_strip(missing_coord, palette)["violations"])
  self.assertIn("PALETTE_SAMPLES_REQUIRED", gov.audit_four_phase_keyframe_strip(good_frames, [])["violations"])
  self.assertIn("BANNED_LEGACY_HEX", gov.audit_four_phase_keyframe_strip(good_frames, [{"fg": "#00E5FF", "bg": "#0F172A", "role": "text"}])["violations"])
  early = gov.audit_four_phase_keyframe_strip([], palette)
  self.assertIn("active_motion_delta", early)
  self.assertIn("min_contrast_ratio", early)

  drifted_frames = [
   good_frames[0],
   {**good_frames[1], "anchors": {"header": {"x": 0, "y": 3.0, "w": 390, "h": 56}}},
   good_frames[2],
   good_frames[3],
  ]
  drifted = gov.audit_four_phase_keyframe_strip(drifted_frames, palette)
  self.assertIn("ANCHOR_DRIFT_EXCEEDED", drifted["violations"])

  dead_frames = [
   {"phase": p, "t_ms": idx * 100, "anchors": base_anchor, "active": {"x": 20, "y": 200}}
   for idx, p in enumerate(gov.FOUR_PHASES)
  ]
  bad = gov.audit_four_phase_keyframe_strip(
   dead_frames, [{"fg": "#" + "005596", "bg": "#0F172A", "role": "text"}]
  )
  self.assertIn("STATIC_PRE_INTERACTION_POSTER_BLIND_SPOT", bad["violations"])
  self.assertIn("LEGACY_FORBIDDEN_BLUE_HEX", bad["violations"])

 def test_wcag_contrast_math(self) -> None:
  self.assertGreater(gov.wcag_contrast_ratio("#F8FAFC", "#0F172A"), 15.0)
  self.assertLess(gov.wcag_contrast_ratio("#334155", "#1E293B"), 2.0)

 def test_compile_caliber_interaction_css(self) -> None:
  css = gov.compile_caliber_interaction_css("Caliber Sheet", enter_ms=200, exit_ratio=0.75)
  self.assertIn("--caliber-enter-ms: 200ms;", css)
  self.assertIn("--caliber-exit-ms: 150ms;", css)
  self.assertIn('[dir="rtl"] .caliber-sheet, .caliber-sheet[dir="rtl"] { transform-origin: 100% 50%; }', css)
  self.assertIn("@media (hover: hover)", css)
  self.assertIn("@media (prefers-reduced-motion: reduce)", css)
  self.assertIn("transition: none; animation: none; transform: none !important;", css)
  self.assertNotIn("transition: all", css)
  # Verify compiled CSS passes Caliber v2.1 motion CSS rules (hover, reduced-motion, no layout anim, RTL)
  cal_res = caliber.audit_caliber_v21_bundle(
   {"geometry": "caliber-v1", "motion_skills": list(caliber.MOTION_SKILL_NAMES), "design_md_tokens": 1000},
   css,
  )
  for code in ("REDUCED_MOTION", "HOVER_GUARD", "NO_LAYOUT_ANIM", "NO_SCALE_ZERO", "RTL_LOGICAL", "NO_EM_DASH_IN_UI"):
   self.assertNotIn(code, cal_res, cal_res)

  num_css = gov.compile_caliber_interaction_css("123-card", enter_ms=180, exit_ratio=0.75)
  self.assertIn(".c-123-card {", num_css)

  with self.assertRaises(ValueError):
   gov.compile_caliber_interaction_css("bad", enter_ms=True)  # type: ignore[arg-type]
  with self.assertRaises(ValueError):
   gov.compile_caliber_interaction_css("bad", origin_logical="left")


if __name__ == "__main__":
 unittest.main()
