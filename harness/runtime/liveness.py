#!/usr/bin/env python3
"""Provider-agnostic session liveness registry and safe stale reaper (#1225)."""
from __future__ import annotations
import contextlib, errno, json, math, os, re, stat, subprocess, sys, threading, time
from pathlib import Path

OWNER_TAG = "tool.py-run"
DEFAULT_STALE_SECONDS = 300.0
DEFAULT_ORPHAN_TTL_SECONDS = 3600.0
_EXPIRED_ALERT_RETENTION_S = 7 * 86400.0
_MAX_BYTES = 65536
_DONE_STATUSES = frozenset({"done", "timeout", "idle_timeout", "reaped", "expired"})
_SAFE_SID_RE = re.compile(r"[^A-Za-z0-9_.:-]+")
_NONCE = 0
_NONCE_LOCK = threading.Lock()


def _next_nonce() -> int:
    global _NONCE
    with _NONCE_LOCK:
        _NONCE += 1
        return _NONCE


def _is_link(path: Path) -> bool:
    try:
        if path.is_symlink():
            return True
        is_j = getattr(path, "is_junction", None)
        return bool(callable(is_j) and is_j())
    except OSError:
        return True


def _has_link_in_chain(path: Path, stop_at: Path) -> bool:
    raw_stop = Path(os.path.abspath(str(stop_at)))
    res_stop = stop_at.resolve() if stop_at.exists() else raw_stop
    cur = Path(os.path.abspath(str(path)))
    if cur == raw_stop or raw_stop in cur.parents:
        limit = raw_stop
    elif cur == res_stop or res_stop in cur.parents:
        limit = res_stop
    else:
        limit = res_stop
    for _ in range(16):
        if cur == limit or cur == raw_stop or cur == res_stop:
            return False
        if _is_link(cur):
            return True
        if cur.parent == cur:
            break
        cur = cur.parent
    return False


def safe_session_id(raw: object) -> str:
    text = str(raw or "").strip()
    if not text:
        return ""
    cleaned = _SAFE_SID_RE.sub("_", text.replace("/", "_").replace("\\", "_")).strip(".")[:80]
    return cleaned if cleaned and cleaned.strip("._-") else ""


def sessions_dir(project: Path | str) -> Path:
    return Path(project) / ".chaos-engine-state" / "sessions"


def liveness_path(project: Path | str, session_id: str) -> Path | None:
    sid = safe_session_id(session_id)
    return sessions_dir(project) / f"{sid}.liveness.json" if sid else None


def _reject_const(val: str) -> None:
    raise ValueError(f"non-finite JSON constant: {val}")


def _finite_float(val: object) -> float | None:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    f = float(val)
    return f if math.isfinite(f) else None


def _is_trusted_stat(st: os.stat_result) -> bool:
    if os.name == "nt" or not hasattr(os, "getuid"):
        return True
    return st.st_uid == os.getuid() and (st.st_mode & 0o022) == 0


_ANSI_RE = re.compile(r"\x1b(?:\[[0-9;?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|.)")
_URL_AUTH_RE = re.compile(r"(?i)([a-z][a-z0-9+.-]*://)[^/\s:@]+:[^/\s@]+@")
_EXTRA_SECRET_RE = re.compile(r"(?i)(--?(?:password|passwd|api[-_]?key|access[-_]?token|secret|token)[= ]+)\S+|(?:gh[pousr]_[A-Za-z0-9_]{12,}|github_pat_[A-Za-z0-9_]{12,}|sk-[A-Za-z0-9_-]{12,})")
DEFAULT_ALERT_COOLDOWN_S = 60.0


