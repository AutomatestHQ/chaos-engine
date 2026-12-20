"""Git wrapper for hub cache + proposal push + PR opening (REQ-6/7). Timeout 10s."""
from __future__ import annotations
import os
import secrets
import shutil
import subprocess  # nosec B404 - fixed git argv, no shell
import time
from pathlib import Path
from runtime.org_lessons_parts.config import HubConfig, url_matches
from runtime.org_lessons_parts.constants import GIT_TIMEOUT, RENAME_RETRIES
class GitError(RuntimeError):
    """A git subprocess failed. Message never includes captured output."""
class Offline(GitError):
    """Network failure / timeout / needs-auth. Keep last good pack."""
class NeedsAuth(Offline):
    """Authentication/authorization required. Outbox + needs-auth."""
class RemoteMismatch(GitError):
    """Remote URL differs from org-hub.json url. Refuse."""
class SignatureError(GitError):
    """requireSigned and verify-tag/verify-commit failed."""
def git_executable() -> str:
    found = shutil.which("git")
    if not found:
        raise GitError("git is not on PATH")
    return found
def run_git(cwd: Path, *args: str, timeout: int = GIT_TIMEOUT, check: bool = True, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    """Run git; never echo captured output. Timeout -> Offline."""
    argv = [git_executable(), "-C", str(cwd), *args]
    try:
        completed = subprocess.run(  # nosec B603 - fixed git argv, no shell
            argv,
            capture_output=True,
            timeout=timeout,
            check=False,
            env=env,
        )
    except subprocess.TimeoutExpired as error:
        raise Offline("git timeout") from error
    except OSError as error:
        raise Offline("git failed to start") from error
    if check and completed.returncode != 0:
        raise GitError(f"git {args[0] if args else ''} exited {completed.returncode}")
    return completed
def _is_auth_failure(stderr: bytes) -> bool:
    text = stderr.decode("utf-8", errors="replace").lower()
    needles = (
        "authentication",
        "authoriz",
        "permission denied",
        "could not read username",
        "could not read password",
        "terminal prompts disabled",
        "403",
        "401",
        "invalid username or password",
        "access denied",
        "repository not found",
        "needs-auth",
    )
    return any(needle in text for needle in needles)
def fetch_origin(cwd: Path, branch: str, timeout: int = GIT_TIMEOUT) -> None:
    """Fetch branch + tags. Network/timeout/auth -> Offline/NeedsAuth."""
    env = dict(os.environ)
    env.setdefault("GIT_TERMINAL_PROMPT", "0")
    try:
        completed = subprocess.run(  # nosec B603
            [git_executable(), "-C", str(cwd), "fetch", "origin", branch, "--tags", "--force"],
            capture_output=True,
            timeout=timeout,
            check=False,
            env=env,
        )
    except subprocess.TimeoutExpired as error:
        raise Offline("git fetch timeout") from error
    except OSError as error:
        raise Offline("git fetch failed to start") from error
    if completed.returncode != 0:
        if _is_auth_failure(completed.stderr):
            raise NeedsAuth("git fetch needs-auth")
        raise Offline("git fetch failed")
def remote_url(cwd: Path, remote: str = "origin") -> str:
    completed = run_git(cwd, "remote", "get-url", remote, check=False)
    if completed.returncode != 0:
        return ""
    return completed.stdout.decode("utf-8", errors="replace").strip()
def check_remote_url(cwd: Path, cfg: HubConfig) -> None:
    """Refuse any remote whose URL differs from org-hub.json url."""
    current = remote_url(cwd)
    if not current:
        raise RemoteMismatch("no origin remote")
    if not url_matches(cfg, current):
        raise RemoteMismatch("remote url differs from org-hub.json url")
def clone(url: str, dest: Path, timeout: int = GIT_TIMEOUT) -> None:
    env = dict(os.environ)
    env.setdefault("GIT_TERMINAL_PROMPT", "0")
    try:
        completed = subprocess.run(  # nosec B603
            [git_executable(), "clone", "--no-checkout", url, str(dest)],
            capture_output=True,
            timeout=timeout,
            check=False,
            env=env,
        )
    except subprocess.TimeoutExpired as error:
        raise Offline("git clone timeout") from error
    except OSError as error:
        raise Offline("git clone failed to start") from error
    if completed.returncode != 0:
        if _is_auth_failure(completed.stderr):
            raise NeedsAuth("git clone needs-auth")
        raise Offline("git clone failed")
def cache_root(project: Path, hub_id: str) -> Path:
    return Path(project) / ".chaos-engine-state" / "org-hub" / "cache" / hub_id
def state_root(project: Path) -> Path:
    return Path(project) / ".chaos-engine-state" / "org-hub"
def ensure_cache(project: Path, cfg: HubConfig, *, timeout: int = GIT_TIMEOUT) -> Path:
    """Clone or reuse hub cache. Refuses remote URL mismatch. No credential files."""
    cache = cache_root(project, cfg.hubId)
    if (cache / ".git").exists():
        check_remote_url(cache, cfg)
        fetch_origin(cache, cfg.branch, timeout=timeout)
        return cache
    if cache.exists():
        shutil.rmtree(cache, ignore_errors=True)
    cache.parent.mkdir(parents=True, exist_ok=True)
    try:
        clone(cfg.url, cache, timeout=timeout)
    except Offline:
        # remove partial clone
        shutil.rmtree(cache, ignore_errors=True)
        raise
    # point origin at exactly the configured URL; never write a credential file
    run_git(cache, "remote", "set-url", "origin", cfg.url, check=False)
    check_remote_url(cache, cfg)
    fetch_origin(cache, cfg.branch, timeout=timeout)
    return cache
def read_ref(cache: Path, ref: str, path: str) -> str | None:
    completed = run_git(cache, "show", f"{ref}:{path}", check=False)
    if completed.returncode != 0:
        return None
    return completed.stdout.decode("utf-8", errors="replace")
def list_tree(cache: Path, ref: str) -> list[str]:
    completed = run_git(cache, "ls-tree", "-r", "--name-only", ref, check=False)
    if completed.returncode != 0:
        return []
    return [line.strip() for line in completed.stdout.decode("utf-8", errors="replace").splitlines() if line.strip()]
def pack_ref(cache: Path, cfg: HubConfig) -> str:
    """Resolve packRef. ``latest-tag`` -> newest version tag; else explicit; fallback branch."""
    wanted = cfg.packRef
    if wanted != "latest-tag":
        return wanted
    completed = run_git(cache, "tag", "--sort=-v:refname", check=False)
    tags = [line.strip() for line in completed.stdout.decode("utf-8", errors="replace").splitlines() if line.strip()]
    if tags:
        return tags[0]
    # no tags: use origin/<branch> then <branch>
    for candidate in (f"origin/{cfg.branch}", cfg.branch, "origin/main", "main"):
        check = run_git(cache, "rev-parse", "--verify", candidate, check=False)
        if check.returncode == 0:
            return candidate
    return cfg.branch
def verify_signed(cache: Path, ref: str) -> None:
    """requireSigned: git verify-tag or git verify-commit must pass."""
    env = dict(os.environ)
    tag = run_git(cache, "verify-tag", ref, check=False, env=env)
    if tag.returncode == 0:
        return
    commit = run_git(cache, "verify-commit", ref, check=False, env=env)
    if commit.returncode == 0:
        return
    raise SignatureError("signature verification failed")
def resolve_commit(cache: Path, ref: str) -> str:
    completed = run_git(cache, "rev-parse", f"{ref}^{{commit}}", check=False)
    if completed.returncode != 0:
        return ""
    return completed.stdout.decode("utf-8", errors="replace").strip()
def install_id(project: Path) -> str:
    """Persistent per-machine-install id. Never a credential. Hash8 used in branch."""
    root = state_root(project)
    path = root / "install-id"
    if path.is_file():
        try:
            value = path.read_text(encoding="utf-8").strip()
            if value:
                return value
        except OSError:
            pass
    value = secrets.token_hex(8)
    root.mkdir(parents=True, exist_ok=True)
    path.write_text(value + "\n", encoding="utf-8")
    return value
def install_hash8(project: Path) -> str:
    import hashlib
    return hashlib.sha256(install_id(project).encode("utf-8")).hexdigest()[:8]
def rename_with_retry(src: Path, dst: Path, retries: int = RENAME_RETRIES) -> None:
    """Windows-safe rename with retry."""
    last_error: OSError | None = None
    for attempt in range(max(1, retries)):
        try:
            os.rename(src, dst)
            return
        except OSError as error:  # noqa: PERF203
            last_error = error
            time.sleep(0.05 * (attempt + 1))
    raise last_error if last_error else GitError("rename failed")
def push(cache: Path, branch: str, *, timeout: int = GIT_TIMEOUT) -> None:
    env = dict(os.environ)
    env.setdefault("GIT_TERMINAL_PROMPT", "0")
    try:
        completed = subprocess.run(  # nosec B603
            [git_executable(), "-C", str(cache), "push", "origin", f"{branch}:{branch}"],
            capture_output=True,
            timeout=timeout,
            check=False,
            env=env,
        )
    except subprocess.TimeoutExpired as error:
        raise Offline("git push timeout") from error
    except OSError as error:
        raise Offline("git push failed to start") from error
    if completed.returncode != 0:
        if _is_auth_failure(completed.stderr):
            raise NeedsAuth("git push needs-auth")
        raise Offline("git push failed")
def branch_exists(cache: Path, branch: str) -> bool:
    remote = run_git(cache, "rev-parse", "--verify", f"refs/remotes/origin/{branch}", check=False)
    return remote.returncode == 0
def open_pull_request(cache: Path, branch: str, title: str, body: str, *, runner=None) -> dict:
    """Open PR/MR via gh / glab / az repos pr create if present; else compare URL.

    ``runner`` is mockable in tests: runner(argv) -> CompletedProcess-like.
    """
    from runtime.org_lessons_parts.config import safe_url, strip_userinfo
    base = remote_url(cache) or ""
    which = shutil.which
    run = runner or (lambda argv: subprocess.run(argv, capture_output=True, text=True, check=False, timeout=GIT_TIMEOUT, cwd=str(cache)))
    url_safe = safe_url(base)
    repo_web = url_safe.removesuffix(".git").rstrip("/")
    if url_safe.startswith("git@"):
        host, _, rest = url_safe.partition("@")[2].partition(":")
        repo_web = f"https://{host}/{rest}".removesuffix(".git").rstrip("/")
    compare_url = f"{repo_web}/compare/{branch}"
    try:
        if which("gh"):
            completed = run(["gh", "pr", "create", "--head", branch, "--title", title, "--body", body])
            if getattr(completed, "returncode", 1) == 0:
                lines = [line for line in str(getattr(completed, "stdout", "") or "").splitlines() if line.strip()]
                return {"opened": True, "tool": "gh", "url": strip_userinfo(lines[-1]) if lines else "", "compareUrl": compare_url}
        elif which("glab"):
            completed = run(["glab", "mr", "create", "--source-branch", branch, "--title", title, "--description", body, "--yes"])
            if getattr(completed, "returncode", 1) == 0:
                lines = [line for line in str(getattr(completed, "stdout", "") or "").splitlines() if line.strip()]
                return {"opened": True, "tool": "glab", "url": strip_userinfo(lines[-1]) if lines else "", "compareUrl": compare_url}
        elif which("az"):
            completed = run(["az", "repos", "pr", "create", "--source-branch", branch, "--title", title, "--description", body])
            if getattr(completed, "returncode", 1) == 0:
                lines = [line for line in str(getattr(completed, "stdout", "") or "").splitlines() if line.strip()]
                return {"opened": True, "tool": "az", "url": strip_userinfo(lines[-1]) if lines else "", "compareUrl": compare_url}
    except (OSError, subprocess.TimeoutExpired):
        pass
    return {"opened": False, "tool": "", "url": "", "compareUrl": compare_url}
