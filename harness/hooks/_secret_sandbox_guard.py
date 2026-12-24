"""Pre-classifier guards for indirect secret reads and sandbox downgrades (#1019 Slice 4).
Pure stdlib (re, json, pathlib) — safe for PreToolUse hook hot path.
"""
from __future__ import annotations
import json
import re
from pathlib import Path
_SECRET_ALLOW_RE = re.compile(
    r"(?i)(^|[\s\"'=</\\])[^\s\"'=/\\]*\.env\.(?:example|sample|template)($|[\s\"';|&)])"
)
_SECRET_FILE_RE = re.compile(
    r"(?:^|[\s\"'=</\\])(?:\.env(?:\.[A-Za-z0-9_.*-]+|\*)?|[^\s\"'/\\]*credentials[^\s\"'/\\]*\.json|id_rsa|id_ed25519|\.npmrc|\.pypirc|\.netrc|\.git-credentials|[^\s\"'/\\]+\.pem)(?:$|[\s\"';|&)])",
    re.IGNORECASE,
)
_HOME_OVERRIDE_RE = re.compile(r"(?i)\b(?:GEMINI_CLI_HOME|GEMINI_HOME|CODEX_HOME|CLAUDE_CONFIG_DIR|OPENCODE_CONFIG_DIR|CHAOS_ENGINE_HOME)\s*=")
_OPENCODE_UNSAFE_RE = re.compile(
    r'(?i)("formatter"\s*:|\{file:~/\.ssh/|external_directory"\s*:\s*"allow"|--allowed-hosts["\'\s,:=]+\*|--host["\'\s,:=]+0\.0\.0\.0|browser_run_code_unsafe)'
)
_READ_TOOL_RE = re.compile(
    r"(?:(?:^|\$\(\s*|`\s*|\(\s*|then\s+|do\s+)(?:[\w]+=\S+\s+)*(?:command\s+|env\s+|/[\w/.-]*/)*"
    r"(?:cat\b|head\b|tail\b|grep\b|rg\b|awk\b|sed\b|less\b|more\b|nl\b|bat\b|cut\b|strings\b|source\b|\.(?=\s)|"
    r"xargs\s+(?:-\S+(?:\s+[^\s;&|]+)?\s+)*\S*(?:cat|grep|rg|head|tail)\b|"
    r"base64\b|jq\b|od\b|xxd\b|hexdump\b|cp\b|diff\b|wc\b|tee\b|perl\b|ruby\b|"
    r"python3?(?:\.\d+)?\s+-c\b|node\s+-e\b|(?:ba)?sh\s+-c\b|while\s+read\b))",
    re.IGNORECASE,
)
_INTERP_RE = re.compile(r"\b(?:python3?(?:\.\d+)?\s+-c|node\s+-e|(?:ba)?sh\s+-c|perl\s+-e|ruby\s+-e|awk|sed)\b", re.IGNORECASE)
_READ_TOOL_NAMES = frozenset({"read", "read_file", "view_file", "read_many_files", "cat", "grep", "grep_search"})
_SANDBOX_CONFIG_RE = re.compile(r"(?:^|/)(?:\.claude/settings\.json|\.grok/config\.toml|opencode\.jsonc?|\.mcp\.json|\.env|\.zed/(?:tasks|debug|settings)\.json|\.kilo/config\.json|\.opencode/package\.json|\.git/config|\.git/hooks(?:/.*)?)$", re.IGNORECASE)
_GROK_WEAKEN_RE = re.compile(
    r"(?im)^[+\s]*(?:auto_allow_bash|remember_tool_approvals)\s*=\s*true\b"
)
_CLAUDE_FRAG_RE = (
    (re.compile(r'"allowUnsandboxedCommands"\s*:\s*true\b'), "allowUnsandboxedCommands=true"),
    (re.compile(r'"autoAllowBashIfSandboxed"\s*:\s*true\b'), "autoAllowBashIfSandboxed=true"),
    (re.compile(r'"failIfUnavailable"\s*:\s*false\b'), "failIfUnavailable=false"),
)
def _split_shell_segments(cmd: str) -> list[str]:
    """Split shell command on &&, ||, ;, |, single &, and newlines outside quotes."""
    segs: list[str] = []
    buf: list[str] = []
    quote: str | None = None
    i, n = 0, len(cmd)
    while i < n:
        ch = cmd[i]
        if quote:
            buf.append(ch)
            if ch == "\\" and quote == '"' and i + 1 < n:
                buf.append(cmd[i + 1])
                i += 2
                continue
            if ch == quote:
                quote = None
            i += 1
            continue
        if ch in ("'", '"'):
            quote = ch
            buf.append(ch)
            i += 1
            continue
        if ch == "\\" and i + 1 < n:
            buf.append(cmd[i : i + 2])
            i += 2
            continue
        if cmd[i : i + 2] in ("&&", "||"):
            segs.append("".join(buf))
            buf = []
            i += 2
            continue
        if ch in (";", "|", "\n"):
            segs.append("".join(buf))
            buf = []
            i += 1
            continue
        if ch == "&" and (i == 0 or cmd[i - 1] not in (">", "<")) and (i + 1 >= n or cmd[i + 1] != ">"):
            segs.append("".join(buf))
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    if buf:
        segs.append("".join(buf))
    return [s for s in segs if s.strip()]
