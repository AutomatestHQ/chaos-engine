"""Mandatory local redaction gate + egress allowlist (REQ-4 / REQ-5).

Never echoes a matched secret, token, email, IP, client name, or value.
Output is (category, field) only.
"""
from __future__ import annotations
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from runtime import client_name_scrub, mempalace_privacy, secret_guard, state_bundle
from runtime.org_lessons_parts.constants import BUILTIN_PUBLIC_HOSTS, PROVIDER_TOKEN_PREFIXES
from runtime.org_lessons_parts.schema import LESSON_FIELDS
JWT_RE = re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}|eyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}")
_NON_BEARER_PREFIXES = [p for p in PROVIDER_TOKEN_PREFIXES if not p.lower().startswith("bearer")]
PROVIDER_RE = re.compile(
    "(?:" + "|".join(re.escape(prefix) for prefix in _NON_BEARER_PREFIXES) + r")[A-Za-z0-9_\-+/=.]{4,}",
    re.IGNORECASE,
)
PROVIDER_PREFIX_RE = re.compile(
    "(?:" + "|".join(re.escape(p) for p in _NON_BEARER_PREFIXES) + r")",
    re.IGNORECASE,
)
BEARER_RE = re.compile(r"\bbearer\s+[A-Za-z0-9_\-+/=.]{4,}", re.IGNORECASE)
SECRET_ASSIGNMENT_RE = re.compile(
    r"(?i)\b(?:secret|token|password|passwd|pwd|api[_-]?key|apikey|access[_-]?key|secret[_-]?key|private[_-]?key|client[_-]?secret|credential|credentials|auth|authorization|bearer|access[_-]?token|refresh[_-]?token|session[_-]?id|signing[_-]?key)[a-z0-9_\-]*\s*[:=]\s*['\"]?([^\s'\"]{1,})",
)
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
MONEY_RES = (
    re.compile(r"\b(?:EGP|SAR|USD|EUR|AED|LE)\s?\d[\d,.]*", re.IGNORECASE),
    re.compile(r"\d[\d,.]*\s?(?:EGP|SAR|USD|EUR|AED|LE|\u062c\u0646\u064a\u0647|\u0631\u064a\u0627\u0644)\b", re.IGNORECASE),
    re.compile(r"[$\u20ac\u00a3]\s?\d[\d,.]*"),
)
# absolute filesystem paths. Not URL path components.
ABS_PATH_RES = (
    re.compile(r"(?<![:\w])/(?:Users|home|root|tmp|var|opt|mnt|media|etc|usr|workspace|workspaces)/[^\s'\"<>|]+", re.IGNORECASE),
    re.compile(r"(?<![:\w])/(?:Users|home|root)/[A-Za-z0-9._-]+"),
    re.compile(r"\b[A-Za-z]:[\\/][^\s'\"<>|]*"),
    re.compile(r"\\\\[A-Za-z0-9._-]+\\[^\s'\"<>|]*"),
    re.compile(r"(?<![:\w])~[/\\][^\s'\"<>|]*"),
)
PRIVATE_IP_RES = (
    re.compile(r"\b10\.\d{1,3}\.\d{1,3}\.\d{1,3}\b"),
    re.compile(r"\b172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}\b"),
    re.compile(r"\b192\.168\.\d{1,3}\.\d{1,3}\b"),
    re.compile(r"\b169\.254\.\d{1,3}\.\d{1,3}\b"),
)
URL_RE = re.compile(r"\b(?:https?|git|ssh|ftp|wss?|rsync)://[^\s'\"<>()\[\]]+", re.IGNORECASE)
SCP_GIT_RE = re.compile(r"\bgit@([A-Za-z0-9.-]+):[^\s'\"<>]+")
USERINFO_RE = re.compile(r"(://)([^/@:\s]+)(:[^/@\s]*)?@")
IPV4_RE = re.compile(r"^\d{1,3}(?:\.\d{1,3}){3}$")
CLIENT_NAME_WARNING = (
    "warning: client-name denylist unconfigured; set CHAOS_ENGINE_CLIENT_NAME_DENYLIST or "
    ".chaos-engine-state/client-name-denylist.txt (warning shown once)"
)
_warned_once = False
@dataclass(frozen=True)
class Finding:
    category: str
    field: str
