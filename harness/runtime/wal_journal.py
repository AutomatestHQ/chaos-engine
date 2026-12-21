"""SQLite WAL single-TX journal, CAS fence, CQRS views & effect receipts (#1058)."""
from __future__ import annotations
import contextlib, hashlib, json, random, sqlite3, time, uuid
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, TypeVar
T = TypeVar("T")
_NS = uuid.UUID("7f3b5c1a-4b92-5d0e-9a44-2c8e1d7f0001")
SCHEMA_SQL = (
    "CREATE TABLE IF NOT EXISTS ledger_aggregates("
    "aggregate_key TEXT PRIMARY KEY,request_event_id TEXT NOT NULL UNIQUE,"
    "version INTEGER NOT NULL DEFAULT 0,commit_seq INTEGER NOT NULL DEFAULT 0,"
    "schema_version INTEGER NOT NULL DEFAULT 1,state_json TEXT NOT NULL DEFAULT '{}',updated_at TEXT NOT NULL);"
    "CREATE TABLE IF NOT EXISTS handled_events("
    "namespace TEXT NOT NULL,aggregate_key TEXT NOT NULL,event_id TEXT NOT NULL,committed_at TEXT NOT NULL,"
    "PRIMARY KEY(namespace,aggregate_key,event_id));"
    "CREATE TABLE IF NOT EXISTS outbox_events("
    "outbox_seq INTEGER PRIMARY KEY AUTOINCREMENT,event_id TEXT NOT NULL UNIQUE,event_type TEXT NOT NULL,"
    "source TEXT NOT NULL,aggregate_key TEXT NOT NULL,correlation_id TEXT NOT NULL,causation_id TEXT NOT NULL,"
    "payload_json TEXT NOT NULL,created_at TEXT NOT NULL,dispatched_at TEXT);"
    "CREATE TABLE IF NOT EXISTS effect_receipts("
    "activation_id TEXT NOT NULL,step_seq INTEGER NOT NULL,tool_call_sha256 TEXT NOT NULL,"
    "status TEXT NOT NULL CHECK(status IN('PENDING','COMMITTED')),result_digest TEXT,updated_at TEXT NOT NULL,"
    "PRIMARY KEY(activation_id,step_seq,tool_call_sha256));"
)
class StaleVersionError(RuntimeError):
    """Raised when optimistic expected_version CAS fencing rejects a write."""
class AmbiguousEffectError(RuntimeError):
    """Raised when an interrupted PENDING mutating effect needs reconciliation."""
def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")
def handled_label(namespace: str, table: str = "ledger_aggregates") -> str:
    ns, tbl = str(namespace).strip(), str(table).strip()
    if not ns or not tbl:
        raise ValueError("namespace and table must be non-empty")
    return f"{ns}:{tbl}"
def derived_event_id(source: str, cause_id: str, event_type: str, ordinal: int) -> str:
    if not source or not cause_id or not event_type or isinstance(ordinal, bool) or ordinal < 0:
        raise ValueError("invalid derived_event_id inputs")
    return str(uuid.uuid5(_NS, f"{source}\n{cause_id}\n{event_type}\n{ordinal}"))
def tool_call_digest(tool_name: str, args: Any) -> str:
    raw = json.dumps({"tool": tool_name, "args": args}, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()
def open_journal(db_path: Path | str) -> sqlite3.Connection:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), isolation_level=None, timeout=5.0)
    conn.row_factory = sqlite3.Row
    for p in ("busy_timeout=5000", "journal_mode=WAL", "synchronous=NORMAL", "foreign_keys=ON"):
        conn.execute(f"PRAGMA {p}")
    conn.executescript(SCHEMA_SQL)
    return conn
def reserve_aggregate(conn: sqlite3.Connection, key: str, req_id: str, state: Mapping[str, Any] | None = None) -> bool:
    cur = conn.execute(
        "INSERT OR IGNORE INTO ledger_aggregates VALUES(?,?,0,0,1,?,?)",
        (key, req_id, json.dumps(dict(state or {}), sort_keys=True), _now()),
    )
    return cur.rowcount == 1
