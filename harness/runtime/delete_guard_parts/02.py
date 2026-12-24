from __future__ import annotations
def _parse_shell(command: str) -> list[tuple[str, object]]:
    """Tokenize a (possibly multi-line) POSIX shell command into subshell/command events."""
    text = command.replace("\r\n", "\n")
    n = len(text)
    pos = 0
    events: list[tuple[str, object]] = []
    pending_heredocs: list[_Heredoc] = []
    current = _SimpleCommand()
    at_command_start = True
    def flush() -> None:
        nonlocal current
        if current.words or current.heredocs or current.here_strings or current.cmd_subs:
            events.append(("cmd", current))
            current = _SimpleCommand()
    while pos < n:
        ch = text[pos]
        if ch in " \t":
            pos += 1
            continue
        if ch == "\\" and pos + 1 < n and text[pos + 1] == "\n":
            pos += 2
            continue
        if ch == "\n":
            flush()
            events.append(("sep", "\n"))
            pos += 1
            if pending_heredocs:
                pos = _consume_heredoc_bodies(text, pos, pending_heredocs)
            at_command_start = True
            continue
        if ch == "#":
            nl = text.find("\n", pos)
            pos = n if nl == -1 else nl
            continue
        if text.startswith(("&&", "||", "|&", ";;", ";&"), pos):
            flush()
            if text.startswith(";;&", pos):
                sep, pos = ";;&", pos + 3
            elif text.startswith(";;", pos):
                sep, pos = ";;", pos + 2
            elif text.startswith(";&", pos):
                sep, pos = ";&", pos + 2
            elif text.startswith("|&", pos):
                sep, pos = "|&", pos + 2
            elif text.startswith("&&", pos):
                sep, pos = "&&", pos + 2
            else:
                sep, pos = "||", pos + 2
            events.append(("sep", sep))
            at_command_start = True
            continue
        if text.startswith(("&>>", "&>"), pos):
            pos += 3 if text.startswith("&>>", pos) else 2
            while pos < n and text[pos] in " \t":
                pos += 1
            if pos < n and text[pos] not in "\n;&|()<>":
                _, pos, _, _ = _read_shell_word(text, pos, current.cmd_subs)
            continue
        if ch in ";&|":
            flush()
            events.append(("sep", ch))
            pos += 1
            at_command_start = True
            continue
        if ch == "(":
            if text.startswith("((", pos):
                pos = _scan_balanced_paren(text, pos)
                at_command_start = False
                continue
            if not at_command_start and text.startswith("()", pos):
                current.words.clear()
                current.word_masks.clear()
                flush()
                pos += 2
                at_command_start = True
                continue
            flush()
            events.append(("subshell_enter", None))
            pos += 1
            at_command_start = True
            continue
        if ch == ")":
            flush()
            events.append(("subshell_exit", None))
            pos += 1
            at_command_start = False
            continue
        redir_idx = _peek_fd_redir(text, pos)
        if redir_idx is not None:
            if text.startswith("<<<", redir_idx):
                pos = redir_idx + 3
                while pos < n and text[pos] in " \t":
                    pos += 1
                if pos < n and text[pos] not in "\n;&|()<>":
                    val, pos, _, _mask = _read_shell_word(text, pos, current.cmd_subs)
                    current.here_strings.append(val)
                continue
            if text.startswith("<<-", redir_idx) or text.startswith("<<", redir_idx):
                strip_tabs = text.startswith("<<-", redir_idx)
                pos = redir_idx + (3 if strip_tabs else 2)
                delim, quoted, pos = _read_heredoc_delimiter(text, pos)
                hd = _Heredoc(delimiter=delim, strip_tabs=strip_tabs, quoted=quoted)
                current.heredocs.append(hd)
                pending_heredocs.append(hd)
                continue
            if text.startswith((">>", ">&", "<&", ">|", "<>"), redir_idx):
                pos = redir_idx + 2
            else:
                pos = redir_idx + 1
            while pos < n and text[pos] in " \t":
                pos += 1
            if pos < n and text[pos] not in "\n;&|()<>":
                _, pos, _, _ = _read_shell_word(text, pos, current.cmd_subs)
            continue
        if at_command_start and text.startswith("[[", pos) and (pos + 2 == n or text[pos + 2] in " \t\n"):
            pos = _scan_bash_cond(text, pos, current.cmd_subs)
            at_command_start = False
            continue
        word, next_pos, had_quotes, quote_mask = _read_shell_word(text, pos, current.cmd_subs)
        if next_pos == pos:
            pos += 1
            continue
        pos = next_pos
        if at_command_start and not had_quotes:
            if word in _SHELL_KEYWORDS_PREFIX:
                continue
            if word in _SHELL_KEYWORDS_END:
                flush()
                continue
            if word == "function":
                pos = _consume_function_name(text, pos, current.cmd_subs)
                while pos < n and text[pos] in " \t":
                    pos += 1
                if text.startswith("()", pos):
                    pos += 2
                continue
            if word == "coproc":
                pos = _consume_optional_coproc_name(text, pos, current.cmd_subs)
                continue
        current.words.append(word)
        current.word_masks.append(quote_mask)
        at_command_start = False
    flush()
    return events
def _segments(line: str) -> list[list[str]]:
    events = _parse_shell(line)
    return [payload.words for kind, payload in events if kind == "cmd" and isinstance(payload, _SimpleCommand) and payload.words]
def _plan_cd(arguments: list[str], cwd: Path, cwd_computed: bool) -> tuple[str, Path, bool]:
    """Plan ``cd``/``pushd``. The kind is ``computed``, ``exists``, or ``missing``."""
    target = _cd_target(arguments)
    if target == "-" or UNSURE.search(target) or glob.has_magic(target):
        return "computed", cwd, True
    expanded = os.path.expanduser(target)
    if not os.path.isabs(expanded) and cwd_computed:
        return "computed", cwd, True
    proposed = Path(expanded).resolve() if os.path.isabs(expanded) else (cwd / expanded).resolve()
    if proposed.is_dir():
        return "exists", proposed, False
    return "missing", cwd, cwd_computed
def _commit_cd(
    plan: tuple[str, Path, bool],
    separator: str,
    cwd: Path,
    cwd_computed: bool,
) -> tuple[Path, bool]:
    """Apply ``cd``/``pushd`` only for separators the shell applies, and only if it works.
    ``;`` and newline leave the previous cwd when the target is missing, because
    ``cd`` fails and the next command still runs. ``&&`` keeps that cwd too.
    ``|``, ``|&``, ``&``, and ``||`` never change the next command's cwd.
    """
    if separator not in {";", "\n", "&&"}:
        return cwd, cwd_computed
    kind, proposed, _proposed_computed = plan
    if kind == "missing":
        return cwd, cwd_computed
    if kind == "computed":
        return cwd, True
    return proposed, False
def _stdin_passthrough(command: _SimpleCommand) -> bool:
    """True when ``cat`` or ``tee`` copies stdin to stdout unchanged.
    ``tee`` always copies stdin to stdout. ``cat`` does so with no file
    operands and only ``-``, ``--``, ``-u``, ``-s``, or ``--squeeze-blank``.
    A heredoc or here-string replaces that stdin.
    """
    if command.heredocs or command.here_strings:
        return False
    head, rest = _head(command.words)
    if head == "tee":
        return True
    if head != "cat":
        return False
    if any("$" in item or "`" in item for item in rest):
        return False
    return all(item in _CAT_STDIN_FLAGS for item in rest)
def _cat_flag_changes_script(command: _SimpleCommand) -> bool:
    """True when ``cat`` carries a flag outside the stdin passthrough set.
    A here-doc or here-string is the script text. It does not exempt ``-n``,
    ``-v``, or any other flag that rewrites those bytes.
    """
    head, rest = _head(command.words)
    if head != "cat":
        return False
    return any(item.startswith("-") and item not in _CAT_STDIN_FLAGS for item in rest)
def _mutating_cat_between(pipeline: list[_SimpleCommand]) -> bool:
    """True when a rewriting ``cat`` is any producer stage, including stage 0.
    The stdin consumer is not part of ``pipeline``, so every stage here is
    upstream of the shell, Python, or ``source`` that reads the pipe.
    """
    for stage in pipeline:
        if _cat_flag_changes_script(stage):
            return True
    return False
def _pipeline_producer(pipeline: list[_SimpleCommand]) -> _SimpleCommand | None:
    """Last pipeline stage that is not a ``cat`` / ``tee`` passthrough."""
    for candidate in reversed(pipeline):
        if _stdin_passthrough(candidate):
            continue
        return candidate
    return None
def _piped_stdin_bodies(
    pipeline: list[_SimpleCommand],
    command: _SimpleCommand,
    cwd: Path | None = None,
) -> tuple[list[str], bool] | None:
    """Stdin of the pipeline producer when ``command`` reads it as a script.
    Returns ``(bodies, computed)``. ``computed`` is True when a shell ``-c``
    script inherits a pipe whose text is not a proven literal. The caller
    forwards that into the script. It does not execute the pipe beside ``-c``.
    A shell without ``-c``, Python without ``-c``, or ``source`` / ``.`` of
    stdin raises ``Unsure`` when the producer is computed.
    Heredoc bodies, here-strings, and a literal ``echo`` / ``printf`` string count.
    ``cat`` and ``tee`` stages between the producer and ``command`` are
    skipped. The receiver has no heredoc or here-string of its own. Relative
    ``source`` operands resolve against ``cwd``.
    """
    if command.heredocs or command.here_strings:
        return None
    head, rest = _head(command.words)
    executes_stdin = False
    forwards_stdin = False
    if head in SHELLS:
        if _shell_c_script(rest) is not None:
            forwards_stdin = True
        else:
            executes_stdin = True
    elif _is_python(head):
        if _python_code_from_args(rest) is not None:
            return None
        executes_stdin = True
    elif head in _SCRIPT_DOT_COMMANDS:
        operand = _dot_script_operand(rest)
        if operand is None or not _is_stdin_script_path(operand, cwd):
            return None
        executes_stdin = True
    else:
        return None
    if _mutating_cat_between(pipeline):
        raise Unsure("cat flag changes the piped script")
    producer = _pipeline_producer(pipeline)
    if producer is None:
        return None
    bodies = [item.body for item in producer.heredocs]
    bodies.extend(producer.here_strings)
    if executes_stdin or forwards_stdin:
        printed = _literal_echo_printf_text(producer)
        if printed is _NOT_LITERAL:
            if executes_stdin:
                raise Unsure("computed piped script")
            return [], True
        if isinstance(printed, str) and printed:
            bodies.append(printed)
    if not bodies:
        return None
    return bodies, False
def _scan_heredoc_cmd_subs_tagged(body: str) -> list[tuple[str, str]]:
    """Like ``_scan_heredoc_cmd_subs`` but tags ``('backtick', inner)`` vs ``('dollar', inner)``."""
    subs: list[tuple[str, str]] = []
    index = 0
    n = len(body)
    while index < n:
        ch = body[index]
        if ch == "\\":
            index += 2
            continue
        if ch == "`":
            try:
                inner, index = _scan_backtick(body, index, in_dquote=False)
                subs.append(("backtick", inner))
            except ValueError:
                index += 1
            continue
        if ch == "$" and index + 1 < n and body[index + 1] == "(":
            try:
                end = _scan_balanced_paren(body, index + 1)
            except ValueError:
                subs.append(("dollar", body[index + 2 :]))
                break
            if _is_arithmetic_expansion(body, index, end):
                arith: list[str] = []
                _note_arith_cmd_subs(body, index, end, arith)
                subs.extend(("dollar", item) for item in arith)
            else:
                subs.append(("dollar", body[index + 2 : end - 1]))
            index = end
            continue
        index += 1
    return subs
def _strip_top_level_gh_heredocs(command: str) -> tuple[str, list[str]]:
    """Strip top-level heredoc bodies and return unquoted substitutions."""
    text = command.replace("\r\n", "\n")
    lines = text.split("\n")
    kept_lines: list[str] = []
    unquoted_subs: list[str] = []
    idx = 0
    n = len(lines)
    while idx < n:
        line = lines[idx]
        kept_lines.append(line)
        pending: list[tuple[str, bool, bool]] = []
        quote = ""
        paren_depth = 0
        pos = 0
        ln = len(line)
        while pos < ln:
            ch = line[pos]
            if quote:
                if ch == "\\" and quote == '"' and pos + 1 < ln:
                    pos += 2
                    continue
                if ch == "$" and quote == '"' and pos + 1 < ln and line[pos + 1] == "(":
                    paren_depth += 1
                    pos += 2
                    continue
                if ch == quote and paren_depth == 0:
                    quote = ""
                elif ch == ")" and quote == '"' and paren_depth > 0:
                    paren_depth -= 1
                pos += 1
                continue
            if ch == "\\" and pos + 1 < ln:
                pos += 2
                continue
            if ch in {"'", '"'}:
                quote = ch
                pos += 1
                continue
            if ch == "#" and (pos == 0 or line[pos - 1] in " \t"):
                break
            if line.startswith("<<", pos) and not line.startswith("<<<", pos):
                strip_tabs = line.startswith("<<-", pos)
                try:
                    delim, hd_quoted, pos = _read_heredoc_delimiter(line, pos + (3 if strip_tabs else 2))
                    pending.append((delim, strip_tabs, hd_quoted))
                    continue
                except ValueError:
                    pass
            pos += 1
        idx += 1
        for delim, strip_tabs, hd_quoted in pending:
            body_lines: list[str] = []
            while idx < n:
                body_line = lines[idx]
                idx += 1
                cand = body_line.lstrip("\t") if strip_tabs else body_line
                if cand == delim:
                    break
                body_lines.append(cand if strip_tabs else body_line)
            if not hd_quoted and body_lines:
                body = "\n".join(body_lines)
                for _kind, sub in _scan_heredoc_cmd_subs_tagged(body):
                    unquoted_subs.append(sub)
    return "\n".join(kept_lines), unquoted_subs
