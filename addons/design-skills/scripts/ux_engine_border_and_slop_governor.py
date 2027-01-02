"""Clean-room UX Engine 7+1 borderless surface, 4-axis restyle & 0/2/1 slop/waiver governor (stdlib only)."""
from __future__ import annotations

import math
from typing import Any, Mapping, Sequence

BLOCKED_UPSTREAMS: tuple[str, ...] = (
    "designmotionhq/ux-engine-commercial-plugin",
    "pbakaus/impeccable-prebuilt-rust-binary",
    "impeccable.style/telemetry",
    "pbakaus/impeccable-talks-all-rights-reserved",
    "wolverin0/claude-skills-unlicensed",
    "kachaj96/repsmith-unlicensed",
    "21st.dev/magic-paid-mcp",
    "treg.to/paid-mcp",
)

GENERIC_SLOP_FONTS: frozenset[str] = frozenset({"inter", "arial", "roboto", "helvetica", "system-ui"})
GENERIC_SLOP_HEX: frozenset[str] = frozenset({"#3b82f6", "#6366f1", "#8b5cf6", "#a855f7"})
VALID_REGISTERS: frozenset[str] = frozenset({"product", "marketing", "editorial", "immersive"})
VALID_VISITOR_GOALS: frozenset[str] = frozenset({"operate", "persuade", "read", "experience"})
DURATION_TIERS_MS: tuple[int, int, int] = (100, 300, 500)


