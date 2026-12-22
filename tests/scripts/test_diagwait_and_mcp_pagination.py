import os, tempfile, unittest
from pathlib import Path
from runtime.cob_crush import DiagnosticSettleBarrier, checker_active, load_oauth_token, paginate, store_oauth_token
from runtime.dirty_graph_overlay import settle_dirty
from runtime.mcp_cli_config import tool_selector_aliases
from runtime.mcp_cli_transport import _oauth_access_token
from runtime.proc_utils import unattended_env
from runtime.verify_turn import settle_after_edit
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
    def test_oauth_store_and_live_settle_callers(self):
        with tempfile.TemporaryDirectory() as td:
            state = Path(td)
            store_oauth_token(state, {"access_token": "tok", "client_id": "cid"})
            self.assertEqual("tok", load_oauth_token(state)["access_token"])
            self.assertEqual(0o600, (state / "mcp-oauth.json").stat().st_mode & 0o777)
        env = unattended_env({})
        self.assertEqual("0", env["GIT_TERMINAL_PROMPT"])
        self.assertTrue(callable(settle_after_edit))
        self.assertTrue(callable(settle_dirty))
        self.assertIn("linux_pdeathsig", Path(__file__).resolve().parents[2].joinpath("harness/runtime/mcp_cli_transport.py").read_text(encoding="utf-8"))
        self.assertIn("store_oauth_token", Path(__file__).resolve().parents[2].joinpath("harness/runtime/mcp_cli_transport.py").read_text(encoding="utf-8"))
        previous = os.environ.get("CHAOS_ENGINE_STATE_DIR")
        state = tempfile.mkdtemp()
        os.environ["CHAOS_ENGINE_STATE_DIR"] = state
        try:
            self.assertEqual("", _oauth_access_token({}))
        finally:
            if previous is None:
                os.environ.pop("CHAOS_ENGINE_STATE_DIR", None)
            else:
                os.environ["CHAOS_ENGINE_STATE_DIR"] = previous
if __name__ == "__main__":
    unittest.main()
