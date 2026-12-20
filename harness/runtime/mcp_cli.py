"""tool.py mcp. Stateless by default. A lease exists only for mode=stateful."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

from runtime import agui_stream, atomic_io, mcp_policy
from runtime import preset_probe
from runtime.mcp_cli_config import (
    BUILTIN_PRESETS,
    assert_tool_role_allowed,
    load_merged_servers,
    save_server_entry,
    server_entry_scope,
    validate_server_entry,
    validate_tool_selectors,
)
from runtime.mcp_cli_lease import (
    BROKER_DEFAULT_TTL,
    broker_status,
    call_via_lease,
    lease_status,
    stop_broker,
    stop_lease,
)
from runtime.mcp_cli_transport import McpHttpAuthError, discover_capabilities, open_client

MAX_DESCRIPTION_LENGTH = 200
DESCRIBE_MAX_CHARS = 50_000
INDIVIDUAL_TOOL_TOKEN_THRESHOLD = 6_000
TOTAL_TOOL_TOKEN_THRESHOLD = 10_000
FAILURE_MESSAGE_TRUNCATION_LENGTH = 500
_ANNOT_KEYS = ("readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint")
_SAFE_RE = re.compile(r"[^A-Za-z0-9._-]+")


def _project(explicit: str | None) -> Path:
    return Path(explicit).resolve() if explicit else Path.cwd().resolve()


def _entry(project: Path, name: str) -> dict:
    servers = load_merged_servers(project)
    entry = servers.get(name)
    if entry is None:
        raise ValueError(f"missing server {name}")
    errors = validate_server_entry(name, entry, scope=server_entry_scope(project, name))
    if errors:
        raise ValueError("; ".join(errors))
    return entry


def _print_result(result) -> None:
    if isinstance(result, str):
        print(result)
        return
    content = result.get("content") if isinstance(result, dict) else None
    if isinstance(content, list) and len(content) == 1 and content[0].get("type") == "text":
        print(content[0].get("text", ""))
        return
    print(json.dumps(result, sort_keys=True))


def _scratch_dir(project: Path) -> Path:
    d = project / ".chaos-engine-state" / "scratch"
    d.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        try: os.chmod(d, 0o700)
        except OSError: pass
    return d


def _write_0600_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_io.atomic_write_json(path, payload, indent=None)
    if os.name != "nt":
        try: os.chmod(path, 0o600)
        except OSError: pass


def _json_shape(obj) -> dict:
    if isinstance(obj, dict): return {"type": "object", "keys": sorted(str(k) for k in obj)[:20]}
    if isinstance(obj, list): return {"type": "array", "length": len(obj), "item_keys": sorted(str(k) for k in obj[0])[:20] if obj and isinstance(obj[0], dict) else []}
    return {"type": type(obj).__name__}


def _record_auth_blocker(project: Path, server: str, err: Exception) -> None:
    try:
        from runtime import task_ledger
        task_ledger.record_environment_blocker(project, kind="bad_credential", tool_name=f"mcp:{server}", detail=str(err)[:FAILURE_MESSAGE_TRUNCATION_LENGTH], recoverable=True)
    except Exception: pass


def _format_error(project: Path, server: str, tool: str, err: Exception, *, verbose: bool = False) -> str:
    msg = str(err)
    if len(msg) <= FAILURE_MESSAGE_TRUNCATION_LENGTH: return msg
    if verbose:
        out = _scratch_dir(project) / f"mcp-err-{_SAFE_RE.sub('_', server)}-{_SAFE_RE.sub('_', tool)}-{hashlib.sha256(msg.encode()).hexdigest()[:12]}.json"
        _write_0600_json(out, {"server": server, "tool": tool, "error": msg})
        return f"{msg[:FAILURE_MESSAGE_TRUNCATION_LENGTH]}... [full: {out}]"
    return msg[:FAILURE_MESSAGE_TRUNCATION_LENGTH] + "..."


def _maybe_spill_result(project: Path, server: str, tool: str, entry: dict, result, *, max_inline_tokens: int | None = None, turn_id: str = "") -> bool:
    single_lim = int(max_inline_tokens or entry.get("maxInlineTokens") or INDIVIDUAL_TOOL_TOKEN_THRESHOLD)
    total_lim = int(entry.get("maxTotalInlineTokens") or TOTAL_TOOL_TOKEN_THRESHOLD)
    raw = json.dumps(result, sort_keys=True, ensure_ascii=False).encode("utf-8")
    est = (len(raw) + 3) // 4
    tkey = (turn_id or os.environ.get("CHAOS_TURN_ID") or "default").strip()
    tpath = _scratch_dir(project) / ".mcp-turn-tokens.json"
    ledger = {}
    if tpath.is_file():
        try:
            loaded = json.loads(tpath.read_text(encoding="utf-8"))
            if isinstance(loaded, dict): ledger = {str(k): int(v) for k, v in loaded.items() if isinstance(v, int)}
        except (OSError, ValueError): pass
    new_total = ledger.get(tkey, 0) + est
    ledger[tkey] = new_total
    _write_0600_json(tpath, ledger)
    if est <= single_lim and new_total <= total_lim: return False
    spath = _scratch_dir(project) / f"mcp-{_SAFE_RE.sub('_', server)}-{_SAFE_RE.sub('_', tool)}-{hashlib.sha256(raw).hexdigest()[:12]}.json"
    _write_0600_json(spath, result)
    print(json.dumps({"spilled": True, "path": str(spath), "bytes": len(raw), "estimated_tokens": est, "cumulative_tokens": new_total, "preview": raw.decode("utf-8", "replace")[:100], "json_shape": _json_shape(result), "slice_hint": f"python3 -c \"import json; print(str(json.load(open({str(spath)!r})))[:400])\""}, sort_keys=True))
    return True


def _list_tools(project: Path, name: str, entry: dict) -> list[dict]:
    if entry.get("mode") == "stateful":
        raw = call_via_lease(project, name, entry, "tools/list", {})
    else:
        c = open_client(entry)
        try: raw = c.list_tools()
        finally: c.close()
    items = raw.get("tools") if isinstance(raw, dict) and isinstance(raw.get("tools"), list) else (raw if isinstance(raw, list) else [])
    return [t for t in items if isinstance(t, dict)]


def _invoke_tool(project: Path, name: str, entry: dict, tool: str, args: dict, timeout: float | None = None):
    pt = timeout if timeout is not None else entry.get("callTimeoutSec")
    if entry.get("mode") == "stateful":
        return call_via_lease(project, name, entry, "tools/call", {"name": tool, "arguments": args, "timeout": pt})
    c = open_client(entry)
    try: return c.call_tool(tool, args, float(pt or 30))
    finally: c.close()


def _tools_cmd(project: Path, name: str, *, compact: bool, as_json: bool) -> int:
    entry = _entry(project, name)
    tools = _list_tools(project, name, entry)
    validate_tool_selectors(entry, tools)
    rows = [{"name": str(t.get("name") or ""), "description": (str(t.get("description") or "")[:MAX_DESCRIPTION_LENGTH] if compact else str(t.get("description") or "")), "annotations": {k: t["annotations"][k] for k in _ANNOT_KEYS if k in (t.get("annotations") or {})} if isinstance(t.get("annotations"), dict) else {}} for t in tools]
    if as_json: print(json.dumps(rows, sort_keys=True))
    else:
        for r in rows: print(f"{r['name']}: {r['description']} {json.dumps(r['annotations'], sort_keys=True)}")
    return 0


def _describe_cmd(project: Path, name: str, tool_name: str, *, include_output: bool) -> int:
    entry = _entry(project, name)
    tools = _list_tools(project, name, entry)
    validate_tool_selectors(entry, tools)
    m = next((t for t in tools if t.get("name") == tool_name), None)
    if m is None:
        print(f"unknown tool {tool_name!r} on {name}", file=sys.stderr); return 1
    doc = {"name": tool_name, "description": str(m.get("description") or ""), "annotations": m.get("annotations") if isinstance(m.get("annotations"), dict) else {}, "inputSchema": m.get("inputSchema") or {}}
    if include_output and "outputSchema" in m: doc["outputSchema"] = m["outputSchema"]
    cap = DESCRIBE_MAX_CHARS
    rem = os.environ.get("CHAOS_CONTEXT_REMAINING_CHARS", "").strip()
    if rem.isdigit() and int(rem) > 0: cap = min(cap, max(1, int(0.8 * int(rem))))
    print(json.dumps(doc, sort_keys=True)[:cap])
    return 0


def _call(project: Path, name: str, tool: str, arguments: dict, timeout: float | None, *, max_inline_tokens: int | None = None, turn_id: str = "") -> int:
    entry = _entry(project, name)
    if any(entry.get(k) for k in ("enableTools", "disableTools", "requireApprovalForTools")):
        tools = _list_tools(project, name, entry)
        sel = validate_tool_selectors(entry, tools)
        if sel["enableTools"] and tool not in sel["enableTools"]: raise ValueError(f"tool {tool!r} not enabled")
        if tool in sel["disableTools"]: raise ValueError(f"tool {tool!r} disabled")
        if tool in sel["requireApprovalForTools"]: raise PermissionError(f"tool {tool!r} requires approval")
        assert_tool_role_allowed(entry, tool, next((t.get("annotations") for t in tools if t.get("name") == tool), None))
    else:
        assert_tool_role_allowed(entry, tool)
    res = _invoke_tool(project, name, entry, tool, arguments, timeout)
    if not _maybe_spill_result(project, name, tool, entry, res, max_inline_tokens=max_inline_tokens, turn_id=turn_id): _print_result(res)
    return 0


def _verify_cmd(project: Path, name: str, contract_path: Path, *, allow_unannotated: bool, as_agui: bool = False) -> int:
    entry = _entry(project, name)
    raw = json.loads(contract_path.read_text(encoding="utf-8"))
    checks = raw.get("checks") if isinstance(raw, dict) else raw
    if not isinstance(checks, list) or not checks: raise ValueError("contract must be a non-empty list or {checks: [...]}")
    was_live = any(r["server"] == name for r in lease_status(project))
    results, ok_all = [], True
    try:
        tools = {str(t.get("name") or ""): t for t in _list_tools(project, name, entry)}
        for chk in checks:
            tn, args = str(chk.get("tool") or ""), chk.get("arguments") if isinstance(chk.get("arguments"), dict) else {}
            tm = tools.get(tn)
            ann = tm.get("annotations") if tm and isinstance(tm.get("annotations"), dict) else {}
            err = "unknown tool" if tm is None else ("refused destructiveHint=true" if ann.get("destructiveHint") is True else ("refused non-readOnlyHint tool" if ann.get("readOnlyHint") is not True and not allow_unannotated else ""))
            if err:
                results.append({"tool": tn, "ok": False, "error": err}); ok_all = False; continue
            res = _invoke_tool(project, name, entry, tn, args)
            text, parsed = json.dumps(res, sort_keys=True), res
            if isinstance(res, dict) and isinstance(res.get("content"), list) and len(res["content"]) == 1 and res["content"][0].get("type") == "text":
                text = str(res["content"][0].get("text") or "")
                try: parsed = json.loads(text)
                except ValueError: pass
            missing = [k for k in (chk.get("expected_keys") or ()) if not (isinstance(parsed, dict) and k in parsed)]
            needle = chk.get("expect_contains")
            bad_sub = bool(needle is not None and str(needle) not in text)
            passed = not missing and not bad_sub
            if not passed: ok_all = False
            results.append({"tool": tn, "ok": passed, "missing_keys": missing, "contains_ok": not bad_sub})
    finally:
        if entry.get("mode") == "stateful" and not was_live: stop_lease(project, name)
    if as_agui:
        rows = [{"step": r["tool"], "result": r} for r in results]
        for ev in agui_stream.project_task_events(rows, thread_id=name, run_id=f"verify-{name}", outcome="success" if ok_all else "error"):
            print(agui_stream.serialize_event(ev))
    else:
        print(json.dumps({"ok": ok_all, "server": name, "checks": results}, sort_keys=True))
    return 0 if ok_all else 1


def _upsert_toml_mcp_server(path: Path, name: str, entry: dict, *, read_root: str = "", write_root: str = "") -> None:
    existing = path.read_text(encoding="utf-8") if path.is_file() else ""
    if existing.strip(): tomllib.loads(existing)
    hdr, out, skip = f"[mcp_servers.{name}]", [], False
    for line in existing.splitlines():
        s = line.strip()
        if s == hdr: skip = True; continue
        if skip and s.startswith("[") and s.endswith("]"): skip = False
        if not skip: out.append(line)
    blk = [hdr, f'url = {json.dumps(entry["url"])}'] if entry.get("transport") == "http" else [hdr, f'command = {json.dumps(entry["command"])}', f'args = [{", ".join(json.dumps(str(a)) for a in (entry.get("args") or ()))}]']
    if read_root: blk.append(f"automation_read_root = {json.dumps(read_root)}")
    if write_root: blk.append(f"automation_write_root = {json.dumps(write_root)}")
    txt = ("\n".join(out).rstrip() + "\n\n" if out else "") + "\n".join(blk) + "\n"
    tomllib.loads(txt)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try: tmp.write_text(txt, encoding="utf-8"); os.replace(tmp, path)
    finally: tmp.unlink(missing_ok=True)


def _connect_preset(preset_name: str, *, target_home: Path, explicit_home: bool = False, read_root: str = "", write_root: str = "") -> int:
    factory = BUILTIN_PRESETS.get(preset_name)
    if factory is None:
        print(f"unknown preset {preset_name}", file=sys.stderr); return 1
    entry = factory()
    sname = "chaos-control" if preset_name.startswith("chaos-control") else preset_name
    errs = validate_server_entry(sname, entry, scope="user")
    if errs:
        print("; ".join(errs), file=sys.stderr); return 1
    probe = preset_probe.validate_preset_in_subprocess({"engine": sname, "runtime": str(entry.get("transport") or "stdio"), "device": "loopback"})
    if not probe["ok"]:
        print(probe["error"], file=sys.stderr); return 1
    saved = {}
    if explicit_home:
        for k in ("GROK_HOME", "CODEX_HOME", "GEMINI_HOME", "CLAUDE_CONFIG", "COPILOT_HOME", "XDG_CONFIG_HOME"):
            if k in os.environ:
                saved[k] = os.environ.pop(k)
    try:
        targets = mcp_policy.user_mcp_paths(target_home)
    finally:
        os.environ.update(saved)
    updated = []
    for host, path in targets:
        if path.suffix == ".toml":
            _upsert_toml_mcp_server(path, sname, entry, read_root=read_root if host == "grok" else "", write_root=write_root if host == "grok" else "")
        else:
            doc = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
            if not isinstance(doc, dict): raise ValueError(f"{path} must be a JSON object")
            key = "mcp" if host == "opencode" else "mcpServers"
            doc.setdefault(key, {})[sname] = entry
            path.parent.mkdir(parents=True, exist_ok=True)
            atomic_io.atomic_write_json(path, doc, indent=2)
        updated.append(str(path))
    print(json.dumps({"preset": preset_name, "server": sname, "hosts": len(updated), "paths": updated}, sort_keys=True))
    return 0


def _add(args: argparse.Namespace) -> int:
    if args.preset:
        factory = BUILTIN_PRESETS.get(args.preset)
        if factory is None:
            print(f"unknown preset {args.preset}", file=sys.stderr)
            return 1
        entry = factory()
    elif args.url:
        entry = {"transport": "http", "url": args.url, "mode": args.mode}
    elif args.command:
        entry = {"transport": "stdio", "command": args.command, "args": args.arg or [], "mode": args.mode}
    else:
        print("add needs --url, --command, or --preset", file=sys.stderr)
        return 2
    if args.idle_timeout is not None:
        entry["idleTimeoutSec"] = args.idle_timeout
    if args.call_timeout is not None:
        entry["callTimeoutSec"] = args.call_timeout
    if args.header:
        headers = {}
        for item in args.header:
            key, _, value = item.partition(":")
            headers[key.strip()] = value.strip()
        entry["headers"] = headers
    try:
        path = save_server_entry(_project(args.project), args.name, entry, scope=args.scope)
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 1
    print(path)
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(prog="tool.py mcp")
    parser.add_argument("--project", default=None)
    parser.add_argument("--connect-preset", default=None)
    parser.add_argument("--target-home", default=None)
    parser.add_argument("--automation-read-root", default="")
    parser.add_argument("--automation-write-root", default="")
    parser.add_argument("--verbose-errors", action="store_true")
    sub = parser.add_subparsers(dest="verb")

    servers = sub.add_parser("servers")
    servers.add_argument("--json", action="store_true")

    tools_p = sub.add_parser("tools")
    tools_p.add_argument("server")
    tools_p.add_argument("--compact", action="store_true", default=True)
    tools_p.add_argument("--full", action="store_true")
    tools_p.add_argument("--json", action="store_true")

    desc_p = sub.add_parser("describe")
    desc_p.add_argument("server")
    desc_p.add_argument("tool")
    desc_p.add_argument("--output-schema", action="store_true")

    call = sub.add_parser("call")
    call.add_argument("server")
    call.add_argument("tool")
    call.add_argument("--json", dest="payload", default="{}")
    call.add_argument("--timeout", type=float, default=None)
    call.add_argument("--max-inline-tokens", type=int, default=None)
    call.add_argument("--turn-id", default="")

    ver_p = sub.add_parser("verify")
    ver_p.add_argument("server")
    ver_p.add_argument("--contract", required=True)
    ver_p.add_argument("--allow-unannotated-readonly", action="store_true")
    ver_p.add_argument("--agui-ndjson", action="store_true")

    disc_p = sub.add_parser("discover")
    disc_p.add_argument("server")

    brk_p = sub.add_parser("broker")
    brk_p.add_argument("action", choices=("start", "status", "stop"))
    brk_p.add_argument("--ttl", type=int, default=BROKER_DEFAULT_TTL)

    add = sub.add_parser("add")
    add.add_argument("name")
    add.add_argument("--url")
    add.add_argument("--command")
    add.add_argument("--arg", action="append")
    add.add_argument("--mode", default="stateless", choices=("stateless", "stateful"))
    add.add_argument("--idle-timeout", type=int, default=None)
    add.add_argument("--call-timeout", type=int, default=None)
    add.add_argument("--header", action="append")
    add.add_argument("--scope", default="user", choices=("user", "project"))
    add.add_argument("--preset", default=None)

    session = sub.add_parser("session")
    session.add_argument("action", choices=("status", "stop"))
    session.add_argument("name", nargs="?", default="")
    session.add_argument("--all", action="store_true")

    args = parser.parse_args(argv)
    project = _project(args.project)
    try:
        if args.connect_preset:
            home = Path(args.target_home).resolve() if args.target_home else mcp_policy._default_home()
            return _connect_preset(
                args.connect_preset,
                target_home=home,
                explicit_home=bool(args.target_home),
                read_root=args.automation_read_root,
                write_root=args.automation_write_root,
            )
        if args.verb == "servers":
            rows = []
            live = {row["server"]: row for row in lease_status(project)}
            for name, entry in sorted(load_merged_servers(project).items()):
                rows.append(
                    {
                        "name": name,
                        "transport": entry.get("transport"),
                        "mode": entry.get("mode"),
                        "idleTimeoutSec": entry.get("idleTimeoutSec"),
                        "callTimeoutSec": entry.get("callTimeoutSec"),
                        "lease": name in live,
                    }
                )
            print(json.dumps(rows, sort_keys=True))
            return 0
        if args.verb == "tools":
            return _tools_cmd(project, args.server, compact=not args.full, as_json=args.json)
        if args.verb == "describe":
            return _describe_cmd(project, args.server, args.tool, include_output=args.output_schema)
        if args.verb == "call":
            payload = json.loads(args.payload)
            if not isinstance(payload, dict):
                print("--json must be an object", file=sys.stderr)
                return 2
            return _call(project, args.server, args.tool, payload, args.timeout, max_inline_tokens=args.max_inline_tokens, turn_id=args.turn_id)
        if args.verb == "verify":
            return _verify_cmd(project, args.server, Path(args.contract), allow_unannotated=args.allow_unannotated_readonly, as_agui=args.agui_ndjson)
        if args.verb == "discover":
            entry = _entry(project, args.server)
            print(json.dumps(discover_capabilities(entry), sort_keys=True))
            return 0
        if args.verb == "broker":
            if args.action == "status":
                print(json.dumps(broker_status(project) or {}, sort_keys=True))
                return 0
            if args.action == "stop":
                stop_broker(project)
                return 0
            lease_py = Path(__file__).resolve().parent / "mcp_cli_lease.py"
            subprocess.Popen(  # nosec B603
                [sys.executable, str(lease_py), "--serve-broker", "--project", str(project), str(int(args.ttl))],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=(os.name != "nt"),
            )
            print(json.dumps({"started": True, "ttl": int(args.ttl)}, sort_keys=True))
            return 0
        if args.verb == "add":
            return _add(args)
        if args.verb == "session" and args.action == "status":
            print(json.dumps(lease_status(project), sort_keys=True))
            return 0
        if args.verb == "session" and args.action == "stop":
            target = "--all" if args.all or args.name in {"", "--all"} else args.name
            stop_lease(project, target)
            return 0
    except McpHttpAuthError as error:
        srv = str(getattr(args, "server", "") or "")
        _record_auth_blocker(project, srv, error)
        print(_format_error(project, srv, str(getattr(args, "tool", "") or ""), error, verbose=args.verbose_errors), file=sys.stderr)
        return 1
    except (OSError, RuntimeError, ValueError, TimeoutError, PermissionError, json.JSONDecodeError) as error:
        srv = str(getattr(args, "server", "") or "")
        print(_format_error(project, srv, str(getattr(args, "tool", "") or ""), error, verbose=args.verbose_errors), file=sys.stderr)
        return 1
    parser.print_usage(sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
