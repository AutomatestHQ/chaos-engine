"""Prompt-cache-aware analyzer cost model, sorted-keys-v1 attestor, and SARIF notice emitter."""

import hashlib
import hmac
import json
import math


def _validate_nonneg_int(name, value):
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be a non-negative int")


def _validate_nonneg_number(name, value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        raise ValueError(f"{name} must be a non-negative finite number")


def _validate_unit_ratio(name, value):
    _validate_nonneg_number(name, value)
    if value > 1.0:
        raise ValueError(f"{name} must be within [0.0, 1.0]")


def estimate_cache_aware_analyzer_cost(
    turns,
    prefix_tokens,
    delta_tokens,
    out_tokens,
    rate_in_per_m=3.0,
    rate_out_per_m=15.0,
    cache_discount=0.10,
    compaction_ratio=0.10,
):
    """Estimate modeled cold vs prompt-cache/compaction-warm analyzer USD spend."""
    _validate_nonneg_int("turns", turns)
    _validate_nonneg_number("prefix_tokens", prefix_tokens)
    _validate_nonneg_number("delta_tokens", delta_tokens)
    _validate_nonneg_number("out_tokens", out_tokens)
    _validate_nonneg_number("rate_in_per_m", rate_in_per_m)
    _validate_nonneg_number("rate_out_per_m", rate_out_per_m)
    _validate_unit_ratio("cache_discount", cache_discount)
    _validate_unit_ratio("compaction_ratio", compaction_ratio)

    if turns == 0:
        return {"basis": "modeled", "cold_usd": 0.0, "warm_usd": 0.0, "output_usd": 0.0}

    cold = turns * (prefix_tokens + delta_tokens) * rate_in_per_m / 1e6
    warm = (
        prefix_tokens
        + delta_tokens
        + (turns - 1)
        * (prefix_tokens * cache_discount + delta_tokens * (1.0 - compaction_ratio))
    ) * rate_in_per_m / 1e6
    output = turns * out_tokens * rate_out_per_m / 1e6
    return {
        "basis": "modeled",
        "cold_usd": round(cold + output, 6),
        "warm_usd": round(warm + output, 6),
        "output_usd": round(output, 6),
    }


def attest_and_verify_manifest(
    entries,
    secret_key,
    expected_digest=None,
    pinned_key_id=None,
    trusted_pins=(),
):
    """Compute/verify a sorted-keys-v1 HMAC-SHA256 digest with separate pin verification."""
    if not isinstance(secret_key, str) or not secret_key:
        raise ValueError("secret_key must be a non-empty str")
    if isinstance(trusted_pins, (str, bytes, bytearray)):
        raise ValueError("trusted_pins must be a collection of key IDs, not str/bytes")

    canonical = json.dumps(
        entries,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    sig = hmac.new(secret_key.encode("utf-8"), canonical, hashlib.sha256).hexdigest()

    if expected_digest is None:
        ok = True
    elif not isinstance(expected_digest, str):
        ok = False
    else:
        ok = hmac.compare_digest(sig.encode("ascii"), expected_digest.encode("utf-8"))

    authenticated = bool(
        expected_digest is not None
        and isinstance(pinned_key_id, str)
        and pinned_key_id
        and pinned_key_id in trusted_pins
        and ok
    )
    return {
        "scheme": "sorted-keys-v1",
        "digest": sig,
        "integrity_ok": ok,
        "authenticated_pinned": authenticated,
    }


def build_sarif_completeness_notice(walks):
    """Emit RELEASE-SHIELD-INCOMPLETE SARIF 2.1.0 warning results for truncated walks."""
    return [
        {"ruleId": "RELEASE-SHIELD-INCOMPLETE", "level": "warning", "message": {"text": w}}
        for w in walks
    ]
