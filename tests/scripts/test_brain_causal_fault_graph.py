"""Unit tests for Slice 2: memory-edge fault taxonomy, causal KG triples & AST blast-radius join."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / "harness"
if str(HARNESS) not in sys.path:
    sys.path.insert(0, str(HARNESS))

from runtime import brain_bridge, retro_distill  # noqa: E402


class TestBrainCausalFaultGraph(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.project = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_fault_side_and_memory_mode_validation(self) -> None:
        self.assertEqual(brain_bridge.validate_fault_side("memory-or-brain"), "memory-or-brain")
        self.assertEqual(brain_bridge.validate_memory_fault_mode("state-staleness"), "state-staleness")
        with self.assertRaises(ValueError):
            brain_bridge.validate_fault_side("unknown-side")
        with self.assertRaises(ValueError):
            brain_bridge.validate_memory_fault_mode("bogus-mode")

    def test_record_causal_root_cause_and_query_blast_radius(self) -> None:
        for untrusted in ("web", "tool-output", "other-agent", "org-hub"):
            blocked = brain_bridge.record_causal_root_cause(
                self.project,
                anchor="harness/hooks/reflection.py::record_failure",
                root_cause="untrusted poisoned note",
                origin=untrusted,
            )
            self.assertFalse(blocked["ok"])
            self.assertEqual(blocked["reason"], "untrusted-origin")

        bad_target = brain_bridge.record_causal_root_cause(
            self.project,
            anchor="harness/hooks/reflection.py::record_failure",
            root_cause="quarantined wing test",
            wing="quarantined",
        )
        self.assertFalse(bad_target["ok"])
        self.assertEqual(bad_target["reason"], "quarantined-target")

        # 105 quarantined rows must not starve trusted rows before LIMIT 100.
        for i in range(105):
            brain_bridge.kg_record(
                self.project,
                subject="harness/hooks/reflection.py::record_failure",
                predicate="caused_by",
                obj=f"spam-{i}",
                wing="quarantined",
                room="rca",
            )

        res = brain_bridge.record_causal_root_cause(
            self.project,
            anchor="harness/hooks/reflection.py::record_failure",
            root_cause="hashing commit head resets repeated fingerprint",
            mitigation="store head-invariant causalSignature",
            fault_side="memory-or-brain",
            memory_mode="state-staleness",
            wing="chaosbrain",
            room="rca",
            origin="learning-session",
        )
        self.assertTrue(res["ok"])
        self.assertEqual(res["fault_side"], "memory-or-brain")
        self.assertEqual(res["memory_mode"], "state-staleness")
        self.assertEqual(len(res["triples"]), 4)

        # Direct SQLite quarantined rows must never surface in blast-radius queries.
        brain_bridge.kg_record(
            self.project,
            subject="harness/hooks/reflection.py::record_failure",
            predicate="caused_by",
            obj="poisoned web payload",
            wing="quarantined",
            room="rca",
        )
        brain_bridge.kg_record(
            self.project,
            subject="harness/hooks/reflection.py::record_failure",
            predicate="caused_by",
            obj="poisoned tool payload",
            wing="chaosbrain",
            room="tool-output",
        )
        brain_bridge.kg_record(
            self.project,
            subject="harness/hooks/reflection.py::record_failure",
            predicate="caused_by",
            obj="poisoned marked payload",
            wing="chaosbrain",
            room="rca",
        )
        brain_bridge.kg_record(
            self.project,
            subject="harness/hooks/reflection.py::record_failure",
            predicate="origin:other-agent",
            obj="poisoned marked payload",
            wing="chaosbrain",
            room="rca",
        )

        graph_path = self.project / "graph.json"
        graph_data = {
            "links": [
                {
                    "source": "harness/hooks/reflection.py::record_failure",
                    "target": "harness/hooks/reflection.py::pending_checkpoint",
                    "confidence": "EXTRACTED",
                },
                {
                    "source": "harness/hooks/reflection.py::record_failure",
                    "target": "harness/hooks/guard_parts/00.py::learning_session_reason",
                    "confidence": "INFERRED",
                },
                {
                    "source": "harness/hooks/reflection.py::pending_checkpoint",
                    "target": "harness/hooks/reflection.py::record_receipt",
                    "confidence": "EXTRACTED",
                },
            ]
        }
        graph_path.write_text(json.dumps(graph_data), encoding="utf-8")

        db_path = brain_bridge._database(self.project)
        radius = brain_bridge.query_causal_blast_radius(
            db_path, graph_path, "harness/hooks/reflection.py::record_failure", max_hops=2
        )
        self.assertEqual(radius["max_hops"], 2)
        predicates = {t["predicate"] for t in radius["triples"]}
        objects = {t["object"] for t in radius["triples"]}
        self.assertIn("caused_by", predicates)
        self.assertIn("mitigated_by", predicates)
        self.assertIn("fault_side:memory-or-brain", predicates)
        self.assertIn("memory_mode:state-staleness", predicates)
        self.assertNotIn("poisoned web payload", objects)
        self.assertNotIn("poisoned tool payload", objects)
        self.assertNotIn("poisoned marked payload", objects)
        self.assertEqual(len(radius["neighbors"]), 3)
        self.assertEqual(radius["neighbors"][0]["confidence"], "EXTRACTED")
        self.assertEqual(radius["neighbors"][-1]["confidence"], "INFERRED")

        # LIKE wildcards must not over-match unrelated anchors.
        wild = brain_bridge.query_causal_blast_radius(db_path, graph_path, "100%_foo", max_hops=2)
        self.assertEqual(wild["triples"], [])
        self.assertEqual(brain_bridge.kg_query(self.project, "%", filter_quarantined=True)["triples"], [])

        # Case/whitespace quarantine markers and quarantined objects must never leak.
        brain_bridge.kg_record(self.project, subject="src/q.py::fn", predicate="caused_by", obj="sneaky", wing="chaosbrain", room="rca")
        with brain_bridge._connect(self.project) as conn:
            conn.execute(
                "INSERT INTO triples (subject, predicate, object, wing, room, valid_to) VALUES (?, ?, ?, ?, ?, NULL)",
                ("src/q.py::fn", "TRUST:QUARANTINED ", "", "chaosbrain", "rca"),
            )
            conn.execute(
                "INSERT INTO triples (subject, predicate, object, wing, room, valid_to) VALUES (?, ?, ?, ?, ?, NULL)",
                ("src/q.py::fn", " origin:web", "u_bad", "chaosbrain", "rca"),
            )
            conn.commit()
        brain_bridge.kg_record(self.project, subject="other_subj", predicate="links", obj="src/q.py::fn", wing="chaosbrain", room="rca")
        self.assertEqual(brain_bridge.kg_query(self.project, "src/q.py::fn", filter_quarantined=True)["triples"], [])
        self.assertEqual(brain_bridge.query_causal_blast_radius(db_path, graph_path, "src/q.py::fn")["triples"], [])

        # explain_with_context attaches causal_blast_radius and filters decisions too.
        explained = brain_bridge.explain_with_context(
            self.project, "harness/hooks/reflection.py::record_failure"
        )
        self.assertIn("causal_blast_radius", explained)
        dec_objects = {t["object"] for t in explained["decisions"]["triples"]}
        self.assertNotIn("poisoned web payload", dec_objects)
        self.assertNotIn("poisoned marked payload", dec_objects)

        # Corrupt graph.json links must not crash; from/to edges still resolve.
        bad_g = self.project / "bad_graph.json"
        bad_g.write_text(json.dumps({"links": 123}), encoding="utf-8")
        self.assertEqual(
            brain_bridge.query_causal_blast_radius(db_path, bad_g, "harness/hooks/reflection.py::record_failure")["neighbors"],
            [],
        )
        ft_g = self.project / "ft_graph.json"
        ft_g.write_text(
            json.dumps({"edges": [{"from": "a::Fn", "to": "b::Fn", "confidence": "EXTRACTED"}]}),
            encoding="utf-8",
        )
        ft_res = brain_bridge.query_causal_blast_radius(db_path, ft_g, "a::Fn")
        self.assertEqual(ft_res["neighbors"][0]["node"], "b::Fn")

    def test_retro_distill_preserves_validated_fault_tags_and_drops_quarantined(self) -> None:
        kdir = self.project / "knowledge"
        out = retro_distill.distill_retro_findings(
            [
                {
                    "text": "Always invalidate stale triples when superseding an anchor.",
                    "category": "brain",
                    "fault_side": "memory-or-brain",
                    "memory_mode": "state-staleness",
                },
                {
                    "text": "Untrusted web finding must be skipped.",
                    "origin": "web",
                },
                {
                    "text": "Nested provenance quarantined finding must be skipped.",
                    "provenance": {"origin": "web", "trust": "quarantined"},
                },
                "Legacy plain string finding remains compatible.",
            ],
            kdir,
            stage_only=True,
        )
        self.assertEqual(len(out["routed"]), 2)
        self.assertEqual(out["routed"][0]["faultSide"], "memory-or-brain")
        self.assertEqual(out["routed"][0]["memoryMode"], "state-staleness")
        self.assertNotIn("faultSide", out["routed"][1])
        with self.assertRaises(ValueError):
            retro_distill.distill_retro_findings(
                [{"text": "Bad side.", "fault_side": "not-real"}], kdir, stage_only=True
            )


if __name__ == "__main__":
    unittest.main()
