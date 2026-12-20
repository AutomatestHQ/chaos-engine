"""Refuse a second Task with the same issue, slice, and description (#576)."""
from __future__ import annotations
import json
from pathlib import Path
def normalize_description(text: str) -> str:
    return " ".join(text.casefold().split())
def _path(root: Path) -> Path:
    return Path(root) / ".chaos-engine-state" / "task-launches.json"
def _load(root: Path) -> dict[str, str]:
    path = _path(root)
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(raw, dict):
        return {}
    return {str(key): str(value) for key, value in raw.items()}
def _store(root: Path, rows: dict[str, str]) -> None:
    path = _path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rows, indent=2, sort_keys=True) + "\n", encoding="utf-8")
def launch_key(issue: str, slice_name: str, description: str) -> str:
    return json.dumps(
        [str(issue), str(slice_name), normalize_description(description)],
        separators=(",", ":"),
    )
def claim(root: Path, issue: str, slice_name: str, description: str, task_id: str) -> str | None:
    """Record ``task_id`` or refuse with a message that names the first id."""
    rows = _load(root)
    key = launch_key(issue, slice_name, description)
    first = rows.get(key)
    if first:
        return f"refused duplicate of {first}"
    rows[key] = str(task_id)
    _store(root, rows)
    return None
