#!/usr/bin/env python3
"""Content-free identity audit log, circuit breaker, notices, and 4.5 formatter (#809)."""
from __future__ import annotations
from collections.abc import Mapping, Sequence
import contextlib
import errno
import json
import os
from pathlib import Path
import re
import stat
import time
HOURLY_NOTICE = "host sent no session id; lifecycle gates OFF; stateless guards ON; run doctor"
AUDIT_FILENAME = "identity-health.jsonl"
AUDIT_LOCK_FILENAME = ".identity-health.lock"
AUDIT_ARCHIVE_PREFIX = "identity-health."
AUDIT_ARCHIVE_SUFFIX = ".jsonl.gz"
DEFAULT_MAX_ACTIVE_BYTES = 64 * 1024 * 1024
DEFAULT_MAX_TOTAL_BYTES = 128 * 1024 * 1024
DEFAULT_KEEP_TAIL_LINES = 2000
DEFAULT_MAX_ARCHIVES = 8
POLICY_STATE_FILENAME = "identity-policy.json"
CIRCUIT_BREAKER_THRESHOLD = 3
CIRCUIT_BREAKER_WINDOW_SECONDS = 60
DOCTOR_FAIL_THRESHOLD = 3
DOCTOR_FAIL_WINDOW_SECONDS = 3600
MESSAGE_MAX_BYTES = 1024
_HOST_HOOK_FILES_DISPLAY = {
 "claude": "~/.claude/settings.json",
 "codex": "~/.codex/hooks.json",
 "cursor": "~/.cursor/hooks.json",
 "grok": "~/.grok/hooks/chaos-engine-user.json",
 "gemini": "~/.gemini/settings.json",
 "copilot": "~/.copilot/hooks/chaos-engine-user.json",
 "opencode": "~/.config/opencode/plugins/chaos-engine.js",
 "antigravity": "~/.gemini/config/hooks.json",
 "grok-bot": "host hook config",
 "openbot": "host hook config",
}
_INSTRUCTION_ONLY_FALLBACK = frozenset({"grok-bot", "openbot"})
_NON_SESSION_HEALTH_EVENTS = frozenset({"HooksCLI", "UserUninstall"})
_HOST_ENV_LABELS = {
 "codex": "CODEX_THREAD_ID",
 "grok": "GROK_SESSION_ID",
 "opencode": "OPENCODE_SESSION_ID",
}
def _is_link_or_reparse(path: Path) -> bool:
 try:
  if path.is_symlink():
   return True
  ij = getattr(path, "is_junction", None)
  if callable(ij) and ij():
   return True
  st = os.lstat(path)
  return bool(getattr(st, "st_file_attributes", 0) & 0x400)
 except FileNotFoundError:
  return False
 except OSError:
  return True
def _open_regular_nofollow(path: Path, flags: int, mode: int = 0o600) -> int:
 """Open regular file refusing symlinks/reparse points with O_NOFOLLOW + fstat verification (#1472)."""
 if _is_link_or_reparse(path):
  raise OSError(errno.ELOOP, f"refusing symlink or reparse point: {path}")
 extra = (0 if os.name == "nt" else (getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))) | getattr(os, "O_BINARY", 0)
 fd = os.open(str(path), flags | extra, mode)
 try:
  st = os.fstat(fd)
  if not stat.S_ISREG(st.st_mode):
   raise OSError(errno.EINVAL, f"non-regular file: {path}")
 except BaseException:
  with contextlib.suppress(OSError):
   os.close(fd)
  raise
 return fd
def _replace_with_win_retry(src: Path, dst: Path, *, attempts: int = 10, delay: float = 0.02) -> None:
 """Atomic os.replace with bounded retry for Windows transient reader sharing violations."""
 for i in range(max(1, attempts)):
  try:
   os.replace(src, dst)
   return
  except PermissionError as exc:
   if os.name != "nt" or i + 1 >= attempts or getattr(exc, "winerror", None) not in (None, 5, 32):
    raise
   time.sleep(delay)
