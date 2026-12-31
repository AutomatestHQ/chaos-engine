#!/usr/bin/env python3
"""Self-Producing Execution Contract (SPEC v2) derived from argparse parsers and MCP schemas.

Pure stdlib (CPython 3.14+). Derives canonical draft-2020-12 JSON Schema, enforces
dry_run.supported == True (execution: 'none' | 'analysis_only'), 3-state doctor
capability probes ('available' | 'missing' | 'unknown'), --json-brief compaction,
and parser-validated try: remediation hints.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess  # nosec B404 - fixed version probe argv only
import sys
from pathlib import Path
from typing import Any, Callable

CONTRACT_VERSION = "2.0"
JSON_SCHEMA_DRAFT = "https://json-schema.org/draft/2020-12/schema"
ALLOWED_DRY_RUN_EXECUTIONS = frozenset({"none", "analysis_only"})

_HARNESS = Path(__file__).resolve().parents[1]
if str(_HARNESS) not in sys.path:
    sys.path.insert(0, str(_HARNESS))

from runtime import error_scrubber, mcp_entry_gate_server  # noqa: E402


def argparse_to_json_schema(parser: argparse.ArgumentParser) -> dict[str, Any]:
    """Derive canonical draft-2020-12 JSON Schema directly from an ArgumentParser."""
    props: dict[str, Any] = {}
    required: list[str] = []
    for action in parser._actions:
        if isinstance(action, (argparse._HelpAction, argparse._SubParsersAction)):
            continue
        name = str(action.dest)
        if not name or name == "help":
            continue
        schema: dict[str, Any] = {}
        if isinstance(action, (argparse._StoreTrueAction, argparse._StoreFalseAction)):
            schema["type"] = "boolean"
        elif action.nargs in ("+", "*") or isinstance(action, argparse._AppendAction):
            item_type = "integer" if action.type is int else ("number" if action.type is float else "string")
            schema["type"] = "array"
            schema["items"] = {"type": item_type}
        elif action.type is int:
            schema["type"] = "integer"
        elif action.type is float:
            schema["type"] = "number"
        else:
            schema["type"] = "string"
        if action.choices is not None:
            schema["enum"] = list(action.choices)
        if action.default is not None and action.default is not argparse.SUPPRESS:
            schema["default"] = str(action.default) if isinstance(action.default, Path) else action.default
        if action.help and action.help is not argparse.SUPPRESS:
            schema["description"] = str(action.help)
        props[name] = schema
        is_pos = not action.option_strings
        if action.required or (is_pos and action.nargs not in ("?", "*")):
            required.append(name)
    out: dict[str, Any] = {
        "$schema": JSON_SCHEMA_DRAFT,
        "type": "object",
        "properties": {k: props[k] for k in sorted(props)},
    }
    if required:
        out["required"] = sorted(set(required))
    return out


class ParserRegistry:
    """Side-effect-free registry of ArgumentParser builders for ChaosEngine commands."""

    def __init__(self) -> None:
        self._entries: dict[str, dict[str, Any]] = {}

    def register(
        self,
        tool_id: str,
        builder: Callable[[], argparse.ArgumentParser],
        *,
        role: str,
        dry_run_execution: str = "none",
        read_only_hint: bool = True,
        promises: tuple[str, ...] = ("exit_zero", "json_valid"),
        unverified_properties: tuple[str, ...] = (),
        try_hints: tuple[str, ...] = (),
    ) -> None:
        if dry_run_execution not in ALLOWED_DRY_RUN_EXECUTIONS:
            raise ValueError(f"forbidden dry_run execution mode for {tool_id}: {dry_run_execution}")
        self._entries[tool_id] = {
            "builder": builder,
            "role": role,
            "dry_run": {"supported": True, "execution": dry_run_execution},
            "read_only_hint": bool(read_only_hint),
            "promises": list(promises),
            "unverified_properties": list(unverified_properties),
            "try_hints": list(try_hints),
        }

    def get_parser(self, tool_id: str) -> argparse.ArgumentParser | None:
        ent = self._entries.get(tool_id)
        return ent["builder"]() if ent else None

    def tool_ids(self) -> list[str]:
        return sorted(self._entries)

    def spec_for(self, tool_id: str) -> dict[str, Any]:
        ent = self._entries[tool_id]
        parser = ent["builder"]()
        return {
            "tool": tool_id,
            "role": ent["role"],
            "dry_run": dict(ent["dry_run"]),
            "read_only_hint": ent["read_only_hint"],
            "promises": list(ent["promises"]),
            "unverified_properties": list(ent["unverified_properties"]),
            "input_schema": argparse_to_json_schema(parser),
            "try_hints": list(ent["try_hints"]),
        }


def _build_contract_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="tool.py contract", add_help=True)
    ap.add_argument("--json", action="store_true", help="Emit JSON contract")
    ap.add_argument("--json-brief", action="store_true", help="Emit compact brief JSON")
    ap.add_argument("--tool", default=None, help="Filter to one tool id")
    ap.add_argument("--check", action="store_true", help="Assert zero contract drift")
    ap.add_argument("--dry-run", action="store_true", help="Read-only dry run")
    ap.add_argument("--root", type=Path, default=None, help="Repository root")
    return ap


def _build_skill_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="tool.py skill", add_help=True)
    ap.add_argument("--root", type=Path, default=None)
    ap.add_argument("--dry-run", action="store_true")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("find"); p.add_argument("query", nargs="+"); p.add_argument("--limit", type=int, default=8)
    p = sub.add_parser("lock"); p.add_argument("--verify", action="store_true"); p.add_argument("--lock-file", default="skills-lock.json")
    p = sub.add_parser("well-known"); p.add_argument("--output", default="")
    return ap


def _build_verify_turn_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="tool.py verify-turn", add_help=True)
    ap.add_argument("--fixture", type=Path, default=None)
    ap.add_argument("--host", default="")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--json-brief", action="store_true")
    return ap


def _build_pre_done_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="tool.py pre-done", add_help=True)
    ap.add_argument("--gate", default=None)
    ap.add_argument("--assess", default=None)
    ap.add_argument("--efficiency", action="store_true")
    ap.add_argument("--shell-check", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--json-brief", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    return ap


def _build_doctor_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="tool.py doctor", add_help=True)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--json-brief", action="store_true")
    ap.add_argument("--prompt-audit", action="store_true")
    ap.add_argument("--host-spec-drift", action="store_true")
    ap.add_argument("--host", default="")
    ap.add_argument("--dry-run", action="store_true")
    return ap


def _build_mcp_gate_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="tool.py mcp-gate-serve", add_help=True)
    ap.add_argument("--transport", choices=("stdio", "http"), default="stdio")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--host", default="")
    ap.add_argument("--project", type=Path, default=None)
    ap.add_argument("--dry-run", action="store_true")
    return ap


def default_registry() -> ParserRegistry:
    reg = ParserRegistry()
    reg.register(
        "contract",
        _build_contract_parser,
        role="verification",
        dry_run_execution="none",
        read_only_hint=True,
        promises=("exit_zero", "json_valid", "budget_unchanged"),
        try_hints=("tool.py contract --json --check",),
    )
    reg.register(
        "skill",
        _build_skill_parser,
        role="analysis_and_execution",
        dry_run_execution="analysis_only",
        read_only_hint=False,
        promises=("exit_zero", "json_valid"),
        try_hints=("tool.py skill find security", "tool.py skill well-known"),
    )
    reg.register(
        "verify-turn",
        _build_verify_turn_parser,
        role="verification",
        dry_run_execution="none",
        read_only_hint=True,
        promises=("exit_zero",),
        unverified_properties=("visual_pixel_fidelity",),
        try_hints=("tool.py verify-turn --help",),
    )
    reg.register(
        "pre-done",
        _build_pre_done_parser,
        role="verification",
        dry_run_execution="analysis_only",
        read_only_hint=True,
        promises=("exit_zero", "json_valid"),
        unverified_properties=("visual_pixel_fidelity", "audio_subjective_quality"),
        try_hints=("tool.py pre-done --efficiency", "tool.py pre-done --shell-check"),
    )
    reg.register(
        "doctor",
        _build_doctor_parser,
        role="analysis",
        dry_run_execution="analysis_only",
        read_only_hint=True,
        promises=("exit_zero",),
        try_hints=("tool.py doctor --prompt-audit --json", "tool.py doctor --host-spec-drift --json"),
    )
    reg.register(
        "mcp-gate-serve",
        _build_mcp_gate_parser,
        role="execution",
        dry_run_execution="none",
        read_only_hint=False,
        promises=("exit_zero",),
        try_hints=("tool.py mcp-gate-serve --transport stdio --dry-run",),
    )
    return reg


def probe_capability(name: str, argv: list[str] | None = None) -> dict[str, Any]:
    """3-state capability probe: 'available' | 'missing' | 'unknown' (unparseable != missing)."""
    exe = shutil.which(name)
    if not exe:
        return {"tool": name, "status": "missing", "detail": "not_on_path"}
    cmd = [exe, *(argv if argv is not None else ["--version"])]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5, check=False)  # nosec B603
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"tool": name, "status": "unknown", "detail": f"probe_error:{exc.__class__.__name__}"}
    out = (proc.stdout or proc.stderr or "").strip()
    if proc.returncode != 0 or not out:
        return {"tool": name, "status": "unknown", "detail": f"unparseable_probe:rc={proc.returncode}"}
    first_line = out.splitlines()[0][:120]
    return {"tool": name, "status": "available", "detail": first_line}


def brief_payload(doc: dict[str, Any]) -> dict[str, Any]:
    """Compact JSON output for --json-brief: drop verbose diagnostics on ok while preserving failed checks."""
    if str(doc.get("status") or "") != "ok" and doc.get("ok") is not True:
        return dict(doc)
    out: dict[str, Any] = {"status": "ok"}
    for key in ("contract_version", "summary", "output_identity", "unverified", "tool_count"):
        if key in doc:
            out[key] = doc[key]
    if "verification" in doc and isinstance(doc["verification"], list):
        failed = [row for row in doc["verification"] if isinstance(row, dict) and not row.get("ok")]
        if failed:
            out["verification"] = failed
    return out


def build_contract(root: Path | None = None, *, tool_id: str | None = None) -> dict[str, Any]:
    """Produce SPEC v2 contract JSON derived live from parsers and mcp_entry_gate_server.TOOL_SCHEMAS."""
    reg = default_registry()
    if tool_id is not None:
        if tool_id not in reg.tool_ids():
            raise ValueError(f"unknown_tool:{tool_id}")
        commands = [reg.spec_for(tool_id)]
    else:
        commands = [reg.spec_for(tid) for tid in reg.tool_ids()]
    mcp_tools = [
        {
            "name": str(t["name"]),
            "description": str(t.get("description") or ""),
            "input_schema": t.get("inputSchema") or {},
        }
        for t in mcp_entry_gate_server.TOOL_SCHEMAS
    ]
    return {
        "status": "ok",
        "contract_version": CONTRACT_VERSION,
        "schema": JSON_SCHEMA_DRAFT,
        "read_only_enforced": os.environ.get("CHAOS_READ_ONLY", "").strip() == "1",
        "tool_count": len(commands),
        "commands": commands,
        "mcp_tools": mcp_tools,
        "unverified": [],
    }


def check_contract(root: Path | None = None) -> tuple[bool, list[str]]:
    """Assert SPEC v2 invariants: version 2.0, dry_run supported, MCP parity, and valid try: hints."""
    reg = default_registry()
    doc = build_contract(root)
    errors: list[str] = []
    if doc.get("contract_version") != CONTRACT_VERSION:
        errors.append(f"bad_contract_version:{doc.get('contract_version')}")
    for cmd in doc.get("commands", []):
        dr = cmd.get("dry_run") or {}
        if dr.get("supported") is not True or dr.get("execution") not in ALLOWED_DRY_RUN_EXECUTIONS:
            errors.append(f"invalid_dry_run:{cmd.get('tool')}")
        for hint in cmd.get("try_hints", []):
            if not error_scrubber.validate_try_hint(reg.get_parser, hint):
                errors.append(f"invalid_try_hint:{cmd.get('tool')}:{hint}")
    live_mcp = [str(t["name"]) for t in mcp_entry_gate_server.TOOL_SCHEMAS]
    spec_mcp = [str(t["name"]) for t in doc.get("mcp_tools", [])]
    if live_mcp != spec_mcp or not live_mcp:
        errors.append(f"mcp_schema_drift:{spec_mcp}!={live_mcp}")
    return len(errors) == 0, errors


def main(argv: list[str] | None = None) -> int:
    ap = _build_contract_parser()
    ns = ap.parse_args(argv)
    try:
        doc = build_contract(ns.root, tool_id=ns.tool)
    except ValueError as exc:
        fail = error_scrubber.build_failure_document(
            exit_code=2,
            kind="input",
            code="CE_CONTRACT_UNKNOWN_TOOL",
            reason="unknown_tool",
            message=str(exc),
            try_command="tool.py contract --json --check",
        )
        print(json.dumps(fail, sort_keys=True))
        return 2
    if ns.check:
        ok, errs = check_contract(ns.root)
        if not ok:
            fail = error_scrubber.build_failure_document(
                exit_code=1,
                kind="verification",
                code="CE_CONTRACT_DRIFT",
                reason="contract_drift",
                message="; ".join(errs),
                try_command="tool.py contract --json --check",
            )
            print(json.dumps(fail, sort_keys=True))
            return 1
    out = brief_payload(doc) if ns.json_brief else doc
    if ns.json or ns.json_brief or ns.check:
        print(json.dumps(out, indent=2 if not ns.json_brief else None, sort_keys=True))
    else:
        print(f"SPEC v{doc['contract_version']}: {doc['tool_count']} commands, {len(doc['mcp_tools'])} MCP tools")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
