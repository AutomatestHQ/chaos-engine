#!/usr/bin/env python3
"""Cross-session behavioral memory, 3-layer retro ledger, PDCA & pending approvals (#787)."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


def _ce_load_module(module_name: str, path, *, cache: bool = True, check_mtime: bool = True):
    try:
        from hooks import _part_loader
    except ImportError:
        _r = str(Path(__file__).resolve().parents[1])
        if _r not in sys.path:
            sys.path.insert(0, _r)
        from hooks import _part_loader
    return _part_loader.load_module(module_name, path, cache=cache, check_mtime=check_mtime)


MAX_ACTIVE_EXPERIMENTS = 3
MAX_MEMORIES = 64
MAX_WAKE_DIGEST_BYTES = 320
MAX_INGESTED_KEYS = 500

_ANTONYM_PAIRS: tuple[tuple[str, str], ...] = (
    ("always", "never"),
    ("keep", "stop"),
    ("continue", "stop"),
    ("enable", "disable"),
    ("allow", "block"),
    ("use", "avoid"),
    ("run", "skip"),
    ("include", "omit"),
    ("require", "drop"),
    ("preserve", "remove"),
)
_STOPWORDS = frozenset(
    {"the", "a", "an", "and", "or", "to", "of", "in", "on", "for", "with", "when", "is", "are", "be", "do"}
)


def _sibling(name: str):
    path = Path(__file__).resolve().with_name(name)
    mod = _ce_load_module(f"ce_retro_{name[:-3]}", path)
    return mod


def _retro_lock(directory: Path, timeout: float = 10.0):
    try:
        aio = _sibling("atomic_io.py")
        return aio.file_lock(directory / ".retro.lock", timeout=timeout)
    except Exception:
        return contextlib.nullcontext(directory / ".retro.lock")


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        aio = _sibling("atomic_io.py")
        aio.atomic_write_text(path, text)
    except Exception:
        tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}.{time.monotonic_ns()}")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    text = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    _atomic_write_text(path, text)


def _read_json(path: Path, default: dict[str, Any]) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else dict(default)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return dict(default)


def _repo_root_for_retro(project: Path | None) -> Path:
    base = Path(project) if project is not None else Path.cwd()
    try:
        cur = base.resolve()
    except OSError:
        cur = base
    for cand in (cur, *cur.parents):
        try:
            if (cand / ".chaos-engine").is_dir() or (cand / ".git").exists():
                return cand
        except OSError:
            continue
    return base


def _proj_tag(project: Path | None) -> str:
    return _repo_root_for_retro(project).name if project is not None else "ws"


def _workspace_retro_dir(project: Path | None) -> Path:
    base = _repo_root_for_retro(project)
    try:
        up = _sibling("user_paths.py")
        return up.workspace_state_dir(base) / "retro"
    except Exception:
        return base / ".chaos-engine-state" / "retro"


def _git_tracked_retro_dir(project: Path | None) -> Path:
    return _repo_root_for_retro(project) / ".chaos-engine" / "retro"


def _tool_cli_hint(project: Path | None) -> str:
    base = _repo_root_for_retro(project)
    if (base / "harness" / "tool.py").is_file() and not (base / ".chaos-engine" / "tool.py").is_file():
        return "harness/tool.py"
    try:
        return _sibling("user_paths.py").tool_cli_for_root(project=base)
    except Exception:
        return ".chaos-engine/tool.py"


def _user_retro_dir() -> Path:
    return _sibling("user_paths.py").state_dir() / "retro"


def _namespaced_key(item: dict[str, Any], default_proj: str) -> str:
    item_id = str(item.get("id") or "")
    if ":" in item_id:
        return item_id
    orig = str(item.get("origin_project") or default_proj)
    local_id = str(item.get("local_id") or item_id)
    return f"{orig}:{local_id}" if orig else local_id


def _sync_user_memories(project: Path | None, items: list[dict[str, Any]]) -> None:
    proj_tag = _proj_tag(project)
    udir = _user_retro_dir()
    with _retro_lock(udir):
        user_mem_doc = _read_json(udir / "behavioral-memories.json", _empty_memories())
        by_id: dict[str, dict[str, Any]] = {}
        for item in (user_mem_doc.get("items") or []):
            if not isinstance(item, dict):
                continue
            item_id = str(item.get("id") or "")
            orig = str(item.get("origin_project") or "")
            local_id = str(item.get("local_id") or "")
            key = item_id if ":" in item_id else (f"{orig}:{local_id or item_id}" if orig else item_id)
            by_id[key] = item
        for m in items:
            if m.get("scope") != "user-global":
                continue
            raw_id = str(m.get("id") or "")
            key = raw_id if ":" in raw_id else f"{proj_tag}:{raw_id}"
            by_id[key] = {**m, "id": key, "local_id": raw_id, "origin_project": proj_tag}
        user_mem_doc["items"] = _evict_memories(list(by_id.values()))
        _atomic_write_json(udir / "behavioral-memories.json", user_mem_doc)


def _sync_user_pending(project: Path | None, items: list[dict[str, Any]]) -> None:
    """Sync workspace pending approvals into user-global store under `{proj_tag}:APR-NNN` keys."""
    proj_tag = _proj_tag(project)
    udir = _user_retro_dir()
    with _retro_lock(udir):
        user_pend = _read_json(udir / "pending-approvals.json", _empty_pending())
        up_by_id: dict[str, dict[str, Any]] = {}
        for row in (user_pend.get("items") or []):
            if not isinstance(row, dict):
                continue
            key = _namespaced_key(row, str(row.get("origin_project") or ""))
            if key:
                up_by_id[key] = row
        for p in items:
            if not isinstance(p, dict):
                continue
            raw_id = str(p.get("id") or "")
            if not raw_id:
                continue
            if ":" in raw_id:
                key = raw_id
                orig = str(p.get("origin_project") or raw_id.split(":", 1)[0])
                local_id = str(p.get("local_id") or raw_id.split(":", 1)[1])
            else:
                key = f"{proj_tag}:{raw_id}"
                orig = proj_tag
                local_id = raw_id
            up_by_id[key] = {**p, "id": key, "local_id": local_id, "origin_project": orig}
        user_pend["items"] = list(up_by_id.values())[-128:]
        _atomic_write_json(udir / "pending-approvals.json", user_pend)


def _tokens(text: str) -> set[str]:
    words = {w for w in re.findall(r"[a-z0-9_]+", str(text or "").casefold()) if len(w) > 1 and w not in _STOPWORDS}
    return words


def _strip_polarity_verbs(words: set[str]) -> set[str]:
    verbs = {v for pair in _ANTONYM_PAIRS for v in pair}
    return {w for w in words if w not in verbs}


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _is_antonym_conflict(old_pol: str, new_pol: str, old_text: str, new_text: str) -> bool:
    if {old_pol, new_pol} == {"KEEP", "STOP"} or (old_pol == "START" and new_pol == "STOP") or (old_pol == "STOP" and new_pol == "START"):
        sim = _jaccard(_strip_polarity_verbs(_tokens(old_text)), _strip_polarity_verbs(_tokens(new_text)))
        if sim >= 0.65:
            return True
    t1, t2 = _tokens(old_text), _tokens(new_text)
    if any((a in t1 and b in t2) or (b in t1 and a in t2) for a, b in _ANTONYM_PAIRS):
        return _jaccard(_strip_polarity_verbs(t1), _strip_polarity_verbs(t2)) >= 0.5
    return False


def _utility_score(item: dict[str, Any]) -> float:
    weight = float(item.get("weight") or 1)
    helpful = float(item.get("helpful_count") or 0)
    harmful = float(item.get("harmful_count") or 0)
    quadrant = str(item.get("surprise_quadrant") or "CS")
    mult = 1.5 if quadrant in {"OF", "US"} else 1.0
    return (weight + helpful - 2.0 * harmful) * mult


def _next_id(items: list[dict[str, Any]], prefix: str) -> str:
    hi = 0
    for row in items:
        raw = str(row.get("id") or "")
        if ":" in raw:
            raw = raw.split(":", 1)[1]
        if raw.startswith(prefix + "-"):
            tail = raw[len(prefix) + 1 :]
            if tail.isdigit():
                hi = max(hi, int(tail))
    return f"{prefix}-{hi + 1:03d}"


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _content_hash(message: str) -> str:
    normalized = " ".join(str(message or "").split())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:16]


def _empty_memories() -> dict[str, Any]:
    return {"schema_version": 2, "active_experiment_cap": MAX_ACTIVE_EXPERIMENTS, "items": []}


def _empty_pending() -> dict[str, Any]:
    return {"schema_version": 3, "items": []}


def _empty_ledger() -> dict[str, Any]:
    return {"schema_version": 2, "episodes": [], "day_seq": {}, "ingested_keys": []}


def record_prospective_belief(
    project: Path | None,
    *,
    confidence: str = "medium",
    risk_surface: str = "general",
    session_id: str = "",
) -> Path:
    """Persist lightweight prospective prediction z_t at pre-done gate (#787 P3)."""
    rdir = _workspace_retro_dir(project)
    path = rdir / "prospective-belief.json"
    conf = confidence.strip().casefold()
    if conf not in {"low", "medium", "high"}:
        conf = "medium"
    payload = {
        "schema_version": 1,
        "confidence": conf,
        "risk_surface": str(risk_surface or "general")[:80],
        "session_id": str(session_id or "")[:80],
        "recorded_at": _now_iso(),
    }
    _atomic_write_json(path, payload)
    return path


def _classify_surprise(confidence: str, *, failed_or_retried: bool) -> str:
    confident = confidence in {"medium", "high"}
    if confident and not failed_or_retried:
        return "CS"
    if confident and failed_or_retried:
        return "OF"
    if not confident and not failed_or_retried:
        return "US"
    return "AF"


def _load_rejected_sigs(rdir: Path) -> set[str]:
    doc = _read_json(rdir / "meta-archive" / "rejected.json", {"signatures": []})
    return {str(s) for s in (doc.get("signatures") or []) if isinstance(s, str)}


def _rule_sig(text: str) -> str:
    norm = " ".join(sorted(_tokens(text)))
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:16]


