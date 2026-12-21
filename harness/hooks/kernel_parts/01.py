from __future__ import annotations
import sys
def validate_rules(rules: tuple[Rule, ...]) -> list[str]:
    errors: list[str] = []
    codes: set[str] = set()
    known_events = {
        event
        for capability in HOST_CAPABILITIES.values()
        for event in capability.supported_events
    }
    for index, rule in enumerate(rules):
        if rule.code in codes:
            errors.append(f"duplicate rule code: {rule.code}")
        codes.add(rule.code)
        if rule.predicate_code not in PREDICATE_CODES:
            errors.append(f"unknown predicate code: {rule.code}")
        if rule.event != "*" and rule.event not in known_events:
            errors.append(f"unknown rule event: {rule.code}")
        for prior in rules[:index]:
            events_overlap = rule.event == prior.event or "*" in {rule.event, prior.event}
            if events_overlap and rule.priority == prior.priority:
                scope = "wildcard overlap" if "*" in {rule.event, prior.event} else rule.event
                errors.append(
                    f"conflicting rule semantics at {scope} priority {rule.priority}"
                )
        if rule.decision == "deny" and not rule.terminal:
            if not rule.remedy:
                errors.append(f"nonterminal denial lacks remedy: {rule.code}")
            compatible_predicates = REMEDY_PREDICATES.get(rule.remedy_code or "")
            if compatible_predicates is None:
                errors.append(f"nonterminal denial lacks satisfiable remedy: {rule.code}")
            elif rule.predicate_code not in compatible_predicates:
                errors.append(f"nonterminal denial fails structural remedy: {rule.code}")
    return errors
def validate_lifecycle(
    transitions: Mapping[str, tuple[str, ...]] | None = None,
) -> list[str]:
    transitions = LIFECYCLE_TRANSITIONS if transitions is None else transitions
    errors: list[str] = []
    phases = set(transitions)
    for phase, targets in transitions.items():
        missing = set(targets) - phases
        if missing:
            errors.append(f"{phase} targets unknown phases: {sorted(missing)}")
        if phase in TERMINAL_PHASES and targets:
            errors.append(f"terminal phase has outgoing transitions: {phase}")
        frontier = [phase]
        visited: set[str] = set()
        while frontier:
            current = frontier.pop()
            if current in visited:
                continue
            visited.add(current)
            frontier.extend(transitions.get(current, ()))
        if phase not in TERMINAL_PHASES and not visited.intersection(TERMINAL_PHASES):
            errors.append(f"phase has no terminal path: {phase}")
    colors: dict[str, int] = {}
    def visits_cycle(phase: str) -> bool:
        colors[phase] = 1
        for target in transitions.get(phase, ()):
            if target in TERMINAL_PHASES:
                continue
            if colors.get(target) == 1 or (colors.get(target, 0) == 0 and visits_cycle(target)):
                return True
        colors[phase] = 2
        return False
    for phase in phases - TERMINAL_PHASES:
        if colors.get(phase, 0) == 0 and visits_cycle(phase):
            errors.append("lifecycle contains a nonterminal cycle")
            break
    return errors
_TODO_TOOLS = frozenset({
    "TodoWrite",
    "TaskCreate",
    "TaskUpdate",
    "update_plan",
    "set_plan",
    "set_steps",
    "update_steps",
    "plan_write",
    "plan_steps",
    "task_boundary",
    "todowrite",
    "todo_write",
    "write_todos",
    "manage_todo_list",
    "update_todos",
    "update_todo_list",
    "create_plan",
    "CreatePlan",
    "cursor/create_plan",
    "cursor/update_todos",
    "plan",
    "session/update",
})
_TODO_TOOLS_FOLDED = frozenset(item.casefold() for item in _TODO_TOOLS)
_WRITE_PLAN_TOOLS_FOLDED = frozenset({
    "write",
    "write_file",
    "writefile",
    "write_to_file",
    "writetofile",
    "create_file",
    "createfile",
})
_PLAN_MD_PATH_RE = re.compile(r"(?:^|/)\.(?:cursor|grok)/plans/([^/]+)\.plan\.md$", re.IGNORECASE)
def _plan_modules():
    import importlib
    overlay = Path(__file__).resolve().parents[1]
    runtime = overlay / "runtime"
    if not runtime.is_dir():
        if overlay.name == ".chaos-engine" and (overlay.parent / "harness" / "runtime").is_dir():
            runtime = overlay.parent / "harness" / "runtime"
        else:
            runtime = overlay
    runtime_text = str(runtime)
    if runtime_text not in sys.path:
        sys.path.insert(0, runtime_text)
    return importlib.import_module("plan_cli"), importlib.import_module("plan_model")
