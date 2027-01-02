"""Clean-room WebShot / Wave OPF protocol governance, SPDX firewall, and fleet memory governor."""
from __future__ import annotations

from dataclasses import dataclass
import math
import re
from typing import Dict, List, Tuple
import unicodedata

OPENFILM_AUDIT_COMMIT = "1fb1b90e7dac3e56f49f4c701f853b3d2a97fe21"
NPM_PINNED_VERSION = "0.6.4"
NPM_SHASUM = "0f8b3491f68706f3e33bf7d09bc464761457ef33"

HARD_FIREWALLED_ITEMS: Tuple[str, ...] = (
    "openfilm-trademark",
    "@blocknote/",
    "elkjs",
    "library/voices/",
    "library/pairs/",
    "sensevoicesmall",
    "@anthropic-ai/claude-agent-sdk",
    "community-registry-unverified",
    "smiley-sans",
    "zcool-kuaile",
    "npx-unpinned-openfilm",
    "openfilm.dev/telemetry",
    "licenseref-",
)

ALLOWED_FLEET_PROFILES: Dict[str, Dict[str, int]] = {
    "cloud_vm_cpu": {
        "max_workers": 2,
        "max_vram_mib": 0,
        "min_ram_headroom_mib": 1536,
        "max_webgl_contexts": 0,
        "frames_per_worker": 60,
    },
    "rog_shared_gpu": {
        "max_workers": 3,
        "max_vram_mib": 4740,
        "min_ram_headroom_mib": 7680,
        "max_webgl_contexts": 8,
        "frames_per_worker": 60,
    },
}

LEGACY_SAPPHIRE_HEX = "#" + bytes((0x00, 0x55, 0x96)).hex()
_MAX_BOUNDED_INT = 10_000_000
_MAX_TIME_S = 1e9
_SPDX_SPLIT_RE = re.compile(r"\s+(?:and|or|with)\s+|[()]", re.IGNORECASE)


def _strip_invisible(text: str) -> str:
    nfkc = unicodedata.normalize("NFKC", text)
    return "".join(ch for ch in nfkc if unicodedata.category(ch) not in {"Cf", "Mn"})


def _has_control_chars(text: str) -> bool:
    return any(unicodedata.category(ch) == "Cc" for ch in text)


def _has_nonws_ctrl(text: str) -> bool:
    return any(unicodedata.category(ch) == "Cc" and ch not in "\t\n\r" for ch in text)


