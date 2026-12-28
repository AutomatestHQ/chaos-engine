from __future__ import annotations
def _find_start_paths(arguments: list[str]) -> list[str]:
    """Start paths only: stop once any find expression primary begins."""
    paths: list[str] = []
    index = 0
    while index < len(arguments):
        item = arguments[index]
        if _read_operand(item) != _unquote(item):
            index += 1
            continue
        if item in {"-H", "-L", "-P"} or (item.startswith("-O") and len(item) >= 2):
            index += 1
            continue
        if item == "-D":
            index += 2 if index + 1 < len(arguments) else 1
            continue
        if item.startswith("-") or item in {"(", ")", "!", ","}:
            break
        paths.append(item)
        index += 1
    return paths
def _shell_search_owes(project: Path, segment: str, cwd: Path | None = None) -> bool:
    head, arguments = _command_head(_tokens_no_out_redir(segment))
    if head not in _SEARCH_HEADS:
        return False
    positionals, globbed = _positionals(arguments)
    file_paths = _find_start_paths(arguments) if head == "find" else positionals[1:]
    if not file_paths:
        if cwd is not None and not exploratory_project_path(project, str(cwd)):
            return False
        return True
    resolved_paths = [_resolve_cwd_path(cwd, path) for path in file_paths]
    if any(_search_path_owes(project, path) for path in resolved_paths):
        return True
    return globbed and any(
        exploratory_project_path(project, path) and not _looks_like_file(project, path)
        for path in resolved_paths
    )
def _retrieve_attempt(segment: str) -> bool:
    """True for a retrieve invocation, not store --help."""
    if not _is_store_segment(segment):
        return False
    folded = [item.casefold() for item in _tokens(segment)]
    if any(item in {"--help", "-h", "--dry-run"} for item in folded):
        return False
    if "retrieve" in folded or any(item.endswith("retrieve.py") for item in folded):
        return True
    if "graphify" in folded and "query" in folded:
        return True
    return "mempalace" in folded and "search" in folded
def _bounded_graph_read(segment: str) -> bool:
    """Graphify query, explain, affected, path, or god-nodes. Not diagnose."""
    if not _is_store_segment(segment):
        return False
    folded = [item.casefold() for item in _tokens(segment)]
    if "graphify" not in folded:
        return False
    if any(item in {"--help", "-h", "--dry-run"} for item in folded):
        return False
    return any(item in _GRAPH_CLEAR_COMMANDS for item in folded)
def downloads_job_log(command: str) -> bool:
    """True when a command segment actually downloads a GitHub Actions job log, not a quoted search."""
    for seg in _segments(command or ""):
        head, _args = _command_head(_tokens(seg))
        bare = seg.lstrip()
        if bare.startswith("#"):
            continue
        if head in {"gh", "gh.exe", "curl", "wget"} and _JOB_LOG_DOWNLOAD.search(seg) is not None:
            return True
    return False
def _operand_has_path_chars(token: str) -> bool:
    """True when a filter operand has path characters. Sed programs are decided separately."""
    text = _read_operand(token)
    if not text or text.startswith("-"):
        return False
    return "/" in text or "." in text
def _filter_token_is_file(token: str) -> bool:
    """False for flags, sed programs, and output redirects. Those are not checkout paths."""
    text = _read_operand(token)
    if not text or text.startswith("-") or _SED_PROGRAM.match(text):
        return False
    return "/" in text or "." in text
def _segment_reads_project(project: Path, segment: str, cwd: Path | None = None, *, piped: bool = False) -> bool:
    """True when this segment opens an exploratory path inside a checkout."""
    if segment_kind(segment) != "read":
        return False
    head, arguments = _command_head(_tokens_no_out_redir(segment))
    if head in _STDIN_FILTERS:
        paths = _stdin_filter_files(head, arguments)
    elif head == "find":
        paths = _find_start_paths(arguments)
        if not paths:
            return cwd is None or exploratory_project_path(project, str(cwd))
    elif head in _SEARCH_HEADS:
        paths = _positionals(arguments)[0][1:]
        if not paths:
            return False if piped else (cwd is None or exploratory_project_path(project, str(cwd)))
    elif head in _PY or not head:
        paths = _shell_read_paths(segment)
    else:
        paths = _paths_in_segment(segment)
    return any(exploratory_project_path(project, _resolve_cwd_path(cwd, path)) for path in paths)
def _strip_py_heredoc_bodies(command: str) -> str:
    """Drop each python-stdin heredoc body. The shell around the opener stays.
    Bash starts the body on the next line. Text after the delimiter on the
    opener line, such as ``&& cat``, is shell and stays. The closer is a line
    that is only the delimiter. Without a closer, lines after the opener are
    the body and are not split into shell segments.
    """
    text = command or ""
    pieces: list[str] = []
    cursor = 0
    while True:
        match = _PY_HEREDOC.search(text, cursor)
        if not match:
            pieces.append(text[cursor:])
            break
        delim = _HEREDOC_DELIM.match(text, match.end())
        if not delim:
            pieces.append(text[cursor:])
            break
        delimiter = next(group for group in delim.groups() if group)
        line_end = text.find("\n", delim.end())
        if line_end == -1:
            pieces.append(text[cursor:])
            break
        pieces.append(text[cursor:line_end + 1])
        body_start = line_end + 1
        closer = re.search(rf"(?m)^[ \t]*{re.escape(delimiter)}[ \t]*$", text[body_start:])
        if not closer:
            break
        cursor = body_start + closer.end()
    return "".join(pieces)
