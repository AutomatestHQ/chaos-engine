#!/usr/bin/env python3
"""Two-strike hotfix streak tracker and Architect escalation gate (#652).
Tracks consecutive failed verification attempts across edit -> verify cycles
for a session. After two consecutive failures, trips an active Architect
escalation in ``architect_intake`` that blocks further blind code edits or
writer/fixer dispatches until ``tool.py architect replan --rca "..."`` clears it.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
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
ESCALATION_DIRECTIVE = (
 "STOP PATCHING (2 consecutive hotfix attempts failed). Step back into Architect mode: "
 "(1) inspect the bigger picture with tool.py brain explain (Graphify), "
 "tool.py retrieve --store mempalace, and tool.py memory query; "
 "(2) load skills/architect/SKILL.md + skills/incident-rca/SKILL.md; "
 '(3) run python3 .chaos-engine/tool.py architect replan --rca "<root cause>" --plan <task> '
 "(and refresh the plan with tool.py plan new <task> --replace ...) "
 "before making any further code edits."
)
_IGNORED_FAILURE_CLASSES = frozenset({"env-unavailable", "blocked", "interrupted", "edit-mismatch", "context canceled", "context cancelled"})
_IGNORED_FAILURE_FINGERPRINTS = frozenset({"context canceled", "context cancelled", "tool-failure:context canceled", "tool-failure:context cancelled"})
_VERIFICATION_MARKERS = (
 "pytest",
 " -m unittest",
 "unittest",
 "npm test",
 "mvn test",
 "mvn verify",
 "gradle test",
 "cargo test",
 "go test",
 "scripts/ci/",
 "check_undefined_names",
 "check_repo_hygiene",
)
_MAX_FAILURES = 16
_MAX_TOUCHED = 64
def _safe(session_id: str) -> str:
 cleaned = "".join(char for char in str(session_id) if char.isalnum() or char in "-_")
 if not cleaned:
  return "session"
 if len(cleaned) > 80:
  digest = hashlib.sha256(str(session_id).encode("utf-8")).hexdigest()[:16]
  return f"{cleaned[:63]}_{digest}"
 return cleaned
def _state_dir(project: Path) -> Path:
 """Resolve state dir at repo root or user XDG state for linked worktrees (#1484)."""
 root = _discover_project_root(Path(project))
 up = _sibling_module("user_paths.py", "_ce_arch_esc_user_paths")
 if up is not None and hasattr(up, "workspace_state_dir"):
  if (root / ".git").is_file():
   return up.workspace_state_dir(root, user_state_root=up.state_dir())
  return up.workspace_state_dir(root)
 return root / ".chaos-engine-state"
def streak_path(project: Path, session_id: str) -> Path:
 return (
  _state_dir(project)
  / "reflection"
  / f"{_safe(session_id)}.patch-streak.json"
 )
def _default_state(session_id: str) -> dict:
 return {
  "schemaVersion": 1,
  "sessionId": str(session_id or ""),
  "editedSinceLastPass": False,
  "touchedFiles": [],
  "consecutiveFailures": 0,
  "failures": [],
  "escalated": False,
  "escalatedAt": None,
  "clearedByReplanAt": None,
 }
def _sibling_module(name: str, cache_key: str):
 path = Path(__file__).resolve().with_name(name)
 if not path.is_file():
  return None
 module = _ce_load_module(cache_key, path)
 return module
def _atomic_write_json(path: Path, payload: dict) -> None:
 aio = _sibling_module("atomic_io.py", "_ce_arch_esc_atomic_io")
 if aio is None: raise ImportError("atomic_io.py unavailable")
 aio.atomic_write_json(path, payload)
def _architect_intake():
 return _sibling_module("architect_intake.py", "_ce_arch_esc_intake")
def load_streak(project: Path, session_id: str) -> dict:
 state = _default_state(session_id)
 if not str(session_id or "").strip():
  return state
 path = streak_path(project, session_id)
 if not path.is_file():
  return state
 try:
  raw = json.loads(path.read_text(encoding="utf-8"))
 except (OSError, UnicodeError, json.JSONDecodeError):
  return state
 if not isinstance(raw, dict):
  return state
 state["sessionId"] = str(raw.get("sessionId") or session_id or "")
 state["editedSinceLastPass"] = bool(raw.get("editedSinceLastPass"))
 touched = raw.get("touchedFiles")
 if isinstance(touched, list):
  state["touchedFiles"] = [str(item) for item in touched if isinstance(item, str) and item.strip()]
 count = raw.get("consecutiveFailures")
 if isinstance(count, int) and not isinstance(count, bool) and count >= 0:
  state["consecutiveFailures"] = count
 failures = raw.get("failures")
 if isinstance(failures, list):
  state["failures"] = [item for item in failures if isinstance(item, dict)][-_MAX_FAILURES:]
 state["escalated"] = bool(raw.get("escalated"))
 state["escalatedAt"] = raw.get("escalatedAt")
 state["clearedByReplanAt"] = raw.get("clearedByReplanAt")
 return state
def _save_streak(project: Path, session_id: str, state: dict) -> None:
 if not str(session_id or "").strip():
  return
 _atomic_write_json(streak_path(project, session_id), state)
def _is_state_path(file_path: str) -> bool:
 norm = str(file_path or "").replace("\\", "/")
 return ".chaos-engine-state/" in norm or norm.startswith(".chaos-engine-state")
def _is_verification_command(text: str) -> bool:
 folded = str(text or "").casefold()
 return any(marker in folded for marker in _VERIFICATION_MARKERS)
def note_edit(project: Path, session_id: str, file_path: str = "") -> dict:
 """Record a product/code edit for this session."""
 state = load_streak(project, session_id)
 if not str(session_id or "").strip() or _is_state_path(file_path):
  return state
 state["editedSinceLastPass"] = True
 cleaned = str(file_path or "").replace("\\", "/").strip()
 if cleaned and cleaned not in state["touchedFiles"]:
  state["touchedFiles"] = (state["touchedFiles"] + [cleaned])[-_MAX_TOUCHED:]
 _save_streak(project, session_id, state)
 return state
def note_verification_pass(project: Path, session_id: str) -> dict:
 """Reset streak on verification pass, unless an escalation is already active."""
 state = load_streak(project, session_id)
 if not str(session_id or "").strip():
  return state
 if state["escalated"]:
  return state
 state["consecutiveFailures"] = 0
 state["editedSinceLastPass"] = False
 state["failures"] = []
 _save_streak(project, session_id, state)
 return state
def note_verification_failure(
 project: Path,
 session_id: str,
 *,
 tool: str = "",
 command: str = "",
 target: str = "",
 fingerprint: str = "",
 failure_class: str = "tool-failure",
 read_only: bool = False,
 batch_id: str = "",
) -> dict:
 """Increment streak on verification failures; trip Architect escalation at 2."""
 state = load_streak(project, session_id)
 if not str(session_id or "").strip():
  return {"tripped": False, "streak": 0, "directive": ""}
 if read_only or failure_class in _IGNORED_FAILURE_CLASSES or str(fingerprint or "").strip().casefold() in _IGNORED_FAILURE_FINGERPRINTS:
  return {
   "tripped": False,
   "streak": int(state["consecutiveFailures"]),
   "directive": _escalation_directive(project) if state["escalated"] else "",
  }
 is_verify = _is_verification_command(command) or _is_verification_command(tool)
 now = time.time()
 last = state["failures"][-1] if state["failures"] else None
 batch = str(batch_id or "")[:120]
 same_batch_recent = bool(
  isinstance(last, dict)
  and (
   not batch
   or (last.get("batch") == batch and (now - float(last.get("t") or 0.0)) < 30.0)
  )
 )
 same_target_or_fp = bool(
  isinstance(last, dict)
  and state["consecutiveFailures"] >= 1
  and not same_batch_recent
  and (
   (target and last.get("target") == target)
   or (fingerprint and last.get("fingerprint") == fingerprint)
  )
 )
 if not is_verify and not state["editedSinceLastPass"] and not same_target_or_fp:
  return {
   "tripped": False,
   "streak": int(state["consecutiveFailures"]),
   "directive": _escalation_directive(project) if state["escalated"] else "",
  }
 entry = {
  "t": now,
  "tool": str(tool or "")[:80],
  "command": str(command or "")[:240],
  "target": str(target or "")[:160],
  "fingerprint": str(fingerprint or "")[:160],
  "batch": batch,
 }
 state["consecutiveFailures"] = int(state["consecutiveFailures"]) + 1
 state["editedSinceLastPass"] = False
 state["failures"] = (state["failures"] + [entry])[-_MAX_FAILURES:]
 tripped = False
 if state["consecutiveFailures"] >= 2:
  if not state["escalated"]:
   state["escalatedAt"] = now
  state["escalated"] = True
  tripped = True
  intake = _architect_intake()
  if intake is not None and hasattr(intake, "mark_escalation"):
   intake.mark_escalation(
    project,
    session_id,
    reason="two-strike-hotfix",
    failures=state["failures"],
   )
 _save_streak(project, session_id, state)
 return {
  "tripped": tripped,
  "streak": int(state["consecutiveFailures"]),
  "directive": _escalation_directive(project) if tripped else "",
 }
def _lineage_parent_ids(project: Path, session_id: str) -> list[str]:
 """Resolve all verified parent/root session IDs from scoped id, env, metadata, and liveness (#1477, #1529)."""
 if ":agent:" in session_id:
  parent = session_id.split(":agent:", 1)[0].strip()
  return [parent] if parent else []
 found: list[str] = []
 def _clean(val: object) -> str:
  if not isinstance(val, str):
   return ""
  s = val.strip()
  return "" if (not s or any(ord(ch) < 32 or ord(ch) == 127 for ch in s)) else s
 def _add(val: object) -> None:
  s = _clean(val)
  if s and s != session_id and s not in found:
   found.append(s)
 def _add_verified(conv: object, parent: object) -> None:
  c, p = _clean(conv), _clean(parent)
  if not c or not p or c == p:
   return
  if session_id == c:
   _add(p)
 for env_key in (
  "CHAOS_ENGINE_PARENT_SESSION_ID",
  "ANTIGRAVITY_PARENT_CONVERSATION_ID",
 ):
  _add(os.environ.get(env_key))
 raw_meta_env = os.environ.get("ANTIGRAVITY_SOURCE_METADATA")
 if raw_meta_env is not None and raw_meta_env != "":
  raw_meta = raw_meta_env.strip()
  if raw_meta:
   try:
    meta = json.loads(raw_meta)
   except (ValueError, TypeError):
    meta = None
   if isinstance(meta, dict):
    conv = meta.get("conversationId") or meta.get("conversation_id")
    for mkey in ("parent_conversation_id", "parentConversationId", "root_conversation_id", "rootConversationId"):
     _add_verified(conv, meta.get(mkey))
 else:
  _add_verified(
   os.environ.get("ANTIGRAVITY_CONVERSATION_ID"),
   os.environ.get("ANTIGRAVITY_ROOT_CONVERSATION_ID"),
  )
 lv = _sibling_module("liveness.py", "_ce_arch_esc_liveness")
 if lv is not None and hasattr(lv, "list_sessions"):
  try:
   for row in lv.list_sessions(project):
    if str(row.get("session_id") or "") == session_id:
     _add(row.get("parent_session_id"))
  except Exception:
   pass
 sdir = _state_dir(project) / "sessions"
 if sdir.is_dir():
  for path in sorted(sdir.glob("*.liveness.json")):
   try:
    row = json.loads(path.read_text(encoding="utf-8"))
   except (OSError, UnicodeError, json.JSONDecodeError):
    continue
   if isinstance(row, dict) and str(row.get("session_id") or "") == session_id:
    _add(row.get("parent_session_id"))
 return found
def _lineage_parent_id(project: Path, session_id: str) -> str:
 """Resolve primary verified parent session ID (#1477, #1529)."""
 parents = _lineage_parent_ids(project, session_id)
 return parents[0] if parents else ""
def _matches_lineage(active_sid: str, session_id: str, parent_sid: str) -> bool:
 if not session_id:
  return False
 if active_sid == session_id or active_sid.startswith(f"{session_id}:agent:"):
  return True
 if parent_sid:
  raw_child = session_id.split(":agent:", 1)[1] if ":agent:" in session_id else session_id
  digest = hashlib.sha256(raw_child.encode("utf-8")).hexdigest()[:24]
  return active_sid in {parent_sid, f"{parent_sid}:agent:{raw_child}", f"{parent_sid}:agent:{digest}"}
 return False
def _escalation_directive(project: Path | None = None) -> str:
 up = _sibling_module("user_paths.py", "_ce_arch_esc_user_paths")
 if up is not None and hasattr(up, "rewrite_cli_paths"):
  return up.rewrite_cli_paths(ESCALATION_DIRECTIVE, project=project)
 return ESCALATION_DIRECTIVE
def _update_plan_note(plan_task: str, rca: str) -> None:
 if not plan_task:
  return
 model = _sibling_module("plan_model.py", "_ce_arch_esc_plan_model")
 if model is None:
  return
 try:
  plan = model.load(plan_task)
 except Exception:
  return
 if not isinstance(plan, dict):
  return
 notes = plan.get("notes")
 if not isinstance(notes, list):
  notes = []
 notes.append({"t": time.time(), "kind": "architect-replan", "rca": rca})
 plan["notes"] = notes[-32:]
 try:
  model.save(plan)
 except Exception:
  return
def record_replan(
 project: Path,
 session_id: str,
 *,
 rca: str,
 plan_task: str = "",
 retrieved: list[str] | None = None,
 cascade: bool = True,
) -> dict:
 """Clear an active Architect escalation after explicit RCA and replan."""
 cleaned_rca = str(rca or "").strip()
 if not cleaned_rca:
  raise ValueError("rca must be non-empty")
 state = load_streak(project, session_id)
 now = time.time()
 state["escalated"] = False
 state["consecutiveFailures"] = 0
 state["editedSinceLastPass"] = False
 state["failures"] = []
 state["clearedByReplanAt"] = now
 state["lastRca"] = cleaned_rca
 if plan_task:
  state["lastPlanTask"] = str(plan_task).strip()
 if retrieved is not None:
  state["lastRetrieved"] = [str(item).strip() for item in retrieved if str(item).strip()]
 _save_streak(project, session_id, state)
 intake = _architect_intake()
 parent_sids = _lineage_parent_ids(project, session_id)
 scoped_targets = [session_id]
 if ":agent:" not in session_id:
  digest = hashlib.sha256(session_id.encode("utf-8")).hexdigest()[:24]
  for pid in parent_sids:
   for cand in (f"{pid}:agent:{digest}", f"{pid}:agent:{session_id}"):
    if cand not in scoped_targets:
     scoped_targets.append(cand)
 if intake is not None and hasattr(intake, "clear_escalation"):
  for tgt_sid in scoped_targets:
   intake.clear_escalation(project, tgt_sid)
   if tgt_sid != session_id:
    child = load_streak(project, tgt_sid)
    if child.get("escalated") or child.get("consecutiveFailures"):
     child.update({"escalated": False, "consecutiveFailures": 0, "editedSinceLastPass": False, "failures": [], "clearedByReplanAt": now, "lastRca": cleaned_rca})
     _save_streak(project, tgt_sid, child)
  if cascade:
   for active_sid in _active_escalated_sessions(project):
    if _matches_lineage(active_sid, session_id, "") or any(_matches_lineage(active_sid, session_id, pid) for pid in parent_sids):
     intake.clear_escalation(project, active_sid)
     if active_sid not in scoped_targets:
      child = load_streak(project, active_sid)
      child.update({"escalated": False, "consecutiveFailures": 0, "editedSinceLastPass": False, "failures": [], "clearedByReplanAt": now, "lastRca": cleaned_rca})
      _save_streak(project, active_sid, child)
 _update_plan_note(str(plan_task or "").strip(), cleaned_rca)
 return state
def _discover_project_root(start: Path | None = None) -> Path:
 here = (start or Path.cwd()).resolve()
 for candidate in (here, *here.parents):
  if (
   (candidate / ".chaos-engine").is_dir()
   or (candidate / ".chaos-engine-state").is_dir()
   or (candidate / ".git").exists()
  ):
   return candidate
 return here
def _active_escalated_sessions(project: Path) -> list[str]:
 found: list[str] = []
 sdir = _state_dir(project)
 intake_dir = sdir / "architect-intake"
 if intake_dir.is_dir():
  for path in sorted(intake_dir.glob("*.escalation.json")):
   try:
    payload = json.loads(path.read_text(encoding="utf-8"))
   except (OSError, UnicodeError, json.JSONDecodeError):
    continue
   if isinstance(payload, dict) and payload.get("active", True):
    sid = str(payload.get("sessionId") or "").strip()
    if sid and sid not in found:
     found.append(sid)
 refl_dir = sdir / "reflection"
 if refl_dir.is_dir():
  for path in sorted(refl_dir.glob("*.patch-streak.json")):
   try:
    payload = json.loads(path.read_text(encoding="utf-8"))
   except (OSError, UnicodeError, json.JSONDecodeError):
    continue
   if isinstance(payload, dict) and payload.get("escalated"):
    sid = str(payload.get("sessionId") or "").strip()
    if sid and sid not in found:
     found.append(sid)
 return found
def main(argv: list[str] | None = None, *, installed_root: Path | None = None) -> int:
 parser = argparse.ArgumentParser(prog="tool.py architect", description=__doc__)
 sub = parser.add_subparsers(dest="subcommand")
 intake_p = sub.add_parser("intake", help="Step back, score, and frame an ambiguous ask before planning")
 intake_p.add_argument("prompt", help="Raw user request or thoughts")
 intake_p.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON ce-expert-reframe/v1 packet")
 replan = sub.add_parser("replan", help="Record RCA and clear an active two-strike escalation")
 replan.add_argument("--rca", required=True, help="Root-cause summary before resuming edits")
 replan.add_argument("--plan", default="", help="Optional plan task id to annotate")
 replan.add_argument("--session", default="", help="Session id (defaults to active escalated sessions)")
 replan.add_argument("--project", type=Path, default=None, help="Project root")
 replan.add_argument("--retrieved", nargs="*", default=[], help="Retrieved Graphify/MemPalace/Memory refs")
 args = parser.parse_args(argv)
 if args.subcommand == "intake":
  intake_mod = _architect_intake()
  pkt = intake_mod.build_expert_reframe_packet(args.prompt)
  if args.as_json:
   print(json.dumps(pkt, indent=2, sort_keys=True))
  else:
   print(f"Tier: {pkt['tier']} (score={pkt['score']}, intakeRequired={pkt['intakeRequired']})")
   for step in pkt["pipeline"]:
    print(f"  {step}")
  return 0
 if args.subcommand != "replan":
  parser.print_help(sys.stderr)
  return 2
 if not str(args.rca or "").strip():
  print("architect replan: --rca must not be empty", file=sys.stderr)
  return 2
 default_start = (
  installed_root.parent
  if installed_root is not None and installed_root.name in {".chaos-engine", "harness"}
  else Path.cwd()
 )
 project = args.project.resolve() if args.project is not None else _discover_project_root(default_start)
 up = _sibling_module("user_paths.py", "_ce_arch_esc_user_paths")
 projects = [project]
 if args.project is None:
  cwd_root = _discover_project_root(Path.cwd())
  if cwd_root != project and ((cwd_root / ".chaos-engine-state").is_dir() or (cwd_root / ".git").is_file() or _state_dir(cwd_root).is_dir()):
   projects.append(cwd_root)
 explicit_arg = str(args.session or "").strip()
 if up is not None and hasattr(up, "resolve_env_session_id"):
  explicit_sid = up.resolve_env_session_id(explicit_arg)
 else:
  explicit_sid = explicit_arg
  if not explicit_sid:
   for _key in ("CHAOS_ENGINE_SESSION_ID", "CODEX_THREAD_ID", "OPENCODE_SESSION_ID", "ANTIGRAVITY_CONVERSATION_ID", "CLAUDE_SESSION_ID", "CURSOR_CONVERSATION_ID", "GROK_SESSION_ID"):
    _val = str(os.environ.get(_key) or "").strip()
    if _val:
     explicit_sid = _val
     break
   if not explicit_sid:
    _res = str(os.environ.get("CHAOS_ENGINE_RESOLVED_IDENTITY") or "").strip()
    if ":" in _res:
     _t, _, _s = _res.partition(":")
     if _t.strip().casefold() != "none" and _s.strip():
      explicit_sid = _s.strip()
    elif _res and _res.casefold() != "none":
     explicit_sid = _res
 plan_entries: list[tuple[Path, list[str]]] = []
 unmatched_active: list[str] = []
 for proj in projects:
  active = _active_escalated_sessions(proj)
  if explicit_sid:
   parent_sids = _lineage_parent_ids(proj, explicit_sid)
   matched = [s for s in active if _matches_lineage(s, explicit_sid, "") or any(_matches_lineage(s, explicit_sid, pid) for pid in parent_sids)]
   if not explicit_arg and not matched and active:
    unmatched_active.extend(s for s in active if s not in unmatched_active)
    continue
   sessions = list(dict.fromkeys([explicit_sid, *matched])) if (matched or explicit_arg) else []
  else:
   sessions = list(dict.fromkeys(active))
  if sessions:
   plan_entries.append((proj, sessions))
 if not plan_entries and unmatched_active:
  print(f"architect replan: session {explicit_sid!r} has no verified lineage to active escalated session(s): {', '.join(unmatched_active)}. Pass --session <id> or set CHAOS_ENGINE_PARENT_SESSION_ID.", file=sys.stderr)
  return 2
 if not plan_entries:
  plan_entries.append((project, [explicit_sid] if explicit_sid else ["session"]))
 cleared: list[str] = []
 last_state: dict = {}
 for proj, sessions in plan_entries:
  for sid in sessions:
   last_state = record_replan(proj, sid, rca=args.rca, plan_task=args.plan, retrieved=list(args.retrieved or []), cascade=(not explicit_sid or sid == explicit_sid))
   if sid not in cleared:
    cleared.append(sid)
 print(json.dumps({"ok": True, "clearedSessions": cleared, "state": last_state}, sort_keys=True))
 return 0
if __name__ == "__main__":
 raise SystemExit(main())