def _srgb_chan(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def relative_luminance(hex_color: str) -> float:
    h = hex_color.strip().lstrip("#")
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
    if len(h) != 6:
        raise ValueError(f"invalid hex color: {hex_color!r}")
    r, g, b = (_srgb_chan(int(h[i : i + 2], 16) / 255.0) for i in (0, 2, 4))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def wcag_contrast_ratio(hex_a: str, hex_b: str) -> float:
    ya, yb = relative_luminance(hex_a), relative_luminance(hex_b)
    hi, lo = (ya, yb) if ya >= yb else (yb, ya)
    return round((hi + 0.05) / (lo + 0.05), 4)


def check_spdx_cleanroom_firewall(source_tag: str) -> bool:
    low = source_tag.strip().lower()
    return bool(low) and not any(tok in low for tok in BLOCKED_UPSTREAMS)


def audit_border_free_surface_hierarchy(panel: Mapping[str, Any]) -> dict[str, Any]:
    """Evaluate the 7+1 border-free surface rules plus forced-colors and RTL logical-inset guards."""
    violations: list[str] = []
    intra = float(panel.get("intra_group_gap_px", 12.0))
    inter = float(panel.get("inter_group_gap_px", 40.0))
    if not (math.isfinite(intra) and math.isfinite(inter) and intra > 0.0 and inter >= 0.0):
        prox_ratio = 0.0
        violations.append("R1_PROXIMITY_RATIO_BELOW_2_5X")
    else:
        prox_ratio = round(inter / intra, 4)
        if prox_ratio < 2.5:
            violations.append("R1_PROXIMITY_RATIO_BELOW_2_5X")
    if int(panel.get("nested_bordered_card_depth", 0)) >= 2:
        violations.append("R2_NESTED_BORDERED_CARD_IN_CARD")
    bg_parent = str(panel.get("parent_surface_hex", "#0F172A"))
    bg_group = str(panel.get("group_surface_hex", "#17223B"))
    lum_delta = round(abs(relative_luminance(bg_group) - relative_luminance(bg_parent)), 5)
    if int(panel.get("group_border_px", 0)) > 0 and lum_delta < 0.012:
        violations.append("R2_BOX_BORDER_INSTEAD_OF_SURFACE_SHIFT")
    if not bool(panel.get("forced_colors_transparent_outline", True)):
        violations.append("R2_FORCED_COLORS_OUTLINE_FALLBACK_MISSING")
    if int(panel.get("max_dividers_per_level", 1)) > 1:
        violations.append("R3_MULTIPLE_DIVIDERS_PER_HIERARCHY_LEVEL")
    alphas: Sequence[float] = panel.get("residual_divider_alphas", ())
    for a in alphas:
        val_a = float(a)
        if not (math.isfinite(val_a) and 0.06 <= val_a <= 0.08):
            violations.append("R4_HAIRLINE_ALPHA_OUTSIDE_0_06_TO_0_08")
            break
    leading_slot = float(panel.get("row_leading_slot_px", 0.0))
    inset_start = float(panel.get("divider_inset_inline_start_px", leading_slot))
    if (
        not (math.isfinite(leading_slot) and math.isfinite(inset_start))
        or leading_slot < 0.0
        or (leading_slot > 0 and (inset_start < leading_slot or bool(panel.get("uses_physical_margin_left", False))))
    ):
        violations.append("R5_DIVIDER_NOT_LOGICAL_TEXT_INSET")
    if int(panel.get("table_vertical_border_count", 0)) > 0:
        violations.append("R6_TABLE_VERTICAL_GRID_LINES_FORBIDDEN")
    if int(panel.get("table_visible_columns", 5)) > 7:
        violations.append("R6_TABLE_UNPRUNED_COLUMN_OVERLOAD")
    if int(panel.get("non_state_accent_strokes", 0)) > 0:
        violations.append("R7_BORDERS_MUST_SAVE_FOR_FOCUS_AND_SELECTION")
    for inp in panel.get("inputs", ()):
        b_hex = str(inp.get("border_hex", ""))
        fill_hex = str(inp.get("fill_hex", bg_group))
        has_border = float(inp.get("border_px", 0.0)) >= 1.0 and bool(b_hex)
        c_outer = wcag_contrast_ratio(b_hex, bg_group) if has_border else 1.0
        c_inner = wcag_contrast_ratio(b_hex, fill_hex) if has_border else 1.0
        if not has_border or min(c_outer, c_inner) < 3.0:
            violations.append("R8_INPUT_BOUNDARY_CONTRAST_BELOW_3_TO_1")
            break
    return {
        "ok": len(violations) == 0,
        "proximity_ratio": prox_ratio,
        "surface_luminance_delta": lum_delta,
        "violations": violations,
    }


def compute_concentric_inner_radius(outer_radius_px: float, border_px: float, padding_px: float) -> float:
    """Compute concentric inner radius with 2*R_outer distance cutoff so generous padding never pinches to 0px."""
    r_out = max(0.0, float(outer_radius_px))
    offset = max(0.0, float(border_px)) + max(0.0, float(padding_px))
    if r_out == 0.0 or offset >= 2.0 * r_out:
        return round(r_out, 3)
    return round(max(r_out - offset, 0.5 * r_out), 3)


def classify_four_axis_restyle(tokens: Mapping[str, Any], register: str = "product") -> dict[str, Any]:
    """Classify Type, Colour, Space, and Finish as deliberate token decisions vs framework defaults."""
    reg = register.strip().lower()
    if reg not in VALID_REGISTERS:
        raise ValueError(f"unsupported register: {register!r}")
    visitor_goal = str(tokens.get("visitor_goal", "operate")).strip().lower()
    if visitor_goal not in VALID_VISITOR_GOALS:
        raise ValueError(f"unsupported visitor_goal: {visitor_goal!r}")
    defaulted_axes: list[str] = []
    font = str(tokens.get("font_family", "")).strip().lower()
    if not font or (font in GENERIC_SLOP_FONTS and not bool(tokens.get("explicit_design_md_type", False))):
        defaulted_axes.append("type")
    accent = str(tokens.get("accent_hex", "")).strip().lower()
    if not accent or (accent in GENERIC_SLOP_HEX and not bool(tokens.get("explicit_design_md_colour", False))):
        defaulted_axes.append("colour")
    if bool(tokens.get("uniform_gap_all_levels", False)):
        defaulted_axes.append("space")
    if bool(tokens.get("heavy_box_borders_and_drop_shadows", False)):
        defaulted_axes.append("finish")
    register_leaks: list[str] = []
    if reg == "product":
        if bool(tokens.get("has_marketing_hero_in_app_shell", False)):
            register_leaks.append("MARKETING_HERO_IN_PRODUCT_SHELL")
        if bool(tokens.get("has_scroll_triggered_reveal", False)):
            register_leaks.append("SCROLL_REVEAL_IN_PRODUCT_SHELL")
    return {
        "ok": not defaulted_axes and not register_leaks,
        "register": reg,
        "visitor_goal": visitor_goal,
        "defaulted_axes": defaulted_axes,
        "register_leaks": register_leaks,
    }


def validate_motion_curve(
    p1y: float,
    p2y: float,
    enter_ms: int,
    exit_ms: int,
    *,
    register: str = "product",
    reduced_motion_instant: bool = True,
) -> dict[str, Any]:
    """Enforce 100/300/500ms tiers, <= 0.75x asymmetric exit, and y <= 1.0 anti-bounce in product UI."""
    issues: list[str] = []
    reg = str(register).strip().lower()
    if enter_ms < 0 or exit_ms < 0:
        issues.append("NEGATIVE_DURATION_FORBIDDEN")
    if enter_ms not in DURATION_TIERS_MS and enter_ms > 500:
        issues.append("ENTER_DURATION_EXCEEDS_500MS_CEILING")
    if enter_ms > 0 and exit_ms > math.ceil(enter_ms * 0.75):
        issues.append("EXIT_DURATION_EXCEEDS_0_75X_ENTER")
    if not (math.isfinite(p1y) and math.isfinite(p2y)):
        issues.append("NON_FINITE_MOTION_CURVE")
    elif reg == "product" and (p1y > 1.0 or p2y > 1.0):
        issues.append("BOUNCE_OVERSHOOT_FORBIDDEN_IN_PRODUCT_UI")
    if not reduced_motion_instant:
        issues.append("PREFERS_REDUCED_MOTION_BYPASS_MISSING")
    return {"ok": not issues, "issues": issues}


def evaluate_slop_and_waiver_gate(
    findings: Sequence[Mapping[str, Any]],
    waivers: Sequence[Mapping[str, Any]],
    *,
    scan_succeeded: bool,
    executor_session_id: str = "exec-1",
    judge_session_id: str = "judge-2",
) -> dict[str, Any]:
    """Deterministic 0/2/1 exit gate with stale-waiver CI blocking and path:line evidence check."""
    if not scan_succeeded:
        return {
            "exit_code": 1,
            "execution_successful": False,
            "gitlab_emit_empty": False,
            "reason": "SCAN_EXECUTION_FAILED",
        }
    exec_id = str(executor_session_id or "").strip()
    judge_id = str(judge_session_id or "").strip()
    blind_isolated = bool(exec_id and judge_id and exec_id != judge_id)
    unanchored: list[str] = []
    active_keys: set[tuple[str, str]] = set()
    active_findings: list[dict[str, Any]] = []
    waiver_keys = {(str(w.get("file", "")).strip(), str(w.get("rule_id", "")).strip()) for w in waivers}
    used_waivers: set[tuple[str, str]] = set()
    for f in findings:
        fp = str(f.get("file", "")).strip()
        rid = str(f.get("rule_id", "")).strip()
        line = int(f.get("line", 0) or 0)
        if not fp or not rid or line < 1:
            unanchored.append(rid or "UNKNOWN_RULE")
            continue
        key = (fp, rid)
        active_keys.add(key)
        if key in waiver_keys:
            used_waivers.add(key)
        else:
            active_findings.append({"file": fp, "line": line, "rule_id": rid})
    stale_waivers = sorted(waiver_keys - used_waivers)
    has_failures = bool(active_findings or stale_waivers or unanchored or not blind_isolated)
    return {
        "exit_code": 2 if has_failures else 0,
        "execution_successful": True,
        "blind_judge_isolated": blind_isolated,
        "active_findings": active_findings,
        "stale_waivers": [{"file": f, "rule_id": r} for f, r in stale_waivers],
        "unanchored_findings": unanchored,
    }
