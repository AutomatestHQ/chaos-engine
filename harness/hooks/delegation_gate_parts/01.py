from __future__ import annotations
def _parse_review_subject_marker(blob: str) -> tuple[str, bool]:
    """Extract canonical review-subject slug, stripping round suffixes (#1389)."""
    marker = _REVIEW_SUBJECT.search(blob)
    if not marker:
        return "", False
    if marker.group(1) and marker.group(2):
        norm = f"{marker.group(1).strip('.-')}-{marker.group(2)}"
    elif marker.group(3) and marker.group(4):
        norm = f"{marker.group(3).strip('.-')}-{marker.group(4)}"
    else:
        norm = (marker.group(5) or "").strip().rstrip(".,;:")
    norm = _ROUND_SUFFIX_RE.sub("", norm).replace("#", "-").strip(".-")
    if not norm:
        return "", False
    if norm.casefold() in _AMBIGUOUS_REVIEW_SUBJECTS:
        return norm, True
    return norm, False
def review_subject(tool_input: object, cwd: Path) -> str:
    """Branch key for one review chain. The session checkout is not a subject."""
    blob = _blob(tool_input)
    subject, ambiguous = _parse_review_subject_marker(blob)
    if subject and not ambiguous:
        return subject
    explicit = _explicit_cwd(tool_input)
    if explicit is not None:
        branch = _git_branch(explicit)
        if branch:
            return branch
    root = project_root(cwd).resolve()
    for raw in _ABS_PATH.findall(blob)[:8]:
        path = Path(raw)
        if not path.is_dir() or not (path / ".git").exists():
            continue
        if path.resolve() == root:
            continue
        branch = _git_branch(path)
        if branch:
            return branch
    return "unscoped"
def _review_cap(root: Path, now: float | None = None, *, session_id: str = "") -> int:
    """Default 2; explicit owner lift via receipt ``review_cap`` or ``CHAOS_ENGINE_REVIEW_CAP_LIFT``."""
    cap = REVIEW_CHAIN_CAP
    receipt = load_receipt(root, now, session_id=session_id)
    if receipt is not None:
        lifted = receipt.get("review_cap")
        if isinstance(lifted, int) and not isinstance(lifted, bool) and lifted > cap:
            cap = lifted
    raw_env = os.environ.get(REVIEW_CAP_LIFT_ENV, "").strip()
    if raw_env.isdigit():
        env_cap = int(raw_env)
        if env_cap > cap:
            cap = env_cap
    return cap
def _review_rounds_denial(reason: str) -> str:
    """Name the counter file and the append-only recovery step."""
    return (
        "delegation ladder: "
        f"{REVIEW_ROUNDS_NAME} {reason}. "
        f"Restore each subject count to the number of lines for that subject in {REVIEW_ROUNDS_LOG}. "
        "One JSON object per recorded round. Do not lower a count."
    )
def _review_lock(state_dir: Path):
    """Advisory lock serializing review-round JSON/JSONL mutations."""
    return _get_atomic_io().file_lock(state_dir / "review-rounds.json")
def _session_matches(existing_sid: str, sid: str) -> bool:
    return not existing_sid or existing_sid == sid
def _read_review_log(path: Path) -> tuple[dict[str, int], dict[str, list[tuple[str, str]]]] | str:
    """Replay append-only review rounds and idempotent rollbacks. A bad line denies."""
    if not path.is_file():
        return {}, {}
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return _review_rounds_denial(f"cannot read {REVIEW_ROUNDS_LOG}")
    counts: dict[str, int] = {}
    active_calls: dict[str, list[tuple[str, str]]] = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            return _review_rounds_denial(f"{REVIEW_ROUNDS_LOG} has a corrupt line")
        if not isinstance(row, dict):
            return _review_rounds_denial(f"{REVIEW_ROUNDS_LOG} has a foreign line")
        subject = row.get("subject")
        if not isinstance(subject, str) or not subject:
            return _review_rounds_denial(f"{REVIEW_ROUNDS_LOG} has a foreign line")
        action = row.get("action")
        call_id = str(row.get("tool_call_id") or "").strip()
        row_sid = str(row.get("session_id") or "").strip()
        if action == "rollback":
            active = active_calls.get(call_id)
            if not call_id or not active:
                return _review_rounds_denial(f"{REVIEW_ROUNDS_LOG} has a foreign line")
            match_idx = next(
                (
                    idx
                    for idx in range(len(active) - 1, -1, -1)
                    if active[idx][0] == subject and _session_matches(active[idx][1], row_sid)
                ),
                None,
            )
            if match_idx is None:
                return _review_rounds_denial(f"{REVIEW_ROUNDS_LOG} has a foreign line")
            active.pop(match_idx)
            counts[subject] = max(0, counts.get(subject, 0) - 1)
            continue
        if action is not None:
            return _review_rounds_denial(f"{REVIEW_ROUNDS_LOG} has a foreign line")
        counts[subject] = counts.get(subject, 0) + 1
        if call_id:
            active_calls.setdefault(call_id, []).append((subject, row_sid))
    return counts, active_calls
def _review_log_counts(path: Path) -> dict[str, int] | str:
    """Count append-only review rounds minus idempotent rollbacks. A bad line denies."""
    replayed = _read_review_log(path)
    return replayed if isinstance(replayed, str) else replayed[0]