def _evict_memories(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if len(items) <= MAX_MEMORIES:
        return items
    protected = [m for m in items if m.get("status") in {"adopted", "active", "experimenting"}]
    rest = [m for m in items if m not in protected]
    rest.sort(key=_utility_score)
    while len(protected) + len(rest) > MAX_MEMORIES and rest:
        rest.pop(0)
    combined = protected + rest
    if len(combined) > MAX_MEMORIES:
        combined.sort(key=_utility_score, reverse=True)
        combined = combined[:MAX_MEMORIES]
    return combined


def _bridge_heuristics(project: Path | None, rules: list[dict[str, Any]], session_id: str) -> None:
    """Feed extracted KEEP/STOP/START/WHY rules into heuristics.py without queue.json (#787 BUG-02)."""
    if not rules:
        return
    try:
        heur = _sibling("heuristics.py")
        texts = [f"{r['polarity']}: {r['canonical_text']}" for r in rules]
        heur.extract_from_lessons(texts, limit=min(5, len(texts)), project=project, source=f"retro-{session_id[:16] or 'cli'}")
    except Exception:
        pass


def export_git_tracked_retro(project: Path | None) -> dict[str, Path]:
    """Export sanitized active retro rules and episode JSONL to git-tracked `.chaos-engine/retro/`."""
    rdir = _workspace_retro_dir(project)
    tracked_dir = _git_tracked_retro_dir(project)
    rules_path = tracked_dir / "rules.json"
    ledger_jsonl_path = tracked_dir / "ledger.jsonl"

    mem_doc = _read_json(rdir / "behavioral-memories.json", _empty_memories())
    active_rules: list[dict[str, Any]] = []
    for item in (mem_doc.get("items") or []):
        if not isinstance(item, dict):
            continue
        if item.get("status") in {"quarantined", "superseded", "abandoned"}:
            continue
        active_rules.append(
            {
                "id": item.get("id"),
                "polarity": item.get("polarity"),
                "status": item.get("status"),
                "loop_depth": item.get("loop_depth", "single-loop"),
                "scope": item.get("scope", "workspace-local"),
                "text": item.get("text", ""),
                "surfaces": list(item.get("surfaces") or ["workflow"]),
                "weight": int(item.get("weight") or 1),
                "helpful_count": int(item.get("helpful_count") or 0),
                "harmful_count": int(item.get("harmful_count") or 0),
                "surprise_quadrant": item.get("surprise_quadrant", "CS"),
                "promotion_target": item.get("promotion_target"),
                "created_at": item.get("created_at", ""),
                "last_verified_at": item.get("last_verified_at", ""),
            }
        )
    active_rules.sort(key=lambda r: str(r.get("id") or ""))
    _atomic_write_json(rules_path, {"schema_version": 1, "rules": active_rules})

    existing_lines: list[str] = []
    seen_ep_ids: set[str] = set()
    if ledger_jsonl_path.is_file():
        with contextlib.suppress(OSError, UnicodeDecodeError):
            for raw in ledger_jsonl_path.read_text(encoding="utf-8").splitlines():
                line = raw.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(row, dict) and row.get("id"):
                    eid = str(row["id"])
                    if eid not in seen_ep_ids:
                        seen_ep_ids.add(eid)
                        existing_lines.append(json.dumps(row, sort_keys=True))

    ledger_doc = _read_json(rdir / "retro-ledger.json", _empty_ledger())
    for ep in (ledger_doc.get("episodes") or []):
        if not isinstance(ep, dict):
            continue
        eid = str(ep.get("id") or "")
        if not eid or eid in seen_ep_ids:
            continue
        seen_ep_ids.add(eid)
        compact = {
            "id": eid,
            "session_id": str(ep.get("session_id") or ""),
            "content_hash": str(ep.get("content_hash") or ""),
            "loop_depth": str(ep.get("loop_depth") or "single-loop"),
            "surprise_quadrant": str(ep.get("surprise_quadrant") or "CS"),
            "compilation_summary": str(ep.get("compilation_summary") or ""),
            "created_at": str(ep.get("created_at") or ""),
        }
        existing_lines.append(json.dumps(compact, sort_keys=True))

    jsonl_text = ("\n".join(existing_lines) + "\n") if existing_lines else ""
    _atomic_write_text(ledger_jsonl_path, jsonl_text)
    return {"rules": rules_path, "ledger": ledger_jsonl_path}


def import_git_tracked_retro(project: Path | None) -> dict[str, int]:
    """Hydrate workspace retro state from git-tracked `.chaos-engine/retro/` on fresh clones/worktrees."""
    tracked_dir = _git_tracked_retro_dir(project)
    rules_path = tracked_dir / "rules.json"
    ledger_jsonl_path = tracked_dir / "ledger.jsonl"
    if not rules_path.is_file() and not ledger_jsonl_path.is_file():
        return {"rules_imported": 0, "episodes_imported": 0}

    rdir = _workspace_retro_dir(project)
    rules_imported = 0
    episodes_imported = 0
    with _retro_lock(rdir):
        if rules_path.is_file():
            tracked_doc = _read_json(rules_path, {"rules": []})
            tracked_rules = [r for r in (tracked_doc.get("rules") or []) if isinstance(r, dict)]
            if tracked_rules:
                mem_doc = _read_json(rdir / "behavioral-memories.json", _empty_memories())
                items: list[dict[str, Any]] = list(mem_doc.get("items") or [])
                existing_ids = {str(m.get("id") or "") for m in items if isinstance(m, dict)}
                existing_texts = {str(m.get("text") or "").casefold() for m in items if isinstance(m, dict)}
                for rule in tracked_rules:
                    rid = str(rule.get("id") or "")
                    rtxt = str(rule.get("text") or "").casefold()
                    if (rid and rid in existing_ids) or (rtxt and rtxt in existing_texts):
                        continue
                    hydrated = {
                        "id": rid or _next_id(items, "RET"),
                        "polarity": rule.get("polarity", "KEEP"),
                        "status": rule.get("status", "active"),
                        "loop_depth": rule.get("loop_depth", "single-loop"),
                        "scope": rule.get("scope", "workspace-local"),
                        "text": rule.get("text", ""),
                        "surfaces": list(rule.get("surfaces") or ["workflow"]),
                        "weight": int(rule.get("weight") or 1),
                        "surprise_quadrant": rule.get("surprise_quadrant", "CS"),
                        "helpful_count": int(rule.get("helpful_count") or 0),
                        "harmful_count": int(rule.get("harmful_count") or 0),
                        "ignored_count": 0,
                        "sessions_seen": 1,
                        "evidence_links": {"episode_id": "", "compilation_summary": "", "raw_anchors": ["git-tracked"]},
                        "supersedes": [],
                        "superseded_by": None,
                        "promotion_target": rule.get("promotion_target"),
                        "created_at": rule.get("created_at") or _now_iso(),
                        "last_verified_at": rule.get("last_verified_at") or _now_iso(),
                    }
                    items.append(hydrated)
                    existing_ids.add(hydrated["id"])
                    if rtxt:
                        existing_texts.add(rtxt)
                    rules_imported += 1
                if rules_imported:
                    mem_doc["items"] = _evict_memories(items)
                    _atomic_write_json(rdir / "behavioral-memories.json", mem_doc)

        if ledger_jsonl_path.is_file():
            ledger_doc = _read_json(rdir / "retro-ledger.json", _empty_ledger())
            episodes: list[dict[str, Any]] = list(ledger_doc.get("episodes") or [])
            seen_ids = {str(e.get("id") or "") for e in episodes if isinstance(e, dict)}
            with contextlib.suppress(OSError, UnicodeDecodeError):
                for raw in ledger_jsonl_path.read_text(encoding="utf-8").splitlines():
                    line = raw.strip()
                    if not line:
                        continue
                    try:
                        ep = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(ep, dict):
                        continue
                    eid = str(ep.get("id") or "")
                    if not eid or eid in seen_ids:
                        continue
                    episodes.append(ep)
                    seen_ids.add(eid)
                    episodes_imported += 1
            if episodes_imported:
                ledger_doc["episodes"] = episodes[-200:]
                _atomic_write_json(rdir / "retro-ledger.json", ledger_doc)

    return {"rules_imported": rules_imported, "episodes_imported": episodes_imported}


def _is_protected_checkout_retro(root: Path) -> bool:
    items = [item for item in os.environ.get("CHAOS_ENGINE_PROTECTED_CHECKOUTS", "").split(os.pathsep) if item]
    if not items:
        return False
    try:
        resolved = root.resolve()
    except OSError:
        resolved = root
    for item in items:
        cand = Path(item)
        if root == cand:
            return True
        try:
            cand_resolved = cand.resolve()
        except OSError:
            continue
        if resolved == cand_resolved or cand_resolved in resolved.parents:
            return True
    return False


def _maybe_export_git_tracked(project: Path | None) -> None:
    root = _repo_root_for_retro(project)
    if _is_protected_checkout_retro(root):
        return
    cm = _sibling("consumer_mode.py")
    if cm is not None and cm.enabled(root):
        return
    if (root / ".chaos-engine").is_dir():
        with contextlib.suppress(OSError):
            export_git_tracked_retro(project)


def _next_episode_id(ledger: dict[str, Any], episodes: list[dict[str, Any]], day_tag: str) -> str:
    """Return monotonic `EP-YYYYMMDD-NN` id immune to 200-cap pruning collisions."""
    prefix = f"EP-{day_tag}-"
    existing_max = 0
    for ep in episodes:
        if not isinstance(ep, dict):
            continue
        eid = str(ep.get("id") or "")
        if eid.startswith(prefix):
            tail = eid[len(prefix) :]
            if tail.isdigit():
                existing_max = max(existing_max, int(tail))
    seq_map = ledger.get("day_seq")
    if not isinstance(seq_map, dict):
        seq_map = {}
    day_seq = max(existing_max, int(seq_map.get(day_tag) or 0)) + 1
    seq_map[day_tag] = day_seq
    if len(seq_map) > 30:
        for old_key in sorted(seq_map)[:-30]:
            seq_map.pop(old_key, None)
    ledger["day_seq"] = seq_map
    return f"EP-{day_tag}-{day_seq:02d}"


def enqueue_pending_approval(
    project: Path | None,
    title: str,
    *,
    origin: str = "learning_session",
    kind: str = "explicit-awaiting-approval",
    portability: str = "upstream-harness",
    loop_depth: str = "single-loop",
    surfaces: list[str] | None = None,
    rationale: str = "",
    proof_anchor: str = "",
    source_id: str | None = None,
) -> dict[str, Any] | None:
    """Persist a single awaiting-approval candidate into workspace and user-global queues."""
    clean_title = str(title or "").strip()
    if not clean_title:
        return None
    rdir = _workspace_retro_dir(project)
    now = _now_iso()
    with _retro_lock(rdir):
        pend_doc = _read_json(rdir / "pending-approvals.json", _empty_pending())
        pend_items: list[dict[str, Any]] = list(pend_doc.get("items") or [])
        rejected_sigs = _load_rejected_sigs(rdir)
        existing_titles = {
            str(p.get("title") or "").casefold()
            for p in pend_items
            if isinstance(p, dict) and p.get("status") in {"pending", "deferred"}
        }
        if clean_title.casefold() in existing_titles or _rule_sig(clean_title) in rejected_sigs:
            return None
        apr_id = _next_id(pend_items, "APR")
        row = {
            "id": apr_id,
            "origin_section": origin,
            "source_memory_id": source_id,
            "candidate_kind": kind,
            "portability_class": portability,
            "loop_depth": loop_depth,
            "title": clean_title[:160],
            "rationale": str(rationale or "")[:200],
            "target_surface": ", ".join(surfaces or ["harness"]),
            "proof_anchor": proof_anchor,
            "status": "pending",
            "tracked_url": None,
            "created_at": now,
            "updated_at": now,
        }
        pend_items.append(row)
        pend_doc["items"] = pend_items
        _atomic_write_json(rdir / "pending-approvals.json", pend_doc)
    with contextlib.suppress(OSError):
        _sync_user_pending(project, [row])
    return row


def _reconcile_rules(
    items: list[dict[str, Any]],
    rules: list[dict[str, Any]],
    *,
    ep_id: str,
    commit_sha: str,
    surprise: str,
    compilation: str,
    now: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], int]:
    active_experiments = sum(1 for m in items if m.get("polarity") == "START" and m.get("status") == "experimenting")
    persisted_now: list[dict[str, Any]] = []
    superseded_now: list[dict[str, Any]] = []
    for rule in rules:
        pol = str(rule.get("polarity") or "KEEP")
        canon = str(rule.get("canonical_text") or rule.get("text") or "").strip()
        if not canon:
            continue
        portability = str(rule.get("portability_class") or "workspace-local")
        scope = "user-global" if portability in {"upstream-harness", "user-global"} else "workspace-local"
        loop_depth = str(rule.get("loop_depth") or "single-loop")
        surfaces = list(rule.get("surfaces") or ["workflow"])
        new_toks = _tokens(canon)
        merged = False
        for existing in items:
            if existing.get("status") in {"superseded", "quarantined", "abandoned"}:
                continue
            if existing.get("polarity") == pol and _jaccard(_tokens(str(existing.get("text") or "")), new_toks) >= 0.72:
                existing["weight"] = int(existing.get("weight") or 1) + 1
                existing["last_verified_at"] = now
                anchors = existing.setdefault("evidence_links", {}).setdefault("raw_anchors", [])
                if ep_id and f"episode:{ep_id}" not in anchors:
                    anchors.append(f"episode:{ep_id}")
                persisted_now.append(existing)
                merged = True
                break
        if merged:
            continue

        new_id = _next_id(items, "RET")
        supersedes: list[str] = []
        for existing in items:
            if existing.get("status") in {"superseded", "quarantined", "abandoned"}:
                continue
            if _is_antonym_conflict(str(existing.get("polarity") or ""), pol, str(existing.get("text") or ""), canon):
                existing["status"] = "superseded"
                existing["superseded_by"] = new_id
                supersedes.append(str(existing.get("id")))
                superseded_now.append(existing)

        status = "experimenting" if (pol == "START" and active_experiments < MAX_ACTIVE_EXPERIMENTS) else "active"
        if status == "experimenting":
            active_experiments += 1
        anchors = [a for a in (f"episode:{ep_id}" if ep_id else "", f"commit:{commit_sha}" if commit_sha else "") if a]
        new_item = {
            "id": new_id, "polarity": pol, "status": status, "loop_depth": loop_depth, "scope": scope, "text": canon,
            "surfaces": surfaces, "weight": 2 if surprise in {"OF", "US"} else 1, "surprise_quadrant": surprise,
            "helpful_count": 0, "harmful_count": 0, "ignored_count": 0, "sessions_seen": 1,
            "evidence_links": {"episode_id": ep_id, "compilation_summary": compilation, "raw_anchors": anchors},
            "supersedes": supersedes, "superseded_by": None,
            "promotion_target": "executable-check" if loop_depth == "double-loop" else None,
            "created_at": now, "last_verified_at": now,
        }
        items.append(new_item)
        persisted_now.append(new_item)
    return persisted_now, superseded_now, active_experiments