def _sanitize_preview(raw: object, max_chars: int = 120) -> str:
    text = _ANSI_RE.sub("", str(raw or ""))
    text = "".join(" " if (ch in "\r\n\t" or ord(ch) < 32 or 0x7F <= ord(ch) <= 0x9F) else ch for ch in text)
    text = _URL_AUTH_RE.sub(r"\1<redacted>@", " ".join(text.split()))
    try:
        try:
            from runtime import error_scrubber as _es
        except ImportError:
            rt_dir = str(Path(__file__).resolve().parent)
            if rt_dir not in sys.path:
                sys.path.insert(0, rt_dir)
            import error_scrubber as _es
        text = _es.scrub_sensitive_error(text, max_chars=max_chars)
    except Exception:
        pass
    text = _EXTRA_SECRET_RE.sub(lambda m: f"{m.group(1)}<redacted>" if m.group(1) else "<redacted>", text)
    return text[:max_chars]


def _read_json(path: Path, root: Path) -> dict | None:
    if _has_link_in_chain(path, root):
        return None
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    try:
        fd = os.open(str(path), flags)
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > _MAX_BYTES or not _is_trusted_stat(st):
            return None
        chunks: list[bytes] = []
        total = 0
        while total <= _MAX_BYTES:
            buf = os.read(fd, min(16384, _MAX_BYTES + 1 - total))
            if not buf:
                break
            chunks.append(buf)
            total += len(buf)
        if total > _MAX_BYTES:
            return None
        doc = json.loads(b"".join(chunks).decode("utf-8", errors="strict"), parse_constant=_reject_const)
        return doc if isinstance(doc, dict) else None
    except (OSError, UnicodeDecodeError, ValueError, TypeError):
        return None
    finally:
        with contextlib.suppress(OSError):
            os.close(fd)


@contextlib.contextmanager
def _try_lock(lock_path: Path, root: Path):
    if _has_link_in_chain(lock_path, root):
        yield False
        return
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    try:
        fd = os.open(str(lock_path), flags, 0o600)
    except OSError:
        yield False
        return
    locked = False
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or not _is_trusted_stat(st):
            yield False
            return
        deadline = time.monotonic() + 0.1
        while True:
            try:
                if os.name == "nt":
                    import msvcrt
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                locked = True
                break
            except OSError as exc:
                if os.name != "nt" and exc.errno not in {errno.EAGAIN, errno.EACCES, errno.EWOULDBLOCK}:
                    break
                if time.monotonic() >= deadline:
                    break
                time.sleep(0.005)
        yield locked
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


def _atomic_write_json(path: Path, payload: dict, root: Path) -> bool:
    if _has_link_in_chain(path, root):
        return False
    try:
        text = json.dumps(payload, separators=(",", ":"), sort_keys=True, allow_nan=False) + "\n"
        from runtime import atomic_io
        atomic_io.atomic_write_text(path, text, fsync=False)
        return True
    except (TypeError, ValueError, OSError):
        return False


def _proc_utils():
    try:
        from runtime import proc_utils
        return proc_utils
    except ImportError:
        rt_dir = str(Path(__file__).resolve().parent)
        if rt_dir not in sys.path:
            sys.path.insert(0, rt_dir)
        import proc_utils
        return proc_utils


def pid_start_token(pid: object) -> str:
    """Kernel process start timestamp token across Linux/Windows/macOS (PID-reuse guard)."""
    pu = _proc_utils()
    tok = pu.pid_start_token(pid)
    if tok:
        return tok
    num = pu._coerce_pid(pid)
    if num is not None and sys.platform == "darwin":
        with contextlib.suppress(OSError, subprocess.TimeoutExpired):
            res = subprocess.run(  # nosec B603 B607 - fixed ps argv.
                ["ps", "-o", "lstart=", "-p", str(num)],
                stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=1.0, check=False,
            )
            stamp = (res.stdout or "").strip()
            if res.returncode == 0 and stamp:
                return f"ps:{stamp}"
    return ""