def _merge_review_counts(
    json_counts: dict[str, int] | None,
    log_counts: dict[str, int],
) -> dict[str, int] | str:
    recorded = json_counts or {}
    for subject, logged in log_counts.items():
        if recorded.get(subject, 0) < logged:
            return _review_rounds_denial(
                f"lowered {subject} below {REVIEW_ROUNDS_LOG}"
            )
    used = dict(recorded)
    for subject, logged in log_counts.items():
        used[subject] = max(used.get(subject, 0), logged)
    return used
def _review_json_counts(path: Path) -> dict[str, int] | str | None:
    """Load the counter. ``None`` means the file is absent. A bad file denies."""
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return _review_rounds_denial("is corrupt")
    subjects = payload.get("subjects") if isinstance(payload, dict) else None
    if not isinstance(subjects, dict):
        return _review_rounds_denial("is foreign")
    counts: dict[str, int] = {}
    for key, value in subjects.items():
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            return _review_rounds_denial("is foreign")
        counts[str(key)] = value
    return counts
def _review_subjects(root: Path) -> dict[str, int] | str:
    """Counter checked against the append-only log. A lowered count denies."""
    state = _state_dir_dg(root)
    json_counts = _review_json_counts(state / "review-rounds.json")
    if isinstance(json_counts, str):
        return json_counts
    log_counts = _review_log_counts(state / "review-rounds.jsonl")
    if isinstance(log_counts, str):
        return log_counts
    return _merge_review_counts(json_counts, log_counts)
def _review_cap_denial(subject: str, used: int, cap: int) -> str:
    count_label = "two" if cap == 2 else str(cap)
    return (
        "delegation ladder: subject "
        f"{subject} used its {count_label} adversarial reviews ({used}/{cap}). "
        "Name review-subject for a different change by adding `review-subject: <branch-or-slug>` "
        "to the prompt, inspect `.chaos-engine-state/review-rounds.json`, or lift with "
        "`--review-cap N` / `CHAOS_ENGINE_REVIEW_CAP_LIFT=N`. "
        "Close the class in the edit and prove that class with the test. "
        "Do not open another reviewer for a further example."
    )
def _ambiguous_subject_denial(tool_input: object) -> str | None:
    subject, ambiguous = _parse_review_subject_marker(_blob(tool_input))
    if ambiguous:
        return (
            f"delegation ladder: review-subject {subject!r} is ambiguous; "
            "use a unique single-token slug like `review-subject: <repo>-pr-<num>`."
        )
    return None
def check_review_chain(
    tool_input: object,
    cwd: Path,
    now: float | None = None,
    *,
    session_id: str = "",
) -> str | None:
    """Check the review chain cap without incrementing ``review-rounds.json``."""
    if bad := _ambiguous_subject_denial(tool_input):
        return bad
    root = project_root(cwd)
    subject = review_subject(tool_input, cwd)
    cap = _review_cap(root, now, session_id=session_id)
    subjects = _review_subjects(root)
    if isinstance(subjects, str):
        return subjects
    subj_cf = subject.casefold()
    used = sum(v for k, v in subjects.items() if k.casefold() == subj_cf)
    if used >= cap:
        return _review_cap_denial(subject, used, cap)
    return None
def record_review_round(
    tool_input: object,
    cwd: Path,
    *,
    tool_call_id: str = "",
    session_id: str = "",
    now: float | None = None,
) -> str | None:
    """Increment ``review-rounds.json`` under lock after re-checking the review cap (#1309)."""
    if bad := _ambiguous_subject_denial(tool_input):
        return bad
    root = project_root(cwd)
    state = _state_dir_dg(root)
    subject = review_subject(tool_input, cwd)
    subj_cf = subject.casefold()
    call_id = str(tool_call_id or "").strip()
    sid = str(session_id or "").strip()
    cap = _review_cap(root, now, session_id=sid)
    log_path = state / "review-rounds.jsonl"
    path = state / "review-rounds.json"
    try:
        with _review_lock(state):
            replayed = _read_review_log(log_path)
            if isinstance(replayed, str):
                return replayed
            log_counts, active_calls = replayed
            json_counts = _review_json_counts(path)
            if isinstance(json_counts, str):
                return json_counts
            subjects = _merge_review_counts(json_counts, log_counts)
            if isinstance(subjects, str):
                return subjects
            if call_id and any(
                s.casefold() == subj_cf and entry_sid == sid
                for s, entry_sid in active_calls.get(call_id, ())
            ):
                return None
            used = sum(v for k, v in subjects.items() if k.casefold() == subj_cf)
            if used >= cap:
                return _review_cap_denial(subject, used, cap)
            key = next((k for k in subjects if k.casefold() == subj_cf), subject)
            subjects[key] = subjects.get(key, 0) + 1
            row: dict[str, str] = {"subject": key}
            if call_id:
                row["tool_call_id"] = call_id
            if sid:
                row["session_id"] = sid
            line = json.dumps(row, separators=(",", ":")) + "\n"
            path.parent.mkdir(parents=True, exist_ok=True)
            prev_json = path.read_bytes() if path.is_file() else None
            _atomic_write_text(path, json.dumps({"subjects": subjects}, indent=2) + "\n")
            try:
                with log_path.open("a", encoding="utf-8") as handle:
                    handle.write(line)
            except OSError:
                with contextlib.suppress(OSError):
                    if prev_json is None:
                        path.unlink(missing_ok=True)
                    else:
                        _atomic_write_text(path, prev_json.decode("utf-8"))
                raise
    except (OSError, TimeoutError):
        return "delegation ladder: cannot record the review round."
    return None
