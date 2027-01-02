"""Governance module for SHAFT Dashboard clean-room SPDX & agent run correlation.

Pure Python standard library implementation (+0 B L1 always-loaded-budget growth).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Iterable, Mapping, Sequence

BLOCKED_EGRESS_SOURCES: frozenset[str] = frozenset(
    {
        "browserstack-tra",
        "testmu-lambdatest",
        "allure-testops",
        "reportportal-enterprise",
        "trunk-flaky-tests",
        "buildpulse",
        "currents-dev",
        "tesults",
    }
)

ALLOWED_CLEAN_ROOM_SOURCES: frozenset[str] = frozenset(
    {
        "allure3",
        "allure-java",
        "playwright-trace",
        "reportportal-oss-core",
    }
)

FORBIDDEN_LICENSE_PREFIXES: tuple[str, ...] = ("GPL", "AGPL", "SSPL", "BSL")


@dataclass(frozen=True)
class SpdxAuditResult:
    source_id: str
    spdx_license: str
    allowed: bool
    decision: str
    reasons: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, object]:
        return {
            "source_id": self.source_id,
            "spdx_license": self.spdx_license,
            "allowed": self.allowed,
            "decision": self.decision,
            "reasons": list(self.reasons),
        }


_FORBIDDEN_LICENSE_RE = re.compile(r"^(?:A?GPL|SSPL|BSL)(?:[-.V0-9]|$)")


def _is_forbidden_license(spdx_license: str) -> bool:
    normalized = " ".join(spdx_license.strip().upper().split())
    if not normalized:
        return True
    for token in re.split(r"[\s(),/+]+", normalized):
        if token and _FORBIDDEN_LICENSE_RE.match(token):
            return True
    return False


def audit_observability_spdx_and_egress_firewall(
    source_id: str,
    spdx_license: str,
    has_cloud_telemetry: bool,
    runtime_deps: Sequence[str],
) -> dict[str, object]:
    """Enforce clean-room SPDX license and zero-cloud-egress firewall rules.

    Policy:
    - Blocked commercial/SaaS sources are always denied SDK/cloud egress.
    - GPL / AGPL / SSPL / BSL licenses fail closed.
    - Allowed clean-room OSS concept sources require Apache-2.0,
      has_cloud_telemetry == False, and len(runtime_deps) == 0.
    - Unknown source IDs fail closed.
    """
    sid = " ".join(source_id.strip().lower().split())
    lic = " ".join(spdx_license.strip().split())
    dep_items = [runtime_deps] if isinstance(runtime_deps, str) else list(runtime_deps)
    deps = [str(d).strip() for d in dep_items if d is not None and str(d).strip()]
    reasons: list[str] = []

    if _is_forbidden_license(lic):
        reasons.append(f"forbidden_copyleft_or_source_available_license:{lic or 'EMPTY'}")

    if sid in BLOCKED_EGRESS_SOURCES:
        reasons.append(f"blocked_sdk_or_cloud_egress_source:{sid}")
        return SpdxAuditResult(
            source_id=sid,
            spdx_license=lic,
            allowed=False,
            decision="DENY_EGRESS_BLOCKED",
            reasons=tuple(reasons),
        ).to_dict()

    if sid not in ALLOWED_CLEAN_ROOM_SOURCES:
        reasons.append(f"unapproved_source_id:{sid}")
        return SpdxAuditResult(
            source_id=sid,
            spdx_license=lic,
            allowed=False,
            decision="DENY_UNKNOWN_SOURCE",
            reasons=tuple(reasons),
        ).to_dict()

    if lic != "Apache-2.0":
        reasons.append(f"clean_room_requires_apache_2_0:{lic}")

    if has_cloud_telemetry:
        reasons.append("cloud_telemetry_egress_forbidden")

    if len(deps) != 0:
        reasons.append(f"runtime_dependencies_forbidden:{','.join(deps)}")

    if reasons:
        return SpdxAuditResult(
            source_id=sid,
            spdx_license=lic,
            allowed=False,
            decision="DENY_POLICY_VIOLATION",
            reasons=tuple(reasons),
        ).to_dict()

    return SpdxAuditResult(
        source_id=sid,
        spdx_license=lic,
        allowed=True,
        decision="ALLOW_CLEAN_ROOM_CONCEPT_ONLY",
        reasons=(),
    ).to_dict()


@dataclass
class RunCorrelationSummary:
    verdict: str
    resume_checkpoint: str
    fix_cycles_used: int
    max_fix_cycles: int
    escalation_required: bool
    assertion_tier_floor: int
    min_observed_assertion_tier: int | None
    error_fingerprints: list[str] = field(default_factory=list)
    unreviewed_heals: list[str] = field(default_factory=list)
    infra_burst_events: int = 0
    blockers: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        return {
            "verdict": self.verdict,
            "resume_checkpoint": self.resume_checkpoint,
            "fix_cycles_used": self.fix_cycles_used,
            "max_fix_cycles": self.max_fix_cycles,
            "escalation_required": self.escalation_required,
            "assertion_tier_floor": self.assertion_tier_floor,
            "min_observed_assertion_tier": self.min_observed_assertion_tier,
            "error_fingerprints": self.error_fingerprints,
            "unreviewed_heals": self.unreviewed_heals,
            "infra_burst_events": self.infra_burst_events,
            "blockers": self.blockers,
        }


def correlate_agent_run_with_dashboard(
    events_ndjson_lines: Iterable[str],
    fix_cycles_used: int,
    max_fix_cycles: int = 2,
    assertion_tier_floor: int = 4,
) -> dict[str, object]:
    """Correlate SHAFT Dashboard events.ndjson with ChaosEngine checkpoints.

    Checks:
    - Extracts errorFp clusters, SELF_HEAL_RECEIPT review state, and
      INFRA_BURST_SUSPECTED signals.
    - Enforces 2-cycle fix-budget escalation.
    - Enforces Wave SKY 6-tier assertion-strength floor (1..6).
    - Blocks PASS if any assertion is weakened below tier floor or any
      self-heal receipt remains unreviewed.
    """
    if (
        isinstance(assertion_tier_floor, bool)
        or not isinstance(assertion_tier_floor, int)
        or assertion_tier_floor < 1
        or assertion_tier_floor > 6
    ):
        raise ValueError(f"assertion_tier_floor must be in 1..6, got {assertion_tier_floor}")
    if (
        isinstance(fix_cycles_used, bool)
        or isinstance(max_fix_cycles, bool)
        or not isinstance(fix_cycles_used, int)
        or not isinstance(max_fix_cycles, int)
        or fix_cycles_used < 0
        or max_fix_cycles < 0
    ):
        raise ValueError("fix cycle counts must be non-negative integers")

    error_fps: list[str] = []
    unreviewed_heals: list[str] = []
    infra_bursts = 0
    min_tier: int | None = None
    blockers: list[str] = []

    lines_iter = events_ndjson_lines.splitlines() if isinstance(events_ndjson_lines, str) else events_ndjson_lines
    for idx, raw_line in enumerate(lines_iter, start=1):
        line = raw_line.strip()
        if not line:
            continue
        parsed = json.loads(line)
        if not isinstance(parsed, Mapping):
            raise ValueError(f"NDJSON event on line {idx} must be a JSON object")
        event: Mapping[str, object] = parsed
        event_type = str(event.get("type", "")).strip().upper()
        fp = event.get("errorFp")
        if isinstance(fp, str) and fp and fp not in error_fps:
            error_fps.append(fp)

        if event_type == "SELF_HEAL_RECEIPT":
            reviewed = event.get("reviewed") is True
            if not reviewed:
                receipt_id = str(event.get("receiptId") or f"heal-line-{idx}")
                unreviewed_heals.append(receipt_id)

        if event_type == "INFRA_BURST_SUSPECTED":
            infra_bursts += 1

        if "assertionTier" in event and event["assertionTier"] is not None:
            tier_val = event["assertionTier"]
            if isinstance(tier_val, bool) or not isinstance(tier_val, int) or not (1 <= tier_val <= 6):
                blockers.append(f"invalid_assertion_tier_line:{idx}")
            elif min_tier is None or tier_val < min_tier:
                min_tier = tier_val

        weakened = event.get("assertionWeakened")
        if weakened is True or (
            isinstance(weakened, str)
            and weakened.strip().lower() not in {"", "false", "0", "no", "off"}
        ) or (weakened is not None and not isinstance(weakened, (bool, str)) and bool(weakened)):
            blockers.append(f"assertion_weakened_event_line:{idx}")

    if min_tier is not None and min_tier < assertion_tier_floor:
        blockers.append(
            f"assertion_tier_below_floor:observed={min_tier}<floor={assertion_tier_floor}"
        )

    if unreviewed_heals:
        blockers.append(f"unreviewed_self_heals:{len(unreviewed_heals)}")

    escalation_required = fix_cycles_used > max_fix_cycles
    if escalation_required:
        blockers.append(f"fix_budget_exhausted:{fix_cycles_used}>{max_fix_cycles}")

    if escalation_required:
        verdict = "ESCALATE_BUDGET"
        resume_checkpoint = "Resume at: human-triage/fix-budget-exhausted"
    elif blockers:
        verdict = "BLOCKED"
        resume_checkpoint = (
            f"Resume at: review-queue/{unreviewed_heals[0]}"
            if unreviewed_heals
            else "Resume at: assertion-strength-gate"
        )
    elif error_fps or infra_bursts > 0:
        verdict = "WARN_DEGRADED"
        resume_checkpoint = (
            f"Resume at: cluster-triage/{error_fps[0]}"
            if error_fps
            else "Resume at: infra-burst-investigation"
        )
    else:
        verdict = "PASS"
        resume_checkpoint = "Resume at: publish-gate/complete"

    return RunCorrelationSummary(
        verdict=verdict,
        resume_checkpoint=resume_checkpoint,
        fix_cycles_used=fix_cycles_used,
        max_fix_cycles=max_fix_cycles,
        escalation_required=escalation_required,
        assertion_tier_floor=assertion_tier_floor,
        min_observed_assertion_tier=min_tier,
        error_fingerprints=error_fps,
        unreviewed_heals=unreviewed_heals,
        infra_burst_events=infra_bursts,
        blockers=blockers,
    ).to_dict()
