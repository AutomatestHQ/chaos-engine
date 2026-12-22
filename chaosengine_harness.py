"""Console entry forwarding to ``installer.cli``."""
from __future__ import annotations

import importlib.util
from pathlib import Path

def _load_cli():
    try:
        from installer import cli as mod
        return mod
    except ImportError:
        here = Path(__file__).resolve().parent
        p = next((c for c in (here / "installer" / "cli.py", here / "cli.py") if c.is_file()), here / "cli.py")
        spec = importlib.util.spec_from_file_location("installer.cli", p)
        if spec is None or spec.loader is None:
            raise
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

_CLI = _load_cli()
INSTALL_COMMANDS = _CLI.INSTALL_COMMANDS
DEFAULT_REPOSITORY = _CLI.DEFAULT_REPOSITORY
target_for = _CLI.target_for
bootstrap_args = _CLI.bootstrap_args
discover_python = _CLI.discover_python
main = _CLI.main

if __name__ == "__main__":
    raise SystemExit(main())
