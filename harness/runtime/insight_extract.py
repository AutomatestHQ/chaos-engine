#!/usr/bin/env python3
"""Insight bank from success/failure pairs (#6544; ExpeL + ReasoningBank)."""
from __future__ import annotations
import argparse
import hashlib
import json
import math
import re
import time
from pathlib import Path
from typing import Any
import sys
def _ce_load_module(module_name: str, path, *, cache: bool = False, check_mtime: bool = False):
    try:
        from hooks import _part_loader
    except ImportError:
        _r = str(Path(__file__).resolve().parents[1])
        if _r not in sys.path:
            sys.path.insert(0, _r)
        from hooks import _part_loader
    return _part_loader.load_module(module_name, path, cache=cache, check_mtime=check_mtime)
SCHEMA_VERSION = 1
INDEX_RELATIVE = Path(".chaos-engine-state") / "insights" / "index.json"
MAX_INSIGHTS = 32
MAX_EXPERIENCES = 64
DEFAULT_TOP = 3
MAX_TEXT = 160
MAX_TASK_KEY = 64
INITIAL_IMPORTANCE = 2
OUTCOMES = frozenset({"success", "failure"})
KINDS = frozenset({"pair", "failure-distilled", "success-chunk"})
OPERATORS = frozenset({"ADD", "EDIT", "UPVOTE", "DOWNVOTE"})
PRIVATE = (
    re.compile(
        r"(?i)(?:gh[oprsu]_|github_pat_|sk-|api[_-]?key|password|secret|token)"
        r"[A-Za-z0-9_:=./+\-]{8,}"
    ),
    re.compile(r"(?i)(?:[A-Z]:\\|/(?:home|users|root|private|opt)/)"),
    re.compile(r"(?i)https?://"),
    re.compile(r"(?i)\b(?:raw\s+)?(?:system\s+)?prompt\b|\btranscript\b|\btraceback\b"),
    re.compile(r"`"),
    re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE),
)
def _provenance():
    import importlib.util as _ilu
    path = Path(__file__).resolve().with_name("memory_provenance.py")
    mod = _ce_load_module("chaos_engine_memory_provenance", path)
    return mod
def _heuristics():
    import importlib.util as _ilu
    path = Path(__file__).resolve().with_name("heuristics.py")
    mod = _ce_load_module("chaos_engine_heuristics", path)
    return mod
def project_root(start: Path | None = None) -> Path:
    here = (start or Path.cwd()).resolve()
    for candidate in (here, *here.parents):
        if (
            (candidate / ".chaos-engine").is_dir()
            or (candidate / "harness" / "tool.py").is_file()
            or (candidate / "installer" / "install.py").is_file()
        ):
            return candidate
    return here
def index_path(project: Path | None = None) -> Path:
    return project_root(project) / INDEX_RELATIVE
def _empty() -> dict[str, Any]:
    return {
        "schemaVersion": SCHEMA_VERSION,
        "updatedAt": 0,
        "experiences": [],
        "insights": [],
    }
def _sanitize_text(value: str) -> str:
    cleaned = re.sub(r"\s+", " ", str(value or "").strip())
    if not cleaned or len(cleaned) > MAX_TEXT:
        raise ValueError("insight text missing or oversized")
    if any(pattern.search(cleaned) for pattern in PRIVATE):
        raise ValueError("insight privacy gate rejected text")
    return cleaned
def _sanitize_task_key(value: str) -> str:
    cleaned = re.sub(r"[^a-z0-9._/-]+", "-", str(value or "").strip().casefold())
    cleaned = cleaned.strip("-./")[:MAX_TASK_KEY]
    if not cleaned:
        raise ValueError("task key required")
    return cleaned
def _importance(item: dict[str, Any]) -> int:
    value = item.get("importance", 0)
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        return 0
    return value
