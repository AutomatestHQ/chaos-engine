#!/usr/bin/env python3
"""Shared pure-stdlib skill validator (#1229)."""
from __future__ import annotations
import argparse, ast, io, json, math, os, re, sys, tokenize
from collections import Counter
from pathlib import Path
from typing import Any
_H = Path(__file__).resolve().parents[1]
_R = _H.parent
for _p in (str(_H), str(_R)):
  if _p not in sys.path:
    sys.path.insert(0, _p)
from runtime import skill_invocation_policy  # noqa: E402
from runtime import skill_overlay  # noqa: E402
try:
  from runtime import skill_sync  # noqa: E402
except ImportError:
  skill_sync = None  # type: ignore[assignment]
_SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_FM = re.compile(r"\A---\r?\n(.*?)\r?\n---\r?\n?(.*)\Z", re.S)
_LINK = re.compile(r"\[[^\]]*\]\(([^)#\s]+)(?:#[^)\s]*)?\)")
_URI = re.compile(r"chaos://[a-z0-9][a-z0-9._-]*/[^\s)\]`\"'>]+")
_TOK = re.compile(r"[a-z0-9]{2,}")
_INV = re.compile(r"(?i)(?:<!--\s*invariant|^\s*invariants\s*:|\bplacement\s*:\s*gate\b|\binvariant-gate\b)", re.M)
_EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_SEC = re.compile(r"(?:gh[pousr]_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,})")
_SKIP = frozenset({".git", "__pycache__", ".DS_Store", ".pytest_cache", ".chaos-engine-state"})
_SCHEMES = ("http://", "https://", "mailto:", "tel:")
def parse_frontmatter_strict(text: str) -> tuple[dict[str, str], dict[str, str], str, list[str]]:
  m = _FM.match(text)
  if not m: return {}, {}, text, ["missing or malformed YAML frontmatter delimiters"]
  vals: dict[str, str] = {}
  raws: dict[str, str] = {}
  errs: list[str] = []
  for i, ln in enumerate(m.group(1).splitlines(), 1):
    if not ln.strip() or ln.lstrip().startswith("#") or ln[0] in " \t":
      continue
    if ":" not in ln:
      errs.append(f"frontmatter line {i}: missing ':'")
      continue
    k, v = ln.split(":", 1)
    k, rv = k.strip(), v.strip()
    if k in vals:
      errs.append(f"frontmatter duplicate key: {k}")
      continue
    raws[k] = rv
    if rv in {"|", "|-", ">", ">-"}:
      errs.append(f"frontmatter key '{k}': multi-line block scalar not allowed")
      vals[k] = ""
    else:
      vals[k] = rv[1:-1] if len(rv) >= 2 and rv[0] == rv[-1] and rv[0] in "\"'" else rv
  return vals, raws, m.group(2), errs
def _collisions(slug: str, desc: str, peers: dict[str, str], thr: float) -> list[dict[str, Any]]:
  docs = {slug: _TOK.findall(desc.casefold())}
  for ps, pd in peers.items():
    if ps != slug and pd:
      docs[ps] = _TOK.findall(pd.casefold())
  if len(docs) < 2 or not docs[slug]: return []
  n = len(docs)
  df: Counter[str] = Counter()
  for ts in docs.values():
    df.update(set(ts))
  def _v(ts: list[str]) -> dict[str, float]:
    tf, tot = Counter(ts), max(len(ts), 1)
    return {t: (c / tot) * (math.log((n + 1) / (df[t] + 1)) + 1.0) for t, c in tf.items()}
  vs = _v(docs[slug])
  ns = math.sqrt(sum(x * x for x in vs.values()))
  if not ns: return []
  out = []
  for ps, pts in sorted(docs.items()):
    if ps == slug or not pts: continue
    vp = _v(pts)
    np = math.sqrt(sum(x * x for x in vp.values()))
    if np:
      sim = sum(val * vp.get(t, 0.0) for t, val in vs.items()) / (ns * np)
      if sim > thr:
        out.append({"peer": ps, "cosine": round(sim, 4)})
  return out
