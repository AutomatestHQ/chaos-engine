"""Shell-command parsing for operation-boundary checks."""

from __future__ import annotations

import re

class _LazyPattern:
    """Compile this pattern on first use so other rule groups stay unbuilt."""

    __slots__ = ("_pattern", "_flags", "_compiled")

    def __init__(self, pattern, flags=0):
        self._pattern = pattern
        self._flags = flags
        self._compiled = None

    def _get(self):
        compiled = self._compiled
        if compiled is None:
            compiled = re.compile(self._pattern, self._flags)
            self._compiled = compiled
        return compiled

    def __getattr__(self, name):
        return getattr(self._get(), name)



# `set +e` is a separate shell statement, so it is not part of the git push
# statement. Any plus argument on the push statement is a force refspec.
# A short option cluster that contains f counts only on that statement (#7901).
# The cluster may end at a substitution closer or a redirect, not only at whitespace.
_FORCE = _LazyPattern(
    r"""(--force(?=$|[\s;|&)<>\\"'`])|--force-with-lease(?=$|[\s;|&)<>\\"'`=])|--force-if-includes(?=$|[\s;|&)<>\\"'`])"""
    r"|(?:^|\s|\\_)-[A-Za-z]*f[A-Za-z]*(?=[\s)|`<>]|$|\\_)"
    r"|\s\+\S+)"
)
_REMOTE_ADD = _LazyPattern(r"\bgit\s+remote\s+add\b")
_DELETE = _LazyPattern(r"\b(?:delete|cleanup)\b", re.I)
_DELETE_CODE = _LazyPattern(r"(?:--delete-code|--code)\s+\S+|DELETE_CODE=\S+", re.I)
# Documented owner-paste consumption is the check tool, not a relay (#7991).
# Basename is exactly tool.py (not mytool.py). Subcommand is delete-check
# plus space or end (not delete-check-extra). _UNSAFE_ARG still fails closed.
_DELETE_CHECK_INVOCATION = _LazyPattern(
    r"^(?:[A-Za-z_][A-Za-z0-9_]*=\S+\s+)*(?:(?:python3?|py(?:\s+-3)?)\s+)?"
    r"(?:[^\s=]+/)*tool\.py\s+delete-check(?:\s|$)"
)
_PUSH = _LazyPattern(r"\bgit\s+push\b")
_FORCE_WORD = _LazyPattern(
    r"""--force(?:-with-lease(?=$|[\s;|&)<>\\"'`=])|-if-includes(?=$|[\s;|&)<>\\"'`])|(?=$|[\s;|&)<>\\"'`]))"""
)
_ASSIGN = _LazyPattern(
    r"^(?:(?:builtin|command)(?:\s+(?:--|\-\S+))*\s+)*(?:set\s+--(?=\s|$)|"
    r"(?:(?:declare|export|local|readonly|typeset)(?:\s+(?:--|\-[A-Za-z]+))*\s+)?"
    r"[A-Za-z_][A-Za-z0-9_]*\+?=)"
)
_BURIED_ASSIGN = _LazyPattern(
    r"(?:declare|export|local|readonly|typeset)(?:\s+(?:--|\-[A-Za-z]+))*\s+"
    r"[A-Za-z_][A-Za-z0-9_]*\+?="
    r"|printf\s+-v\s+[A-Za-z_][A-Za-z0-9_]*\b"
)
_APPROVE_ONLY = _LazyPattern(
    r"^(?:python3?|py(?:\s+-3)?)\s+\S*tool\.py\s+force-push-approve\s+--\s+\S"
)
_UNSAFE_ARG = _LazyPattern(r"[$`\\;&|<>\n\r()]")


def _normalized(command: str) -> str:
    return " ".join((command or "").split())


