"""Verify #506: `tool.py issues` prints upstream harness issue URL and safe gh command."""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import runtime_root, tool_entry  # noqa: E402


def _load_tool():
    """Load tool.py as a module and return it."""
    path = tool_entry(ROOT)
    spec = importlib.util.spec_from_file_location("ce_tool_506", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"unable to load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules["ce_tool_506"] = module
    spec.loader.exec_module(module)
    return module


class SourceCheckoutTest(unittest.TestCase):
    """Test `tool.py issues` from a source checkout."""

    @classmethod
    def setUpClass(cls):
        cls.tool_mod = _load_tool()

    def test_exit_code_zero(self):
        code, out, err = self._capture([])
        self.assertEqual(0, code)

    def test_url_present(self):
        code, out, err = self._capture([])
        self.assertIn("https://github.com/AutomatestHQ/chaos-engine/issues", out)

    def test_gh_issue_create_present(self):
        code, out, err = self._capture([])
        self.assertIn("gh issue create --repo AutomatestHQ/chaos-engine", out)

    def test_posix_cd_tmpdir(self):
        code, out, err = self._capture([])
        self.assertIn('cd "${TMPDIR:-/tmp}"', out)

    def test_body_file_present(self):
        code, out, err = self._capture([])
        self.assertIn("--body-file", out)

    def test_help_flag(self):
        code, out, err = self._capture(["--help"])
        self.assertEqual(0, code)
        self.assertIn("usage: tool.py issues", out)

    def test_short_help_flag(self):
        code, out, err = self._capture(["-h"])
        self.assertEqual(0, code)
        self.assertIn("usage: tool.py issues", out)

    def test_unknown_args_rejected(self):
        code, out, err = self._capture(["--bogus"])
        self.assertEqual(2, code)

    def _capture(self, argv):
        import io

        old_stdout, old_stderr = sys.stdout, sys.stderr
        try:
            sys.stdout = io.StringIO()
            sys.stderr = io.StringIO()
            try:
                result = self.tool_mod._dispatch_core(ROOT, "issues", argv)
                code = int(result) if result is not None else -1
            except SystemExit as exc:
                code = exc.code if exc.code is not None else -1
            except Exception:
                code = -1
            out = sys.stdout.getvalue()
            err = sys.stderr.getvalue()
        finally:
            sys.stdout, sys.stderr = old_stdout, old_stderr
        return code, out, err


class InstalledConsumerCheckoutTest(unittest.TestCase):
    """Test `tool.py issues` from a simulated installed consumer checkout with NO harness present."""

    @classmethod
    def setUpClass(cls):
        cls.tool_mod = _load_tool()

    def test_exit_code_zero(self):
        code, out, err = self._capture([])
        self.assertEqual(0, code)

    def test_url_present(self):
        code, out, err = self._capture([])
        self.assertIn("https://github.com/AutomatestHQ/chaos-engine/issues", out)

    def test_gh_issue_create_present(self):
        code, out, err = self._capture([])
        self.assertIn("gh issue create --repo AutomatestHQ/chaos-engine", out)

    def test_posix_cd_tmpdir(self):
        code, out, err = self._capture([])
        self.assertIn('cd "${TMPDIR:-/tmp}"', out)

    def test_body_file_present(self):
        code, out, err = self._capture([])
        self.assertIn("--body-file", out)

    @staticmethod
    def _build_fake_installed_root(tmpdir: Path) -> Path:
        """Build a minimal installed root with tool.py and issue_repository.py but NO harness checkout."""
        ce_dir = tmpdir / ".chaos-engine"
        ce_dir.mkdir()
        runtime_dir = ce_dir / "runtime"
        runtime_dir.mkdir()

        # Copy tool.py
        shutil.copy2(tool_entry(ROOT), ce_dir / "tool.py")

        # Copy issue_repository.py so it can be imported
        shutil.copy2(runtime_root(ROOT) / "issue_repository.py", runtime_dir / "issue_repository.py")

        return ce_dir

    def _capture(self, argv):
        import io

        tmpdir = tempfile.mkdtemp()
        try:
            installed_root = self._build_fake_installed_root(Path(tmpdir))
            old_stdout, old_stderr = sys.stdout, sys.stderr
            try:
                sys.stdout = io.StringIO()
                sys.stderr = io.StringIO()
                try:
                    result = self.tool_mod._dispatch_core(installed_root, "issues", argv)
                    code = int(result) if result is not None else -1
                except SystemExit as exc:
                    code = exc.code if exc.code is not None else -1
                except Exception:
                    code = -1
                out = sys.stdout.getvalue()
                err = sys.stderr.getvalue()
            finally:
                sys.stdout, sys.stderr = old_stdout, old_stderr
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)
        return code, out, err


class HelpListsIssuesTest(unittest.TestCase):
    """Verify `tool.py --help` lists `issues`."""

    @classmethod
    def setUpClass(cls):
        cls.tool_mod = _load_tool()

    def test_help_includes_issues(self):
        help_text = self.tool_mod.tool_help_text()
        self.assertIn("issues", help_text)


if __name__ == "__main__":
    unittest.main()
