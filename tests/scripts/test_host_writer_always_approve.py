"""OpenCode argv: shipped auto and pure flags."""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import ensure_import_path, skills_root  # noqa: E402
ensure_import_path(ROOT)
CHOSEN = {"opencode_model": "local/example"}

def _load():
    path = skills_root(ROOT) / "local-agency" / "scripts" / "dispatch.py"
    name = "ce_dispatch_always_approve"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module

class HostWriterLaunchTest(unittest.TestCase):
    def test_opencode_argv_auto_and_pure(self) -> None:
        dispatch = _load()
        auto = dispatch.opencode_argv(CHOSEN, prompt="do the task", auto=True, pure=True)
        off = dispatch.opencode_argv(CHOSEN, prompt="do the task", auto=False, pure=True)
        plain = dispatch.opencode_argv(CHOSEN, prompt="do the task", auto=False, pure=False)
        self.assertIn("--auto", auto)
        self.assertNotIn("--auto", off)
        self.assertIn("--pure", auto)
        self.assertIn("--pure", off)
        self.assertNotIn("--pure", plain)
        self.assertNotIn("--always-approve", auto)
        self.assertNotIn("--always-approve", off)
        self.assertNotIn("--always-approve", plain)
        self.assertIn("--auto", auto)
        self.assertNotIn("--auto", off)

if __name__ == "__main__":
    unittest.main()
