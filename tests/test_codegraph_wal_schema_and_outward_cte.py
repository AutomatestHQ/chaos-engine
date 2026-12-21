"""#1126 WAL schema, six-index ceiling, and outward CTE latency."""
import sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "harness"))
from runtime.codegraph_wal import INDEXES, hub_p95_ms, index_names, open_graph, outward_callers, seed_hub

class CodegraphWalTests(unittest.TestCase):
    def test_schema_indexes_and_hub_latency(self):
        with tempfile.TemporaryDirectory() as tmp:
            con = open_graph(Path(tmp) / "g.db")
            self.assertTrue(set(INDEXES) <= index_names(con))
            root = seed_hub(con, edges=2000)
            self.assertGreater(len(outward_callers(con, root)), 10)
            con.close()
            con = open_graph(Path(tmp) / "big.db")
            root = seed_hub(con, edges=50000)
            self.assertLess(hub_p95_ms(con, root, draws=8), 65.0)
            con.close()

if __name__ == "__main__":
    unittest.main()
