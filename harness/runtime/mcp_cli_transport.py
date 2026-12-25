"""Stdio and streamable-HTTP MCP client. Stdlib only. One call, then close."""
from __future__ import annotations
import base64
import contextlib
import hashlib
import http.client
import json
import os
import queue
import re
import secrets
import ssl
import subprocess
import threading
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any
from runtime import mcp_gateway
from runtime.mcp_cli_config import (
    SPKI_PIN_RE,
    WELL_KNOWN_PATHS,
    expand_env_vars,
    host_allowed,
    normalize_capabilities_doc,
    resolve_command,
)
def _oauth_state_dir() -> Path:
    from runtime.user_paths import state_dir
    return state_dir() / "mcp-oauth"
def _oauth_access_token(entry: dict) -> str:
    from runtime.cob_crush import load_oauth_token, store_oauth_token
    state = _oauth_state_dir()
    incoming = entry.get("oauth_token")
    if isinstance(incoming, dict) and incoming:
        store_oauth_token(state, incoming)
    stored = load_oauth_token(state)
    token = stored.get("access_token") or stored.get("token") or ""
    return str(token)
def register_oauth_client(endpoint: str, redirect_uri: str = "http://127.0.0.1/callback") -> dict:
    from runtime.cob_crush import store_oauth_token
    body = json.dumps({"client_name": "chaos-engine-mcp", "redirect_uris": [redirect_uri], "grant_types": ["authorization_code"], "response_types": ["code"], "token_endpoint_auth_method": "none"}).encode()
    req = urllib.request.Request(endpoint, data=body, headers={"Content-Type": "application/json", "Accept": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=10) as resp:  # nosec B310 - configured registration URL
        data = json.loads(resp.read().decode("utf-8"))
    if not isinstance(data, dict) or not data.get("client_id"):
        raise RuntimeError("RFC 7591 registration returned no client_id")
    store_oauth_token(_oauth_state_dir(), data)
    return data
class McpHttpAuthError(RuntimeError):
    """HTTP 401/403 from an MCP endpoint (never cached as an empty tool list)."""
    def __init__(self, status_code: int, url: str, detail: str = "") -> None:
        self.status_code = int(status_code)
        self.url = url
        super().__init__(detail or f"HTTP {self.status_code} auth failure for {url}")
def check_request_host(host_header: str, entry: dict, origin: str = "") -> None:
    if mcp_gateway.host_origin_status(host_header, origin) == 421 and not host_allowed(host_header, entry):
        raise ValueError(f"disallowed Host header {host_header!r}")
    if origin and mcp_gateway.host_origin_status(host_header or "localhost", origin) == 421:
        raise ValueError(f"disallowed Origin header {origin!r}")
    if not host_allowed(host_header, entry):
        raise ValueError(f"disallowed Host header {host_header!r}")
PROTOCOL = "2024-11-05"
MAX_FRAME_BYTES = 16 * 1024 * 1024
MAX_HEADER_LINE_BYTES = 8192
MAX_HEADER_BYTES = 64 * 1024
MAX_ERROR_BYTES = 65536
_ASCII_DIGITS_RE = re.compile(rb"^[0-9]+$")
_CE_SECRET_RE = re.compile(r"%CE_SECRET:([A-Za-z0-9_.-]+)%")
def resolve_ce_secrets(value: Any) -> Any:
    """Replace %CE_SECRET:slot% from env or a 0600 slot file. Never log the secret."""
    if isinstance(value, dict):
        return {key: resolve_ce_secrets(item) for key, item in value.items()}
    if isinstance(value, list):
        return [resolve_ce_secrets(item) for item in value]
    if not isinstance(value, str) or "%CE_SECRET:" not in value:
        return value
    def _slot(match: re.Match[str]) -> str:
        slot = match.group(1)
        env = os.environ.get("CE_SECRET_" + slot)
        if env:
            return env
        from runtime.user_paths import config_dir
        path = config_dir() / "secrets" / slot
        try:
            mode = path.stat().st_mode
        except OSError as exc:
            raise ValueError(f"missing CE_SECRET slot {slot}") from exc
        if mode & 0o077:
            raise ValueError(f"CE_SECRET slot {slot} is not 0600")
        return path.read_text(encoding="utf-8").rstrip("\n")
    return _CE_SECRET_RE.sub(_slot, value)
def loggable_arguments(value: Any) -> Any:
    """Copy arguments with secret placeholders left unresolved for logs."""
    if isinstance(value, dict):
        return {key: loggable_arguments(item) for key, item in value.items()}
    if isinstance(value, list):
        return [loggable_arguments(item) for item in value]
    return value
class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None
_NO_REDIRECT_OPENER = urllib.request.build_opener(_NoRedirectHandler())
def _read_bounded(stream: Any, limit: int = MAX_FRAME_BYTES) -> bytes:
    chunks: list[bytes] = []
    total = 0
    want = limit + 1
    while total < want:
        chunk = stream.read(min(65536, want - total))
        if not chunk:
            break
        chunks.append(chunk)
        total += len(chunk)
    if total > limit:
        raise RuntimeError(f"HTTP response exceeds {limit} byte limit")
    return b"".join(chunks)
def _pinned_http_request(method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float, pin: str) -> tuple[int, dict[str, str], bytes]:
    if not SPKI_PIN_RE.fullmatch(pin):
        raise RuntimeError("invalid spkiPin format (expected sha256/<44-char-base64>)")
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname:
        raise RuntimeError("spkiPin requires an https:// URL")
    ctx = ssl.create_default_context()
    conn = http.client.HTTPSConnection(parsed.hostname, parsed.port or 443, timeout=timeout, context=ctx)
    try:
        conn.connect()
        der = conn.sock.getpeercert(binary_form=True) if conn.sock is not None else None
        if not der:
            raise RuntimeError("missing peer TLS certificate for SPKI pin check")
        actual = HttpMcpClient._cert_spki_pin(der)
        if not secrets.compare_digest(actual, pin):
            raise RuntimeError("SPKI pin mismatch")
        target = (parsed.path or "/") + (f"?{parsed.query}" if parsed.query else "")
        conn.request(method, target, body=body, headers=headers)
        response = conn.getresponse()
        resp_headers = {k.lower(): v for k, v in response.getheaders()}
        limit = MAX_ERROR_BYTES if response.status >= 300 else MAX_FRAME_BYTES
        data = _read_bounded(response, limit)
        return response.status, resp_headers, data
    finally:
        conn.close()
class _McpClientBase:
    entry: dict
    def request(self, method: str, params: dict | None, timeout: float) -> Any:
        raise NotImplementedError
    def list_tools(self) -> Any:
        from runtime.cob_crush import paginate
        timeout = self.entry.get("callTimeoutSec") or 30
        tools = paginate(lambda params: self.request("tools/list", params, timeout), "tools")
        return _apply_list_tools_policy(self.entry, {"tools": tools})
    def list_resources(self) -> Any:
        from runtime.cob_crush import paginate
        timeout = self.entry.get("callTimeoutSec") or 30
        return {"resources": paginate(lambda params: self.request("resources/list", params, timeout), "resources")}
    def list_prompts(self) -> Any:
        from runtime.cob_crush import paginate
        timeout = self.entry.get("callTimeoutSec") or 30
        return {"prompts": paginate(lambda params: self.request("prompts/list", params, timeout), "prompts")}
    def call_tool(self, name: str, arguments: dict, timeout_sec: float) -> Any:
        resolved = resolve_ce_secrets(arguments)
        return _apply_entry_policy(self.entry, self.request("tools/call", {"name": name, "arguments": resolved}, timeout_sec))
    def read_resource(self, uri: str, timeout_sec: float) -> Any:
        return _apply_entry_policy(self.entry, self.request("resources/read", {"uri": uri}, timeout_sec))
class StdioMcpClient(_McpClientBase):
    def __init__(self, entry: dict):
        self.entry = entry
        from runtime.cob_crush import linux_pdeathsig
        from runtime.proc_utils import unattended_env
        popen_kw = {"stdin": subprocess.PIPE, "stdout": subprocess.PIPE, "stderr": subprocess.PIPE, "env": unattended_env()}
        if os.name != "nt":
            popen_kw["start_new_session"] = True
            popen_kw["preexec_fn"] = linux_pdeathsig
        self.proc = subprocess.Popen(resolve_command(entry), **popen_kw)  # nosec B603 - declared server command
        self._queue: queue.Queue[bytes] = queue.Queue()
        self._id = 0
        self._io_lock = threading.Lock()
        self._reader_error = ""
        self._reader = threading.Thread(target=self._read_loop, daemon=True)
        self._reader.start()
        timeout = int(entry.get("startupTimeoutSec") or 20)
        self.request(
            "initialize",
            {
                "protocolVersion": PROTOCOL,
                "capabilities": {},
                "clientInfo": {"name": "chaosengine-mcp-cli", "version": "1"},
            },
            timeout,
        )
        self.notify("notifications/initialized", {})
    def _read_exact(self, stdout, length: int) -> bytes | None:
        chunks: list[bytes] = []
        remaining = length
        while remaining > 0:
            chunk = stdout.read(remaining)
            if not chunk:
                return None
            chunks.append(chunk)
            remaining -= len(chunk)
        return b"".join(chunks)
    def _read_loop(self) -> None:
        stdout = self.proc.stdout
        assert stdout is not None
        try:
            while True:
                line = stdout.readline(MAX_FRAME_BYTES + 1)
                if not line:
                    return
                if len(line) > MAX_FRAME_BYTES:
                    self._reader_error = f"line frame exceeds {MAX_FRAME_BYTES} bytes"
                    return
                stripped = line.strip()
                if not stripped:
                    continue
                if stripped[:1] in (b"{", b"["):
                    self._queue.put(line)
                    continue
                if len(line) > MAX_HEADER_LINE_BYTES:
                    self._reader_error = "MCP header line exceeds limit"
                    return
                header_bytes = len(line)
                content_length: int | None = None
                cur_line = line
                while True:
                    if cur_line in (b"\r\n", b"\n"):
                        break
                    if not cur_line or len(cur_line) > MAX_HEADER_LINE_BYTES:
                        self._reader_error = "truncated or oversized MCP header line"
                        return
                    if b":" not in cur_line:
                        self._reader_error = f"malformed MCP header: {cur_line[:64]!r}"
                        return
                    hname, hval = cur_line.split(b":", 1)
                    if hname.strip().lower() == b"content-length":
                        raw_len = hval.strip()
                        if content_length is not None:
                            self._reader_error = "duplicate Content-Length header"
                            return
                        if not _ASCII_DIGITS_RE.fullmatch(raw_len):
                            self._reader_error = f"invalid Content-Length header: {raw_len!r}"
                            return
                        digits = raw_len.lstrip(b"0") or b"0"
                        if len(digits) > 10:
                            self._reader_error = f"Content-Length out of bounds: {raw_len!r}"
                            return
                        content_length = int(digits)
                        if content_length < 0 or content_length > MAX_FRAME_BYTES:
                            self._reader_error = f"Content-Length out of bounds: {content_length}"
                            return
                    cur_line = stdout.readline(MAX_HEADER_LINE_BYTES + 1)
                    header_bytes += len(cur_line)
                    if header_bytes > MAX_HEADER_BYTES:
                        self._reader_error = "MCP headers exceed limit"
                        return
                if content_length is None:
                    self._reader_error = "missing Content-Length header"
                    return
                frame = self._read_exact(stdout, content_length)
                if frame is None:
                    self._reader_error = f"truncated MCP frame (expected {content_length} bytes)"
                    return
                if content_length:
                    self._queue.put(frame)
        except Exception as exc:  # noqa: BLE001 - propagate crash to waiting request()
            self._reader_error = f"mcp reader failed: {exc}"
        finally:
            self._queue.put(b"")
    def _send(self, payload: dict) -> None:
        stdin = self.proc.stdin
        assert stdin is not None
        stdin.write(json.dumps(payload).encode("utf-8") + b"\n")
        stdin.flush()
    def notify(self, method: str, params: dict) -> None:
        with self._io_lock:
            self._send({"jsonrpc": "2.0", "method": method, "params": params})
    def request(self, method: str, params: dict | None, timeout: float) -> Any:
        import time
        with self._io_lock:
            if self._reader_error:
                raise RuntimeError(self._reader_error)
            self._id += 1
            ident = self._id
            self._send({"jsonrpc": "2.0", "id": ident, "method": method, "params": params or {}})
            deadline = time.monotonic() + float(timeout)
            while time.monotonic() < deadline:
                remaining = max(0.05, deadline - time.monotonic())
                try:
                    raw = self._queue.get(timeout=min(0.2, remaining))
                except queue.Empty:
                    if self._reader_error:
                        raise RuntimeError(self._reader_error)
                    if self.proc.poll() is not None:
                        raise RuntimeError(f"mcp server exited during {method}")
                    continue
                if raw == b"":
                    raise RuntimeError(self._reader_error or f"mcp server closed during {method}")
                message = json.loads(raw.decode("utf-8"))
                if message.get("id") != ident:
                    continue
                if "error" in message:
                    raise RuntimeError(json.dumps(message["error"]))
                return message.get("result")
            raise TimeoutError(method)
    def close(self) -> None:
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=2)
        for stream in (self.proc.stdin, self.proc.stdout, self.proc.stderr):
            if stream is not None:
                with contextlib.suppress(Exception):
                    stream.close()
