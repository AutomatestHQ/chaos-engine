#!/usr/bin/env python3
"""Retention budgets, safe fail-closed pruning, and doctor size warning for `.chaos-engine-state/` (#1233).

Defaults to dry-run. Never follows symlinks or junctions, never crosses the canonical
state root, never deletes active sessions, live PIDs, held locks, valid receipts, or
durable/derived stores (e.g. mempalace, graphify-out, heuristics). Pure stdlib.
"""
from __future__ import annotations
import contextlib
import errno
import hashlib
import json
import math
import os
import re
import shutil
import sqlite3
import stat
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from runtime.common import is_link_or_reparse
from runtime.liveness import _DONE_STATUSES, safe_session_id
from runtime.proc_utils import pid_alive
from runtime.user_paths import (SESSION_ID_ENV_KEYS, home_dir, resolve_env_session_id, state_dir, workspace_state_dir,)
MIB = 1024 * 1024
GIB = 1024 * MIB
DEFAULT_TOTAL_WARN_BYTES = 1 * GIB
DEFAULT_MEMPALACE_MAX_GIB = 2.0
DEFAULT_VACUUM_FREELIST_MIN = 256
RECEIPT_TTL_SECONDS = 2 * 60 * 60
_MAX_META_BYTES = 65536
_ROTATED_LOG_RE = re.compile(r"^(?:install-trace|failure-report|agent-prompt)-\d{8}T\d{6}Z-.+\.(?:json|txt|md)$")
_TOP_LEVEL_LOCK_SUFFIXES = (".lock", ".pid", ".heartbeat")
_PROTECTED_SCRATCH_FILES = frozenset({"latest-prevention.md"})
class PruneSafetyError(ValueError):
  """Raised when a state root fails symlink, boundary, or workspace safety checks."""
@dataclass(frozen=True)
class CategoryBudget:
  """Retention budget for one prunable state category."""
  name: str
  subdirs: tuple[str, ...]
  max_age_days: float
  max_bytes: int
DEFAULT_BUDGETS: tuple[CategoryBudget, ...] = (
  CategoryBudget("session_logs", ("logs",), max_age_days=7.0, max_bytes=50 * MIB),
  CategoryBudget(
  "scratch",
  ("session-scratch", "scratch", "cc-mega-scratch"),
  max_age_days=3.0,
  max_bytes=100 * MIB,
  ),
  CategoryBudget("snapshots", ("mcp-snapshots", "snapshots"), max_age_days=7.0, max_bytes=100 * MIB),
  CategoryBudget(
  "receipts",
  ("delegation-receipts", "delegation-steps"),
  max_age_days=14.0, max_bytes=50 * MIB,), CategoryBudget("stale_sessions", ("sessions",), max_age_days=7.0, max_bytes=20 * MIB), CategoryBudget("locks", ("locks",), max_age_days=1.0, max_bytes=5 * MIB),)
def format_bytes(num_bytes: int) -> str:
  """Render byte count in concise IEC units."""
  value = max(0, int(num_bytes))
  if value >= GIB: return f"{value / GIB:.1f} GiB"
  if value >= MIB: return f"{value / MIB:.1f} MiB"
  if value >= 1024: return f"{value / 1024:.1f} KiB"
  return f"{value} B"
def _is_link_or_junction(path: Path) -> bool:
  try:
    if is_link_or_reparse(path): return True
    is_junction = getattr(path, "is_junction", None)
    return bool(callable(is_junction) and is_junction())
  except OSError:
    return True
def _resolve_root_safe(state_root: Path, *, project: Path | None = None,) -> Path | None:
  """Validate and canonicalize *state_root*, failing closed on unsafe roots.

    Returns ``None`` when *state_root* simply does not exist yet.
    """
  raw = Path(state_root)
  if _is_link_or_junction(raw): raise PruneSafetyError(f"refusing symlink or reparse state root: {raw}")
  if not raw.exists(): return None
  if not raw.is_dir(): raise PruneSafetyError(f"state root is not a directory: {raw}")
  resolved = raw.resolve(strict=True)
  if resolved == Path(resolved.anchor): raise PruneSafetyError(f"refusing filesystem root as state root: {resolved}")
  with contextlib.suppress(OSError, RuntimeError):
    if resolved == home_dir().resolve(): raise PruneSafetyError(f"refusing home directory as state root: {resolved}")
  if project is not None:
    with contextlib.suppress(OSError):
      if resolved == Path(project).resolve(): raise PruneSafetyError(f"refusing project root as state root: {resolved}")
  return resolved
def resolve_state_root(project: Path | str | None = None, *, state_root: Path | str | None = None,) -> Path:
  """Resolve the state root without following a symlink leaf."""
  if state_root is not None: return Path(state_root)
  if project is None: return state_dir()
  proj_path = Path(project)
  candidate = proj_path / ".chaos-engine-state"
  if _is_link_or_junction(candidate) or candidate.exists(): return candidate
  if (proj_path / ".chaos-engine").is_dir(): return candidate
  return workspace_state_dir(proj_path)
