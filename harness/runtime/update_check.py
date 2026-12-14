"""Session-start release check.

A newer release is reported and left unapplied until the caller confirms.
A failed fetch does not raise and does not change files.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from collections.abc import Callable
from pathlib import Path

_RELEASE = "https://api.github.com/repos/ShaftHQ/chaosengine-harness/releases/latest"
_VERSION = re.compile(r"^v?(\d+(?:\.\d+)*)$")


def _parts(value: str) -> tuple[int, ...] | None:
    match = _VERSION.fullmatch(value.strip())
    if match is None:
        return None
    return tuple(int(part) for part in match.group(1).split("."))


def _version_file() -> Path:
    """VERSION stays at the package root. A harness/ checkout is one level deeper."""
    tree = Path(__file__).resolve().parents[1]
    direct = tree / "VERSION"
    if direct.is_file() or tree.name != "harness":
        return direct
    return tree.parent / "VERSION"


def _installed_text(version_file: Path | None) -> str:
    path = version_file or _version_file()
    try:
        from runtime.version_resolver import resolve_version

        root = path.parent if path.name == "VERSION" else path
        resolved = resolve_version(root)
        if resolved.version:
            return resolved.version
    except Exception:
        pass
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _default_fetcher() -> str:
    import urllib.request

    request = urllib.request.Request(
        _RELEASE,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "chaosengine-update-check",
        },
    )
    with urllib.request.urlopen(request, timeout=2) as response:  # nosec B310 - fixed GitHub releases URL
        payload = json.loads(response.read().decode("utf-8"))
    tag = payload.get("tag_name") if isinstance(payload, dict) else None
    if not isinstance(tag, str) or not tag.strip():
        raise ValueError("release tag missing")
    return tag.strip()


def _parsed(payload: object) -> tuple[str, object, dict]:
    if isinstance(payload, str):
        return payload.strip(), None, {}
    if isinstance(payload, dict):
        version = str(payload.get("version") or payload.get("tag_name") or "").strip()
        files = payload.get("files")
        return version, payload.get("root"), files if isinstance(files, dict) else {}
    return "", None, {}


def _apply_files(root: object, files: dict) -> None:
    if not root or not files:
        return
    base = Path(str(root)).resolve()
    if not base.is_dir():
        return
    for name, content in files.items():
        relative = Path(str(name))
        if relative.is_absolute() or any(part == ".." for part in relative.parts):
            continue
        target = (base / relative).resolve()
        try:
            target.relative_to(base)
        except ValueError:
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(str(content), encoding="utf-8")


def session_start_update_check(
    fetcher: Callable[[], object] | None = None,
    installed_version: str | None = None,
    confirm: bool = False,
    *,
    installed: str | None = None,
    apply: Callable[[str], None] | None = None,
    version_file: Path | None = None,
) -> str:
    """Report whether a newer ChaosEngine release exists.

    ``up-to-date`` leaves files untouched. A failed fetch returns
    ``update check failed``. ``update confirmed`` is returned only after
    ``apply`` runs or a confirmed payload's files are written.
    """
    current = installed if installed is not None else installed_version
    if current is None:
        current = _installed_text(version_file)
    try:
        payload = (fetcher or _default_fetcher)()
        remote, root, files = _parsed(payload)
        current_parts = _parts(str(current))
        remote_parts = _parts(remote)
        if current_parts is None or remote_parts is None:
            raise ValueError("unreadable version")
    except Exception:
        return "update check failed"
    if remote_parts <= current_parts:
        return "up-to-date"
    if not confirm:
        return f"update available: {remote}"
    try:
        if apply is not None:
            apply(remote)
        elif files:
            _apply_files(root, files)
        else:
            return f"update available: {remote}"
    except Exception:
        return "update check failed"
    return f"update confirmed: {remote}"


_MAX_RECORDED_SESSIONS = 64


def format_update_offer(status: str, installed: str = "") -> str:
    """Return a non-intrusive update offer when behind latest, else empty string."""
    if not isinstance(status, str) or not status.startswith("update available:"):
        return ""
    remote = status.split(":", 1)[1].strip()
    current_note = f" (current {installed})" if installed else ""
    return (
        f"ChaosEngine update available: {remote}{current_note}. "
        "Ask the user before running `tool.py upgrade` (never auto-apply)."
    )


def session_update_check_once(
    session_id: str,
    state_root: Path,
    *,
    fetcher: Callable[[], object] | None = None,
    installed_version: str | None = None,
    confirm: bool = False,
    installed: str | None = None,
    apply: Callable[[str], None] | None = None,
    version_file: Path | None = None,
) -> str:
    """Run ``session_start_update_check`` at most once per ``session_id`` under ``state_root``."""
    sid = str(session_id or "").strip()
    marker_path = Path(state_root) / "update-check-sessions.json"
    key = hashlib.sha256(sid.encode("utf-8")).hexdigest()[:16] if sid else ""
    recorded: dict[str, dict[str, object]] = {}
    if key and marker_path.is_file():
        try:
            loaded = json.loads(marker_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                recorded = {str(k): v for k, v in loaded.items() if isinstance(v, dict)}
        except (OSError, UnicodeError, json.JSONDecodeError):
            recorded = {}
        if key in recorded:
            return "skipped"
    status = session_start_update_check(
        fetcher=fetcher,
        installed_version=installed_version,
        confirm=confirm,
        installed=installed,
        apply=apply,
        version_file=version_file,
    )
    if key:
        try:
            marker_path.parent.mkdir(parents=True, exist_ok=True)
            recorded[key] = {"ts": round(time.time(), 3), "status": status}
            if len(recorded) > _MAX_RECORDED_SESSIONS:
                ordered = sorted(
                    recorded.items(),
                    key=lambda item: float(item[1].get("ts", 0.0)) if isinstance(item[1].get("ts"), (int, float)) else 0.0,
                )
                recorded = dict(ordered[-_MAX_RECORDED_SESSIONS:])
            tmp_path = marker_path.with_name(f".{marker_path.name}.{os.getpid()}.tmp")
            tmp_path.write_text(json.dumps(recorded, sort_keys=True) + "\n", encoding="utf-8")
            os.replace(tmp_path, marker_path)
        except OSError:
            pass
    return status
