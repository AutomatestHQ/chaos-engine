#!/usr/bin/env python3
"""Passive final-stage E2E security posture verifier (stdlib only).

Inspects HAR 1.2 recordings, Playwright/Selenium BiDi JSON bundles, and
declarative role/authz status matrices without issuing network traffic or
emitting attack payloads. Gates verdicts through
``harness/skills/security-audit/verify.py``.
"""

from __future__ import annotations

import argparse
import errno
import importlib.util
import json
import math
import os
import re
import stat
import sys
import urllib.parse
from pathlib import Path
from typing import Any

TOOL_NAME = "verify_e2e_security_posture"
TOOL_VERSION = "1.0.0"

_AUTH_PATH_RE = re.compile(
    r"(?:^|/)(?:auth|login|signin|sign-in|logout|signout|token|oauth|session|refresh|password)(?:/|$|\?)",
    re.IGNORECASE,
)
_SENSITIVE_QUERY_NAMES = frozenset({
    "token",
    "access_token",
    "id_token",
    "refresh_token",
    "api_key",
    "apikey",
    "secret",
    "password",
    "passwd",
    "auth",
    "session",
    "session_id",
    "jwt",
    "bearer",
})
_JWT_RE = re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]*")
_SECRET_PREFIX_RE = re.compile(
    r"(?:Bearer\s+[A-Za-z0-9._-]{12,}|(?:sk|pk)_(?:live|test)_[A-Za-z0-9]{10,}|"
    r"gh[pousr]_[A-Za-z0-9]{12,}|github_pat_[A-Za-z0-9_]{12,}|"
    r"AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{10,}|xox[baprs]-[A-Za-z0-9-]{10,})"
)
_MAX_STACK_SCAN_BYTES = 65536
_STACK_TRACE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"Traceback \(most recent call last\):"),
    re.compile(r"Exception in thread [\"']"),
    re.compile(r"\bat\s+(?:java|javax|org|com)\.[A-Za-z0-9_.]{1,120}\([^)\r\n]{0,300}:\d+\)"),
    re.compile(r"\bat\s+[A-Za-z0-9_$<>]{1,120}\s+\([^)\r\n]{1,300}:\d+:\d+\)"),
    re.compile(r"System\.[A-Za-z0-9_.]{1,80}Exception:[\s\S]{0,400}?at\s+[A-Za-z0-9_.]+"),
    re.compile(r"Fatal error:[\s\S]{0,400}?Stack trace:"),
)

def _sanitize_line(text: str) -> str:
    return " ".join(str(text).replace("\r", " ").replace("\n", " ").splitlines())

def _as_dict(value: Any, label: str) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be an object")
    return value

def _as_list(value: Any, label: str) -> list[Any]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError(f"{label} must be a list")
    return value

def _as_int(value: Any, label: str, default: int = 0) -> int:
    if value is None:
        return default
    if isinstance(value, (bool, float)):
        raise ValueError(f"{label} must be an integer")
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{label} must be an integer") from exc

