"""Safe git argv: disable fsmonitor and skip untrusted hooks."""
from __future__ import annotations
SAFE_FLAGS = ("-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", "-c", "protocol.file.allow=never", "-c", "diff.external=")
def git_safe_argv(git: str, *args: str) -> list[str]:
    exe = str(git or "git")
    return [exe, *SAFE_FLAGS, *[str(a) for a in args]]
