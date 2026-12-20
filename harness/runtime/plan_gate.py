#!/usr/bin/env python3
"""Plan approval gate. Default is advisory. Enforcement needs the owner code.

When file mtime is unavailable, freshness compares recordedAt.
"""
from __future__ import annotations
import calendar
import hashlib
import json
import os
import secrets
import sys
import time
from pathlib import Path
_DIR = str(Path(__file__).resolve().parent)
if _DIR not in sys.path:
    sys.path.insert(0, _DIR)
import plan_model  # noqa: E402
import task_ledger  # noqa: E402
ENFORCE_ENV = "CHAOS_ENGINE_ENFORCE_PLAN_APPROVAL"
CODE_TTL = 1800
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
_ON = frozenset({"1", "true", "yes", "on"})
def enforcement_on(environ: dict | None = None) -> bool:
    env = os.environ if environ is None else environ
    return str(env.get(ENFORCE_ENV) or "").strip().casefold() in _ON
def _store_path() -> Path:
    return task_ledger.tasks_root() / "plan-approve-codes.json"
def _load_codes() -> dict:
    path = _store_path()
    if not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return {}
    return payload if isinstance(payload, dict) else {}
def _save_codes(codes: dict) -> None:
    path = _store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(codes, sort_keys=True), encoding="utf-8")
    path.chmod(0o600)
def _digest(code: str) -> str:
    return hashlib.sha256(code.encode("utf-8")).hexdigest()
def request_approval_code(task: str, revision: int, *, now: float | None = None, ttl: float = CODE_TTL) -> str:
    moment = time.time() if now is None else now
    code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(6))
    codes = _load_codes()
    codes[_digest(code)] = {
        "task": task,
        "revision": int(revision),
        "expires": moment + ttl,
        "used": False,
    }
    _save_codes(codes)
    return code
def consume_approval_code(task: str, revision: int, code: str, *, now: float | None = None) -> str:
    if not str(code or "").strip():
        return "no code"
    moment = time.time() if now is None else now
    codes = _load_codes()
    digest = _digest(code.strip())
    entry = codes.get(digest)
    if not isinstance(entry, dict):
        return "code unknown"
    if entry.get("used"):
        return "code already used"
    if float(entry.get("expires") or 0) < moment:
        return "code expired"
    if entry.get("task") != task or int(entry.get("revision") or -1) != int(revision):
        return "code was issued for a different plan"
    entry["used"] = True
    codes[digest] = entry
    _save_codes(codes)
    return ""
def _denial(task: str) -> str:
    return (
        "Plan approval required before this write. "
        f"Run `tool.py plan approve {task}` after the owner pastes the one-use code "
        f"from `tool.py plan approve {task} --request-code`."
    )
def plan_names() -> list[str]:
    root = task_ledger.tasks_root()
    if not root.is_dir():
        return []
    return sorted(path.name[: -len(".plan.json")] for path in root.glob("*.plan.json"))
def plan_approval_block(
    task: str | None = None,
    *,
    environ: dict | None = None,
    mutation: bool = True,
) -> str | None:
    """Denial string before approval, None after, when enforcement is on."""
    if not mutation or not enforcement_on(environ):
        return None
    names = [task] if task else plan_names()
    for name in names:
        if not name:
            continue
        plan = plan_model.load(name)
        if plan is None:
            continue
        if plan_model.blocks(plan):
            return _denial(name)
    return None
def approve(
    task: str,
    *,
    code: str = "",
    ref: str = "",
    comments: list[dict] | None = None,
    environ: dict | None = None,
    now: float | None = None,
) -> tuple[int, str]:
    plan = plan_model.load(task)
    if plan is None:
        return 6, "no plan"
    if enforcement_on(environ):
        reason = consume_approval_code(task, int(plan["revision"]), code, now=now)
        if reason:
            return 1, reason
    moment = time.time() if now is None else now
    approval = plan["approval"]
    approval["state"] = "approved"
    approval["revision"] = int(plan["revision"])
    approval["by"] = "owner"
    approval["at"] = plan_model._iso(moment)
    if ref:
        approval["ref"] = plan_model.collapse(ref)
    if comments is not None:
        approval["comments"] = comments
    plan_model.save(plan)
    return 0, "approved"
