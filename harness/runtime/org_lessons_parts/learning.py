"""S1 automatic proposals from Learning Session retros (REQ-20).

One-time per-machine consent; default deny. Routed through REQ-4 redaction +
REQ-7 dedup into outbox; never auto-pushed.
"""
from __future__ import annotations
import json
from pathlib import Path
from typing import Any
CONSENT_ALLOW = "allow"
CONSENT_DENY = "deny"
DEFAULT_MAX_DRAFTS = 3
EVIDENCE_SUMMARY = "Verified heuristic from a local Learning Session retro; proposed for hub review."
def _consent_path(consent_path: Path | None) -> Path:
    if consent_path is not None:
        return Path(consent_path)
    from runtime import user_paths
    return user_paths.config_dir() / "org-hub-consent.json"
def read_consent(consent_path: Path | None = None) -> str:
    """Default deny if missing or 'deny'."""
    path = _consent_path(consent_path)
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return CONSENT_DENY
    if isinstance(document, str):
        return CONSENT_ALLOW if document.strip().lower() == CONSENT_ALLOW else CONSENT_DENY
    if not isinstance(document, dict):
        return CONSENT_DENY
    value = None
    for key in ("decision", "consent", "status", "orgHub", "org-hub"):
        if key in document:
            value = document[key]
            break
    if isinstance(value, bool):
        return CONSENT_ALLOW if value else CONSENT_DENY
    if isinstance(value, str) and value.strip().lower() == CONSENT_ALLOW:
        return CONSENT_ALLOW
    return CONSENT_DENY
def _note_text(item: Any) -> str:
    if isinstance(item, str):
        return item.strip()
    if isinstance(item, dict):
        for key in ("lesson", "text", "note", "summary", "insight", "rule", "title", "body"):
            value = item.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return ""
def _note_is_verified(item: Any) -> bool:
    """Verified heuristics/insights only; quarantined items are skipped."""
    if not isinstance(item, dict):
        return True
    try:
        from runtime import memory_provenance
        if "origin" in item or "trust" in item or "provenance" in item:
            return bool(memory_provenance.is_retrievable(item))
    except Exception:  # noqa: BLE001
        return True
    return True
def _verified_heuristics(project: Path) -> list[str]:
    """Verified heuristics/insights from the local store."""
    path = Path(project) / ".chaos-engine-state" / "heuristics" / "index.json"
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return []
    items = document.get("items") if isinstance(document, dict) else None
    if not isinstance(items, list):
        return []
    try:
        from runtime import memory_provenance
    except ImportError:
        return []
    out: list[str] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        if not memory_provenance.is_retrievable(item):
            continue
        text = str(item.get("text") or item.get("lesson") or item.get("summary") or "").strip()
        if text:
            out.append(text)
    return out
def _build_draft(text: str, *, harness_version: str) -> dict[str, Any] | None:
    from datetime import date
    from runtime.org_lessons_parts.schema import lesson_id, source_hash
    cleaned = " ".join(text.split())
    if not cleaned:
        return None
    title = cleaned[:80].rstrip()
    trigger = cleaned[:120].rstrip()
    rule = cleaned
    rid = lesson_id(rule, trigger)
    return {
        "schema": 1,
        "id": rid,
        "title": title or "Learning-session lesson",
        "scope": {"level": "org"},
        "trigger": trigger or title,
        "rule": rule,
        "rationale": "Verified heuristic or project-track note from a Learning Session retro.",
        "evidence": [{"kind": "review", "summary": EVIDENCE_SUMMARY}],
        "confidence": "low",
        "confirmations": 1,
        "status": "proposed",
        "enforcement": "advisory",
        "supersedes": [],
        "conflictsWith": [],
        "sourceHash": source_hash(cleaned),
        "harnessVersion": harness_version,
        "created": date.today().isoformat(),
        "provenance": {"origin": "org-hub", "trust": "verified", "verifiedBy": "learning-session", "verifiedAt": date.today().isoformat()},
    }
