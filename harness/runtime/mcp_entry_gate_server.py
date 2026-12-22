#!/usr/bin/env python3
"""Host-neutral chaos-gate-mcp JSON-RPC 2.0 server (stdio + loopback HTTP)."""
from __future__ import annotations
import argparse, importlib.util, json, os, subprocess, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

SAFE_EXEC = frozenset({"entry", "retrieve", "pre-done", "dod", "checkpoint", "resume", "verify-turn", "doctor", "mcp"})
TOOL_SCHEMAS = [
    {"name": "chaos_bootstrap", "description": "Ack entry and mint CE-EPOCH nonce.", "inputSchema": {"type": "object", "properties": {"session_id": {"type": "string"}, "host": {"type": "string"}}}},
    {"name": "chaos_status", "description": "Check entry receipt without repeating instructions.", "inputSchema": {"type": "object", "properties": {"session_id": {"type": "string"}, "ce_nonce": {"type": "string"}}}},
    {"name": "chaos_exec", "description": "Run allowlisted tool.py command with CE-EPOCH nonce.", "inputSchema": {"type": "object", "required": ["command"], "properties": {"command": {"type": "string"}, "args": {"type": "array", "items": {"type": "string"}}, "session_id": {"type": "string"}, "ce_nonce": {"type": "string"}}}},
]
_TURNS: dict[str, int] = {}