def _has_link_below_root(path: Path, root: Path) -> bool:
  try:
    rel = path.relative_to(root)
  except ValueError:
    return True
  cur = root
  for part in rel.parts:
    cur = cur / part
    if _is_link_or_junction(cur): return True
  return False
def _check_safe_path(path: Path, root: Path, resolved_root: Path, *, require_regular_file: bool = False,) -> str | None:
  """Return refusal reason (``'symlink'``, ``'outside_root'``, ``'non_regular'``) or ``None``."""
  if _has_link_below_root(path, root): return "symlink"
  try:
    st = os.lstat(path)
  except OSError:
    return "outside_root"
  if stat.S_ISLNK(st.st_mode): return "symlink"
  try:
    resolved_target = path.resolve(strict=False)
  except OSError:
    return "outside_root"
  if resolved_target == resolved_root or not resolved_target.is_relative_to(resolved_root): return "outside_root"
  if require_regular_file and not stat.S_ISREG(st.st_mode): return "non_regular"
  return None
def _read_bounded_text(path: Path, root: Path, resolved_root: Path) -> str | None:
  if _check_safe_path(path, root, resolved_root, require_regular_file=True) is not None: return None
  flags = (os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0))
  try:
    fd = os.open(str(path), flags)
  except OSError:
    return None
  try:
    st = os.fstat(fd)
    if not stat.S_ISREG(st.st_mode) or st.st_size > _MAX_META_BYTES: return None
    chunks: list[bytes] = []
    total = 0
    while total <= _MAX_META_BYTES:
      buf = os.read(fd, min(16384, _MAX_META_BYTES + 1 - total))
      if not buf: break
      chunks.append(buf)
      total += len(buf)
    if total > _MAX_META_BYTES: return None
    return b"".join(chunks).decode("utf-8", errors="strict")
  except (OSError, UnicodeDecodeError):
    return None
  finally:
    with contextlib.suppress(OSError):
      os.close(fd)
def _read_json_dict(path: Path, root: Path, resolved_root: Path) -> dict[str, Any] | None:
  text = _read_bounded_text(path, root, resolved_root)
  if text is None: return None
  try:
    doc = json.loads(text)
  except (ValueError, TypeError):
    return None
  return doc if isinstance(doc, dict) else None
def _finite_float(val: object) -> float | None:
  if isinstance(val, bool) or not isinstance(val, (int, float)): return None
  try:
    num = float(val)
  except OverflowError:
    return None
  return num if math.isfinite(num) else None
def _safe_receipt_session_key(session_id: str) -> str:
  raw = str(session_id or "").strip()
  if not raw: return ""
  safe = re.sub(r"[^A-Za-z0-9._-]", "-", raw).strip(".-")[:64]
  if not safe: return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]
  return safe
def _scratch_folder_key(session_id: str) -> str:
  return hashlib.sha256(session_id.strip().encode("utf-8")).hexdigest()[:32]
def _session_keys(session_id: str) -> set[str]:
  raw = str(session_id or "").strip()
  if not raw: return set()
  keys = {raw, _scratch_folder_key(raw)}
  safe_live = safe_session_id(raw)
  if safe_live:
    keys.add(safe_live)
  safe_rcpt = _safe_receipt_session_key(raw)
  if safe_rcpt:
    keys.add(safe_rcpt)
  return keys
def _positive_int(val: object) -> int | None:
  if isinstance(val, bool): return None
  if isinstance(val, int) and val > 0: return val
  if isinstance(val, str) and val.strip().isdigit():
    num = int(val.strip())
    return num if num > 0 else None
  return None
def _doc_has_live_pid(doc: dict[str, Any]) -> bool:
  for key in ("pid", "pgid"):
    num = _positive_int(doc.get(key))
    if num is not None and pid_alive(num): return True
  return False
def _file_has_live_pid(path: Path, root: Path, resolved_root: Path) -> bool:
  text = _read_bounded_text(path, root, resolved_root)
  if text is None: return False
  stripped = text.strip()
  if not stripped: return False
  if stripped.isdigit():
    num = _positive_int(stripped)
    return num is not None and pid_alive(num)
  try:
    doc = json.loads(stripped)
  except (ValueError, TypeError):
    return False
  return isinstance(doc, dict) and _doc_has_live_pid(doc)
def _is_lock_held(path: Path, root: Path, resolved_root: Path) -> bool:
  """Non-destructive advisory lock probe. Fails closed on permission/lock errors."""
  if _check_safe_path(path, root, resolved_root, require_regular_file=True) is not None: return True
  open_mode = os.O_RDWR if os.name == "nt" else os.O_RDONLY
  flags = open_mode | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
  try:
    fd = os.open(str(path), flags)
  except PermissionError:
    return True
  except FileNotFoundError:
    return False
  except OSError:
    return True
  locked = False
  try:
    st = os.fstat(fd)
    if not stat.S_ISREG(st.st_mode): return True
    if os.name == "nt":
      import msvcrt
      os.lseek(fd, 0, os.SEEK_SET)
      msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
      locked = True
    else:
      import fcntl
      fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
      locked = True
    return False
  except OSError as exc:
    if os.name == "nt": return True
    return exc.errno in {errno.EAGAIN, errno.EACCES, errno.EWOULDBLOCK}
  finally:
    if locked:
      with contextlib.suppress(OSError):
        if os.name == "nt":
          import msvcrt
          os.lseek(fd, 0, os.SEEK_SET)
          msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
          import fcntl
          fcntl.flock(fd, fcntl.LOCK_UN)
    with contextlib.suppress(OSError):
      os.close(fd)
