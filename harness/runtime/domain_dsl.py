#!/usr/bin/env python3
"""Executable Business DSL Studio, Scout Syllabus, Graphify/MemPalace Bridge, Resident PO Skill & 4-Tier BAU Eval."""
from __future__ import annotations
import hashlib
import json
import os
import re
import sqlite3
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any
for _p in (Path(__file__).resolve().parent, Path(__file__).resolve().parents[1]):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
from runtime import brain_bridge, deep_research, domain_technology, domain_vault, explore, user_overlay  # noqa: E402
from runtime.domain_layers import (  # noqa: E402
    _ID_RE,
    _STOPWORDS,
    _jlist,
    _okf_note,
    _pfield,
    _slug,
    _words,
    build_product_kb,
    discover_contexts,
    ensure_git_excluded,
    reconcile_truth,
)
def init_dsl_spec(project: Path, *, overwrite: bool = False) -> dict[str, Any]:
    """Scaffold editable <overlay>/wiki/dsl/spec.json for custom Business DSL & lexical firewall authoring."""
    project = Path(project).resolve()
    ensure_git_excluded(project)
    sp = domain_vault._kb_wiki_dir(project) / "dsl" / "spec.json"
    if sp.is_file() and not overwrite:
        return {"spec_path": sp.as_posix(), "created": False, "contexts": len((json.loads(sp.read_text(encoding="utf-8")) or {}).get("contexts") or [])}
    ctxs = discover_contexts(project)["bounded_contexts"]
    doc = {
        "schemaVersion": 1, "project": project.name, "languageProtocol": "DETECT -> PROPOSE -> DECIDE -> RECORD -> RENAME",
        "contexts": [{k: c[k] for k in ("id", "path", "domain_id", "audience", "scope_summary", "ubiquitous_terms", "avoid_aliases", "dsl_verbs", "consumer_globs", "forbid_patterns", "syllabus_topics")} for c in ctxs],
    }
    domain_vault._atomic_write(sp, json.dumps(doc, indent=2, sort_keys=True) + "\n")
    return {"spec_path": sp.as_posix(), "created": True, "contexts": len(ctxs)}
def build_dsl(project: Path) -> dict[str, Any]:
    """Compile spec.json + AST into Contextive YAML glossaries, Strategic Context Map CML, and DSL rule cards."""
    project = Path(project).resolve()
    ensure_git_excluded(project)
    wiki = domain_vault._kb_wiki_dir(project)
    if not (wiki / "dsl" / "spec.json").is_file():
        init_dsl_spec(project)
    contexts = discover_contexts(project)["bounded_contexts"]
    written = ["dsl/context-map.cml.md"]
    cml = ["```cml", f"ContextMap {_slug(project.name).replace('-', '_')}_Map {{", "  type = SYSTEM_LANDSCAPE", "  state = AS_IS"]
    cml.extend(f"  contains {c['id'].replace('-', '_')}_Context" for c in contexts)
    for c in contexts:
        for up in c["upstream_contexts"]:
            cml.append(f"  {up.replace('-', '_')}_Context [U,OHS,PL] -> [D,ACL] {c['id'].replace('-', '_')}_Context")
    cml.extend(["}", "```"])
    domain_vault._atomic_write(wiki / "dsl" / "context-map.cml.md", _okf_note(
        title=f"Context Map & DSL Architecture - {project.name}", note_type="domain", note_id="dsl.context-map",
        layer="dsl", tier="L0", bounded_context="monorepo",
        tier_l0=f"Strategic DDD Context Map and DSL governance across {len(contexts)} Bounded Context(s).",
        body="## Strategic Context Map\n\n" + "\n".join(cml) + "\n\nEdit `wiki/dsl/spec.json` and run `tool.py kb build-dsl` + `tool.py kb lint-dsl` (`DETECT -> PROPOSE -> DECIDE -> RECORD -> RENAME`).",
        links=["product/l0-product-map", "domain/glossary"], tags=["dsl-layer", "context-map"], sources=["dsl/spec.json"],
    ))
    rule_links: list[str] = []
    for ctx in contexts:
        cid = ctx["id"]
        yml = [
            "contexts:", f'  - name: "{cid}"', f'    domainVisionStatement: "{ctx["scope_summary"].replace(chr(34), chr(39))}"',
            "    paths:", f'      - "{ctx["path"]}"',
        ]
        for sec, vals in (("avoidAliases", ctx["avoid_aliases"]), ("dslVerbs", ctx["dsl_verbs"][:12]), ("consumerGlobs", ctx["consumer_globs"]), ("forbidPatterns", ctx["forbid_patterns"])):
            yml.append(f"    {sec}:")
            yml.extend(f'      - "{v}"' for v in vals)
        yml.append("    terms:")
        emap = {e["name"]: f"{e['path']}::{e['name']}" for e in ctx["entities"]}
        for t in ctx["ubiquitous_terms"][:15]:
            anc = emap.get(t, ctx["path"])
            yml.extend([f'      - name: "{t}"', f'        definition: "Canonical `{cid}` term (`{anc}`)."', f'        canonicalAnchor: "{anc}"'])
        grel = f"dsl/{cid}-glossary.yaml"
        domain_vault._atomic_write(wiki / grel, "\n".join(yml) + "\n")
        written.append(grel)
        dsl_b = [
            "```dsl", f"BOUNDED_CONTEXT {cid} {{", f'  PATH "{ctx["path"]}"', f'  DOMAIN "{ctx["domain_id"]}"',
            f"  CANONICAL_TERMS [{', '.join(ctx['ubiquitous_terms'][:10])}]",
            f"  DSL_OPERATIONS [{', '.join(ctx['dsl_verbs'][:10])}]",
            f"  AVOID_ALIASES [{', '.join(ctx['avoid_aliases'][:8])}]",
        ]
        if ctx["forbid_patterns"]:
            dsl_b.append(f"  FORBID_BYPASS_PATTERNS [{', '.join(ctx['forbid_patterns'])}]")
        dsl_b.extend(f'  AGGREGATE {e["name"]} @ "{e["path"]}:{e["line"]}"' for e in ctx["entities"][:10])
        dsl_b.extend(f'  INVARIANT INV_{i:03d} "{r["expr"].replace(chr(34), chr(39))}" @ "{r["path"]}:{r["line"]}"' for i, r in enumerate(ctx["rules"][:10], 1))
        dsl_b.extend(["}", "```"])
        rrel = f"dsl/{cid}-rules.dsl"
        rule_links.append(rrel)
        anchors = [f"{e['path']}::{e['name']}" for e in ctx["entities"][:8]] or ([f"{ctx['routes'][0]['path']}:{ctx['routes'][0]['line']}"] if ctx["routes"] else [])
        domain_vault._atomic_write(wiki / f"{rrel}.md", _okf_note(
            title=f"Domain DSL & Ubiquitous Language - {cid}", note_type="rule", note_id=f"dsl.{cid}.rules",
            layer="dsl", tier="L1", bounded_context=cid, tier_l0=f"Executable Ubiquitous Language & Business DSL spec for `{cid}`.",
            body=f"- **Glossary:** `{grel}`\n- **Spec:** `dsl/spec.json`\n\n" + "\n".join(dsl_b),
            links=["dsl/context-map.cml", f"product/l1-{cid}/overview"], tags=["dsl-layer", cid],
            sources=[ctx["path"], grel], ubiquitous_terms=ctx["ubiquitous_terms"][:12], avoid_aliases=ctx["avoid_aliases"][:8],
            business_domains=[f"business/l1-{ctx['domain_id']}/overview"], product_capabilities=[f"product/l1-{cid}/overview"], code_anchors=anchors,
        ))
        written.append(f"{rrel}.md")
    domain_vault.rebuild_index(project, sync=False, wiki_dir=wiki)
    return {"dsl_dir": (wiki / "dsl").as_posix(), "contexts": len(contexts), "written": written, "rule_notes": rule_links}
