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

    def test_blocks_cc_by_sa_materialmaker_graph(self) -> None:
        spec = _valid_spec()
        spec["dependencies"].append({"name": "brick_graph", "spdx": "CC-BY-SA-4.0", "source_registry": "materialmaker.org"})
        report = gov.evaluate_game_spec(spec)
        self.assertFalse(report.ok)
        self.assertTrue(any("SPDX_FIREWALL_BLOCK" in v for v in report.violations))

    def test_blocks_fbx2ozz_proprietary_converter(self) -> None:
        spec = _valid_spec()
        spec["dependencies"].append({"name": "hero_rig", "spdx": "MIT", "converter_tool": "fbx2ozz"})
        report = gov.evaluate_game_spec(spec)
        self.assertFalse(report.ok)
        self.assertTrue(any("PROPRIETARY_TOOL_BLOCK" in v for v in report.violations))

    def test_blocks_meshopt_version_1(self) -> None:
        spec = _valid_spec()
        spec["dependencies"][0]["ext_meshopt_compression_version"] = 1
        report = gov.evaluate_game_spec(spec)
        self.assertFalse(report.ok)
        self.assertTrue(any("MESHOPT_VERSION_BLOCK" in v for v in report.violations))

    def test_rejects_quiz_popup_interrupt(self) -> None:
        spec = _valid_spec()
        spec["pedagogy_mode"] = "quiz_popup_interrupt"
        report = gov.evaluate_game_spec(spec)
        self.assertFalse(report.ok)
        self.assertTrue(any("PEDAGOGY_BLOCK" in v for v in report.violations))

    def test_locks_personal_fsrs_below_1000_reviews(self) -> None:
        spec = _valid_spec()
        spec["fsrs"]["review_count"] = 999
        spec["fsrs"]["personal_fitting_enabled"] = True
        report = gov.evaluate_game_spec(spec)
        self.assertFalse(report.ok)
        self.assertTrue(any("FSRS_COLD_START_LOCK" in v for v in report.violations))

    def test_rejects_wcag_pse_flash_above_3hz_and_nan(self) -> None:
        for bad in (3.5, float("nan"), -1.0):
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


if __name__ == "__main__":
    unittest.main()