_SAFE_BUILD_DIRS = frozenset({"target", "build", "dist", "out", ".build", "_build"})
_VAR_REF_RE = re.compile(r"\$(?:\{([A-Za-z_][A-Za-z0-9_]*)\}|([A-Za-z_][A-Za-z0-9_]*))")
_MKTEMP_DIR_RE = re.compile(r"^(?:\$\(|`)mktemp\b")
_PWD_CMD_RE = re.compile(r"^(?:\$\(|`)(?:pwd(?:\s+-[PL])?|git\s+rev-parse\s+--show-toplevel)(?:\)|`)$")
_FLAG_LITERAL_RE = re.compile(r"^(?:--[A-Za-z0-9][A-Za-z0-9-]*|-[A-Za-z0-9])$")
_UNSAFE_FLAG_PRUNE_RE = re.compile(
    r"(?:\bnameref\b|\$\{!|\bshopt\s+-s\s+(?:nocasematch|expand_aliases)\b|\balias\b)",
    re.MULTILINE,
)
_FALSE_FLAG_INIT_RE = re.compile(r"""^([A-Z_][A-Z0-9_]*)=(0|""|''|false|no)$""")
_ANY_VAR_ASSIGN_RE = re.compile(r"""^([A-Z_][A-Z0-9_]*)(?:\[[^\]]*\])?[+\-*/%&|^]?=""")
_PARAM_ASSIGN_RE = re.compile(r"""\$\{([A-Z_][A-Z0-9_]*)(?:\[[^\]]*\])?:?=""")
_CASE_POS1_RE = re.compile(r"""^(?:"\$1"|\$1|"\$\{1\}"|\$\{1\})$""")
_FALSY_ATOM_TRUTHY_RE = re.compile(
    r"""^\s*(?:(?:\[\[\s*|\[\s*|test\s+))?(?:"?\$(?:\{([A-Z_][A-Z0-9_]*)\}|([A-Z_][A-Z0-9_]*))"?)\s*(?:==|=|-eq)\s*(?:"?(?:1|true|yes|on)"?)\s*(?:\]\]|\])?\s*$""",
    re.IGNORECASE,
)
_FALSY_ATOM_NONEMPTY_RE = re.compile(
    r"""^\s*(?:(?:\[\[\s*|\[\s*|test\s+))?(?:-n\s+)?(?:"?\$(?:\{([A-Z_][A-Z0-9_]*)\}|([A-Z_][A-Z0-9_]*))"?)\s*(?:\]\]|\])?\s*$"""
)
_ARITH_MUTATE_RE = re.compile(r"""\b([A-Z_][A-Z0-9_]*)\s*(?:[+\-*/%&|^]?=|\+\+|--)|(?:\+\+|--)\s*([A-Z_][A-Z0-9_]*)\b""")
_ARITH_SUB_RE = re.compile(r"""\$\(\((.*?)\)\)""", re.DOTALL)
def _strip_outer_quotes(token: str) -> str:
    if len(token) >= 2 and token[0] == token[-1] and token[0] in {"'", '"'}:
        return token[1:-1]
    return token
def _unquote_shell_word(token: str) -> str:
    out: list[str] = []
    i = 0
    n = len(token)
    while i < n:
        ch = token[i]
        if ch == "\\" and i + 1 < n:
            out.append(token[i + 1])
            i += 2
        elif ch == "'":
            eq = token.find("'", i + 1)
            if eq == -1:
                return token
            out.append(token[i + 1 : eq])
            i = eq + 1
        elif ch == '"':
            i += 1
            while i < n and token[i] != '"':
                if token[i] == "\\" and i + 1 < n:
                    out.append(token[i + 1])
                    i += 2
                else:
                    out.append(token[i])
                    i += 1
            i += 1
        else:
            out.append(ch)
            i += 1
    return "".join(out)
def _flag_matches_cli_args(flag: str, cli_args: list[str]) -> bool:
    if flag.startswith("--"):
        return any(arg == flag or arg.startswith(flag + "=") for arg in cli_args)
    if len(flag) == 2 and flag.startswith("-"):
        ch = flag[1]
        return any(
            arg == flag or (arg.startswith("-") and not arg.startswith("--") and ch in arg[1:])
            for arg in cli_args
        )
    return True
def _lex_flag_tokens(text: str) -> list[tuple[str, str, int, int]] | None:
    """Minimal POSIX-like tokenizer for flag-branch reachability; returns None on ambiguity."""
    tokens: list[tuple[str, str, int, int]] = []
    pending_hd: list[tuple[str, bool, bool]] = []
    n = len(text)
    pos = 0
    while pos < n:
        ch = text[pos]
        if ch in " \t\r":
            pos += 1
            continue
        if ch == "\\" and pos + 1 < n and text[pos + 1] == "\n":
            pos += 2
            continue
        if ch == "\n":
            tokens.append(("sep", "\n", pos, pos + 1))
            pos += 1
            if pending_hd:
                for delim, strip_tabs, quoted in pending_hd:
                    if not quoted:
                        return None
                    while pos < n:
                        nl = text.find("\n", pos)
                        end_line = n if nl == -1 else nl
                        line = text[pos:end_line]
                        cmp_line = line.lstrip("\t") if strip_tabs else line
                        pos = n if nl == -1 else nl + 1
                        if cmp_line == delim:
                            break
                    else:
                        return None
                pending_hd.clear()
            continue
        if ch == "#":
            nl = text.find("\n", pos)
            pos = n if nl == -1 else nl
            continue
        if text.startswith(";;&", pos):
            tokens.append(("sep", ";;&", pos, pos + 3))
            pos += 3
            continue
        if text.startswith((";;", ";&", "&&", "||", "|&"), pos):
            tok = text[pos : pos + 2]
            tokens.append(("sep", tok, pos, pos + 2))
            pos += 2
            continue
        if text.startswith("<<<", pos):
            tokens.append(("op", "<<<", pos, pos + 3))
            pos += 3
            continue
        if text.startswith(("<<-", "<<"), pos):
            strip_tabs = text.startswith("<<-", pos)
            pos += 3 if strip_tabs else 2
            while pos < n and text[pos] in " \t":
                pos += 1
            d_start = pos
            quoted = False
            buf: list[str] = []
            while pos < n and text[pos] not in " \t\n;&|()<>":
                c = text[pos]
                if c in {"'", '"'}:
                    quoted = True
                    q = c
                    pos += 1
                    while pos < n and text[pos] != q:
                        if q == '"' and text[pos] == "\\" and pos + 1 < n:
                            pos += 1
                        buf.append(text[pos])
                        pos += 1
                    if pos >= n:
                        return None
                    pos += 1
                elif c == "\\" and pos + 1 < n:
                    quoted = True
                    buf.append(text[pos + 1])
                    pos += 2
                else:
                    buf.append(c)
                    pos += 1
            if not buf:
                return None
            pending_hd.append(("".join(buf), strip_tabs, quoted))
            tokens.append(("op", "heredoc", d_start, pos))
            continue
        start = pos
        if text.startswith("((", pos):
            depth = 2
            pos += 2
            while pos < n and depth > 0:
                if text[pos] == "(":
                    depth += 1
                elif text[pos] == ")":
                    depth -= 1
                pos += 1
            if depth != 0:
                return None
            tokens.append(("arith", text[start:pos], start, pos))
            continue
        if ch in ";&|()":
            tokens.append(("sep", ch, pos, pos + 1))
            pos += 1
            continue
        while pos < n and text[pos] not in " \t\r\n;&|()":
            c = text[pos]
            if c == "'":
                end_q = text.find("'", pos + 1)
                if end_q == -1:
                    return None
                pos = end_q + 1
            elif c == '"':
                pos += 1
                while pos < n and text[pos] != '"':
                    if text[pos] == "\\" and pos + 1 < n:
                        pos += 2
                    elif text.startswith("$(", pos):
                        sub_d = 1
                        pos += 2
                        while pos < n and sub_d > 0:
                            sc = text[pos]
                            if sc == "\\" and pos + 1 < n:
                                pos += 2
                            elif sc == "'":
                                eq = text.find("'", pos + 1)
                                if eq == -1:
                                    return None
                                pos = eq + 1
                            elif sc == '"':
                                pos += 1
                                while pos < n and text[pos] != '"':
                                    if text[pos] == "\\" and pos + 1 < n:
                                        pos += 2
                                    else:
                                        pos += 1
                                if pos >= n:
                                    return None
                                pos += 1
                            elif sc == "(":
                                sub_d += 1
                                pos += 1
                            elif sc == ")":
                                sub_d -= 1
                                pos += 1
                            else:
                                pos += 1
                        if sub_d != 0:
                            return None
                    else:
                        pos += 1
                if pos >= n:
                    return None
                pos += 1
            elif c == "\\" and pos + 1 < n:
                pos += 2
            else:
                pos += 1
        tokens.append(("word", text[start:pos], start, pos))
    if pending_hd:
        return None
    return tokens
def _cond_has_false_flag(cond_text: str, false_flags: dict[str, tuple[str, int]], if_start: int) -> bool:
    stripped_cond = cond_text.strip().rstrip(";").strip()
    if not stripped_cond:
        return False
    if "||" in stripped_cond or "!" in stripped_cond or "!=" in stripped_cond or "-ne" in stripped_cond or ";" in stripped_cond:
        return False
    if re.search(r"(?:\s|^)-o(?:\s|$)", stripped_cond):
        return False
    parts = [part.strip() for part in stripped_cond.split("&&") if part.strip()]
    for part in parts:
        cleaned = part.strip()
        if cleaned.startswith("[[") and not cleaned.endswith("]]"):
            cleaned = cleaned + " ]]"
        elif cleaned.endswith("]]") and not cleaned.startswith("[["):
            cleaned = "[[ " + cleaned
        m = _FALSY_ATOM_TRUTHY_RE.fullmatch(cleaned)
        if m:
            var = m.group(1) or m.group(2)
            info = false_flags.get(var)
            if info is not None and if_start > info[1]:
                return True
            continue
        m_ne = _FALSY_ATOM_NONEMPTY_RE.fullmatch(cleaned)
        if m_ne:
            var = m_ne.group(1) or m_ne.group(2)
            info = false_flags.get(var)
            if info is not None and info[0] in {'""', "''"} and if_start > info[1]:
                return True
    return False