def _read_glossary(path: Path) -> dict[str, Any]:
    out: dict[str, Any] = {"context": path.stem.removesuffix("-glossary"), "paths": [], "avoidAliases": [], "dslVerbs": [], "consumerGlobs": [], "forbidPatterns": [], "terms": []}
    sec = ""
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        s = raw.strip()
        if not s or s.startswith("#"):
            continue
        if s.startswith("- name:") and sec != "terms":
            out["context"] = s.split(":", 1)[1].strip().strip("\"'")
        elif s.endswith(":") and s[:-1] in out:
            sec = s[:-1]
        elif s.startswith("- ") and sec and sec != "terms":
            out[sec].append(s[2:].strip().strip("\"'"))
        elif s.startswith("- name:") and sec == "terms":
            out["terms"].append(s.split(":", 1)[1].strip().strip("\"'"))
    out["paths"] = out["paths"] or ["."]
    return out
def lint_dsl(project: Path, *, update_ratchet: bool = False) -> dict[str, Any]:
    """Computational DSL sensor checking Bounded-Context avoidAliases + layer-encapsulation forbidPatterns."""
    project = Path(project).resolve()
    dsl_dir = domain_vault._kb_wiki_dir(project) / "dsl"
    glossaries = sorted(dsl_dir.glob("*-glossary.yaml")) if dsl_dir.is_dir() else []
    if not glossaries:
        build_dsl(project)
        glossaries = sorted(dsl_dir.glob("*-glossary.yaml"))
    specs = sorted((_read_glossary(g) for g in glossaries), key=lambda sp: max((len(p) for p in sp["paths"]), default=0), reverse=True)
    violations: list[dict[str, str]] = []
    for fp in domain_vault._iter_product_files(project):
        rel = fp.relative_to(project).as_posix()
        try:
            txt = fp.read_text(encoding="utf-8", errors="replace")[:65536]
        except OSError:
            continue
        owner = next((sp for sp in specs if any(p == "." or rel == p or rel.startswith(p.rstrip("/") + "/") for p in sp["paths"])), None)
        if owner and owner["avoidAliases"]:
            repl = owner["terms"][0] if owner["terms"] else f"<{owner['context']}-term>"
            amap = {a.casefold(): a for a in owner["avoidAliases"] if a}
            for ln, line in enumerate(txt.splitlines(), 1):
                for tok in _ID_RE.findall(line):
                    if tok.casefold() in _STOPWORDS:
                        continue
                    hit = amap.get(tok.casefold())
                    if hit is None:
                        tw = _words(tok)
                        for av in amap.values():
                            aw = _words(av)
                            if aw and len(aw) <= len(tw) and any(tw[i : i + len(aw)] == aw for i in range(len(tw) - len(aw) + 1)):
                                hit = av
                                break
                    if hit:
                        violations.append({
                            "kind": "vocabulary-drift", "context": owner["context"], "path": rel, "line": str(ln), "identifier": tok,
                            "what_fired": f"Forbidden alias `{hit}` in `{tok}` ({rel}:{ln})",
                            "bounded_context_rule": f"`{owner['context']}` bans `{hit}` (`dsl/{owner['context']}-glossary.yaml`).",
                            "canonical_replacement": f"Use canonical `{owner['context']}` term (`{repl}`) or an ACL adapter.",
                        })
        for sp in specs:
            if not sp["forbidPatterns"]:
                continue
            applies = any(fp.match(g) or Path(rel).match(g) for g in sp["consumerGlobs"]) if sp["consumerGlobs"] else ("test" in rel.casefold() or rel.endswith(".feature"))
            if not applies:
                continue
            vh = f"{sp['dslVerbs'][0]}()" if sp["dslVerbs"] else f"`{sp['context']}` DSL facade"
            for pstr in sp["forbidPatterns"]:
                try:
                    cre = re.compile(pstr)
                except re.error:
                    cre = re.compile(re.escape(pstr))
                for ln, line in enumerate(txt.splitlines(), 1):
                    if cre.search(line):
                        violations.append({
                            "kind": "dsl-layer-bypass", "context": sp["context"], "path": rel, "line": str(ln), "identifier": pstr,
                            "what_fired": f"Primitive `{pstr}` bypassed Business DSL ({rel}:{ln})",
                            "bounded_context_rule": f"`{sp['context']}` forbids `{pstr}` in consumer/workflow files.",
                            "canonical_replacement": f"Call Business DSL operation ({vh}).",
                        })
    rpath = project / ".chaos-engine-state" / "dsl-ratchet.json"
    base = None
    if rpath.is_file():
        try:
            base = int(json.loads(rpath.read_text(encoding="utf-8")).get("max_violations", 0))
        except (OSError, ValueError, TypeError):
            base = None
    if update_ratchet or (base is not None and len(violations) < base):
        rpath.parent.mkdir(parents=True, exist_ok=True)
        rpath.write_text(json.dumps({"max_violations": len(violations), "updated_at": date.today().isoformat()}, indent=2) + "\n", encoding="utf-8")
        base = len(violations)
    allowed = 0 if base is None else base
    return {"ok": len(violations) <= allowed, "violations_count": len(violations), "ratchet_ceiling": allowed, "violations": violations[:50]}
