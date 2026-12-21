"""Toolless RequirementOutcome citation gate and two-tier step ledger (#1119)."""
from __future__ import annotations
import hashlib
from pathlib import Path

STATUSES = frozenset({"satisfied", "unmet", "unknown"})
ALLOWED = frozenset({"requirements", "citations", "handoff_sha256"})


def assess(doc: dict, *, receipts: dict, artifacts: dict[str, Path], semantic_ok: bool = True) -> dict:
    if not isinstance(doc, dict) or set(doc) - ALLOWED:
        return {"ok": False, "code": "assessment_evidence_invalid", "retries": 0}
    reqs = doc.get("requirements") or []
    cites = doc.get("citations") or []
    if not reqs or any(r.get("status") not in STATUSES for r in reqs if isinstance(r, dict)):
        return {"ok": False, "code": "assessment_evidence_invalid"}
    for cite in cites:
        key = (cite.get("step_id"), cite.get("observation_id"))
        if key not in receipts:
            return {"ok": False, "code": "assessment_evidence_invalid"}
    if any(r.get("status") != "satisfied" for r in reqs):
        return {"ok": False, "code": "unmet"}
    if not semantic_ok:
        return {"ok": False, "code": "irrelevant_citation"}
    recorded = str(doc.get("handoff_sha256") or "")
    live = hashlib.sha256()
    for name in sorted(artifacts):
        live.update(Path(artifacts[name]).read_bytes())
    if recorded and recorded != live.hexdigest():
        return {"ok": False, "code": "handoff_sha256_drift"}
    return {"ok": True, "code": "satisfied", "digest": live.hexdigest()}


def step_ledger(steps: list[dict], *, dependencies: set[str]) -> dict:
    cited, brief = [], []
    for step in steps:
        text = str(step.get("fact") or "")
        if str(step.get("id")) in dependencies:
            cited.append(text[:2000])
        else:
            brief.append(text[:240])
    blob = "\n".join(cited)[:2000]
    return {"cited": blob, "brief": brief, "citable_as_own_evidence": True}


def replay_decision(status: str) -> dict:
    if str(status or "") == "uncertain":
        return {"replay": False, "reason": "uncertain_mutation_no_blind_replay"}
    return {"replay": True, "reason": "settled"}


def step_details(raw: str, page: int = 0) -> dict:
    start = max(0, page) * 6000
    return {"page": page, "text": raw[start:start + 6000], "citable_as_own_evidence": False}
