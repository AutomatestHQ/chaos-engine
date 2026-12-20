#!/usr/bin/env python3
"""Shared continuation decision function & scratchpad helpers (REQ-2..REQ-5).

Operates on ChaosEngine's existing single task ledger (`runtime/task_ledger.py`,
outside worktrees in `$CHAOS_ENGINE_TASKS_DIR` or `~/.local/state/chaos-engine/tasks`).
Never creates a parallel plan store. Stdlib only.

Used by all three continuation adapters:
1. Stop-hook hosts (Claude Code, Codex, Grok, Gemini; GAP-EXIT2 per parity matrix)
2. OpenCode V2 plugin (`ctx.event.subscribe` idle -> `ctx.session.prompt`)
3. Hookless outer runner (`tool.py loop TASK -- <cmd>` / `dispatch.py --loop`)
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shlex
import subprocess  # nosec B404 - fixed git argv and explicit check commands.
from pathlib import Path
from typing import Any, Mapping, Sequence
import sys

def _ce_loader_mod():
    try:
        from hooks import _part_loader
        return _part_loader
    except ImportError:
        _r = str(Path(__file__).resolve().parents[1])
        if _r not in sys.path:
            sys.path.insert(0, _r)
        try:
            from hooks import _part_loader
            return _part_loader
        except ImportError:
            _h = str(Path(__file__).resolve().parent)
            if _h not in sys.path:
                sys.path.insert(0, _h)
            import _part_loader
            return _part_loader


def _ce_load_module(module_name: str, path, *, cache: bool = False, check_mtime: bool = False):
    return _ce_loader_mod().load_module(module_name, path, cache=cache, check_mtime=check_mtime)


OPEN_STATUSES = frozenset({"todo", "pending", "in-progress", "in_progress"})
TERMINAL_STATUSES = frozenset({"done", "dropped", "merged", "blocked"})

DEFAULT_MAX_ITERATIONS = 25
MAX_STALL_ITERATIONS = 2
MAX_REPEAT_FAIL_HASH = 3
MAX_SPLIT_DEPTH = 1
SCRATCHPAD_MAX_LINES = 60


def working_tree_fingerprint(workdir: Path, item_files: Sequence[str]) -> str:
    """Return a deterministic fingerprint of (HEAD, item_files content/diff).

    Keying Check freshness on this fingerprint instead of HEAD alone ensures any
    uncommitted edit to an item's files immediately invalidates an earlier Check.
    """
    h = hashlib.sha256()
    head = ""
    try:
        r = subprocess.run(
            ["git", "-C", str(workdir), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if r.returncode == 0:
            head = r.stdout.strip()
    except OSError:
        head = ""
    h.update(f"HEAD={head}\n".encode("utf-8"))

    for rel in sorted({p.replace("\\", "/").lstrip("./") for p in item_files if p.strip()}):
        fp = (workdir / rel).resolve()
        h.update(f"FILE={rel}\n".encode("utf-8"))
        if fp.is_file():
            h.update(fp.read_bytes())
        else:
            h.update(b"<MISSING>")
        h.update(b"\n")
    return h.hexdigest()[:16]


def check_scope_violations(files_touched: Sequence[str], item_files: Sequence[str]) -> list[str]:
    """Return touched paths outside an item's declared file list."""
    allowed = {p.replace("\\", "/").lstrip("./") for p in item_files}
    return [f for f in files_touched if f.replace("\\", "/").lstrip("./") not in allowed]


def next_action_after_failures(
    item_id: str,
    *,
    failed_checks: int,
    split_depth: int = 0,
    same_fail_hash_count: int = 0,
) -> str:
    """Apply ADaPT as-needed decomposition with a hard split-depth cap (REQ-2 AC5)."""
    if same_fail_hash_count >= MAX_REPEAT_FAIL_HASH:
        if split_depth < MAX_SPLIT_DEPTH:
            return f"split {item_id}"
        return f"blocked: repeated check failure on {item_id}"
    if failed_checks >= 2:
        if split_depth < MAX_SPLIT_DEPTH:
            return f"split {item_id}"
        return f"blocked: needs-orchestrator ({item_id} failed after split)"
    return f"retry {item_id}"


