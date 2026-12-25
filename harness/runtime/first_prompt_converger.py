"""O(1) version-stamped first-prompt worktree converger with git info/exclude isolation."""
from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import secrets
import subprocess
import sys
import time
from pathlib import Path

EXCLUDE_BEGIN = "# >>> chaos-engine-user-exclude >>>"
EXCLUDE_END = "# <<< chaos-engine-user-exclude <<<"
_DEFAULT_EXCLUDE_LINES = (
    ".chaos-engine-state/",
    ".chaos-engine-user/",
    ".chaos-engine-user-overlay/",
    ".shaft-mcp/",
    ".agents/skills/chaos-engine/",
    ".agents/skills/shaft-*/",
    ".claude/skills/chaos-engine/",
    ".claude/skills/shaft-*/",
    "custom-skills-index.json",
    "custom-skills-map.md",
)


def _load_sibling(name: str):
    expected = Path(__file__).resolve().with_name(f"{name}.py")
    if not expected.is_file():
        return None
    for try_insert in (False, True):
        if try_insert:
            rt_parent = str(Path(__file__).resolve().parents[1])
            if rt_parent not in sys.path:
                sys.path.insert(0, rt_parent)
        try:
            mod = __import__(f"runtime.{name}", fromlist=[name])
            mod_file = getattr(mod, "__file__", "")
            if mod_file and Path(mod_file).resolve() == expected:
                return mod
        except ImportError:
            pass
    try:
        from hooks import _part_loader
        return _part_loader.load_module(f"_ce_conv_{name}", expected, cache=True)
    except Exception:
        return None


def _is_link(path: Path) -> bool:
    try:
        if path.is_symlink():
            return True
        is_j = getattr(path, "is_junction", None)
        return bool(callable(is_j) and is_j())
    except OSError:
        return True


def _has_link_in_chain(path: Path, stop: Path | None = None) -> bool:
    cur = Path(os.path.abspath(str(path)))
    lim = Path(os.path.abspath(str(stop))) if stop is not None else None
    for _ in range(32):
        if lim is not None and cur == lim:
            return False
        if _is_link(cur):
            return True
        if cur.parent == cur:
            break
        cur = cur.parent
    return False


def _worktree_id(project: Path) -> str:
    norm = os.path.normcase(str(Path(project).resolve()))
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:16]


def _git_out(project: Path, *args: str) -> str:
    try:
        res = subprocess.run(
            ["git", "-C", str(project), *args],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=5, check=False,
        )
        return res.stdout.strip() if res.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _state_dir() -> Path:
    up = _load_sibling("user_paths")
    if up is not None and hasattr(up, "state_dir"):
        return Path(up.state_dir())
    override = os.environ.get("CHAOS_ENGINE_STATE_DIR", "").strip()
    if override:
        return Path(os.path.expandvars(os.path.expanduser(override)))
    return Path(os.path.expanduser("~")) / ".local" / "state" / "chaos-engine"


def _stamp_path(project: Path) -> Path:
    return _state_dir() / "worktrees" / _worktree_id(project) / "convergence-stamp.json"


def _atomic_write_text(path: Path, text: str, *, stop: Path | None = None) -> None:
    if _has_link_in_chain(path, stop):
        raise PermissionError(f"Refusing to write symlink/junction path: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    if _has_link_in_chain(path.parent, stop):
        raise PermissionError(f"Refusing symlink/junction parent: {path.parent}")
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}.{secrets.token_hex(6)}")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(str(tmp), flags, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise
    os.replace(tmp, path)


def _current_key(project: Path, *, version: str = "", commit: str = "") -> dict[str, str]:
    shaft_fp = ""
    try:
        from packs.shaft import detect as shaft_detect
        det = shaft_detect.detect(project)
        if det.get("detected"):
            shaft_fp = str(det.get("fingerprint") or "shaft")
    except Exception:
        pass
    return {
        "engine_version": version or os.environ.get("CHAOS_ENGINE_VERSION", ""),
        "engine_commit": commit or os.environ.get("CHAOS_ENGINE_COMMIT", ""),
        "worktree_id": _worktree_id(project),
        "shaft_fingerprint": shaft_fp,
    }


def _rule_matches_tracked(rule: str, tracked: set[str]) -> bool:
    clean = rule.rstrip("/")
    if not clean:
        return False
    for t in tracked:
        if fnmatch.fnmatch(t, clean) or fnmatch.fnmatch(t, clean + "/*"):
            return True
        if "/" not in clean and Path(t).name == clean:
            return True
    return False


