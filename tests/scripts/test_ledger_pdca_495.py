"""#495 REQ-2 & REQ-3: Decompose-First Gate, Single Ledger PDCA & Working-Tree Freshness."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
_TD = tempfile.TemporaryDirectory
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import hooks_root, tool_entry  # noqa: E402
TOOL = tool_entry(ROOT)
GUARD = hooks_root(ROOT) / "guard.py"


def _stamp_entry(root: Path, session_id: str) -> None:
    import importlib.util

    gate = getattr(_stamp_entry, "mod", None)
    if gate is None:
        spec = importlib.util.spec_from_file_location("ce_entry_stamp_495", hooks_root(ROOT) / "entry_gate.py")
        gate = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(gate)
        _stamp_entry.mod = gate
    gate.mark_entrypoint_acked(session_id, root=root)


class LedgerPDCA495Test(unittest.TestCase):
    def _env(self, root: Path, **extra: str) -> dict[str, str]:
        tasks_dir = root / "tasks"
        tasks_dir.mkdir(exist_ok=True)
        env = os.environ.copy()
        env["CHAOS_ENGINE_TASKS_DIR"] = str(tasks_dir)
        env["HOME"] = str(root / "home")
        (root / "home").mkdir(exist_ok=True)
        env.pop("CHAOS_ENGINE_CONTEXT_WINDOW", None)
        env.update(extra)
        return env

    def _run_tool(self, *args: str, cwd: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, str(TOOL), *args], cwd=cwd, env=env, capture_output=True, text=True, check=False)

    def _init_repo(self, root: Path) -> Path:
        repo = root / "repo"
        repo.mkdir()
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        subprocess.run(["git", "-C", str(repo), "config", "user.name", "Tester"], check=True)
        subprocess.run(["git", "-C", str(repo), "config", "user.email", "t@example.com"], check=True)
        (repo / "a.py").write_text("x = 1\n", encoding="utf-8")
        (repo / "b.py").write_text("y = 1\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
        subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "init"], check=True)
        return repo

    def test_req2_ac1_hook_denies_edit_until_item_exists(self) -> None:
        with _TD() as td:
            root = Path(td)
            repo = self._init_repo(root)
            (repo / ".chaos-engine").mkdir(exist_ok=True)
            (repo / ".chaos-engine" / "install.py").write_text("# marker\n", encoding="utf-8")
            state = repo / ".chaos-engine-state"
            state.mkdir(exist_ok=True)
            (state / "research-receipt.md").write_text("retrieve: used\n", encoding="utf-8")
            env = self._env(root, CHAOS_ENGINE_CONTEXT_WINDOW="60000")
            receipt = subprocess.run(
                [sys.executable, str(hooks_root(ROOT) / "delegation_gate.py"), "record", "--root", str(repo), "--rung", "direct", "--effort", "low", "--free", "not-applicable", "--why", "unit test direct fixture", ],
                cwd=repo,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(0, receipt.returncode, receipt.stdout + receipt.stderr)
            _stamp_entry(repo, "s-req2-ac1")
            payload = json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Edit", "tool_input": {"file_path": str(repo / "a.py"), "old_string": "1", "new_string": "2"}, "session_id": "s-req2-ac1", "cwd": str(repo), })
            denied = subprocess.run([sys.executable, str(GUARD)], input=payload, cwd=repo, env=env, capture_output=True, text=True, check=False)
            self.assertNotEqual(0, denied.returncode)
            combined = denied.stdout + denied.stderr
            self.assertIn("checkpoint", combined)
            self.assertIn("--item", combined)

            # Create an item, then Edit is allowed.
            created = self._run_tool("checkpoint", "t-edit", "--item", "I1", "--files", "a.py", "--goal", "edit a", "--check", "python3 -c 'pass'", "--workdir", str(repo), cwd=repo, env=env)
            self.assertEqual(0, created.returncode, created.stderr)
            allowed = subprocess.run([sys.executable, str(GUARD)], input=payload, cwd=repo, env=env, capture_output=True, text=True, check=False)
            self.assertEqual(0, allowed.returncode, allowed.stdout + allowed.stderr)

    def test_req2_ac2_check_exits_nonzero_when_diff_with_no_items(self) -> None:
        with _TD() as td:
            root = Path(td)
            repo = self._init_repo(root)
            env = self._env(root)
            (repo / "a.py").write_text("x = 2\n", encoding="utf-8")
            bad = self._run_tool("check", "t-check", "--workdir", str(repo), cwd=repo, env=env)
            self.assertNotEqual(0, bad.returncode)
            self.assertIn("no items", bad.stderr)

    def test_req2_ac3_small_window_refuses_missing_next(self) -> None:
        with _TD() as td:
            root = Path(td)
            repo = self._init_repo(root)
            spec = root / "spec.md"
            spec.write_text("# spec\n", encoding="utf-8")
            env = self._env(root, CHAOS_ENGINE_CONTEXT_WINDOW="60000")
            refused = self._run_tool("checkpoint", "t-next", "step1", "--start", "--workdir", str(repo), "--allow-volatile", "--spec", str(spec), cwd=repo, env=env)
            self.assertEqual(2, refused.returncode)
            self.assertIn("--next", refused.stderr)

    def test_req2_ac4_ac5_and_req3_ac1_to_ac4(self) -> None:
        with _TD() as td:
            root = Path(td)
            repo = self._init_repo(root)
            spec = root / "spec.md"
            spec.write_text("# spec\n", encoding="utf-8")
            env = self._env(root, CHAOS_ENGINE_CONTEXT_WINDOW="60000")

            # Small-window <=3 files limit.
            too_many = self._run_tool("checkpoint", "t-pdca", "--item", "I1", "--files", "a.py,b.py,c.py,d.py", "--goal", "g", "--check", "true", "--workdir", str(repo), cwd=repo, env=env)
            self.assertNotEqual(0, too_many.returncode)

            # Start + decompose I1.
            self.assertEqual(0, self._run_tool("checkpoint", "t-pdca", "init", "--start", "--workdir", str(repo), "--allow-volatile", "--spec", str(spec), "--next", "work on I1", cwd=repo, env=env).returncode)
            self.assertEqual(
                0,
                self._run_tool("checkpoint", "t-pdca", "--item", "I1", "--files", "a.py", "--goal", "update a", "--check", "python3 -c \"import a; assert a.x == 2\"", "--workdir", str(repo), cwd=repo, env=env).returncode,
            )

            # Forward-only: rewording without --owner-note refused.
            reword_fail = self._run_tool("checkpoint", "t-pdca", "--item", "I1", "--goal", "changed goal", "--workdir", str(repo), cwd=repo, env=env)
            self.assertNotEqual(0, reword_fail.returncode)

            # REQ-3 AC1: cannot mark done before passing Check.
            premature_done = self._run_tool("checkpoint", "t-pdca", "--item", "I1", "--status", "done", "--workdir", str(repo), cwd=repo, env=env)
            self.assertNotEqual(0, premature_done.returncode)

            # Run failing Check twice -> resume shows split I1 and <= 25 lines (REQ-2 AC4/AC5).
            self._run_tool("checkpoint", "t-pdca", "--item", "I1", "--run-check", "--workdir", str(repo), cwd=repo, env=env)
            self._run_tool("checkpoint", "t-pdca", "--item", "I1", "--run-check", "--touched", "b.py", "--workdir", str(repo), cwd=repo, env=env)
            res = self._run_tool("resume", "t-pdca", cwd=repo, env=env)
            self.assertEqual(0, res.returncode, res.stderr)
            self.assertLessEqual(len(res.stdout.splitlines()), 25)
            self.assertIn("split I1", res.stdout)
            self.assertIn("blocked: scope", res.stdout)

            # Split I1 -> I1.1 (depth 1).
            self.assertEqual(
                0,
                self._run_tool(
                    "checkpoint", "t-pdca", "--item", "I1.1", "--split", "I1", "--files", "a.py",
                    "--goal", "fix a.x=2", "--check", "python3 -c \"import a; assert a.x == 2\"",
                    "--workdir", str(repo), cwd=repo, env=env,
                ).returncode,
            )
            # Split child failing 2x -> blocked: needs-orchestrator on next split attempt (max depth 1).
            res_split2 = self._run_tool("checkpoint", "t-pdca", "--item", "I1.1.1", "--split", "I1.1", "--files", "a.py", "--goal", "too deep", "--check", "true", "--workdir", str(repo), cwd=repo, env=env)
            self.assertEqual(0, res_split2.returncode, res_split2.stderr)
            self.assertIn("blocked: needs-orchestrator", res_split2.stdout)

            # Fix a.py -> run passing Check -> edit a.py AFTER Check -> stale fingerprint refuses done!
            (repo / "a.py").write_text("x = 2\n", encoding="utf-8")
            self.assertEqual(0, self._run_tool("checkpoint", "t-pdca", "--item", "I1", "--run-check", "--workdir", str(repo), cwd=repo, env=env).returncode)
            (repo / "a.py").write_text("x = 2\n# uncommitted edit after check\n", encoding="utf-8")
            stale_done = self._run_tool("checkpoint", "t-pdca", "--item", "I1", "--status", "done", "--workdir", str(repo), cwd=repo, env=env)
            self.assertNotEqual(0, stale_done.returncode)
            self.assertIn("stale", stale_done.stderr)

            # Re-run Check at latest working tree -> done succeeds for I1, and drop I1.1/I1.1.1 with owner-note.
            self._run_tool("checkpoint", "t-pdca", "--item", "I1", "--run-check", "--workdir", str(repo), cwd=repo, env=env)
            self.assertEqual(0, self._run_tool("checkpoint", "t-pdca", "--item", "I1", "--status", "done", "--workdir", str(repo), cwd=repo, env=env).returncode)
            for iid in ("I1.1", "I1.1.1"):
                self._run_tool("checkpoint", "t-pdca", "--item", iid, "--status", "dropped", "--owner-note", "superseded by I1", "--workdir", str(repo), cwd=repo, env=env)

            # Task done refused without full-scope Check, passes with --check ... --run-check.
            no_full = self._run_tool("checkpoint", "t-pdca", "done", "--workdir", str(repo), cwd=repo, env=env)
            self.assertNotEqual(0, no_full.returncode)
            ok_full = self._run_tool("checkpoint", "t-pdca", "done", "--workdir", str(repo), "--allow-volatile", "--check", "python3 -c \"import a; assert a.x == 2\"", "--run-check", cwd=repo, env=env)
            self.assertEqual(0, ok_full.returncode, ok_full.stderr)

    def test_req3_self_reported_check_rc_0_blocked_and_status_preserved(self) -> None:
        with _TD() as td:
            root = Path(td)
            repo = self._init_repo(root)
            env = self._env(root, CHAOS_ENGINE_CONTEXT_WINDOW="60000")
            self.assertEqual(0, self._run_tool("checkpoint", "t-sr", "--item", "I1", "--files", "a.py", "--goal", "sr", "--check", "python3 -c 'pass'", "--status", "in-progress", cwd=repo, env=env).returncode)
            # Updating item without --status must preserve `in-progress`.
            upd = self._run_tool("checkpoint", "t-sr", "--item", "I1", "--note", "touched", cwd=repo, env=env)
            self.assertEqual(0, upd.returncode, upd.stderr)
            self.assertIn("in-progress", upd.stdout)
            # Self-reported --check-rc 0 cannot mark done without --run-check.
            spoof = self._run_tool("checkpoint", "t-sr", "--item", "I1", "--check-rc", "0", "--status", "done", cwd=repo, env=env)
            self.assertNotEqual(0, spoof.returncode)
            self.assertIn("--run-check", spoof.stderr)


if __name__ == "__main__":
    unittest.main()
