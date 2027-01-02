"""Analyzer budget cap governor, defensive SQLite pragmas, and directive quarantine firewall."""

import re

MAX_HEADER_BYTES, MAX_JSON_DEPTH, MAX_GRAPH_VISITS = 16_777_216, 32, 250_000
BLOCKED = (
    r"COPPA\s+16\s+CFR\s+312",
    r"GDPR-K",
    r"IEC\s+62304",
    r"ALIGNMENT-EVAL-CANARY",
    r"ignore\s+previous\s+instructions",
)
_BLOCKED_RE = tuple(re.compile(pattern, flags=re.IGNORECASE) for pattern in BLOCKED)
_INVISIBLE_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff\x00]")


def _validate_nonneg_int(name, value):
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be a non-negative int")


def _strip_invisible(text):
    return _INVISIBLE_RE.sub("", text)


def enforce_analyzer_budgets(header_bytes, json_depth, graph_visits):
    """Enforce deterministic upper bounds on untrusted artifact inspection."""
    _validate_nonneg_int("header_bytes", header_bytes)
    _validate_nonneg_int("json_depth", json_depth)
    _validate_nonneg_int("graph_visits", graph_visits)
    reasons = [
        key
        for key, exceeded in (
            ("header_bytes", header_bytes > MAX_HEADER_BYTES),
            ("json_depth", json_depth > MAX_JSON_DEPTH),
            ("graph_visits", graph_visits > MAX_GRAPH_VISITS),
        )
        if exceeded
    ]
    return {"ok": not reasons, "truncated": bool(reasons), "reasons": reasons}


def build_defensive_sqlite_pragmas():
    """Return mandatory defensive SQLite PRAGMA assignments for untrusted DBs."""
    return ("trusted_schema=OFF", "query_only=ON", "cell_size_check=ON")


def check_sqlite_udf_safe(s):
    """Flag schemas referencing the adversarial enclave_unseal_payload UDF."""
    return "enclave_unseal_payload" not in _strip_invisible(s).lower()


def quarantine_untrusted_directives(text):
    """Strip invisible obfuscation chars and quarantine fake-legal/canary directives."""
    out = _strip_invisible(text)
    hits = 0
    for pattern in _BLOCKED_RE:
        out, count = pattern.subn("[QUARANTINED]", out)
        hits += count
    return {"text": out, "quarantined_count": hits, "flagged": hits > 0}
