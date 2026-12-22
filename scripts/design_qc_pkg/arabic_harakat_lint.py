"""Fail when markup splits an Arabic base letter from its combining harakat."""
from __future__ import annotations
import re
from pathlib import Path

BASE = re.compile(r"[\u0621-\u064A\u0671-\u06D3]")
MARK = re.compile(r"[\u064B-\u065F\u0670]")
SPLIT = re.compile(
    r"([\u0621-\u064A\u0671-\u06D3])(?:</[^>]+>|<[^>]+>|\{|\}|#|\*|`)+([\u064B-\u065F\u0670])"
)

def lint_text(text: str) -> list[str]:
    return [m.group(0) for m in SPLIT.finditer(text)]

def lint_path(path: Path) -> list[str]:
    return lint_text(Path(path).read_text(encoding="utf-8"))
