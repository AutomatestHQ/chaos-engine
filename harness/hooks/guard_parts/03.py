from __future__ import annotations
_PS_DELETE_CMDS = frozenset({"remove-item", "del", "ri"})


def _powershell_words(text: str) -> list[list[str]]:
    """Statements of a PowerShell snippet. Backslashes stay; a colon value is one token."""
    try:
        raw = shlex.split(text, posix=False)
    except ValueError:
        raw = text.split()
    statements: list[list[str]] = [[]]
    for word in raw:
        pieces = word.split(";")
        for index, piece in enumerate(pieces):
            if index:
                statements.append([])
            cleaned = piece.strip("'\"")
            if cleaned:
                statements[-1].append(cleaned)
    return [item for item in statements if item]


def _powershell_cmdlet(token: str) -> str:
    return token.replace("/", "\\").rsplit("\\", 1)[-1].casefold()


def _powershell_delete_path(token: str) -> str:
    text = token
    while text.startswith(".\\") or text.startswith("./"):
        text = text[2:]
    return text


def _powershell_delete_forms(text: str) -> list[str]:
    """Rewrite a PowerShell delete so the shell delete check can see it.

    Remove-Item and del are not POSIX delete heads. -Recurse is not required.
    A leading ``&``, a statement after ``;``, and a module-qualified cmdlet are
    still Remove-Item. ``-LiteralPath:only.txt`` is an operand. ``.\\only.txt``
    is ``only.txt``. A decoded Write-Output stays the original text.
    """
    body = text.strip()
    if not body:
        return []
    rewrites: list[str] = []
    for words in _powershell_words(body):
        if words and words[0] == "&":
            words = words[1:]
        if not words or _powershell_cmdlet(words[0]) not in _PS_DELETE_CMDS:
            continue
        flags: list[str] = []
        paths: list[str] = []
        for word in words[1:]:
            if word.startswith("-") and ":" in word:
                name, value = word.split(":", 1)
                flags.append(name.casefold())
                if value:
                    paths.append(_powershell_delete_path(value))
            elif word.startswith("-"):
                flags.append(word.casefold())
            elif _powershell_cmdlet(word) not in _PS_DELETE_CMDS:
                paths.append(_powershell_delete_path(word))
        if not paths:
            continue
        recursive = any(flag in {"-recurse", "-r"} or flag.startswith("-recurse") for flag in flags)
        forced = any("force" in flag or flag == "-f" for flag in flags)
        rewrite = "rm -rf " if recursive else "rm -f " if forced else "rm "
        rewrites.append(rewrite + " ".join(shlex.quote(item) for item in paths))
    if not rewrites:
        return [body]
    return [body, *rewrites]


_FAST_SKIP_READ_TOOLS = frozenset({
    "read",
    "read_file",
    "readfile",
    "view_file",
    "viewfile",
    "view_file_outline",
    "view_code_item",
    "grep",
    "grep_search",
    "glob",
    "find_by_name",
    "list_dir",
    "ls",
    "webfetch",
    "web_fetch",
    "websearch",
    "web_search",
})
_FAST_SKIP_SHELL_TOOLS = frozenset({
    "bash",
    "shell",
    "powershell",
    "exec_command",
    "execcommand",
    "run_command",
    "runcommand",
    "run_terminal_command",
    "runterminalcommand",
    "execute_command",
    "executecommand",
    "terminal",
})
_SAFE_READONLY_SHELL_CMDS = frozenset({
    "ls", "pwd", "rg", "grep", "cat", "head", "tail", "wc", "which", "true", "echo", "pytest",
})
_SAFE_READONLY_GIT_SUBCMDS = frozenset({
    "status", "diff", "log", "show", "branch", "rev-parse", "remote",
})
_SHELL_META_TOKENS = (">", "|", ";", "&", "$(", "`", "\n", "\r")
_RE_SAFE_SID = re.compile(r"[^A-Za-z0-9_.:-]")
_RE_SAFE_SESSION = re.compile(r"[^A-Za-z0-9_.-]+")
_RE_NON_ALPHA = re.compile(r"[^a-z]")
_RE_PR_NUM = re.compile(r"/pull/(\d+)")
_RE_COMMIT_SHA = re.compile(r"\[[^\]]+\s+([0-9a-f]{7,40})\]")
_RE_MEM_REDIR = re.compile(r">>?\s*[^\s;&|]*\.memory(?:/|\s|$)")
_RE_MEM_COPY = re.compile(r"\b(tee|cp|mv|install)\b(.*)$")
_RE_MEM_PATCH = re.compile(r"(?m)^(?:\*\*\* |\+\+\+ |--- |diff --git ).*\.memory/")
_DELEGATION_WRITER_OR_SUBAGENT = re.compile(
    r"^(?:task|agent|spawn_agent|spawn_subagent|invoke_subagent|collaboration\.spawn_agent)$|subagent",
    re.IGNORECASE,
)


def _shell_commands_from_input(tool_input: object, commands: tuple) -> list[str]:
    found = [item.strip() for item in commands if isinstance(item, str) and item.strip()]
    if found:
        return found
    if isinstance(tool_input, Mapping):
        for key in ("command", "cmd", "CommandLine"):
            value = tool_input.get(key)
            if isinstance(value, str) and value.strip():
                found.append(value.strip())
    return found


_SAFE_NULL_REDIRECT_RE = _LazyPattern(
    r"(?:(?:1|2|&)?>>?\s*(?:/dev/null|'/dev/null'|\"/dev/null\")|(?:1|2)?>&[12])(?=$|[\s;|&)])"
)


def _strip_safe_null_redirections(command: str) -> str:
    """Strip unquoted null-sink (/dev/null) and fd-dup (2>&1) redirections."""
    if ">" not in command:
        return command
    flags = _unquoted_shell_spans(command)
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


def _is_safe_readonly_shell_command(command: str) -> bool:
    """True only for plain read-only/test commands with zero non-null shell metacharacters."""
    if not command:
        return False
    cleaned = _strip_safe_null_redirections(command)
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


def _has_delegation_state(cwd: Path) -> bool:
    for candidate in (cwd, *cwd.parents):
        states = (candidate / ".chaos-engine-state",)
        if not (candidate / ".chaos-engine").is_dir() and not (candidate / "harness" / "tool.py").is_file():
            states = (candidate / ".chaos-engine-state", _workspace_state_g03(candidate))
        for state in states:
            if state.is_dir():
                if (
                    (state / "delegation-receipt.json").is_file()
                    or (state / "session-mode.json").is_file()
                    or (state / "diff-snapshot.json").is_file()
                ):
                    return True
                receipts_dir = state / "delegation-receipts"
                try:
                    if receipts_dir.is_dir() and any(receipts_dir.iterdir()):
                        return True
                except OSError:
                    return True
        if (candidate / ".git").exists() or (candidate / ".chaos-engine").is_dir():
            break
    return False


def _has_diff_snapshot(cwd: Path) -> bool:
    for candidate in (cwd, *cwd.parents):
        if (candidate / ".chaos-engine-state" / "diff-snapshot.json").is_file():
            return True
        if (
            not (candidate / ".chaos-engine").is_dir()
            and not (candidate / "harness" / "tool.py").is_file()
            and (_workspace_state_g03(candidate) / "diff-snapshot.json").is_file()
        ):
            return True
        if (candidate / ".git").exists() or (candidate / ".chaos-engine").is_dir():
            return False
    return False


def _delegation_module():
    module = getattr(_delegation_block, "module", None)
    if module is None and not getattr(_delegation_block, "missing", False):
        module = _load_sibling("delegation_gate")
        if module is None:
            _delegation_block.missing = True
        else:
            _delegation_block.module = module
    return module


def _delegation_block(
    event: dict,
    event_name: str,
    tool_name: str,
    tool_input: object,
    commands: tuple,
) -> str:
    """PreToolUse writer gate. One module, every hook host. Missing file fails open."""
    if not _preventive_event(event_name):
        return ""
    cwd = Path(str(event.get("cwd") or Path.cwd()))
    folded_tool = str(tool_name or "").strip().casefold()
    if folded_tool in _FAST_SKIP_READ_TOOLS and not _has_delegation_state(cwd):
        return ""
    if folded_tool in _FAST_SKIP_SHELL_TOOLS and not _has_delegation_state(cwd):
        cmds = _shell_commands_from_input(tool_input, commands)
        if cmds and all(_is_safe_readonly_shell_command(cmd) for cmd in cmds):
            return ""
    module = _delegation_module()
    if module is None:
        return ""
    if hasattr(module, "begin_diff"):
        with contextlib.suppress(Exception):
            module.begin_diff(cwd, tool_name, tool_input, commands)
    parent_sid = _event_parent_session_id(event)
    try:
        return (
            module.writer_block(
                tool_name,
                tool_input,
                commands,
                cwd,
                commit_review=False,
                is_subagent=bool(event.get("agent_id") or event.get("agentId")) or bool(event.get("subagent_id") or event.get("subagentId") or parent_sid),
                session_id=_scope_session(event),
                call_id=_tool_call_id(event),
                parent_session_id=parent_sid,
            )
            or ""
        )
    except TypeError:
        try:
            return (
                module.writer_block(
                    tool_name,
                    tool_input,
                    commands,
                    cwd,
                    commit_review=False,
                    is_subagent=bool(event.get("agent_id") or event.get("agentId")) or bool(event.get("subagent_id") or event.get("subagentId") or parent_sid),
                    session_id=_scope_session(event),
                    call_id=_tool_call_id(event),
                )
                or ""
            )
        except TypeError:
            return (
                module.writer_block(
                    tool_name,
                    tool_input,
                    commands,
                    cwd,
                    commit_review=False,
                    is_subagent=bool(event.get("agent_id") or event.get("agentId")) or bool(event.get("subagent_id") or event.get("subagentId") or parent_sid),
                )
                or ""
            )


def _delegation_commit_review(
    event: dict,
    event_name: str,
    tool_name: str,
    tool_input: object,
    commands: tuple,
) -> str:
    """Record a review round only after all downstream PreToolUse checks pass."""
    if not _preventive_event(event_name):
        return ""
    folded_tool = str(tool_name or "")
    if not _DELEGATION_WRITER_OR_SUBAGENT.search(folded_tool) and "agent" not in folded_tool.casefold():
        if isinstance(tool_input, Mapping):
            blob = json.dumps(dict(tool_input), ensure_ascii=False).casefold()
        else:
            blob = str(tool_input or "").casefold()
        if "review" not in blob and "adversarial" not in blob:
            return ""
    module = _delegation_module()
    if module is None or not hasattr(module, "record_review_round"):
        return ""
    if module.classify(tool_name, tool_input, commands) != "review":
        return ""
    cwd = Path(str(event.get("cwd") or Path.cwd()))
    call_id = _raw_tool_call_id(event)
    sid = _scope_session(event)
    try:
        return module.record_review_round(tool_input, cwd, tool_call_id=call_id, session_id=sid) or ""
    except TypeError:
        try:
            return module.record_review_round(tool_input, cwd, tool_call_id=call_id) or ""
        except TypeError:
            return module.record_review_round(tool_input, cwd) or ""


def _delegation_rollback_review(event: dict, event_name: str) -> None:
    """Roll back a committed review round on PostToolUseFailure or failed PostToolUse (#955, #973)."""
    if event_name != "PostToolUseFailure" and not (
        event_name == "PostToolUse"
        and _tool_result_failed(event_name, _tool_response_payload(event))
    ):
        return
    call_id = _raw_tool_call_id(event)
    if not call_id:
        return
    module = _delegation_module()
    if module is None or not hasattr(module, "rollback_review_round"):
        return
    cwd = Path(str(event.get("cwd") or Path.cwd()))
    sid = _scope_session(event)
    with contextlib.suppress(Exception):
        try:
            module.rollback_review_round(cwd, tool_call_id=call_id, session_id=sid)
        except TypeError:
            module.rollback_review_round(cwd, tool_call_id=call_id)


def _finish_delegation_diff(event: dict, tool_name: str, tool_input: object, commands: tuple) -> None:
    cwd = Path(str(event.get("cwd") or Path.cwd()))
    if not _has_diff_snapshot(cwd):
        return
    module = _delegation_module()
    if module is None or not hasattr(module, "finish_diff"):
        return
    with contextlib.suppress(Exception):
        try:
            module.finish_diff(cwd, tool_name, tool_input, commands, session_id=_scope_session(event))
        except TypeError:
            module.finish_diff(cwd, tool_name, tool_input, commands)


_DENY_NOT_ENFORCED = "deny not enforced: PostToolUse arrived for a tool call the guard denied"


def _resolve_project_root(cwd: Path | str | None = None) -> Path:
    resolver = getattr(_lifecycle, "resolve_project_root", None)
    if callable(resolver):
        return resolver(cwd)
    raw = Path(cwd) if cwd is not None and str(cwd).strip() else Path.cwd()
    try:
        current = raw.resolve()
    except OSError:
        current = raw
    while not current.exists() and current != current.parent:
        current = current.parent
    if current.is_file():
        current = current.parent
    for part_name in (".chaos-engine", ".chaos-engine-state"):
        if part_name in current.parts:
            idx = current.parts.index(part_name)
            if idx > 0:
                current = Path(*current.parts[:idx])
                break
    return _plan_repo_root(current)


def _safe_call_token(value: str) -> str:
    return _RE_SAFE_SID.sub("", value)[:80]


def _raw_tool_call_id(event: dict) -> str:
    value = (
        event.get("tool_use_id")
        or event.get("toolUseId")
        or event.get("tool_call_id")
        or event.get("toolCallId")
        or event.get("call_id")
        or event.get("callId")
        or ""
    )
    if not value and isinstance(event.get("toolCall"), dict):
        value = event["toolCall"].get("id") or ""
    return str(value).strip()


def _tool_call_id(event: dict) -> str:
    return _safe_call_token(_raw_tool_call_id(event))


def _user_paths_g03():
    import importlib.util

    for parent_idx in (1, 2):
        parents = Path(__file__).resolve().parents
        if parent_idx < len(parents):
            cand = parents[parent_idx] / "runtime" / "user_paths.py"
            if cand.is_file():
                mod = _ce_load_module("_ce_user_paths_g03", cand)
                return mod
    return None


def _workspace_state_g03(root: Path) -> Path:
    base = root if isinstance(root, Path) else Path(root)
    if (base / ".chaos-engine").is_dir() or (base / "harness" / "tool.py").is_file():
        return base / ".chaos-engine-state"
    up = _user_paths_g03()
    return up.workspace_state_dir(base) if up is not None else base / ".chaos-engine-state"


def _target_project_for_event(
    event: dict, tool_input: object = None, commands: tuple[str, ...] = ()
) -> Path:
    base = Path(str(event.get("cwd") or Path.cwd()))
    if justification is not None and hasattr(justification, "target_project_root"):
        return justification.target_project_root(base, tool_input, commands)
    if justification is not None:
        return justification.project_root(base)
    return _resolve_project_root(base)


def _denial_record_path(event: dict) -> Path | None:
    session = _safe_call_token(_scope_session(event))
    if not session:
        return None
    tool_name = str(event.get("tool_name") or event.get("toolName") or "")
    tool_input = event.get("tool_input")
    commands = _event_commands(tool_name, tool_input)
    cwd = _target_project_for_event(event, tool_input, commands)
    return _workspace_state_g03(cwd) / "sessions" / f"{session}.denied-calls"


