"""
#7251: refuse deletes of work that exists nowhere else.
Used by the PreToolUse hook (hooks/guard.py) and by hookless bots through
``tool.py delete-check <paths>`` or ``tool.py delete-check --command "<cmd>"``.
Inside git a target must be tracked, clean, and pushed (an upstream exists and
HEAD is not ahead). Outside git a target must be on the scratch allow-list.
When the command cannot be parsed with confidence, the guard refuses.
#7343: the owner overrides a refusal with a one-time chat code bound to the
exact path list; a hard never-touch list refuses even with a code.
#7525: verified uploaded yt files on a local/env allowlist (path + video id + sha256)
may take the owner code after live sha + oEmbed author proof; yt/meta and unverified stay locked.
oEmbed HTTP 403 means private (not a box IP block); optional CHAOS_YT_EXPECTED_AUTHORS binds channel.
Also covers raw filesystem deletes that previously bypassed the shell-word trigger:
``mv`` of a source path (including to trash/outside), ``rsync --delete*`` /
``--remove-source-files``, and ``Path(...).unlink|rmdir|rmtree`` constructor forms.
Tree ops that follow links (``find -delete``, ``rsync --delete*``, ``rm -r`` with a
trailing slash, ``shutil.rmtree`` / ``Path.rmtree``, ``mv`` of ``src/``) resolve the
realpath and apply ``path_reason`` to the target; plain ``rm`` of a symlink stays a
link-only delete. Symlink resolution failures refuse closed.
A delete-check refusal is final: do not bypass with raw ``rm``, ``unlink``,
encoded argv, or a wrapper script; the PreToolUse hook and ``block_reason``
enforce the same gate. Self-created paths may be deleted without a code only
when recorded by the tool in the HMAC-bound per-session created-paths
manifest and contained under independently derived floor roots (scoped
session dir and process-cwd real git toplevel; git env and WORKTREE hint cannot
expand floors; record refuses pre-existing paths; a write-once seal pins
started_at + preexist inventory); CE-managed
dirt is restored via ``git checkout <primary-sha> -- <paths>`` in the current
worktree only (never deleted, never other worktrees). Never-touch stays locked.
"""
from __future__ import annotations
import ast
import contextvars
import glob
import hashlib
import hmac
import json
import ntpath
import os
import posixpath
import re
import secrets
import shlex
import shutil
import stat
from fnmatch import fnmatchcase
import tempfile
import subprocess  # nosec B404 - fixed git argv only.
import sys
import time
from pathlib import Path
from typing import Callable
import urllib.error
import urllib.request
STATE_DIR = ".chaos-engine-state"
ALLOW_FILE = "delete-allow.txt"
SESSION_CREATED_MANIFEST_ENV = "CHAOS_SESSION_CREATED_MANIFEST"
SESSION_CREATED_MANIFEST_NAME = "created-paths.json"
SESSION_MANIFEST_HMAC_ENV = "CHAOS_SESSION_MANIFEST_HMAC"
SESSION_CONTAINMENT_ROOTS_ENV = "CHAOS_SESSION_CONTAINMENT_ROOTS"
SESSION_WORKTREE_ENV = "CHAOS_SESSION_WORKTREE"
SESSION_MANIFEST_SCHEMA = 3
SESSION_MANIFEST_SEAL_SUFFIX = ".seal"
SESSION_SEAL_SCHEMA = 1
SESSION_SEAL_TIME_TOLERANCE_S = 2.0
_GIT_ENV_BLOCKLIST = frozenset(
    {
        "GIT_DIR",
        "GIT_WORK_TREE",
        "GIT_COMMON_DIR",
        "GIT_INDEX_FILE",
        "GIT_OBJECT_DIRECTORY",
        "GIT_ALTERNATE_OBJECT_DIRECTORIES",
        "GIT_CEILING_DIRECTORIES",
        "GIT_DISCOVERY_ACROSS_FILESYSTEM",
        "GIT_NAMESPACE",
        "GIT_QUARANTINE_PATH",
        "GIT_CONFIG",
        "GIT_CONFIG_GLOBAL",
        "GIT_CONFIG_SYSTEM",
        "GIT_CONFIG_COUNT",
    }
)
_GIT_ENV_PREFIX_BLOCKLIST = ("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_")
CE_MANAGED_PREFIXES = (".chaos-engine/",)
ACK_ENV = "CHAOS_DELETE_ACK"
CODE_TTL = 1800
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
NEVER_NAMES = ("ROG*", "yt", "designer-ws.git.retired", "signed-renders")
YT_RENDER = re.compile(r".+\.r\d+\.mp4")
NEVER_PATTERNS = (
    "**/.config/google-chrome*/**",
    "**/.config/chromium/**",
    "**/*chrome*-profile*/**",
    "**/.ssh/**",
    "**/.env",
    "**/.env.*",
    "**/credentials.json",
    "**/id_rsa",
    "**/id_ed25519",
)
NEVER_FILE = Path("~/.config/chaos-engine/never-delete.txt")
YT_VERIFIED_ENV = "CHAOS_YT_VERIFIED_DELETE"
YT_VERIFIED_FILE = Path("~/.config/chaos-engine/yt-verified-delete.txt")
YT_VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
YT_SHA256 = re.compile(r"^[a-f0-9]{64}$")
YT_OEMBED = "https://www.youtube.com/oembed?url=https://www.youtube.com/watch?v={id}&format=json"
YT_OEMBED_TTL = 86400
YT_OEMBED_SOFT_TTL = 60  # network/5xx: short negative cache so outages do not lock for a day
YT_EXPECTED_AUTHORS_ENV = "CHAOS_YT_EXPECTED_AUTHORS"  # optional comma-separated oEmbed author_name values
YT_OEMBED_UA = "Mozilla/5.0 (compatible; ChaosEngine-delete-guard/2)"
_youtube_video_verifier: Callable[[str], bool] | None = None
DEFAULT_ALLOW = (
    str(Path(tempfile.gettempdir()).resolve() / "**"),
    "~/.cache/**",
    "**/__pycache__/**",
    "**/.pytest_cache/**",
    "**/.mypy_cache/**",
    "**/.ruff_cache/**",
    "**/node_modules/.cache/**",
    "**/.gradle/caches/**",
    "**/target/**",
    "**/build/**",
    "**/dist/**",
    "**/.next/**",
    "**/.turbo/**",
    "**/*video*/**/render/**",
    "**/*video*/**/renders/**",
    "**/*video*/**/out/**",
    "**/*video*/**/frames/**",
    "**/*video*/**/clips/**",
)
DELETE_WORD = re.compile(
    r"(?:^|[^\w.-])(?:rm|unlink|shred|rmtree|clean|mv)\b|-delete\b|--remove-source-files\b|"
    r"-exec(?:dir)?\s+\S*rm\b"
)
UNSURE = re.compile(r"\$|`|<\(|>\(")
_BRACE_EXPANSION = re.compile(r"\{[^{}]*(?:,|\.\.)[^{}]*\}")
_INDIRECT_PY_DELETES = frozenset({"remove", "unlink", "rmtree", "rmdir", "removedirs"})
RMTREE = re.compile(
    r"(?:shutil\.rmtree|os\.remove|os\.unlink|os\.rmdir|os\.removedirs|\.unlink|\.rmtree|\.rmdir)\s*\(\s*(?P<arg>[^)]*)\)"
)
PATHLIB_DELETE = re.compile(
    r"""(?:pathlib\.)?Path\s*\(\s*(?:r|R)?(['"])(?P<path>[^'"]+)\1\s*\)\s*\.\s*(?:unlink|rmdir|rmtree)\b"""
)
PY_DELETE_HINT = re.compile(r"\b(?:remove|removedirs|unlink|rmdir|rmtree)\s*\(")
RS_DELETE = re.compile(r"^--delete(?:-|$)|^-delete$|^--remove-source-files$")
WRAPPERS = frozenset({"command", "env", "sudo", "timeout", "nice", "nohup", "exec", "builtin"})
_WRAPPER_ARG_OPTIONS: dict[str, frozenset[str]] = {
    "env": frozenset({"-u", "-C", "-S", "-a", "--unset", "--chdir", "--split-string", "--argv0", "--ignore-signal", "--block-signal", "--default-signal"}),
    "sudo": frozenset({"-u", "-g", "-h", "-p", "-C", "-D", "-R", "-T", "-r", "-t", "-U", "--user", "--group", "--host", "--prompt", "--close-from", "--chdir", "--chroot", "--command-timeout", "--role", "--type", "--other-user"}),
    "nice": frozenset({"-n", "--adjustment"}),
    "timeout": frozenset({"-s", "-k", "--signal", "--kill-after"}),
    "exec": frozenset({"-a"}),
}
SHELLS = frozenset({"sh", "bash", "zsh", "dash", "ash", "ksh", "mksh"})
ENV_ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_SHELL_KEYWORDS_PREFIX = frozenset({"if", "then", "elif", "else", "do", "while", "until", "!", "{"})
_SHELL_KEYWORDS_END = frozenset({"fi", "done", "esac", "}"})
_PATH_CTORS = frozenset({"Path", "PosixPath", "WindowsPath", "PurePath", "PurePosixPath", "PureWindowsPath"})
_OS_DELETE_FUNCS = frozenset({"remove", "unlink", "rmdir", "removedirs"})
_PATH_DELETE_METHODS = frozenset({"unlink", "rmdir", "rmtree"})
class Unsure(ValueError):
    """The command deletes something the parser cannot pin down."""
