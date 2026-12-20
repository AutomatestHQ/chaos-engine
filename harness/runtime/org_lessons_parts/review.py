"""Hub-side CI validation (REQ-8/15) + verdict-only reviewer (REQ-21). Zero git writes."""
from __future__ import annotations
import json
from pathlib import Path
from typing import Any
from runtime.org_lessons_parts.gates import core_gate_violations, find_contradictions
from runtime.org_lessons_parts.redact import format_findings, scan_lesson
from runtime.org_lessons_parts.schema import (
    ID_RE_FULL,
    is_near_duplicate,
    normalize_trigger,
    split_frontmatter,
    validate_lesson_dict,
)
# REQ-21 generality: repo/path-specific jargon.
REPO_JARGON = (
    "this repo",
    "this repository",
    "my repo",
    "my project",
    "our repo",
    "our codebase",
    "this codebase",
    "this project",
    ".chaos-engine-state",
    ".chaos-engine/",
    "chaosengine",
    "src/",
    "node_modules",
    ".git/",
    "__pycache__",
)
def _names_failing(errors: list[str]) -> list[str]:
    return errors
def validate_hub(hub_dir: Path, *, fix_conflicts: bool = False) -> dict:
    """REQ-8: schema + redaction + dedupe + contradiction + core-gate. Non-zero names files+categories."""
    hub_dir = Path(hub_dir)
    lessons_dir = hub_dir / "lessons"
    errors: list[str] = []
    conflicts: list[dict[str, Any]] = []
    entries: list[tuple[str, dict[str, Any]]] = []
    files = sorted(lessons_dir.glob("*.md")) if lessons_dir.is_dir() else []
    if not files:
        errors.append("schema: lessons/: no lessons found")
    for path in files:
        rel = path.relative_to(hub_dir).as_posix() if path.is_relative_to(hub_dir) else path.name
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            errors.append(f"schema: {rel}: unreadable")
            continue
        fields, body, _fm = split_frontmatter(text)
        file_errors = validate_lesson_dict(fields, body)
        for err in file_errors:
            errors.append(f"{rel}: {err}")
        # REQ-4 redaction re-scan at hub side; never print values
        hits = scan_lesson(fields, body, text, project=hub_dir, allowed_hosts=[])
        for line in format_findings(hits):
            errors.append(f"{rel}: {line}")
        # REQ-15 core-gate-disabling (inspect both frontmatter and body)
        for v in core_gate_violations(fields, body):
            errors.append(f"{rel}: {v}")
        # filename matches id
        stem = path.stem
        if ID_RE_FULL.fullmatch(stem) and fields.get("id") != stem:
            errors.append(f"{rel}: id: filename does not match id field")
        lesson_id = str(fields.get("id") or path.stem)
        entries.append((lesson_id, fields))
    # REQ-6 dedupe across hub
    n = len(entries)
    for i in range(n):
        id_a, a = entries[i]
        for j in range(i + 1, n):
            id_b, b = entries[j]
            if id_a == id_b:
                errors.append(f"dedupe: {id_a}: duplicate id across files")
    # exact duplicate id files
    seen: set[str] = set()
    for lesson_id, _ in entries:
        if lesson_id in seen:
            errors.append(f"dedupe: {lesson_id}: duplicate id")
        seen.add(lesson_id)
    # near-duplicate check
    for i in range(n):
        id_a, a = entries[i]
        for j in range(i + 1, n):
            id_b, b = entries[j]
            if id_a == id_b:
                continue
            if is_near_duplicate(a.get("trigger"), a.get("rule"), b.get("trigger"), b.get("rule")):
                errors.append(f"dedupe: {id_a},{id_b}: near-duplicate (5-word shingling Jaccard >= 0.8)")
    # REQ-15 contradiction
    conflicts = find_contradictions(entries)
    conflict_map: dict[str, set[str]] = {}
    for conflict in conflicts:
        conflict_map.setdefault(conflict["a"], set()).add(conflict["b"])
        conflict_map.setdefault(conflict["b"], set()).add(conflict["a"])
        errors.append(f"contradiction: {conflict['a']},{conflict['b']}: same trigger, different rule -> conflictsWith")
    if fix_conflicts and conflicts:
        _apply_conflicts(hub_dir, conflict_map)
    ok = not errors
    return {"ok": ok, "errors": errors, "conflicts": conflicts, "conflictsWith": {k: sorted(v) for k, v in conflict_map.items()}}