def rollback_review_round(cwd: Path, *, tool_call_id: str, session_id: str = "") -> bool:
    """Idempotently roll back a recorded review round when a host rejects/fails the call.
    Empty ``tool_call_id`` is refused so unattributed failures cannot bypass the review cap.
    """
    call_id = str(tool_call_id or "").strip()
    if not call_id:
        return False
    sid = str(session_id or "").strip()
    root = project_root(cwd)
    state = _state_dir_dg(root)
    log_path = state / "review-rounds.jsonl"
    if not log_path.is_file():
        return False
    path = state / "review-rounds.json"
    try:
        with _review_lock(state):
            if not log_path.is_file():
                return False
            replayed = _read_review_log(log_path)
            if isinstance(replayed, str):
                return False
            log_counts, active_calls = replayed
            active = active_calls.get(call_id, ())
            matched_subject = next(
                (s for s, entry_sid in reversed(active) if _session_matches(entry_sid, sid)),
                None,
            )
            if not matched_subject:
                return False
            json_counts = _review_json_counts(path)
            if isinstance(json_counts, str):
                return False
            subjects = _merge_review_counts(json_counts, log_counts)
            if isinstance(subjects, str):
                return False
            subjects[matched_subject] = max(0, subjects.get(matched_subject, 0) - 1)
            rb_payload: dict[str, str] = {
                "subject": matched_subject,
                "tool_call_id": call_id,
                "action": "rollback",
            }
            if sid:
                rb_payload["session_id"] = sid
            rollback_row = json.dumps(rb_payload, separators=(",", ":")) + "\n"
            path.parent.mkdir(parents=True, exist_ok=True)
            with log_path.open("a", encoding="utf-8") as handle:
                handle.write(rollback_row)
            _atomic_write_text(path, json.dumps({"subjects": subjects}, indent=2) + "\n")
    except (OSError, TimeoutError):
        return False
    return True
def _review_chain_block(
    tool_input: object,
    cwd: Path,
    *,
    commit: bool = True,
    now: float | None = None,
    session_id: str = "",
) -> str | None:
    """Refuse a review past the cap. Count only when ``commit`` is true."""
    denied = check_review_chain(tool_input, cwd, now=now, session_id=session_id)
    if denied is not None:
        return denied
    if not commit:
        return None
    return record_review_round(tool_input, cwd, session_id=session_id)
_SMALL_REVIEWER_EDIT = (
    "delegation ladder: a reviewer prompt that changes product files needs a paid receipt. "
    "Fields: rung, free, effort, brief, why. "
    "Command: python3 .chaos-engine/tool.py delegation record "
    "--rung paid --free too-complex --effort low --brief BRIEF.md "
    '--why "reviewer edits product files".'
)
def _recorded_tier(cwd: Path) -> str:
    path = _state_dir_dg(project_root(cwd)) / "tier.json"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return ""
    if not isinstance(payload, dict):
        return ""
    tier = str(payload.get("tier") or "")
    return tier if tier in {"small", "normal", "high-risk"} else ""
def _reviewer_changes_product(tool_input: object) -> bool:
    """Reviewer subagent whose prompt instructs a product-file change."""
    if _REVIEW_TYPE.search(_subagent_type(tool_input) or "") is None:
        return False
    return _review_instruction(_prompt_only(tool_input, _blob(tool_input)))
def _readonly_same_host_reviewer(tool_input: object) -> bool:
    """Subagent type contains reviewer, the text is an adversarial review, and nothing edits a product file."""
    if _REVIEW_TYPE.search(_subagent_type(tool_input) or "") is None:
        return False
    if _REVIEW_TEXT.search(_blob(tool_input)) is None:
        return False
    return not _reviewer_changes_product(tool_input)
def _session_id_flag(session_id: str) -> str:
    raw = str(session_id or "").strip()
    if not raw or any(ord(ch) < 32 or ord(ch) == 127 for ch in raw) or not _safe_session_key(raw):
        return ""
    if re.fullmatch(r"[A-Za-z0-9._:-]+", raw):
        return f" --session-id {raw}"
    quoted = subprocess.list2cmdline([raw]) if os.name == "nt" else shlex.quote(raw)
    return f" --session-id {quoted}"
def _small_product_reviewer_denial(tool_input: object, cwd: Path, session_id: str = "") -> str | None:
    if _recorded_tier(cwd) != "small" or not _reviewer_changes_product(tool_input):
        return None
    hint = _session_id_flag(session_id)
    return _SMALL_REVIEWER_EDIT.replace("delegation record ", f"delegation record{hint} ", 1) if hint else _SMALL_REVIEWER_EDIT
_SCRIPT_READ_MAX = 262144
_PY_BIN = re.compile(r"^python(?:3(?:\.\d+)?)?(?:\.exe)?$", re.IGNORECASE)
_PY_SHORT_C = re.compile(r"^-[BEqsSuv]*c(.*)$")
_QUOTED_PATH = re.compile(r"""(?P<q>['"])(?P<path>(?:\\.|(?!\1).){1,500})\1""")
SESSION_MODE_NAME = ".chaos-engine-state/session-mode.json"
EXECUTION_MODES = ("single", "orchestrated")
def session_mode_path(root: Path, session_id: str = "") -> Path:
    state = _state_dir_dg(root)
    safe = _safe_session_key(session_id)
    if safe:
        return state / "sessions" / f"{safe}.execution-mode.json"
    return state / "session-mode.json"
