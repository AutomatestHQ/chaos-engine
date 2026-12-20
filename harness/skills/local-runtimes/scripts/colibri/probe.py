#!/usr/bin/env python3
"""Probe optional local Colibri. Stdlib only. Never installs or starts it."""
from __future__ import annotations
import argparse
import json
import shutil
import sys
from pathlib import Path
_SCRIPTS_ROOT = str(Path(__file__).resolve().parents[1])
if _SCRIPTS_ROOT not in sys.path:
    sys.path.insert(0, _SCRIPTS_ROOT)
from _probe_common import (  # noqa: E402
    LOOPBACK_HOSTS,
    STATES,
    TIMEOUT_SECONDS,
    _NoRedirect,
    classify,
    fetch_models,
    is_models_payload,
    loopback_models_url,
    parse_model_ids,
    parse_model_rows,
)
DEFAULT_URL = "http://127.0.0.1:8000/v1/models"
DEFAULT_OPENAI_BASE = "http://127.0.0.1:8000/v1"
DEFAULT_ANTHROPIC_BASE = "http://127.0.0.1:8000/v1/messages"
def coli_present() -> bool:
    """Return whether `coli` is on PATH. Equivalent to `command -v coli`; never executes it."""
    return shutil.which("coli") is not None
def probe(url: str = DEFAULT_URL, *, timeout: float = TIMEOUT_SECONDS) -> str:
    if not loopback_models_url(url):
        raise ValueError("non-loopback Colibri URL ignored")
    answered, body = fetch_models(url, timeout=timeout)
    return classify(coli_present(), answered, answered and is_models_payload(body))
def cmd_probe(args: argparse.Namespace) -> int:
    if not loopback_models_url(args.url):
        print("non-loopback Colibri URL ignored", file=sys.stderr)
        return 2
    print(probe(args.url))
    return 0
def cmd_attest(args: argparse.Namespace) -> int:
    state = probe(args.url)
    payload = {
        "state": state,
        "coli_on_path": coli_present(),
        "openai_base_url": DEFAULT_OPENAI_BASE,
        "anthropic_base_url": DEFAULT_ANTHROPIC_BASE,
        "models_url": DEFAULT_URL,
        "install": False,
        "may_coli_serve": False,
        "may_coli_web": False,
        "omniroute_required": False,
        "freetoken_required": False,
    }
    print(json.dumps(payload, sort_keys=True))
    return 0 if state == "READY" else 1
def cmd_models(args: argparse.Namespace) -> int:
    if not loopback_models_url(args.url):
        print("non-loopback Colibri URL ignored", file=sys.stderr)
        return 2
    answered, body = fetch_models(args.url)
    state = classify(coli_present(), answered, answered and is_models_payload(body))
    if state != "READY":
        print(state)
        return 1
    rows = parse_model_rows(body)
    if args.json:
        print(json.dumps({"state": state, "models": rows}, sort_keys=True))
    else:
        for row in rows:
            print(row["id"])
    return 0
def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default=DEFAULT_URL, help="loopback models URL (default: %(default)s)")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("probe", help="print ABSENT|UNHEALTHY|READY (default)")
    sub.add_parser("attest", help="JSON readiness attestation for dispatch")
    models_p = sub.add_parser("models", help="list model ids when READY (session only)")
    models_p.add_argument("--json", action="store_true", help="JSON object with models array")
    return parser.parse_args(argv)
def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    # Ambient COLIBRI_BASE_URL / OPENAI_BASE_URL are intentionally unread.
    command = args.command or "probe"
    if command == "probe":
        return cmd_probe(args)
    if command == "attest":
        return cmd_attest(args)
    if command == "models":
        return cmd_models(args)
    print(f"unknown command: {command}", file=sys.stderr)
    return 2
if __name__ == "__main__":
    raise SystemExit(main())
