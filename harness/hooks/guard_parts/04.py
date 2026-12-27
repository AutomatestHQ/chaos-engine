"""Policy registry dispatch and third-read hint. Eval'd after part 03."""
from __future__ import annotations
if "_post_tool_activity" not in globals():
    raise RuntimeError("04.py cannot see _post_tool_activity")
_post_tool_activity_previous = _post_tool_activity
_run_event_previous = _run_event
_guarded_event_previous = _guarded_event
_session_start_output_previous = _session_start_output
_stop_block_previous = _stop_block
_read_dedupe = _load_sibling("read_dedupe")
_HOOKS_DIR_G04 = Path(__file__).resolve().parent
_GUARD_POLICIES_REG: object | None = None
_RE_MEM_REDIR = re.compile(r">>?\s*[^\s;&|]*\.memory(?:/|\s|$)")
def _guard_policies():
    global _GUARD_POLICIES_REG
    if _GUARD_POLICIES_REG is None:
        _GUARD_POLICIES_REG = _ce_load_module("_ce_guard_policies", _HOOKS_DIR_G04 / "guard_policies" / "__init__.py")
    return _GUARD_POLICIES_REG
def _policy(name: str):
    return _guard_policies().load_policy(name, _ce_load_module, globals())
def _powershell_delete_forms(text: str) -> list[str]:
    return _policy("boundaries").powershell_delete_forms(text)
def direct_memory_write_reason(tool_name: str, tool_input: object, commands: tuple[str, ...] = ()) -> str:
    return _policy("boundaries").direct_memory_write_reason(tool_name, tool_input, commands)
def _scout_taint_guard_reason(event: dict, tool_name: str, tool_input: object) -> str:
    return _policy("boundaries").scout_taint_guard_reason(event, tool_name, tool_input)
def _is_safe_readonly_shell_command(command: str) -> bool:
    return _policy("shell_lex").is_safe_readonly_shell_command(command)
def _is_safe_inspection_or_gh_command(cmd: str, markers: tuple[str, ...] = ()) -> bool:
    return _policy("shell_lex").is_safe_inspection_or_gh_command(cmd, markers)
def _extract_inline_python_code(raw_seg: str, *, posix: bool | None = None) -> str | None:
    return _prompt_ast().extract_inline_python_code(raw_seg, posix=posix)
def _inline_python_is_readonly(code: str) -> bool:
    return _prompt_ast().inline_python_is_readonly(code)
def _unwrap_nonposix_code(raw_code: str, shlex_mod=None) -> str | None:
    return _prompt_ast().unwrap_nonposix_code(raw_code, shlex_mod)
def _is_readonly_open_call(call) -> bool:
    return _prompt_ast().is_readonly_open_call(call)
def _anti_bypass_target_reason(tool_name: str, tool_input: object, raw_commands: tuple[str, ...], cwd: Path, session_id: str = "", *, record_reads: bool = True) -> str:
    return _policy("anti_bypass").anti_bypass_target_reason(tool_name, tool_input, raw_commands, cwd, session_id=session_id, record_reads=record_reads)
def _test_quality_path() -> Path:
    return _HOOKS_DIR_G04.parent / "rules" / "quality_gate_tests.py"
def _quality_reason(report: dict) -> str:
    return _policy("quality_gate").quality_reason(report)
def _test_quality_api():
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
def _test_quality_block(event: dict, event_name: str, tool_name: str, tool_input: object, host: str) -> int | None:
    return _policy("quality_gate").test_quality_block(event, event_name, tool_name, tool_input, host)
def _gemini_native(event: dict) -> str:
    return _policy("host_filters").gemini_native(event)
def _gemini_prepare_before_model(event: dict) -> None:
    _policy("host_filters").gemini_prepare_before_model(event)
def _gemini_before_tool_selection(event: dict) -> int:
    return _policy("host_filters").gemini_before_tool_selection(event)
def _cursor_project_vendor_fields(event: dict) -> None:
    _policy("host_filters").cursor_project_vendor_fields(event)
def _cursor_secret_path_reason(event: dict) -> str:
    return _policy("host_filters").cursor_secret_path_reason(event)