def build_syllabus(project: Path, *, seed_scouts: bool = False, breadth: int = 4) -> dict[str, Any]:
    """Compile ce-learning-syllabus/v1 JSON & Markdown manifest driving isolated Deep Research Scouts."""
    project = Path(project).resolve()
    ensure_git_excluded(project)
    overlay = user_overlay.project_overlay(project)
    wiki = domain_vault._kb_wiki_dir(project)
    contexts = discover_contexts(project)["bounded_contexts"]
    gaps: dict[str, list[str]] = {}
    if (rtm_p := wiki / "traceability-matrix.json").is_file():
        try:
            for rec in json.loads(rtm_p.read_text(encoding="utf-8")).get("records") or []:
                bc = str(rec.get("bounded_context") or "core")
                if rec.get("status") in {"planned-unimplemented", "partial-divergent"}:
                    gaps.setdefault(bc, []).append(f"[{rec['status']}] {rec['requirement_id']}: {rec['title']}")
                for oq in rec.get("open_questions") or []:
                    gaps.setdefault(bc, []).append(f"Ambiguity ({rec['requirement_id']}): {oq}")
        except (OSError, ValueError):
            pass
    syl_p = wiki / "business" / "learning-syllabus.json"
    prev_v: dict[str, str] = {}
    if syl_p.is_file():
        try:
            for d in json.loads(syl_p.read_text(encoding="utf-8")).get("domains") or []:
                for tr in d.get("tracks") or []:
                    if tr.get("status") == "verified":
                        prev_v[str(tr["track_id"])] = str(tr.get("verified_sha256") or "")
        except (OSError, ValueError):
            pass
    domains: dict[str, dict[str, Any]] = {}
    n_tracks = 0
    for ctx in contexts:
        did, cid = ctx["domain_id"], ctx["id"]
        ent = domains.setdefault(did, {
            "domain_id": did, "audience": ctx["audience"], "contexts": [], "key_terms": [],
            "dsl_verbs": [], "topics": list(ctx["syllabus_topics"]), "open_ambiguities": [], "tracks": [],
        })
        ent["contexts"].append(cid)
        ent["key_terms"] = list(dict.fromkeys([*ent["key_terms"], *ctx["ubiquitous_terms"]]))[:15]
        ent["dsl_verbs"] = list(dict.fromkeys([*ent["dsl_verbs"], *ctx["dsl_verbs"]]))[:12]
        camb = gaps.get(cid, [])[:8]
        ent["open_ambiguities"] = list(dict.fromkeys([*ent["open_ambiguities"], *camb]))[:12]
        for idx, topic in enumerate(ent["topics"][:3], 1):
            tid = f"scout-{_slug(did)}-{idx:02d}"
            if any(t["track_id"] == tid for t in ent["tracks"]):
                continue
            tslug = _slug(topic)[:42] or f"topic-{idx}"
            tr_obj: dict[str, Any] = {
                "track_id": tid, "bounded_context": cid, "domain_id": did, "topic": topic,
                "status": "verified" if tid in prev_v else "pending",
                "knowledge_gaps": camb[:4] or [f"Ground `{t}` invariants & domain standards for `{cid}`" for t in ent["key_terms"][:3]],
                "queries": [
                    f"{topic} industry standards and domain invariants",
                    f"{' '.join(ent['key_terms'][:3])} edge cases and state transitions",
                    f"{' '.join(ent['key_terms'][:2])} fluent domain-specific language design patterns",
                ],
                "brief": {
                    "jtbd": f"Research and verify authoritative domain rules and DSL patterns for `{topic}` in `{did}`.",
                    "outcome": f"Verified, citation-backed domain rules ready to pin at `raw/domain-sources/{tid}.md`.",
                    "sources": ["Official domain/regulatory standards & RFCs", "Primary specifications & DDD case studies"],
                    "constraints": [
                        "Scout taint firewall: web search/browse ONLY; zero bash execution or repository file edits.",
                        "Max 10 tool steps across plan -> research -> verify -> report (references/deep-research.md).",
                        "Cite exact primary URLs; place unverified claims under ## Unresolved.",
                    ],
                    "deliverable": f"Ingest via `tool.py kb ingest-scout --track {tid} --url <PRIMARY_URL> --report-file <PATH>`.",
                },
                "pin_destination": f"raw/domain-sources/{tid}.md",
                "kb_targets": [f"business/l2-{did}/{tslug}.md", "dsl/spec.json"],
            }
            if prev_v.get(tid):
                tr_obj["verified_sha256"] = prev_v[tid]
            ent["tracks"].append(tr_obj)
            n_tracks += 1
    syllabus = {
        "schema": "ce-learning-syllabus/v1", "schemaVersion": 1,
        "generatedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "project": project.name,
        "scoutPolicy": {
            "maxParallelTracks": min(max(1, breadth), 6), "hardCapTracks": 6,
            "trackStepBudget": deep_research.TRACK_BUDGET, "taintIsolation": "scout-web-only",
            "phases": ["plan", "research", "verify", "report"],
        },
        "domains": list(domains.values()),
    }
    domain_vault._atomic_write(syl_p, json.dumps(syllabus, indent=2, sort_keys=True) + "\n")
    md_sec = [
        f"## Domain `{d['domain_id']}`\n\n- **Audience:** {d['audience']}\n- **Scout Tracks:**\n"
        + "\n".join(f"  - `{t['track_id']}` [`{t['status']}`]: {t['topic']} -> `{t['pin_destination']}`" for t in d["tracks"])
        for d in syllabus["domains"]
    ]
    domain_vault._atomic_write(wiki / "business" / "learning-syllabus.md", _okf_note(
        title=f"Domain Learning & Deep Research Scout Syllabus - {project.name}", note_type="domain",
        note_id="bus.syllabus", layer="business", tier="L0", bounded_context="monorepo",
        tier_l0=f"ce-learning-syllabus/v1 manifest scheduling {n_tracks} isolated Deep Research Scout track(s).",
        body="\n\n".join(md_sec), links=["product/l0-product-map", "domain/glossary"],
        tags=["business-kb", "syllabus", "deep-research-scouts"], sources=["business/learning-syllabus.json"],
    ))
    domain_vault.rebuild_index(project, sync=False, wiki_dir=wiki)
    seeded = deep_research.from_syllabus(syl_p, overlay / "raw" / "research-runs", breadth=breadth) if seed_scouts else {}
    return {"syllabus_json": syl_p.as_posix(), "domains": len(syllabus["domains"]), "tracks": n_tracks, "seeded_scouts": seeded}
