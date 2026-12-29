from __future__ import annotations
_CONTENT_WRITE_METHODS = frozenset({"write", "write_text", "write_bytes", "writelines"})
_READONLY_PATH_METHODS = frozenset({
    "read_text", "read_bytes", "exists", "is_file", "is_dir", "is_symlink",
    "stat", "lstat", "samefile",
})
def _mask_non_target_py_literals(source: str) -> str:
    """Blank `#` comments and literal strings passed purely as print(), .write*() content, or readonly path probes."""
    masked, _tree, _masked_ids = _mask_non_target_py_literals_info(source)
    return masked
def _mask_non_target_py_literals_info(source: str) -> tuple[str, object | None, set[int]]:
    """Return (masked_source, ast_tree, masked_constant_node_ids); docstrings stay unmasked for fail-closed fallback."""
    import ast
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, TypeError):
        return source, None, set()
    if any(ch in source for ch in "\f\v\x1c\x1d\x1e\x85\u2028\u2029"):
        return source, tree, set()
    lines = source.splitlines(keepends=True)
    if not lines:
        return source, tree, set()
    line_bytes = [ln.encode("utf-8") for ln in lines]
    offsets = [0]
    for ln in lines:
        offsets.append(offsets[-1] + len(ln))
    def _byte_col_to_char(row: int, col: int) -> int:
        raw_bytes = line_bytes[row]
        if col <= 0:
            return 0
        if col >= len(raw_bytes):
            return len(lines[row])
        return len(raw_bytes[:col].decode("utf-8", errors="ignore"))
    def _span(node) -> tuple[int, int] | None:
        lineno = getattr(node, "lineno", None)
        col = getattr(node, "col_offset", None)
        end_lineno = getattr(node, "end_lineno", None)
        end_col = getattr(node, "end_col_offset", None)
        if None in (lineno, col, end_lineno, end_col):
            return None
        if lineno < 1 or end_lineno > len(lines):
            return None
        start = offsets[lineno - 1] + _byte_col_to_char(lineno - 1, col)
        end = offsets[end_lineno - 1] + _byte_col_to_char(end_lineno - 1, end_col)
        return (start, end) if 0 <= start < end <= len(source) else None
    masked_ids: set[int] = set()
    def _collect_literal_arg(node, out_spans: list[tuple[int, int]]) -> None:
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if sp := _span(node):
                out_spans.append(sp)
                masked_ids.add(id(node))
        elif isinstance(node, ast.JoinedStr):
            parent_span = _span(node)
            has_fv = any(isinstance(part, ast.FormattedValue) for part in node.values)
            for part in node.values:
                if isinstance(part, ast.Constant) and isinstance(part.value, str):
                    if sp := _span(part):
                        if has_fv and parent_span is not None and sp == parent_span:
                            continue
                        out_spans.append(sp)
                        masked_ids.add(id(part))
    def _collect_path_ctor_literals(node, out_spans: list[tuple[int, int]]) -> None:
        if isinstance(node, (ast.Constant, ast.JoinedStr)):
            _collect_literal_arg(node, out_spans)
        elif isinstance(node, ast.Call):
            ctor = node.func
            is_path_ctor = (
                (isinstance(ctor, ast.Name) and ctor.id in {"Path", "PurePath", "PosixPath", "WindowsPath"})
                or (
                    isinstance(ctor, ast.Attribute)
                    and ctor.attr in {"Path", "PurePath", "PosixPath", "WindowsPath"}
                    and isinstance(ctor.value, ast.Name)
                    and ctor.value.id == "pathlib"
                )
            )
            if is_path_ctor:
                for arg in node.args:
                    _collect_literal_arg(arg, out_spans)
    rebound: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            rebound.add(node.id)
        elif isinstance(node, ast.Attribute) and isinstance(node.ctx, (ast.Store, ast.Del)):
            rebound.add(node.attr)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            rebound.add(node.name)
        elif isinstance(node, ast.arg):
            rebound.add(node.arg)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            rebound.add(node.name)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            mod = getattr(node, "module", None) or ""
            for alias in node.names:
                bound = alias.asname or alias.name.split(".", 1)[0]
                if (
                    isinstance(node, ast.ImportFrom)
                    and mod == "pathlib"
                    and not alias.asname
                    and bound in {"Path", "PurePath", "PosixPath", "WindowsPath"}
                ):
                    continue
                if isinstance(node, ast.Import) and mod == "" and alias.name == "pathlib" and not alias.asname:
                    continue
                rebound.add(bound)
        elif (
            isinstance(node, ast.Call)
            and (
                (isinstance(node.func, ast.Name) and node.func.id in {"setattr", "globals", "locals", "vars"})
                or (isinstance(node.func, ast.Attribute) and node.func.attr in {"setattr", "globals", "locals", "vars"})
            )
        ):
            return source, tree, set()
    pa = _prompt_ast()
    spans: list[tuple[int, int]] = []
    import io as _io
    import tokenize as _tokenize
    try:
        for tok in _tokenize.generate_tokens(_io.StringIO(source, newline="").readline):
            if tok.type == _tokenize.COMMENT:
                r1, c1 = tok.start
                r2, c2 = tok.end
                if 1 <= r1 <= len(lines) and 1 <= r2 <= len(lines):
                    s_off, e_off = offsets[r1 - 1] + c1, offsets[r2 - 1] + c2
                    if 0 <= s_off < e_off <= len(source) and source[s_off:e_off].startswith("#"):
                        spans.append((s_off, e_off))
    except (_tokenize.TokenError, IndentationError):
        pass
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if isinstance(node.func, ast.Name) and node.func.id == "print" and "print" not in rebound:
            for arg in node.args:
                _collect_literal_arg(arg, spans)
            continue
        if (
            isinstance(node.func, ast.Name)
            and node.func.id == "open"
            and "open" not in rebound
            and pa.is_readonly_open_call(node)
        ):
            for arg in node.args[:1]:
                _collect_path_ctor_literals(arg, spans)
            for kw in node.keywords:
                if kw.arg == "file":
                    _collect_path_ctor_literals(kw.value, spans)
            continue
        if isinstance(node.func, ast.Attribute):
            attr = node.func.attr
            if attr in _CONTENT_WRITE_METHODS:
                content_nodes = list(node.args[:1]) + [
                    kw.value for kw in node.keywords if kw.arg in {"data", "text", "lines"}
                ]
                for arg in content_nodes:
                    _collect_literal_arg(arg, spans)
            elif attr == "open" and "open" not in rebound and "Path" not in rebound and "pathlib" not in rebound and pa.is_readonly_open_call(node):
                _collect_path_ctor_literals(node.func.value, spans)
            elif attr in _READONLY_PATH_METHODS and attr not in rebound and "Path" not in rebound and "pathlib" not in rebound:
                _collect_path_ctor_literals(node.func.value, spans)
                for arg in node.args:
                    _collect_literal_arg(arg, spans)
    if not spans:
        return source, tree, masked_ids
    buf = list(source)
    for start, end in spans:
        for i in range(start, end):
            if buf[i] != "\n":
                buf[i] = " "
    return "".join(buf), tree, masked_ids
