#!/usr/bin/env python3
"""Inline runtime/ce_ui.py into bootstrap.py between the generated markers."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_HARNESS = ROOT / "harness"
if _HARNESS.is_dir() and str(_HARNESS) not in sys.path:
    sys.path.insert(0, str(_HARNESS))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from runtime.repo_layout import ensure_import_path, installer_entry, installer_root, runtime_root  # noqa: E402
ensure_import_path(ROOT)
SOURCE = runtime_root(ROOT) / "ce_ui.py"
HIDPI_SOURCE = runtime_root(ROOT) / "ce_ui_hidpi.py"
TARGET = installer_entry(ROOT, "bootstrap.py")
PART0 = installer_root(ROOT) / "bootstrap_parts" / "00.py"
START = "# >>> generated: ce_ui\n"
END = "# <<< generated: ce_ui\n"

def payload_text(source: Path | None = None) -> str:
    text = (source or SOURCE).read_text(encoding="utf-8")
    if text.startswith("#!"):
        text = text.split("\n", 1)[1]
    if not text.endswith("\n"):
        text += "\n"
    return text

def splice(bootstrap: str, payload: str) -> str:
    if START not in bootstrap or END not in bootstrap:
        raise SystemExit("bootstrap.py is missing the ce_ui markers")
    start = bootstrap.index(START)
    end = bootstrap.index(END)
    if end < start:
        raise SystemExit("ce_ui markers are out of order")
    return bootstrap[:start] + START + payload + END + bootstrap[end + len(END) :]

def _targets(target: Path | None) -> tuple[Path, ...]:
    if target is not None:
        return (target,)
    return (TARGET, PART0) if PART0.is_file() else (TARGET,)

def matches(target: Path | None = None, source: Path | None = None) -> bool:
    if target is None:
        if not HIDPI_SOURCE.is_file():
            return False
        try:
            compile(HIDPI_SOURCE.read_text(encoding="utf-8"), str(HIDPI_SOURCE), "exec")
        except SyntaxError:
            return False
    payload = payload_text(source)
    for item in _targets(target):
        original = item.read_text(encoding="utf-8")
        if splice(original, payload) != original:
            return False
    return True

def rewrite(target: Path | None = None, source: Path | None = None) -> bool:
    payload = payload_text(source)
    changed = False
    for item in _targets(target):
        original = item.read_text(encoding="utf-8")
        updated = splice(original, payload)
        if updated != original:
            item.write_text(updated, encoding="utf-8")
            changed = True
    return changed

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="exit 1 when the inline copy differs")
    args = parser.parse_args(argv)
    if args.check:
        if not matches():
            print("ce_ui inline drift: run python3 scripts/ci/sync_ce_ui.py", file=sys.stderr)
            return 1
        return 0
    print("updated" if rewrite() else "unchanged")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