_SHELL_NUDGE = (
    " (re-run if needed—your next command will pass through)."
)
def _session_allows_read(
    project: Path,
    session_id: str | None,
    *,
    is_subagent: bool = False,
    parent_session_id: str | None = None,
) -> bool:
    """True after this session retrieved, or after the one soft shell nudge."""
    row = (
        _resolve_session_row(
            project, session_id, is_subagent=is_subagent, parent_session_id=parent_session_id
        )
        or {}
    )
    return bool(row.get("retrieved") or row.get("nudgeShown"))
def _shell_nudge(
    project: Path,
    session_id: str | None,
    *,
    is_subagent: bool = False,
    parent_session_id: str | None = None,
) -> str | None:
    if _session_allows_read(
        project, session_id, is_subagent=is_subagent, parent_session_id=parent_session_id
    ):
        return None
    _mark_session(project, session_id, owe=True, nudge_shown=True)
    return _rewrite_cli_rj(BLOCK_REASON + _SHELL_NUDGE, project)
def _safe_cd_target(segment: list[str]) -> str | None:
    """Return the directory argument if *segment* is a safe cd/chdir/pushd/Set-Location, else None."""
    if not segment:
        return None
    cmd = segment[0].strip("\"'").casefold()
    target = ""
    if cmd in {"cd", "chdir", "pushd"}:
        if len(segment) == 2 and segment[1] != "-":
            target = segment[1]
        elif len(segment) == 3 and (
            (segment[1].casefold() == "/d" and cmd in {"cd", "chdir"})
            or (segment[1] in {"--", "-P", "-L"} and cmd == "cd" and segment[2] != "-")
        ):
            target = segment[2]
        else:
            return None
    elif cmd == "set-location":
        if len(segment) == 2:
            target = segment[1]
        elif len(segment) == 3 and segment[1].casefold() == "-path":
            target = segment[2]
        else:
            return None
    else:
        return None
    if not target or target.startswith("~") or any(ch in target for ch in ("$", "`", "(", ")", ">", "<")):
        return None
    return target
def _resolve_cd_dir(effective_cwd: Path, target: str) -> Path:
    normalized = target.replace("\\", "/") if os.name != "nt" else target
    candidate = Path(normalized)
    joined = candidate if candidate.is_absolute() else (effective_cwd / candidate)
    try:
        return joined.resolve()
    except OSError:
        return Path(os.path.abspath(str(joined)))
def _update_effective_cwd(project: Path, effective_cwd: Path, dir_stack: list[Path], segment: str) -> Path:
    head, arguments = _command_head(_tokens_no_out_redir(segment))
    if head in {"cd", "chdir", "pushd", "set-location"}:
        target = _safe_cd_target([head, *arguments])
        if target is None:
            dir_stack.clear()
            return project
        if head == "pushd":
            dir_stack.append(effective_cwd)
        return _resolve_cd_dir(effective_cwd, target)
    if head == "popd":
        return dir_stack.pop() if dir_stack else project
    return effective_cwd
_DATA_HEREDOC = _LazyPattern(r"^(?:\s*[^#\n]*?(?:&&|\|\||[;|(])\s*|\s*)(?:cat|tee)\b[^\n#]*?(<<-?)\s*(?:'([^'\n]+)'|\"([^\"\n]+)\"|\\([A-Za-z_]\w*)|([A-Za-z_]\w*))")
_ANY_HEREDOC = _LazyPattern(r"(<<-?)\s*(?:'([^'\n]+)'|\"([^\"\n]+)\"|\\([A-Za-z_]\w*)|([A-Za-z_]\w*))")
def _extract_subst_commands(body: str) -> list[str] | None:
 """Extract balanced $(...) and `...` commands from *body*, or None if unbalanced (fail-closed)."""
 found: list[str] = []
 n, i = len(body), 0
 while i < n:
  ch = body[i]
  if ch == "\\" and i + 1 < n: i += 2; continue
  if body.startswith("$(", i):
   start, depth, q, j = i + 2, 1, "", i + 2
   while j < n and depth > 0:
    c = body[j]
    if q == "'":
     if c == "'": q = ""
    elif q == '"':
     if c == "\\" and j + 1 < n: j += 2; continue
     if c == '"': q = ""
    else:
     if c == "\\" and j + 1 < n: j += 2; continue
     if c in {"'", '"'}: q = c
     elif c == "(": depth += 1
     elif c == ")": depth -= 1
    j += 1
   if depth != 0: return None
   inner = body[start:j - 1].strip()
   if inner:
    found.append(inner)
    nested = _extract_subst_commands(inner)
    if nested is None: return None
    found.extend(nested)
   i = j; continue
  if ch == "`":
   start, j = i + 1, i + 1
   while j < n:
    if body[j] == "\\" and j + 1 < n: j += 2; continue
    if body[j] == "`": break
    j += 1
   if j >= n: return None
   inner = body[start:j].strip()
   if inner: found.append(inner)
   i = j + 1; continue
  i += 1
 return found
