#!/usr/bin/env python3
"""Clean-room intel half-life watcher, SECURITY_MODEL test-existence verifier,
applied-migration immutability check, and eval workspace isolation guard.

SPDX-License-Identifier: MIT
Pure stdlib (Python 3.10+, targets 3.14+). Zero pip dependencies.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
import datetime as dt
import ipaddress
import math
import os
import pathlib
import re
import socket
import urllib.parse

UTC = getattr(dt, "UTC", dt.timezone.utc)
TEST_REF_RE = re.compile(
    r"\b(test_[A-Za-z0-9_]+|[A-Z][A-Za-z0-9_]*Test(?:#[A-Za-z0-9_]+)?)\b"
)
_BLOCKED_HOSTS = frozenset({"localhost", "metadata.google.internal", "metadata.goog"})
_BLOCKED_V4 = (
    ipaddress.ip_network("100.64.0.0/10"),      # RFC 6598 CGNAT
    ipaddress.ip_network("100.100.100.200/32"), # Alibaba Cloud metadata
    ipaddress.ip_network("169.254.0.0/16"),     # Link-local & AWS/GCP/Azure metadata
)
_BLOCKED_V6 = (
    ipaddress.ip_network("64:ff9b::/96"),       # NAT64 well-known prefix
    ipaddress.ip_network("64:ff9b:1::/48"),     # NAT64 local-use prefix
    ipaddress.ip_network("fd00:ec2::254/128"),  # AWS IPv6 IMDS
)


def _is_blocked_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip_obj, ipaddress.IPv6Address):
        if (
            ip_obj.ipv4_mapped is not None
            or ip_obj.sixtofour is not None
            or ip_obj.teredo is not None
            or any(ip_obj in net for net in _BLOCKED_V6)
        ):
            return True
    elif any(ip_obj in net for net in _BLOCKED_V4):
        return True
    return (
        not ip_obj.is_global
        or ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    )


def _parse_ip(raw: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    return ipaddress.ip_address(raw.split("%", 1)[0])


def ssrf_guard(url: str, *, allow_http_fixtures: bool = False) -> tuple[str, str]:
    """Fail-closed URL scheme + pre-resolution SSRF guard."""
    if not isinstance(url, str) or not url or any(ord(c) < 32 or ord(c) == 127 for c in url):
        raise PermissionError("Disallowed or malformed URL")
    parsed = urllib.parse.urlparse(url)
    scheme = parsed.scheme.lower()
    allowed_schemes = {"https", "http"} if allow_http_fixtures else {"https"}
    host = parsed.hostname
    if scheme not in allowed_schemes or not host or any(c.isspace() for c in host):
        raise PermissionError(f"Disallowed URL scheme or missing host: {url}")
    try:
        port = (443 if scheme == "https" else 80) if parsed.port is None else parsed.port
    except ValueError as exc:
        raise PermissionError(f"Invalid URL port: {url}") from exc
    if not (1 <= port <= 65535):
        raise PermissionError(f"Invalid URL port: {port}")
    host_norm = host.rstrip(".").lower()
    if host_norm in _BLOCKED_HOSTS or host_norm.endswith(".localhost"):
        raise PermissionError(f"SSRF guard blocked host {host}")
    try:
        literal = _parse_ip(host_norm)
    except ValueError:
        literal = None
    if literal is not None and _is_blocked_ip(literal):
        raise PermissionError(f"SSRF guard blocked non-public address {literal} for {host}")
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise PermissionError(f"Unresolvable host: {host}") from exc
    if not infos:
        raise PermissionError(f"Unresolvable host: {host}")
    first_ip = ""
    for _, _, _, _, sockaddr in infos:
        try:
            ip_obj = _parse_ip(str(sockaddr[0]))
        except (IndexError, ValueError) as exc:
            raise PermissionError(f"Invalid resolved address for {host}") from exc
        if _is_blocked_ip(ip_obj):
            raise PermissionError(f"SSRF guard blocked non-public address {ip_obj} for {host}")
        if not first_ip:
            first_ip = str(ip_obj)
    return host, first_ip


@dataclass(slots=True)
class DecayStatus:
    source_id: str
    verified_at_utc: str
    half_life_days: float
    age_days: float
    confidence_ratio: float
    band: str  # fresh | decaying | decayed


def evaluate_half_life(
    source_id: str,
    verified_at_utc: str,
    half_life_days: float = 11.0,
    *,
    now_utc: dt.datetime | None = None,
) -> DecayStatus:
    """Compute exponential half-life decay: ratio = 0.5 ** (age_days / half_life_days)."""
    if not math.isfinite(half_life_days) or half_life_days <= 0:
        raise ValueError("half_life_days must be finite and > 0")
    now = now_utc or dt.datetime.now(UTC)
    if now.tzinfo is None:
        now = now.replace(tzinfo=UTC)
    verified = dt.datetime.fromisoformat(verified_at_utc.replace("Z", "+00:00"))
    if verified.tzinfo is None:
        verified = verified.replace(tzinfo=UTC)
    age_days = max(0.0, (now - verified).total_seconds() / 86400.0)
    ratio = math.pow(0.5, age_days / half_life_days)
    band = "fresh" if ratio >= 0.5 else ("decaying" if ratio >= 0.25 else "decayed")
    return DecayStatus(
        source_id=source_id,
        verified_at_utc=verified_at_utc,
        half_life_days=half_life_days,
        age_days=round(age_days, 2),
        confidence_ratio=round(ratio, 4),
        band=band,
    )


def verify_cited_security_tests(doc_text: str, discovered_tests: set[str]) -> list[str]:
    """Return sorted test identifiers cited in SECURITY*.md absent from discovery."""
    missing: list[str] = []
    for ref in sorted(set(TEST_REF_RE.findall(doc_text))):
        if ref not in discovered_tests and ref.split("#", 1)[0] not in discovered_tests:
            missing.append(ref)
    return missing


def find_modified_applied_migrations(
    changed_paths: Iterable[str], applied_migrations: set[str]
) -> list[str]:
    """Fail-closed check: return changed paths matching already-applied migrations."""
    def _norm(p: str) -> str:
        s = p.replace("\\", "/")
        while s.startswith("./"):
            s = s[2:]
        return s

    applied = {_norm(m) for m in applied_migrations}
    hits: set[str] = set()
    for raw in changed_paths:
        norm = _norm(raw)
        if norm in applied or os.path.normpath(norm).replace("\\", "/") in applied:
            hits.add(norm)
    return sorted(hits)


def _norm_views(path: pathlib.Path) -> tuple[pathlib.Path, pathlib.Path]:
    raw = str(path)
    if not raw or "\x00" in raw:
        raise PermissionError("Invalid empty or NUL path")
    logical = pathlib.Path(os.path.normcase(os.path.abspath(raw)))
    physical = pathlib.Path(os.path.normcase(str(path.resolve(strict=False))))
    return logical, physical


def assert_workspace_outside_skill_dir(
    workspace_dir: pathlib.Path, skill_roots: list[pathlib.Path]
) -> None:
    """Enforce that eval workspaces never resolve inside skill roots (symlink & .. safe)."""
    ws_views = _norm_views(workspace_dir)
    for sr in skill_roots:
        root_views = _norm_views(sr)
        for ws in ws_views:
            for root in root_views:
                if ws.is_relative_to(root):
                    raise PermissionError(
                        f"Workspace {ws} violates outside-skill-dir invariant (inside {root})"
                    )