def record_heartbeat(
    project: Path | str,
    session_id: str,
    *,
    event: str = "",
    parent_session_id: str | None = None,
    role: str | None = None,
    host: str | None = None,
    in_flight_tool: str | None = None,
    cmd_preview: str | None = None,
    timeout_s: float | None = None,
    clear_timeout: bool = False,
    pgid: int | None = None,
    clear_pgid: bool = False,
    pid: int | None = None,
    owner: str | None = None,
    start_token: str | None = None,
    run_cookie: str | None = None,
    status: str | None = None,
    now: float | None = None,
) -> dict | None:
    """Atomically upsert `<project>/.chaos-engine-state/sessions/<sid>.liveness.json`. Fail-open."""
    root = Path(project)
    path = liveness_path(root, session_id)
    if path is None or _has_link_in_chain(path.parent, root):
        return None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        return None
    if _has_link_in_chain(path, root):
        return None
    ts = _finite_float(now)
    if ts is None:
        ts = time.time()
    sid = safe_session_id(session_id)
    with _try_lock(path.with_name(f".{sid}.liveness.lock"), root) as got_lock:
        if not got_lock:
            return None
        ex = _read_json(path, root) or {}
        started_at = _finite_float(ex.get("started_at"))
        rec: dict[str, object] = {
            "schema": 1, "session_id": sid,
            "parent_session_id": str(ex.get("parent_session_id") or ""),
            "role": str(ex.get("role") or ""), "host": str(ex.get("host") or ""),
            "status": str(ex.get("status") or "running"),
            "started_at": started_at if started_at is not None else ts,
            "last_event_at": ts, "last_event": event or str(ex.get("last_event") or ""),
            "in_flight_tool": str(ex.get("in_flight_tool") or ""),
            "in_flight_started_at": _finite_float(ex.get("in_flight_started_at")),
            "cmd_preview": str(ex.get("cmd_preview") or ""),
            "timeout_s": _finite_float(ex.get("timeout_s")),
            "pgid": ex.get("pgid") if type(ex.get("pgid")) is int else None,
            "pid": ex.get("pid") if type(ex.get("pid")) is int else None,
            "owner": str(ex.get("owner") or ""),
            "pid_start_token": str(ex.get("pid_start_token") or ""),
            "run_cookie": str(ex.get("run_cookie") or ""),
        }
        if parent_session_id is not None and (parent_session_id or not rec["parent_session_id"]):
            rec["parent_session_id"] = str(parent_session_id)[:80]
        if role is not None and (role or not rec["role"]):
            rec["role"] = str(role)[:64]
        if host is not None and (host or not rec["host"]):
            rec["host"] = str(host)[:40]
        tool_changed = in_flight_tool is not None and str(in_flight_tool)[:64] != str(ex.get("in_flight_tool") or "")
        if in_flight_tool is not None:
            rec["in_flight_tool"] = str(in_flight_tool)[:64]
            rec["in_flight_started_at"] = ts if in_flight_tool else None
            if tool_changed and pgid is None and pid is None and owner is None and start_token is None and run_cookie is None and not clear_pgid:
                rec["pgid"] = rec["pid"] = None
                rec["owner"] = rec["pid_start_token"] = rec["run_cookie"] = ""
            if tool_changed and timeout_s is None and not clear_timeout:
                rec["timeout_s"] = None
        if cmd_preview is not None:
            rec["cmd_preview"] = _sanitize_preview(cmd_preview, 120)
        if clear_timeout:
            rec["timeout_s"] = None
        elif timeout_s is not None:
            tv = _finite_float(timeout_s)
            rec["timeout_s"] = tv if (tv is not None and tv > 0) else None
        if clear_pgid:
            rec["pgid"] = rec["pid"] = None
            rec["owner"] = rec["pid_start_token"] = rec["run_cookie"] = ""
        else:
            if type(pgid) is int and pgid > 1:
                rec["pgid"] = pgid
            if type(pid) is int and pid > 0:
                rec["pid"] = pid
            if owner is not None:
                rec["owner"] = str(owner)[:32]
            if start_token is not None:
                rec["pid_start_token"] = str(start_token)[:80]
            if run_cookie is not None:
                rec["run_cookie"] = str(run_cookie)[:64]
        if status is not None:
            rec["status"] = str(status)[:24]
        return rec if _atomic_write_json(path, rec, root) else None


