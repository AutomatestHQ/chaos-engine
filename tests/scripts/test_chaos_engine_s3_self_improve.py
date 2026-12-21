"""Product learning queue transitions, and harness-track refusal."""

from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import runtime_root  # noqa: E402

def _load():
    path = runtime_root(ROOT) / "learning.py"
    spec = importlib.util.spec_from_file_location("ce_learning_s3", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

CANDIDATE = {
    "category": "reliability",
    "title": "Queue only confirmed lessons",
    "lesson": "A reusable lesson stays queued until the owner confirms submission.",
    "proposedChange": "Refuse unconfirmed submission and keep the item queued.",
    "benefit": "Owners keep private notes off public trackers.",
    "estimatedTokens": 40,
}

class S3SelfImproveTests(unittest.TestCase):
    def test_product_queue_records_queued_and_harness_track_refuses(self) -> None:
        learning = _load()
        with tempfile.TemporaryDirectory() as temporary:
            state = Path(temporary)
            with self.assertRaises(ValueError) as refused:
                learning.queue_learning(state, dict(CANDIDATE), "acme/widgets")
            self.assertIn("GitHub issues only", str(refused.exception))
            self.assertFalse((state / learning.QUEUE_NAME).exists())
            item = learning.queue_learning(state, dict(CANDIDATE), "acme/widgets", track="product")
            self.assertEqual("queued", item["status"])
            stored = json.loads((state / learning.QUEUE_NAME).read_text(encoding="utf-8"))
            self.assertEqual("queued", stored["items"][0]["status"])
            self.assertEqual(item["id"], stored["items"][0]["id"])
            with self.assertRaises(ValueError):
                learning.submit_learning(state, item["id"], confirmed=False)
            again = json.loads((state / learning.QUEUE_NAME).read_text(encoding="utf-8"))
            self.assertEqual("queued", again["items"][0]["status"])
            self.assertNotIn("issueUrl", again["items"][0])

if __name__ == "__main__":
    unittest.main()
