"""Clean-room Crush lessons: compaction ledger, guards, diagwait, MCP pages (#1145)."""
from __future__ import annotations
import base64, hashlib, hmac, json, math, os, re, secrets, sqlite3, time
from pathlib import Path
try:
    import fcntl
except ImportError:
    fcntl = None
KINDS = frozenset({"decision", "constraint", "file_state", "tool_evidence", "open_gap"})
MAX_COMPACTION_RETRIES_PER_TURN = 1
CHECKPOINT_OUTPUT_TOKENS = 8192
MAX_MCP_PAGES = 25
MAX_MCP_ITEMS = 2500
_SECRET = re.compile(r"(?i)(api[_-]?key|token|secret|password)\s*[:=]\s*\S+")
_IMPERATIVE = re.compile(r"(?im)^(goal|instructions)\s*:")
def scrub(text: str) -> str:
    raw = str(text or "")
    redacted = _SECRET.sub(r"\1=[redacted]", raw)
    secrets = []
    for match in _SECRET.finditer(raw):
        value = match.group(0)
        for sep in ("=", ":"):
            if sep in value:
                token = value.split(sep, 1)[1].strip()
                if token:
                    secrets.append(token.encode("utf-8"))
                break
    if secrets:
        try:
            from runtime.secret_guard import _scrub_bytes
            redacted = _scrub_bytes(redacted.encode("utf-8"), secrets).decode("utf-8", "replace")
        except Exception:
            pass
    return redacted
def ledger_path(root: Path) -> Path:
    return Path(root) / ".chaos-engine-state" / "compaction-ledger.sqlite3"
def open_ledger(root: Path) -> sqlite3.Connection:
    path = ledger_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA busy_timeout=5000")
    con.execute("""CREATE TABLE IF NOT EXISTS compaction_ledger (
        entry_id TEXT PRIMARY KEY, session_id TEXT NOT NULL, seq INTEGER NOT NULL,
        cut_turn_seq INTEGER NOT NULL, kind TEXT NOT NULL CHECK (kind IN ('decision','constraint','file_state','tool_evidence','open_gap')),
        summary_text TEXT NOT NULL, relevance INTEGER NOT NULL DEFAULT 1, source_refs_json TEXT NOT NULL DEFAULT '[]',
        retires_entry_id TEXT, created_at_ms INTEGER NOT NULL, UNIQUE(session_id, seq))""")
    cols = {row[1] for row in con.execute("PRAGMA table_info(compaction_ledger)")}
    if "summary_cut" not in cols:
        con.execute("ALTER TABLE compaction_ledger ADD COLUMN summary_cut INTEGER NOT NULL DEFAULT 0")
    con.execute("CREATE INDEX IF NOT EXISTS idx_compaction_session_seq ON compaction_ledger(session_id, seq ASC)")
    con.commit()
    os.chmod(path, 0o600)
    return con
def append_entry(root: Path, session_id: str, kind: str, summary: str, *, cut_turn_seq: int = 0, source_refs: list | None = None) -> dict:
    if kind not in KINDS:
        raise ValueError(f"bad kind {kind}")
    text = scrub(summary)
    refs = scrub(json.dumps(source_refs or [], separators=(",", ":")))
    con = open_ledger(root)
    try:
        seq = int(con.execute("SELECT COALESCE(MAX(seq),0)+1 FROM compaction_ledger WHERE session_id=?", (session_id,)).fetchone()[0])
        entry_id = hashlib.sha256(f"{session_id}:{seq}:{text}".encode()).hexdigest()[:32]
        con.execute("INSERT INTO compaction_ledger(entry_id,session_id,seq,cut_turn_seq,kind,summary_text,source_refs_json,created_at_ms,summary_cut) VALUES (?,?,?,?,?,?,?,?,?)",
                    (entry_id, session_id, seq, int(cut_turn_seq), kind, text, refs, int(time.time() * 1000), int(cut_turn_seq)))
        con.commit()
        return {"entry_id": entry_id, "seq": seq, "kind": kind}
    finally:
        con.close()
def recall(root: Path, session_id: str, *, kind: str = "", query: str = "", limit: int = 8) -> list[dict]:
    con = open_ledger(root)
    try:
        sql = "SELECT entry_id, seq, kind, summary_text, cut_turn_seq, summary_cut FROM compaction_ledger WHERE session_id=?"
        args: list = [session_id]
        if kind:
            sql += " AND kind=?"
            args.append(kind)
        if query:
            sql += " AND summary_text LIKE ?"
            args.append(f"%{query}%")
        sql += " ORDER BY seq ASC LIMIT ?"
        cap = max(1, min(int(limit), 32))
        args.append(cap)
        rows = [{"entry_id": r[0], "seq": r[1], "kind": r[2], "summary_text": r[3], "cut_turn_seq": r[4], "summary_cut": r[5]} for r in con.execute(sql, args)]
        if query and len(rows) < cap:
            rows.extend(_recall_spilled(Path(root), query, cap - len(rows)))
        return rows
    finally:
        con.close()