def scan_python_ast_safety(py_path: Path) -> list[str]:
  rel = py_path.name
  try:
    src = py_path.read_text(encoding="utf-8", errors="replace")
    tree = ast.parse(src, filename=str(py_path))
  except (SyntaxError, OSError) as exc:
    return [f"parse-error: {rel}: {exc}"]
  comment_lines: dict[int, list[str]] = {}
  try:
    for tok in tokenize.generate_tokens(io.StringIO(src).readline):
      if tok.type == tokenize.COMMENT:
        comment_lines.setdefault(tok.start[0], []).append(tok.string)
  except (tokenize.TokenError, IndentationError):
    pass
  out = []
  for nd in ast.walk(tree):
    if isinstance(nd, ast.Import) and any(a.name in {"pickle", "cPickle"} or a.name.startswith("pickle.") for a in nd.names):
      out.append(f"unsafe-import-pickle: {rel}:{nd.lineno}")
    elif isinstance(nd, ast.ImportFrom) and ((nd.module or "") in {"pickle", "cPickle"} or (nd.module or "").startswith("pickle.")):
      out.append(f"unsafe-import-pickle: {rel}:{nd.lineno}")
    elif isinstance(nd, ast.Call):
      fn = nd.func
      if isinstance(fn, ast.Name) and fn.id in {"eval", "exec"}:
        out.append(f"unsafe-call-{fn.id}: {rel}:{nd.lineno}")
      elif isinstance(fn, ast.Attribute) and fn.attr == "loads" and isinstance(fn.value, ast.Name) and fn.value.id in {"pickle", "cPickle"}:
        out.append(f"unsafe-pickle-loads: {rel}:{nd.lineno}")
      if any(kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True for kw in nd.keywords):
        if not any(re.search(r"(?i)\bnosec\b.*\bb602\b", c) for ln in range(nd.lineno, (nd.end_lineno or nd.lineno) + 1) for c in comment_lines.get(ln, ())):
          out.append(f"unsafe-shell-true: {rel}:{nd.lineno}")
  return out
def count_portable_zip_entries(skill_dir: Path) -> tuple[int, int, int]:
  src, files, dirs = Path(skill_dir).resolve(), 0, set()
  for r, ds, fs in os.walk(src, followlinks=False):
    ds[:] = sorted(d for d in ds if d not in _SKIP and not (Path(r) / d).is_symlink())
    for fn in sorted(fs):
      if fn in _SKIP or fn.endswith(".pyc"): continue
      fp = Path(r) / fn
      if fp.is_symlink() or not fp.is_file(): continue
      par = fp.relative_to(src).parent.as_posix()
      if par != ".":
        parts = par.split("/")
        dirs.update("/".join(parts[:i]) + "/" for i in range(1, len(parts) + 1))
      files += 1
  return files, len(dirs), files + len(dirs)
def _check_privacy(sdir: Path, root: Path | None) -> list[str]:
  if skill_sync is not None and hasattr(skill_sync, "audit_privacy_and_policy"):
    return list(skill_sync.audit_privacy_and_policy(sdir, root=root))
  errs = []
  for fp in sorted(sdir.rglob("*")):
    if fp.is_file() and fp.suffix.lower() in {".md", ".py", ".json", ".txt"} and ".git" not in fp.parts:
      t, rel = fp.read_text(encoding="utf-8", errors="replace"), fp.relative_to(sdir).as_posix()
      if _EMAIL.search(t):
        errs.append(f"pii-email: {rel}")
      if _SEC.search(t):
        errs.append(f"secret-token: {rel}")
  return errs
def _peer_map(root: Path | None, excl: Path | None = None) -> dict[str, str]:
  out: dict[str, str] = {}
  if not root: return out
  base, ex = Path(root).resolve(), excl.resolve() if excl else None
  for rel in ("harness/skills", "skills", ".chaos-engine-user/skills"):
    sd = base / rel
    if not sd.is_dir(): continue
    for md in sorted(sd.glob("*/SKILL.md")):
      if (ex and md.parent.resolve() == ex) or md.is_symlink() or not md.is_file(): continue
      vs, _, _, _ = parse_frontmatter_strict(md.read_text(encoding="utf-8", errors="replace"))
      nm, ds = (vs.get("name") or md.parent.name).strip().casefold(), vs.get("description", "").strip()
      if nm and ds:
        out.setdefault(nm, ds)
  return out