_TIME_FLAG_OPTIONS = frozenset({"-p", "-v", "-a", "-q", "-l"})
_TIME_ARG_OPTIONS = frozenset({"-o", "-f"})
_TIME_LONG_FLAGS = ("--verbose", "--portability", "--append", "--quiet")
_TIME_LONG_VALUES = ("--output", "--format")
_TIME_SHORT_FLAGS = frozenset("pvaql")
_TIME_SHORT_ARGS = frozenset("of")
_STDBUF_LONG_VALUES = ("--input", "--output", "--error")
_SCRIPT_DOT_COMMANDS = frozenset({"source", "."})
_STDIN_SCRIPT_PATHS = frozenset({
    "/dev/stdin",
    "/proc/self/fd/0",
    "/proc/thread-self/fd/0",
    "/dev/fd/0",
})
_SAFE_LITERAL_HEADS = frozenset({
    "ls", "echo", "printf", "pwd", "date", "true", "false",
    "uname", "whoami", "id", "cat", "head", "tail", "wc", "grep", "rg",
})
_POSIX_TRUSTED_BIN_DIRS = frozenset({"/bin", "/usr/bin"})
_WIN_DRIVE_ABS = re.compile(r"^[A-Za-z]:[/\\]")
_CAT_STDIN_FLAGS = frozenset({"-", "--", "-u", "-s", "--squeeze-blank"})
_ECHO_OPTION = re.compile(r"^-[neE]+$")
_PRINTF_STRING_FORMATS = frozenset({"%s", "%s\n", r"%s\n"})
_NOT_LITERAL = object()
def _match_long_option(arg: str, flag_opts: tuple[str, ...], value_opts: tuple[str, ...]) -> str | None:
    """Resolve a GNU ``getopt_long`` unique prefix.
    ``flag`` is a no-arg long option, or any long option written as ``--opt=val``.
    ``value`` means the next argv element is the option's value. ``None`` means
    ``arg`` is not a unique prefix of exactly one known option.
    """
    if not arg.startswith("--") or arg == "--":
        return None
    name, sep, _attached = arg[2:].partition("=")
    if not name:
        return None
    def hits(options: tuple[str, ...]) -> list[str]:
        return [opt for opt in options if opt.startswith("--") and opt[2:].startswith(name)]
    flag_hits = hits(flag_opts)
    value_hits = hits(value_opts)
    if len(flag_hits) + len(value_hits) != 1:
        return None
    if flag_hits or sep:
        return "flag"
    return "value"
def _time_short_cluster(token: str) -> str | None:
    """Classify a GNU ``time`` short cluster such as ``-pv`` or ``-o/tmp/t``."""
    if len(token) <= 2 or not token.startswith("-") or token.startswith("--"):
        return None
    body = token[1:]
    for offset, char in enumerate(body):
        if char in _TIME_SHORT_FLAGS:
            continue
        if char in _TIME_SHORT_ARGS:
            return "attached" if body[offset + 1 :] else "need-arg"
        return None
    return "flags"
def _skip_time_options(arguments: list[str], index: int) -> int:
    """Skip POSIX ``-p`` and GNU ``time`` options so the timed command is visible.
    Covers short flags ``-p``/``-v``/``-a``/``-q``/``-l``, value shorts ``-o``/``-f``
    (clusters such as ``-pv`` and attached ``-oFILE``), GNU ``getopt_long`` unique
    prefixes of ``--verbose``/``--portability``/``--append``/``--quiet`` and
    ``--output``/``--format`` (next argv element or ``--opt=val``), and ``--``.
    """
    while index < len(arguments):
        token = arguments[index]
        if token == "--":
            return index + 1
        matched = _match_long_option(token, _TIME_LONG_FLAGS, _TIME_LONG_VALUES)
        if matched == "flag":
            index += 1
            continue
        if matched == "value":
            index += 1
            if index < len(arguments):
                index += 1
            continue
        if token in _TIME_FLAG_OPTIONS:
            index += 1
            continue
        if token in _TIME_ARG_OPTIONS:
            index += 1
            if index < len(arguments):
                index += 1
            continue
        kind = _time_short_cluster(token)
        if kind in {"flags", "attached"}:
            index += 1
            continue
        if kind == "need-arg":
            index += 1
            if index < len(arguments):
                index += 1
            continue
        break
    return index
def _skip_stdbuf_options(arguments: list[str], index: int) -> int:
    """Skip ``stdbuf`` ``-i``/``-o``/``-e`` and long-option prefixes, plus each mode.
    ``--opt=MODE`` keeps the mode on the option. ``--opt MODE`` and ``-o MODE``
    take the next argv element. ``-o0`` keeps the mode attached. ``--`` ends
    option parsing so the next word is the command.
    """
    short = {"-i", "-o", "-e"}
    while index < len(arguments):
        token = arguments[index]
        if token == "--":
            return index + 1
        matched = _match_long_option(token, (), _STDBUF_LONG_VALUES)
        if matched == "flag":
            index += 1
            continue
        if matched == "value":
            index += 1
            if index < len(arguments):
                index += 1
            continue
        if token in short:
            index += 1
            if index < len(arguments):
                index += 1
            continue
        if len(token) > 2 and token[0] == "-" and not token.startswith("--") and token[1] in "ioe":
            index += 1
            continue
        break
    return index
def _head(arguments: list[str]) -> tuple[str, list[str]]:
    index = 0
    while index < len(arguments):
        item = arguments[index]
        if ENV_ASSIGNMENT.match(item):
            index += 1
            continue
        if _pure_command_sub_body(item) is not None:
            trusted = _trusted_command_sub_head(item)
            if trusted is None:
                return item, arguments[index + 1 :]
            item = trusted
        head = os.path.basename(item)
        if head == "time":
            index = _skip_time_options(arguments, index + 1)
            continue
        if head == "stdbuf":
            index = _skip_stdbuf_options(arguments, index + 1)
            continue
        if head == "busybox":
            index += 1
            if index < len(arguments) and arguments[index] == "--":
                index += 1
            continue
        if head == "coproc":
            index += 1
            if (
                index + 1 < len(arguments)
                and arguments[index] not in {"{", "("}
                and not arguments[index].startswith("-")
                and arguments[index + 1] == "{"
            ):
                index += 1
            continue
        if head in WRAPPERS:
            arg_opts = _WRAPPER_ARG_OPTIONS.get(head, frozenset())
            short_arg_chars = {o[1] for o in arg_opts if len(o) == 2 and o.startswith("-")}
            index += 1
            split_depth = 0
            while index < len(arguments):
                tok = arguments[index]
                if tok == "--":
                    index += 1
                    break
                if head == "env" and (tok in {"-S", "--split-string"} or tok.startswith("--split-string=") or (tok.startswith("-") and not tok.startswith("--") and "S" in tok[1:])):
                    if tok in {"-S", "--split-string"}:
                        if index + 1 >= len(arguments):
                            return "$(env)", []
                        s_val, next_i = arguments[index + 1], index + 2
                    elif tok.startswith("--split-string="):
                        s_val, next_i = tok.split("=", 1)[1], index + 1
                    else:
                        s_pos = tok.index("S")
                        if s_pos + 1 < len(tok):
                            s_val, next_i = tok[s_pos + 1 :], index + 1
                        elif index + 1 < len(arguments):
                            s_val, next_i = arguments[index + 1], index + 2
                        else:
                            return "$(env)", []
                    if split_depth >= 4:
                        return "$(env)", arguments[next_i:]
                    try:
                        s_parts = shlex.split(s_val)
                    except ValueError:
                        return "$(env)", arguments[next_i:]
                    arguments = arguments[:index] + s_parts + arguments[next_i:]
                    split_depth += 1
                    continue
                if tok in arg_opts or (len(tok) > 1 and tok[0] == "-" and not tok.startswith("--") and tok[-1] in short_arg_chars):
                    index += 2 if index + 1 < len(arguments) else 1
                    continue
                if tok.startswith("-") or ENV_ASSIGNMENT.match(tok):
                    index += 1
                    continue
                break
            if head == "timeout" and index < len(arguments) and re.fullmatch(r"\d+(?:\.\d+)?[smhd]?", arguments[index]):
                index += 1
            continue
        return head, arguments[index + 1 :]
    return "", []
