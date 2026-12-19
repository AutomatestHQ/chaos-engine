#!/usr/bin/env python3
"""ce-plan/v1 model. Status lives in task-ledger plan-step rows. No network.

When file mtime is unavailable, freshness compares recordedAt.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Mapping
from pathlib import Path

_DIR = str(Path(__file__).resolve().parent)
if _DIR not in sys.path:
    sys.path.insert(0, _DIR)

import atomic_io  # noqa: E402
import task_ledger  # noqa: E402
import user_paths  # noqa: E402

def _ce_load_module(module_name: str, path, *, cache: bool = False, check_mtime: bool = False):
    try:
        from hooks import _part_loader
    except ImportError:
        _r = str(Path(__file__).resolve().parents[1])
        if _r not in sys.path:
            sys.path.insert(0, _r)
        from hooks import _part_loader
    return _part_loader.load_module(module_name, path, cache=cache, check_mtime=check_mtime)


SCHEMA = "ce-plan/v1"
MAX_STEPS = 100
TEXT_CAP = 500
STATUSES = ("pending", "in_progress", "done", "failed", "skipped", "blocked")
TERMINAL_STATUSES = frozenset({"done", "failed", "skipped", "blocked"})
EVIDENCE_KINDS = ("test", "command", "diff", "commit", "pr", "ci", "screenshot", "recording", "url", "review")
FILE_EVIDENCE = frozenset({"test", "command", "diff", "screenshot", "recording"})
CHANGE_EVIDENCE = frozenset({"commit", "pr", "diff"})
ID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_.-]{0,63}$")
CHECKBOX = re.compile(r"^[-*]\s+\[([ xX])\]\s+(.*)$")
EXIT_LINE = re.compile(r"^exit(?:\s*[:=]\s*|\s+)(\d+)\s*$", re.IGNORECASE)
_THREE = {
    "pending": "pending",
    "in_progress": "inProgress",
    "done": "completed",
    "failed": "pending",
    "skipped": "completed",
    "blocked": "pending",
}
_ACP = {
    "pending": "pending",
    "in_progress": "in_progress",
    "done": "completed",
    "failed": "pending",
    "skipped": "completed",
    "blocked": "pending",
}
HOST_STATUS = {
    "openbot": _THREE,
    "codex": _THREE,
    "acp": _ACP,
    "claude": _ACP,
    "opencode": _ACP,
    "gemini": _ACP,
}
_IN_STATUS = {
    "pending": "pending",
    "todo": "pending",
    "not_started": "pending",
    "notstarted": "pending",
    "open": "pending",
    "inprogress": "in_progress",
    "in_progress": "in_progress",
    "in-progress": "in_progress",
    "active": "in_progress",
    "running": "in_progress",
    "working": "in_progress",
    "completed": "done",
    "complete": "done",
    "done": "done",
    "finished": "done",
    "failed": "failed",
    "skipped": "skipped",
    "cancelled": "skipped",
    "canceled": "skipped",
    "blocked": "blocked",
}
ACTIVE_SESSION_FILE = ".active-session.json"
SESSIONS_DIR = ".sessions"
TERMINALS_DIR = ".terminals"
STALE_BINDING_SECONDS = 43200.0


class PlanError(ValueError):
    def __init__(self, errors: list[str]):
        self.errors = list(errors)
        super().__init__("; ".join(self.errors))


def collapse(text: object, *, cap: int = TEXT_CAP) -> str:
    flat = " ".join(str(text or "").split())
    if len(flat) <= cap:
        return flat
    return flat[:cap]


def plan_path(task: str) -> Path:
    if not task_ledger.NAME_RE.match(task):
        raise PlanError([f"invalid task name: {task!r}"])
    return task_ledger.tasks_root() / f"{task}.plan.json"


def progress(plan: dict) -> tuple[int, int]:
    steps = plan.get("steps") or []
    return sum(1 for step in steps if step.get("status") == "done"), len(steps)


def host_status(status: str, family: str) -> str:
    table = HOST_STATUS.get(family)
    if table is None:
        raise PlanError([f"unknown host family: {family}"])
    mapped = table.get(status)
    if mapped is None:
        raise PlanError([f"unknown status: {status}"])
    return mapped


def _strings(value: object, label: str, errors: list[str]) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        errors.append(f"{label} must be a list of strings")
        return []
    return [collapse(item) for item in value]


def _canonical_evidence(item: object, step_id: str, errors: list[str]) -> dict | None:
    if not isinstance(item, dict):
        errors.append(f"evidence entry must be an object: {step_id}")
        return None
    kind = str(item.get("kind") or "")
    ref = str(item.get("ref") or "").strip()
    if kind not in EVIDENCE_KINDS:
        errors.append(f"unknown evidence kind: {kind or 'empty'}")
        return None
    if not ref:
        errors.append(f"evidence ref empty: {step_id}")
        return None
    built: dict = {"kind": kind, "ref": ref}
    digest = item.get("sha256")
    if digest:
        if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            errors.append(f"evidence sha256 invalid: {step_id}")
        else:
            built["sha256"] = digest
    if "exit" in item and item.get("exit") is not None:
        code = item.get("exit")
        if isinstance(code, bool) or not isinstance(code, int):
            errors.append(f"evidence exit invalid: {step_id}")
        else:
            built["exit"] = code
    summary = collapse(item.get("summary"))
    if summary:
        built["summary"] = summary
    recorded = item.get("recordedAt")
    if isinstance(recorded, str) and recorded.strip():
        built["recordedAt"] = recorded.strip()
    head = item.get("headSha")
    if isinstance(head, str) and head.strip():
        built["headSha"] = head.strip()
    return built


def _canonical_step(raw: dict, index: int, errors: list[str]) -> dict:
    step_id = str(raw.get("id") or f"s{index}")
    if not ID_RE.match(step_id):
        errors.append(f"invalid step id: {step_id!r}")
    title = collapse(raw.get("title"))
    if not title:
        errors.append(f"empty title: {step_id}")
    status = str(raw.get("status") or "pending")
    if status not in STATUSES:
        errors.append(f"unknown status: {status}")
    verify_raw = raw.get("verify") or []
    verify: list[dict] = []
    if not isinstance(verify_raw, list):
        errors.append(f"verify must be a list: {step_id}")
    else:
        for item in verify_raw:
            if not isinstance(item, dict) or not str(item.get("kind") or "").strip() or not str(item.get("spec") or "").strip():
                errors.append(f"verify entry needs kind and spec: {step_id}")
                continue
            verify.append({"kind": collapse(item.get("kind")), "spec": collapse(item.get("spec"))})
    evidence_raw = raw.get("evidence") or []
    evidence: list[dict] = []
    if not isinstance(evidence_raw, list):
        errors.append(f"evidence must be a list: {step_id}")
    else:
        for item in evidence_raw:
            built = _canonical_evidence(item, step_id, errors)
            if built is not None:
                evidence.append(built)
    out = {
        "id": step_id,
        "title": title,
        "activeText": collapse(raw.get("activeText")),
        "intent": collapse(raw.get("intent")),
        "tools": _strings(raw.get("tools"), f"tools {step_id}", errors),
        "files": _strings(raw.get("files"), f"files {step_id}", errors),
        "dependsOn": _strings(raw.get("dependsOn"), f"dependsOn {step_id}", errors),
        "verify": verify,
        "status": status if status in STATUSES else "pending",
        "evidence": evidence,
        "note": collapse(raw.get("note")),
    }
    for ts_key in ("startedAt", "createdAt", "completedAt"):
        ts_val = raw.get(ts_key)
        if isinstance(ts_val, (int, float)) and not isinstance(ts_val, bool):
            out[ts_key] = float(ts_val)
    return out


def _graph_errors(steps: list[dict]) -> list[str]:
    errors: list[str] = []
    ids = [step["id"] for step in steps]
    seen: set[str] = set()
    for step_id in ids:
        if step_id in seen:
            errors.append(f"duplicate step id: {step_id}")
        seen.add(step_id)
    known = set(ids)
    for step in steps:
        for dep in step["dependsOn"]:
            if dep not in known:
                errors.append(f"dependsOn missing: {dep}")
    graph = {step["id"]: [dep for dep in step["dependsOn"] if dep in known] for step in steps}
    color: dict[str, int] = {}
    cyclic: list[str] = []

    def visit(node: str) -> None:
        color[node] = 1
        for dep in graph.get(node, []):
            state = color.get(dep, 0)
            if state == 0:
                visit(dep)
            elif state == 1:
                cyclic.append(node)
        color[node] = 2

    for step_id in ids:
        if step_id not in color and step_id in graph:
            visit(step_id)
    if cyclic:
        errors.append("dependsOn cycle: " + ", ".join(dict.fromkeys(cyclic)))
    return errors


def normalize(data: dict) -> dict:
    """Canonical plan, or PlanError with one message per defect."""
    if not isinstance(data, dict):
        raise PlanError(["plan must be an object"])
    errors: list[str] = []
    if data.get("schema") != SCHEMA:
        errors.append(f"schema must be {SCHEMA}")
    task = str(data.get("task") or "")
    if not task_ledger.NAME_RE.match(task):
        errors.append(f"invalid task name: {task!r}")
    revision = data.get("revision", 1)
    if isinstance(revision, bool) or not isinstance(revision, int) or revision < 1:
        errors.append("revision must be an integer >= 1")
        revision = 1
    approval_raw = data.get("approval")
    if not isinstance(approval_raw, dict):
        errors.append("approval must be an object")
        approval_raw = {}
    state = str(approval_raw.get("state") or "awaiting")
    if state not in {"awaiting", "approved", "stopped"}:
        errors.append(f"unknown approval state: {state}")
        state = "awaiting"
    approval_revision = approval_raw.get("revision", 0)
    if isinstance(approval_revision, bool) or not isinstance(approval_revision, int) or approval_revision < 0:
        errors.append("approval revision must be an integer >= 0")
        approval_revision = 0
    comments: list[dict] = []
    comments_raw = approval_raw.get("comments") or []
    if not isinstance(comments_raw, list):
        errors.append("approval comments must be a list")
    else:
        for item in comments_raw:
            if not isinstance(item, dict) or not str(item.get("step") or "").strip() or not str(item.get("text") or "").strip():
                errors.append("approval comment needs step and text")
                continue
            comments.append({"step": str(item["step"]), "text": collapse(item.get("text"))})
    steps: list[dict] = []
    steps_raw = data.get("steps")
    if not isinstance(steps_raw, list):
        errors.append("steps must be a list")
    else:
        if len(steps_raw) > MAX_STEPS:
            errors.append(f"too many steps: {len(steps_raw)} > {MAX_STEPS}")
        if not steps_raw:
            errors.append("plan has no steps")
        for index, raw in enumerate(steps_raw, start=1):
            if not isinstance(raw, dict):
                errors.append(f"step must be an object: {index}")
                continue
            steps.append(_canonical_step(raw, index, errors))
    errors.extend(_graph_errors(steps))
    if errors:
        raise PlanError(errors)
    walkthrough = data.get("walkthrough")
    plan_out = {
        "schema": SCHEMA,
        "task": task,
        "goal": collapse(data.get("goal")),
        "explanation": collapse(data.get("explanation")),
        "revision": int(revision),
        "approval": {
            "required": bool(approval_raw.get("required")),
            "state": state,
            "revision": int(approval_revision),
            "by": collapse(approval_raw.get("by")),
            "at": str(approval_raw.get("at") or ""),
            "ref": collapse(approval_raw.get("ref")),
            "comments": comments,
        },
        "steps": steps,
        "walkthrough": None if walkthrough is None else str(walkthrough),
    }
    for ts_key in ("startedAt", "createdAt", "completedAt"):
        ts_val = data.get(ts_key)
        if isinstance(ts_val, (int, float)) and not isinstance(ts_val, bool):
            plan_out[ts_key] = float(ts_val)
    return plan_out


def validate(data: dict) -> list[str]:
    try:
        normalize(data)
    except PlanError as exc:
        return list(exc.errors)
    return []


def blank_step(step_id: str, title: str, status: str = "pending") -> dict:
    return {
        "id": step_id,
        "title": collapse(title),
        "activeText": "",
        "intent": "",
        "tools": [],
        "files": [],
        "dependsOn": [],
        "verify": [],
        "status": status,
        "evidence": [],
        "note": "",
    }


def parse_markdown(text: str) -> tuple[str, list[dict]]:
    explanation: list[str] = []
    steps: list[dict] = []
    started = False
    for raw in text.splitlines():
        match = CHECKBOX.match(raw.strip())
        if match:
            started = True
            status = "done" if match.group(1).lower() == "x" else "pending"
            steps.append(blank_step(f"s{len(steps) + 1}", match.group(2), status))
            continue
        if not started and raw.strip():
            explanation.append(raw.strip())
    return collapse(" ".join(explanation)), steps


def _approval_for(required: bool, now: float | None = None) -> dict:
    moment = time.time() if now is None else now
    return {
        "required": required,
        "state": "awaiting" if required else "approved",
        "revision": 0 if required else 1,
        "by": "" if required else "owner",
        "at": "" if required else _iso(moment),
        "ref": "",
        "comments": [],
    }


def fresh_plan(
    task: str,
    steps: list[dict],
    *,
    goal: str = "",
    explanation: str = "",
    triage: str = "",
    now: float | None = None,
) -> dict:
    required = triage.strip().casefold() == "public-contract" or len(steps) >= 3
    stamp = time.time() if now is None else float(now)
    return normalize(
        {
            "schema": SCHEMA,
            "task": task,
            "goal": goal,
            "explanation": explanation,
            "revision": 1,
            "createdAt": round(stamp, 3),
            "startedAt": round(stamp, 3),
            "approval": _approval_for(required, now),
            "steps": steps,
            "walkthrough": None,
        }
    )


def read_raw(task: str) -> dict | None:
    path = plan_path(task)
    if not path.is_file() and not os.environ.get("CHAOS_ENGINE_TASKS_DIR", "").strip():
        rdir = _repo_tasks_dir_from_cwd()
        if rdir is not None and (rdir / f"{task}.plan.json").is_file():
            path = rdir / f"{task}.plan.json"
    if not path.is_file():
        return None
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise PlanError(["plan must be an object"])
    return payload


def _sticky_checklist_enabled(root: Path) -> bool:
    raw = os.environ.get("CHAOS_ENGINE_STICKY_CHECKLIST")
    if raw is not None and raw.strip() != "":
        token = raw.strip().casefold()
        if token in {"0", "false", "no", "off"}:
            return False
        if token in {"1", "true", "yes", "on"}:
            return True
    path = root / ".chaos-engine.toml"
    if path.is_file():
        import tomllib

        with path.open("rb") as handle:
            document = tomllib.load(handle)
        plan = document.get("plan") if isinstance(document, dict) else None
        if isinstance(plan, dict) and plan.get("sticky_checklist") is False:
            return False
    return True


def _atomic_text(path: Path, text: str) -> None:
    atomic_io.atomic_write_text(path, text)


def _repo_tasks_dir_from_cwd() -> Path | None:
    try:
        cur = Path.cwd().resolve()
    except OSError:
        return None
    for cand in (cur, *cur.parents):
        tasks_dir = _state_dir_for(cand) / "tasks"
        if (
            (tasks_dir / ACTIVE_SESSION_FILE).is_file()
            or (tasks_dir / SESSIONS_DIR).is_dir()
            or (tasks_dir / TERMINALS_DIR).is_dir()
        ):
            return tasks_dir
        if (cand / ".chaos-engine").is_dir() or (cand / ".chaos-engine-state").is_dir() or (cand / ".git").exists():
            return tasks_dir
    return None


def _state_dir_for(base: Path) -> Path:
    return user_paths.workspace_state_dir(base)


def _active_tasks_dir(*, root: Path | None = None) -> Path:
    override = os.environ.get("CHAOS_ENGINE_TASKS_DIR", "").strip()
    if override:
        return Path(override)
    if root is not None:
        return _state_dir_for(Path(root)) / "tasks"
    repo_tasks = _repo_tasks_dir_from_cwd()
    if repo_tasks is not None:
        return repo_tasks
    return task_ledger.tasks_root()


def _candidate_tasks_dirs(*, root: Path | None = None) -> list[Path]:
    dirs = [_active_tasks_dir(root=root)]
    if root is not None and not os.environ.get("CHAOS_ENGINE_TASKS_DIR", "").strip():
        fb = task_ledger.tasks_root()
        if fb not in dirs:
            dirs.append(fb)
    return dirs


def _sticky_mod():
    import plan_sticky

    return plan_sticky


def _read_json_dict(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return doc if isinstance(doc, dict) else {}


def _safe_session_token(session_id: str) -> str:
    clean = str(session_id or "").strip()
    if not clean:
        return ""
    slug = re.sub(r"[^A-Za-z0-9_.-]+", "_", clean)[:48].strip("._-") or "s"
    digest = hashlib.sha1(clean.encode("utf-8")).hexdigest()[:12]
    return f"{slug}-{digest}"


def _terminal_key_hash(terminal_key: str) -> str:
    clean = str(terminal_key or "").strip()
    return hashlib.sha1(clean.encode("utf-8")).hexdigest()[:16] if clean else ""


def current_terminal_key(root: Path | None = None, environ: Mapping[str, str] | None = None) -> str:
    try:
        import plan_pane

        return plan_pane._window_key(os.environ if environ is None else environ, root)
    except Exception:
        return ""


def active_session_path(*, root: Path | None = None) -> Path:
    """Path to `.active-session.json` in CHAOS_ENGINE_TASKS_DIR or repo-local tasks."""
    return _active_tasks_dir(root=root) / ACTIVE_SESSION_FILE


def session_record_path(session_id: str, *, root: Path | None = None) -> Path:
    return _active_tasks_dir(root=root) / SESSIONS_DIR / f"{_safe_session_token(session_id)}.json"


def terminal_record_path(terminal_key: str, *, root: Path | None = None) -> Path:
    return _active_tasks_dir(root=root) / TERMINALS_DIR / f"{_terminal_key_hash(terminal_key)}.json"


def _resolve_projection_base(root: Path | None) -> Path:
    if root is not None:
        return Path(root)
    cwd = Path.cwd()
    override = os.environ.get("CHAOS_ENGINE_TASKS_DIR", "").strip()
    if override:
        ov = Path(override)
        if ov.parent.name == ".chaos-engine-state":
            return ov.parent.parent
        try:
            cwd_res, ov_res = cwd.resolve(), ov.resolve()
            if (cwd_res / "harness" / "tool.py").is_file() and not ov_res.is_relative_to(cwd_res):
                return ov.parent if ov.name == "tasks" else ov
        except OSError:
            pass
    return cwd


def _record_fresh_ts(doc: dict, *, now: float | None = None, ttl: float = STALE_BINDING_SECONDS) -> bool:
    if not doc:
        return False
    ts = doc.get("updatedAt") if doc.get("updatedAt") is not None else doc.get("startedAt")
    if not isinstance(ts, (int, float)) or isinstance(ts, bool) or ts <= 0:
        return True
    cur = time.time() if now is None else float(now)
    if (cur >= 1_000_000_000) != (float(ts) >= 1_000_000_000):
        return True
    return (cur - float(ts)) <= ttl


def _record_fresh(doc: dict, *, now: float | None = None, ttl: float = STALE_BINDING_SECONDS) -> bool:
    return _sticky_mod().record_is_live(doc, now=now, ttl=ttl, fresh_fn=_record_fresh_ts)


def _overlay_rows(plan: dict, rows) -> dict:
    projected = copy.deepcopy(plan)
    latest: dict[str, dict] = {}
    for row in rows:
        if row.get("kind") == "plan-reset":
            latest.clear()
        elif row.get("kind") == "plan-step" and row.get("step"):
            latest[str(row["step"])] = row
    for step in projected.get("steps") or []:
        if isinstance(step, dict) and (row := latest.get(str(step.get("id")))):
            if row.get("status") in STATUSES:
                step["status"] = row["status"]
            if isinstance(row.get("evidence"), list):
                step["evidence"] = row["evidence"]
            if "note" in row:
                step["note"] = row["note"]
            if row.get("activeText"):
                step["activeText"] = row["activeText"]
    return projected


def _load_from_dir(task: str, tasks_dir: Path | None = None) -> dict | None:
    clean = str(task or "").strip()
    if not clean or not task_ledger.NAME_RE.match(clean):
        return None
    if tasks_dir is None:
        return load(clean)
    pfile, lfile = Path(tasks_dir) / f"{clean}.plan.json", Path(tasks_dir) / f"{clean}.jsonl"
    if not pfile.is_file():
        return None
    payload = json.loads(pfile.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise PlanError(["plan must be an object"])
    rows: list[dict] = []
    if lfile.is_file():
        for raw_ln in lfile.read_text(encoding="utf-8", errors="replace").splitlines():
            if raw_ln.strip():
                try:
                    if isinstance(r := json.loads(raw_ln), dict):
                        rows.append(r)
                except json.JSONDecodeError:
                    pass
    return normalize(_overlay_rows(payload, rows))


def _plan_has_open_steps(task: str, *, root: Path | None = None) -> bool:
    clean = str(task or "").strip()
    if not clean or not task_ledger.NAME_RE.match(clean):
        return False
    loaded = None
    try:
        loaded = _load_from_dir(clean)
    except (OSError, PlanError):
        loaded = None
    if loaded is None and root is not None and not os.environ.get("CHAOS_ENGINE_TASKS_DIR", "").strip():
        local_dir = _state_dir_for(Path(root)) / "tasks"
        try:
            loaded = _load_from_dir(clean, local_dir)
        except (OSError, PlanError):
            loaded = None
    if not isinstance(loaded, dict):
        return False
    return any(isinstance(s, dict) and s.get("status") not in TERMINAL_STATUSES for s in (loaded.get("steps") or []))


def _live_terminal_docs(tdir: Path, *, now: float | None = None, root: Path | None = None) -> list[dict]:
    term_dir = tdir / TERMINALS_DIR
    if not term_dir.is_dir():
        return []
    out: list[dict] = []
    for tf in term_dir.glob("*.json"):
        doc = _read_json_dict(tf)
        if doc and str(doc.get("terminalKey") or "").strip() and _record_fresh(doc, now=now) and _doc_matches_root(doc, tdir, root):
            out.append(doc)
    return out


def _prune_stale_registries(tdir: Path, *, root: Path | None = None, now: float | None = None) -> None:
    sticky = _sticky_mod()
    for sub in (SESSIONS_DIR, TERMINALS_DIR):
        d = tdir / sub
        if not d.is_dir():
            continue
        for fp in d.glob("*.json"):
            doc = _read_json_dict(fp)
            if not doc:
                continue
            dead_pid = isinstance(doc.get("pid"), int) and not isinstance(doc.get("pid"), bool) and doc["pid"] > 0 and not sticky.record_is_live(doc, now=now, fresh_fn=lambda *_a, **_k: True)
            if not dead_pid and root is not None and not _doc_matches_root(doc, tdir, root):
                continue
            if dead_pid or (not _record_fresh(doc, now=now) and (not (rtask := str(doc.get("task") or "").strip()) or not _plan_has_open_steps(rtask, root=root) or not _record_fresh(doc, now=now, ttl=STALE_BINDING_SECONDS * 4))):
                try:
                    fp.unlink(missing_ok=True)
                except OSError:
                    pass


def unwrap_session_id(session_id: object) -> str:
    clean = str(session_id or "").strip()
    return clean.split("__agent__", 1)[0].strip() if "__agent__" in clean else clean


def _scope_ids(session_id: str, terminal_key: str, root: Path | None) -> tuple[str, str, str, str]:
    explicit_sid = unwrap_session_id(session_id)
    explicit_tkey = str(terminal_key or "").strip()
    sid = explicit_sid or ("" if explicit_tkey else unwrap_session_id(user_paths.resolve_env_session_id()))
    tkey = explicit_tkey or current_terminal_key(root)
    return explicit_sid, explicit_tkey, sid, tkey


def has_foreign_terminal_binding(
    task: str = "",
    *,
    root: Path | None = None,
    terminal_key: str = "",
    session_id: str = "",
) -> bool:
    """True if another distinct live terminal or session currently binds an open non-terminal plan."""
    _, _, sid, tkey = _scope_ids(session_id, terminal_key, root)
    for tdir in _candidate_tasks_dirs(root=root):
        _prune_stale_registries(tdir, root=root)
        docs = list(_live_terminal_docs(tdir, root=root))
        if (sdir := tdir / SESSIONS_DIR).is_dir():
            docs.extend(d for sf in sdir.glob("*.json") if (d := _read_json_dict(sf)) and _record_fresh(d) and _doc_matches_root(d, tdir, root))
        for doc in docs:
            if not _doc_matches_root(doc, tdir, root):
                continue
            rtkey = str(doc.get("terminalKey") or "").strip()
            rsid = str(doc.get("sessionId") or "").strip()
            rtask = str(doc.get("task") or "").strip()
            if not rtask or (not rtkey and not rsid):
                continue
            if tkey and rtkey and rtkey == tkey and (not sid or not rsid or rsid == sid):
                continue
            if sid and rsid and rsid == sid:
                continue
            if task and rtask != task:
                continue
            if _plan_has_open_steps(rtask, root=root):
                return True
    return False


def foreign_bound_tasks(
    *,
    root: Path | None = None,
    session_id: str = "",
    terminal_key: str = "",
) -> set[str]:
    """Return plan task names bound exclusively to other sessions or other terminals."""
    _, _, sid, tkey = _scope_ids(session_id, terminal_key, root)
    foreign: set[str] = set()
    own: set[str] = set()
    for tdir in _candidate_tasks_dirs(root=root):
        live_tdocs = _live_terminal_docs(tdir, root=root)
        ambiguous_headless = not sid and not tkey and len({str(d.get("terminalKey")).strip() for d in live_tdocs if str(d.get("terminalKey") or "").strip()}) >= 1
        sdir = tdir / SESSIONS_DIR
        if sdir.is_dir():
            for sf in sdir.glob("*.json"):
                doc = _read_json_dict(sf)
                if not _record_fresh(doc) or not _doc_matches_root(doc, tdir, root):
                    continue
                rsid = str(doc.get("sessionId") or "").strip()
                rtkey = str(doc.get("terminalKey") or "").strip()
                rtask = str(doc.get("task") or "").strip()
                if not rtask:
                    continue
                if sid and rsid == sid:
                    own.add(rtask)
                elif sid and rsid and rsid != sid:
                    foreign.add(rtask)
                elif not sid and tkey and rtkey:
                    (own if rtkey == tkey else foreign).add(rtask)
                elif ambiguous_headless and rtkey:
                    foreign.add(rtask)
        for doc in live_tdocs:
            rsid = str(doc.get("sessionId") or "").strip()
            rtkey = str(doc.get("terminalKey") or "").strip()
            rtask = str(doc.get("task") or "").strip()
            if not rtask:
                continue
            if ambiguous_headless:
                foreign.add(rtask)
            elif (sid and rsid == sid) or (not sid and tkey and rtkey == tkey):
                own.add(rtask)
            elif tkey and rtkey and rtkey != tkey and (not sid or rsid != sid):
                foreign.add(rtask)
            elif sid and rsid and rsid != sid:
                foreign.add(rtask)
    return foreign - own


def active_state_mtime_ns(*, root: Path | None = None, session_id: str = "", terminal_key: str = "") -> int:
    """Newest mtime_ns across .active-session.json and scoped session/terminal pointer files."""
    tdir = _active_tasks_dir(root=root)
    _, _, sid, tkey = _scope_ids(session_id, terminal_key, root)
    paths = [tdir / ACTIVE_SESSION_FILE, tdir / SESSIONS_DIR, tdir / TERMINALS_DIR]
    if sid:
        paths.append(tdir / SESSIONS_DIR / f"{_safe_session_token(sid)}.json")
    if tkey:
        paths.append(tdir / TERMINALS_DIR / f"{_terminal_key_hash(tkey)}.json")
    best = 0
    for p in paths:
        try:
            ns = p.stat().st_mtime_ns
            if ns > best:
                best = ns
        except OSError: continue
    return best


def _doc_matches_root(doc: dict, tdir: Path, root: Path | None) -> bool:
    if root is None or not doc:
        return True
    sticky = _sticky_mod()
    rec_root = str(doc.get("projectRoot") or "").strip()
    if rec_root and rec_root != sticky.normalize_project_root(root):
        return False
    dtask = str(doc.get("task") or "").strip()
    return not dtask or sticky.plan_matches_root(tdir, dtask, root)


def read_active_session(*, root: Path | None = None, session_id: str = "", terminal_key: str = "") -> dict | None:
    """Return the active-session pointer dict scoped to *session_id* / *terminal_key*, or None."""
    _, explicit_tkey, sid, tkey = _scope_ids(session_id, terminal_key, root)
    for tdir in _candidate_tasks_dirs(root=root):
        if sid:
            sdoc = _read_json_dict(tdir / SESSIONS_DIR / f"{_safe_session_token(sid)}.json")
            if sdoc and "sessionId" in sdoc and _record_fresh(sdoc) and _doc_matches_root(sdoc, tdir, root):
                if not sdoc.get("task"):
                    stkey = str(sdoc.get("terminalKey") or explicit_tkey).strip()
                    if stkey:
                        tdoc = _read_json_dict(tdir / TERMINALS_DIR / f"{_terminal_key_hash(stkey)}.json")
                        if _record_fresh(tdoc) and _doc_matches_root(tdoc, tdir, root) and tdoc.get("sessionId") == sid and tdoc.get("task"):
                            sdoc = {**sdoc, "task": tdoc["task"]}
                return sdoc
        if tkey:
            tdoc = _read_json_dict(tdir / TERMINALS_DIR / f"{_terminal_key_hash(tkey)}.json")
            if tdoc and ("sessionId" in tdoc or "terminalKey" in tdoc) and _record_fresh(tdoc) and _doc_matches_root(tdoc, tdir, root):
                tsid = str(tdoc.get("sessionId") or "").strip()
                if not (sid and tsid and tsid != sid):
                    if tsid:
                        sdoc = _read_json_dict(tdir / SESSIONS_DIR / f"{_safe_session_token(tsid)}.json")
                        if _record_fresh(sdoc) and _doc_matches_root(sdoc, tdir, root) and sdoc.get("sessionId") == tsid and float(sdoc.get("updatedAt") or 0) >= float(tdoc.get("updatedAt") or 0):
                            tdoc = {**tdoc, "task": sdoc.get("task", tdoc.get("task", ""))}
                    if "sessionId" not in tdoc:
                        tdoc = {**tdoc, "sessionId": tsid}
                    return tdoc
        adoc = _read_json_dict(tdir / ACTIVE_SESSION_FILE)
        if adoc and "sessionId" in adoc and _record_fresh(adoc) and _doc_matches_root(adoc, tdir, root):
            asid = str(adoc.get("sessionId") or "").strip()
            atkey = str(adoc.get("terminalKey") or "").strip()
            live_tdocs = _live_terminal_docs(tdir, root=root)
            has_registries = bool(live_tdocs) or ((sdir := tdir / SESSIONS_DIR).is_dir() and any(_record_fresh(sd) and _doc_matches_root(sd, tdir, root) for sf in sdir.glob("*.json") if (sd := _read_json_dict(sf))))
            if not sid and not tkey and live_tdocs:
                continue
            if sid and asid != sid and (has_registries or atkey or not asid):
                continue
            if not sid and tkey and ((atkey and atkey != tkey) or (not atkey and has_registries)):
                continue
            if sid and explicit_tkey and atkey and atkey != explicit_tkey:
                continue
            return adoc
    return None


def begin_session(session_id: str, *, root: Path | None = None, terminal_key: str = "", now: float | None = None) -> dict:
    """Start a fresh top-level session scoped to its terminal tab without clobbering other active tabs."""
    raw_sid = str(session_id or "").strip()
    if "__agent__" in raw_sid:
        return read_active_session(root=root, session_id=unwrap_session_id(raw_sid), terminal_key=terminal_key) or {}
    sid = unwrap_session_id(raw_sid)
    tkey = str(terminal_key or "").strip() or current_terminal_key(root)
    ts = round(time.time() if now is None else float(now), 3)
    _prune_stale_registries(_active_tasks_dir(root=root), root=root, now=ts)
    payload: dict = {
        "sessionId": sid,
        "task": "",
        "terminalKey": tkey,
        "startedAt": ts,
        "updatedAt": ts,
        **_sticky_mod().binding_owner_meta(root),
    }
    if sid:
        atomic_io.atomic_write_json(session_record_path(sid, root=root), payload, indent=2, sort_keys=True)
    if tkey:
        atomic_io.atomic_write_json(terminal_record_path(tkey, root=root), payload, indent=2, sort_keys=True)
    legacy_path = active_session_path(root=root)
    existing = _read_json_dict(legacy_path)
    prev_task = str(existing.get("task") or "").strip()
    prev_sid = str(existing.get("sessionId") or "").strip()
    prev_tkey = str(existing.get("terminalKey") or "").strip()
    protect_foreign_tab = bool(
        prev_task
        and prev_tkey
        and (not tkey or prev_tkey != tkey)
        and (not sid or not prev_sid or prev_sid != sid)
        and _record_fresh(existing, now=ts)
        and _plan_has_open_steps(prev_task, root=root)
    )
    if not protect_foreign_tab:
        atomic_io.atomic_write_json(legacy_path, payload, indent=2, sort_keys=True)
    return payload


def bind_active_task(task: str, *, session_id: str = "", terminal_key: str = "", root: Path | None = None, now: float | None = None) -> dict:
    """Bind the current session/terminal pointer to *task* (or '' to clear)."""
    clean_task = str(task or "").strip()
    if clean_task and not task_ledger.NAME_RE.match(clean_task):
        raise PlanError([f"invalid task name: {clean_task!r}"])
    ts = round(time.time() if now is None else float(now), 3)
    _, _, sid, tkey = _scope_ids(session_id, terminal_key, root)
    prior_sdoc = _read_json_dict(session_record_path(sid, root=root)) if sid else {}
    if prior_sdoc and (not tkey or tkey.startswith("desktop:")) and prior_sdoc.get("terminalKey"):
        tkey = str(prior_sdoc["terminalKey"]).strip() or tkey
    prior_tdoc = _read_json_dict(terminal_record_path(tkey, root=root)) if tkey else {}
    legacy_path = active_session_path(root=root)
    prior_adoc = _read_json_dict(legacy_path)
    if not sid and prior_tdoc.get("sessionId"):
        sid = str(prior_tdoc["sessionId"]).strip()
        prior_sdoc = _read_json_dict(session_record_path(sid, root=root)) if sid else {}
    started = next((c for c in (prior_sdoc.get("startedAt"), prior_tdoc.get("startedAt"), prior_adoc.get("startedAt")) if isinstance(c, (int, float)) and not isinstance(c, bool)), ts)
    payload: dict = {"sessionId": sid, "task": clean_task, "terminalKey": tkey, "startedAt": started, "updatedAt": ts, **_sticky_mod().binding_owner_meta(root)}
    if sid:
        atomic_io.atomic_write_json(session_record_path(sid, root=root), payload, indent=2, sort_keys=True)
    if tkey:
        atomic_io.atomic_write_json(terminal_record_path(tkey, root=root), payload, indent=2, sort_keys=True)
    prev_task = str(prior_adoc.get("task") or "").strip()
    prev_tkey = str(prior_adoc.get("terminalKey") or "").strip()
    foreign_open = has_foreign_terminal_binding(root=root, terminal_key=tkey, session_id=sid)
    if clean_task:
        _sticky_mod().write_plan_owner(_active_tasks_dir(root=root), clean_task, root=root, session_id=sid, terminal_key=tkey, explicit_root=bool(root is not None))
        headless_clobber = bool(
            not tkey and prev_task and prev_tkey and prev_task != clean_task
            and _record_fresh(prior_adoc, now=ts) and _plan_has_open_steps(prev_task, root=root)
        )
        if not headless_clobber and not foreign_open:
            atomic_io.atomic_write_json(legacy_path, payload, indent=2, sort_keys=True)
        bound_plan = None
        for bdir in ([_active_tasks_dir(root=root)] + ([_state_dir_for(Path(root)) / "tasks"] if root is not None and not os.environ.get("CHAOS_ENGINE_TASKS_DIR", "").strip() else [])):
            try:
                bound_plan = _load_from_dir(clean_task, bdir)
            except (OSError, PlanError):
                bound_plan = None
            if bound_plan is not None:
                break
        if isinstance(bound_plan, dict):
            write_active_checklist_projection(bound_plan, root=root, terminal_key=tkey, session_id=sid)
    else:
        if not (
            prev_task
            and prev_tkey
            and (not tkey or prev_tkey != tkey)
            and _record_fresh(prior_adoc, now=ts)
            and _plan_has_open_steps(prev_task, root=root)
        ):
            atomic_io.atomic_write_json(legacy_path, payload, indent=2, sort_keys=True)
    return payload


def _emit_checklist(base: Path, terminal_key: str, session_id: str, md_body: str, txt_body: str, *, gate_on_foreign: bool = True) -> None:
    tkey = str(terminal_key or "").strip() or current_terminal_key(base)
    state = _state_dir_for(base)
    if tkey and (_active_tasks_dir(root=base) / TERMINALS_DIR).is_dir():
        th = _terminal_key_hash(tkey)
        _atomic_text(state / "checklists" / f"{th}.md", md_body)
        _atomic_text(state / "checklists" / f"{th}.txt", txt_body)
    if not gate_on_foreign or not has_foreign_terminal_binding(root=base, terminal_key=tkey, session_id=session_id):
        _atomic_text(state / "active-checklist.md", md_body)
        _atomic_text(state / "active-checklist.txt", txt_body)


def write_empty_checklist_projection(*, root: Path | None = None, terminal_key: str = "", session_id: str = "") -> None:
    """Write empty-state sticky checklist files without wiping another active tab's live checklist."""
    base = _resolve_projection_base(root)
    if _sticky_checklist_enabled(base):
        _emit_checklist(base, terminal_key, session_id, "# Plan: Waiting for task (0/0)\n", "[Plan: Ready | 0/0]\n")