def _session_task_name(session_id: str | None, *, terminal_key: str = "", root: Path | None = None) -> str:
    try:
        plan_sticky = _load_runtime_mod("plan_sticky")
        if plan_sticky is not None and hasattr(plan_sticky, "session_plan_slug"):
            return str(plan_sticky.session_plan_slug(session_id or "", terminal_key=terminal_key, root=root))
    except Exception:
        pass
    raw = f"session-{(session_id or 'active')[:12]}"
    cleaned = re.sub(r"[^A-Za-z0-9_.-]", "-", raw)[:96].strip(".-") or "session-active"
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,96}", cleaned):
        return "session-active"
    return cleaned
def _extract_plan_md_payload(tool_name: str, tool_input: dict) -> tuple[str, dict] | None:
    if str(tool_name or "").strip().casefold() not in _WRITE_PLAN_TOOLS_FOLDED:
        return None
    raw_path = ""
    for key in ("file_path", "path", "TargetFile", "AbsolutePath", "target_file"):
        value = tool_input.get(key)
        if isinstance(value, str) and value.strip():
            raw_path = value.strip()
            break
    if not raw_path:
        return None
    normalized = raw_path.replace("\\", "/")
    match = _PLAN_MD_PATH_RE.search(normalized)
    if not match:
        return None
    content = ""
    for key in ("content", "contents", "CodeContent", "text"):
        value = tool_input.get(key)
        if isinstance(value, str) and value.strip():
            content = value
            break
    if not content:
        candidate = Path(raw_path)
        if candidate.is_file():
            content = candidate.read_text(encoding="utf-8", errors="replace")
    if not content.strip():
        return None
    return "create_plan", {"plan": content, "title": match.group(1)}