def load_index(project: Path | None = None) -> dict[str, Any]:
    path = index_path(project)
    if not path.is_file():
        return _empty()
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return _empty()
    if not isinstance(document, dict):
        return _empty()
    if not isinstance(document.get("insights"), list):
        document["insights"] = []
    if not isinstance(document.get("experiences"), list):
        document["experiences"] = []
    document["schemaVersion"] = SCHEMA_VERSION
    return document
def save_index(document: dict[str, Any], project: Path | None = None) -> Path:
    path = index_path(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = dict(document)
    payload["schemaVersion"] = SCHEMA_VERSION
    payload["updatedAt"] = int(time.time())
    insights = payload.get("insights")
    experiences = payload.get("experiences")
    if not isinstance(insights, list):
        insights = []
    if not isinstance(experiences, list):
        experiences = []
    payload["insights"] = insights[-MAX_INSIGHTS:]
    payload["experiences"] = experiences[-MAX_EXPERIENCES:]
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path
def _find_insight(document: dict[str, Any], insight_id: str) -> dict[str, Any]:
    cleaned = str(insight_id or "").strip()
    if not cleaned:
        raise ValueError("insight id required")
    for item in document.get("insights") or []:
        if isinstance(item, dict) and item.get("id") == cleaned:
            return item
    raise ValueError(f"unknown insight id: {cleaned}")
def _task_outcomes(document: dict[str, Any], task_key: str) -> set[str]:
    found: set[str] = set()
    for item in document.get("experiences") or []:
        if not isinstance(item, dict):
            continue
        if item.get("taskKey") != task_key:
            continue
        outcome = item.get("outcome")
        if outcome in OUTCOMES:
            found.add(str(outcome))
    return found
def record_experience(
    task_key: str,
    outcome: str,
    summary: str,
    *,
    origin: str = "learning-session",
    project: Path | None = None,
) -> dict[str, Any]:
    """Append one success or failure experience for a task key."""
    key = _sanitize_task_key(task_key)
    name = str(outcome or "").strip().casefold()
    if name not in OUTCOMES:
        raise ValueError("outcome must be success or failure")
    cleaned = _sanitize_text(summary)
    experience_id = hashlib.sha256(
        f"{key}|{name}|{cleaned}".encode("utf-8")
    ).hexdigest()[:24]
    document = load_index(project)
    experiences = document.setdefault("experiences", [])
    if not isinstance(experiences, list):
        experiences = []
        document["experiences"] = experiences
    for existing in experiences:
        if isinstance(existing, dict) and existing.get("id") == experience_id:
            return existing
    item = {
        "id": experience_id,
        "taskKey": key,
        "outcome": name,
        "summary": cleaned,
        "at": int(time.time()),
        **_provenance().stamp_fields(origin=origin),
    }
    experiences.append(item)
    document["experiences"] = experiences[-MAX_EXPERIENCES:]
    save_index(document, project)
    return item
def _append_insight(
    document: dict[str, Any],
    *,
    text: str,
    kind: str,
    task_key: str | None,
    origin: str,
    project: Path | None,
) -> dict[str, Any]:
    if kind not in KINDS:
        raise ValueError("invalid insight kind")
    cleaned = _sanitize_text(text)
    insight_id = hashlib.sha256(f"{kind}|{cleaned}".encode("utf-8")).hexdigest()[:24]
    insights = document.setdefault("insights", [])
    if not isinstance(insights, list):
        insights = []
        document["insights"] = insights
    for existing in insights:
        if isinstance(existing, dict) and existing.get("id") == insight_id:
            existing["importance"] = _importance(existing) + 1
            existing["at"] = int(time.time())
            save_index(document, project)
            return existing
    from runtime import yield_stats
    item = {
        "id": insight_id,
        "text": cleaned,
        "claimHash": yield_stats.compute_claim_hash(cleaned),
        "kind": kind,
        "importance": INITIAL_IMPORTANCE,
        "at": int(time.time()),
        **_provenance().stamp_fields(origin=origin),
    }
    if task_key is not None:
        item["taskKey"] = task_key
    insights.append(item)
    document["insights"] = insights[-MAX_INSIGHTS:]
    save_index(document, project)
    return item
def record_pair_insight(
    task_key: str,
    text: str,
    *,
    origin: str = "learning-session",
    project: Path | None = None,
) -> dict[str, Any]:
    """ADD insight from a success/failure pair for the same task key (ExpeL)."""
    key = _sanitize_task_key(task_key)
    document = load_index(project)
    outcomes = _task_outcomes(document, key)
    if "success" not in outcomes or "failure" not in outcomes:
        raise ValueError("pair insight requires success and failure experiences")
    return _append_insight(
        document,
        text=text,
        kind="pair",
        task_key=key,
        origin=origin,
        project=project,
    )
def distill_failure(
    task_key: str,
    text: str,
    *,
    origin: str = "learning-session",
    project: Path | None = None,
) -> dict[str, Any]:
    """ADD a preventative strategy from a failure (ReasoningBank)."""
    key = _sanitize_task_key(task_key)
    document = load_index(project)
    outcomes = _task_outcomes(document, key)
    if "failure" not in outcomes:
        raise ValueError("failure distill requires a failure experience")
    return _append_insight(
        document,
        text=text,
        kind="failure-distilled",
        task_key=key,
        origin=origin,
        project=project,
    )
def record_success_chunk(
    text: str,
    *,
    origin: str = "learning-session",
    project: Path | None = None,
) -> dict[str, Any]:
    """ADD insight distilled from a chunk of successes (ExpeL success critique)."""
    document = load_index(project)
    return _append_insight(
        document,
        text=text,
        kind="success-chunk",
        task_key=None,
        origin=origin,
        project=project,
    )
def apply_operator(
    operator: str,
    *,
    insight_id: str | None = None,
    text: str | None = None,
    project: Path | None = None,
) -> dict[str, Any] | None:
    """Apply ADD/EDIT/UPVOTE/DOWNVOTE. DOWNVOTE at 0 removes the insight."""
    op = str(operator or "").strip().upper()
    if op not in OPERATORS:
        raise ValueError("operator must be ADD, EDIT, UPVOTE, or DOWNVOTE")
    document = load_index(project)
    if op == "ADD":
        if text is None:
            raise ValueError("ADD requires text")
        return _append_insight(
            document,
            text=text,
            kind="success-chunk",
            task_key=None,
            origin="learning-session",
            project=project,
        )
    item = _find_insight(document, str(insight_id or ""))
    if op == "UPVOTE":
        item["importance"] = _importance(item) + 1
        item["at"] = int(time.time())
        save_index(document, project)
        return item
    if op == "EDIT":
        if text is None:
            raise ValueError("EDIT requires text")
        from runtime import yield_stats
        cleaned_edit = _sanitize_text(text)
        old_hash = str(item.get("claimHash") or yield_stats.compute_claim_hash(str(item.get("text") or "")))
        new_hash = yield_stats.compute_claim_hash(cleaned_edit)
        if old_hash != new_hash:
            raw_hist = item.get("epochHistory")
            history = [h for h in raw_hist if isinstance(h, dict)] if isinstance(raw_hist, list) else []
            history.append({"claimHash": old_hash, "importance": _importance(item)})
            item["epochHistory"] = history[-8:]
            item["revalidationRequired"] = True
        item["text"] = cleaned_edit
        item["claimHash"] = new_hash
        item["importance"] = _importance(item) + 1
        item["at"] = int(time.time())
        save_index(document, project)
        return item
    next_score = _importance(item) - 1
    insights = document.get("insights") or []
    if not isinstance(insights, list):
        raise ValueError("insight store corrupted")
    if next_score <= 0:
        document["insights"] = [
            entry
            for entry in insights
            if not (isinstance(entry, dict) and entry.get("id") == item.get("id"))
        ]
        save_index(document, project)
        return None
    item["importance"] = next_score
    item["at"] = int(time.time())
    save_index(document, project)
    return item
def retrieve_top(top: int = DEFAULT_TOP, project: Path | None = None) -> list[dict[str, Any]]:
    """Return ≤top retrievable insights by importance, then recency."""
    if top < 1:
        raise ValueError("top must be >= 1")
    insights = load_index(project).get("insights") or []
    if not isinstance(insights, list):
        return []
    eligible = [
        item
        for item in insights
        if isinstance(item, dict) and isinstance(item.get("text"), str)
    ]
    retrievable = _provenance().filter_retrievable(eligible)
    retrievable.sort(
        key=lambda item: (_importance(item), int(item.get("at") or 0)),
        reverse=True,
    )
    return retrievable[:top]
def promote_to_playbook(
    insight_id: str,
    *,
    project: Path | None = None,
) -> dict[str, Any]:
    """Copy a promotable insight into the heuristics playbook."""
    document = load_index(project)
    item = _find_insight(document, insight_id)
    if not _provenance().is_promotable(item):
        raise ValueError("insight not promotable")
    origin = str(item.get("origin") or "learning-session")
    return _heuristics().add_heuristic(
        str(item["text"]),
        source="insight-extract",
        origin=origin,
        project=project,
    )
ISSUES_RELATIVE = Path(".chaos-engine-state") / "insights" / "issues.json"
def _tokenize_bm25(text: str) -> list[str]:
    return re.findall(r"[a-z0-9_]+", str(text or "").casefold())
def _bm25_and_cosine(a_text: str, b_text: str, *, k1: float = 1.5, b: float = 0.75) -> tuple[float, float]:
    ta, tb = _tokenize_bm25(a_text), _tokenize_bm25(b_text)
    if not ta or not tb:
        return 0.0, 0.0
    ca: dict[str, int] = {}
    cb: dict[str, int] = {}
    for t in ta:
        ca[t] = ca.get(t, 0) + 1
    for t in tb:
        cb[t] = cb.get(t, 0) + 1
    avgdl = (len(ta) + len(tb)) / 2.0
    bm25 = 0.0
    for term, tf in ca.items():
        if term in cb:
            denom = tf + k1 * (1.0 - b + b * len(ta) / max(avgdl, 1.0))
            bm25 += (tf * (k1 + 1.0)) / max(denom, 1e-9)
    dot = sum(ca[t] * cb[t] for t in ca if t in cb)
    na = math.sqrt(sum(v * v for v in ca.values()))
    nb = math.sqrt(sum(v * v for v in cb.values()))
    return bm25, (dot / max(na * nb, 1e-9))
def build_tbm_clusters(receipts: list[dict[str, Any]], *, max_fan_in: int = 10, max_chars: int = 120_000) -> dict[str, Any]:
    """EnvOpt Traceable Behavioral Map (<=10 fan-in, 120 KB cap, immutable source_trace_ids, 10% audit pass)."""
    groups: dict[tuple[str, str, str, str], list[dict[str, Any]]] = {}
    for rec in receipts:
        key = (str(rec.get("domain", "general")), str(rec.get("environment_surface", "cli")), str(rec.get("task_behavior", "unknown")), str(rec.get("failure_behavior", "none")))
        groups.setdefault(key, []).append(rec)
    clusters: list[dict[str, Any]] = []
    for key, rows in groups.items():
        pos = 0
        while pos < len(rows):
            chunk, ids, used = [], [], 0
            for r in rows[pos:pos + max(1, max_fan_in)]:
                sz = len(json.dumps(r))
                if chunk and used + sz > max_chars:
                    break
                chunk.append(r)
                ids.append(str(r.get("trace_id") or r.get("session_id") or f"idx:{pos + len(chunk)}"))
                used += sz
            pos += max(1, len(chunk))
            clusters.append({"domain": key[0], "environment_surface": key[1], "task_behavior": key[2], "failure_behavior": key[3], "source_trace_ids": ids, "count": len(chunk)})
    audit_count = max(1, math.ceil(len(clusters) * 0.10)) if clusters else 0
    return {"clusters": clusters, "audit_sample": clusters[:audit_count]}
def deduplicate_candidates(candidates: list[dict[str, Any]], *, dup_cosine: float = 0.97, merge_cosine: float = 0.85) -> dict[str, list[dict[str, Any]]]:
    """Resource2Skill (source_hash, symbol_set) pre-grouping + BM25/cosine dup/sibling merge."""
    kept: list[dict[str, Any]] = []
    duplicates: list[dict[str, Any]] = []
    merged: list[dict[str, Any]] = []
    seen_exact: set[tuple[str, tuple[str, ...]]] = set()
    for cand in candidates:
        sig = (str(cand.get("source_hash", "")), tuple(sorted(str(s) for s in (cand.get("referenced_symbols") or ()))))
        if sig[0] and sig in seen_exact:
            duplicates.append(cand)
            continue
        txt = str(cand.get("text") or "")
        dup, sib = False, False
        for prev in kept:
            _, cos = _bm25_and_cosine(txt, str(prev.get("text") or ""))
            if cos >= dup_cosine:
                dup = True
                break
            if cos >= merge_cosine:
                sib = True
                break
        if dup:
            duplicates.append(cand)
        elif sib:
            merged.append(cand)
        else:
            if sig[0]:
                seen_exact.add(sig)
            kept.append(cand)
    return {"kept": kept, "merged": merged, "duplicates": duplicates}
def update_adias_issue(
    issue_id: str,
    signature_sha256: str,
    *,
    status: str = "open",
    taint_level: str = "clean_local",
    session_id: str = "",
    prompt_hash: str = "",
    raw_trace_slice_ptr: dict[str, Any] | None = None,
    candidate_id: str | None = None,
    project: Path | None = None,
) -> dict[str, Any]:
    """ADIAS persistent failure ledger + BadEvolve >=2 clean-session corroboration firewall."""
    if status not in {"open", "mitigated", "regressed"}:
        raise ValueError(f"invalid ADIAS status: {status}")
    path = project_root(project) / ISSUES_RELATIVE
    data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {"issues": {}}
    rec = data["issues"].get(issue_id) or {"issue_id": issue_id, "signature_sha256": signature_sha256, "status": status, "attempted_candidate_ids": [], "raw_trace_slice_ptrs": [], "clean_sessions": [], "clean_prompts": [], "quarantined": False}
    if rec.get("signature_sha256") != signature_sha256:
        raise ValueError(f"signature_sha256 mismatch for ADIAS issue {issue_id}")
    rec["status"] = status
    if taint_level != "clean_local":
        rec["quarantined"] = True
    else:
        if session_id and session_id not in rec["clean_sessions"]:
            rec["clean_sessions"].append(session_id)
        if prompt_hash and prompt_hash not in rec["clean_prompts"]:
            rec["clean_prompts"].append(prompt_hash)
    if candidate_id and candidate_id not in rec["attempted_candidate_ids"]:
        rec["attempted_candidate_ids"].append(candidate_id)
    if raw_trace_slice_ptr:
        rec["raw_trace_slice_ptrs"].append(raw_trace_slice_ptr)
    rec["corroboration_count"] = len(rec["clean_sessions"])
    rec["promotion_allowed"] = (not rec["quarantined"]) and rec["corroboration_count"] >= 2 and len(rec["clean_prompts"]) >= 2
    data["issues"][issue_id] = rec
    import os as _os, tempfile as _tf
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = _tf.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        _os.chmod(tmp, 0o600)
        with _os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(data, indent=2, sort_keys=True) + "\n")
        _os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return rec
