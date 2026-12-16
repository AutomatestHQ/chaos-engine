"""Cross-OS plan watch pane. One pane per terminal tab/window. Stdlib only."""

from __future__ import annotations

import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import threading
import time
import unicodedata
from collections.abc import Mapping
from pathlib import Path, PosixPath, WindowsPath

# Path() follows live os.name and cannot construct WindowsPath on POSIX.
_Path = WindowsPath if os.name == "nt" else PosixPath
_DIR = str(Path(__file__).resolve().parent)
_ROOT = str(Path(_DIR).parent)
for _entry in (_DIR, _ROOT):
    if _entry not in sys.path:
        sys.path.insert(0, _entry)

import proc_utils  # noqa: E402
import user_paths  # noqa: E402

PANE_MODES, PANE_POSITIONS = ("auto", "bottom", "split-only", "window", "off"), ("bottom", "top", "right", "left")
MIN_PANE_ROWS, MAX_PANE_ROWS, DEFAULT_PANE_ROWS, MIN_PANE_COLS, MAX_PANE_COLS, DEFAULT_PANE_COLS = 4, 40, 10, 24, 80, 40
LOCK_SECONDS = 10.0
HEARTBEAT_STALE_SECONDS = 12.0
IDE_TERM_PROGRAMS = frozenset({"vscode", "cursor", "antigravity", "jetbrains-jediterm"})
_LIVE_TTY_CACHE: dict[tuple[int, int, str, str], str] = {}
_THREAD_LOCKS: dict[str, threading.RLock] = {}


def _env_bool(env: Mapping[str, str], name: str, default: bool) -> bool:
    raw = env.get(name)
    if raw is None or not str(raw).strip():
        return default
    token = str(raw).strip().casefold()
    return True if token in {"1", "true", "yes", "on"} else (False if token in {"0", "false", "no", "off"} else default)


def _resolved(project: _Path, env: Mapping[str, str]) -> dict:
    try:
        import install_config

        resolved = install_config.resolve_config(_Path(project), environ=dict(env))
        values = getattr(resolved, "values", None)
        return dict(values) if isinstance(values, Mapping) else {}
    except Exception:
        return {}


def _flags(project: _Path, env: Mapping[str, str], values: Mapping[str, object] | None = None) -> tuple[bool, bool]:
    cfg = _resolved(project, env) if values is None else values
    sticky = bool(cfg["plan.sticky_checklist"]) if "plan.sticky_checklist" in cfg else _env_bool(env, "CHAOS_ENGINE_STICKY_CHECKLIST", True)
    pane = bool(cfg["plan.auto_pane"]) if "plan.auto_pane" in cfg else _env_bool(env, "CHAOS_ENGINE_PLAN_AUTO_PANE", True)
    return sticky, pane


def _pane_mode(project: _Path, env: Mapping[str, str], values: Mapping[str, object] | None = None) -> str:
    raw = env.get("CHAOS_ENGINE_PLAN_PANE_MODE")
    if raw is not None and str(raw).strip():
        token = str(raw).strip().casefold()
        return token if token in PANE_MODES else "auto"
    cfg = _resolved(project, env) if values is None else values
    token = str(cfg.get("plan.pane_mode") or "").strip().casefold()
    return token if token in PANE_MODES else "auto"


def _disabled(project: _Path, env: Mapping[str, str], values: Mapping[str, object] | None = None) -> bool:
    if str(env.get("CI") or "").strip() or str(env.get("CHAOS_ENGINE_TEST_REPO_GUARD") or "").strip() or env.get("TERM") == "dumb":
        return True
    cfg = _resolved(project, env) if values is None else values
    return _pane_mode(project, env, cfg) == "off" or not all(_flags(project, env, cfg))


def _windows() -> bool:
    return os.name == "nt"


def _desktop_surface(env: Mapping[str, str]) -> str:
    return str(env.get("DISPLAY") or env.get("WAYLAND_DISPLAY") or ("darwin" if sys.platform == "darwin" else ("win32" if _windows() else "")))

def _desktop_available(env: Mapping[str, str]) -> bool:
    return bool(_desktop_surface(env))


def _repo_token(project: _Path) -> str:
    try:
        base = str(Path(project).resolve())
    except OSError:
        base = str(project)
    return hashlib.sha1(base.encode("utf-8")).hexdigest()[:12]


def _fd_tty(fd: int) -> str:
    try:
        if os.isatty(fd):
            name = os.ttyname(fd)
            if name and name != "/dev/tty":
                return name
    except (AttributeError, OSError, ValueError):
        pass
    return ""


