#!/usr/bin/env python3
"""ChaosBrain 4-pillar self-heal, 3-arm DSL/Wiki auto-heal & retrospective write-back (#891 S3, #892 W2/W3, #897)."""

from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import json
import os
import re
import shlex
import shutil
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

CHAOSBRAIN_STAMP_FILE = "chaosbrain-health.json"
USER_HOOKS_STAMP_FILE = "user-project-hooks.json"
WRITEBACK_INDEX_FILE = "chaosbrain-writeback-index.json"
DEFAULT_STAMP_TTL_S = 3600.0
_HOOK_HOST_CONFIGS = ("claude", "gemini", "cursor")


def _is_protected_checkout(project: Path) -> bool:
    """Return True when `project` is inside a checkout guarded by CHAOS_ENGINE_PROTECTED_CHECKOUTS (#6239)."""
    items = [item for item in os.environ.get("CHAOS_ENGINE_PROTECTED_CHECKOUTS", "").split(os.pathsep) if item]
    if not items:
        return False
    try:
        resolved = project.resolve()
    except OSError:
        resolved = project
    for item in items:
        cand = Path(item)
        if project == cand:
            return True
        try:
            cand_resolved = cand.resolve()
        except OSError:
            continue
        if resolved == cand_resolved or cand_resolved in resolved.parents:
            return True
    return False


def _sibling_module(name: str) -> Any | None:
    def _usable(mod: Any) -> bool:
        if mod is None:
            return False
        if name == "common":
            return hasattr(mod, "KG_COMPANION_FILES") and hasattr(mod, "is_kg_only_palace")
        return True

    try:
        mod = __import__(f"runtime.{name}", fromlist=[name])
        if _usable(mod):
            return mod
    except ImportError:
        pkg_parent = str(Path(__file__).resolve().parents[1])
        if pkg_parent not in sys.path:
            sys.path.insert(0, pkg_parent)
            try:
                mod = __import__(f"runtime.{name}", fromlist=[name])
                if _usable(mod):
                    return mod
            except ImportError:
                pass
    path = Path(__file__).resolve().with_name(f"{name}.py")
    if not path.is_file():
        return None
    mod_name = (
        f"_ce_heal_common_{hashlib.sha256(str(path).encode('utf-8')).hexdigest()[:12]}"
        if name == "common"
        else f"_ce_heal_{name}"
    )
    spec = importlib.util.spec_from_file_location(mod_name, path)
    if spec is None or spec.loader is None:
        return None
    mod = importlib.util.module_from_spec(spec)
    _had = spec.name in sys.modules
    _prev = sys.modules.get(spec.name)
    sys.modules[spec.name] = mod
    try:
        spec.loader.exec_module(mod)
    except BaseException:
        if _had:
            sys.modules[spec.name] = _prev
        else:
            sys.modules.pop(spec.name, None)
        raise
    return mod if _usable(mod) else None


def _stamp_dir(root: Path, *, user_scope: bool = False) -> Path:
    if (root / ".chaos-engine").is_dir():
        return root / ".chaos-engine-state"
    up = _sibling_module("user_paths")
    if up is not None:
        if user_scope or up.is_user_scoped_workspace(root):
            return up.workspace_state_dir(root, user_state_root=up.state_dir())
        return up.workspace_state_dir(root)
    return root / ".chaos-engine-state"


