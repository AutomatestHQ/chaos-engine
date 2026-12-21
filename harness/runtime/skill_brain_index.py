#!/usr/bin/env python3
"""ChaosBrain ChaosSkills indexer & sub-50ms router (MemPalace `chaos_skills` + Graphify `skill:` nodes)."""
from __future__ import annotations
import argparse
import contextlib
import hashlib
import json
import os
import re
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any
CACHE_FILE = "skill-brain-index.json"
WING = "chaos_skills"
_SKILL_EDGE_RELS = frozenset({"has_reference", "routes_to", "supersedes", "overridden_by"})
_SUPERSEDED_MAP: dict[str, tuple[str, ...]] = {
    "local-agency": ("opencode-delegate",),
    "test-engineering": (
        "unit-and-component-testing",
        "api-integration-testing",
        "web-e2e-automation",
        "mobile-testing",
        "database-testing",
        "non-functional-testing",
        "e2e-scenario-orchestration",
    ),
    "work-item": ("requirements-intake",),
    "explore": ("codebase-onboarding",),
}
_STOP_WORDS = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "how",
    "in", "into", "is", "it", "of", "on", "or", "the", "to", "use", "when", "with",
})
_TOOL_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("tool.py", re.compile(r"\btool\.py\s+([a-z0-9-]+(?:\s+[a-z0-9-]+)?)", re.I)),
    ("pytest", re.compile(r"\bpytest\b", re.I)),
    ("playwright", re.compile(r"\bplaywright\b", re.I)),
    ("gh", re.compile(r"\bgh\s+(?:pr|issue|run|api)\b", re.I)),
    ("git", re.compile(r"\bgit\s+(?:status|diff|log|worktree|rebase|merge|push)\b", re.I)),
    ("uv", re.compile(r"\buv\s+run\b", re.I)),
    ("docker", re.compile(r"\bdocker\b", re.I)),
    ("mempalace", re.compile(r"\bmempalace\b", re.I)),
    ("graphify", re.compile(r"\bgraphify\b", re.I)),
)
def _sibling(name: str) -> Any | None:
    try:
        return __import__(f"runtime.{name}", fromlist=[name])
    except ImportError:
        rt_parent = str(Path(__file__).resolve().parents[1])
        if rt_parent not in sys.path:
            sys.path.insert(0, rt_parent)
        try:
            return __import__(f"runtime.{name}", fromlist=[name])
        except ImportError:
            return None
def _resolve_project(project: Path | None = None) -> Path:
    here = Path(project).resolve() if project is not None else Path.cwd().resolve()
    for cand in (here, *here.parents):
        if (cand / ".chaos-engine").is_dir() or (cand / ".git").exists() or (cand / "harness" / "tool.py").is_file():
            return cand
    return here
def _state_dir(project: Path) -> Path:
    if (project / ".chaos-engine").is_dir():
        return project / ".chaos-engine-state"
    up = _sibling("user_paths")
    if up is not None and hasattr(up, "workspace_state_dir"):
        try:
            return Path(up.workspace_state_dir(project))
        except Exception:  # noqa: BLE001
            pass
    return project / ".chaos-engine-state"
def _harness_roots(project: Path) -> tuple[Path, Path | None]:
    """Return (core_root, source_repo_root_or_none)."""
    installed = project / ".chaos-engine"
    if (installed / "skills").is_dir():
        return installed, (project if (project / "harness" / "skills").is_dir() else None)
    if (project / "harness" / "skills").is_dir():
        return project / "harness", project
    if (project / "skills").is_dir():
        return project, None
    here_root = Path(__file__).resolve().parents[1]
    repo_root = here_root.parent if (here_root.parent / "addons").is_dir() else None
    return here_root, repo_root
def _core_commit(project: Path, core_root: Path) -> str:
    manifest = core_root / "manifest.json"
    if manifest.is_file() and not manifest.is_symlink():
        try:
            doc = json.loads(manifest.read_text(encoding="utf-8"))
            commit = str((doc.get("source") or {}).get("commit") or "").strip()
            if commit:
                return commit
        except (OSError, ValueError, AttributeError):
            pass
    git_head = project / ".git" / "HEAD"
    if git_head.is_file():
        try:
            head_txt = git_head.read_text(encoding="utf-8").strip()
            if head_txt.startswith("ref: "):
                ref_path = project / ".git" / head_txt[5:].strip()
                if ref_path.is_file():
                    return ref_path.read_text(encoding="utf-8").strip()[:40]
            elif head_txt:
                return head_txt[:40]
        except OSError:
            pass
    return "source-tree"
