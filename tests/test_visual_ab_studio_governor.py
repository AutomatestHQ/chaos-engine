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


def _make_valid_woff2(payload: bytes = b"\x01\x02\x03\x04\x05\x06\x07\x08") -> bytes:
    header = struct.pack(">IIIHHIIHHIIIII", 0x774F4632, 0x4F54544F, 48 + len(payload), 4, 0, 2048, len(payload), 1, 0, 0, 0, 0, 0, 0)
    return header + payload


class VisualAbStudioGovernorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.gov = _load_governor()

    def _sample_pairs(self) -> list[dict]:
        return [
            {
                "id": "pair-1",
                "axis": "Polarity",
                "aspect_ratio": "16:9",
                "question": "Choose flagship surface polarity",
                "option_a": {"title": "Night-Navy's Tactical Cinema", "rationale": "Continuous #07111E stage.", "stage_html": "<div>1A</div>"},
                "option_b": {"title": "Dual-Polarity Interrupt", "rationale": "Alternates dark CLI and light cards.", "stage_html": "<div>1B</div>"},
            },
            {
                "id": "pair-2",
                "axis": "Terminal+Motion",
                "aspect_ratio": "16:9",
                "question": "Choose terminal and motion HUD choreography",
                "option_a": {"title": "58/42 Split Live PTY", "rationale": "Uncropped PTY left, HUD right.", "stage_html": "<div>2A</div>"},
                "option_b": {"title": "Full-Bleed Terminal", "rationale": "100% viewport terminal.", "stage_html": "<div>2B</div>"},
            },
        ]

    def test_woff2_verifier_accepts_valid_header_and_sha256(self) -> None:
        blob = _make_valid_woff2()
        res = self.gov.verify_woff2_ots_header_and_sha256(blob, expected_sha256=hashlib.sha256(blob).hexdigest())
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["num_tables"], 4)

    def test_woff2_verifier_catches_1byte_truncated_stream(self) -> None:
        res = self.gov.verify_woff2_ots_header_and_sha256(_make_valid_woff2()[:-1])
        self.assertFalse(res["ok"])
        self.assertTrue(any("truncated" in p or "exceeds" in p for p in res["problems"]), res)

    def test_hb5_glyph_check_rejects_em_dash(self) -> None:
        res = self.gov.verify_glyph_coverage_hb5(["Clean: zero drift", "Bad \u2014 em dash"])
        self.assertFalse(res["ok"])
        self.assertEqual(res["violations"][0]["codepoint"], "U+2014")

    def test_caliber_brand_isolation_blocks_sapphire_in_chaos_and_camel_case(self) -> None:
        bad = self.gov.validate_caliber_brand_isolation("chaos-engine", ["#07111E", "#005596", "#C4162A"], ["ChaosEngine Launch"])
        self.assertFalse(bad["ok"])
        self.assertEqual(len(bad["problems"]), 2)
        good = self.gov.validate_caliber_brand_isolation("chaos-engine", ["#07111E", "#00335C", "#526378", "#C4162A", "#FFFFFF"], ["Chaos Engine Launch"])
        self.assertTrue(good["ok"], good)

    def test_caliber_brand_isolation_blocks_garnet_in_shaft(self) -> None:
        self.assertFalse(self.gov.validate_caliber_brand_isolation("shaft-engine", ["#005596", "#C4162A"])["ok"])

    def test_lint_ab_pair_spec_enforces_unique_axes_and_bounds(self) -> None:
        pairs = self._sample_pairs()
        self.assertTrue(self.gov.lint_ab_pair_spec(pairs)["ok"])
        self.assertFalse(self.gov.lint_ab_pair_spec([pairs[0], {**pairs[1], "axis": "Polarity"}])["ok"])

    def test_roundtrip_owner_ballot_format_and_parse(self) -> None:
        pairs = self._sample_pairs()
        ballot = self.gov.format_owner_ab_ballot(pairs, {1: "A", 2: "2B"})
        self.assertEqual(ballot, "Pair 1 (Polarity): 1A, Pair 2 (Terminal+Motion): 2B")
        self.assertEqual(self.gov.parse_owner_ab_ballot("Picks -> " + ballot), {1: "1A", 2: "2B"})

    def test_render_and_audit_self_contained_studio_html(self) -> None:
        html_doc = self.gov.render_visual_ab_studio_html(
            {"title": "Chaos Engine Visual A/B Studio", "product_line": "chaos-engine", "pairs": self._sample_pairs()}
        )
        self.assertIn("data-label=\"Night-Navy&#x27;s Tactical Cinema\"", html_doc)
        self.assertNotIn("openZoom('1A', 'Night-Navy", html_doc)
        audit = self.gov.audit_visual_ab_studio_html(html_doc, product_line="chaos-engine")
        self.assertTrue(audit["ok"], audit)

    def test_audit_rejects_external_cdn_and_sapphire_leak(self) -> None:
        html_doc = self.gov.render_visual_ab_studio_html(
            {"title": "Chaos Engine Visual Studio", "product_line": "chaos-engine", "pairs": self._sample_pairs()}
        )
        tainted = html_doc + '<link rel="stylesheet" href="https://cdn.example.com/font.css"><div style="color:#005596"></div>'
        audit = self.gov.audit_visual_ab_studio_html(tainted, product_line="chaos-engine")
        self.assertFalse(audit["ok"])
        self.assertGreaterEqual(len(audit["problems"]), 2)


if __name__ == "__main__":
    unittest.main()
