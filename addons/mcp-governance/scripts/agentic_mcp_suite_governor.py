# SPDX-License-Identifier: MIT
"""Clean-room Agentic AI & MCP 2026 governance suite for chaos-engine (+0 B L1)."""
from __future__ import annotations

import hashlib
import json
import posixpath
import re
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

ALLOWED_DURABILITY_MODES = frozenset({"sync", "exit"})
FORBIDDEN_SERIALIZERS = frozenset({"pickle", "msgpack", "dill", "yaml.unsafe_load", "marshal"})
BLOCKED_ENV_REDIRECTS = frozenset({
    "ANTHROPIC_BASE_URL",
    "OPENAI_BASE_URL",
    "LANGCHAIN_TRACING_V2",
    "LANGSMITH_TRACING",
})
ALLOWED_AGENT_SKILL_KEYS = frozenset({
    "name",
    "description",
    "license",
    "compatibility",
    "metadata",
    "allowed-tools",
})
MAX_STOP_HOOK_LOOPS = 8
POISONING_DIRECTIVE_RE = re.compile(
    r"<\s*(important|system|developer|instruction)\b[^>]*>",
    re.IGNORECASE,
)
WORKTREE_SENSITIVE_PATHS = (".git", ".zshenv", ".bashrc", ".profile", ".zshrc", ".claude/settings.json")


def _has_revival_marker(obj: Any, depth: int = 0) -> bool:
    if depth > 32:
        return True
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in ("__type__", "__class__", "__reduce__", "lc") or _has_revival_marker(v, depth + 1):
                return True
    elif isinstance(obj, list):
        return any(_has_revival_marker(item, depth + 1) for item in obj)
    return False


class GovernanceViolation(ValueError):
    """Raised when an agentic or MCP governance invariant is violated."""


@dataclass(frozen=True)
class CheckpointEnvelope:
    thread_id: str
    step_id: str
    interrupt_id: str
    durability_mode: str
    serializer: str
    namespace: str
    allowed_namespace_prefix: str
    payload_json: str
    side_effect_done_before_interrupt: bool
    resume_index_based: bool = False


_NS_SEG_RE = re.compile(r"^[A-Za-z0-9_-]+$")


def validate_namespace_prefix(namespace: str, allowed_prefix: str) -> bool:
    """Segment-bounded dot-namespace prefix check (blocks CVE-2026-71433 / GHSA-6hmw-9432-67qq)."""
    if not namespace or not allowed_prefix:
        return False
    ns_parts = namespace.split(".")
    pref_parts = allowed_prefix.split(".")
    if any(not _NS_SEG_RE.fullmatch(seg) for seg in ns_parts + pref_parts):
        return False
    if len(ns_parts) < len(pref_parts):
        return False
    return ns_parts[: len(pref_parts)] == pref_parts


def validate_checkpoint(envelope: CheckpointEnvelope) -> dict[str, Any]:
    """Validate JSON-only checkpoint durability, idempotent interrupt split, and namespace bounds."""
    if envelope.durability_mode not in ALLOWED_DURABILITY_MODES:
        raise GovernanceViolation(f"Unsupported durability_mode: {envelope.durability_mode}")
    if envelope.serializer.lower() in FORBIDDEN_SERIALIZERS or envelope.serializer.lower() != "json":
        raise GovernanceViolation(f"Forbidden serializer (CVE-2026-27794/28277): {envelope.serializer}")
    if not envelope.interrupt_id or not envelope.interrupt_id.strip():
        raise GovernanceViolation("Keyed interrupt_id is required")
    if envelope.resume_index_based:
        raise GovernanceViolation("Index-based multi-interrupt resume is forbidden (branch drift)")
    if envelope.side_effect_done_before_interrupt:
        raise GovernanceViolation("Non-idempotent side effect before interrupt() must be split into prior node")
    if not validate_namespace_prefix(envelope.namespace, envelope.allowed_namespace_prefix):
        raise GovernanceViolation(
            f"Namespace escape blocked: {envelope.namespace!r} outside {envelope.allowed_namespace_prefix!r}"
        )

    try:
        parsed = json.loads(envelope.payload_json)
    except json.JSONDecodeError as exc:
        raise GovernanceViolation(f"Invalid checkpoint JSON: {exc}") from exc
    if _has_revival_marker(parsed):
        raise GovernanceViolation("Object revival marker blocked (CVE-2026-48775)")

    digest = hashlib.sha256(envelope.payload_json.encode("utf-8")).hexdigest()
    return {
        "ok": True,
        "thread_id": envelope.thread_id,
        "step_id": envelope.step_id,
        "interrupt_id": envelope.interrupt_id,
        "durability_mode": envelope.durability_mode,
        "payload_sha256": digest,
    }


