"""Transactional edit sessions, catch-up diffs, and live-editor locks (#1138)."""
from __future__ import annotations
import hashlib, json, os, subprocess
from pathlib import Path
LOCK_SUFFIXES = (".fcproj.lock", ".kdenlive.lock")
def digest(path: Path) -> str:
  return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def live_lock(path: Path) -> str | None:
  path = Path(path)
  for suf in (".lock", *LOCK_SUFFIXES):
    cand = Path(str(path) + suf) if suf == ".lock" else path.with_suffix(suf)
    if cand.is_file():
      return str(cand)
    if path.with_name(path.name + suf).is_file():
      return str(path.with_name(path.name + suf))
  journal = path.with_name(path.name + ".autosave")
  return str(journal) if journal.is_file() else None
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
    try:
      disk = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    except (OSError, ValueError):
      disk = {}
    if not isinstance(disk, dict):
      disk = {}
    preserved = {
      "locked_tracks": [t for t in disk.get("tracks", []) if isinstance(t, dict) and t.get("locked")],
      "overrides": disk.get("overrides", []),
    }
    return {"mode": "catch_up", "catch_up_diff": {"expected": session.get("expected_version"), "current": current, "lock": locked}, "preserved": preserved, "shadow": draft, "committed": False}
  return {"mode": "clean", "committed": False, "shadow": draft}
def commit(path: Path, session: dict, draft: dict, state_dir: Path) -> dict:
  plan = catch_up(path, session, draft)
  state_dir = Path(state_dir); state_dir.mkdir(parents=True, exist_ok=True)
  if plan["mode"] == "catch_up":
    shadow = state_dir / "shadow.json"
    shadow.write_text(json.dumps(draft), encoding="utf-8")
    plan["shadow_path"] = str(shadow)
    return plan
  import tempfile
  path = Path(path)
  fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
  tmp = Path(tmp_name)
  try:
    with os.fdopen(fd, "wb") as fh:
      fh.write(json.dumps(draft, indent=2).encode("utf-8")); fh.flush(); os.fsync(fh.fileno())
    if live_lock(path) or (digest(path) if path.is_file() else "") != session.get("expected_version"):
      tmp.unlink(missing_ok=True)
      return catch_up(path, session, draft)
    os.replace(tmp, path)
  except Exception:
    tmp.unlink(missing_ok=True)
    raise
  sha, ref, repo = digest(path), "refs/chaos/merges", path.parent
  while repo != repo.parent and not (repo / ".git").exists():
    repo = repo.parent
  if (repo / ".git").exists():
    old = subprocess.run(["git", "-C", str(repo), "rev-parse", "--verify", ref], capture_output=True, text=True, check=False)
    blob = subprocess.check_output(["git", "-C", str(repo), "hash-object", "-w", str(path)], text=True).strip()
    cmd = ["git", "-C", str(repo), "update-ref", ref, blob, *([old.stdout.strip()] if old.returncode == 0 else [])]
    subprocess.check_call(cmd)
  return {"mode": "committed", "committed": True, "sha256": sha, "ref": ref}
