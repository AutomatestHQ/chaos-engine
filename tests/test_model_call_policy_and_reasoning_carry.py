import unittest
from runtime.cob_openbot import carry_reasoning, load_policy, normalize_usage, route_for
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
if __name__ == "__main__":
    unittest.main()
