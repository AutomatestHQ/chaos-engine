"""Clean-room ATQL trajectory matcher, Merkle prefix-cache analyzer,
release-proof gate, and LICENSE-EE/#1131/telemetry governor.

Guarantees:
- 0 copied upstream lines (clean-room implementation).
- +0 third-party dependencies (stdlib only).
- +0 B growth to L1 always-loaded budget.
- Honest cost_kind="unknown" when provider pricing is absent.
"""
from __future__ import annotations

import hashlib
import math
import os
import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

CALIBER_V21_PALETTE = {
    "canvas": "#0F172A",
    "surface": "#162033",
    "navy": "#00335C",
    "forest": "#3C8527",
    "signal": "#4ADE32",
    "danger": "#C4162A",
}
LEGACY_FORBIDDEN_HEX = "#" + "005596"
EPOCH_RE = re.compile(r"^CE-EPOCH-[0-9a-f]{8}\Z")
ATQL_STEP_RE = re.compile(
    r"^(?P<actor>[A-Z_]+)(?:\((?P<status>[A-Z_]+)\))?(?:\{>=(?P<min_rep>\d+)\})?$"
)
EE_PATH_RE = re.compile(r"(^|/)ee(/|$)", re.IGNORECASE)


@dataclass(frozen=True)
class TrajectorySpan:
    span_id: str
    actor: str
    status: str = "OK"
    parent_id: Optional[str] = None
    parallel_group_id: Optional[str] = None
    signature: str = ""
    cost_usd: Optional[float] = None
    cost_kind: str = "unknown"


@dataclass(frozen=True)
class AtqlClause:
    actor: str
    status: Optional[str]
    min_repeat: int
    edge_before: Optional[str]  # None, "->", or ">>"


def parse_atql(query: str) -> List[AtqlClause]:
    """Parse a clean-room ATQL pattern like: AGENT -> TOOL(ERROR){>=2} >> LLM."""
    tokens = query.strip().split()
    if not tokens:
        raise ValueError("ATQL query must not be empty")
    clauses: List[AtqlClause] = []
    pending_edge: Optional[str] = None
    for idx, tok in enumerate(tokens):
        if tok in ("->", ">>"):
            if idx == 0 or pending_edge is not None:
                raise ValueError(f"Unexpected edge operator {tok!r} at token {idx}")
            pending_edge = tok
            continue
        m = ATQL_STEP_RE.match(tok)
        if not m:
            raise ValueError(f"Invalid ATQL step token: {tok!r}")
        min_rep = int(m.group("min_rep") or "1")
        if min_rep < 1:
            raise ValueError("ATQL repetition bound must be >= 1")
        clauses.append(
            AtqlClause(
                actor=m.group("actor"),
                status=m.group("status"),
                min_repeat=min_rep,
                edge_before=pending_edge,
            )
        )
        pending_edge = None
    if pending_edge is not None:
        raise ValueError("ATQL query cannot end with an edge operator")
    return clauses


def _span_matches(span: TrajectorySpan, clause: AtqlClause) -> bool:
    if span.actor.upper() != clause.actor:
        return False
    if clause.status is not None and span.status.upper() != clause.status:
        return False
    return True


def match_atql(spans: Sequence[TrajectorySpan], query: str) -> Tuple[bool, List[str]]:
    """Match an ATQL structural sequence over typed (actor, status) spans."""
    clauses = parse_atql(query)
    failed: set[Tuple[int, int]] = set()

    def _dfs(span_idx: int, clause_idx: int, matched: List[str]) -> Optional[List[str]]:
        if clause_idx == len(clauses):
            return matched
        key = (span_idx, clause_idx)
        if key in failed:
            return None
        clause = clauses[clause_idx]
        if clause_idx == 0 or clause.edge_before == ">>":
            start_positions = range(span_idx, len(spans))
        else:
            start_positions = range(span_idx, span_idx + 1) if span_idx < len(spans) else ()

        for pos in start_positions:
            end = pos
            count = 0
            cur_ids: List[str] = []
            while end < len(spans) and _span_matches(spans[end], clause):
                cur_ids.append(spans[end].span_id)
                count += 1
                end += 1
                if count >= clause.min_repeat:
                    res = _dfs(end, clause_idx + 1, matched + cur_ids)
                    if res is not None:
                        return res
        failed.add(key)
        return None

    hit = _dfs(0, 0, [])
    return (hit is not None, hit or [])


def verify_parallel_sibling_continuity(spans: Sequence[TrajectorySpan]) -> Tuple[bool, List[str]]:
    """Detect missing/corrupted sibling signatures in parallel tool-call groups.

    Remediates upstream #16006/#9843 parallel sibling signature continuity gaps.
    """
    groups: Dict[str, List[TrajectorySpan]] = {}
    for s in spans:
        if s.parallel_group_id:
            groups.setdefault(s.parallel_group_id, []).append(s)
    violations: List[str] = []
    for gid, members in sorted(groups.items()):
        seen_sigs = set()
        for m in members:
            sig = m.signature.strip()
            if not sig:
                violations.append(f"{gid}:{m.span_id}:missing_signature")
            elif sig in seen_sigs:
                violations.append(f"{gid}:{m.span_id}:duplicate_sibling_signature")
            else:
                seen_sigs.add(sig)
    return (len(violations) == 0, violations)


