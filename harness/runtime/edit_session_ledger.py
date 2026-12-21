"""Transactional edit sessions, catch-up diffs, and live-editor locks (#1138)."""
from __future__ import annotations
import hashlib, json, os, subprocess
from pathlib import Path

LOCK_SUFFIXES = (".fcproj.lock", ".kdenlive.lock")


def digest(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def live_lock(path: Path) -> str | None:
    path = Path(path)
    for suf in LOCK_SUFFIXES:
        cand = path.with_suffix(path.suffix + suf) if not str(path).endswith(suf) else path
        lock = Path(str(path) + ".lock") if suf.endswith(".lock") else cand
        if lock.is_file() or path.with_name(path.name + ".lock").is_file():
            return str(path) + ".lock"
    journal = path.with_name(path.name + ".autosave")
    if journal.is_file():
        return str(journal)
    return None


def begin(path: Path, state_dir: Path) -> dict:
    path, state_dir = Path(path), Path(state_dir)
    state_dir.mkdir(parents=True, exist_ok=True)
    rec = {"path": str(path), "expected_version": digest(path) if path.is_file() else "", "mtime": path.stat().st_mtime if path.is_file() else 0}
    (state_dir / "session.json").write_text(json.dumps(rec), encoding="utf-8")
    return rec


def catch_up(path: Path, session: dict, draft: dict) -> dict:
    path = Path(path)
    current = digest(path) if path.is_file() else ""
    locked = live_lock(path)
    human_changed = current != session.get("expected_version")
    if locked or human_changed:
        disk = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        preserved = {
            "locked_tracks": [t for t in disk.get("tracks", []) if isinstance(t, dict) and t.get("locked")],
            "overrides": disk.get("overrides", []),
        }
        return {"mode": "catch_up", "catch_up_diff": {"expected": session.get("expected_version"), "current": current, "lock": locked}, "preserved": preserved, "shadow": draft, "committed": False}
    return {"mode": "clean", "committed": False, "shadow": draft}


def commit(path: Path, session: dict, draft: dict, state_dir: Path) -> dict:
    plan = catch_up(path, session, draft)
    if plan["mode"] == "catch_up":
        shadow = Path(state_dir) / "shadow.json"
        shadow.write_text(json.dumps(draft), encoding="utf-8")
        plan["shadow_path"] = str(shadow)
        return plan
    path = Path(path)
    tmp = path.with_suffix(path.suffix + ".tmp")
    payload = json.dumps(draft, indent=2).encode("utf-8")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
    try:
        os.write(fd, payload); os.fsync(fd)
    finally:
        os.close(fd)
    os.replace(tmp, path)
    sha = digest(path)
    ref = "refs/chaos/merges"
    repo = path.parent
    while repo != repo.parent and not (repo / ".git").exists():
        repo = repo.parent
    if (repo / ".git").exists():
        blob = subprocess.check_output(["git", "-C", str(repo), "hash-object", "-w", str(path)], text=True).strip()
        subprocess.check_call(["git", "-C", str(repo), "update-ref", ref, blob])
    return {"mode": "committed", "committed": True, "sha256": sha, "ref": ref}