def _computed_command_head(head: str) -> bool:
    """True when the basename `_head` returns still contains `$` or a backtick.
    `$VENV/bin/python` is basename `python` and stays a normal command.
    `$x` and `$(echo rm)` do not name a command this parser can see.
    A proven literal such as `$(echo ls)` is rewritten to `ls` before this check.
    """
    return "$" in head or "`" in head
_SIMPLE_VAR_HEAD = re.compile(r"^\$(?:[A-Za-z_][A-Za-z0-9_]*|\{[A-Za-z_][A-Za-z0-9_]*\})$")
_ASSIGNMENT_WORD = re.compile(r"^(?P<name>[A-Za-z_][A-Za-z0-9_]*)(?P<append>\+?=)(?P<value>.*)$")
_EVAL_WORD = re.compile(r"(?:^|[^\w.-])eval\b")
_DELETE_STEM = re.compile(r"rm|del|unlink|shred|clean|wipe|purge|erase|remove", re.IGNORECASE)
_DELETE_STEM_TOKEN = re.compile(
    r"^(?:rm|del|delete|unlink|shred|clean|cleanup|wipe|purge|erase|remove|rmtree)$",
    re.IGNORECASE,
)
def _has_delete_stem(text: str) -> bool:
    """True when any identifier/camelCase segment of *text* is a delete verb stem."""
    for chunk in re.split(r"[^A-Za-z0-9]+", text or ""):
        if not chunk:
            continue
        for part in re.split(r"(?<=[a-z0-9])(?=[A-Z])", chunk):
            if _DELETE_STEM_TOKEN.fullmatch(part):
                return True
    return False
_PS_DELETE_HINT = re.compile(r"(?:^|[^\w.-])(?:remove-item|ri|del)\b", re.IGNORECASE)
_DELETE_STYLE_FLAG = re.compile(r"^-(?:[A-Za-z]*[rR]|[A-Za-z]*f[A-Za-z]*)$|^--(?:recursive|force)$|^-delete$")
_INDIRECT_LAUNCHERS = frozenset({"sh", "bash", "zsh", "dash", "ash", "ksh", "mksh", "python", "python3", "perl", "ruby", "node", "eval"})
_SPAN: contextvars.ContextVar[str] = contextvars.ContextVar("ce_delete_span", default="")
_COMMAND: contextvars.ContextVar[str] = contextvars.ContextVar("ce_delete_command", default="")
_CWD: contextvars.ContextVar[Path | None] = contextvars.ContextVar("ce_delete_cwd", default=None)
_PY_RE = re.compile(r"python(?:3(?:\.\d+)?)?(?:\.exe)?")
_PY_FLAGS = frozenset({"-B", "-E", "-I", "-O", "-OO", "-q", "-s", "-S", "-u"})
def _note_span(words: list[str]) -> None:
    text = " ".join(words).strip()
    if len(text) > 160:
        text = text[:157] + "..."
    if text:
        _SPAN.set(text)
def _gh_is_body_args(rest: list[str]) -> bool:
    pos = [tok for tok in rest if not tok.startswith("-")]
    return len(pos) >= 2 and pos[0] in {"issue", "pr"} and pos[1] in {"create", "comment", "edit", "close"}
def _command_has_delete_hint(command: str) -> bool:
    """True when the full command text builds or names a delete."""
    if not command:
        return True
    strip_gh = globals().get("_strip_top_level_gh_heredocs")
    is_gh = globals().get("_is_gh_body_command")
    texts = [command]
    if strip_gh and is_gh and is_gh(command):
        try:
            events = _parse_shell(command)
        except ValueError:
            can_strip = False
        else:
            can_strip = True
            has_hd = False
            for kind, payload in events:
                if kind == "sep" and str(payload) in {"|", "|&"}:
                    can_strip = False
                    break
                if kind == "cmd" and isinstance(payload, _SimpleCommand):
                    if payload.cmd_subs:
                        can_strip = False
                        break
                    head_tok, rest = _head(payload.words)
                    if head_tok in SHELLS or head_tok == "eval":
                        can_strip = False
                        break
                    if payload.heredocs:
                        has_hd = True
                        if head_tok != "gh" or not _gh_is_body_args(rest):
                            can_strip = False
                            break
            can_strip = can_strip and has_hd
        if can_strip:
            stripped_cmd, unquoted_subs = strip_gh(command)
            texts = [stripped_cmd, *unquoted_subs]
    return any(
        DELETE_WORD.search(t)
        or RMTREE.search(t)
        or PATHLIB_DELETE.search(t)
        or PY_DELETE_HINT.search(t)
        or _EVAL_WORD.search(t)
        or _PS_DELETE_HINT.search(t)
        for t in texts
    )
def _simple_head_name(head: str) -> str | None:
    """Name expanded by a single plain ``$VAR`` / ``${VAR}`` command head."""
    if not _SIMPLE_VAR_HEAD.fullmatch(head):
        return None
    return head[2:-1] if head.startswith("${") else head[1:]
def _literal_executable(value: str, mask: str) -> bool:
    """Whether an assignment value is a proven literal executable path."""
    if not value:
        return False
    if "/" in value or "\\" in value:
        base = value.replace("\\", "/").rsplit("/", 1)[-1]
        if (
            base
            and "$" not in base
            and "`" not in base
            and not DELETE_WORD.search(base)
            and not _has_delete_stem(base)
            and base not in _INDIRECT_LAUNCHERS
        ):
            return True
    if "1" in mask:
        return False
    if "$" in value or "`" in value:
        return False
    if DELETE_WORD.search(value) or _has_delete_stem(Path(value).name):
        return False
    return Path(value).name not in _INDIRECT_LAUNCHERS
def _computed_head_assignment_safe(command: str, name: str) -> bool:
    """Only permit literal assignments to a computed command-head variable.
    The shell parser deliberately does not evaluate variables.  A local value is
    therefore safe only when every way it can populate ``name`` is a literal
    executable word; all builders, arrays, nested scripts, and appends fail closed.
    """
    if re.search(r"\$\{![^}]+\}", command) or re.search(rf"\b{re.escape(name)}\s*\[", command):
        return False
    try:
        events = _parse_shell(command)
    except ValueError:
        return False
    incoming_sep = ""
    for kind, payload in events:
        if kind == "sep":
            incoming_sep = str(payload)
            continue
        if kind != "cmd" or not isinstance(payload, _SimpleCommand):
            continue
        cmd = payload
        if cmd.cmd_subs:
            return False
        for word in cmd.words:
            match = _ASSIGNMENT_WORD.fullmatch(word)
            if match and match.group("append") == "+=":
                return False
        head, rest = _head(cmd.words)
        rest_joined = " ".join(rest)
        if head in {"eval", "declare", "typeset", "source", ".", "for", "select", "mapfile", "readarray"}:
            return False
        if head in SHELLS and (
            cmd.heredocs
            or cmd.here_strings
            or incoming_sep in {"|", "|&"}
            or name in rest_joined
            or "$" in rest_joined
            or "=" in rest_joined
        ):
            return False
        incoming_sep = ""
        if head == "printf" and any(arg == "-v" or arg.startswith("-v") for arg in rest):
            return False
        if head == "read" and (
            name == "REPLY"
            or any(re.split(r"[\[\s]", arg)[0] == name for arg in rest)
            or not [a for a in rest if not a.startswith("-")]
        ):
            return False
        for index, word in enumerate(cmd.words):
            match = _ASSIGNMENT_WORD.fullmatch(word)
            if not match or match.group("name") != name:
                continue
            value_start = match.start("value")
            value_mask = cmd.word_masks[index][value_start:]
            if not _literal_executable(match.group("value"), value_mask):
                return False
    return True
def _command_sub_piece(inner: str) -> str | None:
    """Literal text printed by one ``echo`` or ``printf %s`` inside a joined head."""
    try:
        parts = shlex.split(inner.strip())
    except ValueError:
        return None
    if len(parts) == 2 and parts[0] == "echo":
        return parts[1]
    if parts[0:1] != ["printf"] or len(parts) < 2:
        return None
    fmt = parts[1]
    if "%" not in fmt:
        return fmt if len(parts) == 2 else None
    if fmt.replace("%s", "") == "" and fmt.count("%s") == len(parts[2:]):
        return "".join(parts[2:])
    return None
