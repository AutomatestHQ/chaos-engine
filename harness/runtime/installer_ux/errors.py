"""Installer failure reporting: [CODE] plus what, why, and a copy-paste fix.
Failure hides the traceback unless --verbose.
"""
from __future__ import annotations
import json
import os
import sys
import traceback
from pathlib import Path
class Failure(RuntimeError):
    """An installer failure with a bounded code, cause, why, and fix-next."""
    def __init__(
        self,
        code: str,
        what: str,
        why: str,
        fix_next: str,
        *,
        phase: str | None = None,
    ) -> None:
        super().__init__(f"[{code}] {what}")
        self.code = code
        self.what = what
        self.why = why
        self.fix_next = fix_next
        self.phase = phase
    def __str__(self) -> str:  # pragma: no cover - diagnostic rendering
        return f"[{self.code}] {self.what}"
def format_failure(
    failure: Failure | str | None = None,
    *args: str,
    what: str | None = None,
    why: str | None = None,
    fix: str | None = None,
    verbose: bool = False,
    include_traceback: bool = False,
    error: BaseException | None = None,
) -> str:
    """Render one failure: [CODE] what / why / fix-next.
    The traceback is omitted unless verbose is true.
    """
    if isinstance(failure, Failure):
        code = failure.code
        what_text = failure.what
        why_text = failure.why
        fix_text = failure.fix_next
        phase = failure.phase
    else:
        code = str(failure or "FAIL")
        what_text = what or (args[0] if args else "")
        why_text = why or ""
        fix_text = fix or ""
        phase = None
    lines = [
        f"[{code}] {what_text}",
        f"what: {what_text}",
        f"why: {why_text}",
        f"fix: {fix_text}",
    ]
    if phase:
        lines.insert(1, f"phase: {phase}")
    if verbose or include_traceback:
        lines.append("Traceback (most recent call last):")
        if error is not None:
            lines.append("".join(traceback.format_exception(type(error), error, error.__traceback__)).rstrip())
    return "\n".join(lines) + "\n"
def report_failure(
    failure: Failure,
    *,
    stream=None,
    verbose: bool = False,
    include_traceback: bool = False,
) -> int:
    """Print the failure to ``stream`` (stderr default) and return exit code 1.
    The traceback is hidden unless --verbose.
    """
    if stream is None:
        stream = sys.stderr
    stream.write(format_failure(failure, verbose=verbose, include_traceback=include_traceback))
    stream.flush()
    return 1
def exception_to_failure(error: BaseException, *, phase: str | None = None) -> Failure:
    """Convert a raised exception into a Failure with a bounded [CODE]."""
    code = getattr(error, "code", None)
    if not isinstance(code, str) or not code:
        code = "CE-INSTALL-FAILED"
    message = str(error)
    return Failure(
        code=code,
        what=message.split("\n", 1)[0] or "install failed",
        why=message,
        fix_next="Rerun the ChaosEngine install one-liner from self-install.md, then "
        "`python3 .chaos-engine/install.py doctor --project .`.",
        phase=phase,
    )
def failure_from_traceback(
    error: BaseException,
    *,
    phase: str | None = None,
    verbose: bool = False,
) -> tuple[str, str]:
    """Return (visible_text, traceback_text). Visible text excludes the traceback unless verbose."""
    visible = "".join(traceback.format_exception_only(type(error), error))
    tb_text = "".join(traceback.format_exception(type(error), error, error.__traceback__))
    if not verbose:
        tb_text = ""
    return visible, tb_text
def is_verbose(environ: dict[str, str] | None = None) -> bool:
    """True when --verbose / CHAOS_ENGINE_VERBOSE=1 is set."""
    env = os.environ if environ is None else environ
    return env.get("CHAOS_ENGINE_VERBOSE") == "1" or env.get("CHAOS_ENGINE_DEBUG") == "1"
