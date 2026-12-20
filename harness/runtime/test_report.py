"""Print the executed-tests summary. Parsing stays in the recorder."""

from __future__ import annotations

from pathlib import Path
import sys

def _ce_load_module(module_name: str, path, *, cache: bool = False, check_mtime: bool = False):
    try:
        from hooks import _part_loader
    except ImportError:
        _r = str(Path(__file__).resolve().parents[1])
        if _r not in sys.path:
            sys.path.insert(0, _r)
        from hooks import _part_loader
    return _part_loader.load_module(module_name, path, cache=cache, check_mtime=check_mtime)



def _recorder():
    path = Path(__file__).resolve().parents[1] / "hooks" / "test_run_recorder.py"
    module = _ce_load_module("ce_test_report_recorder", path)
    return module


def main(arguments: list[str]) -> int:
    task = arguments[0] if arguments else "default"
    print(_recorder().render_session_report(task), end="")
    return 0