def pin_domain_source(project: Path, *, slug: str, url: str, content: str, domain_id: str = "", verified_by: str = "domain-research") -> dict[str, Any]:
    """Pin an immutable external domain research snapshot into <overlay>/raw/domain-sources/ with SHA-256 provenance."""
    project = Path(project).resolve()
    overlay = user_overlay.project_overlay(project)
    user_overlay.ensure_skeleton(overlay)
    cslug = _slug(slug)
    target = overlay / "raw" / "domain-sources" / f"{cslug}.md"
    if target.exists():
        raise FileExistsError(f"Immutable pinned domain source already exists: {target}")
    scrubbed = re.sub(r"(?i)(gh[pousr]_[A-Za-z0-9_]{12,}|Bearer\s+[A-Za-z0-9._-]{12,}|sk-[A-Za-z0-9]{16,})", "[REDACTED]", content)
    inj = bool(explore.INJECTION.search(scrubbed))
    dig = hashlib.sha256(scrubbed.encode("utf-8")).hexdigest()
    trust = "quarantined" if inj else ("verified" if verified_by in {"owner", "verified-scout"} else "quarantined")
    domain_vault._atomic_write(target, (
        f"---\nsource_id: {cslug}\nurl: {url}\ndomain_id: {domain_id or 'general'}\nsha256: {dig}\n"
        f"fetched_at: {datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}\ntrust: {trust}\n"
        f"injection_suspect: {str(inj).lower()}\n---\n\n{scrubbed.strip()}\n"
    ))
    domain_vault._append_log(overlay, f"pin-source `raw/domain-sources/{cslug}.md` sha256={dig[:12]}")
    return {"path": target.as_posix(), "source_id": cslug, "sha256": dig, "trust": trust}
def ingest_scout_report(project: Path, *, track_id: str, url: str, content: str) -> dict[str, Any]:
    """Verify and pin a completed Deep Research Scout report, updating learning-syllabus.json & Business L0-L2."""
    project = Path(project).resolve()
    syl_p = domain_vault._kb_wiki_dir(project) / "business" / "learning-syllabus.json"
    if not syl_p.is_file():
        build_syllabus(project)
    if "This run has not verified an answer for:" in content or not content.strip():
        raise ValueError(f"Scout report for `{track_id}` failed verify gate (unverified placeholder or empty body).")
    doc = json.loads(syl_p.read_text(encoding="utf-8"))
    target_tr, mdom = None, ""
    for dom in doc.get("domains") or []:
        for tr in dom.get("tracks") or []:
            if tr.get("track_id") == track_id:
                target_tr, mdom = tr, str(dom.get("domain_id") or "")
                break
    if target_tr is None:
        raise ValueError(f"Unknown scout track_id `{track_id}`")
    pinned = pin_domain_source(project, slug=track_id, url=url, content=content, domain_id=mdom, verified_by="verified-scout")
    target_tr["status"] = "verified" if pinned["trust"] == "verified" else "unresolved"
    target_tr["verified_sha256"] = pinned["sha256"]
    domain_vault._atomic_write(syl_p, json.dumps(doc, indent=2, sort_keys=True) + "\n")
    build_business_kb(project)
    link_bidirectional(project)
    return {"track_id": track_id, "status": target_tr["status"], "pinned_source": pinned, "bridges": domain_vault.sync_bridges(project)}
def build_business_kb(project: Path) -> dict[str, Any]:
    """Compile the OKF v0.3 L0 -> L1 -> L2 Business/Domain Knowledge tree grounded in pinned sources & syllabus."""
    project = Path(project).resolve()
    ensure_git_excluded(project)
    overlay = user_overlay.project_overlay(project)
    wiki = domain_vault._kb_wiki_dir(project)
    if not (wiki / "business" / "learning-syllabus.json").is_file():
        build_syllabus(project)
    syllabus = json.loads((wiki / "business" / "learning-syllabus.json").read_text(encoding="utf-8"))
    cmap = {c["id"]: c for c in discover_contexts(project)["bounded_contexts"]}
    pinned: dict[str, list[dict[str, str]]] = {}
    if (pdir := overlay / "raw" / "domain-sources").is_dir():
        for pf in sorted(pdir.glob("*.md")):
            m, b = domain_vault._parse_frontmatter(pf.read_text(encoding="utf-8", errors="replace"))
            pinned.setdefault(m.get("domain_id") or "general", []).append({
                "rel": pf.relative_to(overlay).as_posix(), "url": m.get("url", ""),
                "sha256": m.get("sha256", "")[:12], "trust": m.get("trust", "quarantined"),
                "excerpt": " ".join(b.strip().split())[:340],
            })
    written: list[str] = []
    l1_links: list[str] = []
    l0_rows = ["| Business Domain | Target Audience | Contexts | Pinned Sources | L1 Node |", "| :--- | :--- | :--- | :---: | :--- |"]
    for dom in syllabus["domains"]:
        did = dom["domain_id"]
        l1_rel = f"business/l1-{did}/overview"
        l1_links.append(l1_rel)
        pins = pinned.get(did, []) + pinned.get("general", [])
        plinks = [f"product/l1-{c}/overview" for c in dom["contexts"] if (wiki / f"product/l1-{c}/overview.md").is_file()]
        anchors = [f"{e['path']}::{e['name']}" for c in dom["contexts"] if c in cmap for e in cmap[c]["entities"][:5]]
        avoid = [a for c in dom["contexts"] if c in cmap for a in cmap[c]["avoid_aliases"][:4]]
        l2_rels: list[str] = []
        for idx, topic in enumerate(dom["topics"], 1):
            tslug = _slug(topic)[:42] or f"topic-{idx}"
            l2_rel = f"business/l2-{did}/{tslug}"
            l2_rels.append(l2_rel)
            pcites = [f"- `{p['rel']}` ({p['url']}, `sha256:{p['sha256']}`): {p['excerpt']}" for p in pins[:5]] or [
                "- Grounded in repository AST invariants; run `tool.py kb syllabus --seed-scouts` for external research."
            ]
            domain_vault._atomic_write(wiki / f"{l2_rel}.md", _okf_note(
                title=f"Business L2 - {did} / {topic}", note_type="concept", note_id=f"bus.{did}.{tslug}",
                layer="business", tier="L2", bounded_context=dom["contexts"][0] if dom["contexts"] else "monorepo",
                tier_l0=f"Domain rule & business context for `{topic}` serving {dom['audience']}.",
                body=f"- **Audience:** {dom['audience']}\n- **Contexts:** {', '.join(dom['contexts'])}\n\n## Evidence\n\n" + "\n".join(pcites),
                links=["business/l0-domain-landscape", l1_rel, *plinks], tags=["business-kb", "tier-l2", did],
                sources=[p["rel"] for p in pins[:5]] or ["code-surface-scan"],
                trust="verified" if any(p["trust"] == "verified" for p in pins) or not pins else "quarantined",
                ubiquitous_terms=dom["key_terms"][:10], avoid_aliases=avoid[:8],
                business_domains=[l1_rel], product_capabilities=plinks, code_anchors=anchors[:8],
            ))
            written.append(f"{l2_rel}.md")
        domain_vault._atomic_write(wiki / f"{l1_rel}.md", _okf_note(
            title=f"Business L1 - Domain {did}", note_type="domain", note_id=f"bus.{did}",
            layer="business", tier="L1", bounded_context=dom["contexts"][0] if dom["contexts"] else "monorepo",
            tier_l0=f"Business domain `{did}` serving {dom['audience']}.",
            body=f"- **Target Audience:** {dom['audience']}\n- **Product Contexts:** {', '.join(f'[[{p}]]' for p in plinks)}\n\n## L2 Topics\n\n" + "\n".join(f"- [[{r}]]" for r in l2_rels),
            links=["business/l0-domain-landscape", *l2_rels, *plinks], tags=["business-kb", "tier-l1", did],
            sources=[p["rel"] for p in pins[:5]] or ["business/learning-syllabus.json"],
            ubiquitous_terms=dom["key_terms"][:12], avoid_aliases=avoid[:8],
            business_domains=[l1_rel], product_capabilities=plinks, code_anchors=anchors[:8],
        ))
        written.append(f"{l1_rel}.md")
        l0_rows.append(f"| `{did}` | {dom['audience']} | {', '.join(f'`{c}`' for c in dom['contexts'])} | {len(pins)} | [[{l1_rel}]] |")
    domain_vault._atomic_write(wiki / "business" / "l0-domain-landscape.md", _okf_note(
        title=f"Business L0 - {project.name} Domain Landscape", note_type="domain", note_id="bus.l0.landscape",
        layer="business", tier="L0", bounded_context="monorepo",
        tier_l0=f"Executive L0 business domain landscape across {len(syllabus['domains'])} domain(s).",
        body="## Business Domains & Audiences\n\n" + "\n".join(l0_rows),
        links=[*l1_links, "business/learning-syllabus", "product/l0-product-map"],
        tags=["business-kb", "tier-l0"], sources=["business/learning-syllabus.json"], business_domains=l1_links,
    ))
    written.append("business/l0-domain-landscape.md")
    domain_vault.rebuild_index(project, sync=False, wiki_dir=wiki)
    return {"kb_root": wiki.as_posix(), "domains": len(syllabus["domains"]), "written": written}
