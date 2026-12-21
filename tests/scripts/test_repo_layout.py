"""Unit tests for runtime.repo_layout dual-layout helpers."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if (ROOT / "harness").is_dir() and str(ROOT / "harness") not in sys.path:
    sys.path.insert(0, str(ROOT / "harness"))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from runtime.repo_layout import (  # noqa: E402
    agent_plugins_root,
    brand_root,
    evals_experiments_root,
    harness_root,
    hooks_root,
    install_doc,
    installer_entry,
    installer_root,
    manifest_path,
    packs_root,
    plugin_adapters_root,
    runtime_root,
    rules_root,
    tool_entry,
    vendor_root,
)

class RepoLayoutHelpersTest(unittest.TestCase):
    def test_legacy_flat_checkout(self):
        with tempfile.TemporaryDirectory() as temporary:
            repo = Path(temporary)
            (repo / "identity.md").write_text("x\n", encoding="utf-8")
            (repo / "install.py").write_text("x\n", encoding="utf-8")
            (repo / "always-loaded-budget.json").write_text("{}\n", encoding="utf-8")
            (repo / "experiments").mkdir()
            (repo / "INSTALL.md").write_text("# Install\n", encoding="utf-8")
            (repo / "assets" / "brand").mkdir(parents=True)
            self.assertEqual(harness_root(repo), repo)
            self.assertEqual(installer_root(repo), repo)
            self.assertEqual(installer_entry(repo, "install.py"), repo / "install.py")
            self.assertEqual(manifest_path(repo, "always-loaded-budget.json"), repo / "always-loaded-budget.json")
            self.assertEqual(evals_experiments_root(repo), repo / "experiments")
            self.assertEqual(install_doc(repo), repo / "INSTALL.md")
            self.assertEqual(brand_root(repo), repo / "assets" / "brand")
            self.assertEqual(runtime_root(repo), repo / "runtime")
            self.assertEqual(hooks_root(repo), repo / "hooks")
            self.assertEqual(rules_root(repo), repo / "rules")
            self.assertEqual(tool_entry(repo), repo / "tool.py")
            self.assertEqual(packs_root(repo), repo / "packs")
            self.assertEqual(vendor_root(repo), repo / "vendor")
            self.assertEqual(plugin_adapters_root(repo), repo / "plugin-adapters")
            self.assertEqual(agent_plugins_root(repo), repo / "agent-plugins")

    def test_new_harness_and_installer_layout(self):
        with tempfile.TemporaryDirectory() as temporary:
            repo = Path(temporary)
            harness = repo / "harness"
            installer = repo / "installer"
            manifests = harness / "manifests"
            harness.mkdir()
            installer.mkdir()
            manifests.mkdir()
            (harness / "identity.md").write_text("x\n", encoding="utf-8")
            (installer / "install.py").write_text("x\n", encoding="utf-8")
            (manifests / "always-loaded-budget.json").write_text("{}\n", encoding="utf-8")
            (repo / "evals" / "experiments").mkdir(parents=True)
            (repo / "experiments").mkdir()
            (repo / "docs").mkdir(parents=True)
            (repo / "docs" / "install.md").write_text("# Install\n", encoding="utf-8")
            (repo / "docs" / "brand").mkdir()
            self.assertEqual(harness_root(repo), harness)
            self.assertEqual(installer_root(repo), installer)
            self.assertEqual(installer_entry(repo, "install.py"), installer / "install.py")
            self.assertEqual(manifest_path(repo, "always-loaded-budget.json"), manifests / "always-loaded-budget.json", )
            self.assertEqual(evals_experiments_root(repo), repo / "evals" / "experiments")
            self.assertEqual(install_doc(repo), repo / "docs" / "install.md")
            self.assertEqual(brand_root(repo), repo / "docs" / "brand")
            (harness / "runtime").mkdir()
            (harness / "hooks").mkdir()
            (harness / "rules").mkdir()
            (harness / "tool.py").write_text("x\n", encoding="utf-8")
            self.assertEqual(runtime_root(repo), harness / "runtime")
            self.assertEqual(hooks_root(repo), harness / "hooks")
            self.assertEqual(rules_root(repo), harness / "rules")
            self.assertEqual(tool_entry(repo), harness / "tool.py")
            (harness / "packs").mkdir()
            (harness / "vendor").mkdir()
            (harness / "plugin-adapters").mkdir()
            (harness / "agent-plugins").mkdir()
            self.assertEqual(packs_root(repo), harness / "packs")
            self.assertEqual(vendor_root(repo), harness / "vendor")
            self.assertEqual(plugin_adapters_root(repo), harness / "plugin-adapters")
            self.assertEqual(agent_plugins_root(repo), harness / "agent-plugins")

    def test_install_doc_prefers_docs_paths(self):
        with tempfile.TemporaryDirectory() as temporary:
            repo = Path(temporary)
            (repo / "INSTALL.md").write_text("# Legacy Install\n", encoding="utf-8")
            (repo / "docs").mkdir()
            (repo / "docs" / "install.md").write_text("# Docs Install\n", encoding="utf-8")
            (repo / "assets" / "brand").mkdir(parents=True)
            (repo / "docs" / "brand").mkdir()
            self.assertEqual(install_doc(repo), repo / "docs" / "install.md")
            self.assertEqual(brand_root(repo), repo / "docs" / "brand")

    def test_manifests_under_harness_before_identity_move(self):
        with tempfile.TemporaryDirectory() as temporary:
            repo = Path(temporary)
            (repo / "identity.md").write_text("x\n", encoding="utf-8")
            manifests = repo / "harness" / "manifests"
            manifests.mkdir(parents=True)
            (manifests / "always-loaded-budget.json").write_text("{}\n", encoding="utf-8")
            self.assertEqual(harness_root(repo), repo)
            self.assertEqual(manifest_path(repo, "always-loaded-budget.json"), manifests / "always-loaded-budget.json", )

if __name__ == "__main__":
    unittest.main()