class _FallbackVerify:
    """Identical fallback contract when invoked standalone outside a chaos-engine checkout."""

    @staticmethod
    def classify(repo_owned: bool, verifier_is_writer: bool, second_pass_verified: bool) -> str:
        if not repo_owned:
            return "stop"
        if verifier_is_writer or not second_pass_verified:
            return "unconfirmed"
        return "confirmed"

    @staticmethod
    def scan_posture(
        repo_owned: bool,
        target_named: bool,
        active_requested: bool,
        *,
        authorized_target: bool = False,
    ) -> str:
        if not repo_owned and not authorized_target:
            return "stop"
        if active_requested and not target_named:
            return "stop"
        if active_requested and target_named and (repo_owned or authorized_target):
            return "authorized"
        return "design-only"

    @staticmethod
    def apply_cwe_floor(cwe: str, proposed_severity: str) -> str:
        floors = {
            **dict.fromkeys(("CWE-77", "CWE-78", "CWE-94", "CWE-95", "CWE-287", "CWE-288", "CWE-347"), "critical"),
            **dict.fromkeys(("CWE-22", "CWE-89", "CWE-90", "CWE-502", "CWE-611", "CWE-639", "CWE-862", "CWE-863", "CWE-918"), "high"),
        }
        rank = {"low": 0, "medium": 1, "high": 2, "critical": 3}
        m = re.search(r"(?i)cwe[-_\s]*(\d+)", str(cwe or ""))
        norm = f"CWE-{int(m.group(1))}" if m else str(cwe or "").strip().upper()
        prop = str(proposed_severity or "low").strip().casefold()
        if prop not in rank:
            prop = "low"
        fl = floors.get(norm)
        return fl if fl and rank[fl] > rank[prop] else prop

    @staticmethod
    def verify_dual_oracle(*, trigger_passed: bool, trigger_marker_seen: bool, control_passed: bool, control_marker_seen: bool) -> str:
        if control_passed or control_marker_seen:
            return "tautology"
        return "confirmed" if (trigger_passed and trigger_marker_seen) else "unconfirmed"

    @staticmethod
    def judge_council(**kwargs: Any) -> dict[str, str]:
        rank = {"low", "medium", "high", "critical"}
        sev = _FallbackVerify.apply_cwe_floor(str(kwargs.get("cwe") or ""), str(kwargs.get("judge_severity") or "low"))
        if not kwargs.get("repo_owned"):
            return {"status": "stop", "severity": sev}
        f_id = str(kwargs.get("finder_id") or "").strip()
        s_id = str(kwargs.get("skeptic_id") or "").strip()
        sevs = {str(kwargs.get(k) or "").strip().casefold() for k in ("advocate_severity", "skeptic_severity", "judge_severity")}
        ok = (
            bool(str(kwargs.get("snapshot_sha") or "").strip())
            and bool(kwargs.get("evidence_in_snapshot"))
            and bool(f_id and s_id and f_id.casefold() != s_id.casefold())
            and str(kwargs.get("advocate_verdict") or "").strip().casefold() == "validated"
            and str(kwargs.get("skeptic_verdict") or "").strip().casefold() == "validated"
            and len(sevs) == 1
            and next(iter(sevs)) in rank
            and next(iter(sevs)) != "low"
        )
        return {"status": "confirmed" if ok else "unconfirmed", "severity": sev}

def _load_security_verify() -> Any:
    """Load harness/skills/security-audit/verify.py when present, else use exact fallback."""
    repo_root = Path(__file__).resolve().parents[3]
    verify_path = repo_root / "harness" / "skills" / "security-audit" / "verify.py"
    if not verify_path.is_file():
        return _FallbackVerify
    spec = importlib.util.spec_from_file_location("ce_security_audit_verify", verify_path)
    if spec is None or spec.loader is None:
        return _FallbackVerify
    mod = importlib.util.module_from_spec(spec)
    prev = sys.modules.get(spec.name)
    sys.modules[spec.name] = mod
    try:
        spec.loader.exec_module(mod)
    except BaseException:
        if prev is None:
            sys.modules.pop(spec.name, None)
        else:
            sys.modules[spec.name] = prev
        raise
    return mod

def _shannon_entropy(text: str) -> float:
    if not text:
        return 0.0
    counts: dict[str, int] = {}
    for ch in text:
        counts[ch] = counts.get(ch, 0) + 1
    length = len(text)
    return -sum((cnt / length) * math.log2(cnt / length) for cnt in counts.values())

def _is_high_entropy_secret(value: str) -> bool:
    if not value or len(value) < 24:
        return False
    if _JWT_RE.search(value) or _SECRET_PREFIX_RE.search(value):
        return True
    if (
        " " not in value
        and any(c.isdigit() for c in value)
        and any(c.isupper() for c in value)
        and any(c.islower() for c in value)
        and _shannon_entropy(value) >= 3.8
    ):
        return True
    return False

def _headers_map(raw_headers: Any) -> dict[str, list[str]]:
    """Normalize HAR header lists or dicts into lowercase key -> list[str]."""
    out: dict[str, list[str]] = {}
    if isinstance(raw_headers, dict):
        for k, v in raw_headers.items():
            key = str(k).strip().casefold()
            if not key:
                continue
            if isinstance(v, list):
                out.setdefault(key, []).extend(str(item) for item in v)
            else:
                out.setdefault(key, []).append(str(v))
    elif isinstance(raw_headers, list):
        for item in raw_headers:
            if not isinstance(item, dict):
                continue
            key = str(item.get("name") or "").strip().casefold()
            val = str(item.get("value") or "")
            if key:
                out.setdefault(key, []).append(val)
    return out

