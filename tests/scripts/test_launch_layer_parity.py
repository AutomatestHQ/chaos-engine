"""#629 H2/H3: launch.py + launch.js project-wins short-circuit and Antigravity path parity."""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
_TD = tempfile.TemporaryDirectory
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from runtime.repo_layout import hooks_root, runtime_root  # noqa: E402

LAUNCH = hooks_root(ROOT) / "launch.py"
LAUNCH_JS = hooks_root(ROOT) / "launch.js"
ANTIGRAVITY_HOOK_FILE = Path(".agents/hooks.json")


def _module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _env(**overrides):
    env = dict(os.environ)
    for key in ("GROK_HOOK_EVENT", "CLAUDE_CODE_ENTRYPOINT", "CURSOR_TRACE_ID", "CHAOS_ENGINE_USER_PAYLOAD", "CHAOS_ENGINE_USER_DIR", "CHAOS_ENGINE_USER_HOME", "CHAOS_ENGINE_HOOK_LAYER", "CHAOS_ENGINE_HOST", "CHAOS_ENGINE_HOOK_EVENT"):
        env.pop(key, None)
    env["CHAOS_ENGINE_USER_DIR"] = str(Path(os.environ.get("TMPDIR") or "/tmp") / "ce-nonexistent-user-dir")
    env.update(overrides)
    return env


def _run_python(args: list[str], cwd: Path, payload: dict, env: dict | None = None):
    return subprocess.run(  # nosec B603 - fixed managed hook launchers.
        [sys.executable, str(LAUNCH), *args],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        cwd=str(cwd),
        check=False,
        env=_env(**(env or {})),
    )


def _run_node(args: list[str], cwd: Path, payload: dict, env: dict | None = None):
    node = shutil.which("node")
    if not node:
        raise RuntimeError("node is required for the launch.js parity checks")
    return subprocess.run(  # nosec B603 - fixed managed hook launcher.
        [node, str(LAUNCH_JS), *args],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        cwd=str(cwd),
        check=False,
        env=_env(**(env or {})),
    )