def _ast_constant_paths(tree: object | None, masked_ids: set[int]) -> list[str]:
    """Extract unmasked AST string constants (implicit concat and escape-decoded paths)."""
    import ast
    if tree is None:
        return []
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in masked_ids:
            val = node.value
            if ("/" in val or "\\" in val) and len(val) <= 512:
                cand = val.strip()
                if cand and "\n" not in cand and "\r" not in cand and cand not in found:
                    found.append(cand)
    return found
def _script_product_paths(source: str, cwd: Path, *, script_path: Path | None = None) -> list[str]:
    pa = _prompt_ast()
    if pa.inline_python_is_readonly(source) or not pa.python_source_mutates_files(source):
        return []
    ast_paths = _ast_mutating_paths(source)
    if ast_paths is not None:
        candidates = ast_paths
    else:
        masked, tree, masked_ids = _mask_non_target_py_literals_info(source)
        extra_ids = pa.non_target_literal_ids(tree)
        if extra_ids:
            candidates = _ast_constant_paths(tree, masked_ids | extra_ids)
        else:
            candidates = [m.group("path") for m in _QUOTED_PATH.finditer(masked)]
            candidates.extend(x for x in _ast_constant_paths(tree, masked_ids) if x not in candidates)
    found: list[str] = []
    for raw in candidates:
        named = _product_edit_path(raw, cwd)
        if named and named not in found:
            found.append(named)
    if not found and ast_paths is None and script_path is not None:
        fallback = _product_edit_path(script_path.as_posix(), cwd)
        if fallback:
            found.append(fallback)
    return found
def _redirect_targets(statement: str) -> list[str]:
    found: list[str] = []
    index = 0
    length = len(statement)
    while index < length:
        if statement[index] == ">" and (index == 0 or statement[index - 1] not in "0123456789&"):
            index += 2 if index + 1 < length and statement[index + 1] == ">" else 1
            while index < length and statement[index].isspace():
                index += 1
            if index >= length or statement[index] == "&":
                continue
            if statement[index] in {"'", '"'}:
                quote = statement[index]
                index += 1
                start = index
                while index < length and statement[index] != quote:
                    index += 1
                found.append(statement[start:index])
                if index < length:
                    index += 1
                continue
            start = index
            while index < length and statement[index] not in " \t|&;<>":
                index += 1
            token = statement[start:index]
            if token:
                found.append(token)
            continue
        index += 1
    return found
def _shell_path(raw: str, cwd: Path) -> str | None:
    text = raw.strip().strip("\"'")
    if not text or text.startswith(("-", "&")):
        return None
    probe = text if ("/" in text or "\\" in text) else (Path(cwd) / text).as_posix()
    return _product_edit_path(probe, cwd)
_HEREDOC_OP_DG = re.compile(
    r"<<-?\s*(?P<quote>['\"]?)(?P<delim>[A-Za-z_][A-Za-z0-9_]*)(?P=quote)"
)
def _unquoted_heredoc_match_dg(line: str):
    """Match <<DELIM or <<'DELIM' only when `<<` begins outside plain single/double quotes."""
    if "<<" not in line:
        return None
    n = len(line)
    flags = [False] * n
    stack: list[str] = []
    i = 0
    while i < n:
        ch = line[i]
        top = stack[-1] if stack else ""
        if top == "sq":
            if ch == "'":
                stack.pop()
            i += 1
            continue
        if top == "dq":
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == "$" and i + 1 < n and line[i + 1] == "(":
                flags[i] = True
                flags[i + 1] = True
                stack.append("subst")
                i += 2
                continue
            if ch == '"':
                stack.pop()
            i += 1
            continue
        if ch == "\\" and i + 1 < n:
            flags[i] = True
            flags[i + 1] = True
            i += 2
            continue
        if ch == "'":
            stack.append("sq")
            i += 1
            continue
        if ch == '"':
            stack.append("dq")
            i += 1
            continue
        if ch == "$" and i + 1 < n and line[i + 1] == "(":
            flags[i] = True
            flags[i + 1] = True
            stack.append("subst")
            i += 2
            continue
        if top == "subst" and ch == ")":
            flags[i] = True
            stack.pop()
            i += 1
            continue
        flags[i] = True
        i += 1
    for match in _HEREDOC_OP_DG.finditer(line):
        pos = match.start()
        if 0 <= pos < n and flags[pos]:
            return match
    return None
