#!/usr/bin/env python3
"""Check that a non-Latin string is inside a font cmap.

fontTools is optional. When it is missing, or the font file is missing, the
process exits 2 and prints unverified. A file that merely exists is not
covered. Cmap coverage does not prove shaping or bidi order.
"""

from __future__ import annotations

import argparse
import json
import sys
import unicodedata
from pathlib import Path

NOTE = "cmap coverage does not prove shaping or bidi order"

def _non_latin(text: str) -> bool:
    for char in text:
        code = ord(char)
        if code < 128:
            continue
        name = unicodedata.name(char, "")
        if name.startswith("LATIN"):
            continue
        return True
    return False

def _emit(status: str, **details: object) -> None:
    print(json.dumps({"status": status, "note": NOTE, **details}, sort_keys=True))

def cmap_of(font: Path) -> set[int] | None:
    """Return cmap codepoints, or None when the check cannot run."""
    if not font.is_file():
        _emit("unverified", reason="font file is missing")
        return None
    try:
        from fontTools.ttLib import TTFont
    except ImportError:
        _emit("unverified", reason="fontTools is not installed")
        return None
    try:
        face = TTFont(str(font))
        try:
            table = face.getBestCmap() or {}
        finally:
            close = getattr(face, "close", None)
            if close:
                close()
    except Exception as error:  # noqa: BLE001 - unreadable font is unverified, not a pass.
        _emit("unverified", reason=str(error).splitlines()[0][:200])
        return None
    return {int(code) for code in table}

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--font", required=True)
    parser.add_argument("--text", required=True)
    args = parser.parse_args(argv)
    if not _non_latin(args.text):
        _emit("pass", reason="latin-only string")
        return 0
    covered = cmap_of(Path(args.font))
    if covered is None:
        return 2
    missing = sorted({ord(char) for char in args.text if ord(char) not in covered})
    if missing:
        _emit("fail", uncovered=len(missing))
        return 1
    _emit("pass", reason="cmap covers the string")
    return 0

if __name__ == "__main__":
    sys.exit(main())
