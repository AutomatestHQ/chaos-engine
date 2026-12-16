"""CLI over MCP, user-home skill collisions, portable learn/deep-research runners."""

from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import references_root, runtime_root, skills_root  # noqa: E402


def load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    if spec.loader is None:
        raise ImportError(f"unable to load {path}")
    spec.loader.exec_module(module)
    return module


class CliOverMcpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.policy = load(runtime_root(ROOT) / "mcp_policy.py", "ce_mcp_policy_cli")
        cls.learn = load(runtime_root(ROOT) / "learn_traces.py", "ce_learn_traces")
        cls.research = load(runtime_root(ROOT) / "deep_research.py", "ce_deep_research")

    def test_heal_prompt_prefers_gh_and_cli(self):
        self.assertIn("CLI over MCP", self.policy.HEAL_PROMPT)
        self.assertIn("gh exists and is configured", self.policy.HEAL_PROMPT)
        self.assertNotIn("Leave an existing GitHub MCP config unchanged", self.policy.HEAL_PROMPT)

    def test_user_skill_collision_detected(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            target = home / ".claude" / "skills" / "graphify"
            target.mkdir(parents=True)
            (target / "SKILL.md").write_text("x\n", encoding="utf-8")
            error = self.policy.user_skill_collision_error(home)
            self.assertIsNotNone(error)
            self.assertIn("graphify", error)

    def test_user_skill_collision_absent_when_clean(self):
        with tempfile.TemporaryDirectory() as temporary:
            self.assertIsNone(self.policy.user_skill_collision_error(Path(temporary)))

    def test_learn_traces_collect_writes_manifest(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            out = home / "run"
            manifest = self.learn.collect(home, out)
            self.assertEqual(1, manifest["schemaVersion"])
            self.assertTrue((out / "manifest.json").is_file())
            self.assertIn("sessions", manifest)
            self.assertIn("dropped", manifest)

    def test_deep_research_init_writes_run(self):
        with tempfile.TemporaryDirectory() as temporary:
            out = Path(temporary) / "run"
            run = self.research.init("token skills", out, 4)
            self.assertEqual("token skills", run["query"])
            self.assertEqual(["plan", "research", "verify", "report"], run["phases"])
            self.assertTrue((out / "run.json").is_file())

    def test_omit_github_from_defaults(self):
        servers = {"github": {}, "keep": {}}
        self.assertEqual({"keep": {}}, self.policy.omit_github_from_defaults(servers))

    def test_omit_product_mcp_from_defaults(self):
        # #5943 FR-005: CE catalog never publishes shaft-mcp.
        servers = {"shaft-mcp": {}, "shaft_mcp": {}, "keep": {}}
        self.assertEqual({"keep": {}}, self.policy.omit_product_mcp_from_defaults(servers), )
        self.assertTrue(self.policy.is_product_mcp_id("shaft-mcp"))
        self.assertFalse(self.policy.is_product_mcp_id("chaosengine-memory"))

    def test_router_lists_prefer_cli_and_runners(self):
        from runtime import harness_index
        from runtime.repo_layout import manifest_path
        skill = (skills_root(ROOT) / "chaos-engine/SKILL.md").read_text(encoding="utf-8")
        catalog = harness_index.render_brain_catalog(json.loads(manifest_path(ROOT, "harness-index.json").read_text(encoding="utf-8")))
        self.assertIn("chaos-engine tool brain catalog", skill)
        self.assertIn("prefer-cli-over-mcp.md", catalog)
        self.assertTrue((references_root(ROOT) / "prefer-cli-over-mcp.md").is_file())
        learn = (references_root(ROOT) / "learn-traces.md").read_text(encoding="utf-8")
        self.assertIn("learn_traces.py", learn)
        self.assertIn("learn --out", learn)
        self.assertIn("actions.json", learn)
        research = (references_root(ROOT) / "deep-research.md").read_text(encoding="utf-8")
        self.assertIn("deep_research.py", research)

    def test_nine_hosts_and_report_only_tool_bytes(self):
        hosts = {"claude", "codex", "grok", "gemini", "copilot", "opencode", "cursor", "antigravity", "grok-bot", }
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary) / "home"
            home.mkdir()
            mcp_ids = {host for host, _path in self.policy.user_mcp_paths(home)}
            skill_ids = {host for host, _path in self.policy.user_skill_roots(home)}
            self.assertTrue(hosts <= mcp_ids)
            self.assertTrue(hosts <= skill_ids)
            self.assertIn("agents", skill_ids)
            self.assertIn("copilot-intellij", mcp_ids)
            antigravity = dict(self.policy.user_mcp_paths(home))["antigravity"]
            self.assertTrue(str(antigravity).endswith(".gemini/config/mcp_config.json"))
            project = Path(temporary) / "proj"
            settings = project / ".gemini" / "settings.json"
            settings.parent.mkdir(parents=True)
            settings.write_text(json.dumps({"mcpServers": {"mempalace": {"env": {"MEMPALACE_BACKEND": "chroma"}, "tools": [{"name": "palace_query"}], }}}), encoding="utf-8", )
            overlay = load(runtime_root(ROOT) / "overlay_match.py", "ce_overlay_cli_ws3")
            mismatches = overlay.host_backend_mismatches(project)
            self.assertTrue(any(".gemini/settings.json" in item and "chroma" in item for item in mismatches))
            clean = {"status": "healthy", "components": {}}
            overlay.apply_mempalace_backend_doctor(clean, Path(temporary) / "empty")
            row = clean["components"]["mcp-tool-bytes"]
            self.assertEqual("healthy", clean["status"])
            self.assertTrue(row["reportOnly"])
            self.assertEqual("advisory", row["taskImpact"])
            self.assertEqual("healthy", row["status"])
            self.assertNotIn("windows-mcp-python", clean["components"])


if __name__ == "__main__":
    unittest.main()
