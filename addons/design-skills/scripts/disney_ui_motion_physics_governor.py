"""Clean-room Disney UI motion physics and SPDX governance governor.

Zero third-party dependencies (+0 B L1). No upstream code copied.
"""

from __future__ import annotations

import math
import re
from typing import Any

LEGACY_FORBIDDEN_HEX = "#" + "005596"

_SOURCE_POLICIES: dict[str, dict[str, Any]] = {
    "LemonFace0309/charles-skills": {
        "allowed_spdx": {"MIT", "CC-BY-4.0"},
        "status": "ALLOW",
        "requires_attribution": True,
        "attribution_note": "charles-unslop requires CC-BY-4.0 attribution",
    },
    "joshpuckett/dialkit": {
        "allowed_spdx": {"MIT"},
        "status": "ALLOW_WITH_GUARD",
        "strip_prod_devtools": True,
        "firewall_domains": ("interfacecraft.dev",),
    },
    "emilkowalski/skills": {
        "allowed_spdx": {"MIT"},
        "status": "ALLOW_WITH_GUARD",
        "requires_repo_data_guard": True,
        "firewall_domains": ("animations.dev",),
    },
    "emilkowalski/vaul": {
        "allowed_spdx": {"MIT"},
        "status": "BLOCKED",
        "reason": "UNMAINTAINED_DEPENDENCY_BLOCKED",
    },
    "Jakubantalik/transitions.dev": {
        "allowed_spdx": {"PROPRIETARY", "NO-REDISTRIBUTION"},
        "status": "BLOCKED",
        "reason": "NO_REDISTRIBUTION_PACK_BLOCKED",
    },
    "buka-studio/www-marijanapav": {
        "allowed_spdx": set(),
        "status": "BLOCKED",
        "reason": "UNVERIFIED_LICENSE_BLOCKED",
    },
    "david-feldman": {
        "allowed_spdx": set(),
        "status": "BLOCKED",
        "reason": "UNVERIFIED_LICENSE_BLOCKED",
    },
    "raphaelsalaja/userinterface-wiki": {
        "allowed_spdx": {"MIT"},
        "status": "ALLOW",
    },
    "interfacecraft.dev": {
        "allowed_spdx": set(),
        "status": "BLOCKED",
        "reason": "FIREWALL_DOMAIN_BLOCKED",
    },
    "animations.dev": {
        "allowed_spdx": set(),
        "status": "BLOCKED",
        "reason": "FIREWALL_DOMAIN_BLOCKED",
    },
}

_BLUR_RE = re.compile(r"blur\(\s*([0-9]+(?:\.[0-9]+)?)\s*px\s*\)", re.IGNORECASE)
_EASE_IN_RE = re.compile(r"\bease-in\b(?!-out)", re.IGNORECASE)
_SCALE_ZERO_RE = re.compile(r"\bscale\(\s*0(?:\.0+)?\s*\)", re.IGNORECASE)
_TRANSITION_ALL_RE = re.compile(r"transition\s*:\s*all\b", re.IGNORECASE)


def _is_finite_num(val: Any) -> bool:
    return not isinstance(val, bool) and isinstance(val, (int, float)) and math.isfinite(val)


def check_motion_spdx_and_firewall(
    source_id: str,
    spdx_id: str,
    copied_lines: int = 0,
    redistributes_pack: bool = False,
    prod_devtools_exposed: bool = False,
    repo_data_guard_present: bool = True,
) -> dict[str, Any]:
    """Enforce 10-source SPDX, redistribution, devtools, and untrusted-data policy."""
    violations: list[str] = []
    warnings: list[str] = []

    if isinstance(copied_lines, bool) or copied_lines != 0:
        violations.append("COPIED_UPSTREAM_LINES_FORBIDDEN")
    if prod_devtools_exposed:
        violations.append("PROD_DEVTOOLS_STRIP")

    policy = _SOURCE_POLICIES.get(source_id)
    if policy is None:
        violations.append("UNVERIFIED_LICENSE_BLOCKED")
        return {
            "ok": False,
            "source_id": source_id,
            "spdx_id": spdx_id,
            "status": "BLOCKED",
            "violations": violations,
            "warnings": warnings,
        }

    if policy["status"] == "BLOCKED":
        violations.append(str(policy["reason"]))
    else:
        allowed_spdx = policy["allowed_spdx"]
        if spdx_id not in allowed_spdx:
            violations.append("UNVERIFIED_LICENSE_BLOCKED")
        if policy.get("requires_attribution") and source_id == "LemonFace0309/charles-skills":
            warnings.append("ATTRIBUTION_REQUIRED_CHARLES_UNSLOP_CC_BY_4_0")
        if policy.get("requires_repo_data_guard") and not repo_data_guard_present:
            violations.append("UNTRUSTED_REPO_DATA_GUARD_MISSING")

    if redistributes_pack and source_id in {"Jakubantalik/transitions.dev", "interfacecraft.dev", "animations.dev"}:
        if "NO_REDISTRIBUTION_PACK_BLOCKED" not in violations:
            violations.append("NO_REDISTRIBUTION_PACK_BLOCKED")
    elif redistributes_pack:
        violations.append("NO_REDISTRIBUTION_PACK_BLOCKED")

    return {
        "ok": len(violations) == 0,
        "source_id": source_id,
        "spdx_id": spdx_id,
        "status": "ALLOW" if len(violations) == 0 else "BLOCKED",
        "violations": violations,
        "warnings": warnings,
    }