def _joined_expansion_is_delete(head: str, command: str) -> bool:
    """True when $A$B or $(printf) pieces spell a delete, including Remove-Item."""
    if not re.fullmatch(
        r"(?:\$(?:\{[A-Za-z_][A-Za-z0-9_]*\}|[A-Za-z_][A-Za-z0-9_]*)|\$\([^()]*\)){2,}",
        head,
    ):
        return False
    pieces: list[str] = []
    for brace, bare, inner in re.findall(
        r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)|\$\(([^()]*)\)",
        head,
    ):
        if inner:
            printed = _command_sub_piece(inner)
            if printed is None:
                return False
            pieces.append(printed)
            continue
        name = brace or bare
        match = re.search(rf"(?:^|[;\n])\s*{name}=([^\s;]*)", command)
        if match is None or not match.group(1) or any(ch in match.group(1) for ch in "$`"):
            return False
        pieces.append(match.group(1).strip("'\""))
    folded = "".join(pieces).casefold()
    return bool(_DELETE_STEM.fullmatch(folded) or folded == "remove-item")
_PY_UNSAFE_MODS = frozenset({"subprocess", "importlib", "ctypes", "pty", "popen2"})
_PY_UNSAFE_NAMES = frozenset({"system", "popen", "eval", "exec", "__import__", "compile", "getattr"})
_PY_UNSAFE_PREFIXES = ("exec", "spawn", "popen")
def _py_src_has_dynamic_exec(tree: ast.AST) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.Import) and any(a.name.split(".")[0] in _PY_UNSAFE_MODS for a in node.names):
            return True
        if isinstance(node, ast.ImportFrom):
            mod = (node.module or "").split(".")[0]
            if mod in _PY_UNSAFE_MODS or any(
                a.name in _PY_UNSAFE_NAMES or a.name.startswith(_PY_UNSAFE_PREFIXES) for a in node.names
            ):
                return True
        elif isinstance(node, ast.Name) and (
            node.id in _PY_UNSAFE_NAMES or node.id.startswith(_PY_UNSAFE_PREFIXES)
        ):
            return True
        elif isinstance(node, ast.Attribute) and (
            node.attr in _PY_UNSAFE_NAMES or node.attr.startswith(_PY_UNSAFE_PREFIXES)
        ):
            return True
    return False
