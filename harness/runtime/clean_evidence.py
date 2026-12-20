"""A pass counts only on a clean worktree of the commit."""
from __future__ import annotations
import subprocess  # nosec B404 - fixed git and tar argv only.
from pathlib import Path
def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(  # nosec B603 B607 - fixed git argv.
            ["git", "-C", str(cwd), *args],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as exc:
        return subprocess.CompletedProcess(["git", "-C", str(cwd), *args], 127, "", str(exc))
def _porcelain(checkout: Path) -> tuple[list[str], list[str], list[str], str]:
    result = _git(checkout, "status", "--porcelain", "--ignored")
    if result.returncode != 0:
        message = (result.stderr or "git status failed").strip()
        return [], [], [], message or "git status failed"
    tracked: list[str] = []
    untracked: list[str] = []
    ignored: list[str] = []
    for line in result.stdout.splitlines():
        if not line.strip():
            continue
        path = line[3:].strip() if len(line) > 3 else line.strip()
        if line.startswith("??"):
            untracked.append(path)
        elif line.startswith("!!"):
            ignored.append(path)
        else:
            tracked.append(path)
    return tracked, untracked, ignored, ""
def _head(checkout: Path) -> str:
    result = _git(checkout, "rev-parse", "HEAD")
    if result.returncode != 0:
        return ""
    return result.stdout.strip()
def accept_pass(checkout: Path, commit: str = "") -> dict:
    """Refuse a tracked edit, an untracked file, or a gitignored file.

    A clean tree of the named commit passes. A different commit does not.
    """
    checkout = Path(checkout)
    tracked, untracked, ignored, error = _porcelain(checkout)
    if error:
        return {"ok": False, "reason": error, "commit": ""}
    reasons: list[str] = []
    if tracked:
        reasons.append("tracked edit: " + ", ".join(tracked))
    if untracked:
        reasons.append("untracked file: " + ", ".join(untracked))
    if ignored:
        reasons.append("ignored file: " + ", ".join(ignored))
    head = _head(checkout)
    if reasons:
        return {"ok": False, "reason": "; ".join(reasons), "commit": head}
    wanted = str(commit or "").strip()
    if wanted and head != wanted and not (len(wanted) >= 7 and head.startswith(wanted)):
        return {"ok": False, "reason": "not the commit", "commit": head}
    return {"ok": True, "reason": "", "commit": head}
def evidence_worktree(repo: Path, sha: str, dest: Path, archive: bool = False) -> Path:
    """Build dest from sha with git worktree add, or git archive. Never copy the parent."""
    repo = Path(repo)
    dest = Path(dest)
    revision = str(sha).strip()
    if not revision:
        raise ValueError("sha is required")
    if archive:
        return _archive(repo, revision, dest)
    if dest.exists():
        raise FileExistsError(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    result = _git(repo, "worktree", "add", "--detach", str(dest), revision)
    if result.returncode != 0:
        raise RuntimeError((result.stderr or "git worktree add failed").strip())
    return dest
def _archive(repo: Path, sha: str, dest: Path) -> Path:
    if dest.exists():
        raise FileExistsError(dest)
    dest.mkdir(parents=True)
    try:
        packed = subprocess.run(  # nosec B603 B607 - fixed git archive argv.
            ["git", "-C", str(repo), "archive", "--format=tar", sha],
            capture_output=True,
            check=False,
        )
    except OSError as exc:
        raise RuntimeError(f"git archive unavailable: {exc}") from exc
    if packed.returncode != 0:
        detail = packed.stderr.decode("utf-8", "replace").strip() or "git archive failed"
        raise RuntimeError(detail)
    try:
        extracted = subprocess.run(  # nosec B603 - fixed tar argv; archive bytes on stdin.
            ["tar", "-x", "-C", str(dest)],
            input=packed.stdout,
            capture_output=True,
            check=False,
        )
    except OSError as exc:
        raise RuntimeError(f"tar extract unavailable: {exc}") from exc
    if extracted.returncode != 0:
        detail = extracted.stderr.decode("utf-8", "replace").strip() or "tar extract failed"
        raise RuntimeError(detail)
    return dest