def perceptual_to_physics_spring(
    visual_duration_s: float,
    bounce: float = 0.0,
    mass: float = 1.0,
) -> tuple[float, float, float]:
    """Convert perceptual (duration, bounce, mass) to physical (stiffness, damping, mass)."""
    if not _is_finite_num(visual_duration_s) or visual_duration_s <= 0.0:
        raise ValueError("visual_duration_s must be positive")
    if not _is_finite_num(mass) or mass <= 0.0:
        raise ValueError("mass must be positive")
    if not _is_finite_num(bounce) or not (-0.5 <= bounce <= 0.99):
        raise ValueError("bounce must be within [-0.5, 0.99]")

    stiffness = ((2.0 * math.pi) / visual_duration_s) ** 2 * mass
    zeta = 1.0 - bounce
    damping = 4.0 * math.pi * zeta * mass / visual_duration_s
    if not math.isfinite(stiffness) or not math.isfinite(damping):
        raise ValueError("spring parameters overflowed finite bounds")
    return (stiffness, damping, mass)


def solve_spring_analytic(
    t_s: float,
    stiffness: float,
    damping: float,
    mass: float = 1.0,
    initial_velocity: float = 0.0,
) -> float:
    """Closed-form analytic damped harmonic oscillator from x(0)=0 toward x(inf)=1.

    Handles underdamped (zeta < 1), critically damped (zeta == 1), and overdamped (zeta > 1).
    """
    if not all(_is_finite_num(v) for v in (t_s, stiffness, damping, mass, initial_velocity)):
        raise ValueError("spring parameters must be finite")
    if stiffness <= 0.0 or mass <= 0.0:
        raise ValueError("stiffness and mass must be positive")
    if damping < 0.0:
        raise ValueError("damping must be non-negative")
    if t_s <= 0.0:
        return 0.0

    omega_0 = math.sqrt(stiffness / mass)
    zeta = damping / (2.0 * math.sqrt(stiffness * mass))
    v0 = initial_velocity

    if abs(zeta - 1.0) <= 1e-9:
        # Critically damped: e(t) = exp(-w0*t) * (-1 + (v0 - w0)*t)
        decay = math.exp(-omega_0 * t_s)
        err = decay * (-1.0 + (v0 - omega_0) * t_s)
        return 1.0 + err

    if zeta < 1.0:
        # Underdamped
        omega_d = omega_0 * math.sqrt(1.0 - zeta * zeta)
        decay = math.exp(-zeta * omega_0 * t_s)
        coeff_a = -1.0
        coeff_b = (v0 - zeta * omega_0) / omega_d
        err = decay * (coeff_a * math.cos(omega_d * t_s) + coeff_b * math.sin(omega_d * t_s))
        return 1.0 + err

    # Overdamped
    alpha = omega_0 * math.sqrt(zeta * zeta - 1.0)
    r1 = -omega_0 * zeta + alpha
    r2 = -omega_0 * zeta - alpha
    c1 = (v0 + r2) / (r1 - r2)
    c2 = -1.0 - c1
    err = c1 * math.exp(r1 * t_s) + c2 * math.exp(r2 * t_s)
    return 1.0 + err


