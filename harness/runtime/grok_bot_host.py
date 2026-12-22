#!/usr/bin/env python3
"""Host-exclusive Grok Bot MCP bundle and HMAC-SHA256 Enterprise Inference Hook verifier."""
from __future__ import annotations
import hashlib, hmac, json
from pathlib import Path

VERIFIER = '''#!/usr/bin/env python3
import hashlib, hmac, json, os, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
class H(BaseHTTPRequestHandler):
    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        sec = os.environ.get("GROK_INFERENCE_HOOK_SECRET", "")
        sig = self.headers.get("X-Grok-Signature", "").split("=", 1)[-1].strip()
        exp = hmac.new(sec.encode(), raw, hashlib.sha256).hexdigest() if sec else ""
        if not sec or not hmac.compare_digest(exp, sig):
            code, res = 401, {"action": "block", "reason": "INVALID_SIGNATURE"}
        else:
            p = json.loads(raw.decode() or "{}")
            if p.get("event") in {"summary_frame", "compaction"}:
                code, res = 409, {"action": "block", "reason": "COMPACTION_REACK_REQUIRED"}
            elif p.get("mutating") and not p.get("chaos_session_acked"):
                code, res = 403, {"action": "block", "reason": "SESSION_UNINITIALIZED"}
            else:
                code, res = 200, {"action": "allow"}
        body = json.dumps(res).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def log_message(self, *_): return
HTTPServer(("127.0.0.1", int(sys.argv[1] if len(sys.argv) > 1 else "8766")), H).serve_forever()
'''

def verify_inference_signature(body: bytes, header_sig: str, secret: str) -> bool:
    if not secret or not header_sig:
        return False
    return hmac.compare_digest(hmac.new(secret.encode(), body, hashlib.sha256).hexdigest(), header_sig.split("=", 1)[-1].strip())

def grok_compat_template() -> str:
    return "[compat]\nclaude = false\ncursor = false\n"

def emit_grok_bot_bundle(project: Path) -> list[str]:
    b = Path(project) / ".grok-bot"
    b.mkdir(parents=True, exist_ok=True)
    cfg = {"schema": 1, "host": "grok-bot", "stdio": {"command": "python3", "args": [".chaos-engine/tool.py", "mcp-gate-serve", "--host", "grok-bot"]}, "streamableHttp": {"url": "http://127.0.0.1:8765/mcp"}, "inferenceHook": {"mode": "Validate Tool Calls", "onError": "Block the Request", "secretPrefix": "whsec_"}}
    (b / "mcp-server.json").write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    (b / "inference-hook-verifier.py").write_text(VERIFIER, encoding="utf-8")
    return [".grok-bot/mcp-server.json", ".grok-bot/inference-hook-verifier.py"]
