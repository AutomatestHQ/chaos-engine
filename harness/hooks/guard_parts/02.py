from __future__ import annotations
def _language_commands(lang: str, body: str) -> tuple[tuple[str, ...], str]:
    if lang in _PY_LANGS:
        return _python_process_commands(body)
    if lang in _JS_LANGS:
        return _js_process_commands(body)
    if lang in {"perl", "ruby"}:
        return _script_process_commands(body)
    return (body,) if body.strip() else (), ""
def _b64(blob: str, encoding: str) -> str | None:
    import base64
    compact = "".join(blob.split())
    if not compact or len(compact) > 200_000:
        return None
    try:
        text = base64.b64decode(compact, validate=True).decode(encoding)
    except (ValueError, UnicodeError):
        return None
    if encoding.startswith("utf-16") and (not text.strip() or "\x00" in text):
        return None
    return text
def _printed_sub(word: str) -> str | None:
    if not (word.startswith("$(") and word.endswith(")")):
        return None
    try:
        parts = shlex.split(word[2:-1].strip())
    except ValueError:
        return None
    if not parts:
        return None
    if parts[0] == "echo":
        return " ".join(parts[1:])
    if parts[0] != "printf" or len(parts) < 2 or "%" in parts[1] and parts[1].count("%s") != len(parts[2:]):
        return parts[1] if parts[0] == "printf" and len(parts) > 1 and "%" not in parts[1] else None
    if "%" not in parts[1]:
        return parts[1]
    if parts[1].replace("%s", "") == "":
        return "".join(parts[2:])
    return None
def _expand_decoded(text: str) -> list[str]:
    return _powershell_delete_forms(text)
_OPAQUE_REASON = "name the command literally"
def _encoded_blob(arguments: list[str]) -> str | None:
    flags = ("-encodedcommand", "-enc", "-ec", "-e")
    for index, arg in enumerate(arguments):
        low = arg.casefold()
        for flag in flags:
            if low == flag and index + 1 < len(arguments):
                return arguments[index + 1]
            if low.startswith(flag + "=") or low.startswith(flag + ":"):
                return arg.split("=", 1)[-1].split(":", 1)[-1]
    return None
def _opaque_payloads(command: str, cwd: Path) -> tuple[list[str], str]:
    del cwd
    try:
        parsed = shlex.split(command, posix=True)
    except ValueError:
        parsed = []
    head, arguments = command_head(parsed) if parsed else ("", [])
    bare = head.removesuffix(".exe")
    if bare in {"pwsh", "powershell"}:
        blob = _encoded_blob(arguments)
        if blob is not None:
            decoded = _b64(blob, "utf-16-le")
            return (_expand_decoded(decoded), "") if decoded is not None else ([], _OPAQUE_REASON)
    if bare in {"bash", "sh", "zsh", "dash", "eval"}:
        script = " ".join(arguments) if bare == "eval" and arguments else _flag_value(arguments, ("-c", "--command"))
        if script and script.startswith("$("):
            decoded = _printed_sub(script)
            return (_expand_decoded(decoded), "") if decoded is not None else ([], _OPAQUE_REASON)
        if script and script.strip():
            return _expand_decoded(script), ""
    if re.search(r"\b(?:invoke-expression|iex)\b", command, re.IGNORECASE):
        quoted = re.search(r"\b(?:invoke-expression|iex)\s+(['\"])(?P<body>.*?)\1", command, re.IGNORECASE | re.DOTALL)
        if quoted:
            return _expand_decoded(quoted.group("body")), ""
        if "$" in command or "`" in command:
            return [], _OPAQUE_REASON
    if re.search(r"\bbase64\b", command) and re.search(r"\|\s*(?:ba)?sh\b", command):
        decoded = None
        if "base64" in parsed:
            at = parsed.index("base64")
            skip = {"printf", "echo", "%s", "-n", "--"}
            candidates = [item for item in parsed[:at] if item not in skip and not item.startswith("-")]
            if candidates:
                decoded = _b64(candidates[-1], "utf-8")
        return (_expand_decoded(decoded), "") if decoded else ([], _OPAQUE_REASON)
    return [], ""
def _ast_read_path(node: ast.AST) -> str | None:
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        if node.func.attr == "split":
            return _ast_read_path(node.func.value)
        if node.func.attr in {"read_text", "read"} and isinstance(node.func.value, ast.Call) and node.func.value.args:
            return _literal_str(node.func.value.args[0])
    return None
def _python_file_argv(source: str, cwd: Path) -> tuple[list[str], str]:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return [], ""
    bindings: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            path = _ast_read_path(node.value)
            if path:
                bindings[node.targets[0].id] = path
    commands: list[str] = []
    opaque = ""
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not node.args or _py_call_kind(node.func) is None:
            continue
        target = node.args[0]
        path = bindings.get(target.id) if isinstance(target, ast.Name) else _ast_read_path(target)
        if not path:
            continue
        loaded = _read_script(path, cwd)
        if loaded and loaded.strip():
            commands.append(loaded.strip())
        else:
            opaque = opaque or _OPAQUE_REASON
    return commands, opaque
def _nested_commands(command: str, cwd: Path, depth: int) -> tuple[list[str], str]:
    if depth >= _INDIRECTION_LIMIT or not command.strip():
        return [], ""
    found: list[str] = []
    hidden = ""
    decoded, opaque = _opaque_payloads(command, cwd)
    if opaque:
        hidden = opaque
    for item in decoded:
        if item.strip() == command.strip():
            continue
        found.append(item)
        inner, item_hidden = _nested_commands(item, cwd, depth + 1)
        found.extend(inner)
        hidden = hidden or item_hidden
    for lang, body, kind in _code_bodies(command, cwd):
        if kind == "code" and lang in _PY_LANGS:
            file_cmds, file_opaque = _python_file_argv(body, cwd)
            if file_opaque:
                hidden = hidden or file_opaque
            for item in file_cmds:
                found.append(item)
                inner, item_hidden = _nested_commands(item, cwd, depth + 1)
                found.extend(inner)
                hidden = hidden or item_hidden
        if kind == "shell":
            found.append(body)
            inner, nested_hidden = _nested_commands(body, cwd, depth + 1)
            found.extend(inner)
            hidden = hidden or nested_hidden
            continue
        extracted, nested_hidden = _language_commands(lang, body)
        hidden = hidden or nested_hidden
        for item in extracted:
            found.append(item)
            inner, item_hidden = _nested_commands(item, cwd, depth + 1)
            found.extend(inner)
            hidden = hidden or item_hidden
    return found, hidden
def _inspected_commands(commands: tuple[str, ...], cwd: Path) -> tuple[str, ...]:
    """Commands plus static inner commands. Nothing here is executed."""
    inspected, _found = _inspect_command_text(commands, cwd)
    return inspected
def symmetric_argv(commands: tuple[str, ...], cwd: Path) -> tuple[str, ...]:
    """Deny and auto-allow both see the same AST-expanded argv (#1145)."""
    return _inspected_commands(commands, cwd)
def _inspect_command_text(commands: tuple[str, ...], cwd: Path) -> tuple[tuple[str, ...], str]:
    extra: list[str] = []
    hidden = ""
    for command in commands:
        if command == _UNINSPECTED_PROCESS:
            continue
        inner, command_hidden = _nested_commands(command, cwd, 0)
        extra.extend(inner)
        hidden = hidden or command_hidden
    if hidden:
        extra.append(_UNINSPECTED_PROCESS)
    return tuple(dict.fromkeys((*commands, *extra))), hidden
def functions_exec_source(tool_input: object) -> str:
    if isinstance(tool_input, str):
        return tool_input
    if isinstance(tool_input, dict):
        for key in ("input", "source", "code"):
            source = tool_input.get(key)
            if isinstance(source, str):
                return source
    return ""
def functions_exec_direct_command(tool_input: object) -> str:
    if isinstance(tool_input, dict):
        command = tool_input.get("cmd") or tool_input.get("command")
        if isinstance(command, str):
            return command
    return ""
def _event_commands(tool_name: str, tool_input: object) -> tuple[str, ...]:
    functions_source = functions_exec_source(tool_input)
    functions_direct = functions_exec_direct_command(tool_input)
    if tool_name == "functions.exec" and functions_direct:
        return (functions_direct,)
    if tool_name == "functions.exec" and functions_source:
        return wrapped_exec_commands(functions_source)
    if not isinstance(tool_input, dict):
        return ()
    command = str(tool_input.get("command") or tool_input.get("cmd") or "")
    return (command,) if command else ()
def _tool_response_payload(event: dict) -> object:
    """Return the first non-empty tool response payload across supported host keys."""
    fallback: object = None
    for key in ("tool_response", "tool_result", "toolResponse"):
        value = event.get(key)
        if value not in (None, {}, ""):
            return value
        if fallback is None and value is not None:
            fallback = value
    return fallback
def _tool_result_failed(event_name: str, result: object) -> bool:
    if event_name == "PostToolUseFailure":
        return True
    if not isinstance(result, dict):
        return False
    err = result.get("error")
    if isinstance(err, bool):
        has_error = err
    elif isinstance(err, (int, float)):
        has_error = err != 0
    elif isinstance(err, str):
        has_error = bool(err.strip())
    elif isinstance(err, (dict, list)):
        has_error = bool(err)
    else:
        has_error = False
    code = result.get("exit_code")
    if isinstance(code, str):
        code = code.strip() or None
    if code is None:
        code = result.get("exitCode")
        if isinstance(code, str):
            code = code.strip() or None
    bad_exit = isinstance(code, bool) or code not in {0, None, "0"}
    return bool(
        result.get("isError") is True
        or result.get("is_error") is True
        or result.get("interrupted") is True
        or result.get("ok") is False
        or result.get("success") is False
        or has_error
        or str(result.get("status", "")).casefold()
        in {"error", "failed", "failure", "rejected", "cancelled", "canceled", "timeout"}
        or bad_exit
    )