def _apply_conflicts(hub_dir: Path, conflict_map: dict[str, set[str]]) -> None:
    """Set/flag conflictsWith on both sides (REQ-15)."""
    lessons_dir = hub_dir / "lessons"
    for lesson_id, others in conflict_map.items():
        for path in lessons_dir.glob("*.md"):
            try:
                text = path.read_text(encoding="utf-8")
            except OSError:
                continue
            fields, body, _fm = split_frontmatter(text)
            if str(fields.get("id")) != lesson_id:
                continue
            existing = list(fields.get("conflictsWith") or [])
            merged = sorted(set(existing) | set(others))
            if merged != existing:
                fields["conflictsWith"] = merged
                from runtime.org_lessons_parts.schema import emit_lesson
                path.write_text(emit_lesson(fields, body), encoding="utf-8")
def _generality_issues(lesson: dict[str, Any]) -> list[str]:
    """REQ-21: flag repo/path-specific jargon."""
    fields = [str(lesson.get("title") or ""), str(lesson.get("trigger") or ""), str(lesson.get("rule") or ""), str(lesson.get("rationale") or "")]
    text = "\n".join(fields).casefold()
    issues: list[str] = []
    for marker in REPO_JARGON:
        if marker.casefold() in text:
            issues.append(f"generality: repo/path-specific jargon ({marker.strip('/')})")
    # absolute paths are also generality + redaction issues
    for probe in fields:
        import re
        if re.search(r"(?:/Users/|/home/|[A-Za-z]:[\\/])", probe):
            issues.append("generality: absolute filesystem path")
            break
    return issues
def review_proposal(hub_dir: Path, lesson_path: Path | str) -> dict:
    """REQ-21 verdict-only reviewer. ZERO git-merge or branch-write calls."""
    hub_dir = Path(hub_dir)
    lesson_path = Path(lesson_path)
    reasons: list[str] = []
    try:
        text = lesson_path.read_text(encoding="utf-8")
    except OSError:
        return {"verdict": "reject", "reasons": ["schema: file unreadable"]}
    fields, body, _fm = split_frontmatter(text)
    # schema
    schema_errors = validate_lesson_dict(fields, body)
    reasons.extend(schema_errors)
    # generality
    reasons.extend(_generality_issues(fields))
    # redaction re-scan (category+field only; never echo a value)
    hits = scan_lesson(fields, body, text, project=hub_dir, allowed_hosts=[])
    redaction_lines = format_findings(hits)
    reasons.extend(f"redaction: {line}" for line in redaction_lines)
    # core-gate (frontmatter + body)
    reasons.extend(core_gate_violations(fields, body))
    # contradiction + dedup against existing hub lessons
    existing: list[tuple[str, dict[str, Any]]] = []
    lessons_dir = hub_dir / "lessons"
    if lessons_dir.is_dir():
        for path in sorted(lessons_dir.glob("*.md")):
            if path.resolve() == lesson_path.resolve():
                continue
            try:
                ef, _eb, _em = split_frontmatter(path.read_text(encoding="utf-8"))
            except OSError:
                continue
            if isinstance(ef, dict) and ef.get("id"):
                existing.append((str(ef["id"]), ef))
    lesson_id_value = str(fields.get("id") or lesson_path.stem)
    # dedup
    dedup_issues: list[str] = []
    for other_id, other in existing:
        if other_id == lesson_id_value:
            dedup_issues.append(f"dedupe: duplicate id {other_id}")
        if is_near_duplicate(fields.get("trigger"), fields.get("rule"), other.get("trigger"), other.get("rule")):
            dedup_issues.append(f"dedupe: near-duplicate of {other_id}")
    reasons.extend(dedup_issues)
    # contradiction
    with_self = [(lesson_id_value, fields), *existing]
    contradictions = find_contradictions(with_self)
    contradiction_issues = [c for c in contradictions if lesson_id_value in (c["a"], c["b"])]
    reasons.extend(f"contradiction: {c['a']},{c['b']}: same trigger, different rule" for c in contradiction_issues)
    hard_reject = bool(schema_errors or redaction_lines or any(r.startswith("core-gate") for r in reasons) or any(r.startswith("schema") for r in reasons))
    if hard_reject:
        verdict = "reject"
    elif reasons:
        verdict = "request-changes"
    else:
        verdict = "approve-candidate"
    return {"verdict": verdict, "reasons": sorted(set(reasons))}