def write_active_checklist_projection(plan: dict, *, root: Path | None = None, terminal_key: str = "", session_id: str = "") -> None:
    """Write the live checklist for hosts without a native sticky widget."""
    base = _resolve_projection_base(root)
    if not _sticky_checklist_enabled(base):
        return
    steps = [step for step in plan.get("steps") or [] if isinstance(step, dict)]
    done = sum(1 for step in steps if step.get("status") == "done")
    total = len(steps)
    title = collapse(plan.get("goal") or plan.get("task") or "plan", cap=80)
    complete = bool(steps) and all(step.get("status") in TERMINAL_STATUSES for step in steps)
    header = f"[{'COMPLETE] ' if complete else ''}Plan: {title} ({done}/{total})"
    lines = [f"# {header}", ""] + [f"- [{'x' if s.get('status') == 'done' else ' '}] {collapse(s.get('title') or s.get('id') or '')}" for s in steps]
    current = next((s for s in steps if s.get("status") == "in_progress"), None) or (None if complete else next((s for s in steps if s.get("status") not in TERMINAL_STATUSES), None))
    cursor = (" | > " + collapse(current.get("title") or current.get("id") or "", cap=60)) if current is not None else ""
    label = f"{'[COMPLETE] ' if complete else ''}Plan: {title}"
    compact = f"[{label} | {done}/{total} done{cursor}]"
    if len(compact) > 160:
        compact = compact[:159] + "]"
    sid = unwrap_session_id(session_id) or unwrap_session_id(user_paths.resolve_env_session_id())
    _emit_checklist(base, terminal_key, sid, "\n".join(lines) + "\n", compact + "\n")