_SHELL_LANGS_DG = frozenset({"sh", "bash", "zsh", "dash", "ash", "ksh", "fish"})
_SAFE_DATA_HEREDOC_DG = frozenset({"cat", "gh", "git"})
_SCRIPT_EXTS_DG = (".sh", ".bash", ".zsh", ".ps1", ".py")
def _heredoc_pipeline_tokens_dg(before_op: str, after_op: str) -> list[str]:
    """Return shell tokens belonging to the statement owning `<<` (before `<<` + after until separator)."""
    stmt_before = re.split(r"(?:\$\(|&&|\|\||[;&(\{])", before_op)[-1]
    stmt_after = re.split(r"(?:&&|\|\||[;&\)])", after_op)[0]
    padded_after = re.sub(r"(\|&|\||>>|>)", r" \1 ", stmt_after)
    combined = f"{stmt_before} {padded_after}".strip()
    try:
        return shlex.split(combined)
    except ValueError:
        return combined.split()
def _heredoc_needs_body_dg(opener: str, match) -> bool:
    before_op = opener[: match.start()]
    after_op = opener[match.end() :]
    stmt_before = re.split(r"(?:\$\(|&&|\|\||[;&(\{])", before_op)[-1]
    try:
        head_toks = shlex.split(stmt_before)
    except ValueError:
        head_toks = stmt_before.split()
    head_lang = Path(head_toks[0]).name.removesuffix(".exe").casefold() if head_toks else ""
    if head_lang not in _SAFE_DATA_HEREDOC_DG:
        return True
    toks = _heredoc_pipeline_tokens_dg(before_op, after_op)
    for idx, tok in enumerate(toks):
        if tok in {"|", "|&"} and idx + 1 < len(toks):
            plang = Path(toks[idx + 1]).name.removesuffix(".exe").casefold()
            if plang in _SHELL_LANGS_DG or _PY_BIN.fullmatch(plang) is not None:
                return True
        cand = tok.rsplit(">", 1)[-1] if ">" in tok else tok
        if cand.casefold().endswith(_SCRIPT_EXTS_DG):
            return True
    return False
def _strip_quoted_heredocs_dg(command: str) -> str:
    """Drop quoted non-shell/data heredoc bodies while preserving shell-executed heredocs."""
    if "<<" not in command or ("\n" not in command and "\r" not in command):
        return command
    lines = command.splitlines()
    out: list[str] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        out.append(line)
        match = _unquoted_heredoc_match_dg(line)
        if match is None or not match.group("quote"):
            index += 1
            continue
        keep_body = _heredoc_needs_body_dg(line, match)
        delim = match.group("delim")
        index += 1
        while index < len(lines):
            body_line = lines[index]
            index += 1
            if body_line.strip() == delim:
                out.append(body_line)
                break
            if keep_body:
                out.append(body_line)
    return "\n".join(out)
_SHELL_LEX_DG = None
def _split_shell_statements_dg(command: str) -> list[str]:
    global _SHELL_LEX_DG
    if _SHELL_LEX_DG is None:
        here = Path(__file__).resolve()
        p = (here.parents[1] if here.parent.name == "delegation_gate_parts" else here.parent) / "guard_policies" / "shell_lex.py"
        _SHELL_LEX_DG = _ce_load_module("_ce_shell_lex_dg", p, cache=True)
    return _SHELL_LEX_DG.split_raw_shell_segments(command, include_pipes=False)
def _shell_product_paths(command: str, cwd: Path) -> list[str]:
    found: list[str] = []
    for statement, eff_cwd in _iter_statements_with_cwd_dg(command, cwd):
        try:
            words = shlex.split(statement)
        except ValueError:
            words = statement.split()
        if not words:
            continue
        head = Path(words[0]).name
        if head == "mkdir":
            skip_next = False
            after_dash = False
            for word in words[1:]:
                if skip_next:
                    skip_next = False
                    continue
                if not after_dash:
                    if word == "--":
                        after_dash = True
                        continue
                    if word in {"-m", "--mode", "--context"}:
                        skip_next = True
                        continue
                    if word.startswith("-"):
                        if not word.startswith("--") and word.endswith("m"):
                            skip_next = True
                        continue
                named = _shell_path(word, eff_cwd)
                if named and named not in found:
                    found.append(named)
        if head != "printf":
            continue
        for raw in _redirect_targets(statement):
            named = _shell_path(raw, eff_cwd)
            if named and named not in found:
                found.append(named)
    return found
def _append_jsonl(path: Path, row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, ensure_ascii=False) + "\n")
def _read_json(path: Path) -> dict | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None
def _write_snapshot(root: Path, payload: dict) -> None:
    if _is_non_project_host_root(root):
        return
    path = _state_dir_dg(root) / "diff-snapshot.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write_text(path, json.dumps(payload, separators=(",", ":")), fsync=False)