def _collect_active_session_keys(root: Path, resolved_root: Path, *, active_sessions: tuple[str, ...] | set[str] | frozenset[str] = (), now: float, session_max_age_s: float,) -> set[str]:
  keys: set[str] = set()
  env_sid = resolve_env_session_id()
  if env_sid:
    keys.update(_session_keys(env_sid))
  for env_key in SESSION_ID_ENV_KEYS:
    val = os.environ.get(env_key, "").strip()
    if val:
      keys.update(_session_keys(val))
  for sid in active_sessions:
    keys.update(_session_keys(sid))
  sessions_dir = root / "sessions"
  if not sessions_dir.exists() or _check_safe_path(sessions_dir, root, resolved_root) is not None: return keys
  try:
    with os.scandir(sessions_dir) as it:
      entries = list(it)
  except OSError:
    return keys
  for entry in entries:
    if not entry.name.endswith(".liveness.json"): continue
    p = Path(entry.path)
    doc = _read_json_dict(p, root, resolved_root)
    if doc is None: continue
    sid = str(doc.get("session_id") or entry.name.removesuffix(".liveness.json"))
    parent_sid = str(doc.get("parent_session_id") or "")
    status = str(doc.get("status") or "running").strip().lower()
    live_proc = _doc_has_live_pid(doc)
    has_pid = _positive_int(doc.get("pid")) is not None or _positive_int(doc.get("pgid")) is not None
    last_at = _finite_float(doc.get("last_event_at"))
    try:
      fallback_mtime = os.lstat(p).st_mtime
    except OSError:
      fallback_mtime = now
    age_s = max(0.0, now - (last_at if last_at is not None else fallback_mtime))
    active = live_proc or (status not in _DONE_STATUSES and (not has_pid or age_s <= session_max_age_s))
    if active:
      keys.update(_session_keys(sid))
      if parent_sid:
        keys.update(_session_keys(parent_sid))
  return keys
def _classify_top_level_file(name: str) -> str:
  if name.endswith(_TOP_LEVEL_LOCK_SUFFIXES): return "locks"
  if _ROTATED_LOG_RE.match(name): return "session_logs"
  return "protected"
@dataclass(frozen=True)
class _FileEntry:
  path: Path
  rel_posix: str
  category: str
  size: int
  mtime: float
  protected: bool
  protect_reason: str = ""
def _is_protected_file(path: Path, rel_parts: tuple[str, ...], category: str, root: Path, resolved_root: Path, *, active_keys: set[str], now: float, budget: CategoryBudget, mtime: float,) -> tuple[bool, str]:
  name = path.name
  age_s = max(0.0, now - mtime)
  max_age_s = max(0.0, budget.max_age_days * 86400.0)
  if category == "scratch":
    if name in _PROTECTED_SCRATCH_FILES: return True, "protected-scratch-file"
    if len(rel_parts) >= 2 and rel_parts[1] in active_keys: return True, "active-session"
    return False, ""
  if category == "receipts":
    if len(rel_parts) >= 2 and rel_parts[1] in active_keys: return True, "active-session"
    if name.endswith(".json"):
      doc = _read_json_dict(path, root, resolved_root)
      if doc is not None:
        rec_sid = str(doc.get("session_id") or "")
        if rec_sid and (_session_keys(rec_sid) & active_keys): return True, "active-session"
        recorded_at = _finite_float(doc.get("recorded_at"))
        if recorded_at is not None:
          rec_age = now - recorded_at
          if rec_age <= RECEIPT_TTL_SECONDS: return True, "live-receipt"
          if rec_age <= max_age_s: return True, "valid-receipt"
    elif age_s <= max_age_s: return True, "recent-receipt"
    return False, ""
  if category == "stale_sessions":
    if name.endswith(".liveness.json"):
      stem_sid = name.removesuffix(".liveness.json")
      if _session_keys(stem_sid) & active_keys: return True, "active-session"
      doc = _read_json_dict(path, root, resolved_root)
      if doc is None: return (age_s <= max_age_s), ("unreadable-recent" if age_s <= max_age_s else "")
      if _doc_has_live_pid(doc): return True, "live-pid"
      rec_sid = str(doc.get("session_id") or stem_sid)
      if _session_keys(rec_sid) & active_keys: return True, "active-session"
      last_at = _finite_float(doc.get("last_event_at"))
      eff_age_s = max(0.0, now - (last_at if last_at is not None else mtime))
      status = str(doc.get("status") or "running").strip().lower()
      has_pid = _positive_int(doc.get("pid")) is not None or _positive_int(doc.get("pgid")) is not None
      if status not in _DONE_STATUSES and (not has_pid or eff_age_s <= max_age_s): return True, "active-session"
      if last_at is not None and eff_age_s <= max_age_s: return True, "recent-session"
      return False, ""
    if name.endswith(".liveness.lock"):
      sid = name.lstrip(".").removesuffix(".liveness.lock")
      if _session_keys(sid) & active_keys: return True, "active-session"
      if _is_lock_held(path, root, resolved_root): return True, "lock-held"
      return False, ""
    if name.endswith(".lock"):
      if _is_lock_held(path, root, resolved_root): return True, "lock-held"
      return False, ""
    if name == ".stall-alerts.json" and age_s <= max_age_s: return True, "recent-alerts"
    if _file_has_live_pid(path, root, resolved_root): return True, "live-pid"
    return False, ""
  if category == "locks":
    stem = path.stem.lstrip(".")
    if stem and (_session_keys(stem) & active_keys): return True, "active-session"
    if name.endswith(".lock") and _is_lock_held(path, root, resolved_root): return True, "lock-held"
    if _file_has_live_pid(path, root, resolved_root): return True, "live-pid"
    return False, ""
  if category == "session_logs":
    if any(part in active_keys for part in rel_parts[1:-1]): return True, "active-session"
    return False, ""
  return False, ""
