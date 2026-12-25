"""Doctor store probes must not make the next doctor JSON grow retrieve usage."""
from __future__ import annotations
from harness.hooks._part_loader import load_module as _load_mod
import json
import tempfile
import unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import runtime_root  # noqa: E402
_load = lambda name, rel: _load_mod(name, runtime_root(ROOT) / rel)
class DoctorRetrieveProbeUsageTest(unittest.TestCase):
    def test_probe_does_not_append_usage_and_a_counted_retrieve_does(self) -> None:
        overlay = _load("ce_overlay_probe_usage", "overlay_match.py")
        retrieve = _load("ce_retrieve_probe_usage", "retrieve.py")
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            usage = project / ".chaos-engine-state" / "retrieve-usage.json"
            reports = overlay._probe_degraded_retrieves(project)
            self.assertEqual({"graphify", "mempalace"}, {item.get("store") for item in reports})
            self.assertFalse(usage.exists(), usage)
            receipt = retrieve.retrieve("doctor policy", store="graphify", project=project, account=True)
            self.assertIn(receipt.get("status"), {"used", "skipped"})
            document = json.loads(usage.read_text(encoding="utf-8"))
            self.assertEqual(1, len(document["records"]))
