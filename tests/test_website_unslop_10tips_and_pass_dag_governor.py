"""Unit tests for website_unslop_10tips_and_pass_dag_governor (USP-CE-E1, #1533)."""
from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
import unittest

_MOD_PATH = Path(__file__).resolve().parents[1] / "addons" / "design-skills" / "scripts" / "website_unslop_10tips_and_pass_dag_governor.py"
_SPEC = importlib.util.spec_from_file_location("website_unslop_10tips_and_pass_dag_governor", _MOD_PATH)
assert _SPEC and _SPEC.loader
GOV = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = GOV
_SPEC.loader.exec_module(GOV)


class TestWebsiteUnslopGovernor(unittest.TestCase):
    def test_10_tips_and_dag_order(self) -> None:
        self.assertEqual(len(GOV.UNSLOP_10_TIPS), 10)
        self.assertEqual(list(GOV.UNSLOP_10_TIPS.keys()), [f"US{i:02d}" for i in range(1, 11)])
        ok, errs = GOV.validate_pass_order(GOV.MONOTONIC_PASS_DAG)
        self.assertTrue(ok, errs)
        ok_bad, errs_bad = GOV.validate_pass_order(("P2_SILHOUETTE_LAYOUT", "P0_SUBTRACT"))
        self.assertFalse(ok_bad)
        self.assertTrue(any("non_monotonic_pass" in e for e in errs_bad))

    def test_oklch_roundtrip(self) -> None:
        hx = "#1f6f5b"
        L, C, H = GOV.srgb_hex_to_oklch(hx)
        rt = GOV.oklch_to_srgb_hex(L, C, H)
        self.assertEqual(rt, hx)

    def test_gradient_muddy_deadzone_rejected(self) -> None:
        res = GOV.evaluate_multistop_gradient(["#0e2450", "#3a3a3a", "#423a3a", "#4f1024"], "#f8fafc")
        self.assertFalse(res["ok"])
        self.assertTrue(any("srgb_muddy_midpoint_deadzone" in e for e in res["errors"]))

    def test_gradient_clean_oklch_passes(self) -> None:
        stops = ["#06222c", "#08303d", "#0b3634", "#123426"]
        res = GOV.evaluate_multistop_gradient(stops, "#f8fafc")
        self.assertTrue(res["ok"], res)
        self.assertGreaterEqual(res["worst_wcag"], 4.5)
        self.assertGreaterEqual(res["worst_apca_abs"], 60.0)
        self.assertGreaterEqual(res["mid_chroma_ratio"], 0.72)

    def test_gradient_wcag_and_min_stops_enforced(self) -> None:
        res_short = GOV.evaluate_multistop_gradient(["#06222c", "#08303d", "#0b3634"], "#f8fafc")
        self.assertFalse(res_short["ok"])
        self.assertIn("gradient_stops_lt_4", res_short["errors"])
        res_low = GOV.evaluate_multistop_gradient(["#06222c", "#e2e8f0", "#0b3634", "#123426"], "#f8fafc")
        self.assertFalse(res_low["ok"])
        self.assertTrue(any("worst_stop_wcag_below_4.5" in e for e in res_low["errors"]))

    def test_tactile_grain_css_and_bounds(self) -> None:
        css = GOV.build_tactile_grain_and_specular_css(0.035, 0.12)
        self.assertIn("data:image/svg+xml", css["background_image"])
        self.assertIn("feTurbulence", css["background_image"])
        self.assertIn("inset 0 1px 0", css["box_shadow"])
        with self.assertRaises(ValueError):
            GOV.build_tactile_grain_and_specular_css(0.08, 0.12)

    def test_log_harmonic_stagger_and_reduced_motion(self) -> None:
        seq = GOV.compute_log_harmonic_stagger_ms(10, tau_ms=110.0, max_total_ms=320.0)
        self.assertEqual(seq[0]["delay_ms"], 0.0)
        self.assertLessEqual(seq[-1]["delay_ms"], 320.0)
        self.assertTrue(all(seq[i]["delay_ms"] <= seq[i + 1]["delay_ms"] for i in range(9)))
        rm = GOV.compute_log_harmonic_stagger_ms(4, reduced_motion=True)
        self.assertTrue(all(x["delay_ms"] == 0.0 and x["duration_ms"] <= 120.0 for x in rm))
        with self.assertRaises(ValueError):
            GOV.compute_log_harmonic_stagger_ms(4, tau_ms=float("nan"))
        with self.assertRaises(ValueError):
            GOV.compute_log_harmonic_stagger_ms(4, max_total_ms=-10.0)

    def test_audit_hero_spec_pass_and_fail(self) -> None:
        good = {
            "max_card_nesting_depth": 2,
            "eyebrow": "Release 4.0",
            "has_emoji_eyebrow_badge": False,
            "primary_to_secondary_cta_ratio": 2.4,
            "twin_filled_ctas": False,
            "display_tracking_em": -0.028,
            "title": "Deterministic QA Suite",
            "telemetry_text": "p99 42ms",
            "has_tabular_nums": True,
            "ungrounded_floating_cards": False,
            "cls_score": 0.0,
        }
        self.assertTrue(GOV.audit_hero_spec(good)["ok"])
        bad = dict(
            good,
            max_card_nesting_depth=3,
            eyebrow="\u2728 Magic",
            twin_filled_ctas=True,
            telemetry_text="Lorem ipsum $99/mo +999%",
        )
        res = GOV.audit_hero_spec(bad)
        self.assertFalse(res["ok"])
        self.assertGreaterEqual(len(res["findings"]), 4)
        nan_spec = dict(good, max_card_nesting_depth=float("nan"), primary_to_secondary_cta_ratio=float("nan"))
        nan_res = GOV.audit_hero_spec(nan_spec)
        self.assertFalse(nan_res["ok"])
        self.assertIn("US02:card_nesting_gt_2", nan_res["findings"])
        self.assertIn("US04:cta_weight_ratio_lt_2.2", nan_res["findings"])


if __name__ == "__main__":
    unittest.main()
