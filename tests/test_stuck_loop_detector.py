"""Tests for 5-pattern StuckLoopDetector and lossless StuckThresholds (#1179)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.orchestration.stuck_loop_detector import (
    EventRecord,
    StuckLoopDetector,
    StuckThresholds,
    detect_stuck,
)


class StuckLoopDetectorTests(unittest.TestCase):
    def test_thresholds_lossless_roundtrip_across_rpc(self):
        custom = StuckThresholds(
            identical_repeat_limit=5,
            error_streak_limit=4,
            max_recovery_nudges=2,
            monologue_limit=6,
            ping_pong_cycles=3,
            condensation_stall_limit=4,
            exempt_monotonic_edit_test=False,
        )
        restored = StuckThresholds.from_json(custom.to_json())
        self.assertEqual(custom, restored)
        with self.assertRaises(ValueError):
            StuckThresholds(identical_repeat_limit=0)

    def test_pattern_1_identical_repeat_halts(self):
        events = [
            EventRecord(kind="tool", action="read_file", observation_hash="abc", tool_calls=1)
            for _ in range(3)
        ]
        verdict = detect_stuck(events)
        self.assertTrue(verdict.stuck)
        self.assertEqual("halt", verdict.decision)
        self.assertEqual("identical_repeat", verdict.pattern)

    def test_pattern_2_error_streak_nudges_once_then_halts(self):
        det = StuckLoopDetector(StuckThresholds(error_streak_limit=3, max_recovery_nudges=1))
        streak_3 = [
            EventRecord(kind="tool", action="bash", error_class="TimeoutError", tool_calls=1)
            for _ in range(3)
        ]
        v1 = det.evaluate(streak_3)
        self.assertFalse(v1.stuck)
        self.assertEqual("nudge", v1.decision)
        self.assertEqual("error_streak", v1.pattern)

        streak_4 = streak_3 + [
            EventRecord(kind="tool", action="bash", error_class="TimeoutError", tool_calls=1)
        ]
        v2 = det.evaluate(streak_4)
        self.assertTrue(v2.stuck)
        self.assertEqual("halt", v2.decision)
        self.assertEqual("error_streak", v2.pattern)

    def test_pattern_3_monologue_stall(self):
        events = [EventRecord(kind="assistant", tool_calls=0) for _ in range(3)]
        verdict = detect_stuck(events)
        self.assertTrue(verdict.stuck)
        self.assertEqual("halt", verdict.decision)
        self.assertEqual("monologue_stall", verdict.pattern)

    def test_pattern_4_ping_pong_halts_without_progress(self):
        events = [
            EventRecord(kind="edit", action="edit", observation_hash="o1", diff_hash="d1", tool_calls=1),
            EventRecord(kind="test", action="pytest", observation_hash="o2", failing_assertions=5, tool_calls=1),
            EventRecord(kind="edit", action="edit", observation_hash="o1", diff_hash="d1", tool_calls=1),
            EventRecord(kind="test", action="pytest", observation_hash="o2", failing_assertions=5, tool_calls=1),
        ]
        verdict = detect_stuck(events)
        self.assertTrue(verdict.stuck)
        self.assertEqual("halt", verdict.decision)
        self.assertEqual("ping_pong", verdict.pattern)

    def test_edit_test_progress_delta_exempts_ping_pong(self):
        events = [
            EventRecord(kind="edit", action="edit", observation_hash="o1", diff_hash="d1", tool_calls=1),
            EventRecord(kind="test", action="pytest", observation_hash="o2", failing_assertions=5, tool_calls=1),
            EventRecord(kind="edit", action="edit", observation_hash="o3", diff_hash="d2", tool_calls=1),
            EventRecord(kind="test", action="pytest", observation_hash="o4", failing_assertions=2, tool_calls=1),
        ]
        verdict = detect_stuck(events)
        self.assertFalse(verdict.stuck)
        self.assertEqual("continue", verdict.decision)
        self.assertTrue(verdict.exempted)

    def test_pattern_5_condensation_loop_and_progress_distinction(self):
        stalled = [
            EventRecord(kind="condensation", step_index=4),
            EventRecord(kind="assistant", tool_calls=0),
            EventRecord(kind="condensation", step_index=4),
        ]
        v_stalled = detect_stuck(stalled)
        self.assertTrue(v_stalled.stuck)
        self.assertEqual("condensation_loop", v_stalled.pattern)

        advancing = [
            EventRecord(kind="condensation", step_index=4),
            EventRecord(kind="tool", action="edit", observation_hash="x", tool_calls=1, step_index=5),
            EventRecord(kind="condensation", step_index=6),
        ]
        v_ok = detect_stuck(advancing)
        self.assertFalse(v_ok.stuck)
        self.assertEqual("continue", v_ok.decision)


if __name__ == "__main__":
    unittest.main()
