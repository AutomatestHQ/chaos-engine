#!/usr/bin/env python3
"""Host-exclusive OpenBot config, ACP shim, and bounded SQLite MCP sync."""
from __future__ import annotations
import json, os, sqlite3, time
from pathlib import Path

SQLITE_MAGIC = b"SQLite format 3\x00"
SHIM = '#!/bin/sh\nset -eu\nexport CLAUDE_CODE_ENTRYPOINT="${CLAUDE_CODE_ENTRYPOINT:-openbot}"\nexport CHAOS_ENGINE_HOST="${CHAOS_ENGINE_HOST:-openbot}"\n[ -f ".muse/hooks.json" ] && [ "${OPENBOT_TRUSTED_WORKSPACE:-0}" = "1" ] && export CHAOS_ENGINE_MUSE_HOOKS=".muse/hooks.json"\nexec "$@"\n'

def emit_openbot_bundle(project: Path) -> list[str]:
    root = Path(project)
    cfg, shim = root / ".openbot/chaos-engine.json", root / ".openbot/bin/chaos-acp-shim"
    cfg.parent.mkdir(parents=True, exist_ok=True)
    shim.parent.mkdir(parents=True, exist_ok=True)
    cfg.write_text(json.dumps({"schema": 1, "host": "openbot", "entrypoint": "openbot", "compactionEvent": "opencode/compaction", "reanchorOn": "completed", "mcpServer": {"name": "chaos-engine-gate", "command": "python3", "args": [".chaos-engine/tool.py", "mcp-gate-serve", "--host", "openbot"]}}, indent=2) + "\n", encoding="utf-8")
    shim.write_text(SHIM, encoding="utf-8")
    os.chmod(shim, 0o755)
    return [".openbot/chaos-engine.json", ".openbot/bin/chaos-acp-shim"]

def sync_openbot_sqlite_mcp(user_data_dir: Path, *, command: str = "python3", args: list[str] | None = None, deadline_s: float = 1.5) -> dict:
    db = Path(user_data_dir) / "openbot.sqlite"
    try:
        hdr = db.read_bytes()[:100] if db.is_file() else b""
    except OSError:
        hdr = b""
    if len(hdr) < 100 or not hdr.startswith(SQLITE_MAGIC):
        return {"status": "skipped", "reason": "missing-or-invalid-sqlite", "path": str(db)}
    payload = json.dumps({"command": command, "args": args or [".chaos-engine/tool.py", "mcp-gate-serve", "--host", "openbot"], "transport": "stdio"})
    dl = time.monotonic() + float(deadline_s)
    conn = sqlite3.connect(str(db), timeout=float(deadline_s))
    try:
        conn.set_progress_handler(lambda: 1 if time.monotonic() > dl else 0, 1000)
        conn.execute("CREATE TABLE IF NOT EXISTS projection_mcp_servers (name TEXT PRIMARY KEY, config_json TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1)")
        conn.execute("INSERT INTO projection_mcp_servers (name, config_json, enabled) VALUES (?, ?, 1) ON CONFLICT(name) DO UPDATE SET config_json=excluded.config_json, enabled=1", ("chaos-engine-gate", payload))
        conn.commit()
        return {"status": "ok", "server": "chaos-engine-gate", "path": str(db)}
    except sqlite3.OperationalError as exc:
        return {"status": "aborted", "reason": str(exc), "path": str(db)}
    finally:
        conn.close()