def _shell_statements(command: str) -> list[str]:
    """Split on unquoted newlines and on ``&&``, ``||``, ``;``, ``|``, and ``&``.

    A quoted ref, ``$(...)``, ``${...}``, a backtick command, a here-document
    body, or a backslash-newline continuation keeps its separators.
    """
    parts: list[str] = []
    buf: list[str] = []
    quote = ""
    pending: list[tuple[str, bool]] = []
    index = 0

    def append_quoted(mark: str, cursor: int) -> int:
        buf.append(command[cursor])
        cursor += 1
        while cursor < len(command):
            buf.append(command[cursor])
            if command[cursor] == mark and (mark == "'" or not _escaped(command, cursor)):
                return cursor + 1
            cursor += 1
        return cursor

    while index < len(command):
        char = command[index]
        if quote:
            buf.append(char)
            if char == quote and (quote == "'" or not _escaped(command, index)):
                quote = ""
            index += 1
            continue
        if pending and char in "\n\r":
            buf.append(char)
            index += 1
            if char == "\r" and index < len(command) and command[index] == "\n":
                buf.append("\n")
                index += 1
            while pending:
                delim, strip_tabs = pending.pop(0)
                index = _consume_heredoc(command, index, delim, buf, strip_tabs)
            parts.append("".join(buf))
            buf = []
            continue
        if char in {"'", '"'}:
            quote = char
            buf.append(char)
            index += 1
            continue
        if command.startswith("$(", index):
            depth = 1
            buf.append("$(")
            index += 2
            while index < len(command) and depth:
                if command[index] in {"'", '"'}:
                    index = append_quoted(command[index], index)
                    continue
                buf.append(command[index])
                if command[index] == "(":
                    depth += 1
                elif command[index] == ")":
                    depth -= 1
                index += 1
            continue
        if command.startswith("${", index):
            end = _matching_brace(command, index)
            buf.append(command[index:end])
            index = end
            continue
        if char == "`":
            index = append_quoted("`", index)
            continue
        if command.startswith("\\\r\n", index) or command.startswith("\\\n", index):
            step = 3 if command.startswith("\\\r\n", index) else 2
            buf.append(command[index : index + step])
            index += step
            continue
        if command.startswith("<<", index):
            start = index
            found = _heredoc_delimiter(command, index)
            if found is not None:
                delim, end = found
                buf.append(command[index:end])
                index = end
                pending.append((delim, command.startswith("<<-", start)))
                continue
        if char in "\n\r":
            parts.append("".join(buf))
            buf = []
            index += 1
            if char == "\r" and index < len(command) and command[index] == "\n":
                index += 1
            continue
        if command.startswith("&&", index) or command.startswith("||", index):
            parts.append("".join(buf))
            buf = []
            index += 2
            continue
        if command.startswith("|&", index):
            parts.append("".join(buf))
            buf = []
            index += 2
            continue
        if command.startswith("&>>", index):
            buf.append("&>>")
            index += 3
            continue
        if command.startswith("&>", index):
            buf.append("&>")
            index += 2
            continue
        if char in {"<", ">"} and index + 1 < len(command) and command[index + 1] == "&":
            buf.append(command[index : index + 2])
            index += 2
            continue
        if char in {"|", "&", ";"}:
            parts.append("".join(buf))
            buf = []
            index += 1
            continue
        buf.append(char)
        index += 1
    parts.append("".join(buf))
    return [part.strip() for part in parts if part.strip()]


_GIT_VALUE_FLAGS = frozenset(
    {
        "-C",
        "-c",
        "--git-dir",
        "--work-tree",
        "--namespace",
        "--super-prefix",
        "--exec-path",
    }
)
_WRAPPER_COMMANDS = frozenset(
    {
        "env",
        "command",
        "builtin",
        "exec",
        "nohup",
        "sudo",
        "time",
        "nice",
        "setsid",
        "stdbuf",
        "ionice",
        "doas",
        "flock",
        "xargs",
    }
)
_SHELL_COMMANDS = frozenset({"bash", "sh", "dash", "ksh", "zsh"})
# ``-i`` and ``-S`` take no following word (``env -i``, ``sudo -i``, ``sudo -S``).
# ``-g`` and ``--group`` do. Attached values (``-oL``, ``-c2``, ``--user=name``)
# are not members, so they do not consume the command.
_WRAPPER_VALUE_FLAGS = frozenset(
    {"-u", "--user", "-g", "--group", "-C", "--chdir"}
)
# Flags whose next word is the value, only for that wrapper. A form with the
# value attached (``-oL``, ``-c2``, ``-n5``) is not a member, so it does not
# consume ``git``.
# The operand is itself a command string. Scan it. Do not skip it.
_COMMAND_STRING_FLAGS = {
    "flock": frozenset({"-c", "--command"}),
    "env": frozenset({"-S", "--split-string"}),
}
_EXTRA_VALUE_FLAGS = {
    "stdbuf": frozenset({"-o", "-e", "-i", "--output", "--error", "--input"}),
    "nice": frozenset({"-n", "--adjustment"}),
    "ionice": frozenset({
        "-n", "-p", "-c", "--class", "--classdata", "--pid", "-P", "--pgid", "--uid",
    }),
    "xargs": frozenset({
        "-I", "-a", "-n", "-P", "-d", "-E", "-L", "-s",
        "--arg-file", "--delimiter", "--max-lines", "--max-args", "--max-procs",
        "--max-chars", "--process-slot-var",
    }),
    "flock": frozenset({"-w", "--timeout", "--wait", "-E", "--conflict-exit-code"}),
    "sudo": frozenset({
        "-D", "--close-from", "-h", "--host", "-p", "--prompt",
        "-R", "--chroot", "-r", "--role", "-t", "--type",
        "-T", "--command-timeout", "-U", "--other-user",
    }),
    "env": frozenset({"--unset"}),
    "time": frozenset({"-o", "-f", "--format", "--output"}),
    "exec": frozenset({"-a"}),
}
_SHELL_SYNTAX = frozenset(
    {
        "{",
        "}",
        "!",
        "if",
        "then",
        "fi",
        "else",
        "elif",
        "do",
        "done",
        "while",
        "until",
        "for",
    }
)
_SIMPLE_ASSIGN = _LazyPattern(r"^[A-Za-z_][A-Za-z0-9_]*\+?=")


