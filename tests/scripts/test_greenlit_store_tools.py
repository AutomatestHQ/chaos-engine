"""Hooks and store refresh use the installer-recorded tool, not PATH."""
from __future__ import annotations
import importlib.util
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock
ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import runtime_root  # noqa: E402
from tests.support.io_helpers import load_mod as _lm__load
_load = lambda a, b: _lm__load(a, b, register=False)
class GreenlitStoreToolTest(unittest.TestCase):
    def test_store_tool_uses_the_recorded_path_when_path_is_older(self):
        stores = _load("stores_greenlit", runtime_root(ROOT) / "stores.py")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            recorded = root / "recorded" / "mempalace"
            older = root / "path" / "mempalace"
            recorded.parent.mkdir()
            older.parent.mkdir()
            recorded.write_text("#!/bin/sh\n", encoding="utf-8")
            older.write_text("#!/bin/sh\n", encoding="utf-8")
            recorded.chmod(0o755)
            user = root / "user"
            user.mkdir()
            (user / "user.properties").write_text(f"mempalace={recorded}\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {"CHAOS_ENGINE_USER_DIR": str(user)}):
                with mock.patch.object(stores.shutil, "which", return_value=str(older)):
                    chosen = stores._store_tool("mempalace")
        self.assertEqual(str(recorded), chosen)
    def test_store_argv_is_cross_platform_for_a_cmd_launcher(self):
        stores = _load("stores_greenlit_argv", runtime_root(ROOT) / "stores.py")
        with mock.patch.object(stores.os, "name", "nt"):
            argv = stores._store_argv(r"C:\Users\a\graphify.cmd", ["extract", "."])
        self.assertEqual(["cmd", "/c", r"C:\Users\a\graphify.cmd", "extract", "."], argv)
