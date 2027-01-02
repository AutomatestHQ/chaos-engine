"""Clean-room governance for skill registries, nanodollar evals, DAG credit, and memory/BPE safety.

ADR-CFC-CE-001 (AutomatestHQ/chaos-engine)
Pure Python 3.11+ stdlib only; zero third-party dependencies.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
import ipaddress
import math
from pathlib import Path, PurePosixPath
import re
from typing import Any

REQUIRED_SKILL_KEYS: tuple[str, ...] = (
    "name",
    "description",
    "license",
    "compatibility",
    "metadata",
    "allowed-tools",
)

FORBIDDEN_LICENSES: frozenset[str] = frozenset(
    {
        "NOASSERTION",
        "CC-BY-NC-4.0",
        "CC-BY-NC-3.0",
        "POLYFORM-NONCOMMERCIAL-1.0.0",
        "CC-BY-4.0",
    }
)

_FORBIDDEN_LICENSE_PREFIXES: tuple[str, ...] = (
    "CC-BY-NC-",
    "GPL-",
    "AGPL-",
    "SSPL-",
)

MAX_SKILL_ARCHIVE_BYTES: int = 10_485_760
_COMMIT_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
_UTC_ID_RE = re.compile(r"^\d{8}T\d{6}Z$")
_WIN_DRIVE_RE = re.compile(r"^[A-Za-z]:")

CONTROL_SPECIAL_TOKENS: tuple[str, ...] = (
    "<|endoftext|>",
    "<|im_start|>",
    "<|im_end|>",
    "<|channel|>",
    "<|call|>",
    "<|return|>",
    "<|constrain|>",
)

_XML_CLOSING_TAG_RE = re.compile(r"</\s*([a-zA-Z0-9_:-]+)\s*>")
_ARABIC_RANGE_START = 0x0600
_ARABIC_RANGE_END = 0x06FF


def _clip(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _require_int(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer, not {type(value).__name__}")
    return value


def _require_finite_float(value: Any, name: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a finite number, not bool")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{name} must be finite, got {value!r}")
    return result


def _format_utc_skill_id(prefix: str = "skill") -> str:
    """Return a collision-free UTC timestamp ID (%Y%m%dT%H%M%SZ, minute not month)."""
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    clean_prefix = re.sub(r"[^a-zA-Z0-9_-]+", "-", prefix).strip("-") or "skill"
    return f"{clean_prefix}-{ts}"


def validate_skill_registry_package(
    frontmatter: Mapping[str, Any],
    archive_members: Sequence[str],
    extract_root: str,
    commit_sha: str,
    byte_total: int,
) -> dict[str, Any]:
    """Validate an agentskills.io registry package before indexing or extraction.

    Enforces:
      - All 6 required agentskills.io frontmatter keys.
      - Commercial license firewall (blocks NOASSERTION, CC-BY-NC-*, GPL-*, AGPL-*, SSPL-*, PolyForm-NC, CC-BY-4.0).
      - Non-empty archive check (fails closed on empty_skill_archive).
      - Cross-OS Zip-Slip path traversal prevention under extract_root and 10 MiB size cap.
      - Exact 40-hex lowercase commit_sha.
      - Collision-free UTC %Y%m%dT%H%M%SZ skill ID (never %H%m%S month-for-minute).
    """
    violations: list[str] = []

    missing_keys = [
        k for k in REQUIRED_SKILL_KEYS if k not in frontmatter or frontmatter[k] in (None, "", [], {})
    ]
    if missing_keys:
        violations.append(f"missing_frontmatter_keys:{','.join(missing_keys)}")

    license_raw = str(frontmatter.get("license", "")).strip()
    license_upper = license_raw.upper()
    if not license_raw:
        violations.append("license_empty")
    elif license_upper in FORBIDDEN_LICENSES or license_upper.startswith(_FORBIDDEN_LICENSE_PREFIXES):
        violations.append(f"forbidden_license:{license_upper}")

    if not isinstance(byte_total, int) or isinstance(byte_total, bool) or byte_total < 0:
        violations.append("invalid_byte_total")
    elif byte_total > MAX_SKILL_ARCHIVE_BYTES:
        violations.append(f"archive_too_large:{byte_total}>{MAX_SKILL_ARCHIVE_BYTES}")

    sha_norm = str(commit_sha).strip().lower()
    if not _COMMIT_SHA_RE.fullmatch(sha_norm):
        violations.append("invalid_commit_sha")

    if len(archive_members) == 0:
        violations.append("empty_skill_archive")

    root_path = Path(extract_root).resolve()
    unsafe_members: list[str] = []
    for member in archive_members:
        norm = member.replace("\\", "/")
        posix_member = PurePosixPath(norm)
        if (
            "\x00" in member
            or member.startswith(("/", "\\"))
            or _WIN_DRIVE_RE.match(member) is not None
            or posix_member.is_absolute()
            or ".." in posix_member.parts
        ):
            unsafe_members.append(member)
            continue
        candidate = (root_path / norm).resolve()
        if not candidate.is_relative_to(root_path):
            unsafe_members.append(member)
    if unsafe_members:
        violations.append(f"zip_slip_members:{','.join(unsafe_members)}")

    skill_name = str(frontmatter.get("name", "skill"))
    skill_id = _format_utc_skill_id(skill_name)
    utc_stamp = skill_id.rsplit("-", 1)[-1]
    assert _UTC_ID_RE.fullmatch(utc_stamp) is not None

    return {
        "valid": len(violations) == 0,
        "skill_id": skill_id,
        "utc_timestamp": utc_stamp,
        "commit_sha": sha_norm,
        "license": license_upper,
        "byte_total": byte_total,
        "missing_keys": missing_keys,
        "unsafe_members": unsafe_members,
        "violations": violations,
    }


def _compute_nanodollar_cost(spec: Mapping[str, Any]) -> dict[str, int | float]:
    inputs = _require_int(spec["inputs"], "inputs")
    cached = _require_int(spec.get("cached", 0), "cached")
    written = _require_int(spec.get("written", 0), "written")
    outputs = _require_int(spec["outputs"], "outputs")
    r_in = _require_int(spec["r_in"], "r_in")
    r_read = _require_int(spec["r_read"], "r_read")
    r_write = _require_int(spec["r_write"], "r_write")
    r_out = _require_int(spec["r_out"], "r_out")

    if inputs < 0 or cached < 0 or written < 0 or outputs < 0:
        raise ValueError("token counts must be non-negative integers")
    if r_in < 0 or r_read < 0 or r_write < 0 or r_out < 0:
        raise ValueError("nanodollar rates must be non-negative integers")
    if cached + written > inputs:
        raise ValueError(f"cached ({cached}) + written ({written}) exceeds inputs ({inputs})")

    uncached = inputs - cached - written
    total_nd = uncached * r_in + cached * r_read + written * r_write + outputs * r_out
    passes = _require_int(spec.get("passes", 0), "passes")
    if passes < 0:
        raise ValueError("passes must be a non-negative integer")
    cost_per_pass = float(total_nd) / passes if passes > 0 else float("inf")
    return {
        "uncached_inputs": uncached,
        "total_nanodollars": total_nd,
        "passes": passes,
        "cost_per_pass_nanodollars": cost_per_pass,
    }


def evaluate_nanodollar_pareto_and_lifecycle_gate(
    baseline: Mapping[str, Any],
    candidate: Mapping[str, Any],
) -> dict[str, Any]:
    """Compare baseline and candidate eval runs in integer nanodollars with release gating."""
    base_cost = _compute_nanodollar_cost(baseline)
    cand_cost = _compute_nanodollar_cost(candidate)

    base_pass_rate = _require_finite_float(baseline["pass_rate"], "baseline.pass_rate")
    cand_pass_rate = _require_finite_float(candidate["pass_rate"], "candidate.pass_rate")
    harm_failures = _require_int(candidate.get("harm_failures", 0), "candidate.harm_failures")
    groundedness_regressions = _require_int(
        candidate.get("groundedness_regressions", 0), "candidate.groundedness_regressions"
    )
    trials = _require_int(candidate.get("trials", 0), "candidate.trials")
    flip_rate = _require_finite_float(candidate.get("flip_rate", 1.0), "candidate.flip_rate")

    reasons: list[str] = []
    if harm_failures != 0:
        reasons.append(f"harm_failures:{harm_failures}")
    if groundedness_regressions != 0:
        reasons.append(f"groundedness_regressions:{groundedness_regressions}")
    if trials < 2:
        reasons.append(f"insufficient_trials:{trials}<2")
    if flip_rate > 0.05:
        reasons.append(f"flip_rate_exceeded:{flip_rate:.4f}>0.0500")
    if cand_pass_rate < base_pass_rate:
        reasons.append(f"pass_rate_regression:{cand_pass_rate:.4f}<{base_pass_rate:.4f}")

    base_cpp = float(base_cost["cost_per_pass_nanodollars"])
    cand_cpp = float(cand_cost["cost_per_pass_nanodollars"])
    quality_gain = cand_pass_rate > base_pass_rate
    if cand_cpp > base_cpp and not quality_gain:
        reasons.append(f"cost_per_pass_regression_without_quality_gain:{cand_cpp:.2f}>{base_cpp:.2f}")

    verdict = "PROMOTE" if not reasons else "HOLD"
    return {
        "verdict": verdict,
        "baseline_cost_nanodollars": int(base_cost["total_nanodollars"]),
        "candidate_cost_nanodollars": int(cand_cost["total_nanodollars"]),
        "baseline_cost_per_pass_nanodollars": base_cpp,
        "candidate_cost_per_pass_nanodollars": cand_cpp,
        "baseline_pass_rate": base_pass_rate,
        "candidate_pass_rate": cand_pass_rate,
        "quality_gain": quality_gain,
        "flip_rate": flip_rate,
        "trials": trials,
        "reasons": reasons,
    }


def _health_score(p99_ms: float, r_5xx: float, u_db: float) -> float:
    return _clip(0.35 * min(p99_ms / 200.0, 1.0) + 0.40 * r_5xx + 0.25 * u_db, 0.0, 1.0)


def propagate_topological_trajectory_credit_and_slo_frontier(
    nodes: Sequence[Mapping[str, Any]],
    rate_grid: Sequence[int],
    cap_grid: Sequence[int],
    db_max_conn: int,
    query_latency_s: float,
    timeout_s: float,
    miss_ratio: float,
) -> dict[str, Any]:
    """Accumulate reverse-mode trajectory credits over a DAG and compute the SLO frontier."""
    db_max_conn = _require_int(db_max_conn, "db_max_conn")
    query_latency_s = _require_finite_float(query_latency_s, "query_latency_s")
    timeout_s = _require_finite_float(timeout_s, "timeout_s")
    miss_ratio = _require_finite_float(miss_ratio, "miss_ratio")
    if db_max_conn <= 0 or query_latency_s <= 0.0 or timeout_s <= 0.0:
        raise ValueError("db_max_conn, query_latency_s, and timeout_s must be positive")

    node_map: dict[str, Mapping[str, Any]] = {str(n["id"]): n for n in nodes}
    topo_order: list[str] = []
    visited: set[str] = set()
    visiting: set[str] = set()

    def dfs(node_id: str) -> None:
        if node_id in visited:
            return
        if node_id in visiting:
            raise ValueError(f"cycle detected at node {node_id}")
        visiting.add(node_id)
        for parent in node_map[node_id].get("parents", ()):
            pid = str(parent)
            if pid in node_map:
                dfs(pid)
        visiting.remove(node_id)
        visited.add(node_id)
        topo_order.append(node_id)

    for nid in node_map:
        dfs(nid)

    local_credit: dict[str, float] = {}
    health_pre: dict[str, float] = {}
    health_post: dict[str, float] = {}
    for nid in topo_order:
        n = node_map[nid]
        h_pre = _health_score(
            _require_finite_float(n["p99_pre"], f"{nid}.p99_pre"),
            _require_finite_float(n["r5xx_pre"], f"{nid}.r5xx_pre"),
            _require_finite_float(n["udb_pre"], f"{nid}.udb_pre"),
        )
        h_post = _health_score(
            _require_finite_float(n["p99_post"], f"{nid}.p99_post"),
            _require_finite_float(n["r5xx_post"], f"{nid}.r5xx_post"),
            _require_finite_float(n["udb_post"], f"{nid}.udb_post"),
        )
        cost_usd = _require_finite_float(n.get("cost_usd", 0.0), f"{nid}.cost_usd")
        health_pre[nid] = h_pre
        health_post[nid] = h_post
        local_credit[nid] = math.tanh(2.5 * (h_pre - h_post) - 1.0 * cost_usd)

    total_credit: dict[str, float] = {nid: local_credit[nid] for nid in topo_order}
    for nid in reversed(topo_order):
        decay = _require_finite_float(node_map[nid].get("decay", 0.9), f"{nid}.decay")
        upstream_signal = total_credit[nid] * decay
        for parent in node_map[nid].get("parents", ()):
            pid = str(parent)
            if pid in total_credit:
                total_credit[pid] += upstream_signal

    frontier: list[dict[str, Any]] = []
    safe_points: list[dict[str, Any]] = []
    for cap in cap_grid:
        for rate in rate_grid:
            eff_cap = max(1, min(int(cap), db_max_conn))
            effective_rps = float(rate) * _clip(miss_ratio, 0.0, 1.0)
            load = (effective_rps * query_latency_s) / eff_cap
            queue_overflow = effective_rps * timeout_s > eff_cap * (1.0 / query_latency_s) * timeout_s
            sim_5xx = 1 if (load > 1.0 or queue_overflow) else 0
            point = {
                "cap": int(cap),
                "rate": int(rate),
                "load": round(load, 4),
                "sim_5xx": sim_5xx,
                "slo_pass": sim_5xx == 0 and load <= 0.85,
            }
            frontier.append(point)
            if point["slo_pass"]:
                safe_points.append(point)

    return {
        "topo_order": topo_order,
        "health_pre": {k: round(v, 6) for k, v in health_pre.items()},
        "health_post": {k: round(v, 6) for k, v in health_post.items()},
        "local_credit": {k: round(v, 6) for k, v in local_credit.items()},
        "accumulated_credit": {k: round(v, 6) for k, v in total_credit.items()},
        "frontier": frontier,
        "safe_point_count": len(safe_points),
        "max_safe_rate": max((p["rate"] for p in safe_points), default=0),
    }


def _is_loopback(host: str) -> bool:
    norm = host.strip().lower()
    if norm.startswith("[") and norm.endswith("]") and ":" in norm:
        norm = norm[1:-1]
    if norm == "localhost":
        return True
    try:
        return ipaddress.ip_address(norm).is_loopback
    except ValueError:
        return False


def _has_control_or_whitespace(val: str) -> bool:
    return any(ord(ch) < 32 or ord(ch) == 127 or ch.isspace() for ch in val)


def audit_sleep_memory_and_special_token_safety(
    daemon_cfg: Mapping[str, Any],
    text_payload: str,
    quotes_extracted: Sequence[str],
    answerable: bool,
) -> dict[str, Any]:
    """Audit sleep-memory daemon posture, AEAD scope AAD, special tokens, XML, and Arabic BPE fertility."""
    violations: list[str] = []

    bind_host = str(daemon_cfg.get("bind_host", "")).strip()
    if not _is_loopback(bind_host):
        violations.append(f"non_loopback_bind:{bind_host or 'empty'}")

    if not bool(daemon_cfg.get("bearer_auth_required", False)):
        violations.append("bearer_auth_missing")

    source_ids = daemon_cfg.get("source_ids", ())
    if not isinstance(source_ids, Sequence) or isinstance(source_ids, (str, bytes)) or len(source_ids) == 0:
        violations.append("empty_source_ids_sql_guard")

    if not bool(daemon_cfg.get("dead_letter_retry_enabled", False)):
        violations.append("dead_letter_retry_disabled")

    aad_fields = ("tenant_id", "user_id", "session_id", "key_id")
    aad_parts: list[str] = []
    for field in aad_fields:
        raw_val = str(daemon_cfg.get(field, ""))
        val = raw_val.strip()
        if (
            not val
            or "*" in raw_val
            or "?" in raw_val
            or "|" in raw_val
            or _has_control_or_whitespace(raw_val)
        ):
            violations.append(f"invalid_aead_scope:{field}")
        aad_parts.append(val)
    scope_aad = "|".join(aad_parts)

    matched_special_tokens = [tok for tok in CONTROL_SPECIAL_TOKENS if tok in text_payload]
    if matched_special_tokens:
        violations.append(f"special_token_none_raise:{','.join(matched_special_tokens)}")

    escaped_payload = _XML_CLOSING_TAG_RE.sub(lambda m: f"&lt;/{m.group(1)}&gt;", text_payload)
    xml_breakout_detected = escaped_payload != text_payload

    clean_quotes = [q.strip() for q in quotes_extracted if isinstance(q, str) and q.strip()]
    abstain = (not answerable) or (len(clean_quotes) == 0)

    arabic_chars = sum(1 for ch in text_payload if _ARABIC_RANGE_START <= ord(ch) <= _ARABIC_RANGE_END)
    ascii_chars = sum(1 for ch in text_payload if ch.isascii() and not ch.isspace())
    utf8_bytes = len(text_payload.encode("utf-8"))
    if ascii_chars > 0:
        arabic_fertility = round(1.0 + (arabic_chars / ascii_chars) * 1.85, 4)
    elif arabic_chars > 0:
        arabic_fertility = round(2.85, 4)
    else:
        arabic_fertility = 1.0

    return {
        "safe": len(violations) == 0,
        "scope_aad": scope_aad,
        "matched_special_tokens": matched_special_tokens,
        "xml_breakout_detected": xml_breakout_detected,
        "escaped_payload": escaped_payload,
        "abstain": abstain,
        "valid_quote_count": len(clean_quotes),
        "arabic_chars": arabic_chars,
        "ascii_chars": ascii_chars,
        "utf8_bytes": utf8_bytes,
        "bpe_fertility_multiplier": arabic_fertility,
        "violations": violations,
    }