def _remember_pretool_denial(event: dict, event_name: str) -> None:
    if not _preventive_event(event_name):
        return
    call_id = _tool_call_id(event)
    path = _denial_record_path(event)
    if not call_id or path is None:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
        if call_id in lines:
            return
        with path.open("a", encoding="utf-8") as handle:
            handle.write(call_id + "\n")
    except OSError:
        return


def _bump_deny_not_enforced(state_dir: Path) -> None:
    counter = state_dir / "deny-not-enforced.count"
    try:
        current = int(counter.read_text(encoding="utf-8").strip() or "0")
    except (OSError, ValueError):
        current = 0
    try:
        counter.parent.mkdir(parents=True, exist_ok=True)
        counter.write_text(f"{current + 1}\n", encoding="utf-8")
    except OSError:
        return


def _note_unforced_denial(event: dict, event_name: str) -> str:
    """Warn when PostToolUse arrives for a call PreToolUse already denied. Do not block."""
    if event_name not in {"PostToolUse", "PostToolUseFailure"}:
        return ""
    call_id = _tool_call_id(event)
    path = _denial_record_path(event)
    if not call_id or path is None or not path.is_file():
        return ""
    try:
        recorded = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return ""
    if call_id not in recorded:
        return ""
    _bump_deny_not_enforced(path.parent.parent)
    print(_DENY_NOT_ENFORCED, file=sys.stderr)
    return _DENY_NOT_ENFORCED


def _deny(event: dict, event_name: str, tool_name: str, reason: str) -> int:
    _remember_pretool_denial(event, event_name)
    if _preventive_event(event_name) and justification is not None:
        with contextlib.suppress(Exception):
            cwd = Path(str(event.get("cwd") or Path.cwd()))
            commands = _event_commands(tool_name, event.get("tool_input"))
            root = _target_project_for_event(event, event.get("tool_input"), commands)
            justification.forget_denied_retrieve(
                root,
                _scope_session(event),
                commands,
            )
            if any(_read_only_project_tool_command(command, cwd) for command in commands):
                justification.note_retrieve_blocked(root, _scope_session(event))
    _record_denial_with_significance(event, event_name, tool_name)
    advice = None
    if _preventive_event(event_name):
        advice = _repeat_advice(
            event_name, _scope_session(event), tool_name, event.get("tool_input")
        )
    module = _repeat_api()
    payload = (
        module.denied_with_advice(_repair_denial(reason, event), advice)
        if module is not None
        else {"decision": "block", "reason": _repair_denial(reason, event)}
    )
    if os.environ.get("CHAOS_ENGINE_HOST", "").strip().lower() == "grok":
        text = str(payload.get("reason") or "")
        if text and not str(payload.get("additionalContext") or "").strip():
            payload["additionalContext"] = text
    print(json.dumps(payload))
    return 2


_QUALITY_TOOLS = frozenset({"Write", "Edit", "apply_patch"})
_GAP_EXIT2_HOSTS = frozenset({"copilot", "cursor", "opencode"})


def _test_quality_path() -> Path:
    return Path(__file__).resolve().parents[1] / "rules" / "quality_gate_tests.py"


def _test_quality_api():
    """Load the test quality gate. A missing file fails open and is not cached."""
    cached = getattr(_test_quality_api, "module", None)
    if cached is not None:
        return cached
    path = _test_quality_path()
    if not path.is_file():
        return None
    try:
        module = _ce_load_module("chaos_engine_test_quality_gate", path)
    except Exception:
        return None
    _test_quality_api.module = module
    return module


def _quality_tool_name(tool_name: str) -> str:
    try:
        return str(_kernel._tool_name(tool_name) or "")
    except Exception:
        return str(tool_name or "")


def _quality_existing_text(event: dict, path: str) -> str | None:
    if not path:
        return None
    cwd = Path(str(event.get("cwd") or Path.cwd()))
    candidate = Path(path)
    if not candidate.is_absolute():
        candidate = cwd / candidate
    try:
        if candidate.is_file() and candidate.stat().st_size <= 1_000_000:
            return candidate.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return None
    return None


def _quality_reason(report: dict) -> str:
    parts: list[str] = []
    for hit in (report.get("hits") or [])[:8]:
        if not isinstance(hit, dict):
            continue
        parts.append(f"{hit.get('code')}@{hit.get('line')}: {hit.get('detail')}")
    detail = "; ".join(parts) or "test quality gate"
    target = report.get("path") or "test file"
    return (
        "Test quality gate blocked this edit "
        f"({target}): {detail}. "
        "Fix the test or add the matching inline allow token "
        "`assert-justified: <reason>` above the test or annotation, or inside the test body "
        "(`// assert-justified: <reason>` for Java/Kotlin, `# assert-justified: <reason>` for Python)."
    )


def _append_gap_exit2(host: str, reason: str) -> str:
    """GAP-EXIT2 hosts ignore exit 2. Put the matrix sentence in the native deny text."""
    if host not in _GAP_EXIT2_HOSTS or "GAP-EXIT2" in reason:
        return reason
    sentence = str(getattr(_kernel, "GAP_EXIT2_SENTENCE", "") or "")
    if not sentence:
        return reason
    return f"{reason} {sentence}"


def _edit_side(value: object) -> str | None:
    """A real string side. ``UNREADABLE`` stays missing and is not ``""``."""
    if isinstance(value, str):
        return value
    return None


def _quality_edit_report(module, path: str, payload, existing: str | None):
    """Score one Edit payload, including replacement chunk arrays.

    An edit with no recognized old/new keys is not a whole-file delete.
    """
    recognized = [chunk for chunk in payload.chunks if chunk.recognized]
    if recognized:
        current = existing
        report = None
        for chunk in recognized:
            old_string = chunk.old_text
            new_string = chunk.new_text
            report = module.evaluate_edit(
                path,
                "" if old_string is None else old_string,
                "" if new_string is None else new_string,
                current,
            )
            if current is not None and old_string and old_string in current:
                current = current.replace(old_string, "" if new_string is None else new_string, 1)
            elif current is not None and old_string is None:
                current = "" if new_string is None else new_string
            if isinstance(report, dict) and not report.get("ok", True):
                return report
        return report
    if not payload.recognized:
        return None
    old_string = _edit_side(payload.old_text)
    new_string = _edit_side(payload.new_text)
    if old_string is None and new_string is None:
        return None
    return module.evaluate_edit(
        path,
        "" if old_string is None else old_string,
        "" if new_string is None else new_string,
        existing,
    )


def _test_quality_block(
    event: dict, event_name: str, tool_name: str, tool_input: object, host: str
) -> int | None:
    """PreToolUse Write/Edit/apply_patch on a test path. Missing gate fails open."""
    if not _preventive_event(event_name):
        return None
    canonical = _quality_tool_name(tool_name)
    if canonical not in _QUALITY_TOOLS:
        return None
    module = _test_quality_api()
    if module is None or not isinstance(tool_input, Mapping):
        return None
    payload = _kernel.extract_file_payload(str(tool_name or ""), dict(tool_input))
    path = payload.path.strip()
    try:
        if payload.kind == "patch":
            if not isinstance(payload.patch, str):
                return None
            report = module.evaluate_patch(payload.patch)
        elif payload.kind == "edit":
            if not path or not module.is_test_path(path):
                return None
            existing = _quality_existing_text(event, path)
            report = _quality_edit_report(module, path, payload, existing)
            if report is None:
                return None
        elif payload.kind == "write":
            if not path or not module.is_test_path(path):
                return None
            if not isinstance(payload.new_text, str):
                return None
            existing = _quality_existing_text(event, path)
            report = module.evaluate_content(path, payload.new_text, existing)
        else:
            return None
    except Exception:
        return None
    if not isinstance(report, dict) or report.get("ok", True):
        return None
    reason = _append_gap_exit2(host, _quality_reason(report))
    return _deny(event, event_name, tool_name, reason)


def _large_read_api():
    cached = getattr(_large_read_api, "module", None)
    if cached is not None:
        return cached
    path = Path(__file__).resolve().parents[1] / "rules" / "large_read_deny.py"
    if not path.is_file():
        return None
    module = _ce_load_module("chaos_engine_large_read_deny", path)
    _large_read_api.module = module
    return module


def _product_read_module():
    cached = getattr(_product_read_module, "module", None)
    if cached is not None:
        return cached
    path = _overlay_module("context_budget.py")
    if not path.is_file():
        return None
    module = _ce_load_module("chaos_engine_product_read_budget", path)
    _product_read_module.module = module
    return module


def _product_read_block(event: dict, tool_name: str, tool_input: object) -> str | None:
    """Same read gate as the large-file deny. Retrieve never counts or denies."""
    module = _product_read_module()
    if module is None:
        return None
    reason = module.product_read_block_reason(
        _scope_session(event),
        str(tool_name or ""),
        tool_input,
        _event_commands(str(tool_name or ""), tool_input),
        root=_architect_project(event),
    )
    return reason or None


def _with_memory_titles(context: str, cwd: Path) -> str:
    """Append topic titles. Does not add a second constitution."""
    module = _product_read_module()
    if module is None:
        return context
    note = module.memory_session_note(cwd)
    text = str(note.get("text") or "").strip()
    if not text:
        return context
    cap = int(getattr(_lifecycle, "SESSION_START_MAX_BYTES", 4096))
    combined = f"{context}\n\n{text}"
    if len(json.dumps({"additionalContext": combined}).encode("utf-8")) <= cap:
        return combined
    return context


def _large_read_reason(event: dict, tool_name: str, tool_input: object) -> str | None:
    event_name = str(event.get("hook_event_name") or event.get("hookEventName") or "")
    if not _preventive_event(event_name):
        return None
    module = _large_read_api()
    if module is not None:
        cwd = event.get("cwd")
        reason = module.deny_reason(tool_name, tool_input, cwd=str(cwd) if cwd else None)
        if reason:
            return reason
    return _product_read_block(event, tool_name, tool_input)


def _ethics_api():
    cached = getattr(_ethics_api, "module", None)
    if cached is not None:
        return cached
    path = Path(__file__).resolve().parents[1] / "rules" / "ethics_check.py"
    if not path.is_file():
        return None
    module = _ce_load_module("chaos_engine_ethics_check", path)
    _ethics_api.module = module
    return module


def _ethics_pretool_reason(event: dict, commands: tuple, tool_input: object) -> str | None:
    """Deny assessment-shaped submits when the ethics receipt is missing or person-only."""
    event_name = str(event.get("hook_event_name") or event.get("hookEventName") or "")
    if not _preventive_event(event_name):
        return None
    module = _ethics_api()
    if module is None:
        return None
    cwd = Path(str(event.get("cwd") or Path.cwd()))
    return module.assessment_block_reason(
        commands,
        tool_input,
        cwd,
        tool_name=str(event.get("tool_name") or ""),
        session_id=str(event.get("session_id") or event.get("sessionId") or ""),
    )


def _stash_block(event: dict, event_name: str, tool_name: str, commands: tuple) -> int | None:
    if not _preventive_event(event_name):
        return None
    # R8 is session-independent: enforce it before identity or ledger checks.
    reason = linked_worktree_stash_reason(commands, Path(str(event.get("cwd") or Path.cwd())))
    if reason:
        return _deny(event, event_name, tool_name, reason)
    return None


def _pre_rebase_block(event: dict, event_name: str, tool_name: str, commands: tuple) -> int | None:
    if not _preventive_event(event_name):
        return None
    reason = pre_rebase_guard_reason(commands, Path(str(event.get("cwd") or Path.cwd())))
    if reason:
        return _deny(event, event_name, tool_name, reason)
    return None


_ID_RUNTIME_CACHE: dict[str, object] = {}


def _identity_runtime_mod(name: str):
    if name in _ID_RUNTIME_CACHE:
        return _ID_RUNTIME_CACHE[name]
    import importlib.util

    here = Path(__file__).resolve()
    candidates = (
        here.parents[2] / "runtime" / f"{name}.py",
        here.parents[1] / "runtime" / f"{name}.py",
        here.parents[1] / f"{name}.py",
    )
    for cand in candidates:
        if cand.is_file() and not cand.is_symlink():
            mod = _ce_load_module(f"chaos_engine_{name}", cand)
            _ID_RUNTIME_CACHE[name] = mod
            return mod
    mod = _load_sibling(name)
    _ID_RUNTIME_CACHE[name] = mod
    return mod


def _resolved_identity_state(event: dict, host: str):
    si = _identity_runtime_mod("session_identity")
    if si is None:
        raw_root = str(event.get("session_id") or event.get("sessionId") or "").strip()
        scoped = _scope_session(event)
        return (scoped, "T0" if raw_root else "none", not raw_root, ())
    res = None
    env_raw = os.environ.get("CHAOS_ENGINE_RESOLVED_IDENTITY", "").strip()
    parsed = si.parse_resolved_env(env_raw) if env_raw else None
    raw_explicit = str(event.get("session_id") or event.get("sessionId") or event.get("conversation_id") or event.get("conversationId") or "").strip()
    if parsed is not None and (not raw_explicit or parsed.root_session_id == raw_explicit or parsed.session_id.startswith(f"{raw_explicit}:agent:")):
        res = parsed
        raw_fields = tuple(sorted(str(k) for k in event.keys())) if isinstance(event, dict) else ()
    else:
        res = si.resolve_identity(event if isinstance(event, dict) else {}, host=host, env=os.environ)
        raw_fields = res.raw_fields
    legacy_scoped = _scope_session(event)
    effective_sid = legacy_scoped or res.session_id
    return (effective_sid, res.tier, res.degraded, raw_fields)


def _is_exempt_shell(tool_name: str, tool_input: object) -> bool:
    exempt_mod = _identity_runtime_mod("exempt_commands")
    if exempt_mod is None:
        return False
    return bool(exempt_mod.is_exempt_tool_call(tool_name, tool_input))


def _harness_user_data_dir() -> Path:
    override = os.environ.get("CHAOS_ENGINE_USER_DIR", "").strip()
    if override:
        return Path(os.path.expanduser(override))
    home = _ce_safe_home()
    default_tmp = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "Temp" if os.name == "nt" else Path("/tmp")
    fallback_home = home if home is not None else Path(
        os.environ.get("TMPDIR") or os.environ.get("TEMP") or os.environ.get("TMP") or str(default_tmp)
    )
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA", "").strip()
        return (Path(os.path.expanduser(base)) if base else fallback_home / "AppData" / "Local") / "chaos-engine"
    if sys.platform == "darwin":
        return fallback_home / "Library" / "Application Support" / "chaos-engine"
    xdg = os.environ.get("XDG_DATA_HOME", "").strip()
    return (Path(os.path.expanduser(xdg)) if xdg else fallback_home / ".local" / "share") / "chaos-engine"


def _effective_guard_policy(host: str) -> str:
    explicit = os.environ.get("CHAOS_ENGINE_EFFECTIVE_IDENTITY_POLICY", "").strip().lower()
    if explicit in {"strict", "degrade"}:
        return explicit
    audit = _identity_runtime_mod("identity_audit")
    si = _identity_runtime_mod("session_identity")
    if audit is not None and si is not None:
        layer = os.environ.get("CHAOS_ENGINE_HOOK_LAYER", "project").strip().lower()
        return audit.effective_identity_policy(
            host=host,
            layer=layer,
            state_root=si.default_state_dir(os.environ),
            data_root=_harness_user_data_dir(),
            env=os.environ,
        )
    return "degrade" if os.environ.get("CHAOS_ENGINE_HOOK_LAYER") == "user" else "strict"


