"""#493: Host-agnostic git pre-push force-push guard + parser/OpenCode alignment."""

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
from runtime.repo_layout import rules_root, runtime_root  # noqa: E402
SECRET_GUARD = runtime_root(ROOT) / "secret_guard.py"
GIT_HOOKS = runtime_root(ROOT) / "git_hooks.py"
BOUNDARY = rules_root(ROOT) / "operation_boundary.py"
SURFACES = runtime_root(ROOT) / "hook_surfaces.py"
APPROVE = runtime_root(ROOT) / "force_push_approve.py"


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _git(cwd: Path, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    merged_env = dict(os.environ if env is None else env)
    merged_env.setdefault("GIT_AUTHOR_NAME", "Tester")
    merged_env.setdefault("GIT_AUTHOR_EMAIL", "tester@example.com")
    merged_env.setdefault("GIT_COMMITTER_NAME", "Tester")
    merged_env.setdefault("GIT_COMMITTER_EMAIL", "tester@example.com")
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, env=merged_env, check=False, )


class ForcePushGitHook493Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.git_hooks = _load(GIT_HOOKS, "ce_git_hooks_493")
        cls.boundary = _load(BOUNDARY, "ce_boundary_493")
        cls.surfaces = _load(SURFACES, "ce_surfaces_493")
        cls.approve = _load(APPROVE, "ce_approve_493")

    def _setup_repo_with_remote(self) -> tuple[Path, Path, Path]:
        td = tempfile.TemporaryDirectory(prefix="ce-493-")
        self.addCleanup(td.cleanup)
        base = Path(td.name)
        remote = base / "remote.git"
        repo = base / "repo"
        wt = base / "wt"
        self.assertEqual(0, _git(base, "init", "--bare", str(remote)).returncode)
        self.assertEqual(0, _git(base, "init", "-b", "main", str(repo)).returncode)
        (repo / "a.txt").write_text("base\n", encoding="utf-8")
        self.assertEqual(0, _git(repo, "add", "a.txt").returncode)
        self.assertEqual(0, _git(repo, "commit", "-m", "init").returncode)
        self.assertEqual(0, _git(repo, "remote", "add", "origin", str(remote)).returncode)
        self.assertEqual(0, _git(repo, "push", "-u", "origin", "main").returncode)
        self.assertEqual(0, _git(repo, "checkout", "-b", "feature").returncode)
        (repo / "a.txt").write_text("feature v1\n", encoding="utf-8")
        self.assertEqual(0, _git(repo, "commit", "-am", "feat 1").returncode)
        self.assertEqual(0, _git(repo, "push", "-u", "origin", "feature").returncode)
        prev = os.environ.get("CHAOS_ENGINE_SECRET_GUARD")
        os.environ["CHAOS_ENGINE_SECRET_GUARD"] = "1"
        if prev is None:
            self.addCleanup(os.environ.pop, "CHAOS_ENGINE_SECRET_GUARD", None)
        else:
            self.addCleanup(os.environ.__setitem__, "CHAOS_ENGINE_SECRET_GUARD", prev)
        res = self.git_hooks.install_secret_guard(repo, SECRET_GUARD)
        self.assertEqual("installed", res["status"])
        self.assertEqual(0, _git(repo, "worktree", "add", "-b", "wt-feat", str(wt), "feature").returncode)
        self.assertEqual(0, _git(wt, "push", "-u", "origin", "wt-feat").returncode)
        return repo, wt, remote

    def test_force_variants_blocked_by_git_hook_and_worktree_inherits(self) -> None:
        repo, wt, _ = self._setup_repo_with_remote()
        # Normal fast-forward push succeeds.
        (repo / "a.txt").write_text("feature v2\n", encoding="utf-8")
        self.assertEqual(0, _git(repo, "commit", "-am", "feat 2").returncode)
        ff = _git(repo, "push", "origin", "feature")
        self.assertEqual(0, ff.returncode, ff.stderr)

        # Amend so remote history diverges; every force variant is blocked by pre-push.
        (repo / "a.txt").write_text("feature v2 amended\n", encoding="utf-8")
        self.assertEqual(0, _git(repo, "commit", "--amend", "-am", "feat 2 amended").returncode)
        for flags in (
            ["push", "--force", "origin", "feature"],
            ["push", "-f", "origin", "feature"],
            ["push", "--force-with-lease", "origin", "feature"],
            ["push", "--force-if-includes", "--force-with-lease", "origin", "feature"],
            ["push", "origin", "+HEAD:refs/heads/feature"],
        ):
            with self.subTest(flags=flags):
                blocked = _git(repo, *flags)
                self.assertNotEqual(0, blocked.returncode)
                self.assertIn("force-push-without-approval", blocked.stderr)

        # Linked worktree inherits core.hooksPath and also blocks force push after amend.
        (wt / "a.txt").write_text("wt amended\n", encoding="utf-8")
        self.assertEqual(0, _git(wt, "commit", "--amend", "-am", "wt amended").returncode)
        wt_blocked = _git(wt, "push", "--force-with-lease", "origin", "wt-feat")
        self.assertNotEqual(0, wt_blocked.returncode)
        self.assertIn("force-push-without-approval", wt_blocked.stderr)

    def test_one_shot_approval_allows_once_and_blocks_next(self) -> None:
        repo, _, _ = self._setup_repo_with_remote()
        (repo / "a.txt").write_text("amended 1\n", encoding="utf-8")
        self.assertEqual(0, _git(repo, "commit", "--amend", "-am", "amended 1").returncode)
        approval = repo / ".chaos-engine-state" / "force-push-approval.txt"
        approval.parent.mkdir(parents=True, exist_ok=True)
        approval.write_text("git push --force-with-lease origin feature\n", encoding="utf-8")
        first = _git(repo, "push", "--force-with-lease", "origin", "feature")
        self.assertEqual(0, first.returncode, first.stderr)
        # Second unapproved force push must block again.
        (repo / "a.txt").write_text("amended 2\n", encoding="utf-8")
        self.assertEqual(0, _git(repo, "commit", "--amend", "-am", "amended 2").returncode)
        second = _git(repo, "push", "--force-with-lease", "origin", "feature")
        self.assertNotEqual(0, second.returncode)
        self.assertIn("force-push-without-approval", second.stderr)

    def test_pretooluse_approval_bridge_allows_git_pre_push(self) -> None:
        repo, _, _ = self._setup_repo_with_remote()
        (repo / "a.txt").write_text("bridge amended\n", encoding="utf-8")
        self.assertEqual(0, _git(repo, "commit", "--amend", "-am", "bridge amended").returncode)
        approval = repo / ".chaos-engine-state" / "force-push-approval.txt"
        approval.parent.mkdir(parents=True, exist_ok=True)
        cmd = "git push --force-with-lease origin feature"
        approval.write_text(cmd + "\n", encoding="utf-8")
        # Simulate hooked host PreToolUse consuming force-push-approval.txt first.
        self.assertIsNone(self.boundary.force_push_block(repo, cmd))
        # The immediately following git push must still pass pre-push via bridge token.
        pushed = _git(repo, "push", "--force-with-lease", "origin", "feature")
        self.assertEqual(0, pushed.returncode, pushed.stderr)

    def test_force_push_approve_appends_without_overwriting_and_dedupes(self) -> None:
        repo, _, _ = self._setup_repo_with_remote()
        approval = repo / ".chaos-engine-state" / "force-push-approval.txt"
        cmd1 = "git push --force-with-lease origin feature"
        cmd2 = "git push --force origin main"
        prev_cwd = os.getcwd()
        self.addCleanup(os.chdir, prev_cwd)
        os.chdir(repo)
        self.assertEqual(0, self.approve.main(["--", cmd1]))
        self.assertEqual(0, self.approve.main(["--", cmd2]))
        self.assertEqual(0, self.approve.main(["--", cmd1]))
        content = approval.read_text(encoding="utf-8")
        lines = [ln for ln in content.splitlines() if ln.strip()]
        self.assertIn(cmd1, lines)
        self.assertIn(cmd2, lines)
        self.assertEqual(lines.count(cmd1), 1)
        self.assertEqual(lines.count(cmd2), 1)

    def test_second_evaluator_in_same_attempt_still_allows_and_git_push_consumes(self) -> None:
        repo, _, _ = self._setup_repo_with_remote()
        (repo / "a.txt").write_text("before 1\n", encoding="utf-8")
        self.assertEqual(0, _git(repo, "commit", "--amend", "-am", "before 1").returncode)
        approval_dir = repo / ".chaos-engine-state"
        approval_dir.mkdir(parents=True, exist_ok=True)
        approval = approval_dir / "force-push-approval.txt"
        cmd = "git push --force-with-lease origin feature"
        approval.write_text(cmd + "\n", encoding="utf-8")
        self.assertIsNone(self.boundary.force_push_block(repo, cmd))
        self.assertIsNone(self.boundary.force_push_block(repo, cmd))
        pushed = _git(repo, "push", "--force-with-lease", "origin", "feature")
        self.assertEqual(0, pushed.returncode, pushed.stderr)
        (repo / "a.txt").write_text("after 1\n", encoding="utf-8")
        self.assertEqual(0, _git(repo, "commit", "--amend", "-am", "after 1").returncode)
        pushed2 = _git(repo, "push", "--force-with-lease", "origin", "feature")
        self.assertNotEqual(0, pushed2.returncode)
        self.assertIn("force-push-without-approval", pushed2.stderr)
        self.assertEqual("force-push-without-approval", self.boundary.force_push_block(repo, cmd))

    def test_parser_blocks_force_if_includes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            self.assertEqual("force-push-without-approval", self.boundary.force_push_block(Path(td), "git push --force-if-includes origin feat"), )

    def test_opencode_shell_create_before_throws_on_deny(self) -> None:
        node = shutil.which("node")
        if node is None:
            self.skipTest("node is required")
        source = self.surfaces.opencode_plugin_source()
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "package.json").write_text('{"type":"module"}\n', encoding="utf-8")
            (root / "plugin.js").write_text(source, encoding="utf-8")
            stub = root / "node_modules" / "@opencode" / "plugin"
            stub.mkdir(parents=True)
            (stub / "package.json").write_text('{"type":"module","main":"index.js"}\n', encoding="utf-8")
            (stub / "index.js").write_text("export const Plugin = { define(d) { return d; } };\n", encoding="utf-8")
            hooks = root / ".chaos-engine" / "hooks"
            hooks.mkdir(parents=True)
            (hooks / "launch.py").write_text('import json, sys; print(json.dumps({"decision": "block", "reason": "force-push-without-approval"})); sys.exit(2)\n', encoding="utf-8", )
            driver = root / "driver.mjs"
            driver.write_text(
                'import plugin from "./plugin.js";\n'
                "const hooks = {};\n"
                "await plugin.setup({\n"
                "  location: { directory: process.cwd() },\n"
                "  session: { async hook() {} },\n"
                "  tool: { async hook() {} },\n"
                "  permission: { async hook() {} },\n"
                "  shell: { async hook(n, fn) { hooks[n] = fn; } },\n"
                "});\n"
                "await hooks['create.before']({ command: 'git push --force origin feat', input: {} });\n",
                encoding="utf-8",
            )
            res = subprocess.run([node, str(driver)], cwd=root, capture_output=True, text=True, env={**os.environ, "CE_OPENCODE_PYTHON": sys.executable}, check=False, timeout=15, )
            self.assertNotEqual(0, res.returncode)
            self.assertIn("force-push-without-approval", res.stderr)

    def test_scoped_approval_not_consumed_by_other_branch(self) -> None:
        repo, _, _ = self._setup_repo_with_remote()
        _git(repo, "checkout", "-b", "other")
        (repo / "a.txt").write_text("other v1\n", encoding="utf-8")
        self.assertEqual(0, _git(repo, "commit", "-am", "other 1").returncode)
        self.assertEqual(0, _git(repo, "push", "-u", "origin", "other").returncode)
        (repo / "a.txt").write_text("other amended\n", encoding="utf-8")
        self.assertEqual(0, _git(repo, "commit", "--amend", "-am", "other amended").returncode)
        approval = repo / ".chaos-engine-state" / "force-push-approval.txt"
        approval.parent.mkdir(parents=True, exist_ok=True)
        approval.write_text("git push --force-with-lease origin feature\n", encoding="utf-8")
        # Force push on `other` must NOT consume approval for `feature`.
        denied_other = _git(repo, "push", "--force-with-lease", "origin", "other")
        self.assertNotEqual(0, denied_other.returncode)
        self.assertIn("force-push-without-approval", denied_other.stderr)
        self.assertIn("feature", approval.read_text(encoding="utf-8"))

    def test_heredoc_and_flag_boundary_no_false_positive(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for allowed in (
                "git push --force-all-passes origin main",
                "git push --force-with-lease-custom origin main",
                "git push origin main && gh issue create --title 't' --body-file - <<'EOF'\ngit push --force origin main\nEOF\n",
                "gh pr comment 1 --body-file - <<'EOF'\ngit push --force-with-lease origin main\nEOF\n",
            ):
                self.assertIsNone(self.boundary.force_push_block(root, allowed), allowed)
            for blocked in (
                "git push --force origin main",
                "git push --force-with-lease=refs/heads/main origin main",
                "gh issue create --title 't' --body-file - <<EOF\n$(git push --force origin main)\nEOF\n",
            ):
                self.assertEqual("force-push-without-approval", self.boundary.force_push_block(root, blocked), blocked)



if __name__ == "__main__":
    unittest.main()