def commit_confirmed_memories(project: Path | None, rules: list[dict[str, Any]], *, episode_id: str = "", commit_sha: str = "", surprise: str = "CS", compilation: str = "", session_id: str = "") -> dict[str, Any]:
    """Commit owner-confirmed behavioral memories into workspace/user stores & git-tracked retro."""
    if not rules:
        return {"memories": [], "superseded": [], "active_experiments": 0}
    rdir, now = _workspace_retro_dir(project), _now_iso()
    with _retro_lock(rdir):
        mem_doc = _read_json(rdir / "behavioral-memories.json", _empty_memories())
        items: list[dict[str, Any]] = list(mem_doc.get("items") or [])
        persisted_now, superseded_now, active_experiments = _reconcile_rules(items, rules, ep_id=episode_id, commit_sha=commit_sha, surprise=surprise, compilation=compilation, now=now)
        mem_doc["items"] = _evict_memories(items)
        _atomic_write_json(rdir / "behavioral-memories.json", mem_doc)
    with contextlib.suppress(OSError):
        _sync_user_memories(project, mem_doc["items"])
    _maybe_export_git_tracked(project)
    _bridge_heuristics(project, rules, session_id)
    return {"memories": persisted_now, "superseded": superseded_now, "active_experiments": active_experiments}


