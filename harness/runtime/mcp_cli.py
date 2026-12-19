"""tool.py mcp. Stateless by default. A lease exists only for mode=stateful."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from runtime.mcp_cli_config import (
    BUILTIN_PRESETS,
    load_merged_servers,
    save_server_entry,
    server_entry_scope,
    validate_server_entry,
)
from runtime.mcp_cli_lease import call_via_lease, lease_status, stop_lease
from runtime.mcp_cli_transport import open_client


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


def _call(project: Path, name: str, tool: str, arguments: dict, timeout: float | None) -> int:
    entry = _entry(project, name)
    params_timeout = timeout if timeout is not None else entry.get("callTimeoutSec")
    if entry.get("mode") == "stateful":
        result = call_via_lease(
            project,
            name,
            entry,
            "tools/call",
            {"name": tool, "arguments": arguments, "timeout": params_timeout},
        )
        _print_result(result)
        return 0
    client = open_client(entry)
    try:
        result = client.call_tool(tool, arguments, float(params_timeout or 30))
    finally:
        client.close()
    _print_result(result)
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
    sub = parser.add_subparsers(dest="verb")

    servers = sub.add_parser("servers")
    servers.add_argument("--json", action="store_true")

    call = sub.add_parser("call")
    call.add_argument("server")
    call.add_argument("tool")
    call.add_argument("--json", dest="payload", default="{}")
    call.add_argument("--timeout", type=float, default=None)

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
        if args.verb == "call":
            payload = json.loads(args.payload)
            if not isinstance(payload, dict):
                print("--json must be an object", file=sys.stderr)
                return 2
            return _call(project, args.server, args.tool, payload, args.timeout)
        if args.verb == "add":
            return _add(args)
        if args.verb == "session" and args.action == "status":
            print(json.dumps(lease_status(project), sort_keys=True))
            return 0
        if args.verb == "session" and args.action == "stop":
            target = "--all" if args.all or args.name in {"", "--all"} else args.name
            stop_lease(project, target)
            return 0
    except (OSError, RuntimeError, ValueError, TimeoutError, json.JSONDecodeError) as error:
        print(str(error), file=sys.stderr)
        return 1
    parser.print_usage(sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
