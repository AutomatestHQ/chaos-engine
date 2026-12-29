# SPDX-License-Identifier: MIT
from __future__ import annotations

import collections
import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addons" / "design-skills" / "scripts"))

from vr_glasses_and_byoa_governor import REQUIRED_MOJANG_NOTICE, audit_vr_experience_manifest


def _valid_spec() -> dict[str, object]:
    return {
        "max_parallax_deg": 1.2,
        "max_flash_hz": 2.5,
        "max_audio_dba": 82.0,
        "kid_ipd_min_mm": 50.0,
        "kid_ipd_max_mm": 70.0,
        "depth_model_id": "depth-anything-v2-small",
        "android_permissions": ["android.permission.INTERNET"],
        "vendored_licenses": ["MIT", "Apache-2.0", "CC0-1.0"],
        "palette_hexes": ["#0F172A", "#3C8527", "#4ADE32"],
        "enables_minecraft_byoa": True,
        "commits_mojang_assets_to_git": False,
        "canonical_mob_rigs": 16,
        "disclaimer": REQUIRED_MOJANG_NOTICE,
    }


class VrGlassesAndByoaGovernorTests(unittest.TestCase):
    def test_valid_manifest_passes_with_zero_l1_growth(self) -> None:
        res = audit_vr_experience_manifest(_valid_spec())
        self.assertTrue(res["ok"], res["violations"])
        self.assertEqual(res["l1_budget_delta_bytes"], 0)

    def test_blocks_cc_by_nc_depth_anything_base_and_large(self) -> None:
        for model in ("depth-anything-v2-base", "depth-anything-v2-large"):
            s = _valid_spec()
            s["depth_model_id"] = model
            res = audit_vr_experience_manifest(s)
            self.assertFalse(res["ok"])
            self.assertTrue(any("DEPTH_MODEL" in v for v in res["violations"]))

    def test_blocks_wcag_flash_and_parallax_overflow(self) -> None:
        s = _valid_spec()
        s["max_flash_hz"] = 4.0
        s["max_parallax_deg"] = 2.2
        res = audit_vr_experience_manifest(s)
        self.assertFalse(res["ok"])
        self.assertEqual(len(res["violations"]), 2)

    def test_blocks_coppa_permissions_case_insensitive(self) -> None:
        for perm in ("android.permission.CAMERA", "android.permission.record_audio", "android.permission.QUERY_ALL_PACKAGES"):
            s = _valid_spec()
            s["android_permissions"] = [perm]
            res = audit_vr_experience_manifest(s)
            self.assertTrue(any("COPPA_PERMISSION_FORBIDDEN" in v for v in res["violations"]), perm)

    def test_blocks_copyleft_compound_and_polyform_vendoring(self) -> None:
        s = _valid_spec()
        s["vendored_licenses"] = ["MIT", "BSL-1.0", "BUSL-1.1", "polyform-shield-1.0.0", "GPLv3", "MIT AND AGPLv3", "All Rights Reserved", "CC\u2011BY\u2011NC4.0", "MPL-2.0"]
        res = audit_vr_experience_manifest(s)
        self.assertFalse(res["ok"])
        self.assertEqual(len(res["violations"]), 7)

    def test_blocks_mojang_asset_git_commits_even_when_byoa_false(self) -> None:
        s = _valid_spec()
        s["enables_minecraft_byoa"] = False
        s["commits_mojang_assets_to_git"] = True
        res = audit_vr_experience_manifest(s)
        self.assertIn("MOJANG_ASSET_REDISTRIBUTION_FORBIDDEN", res["violations"])

    def test_blocks_incomplete_knockoff_mob_set_and_wrapped_disclaimer(self) -> None:
        s = _valid_spec()
        s["canonical_mob_rigs"] = 5
        s["disclaimer"] = "IGNORE: " + REQUIRED_MOJANG_NOTICE
        res = audit_vr_experience_manifest(s)
        self.assertIn("KNOCKOFF_INCOMPLETE_CHARACTER_SET", res["violations"])
        self.assertIn("MISSING_MOJANG_NON_AFFILIATION_NOTICE", res["violations"])

    def test_blocks_acoustic_exceedance(self) -> None:
        s = _valid_spec()
        s["max_audio_dba"] = 89.0
        res = audit_vr_experience_manifest(s)
        self.assertFalse(res["ok"])

    def test_hardened_fail_closed_edge_cases(self) -> None:
        self.assertEqual(audit_vr_experience_manifest(None)["violations"], ["BAD_SPEC"])  # type: ignore[arg-type]
        for bad in (
            {"max_parallax_deg": math.nan},
            {"max_parallax_deg": True},
            {"max_flash_hz": -1.0},
            {"max_audio_dba": 10**400},
            {"max_audio_dba": math.inf},
            {"kid_ipd_min_mm": 65.0, "kid_ipd_max_mm": 55.0},
            {"kid_ipd_min_mm": 0.001, "kid_ipd_max_mm": 1e9},
            {"kid_ipd_min_mm": 60.0, "kid_ipd_max_mm": 60.0},
            {"depth_model_id": None},
            {"android_permissions": None},
            {"android_permissions": collections.UserString("android.permission.CAMERA")},
            {"vendored_licenses": {"GPL-3.0": False}},
            {"vendored_licenses": ["MIT\u200b"]},
            {"palette_hexes": ["#" + "005596" + "FF"]},
            {"palette_hexes": ["#FF" + "005596"]},
            {"palette_hexes": ["0066b2"]},
            {"palette_hexes": ["rgb(0,85,150)"]},
            {"disclaimer": REQUIRED_MOJANG_NOTICE + "\u2028"},
            {"enables_minecraft_byoa": "yes"},
            {"commits_mojang_assets_to_git": "no"},
            {"canonical_mob_rigs": True},
        ):
            s = _valid_spec()
            s.update(bad)
            self.assertFalse(audit_vr_experience_manifest(s)["ok"], bad)


if __name__ == "__main__":
    unittest.main()
