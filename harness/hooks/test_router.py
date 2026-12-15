"""Advisory testing-skill router. Stdlib only. Never blocks and never exits 2."""

from __future__ import annotations

import json
import re
import sys

# At most two skills. First match wins. Boundaries avoid "united" and "bios".
_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("web-e2e-automation", re.compile(r"\b(?:playwright|selenium|e2e)\b", re.IGNORECASE)),
    ("api-integration-testing", re.compile(r"\b(?:openapi|graphql|grpc|asyncapi|api)\b", re.IGNORECASE)),
    ("mobile-testing", re.compile(r"\b(?:appium|android|ios)\b", re.IGNORECASE)),
    ("database-testing", re.compile(r"\b(?:sql|migrations?|db)\b", re.IGNORECASE)),
    ("unit-and-component-testing", re.compile(r"\b(?:unit|component)\b", re.IGNORECASE)),
    ("e2e-scenario-orchestration", re.compile(r"\b(?:multi-surface|journey|atdd)\b", re.IGNORECASE)),
)
_PROMPT_EVENTS = frozenset({
    "UserPromptSubmit",
    "userPromptSubmitted",
    "beforeSubmitPrompt",
    "user_prompt_submit",
})


def route_testing_skills(prompt: str, files: list[str] | tuple[str, ...] = ()) -> str:
    """Return one advisory line, or "" when the prompt is not about testing."""
    if isinstance(files, str):
        paths: tuple[str, ...] = (files,)
    else:
        paths = tuple(files or ())
    blob = "\n".join((prompt or "", *paths))
    names: list[str] = []
    for name, pattern in _RULES:
        if pattern.search(blob) and name not in names:
            names.append(name)
        if len(names) == 2:
            break
    if not names:
        return ""
    if len(names) == 1:
        return f"Load skills/test-engineering/references/{names[0]}.md"
    return (
        f"Load skills/test-engineering/references/{names[0]}.md "
        f"and skills/test-engineering/references/{names[1]}.md"
    )


def _prompt_text(payload: dict) -> str:
    prompt = payload.get("prompt") or payload.get("user_prompt") or payload.get("userPrompt") or ""
    if isinstance(prompt, dict):
        return str(prompt.get("text") or "")
    return str(prompt or "")


def _files(payload: dict) -> tuple[str, ...]:
    files = payload.get("files") or payload.get("touched_paths") or ()
    if isinstance(files, str):
        return (files,)
    if isinstance(files, (list, tuple)):
        return tuple(str(item) for item in files)
    return ()


def hook_main(raw: str) -> int:
    """UserPromptSubmit advisory. Always returns 0. Does not exit 2."""
    text = (raw or "").strip()
    if not text:
        return 0
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        return 0
    if not isinstance(payload, dict):
        return 0
    event = str(payload.get("hook_event_name") or payload.get("hookEventName") or "")
    if event not in _PROMPT_EVENTS:
        return 0
    hint = route_testing_skills(_prompt_text(payload), _files(payload))
    if hint:
        sys.stdout.write(json.dumps({"additionalContext": hint}) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(hook_main(sys.stdin.read() if sys.stdin is not None else ""))