def _discover_live_tty_key(proc_root: Path | None = None) -> str:
    """Resolve the controlling TTY or Windows Console HWND for the hosting terminal tab."""
    if _windows():
        try:
            import ctypes

            hwnd = int(ctypes.windll.kernel32.GetConsoleWindow() or 0)
            if hwnd:
                return f"conhwnd:{hwnd}"
        except Exception:
            pass
        return ""
    if proc_root is None:
        for fd in (0, 1, 2):
            if tp := _fd_tty(fd):
                return f"tty:{tp}"
    proot = Path("/proc") if proc_root is None else Path(proc_root)
    if proot.is_dir():
        pid = os.getpid()
        seen: set[int] = set()
        for _ in range(16):
            if pid <= 1 or pid in seen:
                break
            seen.add(pid)
            pdir = proot / str(pid)
            for fd_name in ("0", "1", "2"):
                try:
                    target = os.readlink(pdir / "fd" / fd_name)
                except OSError:
                    continue
                if not target.endswith(" (deleted)") and (
                    target.startswith("/dev/pts/") or (target.startswith("/dev/tty") and target != "/dev/tty")
                ):
                    return f"tty:{target}"
            try:
                stat_txt = (pdir / "stat").read_text(encoding="utf-8")
            except OSError:
                break
            rparen = stat_txt.rfind(")")
            if rparen < 0:
                break
            fields = stat_txt[rparen + 2 :].split()
            if len(fields) < 5:
                break
            tty_nr = int(fields[4]) if fields[4].lstrip("-").isdigit() else 0
            if tty_nr > 0:
                maj, minr = (tty_nr >> 8) & 0xFF, (tty_nr & 0xFF) | ((tty_nr >> 12) & 0xFFF00)
                if 136 <= maj <= 143:
                    cand = f"/dev/pts/{(maj - 136) * 256 + minr}"
                    if proc_root is not None or os.path.exists(cand):
                        return f"tty:{cand}"
                elif maj == 4 and 1 <= minr <= 63:
                    return f"tty:/dev/tty{minr}"
            pid = int(fields[1]) if fields[1].isdigit() else 0
        return ""
    ckey = (os.getpid(), os.getppid(), os.name, sys.platform)
    if ckey in _LIVE_TTY_CACHE:
        return _LIVE_TTY_CACHE[ckey]
    cur_pid = os.getppid()
    found = ""
    for _ in range(12):
        if cur_pid <= 1:
            break
        try:
            proc = subprocess.run(
                ["ps", "-o", "ppid=,tty=", "-p", str(cur_pid)],
                capture_output=True,
                text=True,
                timeout=0.4,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            break
        parts = (proc.stdout or "").strip().split()
        if len(parts) >= 2 and parts[1] not in {"?", "??", "-"}:
            dev = parts[1] if parts[1].startswith("/dev/") else f"/dev/{parts[1]}"
            found = f"tty:{dev}"
            break
        cur_pid = int(parts[0]) if parts and parts[0].isdigit() else 0
    _LIVE_TTY_CACHE[ckey] = found
    return found


def _window_key(env: Mapping[str, str], project: _Path | None = None) -> str:
    if tk := str(env.get("CHAOS_ENGINE_PLAN_TERMINAL_KEY") or "").strip():
        return tk
    if mx := str(env.get("CHAOS_ENGINE_PLAN_MUX") or "").strip():
        return f"mux:{mx}"
    if raw_tmux := str(env.get("TMUX") or "").strip():
        pane_or_tmux = str(env.get("TMUX_PANE") or raw_tmux).strip()
        if "," in raw_tmux:
            sock_path = raw_tmux.split(",", 1)[0].strip()
            sock_name = Path(sock_path).name if sock_path else ""
            if sock_name not in {"", "default"}:
                return f"tmux:{sock_name}:{pane_or_tmux}"
        return f"tmux:{pane_or_tmux}"
    if env.get("ZELLIJ"):
        zp = str(env.get("ZELLIJ_PANE_ID") or "").strip()
        return "zellij:" + str(env.get("ZELLIJ_SESSION_NAME") or env.get("ZELLIJ")) + (f":{zp}" if zp else "")
    if env.get("KITTY_WINDOW_ID"):
        return "kitty:" + str(env["KITTY_WINDOW_ID"])
    if env.get("WEZTERM_PANE"):
        return "wezterm:" + str(env["WEZTERM_PANE"])
    if env.get("WT_SESSION"):
        return "wt:" + str(env["WT_SESSION"])
    if sys.platform == "darwin" and (env.get("ITERM_SESSION_ID") or env.get("TERM_PROGRAM") == "iTerm.app"):
        if iid := str(env.get("ITERM_SESSION_ID") or "").strip():
            return "iterm:" + iid
        if (env is os.environ or env.get("CHAOS_ENGINE_PROBE_TTY") == "1") and (live_tty := _discover_live_tty_key()):
            return live_tty
        return "iterm:current"
    for ek, pfx in (
        ("TERM_SESSION_ID", "apple-term:"), ("TILIX_ID", "tilix:"), ("GNOME_TERMINAL_SCREEN", "gnome-term:"),
        ("ALACRITTY_WINDOW_ID", "alacritty:"), ("TERMINATOR_UUID", "terminator:"), ("WINDOWID", "xwin:"), ("VSCODE_IPC_HOOK_CLI", "vscode-ipc:"),
    ):
        if val := str(env.get(ek) or "").strip():
            return pfx + (hashlib.sha1(val.encode("utf-8")).hexdigest()[:12] if len(val) > 32 else val)
    if env.get("KONSOLE_DBUS_SESSION"):
        svc = str(env.get("KONSOLE_DBUS_SERVICE") or "").strip()
        return "konsole:" + (f"{svc}:" if svc else "") + str(env["KONSOLE_DBUS_SESSION"])
    if (env is os.environ or env.get("CHAOS_ENGINE_PROBE_TTY") == "1") and (live_tty := _discover_live_tty_key()):
        return live_tty
    surface = _desktop_surface(env)
    if surface:
        return f"desktop:{surface}:{_repo_token(project or Path.cwd())}"
    return f"proc:{os.getppid()}" if env is os.environ else ""


resolve_terminal_key = _window_key


def _is_ide(env: Mapping[str, str]) -> bool:
    program = str(env.get("TERM_PROGRAM") or "").strip().casefold()
    if program in IDE_TERM_PROGRAMS:
        return True
    if program.startswith(("vscode", "cursor", "antigravity")):
        return True
    return bool(env.get("VSCODE_PID") or env.get("CURSOR_TRACE_ID") or env.get("ANTIGRAVITY"))


def _pid_alive(pid: object) -> bool:
    return proc_utils.pid_alive(pid)


def _key_hash(key: str) -> str:
    clean = str(key or "local").strip() or "local"
    return hashlib.sha1(clean.encode("utf-8")).hexdigest()[:16]


def scoped_sentinel_path(project: _Path, key: str) -> _Path:
    return user_paths.workspace_state_dir(_Path(project)) / "plan-panes" / f"{_key_hash(key)}.json"


def sentinel_path(project: _Path, key: str | None = None) -> _Path:
    if key is not None:
        return scoped_sentinel_path(project, key)
    return user_paths.workspace_state_dir(_Path(project)) / "plan-pane.json"


def _scoped_from_legacy(legacy_path: _Path, key: str) -> _Path:
    return legacy_path.parent / "plan-panes" / f"{_key_hash(key)}.json"


def _read(path: _Path) -> dict:
    if not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return payload if isinstance(payload, dict) else {}


def read_sentinel(project: _Path, key: str | None = None) -> dict:
    if key:
        if scoped := _read(scoped_sentinel_path(project, key)):
            return scoped
        legacy = _read(sentinel_path(project))
        return legacy if legacy.get("key") == key else {}
    return _read(sentinel_path(project))


_ATOMIC_SEQ = __import__("itertools").count()


def _atomic(path: _Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    body = json.dumps(payload, sort_keys=True) + "\n"
    temporary: _Path | None = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.{next(_ATOMIC_SEQ)}.tmp")
    try:
        temporary.write_text(body, encoding="utf-8", newline="\n")
        for attempt in range(4):
            try:
                temporary.replace(path)
                temporary = None
                return
            except PermissionError:
                if attempt >= 3:
                    raise
                time.sleep(0.05 * (attempt + 1))
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass


def _pid_matches_record(doc: dict) -> bool:
    pid = doc.get("pid")
    if not _pid_alive(pid):
        return False
    rec_tok = str(doc.get("proc_start") or "")
    if rec_tok and (live_tok := proc_utils.pid_start_token(pid)):
        return rec_tok == live_tok
    return True


def _ctl_alive(ctl: dict, current_now: float | None = None) -> bool:
    if not ctl or not _pid_matches_record(ctl):
        return False
    hb = ctl.get("heartbeatAt")
    if hb is not None:
        now = time.time() if current_now is None else current_now
        try:
            if now - float(hb) > HEARTBEAT_STALE_SECONDS * 3:
                return False
        except (TypeError, ValueError):
            pass
    return True


def _record_can_terminate(doc: dict, current_now: float) -> bool:
    pid = doc.get("pid")
    if not _pid_matches_record(doc) or int(pid) == os.getpid():
        return False
    if doc.get("proc_start") and proc_utils.pid_start_token(pid):
        return True
    hb = next((doc.get(k) for k in ("heartbeatAt", "heartbeat_at", "updatedAt", "started_at") if doc.get(k) is not None), None)
    if hb is not None:
        try:
            return (current_now - float(hb)) <= HEARTBEAT_STALE_SECONDS * 10
        except (TypeError, ValueError):
            return False
    return True


def _payload_active(payload: dict, key: str, current_now: float) -> bool:
    if not payload or payload.get("key") != key:
        return False
    heartbeat = payload.get("heartbeatAt") if payload.get("heartbeatAt") is not None else payload.get("heartbeat_at")
    if _pid_matches_record(payload):
        if heartbeat is not None:
            try:
                if current_now - float(heartbeat) > HEARTBEAT_STALE_SECONDS * 3:
                    return False
            except (TypeError, ValueError):
                pass
        return True
    launching = payload.get("launching_at")
    if launching is None:
        return False
    try:
        return current_now - float(launching) < LOCK_SECONDS
    except (TypeError, ValueError):
        return False


def _already(path: _Path, key: str, *, now: float | None = None) -> bool:
    if not key:
        return False
    current_now = time.time() if now is None else now
    scoped = _scoped_from_legacy(path, key)
    if _payload_active(_read(scoped), key, current_now):
        return True
    return _payload_active(_read(path), key, current_now)


def _build_sentinel_payload(prior: dict, key: str, *, project: _Path | None = None, position: str | None = None, size: int | None = None) -> dict:
    now = time.time()
    pos, sz = (position or str(prior.get("position") or "bottom")), (size if size is not None else prior.get("size"))
    payload: dict = {
        "key": key,
        "pid": os.getpid(),
        "started_at": now,
        "heartbeatAt": now,
        "project": str(project or ""),
        "position": pos if pos in PANE_POSITIONS else "bottom",
    }
    if ptok := proc_utils.pid_start_token(os.getpid()):
        payload["proc_start"] = ptok
    if isinstance(sz, int) and sz > 0:
        payload["size"] = sz
    if pid := next((str(os.environ[k]).strip() for k in ("TMUX_PANE", "WEZTERM_PANE", "KITTY_WINDOW_ID") if os.environ.get(k)), ""):
        payload["pane_id"] = pid
    return payload


def _write_sentinel(path: _Path, key: str, *, project: _Path | None = None, position: str | None = None, size: int | None = None) -> None:
    proj = project or path.parent.parent
    scoped = _scoped_from_legacy(path, key)
    prior = _read(scoped) or (_read(path) if _read(path).get("key") == key else {})
    payload = _build_sentinel_payload(prior, key, project=proj, position=position, size=size)
    _atomic(scoped, payload)
    cur_leg = _read(path)
    if not _payload_active(cur_leg, str(cur_leg.get("key") or ""), time.time()) or cur_leg.get("key") in {key, None, ""}:
        _atomic(path, payload)


def touch_watch_heartbeat(project: _Path, key: str | None = None) -> None:
    now = time.time()
    legacy = sentinel_path(project)
    targets: list[_Path] = [legacy]
    if key:
        targets.insert(0, scoped_sentinel_path(project, key))
    else:
        panes_dir = legacy.parent / "plan-panes"
        if panes_dir.is_dir():
            targets.extend(panes_dir.glob("*.json"))
    mux_dir = legacy.parent / "plan-mux"
    if mux_dir.is_dir():
        targets.extend(mux_dir.glob("*.json"))
    targets.append(legacy.parent / "plan-mux-ctl.json")
    seen: set[str] = set()
    for path in targets:
        ps = str(path)
        if ps in seen:
            continue
        seen.add(ps)
        payload = _read(path)
        if payload.get("pid") == os.getpid():
            payload["heartbeatAt"] = now
            _atomic(path, payload)


def _write_lock(path: _Path, key: str, *, position: str = "bottom", size: int | None = None) -> None:
    lock_doc = {"key": key, "launching_at": time.time(), "launcher_pid": os.getpid(), "position": position, **({"size": size} if isinstance(size, int) and size > 0 else {})}
    if key:
        _atomic(_scoped_from_legacy(path, key), lock_doc)
    cur_legacy = _read(path)
    if not _pid_alive(cur_legacy.get("pid")) or cur_legacy.get("key") == key:
        _atomic(path, lock_doc)


def _clear_lock(path: _Path, key: str) -> None:
    for tgt in ([_scoped_from_legacy(path, key), path] if key else [path]):
        payload = _read(tgt)
        if payload.get("key") == key and "pid" not in payload and payload.get("launcher_pid") == os.getpid():
            _q(tgt.unlink)


def _restore_or_unlink_legacy_sentinel(legacy: _Path) -> None:
    panes_dir = legacy.parent / "plan-panes"
    if panes_dir.is_dir():
        for cand in sorted(panes_dir.glob("*.json")):
            if (doc := _read(cand)) and _ctl_alive(doc):
                _atomic(legacy, doc)
                return
    _q(legacy.unlink)


def write_watch_sentinel(project: _Path, key: str, *, position: str | None = None, size: int | None = None) -> None:
    _write_sentinel(sentinel_path(project), key, project=_Path(project), position=position, size=size)


def clear_watch_sentinel(project: _Path, key: str | None = None) -> bool:
    legacy = sentinel_path(project)
    cleared = False
    panes_dir = legacy.parent / "plan-panes"
    scoped_candidates: list[_Path] = []
    if key:
        scoped_candidates.append(scoped_sentinel_path(project, key))
    elif panes_dir.is_dir():
        scoped_candidates.extend(panes_dir.glob("*.json"))
    for sp in scoped_candidates:
        if _read(sp).get("pid") == os.getpid():
            try:
                sp.unlink()
                cleared = True
            except OSError:
                pass
    if _read(legacy).get("pid") == os.getpid():
        _restore_or_unlink_legacy_sentinel(legacy)
        cleared = True
    return cleared


def close_watch(project: _Path, key: str | None = None, *, env: Mapping[str, str] | None = None) -> str:
    root = _Path(project)
    eff_key = key if key is not None else (_window_key(env, root) if env is not None else "")
    legacy = sentinel_path(root)
    scoped = scoped_sentinel_path(root, eff_key) if eff_key else None
    payload = (_read(scoped) if scoped is not None else {}) or _read(legacy)
    if eff_key and scoped is not None and not _read(scoped) and payload.get("key") not in {"", None, eff_key}:
        return "idle"
    if not payload:
        return "idle"
    pid = payload.get("pid")
    if _record_can_terminate(payload, time.time()):
        proc_utils.terminate_process(int(pid), tree=True, timeout=0.5)
    unlinked = False
    if scoped is not None and scoped.is_file():
        try:
            scoped.unlink()
            unlinked = True
        except OSError:
            pass
    leg_doc = _read(legacy)
    if leg_doc and (not eff_key or leg_doc.get("key") == eff_key or leg_doc.get("pid") == pid):
        _restore_or_unlink_legacy_sentinel(legacy)
        unlinked = True
    return "closed" if unlinked else "stale"


def live_watchers(project: _Path) -> list[dict]:
    """Return deduplicated active watch-pane / mux-dock records across all open tabs."""
    state = user_paths.workspace_state_dir(_Path(project))
    now = time.time()
    by_pid: dict[tuple[int, str], dict] = {}
    candidates: list[_Path] = []
    for sub in ("plan-panes", "plan-mux"):
        d = state / sub
        if d.is_dir():
            candidates.extend(sorted(d.glob("*.json")))
    candidates.extend([state / "plan-pane.json", state / "plan-mux-ctl.json"])
    for path in candidates:
        doc = _read(path)
        pid = doc.get("pid")
        if not _pid_matches_record(doc):
            continue
        hb = doc.get("heartbeatAt")
        if hb is not None:
            try:
                if now - float(hb) > HEARTBEAT_STALE_SECONDS * 3:
                    continue
            except (TypeError, ValueError):
                pass
        wkey = str(doc.get("key") or doc.get("terminalKey") or (f"mux:{doc['mux_id']}" if doc.get("mux_id") else ""))
        ident = (int(pid), wkey)
        if ident not in by_pid:
            by_pid[ident] = doc
    return list(by_pid.values())


def _quoted(cmd: list[str]) -> str:
    return " ".join(shlex.quote(part) for part in cmd)


def _run(argv: list[str], *, cwd: str | None = None) -> str:
    kwargs: dict[str, object] = {"timeout": 2, "check": False, "capture_output": True}
    if cwd is not None:
        kwargs["cwd"] = cwd
    proc = subprocess.run(argv, **kwargs)
    rc = getattr(proc, "returncode", 0)
    return "failed" if isinstance(rc, int) and rc != 0 else "launched"


def _popen(argv: list[str], *, cwd: str | None = None, **kwargs: object) -> str:
    if cwd is not None:
        kwargs["cwd"] = cwd
    subprocess.Popen(
        argv,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        **kwargs,
    )
    return "launched"


_TMUX_WIDTH_CACHE: dict[str, tuple[float, str, int | None]] = {}


def invalidate_tmux_width_cache() -> None:
    _TMUX_WIDTH_CACHE.clear()


def _tmux_prefix(env: Mapping[str, str]) -> tuple[list[str], bool]:
    raw = str(env.get("TMUX") or "").strip()
    sock = raw.split(",", 1)[0].strip() if raw else ""
    real = bool(sock and os.path.exists(sock))
    if real and Path(sock).name not in {"", "default"}:
        return ["tmux", "-S", sock], True
    return ["tmux"], real


def _query_tmux_pane_min_width(env: Mapping[str, str] | None = None) -> tuple[str, int | None]:
    eff = os.environ if env is None else env
    if not eff.get("TMUX") or not shutil.which("tmux"):
        return "", None
    tpfx, real_sock = _tmux_prefix(eff)
    if not real_sock:
        return "", None
    tp = str(eff.get("TMUX_PANE") or "").strip()
    ck = f"{eff.get('TMUX')}|{tp}"
    now = time.monotonic()
    hit = _TMUX_WIDTH_CACHE.get(ck)
    if hit is not None and (now - hit[0]) < 5.0:
        return hit[1], hit[2]
    tgt = ["-t", tp] if tp.startswith("%") else []
    try:
        info = subprocess.run([*tpfx, "display-message", *tgt, "-p", "#{session_name}	#{pane_tty}	#{window_width}	#{pane_width}"], capture_output=True, text=True, timeout=0.4, check=False)
        if info.returncode != 0 or not info.stdout.strip():
            _TMUX_WIDTH_CACHE[ck] = (now, "", None)
            return "", None
        parts = info.stdout.strip().split("	")
        sess_name, pane_tty = parts[0], (parts[1] if len(parts) > 1 else "")
        win_w = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 0
        pane_w = int(parts[3]) if len(parts) > 3 and parts[3].isdigit() else 0
        cl = subprocess.run([*tpfx, "list-clients", *(["-t", sess_name] if sess_name else []), "-F", "#{client_width}	#{client_flags}"], capture_output=True, text=True, timeout=0.4, check=False)
        active_w: list[int] = []
        all_w: list[int] = []
        if cl.returncode == 0:
            for ln in cl.stdout.splitlines():
                cols_s, _, flags_s = ln.partition("	")
                if cols_s.strip().isdigit() and (cw := int(cols_s.strip())) > 0:
                    all_w.append(cw)
                    if "ignore-size" not in {f.strip() for f in flags_s.split(",") if f.strip()}:
                        active_w.append(cw)
        pool = active_w or all_w
        if not pool:
            _TMUX_WIDTH_CACHE[ck] = (now, pane_tty, None)
            return pane_tty, None
        min_cw = min(pool)
        eff_w = max(MIN_PANE_COLS, int(pane_w * min_cw / win_w)) if (win_w > 0 and 0 < pane_w < win_w) else min_cw
        _TMUX_WIDTH_CACHE[ck] = (now, pane_tty, eff_w)
        return pane_tty, eff_w
    except Exception:
        return "", None


def tmux_client_min_width(env: Mapping[str, str] | None = None) -> int | None:
    return _query_tmux_pane_min_width(env)[1]


def clamp_tmux_tty_width(fd: int, cols: int, env: Mapping[str, str] | None = None) -> int:
    pane_tty, eff_w = _query_tmux_pane_min_width(env)
    if eff_w is None or eff_w <= 0:
        return cols
    if pane_tty:
        try:
            if os.ttyname(fd) != pane_tty:
                return cols
        except OSError:
            return cols
    return max(20, min(cols, eff_w))


def _apple_escape(text: str) -> str:
    clean = "".join(ch if (ord(ch) >= 32 or ch == "\t") else " " for ch in str(text or ""))
    return clean.replace("\\", "\\\\").replace('"', '\\"')


def _spawn_native(cmd: list[str], env: Mapping[str, str], *, position: str = "bottom", size: int = DEFAULT_PANE_ROWS, cwd: str | None = None) -> str:
    pos = position if position in PANE_POSITIONS else "bottom"
    hz, bef, q = pos in {"bottom", "top"}, pos in {"top", "left"}, _quoted(cmd)
    dim, pc = _cl(size, *((MIN_PANE_ROWS, MAX_PANE_ROWS) if hz else (MIN_PANE_COLS, MAX_PANE_COLS))), ("28" if hz else "30")
    if env.get("TMUX") and shutil.which("tmux"):
        tpfx, real_sock = _tmux_prefix(env)
        tp = str(env.get("TMUX_PANE") or "").strip()
        tgt = ["-t", tp] if (real_sock and tp.startswith("%")) else []
        cwd_args = ["-c", cwd] if (real_sock and cwd) else []
        r = _run([*tpfx, "split-window", "-v" if hz else "-h", *(["-b"] if bef else []), "-l", str(dim), *tgt, *cwd_args, "-d", q], cwd=cwd)
        if real_sock:
            _q(subprocess.run, [*tpfx, "set-option", "-gq", "mouse", "on"], timeout=1, check=False)
        return r
    kw = str(env.get("KITTY_WINDOW_ID") or "").strip()
    kto = str(env.get("KITTY_LISTEN_ON") or "").strip()
    wp = str(env.get("WEZTERM_PANE") or "").strip()
    for ek, bn, av in (
        ("ZELLIJ", "zellij", ["zellij", "action", "new-pane", "--direction", {"bottom": "down", "top": "up", "right": "right", "left": "left"}[pos], *(["--cwd", cwd] if cwd else []), "--", *cmd]),
        ("KITTY_WINDOW_ID", "kitty", ["kitty", "@", *(["--to", kto] if kto else []), "launch", "--type=window", *([f"--match=id:{kw}"] if kw.isdigit() else []), *([f"--cwd={cwd}"] if cwd else []), "--location=" + ("hsplit" if hz else "vsplit"), f"--bias={pc}", *(["--before"] if bef else []), "--keep-focus", *cmd]),
        ("WEZTERM_PANE", "wezterm", ["wezterm", "cli", "split-pane", *(["--pane-id", wp] if wp.isdigit() else []), *(["--cwd", cwd] if cwd else []), f"--{pos}", "--percent", pc, "--", *cmd]),
        ("TILIX_ID", "tilix", ["tilix", "--action=" + ("session-add-down" if hz else "session-add-right"), "-e", q]),
    ):
        if env.get(ek) and shutil.which(bn):
            return _run(av, cwd=cwd)
    if _windows() and env.get("WT_SESSION") and shutil.which("wt"):
        w_id = str(env.get("CHAOS_ENGINE_WT_WINDOW") or env.get("WT_WINDOW_ID") or "0").strip() or "0"
        return _popen(["wt", "-w", w_id, "sp", "-H" if hz else "-V", "-s", f"0.{pc}", *(["-d", cwd] if cwd else []), "--title", "ChaosEngine Plan", *cmd], cwd=cwd, creationflags=0x08000008)
    if sys.platform == "darwin" and (env.get("ITERM_SESSION_ID") or env.get("TERM_PROGRAM") == "iTerm.app") and shutil.which("osascript"):
        ax, esc = ("horizontally" if hz else "vertically"), _apple_escape(q)
        raw_sid = str(env.get("ITERM_SESSION_ID") or "").strip()
        uid = _apple_escape(raw_sid.split(":", 1)[-1].strip()) if raw_sid else ""
        if uid:
            script = (
                'tell application "iTerm2"\n'
                "  repeat with w in windows\n"
                "    repeat with t in tabs of w\n"
                "      repeat with s in sessions of t\n"
                f'        if unique ID of s is "{uid}" then\n'
                f'          tell s to split {ax} with default profile command "{esc}"\n'
                "          return\n"
                "        end if\n"
                "      end repeat\n"
                "    end repeat\n"
                "  end repeat\n"
                f'  tell current session of current window to split {ax} with default profile command "{esc}"\n'
                "end tell"
            )
        else:
            script = f'tell application "iTerm2" to tell current session of current window to split {ax} with default profile command "{esc}"'
        return _run(["osascript", "-e", script], cwd=cwd)
    return ""


def _estimate_geometry(project: _Path, *, terminal_key: str = "") -> tuple[int, int]:
    try:
        import plan_cli
        import plan_model
        import plan_render

        task = plan_cli.latest_active_task(root=Path(project), terminal_key=terminal_key)
        plan = plan_model.load(task) if task else None
        return plan_render.estimate_geometry(plan, default_cols=96)
    except Exception:
        return 96, 26


def _spawn_desktop(
    cmd: list[str],
    env: Mapping[str, str],
    *,
    explicit_user: bool = False,
    geometry: tuple[int, int] | None = None,
    cwd: str | None = None,
) -> str:
    if not explicit_user and _is_ide(env):
        return ""
    cols, rows = geometry or (96, 26)
    quoted = _quoted(cmd)
    if _windows():
        if shutil.which("wt"):
            return _popen(
                ["wt", "--size", f"{cols},{rows}", "--title", "ChaosEngine Plan", *cmd],
                cwd=cwd,
                creationflags=0x00000010,  # CREATE_NEW_CONSOLE
            )
        return _popen(
            ["cmd", "/d", "/c", "start", "ChaosEngine Plan", *cmd],
            cwd=cwd,
            creationflags=0x00000010,  # CREATE_NEW_CONSOLE
        )
    if sys.platform == "darwin":
        if not shutil.which("osascript"):
            return ""
        escaped = _apple_escape(quoted)
        if str(env.get("TERM_PROGRAM") or "") == "iTerm.app":
            script = f'tell application "iTerm2" to create window with default profile command "{escaped}"'
        else:
            script = f'tell application "Terminal" to do script "{escaped}"'
        return _popen(["osascript", "-e", script], cwd=cwd)
    if not _desktop_surface(env):
        return ""
    candidates = (
        ("gnome-terminal", ["gnome-terminal", "--hide-menubar", "--title=ChaosEngine Plan", f"--geometry={cols}x{rows}", "--", *cmd]),
        ("xfce4-terminal", ["xfce4-terminal", "--hide-scrollbar", "--hide-menubar", "--title=ChaosEngine Plan", f"--geometry={cols}x{rows}", "-e", quoted]),
        ("konsole", ["konsole", "--new-tab", "-p", "tabtitle=ChaosEngine Plan", "-e", *cmd]),
        ("mate-terminal", ["mate-terminal", "--hide-menubar", "--title=ChaosEngine Plan", f"--geometry={cols}x{rows}", "-e", quoted]),
        ("tilix", ["tilix", "-t", "ChaosEngine Plan", "-e", quoted]),
        ("alacritty", ["alacritty", "--title", "ChaosEngine Plan", "-o", "scrolling.history=0", "-o", f"window.dimensions.columns={cols}", "-o", f"window.dimensions.lines={rows}", "-e", *cmd]),
        ("kitty", ["kitty", "--title", "ChaosEngine Plan", "-o", "scrollback_lines=0", "-e", *cmd]),
        ("ghostty", ["ghostty", "--title=ChaosEngine Plan", f"--window-width={cols}", f"--window-height={rows}", "-e", *cmd]),
        ("foot", ["foot", "--title=ChaosEngine Plan", f"--window-size-chars={cols}x{rows}", *cmd]),
        ("xterm", ["xterm", "+sb", "-T", "ChaosEngine Plan", "-geometry", f"{cols}x{rows}", "-e", *cmd]),
        ("x-terminal-emulator", ["x-terminal-emulator", "-e", quoted]),
    )
    for name, argv in candidates:
        if shutil.which(name):
            return _popen(argv, cwd=cwd)
    return ""


def _spawn(
    cmd: list[str],
    env: Mapping[str, str],
    *,
    key: str = "",
    mode: str = "auto",
    explicit_user: bool = False,
    geometry: tuple[int, int] | None = None,
    cwd: str | None = None,
    position: str = "bottom",
    size: int = DEFAULT_PANE_ROWS,
) -> str:
    del key
    try:
        if mode != "window":
            result = _spawn_native(cmd, env, position=position, size=size, cwd=cwd)
            if result:
                return result
        elif mode == "window":
            result = _spawn_desktop(cmd, env, explicit_user=explicit_user, geometry=geometry, cwd=cwd)
            if result:
                return result
    except Exception:
        return "skipped"
    return "no-multiplexer"


def _tool_entry_for_project(root: _Path) -> _Path:
    """Resolve tool.py across project overlay, harness source tree, or global user-scope forwarder."""
    resolved = _Path(root).resolve()
    for cand in (resolved, *resolved.parents):
        installed = cand / ".chaos-engine" / "tool.py"
        if installed.is_file():
            return installed
        repo_tool = cand / "harness" / "tool.py"
        if repo_tool.is_file():
            return repo_tool
    try:
        data = user_paths.data_dir()
        current_tool = data / "current" / "tool.py"
        if current_tool.is_file():
            return current_tool
        receipt_path = data / "user-receipt.json"
        if receipt_path.is_file():
            try:
                commit = str(json.loads(receipt_path.read_text(encoding="utf-8")).get("commit") or "").strip()
                if commit and (data / "payload" / commit / "tool.py").is_file():
                    return data / "payload" / commit / "tool.py"
            except (OSError, ValueError):
                pass
    except (NotImplementedError, OSError, RuntimeError):
        pass
    return resolved / ".chaos-engine" / "tool.py"


def _last_diag_path(project: _Path) -> _Path:
    return user_paths.workspace_state_dir(_Path(project)) / "plan-pane-last.json"


def _record_launch_diagnostic(
    project: _Path,
    *,
    status: str,
    terminal_key: str,
    mode: str,
    reason: str = "",
) -> None:
    try:
        path = _last_diag_path(project)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "status": status,
            "terminal_key": terminal_key,
            "mode": mode,
            "reason": reason,
            "updated_at": time.time(),
        }
        path.write_text(json.dumps(payload, sort_keys=True) + "\n", encoding="utf-8")
    except Exception:
        return


def last_launch_diagnostic(project: _Path) -> dict[str, object] | None:
    try:
        doc = json.loads(_last_diag_path(project).read_text(encoding="utf-8"))
        return doc if isinstance(doc, dict) else None
    except (OSError, ValueError):
        return None


def doctor_line(project: _Path) -> str:
    diag = last_launch_diagnostic(_Path(project))
    if not diag:
        return "plan-pane: no-launch-recorded"
    status = str(diag.get("status") or "unknown")
    tkey = str(diag.get("terminal_key") or "none")
    mode = str(diag.get("mode") or "auto")
    reason = str(diag.get("reason") or "ok")
    return f"plan-pane: {status} (terminal_key={tkey}, mode={mode}, reason={reason})"


def maybe_launch_watch_pane(
    project: _Path,
    *,
    env: Mapping[str, str] | None = None,
    force: bool = False,
    explicit_user: bool = False,
    position: str | None = None,
    size: int | None = None,
    mode_override: str | None = None,
    session_id: str = "",
) -> str:
    """Spawn at most one ``plan watch --latest`` pane per terminal tab/window. Never raises."""
    try:
        root = _Path(project)
        current = os.environ if env is None else env
        cfg = _resolved(root, current)
        if not explicit_user and _disabled(root, current, cfg):
            _record_launch_diagnostic(root, status="disabled", terminal_key="", mode="auto", reason="disabled-by-config-or-env")
            return "disabled"
        raw_m = str(mode_override or current.get("CHAOS_ENGINE_PLAN_PANE_MODE") or cfg.get("plan.pane_mode") or "").strip().casefold()
        mode = mode_override if mode_override in PANE_MODES else (raw_m if raw_m in PANE_MODES else ("window" if str(cfg.get("plan.auto_pane_mode") or "") == "window" else _pane_mode(root, current, cfg)))
        if mode == "off" and explicit_user:
            mode = "auto"
        pos = resolve_pane_position(root, current, position=position, values=cfg)
        dim = resolve_pane_size(root, current, position=pos, size=size, values=cfg)
        key = _window_key(current, root)
        sentinel = sentinel_path(root)
        sentinel.parent.mkdir(parents=True, exist_ok=True)
        lk = _THREAD_LOCKS.setdefault(str(sentinel), threading.RLock())
        with lk:
            fd = _q(os.open, str(sentinel.with_suffix(".lock")), os.O_CREAT | os.O_RDWR, 0o600)
            try:
                if fd is not None and sys.platform != "win32":
                    import fcntl
                    _q(fcntl.flock, fd, fcntl.LOCK_EX)
                _, mux_ctl = _resolve_mux_target(root, current, strict_tab=True)
                if (not force and _already(sentinel, key)) or (current.get("CHAOS_ENGINE_PLAN_MUX") and mode != "window" and _ctl_alive(mux_ctl)):
                    _record_launch_diagnostic(root, status="already-running", terminal_key=key, mode=mode, reason="live-sentinel")
                    return "already-running"
                _write_lock(sentinel, key, position=pos, size=dim)
            finally:
                if fd is not None:
                    if sys.platform != "win32":
                        import fcntl
                        _q(fcntl.flock, fd, fcntl.LOCK_UN)
                    _q(os.close, fd)
        sid = user_paths.resolve_env_session_id(session_id or current.get("CHAOS_ENGINE_SESSION_ID"))
        cmd = [sys.executable, str(_tool_entry_for_project(root)), "plan", "watch", "--latest", "--sentinel-key", key or "local", *(["--session-id", sid] if sid else []), "--project", str(root)]
        geometry = _estimate_geometry(root, terminal_key=key) if mode == "window" else None
        result = _spawn(
            cmd,
            current,
            key=key,
            mode=mode,
            explicit_user=explicit_user,
            geometry=geometry,
            cwd=str(root),
            position=pos,
            size=dim,
        )
        if result != "launched":
            _clear_lock(sentinel, key)
        _record_launch_diagnostic(
            root,
            status=result,
            terminal_key=key,
            mode=mode,
            reason="ok" if result == "launched" else result,
        )
        return result
    except Exception as exc:
        _record_launch_diagnostic(_Path(project), status="skipped", terminal_key="", mode="auto", reason=type(exc).__name__)
        return "skipped"


def reopen_watch_pane(
    project: _Path,
    *,
    env: Mapping[str, str] | None = None,
    restart: bool = False,
    position: str | None = None,
    size: int | None = None,
    mode_override: str | None = None,
) -> str:
    """Reopen or focus the Plan window from an explicit user command (``ce-plan``)."""
    root = _Path(project)
    current = os.environ if env is None else env
    _, ctl = _resolve_mux_target(root, current, strict_tab=True)
    if mode_override != "window" and _ctl_alive(ctl):
        return (move_watch_pane(root, position, env=current, size=size) and "updated") if position else ((resize_watch_pane(root, int(size), env=current, relative=False) and "updated") if size is not None else (toggle_watch_pane(root, env=current) if ctl.get("collapsed") else "already-running"))
    key = _window_key(current, root)
    sentinel = sentinel_path(root)
    scoped = _scoped_from_legacy(sentinel, key) if key else sentinel
    scoped_doc = _read(scoped) if key else {}
    legacy_doc = _read(sentinel)
    has_scoped_or_matching = bool(scoped_doc) or (bool(legacy_doc) and (not key or legacy_doc.get("key") == key or not _pid_alive(legacy_doc.get("pid"))))
    if restart and has_scoped_or_matching:
        close_watch(root, key=key or None, env=current)
    elif _already(sentinel, key):
        return "already-running"
    else:
        if key and scoped.is_file():
            _q(scoped.unlink)
        if legacy_doc and (legacy_doc.get("key") == key or not _pid_alive(legacy_doc.get("pid"))):
            _restore_or_unlink_legacy_sentinel(sentinel)
    return maybe_launch_watch_pane(root, env=current, force=True, explicit_user=True, position=position, size=size, mode_override=mode_override)


def install_ce_plan_shim(bin_dir: Path | None = None, *, is_windows: bool | None = None) -> list[Path]:
    """Install cross-OS ``ce-plan`` user shortcut into ``~/.local/bin`` (or *bin_dir*)."""
    win = (os.name == "nt") if is_windows is None else is_windows
    target_dir = Path(bin_dir) if bin_dir is not None else (user_paths.home_dir() / ".local" / "bin")
    target_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    if win:
        cmd_path = target_dir / "ce-plan.cmd"
        ps1_path = target_dir / "ce-plan.ps1"
        user_tool = str(user_paths.data_dir() / "current" / "tool.py").replace('"', "")
        ps_user_tool = user_tool.replace("'", "''")
        cmd_body = (
            "@echo off\r\n"
            "setlocal EnableDelayedExpansion\r\n"
            "set \"_py=py -3\"\r\n"
            "where py >nul 2>&1 || (for /f \"delims=\" %%P in ('where python 2^>nul') do if /i \"%%~P\"==\"%%~P:WindowsApps=%\" set \"_py=\"%%~P\"\")\r\n"
            "if \"!_py!\"==\"py -3\" where py >nul 2>&1 || set \"_py=python\"\r\n"
            "set \"_d=%CD%\"\r\n"
            ":loop\r\n"
            "if exist \"!_d!\\.chaos-engine\\tool.py\" (!_py! \"!_d!\\.chaos-engine\\tool.py\" plan open %* & exit /b !ERRORLEVEL!)\r\n"
            "if exist \"!_d!\\harness\\tool.py\" (!_py! \"!_d!\\harness\\tool.py\" plan open %* & exit /b !ERRORLEVEL!)\r\n"
            "for %%I in (\"!_d!\\..\") do set \"_p=%%~fI\"\r\n"
            "if /i \"!_p!\"==\"!_d!\" (\r\n"
            f"  if exist \"{user_tool}\" (!_py! \"{user_tool}\" plan open %* & exit /b !ERRORLEVEL!)\r\n"
            "  if exist \"%LOCALAPPDATA%\\chaos-engine\\current\\tool.py\" (!_py! \"%LOCALAPPDATA%\\chaos-engine\\current\\tool.py\" plan open %* & exit /b !ERRORLEVEL!)\r\n"
            "  echo ChaosEngine tool.py not found from %CD% 1>&2 & exit /b 1\r\n"
            ")\r\n"
            "set \"_d=!_p!\"\r\n"
            "goto loop\r\n"
        )
        ps1_body = (
            "$py = (Get-Command py -ErrorAction SilentlyContinue | Select-Object -First 1).Source\n"
            "$pyArgs = if ($py) { @('-3') } else { @() }\n"
            "if (-not $py) { $py = (Get-Command python,python3 -ErrorAction SilentlyContinue | Where-Object { $_.Source -and $_.Source -notlike '*\\Microsoft\\WindowsApps\\*' } | Select-Object -First 1).Source }\n"
            "if (-not $py) { [Console]::Error.WriteLine('Python 3.14+ not found'); exit 1 }\n"
            "$d = (Get-Location).Path\n"
            "while ($true) {\n"
            "  foreach ($rel in @('.chaos-engine\\tool.py', 'harness\\tool.py')) {\n"
            "    $cand = Join-Path $d $rel\n"
            "    if (Test-Path -LiteralPath $cand -PathType Leaf) { & $py @pyArgs $cand plan open @args; exit $LASTEXITCODE }\n"
            "  }\n"
            "  $p = Split-Path -Parent $d\n"
            "  if (-not $p -or $p -eq $d) {\n"
            f"    $userTool = if ($env:CHAOS_ENGINE_USER_DIR) {{ Join-Path $env:CHAOS_ENGINE_USER_DIR 'current\\tool.py' }} elseif ($env:LOCALAPPDATA) {{ Join-Path $env:LOCALAPPDATA 'chaos-engine\\current\\tool.py' }} else {{ '{ps_user_tool}' }}\n"
            "    if (Test-Path -LiteralPath $userTool -PathType Leaf) { & $py @pyArgs $userTool plan open @args; exit $LASTEXITCODE }\n"
            "    [Console]::Error.WriteLine('ChaosEngine tool.py not found'); exit 1\n"
            "  }\n"
            "  $d = $p\n"
            "}\n"
        )
        cmd_path.write_text(cmd_body, encoding="utf-8", newline="\n")
        ps1_path.write_text(ps1_body, encoding="utf-8", newline="\n")
        written.extend([cmd_path, ps1_path])
    else:
        sh_path = target_dir / "ce-plan"
        sh_body = (
            "#!/usr/bin/env sh\n"
            "d=\"$PWD\"\n"
            "while :; do\n"
            "  if [ -f \"$d/.chaos-engine/tool.py\" ]; then exec python3 \"$d/.chaos-engine/tool.py\" plan open \"$@\"; fi\n"
            "  if [ -f \"$d/harness/tool.py\" ]; then exec python3 \"$d/harness/tool.py\" plan open \"$@\"; fi\n"
            "  p=$(dirname \"$d\")\n"
            "  if [ \"$p\" = \"$d\" ]; then\n"
            "    USER_DIR=${CHAOS_ENGINE_USER_DIR:-${XDG_DATA_HOME:-$HOME/.local/share}/chaos-engine}\n"
            "    if [ -f \"$USER_DIR/current/tool.py\" ]; then exec python3 \"$USER_DIR/current/tool.py\" plan open \"$@\"; fi\n"
            "    MAC_DIR=\"$HOME/Library/Application Support/chaos-engine\"\n"
            "    if [ -f \"$MAC_DIR/current/tool.py\" ]; then exec python3 \"$MAC_DIR/current/tool.py\" plan open \"$@\"; fi\n"
            "    echo 'ChaosEngine tool.py not found' >&2; exit 1\n"
            "  fi\n"
            "  d=\"$p\"\n"
            "done\n"
        )
        sh_path.write_text(sh_body, encoding="utf-8", newline="\n")
        sh_path.chmod(0o755)
        written.append(sh_path)
    return written


def _q(fn, *a, **k):
    try: return fn(*a, **k)
    except Exception: return None

_re, _sel, _sig, _st = __import__("re"), __import__("select"), __import__("signal"), __import__("struct")
fcntl, pty, termios, tty = (_q(__import__, n) for n in ("fcntl", "pty", "termios", "tty"))
_HOSTS, _CYC, _B = ("agy", "claude", "codex", "grok", "gemini", "opencode"), ("bottom", "right", "top", "left"), (" ", "")
_SGR_RE = _re.compile(r"^\x1b\[<(\d+);(\d+);(\d+)([Mm])")
_ANSI_RE = _re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\|\Z)|\x1b[PX^_][^\x1b]*(?:\x1b\\|\Z)|\x1b\[[0-9;:?<=>! -/]*[@-~]|\x1b[()*+-./].?|\x1b[@-_]?")
_ROWS_RE = _re.compile(r"rows (\d+)[–-](\d+)/(\d+)")
_CSI_RE, _INCOMPLETE_ESC_RE = _re.compile(r"^\x1b\[[0-9;:?<=>! -/]*[@-~]"), _re.compile(r"^\x1b(?:\[[0-9;:?<=>! -/]*|\][^\x07\x1b]*\x1b?|[()*+-./])?$")
_VT_RE = _re.compile(r"\x1b\[([0-9;:?<=>! -/]*)([@-~])|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[()*+].|\x1b.|[\r\n\x0b\x0c\b\t]|[^\x00-\x1f]+")
_cl = lambda v, lo, hi: max(lo, min(int(v), hi))  # noqa: E731


def _vs16_w(cp: int) -> bool:
    return (cp in {0x23, 0x2A} or 0x30 <= cp <= 0x39 or cp >= 0x00A9) and not (0x2500 <= cp <= 0x259F)


def _cw(ch: str) -> int:
    if not ch:
        return 0
    if "️" in ch and _vs16_w(ord(ch[0])):
        return 2
    c0 = ch[0]
    cp = ord(c0)
    if cp < 32 or (0x7F <= cp < 0xA0) or unicodedata.category(c0) in {"Mn", "Me", "Cf"}:
        return 0
    return 2 if unicodedata.east_asian_width(c0) in {"W", "F"} else 1


def _dw(text: str) -> int:
    total, cl_w, cl_cp, zwj = 0, 0, 0, False
    for ch in _ANSI_RE.sub("", text):
        if ch == "\u200d":
            if cl_w > 0:
                zwj = True
            continue
        if ch == "\ufe0f":
            if cl_w == 1 and _vs16_w(cl_cp):
                total += 1
                cl_w = 2
            continue
        w = _cw(ch)
        if zwj and w > 0:
            if w > cl_w:
                total += w - cl_w
                cl_w = w
            zwj = False
            continue
        if w == 0:
            continue
        zwj = False
        cl_w, cl_cp = w, ord(ch)
        total += w
    return total


def _clip_cols(text: str, cols: int) -> str:
    out, used, cl_w, cl_cp, cl_idx, zwj = [], 0, 0, 0, 0, False
    for ch in _ANSI_RE.sub("", text):
        if ord(ch) < 32 or (0x7F <= ord(ch) < 0xA0):
            continue
        if ch == "\u200d":
            if out and cl_w > 0:
                out.append(ch)
                zwj = True
            continue
        if ch == "\ufe0f":
            if out and cl_w == 1 and _vs16_w(cl_cp):
                if used + 1 > cols:
                    del out[cl_idx:]
                    break
                out.append(ch)
                used += 1
                cl_w = 2
            elif out:
                out.append(ch)
            continue
        w = _cw(ch)
        if zwj and w > 0:
            delta = max(0, w - cl_w)
            if used + delta > cols:
                del out[cl_idx:]
                break
            out.append(ch)
            used += delta
            cl_w = max(cl_w, w)
            zwj = False
            continue
        if w == 0:
            if out:
                out.append(ch)
            continue
        zwj = False
        if used + w > cols:
            break
        cl_idx, cl_w, cl_cp = len(out), w, ord(ch)
        out.append(ch)
        used += w
    while out and out[-1] == "\u200d":
        out.pop()
    return "".join(out)


def mux_ctl_path(project: _Path, mux_id: str | None = None) -> _Path:
    base = user_paths.workspace_state_dir(_Path(project))
    if mux_id and (safe := _re.sub(r"[^A-Za-z0-9_.-]+", "_", str(mux_id).strip())[:64]):
        return base / "plan-mux" / f"{safe}.json"
    return base / "plan-mux-ctl.json"


def read_mux_ctl(project: _Path) -> dict:
    mid = str(os.environ.get("CHAOS_ENGINE_PLAN_MUX") or "").strip()
    if mid and (scoped := _read(mux_ctl_path(project, mid))):
        return scoped
    return _read(mux_ctl_path(project))


def _resolve_mux_target(root: _Path, cur: Mapping[str, str], *, strict_tab: bool = False) -> tuple[_Path, dict]:
    mid = str(cur.get("CHAOS_ENGINE_PLAN_MUX") or "").strip()
    if mid:
        sf = mux_ctl_path(root, mid)
        if sf.is_file():
            return sf, _read(sf)
    caller_tty = _fd_tty(0) if cur is os.environ else ""
    mux_dir = user_paths.workspace_state_dir(_Path(root)) / "plan-mux"
    if caller_tty and mux_dir.is_dir():
        for cand in sorted(mux_dir.glob("*.json")):
            doc = _read(cand)
            if doc.get("tty") == caller_tty and _ctl_alive(doc):
                return cand, doc
    ctl = read_mux_ctl(root)
    if strict_tab and not mid and ctl.get("tty") and caller_tty and caller_tty != ctl.get("tty"):
        return mux_ctl_path(root), {}
    cmid = str(ctl.get("mux_id") or "").strip()
    cf = mux_ctl_path(root, cmid) if (cmid and mux_ctl_path(root, cmid).is_file()) else mux_ctl_path(root)
    return cf, ctl


def _restore_or_unlink_legacy_mux(root: _Path) -> None:
    legacy = mux_ctl_path(root)
    mux_dir = legacy.parent / "plan-mux"
    if mux_dir.is_dir():
        for cand in sorted(mux_dir.glob("*.json")):
            doc = _read(cand)
            if doc and _pid_alive(doc.get("pid")):
                _atomic(legacy, doc)
                return
    _q(legacy.unlink)


def resolve_pane_position(project: _Path, env: Mapping[str, str] | None = None, *, position: str | None = None, values: Mapping[str, object] | None = None) -> str:
    cur = os.environ if env is None else env
    cfg = _resolved(project, cur) if values is None else values
    return next((t for c in (position, cur.get("CHAOS_ENGINE_PLAN_PANE_POSITION"), cfg.get("plan.pane_position")) if (t := str(c or "").strip().casefold()) in PANE_POSITIONS), "bottom")

def _iopt(cur: Mapping[str, str], cfg: Mapping[str, object], ek: str, ck: str) -> int | None:
    r, v = str(cur.get(ek) or "").strip(), cfg.get(ck)
    return int(r) if r and (r[1:] if r[0] in "+-" else r).isdigit() else (v if isinstance(v, int) and not isinstance(v, bool) else None)

def resolve_pane_rows(project: _Path, env: Mapping[str, str] | None = None, *, rows: int | None = None, values: Mapping[str, object] | None = None) -> int:
    cur = os.environ if env is None else env
    cfg = (_resolved(project, cur) if values is None else values) if rows is None else {}
    sz = _iopt(cur, cfg, "CHAOS_ENGINE_PLAN_PANE_SIZE", "plan.pane_size") if rows is None else None
    v = rows if rows is not None else (sz if (sz is not None and sz > 0) else _iopt(cur, cfg, "CHAOS_ENGINE_PLAN_PANE_ROWS", "plan.pane_rows"))
    return DEFAULT_PANE_ROWS if v is None else (_cl(_estimate_geometry(project)[1] - 6, 8, 14) if int(v) == 0 else _cl(v, MIN_PANE_ROWS, MAX_PANE_ROWS))

def resolve_pane_size(project: _Path, env: Mapping[str, str] | None = None, *, position: str | None = None, size: int | None = None, values: Mapping[str, object] | None = None) -> int:
    cur = os.environ if env is None else env
    cfg = _resolved(project, cur) if values is None else values
    if resolve_pane_position(project, cur, position=position, values=cfg) in {"bottom", "top"}: return resolve_pane_rows(project, cur, rows=size, values=cfg)
    v = size if size is not None else _iopt(cur, cfg, "CHAOS_ENGINE_PLAN_PANE_SIZE", "plan.pane_size")
    return DEFAULT_PANE_COLS if (v is None or int(v) <= 0) else _cl(v, MIN_PANE_COLS, MAX_PANE_COLS)

def _bump(root: _Path, cf: _Path, ctl: dict, **kw: object) -> None:
    updated = {**ctl, **kw, "seq": int(ctl.get("seq") or 0) + 1, "updatedAt": time.time()}
    _atomic(cf, updated)
    legacy = mux_ctl_path(root)
    if cf != legacy and (_read(legacy).get("mux_id") in {None, "", ctl.get("mux_id")} or not _ctl_alive(_read(legacy))):
        _atomic(legacy, updated)

def resize_watch_pane(project: _Path, spec: int | str, *, env: Mapping[str, str] | None = None, relative: bool | None = None, key: str | None = None) -> str:
    root, cur = _Path(project), (os.environ if env is None else env)
    eff_key = key or _window_key(cur, root)
    cf, ctl = _resolve_mux_target(root, cur)
    sent = read_sentinel(root, eff_key) if eff_key else read_sentinel(root)
    pos = p if (p := str(ctl.get("position") or sent.get("position") or resolve_pane_position(root, cur))) in PANE_POSITIONS else "bottom"
    hz = pos in {"bottom", "top"}
    lo, hi, df = (MIN_PANE_ROWS, MAX_PANE_ROWS, DEFAULT_PANE_ROWS) if hz else (MIN_PANE_COLS, MAX_PANE_COLS, DEFAULT_PANE_COLS)
    try:
        s = spec.strip() if isinstance(spec, str) else ""
        val = (0 if not s else int(s)) if isinstance(spec, str) else int(spec)
        rel = (not s or s[0] in "+-") if isinstance(spec, str) else (bool(relative) if relative is not None else (val < 0 or abs(val) < MIN_PANE_ROWS))
    except ValueError: return "invalid-size"
    if _ctl_alive(ctl):
        dim = _cl((int(ctl.get("size") or ctl.get("rows") or df) + val) if rel else val, lo, hi)
        _bump(root, cf, ctl, size=dim, collapsed=False, **({"rows": dim} if hz else {}))
        return f"resized:{dim}"
    c0 = int(sent.get("size") or resolve_pane_size(root, cur, position=pos))
    tgt = _cl((c0 + val) if rel else val, lo, hi)
    dl, pid = (val if rel else (tgt - c0)), str(sent.get("pane_id") or "")
    gi, dr = (0 if dl > 0 else 1), {"bottom": ("-U", "-D", "Up", "Down", "up"), "top": ("-D", "-U", "Down", "Up", "down"), "right": ("-L", "-R", "Left", "Right", "left"), "left": ("-R", "-L", "Right", "Left", "right")}[pos]
    tpfx, _ = _tmux_prefix(cur)
    hit = next(((av, go) for ek, bn, av, go in (
      ("TMUX", "tmux", [*tpfx, "resize-pane", *(["-t", pid] if pid.startswith("%") else []), *([("-y" if hz else "-x"), str(tgt)] if not rel else [dr[gi], str(abs(dl))])], not rel or bool(dl)),
      ("WEZTERM_PANE", "wezterm", ["wezterm", "cli", "adjust-pane-size", "--pane-id", pid or str(cur.get("WEZTERM_PANE") or ""), "--amount", str(abs(dl)), dr[2 + gi]], bool(dl)),
      ("KITTY_WINDOW_ID", "kitty", ["kitty", "@", "resize-window", "--axis", "vertical" if hz else "horizontal", "--increment", str(dl)], bool(dl)),
      ("ZELLIJ", "zellij", ["zellij", "action", "resize", "increase" if dl > 0 else "decrease", dr[4]], bool(dl)),
    ) if cur.get(ek) and shutil.which(bn)), None)
    if hit is None: return "no-multiplexer"
    if hit[1]: subprocess.run(hit[0], timeout=2, check=False)
    if sent:
        nsent = {**sent, "size": tgt}
        if eff_key and scoped_sentinel_path(root, eff_key).is_file():
            _atomic(scoped_sentinel_path(root, eff_key), nsent)
        if _read(sentinel_path(root)).get("key") in {None, "", sent.get("key")}:
            _atomic(sentinel_path(root), nsent)
    return f"resized:{tgt}"

def move_watch_pane(project: _Path, position: str, *, env: Mapping[str, str] | None = None, size: int | None = None) -> str:
    root, cur = _Path(project), (os.environ if env is None else env)
    eff_key = _window_key(cur, root)
    cf, ctl = _resolve_mux_target(root, cur)
    sent = read_sentinel(root, eff_key) if eff_key else read_sentinel(root)
    cp, tok = str(ctl.get("position") or sent.get("position") or resolve_pane_position(root, cur)), str(position or "").strip().casefold()
    if not (np := (_CYC[(_CYC.index(cp if cp in _CYC else "bottom") + 1) % 4] if tok in {"cycle", "next"} else (tok if tok in PANE_POSITIONS else ""))): return "invalid-position"
    nd = resolve_pane_size(root, cur, position=np, size=size)
    if _ctl_alive(ctl):
        _bump(root, cf, ctl, position=np, size=nd, collapsed=False, **({"rows": nd} if np in {"bottom", "top"} else {}))
        return f"moved:{np}"
    if _pid_alive(sent.get("pid")): close_watch(root, key=eff_key or None, env=cur)
    return f"moved:{np}" if (res := maybe_launch_watch_pane(root, env=cur, force=True, explicit_user=True, position=np, size=nd)) == "launched" else res

def toggle_watch_pane(project: _Path, *, env: Mapping[str, str] | None = None) -> str:
    root, cur = _Path(project), (os.environ if env is None else env)
    eff_key = _window_key(cur, root)
    cf, ctl = _resolve_mux_target(root, cur)
    if _ctl_alive(ctl):
        _bump(root, cf, ctl, collapsed=(col := not bool(ctl.get("collapsed", False))))
        return "collapsed" if col else "expanded"
    sent = read_sentinel(root, eff_key) if eff_key else read_sentinel(root)
    if _pid_alive(sent.get("pid")): close_watch(root, key=eff_key or None, env=cur); return "collapsed"
    return "expanded" if (r := reopen_watch_pane(root, env=cur)) == "launched" else r

def shell_init_script(shell: str = "sh") -> str:
    if str(shell or "sh").strip().casefold() in {"pwsh", "powershell"}:
        return "function _ce_should_wrap_plan { (-not [Console]::IsInputRedirected) -and (-not [Console]::IsOutputRedirected) -and (-not $env:CI) -and ($env:CHAOS_ENGINE_PLAN_AUTO_PANE -ne '0') -and ($env:CHAOS_ENGINE_PLAN_PANE_MODE -notin @('off','window')) -and (-not ($env:CHAOS_ENGINE_PLAN_MUX -or $env:WT_SESSION -or $env:TMUX -or $env:ZELLIJ -or $env:WEZTERM_PANE -or $env:KITTY_WINDOW_ID)) -and [bool](Get-Command ce-plan -ErrorAction SilentlyContinue) }\n" + "\n".join(f"function {x} {{ if (_ce_should_wrap_plan) {{ ce-plan wrap -- {x} @args }} else {{ & (Get-Command {x} -CommandType Application | Select-Object -First 1).Source @args }} }}" for x in _HOSTS) + "\n"
    return '_ce_should_wrap_plan() { [ -t 0 ] && [ -t 1 ] && [ -z "${CI:-}${CHAOS_ENGINE_PLAN_MUX:-}${TMUX:-}${ZELLIJ:-}${KITTY_WINDOW_ID:-}${WEZTERM_PANE:-}${WT_SESSION:-}" ] && [ "${CHAOS_ENGINE_PLAN_AUTO_PANE:-1}" != "0" ] && case "${CHAOS_ENGINE_PLAN_PANE_MODE:-auto}" in off|window) false;; *) command -v ce-plan >/dev/null 2>&1;; esac; }\n' + "\n".join(f'{x}() {{ if _ce_should_wrap_plan; then ce-plan wrap -- {x} "$@"; else command {x} "$@"; fi; }}' for x in _HOSTS) + "\n"

def step_plan_key(rem: str, off: int, follow: bool, pg: int) -> tuple[int, int, bool, int, str]:
    if not rem:
        return (0, off, follow, 0, "")
    if m := _SGR_RE.match(rem):
        return (len(m.group(0)), (max(0, off - 2) if int(m.group(1)) == 64 else off + 2), False, 0, "scroll") if int(m.group(1)) in {64, 65} else (len(m.group(0)), off, follow, 0, "")
    for pfx, d in (("\x1b[A", -1), ("k", -1), ("\x1b[B", 1), ("j", 1), ("\x1b[5~", -pg), ("\x1b[6~", pg), ("\x1b[H", -99999), ("\x1b[1~", -99999), ("g", -99999), ("\x1b[F", 99999), ("\x1b[4~", 99999), ("G", 99999)):
        if rem.startswith(pfx): return len(pfx), max(0, off + d), False, 0, "scroll"
    if rem[0] == "f": return 1, off, True, 0, "follow"
    if rem[0] in {"+", "=", "]", "-", "_", "["}: return 1, off, follow, (+2 if rem[0] in {"+", "=", "]"} else -2), "resize"
    if rem[0] in {"q", "\x03", "\t"}:
        return (1, off, follow, 0, "quit" if rem[0] in {"q", "\x03"} else "blur")
    if cm := _CSI_RE.match(rem):
        return (len(cm.group(0)), off, follow, 0, "")
    return (1, off, follow, 0, "blur") if rem[0] == "\x1b" else (1, off, follow, 0, "")

class _WatchTty:
    def __init__(self, sink, active: bool, provider, root: Path, *, sentinel_key: str | None = None) -> None:
        self.sink, self.prov, self.root, self.skey, self.off, self.fol, self.fd, self.tio = sink, provider, root, sentinel_key, 0, True, None, None
        if active and provider is None and termios and tty and callable(getattr(sys.stdin, "isatty", None)) and _q(sys.stdin.isatty):
            self.fd = _q(sys.stdin.fileno)
            self.tio = _q(termios.tcgetattr, self.fd) if self.fd is not None else None
            if self.tio is not None: _q(tty.setcbreak, self.fd)
        self.mouse = bool(active and (self.fd is not None or provider is not None))
        self.enter_seq = "\033[?1000h\033[?1002h\033[?1006h" if self.mouse else ""
    def wake(self, dt: float) -> bool: return bool(self.fd is not None and (_q(_sel.select, [self.fd], [], [], dt) or ([],))[0])
    def sync_frame(self, frame: str) -> None:
        if m := _ROWS_RE.search(_ANSI_RE.sub("", frame)): self.off = max(0, int(m.group(1)) - 1)
    def poll(self, max_rows: int, resized: list[bool]) -> bool:
        if self.prov is not None:
            pv = self.prov()
            raw = pv.decode("utf-8", "replace") if isinstance(pv, bytes) else ("".join(x.decode("utf-8", "replace") if isinstance(x, bytes) else str(x) for x in pv) if isinstance(pv, (list, tuple)) else str(pv or ""))
        else:
            bs: list[bytes] = []
            while self.wake(0.0) and (b := (_q(os.read, self.fd, 1024) or b"")): bs.append(b)
            raw = b"".join(bs).decode("utf-8", "replace")
        i = 0
        while i < len(raw):
            cn, self.off, self.fol, rdl, act = step_plan_key(raw[i:], self.off, self.fol, max(1, max_rows - 5))
            i += cn
            if act == "quit": return True
            if act == "resize": resize_watch_pane(self.root, rdl, key=self.skey)
            if act in {"scroll", "follow", "resize"}: resized[0] = True
        return False
    def close(self) -> None:
        if self.fd is not None and self.tio is not None and termios: _q(termios.tcsetattr, self.fd, termios.TCSADRAIN, self.tio); self.tio = None
        if self.mouse: self.mouse = False; _q(lambda: (self.sink.write("\033[?1006l\033[?1002l\033[?1000l"), self.sink.flush()))

def cli_open_or_pane(argv: list[str], usage: str, watch_fn) -> int:
    import plan_cli  # noqa: E401
    cmd, rest, wcmd, ev, root = argv[0], list(argv[1:]), [], None, Path.cwd()
    for wt in (("wrap", "--wrap") if cmd != "pane" else ()):
        if wt in rest and (wt == "--wrap" or rest.index(wt) == 0 or not rest[rest.index(wt) - 1].startswith("--")):
            wi = rest.index(wt); tl = rest[wi + 1 :]
            wcmd, rest = (tl[1:] if tl and tl[0] == "--" else tl), rest[:wi]
            if not wcmd: print(usage, end="", file=sys.stderr); return 2
            break
    for i, t in enumerate(rest):
        if t in {"resize", "move"} and i + 1 < len(rest): ev = rest.pop(i + 1); break
    p = plan_cli.argparse.ArgumentParser(prog=f"tool.py plan {cmd}", add_help=False)
    p.add_argument("-h", "--help", action="store_true"); p.add_argument("--position", choices=PANE_POSITIONS); p.add_argument("--size", type=int); p.add_argument("--rows", type=int)
    for fl in (("--restart", "--no-alt-screen", "--window") if cmd != "pane" else ()): p.add_argument(fl, action="store_true")
    if cmd != "pane": p.add_argument("--shell-init", nargs="?", const="sh")
    p.add_argument("action", nargs="?", default="status" if cmd == "pane" else None, choices=("open", "status", "close", "resize", "move", "toggle")); p.add_argument("value", nargs="?")
    try: ns = p.parse_args(rest)
    except SystemExit: print(usage, end="", file=sys.stderr); return 2
    if ns.help: print(usage, end=""); return 0
    if (ns.size is not None and ns.size <= 0) or (ns.rows is not None and ns.rows <= 0):
        print("plan: --size and --rows must be positive integers", file=sys.stderr)
        return 2
    if cmd != "pane" and ns.shell_init is not None: sys.stdout.write(shell_init_script(ns.shell_init or "sh")); return 0
    pos, dim, val, act = ns.position, (ns.size if ns.size is not None else ns.rows), (ns.value or ev), ns.action
    if cmd == "pane" or act in {"status", "close", "resize", "move", "toggle"}:
        if act in {"open", "close", "toggle"}: print(reopen_watch_pane(root, position=pos, size=dim) if act == "open" else (close_watch(root, env=os.environ) if act == "close" else toggle_watch_pane(root))); return 0
        if act in {"resize", "move"}:
            if act == "resize" and not val: print("plan: resize needs VALUE", file=sys.stderr); return 2
            print(r := (resize_watch_pane(root, val or "") if act == "resize" else move_watch_pane(root, val or pos or "cycle", size=dim)))
            return 2 if r.startswith("invalid-") else 0
        _, ctl = _resolve_mux_target(root, os.environ)
        eff_key = _window_key(os.environ, root)
        sent = read_sentinel(root, eff_key) if eff_key else read_sentinel(root)
        print("idle" if not (pl := (ctl if _ctl_alive(ctl) else (sent if _pid_matches_record(sent) else {}))) else json.dumps(pl, sort_keys=True))
        return 0
    _q(install_ce_plan_shim)
    mov, to, ti = ("window" if ns.window else None), bool(getattr(sys.stdout, "isatty", lambda: False)()), bool(getattr(sys.stdin, "isatty", lambda: False)())
    eff_mode = mov or _pane_mode(root, os.environ)
    if wcmd:
        if mov == "window":
            reopen_watch_pane(root, position=pos, size=dim, mode_override="window")
            return subprocess.call(wcmd)
        if _windows():
            r_nt = reopen_watch_pane(root, position=pos, size=dim, mode_override=mov)
            if r_nt in {"no-multiplexer", "skipped"} and eff_mode not in {"off", "split-only"} and _desktop_available(os.environ) and not _is_ide(os.environ):
                reopen_watch_pane(root, position=pos, size=dim, mode_override="window")
            return subprocess.call(wcmd)
        return subprocess.call(wcmd) if (reopen_watch_pane(root, position=pos, size=dim, mode_override=mov) in {"launched", "already-running", "updated"} or not (ti and to)) else run_frozen_pane_dock(root, command=wcmd, position=pos, size=dim)
    res = reopen_watch_pane(root, restart=ns.restart, position=pos, size=dim, mode_override=mov)
    if res in {"no-multiplexer", "skipped"} and _windows() and eff_mode not in {"off", "split-only"} and _desktop_available(os.environ) and not _is_ide(os.environ):
        res = reopen_watch_pane(root, restart=ns.restart, position=pos, size=dim, mode_override="window")
    if res in {"no-multiplexer", "skipped"} and to:
        return run_frozen_pane_dock(root, position=pos, size=dim) if (eff_mode != "window" and not _windows() and ti and not ns.no_alt_screen) else watch_fn("", latest=True, is_tty=True, caps=None, poll_s=1.0, project=root, alt_screen=not ns.no_alt_screen)
    print(res); return 0

class _VtScreen:
    def __init__(self, rows: int, cols: int) -> None:
        self.rows, self.cols, self.scrollback = max(2, int(rows)), max(8, int(cols)), []
        self.lines, self.cx, self.cy, self.st, self.sgr, self.sb, self._rem, self._ub = [[_B] * self.cols for _ in range(self.rows)], 0, 0, 0, "", self.rows - 1, "", b""
        self.wrap, self.cvis, self.alt, self._sav = False, True, False, None
    def _fix_row(self, row: list[tuple[str, str]], nc: int) -> list[tuple[str, str]]:
        rc = (list(row) + [_B] * nc)[:nc]
        if rc and rc[0][0] == "": rc[0] = (" ", rc[0][1])
        if rc and _cw(rc[-1][0]) == 2: rc[-1] = (" ", rc[-1][1])
        return rc
    def resize(self, nr: int, nc: int) -> None:
        nr, nc = max(2, int(nr)), max(8, int(nc))
        if (nr, nc) == (self.rows, self.cols): return
        self.lines = [self._fix_row(r, nc) for r in self.lines]
        while len(self.lines) > nr:
            if self.cy < len(self.lines) - 1 and all(c == " " for c, _ in self.lines[-1]): self.lines.pop()
            else:
                rem = self.lines.pop(0)
                if not self.alt: self.scrollback = (self.scrollback + [rem])[-1000:]
                self.cy = max(0, self.cy - 1)
        while len(self.lines) < nr:
            if not self.alt and self.scrollback: self.lines.insert(0, self._fix_row(self.scrollback.pop(), nc)); self.cy += 1
            else: self.lines.append([_B] * nc)
        self.rows, self.cols, self.st, self.sb, self.wrap, self.cx, self.cy = nr, nc, 0, nr - 1, False, _cl(self.cx, 0, nc - 1), _cl(self.cy, 0, nr - 1)
    def _sh(self, up: bool, n: int = 1) -> None:
        t, b = _cl(self.st, 0, self.rows - 1), _cl(self.sb, 0, self.rows - 1)
        b = max(t, b)
        for _ in range(max(1, n)):
            rem = self.lines.pop(t if up else b)
            if up and t == 0 and not self.alt: self.scrollback = (self.scrollback + [rem])[-1000:]
            self.lines.insert(b if up else t, [_B] * self.cols)
    def _lf(self) -> None:
        self.wrap = False
        if self.cy == self.sb: self._sh(True, 1)
        elif self.cy < self.rows - 1: self.cy += 1
    def _csi(self, buf: str, fn: str) -> None:
        if buf.startswith("?"):
            en = fn == "h"
            for t in (buf[1:].split(";") if fn in {"h", "l"} else ()):
                if t == "25": self.cvis = en
                elif t in {"47", "1047", "1049"} and en != self.alt:
                    if en: self._sav, self.lines, self.cx, self.cy, self.wrap, self.alt = ([list(r) for r in self.lines], self.cx, self.cy, self.sgr), [[_B] * self.cols for _ in range(self.rows)], 0, 0, False, True
                    else:
                        if self._sav: self.lines, self.cx, self.cy, self.sgr = self._sav; self.resize(self.rows, self.cols)
                        self.alt, self._sav = False, None
            return
        ns = [int(t) if t.isdigit() else 0 for t in (buf.split(";") if buf else [])]
        p1, p2, st = (ns[0] if ns else 0), (ns[1] if len(ns) > 1 else 0), max(1, ns[0] if ns else 0)
        mv = {"A": (-st, 0), "B": (st, 0), "C": (0, st), "D": (0, -st), "E": (st, -self.cx), "F": (-st, -self.cx)}
        if fn != "m":
            self.wrap = False
        if fn == "m":
            pts = [p for p in buf.split(";") if p != ""]
            self.sgr = "" if (not buf or buf == "0" or not pts) else (";".join(pts[len(pts) - pts[::-1].index("0") :]) if "0" in pts else ";".join((f"{self.sgr};{';'.join(pts)}" if self.sgr else ";".join(pts)).split(";")[-12:]))
        elif fn in {"H", "f"}: self.cy, self.cx = _cl(max(1, p1 or 1) - 1, 0, self.rows - 1), _cl(max(1, p2 or 1) - 1, 0, self.cols - 1)
        elif fn in mv: self.cy, self.cx = _cl(self.cy + mv[fn][0], 0, self.rows - 1), _cl(self.cx + mv[fn][1], 0, self.cols - 1)
        elif fn == "G": self.cx = _cl((p1 or 1) - 1, 0, self.cols - 1)
        elif fn == "J":
            if p1 in {2, 3}:
                self.lines = [[_B] * self.cols for _ in range(self.rows)]
                if p1 == 3 and not self.alt: self.scrollback.clear()
            else:
                for x in (range(self.cx, self.cols) if p1 == 0 else range(0, self.cx + 1)): self.lines[self.cy][x] = (" ", self.sgr)
                for y in (range(self.cy + 1, self.rows) if p1 == 0 else range(0, self.cy)): self.lines[y] = [_B] * self.cols
        elif fn == "K":
            for x in (range(self.cx, self.cols) if p1 == 0 else (range(0, self.cx + 1) if p1 == 1 else range(0, self.cols))): self.lines[self.cy][x] = _B
        elif fn in {"S", "T"}: self._sh(fn == "S", st)
        elif fn == "r":
            t, b = max(1, p1 or 1) - 1, ((p2 - 1) if p2 > 0 else (self.rows - 1))
            self.st, self.sb, self.cx, self.cy = (*((t, b) if 0 <= t < b < self.rows else (0, self.rows - 1)), 0, 0)
    def feed_bytes(self, data: bytes) -> None:
        if data:
            buf = self._ub + data
            try: txt, self._ub = buf.decode("utf-8"), b""
            except UnicodeDecodeError as e: txt, self._ub = (buf[: e.start].decode("utf-8", "replace"), buf[e.start :]) if len(buf) - e.start < 4 else (buf.decode("utf-8", "replace"), b"")
            self.feed(txt)
    def _put_char(self, ch: str) -> None:
        w = _cw(ch)
        row = self.lines[self.cy]
        if w == 0 or (self.cx > 0 or self.wrap):
            px = self.cx if self.wrap else max(0, self.cx - 1)
            if px > 0 and row[px][0] == "": px -= 1
            if w == 0:
                if row[px][0]:
                    was_w = _cw(row[px][0])
                    row[px] = (row[px][0] + ch, row[px][1])
                    if ch == "\ufe0f" and was_w == 1 and _cw(row[px][0]) == 2 and px + 1 < self.cols:
                        row[px + 1] = ("", row[px][1])
                        self.wrap = (px + 1 >= self.cols - 1)
                        self.cx = min(self.cols - 1, px + 2)
                return
            if row[px][0].endswith("\u200d"):
                row[px] = (row[px][0] + ch, row[px][1])
                return
        if w == 2:
            if self.wrap or self.cx >= self.cols - 1:
                if not self.wrap and self.cx == self.cols - 1: row[self.cx] = (" ", self.sgr)
                self.cx = 0; self._lf(); row = self.lines[self.cy]
            if row[self.cx][0] == "" and self.cx > 0: row[self.cx - 1] = (" ", self.sgr)
            if self.cx + 2 < self.cols and row[self.cx + 2][0] == "": row[self.cx + 2] = (" ", self.sgr)
            row[self.cx], row[self.cx + 1] = (ch, self.sgr), ("", self.sgr)
            self.wrap = (self.cx + 1 >= self.cols - 1)
            self.cx = min(self.cols - 1, self.cx + 2)
            return
        if self.wrap: self.cx = 0; self._lf(); row = self.lines[self.cy]
        if row[self.cx][0] == "" and self.cx > 0: row[self.cx - 1] = (" ", self.sgr)
        if self.cx + 1 < self.cols and row[self.cx + 1][0] == "": row[self.cx + 1] = (" ", self.sgr)
        row[self.cx], self.wrap = (ch, self.sgr), (self.cx >= self.cols - 1)
        if not self.wrap: self.cx += 1
    def feed(self, text: str) -> None:
        src, self._rem = self._rem + text, ""
        if (ei := src.rfind("\x1b")) >= 0 and len(src) - ei < 32 and _INCOMPLETE_ESC_RE.match(src[ei:]): src, self._rem = src[:ei], src[ei:]
        for m in _VT_RE.finditer(src):
            tk = m.group(0)
            if tk[0] == "\x1b":
                if m.group(2): self._csi(m.group(1) or "", m.group(2))
                elif tk == "\x1bM": self._sh(False, 1) if self.cy == self.st else setattr(self, "cy", max(0, self.cy - 1))
                elif tk == "\x1bc": self.lines, self.cx, self.cy, self.sgr = [[_B] * self.cols for _ in range(self.rows)], 0, 0, ""
            elif tk == "\r": self.cx, self.wrap = 0, False
            elif tk in {"\n", "\x0b", "\x0c"}: self._lf()
            elif tk == "\b": self.cx, self.wrap = max(0, self.cx - 1), False
            elif tk == "\t": self.wrap, self.cx = False, min(self.cols - 1, ((self.cx // 8) + 1) * 8)
            else:
                for ch in tk: self._put_char(ch)
    def render_viewport(self, scroll_back: int = 0, *, width: int | None = None) -> list[str]:
        tw, comb = (self.cols if width is None else max(1, int(width))), ((list(self.scrollback) if not self.alt else []) + self.lines)
        esb = _cl(scroll_back, 0, max(0, len(comb) - self.rows))
        end = len(comb) - esb
        win, out = comb[max(0, end - self.rows) : end] + [[_B] * tw for _ in range(max(0, self.rows - end))], []
        for ri, cells in enumerate(win[-self.rows :]):
            rc = self._fix_row(cells, tw)
            if esb > 0 and ri == 0 and tw >= 24:
                bdg = f" ▲ SCROLLED [-{esb} lines] · live: PgDn " if tw >= 40 else f" [-{esb}L] "
                bs = max(0, tw - len(bdg))
                if bs > 0 and rc[bs][0] == "": rc[bs - 1] = (" ", rc[bs - 1][1])
                for bi, bc in enumerate(bdg):
                    if bs + bi < tw: rc[bs + bi] = (bc, "1;97;44")
            pts, cur = [], ""
            for ch, cs in rc:
                if ch == "": continue
                if cs != cur: pts.append("\x1b[0m" if not cs else f"\x1b[0;{cs}m"); cur = cs
                pts.append(ch)
            out.append("".join(pts) + ("\x1b[0m" if cur else ""))
        return out

def _ws_io(fd: int, set_rc: tuple[int, int] | None = None, fb: tuple[int, int] = (96, 30)) -> tuple[int, int]:
    if fcntl and termios:
        if set_rc is not None: _q(fcntl.ioctl, fd, termios.TIOCSWINSZ, _st.pack("HHHH", max(1, int(set_rc[0])), max(1, int(set_rc[1])), 0, 0)); return set_rc[1], set_rc[0]
        if (res := _q(fcntl.ioctl, fd, termios.TIOCGWINSZ, b"\x00" * 8)) and (rc := _st.unpack("HHHH", res))[0] > 0 and rc[1] > 0: return int(rc[1]), int(rc[0])
    sz = shutil.get_terminal_size(fb); return max(20, int(sz.columns)), max(8, int(sz.lines))

def _rects(c: int, r: int, ed: str, dm: int, cl: bool) -> tuple[int, int, int, int, int, int, int, int, int]:
    if ed in {"bottom", "top"}:
        mh = max(4, r - (0 if cl else _cl(dm, MIN_PANE_ROWS, max(MIN_PANE_ROWS, r - 6))) - 1); ph = 0 if cl else max(0, r - mh - 1)
        return 1, (1 if ed == "bottom" else ph + 2), c, mh, (mh + 1 if ed == "bottom" else ph + 1), 1, (mh + 2 if ed == "bottom" else 1), c, ph
    mw = max(20, c - (0 if cl else _cl(dm, MIN_PANE_COLS, max(MIN_PANE_COLS, c - 24))) - 1); pw = 0 if cl else max(0, c - mw - 1)
    return (1 if ed == "right" else pw + 2), 1, mw, r, (mw + 1 if ed == "right" else pw + 1), (mw + 2 if ed == "right" else 1), 1, pw, r

def run_frozen_pane_dock(project: _Path, command: list[str] | None = None, *, position: str | None = None, size: int | None = None, rows: int | None = None, env: Mapping[str, str] | None = None, tty_in_fd: int | None = None, tty_out_fd: int | None = None) -> int:
    if not (pty and termios and tty): return 1
    import ce_ui, plan_cli, plan_model, plan_render  # noqa: E401
    root, cur = _Path(project), dict(os.environ if env is None else env)
    ifd, ofd = (sys.stdin.fileno() if tty_in_fd is None else int(tty_in_fd)), (sys.stdout.fileno() if tty_out_fd is None else int(tty_out_fd))
    dock_tty = _fd_tty(ifd) or _fd_tty(ofd)
    pos = resolve_pane_position(root, cur, position=position)
    pdim = resolve_pane_size(root, cur, position=pos, size=size if size is not None else rows)
    col, foc, drag, msb, pscr, pfol, seq, ctask, stm, lhb, nocol, (tc, tr) = False, "main", False, 0, 0, True, 0, "", time.monotonic(), 0.0, bool(cur.get("NO_COLOR")), _ws_io(ofd)
    pstm = stm
    mx, my, mw, mh, dxy, px, py, pw, ph = _rects(tc, tr, pos, pdim, False)
    vt, (mfd, sfd) = _VtScreen(mh, mw), pty.openpty(); _ws_io(sfd, (mh, mw))
    mid = f"{os.getpid()}-{threading.get_ident() % 10000}-{int(time.time() * 1000) % 100000}"
    tkey, cf_scoped, cf_legacy = f"mux:{mid}", mux_ctl_path(root, mid), mux_ctl_path(root)
    my_ptok = proc_utils.pid_start_token(os.getpid())
    def sctl() -> None:
        now_t = time.time()
        doc = {"pid": os.getpid(), "mux_id": mid, "terminalKey": tkey, "tty": dock_tty, "position": pos, "size": pdim, "rows": pdim if pos in {"bottom", "top"} else ph, "collapsed": col, "main_rows": mh, "main_cols": mw, "seq": seq, "updatedAt": now_t, "heartbeatAt": now_t, **({"proc_start": my_ptok} if my_ptok else {})}
        _q(_atomic, cf_scoped, doc)
        if (_read(cf_legacy).get("mux_id") in {None, "", mid}) or not _ctl_alive(_read(cf_legacy), now_t):
            _q(_atomic, cf_legacy, doc)
    if tty_in_fd is None and (ptk := _window_key(cur, root)) and (prec := plan_model.read_active_session(root=Path(root), terminal_key=ptk)):
        if prec.get("task"): _q(plan_model.bind_active_task, str(prec["task"]), session_id=str(prec.get("sessionId") or ""), terminal_key=tkey, root=Path(root))
        elif prec.get("sessionId"): _q(plan_model.begin_session, str(prec["sessionId"]), root=Path(root), terminal_key=tkey)
    write_watch_sentinel(root, tkey, position=pos, size=pdim); sctl()
    child_env = {k: v for k, v in cur.items() if k not in {"LINES", "COLUMNS"}}
    try:
        child = subprocess.Popen(list(command) if command else [str(cur.get("SHELL") or "/bin/sh")], stdin=sfd, stdout=sfd, stderr=sfd, cwd=str(root), env={"TERM": "xterm-256color", "COLORTERM": "truecolor", **child_env, "CHAOS_ENGINE_PLAN_MUX": mid, "CHAOS_ENGINE_PLAN_TERMINAL_KEY": tkey}, start_new_session=True, close_fds=True)
    except Exception:
        _q(os.close, sfd); _q(os.close, mfd); _q(cf_scoped.unlink); _restore_or_unlink_legacy_mux(root); clear_watch_sentinel(root, tkey)
        raise
    _q(os.close, sfd)
    if (stio := _q(termios.tcgetattr, ifd)) is not None: _q(tty.setraw, ifd)
    wflg, owin = [False], (_q(_sig.getsignal, _sig.SIGWINCH) if hasattr(_sig, "SIGWINCH") else None)
    if hasattr(_sig, "SIGWINCH"): _q(_sig.signal, _sig.SIGWINCH, lambda *_a: wflg.__setitem__(0, True))
    wout = lambda s: _q(os.write, ofd, s.encode("utf-8", "replace"))  # noqa: E731
    def apply(nc: int, nr: int, np: str, nd: int, ncl: bool) -> None:
        nonlocal tc, tr, pos, pdim, col, mx, my, mw, mh, dxy, px, py, pw, ph
        omw, omh, tc, tr, pos, pdim, col = mw, mh, nc, nr, np, nd, ncl
        mx, my, mw, mh, dxy, px, py, pw, ph = _rects(nc, nr, np, nd, ncl)
        if (mw, mh) != (omw, omh):
            vt.resize(mh, mw); _ws_io(mfd, (mh, mw))
            if hasattr(_sig, "SIGWINCH") and child.poll() is None: _q(os.killpg, os.getpgid(child.pid), _sig.SIGWINCH)
        sctl()
    lp_cache: dict[str, object] = {"sig": None, "plan": None}
    def lplan() -> dict | None:
        nonlocal ctask, pstm
        msig = (plan_model.active_state_mtime_ns(root=Path(root), terminal_key=tkey), plan_cli._watch_mtimes("", latest=True, root=Path(root), terminal_key=tkey)[1:])
        fnd = ctask if (lp_cache["sig"] is not None and lp_cache["sig"][0] == msig) else (plan_cli.latest_active_task(root=root, terminal_key=tkey) or "")
        if fnd != ctask: ctask, pstm = fnd, time.monotonic()
        if not fnd:
            lp_cache.update(sig=(msig, 0), plan=None); return None
        p_ns = plan_cli._watch_mtimes(fnd, latest=False, root=Path(root), terminal_key=tkey)[0]
        if lp_cache["sig"] == (msig, p_ns): return lp_cache["plan"]  # type: ignore[return-value]
        if (ld := _q(plan_model.load, fnd)) is None and not os.environ.get("CHAOS_ENGINE_TASKS_DIR", "").strip():
            ld = _q(plan_model._load_from_dir, fnd, plan_model._state_dir_for(Path(root)) / "tasks")
        lp_cache.update(sig=(msig, p_ns), plan=ld); return ld
    def draw(*, clear: bool = False) -> None:
        nonlocal pscr
        pl, vrows, prows, rst = lplan(), vt.render_viewport(msb, width=mw), [], "\x1b[0m"
        dn, tot = plan_model.progress(pl) if pl else (0, 0)
        if pw > 0 and ph > 0:
            caps, nm = ce_ui.Capabilities(tty=True, cursor=True, color="" if nocol else "truecolor", unicode=True, hyperlinks=False, width=pw), time.monotonic()
            lns = (plan_render.render_empty_tui(caps, session_id=str((plan_model.read_active_session(root=Path(root), terminal_key=tkey) or {}).get("sessionId") or ""), elapsed_seconds=max(0.0, nm - stm)) if pl is None else plan_render.render_tui(pl, caps, elapsed_seconds=plan_cli._plan_elapsed_seconds(pl, pstm, nm), max_rows=ph, scroll_offset=pscr, auto_follow=pfol)).splitlines()
            if pl and (mr := _ROWS_RE.search(_ANSI_RE.sub("", "\n".join(lns[-3:])))): pscr = max(0, int(mr.group(1)) - 1)
            bv = "\x1b[36m│\x1b[0m" if not nocol else "│"
            bl, ins = (f"{bv}{' ' * max(0, pw - 2)}{bv}" if pw >= 2 else " " * pw), (max(1, len(lns) - (2 if len(lns) >= 4 else 1)) if lns else 0)
            prows = lns[:ph] if len(lns) >= ph else ([bl] * ph if not lns else [*lns[:ins], *([bl] * (ph - len(lns))), *lns[ins:]])
        bf, bg = ["\x1b[?2026h\x1b[?7l\x1b[?25l" + ("\x1b[2J" if clear else "")], ("48;5;24" if foc == "plan" else "48;5;236")
        if pos in {"bottom", "top"}:
            pct, tn = (0 if tot == 0 else round(dn * 100 / tot)), _clip_cols(str((pl or {}).get("task") or ""), 18)
            ttl, rgt = f" {'[+]' if col else '[−]'} ⇕ ChaosEngine Plan ({pos.upper()}) · {dn}/{tot} done ({pct}%)" + (f" · {tn}" if tn and tc >= 88 else ""), f"[{'FOCUS:PLAN · Esc→CLI' if foc == 'plan' else 'Drag/Alt+↑↓ resize · Alt+M edge · Alt+P fold'}] "
            dl = (ttl + f" {'━' * max(1, av - 2)} " + rgt) if (av := tc - _dw(ttl) - _dw(rgt)) >= 3 else _clip_cols(ttl + " " + rgt, tc)
            dl_pad = dl + ("━" * max(0, tc - _dw(dl)))
            bf.extend([*(f"\x1b[{my + i};1H\x1b[2K{rs}{rst}" for i, rs in enumerate(vrows)), f"\x1b[{dxy};1H\x1b[2K\x1b[1;96;{bg}m{_clip_cols(dl_pad, tc)}{rst}", *(f"{plan_cli._anchor_tty_line(ps, py + i, 1, pw)}{rst}" for i, ps in enumerate(prows))])
        else:
            for ri in range(tr):
                r1 = ri + 1
                vs, ps, ds = (vrows[ri] if ri < len(vrows) else " " * mw), (prows[ri] if ri < len(prows) else " " * pw), f"\x1b[1;96;{bg}m{('+' if col else '−') if ri == 0 else ('⇔' if ri == tr // 2 else '┃')}{rst}"
                if pos == "right":
                    row_s = f"\x1b[{r1};1H\x1b[2K{vs}{rst}\x1b[{r1};{dxy}H\x1b[0K{ds}" + (f"{plan_cli._anchor_tty_line(ps, r1, px, pw, clear_row=False)}{rst}" if not col else "")
                else:
                    row_s = (f"{plan_cli._anchor_tty_line(ps, r1, 1, pw)}{rst}\x1b[{r1};{dxy}H\x1b[0K{ds}{vs}{rst}" if not col else f"\x1b[{r1};1H\x1b[2K{ds}{vs}{rst}")
                bf.append(row_s)
        if foc == "main" and msb == 0 and vt.cvis: bf.append(f"\x1b[{_cl(my + vt.cy, 1, tr)};{_cl(mx + vt.cx, 1, tc)}H\x1b[?25h")
        wout("".join(bf) + "\x1b[?7h\x1b[?2026l")
    def step_sz(du: int) -> None:
        nonlocal seq; seq += 1; hz = pos in {"bottom", "top"}
        apply(tc, tr, pos, _cl(pdim + (du if hz else du * 2), *((MIN_PANE_ROWS, max(MIN_PANE_ROWS, tr - 6)) if hz else (MIN_PANE_COLS, max(MIN_PANE_COLS, tc - 24)))), False)
    def onin(raw: bytes) -> bool:
        nonlocal foc, drag, msb, pscr, pfol, seq
        dirty, txt, i, fwd = False, raw.decode("utf-8", "replace"), 0, []
        while i < len(txt):
            rem = txt[i:]
            if m := _SGR_RE.match(rem):
                cb, cx, cy, kd = int(m.group(1)), int(m.group(2)), int(m.group(3)), m.group(4)
                i, in_m, hz = i + len(m.group(0)), (mx <= cx < mx + mw and my <= cy < my + mh), (pos in {"bottom", "top"})
                if cb in {64, 65}:
                    if in_m: msb = _cl(msb + (3 if cb == 64 else -3), 0, len(vt.scrollback))
                    else: pscr, pfol = max(0, pscr + (-2 if cb == 64 else 2)), False
                    dirty = True
                elif cb == 0 and kd == "M":
                    if (hz and cy == dxy) or (not hz and cx == dxy):
                        if (hz and cx <= 5) or (not hz and cy <= 2): seq += 1; apply(tc, tr, pos, pdim, not col)
                        else: drag = True
                        dirty = True
                    else: nf = "main" if in_m else "plan"; dirty, foc, drag = (dirty or foc != nf), nf, False
                elif cb == 32 and kd == "M" and drag:
                    seq, nd = seq + 1, ((tr - cy) if pos == "bottom" else ((cy - 1) if pos == "top" else ((tc - cx) if pos == "right" else (cx - 1))))
                    apply(tc, tr, pos, pdim if nd <= 1 else _cl(nd, *((MIN_PANE_ROWS, max(MIN_PANE_ROWS, tr - 6)) if hz else (MIN_PANE_COLS, max(MIN_PANE_COLS, tc - 24)))), nd <= 1); dirty = True
                elif kd == "m" and cb in {0, 32}: drag = False
            elif rem.startswith(("\x1b[1;3A", "\x1b\x1b[A", "\x1b[1;3C", "\x1b\x1b[C", "\x1b[1;3B", "\x1b\x1b[B", "\x1b[1;3D", "\x1b\x1b[D")):
                step_sz(+2 if any(rem.startswith(p) for p in ("\x1b[1;3A", "\x1b\x1b[A", "\x1b[1;3C", "\x1b\x1b[C")) else -2); i, dirty = i + (6 if rem.startswith("\x1b[1;3") else 4), True
            elif rem.startswith(("\x1b[5;3~", "\x1b\x1b[5~", "\x1b[6;3~", "\x1b\x1b[6~")):
                stp = max(1, mh // 2); i, msb, dirty = i + (5 if rem.startswith("\x1b\x1b") else 6), _cl(msb + (stp if "5" in rem[:5] else -stp), 0, len(vt.scrollback)), True
            elif rem.startswith(("\x1bp", "\x1bP", "\x1bm", "\x1bM")):
                mv_e, i, seq, dirty = rem[1] in {"m", "M"}, i + 2, seq + 1, True; nx = _CYC[(_CYC.index(pos) + 1) % 4] if mv_e else pos
                apply(tc, tr, nx, resolve_pane_size(root, cur, position=nx) if mv_e else pdim, False if mv_e else not col)
            elif foc == "plan":
                cn, noff, nfol, rdl, act = step_plan_key(rem, pscr, pfol, max(1, ph - 5)); i += cn
                if act in {"scroll", "follow"}: pscr, pfol, dirty = noff, nfol, True
                elif act == "resize": step_sz(rdl); dirty = True
                elif act in {"quit", "blur"}: foc, dirty = "main", True
            else: fwd.append(txt[i]); i += 1
        if fwd:
            if msb: msb, dirty = 0, True
            _q(os.write, mfd, "".join(fwd).encode("utf-8", "replace"))
        return dirty
    wout("\x1b[?1049h\x1b[?25l\x1b[?1000h\x1b[?1002h\x1b[?1006h"); draw(); lsig, lpoll, lctl, cms = (), time.monotonic(), 0.0, (-1, -1)
    try:
        while True:
            nsz = _ws_io(ofd, fb=(tc, tr))
            if wflg[0] or nsz != (tc, tr):
                wflg[0] = False; apply(*nsz, pos, pdim, col); draw(clear=True)
            rdy, need = (_q(_sel.select, [mfd, ifd], [], [], 0.05) or ([],))[0], False
            if mfd in rdy:
                if not (chk := (_q(os.read, mfd, 16384) or b"")): break
                vt.feed_bytes(chk); need = True
            if ifd in rdy and (ub := (_q(os.read, ifd, 4096) or b"")): need = onin(ub) or need
            nm, clear_mv = time.monotonic(), False
            if nm - lctl >= 0.15:
                lctl = nm
                c_cur = tuple((p.stat().st_mtime_ns, p.stat().st_size) if p.is_file() else (0, 0) for p in (cf_scoped, cf_legacy))
                if c_cur != cms:
                    cms = c_cur; s_doc, l_doc = _read(cf_scoped), _read(cf_legacy)
                    ext = max((s_doc, l_doc if l_doc.get("mux_id") == mid else {}), key=lambda d: int(d.get("seq") or 0))
                    if int(ext.get("seq") or 0) > seq:
                        seq, ep = int(ext["seq"]), str(ext.get("position") or pos)
                        apply(tc, tr, ep if ep in PANE_POSITIONS else pos, int(ext.get("size") or ext.get("rows") or pdim), bool(ext.get("collapsed", col))); need = clear_mv = True
            if nm - lhb >= 5.0: touch_watch_heartbeat(root, tkey); lhb = nm
            if nm - lpoll >= 0.25:
                lpoll, cp = nm, lplan()
                if (sg := (ctask, (cp or {}).get("goal") or "", int((cp or {}).get("revision") or 0), tuple((s.get("id"), s.get("title"), s.get("status"), s.get("activeText"), s.get("note")) for s in ((cp or {}).get("steps") or [])), int(nm - stm) // 5)) != lsig: lsig, need = sg, True
            if need: draw(clear=clear_mv)
            if child.poll() is not None:
                while (_q(_sel.select, [mfd], [], [], 0.01) or ([],))[0] and (rc2 := (_q(os.read, mfd, 16384) or b"")): vt.feed_bytes(rc2); draw()
                break
    finally:
        wout("\x1b[?1006l\x1b[?1002l\x1b[?1000l\x1b[?25h\x1b[?1049l")
        if stio is not None: _q(termios.tcsetattr, ifd, termios.TCSADRAIN, stio)
        if owin is not None and hasattr(_sig, "SIGWINCH"): _q(_sig.signal, _sig.SIGWINCH, owin)
        _q(os.close, mfd)
        if child.poll() is None: proc_utils.terminate_process(child.pid, tree=True, timeout=0.5)
        _q(cf_scoped.unlink)
        if _read(cf_legacy).get("mux_id") in {None, "", mid}: _restore_or_unlink_legacy_mux(root)
        if str(tkey).startswith("mux:"): _q(plan_model.terminal_record_path(tkey, root=Path(root)).unlink, True)
        clear_watch_sentinel(root, tkey)
    return int(child.poll() or 0)
