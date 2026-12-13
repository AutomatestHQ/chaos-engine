"""Lane C tests: fast_path security, dedupe correctness/perf, daemon caching, launch parity, lifecycle/guard/kernel."""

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
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / "harness"
HOOKS = HARNESS / "hooks"
RUNTIME = HARNESS / "runtime"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


class TestFastPathLaneC(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.fp = _load("ce_lane_c_fast_path", HOOKS / "fast_path.py")

    def test_symlink_escape_and_secret_target_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as outer, tempfile.TemporaryDirectory() as repo_s:
            repo = Path(repo_s)
            outside = Path(outer) / "outside.txt"
            outside.write_text("secret outside\n", encoding="utf-8")
            escape_link = repo / "safe.txt"
            escape_link.symlink_to(outside)

            secret = repo / ".env"
            secret.write_text("TOKEN=abc\n", encoding="utf-8")
            secret_link = repo / "readme_alias.txt"
            secret_link.symlink_to(secret)

            normal = repo / "notes.txt"
            normal.write_text("hello\n", encoding="utf-8")
            normal_link = repo / "notes_alias.txt"
            normal_link.symlink_to(normal)

            self.assertFalse(
                self.fp.safe_read(
                    {"hook_event_name": "PreToolUse", "tool_name": "Read", "tool_input": {"file_path": "safe.txt"}},
                    cwd=repo,
                )
            )
            self.assertFalse(
                self.fp.safe_read(
                    {"hook_event_name": "PreToolUse", "tool_name": "Read", "tool_input": {"file_path": "readme_alias.txt"}},
                    cwd=repo,
                )
            )
            self.assertTrue(
                self.fp.safe_read(
                    {"hook_event_name": "PreToolUse", "tool_name": "Read", "tool_input": {"file_path": "notes_alias.txt"}},
                    cwd=repo,
                )
            )

    def test_in_repo_absolute_path_allowed_and_out_of_repo_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as outer, tempfile.TemporaryDirectory() as repo_s:
            repo = Path(repo_s)
            inside = repo / "src" / "app.py"
            inside.parent.mkdir()
            inside.write_text("x = 1\n", encoding="utf-8")
            outside = Path(outer) / "other.py"
            outside.write_text("y = 2\n", encoding="utf-8")

            self.assertTrue(
                self.fp.safe_read(
                    {"hook_event_name": "PreToolUse", "tool_name": "Read", "tool_input": {"file_path": str(inside)}},
                    cwd=repo,
                )
            )
            self.assertFalse(
                self.fp.safe_read(
                    {"hook_event_name": "PreToolUse", "tool_name": "Read", "tool_input": {"file_path": str(outside)}},
                    cwd=repo,
                )
            )

    def test_event_casefold_includes_beforetool(self) -> None:
        with tempfile.TemporaryDirectory() as repo_s:
            repo = Path(repo_s)
            (repo / "a.txt").write_text("ok\n", encoding="utf-8")
            for ev in ("PreToolUse", "pretooluse", "BeforeTool", "beforetool", "BEFORETOOL"):
                self.assertTrue(
                    self.fp.safe_read(
                        {"hook_event_name": ev, "tool_name": "Read", "tool_input": {"file_path": "a.txt"}},
                        cwd=repo,
                    ),
                    msg=f"expected True for {ev}",
                )
            self.assertFalse(
                self.fp.safe_read(
                    {"hook_event_name": "PostToolUse", "tool_name": "Read", "tool_input": {"file_path": "a.txt"}},
                    cwd=repo,
                )
            )

    def test_bounded_range_bypass_requires_positive_bounded_limit_or_end(self) -> None:
        with tempfile.TemporaryDirectory() as repo_s:
            repo = Path(repo_s)
            big = repo / "big.txt"
            big.write_bytes(b"a" * (300 * 1024))

            def check(ti: dict) -> bool:
                return self.fp.safe_read(
                    {"hook_event_name": "PreToolUse", "tool_name": "Read", "tool_input": {"file_path": "big.txt", **ti}},
                    cwd=repo,
                )

            self.assertFalse(check({}))
            self.assertFalse(check({"offset": 1}))
            self.assertFalse(check({"limit": 0}))
            self.assertFalse(check({"limit": -10}))
            self.assertFalse(check({"limit": 50000}))
            self.assertFalse(check({"start_line": 100, "end_line": 50}))
            self.assertTrue(check({"limit": 100}))
            self.assertTrue(check({"offset": 50, "limit": 200}))
            self.assertTrue(check({"start_line": 10, "end_line": 120}))


class TestDedupeLaneC(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.rd = _load("ce_lane_c_read_dedupe", HOOKS / "read_dedupe.py")
        cls.hd = _load("ce_lane_c_hook_dedupe", HOOKS / "hook_dedupe.py")

    def test_read_dedupe_open_ended_range_uses_maxsize(self) -> None:
        self.assertTrue(self.rd._overlaps({"start": 10, "end": None}, {"start": 50, "end": 100}))
        self.assertFalse(self.rd._overlaps({"start": 10, "end": None}, {"start": 1, "end": 9}))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual("", self.rd.observe(root, agent="a1", kind="read", path="f.py", turn=1, start=10, end=None))
            self.assertEqual("", self.rd.observe(root, agent="a1", kind="read", path="f.py", turn=2, start=50, end=80))
            hint = self.rd.observe(root, agent="a1", kind="read", path="f.py", turn=3, start=60, end=70)
            self.assertIn("repeat read", hint)

    def test_dedupe_writes_use_fsync_false_and_lock_hook(self) -> None:
        calls: list[dict] = []
        locked: list[Path] = []

        class FakeAtomic:
            @staticmethod
            def atomic_write_text(path, text, *, encoding="utf-8", fsync=True):
                calls.append({"path": path, "fsync": fsync})
                Path(path).parent.mkdir(parents=True, exist_ok=True)
                Path(path).write_text(text, encoding=encoding)

            @staticmethod
            def file_lock(path):
                from contextlib import contextmanager

                @contextmanager
                def _cm():
                    locked.append(Path(path))
                    yield

                return _cm()

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with mock.patch.object(self.rd, "_atomic_io", return_value=FakeAtomic):
                self.rd.observe(root, agent="a1", kind="read", path="x.py", turn=1, start=1, end=10)
            with mock.patch.object(self.hd, "_atomic_io", return_value=FakeAtomic):
                self.hd.already_emitted(
                    root,
                    host="claude",
                    event_name="PreToolUse",
                    session_id="s1",
                    tool_call_id="tc1",
                    content_digest="abc",
                )
        self.assertEqual(2, len(calls))
        self.assertTrue(all(c["fsync"] is False for c in calls))
        self.assertEqual(2, len(locked))


class TestDaemonAndPartLoaderLaneC(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.pl = _load("ce_lane_c_part_loader", HOOKS / "_part_loader.py")
        cls.hd = _load("ce_lane_c_hook_daemon", HOOKS / "hook_daemon.py")

    def test_part_loader_defaults_to_cached_with_mtime_invalidation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            mod_file = Path(tmp) / "sample_mod.py"
            mod_name = "ce_lane_c_mtime_default_test"
            try:
                mod_file.write_text("X = 1\n", encoding="utf-8")
                m1 = self.pl.load_module(mod_name, mod_file)
                m2 = self.pl.load_module(mod_name, mod_file)
                self.assertIs(m1, m2)
                self.assertEqual(1, m1.X)

                mod_file.write_text("X = 22\n", encoding="utf-8")
                st = mod_file.stat()
                os.utime(mod_file, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000))
                m3 = self.pl.load_module(mod_name, mod_file)
                self.assertIsNot(m1, m3)
                self.assertEqual(22, m3.X)
            finally:
                sys.modules.pop(mod_name, None)

    def test_daemon_caches_modules_and_survives_deleted_cwd(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            hooks_dir = root / "hooks"
            hooks_dir.mkdir()
            (hooks_dir / "guard.py").write_text(
                'import json, sys\n'
                'def main():\n'
                '    ev = json.loads(sys.stdin.read() or "{}")\n'
                '    print(json.dumps({"ok": True, "tool": ev.get("tool_name")}))\n'
                '    return 0\n',
                encoding="utf-8",
            )
            shutil.copy2(HOOKS / "fast_path.py", hooks_dir / "fast_path.py")

            disp = self.hd._GuardDispatcher(hooks_dir)
            payload = json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "echo hi"}})
            code1, out1, err1 = disp.run(payload, cwd=str(root))
            self.assertEqual(0, code1, err1)
            self.assertTrue(json.loads(out1)["ok"])
            first_guard = disp._guard_mod
            first_fast = disp._fast_mod
            self.assertIsNotNone(first_guard)
            self.assertIsNotNone(first_fast)

            code2, out2, _ = disp.run(payload, cwd=str(root))
            self.assertEqual(0, code2)
            self.assertIs(first_guard, disp._guard_mod)
            self.assertIs(first_fast, disp._fast_mod)

            # Mutate mtime -> reloads cached modules
            st = (hooks_dir / "guard.py").stat()
            os.utime(hooks_dir / "guard.py", ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000))
            disp.run(payload, cwd=str(root))
            self.assertIsNot(first_guard, disp._guard_mod)

            # Deleted worktree getcwd() raises FileNotFoundError -> handled cleanly
            saved_cwd = os.getcwd()
            try:
                with mock.patch("os.getcwd", side_effect=FileNotFoundError("deleted worktree")):
                    code3, out3, err3 = disp.run(payload, cwd=str(root))
            finally:
                os.chdir(saved_cwd)
            self.assertEqual(0, code3, err3)
            self.assertTrue(json.loads(out3)["ok"])


