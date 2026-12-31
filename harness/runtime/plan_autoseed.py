#!/usr/bin/env python3
"""Session plan autoseed + delegation/milestone/checkpoint merge. Stdlib only."""
from __future__ import annotations
import os
import re
import sys
import time
from pathlib import Path
_DIR = str(Path(__file__).resolve().parent)
if _DIR not in sys.path:
 sys.path.insert(0, _DIR)
import atomic_io  # noqa: E402
import plan_model  # noqa: E402
import task_ledger  # noqa: E402
DELEGATION_PREFIX = "dlg-"
DELEGATION_STATUSES = frozenset({"pending", "in_progress", "done", "failed", "skipped", "blocked"})
TERMINAL = frozenset({"done", "failed", "skipped", "blocked"})
AUTOSEED_INTENT = "autoseeded"
def _now(now: float | None) -> float:
 return time.time() if now is None else now
def _task(task: str) -> str:
 if not task_ledger.NAME_RE.match(task):
  raise plan_model.PlanError([f"invalid task name: {task!r}"])
 return task
def _is_delegation(step: dict) -> bool:
 sid = str(step.get("id") or "")
 return sid.startswith(DELEGATION_PREFIX) or bool(step.get("delegation"))
def is_autoseeded_step(step: object) -> bool:
 if not isinstance(step, dict) or _is_delegation(step):
  return False
 return str(step.get("intent") or "") == AUTOSEED_INTENT or str(step.get("title") or "") == "Session started"
def _find_step(plan: dict, step_id: str) -> dict | None:
 for step in plan.get("steps") or []:
  if isinstance(step, dict) and step.get("id") == step_id:
   return step
 return None
def _ensure_step(plan: dict, step_id: str, title: str) -> dict:
 step = _find_step(plan, step_id)
 if step is not None:
  if title and not str(step.get("title") or "").strip():
   step["title"] = plan_model.collapse(title)
  return step
 step = plan_model.blank_step(step_id, title or step_id, "pending")
 plan.setdefault("steps", []).append(step)
 return step
def _save_atomic(plan: dict, *, root: Path | None = None) -> dict:
 canonical = plan_model.normalize(plan)
 path = plan_model.plan_path(canonical["task"])
 if not path.is_file() and root is not None and not os.environ.get("CHAOS_ENGINE_TASKS_DIR", "").strip():
  local_candidate = plan_model._state_dir_for(Path(root)) / "tasks" / f"{canonical['task']}.plan.json"
  if local_candidate.is_file():
   path = local_candidate
 path.parent.mkdir(parents=True, exist_ok=True)
 atomic_io.atomic_write_json(path, canonical, indent=2, sort_keys=True)
 plan_model._sticky_mod().write_plan_owner(path.parent, canonical["task"], root=plan_model._resolve_projection_base(root))
 plan_model.write_active_checklist_projection(canonical, root=root)
 return canonical
def _bind_if_needed(
    task: str,
    *,
    root: Path | None = None,
    session_id: str = "",
    terminal_key: str = "",
    force: bool = False,
    now: float | None = None,
) -> None:
 root_sid = plan_model.unwrap_session_id(session_id)
 try:
  if not force:
   active = plan_model.read_active_session(root=root, session_id=root_sid, terminal_key=terminal_key)
   if active is not None and str(active.get("task") or "").strip() == task:
    return
  plan_model.bind_active_task(
      task,
      session_id=root_sid,
      terminal_key=terminal_key,
      root=root,
      now=now,
  )
 except (OSError, plan_model.PlanError):
  pass
def ensure_session_plan(
    task: str,
    *,
    goal: str = "Active session checklist",
    steps: list[dict] | None = None,
    session_id: str = "",
    terminal_key: str = "",
    root: Path | None = None,
    now: float | None = None,
) -> dict:
 """Create plan if missing. Return normalized plan. Atomic."""
 name = _task(task)
 root_sid = plan_model.unwrap_session_id(session_id)
 existing = plan_model.load(name)
 if existing is None and root is not None and not os.environ.get("CHAOS_ENGINE_TASKS_DIR", "").strip():
  existing = plan_model._load_from_dir(name, plan_model._state_dir_for(Path(root)) / "tasks")
 if existing is not None:
  _bind_if_needed(name, root=root, session_id=root_sid, terminal_key=terminal_key, now=now)
  return existing
 moment = _now(now)
 if steps is not None:
  seed = list(steps)
 else:
  s1 = plan_model.blank_step("s1", "Session started", "in_progress")
  s1["intent"] = AUTOSEED_INTENT
  seed = [s1]
 plan = plan_model.fresh_plan(name, seed, goal=goal, now=moment)
 saved = _save_atomic(plan, root=root)
 plan_model.seed_ledger(saved, now=moment)
 _bind_if_needed(name, root=root, session_id=root_sid, terminal_key=terminal_key, force=True, now=moment)
 return saved
def _summarize_prompt(prompt: str) -> str:
 for raw_line in str(prompt or "").splitlines():
  line = raw_line.strip()
  if not line:
   continue
  line = re.sub(r"^/[A-Za-z0-9_.-]+\s*", "", line).strip() or line
  flat = " ".join(line.split())
  if not flat:
   continue
  if len(flat) <= 80:
   return flat
  cut = flat[:80].rsplit(" ", 1)[0].rstrip(" ,;:-")
  return cut if len(cut) > 40 else flat[:80]
 return ""