class LaunchLayerParityTests(unittest.TestCase):
    def _project(self, root: Path, host: str, name: str = "proj") -> Path:
        project = root / name
        (project / ".chaos-engine" / "hooks").mkdir(parents=True)
        (project / ".chaos-engine" / "install.py").write_text("print('project')\n", encoding="utf-8")
        (project / ".chaos-engine" / "hooks" / "launch.py").write_text("#\n", encoding="utf-8")
        owned = project / (Path(".agents") / "hooks.json" if host == "antigravity" else Path(f".{host}") / "settings.json")
        owned.parent.mkdir(parents=True, exist_ok=True)
        owned.write_text("{}\n", encoding="utf-8")
        return project

    def test_antigravity_host_hook_file_is_agents_hooks_json(self) -> None:
        launch = _module("ce_launch_layer_parity_launch", LAUNCH)
        self.assertEqual(ANTIGRAVITY_HOOK_FILE, launch._HOST_HOOK_FILES["antigravity"])

    def test_user_layer_project_wins_after_payload_read_subdir_cwd(self) -> None:
        with _TD() as temporary:
            project = self._project(Path(temporary), "claude")
            (project / "sub").mkdir()
            outside = Path(temporary) / "outside"
            outside.mkdir()
            completed = _run_python(["claude", "SessionStart", "--layer", "user"], cwd=outside, payload={"session_id": "sess-parity-sub", "cwd": str(project / "sub")})
            self.assertEqual(0, completed.returncode, completed.stderr)
            self.assertEqual({}, json.loads(completed.stdout))

    def test_user_layer_project_wins_antigravity_pre_tool_use_host_correct_allow(self) -> None:
        with _TD() as temporary:
            project = self._project(Path(temporary), "antigravity")
            completed = _run_python(
                ["antigravity", "PreToolUse", "--layer", "user"],
                cwd=project,
                payload={"hook_event_name": "PreToolUse", "tool_name": "run_command", "tool_call": {"id": "toolu_parity", "name": "run_command", "args": {"CommandLine": "rm -rf /"}, }, },
            )
            self.assertEqual(0, completed.returncode, completed.stderr)
            self.assertEqual({"decision": "allow"}, json.loads(completed.stdout))

    def test_user_layer_outside_cep_workspace_falls_back_to_early_exit(self) -> None:
        with _TD() as temporary:
            outside = Path(temporary) / "outside"
            outside.mkdir()
            payload = {"hook_event_name": "PreToolUse", "tool_name": "run_command", "tool_call": {"id": "toolu_parity-out", "name": "run_command", "args": {"CommandLine": "rm -rf /"}, }, }
            allowed = _run_python(["antigravity", "PreToolUse", "--layer", "user"], cwd=outside, payload=payload)
            self.assertEqual(0, allowed.returncode, allowed.stderr)
            self.assertEqual({"decision": "allow"}, json.loads(allowed.stdout))
            self.assertNotIn("Traceback", allowed.stderr)

            ignored = _run_python(["claude", "PreToolUse", "--layer", "user"], cwd=outside, payload={"hook_event_name": "PreToolUse", "tool_name": "Bash"})
            self.assertEqual(0, ignored.returncode, ignored.stderr)
            self.assertEqual("", ignored.stdout.strip())
            self.assertNotIn("Traceback", ignored.stderr)

    def test_launch_js_layer_parity_project_wins_and_outside_workspace(self) -> None:
        with _TD() as temporary:
            root = Path(temporary)
            project = self._project(root, "gemini")
            (project / "sub").mkdir()
            outside = root / "outside"
            outside.mkdir()

            owned = _run_node(["gemini", "SessionStart", "--layer", "user"], cwd=project, payload={"session_id": "sess-parity-js"})
            self.assertEqual(0, owned.returncode, owned.stderr)
            self.assertEqual({}, json.loads(owned.stdout))

            owned_sub = _run_node(["gemini", "PreToolUse", "--layer", "user"], cwd=project / "sub", payload={"session_id": "sess-parity-js-sub", "cwd": str(project / "sub")})
            self.assertEqual(0, owned_sub.returncode, owned_sub.stderr)
            self.assertEqual({}, json.loads(owned_sub.stdout))

            outside_allowed = _run_node(
                ["antigravity", "PreToolUse", "--layer", "user"],
                cwd=outside,
                payload={"hook_event_name": "PreToolUse", "tool_name": "run_command", "tool_call": {"id": "toolu_parity-js", "name": "run_command", "args": {"CommandLine": "rm -rf /"}, }, },
            )
            self.assertEqual(0, outside_allowed.returncode, outside_allowed.stderr)
            self.assertEqual({"decision": "allow"}, json.loads(outside_allowed.stdout))
            self.assertNotIn("Traceback", outside_allowed.stderr)

    def test_launch_layer_python_js_parity(self) -> None:
        with _TD() as temporary:
            root = Path(temporary)
            gemini_project = self._project(root, "gemini", "proj-gemini")
            agy_project = self._project(root, "antigravity", "proj-agy")
            outside = root / "outside"
            outside.mkdir()

            py_owned = _run_python(["gemini", "SessionStart", "--layer", "user"], cwd=gemini_project, payload={"session_id": "sess-parity-p1"})
            js_owned = _run_node(["gemini", "SessionStart", "--layer", "user"], cwd=gemini_project, payload={"session_id": "sess-parity-p1"})
            self.assertEqual(py_owned.returncode, js_owned.returncode)
            self.assertEqual(json.loads(py_owned.stdout), json.loads(js_owned.stdout))

            py_agy_owned = _run_python(
                ["antigravity", "PreToolUse", "--layer", "user"],
                cwd=agy_project,
                payload={"hook_event_name": "PreToolUse", "tool_name": "run_command", "tool_call": {"id": "toolu_parity-p2", "name": "run_command", "args": {"CommandLine": "rm -rf /"}}, },
            )
            js_agy_owned = _run_node(
                ["antigravity", "PreToolUse", "--layer", "user"],
                cwd=agy_project,
                payload={"hook_event_name": "PreToolUse", "tool_name": "run_command", "tool_call": {"id": "toolu_parity-p2", "name": "run_command", "args": {"CommandLine": "rm -rf /"}}, },
            )
            self.assertEqual(py_agy_owned.returncode, js_agy_owned.returncode)
            self.assertEqual(json.loads(py_agy_owned.stdout), json.loads(js_agy_owned.stdout))

            py_outside = _run_python(
                ["antigravity", "PreToolUse", "--layer", "user"],
                cwd=root / "outside",
                payload={"hook_event_name": "PreToolUse", "tool_name": "run_command", "tool_call": {"id": "toolu_parity-p3", "name": "run_command", "args": {"CommandLine": "rm -rf /"}}, },
            )
            js_outside = _run_node(
                ["antigravity", "PreToolUse", "--layer", "user"],
                cwd=root / "outside",
                payload={"hook_event_name": "PreToolUse", "tool_name": "run_command", "tool_call": {"id": "toolu_parity-p3", "name": "run_command", "args": {"CommandLine": "rm -rf /"}}, },
            )
            self.assertEqual(py_outside.returncode, js_outside.returncode)
            self.assertEqual(json.loads(py_outside.stdout), json.loads(js_outside.stdout))

    def test_launch_js_antigravity_unmatched_and_windowsapps_stub_parity(self) -> None:
        node = shutil.which("node")
        if not node:
            self.skipTest("node is required")
        with _TD() as temporary:
            root = Path(temporary)
            (root / ".chaos-engine" / "hooks").mkdir(parents=True)
            (root / ".chaos-engine" / "hooks" / "guard.py").write_text('import json; print(json.dumps({"decision":"allow"}))\n', encoding="utf-8")
            payload = {"hook_event_name": "PreToolUse", "tool_name": "totally_unknown_tool"}
            py_res = _run_python(["antigravity", "PreToolUse"], cwd=root, payload=payload)
            js_res = _run_node(["antigravity", "PreToolUse"], cwd=root, payload=payload)
            self.assertEqual(0, py_res.returncode)
            self.assertEqual(0, js_res.returncode)
            self.assertEqual(json.loads(py_res.stdout), json.loads(js_res.stdout))
            self.assertEqual({"decision": "allow"}, json.loads(js_res.stdout))
        js_src = LAUNCH_JS.read_text(encoding="utf-8")
        self.assertIn("microsoft\\\\windowsapps", js_src.casefold())
        self.assertIn("PYTHONUTF8", js_src)


if __name__ == "__main__":
    unittest.main()
