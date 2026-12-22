import unittest
from runtime.cob_openbot import concurrent_ok, defer_tools, evict_aged, narrow_tools
from runtime.mcp_policy import narrow_session_tools
from runtime.tool_output_store import evict_aged_tools
class T(unittest.TestCase):
    def test_narrow_defer_and_evict(self):
        small = narrow_tools(["a", "b"], ["a"])
        self.assertFalse(small["narrowed"])
        big = [f"t{i}" for i in range(13)]
        narrowed = narrow_tools(big, ["t1"])
        self.assertEqual(["t1"], narrowed["tools"])
        deferred = defer_tools([f"t{i}" for i in range(51)], ["t0"])
        self.assertEqual(["t0"], deferred["resident"])
        self.assertFalse(concurrent_ok(11))
        steps = [{"kind": "tool", "digest": "d1"}, {"kind": "tool", "digest": "d2"}, {"kind": "user"}, {"kind": "skill"}]
        out = evict_aged(steps, 150001)
        self.assertEqual("digest", out[0]["kind"])
        self.assertEqual("user", out[2]["kind"])
        live = narrow_session_tools(big, ["t1"])
        self.assertEqual(["t1"], live["resident"])
        aged = evict_aged_tools(steps, 150001)
        self.assertEqual("digest", aged[0]["kind"])
if __name__ == "__main__":
    unittest.main()
