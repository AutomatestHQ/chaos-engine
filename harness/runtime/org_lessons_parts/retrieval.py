"""Retrieval of synced org lessons + precedence (REQ-14/19). Read-only; no git."""
from __future__ import annotations
import json
from pathlib import Path
from typing import Any
from runtime import user_overlay
from runtime.org_lessons_parts.config import load_config
from runtime.org_lessons_parts.schema import split_frontmatter
ORIGIN_ORG_HUB = "org-hub"
def _org_lessons_root(project: Path) -> Path:
    return user_overlay.project_overlay(Path(project)) / "org-lessons"
def _rel_path(project: Path, path: Path) -> str:
    overlay = user_overlay.project_overlay(Path(project))
    try:
        return path.relative_to(overlay).as_posix()
    except ValueError:
        return path.as_posix()
def allow_enforce(project: Path) -> bool:
    try:
        cfg = load_config(Path(project))
    except Exception:  # noqa: BLE001 - retrieval must never fail on bad config
        return False
    return bool(cfg and cfg.allowEnforce)
def load_org_lessons(project: Path) -> list[dict[str, Any]]:
    """Synced active + deprecated lessons; skip retired (REQ-16/19)."""
    project = Path(project)
    root = _org_lessons_root(project)
    items: list[dict[str, Any]] = []
    if not root.is_dir():
        return items
    for hub_dir in sorted(root.iterdir()):
        if not hub_dir.is_dir() or hub_dir.name.startswith("."):
            continue
        pack_version = ""
        pack_path = hub_dir / "PACK.json"
        if pack_path.is_file():
            try:
                pack = json.loads(pack_path.read_text(encoding="utf-8"))
                pack_version = str(pack.get("packVersion") or "")
            except (OSError, UnicodeError, json.JSONDecodeError):
                pack_version = ""
        retired: set[str] = set()
        if pack_path.is_file():
            try:
                pack = json.loads(pack_path.read_text(encoding="utf-8"))
                retired = {str(x) for x in (pack.get("retired") or [])}
            except (OSError, UnicodeError, json.JSONDecodeError):
                retired = set()
        lessons_dir = hub_dir / "lessons"
        if not lessons_dir.is_dir():
            continue
        for path in sorted(lessons_dir.glob("*.md")):
            try:
                text = path.read_text(encoding="utf-8")
            except OSError:
                continue
            fields, body, _fm = split_frontmatter(text)
            if not isinstance(fields, dict) or not fields.get("id"):
                continue
            status = str(fields.get("status") or "active")
            lesson_id = str(fields.get("id"))
            if status == "retired" or lesson_id in retired:
                continue  # skip retired
            if status not in {"active", "deprecated"}:
                continue  # retrieval includes active + deprecated only
            conflicts = [str(x) for x in (fields.get("conflictsWith") or [])]
            supersedes = [str(x) for x in (fields.get("supersedes") or [])]
            items.append(
                {
                    "id": lesson_id,
                    "path": _rel_path(project, path),
                    "text": " ".join(
                        str(fields.get(key) or "")
                        for key in ("title", "trigger", "rule", "rationale")
                    )
                    + "\n"
                    + body,
                    "trigger": fields.get("trigger"),
                    "rule": fields.get("rule"),
                    "title": fields.get("title"),
                    "hub": hub_dir.name,
                    "origin": ORIGIN_ORG_HUB,
                    "packVersion": pack_version,
                    "status": status,
                    "enforcement": str(fields.get("enforcement") or "advisory"),
                    "conflict": bool(conflicts),
                    "conflictsWith": conflicts,
                    "deprecated": status == "deprecated",
                    "supersedes": supersedes,
                    "provenance": fields.get("provenance") or {},
                }
            )
    return items