def save(plan: dict) -> Path:
    canonical = normalize(plan)
    path = plan_path(canonical["task"])
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_io.atomic_write_json(path, canonical, indent=2, sort_keys=True)
    _sticky_mod().write_plan_owner(path.parent, canonical["task"], root=_resolve_projection_base(None))
    write_active_checklist_projection(canonical)
    return path


def _resolve_session_id(*, session_id: str = "", root: Path | None = None) -> str:
    env_sid = user_paths.resolve_env_session_id(session_id)
    if env_sid:
        return env_sid
    active = read_active_session(root=root)
    if isinstance(active, dict):
        sid = str(active.get("sessionId") or "").strip()
        if sid:
            return sid
    base = Path.cwd() if root is None else Path(root)
    latest = _state_dir_for(base) / "sessions" / "latest"
    try:
        if latest.is_file():
            return latest.read_text(encoding="utf-8").strip()
    except OSError:
        pass
    return ""


def emit_reflection_plan_epoch(task: str, *, session_id: str = "", root: Path | None = None) -> None:
    """Best-effort plan-epoch marker in the reflection ledger when a new plan starts/resets."""
    sid = _resolve_session_id(session_id=session_id, root=root)
    if not sid:
        return
    hooks_reflection = Path(__file__).resolve().parents[1] / "hooks" / "reflection.py"
    if not hooks_reflection.is_file():
        return
    try:
        import importlib.util

        mod = _ce_load_module("ce_reflection_epoch", hooks_reflection)
        if hasattr(mod, "record_plan_epoch"):
            mod.record_plan_epoch(sid, task=task)
    except Exception:
        pass


