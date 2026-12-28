#!/usr/bin/env python3
"""Fail-closed workstation / FreeToken host gate for local-agency (#6021).
Task/executor Shell has no machineId: box children must not claim FreeToken.
Process-owner Shell with machineId on the workstation is required until Grok Bot
exposes machineId to Task. Stdlib only. Never starts FreeToken or installs anything.
"""
from __future__ import annotations
import argparse
import json
import os
import socket
import sys
from pathlib import Path
HOST_CHECKOUT_ENV = "CE_HOST_CHECKOUT"
ALLOW_ENV = "CE_ALLOW_BOX_LOCAL_AGENCY"
WORKSTATION_HINT_ENV = "CE_WORKSTATION_HOST_HINT"
FREETOKEN_MODELS_URL = "http://127.0.0.1:1919/v1/models"
def host_checkout_path(environ: dict[str, str] | None = None) -> Path | None:
    """Operator workstation checkout configured via CE_HOST_CHECKOUT."""
    env = environ if environ is not None else os.environ
    override = env.get(HOST_CHECKOUT_ENV, "").strip()
    return Path(override).expanduser() if override else None
def hostname_looks_like_workstation(
    hostname: str | None = None,
    *,
    environ: dict[str, str] | None = None,
) -> bool:
    """True when hostname matches CE_WORKSTATION_HOST_HINT or contains 'workstation'."""
    env = environ if environ is not None else os.environ
    name = (hostname if hostname is not None else socket.gethostname()).strip().lower()
    hint = env.get(WORKSTATION_HINT_ENV, "").strip().lower()
    return (bool(hint) and hint in name) or ("workstation" in name)
def path_is_host_checkout(
    path: Path | None = None,
    *,
    environ: dict[str, str] | None = None,
) -> bool:
    """True when path is under the configured workstation checkout."""
    checkout = host_checkout_path(environ)
    if checkout is None:
        return False
    target = (path if path is not None else Path.cwd()).expanduser().resolve()
    try:
        target.relative_to(checkout.resolve())
        return True
    except (ValueError, OSError):
        return False
def allow_box_override(environ: dict[str, str] | None = None) -> bool:
    """CE_ALLOW_BOX_LOCAL_AGENCY=1 opts into box-side local-agency probes."""
    env = environ if environ is not None else os.environ
    return env.get(ALLOW_ENV, "").strip() == "1"
def is_host_bound(
    *,
    hostname: str | None = None,
    path: Path | None = None,
    environ: dict[str, str] | None = None,
) -> bool:
    """Host may claim FreeToken/local-agency when workstation-bound or explicitly allowed."""
    if allow_box_override(environ):
        return True
    if hostname_looks_like_workstation(hostname, environ=environ):
        return True
    if path_is_host_checkout(path, environ=environ):
        return True
    return False
def binding_advice(
    *,
    hostname: str | None = None,
    path: Path | None = None,
    environ: dict[str, str] | None = None,
) -> str:
    """Human-readable fail-closed message for box / unbound hosts."""
    host = hostname if hostname is not None else socket.gethostname()
    cwd = str((path if path is not None else Path.cwd()).expanduser().resolve())
    checkout = host_checkout_path(environ)
    loc = f" (checkout {checkout})" if checkout else ""
    return (
        f"Host FreeToken gate failed on host={host!r} cwd={cwd!r}. "
        "Task/executor Shell cannot pass machineId; FreeToken :1919 is on the workstation, "
        f"not the box. Process-owner must Shell with machineId on the workstation{loc} "
        "until Grok Bot exposes machineId to Task. "
        f"Override only for deliberate box probes: {ALLOW_ENV}=1 "
        f"(or set {HOST_CHECKOUT_ENV}). "
        "Do not claim FreeToken READY from a box writer (#6021)."
    )
