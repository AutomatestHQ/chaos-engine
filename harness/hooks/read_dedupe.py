"""Hint on the third overlapping read of one path with no write between (#576)."""
from __future__ import annotations
import contextlib
import json
import re
import sys
from collections.abc import Callable
from pathlib import Path
from typing import TypeVar
_T = TypeVar("_T")
def _ce_loader_mod():
    try:
        from hooks import _part_loader
        return _part_loader
    except ImportError:
        _r = str(Path(__file__).resolve().parents[1])
        if _r not in sys.path:
            sys.path.insert(0, _r)
        try:
            from hooks import _part_loader
            return _part_loader
        except ImportError:
            _h = str(Path(__file__).resolve().parent)
            if _h not in sys.path:
                sys.path.insert(0, _h)
            import _part_loader
            return _part_loader
def _ce_load_module(module_name: str, path, *, cache: bool = True, check_mtime: bool = True):
    return _ce_loader_mod().load_module(module_name, path, cache=cache, check_mtime=check_mtime)
_WRITE = frozenset({"write", "edit", "strreplace", "applypatch", "multiedit"})
_READ = frozenset({"read"})
def _norm(path: str) -> str:
    text = path.replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    return text
def _atomic_io():
    helper = Path(__file__).resolve().parents[1] / "runtime" / "atomic_io.py"
    return _ce_load_module("ce_atomic_io_read_dedupe", helper)
def _atomic_write_text(path: Path, text: str) -> None:
    _atomic_io().atomic_write_text(path, text, fsync=False)
def _state_lock(path: Path):
    """Acquire cross-process advisory file lock via atomic_io.file_lock()."""
    return _atomic_io().file_lock(path)
def _state_path(root: Path) -> Path:
    helper = Path(__file__).resolve().parents[1] / "runtime" / "user_paths.py"
    if helper.is_file():
        module = _ce_load_module("ce_user_paths_read_dedupe", helper)
        return module.workspace_state_dir(Path(root)) / "read-dedupe.json"
    return Path(root) / ".chaos-engine-state" / "read-dedupe.json"
def _load(root: Path) -> dict:
    path = _state_path(root)
    if not path.is_file():
        return {"agents": {}}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"agents": {}}
    if not isinstance(raw, dict):
        return {"agents": {}}
    agents = raw.get("agents")
    if not isinstance(agents, dict):
        raw["agents"] = {}
    return raw
def _save(root: Path, payload: dict) -> None:
    path = _state_path(root)
    _atomic_write_text(path, json.dumps(payload, indent=2) + "\n")
def _update_state(root: Path, mutator: Callable[[dict], tuple[bool, _T]]) -> _T:
    """Serialized read-modify-write helper for the read-dedupe cache."""
    path = _state_path(root)
    with _state_lock(path):
        payload = _load(root)
        changed, result = mutator(payload)
        if changed:
            _save(root, payload)
        return result
def _overlaps(left: dict, right: dict) -> bool:
    if left.get("start") is None or right.get("start") is None:
        return True
    left_end = sys.maxsize if left.get("end") is None else left["end"]
    right_end = sys.maxsize if right.get("end") is None else right["end"]
    return left["start"] <= right_end and right["start"] <= left_end
def observe(
    root: Path,
    *,
    agent: str,
    kind: str,
    path: str,
    turn: int,
    start: int | None = None,
    end: int | None = None,
) -> str:
    """Return a hint on the third overlapping read. A write clears that path."""
    if kind not in {"write", "read"}:
        return ""
    key = _norm(path)
    def _mutate(payload: dict) -> tuple[bool, str]:
        agents = payload.setdefault("agents", {})
        rows = agents.setdefault(agent, {})
        if kind == "write":
            rows.pop(key, None)
            return True, ""
        prior = rows.get(key)
        if not isinstance(prior, list):
            prior = []
        current = {"turn": int(turn), "start": start, "end": end}
        overlapping = [row for row in prior if isinstance(row, dict) and _overlaps(row, current)]
        prior.append(current)
        rows[key] = prior
        if len(overlapping) < 2:
            return True, ""
        earlier = overlapping[0].get("turn")
        return True, f"repeat read of {path} overlaps earlier turn {earlier}"
    return _update_state(root, _mutate)
def hint_from_hook(event: dict, session_id: str) -> str:
    tool = re.sub(r"[^a-z]", "", str(event.get("tool_name") or "").casefold())
    tool_input = event.get("tool_input") if isinstance(event.get("tool_input"), dict) else {}
    path = str(
        tool_input.get("file_path")
        or tool_input.get("path")
        or tool_input.get("target_file")
        or ""
    )
    if not path:
        return ""
    if tool in _WRITE:
        kind = "write"
    elif tool in _READ:
        kind = "read"
    else:
        return ""
    root = Path(str(event.get("cwd") or "."))
    turn = event.get("turn")
    if isinstance(turn, bool) or not isinstance(turn, int):
        turn = 0
    start = tool_input.get("offset")
    if not isinstance(start, int):
        start = tool_input.get("start_line") if isinstance(tool_input.get("start_line"), int) else None
    end = tool_input.get("end_line") if isinstance(tool_input.get("end_line"), int) else None
    limit = tool_input.get("limit")
    if end is None and isinstance(start, int) and isinstance(limit, int):
        end = start + max(limit, 1) - 1
    return observe(
        root,
        agent=str(session_id or "agent"),
        kind=kind,
        path=path,
        turn=int(turn),
        start=start if isinstance(start, int) else None,
        end=end if isinstance(end, int) else None,
    )
