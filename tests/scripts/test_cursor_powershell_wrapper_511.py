"""#511 — Cursor Windows preToolUse PowerShell wrapper pipeline safety."""
from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import runtime_root  # noqa: E402

def _load():
    spec = importlib.util.spec_from_file_location("hosts", runtime_root(ROOT) / "hosts.py")
    if spec is None or spec.loader is None:
        raise ImportError("cannot load hosts")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

class CursorPowerShellWrapperTest(unittest.TestCase):
    def test_cursor_windows_pretooluse_is_pipeline_safe_and_under_char_cap(self):
        hosts = _load()
        cmd = hosts.chaos_guard_locator_command(windows=True, host="cursor", event="preToolUse")
        self.assertTrue(cmd.lstrip().startswith("&{"), f"expected &{{ prefix, got: {cmd[:80]}")
        self.assertLessEqual(len(cmd), hosts.HOOK_COMMAND_MAX_CHARS)
        err = hosts.powershell_hook_parse_error(cmd, cursor_pipeline=True)
        self.assertIsNone(err, f"unexpected parse error: {err}")

    def test_legacy_dollar_assignment_triggers_distinct_cursor_parser_error(self):
        hosts = _load()
        cmd = "$a='.chaos-engine/hooks/launch.py','cursor','preToolUse';"
        err = hosts.powershell_hook_parse_error(cmd, cursor_pipeline=True)
        self.assertIsNotNone(err)
        self.assertIn("ParserError", err)
        self.assertNotIn("no Python 3.14+", err)

    def test_installed_hook_drift_flags_legacy_cursor_assignment_command(self):
        hosts = _load()
        with tempfile.TemporaryDirectory() as td:
            hooks_json = Path(td) / ".cursor" / "hooks.json"
            hooks_json.parent.mkdir(parents=True)
            hooks_json.write_text('{"hooks":{"preToolUse":[{"command":"$a=\'.chaos-engine/hooks/launch.py\',\'cursor\',\'preToolUse\'"}]}}', encoding="utf-8", )
            findings = hosts.installed_hook_drift(Path(td))
        kinds = [f.get("kind") for f in findings]
        self.assertIn("cursor-powershell-parse", kinds)

    def test_pwsh_cursor_pipeline_executes_launch_py_and_missing_python_reports_no_python(self):
        if shutil.which("pwsh") is None:
            self.skipTest("pwsh not available")
        hosts = _load()
        cmd = hosts.chaos_guard_locator_command(windows=True, host="cursor", event="preToolUse")

        # (a) launch.py receives stdin JSON and writes marker file
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            hooks_dir = td_path / ".chaos-engine" / "hooks"
            hooks_dir.mkdir(parents=True)
            launch_py = hooks_dir / "launch.py"
            marker_path = str(td_path / "marker.txt")
            launch_py.write_text(
                f'import json, sys\n'
                'd=json.loads(sys.stdin.read())\n'
                f'm=open("{marker_path}","w")\n'
                'm.write(",".join(sys.argv[1:]))\n'
                'm.write("|");m.write(json.dumps(d))\n'
                "m.close()\n"
                "print('{\"continue\":true}\\n')\n",
                encoding="utf-8",
            )
            hook_json = td_path / "hook.json"
            hook_json.write_text('{"tool_name":"Read"}', encoding="utf-8")
            result = subprocess.run(["pwsh", "-NoProfile", "-NonInteractive", f"-Command", f'Get-Content -LiteralPath "{hook_json}" -Raw -Encoding UTF8 | & {{ $input | {cmd} }}'], cwd=td, capture_output=True, text=True, timeout=30, )
            self.assertEqual(0, result.returncode, f"stderr: {result.stderr}")
            marker = (td_path / "marker.txt").read_text(encoding="utf-8")
            self.assertIn("cursor", marker)
            self.assertIn("preToolUse", marker)
            self.assertIn("Read", marker)

        # (b) missing python3 → exit 2 with no Python message
        empty_dir = Path(tempfile.mkdtemp())
        try:
            pwsh_path = shutil.which("pwsh")
            result = subprocess.run([pwsh_path, "-NoProfile", "-NonInteractive", f"-Command", f"& {{ $input | {cmd} }}"], cwd=empty_dir, capture_output=True, text=True, timeout=30, env={**os.environ, "PATH": str(empty_dir)}, )
            self.assertEqual(2, result.returncode)
            self.assertIn("no Python 3.14+; reinstall", result.stdout + result.stderr)
        finally:
            import shutil as _shutil
            _shutil.rmtree(empty_dir, ignore_errors=True)