def _recall_spilled(root: Path, query: str, limit: int) -> list[dict]:
    try:
        path = Path(root) / ".chaos-engine-state" / "tool-output" / "output.db"
        if not path.is_file() or not query:
            return []
        con = sqlite3.connect(path)
        try:
            found = con.execute("SELECT id, body FROM outputs WHERE body LIKE ? LIMIT ?", (f"%{query}%", int(limit))).fetchall()
        finally:
            con.close()
        return [{"entry_id": f"spill-{row[0]}", "seq": 0, "kind": "tool_evidence", "summary_text": scrub(str(row[1])[:400]), "cut_turn_seq": 0, "summary_cut": 0} for row in found]
    except Exception:
        return []
def passive_capsule(sections: dict) -> str:
    order = ("Completed State", "Verified File Hashes", "Active Constraints", "Remaining Checklist Items")
    lines = []
    for title in order:
        body = str(sections.get(title) or "").strip()
        if _IMPERATIVE.search(body):
            raise ValueError("imperative compaction heading refused")
        lines.append(f"{title}\n{body}")
    tools = str(sections.get("tool_names") or "")[:240]
    if tools:
        lines.append("Host Tools\n" + tools)
    return "\n\n".join(lines) + "\n"
def compaction_budget(thinking_tokens: int = 0) -> dict:
    return {"retries": MAX_COMPACTION_RETRIES_PER_TURN, "checkpoint_output_tokens": CHECKPOINT_OUTPUT_TOKENS + max(0, int(thinking_tokens))}
def confine(root: Path, candidate: Path) -> Path:
    root_real = Path(root).resolve(strict=False)
    target = Path(candidate).resolve(strict=False)
    target.relative_to(root_real)
    return target
def _load_read_rows(state: Path) -> list[dict]:
    try: data = json.loads(state.read_text(encoding="utf-8")) if state.is_file() else []
    except (OSError, ValueError, TypeError): return []
    return [r for r in data if isinstance(r, dict)] if isinstance(data, list) else []
_MAX_HASH_BYTES=8*1024*1024;_MAX_READ_ROWS=512;_READ_ROW_TTL_MS=86_400_000
def _cap_read_rows(rows: list[dict], limit: int, *, keep_sid: str = "") -> list[dict]:
    """Fair-share per-session cap under *limit* so one heavy session cannot evict another (#1387)."""
    if limit <= 0:
        return []
    clean: list[tuple[int | float, int, dict]] = []
    for idx, row in enumerate(rows):
        if not isinstance(row, dict):
            continue
        ts = row.get("read_at_ms")
        if not ((type(ts) is int) or (type(ts) is float and math.isfinite(ts))):
            continue
        clean.append((ts, idx, row))
    clean.sort(key=lambda item: (item[0], item[1]))
    dedup: dict[tuple[str, str], dict] = {}
    for _, _, row in clean:
        dedup[(str(row.get("session_id") or ""), str(row.get("realpath") or ""))] = row
    ordered = list(dedup.values())
    if len(ordered) <= limit:
        return ordered
    groups: dict[str, list[dict]] = {}
    for row in ordered:
        groups.setdefault(str(row.get("session_id") or ""), []).append(row)
    if len(groups) > limit:
        sids = sorted(groups.keys(), key=lambda sid: (1 if keep_sid and sid == keep_sid else 0, groups[sid][-1]["read_at_ms"], sid), reverse=True)[:limit]
        return sorted([groups[sid][-1] for sid in sids], key=lambda r: r["read_at_ms"])
    rem, active, quotas = limit, list(groups.keys()), {}
    while active:
        share = rem // len(active)
        small = [sid for sid in active if len(groups[sid]) <= share]
        if small:
            for sid in small:
                quotas[sid] = len(groups[sid])
                rem -= quotas[sid]
            active = [sid for sid in active if sid not in quotas]
            continue
        extra = rem % len(active)
        ranked_sids = sorted(active, key=lambda sid: (1 if keep_sid and sid == keep_sid else 0, groups[sid][-1]["read_at_ms"], sid), reverse=True)
        for idx, sid in enumerate(ranked_sids):
            quotas[sid] = share + (1 if idx < extra else 0)
        break
    kept = [r for sid, grp in groups.items() for r in grp[-quotas[sid]:]]
    return sorted(kept, key=lambda r: r["read_at_ms"])