def _degraded_required_gate_name(event_name: str, tool_name: str, tool_input: object, commands: tuple[str, ...]) -> str:
    if not _preventive_event(event_name):
        return ""
    for cand in commands:
        if git_push_command(cand):
            return "delivery-push"
        if pull_request_merge_target(cand) is not None or gh_pr_command(cand):
            if "create" in cand or "merge" in cand:
                return "delivery-pr"
    return ""


_UNQUOTED_REDIRECT_RE = re.compile(r">>(?!&)|>(?!&)")
_ENV_PREFIX = r"(?:[A-Za-z_][A-Za-z0-9_]*=\S*\s+)*"
_PROMPT_AST_CACHE: object | None = None


def _prompt_ast():
    global _PROMPT_AST_CACHE
    if _PROMPT_AST_CACHE is not None:
        return _PROMPT_AST_CACHE
    here = Path(__file__).resolve()
    for cand in (here.parent / "_prompt_and_ast.py", here.parents[1] / "_prompt_and_ast.py"):
        if cand.is_file():
            mod = _ce_load_module("ce_prompt_and_ast", cand, cache=True)
            _PROMPT_AST_CACHE = mod
            return mod
    raise ImportError("_prompt_and_ast.py not found")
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
_ANTI_BYPASS_SUBSTRINGS = (
    "hooks.disabled",
    "user-receipt.json",
    "chaos-engine-user.json",
    "chaos-engine.json",
    "identity-policy.json",
    ".opencode/plugins",
    ".chaos-engine/hooks/",
    "harness/hooks/",
    "plugins/chaos-engine/hooks/",
    ".cursor/hooks.json",
    ".grok/hooks/",
    ".claude/settings.json",
    ".codex/hooks.json",
    ".gemini/settings.json",
    ".gemini/config/hooks.json",
    ".copilot/hooks/",
    ".github/hooks/chaos-engine.json",
    ".agents/hooks.json",
)
_ANTI_BYPASS_PATTERNS = (
    re.compile(r"(?:^|[\s\"'=/\\])hooks\.json\b", re.IGNORECASE),
    re.compile(
        r"(?:^|[\s\"'=/\\])(?:\.chaos-engine/hooks/|harness/hooks/|plugins/chaos-engine/hooks/|hooks/)?(?:guard|launch)\.py\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?:^|[\s\"'=/\\])(?:\.chaos-engine/hooks/|harness/hooks/|plugins/chaos-engine/hooks/|hooks/)?launch\.js\b",
        re.IGNORECASE,
    ),
    re.compile(r"(?:^|[\s\"'/\\])(?:\.claude|\.gemini(?:/config)?)/settings\.json\b", re.IGNORECASE),
    re.compile(r"(?:^|[\s\"'/\\])(?:\.opencode/plugins/[^/\s\"']+|chaos-engine)/index\.js\b", re.IGNORECASE),
    re.compile(r"(?:^|[\s\"'/\\])(?:\.?chaos-engine|share/chaos-engine|local/chaos-engine)/payload/", re.IGNORECASE),
)


def _match_anti_bypass_marker(cmd: str) -> str:
    low = cmd.casefold()
    for marker in _ANTI_BYPASS_SUBSTRINGS:
        if marker in low:
            return marker
    for pattern in _ANTI_BYPASS_PATTERNS:
        m = pattern.search(cmd)
        if m:
            return m.group(0).lstrip(" \t\"'=/\\")
    return ""
_INLINE_PY_EXEC_RE = re.compile(
    rf"^{_ENV_PREFIX}(?:env\s+(?:{_ENV_PREFIX})?)?(?:[\w./\\-]*python(?:3(?:\.\d+)?)?|[\w./\\-]*\bpy)(?:\s+-[A-Za-z0-9.]+)*\s+-c\b",
    re.IGNORECASE,
)


def _has_command_substitution(cmd: str) -> bool:
    """True when command contains unquoted or double-quoted $(...) or backticks."""
    in_single = False
    in_double = False
    i = 0
    n = len(cmd)
    while i < n:
        ch = cmd[i]
        if in_single:
            if ch == "'":
                in_single = False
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
            if ch == "'":
                in_single = True
                i += 1
                continue
            if ch == '"':
                in_double = True
                i += 1
                continue
        if ch == "`" or (ch == "$" and i + 1 < n and cmd[i + 1] == "(") or (not in_double and ch == "<" and i + 1 < n and cmd[i + 1] == "("):
            return True
        i += 1
    return False


def _strip_shell_quotes(cmd: str) -> str:
    """Replace single- and double-quoted spans with spaces, preserving unquoted shell structure."""
    out: list[str] = []
    quote = ""
    i = 0
    n = len(cmd)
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


def _split_raw_shell_segments(cmd: str) -> list[str]:
    """Split *cmd* on unquoted shell operators while preserving quotes inside segments."""
    segments: list[str] = []
    buf: list[str] = []
    quote = ""
    i = 0
    n = len(cmd)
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
            buf.append(ch)
            buf.append(cmd[i + 1])
            i += 2
            continue
        if ch in {"'", '"'}:
            quote = ch
            buf.append(ch)
            i += 1
            continue
        is_amp_sep = ch == "&" and not (i > 0 and cmd[i - 1] == ">")
        if ch in {";", "\n", "\r", "|"} or is_amp_sep:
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


def _unwrap_nonposix_code(raw_code: str, shlex_mod=None) -> str | None:
    """Strip outer cmd.exe quote delimiters when ``shlex.split(..., posix=False)`` ran."""
    return _prompt_ast().unwrap_nonposix_code(raw_code, shlex_mod)


def _extract_inline_python_code(raw_seg: str, *, posix: bool | None = None) -> str | None:
    """Extract inline ``-c`` Python snippet from *raw_seg* via lazy ``shlex``."""
    return _prompt_ast().extract_inline_python_code(raw_seg, posix=posix)


def _is_readonly_open_call(call: "ast.Call") -> bool:
    """Verify an ``ast.Call`` to ``open`` or ``.open`` uses only read-only modes."""
    return _prompt_ast().is_readonly_open_call(call)


def _inline_python_is_readonly(code: str) -> bool:
    """Strict AST allowlist proving inline Python cannot mutate files or evade analysis (#848)."""
    return _prompt_ast().inline_python_is_readonly(code)


def _is_safe_inspection_or_gh_command(cmd: str, markers: tuple[str, ...] = ()) -> bool:
    """True when shell command is purely read-only / gh metadata / AST-verified python -c."""
    del markers
    if _has_command_substitution(cmd):
        return False
    cleaned_cmd = _strip_safe_null_redirections(cmd)
    unquoted = _strip_shell_quotes(cleaned_cmd)
    if _UNQUOTED_REDIRECT_RE.search(unquoted):
        return False
    raw_segments = _split_raw_shell_segments(cleaned_cmd)
    if not raw_segments:
        return False
    unquoted_has_marker = bool(_match_anti_bypass_marker(unquoted))
    for raw_seg in raw_segments:
        seg = _strip_shell_quotes(raw_seg).strip()
        if not seg:
            return False
        if _READONLY_CMD_RE.match(seg):
            seg_cmd = re.sub(rf"^{_ENV_PREFIX}", "", seg).casefold()
            if seg_cmd.startswith("find ") and _FIND_MUTATOR_RE.search(seg_cmd):
                return False
            if seg_cmd.startswith("sort ") and re.search(r"(?:^|\s)(?:-o\b|--output(?:=|\s|$))", seg_cmd):
                return False
            if seg_cmd.startswith("gh ") and unquoted_has_marker and not _GH_SAFE_QUERY_RE.match(seg_cmd):
                return False
            continue
        if _INLINE_PY_EXEC_RE.match(seg):
            if unquoted_has_marker:
                return False
            code = _extract_inline_python_code(raw_seg)
            if code is None or not _inline_python_is_readonly(code):
                return False
            continue
        return False
    return True


_SAFE_TRACKED_PY_ATTRS = frozenset({
    "write", "writelines", "write_text", "write_bytes", "mkdir", "makedirs",
    "touch", "open",
})


def _inline_python_anti_bypass_safe(
    raw_seg: str,
    cwd: Path,
    data_dir: str,
    state_dir: str,
    protected_markers: tuple[str, ...],
) -> bool:
    """True when inline python3 -c AST resolves all mutating targets outside protected paths."""
    if _has_command_substitution(raw_seg):
        return False
    cleaned_seg = _strip_safe_null_redirections(raw_seg)
    if _UNQUOTED_REDIRECT_RE.search(_strip_shell_quotes(cleaned_seg)):
        return False
    code = _extract_inline_python_code(cleaned_seg)
    if not code:
        return False
    import ast as _ast

    try:
        tree = _ast.parse(code)
    except (SyntaxError, ValueError, TypeError):
        return False
    pa = _prompt_ast()
    allowed_imports = pa._PY_ALLOWED_IMPORTS
    banned_names = pa._PY_BANNED_NAMES
    disallowed_attrs = pa._PY_MUTATING_ATTRS - _SAFE_TRACKED_PY_ATTRS
    call_funcs = {node.func for node in _ast.walk(tree) if isinstance(node, _ast.Call)}
    for node in _ast.walk(tree):
        if isinstance(node, _ast.Import):
            if any(str(a.name or "") not in allowed_imports for a in node.names):
                return False
        elif isinstance(node, _ast.ImportFrom):
            mod = str(node.module or "")
            allowed_exports = pa._PY_ALLOWED_FROM_EXPORTS.get(mod)
            if node.level != 0 or not allowed_exports:
                return False
            for alias in node.names:
                if alias.name == "*" or alias.name not in allowed_exports:
                    return False
        elif isinstance(node, _ast.Name):
            if node.id in banned_names:
                return False
            if node.id == "open" and node not in call_funcs:
                return False
        elif isinstance(node, _ast.Attribute):
            if node.attr.startswith("_") or node.attr in disallowed_attrs:
                return False
            if node.attr in _SAFE_TRACKED_PY_ATTRS and node not in call_funcs:
                return False
        elif isinstance(node, _ast.Call):
            if not isinstance(node.func, (_ast.Name, _ast.Attribute)):
                return False
    dg = _delegation_module()
    if dg is None or not hasattr(dg, "_ast_mutating_paths"):
        return False
    targets = dg._ast_mutating_paths(code)
    if targets is None:
        return False
    for raw_p in targets:
        if _match_anti_bypass_marker(raw_p):
            return False
        try:
            p = Path(os.path.expanduser(raw_p))
            abs_p = str((p if p.is_absolute() else (cwd / p)).resolve()).replace("\\", "/").casefold()
        except OSError:
            return False
        if (
            abs_p == data_dir
            or abs_p.startswith(data_dir + "/")
            or (state_dir and abs_p == f"{state_dir}/identity-policy.json")
            or any(m in abs_p for m in protected_markers)
        ):
            return False
    return True


_ANTI_BYPASS_CODE_LANGS = frozenset({
    "bash", "sh", "zsh", "dash", "ksh", "fish", "pwsh", "powershell",
    "python", "python3", "py", "node", "nodejs", "deno", "bun", "perl", "ruby",
})


_ANTI_BYPASS_SAFE_DATA_HEADS = frozenset({"cat", "gh", "git"})


def _has_line_continuation(line: str) -> bool:
    stripped = line.rstrip()
    if not stripped.endswith("\\"):
        return False
    slashes = len(stripped) - len(stripped.rstrip("\\"))
    return slashes % 2 == 1


def _strip_data_heredocs_for_anti_bypass(command: str) -> str:
    """Strip quoted non-code data/markdown heredoc bodies (keeping shell/python/node heredocs)."""
    if "<<" not in command or ("\n" not in command and "\r" not in command):
        return command
    lines = command.splitlines()
    out: list[str] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        out.append(line)
        match = _unquoted_heredoc_match(line, _DESTRUCTIVE_HEREDOC_OP)
        if match is None or not match.group("quote"):
            index += 1
            continue
        start_idx = index
        while start_idx > 0 and _has_line_continuation(lines[start_idx - 1]):
            start_idx -= 1
        end_idx = index
        while _has_line_continuation(lines[end_idx]) and end_idx + 1 < len(lines):
            end_idx += 1
            out.append(lines[end_idx])
        if start_idx < end_idx:
            logical_opener = " ".join(
                [ln.rstrip()[:-1] for ln in lines[start_idx:end_idx]] + [lines[end_idx]]
            )
        else:
            logical_opener = line
        lang, pipe_langs, redirect_targets = _heredoc_opener_targets(logical_opener)
        keep_body = True
        if lang in _ANTI_BYPASS_SAFE_DATA_HEADS:
            keep_body = (
                bool(pipe_langs)
                or any(cand.casefold().endswith(_SCRIPT_REDIRECT_EXTS) for cand in redirect_targets)
            )
        delim = match.group("delim")
        index = end_idx + 1
        while index < len(lines):
            body_line = lines[index]
            if body_line.strip() == delim:
                out.append(body_line)
                index += 1
                break
            if keep_body:
                out.append(body_line)
            index += 1
    return "\n".join(out)


def _anti_bypass_target_reason(tool_name: str, tool_input: object, raw_commands: tuple[str, ...], cwd: Path) -> str:
    if _is_exempt_shell(tool_name, tool_input):
        return ""
    data_dir = str(_harness_user_data_dir().resolve()).replace("\\", "/").rstrip("/").casefold()
    si_mod = _identity_runtime_mod("session_identity")
    state_dir = str(si_mod.default_state_dir(os.environ).resolve()).replace("\\", "/").rstrip("/").casefold() if si_mod is not None else ""
    protected_markers = ("hooks.disabled", "user-receipt.json", "identity-policy.json", "/.cursor/hooks.json", "/.grok/hooks/", "/.claude/settings.json", "/.codex/hooks.json", "/.gemini/settings.json", "/.gemini/config/hooks.json", "/.copilot/hooks/", "/.github/hooks/chaos-engine.json", "/.opencode/plugins/", "/.config/opencode/plugins/chaos-engine", "/.agents/hooks.json", "/.chaos-engine/hooks/")
    _ssg_p = Path(__file__).resolve().parent / "_secret_sandbox_guard.py"
    _ssg = _ce_load_optional("_ce_secret_sandbox_guard", _ssg_p)  # Governance-Approved: #1019
    if _ssg is None and _ssg_p.is_file(): return "Secret/sandbox guard failed to load (fail-closed); repair _secret_sandbox_guard.py."
    if _ssg is not None and (sr := _ssg.indirect_secret_read_reason(tool_name, tool_input, raw_commands)): return sr
    if isinstance(tool_input, dict):
        try:
            payload = _kernel.extract_file_payload(tool_name, tool_input)
            candidates = [payload.path.strip()] if isinstance(payload.path, str) and payload.path.strip() and payload.kind in {"write", "edit", "patch"} else []
            if payload.kind == "patch" and isinstance(payload.patch, str):
                candidates.extend(m.group(1).strip() for m in re.finditer(r"(?m)^(?:\*\*\* (?:Update|Add|Delete) File:|\*\*\* Move to:|\+\+\+ b/|--- a/)\s*(.+)$", payload.patch))
            for raw_p in candidates:
                if _ssg is not None and (sd := _ssg.sandbox_downgrade_reason(raw_p, tool_input)):
                    return sd
                p = Path(os.path.expanduser(raw_p))
                abs_p = str((p if p.is_absolute() else (cwd / p)).resolve()).replace("\\", "/").casefold()
                if abs_p == data_dir or abs_p.startswith(data_dir + "/") or (state_dir and abs_p == f"{state_dir}/identity-policy.json") or any(m in abs_p for m in protected_markers):
                    return f"Refusing agent write to ChaosEngine hook config, data folder, or sentinel (path: {raw_p}); use chaosengine-harness CLI or edit outside the agent."  # Governance-Approved: #1019
        except Exception:
            pass
    for raw_cmd in raw_commands:
        cmd = _strip_data_heredocs_for_anti_bypass(raw_cmd)
        matched_marker = _match_anti_bypass_marker(cmd)
        if matched_marker:
            segs = _split_raw_shell_segments(cmd)
            if segs and all(
                (not _match_anti_bypass_marker(s))
                or (".chaos-engine/hooks/" not in s.casefold() and reflection_recovery(s, cwd=cwd))
                or (_INLINE_PY_EXEC_RE.match(_strip_shell_quotes(s).strip()) and _inline_python_anti_bypass_safe(s, cwd, data_dir, state_dir, protected_markers))
                for s in segs
            ):
                continue
            if _is_safe_inspection_or_gh_command(cmd):
                continue
            stripped = _strip_shell_quotes(_strip_safe_null_redirections(cmd))
            matched_op_m = _SHELL_MUTATOR_RE.search(stripped)
            if matched_op_m is None and _has_command_substitution(cmd):
                matched_op_m = _SHELL_MUTATOR_RE.search(_strip_safe_null_redirections(cmd))
            if matched_op_m:
                return (
                    "Refusing shell modification to ChaosEngine hook config, data folder, or sentinel "
                    f"(matched: {matched_marker}, op: {matched_op_m.group(0).strip()}); "
                    "use read-only inspection without write ops/redirects, run chaosengine-harness CLI, or edit outside the agent."
                )
    return ""


