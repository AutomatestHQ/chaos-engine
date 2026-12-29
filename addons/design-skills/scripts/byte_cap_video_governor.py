# SPDX-License-Identifier: MIT
"""Clean-room Byte-Capped Video & GIF Rate-Control Governor + ChaosByteCapBench (+0 B L1)."""
from __future__ import annotations

import math
import re
from collections.abc import Mapping
from typing import Any

DEFAULT_SAFETY_MARGIN = 0.965
DEFAULT_VFR_DRIFT_LIMIT_MS = 16.7
DEFAULT_LUFS_DRIFT_LIMIT_DB = 0.05
DEFAULT_TRUE_PEAK_CEIL_DBTP = -1.5
TEXT_CODE_BPPF_FLOOR = 0.045

CONTAINER_OVERHEAD_RATIO: dict[str, float] = {
    "mp4": 0.012, "mov": 0.015, "mkv": 0.008, "webm": 0.010, "gif": 0.025,
}
AUDIO_FLOOR_KBPS: dict[str, float] = {
    "speech_opus_floor": 48.0, "speech_aac_floor": 96.0, "none": 0.0,
}
_FIREWALLED_LIC_RE = re.compile(
    r"(?:^|[^A-Z0-9])(?:(?:L?GPL|AGPL)(?:[- ]?V?\d+(?:\.\d+)?)?"
    r"|CC-BY-(?:NC|SA|ND)|POLYFORM|SSPL|BUSL|FSL|NOASSERTION|UNKNOWN|ARR|PROPRIETARY)(?:$|[^A-Z0-9])",
    re.I,
)
_BLOCKED_REPOS = frozenset({"codeforreal1/compresso"})
_ALLOWED_HW_BACKENDS = frozenset({"nvenc_cuda", "hevc_nvenc", "cpu_x264", "cpu_svtav1"})


def _even(v: int) -> int:
    return max(2, int(v) & ~1)


def check_upstream_spdx_firewall(
    spdx_id: str,
    repo_name: str = "",
    *,
    auto_copy_clipboard: bool = False,
    clipboard_opt_in: bool = False,
    redistributes_static_encoder: bool = False,
) -> dict[str, Any]:
    reasons: list[str] = []
    norm_lic = spdx_id.strip()
    if repo_name.strip().lower() in _BLOCKED_REPOS:
        reasons.append(f"blocked_repo:{repo_name}")
    if not norm_lic or _FIREWALLED_LIC_RE.search(norm_lic):
        reasons.append(f"firewalled_license:{norm_lic or 'EMPTY'}")
    if redistributes_static_encoder:
        reasons.append("static_encoder_redistribution_blocked")
    if auto_copy_clipboard and not clipboard_opt_in:
        reasons.append("silent_clipboard_hijack_blocked")
    return {
        "allowed": not reasons,
        "spdx_id": norm_lic,
        "repo_name": repo_name,
        "auto_copy_clipboard": bool(auto_copy_clipboard and clipboard_opt_in),
        "reasons": reasons,
    }