def _read_mode_file(path: Path) -> str:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return ""
    if not isinstance(payload, dict):
        return ""
    return str(payload.get("mode") or "").strip().casefold()
def _raw_session_mode(
    root: Path, *, session_id: str = "", parent_session_id: str = "", is_subagent: bool = False
) -> str:
    if session_id:
        scoped = _read_mode_file(session_mode_path(root, session_id))
        if scoped:
            return scoped
    for parent_sid in _parent_session_candidates(
        session_id, parent_session_id=parent_session_id, is_subagent=is_subagent
    ):
        parent_scoped = _read_mode_file(session_mode_path(root, parent_sid))
        if parent_scoped:
            return parent_scoped
    return _read_mode_file(session_mode_path(root))
def _config_execution_mode(root: Path) -> str:
    for candidate in (root / ".chaos-engine.toml", root / ".chaos-engine" / "config.toml"):
        if not candidate.is_file():
            continue
        try:
            import tomllib
            with candidate.open("rb") as handle:
                doc = tomllib.load(handle)
        except Exception:
            continue
        sec = doc.get("execution") if isinstance(doc, dict) else None
        if isinstance(sec, dict):
            raw = str(sec.get("mode") or "").strip().casefold()
            if raw in {"single", "orchestrated"}:
                return raw
    return ""
def execution_mode(
    root: Path, *, session_id: str = "", parent_session_id: str = "", is_subagent: bool = False
) -> str:
    """Return ``single`` (default) or ``orchestrated`` for *root*."""
    env_mode = os.environ.get("CHAOS_ENGINE_EXECUTION_MODE", "").strip().casefold()
    if env_mode in {"single", "orchestrated"}:
        return env_mode
    session_mode = _raw_session_mode(
        root, session_id=session_id, parent_session_id=parent_session_id, is_subagent=is_subagent
    )
    if session_mode in {"orchestrated", "orchestrate-only"}:
        return "orchestrated"
    if session_mode == "single":
        return "single"
    cfg_mode = _config_execution_mode(root)
    if cfg_mode:
        return cfg_mode
    return "single"
def set_execution_mode(root: Path, mode: str, *, session_id: str = "") -> Path:
    """Persist ``single``, ``orchestrated``, or ``orchestrate-only`` mode atomically."""
    normalized = str(mode or "").strip().casefold()
    if normalized not in {"single", "orchestrated", "orchestrate-only"}:
        raise ValueError(f"unsupported execution mode: {mode!r}")
    target = session_mode_path(project_root(root), session_id)
    _atomic_write_text(target, json.dumps({"mode": normalized}) + "\n")
    return target
def _orchestrate_only(
    root: Path, *, session_id: str = "", parent_session_id: str = "", is_subagent: bool = False
) -> bool:
    return _raw_session_mode(
        root, session_id=session_id, parent_session_id=parent_session_id, is_subagent=is_subagent
    ) in {"orchestrate-only", "orchestrated"} or execution_mode(
        root, session_id=session_id, parent_session_id=parent_session_id, is_subagent=is_subagent
    ) == "orchestrated"
def _is_harness_script(resolved_script: Path) -> bool:
    try:
        harness_root = Path(__file__).resolve().parents[1]
        rel_self = resolved_script.relative_to(harness_root).parts
        if rel_self and (
            rel_self[0] in {"hooks", "runtime"} or rel_self == ("tool.py",)
        ):
            return True
    except (ValueError, OSError):
        pass
    try:
        repo_top = Path(__file__).resolve().parents[2]
        rel_top = resolved_script.relative_to(repo_top).parts
        if rel_top in {("tool.py",), ("scripts", "agents", "reflection.py")}:
            return True
    except (ValueError, OSError):
        pass
    if resolved_script.name == "tool.py" and (
        (resolved_script.parent / "hooks" / "guard.py").is_file()
        or (
            (resolved_script.parent / "harness" / "tool.py").is_file()
            and (resolved_script.parent / "harness" / "hooks" / "guard.py").is_file()
        )
    ):
        return True
    if resolved_script.name == "reflection.py" and (
        (
            resolved_script.parent.name == "hooks"
            and (resolved_script.parent / "guard.py").is_file()
            and (resolved_script.parent.parent / "tool.py").is_file()
        )
        or (
            resolved_script.parent.name == "agents"
            and resolved_script.parent.parent.name == "scripts"
            and (resolved_script.parent.parent.parent / "harness" / "hooks" / "guard.py").is_file()
        )
    ):
        return True
    up_mod = _user_paths_dg()
    if up_mod is not None:
        try:
            user_data = up_mod.data_dir().resolve()
            for sub in ("payload", "current"):
                base = user_data / sub
                if resolved_script == base or base in resolved_script.parents:
                    return True
        except (OSError, RuntimeError, AttributeError):
            pass
    return False
_CD_FLAG_CHARS_DG = frozenset({"P", "L", "e", "@"})
def _is_cd_flag_dg(tok: str) -> bool:
    return tok.startswith("-") and len(tok) > 1 and tok != "--" and set(tok[1:]) <= _CD_FLAG_CHARS_DG
