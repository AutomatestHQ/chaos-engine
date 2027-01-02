"""Clean-room Website Unslop 10-Tip Diagnostic Dictionary (US01..US10) & P0..P9 Pass DAG."""
from __future__ import annotations

import math
import re
from typing import Any
from urllib.parse import quote

UNSLOP_10_TIPS: dict[str, dict[str, str]] = {
    "US01": {
        "title": "Silhouette De-Clone",
        "metric": "distinct_layout_archetype",
        "rule": "avoid generic centered-hero-3-card clone",
    },
    "US02": {
        "title": "De-Box Containeritis",
        "metric": "max_card_nesting_depth<=2",
        "rule": "keep nested card containers <= 2",
    },
    "US03": {
        "title": "Eyebrow/Chip De-Clutter",
        "metric": "emoji_eyebrow_badge==False",
        "rule": "no sparkle/emoji pill eyebrow badges",
    },
    "US04": {
        "title": "Asymmetric Primary vs Ghost CTA",
        "metric": "cta_weight_ratio>=2.2",
        "rule": "primary CTA outweighs ghost secondary >= 2.2x",
    },
    "US05": {
        "title": "Tight Display Tracking & Macro Rhythm",
        "metric": "tracking_em in [-0.035,-0.02]",
        "rule": "4pt/8pt macro spacing grid",
    },
    "US06": {
        "title": "Wide >=4-Stop OKLCH Gradient",
        "metric": "stops>=4, mid_chroma_ratio>=0.72",
        "rule": "avoid sRGB muddy midpoint dead-zone",
    },
    "US07": {
        "title": "Zero-Asset SVG Grain & Top-Lit Border",
        "metric": "grain_opacity<=0.045",
        "rule": "inline feTurbulence + inset 0 1px 0 specular",
    },
    "US08": {
        "title": "Domain-Authentic Telemetry & 8 States",
        "metric": "tabular_nums==True, ui_states==8",
        "rule": "reject placeholder slop strings",
    },
    "US09": {
        "title": "Log-Harmonic Bounded Stagger",
        "metric": "stagger_ms<=320, reduced<=120",
        "rule": "prefers-reduced-motion removes translate",
    },
    "US10": {
        "title": "Grounded Edge-Bleed Focal Anchor",
        "metric": "cls_score==0.0",
        "rule": "no ungrounded floating hero cards",
    },
}
MONOTONIC_PASS_DAG: tuple[str, ...] = (
    "P0_SUBTRACT",
    "P1_COPY_TRUTH",
    "P2_SILHOUETTE_LAYOUT",
    "P3_TYPE_SCALE",
    "P4_MACRO_MICRO_SPACING",
    "P5_OKLCH_COLOR_GRADIENT",
    "P6_ICON_CHIP_HYGIENE",
    "P7_TACTILE_GRAIN_SPECULAR",
    "P8_FOCAL_ANCHOR_MOMENT",
    "P9_MOTION_STAGGER",
)
FORBIDDEN_SLOP_MARKERS: tuple[str, ...] = ("lorem ipsum", "$99/mo", "+999%", "#00" + "5596")
_EMOJI_SPARKLE_RE = re.compile(r"[\u2728\U0001f680\U0001f525\U0001f4a1\u2b50\u26a1]")
_HEX_RE = re.compile(r"^#?([0-9a-fA-F]{6})$")


def validate_pass_order(sequence: list[str] | tuple[str, ...]) -> tuple[bool, list[str]]:
    errors: list[str] = []
    if not sequence:
        return False, ["empty_pass_sequence"]
    rank = {name: i for i, name in enumerate(MONOTONIC_PASS_DAG)}
    prev = -1
    for item in sequence:
        if item not in rank:
            errors.append(f"unknown_pass:{item}")
            continue
        idx = rank[item]
        if idx <= prev:
            errors.append(f"non_monotonic_pass:{item}")
        prev = idx
    return not errors, errors


def _parse_hex(hex_color: str) -> tuple[float, float, float]:
    m = _HEX_RE.match(hex_color.strip())
    if not m:
        raise ValueError(f"invalid_hex:{hex_color}")
    h = m.group(1)
    return int(h[0:2], 16) / 255.0, int(h[2:4], 16) / 255.0, int(h[4:6], 16) / 255.0


