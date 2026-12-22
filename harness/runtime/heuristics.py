#!/usr/bin/env python3
"""ERL-style evolving playbook — retrieve once per task (#5656 / #6532)."""
from __future__ import annotations
import argparse
import hashlib
import json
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
def _provenance():
    import importlib.util as _ilu
    path = Path(__file__).resolve().with_name("memory_provenance.py")
    mod = _ce_load_module("chaos_engine_memory_provenance", path)
    return mod
SCHEMA_VERSION = 1
INDEX_RELATIVE = Path(".chaos-engine-state") / "heuristics" / "index.json"
MAX_STORE = 32
DEFAULT_TOP = 3
MAX_TEXT = 160
FEEDBACK_OUTCOMES = frozenset({"helpful", "harmful"})
def _net_score(item: dict[str, Any]) -> int:
    return _counter(item, "helpful") - _counter(item, "harmful")
def _counter(item: dict[str, Any], key: str) -> int:
    value = item.get(key, 0)
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        return 0
    return value
def _find_item(document: dict[str, Any], item_id: str) -> dict[str, Any]:
    cleaned = str(item_id or "").strip()
    if not cleaned:
        raise ValueError("item id required")
    items = document.get("items") or []
    if not isinstance(items, list):
        raise ValueError("heuristic store corrupted")
    for item in items:
        if isinstance(item, dict) and item.get("id") == cleaned:
            return item
    raise ValueError(f"unknown heuristic id: {cleaned}")
PRIVATE = (
    re.compile(r"(?i)(?:gh[oprsu]_|github_pat_|sk-|api[_-]?key|password|secret|token)[A-Za-z0-9_:=./+\-]{8,}"),
    re.compile(r"(?i)(?:[A-Z]:\\|/(?:home|users|root|private|opt)/)"),
    re.compile(r"(?i)https?://"),
    re.compile(r"(?i)\b(?:raw\s+)?(?:system\s+)?prompt\b|\btranscript\b|\btraceback\b"),
    re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE),
)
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
    root = project_root(project)
    up_path = Path(__file__).resolve().with_name("user_paths.py")
    if up_path.is_file():
        try:
            import importlib.util as _ilu
            mod = _ce_load_module("ce_heur_user_paths", up_path)
            return mod.workspace_state_dir(root) / "heuristics" / "index.json"
        except Exception:
            pass
    return root / ".chaos-engine-state" / "heuristics" / "index.json"
def _empty() -> dict[str, Any]:
    return {"schemaVersion": SCHEMA_VERSION, "updatedAt": 0, "items": []}
def _sanitize_text(value: str) -> str:
    cleaned = re.sub(r"\s+", " ", str(value or "").strip())
    if not cleaned or len(cleaned) > MAX_TEXT:
        raise ValueError("heuristic text missing or oversized")
    if any(pattern.search(cleaned) for pattern in PRIVATE):
        raise ValueError("heuristic privacy gate rejected text")
    return cleaned
def load_index(project: Path | None = None) -> dict[str, Any]:
    path = index_path(project)
    if not path.is_file():
        return _empty()
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return _empty()
    if not isinstance(document, dict) or not isinstance(document.get("items"), list):
        return _empty()
    document["schemaVersion"] = SCHEMA_VERSION
    return document