def _session_or_watcher_active(root: Path, root_sid: str, *, terminal_key: str = "") -> bool:
 if root_sid and plan_model.session_record_path(root_sid, root=root).is_file():
  return True
 tkey = str(terminal_key or "").strip() or plan_model.current_terminal_key(root)
 if tkey and plan_model.terminal_record_path(tkey, root=root).is_file():
  return True
 state = plan_model._state_dir_for(root)
 if root_sid:
  safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", root_sid)[:80] or "session"
  if (state / "sessions" / f"{safe}.plan-cleared").is_file():
   return True
 if (state / "plan-pane.json").is_file() or (state / "plan-watch.json").is_file():
  return True
 panes_dir = state / "plan-panes"
 try:
  if panes_dir.is_dir() and any(panes_dir.glob("*.json")):
   return True
  if state.is_dir() and any(
      entry.name.startswith(("plan-watch-", "plan-pane-")) and entry.name.endswith(".json")
      for entry in os.scandir(state)
  ):
   return True
 except OSError:
  pass
 return False
def _maybe_launch_watch_pane_for_plan(root: Path, *, session_id: str = "") -> None:
 """Idempotently ensure a live plan watch pane exists for the current terminal."""
 try:
  import plan_pane
  plan_pane.maybe_launch_watch_pane(root, session_id=session_id)
 except Exception:
  return
def seed_prompt_plan(
    project: Path | None,
    *,
    session_id: str,
    prompt: str,
    terminal_key: str = "",
    force: bool = False,
    now: float | None = None,
) -> dict | None:
 """Seed or refresh a live session checklist on UserPromptSubmit when a session or ce-plan watcher is active."""
 raw_sid = str(session_id or "").strip()
 if "__agent__" in raw_sid:
  return None
 root_sid = plan_model.unwrap_session_id(raw_sid)
 summary = _summarize_prompt(prompt)
 if not summary:
  return None
 root = plan_model._resolve_projection_base(project)
 if not plan_model._sticky_checklist_enabled(root):
  return None
 tkey = str(terminal_key or "").strip() or plan_model.current_terminal_key(root)
 if not force and not _session_or_watcher_active(root, root_sid, terminal_key=tkey) and not root_sid:
  return None
 task = resolve_active_plan(root, session_id=root_sid, terminal_key=tkey)
 lock_path = plan_model.plan_path(task).with_suffix(".lock")
 lock_path.parent.mkdir(parents=True, exist_ok=True)
 with atomic_io.file_lock(lock_path):
  existing = plan_model.load(task)
  if existing is None and not os.environ.get("CHAOS_ENGINE_TASKS_DIR", "").strip():
   existing = plan_model._load_from_dir(task, plan_model._state_dir_for(root) / "tasks")
  moment = _now(now)
  if existing is not None:
   steps = [s for s in (existing.get("steps") or []) if isinstance(s, dict)]
   explicit_open = [
       s for s in steps if not _is_delegation(s) and not is_autoseeded_step(s) and s.get("status") not in TERMINAL
   ]
   live_dlg = [s for s in steps if _is_delegation(s) and s.get("status") not in TERMINAL]
   if explicit_open or live_dlg:
    _bind_if_needed(task, root=root, session_id=root_sid, terminal_key=tkey, now=moment)
    return existing
   all_terminal = bool(steps) and all(s.get("status") in TERMINAL for s in steps)
   is_ephemeral_task = task == "session" or task.startswith(("session-", "win-"))
   if all_terminal and is_ephemeral_task:
    plan_model.reset_plan(task, root=root, now=moment, session_id=root_sid)
   elif all_terminal:
    new_task = _session_plan_name_from_id(root_sid, terminal_key=tkey, root=root)
    if new_task == task:
     _bind_if_needed(task, root=root, session_id=root_sid, terminal_key=tkey, now=moment)
     return existing
    new_lock = plan_model.plan_path(new_task).with_suffix(".lock")
    new_lock.parent.mkdir(parents=True, exist_ok=True)
    with atomic_io.file_lock(new_lock):
     ex_new = plan_model.load(new_task)
     if ex_new is not None:
      ns = [s for s in (ex_new.get("steps") or []) if isinstance(s, dict)]
      if any((not is_autoseeded_step(s)) and s.get("status") not in TERMINAL for s in ns):
       _bind_if_needed(new_task, root=root, session_id=root_sid, terminal_key=tkey, force=True, now=moment)
       return ex_new
     step = plan_model.blank_step("s1", summary, "in_progress")
     step["intent"] = AUTOSEED_INTENT
     fresh = plan_model.fresh_plan(new_task, [step], goal=summary, now=moment)
     saved = _save_atomic(fresh, root=root)
     plan_model.seed_ledger(saved, now=moment)
     _bind_if_needed(new_task, root=root, session_id=root_sid, terminal_key=tkey, force=True, now=moment)
     _maybe_launch_watch_pane_for_plan(root, session_id=root_sid)
     return saved
   else:
    s1 = _find_step(existing, "s1")
    if s1 is not None and is_autoseeded_step(s1):
     s1["title"] = summary
     s1["status"] = "in_progress"
     s1["intent"] = AUTOSEED_INTENT
     existing["goal"] = summary
     saved = _save_atomic(existing, root=root)
     plan_model._status_row(task, s1, now=moment)
     _bind_if_needed(task, root=root, session_id=root_sid, terminal_key=tkey, force=True, now=moment)
     _maybe_launch_watch_pane_for_plan(root, session_id=root_sid)
     return saved
  step = plan_model.blank_step("s1", summary, "in_progress")
  step["intent"] = AUTOSEED_INTENT
  fresh = plan_model.fresh_plan(task, [step], goal=summary, now=moment)
  saved = _save_atomic(fresh, root=root)
  plan_model.seed_ledger(saved, now=moment)
  _bind_if_needed(task, root=root, session_id=root_sid, terminal_key=tkey, force=True, now=moment)
  _maybe_launch_watch_pane_for_plan(root, session_id=root_sid)
  return saved