def _command_basename(word: str) -> str:
    return word.rsplit("/", 1)[-1]


def _shell_c_flag(word: str) -> bool:
    """True when a short option cluster carries ``c``, the script flag."""
    return (
        len(word) > 1
        and word.startswith("-")
        and not word.startswith("--")
        and "c" in word[1:]
    )


def _strip_heredoc_closer(body: str, delim: str) -> str:
    for ending in ("\r\n", "\n", "\r"):
        tail = delim + ending
        if body.endswith(tail):
            return body[: -len(tail)]
    if body.endswith(delim):
        return body[: -len(delim)]
    return body


def _skip_redirection(text: str, index: int) -> int:
    """Index after an unquoted redirection. ``<(`` and ``>(`` stay for the caller."""
    while index < len(text) and text[index] in "<>":
        index += 1
    if index < len(text) and text[index] in "&|":
        index += 1
    if index < len(text) and text[index] == "(":
        return index
    while index < len(text) and text[index] in " \t":
        index += 1
    while index < len(text) and text[index] not in " \t\n\r;&|()<>":
        if text[index] == "\\" and index + 1 < len(text):
            index += 2
            continue
        index += 1
    return index


def _command_words(text: str, heredocs: list[str] | None = None) -> list[str]:
    """Dequoted words of one statement.

    A here-document body is not a word. When ``heredocs`` is given, each body
    is appended without its closing delimiter. Redirections are not words.
    ``$'...'`` and ``$"..."`` contribute their quoted text.
    """
    words: list[str] = []
    buf: list[str] = []
    started = False
    quote = ""
    index = 0
    while index < len(text):
        char = text[index]
        if quote:
            if char == quote and (quote == "'" or not _escaped(text, index)):
                quote = ""
            elif (
                quote == '"'
                and char == "\\"
                and index + 1 < len(text)
                and text[index + 1] in '$`"\\'
            ):
                buf.append(text[index + 1])
                index += 2
                continue
            else:
                buf.append(char)
            index += 1
            continue
        if text.startswith("$'", index) or text.startswith('$"', index):
            quote = text[index + 1]
            started = True
            index += 2
            continue
        if char in {"'", '"'}:
            quote = char
            started = True
            index += 1
            continue
        if text.startswith("<<", index):
            hd_start = index
            found = _heredoc_delimiter(text, index)
            if found is not None:
                delim, end = found
                if started:
                    words.append("".join(buf))
                    buf = []
                    started = False
                words.append("<<")
                index = end
                newline = text.find("\n", index)
                if newline < 0:
                    break
                body: list[str] = []
                index = _consume_heredoc(text, newline + 1, delim, body, text.startswith("<<-", hd_start))
                if heredocs is not None:
                    heredocs.append(_strip_heredoc_closer("".join(body), delim))
                continue
        if char == "\\" and index + 1 < len(text):
            if text[index + 1] in "\n\r":
                index += 2
                continue
            buf.append(text[index + 1])
            started = True
            index += 2
            continue
        if char in "<>":
            if started:
                token = "".join(buf)
                if token.isdigit() or token == "&":
                    buf = []
                    started = False
                else:
                    words.append(token)
                    buf = []
                    started = False
            index = _skip_redirection(text, index)
            continue
        if char.isspace() or char in ";&|()<>":
            if started:
                words.append("".join(buf))
                buf = []
                started = False
            index += 1
            continue
        buf.append(char)
        started = True
        index += 1
    if started:
        words.append("".join(buf))
    return words


def _embedded_code(text: str) -> list[str]:
    """Bodies of ``$()``, process substitutions, and backticks in one statement."""
    code: list[str] = []
    index = 0
    while index < len(text):
        char = text[index]
        if char == "'" and not _escaped(text, index):
            end = index + 1
            while end < len(text) and text[end] != "'":
                end += 1
            index = end + 1
            continue
        if char == "`" and not _escaped(text, index):
            end = index + 1
            while end < len(text) and text[end] != "`" and not _escaped(text, end):
                end += 1
            code.append(text[index + 1 : end])
            index = end + 1
            continue
        if (
            text.startswith("$(", index)
            or text.startswith("<(", index)
            or text.startswith(">(", index)
        ):
            depth = 1
            end = index + 2
            quote = ""
            while end < len(text) and depth:
                if quote:
                    if text[end] == quote and not _escaped(text, end):
                        quote = ""
                    end += 1
                    continue
                if text[end] in {"'", '"'}:
                    quote = text[end]
                    end += 1
                    continue
                if text[end] == "(":
                    depth += 1
                elif text[end] == ")":
                    depth -= 1
                end += 1
            code.append(text[index + 2 : end - 1 if depth == 0 else end])
            index = end
            continue
        index += 1
    return code