def _command_is_destructive(command: str) -> bool:
    if _is_gh_remote_post(command):
        return False
    if command == _UNINSPECTED_PROCESS:
        return True
    return catastrophic_posix(command) or _has_git_reset_hard(command) or _has_broad_pwsh_remove(command)
STASH_READ_ONLY = frozenset({"list", "show"})
GIT_OPTIONS_WITH_VALUE = frozenset({"-c", "-C", "--git-dir", "--work-tree", "--namespace"})
def _git_path_is_absolute(path: str) -> bool:
    if path.startswith("/") or path.startswith("\\"):
        return True
    return len(path) >= 3 and path[0].isalpha() and path[1] == ":" and path[2] in "/\\"
def _stack_git_directory(current: str, nxt: str) -> str:
    """Join git -C paths. An absolute path replaces the stack; empty leaves it."""
    if nxt == "":
        return current
    if _git_path_is_absolute(nxt) or not current:
        return nxt
    sep = "\\" if "\\" in current and "/" not in current else "/"
    return current.rstrip("/\\") + sep + nxt
STASH_R8_REASON = (
    "R8 (#6223): `git stash{sub}` mutates the stash list in the shared .git, which this "
    "checkout shares with its linked worktrees, so another session can pop or drop it. "
    "Commit to your own branch instead (`git add <paths> && git commit -m wip`, amend or reset "
    "later), and take baselines from a separate `git worktree add --detach <dir> <base-ref>`. "
    "Read-only `git stash list` / `git stash show` stay allowed."
)
def _stash_invocation(command: str) -> tuple[bool, str, str]:
    """Return (mutating stash, subcommand, -C directory) for one shell segment."""
    head, arguments = command_head(tokens(command))
    if head not in {"git", "git.exe"}:
        return False, "", ""
    directory = ""
    index = 0
    while index < len(arguments) and arguments[index].startswith("-"):
        option = arguments[index]
        if option in GIT_OPTIONS_WITH_VALUE and index + 1 < len(arguments):
            if option == "-C":
                directory = arguments[index + 1]
            index += 2
            continue
        index += 1
    if index >= len(arguments) or arguments[index] != "stash":
        return False, "", ""
    rest = [item for item in arguments[index + 1 :] if not item.startswith("-")]
    subcommand = rest[0].casefold() if rest else ""
    return subcommand not in STASH_READ_ONLY, subcommand, directory
def shares_git_directory(cwd: Path) -> bool:
    """True inside a linked worktree, or a main checkout that has linked worktrees."""
    for candidate in (cwd, *cwd.parents):
        marker = candidate / ".git"
        try:
            if marker.is_file():
                return "/worktrees/" in marker.read_text(encoding="utf-8").replace("\\", "/")
            if marker.is_dir():
                worktrees = marker / "worktrees"
                return worktrees.is_dir() and any(worktrees.iterdir())
        except OSError:
            return False
    return False
def _delete_guard():
    """#7251: core module one level up (installed `.chaos-engine/` and source `chaos-engine/`)."""
    path = _overlay_module("delete_guard.py")
    if not path.is_file():
        return None
    module = _ce_load_module("chaos_engine_delete_guard", path)
    return module
_DELETE_GUARD_HINTS = (
    "rm",
    "unlink",
    "rmdir",
    "remove-item",
    "remove ",
    "delete",
    "trash",
    "shutil",
    "git clean",
    "git reset",
    "git checkout",
    "find ",
)
_SAFE_GIT = frozenset({"status", "diff", "log", "show", "rev-parse", "branch", "remote", "help"})
def _needs_delete_guard(command: str) -> bool:
    """Load delete-guard patterns only for a delete or an unsure command (#552)."""
    if any(char in command for char in "$'\"\\`"):
        return True
    folded = command.casefold()
    if any(hint in folded for hint in _DELETE_GUARD_HINTS):
        return True
    parts = folded.split()
    if len(parts) >= 2 and parts[0].rsplit("/", 1)[-1] == "git" and parts[1] not in _SAFE_GIT:
        return True
    return False
def _positional_shell_bodies(commands: tuple[str, ...], cwd: Path) -> set[str]:
    """Raw bodies of positional shell scripts already covered directly by *commands*."""
    bodies: set[str] = set()
    for cmd in commands:
        parsed = tokens(cmd)
        if not parsed:
            continue
        head, arguments = command_head(parsed)
        lang = head.removesuffix(".exe")
        if lang not in _SHELL_LANGS:
            continue
        if _flag_value(arguments, ("-c", "--command", "-Command", "-C")) is not None:
            continue
        script = _flag_value(arguments, ("-File", "-f")) if lang in {"pwsh", "powershell"} else None
        if script is None:
            script = _positional_script(arguments, ())
        if not script:
            continue
        text = _read_script(script, cwd)
        if text:
            bodies.add(text)
    return bodies
def delete_guard_reason(commands: tuple[str, ...], cwd: Path) -> str:
    """Refuse deletes of untracked, dirty, or unpushed work (#7251); unsure parse refuses."""
    if not any(_needs_delete_guard(command) for command in commands):
        return ""
    guard = _delete_guard()
    if guard is None:
        return ""
    skip_bodies = _positional_shell_bodies(commands, cwd) if len(commands) > 1 else set()
    for command in commands:
        if command in skip_bodies:
            continue
        reason = guard.block_reason(command, cwd, cwd)
        if reason:
            return reason
    return ""
def linked_worktree_stash_reason(commands: tuple[str, ...], cwd: Path) -> str:
    for command in commands:
        for segment in _shell_statements(command):
            mutating, subcommand, directory = _stash_invocation(segment)
            if not mutating:
                continue
            target = (cwd / directory) if directory else cwd
            if shares_git_directory(target.resolve()):
                return STASH_R8_REASON.format(sub=f" {subcommand}" if subcommand else "")
    return ""
def _secret_guard():
    """Load runtime/secret_guard.py (or flat secret_guard.py) for pre-rebase checks (#266)."""
    path = _overlay_module("secret_guard.py")
    if not path.is_file():
        return None
    module = _ce_load_module("chaos_engine_secret_guard", path)
    return module
def _git_env_for_repo(repo_dir: Path) -> dict[str, str]:
    env = os.environ.copy()
    if (repo_dir / ".git").exists():
        env.pop("GIT_DIR", None)
        env.pop("GIT_WORK_TREE", None)
    return env
def _git_resolves_tree(repo_dir: Path, ref: str) -> bool:
    git_bin = _which("git")
    if not git_bin or not ref:
        return False
    try:
        completed = subprocess.run(  # nosec B603 - absolute git from which, fixed argv.
            [git_bin, "-C", str(repo_dir), "rev-parse", "--verify", "--quiet", f"{ref}^{{tree}}"],
            capture_output=True,
            text=True,
            check=False,
            env=_git_env_for_repo(repo_dir),
        )
    except OSError:
        return False
    return completed.returncode == 0
def _consume_git_subcommand(arguments: list[str]) -> tuple[str, str, list[str]]:
    directory = ""
    index = 0
    while index < len(arguments):
        option = arguments[index]
        if option == "--":
            index += 1
            break
        if option.startswith("-"):
            if option in GIT_OPTIONS_WITH_VALUE and index + 1 < len(arguments):
                if option == "-C":
                    directory = _stack_git_directory(directory, arguments[index + 1])
                index += 2
                continue
            if option.startswith("-C") and len(option) > 2:
                directory = _stack_git_directory(directory, option[2:])
            index += 1
            continue
        return directory, option.casefold(), arguments[index + 1 :]
    return directory, "", []
def _pre_rebase_targets(statement: str) -> tuple[str, list[tuple[str, str]]]:
    head, arguments = command_head(tokens(statement))
    if head not in {"git", "git.exe"}:
        return "", []
    directory, subcommand, rest = _consume_git_subcommand(arguments)
    if subcommand == "rebase":
        skip_flags = {"--abort", "--continue", "--skip", "--quit", "--edit-todo", "--show-current-patch"}
        if any(item in skip_flags for item in rest):
            return directory, []
        value_flags = {
            "--onto", "-s", "--strategy", "-X", "--strategy-option",
            "-x", "--exec", "--empty", "-C",
        }
        onto = ""
        positionals: list[str] = []
        idx = 0
        while idx < len(rest):
            tok = rest[idx]
            if tok == "--":
                positionals.extend(rest[idx + 1 :])
                break
            if tok.startswith("--onto="):
                onto = tok.split("=", 1)[1]
                idx += 1
                continue
            if tok in value_flags and idx + 1 < len(rest):
                if tok == "--onto":
                    onto = rest[idx + 1]
                idx += 2
                continue
            if tok.startswith("-"):
                idx += 1
                continue
            positionals.append(tok)
            idx += 1
        if onto:
            base = positionals[1] if len(positionals) >= 2 else "HEAD"
            return directory, [(base, onto)]
        if positionals:
            base = positionals[1] if len(positionals) >= 2 else "HEAD"
            return directory, [(base, positionals[0])]
        return directory, [("HEAD", "@{upstream}")]
    if subcommand == "merge":
        if any(item in {"--abort", "--continue", "--quit"} for item in rest):
            return directory, []
        value_flags = {
            "-s", "--strategy", "-X", "--strategy-option", "-m", "-F", "--file",
            "--into-name", "--cleanup",
        }
        positionals = []
        idx = 0
        while idx < len(rest):
            tok = rest[idx]
            if tok == "--":
                positionals.extend(rest[idx + 1 :])
                break
            if tok in value_flags and idx + 1 < len(rest):
                idx += 2
                continue
            if tok.startswith("-"):
                idx += 1
                continue
            positionals.append(tok)
            idx += 1
        return directory, [("HEAD", target) for target in positionals]
    if subcommand == "pull":
        rebase_on = any(
            tok == "-r" or tok == "--rebase" or (tok.startswith("--rebase=") and tok != "--rebase=false")
            for tok in rest
        )
        if not rebase_on or "--no-rebase" in rest:
            return directory, []
        value_flags = {
            "-s", "--strategy", "-X", "--strategy-option", "-o", "--upload-pack",
            "--depth", "-j", "--jobs",
        }
        positionals = []
        idx = 0
        while idx < len(rest):
            tok = rest[idx]
            if tok == "--":
                positionals.extend(rest[idx + 1 :])
                break
            if tok in value_flags and idx + 1 < len(rest):
                idx += 2
                continue
            if tok.startswith("-"):
                idx += 1
                continue
            positionals.append(tok)
            idx += 1
        if len(positionals) >= 2:
            remote, branch = positionals[0], positionals[1]
            return directory, [("HEAD", f"{remote}/{branch}"), ("HEAD", f"refs/remotes/{remote}/{branch}")]
        return directory, [("HEAD", "@{upstream}")]
    return directory, []
