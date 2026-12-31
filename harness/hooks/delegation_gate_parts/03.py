from __future__ import annotations
ESSENTIAL_SUBAGENT_PILLARS = (
    "Essential Pillars: caveman=ultra; ponytail=ultra; radio silence "
    "(Off only: stop caveman, stop ponytail, verbose mode, stop radio silence, "
    "normal mode, --without-caveman, --without-ponytail).\n"
    "Graphify: `python3 .chaos-engine/tool.py brain explain <symbol>` "
    "(or `retrieve --store graphify`). "
    'MemPalace: `python3 .chaos-engine/tool.py retrieve --store mempalace "<question>"`. '
    'Memory: `python3 .chaos-engine/tool.py memory query "<constraint>"`.\n'
    "Two-Strike Architect Rule: after 2 consecutive failed patch/fix attempts, "
    "STOP editing, step back as Architect, run RCA + Graphify/MemPalace, "
    "and replan before a 3rd edit."
)
_ESSENTIAL_SUBAGENT_PILLARS_JSON = json.dumps(ESSENTIAL_SUBAGENT_PILLARS)[1:-1]
COMPANION_INHERIT = ESSENTIAL_SUBAGENT_PILLARS
_REQUIRED_PILLAR_TOKENS = (
    "caveman=ultra",
    "ponytail=ultra",
    "radio silence",
    "graphify",
    "mempalace",
    "memory",
)
ESSENTIAL_PILLARS_TEMPLATE = (
    "Essential Pillars: caveman=ultra; ponytail=ultra; radio silence; "
    "Graphify (tool.py brain explain); MemPalace (tool.py retrieve --store mempalace); "
    "Memory (tool.py memory query)."
)
_INLINE_PILLAR_REMEDIATION = f"Copy-paste:\n{ESSENTIAL_PILLARS_TEMPLATE}"
_OFF_CATALOG_RE = re.compile(
    r"off(?:\s+only)?:\s*stop caveman,\s*stop ponytail[^.\n)]*",
    re.IGNORECASE,
)
_COMPANION_OFF = (
    "stop caveman",
    "stop ponytail",
    "--without-caveman",
    "--without-ponytail",
    "stop radio silence",
)
_PLAN_STEP_NAME = ".chaos-engine-state/delegation-plan-step.json"
_LEGIT_ESCALATION = frozenset({"escalated-after-fail", "complex-scope"})
def companion_flags_denied(text: str) -> str | None:
    """Subagent prompts and briefs keep all 5 pillars and reject unrequested opt-outs.
    The Off/Off only catalog clause is the inheritance stamp, not a request to disable them.
    """
    folded = text.casefold()
    body = _OFF_CATALOG_RE.sub("", folded)
    if any(token in body for token in _COMPANION_OFF):
        return (
            "delegation ladder: a subagent brief keeps "
            "caveman=ultra, ponytail=ultra, and radio silence."
        )
    missing = [token for token in _REQUIRED_PILLAR_TOKENS if token not in folded]
    if not missing:
        return None
    return (
        "delegation ladder: subagent dispatch missing essential pillars "
        f"({', '.join(missing)}). {_INLINE_PILLAR_REMEDIATION}"
    )
def audit_writer_tier(receipt: dict, tool_input: object = None) -> str | None:
    """Block a top writer tier that was not escalated. Legitimate reasons pass."""
    reason = str(receipt.get("escalation_reason") or "")
    recorded = str(receipt.get("writer_tier") or "")
    requested = _requested_writer_tier(tool_input)
    tops = {item for item in (requested, recorded) if item}
    if not tops:
        return None
    post_report = (
        receipt.get("follows_report") is True
        and reason == "follows-adv-or-ci-report"
    )
    high_allowed = reason in _LEGIT_ESCALATION or post_report
    if "xhigh" in tops or ("high" in tops and not high_allowed):
        return (
            "delegation ladder: unnecessary top-tier writer. "
            "Escalate only after failure or for complex scope."
        )
    return None
def _requested_writer_tier(tool_input: object) -> str:
    if not isinstance(tool_input, dict):
        return ""
    chunks = []
    for key in ("model", "model_slug", "writer_tier"):
        value = tool_input.get(key)
        if isinstance(value, str):
            chunks.append(value)
    text = " ".join(chunks).casefold()
    if not text:
        return ""
    if "xhigh" in text:
        return "xhigh"
    if re.search(r"(^|[^a-z])high([^a-z]|$)", text):
        return "high"
    if "medium" in text:
        return "medium"
    if re.search(r"(^|[^a-z])low([^a-z]|$)", text):
        return "low"
    return ""
def _routing():
    return _load_runtime("runtime/model_routing.py")
def _autoseed():
    return _load_runtime("runtime/plan_autoseed.py")
def _plan_model():
    return _load_runtime("runtime/plan_model.py")
def _plan_task(root: Path | None = None, session_id: str = "") -> str:
    try:
        return _autoseed().resolve_active_plan(root, session_id=session_id)
    except Exception:
        task = os.environ.get("CHAOS_ENGINE_PLAN_TASK", "").strip()
        return task if (task and re.fullmatch(r"[A-Za-z0-9_.-]{1,96}", task)) else "session"
def _step_id(role: str, target: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9]", "", role)[:16] or "writer"
    digest = hashlib.sha256(f"{role}\n{target}".encode()).hexdigest()[:10]
    return f"dlg-{slug}-{digest}"
def _role_target(tool_input: object, receipt: dict | None, kind: str) -> tuple[str, str]:
    role = _subagent_type(tool_input) or kind or "writer"
    target = ""
    if isinstance(tool_input, dict):
        for key in ("description", "name", "target"):
            value = tool_input.get(key)
            if isinstance(value, str) and value.strip():
                target = value.strip()
                break
    if not target and receipt is not None:
        target = Path(str(receipt.get("brief") or "")).name or str(receipt.get("why") or "task")
    return role[:40] or "writer", (target or "task")[:80]
