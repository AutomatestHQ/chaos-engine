"""Opt-in fast-anything and shrink-anything mcp_cli presets (#1071)."""
import sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "harness"))
from runtime import mcp_cli_config as cfg  # noqa: E402


class McpCliPresetTests(unittest.TestCase):
    def test_local_node_presets_do_not_npx(self):
        for name in ("fast-anything", "shrink-anything"):
            preset = cfg.BUILTIN_PRESETS[name]()
            self.assertEqual(name, preset["command"])
            self.assertEqual(["mcp", "--cwd", "."], preset["args"])
            self.assertTrue(preset["compact"])
            self.assertNotIn("npx", preset["command"])


if __name__ == "__main__":
    unittest.main()