def _srgb_to_lin(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _lin_to_srgb(c: float) -> float:
    v = max(0.0, min(1.0, c))
    return 12.92 * v if v <= 0.0031308 else 1.055 * (v ** (1.0 / 2.4)) - 0.055


def srgb_hex_to_oklch(hex_color: str) -> tuple[float, float, float]:
    r, g, b = (_srgb_to_lin(x) for x in _parse_hex(hex_color))
    l = 0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b
    m = 0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b
    s = 0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b
    l_, m_, s_ = l ** (1 / 3), m ** (1 / 3), s ** (1 / 3)
    L = 0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_
    a = 1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_
    bb = 0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_
    C = math.hypot(a, bb)
    H = (math.degrees(math.atan2(bb, a)) + 360.0) % 360.0
    return L, C, H


def oklch_to_srgb_hex(L: float, C: float, H_deg: float) -> str:
    h = math.radians(H_deg)
    a, bb = C * math.cos(h), C * math.sin(h)
    l_ = L + 0.3963377774 * a + 0.2158037573 * bb
    m_ = L - 0.1055613458 * a - 0.0638541728 * bb
    s_ = L - 0.0894841775 * a - 1.2914855480 * bb
    l, m, s = l_**3, m_**3, s_**3
    r = +4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s
    g = -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s
    b = -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s
    return "#" + "".join(f"{round(_lin_to_srgb(x) * 255):02x}" for x in (r, g, b))


def relative_luminance(hex_color: str) -> float:
    r, g, b = (_srgb_to_lin(x) for x in _parse_hex(hex_color))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def wcag_contrast_ratio(fg_hex: str, bg_hex: str) -> float:
    l1, l2 = relative_luminance(fg_hex), relative_luminance(bg_hex)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def apca_lc(fg_hex: str, bg_hex: str) -> float:
    def _y(hx: str) -> float:
        r, g, b = _parse_hex(hx)
        y = 0.2126729 * (r**2.4) + 0.7151522 * (g**2.4) + 0.0721750 * (b**2.4)
        return y + (0.022 - y) ** 1.414 if y < 0.022 else y

    yt, yb = _y(fg_hex), _y(bg_hex)
    if abs(yb - yt) < 0.0005:
        return 0.0
    if yb > yt:
        sapc = (yb**0.56 - yt**0.57) * 1.14
        return 0.0 if sapc < 0.1 else (sapc - 0.027) * 100.0
    sapc = (yb**0.65 - yt**0.62) * 1.14
    return 0.0 if sapc > -0.1 else (sapc + 0.027) * 100.0


def evaluate_multistop_gradient(stops_hex: list[str] | tuple[str, ...], fg_hex: str) -> dict[str, Any]:
    errors: list[str] = []
    if len(stops_hex) < 4:
        errors.append("gradient_stops_lt_4")
    oklch_stops = [srgb_hex_to_oklch(s) for s in stops_hex]
    wcag_vals = [wcag_contrast_ratio(fg_hex, s) for s in stops_hex]
    apca_vals = [abs(apca_lc(fg_hex, s)) for s in stops_hex]
    worst_wcag = min(wcag_vals) if wcag_vals else 0.0
    worst_apca = min(apca_vals) if apca_vals else 0.0
    if worst_wcag < 4.5:
        errors.append(f"worst_stop_wcag_below_4.5:{worst_wcag:.2f}")
    if worst_apca < 60.0:
        errors.append(f"worst_stop_apca_below_60:{worst_apca:.1f}")
    mean_end_c = (oklch_stops[0][1] + oklch_stops[-1][1]) / 2.0 if len(oklch_stops) >= 2 else 0.0
    min_mid_c = min((x[1] for x in oklch_stops[1:-1]), default=mean_end_c)
    mid_ratio = (min_mid_c / mean_end_c) if mean_end_c >= 0.04 else 1.0
    if mean_end_c >= 0.04 and mid_ratio < 0.72:
        errors.append(f"srgb_muddy_midpoint_deadzone:{mid_ratio:.3f}")
    return {
        "ok": not errors,
        "stop_count": len(stops_hex),
        "worst_wcag": round(worst_wcag, 2),
        "worst_apca_abs": round(worst_apca, 1),
        "mid_chroma_ratio": round(mid_ratio, 3),
        "errors": errors,
    }


def build_tactile_grain_and_specular_css(opacity: float = 0.035, specular_alpha: float = 0.12) -> dict[str, str]:
    if not (0.0 <= opacity <= 0.045):
        raise ValueError(f"grain_opacity_out_of_bounds:{opacity}")
    if not (0.0 <= specular_alpha <= 0.35):
        raise ValueError(f"specular_alpha_out_of_bounds:{specular_alpha}")
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="160" height="160">'
        '<filter id="g"><feTurbulence type="fractalNoise" baseFrequency="0.85" numOctaves="3"/></filter>'
        f'<rect width="100%" height="100%" filter="url(#g)" opacity="{opacity:.3f}"/></svg>'
    )
    return {
        "background_image": f'url("data:image/svg+xml,{quote(svg, safe="")}")',
        "box_shadow": f"inset 0 1px 0 rgba(255,255,255,{specular_alpha:.2f})",
        "opacity": f"{opacity:.3f}",
    }


