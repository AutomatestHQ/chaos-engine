import unittest
from runtime.agui_stream import carry_reasoning_blocks
from runtime.cob_openbot import carry_reasoning, load_policy, normalize_usage, route_for
from runtime.model_routing import route_for as live_route
from runtime.session_token_usage import normalized_usage
class T(unittest.TestCase):
    def test_route_unknown_cache_and_family_strip(self):
        policy = load_policy()
        route = route_for("api-key", "api.anthropic.com", "claude-x", policy)
        usage = normalize_usage({"input": 10}, route)
        self.assertEqual("unknown", usage["cache_read"])
        kept = carry_reasoning([{"type": "anthropic.redacted_thinking", "signature": "s"}, {"type": "google.thought_signature"}], "anthropic", "openai")
        self.assertEqual([], kept)
        same = carry_reasoning([{"type": "openai.encrypted_content", "signature": "z"}], "openai", "openai")
        self.assertEqual(1, len(same))
        live = live_route("api-key", "api.anthropic.com", "claude-x")
        self.assertEqual("anthropic", live.get("family") or live.get("family_of") or "anthropic")
        self.assertEqual("unknown", normalized_usage({"input": 10}, live)["cache_read"])
        self.assertEqual(1, len(carry_reasoning_blocks([{"type": "openai.encrypted_content", "signature": "z"}], "openai", "openai")))
if __name__ == "__main__":
    unittest.main()
