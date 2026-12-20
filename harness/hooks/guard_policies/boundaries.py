"""Pure-stdlib PowerShell delete rewriting, .memory write firewall, and scout taint guard."""

from __future__ import annotations

import json
import re
import shlex
from collections.abc import Mapping

_G: dict = {}
_PS_DELETE_CMDS = frozenset({"remove-item", "del", "ri"})
_MEMORY_DENY = "ChaosEngine refuses a direct .memory/** write. Use tool.py memory save."
_RE_MEM_REDIR = re.compile(r">>?\s*[^\s;&|]*\.memory(?:/|\s|$)")
_RE_MEM_COPY = re.compile(r"\b(tee|cp|mv|install)\b(.*)$")
_RE_MEM_PATCH = re.compile(r"(?m)^(?:\*\*\* |\+\+\+ |--- |diff --git ).*\.memory/")
_RE_NON_ALPHA = re.compile(r"[^a-z]")


def powershell_words(text: str) -> list[list[str]]:
    try:
        raw = shlex.split(text, posix=False)
    except ValueError:
        raw = text.split()
    statements: list[list[str]] = [[]]
    for word in raw:
        for index, piece in enumerate(word.split(";")):
            if index:
                statements.append([])
            cleaned = piece.strip("'\"")
            if cleaned:
                statements[-1].append(cleaned)
    return [item for item in statements if item]


def powershell_cmdlet(token: str) -> str:
    return token.replace("/", "\\").rsplit("\\", 1)[-1].casefold()


def powershell_delete_path(token: str) -> str:
    while token.startswith(".\\") or token.startswith("./"):
        token = token[2:]
    return token


def powershell_delete_forms(text: str) -> list[str]:
    """Rewrite PowerShell delete cmdlets so the shell delete check can see them."""
    body = text.strip()
    if not body:
        return []
    rewrites: list[str] = []
    for words in powershell_words(body):
        if words and words[0] == "&":
            words = words[1:]
        if not words or powershell_cmdlet(words[0]) not in _PS_DELETE_CMDS:
            continue
        flags: list[str] = []
        paths: list[str] = []
        for word in words[1:]:
            if word.startswith("-") and ":" in word:
                name, value = word.split(":", 1)
                flags.append(name.casefold())
                if value:
                    paths.append(powershell_delete_path(value))
            elif word.startswith("-"):
                flags.append(word.casefold())
            elif powershell_cmdlet(word) not in _PS_DELETE_CMDS:
                paths.append(powershell_delete_path(word))
        if not paths:
            continue
        recursive = any(flag in {"-recurse", "-r"} or flag.startswith("-recurse") for flag in flags)
        forced = any("force" in flag or flag == "-f" for flag in flags)
        rewrite = "rm -rf " if recursive else "rm -f " if forced else "rm "
        rewrites.append(rewrite + " ".join(shlex.quote(item) for item in paths))
    return [body, *rewrites] if rewrites else [body]


def memory_part(path: str) -> bool:
    return any(
        ".memory" in [part for part in token.strip("\"'").split("/") if part not in {"", "."}]
        for token in path.replace("\\", "/").split()
    )


def direct_memory_write_reason(tool_name: str, tool_input: object, commands: tuple[str, ...] = ()) -> str:
    """Deny a Write, Edit, patch, or shell copy aimed at ``.memory/**``."""
    texts = [item for item in commands if isinstance(item, str)]
    if isinstance(tool_input, dict):
        extra = tool_input.get("command") or tool_input.get("cmd")
        if isinstance(extra, str) and extra not in texts:
            texts.append(extra)
    for text in texts:
        folded = text.replace("\\", "/")
        if _RE_MEM_REDIR.search(folded):
            return _MEMORY_DENY
        copied = _RE_MEM_COPY.search(folded)
        if copied:
            tail = copied.group(2)
            target = tail if copied.group(1) == "tee" else (tail.split()[-1] if tail.split() else "")
            if memory_part(target):
                return _MEMORY_DENY
    kind = _RE_NON_ALPHA.sub("", str(tool_name or "").casefold())
    if kind not in {"write", "edit", "applypatch"} or not isinstance(tool_input, dict):
        return ""
    payload = _G["_kernel"].extract_file_payload(str(tool_name or ""), dict(tool_input))
    if memory_part(str(payload.path or "")):
        return _MEMORY_DENY
    if kind == "applypatch" and _RE_MEM_PATCH.search(str(payload.patch or "").replace("\\", "/")):
        return _MEMORY_DENY
    return ""


def scout_taint_guard_reason(event: dict, tool_name: str, tool_input: object) -> str:
    """Enforce taintIsolation: scout-web-only on parent Task dispatches and scout tool calls."""
    active = next((str(event.get(k) or "").strip() for k in ("subagent_type", "subagentType", "agent_type", "agentType") if str(event.get(k) or "").strip()), "")
    norm = re.sub(r"[^a-z0-9]", "", str(tool_name or "").casefold())
    if active.casefold() == "chaos-engine-scout":
        if norm not in {"websearch", "webfetch", "searchweb", "readurlcontent"}:
            return f"Scout taint firewall (scout-web-only): chaos-engine-scout allows web search/fetch only; blocked '{tool_name}'."
        return ""
    if (norm in {"task", "agent", "spawnagent", "spawnsubagent", "invokesubagent", "collaborationspawnagent"} or norm.endswith("subagent")) and isinstance(tool_input, Mapping):
        blob = json.dumps(dict(tool_input), ensure_ascii=False, default=str).casefold()
        if any(m in blob for m in ("scout-web-only", "scout taint firewall", "scout-prompt.md")):
            req = next((str(tool_input.get(k) or "").strip() for k in ("subagent_type", "subagentType", "agent_type", "agentType", "TypeName", "typeName", "Role", "role") if str(tool_input.get(k) or "").strip()), "")
            if req.casefold() != "chaos-engine-scout":
                return "Scout taint firewall (scout-web-only): dispatch must use subagent_type='chaos-engine-scout'; unrestricted subagents are blocked."
    return ""