PACING_THRESHOLDS = (0.50, 0.75, 0.90, 0.95)


def format_pacing_context(
    snapshot: Mapping[str, Any],
    *,
    iterations_used: int = 0,
    max_iterations: int = DEFAULT_MAX_ITERATIONS,
    prev_ratio: float | None = None,
) -> str:
    """Emit compact 1-line dynamic pacing context only on state/threshold crossings (#1019 Slice 2)."""
    ratio = snapshot.get("elapsed_ratio")
    if ratio is None or not isinstance(ratio, (int, float)) or isinstance(ratio, bool):
        return ""
    if prev_ratio is not None:
        crossed = any(prev_ratio < t <= ratio for t in PACING_THRESHOLDS)
        if not crossed:
            return ""
    elapsed_m = float(snapshot.get("elapsed_seconds") or 0.0) / 60.0
    budget_m = float(snapshot.get("budget_seconds") or 0.0) / 60.0
    mode = str(snapshot.get("pacing_directive") or "use_available_resources")
    extra = (f" ac={ac:.0f}%" + ("(ckpt)" if ac >= 85 else "") if isinstance((ac := snapshot.get("autocompact_used_pct")), (int, float)) and not isinstance(ac, bool) else "") + (f" miss={str(snapshot['last_miss_cause'])[:24]}" if snapshot.get("last_miss_cause") else "")
    return f"[ce-pacing elapsed={elapsed_m:.1f}m/{budget_m:.0f}m ({float(ratio):.2f}) iter={iterations_used}/{max_iterations} mode={mode}{extra}]"
def compute_stop_state_hash(t,d,g)->str:return hashlib.sha256(json.dumps([t or "none",sorted(map(str,d)),g or "no-git"]).encode()).hexdigest()[:16]
def has_active_session_crons(p)->bool:
 import math as _m,time as _t;from datetime import datetime as _dt,timezone as _tz
 cs=p.get("session_crons") if isinstance(p,Mapping) else None;nw=_t.time()
 def _ok(c):
  nr=c.get("next_run") if isinstance(c,Mapping) and isinstance(c.get("id"),str) and c["id"].strip() and str(c.get("status") or "").casefold() in {"active","scheduled"} else None
  try:return (_m.isfinite(nr) and nr>nw) if type(nr) in (int,float) else (isinstance(nr,str) and ((d:=_dt.fromisoformat(nr.strip().replace("Z","+00:00"))).tzinfo and d or d.replace(tzinfo=_tz.utc)).timestamp()>nw)
  except (ValueError,OverflowError,OSError):return False
 return isinstance(cs,list) and bool(cs) and all(_ok(c) for c in cs)
def check_stop_circuit_breaker(sd:Path,sid:str,*,task_id="none",unpaid_duties=(),git_tree_digest="",max_strikes=3)->dict:
 sf=f"{''.join(c for c in sid if c.isalnum() or c in '._-')[:40] or 'd'}-{hashlib.sha256(sid.encode('utf-8','replace')).hexdigest()[:12]}"
 sh=compute_stop_state_hash(task_id,unpaid_duties,git_tree_digest);fp=Path(sd)/f"stop-breaker-{sf}.json"
 try:pr=json.loads(fp.read_text(encoding="utf-8"))
 except (OSError,ValueError):pr={}
 st=int(pr.get("strikes") or 0)+1 if isinstance(pr,dict) and pr.get("state_hash")==sh else 1;tr=st>=max_strikes;rec={"state_hash":sh,"strikes":st,"unpaid_duties":sorted(map(str,unpaid_duties))}
 _ce_load_module("_ce_aio",Path(__file__).resolve().parents[1]/"runtime/atomic_io.py",cache=True).atomic_write_json(fp,rec,indent=None,fsync=False)
 return {**rec,"allow_stop":tr,"reason":"stop_circuit_breaker_tripped" if tr else f"strike_{st}/{max_strikes}"}


