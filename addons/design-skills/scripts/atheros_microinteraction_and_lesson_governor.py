# SPDX-License-Identifier: MIT
"""Clean-room Tri-Viewport Visual Lesson & 25-Micro-Interaction Physics/WCAG Governor (+0 B L1)."""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Mapping

HARD_FIREWALLED_SOURCES = frozenset({
    "learning.atheros.ai",
    "atheros.ai",
    "atheros-pass",
    "atheros-builder",
    "atherosai/ui",
    "noassertion",
    "gsap",
    "transitions.dev",
    "lottie-eval",
    "motion-plus",
})
ALLOWED_SPDX = frozenset({"MIT", "Apache-2.0", "BSD-3-Clause", "CC0-1.0"})
COMPOSITOR_PROPS = frozenset({
    "transform",
    "opacity",
    "clip-path",
    "filter",
    "grid-template-rows",
    "stroke-dashoffset",
})
LAYOUT_THRASH_PROPS = frozenset({
    "all",
    "height",
    "width",
    "top",
    "left",
    "right",
    "bottom",
    "margin",
    "padding",
})
VIEWPORT_SPECS = {
    "reel": (1080, 1920, (540, 960)),
    "square": (1080, 1080, (540, 540)),
    "landscape": (1920, 1080, (960, 540)),
}
INTERACTION_CATALOG: dict[str, dict[str, object]] = {
    "accordion": {"wcag": "2.1.1", "rtl_mirror": False, "path_gesture": False},
    "bell_ring": {"wcag": "2.3.1", "rtl_mirror": False, "path_gesture": False},
    "liquid_tabs": {"wcag": "2.1.1", "rtl_mirror": True, "path_gesture": False},
    "dynamic_island": {"wcag": "4.1.3", "rtl_mirror": True, "path_gesture": False},
    "velocity_slider": {"wcag": "2.5.7", "rtl_mirror": True, "path_gesture": False},
    "voice_record": {"wcag": "2.5.1", "rtl_mirror": True, "path_gesture": False},
    "reaction_pick": {"wcag": "2.5.1", "rtl_mirror": True, "path_gesture": False},
    "toast_stack": {"wcag": "2.2.1", "rtl_mirror": True, "path_gesture": False},
    "pull_to_refresh": {"wcag": "2.5.1", "rtl_mirror": False, "path_gesture": True},
    "drag_to_reorder": {"wcag": "2.5.7", "rtl_mirror": False, "path_gesture": True},
    "pattern_unlock": {"wcag": "2.5.1", "rtl_mirror": False, "path_gesture": True},
    "undo_countdown": {"wcag": "2.2.1", "rtl_mirror": True, "path_gesture": False},
    "slide_to_confirm": {"wcag": "2.5.1", "rtl_mirror": True, "path_gesture": True},
    "typing_bubble": {"wcag": "2.3.1", "rtl_mirror": True, "path_gesture": False},
    "tilt_card": {"wcag": "2.5.4", "rtl_mirror": False, "path_gesture": False},
    "long_press_menu": {"wcag": "2.5.1", "rtl_mirror": True, "path_gesture": True},
    "battery_charge": {"wcag": "1.4.1", "rtl_mirror": True, "path_gesture": False},
    "streak_flame": {"wcag": "2.3.1", "rtl_mirror": True, "path_gesture": False},
    "command_palette": {"wcag": "2.1.1", "rtl_mirror": True, "path_gesture": False},
    "swipe_to_delete": {"wcag": "2.5.1", "rtl_mirror": True, "path_gesture": True},
    "ai_thinking_states": {"wcag": "4.1.3", "rtl_mirror": True, "path_gesture": False},
    "streaming_token_cursor": {"wcag": "2.3.1", "rtl_mirror": True, "path_gesture": False},
    "tool_call_capsule": {"wcag": "4.1.3", "rtl_mirror": True, "path_gesture": False},
    "citation_preview_pill": {"wcag": "2.1.1", "rtl_mirror": True, "path_gesture": False},
    "high_friction_approval_gate": {"wcag": "2.5.1", "rtl_mirror": True, "path_gesture": True},
}


@dataclass(frozen=True)
class MicroInteractionSpec:
    pattern_id: str
    animated_props: tuple[str, ...]
    has_single_pointer_alt: bool
    has_reduced_motion_fallback: bool
    rtl_logical: bool
    pause_on_focus_or_hover: bool = True
    max_tilt_deg: float = 0.0
    showcase_waiver: bool = False


def verify_cleanroom_provenance(source_id: str, spdx_license: str, copied_lines: int) -> list[str]:
    errors: list[str] = []
    low = source_id.strip().lower()
    if copied_lines != 0:
        errors.append("COPIED_UPSTREAM_LINES_FORBIDDEN")
    if any(tok in low for tok in HARD_FIREWALLED_SOURCES):
        errors.append("HARD_FIREWALLED_SOURCE")
    if spdx_license not in ALLOWED_SPDX:
        errors.append("NON_PERMISSIVE_SPDX")
    return errors


def audit_microinteraction(spec: MicroInteractionSpec) -> list[str]:
    if spec.pattern_id not in INTERACTION_CATALOG:
        return ["UNKNOWN_PATTERN_ID"]
    meta = INTERACTION_CATALOG[spec.pattern_id]
    errors: list[str] = []
    for prop in spec.animated_props:
        p = prop.strip().lower()
        if p in LAYOUT_THRASH_PROPS or p not in COMPOSITOR_PROPS:
            errors.append(f"LAYOUT_THRASH_PROP:{p}")
    if (meta["path_gesture"] or meta["wcag"] in {"2.5.1", "2.5.7"}) and not spec.has_single_pointer_alt:
        errors.append("WCAG_SINGLE_POINTER_FALLBACK_MISSING")
    if meta["wcag"] == "2.2.1" and not spec.pause_on_focus_or_hover:
        errors.append("WCAG_221_TIMING_PAUSE_MISSING")
    if meta["rtl_mirror"] and not spec.rtl_logical:
        errors.append("RTL_LOGICAL_MIRROR_REQUIRED")
    if not spec.has_reduced_motion_fallback:
        errors.append("REDUCED_MOTION_FALLBACK_REQUIRED")
    if spec.pattern_id == "tilt_card":
        if not spec.showcase_waiver:
            errors.append("TILT_CARD_UTILITY_WAIVER_REQUIRED")
        if not math.isfinite(spec.max_tilt_deg) or abs(spec.max_tilt_deg) > 6.0:
            errors.append("TILT_ANGLE_EXCEEDS_6DEG_CAP")
    return errors


def validate_tri_viewport_stage(
    formats: Mapping[str, tuple[int, int, tuple[int, int]]], pure_css_theme: bool
) -> list[str]:
    errors: list[str] = []
    if not pure_css_theme:
        errors.append("PURE_CSS_THEME_TOGGLE_REQUIRED")
    for fmt, expected in VIEWPORT_SPECS.items():
        if formats.get(fmt) != expected:
            errors.append(f"VIEWPORT_MISMATCH:{fmt}")
    return errors