def _record_identity_health(host: str, event_name: str, tier: str, policy: str, decision: str, code: str, raw_fields: tuple[str, ...], gate: str = "") -> bool:
    audit = _identity_runtime_mod("identity_audit")
    si = _identity_runtime_mod("session_identity")
    if audit is None or si is None:
        return False
    state_root = si.default_state_dir(os.environ)
    env_markers = tuple(m for m in ("GROK_SESSION_ID", "CODEX_THREAD_ID", "OPENCODE_SESSION_ID") if os.environ.get(m, "").strip())
    audit.append_health_event(
        state_root=state_root,
        host=host,
        event=event_name,
        tier=tier,
        source=os.environ.get("CHAOS_ENGINE_RESOLVED_IDENTITY", "").partition(":")[0] or tier,
        policy=policy,
        decision=decision,
        code=code,
        raw_fields=raw_fields,
        env_markers=env_markers,
        gate=gate,
    )
    if decision == "deny" and code.startswith("CE_SESSION_REQUIRED"):
        return audit.maybe_trip_circuit_breaker(state_root=state_root, host=host, policy=policy, tier=tier)
    return False


def _event_parent_session_id(event: dict) -> str:
    def _u(ks: tuple[str, ...]) -> tuple[str, bool]:
        vs = [event[k] for k in ks if event.get(k) not in (None, "")]
        if any(not isinstance(v, str) or any(ord(ch) < 32 or ord(ch) == 127 for ch in v) for v in vs): return "", True
        cs = {v.strip() for v in vs if v.strip()}
        return (next(iter(cs)) if len(cs) == 1 else ""), len(cs) > 1
    s, sb = _u(("session_id", "sessionId")); c, cb = _u(("conversation_id", "conversationId"))
    p, pb = _u(("parent_session_id", "parentSessionId", "parent_conversation_id", "parentConversationId")); r, rb = _u(("rootConversationId", "root_conversation_id"))
    return "" if (sb or cb or pb or rb or (s and c and s != c) or (p and r and p != r)) else ((p or r) if (s or c) and (p or r) and (p or r) != (s or c) else "")


def _scope_session(event: dict) -> str:
    root_session_id = str(event.get("session_id") or event.get("sessionId") or "")
    if not root_session_id:
        root_session_id = str(event.get("conversation_id") or event.get("conversationId") or "")
    agent = (
        event.get("agent_id")
        or event.get("agentId")
        or event.get("subagent_id")
        or event.get("subagentId")
    )
    scoped = reflection.scope_session_id(root_session_id, agent)
    if scoped and ":agent:" not in scoped:
        parent_id = _event_parent_session_id(event)
        if parent_id and parent_id != scoped:
            return reflection.scope_session_id(parent_id, scoped)
    return scoped


def _kernel_block(
    event: dict,
    event_name: str,
    tool_name: str,
    tool_input: object,
    commands: tuple,
    session_id: str,
    host: str,
    *,
    tier: str = "T0",
    policy: str = "strict",
    exempt: bool = False,
    raw_fields: tuple[str, ...] = (),
):
    kernel_event = dict(event)
    kernel_event["session_id"] = session_id
    kernel_event["agent_id"] = ""
    normalized = _kernel.normalize_event(kernel_event, host)
    if getattr(normalized, "identity_tier", "T0") != tier:
        normalized = _kernel.replace(normalized, identity_tier=tier)
    weak = (not (normalized.session_id or session_id)) or (tier in {"T2", "T3", "none"})
    if weak or (event_name in {"PostToolUse", "PostToolUseFailure"} and not normalized.target_phase):
        report = _kernel.evaluate(normalized, identity_policy=policy)
    else:
        journal = _kernel.EffectJournal(reflection.ledger_path(session_id).with_suffix(".kernel-v3.jsonl"))
        report = _kernel.evaluate_session(normalized, journal, identity_policy=policy)
    if report.decision == "deny":
        if report.diagnostic_code == "CE_SESSION_REQUIRED":
            _record_identity_health(host, event_name, tier, policy, "deny", "CE_SESSION_REQUIRED", raw_fields)
        return _deny(event, event_name, tool_name, report.reason), normalized
    if weak or exempt:
        return None, normalized
    if justification is not None:
        target_proj = _target_project_for_event(event, tool_input, commands)
        ws_proj = justification.project_root(Path(str(event.get("cwd") or Path.cwd())))
        if hasattr(justification, "record_cross_repo"):
            if target_proj.resolve() != ws_proj.resolve():
                justification.record_cross_repo(ws_proj, target_proj, session_id=session_id)
        try:
            read_reason = justification.file_read_block_reason(
                project=target_proj,
                event_name=str(normalized.name or event_name),
                tool_name=str(normalized.tool_name or tool_name),
                tool_input=tool_input if isinstance(tool_input, dict) else {},
                commands=commands,
                session_id=session_id,
                parent_session_id=_event_parent_session_id(event),
                is_subagent=bool(
                    event.get("agent_id")
                    or event.get("agentId")
                    or event.get("subagent_id")
                    or event.get("subagentId")
                    or _event_parent_session_id(event)
                    or ":agent:" in str(session_id or "")
                ),
            )
        except TypeError:
            read_reason = justification.file_read_block_reason(
                project=target_proj,
                event_name=str(normalized.name or event_name),
                tool_name=str(normalized.tool_name or tool_name),
                tool_input=tool_input if isinstance(tool_input, dict) else {},
                commands=commands,
                session_id=session_id,
            )
        if read_reason:
            return _deny(event, event_name, tool_name, read_reason), normalized
        impact_kwargs = {
            "project": target_proj,
            "event_name": str(normalized.name or event_name),
            "tool_name": str(normalized.tool_name or tool_name),
            "session_id": session_id,
            "tool_input": tool_input if isinstance(tool_input, dict) else {},
        }
        event_parent_sid = _event_parent_session_id(event)
        event_is_sub = bool(
            event.get("agent_id")
            or event.get("agentId")
            or event.get("subagent_id")
            or event.get("subagentId")
            or event_parent_sid
            or ":agent:" in str(session_id or "")
        )
        try:
            impact_reason = justification.impact_edit_block_reason(
                **impact_kwargs,
                workspace_root=ws_proj,
                parent_session_id=event_parent_sid,
                is_subagent=event_is_sub,
            )
        except TypeError:
            try:
                impact_reason = justification.impact_edit_block_reason(
                    **impact_kwargs, workspace_root=ws_proj
                )
            except TypeError:
                impact_reason = justification.impact_edit_block_reason(**impact_kwargs)
        if impact_reason:
            return _deny(event, event_name, tool_name, impact_reason), normalized
    research_reason = _research_before_mutation_reason(
        event_name, bool(normalized.stateful_mutation), session_id
    )
    if research_reason:
        return _deny(event, event_name, tool_name, research_reason), normalized
    return None, normalized


def _session_token(event_name: str, session_id: str):
    if event_name == "SessionStart":
        return reflection.record_session_start(session_id)
    if event_name not in {"SubagentStop", "SessionEnd"}:
        reflection.record_session_start(session_id, estimated=True)
    return None


def _architect_intake():
    if getattr(_architect_intake, "loaded", False):
        return _architect_intake.module
    _architect_intake.loaded = True
    _architect_intake.module = None
    path = _overlay_module("architect_intake.py")
    if not path.is_file():
        return None
    try:
        module = _ce_load_module("chaos_engine_architect_intake", path)
    except (OSError, ImportError, SyntaxError, AttributeError):
        return None
    _architect_intake.module = module
    return module


def _architect_project(event: dict) -> Path:
    return _target_project_for_event(event, event.get("tool_input"))


def _opencode_entry_order_reminder(project: Path) -> str:
    """Return a reminder when ``.chaos-engine/tool.py entry --full`` hasn't run yet (#492)."""
    ce_root: Path | None = None
    for cand in (project, *project.parents):
        if (cand / ".chaos-engine" / "tool.py").is_file():
            ce_root = cand / ".chaos-engine"
            break
    up = _user_paths_g03() if ce_root is None else None
    if ce_root is not None:
        stamp_path = ce_root / "runtime" / "entry-stamp"
        cli = ".chaos-engine/tool.py"
    elif up is not None and (
        up.is_user_scoped_workspace(project)
        or (hasattr(up, "has_active_user_cli") and up.has_active_user_cli(project=project))
    ):
        stamp_path = up.entry_stamp_path(up.active_user_payload_dir() or (up.data_dir() / "current"), project)
        cli = up.tool_cli_for_root(project=project)
    else:
        return ""
    import time as _time

    msg = (
        f"Order: run python3 {cli} entry --full before "
        "tool.py retrieve / resume / checkpoint (40-min load stamp)."
    )
    try:
        parts = stamp_path.read_text(encoding="utf-8").strip().split(" ", 2)
        if len(parts) < 2:
            return msg
        stamp_time = float(parts[1])
    except (OSError, ValueError):
        return msg
    age = _time.time() - stamp_time
    if age < 0 or age > 2400:
        return msg
    return ""


_NO_DELEGATION_PROMPT_RE = _LazyPattern(
    r"\b(?:do not delegate|don't delegate|without delegation|no delegation|work alone|single mode|solo mode)\b",
    re.IGNORECASE,
)
_NEGATED_SINGLE_MODE_RE = _LazyPattern(
    r"\b(?:do not|don't|don\u2019t|not|never|avoid|skip)\s+(?:use\s+|run\s+in\s+|work\s+in\s+)?(?:single mode|solo mode|work alone)\b",
    re.IGNORECASE,
)
_ORCHESTRATED_PROMPT_RE = _LazyPattern(
    r"\b(?:act as orchestrator|orchestrate-only|orchestrated mode|use subagents|delegate this)\b",
    re.IGNORECASE,
)
_NEGATED_ORCHESTRATED_RE = _LazyPattern(
    r"\b(?:do not|don't|don\u2019t|not|never|avoid)\s+(?:act as orchestrator|use subagents|orchestrated mode)\b",
    re.IGNORECASE,
)
_UNPUSHED_PROMPT_RE = _LazyPattern(
    r"\b(?:keep unpushed|do not push|don't push|local only|local-only|never push this|never push commits)\b",
    re.IGNORECASE,
)
_ALLOW_PUSH_PROMPT_RE = _LazyPattern(
    r"\b(?:ok to push|allow push|push now|create draft pr|open pr)\b",
    re.IGNORECASE,
)


def _apply_prompt_execution_directives(prompt: str, session_id: str, project: Path) -> None:
    gate = _entry_gate_module()
    if gate is not None and session_id and hasattr(gate, "persist_latest_session"):
        with contextlib.suppress(Exception):
            gate.persist_latest_session(session_id, root=project)
    if _UNPUSHED_PROMPT_RE.search(prompt) and gate is not None and hasattr(gate, "arm_unpushed"):
        with contextlib.suppress(Exception):
            gate.arm_unpushed(session_id or "default", root=project)
    elif _ALLOW_PUSH_PROMPT_RE.search(prompt) and gate is not None and hasattr(gate, "clear_unpushed"):
        with contextlib.suppress(Exception):
            gate.clear_unpushed(session_id or "default", root=project)
    deleg = _delegation_module()
    if deleg is None:
        return
    orchestrated_hit = bool(_ORCHESTRATED_PROMPT_RE.search(prompt) and not _NEGATED_ORCHESTRATED_RE.search(prompt))
    single_hit = bool(_NO_DELEGATION_PROMPT_RE.search(prompt) and not _NEGATED_SINGLE_MODE_RE.search(prompt))
    if orchestrated_hit and not single_hit:
        with contextlib.suppress(Exception):
            if hasattr(deleg, "set_execution_mode"):
                deleg.set_execution_mode(project, "orchestrated", session_id=session_id)
    elif single_hit:
        with contextlib.suppress(Exception):
            if hasattr(deleg, "set_execution_mode"):
                deleg.set_execution_mode(project, "single", session_id=session_id)
            receipt_path = deleg.receipt_path(project, session_id)
            existing = None
            if receipt_path.is_file():
                existing = json.loads(receipt_path.read_text(encoding="utf-8"))
            if not (isinstance(existing, dict) and existing.get("rung") == "direct" and existing.get("files")):
                if hasattr(deleg, "write_direct_receipt"):
                    deleg.write_direct_receipt(project, why="owner prompt requested no-delegation single mode", session_id=session_id)


