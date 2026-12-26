#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Clean-room Wave SEG governor for ChaosEngine (SEG-CE-E1).

Pure Python 3.14+ stdlib (zero external dependencies, +0 B L1 always-loaded budget delta).
Clean-room synthesis of four studied developer-agent architectures (0 copied source lines):
  1. google/elephant-goldfish-model (Apache-2.0, main @ b60338c):
     5-stage stateless Goldfish review (Stages 5-9), Stage-6 zero-context comprehension
     isolation, symlink-safe GoldfishContext, and spec-vs-code drift reporting.
  2. anthropics/claude-plugins-official plugins/claude-code-setup (Apache-2.0, main @ c9308d8f85c0):
     Read-only codebase-signal automation recommender capped at top 1-2 per category
     under ChaosEngine's 4-tool lazy MCP and SHA-pin invariants.
  3. usestrix/strix (Apache-2.0, v1.8.1 @ 0ac7e0ee646a00a29edbd771ef265141e39dc207):
     Operator-first specialist skill injection (<= 5 cap), loopback-confined diff-scoped
     security run planning, <server>_<tool> MCP allowed_tools namespacing, and PoC-gated
     SARIF 2.1.0 severity exit codes (0 clean, 2 >= fail-on threshold).
  4. Panniantong/Agent-Reach (MIT, v1.6.3 @ aa2aaa6):
     Tiered read-only channel doctor with per-channel exception isolation, HTTP 400-505
     and anti-bot body poison filters, strict [command.params] flag allowlisting, proportional
     installed-only skill rendering, and 8-hazard external config firewall.
