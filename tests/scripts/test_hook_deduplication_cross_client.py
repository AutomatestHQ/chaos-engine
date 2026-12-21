"""Cross-client hook dedupe: project-wins, burst window, Grok one channel (#610)."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from runtime.repo_layout import hooks_root  # noqa: E402

HOST_FILES = {
    "grok": Path(".grok/hooks/lifecycle.json"),
    "claude": Path(".claude/settings.json"),
    "codex": Path(".codex/hooks.json"),
    "cursor": Path(".cursor/hooks.json"),
    "copilot": Path(".github/hooks/chaos-engine.json"),
    "gemini": Path(".gemini/settings.json"),
    "opencode": Path(".opencode/plugins"),
    "antigravity": Path(".agents/hooks.json"),
}

def _load(name: str, relative: str):
    path = hooks_root(ROOT) / relative
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

class HookDedupeTests(unittest.TestCase):
    def test_project_wins_short_circuit_for_every_host(self):
        launch = hooks_root(ROOT) / "launch.py"
        for host, relative in HOST_FILES.items():
            with self.subTest(host=host), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                project = root / "project"
                payload = root / "user-payload"
                (payload / "hooks").mkdir(parents=True)
                # Guard would deny if reached without project-wins short-circuit.
                (payload / "hooks" / "guard.py").write_text("import sys; sys.exit(2)\n", encoding="utf-8")
                (project / ".chaos-engine" / "hooks").mkdir(parents=True)
                (project / ".chaos-engine" / "hooks" / "launch.py").write_text("#\n", encoding="utf-8")
                target = project / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                if relative.name == "plugins":
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target.write_text("{}\n", encoding="utf-8")
                env = {**os.environ, "CHAOS_ENGINE_USER_PAYLOAD": str(payload), "CHAOS_ENGINE_USER_HOME": str(root / "home"), "CHAOS_ENGINE_USER_DIR": str(root / "data"), }
                completed = subprocess.run([sys.executable, str(launch), host, "SessionStart", "--layer", "user"], cwd=project, input="{}", capture_output=True, text=True, env=env, check=False, )
                self.assertEqual(0, completed.returncode, completed.stderr)
                self.assertEqual({}, json.loads(completed.stdout))

    def test_user_layer_runs_without_project_overlay(self):
        launch = hooks_root(ROOT) / "launch.py"
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            completed = subprocess.run(
                [sys.executable, str(launch), "claude", "SessionStart", "--layer", "user"],
                cwd=temporary,
                input="{}",
                capture_output=True,
                text=True,
                check=False,
                env={**os.environ, "CHAOS_ENGINE_USER_PAYLOAD": "", "CHAOS_ENGINE_USER_HOME": str(root / "home"), "CHAOS_ENGINE_USER_DIR": str(root / "data"), },
            )
            self.assertEqual(0, completed.returncode, completed.stderr)
            self.assertNotIn("Traceback", completed.stderr)

    def test_session_start_burst_and_new_session(self):
        module = _load("ce_hook_dedupe_test", "hook_dedupe.py")
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            digest = "abc"
            first = module.already_emitted(project, host="grok", event_name="SessionStart", session_id=None, tool_call_id=None, content_digest=digest, )
            second = module.already_emitted(project, host="grok", event_name="SessionStart", session_id=None, tool_call_id=None, content_digest=digest, )
            other = module.already_emitted(project, host="grok", event_name="SessionStart", session_id="sess-2", tool_call_id=None, content_digest=digest, )
            self.assertFalse(first)
            self.assertTrue(second)
            self.assertFalse(other)

    def test_grok_session_start_is_system_message_only(self):
        kernel = _load("ce_kernel_dedupe", "kernel_parts/00.py")
        kernel._session_start_max_bytes.value = 4096
        adapted = {"additionalContext": "ChaosEngine once"}
        kernel._copy_grok_session_start(adapted, "SessionStart", "grok")
        self.assertEqual("ChaosEngine once", adapted.get("systemMessage"))
        self.assertNotIn("additionalContext", adapted)

    def test_pretool_tool_call_id_dedupes(self):
        module = _load("ce_hook_dedupe_tool", "hook_dedupe.py")
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            kwargs = dict(project=project, host="claude", event_name="PreToolUse", session_id="s", tool_call_id="call-1", content_digest="", )
            self.assertFalse(module.already_emitted(**kwargs))
            self.assertTrue(module.already_emitted(**kwargs))
            kwargs["tool_call_id"] = "call-2"
            self.assertFalse(module.already_emitted(**kwargs))

if __name__ == "__main__":
    unittest.main()