def _statement_cd_target(statement: str, cwd: Path) -> Path | None:
    stripped = statement.strip().lstrip("(").rstrip(")").strip()
    try:
        words = shlex.split(stripped)
    except ValueError:
        return None
    if not words or words[0] not in {"cd", "chdir", "pushd"}:
        return None
    args = words[1:]
    idx = 0
    while idx < len(args):
        tok = args[idx]
        if tok == "--":
            idx += 1
            break
        if _is_cd_flag_dg(tok):
            idx += 1
            continue
        break
    if idx >= len(args):
        return None
    raw = args[idx]
    if not raw or raw in {"-", "~"} or raw.startswith("$"):
        return None
    target = Path(raw).expanduser()
    if not target.is_absolute():
        target = Path(cwd) / target
    return _resolve_existing_ancestor(target)
def _iter_statements_with_cwd_dg(command: str, cwd: Path) -> list[tuple[str, Path]]:
    cur = Path(cwd)
    out: list[tuple[str, Path]] = []
    cleaned = _strip_quoted_heredocs_dg(command)
    for statement in _split_shell_statements_dg(cleaned):
        stripped = statement.strip()
        if stripped.startswith("(") and not stripped.endswith(")"):
            out.append((stripped.lstrip("(").strip(), cur))
            nxt = _statement_cd_target(stripped.lstrip("(").strip(), cur)
            if nxt is not None:
                cur = nxt
            continue
        if stripped.endswith(")") and not stripped.startswith("("):
            inner = stripped.rstrip(")").strip()
            out.append((inner, cur))
            cur = Path(cwd)
            continue
        out.append((stripped, cur))
        next_dir = _statement_cd_target(stripped, cur)
        if next_dir is not None:
            cur = next_dir
    return out
_READONLY_SCRIPT_FLAGS_DG = frozenset({"-h", "--help", "-V", "--version"})
_HELP_MODULES_DG = frozenset({"argparse", "optparse", "click", "typer"})
_DANGEROUS_HELP_NAMES_DG = frozenset({"open", "exec", "eval", "__import__", "compile", "system", "popen", "subprocess", "shutil", "os"})
def _has_real_help_cli_ast(tree) -> bool:
    import ast
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".", 1)[0] in _HELP_MODULES_DG:
                    return True
        elif isinstance(node, ast.ImportFrom) and node.module:
            if node.module.split(".", 1)[0] in _HELP_MODULES_DG:
                return True
    return False
def _expr_is_safe_help_expr(node, pa, local_funcs: set[str]) -> bool:
    import ast
    if node is None:
        return True
    for sub in ast.walk(node):
        if isinstance(sub, ast.Name) and sub.id in _DANGEROUS_HELP_NAMES_DG:
            return False
        if isinstance(sub, ast.Call):
            if isinstance(sub.func, ast.Name) and (
                sub.func.id in local_funcs or sub.func.id in _DANGEROUS_HELP_NAMES_DG
            ):
                return False
            if isinstance(sub.func, ast.Attribute) and isinstance(sub.func.value, ast.Name) and sub.func.value.id in _DANGEROUS_HELP_NAMES_DG:
                return False
            try:
                if pa.python_source_mutates_files(ast.unparse(sub)):
                    return False
            except Exception:
                return False
    return True
def _is_main_guard_if(stmt) -> bool:
    import ast
    return (
        isinstance(stmt, ast.If)
        and isinstance(stmt.test, ast.Compare)
        and isinstance(stmt.test.left, ast.Name)
        and stmt.test.left.id == "__name__"
        and len(stmt.test.ops) == 1
        and isinstance(stmt.test.ops[0], ast.Eq)
        and len(stmt.test.comparators) == 1
        and isinstance(stmt.test.comparators[0], ast.Constant)
        and stmt.test.comparators[0].value == "__main__"
    )
def _is_parse_args_stmt(stmt) -> bool:
    import ast
    for sub in ast.walk(stmt):
        if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute) and sub.func.attr == "parse_args":
            return True
    return False
