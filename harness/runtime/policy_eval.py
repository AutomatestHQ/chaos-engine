"""Cedar-style default-deny permit/forbid evaluator with residual mode."""
from __future__ import annotations
from dataclasses import dataclass
from enum import Enum

class Decision(str, Enum):
    ALLOW = "ALLOW"
    DENY = "DENY"
    RESIDUAL = "RESIDUAL"

@dataclass(frozen=True)
class AuthzResult:
    decision: Decision
    reasons: tuple[str, ...] = ()
    unknown_attributes: tuple[str, ...] = ()

def _match(rule: dict, principal, action, resource, context) -> bool | None:
    for key, expected in (rule.get("when") or {}).items():
        bag = {"principal": principal, "action": action, "resource": resource, "context": context}
        cur = bag
        missing = False
        for part in key.split("."):
            if not isinstance(cur, dict) or part not in cur or cur[part] is None:
                missing = True
                break
            cur = cur[part]
        if missing:
            return None
        if cur != expected:
            return False
    return True

def evaluate(principal, action, resource, context, policy_set: list[dict]) -> AuthzResult:
    forbids, permits = [], []
    for rule in policy_set:
        hit = _match(rule, principal, action, resource, context)
        if hit is True and rule.get("effect") == "forbid":
            forbids.append(rule.get("id", "forbid"))
        elif hit is True and rule.get("effect") == "permit":
            permits.append(rule.get("id", "permit"))
    if forbids:
        return AuthzResult(Decision.DENY, tuple(sorted(forbids)))
    if permits:
        return AuthzResult(Decision.ALLOW, tuple(sorted(permits)))
    return AuthzResult(Decision.DENY, ("default-deny",))

def evaluate_partial(principal, action, resource, context, policy_set: list[dict]) -> AuthzResult:
    unknown: list[str] = []
    for rule in policy_set:
        hit = _match(rule, principal, action, resource, context)
        if hit is None:
            unknown.extend(sorted((rule.get("when") or {})))
    if unknown:
        decided = evaluate(principal, action, resource or {}, context or {}, policy_set)
        if decided.decision is Decision.DENY and decided.reasons != ("default-deny",):
            return decided
        return AuthzResult(Decision.RESIDUAL, ("reverify",), tuple(sorted(set(unknown))))
    return evaluate(principal, action, resource, context, policy_set)

def validate_schema(rows: list[dict]) -> list[tuple[str, str]]:
    errors = []
    for row in rows:
        if "id" not in row:
            errors.append((str(row.get("id", "")), "missing id"))
        if row.get("effect") not in {"permit", "forbid"}:
            errors.append((str(row.get("id", "")), "bad effect"))
    return sorted(errors)
