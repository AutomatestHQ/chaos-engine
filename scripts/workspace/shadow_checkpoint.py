"""Opt-in shadow-git checkpoints with external GIT_DIR and symlink rejection."""
from __future__ import annotations
import fcntl, os, subprocess, time
from pathlib import Path

class ShadowError(ValueError):
    pass

def _git(git_dir: Path, work: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["GIT_DIR"] = str(git_dir)
    env["GIT_WORK_TREE"] = str(work)
    return subprocess.run(
        ["git", "-c", "core.hooksPath=/dev/null", "-c", "protocol.allow=never", *args],
        cwd=work, env=env, text=True, capture_output=True, check=False,
    )

def _reject_symlinks(work: Path) -> None:
    for path in work.rglob("*"):
        if path.is_symlink():
            raise ShadowError(f"symlink rejected: {path}")

def create(work: Path, state: Path, message: str = "checkpoint") -> str:
    work, state = Path(work), Path(state)
    _reject_symlinks(work)
    state.mkdir(parents=True, exist_ok=True)
    os.chmod(state, 0o700)
    git_dir = state / "shadow.git"
    lock_path = state / "lock"
    with open(lock_path, "a+", encoding="utf-8") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        if not git_dir.exists():
            subprocess.run(["git", "init", "--bare", str(git_dir)], check=True, capture_output=True)
        _git(git_dir, work, "add", "-A", "--", ":(literal).")
        _git(git_dir, work, "-c", "user.email=ce@local", "-c", "user.name=ce", "commit", "--allow-empty", "-m", message)
        sha = _git(git_dir, work, "rev-parse", "HEAD").stdout.strip()
        _git(git_dir, work, "update-ref", f"refs/snapshots/{sha}", sha)
        prune(work, state)
        return _git(git_dir, work, "rev-parse", "HEAD").stdout.strip()

def diff(work: Path, state: Path, sha: str) -> str:
    return _git(Path(state) / "shadow.git", Path(work), "diff", sha).stdout

def restore(work: Path, state: Path, sha: str) -> None:
    _reject_symlinks(Path(work))
    git_dir = Path(state) / "shadow.git"
    refs = _git(git_dir, Path(work), "for-each-ref", "--format=%(objectname)", "refs/snapshots").stdout.split()
    if sha not in refs:
        raise ShadowError(f"snapshot missing: {sha}")
    proc = _git(git_dir, Path(work), "checkout", sha, "--", ":(literal).")
    if proc.returncode:
        raise ShadowError(proc.stderr)

def prune(work: Path, state: Path, max_snaps: int = 500, max_days: int = 30) -> None:
    git_dir = Path(state) / "shadow.git"
    work = Path(work)
    log = _git(git_dir, work, "log", "--format=%H %ct").stdout.splitlines()
    cutoff = time.time() - max_days * 86400
    keep = []
    for line in log:
        sha, ts = line.split()
        if len(keep) < max_snaps and int(ts) >= cutoff:
            keep.append(sha)
    keep_set = set(keep)
    refs = _git(git_dir, work, "for-each-ref", "--format=%(refname) %(objectname)", "refs/snapshots").stdout.splitlines()
    for line in refs:
        ref, sha = line.split()
        if sha not in keep_set:
            _git(git_dir, work, "update-ref", "-d", ref)
    if log and keep and len(keep) < len(log):
        parent = ""
        rewritten = []
        for old in reversed(keep):
            tree = _git(git_dir, work, "rev-parse", f"{old}^{{tree}}").stdout.strip()
            message = _git(git_dir, work, "log", "-1", "--format=%s", old).stdout.strip() or "checkpoint"
            args = ["-c", "user.email=ce@local", "-c", "user.name=ce", "commit-tree", tree, "-m", message]
            if parent:
                args.extend(["-p", parent])
            parent = _git(git_dir, work, *args).stdout.strip()
            if parent:
                rewritten.append(parent)
        if parent:
            _git(git_dir, work, "update-ref", "HEAD", parent)
            for line in _git(git_dir, work, "for-each-ref", "--format=%(refname)", "refs/snapshots").stdout.splitlines():
                _git(git_dir, work, "update-ref", "-d", line.strip())
            for sha in rewritten:
                _git(git_dir, work, "update-ref", f"refs/snapshots/{sha}", sha)
        _git(git_dir, work, "reflog", "expire", "--expire=now", "--all")
        _git(git_dir, work, "gc", "--prune=now")

