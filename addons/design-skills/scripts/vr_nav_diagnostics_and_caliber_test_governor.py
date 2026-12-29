# SPDX-License-Identifier: MIT
"""Clean-room Wave CVX Mobile/VR Predictive-Back, Zero-PII Ring-Diagnostics & 4-Layer Test Governor.

Provenance:
- Clean-room implementation (0 copied lines, +0 third-party dependencies, +0 B L1 budget growth).
- Permissive specs & clean-room references:
  * Google Cardboard SDK v1.36.0 (Apache-2.0, googlevr/cardboard, trademark excluded)
  * Khronos OpenXR SDK 1.1.67 & OpenXR-CTS 1.1.65.0 (Apache-2.0, KhronosGroup/OpenXR-CTS)
  * Godot Engine 4.8 & godot-xr-tools v4.5.2 (MIT / CC0, GodotVR/godot-xr-tools)
  * Android XR Spatial UI, Predictive Back & ApplicationExitInfo API 29-36 specs
  * W3C WCAG 2.2 AA & WCAG 2.3.1 / ITU-R BT.1702 photosensitive safety thresholds
- Hard-firewalled upstreams (0 lines, 0 linking, 0 dynamic imports):
  * Igalia/wolvic (MPL-2.0), chiaki-ng (AGPL-3.0), thedivergentai/godot-platform-vr (LGPL-3.0),
    proprietary Firebase Crashlytics / closed telemetry SDKs.
"""

from __future__ import annotations

from dataclasses import dataclass

SCHEMA_VERSION = "cvx-vr-nav-diag-test-governor/v1"
BANNED_SAPPHIRE_HEX = "#005596"
BANNED_LEGACY_HEXES: frozenset[str] = frozenset({"#005596", "#F2F7FC", "#FFB547"})
FIREWALLED_REPOS: frozenset[str] = frozenset({
    "igalia/wolvic",
    "streetpea/chiaki-ng",
    "chiaki-ng/chiaki-ng",
    "thedivergentai/godot-platform-vr",
})
FIREWALLED_LICENSES: frozenset[str] = frozenset({
    "AGPL-3.0",
    "AGPL-3.0-ONLY",
    "AGPL-3.0-OR-LATER",
    "GPL-2.0",
    "GPL-3.0",
    "GPL-3.0-ONLY",
    "GPL-3.0-OR-LATER",
    "LGPL-3.0",
    "MPL-2.0",
    "SSPL-1.0",
    "PROPRIETARY",
})

EDGE_SWIPE_MAX_GUTTER_DP = 28.0
EDGE_SWIPE_MIN_DX_DY_RATIO = 1.8
BACK_DEDUP_WINDOW_MS = 180
EXIT_CONFIRM_WINDOW_MS = 2_200
MAX_STEREO_HUD_DISPARITY_DEG = 1.5
MAX_WCAG_231_FLASH_HZ = 3.0
MIN_SPATIAL_TARGET_DP = 56.0
MIN_ANDROID_TOUCH_DP = 48.0
DEFAULT_HUD_FOCAL_DEPTH_M = 1.75
MAX_PROCESS_SUMMARY_BYTES = 128
MAX_TRACE_CAPTURE_BYTES = 65_536
MAX_ROG_VRAM_MIB = 4_740
MIN_JACOCO_COVERAGE_PCT = 92.0


@dataclass(frozen=True)
class GovernorVerdict:
    passed: bool
    schema: str
    reasons: tuple[str, ...]


def audit_cleanroom_provenance(
    license_spdx: str,
    upstream_repo: str = "",
    *,
    uses_cloud_crash_sdk: bool = False,
) -> GovernorVerdict:
    """Fails closed on copyleft/MPL/proprietary VR or telemetry upstreams."""
    reasons: list[str] = []
    norm_lic = (license_spdx or "").strip().upper()
    norm_repo = (upstream_repo or "").strip().lower()
    if not norm_lic or norm_lic in FIREWALLED_LICENSES or any(
        tok in norm_lic for tok in ("AGPL", "GPL", "MPL", "SSPL", "CC-BY-NC", "CC-BY-SA", "PROPRIETARY")
    ):
        reasons.append("firewalled_spdx_license")
    if norm_repo in FIREWALLED_REPOS:
        reasons.append("firewalled_upstream_repository")
    if uses_cloud_crash_sdk:
        reasons.append("cloud_telemetry_sdk_forbidden_zero_pii")
    return GovernorVerdict(len(reasons) == 0, SCHEMA_VERSION, tuple(reasons))


def audit_vr_ux_and_test_contract(
    *,
    manifest_predictive_back_enabled: bool,
    uses_os_mono_toast_in_vr: bool,
    gutter_dp: float,
    dedup_ms: int,
    exit_window_ms: int,
    stereo_toast_disparity_deg: float,
    hud_focal_depth_m: float,
    spatial_hit_target_dp: float,
    flash_rate_hz: float,
    jacoco_line_pct: float,
    rog_vram_mib: int,
    palette_hexes: tuple[str, ...],
    tested_font_scales: tuple[int, ...],
    recreates_activity_on_theme_switch: bool,
) -> GovernorVerdict:
    """Validates Wave CVX navigation, diagnostics, Caliber v2.1 UX, and 4-layer VR test gates."""
    reasons: list[str] = []
    if not manifest_predictive_back_enabled:
        reasons.append("missing_enable_on_back_invoked_callback")
    if uses_os_mono_toast_in_vr:
        reasons.append("os_mono_toast_causes_binocular_rivalry")
    if gutter_dp <= 0.0 or gutter_dp > EDGE_SWIPE_MAX_GUTTER_DP:
        reasons.append("edge_gutter_dp_out_of_bounds")
    if dedup_ms < BACK_DEDUP_WINDOW_MS:
        reasons.append("back_dedup_window_below_180ms")
    if not (1_500 <= exit_window_ms <= 3_500):
        reasons.append("exit_confirm_window_out_of_ergonomic_range")
    if abs(stereo_toast_disparity_deg) > MAX_STEREO_HUD_DISPARITY_DEG:
        reasons.append("stereo_toast_disparity_exceeds_1_5_deg")
    if not (0.75 <= hud_focal_depth_m <= 5.0):
        reasons.append("hud_focal_depth_outside_android_xr_comfort_band")
    if spatial_hit_target_dp < MIN_SPATIAL_TARGET_DP:
        reasons.append("spatial_hit_target_below_56dp")
    if flash_rate_hz > MAX_WCAG_231_FLASH_HZ:
        reasons.append("wcag_231_flash_rate_exceeded")
    if jacoco_line_pct < MIN_JACOCO_COVERAGE_PCT:
        reasons.append("jacoco_coverage_below_92_pct")
    if rog_vram_mib > MAX_ROG_VRAM_MIB:
        reasons.append("rog_vram_exceeds_4740_mib_ceiling")
    for hx in palette_hexes:
        if hx.strip().upper() in BANNED_LEGACY_HEXES:
            reasons.append(f"banned_caliber_hex:{hx.strip().upper()}")
    if 100 not in tested_font_scales or 125 not in tested_font_scales:
        reasons.append("missing_100_or_125_pct_os_font_scale_e2e")
    if recreates_activity_on_theme_switch:
        reasons.append("theme_switch_must_apply_in_place_without_recreate")
    return GovernorVerdict(len(reasons) == 0, SCHEMA_VERSION, tuple(reasons))
