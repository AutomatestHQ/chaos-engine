"""Issue 564: Codex marketplace source paths must exist beside each manifest."""

from __future__ import annotations

import importlib.util
import json
import ntpath
import os
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

from runtime.repo_layout import runtime_root

ROOT = Path(__file__).resolve().parents[2]
HOSTS = runtime_root(ROOT) / "hosts.py"
PLUGIN_NAMES = ("chaos-engine", "caveman", "ponytail", "icm-architect")
RESOLVE_ERROR = ("failed to resolve local marketplace source path: " "The system cannot find the file specified. (os error 2)")
SOURCE = "./plugins/chaos-engine"

def load_hosts():
    spec = importlib.util.spec_from_file_location("ce_hosts_issue_564", HOSTS)
    if spec is None or spec.loader is None:
        raise RuntimeError("hosts.py could not be loaded")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

def windows_joined_dir(base: Path) -> Path:
    """Local directory for ntpath.normpath(ntpath.join(base, './plugins/chaos-engine'))."""
    windows = ntpath.normpath(ntpath.join(os.fspath(base), SOURCE))
    if os.name == "nt":
        return Path(windows)
    parts = windows.split("\\")
    if parts and parts[0] == "":
        return Path("/", *parts[1:])
    return Path(*parts)

def seed_plugins(project: Path) -> None:
    for name in PLUGIN_NAMES:
        plugin = project / "plugins" / name
        manifest = plugin / ".codex-plugin" / "plugin.json"
        manifest.parent.mkdir(parents=True)
        manifest.write_text(json.dumps({"name": name, "version": "1.2.3"}) + "\n", encoding="utf-8", )
        (plugin / "marker.txt").write_text(name + "\n", encoding="utf-8")

def tree_files(path: Path) -> dict[str, bytes]:
    files: dict[str, bytes] = {}
    for item in path.rglob("*"):
        if item.is_symlink():
            raise AssertionError(f"symlink in plugin tree: {item}")
        if item.is_file():
            files[item.relative_to(path).as_posix()] = item.read_bytes()
    return files