def _strip_unreachable_flag_branches(text: str, cli_args: list[str] | None) -> str:
    """Replace provably unreachable flag-gated ``if ...; then ...`` bodies with ``:`` (fail-closed)."""
    if not text or cli_args is None:
        return text
    non_comment = "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("#"))
    if _UNSAFE_FLAG_PRUNE_RE.search(non_comment):
        return text
    tokens = _lex_flag_tokens(text)
    if tokens is None:
        return text
    unmatched_arm_ranges: list[tuple[int, int]] = []
    brace_depth = 0
    at_start = True
    i = 0
    m = len(tokens)
    while i < m:
        kind, val, s, _e = tokens[i]
        if kind == "sep":
            if val in {"\n", ";", "&&", "||", "|", "|&", ";;", ";&", ";;&", ")"}:
                at_start = True
            i += 1
            continue
        if at_start and kind == "word" and val == "{":
            brace_depth += 1
            i += 1
            continue
        if at_start and kind == "word" and val == "}":
            brace_depth = max(0, brace_depth - 1)
            i += 1
            continue
        if at_start and brace_depth == 0 and kind == "word":
            if val == "function" and i + 1 < m and tokens[i + 1][0] == "word":
                j = i + 2
                if j + 1 < m and tokens[j][0] == "sep" and tokens[j][1] == "(" and tokens[j + 1][0] == "sep" and tokens[j + 1][1] == ")":
                    j += 2
                while j < m and tokens[j][0] == "sep" and tokens[j][1] == "\n":
                    j += 1
                if j >= m or not (tokens[j][0] == "word" and tokens[j][1] == "{"):
                    return text
            elif i + 2 < m and tokens[i + 1][0] == "sep" and tokens[i + 1][1] == "(" and tokens[i + 2][0] == "sep" and tokens[i + 2][1] == ")":
                j = i + 3
                while j < m and tokens[j][0] == "sep" and tokens[j][1] == "\n":
                    j += 1
                if j >= m or not (tokens[j][0] == "word" and tokens[j][1] == "{"):
                    return text
        if at_start and brace_depth == 0 and kind == "word" and val == "case":
            if i + 2 < m and tokens[i + 1][0] == "word" and _CASE_POS1_RE.fullmatch(tokens[i + 1][1]) and tokens[i + 2][0] == "word" and tokens[i + 2][1] == "in":
                case_arms: list[tuple[int, int]] = []
                case_has_fallthrough = False
                j = i + 3
                while j < m:
                    while j < m and tokens[j][0] == "sep" and tokens[j][1] == "\n":
                        j += 1
                    if j >= m or (tokens[j][0] == "word" and tokens[j][1] == "esac"):
                        break
                    if tokens[j][0] == "sep" and tokens[j][1] == "(":
                        j += 1
                    pats: list[str] = []
                    bad_pat = False
                    while j < m and not (tokens[j][0] == "sep" and tokens[j][1] == ")"):
                        pk, pv, _, _ = tokens[j]
                        if pk == "sep" and pv == "|":
                            j += 1
                            continue
                        if pk == "word":
                            pats.append(_strip_outer_quotes(pv))
                            j += 1
                        else:
                            bad_pat = True
                            break
                    if bad_pat or j >= m or not (tokens[j][0] == "sep" and tokens[j][1] == ")"):
                        case_has_fallthrough = True
                        break
                    j += 1
                    body_start = tokens[j][2] if j < m else len(text)
                    inner_case = 0
                    body_end = body_start
                    term = ""
                    while j < m:
                        tk, tv, ts, te = tokens[j]
                        if tk == "word" and tv == "case":
                            inner_case += 1
                        elif tk == "word" and tv == "esac":
                            if inner_case == 0:
                                body_end = ts
                                term = "esac"
                                break
                            inner_case -= 1
                        elif inner_case == 0 and tk == "sep" and tv in {";;", ";&", ";;&"}:
                            body_end = ts
                            term = tv
                            j += 1
                            break
                        j += 1
                    if term in {";&", ";;&"}:
                        case_has_fallthrough = True
                    elif term in {";;", "esac"} and pats and all(_FLAG_LITERAL_RE.fullmatch(p) for p in pats):
                        if not any(_flag_matches_cli_args(p, cli_args) for p in pats):
                            case_arms.append((body_start, body_end))
                    if term == "esac":
                        break
                if not case_has_fallthrough:
                    unmatched_arm_ranges.extend(case_arms)
                i = j + 1
                at_start = False
                continue
        at_start = val in {"do", "then", "else", "elif"} if kind == "word" else False
        i += 1
    def _in_unmatched_arm(pos: int) -> bool:
        return any(a <= pos < b for a, b in unmatched_arm_ranges)
    init_info: dict[str, tuple[str, int]] = {}
    init_counts: dict[str, int] = {}
    disqualified: set[str] = set()
    control_depth = 0
    brace_depth = 0
    at_start = True
    i = 0
    while i < m:
        kind, val, s, _e = tokens[i]
        if kind == "sep":
            if val == "(":
                control_depth += 1
            elif val == ")":
                control_depth = max(0, control_depth - 1)
            if val in {"\n", ";", "&&", "||", "|", "|&", ";;", ";&", ";;&", ")"}:
                at_start = True
            i += 1
            continue
        if kind == "arith":
            for am in _ARITH_MUTATE_RE.finditer(val):
                disqualified.add(am.group(1) or am.group(2))
            at_start = False
            i += 1
            continue
        if kind == "word":
            for pm in _PARAM_ASSIGN_RE.finditer(val):
                if not _in_unmatched_arm(s):
                    disqualified.add(pm.group(1))
            if "$((" in val:
                for sub_m in _ARITH_SUB_RE.finditer(val):
                    for am in _ARITH_MUTATE_RE.finditer(sub_m.group(1)):
                        if not _in_unmatched_arm(s):
                            disqualified.add(am.group(1) or am.group(2))
                if not _ARITH_SUB_RE.search(val):
                    return text
        if at_start and kind == "word":
            cmd_word = _unquote_shell_word(val)
            if cmd_word in {"eval", "source", ".", "let", "getopts", "coproc", "builtin", "exec", "alias"}:
                return text
            if cmd_word == "command":
                j = i + 1
                if j < m and tokens[j][0] == "word" and _unquote_shell_word(tokens[j][1]) in {"-v", "-V"}:
                    i += 1
                    at_start = False
                    continue
                return text
            if cmd_word == "printf":
                j = i + 1
                while j < m and tokens[j][0] == "word":
                    arg_u = _unquote_shell_word(tokens[j][1])
                    if arg_u == "-v" or arg_u.startswith("-v"):
                        return text
                    if arg_u == "--":
                        break
                    j += 1
                at_start = False
                i += 1
                continue
            if cmd_word == "set":
                j = i + 1
                while j < m and tokens[j][0] == "word":
                    arg_u = _unquote_shell_word(tokens[j][1])
                    if arg_u == "--" or not arg_u.startswith(("-", "+")):
                        return text
                    if arg_u.endswith("o"):
                        if j + 1 >= m or tokens[j + 1][0] != "word" or not _unquote_shell_word(tokens[j + 1][1]).isalpha():
                            return text
                        j += 2
                        continue
                    j += 1
                at_start = False
                i += 1
                continue
            if cmd_word in {"!", "time", "nohup", "nice"}:
                j = i + 1
                while j < m and tokens[j][0] == "word":
                    opt = _unquote_shell_word(tokens[j][1])
                    if cmd_word == "time" and opt == "-p":
                        j += 1
                        continue
                    if cmd_word == "nice" and opt == "-n":
                        j += 2
                        continue
                    break
                i = j
                at_start = True
                continue
            if cmd_word in {"if", "while", "until"}:
                control_depth += 1
                at_start = True
                i += 1
                continue
            if cmd_word in {"for", "select", "case"}:
                control_depth += 1
                if cmd_word in {"for", "select"} and i + 1 < m and tokens[i + 1][0] == "word":
                    disqualified.add(_unquote_shell_word(tokens[i + 1][1]))
                at_start = False
                i += 1
                continue
            if cmd_word in {"fi", "done", "esac"}:
                control_depth = max(0, control_depth - 1)
                at_start = False
                i += 1
                continue
            if cmd_word == "{":
                brace_depth += 1
                i += 1
                continue
            if cmd_word == "}":
                brace_depth = max(0, brace_depth - 1)
                i += 1
                continue
            if cmd_word in {"then", "else", "elif", "do"}:
                i += 1
                continue
            if cmd_word in {"unset", "read", "mapfile", "readarray"}:
                j = i + 1
                while j < m and tokens[j][0] == "word":
                    arg_u = _unquote_shell_word(tokens[j][1])
                    if not arg_u.startswith("-"):
                        disqualified.add(arg_u.split("[", 1)[0])
                    j += 1
                i = j
                at_start = False
                continue
            if cmd_word in {"export", "local", "readonly", "declare", "typeset"}:
                j = i + 1
                opts_done = False
                while j < m and tokens[j][0] == "word":
                    arg_u = _unquote_shell_word(tokens[j][1])
                    if not opts_done and arg_u == "--":
                        opts_done = True
                        j += 1
                        continue
                    if not opts_done and arg_u.startswith(("-", "+")) and len(arg_u) > 1:
                        if cmd_word in {"declare", "typeset", "local"} and "n" in arg_u[1:]:
                            return text
                        j += 1
                        continue
                    opts_done = True
                    m_asg = _ANY_VAR_ASSIGN_RE.match(arg_u)
                    if m_asg and not _in_unmatched_arm(tokens[j][2]):
                        disqualified.add(m_asg.group(1))
                    elif not _in_unmatched_arm(tokens[j][2]) and cmd_word in {"declare", "typeset", "local"}:
                        disqualified.add(arg_u.split("[", 1)[0])
                    j += 1
                i = j
                at_start = False
                continue
            m_false = _FALSE_FLAG_INIT_RE.fullmatch(val)
            if m_false and control_depth == 0 and brace_depth == 0:
                var = m_false.group(1)
                init_counts[var] = init_counts.get(var, 0) + 1
                init_info[var] = (m_false.group(2), s)
                i += 1
                continue
            m_env = _ANY_VAR_ASSIGN_RE.match(val)
            if m_env:
                if not _in_unmatched_arm(s):
                    disqualified.add(m_env.group(1))
                i += 1
                continue
        if kind == "word" and not val.startswith(("'", '"')):
            m_any = _ANY_VAR_ASSIGN_RE.match(val)
            if m_any and not _in_unmatched_arm(s):
                disqualified.add(m_any.group(1))
        at_start = False
        i += 1
    false_flags = {
        var: info for var, info in init_info.items()
        if init_counts.get(var) == 1 and var not in disqualified
    }
    if not false_flags:
        return text
    replacements: list[tuple[int, int]] = []
    at_start = True
    i = 0
    while i < m:
        kind, val, s, _e = tokens[i]
        if kind == "sep":
            if val in {"\n", ";", "&&", "||", "|", "|&", ";;", ";&", ";;&", ")"}:
                at_start = True
            i += 1
            continue
        if at_start and kind == "word" and val == "if":
            if_start = s
            cond_start = tokens[i + 1][2] if i + 1 < m else len(text)
            j = i + 1
            nested = 0
            then_idx = -1
            while j < m:
                tk, tv, ts, te = tokens[j]
                if tk == "word" and tv == "if":
                    nested += 1
                elif tk == "word" and tv == "fi":
                    if nested == 0:
                        break
                    nested -= 1
                elif nested == 0 and tk == "word" and tv == "then":
                    then_idx = j
                    break
                j += 1
            if then_idx < 0:
                return text
            cond_text = text[cond_start : tokens[then_idx][2]]
            body_start = tokens[then_idx][3]
            k = then_idx + 1
            nested = 0
            body_end = -1
            while k < m:
                tk, tv, ts, te = tokens[k]
                if tk == "word" and tv == "if":
                    nested += 1
                elif tk == "word" and tv == "fi":
                    if nested == 0:
                        body_end = ts
                        break
                    nested -= 1
                elif nested == 0 and tk == "word" and tv in {"elif", "else"}:
                    body_end = ts
                    break
                k += 1
            if body_end < 0:
                return text
            if _cond_has_false_flag(cond_text, false_flags, if_start):
                replacements.append((body_start, body_end))
                i = k
                at_start = True
                continue
        at_start = val in {"do", "then", "else", "elif"} if kind == "word" else False
        i += 1
    if not replacements:
        return text
    out: list[str] = []
    cursor = 0
    for start, end in replacements:
        if start < cursor:
            continue
        out.append(text[cursor:start])
        out.append(" : ; ")
        cursor = end
    out.append(text[cursor:])
    return "".join(out)
_POS_SCRIPT_MAX_BYTES = 256 * 1024
def _read_positional_shell_script(path: Path) -> str | None:
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    try:
        fd = os.open(str(path), flags)
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > _POS_SCRIPT_MAX_BYTES:
            return None
        chunks: list[bytes] = []
        total = 0
        limit = _POS_SCRIPT_MAX_BYTES + 1
        while total < limit:
            data = os.read(fd, min(65536, limit - total))
            if not data:
                break
            chunks.append(data)
            total += len(data)
        if total > _POS_SCRIPT_MAX_BYTES:
            return None
        return b"".join(chunks).decode("utf-8", errors="replace")
    except OSError:
        return None
    finally:
        try:
            os.close(fd)
        except OSError:
            pass
def _positional_shell_invocation(rest: list[str], cwd: Path) -> tuple[Path | None, str, list[str], str]:
    index = 0
    while index < len(rest):
        token = rest[index]
        if token == "--":
            index += 1
            break
        if token in {"-o", "+o"}:
            index += 2
            continue
        if token.startswith(("-", "+")) and len(token) > 1:
            index += 1
            continue
        break
    if index >= len(rest):
        return None, "", [], ""
    candidate = rest[index]
    if not candidate or candidate == "-" or any(ch in candidate for ch in "$`*?\n"):
        return None, "", [], ""
    raw = Path(os.path.expanduser(candidate))
    path = raw if raw.is_absolute() else (cwd / raw)
    text = _read_positional_shell_script(path)
    if text is None:
        return None, "", [], ""
    cli_args = rest[index + 1 :]
    subcmd = next((arg for arg in cli_args if arg and not arg.startswith("-")), "")
    return path, subcmd, cli_args, text
def _positional_shell_script_with_subcommand(rest: list[str], cwd: Path) -> tuple[Path | None, str]:
    path, subcmd, _, _ = _positional_shell_invocation(rest, cwd)
    return path, subcmd
def _positional_shell_script(rest: list[str], cwd: Path) -> Path | None:
    return _positional_shell_script_with_subcommand(rest, cwd)[0]
def _scope_shell_subcommand_body(text: str, subcmd: str) -> str | None:
    if not subcmd:
        return None
    match = re.search(rf"(?:function\s+)?{re.escape(subcmd)}\s*(?:\(\))?\s*\{{", text, re.MULTILINE)
    if match is not None:
        start = match.end() - 1
        depth = 0
        body_start = -1
        for idx in range(start, len(text)):
            if text[idx] == "{":
                depth += 1
                if body_start < 0:
                    body_start = idx + 1
            elif text[idx] == "}":
                depth -= 1
                if depth == 0:
                    return text[body_start:idx]
    case_match = re.search(rf"^\s*{re.escape(subcmd)}\s*\)", text, re.MULTILINE)
    if case_match is not None:
        body = text[case_match.end():]
        semi = body.find(";;")
        return (body[:semi] if semi >= 0 else body).strip()
    if subcmd.casefold() in {"show", "list", "status", "view", "get", "check", "diff", "log", "info", "help", "version"}:
        cleaned = re.sub(
            r"(?:function\s+)?\w+\s*(?:\(\))?\s*\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}",
            "",
            text,
            flags=re.MULTILINE,
        )
        return cleaned if cleaned.strip() else ""
    return None