def _state_dir_dg(root: Path) -> Path:
    if (root / ".chaos-engine").is_dir():
        return root / ".chaos-engine-state"
    up = _user_paths_dg()
    if up is not None and hasattr(up, "workspace_state_dir"):
        try:
            return up.workspace_state_dir(root)
        except Exception:
            pass
    try:
        return _plan_model()._state_dir_for(root)
    except Exception:
        return root / ".chaos-engine-state"
def _plan_step_path(root: Path) -> Path:
    return _state_dir_dg(root) / "delegation-plan-step.json"
def _call_step_path(root: Path, call_id: str) -> Path | None:
    clean = re.sub(r"[^A-Za-z0-9_.:-]", "", str(call_id or "").strip())[:80]
    return (_state_dir_dg(root) / "delegation-steps" / f"{clean}.json") if clean else None
def _delegation_scope_token(root: Path, session_id: str = "", terminal_key: str = "") -> str:
    try:
        pm = _plan_model()
        sid = pm.unwrap_session_id(session_id) if session_id else ""
        tkey = str(terminal_key or pm.current_terminal_key(root) or "").strip()
    except Exception:
        sid, tkey = str(session_id or "").strip(), str(terminal_key or "").strip()
    if not sid and not tkey:
        return ""
    return hashlib.sha256(f"{sid}\n{tkey}".encode("utf-8")).hexdigest()[:12]
def _scope_step_path(root: Path, session_id: str = "", terminal_key: str = "") -> Path | None:
    tok = _delegation_scope_token(root, session_id=session_id, terminal_key=terminal_key)
    return (_state_dir_dg(root) / "delegation-steps" / f"scope-{tok}.json") if tok else None
def _delegation_doc_matches(path: Path, *, session_id: str = "", terminal_key: str = "") -> bool:
    try:
        sid = _plan_model().unwrap_session_id(session_id) if session_id else ""
    except Exception:
        sid = str(session_id or "").strip()
    tkey = str(terminal_key or "").strip()
    if not sid and not tkey:
        return True
    try:
        raw = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    except (OSError, json.JSONDecodeError):
        return False
    if not isinstance(raw, dict):
        return True
    dsid = str(raw.get("sessionId") or "").strip()
    dtkey = str(raw.get("terminalKey") or "").strip()
    if sid and dsid and dsid != sid:
        return False
    if tkey and dtkey and dtkey != tkey:
        return False
    return not (sid and not dsid and tkey and not dtkey)
def has_open_delegation_step(root: Path, *, call_id: str = "", session_id: str = "", terminal_key: str = "") -> bool:
    cpath = _call_step_path(root, call_id)
    if cpath is not None and cpath.is_file():
        return True
    tkey = str(terminal_key or "").strip()
    if not tkey:
        try:
            tkey = _plan_model().current_terminal_key(root)
        except Exception:
            tkey = ""
    spath = _scope_step_path(root, session_id=session_id, terminal_key=tkey)
    if spath is not None and spath.is_file():
        return True
    for p in (_plan_step_path(root), root / _PLAN_STEP_NAME):
        if p.is_file() and _delegation_doc_matches(p, session_id=session_id, terminal_key=tkey):
            return True
    sdir = _state_dir_dg(root) / "delegation-steps"
    return bool(sdir.is_dir() and any(_delegation_doc_matches(p, session_id=session_id, terminal_key=tkey) for p in sdir.glob("*.json")))
