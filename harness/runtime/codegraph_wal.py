"""SQLite WAL code graph, PEP 503 symbol_norm, and outward CTEs (#1126)."""
from __future__ import annotations
import hashlib, re, sqlite3, time
from urllib.parse import quote
from pathlib import Path
INDEXES = (
  "idx_nodes_name", "idx_nodes_qualified_name", "idx_nodes_file_line",
  "idx_nodes_lower_name", "idx_edges_target_kind", "idx_unresolved_file_path",
)
SCHEMA = """
CREATE TABLE IF NOT EXISTS files(
 path TEXT PRIMARY KEY, content_hash TEXT, scip_doc_hash TEXT,
 position_encoding TEXT, language TEXT, node_count INTEGER);
CREATE TABLE IF NOT EXISTS nodes(
 id INTEGER PRIMARY KEY, name TEXT, qualified_name TEXT, lower_name TEXT,
 file_path TEXT, start_line INTEGER, kind TEXT, signature TEXT, docstring TEXT);
CREATE TABLE IF NOT EXISTS edges(
 source INTEGER, target INTEGER, kind TEXT, line_key INTEGER, col_key INTEGER,
 provenance TEXT, source_file_path TEXT,
 PRIMARY KEY(source, target, kind, line_key, col_key));
CREATE TABLE IF NOT EXISTS unresolved_refs(
 id INTEGER PRIMARY KEY, file_path TEXT, name_tail TEXT, status TEXT);
CREATE TABLE IF NOT EXISTS symbol_defs(
 symbol_hash TEXT PRIMARY KEY, symbol_norm TEXT, symbol_full TEXT, repo TEXT);
CREATE TABLE IF NOT EXISTS protocol_bridges(link_key TEXT, symbol_hash TEXT);
CREATE TABLE IF NOT EXISTS repos(repo TEXT PRIMARY KEY, root_path TEXT, head_sha TEXT, updated_at REAL);
CREATE TABLE IF NOT EXISTS registry_files(repo TEXT, path TEXT, content_hash TEXT, PRIMARY KEY(repo, path));
CREATE TABLE IF NOT EXISTS symbol_refs(repo TEXT, symbol_hash TEXT, file_path TEXT, line INTEGER, kind TEXT);
CREATE INDEX IF NOT EXISTS idx_nodes_name ON nodes(name);
CREATE INDEX IF NOT EXISTS idx_nodes_qualified_name ON nodes(qualified_name);
CREATE INDEX IF NOT EXISTS idx_nodes_file_line ON nodes(file_path, start_line);
CREATE INDEX IF NOT EXISTS idx_nodes_lower_name ON nodes(lower_name);
CREATE INDEX IF NOT EXISTS idx_edges_target_kind ON edges(target, kind);
CREATE INDEX IF NOT EXISTS idx_unresolved_file_path ON unresolved_refs(file_path);
"""
_PEP = re.compile(r"[-_.]+")
def pep503(name: str) -> str:
  return _PEP.sub("-", str(name)).lower()
def _split_scip_header(raw: str) -> tuple[list[str], str]:
  parts, buf, i = [], "", 0
  while i < len(raw):
    if raw[i] == " ":
      if i + 1 < len(raw) and raw[i + 1] == " ":
        buf += "  "; i += 2; continue
      parts.append(buf); buf = ""; i += 1
      if len(parts) == 4:
        return parts, raw[i:]
      continue
    buf += raw[i]; i += 1
  if buf:
    parts.append(buf)
  return parts, ""
def symbol_norm(symbol_full: str) -> str | None:
  raw = str(symbol_full or "").strip()
  if not raw or raw.startswith("local "):
    return None
  parts, rest = _split_scip_header(raw)
  if len(parts) < 4:
    return raw
  scheme, manager, pkg, _ver = parts
  pkg_n = pep503(pkg) if manager == "python" or scheme == "scip-python" else pkg
  return " ".join((scheme, manager, pkg_n, rest.strip())).strip()
def symbol_hash(symbol_full: str) -> str | None:
  norm = symbol_norm(symbol_full)
  if not norm:
    return None
  return hashlib.sha256(norm.encode("utf-8")).hexdigest()