def pre_rebase_guard_reason(commands: tuple[str, ...], cwd: Path) -> str:
    """Refuse git rebase/merge/pull --rebase onto a target that deletes .gitignore or adds secrets/binaries (#266)."""
    guard = None
    for command in commands:
        for statement in _shell_statements(command):
            directory, targets = _pre_rebase_targets(statement)
            if not targets:
                continue
            if guard is None:
                guard = _secret_guard()
                if guard is None or not hasattr(guard, "pre_rebase_findings"):
                    return ""
            repo_dir = ((cwd / directory) if directory else cwd).resolve()
            for base_ref, target_ref in targets:
                if not (_git_resolves_tree(repo_dir, base_ref) and _git_resolves_tree(repo_dir, target_ref)):
                    continue
                try:
                    found = guard.pre_rebase_findings(base_ref, target_ref, cwd=repo_dir)
                except (RuntimeError, OSError):
                    continue
                if found:
                    return (
                        f"secret_guard BLOCKED pre-rebase onto {target_ref} (contents not shown): "
                        + ", ".join(found)
                    )
    return ""
def _enhancement_disposition():
    path = _overlay_module("enhancement_disposition.py")
    if not path.is_file():
        return None
    module = _ce_load_module("chaos_engine_enhancement_disposition", path)
    return module
def enhancement_errors(message: str) -> list[str]:
    """Shared close check. The repository stop hook delegates here."""
    module = _enhancement_disposition()
    if module is None:
        return ["enhancement disposition checker unavailable"]
    return list(module.enhancement_errors(message))
_IGNORED_STOP_REASONS = frozenset({
    "channel_closed",
    "shutdown",
    "user_canceled",
    "error",
    "max_invocations",
    "max_forced_invocations",
    "max_token_budget_exceeded",
    "terminal_custom_hook",
})
def _stop_turn_closed(event: dict) -> bool:
    """True when a Stop must not emit decision continue.
    ``fullyIdle: false`` and a terminal ``terminationReason`` close the turn.
    The termination field is checked before free-text ``reason``.
    """
    if event.get("fullyIdle") is False or event.get("fully_idle") is False:
        return True
    for key in ("terminationReason", "termination_reason"):
        raw = event.get(key)
        if isinstance(raw, str) and raw.strip().casefold() in _IGNORED_STOP_REASONS:
            return True
    reason = str(event.get("reason") or "").strip().casefold()
    return reason in _IGNORED_STOP_REASONS
def _in_flight_background(event: dict) -> bool:
    """True when Grok still has a shell, monitor, or subagent in flight.
    ``backgroundTasks`` is empty when nothing is running. A missing field is
    not in-flight work. ``fullyIdle: false`` is in-flight. Scheduled
    ``sessionCrons`` are later wakeups, not a running monitor.
    """
    if event.get("fullyIdle") is False or event.get("fully_idle") is False:
        return True
    for key in ("backgroundTasks", "background_tasks"):
        tasks = event.get(key)
        if isinstance(tasks, list) and tasks:
            return True
    return False
def _delegates_still_open(event: dict, session_id: str) -> bool:
    if session_scratch is None:
        return False
    try:
        return bool(session_scratch.open_agents(_scratch_project(event), session_id))
    except Exception:
        return False
def _terminal_note(event: dict) -> str:
    message = event.get("last_assistant_message")
    if not isinstance(message, str):
        message = event.get("lastAssistantMessage")
    return message if isinstance(message, str) else ""
def _terminal_note_accepted(
    message: str, *, project: Path | None = None, session_id: str = ""
) -> bool:
    if not message or not message.strip():
        return False
    folded = message.casefold()
    for label in TERMINAL_LABELS:
        if label in folded:
            continue
        pattern = _SHORT_TERMINAL_HEADINGS.get(label)
        if pattern is None or pattern.search(message) is None:
            return False
    if not enhancement_errors(message):
        if session_scratch is not None and session_scratch.note_has_valid_close(message):
            return True
        if session_id and _has_staged_triage(project, session_id):
            return True
    return False
def _activity_recorded(session_id: str, activity: str) -> bool:
    try:
        items = reflection.entries(session_id)
    except (OSError, TypeError, ValueError):
        return False
    return any(
        item.get("kind") == "task-activity" and item.get("activity") == activity
        for item in items
    )
def _active_plan_in_progress(event: dict, session_id: str) -> bool:
    """True when the session has a non-terminal active plan with in_progress steps."""
    if _activity_recorded(session_id, "delivery-complete"):
        return False
    cwd = Path(str(event.get("cwd") or Path.cwd()))
    plan_mod = _load_sibling("plan_model") if "_load_sibling" in globals() else None
    if plan_mod is None:
        overlay = Path(__file__).resolve().parents[1] / "runtime" / "plan_model.py"
        if not overlay.is_file():
            return False
        try:
            plan_mod = _ce_load_module("chaos_engine_plan_model_stop", overlay)
        except Exception:
            return False
    try:
        _nr = plan_mod.normalize_project_root(cwd) if hasattr(plan_mod, "normalize_project_root") else None
        plan_root = Path(_nr) if _nr else cwd
        tkey = plan_mod.current_terminal_key(plan_root) if hasattr(plan_mod, "current_terminal_key") else ""
        active = plan_mod.read_active_session(root=plan_root, session_id=session_id, terminal_key=tkey)
        if not isinstance(active, dict):
            return False
        bound_sid = str(active.get("sessionId") or "").strip()
        if bound_sid and session_id and bound_sid != session_id:
            return False
        task = str(active.get("task") or "").strip()
        if not task:
            return False
        plan = plan_mod.load(task)
        if not isinstance(plan, dict) and not os.environ.get("CHAOS_ENGINE_TASKS_DIR", "").strip():
            local_loaded = plan_mod._load_from_dir(task, plan_mod._state_dir_for(plan_root) / "tasks")
            if isinstance(local_loaded, dict):
                plan = local_loaded
        if not isinstance(plan, dict):
            return False
        steps = [s for s in (plan.get("steps") or []) if isinstance(s, dict)]
        return any(s.get("status") == "in_progress" for s in steps)
    except Exception:
        return False
def _terminal_unpaid(event: dict, session_id: str) -> bool:
    if str(event.get("hook_event_name") or "") == "SubagentStop":
        return False
    reason = str(event.get("reason") or "").strip().casefold()
    if reason in _IGNORED_STOP_REASONS:
        return False
    if reflection.has_valid_terminal_receipt(session_id):
        return False
    if _terminal_unpaid_msg := _terminal_note(event):
        pass
    if not reflection.has_valid_terminal_receipt(session_id) and _retrospective_note_pays(event):
        _remember_retrospective_paid(
            session_id,
            message=_terminal_unpaid_msg,
            project=Path(str(event.get("cwd") or Path.cwd())),
        )
        return False
    if _retrospective_closed(session_id, event):
        return False
    elapsed = (
        reflection.plan_elapsed_seconds(session_id)
        if hasattr(reflection, "plan_elapsed_seconds")
        else reflection.session_elapsed_seconds(session_id)
    )
    if elapsed is None or elapsed <= 3600:
        return False
    if _active_plan_in_progress(event, session_id):
        return False
    if _in_flight_background(event) or _delegates_still_open(event, session_id):
        return False
    return not _terminal_note_accepted(
        _terminal_note(event),
        project=Path(str(event.get("cwd") or Path.cwd())),
        session_id=session_id,
    )
def _terminal_reflection_reason(event: dict, session_id: str) -> str:
    """Demand the learning retrospective once, on a live Stop after one hour.
    SessionEnd still files the notes. Grok does not show a SessionEnd
    systemMessage, so the note the user reads is this turn's reply.
    A Stop while a subagent or a background task is still in flight does
    not ask (#74). ``channel_closed`` and ``shutdown`` are ignored because
    that Stop decision does not continue the turn. One demand is recorded
    for the session. A later Stop does not ask again. A valid note is still
    accepted after that demand.
    """
    if not _terminal_unpaid(event, session_id):
        if (
            str(event.get("hook_event_name") or "") != "SubagentStop"
            and str(event.get("reason") or "").strip().casefold() not in _IGNORED_STOP_REASONS
            and not reflection.has_valid_terminal_receipt(session_id)
            and _terminal_note_accepted(
                _terminal_note(event),
                project=Path(str(event.get("cwd") or Path.cwd())),
                session_id=session_id,
            )
        ):
            elapsed = (
                reflection.plan_elapsed_seconds(session_id)
                if hasattr(reflection, "plan_elapsed_seconds")
                else reflection.session_elapsed_seconds(session_id)
            )
            if elapsed is not None and elapsed > 3600:
                _remember_retrospective_paid(
                    session_id,
                    message=_terminal_note(event),
                    project=Path(str(event.get("cwd") or Path.cwd())),
                )
        return ""
    if _activity_recorded(session_id, "terminal-reflection-demanded"):
        return ""
    reflection.record_activity(session_id, "terminal-reflection-demanded")
    return (
        "Terminal reflection required. This session exceeded one hour and "
        "background work has exited. Write the learning retrospective in this "
        "reply. what can we learn from what happened so far for our harness "
        "or memory modules to avoid such failures in the future? "
        "Include what happened, why it happened, continue doing, stop doing, "
        "start doing, and next action. An actionable ChaosEngine change on the "
        "configured upstream repository needs owner approval before filing. "
        "Close with one ## Enhancements block whose bullets start with "
        "shipped:, tracked:, rejected:, or awaiting approval:. A shipped or "
        "tracked bullet still needs a GitHub URL. nothing actionable is a "
        "close with no URL only when no actionable line remains; awaiting "
        "approval: plus a non-empty draft is the other close with no URL."
    )