def _top_level_has_mutation(tree, pa) -> bool:
    import ast
    local_funcs: set[str] = {
        n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    def _alias_unsafe(stmt) -> bool:
        targets = []
        val = None
        if isinstance(stmt, ast.Assign):
            targets, val = stmt.targets, stmt.value
        elif isinstance(stmt, ast.AnnAssign):
            targets, val = [stmt.target], stmt.value
        if val is not None and not _expr_is_safe_help_expr(val, pa, local_funcs):
            return True
        if targets and isinstance(val, ast.Name) and val.id in _DANGEROUS_HELP_NAMES_DG:
            return True
        return False
    def _def_header_or_class_mutates(stmt) -> bool:
        for dec in getattr(stmt, "decorator_list", ()):
            if not _expr_is_safe_help_expr(dec, pa, local_funcs):
                return True
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for d in list(stmt.args.defaults) + [x for x in stmt.args.kw_defaults if x is not None]:
                if not _expr_is_safe_help_expr(d, pa, local_funcs):
                    return True
            return False
        if isinstance(stmt, ast.ClassDef):
            for base in list(stmt.bases) + [kw.value for kw in stmt.keywords]:
                if not _expr_is_safe_help_expr(base, pa, local_funcs):
                    return True
            for member in stmt.body:
                if isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    if _def_header_or_class_mutates(member):
                        return True
                elif _stmts_mutate([member], stop_on_parse_args=False):
                    return True
            return False
        return False
    def _stmts_mutate(stmts: list, *, stop_on_parse_args: bool) -> bool:
        for stmt in stmts:
            if isinstance(stmt, (ast.Import, ast.ImportFrom, ast.Pass)):
                continue
            if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant):
                continue
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                if _def_header_or_class_mutates(stmt):
                    return True
                continue
            if _is_main_guard_if(stmt):
                if _stmts_mutate(stmt.body, stop_on_parse_args=True):
                    return True
                continue
            if isinstance(stmt, (ast.Assign, ast.AnnAssign)):
                if _alias_unsafe(stmt):
                    return True
                if stop_on_parse_args and _is_parse_args_stmt(stmt):
                    return False
                continue
            if stop_on_parse_args and _is_parse_args_stmt(stmt):
                if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
                    for arg in list(stmt.value.args) + [kw.value for kw in stmt.value.keywords]:
                        if not _expr_is_safe_help_expr(arg, pa, local_funcs):
                            return True
                    return False
            if isinstance(stmt, ast.If):
                if not _expr_is_safe_help_expr(stmt.test, pa, local_funcs):
                    return True
                if _stmts_mutate(stmt.body, stop_on_parse_args=stop_on_parse_args) or _stmts_mutate(
                    stmt.orelse, stop_on_parse_args=stop_on_parse_args
                ):
                    return True
                continue
            try:
                src = ast.unparse(stmt)
            except Exception:
                return True
            if pa.python_source_mutates_files(src):
                return True
            for sub in ast.walk(stmt):
                if isinstance(sub, ast.Call) and not _expr_is_safe_help_expr(sub, pa, local_funcs):
                    return True
        return False
    return _stmts_mutate(tree.body, stop_on_parse_args=True)
def _script_invoked_for_help_dg(script_text: str, trailing_args: list[str]) -> bool:
    """True only for standalone ``-h/--help/-V/--version`` on an AST-verified CLI with zero pre-parse mutations."""
    import ast
    if len(trailing_args) != 1 or trailing_args[0] not in _READONLY_SCRIPT_FLAGS_DG:
        return False
    try:
        tree = ast.parse(script_text)
    except SyntaxError:
        return False
    if not _has_real_help_cli_ast(tree):
        return False
    return not _top_level_has_mutation(tree, _prompt_ast())
def _python_sources_with_paths(statement: str, cwd: Path) -> list[tuple[str, Path | None]]:
    try:
        words = shlex.split(statement)
    except ValueError:
        return []
    pa = _prompt_ast()
    sources: list[tuple[str, Path | None]] = []
    for kind, value, trailing_args in pa.iter_python_cli_targets(words, _PY_BIN, _PY_SHORT_C):
        if kind == "code":
            sources.append((value, None))
            continue
        script = Path(value) if Path(value).is_absolute() else Path(cwd) / value
        resolved_script = script
        try:
            resolved_script = script.resolve()
            skip = _is_harness_script(resolved_script) or pa.is_readonly_ci_script_call(resolved_script, trailing_args, project_root(resolved_script))
            if not skip:
                for root_cand in (project_root(cwd).resolve(), project_root(resolved_script).resolve()):
                    try:
                        rel_parts = resolved_script.relative_to(root_cand).parts
                        if rel_parts and rel_parts[0] in {".chaos-engine", ".chaos-engine-state"}:
                            skip = True
                            break
                    except ValueError:
                        continue
            if skip:
                continue
        except OSError:
            pass
        try:
            script_text = script.read_text(encoding="utf-8")[:_SCRIPT_READ_MAX]
            if not _script_invoked_for_help_dg(script_text, trailing_args):
                sources.append((script_text, resolved_script))
        except (OSError, UnicodeError):
            pass
    return sources
def _python_sources_for_statement(statement: str, cwd: Path) -> list[str]:
    return [source for source, _script_path in _python_sources_with_paths(statement, cwd)]
def _python_sources(command: str, cwd: Path) -> list[str]:
    sources: list[str] = []
    for statement, eff_cwd in _iter_statements_with_cwd_dg(command, cwd):
        sources.extend(_python_sources_for_statement(statement, eff_cwd))
    for body_text, _eff_cwd in _python_heredoc_sources(command, cwd):
        sources.append(body_text)
    return sources
_NON_PATH_CHARS_DG = frozenset("\n\r\t|*?\0")
def _product_edit_path(raw: str, cwd: Path) -> str | None:
    text = raw.strip()
    if not text or text.startswith(("http://", "https://", "#", "(?:", "^(", "\\")):
        return None
    if "/" not in text and "\\" not in text:
        return None
    if any(ch in _NON_PATH_CHARS_DG for ch in text) or "(?:" in text or "^(" in text:
        return None
    if " " in text and len(text.split()) > 6 and (": " in text or ". " in text):
        return None
    path = Path(text)
    if not path.is_absolute():
        path = Path(cwd) / path
    try:
        resolved = path.resolve()
        root = project_root(cwd).resolve()
    except OSError:
        return None
    if _is_agent_scratch_path(resolved.as_posix()):
        return None
    for root_cand in (root, project_root(resolved).resolve()):
        try:
            rel = resolved.relative_to(root_cand)
            if rel.parts and rel.parts[0] in {".chaos-engine", ".chaos-engine-state"}:
                return None
        except ValueError:
            pass
    if not _is_non_project_host_root(root) and (resolved == root or root in resolved.parents):
        return resolved.as_posix()
    for cand in (resolved, *resolved.parents):
        if cand == cand.parent:
            break
        if (cand / ".git").exists():
            return resolved.as_posix()
    return None