def _stamp_fresh(stamp_path: Path, *, expected_key: str = "", ttl_s: float = DEFAULT_STAMP_TTL_S) -> dict[str, Any] | None:
    if not stamp_path.is_file() or stamp_path.is_symlink():
        return None
    try:
        doc = json.loads(stamp_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(doc, dict):
        return None
    checked_at = doc.get("checkedAt")
    if not isinstance(checked_at, (int, float)) or isinstance(checked_at, bool):
        return None
    if (time.time() - float(checked_at)) > ttl_s:
        return None
    if expected_key and doc.get("key") != expected_key:
        return None
    return doc


def _write_stamp(stamp_path: Path, payload: dict[str, Any]) -> None:
    try:
        stamp_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = stamp_path.with_name(f".{stamp_path.name}.tmp.{os.getpid()}")
        tmp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(tmp, stamp_path)
    except OSError:
        return


def _resolve_palace_dir(project: Path) -> Path:
    stores = _sibling_module("stores")
    if stores is not None and hasattr(stores, "resolve_palace"):
        try:
            return Path(stores.resolve_palace(project))
        except Exception:
            pass
    return project / ".chaos-engine-state" / "mempalace"


def _resolve_graph_dir(project: Path) -> Path:
    stores = _sibling_module("stores")
    if stores is not None and hasattr(stores, "resolve_graph_out"):
        try:
            return Path(stores.resolve_graph_out(project))
        except Exception:
            pass
    return project / "graphify-out"


def _resolve_wiki_dir(project: Path) -> Path:
    dv = _sibling_module("domain_vault")
    if dv is not None and hasattr(dv, "_kb_wiki_dir"):
        try:
            return Path(dv._kb_wiki_dir(project))
        except Exception:
            pass
    overlay_wiki = project / ".chaos-engine-user" / "wiki"
    if overlay_wiki.is_dir():
        return overlay_wiki
    committed = project / "docs" / "business-kb"
    return committed if committed.is_dir() else overlay_wiki


def _arm_states(project: Path, wiki_dir: Path) -> dict[str, Any]:
    product_ok = (wiki_dir / "product" / "l0-product-map.md").is_file() or (wiki_dir / "domain" / "glossary.md").is_file()
    business_ok = (wiki_dir / "business" / "l0-domain-landscape.md").is_file() or (wiki_dir / "domain" / "glossary.md").is_file()
    dt = _sibling_module("domain_technology")
    if dt is not None and hasattr(dt, "technology_drift_status"):
        drift = dt.technology_drift_status(project)
        tech_ok = not bool(drift["missing"])
        tech_stale = bool(drift["stale"])
        fp = str(drift.get("expected_fingerprint") or "")
    else:
        tech_ok = (wiki_dir / "technology" / "INDEX.md").is_file() and (wiki_dir / "technology" / "index.json").is_file()
        tech_stale = False
        fp = ""
    return {
        "product": product_ok,
        "business": business_ok,
        "technology": tech_ok and not tech_stale,
        "technology_stale": tech_stale,
        "manifest_fingerprint": fp,
    }


def _pillar_paths(project: Path) -> dict[str, Path]:
    wiki_dir = _resolve_wiki_dir(project)
    palace_dir = _resolve_palace_dir(project)
    graph_dir = _resolve_graph_dir(project)
    return {
        "memory": project / ".memory" / "config.json",
        "mempalace": palace_dir / "sqlite_exact.sqlite3",
        "graphify": graph_dir / "graph.json",
        "wiki_index": wiki_dir / "index.md",
        "tech_index": wiki_dir / "technology" / "INDEX.md",
        "tech_json": wiki_dir / "technology" / "index.json",
    }


def _pillar_states(project: Path) -> tuple[dict[str, bool], dict[str, Any]]:
    wiki_dir = _resolve_wiki_dir(project)
    paths = _pillar_paths(project)
    arms = _arm_states(project, wiki_dir)
    dsl_ok = (
        paths["wiki_index"].is_file()
        and bool(arms["product"])
        and bool(arms["business"])
        and bool(arms["technology"])
    )
    states = {
        "memory": paths["memory"].is_file(),
        "mempalace": paths["mempalace"].is_file() or (project / ".chaos-engine-state" / "mempalace" / "sqlite_exact.sqlite3").is_file(),
        "graphify": paths["graphify"].is_file() or (project / "graphify-out" / "graph.json").is_file(),
        "dsl": dsl_ok,
    }
    return states, arms


def _heal_memory_pillar(project: Path) -> bool:
    """Safely initialize `.memory/` v5 skeleton without overwriting existing events/objects."""
    mem_dir = project / ".memory"
    cfg = mem_dir / "config.json"
    if cfg.is_symlink():
        return False
    try:
        (mem_dir / "memory").mkdir(parents=True, exist_ok=True)
        (mem_dir / "relations").mkdir(parents=True, exist_ok=True)
        (mem_dir / "memory" / ".gitkeep").touch(exist_ok=True)
        (mem_dir / "relations" / ".gitkeep").touch(exist_ok=True)
        events = mem_dir / "events.jsonl"
        if not events.exists():
            events.write_text("", encoding="utf-8")
        schema_src = Path(__file__).resolve().parents[1] / "schemas" / "memory-v5"
        schema_dst = mem_dir / "schema"
        if schema_src.is_dir():
            schema_dst.mkdir(parents=True, exist_ok=True)
            for src in schema_src.glob("*.json"):
                dst = schema_dst / src.name
                if not dst.exists():
                    shutil.copy2(src, dst)
        if not cfg.is_file():
            payload = {
                "version": 5,
                "project": project.name or "workspace",
                "memory": {"autoIndex": True, "defaultTokenBudget": 4000},
            }
            tmp = mem_dir / f".config.json.tmp.{os.getpid()}"
            tmp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            os.replace(tmp, cfg)
        dl = _sibling_module("domain_layers")
        if dl is not None and hasattr(dl, "ensure_git_excluded"):
            dl.ensure_git_excluded(project)
        return cfg.is_file()
    except OSError:
        return False


def _heal_mempalace_pillar(project: Path) -> bool:
    """Safely initialize MemPalace `sqlite_exact.sqlite3` + `knowledge_graph.sqlite3` without external CLI."""
    palace = _resolve_palace_dir(project)
    if palace.is_symlink():
        return False
    try:
        palace.mkdir(parents=True, exist_ok=True)
        db = palace / "sqlite_exact.sqlite3"
        if not db.is_file():
            if db.exists() or db.is_symlink():
                return False
            conn = sqlite3.connect(db, timeout=5.0)
            try:
                conn.executescript(
                    """
                    PRAGMA journal_mode=WAL;
                    CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                    CREATE TABLE IF NOT EXISTS collections (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        name TEXT NOT NULL UNIQUE,
                        dimension INTEGER,
                        created_at TEXT NOT NULL
                    );
                    CREATE TABLE IF NOT EXISTS documents (
                        collection_id INTEGER NOT NULL,
                        id TEXT NOT NULL,
                        document TEXT NOT NULL,
                        metadata_json TEXT NOT NULL,
                        embedding BLOB NOT NULL,
                        dim INTEGER NOT NULL,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        PRIMARY KEY (collection_id, id),
                        FOREIGN KEY(collection_id) REFERENCES collections(id) ON DELETE CASCADE
                    );
                    CREATE INDEX IF NOT EXISTS idx_documents_collection ON documents(collection_id);
                    INSERT OR IGNORE INTO collections(name, created_at)
                    VALUES ('mempalace_drawers', CURRENT_TIMESTAMP);
                    """
                )
                conn.commit()
            finally:
                conn.close()
        bb = _sibling_module("brain_bridge")
        if bb is not None:
            kg_conn = sqlite3.connect(palace / "knowledge_graph.sqlite3", timeout=5.0)
            try:
                bb.ensure_kg_schema(kg_conn)
                kg_conn.commit()
            finally:
                kg_conn.close()
        dl = _sibling_module("domain_layers")
        if dl is not None and hasattr(dl, "ensure_git_excluded"):
            dl.ensure_git_excluded(project)
        return db.is_file()
    except (OSError, sqlite3.Error):
        return False


def _heal_graphify_pillar(project: Path) -> bool:
    """Safely initialize `graphify-out/graph.json` without requiring the external graphify CLI."""
    graph_out = _resolve_graph_dir(project)
    if graph_out.is_symlink():
        return False
    try:
        graph_out.mkdir(parents=True, exist_ok=True)
        gjson = graph_out / "graph.json"
        if gjson.is_symlink():
            return False
        if not gjson.is_file():
            stores = _sibling_module("stores")
            if stores is not None and hasattr(stores, "index_documentation") and hasattr(stores, "merge_documentation_graph"):
                indexed = stores.index_documentation(project)
                stores.merge_documentation_graph(gjson, indexed)
            else:
                tmp = graph_out / f".graph.json.tmp.{os.getpid()}"
                tmp.write_text(json.dumps({"schema_version": 1, "nodes": [], "edges": [], "hyperedges": []}, indent=2) + "\n", encoding="utf-8")
                os.replace(tmp, gjson)
        dl = _sibling_module("domain_layers")
        if dl is not None and hasattr(dl, "ensure_git_excluded"):
            dl.ensure_git_excluded(project)
        return gjson.is_file()
    except (OSError, ValueError):
        return False


def _heal_dsl_pillar(project: Path) -> bool:
    """Safely initialize or rebuild the 3-arm Product + Business + Technology DSL layer inside `project`."""
    wiki_dir = _resolve_wiki_dir(project)
    arms = _arm_states(project, wiki_dir)
    need_full = not (wiki_dir / "index.md").is_file() or not arms["product"] or not arms["business"]
    try:
        if not need_full and not arms["technology"]:
            dt = _sibling_module("domain_technology")
            if dt is not None:
                dt.build_technology_kb(project, seed_scouts=False, sync_stores=True)
                return True
        dl = _sibling_module("domain_layers")
        if dl is not None and hasattr(dl, "bootstrap_layers"):
            res = dl.bootstrap_layers(project, seed_scouts=False)
            if isinstance(res, dict) and (wiki_dir / "index.md").is_file():
                return True
        dv = _sibling_module("domain_vault")
        if dv is None:
            raise ImportError("domain_vault missing")
        result = dv.build_kb(project)
        dt = _sibling_module("domain_technology")
        if dt is not None:
            dt.build_technology_kb(project, seed_scouts=False, sync_stores=False)
        return isinstance(result, dict) and bool(result.get("ok", True))
    except Exception:
        try:
            wiki = project / ".chaos-engine-user" / "wiki"
            (wiki / "technology").mkdir(parents=True, exist_ok=True)
            (wiki / "product").mkdir(parents=True, exist_ok=True)
            (wiki / "business").mkdir(parents=True, exist_ok=True)
            index = wiki / "index.md"
            if not index.is_file():
                index.write_text("# Domain Knowledge Index\n\nInitialized by ChaosBrain self-heal.\n", encoding="utf-8")
            tidx = wiki / "technology" / "INDEX.md"
            if not tidx.is_file():
                tidx.write_text("# Technology Index\n\nInitialized by ChaosBrain self-heal.\n", encoding="utf-8")
            tjson = wiki / "technology" / "index.json"
            if not tjson.is_file():
                tjson.write_text(json.dumps({"schemaVersion": 1, "manifest_fingerprint": "", "forward": {}, "reverse": {}}) + "\n", encoding="utf-8")
            return True
        except OSError:
            return False


def _cache_still_valid(root: Path, cached: dict[str, Any]) -> bool:
    raw_paths = cached.get("pillarPaths")
    if not isinstance(raw_paths, list) or not raw_paths:
        return False
    for p in raw_paths:
        if not Path(str(p)).is_file():
            return False
    manifest_mtimes = cached.get("manifestMtimes")
    if isinstance(manifest_mtimes, list):
        for entry in manifest_mtimes:
            if not isinstance(entry, list) or len(entry) != 2:
                return False
            try:
                if Path(str(entry[0])).stat().st_mtime_ns != int(entry[1]):
                    return False
            except OSError:
                return False
        return True
    rec_fp = str(cached.get("manifestFingerprint") or "")
    dt = _sibling_module("domain_technology")
    if dt is not None and hasattr(dt, "_scan_manifest_paths") and hasattr(dt, "_manifest_fingerprint"):
        cur_fp = dt._manifest_fingerprint(root, dt._scan_manifest_paths(root))
        if cur_fp != rec_fp:
            return False
    return True


def _default_post_pillar_heal(root: Path, report: dict[str, object]) -> dict[str, object]:
    """Ensure ChaosBrain skill index (`chaos_skills` + Graphify `skill:` nodes) stays fresh."""
    mod = _sibling_module("skill_brain_index")
    if mod is None or not hasattr(mod, "ensure_skills_indexed"):
        return {"ok": False, "reason": "skill_brain_index_unavailable"}
    try:
        res = mod.ensure_skills_indexed(root)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}
    return {
        "ok": bool(res.get("ok", True)),
        "cached": bool(res.get("cached", False)),
        "skill_count": int(res.get("skill_count", 0) or 0),
        "elapsed_ms": float(res.get("elapsed_ms", 0.0) or 0.0),
    }