def _set_fm(text: str, key: str, vals: list[str]) -> str:
    enc, lines = _jlist(vals), text.splitlines()
    end = next((i for i in range(1, len(lines)) if lines[i].strip() in {"---", "..."}), None) if lines and lines[0].strip() == "---" else None
    if end is None:
        return text
    for i in range(1, end):
        if lines[i].split(":", 1)[0].strip() == key:
            lines[i] = f"{key}: {enc}"
            return "\n".join(lines) + "\n"
    lines.insert(end, f"{key}: {enc}")
    return "\n".join(lines) + "\n"
def link_bidirectional(project: Path) -> dict[str, Any]:
    """Enforce symmetric Business <-> Product YAML frontmatter tags and [[wikilinks]] across L1/L2 nodes."""
    project = Path(project).resolve()
    wiki = domain_vault._kb_wiki_dir(project)
    pnotes = sorted((wiki / "product").rglob("*.md")) if (wiki / "product").is_dir() else []
    bnotes = sorted(p for p in (wiki / "business").rglob("*.md") if p.name != "learning-syllabus.md") if (wiki / "business").is_dir() else []
    p2b: dict[str, set[str]] = {}
    b2p: dict[str, set[str]] = {}
    c2b: dict[str, set[str]] = {}
    c2p: dict[str, set[str]] = {}
    for p in pnotes:
        rel = p.relative_to(wiki).with_suffix("").as_posix()
        m, _ = domain_vault._parse_frontmatter(p.read_text(encoding="utf-8", errors="replace"))
        if (bc := m.get("bounded_context", "")) and bc != "monorepo":
            c2p.setdefault(bc, set()).add(rel)
        for bd in _pfield(m, "business_domains"):
            if (wiki / f"{bd}.md").is_file():
                p2b.setdefault(rel, set()).add(bd)
                b2p.setdefault(bd, set()).add(rel)
    for b in bnotes:
        rel = b.relative_to(wiki).with_suffix("").as_posix()
        m, _ = domain_vault._parse_frontmatter(b.read_text(encoding="utf-8", errors="replace"))
        if (bc := m.get("bounded_context", "")) and bc != "monorepo":
            c2b.setdefault(bc, set()).add(rel)
        for pc in _pfield(m, "product_capabilities"):
            if (wiki / f"{pc}.md").is_file():
                b2p.setdefault(rel, set()).add(pc)
                p2b.setdefault(pc, set()).add(rel)
    for bc, pset in c2p.items():
        for pr in pset:
            for br in c2b.get(bc, set()):
                if "/l1-" in br or "/l1-" in pr:
                    p2b.setdefault(pr, set()).add(br)
                    b2p.setdefault(br, set()).add(pr)
    updated = edges = 0
    for notes, fmap, fkey in ((pnotes, p2b, "business_domains"), (bnotes, b2p, "product_capabilities")):
        for n in notes:
            rel = n.relative_to(wiki).with_suffix("").as_posix()
            targets = sorted(fmap.get(rel, set()))
            if not targets:
                continue
            if fkey == "business_domains":
                edges += len(targets)
            orig = n.read_text(encoding="utf-8", errors="replace")
            patched = _set_fm(orig, fkey, targets)
            existing_wl = {m.strip() for m in domain_vault._WIKILINK_RE.findall(patched)}
            miss = [t for t in targets if t not in existing_wl]
            if miss:
                patched = patched.rstrip() + " " + " ".join(f"[[{t}]]" for t in miss) + "\n"
            if patched != orig:
                domain_vault._atomic_write(n, patched)
                updated += 1
    domain_vault.rebuild_index(project, sync=False, wiki_dir=wiki)
    return {"updated_notes": updated, "bidirectional_edges": edges}
