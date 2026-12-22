"""Windows hook handoff. os.execv returns 0 in the parent and drops stdout."""
from __future__ import annotations
import subprocess
def run(argv: list[str], payload: bytes | None) -> int:
    completed = subprocess.run(  # nosec B603 - argv is the managed interpreter plus guard.py
        argv,
        input=payload,
        check=False,
    )
    return int(completed.returncode)