def _walk_dir_safe(
  start_dir: Path, root: Path, resolved_root: Path, *, refused_symlinks: list[str], refused_outside: list[str], out_files: list[tuple[Path, tuple[str, ...], os.stat_result]], out_dirs: list[Path] | None = None,) -> None:
  stack: list[Path] = [start_dir]
  while stack:
    current = stack.pop()
    if out_dirs is not None and current != start_dir:
      out_dirs.append(current)
    try:
      with os.scandir(current) as it:
        entries = sorted(it, key=lambda e: e.name)
    except OSError:
      continue
    for entry in entries:
      child = Path(entry.path)
      try:
        rel = child.relative_to(root)
      except ValueError:
        refused_outside.append(str(child))
        continue
      refusal = _check_safe_path(child, root, resolved_root)
      if refusal == "symlink":
        refused_symlinks.append(rel.as_posix())
        continue
      if refusal == "outside_root":
        refused_outside.append(rel.as_posix())
        continue
      try:
        st = os.lstat(child)
      except OSError:
        continue
      if stat.S_ISDIR(st.st_mode):
        stack.append(child)
      elif stat.S_ISREG(st.st_mode):
        out_files.append((child, rel.parts, st))
def _dir_size_safe(root: Path, resolved_root: Path) -> tuple[int, str, int]:
  """Return ``(total_bytes, top_entry_name, top_entry_bytes)`` without following links."""
  total = 0
  top_sizes: dict[str, int] = {}
  stack: list[tuple[Path, str]] = []
  try:
    with os.scandir(root) as it:
      for entry in it:
        child = Path(entry.path)
        if _check_safe_path(child, root, resolved_root) is not None: continue
        try:
          st = os.lstat(child)
        except OSError:
          continue
        if stat.S_ISREG(st.st_mode):
          total += st.st_size
          top_sizes[entry.name] = top_sizes.get(entry.name, 0) + st.st_size
        elif stat.S_ISDIR(st.st_mode):
          stack.append((child, entry.name))
  except OSError:
    return 0, "", 0
  while stack:
    current, top_name = stack.pop()
    try:
      with os.scandir(current) as it:
        for entry in it:
          child = Path(entry.path)
          if _check_safe_path(child, root, resolved_root) is not None: continue
          try:
            st = os.lstat(child)
          except OSError:
            continue
          if stat.S_ISREG(st.st_mode):
            total += st.st_size
            top_sizes[top_name] = top_sizes.get(top_name, 0) + st.st_size
          elif stat.S_ISDIR(st.st_mode):
            stack.append((child, top_name))
    except OSError:
      continue
  if not top_sizes: return total, "", 0
  top_name, top_bytes = max(top_sizes.items(), key=lambda kv: (kv[1], kv[0]))
  return total, top_name, top_bytes
def doctor_state_size_warning(project: Path | str | None = None, *, state_root: Path | None = None, warn_bytes: int = DEFAULT_TOTAL_WARN_BYTES,) -> str | None:
  """Return a concise health warning string when state exceeds *warn_bytes*, else ``None``."""
  root = resolve_state_root(project, state_root=state_root)
  if _is_link_or_junction(root): return f"state dir refused: symlink or reparse point at {root}"
  try:
    resolved_root = _resolve_root_safe(root, project=Path(project) if project is not None else None)
  except PruneSafetyError as exc:
    return f"state dir refused: {exc}"
  if resolved_root is None: return None
  total_bytes, top_name, top_bytes = _dir_size_safe(root, resolved_root)
  if total_bytes <= warn_bytes: return None
  top_hint = f"; top: {top_name} {format_bytes(top_bytes)}" if top_name else ""
  return (
    f"state dir {root} is {format_bytes(total_bytes)} "
    f"(limit {format_bytes(warn_bytes)}{top_hint}); run `tool.py state prune`"
    )
