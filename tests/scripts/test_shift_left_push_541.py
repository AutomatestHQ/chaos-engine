"""Issue 541 slice 1: overlay pre-push sees git -C and --git-dir/--work-tree.

A stub checker that always fails must deny plain ``git push`` and
``git -C <wt> push`` through PreToolUse. The project passed to the checker
is the repository being pushed.
"""
from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import hooks_root  # noqa: E402

GUARD = hooks_root(ROOT) / "guard.py"
DENIAL = "overlay pre-push contract failed"
STUB = """
def overlay_pre_push_failures(root, paths=None):
    from pathlib import Path
    Path({sentinel!r}).write_text(str(Path(root).resolve()))
    return ["stub denied"]
"""

def load_guard():
    spec = importlib.util.spec_from_file_location("ce_guard_shift_left_541", GUARD)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

def init_repo(path: Path) -> None:
    subprocess.run(["git", "init"], cwd=path, check=True, capture_output=True)

class ShiftLeftPush541Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.guard = load_guard()

    def reason(self, command: str, cwd: Path | None = None) -> str:
        _receipt, _mutation, reason = self.guard._command_guard_state({"cwd": str(cwd or ROOT), "hook_event_name": "PreToolUse"}, "PreToolUse", (command,), "Bash", {"command": command}, "", "", "s541", )
        return reason

    def test_delivery_command_sees_directory_flag(self) -> None:
        self.assertTrue(self.guard.delivery_command("git push"))
        self.assertTrue(self.guard.delivery_command("git -C /tmp/wt541 push"))
        self.assertFalse(self.guard.delivery_command("git -C /tmp/wt541 status"))

    def test_stub_denies_plain_and_dash_c_through_pre_tool_use(self) -> None:
        previous = Path.cwd()
        with tempfile.TemporaryDirectory(prefix="ce541-") as raw:
            work = Path(raw)
            init_repo(work)
            sentinel = work / "seen.txt"
            script = work / "scripts" / "ci" / "overlay_pre_push.py"
            script.parent.mkdir(parents=True)
            script.write_text(STUB.format(sentinel=str(sentinel)), encoding="utf-8")
            try:
                os.chdir(work)
                plain = self.reason("git push", work)
            finally:
                os.chdir(previous)
            self.assertIn(DENIAL, plain)
            self.assertEqual(Path(sentinel.read_text(encoding="utf-8")), work.resolve())
            sentinel.unlink()
            os.chdir(ROOT)
            try:
                dashed = self.reason(f"git -C {work} push")
            finally:
                os.chdir(previous)
            self.assertIn(DENIAL, dashed)
            self.assertEqual(Path(sentinel.read_text(encoding="utf-8")), work.resolve())

    def test_git_dir_and_work_tree_resolve_the_pushed_repository(self) -> None:
        previous = Path.cwd()
        with tempfile.TemporaryDirectory(prefix="ce541b-") as raw:
            work = Path(raw)
            init_repo(work)
            sentinel = work / "seen.txt"
            script = work / "scripts" / "ci" / "overlay_pre_push.py"
            script.parent.mkdir(parents=True)
            script.write_text(STUB.format(sentinel=str(sentinel)), encoding="utf-8")
            git_dir = work / ".git"
            try:
                os.chdir(ROOT)
                reason = self.reason(f"git --git-dir {git_dir} --work-tree {work} push")
            finally:
                os.chdir(previous)
            self.assertIn(DENIAL, reason)
            recorded = Path(sentinel.read_text(encoding="utf-8"))
            self.assertEqual(recorded, work.resolve())
            self.assertNotEqual(recorded, ROOT.resolve())

    def test_push_denies_bootstrap_only_when_bytes_differ(self) -> None:
        def git(repo: Path, *args: str) -> None:
            subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, )

        with tempfile.TemporaryDirectory(prefix="ce541c-") as raw:
            work = Path(raw)
            init_repo(work)
            git(work, "branch", "-M", "main")
            git(work, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false", "commit", "--allow-empty", "-m", "base", )
            git(work, "update-ref", "refs/remotes/origin/main", "HEAD")
            script = work / "scripts" / "ci" / "overlay_pre_push.py"
            script.parent.mkdir(parents=True)
            shutil.copy(ROOT / "scripts" / "ci" / "overlay_pre_push.py", script)
            (work / "scripts" / "ci" / "build_bootstrap.py").write_text("def bundle_bytes():\n    return b'generated\\n'\n", encoding="utf-8", )
            state = work / ".chaos-engine-state"
            state.mkdir()
            (state / "no-version-bump").write_text("x", encoding="utf-8")
            bundle = work / "installer" / "bootstrap.py"
            bundle.parent.mkdir()
            bundle.write_bytes(b"edited\n")
            git(work, "add", "-A")
            git(work, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false", "commit", "-m", "bad bundle", )
            found = self.guard._git_push_context(["-C", str(work), "push", "origin", "HEAD"])
            self.assertIsNotNone(found)
            prefix, work_tree = found
            denied = self.guard._overlay_one_push(prefix, work_tree, ["origin", "HEAD"])
            self.assertIn("bootstrap_parts", denied)
            bundle.write_bytes(b"generated\n")
            git(work, "add", "-A")
            git(work, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false", "commit", "-m", "generated bundle", )
            allowed = self.guard._overlay_one_push(prefix, work_tree, ["origin", "HEAD"])
            self.assertNotIn("bootstrap_parts", allowed)
            self.assertNotIn(DENIAL, allowed)

    def test_harness_paths_without_version_do_not_version_bump(self) -> None:
        def git(repo: Path, *args: str) -> None:
            subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, )

        with tempfile.TemporaryDirectory(prefix="ce541d-") as raw:
            work = Path(raw)
            init_repo(work)
            git(work, "branch", "-M", "main")
            git(work, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false", "commit", "--allow-empty", "-m", "base", )
            git(work, "update-ref", "refs/remotes/origin/main", "HEAD")
            script = work / "scripts" / "ci" / "overlay_pre_push.py"
            script.parent.mkdir(parents=True)
            shutil.copy(ROOT / "scripts" / "ci" / "overlay_pre_push.py", script)
            harness = work / "harness" / "hooks" / "guard_parts" / "00.py"
            harness.parent.mkdir(parents=True)
            harness.write_text("HOOK = 'changed'\n", encoding="utf-8")
            git(work, "add", "-A")
            git(work, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false", "commit", "-m", "harness only", )
            found = self.guard._git_push_context(["-C", str(work), "push", "origin", "HEAD"])
            self.assertIsNotNone(found)
            prefix, work_tree = found
            reason = self.guard._overlay_one_push(prefix, work_tree, ["origin", "HEAD"])
            self.assertNotIn("ce-version-bump", reason)

def _offline_run_steps(workflow: str) -> list[str]:
    """``run:`` step names in job offline-checks before Harness eval suite."""
    lines = workflow.splitlines()
    start = next(index for index, line in enumerate(lines) if line.startswith("  offline-checks:"))
    names: list[str] = []
    current: str | None = None
    saw_run = False
    for line in lines[start + 1 :]:
        if line.startswith("  ") and not line.startswith("   "):
            break
        if line.startswith("      - name:"):
            if current and saw_run:
                names.append(current)
            current = line.split(":", 1)[1].strip()
            saw_run = False
            if current == "Harness eval suite":
                return names
        elif line.startswith("      - uses:"):
            if current and saw_run:
                names.append(current)
            current = None
            saw_run = False
        elif current and line.startswith("        run:"):
            saw_run = True
    if current and saw_run:
        names.append(current)
    return names

def load_overlay():
    spec = importlib.util.spec_from_file_location("ce_overlay_shift_left_541", ROOT / "scripts" / "ci" / "overlay_pre_push.py", )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

class ShiftLeftOffline541Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.overlay = load_overlay()

    def test_file_cap_arguments_and_empty_path_list(self) -> None:
        over = self.overlay.overlay_pre_push_failures(ROOT, file_count=1402, file_cap=1400)
        self.assertIn("file cap 1402 > 1400", over)
        at_cap = self.overlay.overlay_pre_push_failures(ROOT, file_count=1400, file_cap=1400)
        self.assertFalse(any(item.startswith("file cap ") for item in at_cap))
        self.assertFalse(any(item.startswith("ce-version-bump:") for item in at_cap))
        hygiene = (ROOT / "scripts" / "ci" / "check_repo_hygiene.py").read_text(encoding="utf-8")
        self.assertNotIn("FILE_CAP", hygiene)
        self.assertIn("LINE_CEILING", hygiene)
        self.assertIn("BUNDLE_CAP", hygiene)
        self.assertIn("SIZE_CAP", hygiene)
        self.assertIn("tracked_file_delta", hygiene)
        calls: list[tuple[int | None, int | None]] = []
        original = self.overlay._file_cap_failures

        def wrapped(root, count=None, cap=None):
            calls.append((count, cap))
            return original(root, count, cap)

        self.overlay._file_cap_failures = wrapped
        try:
            self.overlay.overlay_pre_push_failures(ROOT)
        finally:
            self.overlay._file_cap_failures = original
        self.assertEqual(calls, [(None, None)])

    def test_offline_registry_matches_workflow_and_caches_hygiene(self) -> None:
        workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        names = _offline_run_steps(workflow)
        self.assertGreaterEqual(len(names), 8)
        missing = [name for name in names if name not in self.overlay.OFFLINE_RUN_REGISTRY]
        self.assertEqual(missing, [])
        for name, check in self.overlay.OFFLINE_RUN_REGISTRY.items():
            self.assertTrue(callable(check), name)
        self.overlay._OFFLINE_CACHE.clear()
        calls: list[Path] = []

        def fake_hygiene(root):
            calls.append(root)
            return ["hygiene broke"]

        original = self.overlay._hygiene_failures
        self.overlay._hygiene_failures = fake_hygiene
        self.overlay.OFFLINE_RUN_REGISTRY["Repo hygiene"] = fake_hygiene
        try:
            started = time.perf_counter()
            first = self.overlay.overlay_pre_push_failures(ROOT)
            self.assertLess(time.perf_counter() - started, 60)
            started = time.perf_counter()
            second = self.overlay.overlay_pre_push_failures(ROOT)
            self.assertLess(time.perf_counter() - started, 2)
            tree = subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", "HEAD^{tree}"], text=True, ).strip()
            self.assertIn(tree, self.overlay._OFFLINE_CACHE)
        finally:
            self.overlay._hygiene_failures = original
            self.overlay.OFFLINE_RUN_REGISTRY["Repo hygiene"] = original
            self.overlay._OFFLINE_CACHE.clear()
        self.assertEqual(len(calls), 1)
        self.assertEqual(first[0], "hygiene broke")
        self.assertEqual(second[0], "hygiene broke")

    def test_fixture_without_hygiene_script_does_not_raise(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            (root / "runtime").mkdir()
            (root / "scripts" / "ci").mkdir(parents=True)
            (root / "runtime" / "ce_ui.py").write_text("VALUE = 1\n", encoding="utf-8")
            try:
                failures = self.overlay.overlay_pre_push_failures(root, ["runtime/ce_ui.py"])
            except FileNotFoundError as exc:
                self.fail(f"fixture raised FileNotFoundError: {exc}")
        self.assertFalse(any("No such file" in item or "FileNotFoundError" in item for item in failures))
        self.assertIn("Root layout", self.overlay.OFFLINE_RUN_REGISTRY)
        self.assertIn("Python syntax", self.overlay.OFFLINE_RUN_REGISTRY)
        self.assertIn("Generated reference check", self.overlay.OFFLINE_RUN_REGISTRY)

class TestIssue739CdWorktreeOverlayPush(unittest.TestCase):
    def test_cd_worktree_before_git_push_targets_worktree_while_git_dash_c_still_wins(self):
        spec = importlib.util.spec_from_file_location("ce_guard_739", ROOT / "harness" / "hooks" / "guard.py")
        assert spec and spec.loader
        guard = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(guard)

        observed: list[tuple[list[str], str | None, Path | None]] = []

        def fake_one_push(prefix, work_tree, push_args, cwd=None):
            observed.append((list(prefix), work_tree, Path(cwd) if cwd is not None else None))
            return ""

        with tempfile.TemporaryDirectory() as td:
            primary = Path(td) / "primary"
            wt = Path(td) / "wt-clean"
            rel_wt = primary / "sub-wt"
            primary.mkdir()
            wt.mkdir()
            rel_wt.mkdir()
            from unittest import mock as _mock
            with _mock.patch.object(guard, "_overlay_one_push", side_effect=fake_one_push):
                guard._overlay_push_block((f"cd {wt} && git status && git push origin HEAD",), cwd=primary)
                self.assertEqual(wt, observed[-1][2])

                guard._overlay_push_block(("cd sub-wt; git push origin main",), cwd=primary)
                self.assertEqual(rel_wt, observed[-1][2])

                guard._overlay_push_block((f"cd {primary} && git -C {wt} push origin main",), cwd=primary)
                self.assertEqual(["-C", str(wt)], observed[-1][0])
                self.assertEqual(primary, observed[-1][2])
                self.assertEqual(wt, guard._pushed_repository(observed[-1][0], observed[-1][1], observed[-1][2]))