def list_sessions(project: Path | str, *, stale_seconds: float = DEFAULT_STALE_SECONDS, now: float | None = None) -> list[dict]:
    root = Path(project)
    sdir = sessions_dir(root)
    if not sdir.is_dir() or _has_link_in_chain(sdir, root):
        return []
    ts = _finite_float(now)
    ts = time.time() if ts is None else ts
    thr = _finite_float(stale_seconds)
    thr = DEFAULT_STALE_SECONDS if (thr is None or thr <= 0) else thr
    try:
        with os.scandir(sdir) as it:
            entries = sorted(it, key=lambda e: e.name)
    except OSError:
        return []
    items: list[dict] = []
    for entry in entries:
        if not entry.name.endswith(".liveness.json"):
            continue
        rec = _read_json(Path(entry.path), root)
        last_at = _finite_float(rec.get("last_event_at")) if rec else None
        if not rec or last_at is None:
            continue
        age_s = max(0.0, ts - last_at)
        in_tool = str(rec.get("in_flight_tool") or "")
        in_at = _finite_float(rec.get("in_flight_started_at"))
        in_age = max(0.0, ts - in_at) if (in_tool and in_at is not None) else None
        t_out = _finite_float(rec.get("timeout_s"))
        over_to = bool(in_age is not None and t_out is not None and t_out > 0 and in_age >= t_out + 15.0)
        status_s = str(rec.get("status") or "running")
        eff_thr = max(thr, t_out + 15.0) if (in_tool and t_out is not None and t_out > 0) else thr
        stale = (status_s not in _DONE_STATUSES) and (status_s != "idle" or bool(in_tool)) and (age_s >= eff_thr or over_to)
        items.append({**rec, "age_s": round(age_s, 1), "in_flight_age_s": round(in_age, 1) if in_age is not None else None, "stale": stale})
    return items


def _row_has_live_pid(row: dict) -> bool:
    """True only when row carries an owned, alive, start-token-verified process group."""
    pgid = row.get("pgid")
    owner = str(row.get("owner") or "")
    exp = str(row.get("pid_start_token") or "")
    cookie = str(row.get("run_cookie") or "")
    if owner != OWNER_TAG or type(pgid) is not int or pgid <= 1 or not exp or not cookie:
        return False
    pu = _proc_utils()
    if not pu.pid_alive(pgid):
        return False
    ok, _ = _verify_pgid_owner(pgid, exp, pu, cookie)
    return ok


def format_stall_alert(row: dict) -> str:
    age = row.get("in_flight_age_s") if row.get("in_flight_age_s") is not None else row.get("age_s", 0)
    sid = _sanitize_preview(row.get("session_id") or "?", 80) or "?"
    tool = _sanitize_preview(row.get("in_flight_tool") or row.get("last_event") or "idle", 64) or "idle"
    parts = [f"[ce-stall-alert] sid={sid}", f"tool={tool}", f"age={int(float(age))}s"]
    if row.get("expired"):
        parts.append("status=expired")
    pgid = row.get("pgid")
    if type(pgid) is int and pgid > 1:
        parts.append(f"pgid={pgid}")
    cmd = _sanitize_preview(row.get("cmd_preview") or "", 60)
    if cmd:
        parts.append(f'cmd="{cmd}"')
    return " ".join(parts)


_MAX_ALERT_VIEWERS = 32
_MAX_ALERTS_PER_VIEWER = 128
def _entry_at(val: object) -> float:
    if isinstance(val, dict):
        return _finite_float(val.get("at")) or 0.0
    return _finite_float(val) or 0.0