def reset_plan(task: str, *, root: Path | None = None, now: float | None = None, session_id: str = "") -> None:
    """Remove persisted plan snapshot, record a ledger reset epoch, and clear sticky checklists."""
    if not task_ledger.NAME_RE.match(task):
        raise PlanError([f"invalid task name: {task!r}"])
    path = plan_path(task)
    path.unlink(missing_ok=True)
    path.with_suffix(".json.tmp").unlink(missing_ok=True)
    _sticky_mod().unlink_plan_owner(path.parent, task)
    _append_row(task, {"t": round(time.time() if now is None else now), "kind": "plan-reset"})
    base = _resolve_projection_base(root)
    _, _, sid, tkey = _scope_ids(session_id, "", base)
    emit_reflection_plan_epoch(task, session_id=sid, root=root)
    for fp in ([session_record_path(sid, root=base)] if sid else []) + ([terminal_record_path(tkey, root=base)] if tkey else []):
        if (doc := _read_json_dict(fp)) and str(doc.get("task") or "") == task:
            atomic_io.atomic_write_json(fp, {**doc, "task": ""}, indent=2, sort_keys=True)
    _emit_checklist(base, tkey, sid, "", "")


def project_status(task: str, plan: dict | None = None) -> dict:
    """Overlay the latest plan-step ledger row onto a copy of the plan."""
    if plan is None and (plan := read_raw(task)) is None:
        raise PlanError(["no plan"])
    rows = list(task_ledger.entries(task))
    if not os.environ.get("CHAOS_ENGINE_TASKS_DIR", "").strip() and (rdir := _repo_tasks_dir_from_cwd()) is not None:
        lfile = rdir / f"{task}.jsonl"
        pfile = task_ledger.ledger(task)
        try:
            use_local = lfile.is_file() and (not rows or (not pfile.is_file() or lfile.stat().st_mtime_ns > pfile.stat().st_mtime_ns))
        except OSError:
            use_local = False
        if use_local:
            local_rows: list[dict] = []
            for ln in lfile.read_text(encoding="utf-8", errors="replace").splitlines():
                if ln.strip():
                    try:
                        if isinstance(r := json.loads(ln), dict):
                            local_rows.append(r)
                    except json.JSONDecodeError:
                        pass
            if local_rows:
                rows = local_rows
    return _overlay_rows(plan, rows)


