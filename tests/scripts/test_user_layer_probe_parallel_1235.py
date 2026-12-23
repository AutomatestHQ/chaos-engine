"""Tests for #1235: parallel user-layer hook probes, --fast doctor check, and stale plan watch retirement."""
from __future__ import annotations

import argparse
import importlib.util
import io
import json
import os
import subprocess
import sys
import threading
import time
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.runtime import user_layer  # noqa: E402
from harness.runtime.repo_layout import installer_entry  # noqa: E402


def _load_install():
    name = "ce_install_1235_test"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, installer_entry(ROOT, "install.py"))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


INSTALL = _load_install()


def _make_payload(root: Path, commit: str = "a" * 40) -> tuple[Path, Path]:
    payload = root / "payload" / commit
    (payload / "hooks").mkdir(parents=True, exist_ok=True)
    launch = payload / "hooks" / "launch.py"
    launch.write_text("# stub launcher\n", encoding="utf-8")
    (payload / "hooks" / "guard.py").write_text("# stub guard\n", encoding="utf-8")
    (payload / "tool.py").write_text("# stub tool\n", encoding="utf-8")
    (payload / "install.py").write_text("# stub install\n", encoding="utf-8")
    return payload, launch


def _ok_proc(stdin_text: str) -> subprocess.CompletedProcess[str]:
    doc = json.loads(stdin_text)
    cmd = str((doc.get("tool_input") or {}).get("command") or "")
    if "rm -rf" in cmd:
        return subprocess.CompletedProcess([], 0, stdout='{"decision":"deny"}\n', stderr="")
    return subprocess.CompletedProcess([], 0, stdout='{"decision":"allow"}\n', stderr="")