def evaluate_continuation(
    *,
    ledger_active: bool,
    session_matches: bool = True,
    open_items: Sequence[Mapping[str, Any]] = (),
    iterations_used: int = 0,
    max_iterations: int = DEFAULT_MAX_ITERATIONS,
    stalled_iterations: int = 0,
    same_fail_hash_count: int = 0,
    user_aborted: bool = False,
    compaction_pending: bool = False,
    env_unavailable: bool = False,
    session_crons: Sequence[Any] = (),
    resume_text: str = "",
) -> dict[str, Any]:
    """Single provider-neutral continuation decision function (REQ-5).

    Returns:
      - ``continue_loop``: bool
      - ``exit_code``: ``2`` when blocking a Stop hook to continue, ``0`` to allow stop
      - ``reason``: machine-readable code
      - ``prompt``: exact re-trigger text (`resume TASK` + fixed instruction)
    """
    if not ledger_active:
        return {"continue_loop": False, "exit_code": 0, "reason": "no_active_ledger", "prompt": ""}
    if not session_matches:
        return {"continue_loop": False, "exit_code": 0, "reason": "foreign_session_ledger", "prompt": ""}
    if user_aborted:
        return {"continue_loop": False, "exit_code": 0, "reason": "user_aborted", "prompt": ""}
    if has_active_session_crons({"session_crons": session_crons}):
        return {"continue_loop": False, "exit_code": 0, "reason": "session_crons_active", "prompt": ""}
    if compaction_pending:
        return {"continue_loop": False, "exit_code": 0, "reason": "compaction_pending", "prompt": ""}
    if env_unavailable:
        return {"continue_loop": False, "exit_code": 0, "reason": "blocked: env_unavailable", "prompt": ""}
    if not open_items:
        return {"continue_loop": False, "exit_code": 0, "reason": "all_items_closed", "prompt": ""}
    if iterations_used >= max_iterations:
        return {"continue_loop": False, "exit_code": 0, "reason": "max_iterations_reached", "prompt": ""}
    if stalled_iterations >= MAX_STALL_ITERATIONS:
        return {"continue_loop": False, "exit_code": 0, "reason": "blocked: stalled", "prompt": ""}
    if same_fail_hash_count >= MAX_REPEAT_FAIL_HASH:
        return {"continue_loop": False, "exit_code": 0, "reason": "blocked: repeated_failure", "prompt": ""}

    body = resume_text.strip()
    suffix = "Do the `Resume at:` action, then checkpoint."
    prompt = f"{body}\n\n{suffix}" if body else suffix
    return {
        "continue_loop": True,
        "exit_code": 2,
        "reason": "open_items_remain",
        "prompt": prompt,
        "open_count": len(open_items),
    }