def probe_and_heal_pillars(
    project: Path,
    *,
    auto_heal: bool = True,
    post_pillar_heal: Callable[[Path, dict[str, object]], object] | None = None,
    stamp_ttl_s: float = DEFAULT_STAMP_TTL_S,
) -> dict[str, object]:
    """Probe Memory, MemPalace, Graphify, and 3-arm DSL/Wiki pillars, auto-healing any missing or drifted pillar."""
    root = Path(project).resolve()
    if _is_protected_checkout(root):
        states, arms = _pillar_states(root)
        status = "healthy" if all(states.values()) else ("partial" if any(states.values()) else "uninitialized")
        return {
            "status": status,
            "cached": False,
            "protected": True,
            "pillars": states,
            "arms": {k: arms[k] for k in ("product", "business", "technology", "technology_stale")},
            "healed": [],
        }
    stamp_path = _stamp_dir(root) / CHAOSBRAIN_STAMP_FILE
    cached = _stamp_fresh(stamp_path, expected_key=str(root), ttl_s=stamp_ttl_s)
    if cached is not None and _cache_still_valid(root, cached):
        cached_status = str(cached.get("status", ""))
        cached_pillars = cached.get("pillars") if isinstance(cached.get("pillars"), dict) else {}
        if cached_status == "healthy" or (not auto_heal and cached_status == "partial"):
            out: dict[str, object] = {
                "status": cached_status,
                "cached": True,
                "pillars": cached_pillars,
                "arms": cached.get("arms", {}),
                "healed": [],
            }
            if (
                auto_heal
                and post_pillar_heal is None
                and cached.get("skillIndexHandled") is not True
                and not (_stamp_dir(root) / "skill-brain-index.json").is_file()
                and (root / ".chaos-engine" / "skills").is_dir()
            ):
                out["postPillarHeal"] = _default_post_pillar_heal(root, out)
            return out

    states, arms = _pillar_states(root)
    healed: list[str] = []
    if auto_heal and root.is_dir():
        if not states["memory"] and _heal_memory_pillar(root):
            healed.append("memory")
        if not states["mempalace"] and _heal_mempalace_pillar(root):
            healed.append("mempalace")
        if not states["graphify"] and _heal_graphify_pillar(root):
            healed.append("graphify")
        if not states["dsl"] and _heal_dsl_pillar(root):
            healed.append("dsl")
        if healed:
            states, arms = _pillar_states(root)

    status = "healthy" if all(states.values()) else ("partial" if any(states.values()) else "uninitialized")
    paths = _pillar_paths(root)
    dt_mod = _sibling_module("domain_technology")
    manifest_mtimes: list[list[object]] = []
    if dt_mod is not None and hasattr(dt_mod, "_scan_manifest_paths"):
        try:
            for mp in dt_mod._scan_manifest_paths(root):
                manifest_mtimes.append([str(mp), mp.stat().st_mtime_ns])
        except OSError:
            manifest_mtimes = []
    report: dict[str, object] = {
        "schemaVersion": 1,
        "key": str(root),
        "checkedAt": time.time(),
        "status": status,
        "cached": False,
        "pillars": states,
        "arms": {k: arms[k] for k in ("product", "business", "technology", "technology_stale")},
        "healed": healed,
        "manifestFingerprint": str(arms.get("manifest_fingerprint") or ""),
        "manifestMtimes": manifest_mtimes,
        "pillarPaths": [str(p) for p in paths.values() if p.is_file()],
        "skillIndexHandled": post_pillar_heal is not None or auto_heal,
    }
    hook = post_pillar_heal if post_pillar_heal is not None else (_default_post_pillar_heal if auto_heal else None)
    if hook is not None:
        try:
            report["postPillarHeal"] = hook(root, report)
        except Exception as exc:  # noqa: BLE001 - extension callback must never wedge SessionStart
            report["postPillarHealError"] = str(exc)
    if status == "healthy" or healed:
        # Re-resolve stamp dir because healing may initialize `<root>/.chaos-engine-state/`.
        final_stamp = _stamp_dir(root) / CHAOSBRAIN_STAMP_FILE
        _write_stamp(final_stamp, report)
        if final_stamp != stamp_path:
            _write_stamp(stamp_path, report)
    return report