_SHORT_VALUE = {
    "env": "uCS",
    "flock": "wEc",
    "time": "of",
    "exec": "a",
    "sudo": "CDghpRrtTuU",
    "ionice": "cnpPu",
    "nice": "n",
    "stdbuf": "oei",
    "xargs": "IanPdELs",
}
_SHORT_COMMAND = {
    "env": "S",
    "flock": "c",
}


def _env_split_words(text: str) -> list[str]:
    """Split one GNU env -S operand. Outside quotes, backslash-underscore separates arguments."""
    args: list[str] = []
    buf: list[str] = []
    quote = ""
    index = 0
    while index < len(text):
        char = text[index]
        if quote == "'":
            if char == "\\" and index + 1 < len(text) and text[index + 1] in {"'", "\\"}:
                buf.append(text[index + 1])
                index += 2
                continue
            if char == "'":
                quote = ""
            else:
                buf.append(char)
            index += 1
            continue
        if quote == '"':
            if char == "\\" and index + 1 < len(text):
                nxt = text[index + 1]
                if nxt == "_":
                    buf.append(" ")
                elif nxt in {'"', "\\", "$", "#"}:
                    buf.append(nxt)
                elif nxt in {"n", "t", "r", "f", "v"}:
                    buf.append({"n": "\n", "t": "\t", "r": "\r", "f": "\f", "v": "\v"}[nxt])
                else:
                    buf.append(nxt)
                index += 2
                continue
            if char == '"':
                quote = ""
            else:
                buf.append(char)
            index += 1
            continue
        if char == "\\" and index + 1 < len(text):
            nxt = text[index + 1]
            if nxt == "c":
                break
            if nxt == "_" or nxt in {"n", "t", "r", "f", "v"}:
                if buf:
                    args.append("".join(buf))
                    buf = []
                index += 2
                continue
            if nxt in {"\\", "'", '"', "$", "#"}:
                buf.append(nxt)
                index += 2
                continue
            buf.append(nxt)
            index += 2
            continue
        if char in {"'", '"'}:
            quote = char
            index += 1
            continue
        if char in {" ", "\t", "\n", "\r", "\f", "\v"}:
            if buf:
                args.append("".join(buf))
                buf = []
            index += 1
            continue
        if char == "#" and not buf:
            break
        buf.append(char)
        index += 1
    if buf:
        args.append("".join(buf))
    return args


def _env_script_is_push(script: str, depth: int) -> bool:
    """True when an env -S operand runs the push subcommand, including leading env options."""
    words = _env_split_words(script)
    return bool(words) and _head_is_git_push(["env", *words], depth + 1)


def _short_option(wrapper, word, words, index, depth):
    """Read one single-dash cluster. Long options are not handled here."""
    if word == "-":
        return ("next", index + 1)
    if not word.startswith("-") or word.startswith("--"):
        return None
    body = word[1:]
    values = _SHORT_VALUE.get(wrapper, "")
    commands = _SHORT_COMMAND.get(wrapper, "")
    cursor = 0
    while cursor < len(body):
        char = body[cursor]
        cursor += 1
        if char not in values and char not in commands:
            continue
        glued = body[cursor:]
        if glued:
            payload = glued
            rest_index = index + 1
        else:
            payload = words[index + 1] if index + 1 < len(words) else ""
            rest_index = index + 2
        if char in commands and wrapper == "env":
            rest = " ".join(words[rest_index:])
            script = f"{payload} {rest}".strip()
            if script and _env_script_is_push(script, depth + 1):
                return ("push", 0)
            return ("stop", 0)
        if char in commands:
            if payload and _has_git_push(payload, depth + 1):
                return ("push", 0)
            return ("next", rest_index)
        return ("next", rest_index)
    return ("next", index + 1)