def lint_skill(skill_dir: Path, *, root: Path | None = _R, strict_v2: bool = False, enforce_placement: bool = False, max_zip_entries: int = 88, cosine_threshold: float = 0.72, peers: dict[str, str] | None = None, check_privacy: bool = True) -> dict[str, Any]:
  sdir = Path(skill_dir).resolve()
  smd = sdir / "SKILL.md"
  if not sdir.is_dir() or not smd.is_file() or smd.is_symlink():
    return {"ok": False, "slug": sdir.name, "path": str(sdir), "errors": ["missing SKILL.md"], "warnings": [], "metrics": {}}
  raw = smd.read_bytes()
  text = raw.decode("utf-8", errors="replace")
  vals, raws, body, errs = parse_frontmatter_strict(text)
  warns: list[str] = []
  name = vals.get("name", "").strip()
  if not name or len(name) > 64 or not _SLUG.fullmatch(name):
    errs.append(f"invalid skill name '{name}'")
  rdesc, desc = raws.get("description", ""), vals.get("description", "").strip()
  if not desc:
    errs.append("frontmatter missing 'description'")
  else:
    if "\n" in rdesc or "\r" in rdesc or not (len(rdesc) >= 2 and rdesc[0] == rdesc[-1] and rdesc[0] in "\"'"):
      errs.append("frontmatter 'description' must be single-line quoted")
    if strict_v2:
      if len(desc) > 160:
        errs.append(f"strict-v2 description length {len(desc)} > 160")
      if "use when" not in desc.casefold():
        errs.append("strict-v2 description missing 'Use when'")
      if "do not use" not in desc.casefold():
        errs.append("strict-v2 description missing 'Do NOT use'")
  if strict_v2 and len(raw) > 3584:
    errs.append(f"strict-v2 SKILL.md size {len(raw)} B > 3584 B")
  inv = skill_invocation_policy.validate_invocation_frontmatter(raws, slug=name or sdir.name)
  errs.extend(inv["errors"])
  warns.extend(inv["warnings"])
  rr = Path(root).resolve() if root else None
  for tgt in _LINK.findall(body):
    if tgt.startswith(_SCHEMES) or tgt.startswith("#"):
      continue
    if tgt.startswith("chaos://"):
      res = skill_overlay.resolve_chaos_uri(tgt, repo_root=rr)
      if res["status"] == "BROKEN":
        errs.append(f"broken chaos URI: {tgt}")
      elif res["status"] == "OPTIONAL_ABSENT":
        warns.append(f"optional-absent chaos URI: {tgt}")
    elif not (sdir / tgt).resolve().exists():
      errs.append(f"broken local link: {tgt}")
  for uri in _URI.findall(body):
    if f"({uri})" not in body:
      res = skill_overlay.resolve_chaos_uri(uri, repo_root=rr)
      if res["status"] == "BROKEN":
        errs.append(f"broken chaos URI: {uri}")
      elif res["status"] == "OPTIONAL_ABSENT":
        warns.append(f"optional-absent chaos URI: {uri}")
  pm = peers if peers is not None else _peer_map(rr, excl=sdir)
  cols = _collisions(name or sdir.name, desc, pm, cosine_threshold)
  errs.extend(f"description collision with '{c['peer']}' (cosine={c['cosine']})" for c in cols)
  if enforce_placement and _INV.search(text) and not ((sdir / "scripts/precheck.py").is_file() and not (sdir / "scripts/precheck.py").is_symlink()):
    errs.append("placement-law: invariant markers declared but scripts/precheck.py is missing")
  fc, dc, tot = count_portable_zip_entries(sdir)
  if tot > max_zip_entries:
    errs.append(f"portable zip entry count {tot} > {max_zip_entries}")
  sd = sdir / "scripts"
  if sd.is_dir() and not sd.is_symlink():
    for py in sorted(sd.rglob("*.py")):
      if py.is_file() and not py.is_symlink():
        errs.extend(scan_python_ast_safety(py))
  if check_privacy:
    errs.extend(_check_privacy(sdir, rr))
  return {"ok": not errs, "slug": name or sdir.name, "path": str(sdir), "errors": errs, "warnings": warns, "metrics": {"skill_md_bytes": len(raw), "description_chars": len(desc), "file_count": fc, "subdir_count": dc, "total_zip_entries": tot, "max_zip_entries": max_zip_entries, "collisions": cols}}