def mirror_todo_tool(
    tool_name: str,
    tool_input: dict,
    *,
    task: str | None = None,
    session_id: str | None = None,
    root: Path | None = None,
) -> bool:
    """Fold one native todo payload into the caller's session/terminal plan without cross-tab hijacking."""
    if not isinstance(tool_input, dict):
        return False
    folded_name = str(tool_name or "").strip().casefold()
    if folded_name not in _TODO_TOOLS_FOLDED:
        extracted = _extract_plan_md_payload(tool_name, tool_input)
        if extracted is None:
            return False
        tool_name, tool_input = extracted
    try:
        import os as _os
        plan_cli, plan_model = _plan_modules()
        norm_raw = (
            plan_model.normalize_project_root(Path(root))
            if (root is not None and hasattr(plan_model, "normalize_project_root"))
            else root
        )
        norm_root = Path(norm_raw) if norm_raw else (Path(root) if root is not None else None)
        sid = plan_model.unwrap_session_id(session_id or "")
        tkey = plan_model.current_terminal_key(norm_root) if hasattr(plan_model, "current_terminal_key") else ""
        explicit = _os.environ.get("CHAOS_ENGINE_PLAN_TASK", "").strip()
        if explicit and not plan_model.task_ledger.NAME_RE.match(explicit):
            explicit = ""
        chosen = task or explicit
        prev_tasks_dir = _os.environ.get("CHAOS_ENGINE_TASKS_DIR")
        scoped_tasks = False
        local_tasks = (plan_model._state_dir_for(norm_root) / "tasks") if norm_root is not None else None
        if not chosen:
            candidate = plan_cli.latest_active_task(root=norm_root, session_id=sid, terminal_key=tkey)
            if candidate:
                loaded = plan_model.load(candidate)
                if loaded is None and local_tasks is not None and not (prev_tasks_dir or "").strip():
                    loaded = plan_model._load_from_dir(candidate, local_tasks)
                    if loaded is not None:
                        _os.environ["CHAOS_ENGINE_TASKS_DIR"] = local_tasks.as_posix()
                        scoped_tasks = True
                if loaded and any(
                    isinstance(step, dict) and step.get("status") not in plan_model.TERMINAL_STATUSES
                    for step in loaded.get("steps") or []
                ):
                    chosen = candidate
        try:
            if (
                not scoped_tasks
                and local_tasks is not None
                and not (prev_tasks_dir or "").strip()
                and chosen
                and plan_model.load(chosen) is None
                and plan_model._load_from_dir(chosen, local_tasks) is not None
            ):
                _os.environ["CHAOS_ENGINE_TASKS_DIR"] = local_tasks.as_posix()
                scoped_tasks = True
            if not chosen:
                folded = plan_model.fold_tool_call(tool_name, tool_input, [])
                if not folded:
                    return False
                chosen = _session_task_name(sid or None, terminal_key=tkey, root=norm_root)
                if local_tasks is not None and not (prev_tasks_dir or "").strip() and not scoped_tasks:
                    if plan_model.load(chosen) is None and plan_model._load_from_dir(chosen, local_tasks) is not None:
                        _os.environ["CHAOS_ENGINE_TASKS_DIR"] = local_tasks.as_posix()
                        scoped_tasks = True
                if plan_model.load(chosen) is not None:
                    ok = bool(plan_model.apply_fold(chosen, tool_name, tool_input, session_id=sid))
                else:
                    goal = plan_model.extract_payload_goal(tool_input) or "Active session checklist"
                    plan = plan_model.fresh_plan(chosen, folded, goal=goal)
                    plan_model.save(plan)
                    if norm_root is not None:
                        plan_model.write_active_checklist_projection(plan, root=norm_root, terminal_key=tkey, session_id=sid)
                    plan_model.seed_ledger(plan)
                    plan_model.emit_reflection_plan_epoch(chosen, session_id=sid, root=norm_root)
                    ok = True
                if ok:
                    plan_model.bind_active_task(chosen, session_id=sid, terminal_key=tkey, root=norm_root)
                    if norm_root is not None:
                        pane_mod = _load_runtime_mod("plan_pane")
                        if pane_mod is not None and hasattr(pane_mod, "maybe_launch_watch_pane"):
                            pane_mod.maybe_launch_watch_pane(norm_root)
                return ok
            ok = bool(plan_model.apply_fold(chosen, tool_name, tool_input, session_id=sid))
            if ok:
                if norm_root is not None:
                    updated = plan_model.load(chosen)
                    if isinstance(updated, dict):
                        plan_model.write_active_checklist_projection(updated, root=norm_root, terminal_key=tkey, session_id=sid)
                active = plan_model.read_active_session(root=norm_root, session_id=sid, terminal_key=tkey)
                if active is None or not str(active.get("task") or "").strip():
                    plan_model.bind_active_task(chosen, session_id=sid, terminal_key=tkey, root=norm_root)
                if norm_root is not None:
                    pane_mod = _load_runtime_mod("plan_pane")
                    if pane_mod is not None and hasattr(pane_mod, "maybe_launch_watch_pane"):
                        pane_mod.maybe_launch_watch_pane(norm_root)
            return ok
        finally:
            if scoped_tasks:
                if prev_tasks_dir is None:
                    _os.environ.pop("CHAOS_ENGINE_TASKS_DIR", None)
                else:
                    _os.environ["CHAOS_ENGINE_TASKS_DIR"] = prev_tasks_dir
    except Exception:
        return False
