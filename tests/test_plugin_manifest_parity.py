import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.ci import assemble_chaos_engine_plugin as asm


class PluginManifestParityTests(unittest.TestCase):
    def test_six_manifest_multi_host_parity_and_mcp_server_json(self) -> None:
        version = asm.engine_version(ROOT)
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp) / "chaos-engine"
            asm.assemble(ROOT, pkg)
            errors = asm.validate_assembled_manifests(pkg, version)
            self.assertEqual(errors, [])

            for rel in (
                ".claude-plugin/plugin.json",
                ".codex-plugin/plugin.json",
                ".cursor-plugin/plugin.json",
                "gemini-extension.json",
                "server.json",
            ):
                doc = json.loads((pkg / rel).read_text(encoding="utf-8"))
                self.assertEqual(doc["version"], version, rel)

            claude_mkt = json.loads((pkg / ".claude-plugin/marketplace.json").read_text(encoding="utf-8"))
            self.assertEqual(claude_mkt["plugins"][0]["source"], "./")

            agents_mkt = json.loads((pkg / ".agents/plugins/marketplace.json").read_text(encoding="utf-8"))
            self.assertEqual(agents_mkt["plugins"][0]["name"], "chaos-engine")

            srv = json.loads((pkg / "server.json").read_text(encoding="utf-8"))
            self.assertIn("2025-12-11", srv["$schema"])
            self.assertEqual(srv["packages"][0]["transport"]["type"], "stdio")
            self.assertEqual(srv["packages"][0]["identifier"], "chaos-gate-mcp")


if __name__ == "__main__":
    unittest.main()