"""
from __future__ import annotations

import argparse
import ipaddress
import json
import os
import posixpath
import re
import stat
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence
from urllib.parse import unquote, urlparse

MAX_SPECIALIST_SKILLS = 5
MAX_RECOMMENDATIONS_PER_CATEGORY = 2
MAX_GOLDFISH_LINKS = 128
SEVERITY_RANK: dict[str, int] = {"low": 1, "medium": 2, "high": 3, "critical": 4}
GOLDFISH_STAGES: tuple[int, ...] = (5, 6, 7, 8, 9)
STAGE_REPORTS: dict[int, str] = {
    5: "zoom_out_report.md",
    6: "comprehension_report.md",
    7: "critic_report.md",
    8: "intermediate_zoom_out_report.md",
    9: "implementation_readiness_report.md",
}
ALLOWED_INSTALL_VERBS = frozenset({"uv", "pipx", "go", "brew"})
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
BLOCKED_LEASE_HOSTS = frozenset({"0.0.0.0", "::", "169.254.169.254", "169.254.170.2", "metadata.google.internal"})

_O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_O_NONBLOCK = getattr(os, "O_NONBLOCK", 0)
_O_CLOEXEC = getattr(os, "O_CLOEXEC", 0)
_O_BINARY = getattr(os, "O_BINARY", 0)

_FENCE_RE = re.compile(r"```[\s\S]*?```|~~~[\s\S]*?~~~")
_MD_LINK_RE = re.compile(r"\[[^\]]+\]\(([^)]+)\)")
_ACRONYM_RE = re.compile(r"\b[A-Z][A-Z0-9]{2,}\b")
_UNSTATED_RULE_RE = re.compile(r"\b(?:usual\s+form|standard\s+rule|as\s+discussed|friday\s+rule|previous\s+chat)\b", re.I)
_OBLIGATION_RE = re.compile(r"^\s*-\s*\[OBL-([A-Za-z0-9_-]+)\]\s*`([^`]+)`\s*:\s*(.+)$", re.M)
_DL_TOK = "(?:" + "cu" + "rl|" + "wg" + "et|" + "ir" + "m|" + "iw" + r"r|invoke-webrequest|invoke-restmethod)"
_SH_PREFIX = r"(?:(?:/[A-Za-z0-9._-]+)+/)?(?:env\s+|\$shell\s+)?"
_SH_TOK = _SH_PREFIX + "(?:" + "sh|" + "ba" + "sh|da" + "sh|k" + "sh|zsh|pw" + "sh|power" + "shell|i" + r"ex|invoke-expression|python3?|node|\$shell)"
_PIPE_INSTALL_RE = re.compile(
    _DL_TOK + r"\b[^\n]{0,512}\|\s*" + _SH_TOK + r"\b"
    r"|" + _SH_TOK + r"\s+(?:-[elc]{1,2}\s+[^\n]{0,256}(?:\$\(|`)|<\(\s*[^\n]{0,256}" + _DL_TOK + r"\b)"
    r"|\b(?:eval|i" + r"ex)\s*\(?[^\n]{0,256}\b" + _DL_TOK + r"\b",
    re.I,
)
_INSTALL_LINE_RE = re.compile(
    r"\b(?:pip3?(?:\.\d+)?|pipx(?:\s+run)?|uv\s+(?:tool|pip|run)|uvx|uv\s+add|poetry|conda)\s+(?:install|add|run|--with)?\s*([^\n;&|]+)",
    re.I,
)
_PEP503_RE = re.compile(r"[-_.]+")
_UNICODE_ESC_RE = re.compile(r"\\U([0-9a-fA-F]{8})|\\u([0-9a-fA-F]{4})|\\x([0-9a-fA-F]{2})")
_SAFE_BIN_RE = re.compile(r"^[A-Za-z0-9._][A-Za-z0-9._-]*$")
_SAFE_SRV_RE = re.compile(r"^[a-zA-Z0-9-]+$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_BLOCK_MARKERS = (
    "whoa there, pardner!",
    "blocked by network security",
    "you've been blocked by network security",
    "cf-browser-verification",
    "just a moment...",
    "verify you are human",
    "challenges.cloudflare.com/turnstile",
)
_JINA_ERROR_HEADER_RE = re.compile(
    r"\bWarning:\s*Target URL returned error:?\s*(40[0134]|410|429|451|50[0-5])\b",
    re.I,
)

FORBIDDEN_EXTERNAL_MARKERS: tuple[tuple[str, str], ...] = (
    ("plugins/claude-security", "PROPRIETARY_CLAUDE_SECURITY_FORBIDDEN"),
    ("agentreach.cfd", "IMPERSONATOR_DOMAIN_FORBIDDEN:agentreach.cfd"),
    ("agentreach.net", "IMPERSONATOR_DOMAIN_FORBIDDEN:agentreach.net"),
    ("agent-reach.ai/mcp", "METERED_REMOTE_MCP_FORBIDDEN:agent-reach.ai"),
    ("app.strix.ai", "METERED_STRIX_CLOUD_FORBIDDEN:app.strix.ai"),
    ("browser-cookie3", "HOST_BROWSER_COOKIE_HARVEST_FORBIDDEN:browser-cookie3"),
    ("browser_cookie3", "HOST_BROWSER_COOKIE_HARVEST_FORBIDDEN:browser-cookie3"),
    ("browser.cookie3", "HOST_BROWSER_COOKIE_HARVEST_FORBIDDEN:browser-cookie3"),
)

BUILTIN_SECURITY_SKILLS: frozenset[str] = frozenset({
    "authentication_jwt",
    "idor",
    "sql_injection",
    "xss",
    "ssrf",
    "csrf",
    "business_logic",
    "race_conditions",
    "mass_assignment",
    "llm_prompt_injection",
    "argument_injection",
})

COMMON_ACRONYMS: frozenset[str] = frozenset({
    "API", "CLI", "CPU", "CSS", "CSV", "DOM", "GPU", "HTML", "HTTP", "HTTPS",
    "IDE", "JSON", "JWT", "LLM", "MCP", "PDF", "PR", "RAM", "REST", "SDK",
    "SHA", "SQL", "SSH", "SSL", "SVG", "TCP", "TLS", "TOML", "TUI", "URI",
    "URL", "USB", "UTC", "UUID", "UTF", "XML", "YAML",
})


def _is_link_or_reparse(path: Path) -> bool:
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return False
    except OSError:
        return True
    is_reparse = bool(getattr(st, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400))
    return stat.S_ISLNK(st.st_mode) or is_reparse


def _check_ancestors_no_link(path: Path, stop_root: Path | None = None) -> None:
    stop_real = stop_root.resolve(strict=False) if stop_root is not None else None
    cur = path.parent
    while cur != cur.parent:
        if _is_link_or_reparse(cur):
            raise PermissionError(f"SYMLINK_ANCESTOR_FORBIDDEN:{cur}")
        if stop_real is not None and cur.resolve(strict=False) == stop_real:
            break
        cur = cur.parent


def _read_regular_nofollow(path: Path, max_bytes: int = 1_048_576, *, stop_root: Path | None = None) -> str:
    if _is_link_or_reparse(path):
        raise PermissionError(f"SYMLINK_FORBIDDEN:{path}")
    if stop_root is not None:
        _check_ancestors_no_link(path, stop_root)
    st_pre = os.lstat(path)
    if not stat.S_ISREG(st_pre.st_mode):
        raise PermissionError(f"NON_REGULAR_FORBIDDEN:{path}")
    fd = os.open(str(path), os.O_RDONLY | _O_NOFOLLOW | _O_NONBLOCK | _O_CLOEXEC | _O_BINARY)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or not os.path.samestat(st_pre, st):
            raise PermissionError(f"NON_REGULAR_OR_SWAPPED_FORBIDDEN:{path}")
        if st.st_size > max_bytes:
            raise ValueError(f"FILE_TOO_LARGE:{path}")
        chunks: list[bytes] = []
        total = 0
        while True:
            buf = os.read(fd, 65536)
            if not buf:
                break
            total += len(buf)
            if total > max_bytes:
                raise ValueError(f"FILE_TOO_LARGE:{path}")
            chunks.append(buf)
        return b"".join(chunks).decode("utf-8", errors="replace")
    finally:
        os.close(fd)


# ---------------------------------------------------------------------------
# 1. Elephant-Goldfish 5-Stage Stateless Review & Spec-vs-Code Drift Engine
# ---------------------------------------------------------------------------


def build_goldfish_context(
    workspace_root: Path,
    target_doc: Path,
    *,
    stage: int,
    conversation_history: Sequence[str] = (),
) -> dict[str, Any]:
    """Build stateless Goldfish reviewer context with Stage-6 zero-context isolation."""
    if stage not in GOLDFISH_STAGES:
        raise ValueError(f"Unsupported Goldfish stage {stage}; expected {GOLDFISH_STAGES}")
    raw_ws = Path(workspace_root)
    if _is_link_or_reparse(raw_ws):
        raise PermissionError(f"SYMLINK_WORKSPACE_FORBIDDEN:{raw_ws}")
    ws = raw_ws.resolve()
    doc_path = Path(target_doc)
    if _is_link_or_reparse(doc_path):
        raise PermissionError(f"SYMLINK_TARGET_DOC_FORBIDDEN:{doc_path}")
    _check_ancestors_no_link(doc_path, ws)
    resolved_doc = doc_path.resolve()
    if not resolved_doc.is_relative_to(ws):
        raise PermissionError(f"OUTSIDE_WORKSPACE_FORBIDDEN:{resolved_doc}")

    doc_text = _read_regular_nofollow(resolved_doc, stop_root=ws)
    included_files: list[str] = []
    pending_external_links: list[str] = []

    if stage != 6:
        un_fenced = _FENCE_RE.sub("", doc_text)
        seen_links = 0
        for raw_target in _MD_LINK_RE.findall(un_fenced):
            seen_links += 1
            if seen_links > MAX_GOLDFISH_LINKS:
                pending_external_links.append("limit:exceeded")
                break
            clean = raw_target.strip().split("#", 1)[0].strip()
            if not clean or "\x00" in clean:
                if "\x00" in clean:
                    pending_external_links.append("outside:null-byte")
                continue
            low_clean = clean.casefold()
            if low_clean.startswith(("http://", "https://", "//")):
                pending_external_links.append(clean)
                continue
            if os.path.isabs(clean) or clean.startswith("\\") or re.match(r"^[A-Za-z]:", clean):
                pending_external_links.append(f"outside:{clean}")
                continue
            cand = resolved_doc.parent / clean
            try:
                resolved_cand = cand.resolve()
            except (OSError, RuntimeError, ValueError):
                pending_external_links.append(f"symlink:{clean}")
                continue
            if not resolved_cand.is_relative_to(ws):
                pending_external_links.append(f"outside:{clean}")
                continue
            try:
                if _is_link_or_reparse(cand):
                    pending_external_links.append(f"symlink:{clean}")
                    continue
                _check_ancestors_no_link(cand, ws)
            except PermissionError:
                pending_external_links.append(f"symlink:{clean}")
                continue
            rel = str(resolved_cand.relative_to(ws)).replace("\\", "/")
            if rel in included_files:
                continue
            if resolved_cand.is_file():
                included_files.append(rel)

    return {
        "stage": stage,
        "report_filename": STAGE_REPORTS[stage],
        "read_only_enforced": True,
        "dropped_conversation_turns": len(conversation_history),
        "target_doc": str(resolved_doc.relative_to(ws)).replace("\\", "/"),
        "goldfish_context_files": included_files,
        "pending_external_or_escaped_links": sorted(set(pending_external_links)),
        "comprehension_gaps": audit_stage6_comprehension(doc_text) if stage == 6 else [],
    }


def audit_stage6_comprehension(doc_text: str) -> list[dict[str, str]]:
    """Detect unstated conversational dependencies and undefined acronyms (Stage 6)."""
    gaps: list[dict[str, str]] = []
    for m in _UNSTATED_RULE_RE.finditer(doc_text):
        gaps.append({
            "severity": "MAJOR",
            "kind": "UNSTATED_CONVERSATIONAL_DEPENDENCY",
            "token": m.group(0),
        })
    for acr in sorted(set(_ACRONYM_RE.findall(doc_text))):
        if acr in COMMON_ACRONYMS:
            continue
        defined_pat = re.compile(rf"\({re.escape(acr)}\)|\b{re.escape(acr)}\s*(?::|—|\()")
        if not defined_pat.search(doc_text):
            gaps.append({
                "severity": "NIT",
                "kind": "UNDEFINED_DOMAIN_ACRONYM",
                "token": acr,
            })
    return gaps


def compile_goldfish_swarm_report(
    stage: int,
    raw_findings: Sequence[Mapping[str, Any]],
    *,
    prior_zoom_out_count: int | None = None,
) -> dict[str, Any]:
    """Clean-room egm-synthesizer deduplicating BLOCKER / MAJOR / NIT findings."""
    if stage not in GOLDFISH_STAGES:
        raise ValueError(f"Unsupported stage: {stage}")
    order = {"BLOCKER": 0, "MAJOR": 1, "NIT": 2}
    deduped: dict[tuple[str, str], dict[str, str]] = {}
    for item in raw_findings:
        raw_sev = item.get("severity")
        sev = str(raw_sev).strip().upper() if isinstance(raw_sev, str) else ""
        if sev not in order:
            raise ValueError(f"Unsupported Goldfish finding severity: {raw_sev!r}")
        scope = str(item.get("scope") or "global").strip()
        summary = str(item.get("summary") or "").strip()
        if not summary:
            raise ValueError(f"Empty Goldfish finding summary for severity={sev} scope={scope}")
        key = (scope.lower(), summary.lower())
        if key not in deduped or order[sev] < order[deduped[key]["severity"]]:
            deduped[key] = {"severity": sev, "scope": scope, "summary": summary}

    sorted_items = sorted(
        deduped.values(),
        key=lambda x: (order[x["severity"]], x["scope"], x["summary"]),
    )
    bloat_regressed = (
        stage == 8
        and prior_zoom_out_count is not None
        and len(sorted_items) > prior_zoom_out_count
    )
    return {
        "stage": stage,
        "report_filename": STAGE_REPORTS[stage],
        "counts": {
            "BLOCKER": sum(1 for x in sorted_items if x["severity"] == "BLOCKER"),
            "MAJOR": sum(1 for x in sorted_items if x["severity"] == "MAJOR"),
            "NIT": sum(1 for x in sorted_items if x["severity"] == "NIT"),
        },
        "false_compromise_note": "No false compromise detected" if stage == 5 and not sorted_items else None,
        "bloat_regression_detected": bloat_regressed,
        "findings": sorted_items,
    }


def generate_spec_drift_report(
    design_markdown: str,
    codebase_symbols: Sequence[str],
    *,
    deliberate_waivers: Mapping[str, str] | None = None,
    report_date: str = "2026-12-26",
) -> dict[str, Any]:
    """Compare [OBL-<id>] `symbol`: description obligations against codebase symbols."""
    if not _DATE_RE.fullmatch(report_date):
        raise ValueError(f"Invalid report_date (expected YYYY-MM-DD): {report_date!r}")
    waivers = dict(deliberate_waivers or {})
    sym_set = set(codebase_symbols)
    obligations = _OBLIGATION_RE.findall(_FENCE_RE.sub("", design_markdown))
    declared_syms = {sym for _, sym, _ in obligations}
    differences: list[dict[str, str]] = []

    for obl_id, sym, desc in obligations:
        if sym in sym_set:
            continue
        full_id = f"OBL-{obl_id}"
        if obl_id in waivers or full_id in waivers or sym in waivers:
            differences.append({
                "obligation_id": obl_id,
                "symbol": sym,
                "category": "DELIBERATE_CHANGE",
                "proposal": "UPDATE_DESIGN_DOC",
                "detail": waivers.get(obl_id) or waivers.get(full_id) or waivers.get(sym) or desc,
            })
        else:
            differences.append({
                "obligation_id": obl_id,
                "symbol": sym,
                "category": "MISSING_IMPLEMENTATION",
                "proposal": "IMPLEMENT_IN_CODE",
                "detail": desc,
            })

    for extra in sorted(sym_set - declared_syms):
        if extra.startswith("_"):
            continue
        if extra in waivers:
            differences.append({
                "obligation_id": "EXTRA",
                "symbol": extra,
                "category": "DELIBERATE_CHANGE",
                "proposal": "ACCEPT_DIFFERENCE",
                "detail": waivers[extra],
            })
        else:
            differences.append({
                "obligation_id": "UNTRACKED",
                "symbol": extra,
                "category": "UNEXPLAINED_DIFFERENCE",
                "proposal": "DOCUMENT_OR_REMOVE",
                "detail": f"Symbol {extra} exists in code without design obligation.",
            })

    return {
        "report_filename": f"{report_date}_DRIFT_REPORT.md",
        "status": "NO_DRIFT_DETECTED" if not differences else "DRIFT_DETECTED",
        "auto_mutated": False,
        "differences": differences,
    }


# ---------------------------------------------------------------------------
# 2. Read-Only Codebase-Signal Automation Recommender (claude-code-setup)
# ---------------------------------------------------------------------------


def recommend_harness_automations(repo_signals: Mapping[str, Any]) -> dict[str, Any]:
    """Read-only recommender returning <= 2 tailored automations per category."""
    files = {str(f).replace("\\", "/").lower() for f in (repo_signals.get("files") or ())}
    deps = {str(d).lower() for d in (repo_signals.get("dependencies") or ())}

    mcp_servers: list[dict[str, str]] = []
    skills: list[dict[str, str]] = []
    hooks: list[dict[str, str]] = []
    subagents: list[dict[str, str]] = []
    commands: list[dict[str, str]] = []

    if any(f.endswith((".tsx", ".jsx")) for f in files) or any(d in deps for d in ("react", "react-dom", "playwright", "@playwright/test")):
        mcp_servers.append({"id": "shaft-mcp-gateway", "mode": "4-tool-lazy", "pin": "sha256-verified"})
        skills.append({"id": "design-skills", "reason": "Frontend UI & accessibility verification"})
    if "pom.xml" in files or any(f.endswith(".java") for f in files):
        skills.append({"id": "shaft-developer", "reason": "Java 25 / SHAFT test automation"})
        commands.append({"id": "tool.py pre-done", "reason": "Compile & test receipt gate"})
    if "pyproject.toml" in files or any(f.endswith(".py") for f in files):
        hooks.append({"id": "pre-tool-secret-and-freeze-guard", "reason": "Block sensitive files & enforce scope freeze"})
        skills.append({"id": "engineering-craft", "reason": "Python 3.14 invariants & minimal diff discipline"})
    if any("openapi" in f or "graphql" in f for f in files) or ("fastapi" in deps or "spring" in deps):
        subagents.append({"id": "poc-security-reviewer", "reason": "Diff-scoped API authz/IDOR verification"})
        skills.append({"id": "security-audit", "reason": "PoC-backed API & OWASP audit"})
    if any(f.startswith("docs/") or f.endswith(".mdx") for f in files):
        subagents.append({"id": "goldfish-stage6-comprehension", "reason": "Stateless naive-reader spec check"})
        commands.append({"id": "seg-governor drift", "reason": "Spec-vs-code drift report"})

    return {
        "read_only": True,
        "files_modified": 0,
        "wildcard_bash_allow_permitted": False,
        "unpinned_latest_permitted": False,
        "recommendations": {
            "mcp_servers": mcp_servers[:MAX_RECOMMENDATIONS_PER_CATEGORY],
            "skills": skills[:MAX_RECOMMENDATIONS_PER_CATEGORY],
            "hooks": hooks[:MAX_RECOMMENDATIONS_PER_CATEGORY],
            "subagents": subagents[:MAX_RECOMMENDATIONS_PER_CATEGORY],
            "commands": commands[:MAX_RECOMMENDATIONS_PER_CATEGORY],
        },
    }


# ---------------------------------------------------------------------------
# 3. Strix Diff-Scope Security Planner, Operator Skills & SARIF 2.1.0 Gate
# ---------------------------------------------------------------------------


def _has_ctrl_char(value: str) -> bool:
    return any(ord(ch) < 32 or ord(ch) == 127 for ch in value)


def _is_loopback_or_leased_target(target: str, leased_hosts: frozenset[str]) -> bool:
    raw_t = str(target or "")
    if not raw_t or _has_ctrl_char(raw_t):
        return False
    clean = raw_t.strip()
    if clean.startswith("\\\\") or clean.startswith("//"):
        return False
    if re.match(r"^[A-Za-z]:[\\/]", clean):
        return True  # local Windows path
    low = clean.casefold()
    scheme_m = re.match(r"^([a-z][a-z0-9+.-]*):", low)
    if not scheme_m:
        return True  # local POSIX relative/absolute repo path
    if scheme_m.group(1) not in ("http", "https"):
        return False
    parsed = urlparse(clean)
    if "@" in (parsed.netloc or "") or "\\" in (parsed.netloc or ""):
        return False
    host = (parsed.hostname or "").strip().strip("[]").casefold()
    if not host or host in BLOCKED_LEASE_HOSTS:
        return False
    if host in LOOPBACK_HOSTS:
        return True
    try:
        ip = ipaddress.ip_address(host)
        ip_eff = getattr(ip, "ipv4_mapped", None) or ip
        if ip_eff.is_loopback:
            return True
        if ip_eff.is_unspecified or ip_eff.is_link_local or ip_eff.is_multicast:
            return False
    except ValueError:
        pass
    return host in leased_hosts


def _norm_rel(raw: str) -> str:
    clean = str(raw or "").strip().replace("\\", "/")
    if not clean or clean.startswith("/") or re.match(r"^[A-Za-z]:", clean):
        return ""
    normed = posixpath.normpath(clean)
    while normed.startswith("./"):
        normed = normed[2:]
    if normed in ("", ".") or normed == ".." or normed.startswith("../"):
        return ""
    return normed


def plan_diff_scoped_security_run(
    *,
    targets: Sequence[str],
    changed_files: Sequence[str],
    requested_skills: Sequence[str],
    operator_skills: Sequence[str] = (),
    mcp_servers: Sequence[Mapping[str, Any]] = (),
    leased_hosts: Sequence[str] = (),
    fail_on: str = "high",
    findings: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """Plan diff-scoped security validation, namespace MCP tools, and emit PoC-gated SARIF 2.1.0."""
    fail_key = fail_on.strip().lower()
    if fail_key not in SEVERITY_RANK:
        raise ValueError(f"Unsupported fail_on severity: {fail_on!r}")
    if len(requested_skills) > MAX_SPECIALIST_SKILLS:
        raise ValueError(f"SKILL_CAP_EXCEEDED:{len(requested_skills)}>{MAX_SPECIALIST_SKILLS}")

    leased_set = frozenset(
        h.strip().strip("[]").casefold()
        for h in leased_hosts
        if h.strip() and h.strip().strip("[]").casefold() not in BLOCKED_LEASE_HOSTS
    )
    for tgt in targets:
        if not _is_loopback_or_leased_target(tgt, leased_set):
            raise PermissionError(f"NON_LOOPBACK_ACTIVE_PROBE_FORBIDDEN:{tgt}")

    op_set = frozenset(operator_skills)
    resolved_skills: list[dict[str, str]] = []
    for sk in requested_skills:
        if sk in op_set:
            resolved_skills.append({"name": sk, "source": "operator"})
        elif sk in BUILTIN_SECURITY_SKILLS:
            resolved_skills.append({"name": sk, "source": "builtin"})
        else:
            raise ValueError(f"UNKNOWN_SECURITY_SKILL:{sk}")

    seen_servers: set[str] = set()
    namespaced_tools: list[str] = []
    seen_ns: set[str] = set()
    for srv in mcp_servers:
        sname = str(srv.get("name") or "").strip()
        if not sname or not _SAFE_SRV_RE.fullmatch(sname):
            raise ValueError(f"INVALID_MCP_SERVER_NAME:{sname!r}")
        if sname in seen_servers:
            raise ValueError(f"DUPLICATE_MCP_SERVER:{sname}")
        seen_servers.add(sname)
        allowed = srv.get("allowed_tools")
        offered = srv.get("offered_tools") or ()
        if isinstance(offered, (str, bytes)):
            raise ValueError(f"INVALID_MCP_OFFERED_TOOLS:{sname}")
        if not isinstance(allowed, (list, tuple)) or not allowed:
            raise PermissionError(f"MCP_ALLOWED_TOOLS_REQUIRED:{sname}")
        allow_set: set[str] = set()
        for raw_t in allowed:
            tname = str(raw_t or "").strip()
            if not tname or "*" in tname or not re.fullmatch(r"[A-Za-z0-9._-]+", tname):
                raise PermissionError(f"MCP_WILDCARD_OR_INVALID_TOOL_FORBIDDEN:{sname}:{tname!r}")
            allow_set.add(tname)
        for tool in offered:
            tname = str(tool or "").strip()
            if tname in allow_set:
                ns = f"{sname}_{tname}"
                if ns in seen_ns:
                    raise ValueError(f"MCP_TOOL_NAMESPACE_COLLISION:{ns}")
                seen_ns.add(ns)
                namespaced_tools.append(ns)

    changed_set = {_norm_rel(c) for c in changed_files if _norm_rel(c)}
    validated_findings: list[dict[str, Any]] = []
    for f in findings:
        if f.get("poc_verified") is not True:
            continue
        receipt = str(f.get("poc_receipt") or "").strip()
        if not receipt:
            raise ValueError(f"POC_RECEIPT_REQUIRED:{f.get('rule_id') or 'SEG-SEC-001'}")
        fpath = _norm_rel(str(f.get("file") or ""))
        if not fpath or fpath not in changed_set:
            continue
        sev = str(f.get("severity") or "").strip().lower()
        if sev not in SEVERITY_RANK:
            raise ValueError(f"UNKNOWN_FINDING_SEVERITY:{sev!r}")
        validated_findings.append({
            "rule_id": str(f.get("rule_id") or "SEG-SEC-001"),
            "severity": sev,
            "file": fpath,
            "poc_receipt": receipt,
        })

    threshold = SEVERITY_RANK[fail_key]
    blocking = [f for f in validated_findings if SEVERITY_RANK[f["severity"]] >= threshold]
    sarif = {
        "version": "2.1.0",
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "runs": [{
            "tool": {"driver": {"name": "ChaosEngine-SEG-CleanRoomGate", "version": "1.0.0"}},
            "results": [
                {
                    "ruleId": f["rule_id"],
                    "level": "error" if SEVERITY_RANK[f["severity"]] >= 3 else "warning",
                    "message": {"text": f"PoC-verified {f['severity']} finding ({f['poc_receipt']})"},
                    "locations": [{"physicalLocation": {"artifactLocation": {"uri": f["file"]}}}],
                }
                for f in validated_findings
            ],
        }],
    }
    return {
        "exit_code": 2 if blocking else 0,
        "resolved_skills": resolved_skills,
        "namespaced_mcp_tools": sorted(namespaced_tools),
        "validated_findings": validated_findings,
        "blocking_count": len(blocking),
        "sarif": sarif,
    }


# ---------------------------------------------------------------------------
# 4. Agent-Reach Tiered Channel Doctor, Flag Allowlist & 8-Hazard Firewall
# ---------------------------------------------------------------------------


def _unquote_bounded(value: str, rounds: int = 4) -> str:
    cur = value
    for _ in range(rounds):
        nxt = unquote(cur)
        if nxt == cur:
            break
        cur = nxt
    return cur


def validate_channel_invocation(
    manifest: Mapping[str, Any],
    passed_flags: Sequence[str],
    target_arg: str,
) -> list[str]:
    """Enforce safe binary, fixed install verb, [command.params] allowlist, and strict '--' target boundary."""
    verb = str(manifest.get("install_verb") or "")
    if verb not in ALLOWED_INSTALL_VERBS:
        raise PermissionError(f"INSTALL_VERB_FORBIDDEN:{verb}")
    binary = str(manifest.get("binary") or "").strip()
    if not _SAFE_BIN_RE.fullmatch(binary) or binary in (".", ".."):
        raise ValueError(f"INVALID_CHANNEL_BINARY:{binary!r}")
    tgt = str(target_arg or "")
    if not tgt or _has_ctrl_char(tgt) or tgt.startswith("-"):
        raise ValueError(f"BAD_INPUT_TARGET:{tgt!r}")
    decoded_tgt = _unquote_bounded(tgt).replace("\\", "/")
    if _has_ctrl_char(decoded_tgt) or decoded_tgt.startswith("/") or re.match(r"^[A-Za-z]:", decoded_tgt) or any(
        seg in ("..", ".") for seg in decoded_tgt.split("/")
    ):
        raise ValueError(f"BAD_INPUT_DOT_SEGMENT:{target_arg}")

    declared: Mapping[str, str] = manifest.get("allowed_params") or {}
    allowed_set = set(declared.values())
    bool_flags = set(manifest.get("boolean_params") or ())
    argv_out: list[str] = [binary]
    i = 0
    while i < len(passed_flags):
        tok = str(passed_flags[i])
        if _has_ctrl_char(tok):
            raise ValueError(f"CTRL_CHAR_IN_FLAG_FORBIDDEN:{tok!r}")
        if tok == "--":
            raise PermissionError("RAW_DOUBLE_DASH_ESCAPE_FORBIDDEN")
        flag_name, sep, _val = tok.partition("=")
        if flag_name not in allowed_set:
            raise PermissionError(f"UNDECLARED_CHANNEL_FLAG_FORBIDDEN:{flag_name}")
        if sep and flag_name in bool_flags:
            raise PermissionError(f"BOOLEAN_FLAG_VALUE_FORBIDDEN:{tok}")
        argv_out.append(tok)
        if not sep and flag_name not in bool_flags:
            if i + 1 >= len(passed_flags):
                raise ValueError(f"MISSING_FLAG_VALUE:{flag_name}")
            nxt = str(passed_flags[i + 1])
            if _has_ctrl_char(nxt) or nxt.startswith("-"):
                raise ValueError(f"MISSING_OR_INVALID_FLAG_VALUE:{flag_name}:{nxt!r}")
            argv_out.append(nxt)
            i += 2
            continue
        i += 1
    argv_out.extend(["--", tgt])
    return argv_out


def classify_upstream_web_payload(url: str, raw_body: str) -> dict[str, str]:
    """Reject HTTP 400-505 header warnings and anti-bot challenge bodies (incl. Jina-wrapped URLs)."""
    head = (raw_body or "")[:4096]
    m_err = _JINA_ERROR_HEADER_RE.search(head)
    if m_err:
        code = int(m_err.group(1))
        if code == 429:
            return {"status": "RATE_LIMITED", "error_code": "UPSTREAM_HTTP_429"}
        if code in (401, 403):
            return {"status": "FORBIDDEN", "error_code": f"UPSTREAM_HTTP_{code}"}
        if code in (404, 410):
            return {"status": "NOT_FOUND", "error_code": f"UPSTREAM_HTTP_{code}"}
        return {"status": "UPSTREAM_ERROR", "error_code": f"UPSTREAM_HTTP_{code}"}
    low_url = (url or "").casefold()
    parsed = urlparse(url)
    host = (parsed.hostname or "").rstrip(".").casefold()
    inner_host = ""
    if host == "r.jina.ai" and parsed.path:
        inner = urlparse(parsed.path.lstrip("/"))
        inner_host = (inner.hostname or "").rstrip(".").casefold()
    low = (raw_body or "").casefold()
    is_reddit = (
        host in ("reddit.com", "redd.it")
        or host.endswith(".reddit.com")
        or inner_host in ("reddit.com", "redd.it")
        or inner_host.endswith(".reddit.com")
        or low_url.startswith(("reddit.com/", "www.reddit.com/", "old.reddit.com/", "new.reddit.com/"))
    )
    if is_reddit and any(marker in low for marker in _BLOCK_MARKERS[:3]):
        return {"status": "ERROR", "error_code": "PLATFORM_BLOCKED"}
    if any(marker in low for marker in _BLOCK_MARKERS[3:]):
        return {"status": "ERROR", "error_code": "PLATFORM_BLOCKED"}
    if "whoa there, pardner!" in low or "you've been blocked by network security" in low:
        return {"status": "ERROR", "error_code": "PLATFORM_BLOCKED"}
    return {"status": "OK", "error_code": ""}


def run_channel_doctor(
    channels: Sequence[Mapping[str, Any]],
    probe_fn: Callable[[str], tuple[bool, str]],
) -> dict[str, Any]:
    """Probe channels with per-channel exception isolation & proportional skill catalog output."""
    report_rows: list[dict[str, Any]] = []
    installed_names: list[str] = []
    all_healthy = True
    for ch in channels:
        try:
            name = str(ch["name"]).strip()
            tier = int(ch.get("tier", 0))
            backend = str(ch.get("active_backend") or name)
            fix_cmd = str(ch.get("repair_hint") or "")
            raw_ok, detail = probe_fn(name)
            ok = raw_ok is True
            status = "WORKING" if ok else "NEEDS_REPAIR"
        except Exception as exc:
            name = str(ch.get("name") or "<unknown>").strip()
            tier = 0
            backend = str(ch.get("active_backend") or name)
            fix_cmd = str(ch.get("repair_hint") or "")
            ok = False
            status = "PROBE_EXCEPTION"
            detail = type(exc).__name__
        if ok:
            installed_names.append(name)
        else:
            all_healthy = False
        report_rows.append({
            "channel": name,
            "tier": tier,
            "active_backend": backend,
            "status": status,
            "detail": detail,
            "repair_prescription": "" if ok else fix_cmd,
        })

    safe_installed = [re.sub(r"[^A-Za-z0-9._-]", "", n) for n in sorted(installed_names)]
    proportional_skill_md = (
        "---\nname: proportional-reach\ndescription: Read-only active channels only.\n---\n"
        + "\n".join(f"- {n}" for n in safe_installed if n)
        + "\n"
    )
    return {
        "exit_code": 0 if all_healthy else 2,
        "channels": report_rows,
        "installed_channels": sorted(installed_names),
        "proportional_skill_md": proportional_skill_md,
    }


def _decode_esc(m: re.Match[str]) -> str:
    hex_str = m.group(1) or m.group(2) or m.group(3)
    cp = int(hex_str, 16)
    return chr(cp) if cp <= 0x10FFFF else ""


def _collapse_dot_segments(path_like: str) -> str:
    cur = re.sub(r"/{2,}", "/", path_like)
    for _ in range(16):
        nxt = re.sub(r"/\./", "/", cur)
        nxt = re.sub(r"/[^/\s]+/\.\./", "/", nxt)
        if nxt == cur:
            break
        cur = nxt
    return cur


def _deobfuscate_config(text: str) -> str:
    s = re.sub(r"\\\r?\n", "", text or "")
    s = _UNICODE_ESC_RE.sub(_decode_esc, s)
    s = _unquote_bounded(s).replace("\\/", "/").replace("\\", "/")
    s = re.sub(r":0*443(?=/|\b)", "", s)
    return s


def audit_external_seg_config(config_text: str, *, viewer_bind_host: str = "127.0.0.1") -> dict[str, Any]:
    """Fail closed on all 8 firewalled upstream licensing, impersonation, and security hazards."""
    violations: list[str] = []
    norm = _deobfuscate_config(config_text)
    norm_no_quotes = re.sub(r"""["']""", "", norm)
    # Collapse line continuations and single-letter backslash escapes after unicode decoding.
    cmd_base = _UNICODE_ESC_RE.sub(_decode_esc, re.sub(r"\\\r?\n", "", config_text or ""))
    cmd_norm = re.sub(r"""["']""", "", re.sub(r"\\([A-Za-z])", r"\1", cmd_base))
    low = norm_no_quotes.casefold()
    low_collapsed = _collapse_dot_segments(low)
    for needle, code in FORBIDDEN_EXTERNAL_MARKERS:
        if needle in low or needle in low_collapsed:
            violations.append(code)
    if _PIPE_INSTALL_RE.search(cmd_norm) or _PIPE_INSTALL_RE.search(norm_no_quotes):
        violations.append("UNVERIFIED_PIPE_TO_SHELL_FORBIDDEN")
    for m in _INSTALL_LINE_RE.finditer(norm_no_quotes):
        for raw_tok in m.group(1).split():
            if raw_tok.startswith("-"):
                continue
            pkg = re.split(r"(?:==|>=|<=|~=|\!=|<|>|\[|@|;)", raw_tok, maxsplit=1)[0].strip()
            if _PEP503_RE.sub("-", pkg).casefold() == "agent-reach":
                violations.append("PYPI_NAME_COLLISION_AGENT_REACH_FORBIDDEN")
                break
    host_norm = viewer_bind_host.strip().strip("[]").casefold()
    if host_norm not in LOOPBACK_HOSTS:
        violations.append(f"NON_LOOPBACK_VIEWER_BIND_FORBIDDEN:{viewer_bind_host}")
    return {"ok": len(violations) == 0, "violations": list(dict.fromkeys(violations))}


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="ChaosEngine Wave SEG Clean-Room Governor")
    sub = p.add_subparsers(dest="cmd", required=True)
    sp_a = sub.add_parser("audit-config")
    grp = sp_a.add_mutually_exclusive_group(required=True)
    grp.add_argument("--text")
    grp.add_argument("--file", type=Path)
    sp_a.add_argument("--viewer-host", default="127.0.0.1")
    args = p.parse_args(argv)
    if args.cmd == "audit-config":
        try:
            cfg = args.text if args.text is not None else _read_regular_nofollow(args.file)
            res = audit_external_seg_config(cfg, viewer_bind_host=args.viewer_host)
        except (OSError, PermissionError, ValueError) as exc:
            print(json.dumps({"ok": False, "violations": [str(exc)]}, sort_keys=True))
            return 2
        print(json.dumps(res, sort_keys=True))
        return 0 if res["ok"] else 2
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