def _first_header(headers: dict[str, list[str]], name: str) -> str:
    vals = headers.get(name.casefold()) or []
    return vals[0].strip() if vals else ""

def _parse_set_cookie(header_value: str) -> dict[str, Any]:
    parts = [p.strip() for p in header_value.split(";") if p.strip()]
    if not parts:
        return {"name": "", "flags": set(), "attrs": {}}
    name_val = parts[0]
    name = name_val.split("=", 1)[0].strip() if "=" in name_val else name_val.strip()
    flags: set[str] = set()
    attrs: dict[str, str] = {}
    for part in parts[1:]:
        if "=" in part:
            k, v = part.split("=", 1)
            attrs[k.strip().casefold()] = v.strip()
        else:
            flags.add(part.strip().casefold())
    return {"name": name, "flags": flags, "attrs": attrs}

def _check_cookie_invariants(
    name: str,
    *,
    http_only: bool,
    secure: bool,
    same_site: str,
    path: str,
    has_domain: bool,
    location: str,
    emit: Any,
) -> None:
    if not http_only:
        emit(
            "COOKIE-MISSING-HTTPONLY",
            "medium",
            "CWE-1004",
            f"Cookie '{name}' is missing HttpOnly attribute.",
            location,
        )
    if not secure:
        emit(
            "COOKIE-MISSING-SECURE",
            "medium",
            "CWE-614",
            f"Cookie '{name}' is missing Secure attribute.",
            location,
        )
    ss_norm = same_site.strip().casefold()
    if ss_norm not in {"strict", "lax", "none"}:
        emit(
            "COOKIE-MISSING-SAMESITE",
            "low",
            "CWE-1275",
            f"Cookie '{name}' is missing a valid SameSite attribute.",
            location,
        )
    elif ss_norm == "none" and not secure:
        emit(
            "COOKIE-SAMESITE-NONE-INSECURE",
            "high",
            "CWE-614",
            f"Cookie '{name}' sets SameSite=None without Secure.",
            location,
        )
    if name.startswith("__Host-"):
        if not secure or path != "/" or has_domain:
            emit(
                "COOKIE-HOST-PREFIX-INVALID",
                "high",
                "CWE-384",
                f"Cookie '{name}' violates __Host- prefix invariants (requires Secure, Path=/, no Domain).",
                location,
            )
    elif name.startswith("__Secure-") and not secure:
        emit(
            "COOKIE-SECURE-PREFIX-INVALID",
            "high",
            "CWE-614",
            f"Cookie '{name}' violates __Secure- prefix invariant (requires Secure).",
            location,
        )

