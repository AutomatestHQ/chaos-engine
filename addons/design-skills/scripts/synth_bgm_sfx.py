#!/usr/bin/env python3
"""Zero-license oscillator-synthesized BGM loops & SFX ducked to -22 LUFS (#711)."""
from __future__ import annotations

import argparse
import json
import math
import struct
import wave
from pathlib import Path
from typing import Any

TARGET_DUCK_LUFS = -22.0

def synthesize_bgm_wav(
    out_path: Path,
    *,
    duration_s: float = 4.0,
    rate: int = 44100,
    base_hz: float = 220.0,
    target_lufs: float = TARGET_DUCK_LUFS,
) -> dict[str, Any]:
    """Generate a seamless zero-crossing oscillator chord loop scaled to ducked LUFS."""
    n = max(1, int(round(duration_s * rate)))
    # Approximate target RMS scaling (0 dBFS sine RMS ~= -3.01 dBFS)
    amp = min(0.25, 10 ** (target_lufs / 20.0) * 1.414)
    chord = (1.0, 1.25, 1.5)
    fade_samples = min(n // 10, int(0.05 * rate))
    buf = bytearray()
    for i in range(n):
        t = i / rate
        env = 1.0
        if i < fade_samples:
            env = i / max(1, fade_samples)
        elif i >= n - fade_samples:
            env = (n - 1 - i) / max(1, fade_samples)
        val = sum(math.sin(2.0 * math.pi * base_hz * mul * t) for mul in chord) / len(chord)
        s = max(-32767, min(32767, int(val * amp * env * 32767)))
        buf.extend(struct.pack("<h", s))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(bytes(buf))
    return {"path": str(out_path), "duration_s": round(n / rate, 3), "target_lufs": target_lufs, "license": "procedural-zero-license"}

def synthesize_sfx_wav(out_path: Path, *, kind: str = "chime", rate: int = 44100) -> dict[str, Any]:
    """Generate short procedural UI transition SFX."""
    dur = 0.25 if kind == "pop" else 0.45
    n = int(dur * rate)
    buf = bytearray()
    f0 = 660.0 if kind == "chime" else 320.0
    for i in range(n):
        t = i / rate
        freq = f0 * (1.5 if kind == "riser" else 1.0) * (1.0 + t * (1.2 if kind == "riser" else 0.0))
        env = math.exp(-t * 8.0) * min(1.0, i / 120.0)
        s = max(-32767, min(32767, int(math.sin(2.0 * math.pi * freq * t) * 0.2 * env * 32767)))
        buf.extend(struct.pack("<h", s))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(bytes(buf))
    return {"path": str(out_path), "kind": kind, "duration_s": dur, "license": "procedural-zero-license"}

def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--mode", choices=("bgm", "sfx"), default="bgm")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--duration", type=float, default=4.0)
    p.add_argument("--kind", default="chime")
    a = p.parse_args(argv)
    res = synthesize_bgm_wav(a.out, duration_s=a.duration) if a.mode == "bgm" else synthesize_sfx_wav(a.out, kind=a.kind)
    print(json.dumps(res, indent=2))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