@contextlib.contextmanager
def _health_log_lock(state_root: Path, *, timeout_seconds: float = 10.0):
 """Cross-platform exclusive lock serializing identity-health.jsonl appends and rotation (#1472)."""
 state_root.mkdir(parents=True, exist_ok=True)
 if _is_link_or_reparse(state_root):
  raise OSError(errno.ELOOP, f"refusing symlink state root: {state_root}")
 lock_path = state_root / AUDIT_LOCK_FILENAME
 fd = _open_regular_nofollow(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
 handle = os.fdopen(fd, "a+b")
 locked = False
 try:
  if os.name == "nt":
   import msvcrt
   handle.seek(0, os.SEEK_END)
   if handle.tell() == 0:
    handle.write(b"\0")
    handle.flush()
   deadline = time.monotonic() + max(0.1, timeout_seconds)
   while True:
    handle.seek(0)
    try:
     msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
     locked = True
     break
    except OSError as exc:
     if exc.errno not in (errno.EACCES, errno.EDEADLK, 13, 36) and getattr(exc, "winerror", None) != 33:
      raise
     if time.monotonic() >= deadline:
      raise TimeoutError("identity-health lock timeout") from exc
     time.sleep(0.01)
  else:
   import fcntl
   fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
   locked = True
  yield
 finally:
  if locked:
   with contextlib.suppress(OSError):
    if os.name == "nt":
     import msvcrt
     handle.seek(0)
     msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
    else:
     import fcntl
     fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
  with contextlib.suppress(OSError):
   handle.close()
def _list_health_archives(state_root: Path) -> list[tuple[Path, int, float]]:
 """Return regular non-symlink rotated archive files sorted oldest-first."""
 if not state_root.is_dir() or _is_link_or_reparse(state_root):
  return []
 out: list[tuple[Path, int, float]] = []
 try:
  with os.scandir(state_root) as it:
   for entry in it:
    name = entry.name
    if not (name.startswith(AUDIT_ARCHIVE_PREFIX) and name.endswith(AUDIT_ARCHIVE_SUFFIX)):
     continue
    cand = Path(entry.path)
    try:
     st = os.lstat(cand)
    except OSError:
     continue
    if stat.S_ISREG(st.st_mode) and not (getattr(st, "st_file_attributes", 0) & 0x400):
     out.append((cand, st.st_size, st.st_mtime))
 except OSError:
  return []
 out.sort(key=lambda item: (item[0].name, item[2]))
 return out
def _prune_archives_locked(
 state_root: Path,
 active_bytes: int,
 *,
 max_total_bytes: int = DEFAULT_MAX_TOTAL_BYTES,
 max_archives: int = DEFAULT_MAX_ARCHIVES,
) -> tuple[int, int, int]:
 """Delete oldest archives until count <= max_archives and active + archives <= max_total_bytes."""
 archives = _list_health_archives(state_root)
 archive_bytes = sum(size for _, size, _ in archives)
 pruned = 0
 kept_unremovable: list[tuple[Path, int, float]] = []
 while archives and (len(archives) + len(kept_unremovable) > max(0, max_archives) or active_bytes + archive_bytes > max_total_bytes):
  victim, size, mtime = archives.pop(0)
  try:
   victim.unlink()
   pruned += 1
   archive_bytes = max(0, archive_bytes - size)
  except OSError:
   kept_unremovable.append((victim, size, mtime))
 return len(archives) + len(kept_unremovable), archive_bytes, pruned
def _rotate_health_log_locked(
 state_root: Path,
 *,
 max_active_bytes: int = DEFAULT_MAX_ACTIVE_BYTES,
 max_total_bytes: int = DEFAULT_MAX_TOTAL_BYTES,
 keep_tail_lines: int = DEFAULT_KEEP_TAIL_LINES,
 max_archives: int = DEFAULT_MAX_ARCHIVES,
 force: bool = False,
) -> dict[str, object]:
 """Stream-rotate and gzip-compact identity-health.jsonl while caller holds _health_log_lock (#1472)."""
 path = state_root / AUDIT_FILENAME
 cap_active = max(1024, int(max_active_bytes))
 cap_total = max(cap_active, int(max_total_bytes))
 if _is_link_or_reparse(path):
  return {"rotated": False, "error": "symlink refused", "activeBytes": 0, "archiveCount": 0, "archiveBytes": 0, "totalBytes": 0, "prunedArchives": 0, "maxActiveBytes": cap_active, "maxTotalBytes": cap_total}
 try:
  st = os.lstat(path)
 except FileNotFoundError:
  ac, ab, pr = _prune_archives_locked(state_root, 0, max_total_bytes=cap_total, max_archives=max_archives)
  return {"rotated": False, "activeBytes": 0, "archiveCount": ac, "archiveBytes": ab, "totalBytes": ab, "prunedArchives": pr, "maxActiveBytes": cap_active, "maxTotalBytes": cap_total}
 except OSError as exc:
  return {"rotated": False, "error": str(exc), "activeBytes": 0, "archiveCount": 0, "archiveBytes": 0, "totalBytes": 0, "prunedArchives": 0, "maxActiveBytes": cap_active, "maxTotalBytes": cap_total}
 if not stat.S_ISREG(st.st_mode):
  return {"rotated": False, "error": "non-regular file", "activeBytes": 0, "archiveCount": 0, "archiveBytes": 0, "totalBytes": 0, "prunedArchives": 0, "maxActiveBytes": cap_active, "maxTotalBytes": cap_total}
 size_before = st.st_size
 if not force and size_before <= cap_active:
  ac, ab, pr = _prune_archives_locked(state_root, size_before, max_total_bytes=cap_total, max_archives=max_archives)
  return {"rotated": False, "activeBytes": size_before, "archiveCount": ac, "archiveBytes": ab, "totalBytes": size_before + ab, "prunedArchives": pr, "maxActiveBytes": cap_active, "maxTotalBytes": cap_total}
 import collections
 import datetime as dt
 import gzip
 import tempfile
 tail_byte_cap = max(0, min(cap_active // 2, 4 * 1024 * 1024))
 max_lines = max(0, int(keep_tail_lines))
 tail: collections.deque[bytes] = collections.deque()
 tail_bytes = 0
 archived_lines = 0
 tmp_gz_path: Path | None = None
 tmp_active_path: Path | None = None
 committed_archive: Path | None = None
 try:
  gz_fd, gz_name = tempfile.mkstemp(dir=str(state_root), prefix=".identity-health-arch-", suffix=".tmp")
  os.close(gz_fd)
  tmp_gz_path = Path(gz_name)
  act_fd, act_name = tempfile.mkstemp(dir=str(state_root), prefix=".identity-health-tail-", suffix=".tmp")
  os.close(act_fd)
  tmp_active_path = Path(act_name)
  src_fd = _open_regular_nofollow(path, os.O_RDONLY)
  with os.fdopen(src_fd, "rb") as src, gzip.open(tmp_gz_path, "wb", compresslevel=1) as gz:
   max_line_read = 1024 * 1024
   while True:
    raw = src.readline(max_line_read)
    if not raw:
     break
    if len(raw) == max_line_read and not raw.endswith(b"\n"):
     while tail:
      old = tail.popleft()
      tail_bytes -= len(old)
      gz.write(old)
      archived_lines += 1
     gz.write(raw)
     while True:
      chunk = src.readline(max_line_read)
      if not chunk:
       break
      gz.write(chunk)
      if chunk.endswith(b"\n"):
       break
     archived_lines += 1
     continue
    if not raw.strip():
     continue
    line = raw if raw.endswith(b"\n") else raw + b"\n"
    if max_lines > 0 and len(line) <= tail_byte_cap:
     tail.append(line)
     tail_bytes += len(line)
     while len(tail) > max_lines or (len(tail) > 1 and tail_bytes > tail_byte_cap):
      old = tail.popleft()
      tail_bytes -= len(old)
      gz.write(old)
      archived_lines += 1
    else:
     while tail:
      old = tail.popleft()
      tail_bytes -= len(old)
      gz.write(old)
      archived_lines += 1
     gz.write(line)
     archived_lines += 1
  with tmp_active_path.open("wb") as out:
   for ln in tail:
    out.write(ln)
   out.flush()
  archive_path_str = ""
  if archived_lines > 0:
   sec, ns = divmod(time.time_ns(), 1_000_000_000)
   stamp = dt.datetime.fromtimestamp(sec, dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
   seq = 0
   while True:
    cand = state_root / f"{AUDIT_ARCHIVE_PREFIX}{stamp}-{ns:09d}-{seq:04d}{AUDIT_ARCHIVE_SUFFIX}"
    if not cand.exists() and not cand.is_symlink():
     break
    seq += 1
   os.replace(tmp_gz_path, cand)
   tmp_gz_path = None
   committed_archive = cand
   archive_path_str = str(cand)
  else:
   tmp_gz_path.unlink(missing_ok=True)
   tmp_gz_path = None
  try:
   _replace_with_win_retry(tmp_active_path, path)
   tmp_active_path = None
  except OSError:
   if committed_archive is not None:
    with contextlib.suppress(OSError):
     committed_archive.unlink(missing_ok=True)
   raise
  active_after = path.stat().st_size if path.is_file() else 0
  ac, ab, pr = _prune_archives_locked(state_root, active_after, max_total_bytes=cap_total, max_archives=max_archives)
  if archive_path_str and not Path(archive_path_str).is_file():
   archive_path_str = ""
  return {
   "rotated": True,
   "archivePath": archive_path_str,
   "archivedLines": archived_lines,
   "retainedLines": len(tail),
   "activeBytesBefore": size_before,
   "activeBytes": active_after,
   "archiveCount": ac,
   "archiveBytes": ab,
   "totalBytes": active_after + ab,
   "prunedArchives": pr,
   "maxActiveBytes": cap_active,
   "maxTotalBytes": cap_total,
  }
 finally:
  if tmp_gz_path is not None:
   with contextlib.suppress(OSError):
    tmp_gz_path.unlink(missing_ok=True)
  if tmp_active_path is not None:
   with contextlib.suppress(OSError):
    tmp_active_path.unlink(missing_ok=True)
def rotate_health_log(
 state_root: Path,
 *,
 max_active_bytes: int = DEFAULT_MAX_ACTIVE_BYTES,
 max_total_bytes: int = DEFAULT_MAX_TOTAL_BYTES,
 keep_tail_lines: int = DEFAULT_KEEP_TAIL_LINES,
 max_archives: int = DEFAULT_MAX_ARCHIVES,
 force: bool = False,
) -> dict[str, object]:
 """Acquire exclusive lock and rotate/compact identity-health.jsonl if past size cap (#1472)."""
 root = Path(state_root)
 path = root / AUDIT_FILENAME
 if not root.exists():
  return {"rotated": False, "activeBytes": 0, "archiveCount": 0, "archiveBytes": 0, "totalBytes": 0, "prunedArchives": 0, "maxActiveBytes": max(1024, int(max_active_bytes)), "maxTotalBytes": max(max(1024, int(max_active_bytes)), int(max_total_bytes))}
 if _is_link_or_reparse(path):
  return {"rotated": False, "error": "symlink refused", "activeBytes": 0, "archiveCount": 0, "archiveBytes": 0, "totalBytes": 0, "prunedArchives": 0, "maxActiveBytes": max(1024, int(max_active_bytes)), "maxTotalBytes": max(max(1024, int(max_active_bytes)), int(max_total_bytes))}
 try:
  with _health_log_lock(root):
   return _rotate_health_log_locked(
    root,
    max_active_bytes=max_active_bytes,
    max_total_bytes=max_total_bytes,
    keep_tail_lines=keep_tail_lines,
    max_archives=max_archives,
    force=force,
   )
 except OSError as exc:
  return {"rotated": False, "error": str(exc), "activeBytes": 0, "archiveCount": 0, "archiveBytes": 0, "totalBytes": 0, "prunedArchives": 0, "maxActiveBytes": max(1024, int(max_active_bytes)), "maxTotalBytes": max(max(1024, int(max_active_bytes)), int(max_total_bytes))}
def identity_health_log_status(
 state_root: Path,
 *,
 max_active_bytes: int = DEFAULT_MAX_ACTIVE_BYTES,
 max_total_bytes: int = DEFAULT_MAX_TOTAL_BYTES,
) -> dict[str, object]:
 """Read-only size and rotation telemetry for identity-health.jsonl (#1472)."""
 root = Path(state_root)
 path = root / AUDIT_FILENAME
 cap_active = max(1024, int(max_active_bytes))
 cap_total = max(cap_active, int(max_total_bytes))
 exists = False
 active_bytes = 0
 if not _is_link_or_reparse(path):
  with contextlib.suppress(OSError):
   st = os.lstat(path)
   if stat.S_ISREG(st.st_mode):
    exists = True
    active_bytes = st.st_size
 archives = _list_health_archives(root)
 archive_bytes = sum(size for _, size, _ in archives)
 total_bytes = active_bytes + archive_bytes
 needs_rotation = active_bytes > cap_active or total_bytes > cap_total
 return {
  "path": str(path),
  "exists": exists,
  "activeBytes": active_bytes,
  "archiveCount": len(archives),
  "rotated": len(archives),
  "archiveBytes": archive_bytes,
  "totalBytes": total_bytes,
  "maxActiveBytes": cap_active,
  "maxTotalBytes": cap_total,
  "needsRotation": needs_rotation,
  "status": "advisory" if needs_rotation else "healthy",
 }
def doctor_health_log_component(
 state_root: Path,
 *,
 max_active_bytes: int = DEFAULT_MAX_ACTIVE_BYTES,
 max_total_bytes: int = DEFAULT_MAX_TOTAL_BYTES,
) -> dict[str, object]:
 """Build Doctor `identity-health-log` component row without mutating state (#1472)."""
 info = identity_health_log_status(state_root, max_active_bytes=max_active_bytes, max_total_bytes=max_total_bytes)
 active_mb = round(int(info["activeBytes"]) / 1048576.0, 2)
 total_mb = round(int(info["totalBytes"]) / 1048576.0, 2)
 cap_active_mb = round(int(info["maxActiveBytes"]) / 1048576.0, 1)
 cap_total_mb = round(int(info["maxTotalBytes"]) / 1048576.0, 1)
 rotated = int(info["rotated"])
 needs = bool(info["needsRotation"])
 if int(info["activeBytes"]) > int(info["maxActiveBytes"]):
  detail = f"active {active_mb} MiB exceeds {cap_active_mb} MiB cap (rotated={rotated}, total={total_mb} MiB)"
 elif int(info["totalBytes"]) > int(info["maxTotalBytes"]):
  detail = f"total {total_mb} MiB exceeds {cap_total_mb} MiB cap (active={active_mb} MiB, rotated={rotated})"
 else:
  detail = f"active {active_mb} MiB, rotated={rotated} archive(s) ({total_mb} MiB total)"
 row: dict[str, object] = {
  **info,
  "taskImpact": "advisory",
  "detail": detail,
 }
 if needs:
  row["fixNext"] = "Run `tool.py self-heal` to rotate and compact identity-health.jsonl."
 return row
def append_health_event(
 *,
 state_root: Path,
 host: str,
 event: str,
 tier: str,
 source: str,
 policy: str,
 decision: str,
 code: str,
 raw_fields: Sequence[str] = (),
 env_markers: Sequence[str] = (),
 gate: str = "",
 now: float | None = None,
 max_active_bytes: int = DEFAULT_MAX_ACTIVE_BYTES,
 max_total_bytes: int = DEFAULT_MAX_TOTAL_BYTES,
 keep_tail_lines: int = DEFAULT_KEEP_TAIL_LINES,
 max_archives: int = DEFAULT_MAX_ARCHIVES,
) -> None:
 """Append a strictly content-free identity telemetry record with lock-safe size-bounded rotation (#1472)."""
 ts = round(float(time.time() if now is None else now), 6)
 record: dict[str, object] = {
  "schemaVersion": 1,
  "ts": ts,
  "host": (host or "unknown").strip().lower(),
  "event": event or "",
  "tier": tier or "none",
  "source": source or "none",
  "strong": tier in {"T0", "T1"},
  "policy": policy or "strict",
  "decision": decision or "allow",
  "code": code or "CE_OK",
  "rawFields": [str(k) for k in raw_fields],
  "envMarkers": [str(k) for k in env_markers],
 }
 if gate:
  record["gate"] = gate
 payload = (json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
 root = Path(state_root)
 path = root / AUDIT_FILENAME
 try:
  with _health_log_lock(root):
   fd = _open_regular_nofollow(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
   with os.fdopen(fd, "ab") as handle:
    handle.write(payload)
    handle.flush()
    size = os.fstat(handle.fileno()).st_size
   if size > max(1024, int(max_active_bytes)):
    _rotate_health_log_locked(
     root,
     max_active_bytes=max_active_bytes,
     max_total_bytes=max_total_bytes,
     keep_tail_lines=keep_tail_lines,
     max_archives=max_archives,
    )
 except OSError:
  return
def _read_health_records(state_root: Path, max_lines: int = 2000) -> list[dict[str, object]]:
 path = state_root / AUDIT_FILENAME
 if max_lines <= 0 or not path.is_file() or path.is_symlink():
  return []
 try:
  with path.open("rb") as handle:
   handle.seek(0, os.SEEK_END)
   pos = handle.tell()
   if pos == 0:
    return []
   chunks: list[bytes] = []
   newlines = 0
   while pos > 0 and newlines <= max_lines + 1:
    step = min(65536, pos)
    pos -= step
    handle.seek(pos)
    block = handle.read(step)
    chunks.append(block)
    newlines += block.count(b"\n")
   data = b"".join(reversed(chunks))
  lines = data.decode("utf-8", errors="replace").splitlines()[-max_lines:]
 except OSError:
  return []
 out: list[dict[str, object]] = []
 for line in lines:
  try:
   obj = json.loads(line)
  except ValueError:
   continue
  if isinstance(obj, dict):
   out.append(obj)
 return out
def read_policy_state(state_root: Path) -> dict[str, object]:
 path = state_root / POLICY_STATE_FILENAME
 if not path.is_file() or path.is_symlink():
  return {"schemaVersion": 1, "hosts": {}}
 try:
  doc = json.loads(path.read_text(encoding="utf-8"))
 except (OSError, ValueError):
  return {"schemaVersion": 1, "hosts": {}}
 if not isinstance(doc, dict):
  return {"schemaVersion": 1, "hosts": {}}
 hosts = doc.get("hosts")
 return {"schemaVersion": 1, "hosts": dict(hosts) if isinstance(hosts, dict) else {}}
def _write_policy_state(state_root: Path, state: dict[str, object]) -> None:
 try:
  from runtime import atomic_io
  atomic_io.atomic_write_json(state_root / POLICY_STATE_FILENAME, state, fsync=False)
 except OSError:
  return
def reset_circuit_breaker(state_root: Path, host: str) -> None:
 norm = host.strip().lower()
 state = read_policy_state(state_root)
 hosts = state.get("hosts", {})
 if isinstance(hosts, dict) and norm in hosts:
  del hosts[norm]
  _write_policy_state(state_root, state)
def clear_expired_circuit_breakers(
 state_root: Path,
 host: str | None = None,
 *,
 now: float | None = None,
 max_age_seconds: float = DOCTOR_FAIL_WINDOW_SECONDS,
) -> list[str]:
 """Remove expired circuit-breaker entries for one host or all hosts (#940)."""
 ts = time.time() if now is None else float(now)
 state = read_policy_state(state_root)
 hosts = state.get("hosts", {})
 if not isinstance(hosts, dict) or not hosts:
  return []
 targets = [host.strip().lower()] if host else list(hosts.keys())
 cleared: list[str] = []
 for name in targets:
  entry = hosts.get(name)
  if not isinstance(entry, dict) or entry.get("reason") != "circuit-breaker":
   continue
  triggered_at = float(entry.get("triggeredAt") or 0)
  summary = summarize_host_health(state_root, name, now=ts)
  expired = ts - triggered_at >= max_age_seconds
  healed = summary.get("state") == "healthy" and int(summary.get("recentDenies") or 0) == 0
  if expired or healed:
   del hosts[name]
   cleared.append(name)
 if cleared:
  _write_policy_state(state_root, state)
 return cleared
def effective_identity_policy(
 *,
 host: str,
 layer: str,
 state_root: Path,
 data_root: Path,
 env: Mapping[str, str] | None = None,
 reliability: str | None = None,
) -> str:
 env_map = os.environ if env is None else env
 norm = (host or "").strip().lower()
 state = read_policy_state(state_root)
 hosts = state.get("hosts", {})
 if isinstance(hosts, dict):
  entry = hosts.get(norm)
  if isinstance(entry, dict) and entry.get("policy") == "degrade":
   return "degrade"
 env_val = str(env_map.get("CHAOS_ENGINE_IDENTITY_POLICY") or "").strip().lower()
 if env_val in {"strict", "degrade"}:
  return env_val
 if layer == "user":
  receipt_path = data_root / "user-receipt.json"
  if receipt_path.is_file() and not receipt_path.is_symlink():
   try:
    rec = json.loads(receipt_path.read_text(encoding="utf-8"))
    pol = str((rec if isinstance(rec, dict) else {}).get("identityPolicy") or "").strip().lower()
    if pol in {"strict", "degrade"}:
     return pol
   except (OSError, ValueError):
    pass
  return "degrade"
 if reliability is not None:
  return "strict" if reliability == "verified" else "degrade"
 return "strict"
def maybe_trip_circuit_breaker(
 *,
 state_root: Path,
 host: str,
 policy: str,
 tier: str,
 now: float | None = None,
) -> bool:
 """Switch host from strict to degrade after 3+ weak-identity denies within 60s."""
 if policy != "strict" or tier not in {"T2", "T3", "none"}:
  return False
 norm = (host or "unknown").strip().lower()
 ts = time.time() if now is None else float(now)
 cutoff = ts - CIRCUIT_BREAKER_WINDOW_SECONDS
 recent = 0
 for rec in _read_health_records(state_root):
  if (
   str(rec.get("host") or "").lower() == norm
   and float(rec.get("ts") or 0) >= cutoff
   and rec.get("decision") == "deny"
   and str(rec.get("code") or "").startswith("CE_SESSION_REQUIRED")
   and rec.get("tier") in {"T2", "T3", "none"}
  ):
   recent += 1
 if recent < CIRCUIT_BREAKER_THRESHOLD:
  return False
 state = read_policy_state(state_root)
 hosts = state.setdefault("hosts", {})
 if isinstance(hosts, dict):
  hosts[norm] = {
   "policy": "degrade",
   "triggeredAt": int(ts),
   "reason": "circuit-breaker",
  }
  _write_policy_state(state_root, state)
 append_health_event(
  state_root=state_root,
  host=norm,
  event="CircuitBreaker",
  tier=tier,
  source="circuit-breaker",
  policy="degrade",
  decision="allow",
  code="CE_CIRCUIT_BREAKER",
  now=ts,
 )
 return True
def should_emit_hourly_notice(
 state_root: Path,
 host: str,
 *,
 now: float | None = None,
 mark: bool = True,
) -> bool:
 safe_host = re.sub(r"[^a-z0-9_-]+", "_", (host or "unknown").strip().lower()) or "unknown"
 marker = state_root / "identity" / f"notice-{safe_host}.ts"
 ts = int(time.time() if now is None else now)
 if marker.is_file() and not marker.is_symlink():
  try:
   prev = int(marker.read_text(encoding="utf-8").strip() or "0")
   if ts - prev < 3600:
    return False
  except (OSError, ValueError):
   pass
 if mark:
  try:
   marker.parent.mkdir(parents=True, exist_ok=True)
   marker.write_text(f"{ts}\n", encoding="utf-8")
  except OSError:
   pass
 return True
def format_gate_block_message(
 *,
 gate: str,
 host: str,
 python_bin: str = "python3",
 tool_path: str = "tool.py",
 hook_file: str = "",
 data_dir: str = "",
) -> str:
 """Format the <=1 KB Section 4.5 recovery message."""
 norm = (host or "unknown").strip().lower()
 env_label = _HOST_ENV_LABELS.get(norm, "GROK_SESSION_ID")
 hf = hook_file or _HOST_HOOK_FILES_DISPLAY.get(norm, "host hook config")
 dd = data_dir or "~/.local/share/chaos-engine"
 def _render(py_s: str, tool_s: str, hf_s: str, dd_s: str) -> str:
  return (
   f"ChaosEngine blocked this action (CE_SESSION_REQUIRED_FOR_GATE, gate={gate}).\n"
   f'Why: host "{norm}" sent no session id (tried: session_id, conversation_id, {env_label}, transcript_path, process fingerprint), so "{gate}" cannot confirm the required earlier step happened in this session.\n'
   "Not affected: read-only commands, ChaosEngine doctor/install/repair/uninstall, and all other commands.\n"
   f"Fix: `{py_s} {tool_s} doctor --host {norm}`, or `{py_s} {tool_s} hooks disable --host {norm}` (undo: `hooks enable`).\n"
   f"If every command is blocked: remove this host's ChaosEngine entries from {hf_s}, or create {dd_s}/hooks.disabled.{norm}, from any editor or terminal outside the agent."
  )
 msg = _render(python_bin, tool_path, hf, dd)
 if len(msg.encode("utf-8")) <= MESSAGE_MAX_BYTES:
  return msg
 msg = _render(Path(python_bin).name, "tool.py", Path(hf).name if "/" in hf else hf, "~/.../chaos-engine")
 encoded = msg.encode("utf-8")
 if len(encoded) > MESSAGE_MAX_BYTES:
  msg = encoded[: MESSAGE_MAX_BYTES - 3].decode("utf-8", errors="ignore") + "..."
 return msg
def _load_host_manifest(manifest_path: Path | None = None) -> dict[str, dict[str, object]]:
 """Return host id -> {'hooks': list, 'identity': dict} from host-adapter.v1.json."""
 path = manifest_path or (Path(__file__).resolve().parents[1] / "schemas" / "host-adapter.v1.json")
 try:
  doc = json.loads(path.read_text(encoding="utf-8"))
  entries = doc.get("hosts", []) if isinstance(doc, dict) else []
 except (OSError, ValueError):
  entries = []
 out: dict[str, dict[str, object]] = {}
 for entry in entries:
  if isinstance(entry, dict) and isinstance(entry.get("id"), str):
   hooks = entry.get("hooks")
   identity = entry.get("identity")
   out[entry["id"]] = {
    "hooks": list(hooks) if isinstance(hooks, list) else [],
    "identity": dict(identity) if isinstance(identity, dict) else {},
   }
 if out:
  return out
 return {
  h: {
   "hooks": [] if h in _INSTRUCTION_ONLY_FALLBACK else ["PreToolUse"],
   "identity": {"reliability": "none" if h in _INSTRUCTION_ONLY_FALLBACK else "unverified"},
  }
  for h in _HOST_HOOK_FILES_DISPLAY
 }
def summarize_host_health(
 state_root: Path,
 host: str,
 *,
 policy: str = "degrade",
 now: float | None = None,
 baseline_ts: float = 0.0,
 records: Sequence[dict[str, object]] | None = None,
) -> dict[str, object]:
 """Compute Doctor `identity:<host>` status and metrics (#809 Section 4.8)."""
 norm = (host or "unknown").strip().lower()
 ts = time.time() if now is None else float(now)
 hour_ago = ts - DOCTOR_FAIL_WINDOW_SECONDS
 source_records = _read_health_records(state_root) if records is None else records
 records = [
  r
  for r in source_records
  if str(r.get("host") or "").lower() == norm
  and str(r.get("event") or "") not in _NON_SESSION_HEALTH_EVENTS
 ]
 tiers: dict[str, int] = {}
 raw_fields: set[str] = set()
 env_markers: set[str] = set()
 recent_denies = 0
 recent_weak = 0
 recent_strong = 0
 last_weak_idx = -1
 last_strong_idx = -1
 last_deny: dict[str, object] | None = None
 active_records = [rec for rec in records if float(rec.get("ts") or 0) >= hour_ago]
 for rec in records:
  tier = str(rec.get("tier") or "none")
  tiers[tier] = tiers.get(tier, 0) + 1
  for f in rec.get("rawFields", []) if isinstance(rec.get("rawFields"), list) else ():
   raw_fields.add(str(f))
  for m in rec.get("envMarkers", []) if isinstance(rec.get("envMarkers"), list) else ():
   env_markers.add(str(m))
  rec_ts = float(rec.get("ts") or 0)
  code = str(rec.get("code") or "")
  if rec.get("decision") == "deny":
   last_deny = {
    "ts": rec.get("ts"),
    "code": code,
    "gate": rec.get("gate", ""),
    "tier": tier,
   }
   if rec_ts >= hour_ago and code.startswith("CE_SESSION_REQUIRED"):
    recent_denies += 1
 base_ts = float(baseline_ts or 0.0)
 for idx, rec in enumerate(active_records):
  tier = str(rec.get("tier") or "none")
  if tier in {"T0", "T1"}:
   recent_strong += 1
   last_strong_idx = idx
  elif tier in {"T2", "T3", "none"}:
   rec_ts = float(rec.get("ts") or 0.0)
   if base_ts > 0.0 and rec_ts <= base_ts and recent_denies == 0:
    continue
   recent_weak += 1
   last_weak_idx = idx
 if recent_denies >= DOCTOR_FAIL_THRESHOLD:
  state = "recovery-required"
 elif recent_weak > 0 and not (last_strong_idx > last_weak_idx and recent_denies == 0):
  state = "degraded"
 elif recent_strong > 0:
  state = "healthy"
 else:
  state = "unknown"
 return {
  "host": norm,
  "state": state,
  "policy": policy,
  "tiers": tiers,
  "rawFields": sorted(raw_fields),
  "envMarkers": sorted(env_markers),
  "recentDenies": recent_denies,
  "lastDeny": last_deny,
 }
def build_identity_components(
 *,
 state_root: Path,
 data_root: Path,
 hooked_hosts: Sequence[str],
 hook_status: str,
 probe_passed: bool,
 baseline_ts: float = 0.0,
 cursor_fail_closed: bool = False,
 env: Mapping[str, str] | None = None,
 manifest_path: Path | None = None,
 now: float | None = None,
) -> dict[str, dict[str, object]]:
 """Build Doctor `identity:<host>` rows for all 10 supported hosts (#1106)."""
 manifest = _load_host_manifest(manifest_path)
 hooked_set = {str(h).strip().lower() for h in hooked_hosts if str(h).strip()}
 all_hosts = sorted(set(manifest) | hooked_set | ({"cursor"} if cursor_fail_closed else set()))
 shared_records = _read_health_records(state_root)
 env_map = os.environ if env is None else env
 components: dict[str, dict[str, object]] = {}
 for h in all_hosts:
  entry = manifest.get(h) or {}
  id_meta = entry.get("identity") if isinstance(entry.get("identity"), dict) else {}
  hooks_list = entry.get("hooks") if isinstance(entry.get("hooks"), list) else None
  rel = str(id_meta.get("reliability") or "unverified")
  if (hooks_list is not None and len(hooks_list) == 0) or rel == "none":
   components[f"identity:{h}"] = {
    "host": h,
    "state": "not-applicable",
    "policy": "instruction-only",
    "tiers": {},
    "rawFields": [],
    "envMarkers": [],
    "recentDenies": 0,
    "lastDeny": None,
    "status": "healthy",
    "identityState": "instruction-only",
    "detail": "instruction-only bot; no hook session identity applicable",
    "taskImpact": "advisory",
   }
   continue
  wired = h in hooked_set
  pol = effective_identity_policy(
   host=h, layer="user", state_root=state_root, data_root=data_root, env=env_map, reliability=rel,
  )
  summary = summarize_host_health(
   state_root, h, policy=pol, now=now, baseline_ts=baseline_ts, records=shared_records,
  )
  id_state = str(summary["state"])
  recent_denies = int(summary.get("recentDenies") or 0)
  if wired and hook_status == "recovery-required" and h in hooked_set:
   id_state = "recovery-required"
  elif h == "cursor" and cursor_fail_closed and recent_denies > 0:
   id_state = "recovery-required"
  elif wired and id_state == "unknown" and probe_passed and recent_denies == 0:
   id_state = "probe-verified"
  elif not wired and id_state == "unknown":
   id_state = "not-configured"
  comp_status = (
   "recovery-required" if id_state == "recovery-required"
   else "healthy" if id_state in {"healthy", "probe-verified", "not-configured"}
   else "advisory"
  )
  if id_state == "probe-verified":
   id_detail = "4/4 hook sandbox probes verified; awaiting first live session"
   id_fix = ""
  elif id_state == "healthy":
   id_detail = "live session identity verified"
   id_fix = ""
  elif id_state == "not-configured":
   id_detail = f"host {h} hooks not enabled in user scope (opt-in via --user-hooks)"
   id_fix = ""
  elif id_state == "recovery-required":
   id_detail = f"host {h} blocked session-less calls ({recent_denies} recent denies)"
   id_fix = f"Run `chaosengine-harness heal` or `chaosengine-harness doctor --scope user --fix` (hooks: `{_HOST_HOOK_FILES_DISPLAY.get(h, 'host hook config')}`)."
  elif id_state == "degraded":
   id_detail = f"host {h} logged weak identity in recent sessions"
   id_fix = f"Restart {h} to reload hooks, open a live {h} session, or run `chaosengine-harness heal`."
  else:
   id_detail = "no hook probes or live sessions recorded yet"
   id_fix = "Run `chaosengine-harness doctor --scope user --fix` to run 4/4 hook probes."
  row: dict[str, object] = {
   **summary,
   "status": comp_status,
   "identityState": id_state,
   "detail": id_detail,
   "taskImpact": "required" if id_state == "recovery-required" else "optional",
  }
  if id_fix:
   row["fixNext"] = id_fix
  components[f"identity:{h}"] = row
 return components
