"""Tests for stitch_design_md_dtcg_governor."""
from __future__ import annotations
import pathlib, sys, unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "addons" / "design-skills" / "scripts"))
import stitch_design_md_dtcg_governor as g  # noqa: E402

MD = """---
brand: Caliber
spacing_unit: 8px
---
## Visual Theme & Atmosphere
Dark @components/Button
## Color Palette & Roles
Emerald
## Typography Rules
Caliber Duo
## Component Stylings
8px radius
## Layout Principles
RTL grid
## Depth & Elevation
Flat
## Do's and Don'ts
Clean
## Responsive Behavior
100svh
## Agent Prompt Guide
@components/Card
```tokens
color.bg: #0F172A
```
"""

class TestStitchGovernor(unittest.TestCase):
    def test_parse_dual_dialect(self) -> None:
        d = g.parse_design_md(MD)
        self.assertEqual(d["missing_sections"], [])
        self.assertEqual(d["dialect"], "stitch-0.5.0+9sec")

    def test_reject_bad_keys_and_unitless(self) -> None:
        for bad in ("---\n\u5c5e\u4e8e: x\n---\n", "---\na: 1px\na: 2px\n---\n", "---\nspacing: 12\n---\n"):
            with self.assertRaises(ValueError):
                g.parse_design_md(bad)

    def test_dtcg_alias_and_precedence(self) -> None:
        dtcg = {"color": {"s": {"$value": "#0F172A"}, "bg": {"$value": "#111827"}, "sf": {"$value": "{color.s}"}}}
        r = g.reconcile_dtcg_tokens(g.parse_design_md(MD), dtcg)
        self.assertEqual((r["tokens"]["color.bg"], r["tokens"]["color.sf"]), ("#111827", "#0F172A"))
        self.assertIn("TOKEN_PROSE_DRIFT:color.bg", r["drift"])

    def test_wcag_remediate_and_css(self) -> None:
        css = "@media (prefers-reduced-motion: reduce){} @media (hover: hover){} .x{height:100svh;padding-inline:8px}"
        r = g.audit_and_remediate_palette([("#475569", "#0F172A", "text"), ("#F8FAFC", "#0F172A", "text")], g.REQUIRED_8_STATES, css)
        self.assertFalse(r["pairs"][0]["ok"])
        self.assertGreaterEqual(g.contrast_ratio(r["pairs"][0]["remediated_fg"], "#0F172A"), 4.5)
        self.assertTrue(r["pairs"][1]["ok"])

    def test_firewall_blocks_and_strips(self) -> None:
        r = g.firewall_design_md_ingress("Sohne looks like stripe npx dembrandt\n@import url(https://x.test/a.css)\ncream terracotta")
        self.assertFalse(r["ok"])
        self.assertEqual(r["stripped_lines"], 1)
        self.assertIn("AI_SLOP_PALETTE_PAIR", r["warnings"])
        self.assertTrue(any("Caliber Duo" in b for b in r["blocked"]))

    def test_firewall_legacy_hex(self) -> None:
        self.assertFalse(g.firewall_design_md_ingress("#" + bytes((0x00, 0x55, 0x96)).hex())["ok"])

    def test_capsule_budget(self) -> None:
        c = g.compile_l2_design_capsule(g.parse_design_md(MD), {"color": {"fg": {"$value": "#F8FAFC"}}})
        self.assertLess(c["estimated_tokens"], 1200)
        self.assertIn("@components/Button", c["pointers"])

        with self.assertRaises(ValueError):
            g.reconcile_dtcg_tokens(g.parse_design_md(MD), {"color": {"a": {"$value": "{color.b}"}, "b": {"$value": "{color.a}"}}})
        # R1 P1/P2: mid-light bg (#808080, #B0B0B0) remediates to dark (>=4.5:1), bare legacy hex blocked, css fence & line-height allowed
        mid = g.audit_and_remediate_palette([("#707070", "#B0B0B0", "text"), ("005596", "#FFFFFF", "text")], g.REQUIRED_8_STATES, "@media (prefers-reduced-motion: reduce) {} @media (hover: hover) {} .a{height:100svh;margin-inline:1rem}")
        self.assertFalse(mid["ok"])
        self.assertGreaterEqual(g.contrast_ratio(mid["pairs"][0]["remediated_fg"], "#B0B0B0"), 4.5)
        self.assertFalse(mid["pairs"][1]["ok"])
        css_md = "---\ntypography.line_height: 1.5\n---\n# 1. Visual Theme & Atmosphere\n```css\n.a { color: #fff; }\n.b { color: #000; }\n```\n"
        parsed_css = g.parse_design_md(css_md)
        self.assertEqual(parsed_css["frontmatter"]["typography.line_height"], "1.5")
        self.assertEqual(g.parse_design_md("---\n---\n")["frontmatter"], {})
        self.assertEqual(g.parse_design_md("---\nbrand: Caliber\n---")["frontmatter"]["brand"], "Caliber")


if __name__ == "__main__":
    unittest.main()
