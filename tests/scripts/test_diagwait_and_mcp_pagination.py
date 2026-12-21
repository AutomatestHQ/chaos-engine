import unittest
from pathlib import Path
from runtime.cob_crush import DiagnosticSettleBarrier, checker_active, paginate
from runtime.mcp_cli_config import tool_selector_aliases
class T(unittest.TestCase):
    def test_settle_and_pages(self):
        counts = iter([0, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1])
        barrier = DiagnosticSettleBarrier(give_up_ms=50, settle_ms=5)
        out = barrier.wait(lambda: next(counts, 1), sleeper=lambda _s: None)
        self.assertTrue(out["settled"])
        pages = [{"tools": [{"name": "a"}], "nextCursor": "c2"}, {"tools": [{"name": "b"}]}]
        got = paginate(lambda params: pages[1] if params.get("cursor") == "c2" else pages[0], "tools")
        self.assertEqual(["a", "b"], [x["name"] for x in got])
        loop = {"tools": [{"name": "a"}], "nextCursor": "same"}
        with self.assertRaises(RuntimeError):
            paginate(lambda _p: loop, "tools")
        self.assertFalse(checker_active(Path("/no/such"), Path("x.py")))
        aliased = tool_selector_aliases({"enabled_tools": ["read"], "command": "npx"})
        self.assertEqual(["read"], aliased["enableTools"])
if __name__ == "__main__":
    unittest.main()