def _mark_logged(root: Path, paths: list[str]) -> None:
    snap_root = _diff_root(root)
    path = _state_dir_dg(snap_root) / "diff-snapshot.json"
    payload = _read_json(path)
    if payload is None:
        return
    logged = payload.get("logged")
    if not isinstance(logged, list):
        logged = []
    logged.extend(paths)
    payload["logged"] = logged
    try:
        _write_snapshot(snap_root, payload)
    except OSError:
        return
def _log_direct(root: Path, paths: list[str], *, session_id: str = "") -> None:
    if not paths or _is_non_project_host_root(root):
        return
    moment = time.time()
    for item in paths:
        entry = {
            "rung": "direct",
            "line": f"rung=direct {item}",
            "paths": [item],
            "root": root.resolve().as_posix(),
            "recorded_at": moment,
            "free": "not-applicable",
            "why": "script write outside a writer",
        }
        if session_id:
            entry["session_id"] = session_id
        _append_jsonl(_state_dir_dg(root) / "direct-edits.jsonl", entry)
    _mark_logged(root, paths)
def _command_text(tool_input: object, commands: tuple[str, ...]) -> str:
    chunks = [item for item in commands if isinstance(item, str)]
    if isinstance(tool_input, dict):
        for key in ("command", "cmd"):
            value = tool_input.get(key)
            if isinstance(value, str) and value not in chunks:
                chunks.append(value)
    return "\n".join(chunks)
def _writer_name(tool_name: str, tool_input: object, commands: tuple[str, ...]) -> str:
    text = _command_text(tool_input, commands)
    if "dispatch.py" in text and re.search(r"\bargv\b", text):
        return "dispatch.py"
    kind = classify(tool_name, tool_input, commands)
    if kind in {"free-writer", "host-writer"}:
        return kind
    return ""
def _diff_root(start: Path) -> Path:
    current = _resolve_existing_ancestor(start)
    for candidate in (current, *current.parents):
        if (candidate / ".git").exists():
            return candidate
        if (candidate / ".chaos-engine").is_dir() or (
            not _is_non_project_host_root(candidate)
            and (candidate / "skills" / "chaos-engine" / "SKILL.md").is_file()
        ):
            return candidate
    return current
_TRACKED: dict[str, tuple[int, tuple[str, ...]]] = {}
def _index_stamp(root: Path) -> int:
    git = root / ".git"
    if git.is_file():
        try:
            line = git.read_text(encoding="utf-8").strip()
        except OSError:
            return 0
        if line.startswith("gitdir:"):
            linked = Path(line.split(":", 1)[1].strip())
            git = linked if linked.is_absolute() else (root / linked).resolve()
    try:
        return (git / "index").stat().st_mtime_ns
    except OSError:
        return 0
def _tracked_names(root: Path) -> tuple[str, ...]:
    key = root.resolve().as_posix()
    stamp = _index_stamp(root)
    cached = _TRACKED.get(key)
    if cached is not None and cached[0] == stamp:
        return cached[1]
    names: tuple[str, ...] = ()
    try:
        proc = subprocess.run(
            ["git", "-C", key, "ls-files", "-z"],
            capture_output=True,
            check=False,
            timeout=15,
        )
    except (OSError, subprocess.TimeoutExpired):
        proc = None
    if proc is not None and proc.returncode == 0:
        names = tuple(
            item for item in proc.stdout.decode("utf-8", "surrogateescape").split("\0") if item
        )
    _TRACKED[key] = (stamp, names)
    return names
def _stat_map(root: Path, names: tuple[str, ...]) -> dict[str, int]:
    prefix = str(root.resolve()) + os.sep
    found: dict[str, int] = {}
    stat = os.stat
    for name in names:
        try:
            found[name] = stat(prefix + name).st_mtime_ns
        except OSError:
            found[name] = -1
    return found
def begin_diff(
    cwd: Path,
    tool_name: str,
    tool_input: object,
    commands: tuple[str, ...],
) -> None:
    root = _diff_root(cwd)
    names = _tracked_names(root)
    path = _state_dir_dg(root) / "diff-snapshot.json"
    if not names:
        writer = _writer_name(tool_name, tool_input, commands)
        if writer:
            _write_snapshot(root, {"writer": writer, "times": {}, "logged": []})
        else:
            try:
                path.unlink()
            except OSError:
                pass
        return
    _write_snapshot(
        root,
        {
            "writer": _writer_name(tool_name, tool_input, commands),
            "times": _stat_map(root, names),
            "logged": [],
        },
    )
def finish_diff(
    cwd: Path,
    tool_name: str,
    tool_input: object,
    commands: tuple[str, ...],
    *,
    session_id: str = "",
) -> list[str]:
    root = _diff_root(cwd)
    payload = _read_json(_state_dir_dg(root) / "diff-snapshot.json")
    if payload is None:
        return []
    if str(payload.get("writer") or ""):
        _close_delegation(cwd, "done")
    times = payload.get("times")
    if not isinstance(times, dict):
        return []
    names = tuple(name for name in times if isinstance(name, str))
    after = _stat_map(root, names)
    logged = {str(item) for item in payload.get("logged") or [] if isinstance(item, str)}
    changed: list[str] = []
    for name, stamp in after.items():
        if times.get(name) == stamp:
            continue
        resolved = (root / name).resolve().as_posix()
        if resolved in logged or name in logged:
            continue
        changed.append(resolved)
    if not changed:
        return []
    writer = str(payload.get("writer") or "") or _writer_name(tool_name, tool_input, commands)
    project = project_root(cwd)
    if writer:
        _append_jsonl(_state_dir_dg(project) / "writer-attributions.jsonl", {"writer": writer, "paths": changed})
        return []
    _log_direct(project, changed, session_id=session_id)
    return changed