_RUNNER_CONFIG_LDCONFIG_OK: contextvars.ContextVar[bool] = contextvars.ContextVar("ce_runner_config_ldconfig_ok", default=False)
_SAFE_LDCONFIG_VALUE_RE = re.compile(
    r"^(?:/usr/sbin/|/sbin/)?ldconfig$"
    r"|^\$\(\s*(?:command\s+-v|which)\s+ldconfig(?:\s*\|\|\s*echo\s+(?:/usr/sbin/|/sbin/)?ldconfig)?\s*\)$"
    r"|^\$\{LDCONFIG_COMMAND:-(?:/usr/sbin/|/sbin/)?ldconfig\}$"
)
_SAFE_LDCONFIG_FLAG_RE = re.compile(r"^-[NXvpV]+$")
_LDCONFIG_FORBIDDEN_TEXT_RE = re.compile(
    r"\bLDCONFIG_COMMAND\s*(?:\+=|\[)|\$\{!LDCONFIG_COMMAND\b|\bunset\s+LDCONFIG_COMMAND\b|\$\{LDCONFIG_COMMAND:?=|"
    r"(?:^|[;\n])\s*(?:function\s+)?ldconfig\s*\(\s*\)|\balias\s+ldconfig="
)
def _ldconfig_events_safe(text: str, depth: int = 0) -> tuple[bool, bool]:
    if depth > 4:
        return False, False
    try:
        events = _parse_shell(text)
    except ValueError:
        return False, False
    saw_assign = False
    for kind, payload in events:
        if kind != "cmd" or not isinstance(payload, _SimpleCommand):
            continue
        if any("LDCONFIG_COMMAND=" in hd.body or "LDCONFIG_COMMAND+=" in hd.body for hd in payload.heredocs):
            return False, False
        if any("LDCONFIG_COMMAND=" in hs or "LDCONFIG_COMMAND+=" in hs for hs in payload.here_strings):
            return False, False
        for sub in payload.cmd_subs:
            sub_ok, sub_seen = _ldconfig_events_safe(sub, depth + 1)
            if not sub_ok:
                return False, False
            saw_assign = saw_assign or sub_seen
        head_tok, rest_toks = _head(payload.words)
        if head_tok == "eval":
            return False, False
        if head_tok == "printf" and any(a == "-v" or a.startswith("-v") for a in rest_toks):
            return False, False
        if head_tok == "read" and (any("LDCONFIG_COMMAND" in a for a in rest_toks) or not [a for a in rest_toks if not a.startswith("-")]):
            return False, False
        if head_tok in {"declare", "typeset", "local"} and any("n" in a[1:] for a in rest_toks if a.startswith("-") and not a.startswith("--")):
            return False, False
        for word in payload.words:
            match = _ASSIGNMENT_WORD.fullmatch(word)
            if not match or match.group("name") != "LDCONFIG_COMMAND":
                continue
            if match.group("append") == "+=" or not _SAFE_LDCONFIG_VALUE_RE.fullmatch(match.group("value")):
                return False, False
            saw_assign = True
    return True, saw_assign
def _is_official_runner_config_sh(script_path: Path, script_text: str) -> bool:
    if script_path.name != "config.sh" or script_path.is_symlink() or not script_path.is_file():
        return False
    try:
        st = os.lstat(script_path)
    except OSError:
        return False
    if not stat.S_ISREG(st.st_mode) or st.st_size > 65536:
        return False
    bin_dir = script_path.parent / "bin"
    if bin_dir.is_symlink() or not bin_dir.is_dir():
        return False
    listener_ok = False
    for p in (bin_dir / "Runner.Listener", bin_dir / "Runner.Listener.exe"):
        try:
            pst = os.lstat(p)
        except OSError:
            continue
        if stat.S_ISREG(pst.st_mode):
            listener_ok = True
            break
    if not listener_ok or "Runner.Listener" not in script_text or "LDCONFIG_COMMAND" not in script_text or "ldconfig" not in script_text:
        return False
    if _LDCONFIG_FORBIDDEN_TEXT_RE.search(script_text):
        return False
    ok, saw_assign = _ldconfig_events_safe(script_text)
    return ok and saw_assign
def _is_allowed_runner_ldconfig_head(head: str, words: list[str]) -> bool:
    if not _RUNNER_CONFIG_LDCONFIG_OK.get() or head not in {"$LDCONFIG_COMMAND", "${LDCONFIG_COMMAND}"}:
        return False
    if re.search(r"\bLDCONFIG_COMMAND\b", _COMMAND.get() or ""):
        return False
    if any(_DELETE_STYLE_FLAG.fullmatch(word) for word in words[1:]):
        return False
    flags = [w for w in words[1:] if w.startswith("-") and w != "-"]
    if not flags or not all(_SAFE_LDCONFIG_FLAG_RE.fullmatch(f) for f in flags):
        return False
    chars = "".join(f[1:] for f in flags)
    if "p" not in chars and "V" not in chars and not ("N" in chars and "X" in chars):
        return False
    return not any(w == "--" or UNSURE.search(w) for w in words[1:])
def _positional_shell_targets(
    pos_script: Path,
    subcmd: str,
    cwd: Path,
    *,
    cwd_computed: bool,
    cli_args: list[str] | None = None,
    pos_text: str | None = None,
) -> list[tuple[str, bool, int]]:
    if pos_text is None:
        pos_text = _read_positional_shell_script(pos_script)
    if not pos_text:
        return []
    raw_text = pos_text
    if subcmd:
        scoped = _scope_shell_subcommand_body(pos_text, subcmd)
        if scoped is not None:
            if not scoped.strip():
                return []
            pos_text = scoped
    if cli_args is not None:
        pos_text = _strip_unreachable_flag_branches(pos_text, cli_args)
    is_clean = _is_clean_tracked_repo_script(pos_script, cwd)
    tok = _RUNNER_CONFIG_LDCONFIG_OK.set(_is_official_runner_config_sh(pos_script, raw_text))
    try:
        sub_found, _ = _command_targets(
            pos_text,
            cwd,
            cwd_computed=cwd_computed,
            clean_tracked=is_clean,
            script_path=pos_script,
        )
    finally:
        _RUNNER_CONFIG_LDCONFIG_OK.reset(tok)
    return sub_found
def _is_clean_tracked_repo_script(script_path: Path, cwd: Path) -> bool:
    try:
        if script_path.is_symlink() or not script_path.is_file():
            return False
        resolved = script_path.resolve()
    except OSError:
        return False
    probe = _git(script_path.parent, "rev-parse", "--show-toplevel")
    if probe.returncode != 0 or not probe.stdout.strip():
        return False
    try:
        top = Path(probe.stdout.strip()).resolve()
        rel = resolved.relative_to(top).as_posix()
    except (OSError, ValueError):
        return False
    tracked = _git(top, "ls-files", "--error-unmatch", "--", rel)
    if tracked.returncode != 0:
        return False
    status = _git(top, "status", "--porcelain", "--", rel)
    if status.returncode != 0 or status.stdout.strip():
        return False
    diff_head = _git(top, "diff", "--quiet", "HEAD", "--", rel)
    return diff_head.returncode == 0
def _is_safe_build_output_target(target: Path, cwd: Path) -> bool:
    try:
        rel = target.resolve().relative_to(cwd.resolve())
    except (OSError, ValueError):
        return False
    if not rel.parts or rel.parts[0] not in _SAFE_BUILD_DIRS:
        return False
    probe = _git(cwd, "rev-parse", "--show-toplevel")
    if probe.returncode != 0 or not probe.stdout.strip():
        return False
    try:
        top = Path(probe.stdout.strip()).resolve()
        git_rel = target.resolve().relative_to(top).as_posix()
    except (OSError, ValueError):
        return False
    tracked = _git(top, "ls-files", "--", git_rel)
    return tracked.returncode == 0 and not tracked.stdout.strip()
def _expand_script_vars(
    value: str,
    vars_map: dict[str, str],
    cwd: Path,
    script_path: Path | None,
) -> str | None:
    stripped = value.strip()
    if _PWD_CMD_RE.match(stripped):
        return str(cwd)
    if script_path is not None and re.match(
        r"""^\$\(\s*cd\s+["']?\$\(\s*dirname\s+["']?\$0["']?\s*\)(?P<rel>(?:/\.\.)*)["']?\s*&&\s*pwd(?:\s+-[PL])?\s*\)$""",
        stripped,
    ):
        m = re.match(
            r"""^\$\(\s*cd\s+["']?\$\(\s*dirname\s+["']?\$0["']?\s*\)(?P<rel>(?:/\.\.)*)["']?\s*&&\s*pwd(?:\s+-[PL])?\s*\)$""",
            stripped,
        )
        base = script_path.parent
        rel = (m.group("rel") or "") if m else ""
        for _ in range(rel.count("..")):
            base = base.parent
        return str(base.resolve())
    norm = re.sub(r"\$\(\s*pwd(?:\s+-[PL])?\s*\)|`pwd(?:\s+-[PL])?`", lambda _m: str(cwd), value)
    def _sub(match: re.Match[str]) -> str:
        name = match.group(1) or match.group(2)
        if name in vars_map:
            return vars_map[name]
        return match.group(0)
    expanded = _VAR_REF_RE.sub(_sub, norm)
    if UNSURE.search(expanded) or glob.has_magic(expanded):
        return None
    return expanded
def _is_mktemp_var_operand(operand: str, mktemp_vars: set[str]) -> bool:
    m = re.fullmatch(r"\$(?:\{([A-Za-z_][A-Za-z0-9_]*)\}|([A-Za-z_][A-Za-z0-9_]*))(?:/(.*))?", operand)
    if not m:
        return False
    name = m.group(1) or m.group(2)
    if name not in mktemp_vars:
        return False
    sub = m.group(3) or ""
    if ".." in sub.split("/") or UNSURE.search(sub):
        return False
    return True
def _apply_clean_script_assignments(
    words: list[str],
    vars_map: dict[str, str],
    mktemp_vars: set[str],
    cwd: Path,
    script_path: Path | None,
) -> bool:
    """If *words* is pure variable assignment(s), update *vars_map* / *mktemp_vars* and return True."""
    if not words:
        return False
    idx = 0
    if words[0] in {"export", "local", "readonly", "declare", "typeset"}:
        idx = 1
        while idx < len(words) and words[idx].startswith("-"):
            idx += 1
    if idx >= len(words) or not all(ENV_ASSIGNMENT.match(w) for w in words[idx:]):
        return False
    for item in words[idx:]:
        name, rhs = item.split("=", 1)
        if _MKTEMP_DIR_RE.match(rhs.strip()):
            mktemp_vars.add(name)
            vars_map.pop(name, None)
            continue
        expanded = _expand_script_vars(rhs, vars_map, cwd, script_path)
        if expanded is not None and expanded not in {"", "/"}:
            vars_map[name] = expanded
            mktemp_vars.discard(name)
        else:
            vars_map.pop(name, None)
            mktemp_vars.discard(name)
    return True