def doctor_insights_summary(project: Path | None = None) -> dict[str, Any]:
    document = load_index(project)
    insights = document.get("insights") or []
    experiences = document.get("experiences") or []
    insight_list = insights if isinstance(insights, list) else []
    experience_list = experiences if isinstance(experiences, list) else []
    return {
        "schemaVersion": SCHEMA_VERSION,
        "kind": "insight-extract-summary",
        "insightCount": len(insight_list),
        "experienceCount": len(experience_list),
        "status": "healthy" if insight_list or experience_list else "absent",
        "updatedAt": document.get("updatedAt"),
        "importanceTotal": sum(
            _importance(item) for item in insight_list if isinstance(item, dict)
        ),
        "promotable": sum(
            1
            for item in insight_list
            if isinstance(item, dict) and _provenance().is_promotable(item)
        ),
    }
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    experience = sub.add_parser("experience")
    experience.add_argument("--task-key", required=True)
    experience.add_argument("--outcome", required=True, choices=sorted(OUTCOMES))
    experience.add_argument("--summary", required=True)
    experience.add_argument("--origin", default="learning-session")
    experience.add_argument("--project", type=Path, default=None)
    pair = sub.add_parser("pair")
    pair.add_argument("--task-key", required=True)
    pair.add_argument("--text", required=True)
    pair.add_argument("--origin", default="learning-session")
    pair.add_argument("--project", type=Path, default=None)
    failure = sub.add_parser("distill-failure")
    failure.add_argument("--task-key", required=True)
    failure.add_argument("--text", required=True)
    failure.add_argument("--origin", default="learning-session")
    failure.add_argument("--project", type=Path, default=None)
    op = sub.add_parser("operator")
    op.add_argument("--op", required=True, choices=sorted(OPERATORS))
    op.add_argument("--id", default=None)
    op.add_argument("--text", default=None)
    op.add_argument("--project", type=Path, default=None)
    top = sub.add_parser("retrieve")
    top.add_argument("--top", type=int, default=DEFAULT_TOP)
    top.add_argument("--project", type=Path, default=None)
    promote = sub.add_parser("promote")
    promote.add_argument("--id", required=True)
    promote.add_argument("--project", type=Path, default=None)
    summary = sub.add_parser("summary")
    summary.add_argument("--project", type=Path, default=None)
    args = parser.parse_args(argv)
    try:
        if args.command == "experience":
            print(
                json.dumps(
                    record_experience(
                        args.task_key,
                        args.outcome,
                        args.summary,
                        origin=args.origin,
                        project=args.project,
                    ),
                    sort_keys=True,
                )
            )
            return 0
        if args.command == "pair":
            print(
                json.dumps(
                    record_pair_insight(
                        args.task_key,
                        args.text,
                        origin=args.origin,
                        project=args.project,
                    ),
                    sort_keys=True,
                )
            )
            return 0
        if args.command == "distill-failure":
            print(
                json.dumps(
                    distill_failure(
                        args.task_key,
                        args.text,
                        origin=args.origin,
                        project=args.project,
                    ),
                    sort_keys=True,
                )
            )
            return 0
        if args.command == "operator":
            result = apply_operator(
                args.op,
                insight_id=args.id,
                text=args.text,
                project=args.project,
            )
            print(json.dumps(result, sort_keys=True))
            return 0
        if args.command == "retrieve":
            print(json.dumps({"items": retrieve_top(args.top, args.project)}, sort_keys=True))
            return 0
        if args.command == "promote":
            print(
                json.dumps(
                    promote_to_playbook(args.id, project=args.project),
                    sort_keys=True,
                )
            )
            return 0
        print(json.dumps(doctor_insights_summary(args.project), sort_keys=True))
        return 0
    except ValueError as error:
        print(str(error), file=__import__("sys").stderr)
        return 2
if __name__ == "__main__":
    raise SystemExit(main())
