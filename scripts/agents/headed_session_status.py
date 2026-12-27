#!/usr/bin/env python3
"""Inspect headed gs-* tmux sessions for unchanged-pane stalls, host load & BLOCKED: markers (#1349)."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
from typing import Any

_BLOCKED_RE = re.compile(r"(?m)(?:^\s*|^\s*-\s*State:\s*)BLOCKED:\s*(.+)$")
_SAFE_SHORT_RE = re.compile(r"^[A-Za-z0-9._-]+$")


def host_load_status() -> dict[str, Any]:
    cores = os.cpu_count() or 1
    try:
        load1 = float(os.getloadavg()[0])
    except (AttributeError, OSError):
        load1 = 0.0
    return {"load1": round(load1, 2), "cores": cores, "high_load": load1 > float(cores)}


def list_gs_sessions(tmux_bin: str = "tmux") -> list[str]:
    proc = subprocess.run([tmux_bin, "ls", "-F", "#{session_name}"], capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        return []
    return sorted(ln.strip() for ln in proc.stdout.splitlines() if ln.strip().startswith("gs-"))


def capture_pane(session: str, tmux_bin: str = "tmux") -> str:
    proc = subprocess.run([tmux_bin, "capture-pane", "-p", "-J", "-t", f"={session}", "-S", "-200"], capture_output=True, text=True, check=False)
    return proc.stdout if proc.returncode == 0 else ""


def extract_blocked_markers(text: str) -> list[str]:
    return [m.group(1).strip() for m in _BLOCKED_RE.finditer(text or "")]


def _safe_report_path(reports_dir: Path | None, short: str) -> Path | None:
    if reports_dir is None or not short or not _SAFE_SHORT_RE.fullmatch(short) or short in {".", ".."}:
        return None
    base = reports_dir.resolve()
    cand = reports_dir / f"{short}.md"
    if cand.is_symlink():
        return None
    try:
        resolved = cand.resolve()
    except OSError:
        return None
    if not resolved.is_relative_to(base) or not resolved.is_file():
        return None
    return resolved


def _safe_since(raw: Any, fallback: float) -> float:
    if isinstance(raw, bool):
        return fallback
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return fallback
    return val if math.isfinite(val) and val <= fallback else fallback


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(data, indent=2, sort_keys=True) + "\n")
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def inspect_sessions(
    *,
    sessions: list[str],
    pane_reader,
    reports_dir: Path | None = None,
    state_file: Path | None = None,
    stale_minutes: float = 10.0,
    now: float | None = None,
    load_info: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if not math.isfinite(stale_minutes) or stale_minutes < 0:
        raise ValueError(f"stale_minutes must be a finite non-negative number, got {stale_minutes!r}")
    ts = time.time() if now is None else float(now)
    load = host_load_status() if load_info is None else load_info
    prev_state: dict[str, dict[str, Any]] = {}
    if state_file and state_file.is_file() and not state_file.is_symlink():
        try:
            loaded = json.loads(state_file.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                prev_state = {str(k): v for k, v in loaded.items() if isinstance(v, dict)}
        except (OSError, ValueError):
            prev_state = {}
    next_state: dict[str, dict[str, Any]] = {}
    rows: list[dict[str, Any]] = []
    for sess in sessions:
        short = sess.removeprefix("gs-")
        pane = pane_reader(sess) or ""
        digest = hashlib.sha256(pane.encode("utf-8", errors="replace")).hexdigest()[:16]
        old = prev_state.get(sess)
        since = _safe_since(old.get("since"), ts) if (old and old.get("hash") == digest) else ts
        unchanged_min = round(max(0.0, (ts - since) / 60.0), 2)
        next_state[sess] = {"hash": digest, "since": since}
        blocked = extract_blocked_markers(pane)
        report_path = _safe_report_path(reports_dir, short)
        if report_path is not None:
            try:
                rep_txt = report_path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                rep_txt = ""
            for marker in extract_blocked_markers(rep_txt):
                if marker not in blocked:
                    blocked.append(marker)
        possibly_stuck = bool(blocked) or (unchanged_min >= stale_minutes and not load["high_load"])
        rows.append({
            "session": sess,
            "unchanged_minutes": unchanged_min,
            "blocked": blocked,
            "possibly_stuck": possibly_stuck,
            "report_exists": report_path is not None,
        })
    if state_file and not state_file.is_symlink():
        _atomic_write_json(state_file, next_state)
    return {"load": load, "count": len(rows), "sessions": rows}


def main(argv: list[str] | None = None) -> int:
    xdg = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local/state")
    ap = argparse.ArgumentParser(description="Inspect headed gs-* tmux sessions for stalls and BLOCKED: markers.")
    ap.add_argument("--reports-dir", type=Path, default=None)
    ap.add_argument("--state-file", type=Path, default=Path(xdg) / "chaos-engine/headed-status.json")
    ap.add_argument("--stale-minutes", type=float, default=10.0)
    ap.add_argument("--json", action="store_true")
    ns = ap.parse_args(argv)
    if not math.isfinite(ns.stale_minutes) or ns.stale_minutes < 0:
        ap.error("--stale-minutes must be a finite non-negative number")
    sessions = list_gs_sessions()
    rep = inspect_sessions(
        sessions=sessions,
        pane_reader=capture_pane,
        reports_dir=ns.reports_dir,
        state_file=ns.state_file,
        stale_minutes=ns.stale_minutes,
    )
    if ns.json:
        print(json.dumps(rep, indent=2, sort_keys=True))
    else:
        ld = rep["load"]
        print(f"headed-sessions: count={rep['count']} load={ld['load1']}/{ld['cores']} high_load={ld['high_load']}")
        for row in rep["sessions"]:
            tag = "STUCK" if row["possibly_stuck"] else "OK"
            blk = f" BLOCKED={row['blocked']}" if row["blocked"] else ""
            print(f"  [{tag}] {row['session']} unchanged={row['unchanged_minutes']}m report={row['report_exists']}{blk}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
