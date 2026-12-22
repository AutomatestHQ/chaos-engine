"""Minimal memory-save template and dry-run. Neither path writes a store."""
from __future__ import annotations
import json
import sys
_TYPES = frozenset({"project", "feature", "decision", "gotcha", "question"})
TEMPLATE = '{"type":"decision","title":"session note","body":"record one fact"}\n'
def template_text() -> str:
    return TEMPLATE
def validate_payload(text: str) -> list[str]:
    try:
        payload = json.loads(text or "")
    except json.JSONDecodeError:
        return ["memory save dry-run: stdin is not a JSON object"]
    if not isinstance(payload, dict):
        return ["memory save dry-run: stdin is not a JSON object"]
    findings = []
    kind = payload.get("type")
    title = payload.get("title")
    body = payload.get("body")
    if kind not in _TYPES:
        findings.append("memory save dry-run: type must be project, feature, decision, gotcha, or question")
    if not isinstance(title, str) or not title.strip():
        findings.append("memory save dry-run: title is required")
    if not isinstance(body, str) or not body.strip():
        findings.append("memory save dry-run: body is required")
    return findings
def intercept(arguments: list[str], stdin: str | None = None) -> tuple[int, str, str] | None:
    """Handle ``save --template`` and ``save --dry-run --stdin``. None lets the external CLI run."""
    if not arguments or arguments[0] != "save":
        return None
    flags = set(arguments[1:])
    if "--template" in flags:
        return 0, template_text(), ""
    if "--dry-run" in flags and "--stdin" in flags:
        payload = stdin if stdin is not None else sys.stdin.read()
        findings = validate_payload(payload)
        if findings:
            return 2, "", "\n".join(findings) + "\n"
        return 0, payload, ""
    return None
