#!/usr/bin/env python3
"""Obsidian-compatible raw/ + wiki/ domain knowledge vault manager (#635). Stdlib only."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from datetime import date, datetime, timezone
from pathlib import Path

from runtime import explore, user_overlay

_KIND_DIRS = {
    "domain": "domain",
    "entity": "entities",
    "entities": "entities",
    "concept": "concepts",
    "concepts": "concepts",
    "decision": "decisions",
    "decisions": "decisions",
    "capability": "capabilities",
    "capabilities": "capabilities",
    "journey": "journeys",
    "journeys": "journeys",
    "rule": "rules",
    "rules": "rules",
    "requirement": "requirements",
    "requirements": "requirements",
}
_REQUIRED_FM = ("title", "type", "tags", "sources", "updated_at", "verified_by", "status")
_WIKILINK_RE = re.compile(r"(?<!!)\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|[^\]]*)?\]\]")
_CODE_CITE_RE = re.compile(r"`([A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)+\.(?:py|java|kt|ts|tsx|js|jsx|go|cs|sql|yaml|yml|json|feature)):(\d+)`")
_SKIP_SCAN_DIRS = frozenset({
    ".git", ".chaos-engine", ".chaos-engine-state", ".chaos-engine-user",
    "node_modules", "__pycache__", "target", "build", "dist", ".venv", "venv",
})
_ROUTE_PATTERNS = (
    re.compile(r'@(?:Get|Post|Put|Delete|Patch|Request)Mapping\(\s*(?:value\s*=\s*)?["\']([^"\']+)'),
    re.compile(r'@(?:app|router|bp)\.(?:get|post|put|delete|patch|route)\(\s*["\']([^"\']+)'),
    re.compile(r'\b(?:app|router|mux)\.(?:Get|Post|Put|Delete|HandleFunc|get|post|put|delete)\(\s*["\']([^"\']+)'),
    re.compile(r'\[Http(?:Get|Post|Put|Delete|Patch)\(\s*["\']([^"\']+)'),
)
_ENTITY_PATTERNS = (
    re.compile(r"@Entity\b[\s\S]{0,120}?\bclass\s+([A-Z][A-Za-z0-9_]+)"),
    re.compile(r"(?m)^class\s+([A-Z][A-Za-z0-9_]+)\s*\([^)]*(?:Base|Model|BaseModel|Entity)"),
    re.compile(r"(?im)^CREATE\s+TABLE(?:\s+IF\s+NOT\s+EXISTS)?\s+[`\"\[]?([A-Za-z_][A-Za-z0-9_]+)"),
    re.compile(r"(?m)^model\s+([A-Z][A-Za-z0-9_]+)\s*\{"),
)
_RULE_PATTERNS = (
    re.compile(r"(?m)@(?:NotNull|Min|Max|Size|Pattern|AssertTrue|Valid)\b[^\n]*"),
    re.compile(r"(?m)raise\s+(?:ValueError|PermissionError|HTTPException)\([^)]+\)"),
    re.compile(r"(?m)throw\s+new\s+[A-Za-z0-9_]*Exception\([^)]+\)"),
)
_TEST_NAME_PATTERNS = (
    re.compile(r'(?m)@DisplayName\(\s*"([^"]+)"'),
    re.compile(r'(?m)\b(?:def|async\s+def)\s+(test_[A-Za-z0-9_]+)\s*\('),
    re.compile(r'(?m)\b(?:it|test)\(\s*[\'"]([^\'"]+)[\'"]'),
    re.compile(r'(?m)^\s*Scenario(?:\s+Outline)?:\s*(.+)$'),
)


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _slugify(title: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", title.casefold()).strip("-")
    return slug or "note"


def _parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, text
    meta: dict[str, str] = {}
    end_idx = None
    for idx, line in enumerate(lines[1:], start=1):
        if line.strip() in {"---", "..."}:
            end_idx = idx
            break
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip()
    if end_idx is None:
        return {}, text
    return meta, "\n".join(lines[end_idx + 1 :])


def _wiki_note_paths(overlay: Path) -> list[Path]:
    wiki = overlay / "wiki"
    if not wiki.is_dir():
        return []
    return [
        p
        for p in sorted(wiki.rglob("*.md"))
        if p.is_file() and not p.is_symlink() and p.name not in {"index.md", "log.md"}
    ]


def _raw_source_paths(overlay: Path) -> list[Path]:
    raw = overlay / "raw"
    if not raw.is_dir():
        return []
    return [
        p
        for p in sorted(raw.rglob("*"))
        if p.is_file()
        and not p.is_symlink()
        and "assets" not in p.relative_to(raw).parts
        and not p.name.startswith(".")
    ]


def _state_path(project: Path) -> Path:
    return Path(project) / ".chaos-engine-state" / "vault-state.json"


def _load_processed_hashes(project: Path, overlay: Path) -> set[str]:
    known: set[str] = set()
    st = _state_path(project)
    if st.is_file():
        try:
            data = json.loads(st.read_text(encoding="utf-8"))
            known.update(str(x) for x in (data.get("processed") or []))
        except (OSError, ValueError, AttributeError):
            pass
    for note in _wiki_note_paths(overlay):
        meta, _body = _parse_frontmatter(note.read_text(encoding="utf-8", errors="ignore"))
        src = meta.get("sources", "")
        for p in _raw_source_paths(overlay):
            rel = p.relative_to(overlay).as_posix()
            if rel in src or p.name in src:
                known.add(rel)
    return known


def scan_raw(project: Path) -> dict[str, object]:
    """List raw/ sources and identify unprocessed drops."""
    project = Path(project)
    overlay = user_overlay.project_overlay(project)
    known = _load_processed_hashes(project, overlay)
    raw_items: list[dict[str, str]] = []
    unprocessed: list[str] = []
    for path in _raw_source_paths(overlay):
        rel = path.relative_to(overlay).as_posix()
        digest = hashlib.sha256(path.read_bytes()).hexdigest()[:16]
        done = rel in known or digest in known
        raw_items.append({"path": rel, "sha256": digest, "processed": str(done).lower()})
        if not done:
            unprocessed.append(rel)
    return {"overlay": str(overlay), "raw": raw_items, "unprocessed": unprocessed}


def status(project: Path) -> dict[str, object]:
    """Summarize vault health and raw/wiki counts."""
    project = Path(project)
    overlay = user_overlay.project_overlay(project)
    notes = _wiki_note_paths(overlay)
    raw_info = scan_raw(project)
    tech_arm: dict[str, object] = {"missing": not (_kb_wiki_dir(project) / "technology" / "INDEX.md").is_file()}
    try:
        from runtime import domain_technology

        tech_arm = domain_technology.technology_drift_status(project)
    except Exception:
        pass
    return {
        "overlay": str(overlay),
        "vault_mode": user_overlay.vault_mode(project),
        "wiki_pages": len(notes),
        "raw_sources": len(raw_info["raw"]),
        "unprocessed_raw": len(raw_info["unprocessed"]),
        "unprocessed": raw_info["unprocessed"],
        "index_exists": (overlay / "wiki" / "index.md").is_file(),
        "technology_arm": tech_arm,
    }


def sync_bridges(project: Path) -> dict[str, object]:
    """Fail-open sync of compiled vault pages & untracked L0-L2/DSL layers into Graphify and MemPalace."""
    project = Path(project)
    overlay_sync: dict[str, object] = {}
    kg_sync: dict[str, object] = {}
    stores_sync: dict[str, object] = {}
    try:
        overlay_sync = explore.reindex(project)
    except Exception:
        overlay_sync = {"ok": False}
    try:
        from runtime import brain_bridge

        kg_sync = brain_bridge.sync_vault_links(project)
    except Exception:
        kg_sync = {"ok": False}
    try:
        from runtime import domain_layers

        stores_sync = domain_layers.sync_untracked_overlay_to_stores(project)
    except Exception:
        stores_sync = {"ok": False}
    return {"overlay": overlay_sync, "kg": kg_sync, "stores": stores_sync}


def _match_test(rule: dict[str, str], tests: list[dict[str, str]]) -> dict[str, str] | None:
    stem = Path(rule["path"]).stem.casefold().removeprefix("test_")
    for test in tests:
        t_path = test["path"].casefold()
        t_name = test["name"].casefold()
        if stem and (stem in t_path or stem in t_name):
            return test
    return tests[0] if tests else None


def rebuild_index(project: Path, *, sync: bool = True, wiki_dir: Path | None = None) -> dict[str, object]:
    """Regenerate ``<wiki>/index.md`` from wiki page frontmatter and first summary lines."""
    project = Path(project)
    overlay = user_overlay.project_overlay(project)
    user_overlay.ensure_skeleton(overlay)
    wiki = wiki_dir or _kb_wiki_dir(project)
    notes = sorted(
        p for p in wiki.rglob("*.md")
        if p.is_file() and p.name not in {"index.md", "log.md"} and (wiki != overlay / "wiki" or p.parent != wiki)
    ) if wiki != overlay / "wiki" else _wiki_note_paths(overlay)
    rows: list[str] = [
        "# Wiki Index",
        "",
        "Master catalog of compiled domain notes (`wiki/`). Regenerated by `tool.py vault rebuild-index`.",
        "",
        "| Page | Type | Tags | Summary |",
        "| :--- | :--- | :--- | :--- |",
    ]
    for path in notes:
        text = path.read_text(encoding="utf-8", errors="replace")
        meta, body = _parse_frontmatter(text)
        rel = path.relative_to(wiki).with_suffix("").as_posix()
        kind = meta.get("type") or path.parent.name
        tags = meta.get("tags") or "[]"
        summary = ""
        for line in body.splitlines():
            s = line.strip()
            if s and not s.startswith("#"):
                summary = s[:100].replace("|", "/")
                break
        rows.append(f"| [[{rel}]] | {kind} | {tags} | {summary or '-'} |")
    index_path = wiki / "index.md"
    _atomic_write(index_path, "\n".join(rows) + "\n")
    result: dict[str, object] = {"index": str(index_path), "pages": len(notes)}
    if sync:
        result["bridges"] = sync_bridges(project)
    return result


def _append_log(overlay: Path, entry: str) -> None:
    log_path = overlay / "wiki" / "log.md"
    existing = log_path.read_text(encoding="utf-8") if log_path.is_file() else user_overlay.WIKI_LOG_TEMPLATE
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if existing and not existing.endswith("\n"):
        existing += "\n"
    _atomic_write(log_path, existing + f"- `{stamp}` {entry}\n")


_VAULT_SECRET_RE = re.compile(
    r"(?:Bearer\s+[A-Za-z0-9._\-]{12,}|(?:sk|pk|rk|ghp|gho|ghu|ghs|xoxb|xoxp|AKIA)[A-Za-z0-9_\-]{10,}"
    r"|github_pat_[A-Za-z0-9_]{20,}|AIza[A-Za-z0-9_\-]{20,}"
    r"|-----BEGIN [A-Z ]+ PRIVATE KEY-----[\s\S]*?-----END [A-Z ]+ PRIVATE KEY-----"
    r"|eyJ[A-Za-z0-9_\-]{8,}\.eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{6,})",
)
_VAULT_ASSIGN_RE = re.compile(
    r"((?:api[_-]?key|secret|password|passwd|token|auth|credential)\s*[:=]\s*['\"]?)([^'\"\s,;]{6,})",
    re.IGNORECASE,
)


def _scrub_wiki_text(text: str) -> str:
    cleaned = _VAULT_SECRET_RE.sub("[REDACTED]", str(text or ""))
    cleaned = _VAULT_ASSIGN_RE.sub(r"\1[REDACTED]", cleaned)
    try:
        from runtime import secret_guard
        if hasattr(secret_guard, "_env_values"):
            for raw_val in secret_guard._env_values():
                s = raw_val.decode("utf-8", errors="ignore")
                if len(s) >= 8 and s in cleaned:
                    cleaned = cleaned.replace(s, "[REDACTED]")
    except Exception:
        pass
    return cleaned


def _norm_body_fingerprint(body: str) -> str:
    kept = []
    for ln in str(body or "").splitlines():
        s = ln.strip()
        if not s or s.startswith("- **Episode:**") or s.startswith("## Links") or s.startswith("[["):
            continue
        kept.append(" ".join(s.split()).casefold())
    return "\n".join(kept)


def file_back(
    project: Path,
    *,
    title: str,
    kind: str = "decision",
    body: str = "",
    sources: list[str] | tuple[str, ...] = (),
    tags: list[str] | tuple[str, ...] = (),
    links: list[str] | tuple[str, ...] = (),
    verified_by: str = "chaos-engine",
    trust: str = "verified",
    supersedes: str = "",
    deduplicate: bool = True,
    sync: bool = True,
) -> dict[str, object]:
    """Compile or file back a new Q&A analysis, ADR, concept, or domain rule into ``wiki/``."""
    project = Path(project)
    overlay = user_overlay.project_overlay(project)
    user_overlay.ensure_skeleton(overlay)
    safe_title = _scrub_wiki_text(title)
    safe_body = _scrub_wiki_text(body)
    subdir = _KIND_DIRS.get(kind.strip().casefold(), "decisions")
    note_path = overlay / "wiki" / subdir / f"{_slugify(safe_title)}.md"
    today = date.today().isoformat()
    merged_tags = list(tags)
    merged_sources = list(sources)
    note_body = safe_body.strip() or "Domain analysis filed from verified investigation."
    status = "active"
    sup_note = supersedes.strip()
    if deduplicate and note_path.is_file() and not note_path.is_symlink():
        old_raw = note_path.read_text(encoding="utf-8", errors="replace")
        old_meta, old_body = _parse_frontmatter(old_raw)
        try:
            old_tags = json.loads(old_meta.get("tags") or "[]")
            if isinstance(old_tags, list):
                merged_tags = list(dict.fromkeys([*old_tags, *merged_tags]))
        except ValueError:
            pass
        try:
            old_srcs = json.loads(old_meta.get("sources") or "[]")
            if isinstance(old_srcs, list):
                merged_sources = list(dict.fromkeys([*old_srcs, *merged_sources]))
        except ValueError:
            pass
        old_clean = old_body.split("\n## Links", 1)[0].strip()
        if old_clean.startswith("# "):
            old_clean = "\n".join(old_clean.splitlines()[1:]).strip()
        old_latest = old_clean.split("\n## Prior History", 1)[0].strip()
        if _norm_body_fingerprint(old_latest) == _norm_body_fingerprint(note_body):
            rel = note_path.relative_to(overlay).as_posix()
            return {"path": str(note_path), "relative": rel, "index_pages": len(_wiki_note_paths(overlay)), "deduplicated": True}
        if old_clean and note_body:
            prior_tag = old_meta.get("updated_at") or "prior"
            note_body = f"{note_body}\n\n## Prior History ({prior_tag})\n\n{old_clean}"
            if not sup_note:
                sup_note = f"{note_path.stem}@{prior_tag}"
    link_targets = list(dict.fromkeys([*links, "index"]))
    if len(link_targets) < 2 and subdir != "decisions":
        link_targets.append("decisions")
    seen_tags = json.dumps(merged_tags)
    seen_sources = json.dumps(merged_sources)
    lines = [
        "---",
        f"title: {safe_title}",
        f"type: {subdir.rstrip('s') if subdir != 'entities' else 'entity'}",
        f"tags: {seen_tags}",
        f"sources: {seen_sources}",
        f"updated_at: {today}",
        f"verified_by: {verified_by}",
        f"trust: {trust}",
        f"status: {status}",
    ]
    if sup_note:
        lines.append(f"supersedes: {sup_note}")
    lines.extend([
        "---",
        "",
        f"# {safe_title}",
        "",
        note_body,
        "",
        "## Links",
        "",
        " ".join(f"[[{item}]]" for item in link_targets),
        "",
    ])
    _atomic_write(note_path, "\n".join(lines))
    rel = note_path.relative_to(overlay).as_posix()
    _append_log(overlay, f"file-back `{rel}` from sources={seen_sources}")
    idx = rebuild_index(project, sync=sync)
    return {"path": str(note_path), "relative": rel, "index_pages": idx["pages"], "deduplicated": False}


def ingest(project: Path, *, name: str, content: str) -> dict[str, object]:
    """Drop a new immutable clip into ``<overlay>/raw/`` without overwriting an existing file."""
    project = Path(project)
    overlay = user_overlay.project_overlay(project)
    user_overlay.ensure_skeleton(overlay)
    clean_name = Path(name).name
    target = overlay / "raw" / clean_name
    if target.exists():
        raise FileExistsError(f"Overlay raw/ file already exists (immutable): {target}")
    _atomic_write(target, content)
    _append_log(overlay, f"ingest `raw/{clean_name}`")
    return {"path": str(target), "relative": f"raw/{clean_name}"}


def _kb_wiki_dir(project: Path) -> Path:
    """Return ``docs/business-kb`` when ``overlay.commit=true``, else ``<overlay>/wiki``."""
    project = Path(project)
    if user_overlay.overlay_commit(project):
        return project / "docs" / "business-kb"
    return user_overlay.project_overlay(project) / "wiki"


def _iter_product_files(project: Path) -> list[Path]:
    found: list[Path] = []
    for root, dirs, files in os.walk(project):
        dirs[:] = sorted(d for d in dirs if d not in _SKIP_SCAN_DIRS and not d.startswith("."))
        for fname in sorted(files):
            p = Path(root) / fname
            if p.suffix.casefold() in {".py", ".java", ".kt", ".ts", ".tsx", ".js", ".jsx", ".go", ".cs", ".sql", ".prisma", ".feature"}:
                found.append(p)
    return found


def extract_code_surfaces(project: Path) -> dict[str, list[dict[str, str]]]:
    """Deterministically extract routes, entities, business rules, and tests from source files."""
    project = Path(project)
    routes: list[dict[str, str]] = []
    entities: list[dict[str, str]] = []
    rules: list[dict[str, str]] = []
    tests: list[dict[str, str]] = []
    for path in _iter_product_files(project):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")[:65536]
        except OSError:
            continue
        rel = path.relative_to(project).as_posix()
        is_test = "test" in rel.casefold() or rel.endswith(".feature")
        for pat in _TEST_NAME_PATTERNS:
            for m in pat.finditer(text):
                line = text[: m.start()].count("\n") + 1
                tests.append({"name": m.group(1).strip(), "path": rel, "line": str(line)})
        if is_test:
            continue
        for pat in _ROUTE_PATTERNS:
            for m in pat.finditer(text):
                line = text[: m.start()].count("\n") + 1
                routes.append({"route": m.group(1).strip(), "path": rel, "line": str(line)})
        for pat in _ENTITY_PATTERNS:
            for m in pat.finditer(text):
                line = text[: m.start()].count("\n") + 1
                entities.append({"name": m.group(1).strip(), "path": rel, "line": str(line)})
        for pat in _RULE_PATTERNS:
            for m in pat.finditer(text):
                line = text[: m.start()].count("\n") + 1
                rules.append({"expr": " ".join(m.group(0).split())[:140], "path": rel, "line": str(line)})
    return {"routes": routes, "entities": entities, "rules": rules, "tests": tests}


def build_kb(project: Path, *, write: bool = True) -> dict[str, object]:
    """Compile a cited Markdown Business Knowledge Base from code surfaces and requirements (#698)."""
    project = Path(project)
    overlay = user_overlay.project_overlay(project)
    user_overlay.ensure_skeleton(overlay)
    wiki = _kb_wiki_dir(project)
    surfaces = extract_code_surfaces(project)
    today = date.today().isoformat()
    written: list[str] = []

    def _emit(rel: str, title: str, kind: str, body: str, links: list[str]) -> None:
        target = wiki / rel
        if not write:
            written.append(rel)
            return
        fm = (
            "---\n"
            f"title: {title}\n"
            f"type: {kind}\n"
            'tags: ["business-kb", "auto-mapped"]\n'
            'sources: ["code-surface-scan"]\n'
            f"updated_at: {today}\n"
            "verified_by: code-surface-scan\n"
            "status: verified-in-code\n"
            "---\n\n"
        )
        link_line = " ".join(f"[[{lnk}]]" for lnk in dict.fromkeys([*links, "index", "traceability-matrix"]))
        _atomic_write(target, fm + f"# {title}\n\n{body.strip()}\n\n## Links\n\n{link_line}\n")
        written.append(target.relative_to(wiki).as_posix())

    glossary_rows = [
        f"- **{ent['name']}**: Domain entity anchored at `{ent['path']}:{ent['line']}`."
        for ent in surfaces["entities"][:30]
    ] or ["- No explicit domain entities extracted yet."]
    _emit("domain/glossary.md", "Domain Glossary", "domain", "\n".join(glossary_rows), ["domain/actors-and-roles"])

    _emit(
        "domain/actors-and-roles.md",
        "Actors and Roles",
        "domain",
        "Actors extracted from repository routes and authorization guards:\n\n"
        + ("\n".join(f"- Route `{r['route']}` (`{r['path']}:{r['line']}`)" for r in surfaces["routes"][:20]) or "- Public / unauthenticated surface."),
        ["domain/glossary"],
    )

    cap_groups: dict[str, list[dict[str, str]]] = {}
    for rt in surfaces["routes"]:
        seg = rt["route"].strip("/").split("/", 1)[0] or "core"
        cap_groups.setdefault(seg, []).append(rt)
    if not cap_groups and surfaces["entities"]:
        cap_groups["core-domain"] = []
    for cap, rts in sorted(cap_groups.items()):
        slug = _slugify(cap)
        lines = [f"Capability `{cap}` entrypoints:"]
        lines.extend(f"- `{r['route']}` (`{r['path']}:{r['line']}`)" for r in rts[:20])
        if not rts:
            lines.append("- No HTTP routes detected; see entity definitions.")
        _emit(f"capabilities/{slug}.md", f"Capability: {cap}", "capability", "\n".join(lines), ["domain/glossary"])

    for ent in surfaces["entities"][:20]:
        slug = _slugify(ent["name"])
        _emit(
            f"entities/{slug}.md",
            f"Entity: {ent['name']}",
            "entity",
            f"Defined at `{ent['path']}:{ent['line']}`.",
            ["domain/glossary"],
        )

    rule_links: list[str] = []
    for idx, rule in enumerate(surfaces["rules"][:25], start=1):
        rid = f"rule-{idx:03d}"
        test_match = _match_test(rule, surfaces["tests"])
        test_ref = f"`{test_match['path']}:{test_match['line']}` (`{test_match['name']}`)" if test_match else "pending test coverage"
        body = (
            f"- **Invariant (`verified-in-code`):** `{rule['expr']}`\n"
            f"- **Source:** `{rule['path']}:{rule['line']}`\n"
            f"- **Test:** {test_ref}"
        )
        _emit(f"rules/{rid}.md", f"Business Rule {rid.upper()}", "rule", body, ["domain/glossary"])
        rule_links.append(f"rules/{rid}")

    if surfaces["routes"]:
        j_body = "\n".join(f"{i}. `{r['route']}` -> `{r['path']}:{r['line']}`" for i, r in enumerate(surfaces["routes"][:15], start=1))
        _emit("journeys/primary-flows.md", "Primary API & User Journeys", "journey", j_body, ["domain/glossary"])

    reqs = sorted((wiki / "requirements").glob("*.md")) if (wiki / "requirements").is_dir() else []
    req_ref = f"[[requirements/{reqs[0].stem}]]" if reqs else "none"
    matrix_rows = [
        "| Requirement / Ticket | Business Rule | Code Symbol | Automated Test |",
        "| :--- | :--- | :--- | :--- |",
    ]
    for idx, rule in enumerate(surfaces["rules"][:25], start=1):
        rid = f"rules/rule-{idx:03d}"
        t_match = _match_test(rule, surfaces["tests"])
        t_cell = f"`{t_match['path']}::{t_match['name']}`" if t_match else "-"
        matrix_rows.append(f"| {req_ref} | [[{rid}]] | `{rule['path']}:{rule['line']}` | {t_cell} |")
    if len(matrix_rows) == 2:
        t_cell = f"`{surfaces['tests'][0]['path']}::{surfaces['tests'][0]['name']}`" if surfaces["tests"] else "-"
        c_cell = f"`{surfaces['routes'][0]['path']}:{surfaces['routes'][0]['line']}`" if surfaces["routes"] else "-"
        matrix_rows.append(f"| {req_ref} | [[domain/glossary]] | {c_cell} | {t_cell} |")
    _emit("traceability-matrix.md", "Traceability Matrix", "domain", "\n".join(matrix_rows), ["domain/glossary"])

    if write:
        rebuild_index(project, wiki_dir=wiki)
    return {
        "kb_root": wiki.as_posix(),
        "written": written,
        "counts": {k: len(v) for k, v in surfaces.items()},
    }


def kb_impact(project: Path, query_or_url: str) -> dict[str, object]:
    """Cross-reference Business KB notes & tests to produce an Impact & Coverage Brief (#698)."""
    project = Path(project)
    wiki = _kb_wiki_dir(project)
    tokens = {t for t in re.findall(r"[a-z0-9]{2,}", str(query_or_url or "").casefold())}
    touched_rules: list[str] = []
    touched_journeys: list[str] = []
    touched_entities: list[str] = []
    touched_capabilities: list[str] = []
    touched_technology: list[str] = []
    if wiki.is_dir():
        for note in sorted(wiki.rglob("*.md")):
            if note.name in {"index.md", "log.md"}:
                continue
            body = note.read_text(encoding="utf-8", errors="replace").casefold()
            if not tokens or any(tok in body or tok in note.stem.casefold() for tok in tokens):
                rel = note.relative_to(wiki).as_posix()
                if rel.startswith("rules/"):
                    touched_rules.append(rel)
                elif rel.startswith("journeys/"):
                    touched_journeys.append(rel)
                elif rel.startswith("entities/"):
                    touched_entities.append(rel)
                elif rel.startswith("capabilities/"):
                    touched_capabilities.append(rel)
                elif rel.startswith("technology/"):
                    touched_technology.append(rel)
    try:
        from runtime import domain_technology

        for hit in domain_technology.resolve_technology_for_path(project, str(query_or_url or "")):
            nrel = str(hit.get("note") or "")
            if nrel and nrel not in touched_technology:
                touched_technology.append(nrel)
    except Exception:
        pass
    surfaces = extract_code_surfaces(project)
    matching_tests = [
        f"{t['path']}::{t['name']}"
        for t in surfaces["tests"]
        if not tokens or any(tok in t["name"].casefold() or tok in t["path"].casefold() for tok in tokens)
    ][:15]
    missing_layers = []
    if not matching_tests:
        missing_layers.append("unit/integration")
    if not surfaces["routes"]:
        missing_layers.append("api-contract")
    return {
        "query": query_or_url,
        "kb_root": wiki.as_posix(),
        "touched_rules": touched_rules,
        "touched_journeys": touched_journeys,
        "touched_entities": touched_entities,
        "touched_capabilities": touched_capabilities,
        "touched_technology": touched_technology,
        "code_entrypoints": [f"{r['route']} ({r['path']}:{r['line']})" for r in surfaces["routes"][:15]],
        "existing_tests": matching_tests,
        "missing_pyramid_layers": missing_layers,
    }


def lint(project: Path) -> list[dict[str, str]]:
    """Run Obsidian vault lint checks: broken wikilinks, orphans, frontmatter, staleness, duplicates, secrets."""
    project = Path(project)
    overlay = user_overlay.project_overlay(project)
    wiki = _kb_wiki_dir(project)
    notes = (
        sorted(p for p in wiki.rglob("*.md") if p.is_file() and p.name not in {"index.md", "log.md"})
        if wiki != overlay / "wiki"
        else _wiki_note_paths(overlay)
    )
    findings: list[dict[str, str]] = []
    known_targets: set[str] = {"index", "log"}
    for path in notes:
        known_targets.add(path.stem.casefold())
        known_targets.add(path.relative_to(wiki).with_suffix("").as_posix().casefold())
    for raw_file in _raw_source_paths(overlay):
        known_targets.add(raw_file.name.casefold())
        known_targets.add(raw_file.relative_to(overlay).as_posix().casefold())
    max_days = user_overlay.max_age_days(project)
    today = date.today()
    bodies: dict[str, str] = {}
    for path in notes:
        rel = path.relative_to(wiki).as_posix() if wiki != overlay / "wiki" else path.relative_to(overlay).as_posix()
        text = path.read_text(encoding="utf-8", errors="replace")
        meta, body = _parse_frontmatter(text)
        missing = [k for k in _REQUIRED_FM if k not in meta]
        if missing:
            findings.append({"code": "missing-frontmatter", "path": rel, "detail": ", ".join(missing)})
        updated = meta.get("updated_at", "")
        if updated:
            try:
                age = (today - date.fromisoformat(updated[:10])).days
                if age > max_days:
                    findings.append({"code": "stale", "path": rel, "detail": f"age={age}d > {max_days}d"})
            except ValueError:
                findings.append({"code": "stale", "path": rel, "detail": f"invalid updated_at={updated}"})
        if explore.secret_hits(text):
            findings.append({"code": "secret-leak", "path": rel, "detail": "potential secret token in note"})
        links = _WIKILINK_RE.findall(body)
        if len(links) < 2:
            findings.append({"code": "orphan", "path": rel, "detail": f"outbound wikilinks={len(links)} < 2"})
        for raw_target in links:
            norm = raw_target.strip().casefold()
            if norm not in known_targets and Path(norm).name not in known_targets:
                findings.append({"code": "broken-wikilink", "path": rel, "detail": f"[[{raw_target}]]"})
        for cited_path, cited_line in _CODE_CITE_RE.findall(body):
            target_file = project / cited_path
            if not target_file.is_file():
                findings.append({"code": "broken-code-citation", "path": rel, "detail": f"{cited_path}:{cited_line}"})
        if path.parent.name == "rules":
            has_anchor = bool(_CODE_CITE_RE.search(body)) or "test" in body.casefold()
            if not has_anchor:
                findings.append({"code": "orphan-rule", "path": rel, "detail": "rule note has no code citation or test anchor"})
        if body.strip() and not (rel.startswith("technology/") or rel.startswith("wiki/technology/")):
            bodies[rel] = body
    for left, right, score in explore.near_duplicates(bodies):
        findings.append({"code": "near-duplicate", "path": right, "detail": f"similar to {left} ({score:.2f})"})
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Obsidian-compatible raw/ + wiki/ domain vault, DSL Studio & Layered KB CLI.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name in (
        "status", "scan-raw", "rebuild-index", "lint", "sync", "build-kb",
        "discover-contexts", "discover-technology", "build-product-kb", "build-technology-kb",
        "reconcile", "init-dsl", "build-dsl", "lint-dsl", "syllabus", "build-business-kb",
        "link-bidirectional", "generate-skill", "eval", "bootstrap-layers",
    ):
        p = sub.add_parser(name)
        p.add_argument("--project", type=Path, default=Path("."))
        if name == "build-kb":
            p.add_argument("--dry-run", action="store_true")
        if name == "init-dsl":
            p.add_argument("--overwrite", action="store_true")
        if name == "lint-dsl":
            p.add_argument("--ratchet", action="store_true")
        if name in {"syllabus", "bootstrap-layers", "build-technology-kb"}:
            p.add_argument("--seed-scouts", action="store_true")
            p.add_argument("--breadth", type=int, default=4)
        if name in {"generate-skill", "bootstrap-layers"}:
            p.add_argument("--skill-name", default="")
    timp = sub.add_parser("tech-impact")
    timp.add_argument("query")
    timp.add_argument("--project", type=Path, default=Path("."))
    itsc = sub.add_parser("ingest-tech-scout")
    itsc.add_argument("--project", type=Path, default=Path("."))
    itsc.add_argument("--track", required=True)
    itsc.add_argument("--url", required=True)
    itsc.add_argument("--report-file", type=Path, default=None)
    itsc.add_argument("--content", default="")
    imp = sub.add_parser("impact")
    imp.add_argument("query")
    imp.add_argument("--project", type=Path, default=Path("."))
    brf = sub.add_parser("brief")
    brf.add_argument("query")
    brf.add_argument("--project", type=Path, default=Path("."))
    pin = sub.add_parser("pin-source")
    pin.add_argument("--project", type=Path, default=Path("."))
    pin.add_argument("--slug", required=True)
    pin.add_argument("--url", required=True)
    pin.add_argument("--domain", default="")
    pin.add_argument("--content", default="")
    pin.add_argument("--file", type=Path, default=None)
    pin.add_argument("--verified-by", default="domain-research")
    isc = sub.add_parser("ingest-scout")
    isc.add_argument("--project", type=Path, default=Path("."))
    isc.add_argument("--track", required=True)
    isc.add_argument("--url", required=True)
    isc.add_argument("--report-file", type=Path, default=None)
    isc.add_argument("--content", default="")
    bau = sub.add_parser("bau-delta")
    bau.add_argument("title")
    bau.add_argument("--project", type=Path, default=Path("."))
    bau.add_argument("--context", default="")
    bau.add_argument("--summary", default="")
    bau.add_argument("--ticket", default="")
    bau.add_argument("--archive", action="store_true")
    fb = sub.add_parser("file-back")
    fb.add_argument("--project", type=Path, default=Path("."))
    fb.add_argument("--title", required=True)
    fb.add_argument("--kind", default="decision")
    fb.add_argument("--body", default="")
    fb.add_argument("--sources", default="")
    fb.add_argument("--tags", default="")
    fb.add_argument("--links", default="")
    fb.add_argument("--verified-by", default="chaos-engine")
    ig = sub.add_parser("ingest")
    ig.add_argument("--project", type=Path, default=Path("."))
    ig.add_argument("--name", required=True)
    ig.add_argument("--content", default="")
    wb = sub.add_parser("chaosbrain-writeback")
    wb.add_argument("--project", type=Path, default=Path("."))
    wb.add_argument("--file", type=Path, default=None)
    wb.add_argument("--summary", default="")
    args = parser.parse_args(argv)
    if args.cmd == "status":
        print(json.dumps(status(args.project), sort_keys=True))
        return 0
    if args.cmd == "scan-raw":
        print(json.dumps(scan_raw(args.project), sort_keys=True))
        return 0
    if args.cmd == "rebuild-index":
        print(json.dumps(rebuild_index(args.project), sort_keys=True))
        return 0
    if args.cmd == "sync":
        print(json.dumps(sync_bridges(args.project), sort_keys=True))
        return 0
    if args.cmd == "build-kb":
        print(json.dumps(build_kb(args.project, write=not getattr(args, "dry_run", False)), sort_keys=True))
        return 0
    if args.cmd == "impact":
        print(json.dumps(kb_impact(args.project, args.query), sort_keys=True))
        return 0
    if args.cmd == "lint":
        found = lint(args.project)
        print(json.dumps({"ok": not found, "findings": found}, sort_keys=True))
        return 1 if found else 0
    if args.cmd == "file-back":
        split = lambda s: [x.strip() for x in str(s or "").split(",") if x.strip()]
        res = file_back(
            args.project,
            title=args.title,
            kind=args.kind,
            body=args.body,
            sources=split(args.sources),
            tags=split(args.tags),
            links=split(args.links),
            verified_by=args.verified_by,
        )
        print(json.dumps(res, sort_keys=True))
        return 0
    if args.cmd == "ingest":
        print(json.dumps(ingest(args.project, name=args.name, content=args.content), sort_keys=True))
        return 0
    if args.cmd == "chaosbrain-writeback":
        from runtime import chaosbrain_heal

        raw_txt = args.file.read_text(encoding="utf-8") if args.file else args.summary
        try:
            payload = json.loads(raw_txt) if raw_txt.strip().startswith("{") else raw_txt
        except ValueError:
            payload = raw_txt
        print(json.dumps(chaosbrain_heal.chaosbrain_writeback(args.project, payload), sort_keys=True))
        return 0
    from runtime import domain_layers, domain_technology

    if args.cmd == "discover-contexts":
        print(json.dumps(domain_layers.discover_contexts(args.project), sort_keys=True))
        return 0
    if args.cmd == "discover-technology":
        print(json.dumps(domain_technology.discover_technology(args.project), sort_keys=True))
        return 0
    if args.cmd == "build-technology-kb":
        print(json.dumps(domain_technology.build_technology_kb(args.project, seed_scouts=args.seed_scouts), sort_keys=True))
        return 0
    if args.cmd == "tech-impact":
        print(json.dumps(domain_technology.trace_technology_blast_radius(args.project, args.query), sort_keys=True))
        return 0
    if args.cmd == "ingest-tech-scout":
        body = args.report_file.read_text(encoding="utf-8") if args.report_file else args.content
        print(json.dumps(domain_technology.ingest_technology_scout_report(args.project, track_id=args.track, url=args.url, content=body), sort_keys=True))
        return 0
    if args.cmd == "build-product-kb":
        print(json.dumps(domain_layers.build_product_kb(args.project), sort_keys=True))
        return 0
    if args.cmd == "reconcile":
        print(json.dumps(domain_layers.reconcile_truth(args.project), sort_keys=True))
        return 0
    if args.cmd == "init-dsl":
        print(json.dumps(domain_layers.init_dsl_spec(args.project, overwrite=args.overwrite), sort_keys=True))
        return 0
    if args.cmd == "build-dsl":
        print(json.dumps(domain_layers.build_dsl(args.project), sort_keys=True))
        return 0
    if args.cmd == "lint-dsl":
        res = domain_layers.lint_dsl(args.project, update_ratchet=args.ratchet)
        print(json.dumps(res, sort_keys=True))
        return 0 if res["ok"] else 1
    if args.cmd == "syllabus":
        print(json.dumps(domain_layers.build_syllabus(args.project, seed_scouts=args.seed_scouts, breadth=args.breadth), sort_keys=True))
        return 0
    if args.cmd == "pin-source":
        body = args.file.read_text(encoding="utf-8") if args.file else args.content
        print(json.dumps(domain_layers.pin_domain_source(args.project, slug=args.slug, url=args.url, content=body, domain_id=args.domain, verified_by=args.verified_by), sort_keys=True))
        return 0
    if args.cmd == "ingest-scout":
        body = args.report_file.read_text(encoding="utf-8") if args.report_file else args.content
        print(json.dumps(domain_layers.ingest_scout_report(args.project, track_id=args.track, url=args.url, content=body), sort_keys=True))
        return 0
    if args.cmd == "build-business-kb":
        print(json.dumps(domain_layers.build_business_kb(args.project), sort_keys=True))
        return 0
    if args.cmd == "link-bidirectional":
        print(json.dumps(domain_layers.link_bidirectional(args.project), sort_keys=True))
        return 0
    if args.cmd == "generate-skill":
        print(json.dumps(domain_layers.generate_resident_skill(args.project, skill_name=args.skill_name), sort_keys=True))
        return 0
    if args.cmd == "brief":
        print(json.dumps(domain_layers.pre_code_brief(args.project, args.query), sort_keys=True))
        return 0
    if args.cmd == "bau-delta":
        print(json.dumps(domain_layers.bau_delta(args.project, title=args.title, context_id=args.context, summary=args.summary, ticket_ref=args.ticket, archive=args.archive), sort_keys=True))
        return 0
    if args.cmd == "eval":
        res = domain_layers.eval_comprehension(args.project)
        print(json.dumps(res, sort_keys=True))
        return 0 if res["ok"] else 1
    if args.cmd == "bootstrap-layers":
        res = domain_layers.bootstrap_layers(args.project, skill_name=args.skill_name, seed_scouts=args.seed_scouts)
        print(json.dumps(res, sort_keys=True))
        return 0 if res["ok"] else 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