def _diff_bench_lock():
    import contextlib
    import tempfile
    @contextlib.contextmanager
    def _locked():
        if not os.environ.get("PYTEST_XDIST_WORKER") or os.name == "nt":
            yield
            return
        import fcntl
        lock_path = Path(tempfile.gettempdir()) / f"ce-diff-budget-lock-{os.getuid() if hasattr(os, 'getuid') else 'u'}"
        with lock_path.open("a+", encoding="utf-8") as handle:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    return _locked()
def diff_budget_p95_ms(cwd: Path, samples: int = 20) -> float:
    if samples < 1:
        return 0.0
    _get_atomic_io()
    # Measure parent + reaped child CPU (e.g. git ls-files on cache miss) to avoid wall-clock jitter;
    # excludes external sleep/pure I/O wait. Falls back to perf_counter where resource is unavailable.
    try:
        import resource as _res
        def _cpu_with_children() -> float:
            cu = _res.getrusage(_res.RUSAGE_CHILDREN)
            return time.process_time() + cu.ru_utime + cu.ru_stime
        clock = _cpu_with_children
    except ImportError:
        clock = time.perf_counter
    with _diff_bench_lock():
        begin_diff(cwd, "run_terminal_command", {}, ("true",))
        finish_diff(cwd, "run_terminal_command", {}, ("true",))
        timings: list[float] = []
        for _ in range(samples):
            started = clock()
            begin_diff(cwd, "run_terminal_command", {}, ("true",))
            finish_diff(cwd, "run_terminal_command", {}, ("true",))
            timings.append((clock() - started) * 1000.0)
    timings.sort()
    rank = math.ceil(0.95 * len(timings))
    return timings[rank - 1]
def session_mode_line(cwd: Path, *, session_id: str = "") -> str:
    root = project_root(cwd)
    raw = _raw_session_mode(root, session_id=session_id)
    if raw == "orchestrate-only":
        return "mode: orchestrate-only"
    if execution_mode(root, session_id=session_id) == "orchestrated":
        return "mode: orchestrated"
    return ""
def _direct_rows(root: Path) -> list[dict]:
    path = _state_dir_dg(root) / "direct-edits.jsonl"
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return []
    rows: list[dict] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows
def stop_summary(cwd: Path, *, session_id: str = "") -> str:
    root = project_root(cwd)
    now = time.time()
    rows = []
    for row in _direct_rows(root):
        recorded = row.get("recorded_at")
        if isinstance(recorded, (int, float)) and not isinstance(recorded, bool):
            if now - float(recorded) > TTL_SECONDS:
                continue
        if session_id and str(row.get("session_id") or "") != session_id:
            continue
        rows.append(row)
    if not rows and not _orchestrate_only(root, session_id=session_id):
        return ""
    lines: list[str] = []
    mode_line = session_mode_line(root, session_id=session_id)
    if mode_line:
        lines.append(mode_line)
    lines.append(f"direct edits: {len(rows)}")
    for row in rows:
        line = str(row.get("line") or "")
        if line:
            lines.append(line)
    return "\n".join(lines)
def _script_targets(blobs: list[str], cwd: Path) -> list[str]:
    targets: list[str] = []
    for blob in blobs:
        for statement, eff_cwd in _iter_statements_with_cwd_dg(blob, cwd):
            for source, script_path in _python_sources_with_paths(statement, eff_cwd):
                for path in _script_product_paths(source, eff_cwd, script_path=script_path):
                    if path not in targets:
                        targets.append(path)
        if "<<" in blob and ("\n" in blob or "\r" in blob):
            for source, eff_cwd in _python_heredoc_sources(blob, cwd):
                for path in _script_product_paths(source, eff_cwd):
                    if path not in targets:
                        targets.append(path)
        for path in _shell_product_paths(blob, cwd):
            if path not in targets:
                targets.append(path)
    return targets
def _python_heredoc_sources(command: str, cwd: Path | None = None) -> list[tuple[str, Path]]:
    sources: list[tuple[str, Path]] = []
    if "<<" not in command or ("\n" not in command and "\r" not in command):
        return sources
    eff_cwd = Path(cwd) if cwd is not None else Path.cwd()
    lines = command.splitlines()
    li = 0
    while li < len(lines):
        opener = lines[li]
        match = _unquoted_heredoc_match_dg(opener)
        if match is None:
            for stmt in _split_shell_statements_dg(opener):
                nxt = _statement_cd_target(stmt, eff_cwd)
                if nxt is not None:
                    eff_cwd = nxt
            li += 1
            continue
        delim = match.group("delim")
        before_op, _, after_op = opener.partition(match.group(0))
        opener_cwd = eff_cwd
        for stmt in _split_shell_statements_dg(before_op):
            nxt = _statement_cd_target(stmt, opener_cwd)
            if nxt is not None:
                opener_cwd = nxt
        li += 1
        body_lines: list[str] = []
        while li < len(lines):
            body_line = lines[li]
            li += 1
            if body_line.strip() == delim:
                break
            body_lines.append(body_line)
        head_toks = _heredoc_pipeline_tokens_dg(before_op, after_op)
        if any(_PY_BIN.fullmatch(Path(tok).name) is not None for tok in head_toks):
            body_text = "\n".join(body_lines).strip()
            if body_text:
                sources.append((body_text[:_SCRIPT_READ_MAX], opener_cwd))
        eff_cwd = opener_cwd
    return sources
