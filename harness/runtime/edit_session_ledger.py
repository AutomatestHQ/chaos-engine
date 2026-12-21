"""Transactional edit sessions, catch-up diffs, and live-editor locks (#1138)."""
from __future__ import annotations
import hashlib, json, os, subprocess, sys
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
def _wal_save(state_dir: Path, path: Path, event_id: str, state: dict) -> None:
  from runtime.wal_journal import commit_activation_atomic, open_journal
  con = open_journal(state_dir / "edit-sessions.sqlite")
  try:
    commit_activation_atomic(con, namespace="edit-session", aggregate_key=str(path), event_id=event_id, new_state=state)
  finally:
    con.close()
def begin(path: Path, state_dir: Path) -> dict:
  path, state_dir = Path(path), Path(state_dir)
  state_dir.mkdir(parents=True, exist_ok=True)
  rec = {"path": str(path), "expected_version": digest(path) if path.is_file() else "", "mtime": path.stat().st_mtime if path.is_file() else 0}
  (state_dir / "session.json").write_text(json.dumps(rec), encoding="utf-8")
  if path.is_file():
    from runtime.cob_crush import record_read
    record_read(state_dir / "reads.json", "edit", path)
  _wal_save(state_dir, path, f"begin:{rec['expected_version'] or 'new'}:{int(rec['mtime'])}", rec)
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
  stale = stale_guard(state_dir / "reads.json", "edit", path)
  if stale:
    return {"mode": "stale", "committed": False, "reason": stale}
  import tempfile
  path = Path(path)
  fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
  tmp = Path(tmp_name)
  try:
    with os.fdopen(fd, "wb") as fh:
      fh.write(json.dumps(draft, indent=2).encode("utf-8")); fh.flush(); os.fsync(fh.fileno())
    if live_lock(path) or (digest(path) if path.is_file() else "") != session.get("expected_version"):
      tmp.unlink(missing_ok=True)
      race_plan = catch_up(path, session, draft)
      shadow = state_dir / "shadow.json"
      shadow.write_text(json.dumps(draft), encoding="utf-8")
      race_plan["shadow_path"] = str(shadow)
      return race_plan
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
    expected_old = old.stdout.strip() if old.returncode == 0 else "0" * 40
    subprocess.check_call(["git", "-C", str(repo), "update-ref", ref, blob, expected_old])
  _wal_save(state_dir, path, f"commit:{sha}", {"expected_version": sha, "ref": ref})
  return {"mode": "committed", "committed": True, "sha256": sha, "ref": ref}
def main(argv: list[str] | None = None) -> int:
  args = list(sys.argv[1:] if argv is None else argv)
  if len(args) >= 3 and args[0] == "begin":
    print(json.dumps(begin(Path(args[1]), Path(args[2])))); return 0
  if len(args) >= 4 and args[0] in ("catch-up", "commit"):
    sdir = Path(args[2])
    sess = json.loads((sdir / "session.json").read_text(encoding="utf-8"))
    if Path(args[1]).resolve() != Path(str(sess.get("path") or "")).resolve():
      print("session path mismatch", file=sys.stderr); return 2
    draft = json.loads(Path(args[3]).read_text(encoding="utf-8"))
    res = catch_up(Path(args[1]), sess, draft) if args[0] == "catch-up" else commit(Path(args[1]), sess, draft, sdir)
    print(json.dumps(res)); return 0 if args[0] == "catch-up" or res.get("committed") else 1
  print("usage: tool.py edit-session {begin PATH STATE | catch-up|commit PATH STATE DRAFT}")
  return 0 if args[:1] in (["-h"], ["--help"]) else 2
def stale_guard(state, session_id, path):
  from runtime.cob_crush import stale_write
  return stale_write(state, session_id, path)
if __name__ == "__main__":
  raise SystemExit(main())