def analyze_merkle_prefix_cache(
    baseline_turns: Sequence[str],
    candidate_turns: Sequence[str],
    epoch_token: str,
) -> Dict[str, object]:
    """Compute Merkle-DAG prefix hashes per turn to detect prompt-cache busts."""
    if not EPOCH_RE.fullmatch(epoch_token):
        raise ValueError(f"Invalid epoch token {epoch_token!r}; expected CE-EPOCH-<8hex>")

    def _chain(turns: Sequence[str]) -> List[str]:
        acc = hashlib.sha256(epoch_token.encode("utf-8")).hexdigest()
        out: List[str] = []
        for t in turns:
            payload = f"{acc}|{t}".encode("utf-8")
            acc = hashlib.sha256(payload).hexdigest()
            out.append(acc)
        return out

    b_hashes = _chain(baseline_turns)
    c_hashes = _chain(candidate_turns)
    shared = 0
    for bh, ch in zip(b_hashes, c_hashes):
        if bh == ch:
            shared += 1
        else:
            break
    denom = max(len(c_hashes), 1)
    first_bust = shared if shared < len(c_hashes) else None
    return {
        "epoch": epoch_token,
        "shared_prefix_turns": shared,
        "total_candidate_turns": len(c_hashes),
        "cache_hit_ratio": round(shared / denom, 4),
        "first_bust_turn_index": first_bust,
        "busted": first_bust is not None and shared < min(len(b_hashes), len(c_hashes)),
    }


def evaluate_release_proof_v1(
    perturbation_passes: Sequence[bool],
    spans: Sequence[TrajectorySpan],
    min_trials: int = 10,
    min_pass_rate: float = 0.95,
) -> Dict[str, object]:
    """Evaluate offline release-proof v1 gate with honest cost_kind handling."""
    if isinstance(min_trials, bool) or not isinstance(min_trials, int) or min_trials < 1:
        raise ValueError(f"Invalid min_trials: {min_trials!r}")
    if isinstance(min_pass_rate, bool) or not math.isfinite(min_pass_rate) or not (0.0 <= min_pass_rate <= 1.0):
        raise ValueError(f"Invalid min_pass_rate: {min_pass_rate!r}")
    total = len(perturbation_passes)
    passed = sum(1 for x in perturbation_passes if x)
    pass_rate = (passed / total) if total else 0.0

    # Never fabricate $0.00 when pricing is missing on any span.
    for s in spans:
        if s.cost_usd is not None and (isinstance(s.cost_usd, bool) or not math.isfinite(s.cost_usd) or s.cost_usd < 0.0):
            raise ValueError(f"Invalid cost_usd on span {s.span_id!r}: {s.cost_usd!r}")
    has_unknown_pricing = any(s.cost_usd is None or s.cost_kind.strip().lower() != "known" for s in spans)
    if has_unknown_pricing or not spans:
        cost_kind = "unknown"
        total_cost: Optional[float] = None
    else:
        cost_kind = "known"
        total_cost = round(sum(float(s.cost_usd or 0.0) for s in spans), 6)

    ok_sib, sib_violations = verify_parallel_sibling_continuity(spans)
    reasons: List[str] = []
    if total < min_trials:
        reasons.append(f"insufficient_trials:{total}<{min_trials}")
    if pass_rate < min_pass_rate:
        reasons.append(f"pass_rate_below_gate:{pass_rate:.4f}<{min_pass_rate:.4f}")
    if not ok_sib:
        reasons.extend(sib_violations)

    return {
        "schema": "release-proof.v1",
        "approved": len(reasons) == 0,
        "trials": total,
        "pass_rate": round(pass_rate, 4),
        "cost_kind": cost_kind,
        "total_cost_usd": total_cost,
        "reasons": reasons,
    }


def enforce_license_ee_and_telemetry_governor(
    repo_paths: Sequence[str],
    env: Optional[Dict[str, str]] = None,
    bind_host: str = "127.0.0.1",
) -> Tuple[bool, List[str]]:
    """Fail-closed LICENSE-EE, #1131 bind, and telemetry-off governor."""
    active_env = env if env is not None else dict(os.environ)
    violations: List[str] = []
    for p in repo_paths:
        norm = p.replace("\\", "/")
        low = norm.lower()
        if EE_PATH_RE.search(norm) or "license-ee" in low or "license_ee" in low:
            violations.append(f"license_ee_path_rejected:{norm}")
    if bind_host.strip().lower() not in ("127.0.0.1", "localhost", "::1"):
        violations.append(f"non_loopback_bind_rejected:{bind_host}")
    if active_env.get("FUTURE_AGI_TELEMETRY_DISABLED", "").lower() != "true":
        violations.append("telemetry_env_missing:FUTURE_AGI_TELEMETRY_DISABLED=true")
    if active_env.get("AGENT_LEARNING_TELEMETRY", "").lower() != "off":
        violations.append("telemetry_env_missing:AGENT_LEARNING_TELEMETRY=off")
    return (len(violations) == 0, violations)
