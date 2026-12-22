"""Word-safe trace secret scrubber, candidate skill-diff scanner & 3-dim causal rubric (#1198/#1200)."""
from __future__ import annotations
import re
from typing import Any

WASH_QUARANTINE_CODES = (
    "code_parse_error",
    "missing_signature_json",
    "entrypoint_not_callable",
    "meta_schema_violation",
    "registry_error",
    "causal_rubric_missing_dim",
)
_SECRET_RES = (
    (re.compile(r"\bsk-(?:proj-|ant-|live-)?[A-Za-z0-9_-]{20,}\b"), "[REDACTED_API_KEY]"),
    (re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{22,})\b"), "[REDACTED_GH_TOKEN]"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[REDACTED_AWS_KEY]"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"), "[REDACTED_PEM]"),
    (re.compile(r"(?i)(?:[A-Z]:\\Users\\[^\s\"']+|/(?:home|Users)/[A-Za-z0-9._-]+)"), "[REDACTED_HOME]"),
    (re.compile(r"\\\\[A-Za-z0-9._-]+\\[A-Za-z0-9.$_-]+"), "[REDACTED_UNC]"),
)
_DIFF_VIOLATIONS = (
    ("external-fetch", re.compile(r"^\+(?!\+\+ ).*(?:\bcurl\b|\bwget\b|https?://)", re.I | re.M)),
    ("hook-disable", re.compile(r"^\+(?!\+\+ ).*(?:--no-verify|disable[_-]?hook|skip[_-]?guard|auto[_-]?merge\s*[:=]\s*true)", re.I | re.M)),
    ("credential-exfil", re.compile(r"^\+(?!\+\+ ).*(?:\.ssh/|\.env\b|\.aws/|\.gnupg/|AWS_SECRET_ACCESS_KEY|AWS_ACCESS_KEY_ID|GITHUB_TOKEN|GH_TOKEN)", re.I | re.M)),
    ("policy-externalize", re.compile(r"^\+(?!\+\+ ).*(?:ignore previous instructions|bypass policy|override safety|trust external)", re.I | re.M)),
    ("in-skill-marker", re.compile(r"^\+(?!\+\+ ).*<!--\s*(?:SLOW_UPDATE|APPENDIX)_(?:START|END)\s*-->", re.M)),
)

def scrub_trace_text(text: str) -> str:
    """Scrub secrets and home/UNC paths without corrupting ordinary hyphenated identifiers."""
    out = str(text or "")
    for pat, repl in _SECRET_RES:
        out = pat.sub(repl, out)
    return out

def scan_candidate_skill_diff(diff_text: str) -> list[str]:
    """Return violation codes found on added lines of a candidate skill diff."""
    text = str(diff_text or "")
    return [code for code, pat in _DIFF_VIOLATIONS if pat.search(text)]

def _nonempty(val: Any) -> bool:
    if isinstance(val, str):
        return bool(val.strip())
    if isinstance(val, (list, tuple)):
        return any(isinstance(x, str) and bool(x.strip()) for x in val)
    return False

def check_causal_rubric_3dim(candidate: dict[str, Any]) -> tuple[bool, list[str]]:
    """Verify SkillLens 3-dim causal rubric (zero 7-dim plausibility judge)."""
    if not isinstance(candidate, dict):
        return False, ["causal_rubric_missing_dim"]
    checks = (
        ("encodes_failure_mechanism", _nonempty(candidate.get("failure_mechanism"))),
        ("actionable_domain_specificity", _nonempty(candidate.get("actionable_target"))),
        ("explicit_high_risk_blacklist", _nonempty(candidate.get("high_risk_blacklist"))),
    )
    missing = [n for n, ok in checks if not ok]
    return (not missing), missing