def _bound_alert_state(state: dict[str, dict[str, object]]) -> dict[str, dict[str, object]]:
    bounded: dict[str, dict[str, object]] = {}
    for vk, mp in sorted(
        state.items(),
        key=lambda kv: max((_entry_at(v) for v in kv[1].values()), default=0.0),
        reverse=True,
    )[:_MAX_ALERT_VIEWERS]:
        if len(mp) > _MAX_ALERTS_PER_VIEWER:
            mp = dict(sorted(mp.items(), key=lambda kv: _entry_at(kv[1]), reverse=True)[:_MAX_ALERTS_PER_VIEWER])
        if mp:
            bounded[vk] = mp
    while bounded and len(json.dumps(bounded, separators=(",", ":"), sort_keys=True)) > _MAX_BYTES - 1024:
        oldest_vk = min(bounded, key=lambda k: min((_entry_at(v) for v in bounded[k].values()), default=0.0))
        oldest_ck = min(bounded[oldest_vk], key=lambda ck: _entry_at(bounded[oldest_vk][ck]))
        del bounded[oldest_vk][oldest_ck]
        if not bounded[oldest_vk]:
            del bounded[oldest_vk]
    return bounded
def _filter_cooldown(root: Path, viewer: str, rows: list[dict], *, cooldown_s: float, ts: float, known_sids: set[str] | None = None) -> list[dict]:
    if cooldown_s <= 0 or not rows:
        return rows
    vkey = safe_session_id(viewer) or "default"
    cpath = sessions_dir(root) / ".stall-alerts.json"
    with _try_lock(sessions_dir(root) / ".stall-alerts.lock", root) as got_lock:
        if not got_lock:
            return rows
        state = _read_json(cpath, root) or {}
        prune_before = ts - max(cooldown_s * 5.0, 3600.0)
        exp_prune_before = ts - _EXPIRED_ALERT_RETENTION_S
        cleaned: dict[str, dict[str, object]] = {}
        for vk, mp in state.items():
            if not isinstance(vk, str) or not isinstance(mp, dict):
                continue
            kept: dict[str, object] = {}
            for ck, cv in mp.items():
                if not isinstance(ck, str):
                    continue
                if isinstance(cv, dict):
                    val = _finite_float(cv.get("at"))
                    ev_at = _finite_float(cv.get("expired_event_at"))
                    if val is not None and val >= exp_prune_before and ev_at is not None and (known_sids is None or ck in known_sids):
                        kept[ck] = {"at": val, "expired_event_at": ev_at}
                elif (val := _finite_float(cv)) is not None and val >= prune_before:
                    kept[ck] = val
            if kept:
                cleaned[vk] = kept
        changed = cleaned != state
        bucket = dict(cleaned.get(vkey) or {})
        emit: list[dict] = []
        for r in rows:
            csid = str(r.get("session_id") or "")
            prev = bucket.get(csid)
            if r.get("expired"):
                ev_at = _finite_float(r.get("last_event_at"))
                if ev_at is None:
                    ev_at = 0.0
                if isinstance(prev, dict) and _finite_float(prev.get("expired_event_at")) == ev_at:
                    continue
                bucket[csid] = {"at": ts, "expired_event_at": ev_at}
                emit.append(r)
                changed = True
                continue
            last = _finite_float(prev.get("at") if isinstance(prev, dict) else prev)
            if last is not None and (ts - last) < cooldown_s:
                continue
            bucket[csid] = ts
            emit.append(r)
            changed = True
        if bucket:
            cleaned[vkey] = bucket
        if changed:
            _atomic_write_json(cpath, _bound_alert_state(cleaned), root)
        return emit