def _normalize_retro_summary(retro_summary: dict[str, Any] | str) -> dict[str, Any]:
    if isinstance(retro_summary, str):
        text = retro_summary.strip()
        lines = [ln.strip(" -*\t") for ln in text.splitlines() if ln.strip()]
        return {
            "episode_id": "retro-inline",
            "session_id": "",
            "title": (lines[0][:120] if lines else "Retrospective Summary"),
            "lessons": lines or [text],
            "gotchas": [],
            "technology_gotchas": [],
            "domain_rules": [],
            "changed_files": [],
            "subprojects": [],
            "dependencies": [],
        }
    doc = dict(retro_summary or {})
    lessons = [str(x).strip() for x in (doc.get("lessons") or doc.get("rules") or []) if str(x).strip()]
    for key in ("keep", "stop", "start"):
        for item in doc.get(key) or []:
            if str(item).strip():
                lessons.append(f"[{key.upper()}] {str(item).strip()}")
    gotchas = [str(x).strip() for x in (doc.get("gotchas") or doc.get("pitfalls") or []) if str(x).strip()]
    domain_rules = [str(x).strip() for x in (doc.get("domain_rules") or doc.get("invariants") or []) if str(x).strip()]
    changed_files = [str(x).strip() for x in (doc.get("changed_files") or doc.get("surfaces") or doc.get("files") or []) if str(x).strip()]
    subprojects = [str(x).strip() for x in (doc.get("subprojects") or doc.get("contexts") or []) if str(x).strip()]
    dependencies = [str(x).strip() for x in (doc.get("dependencies") or doc.get("technologies") or []) if str(x).strip()]
    tech_gotchas: list[dict[str, str]] = []
    for item in doc.get("technology_gotchas") or doc.get("tech_gotchas") or []:
        if isinstance(item, dict):
            dep = str(item.get("dependency") or (dependencies[0] if dependencies else "general")).strip()
            t = str(item.get("title") or doc.get("title") or f"{dep} gotcha").strip()
            b = str(item.get("body") or item.get("summary") or "").strip()
            if b:
                tech_gotchas.append({"dependency": dep, "title": t, "body": b})
        elif str(item).strip():
            dep = dependencies[0] if dependencies else "general"
            tech_gotchas.append({"dependency": dep, "title": f"{dep} learned gotcha", "body": str(item).strip()})
    title = str(doc.get("title") or doc.get("summary") or (lessons[0][:100] if lessons else "Retrospective Write-Back")).strip()
    if not lessons and not gotchas and not tech_gotchas and not domain_rules:
        lessons = [title]
    return {
        "episode_id": str(doc.get("episode_id") or "retro-session").strip(),
        "session_id": str(doc.get("session_id") or "").strip(),
        "title": title,
        "lessons": list(dict.fromkeys(lessons)),
        "gotchas": list(dict.fromkeys(gotchas)),
        "technology_gotchas": tech_gotchas,
        "domain_rules": list(dict.fromkeys(domain_rules)),
        "changed_files": list(dict.fromkeys(changed_files)),
        "subprojects": list(dict.fromkeys(subprojects)),
        "dependencies": list(dict.fromkeys(dependencies)),
    }


def _snapshot_files(paths: list[Path]) -> dict[Path, bytes | None]:
    snap: dict[Path, bytes | None] = {}
    for p in paths:
        if p not in snap:
            snap[p] = p.read_bytes() if p.is_file() else None
    return snap


def _restore_snapshot(snap: dict[Path, bytes | None]) -> None:
    for p, content in snap.items():
        try:
            if content is None:
                if p.is_file():
                    p.unlink()
            else:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(content)
        except OSError:
            pass


_SIG_FILLER = frozenset({
    "",
    "nothing-durable",
    "nothing actionable",
    "none",
    "n/a",
    "retro-session",
    "retrospective summary",
    "retrospective write-back",
    "session end",
    "task completed",
    "no durable lesson",
})
_SECRET_TOKEN_RE = re.compile(
    r"(?:Bearer\s+[A-Za-z0-9._\-]{12,}|(?:sk|pk|rk|ghp|gho|ghu|ghs|xoxb|xoxp|AKIA)[A-Za-z0-9_\-]{10,}"
    r"|github_pat_[A-Za-z0-9_]{20,}|AIza[A-Za-z0-9_\-]{20,}"
    r"|-----BEGIN [A-Z ]+ PRIVATE KEY-----[\s\S]*?-----END [A-Z ]+ PRIVATE KEY-----"
    r"|eyJ[A-Za-z0-9_\-]{8,}\.eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{6,})",
)
_SECRET_ASSIGN_RE = re.compile(
    r"((?:api[_-]?key|secret|password|passwd|token|auth|credential)\s*[:=]\s*['\"]?)([^'\"\s,;]{6,})",
    re.IGNORECASE,
)


def _scrub_secrets(text: str, *, project: Path | None = None) -> str:
    """Redact credential/token patterns and known env secret values before knowledge persistence."""
    cleaned = _SECRET_ASSIGN_RE.sub(r"\1[REDACTED]", _SECRET_TOKEN_RE.sub("[REDACTED]", str(text or "")))
    for k, v in os.environ.items():
        if len(v) >= 8 and re.search(r"(?:KEY|SECRET|TOKEN|PASS|AUTH|CREDENTIAL)", k, re.I) and v in cleaned:
            cleaned = cleaned.replace(v, "[REDACTED]")
    if project is not None and (sv := getattr(_sibling_module("secret_guard"), "secret_values", None)):
        with contextlib.suppress(Exception):
            for raw_val in sv(Path(project), [".env", ".env.local"]):
                if len(s := raw_val.decode("utf-8", errors="ignore")) >= 8 and s in cleaned:
                    cleaned = cleaned.replace(s, "[REDACTED]")
    return cleaned


