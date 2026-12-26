"""Five-tier ChaosEngine version resolution. Stdlib only."""
from __future__ import annotations
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import urllib.parse
import urllib.request
from pathlib import Path
from typing import NamedTuple
_COMMIT_VERSION_RE = re.compile(r"^[1-9]\d*\.\d{8}\.\d+$")
_DERIVED_VERSION_ENV = "CHAOS_ENGINE_DERIVED_VERSION"
_DEFAULT_REPOSITORY = "AutomatestHQ/chaos-engine"
class VersionResolution(NamedTuple):
    version: str
    source: str
    is_fallback: bool
def valid_commit_version(value: object) -> bool:
    if not isinstance(value, str):
        return False
    if _COMMIT_VERSION_RE.fullmatch(value.strip()) is None:
        return False
    text = value.strip().split(".")
    try:
        dt.date(int(text[1][:4]), int(text[1][4:6]), int(text[1][6:8]))
    except ValueError:
        return False
    return True
def format_display_version(res: VersionResolution) -> str:
    if res.is_fallback:
        return f"{res.version} (offline-fallback)"
    return res.version
def _git(root: Path, *arguments: str) -> tuple[int, str]:
    git = shutil.which("git")
    if git is None:
        return 127, ""
    try:
        completed = subprocess.run(
            [git, "-C", str(root), *arguments],
            capture_output=True,
            text=True,
            check=False,
            env={**os.environ, "TZ": "UTC"},
            timeout=15,
        )
    except (OSError, subprocess.TimeoutExpired):
        return 1, ""
    return completed.returncode, (completed.stdout or "").strip()
def _directory_is_git_root(root: Path) -> bool:
    status, shown = _git(root, "rev-parse", "--show-toplevel")
    if status != 0 or not shown:
        return False
    try:
        return Path(shown).resolve() == Path(root).resolve()
    except OSError:
        return False
def _repo_is_shallow(root: Path) -> bool:
    git_path = Path(root) / ".git"
    try:
        if git_path.is_dir():
            return (git_path / "shallow").is_file()
        if git_path.is_file():
            line = git_path.read_text(encoding="utf-8").strip()
            if not line.startswith("gitdir:"):
                return False
            raw = Path(line.split(":", 1)[1].strip())
            git_dir = raw if raw.is_absolute() else (Path(root) / raw).resolve()
            return (git_dir / "shallow").is_file()
    except OSError:
        return False
    return False
def derive_commit_version(root: Path, *, major: int = 2, ref: str = "HEAD") -> str:
    if major < 1 or not isinstance(ref, str) or ref.startswith("-"):
        raise ValueError("invalid major or ref")
    if shutil.which("git") is None:
        raise ValueError("git is unavailable")
    status, shallow = _git(root, "rev-parse", "--is-shallow-repository")
    if status == 0 and shallow == "true":
        raise ValueError("shallow checkout has no reliable first-parent history")
    status, shown = _git(root, "show", "-s", "--format=%ct", ref)
    if status != 0 or not shown:
        raise ValueError("git show failed for the requested ref")
    target_day = f"{dt.datetime.fromtimestamp(int(shown), dt.timezone.utc):%Y%m%d}"
    status, log = _git(root, "log", "--first-parent", "--format=%ct", ref)
    if status != 0:
        raise ValueError("git log failed for the requested ref")
    same_day = 0
    for line in log.splitlines():
        if not line.strip():
            continue
        day = f"{dt.datetime.fromtimestamp(int(line.strip()), dt.timezone.utc):%Y%m%d}"
        if day < target_day:
            break
        if day == target_day:
            same_day += 1
    index = same_day - 1
    if index < 0:
        raise ValueError(f"no commit on {target_day} for {ref}")
    return f"{major}.{target_day}.{index}"