def _advance_quote_state(line: str, quote: str) -> str:
 i, n = 0, len(line)
 while i < n:
  c = line[i]
  if quote == "'":
   if c == "'": quote = ""
  elif quote == '"':
   if c == "\\" and i + 1 < n: i += 2; continue
   if c == '"': quote = ""
  else:
   if c == "#": break
   if c == "\\" and i + 1 < n: i += 2; continue
   if c in {"'", '"'}: quote = c
  i += 1
 return quote
def _strip_data_heredoc_bodies(command: str) -> str:
 """Strip inert stdin heredoc bodies for unquoted cat/tee openers; fail closed on outer quotes/heredocs or unbalanced expansion (#1394)."""
 text = command or ""
 if "<<" not in text: return text
 lines = text.splitlines(keepends=True)
 out: list[str] = []
 i, quote, outer_delim, outer_tabs, outer_quoted = 0, "", "", False, False
 while i < len(lines):
  ln = lines[i]
  if outer_delim:
   out.append(ln)
   cand = ln.rstrip("\r\n")
   if (cand.lstrip("\t") if outer_tabs else cand) == outer_delim: outer_delim = ""
   elif not outer_quoted and ("$(" in ln or "`" in ln):
    for inner in (_extract_subst_commands(ln) or ()): out.append(inner + "\n")
   i += 1; continue
  if quote:
   out.append(ln); quote = _advance_quote_state(ln, quote); i += 1; continue
  stripped = ln.lstrip()
  if not stripped or stripped.startswith("#") or "<<" not in ln:
   out.append(ln); quote = _advance_quote_state(ln, ""); i += 1; continue
  m = _DATA_HEREDOC.match(ln)
  if m and _advance_quote_state(ln[:m.start(1)], "") == "":
   strip_tabs = (m.group(1) == "<<-")
   quoted_delim = any(m.group(g) for g in (2, 3, 4))
   delim = next(g for g in (m.group(2), m.group(3), m.group(4), m.group(5)) if g)
   close_idx = -1
   for j in range(i + 1, len(lines)):
    cand = lines[j].rstrip("\r\n")
    if (cand.lstrip("\t") if strip_tabs else cand) == delim: close_idx = j; break
   if close_idx == -1: return text
   body = "".join(lines[i + 1:close_idx])
   if not quoted_delim and ("$(" in body or "`" in body):
    subs = _extract_subst_commands(body)
    if subs is None: return text
    out.append(ln)
    for inner in subs: out.append(inner + "\n")
   else:
    out.append(ln)
   quote = _advance_quote_state(ln, "")
   i = close_idx + 1; continue
  if (am := _ANY_HEREDOC.search(ln)) and _advance_quote_state(ln[:am.start(1)], "") == "":
   outer_tabs = (am.group(1) == "<<-")
   outer_quoted = any(am.group(g) for g in (2, 3, 4))
   outer_delim = next(g for g in (am.group(2), am.group(3), am.group(4), am.group(5)) if g)
  out.append(ln)
  quote = _advance_quote_state(ln, "")
  i += 1
 return "".join(out)
def _shell_block(
    project: Path,
    commands: tuple[str, ...],
    session_id: str | None = None,
    *,
    is_subagent: bool = False,
    parent_session_id: str | None = None,
) -> str | None:
    for command in commands:
        if downloads_job_log(command):
            effective_cwd = project
            dir_stack: list[Path] = []
            for statement, _seq_op in _segments_with_separators(command):
                pipe_parts = _pipeline_parts(statement)
                for index, segment in enumerate(pipe_parts):
                    if _retrieve_attempt(segment):
                        _mark_awaiting_receipt(project, session_id)
                    if _bounded_graph_read(segment):
                        _mark_session(project, session_id, retrieved=True)
                    if _segment_reads_project(project, segment, effective_cwd, piped=(index > 0)):
                        reason = _shell_nudge(
                            project,
                            session_id,
                            is_subagent=is_subagent,
                            parent_session_id=parent_session_id,
                        )
                        if reason:
                            return reason
                if len(pipe_parts) == 1:
                    effective_cwd = _update_effective_cwd(project, effective_cwd, dir_stack, pipe_parts[0])
            continue
        if _PY_HEREDOC.search(command or ""):
            heredoc_paths = _shell_read_paths(command)
            cheap = _cheap_named_files(project, heredoc_paths) and "file://" not in command.casefold()
            if not cheap and _ungated(project, heredoc_paths):
                reason = _shell_nudge(
                    project,
                    session_id,
                    is_subagent=is_subagent,
                    parent_session_id=parent_session_id,
                )
                if reason:
                    return reason
            command = _strip_py_heredoc_bodies(command)
        if "<<" in (command or ""):
            command = _strip_data_heredoc_bodies(command)
        effective_cwd = project
        dir_stack: list[Path] = []
        for statement, seq_op in _segments_with_separators(command):
            if (
                seq_op not in {"", "&&", ";", "\n"}
                or statement.lstrip().startswith(("(", "{"))
                or "$(" in statement
                or "`" in statement
            ):
                effective_cwd = project
                dir_stack.clear()
            pipe_parts = [piece.strip() for piece in re.split(r"(?<!\|)\|(?!\|)", statement) if piece.strip()]
            for index, segment in enumerate(pipe_parts):
                if _retrieve_attempt(segment):
                    _mark_awaiting_receipt(project, session_id)
                if _bounded_graph_read(segment):
                    _mark_session(project, session_id, retrieved=True)
                if segment_kind(segment) != "read":
                    continue
                head, arguments = _command_head(_tokens_no_out_redir(segment))
                if head in _SEARCH_HEADS:
                    if _FIND_OPEN.search(segment) and _read_segment_block(project, segment, cwd=effective_cwd):
                        reason = _shell_nudge(
                            project,
                            session_id,
                            is_subagent=is_subagent,
                            parent_session_id=parent_session_id,
                        )
                        if reason:
                            return reason
                    file_paths = _find_start_paths(arguments) if head == "find" else _positionals(arguments)[0][1:]
                    if index > 0 and not file_paths:
                        continue
                    if _shell_search_owes(project, segment, cwd=effective_cwd) and not _index_allows_without_retrieve(
                        project, _paths_in_segment(segment), cwd=effective_cwd
                    ):
                        _mark_session(project, session_id, owe=True)
                        positionals, _globbed = _positionals(arguments)
                        term = positionals[0] if positionals else "query"
                        redirect = broad_grep_redirect(
                            project,
                            session_id,
                            term,
                            is_subagent=is_subagent,
                            parent_session_id=parent_session_id,
                        )
                        if redirect:
                            return redirect
                    continue
                if _read_segment_block(project, segment, cwd=effective_cwd):
                    reason = _shell_nudge(
                        project,
                        session_id,
                        is_subagent=is_subagent,
                        parent_session_id=parent_session_id,
                    )
                    if reason:
                        return reason
            if len(pipe_parts) == 1:
                effective_cwd = _update_effective_cwd(project, effective_cwd, dir_stack, pipe_parts[0])
    return None