def has_inflight_delegation(
    root: Path,
    *,
    max_age_s: float = 1800.0,
    now: float | None = None,
    session_id: str = "",
    terminal_key: str = "",
) -> bool:
 """True while an active parent subagent/writer dispatch step is open for this owner/workspace."""
 cur = _now(now)
 sid = plan_model.unwrap_session_id(session_id)
 tkey = str(terminal_key or "").strip()
 state = plan_model._state_dir_for(root)
 candidates = [state / "delegation-plan-step.json", root / ".chaos-engine-state" / "delegation-plan-step.json"]
 steps_dir = state / "delegation-steps"
 if steps_dir.is_dir():
  try:
   candidates.extend(steps_dir.glob("*.json"))
  except OSError:
   pass
 for path in candidates:
  try:
   if not (path.is_file() and (cur - path.stat().st_mtime) <= max_age_s):
    continue
   if sid or tkey:
    doc = plan_model._read_json_dict(path)
    dsid = plan_model.unwrap_session_id(doc.get("sessionId") or "")
    dtkey = str(doc.get("terminalKey") or "").strip()
    same_physical_pane = bool(tkey and dtkey and tkey == dtkey and not tkey.startswith(("desktop:", "proc:")))
    if tkey and dtkey and dtkey != tkey:
     continue
    if sid and dsid and dsid != sid and not same_physical_pane:
     continue
    if doc and (sid and not dsid) and (tkey and not dtkey):
     continue
   return True
  except OSError:
   continue
 return False
def record_delegation_start(
    task: str,
    step_id: str,
    title: str,
    *,
    note: str = "",
    root: Path | None = None,
    session_id: str = "",
    now: float | None = None,
) -> dict:
 """Mark/create delegation step as in_progress. Atomic."""
 name = _task(task)
 root_sid = plan_model.unwrap_session_id(session_id)
 lock_path = plan_model.plan_path(name).with_suffix(".lock")
 lock_path.parent.mkdir(parents=True, exist_ok=True)
 with atomic_io.file_lock(lock_path):
  plan = ensure_session_plan(name, session_id=root_sid, root=root, now=now)
  raw = plan_model.read_raw(name)
  plan = plan_model.project_status(name, raw) if raw is not None else plan
  step = _ensure_step(plan, step_id, title)
  if step.get("status") == "failed" or step.get("status") not in TERMINAL:
   step["status"] = "in_progress"
  if _is_delegation(step):
   step["activeText"] = plan_model.collapse(title)
  if note:
   step["note"] = plan_model.collapse(note)
  moment = _now(now)
  plan = _save_atomic(plan, root=root)
  plan_model._status_row(name, step, now=moment)
  _bind_if_needed(name, root=root, session_id=root_sid, now=moment)
  raw_after = plan_model.read_raw(name)
  return plan_model.normalize(plan_model.project_status(name, raw_after if raw_after is not None else plan))
def record_delegation_end(
    task: str,
    step_id: str,
    *,
    status: str = "done",
    note: str = "",
    evidence: list[str] | None = None,
    root: Path | None = None,
    now: float | None = None,
) -> dict:
 """Mark delegation step done/failed. Atomic."""
 if status not in DELEGATION_STATUSES:
  raise plan_model.PlanError([f"unknown status: {status}"])
 name = _task(task)
 lock_path = plan_model.plan_path(name).with_suffix(".lock")
 lock_path.parent.mkdir(parents=True, exist_ok=True)
 with atomic_io.file_lock(lock_path):
  plan = ensure_session_plan(name, root=root, now=now)
  raw = plan_model.read_raw(name)
  plan = plan_model.project_status(name, raw) if raw is not None else plan
  step = _ensure_step(plan, step_id, step_id)
  step["status"] = status
  if note:
   step["note"] = plan_model.collapse(note)
  if evidence:
   built = [plan_model.build_evidence(spec) for spec in evidence]
   prior = step.get("evidence") or []
   seen = {
       (str(e.get("kind")), str(e.get("ref")), str(e.get("sha256") or ""))
       for e in prior
       if isinstance(e, dict)
   }
   merged = list(prior)
   for item in built:
    key = (str(item.get("kind")), str(item.get("ref")), str(item.get("sha256") or ""))
    if key not in seen:
     seen.add(key)
     merged.append(item)
   step["evidence"] = merged
  moment = _now(now)
  plan = _save_atomic(plan, root=root)
  plan_model._status_row(name, step, now=moment)
  raw_after = plan_model.read_raw(name)
  return plan_model.normalize(plan_model.project_status(name, raw_after if raw_after is not None else plan))
def sync_subagent_start(
    root: Path,
    *,
    session_id: str,
    role: str,
    target: str,
    now: float | None = None,
) -> dict | None:
 """Ensure a live plan step reflects SubagentStart even when no PreToolUse receipt or TodoWrite ran."""
 import hashlib
 root_sid = plan_model.unwrap_session_id(session_id)
 task = resolve_active_plan(root, session_id=root_sid)
 active_label = f"{role}/{target}" if target and target != role else role
 existing = plan_model.load(task)
 if existing is not None:
  real_open = [
      s
      for s in (existing.get("steps") or [])
      if isinstance(s, dict)
      and not _is_delegation(s)
      and not is_autoseeded_step(s)
      and s.get("status") in {"pending", "in_progress"}
  ]
  if real_open:
   return advance_matching_step(
       task,
       f"{role} {target}",
       to_status="in_progress",
       active_text=active_label,
       allow_sequential=True,
       root=root,
       now=now,
   )
  for s in existing.get("steps") or []:
   if isinstance(s, dict) and _is_delegation(s) and s.get("status") == "in_progress":
    if role.casefold() in str(s.get("title") or "").casefold():
     return existing
 slug = re.sub(r"[^A-Za-z0-9]", "", role)[:16] or "subagent"
 digest = hashlib.sha256(f"{role}\n{target}".encode("utf-8")).hexdigest()[:10]
 step_id = f"{DELEGATION_PREFIX}{slug}-{digest}"
 return record_delegation_start(
     task,
     step_id,
     active_label,
     note=active_label,
     root=root,
     session_id=root_sid,
     now=now,
 )
