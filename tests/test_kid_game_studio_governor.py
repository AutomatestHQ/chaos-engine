#!/usr/bin/env python3
"""Unit tests for kid_game_studio_governor.py."""
from __future__ import annotations

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addons" / "design-skills" / "scripts"))
import kid_game_studio_governor as gov  # noqa: E402


def _valid_spec() -> dict:
    return {
        "dependencies": [
            {"name": "meshoptimizer", "spdx": "MIT", "ext_meshopt_compression_version": 0},
            {"name": "ozz-runtime", "spdx": "MIT", "converter_tool": "gltf2ozz"},
            {"name": "hud-font", "spdx": "OFL-1.1", "font_subset_renamed": True},
        ],
        "pedagogy_mode": "ecd_stealth",
        "evidence_rules": [{"action": "snap_gear", "competency": "ratio_reasoning"}],
        "competency_targets": ["ratio_reasoning"],
        "fsrs": {"daily_new_cap": 5, "review_count": 200, "personal_fitting_enabled": False},
        "max_flash_hz": 2.0,
        "age_band": "3-7",
        "min_touch_target_px": 64,
        "min_touch_gap_px": 20,
        "requires_mandatory_text_reading": False,
        "has_icon_audio_cues": True,
        "webgl2_budget": {"particles": 1024, "voxel_chunks": 32, "fixed_dt_s": 1.0 / 60.0, "max_frame_clamp_s": 0.050},
    }


