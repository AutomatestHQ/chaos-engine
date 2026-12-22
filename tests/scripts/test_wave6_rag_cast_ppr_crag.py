"""#1204 Wave-6B RAG tests: cAST chunking, PPR quarantine isolation, manifest drift, MMR, CRAG & SPDX."""
from __future__ import annotations
import sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "harness")]
from runtime import bitemporal_graph as bg, brain_bridge as bb, delta_indexer as di
from scripts.memory import hybrid_temporal_retriever as htr

class Wave6RagTests(unittest.TestCase):
    def test_cast_chunker_and_manifest_drift(self) -> None:
        src = "def alpha():\n    return 1\n\ndef beta():\n    return 2\n"
        chunks = di.cast_chunk_file("pkg/mod.py", src, max_chunk_chars=30)
        self.assertEqual(len(chunks), 2)
        self.assertIn("[pkg/mod.py::repo/core::alpha]", chunks[0]["header"])
        with tempfile.TemporaryDirectory() as t:
            gs = bg.GraphStore(Path(t) / "g.db")
            gs.set_index_manifest("embed-a", 384, "cAST-v1")
            gs.verify_index_manifest("embed-a", 384, "cAST-v1")
            with self.assertRaises(ValueError):
                gs.verify_index_manifest("embed-b", 384, "cAST-v1")

    def test_ppr_isolates_quarantined_edges(self) -> None:
        edges = [
            {"source": "s", "target": "clean", "edge_kind": "EXTRACTED_AST", "derived_from_quarantined": False},
            {"source": "s", "target": "poison", "edge_kind": "KG_TRIPLE", "derived_from_quarantined": True},
        ]
        scores = bb.ppr_propagate(edges, {"s": 1.0})
        self.assertGreater(scores.get("clean", 0.0), 0.0)
        self.assertEqual(scores.get("poison", 0.0), 0.0)

    def test_router_mmr_crag_and_reranker_firewall(self) -> None:
        self.assertEqual(htr.classify_query("pkg/mod.py::alpha"), "SYMBOL_EXACT")
        self.assertEqual(htr.classify_query("who calls alpha impact"), "BLAST_RADIUS")
        sel = htr.mmr_select([
            {"id": "1", "text": "alpha beta gamma", "score": 0.9},
            {"id": "2", "text": "alpha beta gamma", "score": 0.89},
            {"id": "3", "text": "delta epsilon zeta", "score": 0.8},
        ], top_k=2, lam=0.7)
        self.assertEqual([x["id"] for x in sel], ["1", "3"])
        with tempfile.TemporaryDirectory() as t:
            res = htr.crag_verify_chunks(Path(t), [{"repo_relpath": "gone.py", "start_line": 1, "end_line": 1}])
            self.assertEqual(res["status"], "ABSTAIN_NO_VERIFIED_ANCHOR")
        with self.assertRaises(ValueError):
            htr.validate_reranker_backend("jinaai/jina-reranker-v2-base-multilingual")

if __name__ == "__main__":
    unittest.main()
