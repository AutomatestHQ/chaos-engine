"""MemFS max_chars, hybrid RRF, and GEPA JSON proposer (#1187)."""
from __future__ import annotations
import sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "addons/eval-studio/scripts")]
from scripts.memory.memfs_projection import MemfsError, sync_block, write_block
from scripts.memory.hybrid_temporal_retriever import retrieve
import gepa_json_proposer as gepa

class MemfsTests(unittest.TestCase):
    def test_write_sync_and_rrf_and_gepa(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "b.md"
            write_block(path, "b1", "hello", 20, "2026-12-22")
            self.assertEqual(sync_block(path)["block_id"], "b1")
            with self.assertRaises(MemfsError):
                write_block(path, "b1", "x" * 21, 20, "2026-12-22")
            ranked = retrieve(["a", "b"], ["b", "c"], ["c", "a"])
            self.assertEqual(set(ranked), {"a", "b", "c"})
            dest = Path(tmp) / "gepa.json"
            out = gepa.propose([
                {"id": "p1", "quality": 0.9, "privacy_leak_score": 0, "token_cost": 10},
                {"id": "p2", "quality": 0.2, "privacy_leak_score": 1, "token_cost": 1},
            ], dest)
            self.assertEqual(out["rejected_privacy"], 1)
            self.assertTrue(dest.is_file())