def _inspect_http_entry(
    url: str,
    method: str,
    status: int,
    req_headers: dict[str, list[str]],
    resp_headers: dict[str, list[str]],
    body_text: str,
    page_scheme: str,
    emit: Any,
) -> None:
    parsed = urllib.parse.urlsplit(url)
    location = f"{method.upper()} {parsed.path or '/'}"
    scheme = (parsed.scheme or "").casefold()

    # Mixed content check
    if page_scheme == "https" and scheme == "http":
        emit(
            "MIXED-CONTENT",
            "medium",
            "CWE-319",
            f"Insecure http:// subresource loaded from HTTPS page context: {parsed.netloc}{parsed.path}",
            location,
        )

    # Sensitive query params (CWE-598)
    for qname, _qval in urllib.parse.parse_qsl(parsed.query, keep_blank_values=True):
        if qname.casefold() in _SENSITIVE_QUERY_NAMES:
            emit(
                "SENSITIVE-QUERY-PARAM",
                "high",
                "CWE-598",
                f"Sensitive query parameter '{qname}' present in URL.",
                location,
            )

    # Served source maps (CWE-200)
    if status == 200 and parsed.path.casefold().endswith(".map"):
        emit(
            "EXPOSED-SOURCEMAP",
            "medium",
            "CWE-200",
            f"Source map served with HTTP 200: {parsed.path}",
            location,
        )

    # Leaked server stack traces (CWE-209)
    if body_text:
        scan_body = body_text[:_MAX_STACK_SCAN_BYTES]
        for pat in _STACK_TRACE_PATTERNS:
            if pat.search(scan_body):
                emit(
                    "LEAKED-STACK-TRACE",
                    "medium",
                    "CWE-209",
                    "Response body contains an apparent server stack trace.",
                    location,
                )
                break

    # Security response headers
    content_type = _first_header(resp_headers, "content-type").casefold()
    is_html = "text/html" in content_type
    csp = _first_header(resp_headers, "content-security-policy")
    xfo = _first_header(resp_headers, "x-frame-options")
    xcto = _first_header(resp_headers, "x-content-type-options").casefold()
    hsts = _first_header(resp_headers, "strict-transport-security")
    ref_pol = _first_header(resp_headers, "referrer-policy")
    perm_pol = _first_header(resp_headers, "permissions-policy")
    cache_ctrl = _first_header(resp_headers, "cache-control").casefold()

    if is_html or status in range(200, 300):
        if is_html and not csp:
            emit(
                "MISSING-CSP",
                "medium",
                "CWE-693",
                "HTML response is missing Content-Security-Policy header.",
                location,
            )
        if scheme == "https" and not hsts:
            emit(
                "MISSING-HSTS",
                "medium",
                "CWE-319",
                "HTTPS response is missing Strict-Transport-Security header.",
                location,
            )
        if xcto != "nosniff":
            emit(
                "MISSING-NOSNIFF",
                "low",
                "CWE-693",
                "Response is missing X-Content-Type-Options: nosniff header.",
                location,
            )
        if is_html:
            has_frame_ancestors = "frame-ancestors" in csp.casefold()
            if not has_frame_ancestors and not xfo:
                emit(
                    "MISSING-FRAME-GUARD",
                    "medium",
                    "CWE-1021",
                    "HTML response is missing CSP frame-ancestors and X-Frame-Options.",
                    location,
                )
            if not ref_pol:
                emit(
                    "MISSING-REFERRER-POLICY",
                    "low",
                    "CWE-200",
                    "HTML response is missing Referrer-Policy header.",
                    location,
                )
            if not perm_pol:
                emit(
                    "MISSING-PERMISSIONS-POLICY",
                    "low",
                    "CWE-693",
                    "HTML response is missing Permissions-Policy header.",
                    location,
                )

    if _AUTH_PATH_RE.search(parsed.path or "") and "no-store" not in cache_ctrl:
        emit(
            "AUTH-MISSING-NO-STORE",
            "medium",
            "CWE-524",
            "Auth endpoint response is missing Cache-Control: no-store.",
            location,
        )

    # Set-Cookie checks
    for raw_sc in resp_headers.get("set-cookie") or []:
        parsed_sc = _parse_set_cookie(raw_sc)
        if not parsed_sc["name"]:
            continue
        _check_cookie_invariants(
            parsed_sc["name"],
            http_only="httponly" in parsed_sc["flags"],
            secure="secure" in parsed_sc["flags"],
            same_site=parsed_sc["attrs"].get("samesite", ""),
            path=parsed_sc["attrs"].get("path", ""),
            has_domain="domain" in parsed_sc["attrs"],
            location=location,
            emit=emit,
        )

    # CORS misconfiguration
    acao = _first_header(resp_headers, "access-control-allow-origin")
    acac = _first_header(resp_headers, "access-control-allow-credentials").casefold()
    req_origin = _first_header(req_headers, "origin")
    target_origin = f"{scheme}://{parsed.netloc}".casefold() if scheme and parsed.netloc else ""
    if acac == "true":
        if acao == "*":
            emit(
                "CORS-WILDCARD-CREDENTIALS",
                "high",
                "CWE-942",
                "CORS allows wildcard '*' origin with Access-Control-Allow-Credentials: true.",
                location,
            )
        elif acao.casefold() == "null":
            emit(
                "CORS-NULL-CREDENTIALS",
                "high",
                "CWE-942",
                "CORS allows 'null' origin with Access-Control-Allow-Credentials: true.",
                location,
            )
        elif (
            req_origin
            and acao.casefold() == req_origin.casefold()
            and (not target_origin or req_origin.casefold() != target_origin)
        ):
            emit(
                "CORS-REFLECTED-CREDENTIALS",
                "high",
                "CWE-942",
                "CORS reflects cross-origin request Origin with Access-Control-Allow-Credentials: true.",
                location,
            )

