"""#495 REQ-4: Atomic Step-Boundary Scratchpad, Kill-Resume, OpenCode Compaction & Output Store."""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import hooks_root, runtime_root, tool_entry  # noqa: E402
TOOL = tool_entry(ROOT)
GUARD = hooks_root(ROOT) / "guard.py"
SURFACES = runtime_root(ROOT) / "hook_surfaces.py"
OUTPUT_STORE = runtime_root(ROOT) / "tool_output_store.py"

def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod

class ScratchpadCompaction495Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.surfaces = _load(SURFACES, "ce_surfaces_req4")
        cls.store = _load(OUTPUT_STORE, "ce_output_store_req4")

    def _env(self, root: Path) -> dict[str, str]:
        tasks = root / "tasks"
        tasks.mkdir(exist_ok=True)
        home = root / "home"
        home.mkdir(exist_ok=True)
        env = os.environ.copy()
        env["CHAOS_ENGINE_TASKS_DIR"] = str(tasks)
        env["HOME"] = str(home)
        env.pop("CHAOS_ENGINE_CONTEXT_WINDOW", None)
        return env

    def test_req4_ac1_and_ac2_scratchpad_location_cap_and_kill_resume(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            work = root / "work"
            work.mkdir()
            spec = root / "spec.md"
            spec.write_text("# spec\n", encoding="utf-8")
            env = self._env(root)
            # Create 4-item fixture, finish I1 & I2, simulate kill after item 2.
            subprocess.run(
                [sys.executable, str(TOOL), "checkpoint", "t-kill", "start", "--start", "--workdir", str(work), "--allow-volatile", "--spec", str(spec), "--next", "complete I1"],
                cwd=work, env=env, check=True, capture_output=True, text=True,
            )
            for idx in range(1, 5):
                subprocess.run(
                    [sys.executable, str(TOOL), "checkpoint", "t-kill", "--item", f"I{idx}", "--files", f"f{idx}.py", "--goal", f"goal {idx}", "--check", "true", "--workdir", str(work)],
                    cwd=work, env=env, check=True, capture_output=True, text=True,
                )
            for idx in (1, 2):
                (work / f"f{idx}.py").write_text("ok = True\n", encoding="utf-8")
                subprocess.run([sys.executable, str(TOOL), "checkpoint", "t-kill", "--item", f"I{idx}", "--run-check", "--workdir", str(work)], cwd=work, env=env, check=True, capture_output=True, text=True, )
                subprocess.run([sys.executable, str(TOOL), "checkpoint", "t-kill", "--item", f"I{idx}", "--status", "done", "--workdir", str(work)], cwd=work, env=env, check=True, capture_output=True, text=True, )
            subprocess.run([sys.executable, str(TOOL), "checkpoint", "t-kill", "after-i2", "--workdir", str(work), "--allow-volatile", "--next", "implement I3"], cwd=work, env=env, check=True, capture_output=True, text=True, )
            scratch = Path(env["CHAOS_ENGINE_TASKS_DIR"]) / "t-kill.scratch.md"
            self.assertTrue(scratch.is_file())
            self.assertLessEqual(len(scratch.read_text(encoding="utf-8").splitlines()), 60)
            self.assertFalse((work / "t-kill.scratch.md").exists())

            # Fresh process with zero chat history resumes from `resume t-kill` alone at I3 and finishes.
            resumed = subprocess.run([sys.executable, str(TOOL), "resume", "t-kill"], cwd=work, env=env, check=True, capture_output=True, text=True, )
            self.assertIn("Resume at: implement I3", resumed.stdout)
            for idx in (3, 4):
                (work / f"f{idx}.py").write_text("ok = True\n", encoding="utf-8")
                subprocess.run([sys.executable, str(TOOL), "checkpoint", "t-kill", "--item", f"I{idx}", "--run-check", "--workdir", str(work)], cwd=work, env=env, check=True, capture_output=True, text=True, )
                subprocess.run([sys.executable, str(TOOL), "checkpoint", "t-kill", "--item", f"I{idx}", "--status", "done", "--workdir", str(work)], cwd=work, env=env, check=True, capture_output=True, text=True, )
            done = subprocess.run([sys.executable, str(TOOL), "checkpoint", "t-kill", "done", "--workdir", str(work), "--allow-volatile", "--check", "true", "--run-check"], cwd=work, env=env, check=True, capture_output=True, text=True, )
            self.assertEqual(0, done.returncode)

    def test_req4_ac3_opencode_compaction_returns_resume_without_llm_call(self) -> None:
        node = shutil.which("node")
        if node is None:
            self.skipTest("node is required")
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            work = root / "work"
            work.mkdir()
            spec = root / "spec.md"
            spec.write_text("# spec\n", encoding="utf-8")
            env = self._env(root)
            subprocess.run(
                [sys.executable, str(TOOL), "checkpoint", "t-cmp", "s1", "--start", "--workdir", str(work), "--allow-volatile", "--spec", str(spec), "--next", "run I2 tests"],
                cwd=work, env=env, check=True, capture_output=True, text=True,
            )
            # Verify guard PreCompact emits compactionResult from active ledger.
            guard_res = subprocess.run([sys.executable, str(GUARD)], input=json.dumps({"hook_event_name": "PreCompact", "session_id": "s-cmp", "cwd": str(work)}), cwd=work, env=env, capture_output=True, text=True, check=True, )
            parsed = json.loads(guard_res.stdout)
            self.assertIn("Resume at: run I2 tests", parsed.get("compactionResult", ""))

            # Also verify OpenCode JS plugin sets event.result on compaction.
            (work / "package.json").write_text('{"type":"module"}\n', encoding="utf-8")
            (work / "plugin.js").write_text(self.surfaces.opencode_plugin_source(), encoding="utf-8")
            stub = work / "node_modules" / "@opencode" / "plugin"
            stub.mkdir(parents=True)
            (stub / "package.json").write_text('{"type":"module","main":"index.js"}\n', encoding="utf-8")
            (stub / "index.js").write_text("export const Plugin = { define(d) { return d; } };\n", encoding="utf-8")
            hooks_dir = work / ".chaos-engine" / "hooks"
            hooks_dir.mkdir(parents=True)
            shutil.copy2(GUARD, hooks_dir / "launch.py")
            # Minimal wrapper calling real guard.py.
            (hooks_dir / "launch.py").write_text(f"import runpy, sys; sys.exit(runpy.run_path({str(GUARD)!r}, run_name='__main__'))\n", encoding="utf-8", )
            driver = work / "driver.mjs"
            driver.write_text(
                'import plugin from "./plugin.js";\n'
                "const hooks = {};\n"
                "await plugin.setup({\n"
                "  location: { directory: process.cwd() },\n"
                "  session: { async hook(n, fn) { hooks[n] = fn; } },\n"
                "  tool: { async hook() {} },\n"
                "  permission: { async hook() {} },\n"
                "  shell: { async hook() {} },\n"
                "});\n"
                'const evt = { sessionID: "s-cmp", result: null };\n'
                "await hooks.compaction(evt);\n"
                "console.log(JSON.stringify(evt));\n",
                encoding="utf-8",
            )
            node_env = {**env, "CE_OPENCODE_PYTHON": sys.executable}
            res = subprocess.run([node, str(driver)], cwd=work, env=node_env, capture_output=True, text=True, check=False, timeout=15, )
            self.assertEqual(0, res.returncode, res.stderr)
            evt_out = json.loads(res.stdout.strip().splitlines()[-1])
            self.assertIn("Resume at: run I2 tests", str(evt_out.get("result") or ""))

    def test_req4_ac4_large_tool_output_head_and_retrievable(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            project = Path(td)
            big = "\n".join(f"line-{i}: payload " + ("x" * 60) for i in range(40))
            preview = self.store.compact_head_preview(big, name="big.log", max_head_lines=10, budget="ultra-lean", project=project)
            lines = preview.splitlines()
            self.assertLessEqual(len(lines), 11)
            self.assertIn("[tool-output id=", preview)
            row_id = preview.split("[tool-output id=", 1)[1].split(" ", 1)[0]
            resumed = subprocess.run([sys.executable, str(TOOL), "output-resume", row_id, "--project", str(project)], cwd=project, capture_output=True, text=True, check=True, )
            self.assertIn("line-39:", resumed.stdout)

if __name__ == "__main__":
    unittest.main()
