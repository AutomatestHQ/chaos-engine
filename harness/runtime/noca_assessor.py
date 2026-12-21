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
  if not isinstance(reqs, list) or not isinstance(cites, list) or not reqs or not cites or any(not isinstance(r, dict) or r.get("status") not in STATUSES for r in reqs):
    return {"ok": False, "code": "assessment_evidence_invalid"}
  for cite in cites:
    if not isinstance(cite, dict) or (cite.get("step_id"), cite.get("observation_id")) not in receipts:
      return {"ok": False, "code": "assessment_evidence_invalid"}
  if any(r.get("status") != "satisfied" for r in reqs):
    return {"ok": False, "code": "unmet"}
  if not semantic_ok:
    return {"ok": False, "code": "irrelevant_citation"}
  recorded = str(doc.get("handoff_sha256") or "").strip()
  if not recorded:
    return {"ok": False, "code": "handoff_sha256_drift"}
  live = hashlib.sha256()
  for name in sorted(artifacts):
    p = Path(artifacts[name])
    if p.is_symlink() or not p.is_file():
      return {"ok": False, "code": "assessment_evidence_invalid"}
    raw = p.read_bytes()
    live.update(f"{name}:{len(raw)}:".encode("utf-8") + raw)
  if recorded != live.hexdigest():
    return {"ok": False, "code": "handoff_sha256_drift"}
  return {"ok": True, "code": "satisfied", "digest": live.hexdigest()}
def assess_with_retries(
  attempts: list[dict], *, receipts: dict, artifacts: dict[str, Path],
  max_retries: int = 2, wal_conn=None, act_id: str = "", semantic_ok: bool = True,
) -> dict:
  limit = max(1, 1 + int(max_retries))
  last: dict = {"ok": False, "code": "assessment_evidence_invalid"}
  for idx, doc in enumerate(attempts[:limit], 1):
    if wal_conn is not None:
      from runtime.wal_journal import begin_mutating_effect, complete_mutating_effect, tool_call_digest
      sha = tool_call_digest("noca_assess", {"attempt": idx, "doc": doc if isinstance(doc, dict) else str(doc)})
      st = begin_mutating_effect(wal_conn, act_id or "noca-assess", idx, sha)
      if st.get("replay"):
        ok = st.get("result_digest") == hashlib.sha256(b"satisfied").hexdigest()
        return {**last, "ok": ok, "code": "replayed", "replay": True, "attempts": idx, "retries": idx - 1}
      last = assess(doc, receipts=receipts, artifacts=artifacts, semantic_ok=semantic_ok)
      complete_mutating_effect(wal_conn, act_id or "noca-assess", idx, sha, hashlib.sha256(str(last.get("code") or "").encode()).hexdigest())
    else:
      last = assess(doc, receipts=receipts, artifacts=artifacts, semantic_ok=semantic_ok)
    st_hint = str(doc.get("status") or "") if isinstance(doc, dict) else ""
    if last.get("ok") or not replay_decision(st_hint)["replay"]:
      return {**last, "attempts": idx, "retries": idx - 1}
  count = min(len(attempts), limit)
  return {**last, "attempts": count, "retries": max(0, count - 1)}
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
