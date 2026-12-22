#!/usr/bin/env python3
"""Host-exclusive Aider .aider.conf.yml emitter and read validator."""
from __future__ import annotations
from pathlib import Path

AIDER_READ_FILES = (".chaos-engine/references/bot-entry.md", ".chaos-engine/skills/chaos-engine/SKILL.md")
AIDER_LINT_CMD = "python3 .chaos-engine/tool.py verify-turn --host aider"

def render_aider_conf(existing: str = "") -> str:
    out, skip = [], False
    for ln in existing.splitlines():
        s = ln.strip()
        if not s or s.startswith(("git-commit-verify:", "auto-lint:", "lint-cmd:")):
            continue
        if s.startswith("read:"):
            skip = True
            continue
        if skip and ln.startswith(("  -", "- ")):
            continue
        skip = False
        out.append(ln)
    out.extend(["read:", *[f"  - {p}" for p in AIDER_READ_FILES], "git-commit-verify: true", "auto-lint: true", f'lint-cmd: "{AIDER_LINT_CMD}"'])
    return "\n".join(out) + "\n"

def validate_read_entries(entries: list[str], root: Path) -> list[str]:
    return [f"aider read entry must be a file: {e}" for e in entries if (Path(root) / e).is_dir()]

def emit_aider_bundle(project: Path) -> list[str]:
    t = Path(project) / ".aider.conf.yml"
    t.write_text(render_aider_conf(t.read_text(encoding="utf-8") if t.is_file() else ""), encoding="utf-8")
    return [".aider.conf.yml"]
