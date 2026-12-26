import importlib.util
import os
import pathlib
import sys
import unittest
from unittest import mock

MOD_PATH = pathlib.Path(__file__).resolve().parents[2] / "addons" / "ontology-observability" / "scripts" / "ontology_rca_ctl.py"
_SPEC = importlib.util.spec_from_file_location("ontology_rca_ctl", MOD_PATH)
assert _SPEC and _SPEC.loader
ctl = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = ctl
_SPEC.loader.exec_module(ctl)


class TestOntologyObservabilityAddon(unittest.TestCase):
    def test_fourteen_namespaces(self) -> None:
        self.assertEqual(len(ctl.NAMESPACES), 14)

    def test_shacl_lite_rejects_generic_service_and_string_confidence(self) -> None:
        bad_type = ctl.Quad("q1", "ops:a", "ops:rel", "ops:b", "g:1", 10, 10, 10, entity_type="Service")
        with self.assertRaises(ctl.ShaclLiteViolation):
            ctl.validate_quad(bad_type)
        bad_conf = ctl.Quad("q2", "ops:a", "ops:rel", "ops:b", "g:1", 10, 10, 10, confidence="0.92")  # type: ignore[arg-type]
        with self.assertRaises(ctl.ShaclLiteViolation):
            ctl.validate_quad(bad_conf)
        bool_conf = ctl.Quad("q2b", "ops:a", "ops:rel", "ops:b", "g:1", 10, 10, 10, confidence=True)  # type: ignore[arg-type]
        with self.assertRaises(ctl.ShaclLiteViolation):
            ctl.validate_quad(bool_conf)
        inverted = ctl.Quad("q2c", "ops:a", "ops:rel", "ops:b", "g:1", 20, 10, 30)
        with self.assertRaises(ctl.ShaclLiteViolation):
            ctl.validate_quad(inverted)
        bad_subj = ctl.Quad("q2d", "evil:a", "ops:rel", "ops:b", "g:1", 10, 10, 10)
        with self.assertRaises(ctl.ShaclLiteViolation):
            ctl.validate_quad(bad_subj)
        bad_id = ctl.Quad("q1\nops:evil ops:pwn 1 . #", "ops:a", "ops:rel", "ops:b", "g:1", 10, 10, 10)
        with self.assertRaises(ctl.ShaclLiteViolation):
            ctl.validate_quad(bad_id)
        bad_obj = ctl.Quad("q2e", "ops:a", "ops:rel", {"k": "v"}, "g:1", 10, 10, 10)
        with self.assertRaises(ctl.ShaclLiteViolation):
            ctl.validate_quad(bad_obj)
        nan_obj = ctl.Quad("q2f", "ops:a", "ops:rel", float("nan"), "g:1", 10, 10, 10)
        with self.assertRaises(ctl.ShaclLiteViolation):
            ctl.validate_quad(nan_obj)
        trailing_dot = ctl.Quad("q2g", "ops:a.", "ops:rel", "ops:b.", "g:1", 10, 10, 10)
        with self.assertRaises(ctl.ShaclLiteViolation):
            ctl.validate_quad(trailing_dot)
        lone_surrogate = ctl.Quad("q2h", "ops:a", "ops:rel", "\ud800", "g:1", 10, 10, 10)
        with self.assertRaises(ctl.ShaclLiteViolation):
            ctl.validate_quad(lone_surrogate)

    def test_shacl_lite_degree_cap(self) -> None:
        q = ctl.Quad("q3", "ops:a", "ops:rel", "ops:b", "g:1", 10, 10, 10)
        with self.assertRaises(ctl.ShaclLiteViolation):
            ctl.validate_quad(q, out_degree=ctl.DEFAULT_MAX_DEGREE)

    def test_bitemporal_anti_leakage_and_canary(self) -> None:
        store = ctl.BiTemporalQuadStore()
        store.add(ctl.Quad("early", "ops:a", "chg:deploy", "v1", "g:1", 100, 100, 100))
        store.add(ctl.Quad("late", "ops:a", "chg:deploy", "v2", "g:1", 100, 100, 101))
        store.add(ctl.Quad("msg", "ops:a", "log:note", "error:timeout", "g:1", 100, 100, 100))
        snap = store.query_as_of(100, plant_canary=True)
        self.assertEqual([q.quad_id for q in snap], ["early", "msg"])
        ttl = store.to_turtle(t0_ms=100)
        self.assertIn("@prefix ops:", ttl)
        self.assertIn('"error:timeout"', ttl)
        self.assertNotIn("id=late", ttl)
        with self.assertRaises(ctl.ShaclLiteViolation):
            store.query_as_of(True)  # type: ignore[arg-type]
        with self.assertRaises(ctl.ShaclLiteViolation):
            store.query_as_of(100.5)  # type: ignore[arg-type]

    def test_bitemporal_catalog_and_unregistered_quarantine(self) -> None:
        catalog = [{"canonical_id": "ops:api_v1", "aliases": ["old-api"], "entity_type": "ops:Application", "valid_from_ms": 0, "valid_to_ms": 500}]
        self.assertEqual(ctl.resolve_bitemporal_entity("old-api", 200, catalog), ("ops:api_v1", "ops:Application"))
        cid, etype = ctl.resolve_bitemporal_entity("old-api", 600, catalog)
        self.assertEqual(etype, "ops:UnregisteredCandidate")
        self.assertTrue(cid.startswith("ops:unregistered:"))
        c1, _ = ctl.resolve_bitemporal_entity("a-b", 200, catalog)
        c2, _ = ctl.resolve_bitemporal_entity("a.b", 200, catalog)
        self.assertNotEqual(c1, c2)
        with self.assertRaises(ctl.ShaclLiteViolation):
            ctl.resolve_bitemporal_entity("bad", 200, [{"canonical_id": "ops:x", "aliases": ["bad"], "entity_type": "Service"}])

    def test_mad_zscore_flat_baseline_no_explosion(self) -> None:
        z = ctl.mad_zscore(1.0, [1.0, 1.0, 1.0, 1.0], sigma_floor=0.1)
        self.assertEqual(z, 0.0)
        z_spike = ctl.mad_zscore(2.0, [1.0, 1.0, 1.0, 1.0], sigma_floor=0.1)
        self.assertAlmostEqual(z_spike, 10.0)
        with self.assertRaises(ValueError):
            ctl.mad_zscore(1.0, [1.0], sigma_floor=0.0)
        with self.assertRaises(ValueError):
            ctl.mad_zscore(1.0, [1.0], sigma_floor=True)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            ctl.mad_zscore(float("nan"), [1.0])

    def test_five_layer_ladder_and_specialist_gate(self) -> None:
        catalog = [{"canonical_id": "ops:api", "aliases": ["api"], "entity_type": "ops:Application", "valid_from_ms": 0, "valid_to_ms": 99999999}]
        changes = [
            {"evidence_id": "e1", "entity_id": "ops:api", "available_ms": 21_500_000, "metric_value": 5.0, "baseline": [1.0, 1.1, 0.9]},
            {"evidence_id": "e2", "entity_id": "ops:api", "available_ms": 21_490_000, "metric_value": 4.9, "baseline": [1.0, 1.1, 0.9]},
            {"evidence_id": "slow", "entity_id": "ops:api", "available_ms": 20_000_000, "metric_value": 4.0, "baseline": [1.0, 1.1, 0.9]},
            {"evidence_id": "stale", "entity_id": "ops:api", "available_ms": 0, "metric_value": 9.0, "baseline": [1.0, 1.1, 0.9]},
        ]
        ranked = ctl.run_five_layer_ladder("error on api ghost-svc", 21_600_001, catalog, {"ops:api": "own:sre"}, changes)
        self.assertEqual([r["evidence_id"] for r in ranked], ["e1", "e2", "slow"])
        self.assertEqual(ranked[2]["horizon"], "slow_6h")
        bundle = ctl.build_fact_bundle_and_gate(ranked)
        self.assertEqual(bundle["mode"], "specialist_escalation")
        self.assertEqual(bundle["max_rounds"], 3)
        single = ctl.build_fact_bundle_and_gate([{"evidence_id": "e1", "score": 0.8}, {"evidence_id": "e2", "score": 0.2}])
        self.assertEqual(single["mode"], "single_shot_bundle")
        with self.assertRaises(ValueError):
            ctl.build_fact_bundle_and_gate([{"evidence_id": "e1", "score": float("nan")}])
        with self.assertRaises(ctl.ShaclLiteViolation):
            ctl.run_five_layer_ladder(
                "api",
                200,
                catalog,
                {"ops:api": "own:sre"},
                [{"evidence_id": "inv", "entity_id": "ops:api", "occurred_ms": 999, "ingested_ms": 999, "available_ms": 100, "metric_value": 2.0, "baseline": [1.0]}],
            )
        with self.assertRaisesRegex(PermissionError, "PROPOSED_REMEDIATION_EXECUTION_FORBIDDEN"):
            ctl.build_fact_bundle_and_gate(ranked, execute_remediation=True)
        ok, bad = ctl.verify_closed_world_citations(["e1", "ghost"], bundle["allowed_evidence_ids"])
        self.assertFalse(ok)
        self.assertEqual(bad, ["ghost"])

    def test_laplace_flywheel_with_rejection_penalty(self) -> None:
        clean = ctl.laplace_flywheel_lift(confirmed=4, total_changes=10, base_rate=0.2, rejected_count=0)
        penalized = ctl.laplace_flywheel_lift(confirmed=4, total_changes=10, base_rate=0.2, rejected_count=4)
        self.assertGreater(clean, penalized)
        for bad_kwargs in (
            dict(confirmed=11, total_changes=10, base_rate=0.2),
            dict(confirmed=-1, total_changes=10, base_rate=0.2),
            dict(confirmed=0, total_changes=0, base_rate=0.2, alpha=0.0),
            dict(confirmed=1, total_changes=2, base_rate=float("nan")),
            dict(confirmed=1, total_changes=2, base_rate=1.5),
        ):
            with self.assertRaises((ValueError, ctl.ShaclLiteViolation)):
                ctl.laplace_flywheel_lift(**bad_kwargs)

    def test_semver_compat_and_holm_bonferroni(self) -> None:
        breaking = ctl.check_ontology_semver_compat({"ops:a": "xsd:int", "ops:b": "xsd:string"}, {"ops:a": "xsd:float"})
        self.assertIn("REMOVED_PREDICATE:ops:b", breaking)
        self.assertIn("CHANGED_RANGE:ops:a:xsd:int->xsd:float", breaking)
        digest, rej = ctl.holm_bonferroni([0.04, 0.01, 0.50], alpha=0.05)
        self.assertEqual(len(digest), 64)
        self.assertEqual(rej, [False, True, False])
        self.assertEqual(ctl.holm_bonferroni([], alpha=0.05)[1], [])
        for bad_p, bad_a in (([1.2], 0.05), ([float("nan")], 0.05), ([0.01], 2.0), ([0.01], float("nan")), ([0.01], True)):
            with self.assertRaises(ValueError):
                ctl.holm_bonferroni(bad_p, alpha=bad_a)  # type: ignore[arg-type]

    def test_provenance_firewall_blocks_forbidden_deps_keys_and_licenses(self) -> None:
        ctl.check_provenance_firewall(MOD_PATH.read_text(encoding="utf-8"), env={}, upstream_spdx="MIT")
        ctl.check_provenance_firewall(upstream_spdx="LGPL-3.0")
        for bad_src in (
            "import rdflib\n",
            '__import__("rdflib")\n',
            '__import__(name="rdflib")\n',
            'import importlib\nimportlib.import_module("duckdb")\n',
            'import importlib\nimportlib.import_module(name="duckdb")\n',
        ):
            with self.assertRaisesRegex(ctl.ProvenanceFirewallError, "FORBIDDEN_EXTERNAL_DEP"):
                ctl.check_provenance_firewall(bad_src)
        with self.assertRaisesRegex(ctl.ProvenanceFirewallError, "FORBIDDEN_CLOUD_ENV_KEY:ANTHROPIC_API_KEY"):
            ctl.check_provenance_firewall(env={"ANTHROPIC_API_KEY": "placeholder"})
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "placeholder"}, clear=False):
            with self.assertRaisesRegex(ctl.ProvenanceFirewallError, "FORBIDDEN_CLOUD_ENV_KEY:ANTHROPIC_API_KEY"):
                ctl.main(["--self-check"])
        for bad_spdx in ("NOASSERTION", "NONE", "UNLICENSED", "AGPL-3.0-only", "GPLv3-only", "GPL-3", "GPL-2", "GPLv1", "GPL-2.0-only", "SSPL-1.0", "CC-BY-NC-4.0", "Proprietary"):
            with self.assertRaisesRegex(ctl.ProvenanceFirewallError, "UPSTREAM_LICENSE_FIREWALL_BLOCKED"):
                ctl.check_provenance_firewall(upstream_spdx=bad_spdx)


if __name__ == "__main__":
    unittest.main()
