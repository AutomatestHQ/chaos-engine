"""Tests for K=2 screenshot ring-buffer compaction (#1172)."""
from __future__ import annotations

import base64
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "context"))

from multimodal_image_ring_prune import KEEP_RECENT_IMAGES, PRUNE_IMAGES_AT, prune_image_ring  # noqa: E402


def _make_trace(n_steps: int) -> list[dict]:
    steps = []
    for i in range(n_steps):
        payload = base64.b64encode(f"fake-png-frame-{i:02d}-".encode("ascii") * 40).decode("ascii")
        steps.append(
            {
                "step": i,
                "url": f"https://app.example.org/page/{i}?token=secret",
                "ax_nodes": 10 + i,
                "image_base64": payload,
                "assertions": [f"button_{i}_visible"],
                "taint_tags": ["web_untrusted"],
            }
        )
    return steps


class MultimodalCompactionTests(unittest.TestCase):
    def test_no_pruning_at_or_below_threshold(self) -> None:
        res = prune_image_ring(_make_trace(PRUNE_IMAGES_AT))
        self.assertEqual(PRUNE_IMAGES_AT, res.total_images_seen)
        self.assertEqual(PRUNE_IMAGES_AT, res.kept_images)
        self.assertEqual(0, res.pruned_images)

    def test_25_step_trace_keeps_newest_two_and_preserves_taint_assertions(self) -> None:
        trace = _make_trace(25)
        res = prune_image_ring(trace)
        self.assertEqual(25, res.total_images_seen)
        self.assertEqual(KEEP_RECENT_IMAGES, res.kept_images)
        self.assertEqual(23, res.pruned_images)
        self.assertLess(res.bytes_after, res.bytes_before)

        for idx in range(23):
            step = res.steps[idx]
            self.assertIsNone(step["image_base64"])
            self.assertTrue(step["compacted_visual"])
            self.assertRegex(
                step["visual_tombstone"],
                r"^\[compacted-visual: sha256=[0-9a-f]{64}, url=app\.example\.org, ax_nodes=\d+\]$",
            )
            self.assertEqual([f"button_{idx}_visible"], step["assertions"])
            self.assertEqual(["web_untrusted"], step["taint_tags"])

        for idx in (23, 24):
            self.assertIsNotNone(res.steps[idx]["image_base64"])
            self.assertFalse(res.steps[idx].get("compacted_visual", False))


if __name__ == "__main__":
    unittest.main()
