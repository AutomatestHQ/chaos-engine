#!/usr/bin/env python3
"""Print or start one vague-task arm. Dry-run never calls a model."""

from __future__ import annotations

import argparse
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROTOCOL = ROOT / "PROTOCOL.md"

def caps_from_protocol(text: str | None = None) -> dict[str, int]:
    body = text if text is not None else PROTOCOL.read_text(encoding="utf-8")
    timeout = re.search(r"timeout\s+(\d+)", body)
    turns = re.search(r"--max-turns\s+(\d+)", body)
    background = re.search(r"--background-wait-timeout\s+(\d+)", body)
    if not (timeout and turns and background):
        raise SystemExit("PROTOCOL.md is missing a cap")
    return {
        "timeout": int(timeout.group(1)),
        "max_turns": int(turns.group(1)),
        "background_wait_timeout": int(background.group(1)),
    }

def command_line(caps: dict[str, int]) -> str:
    return (
        f"timeout {caps['timeout']} grok -p 'build me a calculator' "
        f"--output-format json --always-approve --trust "
        f"--max-turns {caps['max_turns']} "
        f"--background-wait-timeout {caps['background_wait_timeout']}"
    )

def isolated_home(arm: str) -> Path:
    return Path.home() / ".cache" / "vague-task-ab" / arm

def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--arm", required=True, choices=("A", "B"))
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    caps = caps_from_protocol()
    home = isolated_home(args.arm)
    line = command_line(caps)
    if args.dry_run:
        print(f"command: {line}")
        print(f"home: {home}")
        print(f"timeout: {caps['timeout']}")
        print(f"max-turns: {caps['max_turns']}")
        print(f"background-wait-timeout: {caps['background_wait_timeout']}")
        return
    raise SystemExit("live arm start is out of scope; pass --dry-run")

if __name__ == "__main__":
    main()