def _safe_var_py(
    cmd: str,
    name: str,
    words: list[str],
    cwd: Path | None = None,
    *,
    cwd_computed: bool = False,
) -> bool:
    if (
        cwd_computed
        or re.search(r"\$\{![^}]+\}", cmd)
        or re.search(r"(?:^|[^<])<(?![<&])", cmd)
        or "<<<" in cmd
        or re.search(rf"\b{re.escape(name)}\s*\[", cmd)
    ):
        return False
    try:
        events = _parse_shell(cmd)
    except ValueError:
        return False
    seen = False
    saw_cd = False
    incoming_sep = ""
    calls: list[list[str]] = []
    for kind, payload in events:
        if kind == "sep":
            incoming_sep = str(payload)
            continue
        if kind != "cmd" or not isinstance(payload, _SimpleCommand):
            continue
        if payload.cmd_subs:
            return False
        for word in payload.words:
            match = _ASSIGNMENT_WORD.fullmatch(word)
            if not match:
                continue
            if match.group("append") == "+=":
                return False
            if match.group("name") == name:
                val = match.group("value")
                base = val.replace("\\", "/").rsplit("/", 1)[-1]
                if not val or UNSURE.search(val) or any(ch.isspace() for ch in val) or not _PY_RE.fullmatch(base):
                    return False
                if ("/" in val or "\\" in val) and (".." in val.replace("\\", "/").split("/") or not val.startswith("/")):
                    return False
                seen = True
        head_tok, rest = _head(payload.words)
        if head_tok in {"eval", "declare", "typeset", "source", ".", "for", "select", "mapfile", "readarray"} or head_tok in SHELLS:
            return False
        if head_tok == "printf" and any(arg == "-v" or arg.startswith("-v") for arg in rest):
            return False
        if head_tok == "read" and (
            name == "REPLY"
            or any(re.split(r"[\[\s]", arg)[0] == name for arg in rest)
            or not [a for a in rest if not a.startswith("-")]
        ):
            return False
        saw_cd = saw_cd or head_tok in {"cd", "pushd", "popd"}
        if _simple_head_name(head_tok) == name:
            if payload.heredocs or payload.here_strings or incoming_sep in {"|", "|&"}:
                return False
            calls.append(rest)
        incoming_sep = ""
    if not seen:
        return False
    cur = _head(words)[1]
    if cur not in calls:
        calls.append(cur)
    base_dir = cwd or _CWD.get() or Path.cwd()
    for rest in calls:
        idx = next((j for j, arg in enumerate(rest) if arg not in _PY_FLAGS), len(rest))
        if idx >= len(rest) or rest[idx].startswith("-") or UNSURE.search(rest[idx]):
            return False
        raw = os.path.expanduser(rest[idx])
        if _is_stdin_script_path(raw, base_dir) or (saw_cd and not os.path.isabs(raw)):
            return False
        target = Path(raw) if os.path.isabs(raw) else base_dir / raw
        try:
            fd = os.open(target, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
            with os.fdopen(fd, "rb") as fh:
                st = os.fstat(fh.fileno())
                if not stat.S_ISREG(st.st_mode) or st.st_size > 262144:
                    return False
                data = fh.read(262145)
            src = data.decode("utf-8") if len(data) <= 262144 else None
            if src is None:
                return False
            tree = ast.parse(src)
            if _py_src_has_dynamic_exec(tree) or _python_entries(src):
                return False
        except (OSError, UnicodeDecodeError, SyntaxError, ValueError, Unsure):
            return False
    return True
def _refuse_computed_head(
    head: str,
    words: list[str],
    *,
    cwd: Path | None = None,
    cwd_computed: bool = False,
) -> None:
    """Refuse a head this parser cannot see, except a plain ``$VAR`` with no delete hint.
    ``$(echo rm)``, ``$a$b``, and ``CMD=rm; $CMD file`` stay refused.
    ``"$MVN_BIN" test`` in a command that never names a delete verb does not.
    """
    if not _computed_command_head(head):
        return
    command = _COMMAND.get()
    identifier = _simple_head_name(head)
    has_delete_flag = any(_DELETE_STYLE_FLAG.fullmatch(word) for word in words[1:])
    if (
        re.fullmatch(r"\$(?:_|\w+)(?:\.[A-Za-z_]\w*)+", head)
        and len(words) >= 2
        and words[1].lower()
        in {"-gt", "-ge", "-lt", "-le", "-eq", "-ne", "-match", "-like", "-notmatch", "-notlike", "-in", "-notin", "-contains", "-notcontains"}
        and not _command_has_delete_hint(command)
        and not has_delete_flag
    ):
        return
    if (
        identifier is not None
        and not _command_has_delete_hint(command)
        and not _has_delete_stem(identifier)
        and not has_delete_flag
        and (_computed_head_assignment_safe(command, identifier) or _safe_var_py(command, identifier, words, cwd=cwd, cwd_computed=cwd_computed))
    ):
        return
    if (
        identifier is None
        and not _command_has_delete_hint(command)
        and not has_delete_flag
        and not _joined_expansion_is_delete(head, command)
    ):
        return
    _note_span(words)
    raise Unsure(f"computed command head ({head})")
def _matched_clause(command: str) -> str:
    span = _SPAN.get() or " ".join(command.split())
    if len(span) > 180:
        span = span[:177] + "..."
    return f"matched `{span}`."
def _collapse_leading_slashes(path: str) -> str:
    """``//dev/stdin`` and ``///dev/stdin`` are both ``/dev/stdin`` on Linux.
    ``os.path.normpath`` keeps a leading double slash, so collapse first.
    """
    if path.startswith("//"):
        return "/" + path.lstrip("/")
    return path
def _is_stdin_script_path(path: str, cwd: Path | None = None) -> bool:
    """True when ``source`` / ``.`` would read the script from this process's stdin.
    Leading extra slashes collapse. A relative operand is resolved against
    ``cwd`` when that directory is known (``cd /dev && source stdin``).
    ``cd /dev/fd`` follows the symlink to ``/proc/<pid>/fd``, so ``source 0``
    is also stdin when it is the same open file as ``/dev/fd/0``.
    """
    if not path or "$" in path or "`" in path:
        return False
    candidate = _collapse_leading_slashes(path)
    if cwd is not None and not os.path.isabs(candidate):
        candidate = _collapse_leading_slashes(os.path.join(os.fspath(cwd), candidate))
    normalized = os.path.normpath(candidate)
    if normalized.startswith("//"):
        normalized = _collapse_leading_slashes(normalized)
    if normalized in _STDIN_SCRIPT_PATHS:
        return True
    for known in _STDIN_SCRIPT_PATHS:
        try:
            if os.path.samefile(normalized, known):
                return True
        except OSError:
            continue
    return False
def _dot_script_operand(arguments: list[str]) -> str | None:
    """Filename operand of ``source`` / ``.`` after an optional ``--``."""
    index = 0
    if index < len(arguments) and arguments[index] == "--":
        index += 1
    if index >= len(arguments):
        return None
    return arguments[index]
def _relative_shell_operand(operand: str) -> bool:
    """True when ``source`` / ``.`` resolves ``operand`` against the shell cwd."""
    if not operand or "$" in operand or "`" in operand:
        return False
    return not os.path.isabs(os.path.expanduser(operand))
def _pure_command_sub_body(word: str) -> str | None:
    """Inner script when ``word`` is exactly one ``$(...)`` or backtick command."""
    if word.startswith("$(") and not word.startswith("$(("):
        try:
            end = _scan_balanced_paren(word, 1)
        except ValueError:
            return None
        if end != len(word):
            return None
        return word[2:-1]
    if word.startswith("`"):
        try:
            inner, end = _scan_backtick(word, 0, in_dquote=False)
        except ValueError:
            return None
        if end != len(word):
            return None
        return inner
    return None
def _windows_system_root(system_root: str | None) -> str:
    """``SystemRoot`` on Windows. Tests on other hosts pass ``system_root``."""
    if system_root is not None:
        return system_root
    if os.name == "nt":
        return os.environ.get("SystemRoot", r"C:\Windows")
    return r"C:\Windows"
def _windows_printed_head_is_safe(token: str, system_root: str | None) -> bool:
    """True when a drive path's parent is exactly ``System32`` and the base is safe.
    One trailing ``.exe`` is stripped. ``.cmd`` / ``.bat`` / ``.com``, ADS
    (``name:stream``), trailing dots or spaces, UNC, ``\\\\?\\``, drive-relative
    paths, and subdirectories are refused. Comparison is lexical ``ntpath`` only.
    """
    if not _WIN_DRIVE_ABS.match(token):
        return False
    tail = token[2:]
    for part in re.split(r"[/\\]", tail):
        if not part or part in {".", ".."}:
            continue
        if ":" in part or part.endswith(".") or part.endswith(" "):
            return False
    normalized = ntpath.normpath(_collapse_leading_slashes(token))
    parent = ntpath.dirname(normalized)
    trusted = ntpath.normcase(
        ntpath.normpath(ntpath.join(_windows_system_root(system_root), "System32"))
    )
    if ntpath.normcase(parent) != trusted:
        return False
    base = ntpath.basename(normalized)
    if len(base) >= 4 and base[-4:].casefold() == ".exe":
        base = base[:-4]
    if not base or not re.fullmatch(r"[A-Za-z0-9._+-]+", base):
        return False
    return base in _SAFE_LITERAL_HEADS
def _printed_head_is_safe(token: str, *, system_root: str | None = None) -> bool:
    """True when ``token`` is a read-only command in a trusted location.
    A bare name such as ``ls`` is allowed. ``./ls``, ``../ls``, and ``foo/ls``
    are not. An absolute POSIX path must normalize, with
    ``_collapse_leading_slashes`` and ``posixpath.normpath``, so its parent is
    exactly ``/bin`` or ``/usr/bin``. A Windows drive path is trusted only on
    Windows, or when ``system_root`` is injected for a lexical test. On POSIX
    ``C:/Windows/System32/ls.exe`` is a relative path and is refused. Never
    resolves the filesystem and never uses a prefix check.
    """
    if _WIN_DRIVE_ABS.match(token):
        if os.name != "nt" and system_root is None:
            return False
        return _windows_printed_head_is_safe(token, system_root)
    if not re.fullmatch(r"[A-Za-z0-9._+/-]+", token):
        return False
    if (("/" in token) or token.startswith(".")) and not posixpath.isabs(token):
        return False
    if posixpath.isabs(token):
        normalized = posixpath.normpath(_collapse_leading_slashes(token))
        if posixpath.dirname(normalized) not in _POSIX_TRUSTED_BIN_DIRS:
            return False
        base = posixpath.basename(normalized)
    else:
        base = posixpath.basename(token)
    if not base or base in {".", ".."} or not re.fullmatch(r"[A-Za-z0-9._+-]+", base):
        return False
    return base in _SAFE_LITERAL_HEADS
def _literal_stdio_command(inner: str) -> str | None:
    """Word printed by one literal ``echo`` or ``printf``, with no other syntax.
    ``echo ls`` and ``printf echo`` qualify. A second command (``echo r; echo m``),
    a format (``printf '%s%s' r m``), a redirection, or any ``$`` / backtick does not.
    """
    if "<" in inner or ">" in inner:
        return None
    try:
        events = _parse_shell(inner)
    except ValueError:
        return None
    commands: list[_SimpleCommand] = []
    for kind, payload in events:
        if kind == "sep":
            if payload == "\n":
                continue
            return None
        if kind != "cmd" or not isinstance(payload, _SimpleCommand):
            return None
        if payload.words or payload.cmd_subs or payload.heredocs or payload.here_strings:
            commands.append(payload)
    if len(commands) != 1:
        return None
    cmd = commands[0]
    if cmd.cmd_subs or cmd.heredocs or cmd.here_strings:
        return None
    if any("$" in word or "`" in word or _is_process_sub_word(word) for word in cmd.words):
        return None
    head, rest = _head(cmd.words)
    if head not in {"echo", "printf"} or len(rest) != 1:
        return None
    token = rest[0]
    if not token or token.startswith("-") or any(ch.isspace() for ch in token):
        return None
    if "\\" in token or "%" in token:
        return None
    return token
def _trusted_command_sub_head(word: str) -> str | None:
    """Read-only command name printed by ``$(echo ls)`` / ``$(printf echo)``, else None.
    The printed basename must be on ``_SAFE_LITERAL_HEADS``. ``$(echo perl)``,
    ``$(echo ruby)``, ``$(echo node)``, ``$(echo rm)``, and ``$(echo r; echo m)``
    return None so the raw substitution stays a computed head.
    """
    inner = _pure_command_sub_body(word)
    if inner is None:
        return None
    printed = _literal_stdio_command(inner)
    if printed is None or not _printed_head_is_safe(printed):
        return None
    return printed
def _echo_escape_option(token: str) -> bool:
    """True when ``token`` is an ``echo`` cluster that includes ``-e`` or ``-E``.
    ``-ne`` and ``-en`` count. ``-n`` alone does not.
    """
    return bool(_ECHO_OPTION.fullmatch(token) and any(char in "eE" for char in token[1:]))
def _active_brace_operand(command: _SimpleCommand, arguments: list[str]) -> bool:
    """True when an argument still has an unquoted brace expansion."""
    masks = _suffix_masks(command.words, arguments, command.word_masks)
    return any(_brace_expansion_is_active(item, mask) for item, mask in _zip_masks(arguments, masks))
def _literal_echo_printf_text(command: _SimpleCommand) -> str | object | None:
    """Stdout of one ``echo`` or ``printf``, when a pipe feeds it to a shell.
    ``None`` means the command is not ``echo`` or ``printf``. ``_NOT_LITERAL``
    means it is, but the text is computed or not a proven literal. A string is
    the proven text (``echo 'rm -f only.txt'`` and ``printf '%s' 'rm -f only.txt'``).
    ``echo -e`` / ``-E`` (including ``-ne`` and ``-en``), a backslash in an
    ``echo`` operand, or an active unquoted brace expansion is not literal.
    Quoted braces stay the literal characters.
    """
    head, rest = _head(command.words)
    if head not in {"echo", "printf"}:
        return None
    if command.cmd_subs or command.heredocs or command.here_strings:
        return _NOT_LITERAL
    if any("$" in item or "`" in item for item in rest):
        return _NOT_LITERAL
    if rest and _active_brace_operand(command, rest):
        return _NOT_LITERAL
    if head == "echo":
        args: list[str] = []
        for item in rest:
            if not args and _ECHO_OPTION.fullmatch(item):
                if _echo_escape_option(item):
                    return _NOT_LITERAL
                continue
            if "\\" in item:
                return _NOT_LITERAL
            args.append(item)
        return " ".join(args)
    if len(rest) == 1 and "%" not in rest[0] and "\\" not in rest[0]:
        return rest[0]
    if rest and rest[0] in _PRINTF_STRING_FORMATS:
        printed = rest[1:]
        if printed and all("%" not in item and "\\" not in item for item in printed):
            if rest[0] == "%s":
                return "".join(printed)
            return "\n".join(printed)
    return _NOT_LITERAL
def _is_process_sub_word(word: str) -> bool:
    return word.startswith("<(") or word.startswith(">(")
def _zip_masks(arguments: list[str], masks: list[str] | None) -> list[tuple[str, str | None]]:
    """Pair each argument with its quote mask. A missing mask fails closed later."""
    if masks is None or len(masks) != len(arguments):
        return [(item, None) for item in arguments]
    return list(zip(arguments, masks))
def _suffix_masks(arguments: list[str], rest: list[str], masks: list[str] | None) -> list[str] | None:
    """Quote masks for ``rest`` when it is a tail of ``arguments``."""
    if masks is None or len(masks) != len(arguments):
        return None
    start = len(arguments) - len(rest)
    if arguments[start:] != rest:
        return None
    return masks[start:]
def _rm_targets(arguments: list[str], masks: list[str] | None = None) -> list[tuple[str, str | None]]:
    targets = _operands(arguments, masks)
    if not targets:
        raise Unsure("rm without a target")
    return targets
def _find_targets(arguments: list[str], masks: list[str] | None = None) -> list[tuple[str, str | None]]:
    deletes = "-delete" in arguments or any(
        item == "-exec" and index + 1 < len(arguments) and os.path.basename(arguments[index + 1]) in {"rm", "rmdir", "unlink", "shred"}
        for index, item in enumerate(arguments)
    ) or "-execdir" in arguments
    if not deletes:
        return []
    roots = []
    for item, mask in _zip_masks(arguments, masks):
        if item.startswith(("-", "(", "!")):
            break
        roots.append((item, mask))
    return roots or [(".", None)]
def _drop_git_options(
    arguments: list[str], masks: list[str] | None = None
) -> list[tuple[str, str | None]]:
    kept: list[tuple[str, str | None]] = []
    skip = False
    for item, mask in _zip_masks(arguments, masks):
        if skip:
            skip = False
            continue
        if item in {"-C", "-c", "--git-dir", "--work-tree"}:
            skip = True
            continue
        kept.append((item, mask))
    return kept
def _git_clean_targets(
    arguments: list[tuple[str, str | None]],
) -> list[tuple[str, str | None]] | None:
    words = [pair for pair in arguments if not pair[0].startswith("-")]
    if not words or words[0][0] != "clean":
        return None
    flags = "".join(item for item, _mask in arguments if item.startswith("-") and not item.startswith("--"))
    flat = [item for item, _mask in arguments]
    if "n" in flags or "--dry-run" in flat:
        return []
    if "--" in flat:
        tail = arguments[flat.index("--") + 1 :]
        return tail or [(".", None)]
    return words[1:] or [(".", None)]
def _git_worktree_remove_targets(
    arguments: list[tuple[str, str | None]],
) -> tuple[list[tuple[str, str | None]], bool]:
    """Return ``(worktree_paths, forced)`` for one ``git worktree remove`` argv (#489).
    A shell loop is already split into one argv per iteration, including
    ``git worktree remove --force "$path"``. Computed operands stay in the
    list. Expanding them raises ``Unsure``; the hook protocol names that
    refusal instead of collapsing to invalid JSON (#590).
    """
    words = [pair for pair in arguments if not pair[0].startswith("-")]
    if len(words) < 2 or words[0][0] != "worktree" or words[1][0] != "remove":
        return [], False
    forced = any(
        item == "--force" or (item.startswith("-") and not item.startswith("--") and "f" in item)
        for item, _mask in arguments
    )
    flat = [item for item, _mask in arguments]
    if "--" in flat:
        tail = arguments[flat.index("--") + 1 :]
        return tail, forced
    return words[2:], forced
def _git_branch_force_delete_targets(
    arguments: list[tuple[str, str | None]],
) -> list[str]:
    """Return branch names targeted by ``git branch -D`` / ``--delete --force`` (#489)."""
    words = [pair[0] for pair in arguments if not pair[0].startswith("-")]
    if not words or words[0] != "branch":
        return []
    flags = [item for item, _mask in arguments if item.startswith("-")]
    has_big_d = any(
        not flag.startswith("--") and "D" in flag[1:]
        for flag in flags
    )
    has_delete_and_force = (
        ("--delete" in flags or any(not flag.startswith("--") and "d" in flag[1:] for flag in flags))
        and ("--force" in flags or any(not flag.startswith("--") and "f" in flag[1:] for flag in flags))
    )
    if not (has_big_d or has_delete_and_force):
        return []
    if "--" in [item for item, _mask in arguments]:
        flat = [item for item, _mask in arguments]
        return [item for item, _mask in arguments[flat.index("--") + 1 :]]
    return words[1:]
def _is_python(head: str) -> bool:
    return head == "py" or head.startswith("python")
def _python_code_from_args(arguments: list[str]) -> str | None:
    """Return the inline source string from python ``-c`` args, or None."""
    index = 0
    while index < len(arguments):
        item = arguments[index]
        if item == "-c":
            return arguments[index + 1] if index + 1 < len(arguments) else ""
        if item.startswith("-c") and len(item) > 2:
            return item[2:]
        if item in {"-m", "-", "--"}:
            return None
        if item in {"-W", "-X", "--check-hash-based-pycs"}:
            index += 2
            continue
        if item.startswith("-"):
            index += 1
            continue
        return None
    return None
def _shell_c_script(arguments: list[str]) -> str | None:
    """Return the inline script string from ``sh/bash -c`` (including combined flags like ``-ec``)."""
    index = 0
    while index < len(arguments):
        item = arguments[index]
        if item == "--":
            return None
        if item in {"-o", "+o"}:
            index += 2
            continue
        if item == "-c":
            return arguments[index + 1] if index + 1 < len(arguments) else None
        if item.startswith("-") and not item.startswith("--") and "c" in item[1:]:
            return arguments[index + 1] if index + 1 < len(arguments) else None
        if item.startswith(("-", "+")):
            index += 1
            continue
        return None
    return None
def _is_strict_noexec_shell_check(arguments: list[str], quote_masks: list[str] | None = None) -> bool:
    """True only for non-executing ``-n`` shell checks on literal, non-expanding operands (#1347)."""
    if quote_masks is not None and len(quote_masks) != len(arguments):
        return False
    saw_noexec, options, operands = False, True, 0
    for idx, token in enumerate(arguments):
        if not token or any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in token):
            return False
        mask = quote_masks[idx] if quote_masks is not None else "0" * len(token)
        if len(mask) != len(token) or any(ch in "*?[]{}" and flag == "0" for ch, flag in zip(token, mask)):
            return False
        if (token[0] in "= ~" and token[0] != " " and mask[0] == "0") or any(token[i : i + 2] == "=(" and mask[i : i + 2] == "00" for i in range(len(token) - 1)):
            return False
        if options and token == "--":
            options = False
            continue
        if options and token.startswith(("--", "+")):
            return False
        if options and token.startswith("-") and len(token) > 1:
            chars = set(token[1:])
            if not chars <= {"n", "e", "u", "v", "x"}:
                return False
            saw_noexec = saw_noexec or ("n" in chars)
            continue
        options = False
        if token == "-" or UNSURE.search(token):
            return False
        operands += 1
    return saw_noexec and operands > 0
