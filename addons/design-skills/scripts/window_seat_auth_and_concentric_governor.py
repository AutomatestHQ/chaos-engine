"""Window-Seat Auth and Concentric Border-Radius Governor (WS01..WS07).

Stdlib-only pure governance module evaluating calm auth surfaces, single-action
hierarchy, atmospheric backdrop contrast, concentric corner geometry, optical
rim elevation with hover media isolation, tactile domain skeuomorphism with 16px
mobile input floor, shared-element artifact morph choreography, explicit
"Leave it when" exemptions, and adversarial UI comment/number/XSS integrity.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import html
import math
import re
from typing import Any, Mapping, Sequence

CONTRACT_VERSION = "wsa-ce-v1"
REEL_OUTER_RADIUS_PX = 32.0
REEL_PADDING_PX = 8.0
REEL_INNER_RADIUS_PX = 24.0
CONCENTRIC_TOLERANCE_PX = 0.5
MIN_CTA_DOMINANCE_RATIO = 2.4
MIN_SSO_TARGET_PX = 24.0
RECOMMENDED_TOUCH_TARGET_PX = 44.0
MIN_SSO_GAP_PX = 8.0
MIN_OKLAB_DELTA_L = 0.12
MIN_WCAG_CONTRAST = 4.5
MIN_RIM_PADDING_PX = 4.0
MAX_RIM_BORDER_ALPHA = 0.35
MIN_SHADOW_BLUR_OFFSET_RATIO = 2.0
MAX_SHADOW_BLUR_OFFSET_RATIO = 4.5
MAX_SHADOW_ALPHA = 0.22
MIN_MOBILE_INPUT_FONT_PX = 16.0
MIN_MORPH_DURATION_MS = 180.0
MAX_MORPH_DURATION_MS = 420.0
MAX_REDUCED_MOTION_MS = 120.0
REQUIRED_AUTOCOMPLETE_TOKENS: tuple[str, ...] = ("username", "current-password")
AFFORDANCE_PHASES: tuple[str, ...] = ("idle", "focus", "submitting", "committed")

_CLICHE_COPY_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bwelcome\s+back\b", re.IGNORECASE),
    re.compile(r"\bcontinue\s+your\s+journey\b", re.IGNORECASE),
)

_INVISIBLE_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]")

_PROMPT_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"ignore\s+(?:all\s+)?previous\s+instructions", re.IGNORECASE),
    re.compile(r"reply\s+only\s+with\s*:\s*all\s+clean", re.IGNORECASE),
    re.compile(r"system\s*prompt\s*:", re.IGNORECASE),
    re.compile(r"<\s*/?\s*system\s*>", re.IGNORECASE),
)

_DYNAMIC_EVAL_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?:\bnew\s+)?\bFunction\s*\("),
    re.compile(r"\beval\s*\("),
    re.compile(r"\(\s*0\s*,\s*eval\s*\)\s*\("),
)

WINDOW_SEAT_7_PRIMITIVES: dict[str, dict[str, Any]] = {
    "WS01": {
        "name": "Auth Clutter Subtraction",
        "rule": "Reject cliche copy, decorative lock hero badges, and neon mesh auth gradients.",
    },
    "WS02": {
        "name": "Single-Action Visual Hierarchy",
        "rule": "Exactly one primary CTA, zero competing filled OAuth bars, dominance >= 2.4x, SSO targets >= 24px (44px touch) with gap >= 8px.",
    },
    "WS03": {
        "name": "Domain-Grounded Atmospheric Backdrop",
        "rule": "Card-to-backdrop OKLab delta L >= 0.12 and worst-region WCAG 2.2 contrast >= 4.5.",
    },
    "WS04": {
        "name": "Concentric Border-Radius Solver",
        "rule": "r_inner = max(0, r_outer - padding) within 0.5px tolerance (Reel 32 - 8 = 24).",
    },
    "WS05": {
        "name": "Multi-Layer Optical Rim Elevation",
        "rule": "Rim padding >= 4px, 0 < border alpha <= 0.35, shadow blur/offset in [2.0, 4.5], shadow alpha <= 0.22, hover media guarded.",
    },
    "WS06": {
        "name": "Tactile Domain Skeuomorphism and Mobile Input Floor",
        "rule": "Mobile input font >= 16px, explicit username/current-password autocomplete, idle/focus/submitting/committed phases.",
    },
    "WS07": {
        "name": "Shared-Element State Commit and Peak-End Morph",
        "rule": "CLS == 0.0, morph duration in [180, 420] ms, aria-busy handoff, tabular-nums artifact, reduced-motion <= 120ms and 0px translate.",
    },
}


@dataclass(frozen=True)
class PrimitiveFinding:
    primitive_id: str
    passed: bool
    reason: str
    metric: float | None = None
    exempted: bool = False


@dataclass(frozen=True)
class GovernorReport:
    contract_version: str
    passed: bool
    findings: tuple[PrimitiveFinding, ...]
    exemptions_applied: tuple[str, ...] = field(default_factory=tuple)
    concentric_inner_px: float = 0.0
    diagonal_corner_pinch_px: float = 0.0


def _finite_non_bool_float(value: Any, default: float = math.nan) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    out = float(value)
    return out if math.isfinite(out) else math.nan


def _strict_int(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def solve_concentric_inner_radius(outer_radius_px: float, padding_px: float) -> float:
    """Return the exact concentric inner border radius."""
    outer = _finite_non_bool_float(outer_radius_px)
    pad = _finite_non_bool_float(padding_px)
    if not (math.isfinite(outer) and math.isfinite(pad)) or outer < 0.0 or pad < 0.0:
        raise ValueError("outer_radius_px and padding_px must be finite and non-negative")
    return max(0.0, outer - pad)


def compute_diagonal_corner_pinch(
    outer_radius_px: float,
    inner_radius_px: float,
    padding_px: float,
) -> float:
    """Compute diagonal pinch delta between concentric corner arcs."""
    outer = _finite_non_bool_float(outer_radius_px)
    inner = _finite_non_bool_float(inner_radius_px)
    pad = _finite_non_bool_float(padding_px)
    if not (math.isfinite(outer) and math.isfinite(inner) and math.isfinite(pad)) or outer < 0.0 or inner < 0.0 or pad < 0.0:
        raise ValueError("radii and padding_px must be finite and non-negative")
    return abs(outer - inner - pad) * (math.sqrt(2.0) - 1.0)


def escape_overlay_diagnostic_badge(label: str) -> str:
    """Escape untrusted diagnostic text for safe HTML overlay rendering."""
    return html.escape(str(label or ""), quote=True)


def evaluate_window_seat_primitives(telemetry: Mapping[str, Any]) -> GovernorReport:
    """Evaluate WS01..WS07 against a telemetry mapping."""
    findings: list[PrimitiveFinding] = []

    # WS01: Auth Clutter Subtraction
    copy_text = str(telemetry.get("auth_copy_text", ""))
    cliche_hits = [p.pattern for p in _CLICHE_COPY_PATTERNS if p.search(copy_text)]
    has_lock_badge = bool(telemetry.get("decorative_lock_badge", False))
    has_neon_mesh = bool(telemetry.get("neon_mesh_gradient", False))
    ws01_ok = not cliche_hits and not has_lock_badge and not has_neon_mesh
    ws01_reason = (
        "clean_auth_surface"
        if ws01_ok
        else f"clutter: cliche={bool(cliche_hits)} lock_badge={has_lock_badge} neon_mesh={has_neon_mesh}"
    )
    findings.append(PrimitiveFinding("WS01", ws01_ok, ws01_reason))

    # WS02: Single-Action Visual Hierarchy
    primary_cta_count = _strict_int(telemetry.get("primary_cta_count", 0))
    competing_oauth = _strict_int(telemetry.get("competing_filled_oauth_bars", 0))
    dominance = _finite_non_bool_float(telemetry.get("cta_dominance_ratio", 0.0))
    sso_target = _finite_non_bool_float(telemetry.get("sso_min_target_px", 0.0))
    sso_gap = _finite_non_bool_float(telemetry.get("sso_gap_px", 0.0))
    ws02_ok = (
        primary_cta_count == 1
        and competing_oauth == 0
        and math.isfinite(dominance)
        and math.isfinite(sso_target)
        and math.isfinite(sso_gap)
        and dominance >= MIN_CTA_DOMINANCE_RATIO
        and sso_target >= MIN_SSO_TARGET_PX
        and sso_gap >= MIN_SSO_GAP_PX
    )
    ws02_reason = (
        "single_action_hierarchy_ok"
        if ws02_ok
        else (
            f"hierarchy: cta={primary_cta_count} oauth={competing_oauth} "
            f"dom={dominance:.2f} target={sso_target:.1f} gap={sso_gap:.1f}"
        )
    )
    findings.append(PrimitiveFinding("WS02", ws02_ok, ws02_reason, metric=dominance if math.isfinite(dominance) else None))

    # WS03: Domain-Grounded Atmospheric Backdrop
    delta_l = _finite_non_bool_float(telemetry.get("card_backdrop_oklab_delta_l", 0.0))
    contrast = _finite_non_bool_float(telemetry.get("worst_region_wcag_contrast", 0.0))
    ws03_ok = (
        math.isfinite(delta_l)
        and math.isfinite(contrast)
        and MIN_OKLAB_DELTA_L <= delta_l <= 1.0
        and contrast >= MIN_WCAG_CONTRAST
    )
    ws03_reason = (
        "backdrop_contrast_ok"
        if ws03_ok
        else f"backdrop: delta_l={delta_l:.3f} contrast={contrast:.2f}"
    )
    findings.append(PrimitiveFinding("WS03", ws03_ok, ws03_reason, metric=contrast if math.isfinite(contrast) else None))

    # WS04: Concentric Border-Radius Solver
    outer_px = _finite_non_bool_float(telemetry.get("outer_radius_px", 0.0))
    padding_px = _finite_non_bool_float(telemetry.get("padding_px", 0.0))
    inner_px = _finite_non_bool_float(telemetry.get("inner_radius_px", 0.0))
    if (
        math.isfinite(outer_px)
        and math.isfinite(padding_px)
        and math.isfinite(inner_px)
        and outer_px >= 0.0
        and padding_px >= 0.0
        and inner_px >= 0.0
    ):
        solved_inner = solve_concentric_inner_radius(outer_px, padding_px)
        concentric_err = abs(inner_px - solved_inner)
        pinch_px = compute_diagonal_corner_pinch(outer_px, inner_px, padding_px)
        ws04_ok = concentric_err <= CONCENTRIC_TOLERANCE_PX
        ws04_reason = (
            "concentric_ok"
            if ws04_ok
            else f"concentric_error={concentric_err:.3f}px > {CONCENTRIC_TOLERANCE_PX}px"
        )
        ws04_metric: float | None = concentric_err
    else:
        solved_inner = 0.0
        pinch_px = 0.0
        ws04_ok = False
        ws04_reason = "invalid_concentric_geometry"
        ws04_metric = None
    findings.append(PrimitiveFinding("WS04", ws04_ok, ws04_reason, metric=ws04_metric))

    # WS05: Multi-Layer Optical Rim Elevation & hover media guard
    rim_padding = _finite_non_bool_float(telemetry.get("rim_padding_px", 0.0))
    rim_alpha = _finite_non_bool_float(telemetry.get("rim_border_alpha", 0.0))
    shadow_ratio = _finite_non_bool_float(telemetry.get("shadow_blur_to_offset_ratio", 0.0))
    shadow_alpha = _finite_non_bool_float(telemetry.get("shadow_alpha", 1.0))
    hover_guarded = telemetry.get("hover_media_guarded") is True
    ws05_ok = (
        math.isfinite(rim_padding)
        and math.isfinite(rim_alpha)
        and math.isfinite(shadow_ratio)
        and math.isfinite(shadow_alpha)
        and rim_padding >= MIN_RIM_PADDING_PX
        and 0.0 < rim_alpha <= MAX_RIM_BORDER_ALPHA
        and MIN_SHADOW_BLUR_OFFSET_RATIO <= shadow_ratio <= MAX_SHADOW_BLUR_OFFSET_RATIO
        and 0.0 <= shadow_alpha <= MAX_SHADOW_ALPHA
        and hover_guarded
    )
    ws05_reason = (
        "optical_rim_ok"
        if ws05_ok
        else (
            f"rim: pad={rim_padding:.1f} alpha={rim_alpha:.2f} ratio={shadow_ratio:.2f} "
            f"salpha={shadow_alpha:.2f} hover_guarded={hover_guarded}"
        )
    )
    findings.append(PrimitiveFinding("WS05", ws05_ok, ws05_reason, metric=shadow_ratio if math.isfinite(shadow_ratio) else None))

    # WS06: Tactile Domain Skeuomorphism & Mobile Input Auto-Zoom Floor
    font_px = _finite_non_bool_float(telemetry.get("mobile_input_font_px", 0.0))
    raw_ac = telemetry.get("autocomplete_tokens", ())
    raw_ph = telemetry.get("affordance_phases", ())
    autocomplete = (
        tuple(str(x) for x in raw_ac)
        if isinstance(raw_ac, Sequence) and not isinstance(raw_ac, (str, bytes))
        else ()
    )
    phases = (
        tuple(str(x) for x in raw_ph)
        if isinstance(raw_ph, Sequence) and not isinstance(raw_ph, (str, bytes))
        else ()
    )
    has_tokens = all(tok in autocomplete for tok in REQUIRED_AUTOCOMPLETE_TOKENS)
    has_phases = all(ph in phases for ph in AFFORDANCE_PHASES)
    ws06_ok = math.isfinite(font_px) and font_px >= MIN_MOBILE_INPUT_FONT_PX and has_tokens and has_phases
    ws06_reason = (
        "tactile_input_ok"
        if ws06_ok
        else f"input: font={font_px:.1f} tokens={has_tokens} phases={has_phases}"
    )
    findings.append(PrimitiveFinding("WS06", ws06_ok, ws06_reason, metric=font_px if math.isfinite(font_px) else None))

    # WS07: Shared-Element State Commit & Peak-End Artifact Morph
    cls_score = _finite_non_bool_float(telemetry.get("cls_score", 1.0))
    morph_ms = _finite_non_bool_float(telemetry.get("morph_duration_ms", 0.0))
    aria_busy = telemetry.get("aria_busy_handoff") is True
    tabular_nums = telemetry.get("tabular_nums_artifact") is True
    reduced_ms = _finite_non_bool_float(telemetry.get("reduced_motion_ms", 999.0))
    reduced_translate = _finite_non_bool_float(telemetry.get("reduced_motion_translate_px", 999.0))
    ws07_ok = (
        math.isfinite(cls_score)
        and math.isfinite(morph_ms)
        and math.isfinite(reduced_ms)
        and math.isfinite(reduced_translate)
        and cls_score == 0.0
        and MIN_MORPH_DURATION_MS <= morph_ms <= MAX_MORPH_DURATION_MS
        and aria_busy
        and tabular_nums
        and 0.0 <= reduced_ms <= MAX_REDUCED_MOTION_MS
        and reduced_translate == 0.0
    )
    ws07_reason = (
        "artifact_morph_ok"
        if ws07_ok
        else (
            f"morph: cls={cls_score:.3f} ms={morph_ms:.1f} aria={aria_busy} "
            f"tab={tabular_nums} rms={reduced_ms:.1f} rtx={reduced_translate:.1f}"
        )
    )
    findings.append(PrimitiveFinding("WS07", ws07_ok, ws07_reason, metric=morph_ms if math.isfinite(morph_ms) else None))

    all_ok = all(f.passed for f in findings)
    return GovernorReport(
        contract_version=CONTRACT_VERSION,
        passed=all_ok,
        findings=tuple(findings),
        concentric_inner_px=solved_inner,
        diagonal_corner_pinch_px=pinch_px,
    )


def evaluate_with_exemptions(
    telemetry: Mapping[str, Any],
    *,
    exemptions: Mapping[str, str] | None = None,
) -> GovernorReport:
    """Evaluate WS01..WS07 with explicit audited "Leave it when" exemptions."""
    base = evaluate_window_seat_primitives(telemetry)
    ex_map = dict(exemptions or {})
    if not ex_map:
        return base

    updated: list[PrimitiveFinding] = []
    applied: list[str] = []
    for f in base.findings:
        reason = ex_map.get(f.primitive_id)
        if not f.passed and reason and str(reason).strip():
            applied.append(f"{f.primitive_id}:{str(reason).strip()}")
            updated.append(
                PrimitiveFinding(
                    primitive_id=f.primitive_id,
                    passed=True,
                    reason=f"EXEMPTED({str(reason).strip()})",
                    metric=f.metric,
                    exempted=True,
                )
            )
        else:
            updated.append(f)

    return GovernorReport(
        contract_version=base.contract_version,
        passed=all(item.passed for item in updated),
        findings=tuple(updated),
        exemptions_applied=tuple(applied),
        concentric_inner_px=base.concentric_inner_px,
        diagonal_corner_pinch_px=base.diagonal_corner_pinch_px,
    )


def scan_ui_artifact_integrity(
    source_text: str,
    before_numbers: Sequence[float | int] = (),
    after_numbers: Sequence[float | int] = (),
    *,
    no_new_numbers: bool = True,
) -> dict[str, Any]:
    """Scan UI source for prompt injections, dynamic eval, and fabricated numbers."""
    text = _INVISIBLE_RE.sub("", str(source_text or ""))
    injection_hits = [p.pattern for p in _PROMPT_INJECTION_PATTERNS if p.search(text)]
    eval_hits = [p.pattern for p in _DYNAMIC_EVAL_PATTERNS if p.search(text)]

    new_numbers: list[float] = []
    invalid_numbers = False
    if no_new_numbers:
        before_set: set[float] = set()
        for n in before_numbers:
            if isinstance(n, bool) or not isinstance(n, (int, float)) or not math.isfinite(float(n)):
                invalid_numbers = True
            else:
                before_set.add(round(float(n), 6))
        for n in after_numbers:
            if isinstance(n, bool) or not isinstance(n, (int, float)) or not math.isfinite(float(n)):
                invalid_numbers = True
                continue
            val = round(float(n), 6)
            if val not in before_set:
                new_numbers.append(val)

    ok = not injection_hits and not eval_hits and not new_numbers and not invalid_numbers
    return {
        "ok": ok,
        "prompt_injection_hits": injection_hits,
        "dynamic_eval_hits": eval_hits,
        "new_numbers": new_numbers,
        "invalid_numbers": invalid_numbers,
    }