def record_read(state: Path, session_id: str, path: Path) -> dict:
    path, state = Path(path), Path(state)
    st = path.stat()
    digest = None if st.st_size > _MAX_HASH_BYTES else hashlib.sha256(path.read_bytes()).hexdigest()
    rec = {"session_id": session_id, "realpath": str(path.resolve()), "read_at_ms": int(time.time() * 1000), "mtime_ns": st.st_mtime_ns, "size": st.st_size, "sha256": digest}
    state.parent.mkdir(parents=True, exist_ok=True)
    lock_path = state.parent / ".rf.lock"
    lk = open(lock_path, "a+", encoding="utf-8") if fcntl else (open(lock_path, "a+b") if os.name == "nt" else None)
    locked_nt = False
    try:
        if lk:
            if fcntl:
                fcntl.flock(lk.fileno(), fcntl.LOCK_EX)
            else:
                import msvcrt
                lk.seek(0)
                for _ in range(50):
                    try:
                        msvcrt.locking(lk.fileno(), msvcrt.LK_NBLCK, 1)
                        locked_nt = True
                        break
                    except OSError:
                        time.sleep(0.01)
                if not locked_nt:
                    raise OSError("timed out acquiring read-files lock")
        c,mx=rec["read_at_ms"]-_READ_ROW_TTL_MS,rec["read_at_ms"]+60_000;rows=_cap_read_rows([r for r in _load_read_rows(state) if not(r.get("session_id")==session_id and r.get("realpath")==rec["realpath"]) and ((type(ts:=r.get("read_at_ms")) is int) or (type(ts) is float and math.isfinite(ts))) and c<=ts<=mx]+[rec],_MAX_READ_ROWS,keep_sid=session_id)
        from runtime import atomic_io
        atomic_io.atomic_write_json(state, rows, indent=None, sort_keys=False, fsync=False)
    finally:
        if lk:
            try:
                if fcntl:
                    fcntl.flock(lk.fileno(), fcntl.LOCK_UN)
                elif locked_nt:
                    import msvcrt
                    lk.seek(0)
                    msvcrt.locking(lk.fileno(), msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
            finally:
                lk.close()
    return rec
def stale_write(state: Path, session_id: str, path: Path, *, require_read: bool = False, root: Path | None = None) -> str:
    path, state = Path(path), Path(state)
    if not path.is_file(): return ""
    real = str(path.resolve())
    prev = next((r for r in _load_read_rows(state) if r.get("session_id") == session_id and r.get("realpath") == real), None) if state.is_file() else None
    if not prev:
        if require_read:
            try:
                if path.stat().st_size <= 0: return ""
            except OSError:
                return ""
            if root is not None:
                try: confine(root, path)
                except (ValueError, OSError): return ""
            return f"CE_UNREAD_FILE_OVERWRITE: {path} already exists and was not read in this session; read it first or use edit_file to avoid clobbering existing content"
        return ""
    try:
        st = path.stat()
    except OSError:
        return ""
    if prev.get("sha256") is None:
        if st.st_mtime_ns != prev.get("mtime_ns") or st.st_size != prev.get("size"):
            return f"CE_STALE_FILE_WRITE: {path} modified since last read"
        return ""
    if st.st_size > _MAX_HASH_BYTES:
        return f"CE_STALE_FILE_WRITE: {path} modified since last read"
    try:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return ""
    if st.st_mtime_ns != prev.get("mtime_ns") or digest != prev.get("sha256"):
        return f"CE_STALE_FILE_WRITE: {path} modified since last read"
    return ""
def headless_env(base: dict | None = None) -> dict:
    env = dict(os.environ if base is None else base)
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GCM_INTERACTIVE"] = "never"
    env.setdefault("GIT_SSH_COMMAND", "ssh -o BatchMode=yes")
    env["GPG_TTY"] = ""
    return env
def ring_cap(data: bytes, head: int = 65536, tail: int = 32768) -> bytes:
    if len(data) <= head + tail:
        return data
    omitted = len(data) - head - tail
    return data[:head] + f"\n... omitted {omitted} bytes ...\n".encode() + data[-tail:]
class DiagnosticSettleBarrier:
    def __init__(self, give_up_ms: int = 1000, settle_ms: int = 300):
        self.give_up_ms, self.settle_ms = give_up_ms, settle_ms
    def wait(self, publish_count, clock=time.monotonic, sleeper=time.sleep) -> dict:
        start = clock()
        mark = int(publish_count())
        first = None
        while (clock() - start) * 1000 < self.give_up_ms:
            now = int(publish_count())
            if now > mark:
                first = clock()
                break
            sleeper(0.01)
        if first is None:
            return {"settled": False, "reason": "give_up"}
        last_change, last = first, int(publish_count())
        while (clock() - last_change) * 1000 < self.settle_ms:
            if (clock() - start) * 1000 >= self.give_up_ms + self.settle_ms:
                break
            sleeper(0.01)
            now = int(publish_count())
            if now != last:
                last, last_change = now, clock()
        return {"settled": True, "publications": last}
def checker_active(root: Path, touched: Path) -> bool:
    markers = {"pyproject.toml": {".py"}, "pom.xml": {".java"}, "tsconfig.json": {".ts", ".tsx", ".js"}, "go.mod": {".go"}}
    root, touched = Path(root), Path(touched)
    for marker, exts in markers.items():
        if (root / marker).is_file() and touched.suffix in exts:
            return True
    return False
def paginate(fetch, key: str) -> list:
    items, cursor, seen, pages = [], None, set(), 0
    while True:
        pages += 1
        if pages > MAX_MCP_PAGES:
            raise RuntimeError("CE_MCP_PAGINATION_OVERFLOW")
        params = {"cursor": cursor} if cursor else {}
        raw = fetch(params)
        page = raw.get(key) if isinstance(raw, dict) else None
        if not isinstance(page, list):
            page = raw if isinstance(raw, list) else []
        items.extend(x for x in page if isinstance(x, dict))
        if len(items) > MAX_MCP_ITEMS:
            raise RuntimeError("CE_MCP_PAGINATION_OVERFLOW")
        cursor = raw.get("nextCursor") if isinstance(raw, dict) else None
        if not cursor:
            return items
        if cursor in seen:
            raise RuntimeError("CE_MCP_PAGINATION_OVERFLOW")
        seen.add(cursor)
def _oauth_key(state_dir: Path) -> bytes:
    key_path = Path(state_dir) / "mcp-oauth.key"
    key_path.parent.mkdir(parents=True, exist_ok=True)
    if key_path.is_file() and not key_path.is_symlink():
        raw = key_path.read_bytes()
        if len(raw) == 32:
            return raw
    key = secrets.token_bytes(32)
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    fd = os.open(str(key_path), flags, 0o600)
    try:
        os.write(fd, key)
    finally:
        os.close(fd)
    if os.name == "posix":
        os.chmod(key_path, 0o600)
    return key
def _oauth_stream(key: bytes, nonce: bytes, length: int) -> bytes:
    out = bytearray()
    counter = 0
    while len(out) < length:
        out.extend(hmac.new(key, nonce + counter.to_bytes(4, "big"), hashlib.sha256).digest())
        counter += 1
    return bytes(out[:length])
def store_oauth_token(state_dir: Path, token: dict) -> Path:
    path = Path(state_dir) / "mcp-oauth.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    key = _oauth_key(state_dir)
    nonce = secrets.token_bytes(16)
    plaintext = json.dumps(token, sort_keys=True).encode("utf-8")
    pad = _oauth_stream(key, nonce, len(plaintext))
    ciphertext = bytes(a ^ b for a, b in zip(plaintext, pad))
    mac = hmac.new(key, b"ce-oauth-v1:" + nonce + ciphertext, hashlib.sha256).hexdigest()
    envelope = json.dumps({"v": 1, "nonce": base64.b64encode(nonce).decode("ascii"), "mac": mac, "ct": base64.b64encode(ciphertext).decode("ascii")}).encode("utf-8")
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    fd = os.open(str(path), flags, 0o600)
    try:
        os.write(fd, envelope)
    finally:
        os.close(fd)
    if os.name == "posix":
        os.chmod(path, 0o600)
    return path
def load_oauth_token(state_dir: Path) -> dict:
    path = Path(state_dir) / "mcp-oauth.json"
    if not path.is_file() or path.is_symlink():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    if data.get("v") == 1 and isinstance(data.get("nonce"), str) and isinstance(data.get("ct"), str) and isinstance(data.get("mac"), str):
        key_path = Path(state_dir) / "mcp-oauth.key"
        if not key_path.is_file() or key_path.is_symlink():
            return {}
        try:
            key = key_path.read_bytes()
            nonce = base64.b64decode(data["nonce"].encode("ascii"))
            ciphertext = base64.b64decode(data["ct"].encode("ascii"))
            expected = hmac.new(key, b"ce-oauth-v1:" + nonce + ciphertext, hashlib.sha256).hexdigest()
            if not hmac.compare_digest(expected, data["mac"]):
                return {}
            pad = _oauth_stream(key, nonce, len(ciphertext))
            decoded = json.loads(bytes(a ^ b for a, b in zip(ciphertext, pad)).decode("utf-8"))
            return decoded if isinstance(decoded, dict) else {}
        except (OSError, ValueError):
            return {}
    return data
def nested_commands(command: str) -> tuple[str, ...]:
    text = str(command or "")
    found = [text] if text else []
    for match in re.finditer(r"\$\(([^()]*)\)|`([^`]*)`", text):
        inner = (match.group(1) or match.group(2) or "").strip()
        if inner:
            found.append(inner)
    for match in re.finditer(r"(?:^|[\s;|&])(?:[\w./-]*/)?(?:ba|z|da)?sh\s+-c\s+(['\"])(.*?)\1", text):
        if match.group(2).strip():
            found.append(match.group(2).strip())
    for match in re.finditer(r"(?:python3?(?:\.\d+)?\s+-c|node\s+-e)\s+(['\"])(.*?)\1", text):
        if match.group(2).strip():
            found.append(match.group(2).strip())
    return tuple(dict.fromkeys(found))
def linux_pdeathsig() -> None:
    if os.name != "posix" or not hasattr(os, "uname") or os.uname().sysname != "Linux":
        return
    try:
        import ctypes, signal
        ctypes.CDLL("libc.so.6", use_errno=True).prctl(1, signal.SIGTERM)
    except Exception:
        pass
def project_root(start: Path) -> Path:
    cur = Path(start).resolve(strict=False)
    for cand in (cur, *cur.parents):
        if (cand / ".git").exists() or (cand / ".chaos-engine").exists():
            return cand
    return cur
def claimed_inside(root: Path, candidate: Path) -> bool:
    raw = Path(candidate)
    root_real = Path(root).resolve(strict=False)
    if not raw.is_absolute():
        return True
    if ".." in raw.parts:
        return True
    text, base = str(raw), str(root_real)
    return text == base or text.startswith(base + os.sep)
def confine_claimed(root: Path, candidate: Path) -> Path:
    raw = Path(candidate)
    target = raw if raw.is_absolute() else Path(root) / raw
    if claimed_inside(root, raw):
        return confine(root, target)
    return target.resolve(strict=False)
def read_state_path(root: Path) -> Path:
    return Path(root) / ".chaos-engine-state" / "read-files.json"
def file_access_guard(tool_name: str, tool_input: object, cwd: Path, session_id: str = "", *, record_reads: bool = True) -> str:
    if not isinstance(tool_input, dict):
        return ""
    root = project_root(cwd)
    kind = str(tool_name or "").casefold().replace("_", "")
    paths = []
    for key in ("file_path", "path", "Path", "AbsolutePath", "target", "target_file", "TargetFile"):
        val = tool_input.get(key)
        if isinstance(val, str) and val.strip():
            paths.append(val.strip())
    sid = session_id or "hook"
    state = read_state_path(root)
    reads = kind in {"read", "readfile", "viewfile", "view"}
    full_writes = kind in {"write", "writefile", "writetofile", "createfile"}
    writes = full_writes or kind in {"edit", "editfile", "multiedit", "applypatch", "patch", "strreplace"}
    is_append = tool_input.get("Append") is True or tool_input.get("append") is True
    require_read = full_writes and not is_append
    for raw in paths:
        try:
            resolved = confine_claimed(root, Path(raw).expanduser())
        except (ValueError, OSError):
            return "Blocked path escape outside the project root."
        if writes:
            stale = stale_write(state, sid, resolved, require_read=require_read, root=root)
            if stale:
                return stale
        if record_reads and reads and resolved.is_file():
            try:
                record_read(state, sid, resolved)
            except OSError:
                pass
    return ""
def main(argv: list[str] | None = None) -> int:
    import argparse
    p = argparse.ArgumentParser(prog="tool.py recall")
    p.add_argument("--session", required=True)
    p.add_argument("--kind", default="")
    p.add_argument("--query", default="")
    p.add_argument("--limit", type=int, default=8)
    p.add_argument("--root", type=Path, default=Path.cwd())
    a = p.parse_args(argv)
    print(json.dumps(recall(a.root, a.session, kind=a.kind, query=a.query, limit=a.limit), sort_keys=True))
    return 0