def _shell_options_request_noexec(arguments: list[str]) -> bool:
    """True when a shell option (before ``--`` or first operand) requests ``-n`` / ``--noexec``."""
    index = 0
    while index < len(arguments):
        tok = arguments[index]
        if tok == "--":
            return False
        if tok in {"-o", "+o"}:
            if index + 1 < len(arguments) and arguments[index + 1] == "noexec":
                return True
            index += 2
            continue
        if tok == "--noexec" or (tok.startswith("-") and not tok.startswith("--") and "n" in tok[1:]):
            return True
        if tok.startswith(("-", "+")) and len(tok) > 1:
            index += 1
            continue
        return False
    return False
def _cd_target(arguments: list[str]) -> str:
    """First path operand to ``cd`` / ``pushd``, skipping standard flags."""
    options = True
    for item in arguments:
        if options and item == "--":
            options = False
            continue
        if options and item == "-":
            return "-"
        if options and item.startswith("-"):
            continue
        return item
    return "~"
def _needs_computed_cwd(raw_paths: list[str]) -> bool:
    """True when a delete operand is resolved against the shell's current directory.
    Absolute paths (and ``~`` paths) do not use the cwd, so a prior ``cd "$T"``
    does not make them ambiguous. Relative operands and ``$``/command
    substitutions do.
    """
    for raw in raw_paths:
        if UNSURE.search(raw):
            return True
        expanded = os.path.expanduser(raw)
        if not os.path.isabs(expanded):
            return True
    return False
def _git_effective_cwd(arguments: list[str], cwd: Path, cwd_computed: bool) -> tuple[Path, bool]:
    """Resolve ``git -C <dir>`` locally without leaking cwd changes to later commands."""
    eff_cwd, eff_computed = cwd, cwd_computed
    index = 0
    while index < len(arguments):
        item = arguments[index]
        if item == "-C" and index + 1 < len(arguments):
            target = arguments[index + 1]
            if UNSURE.search(target):
                eff_computed = True
            else:
                expanded = os.path.expanduser(target)
                if os.path.isabs(expanded):
                    eff_cwd = Path(expanded).resolve()
                    eff_computed = False
                elif eff_computed:
                    eff_computed = True
                else:
                    eff_cwd = (eff_cwd / expanded).resolve()
            index += 2
            continue
        if item in {"-c", "--git-dir", "--work-tree"}:
            index += 2
            continue
        if not item.startswith("-"):
            break
        index += 1
    return eff_cwd, eff_computed