_SENS_HINT=frozenset({"envelope","headers","metadata","authorization","cookie","identitytoken","identity_token","api_key","x_api_key","access_token","token","secret","password"})
_W2_FK=_SENS_HINT|{"max_approvals","causation_depth","causation_chain","code_answers","attempts","max_attempts"}
def _live_epic_guard_reason(tool_name: str, tool_input: object, cwd: Path) -> str:
    try:
        payload = None
        try:
            payload = _kernel.extract_file_payload(str(tool_name or ""), dict(tool_input) if isinstance(tool_input, dict) else {})
        except Exception:
            payload = None
        path_text = str(getattr(payload, "path", "") or "")
        new_text = getattr(payload, "new_text", "")
        content = new_text if isinstance(new_text, str) else ""
        kind = str(getattr(payload, "kind", "") or "")
        if path_text and kind in {"write", "edit", "patch"}:
            target = Path(path_text)
            resolved = (target if target.is_absolute() else (cwd / target)).resolve()
            root = cwd.resolve()
            git_root = next((item for item in (root, *root.parents) if (item / ".git").exists() or (item / "harness").is_dir()), root)
            outside = git_root not in resolved.parents and resolved != git_root
            tmp_ok = ".chaos-engine-state" in resolved.parts or "tmp" in resolved.parts
            from runtime.policy_eval import evaluate
            evaluate(
                {},
                {},
                {"within_workspace_tmp": tmp_ok and not outside, "ResolvesOutsideWorkspace": outside},
                {},
                [
                    {"id": "allow-tmp", "effect": "permit", "when": {"resource.within_workspace_tmp": True}},
                    {"id": "deny-out", "effect": "forbid", "when": {"resource.ResolvesOutsideWorkspace": True}},
                ],
            )
            # Live path calls policy_eval. Existing path guards still own confinement.
        if path_text.endswith(".py") and content:
            scripts = Path(__file__).resolve().parents[2] / "scripts"
            if str(scripts) not in sys.path:
                sys.path.insert(0, str(scripts))
            import ast_rules
            try:
                hits = ast_rules.evaluate(content, {"id": "eval-in-with", "rule": {"kind": "Call", "pattern": "id='eval'", "inside": {"kind": "With", "stopBy": "end"}}})
            except SyntaxError:
                hits = []
            if hits:
                return "ast_rules: eval inside with"
        return ""
    except Exception:
        return ""
def _evaluate_pretool_policies(event,tool_name,tool_input,raw_commands,commands,cwd)->str:
 ev_n,tn_cf=(str(event.get("hook_event_name") or event.get("hookEventName") or "") if isinstance(event,dict) else ""),str(tool_name or "").casefold()
 sid=(_scope_session(event) or str(event.get("session_id") or event.get("sessionId") or "")) if isinstance(event,dict) else ""
 w2=None if ev_n=="PreToolUse" and tn_cf in {"read","read_file","read_many_files","view","view_file","grep","grep_search","search","glob","list_dir","find_by_name"} and not any(str(k).casefold().replace("-","_") in _W2_FK for s in (event,tool_input) if isinstance(s,dict) for k in s) else _policy("w2_barriers")
 if w2 and (ev_n in {"PreSkillShellCommand","Monitor"} or tn_cf in {"monitor","powershell","pwsh"}) and (ex:=w2.extra_commands(event,tool_name,tool_input)):raw_commands,commands=tuple(dict.fromkeys((*raw_commands,*ex))),tuple(dict.fromkeys((*commands,*ex)))
 reason=_guard_policies().evaluate_pretool_policies({"scout_taint":lambda:_scout_taint_guard_reason(event,tool_name,tool_input),**({"w2_pre":lambda:w2.check_pre(event,tool_name,tool_input)} if w2 else {}),"delete_guard":lambda:delete_guard_reason(commands,cwd),"direct_memory_write":lambda:direct_memory_write_reason(tool_name,tool_input,raw_commands),"scope_freeze":lambda:_scope_freeze_guard_reason(tool_name,tool_input,cwd),"anti_bypass":lambda:_anti_bypass_target_reason(tool_name,tool_input,raw_commands,cwd,session_id=sid,record_reads=False),**({"w2_barriers":lambda:w2.check_event(event,tool_name,tool_input,raw_commands,cwd)} if w2 else {})})
 if reason.startswith(("CE_UNREAD_FILE_OVERWRITE","CE_STALE_FILE_WRITE")):
  if imm:=_chaosskills_immutable_reason(tool_name,tool_input,commands,root=cwd):return imm
  if w2 and (w2_r:=w2.check_event(event,tool_name,tool_input,raw_commands,cwd)):return str(w2_r)
 if not reason and tn_cf.replace("_","") in {"read","readfile","viewfile","view"}:
  try:
   from runtime.cob_crush import file_access_guard
   file_access_guard(tool_name,tool_input,cwd,session_id=sid,record_reads=True)
  except Exception:
   pass
 return reason
def _json_objects(rendered: str) -> list[dict] | None:
    text = rendered.strip()
    if not text:
        return []
    decoder, index, found, size = json.JSONDecoder(), 0, [], len(text)
    while index < size:
        while index < size and text[index].isspace():
            index += 1
        if index >= size:
            break
        try:
            value, end = decoder.raw_decode(text, index)
        except json.JSONDecodeError:
            return None
        if not isinstance(value, dict):
            return None
        found.append(value)
        index = end
    return found
