"""Issue 461: untracked host file removals must be marked as removals in dry-run.

The upgrade dry-run plan must match what the upgrade will do to
.cursor/hooks.json and .opencode/plugins/chaos-engine/index.js.
A removal is marked only when the real uninstall would unlink that file.
.agents/hooks.json is not a removal when an installed receipt would write it back.
"""

from __future__ import annotations

import importlib.util
import json
import os
import tempfile
import unittest
import unittest.mock as mock
from contextlib import contextmanager
from pathlib import Path

from tests.scripts import test_chaos_engine_bootstrap as bootstrap_tests
from runtime.repo_layout import ensure_import_path, installer_entry, runtime_root  # noqa: E402

COMMIT = "3" * 40
SOURCE_SKILL = b"new core skill\n"
INSTALLED_SKILL = b"old core skill\n"
SOURCE_README = b"new readme\n"
INSTALLED_README = b"old readme\n"
ADDED = b"new only\n"
REMOVED = b"old only\n"
RETIRED_BYTES = b"retired shim"

def _sha(content: bytes) -> str:
    import hashlib
    return hashlib.sha256(content).hexdigest()

@contextmanager
def _dry_run_env():
    keys = (
        "CHAOS_ENGINE_DRY_RUN",
        "CHAOS_ENGINE_QUIET",
        "CHAOS_ENGINE_OFFLINE",
        "CHAOS_ENGINE_KEEP_EDITS",
        "CHAOS_ENGINE_FORCE",
        "CHAOS_ENGINE_CONSUMER",
        "CHAOS_ENGINE_HOST",
        "CLAUDE_CODE_ENTRYPOINT",
        "CLAUDE_PLUGIN_ROOT",
        "CODEX_HOME",
        "GROK_HOOK_EVENT",
        "CURSOR_AGENT",
        "CURSOR_CONVERSATION_ID",
    )
    saved = {key: os.environ.get(key) for key in keys}
    for key in keys:
        os.environ.pop(key, None)
    os.environ["CHAOS_ENGINE_DRY_RUN"] = "1"
    os.environ["CHAOS_ENGINE_QUIET"] = "1"
    try:
        yield
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

def _source_payload() -> dict[str, bytes]:
    return {"skills/chaos-engine/SKILL.md": SOURCE_SKILL, "README.md": SOURCE_README, "add-me.txt": ADDED, }

def _hosts_module():
    from types import SimpleNamespace
    return SimpleNamespace(read_receipt=lambda project: ({"after": {}}, b""), retired_receipt_paths=lambda previous_after: (), )

def _written_hook_surfaces() -> dict[str, str]:
    """Hook surfaces the upgrade writes: receipt paths plus receipt shims."""
    from runtime.hook_surfaces import HOOK_SURFACE_PATHS
    from runtime.hosts import managed_paths

    shim_paths = {".cursor/hooks.json", ".opencode/plugins/chaos-engine/index.js", ".agents/hooks.json", }
    written_paths = set(managed_paths()) | shim_paths
    return {host: relative for host, relative in HOOK_SURFACE_PATHS.items() if relative in written_paths}

def _shim_gated_hosts() -> frozenset[str]:
    return frozenset({"cursor", "opencode", "antigravity"})

def _manifest_project(temporary: str, extra_files: dict[str, bytes] | None = None, *, with_skill: bool = False) -> Path:
    project = Path(temporary) / "project"
    project.mkdir()
    core = project / ".chaos-engine"
    core.mkdir()
    files = {"README.md": _sha(INSTALLED_README)}
    if with_skill:
        files["skills/chaos-engine/SKILL.md"] = _sha(INSTALLED_SKILL)
    (core / "manifest.json").write_text(json.dumps({"files": files}), encoding="utf-8")
    for rel, data in (extra_files or {}).items():
        target = project / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    return project

