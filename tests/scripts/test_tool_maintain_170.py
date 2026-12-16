"""#170: tool.py maintain help must not install."""

from __future__ import annotations

import importlib.util
import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import runtime_root, tool_entry  # noqa: E402


def load_tool():
    spec = importlib.util.spec_from_file_location("ce_tool_maintain_170", tool_entry(ROOT))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class MaintainHelpTest(unittest.TestCase):
    def setUp(self):
        self.tool = load_tool()

    def _dispatch(self, arguments):
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = self.tool._dispatch_core(ROOT, "maintain", arguments)
        return code, stdout.getvalue(), stderr.getvalue()

    def test_help_exits_0_and_does_not_install(self):
        with mock.patch.object(self.tool, "maintain", side_effect=AssertionError("maintain")), \
             mock.patch.object(self.tool, "maintain_sync", side_effect=AssertionError("sync")):
            for arguments in (["--help"], ["-h"], ["help"]):
                code, stdout, stderr = self._dispatch(arguments)
                self.assertEqual(0, code, arguments)
                self.assertIn("usage: tool.py maintain", stdout)
                self.assertEqual("", stderr)

    def test_unknown_argument_exits_2_without_install(self):
        with mock.patch.object(self.tool, "maintain", side_effect=AssertionError("maintain")), \
             mock.patch.object(self.tool, "maintain_sync", side_effect=AssertionError("sync")):
            code, stdout, stderr = self._dispatch(["--bogus"])
        self.assertEqual(2, code)
        self.assertEqual("", stdout)
        self.assertIn("usage: tool.py maintain", stderr)

    def test_no_arguments_still_runs_maintain(self):
        with mock.patch.object(self.tool, "maintain", return_value=0) as maintain:
            code, _stdout, _stderr = self._dispatch([])
        self.assertEqual(0, code)
        maintain.assert_called_once_with(ROOT)


class EntryRefreshTest(unittest.TestCase):
    def test_entry_triggers_nonblocking_refresh(self):
        tool = load_tool()
        seen = []
        original = tool._load_stores

        def load_stores(installed_root):
            module = dict(original(installed_root))

            def spy(project, popen=None):
                seen.append(project)
                return "skipped"

            module["maybe_spawn_refresh"] = spy
            return module

        with mock.patch.object(tool, "_load_stores", side_effect=load_stores):
            stdout = io.StringIO()
            with redirect_stdout(stdout):
                code = tool._dispatch_core(ROOT, "entry", [])
        self.assertEqual(0, code)
        self.assertEqual([ROOT], seen)

    def test_default_branch_commit_fast_path_skips_git_for_symref_and_packed_refs(self):
        import importlib.util

        spec = importlib.util.spec_from_file_location("stores_00", runtime_root(ROOT) / "stores_parts" / "00.py")
        stores_00 = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(stores_00)

        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            git = tmp / ".git"
            git.mkdir()
            refs_remotes_origin = git / "refs" / "remotes" / "origin"
            refs_remotes_origin.mkdir(parents=True)
            (git / "refs" / "remotes" / "origin" / "HEAD").write_text("ref: refs/remotes/origin/main\n")
            # No loose origin/main file — must come from packed-refs
            (git / "packed-refs").write_text("# pack-refs version: 2\n" f"{'b' * 40} refs/remotes/origin/main\n")

            expected_sha = "b" * 40
            with mock.patch.object(stores_00, "_git", side_effect=AssertionError("_git must not run")):
                result = stores_00.default_branch_commit(tmp)
            self.assertEqual(expected_sha, result)


class ToolSearchTest(unittest.TestCase):
    def test_search_respects_limit(self):
        tool = load_tool()
        rows = tool.search_local_tools("chaos engine skill retrieve", limit=5, root=ROOT)
        self.assertLessEqual(len(rows), 5)
        self.assertGreater(len(rows), 0)
        one = tool.search_local_tools("chaos engine skill retrieve", limit=1, root=ROOT)
        self.assertEqual(1, len(one))
        stdout = io.StringIO()
        with redirect_stdout(stdout):
            code = tool.tools_command(ROOT, ["search", "skill", "--limit", "5"])
        self.assertEqual(0, code)
        self.assertLessEqual(len(json.loads(stdout.getvalue())), 5)