class TestKidGameStudioGovernor(unittest.TestCase):
    def test_clean_spec_approved(self) -> None:
        report = gov.evaluate_game_spec(_valid_spec())
        self.assertTrue(report.ok, report.violations)
        self.assertEqual(len(gov.TEN_REPO_SPDX_LEDGER), 11)
        for row in gov.TEN_REPO_SPDX_LEDGER:
            self.assertEqual(set(row), {"repo", "ref", "spdx", "sub_asset_guard"})

    def test_blocks_cc_by_sa_materialmaker_graph(self) -> None:
        spec = _valid_spec()
        spec["dependencies"].append({"name": "brick_graph", "spdx": "CC-BY-SA-4.0", "source_registry": "materialmaker.org"})
        report = gov.evaluate_game_spec(spec)
        self.assertFalse(report.ok)
        self.assertTrue(any("SPDX_FIREWALL_BLOCK" in v for v in report.violations))

    def test_blocks_fbx2ozz_proprietary_converter(self) -> None:
        for tool in ("fbx2ozz", "/usr/bin/fbx2ozz", "fbx2ozz.exe", "--export-material", "material-maker --export-material=foo.ptex", "fbx2ozz -i a.fbx", ["tool", "--export-material=x"], r"C:\tools\fbx2ozz.exe", r"C:\Program Files\fbx2ozz.exe -i a.fbx", "Autodesk FBX SDK", "export material display", "fbx sdk", "tool --converter=/usr/bin/fbx2ozz.exe", "ok;fbx2ozz", ["ok", ["fbx2ozz"]], {"cmd": "fbx2ozz"}, '"Autodesk FBX SDK"', '"export material display"', 'tool --cmd="Autodesk FBX SDK"', 'my tool --note="fbx sdk"', "$(fbx2ozz)", "`fbx2ozz`", "fbx2ozz,other", {"fbx2ozz": "gltf2ozz"}, "/opt/fbx_sdk/bin/tool", "/opt/autodesk fbx sdk/bin/convert"):
            spec = _valid_spec()
            spec["dependencies"].append({"name": "hero_rig", "spdx": "MIT", "converter_tool": tool})
            report = gov.evaluate_game_spec(spec)
            self.assertFalse(report.ok, tool)
            self.assertTrue(any("PROPRIETARY_TOOL_BLOCK" in v for v in report.violations), tool)
        for ok_tool in ("gltf2ozz", r"C:\tools\gltf2ozz.exe", "/opt/fbx_sdk_docs/gltf2ozz"):
            spec = _valid_spec(); spec["dependencies"][1]["converter_tool"] = ok_tool
            self.assertTrue(gov.evaluate_game_spec(spec).ok, ok_tool)
        sd = _valid_spec(); sd["dependencies"].append({"name": "fx", "spdx": "MIT", "uses_dxlib_sample": True})
        self.assertTrue(any("DXLIB_SAMPLE_BLOCK" in v for v in gov.evaluate_game_spec(sd).violations))
        sh = _valid_spec(); sh["dependencies"].append({"name": "mm", "spdx": "MIT", "requires_display_export": True})
        self.assertTrue(any("HEADLESS_EXPORT_BLOCK" in v for v in gov.evaluate_game_spec(sh).violations))

    def test_blocks_meshopt_version_1(self) -> None:
        for bad_ver in (1, 0.0, -0.0, True):
            spec = _valid_spec()
            spec["dependencies"][0]["ext_meshopt_compression_version"] = bad_ver
            report = gov.evaluate_game_spec(spec)
            self.assertFalse(report.ok, bad_ver)
            self.assertTrue(any("MESHOPT_VERSION_BLOCK" in v for v in report.violations), bad_ver)

    def test_blocks_ofl_missing_none_and_non_bool(self) -> None:
        for bad_val in (None, False, 0, "true"):
            spec = _valid_spec()
            spec["dependencies"][2]["font_subset_renamed"] = bad_val
            self.assertTrue(any("OFL_FONT_GUARD" in v for v in gov.evaluate_game_spec(spec).violations), bad_val)
        spec_missing = _valid_spec()
        del spec_missing["dependencies"][2]["font_subset_renamed"]
        self.assertTrue(any("OFL_FONT_GUARD" in v for v in gov.evaluate_game_spec(spec_missing).violations))

    def test_rejects_quiz_popup_interrupt(self) -> None:
        spec = _valid_spec()
        spec["pedagogy_mode"] = "quiz_popup_interrupt"
        report = gov.evaluate_game_spec(spec)
        self.assertFalse(report.ok)
        self.assertTrue(any("PEDAGOGY_BLOCK" in v for v in report.violations))
        s2 = _valid_spec()
        s2["evidence_rules"] = []
        self.assertTrue(any("ECD_MISSING_EVIDENCE_RULES" in v for v in gov.evaluate_game_spec(s2).violations))

    def test_locks_personal_fsrs_below_1000_reviews(self) -> None:
        spec = _valid_spec()
        spec["fsrs"]["review_count"] = 999
        spec["fsrs"]["personal_fitting_enabled"] = True
        report = gov.evaluate_game_spec(spec)
        self.assertFalse(report.ok)
        self.assertTrue(any("FSRS_COLD_START_LOCK" in v for v in report.violations))
        s_ok = _valid_spec()
        s_ok["fsrs"]["review_count"] = 1000
        s_ok["fsrs"]["personal_fitting_enabled"] = True
        self.assertTrue(gov.evaluate_game_spec(s_ok).ok)
        s2 = _valid_spec()
        s2["fsrs"]["daily_new_cap"] = None
        self.assertTrue(any("FSRS_DAILY_CAP_EXCEEDED" in v for v in gov.evaluate_game_spec(s2).violations))

    def test_rejects_wcag_pse_flash_above_3hz_and_nan(self) -> None:
        for bad in (3.5, float("nan"), -1.0, None):
            spec = _valid_spec()
            spec["max_flash_hz"] = bad
            report = gov.evaluate_game_spec(spec)
            self.assertFalse(report.ok, bad)
            self.assertTrue(any("WCAG_231_PSE_BLOCK" in v for v in report.violations))

    def test_rejects_age_3_7_small_touch_target(self) -> None:
        spec = _valid_spec()
        spec["min_touch_target_px"] = 44
        report = gov.evaluate_game_spec(spec)
        self.assertFalse(report.ok)
        self.assertTrue(any("MOTOR_TARGET_TOO_SMALL" in v for v in report.violations))
        s2 = _valid_spec()
        s2["min_touch_gap_px"] = 8
        s2["has_icon_audio_cues"] = "false"
        v2 = gov.evaluate_game_spec(s2).violations
        self.assertTrue(any("MOTOR_GAP_TOO_SMALL" in v for v in v2) and any("CUE_MISSING" in v for v in v2))
        sb = _valid_spec()
        sb["webgl2_budget"].update(particles=3000, voxel_chunks=90, fixed_dt_s=None, max_frame_clamp_s=None)
        vb = gov.evaluate_game_spec(sb).violations
        for code in ("BUDGET_PARTICLES", "BUDGET_VOXEL_CHUNKS", "BUDGET_FIXED_DT", "BUDGET_FRAME_CLAMP"):
            self.assertTrue(any(code in v for v in vb), code)


if __name__ == "__main__":
    unittest.main()