def _host_allowed(host: str, allowed_hosts: set[str]) -> bool:
    host = host.lower().strip().rstrip(".")
    if not host:
        return True
    for allowed in BUILTIN_PUBLIC_HOSTS:
        if host == allowed or host.endswith("." + allowed):
            return True
    for allowed in allowed_hosts:
        allowed = allowed.lower().strip().rstrip(".")
        if not allowed:
            continue
        if host == allowed or host.endswith("." + allowed):
            return True
    return False
def _url_host(url: str) -> str:
    match = URL_RE.search(url)
    if match:
        raw = match.group(0)
    else:
        match = SCP_GIT_RE.search(url)
        if not match:
            return ""
        return match.group(1).lower()
    cleaned = raw
    m = re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://(.*)$", cleaned)
    rest = m.group(1) if m else cleaned
    rest = rest.split("/", 1)[0]
    if "@" in rest:
        rest = rest.rsplit("@", 1)[1]
    host = rest.split(":", 1)[0]
    return host.lower()
def _strip_urls_for_path_scan(text: str) -> str:
    """Remove URL host+scheme so URL paths aren't flagged as filesystem paths."""
    def _clean(match: re.Match) -> str:
        url = match.group(0)
        parsed = urlparse(url)
        return (parsed.path or "").replace("//", "/")
    return URL_RE.sub(_clean, text)
def scan_string(text: str, field: str, *, allowed_hosts: set[str], project_root: Path | None, known_secrets: set[bytes], denylist: tuple[str, ...], privacy_patterns: dict[str, re.Pattern[str]], secret_allow: list[str]) -> list[Finding]:
    findings: list[Finding] = []
    if not isinstance(text, str) or not text:
        return findings
    data = text.encode("utf-8", errors="replace")
    # secret_guard + state_bundle._secret_hit reuse
    for found in secret_guard.findings(field, data, known_secrets, secret_allow, blocked=re.compile(r"(?!x)x")):
        category = {
            "JWT-like token": "jwt",
            "secret assignment": "secret-assignment",
            "known secret value": "secret",
            "generated report or secret file": "secret-file",
        }.get(found, "secret")
        findings.append(Finding(category, field))
    if state_bundle._secret_hit(text):
        findings.append(Finding("secret", field))
    if JWT_RE.search(text):
        findings.append(Finding("jwt", field))
    if PROVIDER_RE.search(text):
        findings.append(Finding("provider-token", field))
    if BEARER_RE.search(text):
        findings.append(Finding("provider-token", field))
    if SECRET_ASSIGNMENT_RE.search(text):
        findings.append(Finding("secret-assignment", field))
    if USERINFO_RE.search(text):
        findings.append(Finding("userinfo", field))
    for pattern in PRIVATE_IP_RES:
        if pattern.search(text):
            findings.append(Finding("private-ip", field))
            break
    for pattern in MONEY_RES:
        if pattern.search(text):
            findings.append(Finding("money", field))
            break
    scan_text = _strip_urls_for_path_scan(text)
    for pattern in ABS_PATH_RES:
        if pattern.search(scan_text):
            findings.append(Finding("filesystem-path", field))
            break
    if EMAIL_RE.search(text):
        findings.append(Finding("email", field))
    # internal hostnames
    for match in URL_RE.finditer(text):
        host = _url_host(match.group(0))
        if host and not _host_allowed(host, allowed_hosts):
            findings.append(Finding("internal-host", field))
            break
    for match in SCP_GIT_RE.finditer(text):
        host = match.group(1).lower()
        if not _host_allowed(host, allowed_hosts):
            findings.append(Finding("internal-host", field))
            break
    # denylisted client tokens
    if client_name_scrub.findings_in_text(text, denylist, surface=field):
        findings.append(Finding("client-name", field))
    # privacy-terms.txt + email/money patterns from mempalace_privacy
    for name, pattern in privacy_patterns.items():
        if pattern.search(text):
            category = "privacy-term" if name == "terms" else name
            findings.append(Finding(category, field))
            break
    # de-dup preserving order
    seen: set[tuple[str, str]] = set()
    unique: list[Finding] = []
    for finding in findings:
        key = (finding.category, finding.field)
        if key in seen:
            continue
        seen.add(key)
        unique.append(finding)
    return unique