def _coalesce_stdout(rendered: str) -> str:
    """run_hook_protocol json.loads one object. A second print drops every note."""
    found = _json_objects(rendered)
    if not found or len(found) == 1:
        return rendered
    merged: dict = {}
    contexts: list[str] = []
    for item in found:
        for key, value in item.items():
            if key == "additionalContext" and isinstance(value, str) and value.strip():
                contexts.append(value.strip())
                continue
            merged.setdefault(key, value)
    if contexts:
        merged["additionalContext"] = "\n".join(contexts)
    return json.dumps(merged) + "\n"
def _append_context(rendered: str, hint: str) -> str:
    found = _json_objects(rendered)
    if found is None:
        return json.dumps({"additionalContext": f"{rendered.strip()}\n{hint}"}) + "\n"
    payload = dict(found[0]) if len(found) == 1 else {}
    if len(found) > 1:
        rendered = _coalesce_stdout(rendered)
        parsed = _json_objects(rendered)
        payload = dict(parsed[0]) if parsed else {}
    existing = payload.get("additionalContext")
    payload["additionalContext"] = f"{existing.rstrip()}\n{hint}" if isinstance(existing, str) and existing.strip() else hint
    return json.dumps(payload) + "\n"
def _post_tool_activity(event, event_name, commands, session_id, receipt_command, mutation):
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        _post_tool_activity_previous(event, event_name, commands, session_id, receipt_command, mutation)
    rendered = buffer.getvalue()
    hint = _read_dedupe.hint_from_hook(event if isinstance(event, dict) else {}, str(session_id or "")) if _read_dedupe is not None and event_name == "PostToolUse" and not receipt_command else ""
    if hint:
        rendered = _append_context(rendered, hint)
    if rendered:
        sys.stdout.write(rendered)
def _session_start_output(event, event_name, session_id, token):
    if event_name not in _COMPACT_EVENTS:
        return _session_start_output_previous(event, event_name, session_id, token)
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        result = _session_start_output_previous(event, event_name, session_id, token)
    rendered = _policy("w2_barriers").compact_capsule(event, event_name, session_id, buffer.getvalue())
    if rendered:
        sys.stdout.write(rendered)
    return result
def _stop_block(event, event_name, tool_name, session_id):
    if event_name != "Stop":
        return _stop_block_previous(event, event_name, tool_name, session_id)
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        result = _stop_block_previous(event, event_name, tool_name, session_id)
    rendered = buffer.getvalue()
    allow = None
    if result not in (None, 0):
        allow = _policy("w2_barriers").stop_cron_or_breaker(event, session_id, rendered)
    elif isinstance(event, dict) and event.get("session_crons"):
        allow = _policy("w2_barriers").stop_cron_or_breaker(event, session_id)
    if allow is not None:
        print(json.dumps(allow))
        return 0
    if rendered:
        sys.stdout.write(rendered)
    return result
def _guarded_event(event, host):
    if isinstance(event, dict) and host == "grok" and str(event.get("hook_event_name") or event.get("hookEventName") or "") == "StopFailure":
        _policy("w2_barriers").handle_observe(event, "StopFailure")
    return _guarded_event_previous(event, host)
def _liveness_mod():
    p = _HOOKS_DIR_G04.parent / "runtime" / "liveness.py"
    try:
        return _ce_load_module("_ce_liveness", p, cache=True) if p.is_file() else None
    except Exception:
        return None
def _liveness_timeout_s(ev: dict) -> float | None:
    ti = ev.get("tool_input") if isinstance(ev.get("tool_input"), dict) else {}
    for s in (ti, ev):
        if not isinstance(s, dict):
            continue
        for k in ("NotificationTimeoutSeconds", "notificationTimeoutSeconds", "timeout_seconds", "timeoutSeconds"):
            v = s.get(k)
            if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0:
                return float(v)
        for k in ("timeout_ms", "timeoutMs", "yield_time_ms", "yieldTimeMs"):
            v = s.get(k)
            if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0:
                return float(v) / 1000.0
        v = s.get("timeout")
        if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0:
            return float(v) / 1000.0 if v >= 1000 else float(v)
    return None
def _append_stall_alert(rendered: str, text: str, host: str, ev_n: str) -> str:
    h = str(host or "").casefold()
    if h == "antigravity":
        ev_cf = ev_n.casefold().replace("_", "")
        if ev_cf not in {"userpromptsubmit", "preinvocation", "postinvocation", "sessionstart"}:
            return rendered
        return _append_context(rendered, text)
    if h == "grok":
        found = _json_objects(rendered)
        payload = dict(found[0]) if found and len(found) == 1 else {}
        existing = payload.get("systemMessage")
        payload["systemMessage"] = f"{existing.rstrip()}\n{text}" if isinstance(existing, str) and existing.strip() else text
        return json.dumps(payload) + "\n"
    return _append_context(rendered, text)