def stall_alerts(
    project: Path | str,
    *,
    stale_seconds: float = DEFAULT_STALE_SECONDS,
    orphan_ttl_s: float = DEFAULT_ORPHAN_TTL_SECONDS,
    exclude_session: str = "",
    viewer_session: str = "",
    cooldown_s: float = 0.0,
    now: float | None = None,
) -> list[str]:
    root = Path(project)
    sdir = sessions_dir(root)
    try:
        if not sdir.is_dir() or _has_link_in_chain(sdir, root):
            return []
        with os.scandir(sdir) as it:
            has_any = any(e.name.endswith(".liveness.json") for e in it)
        if not has_any:
            return []
    except OSError:
        return []
    ts = _finite_float(now)
    ts = time.time() if ts is None else ts
    skip = safe_session_id(exclude_session)
    viewer = safe_session_id(viewer_session or exclude_session)
    viewer_root = viewer.split(":agent:", 1)[0] if viewer else ""
    def _in_scope(row: dict) -> bool:
        if not viewer_root:
            return True
        par = safe_session_id(row.get("parent_session_id") or "")
        rsid = str(row.get("session_id") or "")
        if not par and ":agent:" in rsid:
            par = safe_session_id(rsid.split(":agent:", 1)[0])
        if not par:
            return True
        return par.split(":agent:", 1)[0] == viewer_root
    all_rows = list_sessions(root, stale_seconds=stale_seconds, now=ts)
    known_sids = {str(r.get("session_id") or "") for r in all_rows}
    stale_rows: list[dict] = []
    for r in all_rows:
        if not r.get("stale") or (skip and r.get("session_id") == skip) or not _in_scope(r):
            continue
        if orphan_ttl_s > 0 and float(r.get("age_s") or 0.0) >= orphan_ttl_s and not _row_has_live_pid(r):
            stale_rows.append({**r, "expired": True})
        else:
            stale_rows.append(r)
    if cooldown_s > 0:
        stale_rows = _filter_cooldown(root, viewer_session or exclude_session, stale_rows, cooldown_s=cooldown_s, ts=ts, known_sids=known_sids)
    return [format_stall_alert(r) for r in stale_rows]


def _pid_uid(pid: int) -> int | None:
    if os.name == "nt":
        return None
    proc_dir = Path("/proc")
    if proc_dir.is_dir():
        try:
            return os.stat(proc_dir / str(pid)).st_uid
        except OSError:
            return None
    with contextlib.suppress(OSError, subprocess.TimeoutExpired, ValueError):
        res = subprocess.run(  # nosec B603 B607 - fixed ps argv.
            ["ps", "-o", "uid=", "-p", str(pid)],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=1.0, check=False,
        )
        raw = (res.stdout or "").strip()
        if res.returncode == 0 and raw.isdigit():
            return int(raw)
    return None


def _pid_has_cookie(pid: int, cookie: str) -> bool | None:
    if os.name == "nt":
        return None
    proc_dir = Path("/proc")
    if not proc_dir.is_dir():
        return None
    needle = f"CE_RUN_COOKIE={cookie}".encode("ascii", errors="ignore")
    try:
        with open(proc_dir / str(pid) / "environ", "rb") as fh:
            raw = fh.read(131072)
    except OSError:
        return False
    return needle in raw.split(b"\x00")


def _verify_pgid_owner(pgid: int, exp_token: str, pu, run_cookie: str = "") -> tuple[bool, str]:
    if not run_cookie:
        return False, "missing-run-cookie"
    if pu.is_protected_pid(pgid, pgid=pgid):
        return False, "protected-pid"
    if os.name != "nt":
        try:
            if os.getpgid(pgid) != pgid:
                return False, "not-pgid-leader"
        except ProcessLookupError:
            return False, "already-exited"
        except OSError:
            return False, "pgid-check-failed"
        if hasattr(os, "getuid"):
            uid = _pid_uid(pgid)
            if uid is None or uid != os.getuid():
                return False, "uid-mismatch"
    live_tok = pid_start_token(pgid)
    if not live_tok or live_tok != exp_token:
        return False, "pid-reuse-mismatch"
    cookie_ok = _pid_has_cookie(pgid, run_cookie)
    if cookie_ok is False:
        return False, "cookie-mismatch"
    return True, ""