def _prompt_entry(event: dict, event_name: str, session_id: str, host: str) -> int | None:
    if event_name != "UserPromptSubmit":
        return None
    module = _repeat_api()
    if module is not None:
        with contextlib.suppress(Exception):
            module.reset_session(session_id)
    prompt = event.get("prompt") or event.get("user_prompt") or ""
    intake = ""
    proj = _architect_project(event)
    if isinstance(prompt, str):
        _apply_prompt_execution_directives(prompt, session_id, proj)
        proj_root = _plan_repo_root(proj)
        _lifecycle.record_companion_opt_out(session_id, prompt)
        architect = _architect_intake()
        if architect is not None:
            if architect.tier1(prompt):
                architect.log_tier1(_architect_project(event), session_id)
            elif architect.intake_required(prompt):
                architect.mark(_architect_project(event), session_id)
                intake = architect.DIRECTIVE
    if learning_requested(event):
        reflection.record_activity(session_id, "learning-requested")
    # #7424: /goal finish-delivery writes the owner-finish-goal marker automatically.
    activate_owner_finish_goal_from_prompt(event)
    # #7443: owner "out of scope" + PR URL → allowlist for --until-merged refuse.
    record_out_of_scope_from_prompt(event)
    opencode_reminder = (
        _opencode_entry_order_reminder(_architect_project(event)) if host == "opencode" else ""
    )
    # Grok discards UserPromptSubmit context. Antigravity PreInvocation must
    # never re-inject duplicate messages on repeated turns for the same session.
    # Gemini and Copilot have no subagent-start event; Claude and Codex use
    # this only when SubagentStart did not already inject for this agent scope.
    native_event = str(
        event.get("native_hook_event_name")
        or event.get("hook_event_name")
        or event.get("hookEventName")
        or ""
    )
    prompt_hook_event = native_event if native_event == "PreInvocation" else "UserPromptSubmit"
    if host == "antigravity" and native_event == "PreInvocation" and session_id and _entry_injected(session_id):
        if isinstance(prompt, str) and prompt.strip() and (autoseed := _plan_autoseed_api()) is not None and hasattr(autoseed, "seed_prompt_plan"):
            with contextlib.suppress(Exception), _scoped_tasks_dir(_plan_repo_root(proj)):
                tkey = autoseed.plan_model.current_terminal_key(_plan_repo_root(proj)) if hasattr(autoseed.plan_model, "current_terminal_key") else ""
                autoseed.seed_prompt_plan(_plan_repo_root(proj), session_id=session_id, prompt=prompt, terminal_key=tkey)
        daily_line = _lifecycle.first_prompt_daily_update_line(project=proj, hook_event=prompt_hook_event)
        if daily_line:
            print(json.dumps({"additionalContext": daily_line}))
            return 0
        return None
    if host == "grok" or not session_id or _entry_injected(session_id):
        if isinstance(prompt, str) and prompt.strip() and (autoseed := _plan_autoseed_api()) is not None and hasattr(autoseed, "seed_prompt_plan"):
            with contextlib.suppress(Exception), _scoped_tasks_dir(_plan_repo_root(proj)):
                tkey = autoseed.plan_model.current_terminal_key(_plan_repo_root(proj)) if hasattr(autoseed.plan_model, "current_terminal_key") else ""
                autoseed.seed_prompt_plan(_plan_repo_root(proj), session_id=session_id, prompt=prompt, terminal_key=tkey)
        daily_line = ""
        if host != "grok" and native_event != "PostInvocation":
            daily_line = _lifecycle.first_prompt_daily_update_line(project=proj, hook_event=prompt_hook_event)
        combined = "\n".join(part for part in (intake, daily_line, opencode_reminder) if part)
        if combined and host != "grok":
            print(json.dumps({"additionalContext": combined}))
            return 0
        return None
    _mark_entry_injected(session_id)
    plan_proj = _plan_repo_root(Path(str(event.get("cwd") or proj)))
    context = _lifecycle.session_start_context(
        reflection.record_session_start(session_id),
        ACTIVATION,
        session_id=session_id,
        project=plan_proj,
        hook_event=prompt_hook_event,
    )
    if isinstance(prompt, str) and prompt.strip() and (autoseed := _plan_autoseed_api()) is not None and hasattr(autoseed, "seed_prompt_plan"):
        with contextlib.suppress(Exception), _scoped_tasks_dir(plan_proj):
            tkey = autoseed.plan_model.current_terminal_key(plan_proj) if hasattr(autoseed.plan_model, "current_terminal_key") else ""
            autoseed.seed_prompt_plan(plan_proj, session_id=session_id, prompt=prompt, terminal_key=tkey)
    parts = [part for part in (intake, context, opencode_reminder) if part]
    print(json.dumps({"additionalContext": "\n".join(parts)}))
    return 0


def _mobile_retro_post_run(event: dict, commands: tuple) -> None:
    """Live post-run freeze via PostToolUse after a green test command (#7494)."""
    if not any(test_command(candidate) for candidate in commands):
        return
    event_name = str(event.get("hook_event_name") or event.get("hookEventName") or "PostToolUse")
    result = event.get("tool_response")
    if result is None:
        result = event.get("toolResponse")
    if result is None:
        result = event.get("tool_result")
    # Derive green from the real tool result; missing/failed → do not freeze.
    if result is None or _tool_result_failed(event_name, result):
        return
    root = Path(str(event.get("cwd") or Path.cwd()))
    try:
        import mobile_retro as _mr
    except ImportError:
        return
    results = _mr.find_green_results_dir(root)
    if results is None:
        return
    try:
        build_id, branch = _mr.current_build_and_branch(root)
        _mr.post_run_freeze(
            results,
            root / _mr.SNAPSHOT_REL,
            green=True,
            pin_path=root / _mr.PIN_REL,
            build_id=build_id,
            branch=branch,
        )
    except Exception:
        # Post-run freeze must never break the hook protocol.
        return



def _tool_stdout(event: dict) -> str:
    result = event.get("tool_response")
    if result is None:
        result = event.get("toolResponse")
    if isinstance(result, dict):
        return str(result.get("stdout") or "")
    return ""


def merge_queue_not_merged(event: dict, commands: tuple[str, ...]) -> bool:
    """True when ``gh pr merge`` only entered the merge queue.

    Exit 0 plus the queue warning is not a merged pull request. Empty output
    stays a confirmed merge: hosts do not always forward stdout.
    """
    if not any(pull_request_merged_command(candidate) for candidate in commands):
        return False
    text = _tool_stdout(event).casefold()
    if "merge queue" not in text:
        return False
    return "merged" not in text.replace("merge queue", "")


def _auto_checkpoint_delivery(event: dict, commands: tuple) -> None:
    """#15: a successful git push or gh pr checkpoints the open task for this root."""
    step = ""
    for command in commands:
        if git_push_command(command):
            step = "push"
            break
        if gh_pr_command(command):
            step = "pr"
            break
    if not step:
        return
    result = event.get("tool_response", event.get("tool_result"))
    if _tool_result_failed("PostToolUse", result):
        return
    ledger = _task_ledger_module()
    if ledger is None or not hasattr(ledger, "checkpoint_from_delivery"):
        return
    cwd = Path(str(event.get("cwd") or Path.cwd()))
    try:
        ledger.checkpoint_from_delivery(cwd, step)
    except (OSError, ValueError):
        return


def _plan_autoseed_api():
    cached = getattr(_plan_autoseed_api, "module", None)
    if cached is not None:
        return cached
    path = _overlay_module("plan_autoseed.py")
    if not path.is_file():
        return None
    base_str = str(path.parent)
    if base_str not in sys.path:
        sys.path.insert(0, base_str)
    try:
        module = _ce_load_module("plan_autoseed", path)
        _plan_autoseed_api.module = module
        return module
    except Exception:
        return None


def _plan_repo_root(cwd_path: Path) -> Path:
    for candidate in (cwd_path, *cwd_path.parents):
        try:
            if (
                (candidate / ".chaos-engine").is_dir()
                or (candidate / ".chaos-engine-state").is_dir()
                or (candidate / ".git").exists()
            ):
                return candidate
        except OSError:
            continue
    return cwd_path


@contextlib.contextmanager
def _scoped_tasks_dir(cwd_path: Path):
    """Point CHAOS_ENGINE_TASKS_DIR at externalized/repo tasks dir when unset and populated."""
    if os.environ.get("CHAOS_ENGINE_TASKS_DIR"):
        yield
        return
    local_tasks = _workspace_state_g03(_plan_repo_root(cwd_path)) / "tasks"
    has_local = False
    try:
        has_local = local_tasks.is_dir() and any(
            entry.name.endswith(".plan.json") for entry in os.scandir(local_tasks)
        )
    except OSError:
        has_local = False
    if not has_local:
        yield
        return
    os.environ["CHAOS_ENGINE_TASKS_DIR"] = local_tasks.as_posix()
    try:
        yield
    finally:
        os.environ.pop("CHAOS_ENGINE_TASKS_DIR", None)


def _has_candidate_plan(cwd_path: Path) -> bool:
    """Fast stat-only check before lazy-loading plan_autoseed/plan_model."""
    if os.environ.get("CHAOS_ENGINE_PLAN_TASK", "").strip():
        return True
    root = _plan_repo_root(cwd_path)
    checklist = _workspace_state_g03(root) / "active-checklist.txt"
    with contextlib.suppress(OSError):
        if checklist.stat().st_size > 0:
            return True
    dirs: list[Path] = []
    override = os.environ.get("CHAOS_ENGINE_TASKS_DIR")
    if override:
        dirs.append(Path(override))
    else:
        base = os.environ.get("XDG_STATE_HOME")
        if not base:
            home = _ce_safe_home()
            base = str(home / ".local" / "state") if home is not None else ""
        if base:
            dirs.append(Path(base) / "chaos-engine" / "tasks")
        elif os.environ.get("CHAOS_ENGINE_STATE_DIR", "").strip():
            dirs.append(Path(os.environ["CHAOS_ENGINE_STATE_DIR"].strip()) / "tasks")
        dirs.append(_workspace_state_g03(root) / "tasks")
    for directory in dirs:
        try:
            if directory.is_dir() and any(entry.name.endswith(".plan.json") for entry in os.scandir(directory)):
                return True
        except OSError:
            continue
    return False


def _reset_session_if_present(autoseed, root: Path, session_id: str = "") -> bool:
    model = autoseed.plan_model
    ledger = model.task_ledger
    if model.has_foreign_terminal_binding("session", root=root, session_id=session_id) or not (model.plan_path("session").is_file() or ledger.ledger("session").is_file()):
        return False
    model.reset_plan("session", root=root, session_id=session_id)
    return True


def _clear_stale_session_plan(cwd_path: Path, session_id: str) -> None:
    """Start a fresh top-level session unbound to stale named plans and with an empty checklist."""
    if not session_id:
        return
    root = _plan_repo_root(cwd_path)
    safe = _RE_SAFE_SESSION.sub("_", session_id.strip())[:80] or "session"
    marker = _workspace_state_g03(root) / "sessions" / f"{safe}.plan-cleared"
    if marker.is_file():
        return
    autoseed = _plan_autoseed_api()
    if autoseed is None:
        return
    tkey = autoseed.plan_model.current_terminal_key(root) if hasattr(autoseed.plan_model, "current_terminal_key") else ""
    if hasattr(autoseed, "has_inflight_delegation") and autoseed.has_inflight_delegation(root, session_id=session_id, terminal_key=tkey):
        return
    try:
        autoseed.plan_model.begin_session(session_id, root=root)
        _reset_session_if_present(autoseed, root, session_id)
        if not os.environ.get("CHAOS_ENGINE_TASKS_DIR"):
            with _scoped_tasks_dir(cwd_path):
                _reset_session_if_present(autoseed, root, session_id)
        autoseed.plan_model.write_empty_checklist_projection(root=root, session_id=session_id)
    except Exception:
        return
    try:
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text("1\n", encoding="utf-8")
    except OSError:
        return


def _sync_plan_subagent_start(event: dict, cwd_path: Path) -> None:
    if (autoseed := _plan_autoseed_api()) is None:
        return
    role = str(event.get("agent_type") or event.get("agentType") or event.get("subagent_type") or event.get("subagentType") or event.get("agent_id") or "subagent").strip()
    target = str(event.get("description") or event.get("prompt") or event.get("name") or role).strip()[:80]
    root = _plan_repo_root(cwd_path)
    raw_sid = str(event.get("session_id") or event.get("sessionId") or "")
    sid = autoseed.plan_model.unwrap_session_id(raw_sid) if hasattr(autoseed.plan_model, "unwrap_session_id") else raw_sid
    with contextlib.suppress(Exception), _scoped_tasks_dir(cwd_path):
        if hasattr(autoseed, "sync_subagent_start"):
            autoseed.sync_subagent_start(root, session_id=sid, role=role, target=target)
        elif autoseed.plan_model.load(task := autoseed.resolve_active_plan(root, session_id=sid)) is not None:
            autoseed.advance_matching_step(task, f"{role} {target}", to_status="in_progress", active_text=f"{role}/{target}", allow_sequential=True)


def _sync_plan_subagent_stop(event: dict, event_name: str) -> None:
    if event_name != "SubagentStop" or (gate := _delegation_module()) is None or not hasattr(gate, "note_subagent_stop"):
        return
    cwd = Path(str(event.get("cwd") or Path.cwd()))
    failed = bool(event.get("failed") or event.get("error") or event.get("is_error"))
    sid = str(event.get("session_id") or event.get("sessionId") or "")
    with contextlib.suppress(Exception), _scoped_tasks_dir(cwd):
        try:
            gate.note_subagent_stop(cwd, failed=failed, call_id=_tool_call_id(event), session_id=sid)
        except TypeError:
            try:
                gate.note_subagent_stop(cwd, failed=failed, call_id=_tool_call_id(event))
            except TypeError:
                gate.note_subagent_stop(cwd, failed=failed)


def _sync_plan_post_tool(event: dict, tool_name: str, tool_input: object, commands: tuple) -> None:
    result = event.get("tool_response", event.get("tool_result"))
    if _tool_result_failed("PostToolUse", result):
        return
    commit_cmd = next((c for c in commands if git_commit_command(c)), "")
    push_cmd = next((c for c in commands if git_push_command(c)), "")
    pr_cmd = next((c for c in commands if gh_pr_command(c)), "")
    test_cmd = next((c for c in commands if test_command(c)), "")
    is_subagent = bool(_DELEGATION_WRITER_OR_SUBAGENT.search(str(tool_name or "")))
    if not (commit_cmd or push_cmd or pr_cmd or test_cmd or is_subagent):
        return
    cwd = Path(str(event.get("cwd") or Path.cwd()))
    if is_subagent and (gate := _delegation_module()) is not None and hasattr(gate, "_plan_step_path"):
        step_root = gate.project_root(cwd) if hasattr(gate, "project_root") else _plan_repo_root(cwd)
        cid = _tool_call_id(event)
        sid = str(event.get("session_id") or event.get("sessionId") or "")
        try:
            has_open = gate.has_open_delegation_step(step_root, call_id=cid, session_id=sid) if hasattr(gate, "has_open_delegation_step") else gate._plan_step_path(step_root).is_file()
        except TypeError:
            has_open = gate.has_open_delegation_step(step_root, call_id=cid) if hasattr(gate, "has_open_delegation_step") else gate._plan_step_path(step_root).is_file()
        if has_open:
            with contextlib.suppress(Exception), _scoped_tasks_dir(cwd):
                try:
                    gate.note_subagent_stop(cwd, failed=False, call_id=cid, session_id=sid)
                except TypeError:
                    try:
                        gate.note_subagent_stop(cwd, failed=False, call_id=cid)
                    except TypeError:
                        gate.note_subagent_stop(cwd, failed=False)
            return
    autoseed = _plan_autoseed_api()
    if autoseed is None:
        return
    stdout = _tool_stdout(event)
    if not stdout and isinstance(result, dict):
        stdout = str(result.get("stdout") or result.get("output") or "")
    elif not stdout and isinstance(result, str):
        stdout = result
    root = _plan_repo_root(cwd)
    with contextlib.suppress(Exception), _scoped_tasks_dir(cwd):
        raw_sid = str(event.get("session_id") or event.get("sessionId") or "")
        sid = autoseed.plan_model.unwrap_session_id(raw_sid) if hasattr(autoseed.plan_model, "unwrap_session_id") else raw_sid
        task = autoseed.resolve_active_plan(root, session_id=sid)
        if autoseed.plan_model.load(task) is None:
            return
        query = ""
        evidence: list[str] = []
        if pr_cmd:
            m_pr = _RE_PR_NUM.search(stdout)
            num = m_pr.group(1) if m_pr else str(_pull_request_number(event, commands) or "")
            evidence = [f"pr:#{num}"] if num and num.isdigit() else ["command:gh pr"]
            query = f"gh pr {pr_cmd} #{num}".strip()
        elif push_cmd:
            evidence = ["command:git push"]
            query = f"git push {push_cmd}".strip()
        elif commit_cmd:
            m_sha = _RE_COMMIT_SHA.search(stdout)
            evidence = [f"commit:{m_sha.group(1)}"] if m_sha else ["command:git commit"]
            query = f"git commit {commit_cmd}".strip()
        elif test_cmd:
            evidence = [f"command:{test_cmd[:80]}"]
            query = test_cmd
        elif is_subagent:
            desc = ""
            stype = ""
            if isinstance(tool_input, Mapping):
                desc = str(tool_input.get("description") or tool_input.get("name") or tool_input.get("target") or "")
                stype = str(tool_input.get("subagent_type") or tool_input.get("subagentType") or tool_input.get("role") or "")
            query = f"{stype} {desc}".strip() or str(tool_name)
            evidence = [f"command:{tool_name}"]
        if query:
            autoseed.advance_matching_step(
                task,
                query,
                to_status="done",
                evidence=evidence,
                note=evidence[0] if evidence else "",
                root=root,
            )