def _evict_by_utility(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if len(items) <= MAX_STORE:
        return items
    ranked = sorted(
        enumerate(items),
        key=lambda pair: (_net_score(pair[1]), int(pair[1].get("at") or 0), pair[0]),
        reverse=True,
    )
    kept_indices = sorted(idx for idx, _ in ranked[:MAX_STORE])
    return [items[idx] for idx in kept_indices]
def save_index(document: dict[str, Any], project: Path | None = None) -> Path:
    path = index_path(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = dict(document)
    payload["schemaVersion"] = SCHEMA_VERSION
    payload["updatedAt"] = int(time.time())
    items = payload.get("items")
    if not isinstance(items, list):
        items = []
    payload["items"] = _evict_by_utility([i for i in items if isinstance(i, dict)])
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path
MAX_EPOCH_HISTORY = 8
MAX_EXPOSED_KEYS = 256
def _yield_stats():
    from runtime import yield_stats
    return yield_stats
def _hash_task_key(task_key: str) -> str:
    return hashlib.sha256(str(task_key or "").strip().encode("utf-8")).hexdigest()[:24]
def _exposed_list(item: dict[str, Any]) -> list[str]:
    raw = item.get("exposedTaskKeys")
    if not isinstance(raw, list):
        return []
    return [x for x in raw if isinstance(x, str)]
def _record_exposed_key(item: dict[str, Any], tk_hash: str) -> bool:
    """Pin exposed task keys without FIFO-evicting author/dev keys; overflow fails closed."""
    exposed = _exposed_list(item)
    if tk_hash in exposed:
        return False
    if len(exposed) >= MAX_EXPOSED_KEYS:
        item["exposedTaskKeys"] = exposed[:MAX_EXPOSED_KEYS]
        item["exposedOverflow"] = True
        return False
    exposed.append(tk_hash)
    item["exposedTaskKeys"] = exposed
    return True
def add_heuristic(
    text: str,
    *,
    source: str = "learning-session",
    origin: str | None = None,
    project: Path | None = None,
    task_key: str | None = None,
) -> dict[str, Any]:
    """Append one privacy-safe heuristic; dedupe by content hash."""
    cleaned = _sanitize_text(text)
    source_name = re.sub(r"[^a-z0-9_-]+", "-", str(source).strip().casefold())[:32] or "unknown"
    origin_name = origin if origin is not None else source_name
    item_id = hashlib.sha256(cleaned.encode("utf-8")).hexdigest()[:24]
    document = load_index(project)
    items = document.setdefault("items", [])
    if not isinstance(items, list):
        items = []
        document["items"] = items
    for existing in items:
        if isinstance(existing, dict) and existing.get("id") == item_id:
            if task_key and str(task_key).strip():
                _record_exposed_key(existing, _hash_task_key(task_key))
                save_index(document, project)
            return existing
    exposed: list[str] = []
    if task_key and str(task_key).strip():
        exposed.append(_hash_task_key(task_key))
    item = {
        "id": item_id,
        "text": cleaned,
        "claimHash": _yield_stats().compute_claim_hash(cleaned),
        "exposedTaskKeys": exposed,
        "exposedOverflow": False,
        "freshConfirmations": 0,
        "revalidationRequired": False,
        "epochHistory": [],
        "source": source_name,
        "at": int(time.time()),
        "helpful": 0,
        "harmful": 0,
        **_provenance().stamp_fields(origin=origin_name),
    }
    items.append(item)
    document["items"] = _evict_by_utility(items)
    save_index(document, project)
    return item
def extract_from_lessons(
    lessons: list[str],
    *,
    limit: int = DEFAULT_TOP,
    project: Path | None = None,
    source: str = "learning-session",
    origin: str | None = None,
) -> list[dict[str, Any]]:
    """Extract ≤N privacy-safe heuristics from lesson strings (Stop/Learning Session)."""
    if limit < 1:
        raise ValueError("limit must be >= 1")
    added: list[dict[str, Any]] = []
    for lesson in lessons:
        if len(added) >= limit:
            break
        try:
            added.append(
                add_heuristic(lesson, source=source, origin=origin, project=project)
            )
        except ValueError:
            continue
    return added
def record_feedback(
    item_id: str,
    outcome: str,
    *,
    project: Path | None = None,
    task_key: str | None = None,
) -> dict[str, Any]:
    """Increment helpful or harmful on one playbook item (#6532)."""
    name = str(outcome or "").strip().casefold()
    if name not in FEEDBACK_OUTCOMES:
        raise ValueError("outcome must be helpful or harmful")
    document = load_index(project)
    item = _find_item(document, item_id)
    item[name] = _counter(item, name) + 1
    item["helpful"] = _counter(item, "helpful")
    item["harmful"] = _counter(item, "harmful")
    if task_key and str(task_key).strip():
        tk_hash = _hash_task_key(task_key)
        is_new_key = _record_exposed_key(item, tk_hash)
        if is_new_key and not item.get("exposedOverflow") and name == "helpful":
            item["freshConfirmations"] = _counter(item, "freshConfirmations") + 1
            if item.get("revalidationRequired"):
                item["revalidationRequired"] = False
    save_index(document, project)
    return item
def apply_delta(
    item_id: str,
    *,
    text: str,
    project: Path | None = None,
) -> dict[str, Any]:
    """Replace playbook item text in place; archive prior epoch when claimHash changes."""
    cleaned = _sanitize_text(text)
    document = load_index(project)
    item = _find_item(document, item_id)
    old_hash = str(item.get("claimHash") or _yield_stats().compute_claim_hash(str(item.get("text") or "")))
    new_hash = _yield_stats().compute_claim_hash(cleaned)
    if old_hash != new_hash:
        raw_hist = item.get("epochHistory")
        history = [h for h in raw_hist if isinstance(h, dict)] if isinstance(raw_hist, list) else []
        history.append(
            {
                "claimHash": old_hash,
                "helpful": _counter(item, "helpful"),
                "harmful": _counter(item, "harmful"),
            }
        )
        item["epochHistory"] = history[-MAX_EPOCH_HISTORY:]
        item["freshConfirmations"] = 0
        item["revalidationRequired"] = True
    item["claimHash"] = new_hash
    item["text"] = cleaned
    item["at"] = int(time.time())
    item["helpful"] = _counter(item, "helpful")
    item["harmful"] = _counter(item, "harmful")
    save_index(document, project)
    return item
def retrieve_top(top: int = DEFAULT_TOP, project: Path | None = None) -> list[dict[str, Any]]:
    """Return ≤top retrievable playbook items by net score, then recency (#6520 / #6532)."""
    if top < 1:
        raise ValueError("top must be >= 1")
    items = load_index(project).get("items") or []
    if not isinstance(items, list):
        return []
    eligible = [
        item
        for item in items
        if isinstance(item, dict) and isinstance(item.get("text"), str)
    ]
    retrievable = _provenance().filter_retrievable(eligible)
    retrievable.sort(
        key=lambda item: (_net_score(item), int(item.get("at") or 0)),
        reverse=True,
    )
    return retrievable[:top]
def session_start_locator(project: Path | None = None) -> str:
    """Locator only — never inject heuristic prose into SessionStart."""
    items = load_index(project).get("items") or []
    count = len(items) if isinstance(items, list) else 0
    if count <= 0:
        return "Heuristics: `.chaos-engine-state/heuristics/` (empty; retrieve once/task)."
    return (
        f"Heuristics: `.chaos-engine-state/heuristics/` ({count} stored; "
        "retrieve once/task via `retrieve.py heuristics --top 3`; no prose dump)."
    )
def doctor_heuristics_summary(project: Path | None = None) -> dict[str, Any]:
    document = load_index(project)
    items = document.get("items") or []
    count = len(items) if isinstance(items, list) else 0
    provenance = _provenance().doctor_provenance_summary(project) if count else {
        "schemaVersion": 1,
        "kind": "memory-provenance-summary",
        "total": 0,
        "trusted": 0,
        "verified": 0,
        "quarantined": 0,
        "status": "absent",
        "store": "heuristics",
    }
    item_list = items if isinstance(items, list) else []
    return {
        "schemaVersion": SCHEMA_VERSION,
        "count": count,
        "status": "healthy" if count else "absent",
        "updatedAt": document.get("updatedAt"),
        "provenance": provenance,
        "promotable": sum(
            1 for item in item_list if isinstance(item, dict) and _provenance().is_promotable(item)
        ),
        "helpfulTotal": sum(_counter(item, "helpful") for item in item_list if isinstance(item, dict)),
        "harmfulTotal": sum(_counter(item, "harmful") for item in item_list if isinstance(item, dict)),
    }
def attribute_execution_fault(trace: dict[str, Any]) -> str:
    """TextGrad/Trace 5-stage DAG fault attribution."""
    if not trace.get("expected_skill_loaded", True):
        return "router"
    if trace.get("retrieval_stale") or trace.get("retrieval_empty"):
        return "retriever"
    if trace.get("tool_schema_error") or trace.get("cli_flag_error"):
        return "tool_adapter"
    if trace.get("validator_false_positive"):
        return "validator"
    return "skill_body"
def classify_promotion_target(rule_text: str) -> str:
    """Deterministic-tool-first promotion (+0 B L1, +0 prompt tokens when AST/regex/JSON checkable)."""
    low = str(rule_text or "").casefold()
    if any(tok in low for tok in ("regex", "ast", "json schema", "cli flag", "exit code", "header", "checksum", "spdx")):
        return "deterministic_script"
    return "skill_body_diff"
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    add = sub.add_parser("add")
    add.add_argument("--text", required=True)
    add.add_argument("--source", default="learning-session")
    add.add_argument("--origin", default=None)
    add.add_argument("--project", type=Path, default=None)
    top = sub.add_parser("retrieve")
    top.add_argument("--top", type=int, default=DEFAULT_TOP)
    top.add_argument("--project", type=Path, default=None)
    loc = sub.add_parser("locator")
    loc.add_argument("--project", type=Path, default=None)
    summary = sub.add_parser("summary")
    summary.add_argument("--project", type=Path, default=None)
    feedback = sub.add_parser("feedback")
    feedback.add_argument("--id", required=True)
    feedback.add_argument("--outcome", required=True, choices=sorted(FEEDBACK_OUTCOMES))
    feedback.add_argument("--project", type=Path, default=None)
    delta = sub.add_parser("delta")
    delta.add_argument("--id", required=True)
    delta.add_argument("--text", required=True)
    delta.add_argument("--project", type=Path, default=None)
    args = parser.parse_args(argv)
    try:
        if args.command == "add":
            print(json.dumps(
                add_heuristic(
                    args.text,
                    source=args.source,
                    origin=args.origin,
                    project=args.project,
                ),
                sort_keys=True,
            ))
            return 0
        if args.command == "retrieve":
            print(json.dumps({"items": retrieve_top(args.top, args.project)}, sort_keys=True))
            return 0
        if args.command == "locator":
            print(session_start_locator(args.project))
            return 0
        if args.command == "feedback":
            print(json.dumps(
                record_feedback(args.id, args.outcome, project=args.project),
                sort_keys=True,
            ))
            return 0
        if args.command == "delta":
            print(json.dumps(
                apply_delta(args.id, text=args.text, project=args.project),
                sort_keys=True,
            ))
            return 0
        print(json.dumps(doctor_heuristics_summary(args.project), sort_keys=True))
        return 0
    except ValueError as error:
        print(str(error), file=__import__("sys").stderr)
        return 2
if __name__ == "__main__":
    raise SystemExit(main())