_PULL_REQUEST_URL = _LazyPattern(r"/pull/(\d+)\b")
def _workspace_state_g02(cwd: Path) -> Path:
    import sys
    base = cwd if isinstance(cwd, Path) else Path(cwd)
    if (base / ".chaos-engine").is_dir() or (base / "harness" / "tool.py").is_file():
        return base / ".chaos-engine-state"
    for mod_name in ("_ce_user_paths_g02", "_ce_user_paths_g03", "_ce_user_paths_g01", "_ce_user_paths_g00", "harness.runtime.user_paths", "runtime.user_paths"):
        mod = sys.modules.get(mod_name)
        if mod is not None and hasattr(mod, "workspace_state_dir"):
            return mod.workspace_state_dir(base)
    parents = Path(__file__).resolve().parents
    for cand in (
        parents[1] / "runtime" / "user_paths.py" if len(parents) > 1 else None,
        parents[2] / "runtime" / "user_paths.py" if len(parents) > 2 else None,
        parents[2] / "harness" / "runtime" / "user_paths.py" if len(parents) > 2 else None,
    ):
        if cand is not None and cand.is_file():
            mod = _ce_load_module("_ce_user_paths_g02", cand, cache=True)
            return mod.workspace_state_dir(base)
    return base / ".chaos-engine-state"
def _open_pull_request_state_path(cwd: Path) -> Path:
    return _workspace_state_g02(cwd) / "open-pull-request.json"
def _pull_request_number(event: dict, commands: tuple[str, ...]) -> int | None:
    response = event.get("tool_response") or event.get("toolResponse") or {}
    chunks: list[str] = []
    if isinstance(response, dict):
        chunks.extend(str(response.get(key) or "") for key in ("stdout", "output", "body"))
    elif isinstance(response, str):
        chunks.append(response)
    chunks.extend(commands)
    for chunk in chunks:
        match = _PULL_REQUEST_URL.search(chunk)
        if match:
            return int(match.group(1))
    return None
_GITHUB_PERMISSION_DENIED = "github-permission-denied"
_AUTO_MERGE_ARM = _LazyPattern(
    r"(?:^|[\s;|&])gh\s+pr\s+merge\b[^\n]*--auto\b",
    re.IGNORECASE,
)
_FORK_WORKFLOW_APPROVE = _LazyPattern(
    r"repos/[^\s]+/actions/runs/\d+/approve|"
    r"actions/runs/\d+/approve|"
    r"gh\s+workflow\s+run\b.*approve|"
    r"approve-fork|"
    r"actions/permissions/workflow",
    re.IGNORECASE,
)
def _merge_statement_arms_auto(statement: str) -> bool:
    """True when one ``gh pr merge`` argument is ``--auto`` or starts with ``--auto=``."""
    parsed = shell_tokens(statement)
    if not parsed or any(item in {";", "&&", "||", "|", "&"} for item in parsed):
        return False
    head, arguments = command_head(parsed)
    if head != "gh" or arguments[:2] != ["pr", "merge"]:
        return False
    return any(arg == "--auto" or arg.startswith("--auto=") for arg in arguments)
def _command_is_github_write_permission_mutation(command: str) -> bool:
    """True for auto-merge arm or fork-workflow approve mutations (#7443)."""
    text = str(command or "")
    if _AUTO_MERGE_ARM.search(text):
        return True
    if any(_merge_statement_arms_auto(part) for part in _merge_command_statements(text)):
        return True
    if _FORK_WORKFLOW_APPROVE.search(text):
        return True
    if "EnablePullRequestAutoMerge" in text:
        return True
    return False
def _tool_result_looks_like_http_403(result: object) -> bool:
    """True when a tool result reports HTTP 403 / permission denied."""
    chunks: list[str] = []
    if isinstance(result, dict):
        for key in ("stderr", "stdout", "output", "body", "message", "error"):
            chunks.append(str(result.get(key) or ""))
        code = result.get("exit_code", result.get("exitCode"))
        if code not in {0, None, "0"}:
            chunks.append(str(code))
    elif isinstance(result, str):
        chunks.append(result)
    blob = "\n".join(chunks).casefold()
    return (
        "403" in blob
        or "http 403" in blob
        or "permission denied" in blob
        or "resource not accessible" in blob
        or "must have write" in blob
    )
def remember_github_permission_denied(session_id: str, event: dict, commands: tuple[str, ...]) -> None:
    """Record a write-permission failure so the same mutation is not retried (#7443)."""
    if not session_id:
        return
    result = event.get("tool_response") or event.get("toolResponse") or event.get("tool_result")
    if not any(_command_is_github_write_permission_mutation(c) for c in commands):
        return
    if not _tool_result_looks_like_http_403(result):
        return
    reflection.record_activity(session_id, _GITHUB_PERMISSION_DENIED)
def github_permission_denied_reason(session_id: str, commands: tuple[str, ...]) -> str:
    """Block repeating auto-merge / fork-approve after HTTP 403 (#7443)."""
    if not any(_command_is_github_write_permission_mutation(c) for c in commands):
        return ""
    activities = {
        item.get("activity")
        for item in reflection.entries(session_id)
        if item.get("kind") == "task-activity"
    }
    if _GITHUB_PERMISSION_DENIED not in activities:
        return ""
    return (
        "GitHub returned HTTP 403 on auto-merge or fork-workflow approval. "
        "That is a permission failure, not a pending check. Stop; do not retry "
        "the same mutation. Ask a maintainer with write access."
    )
def remember_open_pull_request(cwd: Path, number: int | None, *, repository: str | None = None) -> None:
    """Persist a numbered pull request opened by gh pr create for later sessions.
    #7443: refuse to write a numberless mark — Stop must not demand until-merged
    without a pull request identity.
    """
    if number is None or isinstance(number, bool) or int(number) <= 0:
        return
    payload: dict[str, object] = {
        "active": True,
        "state": "open",
        "pullRequest": int(number),
    }
    if repository:
        payload["repository"] = repository
    path = _open_pull_request_state_path(cwd)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, sort_keys=True), encoding="utf-8")
    except OSError:
        return
def clear_open_pull_request(cwd: Path) -> None:
    """Drop the checkout open-PR mark after gh pr merge."""
    path = _open_pull_request_state_path(cwd)
    try:
        path.unlink(missing_ok=True)
    except OSError:
        return
def _marked_pull_request_number(cwd: Path) -> int | None:
    path = _open_pull_request_state_path(cwd)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    number = payload.get("pullRequest")
    if isinstance(number, bool) or not isinstance(number, int):
        return None
    return number
def _result_stdout(result: dict) -> str:
    chunks = (result.get("stdout"), result.get("output"))
    for item in chunks:
        if isinstance(item, str) and item.strip():
            return item
    for item in chunks:
        if isinstance(item, str):
            return item
    return ""
def _integer_argument(text: str) -> int | None:
    return int(text) if text.isdigit() else None
def _flag_number(arguments: list[str], flag: str) -> int | None:
    for index, arg in enumerate(arguments):
        if arg == flag and index + 1 < len(arguments):
            return _integer_argument(arguments[index + 1])
        if arg.startswith(flag + "="):
            return _integer_argument(arg.split("=", 1)[1])
    return None
def _positional_number(arguments: list[str]) -> int | None:
    for arg in arguments:
        number = _integer_argument(arg)
        if number is not None:
            return number
    return None
def _json_state_merged(stdout: str) -> bool:
    try:
        payload = json.loads(stdout)
    except json.JSONDecodeError:
        return False
    return isinstance(payload, dict) and str(payload.get("state") or "").casefold() == "merged"
def _observed_merge(command: str, stdout: str) -> tuple[int | None] | None:
    """A verified MERGED from watch --until-merged or gh pr view, not gh pr merge --auto.
    The tuple is the PR number in the command, or None when the command names none.
    A missing return means this command did not observe a merge.
    """
    parsed = shell_tokens(command)
    if not parsed or any(item in {";", "&&", "||", "|", "&"} for item in parsed):
        return None
    head, arguments = command_head(parsed)
    if head in {"py", "python", "python3"}:
        script = any(
            item.replace("\\", "/").casefold().endswith("watch_pr_checks.py") for item in arguments
        )
        merged_line = any(line.strip() == "MERGED" for line in stdout.splitlines())
        if script and "--until-merged" in arguments and merged_line:
            return (_flag_number(arguments, "--pr"),)
        return None
    if head == "gh" and arguments[:2] == ["pr", "view"] and _json_state_merged(stdout):
        return (_positional_number(arguments[2:]),)
    return None
def _record_observed_pull_request_merge(
    event: dict, commands: tuple[str, ...], session_id: str
) -> None:
    """#7370: watch or gh pr view reporting MERGED clears the open-PR Stop block."""
    result = event.get("tool_response")
    if result is None:
        result = event.get("toolResponse")
    if _tool_result_failed("PostToolUse", result) or not isinstance(result, dict):
        return
    stdout = _result_stdout(result)
    seen: tuple[int | None] | None = None
    for command in commands:
        seen = _observed_merge(command, stdout)
        if seen is not None:
            break
    if seen is None:
        return
    cwd = Path(str(event.get("cwd") or Path.cwd()))
    marked = _marked_pull_request_number(cwd)
    observed = seen[0]
    if marked is not None and (observed is None or marked != observed):
        return
    reflection.record_activity(session_id, "pull-request-merged")
    clear_open_pull_request(cwd)
