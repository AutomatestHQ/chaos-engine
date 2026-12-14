"""CLI wrapper exposing delegation receipt commands through tool.py (#859)."""

from __future__ import annotations

import sys
from pathlib import Path


def _delegation_gate_path(installed_root: Path | None) -> Path | None:
    if installed_root is not None:
        base = Path(installed_root)
        for cand in (base / "hooks" / "delegation_gate.py", base / "harness" / "hooks" / "delegation_gate.py"):
            if cand.is_file():
                return cand
    here = Path(__file__).resolve()
    for parent in here.parents:
        for cand in (parent / "hooks" / "delegation_gate.py", parent / "harness" / "hooks" / "delegation_gate.py"):
            if cand.is_file():
                return cand
    return None


def main(arguments: list[str] | None = None, installed_root: Path | None = None) -> int:
    """Delegate ``tool.py delegation ...`` to hooks/delegation_gate.py via _loader."""
    args = list(sys.argv[1:] if arguments is None else arguments)
    if args and args[0] in {"--help", "-h", "help"}:
        print("usage: tool.py delegation {record|outcome|qualify|lint-brief|mode} [args...]")
        return 0
    gate_path = _delegation_gate_path(installed_root)
    if gate_path is None:
        print("delegation_gate.py missing from installed core", file=sys.stderr)
        return 1
    try:
        from runtime._loader import load_module
    except ImportError:
        harness_root = str(Path(__file__).resolve().parents[1])
        if harness_root not in sys.path:
            sys.path.insert(0, harness_root)
        from hooks._part_loader import load_module
    gate = load_module("_chaos_engine_delegation_gate_cli", gate_path)
    return int(gate.main(args))


if __name__ == "__main__":
    raise SystemExit(main())
