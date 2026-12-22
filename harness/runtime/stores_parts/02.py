"""Project MemPalace config aligned to the palace that is already on disk.
The installer writes ``chaos-engine/mempalace-config/config.json`` next to the
shared git dir. ``tool.py retrieve`` points ``MEMPALACE_CONFIG_DIR`` there.
The embedder in that file is the palace identity (MiniLM unless the drawers
were built with another model). This module never switches a palace onto
EmbeddingGemma 2 and never downloads a model.
"""
from __future__ import annotations
import ast
import json
import os
import socket
import sqlite3
import stat
import threading
import time
from pathlib import Path
PALACE_EMBEDDERS = frozenset(
    {"minilm", "embeddinggemma", "embeddinggemma2", "openai-compat"}
)
_DRAWERS_KEY = "embedder_model:mempalace_drawers"
def mempalace_project_config_dir(cwd: Path) -> Path:
    """Directory retrieve exports as ``MEMPALACE_CONFIG_DIR``."""
    common = resolve_common_dir(cwd)
    if common is not None:
        return common / "chaos-engine" / "mempalace-config"
    return Path(cwd).resolve() / "chaos-engine" / "mempalace-config"
def palace_embedder_identity(palace: Path) -> str | None:
    """Embedder recorded on the drawers collection, or None when it is absent."""
    database = Path(palace) / "sqlite_exact.sqlite3"
    if not database.is_file():
        return None
    try:
        connection = sqlite3.connect(f"{database.resolve().as_uri()}?mode=ro", uri=True)
    except sqlite3.Error:
        return None
    try:
        try:
            rows = connection.execute(
                "SELECT key, value FROM meta WHERE key LIKE 'embedder_model:%'"
            ).fetchall()
        except sqlite3.Error:
            return None
    finally:
        connection.close()
    found: dict[str, str] = {}
    for key, value in rows:
        text = str(value or "").strip().lower()
        if text:
            found[str(key)] = text
    chosen = found.get(_DRAWERS_KEY) or next(iter(found.values()), "")
    if chosen not in PALACE_EMBEDDERS:
        return None
    return chosen
def _read_config(path: Path) -> dict[str, object]:
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return {}
    return loaded if isinstance(loaded, dict) else {}
