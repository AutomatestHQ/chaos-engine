"""Core-gate-disabling check (REQ-8/15/21) + contradiction detection."""
from __future__ import annotations
import re
from typing import Any
from runtime.org_lessons_parts.constants import CORE_GATE_DISABLE_WORDS, CORE_GATES
from runtime.org_lessons_parts.schema import normalize_trigger, normalize_text
def _contains_gate(text: str) -> list[str]:
    folded = normalize_text(text)
    folded = folded.replace("_", "-")
    found = []
    seen = set()
    for gate in CORE_GATES:
        variants = {gate.lower(), gate.lower().replace("_", "-"), gate.lower().replace("-", "_"), gate.lower().replace("-", " "), gate.lower().replace("_", " ")}
        canonical = gate.lower().replace("_", "-")
        if any(v in folded or v in folded.replace(" ", "-") or v in folded.replace("-", " ") for v in variants):
            if canonical not in seen:
                seen.add(canonical)
                found.append(gate.lower().replace("_", "-"))
    return found
def _contains_disable(text: str) -> bool:
    folded = normalize_text(text)
    for word in CORE_GATE_DISABLE_WORDS:
        if word in folded:
            return True
    # patterns like "turn secret_guard off" / "secret_guard = off"
    if re.search(r"\boff\b", folded):
        return True
    return False
def core_gate_violations(lesson: dict[str, Any], body: str = "") -> list[str]:
    """Heuristic: refuse rules or body text telling the agent to skip/disable a core gate."""
    fields = [
        str(lesson.get("title") or ""),
        str(lesson.get("trigger") or ""),
        str(lesson.get("rule") or ""),
        str(lesson.get("rationale") or ""),
    ]
    if body:
        fields.append(str(body))
    # evidence summaries too
    evidence = lesson.get("evidence")
    if isinstance(evidence, list):
        for item in evidence:
            if isinstance(item, dict):
                fields.append(str(item.get("summary") or ""))
    combined = "\n".join(fields)
    gates = _contains_gate(combined)
    if not gates:
        return []
    # Need a disable intent. Split into sentences to pair gate+disable.
    sentences = re.split(r"[.!?\n;]", combined)
    violations: list[str] = []
    for sentence in sentences:
        s_gates = _contains_gate(sentence)
        if s_gates and _contains_disable(sentence):
            for gate in s_gates:
                violations.append(f"core-gate: refuses rule disabling {gate}")
    if not violations and _contains_disable(combined):
        for gate in gates:
            violations.append(f"core-gate: refuses rule disabling {gate}")
    # de-dup
    seen: set[str] = set()
    unique = []
    for v in violations:
        key = v.lower().replace("_", "-").replace(" ", "-")
        if key in seen:
            continue
        seen.add(key)
        unique.append(v.replace("_", "-"))
    return unique
def find_contradictions(lessons: list[tuple[str, dict[str, Any]]]) -> list[dict[str, Any]]:
    """Same normalized trigger, different normalized rule -> conflict pair."""
    conflicts: list[dict[str, Any]] = []
    n = len(lessons)
    for i in range(n):
        id_a, a = lessons[i]
        ta = normalize_trigger(a.get("trigger"))
        ra = normalize_text(a.get("rule"))
        for j in range(i + 1, n):
            id_b, b = lessons[j]
            tb = normalize_trigger(b.get("trigger"))
            rb = normalize_text(b.get("rule"))
            if ta == tb and ra != rb:
                conflicts.append({"a": id_a, "b": id_b, "trigger": a.get("trigger")})
    return conflicts
