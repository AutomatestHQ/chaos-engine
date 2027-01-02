"""Unit tests for ux_engine_border_and_slop_governor (UXE-CE-E1, #1535)."""
from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
import unittest

_MOD_PATH = Path(__file__).resolve().parents[1] / "addons" / "design-skills" / "scripts" / "ux_engine_border_and_slop_governor.py"
_SPEC = importlib.util.spec_from_file_location("ux_engine_border_and_slop_governor", _MOD_PATH)
assert _SPEC and _SPEC.loader
gov = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = gov
_SPEC.loader.exec_module(gov)


class TestUxEngineBorderAndSlopGovernor(unittest.TestCase):
    def test_spdx_firewall_blocks_proprietary_and_binary_traps(self) -> None:
        for bad in (
            "designmotionhq/ux-engine-commercial-plugin",
            "pbakaus/impeccable-prebuilt-rust-binary",
            "impeccable.style/telemetry",
            "wolverin0/claude-skills-unlicensed",
            "21st.dev/magic-paid-mcp",
        ):
            self.assertFalse(gov.check_spdx_cleanroom_firewall(bad))
        self.assertTrue(gov.check_spdx_cleanroom_firewall("apache-2.0-cleanroom-spec"))

    def test_seven_plus_one_border_free_hierarchy_and_guards(self) -> None:
        clean = gov.audit_border_free_surface_hierarchy(
            {
                "intra_group_gap_px": 12,
                "inter_group_gap_px": 40,
                "nested_bordered_card_depth": 1,
                "parent_surface_hex": "#0F172A",
                "group_surface_hex": "#1E293B",
                "group_border_px": 0,
                "forced_colors_transparent_outline": True,
                "max_dividers_per_level": 1,
                "residual_divider_alphas": [0.07],
                "row_leading_slot_px": 44,
                "divider_inset_inline_start_px": 44,
                "uses_physical_margin_left": False,
                "table_vertical_border_count": 0,
                "table_visible_columns": 5,
                "non_state_accent_strokes": 0,
                "inputs": [{"border_px": 1.0, "border_hex": "#64748B", "fill_hex": "#0F172A"}],
            }
        )
        self.assertTrue(clean["ok"], clean)
        self.assertGreaterEqual(clean["proximity_ratio"], 3.3)

        cluttered = gov.audit_border_free_surface_hierarchy(
            {
                "intra_group_gap_px": 16,
                "inter_group_gap_px": 20,
                "nested_bordered_card_depth": 2,
                "forced_colors_transparent_outline": False,
                "max_dividers_per_level": 3,
                "residual_divider_alphas": [0.22],
                "row_leading_slot_px": 40,
                "divider_inset_inline_start_px": 0,
                "uses_physical_margin_left": True,
                "table_vertical_border_count": 4,
                "table_visible_columns": 9,
                "non_state_accent_strokes": 2,
                "inputs": [{"border_px": 1.0, "border_hex": "#243044", "fill_hex": "#1E293B"}],
            }
        )
        self.assertFalse(cluttered["ok"])
        self.assertGreaterEqual(len(cluttered["violations"]), 8)

        nan_panel = gov.audit_border_free_surface_hierarchy(
            {
                "intra_group_gap_px": float("nan"),
                "inter_group_gap_px": 40,
                "row_leading_slot_px": 40,
                "divider_inset_inline_start_px": float("nan"),
            }
        )
        self.assertFalse(nan_panel["ok"])
        self.assertIn("R1_PROXIMITY_RATIO_BELOW_2_5X", nan_panel["violations"])
        self.assertIn("R5_DIVIDER_NOT_LOGICAL_TEXT_INSET", nan_panel["violations"])
        zero_intra = gov.audit_border_free_surface_hierarchy({"intra_group_gap_px": 0, "inter_group_gap_px": 10})
        self.assertIn("R1_PROXIMITY_RATIO_BELOW_2_5X", zero_intra["violations"])

    def test_concentric_radius_restyle_motion_and_slop_waiver_exit_codes(self) -> None:
        self.assertEqual(gov.compute_concentric_inner_radius(16.0, 1.0, 7.0), 8.0)
        self.assertEqual(gov.compute_concentric_inner_radius(12.0, 1.0, 28.0), 12.0)

        bad_restyle = gov.classify_four_axis_restyle(
            {
                "font_family": "Inter",
                "accent_hex": "#6366f1",
                "uniform_gap_all_levels": True,
                "heavy_box_borders_and_drop_shadows": True,
                "has_marketing_hero_in_app_shell": True,
            },
            register="product",
        )
        self.assertFalse(bad_restyle["ok"])
        self.assertEqual(len(bad_restyle["defaulted_axes"]), 4)

        self.assertFalse(gov.validate_motion_curve(1.25, 1.0, 300, 260, register="product")["ok"])
        self.assertFalse(gov.validate_motion_curve(1.25, 1.0, 300, 200, register="Product")["ok"])
        self.assertFalse(gov.validate_motion_curve(float("nan"), 1.0, 300, 200, register="product")["ok"])
        self.assertFalse(gov.validate_motion_curve(0.2, 1.0, -10, 0, register="product")["ok"])
        self.assertTrue(gov.validate_motion_curve(0.2, 1.0, 300, 200, register="product")["ok"])

        failed_scan = gov.evaluate_slop_and_waiver_gate([], [], scan_succeeded=False)
        self.assertEqual(failed_scan["exit_code"], 1)
        self.assertFalse(failed_scan["execution_successful"])

        stale = gov.evaluate_slop_and_waiver_gate(
            findings=[],
            waivers=[{"file": "src/Settings.tsx", "rule_id": "R2_NESTED_CARD"}],
            scan_succeeded=True,
        )
        self.assertEqual(stale["exit_code"], 2)
        self.assertEqual(len(stale["stale_waivers"]), 1)

        clean_gate = gov.evaluate_slop_and_waiver_gate(
            findings=[{"file": "src/Settings.tsx", "line": 42, "rule_id": "R4_ALPHA"}],
            waivers=[{"file": "src/Settings.tsx", "rule_id": "R4_ALPHA"}],
            scan_succeeded=True,
            executor_session_id="exec-a",
            judge_session_id="judge-b",
        )
        self.assertEqual(clean_gate["exit_code"], 0)

        same_padded = gov.evaluate_slop_and_waiver_gate(
            findings=[],
            waivers=[],
            scan_succeeded=True,
            executor_session_id="exec-a",
            judge_session_id=" exec-a ",
        )
        self.assertEqual(same_padded["exit_code"], 2)
        self.assertFalse(same_padded["blind_judge_isolated"])


if __name__ == "__main__":
    unittest.main()