def compile_css_linear_spring(
    visual_duration_s: float,
    bounce: float = 0.0,
    mass: float = 1.0,
    initial_velocity: float = 0.0,
    settle_threshold: float = 0.001,
    sample_step_ms: float = 10.0,
    max_duration_ms: float = 2000.0,
) -> dict[str, Any]:
    """Compile a spring into a CSS linear(...) timing function settled to <= 0.001."""
    if not all(_is_finite_num(v) for v in (settle_threshold, sample_step_ms, max_duration_ms)):
        raise ValueError("sampling parameters must be finite")
    if settle_threshold <= 0.0 or sample_step_ms <= 0.0 or max_duration_ms <= 0.0:
        raise ValueError("sampling parameters must be positive")
    stiffness, damping, m = perceptual_to_physics_spring(visual_duration_s, bounce=bounce, mass=mass)
    step_s = max(0.001, sample_step_ms / 1000.0)
    max_steps = int(math.ceil(max_duration_ms / (step_s * 1000.0)))

    points: list[float] = []
    settle_ms = max_duration_ms
    consecutive_settled = 0

    for idx in range(max_steps + 1):
        t_s = idx * step_s
        val = solve_spring_analytic(t_s, stiffness, damping, m, initial_velocity)
        points.append(round(val, 4))
        if idx > 0 and abs(val - 1.0) <= settle_threshold:
            consecutive_settled += 1
            if consecutive_settled >= 3:
                settle_ms = round(t_s * 1000.0, 2)
                break
        else:
            consecutive_settled = 0

    points[-1] = 1.0
    stops = ", ".join(f"{p:.4f}" for p in points)
    return {
        "stiffness": round(stiffness, 4),
        "damping": round(damping, 4),
        "mass": m,
        "duration_ms": settle_ms,
        "settle_threshold": settle_threshold,
        "points": points,
        "linear_easing": f"linear({stops})",
    }


def validate_squash_and_stretch(
    scale_x: float,
    scale_y: float,
    element_px: float,
    settle_ms: float,
    contains_text_or_input: bool = False,
) -> dict[str, Any]:
    """Validate volume-preserving squash-and-stretch limits."""
    violations: list[str] = []
    if contains_text_or_input:
        violations.append("TEXT_OR_CONTAINER_DEFORMATION_FORBIDDEN")

    if not all(_is_finite_num(v) for v in (scale_x, scale_y, element_px, settle_ms)) or scale_x <= 0.0 or scale_y <= 0.0 or element_px <= 0.0 or settle_ms < 0.0:
        violations.append("INVALID_SCALE_BOUNDS")
        return {
            "ok": False,
            "volume": 0.0,
            "max_peak_allowed": 1.30 if _is_finite_num(element_px) and element_px <= 64.0 else 1.15,
            "violations": violations,
        }

    volume = scale_x * scale_y
    if abs(volume - 1.0) > 0.04:
        violations.append("VOLUME_CONSERVATION_VIOLATION")

    peak = max(scale_x, scale_y)
    max_peak = 1.30 if element_px <= 64.0 else 1.15
    if peak > max_peak + 1e-9:
        violations.append("PEAK_DEFORMATION_EXCEEDED")

    if settle_ms > 250.0:
        violations.append("SETTLE_TIME_EXCEEDED")

    return {
        "ok": len(violations) == 0,
        "volume": round(volume, 6),
        "max_peak_allowed": max_peak,
        "violations": violations,
    }


def validate_frequency_and_exit_law(
    trigger: str,
    actions_per_hour: int,
    enter_ms: float,
    exit_ms: float,
    warm_adjacent_tooltip: bool = False,
    exit_inert_and_pointer_none: bool = True,
    css_snippet: str = "",
) -> dict[str, Any]:
    """Enforce zero-latency frequent/keyboard triggers, exit ratios, and CSS hygiene."""
    violations: list[str] = []
    if not _is_finite_num(enter_ms) or not _is_finite_num(exit_ms) or enter_ms < 0.0 or exit_ms < 0.0:
        violations.append("NEGATIVE_OR_NONFINITE_DURATION")
    if not _is_finite_num(actions_per_hour) or actions_per_hour < 0:
        violations.append("INVALID_ACTIONS_PER_HOUR")
    requires_instant = (
        trigger.strip().lower() == "keyboard"
        or (_is_finite_num(actions_per_hour) and actions_per_hour >= 30)
        or warm_adjacent_tooltip
    )

    if requires_instant:
        if enter_ms != 0.0 or exit_ms != 0.0:
            violations.append("ZERO_MS_REQUIRED_FOR_HIGH_FREQ_OR_KEYBOARD")
    else:
        if _is_finite_num(enter_ms) and _is_finite_num(exit_ms):
            if enter_ms == 0.0 and exit_ms > 0.0:
                violations.append("EXIT_DURATION_RATIO_OUT_OF_RANGE")
            elif enter_ms > 0.0:
                ratio = exit_ms / enter_ms
                if ratio < 0.70 - 1e-9 or ratio > 0.80 + 1e-9:
                    violations.append("EXIT_DURATION_RATIO_OUT_OF_RANGE")
        if not exit_inert_and_pointer_none:
            violations.append("EXIT_MUST_SET_INERT_AND_POINTER_EVENTS_NONE")

    if css_snippet:
        if _TRANSITION_ALL_RE.search(css_snippet):
            violations.append("FORBIDDEN_TRANSITION_ALL")
        if _EASE_IN_RE.search(css_snippet):
            violations.append("FORBIDDEN_EASE_IN")
        if _SCALE_ZERO_RE.search(css_snippet):
            violations.append("FORBIDDEN_SCALE_ZERO")
        for match in _BLUR_RE.finditer(css_snippet):
            if float(match.group(1)) > 20.0:
                violations.append("FORBIDDEN_BLUR_OVER_20PX")
                break
        if LEGACY_FORBIDDEN_HEX.lower() in css_snippet.lower():
            violations.append("LEGACY_FORBIDDEN_BLUE_HEX")

    return {
        "ok": len(violations) == 0,
        "requires_instant": requires_instant,
        "violations": violations,
    }