def _head_is_git_push(
    words: list[str], depth: int, heredocs: list[str] | None = None
) -> bool:
    index = 0
    wrapper = ""
    flock_file = False
    while index < len(words):
        word = words[index]
        if _SIMPLE_ASSIGN.match(word):
            index += 1
            continue
        if word in _SHELL_SYNTAX:
            index += 1
            continue
        if word == "eval":
            rest = words[index + 1 :]
            if rest[:1] == ["--"]:
                rest = rest[1:]
            payload = " ".join(rest)
            return bool(payload) and _has_git_push(payload, depth + 1)
        name = _command_basename(word)
        if name in _SHELL_COMMANDS:
            for cursor in range(index + 1, len(words)):
                if _shell_c_flag(words[cursor]):
                    return cursor + 1 < len(words) and _has_git_push(
                        words[cursor + 1], depth + 1
                    )
            return any(_has_git_push(body, depth + 1) for body in (heredocs or ()))
        if name in _WRAPPER_COMMANDS:
            wrapper = name
            index += 1
            continue
        if (
            wrapper
            and word.startswith("-")
            and not word.startswith("--")
            and (word == "-" or wrapper in _SHORT_VALUE or wrapper in _SHORT_COMMAND)
        ):
            acted = _short_option(wrapper, word, words, index, depth)
            if not isinstance(acted, tuple):
                index += 1
                continue
            kind, nxt = acted
            if kind == "push":
                return True
            if kind == "stop":
                return False
            index = nxt
            continue
        if wrapper and word.startswith("-"):
            command_flags = _COMMAND_STRING_FLAGS.get(wrapper, frozenset())
            matched = ""
            for flag in command_flags:
                if word == flag or word.startswith(flag + "="):
                    matched = flag
                    break
            if matched:
                if word == matched:
                    payload = words[index + 1] if index + 1 < len(words) else ""
                    rest_index = index + 2
                else:
                    payload = word.split("=", 1)[1]
                    rest_index = index + 1
                if wrapper == "env":
                    rest = " ".join(words[rest_index:])
                    script = f"{payload} {rest}".strip()
                    return bool(script) and _env_script_is_push(script, depth + 1)
                if payload and _has_git_push(payload, depth + 1):
                    return True
                index = rest_index
                continue
            extra = _EXTRA_VALUE_FLAGS.get(wrapper, frozenset())
            index += 2 if word in _WRAPPER_VALUE_FLAGS or word in extra else 1
            continue
        if (
            wrapper == "flock"
            and not flock_file
            and not word.startswith("-")
            and name != "git"
            and index + 1 < len(words)
        ):
            flock_file = True
            index += 1
            continue
        if name == "git":
            cursor = index + 1
            while cursor < len(words):
                option = words[cursor]
                if option in _GIT_VALUE_FLAGS:
                    cursor += 2
                    continue
                if option == "push":
                    return True
                if option.startswith("-"):
                    cursor += 1
                    continue
                return False
            return False
        return False
    return False


def _has_git_push(text: str, depth: int = 0) -> bool:
    """True when a statement really executes ``git push``, not just mentions it."""
    if depth > 4:
        return False
    for statement in _shell_statements(text or ""):
        bodies: list[str] = []
        if _head_is_git_push(_command_words(statement, bodies), depth, bodies):
            return True
        for code in _embedded_code(statement):
            if _has_git_push(code, depth + 1):
                return True
    return False


def _unquoted_code(text: str) -> str:
    """Blank quoted payloads while keeping every other character in place."""
    out: list[str] = []
    quote = ""
    index = 0
    while index < len(text):
        char = text[index]
        if quote:
            out.append(char if char == "\n" else " ")
            if char == quote and (quote == "'" or not _escaped(text, index)):
                quote = ""
            index += 1
            continue
        if char in {"'", '"'}:
            quote = char
            out.append(" ")
            index += 1
            continue
        out.append(char)
        index += 1
    return "".join(out)


def _strip_unquoted_comment(part: str) -> str:
    """Drop a bash comment through the end of its line.

    A later line stays visible. ``_is_approve_invocation`` therefore still
    sees it, and a newline there is not an approval. A single quote ends at
    the next ``'``. A double quote ends only when ``_escaped`` is false.
    """
    quote = ""
    out: list[str] = []
    index = 0
    while index < len(part):
        char = part[index]
        if quote:
            out.append(char)
            if char == quote and (quote == "'" or not _escaped(part, index)):
                quote = ""
            index += 1
            continue
        if char in {"'", '"'}:
            quote = char
            out.append(char)
            index += 1
            continue
        if _hash_starts_comment(part, index):
            while index < len(part) and part[index] not in "\n\r":
                index += 1
            continue
        out.append(char)
        index += 1
    return "".join(out).strip()


def _hash_starts_comment(part: str, index: int) -> bool:
    """A hash starts a comment only at the beginning of a word."""
    if part[index] != "#":
        return False
    return index == 0 or part[index - 1] in " \t\n\r"


def _escaped(text: str, index: int) -> bool:
    """True when an odd run of backslashes precedes index."""
    count = 0
    cursor = index - 1
    while cursor >= 0 and text[cursor] == "\\":
        count += 1
        cursor -= 1
    return count % 2 == 1


