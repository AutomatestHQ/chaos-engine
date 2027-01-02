#!/usr/bin/env python3
"""Unit tests for Wave FGS 3DGS 23-target SPDX & shared-VRAM governor (#1597)."""
from __future__ import annotations

import math
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addons" / "design-skills" / "scripts"))
import fgs_cleanroom_3dgs_spdx_governor as mod  # noqa: E402


class TestFgsCleanroom3dgsSpdxGovernor(unittest.TestCase):
    def test_all_blocked_targets_return_fgs002(self) -> None:
        for comp in mod.BLOCKED:
            res = mod.eval_spdx(comp)
            self.assertFalse(res["ok"], comp)
            self.assertEqual(res["code"], "FGS002", comp)

    def test_allowed_targets_notice_and_gpu_gates(self) -> None:
        self.assertEqual(mod.eval_spdx("flame-2023-open", notice=True), {"ok": True, "status": "ALLOW_NOTICE"})
        self.assertEqual(mod.eval_spdx("flame-2023-open", notice=False), {"ok": False, "code": "FGS004"})
        self.assertEqual(mod.eval_spdx("gsplat@1.5.3"), {"ok": True, "status": "ALLOW"})
        self.assertEqual(mod.eval_spdx("a2f-v3@b74132732fd9", gpu_available=True), {"ok": True, "status": "ALLOW_GPU_ONLY"})
        self.assertEqual(mod.eval_spdx("a2f-v3@b74132732fd9", gpu_available=False), {"ok": False, "code": "FGS005"})
        self.assertEqual(mod.eval_spdx("gsplat@1.5.3", l1=mod.L1_CAP + 1), {"ok": False, "code": "FGS001"})
        self.assertEqual(mod.eval_spdx("unknown-component"), {"ok": False, "code": "FGS003"})

    def test_slug_and_invisible_char_evasion_blocked(self) -> None:
        self.assertEqual(mod.eval_spdx("FLAME_CLASSIC")["code"], "FGS002")
        self.assertEqual(mod.eval_spdx("flame\u200b-classic")["code"], "FGS002")
        self.assertEqual(mod.eval_spdx("flame\u2060 classic")["code"], "FGS002")
        self.assertEqual(mod.eval_spdx("classic_flame")["code"], "FGS002")
        self.assertEqual(mod.eval_spdx("diff_gaussian_rasterization")["code"], "FGS002")
        self.assertEqual(mod.eval_spdx("FLAME_2023_OPEN", notice=True)["ok"], True)
        self.assertEqual(mod.eval_spdx("gsplat@1.5.3\x00")["code"], "FGS003")
        self.assertEqual(mod.eval_spdx("")["code"], "FGS003")

    def test_type_and_batch_sequence_guards(self) -> None:
        with self.assertRaises(ValueError):
            mod.eval_spdx("gsplat@1.5.3", l1=True)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            mod.eval_spdx("gsplat@1.5.3", notice="yes")  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            mod.eval_spdx_batch("gsplat@1.5.3")
        with self.assertRaises(TypeError):
            mod.eval_spdx_batch(b"gsplat@1.5.3")  # type: ignore[arg-type]
        batch = mod.eval_spdx_batch(["gsplat@1.5.3", "ict-facekit"])
        self.assertTrue(batch["ok"])
        self.assertEqual(len(batch["results"]), 2)

    def test_shared_vram_budget_gate(self) -> None:
        ok = mod.audit_shared_vram_budget()
        self.assertTrue(ok["ok"], ok)
        self.assertGreater(ok["headroom_mib"], 0.0)
        bad = mod.audit_shared_vram_budget(
            torch_mib=600.0,
            a2f_cpu_onnx_mib=512.0,
            a2f_component="a2f-v3@b74132732fd9",
        )
        self.assertFalse(bad["ok"])
        self.assertIn("FGS006_TORCH_VRAM_CAP", bad["failures"])
        self.assertIn("FGS007_A2F_NONZERO_VRAM", bad["failures"])
        self.assertIn("FGS008_TOTAL_VRAM_OVERFLOW", bad["failures"])
        self.assertIn("FGS009_A2F_V3_BLOCKED_ON_SHARED_HOST", bad["failures"])
        with self.assertRaises(ValueError):
            mod.audit_shared_vram_budget(torch_mib=math.nan)
        with self.assertRaises(ValueError):
            mod.audit_shared_vram_budget(torch_mib=True)  # type: ignore[arg-type]

        # R1 P0 #3: fail-closed a2f_component validation (NUL, None, v3 alias, blocked component)
        for bad_comp in ("a2f-v3@b74132732fd9\x00", None, "", "a2f-v3.0", "a2e-v2.2@ce1358310179"):
            res = mod.audit_shared_vram_budget(a2f_component=bad_comp)  # type: ignore[arg-type]
            self.assertFalse(res["ok"], f"expected failure for {bad_comp!r}: {res}")


if __name__ == "__main__":
    unittest.main()