def delivery_goal_open_pull_request(event: dict) -> bool:
    """True when this checkout still has a pull request opened by gh pr create.
    The session ledger is not required to contain ``pull-request-open``.
    A later push-only session still owes a babysit while that mark is open.
    """
    cwd = event.get("cwd")
    if not cwd:
        return False
    path = _open_pull_request_state_path(Path(str(cwd)))
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return False
    if not isinstance(payload, dict) or payload.get("active") is not True:
        return False
    if str(payload.get("state") or "").casefold() != "open":
        return False
    number = payload.get("pullRequest")
    if not (isinstance(number, int) and not isinstance(number, bool) and number > 0):
        return False
    repository = str(payload.get("repository") or "") or None
    return not out_of_scope_pull_request(Path(str(cwd)), number, repository=repository)
_OPEN_PULL_REQUEST_NAME = ".chaos-engine-state/open-pull-request.json"
_OPEN_PULL_REQUEST_CORRUPT = (
    f"{_OPEN_PULL_REQUEST_NAME} is corrupt. "
    "Remove the corrupt file so the harness can write a fresh one."
)
def _open_pull_request_corrupt_reason(cwd: Path) -> str:
    """Deny text when the open-PR mark exists but is not a JSON object."""
    path = _open_pull_request_state_path(cwd)
    if not path.is_file():
        return ""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return _OPEN_PULL_REQUEST_CORRUPT
    if not isinstance(payload, dict):
        return _OPEN_PULL_REQUEST_CORRUPT
    return ""
def _open_pull_request_reason(session_id: str, event: dict) -> str:
    """An open delivery PR is unfinished until gh pr merge is recorded.
    ``delivery-status`` does not clear the block. An active delivery goal
    with an open pull request counts even when this session never ran
    ``gh pr create``. #7443: only a numbered open-PR mark is an identity —
    activity alone or a numberless mark must not demand ``--until-merged``.
    Invalid JSON or a non-object denies Stop. A missing file does not.
    """
    cwd = event.get("cwd")
    if cwd:
        corrupt = _open_pull_request_corrupt_reason(Path(str(cwd)))
        if corrupt:
            return corrupt
    activities = {
        item.get("activity")
        for item in reflection.entries(session_id)
        if item.get("kind") == "task-activity"
    }
    if "pull-request-merged" in activities:
        return ""
    if not delivery_goal_open_pull_request(event):
        return ""
    return (
        "Delivery is not complete while the pull request is open. "
        "Babysit it until merged: classify the release note, then merge with "
        "gh pr merge --merge only after the reviews are done and their comments "
        "are applied. A skipped or neutral check outside the required set does not block. "
        "A failed, cancelled, or pending check blocks when it is required and when no check is marked required. "
        "An unmarked skip blocks. An empty check list is not success. "
        "A pending check is not success. Do not merge while a check is still "
        "running, including with --auto. Watch with "
        "scripts/agents/watch_pr_checks.py --until-merged. "
        "Do not stop on an open pull request."
    )
_READ_ONLY_TOOL_SUBCOMMANDS = frozenset({"entry", "ce-version", "retrieve"})
def _tool_subcommand(arguments: list[str], script: str) -> str:
    folded_script = script.replace("\\", "/")
    seen_script = False
    for arg in arguments:
        if not seen_script:
            if arg.replace("\\", "/") == folded_script:
                seen_script = True
            continue
        if arg.startswith("-"):
            continue
        return arg.casefold()
    return ""
def _read_only_project_tool_command(command: str, cwd: Path) -> bool:
    """True for entry, ce-version, or retrieve of this project's tool.py.
    A compound that is already catastrophic stays false so a denied ``rm``
    does not clear the retrieve debt.
    """
    if catastrophic_posix(command) or _has_git_reset_hard(command):
        return False
    parsed = tokens(command)
    if not parsed:
        return False
    head, arguments = command_head(parsed)
    lang = head.removesuffix(".exe")
    if lang not in _PY_LANGS:
        return False
    script = _positional_script(arguments, ("-W", "-X", "-m", "-Q"))
    if not script or not _is_project_tool_py(script, cwd):
        return False
    return _tool_subcommand(arguments, script) in _READ_ONLY_TOOL_SUBCOMMANDS
def _retrieve_gap_reason(event: dict, session_id: str) -> str:
    """One retrieve demand. None after a demand, a blocked project retrieve, or no debt.
    ``retrieveOwed`` is set only by a broad search. A session that has not
    searched does not owe, so Stop stays quiet. When no Graphify cache has been
    built yet, degrade gracefully as ``skipped(graphify-cache-absent)`` (#1267).
    """
    if justification is None:
        return ""
    root = justification.project_root(Path(str(event.get("cwd") or Path.cwd())))
    if justification.retrieve_blocked(root, session_id):
        return ""
    corrupt = justification.corrupt_payload_reason(root)
    if corrupt:
        return corrupt
    gap = justification.session_retrieve_gap(root, session_id)
    if not gap:
        return ""
    up_mod = justification._user_paths_rj() if hasattr(justification, "_user_paths_rj") else None
    user_scope = bool(up_mod is not None and hasattr(up_mod, "has_active_user_cli") and up_mod.has_active_user_cli(project=root))
    index_state = justification.project_index_state(root) if (user_scope and "--repo " not in gap) else "ok"
    if index_state == "missing":
        with contextlib.suppress(Exception):
            justification.record_store_outcome(
                root,
                "graphify",
                "skipped",
                "",
                "",
                getattr(justification, "GRAPHIFY_CACHE_ABSENT", "graphify-cache-absent"),
                session_id=session_id,
            )
        return ""
    return gap
_ONE_CLOSE = (
    "Learning Session: delivery is complete, and a Learning Session after every final delivery is owed. Terminal reflection required. "
    "This session exceeded one hour and background work has exited. "
    "what can we learn from what happened so far for our harness or memory "
    "modules to avoid such failures in the future? "
    "Include what happened, why it happened, continue doing, stop doing, "
    "start doing, and next action. An actionable ChaosEngine change on the "
    "configured upstream repository needs owner approval before filing. "
    "Do not write them to a local queue or into chat.\n"
    "## Enhancements\n"
    "Close with one block whose bullets start with shipped:, tracked:, "
    "rejected:, or awaiting approval:. A shipped or tracked bullet still "
    "needs a GitHub URL. nothing actionable is a close with no URL only "
    "when no actionable line remains; awaiting approval: plus a non-empty "
    "draft is the other close with no URL."
)
_NEXT_ACTION_MERGE = _LazyPattern(r"(?im)^\s*next action:\s*merge\s+pr\s+(\d+)\b")
_REVIEW_PACKET = None
def _review_packet():
    global _REVIEW_PACKET
    if _REVIEW_PACKET is not None:
        return _REVIEW_PACKET
    path = _overlay_module("review_packet.py")
    if not path.is_file():
        return None
    module = _ce_load_module("chaos_engine_review_packet_gate", path)
    _REVIEW_PACKET = module
    return module
def _one_close_reason(event: dict, session_id: str) -> str:
    """One Stop block. Learning Session and terminal reflection share this grammar."""
    project = Path(str(event.get("cwd") or Path.cwd()))
    merged = ""
    if hasattr(reflection, "preferred_stop_text"):
        with contextlib.suppress(Exception):
            merged = reflection.preferred_stop_text(project)
    if merged:
        return merged
    if session_scratch is not None:
        with contextlib.suppress(Exception):
            session_scratch.run_learning_session(project, session_id, "lesson", run=None)
    return _ONE_CLOSE
def _merge_watcher_running(event: dict, number: str) -> bool:
    tasks = event.get("backgroundTasks")
    if tasks is None:
        tasks = event.get("background_tasks")
    if not isinstance(tasks, list) or not tasks:
        return False
    blob = json.dumps(tasks)
    return "watch_pr_checks" in blob and "--until-merged" in blob and number in blob
def _auto_merge_armed(event: dict, number: str) -> bool:
    path = _workspace_state_g02(Path(str(event.get("cwd") or Path.cwd()))) / "auto-merge.json"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return False
    if not isinstance(payload, dict) or payload.get("armed") is not True:
        return False
    return str(payload.get("pullRequest")) == str(number)
def _next_action_merge_reason(event: dict) -> str:
    match = _NEXT_ACTION_MERGE.search(_terminal_note(event))
    if match is None:
        return ""
    number = match.group(1)
    if _merge_watcher_running(event, number) or _auto_merge_armed(event, number):
        return ""
    return (
        f"Next action: merge PR {number} has no merge watcher. "
        f"Hint: wait for required checks green, resolve review threads, and run "
        f"`gh pr merge {number} --merge` (or `scripts/agents/watch_pr_checks.py --pr {number} --until-merged`)."
    )
def _stop_mount_unavailable(event: dict) -> bool:
    import errno as _errno
    cwd = event.get("cwd")
    if isinstance(cwd, str) and cwd.strip():
        try:
            os.stat(cwd)
        except OSError as exc:
            if exc.errno in {getattr(_errno, "ENOTCONN", 107), getattr(_errno, "ESTALE", 116)}:
                return True
    return False
