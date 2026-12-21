import tempfile, unittest
from pathlib import Path
from runtime.cob_crush import append_entry, compaction_budget, passive_capsule, recall
from runtime.tool_output_store import store_text
class T(unittest.TestCase):
    def test_ledger_recall_and_passive_capsule(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            append_entry(root, "s1", "decision", "kept api_key=abcd", cut_turn_seq=2)
            rows = recall(root, "s1", query="kept")
            self.assertEqual(1, len(rows))
            self.assertIn("[redacted]", rows[0]["summary_text"])
            self.assertEqual(2, rows[0]["summary_cut"])
            store_text("orphan artifact xyzzy", name="spill.txt", project=root)
            spilled = recall(root, "s1", query="xyzzy")
            self.assertTrue(any(row["kind"] == "tool_evidence" for row in spilled))
            text = passive_capsule({"Completed State": "wrote ledger", "tool_names": "recall write"})
            self.assertNotIn("Goal:", text)
            self.assertEqual(1, compaction_budget(10)["retries"])
            with self.assertRaises(ValueError):
                passive_capsule({"Completed State": "Goal: redo"})
if __name__ == "__main__":
    unittest.main()
