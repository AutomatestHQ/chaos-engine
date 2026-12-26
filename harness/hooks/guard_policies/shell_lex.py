"""Pure-stdlib shell lexer and readonly/inspection classifiers for guard policies."""
from __future__ import annotations
import re
import shlex
_G: dict = {}
_SHELL_META_TOKENS = (">", "|", ";", "&", "$(", "`", "\n", "\r")
_SAFE_READONLY_SHELL_CMDS = frozenset({
    "ls", "pwd", "rg", "grep", "cat", "head", "tail", "wc", "nl", "which", "true", "echo", "pytest",
})
_SAFE_READONLY_GIT_SUBCMDS = frozenset({
    "status", "diff", "log", "show", "branch", "rev-parse", "remote",
})
_SAFE_NULL_REDIRECT_RE = re.compile(
    r"(?:(?:1|2|&)?>>?\s*(?:/dev/null|'/dev/null'|\"/dev/null\")|(?:1|2)?>&[12])(?=$|[\s;|&)])"
)
_UNQUOTED_REDIRECT_RE = re.compile(r">>|>")
_SAFE_INSPECTION_ENV_KEYS = frozenset({
    "LC_ALL", "LC_COLLATE", "LC_CTYPE", "LC_MESSAGES", "LANG", "LANGUAGE",
    "TZ", "NO_COLOR", "COLUMNS", "LINES", "TERM",
})
_ENV_PREFIX = r"(?:[A-Za-z_][A-Za-z0-9_]*=\S*\s+)*"
_SHELL_MUTATOR_RE = re.compile(
    r"(?:>|(?<![a-z0-9_-])(?:touch|rm|rmdir|mv|cp|tee|sed|g?awk|mawk|nawk|chmod|ln|dd|install|patch|xargs"
    r"|python(?:3(?:\.\d+)?)?|node|perl|ruby|pwsh|powershell|unlink|truncate|curl|wget"
    r"|set-content|add-content|out-file|new-item|remove-item)(?![a-z0-9_-])"
    r"|(?:^|[\s;|&/])py(?:\s+-3(?:\.\d+)?)?(?=\s|$)"
    r"|-(?:delete|exec(?:dir)?|ok(?:dir)?|fprintf?0?|fls)\b|(?:^|\s)sort\b[^\n;|&]*\s(?:-o\b|--output(?:=|\s|$))|git\s+(?:checkout|restore|apply)|open\s*\(|\b(?:LD_PRELOAD|LD_LIBRARY_PATH|DYLD_INSERT_LIBRARIES|DYLD_LIBRARY_PATH|BASH_ENV)=)",
    re.IGNORECASE,
)
_GIT_GLOBAL_FLAGS = r"(?:\s+(?:-C\s+\S+|-c\s+\S+|--no-pager|--git-dir(?:=\S+|\s+\S+)|--work-tree(?:=\S+|\s+\S+)))*"
_READONLY_CMD_RE = re.compile(
    rf"^{_ENV_PREFIX}(?:cd|ls|cat|head|tail|less|wc|nl|grep|egrep|fgrep|rg|jq|sort|uniq|tr|cut|find|stat|printf|true|echo\b"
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
    """True when command contains unquoted or double-quoted $(...), backticks, or <(...)."""
    in_single = False
    in_ansic = False
    in_double = False
    i, n = 0, len(cmd)
    while i < n:
        ch = cmd[i]
        if in_ansic:
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == "'":
                in_ansic = False
            i += 1
            continue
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
            if ch == "$" and i + 1 < n and cmd[i + 1] == "'":
                in_ansic = True
                i += 2
                continue
            if ch in {"'", '"'}:
                in_single = ch == "'"
                in_double = ch == '"'
                i += 1
                continue
        if ch == "`" or (ch == "$" and i + 1 < n and cmd[i + 1] == "(") or (not in_double and ch in {"<", ">"} and i + 1 < n and cmd[i + 1] == "("):
            return True
        i += 1
    return False
def strip_shell_quotes(cmd: str) -> str:
    """Replace single-, ANSI-C ($'...'), and double-quoted spans with spaces."""
    out: list[str] = []
    quote, ansic, i, n = "", False, 0, len(cmd)
    while i < n:
        ch = cmd[i]
        if ansic:
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == "'":
                ansic = False
            i += 1
            continue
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
        if ch == "$" and i + 1 < n and cmd[i + 1] == "'":
            ansic = True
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
    """Split *cmd* on unquoted shell operators while preserving quotes and $'...' escapes."""
    segments: list[str] = []
    buf: list[str] = []
    quote, ansic, i, n = "", False, 0, len(cmd)
    while i < n:
        ch = cmd[i]
        if ansic:
            buf.append(ch)
            if ch == "\\" and i + 1 < n:
                buf.append(cmd[i + 1])
                i += 2
                continue
            if ch == "'":
                ansic = False
            i += 1
            continue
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
        if ch == "$" and i + 1 < n and cmd[i + 1] == "'":
            ansic = True
            buf.extend((ch, "'"))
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
def _skip_sed_regex_addr(expr: str, pos: int) -> int | None:
    i, n = pos + 1, len(expr)
    while i < n:
        if expr[i] == "\\" and i + 1 < n:
            i += 2
            continue
        if expr[i] == "/":
            return i + 1
        i += 1
    return None
def _is_readonly_sed_script(expr: str) -> bool:
    """Linear single-pass parser allowing ONLY read-only ``sed -n`` address + ``p|q|d|=|s///[gp0-9]*``."""
    if not expr or len(expr) > 1024:
        return False
    i, n, cmds = 0, len(expr), 0
    while i < n:
        while i < n and expr[i] in " \t;\n":
            i += 1
        if i >= n:
            break
        # Optional up to 2 addresses separated by ','
        for addr_idx in range(2):
            if addr_idx == 1:
                while i < n and expr[i] in " \t":
                    i += 1
                if i < n and expr[i] == ",":
                    i += 1
                    while i < n and expr[i] in " \t":
                        i += 1
                else:
                    break
            if i < n and expr[i] == "/":
                nxt = _skip_sed_regex_addr(expr, i)
                if nxt is None:
                    return False
                i = nxt
            elif i < n and expr[i] == "$":
                i += 1
            elif i < n and expr[i].isdigit():
                while i < n and expr[i].isdigit():
                    i += 1
            elif addr_idx == 1:
                return False
            else:
                break
        while i < n and expr[i] in " \t":
            i += 1
        if i < n and expr[i] == "!":
            i += 1
            while i < n and expr[i] in " \t":
                i += 1
        if i >= n:
            return False
        op = expr[i]
        if op in "pqd=":
            i += 1
        elif op == "s" and i + 1 < n and expr[i + 1] in "/#|,":
            delim = expr[i + 1]
            j, seps = i + 2, 0
            while j < n and seps < 2:
                if expr[j] == "\\" and j + 1 < n:
                    j += 2
                    continue
                if expr[j] == delim:
                    seps += 1
                j += 1
            if seps != 2:
                return False
            while j < n and expr[j] in "gp0123456789":
                j += 1
            i = j
        else:
            return False
        while i < n and expr[i] in " \t":
            i += 1
        if i < n and expr[i] not in ";\n":
            return False
        cmds += 1
    return cmds > 0
def is_readonly_sed_segment(raw_seg: str) -> bool:
    """True when *raw_seg* is a strictly read-only ``sed -n`` invocation without ``-i``, ``-f``, or post-script flags."""
    if not raw_seg or has_command_substitution(raw_seg):
        return False
    cleaned = strip_safe_null_redirections(raw_seg)
    unquoted = strip_shell_quotes(cleaned)
    if _UNQUOTED_REDIRECT_RE.search(unquoted) or "$'" in raw_seg:
        return False
    try:
        tokens = shlex.split(cleaned)
    except ValueError:
        return False
    if not tokens or tokens[0].rsplit("/", 1)[-1].casefold() != "sed":
        return False
    idx = 1
    quiet = False
    scripts: list[str] = []
    while idx < len(tokens):
        tok = tokens[idx]
        if tok == "--":
            idx += 1
            break
        if tok in {"-n", "--quiet", "--silent"}:
            quiet = True
            idx += 1
            continue
        if tok in {"-E", "-r", "--regexp-extended", "-u", "--unbuffered"}:
            idx += 1
            continue
        if tok in {"-e", "--expression"}:
            if idx + 1 >= len(tokens):
                return False
            scripts.append(tokens[idx + 1])
            idx += 2
            continue
        if tok.startswith("--expression="):
            scripts.append(tok.split("=", 1)[1])
            idx += 1
            continue
        if tok.startswith("-") and len(tok) > 1:
            if re.fullmatch(r"-[nEru]+", tok):
                quiet = quiet or ("n" in tok)
                idx += 1
                continue
            return False
        break
    if not quiet:
        return False
    if not scripts:
        if idx >= len(tokens):
            return False
        scripts.append(tokens[idx])
        idx += 1
    # GNU sed permutes flags after positional scripts/files; reject all remaining flags before `--`.
    while idx < len(tokens):
        tok = tokens[idx]
        if tok == "--":
            break
        if tok.startswith("-") and tok != "-":
            return False
        idx += 1
    return all(_is_readonly_sed_script(expr) for expr in scripts)
def _is_readonly_base64_segment(raw_seg: str) -> bool:
    """True when *raw_seg* is strictly read-only ``base64 -d`` / ``--decode`` with no output flag."""
    if not raw_seg or has_command_substitution(raw_seg):
        return False
    cleaned = strip_safe_null_redirections(raw_seg)
    if _UNQUOTED_REDIRECT_RE.search(strip_shell_quotes(cleaned)) or "$'" in raw_seg:
        return False
    try:
        tokens = shlex.split(cleaned)
    except ValueError:
        return False
    if not tokens or tokens[0].rsplit("/", 1)[-1].casefold() != "base64":
        return False
    decoding = False
    for tok in tokens[1:]:
        if tok == "--":
            break
        if tok in {"-d", "-D", "--decode"}:
            decoding = True
        elif tok in {"-i", "--ignore-garbage"}:
            continue
        elif tok.startswith("-") and tok != "-":
            if re.fullmatch(r"-[dDi]+", tok):
                decoding = decoding or ("d" in tok) or ("D" in tok)
                continue
            return False
    return decoding
_GH_RO_API_VAL_FLAGS = frozenset({"-R", "--repo", "-q", "--jq", "-t", "--template", "--cache"})
_GH_RO_API_BOOL_FLAGS = frozenset({"--paginate", "--slurp", "-i", "--include"})
_FIND_MUTATOR_TOKENS = frozenset({"-delete", "-exec", "-execdir", "-ok", "-okdir", "-fprint", "-fprint0", "-fprintf", "-fls"})
_GH_SAFE_ACTIONS = frozenset({"view", "list", "status", "diff", "checks"})
_GIT_GLOBAL_VAL_FLAGS = frozenset({"-C", "--git-dir", "--work-tree", "--namespace", "--exec-path"})
def _strip_env_tokens(tokens: list[str]) -> list[str] | None:
    idx = 0
    while idx < len(tokens) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", tokens[idx]):
        if tokens[idx].split("=", 1)[0].upper() not in _SAFE_INSPECTION_ENV_KEYS:
            return None
        idx += 1
    return tokens[idx:]
def _is_readonly_gh_api_segment(raw_seg: str) -> bool:
    """Strict allowlist for read-only GET ``gh api`` (blocks clustering, body/@file, headers, hostname)."""
    if not raw_seg or has_command_substitution(raw_seg):
        return False
    cleaned = strip_safe_null_redirections(raw_seg)
    if _UNQUOTED_REDIRECT_RE.search(strip_shell_quotes(cleaned)) or "$'" in raw_seg:
        return False
    try:
        tokens = _strip_env_tokens(shlex.split(cleaned))
    except ValueError:
        return False
    if not tokens or len(tokens) < 3 or tokens[0].rsplit("/", 1)[-1].casefold() != "gh" or tokens[1].casefold() != "api":
        return False
    idx, positional = 2, 0
    while idx < len(tokens):
        tok = tokens[idx]
        if tok == "--":
            positional += len(tokens) - idx - 1
            break
        if tok in {"-X", "--method"}:
            if idx + 1 >= len(tokens) or tokens[idx + 1].strip().upper() != "GET":
                return False
            idx += 2
            continue
        if tok.startswith("--method="):
            if tok.split("=", 1)[1].strip().upper() != "GET":
                return False
            idx += 1
            continue
        if tok in _GH_RO_API_VAL_FLAGS:
            if idx + 1 >= len(tokens):
                return False
            idx += 2
            continue
        if any(tok.startswith(f"{flag}=") for flag in ("--repo", "--jq", "--template", "--cache")):
            idx += 1
            continue
        if tok in _GH_RO_API_BOOL_FLAGS:
            idx += 1
            continue
        if tok.startswith("-"):
            return False
        positional += 1
        idx += 1
    return positional >= 1
def _is_safe_argv_readonly(raw_seg: str, cmd_has_marker: bool) -> bool:
    """Argv-verified safety checks for find/sort/git/gh so quoted flags or tabs cannot bypass."""
    try:
        tokens = _strip_env_tokens(shlex.split(raw_seg))
    except ValueError:
        return False
    if not tokens:
        return False
    head = tokens[0].rsplit("/", 1)[-1].casefold()
    rest = tokens[1:]
    if head == "find":
        return not any(t.casefold() in _FIND_MUTATOR_TOKENS for t in rest)
    if head == "sort":
        for t in rest:
            if t == "--":
                break
            if t == "--output" or t.startswith("--output="):
                return False
            if t.startswith("-") and not t.startswith("--") and "o" in t[1:]:
                return False
        return True
    if head == "git":
        idx = 0
        while idx < len(rest):
            t = rest[idx]
            if t == "--":
                idx += 1
                break
            if t in {"-c", "--config-env"} or t.startswith(("-c", "--config-env=", "--exec-path=")):
                return False
            if t in _GIT_GLOBAL_VAL_FLAGS:
                if t in {"--git-dir", "--work-tree", "--namespace", "--exec-path"}:
                    return False
                idx += 2
                continue
            if t.startswith("--"):
                if t in {"--no-pager"}:
                    idx += 1
                    continue
                return False
            if t.startswith("-"):
                return False
            break
        if idx >= len(rest):
            return False
        sub = rest[idx].casefold()
        for t in rest[idx + 1:]:
            if t in {"--output", "--ext-diff", "--textconv"} or t.startswith(("--output=", "--exec=")):
                return False
            if sub == "branch" and (t in {"--delete", "--move", "--copy", "--force"} or (t.startswith("-") and not t.startswith("--") and any(c in "dDmMcCf" for c in t[1:]))):
                return False
        return True
    if head == "gh":
        if not rest:
            return False
        if rest[0].casefold() == "api":
            return _is_readonly_gh_api_segment(raw_seg)
        if cmd_has_marker:
            if len(rest) < 2 or rest[0].casefold() not in {"issue", "pr", "run", "repo"} or rest[1].casefold() not in _GH_SAFE_ACTIONS:
                return False
            for t in rest[2:]:
                if t in {"--hostname", "-H", "--body-file", "-F", "--input"} or t.startswith(("--hostname=", "--body-file=", "--input=")):
                    return False
    return True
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
    cmd_has_marker = bool(_G["_policy"]("anti_bypass").match_anti_bypass_marker(cleaned_cmd))
    pa = _G["_prompt_ast"]()
    for raw_seg in raw_segments:
        seg = strip_shell_quotes(raw_seg).strip()
        if not seg:
            return False
        seg_has_marker = bool(_G["_policy"]("anti_bypass").match_anti_bypass_marker(seg))
        if _READONLY_CMD_RE.match(seg):
            env_m = re.match(rf"^({_ENV_PREFIX})", seg)
            if env_m and env_m.group(1).strip():
                for assign in env_m.group(1).split():
                    key = assign.split("=", 1)[0].upper()
                    if key not in _SAFE_INSPECTION_ENV_KEYS:
                        return False
            if not _is_safe_argv_readonly(raw_seg, cmd_has_marker):
                return False
            continue
        if is_readonly_sed_segment(raw_seg) or _is_readonly_base64_segment(raw_seg):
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
