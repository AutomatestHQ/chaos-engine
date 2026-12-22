#!/usr/bin/env python3
"""Fail on undefined names and duplicate top-level defs. Stdlib symtable only."""

from __future__ import annotations

import builtins
import re
import sys
import symtable
from pathlib import Path

ROOTS = ("harness", "installer", "scripts", "addons")
_BUILTINS = set(dir(builtins)) | {
    "__file__", "__name__", "__doc__", "__package__", "__annotations__", "__class__",
}
# Same-file duplicates that predate this gate and sit in other streams.
_KNOWN_DUPLICATES = {
    "installer/bootstrap_parts:detect_install_hosts",
    "installer/bootstrap.py:detect_install_hosts",
    "installer/install_parts:repair_component",
    "installer/install_parts:parser",
    "installer/install_parts:reconcile_doctor_overall_status",
    "scripts/ci/validate_chaos_engine_readme.py:_skipped_packaged_python",
    "harness/hooks/guard_parts:_LazyPattern",
    "harness/hooks/guard_parts:_post_tool_activity",
    "harness/hooks/guard_parts:_run_event",
    "harness/runtime/dependencies_parts:provision_generation_runtimes",
}
_FUTURE_LINE = re.compile(r"^from __future__ import (.+)$", re.M)

def _join_parts(files: list[Path]) -> str:
    """Concatenate *_parts modules for one symtable unit.

    Each part file may carry its own ``from __future__ import ...``. Python 3.14
    rejects those mid-file; keep one combined future import at the top.
    """
    features: list[str] = []
    seen: set[str] = set()
    bodies: list[str] = []
    for path in files:
        text = path.read_text(encoding="utf-8")
        for match in _FUTURE_LINE.finditer(text):
            for name in match.group(1).split(","):
                name = name.strip()
                if name and name not in seen:
                    seen.add(name)
                    features.append(name)
        bodies.append(_FUTURE_LINE.sub("", text))
    header = f"from __future__ import {', '.join(features)}\n" if features else ""
    return header + "\n".join(bodies)

def _units(root: Path) -> list[tuple[str, str]]:
    units: list[tuple[str, str]] = []
    for base in ROOTS:
        top = root / base
        if not top.is_dir():
            continue
        parts = [path for path in top.rglob("*_parts") if path.is_dir()]
        part_dirs = {path.resolve() for path in parts}
        for directory in sorted(parts):
            files = sorted(directory.glob("*.py"))
            if not files:
                continue
            source = _join_parts(files)
            units.append((directory.relative_to(root).as_posix(), source))
        for path in sorted(top.rglob("*.py")):
            if any(parent in part_dirs for parent in path.parents):
                continue
            units.append((path.relative_to(root).as_posix(), path.read_text(encoding="utf-8")))
    return units

def _defined(table: symtable.SymbolTable) -> set[str]:
    names = set()
    for symbol in table.get_symbols():
        if symbol.is_imported() or symbol.is_assigned() or symbol.is_parameter() or symbol.is_namespace():
            names.add(symbol.get_name())
    return names

def _duplicates(table: symtable.SymbolTable) -> list[str]:
    counts: dict[str, int] = {}
    for symbol in table.get_symbols():
        if symbol.is_namespace():
            counts[symbol.get_name()] = counts.get(symbol.get_name(), 0) + len(symbol.get_namespaces())
    return [name for name, count in sorted(counts.items()) if count > 1]

def _undefined(table: symtable.SymbolTable, bound: set[str]) -> list[str]:
    found: list[str] = []
    local = set(bound)
    local.update(_defined(table))

    def walk(current: symtable.SymbolTable, scope: set[str]) -> None:
        for symbol in current.get_symbols():
            name = symbol.get_name()
            if symbol.is_referenced() and name not in scope and name not in _BUILTINS:
                if symbol.is_global() or symbol.is_free():
                    found.append(name)
        for child in current.get_children():
            inner = set(scope)
            inner.update(_defined(child))
            walk(child, inner)

    walk(table, local)
    return sorted(set(found))

def findings(root: Path) -> list[str]:
    rows: list[str] = []
    for label, source in _units(root):
        try:
            table = symtable.symtable(source, label, "exec")
        except SyntaxError as error:
            rows.append(f"{label}: syntax: {error}")
            continue
        if "globals().update" in source or "eval(" in source:
            continue
        for name in _duplicates(table):
            key = f"{label}:{name}"
            if key in _KNOWN_DUPLICATES:
                continue
            rows.append(f"{label}: duplicate top-level def/class {name}")
        for name in _undefined(table, set()):
            if name.startswith("__"):
                continue
            rows.append(f"{label}: undefined {name}")
    return rows

def main() -> int:
    root = Path(__file__).resolve().parents[2]
    rows = findings(root)
    for row in rows:
        print(row, file=sys.stderr)
    print(f"{len(rows)} undefined-name findings")
    return 1 if rows else 0

if __name__ == "__main__":
    raise SystemExit(main())