def _skip_line_body(part: str, index: int, delim: str, strip_tabs: bool = False) -> int:
    """Index after the here-document body that starts at index."""
    line: list[str] = []
    while index < len(part):
        char = part[index]
        index += 1
        if char == "\r" and index < len(part) and part[index] == "\n":
            index += 1
            char = "\n"
        if char in "\n\r":
            cand = "".join(line)
            if (cand.lstrip("\t") if strip_tabs else cand) == delim:
                return index
            line = []
            continue
        line.append(char)
    return index


def _comment_is_open(part: str) -> bool:
    """True when a word-starting hash is still open on the current line."""
    quote = ""
    ticks = False
    comment = False
    index = 0
    while index < len(part):
        char = part[index]
        if comment:
            if char in "\n\r":
                comment = False
            index += 1
            continue
        if ticks:
            if char == "`" and not _escaped(part, index):
                ticks = False
            index += 1
            continue
        if quote:
            if char == quote and (quote == "'" or not _escaped(part, index)):
                quote = ""
            index += 1
            continue
        ended = _advance_past_heredoc(part, index)
        if ended is not None:
            index = ended
            continue
        if part.startswith("${", index):
            index = _matching_brace(part, index)
            continue
        if part.startswith("$'", index):
            quote = "'"
            index += 2
            continue
        if char in {"'", '"'}:
            quote = char
            index += 1
            continue
        if char == "`" and not _escaped(part, index):
            ticks = True
            index += 1
            continue
        if _hash_starts_comment(part, index):
            comment = True
        index += 1
    return comment


def _heredoc_delimiter(text: str, index: int) -> tuple[str, int] | None:
    """Return the delimiter and the index after ``<<word`` when one starts here."""
    if not text.startswith("<<", index) or text.startswith("<<<", index):
        return None
    # Skip arithmetic shift operators inside $((...)) (e.g., echo $((1<<EOF))).
    prefix = text[:index]
    if "$(( " in prefix or "$((" in prefix:
        open_pos = prefix.rfind("$((")
        if open_pos >= 0 and "))" not in prefix[open_pos + 3 :]:
            return None
    cursor = index + 2
    if cursor < len(text) and text[cursor] == "-":
        cursor += 1
    while cursor < len(text) and text[cursor] in " \t":
        cursor += 1
    if cursor >= len(text) or text[cursor] in "\n\r;&|<>()":
        return None
    parts: list[str] = []
    n = len(text)
    while cursor < n and text[cursor] not in " \t\n\r;&|<>()":
        ch = text[cursor]
        if ch == "$" and cursor + 1 < n and text[cursor + 1] in {"'", '"'}:
            q = text[cursor + 1]
            cursor += 2
            start = cursor
            while cursor < n and text[cursor] != q and text[cursor] not in "\n\r":
                if text[cursor] == "\\" and cursor + 1 < n and text[cursor + 1] in {q, "\\"}:
                    parts.extend((text[start:cursor], text[cursor + 1]))
                    cursor += 2
                    start = cursor
                    continue
                cursor += 1
            parts.append(text[start:cursor])
            cursor += cursor < n and text[cursor] == q
        elif ch in {"'", '"'}:
            cursor += 1
            start = cursor
            while cursor < n and text[cursor] != ch and text[cursor] not in "\n\r":
                if ch == '"' and text[cursor] == "\\" and cursor + 1 < n and text[cursor + 1] in {'"', "\\"}:
                    parts.extend((text[start:cursor], text[cursor + 1]))
                    cursor += 2
                    start = cursor
                    continue
                cursor += 1
            parts.append(text[start:cursor])
            cursor += cursor < n and text[cursor] == ch
        elif ch == "\\" and cursor + 1 < n:
            nxt = text[cursor + 1]
            if nxt in "\n\r":
                cursor += 2 + (nxt == "\r" and cursor + 2 < n and text[cursor + 2] == "\n")
                continue
            parts.append(nxt)
            cursor += 2
        else:
            parts.append(ch)
            cursor += 1
    delim = "".join(parts)
    return (delim, cursor) if delim else None


def _advance_past_heredoc(text: str, index: int) -> int | None:
    """Index after a here-document that starts at index, else None."""
    found = _heredoc_delimiter(text, index)
    if found is None:
        return None
    delim, cursor = found
    while cursor < len(text) and text[cursor] not in "\n\r":
        cursor += 1
    if cursor < len(text):
        cursor += 1 + (
            text[cursor] == "\r"
            and cursor + 1 < len(text)
            and text[cursor + 1] == "\n"
        )
    return _skip_line_body(text, cursor, delim, text.startswith("<<-", index))