def _scrub_norm(norm: dict[str, Any], *, project: Path | None = None) -> dict[str, Any]:
    out = dict(norm)
    out["title"] = _scrub_secrets(str(norm.get("title") or ""), project=project)
    for k in ("lessons", "gotchas", "domain_rules"):
        out[k] = [_scrub_secrets(str(x), project=project) for x in (norm.get(k) or []) if str(x).strip()]
    scrubbed_tech = []
    for tg in norm.get("technology_gotchas") or []:
        if isinstance(tg, dict):
            scrubbed_tech.append({
                "dependency": _scrub_secrets(str(tg.get("dependency") or ""), project=project),
                "title": _scrub_secrets(str(tg.get("title") or ""), project=project),
                "body": _scrub_secrets(str(tg.get("body") or ""), project=project),
            })
    out["technology_gotchas"] = scrubbed_tech
    return out


def _has_durable_signal(norm: dict[str, Any]) -> bool:
    """Reject empty, placeholder, or trivial summaries to keep ChaosBrain noise-free (#922)."""
    if norm.get("gotchas") or norm.get("domain_rules") or norm.get("technology_gotchas"):
        return True
    for lesson in norm.get("lessons") or []:
        folded = " ".join(str(lesson).split()).casefold()
        if folded in _SIG_FILLER:
            continue
        words = [w for w in re.split(r"\W+", folded) if len(w) >= 2]
        if len(folded) >= 12 and len(words) >= 3:
            return True
    return False


def _safe_repo_rel(root: Path, raw: object) -> str:
    rel = str(raw or "").strip().replace("\\", "/")
    while rel.startswith("./"):
        rel = rel[2:]
    if not rel or rel.startswith("/"):
        return ""
    p = Path(rel)
    if p.is_absolute() or ".." in p.parts:
        return ""
    try:
        resolved_root = root.resolve()
        candidate = root / rel
        if candidate.exists() or candidate.is_symlink():
            if not candidate.resolve().is_relative_to(resolved_root):
                return ""
    except OSError:
        return ""
    return rel


def _discover_changed_files(root: Path, limit: int = 50) -> list[str]:
    if not (root / ".git").exists():
        return []
    try:
        import subprocess
        proc = subprocess.run(
            ["git", "-C", str(root), "status", "--porcelain", "--untracked-files=normal"],
            capture_output=True, text=True, timeout=2.0, check=False,
        )
        if proc.returncode != 0:
            return []
        ignore_prefixes = (".chaos-engine-state/", ".memory/", ".mempalace/", "graphify-out/")
        found: list[str] = []
        for raw in proc.stdout.splitlines():
            if len(raw) < 4:
                continue
            rel = _safe_repo_rel(root, raw[3:].strip().split(" -> ")[-1].strip('"'))
            if not rel or rel.startswith(ignore_prefixes):
                continue
            found.append(rel)
            if len(found) >= limit:
                break
        return found
    except Exception:
        return []


def _load_external_brain_manifest(ext_root: Path) -> dict[str, Any]:
    m = ext_root / "manifest.json"
    if m.is_file() and not m.is_symlink():
        with contextlib.suppress(OSError, ValueError):
            if isinstance(d := json.loads(m.read_text(encoding="utf-8")), dict):
                return d
    return {}


def _is_client_or_excluded(project: Path | None, ext_root: Path) -> bool:
    if project is None:
        return False
    rp = Path(project).resolve() if Path(project).exists() else Path(project)
    if any(p.casefold().startswith("hrsd-") for p in rp.parts):
        return True
    for raw in _load_external_brain_manifest(ext_root).get("excludedPaths") or []:
        if rs := str(raw or "").strip():
            ep = Path(os.path.expandvars(rs)).expanduser()
            ex = ep.resolve() if ep.exists() else ep
            if rp == ex or ex in rp.parents:
                return True
    return False


def resolve_external_brain(project: Path | None = None) -> Path | None:
    """Resolve external brain root, enforcing `manifest.json` `excludedPaths` & `hrsd-*` firewall."""
    raw = os.environ.get("CHAOS_ENGINE_EXTERNAL_BRAIN", "").strip()
    if not raw and (up := _sibling_module("user_paths")) and hasattr(up, "config_dir"):
        cfg_p = Path(up.config_dir()) / "external-brain.json"
        if cfg_p.is_file() and not cfg_p.is_symlink():
            with contextlib.suppress(OSError, ValueError):
                if isinstance(cfg := json.loads(cfg_p.read_text(encoding="utf-8")), dict):
                    raw = str(cfg.get("path") or cfg.get("root") or cfg.get("external_brain") or "").strip()
    if not raw:
        return None
    with contextlib.suppress(OSError):
        ext = Path(os.path.expandvars(raw)).expanduser().resolve()
        if ext.is_dir() and not _is_client_or_excluded(project, ext):
            return ext
    return None


def write_external_brain_lesson(project: Path, item: dict[str, Any] | str, *, confirmed: bool = False, refresh_stores: bool = True) -> dict[str, Any]:
    """Append a confirmed, sanitized cross-repo lesson to `<external-brain>/knowledge/retrospective-lessons.md`."""
    if not confirmed:
        return {"ok": False, "skipped": True, "reason": "unconfirmed"}
    root = Path(project).resolve()
    if (ext := resolve_external_brain(root)) is None:
        return {"ok": True, "skipped": True, "reason": "unavailable-or-excluded"}
    raw_t, pol, sec = (item, "LESSON", "## Cross-Repository Lessons") if isinstance(item, str) else (
        str(item.get("sanitized_text") or item.get("text") or "").strip(),
        str(item.get("polarity") or item.get("nature") or "LESSON").strip().upper(),
        str(item.get("section_heading") or "## Cross-Repository Lessons").strip(),
    )
    rt = _sibling_module("retro_triage")
    cleaned = " ".join((rt.sanitize_finding(raw_t, target="external-brain", project=root) if hasattr(rt, "sanitize_finding") else _scrub_secrets(raw_t, project=root)).split())
    if not cleaned:
        return {"ok": True, "skipped": True, "reason": "empty-after-sanitize"}
    target = ext / "knowledge" / "retrospective-lessons.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    existing = target.read_text(encoding="utf-8", errors="ignore") if target.is_file() else "# Retrospective Engineering & Production Lessons\n\n"
    needle = re.sub(r"[^a-z0-9]+", " ", cleaned.casefold()).strip()
    if needle and any(needle in re.sub(r"[^a-z0-9]+", " ", ln.casefold()).strip() for ln in existing.splitlines()):
        return {"ok": True, "deduplicated": True, "path": str(target)}
    bullet = f"- **{pol}:** {cleaned}"
    updated = existing.rstrip() + (f"\n\n{sec}\n\n{bullet}\n" if sec not in existing else f"\n{bullet}\n")
    tmp = target.with_name(f".{target.name}.tmp.{os.getpid()}")
    tmp.write_text(updated, encoding="utf-8")
    os.replace(tmp, target)
    refreshed = False
    if refresh_stores and (rf := getattr(_sibling_module("stores"), "refresh", None)):
        with contextlib.suppress(Exception):
            rf(ext, components={"mempalace", "graphify", "memory"}, sync_origin=False)
            refreshed = True
    return {"ok": True, "deduplicated": False, "path": str(target), "stores_refreshed": refreshed}