def apply_git_info_exclude(project: Path) -> dict[str, object]:
    """Write idempotent ChaosEngine block to git info/exclude without editing .gitignore."""
    raw = str(project)
    if not raw or "\x00" in raw:
        return {"updated": False, "reason": "invalid-path"}
    exc_str = _git_out(project, "rev-parse", "--git-path", "info/exclude")
    if not exc_str or "\x00" in exc_str:
        return {"updated": False, "reason": "not-git"}
    exc = Path(exc_str)
    if not exc.is_absolute():
        exc = Path(project) / exc
    git_dir_str = _git_out(project, "rev-parse", "--git-common-dir") or _git_out(project, "rev-parse", "--git-dir")
    git_stop = (Path(git_dir_str) if Path(git_dir_str).is_absolute() else Path(project) / git_dir_str) if git_dir_str else exc.parent.parent
    if _has_link_in_chain(exc, git_stop):
        return {"updated": False, "reason": "symlink-refused"}
    tracked = set(_git_out(project, "ls-files").splitlines())
    lines = [ln for ln in _DEFAULT_EXCLUDE_LINES if not _rule_matches_tracked(ln, tracked)]
    block = "\n".join([EXCLUDE_BEGIN, *lines, EXCLUDE_END]) + "\n"
    exc.parent.mkdir(parents=True, exist_ok=True)
    prior = exc.read_text(encoding="utf-8", errors="replace") if exc.is_file() else ""
    start_i = prior.find(EXCLUDE_BEGIN)
    end_i = prior.find(EXCLUDE_END, start_i + len(EXCLUDE_BEGIN)) if start_i >= 0 else -1
    if start_i >= 0 and end_i >= 0:
        head = prior[:start_i]
        tail = prior[end_i + len(EXCLUDE_END) :]
        updated = head + block + tail.lstrip("\n")
    else:
        sep = "" if (not prior or prior.endswith("\n")) else "\n"
        updated = prior + sep + block
    if updated == prior:
        return {"updated": False, "path": str(exc)}
    _atomic_write_text(exc, updated, stop=git_stop)
    return {"updated": True, "path": str(exc), "rules": len(lines)}


def converge_worktree(
    project: Path,
    *,
    scope: str = "user",
    version: str = "",
    commit: str = "",
    auto_heal: bool = True,
) -> dict[str, object]:
    """O(1) stamp check; on version/worktree change run exclude, skill scan & SHAFT check."""
    if not str(project) or "\x00" in str(project):
        raise ValueError("invalid project path")
    root = Path(project).resolve()
    sroot = _state_dir()
    sp = _stamp_path(root)
    key = _current_key(root, version=version, commit=commit)
    if sp.is_file() and not _has_link_in_chain(sp, sroot):
        try:
            saved = json.loads(sp.read_text(encoding="utf-8"))
            if isinstance(saved, dict) and isinstance(saved.get("key"), dict):
                saved_core = {k: saved["key"].get(k, "") for k in key}
                if saved_core == key:
                    return {"status": "converged", "fastPath": True, "stamp": str(sp)}
        except (OSError, json.JSONDecodeError):
            pass
    actions: list[str] = []
    if scope == "user":
        ex = apply_git_info_exclude(root)
        if ex.get("updated"):
            actions.append("git-info-exclude")
    scan: dict[str, object] = {}
    try:
        scanner = _load_sibling("project_skill_scanner")
        if scanner is not None and hasattr(scanner, "scan_and_assimilate"):
            scan = scanner.scan_and_assimilate(root, scope=scope, output_dir=sp.parent)
            actions.append(f"skills-scanned:{scan.get('count', 0)}")
    except Exception:
        pass
    if auto_heal and key.get("shaft_fingerprint"):
        try:
            from packs.shaft import provision as shaft_prov
            shaft_prov.ensure_shaft_provisioned(root, scope=scope, auto_install=False)
            actions.append("shaft-checked")
        except Exception:
            pass
    key["instruction_digest"] = str(scan.get("digest") or "")
    _atomic_write_text(
        sp,
        json.dumps({"key": key, "actions": actions, "updatedAt": time.time()}, indent=2, sort_keys=True) + "\n",
        stop=sroot,
    )
    return {"status": "updated", "fastPath": False, "actions": actions, "stamp": str(sp)}