def _command_targets(
    command: str,
    cwd: Path,
    *,
    cwd_computed: bool = False,
    stdin_bodies: list[str] | None = None,
    stdin_computed: bool = False,
    clean_tracked: bool = False,
    script_path: Path | None = None,
    vars_map: dict[str, str] | None = None,
    mktemp_vars: set[str] | None = None,
) -> tuple[list[tuple[Path, bool]], Path]:
    """Every (path, follow_symlinks) a shell command would delete, against a tracked cwd.
    ``stdin_bodies`` is text already queued on this shell's stdin (a pipe into
    ``sh -c``). ``stdin_computed`` means that text is not a proven literal.
    """
    found: list[tuple[Path, bool]] = []
    inherited_bodies = list(stdin_bodies or [])
    local_vars = dict(vars_map or {})
    if clean_tracked and "PWD" not in local_vars:
        local_vars["PWD"] = str(cwd)
    local_mktemp = set(mktemp_vars or ())
    try:
        events = _parse_shell(command)
    except ValueError as error:
        if _is_gh_body_command(command):
            stripped_cmd, unquoted_subs = _strip_top_level_gh_heredocs(command)
            for sub_cmd in unquoted_subs:
                sub_found, _ = _command_targets(sub_cmd, cwd, cwd_computed=cwd_computed)
                found.extend(sub_found)
            if (
                DELETE_WORD.search(stripped_cmd)
                or RMTREE.search(stripped_cmd)
                or PATHLIB_DELETE.search(stripped_cmd)
                or PY_DELETE_HINT.search(stripped_cmd)
            ):
                raise Unsure(f"unparsable delete: {error}") from error
            return found, cwd
        if (
            DELETE_WORD.search(command)
            or RMTREE.search(command)
            or PATHLIB_DELETE.search(command)
            or PY_DELETE_HINT.search(command)
        ):
            raise Unsure(f"unparsable delete: {error}") from error
        return found, cwd
    subshell_stack: list[
        tuple[Path, bool, str | None, tuple[str, Path, bool] | None, list[_SimpleCommand]]
    ] = []
    last_sep: str | None = None
    pending_cd: tuple[str, Path, bool] | None = None
    pipeline: list[_SimpleCommand] = []
    for kind, payload in events:
        if kind == "subshell_enter":
            subshell_stack.append((cwd, cwd_computed, last_sep, pending_cd, pipeline))
            last_sep = None
            pending_cd = None
            pipeline = []
            continue
        if kind == "subshell_exit":
            if subshell_stack:
                cwd, cwd_computed, last_sep, pending_cd, pipeline = subshell_stack.pop()
            continue
        if kind == "sep":
            if pending_cd is not None:
                cwd, cwd_computed = _commit_cd(pending_cd, str(payload), cwd, cwd_computed)
                pending_cd = None
            if str(payload) not in {"|", "|&"}:
                pipeline = []
            last_sep = str(payload)
            continue
        if not isinstance(payload, _SimpleCommand):
            continue
        cmd = payload
        incoming = last_sep
        last_sep = None
        piped_bodies: list[str] = []
        piped_computed = False
        if incoming in {"|", "|&"} and pipeline:
            piped = _piped_stdin_bodies(pipeline, cmd, None if cwd_computed else cwd)
            if piped is not None:
                piped_bodies, piped_computed = piped
        if incoming not in {"|", "|&"}:
            pipeline = []
        incoming_pipe = incoming in {"|", "|&"} and bool(pipeline)
        pipeline.append(cmd)
        for sub_cmd in cmd.cmd_subs:
            sub_found, _ = _command_targets(sub_cmd, cwd, cwd_computed=cwd_computed)
            found.extend(sub_found)
        for hd in cmd.heredocs:
            if not hd.quoted:
                for _kind, sub_cmd in _scan_heredoc_cmd_subs_tagged(hd.body):
                    sub_found, _ = _command_targets(sub_cmd, cwd, cwd_computed=cwd_computed)
                    found.extend(sub_found)
        head, rest = _head(cmd.words)
        rest_masks = _suffix_masks(cmd.words, rest, cmd.word_masks)
        if not _is_allowed_runner_ldconfig_head(head, cmd.words):
            _refuse_computed_head(head, cmd.words, cwd=cwd, cwd_computed=cwd_computed)
        if clean_tracked and _apply_clean_script_assignments(cmd.words, local_vars, local_mktemp, cwd, script_path):
            continue
        if clean_tracked and head == "trap" and rest:
            trap_idx = 0
            while trap_idx < len(rest) and rest[trap_idx].startswith("-") and rest[trap_idx] != "--":
                trap_idx += 1
            if trap_idx < len(rest) and rest[trap_idx] == "--":
                trap_idx += 1
            if trap_idx < len(rest) and rest[trap_idx]:
                sub_found, _ = _command_targets(
                    rest[trap_idx],
                    cwd,
                    cwd_computed=cwd_computed,
                    clean_tracked=True,
                    script_path=script_path,
                    vars_map=local_vars,
                    mktemp_vars=local_mktemp,
                )
                found.extend(sub_found)
            continue
        if head == "eval":
            scripts: list[str] = []
            script = " ".join(rest)
            if script:
                scripts.append(script)
            scripts.extend(item.body for item in cmd.heredocs)
            scripts.extend(cmd.here_strings)
            for item in scripts:
                if not item:
                    continue
                sub_found, _ = _command_targets(item, cwd, cwd_computed=cwd_computed)
                found.extend(sub_found)
            continue
        if head in {"cd", "pushd"}:
            pending_cd = _plan_cd(rest, cwd, cwd_computed)
            continue
        if _is_python(head):
            py_sources: list[str] = []
            c_code = _python_code_from_args(rest)
            if c_code is not None:
                py_sources.append(c_code)
            py_sources.extend(hd.body for hd in cmd.heredocs)
            py_sources.extend(cmd.here_strings)
            if c_code is None:
                if piped_computed and not cmd.heredocs and not cmd.here_strings:
                    raise Unsure("computed piped script")
                py_sources.extend(piped_bodies)
                if not py_sources:
                    if stdin_computed:
                        raise Unsure("computed piped script")
                    py_sources.extend(inherited_bodies)
            for py_src in py_sources:
                py_entries = _python_entries(py_src)
                if py_entries and cwd_computed and _needs_computed_cwd([item for item, _follow in py_entries]):
                    raise Unsure("cd to a computed path before a delete")
                if py_entries:
                    found.extend(_expand_entries(py_entries, cwd))
            continue
        if head in _SCRIPT_DOT_COMMANDS:
            if any(_is_process_sub_word(word) for word in rest):
                raise Unsure("shell process substitution")
            operand = _dot_script_operand(rest)
            attached = bool(
                cmd.heredocs
                or cmd.here_strings
                or incoming_pipe
                or inherited_bodies
                or stdin_computed
            )
            if operand is not None and attached and ("$" in operand or "`" in operand):
                raise Unsure("computed source path")
            if operand is not None and cwd_computed and attached and _relative_shell_operand(operand):
                raise Unsure("computed cwd before a relative source")
            if operand is not None and _is_stdin_script_path(operand, None if cwd_computed else cwd):
                stdin_scripts = [hd.body for hd in cmd.heredocs]
                stdin_scripts.extend(cmd.here_strings)
                stdin_scripts.extend(piped_bodies)
                if not stdin_scripts:
                    if piped_computed or stdin_computed:
                        raise Unsure("computed piped script")
                    stdin_scripts.extend(inherited_bodies)
                for script in stdin_scripts:
                    if not script:
                        continue
                    sub_found, _ = _command_targets(script, cwd, cwd_computed=cwd_computed)
                    found.extend(sub_found)
            continue
        if head in SHELLS:
            c_script = _shell_c_script(rest)
            if c_script is not None:
                if cmd.heredocs or cmd.here_strings:
                    forward_bodies: list[str] = []
                    forward_computed = False
                elif piped_bodies or piped_computed:
                    forward_bodies = piped_bodies
                    forward_computed = piped_computed
                else:
                    forward_bodies = inherited_bodies
                    forward_computed = stdin_computed
                sub_found, _ = _command_targets(
                    c_script,
                    cwd,
                    cwd_computed=cwd_computed,
                    stdin_bodies=forward_bodies,
                    stdin_computed=forward_computed,
                )
                found.extend(sub_found)
                for extra in [item.body for item in cmd.heredocs] + list(cmd.here_strings):
                    if not extra:
                        continue
                    sub_found, _ = _command_targets(extra, cwd, cwd_computed=cwd_computed)
                    found.extend(sub_found)
                continue
            if any(_is_process_sub_word(word) for word in rest):
                raise Unsure("shell process substitution")
            if piped_computed:
                raise Unsure("computed piped script")
            shell_scripts = [item.body for item in cmd.heredocs]
            shell_scripts.extend(cmd.here_strings)
            shell_scripts.extend(piped_bodies)
            if not shell_scripts:
                if stdin_computed:
                    raise Unsure("computed piped script")
                shell_scripts.extend(inherited_bodies)
            for script in shell_scripts:
                if not script:
                    continue
                sub_found, _ = _command_targets(script, cwd, cwd_computed=cwd_computed)
                found.extend(sub_found)
            if not shell_scripts and not cwd_computed:
                pos_script, subcmd, cli_args, pos_text = _positional_shell_invocation(rest, cwd)
                if pos_script is not None:
                    found.extend(_positional_shell_targets(pos_script, subcmd, cwd, cwd_computed=cwd_computed, cli_args=cli_args, pos_text=pos_text))
            continue
        if head.endswith(".sh") and not cwd_computed and not cmd.heredocs and not cmd.here_strings:
            raw_head = next((w for w in cmd.words if os.path.basename(w) == head), head)
            pos_script, _, _, pos_text = _positional_shell_invocation([raw_head], cwd)
            if pos_script is not None:
                subcmd = next((arg for arg in rest if arg and not arg.startswith("-")), "")
                found.extend(_positional_shell_targets(pos_script, subcmd, cwd, cwd_computed=cwd_computed, cli_args=rest, pos_text=pos_text))
                continue
        if head == "git":
            seg_cwd, seg_computed = _git_effective_cwd(rest, cwd, cwd_computed)
            raw = _git_clean_targets(_drop_git_options(rest, rest_masks)) or []
            if raw:
                if seg_computed and _needs_computed_cwd([item for item, _mask in raw]):
                    raise Unsure("cd to a computed path before a delete")
                found.extend(_expand_entries([(item, False, mask) for item, mask in raw], seg_cwd))
            continue
        if clean_tracked and head in {"rm", "unlink", "shred"}:
            filtered_words: list[str] = []
            filtered_masks: list[str] = []
            saw_operand = False
            after_opts = False
            for w, m in zip(cmd.words, cmd.word_masks):
                if w == head and not filtered_words:
                    filtered_words.append(w)
                    filtered_masks.append(m)
                    continue
                if not after_opts:
                    if w == "--":
                        after_opts = True
                        filtered_words.append(w)
                        filtered_masks.append(m)
                        continue
                    if w.startswith("-") and len(w) > 1:
                        filtered_words.append(w)
                        filtered_masks.append(m)
                        continue
                    after_opts = True
                saw_operand = True
                if _is_mktemp_var_operand(w, local_mktemp):
                    continue
                expanded = _expand_script_vars(w, local_vars, cwd, script_path)
                if expanded is not None:
                    filtered_words.append(expanded)
                    filtered_masks.append("0" * len(expanded))
                else:
                    filtered_words.append(w)
                    filtered_masks.append(m)
            if saw_operand and not any(
                (w != head and not w.startswith("-")) for w in filtered_words
            ):
                continue
            seg_found = _segment_targets(
                filtered_words,
                cwd,
                cwd_computed=cwd_computed,
                quote_masks=filtered_masks,
            )
            found.extend(
                (p, follow)
                for p, follow in seg_found
                if not _is_safe_build_output_target(p, cwd)
            )
            continue
        found.extend(
            _segment_targets(cmd.words, cwd, cwd_computed=cwd_computed, quote_masks=cmd.word_masks)
        )
    return found, cwd
def _brace_expansion_is_active(raw: str, quote_mask: str | None) -> bool:
    """True when an unquoted ``{a,b}`` or ``{1..3}`` would expand in ``raw``.
    ``quote_mask`` aligns with ``raw``: ``1`` is single-quoted, double-quoted,
    ANSI-C quoted, or backslash-escaped. Without a mask, any pattern is active.
    """
    matches = list(_BRACE_EXPANSION.finditer(raw))
    if not matches:
        return False
    if quote_mask is None or len(quote_mask) != len(raw):
        return True
    for match in matches:
        body = raw[match.start() : match.end()]
        flags = quote_mask[match.start() : match.end()]
        if not body or flags[0] != "0" or flags[-1] != "0":
            continue
        if _unquoted_brace_separator(body, flags):
            return True
    return False
def _unquoted_brace_separator(body: str, flags: str) -> bool:
    index = 0
    limit = len(body)
    while index < limit:
        if body[index] == "," and flags[index] == "0":
            return True
        if (
            body.startswith("..", index)
            and index + 1 < limit
            and flags[index] == "0"
            and flags[index + 1] == "0"
        ):
            return True
        index += 1
    return False
def _expand(raw: str, cwd: Path, quote_mask: str | None = None) -> list[Path]:
    if UNSURE.search(raw):
        raise Unsure(f"computed delete target: {raw}")
    if _brace_expansion_is_active(raw, quote_mask):
        raise Unsure(f"brace-expanded delete target: {raw}")
    expanded = os.path.expanduser(raw)
    base = expanded if os.path.isabs(expanded) else str(cwd / expanded)
    if glob.has_magic(base):
        return [Path(item).resolve() for item in glob.glob(base, recursive=True)]
    return [Path(os.path.normpath(base))]
def command_targets(command: str, cwd: Path | None = None) -> list[Path]:
    """Paths a command would delete; tree ops resolve symlink operands to their realpath."""
    entries, _ = _command_targets(command, (cwd or Path.cwd()).resolve())
    resolved: list[Path] = []
    for path, follow in entries:
        resolved.append(_resolve_follow(path) if follow else path)
    return list(dict.fromkeys(resolved))
def _git_subprocess_env() -> dict[str, str]:
    """Return os.environ without repo-redirecting GIT_* keys."""
    out: dict[str, str] = {}
    for key, value in os.environ.items():
        if key in _GIT_ENV_BLOCKLIST:
            continue
        if key.startswith(_GIT_ENV_PREFIX_BLOCKLIST):
            continue
        out[key] = value
    return out
def _git(cwd: Path, *argv: str) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(  # nosec B603 B607 - fixed git argv.
            ["git", "-C", str(cwd), *argv],
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
            env=_git_subprocess_env(),
        )
    except OSError as exc:
        return subprocess.CompletedProcess(["git", "-C", str(cwd), *argv], 127, "", str(exc))
def _existing(path: Path) -> Path:
    while not path.exists() and path != path.parent:
        path = path.parent
    return path if path.is_dir() else path.parent
def _user_home() -> Path:
    from runtime.user_paths import home_dir
    return home_dir()
def _patterns(project: Path | None) -> list[str]:
    patterns = list(DEFAULT_ALLOW)
    for root in {project, _user_home()} - {None}:
        allow = Path(root) / STATE_DIR / ALLOW_FILE
        if allow.is_file():
            patterns += [line.strip() for line in allow.read_text(encoding="utf-8").splitlines() if line.strip() and not line.startswith("#")]
    return [os.path.expanduser(item) for item in patterns]
def _pattern_regex(pattern: str) -> re.Pattern:
    """`**/` spans any directories, `*` stays inside one segment; a trailing `/**` also matches the dir."""
    out, index = "", 0
    while index < len(pattern):
        if pattern.startswith("**/", index):
            out, index = out + "(?:.*/)?", index + 3
        elif pattern.startswith("/**", index) and index + 3 == len(pattern):
            out, index = out + "(?:/.*)?", index + 3
        elif pattern.startswith("**", index):
            out, index = out + ".*", index + 2
        elif pattern[index] == "*":
            out, index = out + "[^/]*", index + 1
        elif pattern[index] == "?":
            out, index = out + "[^/]", index + 1
        else:
            out, index = out + re.escape(pattern[index]), index + 1
    return re.compile(out + r"\Z")
def allow_listed(path: Path, project: Path | None = None) -> bool:
    text = str(path).replace("\\", "/")
    return any(_pattern_regex(pattern.replace("\\", "/")).match(text) for pattern in _patterns(project))
def _blob_bytes(top: Path, rev: str, relative: str) -> bytes | None:
    try:
        proc = subprocess.run(  # nosec B603 B607 - fixed git show of one rev
            ["git", "-C", str(top), "show", f"{rev}:{relative}"],
            capture_output=True,
            check=False,
            timeout=30,
            env=_git_subprocess_env(),
        )
    except OSError:
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout
def _bytes_match_rev(path: Path, top: Path, rev: str) -> bool:
    try:
        relative = path.resolve().relative_to(top.resolve()).as_posix()
        data = path.read_bytes()
    except (OSError, ValueError):
        return False
    blob = _blob_bytes(top, rev, relative)
    return blob is not None and blob == data
def _remote_default_rev(top: Path) -> str | None:
    """Remote default from ``refs/remotes/origin/HEAD``. No hard-coded branch name."""
    proc = _git(top, "symbolic-ref", "--quiet", "refs/remotes/origin/HEAD")
    if proc.returncode != 0:
        return None
    ref = proc.stdout.strip()
    return ref or None
def _recreatable_untracked(path: Path, top: Path, rev: str | None) -> bool:
    revs = ["HEAD"]
    if rev and rev not in revs:
        revs.append(rev)
    remote = _remote_default_rev(top)
    if remote and remote not in revs:
        revs.append(remote)
    return any(_bytes_match_rev(path, top, item) for item in revs)
def _primary_checkout_of(wt_path: Path) -> Path | None:
    proc = _git(wt_path, "rev-parse", "--path-format=absolute", "--git-dir", "--git-common-dir")
    if proc.returncode != 0:
        return None
    lines = proc.stdout.strip().splitlines()
    if len(lines) != 2:
        return None
    git_dir, common = (Path(line).resolve() for line in lines)
    if git_dir == common:
        return None
    return common.parent if common.name == ".git" else common
