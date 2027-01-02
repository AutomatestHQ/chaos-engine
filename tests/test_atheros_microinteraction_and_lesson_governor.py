# SPDX-License-Identifier: MIT
"""Unit tests for atheros_microinteraction_and_lesson_governor (ATH-CE-E1, #1531)."""
from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
import unittest

_MOD_PATH = Path(__file__).resolve().parents[1] / "addons" / "design-skills" / "scripts" / "atheros_microinteraction_and_lesson_governor.py"
_SPEC = importlib.util.spec_from_file_location("atheros_microinteraction_and_lesson_governor", _MOD_PATH)
assert _SPEC and _SPEC.loader
gov = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = gov
_SPEC.loader.exec_module(gov)


class TestAtherosGovernor(unittest.TestCase):
    def test_catalog_contains_20_core_and_5_ai_patterns(self) -> None:
        self.assertEqual(len(gov.INTERACTION_CATALOG), 25)

    def test_provenance_firewall_blocks_atheros_and_noassertion(self) -> None:
        self.assertEqual(gov.verify_cleanroom_provenance("emilkowalski/sonner", "MIT", 0), [])
        self.assertIn("HARD_FIREWALLED_SOURCE", gov.verify_cleanroom_provenance("learning.atheros.ai", "MIT", 0))
        self.assertIn("NON_PERMISSIVE_SPDX", gov.verify_cleanroom_provenance("atherosai/ui", "NOASSERTION", 0))
        self.assertIn("COPIED_UPSTREAM_LINES_FORBIDDEN", gov.verify_cleanroom_provenance("pacocoursey/cmdk", "MIT", 1))

    def test_slide_to_confirm_and_tilt_card_contracts(self) -> None:
        ok_slide = gov.MicroInteractionSpec(
            pattern_id="slide_to_confirm",
            animated_props=("transform", "opacity"),
            has_single_pointer_alt=True,
            has_reduced_motion_fallback=True,
            rtl_logical=True,
        )
        self.assertEqual(gov.audit_microinteraction(ok_slide), [])
        bad_slide = gov.MicroInteractionSpec(
            pattern_id="slide_to_confirm",
            animated_props=("left", "width"),
            has_single_pointer_alt=False,
            has_reduced_motion_fallback=False,
            rtl_logical=False,
        )
        self.assertGreaterEqual(len(gov.audit_microinteraction(bad_slide)), 4)
        bad_tilt = gov.MicroInteractionSpec(
            pattern_id="tilt_card",
            animated_props=("transform",),
            has_single_pointer_alt=True,
            has_reduced_motion_fallback=True,
            rtl_logical=True,
            max_tilt_deg=12.0,
            showcase_waiver=False,
        )
        self.assertIn("TILT_CARD_UTILITY_WAIVER_REQUIRED", gov.audit_microinteraction(bad_tilt))
        self.assertIn("TILT_ANGLE_EXCEEDS_6DEG_CAP", gov.audit_microinteraction(bad_tilt))

    def test_tri_viewport_stage_geometry(self) -> None:
        self.assertEqual(gov.validate_tri_viewport_stage(gov.VIEWPORT_SPECS, pure_css_theme=True), [])
        self.assertNotEqual(gov.validate_tri_viewport_stage({}, pure_css_theme=False), [])


if __name__ == "__main__":
    unittest.main()