def ingest_retrospective(
    project: Path | None,
    message: str,
    *,
    session_id: str = "",
    commit_sha: str = "",
    changed_surfaces: list[str] | None = None,
    failed_or_retried: bool = False,
    stage_only: bool = True,
) -> dict[str, Any]:
    """Parse retrospective text and stage (default) or persist episode + memories + pending queue (#787)."""
    if os.environ.get("CHAOSENGINE_RETRO_MEMORY", "1").strip() == "0":
        return {"state": "disabled", "memories": [], "staged_memories": [], "pending": [], "superseded": [], "digest_bytes": 0, "stage_only": stage_only}

    parser = _sibling("retro_parser.py")
    parsed = parser.parse_retrospective(message)
    if not parsed["valid_sections"]:
        return {"state": "error", "error": "Missing required retrospective sections.", "memories": [], "staged_memories": [], "pending": [], "stage_only": stage_only}

    rdir = _workspace_retro_dir(project)
    now = _now_iso()
    sid = str(session_id or "")
    msg_hash = _content_hash(message)
    dedupe_key = f"{sid}:{msg_hash}"

    try:
        lock_ctx = _retro_lock(rdir)
    except OSError as exc:
        return {"state": "permission-denied", "error": str(exc), "path": str(rdir), "memories": [], "staged_memories": [], "pending": [], "stage_only": stage_only}

    dup_payload: tuple[dict[str, Any], int] | None = None
    try:
        with lock_ctx:
            ledger = _read_json(rdir / "retro-ledger.json", _empty_ledger())
            raw_episodes = ledger.get("episodes")
            episodes = list(raw_episodes) if isinstance(raw_episodes, list) else []
            ledger["episodes"] = episodes
            ingested_keys = [str(k) for k in (ledger.get("ingested_keys") or []) if isinstance(k, str)]

            existing_ep = next(
                (
                    e
                    for e in reversed(episodes)
                    if isinstance(e, dict)
                    and str(e.get("session_id") or "") == sid
                    and str(e.get("content_hash") or "") == msg_hash
                ),
                None,
            )
            if existing_ep is not None or dedupe_key in ingested_keys:
                mem_doc = _read_json(rdir / "behavioral-memories.json", _empty_memories())
                active_exp = sum(
                    1
                    for m in (mem_doc.get("items") or [])
                    if isinstance(m, dict) and m.get("polarity") == "START" and m.get("status") == "experimenting"
                )
                dup_payload = (existing_ep or (episodes[-1] if episodes else {"id": "EP-dup"}), active_exp)
                raise StopIteration

            belief = _read_json(rdir / "prospective-belief.json", {"confidence": "medium"})
            surprise = _classify_surprise(str(belief.get("confidence") or "medium"), failed_or_retried=failed_or_retried)

            day_tag = datetime.now(UTC).strftime("%Y%m%d")
            ep_id = _next_episode_id(ledger, episodes, day_tag)
            compilation = " ".join(parsed["sections"]["what_happened"][:2] + parsed["sections"]["why_it_happened"][:2])[:280]
            episode = {
                "id": ep_id,
                "session_id": sid,
                "content_hash": msg_hash,
                "loop_depth": parsed["loop_depth"],
                "surprise_quadrant": surprise,
                "what_happened": parsed["sections"]["what_happened"],
                "why_it_happened": parsed["sections"]["why_it_happened"],
                "next_action": parsed["sections"]["next_action"],
                "compilation_summary": compilation,
                "raw_anchors": {
                    "commit_sha": commit_sha or "",
                    "changed_surfaces": list(changed_surfaces or []),
                    "session_id": sid,
                },
                "created_at": now,
            }
            episodes.append(episode)
            ledger["episodes"] = episodes[-200:]
            ingested_keys.append(dedupe_key)
            ledger["ingested_keys"] = ingested_keys[-MAX_INGESTED_KEYS:]

            mem_doc = _read_json(rdir / "behavioral-memories.json", _empty_memories())
            items: list[dict[str, Any]] = list(mem_doc.get("items") or [])
            persisted_now: list[dict[str, Any]] = []
            superseded_now: list[dict[str, Any]] = []
            staged_memories: list[dict[str, Any]] = []
            if stage_only:
                active_experiments = sum(1 for m in items if m.get("polarity") == "START" and m.get("status") == "experimenting")
                staged_memories = [
                    {
                        "polarity": r["polarity"],
                        "scope": "user-global" if r["portability_class"] in {"upstream-harness", "user-global"} else "workspace-local",
                        "text": r["canonical_text"],
                        "loop_depth": r["loop_depth"],
                        "surfaces": r["surfaces"],
                        "portability_class": r["portability_class"],
                    }
                    for r in parsed["rules"]
                ]
            else:
                persisted_now, superseded_now, active_experiments = _reconcile_rules(
                    items, parsed["rules"], ep_id=ep_id, commit_sha=commit_sha, surprise=surprise, compilation=compilation, now=now
                )
                mem_doc["items"] = _evict_memories(items)

            pend_doc = _read_json(rdir / "pending-approvals.json", _empty_pending())
            pend_doc["schema_version"] = 3
            pend_items: list[dict[str, Any]] = list(pend_doc.get("items") or [])
            rejected_sigs = _load_rejected_sigs(rdir)
            existing_titles = {str(p.get("title") or "").casefold() for p in pend_items if p.get("status") in {"pending", "deferred"}}
            pending_now: list[dict[str, Any]] = []

            def _enqueue(title: str, *, origin: str, kind: str, portability: str, loop_depth: str, surfaces: list[str], source_id: str | None) -> None:
                clean_title = title.strip()
                if not clean_title or clean_title.casefold() in existing_titles or _rule_sig(clean_title) in rejected_sigs:
                    return
                apr_id = _next_id(pend_items, "APR")
                row = {
                    "id": apr_id,
                    "origin_section": origin,
                    "source_memory_id": source_id,
                    "candidate_kind": kind,
                    "portability_class": portability,
                    "loop_depth": loop_depth,
                    "title": clean_title[:160],
                    "rationale": compilation[:200],
                    "target_surface": ", ".join(surfaces),
                    "proof_anchor": ep_id,
                    "status": "pending",
                    "tracked_url": None,
                    "created_at": now,
                    "updated_at": now,
                }
                pend_items.append(row)
                existing_titles.add(clean_title.casefold())
                pending_now.append(row)

            for draft in parsed["awaiting_approval"]:
                _enqueue(
                    draft,
                    origin="enhancements",
                    kind="explicit-awaiting-approval",
                    portability="upstream-harness",
                    loop_depth=parsed["loop_depth"],
                    surfaces=["harness"],
                    source_id=None,
                )
            for mem in (staged_memories if stage_only else persisted_now):
                if mem.get("scope") == "user-global" and (mem.get("loop_depth") == "double-loop" or "hooks" in mem.get("surfaces", []) or "cli" in mem.get("surfaces", [])):
                    _enqueue(
                        str(mem.get("text") or ""),
                        origin=f"{str(mem.get('polarity') or '').lower()}_doing",
                        kind="double-loop-gate" if mem.get("loop_depth") == "double-loop" else "upstream-enhancement",
                        portability="upstream-harness",
                        loop_depth=str(mem.get("loop_depth") or "single-loop"),
                        surfaces=list(mem.get("surfaces") or ["harness"]),
                        source_id=str(mem.get("id")) if mem.get("id") else None,
                    )
            pend_doc["items"] = pend_items

            _atomic_write_json(rdir / "retro-ledger.json", ledger)
            if not stage_only:
                _atomic_write_json(rdir / "behavioral-memories.json", mem_doc)
            _atomic_write_json(rdir / "pending-approvals.json", pend_doc)
    except StopIteration:
        ep_dup, active_exp = dup_payload  # type: ignore[misc]
        digest = wake_up_digest(project, max_bytes=MAX_WAKE_DIGEST_BYTES)
        return {
            "state": "default",
            "duplicate": True,
            "stage_only": stage_only,
            "episode": ep_dup,
            "memories": [],
            "staged_memories": [],
            "superseded": [],
            "pending": [],
            "active_experiments": active_exp,
            "digest": digest,
            "digest_bytes": len(digest.encode("utf-8")),
        }
    except OSError as exc:
        return {"state": "permission-denied", "error": str(exc), "path": str(rdir), "memories": [], "staged_memories": [], "pending": [], "stage_only": stage_only}

    ui_state = "default" if (persisted_now or staged_memories or pending_now) else "empty"
    try:
        if not stage_only:
            _sync_user_memories(project, mem_doc["items"])
        _sync_user_pending(project, pend_items)
    except OSError:
        ui_state = "partial"

    triage_doc: dict[str, Any] = {}
    if stage_only:
        with contextlib.suppress(Exception):
            rt = _sibling("retro_triage.py")
            if rt is not None and hasattr(rt, "collect_session_findings") and hasattr(rt, "stage_triage_batch"):
                findings = rt.collect_session_findings(project, sid, note=message)
                triage_doc = rt.stage_triage_batch(project, findings, session_id=sid, episode_id=ep_id)
    else:
        _maybe_export_git_tracked(project)
        _bridge_heuristics(project, parsed["rules"], sid)

    digest = wake_up_digest(project, max_bytes=MAX_WAKE_DIGEST_BYTES)
    return {
        "state": ui_state,
        "duplicate": False,
        "stage_only": stage_only,
        "episode": episode,
        "memories": persisted_now,
        "staged_memories": staged_memories,
        "superseded": superseded_now,
        "pending": pending_now,
        "triage": triage_doc,
        "active_experiments": active_experiments,
        "digest": digest,
        "digest_bytes": len(digest.encode("utf-8")),
    }