class CodexMarketplaceSourceTests(unittest.TestCase):
    def test_codex_marketplace_materializes_manifest_relative_sources(self):
        module = load_hosts()
        with tempfile.TemporaryDirectory() as temporary:
            root_dir = Path(temporary)
            project = root_dir / "consumer"
            data = root_dir / "data"
            seed_plugins(project)
            with mock.patch.dict(os.environ, {"XDG_DATA_HOME": str(data), "LOCALAPPDATA": str(data)}, ):
                bundle, _, _, _ = module.prepare_activation_bundle(project)

            codex_manifest = bundle / ".codex-plugin"
            agents_manifest = bundle / ".agents" / "plugins"
            expected = [windows_joined_dir(codex_manifest), windows_joined_dir(agents_manifest), windows_joined_dir(bundle), ]
            bundle_tree = tree_files(expected[2])
            self.assertTrue(bundle_tree)
            for path in expected:
                self.assertTrue(path.is_dir(), path)
                self.assertFalse(path.is_symlink(), path)
                self.assertFalse(module.is_link_or_reparse(path), path)
                self.assertEqual(bundle_tree, tree_files(path))
            for name in PLUGIN_NAMES:
                for manifest_dir in (codex_manifest, agents_manifest, bundle):
                    sibling = manifest_dir / "plugins" / name
                    self.assertTrue(sibling.is_dir(), sibling)
                    self.assertFalse(sibling.is_symlink(), sibling)

            codex = json.loads((codex_manifest / "marketplace.json").read_text(encoding="utf-8"))
            agents = json.loads((agents_manifest / "marketplace.json").read_text(encoding="utf-8"))
            claude = json.loads((bundle / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
            for document in (codex, agents):
                for item in document["plugins"]:
                    self.assertEqual(f"./plugins/{item['name']}", item["source"]["path"])
                    self.assertTrue(item["source"]["path"].startswith("./"))
            for item in claude["plugins"]:
                self.assertEqual(f"./plugins/{item['name']}", item["source"])
                self.assertTrue(item["source"].startswith("./"))
            self.assertEqual("plugins/chaos-engine", module.agents_plugin_path("chaos-engine"))
            self.assertNotIn(".", module.agents_plugin_path("chaos-engine").split("/"))

    def test_codex_marketplace_resolve_error_keeps_project_install_py(self):
        module = load_hosts()
        with tempfile.TemporaryDirectory() as temporary:
            root_dir = Path(temporary)
            project = root_dir / "consumer"
            data = root_dir / "data"
            seed_plugins(project)
            install_py = project / ".chaos-engine" / "install.py"
            install_py.parent.mkdir(parents=True)
            payload = b"print('keep')\n"
            install_py.write_bytes(payload)
            added = False

            def runner(command, **_options):
                nonlocal added
                joined = " ".join(command[1:])
                if "marketplace add" in joined:
                    added = True
                    return mock.Mock(returncode=0, stdout="{}", stderr="")
                if added:
                    raise RuntimeError(RESOLVE_ERROR)
                if "marketplace list" in joined:
                    return mock.Mock(returncode=0, stdout=json.dumps({"marketplaces": []}), stderr="", )
                if "plugin list" in joined:
                    return mock.Mock(returncode=0, stdout=json.dumps({"installed": [], "available": []}), stderr="", )
                raise AssertionError(command)

            with mock.patch.dict(os.environ, {"XDG_DATA_HOME": str(data), "LOCALAPPDATA": str(data)}, ):
                with self.assertRaises(RuntimeError) as caught:
                    module.activate_detected_plugins(project, runner=runner, which=lambda name: name if name == "codex" else None, )
            self.assertTrue(added)
            self.assertTrue(install_py.is_file())
            self.assertEqual(payload, install_py.read_bytes())

    def test_issue_607_fresh_marketplace_enoent_invisible_and_already_added(self):
        import contextlib
        import io

        module = load_hosts()
        with tempfile.TemporaryDirectory() as temporary:
            root_dir = Path(temporary)
            data = root_dir / "data"
            for scenario in ("enoent", "invisible", "already_added"):
                project = root_dir / f"consumer_{scenario}"
                skill = project / ".chaos-engine/skills/chaos-engine/SKILL.md"
                skill.parent.mkdir(parents=True)
                skill.write_text("# ChaosEngine\n", encoding="utf-8")
                seed_plugins(project)
                module.install(project, core_commit="1" * 40)
                install_py = project / ".chaos-engine" / "install.py"
                install_py.write_bytes(b"print('keep')\n")
                payload = install_py.read_bytes()
                state = {"adds": [], "path": "", "name": ""}

                def runner(command, **_options):
                    joined = " ".join(command[1:])
                    if "marketplace add" in joined:
                        state["adds"].append(command[4] if len(command) > 4 else "")
                        state["path"] = command[4] if len(command) > 4 else ""
                        state["name"] = Path(state["path"]).name if state["path"] else ""
                        if scenario == "enoent":
                            return mock.Mock(returncode=1, stdout="", stderr=RESOLVE_ERROR)
                        if scenario == "already_added":
                            return mock.Mock(returncode=1, stdout=json.dumps({"alreadyAdded": True}), stderr="")
                        return mock.Mock(returncode=0, stdout="{}", stderr="")
                    if "marketplace list" in joined:
                        rows = [{"name": state["name"], "root": state["path"]}] if (scenario == "already_added" and state["path"]) else []
                        return mock.Mock(returncode=0, stdout=json.dumps({"marketplaces": rows}), stderr="")
                    if "plugin list" in joined:
                        recs = []
                        if scenario == "already_added" and state["path"]:
                            for p in PLUGIN_NAMES:
                                ver = json.loads((project / "plugins" / p / ".codex-plugin" / "plugin.json").read_text(encoding="utf-8"))["version"]
                                recs.append({"pluginId": f"{p}@{state['name']}", "version": ver, "installed": True, "enabled": True, "source": {"path": str(Path(state["path"]) / f"plugins/{p}")}})
                        return mock.Mock(returncode=0, stdout=json.dumps({"installed": recs, "available": []}), stderr="")
                    if "plugin add" in joined:
                        return mock.Mock(returncode=0, stdout="{}", stderr="")
                    raise AssertionError(command)

                stderr = io.StringIO()
                with mock.patch.dict(os.environ, {"XDG_DATA_HOME": str(data), "LOCALAPPDATA": str(data)}), \
                        mock.patch.object(module, "codex_child_sees_path", return_value=(scenario != "invisible")), \
                        contextlib.redirect_stderr(stderr):
                    receipt = module.activate_detected_plugins(project, runner=runner, which=lambda n: n if n == "codex" else None)
                if scenario == "enoent":
                    p = receipt["codexMarketplacePath"]
                    self.assertEqual(state["adds"], [p, p])
                    self.assertIn(f"ChaosEngine Codex marketplace path: {p}", stderr.getvalue())
                    self.assertIn("CE-INSTALL-CODEX-MARKETPLACE", receipt["codexMarketplaceError"])
                    self.assertTrue(Path(p).is_dir())
                    self.assertEqual([], receipt["createdMarketplaces"])
                elif scenario == "invisible":
                    self.assertEqual([], state["adds"])
                    self.assertIn("child cannot resolve", receipt["codexMarketplaceError"])
                    self.assertTrue(Path(receipt["codexMarketplacePath"]).is_absolute())
                else:
                    self.assertNotIn("codexMarketplaceError", receipt)
                    self.assertEqual(["codex"], receipt["createdMarketplaces"])
                    self.assertEqual("healthy", receipt["clients"]["codex"]["status"])
                self.assertEqual(payload, install_py.read_bytes())