def load(task: str) -> dict | None:
    raw = read_raw(task)
    if raw is None:
        return None
    return normalize(project_status(task, raw))


def _append_row(task: str, row: dict) -> None:
    path = task_ledger.ledger(task)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, separators=(",", ":")) + "\n")


def _status_row(task: str, step: dict, *, now: float | None = None) -> None:
    row = {
        "t": round(time.time() if now is None else now),
        "step": step["id"],
        "kind": "plan-step",
        "status": step["status"],
        "evidence": step.get("evidence") or [],
        "note": step.get("note") or "",
    }
    if step.get("activeText"):
        row["activeText"] = step["activeText"]
    _append_row(task, row)


def _find(plan: dict, step_id: str) -> dict:
    for step in plan["steps"]:
        if step["id"] == step_id:
            return step
    raise PlanError([f"unknown step: {step_id}"])


def _iso(when: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(when))


def evidence_path(ref: str, root: Path | None = None) -> Path | None:
    if ref.startswith(("http://", "https://")):
        return None
    path = Path(ref)
    if not path.is_absolute():
        path = (root or Path.cwd()) / path
    return path


def _exit_code(payload: bytes) -> int | None:
    lines = [line.strip() for line in payload.decode("utf-8", errors="replace").splitlines() if line.strip()]
    if not lines:
        return None
    match = EXIT_LINE.match(lines[-1])
    return int(match.group(1)) if match else None