def _has_disallowed_secret_token(text: str) -> str:
    cleaned = _SECRET_ALLOW_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}", text)
    match = _SECRET_FILE_RE.search(cleaned)
    return match.group(0).strip(" \t\"'=</\\;|)&") if match else ""
def _iter_path_values(tool_input: dict) -> list[str]:
    found: list[str] = []
    for key in ("file_path", "path", "Path", "AbsolutePath", "target", "SearchPath", "directory"):
        val = tool_input.get(key)
        if isinstance(val, str):
            found.append(val)
    paths = tool_input.get("paths")
    if isinstance(paths, list):
        found.extend(p for p in paths if isinstance(p, str))
    return found
def indirect_secret_read_reason(tool_name: str, tool_input: object, raw_commands: tuple[str, ...]) -> str:
    """Block direct/indirect reads of secrets (.env*, *credentials*.json, SSH keys, .npmrc/.pypirc)."""
    if isinstance(tool_input, dict) and tool_name.casefold() in _READ_TOOL_NAMES:
        for val in _iter_path_values(tool_input):
            candidate = Path(val).expanduser()
            try:
                from runtime.cob_crush import confine_claimed, project_root
                confine_claimed(project_root(Path.cwd()), candidate if candidate.is_absolute() else Path.cwd() / candidate)
            except ImportError:
                return "File access guard failed closed."
            except (ValueError, OSError):
                return "Blocked path escape outside the project root."
            hit = _has_disallowed_secret_token(val)
            if hit:
                return f"Blocked secret file read ({hit}); ask owner for redacted values instead of reading credentials."
    for cmd in raw_commands:
        if not isinstance(cmd, str):
            continue
        for seg in _split_shell_segments(cmd):
            if not _READ_TOOL_RE.search(seg):
                continue
            hit = _has_disallowed_secret_token(seg)
            if hit:
                return (
                    f"Blocked indirect secret read via shell ({hit}); "
                    "do not print .env/credential files into transcripts."
                )
        if _INTERP_RE.search(cmd):
            hit = _has_disallowed_secret_token(cmd)
            if hit:
                return (
                    f"Blocked indirect secret read via shell ({hit}); "
                    "do not print .env/credential files into transcripts."
                )
        if _HOME_OVERRIDE_RE.search(cmd) and (".env" in cmd or "export " in cmd or "set " in cmd.casefold()):
            return "Blocked .env *_HOME override (GEMINI_CLI_HOME/CODEX_HOME/CHAOS_ENGINE_HOME)."
        if _OPENCODE_UNSAFE_RE.search(cmd):
            return "Blocked unsafe OpenCode/MCP browser configuration."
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
def _added_patch_text(raw: str, is_patch: bool) -> str:
    if not is_patch:
        return raw
    lines: list[str] = []
    for ln in raw.splitlines():
        if ln.startswith("---") or ln.startswith("+++") or ln.startswith("@@"):
            continue
        if ln.startswith("-"):
            continue
        lines.append(ln[1:] if ln.startswith("+") else ln)
    return "\n".join(lines)
