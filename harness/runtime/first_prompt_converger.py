"""O(1) version-stamped first-prompt worktree converger with git info/exclude isolation."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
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


def _worktree_id(project: Path) -> str:
    norm = os.path.normcase(str(Path(project).resolve()))
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:16]


def _git_out(project: Path, *args: str) -> str:
    try:
        res = subprocess.run(
            ["git", "-C", str(project), *args],
            capture_output=True, text=True, timeout=5, check=False,
        )
        return res.stdout.strip() if res.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _stamp_path(project: Path) -> Path:
    from runtime.user_paths import state_dir
    return state_dir() / "worktrees" / _worktree_id(project) / "convergence-stamp.json"


def _atomic_write_text(path: Path, text: str) -> None:
    if path.is_symlink():
        raise PermissionError(f"Refusing to write symlink: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    tmp.write_text(text, encoding="utf-8")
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


def apply_git_info_exclude(project: Path) -> dict[str, object]:
    """Write idempotent ChaosEngine block to git info/exclude without editing .gitignore."""
    raw = str(project)
    if not raw or "\x00" in raw:
        return {"updated": False, "reason": "invalid-path"}
    exc_str = _git_out(project, "rev-parse", "--path-format=absolute", "--git-path", "info/exclude")
    if not exc_str or "\x00" in exc_str:
        return {"updated": False, "reason": "not-git"}
    exc = Path(exc_str)
    if exc.is_symlink() or exc.parent.is_symlink():
        return {"updated": False, "reason": "symlink-refused"}
    tracked = set(_git_out(project, "ls-files").splitlines())
    lines = [ln for ln in _DEFAULT_EXCLUDE_LINES if ln.rstrip("/") not in tracked]
    block = "\n".join([EXCLUDE_BEGIN, *lines, EXCLUDE_END]) + "\n"
    exc.parent.mkdir(parents=True, exist_ok=True)
    prior = exc.read_text(encoding="utf-8", errors="replace") if exc.is_file() else ""
    if EXCLUDE_BEGIN in prior and EXCLUDE_END in prior:
        head, rest = prior.split(EXCLUDE_BEGIN, 1)
        _, tail = rest.split(EXCLUDE_END, 1)
        updated = head + block + tail.lstrip("\n")
    else:
        sep = "" if (not prior or prior.endswith("\n")) else "\n"
        updated = prior + sep + block
    if updated == prior:
        return {"updated": False, "path": str(exc)}
    _atomic_write_text(exc, updated)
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
    sp = _stamp_path(root)
    key = _current_key(root, version=version, commit=commit)
    if sp.is_file() and not sp.is_symlink():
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
        from runtime.project_skill_scanner import scan_and_assimilate
        scan = scan_and_assimilate(root, scope=scope, output_dir=sp.parent)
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
    )
    return {"status": "updated", "fastPath": False, "actions": actions, "stamp": str(sp)}