def _select_candidates(entries: list[_FileEntry], budget: CategoryBudget, *, now: float,) -> list[_FileEntry]:
  cutoff = now - max(0.0, budget.max_age_days * 86400.0)
  remaining_bytes = sum(item.size for item in entries)
  candidates: list[_FileEntry] = []
  chosen: set[str] = set()
  ordered = sorted(entries, key=lambda item: (item.mtime, item.rel_posix))
  for item in ordered:
    if item.protected: continue
    if item.mtime < cutoff:
      candidates.append(item)
      chosen.add(item.rel_posix)
      remaining_bytes -= item.size
  if remaining_bytes > budget.max_bytes:
    for item in ordered:
      if remaining_bytes <= budget.max_bytes: break
      if item.protected or item.rel_posix in chosen: continue
      candidates.append(item)
      chosen.add(item.rel_posix)
      remaining_bytes -= item.size
  return candidates
def prune_state(
  project: Path | str | None = None,
  *,
  state_root: Path | None = None,
  apply: bool = False,
  now: float | None = None, warn_bytes: int = DEFAULT_TOTAL_WARN_BYTES, budgets: tuple[CategoryBudget, ...] = DEFAULT_BUDGETS, active_sessions: tuple[str, ...] | set[str] | frozenset[str] = (),) -> dict[str, Any]:
  """Inspect (dry-run default) or prune expired inactive `.chaos-engine-state/` files."""
  if warn_bytes < 0: raise ValueError("warn_bytes must be non-negative")
  root = resolve_state_root(project, state_root=state_root)
  resolved_root = _resolve_root_safe(root, project=Path(project) if project is not None else None)
  budget_map = {b.name: b for b in budgets}
  categories_out: dict[str, dict[str, Any]] = {}
  for b in budgets:
    categories_out[b.name] = {
      "total_bytes": 0,
      "file_count": 0,
      "max_age_days": b.max_age_days, "max_bytes": b.max_bytes, "reclaimable_bytes": 0, "reclaimable_files": 0, "reclaimed_bytes": 0, "reclaimed_files": 0, "protected_files": 0, "over_budget": False, "candidates": []}
  categories_out["protected"] = {
    "total_bytes": 0,
    "file_count": 0, "max_age_days": None, "max_bytes": None, "reclaimable_bytes": 0, "reclaimable_files": 0, "reclaimed_bytes": 0, "reclaimed_files": 0, "protected_files": 0, "over_budget": False, "candidates": []}
  if resolved_root is None:
    return {
      "state_root": str(root),
      "dry_run": not apply,
      "applied": bool(apply),
      "total_bytes": 0,
      "warn_bytes": warn_bytes,
      "over_budget": False,
      "warning": None,
      "reclaimable_bytes": 0, "reclaimable_files": 0, "reclaimed_bytes": 0, "reclaimed_files": 0, "protected_files": 0, "refused_symlinks": [], "refused_outside_root": [], "errors": [], "categories": categories_out}
  ts = time.time() if now is None else float(now)
  session_max_age_s = (budget_map["stale_sessions"].max_age_days * 86400.0 if "stale_sessions" in budget_map else 7.0 * 86400.0)
  active_keys = _collect_active_session_keys(root, resolved_root, active_sessions=active_sessions, now=ts, session_max_age_s=session_max_age_s,)
  refused_symlinks: list[str] = []
  refused_outside: list[str] = []
  errors: list[str] = []
  raw_files: list[tuple[Path, tuple[str, ...], os.stat_result, str]] = []
  candidate_dirs: list[tuple[Path, Path]] = []
  try:
    with os.scandir(root) as it:
      top_entries = sorted(it, key=lambda e: e.name)
  except OSError as exc:
    raise PruneSafetyError(f"cannot read state root {root}: {exc}") from exc
  subdir_map = {subdir: b.name for b in budgets for subdir in b.subdirs}
  for entry in top_entries:
    child = Path(entry.path)
    refusal = _check_safe_path(child, root, resolved_root)
    if refusal == "symlink":
      refused_symlinks.append(entry.name)
      continue
    if refusal == "outside_root":
      refused_outside.append(entry.name)
      continue
    try:
      st = os.lstat(child)
    except OSError:
      continue
    if stat.S_ISREG(st.st_mode):
      cat = _classify_top_level_file(entry.name)
      raw_files.append((child, (entry.name,), st, cat))
    elif stat.S_ISDIR(st.st_mode):
      cat = subdir_map.get(entry.name, "protected")
      found: list[tuple[Path, tuple[str, ...], os.stat_result]] = []
      dirs: list[Path] = []
      _walk_dir_safe(child, root, resolved_root, refused_symlinks=refused_symlinks, refused_outside=refused_outside, out_files=found, out_dirs=dirs if cat != "protected" else None,)
      for fpath, rel_parts, fst in found:
        raw_files.append((fpath, rel_parts, fst, cat))
      for dpath in dirs:
        candidate_dirs.append((dpath, child))
  by_cat: dict[str, list[_FileEntry]] = {b.name: [] for b in budgets}
  total_bytes = 0
  protected_total = 0
  top_sizes: dict[str, int] = {}
  for fpath, rel_parts, fst, cat in raw_files:
    total_bytes += fst.st_size
    top_sizes[rel_parts[0]] = top_sizes.get(rel_parts[0], 0) + fst.st_size
    rel_posix = "/".join(rel_parts)
    if cat == "protected":
      c = categories_out["protected"]
      c["total_bytes"] += fst.st_size
      c["file_count"] += 1
      c["protected_files"] += 1
      protected_total += 1
      continue
    budget = budget_map[cat]
    is_prot, reason = _is_protected_file(fpath, rel_parts, cat, root, resolved_root, active_keys=active_keys, now=ts, budget=budget, mtime=fst.st_mtime,)
    c = categories_out[cat]
    c["total_bytes"] += fst.st_size
    c["file_count"] += 1
    if is_prot:
      c["protected_files"] += 1
      protected_total += 1
    by_cat[cat].append(_FileEntry(path=fpath, rel_posix=rel_posix, category=cat, size=fst.st_size, mtime=fst.st_mtime, protected=is_prot, protect_reason=reason,))
  total_reclaimable = 0
  total_reclaimable_files = 0
  total_reclaimed = 0
  total_reclaimed_files = 0
  for b in budgets:
    entries = by_cat[b.name]
    c = categories_out[b.name]
    c["over_budget"] = c["total_bytes"] > b.max_bytes
    selected = _select_candidates(entries, b, now=ts)
    c["reclaimable_bytes"] = sum(item.size for item in selected)
    c["reclaimable_files"] = len(selected)
    c["candidates"] = [item.rel_posix for item in selected]
    total_reclaimable += c["reclaimable_bytes"]
    total_reclaimable_files += c["reclaimable_files"]
    if not apply: continue
    for item in selected:
      refusal = _check_safe_path(item.path, root, resolved_root, require_regular_file=True)
      if refusal == "symlink":
        refused_symlinks.append(item.rel_posix)
        continue
      if refusal == "outside_root":
        refused_outside.append(item.rel_posix)
        continue
      if refusal is not None: continue
      if item.category in {"locks", "stale_sessions"}:
        still_prot, _ = _is_protected_file(item.path, tuple(item.rel_posix.split("/")), item.category, root, resolved_root, active_keys=active_keys, now=ts, budget=b, mtime=item.mtime,)
        if still_prot:
          c["protected_files"] += 1
          protected_total += 1
          continue
      try:
        item.path.unlink()
      except OSError as exc:
        errors.append(f"{item.rel_posix}: {exc}")
        continue
      c["reclaimed_bytes"] += item.size
      c["reclaimed_files"] += 1
      total_reclaimed += item.size
      total_reclaimed_files += 1
  if apply:
    for dpath, cat_root in sorted(candidate_dirs, key=lambda pair: len(pair[0].parts), reverse=True):
      if dpath == cat_root: continue
      if _check_safe_path(dpath, root, resolved_root) is not None: continue
      with contextlib.suppress(OSError):
        if not any(dpath.iterdir()):
          dpath.rmdir()
  warning: str | None = None
  effective_total = total_bytes - total_reclaimed if apply else total_bytes
  if effective_total > warn_bytes:
    top_name, top_bytes = (max(top_sizes.items(), key=lambda kv: (kv[1], kv[0])) if top_sizes else ("", 0))
    top_hint = f"; top: {top_name} {format_bytes(top_bytes)}" if top_name else ""
    warning = (
      f"state dir {root} is {format_bytes(effective_total)} "
      f"(limit {format_bytes(warn_bytes)}{top_hint}); run `tool.py state prune`"
      )
  return {
    "state_root": str(root),
    "dry_run": not apply,
    "applied": bool(apply),
    "total_bytes": total_bytes,
    "warn_bytes": warn_bytes,
    "over_budget": effective_total > warn_bytes,
    "warning": warning,
    "reclaimable_bytes": total_reclaimable,
    "reclaimable_files": total_reclaimable_files,
    "reclaimed_bytes": total_reclaimed,
    "reclaimed_files": total_reclaimed_files,
    "protected_files": protected_total, "refused_symlinks": sorted(set(refused_symlinks)), "refused_outside_root": sorted(set(refused_outside)), "errors": errors, "categories": categories_out}