def draft_from_learning_session(
    project: Path,
    notes: list[Any],
    *,
    consent_path: Path | None = None,
    max_drafts: int = DEFAULT_MAX_DRAFTS,
) -> list[dict[str, Any]]:
    """Wire project-track notes + verified heuristics into redacted, deduped outbox drafts.

    Under deny / unset consent -> 0 drafts. Under allow -> at most ``max_drafts``
    (default 3) per session. Never auto-pushed. Returns list of created drafts.
    """
    project = Path(project)
    if read_consent(consent_path) != CONSENT_ALLOW:
        return []  # default deny
    from runtime.org_lessons_parts.config import load_config
    from runtime.org_lessons_parts.pack import harness_version
    from runtime.org_lessons_parts.propose import _outbox_write, _quarantine
    from runtime.org_lessons_parts.redact import scan_lesson
    from runtime.org_lessons_parts.schema import emit_lesson, validate_lesson_dict
    hv = harness_version()
    candidates: list[str] = []
    for item in notes or []:
        if isinstance(item, dict):
            trust = str(item.get("trust") or "").lower()
            prov = item.get("provenance") if isinstance(item.get("provenance"), dict) else {}
            if trust == "quarantined" or str(prov.get("trust") or "").lower() == "quarantined":
                continue
            track = str(item.get("track") or "project").lower()
            # REQ-20: project-track notes (_upstream_plan `project` items) + verified heuristics/insights
            if track not in {"project", "", "verified", "heuristic", "insight"}:
                continue
            if track not in {"project", ""} and not _note_is_verified(item):
                continue
        text = _note_text(item)
        if text:
            candidates.append(text)
    candidates.extend(_verified_heuristics(project))
    allowed_hosts: list[str] = []
    try:
        cfg = load_config(project)
        if cfg is not None:
            allowed_hosts = list(cfg.allowedHosts)
    except Exception:  # noqa: BLE001
        allowed_hosts = []
    existing_ids = _existing_ids(project)
    created: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for text in candidates:
        if len(created) >= max_drafts:
            break
        draft = _build_draft(text, harness_version=hv)
        if draft is None:
            continue
        rid = draft["id"]
        if rid in seen_ids or rid in existing_ids:
            continue
        # REQ-7 dedup (near-dup) against outbox + synced + hub
        if _near_dup_existing(project, draft):
            continue
        if validate_lesson_dict(draft, ""):
            continue
        canonical = emit_lesson(draft)
        # REQ-4 redaction gate; on hit -> quarantine, NOT outbox
        hits = scan_lesson(draft, "", canonical, project=project, allowed_hosts=allowed_hosts)
        if hits:
            _quarantine(project, canonical, [f"{h.category}: {h.field}" for h in hits], name=rid)
            continue
        out = _outbox_write(project, rid, canonical, status="ready")
        created.append({"id": rid, "path": str(out), "status": "proposed"})
        seen_ids.add(rid)
    return created
def _near_dup_existing(project: Path, draft: dict[str, Any]) -> bool:
    try:
        from runtime.org_lessons_parts.schema import is_near_duplicate
        from runtime import user_overlay
    except ImportError:
        return False
    roots = [project / ".chaos-engine-state" / "org-hub" / "outbox"]
    try:
        roots.append(user_overlay.project_overlay(project) / "org-lessons")
    except Exception:  # noqa: BLE001
        pass
    for root in roots:
        if not root.is_dir():
            continue
        for path in root.rglob("*.md"):
            try:
                from runtime.org_lessons_parts.schema import split_frontmatter
                fields, _b, _f = split_frontmatter(path.read_text(encoding="utf-8"))
            except OSError:
                continue
            if is_near_duplicate(draft.get("trigger"), draft.get("rule"), fields.get("trigger"), fields.get("rule")):
                return True
    return False
def _existing_ids(project: Path) -> set[str]:
    ids: set[str] = set()
    outbox = project / ".chaos-engine-state" / "org-hub" / "outbox"
    if outbox.is_dir():
        for path in outbox.glob("*.md"):
            ids.add(path.stem)
    try:
        from runtime import user_overlay
        org_lessons = user_overlay.project_overlay(project) / "org-lessons"
    except Exception:  # noqa: BLE001
        org_lessons = project / ".chaos-engine-user" / "org-lessons"
    if org_lessons.is_dir():
        for pack in org_lessons.rglob("PACK.json"):
            try:
                doc = json.loads(pack.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, json.JSONDecodeError):
                continue
            for item in doc.get("active") or []:
                if isinstance(item, dict) and item.get("id"):
                    ids.add(str(item["id"]))
    return ids