def _scrub_val(val: Any, secrets: list[str]) -> Any:
    if isinstance(val, Mapping):
        return {k: _scrub_val(v, secrets) for k, v in val.items()}
    if isinstance(val, list):
        return [_scrub_val(v, secrets) for v in val]
    if isinstance(val, tuple):
        return tuple(_scrub_val(v, secrets) for v in val)
    if isinstance(val, str):
        from runtime.lease_peer import scrub_journal
        return scrub_journal(val, secrets)
    return val
def commit_activation_atomic(
    conn: sqlite3.Connection, *, namespace: str, aggregate_key: str, event_id: str,
    new_state: Mapping[str, Any], request_event_id: str | None = None,
    expected_version: int | None = None, outbox: Sequence[Mapping[str, Any]] = (),
    schema_version: int = 1, source: str = "chaos-engine", correlation_id: str | None = None,
    secrets: Sequence[str] = (),
) -> dict[str, Any]:
    ns, now = handled_label(namespace), _now()
    sec_list = list(secrets)
    body = json.dumps(_scrub_val(dict(new_state), sec_list), sort_keys=True, separators=(",", ":"))
    conn.execute("BEGIN IMMEDIATE")
    try:
        if conn.execute(
            "SELECT 1 FROM handled_events WHERE namespace=? AND aggregate_key=? AND event_id=?",
            (ns, aggregate_key, event_id),
        ).fetchone():
            conn.execute("COMMIT")
            return {"duplicate": True, "aggregate_key": aggregate_key, "event_id": event_id, "outbox_ids": []}
        row = conn.execute("SELECT version FROM ledger_aggregates WHERE aggregate_key=?", (aggregate_key,)).fetchone()
        seq = int(conn.execute("SELECT COALESCE(MAX(commit_seq),0)+1 FROM ledger_aggregates").fetchone()[0])
        if row is None:
            if expected_version not in (None, 0):
                raise StaleVersionError(f"{aggregate_key}: expected v{expected_version}, absent")
            ver = 1
            conn.execute(
                "INSERT INTO ledger_aggregates VALUES(?,?,?,?,?,?,?)",
                (aggregate_key, request_event_id or event_id, ver, seq, schema_version, body, now),
            )
        else:
            cur_v = int(row["version"])
            if expected_version is not None and cur_v != expected_version:
                raise StaleVersionError(f"{aggregate_key}: expected v{expected_version}, found v{cur_v}")
            ver = cur_v + 1
            if conn.execute(
                "UPDATE ledger_aggregates SET state_json=?,version=?,commit_seq=?,schema_version=?,updated_at=? "
                "WHERE aggregate_key=? AND version=?",
                (body, ver, seq, schema_version, now, aggregate_key, cur_v),
            ).rowcount != 1:
                raise StaleVersionError(f"{aggregate_key}: concurrent write at v{cur_v}")
        conn.execute("INSERT INTO handled_events VALUES(?,?,?,?)", (ns, aggregate_key, event_id, now))
        oids, corr = [], correlation_id or request_event_id or event_id
        for i, item in enumerate(outbox):
            et = str(item["event_type"])
            oid = derived_event_id(source, event_id, et, i)
            pl = json.dumps(_scrub_val(dict(item.get("payload") or {}), sec_list), sort_keys=True, separators=(",", ":"))
            conn.execute(
                "INSERT INTO outbox_events(event_id,event_type,source,aggregate_key,correlation_id,causation_id,payload_json,created_at) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (oid, et, source, aggregate_key, corr, event_id, pl, now),
            )
            oids.append(oid)
        conn.execute("COMMIT")
        return {"duplicate": False, "aggregate_key": aggregate_key, "event_id": event_id, "version": ver, "commit_seq": seq, "outbox_ids": oids}
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
def run_with_cas_retry(
    fn: Callable[[], T], *, max_retries: int = 5, max_jitter_s: float = 0.1,
    sleep_fn: Callable[[float], None] = time.sleep, rng: random.Random | None = None,
) -> T:
    gen = rng or random.Random()
    for i in range(max_retries + 1):
        try:
            return fn()
        except StaleVersionError:
            if i >= max_retries:
                raise
            sleep_fn(gen.uniform(0.0, max(0.0, max_jitter_s)))
    raise AssertionError("unreachable")
