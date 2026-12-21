import unittest
from runtime.agui_stream import parts_not_loaded_event, project_task_events
from runtime.cob_openbot import parts_not_loaded, receipt_ok, tool_result_frame, unattended_block
from runtime.delegation_receipt import attributed_receipt
from runtime.run_discipline import unattended_guard
class T(unittest.TestCase):
    def test_caps_and_agui_frames(self):
        self.assertEqual("person", receipt_ok("person", True)["initiator_kind"])
        self.assertEqual("CE_UNATTENDED_STEP_CAP", unattended_block("routine", False, hour_runs=1, day_runs=1, steps=101, handoff_depth=1, handoffs=1))
        self.assertEqual("CE_UNATTENDED_RATE_CAP", unattended_block("routine", False, hour_runs=30, day_runs=1, steps=1, handoff_depth=1, handoffs=1))
        self.assertEqual("", unattended_block("person", True, hour_runs=99, day_runs=99, steps=999, handoff_depth=9, handoffs=9))
        ev = parts_not_loaded([{"part": "memory", "reason": "failed", "name": "palace"}])
        self.assertEqual("chaos.parts-not-loaded", ev["name"])
        frame = tool_result_frame("c1", "boom")
        self.assertNotIn("error", frame)
        self.assertEqual("routine", attributed_receipt("routine", False)["initiator_kind"])
        self.assertEqual("CE_UNATTENDED_STEP_CAP", unattended_guard("routine", False, hour_runs=1, day_runs=1, steps=101, handoff_depth=1, handoffs=1))
        events = project_task_events([{"parts_not_loaded": [{"part": "memory", "reason": "failed", "name": "palace"}]}], thread_id="t", run_id="r")
        self.assertTrue(any(item.get("name") == "chaos.parts-not-loaded" for item in events))
        self.assertEqual("chaos.parts-not-loaded", parts_not_loaded_event([{"part": "tools", "reason": "slow"}])["name"])
if __name__ == "__main__":
    unittest.main()