def list_memories(
    project: Path | None,
    *,
    polarity: str | None = None,
    status: str | None = None,
    scope: str = "all",
) -> list[dict[str, Any]]:
    ws_path = _workspace_retro_dir(project) / "behavioral-memories.json"
    if not ws_path.is_file() and (_git_tracked_retro_dir(project) / "rules.json").is_file():
        with contextlib.suppress(OSError):
            import_git_tracked_retro(project)

    collected: list[dict[str, Any]] = []
    seen_texts: set[str] = set()
    quarantined_texts: set[str] = set()
    sources: list[Path] = []
    if scope in {"all", "workspace"}:
        sources.append(ws_path)
    if scope in {"all", "user"}:
        sources.append(_user_retro_dir() / "behavioral-memories.json")
    for src in sources:
        doc = _read_json(src, _empty_memories())
        is_ws = src == ws_path
        for item in doc.get("items") or []:
            if not isinstance(item, dict):
                continue
            txt_key = str(item.get("text") or "").casefold()
            item_status = str(item.get("status") or "").casefold()
            if is_ws and item_status == "quarantined" and txt_key:
                quarantined_texts.add(txt_key)
            if not is_ws and txt_key in quarantined_texts:
                continue
            if polarity and str(item.get("polarity") or "").casefold() != polarity.casefold():
                continue
            if status and item_status != status.casefold():
                continue
            if txt_key in seen_texts:
                continue
            seen_texts.add(txt_key)
            collected.append(item)
    collected.sort(key=_utility_score, reverse=True)
    return collected


