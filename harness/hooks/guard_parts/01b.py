from __future__ import annotations
def wrapped_exec_commands(source: str) -> tuple[str, ...]:
    commands: list[str] = []
    for match in re.finditer(
        r'''\btools\.exec_command\s*\(\s*\{.*?\b(?:cmd|command)\s*:\s*(?P<literal>"(?:\\.|[^"\\])*")''',
        source,
        re.DOTALL,
    ):
        try:
            command = json.loads(match.group("literal"))
        except (json.JSONDecodeError, ValueError):
            continue
        if isinstance(command, str) and command:
            commands.append(command)
    return tuple(commands)
def wrapped_exec_call_count(source: str) -> int:
    return len(re.findall(r"\btools\s*\.\s*exec_command\s*\(", source))
_UNINSPECTED_PROCESS = "\x00uninspected-process"
_INDIRECTION_LIMIT = 4
_SCRIPT_CAP = 256 * 1024
_PY_LANGS = frozenset({"python", "python3", "py"})
_JS_LANGS = frozenset({"node", "deno", "nodejs"})
_SHELL_LANGS = frozenset({"bash", "sh", "zsh", "dash", "ksh", "ash", "mksh", "pwsh", "powershell"})
_PY_ARGV = frozenset({"run", "call", "check_call", "check_output", "Popen"})
_PY_STRING = frozenset({"system", "popen", "getoutput", "getstatusoutput"})
_PY_VECTOR = frozenset({"execv", "execve", "execvp", "execvpe"})
_PY_LISTARGS = frozenset({"execl", "execle", "execlp", "execlpe"})
_HEREDOC_START = _LazyPattern(
    r"(?P<lang>python3|python|py|node|deno|bash|sh|zsh|dash|pwsh|powershell)\b"
    r".*?<<-?\s*(?P<quote>['\"]?)(?P<delim>[A-Za-z_][A-Za-z0-9_]*)(?P=quote)\s*$"
)
_JS_CALL = _LazyPattern(
    r"\b(?:execFileSync|execSync|spawnSync|execFile|execaCommandSync|execaCommand|execaSync|execa|spawn|fork|exec)\s*\("
)
_DIRECT_TOOLS_CALL = _LazyPattern(r"\s*\.\s*[A-Za-z_$][\w$]*\s*\(")
def _mask_js_literals(source: str) -> str:
    """Blank strings and comments so an identifier scan sees code only."""
    out: list[str] = []
    index = 0
    length = len(source)
    while index < length:
        char = source[index]
        nxt = source[index + 1] if index + 1 < length else ""
        if char == "/" and nxt == "/":
            while index < length and source[index] != "\n":
                out.append(" ")
                index += 1
            continue
        if char == "/" and nxt == "*":
            while index + 1 < length and not (source[index] == "*" and source[index + 1] == "/"):
                out.append("\n" if source[index] == "\n" else " ")
                index += 1
            out.extend("  ")
            index = min(length, index + 2)
            continue
        if char in {"'", '"', "`"}:
            quote = char
            out.append(" ")
            index += 1
            while index < length:
                if source[index] == "\\":
                    out.append(" ")
                    index += 1
                    if index < length:
                        out.append(" ")
                        index += 1
                    continue
                if source[index] == quote:
                    out.append(" ")
                    index += 1
                    break
                out.append("\n" if source[index] == "\n" else " ")
                index += 1
            continue
        out.append(char)
        index += 1
    return "".join(out)
def _indirect_tools_use(source: str) -> bool:
    """True when ``tools`` or ``ALL_TOOLS`` is not a direct ``tools.name(`` call."""
    if not source:
        return False
    masked = _mask_js_literals(source)
    if re.search(r"\bALL_TOOLS\b", masked):
        return True
    for match in re.finditer(r"\btools\b", masked):
        if _DIRECT_TOOLS_CALL.match(masked[match.end() :]) is None:
            return True
    return False
def _literals_guarded(strings: list[str]) -> bool:
    return bool(_destructive_literals(strings))
def _filter_flag_value_pairs(strings: list[str]) -> list[str]:
    """Drop flag values like ('--mode', 'merge') so they don't synthesize 'git merge'."""
    filtered: list[str] = []
    skip_next = False
    for item in strings:
        if skip_next:
            skip_next = False
            continue
        if item.strip() in {"--mode", "--strategy", "-m"}:
            skip_next = True
            filtered.append(item)
            continue
        filtered.append(item)
    return filtered
