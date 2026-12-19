"""Stdio and streamable-HTTP MCP client. Stdlib only. One call, then close."""

from __future__ import annotations

import json
import queue
import subprocess
import threading
import urllib.error
import urllib.request
from typing import Any

from runtime.mcp_cli_config import expand_env_vars, resolve_command

PROTOCOL = "2024-11-05"


class _McpClientBase:
    entry: dict

    def request(self, method: str, params: dict | None, timeout: float) -> Any:
        raise NotImplementedError

    def list_tools(self) -> Any:
        return _apply_list_tools_policy(self.entry, self.request("tools/list", {}, self.entry.get("callTimeoutSec") or 30))

    def list_resources(self) -> Any:
        return self.request("resources/list", {}, self.entry.get("callTimeoutSec") or 30)

    def call_tool(self, name: str, arguments: dict, timeout_sec: float) -> Any:
        return _apply_entry_policy(self.entry, self.request("tools/call", {"name": name, "arguments": arguments}, timeout_sec))

    def read_resource(self, uri: str, timeout_sec: float) -> Any:
        return _apply_entry_policy(self.entry, self.request("resources/read", {"uri": uri}, timeout_sec))


class StdioMcpClient(_McpClientBase):
    def __init__(self, entry: dict):
        self.entry = entry
        self.proc = subprocess.Popen(  # nosec B603 - declared server command
            resolve_command(entry),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self._queue: queue.Queue[bytes] = queue.Queue()
        self._id = 0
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

    def _read_loop(self) -> None:
        stdout = self.proc.stdout
        assert stdout is not None
        while True:
            line = stdout.readline()
            if not line:
                self._queue.put(b"")
                return
            if line.lower().startswith(b"content-length:"):
                length = int(line.split(b":", 1)[1].strip() or b"0")
                while True:
                    header = stdout.readline()
                    if header in (b"\r\n", b"\n", b""):
                        break
                self._queue.put(stdout.read(length))
                continue
            if line.strip():
                self._queue.put(line)

    def _send(self, payload: dict) -> None:
        stdin = self.proc.stdin
        assert stdin is not None
        stdin.write(json.dumps(payload).encode("utf-8") + b"\n")
        stdin.flush()

    def notify(self, method: str, params: dict) -> None:
        self._send({"jsonrpc": "2.0", "method": method, "params": params})

    def request(self, method: str, params: dict | None, timeout: float) -> Any:
        self._id += 1
        ident = self._id
        self._send({"jsonrpc": "2.0", "id": ident, "method": method, "params": params or {}})
        import time

        deadline = time.monotonic() + float(timeout)
        while time.monotonic() < deadline:
            remaining = max(0.05, deadline - time.monotonic())
            try:
                raw = self._queue.get(timeout=min(0.2, remaining))
            except queue.Empty:
                if self.proc.poll() is not None:
                    raise RuntimeError(f"mcp server exited during {method}")
                continue
            if raw == b"":
                raise RuntimeError(f"mcp server closed during {method}")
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


class HttpMcpClient(_McpClientBase):
    def __init__(self, entry: dict):
        self.entry = expand_env_vars(entry)
        self.url = str(self.entry["url"])
        self.session_id = ""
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
        if isinstance(extra, dict):
            headers.update({str(key): str(value) for key, value in extra.items()})
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
        return headers

    def _post(self, payload: dict, timeout: float) -> tuple[str, bytes]:
        request = urllib.request.Request(
            self.url,
            data=json.dumps(payload).encode("utf-8"),
            headers=self._headers(),
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:  # nosec B310
                session = response.headers.get("Mcp-Session-Id") or ""
                if session:
                    self.session_id = session
                content_type = response.headers.get("Content-Type", "")
                return content_type, response.read()
        except urllib.error.HTTPError as error:
            detail = error.read().decode("utf-8", "replace")
            raise RuntimeError(detail or str(error)) from error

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
        self._post({"jsonrpc": "2.0", "method": method, "params": params}, self.entry.get("callTimeoutSec") or 30)

    def request(self, method: str, params: dict | None, timeout: float) -> Any:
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


def open_client(entry: dict):
    transport = entry.get("transport")
    if transport == "http":
        return HttpMcpClient(entry)
    if transport == "stdio":
        return StdioMcpClient(entry)
    raise ValueError(f"refused transport {transport}")
