# SPDX-License-Identifier: MIT
"""Agent trace, eval, and lifecycle governor."""
import math
import re

FIREWALLED_UPSTREAM_SURFACES = frozenset({
    "overmind-core/overmind:overbae", "overbae", "frontend", "collector", "packages",
    "workshop_runtime", "agent_runtime", "sandbox", "modal_shared", "workflows",
    "overmind-sdk-posthog-telemetry",
})
_BAD = ("AGPL", "GPL", "LGPL", "MPL", "CC-BY-NC")
_PROV = {"user", "agent", "environment", "harness"}
_PARTS = {"train", "dev", "calibration", "held_out_final"}
_CAP = re.compile(r"^[a-z0-9-]+$|^[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}$")
LIFECYCLE = ("prepared", "trained", "reload_verified", "deployment_ready", "worker_warm", "benchmarked", "active", "application_connected")


def check_ovm_spdx_and_telemetry_firewall(spdx_id, surface, telemetry_enabled=False):
    spdx_norm, surf_norm = str(spdx_id or "").strip().upper(), str(surface or "").strip().lower().rstrip("/")
    if not spdx_norm or any(b in spdx_norm for b in _BAD) or surf_norm in FIREWALLED_UPSTREAM_SURFACES or telemetry_enabled:
        raise ValueError("firewall")
    return True


def validate_grounded_delivery(spans):
    if sum(s.get("unit_kind") == "run" and not s.get("parent_id") for s in spans) != 1:
        raise ValueError("root")
    grounded = any(s.get("provenance") in {"environment", "harness"} for s in spans)
    for s in spans:
        if s.get("provenance") not in _PROV or s.get("unit_kind") not in {"run", "turn"} or not _CAP.match(str(s.get("capability_id", ""))):
            raise ValueError("span")
        if s.get("kind") == "delivery" and not grounded:
            raise ValueError("ungrounded")
    return True


def verify_group_disjoint_partitions(rows, *, held_out_final_reused_for_recipe_selection=False):
    if held_out_final_reused_for_recipe_selection:
        raise ValueError("reused")
    seen = {}
    for r in rows:
        p, g = r.get("partition"), str(r.get("source_group_id") or r.get("conversation_id") or "")
        if r.get("label_in_input") or p not in _PARTS or not g or seen.setdefault(g, p) != p:
            raise ValueError("leak")
    return True


def score_calibrated_decision(probs, option_scores):
    if (
        not probs or len(probs) != len(option_scores)
        or any(not math.isfinite(p) or p < 0 for p in probs)
        or any(not math.isfinite(s) for s in option_scores)
        or abs(sum(probs) - 1) > 1e-4
    ):
        raise ValueError("simplex")
    return {"expected_value": sum(p * s for p, s in zip(probs, option_scores)), "entropy_bits": -sum(p * math.log2(p) for p in probs if p > 0)}


def validate_lifecycle_and_budget(state_chain, *, active_switched, benchmark_passed, spent_credits, budget_credits, next_tool_cost_credits):
    if not state_chain or tuple(state_chain) != LIFECYCLE[:len(state_chain)]:
        raise ValueError("order")
    if active_switched and (not benchmark_passed or "benchmarked" not in state_chain):
        raise ValueError("active")
    if any(not math.isfinite(v) or v < 0 for v in (spent_credits, budget_credits, next_tool_cost_credits)):
        raise ValueError("budget")
    if spent_credits + next_tool_cost_credits > budget_credits:
        raise ValueError("budget")
    return True
