"""#562: pre-commit and pre-push must not exec a command named colon."""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess  # nosec B404 - runs sh and git in temp repos only
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import runtime_root  # noqa: E402

GIT_HOOKS = runtime_root(ROOT) / "git_hooks.py"
GIT = shutil.which("git") or "git"
SH = shutil.which("sh") or "sh"
MISSING = "ChaosEngine hook: python3 or python not found"
_TOOLS = ("git", "sed", "tr", "dirname", "cat", "rm", "mktemp")

def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module

class GitHooksWindows562Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.git_hooks = _load(GIT_HOOKS, "ce_git_hooks_562")

    def _repo(self) -> Path:
        td = tempfile.TemporaryDirectory(prefix="ce-562-")
        self.addCleanup(td.cleanup)
        repo = Path(td.name) / "repo"
        repo.mkdir()
        env = dict(os.environ)
        for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
            env.pop(key, None)
        subprocess.run(  # nosec B603
            [GIT, "init", "-q", "-b", "main"],
            cwd=repo,
            env=env,
            check=True,
            capture_output=True,
            text=True,
        )
        return repo

    def _env(self, repo: Path, *, windir: str | None, path: str | None = None) -> dict[str, str]:
        env = dict(os.environ)
        for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
            env.pop(key, None)
        env["PATH"] = path if path is not None else os.environ.get("PATH", "")
        if windir is None:
            env.pop("WINDIR", None)
        else:
            env["WINDIR"] = windir
        env["HOME"] = str(repo)
        return env

    def _path_without_python(self, repo: Path) -> str:
        bindir = repo.parent / "bin"
        bindir.mkdir()
        for name in _TOOLS:
            found = shutil.which(name)
            self.assertIsNotNone(found, name)
            os.symlink(found, bindir / name)
        return str(bindir)

    def _write(self, repo: Path, name: str, text: str) -> Path:
        path = repo / name
        path.write_text(text, encoding="utf-8", newline="\n")
        path.chmod(0o755)
        return path

    def _run(self, repo: Path, hook: Path, env: dict[str, str], stdin: str = "") -> subprocess.CompletedProcess[str]:
        return subprocess.run(  # nosec B603
            [SH, str(hook)],
            cwd=repo,
            env=env,
            input=stdin,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_rendered_hooks_keep_lf_and_drop_colon_pattern(self) -> None:
        expected = {"pre-commit": '"$PY" "$(dirname "$0")/secret_guard.py" --staged || exit 1', "pre-push": '"$PY" "$(dirname "$0")/secret_guard.py" --push || exit 1', }
        for name, invocation in expected.items():
            text = self.git_hooks.hook_text(name)
            self.assertNotIn("\r", text)
            self.assertNotIn("?:*", text)
            self.assertIn("[A-Za-z]:*", text)
            self.assertIn(invocation, text)
            path = self._write(self._repo(), name, text)
            syntax = subprocess.run(  # nosec B603
                [SH, "-n", str(path)], capture_output=True, text=True, check=False
            )
            self.assertEqual(0, syntax.returncode, msg=syntax.stderr)

    def test_absent_python_is_a_message_not_a_colon_command(self) -> None:
        repo = self._repo()
        path = self._path_without_python(repo)
        for name in ("pre-commit", "pre-push"):
            hook = self._write(repo, name, self.git_hooks.hook_text(name))
            for windir in (None, r"C:\Windows"):
                with self.subTest(hook=name, windir=windir):
                    result = self._run(repo, hook, self._env(repo, windir=windir, path=path))
                    output = result.stdout + result.stderr
                    self.assertEqual(1, result.returncode, msg=output)
                    self.assertIn(MISSING, result.stderr)
                    self.assertNotIn("command not found", output)
                    self.assertNotIn(": Permission denied", output)

    def test_present_python_keeps_secret_guard_arguments(self) -> None:
        repo = self._repo()
        guard = repo / "secret_guard.py"
        guard.write_text("import sys\nprint(' '.join(sys.argv[1:]))\nraise SystemExit(0)\n", encoding="utf-8", newline="\n", )
        expected = {"pre-commit": "--staged", "pre-push": "--push"}
        for name, flag in expected.items():
            hook = self._write(repo, name, self.git_hooks.hook_text(name))
            for windir in (None, r"C:\Windows"):
                with self.subTest(hook=name, windir=windir):
                    result = self._run(repo, hook, self._env(repo, windir=windir), stdin="refs/heads/topic\n", )
                    output = result.stdout + result.stderr
                    self.assertEqual(0, result.returncode, msg=output)
                    self.assertIn(flag, result.stdout)
                    self.assertNotIn("command not found", output)