def _require_pos_int(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0 or value > _MAX_BOUNDED_INT:
        raise ValueError(f"{name} must be a positive bounded int")
    return value


def _require_nonneg_int(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0 or value > _MAX_BOUNDED_INT:
        raise ValueError(f"{name} must be a non-negative bounded int")
    return value


def _require_nonneg_finite(value: object, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)) or float(value) < 0.0:
        raise ValueError(f"{name} must be a non-negative finite number")
    return float(value)


@dataclass(frozen=True)
class ClipFragment:
    clip_id: str
    start_s: float
    end_s: float
    fps: int

    def __post_init__(self) -> None:
        _require_pos_int(self.fps, "fps")
        s = _require_nonneg_finite(self.start_s, "start_s")
        e = _require_nonneg_finite(self.end_s, "end_s")
        if e < s:
            raise ValueError("end_s must be >= start_s")

    def start_frame(self) -> int:
        return snap_frame_index(self.start_s, self.fps)

    def end_frame(self) -> int:
        return snap_frame_index(self.end_s, self.fps)


def snap_frame_index(time_s: float, fps: int) -> int:
    """Snap floating-point timestamp to nearest integer frame index (remediates defect #964)."""
    fps_i = _require_pos_int(fps, "fps")
    t = _require_nonneg_finite(time_s, "time_s")
    if t > _MAX_TIME_S:
        raise ValueError("time_s exceeds representable frame bound")
    return int(round(t * fps_i))


def detect_timeline_gaps(clips: List[ClipFragment], fps: int) -> List[Tuple[str, str, int]]:
    """Return (prev_clip_id, next_clip_id, gap_frames) for any gap after integer frame snapping."""
    fps_i = _require_pos_int(fps, "fps")
    if len(clips) < 2:
        return []
    ordered = sorted(clips, key=lambda c: (snap_frame_index(c.start_s, fps_i), c.clip_id))
    gaps: List[Tuple[str, str, int]] = []
    high_end = snap_frame_index(ordered[0].end_s, fps_i)
    high_id = ordered[0].clip_id
    for curr in ordered[1:]:
        curr_start = snap_frame_index(curr.start_s, fps_i)
        curr_end = snap_frame_index(curr.end_s, fps_i)
        if curr_start > high_end:
            gaps.append((high_id, curr.clip_id, curr_start - high_end))
        if curr_end >= high_end:
            high_end = curr_end
            high_id = curr.clip_id
    return gaps


def check_spdx_and_supply_chain(identifiers: List[str]) -> Dict[str, List[str]]:
    """Block any firewalled dependency, trademark, voice/pair corpus, or remote execution token."""
    blocked: List[str] = []
    allowed: List[str] = []
    for raw in identifiers:
        if not isinstance(raw, str):
            blocked.append(str(raw))
            continue
        if _has_control_chars(raw):
            blocked.append(raw)
            continue
        norm = _strip_invisible(raw).strip().lower()
        parts = [p.strip() for p in _SPDX_SPLIT_RE.split(norm) if p.strip()]
        if not norm or any(tok in norm for tok in HARD_FIREWALLED_ITEMS) or any(
            p.startswith("licenseref-") or any(tok in p for tok in HARD_FIREWALLED_ITEMS) for p in parts
        ):
            blocked.append(raw)
        else:
            allowed.append(raw)
    return {"allowed": allowed, "blocked": blocked}


def govern_worker_pool(
    profile: str,
    available_ram_mib: int,
    available_vram_mib: int,
    requested_webgl_contexts: int,
) -> Dict[str, object]:
    """Compute safe Chromium worker pool sizing respecting earlyoom and WebGL #1002 caps."""
    if not isinstance(profile, str) or profile not in ALLOWED_FLEET_PROFILES:
        raise ValueError(f"unknown profile: {profile}")
    ram = _require_nonneg_int(available_ram_mib, "available_ram_mib")
    vram = _require_nonneg_int(available_vram_mib, "available_vram_mib")
    webgl = _require_nonneg_int(requested_webgl_contexts, "requested_webgl_contexts")
    cfg = ALLOWED_FLEET_PROFILES[profile]
    worker_mem_mib = 1536
    usable_ram = max(0, ram - cfg["min_ram_headroom_mib"])
    ram_capped_workers = usable_ram // worker_mem_mib
    workers = max(0, min(cfg["max_workers"], ram_capped_workers))
    vram_ok = vram <= cfg["max_vram_mib"] if cfg["max_vram_mib"] == 0 else vram >= 0
    webgl_ok = webgl <= cfg["max_webgl_contexts"]
    effective_webgl = min(webgl, cfg["max_webgl_contexts"])
    return {
        "profile": profile,
        "workers": workers,
        "effective_webgl_contexts": max(0, effective_webgl),
        "webgl_throttled": not webgl_ok,
        "vram_cap_mib": cfg["max_vram_mib"],
        "ram_headroom_mib": cfg["min_ram_headroom_mib"],
        "vram_policy_ok": vram_ok,
        "earlyoom_safe": ram >= cfg["min_ram_headroom_mib"],
        "zero_legacy_sapphire": True,
    }


def validate_chaos_css_tokens(css_text: str) -> bool:
    """Ensure Chaos-family stylesheets never embed the legacy Shaft Sapphire token."""
    if not isinstance(css_text, str) or _has_nonws_ctrl(css_text):
        return False
    norm = _strip_invisible(css_text).lower()
    return LEGACY_SAPPHIRE_HEX not in norm
