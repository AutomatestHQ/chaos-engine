import tempfile, unittest
from pathlib import Path
from runtime.cob_crush import confine, confine_claimed, file_access_guard, headless_env, nested_commands, record_read, ring_cap, stale_write
from runtime.edit_session_ledger import begin, commit, stale_guard
from runtime.exempt_commands import is_exempt_tool_call
class T(unittest.TestCase):
    def test_realpath_and_stale_and_headless(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            inside = root / "a.txt"
            inside.write_text("one", encoding="utf-8")
            self.assertEqual(inside.resolve(), confine(root, inside))
            with self.assertRaises(ValueError):
                confine(root, root.parent / "outside.txt")
            escaped = root / ".." / root.name / ".." / "outside.txt"
            with self.assertRaises(ValueError):
                confine_claimed(root, escaped)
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
    def test_live_auto_allow_and_pretool_file_guard(self):
        nested = nested_commands("echo $(rm -rf /tmp/x)")
        self.assertIn("rm -rf /tmp/x", nested)
        self.assertFalse(is_exempt_tool_call("bash", {"command": "echo $(rm -rf /tmp/x)"}))
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / ".git").mkdir()
            target = root / "note.txt"
            target.write_text("one", encoding="utf-8")
            self.assertEqual("", file_access_guard("Read", {"path": str(target)}, root, "s"))
            target.write_text("two", encoding="utf-8")
            self.assertIn("CE_STALE_FILE_WRITE", file_access_guard("Write", {"path": str(target)}, root, "s"))
            outside = root.parent / "escape.txt"
            self.assertIn("escape", file_access_guard("Write", {"path": str(root / ".." / "escape.txt")}, root, "s"))
            self.assertTrue(str(outside))
if __name__ == "__main__":
    unittest.main()