def chaosbrain_writeback(
    project: Path,
    retro_summary: dict[str, Any] | str,
    *,
    allow_protected: bool = False,
    force_full: bool = False,
    lightweight: bool = False,
    confirmed: bool = True,
) -> dict[str, Any]:
    """Transactionally persist retrospective lessons across all 4 ChaosBrain pillars (#892 W3, #897, #922)."""
    if not confirmed:
        return {"ok": True, "skipped": True, "reason": "unconfirmed", "episode_id": "retro-session"}
    root = Path(project).resolve()
    if not allow_protected and _is_protected_checkout(root):
        return {"ok": True, "skipped": True, "reason": "protected-checkout", "episode_id": "retro-session"}
    norm = _scrub_norm(_normalize_retro_summary(retro_summary), project=root)
    if not _has_durable_signal(norm):
        return {"ok": True, "skipped": True, "reason": "insignificant-signal", "episode_id": norm["episode_id"]}
    fp = hashlib.sha256(json.dumps(norm, sort_keys=True).encode("utf-8")).hexdigest()

    state_dir = _stamp_dir(root)
    idx_path = state_dir / WRITEBACK_INDEX_FILE
    wb_index: dict[str, Any] = {}
    if idx_path.is_file():
        try:
            loaded = json.loads(idx_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                wb_index = loaded
        except (OSError, ValueError):
            wb_index = {}

    recorded = wb_index.setdefault("fingerprints", {})
    if fp in recorded and (root / ".memory" / "events.jsonl").is_file():
        return {
            "ok": True,
            "deduplicated": True,
            "fingerprint": fp,
            "episode_id": norm["episode_id"],
            "pillars": recorded[fp],
        }

    # Ensure baseline pillars exist (skipping heavy layer bootstrap under lightweight hook budgets).
    if not lightweight:
        probe_and_heal_pillars(root, auto_heal=True)
    else:
        (root / ".memory").mkdir(parents=True, exist_ok=True)
    wiki_dir = _resolve_wiki_dir(root)
    palace_dir = _resolve_palace_dir(root)
    graph_dir = _resolve_graph_dir(root)
    _common = _sibling_module("common")
    if _common is None or not hasattr(_common, "KG_COMPANION_FILES"):
        raise RuntimeError("runtime/common.py unavailable: KG_COMPANION_FILES missing")
    snap = _snapshot_files([
        root / ".memory" / "events.jsonl",
        *(palace_dir / name for name in sorted(_common.KG_COMPANION_FILES)),
        graph_dir / "graph.json",
        root / ".chaos-engine-state" / "graph-delta.json",
        root / ".chaos-engine-state" / "graph-staleness.json",
        wiki_dir / "index.md",
        idx_path,
    ])

    try:
        # 1. Memory: deduplicated event persistence in .memory/events.jsonl
        events_path = root / ".memory" / "events.jsonl"
        existing_fps: set[str] = set()
        if events_path.is_file():
            for ln in events_path.read_text(encoding="utf-8", errors="ignore").splitlines():
                if not ln.strip():
                    continue
                try:
                    ev = json.loads(ln)
                    if isinstance(ev, dict) and ev.get("fingerprint"):
                        existing_fps.add(str(ev["fingerprint"]))
                except ValueError:
                    continue
        mem_written = 0
        if fp not in existing_fps:
            ev_obj = {
                "schemaVersion": 1,
                "kind": "retrospective_writeback",
                "type": "gotcha" if (norm["gotchas"] or norm["technology_gotchas"]) else "decision",
                "fingerprint": fp,
                "episode_id": norm["episode_id"],
                "title": norm["title"],
                "lessons": norm["lessons"],
                "gotchas": norm["gotchas"],
                "domain_rules": norm["domain_rules"],
                "recorded_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
            with open(events_path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(ev_obj, sort_keys=True) + "\n")
            mem_written = 1

        # 2. MemPalace: KG triples + tunnel links + incremental doc index
        bb = _sibling_module("brain_bridge")
        kg_triples = 0
        tunnels = 0
        if bb is not None:
            ep = norm["episode_id"]
            for idx, item in enumerate([*norm["lessons"], *norm["gotchas"], *norm["domain_rules"]][:12], 1):
                res = bb.kg_record(
                    root,
                    subject=f"retro:{ep}",
                    predicate="learned_lesson",
                    obj=item[:240],
                    wing="retro_writeback",
                    room=norm["subprojects"][0] if norm["subprojects"] else "workspace",
                )
                if res.get("ok"):
                    kg_triples += 1
            for tg in norm["technology_gotchas"]:
                res = bb.kg_record(
                    root,
                    subject=f"technology:{tg['dependency']}",
                    predicate="has_gotcha",
                    obj=f"{tg['title']}: {tg['body']}"[:240],
                    wing="retro_writeback",
                    room=tg["dependency"],
                )
                if res.get("ok"):
                    kg_triples += 1
                tres = bb.tunnel_link(
                    root,
                    source_room=f"retro:{ep}",
                    target_room=f"technology:{tg['dependency']}",
                    label="retrospective_tech_gotcha",
                    wing="domain-layers",
                )
                if tres.get("ok"):
                    tunnels += 1
            for sp in norm["subprojects"]:
                tres = bb.tunnel_link(
                    root,
                    source_room=f"retro:{ep}",
                    target_room=f"product:{sp}",
                    label="retrospective_context",
                    wing="domain-layers",
                )
                if tres.get("ok"):
                    tunnels += 1

        # 4. Domain Wiki & DSL (before store bridge sync so newly filed notes fold into MemPalace & Graphify)
        dv = _sibling_module("domain_vault")
        dt = _sibling_module("domain_technology")
        dd = _sibling_module("domain_dsl")
        filed_path = ""
        tech_updates: list[dict[str, Any]] = []
        if dt is not None:
            for tg in norm["technology_gotchas"]:
                tech_updates.append(dt.record_technology_gotcha(
                    root,
                    dependency=tg["dependency"],
                    title=tg["title"],
                    body=tg["body"],
                    source_ref=norm["episode_id"],
                ))
        if dv is not None:
            body_lines = [
                f"- **Episode:** `{norm['episode_id']}`",
                *[f"- **Lesson:** {x}" for x in norm["lessons"]],
                *[f"- **Gotcha:** {x}" for x in norm["gotchas"]],
                *[f"- **Domain Rule:** {x}" for x in norm["domain_rules"]],
            ]
            fb = dv.file_back(
                root,
                title=f"Retro - {norm['title']}",
                kind="rule" if norm["domain_rules"] else "decision",
                body="\n".join(body_lines),
                sources=[f"retro:{norm['episode_id']}", *norm["changed_files"][:4]],
                tags=["retrospective", "chaosbrain-writeback", *norm["subprojects"][:3]],
                links=["index", "technology/INDEX"],
                verified_by="chaosbrain-writeback",
                sync=not lightweight,
            )
            filed_path = str(fb.get("path") or "")
        manifest_names = {"pyproject.toml", "package.json", "pom.xml", "build.gradle", "build.gradle.kts", "Cargo.toml", "go.mod"}
        touched_manifests = any(Path(f).name in manifest_names for f in norm["changed_files"])
        tech_stale = bool(not lightweight and dt is not None and dt.technology_drift_status(root).get("stale"))
        if not lightweight and dd is not None and hasattr(dd, "build_dsl") and (force_full or norm["domain_rules"] or not (wiki_dir / "dsl").is_dir()):
            dd.build_dsl(root)
        if not lightweight and dt is not None and (force_full or norm["technology_gotchas"] or touched_manifests or tech_stale):
            dt.rebuild_technology_index(root, sync=False)
        if dv is not None:
            dv.rebuild_index(root, sync=not lightweight, wiki_dir=wiki_dir)

        # 3. Graphify: refresh staleness & diff-scoped metadata for referenced modules
        stores = _sibling_module("stores")
        graph_meta: dict[str, Any] = {}
        if stores is not None and hasattr(stores, "refresh_graph_staleness_metadata"):
            graph_meta = stores.refresh_graph_staleness_metadata(root, norm["changed_files"])
        explore_mod = _sibling_module("explore")
        if not lightweight and explore_mod is not None and hasattr(explore_mod, "reindex") and (force_full or norm["domain_rules"] or norm["technology_gotchas"] or touched_manifests):
            explore_mod.reindex(root)

        pillar_receipt = {
            "memory": {"written": mem_written, "events_path": events_path.as_posix()},
            "mempalace": {"kg_triples": kg_triples, "tunnels": tunnels, "palace": palace_dir.as_posix()},
            "graphify": graph_meta,
            "wiki_dsl": {"filed_note": filed_path, "technology_updates": tech_updates, "wiki_dir": wiki_dir.as_posix()},
        }
        recorded[fp] = pillar_receipt
        wb_index["schemaVersion"] = 1
        _write_stamp(idx_path, wb_index)
        return {
            "ok": True,
            "deduplicated": False,
            "fingerprint": fp,
            "episode_id": norm["episode_id"],
            "pillars": pillar_receipt,
        }
    except Exception as exc:
        _restore_snapshot(snap)
        raise RuntimeError(f"chaosbrain_writeback rolled back: {exc}") from exc


def post_task_knowledge_refresh(
    project: Path,
    *,
    session_id: str = "",
    changed_files: list[str] | None = None,
    summary: dict[str, Any] | str | None = None,
    message: str = "",
    trigger: str = "task-completed",
    time_budget_ms: float = 250.0,
    allow_background: bool = True,
    allow_writeback: bool = False,
) -> dict[str, Any]:
    """Bounded, significance-gated post-task/retrospective ChaosBrain delta refresh (#922)."""
    started = time.monotonic()
    root = Path(project).resolve()
    if _is_protected_checkout(root):
        return {"ok": True, "skipped": True, "reason": "protected-checkout", "trigger": trigger}
    files = list(dict.fromkeys(r for r in (_safe_repo_rel(root, p) for p in (changed_files if changed_files is not None else _discover_changed_files(root))) if r))[:50]
    candidate_summary: dict[str, Any] | str | None = summary
    if candidate_summary is None and message and message.strip():
        rp = _sibling_module("retro_parser")
        parsed_lessons: list[str] = []
        if rp is not None and hasattr(rp, "parse_retrospective"):
            try:
                parsed = rp.parse_retrospective(message)
                has_structured_retro = bool(parsed.get("valid_sections")) or bool(
                    re.search(r"(?im)^\s*(?:[-*]\s*)?(?:KEEP|STOP|START|WHY)\s*:", message)
                )
                if has_structured_retro:
                    for row in parsed.get("rules") or ():
                        if isinstance(row, dict) and str(row.get("canonical_text") or "").strip():
                            parsed_lessons.append(f"[{row.get('polarity', 'KEEP')}] {row['canonical_text']}")
            except Exception:
                pass
        if parsed_lessons:
            candidate_summary = {
                "episode_id": f"{trigger}-{(session_id or 'cli')[:20]}",
                "session_id": session_id,
                "title": parsed_lessons[0][:100],
                "lessons": parsed_lessons,
                "changed_files": files,
            }
    norm_cand = _scrub_norm(_normalize_retro_summary(candidate_summary), project=root) if candidate_summary is not None else None
    has_signal = bool(norm_cand is not None and _has_durable_signal(norm_cand))
    if not files and not has_signal:
        return {"ok": True, "skipped": True, "reason": "no-delta-or-signal", "trigger": trigger}

    sig_key = hashlib.sha256(
        json.dumps({"session": session_id, "files": files, "summary": norm_cand if has_signal else None}, sort_keys=True).encode("utf-8")
    ).hexdigest()
    state_dir = _stamp_dir(root)
    stamp_path = state_dir / "post-task-refresh.json"
    if stamp_path.is_file() and not stamp_path.is_symlink():
        try:
            prev = json.loads(stamp_path.read_text(encoding="utf-8"))
            if isinstance(prev, dict) and prev.get("key") == sig_key:
                return {"ok": True, "deduplicated": True, "key": sig_key, "trigger": trigger}
        except (OSError, ValueError):
            pass

    graph_meta: dict[str, Any] = {}
    stores = _sibling_module("stores")
    if stores is not None and (files or (root / "graphify-out" / "graph.json").is_file()):
        if hasattr(stores, "refresh_graph_staleness_metadata"):
            graph_meta = dict(stores.refresh_graph_staleness_metadata(root, files))
        if allow_background and (time.monotonic() - started) * 1000.0 < time_budget_ms and hasattr(stores, "maybe_spawn_refresh"):
            try:
                stores.maybe_spawn_refresh(root)
            except Exception:
                pass

    writeback_res: dict[str, Any] = {"skipped": True, "reason": "stage-only" if not allow_writeback else "insignificant-signal"}
    hook_lightweight = trigger in {"TaskCompleted", "SessionEnd", "retrospective-paid"} or not allow_background
    if allow_writeback and has_signal and norm_cand is not None:
        if files and not norm_cand.get("changed_files"):
            norm_cand["changed_files"] = files
        try:
            writeback_res = chaosbrain_writeback(root, norm_cand, lightweight=hook_lightweight, confirmed=True)
        except Exception as exc:
            writeback_res = {"ok": False, "error": str(exc)}

    elapsed_ms = round((time.monotonic() - started) * 1000.0, 2)
    payload = {
        "schemaVersion": 1,
        "key": sig_key,
        "trigger": trigger,
        "changedCount": len(files),
        "hasSignal": has_signal,
        "updatedAt": int(time.time()),
        "elapsedMs": elapsed_ms,
    }
    try:
        _write_stamp(stamp_path, payload)
    except OSError:
        pass
    return {"ok": True, "deduplicated": False, "trigger": trigger, "changedCount": len(files), "graphDelta": graph_meta, "writeback": writeback_res, "elapsedMs": elapsed_ms}


def _resolve_launcher_and_hosts(
    payload_root: Path | None,
    hosts: tuple[str, ...] | list[str] | None,
    commit: str,
) -> tuple[Path | None, tuple[str, ...], str]:
    up = _sibling_module("user_paths")
    ul = _sibling_module("user_layer")
    data_root = up.data_dir() if up is not None else None
    receipt: dict[str, Any] = {}
    if data_root is not None:
        rcp = data_root / "user-receipt.json"
        if rcp.is_file() and not rcp.is_symlink():
            try:
                loaded = json.loads(rcp.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    receipt = loaded
            except (OSError, ValueError):
                receipt = {}
    eff_commit = commit or str(receipt.get("commit", "")).strip()
    cands: list[Path] = []
    if payload_root is not None:
        cands.append(Path(payload_root) / "hooks" / "launch.py")
    if env_pay := os.environ.get("CHAOS_ENGINE_USER_PAYLOAD", "").strip():
        cands.append(Path(env_pay) / "hooks" / "launch.py")
    if data_root is not None:
        cands.append(data_root / "current" / "launch.py")
        if eff_commit:
            cands.append(data_root / "payload" / eff_commit / "hooks" / "launch.py")
    launcher = next((p for p in cands if p.is_file() and not p.is_symlink()), None)

    resolved_hosts: tuple[str, ...]
    if hosts is not None:
        resolved_hosts = tuple(hosts)
    elif isinstance(receipt.get("hosts"), list) and receipt["hosts"]:
        resolved_hosts = tuple(
            h for h in (str(x).strip().casefold() for x in receipt["hosts"]) if h in _HOOK_HOST_CONFIGS
        )
    else:
        resolved_hosts = _HOOK_HOST_CONFIGS

    managed_py = ""
    if ul is not None and data_root is not None:
        try:
            managed_py = str(ul.resolve_managed_python(data_root, is_windows=(os.name == "nt"), fallback="") or "").strip()
        except Exception:  # noqa: BLE001
            managed_py = ""
    if managed_py and managed_py != "py" and (sys.version_info >= (3, 14) or os.path.realpath(managed_py) != os.path.realpath(sys.executable)):
        py_cli = f'"{managed_py}"' if os.name == "nt" and " " in managed_py else (managed_py if os.name == "nt" else shlex.quote(managed_py))
    else:
        py_cli = "py -3" if os.name == "nt" else "python3"
    return launcher, resolved_hosts, py_cli


def ensure_user_scope_project_hooks(
    project: Path,
    *,
    payload_root: Path | None = None,
    hosts: tuple[str, ...] | list[str] | None = None,
    commit: str = "",
) -> dict[str, object]:
    """Idempotently ensure non-destructive per-project hook pointers on first prompt under `--scope user` (#891 S3)."""
    root = Path(project).resolve()
    if _is_protected_checkout(root):
        return {"status": "skipped-protected", "created": [], "preserved": []}
    if not (root / ".git").exists():
        return {"status": "skipped-non-project", "created": [], "preserved": []}

    launcher, resolved_hosts, py_cli = _resolve_launcher_and_hosts(payload_root, hosts, commit)
    if launcher is None:
        return {"status": "skipped", "reason": "no-user-launcher", "created": [], "preserved": []}

    stamp_path = _stamp_dir(root, user_scope=True) / USER_HOOKS_STAMP_FILE
    key = f"{root}:{commit or 'active'}"
    if (cached := _stamp_fresh(stamp_path, expected_key=key, ttl_s=86400.0)) is not None:
        return {"status": "cached", "created": [], "preserved": list(cached.get("preserved", []))}

    created: list[str] = []
    preserved: list[str] = []
    cmd_target = str(launcher)
    host_specs: dict[str, tuple[Path, dict[str, Any]]] = {
        "claude": (
            root / ".claude" / "settings.json",
            {"hooks": {"SessionStart": [{"matcher": "", "hooks": [{"type": "command", "command": f'{py_cli} "{cmd_target}" claude SessionStart --layer user'}]}]}},
        ),
        "gemini": (
            root / ".gemini" / "settings.json",
            {"hooks": {"SessionStart": [{"matcher": "", "hooks": [{"type": "command", "command": f'{py_cli} "{cmd_target}" gemini SessionStart --layer user'}]}]}},
        ),
        "cursor": (
            root / ".cursor" / "hooks.json",
            {"version": 1, "hooks": {"sessionStart": [{"command": f'{py_cli} "{cmd_target}" cursor SessionStart --layer user'}]}},
        ),
    }

    for host in resolved_hosts:
        spec = host_specs.get(str(host).strip().casefold())
        if spec is None:
            continue
        cfg_path, template = spec
        if cfg_path.is_symlink():
            preserved.append(str(cfg_path))
            continue
        if cfg_path.is_file():
            try:
                existing = json.loads(cfg_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                preserved.append(str(cfg_path))
                continue
            if not isinstance(existing, dict):
                preserved.append(str(cfg_path))
                continue
            hooks_section = existing.get("hooks")
            if isinstance(hooks_section, dict) and hooks_section:
                preserved.append(str(cfg_path))
                continue
            merged = dict(existing)
            merged["hooks"] = template["hooks"]
            if "version" in template and "version" not in merged:
                merged["version"] = template["version"]
            try:
                cfg_path.write_text(json.dumps(merged, indent=2, sort_keys=True) + "\n", encoding="utf-8")
                created.append(str(cfg_path))
            except OSError:
                preserved.append(str(cfg_path))
        else:
            try:
                cfg_path.parent.mkdir(parents=True, exist_ok=True)
                cfg_path.write_text(json.dumps(template, indent=2, sort_keys=True) + "\n", encoding="utf-8")
                created.append(str(cfg_path))
            except OSError:
                preserved.append(str(cfg_path))

    result = {
        "schemaVersion": 1,
        "key": key,
        "checkedAt": time.time(),
        "status": "initialized",
        "created": created,
        "preserved": preserved,
    }
    _write_stamp(stamp_path, result)
    return result