def _payload_api():
    cached = getattr(_payload_api, "module", None)
    if cached is not None:
        return cached
    loaded = sys.modules.get("chaos_engine_kernel")
    if loaded is not None and hasattr(loaded, "extract_file_payload"):
        _payload_api.module = loaded
        return loaded
    path = Path(__file__).resolve().parent / "kernel.py"
    module = _ce_load_module("chaos_engine_kernel_payload", path, cache=True)
    _payload_api.module = module
    return module
def _input_paths(tool_input: dict) -> list[str]:
    if not isinstance(tool_input, dict):
        return []
    payload = _payload_api().extract_file_payload("", tool_input)
    paths: list[str] = []
    if isinstance(payload.path, str) and payload.path.strip():
        paths.append(payload.path.strip())
    directory = tool_input.get("target_directory")
    if isinstance(directory, str) and directory.strip():
        folded = directory.strip()
        if folded not in paths:
            paths.append(folded)
    return paths
EDIT_TOOLS = frozenset({
    "Write",
    "Edit",
    "apply_patch",
    "NotebookEdit",
    "write",
    "edit",
    "patch",
})
_PREVENTIVE_EVENTS = frozenset({
    "PreToolUse",
    "PreSkillShellCommand",
    "UserPromptExpansion",
})
def _impact_edit(tool_name: str, tool_input: dict | None) -> bool:
    if tool_name in EDIT_TOOLS:
        return True
    payload = _payload_api().extract_file_payload(
        tool_name, tool_input if isinstance(tool_input, dict) else None
    )
    return payload.kind in {"write", "edit", "patch"}
IMPACT_EDIT_BLOCK = (
    "Impact receipt missing for this task area. "
    "Run `python3 .chaos-engine/tool.py retrieve --store graphify \"impact of this edit\"` "
    "and record `retrieve: used` or `retrieve: skipped(<reason>)` before the first edit."
)
STALE_EDIT_BLOCK = (
    "refresh first. The retrieve receipt does not cite this path or its index is stale. "
    "Run `python3 .chaos-engine/tool.py retrieve --store graphify \"impact of this edit\"`."
)
INSTRUCTION_ONLY_HOSTS: tuple[str, ...] = ("grok-bot", "independent-bot", "openbot")
def _outside_project_edit(project: Path, tool_input: dict | None) -> bool:
    """True when at least one path is edited and every path resolves outside *project*."""
    paths = _input_paths(tool_input or {})
    if not paths:
        return False
    try:
        root = Path(project).resolve()
    except OSError:
        return False
    for raw in paths:
        expanded = _expand_local_path(raw)
        if _is_external_memory_path(project, expanded):
            continue
        if _is_windows_drive_path(expanded) and os.name != "nt":
            proj_str = str(project).replace("\\", "/")
            if not _is_windows_drive_path(proj_str):
                continue
            lnorm = _norm_win_path(expanded).casefold().rstrip("/")
            pnorm = _norm_win_path(proj_str).casefold().rstrip("/")
            if lnorm == pnorm or lnorm.startswith(pnorm + "/"):
                return False
            continue
        candidate = Path(expanded)
        if not candidate.is_absolute():
            candidate = root / candidate
        try:
            resolved = candidate.resolve()
        except OSError:
            return False
        if resolved == root or root in resolved.parents:
            return False
    return True
