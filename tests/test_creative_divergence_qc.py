"""Pure-stdlib unit tests for creative_divergence_qc.py ([AAL-CE-E1])."""
from __future__ import annotations
import sys as _s; from pathlib import Path as _P; _s.path.insert(0, str(_P(__file__).resolve().parents[1]))  # noqa: E402,E702
from tests.support import _TD, _rt, _wt  # noqa: E402

from contextlib import redirect_stdout
import io
import os
import stat
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "addons" / "design-qc" / "scripts"))
import creative_divergence_qc as cdq  # noqa: E402


class TestContrastiveBrief(unittest.TestCase):
    def test_valid_brief_passes(self) -> None:
        res = cdq.audit_contrastive_brief({
            "default_pick": "dark purple sunset poster",
            "chosen_move": "single cropped tool silhouette on raw cobalt",
            "project_fact_reason": "the CLI focuses on one binary gate, not a festival vibe",
        })
        self.assertTrue(res["ok"])
        self.assertEqual(res["escape_habits"], [])

    def test_cliche_swap_rejected(self) -> None:
        res = cdq.audit_contrastive_brief({
            "default_pick": "light card layout",
            "chosen_move": "dark instead of light card layout",
            "project_fact_reason": "feels cooler",
        })
        self.assertFalse(res["ok"])
        self.assertTrue(any(e.startswith("cliche_swap:") for e in res["errors"]))

    def test_escape_habit_flagged(self) -> None:
        res = cdq.audit_contrastive_brief({
            "default_pick": "generic gradient",
            "chosen_move": "cream paper ground with solstice title and lot #42",
            "project_fact_reason": "editorial feel",
        })
        self.assertTrue(res["ok"])
        self.assertIn("analog_paper_cream_ground", res["escape_habits"])
        self.assertIn("sea_tide_naming_stock", res["escape_habits"])
        self.assertIn("decorative_fake_numbers", res["escape_habits"])

    def test_standing_rules_precedence_case_and_list(self) -> None:
        res = cdq.audit_contrastive_brief({
            "default_pick": "standard hero",
            "chosen_move": "replace brand lockup geometry",
            "project_fact_reason": "novelty test",
            "overrides_rule": ["caliber-V1"],
            "override_approved": False,
        })
        self.assertFalse(res["ok"])
        self.assertIn("standing_rule_precedence_violation:caliber-V1", res["errors"])


class TestCreativeSeedAndLedger(unittest.TestCase):
    def test_seed_permissions_corrupt_cap_and_max_history_zero(self) -> None:
        with _TD() as td:
            sd = Path(td) / "state"
            sd.mkdir()
            hist = sd / "history.jsonl"
            _wt(hist, "{bad json\n")
            res = cdq.roll_creative_seed("visual", sd, keep={"material": "flat-vector"}, max_history=0)
            self.assertEqual(res["seed"]["material"], "flat-vector")
            self.assertEqual(res["corrupt_lines_count"], 1)
            self.assertEqual(res["history_size"], 0)
            if os.name == "posix":
                self.assertEqual(stat.S_IMODE(os.stat(hist).st_mode), 0o600)
                self.assertEqual(stat.S_IMODE(os.stat(sd).st_mode), 0o700)
            with hist.open("wb") as fh:
                fh.truncate(cdq.MAX_LEDGER_BYTES + 16)
            with self.assertRaises(ValueError):
                cdq.roll_creative_seed("visual", sd)

    def test_tourist_cliche_blocked(self) -> None:
        with _TD() as td:
            with self.assertRaises(ValueError):
                cdq.roll_creative_seed("visual", Path(td), keep={"local_detail": "eiffel tower view"})

    def test_move_novelty_jaccard_gate(self) -> None:
        with _TD() as td:
            sd = Path(td)
            r1 = cdq.record_creative_move(sd, {"summary": "cropped wrench on cobalt band"})
            self.assertTrue(r1["ok"])
            r2 = cdq.record_creative_move(sd, {"summary": "cropped wrench on cobalt band"})
            self.assertFalse(r2["ok"])
            self.assertGreaterEqual(r2["max_jaccard"], 0.60)
            r3 = cdq.record_creative_move(sd, {"summary": "overhead grid of receipts with red ink"})
            self.assertTrue(r3["ok"])


