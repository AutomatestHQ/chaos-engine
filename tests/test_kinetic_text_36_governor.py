"""Unit tests for kinetic_text_36_governor (KTX-CE-E1, #1558)."""
from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
import unittest

_MOD_PATH = Path(__file__).resolve().parents[1] / "addons" / "design-skills" / "scripts" / "kinetic_text_36_governor.py"
_SPEC = importlib.util.spec_from_file_location("kinetic_text_36_governor", _MOD_PATH)
assert _SPEC and _SPEC.loader
g = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = g
_SPEC.loader.exec_module(g)


class TestKineticText36Governor(unittest.TestCase):
    def test_36_catalog_and_spdx_firewall(self) -> None:
        self.assertEqual(len(g.EFFECTS), 36)
        self.assertEqual(g.EFFECTS["TX01"][0], "Roll Over")
        self.assertEqual(g.EFFECTS["TX36"][0], "Scroll Fill")
        for ok in ("MIT", "Apache-2.0", "PUBLIC_SPEC"):
            self.assertTrue(g.verify_spdx_provenance(ok, 0))
        for bad in ("ALL_RIGHTS_RESERVED_SPECIMEN", "GPL-3.0-or-later", "PROPRIETARY_PAID", "CC-BY-4.0"):
            with self.assertRaises(ValueError):
                g.verify_spdx_provenance(bad, 0)
        with self.assertRaises(ValueError):
            g.verify_spdx_provenance("MIT", 1)

    def test_uax29_graphemes_and_alreq_arabic_lock(self) -> None:
        self.assertEqual(g.cluster_graphemes("e\u0301x"), ["e\u0301", "x"])
        ar = g.script_policy_for_text("\u062a\u0635\u0645\u064a\u0645", "TX22")
        self.assertEqual(
            (ar.has_cursive, ar.split_mode, ar.letter_spacing_em, ar.allow_text_stroke),
            (True, "word_or_run", 0.0, False),
        )
        en = g.script_policy_for_text("DESIGN", "TX22")
        self.assertTrue(en.allow_text_stroke)

    def test_brand_case_sr_only_and_stream_coalescing(self) -> None:
        self.assertEqual(g.validate_case_shift("Chaos Engine", "TX19"), "Chaos Engine")
        self.assertEqual(g.validate_case_shift("Welcome to Chaos Engine v2", "TX19"), "Welcome to Chaos Engine v2")
        with self.assertRaises(ValueError):
            g.validate_case_shift("chaos engine", "TX19")
        with self.assertRaises(ValueError):
            g.validate_case_shift("Welcome to chaos engine", "TX19")
        with self.assertRaises(ValueError):
            g.validate_case_shift("CHAOS ENGINE v2", "TX19")
        self.assertTrue(g.validate_split_dom_sr_only(True, True))
        self.assertFalse(g.validate_split_dom_sr_only(False, True))
        self.assertEqual(g.coalesce_ai_stream([(0, "HE"), (120, "RE"), (460, "!")]), ["HERE", "!"])

    def test_cls_gpu_flash_and_reduced_motion(self) -> None:
        eff = g.govern_effect("TX11", flash_hz=9.5, reduced_motion=True)
        self.assertEqual((eff.duration_ms, eff.flash_hz, eff.inline_grid_reserve, eff.cls), (0, 3.0, True, 0.0))
        with self.assertRaises(ValueError):
            g.govern_effect("TX03", props=("font-size",))
        with self.assertRaises(ValueError):
            g.govern_effect("TX03", flash_hz=float("nan"))


if __name__ == "__main__":
    unittest.main()