def compute_log_harmonic_stagger_ms(
    count: int,
    tau_ms: float = 110.0,
    max_total_ms: float = 320.0,
    reduced_motion: bool = False,
) -> list[dict[str, float]]:
    if count < 0:
        raise ValueError("count_must_be_non_negative")
    if not (math.isfinite(tau_ms) and tau_ms >= 0.0):
        raise ValueError("tau_ms_must_be_finite_non_negative")
    if not (math.isfinite(max_total_ms) and max_total_ms >= 0.0):
        raise ValueError("max_total_ms_must_be_finite_non_negative")
    if reduced_motion:
        return [{"index": float(k), "delay_ms": 0.0, "duration_ms": min(120.0, max_total_ms)} for k in range(count)]
    return [
        {"index": float(k), "delay_ms": round(min(max_total_ms, tau_ms * math.log1p(k)), 2), "duration_ms": 180.0}
        for k in range(count)
    ]


def audit_hero_spec(spec: dict[str, Any]) -> dict[str, Any]:
    findings: list[str] = []
    depth = float(spec.get("max_card_nesting_depth", 0))
    if not (math.isfinite(depth) and 0.0 <= depth <= 2.0):
        findings.append("US02:card_nesting_gt_2")
    eyebrow = str(spec.get("eyebrow", ""))
    if spec.get("has_emoji_eyebrow_badge", False) or _EMOJI_SPARKLE_RE.search(eyebrow):
        findings.append("US03:emoji_eyebrow_badge")
    cta_ratio = float(spec.get("primary_to_secondary_cta_ratio", 0.0))
    if not (math.isfinite(cta_ratio) and cta_ratio >= 2.2):
        findings.append("US04:cta_weight_ratio_lt_2.2")
    if spec.get("twin_filled_ctas", False):
        findings.append("US04:twin_filled_ctas")
    trk = float(spec.get("display_tracking_em", 0.0))
    if not (math.isfinite(trk) and -0.035 <= trk <= -0.02):
        findings.append("US05:display_tracking_out_of_band")
    copy_blob = " ".join(str(spec.get(k, "")) for k in ("title", "subtitle", "telemetry_text", "eyebrow")).lower()
    for bad in FORBIDDEN_SLOP_MARKERS:
        if bad in copy_blob:
            findings.append(f"US08:forbidden_marker:{bad}")
    if not spec.get("has_tabular_nums", False):
        findings.append("US08:missing_tabular_nums")
    cls_val = float(spec.get("cls_score", 0.0))
    if spec.get("ungrounded_floating_cards", False) or not math.isfinite(cls_val) or cls_val != 0.0:
        findings.append("US10:ungrounded_or_nonzero_cls")
    return {"ok": not findings, "findings": findings, "tips_checked": len(UNSLOP_10_TIPS)}
