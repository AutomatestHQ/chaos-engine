"""Unit tests for runtime.repo_layout dual-layout helpers."""
from __future__ import annotations
import sys as _s; from pathlib import Path as _P; _s.path.insert(0, str(_P(__file__).resolve().parents[2]))  # noqa: E402,E702
from tests.support import ROOT, _TD, _wt  # noqa: E402
import sys
import unittest
from pathlib import Path
if(ROOT/"harness").is_dir()and str(ROOT/"harness")not in sys.path:
 sys.path.insert(0,str(ROOT/"harness"))
if str(ROOT)not in sys.path:
 sys.path.insert(0,str(ROOT))
from runtime.repo_layout import( # noqa: E402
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
  with _TD()as temporary:
   repo=Path(temporary)
   _wt(repo/"identity.md", "x\n")
   _wt(repo/"install.py", "x\n")
   _wt(repo/"always-loaded-budget.json", "{}\n")
   (repo/"experiments").mkdir()
   _wt(repo/"INSTALL.md", "# Install\n")
   (repo/"assets"/"brand").mkdir(parents=True)
   self.assertEqual(harness_root(repo),repo)
   self.assertEqual(installer_root(repo),repo)
   self.assertEqual(installer_entry(repo,"install.py"),repo/"install.py")
   self.assertEqual(manifest_path(repo,"always-loaded-budget.json"),repo/"always-loaded-budget.json")
   self.assertEqual(evals_experiments_root(repo),repo/"experiments")
   self.assertEqual(install_doc(repo),repo/"INSTALL.md")
   self.assertEqual(brand_root(repo),repo/"assets"/"brand")
   self.assertEqual(runtime_root(repo),repo/"runtime")
   self.assertEqual(hooks_root(repo),repo/"hooks")
   self.assertEqual(rules_root(repo),repo/"rules")
   self.assertEqual(tool_entry(repo),repo/"tool.py")
   self.assertEqual(packs_root(repo),repo/"packs")
   self.assertEqual(vendor_root(repo),repo/"vendor")
   self.assertEqual(plugin_adapters_root(repo),repo/"plugin-adapters")
   self.assertEqual(agent_plugins_root(repo),repo/"agent-plugins")
 def test_new_harness_and_installer_layout(self):
  with _TD()as temporary:
   repo=Path(temporary)
   harness=repo/"harness"
   installer=repo/"installer"
   manifests=harness/"manifests"
   harness.mkdir()
   installer.mkdir()
   manifests.mkdir()
   _wt(harness/"identity.md", "x\n")
   _wt(installer/"install.py", "x\n")
   _wt(manifests/"always-loaded-budget.json", "{}\n")
   (repo/"evals"/"experiments").mkdir(parents=True)
   (repo/"experiments").mkdir()
   (repo/"docs").mkdir(parents=True)
   _wt(repo/"docs"/"install.md", "# Install\n")
   (repo/"docs"/"brand").mkdir()
   self.assertEqual(harness_root(repo),harness)
   self.assertEqual(installer_root(repo),installer)
   self.assertEqual(installer_entry(repo,"install.py"),installer/"install.py")
   self.assertEqual(manifest_path(repo,"always-loaded-budget.json"),manifests/"always-loaded-budget.json",)
   self.assertEqual(evals_experiments_root(repo),repo/"evals"/"experiments")
   self.assertEqual(install_doc(repo),repo/"docs"/"install.md")
   self.assertEqual(brand_root(repo),repo/"docs"/"brand")
   (harness/"runtime").mkdir()
   (harness/"hooks").mkdir()
   (harness/"rules").mkdir()
   _wt(harness/"tool.py", "x\n")
   self.assertEqual(runtime_root(repo),harness/"runtime")
   self.assertEqual(hooks_root(repo),harness/"hooks")
   self.assertEqual(rules_root(repo),harness/"rules")
   self.assertEqual(tool_entry(repo),harness/"tool.py")
   (harness/"packs").mkdir()
   (harness/"vendor").mkdir()
   (harness/"plugin-adapters").mkdir()
   (harness/"agent-plugins").mkdir()
   self.assertEqual(packs_root(repo),harness/"packs")
   self.assertEqual(vendor_root(repo),harness/"vendor")
   self.assertEqual(plugin_adapters_root(repo),harness/"plugin-adapters")
   self.assertEqual(agent_plugins_root(repo),harness/"agent-plugins")
 def test_install_doc_prefers_docs_paths(self):
  with _TD()as temporary:
   repo=Path(temporary)
   _wt(repo/"INSTALL.md", "# Legacy Install\n")
   (repo/"docs").mkdir()
   _wt(repo/"docs"/"install.md", "# Docs Install\n")
   (repo/"assets"/"brand").mkdir(parents=True)
   (repo/"docs"/"brand").mkdir()
   self.assertEqual(install_doc(repo),repo/"docs"/"install.md")
   self.assertEqual(brand_root(repo),repo/"docs"/"brand")
 def test_manifests_under_harness_before_identity_move(self):
  with _TD()as temporary:
   repo=Path(temporary)
   _wt(repo/"identity.md", "x\n")
   manifests=repo/"harness"/"manifests"
   manifests.mkdir(parents=True)
   _wt(manifests/"always-loaded-budget.json", "{}\n")
   self.assertEqual(harness_root(repo),repo)
   self.assertEqual(manifest_path(repo,"always-loaded-budget.json"),manifests/"always-loaded-budget.json",)
if __name__=="__main__":
 unittest.main()