def _destructive_literals(strings: list[str], *, head_hint: str = "") -> tuple[str, ...]:
    """Destructive text a dynamic process call could not be separated from."""
    found: list[str] = []
    cleaned = _filter_flag_value_pairs(strings)
    folded = {item.casefold() for item in cleaned}
    for item in cleaned:
        text = item.strip()
        low = text.casefold()
        if (
            re.search(r"\bgit\s+(?:push|reset|merge)\b", low)
            or re.search(r"\bgh\s+pr\s+merge\b", low)
            or re.search(r"\brm\s+(?:-r|-rf|-fr|--recursive)\b", low)
        ):
            found.append(text[:160])
    if found:
        return tuple(dict.fromkeys(found))
    allow_git_bow = not head_hint or head_hint in {"git"}
    allow_gh_bow = not head_hint or head_hint in {"gh"}
    allow_rm_bow = not head_hint or head_hint in {"rm"}
    if allow_git_bow and "git" in folded and folded & {"push", "reset", "merge"}:
        found.append("git " + " ".join(sorted(folded & {"push", "reset", "merge"})))
    if allow_gh_bow and "gh" in folded and "merge" in folded:
        found.append("gh merge")
    if allow_rm_bow and "rm" in folded and folded & {"-r", "-rf", "-fr", "--recursive"}:
        found.append("rm " + " ".join(sorted(folded & {"-r", "-rf", "-fr", "--recursive"})))
    return tuple(dict.fromkeys(found))