def _parse_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    if not text.startswith("---"):
        return {}, text
    lines = text.splitlines()
    end_idx = None
    for idx in range(1, min(len(lines), 80)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break
    if end_idx is None:
        return {}, text
    fm_text = "\n".join(lines[1:end_idx])
    body = "\n".join(lines[end_idx + 1 :])
    try:
        import yaml  # type: ignore[import-untyped]
        parsed = yaml.safe_load(fm_text)
        if isinstance(parsed, dict):
            return parsed, body
    except Exception:  # noqa: BLE001
        pass
    meta: dict[str, Any] = {}
    for ln in lines[1:end_idx]:
        if ":" in ln and not ln.startswith(" "):
            k, v = ln.split(":", 1)
            meta[k.strip()] = v.strip().strip("\"'")
    return meta, body
def _load_family_map(core_root: Path) -> dict[str, str]:
    idx = core_root / "manifests" / "harness-index.json"
    if not idx.is_file():
        return {}
    try:
        doc = json.loads(idx.read_text(encoding="utf-8"))
        return {
            str(e["name"]).strip().casefold(): str(e.get("family") or "core").strip()
            for e in (doc.get("entries") or [])
            if isinstance(e, dict) and e.get("name")
        }
    except (OSError, ValueError):
        return {}
def _active_addon_dirs(project: Path, core_root: Path, source_root: Path | None) -> list[tuple[str, Path]]:
    ac = _sibling("addon_catalog")
    bases: list[Path] = []
    for cand in (core_root / "addons", project / "addons", (source_root / "addons") if source_root else None):
        if cand is not None and cand.is_dir() and cand not in bases:
            bases.append(cand)
    if not bases:
        return []
    # Prefer installed addons under core_root/addons when present; otherwise use discovered source addons.
    primary_base = bases[0]
    found: dict[str, Path] = {}
    if ac is not None and hasattr(ac, "discover"):
        probe_source = core_root if (core_root / "addons").is_dir() else (source_root or project)
        try:
            discovered = ac.discover(probe_source)
            for name, entry in discovered.items():
                r = Path(str(entry["root"]))
                if r.is_dir():
                    found[str(name)] = r
        except Exception:  # noqa: BLE001
            found = {}
    if not found and primary_base.is_dir():
        for child in sorted(primary_base.iterdir()):
            if child.is_dir() and not child.is_symlink() and ((child / "addon.json").is_file() or (child / "SKILL.md").is_file()):
                found[child.name] = child
    # Respect explicit active filter if installed receipts, chaos-engine.json, or CHAOS_ENGINE_ADDONS exist.
    env_addons = {x.strip() for x in os.environ.get("CHAOS_ENGINE_ADDONS", "").split(",") if x.strip()}
    if env_addons:
        return [(n, found[n]) for n in sorted(found) if n in env_addons]
    cfg_path = project / "chaos-engine.json"
    if cfg_path.is_file() and not cfg_path.is_symlink():
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            if isinstance(cfg, dict) and isinstance(cfg.get("addons"), list):
                allowed = {str(x).strip() for x in cfg["addons"] if str(x).strip()}
                if allowed:
                    return [(n, found[n]) for n in sorted(found) if n in allowed]
        except (OSError, ValueError):
            pass
    return [(n, found[n]) for n in sorted(found)]
def _extract_tools(text: str) -> list[str]:
    tools: list[str] = []
    for label, pat in _TOOL_PATTERNS:
        for match in pat.finditer(text):
            tok = f"tool.py {match.group(1).strip()}" if label == "tool.py" else label
            if tok not in tools:
                tools.append(tok)
            if len(tools) >= 8:
                return tools
    return tools
def _extract_intents(slug: str, desc: str, body: str, meta: dict[str, Any]) -> list[str]:
    intents: list[str] = []
    if desc:
        intents.append(desc[:180])
    raw_triggers = meta.get("triggers")
    if isinstance(raw_triggers, list):
        intents.extend(str(t).strip()[:120] for t in raw_triggers if str(t).strip())
    for line in body.splitlines():
        if line.startswith("## "):
            h = line[3:].strip()
            if h and h not in intents:
                intents.append(h[:120])
        if len(intents) >= 6:
            break
    if not intents:
        intents.append(slug.replace("-", " "))
    return intents[:6]
def _collect_skill_entries(project: Path) -> tuple[str, dict[str, str], list[dict[str, Any]], str]:
    """Scan core, vendor, and active addon skills; return (core_commit, addon_digests, entries, stat_sig)."""
    core_root, source_root = _harness_roots(project)
    commit = _core_commit(project, core_root)
    families = _load_family_map(core_root)
    ac = _sibling("addon_catalog")
    addon_dirs = _active_addon_dirs(project, core_root, source_root)
    addon_digests: dict[str, str] = {}
    for name, aroot in addon_dirs:
        if ac is not None and hasattr(ac, "_addon_root_digest"):
            try:
                addon_digests[name] = str(ac._addon_root_digest(aroot))
            except Exception:  # noqa: BLE001
                addon_digests[name] = ""
        else:
            addon_digests[name] = ""
    candidates: list[tuple[Path, str, str]] = []  # (skill_md_path, cluster, source_kind)
    if (core_root / "skills").is_dir():
        for sm in sorted((core_root / "skills").glob("*/SKILL.md")):
            candidates.append((sm, families.get(sm.parent.name.casefold(), "core"), "core"))
    if (core_root / "vendor").is_dir():
        for sm in sorted((core_root / "vendor").glob("*/skills/*/SKILL.md")):
            candidates.append((sm, "companion", "vendor"))
    for addon_name, aroot in addon_dirs:
        top_sm = aroot / "SKILL.md"
        if top_sm.is_file():
            candidates.append((top_sm, f"addon:{addon_name}", "addon"))
        if (aroot / "skills").is_dir():
            for sub_sm in sorted((aroot / "skills").glob("*/SKILL.md")):
                candidates.append((sub_sm, f"addon:{addon_name}", "addon"))
    uo = _sibling("user_overlay")
    if uo is not None:
        overlay_roots: list[tuple[Path, str]] = []
        with contextlib.suppress(Exception):
            overlay_roots.append((uo.project_overlay(project) / "skills", "user-overlay"))
        with contextlib.suppress(Exception):
            overlay_roots.append((uo.user_scope_overlay() / "skills", "user-scope-overlay"))
        seen_skill_dirs: set[str] = set()
        for sroot, cluster_name in overlay_roots:
            if not sroot.is_dir() or sroot.is_symlink():
                continue
            try:
                key = os.path.normcase(str(sroot.resolve()))
            except OSError:
                key = os.path.normcase(str(sroot))
            if key in seen_skill_dirs:
                continue
            seen_skill_dirs.add(key)
            for osm in sorted(sroot.glob("*/SKILL.md")):
                if "_drafts" in osm.parts:
                    continue
                candidates.append((osm, cluster_name, "user-overlay"))
    entries: list[dict[str, Any]] = []
    seen_slugs: set[str] = set()
    stat_parts: list[str] = [commit, json.dumps(addon_digests, sort_keys=True)]
    for sm, cluster, source_kind in candidates:
        if sm.is_symlink() or sm.parent.is_symlink() or not sm.is_file():
            continue
        raw = sm.read_bytes()
        sha = hashlib.sha256(raw).hexdigest()
        if source_kind == "user-overlay":
            stat_parts.append(f"{sm.as_posix()}:{sha}")
        text = raw.decode("utf-8", errors="replace")
        meta, body = _parse_frontmatter(text)
        slug = str(meta.get("name") or sm.parent.name).strip().casefold()
        if not slug or slug in seen_slugs:
            continue
        seen_slugs.add(slug)
        desc = " ".join(str(meta.get("description") or "").split())
        try:
            rel_skill = sm.resolve().relative_to(project.resolve()).as_posix()
        except ValueError:
            rel_skill = sm.as_posix()
        refs: list[dict[str, Any]] = []
        refs_dir = sm.parent / "references"
        if refs_dir.is_dir():
            for rmd in sorted(refs_dir.rglob("*.md")):
                if rmd.is_symlink() or not rmd.is_file():
                    continue
                try:
                    rel_ref = rmd.resolve().relative_to(project.resolve()).as_posix()
                except ValueError:
                    rel_ref = rmd.as_posix()
                rtxt = rmd.read_text(encoding="utf-8", errors="replace")
                title = ""
                for ln in rtxt.splitlines()[:12]:
                    if ln.startswith("# "):
                        title = ln[2:].strip()
                        break
                refs.append({
                    "name": rmd.relative_to(refs_dir).as_posix(),
                    "path": rel_ref,
                    "title": title or rmd.stem.replace("-", " "),
                })
                st = rmd.stat()
                stat_parts.append(f"{rel_ref}:{st.st_size}:{st.st_mtime_ns}")
        st_sm = sm.stat()
        stat_parts.append(f"{rel_skill}:{st_sm.st_size}:{st_sm.st_mtime_ns}")
        entries.append({
            "slug": slug,
            "cluster": cluster,
            "source_kind": source_kind,
            "skill_path": rel_skill,
            "description": desc,
            "sha256": sha,
            "intents": _extract_intents(slug, desc, body, meta),
            "tools": _extract_tools(text),
            "references": refs,
            "supersedes": list(_SUPERSEDED_MAP.get(slug, ())),
        })
    # Include DSL overrides in stat signature
    so = _sibling("skill_overrides")
    if so is not None:
        odir = so.overrides_dir(project)
        if odir.is_dir():
            for yp in sorted(odir.glob("*.yaml")):
                if yp.is_file() and not yp.is_symlink():
                    st = yp.stat()
                    stat_parts.append(f"override:{yp.name}:{st.st_size}:{st.st_mtime_ns}")
    sf = _sibling("skill_federation")
    shared_manifest = project / "harness" / "manifests" / "shared-skills.json"
    if (project / "skills").is_dir():
        for fp in sorted((project / "skills").glob("*/SKILL.md")):
            if fp.is_file() and not fp.is_symlink():
                st = fp.stat()
                stat_parts.append(f"fed:{fp.parent.name}:{st.st_size}:{st.st_mtime_ns}")
    if shared_manifest.is_file() and not shared_manifest.is_symlink():
        st = shared_manifest.stat()
        stat_parts.append(f"fed_manifest:{st.st_size}:{st.st_mtime_ns}")
    blob = "\n".join(stat_parts).encode("utf-8")
    cache_key = sf.cache_key(commit, blob) if (sf is not None and hasattr(sf, "cache_key")) else hashlib.sha256(blob).hexdigest()
    if sf is not None and hasattr(sf, "discover"):
        fed_slugs = sf.discover(project / "skills", shared_manifest if (shared_manifest.is_file() and not shared_manifest.is_symlink()) else None)
        known = {e["slug"] for e in entries}
        skills_base = (project / "skills").resolve()
        for slug in fed_slugs:
            if slug in known:
                continue
            cand = project / "skills" / slug / "SKILL.md"
            if cand.is_file() and not cand.is_symlink() and cand.resolve().is_relative_to(skills_base):
                raw_b = cand.read_bytes()
                fmeta, _ = _parse_frontmatter(raw_b.decode("utf-8", errors="ignore"))
                fdesc = " ".join(str(fmeta.get("description") or "").split())
                fsha = hashlib.sha256(raw_b).hexdigest()
                fpath = f"skills/{slug}/SKILL.md"
            else:
                fdesc, fsha, fpath = "", "", ""
            entries.append({
                "slug": slug, "cluster": "federated", "source_kind": "federated",
                "skill_path": fpath, "description": fdesc, "sha256": fsha,
                "intents": [slug], "tools": [], "references": [],
                "federation_edges": sf.skill_graph_edges(project.name, slug), "supersedes": [],
            })
    return commit, addon_digests, entries, cache_key
def _fast_stat_signature(project: Path) -> str:
    """Sub-millisecond stat signature for warm cache validation."""
    core_root, source_root = _harness_roots(project)
    commit = _core_commit(project, core_root)
    parts: list[str] = [commit]
    scan_roots = [core_root / "skills", core_root / "vendor", core_root / "addons", project / "addons", project / "skills"]
    if source_root is not None:
        scan_roots.append(source_root / "addons")
    seen_dirs: set[Path] = set()
    for base in scan_roots:
        if not base.is_dir():
            continue
        rb = base.resolve()
        if rb in seen_dirs:
            continue
        seen_dirs.add(rb)
        for p in sorted(rb.glob("*/SKILL.md")) + sorted(rb.glob("*/skills/*/SKILL.md")):
            try:
                st = p.stat()
                parts.append(f"{p.as_posix()}:{st.st_size}:{st.st_mtime_ns}")
            except OSError:
                continue
    shared_manifest = project / "harness" / "manifests" / "shared-skills.json"
    if shared_manifest.is_file() and not shared_manifest.is_symlink():
        try:
            st = shared_manifest.stat()
            parts.append(f"fed_manifest:{st.st_size}:{st.st_mtime_ns}")
        except OSError:
            pass
    so = _sibling("skill_overrides")
    if so is not None:
        odir = so.overrides_dir(project)
        if odir.is_dir():
            for yp in sorted(odir.glob("*.yaml")):
                try:
                    st = yp.stat()
                    parts.append(f"{yp.name}:{st.st_size}:{st.st_mtime_ns}")
                except OSError:
                    continue
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()
def _sync_mempalace_skills(
    project: Path,
    entries: list[dict[str, Any]],
    overrides: dict[str, dict[str, Any]],
) -> tuple[int, int]:
    stores = _sibling("stores")
    bb = _sibling("brain_bridge")
    palace = Path(stores.resolve_palace(project)) if (stores is not None and hasattr(stores, "resolve_palace")) else (project / ".chaos-engine-state" / "mempalace")
    palace.mkdir(parents=True, exist_ok=True)
    db_path = palace / "knowledge_graph.sqlite3"
    conn = sqlite3.connect(db_path, timeout=5.0)
    triples: list[tuple[str, str, str, str, str]] = []
    tunnels: list[tuple[str, str, str, str]] = []
    clusters: set[str] = set()
    try:
        if bb is not None and hasattr(bb, "ensure_kg_schema"):
            bb.ensure_kg_schema(conn)
        else:
            conn.execute("CREATE TABLE IF NOT EXISTS triples (subject TEXT NOT NULL, predicate TEXT NOT NULL, object TEXT NOT NULL, wing TEXT, room TEXT, valid_to TEXT)")
            conn.execute("CREATE TABLE IF NOT EXISTS tunnels (source_room TEXT NOT NULL, target_room TEXT NOT NULL, label TEXT NOT NULL, wing TEXT)")
        for e in entries:
            slug = e["slug"]
            room = e["cluster"]
            clusters.add(room)
            subj = f"skill:{slug}"
            for intent in e["intents"]:
                triples.append((subj, "triggers_on", intent, WING, room))
            for tool in e["tools"]:
                triples.append((subj, "requires_tool", tool, WING, room))
            for ref in e["references"]:
                triples.append((subj, "has_ref", ref["path"], WING, room))
            if slug in overrides:
                triples.append((subj, "overridden_by", f"dsl:skill-overrides/{slug}.yaml", WING, room))
        # Link chaos_skills rooms to DSL bounded contexts if present
        dsl_contexts: list[str] = []
        so = _sibling("skill_overrides")
        if so is not None:
            spec_p = so._overlay_root(project) / "wiki" / "dsl" / "spec.json"
            if spec_p.is_file():
                try:
                    spec_doc = json.loads(spec_p.read_text(encoding="utf-8"))
                    dsl_contexts = [str(c.get("id")) for c in (spec_doc.get("bounded_contexts") or []) if isinstance(c, dict) and c.get("id")]
                except (OSError, ValueError):
                    dsl_contexts = []
        if not dsl_contexts:
            dsl_contexts = ["workspace"]
        for room in sorted(clusters):
            for ctx in dsl_contexts[:4]:
                tunnels.append((f"{WING}:{room}", f"kb_dsl:{ctx}", "skill_domain_bridge", WING))
        conn.execute("DELETE FROM triples WHERE wing = ?", (WING,))
        conn.execute("DELETE FROM tunnels WHERE wing = ?", (WING,))
        if triples:
            conn.executemany(
                "INSERT INTO triples (subject, predicate, object, wing, room, valid_to) VALUES (?, ?, ?, ?, ?, NULL)",
                list(dict.fromkeys(triples)),
            )
        if tunnels:
            conn.executemany(
                "INSERT INTO tunnels (source_room, target_room, label, wing) VALUES (?, ?, ?, ?)",
                list(dict.fromkeys(tunnels)),
            )
        conn.commit()
    finally:
        conn.close()
    return len(set(triples)), len(set(tunnels))
def _sync_graphify_skills(
    project: Path,
    entries: list[dict[str, Any]],
    overrides: dict[str, dict[str, Any]],
) -> tuple[int, int]:
    stores = _sibling("stores")
    gout = Path(stores.resolve_graph_out(project)) if (stores is not None and hasattr(stores, "resolve_graph_out")) else (project / "graphify-out")
    gout.mkdir(parents=True, exist_ok=True)
    gjson = gout / "graph.json"
    doc: dict[str, Any] = {"schema_version": 1, "nodes": [], "edges": [], "hyperedges": []}
    if gjson.is_file() and not gjson.is_symlink():
        try:
            loaded = json.loads(gjson.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                doc = loaded
        except (OSError, ValueError):
            pass
    existing_nodes = [
        n for n in (doc.get("nodes") or [])
        if isinstance(n, dict) and not str(n.get("id") or "").startswith(("skill:", "skill-ref:"))
    ]
    ekey = "links" if "edges" not in doc and "links" in doc else "edges"
    existing_edges = [
        e for e in (doc.get(ekey) or [])
        if isinstance(e, dict)
        and str(e.get("relation") or e.get("kind") or "") not in _SKILL_EDGE_RELS
        and not str(e.get("source") or "").startswith("skill:")
    ]
    new_nodes: list[dict[str, Any]] = []
    new_edges: list[dict[str, Any]] = []
    for e in entries:
        slug = e["slug"]
        sid = f"skill:{slug}"
        new_nodes.append({
            "id": sid,
            "label": slug,
            "kind": "skill",
            "source_file": e["skill_path"],
            "community": f"{WING}:{e['cluster']}",
        })
        if slug != "chaos-engine":
            new_edges.append({
                "source": "skill:chaos-engine",
                "target": sid,
                "relation": "routes_to",
                "kind": "routes_to",
                "confidence": "EXTRACTED",
            })
        for sup in e.get("supersedes") or ():
            new_edges.append({
                "source": sid,
                "target": f"skill:{sup}",
                "relation": "supersedes",
                "kind": "supersedes",
                "confidence": "EXTRACTED",
            })
        for ref in e["references"]:
            rid = f"skill-ref:{slug}/{ref['name']}"
            new_nodes.append({
                "id": rid,
                "label": ref["name"],
                "kind": "skill-ref",
                "source_file": ref["path"],
                "community": f"{WING}:{e['cluster']}",
            })
            new_edges.append({
                "source": sid,
                "target": rid,
                "relation": "has_reference",
                "kind": "has_reference",
                "confidence": "EXTRACTED",
            })
        if slug in overrides:
            new_edges.append({
                "source": sid,
                "target": f"dsl:skill-overrides/{slug}.yaml",
                "relation": "overridden_by",
                "kind": "overridden_by",
                "confidence": "EXTRACTED",
            })
    doc["nodes"] = existing_nodes + new_nodes
    doc[ekey] = existing_edges + new_edges
    tmp = gjson.with_name(f".{gjson.name}.tmp.{os.getpid()}")
    tmp.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, gjson)
    return len(new_nodes), len(new_edges)
def ensure_skills_indexed(project: Path | None = None, *, force: bool = False) -> dict[str, Any]:
    """Ensure all core + active addon skills are indexed into MemPalace & Graphify (<50ms on warm cache)."""
    t0 = time.perf_counter()
    root = _resolve_project(project)
    cache_path = _state_dir(root) / CACHE_FILE
    stat_sig = _fast_stat_signature(root)
    if not force and cache_path.is_file() and not cache_path.is_symlink():
        try:
            cached_doc = json.loads(cache_path.read_text(encoding="utf-8"))
            if isinstance(cached_doc, dict) and cached_doc.get("stat_signature") == stat_sig and isinstance(cached_doc.get("entries"), list):
                elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                return {
                    "ok": True,
                    "cached": True,
                    "elapsed_ms": elapsed_ms,
                    "cache_key": cached_doc.get("cache_key", ""),
                    "core_commit": cached_doc.get("core_commit", ""),
                    "addon_digests": cached_doc.get("addon_digests", {}),
                    "skill_count": len(cached_doc["entries"]),
                    "entries": cached_doc["entries"],
                }
        except (OSError, ValueError):
            pass
    commit, addon_digests, entries, cache_key = _collect_skill_entries(root)
    so = _sibling("skill_overrides")
    overrides = so.list_skill_overrides(root) if so is not None else {}
    kg_triples, tunnels = _sync_mempalace_skills(root, entries, overrides)
    graph_nodes, graph_edges = _sync_graphify_skills(root, entries, overrides)
    payload = {
        "schemaVersion": 1,
        "core_commit": commit,
        "addon_digests": addon_digests,
        "cache_key": cache_key,
        "stat_signature": stat_sig,
        "skill_count": len(entries),
        "kg_triples": kg_triples,
        "tunnels": tunnels,
        "graph_nodes": graph_nodes,
        "graph_edges": graph_edges,
        "entries": entries,
    }
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = cache_path.with_name(f".{cache_path.name}.tmp.{os.getpid()}")
    tmp.write_text(json.dumps(payload, separators=(",", ":")) + "\n", encoding="utf-8")
    os.replace(tmp, cache_path)
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return {
        **payload,
        "ok": True,
        "cached": False,
        "elapsed_ms": elapsed_ms,
    }
def _tokens(text: str) -> list[str]:
    raw = re.findall(r"[a-z0-9]+", str(text or "").casefold())
    return [t for t in raw if len(t) >= 2 and t not in _STOP_WORDS]
def query_skills(
    project: Path | None,
    intent: str,
    *,
    top_k: int = 3,
    force_rebuild: bool = False,
) -> dict[str, Any]:
    """Sub-50ms ChaosBrain skill router returning top SKILL.md + references + DSL overrides."""
    t0 = time.perf_counter()
    root = _resolve_project(project)
    idx = ensure_skills_indexed(root, force=force_rebuild)
    entries: list[dict[str, Any]] = list(idx.get("entries") or [])
    q_raw = str(intent or "").strip()
    q_fold = q_raw.casefold()
    q_toks = _tokens(q_raw)
    so = _sibling("skill_overrides")
    overrides = so.list_skill_overrides(root) if so is not None else {}
    scored: list[tuple[float, dict[str, Any]]] = []
    for entry in entries:
        slug = str(entry.get("slug") or "")
        desc = str(entry.get("description") or "")
        cluster = str(entry.get("cluster") or "")
        tools = " ".join(entry.get("tools") or [])
        intents_txt = " ".join(entry.get("intents") or [])
        sup_txt = " ".join(entry.get("supersedes") or [])
        ov = overrides.get(slug)
        ov_txt = ""
        if ov:
            ov_txt = " ".join([
                *(str(r) for r in (ov.get("append_rules") or [])),
                str(ov.get("notes") or ""),
            ])
        score = 0.0
        slug_norm = slug.replace("-", " ")
        if q_fold and (q_fold == slug or q_fold == slug_norm):
            score += 100.0
        elif q_fold and (slug in q_fold or q_fold in slug):
            score += 45.0
        if q_fold and any(q_fold == s for s in (entry.get("supersedes") or [])):
            score += 80.0
        slug_toks = set(_tokens(slug))
        desc_toks = set(_tokens(f"{desc} {intents_txt} {sup_txt} {cluster}"))
        tool_toks = set(_tokens(tools))
        ov_toks = set(_tokens(ov_txt))
        matched_refs: list[tuple[int, str]] = []
        for ref in entry.get("references") or []:
            r_blob = f"{ref.get('name', '')} {ref.get('title', '')}".casefold()
            rhits = sum(1 for tk in q_toks if tk in r_blob)
            if rhits > 0:
                matched_refs.append((rhits, str(ref.get("path") or "")))
        matched_refs.sort(key=lambda item: (-item[0], item[1]))
        for tk in q_toks:
            if tk in slug_toks:
                score += 18.0
            elif any(st.startswith(tk) or tk.startswith(st) for st in slug_toks if len(tk) >= 3):
                score += 9.0
            if tk in desc_toks:
                score += 8.0
            if tk in tool_toks:
                score += 6.0
            if tk in ov_toks:
                score += 5.0
            if any(tk in str(ref.get("name", "")).casefold() or tk in str(ref.get("title", "")).casefold() for ref in (entry.get("references") or [])):
                score += 7.0
        score += min(12.0, sum(h for h, _ in matched_refs) * 3.0)
        if score > 0 or not q_toks:
            ref_paths = [p for _, p in matched_refs[:4]]
            if not ref_paths:
                ref_paths = [str(r.get("path") or "") for r in (entry.get("references") or [])[:3]]
            resolved_ov = None
            if ov is not None and so is not None:
                resolved_ov = so.load_skill_override(root, slug, current_base_sha256=str(entry.get("sha256") or ""))
            scored.append((
                score,
                {
                    "slug": slug,
                    "score": round(score, 2),
                    "cluster": cluster,
                    "source_kind": entry.get("source_kind", "core"),
                    "skill_path": entry.get("skill_path", ""),
                    "description": desc,
                    "base_skill_sha256": entry.get("sha256", ""),
                    "references": ref_paths,
                    "override": resolved_ov,
                },
            ))
    scored.sort(key=lambda pair: (-pair[0], pair[1]["slug"]))
    cap = max(1, min(int(top_k or 3), 10))
    results = [item for _, item in scored[:cap]]
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return {
        "ok": True,
        "query": q_raw,
        "cached": bool(idx.get("cached")),
        "elapsed_ms": elapsed_ms,
        "skill_count": len(entries),
        "results": results,
    }
def main_brain_skill(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    p = argparse.ArgumentParser(prog="tool.py brain skill", description=__doc__)
    p.add_argument("intent", nargs="*", help="Intent query or skill slug")
    p.add_argument("--top", type=int, default=3)
    p.add_argument("--project", type=Path, default=None)
    p.add_argument("--rebuild", action="store_true")
    p.add_argument("--json", action="store_true")
    ns = p.parse_args(args)
    intent = " ".join(ns.intent).strip()
    root = _resolve_project(ns.project)
    if ns.rebuild and not intent:
        res = ensure_skills_indexed(root, force=True)
        print(json.dumps({k: v for k, v in res.items() if k != "entries"}, indent=2) if ns.json else f"indexed {res['skill_count']} skills in {res['elapsed_ms']}ms")
        return 0
    if not intent:
        p.print_help(sys.stderr)
        return 2
    res = query_skills(root, intent, top_k=ns.top, force_rebuild=ns.rebuild)
    if ns.json or True:
        # Emit structured JSON by default for deterministic parsing, or formatted text if needed
        if ns.json:
            print(json.dumps(res, indent=2))
            return 0
    for hit in res["results"]:
        ov = hit.get("override")
        ov_tag = " [override:drifted]" if (ov and ov.get("drifted")) else (" [override]" if ov else "")
        refs = ", ".join(hit["references"][:3])
        print(f"{hit['slug']} ({hit['cluster']}, score={hit['score']}){ov_tag}: {hit['skill_path']}" + (f" | refs: {refs}" if refs else ""))
    if not res["results"]:
        print("no matching skills")
    return 0
def main_retrieve_skills(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    p = argparse.ArgumentParser(prog="tool.py retrieve --store skills")
    p.add_argument("--store", default="skills")
    p.add_argument("--project", type=Path, default=None)
    p.add_argument("--top", type=int, default=3)
    p.add_argument("--json", action="store_true")
    p.add_argument("query", nargs="*")
    ns, _unknown = p.parse_known_args(args)
    q = " ".join(ns.query).strip()
    if not q:
        print(json.dumps({"schemaVersion": 1, "kind": "retrieve-orchestrator", "store": "skills", "status": "skipped", "reason": "empty-query", "hits": []}))
        return 2
    res = query_skills(_resolve_project(ns.project), q, top_k=ns.top)
    hits = [
        {
            "path": item["skill_path"],
            "slug": item["slug"],
            "score": item["score"],
            "references": item["references"],
            "override": item["override"],
        }
        for item in res["results"]
    ]
    out = {
        "schemaVersion": 1,
        "kind": "retrieve-orchestrator",
        "store": "skills",
        "status": "used" if hits else "skipped",
        "reason": "hits" if hits else "no-relevant-hits",
        "query": q,
        "cached": res["cached"],
        "elapsed_ms": res["elapsed_ms"],
        "hits": hits,
        "results": res["results"],
    }
    print(json.dumps(out, indent=2))
    return 0
if __name__ == "__main__":
    raise SystemExit(main_brain_skill())
