"""Pure-stdlib shell lexer and readonly/inspection classifiers for guard policies."""
from __future__ import annotations
import re
import shlex
_G: dict = {}
_SHELL_META_TOKENS = (">", "|", ";", "&", "$(", "`", "\n", "\r")
_SAFE_READONLY_SHELL_CMDS = frozenset({
    "ls", "pwd", "rg", "grep", "cat", "head", "tail", "wc", "which", "true", "echo", "pytest",
})
_SAFE_READONLY_GIT_SUBCMDS = frozenset({
    "status", "diff", "log", "show", "branch", "rev-parse", "remote",
})
_SAFE_NULL_REDIRECT_RE = re.compile(
    r"(?:(?:1|2|&)?>>?\s*(?:/dev/null|'/dev/null'|\"/dev/null\")|(?:1|2)?>&[12])(?=$|[\s;|&)])"
)
_UNQUOTED_REDIRECT_RE = re.compile(r">>(?!&)|>(?!&)")
_ENV_PREFIX = r"(?:[A-Za-z_][A-Za-z0-9_]*=\S*\s+)*"
_SHELL_MUTATOR_RE = re.compile(
    r"(?:>|(?<![a-z0-9_-])(?:touch|rm|rmdir|mv|cp|tee|sed|g?awk|mawk|nawk|chmod|ln|dd|install|patch|xargs"
    r"|python(?:3(?:\.\d+)?)?|node|perl|ruby|pwsh|powershell|unlink|truncate|curl|wget"
    r"|set-content|add-content|out-file|new-item|remove-item)(?![a-z0-9_-])"
    r"|(?:^|[\s;|&/])py(?:\s+-3(?:\.\d+)?)?(?=\s|$)"
    r"|-(?:delete|exec(?:dir)?|ok(?:dir)?|fprintf?0?|fls)\b|(?:^|\s)sort\b[^\n;|&]*\s(?:-o\b|--output(?:=|\s|$))|git\s+(?:checkout|restore|apply)|open\s*\()",
    re.IGNORECASE,
)
_GIT_GLOBAL_FLAGS = r"(?:\s+(?:-C\s+\S+|-c\s+\S+|--no-pager|--git-dir(?:=\S+|\s+\S+)|--work-tree(?:=\S+|\s+\S+)))*"
_READONLY_CMD_RE = re.compile(
    rf"^{_ENV_PREFIX}(?:cd|ls|cat|head|tail|less|wc|grep|egrep|fgrep|rg|jq|sort|uniq|tr|cut|find|stat|printf|true|echo\b"
    rf"|git{_GIT_GLOBAL_FLAGS}\s+(?:status|diff|log|show|rev-parse|branch|ls-files|grep|check-ignore|add|commit|push)"
    r"|gh\s+(?:issue|pr|run|api|repo|workflow|cache)"
    r"|pytest|py\.test"
    r"|(?:[\w./-]*python(?:3(?:\.\d+)?)?|py(?:\s+-3(?:\.\d+)?)?)\s+-m\s+(?:pytest|unittest))(?:\s|$)",
    re.IGNORECASE,
)
_FIND_MUTATOR_RE = re.compile(r"(?:^|\s)(?:-delete|-exec(?:dir)?|-ok(?:dir)?|-fprintf?0?|-fls)(?=\s|$)", re.IGNORECASE)
_GH_SAFE_QUERY_RE = re.compile(r"^gh\s+(?:issue|pr|run|repo)\b", re.IGNORECASE)
_INLINE_PY_EXEC_RE = re.compile(
    rf"^{_ENV_PREFIX}(?:env\s+(?:{_ENV_PREFIX})?)?(?:[\w./\\-]*python(?:3(?:\.\d+)?)?|[\w./\\-]*\bpy)(?:\s+-[A-Za-z0-9.]+)*\s+-c\b",
    re.IGNORECASE,
)
def strip_safe_null_redirections(command: str) -> str:
    """Strip unquoted null-sink (/dev/null) and fd-dup (2>&1) redirections."""
    if ">" not in command:
        return command
    flags = _G["_unquoted_shell_spans"](command)
    out = list(command)
    for match in _SAFE_NULL_REDIRECT_RE.finditer(command):
        start, end = match.span()
        gt_pos = command.find(">", start, end)
        if gt_pos < 0 or gt_pos >= len(flags) or not flags[gt_pos]:
            continue
        if start > 0 and command[start - 1].isalnum():
            continue
        for idx in range(start, end):
            out[idx] = " "
    return "".join(out)
def is_safe_readonly_shell_command(command: str) -> bool:
    """True only for plain read-only/test commands with zero non-null shell metacharacters."""
    if not command:
        return False
    cleaned = strip_safe_null_redirections(command)
    if any(tok in cleaned for tok in _SHELL_META_TOKENS):
        return False
    try:
        tokens = shlex.split(cleaned)
    except ValueError:
        return False
    if not tokens:
        return False
    head = tokens[0].rsplit("/", 1)[-1].casefold()
    if head in _SAFE_READONLY_SHELL_CMDS:
        return True
    if head == "git" and len(tokens) >= 2:
        sub = tokens[1].casefold()
        if sub == "branch":
            return not any(tok in {"-d", "-D", "-m", "-M", "-c", "-C", "--delete", "--move", "--copy"} for tok in tokens[2:])
        return sub in _SAFE_READONLY_GIT_SUBCMDS
    if head == "python" or head == "python3" or re.fullmatch(r"python3\.\d+", head):
        return len(tokens) >= 3 and tokens[1] == "-m" and tokens[2].casefold() in {"pytest", "unittest"}
    return False