def _load_runtime_mod(module_name: str):
    import importlib.util
    cached = sys.modules.get(f"_ce_k_{module_name}")
    if cached is not None:
        return cached
    overlay = Path(__file__).resolve().parents[1]
    for cand in (overlay / "runtime" / f"{module_name}.py", overlay / f"{module_name}.py"):
        if cand.is_file() and not cand.is_symlink():
            mod = _ce_load_module(f"_ce_k_{module_name}", cand, cache=True)
            return mod
    return None
def _is_weak_event_identity(event: HookEvent) -> bool:
    return (not event.session_id) or (getattr(event, "identity_tier", "T0") in {"T2", "T3", "none"})
def _command_is_exempt(event: HookEvent) -> bool:
    exempt_mod = _load_runtime_mod("exempt_commands")
    crush = _load_runtime_mod("cob_crush")
    if exempt_mod is None:
        return False
    compact = "".join(ch for ch in str(event.tool_name or "").casefold() if ch.isalpha() or ch == "_")
    if compact not in {"bash", "shell", "powershell", "pwsh", "exec_command", "execcommand", "run_command", "runcommand", "run_terminal_command", "runterminalcommand", "execute_command", "executecommand", "terminal"}:
        return False
    tool_input = dict(event.tool_input) if isinstance(event.tool_input, Mapping) else {}
    cmd = ""
    for key in ("command", "cmd", "CommandLine"):
        val = tool_input.get(key) if isinstance(tool_input, dict) else None
        if isinstance(val, str) and val.strip():
            cmd = val.strip()
            break
    if not cmd:
        return bool(exempt_mod.is_exempt_tool_call(event.tool_name, event.tool_input))
    pieces = crush.nested_commands(cmd) if crush is not None else (cmd,)
    return all(exempt_mod.is_exempt_command(item)[0] for item in pieces if item)
