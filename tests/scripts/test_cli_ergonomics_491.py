"""CLI ergonomics regressions for #491: conversation/flag rejection and help."""

from __future__ import annotations

import importlib.util
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
_HARNESS = ROOT / "harness"
if _HARNESS.is_dir() and str(_HARNESS) not in sys.path:
    sys.path.insert(0, str(_HARNESS))
from runtime.repo_layout import runtime_root  # noqa: E402

def _repo_path(relative: str) -> Path:
    if relative.startswith("runtime/"):
        return runtime_root(ROOT) / relative.removeprefix("runtime/")
    return ROOT / relative

def _load(name: str, relative: str):
    path = _repo_path(relative)
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"unable to load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module

UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
FAKE_UUID = "a" * 8 + "-" + "b" * 4 + "-" + "c" * 4 + "-" + "d" * 4 + "-" + "e" * 12

def _load_parts(name: str, parts: list[str]):
    """Load part files into a shared module namespace, simulating _part_loader.py."""
    module = type(sys)(name)
    sys.modules[name] = module
    for relative in parts:
        path = _repo_path(relative)
        spec = importlib.util.spec_from_file_location(f"{name}_{relative.replace('/', '_')}", path)
        if spec is None or spec.loader is None:
            raise RuntimeError(f"unable to load {path}")
        code = spec.loader.get_code(f"{name}_{relative.replace('/', '_')}")
        exec(code, module.__dict__)
    return module

class RetrieveErgonomicsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.retrieve = _load_parts("ce_retrieve_ergonomics", ["runtime/retrieve_parts/00.py", "runtime/retrieve_parts/01.py", ])

    def _capture(self, argv):
        """Run retrieve.main(argv), capture stdout/stderr, return (code, out, err)."""
        import io

        old_stdout, old_stderr = sys.stdout, sys.stderr
        try:
            sys.stdout = io.StringIO()
            sys.stderr = io.StringIO()
            try:
                with self.assertRaises(SystemExit) as ctx:
                    self.retrieve.main(argv)
                code = ctx.exception.code
            except SystemExit as exc:
                code = exc.code
            except Exception:
                code = -1
            out = sys.stdout.getvalue()
            err = sys.stderr.getvalue()
        finally:
            sys.stdout, sys.stderr = old_stdout, old_stderr
        return code, out, err

    def test_conversation_flag_rejected_on_retrieve(self):
        code, out, err = self._capture(["--conversation", FAKE_UUID])
        self.assertEqual(2, code)
        self.assertIn("not a conversation store", out)
        self.assertIn("not a conversation store", err)

    def test_short_conversation_flag_rejected_on_retrieve(self):
        code, out, err = self._capture(["-conversation", FAKE_UUID])
        self.assertEqual(2, code)
        self.assertIn("not a conversation store", out)
        self.assertIn("not a conversation store", err)

    def test_unknown_flags_print_legal_forms(self):
        code, out, err = self._capture(["--unknown-flag"])
        self.assertEqual(2, code)
        self.assertIn("legal forms:", err)
        self.assertIn("legal forms:", out)

    def test_normal_query_still_works_without_store(self):
        """No regression: query without --store should still reach argparse normally."""
        # When no --store is given, retrieve should fail at runtime (not argparse),
        # not at the custom parser level. We verify the custom parser doesn't
        # intercept valid queries.
        code, out, err = self._capture(["some query"])
        # The custom parser should NOT reject this; exit code depends on runtime
        # but it should NOT be 2 from our custom error handler.
        # We just verify the custom rejection logic wasn't triggered.
        self.assertNotIn("legal forms:", err)
        self.assertNotIn("not a conversation store", out)
        self.assertNotIn("not a conversation store", err)

class ResumeErgonomicsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.task_ledger = _load("ce_task_ledger_ergonomics", "runtime/task_ledger.py")

    def _capture(self, argv, command="resume"):
        """Run task_ledger.main(argv, command=command), capture stdout/stderr."""
        import io

        old_stdout, old_stderr = sys.stdout, sys.stderr
        try:
            sys.stdout = io.StringIO()
            sys.stderr = io.StringIO()
            code = self.task_ledger.main(argv, command=command)
            out = sys.stdout.getvalue()
            err = sys.stderr.getvalue()
        finally:
            sys.stdout, sys.stderr = old_stdout, old_stderr
        return code, out, err

    def test_resume_help_prints_usage_exit_zero(self):
        code, out, err = self._capture(["--help"])
        self.assertEqual(0, code)
        self.assertIn("usage: tool.py resume", out)
        self.assertNotIn("--help: no ledger", out)

    def test_resume_short_help_prints_usage_exit_zero(self):
        code, out, err = self._capture(["-h"])
        self.assertEqual(0, code)
        self.assertIn("usage: tool.py resume", out)

    def test_resume_conversation_flag_rejected(self):
        code, out, err = self._capture(["--conversation", FAKE_UUID])
        self.assertEqual(2, code)
        self.assertIn("not a conversation store", out)
        self.assertIn("not a conversation store", err)

    def test_resume_uuid_rejected(self):
        code, out, err = self._capture([FAKE_UUID])
        self.assertEqual(2, code)
        self.assertIn("not a conversation store", out)
        self.assertIn("not a conversation store", err)

    def test_resume_flag_rejected(self):
        code, out, err = self._capture(["--some-flag"])
        self.assertEqual(2, code)
        self.assertIn("not a conversation store", out)
        self.assertIn("not a conversation store", err)

    def test_resume_extra_positional_args_rejected(self):
        code, out, err = self._capture(["task1", "task2"])
        self.assertEqual(2, code)
        self.assertIn("at most one positional TASK argument", err)

    def test_resume_no_args_lists_open_tasks_no_regression(self):
        """No regression: resume with no args should still list open tasks."""
        # We mock open_tasks to avoid real filesystem access.
        with mock.patch.object(self.task_ledger, "open_tasks", return_value=[]):
            code, out, err = self._capture([])
        self.assertEqual(0, code)
        self.assertIn("no open tasks", out)

    def test_resume_valid_task_no_regression(self):
        """No regression: resume with a valid task should call brief()."""
        called = []

        def mock_brief(task_id):
            called.append(task_id)
            return f"brief for {task_id}"

        with mock.patch.object(self.task_ledger, "brief", side_effect=mock_brief):
            code, out, err = self._capture(["my-task"])
        self.assertEqual(0, code)
        self.assertIn("my-task", called)
        self.assertIn("brief for my-task", out)

class CheckpointErgonomicsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.task_ledger = _load("ce_task_ledger_checkpoint_ergonomics", "runtime/task_ledger.py")

    def _capture(self, argv):
        """Run task_ledger.main(argv, command="checkpoint"), capture stdout/stderr."""
        import io

        old_stdout, old_stderr = sys.stdout, sys.stderr
        try:
            sys.stdout = io.StringIO()
            sys.stderr = io.StringIO()
            try:
                result = self.task_ledger.main(argv, command="checkpoint")
                if isinstance(result, int):
                    code = result
                else:
                    code = -1
            except SystemExit as exc:
                code = exc.code if exc.code is not None else -1
            except Exception:
                code = -1
            out = sys.stdout.getvalue()
            err = sys.stderr.getvalue()
        finally:
            sys.stdout, sys.stderr = old_stdout, old_stderr
        return code, out, err

    def test_checkpoint_no_task_prints_hint_on_both_streams(self):
        """checkpoint --verify without TASK → custom hint on stdout+stderr."""
        code, out, err = self._capture(["--verify"])
        self.assertEqual(2, code)
        self.assertIn("TASK is required", out)
        self.assertIn("TASK is required", err)

    def test_checkpoint_conversation_rejected(self):
        code, out, err = self._capture(["--conversation", FAKE_UUID])
        self.assertEqual(2, code)
        self.assertIn("not a conversation store", out)
        self.assertIn("not a conversation store", err)

    def test_checkpoint_short_conversation_rejected(self):
        code, out, err = self._capture(["-conversation", FAKE_UUID])
        self.assertEqual(2, code)
        self.assertIn("not a conversation store", out)
        self.assertIn("not a conversation store", err)

if __name__ == "__main__":
    unittest.main()
