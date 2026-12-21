"""Safe git argv: disable fsmonitor and skip untrusted hooks."""
from __future__ import annotations
SAFE_FLAGS = ("-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", "-c", "protocol.file.allow=never")
_DIFF_COMMANDS = frozenset({"diff", "show", "log"})
def git_safe_argv(git: str, *args: str) -> list[str]:
    exe = str(git or "git")
    rest = [str(a) for a in args]
    index = 0
    while index < len(rest) and rest[index] in {"-C", "-c"} and index + 1 < len(rest):
        index += 2
    if index < len(rest) and rest[index] in _DIFF_COMMANDS and "--no-ext-diff" not in rest:
        rest = rest[: index + 1] + ["--no-ext-diff"] + rest[index + 1 :]
    return [exe, *SAFE_FLAGS, *rest]
