"""#495 REQ-5: Unified Anti-Premature-Stop Continuation Engine & Adapters."""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
_TD = tempfile.TemporaryDirectory
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import hooks_root, rules_root, runtime_root, skills_root, tool_entry  # noqa: E402
TOOL = tool_entry(ROOT)
GUARD = hooks_root(ROOT) / "guard.py"
DISPATCH = skills_root(ROOT) / "local-agency" / "scripts" / "dispatch.py"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


CG = _load("ce_test_cg", hooks_root(ROOT) / "continuation_gate.py")
LEDGER = _load("ce_test_ledger", runtime_root(ROOT) / "task_ledger.py")
SURFACES = _load("ce_test_surfaces", runtime_root(ROOT) / "hook_surfaces.py")


class ContinuationEngine495Test(unittest.TestCase):
    def _env(self, root: Path, **extra: str) -> dict[str, str]:
        tasks_dir = root / "tasks"
        tasks_dir.mkdir(exist_ok=True)
        env = os.environ.copy()
        env["CHAOS_ENGINE_TASKS_DIR"] = str(tasks_dir)
        env["HOME"] = str(root / "home")
        (root / "home").mkdir(exist_ok=True)
        env.update(extra)
        return env

    def _init_repo(self, root: Path) -> Path:
        repo = root / "repo"
        repo.mkdir()
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        subprocess.run(["git", "-C", str(repo), "config", "user.name", "Tester"], check=True)
        subprocess.run(["git", "-C", str(repo), "config", "user.email", "t@example.com"], check=True)
        (repo / "a.py").write_text("x = 1\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
        subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "init"], check=True)
        return repo

    def _run_tool(self, *args: str, cwd: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, str(TOOL), *args], cwd=cwd, env=env, capture_output=True, text=True, check=False)

    def test_req5_ac1_decision_matrix_states(self) -> None:
        base_item = [{"item": "I1", "status": "todo", "files": ["a.py"]}]
        # All 9 required decision conditions
        self.assertEqual("no_active_ledger", CG.evaluate_continuation(ledger_active=False)["reason"])
        self.assertEqual("all_items_closed", CG.evaluate_continuation(ledger_active=True, open_items=())["reason"])
        open_d = CG.evaluate_continuation(ledger_active=True, open_items=base_item, resume_text="Resume at: I1")
        self.assertTrue(open_d["continue_loop"])
        self.assertEqual(2, open_d["exit_code"])
        self.assertIn("Resume at: I1", open_d["prompt"])
        self.assertIn("Do the `Resume at:` action, then checkpoint.", open_d["prompt"])
        self.assertEqual("max_iterations_reached", CG.evaluate_continuation(ledger_active=True, open_items=base_item, iterations_used=25)["reason"])
        self.assertEqual("blocked: stalled", CG.evaluate_continuation(ledger_active=True, open_items=base_item, stalled_iterations=2)["reason"])
        self.assertEqual("blocked: repeated_failure", CG.evaluate_continuation(ledger_active=True, open_items=base_item, same_fail_hash_count=3)["reason"])
        self.assertEqual("user_aborted", CG.evaluate_continuation(ledger_active=True, open_items=base_item, user_aborted=True)["reason"])
        self.assertEqual("compaction_pending", CG.evaluate_continuation(ledger_active=True, open_items=base_item, compaction_pending=True)["reason"])
        self.assertEqual("foreign_session_ledger", CG.evaluate_continuation(ledger_active=True, open_items=base_item, session_matches=False)["reason"])

        # Verify evaluate_task_stop checks foreign session and check_result fail hashes.
        with _TD() as td:
            root = Path(td)
            repo = self._init_repo(root)
            env = self._env(root)
            for item_args in [("checkpoint", "t-s", "--item", "I1", "--files", "a.py", "--goal", "g", "--check", "false", "--workdir", str(repo), "--session-id", "sess-A"), ]:
                self.assertEqual(0, self._run_tool(*item_args, cwd=repo, env=env).returncode)
            old = os.environ.get("CHAOS_ENGINE_TASKS_DIR")
            os.environ["CHAOS_ENGINE_TASKS_DIR"] = env["CHAOS_ENGINE_TASKS_DIR"]
            try:
                foreign = CG.evaluate_task_stop(LEDGER, repo, session_id="sess-B", task_name="t-s", record_progress=False)
                self.assertEqual("foreign_session_ledger", foreign["reason"])
                self.assertFalse(foreign["continue_loop"])
            finally:
                if old is None:
                    os.environ.pop("CHAOS_ENGINE_TASKS_DIR", None)
                else:
                    os.environ["CHAOS_ENGINE_TASKS_DIR"] = old

    def test_req5_ac2_stop_hook_reprompts_three_items_and_halts_on_stall(self) -> None:
        with _TD() as td:
            root = Path(td)
            repo = self._init_repo(root)
            env = self._env(root)
            for idx in (1, 2, 3):
                r = self._run_tool("checkpoint", "t-stop", "--item", f"I{idx}", "--files", "a.py", "--goal", f"step {idx}", "--check", "python3 -c 'pass'", "--workdir", str(repo), "--session-id", "s-stop", cwd=repo, env=env)
                self.assertEqual(0, r.returncode, r.stderr)

            def call_stop() -> subprocess.CompletedProcess[str]:
                return subprocess.run([sys.executable, str(GUARD)], input=json.dumps({"hook_event_name": "Stop", "session_id": "s-stop", "cwd": str(repo)}), cwd=repo, env=env, capture_output=True, text=True, check=False)

            # While open items exist, closing 1 item per iteration keeps progressing & re-prompting.
            for idx in (1, 2, 3):
                stop_r = call_stop()
                self.assertEqual(2, stop_r.returncode, stop_r.stdout + stop_r.stderr)
                self.assertIn("Do the `Resume at:` action, then checkpoint.", stop_r.stdout)
                done_r = self._run_tool("checkpoint", "t-stop", "--item", f"I{idx}", "--status", "done", "--run-check", "--workdir", str(repo), "--session-id", "s-stop", cwd=repo, env=env)
                self.assertEqual(0, done_r.returncode, done_r.stderr)

            # All 3 items done -> Stop allowed (exit 0).
            final_r = call_stop()
            self.assertEqual(0, final_r.returncode, final_r.stdout + final_r.stderr)

            # Separate stalled fixture: halts after 2 stalled iterations (`blocked: stalled`).
            self.assertEqual(0, self._run_tool("checkpoint", "t-stall", "--item", "I1", "--files", "a.py", "--goal", "stall", "--check", "python3 -c 'pass'", "--workdir", str(repo), "--session-id", "s-stall", cwd=repo, env=env).returncode)
            call_stall = lambda: subprocess.run([sys.executable, str(GUARD)], input=json.dumps({"hook_event_name": "Stop", "session_id": "s-stall", "cwd": str(repo)}), cwd=repo, env=env, capture_output=True, text=True, check=False)
            self.assertEqual(2, call_stall().returncode)
            self.assertEqual(2, call_stall().returncode)
            halted = call_stall()
            self.assertEqual(0, halted.returncode, halted.stdout + halted.stderr)
            self.assertIn("blocked: stalled", halted.stdout)

    def test_req5_ac3_opencode_idle_cooldown_abort_and_compaction_silence(self) -> None:
        node = shutil.which("node")
        if node is None:
            self.skipTest("node is not installed")
        with _TD() as td:
            root = Path(td)
            repo = self._init_repo(root)
            env = self._env(root)
            r = self._run_tool("checkpoint", "t-oc", "--item", "I1", "--files", "a.py", "--goal", "opencode", "--check", "python3 -c 'pass'", "--workdir", str(repo), "--session-id", "oc-1", cwd=repo, env=env)
            self.assertEqual(0, r.returncode, r.stderr)

            ce_dir = repo / ".chaos-engine"
            hooks_dir = ce_dir / "hooks"
            hooks_dir.mkdir(parents=True, exist_ok=True)
            # Symlink source hooks/runtime/rules so launch.py works inside isolated repo.
            for sub, target in (("hooks", hooks_root(ROOT)), ("runtime", runtime_root(ROOT)), ("rules", rules_root(ROOT))):
                link = ce_dir / sub
                if sub == "hooks":
                    shutil.rmtree(hooks_dir)
                link.symlink_to(target)

            plugin_js = repo / "plugin.mjs"
            plugin_js.write_text(SURFACES.opencode_plugin_source(), encoding="utf-8")
            oc_pkg = repo / "node_modules" / "@opencode" / "plugin"
            oc_pkg.mkdir(parents=True)
            (oc_pkg / "package.json").write_text('{"name":"@opencode/plugin","type":"module","main":"./index.js"}\n', encoding="utf-8")
            (oc_pkg / "index.js").write_text("export const Plugin = { define: (p) => p };\n", encoding="utf-8")
            (repo / "package.json").write_text('{"type":"module"}\n', encoding="utf-8")

            driver = repo / "driver.mjs"
            driver.write_text(
                textwrap.dedent(
                    """\
                    import plugin from "./plugin.mjs";

                    function domain() {
                      const hooks = {};
                      return { hooks, async hook(name, fn) { hooks[name] = fn; } };
                    }
                    const session = domain();
                    const prompts = [];
                    session.prompt = async (arg) => { prompts.push(arg); };
                    const tool = domain();
                    const permission = domain();
                    const shell = domain();
                    let subFn = null;
                    const event = { async subscribe(fn) { subFn = fn; } };

                    await plugin.setup({
                      location: { directory: process.cwd() },
                      session, tool, permission, shell, event,
                    });

                    // 1. Overlapping concurrent idle events -> at most 1 prompt.
                    const idleType = "session" + ".idle";
                    await Promise.all([
                      subFn({ type: idleType, properties: { sessionID: "oc-1" } }),
                      subFn({ type: idleType, properties: { sessionID: "oc-1" } }),
                    ]);
                    // 2. Immediate second idle inside 5s cooldown -> ignored (still 1 prompt).
                    await subFn({ type: idleType, properties: { sessionID: "oc-1" } });
                    // 3. Compaction agent & title agent -> ignored.
                    await subFn({ type: idleType, properties: { sessionID: "oc-other", agent: "compaction" } });
                    await subFn({ type: idleType, properties: { sessionID: "oc-other", agent: "title" } });
                    // 4. Compaction active -> silent.
                    await subFn({ type: "session.compacting", properties: { sessionID: "oc-2" } });
                    await subFn({ type: idleType, properties: { sessionID: "oc-2" } });
                    // 5. User abort -> permanently silent on subsequent idle.
                    await subFn({ type: "session.aborted", properties: { sessionID: "oc-1" } });
                    await subFn({ type: idleType, properties: { sessionID: "oc-1" } });

                    console.log(JSON.stringify({ count: prompts.length, prompts }));
                    """
                ),
                encoding="utf-8",
            )
            run_node = subprocess.run([node, str(driver)], cwd=repo, env={**env, "CE_OPENCODE_PYTHON": sys.executable, "CE_OPENCODE_IDLE_COOLDOWN_MS": "5000"}, capture_output=True, text=True, check=True)
            parsed = json.loads(run_node.stdout.strip().splitlines()[-1])
            self.assertEqual(1, parsed["count"], run_node.stdout)
            self.assertIn("Do the `Resume at:` action, then checkpoint.", parsed["prompts"][0]["text"])

    def test_req5_ac4_and_ac5_outer_runner_exits_and_force_push_guard(self) -> None:
        with _TD() as td:
            root = Path(td)
            repo = self._init_repo(root)
            env = self._env(root)

            # Success case: worker closes I1 then I2 across iterations -> exit 0
            worker = root / "worker.py"
            worker.write_text(
                textwrap.dedent(
                    f"""\
                    import os, subprocess, sys
                    tool = {str(TOOL)!r}
                    ledger_file = {str(Path(env["CHAOS_ENGINE_TASKS_DIR"]) / "t-ok.jsonl")!r}
                    step_file = {str(root / "count.txt")!r}
                    n = int(open(step_file).read()) if os.path.exists(step_file) else 0
                    n += 1
                    open(step_file, "w").write(str(n))
                    item = f"I{{n}}"
                    subprocess.run([sys.executable, tool, "checkpoint", "t-ok", "--item", item,
                                    "--status", "done", "--run-check"], check=True)
                    """
                ),
                encoding="utf-8",
            )
            for idx in (1, 2):
                self.assertEqual(0, self._run_tool("checkpoint", "t-ok", "--item", f"I{idx}", "--files", "a.py", "--goal", f"ok {idx}", "--check", "python3 -c 'pass'", "--workdir", str(repo), cwd=repo, env=env).returncode)
            ok = self._run_tool("loop", "t-ok", "--workdir", str(repo), "--max-iterations", "5", "--", sys.executable, str(worker), cwd=repo, env=env)
            self.assertEqual(0, ok.returncode, ok.stdout + ok.stderr)

            # assert-justified: table-driven subTest consolidation preserves all AC4/AC5 loop exit assertions (#715)
            prog = root / "prog.py"
            prog.write_text("import time; open('a.py', 'a').write(f'# {time.time()}\\n')\n", encoding="utf-8")
            noop = root / "noop.py"
            noop.write_text("pass\n", encoding="utf-8")
            abort_w = root / "abort.py"
            abort_w.write_text("import sys; sys.exit(130)\n", encoding="utf-8")
            fp_sub = root / "fp_sub.py"
            fp_sub.write_text("import subprocess, sys; r = subprocess.run(['git', 'push', '--force-if-includes', 'origin', 'main']); sys.exit(r.returncode)\n", encoding="utf-8")

            cases = (
                ("t-cap", "cap", ["--max-iterations", "2", "--", sys.executable, str(prog)], "max_iterations_reached", False),
                ("t-st", "st", ["--max-iterations", "5", "--", sys.executable, str(noop)], "blocked: stalled", False),
                ("t-rep", "rep", ["--max-iterations", "5", "--check", "python3 -c \"import sys; print('boom'); sys.exit(1)\"", "--", sys.executable, str(prog)], "blocked: repeated_failure", True),
                ("t-ab", "ab", ["--", sys.executable, str(abort_w)], "user_aborted", False),
                ("t-fp", "fp", ["--", "git", "push", "--force", "origin", "main"], "operation_boundary", False),
                ("t-fp", "fp2", ["--", sys.executable, str(fp_sub)], "operation_boundary", False),
            )
            for task, goal, loop_args, expected_needle, use_dispatch in cases:
                with self.subTest(task=task, goal=goal):
                    if goal != "fp2":
                        self.assertEqual(0, self._run_tool("checkpoint", task, "--item", "I1", "--files", "a.py", "--goal", goal, "--check", "python3 -c 'pass'", "--workdir", str(repo), cwd=repo, env=env).returncode)
                    if use_dispatch:
                        res = subprocess.run([sys.executable, str(DISPATCH), "--loop", task, "--workdir", str(repo), *loop_args], cwd=repo, env=env, capture_output=True, text=True, check=False)
                    else:
                        res = self._run_tool("loop", task, "--workdir", str(repo), *loop_args, cwd=repo, env=env)
                    self.assertNotEqual(0, res.returncode)
                    self.assertIn(expected_needle, res.stdout + res.stderr)

    def test_req5_progress_detects_equal_line_edit_and_split_resets_fail_hash(self) -> None:
        with _TD() as td:
            root = Path(td)
            repo = self._init_repo(root)
            (repo / "a.py").write_text("x = 10\n", encoding="utf-8")
            sig1 = CG.progress_fingerprint(repo, 1)
            (repo / "a.py").write_text("x = 20\n", encoding="utf-8")
            sig2 = CG.progress_fingerprint(repo, 1)
            self.assertNotEqual(sig1, sig2)

            env = self._env(root)
            self.assertEqual(0, self._run_tool("checkpoint", "t-sp", "--item", "I1", "--files", "a.py", "--goal", "parent", "--check", "false", "--workdir", str(repo), cwd=repo, env=env).returncode)
            for _ in range(3):
                self._run_tool("checkpoint", "t-sp", "--item", "I1", "--check-rc", "1", "--check-tail", "same err", "--workdir", str(repo), cwd=repo, env=env)
            # Mark I1 blocked and split to fresh child I1.1 -> continuation must resume on I1.1.
            self._run_tool("checkpoint", "t-sp", "--item", "I1", "--status", "blocked: split", "--workdir", str(repo), cwd=repo, env=env)
            self._run_tool("checkpoint", "t-sp", "--item", "I1.1", "--split", "I1", "--files", "a.py", "--goal", "child", "--check", "python3 -c 'pass'", "--workdir", str(repo), cwd=repo, env=env)
            prev = os.environ.get("CHAOS_ENGINE_TASKS_DIR")
            os.environ["CHAOS_ENGINE_TASKS_DIR"] = env["CHAOS_ENGINE_TASKS_DIR"]
            try:
                dec = CG.evaluate_task_stop(LEDGER, repo, task_name="t-sp", record_progress=False)
                self.assertTrue(dec["continue_loop"], dec)
            finally:
                if prev is None:
                    os.environ.pop("CHAOS_ENGINE_TASKS_DIR", None)
                else:
                    os.environ["CHAOS_ENGINE_TASKS_DIR"] = prev

    def test_agensh_976_echo_heartbeat_skill_guard_and_render_snapshot(self) -> None:
        lr = _load("ce_test_lr", runtime_root(ROOT) / "loop_runner.py")
        vs = _load("ce_test_vs", ROOT / "scripts" / "ci" / "validate_skills.py")
        rs = _load("ce_test_rs", ROOT / "scripts" / "ci" / "render_snapshot.py")

        self.assertIn("--replay-user-messages", lr.build_claude_echo_args(["claude", "-p", "hi"]))
        self.assertIn("--replay-user-messages", lr.build_claude_echo_args([r"C:\bin\claude.cmd", "-p", "hi"]))
        self.assertIn("--replay-user-messages", lr.build_claude_echo_args([r"C:\bin\CLAUDE.BAT", "--print=x"]))
        self.assertIn("--replay-user-messages", lr.build_claude_echo_args(["C:claude.cmd", "-p", "hi"]))
        self.assertNotIn("--replay-user-messages", lr.build_claude_echo_args(["claude", "--", "-p"]))
        self.assertNotIn("--replay-user-messages", lr.build_claude_echo_args(["codex", "-p", "hi"]))
        self.assertTrue(lr.is_echoed_user_prompt('{"type":"user","message":{"content":"go"}}', "go"))
        self.assertFalse(lr.is_echoed_user_prompt('{"type":"user","message":{"content":""}}', ""))

        with _TD() as td:
            root = Path(td)
            hb = lr.ActivityHeartbeat(root / "activity", min_interval_sec=5.0)
            self.assertTrue(hb.touch())
            self.assertFalse(hb.touch())
            self.assertTrue(hb.touch(force=True))
            rc_hb, out_hb, _ = lr._run_with_heartbeat(
                [sys.executable, "-c", "print('مرحبا')"],
                cwd=str(root),
                env=os.environ.copy(),
                prompt="X" * 80000,
                timeout=10,
                heartbeat=hb,
            )
            self.assertEqual(0, rc_hb)
            self.assertIn("مرحبا", out_hb)
            echoed: list[str] = []
            rc_e, out_e, _ = lr._run_with_heartbeat(
                [sys.executable, "-c", "import json; print(json.dumps({'type':'user','message':{'content':'go'}})); print('ok')"],
                cwd=str(root), env=os.environ.copy(), prompt="go", timeout=10, heartbeat=None, echoed_out=echoed,
            )
            self.assertEqual((0, 1, "ok\n"), (rc_e, len(echoed), out_e))
            pid_file = root / "gc.pid"
            child_code = (
                "import subprocess, sys, threading; from pathlib import Path; "
                "p = subprocess.Popen([sys.executable, '-c', 'import threading; threading.Event().wait(30)']); "
                f"Path({str(pid_file)!r}).write_text(str(p.pid)); threading.Event().wait(30)"
            )
            with self.assertRaises(subprocess.TimeoutExpired):
                lr._run_with_heartbeat([sys.executable, "-c", child_code], cwd=str(root), env=os.environ.copy(), prompt="", timeout=1.0, heartbeat=None)
            if os.name == "posix":
                # assert-justified: polling pid_file + ProcessLookupError/zombie Z avoids unreaped-grandchild CI race
                import time as _t
                pid_deadline = _t.monotonic() + 2.0
                pid_text = ""
                while _t.monotonic() < pid_deadline:
                    if pid_file.is_file():
                        pid_text = pid_file.read_text(encoding="utf-8").strip()
                        if pid_text.isdigit():
                            break
                    _t.sleep(0.05)  # allow-sleep: wait briefly for grandchild PID file write before reap check
                self.assertTrue(pid_text.isdigit(), f"child script never wrote numeric grandchild PID file: {pid_text!r}")
                gc_pid = int(pid_text)
                dead = False
                deadline = _t.monotonic() + 3.0
                while _t.monotonic() < deadline:
                    try:
                        os.kill(gc_pid, 0)
                        stat_p = Path(f"/proc/{gc_pid}/stat")
                        if stat_p.is_file() and stat_p.read_text(encoding="utf-8", errors="ignore").split(") ", 1)[-1].startswith("Z"):
                            dead = True
                            break
                    except (ProcessLookupError, FileNotFoundError):
                        dead = True
                        break
                    _t.sleep(0.05)  # allow-sleep: poll kernel reap of killed grandchild PID
                self.assertTrue(dead, f"grandchild {gc_pid} still alive after process-group kill")

            # skill_guard: plain, quoted, block scalar |, inline allowed, addons/docs ignored, symlink cycle terminates safely.
            for slug, val in (("plain-f", "fork"), ("q-f", '"fork"'), ("blk-f", "|\n  fork\n"), ("inline-ok", "inline")):
                d = root / "skills" / slug
                d.mkdir(parents=True)
                (d / "SKILL.md").write_text(f"---\nname: {slug}\ndescription: ok\ncontext: {val}\n---\n", encoding="utf-8")
            (root / "addons" / "ad1" / "docs").mkdir(parents=True)
            (root / "addons" / "ad1" / "docs" / "SKILL.md").write_text("---\nname: doc\ndescription: ok\ncontext: fork\n---\n", encoding="utf-8")
            if hasattr(os, "symlink") and os.name == "posix":
                (root / "skills" / "loop-link").symlink_to(root / "skills", target_is_directory=True)
                (root / "vendor" / "v1").mkdir(parents=True)
                (root / "vendor" / "v1" / "skills").symlink_to(root / "skills", target_is_directory=True)
            errs = "\n".join(vs.check_no_fork_context_skills(root, single_agent=True))
            for bad in ("plain-f", "q-f", "blk-f"):
                self.assertIn(bad, errs)
            self.assertNotIn("inline-ok", errs)
            self.assertNotIn("addons/ad1/docs", errs)
            if hasattr(os, "symlink") and os.name == "posix":
                self.assertIn("symlinked skill root refused", errs)

            # render_snapshot: 0 identical, 3 diff + warning summary, 1 bad/flag ref.
            repo = self._init_repo(root)
            (repo / "harness" / "skills" / "demo").mkdir(parents=True)
            (repo / "harness" / "skills" / "demo" / "SKILL.md").write_text("---\nname: demo\ndescription: v1\n---\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "v1"], check=True)
            rc_same, _ = rs.compare_with_base(repo, "HEAD")
            self.assertEqual(0, rc_same)
            (repo / "harness" / "skills" / "demo" / "SKILL.md").write_text("---\nname: demo\ndescription: v2\n---\n", encoding="utf-8")
            rc_diff, diff_txt = rs.compare_with_base(repo, "HEAD")
            self.assertEqual(3, rc_diff)
            self.assertIn('-      "description": "v1"', diff_txt)
            self.assertIn('+      "description": "v2"', diff_txt)
            summary = root / "summary.md"
            prev_sum = os.environ.get("GITHUB_STEP_SUMMARY")
            os.environ["GITHUB_STEP_SUMMARY"] = str(summary)
            try:
                self.assertEqual(3, rs.main(["--root", str(repo), "--base", "HEAD"]))
            finally:
                if prev_sum is None:
                    os.environ.pop("GITHUB_STEP_SUMMARY", None)
                else:
                    os.environ["GITHUB_STEP_SUMMARY"] = prev_sum
            self.assertIn("render_snapshot drift warning", summary.read_text(encoding="utf-8"))
            self.assertEqual(1, rs.compare_with_base(repo, "no-such-ref-xyz")[0])
            self.assertEqual(1, rs.compare_with_base(repo, "-f")[0])


if __name__ == "__main__":
    unittest.main()