def _consume_heredoc(text: str, index: int, delim: str, buf: list[str], strip_tabs: bool = False) -> int:
    """Append one here-document body. ``index`` is the first body character."""
    line: list[str] = []
    while index < len(text):
        char = text[index]
        buf.append(char)
        index += 1
        if char == "\r" and index < len(text) and text[index] == "\n":
            buf.append("\n")
            index += 1
            char = "\n"
        if char in "\n\r":
            cand = "".join(line)
            if (cand.lstrip("\t") if strip_tabs else cand) == delim:
                return index
            line = []
            continue
        line.append(char)
    return index


def _matching_brace(text: str, index: int) -> int:
    """Index after the ``${...}`` that starts at ``index``. Unclosed runs to the end."""
    return _scan_braces(text, index + 1)


def _scan_braces(text: str, open_brace: int) -> int:
    """``open_brace`` points at ``{``. Return the index after the matching ``}``."""
    depth = 1
    parens = 0
    quote = ""
    cursor = open_brace + 1
    while cursor < len(text):
        char = text[cursor]
        if quote:
            if char == quote and (quote == "'" or not _escaped(text, cursor)):
                quote = ""
            cursor += 1
            continue
        if char in {"'", '"'}:
            quote = char
            cursor += 1
            continue
        ended = _advance_past_heredoc(text, cursor)
        if ended is not None:
            cursor = ended
            continue
        if (
            text.startswith("$(", cursor)
            or text.startswith("<(", cursor)
            or text.startswith(">(", cursor)
        ):
            parens += 1
            cursor += 2
            continue
        if char == "(":
            parens += 1
            cursor += 1
            continue
        if char == ")" and parens:
            parens -= 1
            cursor += 1
            continue
        if parens == 0 and (text.startswith("${", cursor) or char == "{"):
            depth += 1
            cursor += 2 if text.startswith("${", cursor) else 1
            continue
        if parens == 0 and char == "}" and depth:
            depth -= 1
            cursor += 1
            if depth == 0:
                return cursor
            continue
        cursor += 1
    return cursor


def _continued_dollar(text: str, index: int) -> tuple[str, int, int] | None:
    """Join a backslash-newline between ``$`` and ``{`` or ``(``.

    Returns the text to append, the next index, and how much nesting opened.
    """
    if index >= len(text) or text[index] != "$":
        return None
    cursor = index + 1
    joined = False
    while cursor < len(text) and (
        text.startswith("\\\n", cursor) or text.startswith("\\\r\n", cursor)
    ):
        cursor += 3 if text.startswith("\\\r\n", cursor) else 2
        joined = True
    if not joined or cursor >= len(text):
        return None
    if text[cursor] == "{":
        end = _scan_braces(text, cursor)
        return "$" + text[cursor:end], end, 0
    if text[cursor] == "(":
        return "$(", cursor + 1, 1
    return None


def _keep_assignment_flag(text: str, index: int, step: int, buf: list[str]) -> None:
    """Keep a continued ``+ref`` or short flag visible after ``name=``."""
    nxt = index + step
    if buf and buf[-1] == "=" and nxt < len(text) and text[nxt] in "+-":
        buf.append(" ")


def _fold_command_syntax(
    text: str,
    index: int,
    buf: list[str],
    pieces: list[str],
    pending: list[tuple[str, bool]],
    quote: str,
    ticks: bool,
    depth: int,
) -> int | None:
    """Advance past a continuation or here-doc. None means take this character."""
    if ticks or quote == "'":
        return None
    if text.startswith("\\\r\n", index) or text.startswith("\\\n", index):
        step = 3 if text.startswith("\\\r\n", index) else 2
        if _comment_is_open("".join(buf)):
            if depth == 0:
                pieces.append("".join(buf))
                buf.clear()
            else:
                buf.append("\n")
        else:
            _keep_assignment_flag(text, index, step, buf)
        return index + step
    if quote:
        return None
    if text[index] == "#" and (not buf or buf[-1] in " \t"):
        end = index
        while end < len(text) and text[end] not in "\n\r":
            end += 1
        buf.append(text[index:end])
        return end
    if text.startswith("${", index):
        end = _matching_brace(text, index)
        buf.append(text[index:end])
        return end
    found = _heredoc_delimiter(text, index)
    if found is not None:
        delim, end = found
        buf.append(text[index:end])
        pending.append((delim, text.startswith("<<-", index)))
        return end
    if pending and text[index] in "\n\r":
        buf.append(text[index])
        index += 1
        if text[index - 1] == "\r" and index < len(text) and text[index] == "\n":
            buf.append("\n")
            index += 1
        while pending:
            delim, strip_tabs = pending.pop(0)
            index = _consume_heredoc(text, index, delim, buf, strip_tabs)
        if depth == 0:
            pieces.append("".join(buf))
            buf.clear()
        return index
    return None