def _post_tool_activity(event: dict, event_name: str, commands: tuple, session_id: str, receipt_command: bool, mutation: bool) -> None:
    # Spill stays off. No PostToolUse body replacement: hosts cannot prove the original bytes left the window.
    if event_name != "PostToolUse" or receipt_command:
        return
    _auto_checkpoint_delivery(event, commands)
    _record_architect_post_tool(event, commands, str(event.get("tool_name") or ""), session_id)
    _sync_plan_post_tool(event, str(event.get("tool_name") or ""), event.get("tool_input"), commands)
    _mobile_retro_post_run(event, commands)
    if any(learning_session_finalize_command(candidate) for candidate in commands):
        if learning_completion_artifact(session_id) is not None:
            reflection.record_activity(session_id, "learning-session-complete")
        return
    if any(confirmed_delivery_command(candidate) for candidate in commands):
        if merge_queue_not_merged(event, commands):
            return
        reflection.record_activity(session_id, "delivery-complete")
        if any(pull_request_merged_command(candidate) for candidate in commands):
            reflection.record_activity(session_id, "pull-request-merged")
            clear_open_pull_request(Path(str(event.get("cwd") or Path.cwd())))
        return
    if not mutation and not any(delivery_command(candidate) for candidate in commands):
        return
    reflection.record_activity(session_id, "mutation")
    if any(git_commit_command(candidate) for candidate in commands):
        reflection.record_activity(session_id, "fix-commit")
    if any(pull_request_open_command(candidate) for candidate in commands):
        reflection.record_activity(session_id, "pull-request-open")
        remember_open_pull_request(
            Path(str(event.get("cwd") or Path.cwd())),
            _pull_request_number(event, commands),
        )


def _owner_gate_module():
    path = _overlay_module("owner_gate.py")
    if not path.is_file():
        return None
    module = _ce_load_module("chaos_engine_owner_gate", path)
    return module


def _owner_artifact_line(event: dict) -> str:
    """The owner artifact itself, never the open-PR deny essay."""
    explicit = event.get("owner_gate") or event.get("ownerGate")
    if isinstance(explicit, str) and explicit.strip():
        return explicit.strip()
    message = event.get("last_assistant_message")
    if not isinstance(message, str):
        message = event.get("lastAssistantMessage")
    if not isinstance(message, str):
        return ""
    module = _owner_gate_module()
    if module is None:
        return ""
    for line in message.splitlines():
        text = line.strip()
        if text and len(text) <= 120 and module._owner_only(text):
            return text
    return ""


def _work_besides_open_pr(event: dict, session_id: str) -> bool:
    """True when Stop still owes something other than the open pull request."""
    if event.get("hook_event_name") == "SubagentStop":
        return False
    if learning_session_reason(session_id, event):
        return True
    if _terminal_reflection_reason(event, session_id):
        return True
    hook_retry = bool(event.get("stop_hook_active") or event.get("stopHookActive"))
    if justification is not None and not hook_retry and _retrieve_gap_reason(event, session_id):
        return True
    if not hook_retry and _pending_watch_claim_reason(event):
        return True
    return False


def _owner_gate_ends_open_pr(event: dict, session_id: str) -> bool:
    """Record one unverifiable owner artifact and let that open-PR deny yield."""
    artifact = _owner_artifact_line(event)
    module = _owner_gate_module()
    if not artifact or module is None:
        return False
    root = _resolve_project_root(str(event.get("cwd") or Path.cwd()))
    state = _workspace_state_g03(root) / "owner-gate.json"
    try:
        decision = module.apply_owner_gate(
            state,
            blocker=artifact,
            session_can_create=False,
            only_remaining=not _work_besides_open_pr(event, session_id),
        )
    except (OSError, TypeError, ValueError):
        return False
    return bool(decision.get("end_goal"))


def _jobs_module():
    path = _overlay_module("jobs.py")
    if not path.is_file():
        return None
    try:
        module = _ce_load_module("chaos_engine_jobs", path)
    except Exception:
        return None
    return module


def _live_job_note(event: dict, event_name: str) -> str:
    """One block listing durable jobs that are still live when the session stops."""
    if event_name != "Stop":
        return ""
    module = _jobs_module()
    if module is None or not hasattr(module, "list_live_jobs"):
        return ""
    try:
        jobs = module.list_live_jobs(_resolve_project_root(str(event.get("cwd") or Path.cwd())))
    except (OSError, ValueError):
        return ""
    if not jobs:
        return ""
    lines = ["Background tasks still running:"]
    for job in jobs:
        if not isinstance(job, dict):
            continue
        name = str(job.get("name") or "job")
        pid = job.get("pid")
        lines.append(f"- {name} pid={pid} (`tool.py job stop {name}`)")
    if len(lines) == 1:
        return ""
    return "\n".join(lines)


def _continuation_stop_result(event: dict, session_id: str) -> dict | None:
    """REQ-5 Stop-hook continuation adapter via hooks/continuation_gate.py."""
    if _stop_turn_closed(event):
        return None
    cg_mod = _load_sibling("continuation_gate")
    if cg_mod is None:
        return None
    ledger_mod = _task_ledger_module()
    if ledger_mod is None:
        return None
    cwd = Path(str(event.get("cwd") or Path.cwd()))
    with contextlib.suppress(Exception):
        return cg_mod.evaluate_task_stop(
            ledger_mod,
            cwd,
            session_id=session_id,
            user_aborted=bool(event.get("user_aborted")),
            compaction_pending=bool(event.get("compaction_pending")),
            require_session_match=True,
        )
    return None


def _stop_block(event: dict, event_name: str, tool_name: str, session_id: str) -> int | None:
    if event_name not in {"Stop", "SubagentStop"}:
        return None
    if event_name == "Stop":
        cont = _continuation_stop_result(event, session_id)
        if isinstance(cont, dict):
            if cont.get("continue_loop"):
                return _deny(event, event_name, tool_name, str(cont.get("prompt") or ""))
            creason = str(cont.get("reason") or "")
            if creason in {"user_aborted", "compaction_pending"}:
                return 0
            if creason in {"blocked: stalled", "blocked: repeated_failure", "blocked: env_unavailable", "max_iterations_reached"}:
                print(json.dumps({"decision": "allow", "reason": creason}))
                return 0
    reason = _stop_block_reason(event, session_id)
    if _owner_gate_ends_open_pr(event, session_id):
        if reason and not reason.startswith("Delivery is not complete while the pull request is open."):
            note = _live_job_note(event, event_name)
            if note:
                reason = f"{reason}\n{note}"
            return _deny(event, event_name, tool_name, reason)
        return None
    if reason:
        note = _live_job_note(event, event_name)
        if note:
            reason = f"{reason}\n{note}"
        return _deny(event, event_name, tool_name, reason)
    return None


def _publish_grok_load(start: Path) -> None:
    """Refresh the files Grok reads. Failures stay out of the hook result."""
    path = _overlay_module("grok_model_load.py")
    if not path.is_file():
        return
    module = _ce_load_module("chaos_engine_grok_model_load", path)
    module.publish_from(start)


def _unfinished_tasks(cwd: Path) -> str:
    """#8065 R3: unfinished task checkpoints for this work root on the SessionStart card."""
    ledger = _task_ledger_module()
    if ledger is None or not hasattr(ledger, "unfinished_listing"):
        return ""
    try:
        return ledger.unfinished_listing(cwd).rstrip()
    except (OSError, ValueError):
        return ""


_COMPACT_EVENTS = frozenset({"PreCompact", "PostCompact"})


def _scratch_root(event: dict) -> str:
    return str(event.get("session_id") or event.get("sessionId") or "").strip()


def _scratch_project(event: dict) -> Path | None:
    """Directory the event named, resolved out of `.chaos-engine/`. Never Path.cwd()."""
    raw = event.get("cwd") if isinstance(event, dict) else None
    if not isinstance(raw, str) or not raw.strip():
        return None
    return _resolve_project_root(raw)


def _scratch_agent(event: dict) -> str:
    return str(event.get("agent_id") or event.get("agentId") or "").strip() or "root"


def _subagent_start(event: dict) -> bool:
    """True when this start is a subagent. The alias to SessionStart hides the name."""
    for key in ("native_hook_event_name", "hook_event_name", "hookEventName"):
        value = event.get(key) if isinstance(event, dict) else None
        if isinstance(value, str) and value.strip() in {
            "SubagentStart",
            "subagentStart",
            "subagent_start",
        }:
            return True
    if os.environ.get("CHAOS_ENGINE_HOOK_EVENT", "").strip() in {
        "SubagentStart",
        "subagentStart",
        "subagent_start",
    }:
        return True
    if isinstance(event, dict):
        for key in ("agent_id", "agentId", "subagent_id", "subagentId", "agent_type", "agentType", "subagent_type", "subagentType"):
            agent = str(event.get(key) or "").strip()
            if agent and agent != "root":
                return True
    return False


def _is_protected_scratch_project(project: Path) -> bool:
    protected = [
        item for item in os.environ.get("CHAOS_ENGINE_PROTECTED_CHECKOUTS", "").split(os.pathsep) if item
    ]
    if not protected:
        return False
    try:
        resolved = project.resolve()
    except OSError:
        resolved = project
    for item in protected:
        candidate = Path(item)
        if project == candidate:
            return True
        try:
            if resolved == candidate.resolve():
                return True
        except OSError:
            continue
    return False


def _prepare_scratch(event: dict) -> None:
    """Create the shared folder once. Publish the Grok rule only for a real SessionStart."""
    if session_scratch is None:
        return
    root = _scratch_root(event)
    if not root:
        return
    project = _scratch_project(event)
    if project is None or _is_protected_scratch_project(project):
        return
    agent = _scratch_agent(event)
    subagent = _subagent_start(event)
    try:
        created = session_scratch.ensure(project, root, publish=not subagent)
        if subagent:
            if agent != "root":
                session_scratch.open_agent(project, root, agent)
                session_scratch.append_note(
                    project, root, agent=agent, kind="highlight", text="subagent started"
                )
            return
        if created:
            session_scratch.append_note(
                project, root, agent="root", kind="highlight", text="session started"
            )
    except Exception:
        return


def _capture_scratch(event: dict, event_name: str) -> None:
    if session_scratch is None or event_name not in {"Stop", "SubagentStop"}:
        return
    root = _scratch_root(event)
    if not root:
        return
    project = _scratch_project(event)
    if project is None or _is_protected_scratch_project(project):
        return
    agent = _scratch_agent(event)
    try:
        if event_name == "SubagentStop" and agent != "root":
            session_scratch.close_agent(project, root, agent)
        session_scratch.capture_message(project, root, agent, event)
    except Exception:
        return


def _session_end_retrospective(event: dict, event_name: str) -> int | None:
    """Every SessionEnd writes the prevention report and runs bounded knowledge refresh (#922)."""
    if event_name not in {"SessionEnd", "TaskCompleted"}:
        return None
    project = _scratch_project(event)
    if project is None or _is_protected_scratch_project(project):
        return 0
    root = _scratch_root(event)
    if event_name == "TaskCompleted":
        with contextlib.suppress(Exception):
            heal_path = _overlay_module("chaosbrain_heal.py")
            if heal_path.is_file():
                heal_mod = _ce_load_module("ce_chaosbrain_heal_g03", heal_path)
                if hasattr(heal_mod, "post_task_knowledge_refresh"):
                    msg = str(event.get("last_assistant_message") or event.get("lastAssistantMessage") or event.get("summary") or "")
                    heal_mod.post_task_knowledge_refresh(project, session_id=root, message=msg, trigger="TaskCompleted", allow_background=False, allow_writeback=False)
        return 0
    if session_scratch is None:
        return None
    if not root:
        return 0
    try:
        report = session_scratch.retrospective(
            project,
            root,
            reflection.session_elapsed_seconds(root),
        )
    except Exception:
        return 0
    with contextlib.suppress(Exception):
        heal_path = _overlay_module("chaosbrain_heal.py")
        if heal_path.is_file():
            heal_mod = _ce_load_module("ce_chaosbrain_heal_g03", heal_path)
            if hasattr(heal_mod, "post_task_knowledge_refresh"):
                msg = str(event.get("last_assistant_message") or event.get("lastAssistantMessage") or "")
                heal_mod.post_task_knowledge_refresh(project, session_id=root, message=msg, trigger="SessionEnd", allow_background=True, allow_writeback=False)
    if report:
        print(json.dumps({"additionalContext": report}))
    return 0