def stop(task: str) -> tuple[int, str]:
    plan = plan_model.load(task)
    if plan is None:
        return 6, "no plan"
    plan["approval"]["state"] = "stopped"
    plan_model.save(plan)
    return 0, "stopped"
def _loaded_plan(task: str) -> dict | None:
    try:
        return plan_model.load(task)
    except plan_model.PlanError:
        try:
            return plan_model.read_raw(task)
        except (OSError, UnicodeError, json.JSONDecodeError, plan_model.PlanError):
            return None
def gate(task: str) -> int:
    plan = _loaded_plan(task)
    if plan is None:
        return 6
    state = (plan.get("approval") or {}).get("state") if isinstance(plan.get("approval"), dict) else None
    if state == "stopped":
        return 5
    try:
        if plan_model.blocks(plan):
            return 4
    except (AttributeError, TypeError, plan_model.PlanError):
        return 4
    findings = evidence_findings(
        {"task": task, "plan": plan, "project_root": str(Path.cwd())},
        walkthrough=False,
    )
    if findings:
        return 1
    return 0
def _epoch(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1]
    try:
        return float(calendar.timegm(time.strptime(text, "%Y-%m-%dT%H:%M:%S")))
    except ValueError:
        return None
def _mtime(path: Path) -> float | None:
    try:
        return path.stat().st_mtime
    except OSError:
        return None
