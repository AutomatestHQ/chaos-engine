#!/usr/bin/env python3
"""Built-in DSL, Product Knowledge, and Business/Domain Knowledge Layer Studio.

Domain-agnostic compiler for OKF v0.3 L0/L1/L2 Product & Business trees,
project-specific Ubiquitous Language & Business DSL specs/linters, 6-state
Code-vs-Tracker truth reconciliation, ce-learning-syllabus/v1 Deep Research
Scout packets, untracked overlay -> Graphify/MemPalace indexing, Resident
PO/DSL Consultant skill promotion, 4-tier competency evals, and BAU briefs.
Stdlib only; Python 3.14+.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import subprocess  # nosec B404 - fixed git argv, never a shell.
import sys
import tomllib
import xml.etree.ElementTree as ET
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

for _p in (Path(__file__).resolve().parent, Path(__file__).resolve().parents[1]):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from runtime import brain_bridge, consumer_mode, deep_research, domain_vault, explore, user_overlay  # noqa: E402

RECONCILIATION_STATES = (
    "implemented",
    "partial-divergent",
    "planned-unimplemented",
    "superseded-by-code",
    "deprecated",
    "orphaned-code",
)
_CAMEL_RE = re.compile(r"[A-Z]?[a-z0-9]+|[A-Z]+(?=[A-Z][a-z]|\d|\b)")
_ID_RE = re.compile(r"\b[A-Za-z_][A-Za-z0-9_]{2,}\b")
_FUNC_RE = re.compile(r"(?m)^\s*(?:public\s+|export\s+)?(?:async\s+)?(?:def|function|func)\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(")
_METH_RE = re.compile(r"(?m)^\s*public\s+(?:static\s+|final\s+)?[A-Za-z0-9_<>,.?\[\]]+\s+([a-z][A-Za-z0-9_]*)\s*\(")
_DEPR_RE = re.compile(r"@Deprecated\b|@deprecated\b|DeprecationWarning", re.I)
_STOPWORDS = frozenset({
    "controller", "service", "repository", "handler", "manager", "helper", "utils",
    "config", "client", "server", "request", "response", "dto", "model", "entity",
    "base", "test", "spec", "main", "init", "index", "app", "router", "api", "get", "set",
})


def _slug(val: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(val or "").casefold()).strip("-") or "core"


def _words(ident: str) -> list[str]:
    return [m.group(0).casefold() for part in str(ident or "").replace("-", "_").split("_") if part for m in _CAMEL_RE.finditer(part)]


def _jlist(items: list[str] | tuple[str, ...]) -> str:
    return json.dumps(list(dict.fromkeys(str(x) for x in items if str(x).strip())))


def _pfield(meta: dict[str, str], key: str) -> list[str]:
    raw = str(meta.get(key) or "").strip()
    if not raw:
        return []
    try:
        val = json.loads(raw)
        if isinstance(val, list):
            return [str(x).strip() for x in val if str(x).strip()]
    except ValueError:
        pass
    return [x.strip().strip("\"'") for x in raw.strip("[]").split(",") if x.strip()]


def ensure_git_excluded(project: Path) -> dict[str, Any]:
    """Exclude overlay & Brain paths via .git/info/exclude without dirtying tracked .gitignore."""
    project = Path(project)
    user_overlay.ensure_skeleton(user_overlay.project_overlay(project))
    tracked_gi = (project / ".git").exists() and subprocess.run(  # nosec B603 B607
        ["git", "ls-files", "--error-unmatch", ".gitignore"],
        cwd=str(project), capture_output=True, text=True, check=False,
    ).returncode == 0
    excl = consumer_mode.exclude_file(project)
    if tracked_gi and excl is not None:
        rel = user_overlay.overlay_rel(project).rstrip("/") + "/"
        cur = excl.read_text(encoding="utf-8") if excl.is_file() else ""
        add = [p for p in (rel, ".memory/", ".mempalace/", "graphify-out/", ".chaos-engine-state/") if p not in cur]
        if add:
            excl.parent.mkdir(parents=True, exist_ok=True)
            excl.write_text((cur.rstrip("\n") + "\n" if cur.strip() else "") + "\n".join(add) + "\n", encoding="utf-8")
        return {"mode": "git-info-exclude", "exclude_file": excl.as_posix(), "tracked_gitignore_untouched": True}
    user_overlay.apply_ignore(project)
    return {"mode": "overlay-ignore", "exclude_file": excl.as_posix() if excl else "", "tracked_gitignore_untouched": not tracked_gi}


def _discover_subprojects(project: Path) -> list[tuple[str, Path, str, str]]:
    project = Path(project)
    found: list[tuple[str, Path, str, str]] = []
    seen: set[Path] = set()

    def _desc(cdir: Path) -> str:
        for mf in ("package.json", "pyproject.toml", "Cargo.toml", "README.md"):
            p = cdir / mf
            if not p.is_file():
                continue
            try:
                raw = p.read_text(encoding="utf-8", errors="replace")[:4096]
                if mf == "package.json" and (d := str(json.loads(raw).get("description") or "").strip()):
                    return d
                if mf in {"pyproject.toml", "Cargo.toml"}:
                    doc = tomllib.loads(raw)
                    if d := str(((doc.get("project") or doc.get("package") or {}).get("description")) or "").strip():
                        return d
                if mf == "README.md":
                    for ln in raw.splitlines():
                        if (s := ln.strip()) and not s.startswith(("#", "!", "[", "<", "`")):
                            return s[:180]
            except (OSError, ValueError):
                continue
        return ""

    def _reg(rel: str, eco: str) -> None:
        clean = rel.strip().strip("/").replace("\\", "/")
        if not clean or clean == "." or clean.startswith("."):
            return
        cand = (project / clean).resolve()
        if cand.is_dir() and cand not in seen and project.resolve() in cand.parents and cand.name not in domain_vault._SKIP_SCAN_DIRS:
            seen.add(cand)
            found.append((_slug(cand.name), cand, eco, _desc(cand)))

    if (pj := project / "package.json").is_file():
        try:
            ws = json.loads(pj.read_text(encoding="utf-8")).get("workspaces")
            pats = ws.get("packages", []) if isinstance(ws, dict) else (ws if isinstance(ws, list) else [])
            for pat in pats:
                for m in sorted(project.glob(str(pat))):
                    if m.is_dir():
                        _reg(m.relative_to(project).as_posix(), "node-workspace")
        except (OSError, ValueError):
            pass
    if (pom := project / "pom.xml").is_file():
        try:
            for el in ET.fromstring(pom.read_text(encoding="utf-8", errors="replace")).iter():  # nosec B314
                if el.tag.endswith("module") and el.text:
                    _reg(el.text, "maven-module")
        except ET.ParseError:
            pass
    for gn in ("settings.gradle", "settings.gradle.kts"):
        if (gp := project / gn).is_file():
            for m in re.finditer(r"include\s*\(?([^)\n]+)\)?", gp.read_text(encoding="utf-8", errors="replace")):
                for tok in re.findall(r"['\"]([^'\"]+)['\"]", m.group(1)):
                    _reg(tok.strip(":").replace(":", "/"), "gradle-subproject")
    for tf, keys, eco in (
        ("pyproject.toml", ("tool", "uv", "workspace", "members"), "python-uv-workspace"),
        ("Cargo.toml", ("workspace", "members"), "cargo-workspace"),
    ):
        if (tp := project / tf).is_file():
            try:
                cur: Any = tomllib.loads(tp.read_text(encoding="utf-8"))
                for k in keys:
                    cur = (cur or {}).get(k) if isinstance(cur, dict) else None
                for pat in cur or []:
                    for m in sorted(project.glob(str(pat))):
                        if m.is_dir():
                            _reg(m.relative_to(project).as_posix(), eco)
            except (OSError, ValueError):
                pass
    if (gw := project / "go.work").is_file():
        for m in re.finditer(r"(?m)^\s*\.?/([A-Za-z0-9_./-]+)\s*$", gw.read_text(encoding="utf-8", errors="replace")):
            _reg(m.group(1), "go-work")
    for box in ("packages", "services", "modules", "apps", "libs", "subprojects", "domains"):
        if (bd := project / box).is_dir():
            for ch in sorted(bd.iterdir()):
                if ch.is_dir() and not ch.name.startswith("."):
                    _reg(ch.relative_to(project).as_posix(), f"{box}-module")
    for mf, eco in (("package.json", "node"), ("pom.xml", "maven"), ("pyproject.toml", "python"), ("go.mod", "go"), ("Cargo.toml", "rust")):
        for hit in sorted(project.glob(f"*/{mf}")):
            _reg(hit.parent.relative_to(project).as_posix(), eco)
    if not found:
        found.append((_slug(project.resolve().name), project.resolve(), "single-context", _desc(project)))
    return found


def _load_spec_overrides(project: Path) -> dict[str, dict[str, Any]]:
    sf = domain_vault._kb_wiki_dir(project) / "dsl" / "spec.json"
    if not sf.is_file():
        return {}
    try:
        items = (json.loads(sf.read_text(encoding="utf-8")) or {}).get("contexts")
        if isinstance(items, list):
            return {str(it["id"]): it for it in items if isinstance(it, dict) and it.get("id")}
    except (OSError, ValueError):
        pass
    return {}


def discover_contexts(project: Path) -> dict[str, Any]:
    """Domain-agnostic discovery of monorepo Bounded Contexts, code vocabulary, DSL verbs, and audiences."""
    project = Path(project).resolve()
    subs = _discover_subprojects(project)
    overrides = _load_spec_overrides(project)
    surfaces = domain_vault.extract_code_surfaces(project)

    seen: set[str] = set()
    norm_subs: list[tuple[str, Path, str, str, str]] = []
    for cid, cdir, eco, desc in subs:
        pref = "" if cdir == project else cdir.relative_to(project).as_posix()
        uid = cid if cid not in seen else _slug(pref.replace("/", "-"))
        seen.add(uid)
        norm_subs.append((uid, cdir, eco, pref, desc))

    contexts: list[dict[str, Any]] = []
    for uid, cdir, eco, pref, desc in norm_subs:
        def _owns(rel_p: str) -> bool:
            if not pref:
                return not any(op and (rel_p == op or rel_p.startswith(op + "/")) for _, _, _, op, _ in norm_subs if op)
            return rel_p == pref or rel_p.startswith(pref + "/")

        routes = [r for r in surfaces["routes"] if _owns(r["path"])]
        entities = [e for e in surfaces["entities"] if _owns(e["path"])]
        rules = [rl for rl in surfaces["rules"] if _owns(rl["path"])]
        tests = [t for t in surfaces["tests"] if _owns(t["path"])]

        vocab = [e["name"] for e in entities] + [
            seg for r in routes for seg in r["route"].strip("/").split("/")
            if seg and not seg.startswith(("{", ":", "<")) and seg.casefold() not in {"api", "v1", "v2"}
        ]
        verbs: list[str] = []
        upstream: set[str] = set()
        for fp in domain_vault._iter_product_files(cdir if pref else project):
            rf = fp.relative_to(project).as_posix()
            if not _owns(rf) or "test" in rf.casefold():
                continue
            try:
                src = fp.read_text(encoding="utf-8", errors="replace")[:32768]
            except OSError:
                continue
            for oid, _, _, op, _ in norm_subs:
                if oid != uid and op and re.search(rf"\b(?:import|from|require|use)\b[^\n]*\b{re.escape(op.split('/')[-1])}\b", src):
                    upstream.add(oid)
            for m in re.finditer(r"(?m)^\s*(?:export\s+)?(?:class|interface|type|enum|struct)\s+([A-Z][A-Za-z0-9_]+)", src):
                if not any(m.group(1).casefold().endswith(sw) for sw in ("controller", "service", "repository", "test", "config")):
                    vocab.append(m.group(1))
            for pat in (_FUNC_RE, _METH_RE):
                for fm in pat.finditer(src):
                    if not fm.group(1).startswith("_") and fm.group(1).casefold() not in _STOPWORDS:
                        verbs.append(fm.group(1))

        ov = overrides.get(uid, {})
        terms = list(dict.fromkeys([*(ov.get("ubiquitous_terms") or []), *vocab]))[:20] or [uid.replace("-", " ").title().replace(" ", "")]
        d_verbs = list(dict.fromkeys([*(ov.get("dsl_verbs") or []), *verbs]))[:15]
        dom_id = _slug(str(ov.get("domain_id") or f"{uid}-domain"))
        aud = str(ov.get("audience") or (
            f"API consumers and domain operators of `{uid}` ({', '.join(r['route'] for r in routes[:2])})"
            if routes else f"Domain callers and workflows consuming `{uid}` ({', '.join(terms[:3])})"
        ))
        topics = list(ov.get("syllabus_topics") or [
            f"Domain invariants, lifecycle rules, and standards governing `{uid}` ({', '.join(terms[:4])})",
            f"Edge-case failure modes, state transitions, and compliance constraints for {aud}",
            f"Fluent Business DSL abstractions & Anti-Corruption Layer boundaries isolating `{uid}`",
        ])
        scope = str(ov.get("scope_summary") or desc or (
            f"Bounded context `{uid}` (`{pref or '.'}`, {eco}) encapsulating {len(entities)} models, "
            f"{len(routes)} routes, {len(rules)} invariants, and {len(d_verbs)} business operations."
        ))
        contexts.append({
            "id": uid, "path": pref or ".", "ecosystem": eco, "domain_id": dom_id, "audience": aud,
            "syllabus_topics": topics, "scope_summary": scope, "ubiquitous_terms": terms, "dsl_verbs": d_verbs,
            "forbid_patterns": list(ov.get("forbid_patterns") or []), "consumer_globs": list(ov.get("consumer_globs") or []),
            "custom_avoid_aliases": list(ov.get("avoid_aliases") or []), "upstream_contexts": sorted(upstream),
            "routes": routes, "entities": entities, "rules": rules, "tests": tests,
        })

    all_terms = {c["id"]: c["ubiquitous_terms"] for c in contexts}
    for ctx in contexts:
        avoid = list(ctx["custom_avoid_aliases"])
        own = {t.casefold() for t in ctx["ubiquitous_terms"]}
        for oid, oterms in all_terms.items():
            if oid != ctx["id"] and oid not in ctx["upstream_contexts"]:
                avoid.extend(ot for ot in oterms[:3] if ot.casefold() not in own and len(ot) >= 4)
        ctx["avoid_aliases"] = list(dict.fromkeys(avoid))[:10]
    return {"project": project.as_posix(), "bounded_contexts": contexts, "total_contexts": len(contexts)}


def _okf_note(
    *, title: str, note_type: str, note_id: str, layer: str, tier: str, bounded_context: str,
    tier_l0: str, body: str, links: list[str], tags: list[str], sources: list[str],
    trust: str = "verified", lifecycle: str = "active", verified_by: str = "domain-layers",
    status: str = "verified-in-code", ubiquitous_terms: list[str] | None = None,
    avoid_aliases: list[str] | None = None, business_domains: list[str] | None = None,
    product_capabilities: list[str] | None = None, code_anchors: list[str] | None = None,
    superseded_by: str = "",
) -> str:
    safe_l0 = " ".join(str(tier_l0 or title).split()).replace('"', "'")
    safe_t = " ".join(str(title).split()).replace(":", " -")
    dlinks = list(dict.fromkeys([*links, "index", "traceability-matrix"]))
    if len(dlinks) < 2:
        dlinks.append("domain/glossary")
    fm = [
        "---", f"title: {safe_t}", f"type: {note_type}", f"id: {note_id}", f"layer: {layer}", f"tier: {tier}",
        f"bounded_context: {bounded_context}", f'tier_l0: "{safe_l0}"', f"trust: {trust}", f"lifecycle: {lifecycle}",
        f"tags: {_jlist(tags)}", f"sources: {_jlist(sources)}", f"updated_at: {date.today().isoformat()}",
        f"verified_by: {verified_by}", f"status: {status}", f"ubiquitous_terms: {_jlist(ubiquitous_terms or [])}",
        f"avoid_aliases: {_jlist(avoid_aliases or [])}", f"business_domains: {_jlist(business_domains or [])}",
        f"product_capabilities: {_jlist(product_capabilities or [])}", f"code_anchors: {_jlist(code_anchors or [])}",
    ]
    if superseded_by:
        fm.append(f"superseded_by: {superseded_by}")
    fm.append("---")
    return "\n".join(fm) + f"\n\n# {title}\n\n> **L0 Summary:** {safe_l0}\n\n{body.strip()}\n\n## Links\n\n" + " ".join(f"[[{l}]]" for l in dlinks) + "\n"


def build_product_kb(project: Path) -> dict[str, Any]:
    """Compile the OKF v0.3 L0 -> L1 -> L2 Product Knowledge tree."""
    project = Path(project).resolve()
    ensure_git_excluded(project)
    wiki = domain_vault._kb_wiki_dir(project)
    domain_vault.build_kb(project, write=True)
    contexts = discover_contexts(project)["bounded_contexts"]
    written: list[str] = []
    l1_links: list[str] = []
    l0_rows = [
        "| Bounded Context | Path | Target Audience | Models | Operations | Invariants | L1 Node |",
        "| :--- | :--- | :--- | :---: | :---: | :---: | :--- |",
    ]
    for ctx in contexts:
        cid, did = ctx["id"], ctx["domain_id"]
        l1_rel = f"product/l1-{cid}/overview"
        l1_links.append(l1_rel)
        l0_rows.append(f"| `{cid}` | `{ctx['path']}` | {ctx['audience']} | {len(ctx['entities'])} | {len(ctx['routes']) + len(ctx['dsl_verbs'])} | {len(ctx['rules'])} | [[{l1_rel}]] |")
        buckets: dict[str, list[dict[str, str]]] = {}
        for rt in ctx["routes"]:
            segs = [p for p in rt["route"].strip("/").split("/") if p and p.casefold() not in {"api", "v1", "v2"}]
            buckets.setdefault(_slug(segs[0]) if segs else "core-flow", []).append(rt)
        if not buckets:
            buckets["domain-operations"] = []

        l2_rels: list[str] = []
        anchors = [f"{e['path']}::{e['name']}" for e in ctx["entities"][:10]]
        for cslug, croutes in sorted(buckets.items()):
            l2_rel = f"product/l2-{cid}/{cslug}"
            l2_rels.append(l2_rel)
            rlines = [f"- Route `{r['route']}` (`{r['path']}:{r['line']}`)" for r in croutes[:12]] or [
                f"- DSL operations: {', '.join(f'`{v}()`' for v in ctx['dsl_verbs'][:10]) or 'internal module'}"
            ]
            elines = [f"- Model **{e['name']}** (`{e['path']}:{e['line']}`)" for e in ctx["entities"][:10]] or ["- Context vocabulary types."]
            ilines = [f"- Invariant `{rl['expr']}` (`{rl['path']}:{rl['line']}`)" for rl in ctx["rules"][:10]] or ["- Structural DSL contract."]
            tlines = [f"- Test `{t['name']}` (`{t['path']}:{t['line']}`)" for t in ctx["tests"][:10]] or ["- Pending test anchor."]
            body = (
                f"**Target Audience:** {ctx['audience']}\n\n### Entrypoints & Operations\n\n" + "\n".join(rlines)
                + "\n\n### Domain Models\n\n" + "\n".join(elines) + "\n\n### Invariants\n\n" + "\n".join(ilines)
                + "\n\n### Tests\n\n" + "\n".join(tlines)
            )
            domain_vault._atomic_write(wiki / f"{l2_rel}.md", _okf_note(
                title=f"Product L2 - {cid} / {cslug}", note_type="capability", note_id=f"prod.{cid}.{cslug}",
                layer="product", tier="L2", bounded_context=cid,
                tier_l0=f"Implemented capability `{cslug}` in `{cid}` serving {ctx['audience']}.",
                body=body, links=["product/l0-product-map", l1_rel], tags=["product-kb", "tier-l2", cid, did],
                sources=[ctx["path"]], ubiquitous_terms=ctx["ubiquitous_terms"][:10], avoid_aliases=ctx["avoid_aliases"][:8],
                business_domains=[f"business/l1-{did}/overview"], product_capabilities=[l2_rel], code_anchors=anchors[:6],
            ))
            written.append(f"{l2_rel}.md")

        l1_body = (
            f"{ctx['scope_summary']}\n\n- **Target Audience:** {ctx['audience']}\n- **Business Domain:** `{did}`\n"
            f"- **Canonical Terms:** {', '.join(f'`{t}`' for t in ctx['ubiquitous_terms'][:12])}\n"
            f"- **DSL Operations:** {', '.join(f'`{v}()`' for v in ctx['dsl_verbs'][:10]) or 'scaffold via `tool.py kb init-dsl`'}\n"
            f"- **Avoid Aliases:** {', '.join(f'`{a}`' for a in ctx['avoid_aliases'][:8]) or 'none'}\n\n## L2 Capabilities\n\n"
            + "\n".join(f"- [[{r}]]" for r in l2_rels)
        )
        domain_vault._atomic_write(wiki / f"{l1_rel}.md", _okf_note(
            title=f"Product L1 - Bounded Context {cid}", note_type="domain", note_id=f"prod.{cid}",
            layer="product", tier="L1", bounded_context=cid, tier_l0=ctx["scope_summary"],
            body=l1_body, links=["product/l0-product-map", *l2_rels], tags=["product-kb", "tier-l1", cid, did],
            sources=[ctx["path"]], ubiquitous_terms=ctx["ubiquitous_terms"][:12], avoid_aliases=ctx["avoid_aliases"][:8],
            business_domains=[f"business/l1-{did}/overview"], product_capabilities=l2_rels, code_anchors=anchors,
        ))
        written.append(f"{l1_rel}.md")

    domain_vault._atomic_write(wiki / "product" / "l0-product-map.md", _okf_note(
        title=f"Product L0 - {project.name} Product Map", note_type="domain", note_id="prod.l0.map",
        layer="product", tier="L0", bounded_context="monorepo",
        tier_l0=f"Executive L0 product map across {len(contexts)} Bounded Context(s) in `{project.name}`.",
        body="## Subprojects & Bounded Contexts\n\n" + "\n".join(l0_rows),
        links=l1_links or ["domain/glossary"], tags=["product-kb", "tier-l0"], sources=["code-surface-scan"],
        product_capabilities=l1_links,
    ))
    written.append("product/l0-product-map.md")
    domain_vault.rebuild_index(project, sync=False, wiki_dir=wiki)
    return {"kb_root": wiki.as_posix(), "contexts": len(contexts), "written": written}


def _git_commits(project: Path) -> list[dict[str, Any]]:
    if not (Path(project) / ".git").exists():
        return []
    res = subprocess.run(  # nosec B603 B607
        ["git", "log", "-n", "200", "--name-only", "--pretty=format:__C__|%H|%ct|%s"],
        cwd=str(project), capture_output=True, text=True, timeout=15, check=False,
    )
    if res.returncode != 0:
        return []
    out: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    for ln in res.stdout.splitlines():
        if ln.startswith("__C__|"):
            p = ln.split("|", 3)
            cur = {"sha": p[1], "ts": int(p[2] or 0), "subject": p[3] if len(p) > 3 else "", "files": []}
            out.append(cur)
        elif cur is not None and ln.strip():
            cur["files"].append(ln.strip())
    return out


def _iso_ts(val: str) -> int:
    if not (t := str(val or "").strip()):
        return 0
    try:
        dt = datetime.fromisoformat(t.replace("Z", "+00:00"))
        return int((dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).timestamp())
    except ValueError:
        return 0


def reconcile_truth(project: Path) -> dict[str, Any]:
    """Deterministic 6-state Code-vs-Tracker truth reconciler and Bidirectional RTM compiler."""
    project = Path(project).resolve()
    overlay = user_overlay.project_overlay(project)
    wiki = domain_vault._kb_wiki_dir(project)
    contexts = discover_contexts(project)["bounded_contexts"]
    surfaces = domain_vault.extract_code_surfaces(project)
    commits = _git_commits(project)
    depr_paths = {
        fp.relative_to(project).as_posix() for fp in domain_vault._iter_product_files(project)
        if _DEPR_RE.search(fp.read_text(encoding="utf-8", errors="replace")[:32768])
    }
    intake_dir = overlay / "raw" / "intake"
    intake_docs = []
    if intake_dir.is_dir():
        for jp in sorted(intake_dir.glob("*.json")):
            try:
                doc = json.loads(jp.read_text(encoding="utf-8"))
                if isinstance(doc, dict) and isinstance(doc.get("item"), dict):
                    intake_docs.append((jp, doc))
            except (OSError, ValueError):
                continue

    records: list[dict[str, Any]] = []
    matched_paths: set[str] = set()
    stop = {"deliver", "verified", "behavior", "for", "the", "and", "with", "from", "into", "that", "this", "must", "should", "when", "then", "given"}

    for jp, rdoc in intake_docs:
        it = rdoc["item"]
        rid, title, desc = str(it.get("id") or jp.stem), str(it.get("title") or jp.stem), str(it.get("description") or "")
        st_fold = str(it.get("status") or "open").casefold()
        lbs = {str(x).casefold() for x in (it.get("labels") or [])}
        closed = any(k in st_fold for k in ("closed", "done", "resolved", "merged", "complete"))
        depr_t = any(k in st_fold for k in ("wontfix", "deprecated", "obsolete", "rejected")) or bool(lbs & {"deprecated", "wontfix", "obsolete", "superseded"})
        raw_p = rdoc.get("raw") if isinstance(rdoc.get("raw"), dict) else {}
        spec_ts = _iso_ts(str(raw_p.get("updated_at") or raw_p.get("updatedAt") or ((raw_p.get("fields") or {}).get("updated") if isinstance(raw_p.get("fields"), dict) else "") or rdoc.get("hydratedAt") or ""))
        toks = {t for t in re.findall(r"[a-z0-9]{3,}", f"{title} {desc}".casefold()) if t not in stop}

        chits: list[str] = []
        hpaths: set[str] = set()
        for ent in surfaces["entities"]:
            if ent["name"].casefold() in toks or any(w in toks for w in _words(ent["name"])):
                chits.append(f"{ent['path']}::{ent['name']}")
                hpaths.add(ent["path"])
        for rt in surfaces["routes"]:
            if {w for w in re.findall(r"[a-z0-9]{3,}", rt["route"].casefold()) if w != "api"} & toks:
                chits.append(f"{rt['path']}:{rt['line']}")
                hpaths.add(rt["path"])
        for rl in surfaces["rules"]:
            if len({w for w in re.findall(r"[a-z0-9]{4,}", rl["expr"].casefold())} & toks) >= 2:
                chits.append(f"{rl['path']}:{rl['line']}")
                hpaths.add(rl["path"])
        thits = [f"{t['path']}::{t['name']}" for t in surfaces["tests"] if any(tk in t["name"].casefold() for tk in toks)][:5]

        rnum = rid.split("-")[-1]
        sup_re = re.compile(rf"\b(?:supersede[sd]?|replace[sd]?|obsolete[sd]?)\b[^,;]*?(?:{re.escape(rid)}|#{re.escape(rnum)})\b", re.I)
        exp_c = [c for c in commits if (rid.casefold() in c["subject"].casefold() or f"#{rnum}" in c["subject"].casefold()) and not sup_re.search(c["subject"])]
        for c in exp_c:
            for fp in c["files"]:
                if (project / fp).is_file():
                    hpaths.add(fp)
                    chits.append(fp)
        sup_c = [
            c for c in commits
            if spec_ts > 0 and c["ts"] > spec_ts and c not in exp_c and (
                bool(sup_re.search(c["subject"]))
                or (any(fp in hpaths for fp in c["files"]) and any(k in c["subject"].casefold() for k in ("supersede", "replace", "refactor", "breaking", "v2", "migrate")))
            )
        ]
        chits = list(dict.fromkeys(chits))[:6]
        matched_paths.update(hpaths)
        mctx = next((c["id"] for c in contexts if (c["path"] != "." and any(hp == c["path"] or hp.startswith(c["path"] + "/") for hp in hpaths)) or any(t.casefold() in toks for t in c["ubiquitous_terms"])), contexts[0]["id"])

        acs = it.get("acceptance_criteria") or []
        if depr_t or (hpaths and hpaths.issubset(depr_paths)):
            state, sot, conf = "deprecated", "code+tracker", ("EXTRACTED" if exp_c or hpaths else "INFERRED")
        elif closed and sup_c and hpaths:
            state, sot, conf = "superseded-by-code", "code+git-history", "EXTRACTED"
        elif chits and thits and (closed or len(acs) <= 1 or exp_c):
            state, sot, conf = "implemented", "code", ("EXTRACTED" if exp_c else "INFERRED")
        elif chits and not closed:
            state, sot, conf = "partial-divergent", "code(baseline)+tracker(delta)", ("EXTRACTED" if thits else "AMBIGUOUS")
        elif chits and closed:
            state, sot, conf = "implemented", "code", "INFERRED"
        else:
            state, sot, conf = "planned-unimplemented", "tracker", "EXTRACTED"

        cobj = next((c for c in contexts if c["id"] == mctx), contexts[0])
        rslug = jp.stem
        records.append({
            "requirement_id": rid, "requirement_note": f"requirements/{rslug}", "title": title,
            "bounded_context": mctx, "business_domain": f"business/l1-{cobj['domain_id']}/overview",
            "product_node": f"product/l1-{mctx}/overview", "dsl_node": f"dsl/{mctx}-rules.dsl",
            "status": state, "authoritative_sot": sot, "confidence": conf, "code_anchors": chits,
            "tests": thits, "open_questions": list(it.get("open_questions") or []),
            "superseding_commit": sup_c[0]["sha"][:12] if sup_c else "",
        })
        if (rmd := wiki / "requirements" / f"{rslug}.md").is_file():
            domain_vault._atomic_write(rmd, _okf_note(
                title=f"{rid} - {title}", note_type="requirement", note_id=f"req.{_slug(rid)}",
                layer="product", tier="L2", bounded_context=mctx, tier_l0=f"[{state}] {title} (SoT: {sot}).",
                body=f"- **State:** `{state}` (`{conf}`)\n- **SoT:** `{sot}`\n- **Code:** {', '.join(f'`{a}`' for a in chits) or 'planned delta'}\n\n## Acceptance Criteria\n\n" + ("\n".join(f"- **{a['id']}**: {a['text']}" for a in acs) or f"- {title}"),
                links=[f"product/l1-{mctx}/overview", "traceability-matrix"], tags=["requirement", state, mctx],
                sources=[f"raw/intake/{jp.name}", str(it.get("url") or rid)], trust="verified" if conf == "EXTRACTED" else "quarantined",
                lifecycle="planned" if state == "planned-unimplemented" else ("deprecated" if state == "deprecated" else "active"),
                status=state, business_domains=[f"business/l1-{cobj['domain_id']}/overview"],
                product_capabilities=[f"product/l1-{mctx}/overview"], code_anchors=chits,
                superseded_by=sup_c[0]["sha"][:12] if state == "superseded-by-code" and sup_c else "",
            ))

    for ent in surfaces["entities"]:
        if ent["path"] not in matched_paths:
            mctx = next((c["id"] for c in contexts if c["path"] != "." and ent["path"].startswith(c["path"] + "/")), contexts[0]["id"])
            cobj = next((c for c in contexts if c["id"] == mctx), contexts[0])
            st = "deprecated" if ent["path"] in depr_paths else ("orphaned-code" if intake_docs else "implemented")
            th = next((f"{t['path']}::{t['name']}" for t in surfaces["tests"] if ent["name"].casefold() in t["name"].casefold()), "")
            records.append({
                "requirement_id": f"CODE-{ent['name']}", "requirement_note": "domain/glossary",
                "title": f"Code-anchored entity {ent['name']}", "bounded_context": mctx,
                "business_domain": f"business/l1-{cobj['domain_id']}/overview", "product_node": f"product/l1-{mctx}/overview",
                "dsl_node": f"dsl/{mctx}-rules.dsl", "status": st, "authoritative_sot": "code", "confidence": "EXTRACTED",
                "code_anchors": [f"{ent['path']}::{ent['name']}"], "tests": [th] if th else [], "open_questions": [], "superseding_commit": "",
            })

    counts = {st: sum(1 for r in records if r["status"] == st) for st in RECONCILIATION_STATES}
    domain_vault._atomic_write(wiki / "traceability-matrix.json", json.dumps({
        "schemaVersion": 1, "generatedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "counts": counts, "records": records,
    }, indent=2, sort_keys=True) + "\n")

    rows = ["| ID | Status | SoT | Confidence | Business | Product | DSL | Code | Test |", "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |"]
    for r in records[:80]:
        dcell = f"[[{r['dsl_node']}]]" if (wiki / f"{r['dsl_node']}.md").is_file() else f"`{r['dsl_node']}`"
        rows.append(f"| [[{r['requirement_note']}|{r['requirement_id']}]] | `{r['status']}` | `{r['authoritative_sot']}` | `{r['confidence']}` | [[{r['business_domain']}]] | [[{r['product_node']}]] | {dcell} | `{r['code_anchors'][0]}` " if r["code_anchors"] else f"| [[{r['requirement_note']}|{r['requirement_id']}]] | `{r['status']}` | `{r['authoritative_sot']}` | `{r['confidence']}` | [[{r['business_domain']}]] | [[{r['product_node']}]] | {dcell} | *(planned)* " + f"| `{r['tests'][0]}` |" if r["tests"] else "")
    # Clean uniform row formatting:
    rows = ["| ID | Status | SoT | Confidence | Business | Product | DSL | Code | Test |", "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |"]
    for r in records[:80]:
        dcell = f"[[{r['dsl_node']}]]" if (wiki / f"{r['dsl_node']}.md").is_file() else f"`{r['dsl_node']}`"
        ccell = f"`{r['code_anchors'][0]}`" if r["code_anchors"] else "*(planned)*"
        tcell = f"`{r['tests'][0]}`" if r["tests"] else "-"
        rows.append(f"| [[{r['requirement_note']}|{r['requirement_id']}]] | `{r['status']}` | `{r['authoritative_sot']}` | `{r['confidence']}` | [[{r['business_domain']}]] | [[{r['product_node']}]] | {dcell} | {ccell} | {tcell} |")
    if len(rows) == 2:
        rows.append("| `BOOT-001` | `implemented` | `code` | `EXTRACTED` | [[domain/glossary]] | [[product/l0-product-map]] | - | - | - |")

    domain_vault._atomic_write(wiki / "traceability-matrix.md", _okf_note(
        title="Bidirectional Business-Product-DSL-Code Traceability Matrix", note_type="domain", note_id="rtm.bidirectional",
        layer="product", tier="L0", bounded_context="monorepo",
        tier_l0=f"6-state bidirectional traceability matrix across {len(records)} record(s).",
        body="## Census\n\n" + "\n".join(f"- `{s}`: **{counts[s]}**" for s in RECONCILIATION_STATES) + "\n\n## Matrix\n\n" + "\n".join(rows),
        links=["product/l0-product-map", "domain/glossary"], tags=["business-kb", "traceability-matrix"], sources=["code-surface-scan"],
    ))
    domain_vault.rebuild_index(project, sync=False, wiki_dir=wiki)
    return {"matrix_md": (wiki / "traceability-matrix.md").as_posix(), "counts": counts, "total_records": len(records)}




def __getattr__(name: str) -> Any:
    """Lazy re-export of Stage 3/6/7 DSL, store-bridge, skill, BAU, and eval entrypoints."""
    from runtime import domain_dsl
    if hasattr(domain_dsl, name):
        return getattr(domain_dsl, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
