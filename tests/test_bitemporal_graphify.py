"""Bi-temporal contradiction retirement and as_of queries (#1192)."""
from __future__ import annotations
import sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "harness"))
from runtime.bitemporal_graph import GraphStore

class GraphTests(unittest.TestCase):
    def test_retire_and_as_of(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = GraphStore(Path(tmp) / "g.db")
            store.add_edge("mod", "exports", "old", "2026-01-01T00:00:00Z")
            store.add_edge("mod", "exports", "new", "2026-06-01T00:00:00Z")
            live = store.query_graph()
            self.assertEqual([r[3] for r in live], ["new"])
            past = store.query_graph(as_of_valid="2026-03-01T00:00:00Z")
            self.assertEqual([r[3] for r in past], ["old"])