def _scratch_edit(project: Path, tool_input: dict | None) -> bool:
    """True when every edited path is outside the repo and inside a scratch or brain artifact dir."""
    paths = _input_paths(tool_input or {})
    if not paths:
        return False
    bases: list[Path] = []
    for env_key in ("CHAOS_SESSION_WORKTREE", "CHAOS_ENGINE_SCRATCH_DIR", "TMPDIR", "TEMP", "TMP"):
        env_val = os.environ.get(env_key, "").strip()
        if env_val:
            bases.append(Path(env_val))
    bases.append(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "Temp" if os.name == "nt" else Path("/tmp"))
    cache_bases: list[Path] = []
    xdg_cache = os.environ.get("XDG_CACHE_HOME", "").strip()
    if xdg_cache and (xp := Path(xdg_cache).expanduser()).is_absolute():
        cache_bases.append(xp)
    home = _ce_safe_home()
    if home is not None:
        cache_bases.append(home / ".cache")
        for rel_brain in ((".gemini", "antigravity-cli", "brain"), (".gemini", "antigravity", "brain")):
            bases.append(home.joinpath(*rel_brain))
    try:
        root = Path(project).resolve()
    except OSError:
        return False
    resolved_bases, resolved_cache = [], []
    for base in bases:
        try:
            resolved_bases.append(base.resolve())
        except OSError:
            continue
    for base in cache_bases:
        try:
            resolved_cache.append(base.resolve())
        except OSError:
            continue
    root_is_repo = any((p / ".git").exists() for p in (root, *root.parents))
    for raw in paths:
        candidate = Path(raw).expanduser()
        if not candidate.is_absolute():
            candidate = root / candidate
        try:
            candidate = candidate.resolve()
        except OSError:
            return False
        parts_low = [part.casefold() for part in candidate.parts]
        if ".gemini" in parts_low and "brain" in parts_low:
            continue
        cache_hit = next((cb for cb in resolved_cache if candidate == cb or cb in candidate.parents), None)
        if cache_hit is not None:
            git_under_cache = any((p / ".git").exists() for p in candidate.parents if cache_hit in p.parents)
            if not git_under_cache and not (root_is_repo and (candidate == root or root in candidate.parents)):
                continue
        if candidate == root or root in candidate.parents:
            return False
        if not any(candidate == base or base in candidate.parents for base in resolved_bases):
            return False
    return True
_EXPLICIT_STALE = _LazyPattern(
    r"""(?i)(?:"status"\s*:\s*"stale"|'status'\s*:\s*'stale'|freshness\s*[:=]\s*['\"]?stale\b)"""
)
def _explicit_stale(text: str) -> bool:
    """True only for a freshness status marker, not the bare word stale."""
    return _EXPLICIT_STALE.search(text or "") is not None
def _json_span(text: str, start: int) -> str | None:
    """One JSON value starting at ``[`` or ``{``, with strings left intact."""
    if start >= len(text) or text[start] not in "[{":
        return None
    depth = 0
    quote = False
    escape = False
    for index in range(start, len(text)):
        char = text[index]
        if quote:
            if escape:
                escape = False
            elif char == "\\":
                escape = True
            elif char == '"':
                quote = False
            continue
        if char == '"':
            quote = True
            continue
        if char in "[{":
            depth += 1
        elif char in "]}":
            depth -= 1
            if depth == 0:
                return text[start : index + 1]
    return None
def _listed_hits(text: str) -> tuple[bool, list[str] | None]:
    """(listed, paths). paths is None when a hits value is present but unparsable."""
    match = re.search(r"""(?i)["']hits["']\s*:\s*""", text or "")
    if match is None:
        return False, None
    tail = (text or "")[match.end() :]
    start = match.end() + len(tail) - len(tail.lstrip())
    raw = _json_span(text or "", start)
    if raw is None or not raw.startswith("["):
        return True, None
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return True, None
    if not isinstance(payload, list):
        return True, None
    paths: list[str] = []
    for item in payload:
        if isinstance(item, str) and item.strip():
            paths.append(item.strip())
        elif isinstance(item, dict):
            value = item.get("path") or item.get("file")
            if isinstance(value, str) and value.strip():
                paths.append(value.strip())
    return True, paths
def _path_cited(paths: list[str], listed: list[str]) -> bool:
    hits = [item.replace("\\", "/") for item in listed]
    for path in paths:
        folded = path.replace("\\", "/")
        if any(folded == hit or folded.endswith("/" + hit) or hit.endswith("/" + folded) for hit in hits):
            return True
    return False
def _needs_refresh(text: str, tool_input: dict | None) -> bool:
    """Stale freshness, an unparsable hits list, or listed hits that miss the path."""
    if _explicit_stale(text):
        return True
    listed, paths = _listed_hits(text)
    if not listed or not paths:
        return paths is None and listed
    targets = _input_paths(tool_input or {})
    if not targets:
        return False
    return not _path_cited(targets, paths)
def _receipt_covers(text: str, tool_input: dict | None) -> bool:
    """A bare ``retrieve: used`` counts. A stale index, or listed hits that miss the path, do not."""
    if _needs_refresh(text, tool_input):
        return False
    field = retrieve_receipt_field(text) or ""
    if field.startswith("skipped(") or field == "used":
        return True
    return False
