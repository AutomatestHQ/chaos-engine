"""Bi-temporal graphify edge store with non-destructive contradiction retirement."""
from __future__ import annotations
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"

class GraphStore:
    def __init__(self, path: Path | str):
        self.db = sqlite3.connect(str(path))
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(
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
        self.db.commit()

    def add_edge(self, subject: str, predicate: str, obj: str, valid_at: str) -> int:
        now = _now()
        active = self.db.execute(
            "SELECT id, object FROM graphify_edges WHERE subject=? AND predicate=? AND invalid_at IS NULL AND expired_at IS NULL",
            (subject, predicate),
        ).fetchone()
        cur = self.db.execute(
            "INSERT INTO graphify_edges(subject,predicate,object,valid_at,created_at) VALUES(?,?,?,?,?)",
            (subject, predicate, obj, valid_at, now),
        )
        new_id = int(cur.lastrowid)
        if active and active[1] != obj:
            self.db.execute(
                "UPDATE graphify_edges SET invalid_at=?, expired_at=?, superseded_by_edge_id=? WHERE id=?",
                (valid_at, now, new_id, active[0]),
            )
        self.db.commit()
        return new_id

    def expire_subject(self, subject: str) -> int:
        now = _now()
        cur = self.db.execute(
            "UPDATE graphify_edges SET expired_at=?, invalid_at=COALESCE(invalid_at, ?) "
            "WHERE subject=? AND expired_at IS NULL",
            (now, now, subject),
        )
        self.db.commit()
        return int(cur.rowcount or 0)

    def query_graph(self, as_of_valid: str | None = None, as_of_tx: str | None = None) -> list[tuple]:
        rows = self.db.execute("SELECT id,subject,predicate,object,valid_at,invalid_at,created_at,expired_at FROM graphify_edges").fetchall()
        out = []
        for row in rows:
            _id, s, p, o, valid_at, invalid_at, created_at, expired_at = row
            if as_of_valid and not (valid_at <= as_of_valid and (invalid_at is None or invalid_at > as_of_valid)):
                continue
            if as_of_tx and not (created_at <= as_of_tx and (expired_at is None or expired_at > as_of_tx)):
                continue
            if as_of_valid is None and as_of_tx is None and (invalid_at or expired_at):
                continue
            out.append(row)
        return out