def format_prune_report(report: dict[str, Any]) -> str:
  """Format a concise human-readable summary for ``tool.py state prune``."""
  mode = "dry-run" if report.get("dry_run") else "apply"
  lines = [
    f"state prune ({mode}): {report['state_root']}",
    (
    f"total: {format_bytes(int(report['total_bytes']))} "
    f"(warn limit: {format_bytes(int(report['warn_bytes']))})"
    )]
  for name, info in report["categories"].items():
    if int(info["total_bytes"]) == 0 and int(info["file_count"]) == 0: continue
    extra = ""
    if info.get("max_bytes") is not None:
      extra = (
        f" budget={format_bytes(int(info['max_bytes']))}/{info['max_age_days']}d"
        f" reclaimable={format_bytes(int(info['reclaimable_bytes']))}"
        f" ({info['reclaimable_files']}f)"
        )
      if not report.get("dry_run"):
        extra += (
          f" reclaimed={format_bytes(int(info['reclaimed_bytes']))}"
          f" ({info['reclaimed_files']}f)"
          )
    lines.append(
      f"  {name}: {format_bytes(int(info['total_bytes']))}"
      f" ({info['file_count']}f, protected={info['protected_files']}){extra}"
      )
  lines.append(
    f"reclaimable: {format_bytes(int(report['reclaimable_bytes']))} "
    f"({report['reclaimable_files']} file(s))"
    )
  if not report.get("dry_run"):
    lines.append(
      f"reclaimed: {format_bytes(int(report['reclaimed_bytes']))} "
      f"({report['reclaimed_files']} file(s))"
      )
  if report.get("refused_symlinks"):
    lines.append(f"refused symlinks: {len(report['refused_symlinks'])}")
  if report.get("refused_outside_root"):
    lines.append(f"refused outside root: {len(report['refused_outside_root'])}")
  if report.get("warning"):
    lines.append(f"warning: {report['warning']}")
  return "\n".join(lines)
