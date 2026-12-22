#!/usr/bin/env python3
"""Fail when a marked design-skills inventory row has no notice.

A row is marked when its Use cell contains ``adapted`` or ``re-expressed``,
or its Licence cell contains Apache-2.0 or CC-BY. Each marked row needs a
section in ``addons/design-skills/NOTICE.md`` or ``THIRD_PARTY_NOTICES.md``
that carries the upstream URL and a copyright holder. The inventory table is
parsed by its columns. A missing table or a row with the wrong column count
is a parse error.
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from pathlib import Path

INVENTORY = Path("addons/design-skills/INVENTORY.md")
NOTICE_FILES = (
    Path("addons/design-skills/NOTICE.md"),
    Path("THIRD_PARTY_NOTICES.md"),
)
HEADER = ("upstream", "commit", "licence", "use", "cards")
USE_MARK = re.compile(r"\b(?:adapted|re-expressed)\b", re.IGNORECASE)
LICENCE_MARK = re.compile(r"apache-2\.0|cc-by|cc\s+by", re.IGNORECASE)
LINK = re.compile(r"\[([^\]]+)\]\((https://github\.com/[^)\s]+)\)")
GH_REPO_URL = re.compile(r"https://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)")
COPYRIGHT_LINE = re.compile(
    r"^\s*[-*]*\s*Copyright(?:\s*/\s*credit)?\b(?:\s*\(c\))?(?:\s+\d{4}(?:\s*-\s*\d{4})?)?\s*[:\s]\s*\S+",
    re.IGNORECASE,
)

@dataclass(frozen=True)
class InventoryRow:
    """One inventory table row."""

    name: str
    url: str
    licence: str
    use: str

    @property
    def marked(self) -> bool:
        """True when this row must have a notice."""
        return bool(USE_MARK.search(self.use) or LICENCE_MARK.search(self.licence))

class InventoryParseError(ValueError):
    """The inventory markdown table could not be read."""

def _cells(line: str) -> list[str]:
    return [part.strip() for part in line.strip().strip("|").split("|")]

def _is_separator(cells: list[str]) -> bool:
    return all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells)

def parse_inventory(text: str) -> list[InventoryRow]:
    """Return inventory rows. Raise when the table is missing or malformed."""
    rows: list[InventoryRow] = []
    in_table = False
    saw_header = False
    width = len(HEADER)
    for line_number, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped.startswith("|"):
            if in_table and stripped:
                in_table = False
            continue
        cells = _cells(stripped)
        if not in_table:
            lowered = tuple(cell.lower() for cell in cells)
            if lowered == HEADER:
                in_table = True
                saw_header = True
                width = len(cells)
            continue
        if len(cells) != width:
            raise InventoryParseError(
                f"{INVENTORY}:{line_number}: expected {width} columns, found {len(cells)}"
            )
        if _is_separator(cells):
            continue
        match = LINK.search(cells[0])
        if match is None:
            raise InventoryParseError(
                f"{INVENTORY}:{line_number}: upstream cell has no GitHub link"
            )
        rows.append(
            InventoryRow(
                name=match.group(1),
                url=match.group(2).rstrip("/"),
                licence=cells[2],
                use=cells[3],
            )
        )
    if not saw_header:
        raise InventoryParseError(f"{INVENTORY}: no Upstream/Commit/Licence/Use/Cards table")
    return rows

def _sections(text: str) -> list[str]:
    sections: list[str] = []
    current: list[str] = []
    for line in text.splitlines():
        if line.startswith("## ") and current:
            sections.append("\n".join(current))
            current = [line]
        else:
            current.append(line)
    if current:
        sections.append("\n".join(current))
    return sections

def _section_has_notice(section: str, url: str) -> bool:
    if url not in section:
        return False
    return any(COPYRIGHT_LINE.match(line) for line in section.splitlines())

def notice_gaps(root: Path) -> list[str]:
    """Return ledger defects. Raise InventoryParseError on a bad table."""
    inventory_path = root / INVENTORY
    if not inventory_path.is_file():
        raise InventoryParseError(f"{INVENTORY} is missing")
    rows = parse_inventory(inventory_path.read_text(encoding="utf-8"))
    sections: list[str] = []
    for relative in NOTICE_FILES:
        path = root / relative
        if path.is_file():
            sections.extend(_sections(path.read_text(encoding="utf-8")))
    gaps: list[str] = []
    for row in rows:
        if not row.marked:
            continue
        if any(_section_has_notice(section, row.url) for section in sections):
            continue
        gaps.append(
            f"{row.name} has no notice row carrying {row.url} and a copyright holder"
        )
    notices = root / "THIRD_PARTY_NOTICES.md"
    if notices.is_file():
        seen: set[str] = set()
        for match in GH_REPO_URL.finditer(notices.read_text(encoding="utf-8")):
            slug = f"{match.group(1)}/{match.group(2).removesuffix('.git')}".lower()
            if slug in seen:
                gaps.append(f"dup: https://github.com/{slug}")
            else:
                seen.add(slug)
    return gaps

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").strip().splitlines()[0])
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    args = parser.parse_args(argv)
    try:
        gaps = notice_gaps(args.root)
    except InventoryParseError as exc:
        print(f"notice ledger: parse error: {exc}", file=sys.stderr)
        return 1
    for gap in gaps:
        print(f"notice ledger: {gap}", file=sys.stderr)
    if gaps:
        return 1
    print("notice ledger: marked inventory rows have URL and copyright holder")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