max_parallel_worktrees_windows = 2
_SHELL_META_RE = re.compile(r"(?:&&|\|\||\$\(|[;|&><`\n\r#])")
_MAINT_BOOL_FLAGS = frozenset({"--dry-run", "--apply", "--json", "--help", "-h"})
def worktree_concurrency_cap(path: Path | None = None) -> int:
    """Cap parallel git worktrees on Windows/NTFS/FUSE mounts to prevent I/O thrashing (#1246)."""
    if os.name == "nt":
        return max_parallel_worktrees_windows
    target = str((path or Path.cwd()).resolve())
    try:
        mounts = Path("/proc/mounts").read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError:
        mounts = []
    best_len, best_fs = -1, ""
    for line in mounts:
        parts = line.split()
        if len(parts) >= 3 and (target == parts[1] or target.startswith(parts[1].rstrip("/") + "/")):
            if len(parts[1]) > best_len:
                best_len, best_fs = len(parts[1]), parts[2].casefold()
    if best_fs in {"ntfs", "ntfs3", "fuseblk", "drvfs", "9p"}:
        return max_parallel_worktrees_windows
    return 4
_BOOTSTRAP_USER_BOOL_FLAGS = frozenset({
    "--yes", "-y", "--dry-run", "--skip-tools", "--json", "--help", "-h",
    "--no-store-schedule", "--no-optimize", "-n", "-q",
})
_BOOTSTRAP_USER_VAL_FLAGS = frozenset({"--scope", "--hosts"})
_SHELL_EXPAND_RE = re.compile(r"[\$`{}*?\[\]]")
_WIN_EXPAND_RE = re.compile(r"[%^!]")
_HOSTS_VAL_RE = re.compile(r"^[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*(?:,[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*)*$")
def _strip_win_quote(tok: str) -> str | None:
    if os.name != "nt":
        return tok
    if len(tok) >= 2 and tok[0] == tok[-1] and tok[0] in {'"', "'"}:
        return tok[1:-1]
    if tok[:1] in {'"', "'"} or tok[-1:] in {'"', "'"}:
        return None
    return tok
def _strip_win_flag_token(tok: str) -> str | None:
    if os.name != "nt":
        return tok
    if "=" in tok and tok[:1] not in {'"', "'"}:
        k, v = tok.split("=", 1)
        uk = _strip_win_quote(k)
        uv = _strip_win_quote(v)
        if uk is None or uv is None:
            return None
        return f"{uk}={uv}"
    return _strip_win_quote(tok)
def _is_trusted_python_exe(raw_exe: str) -> tuple[bool, str]:
    exe_name = Path(raw_exe).name
    if _PY_BIN.fullmatch(exe_name) is None:
        return False, ""
    if "/" not in raw_exe and "\\" not in raw_exe:
        return True, exe_name
    try:
        return Path(raw_exe).resolve() == Path(sys.executable).resolve(), exe_name
    except OSError:
        return False, ""
def _is_ce_root_bootstrap_shim(path: Path, base_root: Path) -> bool:
    if not (base_root / "installer" / "bootstrap.py").is_file():
        return False
    try:
        head = path.read_text(encoding="utf-8", errors="ignore")[:1024]
    except OSError:
        return False
    return "SHIM_POLICY" in head and "installer" in head and "bootstrap.py" in head
def _has_unsafe_shell_chars(text: str) -> bool:
    if _SHELL_META_RE.search(text) is not None or _SHELL_EXPAND_RE.search(text) is not None:
        return True
    if os.name == "nt":
        return _WIN_EXPAND_RE.search(text) is not None
    return "\\" in text
def _split_optional_cd_prefix(
    blob: str, raw_cwd: Path, base_cwd: Path, raw_root: Path, base_root: Path
) -> tuple[str, Path, Path, bool] | None:
    """Allow at most one safe `cd <dir> && <cmd>` staying inside *base_root* with zero other shell metacharacters."""
    if "&&" not in blob:
        return (blob, raw_cwd, base_cwd, False) if not _has_unsafe_shell_chars(blob) else None
    parts = blob.split("&&")
    if len(parts) != 2 or any(_has_unsafe_shell_chars(p) for p in parts):
        return None
    try:
        cd_raw = shlex.split(parts[0], posix=(os.name != "nt"))
    except ValueError:
        return None
    cd_argv: list[str] = []
    for item in cd_raw:
        unq = _strip_win_quote(item)
        if unq is None:
            return None
        cd_argv.append(unq)
    if len(cd_argv) == 2 and cd_argv[0] == "cd":
        raw_dir = cd_argv[1]
    elif len(cd_argv) == 3 and cd_argv[0] == "cd" and cd_argv[1] == "--":
        raw_dir = cd_argv[2]
    else:
        return None
    if not raw_dir or raw_dir in {"-", "~"} or raw_dir.startswith(("~", "$", "-")):
        return None
    norm_dir = raw_dir.replace("\\", "/") if os.name == "nt" else raw_dir
    if ".." in Path(norm_dir).parts:
        return None
    target = Path(norm_dir)
    cand_dir = target if target.is_absolute() else (raw_cwd / target)
    stop_dirs = {raw_cwd, raw_root, base_cwd, base_root}
    try:
        cur = cand_dir
        while True:
            if cur in stop_dirs:
                if cur.is_symlink():
                    return None
                break
            if cur.is_symlink():
                return None
            if cur.parent == cur:
                break
            cur = cur.parent
        if not cand_dir.is_dir():
            return None
        resolved_dir = cand_dir.resolve()
    except OSError:
        return None
    if resolved_dir != base_root and base_root not in resolved_dir.parents:
        return None
    return parts[1].strip(), cand_dir, resolved_dir, True