def _safe_rel_within(root: Path, rel: str) -> Path | None:
    norm = rel.replace("\\", "/").strip()
    while norm.startswith("./"):
        norm = norm[2:]
    if not norm or norm.startswith("/") or ".." in norm.split("/"):
        return None
    try:
        root_r = root.resolve()
    except OSError:
        return None
    cur = root_r
    for part in norm.split("/"):
        cur = cur / part
        if cur.is_symlink():
            return None
    try:
        cur_r = cur.resolve()
        cur_r.relative_to(root_r)
    except (OSError, ValueError):
        return None
    if not os.path.normcase(str(cur_r)).startswith(os.path.normcase(str(root_r))):
        return None
    return cur
def _load_adopted_sha_map(wt_path: Path) -> dict[str, str]:
    manifest = wt_path / STATE_DIR / "adopted-paths.json"
    if manifest.is_symlink() or not manifest.is_file():
        return {}
    try:
        doc = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    files = doc.get("files") if isinstance(doc, dict) else None
    if not isinstance(files, dict):
        return {}
    out: dict[str, str] = {}
    for k, v in files.items():
        if isinstance(k, str) and isinstance(v, str) and v:
            norm = k.replace("\\", "/")
            while norm.startswith("./"):
                norm = norm[2:]
            out[os.path.normcase(norm)] = v
    return out
def _file_sha256_bytes(path: Path) -> str | None:
    try:
        h = hashlib.sha256()
        with path.open("rb") as handle:
            while True:
                chunk = handle.read(65536)
                if not chunk:
                    break
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None
def _grok_unmodified_bytes(wt_path: Path, rel: str, primary: Path | None) -> bool:
    target = _safe_rel_within(wt_path, rel)
    if target is None or not target.is_file():
        return False
    try:
        actual = target.read_bytes()
    except OSError:
        return False
    if primary is not None:
        src = _safe_rel_within(primary, rel)
        if src is not None and src.is_file():
            try:
                if actual == src.read_bytes():
                    return True
            except OSError:
                pass
    try:
        from runtime import grok_model_load
        if rel == ".grok/rules/companions.md":
            return actual == grok_model_load.COMPANIONS.encode("utf-8")
        ce_root = grok_model_load._canonical_root(wt_path)
        if ce_root is None and primary is not None:
            ce_root = grok_model_load._canonical_root(primary)
        if ce_root is not None:
            if rel == ".grok/rules/identity.md" and (ce_root / "identity.md").is_file():
                return actual == grok_model_load._linked_bytes(ce_root / "identity.md", target)
            if rel == ".grok/rules/entrypoint.md" and (ce_root / "skills" / "chaos-engine" / "SKILL.md").is_file():
                return actual == grok_model_load._linked_bytes(ce_root / "skills" / "chaos-engine" / "SKILL.md", target)
    except Exception:
        pass
    return False
_EPHEMERAL_BUILD_EXACT = frozenset({
    "custom.properties",
    "dependency-reduced-pom.xml",
    ".DS_Store",
    "Thumbs.db",
})
_ALLOWLISTED_TRACKED_EPHEMERAL_EXACT = frozenset({"custom.properties"})
_EPHEMERAL_BUILD_DIRS = frozenset({
    "target",
    "build",
    "dist",
    "out",
    "allure-results",
    "allure-report",
    "test-output",
    "test-results",
    "playwright-report",
    "coverage",
    "reports",
    ".remotion",
    "remotion-out",
    "renders",
    ".next",
    ".turbo",
    ".vite",
    ".parcel-cache",
    ".gradle",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "__pycache__",
})
def _is_ephemeral_build_artifact_rel(rel_clean: str) -> bool:
    """True for harmless untracked Maven/build/test artifacts inside merged temporary worktrees (#489)."""
    norm = rel_clean.strip("/")
    if not norm:
        return False
    parts = norm.split("/")
    if parts[-1] in _EPHEMERAL_BUILD_EXACT:
        return True
    if any(part in _EPHEMERAL_BUILD_DIRS for part in parts):
        return True
    for idx in range(len(parts) - 1):
        if parts[idx] == "node_modules" and parts[idx + 1] == ".cache":
            return True
    return False
_TREE_WALK_MAX_SECONDS = 3.0
_TREE_WALK_MAX_ENTRIES = 20_000
_TREE_WALK_MAX_DEPTH = 32
def _bounded_tree_scan(
    root: Path,
    visit: Callable[[Path, bool, bool], bool],
    *,
    max_seconds: float | None = None,
    max_entries: int | None = None,
    max_depth: int | None = None,
    deadline: float | None = None,
    sort_entries: bool = False,
) -> str:
    """Iterative non-following scandir walk; returns '' on completion/early-stop, else truncation reason."""
    limit = deadline if deadline is not None else (time.monotonic() + (_TREE_WALK_MAX_SECONDS if max_seconds is None else max_seconds))
    entry_cap = _TREE_WALK_MAX_ENTRIES if max_entries is None else max_entries
    depth_cap = _TREE_WALK_MAX_DEPTH if max_depth is None else max_depth
    seen = 0
    stack: list[tuple[Path, int]] = [(root, 0)]
    while stack:
        if time.monotonic() >= limit:
            return "time budget exceeded"
        current, depth = stack.pop()
        if depth > depth_cap:
            return "depth limit exceeded"
        try:
            with os.scandir(current) as it:
                items = []
                for entry in it:
                    if time.monotonic() >= limit:
                        return "time budget exceeded"
                    if seen + len(items) >= entry_cap:
                        return "entry limit exceeded"
                    items.append(entry)
                if sort_entries:
                    items.sort(key=lambda e: e.name)
                child_dirs: list[Path] = []
                for entry in items:
                    if time.monotonic() >= limit:
                        return "time budget exceeded"
                    seen += 1
                    try:
                        is_link = entry.is_symlink()
                        is_dir = False if is_link else entry.is_dir(follow_symlinks=False)
                    except OSError:
                        return "stat error"
                    child = Path(entry.path)
                    if visit(child, is_link, is_dir):
                        return ""
                    if is_dir:
                        if depth + 1 > depth_cap:
                            return "depth limit exceeded"
                        child_dirs.append(child)
                for child_dir in (reversed(child_dirs) if sort_entries else child_dirs):
                    stack.append((child_dir, depth + 1))
        except OSError:
            return "scan error"
    return ""
def _is_ce_self_cleanup_entry(
    wt_path: Path,
    porcelain_line: str,
    *,
    adopted: dict[str, str],
    primary: Path | None,
    allow_gitignored: bool = False,
    allow_build_artifacts: bool = False,
    allow_tracked_ephemeral: bool = False,
) -> tuple[bool, str]:
    """Return (allowed, display_rel) for a git status porcelain line inside a linked worktree."""
    code = porcelain_line[:2] if len(porcelain_line) >= 2 else ""
    raw = porcelain_line[3:] if len(porcelain_line) > 3 else porcelain_line
    raw = raw.strip()
    if raw.startswith('"') and raw.endswith('"') and len(raw) >= 2:
        raw = raw[1:-1]
    if " -> " in raw:
        raw = raw.split(" -> ", 1)[-1]
    rel = raw.replace("\\", "/")
    while rel.startswith("./"):
        rel = rel[2:]
    is_dir_entry = rel.endswith("/")
    rel_clean = rel.rstrip("/")
    target = _safe_rel_within(wt_path, rel_clean)
    if code not in {"??", "!!"}:
        if (
            allow_tracked_ephemeral
            and code in {" M", "M ", "MM"}
            and target is not None
            and not is_dir_entry
            and not target.is_symlink()
            and rel_clean.strip("/").split("/")[-1] in _ALLOWLISTED_TRACKED_EPHEMERAL_EXACT
        ):
            return True, rel_clean
        return False, rel
    if code == "!!" and allow_gitignored:
        candidate = wt_path / rel_clean
        try:
            wt_resolved = wt_path.resolve()
            parent_resolved = candidate.parent.resolve()
            if parent_resolved == wt_resolved or wt_resolved in parent_resolved.parents:
                return True, rel_clean
        except OSError:
            pass
    if target is None:
        return False, rel_clean
    if rel_clean == STATE_DIR or rel_clean.startswith(f"{STATE_DIR}/"):
        if is_dir_entry and target.is_dir():
            bad_link: list[str] = []
            trunc = _bounded_tree_scan(
                target,
                lambda c, is_l, _is_d: (bad_link.append(c.relative_to(wt_path).as_posix()) or True) if is_l else False,
            )
            if bad_link:
                return False, bad_link[0]
            if trunc:
                print(f"delete-check: warning: bounded scan stopped for {rel_clean}: {trunc}", file=sys.stderr)
                return False, rel_clean
        return True, rel_clean
    if rel_clean == ".chaos-engine" or rel_clean.startswith(".chaos-engine/"):
        if is_dir_entry and target.is_dir():
            bad_link = []
            trunc = _bounded_tree_scan(
                target,
                lambda c, is_l, _is_d: (bad_link.append(c.relative_to(wt_path).as_posix()) or True) if is_l else False,
            )
            if bad_link:
                return False, bad_link[0]
            if trunc:
                print(f"delete-check: warning: bounded scan stopped for {rel_clean}: {trunc}", file=sys.stderr)
                return False, rel_clean
        return True, rel_clean
    if is_dir_entry and target.is_dir():
        bad_child: list[str] = []
        def _check_child(child: Path, is_link: bool, is_dir: bool) -> bool:
            child_rel = child.relative_to(wt_path).as_posix()
            if is_link:
                bad_child.append(child_rel)
                return True
            if is_dir:
                return False
            ok, bad = _is_ce_self_cleanup_entry(
                wt_path,
                f"{code} {child_rel}",
                adopted=adopted,
                primary=primary,
                allow_gitignored=allow_gitignored,
                allow_build_artifacts=allow_build_artifacts,
            )
            if not ok:
                bad_child.append(bad)
                return True
            return False
        trunc = _bounded_tree_scan(target, _check_child, sort_entries=True)
        if bad_child:
            return False, bad_child[0]
        if trunc:
            print(f"delete-check: warning: bounded scan stopped for {rel_clean}: {trunc}", file=sys.stderr)
            return False, rel_clean
        return True, rel_clean
    if code == "??" and allow_build_artifacts and _is_ephemeral_build_artifact_rel(rel_clean):
        return True, rel_clean
    norm_key = os.path.normcase(rel_clean)
    expected_sha = adopted.get(norm_key)
    if expected_sha is not None:
        if not target.is_file():
            return False, rel_clean
        actual_sha = _file_sha256_bytes(target)
        if actual_sha is not None and actual_sha == expected_sha:
            return True, rel_clean
        if primary is not None:
            src = _safe_rel_within(primary, rel_clean)
            if src is not None and src.is_file():
                src_sha = _file_sha256_bytes(src)
                if actual_sha is not None and src_sha == actual_sha:
                    return True, rel_clean
        return False, rel_clean
    if rel_clean in {".grok/rules/companions.md", ".grok/rules/identity.md", ".grok/rules/entrypoint.md"}:
        if _grok_unmodified_bytes(wt_path, rel_clean, primary):
            return True, rel_clean
        return False, rel_clean
    return False, rel_clean
def _remaining_non_ce_dirty(
    wt_path: Path,
    *,
    lines: list[str] | None = None,
    scope_path: Path | None = None,
    primary: Path | None = None,
    allow_gitignored: bool = False,
    allow_build_artifacts: bool = False,
    allow_tracked_ephemeral: bool = False,
) -> list[str]:
    if lines is None:
        args = ["status", "--porcelain", "--ignored", "--untracked-files=all"]
        if scope_path is not None:
            args.extend(["--", str(scope_path)])
        proc = _git(wt_path, *args)
        if proc.returncode != 0:
            return ["git status failed"]
        lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    if not lines:
        return []
    adopted = _load_adopted_sha_map(wt_path)
    primary_root = primary if primary is not None else _primary_checkout_of(wt_path)
    remaining: list[str] = []
    for line in lines:
        ok, display_rel = _is_ce_self_cleanup_entry(
            wt_path,
            line,
            adopted=adopted,
            primary=primary_root,
            allow_gitignored=allow_gitignored,
            allow_build_artifacts=allow_build_artifacts,
            allow_tracked_ephemeral=allow_tracked_ephemeral,
        )
        if not ok:
            remaining.append(display_rel)
    return remaining
def _linked_worktree_merged_or_pushed(wt_path: Path) -> bool:
    remote_ref = _remote_default_branch_ref(wt_path)
    if remote_ref and _git(wt_path, "merge-base", "--is-ancestor", "HEAD", remote_ref).returncode == 0:
        return True
    if _git(wt_path, "rev-parse", "--abbrev-ref", "@{u}").returncode == 0:
        ahead = _git(wt_path, "rev-list", "--count", "@{u}..HEAD").stdout.strip()
        if ahead in {"", "0"}:
            return True
    return False
def _is_linked_worktree_root(path: Path) -> bool:
    return path.is_dir() and not path.is_symlink() and (path / ".git").is_file() and _is_linked_worktree(path)
_RECREATABLE_IGNORED_NAMES = frozenset({
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "node_modules",
})
def _contains_nested_git(path: Path) -> bool:
    if path.is_symlink():
        return True
    if not path.is_dir():
        return False
    hit = [False]
    def _visit(child: Path, is_link: bool, _is_dir: bool) -> bool:
        if is_link or child.name == ".git":
            hit[0] = True
            return True
        return False
    trunc = _bounded_tree_scan(path, _visit)
    if hit[0]:
        return True
    if trunc:
        print(f"delete-check: warning: bounded scan stopped for {path}: {trunc}; refusing auto-allow", file=sys.stderr)
        return True
    return False
