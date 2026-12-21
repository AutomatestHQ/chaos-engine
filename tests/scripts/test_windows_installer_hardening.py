"""Issue 579: Windows filesystem retries and sanitized install diagnostics."""

from __future__ import annotations

import importlib.util
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / "harness"
if str(HARNESS) not in sys.path:
    sys.path.insert(0, str(HARNESS))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from runtime.repo_layout import installer_entry  # noqa: E402
from runtime.win_fs import safe_link, safe_replace, safe_rmtree  # noqa: E402

def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

class SafeFsTest(unittest.TestCase):
    def test_rmtree_retries_transient_lock_and_clears_readonly(self):
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / "tree"
            target.mkdir()
            locked = target / "locked.txt"
            locked.write_text("x", encoding="utf-8")
            os.chmod(locked, 0o444)
            calls = {"n": 0}
            real = __import__("shutil").rmtree

            def flaky(path, onexc=None, onerror=None):
                calls["n"] += 1
                if calls["n"] == 1:
                    error = PermissionError(13, "locked")
                    error.winerror = 32
                    handler = onexc or onerror
                    if handler is not None:
                        handler(os.remove, str(locked), error)
                    raise error
                real(path)

            with mock.patch("runtime.win_fs.shutil.rmtree", flaky):
                with mock.patch("runtime.win_fs.time.sleep"):
                    safe_rmtree(target, retries=3)
            self.assertFalse(target.exists())
            self.assertGreaterEqual(calls["n"], 2)

    def test_rmtree_uses_onerror_before_python_3_12(self):
        with mock.patch("runtime.win_fs.sys.version_info", (3, 11, 9)):
            with mock.patch("runtime.win_fs.shutil.rmtree") as rmtree:
                safe_rmtree(Path("unused"), retries=1)
        self.assertIn("onerror", rmtree.call_args.kwargs)
        self.assertNotIn("onexc", rmtree.call_args.kwargs)

    def test_replace_retries_winerror_5(self):
        with tempfile.TemporaryDirectory() as temporary:
            src = Path(temporary) / "src"
            dst = Path(temporary) / "dst"
            src.write_text("a", encoding="utf-8")
            calls = {"n": 0}
            real = os.replace

            def flaky(source, dest):
                calls["n"] += 1
                if calls["n"] == 1:
                    error = PermissionError(13, "busy")
                    error.winerror = 5
                    raise error
                real(source, dest)

            with mock.patch("runtime.win_fs.os.replace", flaky):
                with mock.patch("runtime.win_fs.time.sleep"):
                    safe_replace(src, dst, retries=3)
            self.assertEqual("a", dst.read_text(encoding="utf-8"))

    def test_link_falls_back_when_symlink_privilege_is_missing(self):
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / "payload.txt"
            link = Path(temporary) / "alias.txt"
            target.write_text("body", encoding="utf-8")

            def denied(*_args, **_kwargs):
                error = OSError(1, "privilege")
                error.winerror = 1314
                raise error

            with mock.patch("runtime.win_fs.os.symlink", denied):
                kind = safe_link(target, link)
            self.assertEqual("copy", kind)
            self.assertEqual("body", link.read_text(encoding="utf-8"))

class FailureDiagnosticTest(unittest.TestCase):
    def test_failure_file_redacts_token_and_profile(self):
        bootstrap = _load("ce_bootstrap_579_win", installer_entry(ROOT, "bootstrap.py"))
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "proj"
            project.mkdir()
            home = str(Path.home())
            error = OSError(f"failed under {home} with token super-secret-value")
            error.winerror = 32
            with mock.patch.dict(os.environ, {"GITHUB_TOKEN": "super-secret-value", "CHAOS_ENGINE_OFFLINE": "1"}, clear=False, ):
                path = bootstrap.write_last_install_failure(project, error, step="Replace overlay")
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("super-secret-value", text)
            self.assertNotIn(home, text)
            self.assertIn("<USER>", text)
            self.assertIn("<redacted>", text)
            self.assertIn("source=", text)
            self.assertIn("step=Replace overlay", text)
            self.assertIn("winerror=32", text)
            self.assertIn("fix-next=", text)

if __name__ == "__main__":
    unittest.main()
