"""SQLite WAL code graph, PEP 503 symbol_norm, and outward CTEs (#1126)."""
from __future__ import annotations
import hashlib, re, sqlite3, time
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


def symbol_norm(symbol_full: str) -> str | None:
    raw = str(symbol_full or "").strip()
    if not raw or raw.startswith("local "):
        return None
    parts = raw.split(" ")
    if len(parts) < 5:
        return raw
    scheme, manager, pkg, _ver, *desc = parts
    pkg_n = pep503(pkg) if manager == "python" or scheme == "scip-python" else pkg
    return " ".join((scheme, manager, pkg_n, " ".join(desc))).strip()


def symbol_hash(symbol_full: str) -> str | None:
    norm = symbol_norm(symbol_full)
    if not norm:
        return None
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:32]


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


def graph_slice(query: str, root: Path) -> str:
    root = Path(root)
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
    return text[:cap]


def hub_p95_ms(con: sqlite3.Connection, root_id: int, draws: int = 20) -> float:
    samples = []
    for _ in range(draws):
        t0 = time.perf_counter()
        outward_callers(con, root_id)
        samples.append((time.perf_counter() - t0) * 1000)
    samples.sort()
    return samples[min(len(samples) - 1, int(len(samples) * 0.95))]