def solve_byte_cap_plan(
    target_bytes: int,
    duration_s: float,
    src_w: int,
    src_h: int,
    src_fps: float,
    *,
    container: str = "mp4",
    audio_mode: str = "stream_copy_locked",
    audio_kbps: float = 192.0,
    codec: str = "h264",
    has_text_or_code: bool = False,
    hw_backend: str = "nvenc_cuda",
    safety_margin: float = DEFAULT_SAFETY_MARGIN,
) -> dict[str, Any]:
    if min(target_bytes, duration_s, src_w, src_h, src_fps) <= 0:
        raise ValueError("inputs must be positive")
    c = container.lower()
    if c not in CONTAINER_OVERHEAD_RATIO or hw_backend not in _ALLOWED_HW_BACKENDS:
        raise ValueError("unsupported container or hw_backend")
    if not (0.80 <= safety_margin <= 0.99):
        raise ValueError("safety_margin must be in [0.80, 0.99]")

    safe_bytes = math.floor(target_bytes * safety_margin)
    mux_bytes = math.ceil(safe_bytes * CONTAINER_OVERHEAD_RATIO[c])
    eff_akbps = float(audio_kbps) if audio_mode == "stream_copy_locked" else AUDIO_FLOOR_KBPS.get(audio_mode, 96.0)
    audio_bytes = math.ceil((eff_akbps * 1000.0 / 8.0) * duration_s)
    video_bytes = safe_bytes - mux_bytes - audio_bytes
    if video_bytes <= 0:
        raise ValueError("audio+mux exceed safe_target_bytes; split clip")

    video_bps = math.floor(video_bytes * 8.0 / duration_s)
    fps_list = [float(src_fps)] + ([30.0] if src_fps > 30.0 else [])
    if not has_text_or_code and min(fps_list) > 24.0:
        fps_list.append(24.0)

    min_bppf = TEXT_CODE_BPPF_FLOOR if has_text_or_code else 0.030
    chosen = None
    for s in (1.0, 0.85, 0.75, 2.0 / 3.0, 0.5):
        w, h = _even(round(src_w * s)), _even(round(src_h * s))
        if has_text_or_code and max(src_w, src_h) >= 1280 and (max(w, h) < 1280 or min(w, h) < 720):
            continue
        for fps in fps_list:
            bppf = video_bps / max(1.0, float(w * h) * fps)
            if bppf >= min_bppf:
                chosen = (w, h, fps, bppf)
                break
        if chosen:
            break
    if chosen is None:
        s_w = 0.5 if not has_text_or_code else max(0.5, 1280.0 / max(src_w, src_h))
        s_h = 0.5 if not has_text_or_code else max(0.5, 720.0 / max(src_h, src_w))
        w, h, fps = _even(round(src_w * s_w)), _even(round(src_h * s_h)), fps_list[-1]
        chosen = (w, h, fps, video_bps / max(1.0, float(w * h) * fps))

    w, h, fps, bppf = chosen
    return {
        "target_bytes": target_bytes, "safe_target_bytes": safe_bytes, "safety_margin": safety_margin,
        "container": c, "codec": codec, "audio_mode": audio_mode,
        "audio_stream_copy": audio_mode == "stream_copy_locked", "audio_kbps": eff_akbps,
        "mux_overhead_bytes": mux_bytes, "audio_bytes": audio_bytes,
        "video_bytes_budget": video_bytes, "video_bps": video_bps,
        "width": w, "height": h, "fps": round(fps, 3), "bppf": round(bppf, 5),
        "hw_backend": hw_backend, "hw_zero_copy_pipeline": hw_backend in ("nvenc_cuda", "hevc_nvenc"),
        "retry_min_scale": 0.72, "retry_max_scale": 0.96,
        "suggest_split_chapters": bool(has_text_or_code and bppf < TEXT_CODE_BPPF_FLOOR),
    }


def evaluate_byte_cap_bench(
    metrics: Mapping[str, Any],
    cap_bytes: int,
    *,
    vmaf_floor: float = 85.0,
    text_ocr_floor: float = 0.92,
    lufs_drift_limit_db: float = DEFAULT_LUFS_DRIFT_LIMIT_DB,
    true_peak_ceil_dbtp: float = DEFAULT_TRUE_PEAK_CEIL_DBTP,
    vfr_drift_limit_ms: float = DEFAULT_VFR_DRIFT_LIMIT_MS,
) -> dict[str, Any]:
    out_bytes = int(metrics.get("output_bytes", -1))
    gates = {
        "cap_compliance": 0 < out_bytes <= cap_bytes,
        "vmaf_quality": float(metrics.get("vmaf", -1.0)) >= vmaf_floor,
        "ui_text_ocr_recall": float(metrics.get("ui_text_ocr_recall", -1.0)) >= text_ocr_floor,
        "audio_master_lock": (
            abs(float(metrics.get("audio_lufs_drift_db", 99.0))) <= lufs_drift_limit_db
            and float(metrics.get("true_peak_dbtp", 99.0)) <= true_peak_ceil_dbtp
            and bool(metrics.get("audio_channels_preserved", True))
        ),
        "vfr_pts_stability": float(metrics.get("vfr_max_pts_drift_ms", 999.0)) <= vfr_drift_limit_ms,
    }
    return {
        "passed": all(gates.values()),
        "gates": gates,
        "failed_gates": [k for k, v in gates.items() if not v],
        "overshoot_bytes": max(0, out_bytes - cap_bytes),
    }