def _install_dry_run(case: unittest.TestCase, project: Path, *, hosts: str | None = None, live_hosts: bool = False, module=None):
    module = module or bootstrap_tests.load()
    with _dry_run_env():
        opener, _calls = bootstrap_tests.ChaosEngineBootstrapTest.opener(case, [(COMMIT, "")])
        kwargs: dict[str, object] = {"repository": "ShaftHQ/SHAFT_ENGINE", "branch": "main", "skip_tools": True, "opener": opener}
        if hosts is not None:
            kwargs["hosts"] = hosts
        patches = [mock.patch.object(bootstrap_tests, "source_payload", return_value=_source_payload()), mock.patch.object(module, "_prepare_shaft_addons", return_value=None), ]
        if not live_hosts:
            patches.append(mock.patch.object(module, "_dry_run_hosts_module", return_value=_hosts_module()))
        with patches[0], patches[1]:
            if len(patches) == 3:
                with patches[2]:
                    return module.install_latest(project, **kwargs)
            return module.install_latest(project, **kwargs)

def _uninstall_unlinks(project: Path, host: str, relative: str) -> bool:
    """True when the real host uninstall would unlink this file. The project stays put."""
    import runtime.hook_surfaces as surfaces

    uninstall = getattr(surfaces, f"uninstall_{host}", None)
    if not callable(uninstall):
        return False
    target = project / relative
    if not target.is_file() or target.is_symlink():
        return False
    with tempfile.TemporaryDirectory() as temporary:
        copy_root = Path(temporary)
        copy = copy_root / relative
        copy.parent.mkdir(parents=True, exist_ok=True)
        copy.write_bytes(target.read_bytes())
        try:
            uninstall(copy_root)
        except (OSError, ValueError, TypeError):
            return False
        return not copy.exists()

