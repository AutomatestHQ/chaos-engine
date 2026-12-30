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
_ALLOWED_SPDX = frozenset({"MIT", "APACHE-2.0", "BSD-2-CLAUSE", "BSD-3-CLAUSE", "ISC", "UNLICENSE", "0BSD"})
_PROV = {"user", "agent", "environment", "harness"}
_PARTS = {"train", "dev", "calibration", "held_out_final"}
_GROUP_KEYS = ("source_group_id", "conversation_id", "episode_slug", "student_thread_id")
_CAP = re.compile(r"^(?:[a-z0-9-]+|[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12})\Z")
LIFECYCLE = ("prepared", "trained", "reload_verified", "deployment_ready", "worker_warm", "benchmarked", "active", "application_connected")


def check_ovm_spdx_and_telemetry_firewall(spdx_id, surface, telemetry_enabled=False):
    spdx_norm = str(spdx_id or "").strip().upper()
    surf_norm = str(surface or "").strip().lower().replace("\\", "/").strip("/")
    segments = [seg.strip() for seg in re.split(r"[:/]+", surf_norm) if seg.strip()]
    if (
        not spdx_norm
        or spdx_norm not in _ALLOWED_SPDX
        or any(b in spdx_norm for b in _BAD)
        or not surf_norm
        or "posthog" in surf_norm
        or surf_norm in FIREWALLED_UPSTREAM_SURFACES
        or any(seg in FIREWALLED_UPSTREAM_SURFACES for seg in segments)
        or telemetry_enabled
    ):
        raise ValueError("firewall")
    return True


def validate_grounded_delivery(spans):
    if sum(s.get("unit_kind") == "run" and not s.get("parent_id") for s in spans) != 1:
        raise ValueError("root")
    grounded = any(s.get("provenance") in {"environment", "harness"} for s in spans)
    for s in spans:
        if s.get("provenance") not in _PROV or s.get("unit_kind") not in {"run", "turn"} or not _CAP.fullmatch(str(s.get("capability_id", ""))):
            raise ValueError("span")
        if s.get("kind") == "delivery" and not grounded:
            raise ValueError("ungrounded")
    return True


def verify_group_disjoint_partitions(rows, *, held_out_final_reused_for_recipe_selection=False):
    if held_out_final_reused_for_recipe_selection:
        raise ValueError("reused")
    seen = {}
    for r in rows:
        p = r.get("partition")
        group_vals = [str(r.get(k)).strip() for k in _GROUP_KEYS if r.get(k) is not None and str(r.get(k)).strip()]
        if r.get("label_in_input") or r.get("input_determines_label") or p not in _PARTS or not group_vals:
            raise ValueError("leak")
        for g in group_vals:
            if seen.setdefault(g, p) != p:
                raise ValueError("leak")
    return True


def score_calibrated_decision(probs, option_scores):
    if (
        not probs or len(probs) != len(option_scores)
        or any(isinstance(p, bool) or not math.isfinite(p) or p < 0 for p in probs)
        or any(isinstance(s, bool) or not math.isfinite(s) for s in option_scores)
        or abs(sum(probs) - 1) > 1e-4
    ):
        raise ValueError("simplex")
    return {"expected_value": sum(p * s for p, s in zip(probs, option_scores)), "entropy_bits": -sum(p * math.log2(p) for p in probs if p > 0)}


def validate_lifecycle_and_budget(state_chain, *, active_switched, benchmark_passed, spent_credits, budget_credits, next_tool_cost_credits):
    if not state_chain or tuple(state_chain) != LIFECYCLE[:len(state_chain)]:
        raise ValueError("order")
    if (active_switched or "active" in state_chain or "application_connected" in state_chain) and (not benchmark_passed or "benchmarked" not in state_chain):
        raise ValueError("active")
    if any(isinstance(v, bool) or not math.isfinite(v) or v < 0 for v in (spent_credits, budget_credits, next_tool_cost_credits)):
        raise ValueError("budget")
    if spent_credits + next_tool_cost_credits > budget_credits:
        raise ValueError("budget")
    return True