def begin_mutating_effect(conn: sqlite3.Connection, act_id: str, step_seq: int, call_sha: str) -> dict[str, Any]:
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = conn.execute(
            "SELECT status,result_digest FROM effect_receipts WHERE activation_id=? AND step_seq=? AND tool_call_sha256=?",
            (act_id, step_seq, call_sha),
        ).fetchone()
        if row is not None:
            conn.execute("COMMIT")
            if row["status"] == "COMMITTED":
                return {"replay": True, "status": "COMMITTED", "result_digest": row["result_digest"]}
            raise AmbiguousEffectError(f"PENDING effect {act_id}:{step_seq}:{call_sha[:12]}")
        conn.execute("INSERT INTO effect_receipts VALUES(?,?,?,'PENDING',NULL,?)", (act_id, step_seq, call_sha, _now()))
        conn.execute("COMMIT")
        return {"replay": False, "status": "PENDING", "result_digest": None}
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
def complete_mutating_effect(conn: sqlite3.Connection, act_id: str, step_seq: int, call_sha: str, digest: str) -> None:
    cur = conn.execute(
        "UPDATE effect_receipts SET status='COMMITTED',result_digest=?,updated_at=? "
        "WHERE activation_id=? AND step_seq=? AND tool_call_sha256=? AND status='PENDING'",
        (digest, _now(), act_id, step_seq, call_sha),
    )
    if cur.rowcount != 1:
        raise AmbiguousEffectError(f"missing PENDING effect {act_id}:{step_seq}:{call_sha[:12]}")
def query_committed_view(conn: sqlite3.Connection, *, after_seq: int = 0, aggregate_key: str | None = None) -> list[dict[str, Any]]:
    sql = "SELECT * FROM ledger_aggregates WHERE version>0 AND commit_seq>?"
    params: list[Any] = [after_seq]
    if aggregate_key is not None:
        sql += " AND aggregate_key=?"
        params.append(aggregate_key)
    return [{**dict(r), "state": json.loads(r["state_json"])} for r in conn.execute(sql + " ORDER BY commit_seq ASC", params).fetchall()]
def mark_outbox_dispatched(conn: sqlite3.Connection, event_id: str) -> bool:
    return conn.execute("UPDATE outbox_events SET dispatched_at=? WHERE event_id=? AND dispatched_at IS NULL", (_now(), event_id)).rowcount == 1
def assert_nothing_lost(conn: sqlite3.Connection, *, require_dispatched: bool = False) -> dict[str, int]:
    checks = (
        ("negative aggregate version", "SELECT COUNT(*) FROM ledger_aggregates WHERE version<0"),
        ("orphan committed aggregate", "SELECT COUNT(*) FROM ledger_aggregates a WHERE a.version>0 AND NOT EXISTS(SELECT 1 FROM handled_events h WHERE h.aggregate_key=a.aggregate_key)"),
        ("malformed outbox row", "SELECT COUNT(*) FROM outbox_events WHERE event_id='' OR causation_id=''"),
        ("stuck PENDING effect", "SELECT COUNT(*) FROM effect_receipts WHERE status='PENDING'"),
    )
    for label, sql in checks:
        n = int(conn.execute(sql).fetchone()[0])
        if n:
            raise AssertionError(f"{label} count={n}")
    undisp = int(conn.execute("SELECT COUNT(*) FROM outbox_events WHERE dispatched_at IS NULL").fetchone()[0])
    if require_dispatched and undisp:
        raise AssertionError(f"undispatched outbox count={undisp}")
    return {
        "committed_aggregates": int(conn.execute("SELECT COUNT(*) FROM ledger_aggregates WHERE version>0").fetchone()[0]),
        "handled_events": int(conn.execute("SELECT COUNT(*) FROM handled_events").fetchone()[0]),
        "outbox_events": int(conn.execute("SELECT COUNT(*) FROM outbox_events").fetchone()[0]),
        "pending_effects": 0,
        "undispatched_outbox": undisp,
    }
def main(argv: list[str] | None = None) -> int:
    import sys
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 2 or args[0] != "verify":
        print("usage: tool.py wal-journal verify <sqlite-path>", file=sys.stderr)
        return 2
    with contextlib.closing(open_journal(args[1])) as conn:
        print(json.dumps(assert_nothing_lost(conn)))
    return 0
