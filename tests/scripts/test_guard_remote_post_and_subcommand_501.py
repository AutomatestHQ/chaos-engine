"""Tests for issue #501 / #508 — gh remote-post polish and subcommand scoping."""

import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

# ---------------------------------------------------------------------------
# Load hooks/guard.py dynamically (never hard-code paths).
# ---------------------------------------------------------------------------
_ROOT = Path(__file__).resolve().parents[2]
_HARNESS = _ROOT / "harness"
if _HARNESS.is_dir() and str(_HARNESS) not in sys.path:
    sys.path.insert(0, str(_HARNESS))
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))
from runtime.repo_layout import hooks_root  # noqa: E402
_GUARD_PATH = hooks_root(_ROOT) / "guard.py"
_spec = importlib.util.spec_from_file_location("guard", _GUARD_PATH)
_guard_mod = importlib.util.module_from_spec(_spec)
sys.modules["guard"] = _guard_mod
_spec.loader.exec_module(_guard_mod)
guard = _guard_mod


class TestGhRemotePostPolish(unittest.TestCase):
    """#501 / #508: gh issue create with --body should pass when no subshell."""

    def test_gh_issue_create_remote_post_not_blocked_by_body_verbs(self):
        cmd = ('gh issue create --repo ShaftHQ/chaos-engine ' '--title "force push" ' '--body "tool.py force-push-approve records rm -rf and git reset --hard"')
        with tempfile.TemporaryDirectory() as td:
            self.assertFalse(guard.mutation_command(cmd))
            self.assertFalse(guard._command_is_destructive(cmd))
            self.assertEqual(guard.delete_guard_reason((cmd,), Path(td)), "")

    def test_gh_issue_create_with_command_sub_still_refused(self):
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "work"
            repo.mkdir()
            subprocess.run(["git", "-C", str(repo), "init", "-q", "-b", "main"], check=True)
            (repo / "keep.txt").write_text("x", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false", "commit", "-qm", "init"], cwd=str(repo), check=True, )
            precious = repo / "precious.txt"
            precious.write_text("only copy", encoding="utf-8")
            cmd = f'gh issue create --title t --body "$(rm -rf {precious})"'
            _dg = guard._delete_guard()
            with unittest.mock.patch.object(_dg, "DEFAULT_ALLOW", ()):
                self.assertFalse(guard._is_gh_remote_post(cmd))
                self.assertTrue(guard.mutation_command(cmd))
                reason = _dg.block_reason(cmd, repo, repo)
                self.assertNotEqual(reason, "")


class TestBashSubcommandScoping(unittest.TestCase):
    """Ensure subcommand bodies are scoped — mutating sibling functions must not leak."""

    def _write_script(self, tmp: Path, name: str, content: str) -> Path:
        p = tmp / name
        p.write_text(content)
        p.chmod(0o755)
        return p

    def test_bash_script_show_subcommand_ignores_mutating_sibling_function(self):
        script_content = ('# Azure DevOps PR helper\n' 'show() {\n' '    echo "$1"\n' '}\n' 'cleanup_old() {\n' '    python3 -c "import sys, shutil; shutil.rmtree(sys.argv[1])"\n' '    rm -rf "$UNRESOLVED"\n' '}\n')

        with tempfile.TemporaryDirectory() as tmp:
            tmppath = Path(tmp)
            script = self._write_script(tmppath, "pr-evidence.sh", script_content)

            inspected_show = list(guard._inspected_commands((f"bash {script} show 543",), tmppath))
            combined_show = " ".join(inspected_show)
            self.assertNotIn("shutil.rmtree", combined_show)
            self.assertNotIn("rm -rf", combined_show)

            reason_show = guard.delete_guard_reason(inspected_show, tmppath)
            self.assertEqual(reason_show, "")

            inspected_cleanup = list(guard._inspected_commands((f"bash {script} cleanup_old",), tmppath))
            combined_cleanup = " ".join(inspected_cleanup)
            reason_cleanup = guard.delete_guard_reason(inspected_cleanup, tmppath)
            self.assertNotEqual(reason_cleanup, "")


if __name__ == "__main__":
    unittest.main()