def _safe_terminate_pgid(pgid: int, exp_token: str, pu, run_cookie: str = "") -> tuple[bool, str]:
    import signal
    if os.name == "nt":
        ok, why = _verify_pgid_owner(pgid, exp_token, pu, run_cookie)
        if not ok:
            return False, why
        return bool(pu.terminate_process(pgid, tree=True, pgid=pgid, force=True, timeout=2.0)), ""
    ok, why = _verify_pgid_owner(pgid, exp_token, pu, run_cookie)
    if not ok:
        return False, why
    try:
        os.killpg(pgid, signal.SIGTERM)
    except ProcessLookupError:
        return True, "already-exited"
    except OSError:
        return False, "signal-failed"
    deadline = time.monotonic() + 2.0
    wait_ev = threading.Event()
    while time.monotonic() < deadline and pu.pid_alive(pgid):
        wait_ev.wait(0.05)
    if not pu.pid_alive(pgid):
        return True, ""
    ok2, why2 = _verify_pgid_owner(pgid, exp_token, pu, run_cookie)
    if not ok2:
        return False, "pid-reuse-during-reap" if why2 == "pid-reuse-mismatch" else why2
    try:
        os.killpg(pgid, signal.SIGKILL)
    except ProcessLookupError:
        return True, ""
    except OSError:
        return False, "kill-failed"
    end2 = time.monotonic() + 0.5
    while time.monotonic() < end2 and pu.pid_alive(pgid):
        wait_ev.wait(0.02)
    return (not pu.pid_alive(pgid)), ""


def reap_stale(project: Path | str, *, stale_seconds: float = DEFAULT_STALE_SECONDS, orphan_ttl_s: float = DEFAULT_ORPHAN_TTL_SECONDS, now: float | None = None) -> list[dict]:
    """Kill ONLY confirmed stale PGIDs owned by `tool.py run` with matching leader, UID, start token, and cookie."""
    root = Path(project)
    results: list[dict] = []
    pu = _proc_utils()
    for row in list_sessions(root, stale_seconds=stale_seconds, now=now):
        if not row.get("stale"):
            continue
        sid, pgid, owner, exp = str(row.get("session_id") or ""), row.get("pgid"), str(row.get("owner") or ""), str(row.get("pid_start_token") or "")
        cookie = str(row.get("run_cookie") or "")
        if owner != OWNER_TAG:
            if orphan_ttl_s > 0 and float(row.get("age_s") or 0.0) >= orphan_ttl_s:
                record_heartbeat(root, sid, event="expire", in_flight_tool="", clear_timeout=True, clear_pgid=True, status="expired", now=now)
                results.append({"session_id": sid, "action": "expired", "reason": "orphan-ttl"})
            else:
                results.append({"session_id": sid, "action": "skipped", "reason": "unowned"})
        elif type(pgid) is not int or pgid <= 1:
            if orphan_ttl_s > 0 and float(row.get("age_s") or 0.0) >= orphan_ttl_s:
                record_heartbeat(root, sid, event="expire", in_flight_tool="", clear_timeout=True, clear_pgid=True, status="expired", now=now)
                results.append({"session_id": sid, "action": "expired", "reason": "orphan-ttl"})
            else:
                results.append({"session_id": sid, "action": "skipped", "reason": "no-pgid"})
        elif not exp:
            if orphan_ttl_s > 0 and float(row.get("age_s") or 0.0) >= orphan_ttl_s:
                record_heartbeat(root, sid, event="expire", in_flight_tool="", clear_timeout=True, clear_pgid=True, status="expired", now=now)
                results.append({"session_id": sid, "action": "expired", "reason": "orphan-ttl"})
            else:
                results.append({"session_id": sid, "action": "skipped", "reason": "missing-start-token"})
        elif not cookie:
            if orphan_ttl_s > 0 and float(row.get("age_s") or 0.0) >= orphan_ttl_s:
                record_heartbeat(root, sid, event="expire", in_flight_tool="", clear_timeout=True, clear_pgid=True, status="expired", now=now)
                results.append({"session_id": sid, "action": "expired", "reason": "orphan-ttl"})
            else:
                results.append({"session_id": sid, "action": "skipped", "reason": "missing-run-cookie"})
        elif pu.is_protected_pid(pgid, pgid=pgid):
            if orphan_ttl_s > 0 and float(row.get("age_s") or 0.0) >= orphan_ttl_s:
                record_heartbeat(root, sid, event="expire", in_flight_tool="", clear_timeout=True, clear_pgid=True, status="expired", now=now)
                results.append({"session_id": sid, "action": "expired", "reason": "orphan-ttl"})
            else:
                results.append({"session_id": sid, "action": "skipped", "reason": "protected-pid"})
        elif not pu.pid_alive(pgid):
            record_heartbeat(root, sid, event="reap", in_flight_tool="", clear_timeout=True, clear_pgid=True, status="done", now=now)
            results.append({"session_id": sid, "pgid": pgid, "action": "skipped", "reason": "already-exited"})
        else:
            ok, why = _verify_pgid_owner(pgid, exp, pu, cookie)
            if not ok:
                if orphan_ttl_s > 0 and float(row.get("age_s") or 0.0) >= orphan_ttl_s:
                    record_heartbeat(root, sid, event="expire", in_flight_tool="", clear_timeout=True, clear_pgid=True, status="expired", now=now)
                    results.append({"session_id": sid, "pgid": pgid, "action": "expired", "reason": why})
                else:
                    results.append({"session_id": sid, "pgid": pgid, "action": "skipped", "reason": why})
            else:
                killed, err = _safe_terminate_pgid(pgid, exp, pu, cookie)
                if err and err != "already-exited":
                    results.append({"session_id": sid, "pgid": pgid, "action": "skipped", "reason": err})
                else:
                    record_heartbeat(root, sid, event="reap", in_flight_tool="", clear_timeout=True, clear_pgid=True, status="reaped", now=now)
                    results.append({"session_id": sid, "pgid": pgid, "action": "reaped", "killed": bool(killed)})
    return results