def _stop_block_reason(event: dict, session_id: str) -> str:
    if _stop_turn_closed(event) or _stop_mount_unavailable(event):
        return ""
    if event.get("hook_event_name") != "SubagentStop":
        nxt = _next_action_merge_reason(event)
        if nxt:
            return nxt
        open_reason = _open_pull_request_reason(session_id, event)
        if open_reason:
            return open_reason
    if event.get("hook_event_name") != "SubagentStop":
        loop_reason = learning_session_reason(session_id, event)
        terminal_unpaid = _terminal_unpaid(event, session_id)
        if loop_reason and terminal_unpaid:
            _remember_retrospective_demanded(session_id)
            return _one_close_reason(event, session_id)
        if loop_reason:
            _remember_retrospective_demanded(session_id)
            return loop_reason
        terminal = _terminal_reflection_reason(event, session_id)
        if terminal:
            return terminal
    hook_retry = bool(event.get("stop_hook_active") or event.get("stopHookActive"))
    if (
        justification is not None
        and event.get("hook_event_name") != "SubagentStop"
        and not hook_retry
    ):
        gap = _retrieve_gap_reason(event, session_id)
        if gap:
            root = justification.project_root(Path(str(event.get("cwd") or Path.cwd())))
            with contextlib.suppress(Exception):
                justification.note_retrieve_demanded(root, session_id)
            reflection.record_activity(session_id, "retrieve-demanded")
            return gap
    if event.get("hook_event_name") == "SubagentStop":
        if "assessment" in event and event.get("assessment") is not None:
            if not isinstance(event.get("assessment"), dict):
                return "noca-assess:assessment_evidence_invalid"
            try:
                from runtime.noca_assessor import assess as _noca_assess
                art = {k: Path(str(v)) for k, v in (event.get("artifacts") or {}).items()} if isinstance(event.get("artifacts"), dict) else {}
                rcp = {tuple(x): {} for x in (event.get("receipts") or []) if isinstance(x, (list, tuple)) and len(x) == 2}
                rep = _noca_assess(event["assessment"], receipts=rcp, artifacts=art, semantic_ok=bool(event.get("semantic_ok", True)))
                if not rep.get("ok"):
                    return f"noca-assess:{rep.get('code')}"
            except Exception:  # noqa: BLE001
                return "noca-assess:assessment_evidence_invalid"
        return ""
    if bool(event.get("stop_hook_active") or event.get("stopHookActive")):
        return ""
    return _pending_watch_claim_reason(event)
_HOOK_BLOCK_MARKERS = (
    "chaosengine rejected",
    "delegation ladder:",
    "operation boundary:",
    "impact receipt missing",
    "research receipt required",
    "decompose first:",
    "refresh first.",
    "hook blocked",
    "architect escalation active",
    "tool call denied by pre-tool hook:",
    "ce_session_required",
)
def blocked_outcome_reason(text: str) -> str | None:
    """One block reason. None when the text is a product-check failure."""
    lines = [line.strip() for line in str(text or "").splitlines() if line.strip()]
    blob = "\n".join(lines)
    folded = blob.casefold()
    if "github.com" in folded and ("failed to connect" in folded or "unable to access" in folded):
        return "Blocked: GitHub could not be reached. This is not a product-check failure."
    for line in lines:
        low = line.casefold()
        if "no upstream information" in low:
            return "Blocked: the branch has no upstream. This is not a product-check failure."
        if (
            low.startswith(("delete guard", "reflection required", "refresh first"))
            or "delete guard:" in low
            or any(marker in low for marker in _HOOK_BLOCK_MARKERS)
        ):
            return line
    return None
def _is_edit_mismatch_failure(tool_name: str, blob: str, *, errno_name: object = "") -> bool:
    """True when a non-shell edit tool failed only on snippet/target matching or ENOENT."""
    kind = re.sub(r"[^a-z]", "", str(tool_name or "").casefold())
    if kind not in _ARCH_EDIT_KINDS or kind in {"bash", "shell", "runcommand"}:
        return False
    if str(errno_name or "").strip().upper() == "ENOENT":
        return True
    low = str(blob or "").casefold()
    return any(
        marker in low
        for marker in (
            "target content not found",
            "target not found",
            "old_string not found",
            "oldstring not found",
            "not found in file",
            "does not exist",
            "no such file",
            "file not found",
            "enoent",
            "no match",
            "multiple occurrences",
            "not unique",
            "could not find",
            "exact match",
        )
    )