def _map_ledger_status(raw: str, *, is_done_step: bool = False) -> str:
 if is_done_step:
  return "done"
 head = str(raw or "").strip().casefold().split(":", 1)[0].strip()
 if not head:
  return "in_progress"
 if head.startswith("pr ") or head.startswith("pr#") or head in {"done", "merged", "complete", "completed"}:
  return "done"
 if head in {"dropped", "skipped", "cancelled", "canceled"}:
  return "skipped"
 if head == "blocked":
  return "blocked"
 if head in {"failed", "error"}:
  return "failed"
 if head in {"todo", "pending", "open"}:
  return "pending"
 return "in_progress"
def _apply_step_status_in_memory(plan: dict, step: dict, status: str, *, has_plan_rows: bool, now: float) -> None:
 if status == "done" and step.get("verify") and not step.get("evidence") and not plan_model._waived(step.get("note") or ""):
  status = "in_progress"
 step["status"] = status
 ts = round(now, 3)
 if status == "in_progress" and not step.get("startedAt"):
  step["startedAt"] = ts
 if not plan.get("startedAt") and status in {"in_progress", *TERMINAL}:
  plan["startedAt"] = ts
 if status in TERMINAL:
  step["completedAt"] = ts
 if all(s.get("status") in TERMINAL for s in plan.get("steps") or []):
  plan["completedAt"] = ts
 elif "completedAt" in plan:
  plan.pop("completedAt", None)
 if has_plan_rows:
  plan_model._status_row(plan["task"], step, now=now)
def sync_checkpoint_plan(
    task: str,
    *,
    step: str = "",
    item_id: str = "",
    status: str = "",
    goal: str = "",
    next_action: str = "",
    workdir: str = "",
    session_id: str = "",
    now: float | None = None,
) -> dict | None:
 """Bridge `tool.py checkpoint` steps and `--item` rows into a live bound `ce-plan` without polluting ledger[-1]."""
 clean_task = str(task or "").strip()
 if not task_ledger.NAME_RE.match(clean_task):
  return None
 root = Path(workdir).resolve() if str(workdir or "").strip() else Path.cwd()
 root_sid = plan_model.unwrap_session_id(session_id)
 moment = _now(now)
 existing = plan_model.load(clean_task)
 has_plan_rows = any(r.get("kind") == "plan-step" for r in task_ledger.entries(clean_task))
 if item_id:
  raw_id = re.sub(r"[^A-Za-z0-9_.-]", "-", str(item_id).strip())[:64]
  sid = raw_id if plan_model.ID_RE.match(raw_id) else f"item-{raw_id}"[:64]
  mapped = _map_ledger_status(status)
  title = plan_model.collapse(goal or f"Item {item_id}", cap=160)
  note = str(status or "").strip()
  if existing is None:
   st = plan_model.blank_step(sid, title, mapped)
   if note:
    st["note"] = note
   fresh = plan_model.fresh_plan(clean_task, [st], goal=goal or clean_task, now=moment)
   saved = _save_atomic(fresh, root=root)
   _bind_if_needed(clean_task, root=root, session_id=root_sid, force=True, now=moment)
   return saved
  kept = [s for s in (existing.get("steps") or []) if not is_autoseeded_step(s)]
  existing["steps"] = kept or list(existing.get("steps") or [])
  target = _ensure_step(existing, sid, title)
  if goal:
   target["title"] = title
  if note:
   target["note"] = note
  _apply_step_status_in_memory(existing, target, mapped, has_plan_rows=has_plan_rows, now=moment)
  saved = _save_atomic(existing, root=root)
  _bind_if_needed(clean_task, root=root, session_id=root_sid, force=True, now=moment)
  return saved
 clean_step = str(step or "").strip()
 if not clean_step:
  return None
 is_done_task = clean_step == task_ledger.DONE
 raw_sid = re.sub(r"[^A-Za-z0-9_.-]", "-", clean_step)[:64]
 sid = raw_sid if plan_model.ID_RE.match(raw_sid) else f"s-{raw_sid.lstrip('-._') or 'step'}"[:64]
 if existing is not None:
  if is_done_task:
   for st in existing.get("steps") or []:
    if isinstance(st, dict) and st.get("status") not in TERMINAL:
     _apply_step_status_in_memory(existing, st, "done", has_plan_rows=has_plan_rows, now=moment)
   saved = _save_atomic(existing, root=root)
   _bind_if_needed(clean_task, root=root, session_id=root_sid, force=True, now=moment)
   return saved
  found = _find_step(existing, sid)
  if found is not None:
   if next_action:
    found["activeText"] = plan_model.collapse(next_action, cap=160)
   _apply_step_status_in_memory(existing, found, "in_progress", has_plan_rows=has_plan_rows, now=moment)
   saved = _save_atomic(existing, root=root)
   _bind_if_needed(clean_task, root=root, session_id=root_sid, force=True, now=moment)
   return saved
  kept = [s for s in (existing.get("steps") or []) if not is_autoseeded_step(s)]
  for prev_s in kept:
   if isinstance(prev_s, dict) and not _is_delegation(prev_s) and prev_s.get("status") == "in_progress":
    _apply_step_status_in_memory(existing, prev_s, "done", has_plan_rows=has_plan_rows, now=moment)
  existing["steps"] = kept
  new_st = plan_model.blank_step(sid, clean_step, "in_progress")
  if next_action:
   new_st["activeText"] = plan_model.collapse(next_action, cap=160)
  existing["steps"].append(new_st)
  _apply_step_status_in_memory(existing, new_st, "in_progress", has_plan_rows=has_plan_rows, now=moment)
  saved = _save_atomic(existing, root=root)
  _bind_if_needed(clean_task, root=root, session_id=root_sid, force=True, now=moment)
  return saved
 st_status = "done" if is_done_task else "in_progress"
 st = plan_model.blank_step(sid, clean_step, st_status)
 if next_action and not is_done_task:
  st["activeText"] = plan_model.collapse(next_action, cap=160)
 fresh = plan_model.fresh_plan(clean_task, [st], goal=goal or clean_task, now=moment)
 saved = _save_atomic(fresh, root=root)
 _bind_if_needed(clean_task, root=root, session_id=root_sid, force=True, now=moment)
 return saved
