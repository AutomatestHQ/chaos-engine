#!/usr/bin/env python3
"""Deterministic bot paste for hosts without hooks (Grok Bot and OpenBot)."""
from __future__ import annotations
import sys
BLOCK = """ChaosEngine bot entry (host-adapter v1)
Load first: <python> .chaos-engine/tool.py entry
Then retrieve with --store mempalace and --store graphify before file reads.
Mechanical gates:
- tool.py delete-check PATHS before any delete.
- tool.py pre-done REPORT.md and tool.py pre-done --gate OBS.json.
- tool.py ethics-check, tool.py dod, tool.py resume.
- tool.py run --timeout 300 -- CMD wraps commands (no stdin, PGID kill, liveness); tool.py agents status checks stalls.
- tool.py entry --bot-paste prints this block; tool.py verify-turn --fixture FILE reports PASS or FAIL.
Working rules:
- Small vertical slice. Default mode: single. Opt-in "orchestrator mode" / tool.py entry --full --orchestrated -> references/work-github-playbook.md#orchestrator-parallel-implementation-protocol. At most 3 local PDCA loops.
- Never weaken a test to reach green. Never force-push, send, or pay without owner approval.
- backup dir = push. No auto-merge. Use gh pr merge --merge.
- Learning Session after every final delivery, then tool.py maintain.
Identity truth and principles stay in .chaos-engine/identity.md.
The canonical router is skills/chaos-engine/SKILL.md.
"""
def main(arguments: list[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if arguments is None else arguments)
    if arguments and arguments[0] in {"-h", "--help"}:
        print("usage: tool.py entry --bot-paste")
        return 0
    if arguments:
        print("entry --bot-paste: unexpected argument", file=sys.stderr)
        return 2
    sys.stdout.write(BLOCK)
    return 0
if __name__ == "__main__":
    raise SystemExit(main())
