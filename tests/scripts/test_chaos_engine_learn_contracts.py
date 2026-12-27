"""Learning Session closeout writes a completion receipt."""
from __future__ import annotations
from tests.support import ROOT, _TD, load_mod, runtime_root
import json
import os
import unittest
from pathlib import Path
def _load():
 path = runtime_root(ROOT) / 'learning_session.py'; return load_mod('ce_learning_session_contracts', path, register=False)
class LearnContractTests(unittest.TestCase):
    def test_finalize_writes_completion_and_rejects_a_bad_disposition(self) -> None:
        session = _load()
        with _TD() as temporary:
            project = Path(temporary)
            previous = Path.cwd()
            os.chdir(project)
            os.environ["CHAOS_ENGINE_CONSENT_PATH"] = str(project / "consent.json")
            try:
                receipt = session.finalize("sess-435", disposition="no-durable", extract_heuristics=False, )
                with self.assertRaises(ValueError):
                    session.finalize("sess-435", disposition="ship-it")
                with self.assertRaises(ValueError):
                    session.finalize("  ")
            finally:
                os.chdir(previous)
                os.environ.pop("CHAOS_ENGINE_CONSENT_PATH", None)
            out = Path(str(receipt["path"]))
            self.assertTrue(out.is_file(), out)
            self.assertEqual(project, out.parent.parent.parent)
            stored = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual("sess-435", stored["sessionId"])
            self.assertEqual("no-durable", stored["disposition"])
            self.assertIs(False, stored["draftPrs"])
            self.assertEqual("no-durable", receipt["disposition"])
            self.assertTrue(receipt.get("digest"))
if __name__ == "__main__":
    unittest.main()
