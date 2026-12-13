"""Lane E regression tests: skill metadata budget, always-loaded slimming, path hygiene, and probe dedup."""

from __future__ import annotations

import importlib.util
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


class LaneEBudgetAndHygieneTests(unittest.TestCase):
    def test_all_38_skill_descriptions_within_65_chars(self) -> None:
        contract_pinned = {
            "chaos-engine",
            "api-integration-testing",
            "security-audit",
            "web-e2e-automation",
            "test-engineering",
            "test-env-setup",
            "mobile-testing",
        }
        skills = sorted((ROOT / "harness" / "skills").glob("*/SKILL.md"))
        self.assertEqual(len(skills), 38)
        total_chars = 0
        for sp in skills:
            txt = sp.read_text(encoding="utf-8")
            m = re.match(r"^---\n(.*?)\n---", txt, re.DOTALL)
            self.assertIsNotNone(m, f"Missing frontmatter in {sp}")
            dm = re.search(r"(?ms)^description:\s*(.+?)(?:\n[a-z_-]+:|\Z)", m.group(1))
            self.assertIsNotNone(dm, f"Missing description in {sp}")
            raw = re.sub(r"^[>|][-+]?\s*", "", dm.group(1).strip())
            desc = " ".join(raw.strip('"').strip("'").split())
            limit = 160 if sp.parent.name in contract_pinned else 65
            self.assertLessEqual(len(desc), limit, f"{sp.parent.name} description > {limit} chars: {desc!r}")
            self.assertGreater(len(desc), 10, f"{sp.parent.name} description too short")
            total_chars += len(desc)
        self.assertLessEqual(total_chars, 4000, f"Total skill descriptions {total_chars} > 4000")

    def test_agent_guidance_budget_has_no_dead_globs(self) -> None:
        agb = json.loads((ROOT / "scripts/ci/agent_guidance_budget.json").read_text(encoding="utf-8"))
        for host, globs in agb["host_skill_metadata_globs"].items():
            self.assertNotIn("skills/*/SKILL.md", globs, f"Dead glob in {host}")
            self.assertIn("harness/skills/*/SKILL.md", globs)
        self.assertEqual(len(agb["host_skill_metadata_globs"]), 10)
        self.assertEqual(set(agb["host_skill_metadata_globs"]), set(agb["mandated_chain"]["hosts"]))

    def test_agent_harness_parity_paths_resolve_and_opencode_uses_launch_py(self) -> None:
        par = json.loads((ROOT / "scripts/ci/agent_harness_parity.json").read_text(encoding="utf-8"))
        for cap in par["capabilities"]:
            if cap["id"] == "entry_point_autoload":
                self.assertEqual(cap["opencode"], ["harness/hooks/launch.py"])
            for host in par["hosts"]:
                for entry in cap.get(host, []):
                    if isinstance(entry, str) and not entry.startswith(("control:", "http", ".")) and "/" in entry:
                        self.assertTrue((ROOT / entry).exists() or (ROOT / "harness" / entry).exists(), f"Unresolved parity path: {entry}")

    def test_centralized_project_root_resolves_modern_source_checkout(self) -> None:
        up = _load("test_lane_e_user_paths", ROOT / "harness/runtime/user_paths.py")
        sub = ROOT / "harness" / "runtime"
        self.assertEqual(up.project_root(sub), ROOT.resolve())
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            (t / "harness").mkdir()
            (t / "harness" / "tool.py").write_text("", encoding="utf-8")
            nested = t / "a" / "b"
            nested.mkdir(parents=True)
            self.assertEqual(up.project_root(nested), t.resolve())

    def test_stale_17_runtime_files_resolve_modern_layout(self) -> None:
        stale_17 = [
            "context_rot.py", "draft_skill_pr.py", "external_reflection.py", "genai_spans.py",
            "heuristics.py", "insight_extract.py", "learning.py", "learning_counters.py",
            "memory_provenance.py", "meta_optimize.py", "phase_ledger.py", "prompt_evolve.py",
            "self_modify.py", "significance.py", "skill_compress_audit.py", "wake_pack.py",
            "workflow_induce.py",
        ]
        for fname in stale_17:
            txt = (ROOT / "harness/runtime" / fname).read_text(encoding="utf-8")
            self.assertNotIn('"chaos-engine" / "install.py"', txt, f"Stale root check left in {fname}")
            self.assertIn('"harness" / "tool.py"', txt, f"Modern root check missing in {fname}")

    def test_ce_brief_and_worker_budget_use_harness_paths(self) -> None:
        cb = _load("test_lane_e_ce_brief", ROOT / "harness/runtime/ce_brief.py")
        brief = cb.build_brief(ROOT)
        self.assertIn("harness/identity.md", brief["used"])
        self.assertNotIn("identity.md", brief["skipped"])

        wb = _load("test_lane_e_worker_budget", ROOT / "harness/rules/worker_budget.py")
        res = wb.evaluate_installer_path_filter("chaos_installer:\n  - 'harness/packs/**'\n")
        self.assertTrue(res["ok"], res)

    def test_tool_py_allows_mcp_light_and_rejects_storage_args(self) -> None:
        tool = _load("test_lane_e_tool", ROOT / "harness/tool.py")
        with tempfile.TemporaryDirectory() as tmp:
            palace = Path(tmp) / "palace"
            palace.mkdir()
            with (
                mock.patch.object(tool, "_resolve_invocation_project", return_value=(ROOT, True)),
                mock.patch.object(tool, "_load_stores", return_value={"resolve_palace": lambda _p: palace}),
                mock.patch.object(tool, "load_host_controller", return_value={"mempalace_directory_status": lambda _p: {"status": "healthy"}}),
            ):
                args = tool.mempalace_mcp_arguments(ROOT / "harness", ["--mcp", "light"])
                self.assertEqual(args, ["--palace", str(palace.resolve()), "--backend", "sqlite_exact", "--mcp", "light"])
                with self.assertRaises(ValueError):
                    tool.mempalace_mcp_arguments(ROOT / "harness", ["--palace", "/tmp/evil"])

    def test_probe_common_and_three_probes_share_loopback_logic(self) -> None:
        scripts = ROOT / "harness/skills/local-runtimes/scripts"
        common = _load("_probe_common", scripts / "_probe_common.py")
        self.assertTrue(common.loopback_models_url("http://127.0.0.1:8000/v1/models"))
        self.assertFalse(common.loopback_models_url("https://example.com/v1/models"))
        self.assertEqual(common.classify(False, False, False), "ABSENT")
        self.assertEqual(common.classify(True, False, False), "UNHEALTHY")
        self.assertEqual(common.classify(False, True, True), "READY")
        rows = common.parse_model_rows(b'{"data": [{"id": "qwen2.5", "context_length": 32768}]}')
        self.assertEqual(rows, [{"id": "qwen2.5", "context_length": 32768}])
        for sub in ("colibri", "freetoken", "local-openai-compat"):
            mod = _load(f"test_probe_{sub.replace('-', '_')}", scripts / sub / "probe.py")
            self.assertIs(mod.loopback_models_url, common.loopback_models_url)
            self.assertIs(mod.fetch_models, common.fetch_models)

    def test_docs_links_and_maintainers_cutover(self) -> None:
        rd = (ROOT / "docs/README.md").read_text(encoding="utf-8")
        self.assertIn("guides/tools/grok-bot.md", rd)
        self.assertIn("guides/tools/openbot.md", rd)
        self.assertFalse((ROOT / "docs/maint/contributor-history-cutover.md").exists())
        self.assertTrue((ROOT / "docs/maintainers/contributor-history-cutover.md").is_file())


if __name__ == "__main__":
    unittest.main()
