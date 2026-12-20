"""Issue 455: a pass on a dirty checkout is not evidence about the commit."""

from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import ensure_import_path, runtime_root  # noqa: E402
ensure_import_path(ROOT)

def _load(name: str, relative: str):
    path = runtime_root(ROOT) / relative.split("/", 1)[1] if relative.startswith("runtime/") else ROOT / relative
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True, )

def _repo(path: Path) -> str:
    path.mkdir()
    _git(path, "init", "-b", "main")
    _git(path, "config", "user.email", "ce-test@example.com")
    _git(path, "config", "user.name", "ce-test")
    _git(path, "config", "commit.gpgsign", "false")
    _git(path, "config", "core.hooksPath", "/dev/null")
    (path / "tracked.txt").write_text("committed\n", encoding="utf-8")
    _git(path, "add", "tracked.txt")
    _git(path, "commit", "-m", "init")
    return _git(path, "rev-parse", "HEAD").stdout.strip()

def test_tracked_edit_or_untracked_file_refuses_the_pass(tmp_path: Path):
    repo = tmp_path / "parent"
    sha = _repo(repo)
    evidence = _load("clean_evidence_455", "runtime/clean_evidence.py")
    (repo / "tracked.txt").write_text("dirty\n", encoding="utf-8")
    tracked = evidence.accept_pass(repo, commit=sha)
    assert tracked["ok"] is False
    assert "tracked" in tracked["reason"]
    (repo / "tracked.txt").write_text("committed\n", encoding="utf-8")
    (repo / "only-parent.txt").write_text("secret\n", encoding="utf-8")
    untracked = evidence.accept_pass(repo, commit=sha)
    assert untracked["ok"] is False
    assert "untracked" in untracked["reason"]

def test_gitignored_file_hidden_from_porcelain_is_not_evidence(tmp_path: Path):
    repo = tmp_path / "parent"
    _repo(repo)
    (repo / ".gitignore").write_text("secret.log\n", encoding="utf-8")
    _git(repo, "add", ".gitignore")
    _git(repo, "commit", "-m", "ignore secret")
    sha = _git(repo, "rev-parse", "HEAD").stdout.strip()
    (repo / "secret.log").write_text("hidden\n", encoding="utf-8")
    hidden = subprocess.run(["git", "-C", str(repo), "status", "--porcelain"], check=True, capture_output=True, text=True, )
    assert "secret.log" not in hidden.stdout
    evidence = _load("clean_evidence_455_ignored", "runtime/clean_evidence.py")
    refused = evidence.accept_pass(repo, commit=sha)
    assert refused["ok"] is False
    assert "ignored" in refused["reason"]
    (repo / "secret.log").unlink()
    accepted = evidence.accept_pass(repo, commit=sha)
    assert accepted["ok"] is True
    assert accepted["commit"] == sha

def test_different_full_sha_is_not_the_commit(tmp_path: Path):
    repo = tmp_path / "parent"
    first = _repo(repo)
    (repo / "tracked.txt").write_text("next\n", encoding="utf-8")
    _git(repo, "add", "tracked.txt")
    _git(repo, "commit", "-m", "next")
    head = _git(repo, "rev-parse", "HEAD").stdout.strip()
    assert head != first
    assert len(head) == len(first)
    evidence = _load("clean_evidence_455_sha", "runtime/clean_evidence.py")
    refused = evidence.accept_pass(repo, commit=first)
    assert refused["ok"] is False
    assert refused["reason"] == "not the commit"
    accepted = evidence.accept_pass(repo, commit=head)
    assert accepted["ok"] is True
    assert accepted["commit"] == head

def test_clean_worktree_of_the_commit_accepts_the_pass(tmp_path: Path):
    repo = tmp_path / "parent"
    sha = _repo(repo)
    evidence = _load("clean_evidence_455_clean", "runtime/clean_evidence.py")
    accepted = evidence.accept_pass(repo, commit=sha)
    assert accepted["ok"] is True
    assert accepted["commit"] == sha
    assert accepted["reason"] == ""

def test_evidence_tree_from_sha_omits_parent_only_files(tmp_path: Path):
    repo = tmp_path / "parent"
    sha = _repo(repo)
    (repo / "tracked.txt").write_text("dirty\n", encoding="utf-8")
    (repo / "only-parent.txt").write_text("secret\n", encoding="utf-8")
    evidence = _load("clean_evidence_455_tree", "runtime/clean_evidence.py")
    worktree = evidence.evidence_worktree(repo, sha, tmp_path / "worktree")
    archive = evidence.evidence_worktree(repo, sha, tmp_path / "archive", archive=True)
    for dest in (worktree, archive):
        assert not (dest / "only-parent.txt").exists()
        assert (dest / "tracked.txt").read_text(encoding="utf-8") == "committed\n"
    accepted = evidence.accept_pass(worktree, commit=sha)
    assert accepted["ok"] is True
    assert accepted["commit"] == sha
    source = (runtime_root(ROOT) / "clean_evidence.py").read_text(encoding="utf-8")
    assert "copytree" not in source
    assert "shutil" not in source

def test_ledger_delegates_the_pass_and_leaves_finish_goal_alone(tmp_path: Path):
    repo = tmp_path / "parent"
    sha = _repo(repo)
    (repo / "only-parent.txt").write_text("secret\n", encoding="utf-8")
    ledger = _load("task_ledger_455", "runtime/task_ledger.py")
    marker = ledger.write_owner_finish_goal(tmp_path, active=True, source="/goal")
    refused = ledger.evidence_pass(repo, commit=sha)
    assert refused["ok"] is False
    assert "untracked" in refused["reason"]
    assert '"active": true' in marker.read_text(encoding="utf-8")