def record_milestone_evidence(
    task: str,
    step_id: str,
    evidence: list[str] | str,
    *,
    note: str = "",
    root: Path | None = None,
    now: float | None = None,
) -> dict:
 """Attach milestone evidence to a step without wiping status. Atomic."""
 name = _task(task)
 plan = ensure_session_plan(name, root=root, now=now)
 raw = plan_model.read_raw(name)
 plan = plan_model.project_status(name, raw) if raw is not None else plan
 step = _ensure_step(plan, step_id, step_id)
 items = [evidence] if isinstance(evidence, str) else list(evidence)
 built = [plan_model.build_evidence(spec) for spec in items if str(spec).strip()]
 prior = step.get("evidence") or []
 seen = {(str(e.get("kind")), str(e.get("ref")), str(e.get("sha256") or "")) for e in prior if isinstance(e, dict)}
 merged = list(prior)
 for item in built:
  key = (str(item.get("kind")), str(item.get("ref")), str(item.get("sha256") or ""))
  if key not in seen:
   seen.add(key)
   merged.append(item)
 step["evidence"] = merged
 if note:
  step["note"] = plan_model.collapse(note)
 if step.get("status") not in TERMINAL:
  step["status"] = "in_progress"
 moment = _now(now)
 plan = _save_atomic(plan, root=root)
 plan_model._status_row(name, step, now=moment)
 raw_after = plan_model.read_raw(name)
 return plan_model.normalize(plan_model.project_status(name, raw_after if raw_after is not None else plan))
def merge_todo_steps(existing: list[dict], folded: list[dict]) -> list[dict]:
 """Merge folded todo steps into existing plan steps.
    Preserves completed/terminal delegation steps that the folded payload
    doesn't know about. Updates matching steps from folded payload.
    """
 folded_ids = {str(step.get("id")) for step in folded if isinstance(step, dict)}
 merged: list[dict] = []
 by_existing = {str(step.get("id")): step for step in existing if isinstance(step, dict)}
 for step in folded:
  sid = str(step.get("id"))
  old = by_existing.get(sid)
  if old and _is_delegation(old):
   if old.get("status") in TERMINAL:
    kept = dict(step)
    kept["status"] = old["status"]
    if old.get("evidence"):
     kept["evidence"] = old["evidence"]
    if old.get("note") and not kept.get("note"):
     kept["note"] = old["note"]
    kept["delegation"] = True
    merged.append(kept)
    continue
  merged.append(step)
 for step in existing:
  if not isinstance(step, dict):
   continue
  sid = str(step.get("id"))
  if sid in folded_ids:
   continue
  if _is_delegation(step):
   merged.append(step)
 return merged
_QUERY_STOPWORDS = frozenset({
    "the", "and", "for", "with", "from", "into", "this", "that", "step", "task",
    "run", "running", "check", "update", "work", "execute", "implement",
})
def _session_plan_name_from_id(session_id: str, *, terminal_key: str = "", root: Path | None = None) -> str:
 return plan_model._sticky_mod().session_plan_slug(session_id, terminal_key=terminal_key, root=root)
def _latest_open_plan_in(
    root: Path,
    *,
    exclude: set[str] | None = None,
    session_id: str = "",
    terminal_key: str = "",
    project_root: Path | None = None,
) -> str | None:
 """Return newest non-foreign plan under root that still has an open step."""
 if not root.is_dir():
  return None
 blocked = exclude or set()
 clean_sid = plan_model.unwrap_session_id(session_id)
 own_sess = _session_plan_name_from_id(clean_sid, terminal_key=terminal_key, root=project_root) if (clean_sid or terminal_key) else ""
 sticky = plan_model._sticky_mod()
 paths = [path for path in root.glob("*.plan.json") if path.is_file()]
 paths.sort(key=lambda path: (path.stat().st_mtime, path.name), reverse=True)
 for path in paths:
  task = path.name[: -len(".plan.json")]
  if not task_ledger.NAME_RE.match(task) or task in blocked:
   continue
  if not sticky.plan_matches_root(root, task, project_root):
   continue
  if clean_sid and task.startswith(("session-", "win-")) and task != own_sess:
   continue
  try:
   loaded = plan_model._load_from_dir(task, root)
  except (OSError, plan_model.PlanError):
   continue
  if loaded and any(
      isinstance(step, dict) and step.get("status") not in TERMINAL
      for step in loaded.get("steps") or []
  ):
   return task
 return None
