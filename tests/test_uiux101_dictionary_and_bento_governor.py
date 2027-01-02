"""Unit tests for uiux101_dictionary_and_bento_governor (UXD-CE-E1, #1525)."""
from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
import unittest

_MOD_PATH = Path(__file__).resolve().parents[1] / "addons" / "design-skills" / "scripts" / "uiux101_dictionary_and_bento_governor.py"
_SPEC = importlib.util.spec_from_file_location("uiux101_dictionary_and_bento_governor", _MOD_PATH)
assert _SPEC and _SPEC.loader
g = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = g
_SPEC.loader.exec_module(g)


class TestUiUx101DictionaryAndBentoGovernor(unittest.TestCase):
    def test_bh(self) -> None:
        px = [[(x * 32 % 256, y * 42 % 256, (x + y) * 18 % 256) for x in range(8)] for y in range(6)]
        h = g.encode_blurhash(px, 8, 6, 4, 3)
        self.assertEqual(len(h), 28)
        self.assertTrue(g.validate_blurhash(h))
        self.assertFalse(g.validate_blurhash("short"))
        u = g.blurhash_to_bmp_data_uri(h, 8, 6)
        self.assertTrue(u.startswith("data:image/bmp;base64,"))
        self.assertEqual(len(u), 286)
        with self.assertRaises(ValueError):
            g.encode_blurhash([(0, 0, 0)], 2, 2)
        with self.assertRaises(ValueError):
            g.decode_blurhash(h, 8, 6, punch=float("nan"))

    def test_oc(self) -> None:
        dx, dy = g.polygon_optical_offset([(0, 0), (0, 100), (50, 50)])
        self.assertAlmostEqual(dx, 50 / 6, 6)
        self.assertAlmostEqual(dy, 0, 6)
        self.assertAlmostEqual(g.play_triangle_optical_nudge_px(48), 4, 6)
        with self.assertRaises(ValueError):
            g.polygon_optical_offset([(0, 0), (1, 1), (2, 2)])

    def test_dtcg(self) -> None:
        self.assertAlmostEqual(g.contrast_ratio("#F31B5C", "#FFE3EA"), 3.402, 2)
        self.assertAlmostEqual(g.contrast_ratio("#FFFFFF", "#F31B5C"), 4.100, 2)
        t = g.synthesize_two_seed_dtcg_bento_tokens("#F31B5C", "#F8FAFC")
        for k in ("light", "dark"):
            m = t["modes"][k]
            tn, ac = m["surface"]["tint"]["$value"], m["accent"]["fill"]["$value"]
            self.assertEqual(m["ink"]["on_tint"]["$type"], "color")
            self.assertGreaterEqual(g.contrast_ratio(m["ink"]["on_tint"]["$value"], tn), 4.5)
            self.assertGreaterEqual(g.contrast_ratio(m["ink"]["on_tint_aaa"]["$value"], tn), 7)
            self.assertGreaterEqual(g.contrast_ratio(m["ink"]["on_accent"]["$value"], ac), 4.5)

    def test_audit(self) -> None:
        bh = g.encode_blurhash([(120, 40, 90)] * 4, 2, 2, 4, 3)
        ok = {
            "og_width": 1200,
            "og_height": 630,
            "og_image_url": "https://a.test/o.png",
            "og_title": "Bento",
            "twitter_card": "summary_large_image",
            "points_to_cta": 1,
            "rtl_mirrored": 1,
            "srcset": "a 1x",
            "sizes": "100vw",
            "natural_w": 1600,
            "client_w": 800,
            "dpr": 2,
            "cta_text": "Save item",
            "residual_px": 0.2,
            "asymmetric_icon_pill_padding": 1,
            "state_count": 8,
            "focus_ring_contrast": 3.5,
            "min_hit_px": 44,
            "heading": "Deploy tokens",
            "blurhash": bh,
            "aspect_locked": 1,
            "cls": 0,
            "tabular_nums": 1,
            "intrinsic_media_dims": 1,
            "component_css": ".c{color:var(--ink)}",
            "dtcg_tokens": 1,
        }
        self.assertEqual(g.audit_uiux101_surface(ok)["score"], 10)
        bad_dpr = dict(ok, dpr=0, natural_w=0)
        self.assertFalse(g.audit_uiux101_surface(bad_dpr)["checks"]["HD03"])
        bad = {
            "cta_text": "Submit",
            "heading": "Welcome to x",
            "residual_px": -1.0,
            "component_css": ".c{color:#F31B5C;background:rgb(1,2,3);--primitive-a:1}",
        }
        self.assertEqual(g.audit_uiux101_surface(bad)["score"], 0)
        self.assertEqual(len(g.BENTO_6_WIDGETS), 6)
        self.assertEqual(len(g.UIUX_101_PRIMITIVES), 10)
        self.assertEqual(g.FIREWALLED_SOURCES["juxtopposed/realtimecolors"], "CC-BY-NC-ND")


if __name__ == "__main__":
    unittest.main()
