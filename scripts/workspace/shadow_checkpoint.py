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
        prune(work, state)
        return sha

def diff(work: Path, state: Path, sha: str) -> str:
    return _git(Path(state) / "shadow.git", Path(work), "diff", sha).stdout

def restore(work: Path, state: Path, sha: str) -> None:
    _reject_symlinks(Path(work))
    proc = _git(Path(state) / "shadow.git", Path(work), "checkout", sha, "--", ":(literal).")
    if proc.returncode:
        raise ShadowError(proc.stderr)

def prune(work: Path, state: Path, max_snaps: int = 500, max_days: int = 30) -> None:
    git_dir = Path(state) / "shadow.git"
    log = _git(git_dir, Path(work), "log", "--format=%H %ct").stdout.splitlines()
    cutoff = time.time() - max_days * 86400
    keep = []
    for line in log:
        sha, ts = line.split()
        if len(keep) < max_snaps and int(ts) >= cutoff:
            keep.append(sha)
    if log and keep:
        _git(git_dir, Path(work), "update-ref", "refs/heads/pruned", keep[-1])