class UpgradeCommandTest(unittest.TestCase):
    def setUp(self):
        self.tool = load_tool()

    def test_upgrade_help_exits_0_and_does_not_invoke_bootstrap(self):
        runner = mock.Mock(side_effect=AssertionError("bootstrap should not run"))
        for flag in ("--help", "-h", "help"):
            stdout, stderr = io.StringIO(), io.StringIO()
            with redirect_stdout(stdout), redirect_stderr(stderr):
                code = self.tool.upgrade(ROOT, [flag], runner=runner)
            self.assertEqual(0, code, flag)
            self.assertIn("usage: tool.py upgrade", stdout.getvalue())
            self.assertEqual("", stderr.getvalue())
        with mock.patch.object(self.tool.subprocess, "run", side_effect=AssertionError("subprocess.run")):
            for flag in ("--help", "-h"):
                stdout, stderr = io.StringIO(), io.StringIO()
                with redirect_stdout(stdout), redirect_stderr(stderr):
                    code = self.tool._dispatch_core(ROOT, "upgrade", [flag])
                self.assertEqual(0, code, flag)
                self.assertIn("usage: tool.py upgrade", stdout.getvalue())
                self.assertEqual("", stderr.getvalue())

    def test_upgrade_invokes_bootstrap_and_propagates_exit_code(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            installed = project / ".chaos-engine"
            installed.mkdir()
            bootstrap = installed / "bootstrap.py"
            bootstrap.write_text("#!/usr/bin/env python3\n", encoding="utf-8")
            (installed / "manifest.json").write_text(json.dumps({"source": {"repository": "ShaftHQ/chaos-engine", "branch": "dev"}}), encoding="utf-8", )
            runner = mock.Mock(return_value=subprocess.CompletedProcess(args=[], returncode=7))
            code = self.tool.upgrade(installed, ["--branch", "main", "--yes", "--allow-dirty"], runner=runner, )
            self.assertEqual(7, code)
            runner.assert_called_once_with(
                [sys.executable, str(bootstrap), "--project", str(project.resolve()), "--repository", "ShaftHQ/chaos-engine", "--branch", "main", "--yes", "--allow-dirty", ],
                cwd=project.resolve(),
                check=False,
            )

    def test_upgrade_defaults_to_recorded_source_or_default_repository_and_branch(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            installed = project / ".chaos-engine"
            installed.mkdir()
            bootstrap = installed / "bootstrap.py"
            bootstrap.write_text("#!/usr/bin/env python3\n", encoding="utf-8")
            (installed / "manifest.json").write_text(json.dumps({"source": {"repository": "Acme/custom-harness", "branch": "release"}}), encoding="utf-8", )
            runner = mock.Mock(return_value=subprocess.CompletedProcess(args=[], returncode=0))
            code = self.tool.upgrade(installed, ["--yes"], runner=runner)
            self.assertEqual(0, code)
            runner.assert_called_once_with([sys.executable, str(bootstrap), "--project", str(project.resolve()), "--repository", "Acme/custom-harness", "--branch", "release", "--yes", ], cwd=project.resolve(), check=False, )

        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            installed = project / ".chaos-engine"
            installed.mkdir()
            bootstrap = installed / "bootstrap.py"
            bootstrap.write_text("#!/usr/bin/env python3\n", encoding="utf-8")
            runner = mock.Mock(return_value=subprocess.CompletedProcess(args=[], returncode=0))
            with mock.patch.dict(self.tool.os.environ, {}, clear=False):
                self.tool.os.environ.pop("CHAOS_ENGINE_REPOSITORY", None)
                self.tool.os.environ.pop("CHAOS_ENGINE_BRANCH", None)
                code = self.tool.upgrade(installed, [], runner=runner)
            self.assertEqual(0, code)
            runner.assert_called_once_with([sys.executable, str(bootstrap), "--project", str(project.resolve()), "--repository", "AutomatestHQ/chaos-engine", "--branch", "main", ], cwd=project.resolve(), check=False, )


class RunpyTest(unittest.TestCase):
    def setUp(self):
        self.tool = load_tool()

    def test_temp_py_loads_and_returns_value(self):
        with tempfile.NamedTemporaryFile(mode="w", suffix=".py", delete=False) as f:
            f.write("VALUE = 42\n")
            tmp_path = Path(f.name)
        try:
            result = self.tool._runpy(tmp_path, "_test_module")
            self.assertEqual(result["VALUE"], 42)
            self.assertEqual(result["__name__"], "_test_module")
        finally:
            tmp_path.unlink()

    def test_missing_path_raises_file_not_found_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "does_not_exist.py"
            with self.assertRaises(FileNotFoundError) as ctx:
                self.tool._runpy(missing, "_test_module")
            self.assertIn("does_not_exist.py", str(ctx.exception))

    def test_module_in_zip_loads_without_recursion_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            pyz = tmp / "app.pyz"
            member_dir = Path("runtime")
            with zipfile.ZipFile(pyz, "w") as zf:
                zf.writestr(str(member_dir / "zip_mod.py"), "ZIPPED = True\n")
            zip_path = pyz / member_dir / "zip_mod.py"
            result = self.tool._runpy(zip_path, "_test_zip_module")
            self.assertTrue(result["ZIPPED"])

    def test_module_value_error_propagates(self):
        with tempfile.NamedTemporaryFile(mode="w", suffix=".py", delete=False) as f:
            f.write("raise ValueError('from module')\n")
            tmp_path = Path(f.name)
        try:
            with self.assertRaises(ValueError) as ctx:
                self.tool._runpy(tmp_path, "_test_module")
            self.assertEqual(str(ctx.exception), "from module")
        finally:
            tmp_path.unlink()


if __name__ == "__main__":
    unittest.main()