def resolve_project(explicit: Path | None = None) -> Path:
    if explicit is not None:
        return Path(explicit).expanduser().resolve()
    env_proj = os.environ.get("CHAOS_ENGINE_PROJECT_DIR", "").strip()
    if env_proj:
        return Path(env_proj).expanduser().resolve()
    cwd = Path.cwd().resolve()
    for cand in (cwd, *cwd.parents):
        if (cand / ".chaos-engine").is_dir() or (cand / ".chaos-engine-state").is_dir() or (cand / ".git").exists():
            return cand
    return cwd


def main(argv: list[str] | None = None) -> int:
    import argparse
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in {"-h", "--help"}:
        print("usage: tool.py agents status [--stale-seconds 300] [--json] [--reap-stale] [--project DIR]")
        return 0 if args else 2
    if args[0] != "status":
        print(f"agents: unknown subcommand {args[0]}", file=sys.stderr)
        return 2
    p = argparse.ArgumentParser(prog="tool.py agents status")
    p.add_argument("--stale-seconds", type=float, default=DEFAULT_STALE_SECONDS)
    p.add_argument("--json", action="store_true")
    p.add_argument("--reap-stale", action="store_true")
    p.add_argument("--project", type=Path, default=None)
    ns = p.parse_args(args[1:])
    if not math.isfinite(ns.stale_seconds) or ns.stale_seconds <= 0:
        print("agents status: --stale-seconds must be positive", file=sys.stderr)
        return 2
    project = resolve_project(ns.project)
    reaped = reap_stale(project, stale_seconds=ns.stale_seconds) if ns.reap_stale else []
    rows = list_sessions(project, stale_seconds=ns.stale_seconds)
    alerts = [format_stall_alert(r) for r in rows if r.get("stale")]
    if ns.json:
        print(json.dumps({"sessions": rows, "stale_count": len(alerts), "alerts": alerts, "reaped": reaped}, sort_keys=True))
        return 0
    if not rows:
        print("agents: no sessions recorded")
        return 0
    for r in rows:
        st = "stale" if r.get("stale") else str(r.get("status") or "ok")
        print(f"{r.get('session_id')} host={r.get('host') or '-'} status={st} age={r.get('age_s')}s tool={r.get('in_flight_tool') or '-'}")
    for a in alerts:
        print(a)
    for item in reaped:
        print(f"reap {item.get('session_id')}: {item.get('action')} ({item.get('reason', 'ok')})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
