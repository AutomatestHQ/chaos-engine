"""OpenCode after-hook forwards tool output into the guard payload (#227).
PostToolUse stdout secret scan reads ``tool_response``. The bridge must put the
after-hook output on that field.
"""
from __future__ import annotations
from tests.support import ROOT, _TD, load_mod as load, runtime_root, _rt, _wt
import json
import os
import shutil
import subprocess
import sys
import textwrap
import unittest
from pathlib import Path
class OpenCodeToolResponseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.surfaces = load("ce_opencode_tool_response_surfaces", runtime_root(ROOT) / "hook_surfaces.py")
    def test_after_hook_forwards_tool_response_stdout(self):
        node = shutil.which("node")
        if node is None:
            self.fail("node is required to prove the OpenCode tool_response bridge")
        source = self.surfaces.opencode_plugin_source()
        self.assertIn("tool_response", source)
        with _TD() as temporary:
            root = Path(temporary)
            _wt(root / "package.json", '{"type":"module"}\n')
            _wt(root / "plugin.js", source)
            stub = root / "node_modules" / "@opencode" / "plugin"
            stub.mkdir(parents=True)
            _wt(stub / "package.json", '{"type":"module","main":"index.js"}\n')
            _wt(stub / "index.js", "export const Plugin = { define(definition) { return definition; } };\n")
            fake = root / "fake-python.py"
            fake.write_text(
                textwrap.dedent(
                    """\
                    import json, os, sys
                    raw = sys.stdin.read()
                    open(os.environ["FAKE_STDIN"], "w", encoding="utf-8").write(raw)
                    print(json.dumps({"decision": "allow"}))
                    """
                ),
                encoding="utf-8",
            )
            driver = root / "driver.mjs"
            driver.write_text(
                textwrap.dedent(
                    """\
                    import plugin from "./plugin.js";
                    const hooks = {};
                    await plugin.setup({
                      location: { directory: process.cwd() },
                      session: { async hook() {} },
                      tool: { async hook(name, fn) { hooks[name] = fn; } },
                      permission: { async hook() {} },
                      shell: { async hook() {} },
                    });
                    await hooks["execute.after"]({
                      tool: "bash",
                      input: { command: "printf hidden" },
                      sessionID: "ses",
                      callID: "call",
                      result: { stdout: "AKIAIOSFODNN7EXAMPLE", stderr: "", exit_code: 0 },
                    });
                    console.log("after-ok");
                    """
                ),
                encoding="utf-8",
            )
            hooks = root / ".chaos-engine" / "hooks"
            hooks.mkdir(parents=True)
            _wt(hooks / "launch.py", _rt(fake))
            env = os.environ.copy()
            env["FAKE_STDIN"] = str(root / "stdin.txt")
            env["CE_OPENCODE_PYTHON"] = sys.executable
            completed = subprocess.run([node, str(driver)], cwd=root, capture_output=True, text=True, env=env, check=False, timeout=15, )
            self.assertIn("after-ok", completed.stdout, completed.stderr)
            recorded = json.loads(_rt(root / "stdin.txt"))
        self.assertEqual("PostToolUse", recorded["hook_event_name"])
        self.assertEqual({"command": "printf hidden"}, recorded["tool_input"])
        response = recorded["tool_response"]
        self.assertIsInstance(response, dict)
        self.assertIn("AKIAIOSFODNN7EXAMPLE", str(response.get("stdout") or response.get("output") or ""))
if __name__ == "__main__":
    unittest.main()
