"""Issue 585: overlay push measures the hook cwd, not the session checkout.

The hook process stays on a dirty primary. The event cwd is a clean linked
worktree. A push with no ``-C`` must not report that primary's bundle_bytes.
``git -C`` the worktree still satisfies the head-destination check.
"""

from __future__ import annotations

import importlib.util
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import hooks_root, rules_root  # noqa: E402

GUARD = hooks_root(ROOT) / "guard.py"
BRANCH = "the-worktree-branch"
STUB = """
def overlay_pre_push_failures(root, paths=None):
    from pathlib import Path
    if (Path(root) / "DIRTY").is_file():
        return ["bundle_bytes: 999999 > 1"]
    return []
"""

def load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

def git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.email=t@example.com", "-c", "user.name=Tester", *args], cwd=cwd, check=True, capture_output=True, text=True, )

class PushWorktreeCwdTest(unittest.TestCase):
    def test_event_cwd_is_the_measured_repository(self) -> None:
        guard = load(GUARD, "ce_guard_issue_585")
        boundary = load(rules_root(ROOT) / "operation_boundary.py", "ce_boundary_issue_585")
        previous = Path.cwd()
        with tempfile.TemporaryDirectory(prefix="ce585-") as raw:
            primary = Path(raw) / "primary"
            primary.mkdir()
            git(primary, "init", "-q", "-b", "main")
            script = primary / "scripts" / "ci" / "overlay_pre_push.py"
            script.parent.mkdir(parents=True)
            script.write_text(STUB, encoding="utf-8")
            git(primary, "add", "scripts/ci/overlay_pre_push.py")
            git(primary, "commit", "-q", "-m", "overlay")
            work = Path(raw) / "wt"
            git(primary, "worktree", "add", "-q", "-b", BRANCH, str(work), "HEAD")
            (primary / "DIRTY").write_text("oversized\n", encoding="utf-8")
            command = f"git push origin HEAD:{BRANCH}"
            os.chdir(primary)
            try:
                self.assertEqual(primary.resolve(), Path.cwd().resolve())
                _receipt, _mutation, reason = guard._command_guard_state({"cwd": str(work), "hook_event_name": "PreToolUse"}, "PreToolUse", (command,), "Bash", {"command": command}, "", "", "s585", )
                self.assertNotIn("bundle_bytes", reason)
                dashed = f"git -C {work} push origin HEAD:{BRANCH}"
                self.assertIsNone(boundary.head_destination_block(primary, dashed))
            finally:
                os.chdir(previous)