def _head_sha(root: Path) -> str:
    try:
        completed = subprocess.run(  # nosec B603 - fixed git argv, no shell.
            ["git", "-C", str(root), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    sha = (completed.stdout or "").strip()
    if completed.returncode != 0 or len(sha) < 7:
        return "unknown"
    return sha


def build_evidence(spec: str, root: Path | None = None) -> dict:
    if ":" not in spec:
        raise PlanError([f"evidence must be KIND:REF: {spec}"])
    kind, ref = spec.split(":", 1)
    kind, ref = kind.strip(), ref.strip()
    if kind not in EVIDENCE_KINDS:
        raise PlanError([f"unknown evidence kind: {kind}"])
    if not ref:
        raise PlanError(["evidence ref empty"])
    item: dict = {"kind": kind, "ref": ref}
    if kind not in FILE_EVIDENCE:
        return item
    path = evidence_path(ref, root)
    base = root or Path.cwd()
    if path is not None and path.is_file():
        payload = path.read_bytes()
        item["sha256"] = hashlib.sha256(payload).hexdigest()
        code = _exit_code(payload)
        if code is not None:
            item["exit"] = code
        item["recordedAt"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        item["headSha"] = _head_sha(base)
    return item


def evidence_mark(item: dict, root: Path | None = None) -> str:
    """missing, changed (sha mismatch), or empty when the recorded file still matches."""
    ref = str(item.get("ref") or "")
    path = evidence_path(ref, root)
    recorded = item.get("sha256")
    kind = item.get("kind")
    if path is None or (not recorded and kind not in FILE_EVIDENCE):
        return ""
    if not path.is_file():
        return "missing" if recorded or kind in FILE_EVIDENCE else ""
    if not recorded:
        return ""
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != recorded:
        return "changed (sha mismatch)"
    return ""


def _waived(note: str) -> bool:
    return str(note or "").startswith("no-evidence:")


def set_status(
    plan: dict,
    step_id: str,
    status: str,
    *,
    evidence: list[str] | None = None,
    note: str | None = None,
    root: Path | None = None,
    now: float | None = None,
) -> dict:
    if status not in STATUSES:
        raise PlanError([f"unknown status: {status}"])
    step = _find(plan, step_id)
    note_text = collapse(note) if note is not None else str(step.get("note") or "")
    built = [build_evidence(spec, root) for spec in evidence] if evidence else None
    if status == "done" and step.get("verify"):
        has_evidence = bool(built) or bool(step.get("evidence"))
        if not has_evidence and not _waived(note_text):
            raise PlanError([f'step {step_id} needs --evidence or --note "no-evidence: <reason>"'])
    step["status"] = status
    if built is not None:
        # Re-marking done with the same file evidence must not churn recordedAt
        # (second-run snapshot equality in plan CLI).
        prior = step.get("evidence") or []
        if (
            isinstance(prior, list)
            and len(prior) == len(built)
            and all(
                isinstance(old, dict)
                and old.get("kind") == new.get("kind")
                and old.get("ref") == new.get("ref")
                and old.get("sha256") == new.get("sha256")
                and old.get("exit") == new.get("exit")
                and old.get("headSha") == new.get("headSha")
                for old, new in zip(prior, built)
            )
        ):
            built = prior
        step["evidence"] = built
    ts_now = round(time.time() if now is None else float(now), 3)
    if status == "in_progress" and not step.get("startedAt"):
        step["startedAt"] = ts_now
    if not plan.get("startedAt") and status in {"in_progress", *TERMINAL_STATUSES}:
        plan["startedAt"] = ts_now
    if status in TERMINAL_STATUSES:
        step["completedAt"] = ts_now
    if all(s.get("status") in TERMINAL_STATUSES for s in plan.get("steps") or []):
        plan["completedAt"] = ts_now
    elif "completedAt" in plan:
        plan.pop("completedAt", None)
    if note is not None:
        step["note"] = note_text
    _status_row(plan["task"], step, now=now)
    return plan


def on_checkpoint(task: str, step: str, *, status: str = "in_progress", now: float | None = None) -> bool:
    """Record a plan step when its id matches. Other checkpoint steps stay untouched."""
    plan = load(task)
    if plan is None or not any(item["id"] == step for item in plan["steps"]):
        return False
    current = _find(plan, step)
    # shortcut: checkpoint has no evidence slot, so a verify step stays in_progress until plan step --evidence
    if status == "done" and current.get("verify") and not current.get("evidence") and not _waived(current.get("note") or ""):
        status = "in_progress"
    set_status(plan, step, status, now=now)
    save(plan)
    return True


def _bump(plan: dict) -> None:
    plan["revision"] = int(plan["revision"]) + 1
    if plan["approval"].get("required"):
        plan["approval"]["state"] = "awaiting"


def _open(step: dict) -> None:
    if step.get("status") == "done":
        raise PlanError([f"cannot edit a done step: {step['id']}"])


def add_step(plan: dict, title: str, *, after: str = "") -> dict:
    title = collapse(title)
    if not title:
        raise PlanError(["empty title"])
    if len(plan["steps"]) >= MAX_STEPS:
        raise PlanError([f"too many steps: {MAX_STEPS + 1} > {MAX_STEPS}"])
    ids = {step["id"] for step in plan["steps"]}
    number = 1
    while f"s{number}" in ids:
        number += 1
    step = blank_step(f"s{number}", title)
    if after:
        index = next((pos for pos, item in enumerate(plan["steps"]) if item["id"] == after), None)
        if index is None:
            raise PlanError([f"unknown step: {after}"])
        plan["steps"].insert(index + 1, step)
    else:
        plan["steps"].append(step)
    _bump(plan)
    return plan


def remove_step(plan: dict, step_id: str) -> dict:
    step = _find(plan, step_id)
    _open(step)
    if len(plan["steps"]) == 1:
        raise PlanError(["plan has no steps"])
    plan["steps"] = [item for item in plan["steps"] if item["id"] != step_id]
    for item in plan["steps"]:
        item["dependsOn"] = [dep for dep in item["dependsOn"] if dep != step_id]
    _bump(plan)
    return plan


def move_step(plan: dict, step_id: str, after: str) -> dict:
    step = _find(plan, step_id)
    _open(step)
    if after == step_id:
        raise PlanError([f"unknown step: {after}"])
    _find(plan, after)
    order = [item["id"] for item in plan["steps"]]
    rest = [item for item in plan["steps"] if item["id"] != step_id]
    index = next(pos for pos, item in enumerate(rest) if item["id"] == after)
    rest.insert(index + 1, step)
    plan["steps"] = rest
    if [item["id"] for item in rest] == order:
        return plan
    _bump(plan)
    return plan


def retitle_step(plan: dict, step_id: str, title: str) -> dict:
    step = _find(plan, step_id)
    _open(step)
    title = collapse(title)
    if not title:
        raise PlanError(["empty title"])
    if step["title"] == title:
        return plan
    step["title"] = title
    _bump(plan)
    return plan


def blocks(plan: dict) -> bool:
    approval = plan.get("approval") or {}
    if approval.get("state") == "stopped":
        return True
    if not approval.get("required"):
        return False
    return not (
        approval.get("state") == "approved" and int(approval.get("revision") or -1) == int(plan.get("revision") or -2)
    )


def verified_items(plan: dict) -> list[dict]:
    """Handoff verified rows taken from step evidence. No second list."""
    rows = []
    for step in plan.get("steps") or []:
        for item in step.get("evidence") or []:
            row = {
                "command": f"{item.get('kind')}:{item.get('ref')}",
                "howObtained": "measured",
                "step": step.get("id"),
            }
            if "exit" in item:
                row["exit"] = item["exit"]
            rows.append(row)
    return rows


def changes_lines(plan: dict) -> list[str]:
    lines = []
    for step in plan.get("steps") or []:
        for item in step.get("evidence") or []:
            if item.get("kind") in CHANGE_EVIDENCE:
                lines.append(f"{item['kind']}: {item['ref']}")
    return lines


def open_items(plan: dict) -> list[str]:
    lines = []
    for step in plan.get("steps") or []:
        if step.get("status") in {"failed", "blocked", "skipped"}:
            lines.append(f"{step['id']} {step['status']}: {step.get('note') or step['status']}")
    return lines


def _incoming_status(value: object) -> str:
    raw = str(value or "").strip()
    compact = raw.replace(" ", "").replace("_", "").replace("-", "").casefold()
    if compact == "inprogress":
        return "in_progress"
    return _IN_STATUS.get(raw) or _IN_STATUS.get(compact) or ""


def _canonical_step_id(raw: object) -> str:
    text = str(raw or "").strip()
    if text.isdigit():
        return f"s{text}"
    return text


def _fold_step(item: dict, index: int, used: set[str]) -> dict | None:
    title = (
        item.get("content")
        or item.get("subject")
        or item.get("step")
        or item.get("title")
        or item.get("text")
        or item.get("name")
        or item.get("description")
        or item.get("label")
    )
    status = _incoming_status(item.get("status") or "pending")
    if not str(title or "").strip() or not status:
        return None
    raw_id = _canonical_step_id(item.get("id") or item.get("taskId") or f"s{index}")
    while not ID_RE.match(raw_id) or raw_id in used:
        index += 1
        raw_id = f"s{index}"
    used.add(raw_id)
    step = blank_step(raw_id, str(title), status)
    step["activeText"] = collapse(item.get("activeForm") or item.get("activeText") or "")
    return step


_FULL_LIST_TODO_TOOLS_FOLDED = frozenset({
    "todowrite", "todo_write", "write_todos", "update_todos", "update_todo_list", "manage_todo_list",
    "update_plan", "create_plan", "createplan", "cursor/create_plan", "cursor/update_todos",
    "set_plan", "set_steps", "update_steps", "plan_write", "plan_steps", "task_boundary", "plan", "session/update",
})


def _strip_frontmatter_meta(text: str) -> tuple[str, str]:
    lines = text.splitlines()
    title = ""
    if lines and lines[0].strip() == "---":
        for idx in range(1, len(lines)):
            if lines[idx].strip() in {"---", "..."}:
                for meta in lines[1:idx]:
                    match = re.match(r"^\s*(?:name|title)\s*:\s*(.+?)\s*$", meta)
                    if match and not title:
                        title = match.group(1).strip().strip("\"'")
                return title, "\n".join(lines[idx + 1 :])
    return title, text


def extract_payload_goal(payload: object) -> str:
    if not isinstance(payload, dict):
        return ""
    explicit = str(payload.get("name") or payload.get("title") or "").strip()
    if explicit:
        return collapse(explicit)
    plan_text = payload.get("plan")
    if isinstance(plan_text, str):
        meta_title, body = _strip_frontmatter_meta(plan_text)
        if meta_title:
            return collapse(meta_title)
        for line in body.splitlines():
            stripped = line.strip()
            if stripped.startswith("#"):
                heading = stripped.lstrip("#").strip()
                if heading:
                    return collapse(heading)
    return ""


def _extract_list_entries(payload: dict) -> list | None:
    for key in ("todos", "steps", "items", "tasks", "entries", "plan"):
        value = payload.get(key)
        if isinstance(value, list):
            return value
    return None


def fold_tool_call(tool: str, payload: object, steps: list[dict]) -> list[dict] | None:
    """Map one host plan payload onto steps. Unknown shapes return None."""
    if not isinstance(payload, dict):
        return None
    name = tool.strip()
    folded_name = name.casefold()
    if folded_name == "taskcreate":
        kept = [s for s in steps if not (isinstance(s, dict) and s.get("intent") == "autoseeded")] if all(isinstance(s, dict) and (s.get("intent") == "autoseeded" or _is_delegation_step(s)) for s in steps) else steps
        used = {step["id"] for step in kept}
        step = _fold_step(payload, len(kept) + 1, used)
        return [*kept, step] if step is not None else None
    if folded_name == "taskupdate":
        step_id = _canonical_step_id(payload.get("taskId") or payload.get("id") or "")
        if not step_id:
            return None
        if payload.get("deleted") is True:
            return [step for step in steps if step["id"] != step_id] or None
        raw_status = payload.get("status")
        status = _incoming_status(raw_status) if raw_status not in (None, "") else ""
        if raw_status not in (None, "") and not status:
            return None
        active = payload.get("activeForm") or payload.get("activeText")
        if not status and not active:
            return None
        found = False
        updated = []
        for step in steps:
            if step["id"] != step_id:
                updated.append(step)
                continue
            found = True
            copied = copy.deepcopy(step)
            if status:
                copied["status"] = status
            if active:
                copied["activeText"] = collapse(active)
            updated.append(copied)
        return updated if found else None
    if folded_name not in _FULL_LIST_TODO_TOOLS_FOLDED:
        return None
    if folded_name in {"plan", "session/update"} and payload.get("sessionUpdate", "plan") != "plan":
        return None
    entries = _extract_list_entries(payload)
    if entries is None and isinstance(payload.get("plan"), str):
        _, body = _strip_frontmatter_meta(payload["plan"])
        _, parsed_steps = parse_markdown(body)
        return parsed_steps or None
    if entries is None and folded_name == "task_boundary":
        task_name = str(payload.get("TaskName") or "").strip()
        if task_name:
            entries = [
                {
                    "title": task_name,
                    "status": payload.get("TaskStatus") or "in_progress",
                    "activeText": payload.get("TaskSummary") or "",
                }
            ]
    if isinstance(entries, list):
        used = set()
        by_id = {
            str(step.get("id")): step
            for step in steps
            if isinstance(step, dict) and step.get("id")
        }
        is_merge = payload.get("merge") is True
        folded = []
        for index, item in enumerate(entries, start=1):
            if not isinstance(item, dict):
                return None
            if is_merge and not any(
                item.get(k)
                for k in ("content", "subject", "step", "title", "text", "name", "description", "label")
            ):
                cid = _canonical_step_id(item.get("id") or item.get("taskId") or "")
                if cid in by_id:
                    item = {**item, "title": by_id[cid]["title"]}
            step = _fold_step(item, index, used)
            if step is None:
                return None
            folded.append(step)
        return folded or None
    return None


def _is_delegation_step(step: dict) -> bool:
    sid = str(step.get("id") or "")
    return sid.startswith("dlg-") or bool(step.get("delegation"))


_FULL_LIST_TODO_TOOLS = _FULL_LIST_TODO_TOOLS_FOLDED


def _preserve_terminal_delegation(old: dict | None, step: dict) -> dict:
    if old and _is_delegation_step(old) and old.get("status") in TERMINAL_STATUSES:
        kept = copy.deepcopy(step)
        kept["status"] = old.get("status", kept.get("status"))
        if old.get("evidence"):
            kept["evidence"] = copy.deepcopy(old["evidence"])
        if old.get("note") and not kept.get("note"):
            kept["note"] = old["note"]
        if old.get("activeText") and not kept.get("activeText"):
            kept["activeText"] = old["activeText"]
        kept["delegation"] = True
        return kept
    return step


def merge_folded_steps(
    existing: list[dict],
    folded: list[dict],
    *,
    preserve_missing: bool = False,
) -> list[dict]:
    """Merge folded todo steps into existing steps.

    Keeps delegation steps missing from folded payload so a todo snapshot
    cannot wipe completed/failed delegation history, while letting removed
    non-delegation steps drop cleanly unless ``preserve_missing`` is True.
    """
    if preserve_missing:
        by_folded = {str(step.get("id")): step for step in folded if isinstance(step, dict)}
        merged: list[dict] = []
        seen: set[str] = set()
        for old in existing:
            if not isinstance(old, dict):
                continue
            sid = str(old.get("id"))
            seen.add(sid)
            incoming = by_folded.get(sid)
            merged.append(_preserve_terminal_delegation(old, incoming) if incoming is not None else old)
        for step in folded:
            if isinstance(step, dict) and str(step.get("id")) not in seen:
                merged.append(step)
        return merged
    folded_ids = {str(step.get("id")) for step in folded if isinstance(step, dict)}
    by_existing = {str(step.get("id")): step for step in existing if isinstance(step, dict)}
    merged = []
    for step in folded:
        if not isinstance(step, dict):
            continue
        sid = str(step.get("id"))
        merged.append(_preserve_terminal_delegation(by_existing.get(sid), step))
    for step in existing:
        if not isinstance(step, dict):
            continue
        sid = str(step.get("id"))
        if sid in folded_ids:
            continue
        if _is_delegation_step(step):
            merged.append(step)
    return merged


def apply_fold(task: str, tool: str, payload: dict, *, session_id: str = "") -> bool:
    """Observe-only fold. An unknown payload prints one line and changes nothing."""
    with atomic_io.file_lock(plan_path(task).with_suffix(".lock")):
        plan = load(task)
        if plan is None:
            print(f"plan fold ignored unknown tool payload: {tool}", file=sys.stderr)
            return False
        folded = fold_tool_call(tool, payload, plan["steps"])
        if folded is None:
            print(f"plan fold ignored unknown tool payload: {tool}", file=sys.stderr)
            return False
        goal_override = extract_payload_goal(payload)
        is_merge = payload.get("merge") is True
        existing = plan.get("steps") or []
        all_existing_terminal = bool(existing) and all(
            isinstance(step, dict) and step.get("status") in TERMINAL_STATUSES for step in existing
        )
        has_autoseed = any(isinstance(s, dict) and s.get("intent") == "autoseeded" for s in existing)
        if tool.strip().casefold() in _FULL_LIST_TODO_TOOLS_FOLDED and folded:
            if has_autoseed and not all_existing_terminal:
                plan["steps"] = [s for s in existing if not (isinstance(s, dict) and s.get("intent") == "autoseeded")]
                if goal_override:
                    plan["goal"] = goal_override
            elif all_existing_terminal:
                reset_plan(task, session_id=unwrap_session_id(session_id))
                goal = goal_override or plan.get("goal") or "Active session checklist"
                new_plan = fresh_plan(task, folded, goal=goal)
                save(new_plan)
                seed_ledger(new_plan)
                return True
        prev_by_id = {str(s.get("id")): s for s in plan["steps"] if isinstance(s, dict)}
        folded = merge_folded_steps(plan["steps"], folded, preserve_missing=is_merge and not all_existing_terminal)
        if goal_override and plan.get("goal") in ("", "Active session checklist"):
            plan["goal"] = goal_override
        old_structure = [(step["id"], step["title"]) for step in plan["steps"]]
        new_structure = [(step["id"], step["title"]) for step in folded]
        if old_structure != new_structure:
            _bump(plan)
        plan["steps"] = folded
        for step in folded:
            prev = prev_by_id.get(str(step.get("id")))
            if prev is None or (prev.get("status"), prev.get("activeText") or "", prev.get("note") or "", prev.get("evidence") or []) != (step.get("status"), step.get("activeText") or "", step.get("note") or "", step.get("evidence") or []):
                _status_row(task, step)
        save(plan)
        return True


def seed_ledger(plan: dict, *, now: float | None = None) -> None:
    for step in plan["steps"]:
        if step["status"] != "pending" or step.get("evidence"):
            _status_row(plan["task"], step, now=now)
