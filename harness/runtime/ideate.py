"""Quota-capped 6-category read-only ideation sweep runner (never auto-opens issues)."""
from __future__ import annotations

import argparse, json, re, sys
from pathlib import Path

SCHEMA_VERSION = 1
MAX_PER_CATEGORY = 5
CATEGORIES = ("security_hardening", "performance_optimizations", "code_quality", "documentation_gaps", "ui_ux_improvements", "code_improvements")
_SKIP = frozenset({".git", "__pycache__", "node_modules", ".venv", ".pytest_cache"})
_CHECKS = (
    ("security_hardening", re.compile(r"\b(shell\s*=\s*True|eval\(|exec\(|pickle\.loads\()"), "Review dynamic/shell call"),
    ("code_quality", re.compile(r"^\s*except\s*:|#\s*(?:TODO|FIXME)\b"), "Bare except or TODO/FIXME"),
    ("ui_ux_improvements", re.compile(r"\btraceback\.print_exc\("), "Raw traceback printed to user"),
    ("code_improvements", re.compile(r"\bopen\((?![^)\n]*(?:encoding=|['\"][rwax+]*b['\"]))[^)\n]*\)"), "Specify explicit UTF-8 encoding"),
)


def _wl():
    d = str(Path(__file__).resolve().parent)
    if d not in sys.path: sys.path.insert(0, d)
    import worktree_lease
    return worktree_lease


def candidate_fingerprint(category: str, relpath: str, title: str, line: int = 0) -> str:
    return _wl()._h(f"{category}\0{_wl()._norm(relpath)}\0{int(line)}\0{title.strip().casefold()}")


def cap_candidates(candidates: list[dict], max_per_category: int = MAX_PER_CATEGORY) -> tuple[list[dict], dict[str, int]]:
    limit = max(1, min(int(max_per_category), MAX_PER_CATEGORY))
    seen, counts, dropped, kept, wl = set(), {c: 0 for c in CATEGORIES}, {c: 0 for c in CATEGORIES}, [], _wl()
    for it in candidates:
        if not isinstance(it, dict) or (cat := str(it.get("category") or "")) not in counts: continue
        rel, title = wl._norm(str(it.get("path") or "")), str(it.get("title") or "").strip()[:160]
        try: line = int(it.get("line") or 0)
        except (TypeError, ValueError): line = 0
        fp = str(it.get("fingerprint_sha256") or candidate_fingerprint(cat, rel, title, line))
        if fp in seen or counts[cat] >= limit: dropped[cat] += 1; continue
        seen.add(fp); counts[cat] += 1
        kept.append({"category": cat, "path": rel, "line": line, "title": title, "fingerprint_sha256": fp})
    return kept, dropped


def _iter_files(repo: Path) -> list[Path]:
    root = repo.resolve()
    r = _wl().run_git(repo, "ls-files", timeout=15)
    cands = [repo / s for s in sorted(r.stdout.splitlines()) if s.strip()] if r.returncode == 0 and r.stdout.strip() else sorted(p for p in repo.rglob("*") if not any(x in _SKIP for x in p.parts))
    return [p for p in cands if not p.is_symlink() and p.is_file() and p.resolve().is_relative_to(root)]


def scan_repo(repo: Path, *, max_per_category: int = MAX_PER_CATEGORY) -> list[dict]:
    repo, raw = Path(repo), []
    for p in _iter_files(repo):
        if p.suffix.lower() != ".py": continue
        rel = p.relative_to(repo).as_posix()
        try: txt = p.read_text(encoding="utf-8", errors="replace")
        except OSError: continue
        lines = txt.splitlines()
        if len(lines) > 1500: raw.append({"category": "performance_optimizations", "path": rel, "line": 1, "title": f"Large Python module ({len(lines)} lines)"})
        if lines and not txt.lstrip().startswith(('"""', "'''", "#!")): raw.append({"category": "documentation_gaps", "path": rel, "line": 1, "title": "Missing module docstring"})
        raw.extend({"category": c, "path": rel, "line": i, "title": t} for i, ln in enumerate(lines, 1) for c, pat, t in _CHECKS if pat.search(ln))
    return cap_candidates(raw, max_per_category)[0]


def run_sweep(repo: Path, *, max_per_category: int = MAX_PER_CATEGORY, candidates: list[dict] | None = None) -> dict:
    limit = max(1, min(int(max_per_category), MAX_PER_CATEGORY))
    kept, dropped = cap_candidates(scan_repo(repo, max_per_category=limit) if candidates is None else candidates, limit)
    return {"schema_version": SCHEMA_VERSION, "read_only": True, "auto_open_issues": False, "max_per_category": limit,
            "categories": list(CATEGORIES), "total": len(kept), "dropped_per_category": dropped, "candidates": kept}


def render_markdown(sweep: dict) -> str:
    out = [f"# Ideation Sweep ({sweep['total']} candidates, read-only)", ""]
    for cat in CATEGORIES:
        rows = [r for r in sweep["candidates"] if r["category"] == cat]
        if rows: out += [f"## {cat} ({len(rows)})", *(f"- `{r['path']}:{r['line'] or ''}` — {r['title']} (`{r['fingerprint_sha256'][:12]}`)" for r in rows), ""]
    return "\n".join(out).rstrip() + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="tool.py ideate")
    ap.add_argument("--repo", default="."); ap.add_argument("--max-per-category", type=int, default=MAX_PER_CATEGORY)
    ap.add_argument("--candidates-json", default=""); ap.add_argument("--format", choices=("json", "md"), default="json"); ap.add_argument("--out", default="")
    a = ap.parse_args(argv)
    loaded = json.loads(Path(a.candidates_json).read_text(encoding="utf-8", errors="replace")) if a.candidates_json else None
    if loaded is not None and not isinstance(loaded, list):
        raise ValueError("--candidates-json must contain a JSON list")
    sw = run_sweep(Path(a.repo), max_per_category=a.max_per_category, candidates=loaded)
    txt = render_markdown(sw) if a.format == "md" else json.dumps(sw, indent=2) + "\n"
    if a.out: Path(a.out).write_text(txt, encoding="utf-8")
    sys.stdout.write(txt)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
