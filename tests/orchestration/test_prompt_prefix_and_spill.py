"""Prompt prefix split, tool spill, and trace redaction (#1185)."""
from __future__ import annotations
import sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
from scripts.orchestration.prompt_prefix_builder import Section, build
from scripts.orchestration.tool_output_spill import spill
from scripts.security.trace_redactor import redact_failure

class PrefixSpillTests(unittest.TestCase):
    def test_prefix_hash_stable_when_dynamic_changes(self):
        static = (Section("laws", "keep receipts"), Section("output_contract", "json"))
        a = build(static, "t=1")
        b = build(static, "t=2")
        self.assertEqual(a["prefix_sha256"], b["prefix_sha256"])
        self.assertNotEqual(a["prompt"], b["prompt"])

    def test_spill_keeps_current_turn_and_writes_artifact(self):
        long = "x" * 2100
        turns = [{"turn": 1, "output": long}, {"turn": 3, "output": long}]
        with tempfile.TemporaryDirectory() as tmp:
            out = spill(turns, Path(tmp), current_turn=3)
            self.assertIn("local_artifact_ref", out[0])
            self.assertEqual(out[1]["output"], long)
            self.assertEqual(Path(out[0]["local_artifact_ref"]).read_text(), long)

    def test_hide_inputs_redacts_even_if_outputs_visible(self):
        got = redact_failure(ValueError("secret"), hide_inputs=True, hide_outputs=False, partial="frame")
        self.assertEqual(got["repr"], "[redacted]")
        self.assertEqual(got["partial"], "[redacted]")