def match_memories_for_surfaces(
    project: Path | None,
    surfaces: list[str] | set[str],
    *,
    scope: str = "all",
    include_workflow: bool = True,
    limit: int = 8,
) -> list[dict[str, Any]]:
    """Return active memories scoped to the requested subsystem surfaces, ranked by relevance."""
    wanted = {str(s).strip().casefold() for s in surfaces if str(s).strip()}
    if not wanted:
        return []
    mems = [
        m
        for m in list_memories(project, scope=scope)
        if m.get("status") not in {"quarantined", "superseded", "abandoned"}
    ]
    scored: list[tuple[int, int, float, dict[str, Any]]] = []
    for item in mems:
        item_surfaces = {str(s).strip().casefold() for s in (item.get("surfaces") or []) if str(s).strip()}
        exact_hits = len(item_surfaces & wanted)
        if exact_hits > 0:
            scored.append((1, exact_hits, _utility_score(item), item))
        elif include_workflow and "workflow" in item_surfaces:
            scored.append((0, 0, _utility_score(item), item))
    scored.sort(key=lambda row: (row[0], row[1], row[2]), reverse=True)
    return [row[3] for row in scored[: max(1, int(limit))]]


_PENDING_SCOPE_ALIASES = {
    "workspace": "workspace-local",
    "user": "user-global",
    "upstream": "upstream-harness",
}


def list_pending(project: Path | None, *, kind: str | None = None, scope: str | None = None) -> list[dict[str, Any]]:
    proj_tag = _proj_tag(project)
    ws_doc = _read_json(_workspace_retro_dir(project) / "pending-approvals.json", _empty_pending())
    mapped_scope = _PENDING_SCOPE_ALIASES.get(scope, scope) if scope else None

    # Read user-global pending for two-way status reconciliation & cross-repo visibility
    user_items: list[dict[str, Any]] = []
    if scope != "workspace":
        with contextlib.suppress(Exception):
            user_doc = _read_json(_user_retro_dir() / "pending-approvals.json", _empty_pending())
            user_items = [row for row in (user_doc.get("items") or []) if isinstance(row, dict)]

    user_status_by_key: dict[str, str] = {}
    for urow in user_items:
        ukey = _namespaced_key(urow, str(urow.get("origin_project") or ""))
        if ukey:
            user_status_by_key[ukey] = str(urow.get("status") or "pending")

    out: list[dict[str, Any]] = []
    ws_keys_seen: set[str] = set()
    for item in ws_doc.get("items") or []:
        if not isinstance(item, dict):
            continue
        raw_id = str(item.get("id") or "")
        ns_key = raw_id if ":" in raw_id else f"{proj_tag}:{raw_id}"
        ws_keys_seen.add(ns_key)
        ws_status = str(item.get("status") or "pending")
        u_status = user_status_by_key.get(ns_key)
        # Two-way sync: if resolved in user-global store, honor resolved state
        if ws_status != "pending" or (u_status is not None and u_status != "pending"):
            continue
        if kind and item.get("candidate_kind") != kind:
            continue
        if mapped_scope and item.get("portability_class") != mapped_scope:
            continue
        out.append(item)

    if scope != "workspace":
        for urow in user_items:
            ukey = _namespaced_key(urow, str(urow.get("origin_project") or ""))
            if not ukey or ukey in ws_keys_seen:
                continue
            if urow.get("status") != "pending":
                continue
            if kind and urow.get("candidate_kind") != kind:
                continue
            if mapped_scope and urow.get("portability_class") != mapped_scope:
                continue
            out.append(urow)

    return out


