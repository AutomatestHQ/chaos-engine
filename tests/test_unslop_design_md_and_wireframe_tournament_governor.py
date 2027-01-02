"""Unit tests for unslop_design_md_and_wireframe_tournament_governor (UNS-CE-E1, #1532)."""
from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
import unittest

_MOD_PATH = Path(__file__).resolve().parents[1] / "addons" / "design-skills" / "scripts" / "unslop_design_md_and_wireframe_tournament_governor.py"
_SPEC = importlib.util.spec_from_file_location("unslop_design_md_and_wireframe_tournament_governor", _MOD_PATH)
assert _SPEC and _SPEC.loader
gov = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = gov
_SPEC.loader.exec_module(gov)


class TestUnslopGovernor(unittest.TestCase):
    def test_profiles_and_firewalls(self) -> None:
        self.assertEqual(len(gov.SURFACE_TASTE_PROFILES), 6)
        self.assertIn("heydamir/unslop", gov.FIREWALLED_UPSTREAMS)

    def test_design_md_override(self) -> None:
        md = "# design.md\n## Stop using\n- cyan_gold_hud_accent: x\n- purple_cyberpunk_gradient: y\n## Preferences\n- 4px\n"
        self.assertNotIn("cyan_gold_hud_accent", [b for b, _ in gov.compile_design_md_constraints(md, "arcade_gaming_hud")["rules"]])
        self.assertIn("cyan_gold_hud_accent", [b for b, _ in gov.compile_design_md_constraints(md, "enterprise_saas")["rules"]])

    def test_greyscale_gate(self) -> None:
        self.assertTrue(
            gov.verify_greyscale_wireframe_stage(
                {
                    "max_oklch_chroma": 0.004,
                    "luminance_tiers": [0.16, 0.34, 0.62, 0.94],
                    "primary_focal_ratio": 0.32,
                    "grid_px": 8,
                    "start_aligned_ratio": 0.88,
                    "jakob_score": 0.85,
                }
            )["ok"]
        )
        self.assertFalse(
            gov.verify_greyscale_wireframe_stage(
                {
                    "max_oklch_chroma": 0.05,
                    "luminance_tiers": [0.2, 0.25],
                    "primary_focal_ratio": 0.8,
                    "grid_px": 5,
                    "start_aligned_ratio": 0.5,
                    "jakob_score": 0.4,
                }
            )["ok"]
        )

        self.assertFalse(
            gov.verify_greyscale_wireframe_stage(
                {
                    "max_oklch_chroma": float("nan"),
                    "luminance_tiers": [0.1, float("nan"), 0.9],
                    "primary_focal_ratio": 0.32,
                    "grid_px": 8,
                    "start_aligned_ratio": float("nan"),
                    "jakob_score": float("nan"),
                }
            )["ok"]
        )
        self.assertFalse(
            gov.verify_greyscale_wireframe_stage(
                {
                    "max_oklch_chroma": -0.01,
                    "luminance_tiers": [0.16, 0.34, 0.62],
                    "primary_focal_ratio": 0.32,
                    "grid_px": 8,
                    "start_aligned_ratio": 0.88,
                    "jakob_score": 0.85,
                }
            )["ok"]
        )

    def test_oklch_and_wcag(self) -> None:
        self.assertTrue(gov.in_srgb_gamut_oklch(0.65, 0.12, 145.0))
        self.assertFalse(gov.in_srgb_gamut_oklch(0.85, 0.38, 150.0))
        self.assertFalse(gov.in_srgb_gamut_oklch(float("nan"), 0.1, 100.0))
        with self.assertRaises(ValueError):
            gov.audit_oklch_and_contrast(float("nan"), 0.0, 0.0, "#FFFFFF")
        r = gov.audit_oklch_and_contrast(0.95, 0.005, 0.0, "#0F172A")
        self.assertTrue(r["in_srgb_gamut"] and r["aa_pass"] and r["polarity_delta"] > 0.5)

    def test_tournament(self) -> None:
        vs = [
            {
                "id": f"v{i}",
                "est_tokens": 110,
                "layout_tags": [f"g{i}", f"c{i % 3}"],
                "scores": {"layout": i, "typography": 9 - i, "palette": (i * 2) % 10, "motion": (i * 7) % 10},
            }
            for i in range(10)
        ]
        r = gov.run_ten_variation_trait_tournament(vs)
        self.assertTrue(
            r["savings_ok"]
            and r["recombined"]["layout_winner_id"] == "v9"
            and r["recombined"]["typography_winner_id"] == "v0"
        )
        empty_tags = [dict(v, layout_tags=[]) for v in vs]
        with self.assertRaises(ValueError):
            gov.run_ten_variation_trait_tournament(empty_tags)
        dup_ids = [dict(v, id="v0") for v in vs]
        with self.assertRaises(ValueError):
            gov.run_ten_variation_trait_tournament(dup_ids)

    def test_linear_scanner(self) -> None:
        self.assertTrue(gov.scan_slop_linear("/* linear-gradient(purple) */ .a{padding:8px}", "Clear readout")["ok"])
        b = gov.scan_slop_linear(".h{background:linear-gradient(#a855f7,purple);animation:bounce 1s infinite}", "Unlock the power")
        self.assertFalse(b["ok"])
        self.assertTrue({"purple_cyberpunk_gradient", "infinite_bounce", "hype_copy"}.issubset(set(b["findings"])))


if __name__ == "__main__":
    unittest.main()