def _walk_strings(value: Any, field: str, out: list[tuple[str, str]]) -> None:
    if isinstance(value, str):
        out.append((field, value))
    elif isinstance(value, dict):
        for key, child in value.items():
            _walk_strings(child, f"{field}.{key}" if field else str(key), out)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            _walk_strings(child, f"{field}[{index}]", out)
def scan_lesson(lesson: dict[str, Any], body: str, raw_text: str, *, project: Path, allowed_hosts: list[str]) -> list[Finding]:
    """Scan every field + body + raw frontmatter. Returns category+field only."""
    global _warned_once
    project = Path(project)
    allowed = {host.lower() for host in allowed_hosts}
    known_secrets = secret_guard.secret_values(project, secret_guard.DEFAULT_GUARDED_FILES.split(","))
    denylist = client_name_scrub.load_denylist(project)
    if not client_name_scrub.is_configured(denylist) and not _warned_once:
        import sys
        print(CLIENT_NAME_WARNING, file=sys.stderr)
        _warned_once = True
    privacy_patterns = mempalace_privacy.patterns(project)
    secret_allow = secret_guard.allowed_globs(project)
    strings: list[tuple[str, str]] = []
    _walk_strings(lesson, "", strings)
    if body:
        strings.append(("body", body))
    strings.append(("body", raw_text))
    findings: list[Finding] = []
    seen: set[tuple[str, str]] = set()
    for field, text in strings:
        for finding in scan_string(
            text,
            field or "body",
            allowed_hosts=allowed,
            project_root=project,
            known_secrets=known_secrets,
            denylist=denylist,
            privacy_patterns=privacy_patterns,
            secret_allow=secret_allow,
        ):
            key = (finding.category, finding.field)
            if key in seen:
                continue
            seen.add(key)
            findings.append(finding)
    return findings
def format_findings(findings: list[Finding]) -> list[str]:
    """ONLY category + field name. Never echo a matched value."""
    return sorted({f"{finding.category}: {finding.field or 'body'}" for finding in findings})
def scan_text(text: str, *, field: str, project: Path, allowed_hosts: list[str]) -> list[Finding]:
    project = Path(project)
    known_secrets = secret_guard.secret_values(project, secret_guard.DEFAULT_GUARDED_FILES.split(","))
    denylist = client_name_scrub.load_denylist(project)
    privacy_patterns = mempalace_privacy.patterns(project)
    return scan_string(
        text,
        field,
        allowed_hosts={host.lower() for host in allowed_hosts},
        project_root=project,
        known_secrets=known_secrets,
        denylist=denylist,
        privacy_patterns=privacy_patterns,
        secret_allow=secret_guard.allowed_globs(project),
    )
# REQ-5 egress allowlist: proposed commit touches ONLY lessons/<id>.md with schema fields only.
def egress_violations(lesson: dict[str, Any], touched_paths: list[str]) -> list[str]:
    violations: list[str] = []
    for path in touched_paths:
        normalized = path.replace("\\", "/").lstrip("./")
        if not re.fullmatch(r"lessons/ol-[0-9a-f]{8}\.md", normalized):
            violations.append(f"egress: {normalized}")
    for key in lesson:
        if key not in LESSON_FIELDS:
            violations.append(f"egress-field: {key}")
    return violations