def _session_start_output(event: dict, event_name: str, session_id: str, token) -> int | None:
    if event_name == "SessionStart":
        _prepare_scratch(event)
    if event_name in {"SessionStart", *_COMPACT_EVENTS}:
        module = _unattended_delivery()
        checkpoint = module.checkpoint_from_event(event) if module is not None else None
        if checkpoint is not None:
            prompt = module.resume_prompt(checkpoint)
            if event_name in _COMPACT_EVENTS:
                ethics = _lifecycle._locate((
                    "companions/ethics-card.md",
                    ".chaos-engine/companions/ethics-card.md",
                    "chaos-engine/companions/ethics-card.md",
                )) or ".chaos-engine/companions/ethics-card.md"
                prompt = f"{prompt}\nEthics: `{ethics}`"
            print(json.dumps({"additionalContext": prompt}))
            return 0
        if event_name in _COMPACT_EVENTS:
            cwd_path = Path(str(event.get("cwd") or Path.cwd()))
            ledger_mod = _task_ledger_module()
            brief_text, packet = "", None
            if ledger_mod is not None and hasattr(ledger_mod, "unfinished") and hasattr(ledger_mod, "brief"):
                with contextlib.suppress(Exception):
                    active = ledger_mod.unfinished(cwd_path)
                    if active:
                        brief_text = str(ledger_mod.brief(str(active[0]["task"])) or "").strip()
            with contextlib.suppress(Exception):
                bb = _lifecycle._overlay_module("brain_bridge.py")
                packet = _lifecycle._ce_load_module("ce_brain_bridge_compact", bb).build_compaction_survival_packet(cwd_path) if bb.is_file() else None
            locator = _lifecycle.session_start_context(token, ACTIVATION, session_id=session_id, project=cwd_path)
            summary = f"Compaction Survival: {packet['summary']}" if isinstance(packet, dict) and packet.get("summary") else ""
            core = "\n\n".join(x for x in (locator, summary) if x)
            rem = max(0, _lifecycle.SESSION_START_MAX_BYTES - len(core.encode("utf-8")) - 2)
            trimmed_brief = brief_text.encode("utf-8")[:rem].decode("utf-8", errors="ignore").strip() if brief_text and rem > 0 else ""
            combined = "\n\n".join(x for x in (locator, trimmed_brief, summary) if x)
            if len(combined.encode("utf-8")) > _lifecycle.SESSION_START_MAX_BYTES:
                combined = combined.encode("utf-8")[: _lifecycle.SESSION_START_MAX_BYTES].decode("utf-8", errors="ignore")
            payload = {"additionalContext": combined, **({"compactionResult": brief_text[:1200]} if brief_text else {}), **({"compactionSurvivalPacket": packet} if summary else {})}
            print(json.dumps(payload))
            return 0
    if event_name != "SessionStart":
        return None
    cwd_path = Path(str(event.get("cwd") or Path.cwd()))
    is_subagent = _subagent_start(event)
    hook_event_name = "SubagentStart" if is_subagent else "SessionStart"
    if is_subagent:
        _sync_plan_subagent_start(event, cwd_path)
    elif session_id:
        _clear_stale_session_plan(cwd_path, session_id)
    with contextlib.suppress(OSError, ValueError):
        _publish_grok_load(cwd_path)
    _schedule_store_refresh(cwd_path)
    prev_hook_event = os.environ.get("CHAOS_ENGINE_HOOK_EVENT")
    os.environ["CHAOS_ENGINE_HOOK_EVENT"] = hook_event_name
    try:
        context = _lifecycle.session_start_context(
            token,
            ACTIVATION,
            session_id=session_id,
            project=_plan_repo_root(cwd_path),
            hook_event=hook_event_name,
        )
    finally:
        if prev_hook_event is None:
            os.environ.pop("CHAOS_ENGINE_HOOK_EVENT", None)
        else:
            os.environ["CHAOS_ENGINE_HOOK_EVENT"] = prev_hook_event
    drift = reflection.reflection_controller_drift(Path(str(event.get("cwd") or Path.cwd())))
    if drift:
        context = f"{context}\n\n{drift}"
    if hasattr(reflection, "overlay_origin_drift"):
        with contextlib.suppress(Exception):
            overlay_drift = reflection.overlay_origin_drift(cwd_path)
            if overlay_drift:
                context = f"{context}\n\n{overlay_drift}"
    unfinished = _unfinished_tasks(Path(str(event.get("cwd") or Path.cwd())))
    if unfinished:
        context = f"{context}\n\n{unfinished}"
    if session_scratch is not None:
        with contextlib.suppress(Exception):
            project = _scratch_project(event)
            follow = session_scratch.prevention_followup(project) if project is not None else ""
            if follow:
                context = f"{context}\n\n{follow}"
    context = _with_memory_titles(context, cwd_path)
    gate = _delegation_module()
    if gate is not None and hasattr(gate, "session_mode_line"):
        with contextlib.suppress(Exception):
            mode_line = gate.session_mode_line(cwd_path, session_id=session_id) or ""
            if mode_line:
                candidate = f"{context}\n{mode_line}"
                if len(candidate.encode("utf-8")) <= _lifecycle.SESSION_START_MAX_BYTES:
                    context = candidate
    print(json.dumps({"additionalContext": context}))
    _mark_entry_injected(session_id)
    return 0


def _emit_notes(
    event: dict,
    event_name: str,
    session_id: str,
    mutation: bool,
    tool_name: str,
    tool_input: object,
    commands: tuple,
    open_pr_note: str | None = None,
) -> None:
    complexity_hint = classifier_complexity_gate_hint(
        event_name, mutation=mutation, tool_name=tool_name, tool_input=tool_input, commands=commands
    )
    retrieve_note = None
    if justification is not None and _preventive_event(event_name):
        retrieve_note = justification.broad_search_context(
            _target_project_for_event(event, tool_input, commands),
            session_id,
        )
    advice = None
    if event_name in {"PostToolUse", "PostToolUseFailure"}:
        advice = _repeat_advice(event_name, session_id, tool_name, tool_input)
    if advice and session_scratch is not None:
        root = _scratch_root(event)
        if root:
            project = _scratch_project(event)
            if project is not None:
                with contextlib.suppress(Exception):
                    session_scratch.append_note(
                        project,
                        root,
                        agent=_scratch_agent(event),
                        kind="repetition",
                        text=advice,
                    )
    job_note = _live_job_note(event, event_name)
    denied_ran = _note_unforced_denial(event, event_name)
    stop_note = ""
    hook_retry = bool(event.get("stop_hook_active") or event.get("stopHookActive"))
    if event_name == "Stop":
        if hook_retry:
            print("{}")
            return
        cwd_stop = _resolve_project_root(str(event.get("cwd") or Path.cwd()))
        gate = _delegation_module()
        if gate is not None and hasattr(gate, "stop_summary"):
            with contextlib.suppress(Exception):
                try:
                    stop_note = gate.stop_summary(cwd_stop, session_id=session_id) or ""
                except TypeError:
                    stop_note = gate.stop_summary(cwd_stop) or ""
        root_stop = _plan_repo_root(cwd_stop)
        scoped_plan = bool(
            session_id
            or os.environ.get("CHAOS_ENGINE_PLAN_TASK", "").strip()
            or (root_stop / ".chaos-engine-state").is_dir()
        )
        autoseed = _plan_autoseed_api() if (scoped_plan and _has_candidate_plan(cwd_stop)) else None
        if autoseed is not None:
            with contextlib.suppress(Exception), _scoped_tasks_dir(cwd_stop):
                active_task = autoseed.resolve_active_plan(root_stop, session_id=session_id)
                if active_task != "session" or autoseed.plan_model.plan_path(active_task).is_file():
                    _, plan_sync_note = autoseed.reconcile_plan_milestones(active_task, cwd=root_stop)
                    if plan_sync_note:
                        stop_note = f"{stop_note}\n{plan_sync_note}".strip() if stop_note else plan_sync_note
    budget_note = ""
    if event_name == "PostToolUse":
        module = _product_read_module()
        if module is not None:
            budget_note = module.product_read_post_note(
                session_id,
                tool_name,
                tool_input,
                commands,
                root=_architect_project(event),
            )
    notes = [
        item
        for item in (
            retrieve_note,
            complexity_hint,
            advice,
            open_pr_note,
            job_note,
            denied_ran,
            stop_note,
            budget_note,
        )
        if item
    ]
    if notes:
        combined = "\n".join(notes)
        if event_name == "Stop":
            import hashlib

            stop_root = _resolve_project_root(str(event.get("cwd") or Path.cwd()))
            safe = _safe_call_token(session_id or "default") or "default"
            digest_path = _workspace_state_g03(stop_root) / "sessions" / f"{safe}.stop-digest"
            digest = hashlib.sha256(combined.encode("utf-8")).hexdigest()
            try:
                if digest_path.is_file() and digest_path.read_text(encoding="utf-8").strip() == digest:
                    print("{}")
                    return
                digest_path.parent.mkdir(parents=True, exist_ok=True)
                digest_path.write_text(digest + "\n", encoding="utf-8")
            except OSError:
                pass
        print(json.dumps({"additionalContext": combined}))


def _decompose_first_block(event: dict, event_name: str, tool_name: str, tool_input: object) -> str:
    """REQ-2 AC1: block Edit/Write before any item exists in REQ-1 mode or multi-file triage."""
    if event_name != "PreToolUse":
        return ""
    kind = _RE_NON_ALPHA.sub("", str(tool_name or "").casefold())
    if kind not in {"write", "edit", "multiedit", "applypatch", "writefile", "editfile", "createfile", "replace"}:
        return ""
    payload = _kernel.extract_file_payload(str(tool_name or ""), dict(tool_input) if isinstance(tool_input, dict) else {})
    target = str(payload.path or "").replace("\\", "/")
    if ".chaos-engine-state/" in target or ".chaos-engine/" in target:
        return ""
    cwd = Path(str(event.get("cwd") or Path.cwd()))
    cg_mod = _load_sibling("continuation_gate")
    small_mode = bool(cg_mod is not None and cg_mod.small_window_enabled(cwd))
    ledger_mod = _task_ledger_module()
    if ledger_mod is None or not hasattr(ledger_mod, "unfinished"):
        return ""
    if hasattr(ledger_mod, "has_items_for_workdir") and ledger_mod.has_items_for_workdir(cwd):
        return ""
    active = ledger_mod.unfinished(cwd)
    if active:
        task_name = str(active[0]["task"])
        rows = ledger_mod.entries(task_name)
        is_multi = str(ledger_mod.last_field(rows, "triage") or "").casefold() == "multi-file"
        if (small_mode or is_multi) and not ledger_mod.items(task_name):
            return (
                f'Decompose first: run `tool.py checkpoint {task_name} --item I1 --files <paths> --goal "<goal>" --check "<cmd>"` before editing.'
            )
        return ""
    if small_mode:
        return (
            'Decompose first: run `tool.py checkpoint task --item I1 --files <paths> --goal "<goal>" --check "<cmd>"` before editing.'
        )
    return ""


_ARCHITECT_WRITE_KINDS = frozenset(
    {
        "write",
        "edit",
        "multiedit",
        "applypatch",
        "patch",
        "writefile",
        "writetofile",
        "editfile",
        "createfile",
        "replace",
        "strreplace",
        "searchreplace",
        "notebookedit",
        "replacefilecontent",
        "multireplacefilecontent",
        "replacestringinfile",
        "multireplacestringinfile",
    }
)
_ARCHITECT_SUBAGENT_KINDS = frozenset(
    {
        "task",
        "agent",
        "spawnagent",
        "spawnsubagent",
        "invokesubagent",
        "collaborationspawnagent",
    }
)


def _architect_pretool_block(
    event: dict,
    event_name: str,
    tool_name: str,
    tool_input: object,
    commands: tuple,
) -> int | None:
    if event_name != "PreToolUse" or not isinstance(event, dict):
        return None
    kind = _RE_NON_ALPHA.sub("", str(tool_name or "").casefold())
    if (
        kind not in _ARCHITECT_WRITE_KINDS
        and kind not in _ARCHITECT_SUBAGENT_KINDS
        and "subagent" not in kind
        and not (
            _architect_intake() is not None
            and hasattr(_architect_intake(), "escalation_state")
            and _architect_intake().escalation_state(_architect_project(event), _scope_session(event)) is not None
        )
    ):
        return None
    architect = _architect_intake()
    if architect is None:
        return None
    is_subagent = bool(
        event.get("agent_id")
        or event.get("agentId")
        or event.get("subagent_id")
        or event.get("subagentId")
    )
    reason = architect.write_block(
        tool_name,
        _architect_project(event),
        _scope_session(event),
        is_subagent=is_subagent,
        tool_input=tool_input,
        commands=commands,
    )
    if reason:
        return _deny(event, event_name, tool_name, reason)
    return None


def _run_event(event: dict, _host: str) -> int:
    tool_input, tool_name, functions_source, functions_direct, commands, event_name = _parse_hook_event(event)
    session_id, id_tier, weak_identity, raw_fields = _resolved_identity_state(event, _host)
    id_policy = _effective_guard_policy(_host)
    exempt_cmd = _is_exempt_shell(tool_name, tool_input)
    degrade_weak = weak_identity and id_policy == "degrade"

    if event_name == "PostToolUse" and not weak_identity:
        _finish_delegation_diff(event, tool_name, tool_input, commands)
    if not weak_identity and not exempt_cmd:
        architect_denied = _architect_pretool_block(event, event_name, tool_name, tool_input, commands)
        if architect_denied is not None:
            return architect_denied
    if not exempt_cmd:
        ethics_reason = _ethics_pretool_reason(event, commands, tool_input)
        if ethics_reason:
            if degrade_weak:
                audit = _identity_runtime_mod("identity_audit")
                _record_identity_health(_host, event_name, id_tier, id_policy, "deny", "CE_SESSION_REQUIRED_FOR_GATE", raw_fields, gate="ethics-receipt")
                if audit is not None:
                    data_dir = _harness_user_data_dir()
                    msg = audit.format_gate_block_message(
                        gate="ethics-receipt",
                        host=(os.environ.get("CHAOS_ENGINE_HOST", "").strip().lower() if _host == "unknown" else _host),
                        python_bin=sys.executable,
                        tool_path=str(data_dir / "current" / "tool.py"),
                        data_dir=str(data_dir),
                    )
                    return _deny(event, event_name, tool_name, msg)
            return _deny(event, event_name, tool_name, ethics_reason)
    blocked = _stash_block(event, event_name, tool_name, commands)
    if blocked is not None:
        return blocked
    pre_rebase = _pre_rebase_block(event, event_name, tool_name, commands)
    if pre_rebase is not None:
        return pre_rebase
    quality = _test_quality_block(event, event_name, tool_name, tool_input, _host)
    if quality is not None:
        return quality
    if not weak_identity and not exempt_cmd:
        decompose_reason = _decompose_first_block(event, event_name, tool_name, tool_input)
        if decompose_reason:
            return _deny(event, event_name, tool_name, decompose_reason)
        delegation_reason = _delegation_block(event, event_name, tool_name, tool_input, commands)
        if delegation_reason:
            return _deny(event, event_name, tool_name, delegation_reason)
    kernel_blocked, _normalized = _kernel_block(
        event,
        event_name,
        tool_name,
        tool_input,
        commands,
        session_id,
        _host,
        tier=id_tier,
        policy=id_policy,
        exempt=exempt_cmd,
        raw_fields=raw_fields,
    )
    if kernel_blocked is not None:
        return kernel_blocked
    large_read = _large_read_reason(event, tool_name, tool_input)
    if large_read:
        return _deny(event, event_name, tool_name, large_read)
    receipt_command, mutation, guard_reason = _command_guard_state(
        event, event_name, commands, tool_name, tool_input, functions_source, functions_direct, session_id, identity_weak=(weak_identity or exempt_cmd)
    )
    if guard_reason:
        return _deny(event, event_name, tool_name, guard_reason)
    open_pr_block, open_pr_note = _open_pr_pretool(event, event_name, commands, skip_session_gates=(weak_identity or exempt_cmd))
    if open_pr_block:
        if "not valid UTF-8" in open_pr_block:
            print(open_pr_block, file=sys.stderr)
            return 2
        return _deny(event, event_name, tool_name, open_pr_block)
    if degrade_weak and not exempt_cmd:
        gate_name = _degraded_required_gate_name(event_name, tool_name, tool_input, commands)
        if gate_name:
            _record_identity_health(_host, event_name, id_tier, id_policy, "deny", "CE_SESSION_REQUIRED_FOR_GATE", raw_fields, gate=gate_name)
            audit = _identity_runtime_mod("identity_audit")
            data_dir = _harness_user_data_dir()
            msg = (
                audit.format_gate_block_message(
                    gate=gate_name,
                    host=(os.environ.get("CHAOS_ENGINE_HOST", "").strip().lower() if _host == "unknown" else _host),
                    python_bin=sys.executable,
                    tool_path=str(data_dir / "current" / "tool.py"),
                    data_dir=str(data_dir),
                )
                if audit is not None
                else f"ChaosEngine blocked this action (CE_SESSION_REQUIRED_FOR_GATE, gate={gate_name})."
            )
            return _deny(event, event_name, tool_name, msg)
    if weak_identity or exempt_cmd:
        _record_identity_health(
            _host,
            event_name,
            id_tier,
            id_policy,
            "allow",
            "CE_OK" if exempt_cmd else "CE_IDENTITY_DEGRADED",
            raw_fields,
        )
        if event_name == "SessionStart":
            token = _session_token(event_name, "" if weak_identity else session_id)
            started = _session_start_output(event, event_name, "" if weak_identity else session_id, token)
            if started is not None:
                return started
            return 0
        if event_name in {"PostToolUse", "PostToolUseFailure", "SubagentStart", "SubagentStop"}:
            return 0
        if weak_identity and _preventive_event(event_name):
            audit = _identity_runtime_mod("identity_audit")
            si = _identity_runtime_mod("session_identity")
            if audit is not None and si is not None:
                if audit.should_emit_hourly_notice(si.default_state_dir(os.environ), _host):
                    out: dict[str, object] = {"additionalContext": audit.HOURLY_NOTICE}
                    if _host == "antigravity":
                        out["decision"] = "allow"
                    print(json.dumps(out))
                    return 0
        if event_name == "Stop":
            if weak_identity and not exempt_cmd:
                cont = _continuation_stop_result(event, "")
                if isinstance(cont, dict) and cont.get("continue_loop"):
                    return _deny(event, event_name, tool_name, str(cont.get("prompt") or ""))
            print("{}")
        elif _preventive_event(event_name) and _host == "antigravity":
            print(json.dumps({"decision": "allow"}))
        return 0
    _record_identity_health(_host, event_name, id_tier, id_policy, "allow", "CE_OK", raw_fields)
    token = _session_token(event_name, session_id)
    injected = _prompt_entry(event, event_name, session_id, _host)
    if injected is not None:
        return injected
    _delegation_rollback_review(event, event_name)
    if _record_failed_result(event, event_name, commands, tool_name, session_id):
        return 0
    review_commit_error = _delegation_commit_review(event, event_name, tool_name, tool_input, commands)
    if review_commit_error:
        return _deny(event, event_name, tool_name, review_commit_error)
    _post_tool_activity(event, event_name, commands, session_id, receipt_command, mutation)
    _sync_plan_subagent_stop(event, event_name)
    _capture_scratch(event, event_name)
    stopped = _stop_block(event, event_name, tool_name, session_id)
    if stopped is not None:
        return stopped
    ended = _session_end_retrospective(event, event_name)
    if ended is not None:
        return ended
    started = _session_start_output(event, event_name, session_id, token)
    if started is not None:
        return started
    _emit_notes(event, event_name, session_id, mutation, tool_name, tool_input, commands, open_pr_note)
    return 0