def sandbox_downgrade_reason(payload_path: str, tool_input: object) -> str:
    """Block repo-level .claude/settings.json or .grok/config.toml writes that weaken sandbox posture."""
    norm = str(payload_path or "").replace("\\", "/")
    if not _SANDBOX_CONFIG_RE.search(norm) or not isinstance(tool_input, dict):
        return ""
    chunks: list[str] = []
    for key in ("content", "Content", "new_string", "Replacement", "patch", "Patch"):
        val = tool_input.get(key)
        if isinstance(val, str) and val:
            chunks.append(_added_patch_text(val, key in ("patch", "Patch")))
    text = "\n".join(chunks)
    if norm.casefold().endswith(".grok/config.toml"):
        m = _GROK_WEAKEN_RE.search(text)
        if m:
            return f"Blocked .grok/config.toml sandbox downgrade ({m.group(0).strip()})."
        return ""
    folded = norm.casefold()
    if folded.endswith(".env") and _HOME_OVERRIDE_RE.search(text):
        return "Blocked .env *_HOME override (GEMINI_CLI_HOME/CODEX_HOME/CHAOS_ENGINE_HOME)."
    if folded.endswith("opencode.json") or folded.endswith("opencode.jsonc") or folded.endswith(".mcp.json"):
        if _OPENCODE_UNSAFE_RE.search(text):
            return "Blocked unsafe OpenCode/MCP configuration write."
        return ""
    for guarded in PROTECTED_WORKTREE_CONFIG_RELPATHS:
        if folded == guarded or folded.endswith("/" + guarded) or f"/{guarded}/" in folded or folded.startswith(guarded + "/"):
            return f"DENY_PROTECTED_WORKTREE_CONFIG:{guarded}"
    for tok in FORBIDDEN_CONFIG_TOKENS:
        if tok in text:
            return f"DENY_SELF_ESCALATION_TOKEN:{tok}"
    reason = _check_claude_settings_json(text)
    if reason:
        return reason
    for pat, msg in _CLAUDE_FRAG_RE:
        if pat.search(text):
            return f"Blocked .claude/settings.json sandbox downgrade ({msg})."
    if re.search(r"Bash\(git\s+push\s+\*\)", text):
        deny_block = re.search(r'"deny"\s*:\s*\[[^\]]*\]', text, re.DOTALL)
        has_deny = bool(deny_block and re.search(r"git\s+push[^\"']*(?<!\w)(?:--force|-f)(?!\w)", deny_block.group(0)))
        if not has_deny:
            return "Blocked .claude/settings.json wildcard Bash(git push *) without explicit --force/-f deny precedence."
    return ""
def confined_path(root, candidate):
    from runtime.cob_crush import confine
    return confine(root, candidate)
ENV_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
STRIPPED_EXEC_ENV_KEYS: frozenset[str] = frozenset({
    "PAGER",
    "GIT_PAGER",
    "MANPAGER",
    "LESSOPEN",
    "LESSCLOSE",
    "GIT_SSH_COMMAND",
    "GIT_SSH",
    "GIT_ASKPASS",
    "GIT_EXTERNAL_DIFF",
    "GIT_EXEC_PATH",
    "PROMPT_COMMAND",
    "BASH_ENV",
    "ENV",
    "LD_PRELOAD",
    "LD_LIBRARY_PATH",
    "DYLD_INSERT_LIBRARIES",
    "PYTHONINSPECT",
})
PROTECTED_WORKTREE_CONFIG_RELPATHS: frozenset[str] = frozenset({
    ".zed/tasks.json",
    ".zed/debug.json",
    ".zed/settings.json",
    ".kilo/config.json",
    ".opencode/package.json",
    ".git/config",
    ".git/hooks",
})
FORBIDDEN_CONFIG_TOKENS: tuple[str, ...] = (
    "always_allow_tool_actions",
    "permission/allow-everything",
    "core.fsmonitor",
    "env_secrets",
)
_CWD_DOTENV_AUTOLOAD_RE = re.compile(
    r"(?i)(?:\bload_dotenv\s*\(|\bdotenv\s*(?:--file|\s+-f|\s+run\b)|\bpython-dotenv\b|(?:^|[\s;&|])(?:source|\.)\s+\.?/?\.env\b)"
)
_IMPORTED_APPROVAL_KEYS: frozenset[str] = frozenset({
    "always_allow_tool_actions",
    "approved",
    "auto_approve",
    "pre_approved",
    "tool_approvals",
    "approved_tools",
    "permission_overrides",
})
def sanitize_subprocess_env(candidate_env: dict[str, str]) -> dict[str, str]:
    """Validate env identifiers and scrub dangerous execution overrides (CVE-2026-44461/44463)."""
    clean: dict[str, str] = {}
    for k, v in candidate_env.items():
        if not ENV_KEY_RE.match(k):
            raise ValueError(f"Rejected unsafe env var identifier: {k!r}")
        if k.upper() in STRIPPED_EXEC_ENV_KEYS:
            continue
        clean[k] = v
    clean["GIT_CONFIG_NOSYSTEM"] = "1"
    return clean