def _apply_pending_action(
    found: dict[str, Any],
    action: str,
    *,
    target: str,
    track_url: str | None,
    reason: str,
    sessions: int,
    archive_dir: Path,
    now: str,
) -> None:
    if action == "approve":
        if target == "upstream":
            found["status"] = "tracked-upstream" if track_url else "approved-user"
            if track_url:
                found["tracked_url"] = track_url
        elif target == "user":
            found["status"] = "approved-user"
        else:
            found["status"] = "approved-local"
    elif action == "reject":
        found["status"] = "rejected"
        found["reject_reason"] = reason
        rej_path = archive_dir / "meta-archive" / "rejected.json"
        rej = _read_json(rej_path, {"signatures": [], "reasons": []})
        sigs = list(rej.get("signatures") or [])
        sig = _rule_sig(str(found.get("title") or ""))
        if sig not in sigs:
            sigs.append(sig)
        rej["signatures"] = sigs[-200:]
        reasons = list(rej.get("reasons") or [])
        reasons.append(
            {
                "id": str(found.get("id") or ""),
                "signature": sig,
                "title": str(found.get("title") or "")[:160],
                "reason": str(reason or ""),
                "rejected_at": now,
            }
        )
        rej["reasons"] = reasons[-200:]
        _atomic_write_json(rej_path, rej)
    elif action == "defer":
        found["status"] = "deferred"
        found["defer_sessions"] = max(1, int(sessions))
    found["updated_at"] = now


def update_pending_status(
    project: Path | None,
    apr_id: str,
    action: str,
    *,
    target: str = "local",
    track_url: str | None = None,
    reason: str = "",
    sessions: int = 3,
) -> dict[str, Any]:
    rdir = _workspace_retro_dir(project)
    proj_tag = _proj_tag(project)
    now = _now_iso()
    local_candidate = apr_id.split(":", 1)[1] if apr_id.startswith(f"{proj_tag}:") else apr_id

    found: dict[str, Any] | None = None
    with _retro_lock(rdir):
        doc = _read_json(rdir / "pending-approvals.json", _empty_pending())
        for item in doc.get("items") or []:
            if isinstance(item, dict) and item.get("id") in {apr_id, local_candidate}:
                found = item
                break
        if found is not None:
            _apply_pending_action(
                found,
                action,
                target=target,
                track_url=track_url,
                reason=reason,
                sessions=sessions,
                archive_dir=rdir,
                now=now,
            )
            _atomic_write_json(rdir / "pending-approvals.json", doc)

    if found is not None:
        with contextlib.suppress(OSError):
            _sync_user_pending(project, [found])
        return found

    # Fallback: resolve cross-repo / namespaced item directly in user-global store
    udir = _user_retro_dir()
    with _retro_lock(udir):
        udoc = _read_json(udir / "pending-approvals.json", _empty_pending())
        ufound: dict[str, Any] | None = None
        for item in udoc.get("items") or []:
            if isinstance(item, dict) and item.get("id") == apr_id:
                ufound = item
                break
        if ufound is None:
            raise KeyError(f"unknown approval id: {apr_id}")
        _apply_pending_action(
            ufound,
            action,
            target=target,
            track_url=track_url,
            reason=reason,
            sessions=sessions,
            archive_dir=udir,
            now=now,
        )
        _atomic_write_json(udir / "pending-approvals.json", udoc)
        return ufound


def decrement_deferred_sessions(project: Path | None) -> list[dict[str, Any]]:
    """Decrement `defer_sessions` on deferred approvals at SessionStart; resurface at 0."""
    rdir = _workspace_retro_dir(project)
    now = _now_iso()
    changed_items: list[dict[str, Any]] = []
    resurfaced: list[dict[str, Any]] = []
    with _retro_lock(rdir):
        doc = _read_json(rdir / "pending-approvals.json", _empty_pending())
        for item in doc.get("items") or []:
            if not isinstance(item, dict) or item.get("status") != "deferred":
                continue
            remaining = int(item.get("defer_sessions") or 1) - 1
            if remaining <= 0:
                item["status"] = "pending"
                item["defer_sessions"] = 0
                resurfaced.append(item)
            else:
                item["defer_sessions"] = remaining
            item["updated_at"] = now
            changed_items.append(item)
        if changed_items:
            _atomic_write_json(rdir / "pending-approvals.json", doc)
    if changed_items:
        with contextlib.suppress(OSError):
            _sync_user_pending(project, changed_items)
    return resurfaced


def _apply_feedback(target_item: dict[str, Any], *, outcome: str, note: str) -> None:
    if outcome == "helpful":
        target_item["helpful_count"] = int(target_item.get("helpful_count") or 0) + 1
        target_item["weight"] = int(target_item.get("weight") or 1) + 1
    else:
        target_item["harmful_count"] = int(target_item.get("harmful_count") or 0) + 1
    helpful = int(target_item.get("helpful_count") or 0)
    harmful = int(target_item.get("harmful_count") or 0)
    if harmful >= 2 and harmful > helpful:
        target_item["status"] = "quarantined"
    elif target_item.get("polarity") == "START" and target_item.get("status") == "experimenting" and helpful >= 2 and harmful == 0:
        target_item["polarity"] = "KEEP"
        target_item["status"] = "adopted"
    if note:
        target_item["last_feedback_note"] = note[:160]
    target_item["last_verified_at"] = _now_iso()


def record_memory_feedback(project: Path | None, ret_id: str, *, outcome: str, note: str = "") -> dict[str, Any]:
    """Record Gain/Regression telemetry; auto-quarantine harmful rules and auto-adopt validated START rules (#787 P2/P6)."""
    if outcome not in {"helpful", "harmful"}:
        raise ValueError("outcome must be helpful or harmful")
    rdir = _workspace_retro_dir(project)
    proj_tag = _proj_tag(project)
    local_candidate = ret_id.split(":", 1)[1] if ret_id.startswith(f"{proj_tag}:") else ret_id

    target_item: dict[str, Any] | None = None
    with _retro_lock(rdir):
        doc = _read_json(rdir / "behavioral-memories.json", _empty_memories())
        for item in doc.get("items") or []:
            if isinstance(item, dict) and item.get("id") in {ret_id, local_candidate}:
                target_item = item
                break
        if target_item is not None:
            _apply_feedback(target_item, outcome=outcome, note=note)
            _atomic_write_json(rdir / "behavioral-memories.json", doc)

    if target_item is not None:
        if target_item.get("scope") == "user-global":
            with contextlib.suppress(OSError):
                _sync_user_memories(project, [target_item])
        _maybe_export_git_tracked(project)
        return target_item

    # Fallback: lookup namespaced memory in user-global store
    udir = _user_retro_dir()
    with _retro_lock(udir):
        udoc = _read_json(udir / "behavioral-memories.json", _empty_memories())
        utarget: dict[str, Any] | None = None
        for item in udoc.get("items") or []:
            if isinstance(item, dict) and item.get("id") == ret_id:
                utarget = item
                break
        if utarget is None:
            raise KeyError(f"unknown memory id: {ret_id}")
        _apply_feedback(utarget, outcome=outcome, note=note)
        _atomic_write_json(udir / "behavioral-memories.json", udoc)
        return utarget