def register_symbol(con: sqlite3.Connection, *, repo: str, symbol_full: str, file_path: str = "", line: int = 0, kind: str = "def") -> str | None:
  norm = symbol_norm(symbol_full)
  sh = symbol_hash(symbol_full)
  if not norm or not sh:
    return None
  con.execute("INSERT OR IGNORE INTO repos(repo, root_path, head_sha, updated_at) VALUES (?,?,?,?)", (repo, "", "", time.time()))
  con.execute("INSERT OR REPLACE INTO symbol_defs(symbol_hash, symbol_norm, symbol_full, repo) VALUES (?,?,?,?)", (sh, norm, symbol_full, repo))
  if file_path:
    fp_p = Path(file_path)
    ch = hashlib.sha256(fp_p.read_bytes()).hexdigest()[:16] if fp_p.is_file() and not fp_p.is_symlink() else ""
    con.execute("INSERT OR REPLACE INTO registry_files(repo, path, content_hash) VALUES (?,?,?)", (repo, file_path, ch))
  con.execute("INSERT INTO symbol_refs(repo, symbol_hash, file_path, line, kind) VALUES (?,?,?,?,?)", (repo, sh, file_path, int(line), kind))
  return sh
def bridge_key(kind: str, name: str) -> str:
  return f"{kind}:{name}"
def open_graph(path: Path) -> sqlite3.Connection:
  path = Path(path)
  path.parent.mkdir(parents=True, exist_ok=True)
  con = sqlite3.connect(path)
  con.execute("PRAGMA journal_mode=WAL")
  con.executescript(SCHEMA)
  con.execute("CREATE VIRTUAL TABLE IF NOT EXISTS nodes_fts USING fts5(name, qualified_name, docstring, signature)")
  return con
def index_names(con: sqlite3.Connection) -> set[str]:
  rows = con.execute("SELECT name FROM sqlite_master WHERE type='index' AND name LIKE 'idx_%'").fetchall()
  return {r[0] for r in rows}
def outward_callers(con: sqlite3.Connection, root_id: int, *, max_hops: int = 3, cap: int = 64) -> list[int]:
  sql = """
  WITH RECURSIVE walk(id, hops) AS (
   SELECT ?, 0
   UNION
   SELECT e.source, walk.hops + 1 FROM edges e JOIN walk ON e.target = walk.id
   WHERE walk.hops < ? AND e.kind = 'calls'
  )
  SELECT id FROM walk WHERE id != ? LIMIT ?
  """
  return [int(r[0]) for r in con.execute(sql, (root_id, max_hops, root_id, cap))]
def seed_hub(con: sqlite3.Connection, edges: int = 50000) -> int:
  con.execute("DELETE FROM nodes"); con.execute("DELETE FROM edges")
  con.execute("INSERT INTO nodes(id,name,qualified_name,lower_name,file_path,start_line,kind) VALUES (1,'hub','hub','hub','hub.py',1,'function')")
  rows_n, rows_e = [], []
  for i in range(2, edges + 2):
    rows_n.append((i, f"n{i}", f"n{i}", f"n{i}", "f.py", i, "function"))
    rows_e.append((i, 1, "calls", i, 0, "ast", "f.py"))
  con.executemany("INSERT INTO nodes(id,name,qualified_name,lower_name,file_path,start_line,kind) VALUES (?,?,?,?,?,?,?)", rows_n)
  con.executemany("INSERT INTO edges(source,target,kind,line_key,col_key,provenance,source_file_path) VALUES (?,?,?,?,?,?,?)", rows_e)
  con.commit()
  return 1