def analyze_posture(
    *,
    har_doc: dict[str, Any] | None = None,
    browser_bundle: dict[str, Any] | None = None,
    oracle_matrix: dict[str, Any] | None = None,
    repo_owned: bool = False,
    verifier_is_writer: bool = False,
    second_pass_verified: bool = False,
) -> dict[str, Any]:
    """Run passive E2E posture checks and return structured report."""
    verify_mod = _load_security_verify()
    posture = verify_mod.scan_posture(
        repo_owned=repo_owned,
        target_named=True,
        active_requested=False,
    )
    classification = verify_mod.classify(
        repo_owned=repo_owned,
        verifier_is_writer=verifier_is_writer,
        second_pass_verified=second_pass_verified,
    )
    if posture == "stop" or classification == "stop":
        return {
            "tool": TOOL_NAME,
            "version": TOOL_VERSION,
            "verdict": "STOP",
            "scan_posture": posture,
            "classification": classification,
            "counts": {"total": 0, "high": 0, "medium": 0, "low": 0, "matrix_failed": 0},
            "findings": [],
            "matrix_results": [],
        }

    findings: list[dict[str, str]] = []
    seen_keys: set[tuple[str, str, str]] = set()
    observed_statuses: list[tuple[str, str, int]] = []

    def emit(rule_id: str, severity: str, cwe: str, message: str, location: str) -> None:
        key = (rule_id, location, message)
        if key in seen_keys:
            return
        seen_keys.add(key)
        findings.append({
            "rule_id": rule_id,
            "severity": severity,
            "cwe": cwe,
            "message": message,
            "location": location,
            "classification": classification,
        })

    # HAR 1.2 entries
    if har_doc is not None:
        log_obj = _as_dict(har_doc.get("log"), "har.log")
        entries = _as_list(log_obj.get("entries"), "har.log.entries")
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            req = _as_dict(entry.get("request"), "har.entry.request")
            resp = _as_dict(entry.get("response"), "har.entry.response")
            url = str(req.get("url") or "")
            method = str(req.get("method") or "GET")
            status = _as_int(resp.get("status"), "har.response.status")
            req_headers = _headers_map(req.get("headers"))
            resp_headers = _headers_map(resp.get("headers"))
            content = resp.get("content") or {}
            body_text = str(content.get("text") or "") if isinstance(content, dict) else ""
            referer = _first_header(req_headers, "referer")
            page_scheme = urllib.parse.urlsplit(referer).scheme.casefold() if referer else ""
            observed_statuses.append((method.upper(), urllib.parse.urlsplit(url).path or "/", status))
            _inspect_http_entry(url, method, status, req_headers, resp_headers, body_text, page_scheme, emit)

    # Browser bundle (Playwright / Selenium BiDi style JSON)
    if browser_bundle is not None:
        page_url = str(browser_bundle.get("pageUrl") or browser_bundle.get("page_url") or "")
        bundle_page_scheme = urllib.parse.urlsplit(page_url).scheme.casefold() if page_url else ""

        net_items = _as_list(browser_bundle.get("network") if "network" in browser_bundle else browser_bundle.get("entries"), "browser_bundle.network")
        for entry in net_items:
            if not isinstance(entry, dict):
                continue
            e_req = _as_dict(entry.get("request"), "browser.entry.request")
            e_resp = _as_dict(entry.get("response"), "browser.entry.response")
            url = str(entry.get("url") or e_req.get("url") or "")
            method = str(entry.get("method") or e_req.get("method") or "GET")
            status = _as_int(entry.get("status") if entry.get("status") is not None else e_resp.get("status"), "browser.entry.status")
            req_headers = _headers_map(entry.get("requestHeaders") or e_req.get("headers"))
            resp_headers = _headers_map(entry.get("responseHeaders") or e_resp.get("headers"))
            body_text = str(entry.get("body") or e_resp.get("body") or "")
            observed_statuses.append((method.upper(), urllib.parse.urlsplit(url).path or "/", status))
            _inspect_http_entry(url, method, status, req_headers, resp_headers, body_text, bundle_page_scheme, emit)

        for cookie in _as_list(browser_bundle.get("cookies"), "browser_bundle.cookies"):
            if not isinstance(cookie, dict):
                continue
            cname = str(cookie.get("name") or "")
            if not cname:
                continue
            _check_cookie_invariants(
                cname,
                http_only=bool(cookie.get("httpOnly") or cookie.get("httponly")),
                secure=bool(cookie.get("secure")),
                same_site=str(cookie.get("sameSite") or cookie.get("samesite") or ""),
                path=str(cookie.get("path") or ""),
                has_domain=bool(cookie.get("domain")),
                location="browser.cookies",
                emit=emit,
            )

        storage_sources: list[tuple[str, Any]] = [
            ("localStorage", browser_bundle.get("localStorage")),
            ("sessionStorage", browser_bundle.get("sessionStorage")),
        ]
        nested_storage = browser_bundle.get("storage")
        if isinstance(nested_storage, dict):
            if "localStorage" in nested_storage:
                storage_sources.append(("localStorage", nested_storage["localStorage"]))
            if "sessionStorage" in nested_storage:
                storage_sources.append(("sessionStorage", nested_storage["sessionStorage"]))
        for store_name, store_data in storage_sources:
            if not isinstance(store_data, dict):
                continue
            for key, val in store_data.items():
                val_str = str(val)
                if _JWT_RE.search(val_str):
                    emit(
                        "STORAGE-JWT-SECRET",
                        "high",
                        "CWE-922",
                        f"JWT detected in {store_name} key '{key}'.",
                        f"browser.{store_name}.{key}",
                    )
                elif _is_high_entropy_secret(val_str):
                    emit(
                        "STORAGE-HIGH-ENTROPY-SECRET",
                        "medium",
                        "CWE-922",
                        f"High-entropy secret-like value detected in {store_name} key '{key}'.",
                        f"browser.{store_name}.{key}",
                    )

        for idx, msg in enumerate(_as_list(browser_bundle.get("console"), "browser_bundle.console")):
            raw_text = msg.get("text") if isinstance(msg, dict) else msg
            text = "" if raw_text is None else str(raw_text)
            if _JWT_RE.search(text) or _SECRET_PREFIX_RE.search(text):
                emit(
                    "CONSOLE-SECRET-LEAK",
                    "high",
                    "CWE-532",
                    "Console message contains an apparent token or secret.",
                    f"browser.console[{idx}]",
                )

    # Declarative role/authz status matrix
    matrix_results: list[dict[str, Any]] = []
    matrix_failed = 0
    if oracle_matrix is not None:
        rules = _as_list(oracle_matrix.get("rules"), "oracle_matrix.rules")
        for idx, rule in enumerate(rules):
            if not isinstance(rule, dict):
                continue
            rule_id = str(rule.get("id") or f"matrix-{idx}")
            role = str(rule.get("role") or "unknown")
            method = str(rule.get("method") or "GET").upper()
            path = str(rule.get("path") or "/")
            expected = [_as_int(s, "oracle.expected_statuses[]") for s in _as_list(rule.get("expected_statuses"), "oracle.expected_statuses")]
            observed: int | None = None
            if "observed_status" in rule and rule["observed_status"] is not None:
                observed = _as_int(rule["observed_status"], "oracle.observed_status")
            else:
                for om, op, os_ in observed_statuses:
                    if om == method and op == path:
                        observed = os_
                        break
            passed = observed is not None and observed in expected
            matrix_results.append({
                "id": rule_id,
                "role": role,
                "method": method,
                "path": path,
                "expected_statuses": expected,
                "observed_status": observed,
                "passed": passed,
            })
            if not passed:
                matrix_failed += 1
                emit(
                    "AUTHZ-MATRIX-MISMATCH",
                    "high",
                    "CWE-863",
                    f"Role '{role}' {method} {path} returned {observed}; expected {expected}.",
                    f"oracle.{rule_id}",
                )

    high = sum(1 for f in findings if f["severity"] == "high")
    medium = sum(1 for f in findings if f["severity"] == "medium")
    low = sum(1 for f in findings if f["severity"] == "low")
    verdict = "PASS" if not findings else "FAIL"

    return {
        "tool": TOOL_NAME,
        "version": TOOL_VERSION,
        "verdict": verdict,
        "scan_posture": posture,
        "classification": classification,
        "counts": {
            "total": len(findings),
            "high": high,
            "medium": medium,
            "low": low,
            "matrix_failed": matrix_failed,
        },
        "findings": findings,
        "matrix_results": matrix_results,
    }

