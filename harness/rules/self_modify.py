"""ChaosSkills immutability write guard (installed `.chaos-engine/{skills,companions,identity.md}`)."""

from __future__ import annotations

import posixpath
import re
import shlex
from pathlib import Path

_EDIT_TOOL_KINDS = frozenset(
    {
        "write",
        "writefile",
        "writetofile",
        "edit",
        "editfile",
        "multiedit",
        "applypatch",
        "patch",
        "strreplace",
        "searchreplace",
        "replace",
        "replacefilecontent",
        "multireplacefilecontent",
        "replacestringinfile",
        "multireplacestringinfile",
        "notebookedit",
        "createfile",
        "delete",
        "remove",
        "move",
        "copy",
    }
)
_SHELL_TOOL_KINDS = frozenset(
    {
        "bash",
        "shell",
        "powershell",
        "exec",
        "execcommand",
        "shellcommand",
        "runcmd",
        "run",
        "runcommand",
        "runterminalcommand",
        "runshellcommand",
        "runinterminal",
    }
)
_PATH_KEYS = (
    "file_path",
    "filePath",
    "path",
    "Path",
    "AbsolutePath",
    "target_file",
    "targetFile",
    "target_path",
    "destination",
    "dest",
)
_READ_ONLY_TOOLS = frozenset({"read", "readfile", "view", "viewfile", "glob", "grep", "grepsearch", "search", "find", "ls", "cat"})
_PROTECTED_RE = re.compile(
    r"(?:^|/)\.chaos-engine/(?:(skills/[^/\s\"']+)(?:/.*)?|(companions/.*)|(identity\.md))$"
)
_INLINE_WRITE_RE = re.compile(
    r"""\.chaos-engine/[^\s"'`),;]+""",
    re.I,
)
_MUTATION_HINT_RE = re.compile(
    r"(?:>|>>|\bopen\s*\(|\b(?:tee|rm|unlink|mv|cp|truncate|chmod|chown|touch|sed\s+-i|write_text|write_bytes|out-file|set-content|add-content|clear-content)\b)",
    re.I,
)


def _normalize_rel(raw: str, root: Path | None = None) -> str:
    text = str(raw or "").strip().strip("\"'`").replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    if root is not None and text:
        try:
            resolved_root = Path(root).resolve()
            p = Path(text)
            candidate = p if p.is_absolute() else (resolved_root / text)
            return candidate.resolve().relative_to(resolved_root).as_posix()
        except (OSError, ValueError):
            pass
    if text:
        normalized = posixpath.normpath(text)
        if not text.startswith("/") and normalized != ".":
            return normalized.lstrip("./") if normalized.startswith("./") else normalized
    return text


def _protected_match(candidate: str, root: Path | None = None) -> tuple[str, str] | None:
    norm = _normalize_rel(candidate, root)
    m = _PROTECTED_RE.search(norm)
    if m is None:
        return None
    if m.group(1):
        slug = m.group(1).split("/", 1)[1]
        return norm, slug or "chaos-engine"
    return norm, "chaos-engine"


def _denial(relpath: str, slug: str) -> str:
    return (
        f"ChaosSkills immutable: direct edit to {relpath} is denied. "
        f"Use `tool.py dsl override-skill {slug}` to store overrides in "
        ".chaos-engine-user/wiki/dsl/skill-overrides/."
    )


def _shell_tokens(cmd: str) -> list[str]:
    try:
        return shlex.split(cmd)
    except ValueError:
        return cmd.split()


def _command_protected_target(command: str, root: Path | None = None) -> tuple[str, str] | None:
    if not command or ".chaos-engine/" not in command.replace("\\", "/"):
        return None
    norm_cmd = command.replace("\\", "/")
    if not _MUTATION_HINT_RE.search(norm_cmd):
        return None
    tokens = _shell_tokens(norm_cmd)
    for i, tok in enumerate(tokens):
        if tok.startswith((">", ">>")):
            target = tok.lstrip(">") or (tokens[i + 1] if i + 1 < len(tokens) else "")
            if (hit := _protected_match(target, root)) is not None:
                return hit
        elif (hit := _protected_match(tok, root)) is not None:
            return hit
    for match in _INLINE_WRITE_RE.finditer(norm_cmd):
        if (hit := _protected_match(match.group(0), root)) is not None:
            return hit
    return None


def chaosskills_write_guard(
    tool_name: str,
    tool_input: object = None,
    commands: tuple[str, ...] = (),
    *,
    root: Path | None = None,
) -> str | None:
    """Reject direct edits to `.chaos-engine/{skills/**,companions/**,identity.md}`."""
    kind = re.sub(r"[^a-z]", "", str(tool_name or "").casefold())
    if kind in _READ_ONLY_TOOLS and not commands:
        return None
    if isinstance(tool_input, dict) and (kind in _EDIT_TOOL_KINDS or not kind):
        for key in _PATH_KEYS:
            val = tool_input.get(key)
            if isinstance(val, str) and (hit := _protected_match(val, root)) is not None:
                return _denial(*hit)
        for key in ("patch", "diff", "input"):
            val = tool_input.get(key)
            if isinstance(val, str):
                for line in val.splitlines():
                    if line.startswith(("+++ ", "--- ", "*** ", "*** Update File: ", "*** Delete File: ", "*** Add File: ")):
                        chunk = line.split(":", 1)[-1] if line.startswith("*** ") and ":" in line else line.split(None, 1)[-1].split("\t", 1)[0]
                        chunk = chunk.strip().removeprefix("b/").removeprefix("a/")
                        if (hit := _protected_match(chunk, root)) is not None:
                            return _denial(*hit)
    cmd_candidates = list(commands)
    if isinstance(tool_input, dict) and (kind in _SHELL_TOOL_KINDS or not kind):
        for key in ("command", "cmd", "CommandLine", "command_line", "script"):
            val = tool_input.get(key)
            if isinstance(val, str) and val.strip() and val not in cmd_candidates:
                cmd_candidates.append(val)
    for cmd in cmd_candidates:
        if isinstance(cmd, str) and (hit := _command_protected_target(cmd, root)) is not None:
            return _denial(*hit)
    return None