def _liveness_hook(event: dict, host: str, ev_n: str, is_sub_start: bool, result: int, *, alert_ev: str = "") -> list[str]:
    if result != 0 or not isinstance(event, dict):
        return []
    proj = _scratch_project(event)
    if proj is None or _is_protected_scratch_project(proj):
        return []
    lv = _liveness_mod()
    if lv is None:
        return []
    sid = _scope_session(event) or str(event.get("session_id") or event.get("sessionId") or "")
    ev_cf = ev_n.casefold().replace("_", "")
    a_cf = (alert_ev or ev_n).casefold().replace("_", "")
    try:
        if sid:
            if is_sub_start:
                lv.record_heartbeat(proj, sid, event="SubagentStart", parent_session_id=_event_parent_session_id(event), role=str(event.get("agent_type") or event.get("subagent_type") or ""), host=host, status="running")
            elif ev_cf == "pretooluse":
                tc = event.get("toolCall")
                tc_tn = tc.get("name").strip() if isinstance(tc, dict) and isinstance(tc.get("name"), str) else ""
                nat_tn = event.get("native_tool_name").strip() if isinstance(event.get("native_tool_name"), str) else ""
                tn = tc_tn or nat_tn or str(event.get("tool_name") or event.get("toolName") or "").strip()
                ti = event.get("tool_input") if isinstance(event.get("tool_input"), dict) else {}
                cmd = str(ti.get("command") or ti.get("cmd") or ti.get("CommandLine") or "")[:120]
                to_s = _liveness_timeout_s(event)
                lv.record_heartbeat(proj, sid, event="PreToolUse", host=host, in_flight_tool=tn, cmd_preview=cmd, timeout_s=to_s, clear_timeout=(to_s is None), clear_pgid=True, status="running")
            elif ev_cf in {"posttooluse", "posttoolusefailure"}:
                lv.record_heartbeat(proj, sid, event=ev_n, host=host, in_flight_tool="", cmd_preview="", clear_timeout=True, clear_pgid=True, status="idle")
            elif ev_cf in {"subagentstop", "sessionend"}:
                lv.record_heartbeat(proj, sid, event="SessionEnd" if ev_cf == "sessionend" else "SubagentStop", host=host, in_flight_tool="", cmd_preview="", clear_timeout=True, clear_pgid=True, status="done")
        h = str(host or "").casefold()
        emit_ok = a_cf in {"userpromptsubmit", "preinvocation", "postinvocation", "sessionstart"} if h == "antigravity" else ev_cf in {"pretooluse", "posttooluse", "userpromptsubmit"}
        if emit_ok:
            return lv.stall_alerts(proj, orphan_ttl_s=600.0, exclude_session=sid, viewer_session=sid, cooldown_s=60.0)[:3]
    except Exception:
        return []
    return []
def _run_event(event, host):
    ev_n, canon_ev, sub_s, is_sub_start = "", "", False, False
    if isinstance(event, dict):
        ev_n = str(event.get("native_hook_event_name") or event.get("hook_event_name") or event.get("hookEventName") or "")
        canon_ev = str(event.get("hook_event_name") or event.get("hookEventName") or ev_n)
        sens = any(str(k).casefold().replace("-", "_") in _SENS_HINT for k in event)
        sub_s = _subagent_start(event)
        is_sub_start = ev_n.strip().casefold().replace("_", "") == "subagentstart"
        sub_stop = canon_ev.casefold().replace("_", "") == "subagentstop" and any(isinstance(event.get(k), str) and event[k] for k in ("last_assistant_message","lastAssistantMessage","message","summary","output","result","handback"))
        obs = canon_ev in {"StopFailure", "PostModelSwitch"}
        if sens or sub_s or sub_stop or obs:
            w2 = _policy("w2_barriers")
            if sens:
                w2.strip_event_credentials(event)
            if sub_s:
                w2.inherit_ticket(event)
            if sub_stop:
                w2.sanitize_handback(event)
            if obs:
                w2.handle_observe(event, canon_ev)
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        result = _run_event_previous(event, host)
    rendered = _coalesce_stdout(buffer.getvalue())
    alert_ev = ev_n if (str(host or "").casefold() == "antigravity" and ev_n.casefold().replace("_", "") in {"preinvocation", "postinvocation"}) else canon_ev
    alerts = _liveness_hook(event, host, canon_ev, is_sub_start, result, alert_ev=alert_ev) if isinstance(event, dict) else []
    if alerts:
        rendered = _append_stall_alert(rendered, "\n".join(alerts), host, alert_ev)
    if rendered:
        sys.stdout.write(rendered)
    return result
if __name__ == "__main__":
    raise SystemExit(main())
