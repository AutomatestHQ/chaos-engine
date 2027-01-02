import importlib.util
from pathlib import Path
import sys
import unittest

_MOD_PATH = Path(__file__).resolve().parents[1] / "addons" / "design-skills" / "scripts" / "shotcraft_recipe_workbench_and_dsh_governor.py"
_SPEC = importlib.util.spec_from_file_location("shotcraft_recipe_workbench_and_dsh_governor", _MOD_PATH)
assert _SPEC and _SPEC.loader
mod = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = mod
_SPEC.loader.exec_module(mod)


class TestShotcraftRecipeWorkbenchAndDshGovernor(unittest.TestCase):
    def test_valid_deterministic_recipe_passes(self) -> None:
        res = mod.validate_shot_recipe({
            "id": "SC-CAM-01",
            "category": "Camera",
            "f_in": 10,
            "f_dur": 60,
            "source_code": "const t = Math.min(1, Math.max(0, (f - 10) / 59));",
            "enter_ms": 240,
            "exit_ms": 180,
            "bezier": (0.22, 1.0, 0.36, 1.0),
        })
        self.assertTrue(res["ok"])
        self.assertEqual(res["t_start"], 0.0)
        self.assertEqual(res["t_end"], 1.0)

    def test_rejects_nondeterministic_and_bounce(self) -> None:
        res = mod.validate_shot_recipe({
            "id": "SC-BAD-01",
            "category": "Typography",
            "f_in": 0,
            "f_dur": 30,
            "source_code": "const x = Math\u200b.random(); requestAnimationFrame(cb); @keyframes spin {}",
            "enter_ms": 200,
            "exit_ms": 190,
            "bezier": (0.2, 1.25, 0.4, -0.1),
        })
        self.assertFalse(res["ok"])
        self.assertGreaterEqual(len(res["errors"]), 5)

    def test_speed_ramp_solver_monotonic_no_tsx_mutation(self) -> None:
        res = mod.solve_speed_ramp_overrides([
            {"speed": 0.5, "mutate_tsx": False},
            {"speed": 2.0, "mutate_tsx": False},
            {"speed": 1.0, "mutate_tsx": False},
        ], samples_per_segment=8)
        self.assertTrue(res["ok"])
        self.assertTrue(res["monotonic"])
        self.assertFalse(res["source_tsx_mutated"])
        self.assertEqual(res["tau_start"], 0.0)
        self.assertAlmostEqual(res["tau_end"], 1.0)

    def test_speed_ramp_rejects_tsx_mutation_and_out_of_bounds(self) -> None:
        res = mod.solve_speed_ramp_overrides([
            {"speed": 5.0, "mutate_tsx": True},
        ])
        self.assertFalse(res["ok"])
        self.assertEqual(len(res["errors"]), 2)
        bad_bound = mod.solve_speed_ramp_overrides([{"speed": 1.0}], samples_per_segment=50_000)
        self.assertFalse(bad_bound["ok"])

    def test_spdx_and_supply_chain_firewall_compound_and_unicode(self) -> None:
        blocked = mod.evaluate_spdx_and_supply_chain_firewall({
            "name": "video-talkcraft",
            "spdx_license": "PolyForm-Noncommercial-1.0.0",
            "source_url": "https://mcp.hiapi.sh/mcp",
            "install_cmd": "npx skills add foo/bar",
            "unpinned_git_head": True,
        })
        self.assertFalse(blocked["allowed"])
        self.assertIn("blocked_license:POLYFORM-NONCOMMERCIAL-1.0.0", blocked["violations"])
        self.assertIn("blocked_supply_chain:mcp.hiapi.sh", blocked["violations"])
        self.assertIn("blocked_unpinned_git_head", blocked["violations"])

        dual = mod.evaluate_spdx_and_supply_chain_firewall({
            "name": "demo",
            "spdx_license": "MIT OR PolyForm\u200b-Noncommercial-1.0.0",
        })
        self.assertFalse(dual["allowed"])
        self.assertIn("blocked_license:POLYFORM-NONCOMMERCIAL-1.0.0", dual["violations"])

        lref = mod.evaluate_spdx_and_supply_chain_firewall({
            "name": "demo",
            "spdx_license": "MIT AND LicenseRef-Custom",
        })
        self.assertFalse(lref["allowed"])
        self.assertIn("blocked_license:LICENSEREF-CUSTOM", lref["violations"])

        ok = mod.evaluate_spdx_and_supply_chain_firewall({
            "name": "video-shotcraft",
            "spdx_license": "Apache-2.0",
            "source_url": "https://github.com/Vincentwei1021/video-shotcraft",
            "install_cmd": "git checkout 7c8f06b",
        })
        self.assertTrue(ok["allowed"])

    def test_dsh_host_doctor_gates(self) -> None:
        good = mod.audit_dsh_host_package(
            manifest={
                "schema": "dsh-package-v1",
                "apply_ctx_scoped": True,
                "pinned_commit_sha": "a" * 40,
            },
            python_executable_path="/home/alice/.venv/bin/python3",
            exit_code_probe=0,
            isolated_venv=True,
            added_l1_bytes=0,
        )
        self.assertTrue(good["healthy"])
        self.assertEqual(good["projected_l1_bytes"], 7083)

        bad = mod.audit_dsh_host_package(
            manifest={"schema": "legacy", "apply_ctx_scoped": "false", "pinned_commit_sha": "HEAD"},
            python_executable_path=r"C:\Users\x\AppData\Local\Microsoft\WindowsApps\python3.exe",
            exit_code_probe=9009,
            isolated_venv=False,
            added_l1_bytes=3000,
        )
        self.assertFalse(bad["healthy"])
        self.assertIn("windows_store_python_alias_detected", bad["issues"])
        self.assertIn("unisolated_pip_install_forbidden", bad["issues"])
        self.assertIn("missing_cordis_apply_ctx_boundary", bad["issues"])
        self.assertIn("l1_budget_exceeded:10083>9500", bad["issues"])
        # R1 hardening: DocumentRef:LicenseRef, Cc in corpus/source_code, invisible in python path, segment count cap
        dref = mod.evaluate_spdx_and_supply_chain_firewall({"name": "x", "spdx_license": "MIT OR DocumentRef-ext:LicenseRef-Prop"})
        self.assertFalse(dref["allowed"])
        ctrl_sc = mod.evaluate_spdx_and_supply_chain_firewall({"name": "x", "spdx_license": "MIT", "source_url": "https://mcp.hi\x07api.sh"})
        self.assertFalse(ctrl_sc["allowed"])
        ctrl_rec = mod.validate_shot_recipe({"id": "R1", "category": "Camera", "f_in": 0, "f_dur": 10, "source_code": "Math\x07.random()"})
        self.assertFalse(ctrl_rec["ok"])
        inv_py = mod.audit_dsh_host_package({"schema": "dsh-package-v1", "apply_ctx_scoped": True, "pinned_commit_sha": "a" * 40}, "C:\\Users\\x\\Microsoft\u200b\\WindowsApps\\python3.exe")
        self.assertFalse(inv_py["healthy"])
        too_many = mod.solve_speed_ramp_overrides([{"speed": 1.0}] * 10_001, samples_per_segment=2)
        self.assertFalse(too_many["ok"])


if __name__ == "__main__":
    unittest.main()