def format_text(report: dict[str, Any]) -> str:
    """Compact <= 15-line ChaosEngine verdict."""
    c = report["counts"]
    lines = [
        f"VERDICT: {_sanitize_line(report['verdict'])} | posture={_sanitize_line(report['scan_posture'])} | classification={_sanitize_line(report['classification'])}",
        f"COUNTS: total={c['total']} high={c['high']} medium={c['medium']} low={c['low']} matrix_failed={c['matrix_failed']}",
    ]
    max_finding_lines = 12
    findings = report["findings"]
    for f in findings[:max_finding_lines]:
        lines.append(
            f"- [{_sanitize_line(f['severity'].upper())}] {_sanitize_line(f['rule_id'])} "
            f"({_sanitize_line(f['cwe'])}) {_sanitize_line(f['location'])}: {_sanitize_line(f['message'])}"
        )
    if len(findings) > max_finding_lines:
        lines.append(f"... (+{len(findings) - max_finding_lines} more findings; use --format json|sarif|ctrf)")
    return "\n".join(lines[:15]) + "\n"

def format_sarif(report: dict[str, Any]) -> str:
    """Format findings as SARIF 2.1.0."""
    verify_mod = _load_security_verify()
    level_map = {"critical": "error", "high": "error", "medium": "warning", "low": "note"}
    results = []
    for f in report["findings"]:
        floor_sev = verify_mod.apply_cwe_floor(f["cwe"], f["severity"])
        dual = f.get("dual_oracle")
        if isinstance(dual, dict):
            dual_status = verify_mod.verify_dual_oracle(
                trigger_passed=bool(dual.get("trigger_passed")),
                trigger_marker_seen=bool(dual.get("trigger_marker_seen")),
                control_passed=bool(dual.get("control_passed")),
                control_marker_seen=bool(dual.get("control_marker_seen")),
            )
        else:
            dual_status = str(f.get("dual_oracle_status") or "unconfirmed")
        props: dict[str, Any] = {
            "cwe": f["cwe"],
            "classification": f["classification"],
            "cweSeverityFloor": floor_sev,
            "dualOracleStatus": dual_status,
        }
        if isinstance(f.get("council"), dict):
            props["councilVerdict"] = verify_mod.judge_council(**f["council"])
        results.append({
            "ruleId": f["rule_id"],
            "level": level_map.get(floor_sev, "warning"),
            "message": {"text": f["message"]},
            "locations": [{
                "physicalLocation": {
                    "artifactLocation": {"uri": f["location"]},
                }
            }],
            "properties": props,
        })
    doc = {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [{
            "tool": {
                "driver": {
                    "name": TOOL_NAME,
                    "version": TOOL_VERSION,
                }
            },
            "results": results,
        }],
    }
    return json.dumps(doc, indent=2) + "\n"

