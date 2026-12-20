#!/usr/bin/env python3
"""Portable learn-traces collect + map-reduce-verify (#5784 / #5847).

Collect remains host-agnostic. Map-reduce-verify uses an isolated file
contract (prompts + batch notes) so every host can run /learn without a
Grok TUI workflow. Offline mode fills that contract deterministically for
scripts/tests; hosts may instead write the same files via Task/subagents.
Actions target git-tracked overlay paths only — never ~/.grok/skills.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path

def _ce_load_module(module_name: str, path, *, cache: bool = False, check_mtime: bool = False):
    try:
        from hooks import _part_loader
    except ImportError:
        _r = str(Path(__file__).resolve().parents[1])
        if _r not in sys.path:
            sys.path.insert(0, _r)
        from hooks import _part_loader
    return _part_loader.load_module(module_name, path, cache=cache, check_mtime=check_mtime)


SECRET = re.compile(
    r"(?i)(api[_-]?key|token|password|secret|authorization|bearer)\s*[:=]\s*\S+"
)
BEARER = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._\-]+")
SK_TOKEN = re.compile(r"\b(?:sk|ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{8,}\b")


def redact(text: str) -> str:
    out = SECRET.sub(r"\1=<redacted>", text)
    out = BEARER.sub("Bearer <redacted>", out)
    out = SK_TOKEN.sub("<redacted-token>", out)
    return out


def _read_jsonl(path: Path) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    try:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if not line.strip():
                continue
            try:
                parsed = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(parsed, dict):
                rows.append(parsed)
    except OSError:
        return []
    return rows


def _read_json_or_jsonl(path: Path) -> list[dict[str, object]]:
    if path.suffix.casefold() == ".jsonl":
        return _read_jsonl(path)
    try:
        payload = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, json.JSONDecodeError):
        return _read_jsonl(path)
    if isinstance(payload, dict):
        for key in ("messages", "items", "events", "turns"):
            value = payload.get(key)
            if isinstance(value, list):
                return [item for item in value if isinstance(item, dict)]
        return [payload]
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    return []


def _text_blobs(row: dict[str, object]) -> list[str]:
    blobs: list[str] = []
    for key in ("content", "text", "message", "prompt", "input"):
        value = row.get(key)
        if isinstance(value, str):
            blobs.append(value)
        elif isinstance(value, dict):
            for nested in ("content", "text", "role"):
                item = value.get(nested)
                if isinstance(item, str):
                    blobs.append(item)
            content = value.get("content")
            if isinstance(content, list):
                for block in content:
                    if isinstance(block, dict):
                        text = block.get("text")
                        if isinstance(text, str):
                            blobs.append(text)
                    elif isinstance(block, str):
                        blobs.append(block)
        elif isinstance(value, list):
            for block in value:
                if isinstance(block, str):
                    blobs.append(block)
                elif isinstance(block, dict):
                    text = block.get("text")
                    if isinstance(text, str):
                        blobs.append(text)
    return blobs


_TOOL_RESULT_KINDS = frozenset(
    {
        "tool_result",
        "function_call_output",
        "custom_tool_call_output",
        "tool_output",
    }
)


def _payload_text(value: object) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "".join(_payload_text(item) for item in value)
    if isinstance(value, dict):
        for key in ("content", "output", "result", "text"):
            if key in value:
                return _payload_text(value[key])
        return ""
    if value is None:
        return ""
    return str(value)


def _block_kind(node: dict[str, object]) -> str:
    return str(node.get("type") or node.get("kind") or "").casefold().replace("-", "_")


def iter_tool_result_blocks(row: dict[str, object]) -> list[dict[str, object]]:
    found: list[dict[str, object]] = []

    def walk(node: object) -> None:
        if isinstance(node, dict):
            kind = _block_kind(node)
            role = str(node.get("role") or "").casefold()
            if kind in _TOOL_RESULT_KINDS or role in {"tool", "tool_result"}:
                found.append(node)
                return
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(row)
    return found


def stamp_tool_result_bytes(rows: list[dict[str, object]]) -> list[int]:
    """Record utf-8 byte size on each tool result. The body is not copied."""
    sizes: list[int] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        for block in iter_tool_result_blocks(row):
            payload = block.get(
                "content", block.get("output", block.get("result", block.get("text")))
            )
            size = len(_payload_text(payload).encode("utf-8"))
            block["resultBytes"] = size
            sizes.append(size)
    return sizes


def _row_role(row: dict[str, object]) -> str:
    for key in ("role", "type", "kind"):
        value = row.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip().casefold()
    message = row.get("message")
    if isinstance(message, dict):
        role = message.get("role")
        if isinstance(role, str):
            return role.strip().casefold()
    return ""


def classify_session(rows: list[dict[str, object]], *, source: str) -> tuple[str, str]:
    """Return (keep|drop, reason)."""
    if not rows:
        return "drop", "empty"
    roles = {_row_role(row) for row in rows}
    text = " ".join(blob for row in rows for blob in _text_blobs(row)).casefold()
    if any(
        marker in text
        for marker in ("isSidechain\": true", "issubagent", "\"subagent\"")
    ) or any("sidechain" in role or "subagent" in role for role in roles):
        # Explicit sidechain flags on rows.
        for row in rows:
            if row.get("isSidechain") is True or row.get("isSubagent") is True:
                return "drop", "subagent"
            if str(row.get("type", "")).casefold() in {"subagent", "sidechain"}:
                return "drop", "subagent"
    for row in rows:
        if row.get("isSidechain") is True or row.get("isSubagent") is True:
            return "drop", "subagent"
        agent = str(row.get("agentId") or row.get("parentSessionId") or "").strip()
        if agent and str(row.get("type", "")).casefold() in {"subagent", "sidechain"}:
            return "drop", "subagent"
    if "synthetic" in roles or any(
        str(row.get("source", "")).casefold() == "synthetic" for row in rows
    ):
        return "drop", "synthetic"
    if any(str(row.get("headless")).casefold() in {"1", "true", "yes"} for row in rows):
        return "drop", "headless"
    humanish = {"user", "human", "prompt", "user_message", "userpromptsubmit"}
    if roles & humanish or any(_row_role(row) == "user" for row in rows):
        return "keep", "human_session"
    # Claude often uses type=user rather than role.
    if any(str(row.get("type", "")).casefold() == "user" for row in rows):
        return "keep", "human_session"
    # Codex rollouts often nest under type=event_msg / payload
    for row in rows:
        payload = row.get("payload")
        if isinstance(payload, dict) and str(payload.get("type", "")).casefold() in {
            "user_message",
            "message",
        }:
            return "keep", "human_session"
        if str(row.get("type", "")).casefold() in {"response_item", "event_msg"}:
            role = ""
            if isinstance(payload, dict):
                role = str(payload.get("role") or payload.get("type") or "").casefold()
            if role in humanish or role == "user_message":
                return "keep", "human_session"
    del source
    return "drop", "no_human_turn"


def session_id_for(path: Path, host: str) -> str:
    stem = path.stem
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", f"{host}_{stem}")
    return safe[:120] or f"{host}_session"


def _redact_value(value: object) -> object:
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, list):
        return [_redact_value(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _redact_value(item) for key, item in value.items()}
    return value


def redact_rows(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    return [_redact_value(row) for row in rows if isinstance(row, dict)]  # type: ignore[misc]


def iter_session_files(root: Path) -> list[Path]:
    if not root.is_dir():
        return []
    files: list[Path] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        if path.name.casefold() in {"manifest.json", "config.json"}:
            continue
        if path.suffix.casefold() in {".jsonl", ".json"}:
            # Skip obvious non-session trees.
            parts = {part.casefold() for part in path.parts}
            if parts & {"skills", "plugins", "node_modules", ".git"}:
                continue
            files.append(path)
    return files


SUPPORTED_HOSTS = ("grok", "claude", "codex", "gemini", "opencode", "copilot", "cursor", "antigravity")


def host_roots(home: Path) -> list[tuple[str, Path]]:
    return [
        ("grok", os_environ_home(home, "GROK_HOME", ".grok") / "sessions"),
        ("claude", os_environ_home(home, "CLAUDE_CONFIG_DIR", ".claude") / "projects"),
        ("codex", os_environ_home(home, "CODEX_HOME", ".codex") / "sessions"),
        ("gemini", os_environ_home(home, "GEMINI_HOME", ".gemini") / "tmp"),
        ("gemini", os_environ_home(home, "GEMINI_HOME", ".gemini") / "sessions"),
        ("opencode", os_environ_home(home, "OPENCODE_HOME", ".local/share/opencode") / "sessions"),
        ("copilot", os_environ_home(home, "COPILOT_HOME", ".copilot") / "sessions"),
        ("cursor", os_environ_home(home, "CURSOR_HOME", ".cursor") / "projects"),
        ("antigravity", os_environ_home(home, "ANTIGRAVITY_HOME", ".gemini/antigravity-cli") / "brain"),
    ]


def os_environ_home(home: Path, env_name: str, default_name: str) -> Path:
    configured = os.environ.get(env_name)
    if configured:
        return Path(configured)
    return home / ".claude" if env_name == "CLAUDE_CONFIG_DIR" else home / default_name


def dedupe_key_for(sid: str, off: int, line: str) -> str:
    return hashlib.sha256(f"{sid}:{off}:{line}".encode("utf-8", errors="replace")).hexdigest()


def _ni(v: object) -> int:
    try: return 0 if isinstance(v, bool) or v is None else max(0, int(v))
    except (ValueError, TypeError): return 0


_pk = lambda d, *ks: _ni(next((d[k] for k in ks if k in d), 0))
_TF = ("prompt_tokens", "completion_tokens", "cache_write_5m_tokens", "cache_write_1h_tokens", "cache_read_tokens", "reasoning_tokens")


def _mk_ev(h: str, sid: str, dk: str, mode: str, model: str, sub: bool, p: int, o: int, cw5: int, cw1h: int, cr: int, r: int) -> dict[str, object]:
    return dict(host=h, session_id=sid, dedupe_key=dk, input_mode=mode, model=model, is_subagent=sub, **dict(zip(_TF, (max(0, p - cr - cw5 - cw1h) if mode == "INPUT_IS_TOTAL" else max(0, p), o, cw5, cw1h, cr, r))))


def iter_jsonl_with_offsets(path: Path, start_offset: int = 0) -> tuple[list[tuple[int, str, dict[str, object]]], int]:
    rows: list[tuple[int, str, dict[str, object]]] = []
    try:
        pos = start_offset if 0 <= start_offset <= path.stat().st_size else 0
        with path.open("rb") as fh:
            fh.seek(pos)
            while (raw := fh.readline()) and raw.endswith(b"\n"):
                lo, pos = pos, fh.tell(); ln = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                if not ln.strip(): continue
                try: obj = json.loads(ln)
                except json.JSONDecodeError: continue
                if isinstance(obj, dict): rows.append((lo, ln, obj))
    except OSError: return [], start_offset
    return rows, pos


def opencode_bridge_esm() -> str:
    return "import { appendFileSync } from 'node:fs';\nexport const recordUsage = (o, e) => appendFileSync(o, JSON.stringify({host:'opencode',session_id:e.sessionID,model:e.modelID,tokens:{input:e.tokens?.input??0,output:e.tokens?.output??0,reasoning:e.tokens?.reasoning??0,cache:{read:e.tokens?.cache?.read??0,write:e.tokens?.cache?.write??0}}})+'\\n');\n"


def _extract_claude_file(path: Path, sid: str, start_offset: int, is_sub: bool, up: dict[object, dict[str, object]]) -> int:
    recs, new_off = iter_jsonl_with_offsets(path, start_offset)
    for off, raw, row in recs:
        msg = row.get("message") if isinstance(row.get("message"), dict) else {}
        model, u = str(msg.get("model") or row.get("model") or ""), (msg.get("usage") if isinstance(msg.get("usage"), dict) else row.get("usage"))
        if model == "<synthetic>" or str(row.get("source") or "").casefold() == "synthetic" or not isinstance(u, dict): continue
        cc = u.get("cache_creation") if isinstance(u.get("cache_creation"), dict) else {}
        cw5, cw1h = _ni(cc.get("ephemeral_5m_input_tokens")), _ni(cc.get("ephemeral_1h_input_tokens"))
        cnt = (_ni(u.get("input_tokens")), _ni(u.get("output_tokens")), cw5 if (cw5 or cw1h) else _ni(u.get("cache_creation_input_tokens")), cw1h, _ni(u.get("cache_read_input_tokens")), _ni(u.get("reasoning_tokens")))
        if not sum(cnt): continue
        mid, rid, dk = msg.get("id") or row.get("message_id"), row.get("requestId") or row.get("request_id"), dedupe_key_for(sid, off, raw)
        k: object = (str(mid), str(rid)) if (mid or rid) else dk; prev = up.get(k)
        ev = _mk_ev("claude", sid, dk if prev is None else str(prev["dedupe_key"]), "INPUT_IS_UNCACHED", model, is_sub, *cnt)
        if prev is not None:
            for fk in _TF: ev[fk] = max(_ni(prev.get(fk)), _ni(ev[fk]))
        up[k] = ev
    return new_off


def _otlp_attrs(items: object) -> dict[str, object]:
    if isinstance(items, dict): return items
    return {str(it["key"]): (next((it["value"][k] for k in ("intValue", "doubleValue", "stringValue", "boolValue") if k in it["value"]), it["value"]) if isinstance(it.get("value"), dict) else it.get("value")) for it in (items if isinstance(items, list) else []) if isinstance(it, dict) and "key" in it}


_SUBAGENT_OFFSETS: dict[tuple[str, str], int] = {}
_SUBAGENT_OFFSETS_LOCK = threading.Lock()
_MAX_SUBAGENT_OFFSETS = 4096


def read_gemini_otlp(path: Path, *, session_id: str = "", start_offset: int = 0) -> tuple[list[dict[str, object]], int, int]:
    sid, evs, cmp_n = (session_id or session_id_for(path, "gemini")), [], 0
    if path.suffix.casefold() == ".json":
        try:
            size = path.stat().st_size
            if start_offset == size:
                return [], 0, size
            rt = path.read_text(encoding="utf-8", errors="replace"); p = json.loads(rt)
            recs, new_off = ([(0, rt, p)] if isinstance(p, dict) else []), size
        except (OSError, json.JSONDecodeError): return [], 0, start_offset
    else:
        recs, new_off = iter_jsonl_with_offsets(path, start_offset)
    def _v(off: int, raw: str, n: dict[str, object]) -> None:
        nonlocal cmp_n
        a = _otlp_attrs(n.get("attributes")); en = str(n.get("name") or n.get("event.name") or n.get("type") or a.get("event.name") or "")
        if "chat_compression" in en: cmp_n += 1; return
        if "token.usage" in en or "gen_ai.usage.input_tokens" in a or "input_token_count" in a:
            cnt = (_pk(a, "gen_ai.usage.input_tokens", "input_token_count", "input"), _pk(a, "gen_ai.usage.output_tokens", "output_token_count", "output"), _pk(a, "gen_ai.usage.cache_creation.input_tokens"), 0, _pk(a, "gen_ai.usage.cache_read.input_tokens", "cached_content_token_count", "cached"), _pk(a, "gen_ai.usage.reasoning_tokens", "thoughts_token_count", "thoughts"))
            if sum(cnt): evs.append(_mk_ev("gemini", sid, dedupe_key_for(sid, off, raw), "INPUT_IS_TOTAL", str(a.get("gen_ai.request.model") or a.get("model") or ""), False, *cnt))
        for rk in ("resourceLogs", "scopeLogs", "logRecords", "resourceMetrics", "scopeMetrics", "metrics", "events"):
            for it in (n.get(rk) if isinstance(n.get(rk), list) else []):
                if isinstance(it, dict): _v(off, raw, it)
    for off, raw, obj in recs: _v(off, raw, obj)
    return evs, cmp_n, new_off


def read_host_token_events(path: Path, host: str, *, session_id: str = "", start_offset: int = 0, include_subagents: bool = True, subagent_offsets: dict[str, int] | None = None) -> tuple[list[dict[str, object]], int]:
    h = host.strip().casefold(); sid = session_id or session_id_for(path, h)
    if h == "gemini": evs, _, off = read_gemini_otlp(path, session_id=sid, start_offset=start_offset); return evs, off
    if h == "claude":
        up: dict[object, dict[str, object]] = {}; off = _extract_claude_file(path, sid, start_offset, False, up)
        if include_subagents and (sd := path.parent / path.stem / "subagents").is_dir():
            for sp in sorted(sd.glob("*.jsonl")):
                resolved = str(sp.resolve())
                if subagent_offsets is not None:
                    sub_start = int(subagent_offsets.get(resolved, 0))
                    subagent_offsets[resolved] = _extract_claude_file(sp, f"{sid}:{sp.stem}", sub_start, True, up)
                else:
                    skey = (sid, resolved)
                    with _SUBAGENT_OFFSETS_LOCK:
                        sub_start = 0 if start_offset == 0 else _SUBAGENT_OFFSETS.get(skey, 0)
                    new_sub_off = _extract_claude_file(sp, f"{sid}:{sp.stem}", sub_start, True, up)
                    with _SUBAGENT_OFFSETS_LOCK:
                        if skey not in _SUBAGENT_OFFSETS and len(_SUBAGENT_OFFSETS) >= _MAX_SUBAGENT_OFFSETS:
                            _SUBAGENT_OFFSETS.pop(next(iter(_SUBAGENT_OFFSETS)))
                        _SUBAGENT_OFFSETS[skey] = new_sub_off
        return list(up.values()), off
    recs, off = iter_jsonl_with_offsets(path, start_offset); evs = []
    for lo, raw, row in recs:
        pl = row.get("payload") if isinstance(row.get("payload"), dict) else row
        pt, info = str(pl.get("type") or row.get("type") or ""), (pl.get("info") if isinstance(pl.get("info"), dict) else {})
        u = ((info.get("last_token_usage") or pl.get("usage") or row.get("usage")) if (h == "codex" and pt in {"token_count", "PostModelRequest"}) else (pl.get("tokens") or row.get("tokens") or pl.get("usage")) if h == "opencode" else (None if h == "codex" else (pl.get("usage") or pl.get("token_usage") or pl.get("last_token_usage") or pl.get("tokens") or row.get("usage"))))
        if not isinstance(u, dict): continue
        co = u.get("cache") if isinstance(u.get("cache"), dict) else {}
        cnt = (_pk(u, "input_tokens", "prompt_tokens", "input"), _pk(u, "output_tokens", "completion_tokens", "output"), _pk(u, "cache_write_5m_tokens", "cache_creation_input_tokens") or _ni(co.get("write")), _pk(u, "cache_write_1h_tokens"), _pk(u, "cached_input_tokens", "cache_read_input_tokens", "cache_read_tokens") or _ni(co.get("read")), _pk(u, "reasoning_tokens", "reasoning"))
        if sum(cnt): evs.append(_mk_ev(h, sid, dedupe_key_for(sid, lo, raw), "INPUT_IS_TOTAL", str(pl.get("model") or row.get("model") or ""), bool(row.get("isSubagent") or row.get("isSidechain")), *cnt))
    return evs, off


def collect(home: Path, out: Path) -> dict[str, object]:
    out.mkdir(parents=True, exist_ok=True)
    sessions_dir = out / "sessions"
    sessions_dir.mkdir(exist_ok=True)
    sessions: list[dict[str, object]] = []
    dropped: dict[str, int] = {
        "missing_roots": 0,
        "empty": 0,
        "subagent": 0,
        "synthetic": 0,
        "headless": 0,
        "no_human_turn": 0,
        "unreadable": 0,
    }
    seen_roots: set[Path] = set()
    for host, root in host_roots(home):
        resolved = root
        if resolved in seen_roots:
            continue
        seen_roots.add(resolved)
        if not resolved.is_dir():
            dropped["missing_roots"] += 1
            continue
        for path in iter_session_files(resolved):
            rows = _read_json_or_jsonl(path)
            if not rows:
                dropped["unreadable"] = dropped.get("unreadable", 0) + 1
                continue
            decision, reason = classify_session(rows, source=host)
            if decision != "keep":
                dropped[reason] = dropped.get(reason, 0) + 1
                continue
            tool_result_bytes = stamp_tool_result_bytes(rows)
            sid = session_id_for(path, host)
            payload = {
                "id": sid,
                "host": host,
                "sourcePath": str(path),
                "keptReason": reason,
                "toolResultBytes": tool_result_bytes,
                "messages": redact_rows(rows),
            }
            target = sessions_dir / f"{sid}.json"
            target.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
            # Guard: credentials must not survive redaction in written output.
            written = target.read_text(encoding="utf-8")
            if SECRET.search(written) or BEARER.search(written) or SK_TOKEN.search(written):
                # Re-redact whole file as a belt-and-suspenders pass.
                target.write_text(redact(written), encoding="utf-8")
            sessions.append(
                {
                    "id": sid,
                    "host": host,
                    "path": str(target.relative_to(out)),
                    "sourcePath": str(path),
                }
            )
    manifest = {
        "schemaVersion": 1,
        "createdAt": datetime.now(timezone.utc).isoformat(),
        "home": str(home),
        "sessions_kept": len(sessions),
        "sessions": sessions,
        "dropped": dropped,
        "next": "python3 .chaos-engine/runtime/learn_traces.py learn --out <run-dir> (or prepare/offline/finalize); see references/learn-traces.md",
    }
    (out / "manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
    return manifest




def _empty_pressure() -> dict[str, int]:
    return {
        "tool_results": 0,
        "tool_result_bytes": 0,
        "model_turns": 0,
        "tool_turns": 0,
        "pipe_turns": 0,
        "uncached_tokens": 0,
        "intermediate_uncached_tokens": 0,
        "usage_events": 0,
    }


def _content_blocks(row: dict[str, object]) -> list[dict[str, object]]:
    message = row.get("message")
    content = message.get("content") if isinstance(message, dict) else row.get("content")
    if isinstance(content, list):
        return [block for block in content if isinstance(block, dict)]
    return []


def _add_result_bytes(acc: dict[str, int], block: dict[str, object]) -> None:
    stamped = block.get("resultBytes")
    if isinstance(stamped, int):
        size = stamped
    else:
        payload = block.get("content", block.get("output", block.get("result", block.get("text"))))
        size = len(_payload_text(payload).encode("utf-8"))
    acc["tool_result_bytes"] += size
    acc["tool_results"] += 1


def score_claude_rows(rows: list[dict[str, object]]) -> dict[str, int]:
    """Claude transcripts: input_tokens is the uncached portion of that request."""
    acc = _empty_pressure()
    pending_one = False
    pending_tools = False
    seen: set[object] = set()
    buffer_id: object = None
    buffer_blocks: list[dict[str, object]] = []
    buffer_usage: dict[str, object] | None = None

    def flush() -> None:
        nonlocal buffer_id, buffer_blocks, buffer_usage, pending_one, pending_tools
        if buffer_id is None and not buffer_blocks and buffer_usage is None:
            pending_one = False
            pending_tools = False
            return
        tool_uses = sum(1 for block in buffer_blocks if str(block.get("type")) == "tool_use")
        texts = sum(
            1
            for block in buffer_blocks
            if str(block.get("type")) == "text" and str(block.get("text") or "").strip()
        )
        key = buffer_id if buffer_id is not None else id(buffer_usage)
        if isinstance(buffer_usage, dict) and key not in seen and "input_tokens" in buffer_usage:
            seen.add(key)
            uncached = int(buffer_usage.get("input_tokens") or 0)
            acc["uncached_tokens"] += uncached
            acc["usage_events"] += 1
            if pending_tools:
                acc["intermediate_uncached_tokens"] += uncached
        if tool_uses or texts or buffer_usage is not None:
            acc["model_turns"] += 1
            if tool_uses:
                acc["tool_turns"] += 1
            if pending_one and tool_uses == 1 and texts == 0:
                acc["pipe_turns"] += 1
        buffer_id = None
        buffer_blocks = []
        buffer_usage = None
        pending_one = False
        pending_tools = False

    for row in rows:
        if not isinstance(row, dict) or row.get("isSidechain") is True:
            continue
        kind = str(row.get("type") or "")
        if kind == "assistant":
            message = row.get("message") if isinstance(row.get("message"), dict) else {}
            message_id = message.get("id") if isinstance(message, dict) else None
            if buffer_blocks and message_id != buffer_id:
                flush()
            buffer_id = message_id
            buffer_blocks.extend(_content_blocks(row))
            usage = message.get("usage") if isinstance(message, dict) else None
            if isinstance(usage, dict):
                buffer_usage = usage
            continue
        if buffer_blocks or buffer_usage is not None:
            flush()
        if kind != "user":
            continue
        blocks = _content_blocks(row)
        tool_blocks = [block for block in blocks if str(block.get("type")) == "tool_result"]
        text_blocks = [
            block
            for block in blocks
            if str(block.get("type")) == "text" and str(block.get("text") or "").strip()
        ]
        for block in tool_blocks:
            _add_result_bytes(acc, block)
        pending_tools = bool(tool_blocks) and not text_blocks
        pending_one = len(tool_blocks) == 1 and not text_blocks
    if buffer_blocks or buffer_usage is not None:
        flush()
    return acc


def score_codex_rows(rows: list[dict[str, object]]) -> dict[str, int]:
    """Codex rollouts. Uncached is input_tokens minus cached_input_tokens on last_token_usage."""
    acc = _empty_pressure()
    pending_outputs = 0
    for row in rows:
        if not isinstance(row, dict):
            continue
        payload = row.get("payload") if isinstance(row.get("payload"), dict) else {}
        if not isinstance(payload, dict):
            continue
        kind = str(payload.get("type") or "")
        if kind == "message" and str(payload.get("role") or "").casefold() in {"user", "user_message"}:
            pending_outputs = 0
            acc["model_turns"] += 0
            continue
        if kind == "custom_tool_call_output":
            _add_result_bytes(acc, payload)
            pending_outputs += 1
            continue
        if kind == "custom_tool_call":
            acc["model_turns"] += 1
            acc["tool_turns"] += 1
            if pending_outputs == 1:
                acc["pipe_turns"] += 1
            pending_outputs = 0
            continue
        if kind != "token_count":
            continue
        info = payload.get("info") if isinstance(payload.get("info"), dict) else {}
        last = info.get("last_token_usage") if isinstance(info, dict) else None
        if not isinstance(last, dict) or "input_tokens" not in last:
            continue
        uncached = int(last.get("input_tokens") or 0) - int(last.get("cached_input_tokens") or 0)
        if uncached < 0:
            uncached = 0
        acc["uncached_tokens"] += uncached
        acc["usage_events"] += 1
        if pending_outputs:
            acc["intermediate_uncached_tokens"] += uncached
    return acc


def _merge_pressure(total: dict[str, int], part: dict[str, int]) -> None:
    for key, value in part.items():
        total[key] = total.get(key, 0) + int(value)


def _pressure_report(acc: dict[str, int], *, grok_tool_result_bytes: int, grok_tool_results: int) -> dict[str, object]:
    turns = acc["model_turns"]
    uncached = acc["uncached_tokens"]
    pipe_share = (acc["pipe_turns"] / turns) if turns else None
    intermediate_share = (acc["intermediate_uncached_tokens"] / uncached) if uncached else None
    attributable = acc["usage_events"] > 0 and turns > 0
    if pipe_share is None and intermediate_share is None:
        decision = "incomplete"
    elif (pipe_share is not None and pipe_share < 0.20) or (
        intermediate_share is not None and intermediate_share < 0.25
    ):
        decision = "drop"
    elif pipe_share is None or intermediate_share is None:
        decision = "incomplete"
    else:
        decision = "keep"
    return {
        "measurable": attributable,
        "decision": decision,
        "model_turns": turns,
        "pipe_turns": acc["pipe_turns"],
        "pipe_share": pipe_share,
        "uncached_tokens": uncached,
        "intermediate_uncached_tokens": acc["intermediate_uncached_tokens"],
        "intermediate_share": intermediate_share,
        "tool_results": acc["tool_results"],
        "tool_result_bytes": acc["tool_result_bytes"],
        "grok_tool_results": grok_tool_results,
        "grok_tool_result_bytes": grok_tool_result_bytes,
        "grok_token_share": None,
        "note": (
            "Grok usage.json is per user turn, so tool-result bytes are counted "
            "and are not converted into a share of uncached tokens."
        ),
    }


_MARKDOWN_SECTION = re.compile(r"^## (User|Assistant|Tools)\s*$", re.M)


def score_markdown_transcript(text: str) -> dict[str, object]:
    """Zero-LLM share of chained tool sections and intermediate tool-result bytes."""
    parts = _MARKDOWN_SECTION.split(text or "")
    sections: list[tuple[str, str]] = []
    if len(parts) > 1:
        pairs = parts[1:]
        for index in range(0, len(parts) - 1, 2):
            if index + 1 >= len(pairs):
                break
            sections.append((str(pairs[index]), str(pairs[index + 1])))
    tool_indexes = [index for index, (kind, _body) in enumerate(sections) if kind == "Tools"]
    chained = 0
    for index in tool_indexes:
        for kind, _body in sections[index + 1 :]:
            if kind == "User":
                break
            if kind == "Tools":
                chained += 1
                break
    tool_bytes = 0
    intermediate_bytes = 0
    for index in tool_indexes:
        size = len(sections[index][1].strip("\n").encode("utf-8"))
        tool_bytes += size
        # Intermediate only when another tool section follows before the next
        # user turn. A final assistant section after the last tools block is
        # not another tool result.
        for kind, _body in sections[index + 1 :]:
            if kind == "User":
                break
            if kind == "Tools":
                intermediate_bytes += size
                break
    tool_count = len(tool_indexes)
    return {
        "tool_sections": tool_count,
        "chained_tool_sections": chained,
        "tool_bytes": tool_bytes,
        "intermediate_tool_bytes": intermediate_bytes,
        "chained_tool_output_share": (chained / tool_count) if tool_count else None,
        "intermediate_tool_result_share": (intermediate_bytes / tool_bytes) if tool_bytes else None,
        "llm_calls": 0,
    }


def format_step0(report: dict[str, object]) -> str:
    def num(value: object) -> str:
        if isinstance(value, float):
            return f"{value:.6f}"
        return "unmeasured"

    return (
        "Zero-LLM step 0 over harness-ab transcripts. "
        f"transcripts={report.get('transcripts')}. "
        f"chained tool-output share={num(report.get('chained_tool_output_share'))}. "
        f"intermediate tool-result share={num(report.get('intermediate_tool_result_share'))}. "
        f"llm_calls={report.get('llm_calls')}.\n"
    )


def harness_ab_step0(root: Path) -> dict[str, object]:
    """Score the frozen harness-ab markdown transcripts. No model call."""
    folder = Path(root)
    paths = sorted(path for path in folder.glob("*/*/transcript.md") if path.is_file())
    chained = 0
    tools = 0
    intermediate = 0
    total_bytes = 0
    for path in paths:
        scored = score_markdown_transcript(path.read_text(encoding="utf-8"))
        chained += int(scored["chained_tool_sections"])
        tools += int(scored["tool_sections"])
        intermediate += int(scored["intermediate_tool_bytes"])
        total_bytes += int(scored["tool_bytes"])
    report: dict[str, object] = {
        "transcripts": len(paths),
        "llm_calls": 0,
        "tool_sections": tools,
        "chained_tool_sections": chained,
        "chained_tool_output_share": (chained / tools) if tools else None,
        "intermediate_tool_result_share": (intermediate / total_bytes) if total_bytes else None,
    }
    report["summary"] = format_step0(report).rstrip("\n")
    return report


def code_mode_step0_decision(report: dict[str, object]) -> str:
    decision = report.get("decision")
    return str(decision) if decision in {"keep", "drop", "incomplete"} else "incomplete"


def _grok_tool_bytes(path: Path) -> tuple[int, int]:
    count = 0
    size = 0
    for row in _read_jsonl(path):
        if str(row.get("type") or "") != "tool_result":
            continue
        count += 1
        content = row.get("content")
        size += len(_payload_text(content).encode("utf-8"))
    return count, size


def measure_tool_result_pressure(home: Path) -> dict[str, object]:
    """Score on-disk sessions. Missing sizes or usage leave the share unset."""
    acc = _empty_pressure()
    grok_results = 0
    grok_bytes = 0
    files = 0
    for host, root in host_roots(home):
        if not root.is_dir():
            continue
        paths = (
            sorted(root.rglob("chat_history.jsonl"))
            if host == "grok"
            else [path for path in iter_session_files(root) if path.suffix.casefold() == ".jsonl"]
        )
        for path in paths:
            files += 1
            if host == "grok":
                count, size = _grok_tool_bytes(path)
                grok_results += count
                grok_bytes += size
                continue
            rows = _read_json_or_jsonl(path)
            if not rows:
                continue
            if host == "claude":
                _merge_pressure(acc, score_claude_rows(rows))
            elif host == "codex":
                _merge_pressure(acc, score_codex_rows(rows))
    report = _pressure_report(acc, grok_tool_result_bytes=grok_bytes, grok_tool_results=grok_results)
    report["files"] = files
    report["home"] = str(home)
    return report


def _load_mrv():
    import importlib.util

    path = Path(__file__).resolve().with_name("learn_traces_mrv.py")
    module = _ce_load_module("chaos_engine_learn_traces_mrv", path)
    return module


def prepare(run_dir: Path) -> dict[str, object]:
    return _load_mrv().prepare(run_dir)


def offline_map_reduce_verify(run_dir: Path) -> dict[str, object]:
    return _load_mrv().offline_map_reduce_verify(run_dir)


def finalize(run_dir: Path) -> dict[str, object]:
    return _load_mrv().finalize(run_dir)


def learn(
    run_dir: Path,
    *,
    home: Path | None = None,
    collect_first: bool = True,
    offline: bool = True,
) -> dict[str, object]:
    return _load_mrv().learn(
        run_dir,
        collect_fn=collect,
        home=home,
        collect_first=collect_first,
        offline=offline,
    )


def is_forbidden_target(target: str) -> bool:
    return _load_mrv().is_forbidden_target(target)


def is_git_tracked_overlay_target(target: str) -> bool:
    return _load_mrv().is_git_tracked_overlay_target(target)



def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="learn_traces.py")
    sub = parser.add_subparsers(dest="cmd", required=True)
    collect_p = sub.add_parser("collect", help="collect redacted host sessions")
    collect_p.add_argument("--home", type=Path, default=None)
    collect_p.add_argument("--out", type=Path, required=True)
    prepare_p = sub.add_parser(
        "prepare", help="write map/reduce/verify file layout + prompts"
    )
    prepare_p.add_argument("--run-dir", type=Path, required=True)
    offline_p = sub.add_parser(
        "offline",
        help="deterministic map-reduce-verify fill (scripts/tests; no host TUI)",
    )
    offline_p.add_argument("--run-dir", type=Path, required=True)
    finalize_p = sub.add_parser(
        "finalize", help="fail-closed report.md + actions.json from verify/"
    )
    finalize_p.add_argument("--run-dir", type=Path, required=True)
    learn_p = sub.add_parser(
        "learn",
        help="portable /learn: collect + map-reduce-verify + report (default offline)",
    )
    learn_p.add_argument("--out", type=Path, required=True)
    learn_p.add_argument("--home", type=Path, default=None)
    learn_p.add_argument(
        "--no-collect",
        action="store_true",
        help="reuse existing run-dir manifest/sessions",
    )
    learn_p.add_argument(
        "--host-agents",
        action="store_true",
        help="prepare only; do not run offline map-reduce (await subagents)",
    )
    args = parser.parse_args(argv)
    if args.cmd in {"collect", "learn"} and args.home is None:
        try:
            from runtime.user_paths import home_dir
        except ImportError:
            from user_paths import home_dir

        args.home = home_dir()
    if args.cmd == "collect":
        manifest = collect(args.home.expanduser(), args.out)
        print(json.dumps({"run_dir": str(args.out), **manifest}))
        return 0
    if args.cmd == "prepare":
        layout = prepare(args.run_dir)
        print(json.dumps({"run_dir": str(args.run_dir), **layout}))
        return 0
    if args.cmd == "offline":
        verdict = offline_map_reduce_verify(args.run_dir)
        print(json.dumps({"run_dir": str(args.run_dir), **verdict}))
        return 0
    if args.cmd == "finalize":
        try:
            actions = finalize(args.run_dir)
        except FileNotFoundError as error:
            print(json.dumps({"ok": False, "error": str(error)}), file=sys.stderr)
            return 2
        print(json.dumps({"run_dir": str(args.run_dir), **actions}))
        return 0
    if args.cmd == "learn":
        result = learn(
            args.out,
            home=args.home.expanduser(),
            collect_first=not args.no_collect,
            offline=not args.host_agents,
        )
        print(json.dumps(result))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
