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
            # Deleted/absent files still stay in `files` so load_graph_json prunes stale base nodes.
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
    ".chaos-engine-user/",
    ".chaos-engine-state/",
    ".memory/",
    ".mempalace/",
    "graphify-out/",
    ".agents/",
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


def _norm_exclude_entry(line: str) -> str:
    text = line.strip()
    if not text or text.startswith("#") or text.startswith("!"):
        return ""
    return text.strip("/")


def _split_marked_block(text: str, start: str, end: str) -> tuple[str, list[str]]:
    if start not in text or end not in text:
        return text, []
    begin = text.index(start)
    end_pos = text.find(end, begin + len(start))
    if end_pos < 0:
        return text, []
    finish = end_pos + len(end)
    if text[finish:finish + 1] == "\n":
        finish += 1
    inner = [ln.strip() for ln in text[begin + len(start):end_pos].splitlines() if ln.strip()]
    return text[:begin] + text[finish:], inner


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f".{path.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp"
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        raise


def ensure_kmw_exclude(project: Path) -> dict[str, object]:
    """Ensure local git ``info/exclude`` covers KMW and overlay dirs without editing ``.gitignore``."""
    common = resolve_common_dir(Path(project))
    if common is None:
        return {"status": "skipped", "reason": "not-git"}
    excl = common / "info" / "exclude"
    if excl.parent.is_symlink() or excl.is_symlink():
        return {"status": "skipped", "reason": "symlink", "path": str(excl)}
    try:
        existing = excl.read_text(encoding="utf-8") if excl.is_file() else ""
        present = {norm for ln in existing.splitlines() if (norm := _norm_exclude_entry(ln))}
        missing = [pat for pat in KMW_EXCLUDE_PATTERNS if _norm_exclude_entry(pat) not in present]
        if not missing:
            return {"status": "ok", "wrote": False, "path": str(excl), "added": []}
        kept, block_items = _split_marked_block(existing, KMW_EXCLUDE_START, KMW_EXCLUDE_END)
        entries = list(dict.fromkeys([*block_items, *missing]))
        if kept and not kept.endswith("\n"):
            kept += "\n"
        block = "\n".join([KMW_EXCLUDE_START, *entries, KMW_EXCLUDE_END]) + "\n"
        _atomic_write_text(excl, kept + block)
        return {"status": "ok", "wrote": True, "path": str(excl), "added": missing}
    except OSError as exc:
        return {"status": "skipped", "reason": "readonly", "detail": str(exc)}


def remove_kmw_exclude(project: Path) -> bool:
    """Remove only the ``CHAOSENGINE-KMW`` block from local git ``info/exclude``."""
    common = resolve_common_dir(Path(project))
    if common is None:
        return False
    excl = common / "info" / "exclude"
    if excl.parent.is_symlink() or excl.is_symlink() or not excl.is_file():
        return False
    try:
        existing = excl.read_text(encoding="utf-8")
        kept, _ = _split_marked_block(existing, KMW_EXCLUDE_START, KMW_EXCLUDE_END)
        if kept == existing:
            return False
        _atomic_write_text(excl, kept)
        return True
    except OSError:
        return False


def _ensure_kmw_kg(project: Path) -> dict[str, object]:
    palace = resolve_palace(project)
    kg_path = palace / "knowledge_graph.sqlite3"
    if palace.is_symlink() or kg_path.is_symlink():
        return {"status": "skipped", "reason": "symlink", "path": str(kg_path)}
    try:
        if kg_path.is_file() and kg_path.stat().st_size > 0:
            return {"status": "exists", "wrote": False, "path": str(kg_path)}
        _init_knowledge_graph_db(palace)
        return {"status": "ok", "wrote": True, "path": str(kg_path)}
    except (OSError, sqlite3.Error, ImportError, RuntimeError, ValueError) as exc:
        return {"status": "skipped", "reason": "error", "detail": str(exc)}


def _ensure_kmw_memory_config(project: Path) -> dict[str, object]:
    cfg = project / ".memory" / "config.json"
    if cfg.parent.is_symlink() or cfg.is_symlink():
        return {"status": "skipped", "reason": "symlink", "path": str(cfg)}
    if cfg.exists():
        return {"status": "exists", "wrote": False, "path": str(cfg)}
    try:
        project_name = project.name.strip() or resolve_primary_root(project).name.strip() or "project"
        normalized = re.sub(r"[^a-z0-9]+", "-", project_name.casefold()).strip("-") or "project"
        payload = {
            "version": 5,
            "project": {"id": f"project.{normalized}", "name": project_name},
            "memory": {"autoIndex": True, "defaultTokenBudget": 6000},
        }
        _atomic_write_text(cfg, json.dumps(payload, indent=2, sort_keys=True) + "\n")
        return {"status": "ok", "wrote": True, "path": str(cfg)}
    except OSError as exc:
        return {"status": "skipped", "reason": "readonly", "detail": str(exc)}


def _ensure_kmw_wiki(project: Path) -> dict[str, object]:
    try:
        ov_path = Path(__file__).resolve().with_name("user_overlay.py")
        overlay_mod = _ce_load_module("_ce_user_overlay_kmw", ov_path)
        overlay = overlay_mod.project_overlay(project)
        index_path = overlay / "wiki" / "index.md"
        if overlay.is_symlink() or (overlay / "wiki").is_symlink() or index_path.is_symlink():
            return {"status": "skipped", "reason": "symlink", "path": str(index_path)}
        if index_path.is_file():
            return {"status": "exists", "wrote": False, "path": str(index_path)}
        overlay_mod.ensure_skeleton(overlay)
        return {"status": "ok", "wrote": index_path.is_file(), "path": str(index_path)}
    except (OSError, ImportError, RuntimeError, ValueError, TypeError) as exc:
        return {"status": "skipped", "reason": "error", "detail": str(exc)}


def ensure_kmw_bootstrap(project: Path) -> dict[str, object]:
    """Idempotent, zero-network ``[KMW]`` + ``info/exclude`` bootstrap inside a git repo.

    Heavy ``G`` (Graphify) and ``P`` (MemPalace) extraction stay on ``stores refresh --if-stale``.
    Never mutates tracked ``.gitignore`` and always fails open.
    """
    root = Path(project)
    if _is_protected_kmw_checkout(root):
        return {"status": "skipped", "reason": "protected"}
    if resolve_common_dir(root) is None:
        return {"status": "skipped", "reason": "not-git"}
    return {
        "status": "ok",
        "exclude": ensure_kmw_exclude(root),
        "knowledgeGraph": _ensure_kmw_kg(root),
        "memory": _ensure_kmw_memory_config(root),
        "wiki": _ensure_kmw_wiki(root),
    }
