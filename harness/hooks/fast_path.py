"""Cheap PreToolUse decisions that return before the heavy hook stacks load."""
from __future__ import annotations
import json
from pathlib import Path
_SECRET = (
    ".env",
    "id_rsa",
    "id_ed25519",
    "credentials",
    "secrets.properties",
    ".pem",
    ".key",
)
_DUMP_BYTES = 8192
_ANY_BYTES = 262144
_MAX_RANGE_LINES = 2000
_DUMP_SUFFIXES = frozenset({".html", ".xml", ".log", ".har"})
_PRE_EVENTS = frozenset({"pretooluse", "beforetool"})
_RANGE_KEYS = frozenset({
    "offset",
    "limit",
    "start_line",
    "end_line",
    "startLine",
    "endLine",
})
def _payload(raw: str) -> dict | None:
    text = (raw or "").strip()
    if not text:
        return None
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        return None
    return payload if isinstance(payload, dict) else None
def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)
def _has_bounded_range(tool_input: dict) -> bool:
    """True only when a positive bounded limit or end_line/endLine is supplied."""
    limit = tool_input.get("limit")
    if _is_int(limit) and 0 < limit <= _MAX_RANGE_LINES:
        return True
    end = tool_input.get("end_line")
    if not _is_int(end):
        end = tool_input.get("endLine")
    if not _is_int(end) or end <= 0:
        return False
    start = tool_input.get("start_line")
    if not _is_int(start):
        start = tool_input.get("startLine")
    if not _is_int(start):
        start = tool_input.get("offset")
    if _is_int(start):
        return start >= 0 and end >= start and (end - start + 1) <= _MAX_RANGE_LINES
    return end <= _MAX_RANGE_LINES
def _is_secret_or_skill(path: Path) -> bool:
    folded = path.as_posix().casefold()
    if folded.endswith("skill.md"):
        return True
    return any(token in folded for token in _SECRET)
def safe_read(payload: dict, cwd: Path | None = None) -> bool:
    """True for one in-repo Read whose resolved path is not a secret or skill file."""
    event = str(payload.get("hook_event_name") or payload.get("hookEventName") or "").strip().casefold()
    if event not in _PRE_EVENTS:
        return False
    tool = str(payload.get("tool_name") or payload.get("toolName") or "").casefold()
    if tool != "read":
        return False
    tool_input = payload.get("tool_input") or payload.get("toolInput") or {}
    if not isinstance(tool_input, dict):
        return False
    raw_path = tool_input.get("file_path") or tool_input.get("path") or ""
    if not isinstance(raw_path, str) or not raw_path.strip():
        return False
    path = Path(raw_path.strip())
    if _is_secret_or_skill(path):
        return False
    try:
        root = (Path.cwd() if cwd is None else Path(cwd)).resolve()
    except OSError:
        return False
    if path.is_absolute():
        candidate = path
    else:
        if ".." in path.parts:
            return False
        candidate = root / path
    try:
        resolved = candidate.resolve(strict=True)
    except OSError:
        return False
    if not resolved.is_relative_to(root) or not resolved.is_file():
        return False
    if _is_secret_or_skill(resolved):
        return False
    if _has_bounded_range(tool_input):
        return True
    try:
        size = resolved.stat().st_size
    except OSError:
        return False
    if resolved.suffix.casefold() in _DUMP_SUFFIXES and size >= _DUMP_BYTES:
        return False
    return size < _ANY_BYTES
def handled(raw: str, cwd: Path | None = None) -> bool:
    payload = _payload(raw)
    return bool(payload and safe_read(payload, cwd))
