# SPDX-License-Identifier: MIT
"""Unit tests for pbr_visual_realism_governor."""
from __future__ import annotations
import importlib.util, unittest
from pathlib import Path

_MOD_PATH = Path(__file__).resolve().parents[1] / "addons/design-skills/scripts/pbr_visual_realism_governor.py"
_SPEC = importlib.util.spec_from_file_location("pbr_visual_realism_governor", _MOD_PATH)
assert _SPEC and _SPEC.loader
gov = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(gov)

class TestPbrVisualRealismGovernor(unittest.TestCase):
 def test_twelve_primitives_exact(self) -> None:
  self.assertEqual(len(gov.PBR_PRIMITIVES), 12)
  self.assertIn("aces_and_agx_tone_mapping", gov.PBR_PRIMITIVES)

 def test_rejects_vague_realism_prompt(self) -> None:
  for p in ("Please make it realistic", "make  it  realistic", "make it\nrealistic", "make it\u200brealistic", "make i\u200bt realistic", "make it\u00adrealistic", "make it photo-realistic", "make it photo realistic", "ultra-realistic scene", "hyper-realistic graphics", "ultra\u2013realistic"):
   with self.assertRaisesRegex(ValueError, "VAGUE_REALISM_PROMPT_REJECTED"):
    gov.compile_pbr_realism_manifest({"prompt": p})
  with self.assertRaisesRegex(ValueError, "INVALID_PRIMITIVES"):
   gov.compile_pbr_realism_manifest({"primitives": "normal_mapping"})
  with self.assertRaisesRegex(ValueError, "INVALID_PRIMITIVES"):
   gov.reject_vague_realism_prompt("make it realistic", ["normal_mapping", 123])
  with self.assertRaisesRegex(ValueError, "UNKNOWN_PBR_PRIMITIVES"):
   gov.compile_pbr_realism_manifest({"primitives": ["bogus"]})
  gov.reject_vague_realism_prompt("make it realistic", ["normal_mapping"])
  with self.assertRaisesRegex(ValueError, "VAGUE_REALISM_PROMPT_REJECTED"):
   gov.reject_vague_realism_prompt("make it realistic", None)

 def test_accepts_concrete_primitives_and_mobile_fallbacks(self) -> None:
  out = gov.compile_pbr_realism_manifest({
   "prompt": "make it realistic using explicit PBR",
   "primitives": ["normal_mapping", "roughness_mapping", "volumetric_fog", "ambient_occlusion", "normal_mapping"],
   "target_profile": "Mobile_GLES32",
   "perceptual_roughness": 0.01,
   "channel_colorspaces": {"normal": "NoColorSpace", "roughnessMap": "NoColorSpace", "baseColor": "SRGBColorSpace"},
   "planar_reflections": 1,
   "tone_mapper": "AgX",
  })
  self.assertEqual(len(out), 15)
  self.assertTrue(out["mobile_gi_fallback"])
  self.assertEqual(out["target_profile"], "mobile_gles32")
  self.assertEqual(out["primitives"], ["ambient_occlusion", "normal_mapping", "roughness_mapping", "volumetric_fog"])
  self.assertEqual(out["perceptual_roughness"], 0.045)
  self.assertAlmostEqual(out["alpha"], 0.002025, places=6)
  self.assertEqual(out["fog_mode"], "analytical_height_exp_fog")
  self.assertEqual(out["ao_mode"], "baked_voxel_ao_4corner")
  self.assertEqual(out["planar_res_scale"], 0.5)
  self.assertEqual(out["agx_ev_range"], [-12.47393, 4.026069])
  nfkc_mob = gov.compile_pbr_realism_manifest({"target_profile": "\uff47odot_mobile", "perceptual_roughness": 0.01, "planar_reflections": 0})
  self.assertTrue(nfkc_mob["mobile_gi_fallback"])
  self.assertEqual(nfkc_mob["perceptual_roughness"], 0.045)
  self.assertEqual(nfkc_mob["planar_res_scale"], 1.0)
  self.assertIsNone(gov.compile_pbr_realism_manifest({"tone_mapper": "Khronos_PBR_Neutral"})["agx_ev_range"])
  self.assertIsNone(gov.compile_pbr_realism_manifest({"tone_mapper": "ACES_Filmic"})["agx_ev_range"])
  desk = gov.compile_pbr_realism_manifest({"planar_reflections": 3, "bloom_pulse_hz": 3.0, "perceptual_roughness": -0.0})
  self.assertFalse(desk["mobile_gi_fallback"])
  self.assertEqual(desk["planar_reflections"], 3)
  self.assertEqual(str(desk["perceptual_roughness"]), "0.0")

 def test_colorspace_guard_rejects_srgb_normal(self) -> None:
  for bad in ({"normal": "SRGBColorSpace"}, {"Normal": "SRGBColorSpace"}, {"\uff4e\uff4f\uff52\uff4d\uff41\uff4c": "SRGBColorSpace"}, {"normalMap": "SRGBColorSpace"}, {"roughnessMap": "SRGBColorSpace"}, {"aoMap": "SRGBColorSpace"}, {"metalnessMap": "SRGBColorSpace"}, {"baseColor": "NoColorSpace"}, {"emissiveMap": "NoColorSpace"}, {"albedo": "NoColorSpace"}):
   with self.assertRaisesRegex(ValueError, "INVALID_COLORSPACE:"):
    gov.compile_pbr_realism_manifest({"channel_colorspaces": bad})
  for dup in ({"normal": "NoColorSpace", "Normal": "NoColorSpace"}, {" normal ": "NoColorSpace", "normal": "NoColorSpace"}, {"normal": "NoColorSpace", "normalMap": "NoColorSpace"}):
   with self.assertRaisesRegex(ValueError, "DUPLICATE_COLORSPACE_CHANNEL:"):
    gov.compile_pbr_realism_manifest({"channel_colorspaces": dup})
  with self.assertRaisesRegex(ValueError, "INVALID_COLORSPACE:albedo$"):
   gov.compile_pbr_realism_manifest({"channel_colorspaces": {"albedo": "SRGB\nColorSpace"}})

 def test_planar_cap_and_wcag_bloom_enforced(self) -> None:
  with self.assertRaisesRegex(ValueError, "PLANAR_REFLECTION_CAP_EXCEEDED"):
   gov.compile_pbr_realism_manifest({"target_profile": "cardboard_vr", "planar_reflections": 2})
  for bad in ("not_a_map", {"planar_reflections": -1}, {"planar_reflections": True}, {"planar_reflections": 1.5}, {"bloom_pulse_hz": float("nan")}, {"bloom_pulse_hz": float("inf")}, {"bloom_pulse_hz": -0.5}, {"bloom_pulse_hz": 3.0001}, {"perceptual_roughness": True}, {"perceptual_roughness": 1.1}, {"perceptual_roughness": -0.1}, {"metallic": float("nan")}, {"tone_mapper": "Reinhard"}):
   with self.assertRaises(ValueError):
    gov.compile_pbr_realism_manifest(bad)

 def test_spdx_firewall_blocks_copyleft_and_taint(self) -> None:
  for lic in ("GPL-3.0-or-later", "AGPL-3.0-only", "CC-BY-SA-4.0", "CC/BY/SA-4.0", "CC.BY.SA.4.0", "CC-BY/NC-4.0", "MIT AND GPL-3.0-only", "MIT OR CC-BY-SA4.0", "MIT OR CC-BY-NC4.0", "MIT OR GPLv3only", "MIT OR GPL3orlater", "MIT OR CCBYSA", "MIT OR CC-BYSA", "MIT OR CC\u2013BY\u2013NC-4.0", "BLENDER_DERIVATIVE_PROVENANCE_TAINT", "BLENDER_TAINT", "BLENDER.DERIVATIVE.PROVENANCE.TAINT", "UE_CUSTOM_EULA", "UE/CUSTOM/EULA", "UE.CUSTOM.EULA", "materialmaker.org", "MATERIALMAKER_ORG", "", "MIT\x00", "G\u0420L-3.0"):
   with self.assertRaisesRegex(ValueError, "SPDX_LICENSE_(?:BLOCKED|REQUIRED|INVALID)"):
    gov.compile_pbr_realism_manifest({"spdx_license": lic})
  for ok in ("MIT", "Apache-2.0", "CC0-1.0", "CC-BY-4.0", "MIT AND Apache-2.0"):
   self.assertEqual(gov.compile_pbr_realism_manifest({"spdx_license": ok})["spdx_license"], ok)
  self.assertEqual(gov.schlick_f0(0.0), (0.04, 0.04, 0.04))
  self.assertEqual(gov.schlick_f0(1.0, (0.9, 0.6, 0.2)), (0.9, 0.6, 0.2))
  self.assertEqual(gov.schlick_f0(-1.0, (2.0, -1.0, 0.5)), (0.04, 0.04, 0.04))
  with self.assertRaises(ValueError):
   gov.schlick_f0(0.5, (0.1, 0.2))

if __name__ == "__main__":
 unittest.main()
