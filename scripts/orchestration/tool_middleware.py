"""Ordered tool middleware and CVE-2026-59807 safe upload path checks."""
from __future__ import annotations
from pathlib import Path
from scripts.safe_fs import SafeFsError, contained

class FileUploadAbortedError(RuntimeError):
    pass

def assert_safe_file_upload_path(path: str | Path, allowed_roots: list[str | Path]) -> Path:
    try:
        return contained(path, list(allowed_roots))
    except SafeFsError as exc:
        raise FileUploadAbortedError(str(exc)) from exc

def run(hooks: list, payload: dict) -> dict:
    current = dict(payload)
    for hook in hooks:
        current = hook(current)
    return current