def sync_untracked_overlay_to_stores(project: Path) -> dict[str, Any]:
    """Fold untracked <overlay>/wiki/ L0/L1/L2 + DSL trees into Graphify graph.json and MemPalace KG/tunnels."""
    project = Path(project).resolve()
    wiki = domain_vault._kb_wiki_dir(project)
    if not wiki.is_dir():
        return {"ok": True, "overlay_pages": 0, "graph_edges": 0, "kg_triples": 0, "tunnels": 0}
    import runtime.stores as stores
    has_git = stores.resolve_common_dir(project) is not None
    tracked = stores.index_documentation(project) if has_git else {"pages": []}
    tpaths = {str(pg.get("path")) for pg in (tracked.get("pages") or []) if isinstance(pg, dict)}
    oraw = stores.index_documentation(wiki)
    wpref = wiki.relative_to(project).as_posix() if project in wiki.resolve().parents else f"{user_overlay.overlay_rel(project).strip('/')}/wiki"
    opages: list[dict[str, Any]] = []
    cedges: list[dict[str, str]] = []
    triples: list[tuple[str, str, str, str, str]] = []
    tunnels: list[tuple[str, str, str, str]] = []
    for pg in oraw.get("pages") or []:
        if not isinstance(pg, dict):
            continue
        rw = str(pg.get("path") or "")
        frel = f"{wpref}/{rw}"
        if frel in tpaths:
            continue
        nf = wiki / rw
        txt = nf.read_text(encoding="utf-8", errors="replace") if nf.is_file() else ""
        meta, _ = domain_vault._parse_frontmatter(txt)
        if str(meta.get("trust") or "").strip().casefold() == "quarantined":
            continue
        mlinks = list(pg.get("links") or [])
        ndir = Path(rw).parent
        for wl in domain_vault._WIKILINK_RE.findall(txt):
            if (tmd := wiki / f"{wl.strip()}.md").is_file():
                mlinks.append(os.path.relpath(tmd, wiki / ndir).replace("\\", "/"))
        opages.append({**pg, "path": frel, "links": list(dict.fromkeys(mlinks))})
        dnid = f"docs:{frel}"
        layer = meta.get("layer") or (rw.split("/", 1)[0] if "/" in rw else "domain")
        wing = f"kb_{layer}" if layer in {"product", "business", "dsl", "technology"} else "kb_domain"
        room = meta.get("bounded_context") or (meta.get("category") if layer == "technology" else "") or Path(rw).parent.name or "root"
        stem = Path(rw).with_suffix("").as_posix()
        for anc in _pfield(meta, "code_anchors"):
            ca = brain_bridge.canonical_anchor(anc)
            cedges.append({"source": dnid, "target": ca, "kind": "anchors_code", "confidence": "EXTRACTED"})
            triples.append((stem, "anchors_code", ca, wing, room))
        if layer == "technology":
            dep_name = str(meta.get("dependency") or "").strip()
            dep_ver = str(meta.get("version") or "").strip().strip('"')
            if dep_name:
                triples.append((stem, "documents_dependency", dep_name, wing, room))
                if dep_ver:
                    triples.append((dep_name, "pinned_version", dep_ver, wing, room))
            for sp in _pfield(meta, "subprojects"):
                triples.append((stem, "applies_to_subproject", sp, wing, room))
                tunnels.append((f"technology:{dep_name or room}", f"product:{sp}", "uses_technology", "domain-layers"))
                cedges.append({"source": dnid, "target": f"subproject:{sp}", "kind": "uses_technology", "confidence": "EXTRACTED"})
            for area in _pfield(meta, "code_areas"):
                triples.append((stem, "applies_to_code_area", area, wing, room))
                cedges.append({"source": dnid, "target": brain_bridge.canonical_anchor(area), "kind": "anchors_code", "confidence": "EXTRACTED"})
            for src_url in _pfield(meta, "official_sources"):
                triples.append((stem, "official_source", src_url, wing, room))
        for bd in _pfield(meta, "business_domains"):
            triples.append((stem, "touches_business_domain", bd, wing, room))
            tunnels.append((f"product:{room}", f"business:{bd}", "bidirectional_domain_scope", "domain-layers"))
        for pc in _pfield(meta, "product_capabilities"):
            triples.append((stem, "governs_product_capability", pc, wing, room))
        for tm in _pfield(meta, "ubiquitous_terms"):
            triples.append((stem, "defines_ubiquitous_term", tm, wing, room))
        for av in _pfield(meta, "avoid_aliases"):
            triples.append((stem, "bans_alias", av, wing, room))
    combined = {"pages": [*(tracked.get("pages") or []), *opages]}
    gjson_str = ""
    if has_git:
        gout = stores.resolve_graph_out(project)
        gjson = gout / "graph.json"
        mgraph = stores.merge_documentation_graph(gjson, combined)
        ekey = "links" if "edges" not in mgraph and "links" in mgraph else "edges"
        mgraph[ekey] = [e for e in (mgraph.get(ekey) or []) if not (isinstance(e, dict) and e.get("kind") in {"anchors_code", "uses_technology"})] + cedges
        gjson.write_text(json.dumps(mgraph, indent=2) + "\n", encoding="utf-8")
        stores.write_documentation_filing(gout, combined)
        gjson_str = gjson.as_posix()
    palace = stores.resolve_palace(project)
    palace.mkdir(parents=True, exist_ok=True)
    stores.write_documentation_filing(palace, combined)
    conn = sqlite3.connect(palace / "knowledge_graph.sqlite3", timeout=5.0)
    try:
        brain_bridge.ensure_kg_schema(conn)
        conn.execute("DELETE FROM triples WHERE wing IN ('kb_product', 'kb_business', 'kb_dsl', 'kb_technology')")
        conn.execute("DELETE FROM tunnels WHERE wing = 'domain-layers'")
        if triples:
            conn.executemany("INSERT INTO triples (subject, predicate, object, wing, room, valid_to) VALUES (?, ?, ?, ?, ?, NULL)", list(dict.fromkeys(triples)))
        if tunnels:
            conn.executemany("INSERT INTO tunnels (source_room, target_room, label, wing) VALUES (?, ?, ?, ?)", list(dict.fromkeys(tunnels)))
        conn.commit()
    finally:
        conn.close()
    return {
        "ok": True, "overlay_pages": len(opages), "graph_json": gjson_str,
        "palace_filing": stores.palace_documentation_path(palace).as_posix(),
        "graph_edges": len(cedges) if has_git else 0, "kg_triples": len(set(triples)), "tunnels": len(set(tunnels)),
    }
