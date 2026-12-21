#!/usr/bin/env python3
"""Fail when a skill, memory topic, or AGENTS.md link names a missing references/ path."""

from __future__ import annotations

import re
import sys
from pathlib import Path

_LINK = re.compile(r"\[[^\]\n]*\]\(([^)\n]+)\)")

def _root_from(argv: list[str]) -> Path:
    if argv:
        return Path(argv[0]).resolve()
    return Path(__file__).resolve().parents[2]

def _sources(root: Path) -> list[Path]:
    found: list[Path] = []
    agents = root / "AGENTS.md"
    if agents.is_file():
        found.append(agents)
    for base in (root / "skills", root / "harness" / "skills", root / ".memory"):
        if base.is_dir():
            found.extend(path for path in base.rglob("*.md") if path.is_file())
    memory = root / "memory-v2"
    if memory.is_dir():
        found.extend(
            path
            for path in memory.rglob("*.md")
            if path.is_file() and "topics" in path.parts
        )
    return list(dict.fromkeys(found))

def _reference_target(raw: str) -> str:
    target = raw.strip().strip("<>")
    if not target:
        return ""
    target = target.split()[0]
    target = target.split("#", 1)[0].split("?", 1)[0]
    if not target or "://" in target:
        return ""
    parts = [part for part in target.replace("\\", "/").split("/") if part not in {"", "."}]
    if "references" not in parts or parts[-1] == "references":
        return ""
    return target

def _candidates(root: Path, source: Path, target: str) -> list[Path]:
    norm = target.replace("\\", "/")
    if norm.startswith("./"):
        norm = norm[2:]
    found = [source.parent / target, root / norm, root / "harness" / norm]
    for prefix in (".chaos-engine/", "chaos-engine/"):
        if norm.startswith(prefix):
            stripped = norm[len(prefix) :]
            found.append(root / stripped)
            found.append(root / "harness" / stripped)
    marker = "references/"
    index = norm.find(marker)
    if index >= 0:
        tail = norm[index:]
        current = source.parent
        for _ in range(8):
            found.append(current / tail)
            if current == root:
                break
            parent = current.parent
            if parent == current:
                break
            current = parent
    return found

def _is_file(path: Path) -> bool:
    try:
        return path.is_file()
    except OSError:
        return False

def dangling_references(root: Path) -> list[str]:
    rows: list[str] = []
    for source in _sources(root):
        try:
            text = source.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for match in _LINK.finditer(text):
            target = _reference_target(match.group(1))
            if not target:
                continue
            if any(_is_file(path) for path in _candidates(root, source, target)):
                continue
            try:
                relative = source.relative_to(root)
            except ValueError:
                relative = source
            rows.append(f"{relative}: {target}")
    return rows

def main(argv: list[str] | None = None) -> int:
    root = _root_from(list(sys.argv[1:] if argv is None else argv))
    rows = dangling_references(root)
    if not rows:
        return 0
    print("\n".join(rows), file=sys.stderr)
    return 1

if __name__ == "__main__":
    raise SystemExit(main())
