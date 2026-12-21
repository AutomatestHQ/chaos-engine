"""Tests for monotonic child-propagated UsageBudgetLedger (#1177 / #17485, #11480)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.orchestration.usage_budget_ledger import (
    ModelResponseRecord,
    UsageBudgetLedger,
    UsageExceededError,
    UsageLimits,
)


class UsageBudgetLedgerTests(unittest.TestCase):
    def test_child_deducts_from_parent_and_blocks_escape(self):
        root = UsageBudgetLedger(
            limits=UsageLimits(request_limit=3, tool_calls_limit=4, total_tokens_limit=100, cost_limit=1.0)
        )
        root.record_usage(ModelResponseRecord(agent_id="root", requests=1, tool_calls=1, input_tokens=20, output_tokens=10, cost=0.2))

        # Child requests unconstrained limits, but gets clamped monotonically to root remaining.
        child = root.spawn_child("worker-1", UsageLimits(request_limit=10, total_tokens_limit=500))
        self.assertEqual(2, child.limits.request_limit)
        self.assertEqual(70, child.limits.total_tokens_limit)

        child.record_usage(ModelResponseRecord(agent_id="worker-1", requests=1, tool_calls=2, input_tokens=30, output_tokens=10, cost=0.3))
        self.assertEqual(2, root.requests_used)
        self.assertEqual(70, root.total_tokens_used)

        # Sibling child sees only remaining 1 request / 30 tokens.
        sibling = root.spawn_child("worker-2")
        self.assertEqual(1, sibling.limits.request_limit)
        self.assertEqual(30, sibling.limits.total_tokens_limit)

        with self.assertRaises(UsageExceededError) as ctx:
            sibling.record_usage(
                ModelResponseRecord(
                    agent_id="worker-2",
                    requests=1,
                    input_tokens=25,
                    output_tokens=15,
                    content="partial-retry-answer",
                )
            )
        self.assertEqual("total_tokens_limit", ctx.exception.dimension)

    def test_partial_model_response_preserved_when_retry_exceeds_budget(self):
        root = UsageBudgetLedger(limits=UsageLimits(request_limit=2, total_tokens_limit=50))
        root.record_usage(ModelResponseRecord(agent_id="root", requests=1, total_tokens=30, content="first"))
        child = root.spawn_child("sub")
        with self.assertRaises(UsageExceededError) as ctx:
            child.record_usage(
                ModelResponseRecord(
                    agent_id="sub",
                    requests=1,
                    total_tokens=25,
                    content={"partial_text": "half-streamed"},
                )
            )
        self.assertEqual(1, len(ctx.exception.partial_records))
        self.assertTrue(ctx.exception.partial_records[0].partial)
        self.assertEqual({"partial_text": "half-streamed"}, ctx.exception.partial_records[0].content)
        self.assertEqual(1, len(root.partial_records))
        self.assertEqual(2, len(root.all_records()))


if __name__ == "__main__":
    unittest.main()
