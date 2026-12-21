"""Per-worktree dirty-file graph overlay; base SCIP DB stays immutable (#1128)."""
from __future__ import annotations
import ast, hashlib, sqlite3, subprocess
from pathlib import Path

MAX_GIT_MS = 5.0


def _git(root: Path, *args: str) -> str:
    proc = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=MAX_GIT_MS, check=False)
    return proc.stdout.strip()


def worktree_identity(root: Path) -> dict:
    root = Path(root)
    return {"toplevel": _git(root, "rev-parse", "--show-toplevel"), "common": _git(root, "rev-parse", "--git-common-dir"), "head": _git(root, "rev-parse", "HEAD")}


def _defs(path: Path) -> set[str]:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError, UnicodeError):
        return set()
    return {n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))}


def overlay_dirty(worktree: Path, base_db: Path, overlay_db: Path) -> dict:
    worktree, base_db, overlay_db = Path(worktree), Path(base_db), Path(overlay_db)
    before = base_db.read_bytes() if base_db.is_file() else b""
    ident = worktree_identity(worktree)
    proc = subprocess.run(["git", "-C", str(worktree), "status", "--porcelain"], capture_output=True, text=True, timeout=MAX_GIT_MS, check=False)
    porcelain = proc.stdout
    dirty = []
    for line in porcelain.splitlines():
        rel = line[3:].strip() if len(line) > 3 else ""
        if rel:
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
    return {"identity": ident, "dirty": dirty, "shadowed": shadowed, "dirty_tree_sha256": digest, "base_unchanged": True}


def code_answer(payload: dict | None, *, indexed: bool) -> dict:
    if not indexed:
        return {"ok": True, "fallback": "cold repo: read the file or run rg", "completeness_signal": {"verified_scip_pct": 0, "dirty_overlay_files": 0, "indexed_head_sha": ""}}
    from runtime.envelope_contracts import require_answer
    ans = require_answer(payload, code_answers=True)
    if not isinstance(ans, dict) or "completeness_signal" not in ans:
        raise ValueError("code_answers drift: completeness_signal required")
    return ans
