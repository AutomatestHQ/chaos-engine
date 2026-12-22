"""Tests for routing-preserving PipelineCondenser (#1179 / #7506)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.context.pipeline_condenser import (
    ContextEvent,
    LLMSummarizeStage,
    PipelineCondenser,
    RouteViolationError,
    RoutingProfile,
    ScreenshotPruneStage,
)


class PipelineCondenserTests(unittest.TestCase):
    def setUp(self) -> None:
        self.local_route = RoutingProfile(
            profile_id="local-llama-coder",
            provider="llama-coder",
            endpoint="http://127.0.0.1:8080/v1",
            privacy_tier="local_private",
            model="qwen2.5-coder",
        )
        self.cloud_route = RoutingProfile(
            profile_id="cloud-prod",
            provider="anthropic",
            endpoint="https://api.anthropic.com/v1",
            privacy_tier="cloud",
            model="claude",
        )

    def test_firewalled_and_nonlocal_private_routes_rejected(self):
        with self.assertRaises(RouteViolationError):
            RoutingProfile(
                profile_id="bad-oh",
                provider="openhands",
                endpoint="https://app.all-hands.dev/api",
                privacy_tier="cloud",
            )
        with self.assertRaises(RouteViolationError):
            RoutingProfile(
                profile_id="bad-lmnr",
                provider="laminar",
                endpoint="https://api.lmnr.ai/v1",
                privacy_tier="cloud",
            )
        with self.assertRaises(RouteViolationError):
            RoutingProfile(
                profile_id="leak",
                provider="llama-coder",
                endpoint="https://evil.example.com/v1",
                privacy_tier="local_private",
            )

    def test_read_dedupe_screenshot_prune_and_pinned_route_summarizer(self):
        seen_routes: list[RoutingProfile] = []

        def fake_summarizer(head, route: RoutingProfile) -> str:
            seen_routes.append(route)
            return f"summary({len(head)} events via {route.profile_id})"

        events = [
            ContextEvent("e1", "tool", "file_read", "old contents", resource_key="a.py", turn_index=1),
            ContextEvent("e2", "tool", "screenshot", "img-1", has_screenshot=True, turn_index=2),
            ContextEvent("e3", "tool", "file_read", "new contents", resource_key="a.py", turn_index=3),
            ContextEvent("e4", "tool", "screenshot", "img-2", has_screenshot=True, turn_index=4),
            ContextEvent("e5", "assistant", "message", "step 5", turn_index=5),
            ContextEvent("e6", "assistant", "message", "step 6", turn_index=6),
        ]
        condenser = PipelineCondenser(
            screenshot_prune=ScreenshotPruneStage(keep_recent=1),
            llm_summarize=LLMSummarizeStage(fake_summarizer, trigger_count=3, keep_tail=2),
        )
        res = condenser.condense(events, pinned_route=self.local_route)
        self.assertTrue(res.routing_preserved)
        self.assertEqual(self.local_route, res.pinned_route)
        self.assertEqual([self.local_route], seen_routes)
        self.assertEqual(1, res.deduped_reads)
        self.assertEqual(1, res.pruned_screenshots)
        self.assertEqual(3, res.summarized_count)
        self.assertEqual("summary", res.events[0].kind)
        self.assertIn("local-llama-coder", res.events[0].content)

    def test_route_switch_raises_violation(self):
        condenser = PipelineCondenser()
        events = [ContextEvent("e1", "user", "message", "hi", turn_index=1)]
        with self.assertRaises(RouteViolationError):
            condenser.condense(events, pinned_route=self.local_route, stage_route=self.cloud_route)


if __name__ == "__main__":
    unittest.main()