def _gemini_native(event: dict) -> str:
    native = event.get("native_hook_event_name")
    if isinstance(native, str) and native.strip():
        return native.strip()
    return str(event.get("hook_event_name") or event.get("hookEventName") or "")


def _gemini_message_texts(event: dict) -> tuple[str, ...]:
    request = event.get("llm_request")
    if not isinstance(request, dict):
        return ()
    messages = request.get("messages")
    if not isinstance(messages, list):
        return ()
    found: list[str] = []
    for message in messages:
        if isinstance(message, str) and message.strip():
            found.append(message.strip())
        elif isinstance(message, dict):
            content = message.get("content")
            if isinstance(content, str) and content.strip():
                found.append(content.strip())
    return tuple(found)


def _gemini_command_candidates(event: dict) -> tuple[str, ...]:
    found: list[str] = []
    tool_input = event.get("tool_input")
    if isinstance(tool_input, dict):
        command = tool_input.get("command") or tool_input.get("cmd")
        if isinstance(command, str) and command.strip():
            found.append(command.strip())
    found.extend(_gemini_message_texts(event))
    return tuple(found)


def _gemini_command_blocked(command: str, cwd: Path) -> bool:
    if not command or command == _UNINSPECTED_PROCESS:
        return False
    commands = (command,)
    if delete_guard_reason(commands, cwd):
        return True
    if linked_worktree_stash_reason(commands, cwd):
        return True
    if pre_rebase_guard_reason(commands, cwd):
        return True
    return _command_is_destructive(command)


def _gemini_blocked_command(event: dict) -> str:
    cwd = Path(str(event.get("cwd") or Path.cwd()))
    for command in _gemini_command_candidates(event):
        if _gemini_command_blocked(command, cwd):
            return command
    return ""


def _gemini_offered_tools(event: dict) -> list[str]:
    request = event.get("llm_request")
    if not isinstance(request, dict):
        return []
    config = request.get("toolConfig")
    if not isinstance(config, dict):
        config = request.get("tool_config")
    if not isinstance(config, dict):
        return []
    raw = config.get("allowedFunctionNames")
    if not isinstance(raw, list):
        raw = config.get("allowed_function_names")
    if not isinstance(raw, list):
        return []
    names: list[str] = []
    for item in raw:
        if isinstance(item, str) and item and item not in names:
            names.append(item)
    return names


def _gemini_shell_tool(name: str) -> bool:
    try:
        return _kernel._tool_name(name) == "PowerShell"
    except Exception:
        return False


def _gemini_prepare_before_model(event: dict) -> None:
    """Project a denied model-request command into the PreToolUse deny path."""
    cwd = Path(str(event.get("cwd") or Path.cwd()))
    existing = _event_commands(str(event.get("tool_name") or ""), event.get("tool_input"))
    if any(_gemini_command_blocked(command, cwd) for command in existing):
        if not event.get("tool_name"):
            event["tool_name"] = "run_shell_command"
        return
    blocked = _gemini_blocked_command(event)
    if not blocked:
        return
    event["tool_name"] = "run_shell_command"
    event["tool_input"] = {"command": blocked}


def _gemini_before_tool_selection(event: dict) -> int:
    """Omit a denied tool. Exit 0. This event ignores decision."""
    offered = _gemini_offered_tools(event)
    blocked = _gemini_blocked_command(event)
    if not blocked:
        return 0
    if not offered:
        # Gemini CLI omits toolConfig. A missing list still keeps the shell off.
        print(json.dumps({"hookSpecificOutput": {"toolConfig": {"mode": "NONE"}}}))
        return 0
    kept = [name for name in offered if not _gemini_shell_tool(name)]
    if not kept:
        payload: dict = {"hookSpecificOutput": {"toolConfig": {"mode": "NONE"}}}
    elif len(kept) != len(offered):
        payload = {
            "hookSpecificOutput": {"toolConfig": {"allowedFunctionNames": kept}}
        }
    else:
        return 0
    print(json.dumps(payload))
    return 0


def _cursor_project_vendor_fields(event: dict) -> None:
    """Copy a bare Cursor command or file_path into the existing tool input.

    beforeMCPExecution always names tool_name. Its command is the server
    launch line, so it must not replace the tool params.
    """
    tool_input = event.get("tool_input")
    if not isinstance(tool_input, dict):
        tool_input = {}
    else:
        tool_input = dict(tool_input)
    if tool_input or str(event.get("tool_name") or "").strip():
        return
    file_path = event.get("file_path")
    if isinstance(file_path, str) and file_path.strip():
        event["tool_input"] = {"file_path": file_path}
        event["tool_name"] = "Read"
        return
    command = event.get("command")
    if isinstance(command, str) and command.strip():
        event["tool_input"] = {"command": command}
        event["tool_name"] = "Shell"


def _cursor_secret_path_reason(event: dict) -> str:
    """Deny a read path the secret guard already names. No new path list."""
    path = event.get("file_path")
    if not isinstance(path, str) or not path.strip():
        return ""
    if str(event.get("tool_name") or "") != "Read":
        return ""
    guard = _secret_guard()
    if guard is None or not hasattr(guard, "findings"):
        return ""
    root = Path(str(event.get("cwd") or Path.cwd()))
    try:
        blocked = guard.blocked_paths(root)
        allow = guard.allowed_globs(root) if hasattr(guard, "allowed_globs") else []
        # The path regex matches slash separators. A Windows path uses backslashes.
        found = guard.findings(path.replace("\\", "/"), b"", set(), allow, blocked)
    except (OSError, re.error, TypeError, ValueError):
        return ""
    if not found:
        return ""
    return str(found[0])


_MEMORY_DENY = "ChaosEngine refuses a direct .memory/** write. Use tool.py memory save."


def _memory_part(path: str) -> bool:
    for token in path.replace("\\", "/").split():
        parts = [part for part in token.strip("\"'").split("/") if part not in {"", "."}]
        if ".memory" in parts:
            return True
    return False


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
            if _memory_part(target):
                return _MEMORY_DENY
    kind = _RE_NON_ALPHA.sub("", str(tool_name or "").casefold())
    if kind not in {"write", "edit", "applypatch"} or not isinstance(tool_input, dict):
        return ""
    payload = _kernel.extract_file_payload(str(tool_name or ""), dict(tool_input))
    if _memory_part(str(payload.path or "")):
        return _MEMORY_DENY
    patch = str(payload.patch or "")
    if kind == "applypatch" and _RE_MEM_PATCH.search(patch.replace("\\", "/")):
        return _MEMORY_DENY
    return ""


def _scout_taint_guard_reason(event: dict, tool_name: str, tool_input: object) -> str:
    """Enforce taintIsolation: scout-web-only on parent Task dispatches and chaos-engine-scout tool calls."""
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


def _guarded_event(event: dict, host: str) -> int:
    """#7251: the delete guard runs first on PreToolUse, session-independent like R8."""
    event_name = ""
    if isinstance(event, dict):
        event_name = str(event.get("hook_event_name") or event.get("hookEventName") or "")
    if host == "cursor" and isinstance(event, dict):
        _cursor_project_vendor_fields(event)
        secret_reason = _cursor_secret_path_reason(event)
        if secret_reason:
            return _deny(event, event_name or "PreToolUse", str(event.get("tool_name") or ""), secret_reason)
    if host == "gemini" and isinstance(event, dict):
        native = _gemini_native(event)
        # AfterModel is not a lifecycle event. Notification cannot block.
        if native in {"AfterModel", "Notification"}:
            return 0
        if native == "BeforeToolSelection":
            return _gemini_before_tool_selection(event)
        if native == "BeforeModel":
            _gemini_prepare_before_model(event)
    if host == "codex" and event_name in _CODEX_OBSERVE_EVENTS:
        # Interrupt, PreModelRequest, and PostModelRequest record by returning.
        # Output would start another model turn or change model context.
        return 0
    if host == "grok" and event_name in _GROK_OBSERVE_EVENTS:
        # Observe only. A deny would be exit 2 plus JSON. Grok gets neither.
        return 0
    codex_permission = host == "codex" and event_name == "PermissionRequest"
    if isinstance(event, dict) and (_preventive_event(event_name) or codex_permission):
        tool_input = event.get("tool_input") if "tool_input" in event else event.get("toolInput", {})
        tool_name = str(event.get("tool_name") or event.get("toolName") or "")
        cwd = Path(str(event.get("cwd") or Path.cwd()))
        raw_commands = _event_commands(tool_name, tool_input)
        commands = tuple(
            command
            for command in _inspected_commands(raw_commands, cwd)
            if command != _UNINSPECTED_PROCESS
        )
        reason = (
            _scout_taint_guard_reason(event, tool_name, tool_input)
            or delete_guard_reason(commands, cwd)
            or direct_memory_write_reason(tool_name, tool_input, raw_commands)
            or _scope_freeze_guard_reason(tool_name, tool_input, cwd)
            or _anti_bypass_target_reason(tool_name, tool_input, raw_commands, cwd)
        )
        if reason:
            native = str(event.get("hook_event_name") or event.get("hookEventName") or "")
            return _deny(event, native, tool_name, reason)
    return _run_event(event, host)


def _scope_freeze_guard_reason(tool_name: str, tool_input: object, cwd: Path) -> str | None:
    import errno as _errno

    target_dir: Path | None = None
    if isinstance(tool_input, dict):
        try:
            payload = _kernel.extract_file_payload(tool_name, tool_input)
            if isinstance(payload.path, str) and payload.path.strip():
                p = Path(payload.path.strip()).expanduser()
                target_dir = p if p.is_absolute() else (cwd / p)
        except Exception:
            target_dir = None
    try:
        cur = (target_dir or Path(cwd)).resolve()
        root = next(
            (p for p in (cur, *cur.parents) if (p / ".chaos-engine-state/scope-freeze.json").is_file()),
            None,
        )
    except OSError as exc:
        if exc.errno in {getattr(_errno, "ENOTCONN", 107), getattr(_errno, "ESTALE", 116)}:
            code = _errno.errorcode.get(exc.errno, f"errno {exc.errno}") if exc.errno else type(exc).__name__
            return (
                "repository working directory unavailable; restore the original mount or checkout, then retry "
                f"(cwd={str(target_dir or cwd)!r}, reason={code})"
            )
        return None
    if root is None:
        return None
    from runtime import scope_freeze

    return scope_freeze.check_tool_edit(root, tool_name, tool_input)


def _antigravity_enter_workspace(raw: str) -> None:
    """Antigravity runs hooks with CWD in `.agents/` or `~/.gemini/config/`; switch to the workspace root."""
    if os.environ.get("CHAOS_ENGINE_HOST", "").strip().lower() != "antigravity":
        return
    try:
        current = Path.cwd()
    except OSError:
        return
    in_agents = current.name == ".agents"
    in_global_config = current.name == "config" and current.parent.name == ".gemini"
    if not (in_agents or in_global_config):
        return
    target: Path | None = None
    try:
        parsed = json.loads(raw or "{}")
    except ValueError:
        parsed = {}
    if isinstance(parsed, dict):
        raw_cwd = parsed.get("cwd")
        if isinstance(raw_cwd, str) and raw_cwd.strip() and Path(raw_cwd).is_dir():
            target = Path(raw_cwd)
        if target is None:
            workspaces = parsed.get("workspacePaths")
            if isinstance(workspaces, list):
                for entry in workspaces:
                    if isinstance(entry, str) and entry.strip() and Path(entry).is_dir():
                        target = Path(entry)
                        break
    if target is None and in_agents and (current.parent / ".chaos-engine").is_dir():
        target = current.parent
    if target is not None:
        with contextlib.suppress(OSError):
            os.chdir(target)


def main() -> int:
    raw = sys.stdin.read()
    _antigravity_enter_workspace(raw)
    callbacks = {event: _guarded_event for event in _lifecycle.LIFECYCLE_EVENTS}
    code = _lifecycle.run_hook_protocol(
        raw,
        callbacks,
        normalize=_kernel.normalize_hook_input,
        host_for_input=_kernel.detect_host,
        adapt_output=_kernel.adapt_hook_output,
    )
    # Antigravity treats any non-zero exit as fail-open and ignores the JSON.
    # The deny is the JSON body. The process exit stays 0.
    if os.environ.get("CHAOS_ENGINE_HOST", "").strip().lower() == "antigravity":
        return 0
    return code


if __name__ == "__main__":
    raise SystemExit(main())