class TestIssue461UpgradeDryRun(unittest.TestCase):
    def test_cursor_and_opencode_dry_run_plans(self):
        # assert-justified: table-driven subTest consolidation preserves every dry-run assertion (#715)
        owned_cursor = (json.dumps({"hooks": {"SessionStart": [{"command": "hooks/launch.py"}]}}) + "\n").encode()
        foreign_cursor = (json.dumps({"hooks": {"SessionStart": [{"command": "some/foreign/command"}]}}) + "\n").encode()
        oc_marker = b"// ChaosEngine guard bridge\n// some plugin config\n"
        oc_plain = b"// opencode plugin\n"
        cases = (
            (".cursor/hooks.json", owned_cursor, "claude", "remove", True),
            (".cursor/hooks.json", foreign_cursor, "claude", None, False),
            (".cursor/hooks.json", foreign_cursor, "cursor", "write", False),
            (".cursor/hooks.json", owned_cursor, None, "write", False),
            (".opencode/plugins/chaos-engine/index.js", oc_marker, "claude", "remove", True),
            (".opencode/plugins/chaos-engine/index.js", oc_plain, "claude", None, False),
            (".opencode/plugins/chaos-engine/index.js", oc_marker, "opencode", "write", False),
            (".opencode/plugins/chaos-engine-receipt.js", b"// ChaosEngine research-receipt shim\nowned\n", "claude", "remove", True),
        )
        for rel, body, hosts, expected, untracked in cases:
            with self.subTest(rel=rel, hosts=hosts, expected=expected), tempfile.TemporaryDirectory() as tmp:
                project = _manifest_project(tmp, {rel: body}, with_skill=True)
                res = _install_dry_run(self, project, hosts=hosts)
                self.assertEqual("dry-run", res["status"])
                plans = {str(r["path"]): r for r in res["plan"]}
                if expected is None:
                    self.assertNotIn(rel, plans)
                elif expected == "remove":
                    self.assertEqual("remove", plans[rel]["action"])
                    self.assertIs(bool(plans[rel].get("untracked", False)), untracked)
                else:
                    self.assertIn(plans[rel]["action"], {"add", "update"})
                    self.assertNotEqual("remove", plans[rel]["action"])
                self.assertEqual(body, (project / rel).read_bytes())

    def test_curl_bootstrap_loads_hook_surfaces_from_the_installed_tree(self):
        """A bootstrap with no runtime sibling still plans an owned removal."""
        root = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory() as temporary:
            temp = Path(temporary)
            alone = temp / "alone"
            alone.mkdir()
            bootstrap_path = alone / "bootstrap.py"
            ensure_import_path(root)
            bootstrap_path.write_bytes(installer_entry(root, "bootstrap.py").read_bytes())
            self.assertFalse((alone / "runtime").exists())
            original = (json.dumps({"hooks": {"SessionStart": [{"command": "hooks/launch.py"}]}}) + "\n").encode()
            project = _manifest_project(temporary, {".cursor/hooks.json": original, ".chaos-engine/runtime/hook_surfaces.py": (runtime_root(root) / "hook_surfaces.py").read_bytes()})
            spec = importlib.util.spec_from_file_location("ce_bootstrap_alone_461", bootstrap_path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            self.assertNotIn("runtime/hook_surfaces.py", _source_payload())
            res = _install_dry_run(self, project, hosts="claude", module=module)
            plans = {str(r["path"]): r for r in res["plan"]}
            self.assertEqual("remove", plans[".cursor/hooks.json"]["action"])
            self.assertTrue(plans[".cursor/hooks.json"].get("untracked"))
            self.assertEqual(original, (project / ".cursor/hooks.json").read_bytes())

    def test_written_hook_surfaces_are_in_the_dry_run_plan(self):
        """No host flag lists every HOOK_SURFACE path the upgrade writes, as a shim write."""
        written = _written_hook_surfaces()
        self.assertTrue(written)
        with tempfile.TemporaryDirectory() as temporary:
            project = _manifest_project(temporary)
            result = _install_dry_run(self, project)
        self.assertEqual("dry-run", result["status"])
        plan_paths = {str(row["path"]): row for row in result["plan"]}
        missing = [path for path in written.values() if path not in plan_paths]
        self.assertFalse(missing, f"upgrade-written hook surfaces missing from dry-run: {missing}", )
        for host, path in written.items():
            self.assertIn(plan_paths[path]["action"], {"add", "update"}, host)
            self.assertNotEqual("remove", plan_paths[path]["action"], host)

    def test_receipt_hook_surfaces_stay_planned_when_not_selected(self):
        """Explicit --hosts leaves unselected foreign hook surfaces untouched (#742); default plans all (#461)."""
        from runtime.hosts import managed_paths

        written = _written_hook_surfaces()
        managed = set(managed_paths())
        required = {host: path for host, path in written.items() if path in managed and host not in _shim_gated_hosts()}
        self.assertGreaterEqual(set(required), {"claude", "codex", "copilot", "gemini", "grok"})
        with tempfile.TemporaryDirectory() as temporary:
            project = _manifest_project(temporary)
            originals: dict[str, bytes] = {}
            for path in required.values():
                target = project / path
                target.parent.mkdir(parents=True, exist_ok=True)
                originals[path] = b'{"foreign": true}\n'
                target.write_bytes(originals[path])
            selective = _install_dry_run(self, project, hosts="cursor")
            self.assertEqual("dry-run", selective["status"])
            selective_paths = {str(row["path"]): row for row in selective["plan"]}
            for host, path in required.items():
                self.assertNotIn(path, selective_paths, host)
                self.assertEqual(originals[path], (project / path).read_bytes(), host)

            result = _install_dry_run(self, project)
            self.assertEqual("dry-run", result["status"])
            plan_paths = {str(row["path"]): row for row in result["plan"]}
            for host, path in required.items():
                self.assertIn(path, plan_paths, host)
                self.assertEqual("update", plan_paths[path]["action"], host)
                self.assertFalse(plan_paths[path].get("untracked", False), host)
                self.assertEqual(originals[path], (project / path).read_bytes(), host)

    def test_removal_only_when_uninstall_unlinks_an_owned_file(self):
        """Untracked remove only if uninstall unlinks. A kept or foreign file is not a removal."""
        written = _written_hook_surfaces()
        with tempfile.TemporaryDirectory() as temporary:
            project = _manifest_project(temporary)
            originals: dict[str, bytes] = {}
            foreign = b'{"hooks": {"SessionStart": [{"command": "some/foreign/command"}]}}\n'
            for path in written.values():
                target = project / path
                target.parent.mkdir(parents=True, exist_ok=True)
                originals[path] = foreign
                target.write_bytes(foreign)
            cursor = ".cursor/hooks.json"
            originals[cursor] = (json.dumps({"hooks": {"SessionStart": [{"command": "hooks/launch.py"}]}}) + "\n").encode()
            (project / cursor).write_bytes(originals[cursor])
            result = _install_dry_run(self, project, hosts="claude")
            self.assertEqual("dry-run", result["status"])
            plan_paths = {str(row["path"]): row for row in result["plan"]}
            for host, path in written.items():
                row = plan_paths.get(path)
                if _uninstall_unlinks(project, host, path):
                    self.assertIsNotNone(row, host)
                    self.assertEqual("remove", row["action"], host)
                    self.assertTrue(row.get("untracked") is True, host)
                elif row is not None:
                    self.assertNotEqual("remove", row["action"], host)
                self.assertEqual(originals[path], (project / path).read_bytes(), host)
            self.assertNotIn(".opencode/plugins/chaos-engine/index.js", plan_paths)
            self.assertNotIn(".agents/hooks.json", {path for path, row in plan_paths.items() if row.get("action") == "remove"}, )

    def test_agents_hooks_restored_by_receipt_are_not_removed(self):
        """hosts=claude keeps .agents/hooks.json when the installed receipt would write it back.

        The same owned file with no receipt is still a remove. Cursor stays a remove.
        """
        from runtime.hosts import RECEIPT_NAME
        from runtime.hosts import install as install_hosts

        agents = ".agents/hooks.json"
        cursor = ".cursor/hooks.json"
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "project"
            skill = project / ".chaos-engine" / "skills" / "chaos-engine"
            skill.mkdir(parents=True)
            (skill / "SKILL.md").write_text("# C\n", encoding="utf-8")
            install_hosts(project, core_commit="1" * 40)
            hooks = project / agents
            original = hooks.read_bytes()
            self.assertIn(b"hooks/launch.py", original)
            self.assertTrue(_uninstall_unlinks(project, "antigravity", agents))
            cursor_path = project / cursor
            cursor_path.parent.mkdir(parents=True, exist_ok=True)
            cursor_bytes = (json.dumps({"hooks": {"SessionStart": [{"command": "hooks/launch.py"}]}}) + "\n").encode()
            cursor_path.write_bytes(cursor_bytes)
            self.assertTrue(_uninstall_unlinks(project, "cursor", cursor))

            result = _install_dry_run(self, project, hosts="claude", live_hosts=True)
            self.assertEqual("dry-run", result["status"])
            removed = {str(r["path"]) for r in result["plan"] if r.get("action") == "remove"}
            self.assertNotIn(agents, removed)
            self.assertIn(cursor, removed)
            cursor_row = {str(r["path"]): r for r in result["plan"]}[cursor]
            self.assertEqual("remove", cursor_row["action"])
            self.assertTrue(cursor_row.get("untracked") is True)
            self.assertEqual(original, hooks.read_bytes())
            self.assertEqual(cursor_bytes, cursor_path.read_bytes())

            (project / RECEIPT_NAME).unlink()
            twin = _install_dry_run(self, project, hosts="claude", live_hosts=True)
            self.assertEqual("dry-run", twin["status"])
            twin_paths = {str(row["path"]): row for row in twin["plan"]}
            self.assertEqual("remove", twin_paths[agents]["action"])
            self.assertTrue(twin_paths[agents].get("untracked") is True)
            self.assertEqual("remove", twin_paths[cursor]["action"])
            self.assertEqual(original, hooks.read_bytes())
            self.assertEqual(cursor_bytes, cursor_path.read_bytes())
