"""Unit tests for twenty_design_terms_governor (CDT-CE-E1, #1530)."""
from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
import unittest

_MOD_PATH = Path(__file__).resolve().parents[1] / "addons" / "design-skills" / "scripts" / "twenty_design_terms_governor.py"
_SPEC = importlib.util.spec_from_file_location("twenty_design_terms_governor", _MOD_PATH)
assert _SPEC and _SPEC.loader
g = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = g
_SPEC.loader.exec_module(g)


class TestTwentyDesignTermsGovernor(unittest.TestCase):
    def test_reg_fw(self) -> None:
        self.assertEqual(len(g.TERMS), 20)
        for b in ("CC-BY-4.0 charles-unslop", "Paper Shaders", "CC-BY-NC-ND", "$249 course"):
            self.assertFalse(g.check_spdx_firewall(b))
        self.assertTrue(g.check_spdx_firewall("MIT clean-room"))

    def test_font_track(self) -> None:
        f = g.solve_font_fallback_overrides(0.52, 0.48)
        self.assertEqual(f["cls_est"], 0.0)
        self.assertGreater(f["size_adjust_pct"], 100)
        self.assertEqual(g.solve_adaptive_tracking_em(48, "arabic"), 0.0)
        self.assertLess(g.solve_adaptive_tracking_em(96, "latin"), 0.0)
        with self.assertRaises(ValueError):
            g.solve_font_fallback_overrides(0.5, 0.0)
        with self.assertRaises(ValueError):
            g.solve_font_fallback_overrides(float("nan"), 0.5)

    def test_oklch_orig(self) -> None:
        L, C, H = g.clamp_oklch_chroma_srgb(0.7, 0.4, 25)
        self.assertEqual((L, H), (0.7, 25))
        self.assertLess(C, 0.4)
        with self.assertRaises(ValueError):
            g.clamp_oklch_chroma_srgb(1.5, 0.2, 25)
        with self.assertRaises(ValueError):
            g.clamp_oklch_chroma_srgb(float("nan"), 0.2, 25)
        self.assertEqual(g.compute_origin_aware_transform((0, 0, 20, 20), (0, 0, 100, 100)), (10.0, 10.0))

    def test_motion_widow_flip(self) -> None:
        nx, nv = g.retarget_spring_c1(10, 5, 50)
        self.assertGreater(nx, 10)
        self.assertGreater(nv, 5)
        with self.assertRaises(ValueError):
            g.retarget_spring_c1(float("nan"), 0, 10)
        with self.assertRaises(ValueError):
            g.compute_capped_stagger_ms(5, step_ms=float("nan"))
        self.assertLessEqual(g.compute_capped_stagger_ms(20) * 19, 180.01)
        self.assertIn("\u00a0", g.bind_widow_tail("One element grows into view"))
        r = g.audit_shared_element_flip(["a", "b"], 16, 2)
        self.assertTrue(r["unique_names"])
        self.assertEqual(r["compensated_radius_px"], 8.0)


if __name__ == "__main__":
    unittest.main()
