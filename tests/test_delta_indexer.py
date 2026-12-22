"""Delta indexer skip/update/retire and 4xx no-retry (#1192)."""
from __future__ import annotations
import sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "harness"))
from runtime.delta_indexer import should_retry, sync
from runtime.bitemporal_graph import GraphStore

class DeltaTests(unittest.TestCase):
    def test_sync_and_circuit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "ws"
            root.mkdir()
            (root / "a.py").write_text("a=1\n", encoding="utf-8")
            store = GraphStore(Path(tmp) / "g.db")
            first = sync(root, store)
            self.assertEqual(first["updated"], 1)
            second = sync(root, store)
            self.assertEqual(second["skipped"], 1)
            store.add_edge("a.py", "exports", "old", "2026-01-01T00:00:00Z")
            (root / "a.py").write_text("a=2\n", encoding="utf-8")
            changed = sync(root, store)
            self.assertEqual(changed["updated"], 1)
            live = [r for r in store.query_graph() if r[1] == "a.py" and r[2] == "exports"]
            self.assertEqual(live, [])
            (root / "a.py").unlink()
            third = sync(root, store)
            self.assertEqual(third["retired"], 1)
            self.assertEqual(store.query_graph(), [])
            self.assertFalse(should_retry(404))
            self.assertTrue(should_retry(503))