def generate_resident_skill(project: Path, *, skill_name: str = "") -> dict[str, Any]:
    """Generate and promote the monorepo's Resident Product Owner, Business Consultant & DSL Steward skill."""
    project = Path(project).resolve()
    ensure_git_excluded(project)
    overlay = user_overlay.project_overlay(project)
    contexts = discover_contexts(project)["bounded_contexts"]
    slug = _slug(skill_name or f"{project.name}-domain-po")
    sp = overlay / "skills" / slug / "SKILL.md"
    orel = user_overlay.overlay_rel(project)
    rows = [f"| `{c['id']}` | `{c['path']}` | `{c['domain_id']}` | {c['audience']} | {', '.join(f'`{t}`' for t in c['ubiquitous_terms'][:5])} |" for c in contexts]
    domain_vault._atomic_write(sp, (
        f'---\nname: {slug}\ndescription: "Use for {project.name} Product Owner, Business Consultant, or DSL Steward decisions and pre-code briefs."\n'
        f"license: MIT\nverifiedBy: chaos-engine-kb\nverifiedAt: {date.today().isoformat()}\n---\n\n"
        f"# Resident Product Owner, Domain Consultant & DSL Steward — `{project.name}`\n\n"
        f"1. **Technology L0 & Index:** `{orel}/wiki/technology/l0-technology-landscape.md` & `{orel}/wiki/technology/INDEX.md`\n"
        f"2. **Product L0:** `{orel}/wiki/product/l0-product-map.md`\n"
        f"3. **Business L0:** `{orel}/wiki/business/l0-domain-landscape.md`\n"
        f"4. **Context Map & DSL:** `{orel}/wiki/dsl/context-map.cml.md` & `{orel}/wiki/dsl/spec.json`\n"
        f"5. **Traceability Matrix:** `{orel}/wiki/traceability-matrix.md`\n"
        "6. **Pre-Code Brief & Tech Blast Radius:** `python3 .chaos-engine/tool.py kb brief \"<feature-or-path>\"` + `tool.py kb tech-impact \"<dep-or-path>\"` + `tool.py kb lint-dsl`.\n\n"
        "| Context | Path | Domain | Audience | Terms |\n| :--- | :--- | :--- | :--- | :--- |\n" + "\n".join(rows) + "\n"
    ))
    user_overlay.write_pointer(project)
    return {"skill_name": slug, "skill_path": sp.as_posix(), "pointer_file": (project / user_overlay.POINTER_NAME).as_posix(), "contexts_covered": len(contexts)}
def pre_code_brief(project: Path, query_or_path: str) -> dict[str, Any]:
    """Compile a Pre-Code Domain & DSL Impact Brief combining Business, Product, DSL, Open Deltas, and Code Blast Radius."""
    project = Path(project).resolve()
    wiki = domain_vault._kb_wiki_dir(project)
    contexts = discover_contexts(project)["bounded_contexts"]
    qf = str(query_or_path or "").casefold()
    toks = set(re.findall(r"[a-z0-9]{3,}", qf))
    mctxs = [
        c for c in contexts
        if c["id"] in qf or (c["path"] != "." and c["path"].casefold() in qf)
        or any(t.casefold() in toks for t in c["ubiquitous_terms"]) or any(v.casefold() in toks for v in c["dsl_verbs"])
        or any(tk in c["domain_id"] for tk in toks)
    ] or contexts[:1]
    bus, prod, tech, dsl, deltas, preqs = [], [], [], [], [], []
    if wiki.is_dir():
        for note in sorted(wiki.rglob("*.md")):
            if note.name in {"index.md", "log.md"}:
                continue
            rel = note.relative_to(wiki).as_posix()
            txt = note.read_text(encoding="utf-8", errors="replace")
            if toks and not any(tk in txt.casefold() or tk in rel.casefold() for tk in toks):
                continue
            meta, _ = domain_vault._parse_frontmatter(txt)
            if rel.startswith("business/"):
                bus.append(rel)
            elif rel.startswith("product/"):
                prod.append(rel)
            elif rel.startswith("technology/"):
                tech.append(rel)
            elif rel.startswith("dsl/"):
                dsl.append(rel)
            elif rel.startswith("changes/") and meta.get("lifecycle") != "archived":
                deltas.append(rel)
            elif rel.startswith("requirements/") and meta.get("status") in {"planned-unimplemented", "partial-divergent"}:
                preqs.append(rel)
    for hit in domain_technology.resolve_technology_for_path(project, query_or_path):
        rel = str(hit.get("note") or "")
        if rel and rel not in tech:
            tech.append(rel)
    for mc in mctxs:
        for hit in domain_technology.resolve_technology_for_path(project, mc["id"]):
            rel = str(hit.get("note") or "")
            if rel and rel not in tech:
                tech.append(rel)
    imp = domain_vault.kb_impact(project, query_or_path)
    ov = user_overlay.project_overlay(project)
    skills: list[str] = []
    if (ov / "skills").is_dir():
        for p in sorted((ov / "skills").glob("*/SKILL.md")):
            try:
                skills.append(p.relative_to(project).as_posix())
            except ValueError:
                skills.append(p.as_posix())
    return {
        "query": query_or_path, "resident_po_skills": skills,
        "bounded_contexts": [{k: c[k] for k in ("id", "path", "domain_id", "audience", "ubiquitous_terms", "dsl_verbs", "avoid_aliases", "forbid_patterns")} for c in mctxs],
        "technology_knowledge": tech[:12], "business_knowledge": bus[:12], "product_knowledge": prod[:12], "dsl_specs": dsl[:8],
        "open_bau_deltas": deltas[:10], "planned_unimplemented_requirements": preqs[:10],
        "code_entrypoints": imp["code_entrypoints"], "existing_tests": imp["existing_tests"],
    }
def bau_delta(project: Path, *, title: str, context_id: str = "", summary: str = "", ticket_ref: str = "", archive: bool = False) -> dict[str, Any]:
    """Create or archive an OpenSpec-style BAU spec-anchored delta under <overlay>/wiki/changes/."""
    project = Path(project).resolve()
    ensure_git_excluded(project)
    wiki = domain_vault._kb_wiki_dir(project)
    contexts = discover_contexts(project)["bounded_contexts"]
    ctx = next((c for c in contexts if c["id"] == _slug(context_id)), contexts[0])
    cid, did, slug = ctx["id"], ctx["domain_id"], _slug(ticket_ref or title)
    dpath = wiki / "changes" / f"{slug}.md"
    lc, st = ("archived", "implemented") if archive else ("planned", "planned-unimplemented")
    brief = pre_code_brief(project, f"{cid} {title} {summary}")
    domain_vault._atomic_write(dpath, _okf_note(
        title=f"BAU Delta - {title}", note_type="requirement", note_id=f"delta.{slug}",
        layer="product", tier="L2", bounded_context=cid, tier_l0=f"[{st}] BAU delta `{title}` in `{cid}`.",
        body=f"- **Ref:** `{ticket_ref or slug}`\n- **Context:** `{cid}`\n\n## Delta\n\n{summary.strip() or title}\n\n## Tests\n\n" + ("\n".join(f"- `{t}`" for t in brief["existing_tests"][:5]) or "- Add delta tests."),
        links=[f"product/l1-{cid}/overview", f"business/l1-{did}/overview", f"dsl/{cid}-rules.dsl"],
        tags=["bau-delta", st, cid, did], sources=[ticket_ref or "bau-intake"],
        trust="verified" if archive else "quarantined", lifecycle=lc, status=st,
        ubiquitous_terms=ctx["ubiquitous_terms"][:8], avoid_aliases=ctx["avoid_aliases"][:6],
        business_domains=[f"business/l1-{did}/overview"], product_capabilities=[f"product/l1-{cid}/overview"],
    ))
    domain_vault.rebuild_index(project, sync=True, wiki_dir=wiki)
    return {"delta_path": dpath.as_posix(), "slug": slug, "lifecycle": lc, "status": st}
