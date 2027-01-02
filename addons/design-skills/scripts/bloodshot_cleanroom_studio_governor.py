#!/usr/bin/env python3
"""Clean-room Bloodshot & Blood Studio Governor (+0 B L1, <100 design-skills entries)."""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Sequence

L1_BUDGET_BYTES = 7083
MAX_DESIGN_SKILLS_ARCHIVE_ENTRIES = 99
NS_PER_SECOND = 1_000_000_000

ANOMALY_PROVENANCE_REGISTRY: dict[str, dict[str, str]] = {
    "anomalyco/bloodshot": {
        "sha": "ac83b8d8954307bd9f9a422d1a8dc7c485c01ee5",
        "version": "v0.1.2",
        "spdx": "MIT",
        "disposition": "CLEAN_ROOM_CONCEPTS_ONLY_OPT_IN_SANDBOXED_CLI",
    },
    "anomalyco/blood": {
        "sha": "b56403a183b80083b40cb0812d8a2be2c4a81aaa",
        "release_sha": "c28f09053cb2fdabfd3bd6ee6aa8222ad3614309",
        "version": "v0.0.30",
        "spdx": "MIT",
        "disposition": "CLEAN_ROOM_CAPABILITY_AND_SIM_PATTERNS_NO_CI_COMPILER_DEP",
    },
    "anomalyco/blood-sound": {
        "sha": "b9f5e301ce5df3dcae80b004a97937670dc9d387",
        "version": "v0.3.0",
        "spdx": "MIT",
        "disposition": "CLEAN_ROOM_BEATGRID_AND_LOOKAHEAD_DUCKING_MATH",
    },
    "anomalyco/psychoscript": {
        "sha": "3ecc87c89b1ddd55524a8986678e9125e962d018",
        "release_sha": "f82621369f69db0b1a26f044402d7e90064b77fc",
        "version": "v0.23.0",
        "spdx": "MIT",
        "disposition": "CLEAN_ROOM_HOST_OBSERVE_AND_STATIC_GLOBALS_CONFINEMENT",
    },
    "anomalyco/rune": {
        "sha": "c8a81766e3761b25a4ae36677c789ab15155c882",
        "version": "0.0.0-dev",
        "spdx": "MIT",
        "disposition": "REFERENCE_AUDIT_ONLY",
    },
}

HARD_FIREWALLED_SURFACES: frozenset[str] = frozenset({
    "curl_pipe_sh_tofu",
    "libavcodec_gpl_dynamic_link",
    "pre_alpha_blood_ci_compiler_lockin",
    "musetalk",
    "wav2lip",
    "sadtalker",
    "insightface_buffalo_l",
    "gfpgan",
    "codeformer",
    "latentsync",
    "syncnet",
    "pramallc_ben3",
    "dinov3",
    "blender_gpl_derivative",
})

THIRTY_PRERENDER_RULES: tuple[str, ...] = (
    "PopIn", "PopOut", "Jump", "Teleport", "Snap", "Jiggle", "FadeCut", "NonFinite", "Duplicate",
    "Crowded", "Overlap", "Outside", "Cut",
    "ClipViolation", "TextOverflow", "SiblingOverlap", "ZeroSizeDraw", "ContrastLow",
    "TextPixelSnap", "TextSizeStep", "TextLoosePop", "TextSubpixelJiggle", "DroppedShapes",
    "ClipCloseRace", "BlurStrobeRisk", "BlurSnapGhost", "Oscillation", "AudioGate",
    "GpuCapExceeded", "MissingSceneFont",
)


def _require_non_bool_int(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer, not bool")
    return value


@dataclass(frozen=True)
class BeatGridClock:
    bpm: float
    beats_per_bar: int = 4
    subdivisions: int = 4

    def __post_init__(self) -> None:
        if isinstance(self.bpm, bool) or not isinstance(self.bpm, (int, float)):
            raise ValueError("bpm must be in [1.0, 400.0]")
        if not math.isfinite(self.bpm) or self.bpm < 1.0 or self.bpm > 400.0:
            raise ValueError("bpm must be in [1.0, 400.0]")
        bpb = _require_non_bool_int(self.beats_per_bar, "beats_per_bar")
        subs = _require_non_bool_int(self.subdivisions, "subdivisions")
        if bpb < 1 or subs < 1:
            raise ValueError("beats_per_bar and subdivisions must be >= 1")

    @property
    def beat_duration_ns(self) -> int:
        return int(round((60.0 / self.bpm) * NS_PER_SECOND))

    def step_to_ns(self, bar: int, beat: int, sub: int = 0) -> int:
        bar_i = _require_non_bool_int(bar, "bar")
        beat_i = _require_non_bool_int(beat, "beat")
        sub_i = _require_non_bool_int(sub, "sub")
        if bar_i < 0 or beat_i < 0 or sub_i < 0:
            raise ValueError("bar, beat, and sub must be non-negative")
        total_subs = ((bar_i * self.beats_per_bar + beat_i) * self.subdivisions) + sub_i
        return int(round((total_subs * 60.0 / (self.bpm * self.subdivisions)) * NS_PER_SECOND))

    def nearest_grid_drift_ms(self, timestamp_ns: int) -> float:
        ts = _require_non_bool_int(timestamp_ns, "timestamp_ns")
        if ts < 0:
            raise ValueError("timestamp_ns must be >= 0")
        sub_ns_f = (60.0 / (self.bpm * self.subdivisions)) * NS_PER_SECOND
        nearest_idx = round(ts / sub_ns_f)
        nearest_ns = int(round(nearest_idx * sub_ns_f))
        return abs(ts - nearest_ns) / 1_000_000.0


def evaluate_studio_governance(
    *,
    l1_bytes: int,
    design_skills_entries: int,
    requested_surfaces: Sequence[str],
    vram_peak_mib: int,
    active_rules: Sequence[str] = THIRTY_PRERENDER_RULES,
) -> dict[str, object]:
    if isinstance(requested_surfaces, (str, bytes, bytearray)):
        raise TypeError("requested_surfaces must be a sequence of strings, not str/bytes")
    if isinstance(active_rules, (str, bytes, bytearray)):
        raise TypeError("active_rules must be a sequence of strings, not str/bytes")
    active_rule_set = set(active_rules)
    blocked = sorted(
        norm
        for s in requested_surfaces
        if (norm := s.strip().lower()) in HARD_FIREWALLED_SURFACES
    )
    missing_rules = sorted(set(THIRTY_PRERENDER_RULES) - active_rule_set)
    l1_ok = not isinstance(l1_bytes, bool) and isinstance(l1_bytes, int) and l1_bytes == L1_BUDGET_BYTES
    archive_ok = (
        not isinstance(design_skills_entries, bool)
        and isinstance(design_skills_entries, int)
        and 0 < design_skills_entries <= MAX_DESIGN_SKILLS_ARCHIVE_ENTRIES
    )
    vram_ok = (
        not isinstance(vram_peak_mib, bool)
        and isinstance(vram_peak_mib, int)
        and 0 <= vram_peak_mib <= 4740
    )
    ok = (not blocked) and (not missing_rules) and l1_ok and archive_ok and vram_ok
    return {
        "ok": ok,
        "l1_budget_ok": l1_ok,
        "archive_cap_ok": archive_ok,
        "vram_ok": vram_ok,
        "blocked_surfaces": blocked,
        "missing_rules": missing_rules,
        "rule_count": len(active_rule_set),
    }
