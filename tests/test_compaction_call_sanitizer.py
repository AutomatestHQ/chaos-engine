"""Tests for compaction-before-dangling-tool-call sanitizer (CVE-2026-142786)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.context.compaction_call_sanitizer import (
    CompactionOrderViolationError,
    compact_history,
    sanitize_compacted_history,
    strip_dangling_and_unleased_tool_calls,
    verify_sanitized_history,
)


class CompactionCallSanitizerTests(unittest.TestCase):
    def test_cve_2026_142786_compaction_before_dangling_strip_blocks_resurrection(self):
        # Tool result appeared before compaction boundary; tool_call sits after compaction.
        # Stripping BEFORE compaction would pair them and leave a dangling call after compaction!
        messages = [
            {"role": "tool", "parts": [{"type": "tool_result", "call_id": "c1", "output": "ok"}]},
            {"role": "assistant", "kind": "compaction", "summary": "earlier turns compacted"},
            {"role": "assistant", "parts": [{"type": "tool_call", "call_id": "c1", "name": "bash"}]},
            {"role": "user", "source": "client", "parts": [{"type": "tool_call", "call_id": "c2", "name": "bash"}, {"type": "text", "text": "go"}]},
        ]
        # Wrong order (CVE-2026-142786): strip first, compact second -> dangling c1 survives!
        wrong = compact_history(strip_dangling_and_unleased_tool_calls(messages, approved_tools={"bash"}))
        with self.assertRaises(CompactionOrderViolationError):
            verify_sanitized_history(wrong, approved_tools={"bash"})

        # Correct order: compact_history FIRST, then strip_dangling_and_unleased_tool_calls.
        safe = sanitize_compacted_history(messages, approved_tools={"bash"}, leased_call_ids={"c1"})
        verify_sanitized_history(safe, approved_tools={"bash"}, leased_call_ids={"c1"})
        all_parts = [p for m in safe for p in m.get("parts", ())]
        self.assertFalse(any(p.get("type") == "tool_call" for p in all_parts))
        self.assertTrue(any(p.get("type") == "text" and p.get("text") == "go" for p in all_parts))

    def test_valid_post_compaction_leased_pair_survives(self):
        messages = [
            {"role": "assistant", "parts": [{"type": "compaction", "summary": "sum"}, {"type": "tool_call", "call_id": "c9", "name": "read"}]},
            {"role": "tool", "parts": [{"type": "tool_result", "call_id": "c9", "output": "data"}]},
        ]
        safe = sanitize_compacted_history(messages, approved_tools={"read"}, leased_call_ids={"c9"})
        verify_sanitized_history(safe, approved_tools={"read"}, leased_call_ids={"c9"})
        self.assertEqual(2, len(safe))
        self.assertTrue(any(p.get("type") == "tool_call" and p.get("call_id") == "c9" for p in safe[0]["parts"]))


if __name__ == "__main__":
    unittest.main()
