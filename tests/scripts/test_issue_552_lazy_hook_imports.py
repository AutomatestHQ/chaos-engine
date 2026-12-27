"""Issue 552: network and rare imports stay off the PreToolUse allow path.
A safe Read and a Bash allow do not import the network stack, inspect, or shutil.
A delete command still imports urllib.request. Delete-group patterns stay uncompiled
on a harmless Read and on a command that is not a delete.
"""
from __future__ import annotations
import sys as _s; from pathlib import Path as _P; _s.path.insert(0, str(_P(__file__).resolve().parents[2]))  # noqa: E402,E702
from tests.support import ROOT  # noqa: E402
import json
import os
import subprocess
import sys
import unittest
BANNED = ("urllib.request", "ssl", "http.client", "email", "inspect", "shutil", )
_CHILD = r"""
import io, json, os, re, sys
root = os.environ["CE_ROOT"]
sys.path.insert(0, os.path.join(root, "harness"))
patterns = []
original = re.compile
def wrapped(pattern, flags=0):
    if isinstance(pattern, str):
        patterns.append(pattern)
    return original(pattern, flags)
re.compile = wrapped
sys.stdin = io.StringIO(os.environ["CE_PAYLOAD"])
os.chdir(root)
sys.argv = ["guard.py"]
import runpy
code = 0
try:
    runpy.run_path(os.path.join(root, "harness", "hooks", "guard.py"), run_name="__main__")
except SystemExit as exc:
    code = exc.code if isinstance(exc.code, int) else 0
delete_group = any(
    "delete|cleanup" in item or "delete-check" in item for item in patterns
)
sys.stderr.write(json.dumps({
    "code": code,
    "present": [name for name in %s if name in sys.modules],
    "delete_group": delete_group,
}) + "\n")
""" % (json.dumps(BANNED),)
def _hook(payload: dict) -> dict:
    env = os.environ.copy()
    env["CE_ROOT"] = str(ROOT)
    env["CE_PAYLOAD"] = json.dumps(payload)
    env["PYTHONPATH"] = str(ROOT / "harness") + os.pathsep + env.get("PYTHONPATH", "")
    completed = subprocess.run([sys.executable, "-c", _CHILD], cwd=ROOT, env=env, capture_output=True, text=True, check=False, )
    line = completed.stderr.strip().splitlines()[-1]
    report = json.loads(line)
    report["process_stdout"] = completed.stdout
    report["process_stderr"] = completed.stderr
    return report
class LazyHookImportsTest(unittest.TestCase):
    def test_safe_read_skips_network_and_delete_patterns(self) -> None:
        report = _hook({"hook_event_name": "PreToolUse", "tool_name": "Read", "session_id": "s552-read", "cwd": str(ROOT), "tool_input": {"file_path": "harness/hooks/fast_path.py"}, })
        self.assertEqual(report["present"], [], report["process_stderr"][-500:])
        self.assertFalse(report["delete_group"])
        self.assertEqual(report["code"], 0)
    def test_bash_allow_skips_network_stack(self) -> None:
        report = _hook({"hook_event_name": "PreToolUse", "tool_name": "Bash", "session_id": "s552-bash", "cwd": str(ROOT), "tool_input": {"command": "git status"}, })
        self.assertEqual(report["present"], [], report["process_stderr"][-800:])
        self.assertFalse(report["delete_group"])
        self.assertEqual(report["code"], 0)
    def test_delete_command_imports_urllib(self) -> None:
        report = _hook({"hook_event_name": "PreToolUse", "tool_name": "Bash", "session_id": "s552-rm", "cwd": str(ROOT), "tool_input": {"command": "rm -f harness/hooks/fast_path.py"}, })
        self.assertIn("urllib.request", report["present"])
if __name__ == "__main__":
    unittest.main()