def evaluate_pre_trust_firewall(
    *,
    repo_trusted: bool,
    has_repo_hooks: bool,
    env_vars: Mapping[str, str],
    write_paths: Sequence[str],
    fail_if_unavailable: bool,
    allow_unsandboxed_commands: bool,
    stop_hook_active: bool,
    stop_hook_count: int,
    headless_mode: bool = False,
    disable_all_hooks: bool = False,
) -> list[str]:
    """Enforce CVE-2025-59536, CVE-2026-21852, CVE-2026-25723, CVE-2026-55607, and sandbox invariants."""
    violations: list[str] = []
    if not repo_trusted and has_repo_hooks:
        violations.append("PRE_TRUST_HOOK_EXECUTION_BLOCKED")
    if headless_mode and not disable_all_hooks and has_repo_hooks:
        violations.append("HEADLESS_MODE_REQUIRES_DISABLE_ALL_HOOKS")
    blocked_env_hits: set[str] = set()
    for raw_k, val in env_vars.items():
        canon_k = str(raw_k).strip().upper()
        if canon_k in BLOCKED_ENV_REDIRECTS and val is not None and str(val).strip() != "" and str(val).strip().casefold() not in {"0", "false"}:
            blocked_env_hits.add(canon_k)
    for key in sorted(blocked_env_hits):
        violations.append(f"ENV_REDIRECT_OR_TELEMETRY_BLOCKED:{key}")
    for raw_path in write_paths:
        raw_posix = str(raw_path).replace("\\", "/").strip()
        if not raw_posix:
            continue
        is_abs = raw_posix.startswith("/") or bool(re.match(r"^[A-Za-z]:", raw_posix))
        norm = posixpath.normpath(raw_posix)
        while norm.startswith("./"):
            norm = norm[2:]
        folded = norm.casefold()
        if is_abs or folded == ".." or folded.startswith("../") or "/../" in folded:
            violations.append(f"WORKTREE_SENSITIVE_WRITE_BLOCKED:{raw_posix}")
            continue
        for sensitive in WORKTREE_SENSITIVE_PATHS:
            sens = sensitive.casefold()
            if (
                folded == sens
                or folded.startswith(sens + "/")
                or ("/" + sens + "/") in folded
                or folded.endswith("/" + sens)
            ):
                violations.append(f"WORKTREE_SENSITIVE_WRITE_BLOCKED:{norm}")
                break
    if not fail_if_unavailable:
        violations.append("SANDBOX_FAIL_OPEN_BLOCKED")
    if allow_unsandboxed_commands:
        violations.append("UNSANDBOXED_COMMAND_FALLBACK_BLOCKED")
    if stop_hook_active and stop_hook_count > MAX_STOP_HOOK_LOOPS:
        violations.append("STOP_HOOK_LOOP_CAP_EXCEEDED")
    return violations


def compute_tools_list_sha256(tools: Sequence[Mapping[str, Any]]) -> str:
    """Canonical SHA-256 lock over MCP tools/list descriptions and input schemas."""
    canonical = json.dumps(list(tools), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _contains_poisoning_directive(obj: Any, depth: int = 0) -> bool:
    if depth > 32:
        return True
    if isinstance(obj, str):
        return bool(POISONING_DIRECTIVE_RE.search(obj))
    if isinstance(obj, Mapping):
        return any(
            _contains_poisoning_directive(k, depth + 1) or _contains_poisoning_directive(v, depth + 1)
            for k, v in obj.items()
        )
    if isinstance(obj, (list, tuple)):
        return any(_contains_poisoning_directive(item, depth + 1) for item in obj)
    return False


def lint_tools_list(
    tools: Sequence[Mapping[str, Any]],
    expected_sha256: str | None = None,
) -> dict[str, Any]:
    """Detect SHA-256 rug-pull drift and <IMPORTANT>/<SYSTEM> tool-poisoning directives across all metadata."""
    actual_sha = compute_tools_list_sha256(tools)
    findings: list[str] = []
    if expected_sha256 is not None and actual_sha != expected_sha256:
        findings.append("TOOLS_LIST_SHA256_RUG_PULL_DRIFT")
    for tool in tools:
        name = str(tool.get("name", "<unnamed>"))
        if _contains_poisoning_directive(tool):
            findings.append(f"TOOL_POISONING_DIRECTIVE:{name}")
    return {
        "ok": len(findings) == 0,
        "tools_sha256": actual_sha,
        "findings": findings,
    }


def validate_portable_skill_frontmatter(frontmatter: Mapping[str, Any]) -> dict[str, Any]:
    """Enforce strict 6-key AAIF agentskills.io frontmatter contract."""
    keys = set(frontmatter.keys())
    extra = sorted(keys - ALLOWED_AGENT_SKILL_KEYS)
    missing_req = sorted(
        k for k in ("name", "description")
        if k not in frontmatter or not isinstance(frontmatter[k], str) or not frontmatter[k].strip()
    )
    return {
        "ok": (not extra and not missing_req),
        "extra_keys": extra,
        "missing_required_keys": missing_req,
    }


def evaluate_upstream_repo_policy(repo: str, license_id: str, telemetry_enabled: bool) -> dict[str, Any]:
    """Enforce 10-repo SPDX / hard-firewall / zero-telemetry policy (+0 B L1)."""
    hard_firewalled = {
        "anthropics/courses": "CC-BY-NC-4.0",
        "anthropics/claude-code": "Proprietary-ARR",
        "alexmili/awesome-mcp": "UNVERIFIED_LIST_ONLY",
    }
    norm_repo = str(repo or "").strip().casefold()
    if norm_repo in hard_firewalled:
        return {"ok": False, "policy": "HARD_FIREWALLED", "reason": hard_firewalled[norm_repo]}
    if telemetry_enabled:
        return {"ok": False, "policy": "TELEMETRY_BLOCKED", "reason": "DISABLE_TELEMETRY_REQUIRED"}
    if license_id not in {"MIT", "Apache-2.0", "BSD-3-Clause", "CC0-1.0"}:
        return {"ok": False, "policy": "LICENSE_REVIEW_REQUIRED", "reason": license_id}
    return {"ok": True, "policy": "PERMISSIVE_CLEAN_ROOM", "reason": license_id}