def _git_lines(project: Path, *args: str) -> list[str]:
    try:
        completed = subprocess.run(  # nosec B603 - fixed git argv, no shell.
            ["git", "-C", str(project), "-c", "core.quotepath=false", *args],
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    if completed.returncode != 0:
        return []
    return [line.strip() for line in completed.stdout.splitlines() if line.strip()]
def _cross_repo_mutated(repo: Path) -> bool:
    """True when *repo* has working-tree/staged edits outside `.chaos-engine-state/` (#1371)."""
    if not (Path(repo) / ".git").exists():
        return False
    try:
        proc = subprocess.run(  # nosec B603
            ["git", "-C", str(repo), "-c", "core.quotepath=false", "status", "--porcelain", "--untracked-files=all"],
            capture_output=True, text=True, check=False, timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return True
    if proc.returncode != 0:
        return True
    for raw in proc.stdout.splitlines():
        if len(raw) < 4:
            continue
        for side in raw[3:].split(" -> "):
            rel = side.strip().strip('"').replace("\\", "/")
            while rel.startswith("./"):
                rel = rel[2:]
            if rel and rel != ".chaos-engine-state" and not rel.startswith(".chaos-engine-state/"):
                return True
    return False
def branch_delta_paths(project: Path) -> set[str]:
    """Paths in the worktree, the index, or the branch delta against a base."""
    found = set(_git_lines(project, "diff", "--name-only"))
    found.update(_git_lines(project, "diff", "--name-only", "--cached"))
    base = ""
    for candidate in ("origin/HEAD", "main", "master"):
        lines = _git_lines(project, "merge-base", "HEAD", candidate)
        if lines:
            base = lines[0]
            break
    if base:
        found.update(_git_lines(project, "diff", "--name-only", f"{base}...HEAD"))
    return {_norm(item) for item in found}
def _is_standalone_nonrepo_dir(project: Path) -> bool:
    """True when *project* has neither git nor ChaosEngine overlay/index (e.g. artifact dir)."""
    try:
        resolved = Path(project).resolve()
    except OSError:
        return False
    if (
        (resolved / ".git").exists()
        or (resolved / ".chaos-engine").is_dir()
        or (resolved / "installer" / "install.py").is_file()
        or (resolved / "harness" / "tool.py").is_file()
    ):
        return False
    return project_index_state(resolved) != "ok"
def _session_has_impact_receipt(
    project: Path,
    session_id: str | None,
    tool_input: dict | None,
    *,
    is_subagent: bool = False,
    parent_session_id: str | None = None,
) -> bool:
    sink = _workspace_state_rj(project) / "research-receipt.md"
    try:
        text = sink.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        text = ""
    if _receipt_covers(text, tool_input):
        return True
    row = _resolve_session_row(
        project,
        session_id,
        is_subagent=is_subagent,
        parent_session_id=parent_session_id,
    )
    return isinstance(row, dict) and bool(row.get("retrieved")) and not _explicit_stale(text)
def _with_repo_flag(reason: str, project: Path, workspace_root: Path | None) -> str:
    if workspace_root is None:
        return reason
    try:
        resolved_project = Path(project).resolve()
        if resolved_project == Path(workspace_root).resolve():
            return reason
    except OSError:
        return reason
    try:
        from runtime import user_paths as _up_rj
        if _up_rj.is_user_payload_root(resolved_project):
            return reason
    except Exception:
        if (
            resolved_project.name not in {".chaos-engine", "harness"}
            and resolved_project.parent.name == "payload"
            and (resolved_project / "tool.py").is_file()
            and (resolved_project / "install.py").is_file()
        ):
            return reason
    return re.sub(
        r"(retrieve\s+--store\s+graphify)",
        lambda match: f"{match.group(1)} --repo {resolved_project}",
        reason,
        count=1,
    )
def impact_edit_block_reason(
    *,
    project: Path,
    event_name: str,
    tool_name: str,
    session_id: str | None = None,
    tool_input: dict | None = None,
    workspace_root: Path | None = None,
    is_subagent: bool = False,
    parent_session_id: str | None = None,
) -> str | None:
    """Deny the first edit until this session has an impact receipt.
    ``retrieved: True`` counts, as does a research-receipt line
    ``retrieve: used`` or ``retrieve: skipped(<reason>)``. A used receipt whose
    freshness is stale, or whose listed hits miss this path, still says
    refresh first. Reads do not deny. A write under the declared scratch
    directory needs no receipt.
    """
    if event_name not in _PREVENTIVE_EVENTS or not _impact_edit(tool_name, tool_input):
        return None
    if _scratch_edit(project, tool_input) or _outside_project_edit(project, tool_input):
        return None
    sink = _workspace_state_rj(project) / "research-receipt.md"
    try:
        text = sink.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        text = ""
    if _receipt_covers(text, tool_input):
        return None
    row = _resolve_session_row(
        project,
        session_id,
        is_subagent=is_subagent,
        parent_session_id=parent_session_id,
    )
    if isinstance(row, dict) and row.get("retrieved") and not _explicit_stale(text):
        return None
    if workspace_root is not None and _is_standalone_nonrepo_dir(project):
        if _session_has_impact_receipt(
            workspace_root,
            session_id,
            tool_input,
            is_subagent=is_subagent,
            parent_session_id=parent_session_id,
        ):
            return None
    edited = [
        _norm(_project_relative(project, item))
        for item in _input_paths(tool_input or {})
    ]
    edited = [item for item in edited if item]
    if not _explicit_stale(text) and edited and all(item in branch_delta_paths(project) for item in edited):
        _mark_session(project, session_id, retrieved=True)
        return None
    targets = edited or [item for item in _input_paths(tool_input or {}) if item]
    suffix = f" (target: {', '.join(targets[:3])})" if targets else ""
    if _needs_refresh(text, tool_input):
        return _with_repo_flag(_rewrite_cli_rj(STALE_EDIT_BLOCK, project), project, workspace_root) + suffix
    return _with_repo_flag(_rewrite_cli_rj(IMPACT_EDIT_BLOCK, project), project, workspace_root) + suffix
def record_instruction_only_impact_line(project: Path, host: str, status: str = "used") -> str:
    """Record the same ``retrieve:`` line. Does not install a receipt shim."""
    chosen = str(host or "").strip().casefold()
    if chosen not in INSTRUCTION_ONLY_HOSTS:
        raise ValueError(f"not an instruction-only host: {host}")
    if status == "used":
        line = "retrieve: used"
    else:
        reason = status.strip() or "no-hits"
        line = f"retrieve: skipped({reason})"
    sink = _workspace_state_rj(project) / "research-receipt.md"
    sink.parent.mkdir(parents=True, exist_ok=True)
    try:
        existing = sink.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        existing = "# Research receipt\n\n"
    if re.search(r"(?m)^retrieve:", existing):
        existing = re.sub(r"(?m)^retrieve:.*$", line, existing, count=1)
    else:
        existing = existing.rstrip() + "\n" + line + "\n"
    sink.write_text(existing, encoding="utf-8")
    return line
def _search_term(tool_input: dict) -> str:
    if not isinstance(tool_input, dict):
        return "query"
    for key in ("pattern", "query", "glob", "glob_pattern"):
        value = tool_input.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip().replace('"', "")[:80]
    return "query"
def broad_grep_redirect(
    project: Path,
    session_id: str | None,
    term: str,
    *,
    is_subagent: bool = False,
    parent_session_id: str | None = None,
) -> str | None:
    """One soft redirect for the first broad search. The retry is allowed."""
    row = (
        _resolve_session_row(
            project, session_id, is_subagent=is_subagent, parent_session_id=parent_session_id
        )
        or {}
    )
    if not isinstance(row, dict):
        row = {}
    if row.get("retrieved") or row.get("nudgeShown"):
        return None
    if project_index_state(project) != "ok":
        return None
    _mark_session(project, session_id, owe=True, nudge_shown=True)
    safe = str(term or "query").replace('"', "")[:80] or "query"
    return _rewrite_cli_rj(
        "Brain index is ready. Run one bounded query before broad grep: "
        f'python3 .chaos-engine/tool.py retrieve "{safe}" '
        "(re-run your search if the index misses—your next search will pass through).",
        project,
    )
def file_read_block_reason(
    *,
    project: Path,
    event_name: str,
    tool_name: str,
    tool_input: dict,
    commands: tuple[str, ...],
    session_id: str | None = None,
    is_subagent: bool = False,
    parent_session_id: str | None = None,
) -> str | None:
    """Return a deny reason for shell opens, or None when the tool may run.
    Read, Grep, Glob, and rg/grep/find/ag/ack/fd always run. A broad search
    records retrieveOwed for this session. Callers that only understand a deny
    string get None; the stop hook reads session_retrieve_gap.
    """
    if event_name not in _PREVENTIVE_EVENTS:
        return None
    if tool_name in _READ_TOOLS:
        paths = _input_paths(tool_input)
        if _tool_search_owes(project, tool_name, tool_input) and not _index_allows_without_retrieve(
            project, paths
        ):
            _mark_session(project, session_id, owe=True)
        elif paths:
            _index_allows_without_retrieve(project, paths)
        if tool_name == "Read":
            _note_cited_paths(project, [_project_relative(project, path) for path in paths])
        if tool_name in {"Grep", "Glob"} and _tool_search_owes(project, tool_name, tool_input):
            redirect = broad_grep_redirect(
                project,
                session_id,
                _search_term(tool_input),
                is_subagent=is_subagent,
                parent_session_id=parent_session_id,
            )
            if redirect:
                return redirect
        return None
    return _shell_block(
        project,
        commands,
        session_id,
        is_subagent=is_subagent,
        parent_session_id=parent_session_id,
    )
def _scope_antigravity_env_session(sid: str) -> str:
    """Scope raw ANTIGRAVITY_CONVERSATION_ID to match PreToolUse reflection.scope_session_id (#1037)."""
    if not sid or ":agent:" in sid:
        return sid
    if not any(
        os.environ.get(k)
        for k in ("ANTIGRAVITY_SOURCE_METADATA", "ANTIGRAVITY_CONVERSATION_ID", "ANTIGRAVITY_ROOT_CONVERSATION_ID")
    ):
        return sid
    helper = Path(__file__).resolve().with_name("_prompt_and_ast.py")
    try:
        pa = _ce_load_module("_ce_prompt_and_ast_rj", helper)
        parent = pa.antigravity_parent_session_id(sid)
    except (OSError, ImportError, AttributeError):
        return sid
    if not parent or parent == sid:
        return sid
    digest = hashlib.sha256(sid.encode("utf-8")).hexdigest()[:24]
    return f"{parent}:agent:{digest}"
_WIN_DRIVE_RE = _LazyPattern(r"^[A-Za-z]:[/\\]")
_MSYS_DRIVE_RE = _LazyPattern(r"^/([A-Za-z])(/.*)?$")
_OUTPUT_REDIRECT_OP = frozenset({">", ">>", ">|", "1>", "1>>", "1>|", "2>", "2>>", "2>|", "&>", "&>>"})
def _tokens_no_out_redir(segment: str) -> list[str]:
 """Tokenize *segment*, dropping ONLY unquoted shell output-redirect operators and their target."""
 import shlex
 try:
  raw = shlex.split(segment, posix=False)
 except ValueError:
  return _tokens(segment)
 out: list[str] = []
 i = 0
 while i < len(raw):
  if raw[i] in _OUTPUT_REDIRECT_OP:
   i += 2; continue
  try:
   parsed = shlex.split(raw[i], posix=True)
   out.extend(parsed if parsed else [_unquote(raw[i])])
  except ValueError:
   out.append(_unquote(raw[i]))
  i += 1
 return out
def _norm_win_path(text: str) -> str:
 import posixpath
 clean = text.replace("\\", "/")
 if len(clean) >= 2 and clean[1] == ":":
  return clean[:2] + posixpath.normpath("/" + clean[2:].lstrip("/"))
 return posixpath.normpath(clean)
def _expand_local_path(raw: str) -> str:
 text = _unquote(raw)
 if not text: return ""
 if text == "~" or text.startswith(("~/", "~\\")):
  home = _ce_safe_home()
  text = (str(home) + text[1:]) if home is not None else os.path.expanduser(text)
 elif text in {"$HOME", "${HOME}"} or text.startswith(("$HOME/", "$HOME\\", "${HOME}/", "${HOME}\\")):
  home = _ce_safe_home()
  if home is not None: text = str(home) + text[len("${HOME}" if text.startswith("${HOME}") else "$HOME"):]
 if os.name == "nt" and (m := _MSYS_DRIVE_RE.match(text)):
  text = f"{m.group(1).upper()}:{m.group(2) or '/'}"
 return text
def _is_windows_drive_path(text: str) -> bool:
 return bool(_WIN_DRIVE_RE.match(text or ""))
def _has_repo_ancestor(root: Path, home: Path | None) -> bool:
 h_res = None
 if home is not None:
  try: h_res = home.resolve()
  except OSError: h_res = None
 for anc in (root, *root.parents):
  if h_res is not None and anc == h_res:
   break
  try:
   if (anc / ".git").exists() or (anc / ".chaos-engine" / "install.py").is_file() or (anc / "installer" / "install.py").is_file():
    return True
  except OSError:
   return True
 return False
def _is_external_memory_path(project: Path, raw: str) -> bool:
 text = _expand_local_path(_file_url_path(_unquote(raw)) or raw)
 if not text: return False
 is_win = _is_windows_drive_path(text)
 if not is_win and not Path(text).is_absolute(): return False
 if is_win and os.name != "nt":
  norm_w = _norm_win_path(text)
  proj_s = str(project).replace("\\", "/")
  if _is_windows_drive_path(proj_s):
   ln, pn = norm_w.casefold().rstrip("/"), _norm_win_path(proj_s).casefold().rstrip("/")
   if ln == pn or ln.startswith(pn + "/") or pn.startswith(ln + "/"): return False
  parts_low = [p.casefold() for p in norm_w.split("/") if p]
  if ".claude" in parts_low:
   tail = parts_low[parts_low.index(".claude") + 1:]
   if tail[:1] == ["memory"] or (len(tail) >= 3 and tail[0] == "projects" and tail[2] == "memory"): return True
  return False
 try:
  cand, root = Path(text).resolve(), Path(project).resolve()
 except OSError:
  return False
 if cand in root.parents:
  return False
 parts_low = [p.casefold() for p in cand.parts]
 if ".claude" in parts_low:
  tail = parts_low[parts_low.index(".claude") + 1:]
  if tail[:1] == ["memory"] or (len(tail) >= 3 and tail[0] == "projects" and tail[2] == "memory"):
   if cand == root or root in cand.parents:
    home = _ce_safe_home()
    if _has_repo_ancestor(root, home): return False
   return True
 for env_key in ("CHAOS_ENGINE_MEMORY_DIR", "CLAUDE_MEMORY_DIR"):
  env_dir = os.environ.get(env_key, "").strip()
  if not env_dir: continue
  try:
   mem_root = Path(_expand_local_path(env_dir)).resolve()
   if not mem_root.is_absolute(): continue
   if root == mem_root or mem_root in root.parents or root in mem_root.parents: continue
   if (cand == mem_root or mem_root in cand.parents) and not (cand == root or root in cand.parents or cand in root.parents):
    return True
  except OSError:
   continue
 return False
def _exploratory_project_path_impl(project: Path, raw: str) -> bool:
 text = _unquote(raw)
 if not text or ("://" in text and _file_url_path(text) is None): return False
 local = _expand_local_path(_file_url_path(text) or text)
 if not local or _is_external_memory_path(project, local): return False
 if _is_windows_drive_path(local) and os.name != "nt":
  ps = str(project).replace("\\", "/")
  if not _is_windows_drive_path(ps): return False
  ln, pn = _norm_win_path(local).casefold().rstrip("/"), _norm_win_path(ps).casefold().rstrip("/")
  return ln == pn or ln.startswith(pn + "/") or pn.startswith(ln + "/")
 if not Path(local).is_absolute(): return True
 resolved = _resolved_absolute(local)
 if resolved is None: return True
 try: root = Path(project).resolve()
 except OSError: return True
 return resolved == root or root in resolved.parents or resolved in root.parents
