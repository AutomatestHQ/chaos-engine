"""#1126 WAL schema, six-index ceiling, and outward CTE latency."""
import sys, tempfile, time, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "harness"))
from runtime.codegraph_wal import INDEXES, index_names, open_graph, outward_callers, seed_hub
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
            plan = " ".join(str(r) for r in con.execute(
                "EXPLAIN QUERY PLAN SELECT source FROM edges WHERE target = ? AND kind = 'calls'", (root,)
            ).fetchall())
            self.assertIn("idx_edges_target_kind", plan)
            self.assertGreater(len(outward_callers(con, root)), 10)  # warm page cache
            cpu_samples, wall_samples = [], []
            for _ in range(21):
                c0, w0 = time.process_time(), time.perf_counter()
                outward_callers(con, root)
                cpu_samples.append((time.process_time() - c0) * 1000)
                wall_samples.append((time.perf_counter() - w0) * 1000)
            cpu_samples.sort()
            self.assertLess(cpu_samples[19], 150.0)
            self.assertLess(min(wall_samples), 150.0)
            con.close()
if __name__ == "__main__":
    unittest.main()
