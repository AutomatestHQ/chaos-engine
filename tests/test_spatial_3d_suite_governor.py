#!/usr/bin/env python3
"""Unit tests for Chaos3D-Pipe governor, SPDX/Blender firewall, CSG breaker, and early-cutoff CAS."""
from __future__ import annotations

import importlib.util
import math
from pathlib import Path
import sys
import unittest

_MOD_PATH = Path(__file__).resolve().parents[1] / "addons/design-skills/scripts/spatial_3d_suite_governor.py"
_SPEC = importlib.util.spec_from_file_location("spatial_3d_suite_governor", _MOD_PATH)
assert _SPEC and _SPEC.loader
gov = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = gov
try:
    _SPEC.loader.exec_module(gov)
except BaseException:
    sys.modules.pop(_SPEC.name, None)
    raise


class Spatial3dSuiteGovernorTests(unittest.TestCase):
    def test_spdx_and_blender_provenance_firewall(self) -> None:
        for blocked in (
            "wrong-nebula/sculta",
            "https://github.com/wrong-nebula/sculta.git",
            "https://github.com/wrong-nebula%2Fsculta",
            "wrong-nebula%25252525252Fsculta",
            "wrong-nebula\\sculta",
            "wrong-nebula/sculta:latest",
            "ghcr.io/wrong-nebula/sculta:v0.5.1",
            "wrong-nebula/sculta=0.5.1",
            "wrong-nebula/sculta;foo",
            "@wrong-nebula/sculta",
            "wrong-nebula/sculta v0.5.1",
            "wrong-nebula/sculta@0.5.1",
            "wrong-nebula/jolteon",
            "wrong-nebula/bonedry",
            "wrong-nebula/rootcause",
            "Sculpta/bobseq",
            "https://sculta.cc",
            "sculta-3d",
            "sculta-3d:0.4.7",
            "sculta-3d==0.4.7",
            "npm:sculta-3d@0.4.7",
        ):
            with self.assertRaises(gov.SpatialPolicyViolationError, msg=blocked):
                gov.audit_dependency_provenance(blocked)
        for bad_spdx in ("AGPL-3.0-only", "GPL-3.0-or-later", "CC-BY-NC-4.0", "NOASSERTION"):
            with self.assertRaises(gov.SpatialPolicyViolationError):
                gov.audit_dependency_provenance("some-org/some-cad", bad_spdx)
        # Relicensed ledger counterpart must still be rejected.
        with self.assertRaises(gov.SpatialPolicyViolationError):
            gov.audit_dependency_provenance("elalish/manifold", "GPL-3.0-or-later")
        res = gov.audit_dependency_provenance("elalish/manifold", "Apache-2.0")
        self.assertTrue(res["ok"])
        self.assertEqual(res["spdx"], "Apache-2.0")
        unk = gov.audit_dependency_provenance("some-org/custom-mesh")
        self.assertEqual(unk["spdx"], "UNSPECIFIED")

    def test_csg_complexity_bomb_circuit_breaker_issue_459(self) -> None:
        safe_dsl = "_cutter = cyl(0.5, 1.0, segs=24) # inline comment union(x)\nplate = box(4, 2, 0.4) | cut(_cutter)"
        est = gov.estimate_csg_complexity(safe_dsl)
        self.assertTrue(est.within_budget)
        self.assertEqual(est.boolean_ops, 1)
        self.assertEqual(gov.filter_exportable_scene_bindings(safe_dsl), ["plate"])

        # Equality comparisons ('==') must not look like bindings or clear seg tracking.
        self.assertEqual(gov.filter_exportable_scene_bindings("foo == bar"), [])

        # Unclosed quotes must fail closed instead of swallowing subsequent statements.
        with self.assertRaises(gov.SpatialPolicyViolationError) as ctx_unclosed:
            gov.estimate_csg_complexity('x = "unclosed\n' + "a=1\n" * 20, max_statements=5)
        self.assertEqual(ctx_unclosed.exception.code, "CSG_UNTERMINATED_STRING")
        with self.assertRaises(gov.SpatialPolicyViolationError):
            gov.filter_exportable_scene_bindings('_priv = "unclosed\npublic_obj = box(1,1,1)')

        # Quoted '#' and ';' must not bypass comment/statement parsing.
        quoted_svg = 'a = extrude_svg_plate("<svg>#x;evil=1</svg>", 1)'
        self.assertEqual(gov.filter_exportable_scene_bindings(quoted_svg), ["a"])
        quoted_bomb = 'a = extrude_svg_plate("#", 1) ' + "| union(cyl(1,1,segs=96)) " * 30
        with self.assertRaises(gov.SpatialPolicyViolationError) as ctx_q:
            gov.estimate_csg_complexity(quoted_bomb, max_work_units=1000)
        self.assertEqual(ctx_q.exception.code, "CSG_COMPLEXITY_BOMB_BLOCKED")

        # Case-insensitive boolean ops, huge seg literals, and extreme non-boolean primitive cap.
        with self.assertRaises(gov.SpatialPolicyViolationError):
            gov.estimate_csg_complexity("cyl(1,1,segs=96) | UNION(cyl(1,1,segs=96))", max_work_units=1000)
        with self.assertRaises(gov.SpatialPolicyViolationError):
            gov.estimate_csg_complexity("cyl(2,4,segs=10000)", max_work_units=1000)
        with self.assertRaises(gov.SpatialPolicyViolationError) as ctx_digits:
            gov.estimate_csg_complexity("cyl(1,1,segs=" + "9" * 5000 + ")")
        self.assertEqual(ctx_digits.exception.code, "CSG_COMPLEXITY_BOMB_BLOCKED")

        # Single non-boolean segs=96 cylinder passes default 24M cap (#1334 parity).
        single_96 = gov.estimate_csg_complexity("cyl(2.0, 4.0, segs=96)")
        self.assertTrue(single_96.within_budget)

        bomb_lines = ["base = cyl(2.0, 4.0, segs=96)"]
        for idx in range(28):
            bomb_lines.append(f"base = base | union(cyl(1.0, 2.0, segs=96)) | cut(cyl(0.4, 2.0, segs=96)) # {idx}")
        with self.assertRaises(gov.SpatialPolicyViolationError) as ctx:
            gov.estimate_csg_complexity("\n".join(bomb_lines), max_work_units=10_000_000)
        self.assertEqual(ctx.exception.code, "CSG_COMPLEXITY_BOMB_BLOCKED")

        # Variable-propagated segs=96 without repeating segs= on subsequent lines.
        chained = ["_hi = cyl(2.0, 4.0, segs=96)", "acc = box(4, 4, 1)"]
        for _ in range(25):
            chained.append("acc = acc | union(_hi) | cut(_hi)")
        with self.assertRaises(gov.SpatialPolicyViolationError) as ctx2:
            gov.estimate_csg_complexity("\n".join(chained), max_work_units=10_000_000)
        self.assertEqual(ctx2.exception.code, "CSG_COMPLEXITY_BOMB_BLOCKED")

        # Reassignment drops stale high seg count (no 1.35x compounding on line 3).
        reset_dsl = "acc = cyl(1, 1, segs=96)\nacc = box(1, 1, 1)\nacc = acc | union(box(1, 1, 1))"
        reset_est = gov.estimate_csg_complexity(reset_dsl, max_work_units=100_000_000)
        self.assertTrue(reset_est.within_budget)
        self.assertEqual(reset_est.estimated_vertices, 4608 + 24 + 24)

    def test_compact_spec_gbnf_and_zero_token_critique(self) -> None:
        spec_txt = gov.render_compact_spec("assertions")
        self.assertLessEqual((len(spec_txt) + 3) // 4, gov.MAX_SPEC_TOKENS_APPROX)
        with self.assertRaises(ValueError):
            gov.render_compact_spec("nonexistent_topic")
        with self.assertRaises(ValueError):
            gov.render_compact_spec("")
        gbnf = gov.compile_chaos3d_gbnf()
        self.assertIn('"top_rim"', gbnf)
        self.assertIn('"WT == ok"', gbnf)

        rc_ok, txt_ok = gov.evaluate_strict_critique(
            watertight=True, non_manifold_edges=0, boolean_approximate=False
        )
        self.assertEqual(rc_ok, 0)
        self.assertEqual(txt_ok, "")

        rc_taint, txt_taint = gov.evaluate_strict_critique(
            watertight=True, non_manifold_edges=0, boolean_approximate=True, strict=True
        )
        self.assertEqual(rc_taint, 3)
        self.assertIn("TAINT=boolean_approximate", txt_taint)

        for bad_nm in (-1, math.nan, True, 1.5):
            with self.assertRaises(ValueError):
                gov.evaluate_strict_critique(
                    watertight=True, non_manifold_edges=bad_nm, boolean_approximate=False  # type: ignore[arg-type]
                )

    def test_early_cutoff_cas_aba_cosmetic_cutoff_and_no_aliasing(self) -> None:
        dag = {"mesh": [], "uv_pack": ["mesh", "mesh"], "turntable": ["uv_pack"]}
        waves = gov.EarlyCutoffCasPlanner.topological_waves(dag)
        self.assertEqual(waves, [["mesh"], ["uv_pack"], ["turntable"]])

        planner = gov.EarlyCutoffCasPlanner()
        calls: list[str] = []

        def compute(node: str, params: dict[str, object], deps: dict[str, object]) -> dict[str, object]:
            calls.append(node)
            if node == "mesh":
                return {"geom": params["size"], "comment": params.get("comment", ""), "tags": [1]}
            if node == "uv_pack":
                m = deps["mesh"]
                assert isinstance(m, dict)
                return {"uv_geom": m["geom"]}
            u = deps["uv_pack"]
            assert isinstance(u, dict)
            return {"frames": 90, "uv_geom": u["uv_geom"]}

        def sem_key(node: str, res: dict[str, object]) -> object:
            return res["geom"] if node == "mesh" else res

        # Run A
        out_a = planner.execute_dag(dag, {"mesh": {"size": 4, "comment": "v1"}}, compute, sem_key)
        self.assertEqual(calls, ["mesh", "uv_pack", "turntable"])
        # Mutating returned payload must not poison CAS cache.
        out_a["mesh"]["tags"].append(999)
        # Cosmetic change on mesh keeps geom==4 -> early-cutoff skips uv_pack & turntable!
        calls.clear()
        out_a2 = planner.execute_dag(dag, {"mesh": {"size": 4, "comment": "v2"}}, compute, sem_key)
        self.assertEqual(calls, ["mesh"])
        self.assertEqual(out_a["turntable"], out_a2["turntable"])
        # Run B (real geometry change) -> all 3 run, then revert to A -> 0 executions (instant CAS hit)!
        calls.clear()
        planner.execute_dag(dag, {"mesh": {"size": 8, "comment": "v3"}}, compute, sem_key)
        self.assertEqual(len(calls), 3)
        calls.clear()
        out_a_hit = planner.execute_dag(dag, {"mesh": {"size": 4, "comment": "v1"}}, compute, sem_key)
        self.assertEqual(calls, [])
        self.assertEqual(out_a_hit["mesh"]["tags"], [1])

        with self.assertRaises(ValueError):
            gov.EarlyCutoffCasPlanner.topological_waves({"a": ["b"], "b": ["a"]})


if __name__ == "__main__":
    unittest.main()