def mempalace_max_bytes(environ: dict[str, str] | None = None) -> int:
  """Read ``CHAOS_MEMPALACE_MAX_GIB`` (default 2.0 GiB) with safe floor (#1244)."""
  env = os.environ if environ is None else environ
  raw = str(env.get("CHAOS_MEMPALACE_MAX_GIB", "") or "").strip()
  try:
    gib = float(raw) if raw else DEFAULT_MEMPALACE_MAX_GIB
  except ValueError:
    gib = DEFAULT_MEMPALACE_MAX_GIB
  if not math.isfinite(gib) or gib <= 0:
    gib = DEFAULT_MEMPALACE_MAX_GIB
  return max(MIB, int(gib * GIB))
@contextlib.contextmanager
def _exclusive_prune_lock(lock_path: Path):
  lock_file = lock_path.open("a+b")
  try:
    if lock_file.seek(0, os.SEEK_END) == 0:
      lock_file.write(b"\0")
      lock_file.flush()
    lock_file.seek(0)
    if os.name == "nt":
      import msvcrt
      msvcrt.locking(lock_file.fileno(), msvcrt.LK_NBLCK, 1)
    else:
      import fcntl
      fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
  except OSError:
    lock_file.close()
    raise
  try:
    yield
  finally:
    with contextlib.suppress(OSError):
      lock_file.seek(0)
      if os.name == "nt":
        import msvcrt
        msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
      else:
        import fcntl
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
    lock_file.close()
