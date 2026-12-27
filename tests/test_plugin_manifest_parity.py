import sys as _s; from pathlib import Path as _P; _s.path.insert(0, str(_P(__file__).resolve().parents[1]))  # noqa: E402,E702
from tests.support import _TD, _rt  # noqa: E402
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.ci import assemble_chaos_engine_plugin as asm


class PluginManifestParityTests(unittest.TestCase):
    def test_six_manifest_multi_host_parity_and_mcp_server_json(self) -> None:
        version = asm.engine_version(ROOT)
        with _TD() as tmp:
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
                doc = json.loads(_rt(pkg / rel))
                self.assertEqual(doc["version"], version, rel)

            claude_mkt = json.loads(_rt(pkg / ".claude-plugin/marketplace.json"))
            self.assertEqual(claude_mkt["plugins"][0]["source"], "./")

            agents_mkt = json.loads(_rt(pkg / ".agents/plugins/marketplace.json"))
            self.assertEqual(agents_mkt["plugins"][0]["name"], "chaos-engine")

            srv = json.loads(_rt(pkg / "server.json"))
            self.assertIn("2025-12-11", srv["$schema"])
            self.assertEqual(srv["packages"][0]["transport"]["type"], "stdio")
            self.assertEqual(srv["packages"][0]["identifier"], "chaos-gate-mcp")


if __name__ == "__main__":
    unittest.main()
