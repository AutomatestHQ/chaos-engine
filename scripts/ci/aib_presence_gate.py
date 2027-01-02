"""Wave AIB clean-room 10-primitive presence beam, 9-state gate & SPDX firewall."""
from __future__ import annotations

import math

S: dict[str, tuple[int, float]] = {
    "idle": (4000, 0),
    "listen": (2400, 0.4),
    "think": (1200, 0.7),
    "plan": (1600, 0.6),
    "tool": (900, 0.8),
    "wait": (3200, 0.25),
    "ok": (0, 1),
    "warn": (1800, 0.5),
    "err": (600, 0.9),
}
BAD: set[str] = {
    "Libraries.dev-Model-1.8",
    "Bencho-Pro",
    "Commons-Clause",
    "CC-BY-NC-4.0",
    "UNVERIFIED_LICENSE",
}
TOK: dict[str, str] = {"dark": "#FF3B4D", "light": "#C8192E"}
PRIMITIVES: tuple[str, ...] = (
    "gooey-melt",
    "voice-glow",
    "image-accordion",
    "border-beam",
    "create-menu",
    "liquid-metal",
    "voice-ring",
    "follow-through",
    "thinking-orbs",
    "distortion-waves",
)
CONTEXT_EPOCH_THRESHOLD: float = 0.90
AUDIO_PEAK_DBTP: float = -1.5
PCM16_PEAK_CAP: int = 27525
INLINE_PNG_MAX_BYTES: int = 49152


def spdx_ok(x: object) -> bool:
    if not isinstance(x, str):
        return False
    low = x.strip().lower()
    return bool(low) and not any(b.lower() in low for b in BAD)


def beam(k: str, r: bool = False) -> dict[str, object]:
    p, d = S[k]
    return {
        "s": k,
        "ms": 0 if r else p,
        "d": 1 if r else d,
        "aria_busy": k not in ("idle", "ok"),
        "static": bool(r),
        "tok": dict(TOK),
    }


def ctx(x: float) -> dict[str, object]:
    val = float(x)
    if not math.isfinite(val) or val < 0.0:
        raise ValueError(f"invalid context utilization ratio: {x!r}")
    alert = val >= CONTEXT_EPOCH_THRESHOLD
    return {"r": val, "alert": alert, "tag": "CE-EPOCH" if alert else "OK"}


def audio_peak_ok(dbtp: float, pcm16_peak: int = 0) -> bool:
    if not math.isfinite(dbtp):
        return False
    return dbtp <= AUDIO_PEAK_DBTP and abs(int(pcm16_peak)) <= PCM16_PEAK_CAP


def inline_png_ok(byte_len: int) -> bool:
    return 0 <= int(byte_len) <= INLINE_PNG_MAX_BYTES