def _is_gitignored_recreatable_cache(path: Path, top: Path, dirty_lines: list[str]) -> bool:
    """True when every status line under *path* is gitignored (``!!``), has no tracked files, inside a cache root, with no nested ``.git``."""
    if not dirty_lines or not all(line.startswith("!! ") for line in dirty_lines):
        return False
    if path.is_symlink():
        return False
    try:
        rel = path.resolve().relative_to(top.resolve())
    except (OSError, ValueError):
        return False
    if not rel.parts or (rel.parts[-1] not in _RECREATABLE_IGNORED_NAMES and rel.parts[0] not in _RECREATABLE_IGNORED_NAMES):
        return False
    tracked = _git(top, "ls-files", "--", str(path))
    if tracked.returncode != 0 or tracked.stdout.strip():
        return False
    if _contains_nested_git(path):
        return False
    return True
def _git_reason(path: Path, top: Path, rev: str | None = None) -> str:
    linked_top = _is_linked_worktree(top)
    if path != top and _is_linked_worktree_root(path):
        if _worktree_locked(path):
            return f"worktree `{path}` is locked (another session)"
        remaining = _remaining_non_ce_dirty(path, primary=top)
        if remaining:
            return f"{len(remaining)} untracked/modified/ignored file(s), e.g. {remaining[0]}"
        if not _linked_worktree_merged_or_pushed(path):
            return f"worktree `{path}` HEAD is not merged or pushed"
        return ""
    status = _git(top, "status", "--porcelain", "--ignored", "--untracked-files=all", "--", str(path))
    if status.returncode != 0:
        return "git status failed"
    dirty = [line for line in status.stdout.splitlines() if line.strip()]
    if dirty:
        if _is_gitignored_recreatable_cache(path, top, dirty):
            return ""
        if linked_top:
            remaining = _remaining_non_ce_dirty(top, lines=dirty)
            if not remaining:
                dirty = []
            else:
                return f"{len(remaining)} untracked/modified/ignored file(s), e.g. {remaining[0]}"
        if dirty:
            if all(line.startswith("??") for line in dirty) and _recreatable_untracked(path, top, rev):
                return ""
            return f"{len(dirty)} untracked/modified/ignored file(s), e.g. {dirty[0][3:]}"
    if linked_top:
        if _worktree_locked(top):
            return f"worktree `{top}` is locked (another session)"
        if not _linked_worktree_merged_or_pushed(top):
            return "branch has no upstream (nothing pushed)"
        return ""
    if _git(top, "rev-parse", "--abbrev-ref", "@{u}").returncode != 0:
        return "branch has no upstream (nothing pushed)"
    ahead = _git(top, "rev-list", "--count", "@{u}..HEAD").stdout.strip()
    if ahead not in {"", "0"}:
        return f"branch is {ahead} commit(s) ahead of its upstream"
    if top == path or top.is_relative_to(path):
        refs = _git(top, "for-each-ref", "--format=%(refname:short) %(upstream:track) %(upstream)", "refs/heads")
        for line in refs.stdout.splitlines():
            parts = line.split()
            if len(parts) < 2 or "ahead" in line:
                return f"local branch {parts[0]} is unpushed"
        if _git(top, "stash", "list").stdout.strip():
            return "repo has stash entries"
    return ""
def session_manifest_path(explicit: Path | None = None) -> Path | None:
    """Return the per-session created-paths manifest path, or None if unset."""
    if explicit is not None:
        return Path(explicit)
    raw = os.environ.get(SESSION_CREATED_MANIFEST_ENV, "").strip()
    if not raw:
        return None
    return Path(os.path.expanduser(raw))
def _session_hmac_key_path(manifest: Path) -> Path:
    """Per-manifest HMAC key file outside any checkout (XDG config)."""
    digest = hashlib.sha256(str(manifest.resolve()).encode("utf-8")).hexdigest()[:24]
    from runtime.user_paths import config_dir, legacy_config_dir, prefer_existing
    root = prefer_existing(config_dir(), legacy_config_dir())
    return root / "session-manifest-hmac-keys" / f"{digest}.hmac-key"
def _read_session_hmac_key(manifest: Path) -> bytes | None:
    """Return the per-session HMAC key, or None when unset (forge-closed on load)."""
    raw = os.environ.get(SESSION_MANIFEST_HMAC_ENV, "").strip()
    if raw:
        return raw.encode("utf-8")
    store = _session_hmac_key_path(manifest)
    if store.is_file():
        return store.read_bytes()
    return None
def _load_or_create_session_hmac_key(manifest: Path) -> bytes:
    """Return the per-session HMAC key; create one outside the tree when missing."""
    existing = _read_session_hmac_key(manifest)
    if existing is not None:
        return existing
    store = _session_hmac_key_path(manifest)
    store.parent.mkdir(parents=True, exist_ok=True)
    hmac_key = secrets.token_bytes(32)
    store.write_bytes(hmac_key)
    store.chmod(0o600)
    return hmac_key
def _manifest_hmac_payload(
    roots: list[str],
    paths: list[str],
    *,
    started_at: str = "",
    preexist_paths: list[str] | None = None,
    preexist_inodes: list[str] | None = None,
    proofs: list[str] | None = None,
) -> bytes:
    body = (
        f"schema={SESSION_MANIFEST_SCHEMA}\n"
        f"started_at={started_at}\n"
        + "roots=" + "\0".join(sorted(roots))
        + "\npaths=" + "\0".join(sorted(paths))
        + "\npreexist_paths=" + "\0".join(sorted(preexist_paths or []))
        + "\npreexist_inodes=" + "\0".join(sorted(preexist_inodes or []))
        + "\nproofs=" + "\0".join(sorted(proofs or []))
    )
    return body.encode("utf-8")
def _sign_manifest(
    hmac_key: bytes,
    roots: list[str],
    paths: list[str],
    *,
    started_at: str = "",
    preexist_paths: list[str] | None = None,
    preexist_inodes: list[str] | None = None,
    proofs: list[str] | None = None,
) -> str:
    return hmac.new(
        hmac_key,
        _manifest_hmac_payload(
            roots,
            paths,
            started_at=started_at,
            preexist_paths=preexist_paths,
            preexist_inodes=preexist_inodes,
            proofs=proofs,
        ),
        hashlib.sha256,
    ).hexdigest()
def _verify_manifest_hmac(
    hmac_key: bytes,
    roots: list[str],
    paths: list[str],
    supplied: str,
    *,
    started_at: str = "",
    preexist_paths: list[str] | None = None,
    preexist_inodes: list[str] | None = None,
    proofs: list[str] | None = None,
) -> bool:
    if not supplied or not isinstance(supplied, str):
        return False
    expected = _sign_manifest(
        hmac_key,
        roots,
        paths,
        started_at=started_at,
        preexist_paths=preexist_paths,
        preexist_inodes=preexist_inodes,
        proofs=proofs,
    )
    return hmac.compare_digest(expected, supplied.strip().lower())
def _session_seal_path(manifest: Path) -> Path:
    """Sibling write-once seal next to the session manifest."""
    return Path(str(manifest) + SESSION_MANIFEST_SEAL_SUFFIX)
def _seal_inventory_digest(
    started_at: str,
    preexist_paths: list[str],
    preexist_inodes: list[str],
) -> str:
    body = (
        f"started_at={started_at}\n"
        + "preexist_paths="
        + "\0".join(sorted(preexist_paths))
        + "\npreexist_inodes="
        + "\0".join(sorted(preexist_inodes))
    )
    return hashlib.sha256(body.encode("utf-8")).hexdigest()
def _write_session_seal(
    manifest: Path,
    *,
    started_at: str,
    preexist_paths: list[str],
    preexist_inodes: list[str],
) -> None:
    """
    Create a write-once seal (O_CREAT|O_EXCL, mode 0444) pinning init inventory.
    """
    seal = _session_seal_path(manifest)
    st = manifest.stat()
    payload = {
        "schema": SESSION_SEAL_SCHEMA,
        "inventory_sha256": _seal_inventory_digest(
            started_at, preexist_paths, preexist_inodes
        ),
        "manifest_inode": int(st.st_ino),
        "floor_entry_count": len(preexist_paths),
    }
    raw = (json.dumps(payload, indent=2, sort_keys=True) + chr(10)).encode("utf-8")
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
    if hasattr(os, "O_CLOEXEC"):
        flags |= os.O_CLOEXEC
    fd = os.open(str(seal), flags, 0o444)
    try:
        os.write(fd, raw)
    finally:
        os.close(fd)
    os.chmod(str(seal), 0o444)
def _load_seal_dict(seal: Path) -> dict | None:
    try:
        raw = seal.read_text(encoding="utf-8")
        data = json.loads(raw)
    except (OSError, UnicodeError, json.JSONDecodeError, TypeError, ValueError):
        return None
    return data if isinstance(data, dict) else None
def _session_seal_ok(
    manifest: Path,
    *,
    started_at: str,
    preexist_paths: list[str],
    preexist_inodes: list[str],
) -> bool:
    """
    Fail closed when seal missing, changed, mismatched, or inventory laundered.
    """
    seal = _session_seal_path(manifest)
    if not seal.is_file():
        return False
    data = _load_seal_dict(seal)
    if data is None:
        return False
    if data.get("schema") != SESSION_SEAL_SCHEMA:
        return False
    expected = data.get("inventory_sha256")
    if not isinstance(expected, str) or not expected:
        return False
    digest = _seal_inventory_digest(started_at, preexist_paths, preexist_inodes)
    if not hmac.compare_digest(expected.strip().lower(), digest.lower()):
        return False
    try:
        mst = manifest.stat()
        sst = seal.stat()
    except OSError:
        return False
    inode = data.get("manifest_inode")
    if not isinstance(inode, int) or inode != int(mst.st_ino):
        return False
    floor_count = data.get("floor_entry_count")
    if not isinstance(floor_count, int) or floor_count < 0:
        return False
    if floor_count > 0 and len(preexist_paths) == 0:
        return False
    try:
        started_f = float(started_at)
    except (TypeError, ValueError):
        return False
    seal_floor = max(float(sst.st_mtime), float(sst.st_ctime)) - SESSION_SEAL_TIME_TOLERANCE_S
    if started_f < seal_floor:
        return False
    return True
def _inode_token(st: os.stat_result) -> str:
    return f"{st.st_dev}:{st.st_ino}"
def _birth_or_ctime_ns(st: os.stat_result) -> int:
    birth = getattr(st, "st_birthtime", None)
    if birth is not None:
        try:
            return int(float(birth) * 1_000_000_000)
        except (TypeError, ValueError, OSError):
            pass
    return int(getattr(st, "st_ctime_ns", int(st.st_ctime * 1_000_000_000)))
def _proof_token(real: Path, st: os.stat_result) -> str:
    return f"{real}|{_inode_token(st)}|{_birth_or_ctime_ns(st)}"
def _record_preexist_entry(
    entry: os.DirEntry,
    paths: set[str],
    inodes: set[str],
    stack: list[Path],
) -> None:
    """Add one scandir entry to the preexist inventory or descend into dirs."""
    if entry.is_symlink():
        return
    if entry.is_dir(follow_symlinks=False):
        stack.append(Path(entry.path))
        return
    if not entry.is_file(follow_symlinks=False):
        return
    st = entry.stat(follow_symlinks=False)
    paths.add(str(Path(os.path.realpath(entry.path))))
    inodes.add(_inode_token(st))
def _walk_preexist_root(
    real_root: Path,
    paths: set[str],
    inodes: set[str],
    cap: int,
    *,
    deadline: float | None = None,
    max_depth: int | None = None,
    max_entries: int | None = None,
) -> str:
    """DFS walk one containment root into path/inode sets (bounded by cap, depth, entries, and time)."""
    limit = deadline if deadline is not None else (time.monotonic() + _TREE_WALK_MAX_SECONDS)
    depth_cap = _TREE_WALK_MAX_DEPTH if max_depth is None else max_depth
    entry_cap = _TREE_WALK_MAX_ENTRIES if max_entries is None else max_entries
    seen = 0
    stack: list[tuple[Path, int]] = [(real_root, 0)]
    while stack and len(paths) < cap:
        if time.monotonic() >= limit:
            return "time budget exceeded"
        current, depth = stack.pop()
        if depth > depth_cap:
            return "depth limit exceeded"
        next_dirs: list[Path] = []
        try:
            with os.scandir(current) as entries:
                for entry in entries:
                    if len(paths) >= cap:
                        return "path cap exceeded"
                    if time.monotonic() >= limit:
                        return "time budget exceeded"
                    seen += 1
                    if seen > entry_cap:
                        return "entry limit exceeded"
                    try:
                        _record_preexist_entry(entry, paths, inodes, next_dirs)
                    except OSError:
                        continue
        except OSError:
            continue
        for child_dir in next_dirs:
            if depth + 1 > depth_cap:
                return "depth limit exceeded"
            stack.append((child_dir, depth + 1))
    return ""
def _snapshot_preexist(roots: list[Path]) -> tuple[list[str], list[str]]:
    """
    Inventory existing real paths + inodes under floors at session start.
    Fail-closed bound: capped walk with shared deadline, depth, and entry limits.
    """
    paths: set[str] = set()
    inodes: set[str] = set()
    cap = 50_000
    deadline = time.monotonic() + _TREE_WALK_MAX_SECONDS
    for root in roots:
        if len(paths) >= cap or time.monotonic() >= deadline:
            break
        try:
            real_root = Path(os.path.realpath(root))
        except OSError:
            continue
        if not real_root.is_dir():
            continue
        trunc = _walk_preexist_root(real_root, paths, inodes, cap, deadline=deadline)
        if trunc:
            print(f"delete-check: warning: preexist snapshot bounded for {real_root}: {trunc}", file=sys.stderr)
            break
    return sorted(paths), sorted(inodes)