def resolve_active_plan(
    project: Path | None = None,
    *,
    session_id: str = "",
    terminal_key: str = "",
) -> str:
 """Resolve the active plan task scoped to *session_id* / *terminal_key* without hijacking other tabs."""
 explicit = os.environ.get("CHAOS_ENGINE_PLAN_TASK", "").strip()
 if explicit and task_ledger.NAME_RE.match(explicit):
  return explicit
 explicit_sid = plan_model.unwrap_session_id(session_id)
 explicit_tkey = str(terminal_key or "").strip()
 sid = explicit_sid or ("" if explicit_tkey else plan_model.unwrap_session_id(plan_model.user_paths.resolve_env_session_id()))
 tkey = explicit_tkey or plan_model.current_terminal_key(project)
 active = plan_model.read_active_session(root=project, session_id=explicit_sid, terminal_key=explicit_tkey)
 if active is not None:
  bound = str(active.get("task") or "").strip()
  if bound and task_ledger.NAME_RE.match(bound):
   sticky = plan_model._sticky_mod()
   bpath = plan_model.plan_path(bound)
   if not bpath.is_file() or sticky.plan_matches_root(bpath.parent, bound, project):
    return bound
  asid = str(active.get("sessionId") or sid).strip()
  atkey = str(active.get("terminalKey") or tkey).strip()
  return _session_plan_name_from_id(asid, terminal_key=atkey, root=project)
 foreign = plan_model.foreign_bound_tasks(root=project, session_id=explicit_sid, terminal_key=explicit_tkey)
 candidate = _latest_open_plan_in(task_ledger.tasks_root(), exclude=foreign, session_id=sid, terminal_key=tkey, project_root=project)
 if candidate:
  return candidate
 if project is not None and not os.environ.get("CHAOS_ENGINE_TASKS_DIR"):
  local_tasks = plan_model._state_dir_for(Path(project)) / "tasks"
  if local_tasks.is_dir():
   candidate = _latest_open_plan_in(local_tasks, exclude=foreign, session_id=sid, terminal_key=tkey, project_root=project)
   if candidate:
    return candidate
 return _session_plan_name_from_id(sid, terminal_key=tkey, root=project)
def _meaningful_words(text: str) -> set[str]:
 return {
     w
     for w in re.findall(r"[a-z0-9]+", text.casefold())
     if len(w) >= 2 and w not in _QUERY_STOPWORDS
 }
def _marker_score(query: str, title: str, step_id: str) -> int:
 q = query.casefold()
 t = title.casefold()
 score = 0
 for m in re.findall(r"\b(?:slice|step|wave|stage)\s+(\d+(?:\.\d+)?)\b", q):
  if re.search(rf"\b(?:slice|step|wave|stage)\s+{re.escape(m)}\b", t) or step_id.casefold() == f"s{m}":
   score += 4
 for num in re.findall(r"#(\d+)\b", q):
  if f"#{num}" in t:
   score += 4
 if "review" in q and "review" in t:
  score += 3
 if ("gh pr" in q or "pull request" in q or re.search(r"\bpr\b", q)) and (
     "pull request" in t or re.search(r"\bpr\b", t) or "draft pr" in t
 ):
  score += 3
 if "git commit" in q or re.search(r"\bcommit\b", q):
  if "commit" in t:
   score += 2
 if "git push" in q or re.search(r"\bpush\b", q):
  if "push" in t:
   score += 2
 if any(tok in q for tok in ("pytest", "unittest", "test")):
  if any(tok in t for tok in ("pytest", "test", "verify")):
   score += 2
 return score
def match_step(
    plan: dict,
    query: str,
    *,
    statuses: frozenset[str] | None = None,
    allow_sequential: bool = False,
) -> dict | None:
 """Deterministically match a plan step by id, markers, or >=2 word overlap."""
 steps = [
     step
     for step in (plan.get("steps") or [])
     if isinstance(step, dict) and (statuses is None or step.get("status") in statuses)
 ]
 if not steps:
  return None
 q_words = set(re.findall(r"[a-z0-9_-]+", query.casefold()))
 for step in steps:
  sid = str(step.get("id") or "")
  if sid and sid.casefold() in q_words:
   return step
 q_meaningful = _meaningful_words(query)
 best_marker: tuple[int, int, int, int, dict] | None = None
 best_overlap: tuple[int, int, int, dict] | None = None
 for idx, step in enumerate(steps):
  title = f"{step.get('title') or ''} {step.get('intent') or ''}"
  overlap = len(q_meaningful & _meaningful_words(title))
  m_score = _marker_score(query, str(step.get("title") or ""), str(step.get("id") or ""))
  active_bias = 1 if step.get("status") == "in_progress" else 0
  if m_score > 0:
   rank = (m_score, overlap, active_bias, -idx)
   if best_marker is None or rank > best_marker[:4]:
    best_marker = (*rank, step)
  if overlap >= 2:
   rank_ov = (overlap, active_bias, -idx)
   if best_overlap is None or rank_ov > best_overlap[:3]:
    best_overlap = (*rank_ov, step)
 if best_marker is not None:
  return best_marker[4]
 if best_overlap is not None:
  return best_overlap[3]
 if allow_sequential:
  for step in steps:
   if step.get("status") == "in_progress":
    return step
  for step in steps:
   if step.get("status") == "pending":
    return step
  return steps[0]
 return None