def classify_result_failure(
    result: object, commands: tuple[str, ...], *, tool_name: str = ""
) -> tuple[str, str | None]:
    """Classify a failed command beside the failure_class write.
    Returns ``(env-unavailable, tool)``, ``(blocked, None)``,
    ``(edit-mismatch, None)``, or ``(tool-failure, None)``.
    A block is a safety or environment stop, not a product-check failure.
    """
    payload = result if isinstance(result, dict) else {}
    exit_code = payload.get("exit_code", payload.get("exitCode"))
    if isinstance(exit_code, str) and exit_code.strip().lstrip("-").isdigit():
        exit_code = int(exit_code.strip())
    parts: list[str] = []
    for key in ("stderr", "stdout", "error", "message", "output"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            parts.append(value.strip())
    import errno as _errno
    errno_name = payload.get("errno_name", payload.get("errno", ""))
    _enotconn = getattr(_errno, "ENOTCONN", 107)
    _estale = getattr(_errno, "ESTALE", 116)
    if errno_name in (2, "2"):
        errno_name = "ENOENT"
    elif errno_name in (57, "57", 107, "107", _enotconn, str(_enotconn)):
        errno_name = "ENOTCONN"
    elif errno_name in (70, "70", 116, "116", _estale, str(_estale)):
        errno_name = "ESTALE"
    command = commands[0] if commands else ""
    blob = "\n".join(parts)
    low_blob = blob.casefold()
    tool = reflection.classify_env_unavailable(
        exit_code=exit_code,
        stderr=blob,
        errno_name=errno_name,
        command=command,
    )
    is_snippet_mm = any(
        m in low_blob
        for m in ("target content not found", "target not found", "old_string not found", "oldstring not found", "not found in file")
    )
    hard_env = (
        exit_code == 127
        or errno_name in {"ENOTCONN", "ESTALE"}
        or (not is_snippet_mm and any(m in low_blob for m in ("transport endpoint is not connected", "stale file handle", "command not found")))
    )
    is_edit_mm = _is_edit_mismatch_failure(tool_name, blob, errno_name=errno_name)
    if tool and (hard_env or not is_edit_mm):
        return "env-unavailable", tool
    if is_edit_mm:
        return "edit-mismatch", None
    _ctx_meta = "\n".join(str(payload.get(k) or "") for k in ("error", "message", "status")).casefold()
    _ctx_err = [ln.strip().casefold() for ln in str(payload.get("stderr") or "").splitlines() if ln.strip()]
    _ctx_out = str(payload.get("output") or "").strip().casefold()
    if any(m in _ctx_meta for m in ("context canceled", "context cancelled")) or _ctx_out in {"context canceled", "context cancelled", "tool-failure:context canceled", "tool-failure:context cancelled"} or any(ln in {"context canceled", "context cancelled"} or ln.endswith((": context canceled", ": context cancelled")) for ln in _ctx_err):
        return "context canceled", None
    if blocked_outcome_reason(blob):
        return "blocked", None
    return "tool-failure", None
def _architect_escalation():
    if getattr(_architect_escalation, "loaded", False):
        return _architect_escalation.module
    _architect_escalation.loaded = True
    _architect_escalation.module = None
    path = _overlay_module("architect_escalation.py")
    if not path.is_file():
        return None
    try:
        module = _ce_load_module("chaos_engine_architect_escalation", path)
    except (OSError, ImportError, SyntaxError, AttributeError):
        return None
    _architect_escalation.module = module
    return module
_ARCH_EDIT_KINDS = frozenset(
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
_EXTRA_VERIFY_MARKERS = (
    "cargo test",
    "go test",
    "scripts/ci/",
    "check_undefined_names",
    "check_repo_hygiene",
)
def _is_architect_verification_command(command: str) -> bool:
    if test_command(command):
        return True
    folded = str(command or "").casefold()
    return any(marker in folded for marker in _EXTRA_VERIFY_MARKERS)
def _failure_fingerprint(shown: dict, target: str, failure_class: str) -> str:
    for key in ("error", "stderr", "message", "stdout", "output"):
        raw = str(shown.get(key) or "").strip()
        if not raw:
            continue
        lines = [line.strip() for line in raw.splitlines() if line.strip()]
        if lines:
            head = lines[0] if len(lines) == 1 or lines[0].casefold() not in {"context canceled", "context cancelled"} else f"{lines[0]} | {lines[1]}"
            return f"{failure_class}:{head[:120]}"
    return f"{failure_class}:{target}"
def _record_architect_post_tool(
    event: dict, commands: tuple[str, ...], tool_name: str, session_id: str
) -> None:
    if not session_id:
        return
    result = event.get("tool_response", event.get("tool_result"))
    if _tool_result_failed("PostToolUse", result):
        return
    esc = _architect_escalation()
    if esc is None:
        return
    project = _architect_project(event) if callable(globals().get("_architect_project")) else Path(str(event.get("cwd") or Path.cwd()))
    kind = re.sub(r"[^a-z]", "", str(tool_name or "").casefold())
    if kind in _ARCH_EDIT_KINDS:
        tool_input = event.get("tool_input")
        target_path = ""
        try:
            payload = _kernel.extract_file_payload(
                str(tool_name or ""),
                dict(tool_input) if isinstance(tool_input, dict) else {},
            )
            target_path = str(payload.path or "").replace("\\", "/")
        except Exception:
            target_path = ""
        if ".chaos-engine-state/" not in target_path and not target_path.startswith(".chaos-engine-state"):
            with contextlib.suppress(Exception):
                esc.note_edit(project, session_id, target_path)
    if commands and any(_is_architect_verification_command(cmd) for cmd in commands):
        with contextlib.suppress(Exception):
            esc.note_verification_pass(project, session_id)
def _record_failed_result(
    event: dict, event_name: str, commands: tuple[str, ...], tool_name: str, session_id: str
) -> bool:
    result = _tool_response_payload(event)
    if event_name not in {"PostToolUse", "PostToolUseFailure"} or not _tool_result_failed(event_name, result):
        return False
    target = outcome_target(
        commands[0] if commands else "",
        tool_name,
        event.get("target") or event.get("job") or event.get("test"),
    )
    read_only = tool_name in {"Read", "Grep", "Glob", "WebSearch", "WebFetch", "Skill"} or bool(
        commands and all(read_only_diagnostic_command(command) for command in commands)
    )
    event_cwd = Path(str(event.get("cwd") or Path.cwd()))
    if commands and any(denied_reflection_retry(command, cwd=event_cwd) for command in commands):
        return False
    remember_github_permission_denied(session_id, event, commands)
    if session_scratch is not None and not read_only:
        root = _scratch_root(event)
        tool = str(tool_name or "")[:40]
        if root:
            with contextlib.suppress(Exception):
                session_scratch.append_note(
                    _scratch_project(event),
                    root,
                    agent=_scratch_agent(event),
                    kind="issue",
                    text=f"tool failure: {tool}" if tool else "tool failure",
                )
    if event.get("is_interrupt"):
        failure_class, missing_tool = "interrupted", None
        block_reason = None
        shown: dict = {}
    else:
        failure_class, missing_tool = classify_result_failure(
            result if isinstance(result, dict) else {}, commands, tool_name=tool_name
        )
        shown = result if isinstance(result, dict) else {}
        chunks = [
            str(shown.get(key) or "")
            for key in ("stderr", "stdout", "error", "message", "output")
        ]
        block_reason = blocked_outcome_reason("\n".join(chunks)) if failure_class == "blocked" else None
    reflection.record_failure(
        session_id,
        phase="tool-outcome",
        target=target,
        failure_class=failure_class,
        platform=event.get("platform") or sys.platform,
        attempted=not read_only and missing_tool is None and failure_class != "blocked",
        observation_id=event.get("tool_use_id") or event.get("toolUseId"),
        missing_tool=missing_tool,
    )
    notes: list[str] = []
    if block_reason:
        notes.append(block_reason)
    if missing_tool:
        note = reflection.env_unavailable_owner_note(session_id, missing_tool)
        if note:
            notes.append(note)
    tripped = False
    esc = _architect_escalation()
    if esc is not None and session_id:
        with contextlib.suppress(Exception):
            streak_res = esc.note_verification_failure(
                _architect_project(event) if callable(globals().get("_architect_project")) else Path(str(event.get("cwd") or Path.cwd())),
                session_id,
                tool=tool_name,
                command=commands[0] if commands else "",
                target=target,
                fingerprint=_failure_fingerprint(shown, target, failure_class),
                failure_class=failure_class,
                read_only=read_only,
                batch_id=str(event.get("turn_id") or event.get("turnId") or event.get("message_id") or event.get("messageId") or ""),
            )
            if isinstance(streak_res, dict) and streak_res.get("tripped"):
                tripped = True
                directive = str(streak_res.get("directive") or "").strip()
                if directive:
                    notes.append(directive)
    _soft_significance_capture(
        event, event_name, failed=True, denied=False, tool_name=tool_name
    )
    checkpoint = reflection.pending_checkpoint(session_id)
    if checkpoint:
        notes.append(checkpoint_reason(checkpoint, session_id))
    if notes:
        print(json.dumps({"additionalContext": "\n\n".join(notes)}))
    return bool(checkpoint or tripped)
def _unchanged_test_requested(event: dict, commands: tuple[str, ...], tool_name: str, session_id: str) -> bool:
    active_targets = {
        item.get("target")
        for item in reflection.active_entries(session_id)
        if item.get("kind") == "task-failure"
    }
    target = event.get("target") or event.get("job") or event.get("test")
    return any(
        test_command(candidate) and outcome_target(candidate, tool_name, target) in active_targets
        for candidate in commands
    )
def _uninspectable_functions_call(
    tool_name: str, tool_input: object, functions_source: str,
    functions_direct: str, commands: tuple[str, ...],
) -> bool:
    if tool_name != "functions.exec" or functions_direct:
        return False
    if not isinstance(tool_input, (str, dict)):
        return True
    if isinstance(tool_input, dict) and not functions_source:
        return True
    if _indirect_tools_use(functions_source):
        return True
    return wrapped_exec_call_count(functions_source) != len(commands)
def _collect_merge_residual_roots(roots: list[Path], start: Path) -> None:
    """Append *start* plus ancestors up to its nearest ``.git`` root."""
    chain = [start]
    if start.is_dir():
        cur = start
        repo_chain = [cur]
        found_git = (cur / ".git").exists()
        while not found_git and cur != cur.parent:
            cur = cur.parent
            repo_chain.append(cur)
            if (cur / ".git").exists():
                found_git = True
                break
        if found_git:
            chain = repo_chain
    for item in chain:
        if item not in roots and item.is_dir():
            roots.append(item)
def _command_guard_state(
    event: dict, event_name: str, commands: tuple[str, ...], tool_name: str, tool_input: object,
    functions_source: str, functions_direct: str, session_id: str, *, identity_weak: bool = False,
) -> tuple[bool, bool, str]:
    project = Path(str(event.get("cwd") or Path.cwd()))
    original = commands
    commands, uninspected_found = _inspect_command_text(commands, project)
    receipt_command = any(reflection_recovery(candidate, cwd=project) for candidate in commands)
    if event_name == "PostToolUse" and not receipt_command and not identity_weak:
        _record_observed_pull_request_merge(event, commands, session_id)
    mutation = (
        tool_name in {"Write", "Edit", "apply_patch"}
        or bool(re.search(r"\btools\.(?:apply_patch|store)\s*\(", functions_source))
        or any(
        mutation_command(candidate) and not tracker_command(candidate) for candidate in commands
        )
    )
    if event_name in _OBSERVED_TOOL_EVENTS and not receipt_command:
        project = Path(str(event.get("cwd") or Path.cwd()))
        post_block = _post_tool_boundary(project, commands, event, event_name)
        if post_block:
            return receipt_command, mutation, post_block
    checkpoint = None if identity_weak else reflection.pending_checkpoint(session_id)
    unchanged_test = False if identity_weak else _unchanged_test_requested(event, commands, tool_name, session_id)
    reflection_only = reflection_only_commands(commands, cwd=project)
    if _preventive_event(event_name) and not reflection_only:
        project = Path(str(event.get("cwd") or Path.cwd()))
        boundary_block = _operation_boundary_block(commands, project)
        if boundary_block:
            return receipt_command, mutation, boundary_block
    push_block = ""
    if _preventive_event(event_name) and not reflection_only:
        push_block = (
            _overlay_push_block(commands, project)
            or _pr_body_block(commands)
            or merged_pr_push_block(commands, project)
            or consent_stop_block(commands, project=project)
        )
    if push_block:
        return receipt_command, mutation, push_block
    if _preventive_event(event_name) and not reflection_only:
        permission_block = "" if identity_weak else github_permission_denied_reason(session_id, commands)
        if permission_block:
            return receipt_command, mutation, permission_block
        cwd = Path(str(event.get("cwd") or Path.cwd()))
        packet = None
        for candidate in original:
            contexts = _merge_statement_contexts(candidate, cwd) or [(candidate, cwd, False)]
            merge_entries: list[tuple[str, Path, bool]] = []
            nested_entries: list[tuple[str, Path]] = []
            for part, part_cwd, use_cwd in contexts:
                if pull_request_merge_target(part) is not None:
                    merge_entries.append((part, part_cwd, use_cwd))
                nested, _hidden = _nested_commands(part, part_cwd, 0)
                for item in nested:
                    if pull_request_merge_target(item) is not None:
                        merge_entries.append((item, part_cwd, use_cwd or part_cwd != cwd))
                        nested_entries.append((item, part_cwd))
            if merge_entries or pull_request_merge_target(candidate) is not None:
                if packet is None:
                    packet = _review_packet()
                if packet is not None:
                    roots_to_check: list[Path] = []
                    _add_dir = _collect_merge_residual_roots
                    for _part, part_cwd, _use_cwd in merge_entries:
                        _add_dir(roots_to_check, part_cwd)
                    if not merge_entries:
                        _add_dir(roots_to_check, cwd)
                    for root_dir in roots_to_check:
                        residual = packet.residual_merge_reason(root_dir)
                        if residual:
                            return receipt_command, mutation, residual
            merge_block = merge_before_ready_reason(candidate, cwd=cwd)
            if merge_block:
                return receipt_command, mutation, merge_block
            for item, part_cwd in nested_entries:
                nested_block = merge_before_ready_reason(item, cwd=part_cwd)
                if nested_block:
                    return receipt_command, mutation, nested_block
        cwd = Path(str(event.get("cwd") or Path.cwd()))
        scope_block = until_merged_out_of_scope_reason(cwd, commands)
        if scope_block:
            return receipt_command, mutation, scope_block
        identity_block = commit_identity_pre_commit_reason(cwd, commands)
        if identity_block:
            return receipt_command, mutation, identity_block
    all_read_only = tool_name not in {"Write", "Edit", "apply_patch"} and bool(commands) and all(read_only_diagnostic_command(c) for c in commands)
    if _preventive_event(event_name) and checkpoint and not receipt_command and not all_read_only and (mutation or unchanged_test):
        return receipt_command, mutation, checkpoint_reason(checkpoint, session_id)
    uninspectable = _uninspectable_functions_call(
        tool_name, tool_input, functions_source, functions_direct, original
    )
    project = Path(str(event.get("cwd") or Path.cwd()))
    reason = "" if reflection_only else _destructive_scope_reason(
        commands, project, uninspectable, found=uninspected_found
    )
    if reason:
        return receipt_command, mutation, reason
    return receipt_command, mutation, ""
def _denial_fragment(text: str) -> str:
    shown = " ".join(str(text).split())
    if len(shown) > 160:
        shown = shown[:157] + "..."
    return shown or "(none)"
def _scope_denial(branch: str, fragment: str) -> str:
    """Name which check fired and the text it matched."""
    return f"{_SCOPE_DENIAL} branch={branch} fragment={_denial_fragment(fragment)}"
def _visible_command(commands: tuple[str, ...]) -> str:
    for command in commands:
        if command and command != _UNINSPECTED_PROCESS:
            return command
    return "uninspected-process"
def _compound_installer_reason(command: str, project: Path) -> str | None:
    """Allow a compound whose only destructive statements are this project's installer.
    ``""`` allows. A denial string blocks. ``None`` means this is not that shape.
    """
    statements = [part.strip() for part in re.split(r"&&|\|\||;|\r?\n", command) if part.strip()]
    if len(statements) <= 1:
        return None
    saw_installer = False
    for statement in statements:
        if not _command_is_destructive(statement):
            continue
        if documented_installer_for_project(statement, project):
            saw_installer = True
            continue
        if documented_installer_command(statement) is not None:
            return _INSTALLER_ORIGIN_DENIAL
        return _scope_denial("compound", statement)
    if not saw_installer:
        return None
    return ""
def _destructive_scope_reason(
    commands: tuple[str, ...], project: Path, uninspectable: bool, found: str = ""
) -> str:
    if uninspectable:
        return _scope_denial("uninspectable", "functions.exec")
    for candidate in commands:
        if candidate == _UNINSPECTED_PROCESS:
            continue
        if not _command_is_destructive(candidate) or documented_installer_for_project(candidate, project):
            continue
        if documented_installer_command(candidate) is not None:
            return _INSTALLER_ORIGIN_DENIAL
        compound = _compound_installer_reason(candidate, project)
        if compound == "":
            continue
        if compound:
            return compound
        return _scope_denial("destructive", candidate)
    if _UNINSPECTED_PROCESS in commands:
        visible = _visible_command(commands)
        if not str(found or "").strip():
            return ""
        return _scope_denial("uninspected", f"found={found} in {visible}")
    return ""
def _pending_watch_claim_reason(event: dict) -> str:
    module = _unattended_delivery()
    if module is None:
        return ""
    checkpoint = module.checkpoint_from_event(event)
    if checkpoint is None:
        return ""
    message = str(event.get("last_assistant_message") or event.get("lastAssistantMessage") or "")
    follow_up_open = bool(checkpoint.get("followUpOpen", True))
    if not module.delivery_claim_rejected(message, follow_up_open=follow_up_open):
        return ""
    return (
        "Delivery is not complete while the watch is pending. "
        "Wait on that same task id until MERGED or RED."
    )
def _unattended_delivery():
    root = Path(__file__).resolve().parents[2]
    path = root / "scripts/agents/unattended_delivery.py"
    if not path.is_file():
        return None
    module = _ce_load_module("chaos_engine_unattended_delivery", path)
    return module
def _schedule_store_refresh(cwd: Path) -> None:
    """Spawn a detached store refresh when the shared cache is stale. Never blocks."""
    try:
        import runpy
        stores = runpy.run_path(
            str(_overlay_module("stores.py")),
            run_name="_chaos_engine_guard_stores",
        )
        stores["maybe_spawn_refresh"](cwd)
    except (OSError, RuntimeError, ValueError, KeyError):
        return
def _phase_ledger_module():
    path = _overlay_module("phase_ledger.py")
    if not path.is_file():
        return None
    module = _ce_load_module("chaos_engine_phase_ledger", path)
    return module
def _phase_ledger_triage(session_id: str) -> str | None:
    """Read triage from zero-LLM phase ledger when present (#5623)."""
    if not session_id:
        return None
    try:
        module = _phase_ledger_module()
        if module is None:
            return None
        return module.session_triage(session_id)
    except (OSError, RuntimeError, ValueError, AttributeError):
        return None
def _phase_ledger_corrupt_reason() -> str | None:
    """Name a corrupt phase ledger. A missing file is not corrupt."""
    try:
        module = _phase_ledger_module()
        if module is None:
            return None
        return module.corrupt_reason()
    except (OSError, RuntimeError, ValueError, AttributeError):
        return None
def _research_before_mutation_reason(event_name: str, mutation: bool, session_id: str) -> str | None:
    """Triage-scaled research gate (#5623); hard for public-contract, soft for one-file."""
    if not _preventive_event(event_name) or not mutation:
        return None
    corrupt = _phase_ledger_corrupt_reason()
    if corrupt:
        return corrupt
    triage = _phase_ledger_triage(session_id)
    flag = str(os.environ.get("CHAOS_ENGINE_ENFORCE_RESEARCH_RECEIPT") or "").strip().casefold()
    env_on = flag in {"1", "true", "yes", "on"}
    hard = triage == "public-contract" or (env_on and triage != "one-file")
    if not hard:
        return None
    if not session_id or reflection.has_research_preflight(session_id):
        return None
    return (
        "Research receipt required before mutation "
        f"(triage={triage or 'unset'}; "
        "record via tool.py reflection research-preflight "
        "or phase_ledger.py record --phase research)."
    )
def _soft_significance_capture(
    event: dict,
    event_name: str,
    *,
    failed: bool = False,
    denied: bool = False,
    tool_name: str = "",
) -> None:
    """Soft fail/deny marks only — never load self-improve refs mid-turn (#5658)."""
    with contextlib.suppress(Exception):
        sig_path = _overlay_module("significance.py")
        if not sig_path.is_file():
            return
        mod = _ce_load_module("ce_significance_soft", sig_path)
        mod.soft_post_tool_capture(
            event if isinstance(event, dict) else {},
            event_name=event_name,
            failed=failed,
            denied=denied,
            tool_name=tool_name,
        )
def _record_denial_counter() -> None:
    with contextlib.suppress(Exception):
        counters_path = _overlay_module("learning_counters.py")
        if not counters_path.is_file():
            return
        mod = _ce_load_module("ce_learning_counters_deny", counters_path)
        mod.record_denial()
def _record_denial_with_significance(event: dict, event_name: str, tool_name: str = "") -> None:
    _record_denial_counter()
    _soft_significance_capture(
        event, event_name, failed=False, denied=True, tool_name=tool_name
    )
def _complexity_hint_markers() -> tuple[tuple[str, ...], tuple[str, ...]]:
    paths: list[str] = []
    names: list[str] = []
    tree = Path(__file__).resolve().parents[1]
    declared = [*tree.glob("profiles/*/profile.json"), *tree.glob("packs/*/profile.json")]
    declared.extend(tree.parent.glob("*/ce-pack/profile.json"))
    for profile in sorted(declared):
        with contextlib.suppress(OSError, ValueError, AttributeError, TypeError):
            hint = json.loads(profile.read_text(encoding="utf-8")).get("complexityHint") or {}
            paths.extend(str(item).casefold() for item in hint.get("pathMarkers", ()))
            names.extend(str(item).casefold() for item in hint.get("nameMarkers", ()))
    return tuple(paths), tuple(names)
COMPLEXITY_GATE_HINT = (
    "Complexity gate: kind-family helpers / rule tables before "
    "fat dispatch arms; Complexity ACTION_REQUIRED == unit red. "
    "Checklist: references/complexity-gate.md"
)
def _blob_text(value: object) -> str:
    if isinstance(value, str) and value.strip():
        return value
    return ""
def _mutation_path_blobs(tool_name: str, tool_input: object, commands: tuple[str, ...]) -> str:
    """Flatten Write/Edit/patch/shell targets for classifier-path matching."""
    chunks: list[str] = []
    if isinstance(tool_input, Mapping):
        payload = _kernel.extract_file_payload(tool_name, dict(tool_input))
        for value in (payload.path, payload.old_text, payload.new_text, payload.patch):
            found = _blob_text(value)
            if found:
                chunks.append(found)
        for chunk in payload.chunks:
            for value in (chunk.old_text, chunk.new_text):
                found = _blob_text(value)
                if found:
                    chunks.append(found)
        for key in ("command", "cmd", "input"):
            found = _blob_text(tool_input.get(key))
            if found and found not in chunks:
                chunks.append(found)
    elif isinstance(tool_input, str) and tool_input.strip():
        chunks.append(tool_input)
    chunks.extend(commands)
    compact = tool_name.casefold() if tool_name else ""
    if compact:
        chunks.append(compact)
    return "\n".join(chunks).casefold()
def classifier_complexity_gate_hint(
    event_name: str,
    *,
    mutation: bool,
    tool_name: str,
    tool_input: object,
    commands: tuple[str, ...] = (),
) -> str | None:
    """Return soft checklist hint when mutating classifier / interaction surfaces."""
    if not _preventive_event(event_name) or not mutation:
        return None
    blob = _mutation_path_blobs(tool_name, tool_input, commands)
    if not blob:
        return None
    path_markers, name_markers = _complexity_hint_markers()
    path_hit = any(marker in blob for marker in path_markers)
    name_hit = any(marker in blob for marker in name_markers)
    if path_hit or name_hit:
        return COMPLEXITY_GATE_HINT
    return None
def _entry_injected(session_id: str) -> bool:
    return any(item.get("kind") == "entry-injected" for item in reflection.entries(session_id))
def _mark_entry_injected(session_id: str) -> None:
    if not session_id:
        return
    reflection.append_entry(
        session_id,
        {"schemaVersion": reflection.SCHEMA_VERSION, "kind": "entry-injected"},
    )
def _parse_hook_event(event: dict) -> tuple:
    tool_input = event.get("tool_input", {}) if isinstance(event, dict) else {}
    tool_name = str(event.get("tool_name", "")) if isinstance(event, dict) else ""
    event_name = (
        str(event.get("hook_event_name") or event.get("hookEventName") or "")
        if isinstance(event, dict)
        else ""
    )
    return (
        tool_input,
        tool_name,
        functions_exec_source(tool_input),
        functions_exec_direct_command(tool_input),
        _event_commands(tool_name, tool_input),
        event_name,
    )
def _repair_denial(reason: str, event: dict) -> str:
    """#7964: a denial that names tool.py says how to restore it when the file is gone."""
    if not reason or "tool.py" not in reason:
        return reason
    guard = _delete_guard()
    if guard is None or not hasattr(guard, "denial_with_tool_repair"):
        return reason
    cwd = Path(str(event.get("cwd") or Path.cwd()))
    return guard.denial_with_tool_repair(reason, cwd)
def _repeat_api():
    cached = getattr(_repeat_api, "module", None)
    if cached is not None:
        return cached
    path = Path(__file__).resolve().parent / "repeat_reminder.py"
    if not path.is_file():
        return None
    module = _ce_load_module("chaos_engine_repeat_reminder", path)
    _repeat_api.module = module
    return module
def _repeat_advice(event_name: str, session_id: str, tool_name: str, tool_input: object) -> str | None:
    if event_name not in {"PostToolUse", "PostToolUseFailure"} and not _preventive_event(event_name):
        return None
    module = _repeat_api()
    if module is None:
        return None
    try:
        return module.observe(
            session_id, tool_name, tool_input if isinstance(tool_input, dict) else {}
        )
    except Exception:
        return None