def _is_approve_invocation(part: str) -> bool:
    """True only for a literal approval command. Shell syntax still runs a push."""
    code = _strip_unquoted_comment(part).strip()
    if _APPROVE_ONLY.match(code) is None:
        return False
    marker = code.find(" -- ")
    if marker < 0:
        return False
    return _UNSAFE_ARG.search(code[marker + 4 :]) is None


def _raw_command_pieces(command: str) -> list[str]:
    """Split on unquoted newlines while keeping each heredoc with its opener line."""
    text = command or ""
    pieces: list[str] = []
    buf: list[str] = []
    pending: list[tuple[str, bool]] = []
    quote = ""
    depth = 0
    ticks = False
    index = 0
    while index < len(text):
        continued = None if ticks or quote == "'" else _continued_dollar(text, index)
        if continued is not None:
            chunk, index, opened = continued
            buf.append(chunk)
            depth += opened
            continue
        folded = _fold_command_syntax(text, index, buf, pieces, pending, quote, ticks, depth)
        if folded is not None:
            index = folded
            continue
        char = text[index]
        if ticks:
            buf.append(char)
            if char == "`" and not _escaped(text, index):
                ticks = False
            index += 1
            continue
        if quote:
            buf.append(char)
            if char == quote and (quote == "'" or not _escaped(text, index)):
                quote = ""
            index += 1
            continue
        if char in {"'", '"'}:
            quote = char
            buf.append(char)
            index += 1
            continue
        if char == "`":
            ticks = True
            buf.append(char)
            index += 1
            continue
        if (
            text.startswith("$(", index)
            or text.startswith("<(", index)
            or text.startswith(">(", index)
        ):
            depth += 1
            buf.append(text[index : index + 2])
            index += 2
            continue
        if char == "(":
            depth += 1
            buf.append(char)
            index += 1
            continue
        if char == ")" and depth:
            depth -= 1
            buf.append(char)
            index += 1
            continue
        if char in {"\n", "\r"} and depth == 0:
            pieces.append("".join(buf))
            buf = []
            index += 1
            continue
        buf.append(char)
        index += 1
    pieces.append("".join(buf))
    return pieces


def _command_pieces(command: str) -> list[str]:
    """One shell statement per piece."""
    statements: list[str] = []
    for piece in _raw_command_pieces(command):
        statements.extend(_shell_statements(piece))
    return statements


def _heredoc_delim_quoted(raw_slice: str) -> bool:
    cleaned = raw_slice.replace("\\\r\n", "").replace("\\\n", "").replace("\\\r", "")
    return any(mark in cleaned for mark in ("'", '"', "\\"))


def strip_heredoc_bodies(text: str, *, keep_unquoted_substitutions: bool = False) -> str:
    """Strip here-document bodies while keeping opener lines and surrounding syntax."""
    if "<<" not in text or ("\n" not in text and "\r" not in text):
        return text
    out: list[str] = []
    pending: list[tuple[str, bool, bool]] = []
    quote = ""
    ticks = False
    index = 0
    while index < len(text):
        char = text[index]
        if ticks:
            out.append(char)
            if char == "`" and not _escaped(text, index):
                ticks = False
            index += 1
            continue
        if quote:
            out.append(char)
            if char == quote and (quote == "'" or not _escaped(text, index)):
                quote = ""
            index += 1
            continue
        if char in {"'", '"'}:
            quote = char
            out.append(char)
            index += 1
            continue
        if char == "`":
            ticks = True
            out.append(char)
            index += 1
            continue
        if char == "#" and (not out or out[-1][-1] in " \t\n\r"):
            end = index
            while end < len(text) and text[end] not in "\n\r":
                end += 1
            out.append(text[index:end])
            index = end
            continue
        found = _heredoc_delimiter(text, index)
        if found is not None:
            delim, end = found
            raw_slice = text[index:end]
            out.append(raw_slice)
            pending.append((delim, _heredoc_delim_quoted(raw_slice), raw_slice.startswith("<<-")))
            index = end
            continue
        if pending and char in "\n\r":
            out.append(char)
            index += 1
            if char == "\r" and index < len(text) and text[index] == "\n":
                out.append("\n")
                index += 1
            while pending:
                delim, quoted_delim, strip_tabs = pending.pop(0)
                body_buf: list[str] = []
                index = _consume_heredoc(text, index, delim, body_buf, strip_tabs)
                body_text = "".join(body_buf)
                if keep_unquoted_substitutions and not quoted_delim and (
                    "$(" in body_text or "`" in body_text or re.search(r"\$\\\r?\n\(", body_text)
                ):
                    out.append(body_text)
                else:
                    out.append(f"{delim}\n")
            continue
        out.append(char)
        index += 1
    return "".join(out)