def advance_matching_step(
    task: str,
    query: str,
    *,
    to_status: str,
    active_text: str = "",
    evidence: list[str] | None = None,
    note: str = "",
    allow_sequential: bool = False,
    root: Path | None = None,
    now: float | None = None,
) -> dict | None:
 """Match an open step in an existing plan and transition it atomically."""
 if to_status not in DELEGATION_STATUSES:
  raise plan_model.PlanError([f"unknown status: {to_status}"])
 name = _task(task)
 lock_path = plan_model.plan_path(name).with_suffix(".lock")
 lock_path.parent.mkdir(parents=True, exist_ok=True)
 with atomic_io.file_lock(lock_path):
  plan = plan_model.load(name)
  if plan is None and root is not None and not os.environ.get("CHAOS_ENGINE_TASKS_DIR", "").strip():
   plan = plan_model._load_from_dir(name, plan_model._state_dir_for(Path(root)) / "tasks")
  if plan is None:
   return None
  allowed = frozenset({"in_progress", "pending"})
  target = match_step(plan, query, statuses=allowed, allow_sequential=allow_sequential)
  if target is None:
   return None
  target["status"] = to_status
  if active_text:
   target["activeText"] = plan_model.collapse(active_text)
  if note:
   target["note"] = plan_model.collapse(note)
  if evidence:
   built = [plan_model.build_evidence(spec) for spec in evidence if str(spec).strip()]
   prior = target.get("evidence") or []
   seen = {
       (str(e.get("kind")), str(e.get("ref")), str(e.get("sha256") or ""))
       for e in prior
       if isinstance(e, dict)
   }
   merged = list(prior)
   for item in built:
    key = (str(item.get("kind")), str(item.get("ref")), str(item.get("sha256") or ""))
    if key not in seen:
     seen.add(key)
     merged.append(item)
   target["evidence"] = merged
  moment = _now(now)
  saved = _save_atomic(plan, root=root)
  plan_model._status_row(name, target, now=moment)
  raw_after = plan_model.read_raw(name)
  return plan_model.normalize(plan_model.project_status(name, raw_after if raw_after is not None else saved))
def _delegation_marker_files(root: Path) -> list[Path]:
 state = plan_model._state_dir_for(root)
 cands = [state / "delegation-plan-step.json", root / ".chaos-engine-state" / "delegation-plan-step.json"]
 if (sd := state / "delegation-steps").is_dir():
  try: cands.extend(sorted(sd.glob("*.json")))
  except OSError: pass
 return list(dict.fromkeys(cands))
def _live_delegation_step_ids(root: Path | None, *, task: str = "", session_id: str = "", terminal_key: str = "", max_age_s: float = 1800.0, now: float | None = None) -> set[str]:
 if root is None: return set()
 cur, sid, tkey, live = _now(now), plan_model.unwrap_session_id(session_id), str(terminal_key or "").strip(), set()
 for path in _delegation_marker_files(root):
  try:
   if not (path.is_file() and (cur - path.stat().st_mtime) <= max_age_s): continue
   doc = plan_model._read_json_dict(path)
   if not doc: continue
   dtask, dsid, dtkey = str(doc.get("task") or "").strip(), plan_model.unwrap_session_id(doc.get("sessionId") or ""), str(doc.get("terminalKey") or "").strip()
   if (task and dtask and dtask != task) or (tkey and dtkey and dtkey != tkey): continue
   if sid and dsid and dsid != sid and not (tkey and dtkey == tkey and not tkey.startswith(("desktop:", "proc:"))): continue
   if step_id := str(doc.get("step") or "").strip(): live.add(step_id)
  except OSError: continue
 return live
def _session_liveness_status(root: Path | None, session_id: str) -> str:
 if root is None or not session_id: return ""
 try:
  import liveness
  p = liveness.liveness_path(root, session_id)
  return str(plan_model._read_json_dict(p).get("status") or "").strip().casefold() if p and p.is_file() else ""
 except Exception: return ""
def _has_running_child_subagent(root: Path | None, session_id: str, *, max_age_s: float = 1800.0, now: float | None = None) -> bool:
 if root is None or not session_id: return False
 cur = _now(now)
 try:
  import liveness
  sdir = liveness.sessions_dir(root)
  if not sdir.is_dir(): return False
  for fp in sdir.glob("*.liveness.json"):
   d = plan_model._read_json_dict(fp)
   if not d or str(d.get("parent_session_id") or "").strip() != session_id: continue
   if str(d.get("status") or "").strip().casefold() != "running": continue
   ts = d.get("updated_at") if isinstance(d.get("updated_at"), (int, float)) else (d.get("heartbeat_at") if isinstance(d.get("heartbeat_at"), (int, float)) else None)
   if ts is not None and (cur - float(ts)) > max_age_s: continue
   return True
 except Exception: return False
 return False
def _cleanup_task_delegation_markers(root: Path | None, task: str, *, session_id: str = "", terminal_key: str = "") -> None:
 if root is None: return
 sid, tkey = plan_model.unwrap_session_id(session_id), str(terminal_key or "").strip()
 for path in _delegation_marker_files(root):
  try:
   if not path.is_file() or not (doc := plan_model._read_json_dict(path)): continue
   dtask, dsid, dtkey = str(doc.get("task") or "").strip(), plan_model.unwrap_session_id(doc.get("sessionId") or ""), str(doc.get("terminalKey") or "").strip()
   if dtask != task: continue
   if sid and dsid and dsid != sid: continue
   if not sid and dsid: continue
   if not (sid and dsid == sid) and tkey and dtkey and dtkey != tkey: continue
   owner_match = (bool(sid) and dsid == sid) or (bool(tkey) and dtkey == tkey and not dsid) or (not dsid and not dtkey)
   if owner_match: path.unlink(missing_ok=True)
  except OSError: continue
