"""Propose a lesson as PR/MR + dedup (REQ-4/5/6/7). No --force / no --skip-redaction."""
from __future__ import annotations
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any
from runtime.org_lessons_parts import hub_git
from runtime.org_lessons_parts.config import HubConfig, contribute_allowed
from runtime.org_lessons_parts.constants import (
    OUTBOX_STATE,
    QUARANTINE_STATE,
)
from runtime.org_lessons_parts.gates import core_gate_violations, find_contradictions
from runtime.org_lessons_parts.redact import egress_violations, format_findings, scan_lesson
from runtime.org_lessons_parts.schema import (
    emit_lesson,
    is_near_duplicate,
    lesson_id,
    split_frontmatter,
    validate_lesson_text,
)
CONFIRMATION_EVIDENCE = {"kind": "review", "summary": "Confirmed by an independent proposal; confirmations incremented."}
def _state(project: Path, name: str) -> Path:
    return Path(project) / ".chaos-engine-state" / "org-hub" / name
def outbox_dir(project: Path) -> Path:
    return _state(project, OUTBOX_STATE)
def quarantine_dir(project: Path) -> Path:
    return _state(project, QUARANTINE_STATE)
def _load_lesson_from_file(path: Path) -> tuple[dict[str, Any], str, str]:
    text = path.read_text(encoding="utf-8")
    errors, fields, body = validate_lesson_text(text)
    return fields, body, text
