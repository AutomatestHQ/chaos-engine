"""Learning Session closeout writes a completion receipt."""
from __future__ import annotations
import json
import os
import tempfile
import unittest
from pathlib import Path
from tests.support.io_helpers import load_mod
ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import runtime_root  # noqa: E402
def _load():
 path = runtime_root(ROOT) / 'learning_session.py'; return load_mod('ce_learning_session_contracts', path, register=False)
class LearnContractTests(unittest.TestCase):
    def test_finalize_writes_completion_and_rejects_a_bad_disposition(self) -> None:
        session = _load()
        with tempfile.TemporaryDirectory() as temporary:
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
