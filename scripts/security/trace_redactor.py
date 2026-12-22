"""Symmetric failure-trace redaction when hide_inputs is set."""
from __future__ import annotations

REDACTED = "[redacted]"

def redact_failure(exc: BaseException, *, hide_inputs: bool, hide_outputs: bool, partial: str = "") -> dict[str, str]:
    hide = hide_inputs or hide_outputs
    if hide_inputs:
        hide = True
    return {
        "args": REDACTED if hide_inputs else repr(getattr(exc, "args", ())),
        "repr": REDACTED if hide_inputs else repr(exc),
        "partial": REDACTED if hide_inputs else partial,
        "outputs": REDACTED if hide_outputs else partial,
        "hidden": "1" if hide else "0",
    }