def _release_meta_stamp(root: Path) -> str:
    import stat as _stat
    for path in (Path(root) / "RELEASE_META.json", Path(root) / ".chaos-engine" / "RELEASE_META.json"):
        if path.is_symlink():
            continue
        fd = -1
        try:
            fd = os.open(str(path), os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
            st = os.fstat(fd)
            if not _stat.S_ISREG(st.st_mode) or st.st_size > 65536:
                continue
            raw = os.read(fd, 65537)
            if len(raw) > 65536:
                continue
            document = json.loads(raw.decode("utf-8"))
        except (OSError, UnicodeError, ValueError):
            continue
        finally:
            if fd >= 0:
                os.close(fd)
        if not isinstance(document, dict):
            continue
        version = document.get("version")
        meta_commit = str(document.get("commit") or "").strip().casefold()
        receipt = path.parent / "user-receipt.json"
        if receipt.exists() or receipt.is_symlink():
            if receipt.is_symlink() or not meta_commit: continue
            rfd = -1
            try:
                rfd = os.open(str(receipt), os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
                rst = os.fstat(rfd)
                if not _stat.S_ISREG(rst.st_mode) or rst.st_size > 65536: continue
                rraw = os.read(rfd, 65537)
                if len(rraw) > 65536: continue
                rdoc = json.loads(rraw.decode("utf-8"))
                rcommit = str(rdoc.get("commit") or "").strip().casefold() if isinstance(rdoc, dict) else ""
                if not rcommit or rcommit != meta_commit: continue
            except (OSError, UnicodeError, ValueError):
                continue
            finally:
                if rfd >= 0: os.close(rfd)
        if valid_commit_version(version):
            return str(version).strip()
    return ""
def _manifest_stamp(root: Path) -> str:
    for path in (Path(root) / "manifest.json", Path(root) / ".chaos-engine" / "manifest.json"):
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, ValueError):
            continue
        source = document.get("source") if isinstance(document, dict) else None
        version = source.get("version") if isinstance(source, dict) else None
        if valid_commit_version(version):
            return str(version).strip()
    return ""
def _version_file(root: Path) -> str:
    for relative in ("VERSION", ".chaos-engine/VERSION", "chaos-engine/VERSION"):
        path = Path(root) / relative
        try:
            text = path.read_text(encoding="utf-8").strip().splitlines()[0].strip()
        except (OSError, IndexError):
            continue
        if text:
            return text
    return ""
def _iso_day(value: object) -> str | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        moment = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=dt.timezone.utc)
    return f"{moment.astimezone(dt.timezone.utc):%Y%m%d}"
def _commit_stamp(commit: object) -> str | None:
    if not isinstance(commit, dict):
        return None
    for role in ("committer", "author"):
        actor = commit.get(role)
        if isinstance(actor, dict) and isinstance(actor.get("date"), str) and actor.get("date"):
            return str(actor["date"])
    return None
