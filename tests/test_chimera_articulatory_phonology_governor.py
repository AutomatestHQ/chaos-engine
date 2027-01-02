#!/usr/bin/env python3
import importlib.util
import math
from pathlib import Path
import sys
import unittest

_MOD_PATH = Path(__file__).resolve().parents[1] / "addons" / "voice-harness" / "scripts" / "chimera_articulatory_phonology_governor.py"
_SPEC = importlib.util.spec_from_file_location("chimera_articulatory_phonology_governor", _MOD_PATH)
assert _SPEC and _SPEC.loader
mod = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = mod
_SPEC.loader.exec_module(mod)


class TestChimeraGovernor(unittest.TestCase):
    def test_spdx_allowlist_and_clean_pass(self):
        v = mod.verify_chimera_spdx_and_vst_firewall("MIT")
        self.assertTrue(v.allowed)
        self.assertEqual(v.reasons, ())
        v_dual = mod.verify_chimera_spdx_and_vst_firewall("MIT OR Apache-2.0")
        self.assertTrue(v_dual.allowed)

    def test_spdx_compound_unicode_and_licenseref_blocked(self):
        for bad in ("MIT AND GPL-3.0", "MIT OR LicenseRef-Custom", "MIT\u200b", ""):
            v = mod.verify_chimera_spdx_and_vst_firewall(bad)
            self.assertFalse(v.allowed, bad)

    def test_vst3_gpl3_and_copyright_blocked(self):
        v = mod.verify_chimera_spdx_and_vst_firewall(
            "MIT", nih_plug_default_features=True, is_copyrighted_cover_melody=True
        )
        self.assertFalse(v.allowed)
        self.assertIn("gpl3_vst3_sys_blocked", v.reasons)
        self.assertIn("copyrighted_cover_melody_blocked", v.reasons)

    def test_raw_fdtd_voice_p_clone_blocked_above_jnd_and_nonfinite(self):
        v = mod.verify_chimera_spdx_and_vst_firewall(
            "Apache-2.0", target_use="voice_p_clone", tsp_jnd_cost=0.65
        )
        self.assertFalse(v.allowed)
        self.assertTrue(any(r.startswith("raw_fdtd_voice_p_clone_blocked") for r in v.reasons))
        v_nan = mod.verify_chimera_spdx_and_vst_firewall("MIT", target_use="voice_p_clone", tsp_jnd_cost=float("nan"))
        self.assertFalse(v_nan.allowed)
        self.assertIn("invalid_tsp_jnd_cost", v_nan.reasons)
        v_upper = mod.verify_chimera_spdx_and_vst_firewall("Apache-2.0", target_use="VOICE_P_CLONE", tsp_jnd_cost=0.65)
        self.assertFalse(v_upper.allowed)

    def test_bilingual_ir_emphatic_pharyngeal_shadda_and_latin(self):
        ir = mod.compile_bilingual_syllable_ir([
            {"text": "صّح", "lang": "arz", "onset": "sˤ", "nucleus": "a", "coda": "ħ", "word_end": True, "phrase_end": False},
            {"text": "Selenium", "lang": "arz", "onset": "s", "nucleus": "e", "coda": "m", "word_end": True, "phrase_end": True},
        ])
        self.assertEqual(ir[0]["lang"], "arz")
        self.assertEqual(ir[0]["f1_shift_hz"], 175.0)
        self.assertEqual(ir[0]["f2_target_hz"], 1100.0)
        self.assertTrue(ir[0]["anti_rounding_lock"])
        self.assertAlmostEqual(ir[0]["geminate_hold_mult"], 1.8)
        self.assertEqual(ir[1]["lang"], "en")
        en_ir = mod.compile_bilingual_syllable_ir([
            {"text": "GitHub", "lang": "arz", "onset": "g", "nucleus": "i", "coda": "b"},
            {"text": "Linux", "lang": "arz", "onset": "l", "nucleus": "i", "coda": "x"},
        ])
        self.assertEqual(en_ir[0]["f1_shift_hz"], 0.0)
        self.assertFalse(en_ir[1]["uvular_backing"])
        arabizi = mod.compile_bilingual_syllable_ir([
            {"text": "3arabi", "lang": "arz", "onset": "3", "nucleus": "a", "coda": "bi"},
            {"text": "Hamd", "lang": "arz", "onset": "H", "nucleus": "a", "coda": "md"},
            {"text": "ghali", "lang": "arz", "onset": "gh", "nucleus": "a", "coda": "li"},
            {"text": "qamar", "lang": "arz", "onset": "q", "nucleus": "a", "coda": "mar"},
        ])
        self.assertEqual([x["lang"] for x in arabizi], ["arz", "arz", "arz", "arz"])
        self.assertEqual(arabizi[0]["f1_shift_hz"], 175.0)
        self.assertEqual(arabizi[1]["f1_shift_hz"], 175.0)
        self.assertTrue(arabizi[2]["uvular_backing"])
        self.assertTrue(arabizi[3]["uvular_backing"])

    def test_egyptian_ccc_epenthesis(self):
        ir = mod.compile_bilingual_syllable_ir([
            {"text": "ktb", "lang": "arz", "onset": "ktb", "nucleus": "a", "coda": ""}
        ])
        self.assertEqual(ir[0]["onset"], "kteb")

    def test_pre_beat_lead_and_rising_medial(self):
        ir = mod.compile_bilingual_syllable_ir([
            {"text": "kw", "lang": "arz", "onset": "kw", "nucleus": "a", "coda": ""}
        ])
        ev = mod.plan_pre_beat_consonant_lead(ir, [500.0])
        self.assertAlmostEqual(ev[0]["onset_start_ms"], 420.0)
        self.assertAlmostEqual(ev[0]["glide_start_ms"], 450.0)

    def test_rate_invariant_frication_gain(self):
        g48 = mod.compute_rate_invariant_frication_gain(48000.0)
        g96 = mod.compute_rate_invariant_frication_gain(96000.0)
        self.assertAlmostEqual(g48, math.sqrt(0.5), places=6)
        self.assertAlmostEqual(g96, 1.0, places=6)
        self.assertLess(g48, g96)
        with self.assertRaises(ValueError):
            mod.compute_rate_invariant_frication_gain(True)  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
