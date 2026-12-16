#!/usr/bin/env python3
"""Infer a scrubbed OpenAPI 3.1 draft from a HAR 1.2 recording (stdlib only).

Refuses HAR inputs containing cookie or authorization header values unless
``strip_secrets=True`` (``--strip-secrets``). Never retains body values, query
values, auth headers, cookies, or URL userinfo. Deterministic JSON output.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
import urllib.parse
from pathlib import Path
from typing import Any

_SENSITIVE_HEADERS = frozenset({
    "authorization",
    "proxy-authorization",
    "cookie",
    "set-cookie",
    "x-api-key",
    "x-auth-token",
    "x-access-token",
    "x-session-token",
})
_COOKIE_AUTH_HEADERS = frozenset({"cookie", "set-cookie", "authorization", "proxy-authorization"})
_SENSITIVE_QUERY_NAMES = frozenset({
    "token",
    "access_token",
    "id_token",
    "refresh_token",
    "api_key",
    "apikey",
    "key",
    "secret",
    "password",
    "passwd",
    "auth",
    "sig",
    "signature",
    "session",
    "session_id",
    "code",
})
_UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
_HEX_ID_RE = re.compile(r"^[0-9a-fA-F]{16,}$")
_JWT_RE = re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}")
_TOKEN_PREFIX_RE = re.compile(r"^(?:Bearer|Basic)\s+\S+|^(?:sk|pk)_(?:live|test)_[A-Za-z0-9]+|^gh[pousr]_[A-Za-z0-9]+|^github_pat_|^AKIA[0-9A-Z]{16}|^AIza[0-9A-Za-z_-]{10,}|^xox[baprs]-")


def _shannon_entropy(text: str) -> float:
    if not text:
        return 0.0
    counts: dict[str, int] = {}
    for ch in text:
        counts[ch] = counts.get(ch, 0) + 1
    length = len(text)
    return -sum((cnt / length) * math.log2(cnt / length) for cnt in counts.values())


def _secret_variants(secret: str) -> set[str]:
    if not secret:
        return set()
    variants = {secret, urllib.parse.quote(secret, safe=""), urllib.parse.unquote(secret)}
    escaped = json.dumps(secret)[1:-1]
    if escaped:
        variants.add(escaped)
    return {v for v in variants if len(v) >= 4}


def _looks_like_secret_key(key: str, known_secrets: set[str]) -> bool:
    if not key:
        return False
    for sec in known_secrets:
        if sec in key or key in sec and len(key) >= 6:
            return True
    if _JWT_RE.search(key) or _TOKEN_PREFIX_RE.search(key):
        return True
    if "=" in key or ":" in key:
        return True
    if (
        len(key) >= 20
        and " " not in key
        and any(c.isdigit() for c in key)
        and any(c.isupper() for c in key)
        and any(c.islower() for c in key)
        and _shannon_entropy(key) >= 3.5
    ):
        return True
    return False


def _normalize_path(raw_path: str) -> str:
    if not raw_path or raw_path == "/":
        return "/"
    parts: list[str] = []
    for seg in raw_path.split("/"):
        if not seg:
            continue
        if seg.isdigit() or _UUID_RE.fullmatch(seg) or _HEX_ID_RE.fullmatch(seg):
            parts.append("{id}")
        else:
            parts.append(seg)
    return "/" + "/".join(parts)


def _json_type(val: Any) -> str:
    if val is None:
        return "null"
    if isinstance(val, bool):
        return "boolean"
    if isinstance(val, int):
        return "integer"
    if isinstance(val, float):
        return "number"
    if isinstance(val, str):
        return "string"
    if isinstance(val, list):
        return "array"
    if isinstance(val, dict):
        return "object"
    return "string"


def _new_schema_node() -> dict[str, Any]:
    return {
        "types": set(),
        "samples": 0,
        "properties": {},
        "items": None,
    }


def _record_schema(node: dict[str, Any], value: Any, known_secrets: set[str]) -> None:
    node["samples"] += 1
    jtype = _json_type(value)
    node["types"].add(jtype)
    if jtype == "object":
        for key, subval in value.items():
            if not isinstance(key, str) or _looks_like_secret_key(key, known_secrets):
                continue
            prop_node = node["properties"].get(key)
            if prop_node is None:
                prop_node = _new_schema_node()
                node["properties"][key] = prop_node
            _record_schema(prop_node, subval, known_secrets)
    elif jtype == "array":
        if node["items"] is None:
            node["items"] = _new_schema_node()
        for item in value:
            _record_schema(node["items"], item, known_secrets)


def _render_schema(node: dict[str, Any], *, in_array: bool = False) -> dict[str, Any]:
    types = sorted(node["types"])
    schema: dict[str, Any] = {}
    if len(types) == 1:
        schema["type"] = types[0]
    elif types:
        schema["type"] = types
    if "object" in node["types"] and node["properties"]:
        props: dict[str, Any] = {}
        required: list[str] = []
        parent_samples = node["samples"]
        for key in sorted(node["properties"]):
            child = node["properties"][key]
            rendered = _render_schema(child, in_array=in_array)
            rendered["x-observed-samples"] = child["samples"]
            props[key] = rendered
            if not in_array and child["samples"] == parent_samples:
                required.append(key)
        schema["properties"] = props
        if required and not in_array:
            schema["required"] = required
    if "array" in node["types"] and node["items"] is not None:
        schema["items"] = _render_schema(node["items"], in_array=True)
    return schema


def _collect_and_check_secrets(entries: list[dict[str, Any]], *, strip_secrets: bool) -> set[str]:
    known: set[str] = set()
    for idx, entry in enumerate(entries):
        if not isinstance(entry, dict):
            raise ValueError(f"HAR entry {idx} must be an object")
        req = entry.get("request") or {}
        resp = entry.get("response") or {}
        for side_name, side in (("request", req), ("response", resp)):
            if not isinstance(side, dict):
                continue
            for cookie in side.get("cookies") or ():
                if isinstance(cookie, dict):
                    val = str(cookie.get("value") or "")
                    if val:
                        if not strip_secrets:
                            raise ValueError(
                                f"HAR entry {idx} {side_name} contains unscrubbed cookie value"
                            )
                        known.update(_secret_variants(val))
            for hdr in side.get("headers") or ():
                if not isinstance(hdr, dict):
                    continue
                name = str(hdr.get("name") or "").strip().casefold()
                val = str(hdr.get("value") or "")
                if not val:
                    continue
                if name in _COOKIE_AUTH_HEADERS and not strip_secrets:
                    raise ValueError(
                        f"HAR entry {idx} {side_name} contains unscrubbed {name} header value"
                    )
                if name in _SENSITIVE_HEADERS:
                    known.update(_secret_variants(val))
        raw_url = str(req.get("url") or "")
        parsed = urllib.parse.urlsplit(raw_url)
        if parsed.username:
            known.update(_secret_variants(parsed.username))
        if parsed.password:
            known.update(_secret_variants(parsed.password))
        for qname, qval in urllib.parse.parse_qsl(parsed.query, keep_blank_values=True):
            if qval and (qname.casefold() in _SENSITIVE_QUERY_NAMES or len(qval) >= 8):
                known.update(_secret_variants(qval))
        for qitem in req.get("queryString") or ():
            if isinstance(qitem, dict):
                qname = str(qitem.get("name") or "")
                qval = str(qitem.get("value") or "")
                if qval and (qname.casefold() in _SENSITIVE_QUERY_NAMES or len(qval) >= 8):
                    known.update(_secret_variants(qval))
    return known


def _try_parse_json(text: str) -> tuple[bool, Any]:
    stripped = text.strip()
    if not stripped or stripped[0] not in "{[":
        return False, None
    try:
        return True, json.loads(stripped)
    except json.JSONDecodeError:
        return False, None


def har_to_openapi(
    har_doc: object,
    *,
    host: str | None = None,
    strip_secrets: bool = False,
) -> dict[str, Any]:
    """Convert a HAR 1.2 dictionary into a scrubbed OpenAPI 3.1.0 draft."""
    if not isinstance(har_doc, dict) or not isinstance(har_doc.get("log"), dict):
        raise ValueError("input must be a HAR 1.2 object with a 'log' object")
    entries = har_doc["log"].get("entries")
    if not isinstance(entries, list):
        raise ValueError("HAR log.entries must be a list")

    known_secrets = _collect_and_check_secrets(entries, strip_secrets=strip_secrets)

    servers: set[str] = set()
    operations: dict[tuple[str, str], dict[str, Any]] = {}
    total_samples = 0

    for entry in entries:
        req = entry.get("request") or {}
        resp = entry.get("response") or {}
        method = str(req.get("method") or "GET").strip().lower()
        raw_url = str(req.get("url") or "")
        parsed = urllib.parse.urlsplit(raw_url)
        hostname = parsed.hostname or ""
        if host and hostname != host:
            continue
        if parsed.scheme and hostname:
            port_part = f":{parsed.port}" if parsed.port else ""
            servers.add(f"{parsed.scheme}://{hostname}{port_part}")

        path_template = _normalize_path(parsed.path or "/")
        op_key = (path_template, method)
        op = operations.get(op_key)
        if op is None:
            op = {
                "samples": 0,
                "query_params": set(),
                "header_params": set(),
                "req_body": None,
                "responses": {},
            }
            operations[op_key] = op

        op["samples"] += 1
        total_samples += 1

        for qname, _qval in urllib.parse.parse_qsl(parsed.query, keep_blank_values=True):
            if qname and not _looks_like_secret_key(qname, known_secrets):
                op["query_params"].add(qname)
        for qitem in req.get("queryString") or ():
            if isinstance(qitem, dict):
                qname = str(qitem.get("name") or "")
                if qname and not _looks_like_secret_key(qname, known_secrets):
                    op["query_params"].add(qname)

        for hdr in req.get("headers") or ():
            if isinstance(hdr, dict):
                hname = str(hdr.get("name") or "").strip()
                if hname and hname.casefold() not in _SENSITIVE_HEADERS:
                    op["header_params"].add(hname.casefold())

        post_data = req.get("postData") or {}
        if isinstance(post_data, dict):
            body_text = post_data.get("text")
            if isinstance(body_text, str):
                ok, payload = _try_parse_json(body_text)
                if ok:
                    if op["req_body"] is None:
                        op["req_body"] = _new_schema_node()
                    _record_schema(op["req_body"], payload, known_secrets)

        status_code = str(resp.get("status") or 200)
        resp_bucket = op["responses"].get(status_code)
        if resp_bucket is None:
            resp_bucket = {"headers": set(), "body": None}
            op["responses"][status_code] = resp_bucket
        for hdr in resp.get("headers") or ():
            if isinstance(hdr, dict):
                hname = str(hdr.get("name") or "").strip()
                if hname and hname.casefold() not in _SENSITIVE_HEADERS:
                    resp_bucket["headers"].add(hname.casefold())
        content = resp.get("content") or {}
        if isinstance(content, dict) and isinstance(content.get("text"), str):
            ok, payload = _try_parse_json(content["text"])
            if ok:
                if resp_bucket["body"] is None:
                    resp_bucket["body"] = _new_schema_node()
                _record_schema(resp_bucket["body"], payload, known_secrets)

    paths: dict[str, Any] = {}
    for (path_template, method), op in sorted(operations.items()):
        path_item = paths.setdefault(path_template, {})
        params: list[dict[str, Any]] = []
        for qname in sorted(op["query_params"]):
            params.append({"name": qname, "in": "query", "required": False, "schema": {"type": "string"}})
        for hname in sorted(op["header_params"]):
            params.append({"name": hname, "in": "header", "required": False, "schema": {"type": "string"}})

        op_obj: dict[str, Any] = {
            "x-inferred": True,
            "x-observed-samples": op["samples"],
        }
        if params:
            op_obj["parameters"] = params
        if op["req_body"] is not None:
            op_obj["requestBody"] = {
                "required": True,
                "content": {
                    "application/json": {
                        "schema": _render_schema(op["req_body"], in_array=False)
                    }
                },
            }
        rendered_responses: dict[str, Any] = {}
        for status in sorted(op["responses"]):
            rb = op["responses"][status]
            resp_obj: dict[str, Any] = {"description": f"Observed HTTP {status}"}
            if rb["headers"]:
                resp_obj["headers"] = {
                    h: {"schema": {"type": "string"}} for h in sorted(rb["headers"])
                }
            if rb["body"] is not None:
                resp_obj["content"] = {
                    "application/json": {
                        "schema": _render_schema(rb["body"], in_array=False)
                    }
                }
            rendered_responses[status] = resp_obj
        op_obj["responses"] = rendered_responses or {"200": {"description": "Observed response"}}
        path_item[method] = op_obj

    host_label = host or (", ".join(sorted(servers)) if servers else "observed-target")
    return {
        "openapi": "3.1.0",
        "info": {
            "title": f"Inferred API ({host_label})",
            "version": "0.0.0-inferred",
            "description": f"inferred from {total_samples} samples, not an authoritative contract",
            "x-inferred": True,
            "x-observed-samples": total_samples,
        },
        "servers": [{"url": url} for url in sorted(servers)],
        "paths": paths,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Infer a scrubbed OpenAPI 3.1 draft from a HAR 1.2 file.")
    parser.add_argument("input", type=Path, help="Path to input HAR JSON file.")
    parser.add_argument("-o", "--output", type=Path, help="Optional output JSON path (defaults to stdout).")
    parser.add_argument("--host", help="Filter entries to a single hostname.")
    parser.add_argument(
        "--strip-secrets",
        action="store_true",
        help="Strip cookie/authorization headers instead of failing closed on unscrubbed captures.",
    )
    args = parser.parse_args(argv)
    if not args.input.is_file():
        print(f"har_to_openapi: file not found: {args.input}", file=sys.stderr)
        return 2
    try:
        har_doc = json.loads(args.input.read_text(encoding="utf-8"))
        spec = har_to_openapi(har_doc, host=args.host, strip_secrets=args.strip_secrets)
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
        print(f"har_to_openapi: {exc}", file=sys.stderr)
        return 1
    rendered = json.dumps(spec, sort_keys=True, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
    else:
        sys.stdout.write(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
