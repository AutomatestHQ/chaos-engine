#!/usr/bin/env python3
"""Offline helper CLI for the optional chaos-control add-on pack (stdlib only)."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import urllib.parse
from pathlib import Path

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
GATEWAY_OPS = (
    "shaft.list_toolsets",
    "shaft.find_tools",
    "shaft.describe_tool",
    "shaft.call_tool",
)


def preset_config(name: str) -> dict[str, object]:
    if name == "chaos-control":
        http_url = os.environ.get("CHAOS_CONTROL_HTTP_URL", "").strip()
        if http_url:
            return {
                "transport": "http",
                "url": http_url,
                "headers": {"Authorization": "Bearer ${CHAOS_MCP_BEARER_TOKEN}"},
                "mode": "stateful",
                "loopbackOnly": True,
                "idleTimeoutSec": 300,
                "callTimeoutSec": 60,
                "startupTimeoutSec": 30,
            }
        return {
            "transport": "stdio",
            "command": "python3",
            "args": ["-m", "chaos_control.mcp_server"],
            "mode": "stateful",
            "loopbackOnly": True,
            "idleTimeoutSec": 300,
            "callTimeoutSec": 60,
            "startupTimeoutSec": 30,
        }
    if name == "shaft-mcp":
        return {
            "transport": "stdio",
            "command": "shaft-mcp",
            "args": [],
            "env": {"SHAFT_MCP_TOOLSETS": "gateway"},
            "mode": "stateful",
            "loopbackOnly": True,
            "idleTimeoutSec": 300,
            "callTimeoutSec": 60,
            "startupTimeoutSec": 30,
        }
    raise ValueError(f"unknown preset: {name}")


def validate_bind_url(url: str, *, spki_pin: str = "", bearer_env: str = "") -> list[str]:
    errors: list[str] = []
    parsed = urllib.parse.urlparse(url.strip())
    host = (parsed.hostname or "").strip().casefold()
    if parsed.scheme not in {"http", "https"} or not host:
        return [f"invalid endpoint URL: {url!r}"]
    if parsed.scheme == "http" and host not in LOOPBACK_HOSTS:
        errors.append(f"non-loopback HTTP bind refused without TLS/SPKI: {url}")
    if parsed.scheme == "https" and host not in LOOPBACK_HOSTS and not spki_pin.strip():
        errors.append(f"non-loopback HTTPS bind requires --spki-pin: {url}")
    if bearer_env and not bearer_env.strip().isidentifier():
        errors.append(f"invalid bearer env var name: {bearer_env!r}")
    return errors


def doctor_report() -> dict[str, object]:
    binaries = {name: shutil.which(name) for name in ("shaft-mcp", "shaft-cli", "adb", "python3")}
    return {
        "addon": "chaos-control",
        "maxApprovals": 1,
        "totalCampaignApprovalsMax": 2,
        "gatewayOps": list(GATEWAY_OPS),
        "loopbackOnlyDefault": True,
        "binaries": {k: bool(v) for k, v in binaries.items()},
        "status": "ready" if any(binaries.values()) else "missing-runtime",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    doc_p = sub.add_parser("doctor")
    doc_p.add_argument("--json", action="store_true")
    preset_p = sub.add_parser("preset")
    preset_p.add_argument("name", choices=("chaos-control", "shaft-mcp"))
    bind_p = sub.add_parser("validate-bind")
    bind_p.add_argument("--url", required=True)
    bind_p.add_argument("--spki-pin", default="")
    bind_p.add_argument("--bearer-env", default="CHAOS_MCP_BEARER_TOKEN")
    sub.add_parser("skills")
    args = parser.parse_args(argv)
    if args.cmd == "doctor":
        report = doctor_report()
        print(json.dumps(report, indent=2, sort_keys=True))
        return 0
    if args.cmd == "preset":
        print(json.dumps(preset_config(args.name), indent=2, sort_keys=True))
        return 0
    if args.cmd == "validate-bind":
        errors = validate_bind_url(args.url, spki_pin=args.spki_pin, bearer_env=args.bearer_env)
        if errors:
            for err in errors:
                print(err, file=sys.stderr)
            return 1
        print(json.dumps({"ok": True, "url": args.url}, sort_keys=True))
        return 0
    if args.cmd == "skills":
        skills_dir = Path(__file__).resolve().parents[1] / "skills"
        names = sorted(p.parent.name for p in skills_dir.glob("*/SKILL.md"))
        print(json.dumps({"skills": names}, sort_keys=True))
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