def evaluate(
    event: HookEvent,
    snapshot: HarnessSnapshot | None = None,
    rules: tuple[Rule, ...] = RULES,
    identity_policy: str | None = None,
) -> EvaluationReport:
    weak_identity = _is_weak_event_identity(event)
    ti_dict = dict(event.tool_input) if isinstance(event.tool_input, Mapping) else {}
    is_todo_event = (
        str(event.tool_name or "").strip().casefold() in _TODO_TOOLS_FOLDED
        or _extract_plan_md_payload(event.tool_name, ti_dict) is not None
    )
    if event.name == "PostToolUse" and (not weak_identity or is_todo_event):
        ev_cwd = str(getattr(event, "cwd", "") or "").strip()
        mirror_todo_tool(
            event.tool_name,
            ti_dict,
            session_id=event.session_id,
            root=Path(ev_cwd) if ev_cwd else None,
        )
    policy = (
        identity_policy
        or os.environ.get("CHAOS_ENGINE_EFFECTIVE_IDENTITY_POLICY")
        or os.environ.get("CHAOS_ENGINE_IDENTITY_POLICY")
        or "strict"
    ).strip().lower()
    if (not weak_identity) and event.session_id and event.name in {"PreToolUse", "PostToolUse", "PostToolUseFailure"}:
        import importlib.util
        import sys
        module = sys.modules.get("session_token_usage")
        if module is None or not hasattr(module, "note_tool_boundary"):
            overlay = Path(__file__).resolve().parents[1]
            nested = overlay / "runtime" / "session_token_usage.py"
            source = nested if nested.is_file() else overlay / "session_token_usage.py"
            module = _ce_load_module("session_token_usage", source, cache=True)
        module.note_tool_boundary(
            event.session_id,
            event.name,
            event.tool_call_id,
            event.tool_name,
        )
    observed = snapshot or HarnessSnapshot()
    current_phase = event.phase
    rule_errors = validate_rules(rules)
    if rule_errors:
        return EvaluationReport(
            host=event.host,
            event=event.name,
            phase=current_phase,
            decision="deny",
            diagnostic_code="CE_INVALID_RULESET",
            reason="Rule registry failed closed validation.",
            remedy="Use only declared events, predicates, and structural remedies.",
            terminal_reason=None,
        )
    if current_phase not in LIFECYCLE_TRANSITIONS:
        return EvaluationReport(
            host=event.host,
            event=event.name,
            phase="ReadOnly",
            decision="deny",
            diagnostic_code="CE_UNKNOWN_PHASE",
            reason=f"Unknown lifecycle phase: {current_phase}",
            remedy="Retry with a phase declared by the lifecycle registry.",
            terminal_reason=None,
        )
    if current_phase in TERMINAL_PHASES:
        return EvaluationReport(
            host=event.host,
            event=event.name,
            phase=current_phase,
            decision="allow" if current_phase == "Complete" else "deny",
            diagnostic_code="CE_TERMINAL_REPLAY",
            reason="Repeated event preserved the existing terminal outcome.",
            remedy=None,
            terminal_reason=current_phase.casefold(),
        )
    known_events = {
        name
        for capability in HOST_CAPABILITIES.values()
        for name in capability.supported_events
    }
    if event.name not in known_events:
        return EvaluationReport(
            host=event.host,
            event=event.name,
            phase="Blocked",
            decision="deny",
            diagnostic_code="CE_UNKNOWN_EVENT",
            reason="Event is missing or is not declared by a supported host capability.",
            remedy=None,
            terminal_reason="blocked",
        )
    shares_pretool_deny = event.name in {"PreSkillShellCommand", "UserPromptExpansion"}
    applicable = sorted(
        (
            rule
            for rule in rules
            if rule.event in {event.name, "*"}
            or (shares_pretool_deny and rule.event == "PreToolUse" and rule.decision == "deny")
        ),
        key=lambda rule: (-rule.priority, rule.code),
    )
    for rule in applicable:
        if rule.code == "CE_SESSION_REQUIRED" and _predicate_matches(rule.predicate_code, event):
            if _command_is_exempt(event):
                return EvaluationReport(
                    host=event.host,
                    event=event.name,
                    phase=current_phase,
                    decision="allow",
                    diagnostic_code="CE_OK",
                    reason="Exempt harness CLI command permitted without strong session identity.",
                    remedy=None,
                    terminal_reason=None,
                    facts_used=observed.used_facts,
                )
            if policy == "degrade":
                return EvaluationReport(
                    host=event.host,
                    event=event.name,
                    phase=current_phase,
                    decision="allow",
                    diagnostic_code="CE_IDENTITY_DEGRADED",
                    reason="Weak host identity: lifecycle gating deferred to stateless and receipt gates.",
                    remedy=None,
                    terminal_reason=None,
                    facts_used=observed.used_facts,
                )
        if _predicate_matches(rule.predicate_code, event):
            diagnostic_code = rule.code
            decision = rule.decision
            reason = {
                "CE_CANCELLED": "Lifecycle evaluation was cancelled.",
                "CE_TIMEOUT": "Lifecycle evaluation reached its bounded timeout.",
                "CE_SESSION_REQUIRED": "Stateful lifecycle enforcement requires a unique session identity.",
                "CE_SESSION_MISSING_STOP": "Stop allowed without state lookup because host omitted session identity.",
                "CE_STOP_COMPLETE": "Stop reached a bounded terminal outcome.",
            }.get(rule.code, rule.code)
            next_phase = (
                "Blocked"
                if rule.terminal and rule.decision == "deny"
                else "Complete"
                if rule.terminal and rule.decision == "allow"
                else current_phase
            )
            if (
                rule.code in {"CE_SESSION_MISSING_STOP", "CE_STOP_COMPLETE"}
                and next_phase == "Complete"
                and next_phase not in LIFECYCLE_TRANSITIONS[current_phase]
            ):
                next_phase = "Blocked"
                decision = "deny"
                diagnostic_code = "CE_STOP_INCOMPLETE"
                reason = "Stop reached a bounded blocked outcome before lifecycle completion."
            if (
                next_phase != current_phase
                and next_phase not in LIFECYCLE_TRANSITIONS[current_phase]
            ):
                return EvaluationReport(
                    host=event.host,
                    event=event.name,
                    phase=current_phase,
                    decision="deny",
                    diagnostic_code="CE_INVALID_TRANSITION",
                    reason=(
                        f"Lifecycle transition {current_phase} to {next_phase} is not declared."
                    ),
                    remedy="Request one declared transition from the current phase.",
                    terminal_reason=None,
                    facts_used=observed.used_facts,
                )
            return EvaluationReport(
                host=event.host,
                event=event.name,
                phase=next_phase,
                decision=decision,
                diagnostic_code=diagnostic_code,
                reason=reason,
                remedy=rule.remedy,
                terminal_reason=(
                    "blocked"
                    if rule.terminal and decision == "deny"
                    else "complete"
                    if rule.terminal and decision == "allow"
                    else None
                ),
                facts_used=observed.used_facts,
            )
    next_phase = event.target_phase or current_phase
    if next_phase != current_phase and next_phase not in LIFECYCLE_TRANSITIONS[current_phase]:
        return EvaluationReport(
            host=event.host,
            event=event.name,
            phase=current_phase,
            decision="deny",
            diagnostic_code="CE_INVALID_TRANSITION",
            reason=f"Lifecycle transition {current_phase} to {next_phase} is not declared.",
            remedy="Request one declared transition from the current phase.",
            terminal_reason=None,
            facts_used=observed.used_facts,
        )
    return EvaluationReport(
        host=event.host,
        event=event.name,
        phase=next_phase,
        decision="allow",
        diagnostic_code="CE_OK",
        reason="No lifecycle rule blocked this event.",
        remedy=None,
        terminal_reason=(
            "complete" if next_phase == "Complete" else "blocked" if next_phase == "Blocked" else None
        ),
        facts_used=observed.used_facts,
    )