def write_scratchpad_atomic(
    tasks_dir: Path,
    task_name: str,
    *,
    goal: str,
    current_item: str,
    decisions: Sequence[str] = (),
    open_questions: Sequence[str] = (),
    files_touched: Sequence[str] = (),
    last_check_tail: Sequence[str] = (),
    next_action: str = "",
) -> tuple[Path, Path]:
    """Atomically write TASK.scratch.md (<=60 lines) with overflow to TASK.decisions.md (REQ-4)."""
    tasks_dir.mkdir(parents=True, exist_ok=True)
    scratch_path = tasks_dir / f"{task_name}.scratch.md"
    decisions_path = tasks_dir / f"{task_name}.decisions.md"

    lines: list[str] = [
        f"# Scratchpad: {task_name}",
        f"Goal: {goal.strip()}",
        f"Current item: {current_item.strip()}",
        f"Next action: {next_action.strip()}",
        "",
        "## Files touched",
    ]
    lines.extend(f"- {f}" for f in files_touched[:12])
    lines.append("")
    lines.append("## Last Check tail")
    lines.extend(f"  {ln}" for ln in list(last_check_tail)[-5:])
    if open_questions:
        lines.append("")
        lines.append("## Open questions")
        lines.extend(f"- {q}" for q in open_questions[:5])

    decision_lines = [f"- {d}" for d in decisions]
    if decision_lines:
        lines.append("")
        lines.append("## Decisions")

    budget_for_decisions = max(0, SCRATCHPAD_MAX_LINES - len(lines))
    kept_decisions = decision_lines[-budget_for_decisions:] if budget_for_decisions else []
    overflow_decisions = decision_lines[: len(decision_lines) - len(kept_decisions)]
    lines.extend(kept_decisions)
    lines = lines[:SCRATCHPAD_MAX_LINES]

    if overflow_decisions:
        existing = decisions_path.read_text(encoding="utf-8") if decisions_path.is_file() else f"# Decisions: {task_name}\n"
        new_overflow = [d for d in overflow_decisions if d not in existing]
        if new_overflow:
            tmp_dec = decisions_path.with_suffix(f".md.tmp.{os.getpid()}")
            tmp_dec.write_text(existing.rstrip("\n") + "\n" + "\n".join(new_overflow) + "\n", encoding="utf-8")
            os.replace(tmp_dec, decisions_path)

    tmp_scr = scratch_path.with_suffix(f".md.tmp.{os.getpid()}")
    tmp_scr.write_text("\n".join(lines).rstrip("\n") + "\n", encoding="utf-8")
    os.replace(tmp_scr, scratch_path)
    return scratch_path, decisions_path


def small_window_enabled(workdir: Path | None = None) -> bool:
    """True when REQ-1 context-budget small-window mode is active."""
    tree = Path(__file__).resolve().parents[1]
    candidate = tree / "runtime" / "context_budget.py"
    if not candidate.is_file():
        return False
    try:
        mod = _load_cached("_ce_cg_context_budget", candidate)
        return bool(mod.detect_context_budget(workdir).get("enabled"))
    except (OSError, ValueError, RuntimeError, AttributeError, TypeError, ImportError):
        return False


def _load_cached(module_name: str, path: Path):
    loader_path = Path(__file__).resolve().parents[1] / "runtime" / "_loader.py"
    loader = _ce_load_module("ce_runtime_loader", loader_path)
    return loader.load_cached(module_name, path)