class TestSvgLegibilityAndBrandGuard(unittest.TestCase):
    def test_clean_svg_dtd_viewbox_style_and_nofill(self) -> None:
        svg = (
            '<svg viewBox="0 0 400 600" xmlns="http://www.w3.org/2000/svg">'
            '<title>Poster</title><desc>Clean test poster</desc>'
            '<rect x="0" y="0" width="400" height="600" fill="#0B0F17"/>'
            '<text x="60" y="180" font-size="48" fill="#FFFFFF">TITLE</text>'
            '<rect x="50" y="130" width="200" height="80" fill="none" stroke="#FFF"/>'
            '</svg>'
        )
        res = cdq.check_svg_legibility(svg, mode="poster", bg_hex="#0B0F17")
        self.assertTrue(res["ok"], res)
        low_contrast = (
            '<svg viewBox="0 0 400 600" xmlns="http://www.w3.org/2000/svg">'
            '<text x="60" y="180" font-size="20" style="fill:rgb(11,15,23)">DARK</text></svg>'
        )
        self.assertFalse(cdq.check_svg_legibility(low_contrast, bg_hex="#0B0F17")["ok"])
        css_override = (
            '<svg viewBox="0 0 400 600" xmlns="http://www.w3.org/2000/svg">'
            '<text x="60" y="180" font-size="20" fill="#FFFFFF" style="fill:#0B0F17">LOW</text></svg>'
        )
        self.assertFalse(cdq.check_svg_legibility(css_override, bg_hex="#0B0F17")["ok"])
        self.assertFalse(cdq.check_svg_legibility('<!DOCTYPE svg [<!ENTITY x "boom">]><svg viewBox="0 0 10 10"/>')["ok"])
        self.assertFalse(cdq.check_svg_legibility('<svg viewBox="0 0 nan nan"/>')["ok"])
        self.assertFalse(cdq.check_svg_legibility('<svg viewBox="0 0 abc 100"/>')["ok"])
        self.assertFalse(cdq.check_svg_legibility(" " * (cdq.SVG_MAX_BYTES + 10))["ok"])

    def test_occlusion_and_dual_pass_o1_hook(self) -> None:
        svg = (
            '<svg viewBox="0 0 400 600" xmlns="http://www.w3.org/2000/svg">'
            '<title>Occluded</title><desc>Shape covers text</desc>'
            '<text x="60" y="180" font-size="40" fill="#FFFFFF">HELLO</text>'
            '<rect x="50" y="130" width="200" height="80" fill="#FF0000"/>'
            '</svg>'
        )
        calls = []

        def fake_diff(base_svg: str, full_svg: str) -> dict:
            calls.append((base_svg, full_svg))
            return {}

        res = cdq.check_svg_legibility(svg, raster_diff_fn=fake_diff)
        self.assertFalse(res["ok"])
        self.assertIn("dual_pass_occlusion_fail", res["errors"])
        self.assertEqual(res["dual_pass_render_count"], 2)
        self.assertEqual(len(calls), 1)
        self.assertNotIn("<text", calls[0][0])
        self.assertIn("<text", calls[0][1])

    def test_roughen_fails_closed_on_caliber_v1_and_entities(self) -> None:
        caliber_svg = _rt(ROOT / "docs" / "brand" / "symbol-primary.svg")
        rc, out, meta = cdq.roughen_svg_handmade(caliber_svg, method="ink", seed=42)
        self.assertEqual(rc, cdq.EXIT_BRAND_PROTECTED)
        self.assertTrue(meta["blocked"])
        self.assertEqual(out, caliber_svg)
        encoded = '<svg viewBox="0 0 64 64" data-geometry="caliber&#45;v1"><line x1="1" y1="1" x2="2" y2="2"/></svg>'
        self.assertEqual(cdq.roughen_svg_handmade(encoded, method="ink")[0], cdq.EXIT_BRAND_PROTECTED)
        hyph = '<svg viewBox="0 0 64 64" id="chaos-engine-symbol"><line x1="1" y1="1" x2="2" y2="2"/></svg>'
        self.assertEqual(cdq.roughen_svg_handmade(hyph, method="ink")[0], cdq.EXIT_BRAND_PROTECTED)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(cdq.main(["roughen", str(ROOT / "docs" / "brand" / "symbol-primary.svg"), "--method", "ink"]), 2)
            self.assertEqual(cdq.main(["check-svg", "/nonexistent/nope.svg"]), 2)

    def test_roughen_skips_defs_and_patterns(self) -> None:
        svg = (
            '<svg viewBox="0 0 200 200" xmlns="http://www.w3.org/2000/svg">'
            '<defs><pattern id="p"><line x1="0" y1="0" x2="10" y2="10"/></pattern></defs>'
            '<line x1="20" y1="20" x2="180" y2="20" stroke="#000"/>'
            '</svg>'
        )
        rc, out, meta = cdq.roughen_svg_handmade(svg, method="print", seed=7)
        self.assertEqual(rc, cdq.EXIT_OK)
        self.assertEqual(meta["perturbed"], 1)
        self.assertIn('x1="0" y1="0" x2="10" y2="10"', out)
        self.assertNotIn("ns0:", out)


class TestProseAndSelfObedience(unittest.TestCase):
    def test_detects_default_tells_and_cadence(self) -> None:
        slop = (
            "Sure! This seamless tool is a game-changer for fast, clean, and reliable shipping. "
            "Let's dive in! Ultimately, let me know if you'd like any tweaks!"
        )
        res = cdq.lint_prose_defaults(slop)
        self.assertFalse(res["ok"])
        for tell in ("meta_preamble", "hollow_intensifier", "habitual_triad", "exclamation_cta", "bow_tying_conclusion", "closing_redo_offer"):
            self.assertIn(tell, res["tells"])

    def test_rulebook_self_obedience_clean(self) -> None:
        card = (
            "# Anti-generic lint\n"
            "Name the default first. "
            "Cut any move that only swaps one cliché for another. "
            "Anchor the chosen direction in one concrete fact taken directly from the project brief. "
            "Check `final.svg` at both full width and icon width.\n"
            "~~~~\nSure! Seamless game-changer!\n~~~~\n"
        )
        res = cdq.lint_rulebook_self_obedience(card)
        self.assertTrue(res["ok"], res)


if __name__ == "__main__":
    unittest.main()