def _gate():
    mod_name = "ce_entry_gate_mcp"
    if mod_name in sys.modules:
        return sys.modules[mod_name]
    spec = importlib.util.spec_from_file_location(mod_name, Path(__file__).resolve().parents[1] / "hooks" / "entry_gate.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    try:
        spec.loader.exec_module(mod)
    except BaseException:
        sys.modules.pop(mod_name, None)
        raise
    return mod

def _scrub(text: str, n: int) -> str:
    try:
        from runtime.error_scrubber import scrub_sensitive_error
    except ImportError:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from runtime.error_scrubber import scrub_sensitive_error
    return scrub_sensitive_error(text, n)

def _reply(obj: dict, is_error: bool = False) -> dict:
    return {"isError": is_error, "content": [{"type": "text", "text": json.dumps(obj)}]}

def handle_tool_call(name: str, args: dict | None, *, root: Path | None = None, host: str = "", lenient_watermark: bool = False) -> dict:
    p = args if isinstance(args, dict) else {}
    gate = _gate()
    proj = gate.resolve_entry_root(root)
    h = str(p.get("host") or host or os.environ.get("CHAOS_ENGINE_HOST") or "mcp-client").strip().casefold()
    sid = str(p.get("session_id") or "").strip() or gate.derive_fallback_session_id(host=h, cwd=proj)
    if name == "chaos_bootstrap":
        n = str(gate.load_entry_state(proj, sid).get("epochNonce") or "") or gate.mint_epoch_nonce()
        u = gate.mark_entrypoint_acked(sid, root=proj, host_id=h, epoch_nonce=n)
        return _reply({"status": "ok", "sessionId": sid, "host": h, "epochNonce": u["epochNonce"], "compactionEpoch": u["compactionEpoch"]})
    if name not in {"chaos_status", "chaos_exec"}:
        return _reply({"code": "UNKNOWN_TOOL", "tool": name}, True)
    _TURNS[sid] = _TURNS.get(sid, 0) + 1
    st, state, info = gate.verify_or_rotate_epoch_nonce(sid, str(p.get("ce_nonce") or ""), root=proj, host=h)
    if lenient_watermark and st == "compacted" and _TURNS[sid] <= 3:
        st = "ok"
    if st == "uninitialized":
        return _reply({"code": "SESSION_UNINITIALIZED", "epochNonce": info["epochNonce"], "sessionId": sid, "remediation": "Call chaos_bootstrap first."}, True)
    if st == "compacted":
        pillars = ",".join(state.get("activePillars") or ("caveman=ultra", "ponytail=ultra"))
        cap = f"RE-ANCHOR nonce={info['epochNonce']} epoch={state.get('compactionEpoch', 0)} pillars={pillars} checklist={proj}/.chaos-engine/state/active-checklist.md"[:400]
        return _reply({"code": "NONCE_EVICTED_BY_COMPACTION", "epochNonce": info["epochNonce"], "sessionId": sid, "capsule": cap}, True)
    if name == "chaos_status":
        return _reply({"status": "ok", "sessionId": sid, "epochNonce": state.get("epochNonce", ""), "compactionEpoch": state.get("compactionEpoch", 0)})
    cmd = str(p.get("command") or "").strip()
    if cmd not in SAFE_EXEC:
        return _reply({"code": "COMMAND_NOT_ALLOWED", "command": cmd}, True)
    tool_py = Path(__file__).resolve().parents[1] / "tool.py"
    proc = subprocess.run([sys.executable, str(tool_py), cmd, *[str(x) for x in (p.get("args") or [])]], cwd=proj, capture_output=True, text=True, check=False)
    out = (proc.stdout or proc.stderr or "").strip()
    return _reply({"exitCode": proc.returncode, "command": cmd, "output": out[:1600] if proc.returncode == 0 else _scrub(out, 1600)}, proc.returncode != 0)

def _disabled(kw: dict) -> frozenset[str]:
    raw = kw.pop("disabled_tools", None)
    raw = os.environ.get("CHAOS_GATE_DISABLED_TOOLS", "") if raw is None else raw
    return frozenset(x.strip() for x in (raw.split(",") if isinstance(raw, str) else raw) if str(x).strip())

def handle_jsonrpc(msg: dict, **kw: object) -> dict | None:
    off = _disabled(kw)
    mid, m, p = msg.get("id"), str(msg.get("method") or ""), msg.get("params") if isinstance(msg.get("params"), dict) else {}
    if m == "initialize":
        return {"jsonrpc": "2.0", "id": mid, "result": {"protocolVersion": "2025-03-26", "serverInfo": {"name": "chaos-gate-mcp", "version": "1.0.0"}, "capabilities": {"tools": {}}}}
    if m == "notifications/initialized" or (mid is None and m != "tools/call"):
        return None
    if m == "tools/list":
        return {"jsonrpc": "2.0", "id": mid, "result": {"tools": [t for t in TOOL_SCHEMAS if t["name"] not in off]}}
    if m == "tools/call":
        if str(p.get("name") or "") in off:
            return {"jsonrpc": "2.0", "id": mid, "result": _reply({"code": "MCP_TOOL_DISABLED_BY_POLICY", "tool": p.get("name")}, True)}
        return {"jsonrpc": "2.0", "id": mid, "result": handle_tool_call(str(p.get("name") or ""), p.get("arguments"), **kw)}
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": m}}

def serve_stdio(**kw: object) -> int:
    while (line := sys.stdin.readline()):
        s = line.strip()
        if not s:
            continue
        framed = s.lower().startswith("content-length:")
        if framed:
            n = int(s.split(":", 1)[1].strip())
            while sys.stdin.readline().strip():
                pass
            s = sys.stdin.read(n)
        resp = handle_jsonrpc(json.loads(s), **kw)
        if resp is not None:
            raw = json.dumps(resp)
            sys.stdout.write(f"Content-Length: {len(raw.encode())}\r\n\r\n{raw}" if framed else raw + "\n")
            sys.stdout.flush()
    return 0

def serve_http(port: int, **kw: object) -> int:
    class H(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            resp = handle_jsonrpc(json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()), **kw)
            body = b"" if resp is None else json.dumps(resp).encode()
            self.send_response(200 if resp is not None else 204)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "private, no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if body:
                self.wfile.write(body)
        def log_message(self, *_: object) -> None:
            return
    HTTPServer(("127.0.0.1", port), H).serve_forever()
    return 0

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--transport", choices=("stdio", "http"), default="stdio")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--host", default="")
    ap.add_argument("--project", type=Path, default=None)
    ap.add_argument("--lenient-watermark", action="store_true")
    ap.add_argument("--disable-tool", action="append", default=None)
    a = ap.parse_args(argv)
    kw = dict(root=a.project, host=a.host, lenient_watermark=a.lenient_watermark, disabled_tools=a.disable_tool)
    return serve_http(a.port, **kw) if a.transport == "http" else serve_stdio(**kw)

if __name__ == "__main__":
    raise SystemExit(main())