def reconcile_orphaned_delegations(task: str, *, root: Path | None = None, session_id: str = "", terminal_key: str = "", session_ended: bool = False, reconcile_on_stop: bool = False, stop_grace_s: float = 30.0, max_age_s: float = 1800.0, now: float | None = None) -> dict | None:
 """Reconcile orphaned `dlg-*` `in_progress` rows whose owning session/subagent is no longer active (#1399)."""
 if not task_ledger.NAME_RE.match(task): return None
 name, moment, root_sid, tkey = _task(task), _now(now), plan_model.unwrap_session_id(session_id), str(terminal_key or "").strip()
 lock_path = plan_model.plan_path(name).with_suffix(".lock")
 lock_path.parent.mkdir(parents=True, exist_ok=True)
 with atomic_io.file_lock(lock_path):
  plan = plan_model.load(name)
  if plan is None and root is not None and not os.environ.get("CHAOS_ENGINE_TASKS_DIR", "").strip():
   plan = plan_model._load_from_dir(name, plan_model._state_dir_for(Path(root)) / "tasks")
  if plan is None: return None
  eff_sid = root_sid
  if not eff_sid and root is not None and (rec := plan_model.read_active_session(root=root, terminal_key=tkey)) and str(rec.get("task") or "").strip() == name:
   eff_sid = plan_model.unwrap_session_id(rec.get("sessionId") or "")
  eff_ended = bool(session_ended)
  if not eff_ended and root is not None and eff_sid:
   if _session_liveness_status(root, eff_sid) in {"done", "timeout", "idle_timeout", "reaped", "expired"}:
    eff_ended = True
   elif srec := plan_model._read_json_dict(plan_model.session_record_path(eff_sid, root=root)):
    spid = srec.get("pid")
    if isinstance(spid, int) and not isinstance(spid, bool) and spid > 0 and not plan_model._sticky_mod().proc_utils.pid_alive(spid):
     eff_ended = True
  open_dlgs = [s for s in (plan.get("steps") or []) if isinstance(s, dict) and _is_delegation(s) and s.get("status") == "in_progress"]
  if not open_dlgs:
   if eff_ended: _cleanup_task_delegation_markers(root, name, session_id=eff_sid, terminal_key=tkey)
   return plan
  live_ids = set() if eff_ended else _live_delegation_step_ids(root, task=name, session_id=eff_sid, terminal_key=tkey, max_age_s=max_age_s, now=moment)
  running_child = False if eff_ended else _has_running_child_subagent(root, eff_sid, max_age_s=max_age_s, now=moment)
  changed, has_plan_rows = False, any(r.get("kind") == "plan-step" for r in task_ledger.entries(name))
  for st in open_dlgs:
   if not eff_ended and (str(st.get("id") or "") in live_ids or running_child): continue
   started = st.get("startedAt")
   if not isinstance(started, (int, float)):
    started = plan.get("startedAt") if isinstance(plan.get("startedAt"), (int, float)) else plan.get("updatedAt")
   age = (moment - float(started)) if isinstance(started, (int, float)) else None
   stop_ready = reconcile_on_stop and (age is None or age >= stop_grace_s)
   stale_age = age is not None and age > max_age_s
   if eff_ended or stop_ready or stale_age:
    if not str(st.get("note") or "").strip(): st["note"] = "reconciled on session end" if eff_ended else "reconciled orphaned delegation"
    _apply_step_status_in_memory(plan, st, "done", has_plan_rows=has_plan_rows, now=moment)
    changed = True
  if eff_ended: _cleanup_task_delegation_markers(root, name, session_id=eff_sid, terminal_key=tkey)
  if not changed: return plan
  saved = _save_atomic(plan, root=root)
  raw_after = plan_model.read_raw(name)
  return plan_model.normalize(plan_model.project_status(name, raw_after if raw_after is not None else saved))
def reconcile_session_and_pane(root: Path, session_id: str, *, session_ended: bool) -> dict | None:
 """Reconcile active session plan `dlg-*` rows and restore/close tmux watch focus (#1399)."""
 tkey = plan_model.current_terminal_key(root)
 active_task = resolve_active_plan(root, session_id=session_id, terminal_key=tkey)
 reconciled = reconcile_orphaned_delegations(active_task, root=root, session_id=session_id, terminal_key=tkey, session_ended=session_ended, reconcile_on_stop=not session_ended) if (active_task != "session" or plan_model.plan_path(active_task).is_file()) else None
 try:
  import plan_pane
  pane_key = plan_pane._window_key(os.environ, root)
  if session_ended:
   closed = plan_pane.close_watch(root, key=pane_key, env=os.environ) if pane_key else "idle"
   if pane_key and closed != "closed":
    plan_pane.restore_tmux_host_focus(root, key=pane_key, env=os.environ)
  elif pane_key and isinstance(reconciled, dict):
   steps = [s for s in (reconciled.get("steps") or []) if isinstance(s, dict)]
   if steps and all(s.get("status") in TERMINAL for s in steps):
    plan_pane.restore_tmux_host_focus(root, key=pane_key, env=os.environ)
 except Exception:
  pass
 return reconciled
def reconcile_plan_milestones(
    task: str,
    *,
    cwd: Path | None = None,
    evidence: list[str] | None = None,
    now: float | None = None,
) -> tuple[dict | None, str]:
 """Advance any supplied milestone evidence and report a 1-line sync reminder if open steps remain."""
 if not task_ledger.NAME_RE.match(task):
  return None, ""
 plan = plan_model.load(task)
 if plan is None and cwd is not None and not os.environ.get("CHAOS_ENGINE_TASKS_DIR", "").strip():
  plan = plan_model._load_from_dir(task, plan_model._state_dir_for(Path(cwd)) / "tasks")
 if plan is None:
  return None, ""
 if evidence:
  for spec in evidence:
   if str(spec).strip():
    updated = advance_matching_step(
        task,
        str(spec),
        to_status="done",
        evidence=[str(spec)],
        root=cwd,
        now=now,
    )
    if updated is not None:
     plan = updated
 steps = [step for step in (plan.get("steps") or []) if isinstance(step, dict)]
 open_steps = [step for step in steps if step.get("status") not in TERMINAL]
 if not open_steps or all(is_autoseeded_step(step) for step in open_steps):
  return plan, ""
 done, total = plan_model.progress(plan)
 in_prog = sum(1 for step in open_steps if step.get("status") == "in_progress")
 if task != "session" or done == 0 or in_prog > 0:
  return plan, f"Plan sync: `{task}` has {len(open_steps)} open step(s) ({done}/{total} done)."
 return plan, ""