def ensure_mempalace_project_config(cwd: Path) -> dict[str, object]:
    """Write backend and embedder so they match the palace. Palace identity wins.
    A missing palace keeps MiniLM, which is the model MemPalace uses until a
    palace records another identity. An existing ``embedding_model`` that names
    a different model is replaced. Other keys are left in place.
    """
    palace = resolve_palace(cwd)
    identity = palace_embedder_identity(palace) or "minilm"
    directory = mempalace_project_config_dir(cwd)
    path = directory / "config.json"
    if path.is_symlink():
        return {"status": "skipped", "reason": "config-symlink", "embeddingModel": identity}
    current = _read_config(path) if path.is_file() else {}
    updated = dict(current)
    updated["backend"] = resolve_palace_backend(cwd)
    updated["embedding_model"] = identity
    if path.is_file() and updated == current:
        return {"status": "aligned", "embeddingModel": identity, "wrote": False}
    directory.mkdir(parents=True, exist_ok=True)
    temporary = directory / f".config.json.{os.getpid()}.tmp"
    temporary.write_text(json.dumps(updated, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(temporary, path)
    return {"status": "aligned", "embeddingModel": identity, "wrote": True}
def mempalace_config_gap(cwd: Path) -> str | None:
    """``missing`` or ``disagree`` when the project config does not match the palace.
    No palace identity yet is not a gap: install has not recorded an embedder.
    """
    identity = palace_embedder_identity(resolve_palace(cwd))
    if identity is None:
        return None
    path = mempalace_project_config_dir(cwd) / "config.json"
    if path.is_symlink() or not path.is_file():
        return "missing"
    loaded = _read_config(path)
    backend = str(loaded.get("backend") or "").strip().lower()
    model = str(loaded.get("embedding_model") or "").strip().lower()
    if backend != resolve_palace_backend(cwd) or model != identity:
        return "disagree"
    return None
_LOOPBACK_BINDS = frozenset({"127.0.0.1", "::1", "localhost"})
_PUBLIC_BINDS = frozenset({"0.0.0.0", "::", "*"})
def brain_config_path(home: Path) -> Path:
    """User brain config. Absent means the node is off."""
    return Path(home) / ".config" / "chaos-engine" / "brain.json"
def _brain_word(document: object) -> str:
    if not isinstance(document, dict):
        return "error"
    bind = document.get("bind")
    if not isinstance(bind, str):
        return "error"
    host = bind.strip().lower()
    if host in _LOOPBACK_BINDS:
        return "local"
    if not host or host in _PUBLIC_BINDS:
        return "error"
    return "remote"
def brain_status(home: Path | None = None) -> str:
    """Print ``off``, ``local``, ``remote``, or ``error``. No socket when unconfigured."""
    root = _user_home() if home is None else Path(home)
    path = brain_config_path(root)
    if not path.is_file():
        print("off")
        return "off"
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        print("error")
        return "error"
    word = _brain_word(document)
    print(word)
    return word
def _loopback_bind(host: str) -> str:
    text = str(host or "").strip().lower()
    if text == "localhost":
        text = "127.0.0.1"
    if text not in {"127.0.0.1", "::1"}:
        raise ValueError("fact bank binds to localhost only")
    return text
class FactBank:
    """One in-process fact bank bound to a loopback address."""
    def __init__(self, host: str, port: int) -> None:
        family = socket.AF_INET6 if host == "::1" else socket.AF_INET
        self._server = socket.socket(family, socket.SOCK_STREAM)
        self._server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if host == "::1":
            self._server.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
        self._server.bind((host, port))
        bound = self._server.getsockname()
        self.host = bound[0]
        self.port = int(bound[1])
        if self.host not in {"127.0.0.1", "::1"}:
            self._server.close()
            raise ValueError("fact bank binds to localhost only")
        self._facts: list[dict[str, str]] = []
        self._closed = False
        self._server.listen(8)
        self._server.settimeout(0.2)
        self._thread = threading.Thread(target=self._accept, name="fact-bank", daemon=True)
        self._thread.start()
    def close(self) -> None:
        self._closed = True
        try:
            self._server.close()
        except OSError:
            pass
        self._thread.join(timeout=2)
    def _accept(self) -> None:
        while not self._closed:
            try:
                conn, _addr = self._server.accept()
            except OSError:
                continue
            try:
                self._handle(conn)
            except OSError:
                pass
            finally:
                conn.close()
    def _handle(self, conn: socket.socket) -> None:
        conn.settimeout(2)
        data = b""
        while b"\n" not in data:
            piece = conn.recv(4096)
            if not piece:
                break
            data += piece
            if len(data) > 65536:
                return
        try:
            request = json.loads(data.split(b"\n", 1)[0].decode("utf-8"))
        except (UnicodeError, json.JSONDecodeError):
            conn.sendall(b'{"ok":false}\n')
            return
        if not isinstance(request, dict):
            conn.sendall(b'{"ok":false}\n')
            return
        response = self._dispatch(request)
        conn.sendall((json.dumps(response, separators=(",", ":")) + "\n").encode("utf-8"))
    def _dispatch(self, request: dict[str, object]) -> dict[str, object]:
        project = str(request.get("project") or "")
        if request.get("op") == "save":
            scope = str(request.get("scope") or "")
            if scope not in {"user", "project"}:
                return {"ok": False}
            self._facts.append({
                "project": project,
                "scope": scope,
                "text": str(request.get("text") or ""),
            })
            return {"ok": True}
        if request.get("op") == "retrieve":
            query = str(request.get("query") or "")
            if "scope" in request:
                want = request.get("scope")
                if want not in {"user", "project"}:
                    return {"ok": False}
            else:
                want = None
            hits = []
            for row in self._facts:
                if query and query not in row["text"]:
                    continue
                if want == "project" and (row["scope"] != "project" or row["project"] != project):
                    continue
                if want == "user" and row["scope"] != "user":
                    continue
                hits.append(row)
            return {"ok": True, "hits": hits}
        return {"ok": False}
def serve_fact_bank(host: str = "127.0.0.1", port: int = 0) -> FactBank:
    """Listen on loopback only. ``0.0.0.0`` and other public hosts are refused."""
    return FactBank(_loopback_bind(host), port)
def _fact_call(bank: FactBank, payload: dict[str, object]) -> dict[str, object]:
    sock = socket.create_connection((bank.host, bank.port), timeout=2)
    try:
        sock.sendall(json.dumps(payload).encode("utf-8") + b"\n")
        sock.shutdown(socket.SHUT_WR)
        chunks: list[bytes] = []
        while True:
            piece = sock.recv(4096)
            if not piece:
                break
            chunks.append(piece)
    finally:
        sock.close()
    document = json.loads(b"".join(chunks).decode("utf-8"))
    if not isinstance(document, dict):
        raise RuntimeError("fact bank returned a non-object")
    return document
def fact_save(bank: FactBank, project: Path, scope: str, text: str) -> None:
    response = _fact_call(bank, {
        "op": "save",
        "project": str(Path(project).resolve()),
        "scope": scope,
        "text": text,
    })
    if not response.get("ok"):
        raise RuntimeError("fact save failed")
def fact_retrieve(
    bank: FactBank, project: Path, query: str, scope: str | None = None,
) -> list[dict[str, str]]:
    """Labelled hits. ``scope="project"`` returns only that project's facts."""
    payload: dict[str, object] = {
        "op": "retrieve",
        "project": str(Path(project).resolve()),
        "query": query,
    }
    if scope is not None:
        payload["scope"] = scope
    response = _fact_call(bank, payload)
    hits = response.get("hits")
    if not response.get("ok") or not isinstance(hits, list):
        raise RuntimeError("fact retrieve failed")
    return hits
def graph_edges(cwd: Path) -> list[dict[str, object]]:
    """Edges in this repository's Graphify graph. Other repositories are invisible."""
    path = resolve_graph_out(cwd) / "graph.json"
    if path.is_symlink() or not path.is_file():
        return []
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return []
    if not isinstance(document, dict):
        return []
    edges = document.get("edges") if isinstance(document.get("edges"), list) else document.get("links")
    if not isinstance(edges, list):
        return []
    return [edge for edge in edges if isinstance(edge, dict)]
def write_graph_edge(cwd: Path, edge: dict[str, object]) -> None:
    """Append one edge atomically while preserving the full graph.json envelope."""
    out = resolve_graph_out(cwd)
    out.mkdir(parents=True, exist_ok=True)
    path = out / "graph.json"
    if path.is_symlink():
        raise ValueError("graph.json must not be a symlink")
    document: dict[str, object] = {}
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                document = dict(loaded)
        except (OSError, UnicodeError, json.JSONDecodeError):
            document = {}
    edge_copy = dict(edge)
    if isinstance(document.get("edges"), list):
        edges = [item for item in document["edges"] if isinstance(item, dict)]
        edges.append(edge_copy)
        document["edges"] = edges
    elif isinstance(document.get("links"), list):
        links = [item for item in document["links"] if isinstance(item, dict)]
        links.append(edge_copy)
        document["links"] = links
    else:
        document["edges"] = [edge_copy]
    temporary = out / f".graph.json.{os.getpid()}.tmp"
    temporary.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(temporary, path)
def _init_knowledge_graph_db(palace: Path) -> Path:
    """Initialize full KG SQLite schema (nodes, triples, tunnels), indexes, WAL, and busy_timeout."""
    palace.mkdir(parents=True, exist_ok=True)
    path = palace / "knowledge_graph.sqlite3"
    bridge = _ce_load_module("_ce_brain_bridge_kg", Path(__file__).resolve().with_name("brain_bridge.py"))
    connection = sqlite3.connect(path, timeout=5.0)
    try:
        bridge.ensure_kg_schema(connection)
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS graphify_edges(
              id INTEGER PRIMARY KEY,
              subject TEXT, predicate TEXT, object TEXT,
              valid_at TEXT NOT NULL, invalid_at TEXT,
              created_at TEXT NOT NULL, expired_at TEXT,
              superseded_by_edge_id INTEGER
            );
            CREATE TABLE IF NOT EXISTS source_lineage(
              source_relpath TEXT PRIMARY KEY,
              content_sha256 TEXT, extractor_ver TEXT,
              target_row_keys_json TEXT, updated_at TEXT
            );
            """
        )
        connection.commit()
    finally:
        connection.close()
    return path
def _open_refresh_log(cwd: Path, max_bytes: int = 256 * 1024):
    """Open bounded logs/stores-refresh.log under workspace state dir for background refresh output."""
    log_path = _stores_state_dir(cwd) / "logs" / "stores-refresh.log"
    try:
        if log_path.is_symlink():
            return None
        log_path.parent.mkdir(parents=True, exist_ok=True)
        if log_path.is_file() and log_path.stat().st_size > max_bytes:
            log_path.write_bytes(log_path.read_bytes()[-(max_bytes // 2) :])
        return open(log_path, "ab")
    except OSError:
        return None
_DELTA_CODE_DEF_RE = re.compile(
    r"^\s*(?:export\s+)?(?:public\s+|private\s+|protected\s+)?(?:async\s+)?(?:class|interface|struct|enum|trait|record|function|func|fn|def)\s+([A-Za-z_][A-Za-z0-9_]*)",
    re.MULTILINE,
)
_DELTA_MD_HEADING_RE = re.compile(r"^#{1,3}\s+(.+?)\s*$", re.MULTILINE)
_DELTA_WIKILINK_RE = re.compile(r"\[\[([^\]|#]+)")
def _safe_delta_rel(root: Path, raw: object) -> str:
    rel = str(raw or "").strip().replace("\\", "/")
    while rel.startswith("./"):
        rel = rel[2:]
    if not rel or rel.startswith("/"):
        return ""
    p = Path(rel)
    if p.is_absolute() or ".." in p.parts:
        return ""
    try:
        resolved_root = root.resolve()
        candidate = root / rel
        if candidate.exists() or candidate.is_symlink():
            if not candidate.resolve().is_relative_to(resolved_root):
                return ""
    except OSError:
        return ""
    return rel
def _write_worktree_graph_delta(cwd: Path, kept: list[str]) -> Path:
    """Build a lightweight AST/doc/code graph delta overlay for changed and deleted worktree files."""
    root, nodes, edges = Path(cwd).resolve(), [], []
    safe_kept: list[str] = []
    for raw in kept:
        rel = _safe_delta_rel(root, raw)
        if not rel:
            continue
        safe_kept.append(rel)
        target = root / rel
        if not target.is_file() or target.is_symlink():
            continue
        fid = f"file:{rel}"
        nodes.append({"id": fid, "label": target.name, "source_file": rel, "kind": "file"})
        suf = target.suffix.casefold()
        if suf == ".py":
            try:
                tree = ast.parse(target.read_text(encoding="utf-8", errors="ignore"), filename=rel)
            except (OSError, SyntaxError, ValueError):
                continue
            for n in ast.iter_child_nodes(tree):
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    sid = f"{rel}::{n.name}"
                    nodes.append({"id": sid, "label": n.name, "source_file": rel, "line": int(getattr(n, "lineno", 1)), "kind": "class" if isinstance(n, ast.ClassDef) else "function"})
                    edges.append({"source": fid, "target": sid, "relation": "defines"})
                elif isinstance(n, ast.Import):
                    edges.extend({"source": fid, "target": a.name, "relation": "imports"} for a in n.names if a.name)
                elif isinstance(n, ast.ImportFrom) and n.module:
                    edges.append({"source": fid, "target": n.module, "relation": "imports"})
        elif suf == ".md":
            try:
                text = target.read_text(encoding="utf-8", errors="ignore")[:32768]
            except OSError:
                continue
            for idx, m in enumerate(_DELTA_MD_HEADING_RE.finditer(text)):
                if idx >= 8:
                    break
                heading = m.group(1).strip()[:80]
                sid = f"{rel}::h:{heading}"
                nodes.append({"id": sid, "label": heading, "source_file": rel, "line": text[: m.start()].count("\n") + 1, "kind": "heading"})
                edges.append({"source": fid, "target": sid, "relation": "documents"})
            for wl in list(dict.fromkeys(m.group(1).strip() for m in _DELTA_WIKILINK_RE.finditer(text)))[:16]:
                edges.append({"source": fid, "target": f"docs:{wl}", "relation": "links_to"})
        elif suf in {".ts", ".tsx", ".js", ".jsx", ".java", ".kt", ".go", ".rs", ".cs"}:
            try:
                text = target.read_text(encoding="utf-8", errors="ignore")[:32768]
            except OSError:
                continue
            for idx, m in enumerate(_DELTA_CODE_DEF_RE.finditer(text)):
                if idx >= 20:
                    break
                sym = m.group(1).strip()
                sid = f"{rel}::{sym}"
                nodes.append({"id": sid, "label": sym, "source_file": rel, "line": text[: m.start()].count("\n") + 1, "kind": "symbol"})
                edges.append({"source": fid, "target": sid, "relation": "defines"})
    state = _stores_state_dir(root)
    state.mkdir(parents=True, exist_ok=True)
    delta_path = state / "graph-delta.json"
    tmp = state / f".graph-delta.json.{os.getpid()}.tmp"
    tmp.write_text(json.dumps({"schemaVersion": 1, "updatedAt": int(time.time()), "files": safe_kept, "nodes": nodes, "edges": edges}, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, delta_path)
    return delta_path
def refresh_graph_staleness_metadata(cwd: Path, changed_paths: list[str] | None = None) -> dict[str, object]:
    """Refresh diff-scoped Graphify delta & staleness metadata without requiring the graphify CLI."""
    root = Path(cwd).resolve()
    kept = [r for r in (_safe_delta_rel(root, p) for p in (changed_paths or [])) if r][:50]
    delta_path = _write_worktree_graph_delta(root, kept)
    state = _stores_state_dir(root)
    state.mkdir(parents=True, exist_ok=True)
    stale_path = state / "graph-staleness.json"
    fresh, detail = graph_freshness(root)
    payload = {
        "schemaVersion": 1,
        "updatedAt": int(time.time()),
        "fresh": bool(fresh),
        "detail": str(detail),
        "changedFiles": kept,
        "deltaPath": delta_path.as_posix(),
    }
    tmp = state / f".graph-staleness.json.{os.getpid()}.tmp"
    tmp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, stale_path)
    return payload
KMW_EXCLUDE_START = "# CHAOSENGINE-KMW:START"
KMW_EXCLUDE_END = "# CHAOSENGINE-KMW:END"
KMW_EXCLUDE_PATTERNS = (
    "/.chaos-engine-user/",
    "/.chaos-engine-state/",
    "/.memory/",
    "/.mempalace/",
    "/graphify-out/",
    "/.agents/",
)
_KMW_MEMORY_SCHEMAS = (
    "config.schema.json",
    "object.schema.json",
    "relation.schema.json",
    "event.schema.json",
    "patch.schema.json",
)
def _is_protected_kmw_checkout(project: Path) -> bool:
    items = [item for item in os.environ.get("CHAOS_ENGINE_PROTECTED_CHECKOUTS", "").split(os.pathsep) if item]
    if not items:
        return False
    try:
        resolved = project.resolve()
    except OSError:
        resolved = project
    for item in items:
        cand = Path(item)
        if project == cand:
            return True
        try:
            cand_resolved = cand.resolve()
        except OSError:
            continue
        if resolved == cand_resolved or cand_resolved in resolved.parents:
            return True
    return False
def _is_kmw_link(path: Path) -> bool:
    try:
        if path.is_symlink():
            return True
        return bool(getattr(os.lstat(path), "st_file_attributes", 0) & 0x400)
    except FileNotFoundError:
        return False
    except OSError:
        return True
def _has_link_ancestor(path: Path, stop: Path) -> bool:
    cur = path
    stop_abs = Path(os.path.normpath(os.path.abspath(str(stop))))
    while True:
        if _is_kmw_link(cur):
            return True
        if Path(os.path.normpath(os.path.abspath(str(cur)))) == stop_abs or cur.parent == cur:
            return False
        cur = cur.parent
def _resolve_kmw_git_roots(root: Path) -> tuple[Path | None, Path | None, str]:
    if "GIT_DIR" in os.environ or "GIT_WORK_TREE" in os.environ:
        return None, None, "git-env"
    if not root.exists():
        return None, None, "missing"
    if _is_kmw_link(root) or not root.is_dir():
        return None, None, "symlink" if _is_kmw_link(root) else "missing"
    lex = Path(os.path.abspath(str(root)))
    wt_root = next((c for c in (lex, *lex.parents) if (c / ".git").is_dir() or (c / ".git").is_file() or _is_kmw_link(c / ".git")), None)
    if wt_root is None:
        return None, None, "not-git" if resolve_common_dir(root) is None else "bare"
    if _has_link_ancestor(lex, wt_root) or _is_kmw_link(wt_root / ".git"):
        return None, None, "symlink"
    common = resolve_common_dir(wt_root)
    if common is None:
        return None, None, "not-git"
    resolved = lex.resolve()
    common_resolved = common.resolve()
    if resolved == common_resolved or resolved.is_relative_to(common_resolved):
        return None, None, "bare"
    return wt_root, common_resolved, "ok"
def _norm_exclude_entry(line: str) -> tuple[str, bool]:
    text = line.strip()
    if not text or text.startswith("#"):
        return "", False
    negated = text.startswith("!")
    if negated:
        text = text[1:].strip()
    return text.strip("/"), negated
def _parse_marked_blocks(text: str, start: str, end: str) -> tuple[str, list[str], bool]:
    kept: list[str] = []
    inner: list[str] = []
    buf: list[str] = []
    in_block = False
    for raw in text.splitlines(keepends=True):
        stripped = raw.strip()
        if not in_block:
            if stripped == start:
                in_block = True
                buf = []
            else:
                kept.append(raw)
        elif stripped == start:
            return text, [], True
        elif stripped == end:
            inner.extend(ln.strip() for ln in buf if ln.strip())
            in_block = False
            buf = []
        else:
            buf.append(raw)
    if in_block:
        return text, [], True
    return "".join(kept), inner, False
def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    existing_mode: int | None = None
    try:
        st = os.lstat(path)
        if stat.S_ISREG(st.st_mode):
            existing_mode = stat.S_IMODE(st.st_mode) & 0o777
    except FileNotFoundError:
        pass
    mode = 0o644 if existing_mode is None else existing_mode
    tmp = path.parent / f".{path.name}.{os.getpid()}.{secrets.token_hex(6)}.tmp"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    fd = os.open(tmp, flags, mode)
    try:
        try:
            if existing_mode is not None and hasattr(os, "fchmod"):
                os.fchmod(fd, existing_mode)
            handle = os.fdopen(fd, "w", encoding="utf-8", newline="")
        except BaseException:
            os.close(fd)
            raise
        with handle:
            handle.write(text)
        os.replace(tmp, path)
    except BaseException:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        raise
def _load_kmw_overlay_mod():
    return _ce_load_module("_ce_user_overlay_kmw", Path(__file__).resolve().with_name("user_overlay.py"))
def ensure_kmw_exclude(
    project: Path,
    *,
    _common: Path | None = None,
    _patterns: tuple[str, ...] | None = None,
    _drop: tuple[str, ...] = (),
) -> dict[str, object]:
    """Ensure local git ``info/exclude`` covers root-anchored KMW dirs without editing ``.gitignore``."""
    proj = Path(project)
    if _common is None:
        wt_root, common, state = _resolve_kmw_git_roots(proj)
        if wt_root is None or common is None:
            return {"status": "skipped", "reason": state}
    else:
        common = _common
    if _is_protected_kmw_checkout(proj) or _is_protected_kmw_checkout(common):
        return {"status": "skipped", "reason": "protected"}
    excl = common / "info" / "exclude"
    if _has_link_ancestor(excl, common):
        return {"status": "skipped", "reason": "symlink", "path": str(excl)}
    if excl.exists() and not excl.is_file():
        return {"status": "skipped", "reason": "not-file", "path": str(excl)}
    if excl.exists() and not os.access(excl, os.W_OK):
        return {"status": "skipped", "reason": "readonly", "path": str(excl)}
    patterns = KMW_EXCLUDE_PATTERNS if _patterns is None else _patterns
    try:
        existing = excl.read_bytes().decode("utf-8") if excl.is_file() else ""
    except (UnicodeError, ValueError) as exc:
        return {"status": "skipped", "reason": "encoding", "detail": str(exc)}
    except OSError as exc:
        return {"status": "skipped", "reason": "readonly", "detail": str(exc)}
    kept, block_items, malformed = _parse_marked_blocks(existing, KMW_EXCLUDE_START, KMW_EXCLUDE_END)
    drop_norms = {_norm_exclude_entry(p)[0] for p in _drop}
    pruned_items = [ln for ln in block_items if _norm_exclude_entry(ln)[0] not in drop_norms]
    present: set[str] = set()
    negated: set[str] = set()
    for ln in existing.splitlines():
        norm, is_neg = _norm_exclude_entry(ln)
        if not norm:
            continue
        (negated if is_neg else present).add(norm)
    missing = [pat for pat in patterns if (n := _norm_exclude_entry(pat)[0]) not in present and n not in negated]
    if not missing and pruned_items == block_items:
        return {"status": "ok", "wrote": False, "path": str(excl), "added": []}
    if malformed:
        return {"status": "skipped", "reason": "malformed-block", "path": str(excl)}
    eol = "\r\n" if "\r\n" in existing else "\n"
    entries = list(dict.fromkeys([*pruned_items, *missing]))
    body = kept
    if entries:
        if body and not body.endswith(("\n", "\r")):
            body += eol
        body += eol.join([KMW_EXCLUDE_START, *entries, KMW_EXCLUDE_END]) + eol
    try:
        _atomic_write_text(excl, body)
        return {"status": "ok", "wrote": True, "path": str(excl), "added": missing}
    except OSError as exc:
        return {"status": "skipped", "reason": "readonly", "detail": str(exc)}
def remove_kmw_exclude(project: Path) -> bool:
    """Remove only well-formed ``CHAOSENGINE-KMW`` blocks from local git ``info/exclude``."""
    proj = Path(project)
    if _is_protected_kmw_checkout(proj):
        return False
    wt_root, common, _state = _resolve_kmw_git_roots(proj)
    if (
        wt_root is None
        or common is None
        or _is_protected_kmw_checkout(wt_root)
        or _is_protected_kmw_checkout(common)
        or (common.name == ".git" and _is_protected_kmw_checkout(common.parent))
    ):
        return False
    excl = common / "info" / "exclude"
    if _has_link_ancestor(excl, common) or not excl.is_file() or not os.access(excl, os.W_OK):
        return False
    try:
        existing = excl.read_bytes().decode("utf-8")
        kept, _, malformed = _parse_marked_blocks(existing, KMW_EXCLUDE_START, KMW_EXCLUDE_END)
        if malformed or kept == existing:
            return False
        _atomic_write_text(excl, kept)
        return True
    except (OSError, UnicodeError, ValueError) as exc:
        sys.stderr.write(f"warning: kmw exclude cleanup skipped: {exc}\n")
        return False
def _ensure_kmw_kg(project: Path) -> dict[str, object]:
    try:
        for var in ("CHAOS_ENGINE_MEMPALACE", "SHA" + "FT_MEMPALACE"):
            raw = os.environ.get(var, "").strip()
            if raw and _is_kmw_link(Path(raw).expanduser()):
                return {"status": "skipped", "reason": "symlink", "path": raw}
        palace = resolve_palace(project)
        kg_path = palace / "knowledge_graph.sqlite3"
        if _is_protected_kmw_checkout(palace):
            return {"status": "skipped", "reason": "protected", "path": str(kg_path)}
        if _has_link_ancestor(kg_path, palace.parent) or any(
            _is_kmw_link(palace / f"knowledge_graph.sqlite3{sfx}") for sfx in ("-wal", "-shm")
        ):
            return {"status": "skipped", "reason": "symlink", "path": str(kg_path)}
        if kg_path.is_file() and kg_path.stat().st_size > 0:
            return {"status": "exists", "wrote": False, "path": str(kg_path)}
        _init_knowledge_graph_db(palace)
        return {"status": "ok", "wrote": True, "path": str(kg_path)}
    except (OSError, sqlite3.Error, ImportError, RuntimeError, ValueError) as exc:
        return {"status": "skipped", "reason": "error", "detail": str(exc)}
def _memory_schema_dir() -> Path | None:
    base = Path(__file__).resolve().parents[1]
    for cand in (base / "schemas" / "memory-v5", base / "assets" / "memory-v5"):
        if cand.is_dir() and all((cand / name).is_file() for name in _KMW_MEMORY_SCHEMAS):
            return cand
    return None
def _ensure_kmw_memory_config(project: Path) -> dict[str, object]:
    mem_dir = project / ".memory"
    cfg = mem_dir / "config.json"
    schema_dst = mem_dir / "schema"
    events = mem_dir / "events.jsonl"
    subdirs = (mem_dir, schema_dst, mem_dir / "memory", mem_dir / "relations")
    keeps = (mem_dir / "memory" / ".gitkeep", mem_dir / "relations" / ".gitkeep")
    schema_files = tuple(schema_dst / name for name in _KMW_MEMORY_SCHEMAS)
    if any(_has_link_ancestor(d, project) for d in subdirs):
        return {"status": "skipped", "reason": "symlink", "path": str(cfg)}
    if any(d.exists() and not d.is_dir() for d in subdirs):
        return {"status": "skipped", "reason": "invalid-entry", "path": str(cfg)}
    if any(_has_link_ancestor(p, project) for p in (cfg, events, *keeps, *schema_files)):
        return {"status": "skipped", "reason": "symlink", "path": str(cfg)}
    if cfg.exists():
        return {"status": "exists", "wrote": False, "path": str(cfg)}
    if any(f.exists() and not f.is_file() for f in (events, *keeps, *schema_files)):
        return {"status": "skipped", "reason": "invalid-entry", "path": str(cfg)}
    schema_src = _memory_schema_dir()
    if schema_src is None:
        return {"status": "skipped", "reason": "schema-missing", "path": str(cfg)}
    created_dirs = [d for d in subdirs if not d.exists()]
    created_files: list[Path] = []
    try:
        for name in _KMW_MEMORY_SCHEMAS:
            dst = schema_dst / name
            if not dst.exists():
                _atomic_write_text(dst, (schema_src / name).read_text(encoding="utf-8"))
                created_files.append(dst)
        for target in (events, *keeps):
            if not target.exists():
                _atomic_write_text(target, "")
                created_files.append(target)
        project_name = project.name.strip() or resolve_primary_root(project).name.strip() or "project"
        normalized = re.sub(r"[^a-z0-9]+", "-", project_name.casefold()).strip("-") or "project"
        payload = {
            "version": 5,
            "project": {"id": f"project.{normalized}", "name": project_name},
            "memory": {"autoIndex": True, "defaultTokenBudget": 6000},
        }
        _atomic_write_text(cfg, json.dumps(payload, indent=2, sort_keys=True) + "\n")
        return {"status": "ok", "wrote": True, "path": str(cfg)}
    except (OSError, UnicodeError) as exc:
        for f in reversed(created_files):
            try:
                f.unlink()
            except OSError:
                pass
        for d in reversed(created_dirs):
            try:
                d.rmdir()
            except OSError:
                pass
        return {"status": "skipped", "reason": "readonly", "detail": str(exc)}
def _ensure_kmw_wiki(project: Path, *, overlay_mod=None) -> dict[str, object]:
    try:
        raw_env = os.environ.get("CHAOS_ENGINE_USER_OVERLAY", "").strip()
        if raw_env and _is_kmw_link(Path(raw_env).expanduser()):
            return {"status": "skipped", "reason": "symlink", "path": raw_env}
        mod = overlay_mod if overlay_mod is not None else _load_kmw_overlay_mod()
        if not mod.vault_mode(project):
            return {"status": "skipped", "reason": "vault-disabled"}
        rel = mod.overlay_rel(project)
        is_abs = Path(rel).is_absolute()
        lex_overlay = Path(rel) if is_abs else (project / rel)
        stop = lex_overlay.parent if is_abs else project
        index_path = lex_overlay / "wiki" / "index.md"
        if _has_link_ancestor(index_path, stop):
            return {"status": "skipped", "reason": "symlink", "path": str(index_path)}
        overlay = mod.project_overlay(project)
        index_path = overlay / "wiki" / "index.md"
        if _is_protected_kmw_checkout(overlay):
            return {"status": "skipped", "reason": "protected", "path": str(index_path)}
        if index_path.is_file():
            return {"status": "exists", "wrote": False, "path": str(index_path)}
        mod.ensure_skeleton(overlay)
        return {"status": "ok", "wrote": index_path.is_file(), "path": str(index_path)}
    except (OSError, ImportError, RuntimeError, ValueError, TypeError) as exc:
        return {"status": "skipped", "reason": "error", "detail": str(exc)}
def _is_tracked_adopter(wt_root: Path) -> bool:
    try:
        cm = _ce_load_module("_ce_consumer_kmw", Path(__file__).resolve().with_name("consumer_mode.py"))
        if cm.enabled(wt_root):
            return False
    except (OSError, ImportError, RuntimeError, ValueError, TypeError):
        if os.environ.get("CHAOS_ENGINE_CONSUMER", "").strip().casefold() not in {"", "0", "false", "no", "off"}:
            return False
    gi = wt_root / ".gitignore"
    if not gi.is_file() or _is_kmw_link(gi):
        return False
    try:
        return "CHAOSENGINE-RUNTIME:START" in gi.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return False
def ensure_kmw_bootstrap(
    project: Path,
    *,
    init_kg: bool = True,
    init_memory: bool = True,
) -> dict[str, object]:
    """Idempotent, zero-network ``[KMW]`` + ``info/exclude`` bootstrap inside a git worktree.
    Heavy ``G`` (Graphify) and ``P`` (MemPalace) extraction stay on ``stores refresh --if-stale``.
    Never mutates tracked ``.gitignore`` and always fails open.
    """
    root = Path(project)
    if _is_protected_kmw_checkout(root):
        return {"status": "skipped", "reason": "protected"}
    wt_root, common, state = _resolve_kmw_git_roots(root)
    if wt_root is None or common is None:
        return {"status": "skipped", "reason": state}
    primary = resolve_primary_root(wt_root)
    if (
        _is_protected_kmw_checkout(wt_root)
        or _is_protected_kmw_checkout(primary)
        or _is_protected_kmw_checkout(common)
        or (common.name == ".git" and _is_protected_kmw_checkout(common.parent))
    ):
        return {"status": "skipped", "reason": "protected"}
    try:
        overlay_mod = _load_kmw_overlay_mod()
        commit_overlay = bool(overlay_mod.overlay_commit(wt_root))
    except (OSError, ImportError, RuntimeError, ValueError, TypeError):
        overlay_mod = None
        commit_overlay = False
    drop_list: list[str] = []
    if commit_overlay:
        drop_list.append("/.chaos-engine-user/")
    if _is_tracked_adopter(wt_root):
        drop_list.extend(("/.memory/", "/.agents/"))
    drop = tuple(drop_list)
    patterns = tuple(p for p in KMW_EXCLUDE_PATTERNS if p not in drop)
    return {
        "status": "ok",
        "exclude": ensure_kmw_exclude(wt_root, _common=common, _patterns=patterns, _drop=drop),
        "knowledgeGraph": _ensure_kmw_kg(wt_root) if init_kg else {"status": "skipped", "reason": "disabled"},
        "memory": _ensure_kmw_memory_config(wt_root) if init_memory else {"status": "skipped", "reason": "disabled"},
        "wiki": _ensure_kmw_wiki(wt_root, overlay_mod=overlay_mod),
    }
