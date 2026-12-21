"""Project .agents marketplace ownership collision rewrites our plugin paths (#421)."""

from __future__ import annotations

import importlib.util
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import runtime_root  # noqa: E402
HOSTS = runtime_root(ROOT) / "hosts.py"

def load(path: Path, name: str):
    specification = importlib.util.spec_from_file_location(name, path)
    if specification is None or specification.loader is None:
        raise RuntimeError("host controller test module could not be loaded")
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module

class AgentsCollision421Tests(unittest.TestCase):
    def test_agents_collision_rewrites_chaos_plugin_sources(self):
        module = load(HOSTS, "chaos_engine_agents_collision_421")
        module.consume_merge_handoffs()
        owned = {
            "name": "chaos-engine",
            "source": {"source": "local", "path": module.agents_plugin_path("chaos-engine")},
            "policy": {"installation": "INSTALLED_BY_DEFAULT", "authentication": "ON_INSTALL", },
            "category": "Developer Tools",
        }
        dotted = {"name": "chaos-engine", "source": {"source": "local", "path": "./plugins/chaos-engine"}, "policy": dict(owned["policy"]), "category": "Developer Tools", "extra": "user-field", }
        bare = {"name": "chaos-engine-extra", "source": {"source": "local", "path": "plugins/chaos-engine"}, "extra": "also-user", }
        foreign = {"name": "unrelated", "source": {"source": "local", "path": "vendor/unrelated"}, }
        self.assertFalse(module._owned_plugin_row(dotted, owned))
        self.assertFalse(module._owned_plugin_row(bare, owned))
        before = {relative: None for relative in module.managed_paths()}
        before[".agents/plugins/marketplace.json"] = json.dumps({"name": "project", "plugins": [dotted, bare, foreign]}).encode()
        rendered = json.loads(module.desired_content(before)[".agents/plugins/marketplace.json"])
        rows = rendered["plugins"]
        self.assertEqual("plugins/chaos-engine", rows[0]["source"]["path"])
        self.assertEqual("user-field", rows[0]["extra"])
        self.assertEqual("plugins/chaos-engine", rows[1]["source"]["path"])
        self.assertEqual("vendor/unrelated", rows[2]["source"]["path"])
        notes = module.consume_merge_handoffs()
        self.assertIn(".agents/plugins/marketplace.json", [note["path"] for note in notes], )
        self.assertTrue(any("unknown ownership" in note["reason"] for note in notes))

if __name__ == "__main__":
    unittest.main()