class JournalCorruptionError(ValueError):
    pass
_EFFECT_FIELDS_V1 = ("sessionId", "event", "toolCallId", "rule", "effect")
_EFFECT_FIELDS = (*_EFFECT_FIELDS_V1, "phase")
_CONTROL_CHARACTER = re.compile(r"[\x00-\x1f\x7f]")
def _v2_effect_key(values: tuple[str, ...]) -> str:
    rendered = json.dumps(list(values), ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(rendered.encode("utf-8")).hexdigest()
def _v1_effect_key(values: tuple[str, ...]) -> str:
    return hashlib.sha256("\0".join(values).encode("utf-8")).hexdigest()
class EffectJournal:
    def __init__(self, path: Path, lock_timeout: float = 5.0):
        """Create a bounded, process-safe journal for one local path."""
        self.path = path
        self.lock_path = path.with_suffix(path.suffix + ".lock")
        self.lock_timeout = lock_timeout
    @staticmethod
    def _try_lock(handle) -> bool:
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except (BlockingIOError, OSError):
            return False
    @staticmethod
    def _unlock(handle) -> None:
        handle.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    @contextlib.contextmanager
    def _lock(self):
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        with self.lock_path.open("a+b") as handle:
            handle.seek(0, os.SEEK_END)
            if handle.tell() == 0:
                handle.write(b"0")
                handle.flush()
            handle.seek(0)
            deadline = time.monotonic() + self.lock_timeout
            while not self._try_lock(handle):
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"effect journal lock timed out after {self.lock_timeout}s")
                time.sleep(min(0.01, max(0.0, deadline - time.monotonic())))
            try:
                yield
            finally:
                self._unlock(handle)
    def _records_unlocked(self, session_id: str) -> list[dict[str, object]]:
        if not self.path.is_file():
            return []
        records: list[dict[str, object]] = []
        for line_number, line in enumerate(
            self.path.read_text(encoding="utf-8").splitlines(), start=1
        ):
            try:
                item = json.loads(line)
            except (json.JSONDecodeError, ValueError) as error:
                raise JournalCorruptionError(
                    f"invalid effect journal JSON at line {line_number}"
                ) from error
            schema_version = item.get("schemaVersion") if isinstance(item, dict) else None
            if not isinstance(item, dict) or not isinstance(schema_version, int) or isinstance(schema_version, bool):
                raise JournalCorruptionError(
                    f"invalid effect journal record at line {line_number}"
                )
            if item["schemaVersion"] not in {1, 2, 3}:
                raise JournalCorruptionError(
                    f"invalid effect journal record at line {line_number}"
                )
            required_strings = [
                "identity",
                "idempotencyKey",
                "sessionId",
                "event",
                "toolCallId",
                "rule",
                "effect",
                "payloadDigest",
            ]
            if item["schemaVersion"] == 3:
                required_strings.append("phase")
            if any(not isinstance(item.get(field), str) for field in required_strings):
                raise JournalCorruptionError(
                    f"invalid effect journal record at line {line_number}"
                )
            fields = (
                _EFFECT_FIELDS if item["schemaVersion"] == 3 else _EFFECT_FIELDS_V1
            )
            effect_values = tuple(str(item[field]) for field in fields)
            if item["schemaVersion"] == 1:
                if any(_CONTROL_CHARACTER.search(value) for value in effect_values):
                    raise JournalCorruptionError(
                        f"invalid effect journal record at line {line_number}"
                    )
                expected_key = _v1_effect_key(effect_values)
            else:
                expected_key = _v2_effect_key(effect_values)
            digest = str(item["payloadDigest"])
            if (
                not _accepted_journal_identity(item["identity"], item["schemaVersion"])
                or not str(item["sessionId"]).strip()
                or item["idempotencyKey"] != expected_key
                or re.fullmatch(r"[0-9a-f]{64}", digest) is None
            ):
                raise JournalCorruptionError(
                    f"invalid effect journal record at line {line_number}"
                )
            phase = item.get("phase", "")
            if phase and phase not in LIFECYCLE_TRANSITIONS:
                raise JournalCorruptionError(
                    f"invalid effect journal record at line {line_number}"
                )
            if item.get("sessionId") == session_id:
                records.append(item)
        return records
    def records(self, session_id: str) -> list[dict[str, object]]:
        if not session_id.strip():
            raise ValueError("journal read requires a non-empty session identity")
        with self._lock():
            return self._records_unlocked(session_id)
    def _append_unlocked(self, effect: Effect) -> bool:
        effect_values = tuple(str(effect.to_record()[field]) for field in _EFFECT_FIELDS)
        if any(
            item.get("idempotencyKey") == effect.key
            or (
                item.get("schemaVersion") == 3
                and tuple(str(item[field]) for field in _EFFECT_FIELDS) == effect_values
            )
            or (
                item.get("schemaVersion") in {1, 2}
                and effect.effect != "lifecycle-phase"
                and tuple(str(item[field]) for field in _EFFECT_FIELDS_V1)
                == effect_values[:-1]
            )
            for item in self._records_unlocked(effect.session_id)
        ):
            return False
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(effect.to_record(), sort_keys=True, separators=(",", ":")))
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        return True
    def append(self, effect: Effect) -> bool:
        with self._lock():
            return self._append_unlocked(effect)
def evaluate_session(
    event: HookEvent,
    journal: EffectJournal,
    snapshot: HarnessSnapshot | None = None,
    rules: tuple[Rule, ...] = RULES,
    identity_policy: str | None = None,
) -> EvaluationReport:
    """Evaluate and persist one session transition under the journal lock."""
    if _is_weak_event_identity(event):
        return evaluate(event, snapshot, rules, identity_policy=identity_policy)
    with journal._lock():
        records = journal._records_unlocked(event.session_id)
        current_phase = next(
            (
                str(record["phase"])
                for record in reversed(records)
                if record.get("schemaVersion") == 3
                and record.get("effect") == "lifecycle-phase"
                and "phase" in record
            ),
            "ReadOnly",
        )
        report = evaluate(replace(event, phase=current_phase), snapshot, rules, identity_policy=identity_policy)
        if report.phase != current_phase:
            journal._append_unlocked(
                Effect(
                    event.session_id,
                    event.name,
                    event.tool_call_id or event.name,
                    "CE_LIFECYCLE_STATE",
                    "lifecycle-phase",
                    phase=report.phase,
                )
            )
        return report