def format_ctrf(report: dict[str, Any]) -> str:
    """Format results as CTRF JSON."""
    tests = []
    for mr in report["matrix_results"]:
        tests.append({
            "name": f"matrix:{mr['id']}:{mr['role']}:{mr['method']} {mr['path']}",
            "status": "passed" if mr["passed"] else "failed",
            "duration": 0,
            "message": (
                "" if mr["passed"]
                else f"Observed {mr['observed_status']}; expected {mr['expected_statuses']}"
            ),
        })
    for f in report["findings"]:
        if f["rule_id"] == "AUTHZ-MATRIX-MISMATCH":
            continue
        tests.append({
            "name": f"{f['rule_id']}:{f['location']}",
            "status": "failed",
            "duration": 0,
            "message": f"{f['cwe']}: {f['message']}",
        })
    if not tests and report["verdict"] == "PASS":
        tests.append({
            "name": "e2e-security-posture",
            "status": "passed",
            "duration": 0,
        })
    passed_n = sum(1 for t in tests if t["status"] == "passed")
    failed_n = sum(1 for t in tests if t["status"] == "failed")
    doc = {
        "results": {
            "tool": {"name": TOOL_NAME, "version": TOOL_VERSION},
            "summary": {
                "tests": len(tests),
                "passed": passed_n,
                "failed": failed_n,
                "pending": 0,
                "skipped": 0,
                "other": 0,
                "start": 0,
                "stop": 0,
            },
            "tests": tests,
        }
    }
    return json.dumps(doc, indent=2) + "\n"

