#!/usr/bin/env python3
"""Fail-closed check: workstation local writers must run under parent Shell + machineId (#6051).
Grok Bot Task/executor Shell historically has no machineId parameter. Box
children see hostname like \"cursor\" and cannot reach workstation FreeToken/llama on
127.0.0.1. Until the platform binds machineId into Task, process-owner MUST:
  1. ListMachines → pick connected workstation id
  2. Shell / Read / AwaitShell with that machineId
  3. Never claim workstation/FreeToken delivery from a Task that only has box Shell
This script is for parent (or a child that somehow landed on the workstation) to print a
JSON verdict. Exit 0 only when the current host is workstation-bound (or
CE_ALLOW_BOX_LOCAL_AGENCY=1). Exit 2 with HARD_BLOCKER when unbound.
Stdlib only. Never starts servers.
"""
from __future__ import annotations
import argparse
import json
import os
import socket
import sys
from pathlib import Path
SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
from require_host_freetoken import (  # noqa: E402
    ALLOW_ENV,
    binding_advice,
    is_host_bound,
    require_host_bound,
)
PLATFORM_GAP = (
    "HARD_BLOCKER: Task/executor Shell has no machineId. "
    "Parent must Shell with machineId on the workstation (see #6051 / #6021). "
    "Do not dispatch workstation FreeToken/OpenCode implementers via Task until "
    "Grok Bot exposes machineId to Task children."
)
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--expect-host",
        action="store_true",
        help="Exit 2 with HARD_BLOCKER text when not workstation-bound (default behavior).",
    )
    parser.add_argument(
        "--json-only",
        action="store_true",
        help="Print JSON only (no HARD_BLOCKER line on stderr).",
    )
    args = parser.parse_args(argv)
    host = socket.gethostname()
    bound = is_host_bound()
    payload = require_host_bound()
    payload["platform_gap"] = (
        "Task Shell lacks machineId until Grok Bot platform change (#6051)"
    )
    payload["parent_required"] = not bound and not bool(os.environ.get(ALLOW_ENV))
    payload["issue"] = "#6051"
    if bound:
        payload["advice"] = (
            "Host is workstation-bound; OK for FreeToken/local-agency probes on this Shell. "
            "Task children still lack machineId — keep workstation writers on parent Shell (#6051)."
        )
    else:
        payload["advice"] = binding_advice(hostname=host)
    print(json.dumps(payload, indent=2, sort_keys=True))
    if bound:
        return 0
    if not args.json_only:
        print(PLATFORM_GAP, file=sys.stderr)
        print(binding_advice(hostname=host), file=sys.stderr)
    return 2
if __name__ == "__main__":
    raise SystemExit(main())