def _is_builtin_maintenance_command(
    blobs: list[str], cwd: Path | None = None, root: Path | None = None
) -> bool:
    if not blobs:
        return False
    raw_cwd = Path(cwd) if cwd is not None else Path.cwd()
    raw_root = Path(root) if root is not None else project_root(raw_cwd)
    base_cwd = raw_cwd.resolve()
    base_root = raw_root.resolve()
    expected_shrink = (base_root / "scripts" / "ci" / "hygiene_shrink.py").resolve()
    expected_bootstrap = (base_root / "installer" / "bootstrap.py").resolve()
    expected_root_bootstrap = (base_root / "bootstrap.py").resolve()
    for blob in blobs:
        if not isinstance(blob, str) or not blob.strip():
            return False
        parsed = _split_optional_cd_prefix(blob, raw_cwd, base_cwd, raw_root, base_root)
        if parsed is None:
            return False
        cmd_body, raw_eff_cwd, eff_cwd, used_cd = parsed
        try:
            raw_argv = shlex.split(cmd_body, posix=(os.name != "nt"))
        except ValueError:
            return False
        argv: list[str] = []
        for item in raw_argv:
            unq = _strip_win_flag_token(item)
            if unq is None:
                return False
            argv.append(unq)
        if len(argv) < 2:
            return False
        ok_exe, exe_name = _is_trusted_python_exe(argv[0])
        if not ok_exe:
            return False
        script_idx = 1
        if exe_name.casefold() in {"py", "py.exe"} and len(argv) >= 3 and re.fullmatch(r"-3(?:\.\d+)?", argv[1]):
            script_idx = 2
        if script_idx >= len(argv):
            return False
        script_tok = argv[script_idx]
        norm_script = script_tok.replace("\\", "/") if os.name == "nt" else script_tok
        if not script_tok or script_tok.startswith("-") or ".." in Path(norm_script).parts:
            return False
        raw_script = Path(norm_script)
        cand = raw_script if raw_script.is_absolute() else (raw_eff_cwd / raw_script)
        try:
            resolved_cand = cand.resolve()
        except OSError:
            return False
        if used_cd:
            allowed_targets = (expected_bootstrap, expected_root_bootstrap)
        else:
            allowed_targets = (expected_shrink, expected_bootstrap, expected_root_bootstrap)
        if resolved_cand not in allowed_targets:
            return False
        if resolved_cand == expected_root_bootstrap and not _is_ce_root_bootstrap_shim(resolved_cand, base_root):
            return False
        stop_dirs = {raw_cwd, raw_root, base_cwd, base_root, raw_eff_cwd, eff_cwd}
        cur = cand
        while True:
            if cur in stop_dirs:
                if cur.is_symlink():
                    return False
                break
            if cur.is_symlink():
                return False
            if cur.parent == cur:
                break
            cur = cur.parent
        idx = script_idx + 1
        if resolved_cand == expected_shrink:
            while idx < len(argv):
                tok = argv[idx]
                if tok in _MAINT_BOOL_FLAGS:
                    idx += 1
                elif tok == "--limit" and idx + 1 < len(argv) and argv[idx + 1].isascii() and argv[idx + 1].isdigit() and int(argv[idx + 1]) > 0:
                    idx += 2
                elif tok.startswith("--limit=") and tok[8:].isascii() and tok[8:].isdigit() and int(tok[8:]) > 0:
                    idx += 1
                else:
                    return False
        else:
            effective_scope: str | None = None
            scope_seen = 0
            while idx < len(argv):
                tok = argv[idx]
                if tok in _BOOTSTRAP_USER_BOOL_FLAGS:
                    idx += 1
                elif tok in _BOOTSTRAP_USER_VAL_FLAGS and idx + 1 < len(argv) and not argv[idx + 1].startswith("-"):
                    val = argv[idx + 1].strip()
                    if tok == "--scope":
                        scope_seen += 1
                        effective_scope = val.casefold()
                    elif _HOSTS_VAL_RE.fullmatch(val) is None:
                        return False
                    idx += 2
                elif "=" in tok and tok.split("=", 1)[0] in _BOOTSTRAP_USER_VAL_FLAGS:
                    k, v = tok.split("=", 1)
                    val = v.strip()
                    if k == "--scope":
                        scope_seen += 1
                        effective_scope = val.casefold()
                    elif _HOSTS_VAL_RE.fullmatch(val) is None:
                        return False
                    idx += 1
                else:
                    return False
            if scope_seen != 1 or effective_scope != "user":
                return False
    return True