def eval_comprehension(project: Path) -> dict[str, Any]:
    """Run the 4-tier deterministic Domain Comprehension, DSL Conformance & Knowledge Graph Integrity Gate."""
    project = Path(project).resolve()
    wiki = domain_vault._kb_wiki_dir(project)
    contexts = discover_contexts(project)["bounded_contexts"]
    v_find = domain_vault.lint(project)
    dsl_c = lint_dsl(project, update_ratchet=False)
    asym: list[str] = []
    unanc: list[str] = []
    recs = (json.loads((wiki / "traceability-matrix.json").read_text(encoding="utf-8")).get("records") or []) if (wiki / "traceability-matrix.json").is_file() else []
    for r in recs:
        if r.get("status") == "implemented" and not str(r.get("requirement_id", "")).startswith("BOOT-") and not r.get("code_anchors"):
            unanc.append(str(r.get("requirement_id")))
    for pn in sorted((wiki / "product").rglob("*.md")) if (wiki / "product").is_dir() else []:
        if pn.name == "l0-product-map.md":
            continue
        prel = pn.relative_to(wiki).with_suffix("").as_posix()
        pm, _ = domain_vault._parse_frontmatter(pn.read_text(encoding="utf-8", errors="replace"))
        bds = _pfield(pm, "business_domains")
        if not bds:
            asym.append(f"{prel}: missing business_domains")
        for bd in bds:
            bp = wiki / f"{bd}.md"
            if not bp.is_file():
                asym.append(f"{prel}: missing {bd}.md")
            elif "/l1-" in prel and prel not in _pfield(domain_vault._parse_frontmatter(bp.read_text(encoding="utf-8", errors="replace"))[0], "product_capabilities"):
                asym.append(f"{bd}: missing reverse link to {prel}")
    t1 = not v_find and dsl_c["ok"] and not asym and not unanc
    cchecks = []
    for c in contexts:
        p1, b1, gy = wiki / f"product/l1-{c['id']}/overview.md", wiki / f"business/l1-{c['domain_id']}/overview.md", wiki / f"dsl/{c['id']}-glossary.yaml"
        ok = p1.is_file() and b1.is_file() and gy.is_file() and c["audience"] in p1.read_text(encoding="utf-8", errors="replace")
        cchecks.append({"context": c["id"], "domain": c["domain_id"], "ok": ok})
    tech_arm_ok = (
        (wiki / "technology" / "l0-technology-landscape.md").is_file()
        and (wiki / "technology" / "INDEX.md").is_file()
        and (wiki / "technology" / "index.json").is_file()
    )
    t2 = bool(cchecks) and all(x["ok"] for x in cchecks) and tech_arm_ok
    pq = f"{contexts[0]['id']} {contexts[0]['ubiquitous_terms'][0]}"
    br = pre_code_brief(project, pq)
    t3 = bool(br["business_knowledge"] and br["product_knowledge"] and br["dsl_specs"] and br["resident_po_skills"] and br["technology_knowledge"])
    leaks = [
        r["requirement_id"] for r in recs
        if r.get("status") == "planned-unimplemented" and (rn := wiki / f"{r['requirement_note']}.md").is_file()
        and domain_vault._parse_frontmatter(rn.read_text(encoding="utf-8", errors="replace"))[0].get("lifecycle") != "planned"
    ]
    t4 = not leaks
    return {
        "ok": t1 and t2 and t3 and t4,
        "tiers": {
            "tier1_zero_row_invariants": {"ok": t1, "vault_lint_findings": len(v_find), "dsl_violations": dsl_c["violations_count"], "asymmetric_links": asym, "unanchored_implemented": unanc},
            "tier2_ground_truth_competency": {"ok": t2, "contexts": cchecks, "technology_arm": tech_arm_ok},
            "tier3_blast_radius_recall": {"ok": t3, "probe_query": pq, "resident_skills": br["resident_po_skills"], "technology_knowledge": br["technology_knowledge"]},
            "tier4_planned_delta_quarantine": {"ok": t4, "leaks": leaks},
        },
    }
def bootstrap_layers(project: Path, *, skill_name: str = "", ratchet_dsl: bool = True, seed_scouts: bool = True) -> dict[str, Any]:
    """End-to-end built-in pipeline automating Product L0-L2, Technology L0-L2, DSL Studio, Reconciliation, Scout Syllabus, Business L0-L2, Skill & Eval."""
    project = Path(project).resolve()
    excl = ensure_git_excluded(project)
    ispec = init_dsl_spec(project, overwrite=False)
    prod = build_product_kb(project)
    dsl = build_dsl(project)
    if ratchet_dsl:
        lint_dsl(project, update_ratchet=True)
    rtm = reconcile_truth(project)
    syl = build_syllabus(project, seed_scouts=seed_scouts)
    bus = build_business_kb(project)
    tech = domain_technology.build_technology_kb(project, seed_scouts=seed_scouts, sync_stores=False)
    links = link_bidirectional(project)
    skill = generate_resident_skill(project, skill_name=skill_name)
    bridges = domain_vault.sync_bridges(project)
    ev = eval_comprehension(project)
    return {
        "ok": ev["ok"], "git_exclusion": excl, "dsl_spec": ispec,
        "product_kb": {"contexts": prod["contexts"], "files": len(prod["written"])},
        "technology_kb": {"counts": tech["counts"], "files": len(tech["written"]), "manifest_fingerprint": tech["manifest_fingerprint"]},
        "dsl_layer": {"files": len(dsl["written"])}, "reconciliation": rtm["counts"],
        "syllabus": {"domains": syl["domains"], "tracks": syl["tracks"], "seeded_scouts": bool(syl.get("seeded_scouts"))},
        "business_kb": {"domains": bus["domains"], "files": len(bus["written"])},
        "bidirectional_links": links, "resident_skill": skill, "store_bridges": bridges, "eval": ev,
    }
