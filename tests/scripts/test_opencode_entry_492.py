"""OpenCode entry-order injection and guide — acceptance tests (#492).

Verifies:
  - docs/guides/tools/opencode.md contains the required session-start keywords.
  - The installed ``.chaos-engine/`` overlay blocks ``tool.py resume`` when
    ``entry-stamp`` is missing or stale, and unblocks after ``entry --full``.
  - ``hooks/guard.py`` with ``CHAOS_ENGINE_HOST=opencode`` injects the
    ``tool.py entry --full`` reminder on ``UserPromptSubmit`` when the stamp
    is absent or >40 min old, and stops injecting once fresh.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import hooks_root  # noqa: E402

def _run_user_prompt(project: Path, session_id: str) -> subprocess.CompletedProcess[str]:
    payload = json.dumps({"hook_event_name": "UserPromptSubmit", "prompt": "hello", "session_id": session_id, "cwd": str(project), })
    return subprocess.run(
        [sys.executable, str(hooks_root(ROOT) / "guard.py")],
        input=payload,
        capture_output=True,
        text=True,
        cwd=project,
        env={**os.environ, "CHAOS_ENGINE_HOST": "opencode", "CE_OPENCODE_PYTHON": sys.executable},
        check=False,
        timeout=15,
    )

class OpenCodeDocAssertions(unittest.TestCase):
    """Verify docs/guides/tools/opencode.md contains the required content."""

    @classmethod
    def setUpClass(cls):
        cls.doc_path = ROOT / "docs" / "guides" / "tools" / "opencode.md"
        cls.content = cls.doc_path.read_text(encoding="utf-8")

    def test_session_start_section_exists(self):
        self.assertIn("## Session start and load-stamp order", self.content)

    def test_entry_full_command_mentioned(self):
        self.assertIn("entry --full", self.content)

    def test_retrieve_resume_checkpoint_ordered(self):
        for keyword in ("retrieve", "resume", "checkpoint"):
            with self.subTest(keyword=keyword):
                self.assertIn(keyword, self.content)

    def test_forty_minute_reference(self):
        self.assertIn("40", self.content)
        self.assertIn("LOAD_STAMP_MAX_AGE", self.content)

    def test_session_created_noted(self):
        self.assertIn("session.created", self.content)

    def test_compaction_reserved_mentioned(self):
        self.assertIn("compaction.reserved", self.content)

class InstalledOverlayStampTests(unittest.TestCase):
    """Installed overlay: resume blocked without entry-stamp, unblocked after."""

    @classmethod
    def setUpClass(cls):
        cls.overlay = _materialize_overlay()

    def test_resume_blocked_without_stamp(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            # Copy overlay but DO NOT create entry-stamp.
            ce_dir = project / ".chaos-engine"
            shutil.copytree(self.overlay, ce_dir, dirs_exist_ok=True)
            env = os.environ.copy()
            result = subprocess.run([sys.executable, str(ce_dir / "tool.py"), "resume", "t1581-repro"], cwd=project, capture_output=True, text=True, env=env, check=False, timeout=30, )
            self.assertEqual(2, result.returncode, result.stderr)
            combined = result.stderr + result.stdout
            self.assertIn("run entry --full", combined)
            self.assertIn("Order:", combined)

    def test_resume_unblocked_after_entry_full(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            ce_dir = project / ".chaos-engine"
            shutil.copytree(self.overlay, ce_dir, dirs_exist_ok=True)
            env = os.environ.copy()
            # Run entry --full to create the stamp.
            entry_result = subprocess.run([sys.executable, str(ce_dir / "tool.py"), "entry", "--full"], cwd=project, capture_output=True, text=True, env=env, check=False, timeout=30, )
            self.assertEqual(0, entry_result.returncode, entry_result.stderr)
            # Now resume should NOT be stamp-blocked (exits 6 = no ledger).
            result = subprocess.run([sys.executable, str(ce_dir / "tool.py"), "resume", "t1581-repro"], cwd=project, capture_output=True, text=True, env=env, check=False, timeout=30, )
            self.assertNotEqual(2, result.returncode)
            self.assertNotIn("run entry --full", result.stderr + result.stdout)

class GuardInjectionTests(unittest.TestCase):
    """hooks/guard.py with CHAOS_ENGINE_HOST=opencode injects reminder."""

    @classmethod
    def setUpClass(cls):
        cls.overlay = _materialize_overlay()

    def _make_project(self, stamp_age_seconds: int | None = None) -> Path:
        """Create a temp project with overlay; optionally set entry-stamp age."""
        td = tempfile.TemporaryDirectory(prefix="ce-492-")
        self.addCleanup(td.cleanup)
        project = Path(td.name)
        ce_dir = project / ".chaos-engine"
        shutil.copytree(self.overlay, ce_dir, dirs_exist_ok=True)
        runtime_dir = ce_dir / "runtime"
        runtime_dir.mkdir(parents=True, exist_ok=True)
        stamp_path = runtime_dir / "entry-stamp"
        if stamp_age_seconds is not None:
            now = int(time.time())
            digest_line = "0" * 12
            stamp_path.write_text(f"{digest_line} {now - stamp_age_seconds}\n", encoding="utf-8")
        return project

    def test_injects_when_stamp_missing(self):
        project = self._make_project(stamp_age_seconds=None)
        result = _run_user_prompt(project, f"sess-missing-{os.getpid()}-{time.time_ns()}")
        self.assertEqual(0, result.returncode, result.stderr)
        output = json.loads(result.stdout)
        ctx = output.get("additionalContext", "")
        self.assertIn("tool.py entry --full", ctx)

    def test_injects_when_stamp_41_min_old(self):
        project = self._make_project(stamp_age_seconds=41 * 60)
        result = _run_user_prompt(project, f"sess-stale-{os.getpid()}-{time.time_ns()}")
        self.assertEqual(0, result.returncode, result.stderr)
        output = json.loads(result.stdout)
        ctx = output.get("additionalContext", "")
        self.assertIn("tool.py entry --full", ctx)

    def test_does_not_inject_when_stamp_fresh(self):
        project = self._make_project(stamp_age_seconds=10)
        result = _run_user_prompt(project, f"sess-fresh-{os.getpid()}-{time.time_ns()}")
        self.assertEqual(0, result.returncode, result.stderr)
        output = json.loads(result.stdout)
        ctx = output.get("additionalContext", "")
        self.assertNotIn("tool.py entry --full", ctx)

    def test_second_prompt_stops_reminder_once_stamp_is_fresh(self):
        """Reminded on prompt 1 & 2 while stamp missing; quiet once entry --full runs."""
        project = self._make_project(stamp_age_seconds=None)
        sid = f"sess-resume-{os.getpid()}-{time.time_ns()}"
        result1 = _run_user_prompt(project, sid)
        self.assertEqual(0, result1.returncode, result1.stderr)
        self.assertIn("tool.py entry --full", json.loads(result1.stdout).get("additionalContext", ""))
        # Still missing stamp on prompt 2 -> concise reminder still emitted.
        result2 = _run_user_prompt(project, sid)
        self.assertEqual(0, result2.returncode, result2.stderr)
        self.assertIn("tool.py entry --full", json.loads(result2.stdout).get("additionalContext", ""))
        # Write fresh stamp -> prompt 3 emits no reminder.
        stamp = project / ".chaos-engine" / "runtime" / "entry-stamp"
        stamp.write_text(f"{'0' * 12} {int(time.time())}\n", encoding="utf-8")
        result3 = _run_user_prompt(project, sid)
        self.assertEqual(0, result3.returncode, result3.stderr)
        ctx3 = json.loads(result3.stdout).get("additionalContext", "") if result3.stdout.strip() else ""
        self.assertNotIn("tool.py entry --full", ctx3)

def _materialize_overlay():
    """Return the ``.chaos-engine/`` overlay directory for tests.

    The overlay_in_temp materialized tree has ``.chaos-engine/tool.py`` at
    its root, so we need to return that subdirectory rather than the whole
    tree (which would cause double-nesting when copied into a project's
    ``.chaos-engine/``).  Falls back to the repo's own ``.chaos-engine/``.
    """
    try:
        sys.path.insert(0, str(ROOT / "tests" / "scripts"))
        from overlay_in_temp import session_overlay as _so
        overlay_root = _so(ROOT)
        ce_dir = overlay_root / ".chaos-engine"
        if ce_dir.is_dir():
            return ce_dir
    except Exception:
        pass
    # Fallback: the real checkout's .chaos-engine/ directory.
    return ROOT / ".chaos-engine"

if __name__ == "__main__":
    unittest.main()