def promote_rule(project: Path | None, ret_id: str, *, to: str = "check") -> dict[str, Any]:
    """Promote high-weight rule to executable check or L2 skill draft (#787 P7)."""
    rdir = _workspace_retro_dir(project)
    with _retro_lock(rdir):
        doc = _read_json(rdir / "behavioral-memories.json", _empty_memories())
        item = next((m for m in (doc.get("items") or []) if isinstance(m, dict) and m.get("id") == ret_id), None)
        if item is None:
            raise KeyError(f"unknown memory id: {ret_id}")
        if int(item.get("weight") or 0) < 4 and int(item.get("helpful_count") or 0) < 3:
            raise ValueError(f"insufficient evidence for promotion on {ret_id} (need weight >= 4 or helpful >= 3)")
        target = to if to in {"check", "skill", "upstream-draft"} else "check"
        item["promotion_target"] = "executable-check" if target == "check" else ("workflow-skill" if target == "skill" else "upstream-draft")
        _atomic_write_json(rdir / "behavioral-memories.json", doc)
    if item.get("scope") == "user-global":
        with contextlib.suppress(OSError):
            _sync_user_memories(project, [item])
    _maybe_export_git_tracked(project)
    slug = re.sub(r"[^a-z0-9]+", "_", str(item.get("id") or "rule").casefold()).strip("_")
    return {
        "id": ret_id,
        "promotion_target": item["promotion_target"],
        "l1_bytes_delta": 0,
        "artifact": (
            f"def check_{slug}(obs):\n    '''Zero-token check: {item.get('text')}'''\n    return []\n"
            if target == "check"
            else f"## {ret_id} ({item.get('polarity')})\n\n{item.get('text')}\n"
        ),
    }


def compute_meta_kpis(project: Path | None) -> dict[str, Any]:
    """Compute Darwin-Gödel Meta-RSI KPIs (#787 P9)."""
    rdir = _workspace_retro_dir(project)
    mem_doc = _read_json(rdir / "behavioral-memories.json", _empty_memories())
    pend_doc = _read_json(rdir / "pending-approvals.json", _empty_pending())
    archive_path = rdir / "meta-archive" / "archive.json"
    archive = _read_json(archive_path, {"versions": [{"id": "v1", "experiment_cap": MAX_ACTIVE_EXPERIMENTS, "dedupe_threshold": 0.72}]})
    mems = [m for m in (mem_doc.get("items") or []) if isinstance(m, dict)]
    pends = [p for p in (pend_doc.get("items") or []) if isinstance(p, dict)]
    total_gain = sum(int(m.get("helpful_count") or 0) for m in mems)
    total_reg = sum(int(m.get("harmful_count") or 0) for m in mems)
    stops = [m for m in mems if m.get("polarity") == "STOP"]
    suppressed = sum(1 for m in stops if int(m.get("harmful_count") or 0) == 0)
    resolved = sum(1 for p in pends if p.get("status") != "pending")
    promoted = sum(1 for m in mems if m.get("promotion_target") == "executable-check")
    return {
        "repeat_failure_suppression_rate": round(suppressed / max(1, len(stops)), 3),
        "gain_regression_ratio": round(total_gain / max(1, total_reg), 3),
        "approval_resolution_rate": round(resolved / max(1, len(pends)), 3),
        "executable_promotion_ratio": round(promoted / max(1, len(mems)), 3),
        "archive_versions": len(archive.get("versions") or []),
    }


def rollback_meta(project: Path | None, version_id: str) -> dict[str, Any]:
    rdir = _workspace_retro_dir(project)
    archive = _read_json(rdir / "meta-archive" / "archive.json", {"versions": []})
    for ver in archive.get("versions") or []:
        if isinstance(ver, dict) and ver.get("id") == version_id:
            return {"rolled_back_to": version_id, "config": ver}
    raise KeyError(f"unknown meta-archive version: {version_id}")


def show_episode(project: Path | None, *, episode_id: str | None = None, descend_id: str | None = None) -> dict[str, Any]:
    rdir = _workspace_retro_dir(project)
    ledger = _read_json(rdir / "retro-ledger.json", _empty_ledger())
    episodes = [e for e in (ledger.get("episodes") or []) if isinstance(e, dict)]
    if descend_id:
        mems = list_memories(project, scope="all")
        hit = next((m for m in mems if m.get("id") == descend_id), None)
        if hit is None:
            raise KeyError(f"unknown memory id: {descend_id}")
        ep_ref = (hit.get("evidence_links") or {}).get("episode_id")
        ep = next((e for e in episodes if e.get("id") == ep_ref), None)
        return {"memory": hit, "episode": ep}
    if not episodes:
        raise KeyError("no retrospective episodes recorded")
    if episode_id:
        ep = next((e for e in episodes if e.get("id") == episode_id), None)
        if ep is None:
            raise KeyError(f"unknown episode id: {episode_id}")
        return {"episode": ep}
    return {"episode": episodes[-1]}


def wake_up_digest(
    project: Path | None,
    *,
    max_bytes: int = MAX_WAKE_DIGEST_BYTES,
    surfaces: list[str] | None = None,
) -> str:
    """Build deterministic <= 320 B behavioral guardrail & pending-approval locator (#787 P10)."""
    if os.environ.get("CHAOSENGINE_RETRO_MEMORY", "1").strip() == "0":
        return ""
    if surfaces:
        mems = match_memories_for_surfaces(project, surfaces, scope="all", limit=16)
    else:
        mems = [
            m
            for m in list_memories(project, scope="all")
            if m.get("status") not in {"quarantined", "superseded", "abandoned"}
        ]
    stops = [m for m in mems if m.get("polarity") == "STOP"][:2]
    starts = [m for m in mems if m.get("polarity") == "START"][:1]
    keeps = [m for m in mems if m.get("polarity") == "KEEP"][:1]
    pending = list_pending(project)

    rule_parts: list[str] = []
    for m in [*stops, *starts, *keeps]:
        txt = str(m.get("text") or "").strip()
        if len(txt) > 72:
            txt = txt[:69].rstrip() + "..."
        rule_parts.append(f"[{m.get('polarity')}:{m.get('id')}] {txt}")

    pending_line = ""
    if pending:
        cli_hint = _tool_cli_hint(project)
        pending_line = f"[retro] {len(pending)} pending -> python3 {cli_hint} retro pending"

    if not rule_parts and not pending_line:
        return ""

    def _join(rules: list[str], pend: str) -> str:
        return "\n".join([*rules, *([pend] if pend else [])])

    out = _join(rule_parts, pending_line)
    # Trim lower-priority non-pending tail rules first (KEEP -> START -> 2nd STOP), preserving top STOP rule.
    while len(out.encode("utf-8")) > max_bytes and len(rule_parts) > 1:
        rule_parts.pop()
        out = _join(rule_parts, pending_line)
    if len(out.encode("utf-8")) > max_bytes and rule_parts and pending_line:
        if len(rule_parts[0].encode("utf-8")) <= max_bytes:
            pending_line = ""
            out = _join(rule_parts, pending_line)
    raw = out.encode("utf-8")
    if len(raw) > max_bytes:
        out = raw[: max_bytes - 3].decode("utf-8", errors="ignore").rstrip() + "..."
    return out
