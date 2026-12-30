"""Unit tests for disney_ui_motion_physics_governor."""

from __future__ import annotations

import importlib.util
import math
import pathlib
import sys
import unittest

_MODULE_PATH = (
    pathlib.Path(__file__).resolve().parents[1]
    / "addons"
    / "design-skills"
    / "scripts"
    / "disney_ui_motion_physics_governor.py"
)
_SPEC = importlib.util.spec_from_file_location("disney_ui_motion_physics_governor", _MODULE_PATH)
assert _SPEC is not None and _SPEC.loader is not None
gov = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = gov
_SPEC.loader.exec_module(gov)


class TestDisneyUiMotionPhysicsGovernor(unittest.TestCase):
    def test_spdx_allow_and_attribution(self) -> None:
        res = gov.check_motion_spdx_and_firewall("LemonFace0309/charles-skills", "MIT")
        self.assertTrue(res["ok"])
        self.assertIn("ATTRIBUTION_REQUIRED_CHARLES_UNSLOP_CC_BY_4_0", res["warnings"])

        wiki = gov.check_motion_spdx_and_firewall("raphaelsalaja/userinterface-wiki", "MIT")
        self.assertTrue(wiki["ok"])

    def test_spdx_firewall_blocks(self) -> None:
        self.assertIn(
            "UNMAINTAINED_DEPENDENCY_BLOCKED",
            gov.check_motion_spdx_and_firewall("emilkowalski/vaul", "MIT")["violations"],
        )
        self.assertIn(
            "NO_REDISTRIBUTION_PACK_BLOCKED",
            gov.check_motion_spdx_and_firewall("Jakubantalik/transitions.dev", "PROPRIETARY", redistributes_pack=True)["violations"],
        )
        self.assertIn(
            "UNVERIFIED_LICENSE_BLOCKED",
            gov.check_motion_spdx_and_firewall("buka-studio/www-marijanapav", "UNKNOWN")["violations"],
        )
        self.assertIn(
            "UNVERIFIED_LICENSE_BLOCKED",
            gov.check_motion_spdx_and_firewall("david-feldman", "UNKNOWN")["violations"],
        )
        dialkit = gov.check_motion_spdx_and_firewall("joshpuckett/dialkit", "MIT", prod_devtools_exposed=True)
        self.assertIn("PROD_DEVTOOLS_STRIP", dialkit["violations"])
        emil = gov.check_motion_spdx_and_firewall("emilkowalski/skills", "MIT", repo_data_guard_present=False)
        self.assertIn("UNTRUSTED_REPO_DATA_GUARD_MISSING", emil["violations"])
        neg_copy = gov.check_motion_spdx_and_firewall("raphaelsalaja/userinterface-wiki", "MIT", copied_lines=-1)
        self.assertIn("COPIED_UPSTREAM_LINES_FORBIDDEN", neg_copy["violations"])

    def test_perceptual_to_physics_spring(self) -> None:
        k, c, m = gov.perceptual_to_physics_spring(0.5, bounce=0.0, mass=1.0)
        self.assertAlmostEqual(m, 1.0)
        self.assertAlmostEqual(k, (4.0 * math.pi) ** 2, places=6)
        self.assertAlmostEqual(c, 8.0 * math.pi, places=6)

    def test_analytic_spring_boundary_conditions_all_regimes(self) -> None:
        dt = 1e-6
        regimes = [
            (180.0, 12.0, 1.0, 3.5),   # underdamped
            (100.0, 20.0, 1.0, 2.0),   # critically damped
            (100.0, 30.0, 1.0, -1.5),  # overdamped
        ]
        for k, c, m, v0 in regimes:
            self.assertAlmostEqual(gov.solve_spring_analytic(0.0, k, c, m, v0), 0.0, places=9)
            x_dt = gov.solve_spring_analytic(dt, k, c, m, v0)
            self.assertAlmostEqual(x_dt / dt, v0, delta=0.02)
            self.assertAlmostEqual(gov.solve_spring_analytic(20.0, k, c, m, v0), 1.0, places=5)

    def test_compile_css_linear_spring(self) -> None:
        compiled = gov.compile_css_linear_spring(0.25, bounce=0.2, mass=1.0)
        self.assertTrue(compiled["linear_easing"].startswith("linear("))
        self.assertTrue(compiled["linear_easing"].endswith(")"))
        self.assertEqual(compiled["points"][-1], 1.0)
        self.assertLessEqual(compiled["duration_ms"], 2000.0)

    def test_validate_squash_and_stretch(self) -> None:
        ok_small = gov.validate_squash_and_stretch(1.25, 0.80, element_px=48, settle_ms=180)
        self.assertTrue(ok_small["ok"])

        bad_text = gov.validate_squash_and_stretch(1.10, 0.91, element_px=48, settle_ms=120, contains_text_or_input=True)
        self.assertIn("TEXT_OR_CONTAINER_DEFORMATION_FORBIDDEN", bad_text["violations"])

        bad_large = gov.validate_squash_and_stretch(1.20, 0.833, element_px=120, settle_ms=150)
        self.assertIn("PEAK_DEFORMATION_EXCEEDED", bad_large["violations"])

        bad_vol = gov.validate_squash_and_stretch(1.25, 1.00, element_px=48, settle_ms=150)
        self.assertIn("VOLUME_CONSERVATION_VIOLATION", bad_vol["violations"])

        bad_neg = gov.validate_squash_and_stretch(-1.0, -1.0, element_px=48, settle_ms=150)
        self.assertFalse(bad_neg["ok"])
        self.assertIn("INVALID_SCALE_BOUNDS", bad_neg["violations"])

        with self.assertRaises(ValueError):
            gov.perceptual_to_physics_spring(float("nan"))
        with self.assertRaises(ValueError):
            gov.compile_css_linear_spring(0.25, max_duration_ms=-10.0)

    def test_frequency_and_exit_law(self) -> None:
        bad_kbd = gov.validate_frequency_and_exit_law(" keyboard ", 5, 150, 110)
        self.assertIn("ZERO_MS_REQUIRED_FOR_HIGH_FREQ_OR_KEYBOARD", bad_kbd["violations"])

        bad_zero_enter = gov.validate_frequency_and_exit_law("click", 5, 0, 500)
        self.assertIn("EXIT_DURATION_RATIO_OUT_OF_RANGE", bad_zero_enter["violations"])

        bad_warm = gov.validate_frequency_and_exit_law("hover", 5, 150, 110, warm_adjacent_tooltip=True)
        self.assertIn("ZERO_MS_REQUIRED_FOR_HIGH_FREQ_OR_KEYBOARD", bad_warm["violations"])

        ok_std = gov.validate_frequency_and_exit_law("click", 10, 200, 150, css_snippet="transition: transform 200ms ease-in-out;")
        self.assertTrue(ok_std["ok"])

        bad_css = gov.validate_frequency_and_exit_law(
            "click",
            10,
            200,
            100,
            exit_inert_and_pointer_none=False,
            css_snippet="transition: all 200ms ease-in; transform: scale(0); filter: blur(24px); color: #" + "005596;",
        )
        for code in (
            "EXIT_DURATION_RATIO_OUT_OF_RANGE",
            "EXIT_MUST_SET_INERT_AND_POINTER_EVENTS_NONE",
            "FORBIDDEN_TRANSITION_ALL",
            "FORBIDDEN_EASE_IN",
            "FORBIDDEN_SCALE_ZERO",
            "FORBIDDEN_BLUR_OVER_20PX",
            "LEGACY_FORBIDDEN_BLUE_HEX",
        ):
            self.assertIn(code, bad_css["violations"])

    def test_dual_axis_arc_and_gesture_handoff(self) -> None:
        straight = gov.compute_dual_axis_arc_and_gesture_handoff(30.0, 100.0)
        self.assertFalse(straight["is_curved"])

        curved = gov.compute_dual_axis_arc_and_gesture_handoff(
            120.0,
            120.0,
            bulge_ratio=0.15,
            samples_ms_px=((0.0, 0.0), (50.0, 60.0), (100.0, 160.0)),
            deceleration=0.998,
            container_px=320.0,
            overshoot_px=120.0,
        )
        self.assertTrue(curved["is_curved"])
        self.assertLessEqual(curved["peak_scale"], 1.30)
        self.assertAlmostEqual(curved["velocity_px_s"], 1600.0, places=2)
        self.assertGreater(curved["projected_delta_px"], 700.0)
        self.assertGreater(curved["rubber_band_px"], 0.0)
        self.assertLess(curved["rubber_band_px"], 320.0)
        with self.assertRaises(ValueError):
            gov.compute_dual_axis_arc_and_gesture_handoff(float("nan"), 100.0)
        with self.assertRaises(ValueError):
            gov.compute_dual_axis_arc_and_gesture_handoff(100.0, 100.0, bulge_ratio=float("nan"))
        with self.assertRaises(ValueError):
            gov.compute_dual_axis_arc_and_gesture_handoff(100.0, 100.0, overshoot_px=float("inf"))
        with self.assertRaises(ValueError):
            gov.compute_dual_axis_arc_and_gesture_handoff(100.0, 100.0, samples_ms_px=((float("nan"), 0.0), (50.0, 10.0)))


if __name__ == "__main__":
    unittest.main()
