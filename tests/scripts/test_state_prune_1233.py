"""Unit tests for .chaos-engine-state retention, safe pruning, and doctor warning (#1233)."""
from __future__ import annotations

import hashlib
import io
import json
import os
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]
HARNESS_ROOT = REPO_ROOT / "harness"
if str(HARNESS_ROOT) not in sys.path:
    sys.path.insert(0, str(HARNESS_ROOT))

from runtime import state_bundle, state_prune  # noqa: E402


def _write_sized(path: Path, data: bytes, *, mtime: float) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    os.utime(path, (mtime, mtime))
    return len(data)


def _scratch_key(session_id: str) -> str:
    return hashlib.sha256(session_id.strip().encode("utf-8")).hexdigest()[:32]


def _can_symlink() -> bool:
    return hasattr(os, "symlink")


class StatePruneTests(unittest.TestCase):
    def setUp(self) -> None:
        self.now = 1_766_500_000.0
        self.day = 86400.0

    def _make_project(self, base: Path) -> tuple[Path, Path]:
        project = base / "project"
        state = project / ".chaos-engine-state"
        (project / ".chaos-engine").mkdir(parents=True)
        state.mkdir(parents=True)
        return project, state

    def test_dry_run_reports_exact_bytes_without_mutation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project, state = self._make_project(Path(tmp))
            old_ts = self.now - 30 * self.day
            fresh_ts = self.now - 0.5 * self.day

            old_log_sz = _write_sized(state / "logs" / "old.log", b"x" * 120, mtime=old_ts)
            _write_sized(state / "logs" / "fresh.log", b"y" * 50, mtime=fresh_ts)
            old_rot_sz = _write_sized(
                state / "install-trace-20261101T000000Z-abc.json",
                b"{}" * 40,
                mtime=old_ts,
            )
            _write_sized(state / "install-trace.json", b'{"current":true}', mtime=old_ts)
            old_snap_sz = _write_sized(state / "mcp-snapshots" / "snap.yaml", b"s" * 200, mtime=old_ts)
            old_scratch_sz = _write_sized(
                state / "session-scratch" / _scratch_key("dead-sess") / "note.md",
                b"n" * 90,
                mtime=old_ts,
            )
            _write_sized(
                state / "session-scratch" / "latest-prevention.md",
                b"keep",
                mtime=old_ts,
            )
            _write_sized(state / "mempalace" / "sqlite_exact.sqlite3", b"m" * 500, mtime=old_ts)
            _write_sized(state / "delegation-receipt.json", b'{"keep":true}', mtime=old_ts)

            report = state_prune.prune_state(project, now=self.now)
            self.assertTrue(report["dry_run"])
            self.assertFalse(report["applied"])
            self.assertEqual(report["reclaimed_bytes"], 0)
            self.assertEqual(report["reclaimed_files"], 0)
            self.assertEqual(
                report["categories"]["session_logs"]["reclaimable_bytes"],
                old_log_sz + old_rot_sz,
            )
            self.assertEqual(report["categories"]["snapshots"]["reclaimable_bytes"], old_snap_sz)
            self.assertEqual(report["categories"]["scratch"]["reclaimable_bytes"], old_scratch_sz)
            self.assertEqual(report["categories"]["protected"]["reclaimable_bytes"], 0)
            self.assertEqual(
                report["reclaimable_bytes"],
                old_log_sz + old_rot_sz + old_snap_sz + old_scratch_sz,
            )
            self.assertEqual(
                sum(info["total_bytes"] for info in report["categories"].values()),
                report["total_bytes"],
            )
            # Zero mutation checks
            self.assertTrue((state / "logs" / "old.log").is_file())
            self.assertTrue((state / "mcp-snapshots" / "snap.yaml").is_file())
            self.assertTrue(
                (state / "session-scratch" / _scratch_key("dead-sess") / "note.md").is_file()
            )
            self.assertTrue((state / "install-trace-20261101T000000Z-abc.json").is_file())

    def test_apply_reclaims_expired_and_preserves_protected_and_active(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project, state = self._make_project(Path(tmp))
            old_ts = self.now - 30 * self.day
            active_sid = "sess-active-1"
            parent_sid = "sess-parent-1"
            done_sid = "sess-done-1"

            # Running session with NO PID (must remain protected even if old)
            _write_sized(
                state / "sessions" / f"{active_sid}.liveness.json",
                json.dumps(
                    {
                        "session_id": active_sid,
                        "parent_session_id": parent_sid,
                        "status": "running",
                        "last_event_at": old_ts,
                    }
                ).encode("utf-8"),
                mtime=old_ts,
            )
            _write_sized(state / "sessions" / f".{active_sid}.liveness.lock", b"", mtime=old_ts)
            _write_sized(
                state / "session-scratch" / _scratch_key(active_sid) / "wip.md",
                b"active",
                mtime=old_ts,
            )
            _write_sized(
                state / "session-scratch" / _scratch_key(parent_sid) / "parent.md",
                b"parent",
                mtime=old_ts,
            )
            _write_sized(
                state / "delegation-receipts" / active_sid / "free.json",
                json.dumps({"rung": "free", "recorded_at": old_ts}).encode("utf-8"),
                mtime=old_ts,
            )
            # Done expired session (eligible)
            done_sz = _write_sized(
                state / "sessions" / f"{done_sid}.liveness.json",
                json.dumps(
                    {
                        "session_id": done_sid,
                        "status": "done",
                        "last_event_at": old_ts,
                    }
                ).encode("utf-8"),
                mtime=old_ts,
            )
            done_lock_sz = _write_sized(
                state / "sessions" / f".{done_sid}.liveness.lock",
                b"",
                mtime=old_ts,
            )
            # Dead session scratch and expired receipt (eligible)
            dead_scratch_sz = _write_sized(
                state / "session-scratch" / _scratch_key(done_sid) / "old.md",
                b"dead",
                mtime=old_ts,
            )
            old_rcpt_sz = _write_sized(
                state / "delegation-receipts" / done_sid / "free.json",
                json.dumps({"rung": "free", "recorded_at": old_ts}).encode("utf-8"),
                mtime=old_ts,
            )
            # Live receipt with backdated file mtime (must remain protected!)
            _write_sized(
                state / "delegation-receipts" / "other-sess" / "ask.json",
                json.dumps({"rung": "ask", "recorded_at": self.now - 300}).encode("utf-8"),
                mtime=old_ts,
            )
            # Valid unexpired receipt within 14d (must remain protected!)
            _write_sized(
                state / "delegation-receipts" / "recent-sess" / "paid.json",
                json.dumps({"rung": "paid", "recorded_at": self.now - 2 * self.day}).encode("utf-8"),
                mtime=self.now - 2 * self.day,
            )
            # Protected durable stores & current files
            _write_sized(state / "mempalace" / "sqlite_exact.sqlite3", b"db", mtime=old_ts)
            _write_sized(state / "heuristics" / "index.json", b"{}", mtime=old_ts)
            _write_sized(state / "install-trace.json", b"{}", mtime=old_ts)
            _write_sized(state / "delegation-receipt.json", b"{}", mtime=old_ts)

            with mock.patch.dict(os.environ, {}, clear=False):
                for key in state_prune.SESSION_ID_ENV_KEYS:
                    os.environ.pop(key, None)
                report = state_prune.prune_state(project, apply=True, now=self.now)

            self.assertFalse(report["dry_run"])
            self.assertTrue(report["applied"])
            self.assertEqual(report["errors"], [])
            expected = done_sz + done_lock_sz + dead_scratch_sz + old_rcpt_sz
            self.assertEqual(report["reclaimed_bytes"], expected)
            # Active + parent + live/valid receipts + durable state survive
            self.assertTrue((state / "sessions" / f"{active_sid}.liveness.json").is_file())
            self.assertTrue((state / "sessions" / f".{active_sid}.liveness.lock").is_file())
            self.assertTrue((state / "session-scratch" / _scratch_key(active_sid) / "wip.md").is_file())
            self.assertTrue((state / "session-scratch" / _scratch_key(parent_sid) / "parent.md").is_file())
            self.assertTrue((state / "delegation-receipts" / active_sid / "free.json").is_file())
            self.assertTrue((state / "delegation-receipts" / "other-sess" / "ask.json").is_file())
            self.assertTrue((state / "delegation-receipts" / "recent-sess" / "paid.json").is_file())
            self.assertTrue((state / "mempalace" / "sqlite_exact.sqlite3").is_file())
            self.assertTrue((state / "heuristics" / "index.json").is_file())
            self.assertTrue((state / "install-trace.json").is_file())
            self.assertTrue((state / "delegation-receipt.json").is_file())
            # Expired inactive artifacts and their emptied child dirs removed
            self.assertFalse((state / "sessions" / f"{done_sid}.liveness.json").exists())
            self.assertFalse((state / "sessions" / f".{done_sid}.liveness.lock").exists())
            self.assertFalse((state / "session-scratch" / _scratch_key(done_sid)).exists())
            self.assertFalse((state / "delegation-receipts" / done_sid).exists())
            # Category roots remain
            self.assertTrue((state / "session-scratch").is_dir())
            self.assertTrue((state / "delegation-receipts").is_dir())

    def test_env_session_id_live_pid_and_held_lock_protection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project, state = self._make_project(Path(tmp))
            old_ts = self.now - 30 * self.day
            env_sid = "env-session-xyz"
            _write_sized(
                state / "session-scratch" / _scratch_key(env_sid) / "note.md",
                b"keep-env",
                mtime=old_ts,
            )
            _write_sized(state / "locks" / "alive.pid", str(os.getpid()).encode("ascii"), mtime=old_ts)
            _write_sized(state / "locks" / "dead.pid", b"99999999", mtime=old_ts)
            _write_sized(
                state / "worker.heartbeat",
                json.dumps({"pid": os.getpid()}).encode("utf-8"),
                mtime=old_ts,
            )
            held_lock = state / "locks" / "held.lock"
            _write_sized(held_lock, b"", mtime=old_ts)

            lock_fd = None
            try:
                if os.name != "nt":
                    import fcntl

                    lock_fd = os.open(str(held_lock), os.O_RDWR)
                    fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                else:
                    import msvcrt

                    lock_fd = os.open(str(held_lock), os.O_RDWR)
                    msvcrt.locking(lock_fd, msvcrt.LK_NBLCK, 1)

                def _fake_alive(pid: object) -> bool:
                    return int(pid) == os.getpid()

                with (
                    mock.patch.dict(os.environ, {"CHAOS_ENGINE_SESSION_ID": env_sid}, clear=False),
                    mock.patch.object(state_prune, "pid_alive", side_effect=_fake_alive),
                ):
                    report = state_prune.prune_state(project, apply=True, now=self.now)
            finally:
                if lock_fd is not None:
                    os.close(lock_fd)

            self.assertEqual(report["reclaimed_files"], 1)
            self.assertFalse((state / "locks" / "dead.pid").exists())
            self.assertTrue((state / "locks" / "alive.pid").is_file())
            self.assertTrue((state / "locks" / "held.lock").is_file())
            self.assertTrue((state / "worker.heartbeat").is_file())
            self.assertTrue((state / "session-scratch" / _scratch_key(env_sid) / "note.md").is_file())

    def test_category_max_bytes_evicts_oldest_unprotected_but_keeps_valid_receipts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project, state = self._make_project(Path(tmp))
            # Logs exceed custom max_bytes=150 with recent mtimes -> oldest evicted
            _write_sized(state / "logs" / "a.log", b"a" * 100, mtime=self.now - 300)
            _write_sized(state / "logs" / "b.log", b"b" * 100, mtime=self.now - 100)
            # Valid recent receipt exceeds custom max_bytes=10 -> MUST NOT be evicted
            _write_sized(
                state / "delegation-receipts" / "s1" / "free.json",
                json.dumps({"rung": "free", "recorded_at": self.now - 60}).encode("utf-8"),
                mtime=self.now - 60,
            )
            budgets = (
                state_prune.CategoryBudget("session_logs", ("logs",), max_age_days=7.0, max_bytes=150),
                state_prune.CategoryBudget("receipts", ("delegation-receipts",), max_age_days=14.0, max_bytes=10),
            )
            report = state_prune.prune_state(project, apply=True, now=self.now, budgets=budgets)
            self.assertFalse((state / "logs" / "a.log").exists())
            self.assertTrue((state / "logs" / "b.log").is_file())
            self.assertTrue((state / "delegation-receipts" / "s1" / "free.json").is_file())
            self.assertTrue(report["categories"]["session_logs"]["over_budget"])
            self.assertTrue(report["categories"]["receipts"]["over_budget"])

    def test_symlink_refusal_and_boundary_safety(self) -> None:
        if not _can_symlink():
            self.skipTest("os.symlink unavailable")
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            project, state = self._make_project(base)
            outside = base / "outside"
            outside.mkdir()
            secret = outside / "secret.log"
            secret.write_bytes(b"do-not-delete")
            old_ts = self.now - 30 * self.day
            os.utime(secret, (old_ts, old_ts))

            try:
                os.symlink(secret, state / "logs" / "link.log" if (state / "logs").exists() else (state / "link.log"))
            except (OSError, NotImplementedError) as exc:
                self.skipTest(f"symlink creation blocked: {exc}")

            (state / "logs").mkdir(exist_ok=True)
            (state / "session-scratch").mkdir(exist_ok=True)
            os.symlink(secret, state / "logs" / "evil.log")
            os.symlink(outside, state / "session-scratch" / "escape")

            report = state_prune.prune_state(project, apply=True, now=self.now)
            self.assertTrue(secret.is_file())
            self.assertEqual(secret.read_bytes(), b"do-not-delete")
            self.assertIn("logs/evil.log", report["refused_symlinks"])
            self.assertIn("session-scratch/escape", report["refused_symlinks"])

            # Symlink state_root itself must fail closed
            sym_root = base / "sym-state"
            os.symlink(outside, sym_root)
            with self.assertRaises(state_prune.PruneSafetyError):
                state_prune.prune_state(state_root=sym_root, apply=False, now=self.now)
            warn = state_prune.doctor_state_size_warning(state_root=sym_root)
            self.assertIsNotNone(warn)
            self.assertIn("refused", warn or "")

            # Project root passed as state_root must fail closed
            with self.assertRaises(state_prune.PruneSafetyError):
                state_prune.prune_state(project=project, state_root=project, now=self.now)

    def test_doctor_state_size_warning_thresholds(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project, state = self._make_project(Path(tmp))
            absent_project = Path(tmp) / "absent"
            self.assertIsNone(state_prune.doctor_state_size_warning(absent_project, warn_bytes=100))

            _write_sized(state / "mempalace" / "sqlite_exact.sqlite3", b"x" * 200, mtime=self.now)
            _write_sized(state / "logs" / "a.log", b"y" * 50, mtime=self.now)

            self.assertIsNone(state_prune.doctor_state_size_warning(project, warn_bytes=300))
            warning = state_prune.doctor_state_size_warning(project, warn_bytes=200)
            self.assertIsNotNone(warning)
            self.assertIn("mempalace", warning or "")
            self.assertIn("tool.py state prune", warning or "")

    def test_state_bundle_cli_prune_routing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project, state = self._make_project(Path(tmp))
            old_ts = time.time() - 30 * self.day
            log_sz = _write_sized(state / "logs" / "expired.log", b"z" * 128, mtime=old_ts)

            # Default (no --apply) is dry-run JSON
            out = io.StringIO()
            with redirect_stdout(out):
                rc = state_bundle.main(["prune", "--project", str(project), "--json"])
            self.assertEqual(rc, 0)
            doc = json.loads(out.getvalue())
            self.assertTrue(doc["dry_run"])
            self.assertEqual(doc["reclaimable_bytes"], log_sz)
            self.assertTrue((state / "logs" / "expired.log").is_file())

            # Conflicting flags fail closed
            err = io.StringIO()
            with redirect_stderr(err):
                rc_conflict = state_bundle.main(["prune", "--project", str(project), "--dry-run", "--apply"])
            self.assertEqual(rc_conflict, 1)

            # Explicit --apply reclaims and formats human output
            out_apply = io.StringIO()
            with redirect_stdout(out_apply):
                rc_apply = state_bundle.main(["prune", "--project", str(project), "--apply"])
            self.assertEqual(rc_apply, 0)
            self.assertIn("reclaimed:", out_apply.getvalue())
            self.assertFalse((state / "logs" / "expired.log").exists())

    def test_missing_state_root_returns_empty_report(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "missing-state"
            report = state_prune.prune_state(state_root=missing, apply=False, now=self.now)
            self.assertEqual(report["total_bytes"], 0)
            self.assertEqual(report["reclaimable_bytes"], 0)
            self.assertIsNone(report["warning"])


if __name__ == "__main__":
    unittest.main()
