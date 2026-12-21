#!/usr/bin/env python3
"""Task ledger: resume agent work after a host session cap (#6854).

Some hosts (Grok Bot: about 50 minutes) hard-stop a background session on
wall-clock time. Keepalive pings do not reset such a cap, so the work must be
resumable instead: bounded work units, a short durable ledger line per step,
and a resume brief the next session (or the parent) reads instead of the
transcript. The harness enforces the stop: every in-flight step checkpoint
also checks the session budget (default 35 min), warns in the last 5 minutes,
and exits 3 once it is spent, after recording the step (#7194). A gap longer
than the host cap starts a new session, so a stale ledger never blocks.

    tool.py checkpoint TASK STEP [--branch B] [--pr N] [--next TEXT] [--start]  exit 3 = stop now
    tool.py checkpoint TASK --budget [N | --minutes N] exit 3 = wrap up now
    tool.py resume [TASK]                             brief; exit 6 = absent
    tool.py checkpoint TASK --item ID --group G --status S [--note TEXT]

Delivery ledger (#6980): when a user asks for several tasks, issues, or PRs,
record every item with its target PR group and status before implementing,
show the table, and update the item at each milestone (todo, in-progress,
PR #N, merged, blocked: reason). ``resume`` prints the table, so a resumed
session or the parent sees what is left without the transcript.

Resume at (#7293): the brief's first line is exactly one ``Resume at: <next>``;
a step without ``--next`` warns and keeps the last one.

Crash-safe (ShaftHQ/SHAFT_ENGINE#8065): ``--start --workdir PATH`` declares
the work root. ``/tmp`` and ``/dev/shm`` are refused (exit 5) and other volatile
roots ($TMPDIR, tmpfs) warn. Steps also record ``--head`` (or the work root's
git HEAD) and ``--prereq`` checks (``swap``, ``disk:GiB``, ``mem:GiB``) that
``resume`` re-runs. ``tool.py entry`` lists unfinished tasks, newest first,
stale ones marked. A budget stop records a planned-stop row, and ``resume``
names the cause (box restart, host cap, planned stop). ``checkpoint TASK
--verify`` exits 7 when the work root's pushed HEAD has no checkpoint.
A checkpoint also writes ``TASK.handoff.json``. ``resume`` prints SHA, open
step, and verification from that receipt, not from chat.

State: ``$CHAOS_ENGINE_TASKS_DIR`` or ``~/.local/state/chaos-engine/tasks``,
one ``TASK.jsonl`` per task, outside any worktree so it survives cleanup.
Stdlib only.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import math
import os
import re
import subprocess  # nosec B404 - fixed git argv only.
import sys
import time
from pathlib import Path
def _ce_load_module(module_name: str, path, *, cache: bool = False, check_mtime: bool = False):
    try:
        from hooks import _part_loader
    except ImportError:
        _r = str(Path(__file__).resolve().parents[1])
        if _r not in sys.path:
            sys.path.insert(0, _r)
        from hooks import _part_loader
    return _part_loader.load_module(module_name, path, cache=cache, check_mtime=check_mtime)
NAME_RE = re.compile(r"^[A-Za-z0-9_.-]{1,96}$")
DEFAULT_BUDGET_MINUTES = 35
BUDGET_WARN_MINUTES = 5
HOST_CAP_MINUTES = 50
# L80: per-task kind overrides (explicit --minutes/--budget still wins).
KIND_BUDGET_MINUTES = {
    "test-run": 90.0,
    "testrun": 90.0,
    "test_run": 90.0,
}
# Evidence that the task is a real test run (not a budget-bypass label).
# Strip leading env assignments / cd && chains, then require a runner at argv[0].
TEST_RUN_LEAD_RE = re.compile(
    r"(?i)^(?:(?:[A-Za-z_][A-Za-z0-9_]*=\S*\s+)|(?:cd\s+\S+\s*(?:&&|;)\s*))*"
)
TEST_RUN_REJECT_RE = re.compile(
    r"(?i)^(?:echo|printf|true|false|cat|:|#)"
)
TEST_RUN_CMD_RE = re.compile(
    r"(?i)^(?:"
    r"(?:\./)?gradlew?\s+(?:\S+\s+)*test\b|"
    r"mvnw?(?:\s+\S+)*\s+test\b|"
    r"pytest\b|"
    r"python(?:3)?\s+-m\s+(?:pytest|unittest)\b|"
    r"npm(?:\s+run)?\s+test\b|"
    r"cargo\s+test\b|"
    r"go\s+test\b"
    r")"
)
TEST_RUN_ABUSE_CLASSES = frozenset({
    "cleanup", "pr", "design", "docs", "review", "chore", "release",
})
_SUREFIRE_SUMMARY_RE = re.compile(
    r"Tests run: (\d+), Failures: (\d+), Errors: (\d+), Skipped: (\d+)"
)
# Whole token: letters then digits, bounded by a non-alphanumeric. G54extra is not one.
_SKIP_ID_RE = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]+[0-9]+(?![A-Za-z0-9])")
# After the Surefire summary is removed, ids count only on these lines.
_SKIP_LINE_RE = re.compile(r"(?i)skipped|\bBLOCKED\b")
_TEST_RUN_NEXT_LABELS = ("methods:", "hypothesis:", "command:")
MISSING_NEXT = "(missing: rerun checkpoint with --next \"<exact next step>\")"
STOP_NOW = "stop: push WIP, checkpoint --next, end turn"
OWNER_FINISH_CONTINUE = (
    "owner finish-delivery goal active; checkpoint budget warning only (#7424)"
)
OWNER_FINISH_ENV = "CHAOS_ENGINE_OWNER_FINISH_GOAL"
OWNER_FINISH_STATE = "owner-finish-goal.json"
DONE = "done"
TERMINAL_STEPS = frozenset({DONE, "dismissed", "archived"})
# #8065: work roots a reboot wipes. Refused outright; other volatile roots only warn.
REFUSED_VOLATILE_ROOTS = ("/tmp", "/dev/shm")
VOLATILE_FS_TYPES = frozenset({"tmpfs", "ramfs"})
STALE_DAYS_ENV = "CHAOS_ENGINE_RESUME_STALE_DAYS"
DEFAULT_STALE_DAYS = 7
BOOT_TIME_ENV = "CHAOS_ENGINE_BOOT_TIME"
PLANNED_STOP = "planned-stop"
EXIT_VOLATILE = 5
EXIT_UNCHECKPOINTED = 7
UNTRACKED_TICKET = "UNTRACKED"
_ISSUE_URL_RE = re.compile(r"github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)/(?:issues|pull)/(\d+)", re.I)
_CANON_TICKET_RE = re.compile(r"^([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)#(\d+)$")
_LOCAL_TICKET_RE = re.compile(r"^#?(\d+)$")
_BRANCH_TICKET_RE = re.compile(r"(?:^|[/\-_])(?:issue|gh|ticket|fix|feat)[/\-_](\d+)(?:$|[/\-_])", re.I)
_GIT_REMOTE_REPO_RE = re.compile(r"github\.com[:/]([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?/?$", re.I)
def _norm_repo(r: str) -> str:
    s = str(r or "").strip().removesuffix(".git").strip("/")
    s = m.group(1) if (m := _GIT_REMOTE_REPO_RE.search(s)) else s
    return s if re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", s) else ""
def _read_git_meta(wd: str | Path | None) -> tuple[str, str, str]:
    if not wd: return "", "", ""
    cur, gd, repo_root = Path(wd).resolve(), None, None
    for c in (cur, *cur.parents):
        d = c / ".git"
        if d.is_dir(): gd, repo_root = d, c; break
        if d.is_file():
            try: t = d.read_text(encoding="utf-8").strip()
            except OSError: break
            if t.startswith("gitdir:"): gd, repo_root = (p if (p := Path(t.split(":", 1)[1].strip())).is_absolute() else (c / p).resolve()), c
            break
    if not gd: return "", "", ""
    try: cm = (p if (p := Path((gd / "commondir").read_text(encoding="utf-8").strip())).is_absolute() else (gd / p).resolve()) if (gd / "commondir").is_file() else gd
    except OSError: cm = gd
    br = rp = wt = ""
    try: h = (gd / "HEAD").read_text(encoding="utf-8").strip(); br = h[16:].strip() if h.startswith("ref: refs/heads/") else ""
    except OSError: pass
    try:
        ino = False
        for ln in (cm / "config").read_text(encoding="utf-8", errors="replace").splitlines():
            s = ln.strip()
            if s.startswith("["): ino = s.casefold() == '[remote "origin"]'
            elif ino and s.startswith("url") and "=" in s: rp = _norm_repo(s.split("=", 1)[1]); break
    except OSError: pass
    walk = [cur]
    if repo_root is not None and repo_root != cur:
        for anc in cur.parents:
            walk.append(anc)
            if anc == repo_root: break
    for mf in (gd / "chaos-ticket", *(d / ".chaos-engine-state" / "ticket.json" for d in walk)):
        if mf.is_file():
            try: rm = mf.read_text(encoding="utf-8").strip(); wt = str(json.loads(rm).get("ticket_key") or "") if mf.suffix == ".json" else rm
            except (OSError, json.JSONDecodeError, AttributeError): pass
            if wt: break
    return rp, br, wt
def normalize_ticket_key(raw: str | None, repo: str = "") -> str:
    t = str(raw or "").strip()
    if not t or t.upper() == UNTRACKED_TICKET: return UNTRACKED_TICKET
    if (m := _CANON_TICKET_RE.match(t)) or (m := _ISSUE_URL_RE.search(t)): return f"{m.group(1)}#{m.group(2)}"
    return f"{nr}#{m.group(1)}" if ((m := _LOCAL_TICKET_RE.match(t)) and (nr := _norm_repo(repo))) else UNTRACKED_TICKET
def resolve_ticket_key(*, explicit: str = "", task: str = "", branch: str = "", workdir: str | Path | None = None, repo: str = "") -> str:
    gr, gb, wt = _read_git_meta(workdir); er = _norm_repo(repo) or gr
    for c in (explicit, os.environ.get("CHAOS_ENGINE_TICKET", ""), wt):
        if (tk := normalize_ticket_key(c, er)) != UNTRACKED_TICKET: return tk
    if task and NAME_RE.match(task):
        for r in reversed(entries(task)):
            if (tk := normalize_ticket_key(str(r.get("ticket_key") or ""), er)) != UNTRACKED_TICKET: return tk
    return f"{er}#{m.group(1)}" if ((m := _BRANCH_TICKET_RE.search(branch or gb)) and er) else UNTRACKED_TICKET
def inherit_subagent_ticket(parent_id: str = "", *, session_id: str = "", workdir: str | Path | None = None, task: str = "", ticket: str = "", repo: str = "", state_dir: Path | None = None) -> str:
    p = (Path(state_dir) if state_dir is not None else tasks_root()) / "session-tickets.json"
    aio = _ce_load_module("_ce_task_ledger_atomic_io", Path(__file__).resolve().with_name("atomic_io.py"), cache=True)
    def _read_tbl() -> dict[str, str] | None:
        try:
            raw = json.loads(aio.read_regular_file(p, limit=1_048_576).decode("utf-8")) if p.is_file() else {}
            return {str(k): str(v) for k, v in raw.items() if isinstance(v, str)} if isinstance(raw, dict) else {}
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, AttributeError):
            return {}
        except ValueError:
            return None
    tbl = _read_tbl() or {}
    er = _norm_repo(repo) or _read_git_meta(workdir)[0]
    tk = normalize_ticket_key(ticket, er) if ticket else (normalize_ticket_key(tbl.get(parent_id, ""), er) if parent_id else UNTRACKED_TICKET)
    if tk == UNTRACKED_TICKET and parent_id and tasks_root().is_dir():
        for lp in sorted(tasks_root().glob("*.jsonl")):
            if (hit := next((t for r in reversed(entries(lp.stem)) if str(r.get("session_id") or "") == parent_id and (t := normalize_ticket_key(str(r.get("ticket_key") or ""), er)) != UNTRACKED_TICKET), "")): tk = hit; break
    if tk == UNTRACKED_TICKET: tk = resolve_ticket_key(task=task, workdir=workdir, repo=er)
    if session_id and tk != UNTRACKED_TICKET and tbl.get(session_id) != tk:
        try:
            with aio.file_lock(p):
                cur_tbl = _read_tbl()
                if cur_tbl is not None and cur_tbl.get(session_id) != tk:
                    cur_tbl[session_id] = tk
                    aio.atomic_write_json(p, cur_tbl, indent=None, sort_keys=True)
        except OSError: pass
    return tk
def tasks_root(project: Path | None = None) -> Path:
    override = os.environ.get("CHAOS_ENGINE_TASKS_DIR")
    if override:
        return Path(override)
    if project is not None:
        try:
            from runtime.stores import user_scoped_project_state
        except ImportError:
            user_scoped_project_state = None
        if user_scoped_project_state is not None:
            state = user_scoped_project_state(Path(project))
            if state is not None:
                return state / "tasks"
    try:
        from runtime.user_paths import home_dir
        home = home_dir(strict=True)
    except (ImportError, RuntimeError, OSError):
        home_raw = os.environ.get("CHAOS_ENGINE_USER_HOME", "").strip()
        if home_raw:
            home = Path(home_raw)
        else:
            state_dir = os.environ.get("CHAOS_ENGINE_STATE_DIR", "").strip()
            return Path(state_dir) / "tasks" if state_dir else Path.cwd() / ".chaos-engine-state" / "tasks"
    base = os.environ.get("XDG_STATE_HOME") or str(home / ".local" / "state")
    return Path(base) / "chaos-engine" / "tasks"
def _continuation_gate():
    """Load hooks/continuation_gate.py cleanly from source or installed layout."""
    name = "chaos_engine_continuation_gate"
    if (module := sys.modules.get(name)) is not None: return module
    path = Path(__file__).resolve().parents[1] / "hooks" / "continuation_gate.py"
    return _ce_load_module(name, path, cache=True) if path.is_file() else None
def _resolve_workdir(name: str, given: str = "") -> Path:
    if given:
        return Path(os.path.abspath(os.path.expanduser(given)))
    recorded = last_field(entries(name), "workdir")
    if recorded:
        return Path(recorded)
    return Path.cwd()
def _sync_scratchpad(name: str) -> None:
    """Atomically write TASK.scratch.md (<=60 lines) beside TASK.jsonl (#495 REQ-4)."""
    cg = _continuation_gate()
    if cg is None:
        return
    rows = entries(name)
    item_rows = items(name)
    goal = ""
    current_item = ""
    files_touched: list[str] = []
    last_tail: list[str] = []
    decisions: list[str] = []
    for row in rows:
        if row.get("triage"):
            decisions.append(f"triage={row['triage']}")
        if row.get("owner_note"):
            decisions.append(f"{row.get('item', 'task')}: {row['owner_note']}")
        if row.get("step") and row.get("next"):
            decisions.append(f"{row['step']}: {row['next']}")
    for item_id, irow in item_rows.items():
        if not current_item and _status_head(irow) in {"in-progress", "doing", "todo"}:
            current_item = f"{item_id}: {irow.get('goal') or irow.get('note') or ''}".strip(": ")
            goal = goal or str(irow.get("goal") or irow.get("note") or "")
        for p in irow.get("files_touched") or irow.get("files") or []:
            if p not in files_touched:
                files_touched.append(p)
        lc = irow.get("last_check")
        if isinstance(lc, dict) and lc.get("tail"):
            last_tail = list(lc["tail"])[-5:]
    next_action = str(last_field(rows, "next") or MISSING_NEXT)
    if not goal:
        goal = str(last_field(rows, "step") or name)
    if not current_item:
        current_item = str(last_field(rows, "step") or "none")
    try:
        cg.write_scratchpad_atomic(tasks_root(), name, goal=goal, current_item=current_item, decisions=decisions, files_touched=files_touched, last_check_tail=last_tail, next_action=next_action)
    except OSError: pass
def ledger(name: str) -> Path:
    if not NAME_RE.match(name):
        raise ValueError(f"invalid task name: {name!r}")
    return tasks_root() / f"{name}.jsonl"
def entries(name: str) -> list[dict]:
    path = ledger(name)
    if not path.is_file():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows
def _resolve_env_session_id(explicit: str = "") -> str:
    text = str(explicit or "").strip()
    if text: return text
    up_path = Path(__file__).resolve().with_name("user_paths.py")
    if up_path.is_file():
        try:
            if callable(resolver := getattr(_ce_load_module("_ce_task_ledger_user_paths", up_path), "resolve_env_session_id", None)):
                return resolver(explicit)
        except (OSError, ImportError, AttributeError, RuntimeError, ValueError, TypeError): pass
    return next((v for k in ("CHAOS_ENGINE_SESSION_ID", "CODEX_THREAD_ID", "OPENCODE_SESSION_ID", "ANTIGRAVITY_CONVERSATION_ID") if (v := os.environ.get(k, "").strip())), "")
def record(name: str, step: str, *, branch: str = "", pr: str = "", next_action: str = "",
           start: bool = False, now: float | None = None, spec: str = "", kind: str = "",
           workdir: str = "", head: str = "", prereqs: list[str] | None = None,
           triage: str = "", full_check: dict | None = None, session_id: str = "", ticket: str = "",
           budget: dict | None = None) -> dict:
    sid = _resolve_env_session_id(session_id)
    row: dict = {"t": round(now if now is not None else time.time()), "step": step}
    for key, value in (("branch", branch), ("pr", pr), ("next", next_action), ("spec", spec), ("kind", kind), ("workdir", workdir), ("head", head), ("triage", triage), ("session_id", sid)):
        if value: row[key] = value
    if (tk := resolve_ticket_key(explicit=ticket, task=name, branch=branch, workdir=workdir)) != UNTRACKED_TICKET: row["ticket_key"] = tk
    if prereqs: row["prereq"] = list(prereqs)
    if full_check: row["full_check"] = dict(full_check)
    if budget: row["budget"] = dict(budget)
    if start: row["start"] = True
    path = ledger(name); path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle: handle.write(json.dumps(row, separators=(",", ":")) + "\n")
    _sync_scratchpad(name); return row
ITEM_STATUSES = ("todo", "in-progress", "pr", "merged", "blocked", "skipped", "done", "dropped")
def record_item(
    name: str, item: str, *, group: str = "", status: str = "todo", note: str = "",
    now: float | None = None, files: list[str] | None = None, goal: str = "",
    check: str = "", touched: list[str] | None = None, owner_note: str = "",
    split_from: str = "", check_result: dict | None = None, workdir: str = "",
    session_id: str = "", ticket: str = "",
) -> dict:
    head = status.split(" ", 1)[0].split(":", 1)[0].casefold()
    if head not in ITEM_STATUSES:
        raise ValueError(f"status must start with one of: {', '.join(ITEM_STATUSES)}")
    if head == "blocked" and not note and ":" not in status:
        raise ValueError("blocked needs a reason: --status 'blocked: why' or --note")
    existing = items(name)
    prev = existing.get(item, {})
    cg = _continuation_gate()
    wd = _resolve_workdir(name, workdir)
    # Forward-only / split-only guard: rewording, changing scope/check, or dropping needs --owner-note.
    if prev:
        if head in {"dropped", "skipped"} and not owner_note.strip():
            raise ValueError(f"{name}: dropping/skipping existing item {item} requires --owner-note")
        if goal and prev.get("goal") and goal.strip() != str(prev["goal"]).strip() and not owner_note.strip():
            raise ValueError(f"{name}: rewording item {item} goal requires --owner-note")
        if files is not None and prev.get("files") and list(files) != list(prev["files"]) and not owner_note.strip():
            raise ValueError(f"{name}: changing item {item} files requires --owner-note")
        if check and prev.get("check") and check.strip() != str(prev["check"]).strip() and not owner_note.strip():
            raise ValueError(f"{name}: changing item {item} check requires --owner-note")
    effective_files = list(files) if files is not None else list(prev.get("files") or [])
    if cg is not None and cg.small_window_enabled(wd) and len(effective_files) > 3:
        raise ValueError(f"{name}: item {item} exceeds <=3 file limit in small-window mode")
    split_depth = int(prev.get("split_depth") or 0)
    if split_from:
        parent = existing.get(split_from, {})
        parent_depth = int(parent.get("split_depth") or 0)
        if cg is not None and parent_depth >= cg.MAX_SPLIT_DEPTH:
            status = "blocked: needs-orchestrator"
            head = "blocked"
            note = note or f"split depth cap reached on {split_from}"
        split_depth = parent_depth + 1
    failed_checks = int(prev.get("failed_checks") or 0)
    same_fail_hash_count = int(prev.get("same_fail_hash_count") or 0)
    last_fail_hash = str(prev.get("last_fail_hash") or "")
    effective_check = check_result if check_result is not None else prev.get("last_check")
    if check_result is not None:
        if int(check_result.get("returncode", 1)) == 0:
            failed_checks = 0
            same_fail_hash_count = 0
            last_fail_hash = ""
        else:
            failed_checks += 1
            fhash = str(check_result.get("fail_hash") or "")
            if fhash and fhash == last_fail_hash:
                same_fail_hash_count += 1
            else:
                same_fail_hash_count = 1
                last_fail_hash = fhash
    if head == "done":
        if not isinstance(effective_check, dict) or int(effective_check.get("returncode", 1)) != 0:
            raise ValueError(f"{name}: item {item} cannot be marked done without a passing Check")
        if effective_check.get("self_reported"):
            raise ValueError(f"{name}: item {item} cannot be marked done via --check-rc; pass --run-check")
        if cg is not None:
            current_fp = cg.working_tree_fingerprint(wd, effective_files)
            if effective_check.get("fingerprint") != current_fp:
                raise ValueError(
                    f"{name}: item {item} Check fingerprint is stale for current working tree; re-run Check"
                )
    effective_touched = list(touched) if touched is not None else list(prev.get("files_touched") or [])
    scope_violations: list[str] = []
    if cg is not None and effective_touched and effective_files:
        scope_violations = cg.check_scope_violations(effective_touched, effective_files)
    row: dict = {"t": round(now if now is not None else time.time()), "item": item, "status": status}
    if wd: row["workdir"] = str(wd)
    for k, v in (("group", group), ("note", note), ("goal", goal), ("check", check), ("owner_note", owner_note), ("parent_item", split_from)):
        if v: row[k] = v
    if files is not None: row["files"] = list(files)
    if touched is not None: row["files_touched"] = list(touched)
    if split_depth: row["split_depth"] = split_depth
    if check_result is not None: row["last_check"] = dict(check_result)
    if failed_checks or check_result is not None:
        row["failed_checks"] = failed_checks; row["same_fail_hash_count"] = same_fail_hash_count; row["last_fail_hash"] = last_fail_hash
    if scope_violations or touched is not None: row["scope_violations"] = scope_violations
    if (sid := _resolve_env_session_id(session_id)): row["session_id"] = sid
    item_hint = item if ("#" in item or _CANON_TICKET_RE.match(item.strip()) or _ISSUE_URL_RE.search(item)) else ""
    if (tk := resolve_ticket_key(explicit=ticket or item_hint, task=name, workdir=wd)) != UNTRACKED_TICKET: row["ticket_key"] = tk
    path = ledger(name); path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle: handle.write(json.dumps(row, separators=(",", ":")) + "\n")
    _sync_scratchpad(name); return row
def items(name: str) -> dict[str, dict]:
    """Latest row per delivery item, in first-recorded order."""
    latest: dict[str, dict] = {}
    for row in entries(name):
        if "item" in row:
            merged = {**latest.get(row["item"], {}), **row}
            latest[row["item"]] = merged
    return latest
DOING_CAP = 1
BRANCH_CAP = 1
OPEN_PR_CAP = 1
_DONE_STATUSES = frozenset({"merged", "done", "skipped"})
_DOING_STATUSES = frozenset({"in-progress", "doing"})
_OPEN_PR_STATUSES = frozenset({"pr", "review", "in-progress", "doing"})
def _status_head(row: dict) -> str:
    raw = str(row.get("status") or row.get("column") or "")
    return raw.split(":", 1)[0].strip().casefold()
def _ledger_rows(document: object) -> list:
    if isinstance(document, dict):
        rows = document.get("items")
        if rows is None:
            rows = document.get("cards")
        return list(rows or [])
    if isinstance(document, list):
        return document
    return []
def ledger_wip(document: object) -> dict:
    """Read a delivery-ledger JSON object or item list and report WIP counts.

    ``items`` is the count of doing rows, not the size of the whole ledger.
    """
    doing = 0
    branches: set[str] = set()
    prs: set[str] = set()
    for row in _ledger_rows(document):
        if not isinstance(row, dict):
            continue
        status = _status_head(row)
        if status in _DOING_STATUSES:
            doing += 1
        branch = str(row.get("branch") or "").strip()
        if branch and status not in _DONE_STATUSES:
            branches.add(branch)
        pr = str(row.get("pr") or "").strip()
        if pr and status in _OPEN_PR_STATUSES:
            prs.add(pr)
    return {"items": doing, "branches": len(branches), "openPrs": len(prs)}
def wip_gate(*, doing: int, branches: int, open_prs: int, waiver: str = "") -> dict:
    """Fail closed over the per-stream caps.

    ``waiver`` stays in the signature so older callers still run. No string
    lifts the cap, including a token that used to be printed on the
    always-loaded card.
    """
    ignored = waiver
    reasons: list[str] = []
    if doing > DOING_CAP:
        reasons.append("wip-doing-cap")
    if branches > BRANCH_CAP:
        reasons.append("wip-branch-cap")
    if open_prs > OPEN_PR_CAP:
        reasons.append("wip-open-pr-cap")
    return {"ok": not reasons, "reasons": reasons, "waiverAccepted": bool(ignored) and False}
def wip_from_ledger(document: object, *, waiver: str = "") -> dict:
    """Machine-checked WIP view plus the fail-closed gate."""
    counts = ledger_wip(document)
    return {**counts, **wip_gate(doing=counts["items"], branches=counts["branches"], open_prs=counts["openPrs"], waiver=waiver)}
def _seconds(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        return None
    return int(value)
def _span(end: int | None, start: int | None) -> int | str:
    if end is None or start is None or end < start:
        return "unmeasured"
    return end - start
def flow_times(item: object) -> dict:
    """Lead is finish minus create. Queue is start minus create. Blocked is recorded."""
    row = item if isinstance(item, dict) else {}
    created = _seconds(row.get("createdAt", row.get("created_at")))
    started = _seconds(row.get("startedAt", row.get("started_at")))
    finished = _seconds(row.get("finishedAt", row.get("finished_at")))
    blocked = _seconds(row.get("blockedTimeSeconds", row.get("blocked_seconds")))
    return {
        "leadTimeSeconds": _span(finished, created),
        "blockedTimeSeconds": blocked if blocked is not None else "unmeasured",
        "queueTimeSeconds": _span(started, created),
    }
def defect_ratchet(document: object) -> dict:
    """A repeated defect type blocks the next item until a preventive check id exists."""
    rows = _ledger_rows(document)
    counts: dict[str, int] = {}
    checks: dict[str, str] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        kind = str(row.get("defect_type") or row.get("defectType") or "").strip()
        if not kind:
            continue
        counts[kind] = counts.get(kind, 0) + 1
        check = row.get("preventive_check") or row.get("preventiveCheck")
        if str(check or "").strip():
            checks[kind] = str(check).strip()
    if isinstance(document, dict):
        extra = document.get("preventive_checks") or document.get("preventiveChecks") or {}
        if isinstance(extra, dict):
            for kind, check in extra.items():
                if str(check or "").strip():
                    checks[str(kind)] = str(check).strip()
    blocked = [kind for kind, count in sorted(counts.items()) if count >= 2 and kind not in checks]
    return {
        "ok": not blocked,
        "blocked": blocked,
        "reasons": [f"repeated-defect:{kind}" for kind in blocked],
    }
def items_table(name: str) -> str:
    rows = items(name)
    if not rows:
        return ""
    lines = ["| Item | Group | Status |", "|---|---|---|"]
    for item, row in rows.items():
        status = row["status"] + (f" ({row['note']})" if row.get("note") else "")
        lines.append(f"| {item} | {row.get('group', '')} | {status} |")
    return "\n".join(lines)
def session_start(rows: list[dict]) -> float | None:
    """Latest `--start` row, or the first row after a gap longer than the host cap (a dead session)."""
    rows = [row for row in rows if "t" in row]
    for index in range(len(rows) - 1, -1, -1):
        row = rows[index]
        gap = index > 0 and row["t"] - rows[index - 1]["t"] > HOST_CAP_MINUTES * 60
        if row.get("start") or gap:
            return float(row["t"])
    return float(rows[0]["t"]) if rows else None
def kind_budget_minutes(kind: str | None) -> float | None:
    """L80: return override minutes for a task kind, or None for default."""
    if not kind:
        return None
    return KIND_BUDGET_MINUTES.get(str(kind).strip().casefold())
def test_run_cmd_matches(cmd: str | None) -> bool:
    """True when *cmd* is an argv-shaped test-runner at the command position.

    Allows leading ``ENV=val`` and ``cd dir &&`` prefixes. Rejects ``echo`` /
    ``printf`` / ``true`` / comments that merely mention a runner name.
    """
    if not cmd:
        return False
    rest = TEST_RUN_LEAD_RE.sub("", str(cmd).strip()).lstrip()
    if not rest or TEST_RUN_REJECT_RE.match(rest):
        return False
    return TEST_RUN_CMD_RE.match(rest) is not None
def test_run_proof_ok(
    *, task_cmd: str | None = None, command: str | None = None, cmd: str | None = None,
    ledger_has_test_cmd: bool = False, test_run_proof: bool = False, suite_id: str | None = None,
) -> bool:
    """L80: 90-minute test-run budget requires a recorded test-runner command."""
    del ledger_has_test_cmd, test_run_proof, suite_id
    return bool(test_run_cmd_matches(task_cmd) or test_run_cmd_matches(command) or test_run_cmd_matches(cmd))
def evaluate_test_run_kind(obs: dict | None) -> dict:
    """Fail-closed policy for kind=test-run budget claims."""
    if not isinstance(obs, dict): return {"ok": False, "hits": ["missing-input"], "error": "obs required"}
    if str(obs.get("kind") or "").strip().casefold() not in KIND_BUDGET_MINUTES: return {"ok": True, "hits": [], "error": None}
    hits = ["test-run-kind-abuse"] if str(obs.get("task_class") or obs.get("class") or "").strip().casefold() in TEST_RUN_ABUSE_CLASSES else []
    if not test_run_proof_ok(task_cmd=obs.get("task_cmd") or obs.get("command") or obs.get("cmd"), ledger_has_test_cmd=bool(obs.get("ledger_has_test_cmd")), test_run_proof=bool(obs.get("test_run_proof")), suite_id=obs.get("suite_id")):
        hits.append("test-run-missing-proof")
    return {"ok": not hits, "hits": hits, "error": None if not hits else "L80 test-run budget gate failed"}
def resolve_budget_minutes(
    *, kind: str | None = None, minutes: float | None = None, explicit: bool = False,
    task_cmd: str | None = None, command: str | None = None, cmd: str | None = None,
    ledger_has_test_cmd: bool = False, test_run_proof: bool = False, suite_id: str | None = None,
    task_class: str | None = None,
) -> float:
    """Pick session budget: explicit minutes win; else kind override (with proof); else 35."""
    if explicit and minutes is not None: return float(minutes)
    override = kind_budget_minutes(kind)
    if override is not None:
        abuse = str(task_class or "").strip().casefold() in TEST_RUN_ABUSE_CLASSES
        proof = test_run_proof_ok(task_cmd=task_cmd, command=command, cmd=cmd, ledger_has_test_cmd=ledger_has_test_cmd, test_run_proof=test_run_proof, suite_id=suite_id)
        return float(DEFAULT_BUDGET_MINUTES) if (abuse or not proof) else float(override)
    return float(minutes) if minutes is not None else float(DEFAULT_BUDGET_MINUTES)
def ledger_kind(name: str) -> str | None:
    """Most recent ``kind`` recorded on the task ledger, if any."""
    for row in reversed(entries(name)):
        kind = row.get("kind")
        if kind:
            return str(kind)
    return None
MIN_VIABLE_TOKEN_BUDGET = 24_000
BLOCKER_KINDS = ("missing_file", "bad_credential", "silent_tool_failure", "flaky_env", "policy_block")
def over_budget(name: str, minutes: float, now: float | None = None) -> tuple[bool, float]:
    started = session_start(entries(name))
    return (False, 0.0) if started is None else ((elapsed := max(0.0, ((now if now is not None else time.time()) - started) / 60)) >= minutes, elapsed)
def pacing_snapshot(workdir: Path | str, *, task: str = "", budget_minutes: float | None = None, token_budget: int | None = None, active_doing_count: int = 0, now: float | None = None) -> dict:
    """Honest wall-clock pacing + low-token-budget panic suppression (#1019 Slice 2)."""
    b_min = float(budget_minutes if budget_minutes is not None else DEFAULT_BUDGET_MINUTES)
    started = session_start(entries(task)) if task else None
    elapsed_s = max(0.0, (now if now is not None else time.time()) - started) if started is not None else 0.0
    budget_s = max(0.0, b_min * 60.0)
    ratio = round(elapsed_s / budget_s, 3) if budget_s > 0 else None
    directive = "use_available_resources" if (ratio is None or ratio < 0.75) else ("converge_and_verify" if ratio < 0.95 else "checkpoint_handoff")
    out={"elapsed_seconds":round(elapsed_s,2),"budget_seconds":round(budget_s,2),"elapsed_ratio":ratio,"active_doing_count":int(active_doing_count),"pacing_directive":directive,"suppress_token_countdown":token_budget is None or int(token_budget)<MIN_VIABLE_TOKEN_BUDGET}
    try:
     if (tl:=_load_sibling("session_token_usage").read_fresh_host_telemetry(workdir,now=now)):
      out.update({k:tl[k] for k in ("full_window_pct","autocompact_used_pct") if tl.get(k) is not None})
      if (mc:=(tl.get("prompt_cache") or {}).get("last_miss_cause")):out["last_miss_cause"]=mc
    except Exception:pass
    return out
STOP_FAILURE_REASONS=("rate_limit","cloud_credential_error","server_error","max_output_tokens","billing_error","authentication_failed")
def route_stop_failure(wd,reason,*,detail="",session_id="",task_id="")->dict:
 r=str(reason or"unknown").lower();tag=r if r in STOP_FAILURE_REASONS else f"unknown:{r[:40]}"
 return{**record_environment_blocker(wd,kind="bad_credential"if r in{"cloud_credential_error","authentication_failed","billing_error"}else"flaky_env",tool_name=f"StopFailure:{tag}",detail=f"sid={session_id[:32]} {detail}",recoverable=r not in{"billing_error","authentication_failed"}),"stop_failure_reason":tag,"unpaid_debt_added":0}
def record_model_switch(wd,*,from_model,to_model,reason="",task_id="",now=None)->dict:
 row={"t":round(now or time.time(),3),"from_model":str(from_model)[:96],"to_model":str(to_model)[:96],"reason":str(reason)[:80],"task_id":str(task_id)[:64]}
 p=Path(wd)/".chaos-engine-state/model-switches.jsonl"
 if p.is_symlink()or p.parent.is_symlink():raise ValueError("symlink")
 pr=_load_sibling("atomic_io").read_regular_file(p,1048576).decode("utf-8","replace").splitlines()if p.is_file()else[]
 _load_sibling("session_token_usage")._w06(p,"\n".join([*pr[-199:],json.dumps(row)])+"\n");return row
def evaluate_ticket_budget(wd,*,spent,limit,hard_budget=False,budget_source="user",active_tier="plan",override=False,now=None)->dict:
 if any(not(type(v)in(int,float)and math.isfinite(v)and v>=0)for v in(spent,limit)):raise ValueError("bad budget")
 adm=str(budget_source or"").strip().casefold()=="admin";ra=1. if limit<=0 else float(spent)/float(limit)
 if ra<.75:return{"ratio":round(ra,4),"band":"ok"if ra<.5 else"warn_50","continue":True,"overridable":True,"recommended_tier":active_tier,"prompt_tax":""if ra<.5 else f"[ce-budget {ra*100:.0f}%]"}
 if ra<1.:
  rc="local"if ra>=.9 and active_tier in{"execute","routine","local"}else{"plan":"execute","review":"execute","execute":"routine"}.get(active_tier,"local")
  _load_sibling("session_token_usage")._w06(Path(wd)/".chaos-engine-state/recommended-tier.json",json.dumps({"schema":"ce-model-routing.v1","ratio":round(ra,4),"from_tier":active_tier,"recommended_tier":rc}))
  return{"ratio":round(ra,4),"band":"downshift_90"if ra>=.9 else"downshift_75","continue":True,"overridable":True,"recommended_tier":rc,"prompt_tax":f"[ce-budget {ra*100:.0f}% tier={rc}]"}
 blk=bool(limit<=0 or(hard_budget and(adm or not override)))
 return{"ratio":round(ra,4),"band":"cap_100","continue":not blk,"overridable":not adm and limit>0,"recommended_tier":"local","reason":"admin_budget_exhausted"if blk and adm else"ticket_budget_exhausted"if blk else"soft_budget_exceeded"}
def record_environment_blocker(workdir: Path | str, *, kind: str, tool_name: str, detail: str, recoverable: bool = True) -> dict:
 """Append redacted environment blocker record to .chaos-engine-state/env-blockers.jsonl (#1019 Slice 2)."""
 if kind not in BLOCKER_KINDS:raise ValueError(f"unsupported blocker kind: {kind!r} (expected one of {', '.join(BLOCKER_KINDS)})")
 rd=str(detail or"").strip()
 try:
  cr=_load_sibling("context_rot");ps=tuple(getattr(cr,"PRIVATE",()));sd=rd if ps else"[redaction-unavailable]"
  for pt in ps:sd=pt.sub("[REDACTED]",sd)
 except Exception:sd="[redaction-unavailable]"
 row={"t":round(time.time(),3),"kind":kind,"tool_name":str(tool_name or"").strip()[:80],"detail":sd[:500],"recoverable":bool(recoverable)}
 p=Path(workdir)/".chaos-engine-state/env-blockers.jsonl"
 if p.is_symlink()or p.parent.is_symlink():raise ValueError("symlink")
 pr=[ln for ln in(_load_sibling("atomic_io").read_regular_file(p,1048576).decode("utf-8","replace").splitlines()if p.is_file()else[])if ln.strip()]
 _load_sibling("session_token_usage")._w06(p,"\n".join([*pr[-199:],json.dumps(row,sort_keys=True)])+"\n");return row
def _handoff():
    """Load the handoff writer by path so a spec-loaded ledger still finds it."""
    name = "chaos_engine_handoff_receipt"
    if (module := sys.modules.get(name)) is not None: return module
    return _ce_load_module(name, Path(__file__).resolve().parent / "handoff_receipt.py", cache=True)
def _save_handoff(name: str) -> None:
    """Write the one handoff object from ledger fields. A newer file is left untouched."""
    module, merged = _handoff(), {}
    for row in entries(name):
        if "step" in row: merged.update(row)
    payload = module.from_step(task=name, head=str(merged.get("head") or "unknown"), branch=str(merged.get("branch") or ""), pr=str(merged.get("pr") or ""), next_step=str(merged.get("next") or "unknown"))
    try: module.write(tasks_root(), name, payload)
    except module.NewerReceiptError: print(f"{name}: newer handoff left untouched", file=sys.stderr)
def _handoff_brief(name: str) -> str:
    module = _handoff()
    receipt = module.read(tasks_root(), name)
    return module.resume_from_receipt(receipt).rstrip("\n") if receipt else ""
def collapse_planned_stops(rows: list[dict]) -> list[dict]:
    """One row per planned stop. The same reason with no later step is one stop."""
    out: list[dict] = []
    for row in rows:
        if (
            PLANNED_STOP in row
            and "step" not in row
            and out
            and PLANNED_STOP in out[-1]
            and "step" not in out[-1]
            and out[-1].get(PLANNED_STOP) == row.get(PLANNED_STOP)
        ):
            continue
        out.append(row)
    return out
def _rewrite_ledger(name: str, rows: list[dict]) -> None:
    path = ledger(name)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "".join(json.dumps(row, separators=(",", ":")) + "\n" for row in rows)
    path.write_text(text, encoding="utf-8")
def resume_rows(name: str) -> list[dict]:
    """Rows resume shows. Duplicate planned-stop rows collapse to one."""
    rows = entries(name)
    collapsed = collapse_planned_stops(rows)
    if collapsed != rows:
        _rewrite_ledger(name, collapsed)
    return collapsed
def _skipped_prereqs(rows: list[dict]) -> set[str]:
    """Prereq names already recorded as skipped. Resume must not re-add them."""
    found: set[str] = set()
    for row in rows:
        skipped = row.get("skipped")
        if skipped is True and row.get("step"):
            found.add(str(row["step"]).strip().casefold())
        elif isinstance(skipped, list):
            found.update(str(item).split(":", 1)[0].strip().casefold() for item in skipped)
        status = str(row.get("status") or "")
        if status.split(":", 1)[0].strip().casefold() != "skipped":
            continue
        if row.get("item"):
            found.add(str(row["item"]).strip().casefold())
        if row.get("step"):
            found.add(str(row["step"]).strip().casefold())
    return found
def _pdca_item_diagnostics(name: str) -> list[str]:
    """Emit split / scope / last-Check lines for PDCA items (#495 REQ-2/REQ-3)."""
    cg = _continuation_gate()
    diagnostics: list[str] = []
    for item_id, row in items(name).items():
        if row.get("scope_violations"):
            extras = ", ".join(str(p) for p in row["scope_violations"])
            diagnostics.append(f"blocked: scope on {item_id} ({extras})")
        failed = int(row.get("failed_checks") or 0)
        if failed >= 2 and _status_head(row) not in {"done", "dropped", "merged", "skipped"}:
            depth = int(row.get("split_depth") or 0)
            same_hash = int(row.get("same_fail_hash_count") or 0)
            if cg is not None:
                diagnostics.append(
                    cg.next_action_after_failures(
                        item_id,
                        failed_checks=failed,
                        split_depth=depth,
                        same_fail_hash_count=same_hash,
                    )
                )
            else:
                diagnostics.append(f"split {item_id}")
        lc = row.get("last_check")
        if isinstance(lc, dict) and lc.get("command"):
            rc = lc.get("returncode")
            tail = " | ".join(str(x) for x in (lc.get("tail") or [])[-2:])
            diagnostics.append(f"check {item_id}: rc={rc}" + (f" ({tail})" if tail else ""))
    return diagnostics
def brief(name: str) -> str | None:
    rows = resume_rows(name)
    receipt = _handoff_brief(name)
    if not rows:
        return receipt or None
    table = items_table(name)
    pdca_diag = _pdca_item_diagnostics(name)
    skipped_prereqs = _skipped_prereqs(rows)
    rows = [row for row in rows if "step" in row]
    if not rows:
        lines = [part for part in (table, *pdca_diag, receipt) if part]
        if not lines:
            return None
        joined = "\n".join(lines).splitlines()
        return "\n".join(joined[:25])
    merged: dict = {}
    for row in rows:
        merged.update({k: v for k, v in row.items() if k not in {"start"}})
    sessions = sum(1 for row in rows if row.get("start")) or 1
    when = time.strftime("%Y-%m-%d %H:%M", time.localtime(merged["t"]))
    parts = [f"{name}: last step {merged['step']!r} at {when}", f"session {sessions}"]
    parts += [f"{key} {merged[key]}" for key in ("branch", "pr", "head", "workdir") if key in merged]
    text = "; ".join(parts)
    if merged["step"] in TERMINAL_STEPS:
        text += f"\nstatus: {merged['step']}; nothing to resume"
        text += "\n" + table if table else ""
        if pdca_diag:
            text += "\n" + "\n".join(pdca_diag)
        out = text + ("\n" + receipt if receipt else "")
        return "\n".join(out.splitlines()[:25])
    # #8065: why the last session ended, and the environment to re-check first.
    cause = stop_cause(entries(name))
    if cause:
        text += "\n" + cause
    for prereq in merged.get("prereq") or []:
        key = prereq.split(":", 1)[0].strip().casefold()
        if key in skipped_prereqs:
            text += f"\nprereq skipped: {key} (recorded skip kept)"
            continue
        ok, message = check_prereq(prereq)
        text += f"\nprereq {'ok' if ok else 'FAIL'}: {message}"
    # #7293: exactly one exact next step, first, so a resumed session never rereads history.
    resume_at = merged.get("next") or MISSING_NEXT
    body = f"Resume at: {resume_at}\n{text}" + ("\n" + table if table else "")
    if pdca_diag:
        body += "\n" + "\n".join(pdca_diag)
    out = body + ("\n" + receipt if receipt else "")
    lines = out.splitlines()
    if len(lines) > 25:
        lines = lines[:25]
    return "\n".join(lines)
# --- #8065 crash-safe helpers -------------------------------------------------
def _under(path: str, root: str) -> bool:
    path, root = os.path.normpath(path), os.path.normpath(root)
    return path == root or path.startswith(root.rstrip(os.sep) + os.sep)
def _mount_fs_type(path: str, mounts_file: str = "/proc/mounts") -> str:
    """Filesystem type of the longest mount point containing *path* ('' when unknown)."""
    try:
        lines = Path(mounts_file).read_text(encoding="utf-8").splitlines()
    except OSError:
        return ""
    best, fs_type = "", ""
    for line in lines:
        parts = line.split()
        if len(parts) < 3:
            continue
        point = parts[1].replace("\\040", " ")
        if _under(path, point) and len(point) > len(best):
            best, fs_type = point, parts[2]
    return fs_type
def volatile_reason(path: str | os.PathLike, *, mounts_file: str = "/proc/mounts") -> tuple[str, bool]:
    """('', False) for a durable path; else (reason, refused). Refused = /tmp or /dev/shm."""
    resolved = os.path.realpath(os.path.expanduser(str(path)))
    for root in REFUSED_VOLATILE_ROOTS:
        if _under(resolved, root) or _under(os.path.normpath(os.path.abspath(str(path))), root):
            return f"{path} is under {root}, which a restart wipes", True
    tmpdir = os.environ.get("TMPDIR")
    if tmpdir and _under(resolved, os.path.realpath(tmpdir)):
        return f"{path} is under $TMPDIR ({tmpdir}), which may be wiped", False
    fs_type = _mount_fs_type(resolved, mounts_file)
    if fs_type in VOLATILE_FS_TYPES:
        return f"{path} is on {fs_type}, which a restart wipes", False
    return "", False
def git_head(workdir: str) -> str:
    """HEAD of *workdir* when it is a git checkout, else ''."""
    if not workdir or not Path(workdir).is_dir():
        return ""
    try:
        out = subprocess.run(  # nosec B603 B607 - fixed argv.
            ["git", "-C", workdir, "rev-parse", "HEAD"], capture_output=True, text=True, timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return out.stdout.strip() if out.returncode == 0 else ""
def git_pushed_head(workdir: str) -> str:
    """The upstream commit of *workdir*'s branch (what was pushed), else ''."""
    try:
        out = subprocess.run(  # nosec B603 B607 - fixed argv.
            ["git", "-C", workdir, "rev-parse", "@{u}"], capture_output=True, text=True, timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return out.stdout.strip() if out.returncode == 0 else ""
def check_prereq(spec: str) -> tuple[bool, str]:
    """Re-check one environment prerequisite: swap, disk:GiB (free in work root), mem:GiB."""
    name, _, value = spec.partition(":")
    name = name.strip().casefold()
    if name == "swap":
        try:
            lines = Path("/proc/swaps").read_text(encoding="utf-8").splitlines()[1:]
        except OSError:
            return True, "swap: cannot read /proc/swaps; check by hand"
        return (bool(lines), "swap: on" if lines else "swap: missing; re-add it before resuming")
    if name in {"disk", "mem"}:
        try:
            need = float(value)
        except ValueError:
            return False, f"{spec}: needs a GiB number, for example {name}:2"
        if name == "disk":
            import shutil
            free = shutil.disk_usage(os.environ.get("CHAOS_ENGINE_PREREQ_DISK_PATH") or ".").free / 2**30
        else:
            free = 0.0
            try:
                for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
                    if line.startswith("MemAvailable:"):
                        free = int(line.split()[1]) / 2**20
            except OSError:
                return True, f"{spec}: cannot read /proc/meminfo; check by hand"
        ok = free >= need
        return ok, f"{name}: {free:.1f} GiB free (need {need:g})" + ("" if ok else "; free some before resuming")
    return False, f"{spec}: unknown prerequisite (use swap, disk:GiB or mem:GiB)"
def boot_time() -> float | None:
    """Host boot time (epoch seconds); `CHAOS_ENGINE_BOOT_TIME` overrides for fixtures."""
    override = os.environ.get(BOOT_TIME_ENV)
    if override:
        try:
            return float(override)
        except ValueError:
            return None
    try:
        for line in Path("/proc/stat").read_text(encoding="utf-8").splitlines():
            if line.startswith("btime "):
                return float(line.split()[1])
    except OSError:
        return None
    return None
def stop_cause(rows: list[dict], now: float | None = None) -> str:
    """One line on why the last session ended, for the resume brief and the owner report."""
    timed = [row for row in rows if "t" in row]
    if not timed:
        return ""
    last = timed[-1]
    if last.get("step") in TERMINAL_STEPS:
        return ""
    stamp = time.strftime("%H:%M", time.localtime(last["t"]))
    step = next((row["step"] for row in reversed(timed) if "step" in row), "?")
    booted = boot_time()
    if booted is not None and booted > last["t"]:
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(booted))
        return f"cause: box restarted {when}; last checkpoint {stamp}; resume after step {step!r}"
    if last.get(PLANNED_STOP):
        return f"cause: planned stop ({last[PLANNED_STOP]}) after step {step!r} at {stamp}"
    current = now if now is not None else time.time()
    if current - last["t"] > HOST_CAP_MINUTES * 60:
        return f"cause: session ended without a planned stop (likely the host cap) after step {step!r} at {stamp}"
    return ""
def last_field(rows: list[dict], key: str):
    for row in reversed(rows):
        if row.get(key):
            return row[key]
    return None
def stale_days() -> float:
    try:
        return float(os.environ.get(STALE_DAYS_ENV) or DEFAULT_STALE_DAYS)
    except ValueError:
        return float(DEFAULT_STALE_DAYS)
def unfinished(project: str | os.PathLike | None = None, now: float | None = None) -> list[dict]:
    """Unfinished tasks, newest first. With *project*, only tasks whose work root is inside or contains it."""
    current = now if now is not None else time.time()
    out = []
    for name in open_tasks():
        rows = entries(name)
        timed = [row for row in rows if "t" in row]
        if not timed:
            continue
        workdir = last_field(rows, "workdir") or ""
        if project is not None:
            proj = os.path.realpath(str(project))
            wd = os.path.realpath(workdir) if workdir else ""
            if not wd or not (_under(wd, proj) or _under(proj, wd)):
                continue
        last_t = timed[-1]["t"]
        out.append({
            "task": name,
            "t": last_t,
            "stale": current - last_t > stale_days() * 86400,
            "next": last_field(rows, "next") or MISSING_NEXT,
            "workdir": workdir,
        })
    out.sort(key=lambda row: row["t"], reverse=True)
    return out
def checkpoint_from_delivery(project: str | os.PathLike, step: str) -> dict | None:
    """Record a push or pr step on the newest unfinished task for this work root.

    Hook hosts call this from PostToolUse so a crash after ``git push`` or ``gh pr``
    resumes from that step. No open task means nothing is invented.
    """
    if step not in {"push", "pr"}:
        return None
    rows = unfinished(project)
    if not rows:
        return None
    current = rows[0]
    nxt = current.get("next") or ""
    if not nxt or nxt == MISSING_NEXT:
        nxt = "open or update the pull request" if step == "push" else "wait for review or merge"
    return record(
        current["task"],
        step,
        workdir=current.get("workdir") or str(project),
        head=git_head(current.get("workdir") or str(project)),
        next_action=nxt,
    )
def unfinished_listing(project: str | os.PathLike | None = None, now: float | None = None) -> str:
    """The SessionStart / `tool.py entry` block: one line per unfinished task, newest first."""
    rows = unfinished(project, now)
    if not rows:
        return ""
    lines = ["Unfinished tasks (run `tool.py resume TASK` first; follow its `Resume at:`):"]
    for row in rows:
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(row["t"]))
        tag = " [stale]" if row["stale"] else ""
        lines.append(f"- {row['task']}{tag} ({when}): Resume at: {row['next']}")
    return "\n".join(lines) + "\n"
def unchecked_push(name: str, workdir: str = "") -> str:
    """'' when the work root's pushed HEAD matches a checkpoint; else a one-line finding."""
    rows = entries(name)
    workdir = workdir or last_field(rows, "workdir") or ""
    if not workdir:
        return f"{name}: no work root recorded; pass --workdir"
    pushed = git_pushed_head(workdir)
    if not pushed:
        return ""
    heads = [row.get("head") for row in rows if row.get("head")]
    if any(pushed.startswith(head) for head in heads if len(head) >= 7):
        return ""
    return (f"{name}: pushed {pushed[:12]} has no checkpoint; run "
            f"`tool.py checkpoint {name} STEP --head {pushed[:12]} --next \"...\"`")
SPEC_REFUSAL = (
    "{task}: no spec; write one before coding (problem, evidence/root cause, retrieved prior art, "
    "plan steps, riskiest assumption + the test that proves it, files touched, out of scope) and pass "
    "`--spec PATH` once, or save it as {default}"
)
def spec_dir() -> Path:
    override = os.environ.get("CHAOS_ENGINE_SPEC_DIR")
    return Path(override) if override else tasks_root() / "specs"
def find_spec(name: str, given: str = "") -> Path | None:
    """The task's spec: --spec, else the last recorded one, else spec-<task>.md in spec_dir()."""
    recorded = [row["spec"] for row in entries(name) if row.get("spec")] if ledger(name).is_file() else []
    for candidate in (given, *reversed(recorded), str(spec_dir() / f"spec-{name}.md")):
        if candidate and Path(candidate).is_file() and Path(candidate).stat().st_size > 0:
            return Path(candidate).resolve()
    return None
def has_items_for_workdir(project: str | os.PathLike) -> bool:
    """True when any open ledger for *project* already has decomposed items (#495 REQ-2)."""
    proj = os.path.realpath(str(project))
    root = tasks_root()
    if not root.is_dir():
        return False
    for path in sorted(root.glob("*.jsonl")):
        rows = entries(path.stem)
        stepped = [r for r in rows if "step" in r]
        if stepped and stepped[-1].get("step") in TERMINAL_STEPS:
            continue
        wd = last_field(rows, "workdir") or ""
        if not wd:
            continue
        wd_real = os.path.realpath(str(wd))
        if (_under(wd_real, proj) or _under(proj, wd_real)) and items(path.stem):
            return True
    return False
def open_tasks() -> list[str]:
    root = tasks_root()
    if not root.is_dir():
        return []
    names = []
    for path in sorted(root.glob("*.jsonl")):
        all_rows = entries(path.stem)
        if not all_rows:
            continue
        rows = [row for row in all_rows if "step" in row]
        if rows and rows[-1].get("step") in TERMINAL_STEPS:
            continue
        if rows or items(path.stem):
            names.append(path.stem)
    return names
def classify_surefire(log: str, exit_code: int, *, lost_device: bool = False) -> str:
    """One line: CLASSIFIED plus Surefire counts, or FAILED.

    Exit 0, device present, and every non-pass a classified skip (or no non-pass).
    A skip is classified only by a whole-token id on a skip message. Fewer ids
    than skips, a missing summary, failures, errors, a non-zero exit, or a lost
    device is FAILED.
    """
    text = log or ""
    found = list(_SUREFIRE_SUMMARY_RE.finditer(text))
    if not found:
        return "FAILED no Surefire summary"
    summary = found[-1]
    failures, errors, skipped = (int(summary.group(i)) for i in (2, 3, 4))
    counts = summary.group(0)
    body = _SUREFIRE_SUMMARY_RE.sub(" ", text)
    skip_text = "\n".join(line for line in body.splitlines() if _SKIP_LINE_RE.search(line))
    ids = len(_SKIP_ID_RE.findall(skip_text))
    if lost_device or exit_code != 0 or failures > 0 or errors > 0 or ids < skipped:
        return f"FAILED {counts}"
    return f"CLASSIFIED {counts}"
def _all_item_files(name: str) -> list[str]:
    seen: list[str] = []
    for row in items(name).values():
        for path in (*list(row.get("files") or []), *list(row.get("files_touched") or [])):
            if path not in seen:
                seen.append(path)
    return seen
def _has_dirty_diff(workdir: Path) -> bool:
    if not workdir.is_dir():
        return False
    try:
        res = subprocess.run(  # nosec B603 B607 - fixed git argv
            ["git", "-C", str(workdir), "status", "--porcelain"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return res.returncode == 0 and bool(res.stdout.strip())
def check_ledger_command(name: str, workdir: str = "") -> int:
    """Hookless decompose-first & item status check (`tool.py check TASK`; #495 REQ-2 AC2)."""
    wd = _resolve_workdir(name, workdir)
    item_rows = items(name)
    if _has_dirty_diff(wd) and not item_rows:
        print(
            f"{name}: work root {wd} has a diff with no items; "
            f'run `tool.py checkpoint {name} --item I1 --files <paths> --goal "..." --check "..."`',
            file=sys.stderr,
        )
        return 2
    if not ledger(name).is_file() and not item_rows:
        print(f"{name}: no ledger", file=sys.stderr)
        return 6
    print(brief(name) or f"{name}: ok")
    return 0
def checkpoint_step(ns: argparse.Namespace) -> int:
    """Record a step; an in-flight (non-done) step needs a spec on disk first (exit 4)."""
    spec = find_spec(ns.task, ns.spec) if ns.step != DONE else None
    if ns.step != DONE and spec is None:
        print(SPEC_REFUSAL.format(task=ns.task, default=spec_dir() / f"spec-{ns.task}.md"), file=sys.stderr)
        return 4
    kind = getattr(ns, "kind", "") or ""
    if ns.step != DONE and str(kind).strip().casefold() == "test-run":
        missing = [
            label
            for label in _TEST_RUN_NEXT_LABELS
            if re.search(re.escape(label) + r"\s*\S", ns.next_action or "") is None
        ]
        if missing:
            for label in missing:
                print(f"{ns.task}: test-run --next missing {label}", file=sys.stderr)
            return 2
    workdir = getattr(ns, "workdir", "") or ""
    if workdir:
        reason, refused = volatile_reason(workdir)
        if refused and not getattr(ns, "allow_volatile", False):
            print(f"{ns.task}: refused: {reason}. Keep work under a durable root "
                  "(for example /workspace/<task>/) or pass --allow-volatile.", file=sys.stderr)
            return EXIT_VOLATILE
        if reason:
            print(f"{ns.task}: WARNING: {reason}. Move work to a durable root.", file=sys.stderr)
        workdir = os.path.abspath(os.path.expanduser(workdir))
    cg = _continuation_gate()
    wd_path = _resolve_workdir(ns.task, workdir)
    # REQ-2 AC3: in REQ-1 small-window mode, a non-done step without --next is refused (not merely warned).
    if ns.step != DONE and not (ns.next_action or "").strip():
        if cg is not None and cg.small_window_enabled(wd_path):
            print(f'{ns.task}: small-window mode requires --next "<exact next step>"', file=sys.stderr)
            return 2
    full_check_result: dict | None = None
    # REQ-3 AC3: when items exist, task completion requires every item done/dropped and full-scope Check at final fingerprint.
    if ns.step == DONE:
        item_rows = items(ns.task)
        if item_rows:
            open_ids = [
                iid for iid, row in item_rows.items()
                if _status_head(row) not in {"done", "dropped", "merged", "skipped"}
            ]
            if open_ids:
                print(
                    f"{ns.task}: cannot finish while items remain open: {', '.join(open_ids)}",
                    file=sys.stderr,
                )
                return 2
            all_files = _all_item_files(ns.task)
            check_cmd = getattr(ns, "check_cmd", "") or ""
            if getattr(ns, "run_check", False) and check_cmd and cg is not None:
                full_check_result = cg.run_check_command(wd_path, check_cmd, all_files)
            else:
                full_check_result = last_field(entries(ns.task), "full_check")
            if not isinstance(full_check_result, dict) or int(full_check_result.get("returncode", 1)) != 0:
                print(
                    f"{ns.task}: full-scope Check must pass before marking task done (--check CMD --run-check)",
                    file=sys.stderr,
                )
                return 2
            if cg is not None:
                fp_now = cg.working_tree_fingerprint(wd_path, all_files)
                if full_check_result.get("fingerprint") != fp_now:
                    print(
                        f"{ns.task}: full-scope Check fingerprint is stale for current working tree",
                        file=sys.stderr,
                    )
                    return 2
    explicit = False
    minutes_arg = float(ns.minutes)
    if ns.budget is not None and ns.budget > 0:
        explicit = True
        minutes_arg = float(ns.budget)
    elif abs(minutes_arg - float(DEFAULT_BUDGET_MINUTES)) > 1e-9:
        explicit = True
    minutes = resolve_budget_minutes(
        kind=kind or ledger_kind(ns.task),
        minutes=minutes_arg,
        explicit=explicit,
    )
    started_ts = session_start(entries(ns.task))
    step_budget = None
    if started_ts is not None:
        from runtime.run_discipline import budget_report
        step_budget = budget_report(started_ts, float(minutes) * 60.0)
    head = getattr(ns, "head", "") or git_head(workdir or last_field(entries(ns.task), "workdir") or "")
    record(ns.task, ns.step, branch=ns.branch, pr=ns.pr, next_action=ns.next_action, start=ns.start, spec=str(spec) if ns.spec and spec else "", kind=kind, workdir=workdir, head=head if ns.step != DONE else "", prereqs=getattr(ns, "prereq", None) or None, triage=getattr(ns, "triage", "") or "", full_check=full_check_result, session_id=getattr(ns, "session_id", "") or "", ticket=getattr(ns, "ticket", "") or "", budget=step_budget)
    _save_handoff(ns.task)
    _sync_plan_checkpoint(task=ns.task, step=ns.step, next_action=ns.next_action, workdir=str(wd_path), session_id=getattr(ns, "session_id", "") or "")
    if ns.step != DONE and not ns.next_action:
        print(
            f"{ns.task}: no --next; 'Resume at' keeps the last one. "
            'Pass --next "<exact next step>"',
            file=sys.stderr,
        )
    if ns.step == DONE:
        return 0
    code = session_gate(ns.task, minutes)
    if code == 3:
        planned_stop(ns.task, "budget")
    return code
def planned_stop(name: str, reason: str, now: float | None = None) -> dict:
    """#8065 R4: mark a planned stop at a step boundary; start no new step after this.

    The same reason with no newer step is one row. A second budget check does not append.
    """
    rows = entries(name)
    step_rows = [row for row in rows if "step" in row]
    step = step_rows[-1]["step"] if step_rows else "?"
    nxt = last_field(rows, "next") or MISSING_NEXT
    for row in reversed(rows):
        if "step" in row:
            break
        if row.get(PLANNED_STOP) == reason:
            return row
    row = {"t": round(now if now is not None else time.time()), PLANNED_STOP: reason}
    path = ledger(name)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, separators=(",", ":")) + "\n")
    print(f"{name}: planned stop ({reason}) at step {step!r}; next {nxt}. Start no new step.", file=sys.stderr)
    return row
def write_owner_finish_goal(
    project: Path | None = None,
    *,
    active: bool = True,
    source: str = "/goal",
) -> Path:
    """Persist ``.chaos-engine-state/owner-finish-goal.json`` for #7424.

    Called when the owner starts a ``/goal`` finish-delivery session so the
    35-minute checkpoint stop becomes a warning instead of exit 3.
    """
    root = Path(project) if project is not None else Path.cwd()
    path = root / ".chaos-engine-state" / OWNER_FINISH_STATE
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"active": bool(active), "source": str(source or "/goal")}
    path.write_text(json.dumps(payload, sort_keys=True) + "\n", encoding="utf-8")
    return path
def owner_finish_goal_active(project: Path | None = None) -> bool:
    """True when the owner explicitly asked to finish a named delivery (#7424).

    Marker: env ``CHAOS_ENGINE_OWNER_FINISH_GOAL`` in {1,true,yes}, or
    ``.chaos-engine-state/owner-finish-goal.json`` with ``{"active": true}``.
    Ordinary unattended sessions without that marker still stop at the budget.
    """
    raw = str(__import__("os").environ.get(OWNER_FINISH_ENV, "")).strip().casefold()
    if raw in {"1", "true", "yes", "on"}:
        return True
    root = Path(project) if project is not None else Path.cwd()
    path = root / ".chaos-engine-state" / OWNER_FINISH_STATE
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return False
    return isinstance(payload, dict) and payload.get("active") is True
def _load_sibling(stem: str):
    """Load a runtime sibling by path so a spec-loaded ledger still finds it."""
    import importlib.util
    name = f"chaos_engine_{stem}"
    module = sys.modules.get(name)
    if module is not None:
        return module
    path = Path(__file__).resolve().parent / f"{stem}.py"
    module = _ce_load_module(name, path, cache=True)
    return module
def next_implementation_step(instructions, criteria=None, nudge=""):
    """Delegate the next implementation step. Does not read owner-finish-goal.json.

    session_gate does not call this. That path only relaxes the checkpoint budget
    and does not choose an implementation step.
    """
    return _load_sibling("owner_stop").next_step(instructions, criteria, nudge=nudge)
def evidence_pass(checkout, commit=""):
    """Delegate a pass check. A dirty checkout is not evidence about the commit."""
    return _load_sibling("clean_evidence").accept_pass(checkout, commit=commit)
def _sync_plan_checkpoint(**kwargs) -> None:
    try:
        _load_sibling("plan_autoseed").sync_checkpoint_plan(**kwargs)
    except Exception:
        pass
def session_gate(name: str, minutes: float, now: float | None = None) -> int:
    """Hard stop after the step is recorded: exit 3 past the budget, warn in its last minutes.

    #7424: an explicit owner finish-delivery goal keeps exit 0 past the budget
    (warning only). Sessions without that goal still get exit 3.
    """
    spent, elapsed = over_budget(name, minutes, now)
    if spent:
        if owner_finish_goal_active():
            print(
                f"{name}: {elapsed:.0f}/{minutes:.0f} min; {OWNER_FINISH_CONTINUE}",
                file=sys.stderr,
            )
            return 0
        print(f"{name}: {elapsed:.0f}/{minutes:.0f} min; {STOP_NOW}", file=sys.stderr)
        return 3
    if elapsed >= minutes - BUDGET_WARN_MINUTES:
        print(f"{name}: {elapsed:.0f}/{minutes:.0f} min; finish this step, then stop", file=sys.stderr)
    return 0
def main(argv: list[str] | None = None, command: str = "checkpoint") -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    try:
        if command == "ledger":
            lp = argparse.ArgumentParser(prog="tool.py ledger")
            lp.add_argument("action", nargs="?", default="pacing", choices=("pacing", "blocker")); lp.add_argument("--task", default=""); lp.add_argument("--workdir", default=".")
            lp.add_argument("--pacing-json", action="store_true"); lp.add_argument("--budget-minutes", type=float, default=None); lp.add_argument("--token-budget", type=int, default=None)
            lp.add_argument("--kind", default=""); lp.add_argument("--tool", default=""); lp.add_argument("--detail", default=""); lp.add_argument("--unrecoverable", action="store_true")
            lns = lp.parse_args(args)
            res = record_environment_blocker(lns.workdir, kind=lns.kind, tool_name=lns.tool, detail=lns.detail, recoverable=not lns.unrecoverable) if lns.action == "blocker" else pacing_snapshot(lns.workdir, task=lns.task, budget_minutes=lns.budget_minutes, token_budget=lns.token_budget)
            print(json.dumps(res, sort_keys=True)); return 0
        if command == "check":
            cp = argparse.ArgumentParser(prog="tool.py check")
            cp.add_argument("task")
            cp.add_argument("--workdir", default="")
            cns = cp.parse_args(args)
            return check_ledger_command(cns.task, cns.workdir)
        if command == "resume":
            # --help on resume: print usage, exit 0.
            if "-h" in args or "--help" in args:
                print(
                    "usage: tool.py resume [TASK]\n"
                    '       tool.py retrieve --store graphify|mempalace "<query>"'
                )
                return 0
            # Reject flags, --conversation, and UUIDs with a clear hint.
            _UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
            for token in args:
                if token.startswith("-") or _UUID_RE.match(token):
                    hint = (
                        "resume is not a conversation store; use:\n"
                        "  tool.py resume [TASK]\n"
                        '  tool.py retrieve --store graphify|mempalace "<query>"'
                    )
                    for stream in (sys.stdout, sys.stderr):
                        print(hint, file=stream)
                    return 2
            # Reject extra positional arguments.
            if len(args) > 1:
                print(
                    "usage: tool.py resume [TASK]\n"
                    "resume accepts at most one positional TASK argument",
                    file=sys.stderr,
                )
                return 2
            if not args:
                names = open_tasks()
                print("\n".join(brief(n) or n for n in names) if names else "no open tasks")
                return 0
            text = brief(args[0])
            if text is None:
                print(f"{args[0]}: no ledger", file=sys.stderr)
                return 6
            try:
                import importlib
                pm = sys.modules.get("plan_model") or sys.modules.get("runtime.plan_model")
                if pm is None:
                    try:
                        pm = importlib.import_module("plan_model")
                    except ImportError:
                        pm = _load_sibling("plan_model")
                local_plan = Path.cwd() / ".chaos-engine-state" / "tasks" / f"{args[0]}.plan.json"
                if pm.plan_path(args[0]).is_file() or local_plan.is_file():
                    pm.bind_active_task(args[0], root=Path.cwd())
            except Exception:
                pass
            print(text)
            return 0
        # Check for --conversation before argparse to give a clear hint.
        if any(
            tok == "--conversation" or tok.startswith("--conversation=") or tok == "-conversation"
            for tok in args
        ):
            hint = (
                "checkpoint is not a conversation store; use:\n"
                "  tool.py checkpoint <TASK> [--verify]\n"
                '  tool.py retrieve --store graphify|mempalace "<query>"'
            )
            for stream in (sys.stdout, sys.stderr):
                print(hint, file=stream)
            return 2
        # Custom parser that gives a clear TASK-required hint instead of raw argparse usage.
        class _CheckpointParser(argparse.ArgumentParser):
            def error(self, message):  # noqa: D102
                self.print_usage(sys.stderr)
                if "required" in message and "task" in message:
                    hint = (
                        "checkpoint: TASK is required; try\n"
                        "  tool.py checkpoint <TASK> --verify\n"
                        '  tool.py checkpoint <TASK> <STEP> --next "..."'
                    )
                else:
                    hint = (
                        f"checkpoint: {message}; legal forms:\n"
                        "  tool.py checkpoint <TASK> --verify\n"
                        '  tool.py checkpoint <TASK> <STEP> --next "..."'
                    )
                for stream in (sys.stdout, sys.stderr):
                    print(hint, file=stream)
                raise SystemExit(2)
        parser = _CheckpointParser(prog="tool.py checkpoint")
        parser.add_argument("task"); parser.add_argument("step", nargs="?")
        parser.add_argument("--branch", default=""); parser.add_argument("--pr", default="")
        parser.add_argument("--next", dest="next_action", default="")
        parser.add_argument("--start", action="store_true", help="mark a new session start")
        parser.add_argument("--spec", default="", help="the task's spec file; required before a non-done step")
        parser.add_argument("--budget", nargs="?", const=0.0, default=None, type=float, metavar="MINUTES", help="exit 3 once the session budget (MINUTES, default --minutes) is spent")
        parser.add_argument("--minutes", type=float, default=DEFAULT_BUDGET_MINUTES)
        parser.add_argument("--kind", default="", help="task kind (L80: test-run → 90 min budget)")
        parser.add_argument("--item", help="delivery-ledger item (issue/PR/task id)")
        parser.add_argument("--group", default="", help="target PR group for --item")
        parser.add_argument("--status", default="", help="todo|in-progress|pr #N|merged|blocked: why")
        parser.add_argument("--note", default=""); parser.add_argument("--workdir", default="", help="durable work root (#8065)")
        parser.add_argument("--allow-volatile", action="store_true", help="accept a volatile --workdir")
        parser.add_argument("--head", default="", help="head SHA (default: the work root's git HEAD)")
        parser.add_argument("--prereq", action="append", default=[], help="swap, disk:GiB, mem:GiB (repeatable)")
        parser.add_argument("--verify", action="store_true", help="exit 7 when pushed HEAD lacks checkpoint (#8065 R2)")
        parser.add_argument("--files", action="append", default=[], help="item file paths (#495 REQ-2)")
        parser.add_argument("--goal", default="", help="one-line item goal (#495 REQ-2)")
        parser.add_argument("--check", dest="check_cmd", default="", help="Check command for item/task (#495 REQ-2/3)")
        parser.add_argument("--run-check", action="store_true", help="run Check command via harness (#495 REQ-3)")
        parser.add_argument("--check-rc", type=int, default=None, help="explicit check return code (for fixtures)")
        parser.add_argument("--check-tail", default="", help="explicit check tail lines (for fixtures)")
        parser.add_argument("--touched", action="append", default=[], help="files touched during item step (#495 REQ-3)")
        parser.add_argument("--owner-note", default="", help="required when rewording/dropping an item (#495 REQ-2)")
        parser.add_argument("--split", dest="split_from", default="", help="parent item id when splitting (#495 REQ-2)")
        parser.add_argument("--triage", default="", help="triage mode e.g. multi-file (#495 REQ-2)")
        parser.add_argument("--session-id", default="", help="optional session scope (#495 REQ-5)")
        parser.add_argument("--ticket", default="", help="canonical ticket key (#1085)")
        parser.add_argument("--defect", default="", help="record a defect fix attempt (#1123)")
        parser.add_argument("--dismiss", action="store_true", help="retire a stale checkpoint (#864)")
        parser.add_argument("--archive", action="store_true", help="archive a stale checkpoint (#864)")
        ns = parser.parse_args(args)
        if ns.defect:
            from runtime.run_discipline import record_attempt
            report = record_attempt(Path(ns.workdir or "."), ns.defect)
            print(report["message"] or f"{ns.defect}: attempt {report['attempts']}")
            return 0
        if ns.dismiss or ns.archive:
            state_step = "archived" if ns.archive else "dismissed"
            record(ns.task, state_step, next_action=ns.next_action or state_step, workdir=ns.workdir, session_id=ns.session_id)
            print(f"{ns.task}: {state_step}")
            return 0
        if ns.verify:
            finding = unchecked_push(ns.task, ns.workdir)
            if finding:
                print(finding, file=sys.stderr)
                return EXIT_UNCHECKPOINTED
            print(f"{ns.task}: pushed HEAD has a checkpoint")
            return 0
        if ns.item:
            parsed_files = [p.strip() for raw_f in ns.files for p in raw_f.split(",") if p.strip()]
            parsed_touched = [p.strip() for raw_t in ns.touched for p in raw_t.split(",") if p.strip()]
            prev_item = items(ns.task).get(ns.item, {})
            eff_files = parsed_files or list(prev_item.get("files") or [])
            eff_cmd = ns.check_cmd or str(prev_item.get("check") or "")
            wd = _resolve_workdir(ns.task, ns.workdir)
            cg = _continuation_gate()
            check_res: dict | None = None
            if ns.run_check:
                if not eff_cmd:
                    raise ValueError(f"{ns.task}: --run-check requires --check CMD on {ns.item}")
                if cg is None:
                    raise ValueError("continuation_gate unavailable")
                check_res = cg.run_check_command(wd, eff_cmd, eff_files)
            elif ns.check_rc is not None:
                fp = cg.working_tree_fingerprint(wd, eff_files) if cg is not None else ""
                tail = [ln for ln in ns.check_tail.splitlines() if ln.strip()][-5:]
                fhash = hashlib.sha256("\n".join(tail).encode("utf-8")).hexdigest()[:12] if ns.check_rc != 0 else ""
                check_res = {
                    "command": eff_cmd,
                    "returncode": ns.check_rc,
                    "tail": tail,
                    "fingerprint": fp,
                    "fail_hash": fhash,
                    "self_reported": True,
                }
            eff_status = ns.status or str(prev_item.get("status") or "todo")
            record_item(ns.task, ns.item, group=ns.group, status=eff_status, note=ns.note, files=parsed_files if parsed_files else None, goal=ns.goal, check=ns.check_cmd, touched=parsed_touched if parsed_touched else None, owner_note=ns.owner_note, split_from=ns.split_from, check_result=check_res, workdir=ns.workdir, session_id=ns.session_id, ticket=ns.ticket)
            _sync_plan_checkpoint(task=ns.task, item_id=ns.item, status=eff_status, goal=ns.goal, workdir=str(wd), session_id=ns.session_id)
            print(items_table(ns.task))
            return 0
        if ns.budget is not None:
            if ns.budget > 0:
                ns.minutes = ns.budget
                explicit = True
            else:
                explicit = False
            kind = getattr(ns, "kind", "") or ledger_kind(ns.task)
            ns.minutes = resolve_budget_minutes(
                kind=kind, minutes=float(ns.minutes), explicit=explicit and ns.budget > 0,
            )
            spent, elapsed = over_budget(ns.task, ns.minutes)
            if spent and owner_finish_goal_active():
                print(
                    f"{ns.task}: {elapsed:.0f}/{ns.minutes:.0f} min; {OWNER_FINISH_CONTINUE}"
                )
                return 0
            verdict = STOP_NOW if spent else "ok"
            print(f"{ns.task}: {elapsed:.0f}/{ns.minutes:.0f} min; {verdict}")
            from runtime.run_discipline import budget_report
            print(budget_report(time.time() - elapsed * 60.0, float(ns.minutes) * 60.0))
            if spent:
                planned_stop(ns.task, "budget")
                _save_handoff(ns.task)
            return 3 if spent else 0
        if not ns.step:
            parser.error("STEP is required unless --budget is given")
        return checkpoint_step(ns)
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 2
if __name__ == "__main__":
    sys.exit(main())
