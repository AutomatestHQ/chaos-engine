"""#1138 catch-up diff and live editor lock."""
import json, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "harness"))
from runtime.edit_session_ledger import begin, commit

class EditSessionTests(unittest.TestCase):
    def test_human_edit_and_lock_preserve_tracks(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "edit.otio"
            path.write_text(json.dumps({"tracks": [{"id": "a", "locked": True}], "overrides": ["keep"]}), encoding="utf-8")
            session = begin(path, Path(tmp) / "state")
            path.write_text(json.dumps({"tracks": [{"id": "a", "locked": True}, {"id": "human"}], "overrides": ["keep"]}), encoding="utf-8")
            plan = commit(path, session, {"tracks": []}, Path(tmp) / "state")
            self.assertEqual("catch_up", plan["mode"])
            self.assertFalse(plan["committed"])
            self.assertEqual(["keep"], plan["preserved"]["overrides"])
            path.write_text(json.dumps({"tracks": []}), encoding="utf-8")
            session = begin(path, Path(tmp) / "state2")
            Path(str(path) + ".lock").write_text("gui", encoding="utf-8")
            locked = commit(path, session, {"tracks": [{"id": "agent"}]}, Path(tmp) / "state2")
            self.assertEqual("catch_up", locked["mode"])
            self.assertEqual({"tracks": []}, json.loads(path.read_text(encoding="utf-8")))
            Path(str(path) + ".lock").unlink()
            session = begin(path, Path(tmp) / "state3")
            done = commit(path, session, {"tracks": [{"id": "agent"}]}, Path(tmp) / "state3")
            self.assertEqual("committed", done["mode"])
            self.assertEqual("refs/chaos/merges", done["ref"])

if __name__ == "__main__":
    unittest.main()
