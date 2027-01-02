import importlib.util
import pathlib
import sys as _sys
import unittest

MOD_PATH = pathlib.Path(__file__).resolve().parents[2] / "addons" / "design-skills" / "scripts" / "bloodshot_cleanroom_studio_governor.py"
SPEC = importlib.util.spec_from_file_location("bloodshot_cleanroom_studio_governor", MOD_PATH)
MOD = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
_sys.modules[SPEC.name] = MOD
SPEC.loader.exec_module(MOD)


class WaveBlsStudioGovernorTests(unittest.TestCase):
    def test_thirty_rules_and_provenance_pins(self) -> None:
        self.assertEqual(len(MOD.THIRTY_PRERENDER_RULES), 30)
        self.assertEqual(len(MOD.ANOMALY_PROVENANCE_REGISTRY["anomalyco/bloodshot"]["sha"]), 40)
        self.assertEqual(MOD.ANOMALY_PROVENANCE_REGISTRY["anomalyco/blood"]["version"], "v0.0.30")

    def test_beatgrid_nanosecond_precision(self) -> None:
        grid = MOD.BeatGridClock(bpm=120.0, beats_per_bar=4, subdivisions=4)
        self.assertEqual(grid.beat_duration_ns, 500_000_000)
        self.assertEqual(grid.step_to_ns(1, 0, 0), 2_000_000_000)
        self.assertAlmostEqual(grid.nearest_grid_drift_ms(2_000_000_000), 0.0)
        self.assertAlmostEqual(grid.nearest_grid_drift_ms(2_004_000_000), 4.0)
        triplet = MOD.BeatGridClock(bpm=120.0, beats_per_bar=4, subdivisions=3)
        self.assertEqual(triplet.step_to_ns(100, 0, 0), 200_000_000_000)
        self.assertAlmostEqual(triplet.nearest_grid_drift_ms(200_000_000_000), 0.0)

    def test_invalid_beatgrid_rejected(self) -> None:
        for bad_bpm in (0.0, 0.5, 1e-308, 400.1, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                MOD.BeatGridClock(bpm=bad_bpm)
        self.assertEqual(MOD.BeatGridClock(bpm=1.0).beat_duration_ns, 60_000_000_000)
        self.assertEqual(MOD.BeatGridClock(bpm=400.0).beat_duration_ns, 150_000_000)
        with self.assertRaises(ValueError):
            MOD.BeatGridClock(bpm=120.0).step_to_ns(-1, 0, 0)
        with self.assertRaises(ValueError):
            MOD.BeatGridClock(bpm=120.0).nearest_grid_drift_ms(-1)

    def test_bool_rejected_in_beatgrid(self) -> None:
        with self.assertRaises(ValueError):
            MOD.BeatGridClock(bpm=True)
        with self.assertRaises(ValueError):
            MOD.BeatGridClock(bpm=120.0, beats_per_bar=True)
        with self.assertRaises(ValueError):
            MOD.BeatGridClock(bpm=120.0, subdivisions=False)
        grid = MOD.BeatGridClock(bpm=120.0)
        with self.assertRaises(ValueError):
            grid.step_to_ns(True, 0, 0)
        with self.assertRaises(ValueError):
            grid.step_to_ns(0, False, 0)
        with self.assertRaises(ValueError):
            grid.step_to_ns(0, 0, True)
        with self.assertRaises(ValueError):
            grid.nearest_grid_drift_ms(True)

    def test_clean_studio_governance_passes(self) -> None:
        res = MOD.evaluate_studio_governance(
            l1_bytes=7083,
            design_skills_entries=33,
            requested_surfaces=["chaos3d_glb", "earshot_sfx"],
            vram_peak_mib=4120,
        )
        self.assertTrue(res["ok"])
        self.assertEqual(res["rule_count"], 30)

    def test_firewalled_surfaces_blocked_case_and_whitespace(self) -> None:
        res = MOD.evaluate_studio_governance(
            l1_bytes=7083,
            design_skills_entries=33,
            requested_surfaces=["  CURL_PIPE_SH_TOFU\t", " MuseTalk "],
            vram_peak_mib=2048,
        )
        self.assertFalse(res["ok"])
        self.assertEqual(res["blocked_surfaces"], ["curl_pipe_sh_tofu", "musetalk"])

    def test_budget_and_vram_overflow_rejected(self) -> None:
        res = MOD.evaluate_studio_governance(
            l1_bytes=7090,
            design_skills_entries=101,
            requested_surfaces=[],
            vram_peak_mib=4800,
        )
        self.assertFalse(res["ok"])
        self.assertFalse(res["l1_budget_ok"])
        self.assertFalse(res["archive_cap_ok"])
        self.assertFalse(res["vram_ok"])

    def test_bool_rejected_in_evaluate_studio_governance(self) -> None:
        res = MOD.evaluate_studio_governance(
            l1_bytes=True,
            design_skills_entries=True,
            requested_surfaces=[],
            vram_peak_mib=False,
        )
        self.assertFalse(res["ok"])
        self.assertFalse(res["l1_budget_ok"])
        self.assertFalse(res["archive_cap_ok"])
        self.assertFalse(res["vram_ok"])

    def test_bare_str_bytes_rejected_and_rule_count_deduped(self) -> None:
        for bad in ("musetalk", b"musetalk", bytearray(b"musetalk")):
            with self.assertRaises(TypeError):
                MOD.evaluate_studio_governance(
                    l1_bytes=7083,
                    design_skills_entries=33,
                    requested_surfaces=bad,  # type: ignore[arg-type]
                    vram_peak_mib=2048,
                )
            with self.assertRaises(TypeError):
                MOD.evaluate_studio_governance(
                    l1_bytes=7083,
                    design_skills_entries=33,
                    requested_surfaces=[],
                    vram_peak_mib=2048,
                    active_rules=bad,  # type: ignore[arg-type]
                )
        res = MOD.evaluate_studio_governance(
            l1_bytes=7083,
            design_skills_entries=33,
            requested_surfaces=[],
            vram_peak_mib=2048,
            active_rules=list(MOD.THIRTY_PRERENDER_RULES) + ["PopIn", "PopIn"],
        )
        self.assertTrue(res["ok"])
        self.assertEqual(res["rule_count"], 30)


if __name__ == "__main__":
    unittest.main()