def has_command_substitution(cmd: str) -> bool:
    """True when command contains unquoted or double-quoted $(...) or backticks."""
    in_single = False
    in_double = False
    i, n = 0, len(cmd)
    while i < n:
        ch = cmd[i]
        if in_single:
            in_single = ch != "'"
            i += 1
            continue
        if in_double:
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == '"':
                in_double = False
                i += 1
                continue
        else:
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch in {"'", '"'}:
                in_single = ch == "'"
                in_double = ch == '"'
                i += 1
                continue
        if ch == "`" or (ch == "$" and i + 1 < n and cmd[i + 1] == "(") or (not in_double and ch == "<" and i + 1 < n and cmd[i + 1] == "("):
            return True
        i += 1
    return False
def strip_shell_quotes(cmd: str) -> str:
    """Replace single- and double-quoted spans with spaces, preserving unquoted shell structure."""
    out: list[str] = []
    quote, i, n = "", 0, len(cmd)
    while i < n:
        ch = cmd[i]
        if quote:
            if ch == "\\" and quote == '"' and i + 1 < n:
                i += 2
                continue
            if ch == quote:
                quote = ""
            i += 1
            continue
        if ch == "\\" and i + 1 < n:
            out.append(" ")
            i += 2
            continue
        if ch in {"'", '"'}:
            quote = ch
            out.append(" ")
            i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)
def split_raw_shell_segments(cmd: str, *, include_pipes: bool = True) -> list[str]:
    """Split *cmd* on unquoted shell operators while preserving quotes inside segments."""
    segments: list[str] = []
    buf: list[str] = []
    quote, i, n = "", 0, len(cmd)
    while i < n:
        ch = cmd[i]
        if quote:
            buf.append(ch)
            if ch == "\\" and quote == '"' and i + 1 < n:
                buf.append(cmd[i + 1])
                i += 2
                continue
            if ch == quote:
                quote = ""
            i += 1
            continue
        if ch == "\\" and i + 1 < n:
            buf.extend((ch, cmd[i + 1]))
            i += 2
            continue
        if ch in {"'", '"'}:
            quote = ch
            buf.append(ch)
            i += 1
            continue
        if not include_pipes and (cmd.startswith("&&", i) or cmd.startswith("||", i)):
            seg = "".join(buf).strip()
            if seg:
                segments.append(seg)
            buf = []
            i += 2
            continue
        is_amp_sep = (
            include_pipes
            and ch == "&"
            and (i == 0 or cmd[i - 1] not in {">", "<"})
            and (i + 1 >= n or cmd[i + 1] != ">")
        )
        seps = {";", "\n", "\r", "|"} if include_pipes else {";", "\n", "\r"}
        if ch in seps or is_amp_sep:
            seg = "".join(buf).strip()
            if seg:
                segments.append(seg)
            buf = []
            i += 2 if ch in {"|", "&"} and i + 1 < n and cmd[i + 1] == ch else 1
            continue
        buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        segments.append(tail)
    return segments
def has_line_continuation(line: str) -> bool:
    stripped = line.rstrip()
    return stripped.endswith("\\") and (len(stripped) - len(stripped.rstrip("\\"))) % 2 == 1
def is_safe_inspection_or_gh_command(cmd: str, markers: tuple[str, ...] = ()) -> bool:
    """True when shell command is purely read-only / gh metadata / AST-verified python -c."""
    del markers
    if has_command_substitution(cmd):
        return False
    cleaned_cmd = strip_safe_null_redirections(cmd)
    unquoted = strip_shell_quotes(cleaned_cmd)
    if _UNQUOTED_REDIRECT_RE.search(unquoted):
        return False
    raw_segments = split_raw_shell_segments(cleaned_cmd)
    if not raw_segments:
        return False
    unquoted_has_marker = bool(_G["_policy"]("anti_bypass").match_anti_bypass_marker(unquoted))
    pa = _G["_prompt_ast"]()
    for raw_seg in raw_segments:
        seg = strip_shell_quotes(raw_seg).strip()
        if not seg:
            return False
        seg_has_marker = bool(_G["_policy"]("anti_bypass").match_anti_bypass_marker(seg))
        seg_raw_has_marker = bool(_G["_policy"]("anti_bypass").match_anti_bypass_marker(raw_seg))
        if _READONLY_CMD_RE.match(seg):
            seg_cmd = re.sub(rf"^{_ENV_PREFIX}", "", seg).casefold()
            if seg_cmd.startswith("find ") and _FIND_MUTATOR_RE.search(seg_cmd):
                return False
            if seg_cmd.startswith("sort ") and re.search(r"(?:^|\s)(?:-o\b|--output(?:=|\s|$))", seg_cmd):
                return False
            if seg_cmd.startswith("gh ") and (unquoted_has_marker or seg_raw_has_marker) and not _GH_SAFE_QUERY_RE.match(seg_cmd):
                return False
            continue
        if _INLINE_PY_EXEC_RE.match(seg):
            if seg_has_marker:
                return False
            code = pa.extract_inline_python_code(raw_seg)
            if code is None or not pa.inline_python_is_readonly(code):
                return False
            continue
        return False
    return True
