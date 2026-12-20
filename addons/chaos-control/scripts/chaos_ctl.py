#!/usr/bin/env python3
"""Offline helper CLI for the optional chaos-control add-on pack (stdlib only)."""

from __future__ import annotations

import argparse
import ipaddress
import json
import os
import re
import shutil
import sys
import urllib.parse
from pathlib import Path

SPKI_PIN_RE = re.compile(r"^sha256/[A-Za-z0-9+/]{42}[AEIMQUYcgkosw048]=$")
ENV_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
GATEWAY_OPS = (
    "shaft.list_toolsets",
    "shaft.find_tools",
    "shaft.describe_tool",
    "shaft.call_tool",
)


def _is_loopback_host(host: str) -> bool:
    h = host.strip().casefold().strip("[]")
    if h == "localhost":
        return True
    try:
        ip = ipaddress.ip_address(h)
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return ip.ipv4_mapped.is_loopback
    return ip.is_loopback


def preset_config(name: str) -> dict[str, object]:
    if name == "chaos-control":
        http_url = os.environ.get("CHAOS_CONTROL_HTTP_URL", "").strip()
        if http_url:
            errs = validate_bind_url(http_url, bearer_env="CHAOS_MCP_BEARER_TOKEN")
            if errs:
                raise ValueError("; ".join(errs))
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
    try:
        parsed = urllib.parse.urlparse(url.strip())
        host = (parsed.hostname or "").strip().casefold()
    except ValueError:
        return [f"invalid endpoint URL: {url!r}"]
    if parsed.scheme not in {"http", "https"} or not host:
        return [f"invalid endpoint URL: {url!r}"]
    if parsed.username is not None or parsed.password is not None:
        errors.append("URL userinfo refused in endpoint URL")
    if parsed.scheme == "http" and not _is_loopback_host(host):
        errors.append(f"non-loopback HTTP bind refused without TLS/SPKI: {url}")
    if parsed.scheme == "https" and not _is_loopback_host(host) and not SPKI_PIN_RE.fullmatch(spki_pin.strip()):
        errors.append(f"non-loopback HTTPS bind requires valid --spki-pin (sha256/<44-char-b64>): {url}")
    if spki_pin.strip() and not SPKI_PIN_RE.fullmatch(spki_pin.strip()):
        errors.append("invalid --spki-pin format (expected sha256/<44-char-b64>)")
    if bearer_env != "" and not ENV_IDENT_RE.fullmatch(bearer_env):
        errors.append(f"invalid bearer env var name: {bearer_env!r}")
    return errors


def doctor_report() -> dict[str, object]:
    runtime_bins = {name: shutil.which(name) for name in ("shaft-mcp", "shaft-cli", "adb")}
    binaries = {**runtime_bins, "python3": shutil.which("python3")}
    return {
        "addon": "chaos-control",
        "maxApprovals": 1,
        "totalCampaignApprovalsMax": 2,
        "gatewayOps": list(GATEWAY_OPS),
        "loopbackOnlyDefault": True,
        "binaries": {k: bool(v) for k, v in binaries.items()},
        "status": "ready" if any(runtime_bins.values()) else "missing-runtime",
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
