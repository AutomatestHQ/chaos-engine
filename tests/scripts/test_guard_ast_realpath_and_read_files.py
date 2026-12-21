import tempfile, unittest
from pathlib import Path
from runtime.cob_crush import confine, headless_env, record_read, ring_cap, stale_write
from runtime.edit_session_ledger import begin, commit, stale_guard
class T(unittest.TestCase):
    def test_realpath_and_stale_and_headless(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            inside = root / "a.txt"
            inside.write_text("one", encoding="utf-8")
            self.assertEqual(inside.resolve(), confine(root, inside))
            with self.assertRaises(ValueError):
                confine(root, root.parent / "outside.txt")
            state = root / "reads.json"
            record_read(state, "s", inside)
            inside.write_text("two", encoding="utf-8")
            self.assertIn("CE_STALE_FILE_WRITE", stale_write(state, "s", inside))
            env = headless_env({})
            self.assertEqual("0", env["GIT_TERMINAL_PROMPT"])
            self.assertIn(b"omitted", ring_cap(b"x" * 100000))
    def test_edit_session_records_and_blocks_stale_write(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "edit.otio"
            path.write_text('{"tracks":[]}', encoding="utf-8")
            state = Path(td) / "state"
            session = begin(path, state)
            path.write_text('{"tracks":[{"id":"changed"}]}', encoding="utf-8")
            self.assertIn("CE_STALE_FILE_WRITE", stale_guard(state / "reads.json", "edit", path))
            plan = commit(path, session, {"tracks": []}, state)
            self.assertFalse(plan["committed"])
if __name__ == "__main__":
    unittest.main()