def _inside(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
    except (OSError, ValueError):
        return False
    return True
def _screenshot_problems(path: Path, root: Path, evidence_root: Path | None, step_id: object) -> list[str]:
    reasons: list[str] = []
    try:
        size = path.stat().st_size
        payload = path.read_bytes()
    except OSError:
        return [f"plan evidence: step {step_id} evidence file is missing"]
    if size == 0 or not payload:
        reasons.append(f"plan evidence: step {step_id} screenshot is zero bytes")
    elif not (payload.startswith(b"\x89PNG\r\n\x1a\n") or payload.startswith(b"\xff\xd8\xff")):
        reasons.append(f"plan evidence: step {step_id} screenshot is not PNG or JPEG magic")
    in_project = _inside(path, root)
    in_folder = evidence_root is not None and _inside(path, evidence_root)
    if not in_project and not in_folder:
        reasons.append(f"plan evidence: step {step_id} screenshot is outside the project and the task evidence folder")
    return reasons
def _file_evidence_problems(
    item: dict,
    *,
    step_id: object,
    task_start: float | None,
    root: Path,
    evidence_root: Path | None,
) -> list[str]:
    kind = str(item.get("kind") or "")
    if kind not in plan_model.FILE_EVIDENCE:
        return []
    reasons: list[str] = []
    if not item.get("sha256"):
        reasons.append(f"plan evidence: step {step_id} file evidence has no sha256")
    path = plan_model.evidence_path(str(item.get("ref") or ""), root)
    if path is None or not path.is_file():
        reasons.append(f"plan evidence: step {step_id} evidence file is missing")
        return reasons
    mark = plan_model.evidence_mark(item, root)
    if mark:
        reasons.append(f"plan evidence: step {step_id} file evidence {mark}")
    if kind == "screenshot":
        reasons.extend(_screenshot_problems(path, root, evidence_root, step_id))
    if task_start is None:
        reasons.append(f"plan evidence: step {step_id} file evidence has no task start")
        return reasons
    # When file mtime is unavailable, freshness compares recordedAt.
    mtime = _mtime(path)
    if mtime is None:
        recorded = _epoch(item.get("recordedAt"))
        if recorded is None or recorded < task_start:
            reasons.append(f"plan evidence: step {step_id} evidence recordedAt is earlier than the task start")
    elif mtime < task_start:
        reasons.append(f"plan evidence: step {step_id} evidence file mtime is earlier than the task start")
    return reasons
def listed_evidence(obs: dict) -> list[str]:
    """Waiver notes and evidence refs for a plan observation. A waiver is listed, not a failure."""
    plan = _plan_from_obs(obs)
    if not isinstance(plan, dict):
        return []
    lines: list[str] = []
    for step in plan.get("steps") or []:
        if not isinstance(step, dict):
            continue
        note = str(step.get("note") or "")
        if note.startswith("no-evidence:"):
            lines.append(note)
        for item in step.get("evidence") or []:
            if isinstance(item, dict):
                lines.append(f"{item.get('kind')}:{item.get('ref')}")
    return lines
def _ledger_task_start(plan: dict, obs: dict) -> float | None:
    """Task start from the ledger when the observation omits task_start."""
    task = str(plan.get("task") or "") if isinstance(plan, dict) else ""
    if not task and isinstance(obs, dict):
        task = str(obs.get("task") or "")
    if not task:
        return None
    try:
        rows = task_ledger.entries(task)
    except (OSError, ValueError):
        return None
    for row in rows:
        if not isinstance(row, dict):
            continue
        if row.get("start") is True:
            moment = row.get("t")
            if isinstance(moment, (int, float)) and not isinstance(moment, bool):
                return float(moment)
        for key in ("startedAt", "started_at"):
            moment = row.get(key)
            if isinstance(moment, (int, float)) and not isinstance(moment, bool):
                return float(moment)
    return None
def evidence_findings(obs: dict, *, walkthrough: bool = True) -> list[str]:
    """Fail when a done step with verify has no evidence, or file evidence is stale or unreadable."""
    plan = _plan_from_obs(obs)
    if not isinstance(plan, dict):
        return []
    found: list[str] = []
    if isinstance(obs, dict) and "task_start" in obs:
        task_start = _epoch(obs.get("task_start"))
    else:
        task_start = _ledger_task_start(plan, obs if isinstance(obs, dict) else {})
    root = Path(str(obs.get("project_root") or obs.get("root") or ".")) if isinstance(obs, dict) else Path(".")
    evidence_value = obs.get("evidence_dir") if isinstance(obs, dict) else None
    evidence_root = Path(str(evidence_value)) if evidence_value else None
    for step in plan.get("steps") or []:
        if not isinstance(step, dict) or step.get("status") != "done" or not step.get("verify"):
            continue
        if str(step.get("note") or "").startswith("no-evidence:"):
            continue
        evidence = step.get("evidence") or []
        if not evidence:
            found.append(f"plan evidence: step {step.get('id')} is done with verify and no evidence")
            continue
        if not isinstance(evidence, list):
            found.append(f"plan evidence: step {step.get('id')} is done with verify and no evidence")
            continue
        saw_dict = False
        for item in evidence:
            if not isinstance(item, dict):
                continue
            saw_dict = True
            found.extend(
                _file_evidence_problems(
                    item,
                    step_id=step.get("id"),
                    task_start=task_start,
                    root=root,
                    evidence_root=evidence_root,
                )
            )
        if not saw_dict:
            found.append(f"plan evidence: step {step.get('id')} is done with verify and no evidence")
    approval = plan.get("approval") if isinstance(plan.get("approval"), dict) else {}
    if (
        walkthrough
        and approval.get("required")
        and approval.get("state") == "approved"
        and not plan.get("walkthrough")
    ):
        found.append("plan evidence: approved plan has no walkthrough")
    return found
def _plan_from_obs(obs: dict) -> dict | None:
    if not isinstance(obs, dict):
        return None
    inline = obs.get("plan")
    if isinstance(inline, dict):
        try:
            return plan_model.normalize(inline)
        except plan_model.PlanError:
            return inline
    task = obs.get("task")
    if task:
        return plan_model.load(str(task))
    path = obs.get("plan_path")
    if path:
        file = Path(str(path))
        if file.is_file():
            try:
                return plan_model.normalize(json.loads(file.read_text(encoding="utf-8")))
            except (OSError, UnicodeError, json.JSONDecodeError, plan_model.PlanError):
                return None
    return None