def _remember_step(root: Path, step_id: str, task: str, *, call_id: str = "", session_id: str = "", terminal_key: str = "") -> None:
    tkey = str(terminal_key or "").strip()
    if not tkey:
        try:
            tkey = _plan_model().current_terminal_key(root)
        except Exception:
            tkey = ""
    sid = ""
    try:
        sid = _plan_model().unwrap_session_id(session_id) if session_id else ""
    except Exception:
        sid = str(session_id or "").strip()
    body = json.dumps({
        "step": step_id,
        "task": task,
        "tasks": os.environ.get("CHAOS_ENGINE_TASKS_DIR", ""),
        "call_id": call_id,
        "sessionId": sid,
        "terminalKey": tkey,
    }) + "\n"
    cpath = _call_step_path(root, call_id)
    spath = _scope_step_path(root, session_id=sid, terminal_key=tkey) if cpath is None else None
    targets = [cpath, spath]
    primary = _plan_step_path(root)
    if not primary.is_file() or _delegation_doc_matches(primary, session_id=sid, terminal_key=tkey):
        targets.append(primary)
    for path in targets:
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body, encoding="utf-8")
def _close_delegation(cwd: Path, status: str, *, call_id: str = "", session_id: str = "", terminal_key: str = "") -> None:
    root = project_root(cwd)
    tkey = str(terminal_key or "").strip()
    if not tkey:
        try:
            tkey = _plan_model().current_terminal_key(root)
        except Exception:
            tkey = ""
    cpath = _call_step_path(root, call_id)
    spath = _scope_step_path(root, session_id=session_id, terminal_key=tkey)
    primary = _plan_step_path(root)
    legacy = root / _PLAN_STEP_NAME
    chosen = (
        cpath if (cpath is not None and cpath.is_file())
        else (spath if (spath is not None and spath.is_file())
              else (primary if (primary.is_file() and _delegation_doc_matches(primary, session_id=session_id, terminal_key=tkey))
                    else (legacy if (legacy.is_file() and _delegation_doc_matches(legacy, session_id=session_id, terminal_key=tkey)) else None)))
    )
    if chosen is None:
        sdir = _state_dir_dg(root) / "delegation-steps"
        cand = sorted(
            (p for p in sdir.glob("*.json") if _delegation_doc_matches(p, session_id=session_id, terminal_key=tkey)),
            key=lambda p: p.stat().st_mtime,
        ) if sdir.is_dir() else []
        chosen = cand[0] if cand else None
    if chosen is None:
        return
    try:
        raw = json.loads(chosen.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return
    step_id, task = str(raw.get("step") or ""), str(raw.get("task") or "")
    if not step_id or not task:
        return
    end, tasks, previous = ("failed" if status == "failed" else "done"), str(raw.get("tasks") or ""), os.environ.get("CHAOS_ENGINE_TASKS_DIR")
    if tasks:
        os.environ["CHAOS_ENGINE_TASKS_DIR"] = tasks
    try:
        _autoseed().record_delegation_end(task, step_id, status=end, note=end, root=root)
    finally:
        if tasks:
            if previous is None:
                os.environ.pop("CHAOS_ENGINE_TASKS_DIR", None)
            else:
                os.environ["CHAOS_ENGINE_TASKS_DIR"] = previous
    for p in (
        chosen,
        spath if spath is not None and spath.is_file() and _read_step_id(spath) == step_id else None,
        primary if primary == chosen or (primary.is_file() and _read_step_id(primary) == step_id and _delegation_doc_matches(primary, session_id=session_id, terminal_key=tkey)) else None,
        legacy if legacy != primary and legacy.is_file() and _read_step_id(legacy) == step_id and _delegation_doc_matches(legacy, session_id=session_id, terminal_key=tkey) else None,
    ):
        if p is not None:
            try:
                p.unlink(missing_ok=True)
            except OSError:
                pass
def _read_step_id(path: Path) -> str:
    try:
        return str(json.loads(path.read_text(encoding="utf-8")).get("step") or "") if path.is_file() else ""
    except (OSError, json.JSONDecodeError):
        return ""
def note_subagent_stop(cwd: Path, *, failed: bool = False, call_id: str = "", session_id: str = "", terminal_key: str = "") -> None:
    """SubagentStop: mark the open delegation step done or failed."""
    _close_delegation(cwd, "failed" if failed else "done", call_id=call_id, session_id=session_id, terminal_key=terminal_key)
def _open_named(root: Path, step_id: str, role: str, target: str, *, session_id: str = "", call_id: str = "") -> None:
    autoseed, model = _autoseed(), _plan_model()
    sid = model.unwrap_session_id(session_id) if hasattr(model, "unwrap_session_id") else session_id
    tkey = model.current_terminal_key(root) if hasattr(model, "current_terminal_key") else ""
    task, active = _plan_task(root, session_id=sid), f"{role}/{target}"
    previous, scoped = os.environ.get("CHAOS_ENGINE_TASKS_DIR"), False
    local_tasks = _state_dir_dg(root) / "tasks"
    if not previous and ((local_tasks / f"{task}.plan.json").is_file() or (not sid and model.load(task) is None)):
        os.environ["CHAOS_ENGINE_TASKS_DIR"] = local_tasks.as_posix()
        scoped = True
    try:
        existing = model.load(task)
        has_step = bool(existing is not None and any(isinstance(s, dict) and s.get("id") == step_id for s in existing.get("steps") or []))
        real_open = [s for s in (existing.get("steps") or []) if isinstance(s, dict) and not autoseed._is_delegation(s) and not autoseed.is_autoseeded_step(s) and s.get("status") in {"pending", "in_progress"}] if (existing is not None and not has_step) else []
        matched = autoseed.match_step({"steps": real_open}, f"{role} {target}", statuses=frozenset({"pending", "in_progress"}), allow_sequential=True) if real_open else None
        if matched is not None:
            matched_id = str(matched.get("id") or step_id)
            autoseed.advance_matching_step(task, matched_id, to_status="in_progress", active_text=active, note=active, root=root)
            _remember_step(root, matched_id, task, call_id=call_id, session_id=sid, terminal_key=tkey)
            return
        autoseed.record_delegation_start(task, step_id, active, note=active, root=root, session_id=sid)
        _remember_step(root, step_id, task, call_id=call_id, session_id=sid, terminal_key=tkey)
    finally:
        if scoped:
            os.environ.pop("CHAOS_ENGINE_TASKS_DIR", None)
def _maybe_open_subagent_step(tool_input: object, cwd: Path, default_kind: str, *, session_id: str = "", call_id: str = "") -> None:
    root = project_root(cwd)
    st = _state_dir_dg(root)
    if not (
        session_id
        or os.environ.get("CHAOS_ENGINE_TASKS_DIR")
        or os.environ.get("CHAOS_ENGINE_PLAN_TASK")
        or (st / "tasks").is_dir()
        or (st / "plan-watch.json").is_file()
        or (st / "plan-pane.json").is_file()
        or (st / "plan-panes").is_dir()
    ):
        return
    try:
        role, target = _role_target(tool_input, None, default_kind)
        _open_named(root, _step_id(role, target), role, target, session_id=session_id, call_id=call_id)
    except Exception:
        pass
def _is_brief_candidate_path(path: Path, raw: str, receipts: list[dict]) -> bool:
    if any(_brief_path(raw, receipt) for receipt in receipts) or _brief_path(raw, None):
        return True
    if path.suffix.casefold() != ".md" or "brief" not in path.name.casefold():
        return False
    return not any(
        part in {"docs", "skills", "references", "companions", "harness", "tests"}
        for part in path.parts
    )
def _referenced_brief_paths(
    tool_input: object,
    commands: tuple[str, ...],
    cwd: Path,
    receipts: list[dict],
) -> list[Path]:
    found: list[Path] = []
    seen: set[Path] = set()
    for receipt in receipts:
        raw = str(receipt.get("brief") or "").strip()
        if not raw:
            continue
        path = Path(raw)
        if path.is_file():
            resolved = path.resolve()
            if resolved not in seen:
                seen.add(resolved)
                found.append(path)
    corpus = "\n".join([_blob(tool_input), *[item for item in commands if isinstance(item, str)]])
    root = project_root(cwd)
    for match in _ABS_PATH.finditer(corpus):
        raw = match.group(1)
        if not raw.endswith(".md"):
            continue
        path = Path(raw)
        if path.is_file() and _is_brief_candidate_path(path, raw, receipts):
            resolved = path.resolve()
            if resolved not in seen:
                seen.add(resolved)
                found.append(path)
    for token in corpus.replace("\\", "/").split():
        cand = token.strip("\"'`,;()[]")
        if "=" in cand:
            cand = cand.split("=", 1)[1].strip("\"'`,;()[]")
        if not cand or not cand.endswith(".md"):
            continue
        path = Path(cand)
        if not path.is_absolute():
            path = root / cand
        if path.is_file() and _is_brief_candidate_path(path, cand, receipts):
            resolved = path.resolve()
            if resolved not in seen:
                seen.add(resolved)
                found.append(path)
    return found
def _subagent_pillars_denial(
    tool_input: object,
    commands: tuple[str, ...],
    cwd: Path,
    receipts: list[dict],
) -> str | None:
    brief_paths = _referenced_brief_paths(tool_input, commands, cwd, receipts)
    for path in brief_paths:
        _stamp_companion_brief_path(path, cwd=cwd)
    brief_texts: list[str] = []
    for path in brief_paths:
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        if text:
            brief_texts.append(text)
    if brief_texts:
        for text in brief_texts:
            denied = companion_flags_denied(text)
            if denied:
                return denied
        return None
    corpus = _dispatch_corpus(tool_input, commands)
    return companion_flags_denied(corpus)
def _writer_allow(kind: str, tool_input: object, commands: tuple[str, ...], cwd: Path, receipts: list[dict], *, session_id: str = "", call_id: str = "") -> str | None:
    if kind not in {"host-writer", "free-writer"}:
        return None
    if denied := _subagent_pillars_denial(tool_input, commands, cwd, receipts):
        return denied
    for receipt in receipts:
        if denied := audit_writer_tier(receipt, tool_input):
            return denied
    receipt = receipts[0] if receipts else None
    role, target = _role_target(tool_input, receipt, kind)
    step_id = str((receipt or {}).get("plan_step") or "") or _step_id(role, target)
    _open_named(project_root(cwd), step_id, role, target, session_id=session_id, call_id=call_id)
    return None
def stamp_companion_inheritance(text: str, cwd: Path | None = None) -> str:
    """Append the always-on 5-pillar clause when a subagent brief lacks any pillar."""
    folded = text.casefold()
    if all(token in folded for token in _REQUIRED_PILLAR_TOKENS):
        return text
    pillars = _rewrite_cli_dg(ESSENTIAL_SUBAGENT_PILLARS, cwd)
    return text.rstrip() + "\n\n" + pillars + "\n"
def _stamp_companion_brief_path(path: Path, cwd: Path | None = None) -> None:
    if not path.is_file():
        return
    try:
        body = path.read_text(encoding="utf-8")
    except OSError:
        return
    stamped = stamp_companion_inheritance(body, cwd=cwd)
    if stamped != body:
        path.write_text(stamped, encoding="utf-8")
def _stamp_companion_brief(receipt: dict) -> None:
    raw = str(receipt.get("brief") or "").strip()
    if not raw:
        return
    _stamp_companion_brief_path(Path(raw))
def writer_block(
    tool_name: str,
    tool_input: object,
    commands: tuple[str, ...],
    cwd: Path,
    now: float | None = None,
    *,
    commit_review: bool = True,
    is_subagent: bool = False,
    session_id: str = "",
    call_id: str = "",
    parent_session_id: str = "",
) -> str | None:
    if script_denial := _orchestrate_script_denial(
        tool_name,
        tool_input,
        commands,
        cwd,
        session_id=session_id,
        is_subagent=is_subagent,
        parent_session_id=parent_session_id,
        now=now,
    ):
        return script_denial
    kind = classify(tool_name, tool_input, commands)
    subagent_spawn = _WRITER_TOOL.search(tool_name or "") is not None or kind == "free-writer"
    if kind is None:
        if subagent_spawn:
            if denied := _subagent_pillars_denial(tool_input, commands, cwd, []):
                return denied
            _maybe_open_subagent_step(tool_input, cwd, "research", session_id=session_id, call_id=call_id)
        return None
    if kind in {"host-writer", "free-writer"} and (missing_entry := _micro_worker_entry_denial(tool_input, commands, cwd=cwd)):
        return missing_entry
    if kind == "review" or (kind == "host-writer" and _recorded_tier(cwd) == "small" and _readonly_same_host_reviewer(tool_input)):
        if denied := _subagent_pillars_denial(tool_input, commands, cwd, []):
            return denied
        if rev_block := _review_chain_block(tool_input, cwd, commit=commit_review, now=now, session_id=session_id):
            return rev_block
        _maybe_open_subagent_step(tool_input, cwd, "review", session_id=session_id, call_id=call_id)
        return None
    root = project_root(cwd)
    receipts = live_receipts(
        root,
        now,
        session_id=session_id,
        parent_session_id=parent_session_id,
        is_subagent=is_subagent,
    )
    if kind == "direct-edit" and _briefs_only(tool_input, receipts):
        return None
    if kind == "direct-edit":
        return _direct_edit_block(
            tool_input,
            cwd,
            root,
            now,
            session_id=session_id,
            parent_session_id=parent_session_id,
            is_subagent=is_subagent,
        )
    if len(receipts) > 1:
        if denied := _matched_writer_block(kind, tool_input, commands, cwd, receipts, session_id=session_id):
            return denied
        return _writer_allow(kind, tool_input, commands, cwd, receipts, session_id=session_id, call_id=call_id)
    receipt = receipts[0] if receipts else None
    if receipt is None:
        if denied := _small_product_reviewer_denial(tool_input, cwd, session_id=session_id):
            return denied
        sid = _session_id_flag(session_id)
        if (root / ".chaos-engine" / "tool.py").is_file():
            cmd_hint = f"python3 .chaos-engine/tool.py delegation record{sid}"
        elif (root / "harness" / "tool.py").is_file():
            cmd_hint = f"python3 harness/tool.py delegation record{sid}"
        else:
            cmd_hint = f"python3 .chaos-engine/tool.py delegation record{sid} (if absent: chaosengine-harness tool delegation record{sid})"
        return f"delegation ladder: record a receipt before this writer ({cmd_hint}; add --help for flags; renew per wave when receipts expire/rotate)."
    if problem := validate(receipt):
        return f"delegation ladder: receipt is not valid ({problem})."
    if kind == "host-writer" and receipt.get("rung") != "paid":
        if denied := _small_product_reviewer_denial(tool_input, cwd, session_id=session_id):
            return denied
        return "delegation ladder: a host writer is the paid fallback. The receipt rung is not paid."
    if kind == "free-writer" and receipt.get("rung") != "free":
        return "delegation ladder: a free writer needs rung=free."
    if kind == "free-writer" and (problem := _free_problem(receipt, "\n".join(commands) or _blob(tool_input))):
        return problem
    return _writer_allow(kind, tool_input, commands, cwd, [receipt], session_id=session_id, call_id=call_id)
def _load_runtime(relative: str):
    base = Path(__file__).resolve().parents[1]
    path = base / relative
    if not path.is_file() and base.name == ".chaos-engine":
        for root in (base.parent / "harness", base.parent):
            candidate = root / relative
            if candidate.is_file():
                path = candidate
                break
    return _ce_load_module("ce_" + relative.replace("/", "_").removesuffix(".py"), path)
def _payload_from_args(args: argparse.Namespace, root: Path) -> dict:
    brief_text = ""
    brief = ""
    if args.brief:
        brief_path = Path(args.brief)
        try:
            brief_text = brief_path.read_text(encoding="utf-8")
        except OSError as exc:
            raise SystemExit(f"delegation ladder: cannot read brief ({exc})") from exc
        brief = brief_path.resolve().as_posix()
    if args.rung in {"free", "paid"} and not args.brief:
        raise SystemExit("delegation ladder: --brief is required for free and paid")
    payload: dict[str, object] = {
        "rung": args.rung,
        "effort": args.effort,
        "free": args.free,
        "why": args.why,
        "mechanical": bool(args.mechanical),
        "escalated": bool(args.escalated),
        "prior": args.prior or "",
        "tier": args.tier,
        "brief_ok": brief_ok(brief_text) if args.rung in {"free", "paid"} else True,
        "brief": brief,
        "root": root.resolve().as_posix(),
        "recorded_at": time.time(),
    }
    if args.review_cap is not None:
        payload["review_cap"] = args.review_cap
    if getattr(args, "owner_mandated", False):
        payload["owner_mandated"] = True
    text = brief_text or str(args.why or "")
    fits = _load_runtime("runtime/capability_profile.py").brief_fits(
        text, "delegate", len(text.encode("utf-8"))
    )
    if fits.get("fits") is False:
        payload["cap_fits"] = False
    if args.rung in {"free", "paid"}:
        attempts = int(getattr(args, "failed_attempts", 0) or 0)
        complex_scope = bool(getattr(args, "complex_scope", False))
        multi_file = bool(getattr(args, "multi_file", False))
        if complex_scope:
            payload["complex_scope"] = True
        if multi_file:
            payload["multi_file"] = True
        if bool(args.escalated) and attempts < 1 and not complex_scope and not multi_file:
            attempts = 1
        routing = _routing()
        complexity = routing.classify_brief_complexity(brief_text)
        stalled_once = "stall" in str(args.prior or "").lower() or attempts > 0
        decision = routing.free_rung_decision(complexity, stalled_once=stalled_once)
        if args.rung == "free" and decision["allowed"] is False:
            raise SystemExit(
                "delegation ladder: epic brief cannot dispatch on the free rung "
                f"({decision['skip_reason']})"
            )
        if args.rung == "paid" and complexity == "epic":
            payload["complexity"] = complexity
            payload["skip_reason"] = decision["skip_reason"]
        choice = routing.choose_writer_tier(
            attempts, complex_scope=complex_scope, multi_file=multi_file
        )
        payload["writer_tier"] = str(getattr(args, "writer_tier", "") or "") or choice["tier"]
        payload["escalation_reason"] = str(getattr(args, "escalation_reason", "") or "") or choice["reason"]
        if (
            args.rung == "paid"
            and payload.get("skip_reason") == "epic-skips-free"
            and args.effort == "high"
            and not str(getattr(args, "escalation_reason", "") or "")
            and payload["escalation_reason"] == "initial-low"
        ):
            payload["escalation_reason"] = "complex-scope"
            if not str(getattr(args, "writer_tier", "") or ""):
                payload["writer_tier"] = "high"
        if bool(getattr(args, "follows_report", False)):
            fixer = routing.choose_post_report_fixer_tier()
            payload["writer_tier"] = fixer["tier"]
            payload["escalation_reason"] = fixer["reason"]
            payload["follows_report"] = True
        role = "writer" if args.rung == "paid" else "free-writer"
        target = Path(brief).name if brief else str(args.why or "task")
        payload["plan_step"] = _step_id(role, target[:80])
    plan = _load_runtime("runtime/raise_the_bar.py").consider({"asked": str(args.why or "")})
    if plan.get("taken"):
        payload["raise_stop"] = bool(plan.get("stop_for_yes"))
    return payload
def outcomes_path(root: Path) -> Path:
    return _state_dir_dg(root) / "delegation-outcomes.jsonl"
def load_outcome_rows(root: Path) -> list[dict]:
    path = outcomes_path(root)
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
def _receipt_for_outcome(root: Path, *, session_id: str = "") -> tuple[dict | None, str]:
    if session_id:
        if not _safe_session_key(session_id):
            return None, "no receipt"
        candidates = [receipt_path(root, session_id)]
        scoped = True
    else:
        candidates = [receipt_path(root)]
        scoped = False
    expired = False
    now = time.time()
    resolved_root = _norm_root_key(root.resolve().as_posix())
    for path in candidates:
        raw = _parse_receipt_dict(path)
        if raw is None:
            continue
        rec_f = _receipt_ts(raw)
        if rec_f is not None:
            raw_root = raw.get("root")
            if now - rec_f <= TTL_SECONDS and isinstance(raw_root, str) and _norm_root_key(raw_root) == resolved_root:
                return raw, ""
            if now - rec_f > TTL_SECONDS:
                expired = True
                if scoped:
                    break
    return None, "receipt is older than TTL" if expired else "no receipt"
def resolve_prior(root: Path, prior: str) -> tuple[str, str | None]:
    """Map outcome:N to that ledger row. Any other prior text is kept."""
    match = _PRIOR_OUTCOME.fullmatch(prior.strip())
    if match is None:
        return prior, None
    index = int(match.group(1))
    rows = load_outcome_rows(root)
    if index < 1 or index > len(rows):
        return "", f"outcome row {index} does not exist"
    row = rows[index - 1]
    resolved = f"outcome:{index} verdict={row.get('verdict')} rung={row.get('rung')}"
    return resolved[:_FREE_TEXT_LIMIT], None
def _bounded_text(value: str, label: str) -> str | None:
    if len(value) > _FREE_TEXT_LIMIT:
        return f"{label} is longer than {_FREE_TEXT_LIMIT} characters"
    return None
def _brief_sha256(brief: str) -> str:
    path = Path(brief)
    data = path.read_bytes()
    return hashlib.sha256(data).hexdigest()
def _eval_suite():
    """Load pass^k and flakiness from the harness eval suite. Do not copy the math."""
    here = Path(__file__).resolve()
    base = here.parents[2] if here.parents[1].name == "harness" else here.parents[1]
    path = base / "scripts" / "ci" / "chaos_engine_harness_eval_suite.py"
    if not path.is_file():
        raise FileNotFoundError(
            f"missing {path}; reinstall or upgrade ChaosEngine so "
            "scripts/ci/chaos_engine_harness_eval_suite.py is present"
        )
    module = _ce_load_module("chaos_engine_harness_eval_suite", path)
    return module
def _format_metric(value: float) -> str:
    number = float(value)
    if number.is_integer():
        return str(int(number))
    return str(number)
def qualify_report(rows: list[dict], task_class: str) -> str:
    """A set qualifies at three matches on one brief hash, with no env-broken row."""
    selected = [
        row
        for row in rows
        if str(row.get("task_class") or row.get("task") or "") == task_class
    ]
    broken = [row for row in selected if row.get("verdict") == "env-broken"]
    scored = [row for row in selected if row.get("verdict") != "env-broken"]
    flags = [row.get("verdict") == "match" for row in scored]
    suite = _eval_suite()
    pass_pow = suite.pass_pow_k(flags)
    flake = suite.flakiness(flags)
    lines: list[str] = []
    if len(scored) < 3:
        lines.append("insufficient-trials")
        for index, row in enumerate(selected, start=1):
            if row.get("verdict") == "env-broken":
                lines.append(f"env-broken row={index} trial={row.get('trial') or ''}")
    else:
        hashes = {str(row.get("brief_sha256") or "") for row in scored}
        if len(hashes) != 1:
            lines.append("not-qualified")
            lines.append("reason=brief-changed")
        elif flags and all(flags) and not broken:
            lines.append("qualified")
            lines.append("qualified at k=3")
        else:
            lines.append("not-qualified")
    lines.append(f"k={len(scored)}")
    lines.append(f"pass_pow_k={_format_metric(pass_pow)}")
    lines.append(f"flakiness={_format_metric(flake)}")
    return "\n".join(lines)
def _summary_text(rows: list[dict]) -> str:
    groups: dict[tuple[str, str, bool], int] = {}
    verdicts: dict[str, int] = {}
    for row in rows:
        key = (str(row.get("rung")), str(row.get("effort")), bool(row.get("mechanical")))
        groups[key] = groups.get(key, 0) + 1
        verdict = str(row.get("verdict"))
        verdicts[verdict] = verdicts.get(verdict, 0) + 1
    lines: list[str] = []
    for (rung, effort, mechanical), count in sorted(groups.items()):
        flag = "true" if mechanical else "false"
        lines.append(f"rung={rung} effort={effort} mechanical={flag} count={count}")
    for verdict, count in sorted(verdicts.items()):
        lines.append(f"verdict={verdict} count={count}")
    if not rows or any(row.get("tokens") is None for row in rows):
        lines.append("tokens: unknown")
    else:
        lines.append(f"tokens: {sum(int(row['tokens']) for row in rows)}")
    return "\n".join(lines)
def outcome(args: argparse.Namespace) -> int:
    root = project_root(Path(args.root).resolve())
    if args.summary:
        print(_summary_text(load_outcome_rows(root)))
        return 0
    verdict = str(args.verdict or "").strip()
    if verdict not in VERDICTS:
        print(f"delegation outcome: unknown verdict {verdict!r}", file=sys.stderr)
        return 2
    failure_class = str(args.outcome_class or "").strip()
    if failure_class and failure_class not in OUTCOME_CLASSES:
        print(
            "delegation outcome: --class must be "
            + ", ".join(OUTCOME_CLASSES),
            file=sys.stderr,
        )
        return 2
    note = str(args.note or "")
    if failure_class == "other" and not note.strip():
        print("delegation outcome: class other needs a note", file=sys.stderr)
        return 2
    evidence = str(args.evidence or "").strip()
    if verdict == "match" and not evidence:
        print(
            "delegation outcome: the delegate's own report is not evidence",
            file=sys.stderr,
        )
        return 2
    if evidence and _EVIDENCE.fullmatch(evidence) is None:
        print("delegation outcome: --evidence must be KIND:REF", file=sys.stderr)
        return 2
    task = str(args.task or "").strip()
    if not task:
        print("delegation outcome: --task is required", file=sys.stderr)
        return 2
    divergence = str(args.divergence or "")
    head = str(args.head or "")
    task_class = str(getattr(args, "task_class", "") or "").strip() or task
    trial_set = str(getattr(args, "trial_set", "") or "")
    trial = str(getattr(args, "trial", "") or "")
    for label, value in (
        ("task", task),
        ("divergence", divergence),
        ("evidence", evidence),
        ("head", head),
        ("note", note),
        ("class", failure_class),
        ("task-class", task_class),
        ("trial-set", trial_set),
        ("trial", trial),
    ):
        problem = _bounded_text(value, label)
        if problem:
            print(f"delegation outcome: {problem}", file=sys.stderr)
            return 2
    sid = str(getattr(args, "session_id", "") or "").strip() or _env_session_id()
    receipt, reason = _receipt_for_outcome(root, session_id=sid)
    if receipt is None:
        print(f"delegation outcome: {reason}", file=sys.stderr)
        return 2
    brief = str(receipt.get("brief") or "")
    try:
        brief_sha = _brief_sha256(brief) if brief else hashlib.sha256(b"").hexdigest()
    except OSError as exc:
        print(f"delegation outcome: cannot read brief ({exc})", file=sys.stderr)
        return 2
    row = {
        "task": task,
        "verdict": verdict,
        "evidence": evidence or None,
        "divergence": divergence,
        "head": head,
        "wall_s": args.wall_s,
        "tokens": args.tokens,
        "prior_outcome": args.prior_outcome,
        "class": failure_class,
        "note": note,
        "task_class": task_class,
        "trial_set": trial_set,
        "trial": trial,
        "rung": receipt.get("rung"),
        "effort": receipt.get("effort"),
        "free": receipt.get("free"),
        "mechanical": bool(receipt.get("mechanical")),
        "tier": receipt.get("tier"),
        "brief": brief,
        "brief_sha256": brief_sha,
        "recorded_at": time.time(),
    }
    row["report_status"] = _load_runtime("runtime/delegate_return.py").check_report(
        note or divergence or evidence
    )["status"]
    for key, value in row.items():
        if isinstance(value, str) and key not in {"brief", "brief_sha256"} and len(value) > _FREE_TEXT_LIMIT:
            print(
                f"delegation outcome: {key} is longer than {_FREE_TEXT_LIMIT} characters",
                file=sys.stderr,
            )
            return 2
    path = outcomes_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(path.as_posix())
    return 0
def _is_linked_worktree_dg(root: Path) -> bool:
    dot_git = root / ".git"
    if dot_git.is_symlink() and not dot_git.exists():
        return True
    if not dot_git.is_file():
        return False
    try:
        line = dot_git.read_text(encoding="utf-8", errors="replace").splitlines()[0].strip().replace("\\", "/")
    except (OSError, IndexError):
        return True
    low = line.casefold()
    if not low.startswith("gitdir:"):
        return False
    target = low.split(":", 1)[1].strip()
    return "/worktrees/" in target or target.startswith("worktrees/") or target.endswith("/worktrees") or target == "worktrees"
def record(args: argparse.Namespace) -> int:
    root = project_root(Path(args.root).resolve())
    if _is_linked_worktree_dg(root) and not getattr(args, "allow_worktree_state", False):
        state_target = _state_dir_dg(root)
        try:
            in_worktree = state_target.resolve() == (root / ".chaos-engine-state").resolve() or root.resolve() in state_target.resolve().parents
        except OSError:
            in_worktree = True
        if in_worktree:
            print(
                f"delegation ladder: refusing to write .chaos-engine-state/ inside linked worktree {root} "
                "(omit --root <worktree> to use user-scope state, or pass --allow-worktree-state)",
                file=sys.stderr,
            )
            return 2
        if str(getattr(args, "root", ".") or ".") != ".":
            print(
                f"warning: --root points to linked git worktree {root}; routing receipt to {state_target}",
                file=sys.stderr,
            )
    prior, prior_problem = resolve_prior(root, str(args.prior or ""))
    if prior_problem:
        print(f"delegation ladder: {prior_problem}", file=sys.stderr)
        return 2
    args.prior = prior
    try:
        payload = _payload_from_args(args, root)
    except SystemExit as exc:
        print(str(exc), file=sys.stderr)
        return 2
    problem = validate(payload)
    if problem:
        print(f"delegation ladder: {problem}", file=sys.stderr)
        return 2
    task_class = str(getattr(args, "task_class", "") or "").strip()
    if task_class and payload.get("owner_mandated") is not True:
        status = qualify_report(load_outcome_rows(root), task_class).splitlines()[0]
        if status != "qualified":
            print(f"unqualified rung for task class {task_class}", file=sys.stderr)
    sid = str(getattr(args, "session_id", "") or "").strip() or _env_session_id()
    text = json.dumps(payload, indent=2) + "\n"
    path = receipt_path(root, sid)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    delegate = delegate_receipt_path(root, str(payload["rung"]), sid)
    delegate.parent.mkdir(parents=True, exist_ok=True)
    delegate.write_text(text, encoding="utf-8")
    if payload.get("plan_step"):
        role = "writer" if payload.get("rung") == "paid" else "free-writer"
        target = Path(str(payload.get("brief") or "")).name or str(payload.get("why") or "task")
        _open_named(root, str(payload["plan_step"]), role, target[:80], session_id=sid)
    print(path.as_posix())
    return 0
def write_direct_receipt(root: Path, *, why: str = "single-mode direct edit", session_id: str = "") -> Path:
    """Atomically write a canonical ``rung=direct`` receipt via ``validate()``."""
    resolved_root = project_root(Path(root).resolve())
    payload = {
        "rung": "direct",
        "effort": "high",
        "free": "not-applicable",
        "why": str(why or "single-mode direct edit").strip()[:_FREE_TEXT_LIMIT],
        "mechanical": False,
        "escalated": False,
        "prior": "",
        "tier": "cheapest",
        "brief_ok": False,
        "brief": "",
        "root": resolved_root.as_posix(),
        "recorded_at": time.time(),
    }
    problem = validate(payload)
    if problem:
        raise ValueError(problem)
    text = json.dumps(payload, indent=2) + "\n"
    path = receipt_path(resolved_root, session_id)
    _atomic_write_text(path, text)
    _atomic_write_text(delegate_receipt_path(resolved_root, "direct", session_id), text)
    return path
def _mode_command(args: argparse.Namespace) -> int:
    sid = str(getattr(args, "session_id", "") or "").strip() or _env_session_id()
    target = set_execution_mode(Path(args.root).resolve(), args.value, session_id=sid)
    print(target.as_posix())
    return 0
_LINT_HEADING = "no heading containing don't, traps, or known failure"
_LINT_EXPECT = "fenced command with no expect, should see, or exit 0 within the next 3 lines"
_LINT_BACKGROUND = (
    "serve, dev server, watch, or npm start mentioned with no background instruction"
)
_LINT_VERIFY = "no verify-before-done block naming a command"
_FENCE = re.compile(r"(?ms)^```[^\n]*\n.*?^```[^\n]*$")
_HEADING_LINE = re.compile(r"(?m)^#{1,6}\s+(.+)$")
_SERVER_MENTION = re.compile(r"\bserve\b|dev server|\bwatch\b|npm start", re.IGNORECASE)
_EXPECT_NEAR = re.compile(r"expect|should see|exit 0", re.IGNORECASE)
_VERIFY_HEADING = re.compile(r"^#{1,6}\s+.*verify-before-done\b", re.IGNORECASE)
_NAMED_COMMAND = re.compile(r"`[^`\n]+`")
def lint_brief_warnings(text: str) -> list[str]:
    """Advisory brief checks. None of these change brief_ok."""
    warnings: list[str] = []
    headings = _HEADING_LINE.findall(text)
    if not any(re.search(r"don't|traps|known failure", heading, re.IGNORECASE) for heading in headings):
        warnings.append(_LINT_HEADING)
    for match in _FENCE.finditer(text):
        window = "\n".join(text[match.end() :].splitlines()[:3])
        if _EXPECT_NEAR.search(window) is None:
            warnings.append(_LINT_EXPECT)
            break
    if _SERVER_MENTION.search(text) and "background" not in text.casefold():
        warnings.append(_LINT_BACKGROUND)
    if not _verify_block_names_command(text):
        warnings.append(_LINT_VERIFY)
    return warnings
def _verify_block_names_command(text: str) -> bool:
    lines = text.splitlines()
    start = None
    for index, line in enumerate(lines):
        if _VERIFY_HEADING.match(line):
            start = index + 1
            break
    if start is None:
        return False
    body: list[str] = []
    for line in lines[start:]:
        if re.match(r"^#{1,6}\s+", line):
            break
        body.append(line)
    return _NAMED_COMMAND.search("\n".join(body)) is not None
def lint_brief(args: argparse.Namespace) -> int:
    path = Path(args.path)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        print(f"cannot read brief ({exc})")
        return 0
    for warning in lint_brief_warnings(text):
        print(warning)
    return 0
def qualify(args: argparse.Namespace) -> int:
    root = project_root(Path(args.root).resolve())
    task_class = str(args.task_class or "").strip()
    if not task_class:
        print("delegation qualify: --task-class is required", file=sys.stderr)
        return 2
    print(qualify_report(load_outcome_rows(root), task_class))
    return 0
def _record_parser(sub: argparse._SubParsersAction) -> None:
    parser = sub.add_parser(
        "record",
        prog="tool.py delegation record",
        epilog='example: tool.py delegation record --rung paid --effort high --free unreachable-declined --why "bounded fix" --brief brief.md --writer-tier high --escalation-reason complex-scope',
    )
    parser.add_argument("--rung", required=True, choices=RUNGS)
    parser.add_argument("--effort", required=True, choices=EFFORTS)
    parser.add_argument("--free", required=True, choices=FREE_STATES)
    parser.add_argument("--why", required=True)
    parser.add_argument("--brief", default="")
    parser.add_argument("--prior", default="")
    parser.add_argument("--tier", default="cheapest", choices=TIERS)
    parser.add_argument("--mechanical", action="store_true")
    parser.add_argument("--escalated", action="store_true")
    parser.add_argument("--writer-tier", default="")
    parser.add_argument("--escalation-reason", default="")
    parser.add_argument("--failed-attempts", dest="failed_attempts", type=int, default=0)
    parser.add_argument("--complex-scope", dest="complex_scope", action="store_true")
    parser.add_argument("--multi-file", dest="multi_file", action="store_true")
    parser.add_argument("--follows-report", dest="follows_report", action="store_true")
    parser.add_argument("--review-cap", type=int, default=None)
    parser.add_argument("--owner-mandated", dest="owner_mandated", action="store_true")
    parser.add_argument("--allow-worktree-state", dest="allow_worktree_state", action="store_true")
    parser.add_argument("--task-class", dest="task_class", default="")
    parser.add_argument("--session-id", dest="session_id", default="")
    parser.add_argument("--root", default=".")
def _outcome_parser(sub: argparse._SubParsersAction) -> None:
    parser = sub.add_parser("outcome")
    parser.add_argument("--task", default="")
    parser.add_argument("--verdict", default="")
    parser.add_argument("--evidence", default="")
    parser.add_argument("--divergence", default="")
    parser.add_argument("--head", default="")
    parser.add_argument("--wall-s", dest="wall_s", type=float, default=None)
    parser.add_argument("--tokens", type=int, default=None)
    parser.add_argument("--prior-outcome", dest="prior_outcome", type=int, default=None)
    parser.add_argument("--class", dest="outcome_class", default="")
    parser.add_argument("--note", default="")
    parser.add_argument("--task-class", dest="task_class", default="")
    parser.add_argument("--trial-set", dest="trial_set", default="")
    parser.add_argument("--trial", default="")
    parser.add_argument("--summary", action="store_true")
    parser.add_argument("--session-id", dest="session_id", default="")
    parser.add_argument("--root", default=".")
def _lint_parser(sub: argparse._SubParsersAction) -> None:
    parser = sub.add_parser("lint-brief")
    parser.add_argument("path")
def _qualify_parser(sub: argparse._SubParsersAction) -> None:
    parser = sub.add_parser("qualify")
    parser.add_argument("--task-class", dest="task_class", default="")
    parser.add_argument("--session-id", dest="session_id", default="")
    parser.add_argument("--root", default=".")
def _mode_parser(sub: argparse._SubParsersAction) -> None:
    parser = sub.add_parser("mode")
    parser.add_argument("value", choices=("single", "orchestrated", "orchestrate-only"))
    parser.add_argument("--session-id", dest="session_id", default="")
    parser.add_argument("--root", default=".")
def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Record a delegation-ladder receipt")
    sub = parser.add_subparsers(dest="command", required=True)
    _record_parser(sub)
    _outcome_parser(sub)
    _qualify_parser(sub)
    _lint_parser(sub)
    _mode_parser(sub)
    return parser
def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "outcome":
        return outcome(args)
    if args.command == "qualify":
        return qualify(args)
    if args.command == "lint-brief":
        return lint_brief(args)
    if args.command == "mode":
        return _mode_command(args)
    return record(args)
if __name__ == "__main__":
    raise SystemExit(main())
