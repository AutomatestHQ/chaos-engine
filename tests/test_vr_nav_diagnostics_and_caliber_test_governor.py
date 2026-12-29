# SPDX-License-Identifier: MIT
"""Unit tests for vr_nav_diagnostics_and_caliber_test_governor."""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

_MOD_PATH = (
    Path(__file__).resolve().parents[1]
    / "addons"
    / "design-skills"
    / "scripts"
    / "vr_nav_diagnostics_and_caliber_test_governor.py"
)
_SPEC = importlib.util.spec_from_file_location("vr_nav_diag_gov", _MOD_PATH)
assert _SPEC and _SPEC.loader
gov = importlib.util.module_from_spec(_SPEC)
sys.modules["vr_nav_diag_gov"] = gov
_SPEC.loader.exec_module(gov)


class TestVrNavDiagnosticsGovernor(unittest.TestCase):
    def test_spdx_firewall_blocks_mpl_agpl_lgpl_and_cloud_sdk(self) -> None:
        self.assertFalse(gov.audit_cleanroom_provenance("MPL-2.0", "Igalia/wolvic").passed)
        self.assertFalse(gov.audit_cleanroom_provenance("AGPL-3.0", "streetpea/chiaki-ng").passed)
        self.assertFalse(gov.audit_cleanroom_provenance("LGPL-3.0", "thedivergentai/godot-platform-vr").passed)
        self.assertFalse(gov.audit_cleanroom_provenance("Apache-2.0", "ACRA/acra", uses_cloud_crash_sdk=True).passed)
        self.assertTrue(gov.audit_cleanroom_provenance("Apache-2.0", "googlevr/cardboard").passed)
        self.assertTrue(gov.audit_cleanroom_provenance("MIT", "GodotVR/godot-xr-tools").passed)

    def test_valid_cvx_contract_passes(self) -> None:
        verdict = gov.audit_vr_ux_and_test_contract(
            manifest_predictive_back_enabled=True,
            uses_os_mono_toast_in_vr=False,
            gutter_dp=24.0,
            dedup_ms=180,
            exit_window_ms=2_200,
            stereo_toast_disparity_deg=0.8,
            hud_focal_depth_m=1.75,
            spatial_hit_target_dp=56.0,
            flash_rate_hz=2.5,
            jacoco_line_pct=93.93,
            rog_vram_mib=4_400,
            palette_hexes=("#0F172A", "#162033", "#3C8527", "#4ADE32", "#526378", "#00335C"),
            tested_font_scales=(100, 125),
            recreates_activity_on_theme_switch=False,
        )
        self.assertTrue(verdict.passed, verdict.reasons)

    def test_detects_back_toast_palette_and_test_violations(self) -> None:
        bad = gov.audit_vr_ux_and_test_contract(
            manifest_predictive_back_enabled=False,
            uses_os_mono_toast_in_vr=True,
            gutter_dp=42.0,
            dedup_ms=50,
            exit_window_ms=6_000,
            stereo_toast_disparity_deg=2.2,
            hud_focal_depth_m=0.4,
            spatial_hit_target_dp=40.0,
            flash_rate_hz=4.5,
            jacoco_line_pct=85.0,
            rog_vram_mib=5_100,
            palette_hexes=("#005596",),
            tested_font_scales=(100,),
            recreates_activity_on_theme_switch=True,
        )
        self.assertFalse(bad.passed)
        self.assertIn("missing_enable_on_back_invoked_callback", bad.reasons)
        self.assertIn("os_mono_toast_causes_binocular_rivalry", bad.reasons)
        self.assertIn("banned_caliber_hex:#005596", bad.reasons)
        self.assertIn("missing_100_or_125_pct_os_font_scale_e2e", bad.reasons)


if __name__ == "__main__":
    unittest.main()
