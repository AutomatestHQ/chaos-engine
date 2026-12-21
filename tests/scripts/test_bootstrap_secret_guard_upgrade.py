"""The one-liner upgrade re-wires the git secret guard, as ``install.py install`` does."""

from __future__ import annotations

import sys

import importlib.util
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
_HARNESS = ROOT / "harness"
if _HARNESS.is_dir() and str(_HARNESS) not in sys.path:
    sys.path.insert(0, str(_HARNESS))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from runtime.repo_layout import installer_entry  # noqa: E402

def load():
    spec = importlib.util.spec_from_file_location("ce_bootstrap_secret_guard", installer_entry(ROOT, "bootstrap.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

class BootstrapSecretGuardUpgradeTest(unittest.TestCase):
    def test_upgrade_calls_the_installer_post_install_wiring(self):
        module = load()
        installer = mock.Mock()
        project = Path("/project")
        module._wire_post_install_side_effects(installer, project)
        installer._install_store_schedule.assert_called_once_with(project)

    def test_older_installer_without_the_hook_is_a_no_op(self):
        module = load()
        module._wire_post_install_side_effects(types.SimpleNamespace(), Path("/project"))

    def test_install_latest_wires_after_core_install(self):
        source = (installer_entry(ROOT, "bootstrap.py")).read_text(encoding="utf-8")
        steps = source.index("_complete_dependency_steps(reporter, remaining, with_maven_tools")
        wire = source.index("_wire_post_install_side_effects(installer, project)")
        finish = source.index("_finish_host_completion(installer, project, completion_targets")
        self.assertLess(steps, wire)
        self.assertLess(wire, finish)

if __name__ == "__main__":
    unittest.main()
