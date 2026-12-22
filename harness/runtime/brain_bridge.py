"""Graphify and MemPalace bridge: anchors, temporal triples, tunnels, explain."""
from __future__ import annotations
import contextlib
import json
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any
def canonical_anchor(repo_rel_path: str, symbol: str | None = None) -> str:
    """POSIX ``path`` or ``path::symbol``."""
    text = str(repo_rel_path or "").replace("\\", "/").strip()
    while text.startswith("./"):
        text = text[2:]
    path = Path(text).as_posix() if text else ""
    symbol_text = str(symbol or "").strip()
    return f"{path}::{symbol_text}" if symbol_text else path
def _palace(project: Path) -> Path:
    import runtime.stores as stores
    return stores.resolve_palace(project)
def _database(project: Path) -> Path:
    return _palace(project) / "knowledge_graph.sqlite3"
def ensure_kg_schema(connection: sqlite3.Connection) -> None:
    """Create full KG schema (nodes, triples, tunnels), indexes, WAL, and busy_timeout."""
    connection.execute("PRAGMA busy_timeout = 5000")
    try:
        connection.execute("PRAGMA journal_mode = WAL")
    except sqlite3.Error:
        pass
    connection.execute("CREATE TABLE IF NOT EXISTS nodes (id INTEGER PRIMARY KEY, entity TEXT UNIQUE, kind TEXT, wing TEXT, room TEXT, metadata_json TEXT)")
    connection.execute("CREATE TABLE IF NOT EXISTS triples (subject TEXT NOT NULL, predicate TEXT NOT NULL, object TEXT NOT NULL, wing TEXT, room TEXT, valid_to TEXT)")
    connection.execute("CREATE TABLE IF NOT EXISTS tunnels (source_room TEXT NOT NULL, target_room TEXT NOT NULL, label TEXT NOT NULL, wing TEXT)")
    connection.execute("CREATE INDEX IF NOT EXISTS idx_triples_subject_valid ON triples(subject, valid_to)")
    connection.execute("CREATE INDEX IF NOT EXISTS idx_triples_object_valid ON triples(object, valid_to)")
    connection.execute("CREATE INDEX IF NOT EXISTS idx_tunnels_wing_rooms ON tunnels(wing, source_room, target_room)")
def _connect(project: Path) -> sqlite3.Connection:
    database = _database(project)
    database.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(database, timeout=5.0)
    ensure_kg_schema(connection)
    return connection
