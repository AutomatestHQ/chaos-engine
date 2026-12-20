"""Compact worker contract for a scoped micro-worker. Stdlib only."""
from __future__ import annotations
from pathlib import Path
WORKER_ENTRY_MAX_BYTES = 900
_BODY = """ChaosEngine Worker Entry (scoped subagent)
Companions: caveman=ultra (Caveman ultra); ponytail=ultra (Ponytail ultra); radio-silence (radio silence = no mid-task narration). Speak only for architect confirm, a blocking owner decision, or the final report. Off: stop caveman, stop ponytail, verbose mode, stop radio silence, --without-caveman, --without-ponytail.
Brain: Graphify+MemPalace anchor = tool.py brain explain <symbol>; holds even without brain-map.md.
1. Edit ONLY files in the brief file scope. Read cited lines first.
2. Run the brief test command. Report the raw exit code.
3. Stop after 2 failed verification attempts and return the traceback.
4. Never write secrets, run destructive git, re-triage, or spawn subagents.
"""
def worker_entry_text(installed_root: Path | None = None) -> str:
    """Deterministic worker entry. Version is omitted when no resolver is present."""
    del installed_root
    text = _BODY
    if len(text.encode("utf-8")) > WORKER_ENTRY_MAX_BYTES:
        raise RuntimeError("worker entry exceeds WORKER_ENTRY_MAX_BYTES")
    return text