def _ast_is_path_ctor(func: ast.AST, path_ctors: set[str], pathlib_mods: set[str]) -> bool:
    if isinstance(func, ast.Name):
        return func.id in path_ctors
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
        return func.value.id in pathlib_mods and func.attr in _PATH_CTORS
    return False
def _ast_literal_path(node: ast.AST, path_ctors: set[str], pathlib_mods: set[str]) -> str | None:
    """Resolve a literal string or literal Path(...) expression in Python AST."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Call) and not node.keywords and _ast_is_path_ctor(node.func, path_ctors, pathlib_mods):
        if not node.args:
            return "."
        parts: list[str] = []
        for arg in node.args:
            part = _ast_literal_path(arg, path_ctors, pathlib_mods)
            if part is None:
                return None
            parts.append(part)
        return os.path.join(*parts) if len(parts) > 1 else parts[0]
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        left = _ast_literal_path(node.left, path_ctors, pathlib_mods)
        right = _ast_literal_path(node.right, path_ctors, pathlib_mods)
        if left is not None and right is not None:
            return os.path.join(left, right)
    return None
def _call_path_arg(node: ast.Call) -> ast.AST | None:
    if node.args:
        return node.args[0]
    for kw in node.keywords:
        if kw.arg == "path":
            return kw.value
    return None
def _fold_joined_str(node: ast.JoinedStr) -> str | None:
    parts: list[str] = []
    for value in node.values:
        if isinstance(value, ast.Constant) and isinstance(value.value, str):
            parts.append(value.value)
            continue
        if not isinstance(value, ast.FormattedValue):
            return None
        if value.conversion != -1 or value.format_spec is not None:
            return None
        folded = _fold_const_str(value.value)
        if folded is None:
            return None
        parts.append(folded)
    return "".join(parts)
def _fold_join_call(node: ast.Call) -> str | None:
    """Fold ``''.join([...])`` and ``str.join('', [...])`` of constant strings."""
    if node.keywords:
        return None
    func = node.func
    sep: str | None = None
    seq: ast.AST | None = None
    if isinstance(func, ast.Attribute) and func.attr == "join" and len(node.args) == 1:
        sep = _fold_const_str(func.value)
        seq = node.args[0]
    elif (
        isinstance(func, ast.Attribute)
        and func.attr == "join"
        and isinstance(func.value, ast.Name)
        and func.value.id == "str"
        and len(node.args) == 2
    ):
        sep = _fold_const_str(node.args[0])
        seq = node.args[1]
    if sep is None or seq is None or not isinstance(seq, (ast.List, ast.Tuple)):
        return None
    parts: list[str] = []
    for elt in seq.elts:
        if isinstance(elt, ast.Starred):
            return None
        piece = _fold_const_str(elt)
        if piece is None:
            return None
        parts.append(piece)
    return sep.join(parts)
def _apply_simple_format(fmt: str, args: list[str]) -> str | None:
    """Fold ``'{}'.format('remove')`` when every placeholder is ``{}`` or ``{index}``."""
    out: list[str] = []
    auto = 0
    index = 0
    limit = len(fmt)
    while index < limit:
        char = fmt[index]
        if char == "}":
            if index + 1 < limit and fmt[index + 1] == "}":
                out.append("}")
                index += 2
                continue
            return None
        if char != "{":
            out.append(char)
            index += 1
            continue
        if index + 1 < limit and fmt[index + 1] == "{":
            out.append("{")
            index += 2
            continue
        end = fmt.find("}", index + 1)
        if end == -1:
            return None
        field = fmt[index + 1 : end]
        if field and not field.isdigit():
            return None
        slot = auto if field == "" else int(field)
        if field == "":
            auto += 1
        if slot >= len(args):
            return None
        out.append(args[slot])
        index = end + 1
    return "".join(out)
def _fold_format_call(node: ast.Call) -> str | None:
    func = node.func
    if node.keywords or not isinstance(func, ast.Attribute) or func.attr != "format":
        return None
    fmt = _fold_const_str(func.value)
    if fmt is None:
        return None
    args: list[str] = []
    for arg in node.args:
        if isinstance(arg, ast.Starred):
            return None
        piece = _fold_const_str(arg)
        if piece is None:
            return None
        args.append(piece)
    return _apply_simple_format(fmt, args)
def _apply_percent_s(fmt: str, args: list[str]) -> str | None:
    """Fold ``'%s%s' % ('rem', 'ove')``. Any conversion other than ``%s`` / ``%%`` fails."""
    out: list[str] = []
    index = 0
    arg_index = 0
    limit = len(fmt)
    while index < limit:
        if fmt[index] != "%":
            out.append(fmt[index])
            index += 1
            continue
        if index + 1 >= limit:
            return None
        kind = fmt[index + 1]
        if kind == "%":
            out.append("%")
            index += 2
            continue
        if kind != "s" or arg_index >= len(args):
            return None
        out.append(args[arg_index])
        arg_index += 1
        index += 2
    if arg_index != len(args):
        return None
    return "".join(out)
def _fold_percent(node: ast.BinOp) -> str | None:
    fmt = _fold_const_str(node.left)
    if fmt is None:
        return None
    right = node.right
    nodes = right.elts if isinstance(right, ast.Tuple) else [right]
    args: list[str] = []
    for arg in nodes:
        if isinstance(arg, ast.Starred):
            return None
        piece = _fold_const_str(arg)
        if piece is None:
            return None
        args.append(piece)
    return _apply_percent_s(fmt, args)
def _fold_const_str(node: ast.AST) -> str | None:
    """Fold a constant string expression. None means it is not a proven string."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left = _fold_const_str(node.left)
        right = _fold_const_str(node.right)
        if left is None or right is None:
            return None
        return left + right
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod):
        return _fold_percent(node)
    if isinstance(node, ast.JoinedStr):
        return _fold_joined_str(node)
    if isinstance(node, ast.Call):
        folded = _fold_join_call(node)
        if folded is not None:
            return folded
        return _fold_format_call(node)
    return None
def _getattr_arg(node: ast.Call, index: int, keyword: str) -> ast.AST | None:
    if len(node.args) > index:
        return node.args[index]
    for kw in node.keywords:
        if kw.arg == keyword:
            return kw.value
    return None
def _is_plain_attr_lookup(node: ast.AST) -> bool:
    """A variable lookup, not a constructed string. ``getattr(obj, key)`` is plain."""
    return isinstance(node, (ast.Name, ast.Attribute, ast.Subscript))
def _is_known_py_delete_receiver(
    node: ast.AST,
    os_mods: set[str],
    shutil_mods: set[str],
    pathlib_mods: set[str],
    path_ctors: set[str],
) -> bool:
    """``os`` / ``shutil`` / ``pathlib`` / ``Path`` / ``Path(...)``, including aliases."""
    if isinstance(node, ast.Name):
        return node.id in os_mods or node.id in shutil_mods or node.id in pathlib_mods or node.id in path_ctors
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
        return node.value.id in pathlib_mods and node.attr in _PATH_CTORS
    return isinstance(node, ast.Call) and _ast_is_path_ctor(node.func, path_ctors, pathlib_mods)
def _is_getattr_call(func: ast.AST, getattr_names: set[str], builtin_mods: set[str]) -> bool:
    """Bare ``getattr``, ``builtins.getattr``, or an import alias of either."""
    return _is_getattr_value(func, getattr_names, builtin_mods)
def _is_object_getattribute(node: ast.AST, builtin_mods: set[str]) -> bool:
    """``object.__getattribute__`` or ``builtins.object.__getattribute__``.
    The call is two arguments, the same shape as ``getattr(obj, name)``.
    """
    if not isinstance(node, ast.Attribute) or node.attr != "__getattribute__":
        return False
    value = node.value
    if isinstance(value, ast.Name) and value.id == "object":
        return True
    return (
        isinstance(value, ast.Attribute)
        and value.attr == "object"
        and isinstance(value.value, ast.Name)
        and value.value.id in builtin_mods
    )
def _is_getattr_value(node: ast.AST, getattr_names: set[str], builtin_mods: set[str]) -> bool:
    """True when ``node`` is ``getattr`` or a simple alias such as ``g = getattr``."""
    if isinstance(node, ast.Name):
        return node.id in getattr_names
    if _is_object_getattribute(node, builtin_mods):
        return True
    return (
        isinstance(node, ast.Attribute)
        and node.attr == "getattr"
        and isinstance(node.value, ast.Name)
        and node.value.id in builtin_mods
    )