def _ast_const_path(
    node,
    env: dict[str, str],
    mod_aliases: dict[str, str] | None = None,
    from_aliases: dict[str, tuple[str, str]] | None = None,
    path_names: frozenset[str] = frozenset({"Path", "PosixPath", "WindowsPath", "PurePath"}),
) -> str | None:
    import ast
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name):
        return env.get(node.id)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        left = _ast_const_path(node.left, env, mod_aliases, from_aliases, path_names)
        right = _ast_const_path(node.right, env, mod_aliases, from_aliases, path_names)
        if left and right:
            return f"{left.rstrip('/')}/{right.lstrip('/')}"
    if isinstance(node, ast.Call) and not node.keywords:
        func = node.func
        is_path_ctor = (isinstance(func, ast.Name) and func.id in path_names) or (
            isinstance(func, ast.Attribute)
            and isinstance(func.value, ast.Name)
            and (mod_aliases or {}).get(func.value.id, func.value.id) == "pathlib"
            and func.attr in {"Path", "PosixPath", "WindowsPath", "PurePath"}
        )
        is_os_path_join = (
            (
                isinstance(func, ast.Attribute)
                and func.attr == "join"
                and (
                    (
                        isinstance(func.value, ast.Attribute)
                        and func.value.attr == "path"
                        and isinstance(func.value.value, ast.Name)
                        and (mod_aliases or {}).get(func.value.value.id, func.value.value.id) == "os"
                    )
                    or (
                        isinstance(func.value, ast.Name)
                        and (mod_aliases or {}).get(func.value.id, func.value.id) in {"os.path", "posixpath", "ntpath"}
                    )
                )
            )
            or (
                isinstance(func, ast.Name)
                and (from_aliases or {}).get(func.id) in {("os.path", "join"), ("posixpath", "join"), ("ntpath", "join")}
            )
        )
        if is_path_ctor or is_os_path_join:
            parts: list[str] = []
            for arg in node.args:
                part = _ast_const_path(arg, env, mod_aliases, from_aliases, path_names)
                if not part:
                    return None
                parts.append(part)
            return "/".join(p.rstrip("/") if i < len(parts) - 1 else p for i, p in enumerate(parts)) if parts else None
    return None
def _kw_call_arg(node, name: str, pos: int):
    for kw in node.keywords:
        if kw.arg == name:
            return kw.value
    if len(node.args) > pos:
        return node.args[pos]
    return None
