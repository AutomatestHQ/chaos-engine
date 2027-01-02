#!/usr/bin/env python3
"""Unit tests for Wave FGS 60.000 Hz biomechanical invariants governor (#1598)."""
from __future__ import annotations

import math
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addons" / "design-skills" / "scripts"))
import fgs_biomechanical_60hz_invariants as mod  # noqa: E402


class TestFgsBiomechanical60HzInvariants(unittest.TestCase):
    def _passing_record(self) -> dict[str, object]:
        return {
            "looped": 0,
            "drift": 0.1394,
            "eye_wide": 0.0,
            "squint_mask": True,
            "cornea_sup": True,
            "vor_err": 0.0442,
            "lufs": -14.0,
            "fps": "60/1",
            "panels": 12,
        }

    def test_spike05_passes_all_invariants(self) -> None:
        res = mod.check_inv(self._passing_record())
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["failures"], [])
        self.assertEqual(res["z0"], mod.Z0)

    def test_individual_failures_and_bounds(self) -> None:
        bad = mod.check_inv({"looped": 2, "eye_wide": 0.1})
        self.assertFalse(bad["ok"])
        for code in ("LOOP", "DRIFT", "EYEWIDE", "SQUINT", "CORNEA", "VOR", "LUFS", "CFR", "FACS"):
            self.assertIn(code, bad["failures"])

        edge = self._passing_record()
        edge["drift"] = 0.25
        edge["vor_err"] = 0.50
        edge["lufs"] = -14.21
        res = mod.check_inv(edge)
        self.assertFalse(res["ok"])
        self.assertEqual(set(res["failures"]), {"DRIFT", "VOR", "LUFS"})

    def test_nan_inf_bool_and_json_null_fail_closed(self) -> None:
        nan_rec = self._passing_record()
        nan_rec["drift"] = math.nan
        nan_rec["vor_err"] = math.inf
        nan_rec["lufs"] = math.nan
        nan_rec["looped"] = False
        nan_rec["panels"] = None
        res = mod.check_inv(nan_rec)
        self.assertFalse(res["ok"])
        self.assertEqual(set(res["failures"]), {"LOOP", "DRIFT", "VOR", "LUFS", "FACS"})

        with self.assertRaises(TypeError):
            mod.check_inv(["not", "a", "mapping"])  # type: ignore[arg-type]

    def test_geometry_and_rig_contract(self) -> None:
        ok = mod.check_geometry_and_rig_contract(eff_jaw=0.08, oral_socket_mm=26.0, glasses_ior=1.52)
        self.assertTrue(ok["ok"])
        self.assertEqual(ok["effective_jaw"], 0.0)

        open_jaw = mod.check_geometry_and_rig_contract(eff_jaw=0.45)
        self.assertTrue(open_jaw["ok"])
        self.assertEqual(open_jaw["effective_jaw"], 0.45)

        bad = mod.check_geometry_and_rig_contract(
            eff_jaw=0.2,
            oral_socket_mm=20.0,
            glasses_ior=1.40,
            v1_unfeathered_equals_h=False,
        )
        self.assertFalse(bad["ok"])
        self.assertEqual(set(bad["failures"]), {"ORAL_SOCKET_BOUNDS", "GLASSES_IOR", "UNFEATHERED_V1_BOUNDARY"})

        with self.assertRaises(ValueError):
            mod.check_geometry_and_rig_contract(eff_jaw=math.nan)

        # R1 P2 #9: exact tolerance endpoints (1.51 and 1.53) pass despite IEEE-754 rounding
        self.assertTrue(mod.check_geometry_and_rig_contract(eff_jaw=0.2, glasses_ior=1.51)["ok"])
        self.assertTrue(mod.check_geometry_and_rig_contract(eff_jaw=0.2, glasses_ior=1.53)["ok"])
        self.assertFalse(mod.check_geometry_and_rig_contract(eff_jaw=0.2, glasses_ior=1.531)["ok"])


if __name__ == "__main__":
    unittest.main()