def graph_slice(query: str, root: Path, *, db_path: Path | None = None, spill_dir: Path | None = None, overlay_db: Path | None = None) -> str:
  root = Path(root)
  candidates = [Path(db_path)] if db_path else [root / ".chaos-engine-user" / "codegraph.sqlite", root / ".chaos-engine-state" / "codegraph.sqlite"]
  db = next((c for c in candidates if c.is_file() and not c.is_symlink()), None)
  ov_path = Path(overlay_db) if overlay_db else (root / ".chaos-engine-state" / "codegraph-overlay.sqlite")
  dirty_syms: set[str] = set()
  if ov_path.is_file() and not ov_path.is_symlink():
    ov_con = sqlite3.connect(f"file:{quote(ov_path.resolve().as_posix(), safe='/:')}?mode=ro", uri=True)
    try:
      dirty_syms = {str(r[0]) for r in ov_con.execute("SELECT symbol FROM overlay").fetchall()}
    except sqlite3.Error:
      dirty_syms = set()
    finally:
      ov_con.close()
  if db is not None:
    con = sqlite3.connect(f"file:{quote(db.resolve().as_posix(), safe='/:')}?mode=ro", uri=True)
    try:
      q = str(query or "").strip()
      rows = con.execute("SELECT id, name, file_path, start_line, kind FROM nodes WHERE lower_name LIKE ? OR qualified_name LIKE ? LIMIT 12", (f"%{q.lower()}%", f"%{q}%")).fetchall()
      if rows:
        lines = []
        for nid, name, fp, sl, kind in rows:
          callers = outward_callers(con, int(nid), max_hops=2, cap=12)
          c_info = []
          if callers:
            ph = ",".join("?" * len(callers))
            for cname, cfp, csl in con.execute(f"SELECT name, file_path, start_line FROM nodes WHERE id IN ({ph})", callers):
              c_info.append(f"{cname}@{cfp}:{csl}")
          tag = " [dirty-overlay]" if str(name) in dirty_syms else ""
          lines.append(f"{kind} {name}{tag} {fp}:{sl} blast={len(callers)}" + (f" callers=[{', '.join(c_info[:6])}]" if c_info else ""))
        packet = "\n".join(lines)
        if dirty_syms:
          from runtime.dirty_graph_overlay import code_answer
          code_answer({"slice": packet, "completeness_signal": {"dirty_overlay_syms": len(dirty_syms)}}, indexed=True)
        if len(packet.encode("utf-8")) > 3950 and spill_dir is not None:
          sd = Path(spill_dir); sd.mkdir(parents=True, exist_ok=True)
          sp = sd / f"explore-{hashlib.sha256(q.encode()).hexdigest()[:12]}.txt"
          sp.write_text(packet, encoding="utf-8")
          return packet[:3800] + f"\n[spilled:{sp}]"
        return packet[:3950]
    finally:
      con.close()
  files = [p for p in root.rglob("*") if p.is_file() and ".git" not in p.parts]
  n = len(files)
  if n < 150:
    cap, limit = 13000, 4
  elif n < 500:
    cap, limit = 18000, 5
  else:
    cap, limit = 24000, 8
  if n < 500:
    return f"tiny repo ({n} files): read the file or run rg for {query}"[:cap]
  needle = str(query or "").casefold()
  hits = []
  for path in files:
    if path.suffix != ".py" or len(hits) >= limit:
      continue
    try:
      lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError):
      continue
    for i, line in enumerate(lines, 1):
      if needle and needle in line.casefold():
        hits.append(f"{path.relative_to(root).as_posix()}:{i}\t{line}")
        break
  text = "\n".join(hits) or f"no graph hit for {query}"
  if len(text.encode("utf-8")) > 24576 and spill_dir is not None:
    sd = Path(spill_dir); sd.mkdir(parents=True, exist_ok=True)
    sp = sd / f"explore-{hashlib.sha256(str(query).encode()).hexdigest()[:12]}.txt"
    sp.write_text(text, encoding="utf-8")
    return text[:3800] + f"\n[spilled:{sp}]"
  return text[:cap]
def hub_p95_ms(con: sqlite3.Connection, root_id: int, draws: int = 20) -> float:
  samples = []
  for _ in range(draws):
    t0 = time.perf_counter()
    outward_callers(con, root_id)
    samples.append((time.perf_counter() - t0) * 1000)
  samples.sort()
  return samples[min(len(samples) - 1, int(len(samples) * 0.95))]