def lint_catalog(dirs: list[Path], *, root: Path | None = _R, strict_v2: bool = False, enforce_placement: bool = False, max_zip_entries: int = 88, cosine_threshold: float = 0.72, check_privacy: bool = True) -> dict[str, Any]:
  pm: dict[str, str] = {}
  for d in dirs:
    md = d / "SKILL.md"
    if md.is_file() and not md.is_symlink():
      vs, _, _, _ = parse_frontmatter_strict(md.read_text(encoding="utf-8", errors="replace"))
      sl, ds = (vs.get("name") or d.name).strip().casefold(), vs.get("description", "").strip()
      if sl and ds:
        pm[sl] = ds
  res = [lint_skill(d, root=root, strict_v2=strict_v2, enforce_placement=enforce_placement, max_zip_entries=max_zip_entries, cosine_threshold=cosine_threshold, peers=pm, check_privacy=check_privacy) for d in dirs]
  return {"ok": all(r["ok"] for r in res), "count": len(res), "failed_count": sum(not r["ok"] for r in res), "results": res}
def main(argv: list[str] | None = None) -> int:
  ap = argparse.ArgumentParser(description="Shared pure-stdlib skill validator")
  ap.add_argument("target", nargs="?", type=Path)
  ap.add_argument("--root", type=Path, default=_R)
  ap.add_argument("--all", action="store_true")
  ap.add_argument("--strict-v2", action="store_true")
  ap.add_argument("--enforce-placement", action="store_true")
  ap.add_argument("--max-zip-entries", type=int, default=88)
  ap.add_argument("--cosine-threshold", type=float, default=0.72)
  ap.add_argument("--no-privacy", action="store_true")
  ap.add_argument("--bot-compat", action="store_true")
  ap.add_argument("--json", action="store_true")
  ns = ap.parse_args(argv)
  if ns.bot_compat:
    from runtime import skill_bot_compat
    if ns.all:
      dirs = [c for rel in ("harness/skills", ".chaos-engine-user/skills") if (ns.root / rel).is_dir() for c in sorted((ns.root / rel).iterdir()) if c.is_dir() and not c.is_symlink() and (c / "SKILL.md").is_file()]
      seen: set[str] = set()
      res = [skill_bot_compat.lint_bot_compat(d, seen_slugs=seen, check_privacy=not ns.no_privacy) for d in dirs]
      rep = {"ok": all(r["ok"] for r in res), "count": len(res), "failed_count": sum(not r["ok"] for r in res), "results": res}
    elif ns.target:
      rep = skill_bot_compat.lint_bot_compat(ns.target.parent if ns.target.name == "SKILL.md" else ns.target, check_privacy=not ns.no_privacy)
    else:
      ap.error("specify a skill directory or --all")
      return 2
    print(json.dumps(rep, indent=2))
    return 0 if rep["ok"] else 1
  if ns.all:
    dirs = [c for rel in ("harness/skills", ".chaos-engine-user/skills") if (ns.root / rel).is_dir() for c in sorted((ns.root / rel).iterdir()) if c.is_dir() and not c.is_symlink() and (c / "SKILL.md").is_file()]
    rep = lint_catalog(dirs, root=ns.root, strict_v2=ns.strict_v2, enforce_placement=ns.enforce_placement, max_zip_entries=ns.max_zip_entries, cosine_threshold=ns.cosine_threshold, check_privacy=not ns.no_privacy)
  elif ns.target:
    rep = lint_skill(ns.target.parent if ns.target.name == "SKILL.md" else ns.target, root=ns.root, strict_v2=ns.strict_v2, enforce_placement=ns.enforce_placement, max_zip_entries=ns.max_zip_entries, cosine_threshold=ns.cosine_threshold, check_privacy=not ns.no_privacy)
  else:
    ap.error("specify a skill directory or --all")
    return 2
  print(json.dumps(rep, indent=2))
  return 0 if rep["ok"] else 1
if __name__ == "__main__": raise SystemExit(main())
