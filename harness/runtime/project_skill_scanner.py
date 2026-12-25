"""Scan and assimilate pre-existing project instructions/skills without growing L1 budget."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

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


def _sha256_short(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()[:16]
    except OSError:
        return ""


def _has_symlink_ancestor(path: Path, stop: Path) -> bool:
    cur = path
    for _ in range(32):
        if cur == stop:
            return False
        if cur.is_symlink():
            return True
        if cur.parent == cur:
            break
        cur = cur.parent
    return False


def _atomic_write(path: Path, text: str) -> None:
    if path.is_symlink():
        raise PermissionError(f"Refusing to overwrite symlink: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _default_output_dir(root: Path, scope: str) -> Path:
    if scope == "project" and (root / ".chaos-engine").is_dir():
        return root / ".chaos-engine"
    from runtime.user_paths import state_dir
    wid = hashlib.sha256(os.path.normcase(str(root)).encode("utf-8")).hexdigest()[:16]
    return state_dir() / "worktrees" / wid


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
        if not path.is_file() or path.is_symlink():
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
            if not match.is_file() or match.is_symlink() or _has_symlink_ancestor(match, root):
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
    if out.is_symlink():
        raise PermissionError(f"Refusing symlink output_dir: {out}")
    idx_path = out / "custom-skills-index.json"
    map_path = out / "custom-skills-map.md"
    _atomic_write(idx_path, json.dumps(payload, indent=2, sort_keys=True) + "\n")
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
    _atomic_write(map_path, "\n".join(lines) + "\n")
    return {**payload, "indexPath": str(idx_path), "mapPath": str(map_path)}