def _estimate_window_velocity_px_s(
    samples_ms_px: tuple[tuple[float, float], ...],
    window_ms: float = 100.0,
) -> float:
    if not _is_finite_num(window_ms) or window_ms <= 0.0:
        raise ValueError("window_ms must be a finite positive number")
    for t_val, p_val in samples_ms_px:
        if not _is_finite_num(t_val) or not _is_finite_num(p_val):
            raise ValueError("gesture samples must contain finite numbers")
    if len(samples_ms_px) < 2:
        return 0.0
    ordered = sorted(samples_ms_px, key=lambda item: item[0])
    t_end, p_end = ordered[-1]
    cutoff = t_end - window_ms
    in_window = [s for s in ordered if s[0] >= cutoff]
    if len(in_window) < 2:
        in_window = ordered[-2:]
    t_start, p_start = in_window[0]
    dt_ms = t_end - t_start
    if dt_ms <= 0.0:
        return 0.0
    return (p_end - p_start) / (dt_ms / 1000.0)


def compute_dual_axis_arc_and_gesture_handoff(
    dx_px: float,
    dy_px: float,
    bulge_ratio: float = 0.15,
    samples_ms_px: tuple[tuple[float, float], ...] = (),
    deceleration: float = 0.998,
    container_px: float = 320.0,
    overshoot_px: float = 0.0,
) -> dict[str, Any]:
    """Compute curved dual-axis arc midpoint, flick momentum projection, and rubber-band."""
    if not all(
        _is_finite_num(v)
        for v in (dx_px, dy_px, bulge_ratio, deceleration, container_px, overshoot_px)
    ):
        raise ValueError("arc and gesture parameters must be finite numbers")
    if container_px < 0.0:
        raise ValueError("container_px must be non-negative")
    chord = math.hypot(dx_px, dy_px)
    is_curved = abs(dx_px) > 40.0 and abs(dy_px) > 40.0
    clamped_bulge = min(0.20, max(0.10, bulge_ratio))
    peak_scale = 1.0

    if is_curved and chord > 0.0:
        perp_x = -dy_px / chord
        perp_y = dx_px / chord
        offset = chord * clamped_bulge
        midpoint = (dx_px * 0.5 + perp_x * offset, dy_px * 0.5 + perp_y * offset)
        peak_scale = min(1.30, 1.0 + clamped_bulge * 0.5)
    else:
        midpoint = (dx_px * 0.5, dy_px * 0.5)

    velocity_px_s = _estimate_window_velocity_px_s(samples_ms_px, window_ms=100.0)
    if 0.0 < deceleration < 1.0:
        projected_delta_px = ((velocity_px_s / 1000.0) * deceleration) / (1.0 - deceleration)
    else:
        projected_delta_px = 0.0

    if container_px > 0.0 and overshoot_px != 0.0:
        sign = 1.0 if overshoot_px > 0.0 else -1.0
        rubber_band_px = sign * container_px * (
            1.0 - 1.0 / (0.55 * abs(overshoot_px) / container_px + 1.0)
        )
    else:
        rubber_band_px = 0.0

    return {
        "is_curved": is_curved,
        "chord_px": round(chord, 4),
        "bulge_ratio": clamped_bulge if is_curved else 0.0,
        "midpoint_px": (round(midpoint[0], 4), round(midpoint[1], 4)),
        "peak_scale": round(peak_scale, 4),
        "velocity_px_s": round(velocity_px_s, 4),
        "projected_delta_px": round(projected_delta_px, 4),
        "rubber_band_px": round(rubber_band_px, 4),
    }