def _table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
  return {str(r[1]) for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
def prune_mempalace_sqlite(
  db_path: Path,
  *,
  apply: bool = False,
  dedup: bool = False,
  max_bytes: int | None = None,
  vacuum_freelist_min: int = DEFAULT_VACUUM_FREELIST_MIN,
) -> dict[str, Any]:
  """Opt-in content-SHA256 chunk dedup, max-bytes retention, and bounded VACUUM INTO (#1244)."""
  path = Path(db_path)
  limit = mempalace_max_bytes() if max_bytes is None else max(1, int(max_bytes))
  base: dict[str, Any] = {
    "db_path": str(path), "exists": False, "dry_run": not apply, "applied": False,
    "dedup": bool(dedup), "max_bytes": limit, "size_before": 0, "size_after": 0,
    "reclaimed_bytes": 0, "duplicate_rows": 0, "retention_evict_rows": 0,
    "freelist_count": 0, "auto_vacuum": 0, "vacuumed": False, "over_budget": False, "errors": [],
  }
  if _is_link_or_junction(path):
    raise PruneSafetyError(f"refusing symlink sqlite store: {path}")
  if not path.is_file():
    return base
  size_before = path.stat().st_size
  base.update(exists=True, size_before=size_before, size_after=size_before, over_budget=size_before > limit)
  lock_cm = _exclusive_prune_lock(path.parent / f".{path.name}.prune.lock") if apply else contextlib.nullcontext()
  try:
    with lock_cm:
      with contextlib.closing(sqlite3.connect(str(path), timeout=30, isolation_level=None)) as conn:
        freelist = int(conn.execute("PRAGMA freelist_count").fetchone()[0] or 0)
        auto_vac = int(conn.execute("PRAGMA auto_vacuum").fetchone()[0] or 0)
        orig_jm = str((conn.execute("PRAGMA journal_mode").fetchone() or ("",))[0] or "").lower()
        base.update(freelist_count=freelist, auto_vacuum=auto_vac)
        tables = {str(r[0]) for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        if "documents" not in tables:
          return base
        cols = _table_columns(conn, "documents")
        text_col = next((c for c in ("document", "content", "text", "body") if c in cols), None)
        has_cid = "collection_id" in cols
        has_cid_id = has_cid and "id" in cols
        dup_rowids: list[int] = []
        surviving: list[tuple[int, int]] = []
        if text_col is not None:
          seen_hashes: dict[tuple[Any, str], int] = {}
          sel = (
            f"SELECT rowid, collection_id, {text_col} FROM documents ORDER BY rowid DESC"
            if has_cid else f"SELECT rowid, NULL, {text_col} FROM documents ORDER BY rowid DESC"
          )
          for rowid, cid, body in conn.execute(sel).fetchall():
            raw_text = "" if body is None else str(body)
            if dedup:
              digest = hashlib.sha256(raw_text.encode("utf-8", errors="replace")).hexdigest()
              key = (cid if has_cid else None, digest)
              if key in seen_hashes:
                dup_rowids.append(int(rowid))
                continue
              seen_hashes[key] = int(rowid)
            surviving.append((int(rowid), len(raw_text.encode("utf-8", errors="replace")) + 128))
          surviving.reverse()
        evict_rowids: list[int] = []
        surviving_bytes = sum(est for _, est in surviving)
        if surviving_bytes > limit and surviving:
          for rid, est in surviving:
            if surviving_bytes <= limit:
              break
            evict_rowids.append(rid)
            surviving_bytes -= est
        doomed = sorted(set(dup_rowids) | set(evict_rowids))
        base["duplicate_rows"] = len(dup_rowids)
        base["retention_evict_rows"] = len(evict_rowids)
        if not apply:
          return base
        try:
          conn.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError:
          base["deferred"] = True
          return base
        try:
          if doomed:
            conn.execute("CREATE TEMP TABLE IF NOT EXISTS ce_mp_drop(rid INTEGER PRIMARY KEY)")
            conn.execute("DELETE FROM ce_mp_drop")
            conn.executemany("INSERT OR IGNORE INTO ce_mp_drop VALUES (?)", [(r,) for r in doomed])
            if has_cid_id and "docs_fts" in tables:
              conn.execute(
                "DELETE FROM docs_fts WHERE rowid IN (SELECT f.rowid FROM docs_fts f "
                "JOIN documents d ON f.doc_id = d.id AND f.collection_id = d.collection_id "
                "JOIN ce_mp_drop p ON d.rowid = p.rid)"
              )
            if has_cid_id and "fts_rowid_map" in tables:
              conn.execute(
                "DELETE FROM fts_rowid_map WHERE (collection_id, doc_id) IN "
                "(SELECT d.collection_id, d.id FROM documents d JOIN ce_mp_drop p ON d.rowid = p.rid)"
              )
            conn.execute("DELETE FROM documents WHERE rowid IN (SELECT rid FROM ce_mp_drop)")
          conn.execute("COMMIT")
        except sqlite3.Error:
          with contextlib.suppress(sqlite3.Error):
            conn.execute("ROLLBACK")
          raise
        if orig_jm == "wal":
          ckpt = conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
          if ckpt and int(ckpt[0] or 0) != 0:
            base["deferred"] = True
            return base
        if auto_vac == 2 and doomed:
          conn.execute("PRAGMA incremental_vacuum(256)")
        freelist_after = int(conn.execute("PRAGMA freelist_count").fetchone()[0] or 0)
        need_vacuum_into = (
          freelist_after >= max(1, int(vacuum_freelist_min))
          or (bool(doomed) and auto_vac != 2)
          or (size_before > limit and freelist_after > 0)
        )
        base["freelist_count"] = freelist_after
        if need_vacuum_into:
          if auto_vac != 2:
            conn.execute("PRAGMA auto_vacuum = INCREMENTAL")
          tmp_dir = Path(tempfile.mkdtemp(prefix=".mp-vac-", dir=str(path.parent)))
          tmp_path = tmp_dir / "compact.sqlite3"
          try:
            try:
              conn.execute("VACUUM INTO ?", (str(tmp_path),))
            except sqlite3.Error as exc:
              base["errors"].append(f"vacuum_into: {exc}")
            else:
              with contextlib.closing(sqlite3.connect(str(tmp_path), isolation_level=None)) as c2:
                if orig_jm == "wal":
                  c2.execute("PRAGMA journal_mode = WAL")
                  c2.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                actual_av = int(c2.execute("PRAGMA auto_vacuum").fetchone()[0] or 0)
              for suffix in ("-wal", "-shm"):
                with contextlib.suppress(OSError):
                  Path(f"{tmp_path}{suffix}").unlink(missing_ok=True)
              conn.close()
              os.replace(tmp_path, path)
              for suffix in ("-wal", "-shm"):
                with contextlib.suppress(OSError):
                  Path(f"{path}{suffix}").unlink(missing_ok=True)
              base["vacuumed"] = True
              base["freelist_count"] = 0
              base["auto_vacuum"] = actual_av
          finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)
        if not base["vacuumed"]:
          base["auto_vacuum"] = int(conn.execute("PRAGMA auto_vacuum").fetchone()[0] or 0)
  except OSError as exc:
    if not base["vacuumed"] and exc.errno in {errno.EAGAIN, errno.EACCES, errno.EWOULDBLOCK}:
      base["deferred"] = True
      return base
    raise
  size_after = path.stat().st_size if path.is_file() else 0
  base.update(
    applied=True,
    size_after=size_after,
    reclaimed_bytes=max(0, size_before - size_after),
    over_budget=size_after > limit,
  )
  return base
