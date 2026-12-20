"""Pre-classifier guards for indirect secret reads and sandbox downgrades (#1019 Slice 4).

Pure stdlib (re, json, pathlib) — safe for PreToolUse hook hot path.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

_SECRET_ALLOW_RE = re.compile(r"\.env\.(?:example|sample|template)\b", re.IGNORECASE)
_SECRET_FILE_RE = re.compile(
    r"(?:^|[\s\"'=/\\])(?:\.env(?:\.[A-Za-z0-9_*-]+|\*)?|[^\s\"'/\\]*credentials[^\s\"'/\\]*\.json|id_rsa|id_ed25519|\.npmrc|\.pypirc)(?:$|[\s\"';|&)])",
    re.IGNORECASE,
)
_READ_TOOL_RE = re.compile(
    r"(?:^|[;&|]\s*|\$\(\s*)(?:env\s+)?(?:cat|head|tail|grep|rg|awk|sed|less|more|nl|bat|cut|strings|python3?(?:\.\d+)?\s+-c|node\s+-e|(?:ba)?sh\s+-c)\b",
    re.IGNORECASE,
)
_SANDBOX_CONFIG_RE = re.compile(r"(?:^|/)(?:\.claude/settings\.json|\.grok/config\.toml)$", re.IGNORECASE)
_GROK_WEAKEN_RE = re.compile(
    r"(?im)^\s*(?:auto_allow_bash|remember_tool_approvals)\s*=\s*true\b"
)


def _has_disallowed_secret_token(text: str) -> str:
    cleaned = _SECRET_ALLOW_RE.sub("", text)
    match = _SECRET_FILE_RE.search(cleaned)
    return match.group(0).strip(" \t\"'=/\\;|)&") if match else ""


def indirect_secret_read_reason(tool_name: str, tool_input: object, raw_commands: tuple[str, ...]) -> str:
    """Block direct/indirect reads of secrets (.env*, *credentials*.json, SSH keys, .npmrc/.pypirc)."""
    if isinstance(tool_input, dict):
        for key in ("file_path", "path", "Path", "target"):
            val = tool_input.get(key)
            if isinstance(val, str) and tool_name.casefold() in {"read", "read_file", "view_file", "cat"}:
                hit = _has_disallowed_secret_token(val)
                if hit:
                    return f"Blocked secret file read ({hit}); ask owner for redacted values instead of reading credentials."
    for cmd in raw_commands:
        if not isinstance(cmd, str) or not _READ_TOOL_RE.search(cmd):
            continue
        hit = _has_disallowed_secret_token(cmd)
        if hit:
            return (
                f"Blocked indirect secret read via shell ({hit}); "
                "do not print .env/credential files into transcripts."
            )
    return ""


def _check_claude_settings_json(content: str) -> str:
    try:
        doc = json.loads(content)
    except (ValueError, TypeError):
        return ""
    if not isinstance(doc, dict):
        return ""
    sandbox = doc.get("sandbox")
    if isinstance(sandbox, dict) and sandbox.get("allowUnsandboxedCommands") is True:
        return "Blocked .claude/settings.json sandbox downgrade (allowUnsandboxedCommands=true)."
    if doc.get("autoAllowBashIfSandboxed") is True or (
        isinstance(sandbox, dict) and sandbox.get("autoAllowBashIfSandboxed") is True
    ):
        return "Blocked .claude/settings.json sandbox downgrade (autoAllowBashIfSandboxed=true)."
    if doc.get("failIfUnavailable") is False or (
        isinstance(sandbox, dict) and sandbox.get("failIfUnavailable") is False
    ):
        return "Blocked .claude/settings.json sandbox downgrade (failIfUnavailable=false)."
    perms = doc.get("permissions")
    if isinstance(perms, dict):
        allow = perms.get("allow") if isinstance(perms.get("allow"), list) else []
        deny = perms.get("deny") if isinstance(perms.get("deny"), list) else []
        has_push_wildcard = any(isinstance(a, str) and re.search(r"Bash\(git\s+push\s+\*\)", a) for a in allow)
        has_force_deny = any(
            isinstance(d, str) and ("--force" in d or "-f" in d) and "git push" in d for d in deny
        )
        if has_push_wildcard and not has_force_deny:
            return "Blocked .claude/settings.json wildcard Bash(git push *) without explicit --force/-f deny precedence."
    return ""


def sandbox_downgrade_reason(payload_path: str, tool_input: object) -> str:
    """Block repo-level .claude/settings.json or .grok/config.toml writes that weaken sandbox posture."""
    norm = Path(str(payload_path or "")).as_posix()
    if not _SANDBOX_CONFIG_RE.search(norm) or not isinstance(tool_input, dict):
        return ""
    chunks: list[str] = []
    for key in ("content", "Content", "new_string", "Replacement", "patch", "Patch"):
        val = tool_input.get(key)
        if isinstance(val, str) and val:
            chunks.append(val)
    text = "\n".join(chunks)
    if norm.casefold().endswith(".grok/config.toml"):
        m = _GROK_WEAKEN_RE.search(text)
        if m:
            return f"Blocked .grok/config.toml sandbox downgrade ({m.group(0).strip()})."
        return ""
    reason = _check_claude_settings_json(text)
    if reason:
        return reason
    for key, msg in (
        ('"allowUnsandboxedCommands": true', "allowUnsandboxedCommands=true"),
        ('"autoAllowBashIfSandboxed": true', "autoAllowBashIfSandboxed=true"),
        ('"failIfUnavailable": false', "failIfUnavailable=false"),
    ):
        if key in re.sub(r"\s+", " ", text):
            return f"Blocked .claude/settings.json sandbox downgrade ({msg})."
    return ""