def _ast_mutating_paths(source: str) -> list[str] | None:
    import ast
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, TypeError):
        return None
    pa = _prompt_ast()
    mod_aliases: dict[str, str] = {}
    from_aliases: dict[str, tuple[str, str]] = {}
    path_names_set = {"Path", "PosixPath", "WindowsPath", "PurePath"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                mod_aliases[alias.asname or alias.name] = alias.name
        elif isinstance(node, ast.ImportFrom):
            mod = str(node.module or "")
            for alias in node.names:
                local = alias.asname or alias.name
                from_aliases[local] = (mod, alias.name)
                if mod == "pathlib" and alias.name in path_names_set:
                    path_names_set.add(local)
    path_names = frozenset(path_names_set)
    env: dict[str, list[str]] = {}
    ambiguous_vars: set[str] = set()
    def _invalidate(target_node) -> None:
        if target_node is None:
            return
        for sub in ast.walk(target_node):
            if isinstance(sub, ast.Name):
                ambiguous_vars.add(sub.id)
                env.pop(sub.id, None)
    def _add_const(target_id: str, val: str | None) -> None:
        if not val or target_id in ambiguous_vars:
            ambiguous_vars.add(target_id)
            env.pop(target_id, None)
            return
        vals = env.setdefault(target_id, [])
        if val not in vals:
            vals.append(val)
    def _scan_stmt(stmt) -> None:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args_obj = stmt.args
            for arg_node in (
                *getattr(args_obj, "posonlyargs", ()),
                *args_obj.args,
                *args_obj.kwonlyargs,
                *(a for a in (args_obj.vararg, args_obj.kwarg) if a is not None),
            ):
                ambiguous_vars.add(arg_node.arg)
                env.pop(arg_node.arg, None)
            for child in stmt.body:
                _scan_stmt(child)
            return
        if isinstance(stmt, ast.Assign):
            if len(stmt.targets) != 1 or not isinstance(stmt.targets[0], ast.Name):
                for target in stmt.targets:
                    _invalidate(target)
                return
            target_id = stmt.targets[0].id
            first_env = {k: v[-1] for k, v in env.items() if v}
            _add_const(target_id, _ast_const_path(stmt.value, first_env, mod_aliases, from_aliases, path_names))
            return
        if isinstance(stmt, ast.AugAssign):
            if isinstance(stmt.target, ast.Name) and isinstance(stmt.op, ast.Add):
                target_id = stmt.target.id
                first_env = {k: v[-1] for k, v in env.items() if v}
                rhs = _ast_const_path(stmt.value, first_env, mod_aliases, from_aliases, path_names)
                if rhs and target_id not in ambiguous_vars and target_id in env:
                    base = env[target_id][-1]
                    _add_const(target_id, base + rhs)
                    return
            _invalidate(stmt.target)
            return
        if isinstance(stmt, ast.AnnAssign):
            if isinstance(stmt.target, ast.Name) and stmt.value is not None:
                first_env = {k: v[-1] for k, v in env.items() if v}
                _add_const(stmt.target.id, _ast_const_path(stmt.value, first_env, mod_aliases, from_aliases, path_names))
                return
            _invalidate(stmt.target)
            return
        if isinstance(stmt, ast.Delete):
            for target in stmt.targets:
                _invalidate(target)
            return
        if isinstance(stmt, (ast.For, ast.AsyncFor)):
            _invalidate(stmt.target)
        elif isinstance(stmt, (ast.With, ast.AsyncWith)):
            for item in stmt.items:
                _invalidate(item.optional_vars)
        elif isinstance(stmt, ast.ExceptHandler) and stmt.name:
            ambiguous_vars.add(stmt.name)
            env.pop(stmt.name, None)
        for child in ast.iter_child_nodes(stmt):
            if isinstance(child, (ast.Lambda, ast.comprehension)):
                if isinstance(child, ast.Lambda):
                    args_obj = child.args
                    for arg_node in (
                        *getattr(args_obj, "posonlyargs", ()),
                        *args_obj.args,
                        *args_obj.kwonlyargs,
                        *(a for a in (args_obj.vararg, args_obj.kwarg) if a is not None),
                    ):
                        ambiguous_vars.add(arg_node.arg)
                        env.pop(arg_node.arg, None)
                else:
                    _invalidate(child.target)
            elif isinstance(child, ast.NamedExpr):
                _invalidate(child.target)
            else:
                _scan_stmt(child)
    _scan_stmt(tree)
    single_env = {k: v[0] for k, v in env.items() if len(v) == 1}
    multi_env = {k: v for k, v in env.items() if len(v) > 1}
    raw_paths: list[str] = []
    def _resolve_all(arg_node) -> list[str] | None:
        if arg_node is None:
            return None
        if isinstance(arg_node, ast.Name) and arg_node.id in multi_env:
            return list(multi_env[arg_node.id])
        if (
            isinstance(arg_node, ast.Call)
            and isinstance(arg_node.func, ast.Name)
            and arg_node.func.id in path_names
            and not arg_node.keywords
            and len(arg_node.args) == 1
            and isinstance(arg_node.args[0], ast.Name)
            and arg_node.args[0].id in multi_env
        ):
            return list(multi_env[arg_node.args[0].id])
        val = _ast_const_path(arg_node, single_env, mod_aliases, from_aliases, path_names)
        return [val] if val else None
    def _record_target(arg_node) -> bool:
        vals = _resolve_all(arg_node)
        if not vals:
            return False
        raw_paths.extend(vals)
        return True
    _OS_ONE_ARG = {"remove", "removedirs", "rmdir", "unlink", "chmod", "chown", "mkdir", "makedirs", "rmtree"}
    _TWO_ARG_BOTH = {"rename", "renames", "replace", "link", "symlink", "move", "move_into", "copy", "copy2", "copyfile", "copytree", "copy_into"}
    _PATH_TWO_ARG = {"rename", "replace", "symlink_to", "hardlink_to", "copy", "copy_into", "move", "move_into"}
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Name):
            if func.id in {"exec", "eval", "compile", "__import__"}:
                return None
            if func.id == "open":
                if not pa.is_readonly_open_call(node) and not _record_target(_kw_call_arg(node, "file", 0)):
                    return None
            elif func.id in from_aliases:
                mod, orig = from_aliases[func.id]
                if mod in {"os", "shutil"}:
                    if orig == "open" or orig in _OS_ONE_ARG:
                        if not _record_target(_kw_call_arg(node, "path", 0)):
                            return None
                    elif orig in _TWO_ARG_BOTH:
                        if not (
                            _record_target(_kw_call_arg(node, "src", 0))
                            and _record_target(_kw_call_arg(node, "dst", 1))
                        ):
                            return None
                    elif orig in pa._OS_SHUTIL_MUTATE or orig in pa._SCRIPT_MUTATE_METHODS:
                        return None
        elif isinstance(func, ast.Attribute):
            attr = func.attr
            mod_name = mod_aliases.get(func.value.id, func.value.id) if isinstance(func.value, ast.Name) else ""
            if mod_name in {"os", "shutil"}:
                if attr == "open" or attr in _OS_ONE_ARG:
                    if not _record_target(_kw_call_arg(node, "path", 0)):
                        return None
                elif attr in _TWO_ARG_BOTH:
                    if not (
                        _record_target(_kw_call_arg(node, "src", 0))
                        and _record_target(_kw_call_arg(node, "dst", 1))
                    ):
                        return None
                elif attr in pa._OS_SHUTIL_MUTATE or attr in pa._SCRIPT_MUTATE_METHODS:
                    return None
            elif attr == "open":
                if not pa.is_readonly_open_call(node) and not _record_target(func.value):
                    return None
            elif attr in _PATH_TWO_ARG:
                if not (_record_target(func.value) and _record_target(_kw_call_arg(node, "target", 0))):
                    return None
            elif attr == "dump" and mod_name == "ast":
                continue
            elif attr in pa._SCRIPT_MUTATE_METHODS:
                if not _record_target(func.value):
                    return None
            elif attr in pa._OS_SHUTIL_MUTATE:
                return None
    return raw_paths
