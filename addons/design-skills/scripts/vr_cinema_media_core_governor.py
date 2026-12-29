#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Clean-room governor for Wave CMC real-time VR Cinema Media Core contracts."""

from __future__ import annotations

ALLOWED_SPDX_COMPONENTS: dict[str, str] = {
    "androidx.media3:1.11.2": "Apache-2.0",
    "Depth-Anything-V2-Small": "Apache-2.0",
    "MiDaS-v3.1-small": "MIT",
    "snapdragon-gsr-v1-v2": "BSD-3-Clause",
    "FidelityFX-FSR-1.0": "MIT",
    "Anime4K-v4.0.1": "MIT",
    "steam-audio-v4.8.1": "Apache-2.0",
    "libmysofa-v1.3.5": "BSD-3-Clause",
    "SADIE-II-v2-2-KU100": "Apache-2.0",
}

FIREWALLED_COMPONENTS: frozenset[str] = frozenset({
    "Depth-Anything-V2-Base",
    "Depth-Anything-V2-Large",
    "Depth-Anything-V2-Giant",
    "Video-Depth-Anything-Base",
    "Video-Depth-Anything-Large",
    "DepthFlow-AGPL",
    "Tencent-DepthCrafter",
    "apple-ml-depth-pro",
    "vlc-android-gpl",
    "nextplayer-gpl",
    "openal-soft-lgpl",
    "MIT-KEMAR-1994",
    "PyAV-GPL-wheel",
})

REQUIRED_VIDEO_MIMES: frozenset[str] = frozenset({
    "video/*",
    "video/x-matroska",
    "application/x-matroska",
    "video/mp4",
    "video/webm",
    "application/octet-stream",
})


def validate_cmc_contract(spec: dict[str, object]) -> dict[str, object]:
    errors: list[str] = []
    deps = set(spec.get("components", ()))
    blocked = sorted(deps & FIREWALLED_COMPONENTS)
    if blocked:
        errors.append(f"firewalled_components:{','.join(blocked)}")
    unknown = sorted(deps - set(ALLOWED_SPDX_COMPONENTS) - FIREWALLED_COMPONENTS)
    if unknown:
        errors.append(f"unverified_components:{','.join(unknown)}")
    mimes = set(spec.get("registered_mimes", ()))
    missing_mimes = sorted(REQUIRED_VIDEO_MIMES - mimes)
    if missing_mimes:
        errors.append(f"missing_mimes:{','.join(missing_mimes)}")
    if not bool(spec.get("octet_stream_host_wildcard", False)):
        errors.append("octet_stream_requires_host_wildcard")
    if int(spec.get("multi_dot_pattern_depth", 0)) < 7:
        errors.append("multi_dot_pattern_depth_below_7")
    if float(spec.get("direct_cinema_launch_ms", 999.0)) > 400.0:
        errors.append("direct_launch_exceeds_400ms")
    if float(spec.get("format_detect_ms", 999.0)) > 50.0:
        errors.append("format_detect_exceeds_50ms")
    if float(spec.get("max_disparity_deg", 9.0)) > 1.5:
        errors.append("disparity_exceeds_1.5deg")
    if float(spec.get("max_flash_hz", 9.0)) > 3.0:
        errors.append("flash_exceeds_3.0hz")
    if int(spec.get("pcvr_peak_vram_mib", 9999)) > 4740:
        errors.append("pcvr_vram_exceeds_4740mib")
    if float(spec.get("true_peak_dbtp", 0.0)) > -1.0:
        errors.append("audio_true_peak_above_minus_1dbtp")
    if not bool(spec.get("ou_seam_uv_clamp", False)):
        errors.append("missing_ou_seam_uv_clamp")
    return {"ok": not errors, "errors": errors}
