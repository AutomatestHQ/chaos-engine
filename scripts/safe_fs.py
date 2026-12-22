"""Symlink-rejecting filesystem helpers for workspace writes."""
from __future__ import annotations
import os
from pathlib import Path

class SafeFsError(ValueError):
    """Raised when a path is a symlink, escapes roots, or hits a credential sink."""

_SINKS = {".ssh", ".gnupg", ".aws", ".git", ".vscode"}


def _reject_symlink(path: Path) -> None:
    if path.exists() and path.is_symlink():
        raise SafeFsError(f"symlink rejected: {path}")
    for parent in path.parents:
        if parent.exists() and parent.is_symlink():
            raise SafeFsError(f"symlink parent rejected: {parent}")


def contained(path: Path | str, roots: list[Path | str]) -> Path:
    target = Path(path)
    _reject_symlink(target)
    resolved = target.resolve()
    allowed = [Path(r).resolve() for r in roots]
    if not any(resolved == root or root in resolved.parents for root in allowed):
        raise SafeFsError(f"path outside allowed roots: {resolved}")
    if any(part in _SINKS or part.startswith(".env") for part in resolved.parts):
        raise SafeFsError(f"credential sink rejected: {resolved}")
    return resolved


def write_private(path: Path | str, data: bytes | str, roots: list[Path | str]) -> Path:
    dest = contained(path, roots)
    dest.parent.mkdir(parents=True, exist_ok=True)
    payload = data.encode("utf-8") if isinstance(data, str) else data
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(dest, flags, 0o600)
    try:
        os.write(fd, payload)
    finally:
        os.close(fd)
    os.chmod(dest, 0o600)
    return dest
