"""Per-worktree dirty-file graph overlay; base SCIP DB stays immutable (#1128)."""
from __future__ import annotations
import ast, hashlib, re, sqlite3, subprocess
from pathlib import Path
MAX_GIT_MS = 5.0
_HEX_SHA = re.compile(r"^[0-9a-fA-F]{7,40}$")
def _git(root: Path, *args: str) -> str:
  proc = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=MAX_GIT_MS, check=False)
  if proc.returncode != 0:
    raise RuntimeError(f"git {' '.join(args[:2])} failed: {proc.stderr.strip()}")
  return proc.stdout
def worktree_identity(root: Path) -> dict:
  root = Path(root)
  return {"toplevel": _git(root, "rev-parse", "--show-toplevel").strip(), "common": _git(root, "rev-parse", "--git-common-dir").strip(), "head": _git(root, "rev-parse", "HEAD").strip()}
def _defs(path: Path) -> set[str]:
  try:
    tree = ast.parse(path.read_text(encoding="utf-8"))
  except (OSError, SyntaxError, UnicodeError):
    return set()
  return {n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))}
def overlay_dirty(worktree: Path, base_db: Path, overlay_db: Path, *, indexed_sha: str = "") -> dict:
  worktree, base_db, overlay_db = Path(worktree), Path(base_db), Path(overlay_db)
  before = base_db.read_bytes() if base_db.is_file() else b""
  ident = worktree_identity(worktree)
  porcelain = _git(worktree, "status", "--porcelain", "-z")
  dirty: list[str] = []
  toks = porcelain.split("\0")
  i = 0
  while i < len(toks):
    entry = toks[i]; i += 1
    if len(entry) < 4: continue
    code, rel = entry[:2], entry[3:]
    if rel and rel not in dirty: dirty.append(rel)
    if "R" in code or "C" in code:
      if i < len(toks) and toks[i] and toks[i] not in dirty:
        dirty.append(toks[i])
      i += 1
  if indexed_sha:
    if not _HEX_SHA.fullmatch(indexed_sha):
      raise ValueError(f"invalid indexed_sha: {indexed_sha!r}")
    if indexed_sha != ident["head"]:
      diff_out = _git(worktree, "diff", "--name-only", "-z", "--no-renames", indexed_sha, "HEAD", "--")
      for rel in diff_out.split("\0"):
        if rel and rel not in dirty:
          dirty.append(rel)
  digest = hashlib.sha256(porcelain.encode("utf-8")).hexdigest()
  overlay_db.parent.mkdir(parents=True, exist_ok=True)
  con = sqlite3.connect(overlay_db)
  con.execute("CREATE TABLE IF NOT EXISTS overlay(worktree TEXT, head TEXT, dirty TEXT, path TEXT, symbol TEXT, provenance TEXT)")
  con.execute("DELETE FROM overlay WHERE worktree=?", (ident["toplevel"],))
  shadowed = []
  for rel in dirty:
    path = worktree / rel
    names = _defs(path) if path.is_file() else set()
    for name in sorted(names) or ["<deleted>"]:
      con.execute("INSERT INTO overlay VALUES (?,?,?,?,?,?)", (ident["toplevel"], ident["head"], digest, rel, name, "worktree_dirty"))
      shadowed.append(name)
  con.commit(); con.close()
  after = base_db.read_bytes() if base_db.is_file() else b""
  if before != after:
    raise RuntimeError("base graph mutated")
  from runtime.cob_crush import checker_active
  if dirty and any(checker_active(worktree, worktree / rel) for rel in dirty) and __import__("os").environ.get("CHAOS_ENGINE_DIAGWAIT") == "1":
    settle_dirty(lambda: len(dirty))
  return {"identity": ident, "dirty": dirty, "shadowed": shadowed, "dirty_tree_sha256": digest, "base_unchanged": True}
def code_answer(payload: dict | None, *, indexed: bool) -> dict:
  if not indexed:
    return {"ok": True, "fallback": "cold repo: read the file or run rg", "completeness_signal": {"verified_scip_pct": 0, "dirty_overlay_files": 0, "indexed_head_sha": ""}}
  from runtime.envelope_contracts import require_answer
  return require_answer(payload, code_answers=True, require_code_completeness=True)
def settle_dirty(publish_count):
  from runtime.cob_crush import DiagnosticSettleBarrier
  return DiagnosticSettleBarrier().wait(publish_count)