def _connect_ro(database: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(f"{database.resolve().as_uri()}?mode=ro", uri=True, timeout=5.0)
    with contextlib.suppress(sqlite3.Error):
        conn.execute("PRAGMA busy_timeout = 5000")
    return conn
def _quarantine_sql_clause() -> str:
    """SQL predicate filtering quarantined/untrusted rows before LIMIT."""
    trusted_origins = "('owner', 'learning-session', 'verifier', 'doctor', 'ci', 'legacy')"
    pred_norm = "LOWER(TRIM(COALESCE(predicate, '')))"
    q_pred_norm = "LOWER(TRIM(COALESCE(q.predicate, '')))"
    return (
        " AND LOWER(TRIM(COALESCE(wing, ''))) != 'quarantined'"
        " AND LOWER(TRIM(COALESCE(room, ''))) NOT IN ('web', 'tool-output', 'other-agent', 'unknown', 'org-hub')"
        f" AND {pred_norm} != 'trust:quarantined'"
        f" AND NOT ({pred_norm} LIKE 'origin:%' AND LOWER(TRIM(SUBSTR(TRIM(COALESCE(predicate, '')), 8))) NOT IN {trusted_origins})"
        " AND NOT EXISTS ("
        "SELECT 1 FROM triples q WHERE (q.valid_to IS NULL OR q.valid_to = '')"
        " AND ((q.subject = triples.subject AND (TRIM(COALESCE(q.object, '')) = '' OR q.object = triples.object))"
        " OR (TRIM(COALESCE(q.object, '')) = '' AND q.subject = triples.object))"
        f" AND ({q_pred_norm} = 'trust:quarantined'"
        f" OR ({q_pred_norm} LIKE 'origin:%' AND LOWER(TRIM(SUBSTR(TRIM(COALESCE(q.predicate, '')), 8))) NOT IN {trusted_origins}))"
        ")"
    )
def _import_sibling_runtime(name: str):
    try:
        return __import__(f"runtime.{name}", fromlist=[name])
    except ImportError:
        _h = str(Path(__file__).resolve().parents[1])
        if _h not in sys.path:
            sys.path.insert(0, _h)
        return __import__(f"runtime.{name}", fromlist=[name])
def kg_query(project: Path, entity: str, *, include_expired: bool = False, limit: int = 100, filter_quarantined: bool = False) -> dict[str, Any]:
    """Triples whose subject or object matches ``entity``."""
    wanted = str(entity or "").strip()
    if not wanted:
        return {"triples": [], "degraded": True, "reason": "empty-entity"}
    database = _database(project)
    if not database.is_file():
        return {"triples": [], "degraded": True, "reason": "kg-absent"}
    capped = max(1, min(int(limit or 100), 1000))
    try:
        connection = _connect_ro(database)
    except sqlite3.Error as error:
        return {"triples": [], "degraded": True, "reason": str(error)}
    with contextlib.closing(connection):
        like_pat = f"%{_escape_like(wanted)}%"
        sql = "SELECT subject, predicate, object, wing, room, valid_to FROM triples WHERE (subject = ? OR object = ? OR subject LIKE ? ESCAPE '\\' OR object LIKE ? ESCAPE '\\')"
        if not include_expired:
            sql += " AND (valid_to IS NULL OR valid_to = '')"
        if filter_quarantined:
            sql += _quarantine_sql_clause()
        try:
            rows = connection.execute(sql + " LIMIT ?", (wanted, wanted, like_pat, like_pat, capped)).fetchall()
        except sqlite3.Error as error:
            return {"triples": [], "degraded": True, "reason": str(error)}
    triples = [{"subject": s, "predicate": p, "object": o, "wing": w, "room": r, "valid_to": v} for s, p, o, w, r, v in rows]
    return {"triples": triples, "degraded": False}
def kg_invalidate(project: Path, entity: str) -> dict[str, Any]:
    """Close live triples that name ``entity``."""
    connection = _connect(project)
    try:
        cursor = connection.execute(
            "UPDATE triples SET valid_to = 'superseded' WHERE valid_to IS NULL AND (subject = ? OR object = ?)",
            (entity, entity),
        )
        connection.commit()
        return {"ok": True, "updated": int(cursor.rowcount)}
    finally:
        connection.close()
def kg_record(
    project: Path, *, subject: str, predicate: str, obj: str, wing: str, room: str, supersedes: str | None = None, deduplicate: bool = True,
) -> dict[str, Any]:
    """Write one temporal triple. ``supersedes`` invalidates the old entity first."""
    fields = {"subject": str(subject).strip(), "predicate": str(predicate).strip(), "object": str(obj).strip(), "wing": str(wing).strip(), "room": str(room).strip()}
    if any(not v for v in fields.values()):
        return {"ok": False, "reason": "empty-field"}
    if supersedes:
        kg_invalidate(project, supersedes)
    connection = _connect(project)
    try:
        if deduplicate and not supersedes:
            existing = connection.execute(
                "SELECT 1 FROM triples WHERE subject = ? AND predicate = ? AND object = ? AND wing = ? AND room = ? AND (valid_to IS NULL OR valid_to = '') LIMIT 1",
                (fields["subject"], fields["predicate"], fields["object"], fields["wing"], fields["room"]),
            ).fetchone()
            if existing is not None:
                return {"ok": True, "triple": fields, "supersedes": supersedes, "deduplicated": True}
        connection.execute(
            "INSERT INTO triples (subject, predicate, object, wing, room, valid_to) VALUES (?, ?, ?, ?, ?, NULL)",
            (fields["subject"], fields["predicate"], fields["object"], fields["wing"], fields["room"]),
        )
        connection.commit()
    finally:
        connection.close()
    return {"ok": True, "triple": fields, "supersedes": supersedes, "deduplicated": False}
def tunnel_link(
    project: Path, *, source_room: str, target_room: str, label: str, wing: str | None = None, deduplicate: bool = True,
) -> dict[str, Any]:
    if not all(str(v or "").strip() for v in (source_room, target_room, label)):
        return {"ok": False, "reason": "empty-field"}
    s_room, t_room, lbl = source_room.strip(), target_room.strip(), label.strip()
    connection = _connect(project)
    try:
        if deduplicate:
            existing = connection.execute(
                "SELECT 1 FROM tunnels WHERE source_room = ? AND target_room = ? AND label = ? AND COALESCE(wing, '') = COALESCE(?, '') LIMIT 1",
                (s_room, t_room, lbl, wing),
            ).fetchone()
            if existing is not None:
                return {"ok": True, "source": source_room, "target": target_room, "label": label, "wing": wing, "deduplicated": True}
        connection.execute(
            "INSERT INTO tunnels (source_room, target_room, label, wing) VALUES (?, ?, ?, ?)",
            (s_room, t_room, lbl, wing),
        )
        connection.commit()
    finally:
        connection.close()
    return {"ok": True, "source": source_room, "target": target_room, "label": label, "wing": wing, "deduplicated": False}
def _resolve_graph_path(project: Path) -> Path:
    candidates: list[Path] = []
    with contextlib.suppress(ImportError, OSError, RuntimeError):
        import runtime.stores as stores
        candidates.append(stores.resolve_graph_out(project) / "graph.json")
    candidates.append(Path(project) / "graphify-out" / "graph.json")
    for c in candidates:
        if c.is_file() and not c.is_symlink():
            return c
    return candidates[0]
def load_graph_json(project: Path) -> dict[str, Any]:
    """Load graph.json in-process, normalizing edges/links and overlaying fresher graph-delta.json."""
    root = Path(project)
    path = _resolve_graph_path(root)
    delta_path = root / ".chaos-engine-state" / "graph-delta.json"
    empty = {"exists": False, "path": str(path), "nodes": [], "edges": [], "hyperedges": [], "schema_version": None, "mtime": None}
    base_exists, stat_mtime, payload, base_err = False, None, {}, None
    if not path.is_symlink() and path.is_file():
        try:
            stat_mtime = path.stat().st_mtime
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                payload, base_exists = raw, True
            else:
                base_err = "graph-not-object"
        except (OSError, UnicodeError, json.JSONDecodeError) as error:
            base_err = str(error)
    else:
        base_err = "graph-absent"
    delta_payload, delta_mtime = None, None
    if not delta_path.is_symlink() and delta_path.is_file():
        try:
            delta_mtime = delta_path.stat().st_mtime
            if not base_exists or (stat_mtime is not None and delta_mtime >= stat_mtime):
                raw_d = json.loads(delta_path.read_text(encoding="utf-8"))
                if isinstance(raw_d, dict):
                    delta_payload = raw_d
        except (OSError, UnicodeError, json.JSONDecodeError):
            delta_payload = None
    if not base_exists and delta_payload is None:
        return {**empty, "mtime": stat_mtime, "error": base_err}
    delta_files = {canonical_anchor(str(f)) for f in (delta_payload.get("files") or []) if isinstance(f, str) and f.strip()} if delta_payload else set()
    nodes = [
        n for n in (payload.get("nodes") or [])
        if isinstance(n, dict) and (not delta_files or canonical_anchor(str(n.get("source_file") or n.get("file") or n.get("path") or "")) not in delta_files)
    ]
    pruned_ids = {str(n.get("id")) for n in (payload.get("nodes") or []) if isinstance(n, dict) and n.get("id") is not None and delta_files and canonical_anchor(str(n.get("source_file") or n.get("file") or n.get("path") or "")) in delta_files}
    if delta_payload:
        nodes.extend(n for n in (delta_payload.get("nodes") or []) if isinstance(n, dict))
    edges: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for src_obj, prune in ((payload, bool(pruned_ids)), (delta_payload or {}, False)):
        for key in ("edges", "links"):
            for edge in src_obj.get(key) if isinstance(src_obj.get(key), list) else []:
                if not isinstance(edge, dict):
                    continue
                s, t = str(edge.get("source") or edge.get("from") or ""), str(edge.get("target") or edge.get("to") or "")
                if prune and (s in pruned_ids or t in pruned_ids):
                    continue
                sig = (s, t, str(edge.get("relation") or edge.get("type") or edge.get("label") or ""))
                if sig not in seen:
                    seen.add(sig)
                    edges.append(edge)
    hyperedges = [h for h in (payload.get("hyperedges") or []) if isinstance(h, dict)]
    eff_mtime = max(x for x in (stat_mtime, delta_mtime) if x is not None) if (stat_mtime is not None or delta_mtime is not None) else None
    return {"exists": True, "path": str(path if base_exists else delta_path), "nodes": nodes, "edges": edges, "hyperedges": hyperedges, "schema_version": payload.get("schema_version"), "mtime": eff_mtime, "error": None}
def _graph_staleness(project: Path, graph: dict[str, Any]) -> dict[str, Any]:
    if not graph.get("exists"):
        return {"fresh": False, "status": "absent", "detail": str(graph.get("error") or "graph-absent")}
    try:
        import runtime.stores as stores
        fresh, detail = stores.graph_freshness(Path(project))
        return {"fresh": bool(fresh), "status": "fresh" if fresh else (str(detail).split(" ", 1)[0] or "stale"), "detail": str(detail)}
    except (ImportError, OSError, RuntimeError, ValueError):
        mtime = graph.get("mtime")
        return {"fresh": True, "status": "unknown", "age_seconds": max(0, int(time.time() - float(mtime))) if isinstance(mtime, (int, float)) else None}
def _node_file_line(node: dict[str, Any]) -> str | None:
    raw = str(node.get("source_file") or node.get("file") or node.get("path") or "").strip()
    if not raw:
        return None
    norm = canonical_anchor(raw)
    line = node.get("line") or node.get("lineno") or node.get("start_line")
    if (isinstance(line, int) and line > 0) or (isinstance(line, str) and line.isdigit()):
        return f"{norm}:{line}"
    return norm
def _graphify_explain(project: Path, symbol: str) -> dict[str, Any]:
    graph = load_graph_json(project)
    staleness = _graph_staleness(project, graph)
    if not graph.get("exists"):
        return {"symbol": symbol, "project": str(project), "callers": [], "callees": [], "file_line": None, "file:line": None, "community": None, "staleness": staleness, "degraded": True, "reason": str(graph.get("error") or "graph-absent")}
    wanted = str(symbol or "").strip()
    anchor = canonical_anchor(wanted) if "::" in wanted else wanted
    short = anchor.split("::", 1)[-1]
    want_file = anchor.split("::", 1)[0] if "::" in anchor else ""
    nodes: list[dict[str, Any]] = graph["nodes"]
    by_id = {str(n.get("id")): n for n in nodes if n.get("id") is not None}
    def _hit(node: dict[str, Any], ci: bool = False) -> bool:
        nid, lbl = str(node.get("id") or ""), str(node.get("label") or node.get("name") or "")
        src = canonical_anchor(str(node.get("source_file") or node.get("file") or node.get("path") or ""))
        targets = (nid, lbl, canonical_anchor(src, lbl) if src and lbl else "")
        probes = (wanted, anchor) if want_file else (wanted, anchor, short)
        if ci:
            return bool({t.casefold() for t in targets if t} & {p.casefold() for p in probes if p}) or (bool(want_file) and src.casefold().endswith(want_file.casefold()) and lbl.casefold() == short.casefold())
        return any(p and p in targets for p in probes) or (bool(want_file) and src.endswith(want_file) and lbl == short)
    matched = [n for n in nodes if _hit(n)] or [n for n in nodes if _hit(n, True)]
    mids = {str(n.get("id") or n.get("label") or "") for n in matched} - {""} or ({wanted, short} if wanted else set())
    callers, callees, seen_in, seen_out = [], [], set(), set()
    for edge in graph["edges"]:
        src, tgt = str(edge.get("source") or edge.get("from") or ""), str(edge.get("target") or edge.get("to") or "")
        rel = str(edge.get("relation") or edge.get("type") or edge.get("label") or "calls")
        if tgt in mids and src and src != tgt and (src, rel) not in seen_in:
            seen_in.add((src, rel))
            sn = by_id.get(src, {})
            callers.append({"id": src, "label": str(sn.get("label") or src), "relation": rel, "file:line": _node_file_line(sn)})
        if src in mids and tgt and src != tgt and (tgt, rel) not in seen_out:
            seen_out.add((tgt, rel))
            tn = by_id.get(tgt, {})
            callees.append({"id": tgt, "label": str(tn.get("label") or tgt), "relation": rel, "file:line": _node_file_line(tn)})
    primary = matched[0] if matched else {}
    fl = _node_file_line(primary)
    comm = primary.get("community") or primary.get("cluster") or primary.get("group")
    return {"symbol": symbol, "project": str(project), "matched_id": primary.get("id"), "callers": callers, "callees": callees, "file_line": fl, "file:line": fl, "community": str(comm) if comm and str(comm).strip() else None, "staleness": staleness, "degraded": False}
def build_compaction_survival_packet(root: Path, *, max_paths: int = 8, max_brief_chars: int = 600) -> dict[str, Any]:
    """Pure read-only compaction survival packet (active brief, top cited paths, wake-pack, staleness)."""
    project, state = Path(root), Path(root) / ".chaos-engine-state"
    active_brief, brief_source = "", None
    for name in ("ce-brief.md", "active-brief.md", "brain-map.md"):
        cand = state / name
        if cand.is_file() and not cand.is_symlink():
            with contextlib.suppress(OSError):
                text = cand.read_text(encoding="utf-8", errors="ignore").strip()
                if text:
                    active_brief, brief_source = text[:max_brief_chars], f".chaos-engine-state/{name}"
                    break
    top_cited: list[str] = []
    for name in ("retrieve-justification.json", "retrieve-citations.json", "mindset.json", "session-citations.json"):
        cand = state / name
        if not cand.is_file() or cand.is_symlink():
            continue
        try:
            payload = json.loads(cand.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            continue
        if isinstance(payload, dict):
            for key in ("citations", "paths", "cited_paths", "top_paths", "files"):
                val = payload.get(key)
                items = [str(i) for i in val if isinstance(i, str) and i.strip()] if isinstance(val, list) else (
                    [str(k) for k, _ in sorted(val.items(), key=lambda kv: (-(kv[1] if isinstance(kv[1], (int, float)) else 0), str(kv[0])))] if isinstance(val, dict) else []
                )
                for p in items:
                    if p not in top_cited and len(top_cited) < max_paths:
                        top_cited.append(p)
        if len(top_cited) >= max_paths:
            break
    wake_pack = next((f".chaos-engine-state/{n}" for n in ("wake-pack.md", "wake-pack.json", "brain-map.md") if (state / n).is_file() and not (state / n).is_symlink()), None)
    staleness = _graph_staleness(project, load_graph_json(project))
    parts = [x for x in (f"brief={brief_source}" if brief_source else "", "cited=" + ",".join(top_cited[:4]) if top_cited else "", f"wake_pack={wake_pack}" if wake_pack else "", f"graph={staleness.get('status', 'unknown')}") if x]
    return {"active_brief": active_brief, "brief_source": brief_source, "top_cited_paths": top_cited[:max_paths], "wake_pack_pointer": wake_pack, "staleness": staleness, "summary": " | ".join(parts)}
def _vault_anchor_notes(project: Path, symbol: str) -> list[dict[str, str]]:
    """Find domain wiki notes referencing ``path::symbol`` code anchors (#635)."""
    try:
        from runtime import user_overlay
        overlay = user_overlay.project_overlay(Path(project))
    except (OSError, ImportError):
        return []
    wiki = overlay / "wiki"
    if not wiki.is_dir() or not str(symbol or "").strip():
        return []
    anchor = canonical_anchor(symbol) if "::" in symbol else symbol.strip()
    short_sym = anchor.split("::", 1)[-1]
    notes: list[dict[str, str]] = []
    for path in sorted(wiki.rglob("*.md")):
        if not path.is_file() or path.name in {"index.md", "log.md"}:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        rel = path.relative_to(overlay).as_posix()
        if anchor in text or (short_sym and f"::{short_sym}" in text):
            notes.append({"path": rel})
        elif path.relative_to(wiki).as_posix().startswith("technology/"):
            file_part = anchor.split("::", 1)[0]
            if (file_part and file_part in text) or (short_sym and short_sym.casefold() in text.casefold()):
                notes.append({"path": rel})
            elif file_part:
                for ln in text.splitlines():
                    if ln.startswith("code_areas:") or ln.startswith("subprojects:"):
                        try:
                            vals = json.loads(ln.split(":", 1)[1].strip())
                        except ValueError:
                            vals = []
                        if any(
                            isinstance(v, str) and v.strip() and v.strip() != "."
                            and (file_part == v.strip() or file_part.startswith(v.strip().rstrip("/") + "/"))
                            for v in (vals if isinstance(vals, list) else [])
                        ):
                            notes.append({"path": rel})
                            break
    return notes
_VAULT_WIKILINK_RE = None
_VAULT_ANCHOR_RE = None
def sync_vault_links(project: Path) -> dict[str, Any]:
    """Sync compiled ``wiki/`` wikilinks and ``path::symbol`` anchors into ``knowledge_graph.sqlite3``."""
    import re
    global _VAULT_WIKILINK_RE, _VAULT_ANCHOR_RE
    if _VAULT_WIKILINK_RE is None:
        _VAULT_WIKILINK_RE = re.compile(r"(?<!!)\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|[^\]]*)?\]\]")
    if _VAULT_ANCHOR_RE is None:
        _VAULT_ANCHOR_RE = re.compile(r"\b([A-Za-z0-9_./-]+\.[A-Za-z0-9]+::[A-Za-z0-9_.-]+)\b")
    try:
        from runtime import user_overlay
        overlay = user_overlay.project_overlay(Path(project))
    except (OSError, ImportError):
        return {"ok": False, "reason": "overlay-unavailable", "triples": 0}
    wiki = overlay / "wiki"
    if not wiki.is_dir():
        return {"ok": True, "pages": 0, "triples": 0}
    notes = [p for p in sorted(wiki.rglob("*.md")) if p.is_file() and not p.is_symlink() and p.name not in {"index.md", "log.md"}]
    rows: list[tuple[str, str, str, str, str]] = []
    for path in notes:
        rel_wiki, room = path.relative_to(wiki).with_suffix("").as_posix(), path.parent.name
        text = path.read_text(encoding="utf-8", errors="ignore")
        if text.startswith("---"):
            fm_block = text.split("\n---", 1)[0]
            if re.search(r"(?im)^trust\s*:\s*(?:[\"']?)quarantined(?:[\"']?)\s*(?:#.*)?$", fm_block):
                continue
        for target in dict.fromkeys(m.strip() for m in _VAULT_WIKILINK_RE.findall(text) if m.strip()):
            rows.append((rel_wiki, "links_to", target, "wiki-vault", room))
        for raw_anchor in dict.fromkeys(_VAULT_ANCHOR_RE.findall(text)):
            rows.append((rel_wiki, "anchors", canonical_anchor(raw_anchor), "wiki-vault", room))
        if rel_wiki.startswith("technology/"):
            for ln in text.splitlines():
                if ln.startswith("dependency:"):
                    dep = ln.split(":", 1)[1].strip()
                    if dep:
                        rows.append((rel_wiki, "documents_dependency", dep, "wiki-vault", room))
                elif ln.startswith("subprojects:") or ln.startswith("code_areas:"):
                    pred = "applies_to_subproject" if ln.startswith("subprojects:") else "applies_to_code_area"
                    raw_val = ln.split(":", 1)[1].strip()
                    try:
                        vals = json.loads(raw_val)
                        if isinstance(vals, list):
                            for val in vals:
                                if str(val).strip():
                                    rows.append((rel_wiki, pred, str(val).strip(), "wiki-vault", room))
                    except ValueError:
                        pass
    try:
        connection = _connect(Path(project))
        try:
            connection.execute("DELETE FROM triples WHERE wing = 'wiki-vault'")
            if rows:
                connection.executemany("INSERT INTO triples (subject, predicate, object, wing, room, valid_to) VALUES (?, ?, ?, ?, ?, NULL)", rows)
            connection.commit()
        finally:
            connection.close()
    except sqlite3.Error as error:
        return {"ok": False, "reason": str(error), "pages": len(notes), "triples": 0}
    return {"ok": True, "pages": len(notes), "triples": len(rows)}
FAULT_SIDES = (
    "prompt-or-skill",
    "hook-or-guard",
    "tool-or-cli",
    "memory-or-brain",
    "subagent-handoff",
    "grader-or-test",
    "environment",
)
MEMORY_FAULT_MODES = (
    "missed-write",
    "state-staleness",
    "overgeneralization",
    "rationale-erosion",
    "pollution",
    "redundancy",
    "missed-read",
    "following-failure",
    "subagent-handoff-loss",
)
MAX_BLAST_RADIUS_NODES = 200
def validate_fault_side(fault_side: str) -> str:
    value = str(fault_side or "").strip().casefold()
    if value not in FAULT_SIDES:
        raise ValueError(f"fault_side must be one of {FAULT_SIDES}")
    return value
def validate_memory_fault_mode(memory_mode: str) -> str:
    value = str(memory_mode or "").strip().casefold()
    if value not in MEMORY_FAULT_MODES:
        raise ValueError(f"memory_mode must be one of {MEMORY_FAULT_MODES}")
    return value
def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
def record_causal_root_cause(
    project: Path,
    *,
    anchor: str,
    root_cause: str,
    mitigation: str = "",
    fault_side: str = "tool-or-cli",
    memory_mode: str | None = None,
    wing: str = "chaosbrain",
    room: str = "rca",
    origin: str = "learning-session",
) -> dict[str, Any]:
    """Record privacy-scrubbed, provenance-checked causal root-cause & mitigation triples."""
    fs = validate_fault_side(fault_side)
    mm = validate_memory_fault_mode(memory_mode) if memory_mode is not None else None
    memory_provenance = _import_sibling_runtime("memory_provenance")
    retro_distill = _import_sibling_runtime("retro_distill")
    prov_item = memory_provenance.stamp_fields(origin=origin)
    if not memory_provenance.is_retrievable(prov_item):
        return {"ok": False, "reason": "untrusted-origin", "origin": prov_item.get("origin", origin)}
    w_norm = str(wing or "").strip().casefold()
    r_norm = str(room or "").strip().casefold()
    if w_norm == "quarantined" or r_norm in memory_provenance.UNTRUSTED_ORIGINS or r_norm == memory_provenance.ORG_HUB_ORIGIN:
        return {"ok": False, "reason": "quarantined-target", "wing": wing, "room": room}
    raw_anchor = canonical_anchor(anchor) if "::" in anchor else str(anchor or "").strip()
    canon_anchor = retro_distill.scrub_distill_text(raw_anchor)
    clean_cause = retro_distill.scrub_distill_text(root_cause)
    clean_mit = retro_distill.scrub_distill_text(mitigation) if mitigation else ""
    if not canon_anchor or not clean_cause:
        return {"ok": False, "reason": "empty-anchor-or-cause"}
    triples_written: list[dict[str, Any]] = [
        kg_record(project, subject=canon_anchor, predicate="caused_by", obj=clean_cause, wing=wing, room=room),
        kg_record(project, subject=canon_anchor, predicate=f"fault_side:{fs}", obj=clean_cause, wing=wing, room=room),
    ]
    if mm:
        triples_written.append(
            kg_record(project, subject=canon_anchor, predicate=f"memory_mode:{mm}", obj=clean_cause, wing=wing, room=room)
        )
    if clean_mit:
        triples_written.append(
            kg_record(project, subject=canon_anchor, predicate="mitigated_by", obj=clean_mit, wing=wing, room=room)
        )
    ok = all(bool(t.get("ok")) for t in triples_written)
    return {
        "ok": ok,
        "anchor": canon_anchor,
        "fault_side": fs,
        "memory_mode": mm,
        "origin": prov_item.get("origin", origin),
        "triples": triples_written,
    }
def query_causal_blast_radius(
    db_path: Path,
    graph_path: Path,
    anchor: str,
    max_hops: int = 2,
    *,
    graph_data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Join provenance-filtered KG causal triples with 1-2 hop Graphify AST neighbors (EXTRACTED before INFERRED)."""
    from collections import deque
    memory_provenance = _import_sibling_runtime("memory_provenance")
    try:
        hops_raw = 2 if isinstance(max_hops, bool) else int(max_hops or 2)
    except (TypeError, ValueError):
        hops_raw = 2
    hops_cap = max(1, min(hops_raw, 2))
    canon = canonical_anchor(anchor) if "::" in anchor else str(anchor or "").strip()
    db_p = Path(db_path)
    triples: list[dict[str, Any]] = []
    if canon and db_p.is_file():
        like_pat = f"%{_escape_like(canon)}%"
        try:
            with contextlib.closing(_connect_ro(db_p)) as connection:
                sql = (
                    "SELECT subject, predicate, object, wing, room, valid_to FROM triples "
                    "WHERE (subject = ? OR object = ? OR subject LIKE ? ESCAPE '\\' OR object LIKE ? ESCAPE '\\') "
                    "AND (valid_to IS NULL OR valid_to = '')"
                    + _quarantine_sql_clause()
                    + " LIMIT 100"
                )
                rows = connection.execute(sql, (canon, canon, like_pat, like_pat)).fetchall()
                for s, p, o, w, r, v in rows:
                    p_s = str(p or "")
                    if p_s.startswith("origin:") and not memory_provenance.is_retrievable({"origin": p_s.split(":", 1)[1]}):
                        continue
                    triples.append({"subject": s, "predicate": p, "object": o, "wing": w, "room": r, "valid_to": v})
        except sqlite3.Error:
            triples = []
    neighbors: list[dict[str, Any]] = []
    raw: dict[str, Any] = {}
    if isinstance(graph_data, dict):
        raw = graph_data
    elif canon:
        gp = Path(graph_path)
        if gp.is_file() and not gp.is_symlink():
            try:
                loaded = json.loads(gp.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    raw = loaded
            except (OSError, UnicodeError, json.JSONDecodeError):
                raw = {}
    raw_links = raw.get("links") if isinstance(raw.get("links"), list) else raw.get("edges")
    links = raw_links if isinstance(raw_links, list) else []
    if canon and links:
        adj: dict[str, list[tuple[str, str]]] = {}
        for link in links:
            if not isinstance(link, dict):
                continue
            src = str(link.get("source") or link.get("from") or "").strip()
            dst = str(link.get("target") or link.get("to") or "").strip()
            conf = str(link.get("confidence") or link.get("kind") or "INFERRED").upper()
            if src and dst:
                adj.setdefault(src, []).append((dst, conf))
                adj.setdefault(dst, []).append((src, conf))
        visited: dict[str, dict[str, Any]] = {}
        frontier: deque[tuple[str, int]] = deque([(canon, 0)])
        seen = {canon}
        while frontier and len(visited) < MAX_BLAST_RADIUS_NODES:
            node, depth = frontier.popleft()
            if depth >= hops_cap:
                continue
            edge_list = sorted(
                adj.get(node, []),
                key=lambda pair: (0 if pair[1] == "EXTRACTED" else 1, pair[0]),
            )
            for nxt, conf in edge_list:
                if nxt in seen:
                    continue
                seen.add(nxt)
                visited[nxt] = {"node": nxt, "hop": depth + 1, "confidence": conf, "via": node}
                frontier.append((nxt, depth + 1))
                if len(visited) >= MAX_BLAST_RADIUS_NODES:
                    break
        neighbors = sorted(
            visited.values(),
            key=lambda item: (0 if item["confidence"] == "EXTRACTED" else 1, item["hop"], item["node"]),
        )
    return {
        "anchor": canon,
        "max_hops": hops_cap,
        "triples": triples,
        "neighbors": neighbors,
    }
def explain_with_context(project: Path, symbol: str, *, wing: str | None = None, room: str | None = None) -> dict[str, Any]:
    """One object joining a Graphify explain with MemPalace triples and wiki vault anchors."""
    anchor = canonical_anchor(symbol) if "::" in symbol else symbol
    structural = _graphify_explain(project, symbol)
    decisions = kg_query(project, anchor, filter_quarantined=True)
    tunnels: list[dict[str, Any]] = []
    database = _database(project)
    if database.is_file():
        try:
            with contextlib.closing(_connect_ro(database)) as connection:
                clauses, params = [], []
                ew, er = str(wing or "").strip(), str(room or "").strip()
                if ew:
                    clauses.append("wing = ?")
                    params.append(ew)
                if er:
                    clauses.append("(source_room = ? OR target_room = ?)")
                    params.extend([er, er])
                if not clauses:
                    triples = decisions.get("triples") or []
                    iw = sorted({str(t["wing"]) for t in triples if t.get("wing")})
                    ir = sorted({str(t["room"]) for t in triples if t.get("room")} | ({str(structural["community"])} if structural.get("community") else set()))
                    if iw:
                        clauses.append(f"(wing IN ({','.join('?' for _ in iw)}) OR wing IS NULL)")
                        params.extend(iw)
                    if ir:
                        ph = ",".join("?" for _ in ir)
                        clauses.append(f"(source_room IN ({ph}) OR target_room IN ({ph}))")
                        params.extend(ir + ir)
                if clauses:
                    sql = "SELECT source_room, target_room, label, wing FROM tunnels WHERE " + " AND ".join(clauses) + " LIMIT 50"
                    tunnels = [{"source": s, "target": t, "label": l, "wing": w} for s, t, l, w in connection.execute(sql, params).fetchall()]
        except sqlite3.Error:
            decisions = {**decisions, "degraded": True}
    degraded = bool(structural.get("degraded") or decisions.get("degraded"))
    loaded_graph = load_graph_json(project)
    causal = query_causal_blast_radius(
        database,
        Path(str(loaded_graph.get("path") or _resolve_graph_path(project))),
        anchor,
        max_hops=2,
        graph_data=loaded_graph if loaded_graph.get("exists") else {},
    )
    return {
        "structural": structural,
        "decisions": decisions,
        "tunnels": tunnels,
        "vault_notes": _vault_anchor_notes(project, symbol),
        "causal_blast_radius": causal,
        "degraded": degraded,
    }
_PPR_WEIGHTS = {"EXTRACTED_AST": 1.0, "KG_TRIPLE": 0.85, "MEMPALACE_TUNNEL": 0.85, "INFERRED": 0.25}
def ppr_propagate(edges: list[dict[str, Any]], seeds: dict[str, float], *, alpha: float = 0.55, max_iter: int = 20, tol: float = 1e-5) -> dict[str, float]:
    """Pure-stdlib sparse-dict HippoRAG 2 Personalized PageRank isolating quarantined edges."""
    adj: dict[str, list[tuple[str, float]]] = {}
    nodes: set[str] = set()
    for e in edges:
        if e.get("derived_from_quarantined") or e.get("invalid_at") or e.get("expired_at"):
            continue
        w = _PPR_WEIGHTS.get(str(e.get("edge_kind", "EXTRACTED_AST")), 0.0)
        if w <= 0.0:
            continue
        u, v = str(e["source"]), str(e["target"])
        adj.setdefault(u, []).append((v, w))
        nodes.update((u, v))
    seed_sum = sum(max(0.0, float(v)) for v in seeds.values())
    if seed_sum <= 0.0:
        return {}
    s = {str(k): max(0.0, float(v)) / seed_sum for k, v in seeds.items() if float(v) > 0.0}
    nodes.update(s)
    p = dict(s)
    out_w = {u: sum(w for _, w in nbrs) for u, nbrs in adj.items()}
    for _ in range(max_iter):
        dangling = sum(p.get(u, 0.0) for u in nodes if out_w.get(u, 0.0) <= 0.0)
        nxt = {u: (1.0 - alpha + alpha * dangling) * s.get(u, 0.0) for u in nodes}
        for u, nbrs in adj.items():
            pu = p.get(u, 0.0)
            tot = out_w[u]
            for v, w in nbrs:
                nxt[v] = nxt.get(v, 0.0) + alpha * pu * (w / tot)
        delta = sum(abs(nxt.get(u, 0.0) - p.get(u, 0.0)) for u in nodes)
        p = nxt
        if delta < tol:
            break
    return {k: v for k, v in sorted(p.items(), key=lambda kv: -kv[1]) if v > 0.0}
def chaosbrain_writeback(project: Path, retro_summary: dict[str, Any] | str) -> dict[str, Any]:
    """Delegate transactional 4-pillar retrospective write-back to ``runtime.chaosbrain_heal``."""
    from runtime import chaosbrain_heal
    return chaosbrain_heal.chaosbrain_writeback(project, retro_summary)
def _print(payload: dict[str, Any]) -> int:
    print(json.dumps(payload, sort_keys=True))
    return 0 if payload.get("ok", True) and not payload.get("degraded") else 1
def _split_project_flag(arguments: list[str]) -> tuple[list[str], Path]:
    cleaned: list[str] = []
    explicit = ""
    idx = 0
    while idx < len(arguments):
        arg = arguments[idx]
        if arg == "--project" and idx + 1 < len(arguments):
            idx += 1
            explicit = arguments[idx].strip()
        elif arg.startswith("--project="):
            explicit = arg.split("=", 1)[1].strip()
        else:
            cleaned.append(arg)
        idx += 1
    if explicit:
        import os
        project = Path(os.path.expandvars(explicit)).expanduser().resolve()
    else:
        project = Path.cwd()
    return cleaned, project
def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in {"-h", "--help"}:
        print("usage: brain map|kg-query|kg-add|tunnel|explain [--project DIR]", file=sys.stderr)
        return 0 if args else 2
    command = args[0]
    rest, project = _split_project_flag(args[1:])
    if command == "map":
        import runtime.stores as stores
        destination = stores._write_brain_map(project, stores.resolve_graph_out(project), stores.resolve_palace(project))
        return _print({"ok": True, "path": str(destination), "bytes": destination.stat().st_size})
    if command == "kg-query" and rest:
        payload = kg_query(project, rest[0], include_expired="--expired" in rest[1:])
        payload["ok"] = True
        return _print(payload)
    if command == "kg-add" and len(rest) >= 5:
        return _print(kg_record(project, subject=rest[0], predicate=rest[1], obj=rest[2], wing=rest[3], room=rest[4], supersedes=rest[5] if len(rest) > 5 else None))
    if command == "tunnel" and len(rest) >= 3:
        return _print(tunnel_link(project, source_room=rest[0], target_room=rest[1], label=rest[2], wing=rest[3] if len(rest) > 3 else None))
    if command == "explain" and rest:
        payload = explain_with_context(project, rest[0])
        payload["ok"] = not payload.get("degraded")
        return _print(payload)
    print("usage: brain map|kg-query|kg-add|tunnel|explain", file=sys.stderr)
    return 2