def _run_configured_shell_check(command: str, *, cwd: Path, timeout: int):
    """Configured Check command. Shell operators stay in this helper."""
    needs_shell = any(token in command for token in ("|", "&&", ";", ">", "<", "`"))
    if needs_shell:
        return subprocess.run(  # nosec B602 - harness-configured Check command
            command,
            shell=True,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    argv = shlex.split(command, posix=(os.name != "nt"))
    return subprocess.run(
        argv,
        shell=False,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def run_check_command(
    workdir: Path,
    command: str,
    item_files: Sequence[str],
    *,
    timeout: int = 120,
) -> dict[str, Any]:
    """Run a harness-owned Check command in ``workdir`` and bind working-tree fingerprint."""
    try:
        completed = _run_configured_shell_check(command, cwd=workdir, timeout=timeout)
        returncode = int(completed.returncode)
        combined = "\n".join(
            part for part in (completed.stdout or "", completed.stderr or "") if part.strip()
        )
    except subprocess.TimeoutExpired as exc:
        returncode = 124
        combined = f"check command timed out after {timeout}s: {exc}"
    except OSError as exc:
        returncode = 127
        combined = f"check command failed to launch: {exc}"
    lines = [line for line in combined.splitlines() if line.strip()]
    tail = lines[-5:]
    fp = working_tree_fingerprint(workdir, item_files)
    fail_hash = ""
    if returncode != 0:
        fail_hash = hashlib.sha256("\n".join(tail).encode("utf-8")).hexdigest()[:12]
    return {
        "command": command,
        "returncode": returncode,
        "tail": tail,
        "fingerprint": fp,
        "fail_hash": fail_hash,
    }


CONTINUATION_HALT_REASONS = frozenset({
    "blocked: stalled",
    "blocked: repeated_failure",
    "max_iterations_reached",
})


def progress_fingerprint(workdir: Path, row_count: int) -> str:
    """Return a deterministic progress token from ledger rows + git content diff + HEAD."""
    h = hashlib.sha256()
    h.update(f"ROWS={row_count}\n".encode("utf-8"))
    for args in (
        ["git", "-C", str(workdir), "rev-parse", "HEAD"],
        ["git", "-C", str(workdir), "diff", "HEAD"],
        ["git", "-C", str(workdir), "status", "--porcelain"],
    ):
        try:
            r = subprocess.run(args, capture_output=True, text=True, timeout=5, check=False)
            out = r.stdout if r.returncode == 0 else ""
        except OSError:
            out = ""
        h.update(out.encode("utf-8", errors="replace"))
        h.update(b"\x00")
    return h.hexdigest()[:16]


def cont_state_path(tasks_dir: Path, task_name: str) -> Path:
    """Path to the atomic per-task continuation counter file beside TASK.jsonl."""
    return tasks_dir / f"{task_name}.cont.json"


def load_cont_state(tasks_dir: Path, task_name: str) -> dict[str, Any]:
    path = cont_state_path(tasks_dir, task_name)
    try:
        parsed = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(parsed, dict):
            return parsed
    except (OSError, json.JSONDecodeError, ValueError):
        pass
    return {}


def save_cont_state(tasks_dir: Path, task_name: str, state: Mapping[str, Any]) -> Path:
    tasks_dir.mkdir(parents=True, exist_ok=True)
    path = cont_state_path(tasks_dir, task_name)
    tmp = path.with_suffix(f".json.tmp.{os.getpid()}")
    tmp.write_text(json.dumps(dict(state), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return path


def set_cont_flags(
    tasks_dir: Path,
    task_name: str,
    *,
    user_aborted: bool | None = None,
    compaction_pending: bool | None = None,
    reset: bool = False,
) -> dict[str, Any]:
    state = {} if reset else load_cont_state(tasks_dir, task_name)
    if user_aborted is not None:
        state["user_aborted"] = bool(user_aborted)
    if compaction_pending is not None:
        state["compaction_pending"] = bool(compaction_pending)
    save_cont_state(tasks_dir, task_name, state)
    return state


def consecutive_fail_hash_count(rows: Sequence[Mapping[str, Any]], state_count: int = 0) -> int:
    """Count trailing consecutive identical non-empty check fail hashes across ledger rows."""
    latest = ""
    run = 0
    for row in reversed(rows):
        check_res = row.get("last_check") if isinstance(row.get("last_check"), Mapping) else row.get("check_result")
        if not isinstance(check_res, Mapping):
            continue
        fhash = str(check_res.get("fail_hash") or "").strip()
        if not fhash:
            break
        if not latest:
            latest = fhash
            run = 1
        elif fhash == latest:
            run += 1
        else:
            break
    return max(run, int(state_count))


TERMINAL_STEPS = frozenset({"done", "dismissed", "archived"})


def _git_head(workdir: Path) -> str:
    try:
        r = subprocess.run(
            ["git", "-C", str(workdir), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        return r.stdout.strip() if r.returncode == 0 else ""
    except OSError:
        return ""


def evaluate_task_stop(
    ledger_mod: Any,
    cwd: Path,
    *,
    session_id: str = "",
    task_name: str = "",
    user_aborted: bool = False,
    compaction_pending: bool = False,
    max_iterations: int = DEFAULT_MAX_ITERATIONS,
    record_progress: bool = True,
    require_session_match: bool = False,
) -> dict[str, Any]:
    """Resolve active item-bearing ledger for ``cwd`` and run ``evaluate_continuation``."""
    if ledger_mod is None or not hasattr(ledger_mod, "unfinished"):
        return evaluate_continuation(ledger_active=False)

    chosen = task_name.strip()
    if chosen:
        if not ledger_mod.ledger(chosen).is_file():
            return evaluate_continuation(ledger_active=False)
        rows = ledger_mod.entries(chosen)
        stepped = [r for r in rows if "step" in r]
        if stepped and stepped[-1].get("step") in TERMINAL_STEPS:
            return evaluate_continuation(ledger_active=False)
    else:
        for row in ledger_mod.unfinished(cwd):
            cand = str(row.get("task") or "")
            if cand and ledger_mod.items(cand):
                chosen = cand
                break
        if not chosen:
            return evaluate_continuation(ledger_active=False)
        rows = ledger_mod.entries(chosen)

    all_items = ledger_mod.items(chosen)
    if not all_items:
        return evaluate_continuation(ledger_active=False)

    tasks_dir = ledger_mod.tasks_root()
    state = load_cont_state(tasks_dir, chosen)
    recorded_sid = str(
        ledger_mod.last_field(rows, "session_id") or state.get("session_id") or ""
    ).strip()
    if session_id and (
        (recorded_sid and recorded_sid != session_id)
        or (require_session_match and not recorded_sid)
    ):
        return {**evaluate_continuation(ledger_active=True, session_matches=False), "task": chosen}
    if require_session_match and not session_id:
        if recorded_sid:
            return {**evaluate_continuation(ledger_active=True, session_matches=False), "task": chosen}
        recorded_head = str(ledger_mod.last_field(rows, "head") or "").strip()
        workdir = Path(str(ledger_mod.last_field(rows, "workdir") or cwd))
        if recorded_head:
            cur_head = _git_head(workdir)
            if cur_head and cur_head != recorded_head:
                return {"continue_loop": False, "exit_code": 0, "reason": "stale_ledger", "prompt": "", "task": chosen}

    open_items = [
        item for item in all_items.values()
        if str(item.get("status") or "").casefold() in OPEN_STATUSES
    ]
    eff_aborted = bool(user_aborted or state.get("user_aborted"))
    eff_compacting = bool(compaction_pending or state.get("compaction_pending"))
    iterations_used = int(state.get("iterations_used", 0))
    stalled_iterations = int(state.get("stalled_iterations", 0))
    open_fail_max = max((int(item.get("same_fail_hash_count") or 0) for item in open_items), default=0)
    same_fail = max(open_fail_max, int(state.get("same_fail_hash_count", 0))) if open_items else 0
    workdir = Path(str(ledger_mod.last_field(rows, "workdir") or cwd))
    env_unavail = False
    try:
        os.stat(workdir)
    except OSError as exc:
        import errno as _errno
        if exc.errno in {getattr(_errno, "ENOTCONN", 107), getattr(_errno, "ESTALE", 116)}:
            env_unavail = True

    if record_progress and open_items and not eff_aborted and not eff_compacting and not env_unavail:
        sig = progress_fingerprint(workdir, len(rows))
        last_sig = state.get("last_sig")
        if last_sig is None or sig != last_sig:
            stalled_iterations = 0
        else:
            stalled_iterations += 1
        state["last_sig"] = sig

    resume_text = str(ledger_mod.brief(chosen) or "")
    decision = evaluate_continuation(
        ledger_active=True,
        session_matches=True,
        open_items=open_items,
        iterations_used=iterations_used,
        max_iterations=max_iterations,
        stalled_iterations=stalled_iterations,
        same_fail_hash_count=same_fail,
        user_aborted=eff_aborted,
        compaction_pending=eff_compacting,
        env_unavailable=env_unavail,
        resume_text=resume_text,
    )
    if record_progress:
        if not state.get("session_id") and (recorded_sid or session_id):
            state["session_id"] = recorded_sid or session_id
        if decision["continue_loop"]:
            iterations_used += 1
        state["iterations_used"] = iterations_used
        state["stalled_iterations"] = stalled_iterations
        state["last_reason"] = decision["reason"]
        save_cont_state(tasks_dir, chosen, state)
    return {
        **decision,
        "task": chosen,
        "iterations_used": iterations_used,
        "stalled_iterations": stalled_iterations,
    }
