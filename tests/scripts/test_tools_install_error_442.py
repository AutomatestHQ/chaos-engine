"""Tool install failures name timeout, exit code, or stderr (#442)."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from runtime.repo_layout import manifest_path, runtime_root  # noqa: E402

def _load():
    spec = importlib.util.spec_from_file_location("ce_tools_install_442", runtime_root(ROOT) / "dependencies.py")
    if spec is None or spec.loader is None:
        raise RuntimeError("unable to load dependencies")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

class ToolsInstallError442Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.module = _load()
        cls.specification = json.loads((manifest_path(ROOT, "dependencies.json")).read_text(encoding="utf-8"))

    def test_timeout_default_is_longer_than_300_and_configurable(self) -> None:
        module = self.module
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("CHAOS_ENGINE_TOOL_INSTALL_TIMEOUT", None)
            self.assertGreater(module.tool_install_timeout(), 300)
        with mock.patch.dict(os.environ, {"CHAOS_ENGINE_TOOL_INSTALL_TIMEOUT": "1200"}):
            self.assertEqual(1200, module.tool_install_timeout())
        with mock.patch.dict(os.environ, {"CHAOS_ENGINE_TOOL_INSTALL_TIMEOUT": "nope"}):
            self.assertGreater(module.tool_install_timeout(), 300)

    def test_run_command_and_runner_fallback_use_that_timeout(self) -> None:
        module = self.module
        seen: list[int] = []

        def fake_run(command, **kwargs):
            del command
            seen.append(kwargs["timeout"])
            return SimpleNamespace(returncode=0, stdout="ok\n", stderr="")

        with mock.patch.object(module.subprocess, "run", side_effect=fake_run):
            module.run_command(["npm", "--version"], {})

        def adapted(command, environment=None, **kwargs):
            del command, environment
            if not kwargs:
                raise TypeError("bufsize must be an integer")
            seen.append(kwargs["timeout"])
            return SimpleNamespace(returncode=0, stdout="ok\n", stderr="")

        module.invoke_tool_runner(adapted, ["npm", "install"], {})
        self.assertEqual(2, len(seen))
        self.assertTrue(all(timeout > 300 for timeout in seen))

    def test_execute_plan_reports_timeout_and_stderr(self) -> None:
        module = self.module

        def timeout_runner(command, environment):
            del environment
            if any("npm" in Path(part).name for part in command[:2]):
                raise subprocess.TimeoutExpired(command, 900)
            return SimpleNamespace(stdout="ok\n", stderr="")

        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaisesRegex(RuntimeError, "install command failed") as raised:
                module.execute_plan(Path(temporary), self.specification, runner=timeout_runner)
        message = str(raised.exception)
        self.assertIn("memory install command failed", message)
        self.assertIn("timed out after 900 seconds", message)

        def stderr_runner(command, environment):
            del environment
            if any("npm" in Path(part).name for part in command[:2]):
                error = subprocess.CalledProcessError(7, command)
                error.stderr = "npm ERR! network timeout while fetching memory\n"
                raise error
            return SimpleNamespace(stdout="ok\n", stderr="")

        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaisesRegex(RuntimeError, "install command failed") as raised:
                module.execute_plan(Path(temporary), self.specification, runner=stderr_runner)
        message = str(raised.exception)
        self.assertIn("exit code 7", message)
        self.assertIn("npm ERR! network timeout", message)

    def test_candidate_payload_reports_stderr_tail(self) -> None:
        module = self.module

        def runner(command, environment):
            del environment
            error = subprocess.CalledProcessError(2, command)
            error.stderr = "x" * 450 + "TAIL-MARKER"
            raise error

        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            generation = project / "generation"
            with self.assertRaisesRegex(RuntimeError, "install command failed") as raised:
                module._install_candidate_payload(project, generation, project / "transaction", self.specification, "a" * 64, "generation", runner, lambda: None, datetime.now(timezone.utc), )
        message = str(raised.exception)
        self.assertIn("install command failed", message)
        self.assertIn("exit code 2", message)
        self.assertIn("TAIL-MARKER", message)
        self.assertNotIn("x" * 450, message)

if __name__ == "__main__":
    unittest.main()