def _load_manifest_dict(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None
def _realpath_root(path: Path) -> Path | None:
    try:
        return Path(os.path.realpath(path))
    except OSError:
        return None
def _is_acceptable_containment_root(root: Path) -> bool:
    """Return False for ``/``, near-root dirs, ``$HOME``, and never-touch paths."""
    resolved = _realpath_root(root)
    if resolved is None:
        return False
    if len(resolved.parts) < 3:
        return False
    try:
        home = _realpath_root(_user_home())
        if home is not None and resolved == home:
            return False
    except OSError:
        pass
    if never_touch(resolved):
        return False
    return True
def _discover_git_toplevel(hint: Path | None = None) -> Path | None:
    """
    Real ``git rev-parse --show-toplevel`` from hint and process cwd only.
    ``CHAOS_SESSION_WORKTREE`` is never probed here — it must not expand floors.
    Git env redirects are scrubbed inside ``_git``.
    """
    probes: list[Path] = []
    if hint is not None:
        probes.append(hint)
    probes.append(Path.cwd())
    seen: set[str] = set()
    for probe in probes:
        key = str(probe)
        if key in seen:
            continue
        seen.add(key)
        try:
            cwd = _existing(probe)
        except OSError:
            continue
        result = _git(cwd, "rev-parse", "--show-toplevel")
        if result.returncode != 0:
            continue
        top_raw = result.stdout.strip()
        if not top_raw:
            continue
        top = _realpath_root(Path(top_raw))
        if top is None or not _is_acceptable_containment_root(top):
            continue
        return top
    return None
def _scoped_session_floor(manifest: Path) -> Path | None:
    """
    Return the scoped temp dir for this manifest.
    Uses ``…/chaos-engine-sessions/<id>`` when present, else an acceptable
    manifest parent (never ``/`` or ``$HOME``).
    """
    parent = _realpath_root(manifest.parent)
    if parent is None:
        return None
    parts = parent.parts
    for index, part in enumerate(parts):
        if part != "chaos-engine-sessions" or index + 1 >= len(parts):
            continue
        candidate = Path(parts[0]).joinpath(*parts[1 : index + 2])
        resolved = _realpath_root(candidate)
        if resolved is not None and _is_acceptable_containment_root(resolved):
            return resolved
    if _is_acceptable_containment_root(parent):
        return parent
    return None
def _floor_containment_roots(manifest: Path) -> list[Path]:
    """
    Independently derived max roots.
    A floor must sit inside the scoped manifest floor, or be the process cwd's
    real git toplevel. ``CHAOS_SESSION_WORKTREE`` never adds a floor.
    """
    floors: list[Path] = []
    seen: set[str] = set()
    scoped = _scoped_session_floor(manifest)
    if scoped is not None:
        floors.append(scoped)
        seen.add(str(scoped))
    cwd_top = _discover_git_toplevel()
    if cwd_top is not None and str(cwd_top) not in seen:
        floors.append(cwd_top)
    return floors
def _root_under_floors(root: Path, floors: list[Path]) -> bool:
    if not floors:
        return False
    return any(_is_under_root(root, floor) for floor in floors)
def _signed_roots_within_floors(root_strs: list[str], floors: list[Path]) -> bool:
    """False when any signed JSON root escapes the live floor (policy forge)."""
    if not root_strs:
        return True
    if not floors:
        return False
    for item in root_strs:
        resolved = _realpath_root(Path(os.path.expanduser(item.strip())))
        if resolved is None:
            return False
        if not _is_acceptable_containment_root(resolved):
            return False
        if not _root_under_floors(resolved, floors):
            return False
    return True
def _resolve_containment_roots(
    *,
    manifest: Path,
    explicit_roots: list[Path] | None = None,
    data_roots: list | None = None,
) -> list[Path]:
    """
    Roots that may contain allowlisted session-created paths.
    Floor roots come only from the scoped manifest dir and a real git toplevel.
    Env / explicit / JSON candidates are untrusted: kept only when acceptable and
    under those floors. ``CHAOS_SESSION_WORKTREE`` is never a root and never a discover probe.
    """
    floors = _floor_containment_roots(manifest)
    candidates: list[Path] = []
    if explicit_roots:
        candidates.extend(Path(r) for r in explicit_roots)
    env_raw = os.environ.get(SESSION_CONTAINMENT_ROOTS_ENV, "").strip()
    if env_raw:
        for part in env_raw.split(os.pathsep):
            part = part.strip()
            if part:
                candidates.append(Path(os.path.expanduser(part)))
    if data_roots:
        for item in data_roots:
            if isinstance(item, str) and item.strip():
                candidates.append(Path(os.path.expanduser(item.strip())))
    out: list[Path] = list(floors)
    seen: set[str] = {str(item) for item in floors}
    for root in candidates:
        resolved = _realpath_root(root)
        if resolved is None:
            continue
        if not _is_acceptable_containment_root(resolved):
            continue
        if not _root_under_floors(resolved, floors):
            continue
        key = str(resolved)
        if key in seen:
            continue
        seen.add(key)
        out.append(resolved)
    return out
def _is_under_root(real: Path, root: Path) -> bool:
    try:
        real.relative_to(root)
        return True
    except ValueError:
        return False
def _path_escape_or_symlink_reason(path: Path, roots: list[Path]) -> str:
    """
    Non-empty when path is a symlink, escapes containment, or cannot be resolved."""
    try:
        expanded = Path(os.path.expanduser(str(path)))
    except OSError:
        return "unresolvable path"
    probe = expanded if expanded.is_absolute() else Path.cwd() / expanded
    try:
        if probe.is_symlink():
            return "symlink refused"
        for parent in [probe, *probe.parents]:
            if parent.is_symlink():
                return "symlink refused"
            if parent == parent.anchor or parent == Path(parent.anchor):
                break
    except OSError:
        return "unresolvable path"
    try:
        real = Path(os.path.realpath(probe))
    except OSError:
        return "unresolvable path"
    if not any(_is_under_root(real, root) for root in roots):
        return "outside session containment"
    return ""
def _str_list(raw) -> list[str] | None:
    if not isinstance(raw, list):
        return None
    return [item for item in raw if isinstance(item, str) and item.strip()]
def _verified_manifest_fields(path: Path) -> tuple[list[str], list[str], list[str], list[str], list[str]] | None:
    """
    Return (roots, paths, preexist_paths, preexist_inodes, proofs) when HMAC+schema ok.
    """
    data = _load_manifest_dict(path)
    if data is None:
        return None
    path_strs = _str_list(data.get("paths"))
    root_strs = _str_list(data.get("roots"))
    preexist_paths = _str_list(data.get("preexist_paths"))
    preexist_inodes = _str_list(data.get("preexist_inodes"))
    proofs = _str_list(data.get("proofs"))
    started_at = data.get("started_at")
    supplied = data.get("hmac")
    if None in (path_strs, root_strs, preexist_paths, preexist_inodes, proofs):
        return None
    if not isinstance(started_at, (int, float, str)):
        return None
    try:
        hmac_key = _read_session_hmac_key(path)
    except OSError:
        return None
    if hmac_key is None:
        return None
    if not _verify_manifest_hmac(
        hmac_key,
        root_strs,
        path_strs,
        supplied if isinstance(supplied, str) else "",
        started_at=str(started_at),
        preexist_paths=preexist_paths,
        preexist_inodes=preexist_inodes,
        proofs=proofs,
    ):
        return None
    if not _session_seal_ok(
        path,
        started_at=str(started_at),
        preexist_paths=preexist_paths,
        preexist_inodes=preexist_inodes,
    ):
        return None
    return root_strs, path_strs, preexist_paths, preexist_inodes, proofs
def _proof_map(proofs: list[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for item in proofs:
        if "|" not in item:
            continue
        out[item.split("|", 1)[0]] = item
    return out
def _proven_session_paths(
    path_strs: list[str],
    roots: list[Path],
    preexist_paths: set[str],
    preexist_inodes: set[str],
    proof_by_path: dict[str, str],
) -> set[str]:
    out: set[str] = set()
    for item in path_strs:
        candidate = Path(os.path.expanduser(item.strip()))
        if _path_escape_or_symlink_reason(candidate, roots):
            continue
        try:
            real = Path(os.path.realpath(candidate))
            st = real.stat()
        except OSError:
            continue
        real_s = str(real)
        if real_s in preexist_paths or _inode_token(st) in preexist_inodes:
            continue
        expected = proof_by_path.get(real_s)
        if expected is None or expected != _proof_token(real, st):
            continue
        out.add(real_s)
    return out
def load_session_created_paths(manifest: Path | None = None) -> set[str]:
    """
    Absolute realpath strings recorded as self-created by this session.
    Forge-closed: missing/invalid HMAC yields an empty set. Signed JSON ``roots``
    that escape the live floor fail the whole load. Paths that escape containment
    or are symlinks are dropped. Containment is never expanded from JSON alone.
    Pre-existing inventory and per-path proofs must verify or the entry is dropped.
    """
    path = session_manifest_path(manifest)
    if path is None or not path.is_file():
        return set()
    fields = _verified_manifest_fields(path)
    if fields is None:
        return set()
    root_strs, path_strs, preexist_paths, preexist_inodes, proofs = fields
    floors = _floor_containment_roots(path)
    if not _signed_roots_within_floors(root_strs, floors):
        return set()
    roots = _resolve_containment_roots(manifest=path, data_roots=None)
    return _proven_session_paths(
        path_strs,
        roots,
        set(preexist_paths),
        set(preexist_inodes),
        _proof_map(proofs),
    )
def init_session_created_manifest(
    *,
    manifest: Path | None = None,
    roots: list | None = None,
) -> Path:
    """
    Create an empty HMAC manifest with session-start inventory.
    Call before creating session files, then ``record_session_created_paths``.
    Idempotent when an existing manifest verifies.
    """
    path = session_manifest_path(manifest)
    if path is None:
        path = (
            Path(tempfile.gettempdir())
            / "chaos-engine-sessions"
            / str(os.getpid())
            / SESSION_CREATED_MANIFEST_NAME
        )
        os.environ[SESSION_CREATED_MANIFEST_ENV] = str(path)
    path = Path(path)
    if path.is_file():
        data = _load_manifest_dict(path)
        if data is not None:
            try:
                hmac_key = _read_session_hmac_key(path)
            except OSError:
                hmac_key = None
            roots_raw = data.get("roots") if isinstance(data.get("roots"), list) else []
            paths_raw = data.get("paths") if isinstance(data.get("paths"), list) else []
            pre_p = data.get("preexist_paths") if isinstance(data.get("preexist_paths"), list) else []
            pre_i = data.get("preexist_inodes") if isinstance(data.get("preexist_inodes"), list) else []
            proofs = data.get("proofs") if isinstance(data.get("proofs"), list) else []
            started_at = data.get("started_at")
            if (
                hmac_key is not None
                and isinstance(started_at, (int, float, str))
                and _verify_manifest_hmac(
                    hmac_key,
                    [x for x in roots_raw if isinstance(x, str)],
                    [x for x in paths_raw if isinstance(x, str)],
                    data.get("hmac") if isinstance(data.get("hmac"), str) else "",
                    started_at=str(started_at),
                    preexist_paths=[x for x in pre_p if isinstance(x, str)],
                    preexist_inodes=[x for x in pre_i if isinstance(x, str)],
                    proofs=[x for x in proofs if isinstance(x, str)],
                )
                and _session_seal_ok(
                    path,
                    started_at=str(started_at),
                    preexist_paths=[x for x in pre_p if isinstance(x, str)],
                    preexist_inodes=[x for x in pre_i if isinstance(x, str)],
                )
            ):
                return path
    explicit_roots = [Path(r) for r in (roots or [])]
    containment = _resolve_containment_roots(manifest=path, explicit_roots=explicit_roots or None)
    preexist_paths, preexist_inodes = _snapshot_preexist(containment)
    started_at = time.time()
    root_strs = sorted({str(r) for r in containment})
    path_strs: list[str] = []
    proof_strs: list[str] = []
    hmac_key = _load_or_create_session_hmac_key(path)
    payload = {
        "schema": SESSION_MANIFEST_SCHEMA,
        "started_at": started_at,
        "roots": root_strs,
        "paths": path_strs,
        "preexist_paths": preexist_paths,
        "preexist_inodes": preexist_inodes,
        "proofs": proof_strs,
        "hmac": _sign_manifest(
            hmac_key,
            root_strs,
            path_strs,
            started_at=str(started_at),
            preexist_paths=preexist_paths,
            preexist_inodes=preexist_inodes,
            proofs=proof_strs,
        ),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + chr(10), encoding="utf-8")
    path.chmod(0o600)
    _write_session_seal(
        path,
        started_at=str(started_at),
        preexist_paths=preexist_paths,
        preexist_inodes=preexist_inodes,
    )
    return path
def _refuse_or_proof_new_path(
    candidate: Path,
    *,
    containment: list[Path],
    preexist_path_set: set[str],
    preexist_inode_set: set[str],
    started_ns: int,
) -> tuple[str, str]:
    """
    Return (realpath, proof_token) or raise PermissionError.
    """
    reason = _path_escape_or_symlink_reason(candidate, containment)
    if reason:
        raise PermissionError(f"session-manifest refused `{candidate}`: {reason}")
    try:
        real = Path(os.path.realpath(candidate))
        st = real.stat()
    except OSError as exc:
        raise PermissionError(f"session-manifest refused `{candidate}`: unresolvable path") from exc
    hit = never_touch(real)
    if hit:
        raise PermissionError(f"session-manifest refused `{candidate}`: {hit}")
    real_s = str(real)
    if real_s in preexist_path_set or _inode_token(st) in preexist_inode_set:
        raise PermissionError(
            f"session-manifest refused `{candidate}`: pre-existing before session start"
        )
    if _birth_or_ctime_ns(st) < started_ns - 1_000_000_000:
        raise PermissionError(
            f"session-manifest refused `{candidate}`: pre-existing before session start"
        )
    return real_s, _proof_token(real, st)
