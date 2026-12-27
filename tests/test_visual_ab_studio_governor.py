"""Unit tests for addons/design-skills/scripts/visual_ab_studio_governor.py."""
from __future__ import annotations

import hashlib
import importlib.util
from pathlib import Path
import struct
import unittest

MOD_PATH = Path(__file__).resolve().parents[1] / "addons" / "design-skills" / "scripts" / "visual_ab_studio_governor.py"


def _load_governor():
    spec = importlib.util.spec_from_file_location("visual_ab_studio_governor", MOD_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _woff2(payload: bytes = b"\x01\x02\x03\x04\x05\x06\x07\x08", *, sfnt: int = 2048, mo: int = 0, ml: int = 0, mo_orig: int = 0, po: int = 0, pl: int = 0, decl: int | None = None) -> bytes:
    tdir = b"\x00\x01"  # 1 known table (cmap), origLength=1, non-transformed
    body = tdir + payload
    n = 48 + len(body)
    return struct.pack(">IIIHHIIHHIIIII", 0x774F4632, 0x4F54544F, n if decl is None else decl, 1, 0, sfnt, min(8, len(payload)), 1, 0, mo, ml, mo_orig, po, pl) + body


class VisualAbStudioGovernorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.gov = _load_governor()

    def _sample_pairs(self) -> list[dict]:
        return [
            {
                "id": "pair-1", "axis": "Polarity", "aspect_ratio": "16:9", "question": "Choose polarity",
                "option_a": {"title": "Night-Navy's Tactical Cinema", "rationale": "Continuous #07111E stage.", "stage_html": "<div>1A</div>"},
                "option_b": {"title": "Dual-Polarity Interrupt", "rationale": "Dark CLI + light cards.", "stage_html": "<div>1B</div>"},
            },
            {
                "id": "pair-2", "axis": "Terminal+Motion", "aspect_ratio": "9:16", "question": "Choose HUD",
                "option_a": {"title": "58/42 Split Live PTY", "rationale": "PTY left, HUD right.", "stage_html": "<div>2A</div>"},
                "option_b": {"title": "Full-Bleed Terminal", "rationale": "100% viewport.", "stage_html": "<div>2B</div>"},
            },
        ]

    def test_woff2_verifier_valid_and_bounds(self) -> None:
        blob = _woff2()
        self.assertTrue(self.gov.verify_woff2_ots_header_and_sha256(blob, expected_sha256=hashlib.sha256(blob).hexdigest())["ok"])
        fonts = sorted((MOD_PATH.parents[3] / "docs" / "brand" / "fonts").glob("*.woff2"))
        self.assertEqual(len(fonts), 4)
        for fp in fonts:
            fb = fp.read_bytes()
            self.assertTrue(self.gov.verify_woff2_ots_header_and_sha256(fb)["ok"], fp.name)
            self.assertFalse(self.gov.verify_woff2_ots_header_and_sha256(fb[:-1])["ok"], fp.name)
        for bad in (_woff2()[:-1], _woff2(mo=0, ml=4), _woff2(po=0, pl=4), _woff2(mo=52, ml=2, mo_orig=4), _woff2(sfnt=1), _woff2(b"x" * 16)):
            self.assertFalse(self.gov.verify_woff2_ots_header_and_sha256(bad)["ok"])

    def test_hb5_glyph_check_and_spec_coverage(self) -> None:
        self.assertEqual(self.gov.verify_glyph_coverage_hb5(["ok", "bad \u2014 dash"])["violations"][0]["codepoint"], "U+2014")
        for field in ("axis", "question"):
            p = self._sample_pairs(); p[0][field] = "Bad \u2014 dash"
            self.assertFalse(self.gov.lint_ab_pair_spec(p)["ok"])
        p2 = self._sample_pairs(); p2[0]["option_a"]["stage_html"] = "<div>Bad \u2014</div>"
        self.assertFalse(self.gov.lint_ab_pair_spec(p2)["ok"])
        p3 = self._sample_pairs(); p3[0]["option_a"]["stage_html"] = "<script>alert(1)</script>"
        self.assertFalse(self.gov.lint_ab_pair_spec(p3)["ok"])
        for bad_st in ('<a href="&#106;avascript:alert(1)">x</a>', '<div style="color:#005596">x</div>', "<p>ChaosEngine</p>", '<img src=" https://evil.com/p.png">'):
            pb = self._sample_pairs(); pb[0]["option_a"]["stage_html"] = bad_st
            with self.assertRaises(ValueError, msg=bad_st):
                self.gov.render_visual_ab_studio_html({"title": "Chaos Engine Studio", "product_line": "chaos-engine", "pairs": pb})

    def test_caliber_brand_isolation_and_shaft_roundtrip(self) -> None:
        self.assertEqual(len(self.gov.validate_caliber_brand_isolation("chaos-engine", ["#005596"], ["ChaosEngine"])["problems"]), 2)
        self.assertFalse(self.gov.validate_caliber_brand_isolation("shaft-engine", ["#005596", "#C4162A"])["ok"])
        shaft_html = self.gov.render_visual_ab_studio_html({"title": "SHAFT Engine Studio", "product_line": "shaft-engine", "pairs": self._sample_pairs()})
        self.assertTrue(self.gov.audit_visual_ab_studio_html(shaft_html, product_line="shaft-engine")["ok"])

    def test_lint_pairs_and_ballot_strictness(self) -> None:
        pairs = self._sample_pairs()
        self.assertTrue(self.gov.lint_ab_pair_spec(pairs)["ok"])
        self.assertFalse(self.gov.lint_ab_pair_spec([pairs[0], {**pairs[1], "axis": "Polarity"}])["ok"])
        self.assertFalse(self.gov.lint_ab_pair_spec([pairs[0], {**pairs[1], "axis": "Layout (desktop)"}])["ok"])
        self.assertIsNone(self.gov.BALLOT_ITEM_RE.search("xPair 1: 1AB"))
        self.assertFalse(self.gov.lint_ab_pair_spec([pairs[0], "not-a-dict"])["ok"])
        with self.assertRaises(ValueError):
            self.gov.format_owner_ab_ballot(pairs, {1: "A"})
        ballot = self.gov.format_owner_ab_ballot(pairs, {1: "A", 2: "2B"})
        self.assertEqual(self.gov.parse_owner_ab_ballot("Picks -> " + ballot), {1: "1A", 2: "2B"})
        for bad in ("Pair 1: 2A", "Pair 1: 1AB", "Pair 0: 0A", "Pair 1: 1A, Pair 1: 1B", "Pair 1: 1A extra", "Pair 1 (a(b)): 1A", "Pair 1 (x\ny): 1A", "a -> b -> Pair 1: 1A"):
            with self.assertRaises(ValueError, msg=bad):
                self.gov.parse_owner_ab_ballot(bad)

    def test_render_audit_csp_zoom_and_external_asset_blocks(self) -> None:
        doc = self.gov.render_visual_ab_studio_html({"title": "Chaos Engine Visual Studio", "product_line": "chaos-engine", "pairs": self._sample_pairs()})
        self.assertIn('data-label="Night-Navy&#x27;s Tactical Cinema"', doc)
        self.assertIn("Content-Security-Policy", doc)
        self.assertIn("async function copyBallot()", doc)
        self.assertIn("await navigator.clipboard.writeText(t)", doc)
        self.assertIn("max-height:78vh", doc)
        self.assertIn("min(100%, calc(78vh *", doc)
        self.assertTrue(self.gov.audit_visual_ab_studio_html(doc, product_line="chaos-engine")["ok"])
        for bad_frag in (
            "<img src=https://evil.com/a.png>",
            "<style>body{background:url(https://evil.com/bg.png)}</style>",
            "@import 'https://evil.com/c.css';",
            "<script>fetch('https://evil.com')</script>",
            '<img src=" https://evil.com/a.png">',
            '<img srcset="data:image/png;base64,a 1x, https://evil.com/b.png 2x">',
            '<style>body{background:image-set("https://evil.com/a.png" 1x)}</style>',
            '<form action="https://evil.com"></form>',
            '<iframe srcdoc="hi"></iframe>',
            '<img src=x onerror=alert(1)>',
            "<div style='color:#005596ff'></div>",
            "<p>ChaosEngine</p>",
        ):
            self.assertFalse(self.gov.audit_visual_ab_studio_html(doc + bad_frag, product_line="chaos-engine")["ok"], bad_frag)


if __name__ == "__main__":
    unittest.main()