def github_request_headers() -> dict[str, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "chaosengine-harness-installer",
    }
    token = (os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers
def _next_link(header: str) -> str:
    for part in header.split(","):
        if 'rel="next"' in part:
            url = part.split(";", 1)[0].strip().strip("<>")
            return url if url.startswith("https://api.github.com/") else ""
    return ""
def derive_remote_commit_version(
    repository: str = _DEFAULT_REPOSITORY,
    ref: str = "main",
    *,
    major: int = 2,
    fetcher=None,
) -> str | None:
    """GitHub first-parent index. Bearer only when GITHUB_TOKEN or GH_TOKEN is set."""
    if major < 1 or not repository or not ref or re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository) is None or ".." in repository:
        return None
    opener = urllib.request.urlopen if fetcher is None else fetcher
    headers = github_request_headers()
    def load(url: str) -> tuple[object, str]:
        request = urllib.request.Request(url, headers=headers)
        with opener(request, timeout=5) as response:
            payload = response.read(8 * 1024 * 1024)
            link = ""
            hdrs = getattr(response, "headers", None)
            if hdrs is not None:
                link = hdrs.get("Link") or hdrs.get("link") or ""
            if not link and callable(getattr(response, "getheader", None)):
                link = response.getheader("Link") or ""
        return json.loads(payload.decode("utf-8")), str(link)
    try:
        base = f"https://api.github.com/repos/{repository}"
        document, _ignored = load(f"{base}/commits/{urllib.parse.quote(ref, safe='')}")
        if not isinstance(document, dict):
            return None
        sha = document.get("sha")
        stamp = _commit_stamp(document.get("commit"))
        day = _iso_day(stamp)
        if not isinstance(sha, str) or day is None or not isinstance(stamp, str):
            return None
        start = dt.datetime(int(day[:4]), int(day[4:6]), int(day[6:8]), tzinfo=dt.timezone.utc)
        start = start - dt.timedelta(hours=24)
        since = f"{start:%Y-%m-%dT%H:%M:%SZ}"
        query = (
            f"since={urllib.parse.quote(since, safe=':-')}"
            f"&until={urllib.parse.quote(stamp, safe=':-')}"
            f"&sha={sha}&per_page=100"
        )
        url = f"{base}/commits?{query}"
        listing: list[object] = []
        count: int | None = None
        for _page in range(3):
            page, link = load(url)
            if not isinstance(page, list):
                return None
            listing.extend(page)
            count = _count_same_day(listing, sha, day)
            if count is not None:
                break
            url = _next_link(link)
            if not url:
                return None
        if count is None or count < 1:
            return None
        value = f"{major}.{day}.{count - 1}"
        return value if valid_commit_version(value) else None
    except Exception:
        return None
def _count_same_day(listing: list[object], sha: str, day: str) -> int | None:
    entries = [item for item in listing if isinstance(item, dict) and isinstance(item.get("sha"), str)]
    by_sha = {str(item["sha"]): item for item in entries}
    if sha not in by_sha or _iso_day(_commit_stamp(by_sha[sha].get("commit"))) != day:
        return None
    has_parents = any(isinstance(item.get("parents"), list) and item.get("parents") for item in entries)
    if not has_parents:
        return len([item for item in entries if _iso_day(_commit_stamp(item.get("commit"))) == day])
    count = 0
    current = sha
    seen: set[str] = set()
    while current and current not in seen:
        if current not in by_sha:
            return None if len(entries) >= 100 else count
        seen.add(current)
        item = by_sha[current]
        if _iso_day(_commit_stamp(item.get("commit"))) != day:
            break
        count += 1
        parents = item.get("parents")
        if isinstance(parents, list) and parents and isinstance(parents[0], dict):
            nxt = parents[0].get("sha")
            current = nxt if isinstance(nxt, str) else ""
        else:
            break
    return count
def resolve_version(
    root: Path,
    *,
    embedded_fallback: str = "",
    allow_remote: bool = False,
    fetcher=None,
) -> VersionResolution:
    """override, local git, manifest, remote GitHub, then offline fallback."""
    root = Path(root)
    override = (os.environ.get(_DERIVED_VERSION_ENV) or "").strip()
    if valid_commit_version(override):
        return VersionResolution(override, "override", False)
    if _directory_is_git_root(root) and not _repo_is_shallow(root):
        try:
            derived = derive_commit_version(root)
        except (ValueError, OSError, subprocess.TimeoutExpired):
            derived = ""
        if valid_commit_version(derived):
            return VersionResolution(derived, "local-git", False)
    stamped = _manifest_stamp(root)
    if stamped:
        return VersionResolution(stamped, "manifest", False)
    meta_ver = _release_meta_stamp(root)
    if meta_ver:
        return VersionResolution(meta_ver, "release-meta", False)
    if allow_remote and os.environ.get("CHAOS_ENGINE_OFFLINE") != "1":
        remote = derive_remote_commit_version(fetcher=fetcher)
        if remote:
            return VersionResolution(remote, "remote-github", False)
    static = _version_file(root)
    if static and static != "2.0.0" and not valid_commit_version(static):
        return VersionResolution(static, "legacy-pin", False)
    fallback = static or embedded_fallback
    return VersionResolution(fallback, "offline-fallback", True)