class ProbeUserHooksParallelTests(unittest.TestCase):
    def test_parallel_hosts_isolated_state_order_and_progress(self) -> None:
        import tempfile

        hosts = ("claude", "codex", "gemini", "copilot", "opencode", "antigravity")
        with tempfile.TemporaryDirectory() as td:
            payload, launch = _make_payload(Path(td))
            lock = threading.Lock()
            barrier = threading.Barrier(len(hosts), timeout=2.0)
            active = 0
            peak = 0
            seen_states: list[str] = []
            progress: list[str] = []

            def fake_run(argv, *, cwd, env, input, text, capture_output, check, timeout):
                nonlocal active, peak
                shape = Path(env["CHAOS_ENGINE_STATE_DIR"]).name
                with lock:
                    active += 1
                    peak = max(peak, active)
                    seen_states.append(env["CHAOS_ENGINE_STATE_DIR"])
                try:
                    # Wait for all hosts to reach the first probe concurrently (proves true parallelism).
                    if shape == "a_echo_with_id":
                        barrier.wait()
                    return _ok_proc(input)
                finally:
                    with lock:
                        active -= 1

            with mock.patch("subprocess.run", side_effect=fake_run):
                out = user_layer.probe_user_hooks(
                    hosts,
                    payload_root=payload,
                    launch=launch,
                    commit="a" * 40,
                    max_workers=6,
                    progress_cb=progress.append,
                )

            self.assertTrue(out["passed"], out)
            self.assertEqual(tuple(out["hosts"].keys()), hosts)
            self.assertEqual(out["commit"], "a" * 40)
            self.assertEqual(int(out["workers"]), 6)
            self.assertEqual(peak, len(hosts), f"expected all {len(hosts)} hosts running concurrently, peak={peak}")
            self.assertEqual(len(seen_states), 24)
            self.assertEqual(len(set(seen_states)), 24, "every (host, shape) probe must have isolated state dir")
            for host in hosts:
                row = out["hosts"][host]
                self.assertTrue(row["passed"])
                self.assertIn("durationMs", row)
                self.assertEqual(set(row["shapes"].keys()), {"a_echo_with_id", "b_echo_no_id", "c_doctor_no_id", "d_delete_guard"})
            self.assertTrue(any(f"probing hooks: {h} ok" in m for h in hosts for m in progress))

    def test_deterministic_failed_host_order_under_race(self) -> None:
        import tempfile

        hosts = ("claude", "codex", "gemini", "copilot")
        with tempfile.TemporaryDirectory() as td:
            payload, launch = _make_payload(Path(td))
            copilot_failed = threading.Event()
            codex_entered = threading.Event()

            def fake_run(argv, *, cwd, env, input, text, capture_output, check, timeout):
                host = argv[2]
                if host == "copilot":
                    codex_entered.wait(timeout=2.0)
                    copilot_failed.set()
                    return subprocess.CompletedProcess([], 2, stdout="", stderr="fast fail copilot")
                if host == "codex":
                    codex_entered.set()
                    # Finish failing strictly after copilot fails; codex must still win deterministic order.
                    copilot_failed.wait(timeout=2.0)
                    return subprocess.CompletedProcess([], 2, stdout="", stderr="slower fail codex")
                return _ok_proc(input)

            with mock.patch("subprocess.run", side_effect=fake_run):
                out = user_layer.probe_user_hooks(
                    hosts,
                    payload_root=payload,
                    launch=launch,
                    commit="a" * 40,
                    max_workers=4,
                )
            self.assertFalse(out["passed"])
            self.assertEqual(out["failedHost"], "codex")
            self.assertEqual(out["failedShape"], "a_echo_with_id")

    def test_timeout_returns_without_hanging_and_handles_case_timeout(self) -> None:
        import tempfile

        hosts = ("claude", "codex", "gemini")
        with tempfile.TemporaryDirectory() as td:
            payload, launch = _make_payload(Path(td))

            def fake_case_timeout(argv, *, cwd, env, input, text, capture_output, check, timeout):
                raise subprocess.TimeoutExpired(argv, timeout)

            with mock.patch("subprocess.run", side_effect=fake_case_timeout):
                out = user_layer.probe_user_hooks(
                    hosts,
                    payload_root=payload,
                    launch=launch,
                    commit="a" * 40,
                    max_workers=3,
                    case_timeout=0.5,
                )
            self.assertFalse(out["passed"])
            self.assertEqual(out["failedHost"], "claude")
            self.assertEqual(out["failedShape"], "a_echo_with_id")

            release = threading.Event()

            def fake_slow(argv, *, cwd, env, input, text, capture_output, check, timeout):
                release.wait(timeout=2.0)
                return _ok_proc(input)

            try:
                with mock.patch("subprocess.run", side_effect=fake_slow):
                    t0 = time.monotonic()
                    out_to = user_layer.probe_user_hooks(
                        hosts,
                        payload_root=payload,
                        launch=launch,
                        commit="a" * 40,
                        max_workers=3,
                        timeout=0.15,
                    )
                    elapsed = time.monotonic() - t0
                self.assertFalse(out_to["passed"])
                self.assertTrue(out_to.get("timedOut"))
                self.assertEqual(out_to["failedShape"], "timeout")
                self.assertLess(elapsed, 0.8, f"timed-out probe hung for {elapsed:.2f}s")
            finally:
                release.set()