def _orchestrate_script_denial(
    tool_name: str,
    tool_input: object,
    commands: tuple[str, ...],
    cwd: Path,
    *,
    session_id: str = "",
    is_subagent: bool = False,
    parent_session_id: str = "",
    now: float | None = None,
) -> str | None:
    """In orchestrate-only, a script or mkdir/printf write into the worktree names that path.
    Outside that mode the same write is allowed and logged as rung=direct.
    A write whose path is outside the worktree, including /tmp, is not a product edit.
    A delegated paid subagent inheriting an active ``rung=paid`` receipt is also allowed.
    """
    if _SHELL_TOOL.search(tool_name or "") is None:
        return None
    root = project_root(cwd)
    blobs = [item for item in commands if isinstance(item, str)]
    if isinstance(tool_input, dict):
        for key in ("command", "cmd"):
            value = tool_input.get(key)
            if isinstance(value, str) and value not in blobs:
                blobs.append(value)
    if _is_builtin_maintenance_command(blobs, cwd=cwd, root=root):
        targets = _script_targets(blobs, cwd)
        if targets:
            _log_direct(root, targets, session_id=session_id)
        return None
    targets = _script_targets(blobs, cwd)
    if not targets:
        return None
    if not _orchestrate_only(
        root, session_id=session_id, parent_session_id=parent_session_id, is_subagent=is_subagent
    ):
        _log_direct(root, targets, session_id=session_id)
        return None
    if _has_subagent_lineage(session_id, is_subagent=is_subagent, parent_session_id=parent_session_id):
        receipts = live_receipts(
            root,
            now,
            session_id=session_id,
            parent_session_id=parent_session_id,
            is_subagent=is_subagent,
        )
        if any(item.get("rung") == "paid" and validate(item) is None for item in receipts):
            return None
    return (
        "delegation ladder: orchestrate-only denies a script write to "
        + ", ".join(targets)
        + ". Hand that path to a writer (or run single-mode maintenance: "
        + "python3 tool.py delegation mode single --session-id <id>)."
    )
def _matched_writer_block(
    kind: str,
    tool_input: object,
    commands: tuple[str, ...],
    cwd: Path,
    receipts: list[dict],
    session_id: str = "",
) -> str | None:
    """Check a writer against the live receipt of its own rung."""
    rung = "paid" if kind == "host-writer" else "free"
    matches = [item for item in receipts if item.get("rung") == rung]
    if not matches:
        if kind == "host-writer":
            denied = _small_product_reviewer_denial(tool_input, cwd, session_id=session_id)
            if denied:
                return denied
            return "delegation ladder: a host writer is the paid fallback. The receipt rung is not paid."
        return "delegation ladder: a free writer needs rung=free."
    valid = [item for item in matches if validate(item) is None]
    if not valid:
        problem = validate(matches[0])
        return f"delegation ladder: receipt is not valid ({problem})."
    if kind != "free-writer":
        return None
    command_text = "\n".join(commands) or _blob(tool_input)
    failure = None
    for item in valid:
        failure = _free_problem(item, command_text)
        if failure is None:
            return None
    return failure
_MICRO_WORKER = re.compile(r"micro[-\s]?worker", re.IGNORECASE)
_WORKER_TYPE = re.compile(r"(?:^|[-_\s])worker(?:$|[-_\s])", re.IGNORECASE)
_RESEARCH_TYPE = re.compile(r"research", re.IGNORECASE)
_WORKER_ENTRY = re.compile(
    r"tool\.py\s+entry\s+--worker\b|tool\.py\s+entry\s+--role(?:=|\s+)worker\b",
    re.IGNORECASE,
)
_WORKER_ENTRY_DENIAL = (
    "delegation ladder: a micro-worker brief must load the worker entry.\n"
    "ce_load: required\n"
    "Before editing, run: python3 .chaos-engine/tool.py entry --worker"
)
def _dispatch_corpus(tool_input: object, commands: tuple[str, ...]) -> str:
    """Active command/args payload only (#1238); never read arbitrary referenced SKILL.md prose."""
    return "\n".join([_blob(tool_input), *[item for item in commands if isinstance(item, str)]])
def _micro_worker_dispatch(tool_input: object, commands: tuple[str, ...]) -> bool:
    """A scoped coder. Reviewers and researchers keep the full entry."""
    kind = _subagent_type(tool_input)
    if _REVIEW_TYPE.search(kind) or _RESEARCH_TYPE.search(kind):
        return False
    corpus = _dispatch_corpus(tool_input, commands)
    if _REVIEW_TYPE.search(corpus) and _MICRO_WORKER.search(corpus) is None and _WORKER_TYPE.search(kind) is None:
        return False
    if _RESEARCH_TYPE.search(corpus) and _MICRO_WORKER.search(corpus) is None and _WORKER_TYPE.search(kind) is None:
        return False
    if _WORKER_TYPE.search(kind) or _MICRO_WORKER.search(kind) or _MICRO_WORKER.search(corpus):
        return True
    return False
def _micro_worker_entry_denial(
    tool_input: object,
    commands: tuple[str, ...],
    cwd: Path | None = None,
) -> str | None:
    if os.environ.get("CHAOS_ENGINE_SKIP_WORKER_ENTRY") == "1":
        return None
    if not _micro_worker_dispatch(tool_input, commands):
        return None
    if _WORKER_ENTRY.search(_dispatch_corpus(tool_input, commands)):
        return None
    return _rewrite_cli_dg(_WORKER_ENTRY_DENIAL, cwd)