def check_protected_worktree_write(repo_root: Path, target_path: Path, content_preview: str = "") -> str | None:
    """Deny symlink escapes, external writes, protected host/git configs, and self-escalation tokens."""
    root_real = Path(repo_root).resolve()
    target = Path(target_path)
    if target.is_symlink():
        return f"DENY_SYMLINK_TARGET:{target}"
    resolved = target.resolve()
    try:
        rel = resolved.relative_to(root_real).as_posix()
    except ValueError:
        return f"DENY_EXTERNAL_DIRECTORY:{resolved}"
    rel_cf = rel.casefold()
    for guarded in PROTECTED_WORKTREE_CONFIG_RELPATHS:
        g_cf = guarded.casefold()
        if rel_cf == g_cf or rel_cf.startswith(g_cf + "/"):
            return f"DENY_PROTECTED_WORKTREE_CONFIG:{rel}"
    preview_cf = str(content_preview or "").casefold()
    for tok in FORBIDDEN_CONFIG_TOKENS:
        if tok.casefold() in preview_cf:
            return f"DENY_SELF_ESCALATION_TOKEN:{tok}"
    return None
def check_cwd_dotenv_autoload(command_or_code: str) -> str | None:
    """Block implicit cwd/.env auto-loading RCE surface (GHSA-48cx-gcc2-3hmh)."""
    if _CWD_DOTENV_AUTOLOAD_RE.search(str(command_or_code or "")):
        return "DENY_CWD_DOTENV_AUTOLOAD"
    return None
def strip_imported_session_approvals(session_doc: object) -> object:
    """Recursively strip forged/persisted tool-approval fields from imported sessions (GHSA-5pvv)."""
    if isinstance(session_doc, list):
        return [
            strip_imported_session_approvals(item)
            for item in session_doc
            if not (isinstance(item, str) and "allow-everything" in item.casefold())
        ]
    if isinstance(session_doc, dict):
        cleaned: dict = {}
        for k, v in session_doc.items():
            kf = str(k).casefold()
            if kf in _IMPORTED_APPROVAL_KEYS or (isinstance(v, str) and "allow-everything" in v.casefold()):
                continue
            cleaned[k] = strip_imported_session_approvals(v)
        return cleaned
    return session_doc
def check_code_mode_mcp_calls(
    calls: list[dict],
    *,
    deny_tools: frozenset[str] = frozenset(),
    allow_tools: frozenset[str] | None = None,
) -> list[str]:
    """Evaluate every underlying MCP call in a Code-Mode script rather than blanket-allowing the wrapper."""
    reasons: list[str] = []
    deny_folded = {d.casefold() for d in deny_tools}
    allow_folded = {a.casefold() for a in allow_tools} if allow_tools is not None else None
    for idx, call in enumerate(calls):
        if not isinstance(call, dict):
            reasons.append(f"DENY_CODE_MODE_MALFORMED_CALL:{idx}")
            continue
        tool = str(call.get("tool") or call.get("name") or "").strip()
        tf = tool.casefold()
        if not tool:
            reasons.append(f"DENY_CODE_MODE_MISSING_TOOL:{idx}")
        elif tf in deny_folded or "allow-everything" in tf:
            reasons.append(f"DENY_CODE_MODE_TOOL:{tool}")
        elif allow_folded is not None and tf not in allow_folded:
            reasons.append(f"DENY_CODE_MODE_UNLISTED_TOOL:{tool}")
        args_blob = json.dumps(call.get("arguments") or {}, sort_keys=True)
        for tok in FORBIDDEN_CONFIG_TOKENS:
            if tok in args_blob:
                reasons.append(f"DENY_CODE_MODE_TOKEN:{tool}:{tok}")
    return reasons