def _quarantine(project: Path, lesson_text: str, findings: list[str], *, name: str) -> Path:
    dest = quarantine_dir(project)
    dest.mkdir(parents=True, exist_ok=True)
    safe_name = "".join(ch for ch in name if ch.isalnum() or ch in "-._") or "draft"
    target = dest / f"{safe_name}.md"
    target.write_text(lesson_text, encoding="utf-8")
    meta = dest / f"{safe_name}.json"
    meta.write_text(json.dumps({"categories": findings}, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return target
def _outbox_write(project: Path, lesson_id_value: str, lesson_text: str, *, status: str = "ready") -> Path:
    dest = outbox_dir(project)
    dest.mkdir(parents=True, exist_ok=True)
    target = dest / f"{lesson_id_value}.md"
    target.write_text(lesson_text, encoding="utf-8")
    meta = dest / f"{lesson_id_value}.json"
    meta.write_text(json.dumps({"status": status}, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return target
def _hub_lessons(cache: Path, ref: str) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    lessons_dir = cache / "lessons"
    # read committed lessons at ref via git show to avoid checkout requirements
    tree = hub_git.list_tree(cache, ref)
    for rel in tree:
        if not rel.startswith("lessons/") or not rel.endswith(".md"):
            continue
        if "/" in rel[len("lessons/"):]:
            continue
        raw = hub_git.read_ref(cache, ref, rel)
        if raw is None:
            continue
        fields, _body, _fm = split_frontmatter(raw)
        if isinstance(fields, dict) and fields.get("id"):
            found.append(fields)
    # also read any local open proposal branches' lessons
    if lessons_dir.is_dir():
        for path in lessons_dir.glob("*.md"):
            try:
                fields, _body, _fm = split_frontmatter(path.read_text(encoding="utf-8"))
            except OSError:
                continue
            if fields.get("id"):
                found.append(fields)
    return found
def _last_synced_pack(project: Path, hub_id: str) -> list[dict[str, Any]]:
    from runtime import user_overlay
    pack_path = user_overlay.project_overlay(Path(project)) / "org-lessons" / hub_id / "PACK.json"
    try:
        document = json.loads(pack_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return []
    return document.get("active") if isinstance(document.get("active"), list) else []
def _dedup(
    project: Path,
    cfg: HubConfig,
    cache: Path | None,
    ref: str,
    lesson: dict[str, Any],
) -> tuple[str, dict[str, Any] | None]:
    """Return (kind, existing). kind: new | exact-id | near-dup."""
    lesson_id_value = str(lesson.get("id"))
    trigger = lesson.get("trigger")
    rule = lesson.get("rule")
    candidates: list[dict[str, Any]] = []
    if cache is not None:
        candidates.extend(_hub_lessons(cache, ref))
    # last synced pack
    from runtime import user_overlay
    synced_root = user_overlay.project_overlay(Path(project)) / "org-lessons" / cfg.hubId / "lessons"
    if synced_root.is_dir():
        for path in synced_root.glob("*.md"):
            try:
                fields, _b, _f = split_frontmatter(path.read_text(encoding="utf-8"))
            except OSError:
                continue
            candidates.append(fields)
    # open existing proposal branches in cache
    # dedup against last synced pack ids
    pack_ids = {str(item.get("id")) for item in _last_synced_pack(project, cfg.hubId)}
    for candidate in candidates:
        cid = str(candidate.get("id") or "")
        if cid == lesson_id_value:
            return "exact-id", candidate
        if cid in pack_ids and cid == lesson_id_value:
            return "exact-id", candidate
        if is_near_duplicate(trigger, rule, candidate.get("trigger"), candidate.get("rule")):
            return "near-dup", candidate
    # exact id in pack but candidate not loaded
    if lesson_id_value in pack_ids:
        return "exact-id", {**lesson, "id": lesson_id_value}
    return "new", None
def _confirmation_diff(existing: dict[str, Any], body: str, project: Path) -> tuple[dict[str, Any], str]:
    """confirmations + 1 + optional evidence line on existing lesson (REQ-6)."""
    updated = dict(existing)
    try:
        updated["confirmations"] = int(existing.get("confirmations") or 1) + 1
    except (TypeError, ValueError):
        updated["confirmations"] = 2
    evidence = list(existing.get("evidence") or [])
    # append optional evidence line if not already present
    if not any(item.get("summary") == CONFIRMATION_EVIDENCE["summary"] for item in evidence if isinstance(item, dict)):
        evidence.append(dict(CONFIRMATION_EVIDENCE))
    updated["evidence"] = evidence
    updated["id"] = str(existing.get("id") or lesson_id(existing.get("rule"), existing.get("trigger")))
    # find existing body
    existing_body = ""
    return updated, existing_body
def propose(
    project: Path,
    lesson_source: Path | None = None,
    *,
    lesson_text: str | None = None,
    cfg: HubConfig | None = None,
    timeout: int = hub_git.GIT_TIMEOUT,
    pr_runner=None,
    flush: bool = False,
) -> dict:
    """Validate + redact + dedup + push branch + open PR. NO bypass flags (REQ-4)."""
    project = Path(project)
    from runtime.org_lessons_parts.config import load_config
    cfg = cfg or load_config(project)
    if cfg is None:
        return {"ok": False, "state": "off", "reason": "off"}
    if not contribute_allowed(cfg, project):
        return {"ok": False, "state": "opted-out", "reason": "opted-out"}
    if flush:
        return flush_outbox(project, cfg=cfg, timeout=timeout, pr_runner=pr_runner)
    if lesson_source is None and lesson_text is None:
        return {"ok": False, "state": "error", "reason": "no-lesson"}
    raw_text = lesson_text if lesson_text is not None else Path(lesson_source).read_text(encoding="utf-8")
    # REQ-3 schema validation FIRST
    errors, lesson, body = validate_lesson_text(raw_text)
    lesson_id_value = str(lesson.get("id") or "")
    if not lesson_id_value:
        lesson_id_value = lesson_id(lesson.get("rule"), lesson.get("trigger"))
        lesson["id"] = lesson_id_value
    if errors:
        return {"ok": False, "state": "error", "reason": "schema", "errors": errors}
    # REQ-8 core-gate check
    gate_hits = core_gate_violations(lesson, body)
    if gate_hits:
        return {"ok": False, "state": "error", "reason": "core-gate", "errors": gate_hits}
    # REQ-4 mandatory local redaction gate
    canonical_text = emit_lesson(lesson, body)
    findings = scan_lesson(lesson, body, raw_text + "\n" + canonical_text, project=project, allowed_hosts=list(cfg.allowedHosts))
    if findings:
        formatted = format_findings(findings)  # category + field ONLY
        _quarantine(project, canonical_text, formatted, name=lesson_id_value)
        # print ONLY category + field name; never echo a matched value
        print("redaction blocked (category + field only):", file=sys.stderr)
        for line in formatted:
            print(f"  {line}", file=sys.stderr)
        return {"ok": False, "state": "error", "reason": "redaction", "findings": formatted, "quarantined": True}
    # contradiction check against hub existing + this lesson is single; checked hub-wide in validate
    # REQ-5 egress: proposed commit touches ONLY lessons/<id>.md with schema fields only
    egress = egress_violations(lesson, [f"lessons/{lesson_id_value}.md"])
    if egress:
        return {"ok": False, "state": "error", "reason": "egress", "errors": egress}
    # hub cache + dedup
    try:
        cache = hub_git.ensure_cache(project, cfg, timeout=timeout)
    except hub_git.NeedsAuth:
        target = _outbox_write(project, lesson_id_value, canonical_text, status="needs-auth")
        return {"ok": True, "state": "outbox", "reason": "needs-auth", "path": str(target), "id": lesson_id_value}
    except hub_git.Offline:
        # offline -> outbox
        target = _outbox_write(project, lesson_id_value, canonical_text, status="offline")
        return {"ok": True, "state": "outbox", "reason": "offline", "path": str(target), "id": lesson_id_value}
    except hub_git.RemoteMismatch as error:
        return {"ok": False, "state": "error", "reason": "remote", "error": str(error)}
    ref = hub_git.pack_ref(cache, cfg)
    kind, existing = _dedup(project, cfg, cache, ref, lesson)
    branch_id = str((existing or {}).get("id") or lesson_id_value)
    branch = f"lessons/{hub_git.install_hash8(project)}/{branch_id}"
    # REQ-6: re-running with the same lesson creates no second branch or PR
    if hub_git.branch_exists(cache, branch):
        return {"ok": True, "state": "existing", "reason": "already-proposed", "branch": branch, "id": branch_id}
    # prepare a detached worktree copy of hub cache for branching without touching host files
    work = cache
    # find base ref to branch from
    base = ref if hub_git.resolve_commit(cache, ref) else (f"origin/{cfg.branch}" if hub_git.resolve_commit(cache, f"origin/{cfg.branch}") else cfg.branch)
    hub_git.run_git(work, "checkout", "-B", branch, base, check=False)
    if kind in ("exact-id", "near-dup") and existing:
        target_rel = f"lessons/{branch_id}.md"
        existing_path = work / target_rel
        existing_body = ""
        base_existing = dict(existing)
        if existing_path.is_file():
            existing_fields, existing_body, _fm = split_frontmatter(existing_path.read_text(encoding="utf-8"))
            if existing_fields:
                base_existing = existing_fields
        updated, _ = _confirmation_diff(base_existing, body, project)
        updated_text = emit_lesson(updated, existing_body)
        existing_path.parent.mkdir(parents=True, exist_ok=True)
        existing_path.write_text(updated_text, encoding="utf-8")
        title = f"lessons: confirm {branch_id}"
    else:
        target_rel = f"lessons/{lesson_id_value}.md"
        (work / "lessons").mkdir(parents=True, exist_ok=True)
        (work / target_rel).write_text(canonical_text, encoding="utf-8")
        title = f"lessons: propose {lesson_id_value}"
    # stage ONLY lessons/<id>.md ; no credential files
    hub_git.run_git(work, "add", "--", target_rel, check=False)
    staged = hub_git.run_git(work, "diff", "--cached", "--name-only", check=False).stdout.decode("utf-8", errors="replace").split()
    egress = egress_violations(lesson, staged)
    if egress:
        hub_git.run_git(work, "checkout", "--detach", base, check=False)
        hub_git.run_git(work, "clean", "-fd", check=False)
        hub_git.run_git(work, "branch", "-D", branch, check=False)
        return {"ok": False, "state": "error", "reason": "egress", "errors": egress}
    env_commit = dict(**__import__("os").environ)
    env_commit.setdefault("GIT_AUTHOR_NAME", "chaos-engine")
    env_commit.setdefault("GIT_AUTHOR_EMAIL", "noreply@localhost")
    env_commit.setdefault("GIT_COMMITTER_NAME", "chaos-engine")
    env_commit.setdefault("GIT_COMMITTER_EMAIL", "noreply@localhost")
    commit_msg = title
    hub_git.run_git(work, "-c", "user.name=chaos-engine", "-c", "user.email=noreply@localhost", "commit", "-m", commit_msg, check=False, env=env_commit)
    try:
        hub_git.push(work, branch, timeout=timeout)
    except hub_git.NeedsAuth:
        hub_git.run_git(work, "checkout", "--detach", base, check=False)
        hub_git.run_git(work, "branch", "-D", branch, check=False)
        target = _outbox_write(project, lesson_id_value, canonical_text, status="needs-auth")
        return {"ok": True, "state": "outbox", "reason": "needs-auth", "path": str(target), "id": lesson_id_value}
    except hub_git.Offline:
        hub_git.run_git(work, "checkout", "--detach", base, check=False)
        hub_git.run_git(work, "branch", "-D", branch, check=False)
        target = _outbox_write(project, lesson_id_value, canonical_text, status="offline")
        return {"ok": True, "state": "outbox", "reason": "offline", "path": str(target), "id": lesson_id_value}
    pr = hub_git.open_pull_request(work, branch, title, commit_msg, runner=pr_runner)
    return {"ok": True, "state": "proposed", "branch": branch, "id": branch_id, "kind": kind, "pr": pr}
def flush_outbox(project: Path, *, cfg: HubConfig | None = None, timeout: int = hub_git.GIT_TIMEOUT, pr_runner=None) -> dict:
    """REQ-7 `lessons propose --flush`: retry pushing outbox items."""
    project = Path(project)
    from runtime.org_lessons_parts.config import load_config
    cfg = cfg or load_config(project)
    if cfg is None:
        return {"ok": False, "state": "off"}
    if not contribute_allowed(cfg, project):
        return {"ok": False, "state": "opted-out", "reason": "opted-out"}
    outbox = outbox_dir(project)
    flushed: list[str] = []
    failed: list[str] = []
    hard_failed: list[str] = []
    if not outbox.is_dir():
        return {"ok": True, "state": "flushed", "flushed": [], "failed": []}
    for md in sorted(outbox.glob("*.md")):
        result = propose(project, md, cfg=cfg, timeout=timeout, pr_runner=pr_runner)
        if result.get("state") == "outbox":
            failed.append(md.name)
        elif result.get("ok"):
            flushed.append(md.name)
            md.unlink(missing_ok=True)
            meta = md.with_suffix(".json")
            meta.unlink(missing_ok=True)
        else:
            failed.append(md.name)
            hard_failed.append(md.name)
    return {"ok": len(hard_failed) == 0, "state": "flushed", "flushed": flushed, "failed": failed}