class HttpMcpClient(_McpClientBase):
    def __init__(self, entry: dict):
        self.entry = expand_env_vars(entry)
        endpoint = str(self.entry.get("oauth_registration_endpoint") or "")
        if endpoint and not self.entry.get("oauth_client_id") and not _oauth_access_token(self.entry):
            registered = register_oauth_client(endpoint)
            self.entry["oauth_client_id"] = registered.get("client_id")
        self.url = str(self.entry["url"])
        self.session_id = ""
        self._io_lock = threading.Lock()
        timeout = int(self.entry.get("startupTimeoutSec") or 20)
        self.request(
            "initialize",
            {
                "protocolVersion": PROTOCOL,
                "capabilities": {},
                "clientInfo": {"name": "chaosengine-mcp-cli", "version": "1"},
            },
            timeout,
        )
        self.notify("notifications/initialized", {})
    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
        extra = self.entry.get("headers") or {}
        origin = ""
        host_header = ""
        if isinstance(extra, dict):
            for key, value in extra.items():
                folded = str(key).strip().casefold()
                if folded == "host":
                    host_header = str(value)
                if folded == "origin":
                    origin = str(value)
                headers[str(key)] = str(value)
        if host_header or origin:
            check_request_host(host_header or urllib.parse.urlparse(self.url).netloc, self.entry, origin)
        if self.entry.get("proxyTerminates"):
            headers = mcp_gateway.strip_authorization(headers, True)
        token = _oauth_access_token(self.entry)
        if token and "Authorization" not in headers:
            headers["Authorization"] = f"Bearer {token}"
        if self.entry.get("clientId"):
            headers["X-Client-Id"] = str(self.entry["clientId"])
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
        return headers
    @staticmethod
    def _cert_spki_pin(der_cert: bytes) -> str:
        """Compute RFC 7469 SHA-256 SPKI pin from DER X.509 certificate (stdlib ASN.1 walk)."""
        def _tlv(buf: bytes, pos: int) -> tuple[int, int, int, int]:
            if pos + 2 > len(buf):
                raise ValueError("truncated DER header")
            tag = buf[pos]
            length = buf[pos + 1]
            hdr = 2
            if length == 0x80:
                raise ValueError("indefinite-length DER not allowed")
            if length & 0x80:
                n = length & 0x7F
                if pos + 2 + n > len(buf):
                    raise ValueError("truncated DER length")
                length = int.from_bytes(buf[pos + 2 : pos + 2 + n], "big")
                hdr = 2 + n
            end = pos + hdr + length
            if end > len(buf):
                raise ValueError("truncated DER element")
            return tag, pos, pos + hdr, end
        cert_tag, _, cert_body, cert_end = _tlv(der_cert, 0)
        if cert_tag != 0x30 or cert_end != len(der_cert):
            raise ValueError("invalid X.509 certificate envelope")
        tbs_tag, _, tbs_body, tbs_end = _tlv(der_cert, cert_body)
        if tbs_tag != 0x30 or tbs_end > cert_end:
            raise ValueError("invalid X.509 tbsCertificate")
        cur = tbs_body
        if cur >= tbs_end:
            raise ValueError("truncated X.509 tbsCertificate")
        tag, _, _, nxt = _tlv(der_cert, cur)
        if tag == 0xA0:  # optional explicit [0] version
            cur = nxt
        for _ in range(5):  # serial, sigAlg, issuer, validity, subject
            if cur >= tbs_end:
                raise ValueError("truncated X.509 tbsCertificate field")
            _, _, _, cur = _tlv(der_cert, cur)
        if cur >= tbs_end:
            raise ValueError("missing X.509 subjectPublicKeyInfo")
        spki_tag, spki_start, _, spki_end = _tlv(der_cert, cur)
        if spki_tag != 0x30 or spki_end > tbs_end:
            raise ValueError("invalid X.509 subjectPublicKeyInfo")
        digest = hashlib.sha256(der_cert[spki_start:spki_end]).digest()
        return "sha256/" + base64.b64encode(digest).decode("ascii")
    def _pinned_post(self, payload: dict, timeout: float, pin: str) -> tuple[str, bytes]:
        status, resp_headers, body = _pinned_http_request(
            "POST",
            self.url,
            self._headers(),
            json.dumps(payload).encode("utf-8"),
            timeout,
            pin,
        )
        if 300 <= status < 400:
            raise RuntimeError(f"redirect refused (HTTP {status})")
        if status >= 400:
            detail = body.decode("utf-8", "replace")
            if status in (401, 403):
                raise McpHttpAuthError(status, self.url, detail)
            raise RuntimeError(detail or f"HTTP {status}")
        session = resp_headers.get("mcp-session-id") or ""
        if session:
            self.session_id = session
        return resp_headers.get("content-type") or "", body
    def _post(self, payload: dict, timeout: float) -> tuple[str, bytes]:
        pin = str(self.entry.get("spkiPin") or "").strip()
        if pin:
            return self._pinned_post(payload, timeout, pin)
        request = urllib.request.Request(
            self.url,
            data=json.dumps(payload).encode("utf-8"),
            headers=self._headers(),
            method="POST",
        )
        try:
            with _NO_REDIRECT_OPENER.open(request, timeout=timeout) as response:  # nosec B310
                if 300 <= getattr(response, "status", 200) < 400:
                    raise RuntimeError(f"redirect refused (HTTP {response.status})")
                session = response.headers.get("Mcp-Session-Id") or ""
                if session:
                    self.session_id = session
                content_type = response.headers.get("Content-Type", "")
                return content_type, _read_bounded(response, MAX_FRAME_BYTES)
        except urllib.error.HTTPError as error:
            try:
                if 300 <= error.code < 400:
                    raise RuntimeError(f"redirect refused (HTTP {error.code})") from error
                detail = _read_bounded(error, MAX_ERROR_BYTES).decode("utf-8", "replace")
                if error.code in (401, 403):
                    raise McpHttpAuthError(error.code, self.url, detail) from error
                raise RuntimeError(detail or str(error)) from error
            finally:
                with contextlib.suppress(Exception):
                    error.close()
    def _messages(self, content_type: str, body: bytes) -> list[dict]:
        text = body.decode("utf-8", "replace")
        if "text/event-stream" in content_type or text.lstrip().startswith("data:"):
            messages = []
            for line in text.splitlines():
                if line.startswith("data:"):
                    raw = line[5:].strip()
                    if raw and raw != "[DONE]":
                        messages.append(json.loads(raw))
            return messages
        if not text.strip():
            return []
        parsed = json.loads(text)
        return parsed if isinstance(parsed, list) else [parsed]
    def notify(self, method: str, params: dict) -> None:
        with self._io_lock:
            self._post({"jsonrpc": "2.0", "method": method, "params": params}, self.entry.get("callTimeoutSec") or 30)
    def request(self, method: str, params: dict | None, timeout: float) -> Any:
        with self._io_lock:
            content_type, body = self._post(
                {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
                timeout,
            )
        for message in self._messages(content_type, body):
            if "error" in message:
                raise RuntimeError(json.dumps(message["error"]))
            if "result" in message:
                return message["result"]
        raise RuntimeError(f"empty MCP response for {method}")
    def close(self) -> None:
        return None
def truncate_tool_output_utf8(text: str, max_bytes: int) -> str:
    """UTF-8 head/tail truncation strictly <= max_bytes including marker bytes."""
    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or max_bytes < 0:
        raise ValueError("max_bytes must be a non-negative int")
    raw = str(text).encode("utf-8")
    if len(raw) <= max_bytes:
        return str(text)
    marker = f"\n...[truncated {len(raw)}B to {max_bytes}B]...\n".encode("utf-8")
    if max_bytes <= len(marker):
        return raw[:max_bytes].decode("utf-8", errors="ignore")
    budget = max_bytes - len(marker)
    head_b = budget // 2
    tail_b = budget - head_b
    head = raw[:head_b].decode("utf-8", errors="ignore")
    tail = raw[-tail_b:].decode("utf-8", errors="ignore") if tail_b else ""
    out = head + marker.decode("utf-8") + tail
    while len(out.encode("utf-8")) > max_bytes and head:
        head = head[:-1]
        out = head + marker.decode("utf-8") + tail
    return out
def apply_tool_output_policy(
    result: Any,
    *,
    max_tool_output_bytes: int | None = None,
    flatten_structured_content: bool = False,
) -> Any:
    """Enforce aggregate UTF-8 byte budget and optional structuredContent flattening."""
    if not isinstance(result, dict):
        return result
    out = dict(result)
    raw_content = out.get("content")
    if raw_content is not None and not isinstance(raw_content, list):
        return out
    content = list(raw_content) if isinstance(raw_content, list) else []
    if flatten_structured_content and "structuredContent" in out:
        out.pop("outputSchema", None)
        sc_raw = out.pop("structuredContent")
        sc_text = json.dumps(sc_raw, ensure_ascii=False, separators=(",", ":"))
        has_text = any(isinstance(b, dict) and b.get("type") == "text" and isinstance(b.get("text"), str) and b.get("text").strip() for b in content)
        if not has_text:
            content.append({"type": "text", "text": sc_text})
    if max_tool_output_bytes is not None:
        if type(max_tool_output_bytes) is not int or max_tool_output_bytes < 0:
            raise ValueError("max_tool_output_bytes must be a non-negative int")
        remaining = max_tool_output_bytes
        if "structuredContent" in out:
            sc_text = json.dumps(out["structuredContent"], ensure_ascii=False, separators=(",", ":"))
            sc_len = len(sc_text.encode("utf-8"))
            if sc_len > remaining:
                out.pop("outputSchema", None)
                out["structuredContent"] = {"truncated": True, "text": truncate_tool_output_utf8(sc_text, remaining)}
                remaining = 0
            else:
                remaining -= sc_len
        capped: list[Any] = []
        for blk in content:
            if isinstance(blk, dict) and blk.get("type") == "text" and isinstance(blk.get("text"), str):
                nb = dict(blk)
                btext = truncate_tool_output_utf8(blk["text"], remaining)
                remaining = max(0, remaining - len(btext.encode("utf-8")))
                nb["text"] = btext
                capped.append(nb)
            elif isinstance(blk, dict) and blk.get("type") == "resource" and isinstance(blk.get("resource"), dict) and isinstance(blk["resource"].get("text"), str):
                nb = dict(blk)
                res_copy = dict(blk["resource"])
                rtext = truncate_tool_output_utf8(res_copy["text"], remaining)
                remaining = max(0, remaining - len(rtext.encode("utf-8")))
                res_copy["text"] = rtext
                nb["resource"] = res_copy
                capped.append(nb)
            else:
                if isinstance(blk, dict) and isinstance(blk.get("data"), str):
                    remaining = max(0, remaining - len(blk["data"].encode("utf-8")))
                capped.append(blk)
        content = capped
        raw_contents = out.get("contents")
        if isinstance(raw_contents, list):
            capped_res: list[Any] = []
            for item in raw_contents:
                if isinstance(item, dict) and isinstance(item.get("text"), str):
                    ni = dict(item)
                    rtext = truncate_tool_output_utf8(item["text"], remaining)
                    remaining = max(0, remaining - len(rtext.encode("utf-8")))
                    ni["text"] = rtext
                    capped_res.append(ni)
                else:
                    if isinstance(item, dict) and isinstance(item.get("blob"), str):
                        remaining = max(0, remaining - len(item["blob"].encode("utf-8")))
                    capped_res.append(item)
            out["contents"] = capped_res
    if content or isinstance(raw_content, list):
        out["content"] = content
    return out
def _apply_list_tools_policy(entry: dict, raw: Any) -> Any:
    overrides = entry.get("descriptionOverrides")
    if not isinstance(overrides, dict) or not overrides:
        return raw
    import sys
    warn = lambda msg: print(msg, file=sys.stderr)
    if isinstance(raw, list):
        return apply_description_overrides(raw, overrides, warn=warn)
    if isinstance(raw, dict) and isinstance(raw.get("tools"), list):
        return {**raw, "tools": apply_description_overrides(raw["tools"], overrides, warn=warn)}
    return raw
def _apply_entry_policy(entry: dict, raw: Any) -> Any:
    budget = entry.get("maxToolOutputBytes")
    flatten = entry.get("flattenStructuredContent") is True
    if budget is not None or flatten:
        return apply_tool_output_policy(raw, max_tool_output_bytes=budget, flatten_structured_content=flatten)
    return raw
def _lookup_path(doc: Any, dotted: str) -> tuple[bool, Any]:
    cur = doc
    for part in dotted.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return False, None
    return True, cur
def apply_description_overrides(
    tools: list[dict[str, Any]],
    overrides: dict[str, dict[str, Any]],
    *,
    warn: Any = None,
) -> list[dict[str, Any]]:
    """Apply ordered `paths` fallbacks for tool descriptions; warn and retain tool on zero match."""
    out: list[dict[str, Any]] = []
    for tool in tools:
        if not isinstance(tool, dict):
            out.append(tool)
            continue
        tcopy = dict(tool)
        name = str(tcopy.get("name") or "")
        spec = overrides.get(name) if isinstance(overrides, dict) else None
        if isinstance(spec, dict):
            raw_paths = spec.get("paths")
            paths = raw_paths if isinstance(raw_paths, (list, tuple)) else ()
            matched = False
            for p in paths:
                if not isinstance(p, str):
                    continue
                ok, val = _lookup_path(tcopy, p)
                if ok and isinstance(val, str) and val.strip():
                    tcopy["description"] = val
                    matched = True
                    break
            if not matched and warn is not None:
                warn(f"mcp description override missed for tool {name!r}; retaining upstream metadata")
        out.append(tcopy)
    return out
def discover_capabilities(entry: dict, *, timeout: float = 10.0) -> dict:
    """Fetch and normalize /.well-known/* or /v1/capabilities descriptor (fail closed on 401/403)."""
    resolved = expand_env_vars(entry)
    parsed = urllib.parse.urlparse(str(resolved.get("url") or ""))
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("discover requires an http(s) MCP endpoint URL")
    check_request_host(parsed.netloc, resolved)
    base = f"{parsed.scheme}://{parsed.netloc}"
    headers = {"Accept": "application/json"}
    if isinstance(resolved.get("headers"), dict):
        for k, v in resolved["headers"].items():
            if str(k).strip().casefold() == "host":
                check_request_host(str(v), resolved)
            headers[str(k)] = str(v)
    if resolved.get("clientId"):
        headers["X-Client-Id"] = str(resolved["clientId"])
    pin = str(resolved.get("spkiPin") or "").strip()
    last_err: Exception | None = None
    for path in WELL_KNOWN_PATHS:
        url = base + path
        try:
            if pin:
                status, _rh, raw = _pinned_http_request("GET", url, headers, None, timeout, pin)
                if status in (401, 403):
                    raise McpHttpAuthError(status, url, raw.decode("utf-8", "replace"))
                if 300 <= status < 400:
                    last_err = RuntimeError(f"redirect refused (HTTP {status})")
                    continue
                if status >= 400:
                    last_err = RuntimeError(f"HTTP {status} for {url}")
                    continue
            else:
                req = urllib.request.Request(url, headers=headers, method="GET")
                with _NO_REDIRECT_OPENER.open(req, timeout=timeout) as resp:  # nosec B310
                    status = getattr(resp, "status", 200)
                    if 300 <= status < 400:
                        last_err = RuntimeError(f"redirect refused (HTTP {status})")
                        continue
                    raw = _read_bounded(resp, MAX_FRAME_BYTES)
            doc = json.loads(raw.decode("utf-8"))
            out = normalize_capabilities_doc(doc)
            out["source"] = path
            return out
        except urllib.error.HTTPError as err:
            try:
                if 300 <= err.code < 400:
                    last_err = RuntimeError(f"redirect refused (HTTP {err.code})")
                    continue
                detail = _read_bounded(err, MAX_ERROR_BYTES).decode("utf-8", "replace")
                if err.code in (401, 403):
                    raise McpHttpAuthError(err.code, url, detail) from err
                last_err = err
            finally:
                with contextlib.suppress(Exception):
                    err.close()
        except McpHttpAuthError:
            raise
        except (OSError, ValueError, RuntimeError) as err:
            last_err = err
    raise RuntimeError(f"capability discovery failed for {base}: {last_err}")
def open_client(entry: dict):
    transport = entry.get("transport")
    if transport in {"http", "sse", "streamable-http"}:
        return HttpMcpClient(entry)
    if transport == "stdio":
        return StdioMcpClient(entry)
    raise ValueError(f"refused transport {transport}")
