"""Vague-request requirements lint. The harness records an assumption. It does not pick a product default."""
from __future__ import annotations
import re
import sys
from pathlib import Path
_WORD_LIMIT = 25
_UNIT = re.compile(
    r"(?i)\b\d+(?:\.\d+)?\s*(?:ms|s|sec|secs|seconds|min|minutes|h|hours|kb|mb|gb|%|px|loc)\b"
)
_COMPARATOR = re.compile(
    r"(?i)(?:>=|<=|==|!=|(?<![\w=])>(?![=])|(?<![\w=])<(?![=]))\s*[-+]?\d|"
    r"\b(?:at least|at most|no more than|no fewer than|under|over|less than|greater than|more than)\s+[-+]?\d"
)
_EXAMPLE = re.compile(
    r"(?i)(?:`[^`\n]+`\s*(?:then\s*)?(?:=|shows|returns|equals)\b)|"
    r"(?:shows|returns|equals)\s+`[^`\n]+`|"
    r"(?:shows|returns|equals)\s+[-+]?\d|"
    r"\d[^\n]{0,48}\b(?:shows|returns|equals)\b"
)
_NAMED_TEST = re.compile(r"(?i)\btest_[A-Za-z0-9_]+\b|\bpytest\b|\bunittest\b")
_COMMAND = re.compile(r"`[^`\n]*\b(?:pytest|python3?|npm|mvn|cargo|go)\b[^`\n]*`")
_PATH = re.compile(
    r"(?:(?:\./|\.\./|/)(?:[\w.-]+/)*[\w.-]+\.\w+|(?:[\w.-]+/)+[\w.-]+\.\w+"
    r"|\b[\w.-]+\.(?:py|js|ts|java|go|md|json|yml|yaml)\b)"
)
_MANUAL = re.compile(r"(?i)\(manual:\s*[^)]+\)")
_SOURCE = re.compile(r"(?im)^source request:\s*(.+?)\s*$")
_MODE = re.compile(r"(?im)^mode:\s*(interactive|headless)\s*$")
_AC = re.compile(r"(?im)^AC-(\d+):\s*(.*)$")
_ASSUMPTION = re.compile(r"(?im)^A-\d+:\s*\S")
def has_acceptance_signal(text: str) -> bool:
    """Number with a unit or comparator, example input/output, named test, command, or file path."""
    body = text or ""
    return any(
        pattern.search(body)
        for pattern in (_UNIT, _COMPARATOR, _EXAMPLE, _NAMED_TEST, _COMMAND, _PATH)
    )
def is_vague(request: str) -> bool:
    """Short text with no acceptance signal. ``build me a calculator`` is vague."""
    text = (request or "").strip()
    words = text.split()
    if not words or len(words) >= _WORD_LIMIT:
        return False
    return not has_acceptance_signal(text)
def is_measurable(text: str) -> bool:
    """Example input/output, a number with a unit or comparator, a command, a named test, or ``(manual:)``."""
    body = text or ""
    if _MANUAL.search(body):
        return True
    return any(pattern.search(body) for pattern in (_UNIT, _COMPARATOR, _EXAMPLE, _NAMED_TEST, _COMMAND))
def acceptance_criteria(text: str) -> list[dict]:
    found = []
    for match in _AC.finditer(text or ""):
        body = match.group(2).strip()
        found.append({
            "id": f"AC-{match.group(1)}",
            "text": body,
            "manual": _MANUAL.search(body) is not None,
        })
    return found
def _mode(text: str) -> str:
    match = _MODE.search(text or "")
    if match is None:
        return "interactive"
    return match.group(1).casefold()
def lint_requirements(text: str) -> list[str]:
    """Fail on a missing source request, zero criteria, a non-measurable criterion, or empty headless assumptions."""
    body = text or ""
    findings: list[str] = []
    source = _SOURCE.search(body)
    quoted = source.group(1).strip().strip("\"'").strip() if source else ""
    if not quoted:
        findings.append("source request is missing")
    criteria = acceptance_criteria(body)
    if not criteria:
        findings.append("zero acceptance criteria")
    for item in criteria:
        if not is_measurable(item["text"]):
            findings.append(f"{item['id']} is not measurable")
    if _mode(body) == "headless" and _ASSUMPTION.search(body) is None:
        findings.append("headless assumptions are empty")
    return findings
def record_assumption(choice: str, reason: str, alternative: str) -> str:
    """Record the caller's choice. No product default is filled in."""
    return f"A-1: {choice} — because {reason}; alternative: {alternative}"
def blocking_question(request: str, *, headless: bool = False, env: dict | None = None) -> str | None:
    """Headless never returns a question. Interactive may name one proposed default."""
    directory = str(Path(__file__).resolve().parent)
    if directory not in sys.path:
        sys.path.insert(0, directory)
    import headless_review
    if headless or headless_review.is_headless(env):
        return None
    if not is_vague(request):
        return None
    return "Which acceptance check should the first run prove? Proposed default: record an assumption and continue."
def entry_blocks_on_question(request: str, *, headless: bool = False, env: dict | None = None) -> bool:
    """Headless entry does not wait for an answer."""
    return blocking_question(request, headless=headless, env=env) is not None
def final_answer(mode: str, assumptions: str, summary: str) -> str:
    """Headless lists assumptions before the summary."""
    if str(mode or "").casefold() == "headless":
        return f"## Assumptions\n{assumptions.strip()}\n\n## Summary\n{summary.strip()}\n"
    return f"## Summary\n{summary.strip()}\n"
def pre_done_findings(obs: dict) -> list[str]:
    """A vague task needs REQUIREMENTS.md, and each acceptance criterion needs a linked test."""
    if not isinstance(obs, dict) or "source_request" not in obs:
        return []
    if not is_vague(str(obs.get("source_request") or "")):
        return []
    text = obs.get("requirements_text")
    if text is None and obs.get("requirements_path"):
        try:
            text = Path(str(obs["requirements_path"])).read_text(encoding="utf-8")
        except OSError:
            text = ""
    if not str(text or "").strip():
        return ["vague task is missing REQUIREMENTS.md"]
    body = str(text)
    findings = list(lint_requirements(body))
    request = str(obs.get("source_request") or "").strip()
    source = _SOURCE.search(body)
    quoted = source.group(1).strip().strip("\"'").strip() if source else ""
    if request and quoted != request:
        findings.append("source request is not the verbatim task")
    tests = str(obs.get("tests_text") or "")
    linked = obs.get("linked_tests") if isinstance(obs.get("linked_tests"), list) else []
    for item in acceptance_criteria(body):
        if item["manual"]:
            continue
        if _criterion_linked(item["id"], tests, linked):
            continue
        findings.append(f"{item['id']} has no linked test")
    return findings
def _criterion_linked(criterion_id: str, tests: str, linked: list) -> bool:
    """``AC-1`` does not match ``AC-10`` or ``AC-11``."""
    pattern = re.compile(rf"(?<![\w-]){re.escape(criterion_id)}(?!\d)")
    if pattern.search(tests):
        return True
    return any(pattern.search(str(item)) for item in linked)
