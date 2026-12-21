"""#469: do not move a gate until the failed step's log names it."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "ci" / "ceiling_raise.py"
MISSING = "missing failed-step log: do not move a gate without a failed step naming it"

def load():
    spec = importlib.util.spec_from_file_location("ceiling_raise_469", SCRIPT)
    if spec is None or spec.loader is None:
        raise RuntimeError("ceiling_raise could not be loaded")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

class GateEvidenceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load()

    def test_missing_or_empty_log_rejects_a_gate_move(self):
        for log in (None, "", "   \n\t "):
            with self.subTest(log=log):
                self.assertEqual([MISSING], self.mod.verify_gate_change_evidence(["byte-cap"], log))

    def test_unrelated_failure_does_not_justify_a_byte_cap_raise(self):
        for log in ("sh: syntax error near unexpected token `fi'", "HTTP 503 Service Unavailable while fetching the release asset", ):
            with self.subTest(log=log):
                self.assertEqual(["unverified gate move: failed-step log does not name byte-cap"], self.mod.verify_gate_change_evidence(["byte-cap"], log), )

    def test_log_naming_the_changed_gate_passes(self):
        log = "FAIL byte-cap: bundle 1200 > 1000 after adding the router card"
        self.assertEqual([], self.mod.verify_gate_change_evidence(["byte-cap"], log))
        self.assertEqual([], self.mod.verify_gate_change_evidence(["BYTE-CAP"], log))

    def test_one_named_gate_does_not_vouch_for_the_other(self):
        log = "byte-cap exceeded: bundle 1200 > 1000"
        self.assertEqual(["unverified gate move: failed-step log does not name review-round-limit"], self.mod.verify_gate_change_evidence(["byte-cap", "review-round-limit"], log), )

    def test_no_changed_gates_passes_without_a_log(self):
        self.assertEqual([], self.mod.verify_gate_change_evidence([], None))
        self.assertEqual([], self.mod.verify_gate_change_evidence([], "anything"))

    def test_cli_failed_log_exit_codes(self):
        with tempfile.TemporaryDirectory() as temporary:
            log = Path(temporary) / "failed-step.log"
            log.write_text("unrelated syntax error", encoding="utf-8")
            mismatch = subprocess.run([sys.executable, str(SCRIPT), "--changed-gate", "byte-cap", "--failed-log", str(log)], capture_output=True, text=True, check=False, )
            log.write_text("byte-cap: bundle 1200 > 1000", encoding="utf-8")
            match = subprocess.run([sys.executable, str(SCRIPT), "--changed-gate", "byte-cap", "--failed-log", str(log)], capture_output=True, text=True, check=False, )
        self.assertNotEqual(0, mismatch.returncode)
        self.assertIn("does not name byte-cap", mismatch.stderr)
        self.assertEqual(0, match.returncode, match.stderr)

if __name__ == "__main__":
    unittest.main()