_MAX_INPUT_BYTES = 32 * 1024 * 1024

def _load_json(path: Path | None, *, base_dir: Path | None = None) -> dict[str, Any] | None:
    if path is None:
        return None
    if base_dir is not None:
        root = base_dir.resolve()
        candidate = path.resolve(strict=False)
        if not candidate.is_relative_to(root):
            raise ValueError(f"input path escapes base directory: {path}")
    nofollow = getattr(os, "O_NOFOLLOW", 0)
    before: os.stat_result | None = None
    if nofollow == 0:
        before = os.lstat(path)
        is_junction = getattr(path, "is_junction", None)
        if stat.S_ISLNK(before.st_mode) or (callable(is_junction) and is_junction()):
            raise OSError(errno.ELOOP, "refusing symlink or junction", str(path))
    flags = os.O_RDONLY | nofollow | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    fd = os.open(str(path), flags)
    try:
        opened = os.fstat(fd)
        if before is not None and not os.path.samestat(before, opened):
            raise OSError(errno.ELOOP, "path changed during open (TOCTOU)", str(path))
        if not stat.S_ISREG(opened.st_mode):
            raise ValueError(f"input file is not a regular file: {path}")
        chunks: list[bytes] = []
        total = 0
        limit = _MAX_INPUT_BYTES + 1
        while total < limit:
            buf = os.read(fd, min(65536, limit - total))
            if not buf:
                break
            chunks.append(buf)
            total += len(buf)
        if total > _MAX_INPUT_BYTES:
            raise ValueError(f"input file exceeds {_MAX_INPUT_BYTES} bytes: {path}")
        raw = b"".join(chunks).decode("utf-8")
    finally:
        os.close(fd)
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError(f"input JSON must be an object: {path}")
    return data

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Passive final-stage E2E security posture verifier (stdlib only)."
    )
    parser.add_argument("--har", type=Path, help="Path to HAR 1.2 JSON file.")
    parser.add_argument("--browser-bundle", type=Path, help="Path to Playwright/Selenium BiDi JSON bundle.")
    parser.add_argument("--oracle-matrix", type=Path, help="Path to declarative role/authz status matrix JSON.")
    parser.add_argument(
        "--format",
        choices=("text", "json", "sarif", "ctrf"),
        default="text",
        help="Output format (default: text).",
    )
    parser.add_argument("--repo-owned", action="store_true", help="Confirm target repository is owned.")
    parser.add_argument("--second-pass-verified", action="store_true", help="Mark findings as second-pass verified.")
    parser.add_argument("--verifier-is-writer", action="store_true", help="Indicate verifier also wrote the code.")
    args = parser.parse_args(argv)

    if not any((args.har, args.browser_bundle, args.oracle_matrix)):
        print(f"{TOOL_NAME}: provide at least one of --har, --browser-bundle, or --oracle-matrix", file=sys.stderr)
        return 2

    try:
        har_doc = _load_json(args.har)
        browser_bundle = _load_json(args.browser_bundle)
        oracle_matrix = _load_json(args.oracle_matrix)
        report = analyze_posture(
            har_doc=har_doc,
            browser_bundle=browser_bundle,
            oracle_matrix=oracle_matrix,
            repo_owned=args.repo_owned,
            verifier_is_writer=args.verifier_is_writer,
            second_pass_verified=args.second_pass_verified,
        )
    except (OSError, ValueError, OverflowError, RecursionError, json.JSONDecodeError) as exc:
        print(f"{TOOL_NAME}: {exc}", file=sys.stderr)
        return 2

    if args.format == "json":
        sys.stdout.write(json.dumps(report, indent=2) + "\n")
    elif args.format == "sarif":
        sys.stdout.write(format_sarif(report))
    elif args.format == "ctrf":
        sys.stdout.write(format_ctrf(report))
    else:
        sys.stdout.write(format_text(report))

    if report["verdict"] == "STOP":
        return 2
    return 0 if report["verdict"] == "PASS" else 1

if __name__ == "__main__":
    raise SystemExit(main())