def _is_vars_value(
    node: ast.AST,
    vars_names: set[str],
    builtin_mods: set[str],
    getattr_names: set[str] | None = None,
) -> bool:
    """True when ``node`` evaluates to the ``vars`` builtin.
    Covers ``vars``, ``v = vars``, ``(v := vars)``, ``builtins.vars``,
    ``__builtins__['vars']`` / ``builtins['vars']`` (folded keys included),
    ``getattr(builtins, 'vars')``, ``vars.__call__``,
    ``builtins.__dict__['vars']``, ``getattr(builtins, '__dict__')['vars']``,
    and ``getattr(vars, '__call__')``.
    """
    getters = getattr_names if getattr_names is not None else {"getattr"}
    if isinstance(node, ast.Name):
        return node.id in vars_names
    if isinstance(node, ast.NamedExpr):
        return _is_vars_value(node.value, vars_names, builtin_mods, getters)
    if isinstance(node, ast.Subscript) and _fold_const_str(node.slice) == "vars":
        base = node.value
        if isinstance(base, ast.Name) and base.id in builtin_mods:
            return True
        if (
            isinstance(base, ast.Attribute)
            and base.attr == "__dict__"
            and isinstance(base.value, ast.Name)
            and base.value.id in builtin_mods
        ):
            return True
        if isinstance(base, ast.Call) and _is_getattr_call(base.func, getters, builtin_mods):
            receiver = _getattr_arg(base, 0, "object")
            attr = _getattr_arg(base, 1, "name")
            return (
                isinstance(receiver, ast.Name)
                and receiver.id in builtin_mods
                and _fold_const_str(attr) == "__dict__"
            )
        return False
    if isinstance(node, ast.Call) and _is_getattr_call(node.func, getters, builtin_mods):
        receiver = _getattr_arg(node, 0, "object")
        attr = _getattr_arg(node, 1, "name")
        folded = _fold_const_str(attr)
        if (
            folded == "__call__"
            and receiver is not None
            and _is_vars_value(receiver, vars_names, builtin_mods, getters)
        ):
            return True
        return (
            isinstance(receiver, ast.Name)
            and receiver.id in builtin_mods
            and folded == "vars"
        )
    if not isinstance(node, ast.Attribute):
        return False
    if node.attr == "__call__":
        return _is_vars_value(node.value, vars_names, builtin_mods, getters)
    return (
        node.attr == "vars"
        and isinstance(node.value, ast.Name)
        and node.value.id in builtin_mods
    )
def _is_indirect_getattr_delete(
    node: ast.Call,
    os_mods: set[str],
    shutil_mods: set[str],
    pathlib_mods: set[str],
    path_ctors: set[str],
    getattr_names: set[str],
    builtin_mods: set[str],
) -> bool:
    """``getattr(obj, "remove"|"unlink"|"rmtree"|"rmdir"|"removedirs")``, folded strings too.
    ``builtins.getattr``, ``__builtins__.getattr``, ``import builtins as b``,
    ``from builtins import getattr as ga``, and a simple ``g = getattr``
    assignment match a bare ``getattr``.
    ``getattr(os, 'rem' + 'ove')``, f-strings, and ``''.join([...])`` count.
    An unfoldable name on ``os`` / ``shutil`` / ``pathlib`` / ``Path(...)`` is refused.
    ``getattr(os, 'getcwd')`` and ``getattr(obj, key)`` are not.
    """
    if not _is_getattr_call(node.func, getattr_names, builtin_mods):
        return False
    attr = _getattr_arg(node, 1, "name")
    if attr is None:
        return False
    folded = _fold_const_str(attr)
    if folded is not None:
        return folded in _INDIRECT_PY_DELETES
    receiver = _getattr_arg(node, 0, "object")
    if receiver is not None and _is_known_py_delete_receiver(
        receiver, os_mods, shutil_mods, pathlib_mods, path_ctors
    ):
        return True
    return not _is_plain_attr_lookup(attr)
_DICT_LOOKUP_ATTRS = frozenset({"get", "pop", "setdefault", "__getitem__"})
def _module_dict_subscript(func: ast.AST, os_mods: set[str], shutil_mods: set[str]) -> tuple[str, ast.AST] | None:
    """``os.__dict__[key]`` / ``shutil.__dict__[key]``, including import aliases."""
    if not isinstance(func, ast.Subscript):
        return None
    value = func.value
    if not isinstance(value, ast.Attribute) or value.attr != "__dict__":
        return None
    base = value.value
    if not isinstance(base, ast.Name):
        return None
    if base.id in os_mods:
        return "os", func.slice
    if base.id in shutil_mods:
        return "shutil", func.slice
    return None
def _module_kind_name(name: str, os_mods: set[str], shutil_mods: set[str]) -> str | None:
    if name in os_mods:
        return "os"
    if name in shutil_mods:
        return "shutil"
    return None
def _vars_invocation_shape(
    node: ast.Call,
    os_mods: set[str],
    shutil_mods: set[str],
    getattr_names: set[str],
    builtin_mods: set[str],
    vars_names: set[str],
) -> str:
    """``zero``, ``plain``, ``ambiguous``, or ``""`` when ``node`` is not ``vars(...)``.
    ``vars()`` is ``zero``. ``vars(os)`` / ``vars(shutil)`` with one plain name
    is ``plain``. A star, a keyword, or any other argument is ``ambiguous``.
    """
    if not _is_vars_value(node.func, vars_names, builtin_mods, getattr_names):
        return ""
    if node.keywords or any(isinstance(arg, ast.Starred) for arg in node.args):
        return "ambiguous"
    if not node.args:
        return "zero"
    if (
        len(node.args) == 1
        and isinstance(node.args[0], ast.Name)
        and _module_kind_name(node.args[0].id, os_mods, shutil_mods) is not None
    ):
        return "plain"
    return "ambiguous"
def _ambiguous_vars_lookup(
    node: ast.AST,
    os_mods: set[str],
    shutil_mods: set[str],
    getattr_names: set[str],
    builtin_mods: set[str],
    vars_names: set[str],
) -> bool:
    """True when a non-plain ``vars(...)`` result is subscripted or dict-called."""
    target: ast.AST | None = None
    if isinstance(node, ast.Subscript):
        target = node.value
    elif (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in _DICT_LOOKUP_ATTRS
    ):
        target = node.func.value
    if not isinstance(target, ast.Call):
        return False
    return (
        _vars_invocation_shape(
            target, os_mods, shutil_mods, getattr_names, builtin_mods, vars_names
        )
        == "ambiguous"
    )
def _vars_or_getattr_module_dict(
    node: ast.AST,
    os_mods: set[str],
    shutil_mods: set[str],
    getattr_names: set[str],
    builtin_mods: set[str],
    vars_names: set[str] | None = None,
) -> str | None:
    """``vars(os)`` and ``getattr(os, '__dict__')`` are that module's ``__dict__``.
    ``vars`` includes aliases (``v = vars``, ``from builtins import vars as v``)
    and ``builtins.vars`` / ``__builtins__.vars``. ``vars()`` with no argument is not.
    """
    if not isinstance(node, ast.Call):
        return None
    names = vars_names if vars_names is not None else {"vars"}
    if _is_vars_value(node.func, names, builtin_mods, getattr_names) and len(node.args) == 1:
        arg = node.args[0]
        if isinstance(arg, ast.Name):
            return _module_kind_name(arg.id, os_mods, shutil_mods)
        return None
    if not _is_getattr_call(node.func, getattr_names, builtin_mods):
        return None
    receiver = _getattr_arg(node, 0, "object")
    attr = _getattr_arg(node, 1, "name")
    if not isinstance(receiver, ast.Name) or _fold_const_str(attr) != "__dict__":
        return None
    return _module_kind_name(receiver.id, os_mods, shutil_mods)
def _dict_object_kind(
    node: ast.AST,
    os_mods: set[str],
    shutil_mods: set[str],
    dict_aliases: dict[str, str],
    getattr_names: set[str],
    builtin_mods: set[str],
    vars_names: set[str] | None = None,
) -> str | None:
    """``os.__dict__`` / ``shutil.__dict__``, ``vars``, ``getattr``, or an alias."""
    found = _vars_or_getattr_module_dict(
        node, os_mods, shutil_mods, getattr_names, builtin_mods, vars_names
    )
    if found is not None:
        return found
    if isinstance(node, ast.Name):
        return dict_aliases.get(node.id)
    if not isinstance(node, ast.Attribute) or node.attr != "__dict__":
        return None
    base = node.value
    if not isinstance(base, ast.Name):
        return None
    return _module_kind_name(base.id, os_mods, shutil_mods)
def _dict_key_arg(node: ast.Call) -> ast.AST | None:
    """Positional key, otherwise the ``key=`` keyword. ``.get(key='getcwd')`` counts."""
    if node.args:
        return node.args[0]
    for keyword in node.keywords:
        if keyword.arg == "key":
            return keyword.value
    return None