class TestLaunchParityLaneC(unittest.TestCase):
    def test_launch_py_bounded_depth2_glob_no_rglob(self) -> None:
        src = (HOOKS / "launch.py").read_text(encoding="utf-8")
        self.assertNotIn("rglob(", src)
        lp = _load("ce_lane_c_launch_py", HOOKS / "launch.py")
        with tempfile.TemporaryDirectory() as tmp:
            py_root = Path(tmp) / "uvpy"
            d1 = py_root / "cpython-3.14" / "bin"
            d1.mkdir(parents=True)
            f_depth2 = d1 / "python3"
            f_depth2.write_text("#!/bin/sh\n", encoding="utf-8")
            d3 = py_root / "a" / "b" / "c"
            d3.mkdir(parents=True)
            f_depth3 = d3 / "python3"
            f_depth3.write_text("#!/bin/sh\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {"UV_PYTHON_INSTALL_DIR": str(py_root)}, clear=False):
                cands = lp._candidate_pythons(Path(tmp))
            self.assertIn(str(f_depth2), cands)
            self.assertNotIn(str(f_depth3), cands)

    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_launch_js_kill_switch_opencode_dir_and_agy_deny(self) -> None:
        launch_js = HOOKS / "launch.js"
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "ws"
            ws.mkdir()
            user_dir = Path(tmp) / "user-data"
            user_dir.mkdir()
            base_env = {
                **os.environ,
                "CHAOS_ENGINE_USER_DIR": str(user_dir),
                "CHAOS_ENGINE_USER_HOME": str(tmp),
            }

            # 1. CE_HOOKS_DISABLED=1 exits 0 without running guard
            res = subprocess.run(
                ["node", str(launch_js), "claude", "PreToolUse"],
                input=json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash"}),
                capture_output=True,
                text=True,
                cwd=ws,
                env={**base_env, "CE_HOOKS_DISABLED": "1"},
                check=False,
            )
            self.assertEqual(0, res.returncode, res.stderr)

            # 2. hooks.disabled sentinel exits 0
            sentinel = user_dir / "hooks.disabled"
            sentinel.write_text("1\n", encoding="utf-8")
            res2 = subprocess.run(
                ["node", str(launch_js), "claude", "PreToolUse"],
                input=json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash"}),
                capture_output=True,
                text=True,
                cwd=ws,
                env=base_env,
                check=False,
            )
            self.assertEqual(0, res2.returncode, res2.stderr)
            sentinel.unlink()

            # 3. opencode directory ownership (.opencode/plugins) defers user layer
            (ws / ".chaos-engine" / "hooks").mkdir(parents=True)
            (ws / ".chaos-engine" / "hooks" / "launch.py").write_text("# stub\n", encoding="utf-8")
            (ws / ".opencode" / "plugins").mkdir(parents=True)
            res3 = subprocess.run(
                ["node", str(launch_js), "opencode", "PreToolUse", "--layer", "user"],
                input=json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": str(ws)}),
                capture_output=True,
                text=True,
                cwd=ws,
                env=base_env,
                check=False,
            )
            self.assertEqual(0, res3.returncode, res3.stderr)
            self.assertEqual("{}", res3.stdout.strip())

            # 4. HOST_ALIASES (agy -> antigravity) inside deny() + no TDZ ReferenceError
            empty_ws = Path(tmp) / "empty"
            empty_ws.mkdir()
            res4 = subprocess.run(
                ["node", str(launch_js), "agy", "PreToolUse"],
                input=json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash"}),
                capture_output=True,
                text=True,
                cwd=empty_ws,
                env={**base_env, "CHAOS_ENGINE_HOST": "agy"},
                check=False,
            )
            self.assertNotIn("ReferenceError", res4.stderr)
            self.assertEqual(0, res4.returncode, res4.stderr)
            doc = json.loads(res4.stdout)
            self.assertEqual("deny", doc.get("decision"))


class TestLifecycleGuardKernelLaneC(unittest.TestCase):
    def test_load_stamp_avoids_importing_tool_py(self) -> None:
        lc = _load("ce_lane_c_lifecycle", HOOKS / "lifecycle.py")
        src = (HOOKS / "lifecycle.py").read_text(encoding="utf-8")
        self.assertNotIn("_chaos_engine_tool_stamp", src)
        self.assertNotIn("Details: chaos-engine/references/token-budget-modes.md", src)
        self.assertNotIn('"chaos-engine/identity.md"', src)

        ls = _load("ce_lane_c_load_stamp", RUNTIME / "load_stamp.py")
        with tempfile.TemporaryDirectory() as tmp:
            overlay = Path(tmp) / ".chaos-engine"
            (overlay / "runtime").mkdir(parents=True)
            (overlay / "identity.md").write_text("# Identity\n", encoding="utf-8")
            written = ls.write_entry_stamp(overlay, "stop caveman")
            self.assertIsNotNone(written)
            assert written is not None
            self.assertTrue(written.is_file())
            digest, ts, opt_out = ls.read_entry_stamp(overlay)
            self.assertEqual(12, len(digest))
            self.assertGreater(ts, 0)
            self.assertEqual("stop caveman", opt_out)

    def test_ultra_lean_session_start_smaller_than_deep(self) -> None:
        lc = _load("ce_lane_c_lifecycle_budget", HOOKS / "lifecycle.py")
        with tempfile.TemporaryDirectory() as iso:
            iso_root = Path(iso)
            iso_proj = iso_root / "proj"
            iso_proj.mkdir(parents=True, exist_ok=True)
            iso_env = {
                "HOME": str(iso_root / "h"),
                "XDG_DATA_HOME": str(iso_root / "x"),
                "XDG_STATE_HOME": str(iso_root / "xs"),
                "CHAOS_ENGINE_STATE_DIR": str(iso_root / "s"),
                "CHAOS_ENGINE_PROJECT_DIR": str(iso_proj),
            }
            with mock.patch.dict(os.environ, {**iso_env, "CHAOS_ENGINE_TOKEN_BUDGET": "ultra-lean"}, clear=False):
                lean_ctx = lc.session_start_context("tok", "active", project=iso_proj)
            with mock.patch.dict(os.environ, {**iso_env, "CHAOS_ENGINE_TOKEN_BUDGET": "deep"}, clear=False):
                deep_ctx = lc.session_start_context("tok", "active", project=iso_proj)
        self.assertLess(len(lean_ctx.encode("utf-8")), len(deep_ctx.encode("utf-8")))
        self.assertIn("Speak unabridged truth", lean_ctx)
        self.assertNotIn("Lean engineer: measure thrice", lean_ctx)

    def test_guard_anti_bypass_protects_host_hook_configs_and_hoisted_regexes(self) -> None:
        guard = _load("ce_lane_c_guard", HOOKS / "guard.py")
        self.assertTrue(hasattr(guard, "_RE_NON_ALPHA"))
        self.assertTrue(hasattr(guard, "_RE_MEM_REDIR"))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for rel in (
                ".github/hooks/chaos-engine.json",
                ".opencode/plugins/chaos-engine.js",
                ".chaos-engine/hooks/guard.py",
                ".claude/settings.json",
            ):
                reason = guard._anti_bypass_target_reason(
                    "Write",
                    {"file_path": rel, "content": "{}"},
                    (),
                    root,
                )
                self.assertTrue(reason, msg=f"expected anti-bypass block for {rel}")
            shell_reason = guard._anti_bypass_target_reason(
                "Bash",
                {"command": "echo hacked > .chaos-engine/hooks/launch.js"},
                ("echo hacked > .chaos-engine/hooks/launch.js",),
                root,
            )
            self.assertTrue(shell_reason)

    def test_kernel_removes_legacy_gemini_host_route(self) -> None:
        kernel = _load("ce_lane_c_kernel", HOOKS / "kernel.py")
        gemini_cap = kernel.HOST_CAPABILITIES["gemini"]
        self.assertNotIn(".gemini/skills/chaos-engine/SKILL.md", gemini_cap.instruction_paths)
        self.assertIn(".agents/skills/chaos-engine/SKILL.md", gemini_cap.instruction_paths)


if __name__ == "__main__":
    unittest.main()


class AdversarialHooksReviewTests(unittest.TestCase):
    def test_adv_patch_antibypass_and_part_loader_invalidation(self):
        import os, tempfile, time
        from pathlib import Path
        import importlib.util as _ilu
        def _load_mod(name, path):
            spec = _ilu.spec_from_file_location(name, str(Path(path).resolve()))
            mod = _ilu.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod
        g = _load_mod("ce_adv_guard", ROOT / "harness/hooks/guard.py")
        lp = _load_mod("ce_adv_launch", ROOT / "harness/hooks/launch.py")
        pl = _load_mod("ce_adv_pl", ROOT / "harness/hooks/_part_loader.py")
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            # P0-2: apply_patch targeting .claude/settings.json is blocked
            patch = "*** Begin Patch\n*** Update File: .claude/settings.json\n@@\n-a\n+b\n*** End Patch\n"
            reason = g._anti_bypass_target_reason("apply_patch", {"patch": patch}, (), root)
            self.assertIn("Refusing", reason)
            # P1-2: relative .opencode/plugins + node mutator blocked
            reason2 = g._anti_bypass_target_reason("Bash", {"command": "node -e 1 .opencode/plugins/x.js"}, ("node -e 1 .opencode/plugins/x.js",), root)
            self.assertIn("Refusing", reason2)
            # P1-1: CE_HOOKS_DISABLED in launch.py
            prev = os.environ.get("CE_HOOKS_DISABLED")
            try:
                os.environ["CE_HOOKS_DISABLED"] = "1"
                self.assertEqual("env.CE_HOOKS_DISABLED", lp._hooks_kill_switched("claude"))
            finally:
                if prev is None: os.environ.pop("CE_HOOKS_DISABLED", None)
                else: os.environ["CE_HOOKS_DISABLED"] = prev
            # P1-4: _part_loader invalidates when sibling *_parts/*.py changes (via real load_parts)
            main_f = root / "demo.py"
            pdir = root / "demo_parts"
            pdir.mkdir()
            part_f = pdir / "00.py"
            part_f.write_text("VAL = 1\n", encoding="utf-8")
            main_f.write_text(
                f"from pathlib import Path\nimport sys\nsys.path.insert(0, {str(ROOT / 'harness')!r})\n"
                "from hooks import _part_loader\n"
                "_part_loader.load_parts(globals(), Path(__file__).with_name('demo_parts'), 'ce_adv_demo_mod')\n",
                encoding="utf-8",
            )
            m1 = pl.load_module("ce_adv_demo_mod", main_f)
            self.assertEqual(1, m1.VAL)
            part_f.write_text("VAL = 2\n", encoding="utf-8")
            st = part_f.stat()
            os.utime(part_f, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000))
            m2 = pl.load_module("ce_adv_demo_mod", main_f)
            self.assertEqual(2, m2.VAL)
