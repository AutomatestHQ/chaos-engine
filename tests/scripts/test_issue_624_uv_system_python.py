"""Issue #624: prefer a signed system CPython over a uv-managed build SAC blocks."""

from __future__ import annotations

import contextlib
import importlib.util
import os
import sys
import unittest
import unittest.mock as mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from runtime.repo_layout import runtime_root  # noqa: E402

CONTROLLER = runtime_root(ROOT) / "dependencies.py"
SIGNED = r"C:\Python314\python.exe"

def load_controller():
    spec = importlib.util.spec_from_file_location("ce_issue_624_dependencies", CONTROLLER)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"could not load {CONTROLLER}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

def _actions():
    return {"uv": {"action": "reused"}, "python": {"action": "installed", "resolvedVersion": "3.14.10"}, "node": {"action": "reused"}, "java": {"action": "reused"}, }

def _specification():
    return {"runtimes": {}, "dependencies": {"python": {"minimumVersion": "3.14.0"}}}

class UvSystemPythonTest(unittest.TestCase):
    def setUp(self):
        self.module = load_controller()

    def _install(self, module, *, runner, environ=None):
        actions = _actions()
        prerequisite_actions = {name: str(record["action"]) for name, record in actions.items()}
        healthy = {name: {"healthy": True, "status": "healthy"} for name in ("uv", "python", "node", "java")}
        commands = {"uv": r"C:\uv\uv.exe", "python3": SIGNED}
        patches = [mock.patch.object(module, "discover_account_commands", return_value=(healthy, dict(commands)), ), mock.patch.object(module, "resolve_account_launcher", side_effect=lambda command, **_k: command), ]
        if environ is not None:
            patches.append(mock.patch.dict(os.environ, environ, clear=False))
        stack = contextlib.ExitStack()
        stack.enter_context(patches[0])
        stack.enter_context(patches[1])
        if environ is not None:
            stack.enter_context(mock.patch.dict(os.environ, environ))
        with stack:
            local, bound = module._install_non_reused_account_prerequisites(
                Path("."),
                _specification(),
                actions,
                {"uv": r"C:\uv\uv.exe"},
                {},
                prerequisite_actions,
                "windows",
                runner=runner,
                which=lambda *_a, **_k: None,
                opener=None,
                provider=None,
            )
        return actions, local, bound

    def test_sac_skips_uv_download_when_signed_python_exists(self):
        module = self.module
        calls = []

        def runner(argv, **kwargs):
            calls.append(list(argv))
            raise AssertionError(argv)

        with mock.patch.object(module, "windows_app_control_enforced", return_value=True), \
                mock.patch.object(module, "find_signed_system_python", return_value=SIGNED):
            actions, _local, commands = self._install(module, runner=runner)
        self.assertEqual([], calls)
        self.assertEqual("reused", actions["python"]["action"])
        self.assertEqual(SIGNED, commands["python3"])
        self.assertEqual((SIGNED, "Valid", "system"), module._ADOPTED_SYSTEM_PYTHON)

    def test_only_system_skips_uv_managed_python(self):
        module = self.module
        calls = []

        def runner(argv, **kwargs):
            calls.append(list(argv))
            raise AssertionError(argv)

        with mock.patch.object(module, "windows_app_control_enforced", return_value=False), \
                mock.patch.object(module, "find_signed_system_python", return_value=SIGNED):
            actions, _local, commands = self._install(module, runner=runner, environ={"UV_PYTHON_PREFERENCE": "only-system"}, )
        self.assertEqual([], calls)
        self.assertEqual("reused", actions["python"]["action"])
        self.assertEqual(SIGNED, commands["python3"])

    def test_only_system_does_not_download_when_missing(self):
        module = self.module
        planned = mock.Mock(side_effect=AssertionError("uv python install"))
        with mock.patch.object(module, "windows_app_control_enforced", return_value=False), \
                mock.patch.object(module, "find_signed_system_python", return_value=None), \
                mock.patch.object(module, "_find_system_python_path", return_value=None), \
                mock.patch.object(module, "plan_downloadable_python", planned), \
                mock.patch.dict(os.environ, {"UV_PYTHON_PREFERENCE": "only-system"}):
            with self.assertRaises(module.DependencyVerificationError) as raised:
                self._install(module, runner=lambda *_a, **_k: None)
        planned.assert_not_called()
        self.assertIn("only-system", str(raised.exception))

    def test_uv_inspect_4551_uses_signed_system_python(self):
        module = self.module

        def runner(argv, **kwargs):
            raise module._AccountCommandError("dependency command failed: uv: os error 4551", stderr="An Application Control policy has blocked this file. (os error 4551)", stdout="", )

        with mock.patch.object(module, "windows_app_control_enforced", return_value=False), \
                mock.patch.object(module, "find_signed_system_python", return_value=SIGNED), \
                mock.patch.object(module, "plan_downloadable_python", return_value=("installed", [["uv", "python", "install", "3.14.10", "--no-progress"]], ), ):
            actions, _local, commands = self._install(module, runner=runner)
        self.assertEqual("reused", actions["python"]["action"])
        self.assertEqual(SIGNED, actions["python"]["executable"])
        self.assertEqual(SIGNED, commands["python3"])
        resolved = module._resolve_account_python({"runtimes": {}}, system="windows")
        self.assertEqual(SIGNED, resolved[0])

    def test_blocked_uv_python_without_signed_system_still_fails(self):
        module = self.module

        def runner(argv, **kwargs):
            raise module._AccountCommandError("dependency command failed: uv: os error 4551", stderr="os error 4551", stdout="", )

        with mock.patch.object(module, "windows_app_control_enforced", return_value=False), \
                mock.patch.object(module, "find_signed_system_python", return_value=None), \
                mock.patch.object(module, "plan_downloadable_python", return_value=("installed", [["uv", "python", "install", "3.14.10", "--no-progress"]], ), ):
            with self.assertRaises(module._AccountCommandError):
                self._install(module, runner=runner)

if __name__ == "__main__":
    unittest.main()
