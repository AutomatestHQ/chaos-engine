"""gen_ai telemetry contract defaults (#1193)."""
from __future__ import annotations
import json, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]

class TelemetryTests(unittest.TestCase):
    def test_contract(self):
        data = json.loads((ROOT / "harness/contracts/genai_telemetry_contract.json").read_text(encoding="utf-8"))
        self.assertTrue(data["hide_inputs"] and data["hide_outputs"])
        self.assertEqual(data["base64_image_max_length"], 0)
        for key in ("gen_ai.operation.name", "gen_ai.request.model", "gen_ai.usage.input_tokens", "gen_ai.usage.output_tokens", "gen_ai.tool.name", "gen_ai.tool.call.id"):
            self.assertIn(key, data["keys"])