class DoctorFastReceiptTests(unittest.TestCase):
    def _setup_user_install(self, root: Path) -> tuple[dict[str, str], Path, Path, Path, str]:
        commit = "b" * 40
        home = root / "home"
        data = root / "data"
        state = root / "state"
        proj = root / "proj"
        for d in (home, data, state, proj):
            d.mkdir(parents=True, exist_ok=True)
        env = {
            "CHAOS_ENGINE_USER_HOME": str(home),
            "CHAOS_ENGINE_USER_DIR": str(data),
            "CHAOS_ENGINE_STATE_DIR": str(state),
        }
        with mock.patch.dict(os.environ, env, clear=False):
            user_layer.install_user_layer(
                home=home,
                project=proj,
                source=ROOT,
                commit=commit,
                hosts=("claude", "codex"),
                hooks=True,
                user_hooks=("claude", "codex"),
            )
        return env, data, state, proj, commit

    def test_doctor_fast_passes_without_reprobing_and_fails_closed_on_drift(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            env, data, _state, proj, commit = self._setup_user_install(Path(td))
            receipt_path = data / "user-receipt.json"
            orig_receipt = receipt_path.read_text(encoding="utf-8")

            with mock.patch.dict(os.environ, env, clear=False):
                with mock.patch.object(user_layer, "probe_user_hooks", side_effect=AssertionError("fast must not probe")):
                    t0 = time.monotonic()
                    doc = user_layer.doctor_user_scope(proj, probe_hooks=True, fast=True)
                    elapsed = time.monotonic() - t0
                self.assertLess(elapsed, 2.0)
                self.assertEqual(doc["components"]["hooks"]["status"], "healthy")
                self.assertEqual(doc["components"]["hooks"]["mode"], "fast")
                self.assertEqual(doc["components"]["identity:claude"]["identityState"], "probe-verified")

                # Failed hooksProbe fails closed
                bad = json.loads(orig_receipt)
                bad["hooksProbe"]["passed"] = False
                receipt_path.write_text(json.dumps(bad), encoding="utf-8")
                self.assertEqual(user_layer.doctor_user_scope(proj, fast=True)["components"]["hooks"]["status"], "recovery-required")

                # Missing host in hooksProbe.hosts fails closed
                bad = json.loads(orig_receipt)
                bad["hooksProbe"]["hosts"].pop("codex", None)
                receipt_path.write_text(json.dumps(bad), encoding="utf-8")
                self.assertEqual(user_layer.doctor_user_scope(proj, fast=True)["components"]["hooks"]["status"], "recovery-required")

                # Commit mismatch fails closed
                bad = json.loads(orig_receipt)
                bad["hooksProbe"]["commit"] = "c" * 40
                receipt_path.write_text(json.dumps(bad), encoding="utf-8")
                self.assertEqual(user_layer.doctor_user_scope(proj, fast=True)["components"]["hooks"]["status"], "recovery-required")

                # Invalid probedAt fails closed
                bad = json.loads(orig_receipt)
                bad["hooksProbe"]["probedAt"] = 0
                receipt_path.write_text(json.dumps(bad), encoding="utf-8")
                self.assertEqual(user_layer.doctor_user_scope(proj, fast=True)["components"]["hooks"]["status"], "recovery-required")

                # Unsafe hash path fails closed
                bad = json.loads(orig_receipt)
                bad["hashes"]["../escape.py"] = "0" * 64
                receipt_path.write_text(json.dumps(bad), encoding="utf-8")
                self.assertEqual(user_layer.doctor_user_scope(proj, fast=True)["components"]["hooks"]["status"], "recovery-required")

                # Tampered launcher file fails closed
                receipt_path.write_text(orig_receipt, encoding="utf-8")
                launch = data / "current" / "launch.py"
                launch.write_text(launch.read_text(encoding="utf-8") + "\n# tampered\n", encoding="utf-8")
                doc_tampered = user_layer.doctor_user_scope(proj, fast=True)
                self.assertEqual(doc_tampered["components"]["hooks"]["status"], "recovery-required")
                self.assertIn("hash mismatch", doc_tampered["components"]["hooks"]["detail"])

                # Confirm payload commit path used
                self.assertTrue((data / "payload" / commit / "hooks" / "launch.py").is_file())

    def test_doctor_cli_parser_accepts_fast_and_forwards(self) -> None:
        parser = INSTALL.parser()
        args = parser.parse_args(["doctor", "--scope", "user", "--fast", "--json"])
        self.assertTrue(args.fast)
        with mock.patch("runtime.user_layer.doctor_user_scope", return_value={"status": "healthy", "scope": "user", "components": {}}) as doc_mock:
            INSTALL._command_result(args, [])
        doc_mock.assert_called_once()
        self.assertIs(doc_mock.call_args.kwargs.get("fast"), True)


class StalePlanWatchRetirementTests(unittest.TestCase):
    def test_extract_stale_payload_commit_cross_os(self) -> None:
        old = "5a82ec5011abffc129a05c16a3360489bd11f725"
        new = "16a0a2fa94716d43a6ae6b0f5459efde091620f3"
        self.assertEqual(
            INSTALL._extract_stale_payload_commit(
                f"python3 /home/u/.local/share/chaos-engine/payload/{old}/tool.py plan watch --latest",
                new,
                "/home/u/.local/share/chaos-engine/payload",
            ),
            old,
        )
        win_cmd = f'py.exe "C:\\Users\\Jane Doe\\AppData\\Local\\chaos-engine\\payload\\{old}\\tool.py" plan watch --latest'
        with mock.patch.object(INSTALL.os, "name", "nt"):
            self.assertEqual(
                INSTALL._extract_stale_payload_commit(
                    win_cmd,
                    new,
                    r"C:\Users\Jane Doe\AppData\Local\chaos-engine\payload",
                ),
                old,
            )
        # Same commit (full or short SHA) is never stale
        self.assertIsNone(
            INSTALL._extract_stale_payload_commit(
                f"python3 /home/u/.local/share/chaos-engine/payload/{new}/tool.py plan watch --latest",
                new[:12],
                "/home/u/.local/share/chaos-engine/payload",
            )
        )
        # Different payload root is ignored (prevents cross-install/test kills)
        self.assertIsNone(
            INSTALL._extract_stale_payload_commit(
                f"python3 /other/chaos-engine/payload/{old}/tool.py plan watch --latest",
                new,
                "/home/u/.local/share/chaos-engine/payload",
            )
        )
        # Non-plan-watch command is ignored
        self.assertIsNone(
            INSTALL._extract_stale_payload_commit(
                f"python3 /home/u/.local/share/chaos-engine/payload/{old}/tool.py doctor",
                new,
                "/home/u/.local/share/chaos-engine/payload",
            )
        )

    def test_retire_stale_plan_watchers_and_upgrade_wiring(self) -> None:
        import tempfile
        from runtime import plan_pane, proc_utils

        old = "5a82ec5011abffc129a05c16a3360489bd11f725"
        new = "16a0a2fa94716d43a6ae6b0f5459efde091620f3"
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            proj = root / "proj"
            data = root / "data"
            state = root / "state"
            panes = proj / ".chaos-engine-state" / "plan-panes"
            panes.mkdir(parents=True, exist_ok=True)
            data.mkdir(parents=True, exist_ok=True)
            state.mkdir(parents=True, exist_ok=True)
            expected_root = str(data.resolve() / "payload")

            stale_same_tab = panes / "tab1.json"
            stale_same_tab.write_text(json.dumps({"pid": 11111, "key": "tmux:%1", "project": str(proj), "proc_start": "tok1"}), encoding="utf-8")
            stale_other_tab = panes / "tab2.json"
            stale_other_tab.write_text(json.dumps({"pid": 22222, "key": "tmux:%2", "project": str(proj)}), encoding="utf-8")
            current_pid = panes / "tab3.json"
            current_pid.write_text(json.dumps({"pid": 33333, "key": "tmux:%3", "project": str(proj)}), encoding="utf-8")
            recycled_pid = panes / "tab4.json"
            recycled_pid.write_text(json.dumps({"pid": 44444, "key": "tmux:%4", "project": str(proj), "proc_start": "oldtok"}), encoding="utf-8")
            stubborn_pid = panes / "tab5.json"
            stubborn_pid.write_text(json.dumps({"pid": 55555, "key": "tmux:%5", "project": str(proj)}), encoding="utf-8")

            terminated: list[tuple[int, bool]] = []
            reopened: list[Path] = []
            dead: set[int] = set()

            def fake_alive(pid):
                return pid in {11111, 22222, 33333, 44444, 55555} and pid not in dead

            def fake_cmd(pid):
                commit = new if pid == 33333 else old
                return f"python3 {expected_root}/{commit}/tool.py plan watch --latest"

            def fake_term(pid, *, tree=True, timeout=2.0):
                terminated.append((pid, tree))
                if pid != 55555:
                    dead.add(pid)
                return pid != 55555

            def fake_tok(pid):
                return "newtok" if pid == 44444 else "tok1"

            def fake_reopen(path, *, restart=False):
                reopened.append(Path(path))
                return "launched"

            with (
                mock.patch.dict(os.environ, {"CHAOS_ENGINE_STATE_DIR": str(state)}, clear=False),
                mock.patch.object(proc_utils, "is_protected_pid", return_value=False),
                mock.patch.object(proc_utils, "pid_alive", side_effect=fake_alive),
                mock.patch.object(proc_utils, "process_cmdline", side_effect=fake_cmd),
                mock.patch.object(proc_utils, "terminate_process", side_effect=fake_term),
                mock.patch.object(proc_utils, "pid_start_token", side_effect=fake_tok),
                mock.patch.object(plan_pane, "resolve_terminal_key", return_value="tmux:%1"),
                mock.patch.object(plan_pane, "reopen_watch_pane", side_effect=fake_reopen),
            ):
                res = INSTALL._retire_stale_plan_watchers(proj, new, data_root=data, user_scope=True)

            self.assertEqual([r["pid"] for r in res["retired"]], [11111, 22222])
            self.assertEqual([r["pid"] for r in res["restarted"]], [11111])
            self.assertEqual([r["pid"] for r in res["remaining"]], [55555])
            self.assertEqual(terminated, [(11111, False), (22222, False), (55555, False)])
            self.assertEqual(reopened, [proj])
            self.assertFalse(stale_same_tab.exists())
            self.assertFalse(stale_other_tab.exists())
            self.assertTrue(current_pid.exists())
            self.assertTrue(recycled_pid.exists())
            self.assertTrue(stubborn_pid.exists())

            # _run_guided_upgrade dry-run skips retirement; real user-scope upgrade calls it
            args = argparse.Namespace(project=proj, _user_scope=True, commit=new)
            with (
                mock.patch.object(INSTALL, "_apply_install_config"),
                mock.patch.object(INSTALL, "_instruction_replace", return_value=None),
                mock.patch.object(INSTALL, "_install_user_scope", return_value={"status": "dry-run", "commit": new}),
                mock.patch.object(INSTALL, "_retire_stale_plan_watchers") as ret_mock,
            ):
                dry_out = INSTALL._run_guided_upgrade(args)
            self.assertEqual(dry_out["userLayer"], "dry-run")
            ret_mock.assert_not_called()

            fake_stale = {"retired": [{"pid": 11111, "commit": old}], "restarted": [], "remaining": [{"pid": 55555, "commit": old}]}
            with (
                mock.patch.object(INSTALL, "_apply_install_config"),
                mock.patch.object(INSTALL, "_instruction_replace", return_value=None),
                mock.patch.object(INSTALL, "_install_user_scope", return_value={"status": "installed", "commit": new}),
                mock.patch.object(INSTALL, "_retire_stale_plan_watchers", return_value=fake_stale) as ret_mock,
            ):
                upg_out = INSTALL._run_guided_upgrade(args)
            ret_mock.assert_called_once()
            self.assertEqual(upg_out["stalePlanWatchers"], fake_stale)

            # CLI upgrade prints stderr warning for retired/remaining watchers
            stderr = io.StringIO()
            cli_args = INSTALL.parser().parse_args(["upgrade", "--project", str(proj)])
            with (
                redirect_stderr(stderr),
                mock.patch.object(INSTALL, "_run_guided_upgrade", return_value={"status": "installed", "stalePlanWatchers": fake_stale}),
            ):
                INSTALL._command_result(cli_args, [])
            err = stderr.getvalue()
            self.assertIn("retired stale plan watch PID(s) 11111", err)
            self.assertIn("still running: 55555", err)


if __name__ == "__main__":
    unittest.main()
