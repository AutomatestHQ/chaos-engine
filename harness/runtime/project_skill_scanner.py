"""Scan and assimilate pre-existing project instructions/skills without growing L1 budget."""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import sys
from pathlib import Path

_MAX_HASH_BYTES = 1024 * 1024
_SKILL_GLOBS = (
    "AGENTS.md",
    "CLAUDE.md",
    "GEMINI.md",
    ".github/copilot-instructions.md",
    ".github/instructions/*.md",
    ".agents/skills/*/SKILL.md",
    ".claude/skills/*/SKILL.md",
    ".claude/commands/*.md",
    ".cursor/rules/*.mdc",
    ".windsurf/**/*.md",
    ".clinerules/*.md",
    ".roo/rules/*.md",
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
        return _part_loader.load_module(f"_ce_scan_{name}", expected, cache=True)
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


def _skill_title(path: Path) -> str:
    try:
        head = path.read_text(encoding="utf-8", errors="replace")[:512]
        for line in head.splitlines():
            s = line.strip()
            if s.startswith("# "):
                return s[2:].strip()[:80]
            if s.lower().startswith("description:"):
                return s.split(":", 1)[1].strip()[:80]
    except OSError:
        pass
    return path.stem


def _sha256_short(path: Path, *, max_bytes: int = _MAX_HASH_BYTES) -> str:
    try:
        h = hashlib.sha256()
        rem = max(0, int(max_bytes))
        with path.open("rb") as fh:
            while rem > 0:
                chunk = fh.read(min(65536, rem))
                if not chunk:
                    break
                h.update(chunk)
                rem -= len(chunk)
        return h.hexdigest()[:16]
    except OSError:
        return ""


def _atomic_write(path: Path, text: str, *, stop: Path | None = None) -> None:
    if _has_link_in_chain(path, stop):
        raise PermissionError(f"Refusing to overwrite symlink/junction: {path}")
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


def _state_dir() -> Path:
    up = _load_sibling("user_paths")
    if up is not None and hasattr(up, "state_dir"):
        return Path(up.state_dir())
    override = os.environ.get("CHAOS_ENGINE_STATE_DIR", "").strip()
    if override:
        return Path(os.path.expandvars(os.path.expanduser(override)))
    return Path(os.path.expanduser("~")) / ".local" / "state" / "chaos-engine"


def _default_output_dir(root: Path, scope: str) -> Path:
    if scope == "project" and (root / ".chaos-engine").is_dir():
        return root / ".chaos-engine"
    wid = hashlib.sha256(os.path.normcase(str(root)).encode("utf-8")).hexdigest()[:16]
    return _state_dir() / "worktrees" / wid


def load_custom_skills_index(project: Path) -> list[dict[str, object]]:
    """Load assimilated custom project skills from project or user state dir, if present."""
    if not str(project) or "\x00" in str(project):
        return []
    root = Path(project).resolve()
    candidates = [root / ".chaos-engine" / "custom-skills-index.json"]
    try:
        candidates.append(_default_output_dir(root, "user") / "custom-skills-index.json")
    except Exception:
        pass
    for path in candidates:
        if not path.is_file() or _is_link(path):
            continue
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        skills = doc.get("skills") if isinstance(doc, dict) else None
        if isinstance(skills, list):
            return [s for s in skills if isinstance(s, dict) and isinstance(s.get("path"), str)]
    return []


def scan_and_assimilate(project: Path, *, scope: str = "user", output_dir: Path | None = None) -> dict[str, object]:
    """Index existing project instructions/skills into custom-skills-{index.json,map.md}."""
    if not str(project) or "\x00" in str(project):
        raise ValueError("invalid project path")
    root = Path(project).resolve()
    entries: list[dict[str, object]] = []
    seen: set[str] = set()
    for pat in _SKILL_GLOBS:
        for match in sorted(root.glob(pat)):
            if not match.is_file() or _has_link_in_chain(match, root):
                continue
            try:
                resolved = match.resolve()
                resolved.relative_to(root)
                rel = match.relative_to(root).as_posix()
            except (OSError, ValueError):
                continue
            if rel in seen or rel.startswith((".chaos-engine/", ".chaos-engine-user/")):
                continue
            seen.add(rel)
            if "/chaos-engine/" in f"/{rel}":
                continue
            entries.append({
                "path": rel,
                "name": match.parent.name if match.name == "SKILL.md" else match.stem,
                "summary": _skill_title(match),
                "sha256": _sha256_short(match),
                "bytes": match.stat().st_size,
            })
    entries.sort(key=lambda e: str(e["path"]))
    digest = hashlib.sha256(json.dumps(entries, sort_keys=True).encode("utf-8")).hexdigest()[:16]
    payload = {
        "schema": "ce-custom-skills/v1",
        "scope": scope,
        "entryPoint": ["chaos-engine", "architect"],
        "digest": digest,
        "count": len(entries),
        "skills": entries,
    }
    out = Path(output_dir) if output_dir is not None else _default_output_dir(root, scope)
    stop_root = out.parent if output_dir is not None else (_state_dir() if scope != "project" else root)
    if _has_link_in_chain(out, stop_root):
        raise PermissionError(f"Refusing symlink/junction output_dir: {out}")
    idx_path = out / "custom-skills-index.json"
    map_path = out / "custom-skills-map.md"
    _atomic_write(idx_path, json.dumps(payload, indent=2, sort_keys=True) + "\n", stop=stop_root)
    lines = [
        "# Custom Project Skills & Instructions Map",
        "",
        "Primary entry point: `chaos-engine` + `architect` (delegates to project-specific assets below).",
        "",
    ]
    for e in entries:
        lines.append(f"- `{e['path']}` — **{e['name']}**: {e['summary']}")
    if not entries:
        lines.append("- *(none detected)*")
    _atomic_write(map_path, "\n".join(lines) + "\n", stop=stop_root)
    return {**payload, "indexPath": str(idx_path), "mapPath": str(map_path)}