def require_host_bound(
    *,
    hostname: str | None = None,
    path: Path | None = None,
    environ: dict[str, str] | None = None,
) -> dict[str, object]:
    """Return a READY/UNHEALTHY payload for the host-binding gate."""
    host = hostname if hostname is not None else socket.gethostname()
    cwd = str((path if path is not None else Path.cwd()).expanduser().resolve())
    allowed = is_host_bound(hostname=hostname, path=path, environ=environ)
    checkout = host_checkout_path(environ)
    payload: dict[str, object] = {
        "gate": "host-freetoken",
        "hostname": host,
        "cwd": cwd,
        "host_checkout": str(checkout) if checkout else "",
        "hostname_looks_like_workstation": hostname_looks_like_workstation(host, environ=environ),
        "path_is_host_checkout": path_is_host_checkout(Path(cwd), environ=environ),
        "allow_box_override": allow_box_override(environ),
        "issue": "#6021",
    }
    if allowed:
        payload["state"] = "READY"
        payload["bound"] = True
        return payload
    payload["state"] = "UNHEALTHY"
    payload["bound"] = False
    payload["advice"] = binding_advice(hostname=host, path=Path(cwd), environ=environ)
    return payload
def _probe_freetoken_state() -> str:
    """Load FreeToken probe and return ABSENT/UNHEALTHY/READY."""
    script_dir = Path(__file__).resolve().parent
    probe_path = script_dir.parents[1] / "local-runtimes/scripts/freetoken/probe.py"
    import importlib.util
    spec = importlib.util.spec_from_file_location("freetoken_probe_gate", probe_path)
    if spec is None or spec.loader is None:
        return "ABSENT"
    module = importlib.util.module_from_spec(spec)
    _had = spec.name in sys.modules
    _prev = sys.modules.get(spec.name)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        if _had:
            sys.modules[spec.name] = _prev
        else:
            sys.modules.pop(spec.name, None)
        raise
    return str(module.probe(FREETOKEN_MODELS_URL))
def require_prefer_freetoken(
    *,
    hostname: str | None = None,
    path: Path | None = None,
    environ: dict[str, str] | None = None,
    freetoken_state: str | None = None,
) -> dict[str, object]:
    """Fail closed for ``resolve --prefer freetoken`` unless workstation-bound and READY."""
    binding = require_host_bound(hostname=hostname, path=path, environ=environ)
    if not binding.get("bound"):
        return binding
    state = freetoken_state if freetoken_state is not None else _probe_freetoken_state()
    out = dict(binding)
    out["prefer"] = "freetoken"
    out["freetoken_state"] = state
    if state == "READY":
        out["state"] = "READY"
        return out
    out["state"] = "UNHEALTHY"
    out["advice"] = (
        f"FreeToken not READY on this host (state={state}). "
        "Probe http://127.0.0.1:1919/v1/models on the workstation via process-owner Shell "
        "with machineId; Task/box writers must not claim FreeToken (#6021). "
        "Start FreeToken yourself on the workstation, or omit --prefer freetoken."
    )
    return out
def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--path", default=None, help="checkout path to evaluate (default: cwd)")
    parser.add_argument("--hostname", default=None, help="override hostname (tests / dry-run)")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("check", help="host binding only (default)")
    prefer = sub.add_parser("resolve", help="require workstation bind + FreeToken READY (for --prefer freetoken)")
    prefer.add_argument("--prefer", choices=("freetoken",), default="freetoken", help="runtime that must be READY on this host")
    prefer.add_argument("--freetoken-state", default=None, help="inject probe state for tests (skip live :1919)")
    return parser.parse_args(argv)
def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    path = Path(args.path) if args.path else None
    command = args.command or "check"
    if command == "check":
        payload = require_host_bound(hostname=args.hostname, path=path)
    elif command == "resolve":
        payload = require_prefer_freetoken(hostname=args.hostname, path=path, freetoken_state=args.freetoken_state)
    else:
        print(f"unknown command: {command}", file=sys.stderr)
        return 2
    print(json.dumps(payload, sort_keys=True))
    return 0 if payload.get("state") == "READY" else 1
if __name__ == "__main__":
    raise SystemExit(main())