def _literal_str(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None
def _literal_argv(node: ast.AST) -> list[str] | None:
    if not isinstance(node, (ast.List, ast.Tuple)):
        return None
    items: list[str] = []
    for elt in node.elts:
        text = _literal_str(elt)
        if text is None:
            return None
        items.append(text)
    return items
def _py_call_kind(func: ast.AST) -> str | None:
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
        owner, name = func.value.id, func.attr
        if owner == "subprocess" and name in _PY_ARGV:
            return "argv"
        if owner == "subprocess" and name in {"getoutput", "getstatusoutput"}:
            return "string"
        if owner == "os" and name in _PY_STRING:
            return "string"
        if owner == "os" and name in _PY_VECTOR:
            return "vector"
        if owner == "os" and name in _PY_LISTARGS:
            return "listargs"
        return None
    if isinstance(func, ast.Name) and func.id in _PY_ARGV:
        return "argv"
    return None
def _py_literal_command(node: ast.Call, kind: str) -> str | None:
    if not node.args:
        return None
    first = node.args[0]
    if kind == "string":
        return _literal_str(first)
    if kind == "argv":
        argv = _literal_argv(first)
        if argv is not None:
            return shlex.join(argv) if argv else ""
        return _literal_str(first)
    if kind == "vector" and len(node.args) >= 2:
        argv = _literal_argv(node.args[1])
        return shlex.join(argv) if argv else None
    if kind == "listargs":
        parts: list[str] = []
        for arg in node.args:
            text = _literal_str(arg)
            if text is None:
                return None
            parts.append(text)
        return shlex.join(parts) if parts else None
    return None
def _py_collect_bindings(tree: ast.AST) -> dict[str, list[ast.AST]]:
    bindings: dict[str, list[ast.AST]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    bindings.setdefault(target.id, []).append(node.value)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value is not None:
            bindings.setdefault(node.target.id, []).append(node.value)
    return bindings
def _py_call_literals_and_head(node: ast.Call, bindings: dict[str, list[ast.AST]]) -> tuple[list[str], str]:
    roots: list[ast.AST] = [*node.args, *(kw.value for kw in node.keywords)]
    visited: set[int] = set()
    queue: list[ast.AST] = list(roots)
    strings: list[str] = []
    while queue:
        cur = queue.pop(0)
        if id(cur) in visited:
            continue
        visited.add(id(cur))
        if isinstance(cur, ast.Constant) and isinstance(cur.value, str):
            strings.append(cur.value)
        elif isinstance(cur, ast.Name) and cur.id in bindings:
            queue.extend(bindings[cur.id])
        else:
            queue.extend(ast.iter_child_nodes(cur))
    head_hints: set[str] = set()
    if node.args:
        arg0 = node.args[0]
        candidates = bindings.get(arg0.id, []) if isinstance(arg0, ast.Name) else [arg0]
        for cand in candidates:
            if isinstance(cand, (ast.List, ast.Tuple)) and cand.elts:
                first_elt = cand.elts[0]
                lit = _literal_str(first_elt)
                if lit is not None:
                    head_hints.add(Path(lit).name.casefold())
                elif isinstance(first_elt, ast.Attribute) and isinstance(first_elt.value, ast.Name) and first_elt.value.id == "sys" and first_elt.attr == "executable":
                    head_hints.add("python")
    head_hint = next(iter(head_hints)) if len(head_hints) == 1 else ""
    return strings, head_hint
def _python_process_commands(source: str) -> tuple[tuple[str, ...], str]:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return (), ""
    commands: list[str] = []
    hidden = ""
    literals = [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    ]
    bindings = _py_collect_bindings(tree)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        kind = _py_call_kind(node.func)
        if kind is None:
            continue
        command = _py_literal_command(node, kind)
        if command is None:
            call_literals, head_hint = _py_call_literals_and_head(node, bindings)
            matched = _destructive_literals(call_literals, head_hint=head_hint)
            if not matched and head_hint not in {"git", "gh", "rm"}:
                matched = _destructive_literals(literals, head_hint=head_hint)
            hidden = hidden or "; ".join(matched)
        elif command:
            call_cwd = next((_literal_str(kw.value) for kw in node.keywords if kw.arg == "cwd"), None)
            commands.append(f"cd {call_cwd} && {command}" if call_cwd else command)
    dest = next((_literal_str(n.args[0]) for n in ast.walk(tree) if isinstance(n, ast.Call) and n.args and getattr(n.func, "attr", getattr(n.func, "id", "")) == "chdir" and _literal_str(n.args[0])), "")
    if dest:
        commands = [f"cd {dest} && {c}" for c in commands]
    return tuple(commands), hidden
def _skip_js_ws(source: str, index: int) -> int:
    while index < len(source) and source[index] in " \t\r\n":
        index += 1
    return index
def _read_js_string(source: str, index: int) -> tuple[str | None, int]:
    quote = source[index]
    index += 1
    chars: list[str] = []
    while index < len(source):
        char = source[index]
        if char == "\\":
            if index + 1 >= len(source):
                return None, index + 1
            chars.append(source[index + 1])
            index += 2
            continue
        if char == quote:
            text = "".join(chars)
            if quote == "`" and "${" in text:
                return None, index + 1
            return text, index + 1
        chars.append(char)
        index += 1
    return None, index
def _read_js_array(source: str, index: int) -> tuple[list[str] | None, int]:
    index += 1
    items: list[str] = []
    while index < len(source):
        index = _skip_js_ws(source, index)
        if index < len(source) and source[index] == "]":
            return items, index + 1
        if index >= len(source) or source[index] not in "'\"`":
            return None, index
        text, index = _read_js_string(source, index)
        if text is None:
            return None, index
        items.append(text)
        index = _skip_js_ws(source, index)
        if index < len(source) and source[index] == ",":
            index += 1
    return None, index
def _read_js_value(source: str, index: int) -> tuple[object, int]:
    index = _skip_js_ws(source, index)
    if index >= len(source):
        return None, index
    char = source[index]
    if char in "'\"`":
        text, index = _read_js_string(source, index)
        return text, index
    if char == "[":
        return _read_js_array(source, index)
    return None, index
def _js_string_literals(source: str) -> list[str]:
    found: list[str] = []
    index = 0
    while index < len(source):
        if source[index] in "'\"`":
            text, index = _read_js_string(source, index)
            if text:
                found.append(text)
            continue
        index += 1
    return found
def _js_command_from(name: str, first: object, second: object, *, has_second_arg: bool = False) -> str | None:
    shell_names = {"execSync", "exec", "execaCommand", "execaCommandSync"}
    if name in shell_names and isinstance(first, str):
        return first
    if isinstance(first, list):
        return shlex.join(first) if first else ""
    if isinstance(first, str) and isinstance(second, list):
        return shlex.join([first, *second])
    if isinstance(first, str) and name in {"spawn", "spawnSync", "execFile", "execFileSync", "fork", "execa", "execaSync"}:
        if has_second_arg and second is None:
            return None
        return first
    return None
def _js_call_slice(source: str, open_paren_end: int) -> str:
    depth = 1
    index = open_paren_end
    quote = ""
    while index < len(source) and depth > 0:
        ch = source[index]
        if quote:
            if ch == "\\" and index + 1 < len(source):
                index += 2
                continue
            if ch == quote:
                quote = ""
            index += 1
            continue
        if ch in "'\"`":
            quote = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return source[open_paren_end:index]
        index += 1
    return source[open_paren_end:]
def _script_process_commands(source: str) -> tuple[tuple[str, ...], str]:
    commands = [m.group(1) for m in re.finditer(r"""(?:system|exec)\s*\(?\s*['"]([^'"]+)['"]""", source)]
    dest = ""
    chdir = re.search(r"""(?:Dir\.)?chdir\s*\(?\s*['"]([^'"]+)['"]""", source)
    if chdir:
        dest = chdir.group(1)
    if dest:
        commands = [f"cd {dest} && {c}" for c in commands]
    return tuple(commands), ""
def _js_process_commands(source: str) -> tuple[tuple[str, ...], str]:
    commands: list[str] = []
    hidden = ""
    literals = _js_string_literals(source)
    for match in _JS_CALL.finditer(source):
        name = match.group(0).split("(", 1)[0]
        first, index = _read_js_value(source, match.end())
        second = None
        comma = _skip_js_ws(source, index)
        has_second_arg = comma < len(source) and source[comma] == ","
        if has_second_arg:
            second, _index = _read_js_value(source, comma + 1)
        command = _js_command_from(name, first, second, has_second_arg=has_second_arg)
        if command is None:
            call_slice = _js_call_slice(source, match.end())
            call_literals = _js_string_literals(call_slice)
            head_hint = Path(first).name.casefold() if isinstance(first, str) and first else ""
            matched = _destructive_literals(call_literals, head_hint=head_hint)
            if not matched and (first is None or not call_literals or (isinstance(first, str) and second is None and head_hint in {"git", "gh", "rm"})):
                matched = _destructive_literals(literals, head_hint=head_hint)
            hidden = hidden or "; ".join(matched)
        elif command:
            commands.append(command)
    dest = ""
    chdir = re.search(r"""process\.chdir\(\s*['"]([^'"]+)['"]""", source)
    if chdir:
        dest = chdir.group(1)
    cwd_opt = re.search(r"""\bcwd\s*:\s*['"]([^'"]+)['"]""", source)
    if cwd_opt:
        dest = cwd_opt.group(1)
    if dest:
        commands = [f"cd {dest} && {c}" for c in commands]
    return tuple(commands), hidden
def _python_test_module(arguments: list[str]) -> bool:
    """pytest, unittest, and nose files are fixtures, not commands to mine.
    ``-m`` counts only before the script path. ``python3 evil.py -mpytest`` runs the file.
    """
    module = None
    index = 0
    value_flags = {"-W", "-X", "-Q"}
    while index < len(arguments):
        arg = arguments[index]
        if arg == "--":
            break
        if arg == "-m":
            module = arguments[index + 1] if index + 1 < len(arguments) else None
            break
        if arg.startswith("-m") and len(arg) > 2 and not arg.startswith("--"):
            module = arg[2:]
            break
        if arg.startswith("-"):
            bare = arg.split("=", 1)[0]
            if bare in value_flags and "=" not in arg:
                index += 2
                continue
            index += 1
            continue
        return False
    if not module:
        return False
    return module.split(".", 1)[0] in {"pytest", "unittest", "nose", "nose2"}
def _flag_value(arguments: list[str], flags: tuple[str, ...]) -> str | None:
    short_c = "-c" in flags
    index = 0
    while index < len(arguments):
        arg = arguments[index]
        if arg in flags:
            return arguments[index + 1] if index + 1 < len(arguments) else None
        for flag in flags:
            if flag.startswith("--") and arg.startswith(flag + "="):
                return arg.split("=", 1)[1]
        if (
            short_c
            and arg.startswith("-")
            and not arg.startswith("--")
            and arg not in {"-", "-c"}
            and "c" in arg[1:]
        ):
            return arguments[index + 1] if index + 1 < len(arguments) else None
        index += 1
    return None
def _positional_script(arguments: list[str], value_flags: tuple[str, ...]) -> str | None:
    index = 0
    while index < len(arguments):
        arg = arguments[index]
        if arg == "--":
            nxt = arguments[index + 1] if index + 1 < len(arguments) else ""
            return nxt or None
        if arg == "-":
            return None
        if arg.startswith("-"):
            bare = arg.split("=", 1)[0]
            if bare in value_flags and "=" not in arg:
                index += 2
                continue
            index += 1
            continue
        return arg
    return None
def _path_within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
    except ValueError:
        return False
    return True
def _script_path(script: str, cwd: Path) -> Path | None:
    text = script.replace("\\", "/")
    path = Path(text)
    if not path.is_absolute():
        path = cwd / path
    try:
        return path.resolve()
    except OSError:
        return None
def _install_roots(cwd: Path) -> tuple[Path, ...]:
    """cwd up through the retrieve project root, and no further."""
    try:
        current = cwd.resolve()
    except OSError:
        return (cwd,)
    stop = current
    if justification is not None:
        try:
            stop = justification.project_root(cwd).resolve()
        except OSError:
            stop = current
    found: list[Path] = []
    seen: set[Path] = set()
    while current not in seen:
        seen.add(current)
        found.append(current)
        if current == stop or current.parent == current:
            break
        if stop != current and stop not in current.parents:
            break
        current = current.parent
    return tuple(found)
def _is_harness_source_tool(resolved: Path) -> bool:
    """True for this repository's root ``tool.py``, not a nested copy."""
    if resolved.name != "tool.py":
        return False
    parent = resolved.parent
    return (parent / "hooks" / "guard.py").is_file() and (parent / "runtime" / "hosts.py").is_file()
def _user_paths_module_g01():
    import importlib.util
    for parent_idx in (1, 2):
        parents = Path(__file__).resolve().parents
        if parent_idx < len(parents):
            cand = parents[parent_idx] / "runtime" / "user_paths.py"
            if cand.is_file():
                mod = _ce_load_module("_ce_user_paths_g01", cand)
                return mod
    return None
def _is_project_tool_py(script: str, cwd: Path) -> bool:
    """True for this checkout's tool.py, including a child overlay under a parent git root."""
    resolved = _script_path(script, cwd)
    if resolved is None:
        return False
    if _is_harness_source_tool(resolved):
        return True
    for root in _install_roots(cwd):
        try:
            if resolved == (root / ".chaos-engine" / "tool.py").resolve():
                return True
        except OSError:
            continue
    up = _user_paths_module_g01()
    if up is not None:
        try:
            if resolved == (up.data_dir() / "current" / "tool.py").resolve():
                return True
            active_payload = up.active_user_payload_dir()
            if active_payload is not None and resolved == (active_payload / "tool.py").resolve():
                return True
        except OSError:
            pass
    return False
_INSTALL_SH_DELETE_LINES = frozenset({
    'rm -rf "$work"',
    'rm -rf "${work:-}" "${ce_project_snap:-}"',
    'rm -rf "${work:-}" "${ce_project_snap:-}" "${ce_tmp_root:-${TMPDIR:-/tmp}}/ce-py-nonce.$$"',
    'rm -rf "${work:-}" "${ce_tmp_root:-${TMPDIR:-/tmp}}/ce-py-nonce.$$"',
    'rm -f "$_ce_nonce_file"',
    'rm -f "$_probe"',
    'rm -f "$_probe" 2>/dev/null || true',
    "path.unlink()",
})
def _is_verified_project_install_sh(script: str, cwd: Path) -> bool:
    """True for this tree's install.sh whose deletes are the temp dirs and the restore.
    The shell removes only the bootstrap work dir and the pre-install snapshot.
    ``path.unlink()`` is the restore helper dropping a file the snapshot does not
    contain. Any other delete line is not that script.
    A non-comment pipe into a shell (optional path prefix or ``.exe``), ``git clean``
    with global options before ``clean``, or ``find`` ``-delete``/``-exec``/``-execdir``
    is not that script.
    """
    raw = Path(script)
    if not raw.is_absolute():
        raw = cwd / raw
    try:
        if raw.is_symlink():
            return False
    except OSError:
        return False
    resolved = _script_path(script, cwd)
    if resolved is None:
        return False
    located = False
    for root in _install_roots(cwd):
        try:
            overlay = (root / ".chaos-engine" / "install.sh").resolve()
            source = (root / "install.sh").resolve()
        except OSError:
            continue
        if resolved == overlay and (root / ".chaos-engine" / "bootstrap.py").is_file():
            located = True
            break
        if (
            resolved == source
            and (root / "bootstrap.py").is_file()
            and (root / "hooks" / "guard.py").is_file()
        ):
            located = True
            break
    if not located:
        return False
    text = _read_script(script, cwd)
    if (
        not text
        or 'work="$(mktemp -d "${TMPDIR:-/tmp}/chaos-engine-bootstrap-XXXXXX")"' not in text
    ):
        return False
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if re.search(r"\b(?:rm|unlink|shred|rmtree)\b", stripped) and stripped not in _INSTALL_SH_DELETE_LINES:
            return False
        if re.search(
            r"\|\s*(?:\S*[/\\])?(?:powershell|pwsh|bash|zsh|dash|sh)(?:\.exe)?\b"
            r"|\bgit\b(?:\s+\S+)*\s+clean\b"
            r"|\bfind\b.*(?:-delete|-execdir|-exec)\b",
            stripped,
        ):
            return False
    return True
def _read_script(script: str, cwd: Path) -> str | None:
    if not script or script == "-" or script.startswith("-"):
        return None
    path = Path(script)
    if not path.is_absolute():
        path = cwd / path
    try:
        resolved = path.resolve()
        import tempfile
        roots = [cwd.resolve(), Path(tempfile.gettempdir()).resolve()]
    except OSError:
        return None
    for key in ("TMPDIR", "TEMP", "TMP"):
        value = os.environ.get(key, "").strip()
        if not value:
            continue
        try:
            roots.append(Path(value).resolve())
        except OSError:
            continue
    if not resolved.is_file() or not any(_path_within(resolved, root) for root in roots):
        return None
    try:
        if resolved.stat().st_size > _SCRIPT_CAP:
            return None
        return resolved.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
def _heredoc_segments(command: str) -> list[tuple[str, str]]:
    lines = command.splitlines()
    found: list[tuple[str, str]] = []
    index = 0
    while index < len(lines):
        match = _HEREDOC_START.search(lines[index])
        if match is None:
            index += 1
            continue
        delim = match.group("delim")
        body: list[str] = []
        index += 1
        while index < len(lines) and lines[index].strip() != delim:
            body.append(lines[index])
            index += 1
        found.append((match.group("lang"), "\n".join(body)))
        index += 1
    return found
def _code_bodies(command: str, cwd: Path) -> list[tuple[str, str, str]]:
    if _is_gh_remote_post(command):
        return []
    bodies: list[tuple[str, str, str]] = []
    heredocs = _heredoc_segments(command)
    for lang, body in heredocs:
        kind = "shell" if lang in _SHELL_LANGS else "code"
        bodies.append((lang, body, kind))
    parsed = tokens(command)
    if not parsed:
        return bodies
    head, arguments = command_head(parsed)
    lang = head.removesuffix(".exe")
    if lang == "busybox" and arguments and arguments[0] in _SHELL_LANGS:
        code = _flag_value(arguments[1:], ("-c", "--command"))
        if code is not None:
            return [*bodies, (arguments[0], code, "shell")]
    if lang in {"perl", "ruby"}:
        code = _flag_value(arguments, ("-e",))
        if code is not None:
            return [*bodies, (lang, code, "code")]
    if lang == "eval" and arguments:
        return [*bodies, (lang, " ".join(arguments), "shell")]
    if lang not in _PY_LANGS | _JS_LANGS | _SHELL_LANGS:
        return bodies
    if lang in _PY_LANGS:
        code = _flag_value(arguments, ("-c",))
        if code is not None:
            return [*bodies, (lang, code, "code")]
        if heredocs:
            return bodies
        if _python_test_module(arguments):
            return bodies
        script = _positional_script(arguments, ("-W", "-X", "-m", "-Q"))
        if script and _is_project_tool_py(script, cwd):
            return bodies
        text = _read_script(script, cwd) if script else None
        if text is not None:
            bodies.append((lang, text, "code"))
        return bodies
    if lang == "deno":
        if arguments and arguments[0] == "eval":
            rest = arguments[2:] if len(arguments) > 1 and arguments[1] == "--" else arguments[1:]
            for arg in rest:
                if not arg.startswith("-"):
                    return [*bodies, (lang, arg, "code")]
        return bodies
    if lang in _JS_LANGS:
        code = _flag_value(arguments, ("-e", "--eval"))
        if code is not None:
            return [*bodies, (lang, code, "code")]
        if heredocs:
            return bodies
        if any(arg == "--test" or arg.startswith("--test=") for arg in arguments):
            return bodies
        script = _positional_script(arguments, ("-r", "--require"))
        text = _read_script(script, cwd) if script else None
        if text is not None:
            bodies.append(("node", text, "code"))
        return bodies
    code = _flag_value(arguments, ("-c", "--command", "-Command", "-C"))
    if code is not None:
        shells = [(lang, code, "shell")]
        if lang in {"pwsh", "powershell"}:
            shells.extend(
                (lang, form, "shell")
                for form in _powershell_delete_forms(code)
                if form != code
            )
        return [*bodies, *shells]
    if heredocs:
        return bodies
    script = _flag_value(arguments, ("-File", "-f")) if lang in {"pwsh", "powershell"} else None
    if script is None:
        script = _positional_script(arguments, ())
    if script and lang in SHELLS and _is_verified_project_install_sh(script, cwd):
        return bodies
    text = _read_script(script, cwd) if script else None
    if text is not None:
        subcmd = _script_subcommand(arguments, script) if script else ""
        if subcmd:
            scoped = _extract_shell_subcommand_body(text, subcmd)
            if scoped is not None:
                return [*bodies, (lang, scoped, "shell")] if scoped.strip() else bodies
        bodies.append((lang, text, "shell"))
    return bodies
_MACOS_CHECK_NAME = _LazyPattern(
    r"(?:^|[^a-z0-9])macos-(?:latest|\d+(?:\.\d+)?|arm64|x64|x86_64|intel)"
    r"(?:-(?:intel|arm64|x64|x86_64|large|xlarge|xl|runner|ci|build|test))?(?=$|[^a-z0-9])",
    re.IGNORECASE,
)
_NON_MACOS_PLATFORM_NAME = _LazyPattern(
    r"(?:^|[^a-z0-9])(?:linux|ubuntu|windows|win(?=\d)|manylinux|android|debian|fedora|alpine|centos|rhel|freebsd|openbsd|wasm|chromeos|cros)(?:\d|$|[^a-z0-9])",
    re.IGNORECASE,
)
_MACOS_RUNNER_LABEL = _LazyPattern(
    r"macos-(?:latest|\d+(?:\.\d+)?|arm64|x64|x86_64|intel)(?:-(?:intel|arm64|x64|x86_64|large|xlarge|xl))?",
    re.IGNORECASE,
)
_STARVED_MACOS_PENDING_STATUSES = frozenset({"QUEUED", "WAITING", "PENDING", "REQUESTED", "IN_PROGRESS"})
_STARVED_MACOS_PENDING_STATES = frozenset({"PENDING", "EXPECTED"})
_STARVED_MACOS_CONCLUSIONS = frozenset({"CANCELLED", "TIMED_OUT"})
def _is_macos_runner_labels(check: Mapping) -> bool:
    """True when job ``labels`` or workflow ``runsOn``/``runs_on`` specify ONLY GitHub-hosted ``macos-*`` runners (#1471)."""
    raw: list[str] = []
    for key in ("labels", "runsOn", "runs_on"):
        if key not in check or check.get(key) is None:
            continue
        val = check.get(key)
        if isinstance(val, str):
            if not val.strip():
                return False
            raw.append(val.strip())
        elif isinstance(val, (list, tuple)):
            if not val:
                return False
            for item in val:
                if not isinstance(item, str) or not item.strip():
                    return False
                raw.append(item.strip())
        else:
            return False
    if not raw:
        return False
    for lbl in raw:
        low = lbl.casefold()
        if "${{" in low or "self-hosted" in low or _NON_MACOS_PLATFORM_NAME.search(lbl) or not _MACOS_RUNNER_LABEL.fullmatch(lbl):
            return False
    return True
def _is_macos_check(check: object) -> bool:
    """True when check name or job ``labels``/``runs-on`` identify a macOS-only runner job (``macos-*``)."""
    if not isinstance(check, Mapping):
        return False
    name = str(check.get("name") or check.get("context") or "").strip()
    if not name or _NON_MACOS_PLATFORM_NAME.search(name):
        return False
    workflow = str(check.get("workflowName") or "").strip()
    if workflow and _NON_MACOS_PLATFORM_NAME.search(workflow) and "macos" not in workflow.casefold():
        return False
    return bool(_MACOS_CHECK_NAME.search(name) or _is_macos_runner_labels(check))
def _enrich_actions_jobs(
    checks: list,
    owner: str,
    name: str,
    *,
    cwd: Path | None = None,
    deadline: float | None = None,
    expected_head_oid: str = "",
) -> None:
    """Fetch Actions job metadata for cancelled installer-contract steps and starved advisory runner labels (#1471)."""
    required_present = any(isinstance(c, Mapping) and c.get("isRequired") is True for c in checks)
    url_re = re.compile(rf"^https://github\.com/{re.escape(owner)}/{re.escape(name)}/actions/runs/\d+/job/(\d+)(?:[/?#]|$)", re.IGNORECASE)
    label_probes = 0
    for check in checks:
        if not isinstance(check, dict):
            continue
        wf = str(check.get("workflowName") or "").strip()
        wf_non_macos = bool(wf and _NON_MACOS_PLATFORM_NAME.search(wf) and "macos" not in wf.casefold())
        need_steps = (
            _is_installer_contract_check(check)
            and _check_conclusion(check) == "CANCELLED"
            and "steps" not in check
            and "stepCount" not in check
        )
        need_labels = (
            not required_present
            and label_probes < 20
            and check.get("isRequired") is False
            and not _is_installer_contract_check(check)
            and not _is_macos_check(check)
            and not wf_non_macos
            and _is_starved_macos_state(check)
            and "labels" not in check
            and "runsOn" not in check
            and "runs_on" not in check
            and not _NON_MACOS_PLATFORM_NAME.search(str(check.get("name") or ""))
        )
        if not (need_steps or need_labels):
            continue
        if deadline is not None and time.monotonic() >= deadline:
            break
        raw_db_id = check.get("databaseId")
        if isinstance(raw_db_id, int) and not isinstance(raw_db_id, bool) and raw_db_id > 0:
            job_id = raw_db_id
        else:
            m = url_re.match(str(check.get("detailsUrl") or "").strip())
            job_id = int(m.group(1)) if m else 0
        if not (isinstance(job_id, int) and not isinstance(job_id, bool) and job_id > 0):
            continue
        if need_labels and not need_steps:
            label_probes += 1
        job_payload, job_err = _call_gh_json(["api", f"repos/{owner}/{name}/actions/jobs/{job_id}"], cwd=cwd)
        if not job_err and isinstance(job_payload, Mapping):
            job_sha = str(job_payload.get("head_sha") or "").strip()
            job_name = str(job_payload.get("name") or "").strip()
            chk_name = str(check.get("name") or "").strip()
            if expected_head_oid and job_sha and job_sha != expected_head_oid:
                continue
            if chk_name and job_name and job_name != chk_name:
                continue
            if need_steps:
                if isinstance(job_payload.get("steps"), list):
                    check["steps"] = list(job_payload["steps"])
                run_attempt = job_payload.get("run_attempt")
                if isinstance(run_attempt, int) and not isinstance(run_attempt, bool) and run_attempt >= 1:
                    check["runAttempt"] = run_attempt
            if need_labels:
                if (expected_head_oid and job_sha != expected_head_oid) or (chk_name and job_name != chk_name):
                    continue
                raw_labels = job_payload.get("labels")
                if isinstance(raw_labels, list) and raw_labels and all(isinstance(item, str) for item in raw_labels):
                    check["labels"] = list(raw_labels)
def _is_starved_macos_state(check: object) -> bool:
    """True only for starved pending/queued/in-progress/cancelled/timed-out states (never FAILURE/ERROR)."""
    if not isinstance(check, Mapping):
        return False
    conclusion = str(check.get("conclusion") or "").strip().upper()
    status = str(check.get("status") or "").strip().upper()
    state = str(check.get("state") or "").strip().upper()
    if state and state not in _STARVED_MACOS_PENDING_STATES:
        return False
    if conclusion and conclusion not in _STARVED_MACOS_CONCLUSIONS:
        return False
    if status in _STARVED_MACOS_PENDING_STATUSES and not conclusion:
        return True
    if not status and state in _STARVED_MACOS_PENDING_STATES and not conclusion:
        return True
    return status in {"", "COMPLETED"} and conclusion in _STARVED_MACOS_CONCLUSIONS and not state
def _is_starved_advisory_macos_check(check: object) -> bool:
    """True for an explicitly non-required (``isRequired: false``) starved ``macos-*`` check (#1464)."""
    return isinstance(check, Mapping) and check.get("isRequired") is False and _is_macos_check(check) and _is_starved_macos_state(check)
def _has_passing_non_macos_check(checks: list) -> bool:
    """True when at least one non-macOS check succeeded on this head commit."""
    return any(isinstance(c, Mapping) and not _is_macos_check(c) and _check_block_reason(c) == "" for c in checks)
def _starved_macos_block_hint(
    check: object, required_present: bool, installer_diff: bool, has_passing_non_macos: bool
) -> str:
    """Actionable hint when a starved ``macos-*`` check stays blocked because waiver prerequisites are unmet."""
    if not isinstance(check, Mapping) or required_present or not _is_macos_check(check) or not _is_starved_macos_state(check):
        return ""
    if installer_diff and _is_installer_contract_check(check):
        return ""
    if check.get("isRequired") is None:
        return " (unmarked check; verify branch-protection required checks)"
    if check.get("isRequired") is False and not has_passing_non_macos:
        return " (no passing non-macOS check yet; configure branch-protection required checks or wait for Linux/Windows checks)"
    return ""
def _commit_oid_drift_error(commit: Mapping, expected_head_oid: str, seen_commit_oid: str) -> tuple[str, str]:
    """Fail closed when GraphQL statusCheckRollup commit OID is missing or drifts from headRefOid."""
    oid = str(commit.get("oid") or "").strip()
    if (expected_head_oid or seen_commit_oid) and not oid:
        return seen_commit_oid, "PR head commit could not be verified while reading CI checks."
    if expected_head_oid and oid != expected_head_oid:
        return seen_commit_oid, "PR head commit changed while reading CI checks."
    if oid:
        if seen_commit_oid and oid != seen_commit_oid:
            return seen_commit_oid, "PR head commit changed while reading CI checks."
        seen_commit_oid = oid
    return seen_commit_oid, ""
