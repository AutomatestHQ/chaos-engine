"""Owner stop: end the session, or cite an open follow-up instead of rescheduling it."""
from __future__ import annotations
import re
_END_SESSION = re.compile(
    r"(?i)(?:"
    r"\bend(?:s|ing)? (?:the|this) session\b"
    r"|\bstop the session\b"
    r"|\bsession is over\b"
    r"|\bdo not continue\b"
    r"|\bdon't continue\b"
    r"|\bstop now\b"
    r"|\bwe(?:'re| are) done\b"
    r")"
)
_BARE_STOP = re.compile(r"(?i)^\s*stop[.!]?\s*$")
_NEGATED = re.compile(r"(?i)\b(?:do not|don't|never)\s+(?:stop|end|halt)\b")
_SENTENCE_BREAK = re.compile(r"[.!?\n]+")
def _latest(instructions: object) -> str:
    rows = [instructions] if isinstance(instructions, str) else list(instructions or [])
    latest = ""
    for item in rows:
        text = " ".join(str(item).split())
        if text:
            latest = text
    return latest
def _sentences(text: str) -> list[str]:
    return [part.strip() for part in _SENTENCE_BREAK.split(text) if part.strip()]
def _ends_session(text: str) -> bool:
    """A stop sentence ends the session. Negation applies only in that sentence."""
    if not text:
        return False
    for sentence in _sentences(text):
        if _NEGATED.search(sentence):
            continue
        if _BARE_STOP.match(sentence) or _END_SESSION.search(sentence):
            return True
    return False
def _issue_number(value: object) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    text = str(value).strip().lstrip("#")
    if text.isdigit() and int(text) > 0:
        return int(text)
    return None
def _open_follow_up(row: dict) -> bool:
    if row.get("follow_up_open") is False:
        return False
    return _issue_number(row.get("follow_up_issue")) is not None
def _cite(issues: list[int]) -> dict:
    detail = "open follow-up " + ", ".join(f"#{number}" for number in issues)
    result: dict = {"action": "cite", "detail": detail}
    if issues:
        result["issue"] = issues[0]
    return result
def next_step(instructions: object, criteria: object = None, nudge: str = "") -> dict:
    """Return stop, a follow-up citation, or one implementation step.

    A completion nudge after a stop cites an open follow-up and still
    stops, with no branch. Negation applies only inside its own sentence.
    """
    rows = [item for item in list(criteria or []) if isinstance(item, dict)]
    blocked = [row for row in rows if _open_follow_up(row)]
    issues = [
        number
        for number in (_issue_number(row.get("follow_up_issue")) for row in blocked)
        if number is not None
    ]
    if _ends_session(_latest(instructions)):
        if issues and str(nudge or "").strip():
            cited = _cite(issues)
            cited["action"] = "stop"
            return cited
        return {"action": "stop", "detail": "stop"}
    if blocked and str(nudge or "").strip():
        return _cite(issues)
    free = [row for row in rows if row not in blocked]
    if not free:
        if issues:
            return _cite(issues)
        return {"action": "hold", "detail": "nothing to schedule"}
    chosen = free[0]
    result = {
        "action": "implement",
        "criterion": str(chosen.get("id") or ""),
        "branch": str(chosen.get("branch") or ""),
        "detail": "implement " + str(chosen.get("id") or ""),
    }
    if issues:
        result["issue"] = issues[0]
        result["detail"] = "open follow-up " + ", ".join(f"#{number}" for number in issues)
    return result
