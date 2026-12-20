"""Regression coverage for #486 (contract-test grep) and #487 (component opt-out trace)."""

from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from runtime.repo_layout import ensure_import_path, installer_entry, manifest_path, runtime_root, skills_root  # noqa: E402
ensure_import_path(ROOT)


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"unable to load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ContractTestGrep486Tests(unittest.TestCase):
    def test_contract_test_grep_targets_finds_always_loaded_and_removed_ref_tests(self):
        tip = _load(skills_root(ROOT) / "local-agency/scripts/tip_preflight.py", "ce_tip_486")
        hits = tip.contract_test_grep_targets(ROOT, ["skills/chaos-engine/SKILL.md"], removed_paths=["references/delivery-cycle.md"], )
        self.assertIn("skills/chaos-engine/SKILL.md", hits)
        self.assertTrue(len(hits["skills/chaos-engine/SKILL.md"]) >= 1)
        self.assertIn("references/delivery-cycle.md", hits)
        self.assertTrue(any("test_merge_gate.py" in item for item in hits["references/delivery-cycle.md"]))

    def test_pre_done_gate_requires_contract_tests_for_always_loaded_or_ref_edits(self):
        pre_done = _load(runtime_root(ROOT) / "pre_done_review.py", "ce_pre_done_486")
        obs = {"proofs": [{"id": "unit", "ran": True}], "edited_always_loaded_or_refs": ["skills/chaos-engine/SKILL.md"], }
        findings = pre_done.mechanical_problems(obs)
        self.assertTrue(any("#486" in item for item in findings))
        obs["contract_tests_run"] = True
        self.assertEqual([], pre_done.mechanical_problems(obs))


class ComponentOptOut487Tests(unittest.TestCase):
    def test_mempalace_opt_out_keeps_sibling_setup_host_render_doctor_and_repair(self):
        deps = _load(runtime_root(ROOT) / "dependencies.py", "ce_deps_487")
        hosts = _load(runtime_root(ROOT) / "hosts.py", "ce_hosts_487")
        inst = _load(installer_entry(ROOT, "install.py"), "ce_inst_487")
        spec = json.loads((manifest_path(ROOT, "dependencies.json")).read_text(encoding="utf-8"))

        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "proj"
            project.mkdir()
            (project / ".chaos-engine-state").mkdir()
            (project / ".chaos-engine-state" / "bundle-options.json").write_text(json.dumps({"enabled": {"memory": True, "mempalace": False, "graphify": True}}), encoding="utf-8", )
            # Account receipt intentionally omits mempalace executables; sibling graphify/memory present.
            local = {name: {"healthy": True, "status": "healthy", "version": "1.0", "detail": "passed"} for name in ("uv", "python", "node", "java", "mempalace", "graphify", "memory", "context7")}
            commands = {"uv": "/tools/uv", "npm": "/tools/npm", "graphify": "/tools/graphify", "memory": "/tools/memory", "memory-mcp": "/tools/memory-mcp", }
            seen_plans: list[dict] = []

            def fake_plan(_proj, cmds):
                seen_plans.append(dict(cmds))
                return [["/tools/graphify", "extract", ".", "--code-only"]] if "graphify" in cmds else []

            with mock.patch.object(deps, "discover_account_commands", return_value=(local, commands)), \
                 mock.patch.object(deps, "resolve_account_actions", return_value={k: {"action": "reused"} for k in local}), \
                 mock.patch.object(deps, "_resolve_account_python", return_value=(None, None, "")), \
                 mock.patch.object(deps, "account_tool_plan", return_value={}), \
                 mock.patch.object(deps, "project_setup_plan", side_effect=fake_plan), \
                 mock.patch.object(deps, "_run_project_setup_command") as run_cmd, \
                 mock.patch.object(deps, "write_account_receipt", return_value={"ok": True}):
                deps.install_account_dependencies(project, spec, runner=lambda *_a, **_k: None, allow_root=True, disabled_components=("mempalace",), )
            self.assertEqual(1, len(seen_plans))
            self.assertNotIn("mempalace", seen_plans[0])
            self.assertIn("graphify", seen_plans[0])
            self.assertIn("memory", seen_plans[0])
            run_cmd.assert_called_once()

            # Host MCP rendering succeeds without mempalace executable in commands.
            mcp_bytes = hosts.json_content(None, account_commands=commands, with_mcp=True, project=project, )
            mcp_doc = json.loads(mcp_bytes.decode("utf-8"))
            servers = mcp_doc.get("mcpServers", {})
            self.assertIn("chaosengine-memory", servers)
            self.assertNotIn("chaosengine-mempalace", servers)

            # Doctor treats intentionally opted-out mempalace cleanly without blocking sibling health.
            fix_next = inst.component_fix_next("mempalace", {"status": "absent", "taskImpact": "required", "intentionalSkip": True}, )
            self.assertIsNone(fix_next)


if __name__ == "__main__":
    unittest.main()
