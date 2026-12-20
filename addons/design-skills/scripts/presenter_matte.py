#!/usr/bin/env python3
"""Presenter matting router: framing fast-path vs temporal RVM ONNX CPU composite (#711)."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

def choose_matting_mode(*, static_bg: bool, bg_uniformity: float, onnx_available: bool = False) -> dict[str, Any]:
    """Select framing crop/chroma fast-path for clean static shots or RVM temporal EMA otherwise."""
    if static_bg and bg_uniformity >= 0.85:
        return {"mode": "framing-fast-path", "ema_alpha": 0.0, "engine": "bbox-feather"}
    return {
        "mode": "temporal-rvm-onnx-cpu",
        "ema_alpha": 0.72,
        "engine": "rvm-mobilenetv3-cpu" if onnx_available else "cpu-temporal-alpha-fallback",
    }

def smooth_alpha_temporal(frames_alpha: list[float], *, ema_alpha: float = 0.72) -> list[float]:
    """Temporal EMA stabilization over consecutive presenter foreground alpha masks."""
    if not frames_alpha:
        return []
    out = [float(frames_alpha[0])]
    for val in frames_alpha[1:]:
        out.append(round(ema_alpha * float(val) + (1.0 - ema_alpha) * out[-1], 4))
    return out

def chroma_key_rgba_grid(grid: list[list[tuple[int, int, int, int]]]) -> list[list[tuple[int, int, int, int]]]:
    """Key pure high-luminance #FF00FF (R>202, B>202, G<75, |R-B|<44, min(R,B)-G>135) with 2px boundary-only despill, preserving interior violet/purple pixel art."""
    h = len(grid)
    w = len(grid[0]) if h else 0
    is_bg = [[False] * w for _ in range(h)]
    for y in range(h):
        for x in range(w):
            r, g, b, _ = grid[y][x]
            if r > 202 and b > 202 and g < 75 and abs(r - b) < 44 and (min(r, b) - g) > 135:
                is_bg[y][x] = True

    out: list[list[tuple[int, int, int, int]]] = []
    for y in range(h):
        row: list[tuple[int, int, int, int]] = []
        for x in range(w):
            r, g, b, a = grid[y][x]
            if is_bg[y][x]:
                row.append((r, g, b, 0))
                continue
            near_bg = any(
                is_bg[ny][nx]
                for ny in range(max(0, y - 2), min(h, y + 3))
                for nx in range(max(0, x - 2), min(w, x + 3))
            )
            mag_dom = min(r, b) - g
            rb_diff = abs(r - b)
            if near_bg and r > 175 and b > 175 and g < 105 and rb_diff < 52 and mag_dom > 85:
                a = int(round(a * 0.25))
            if near_bg and a > 0 and r > 150 and b > 150 and rb_diff < 45 and mag_dom > 55:
                r = int(round(r * 0.58 + g * 0.42))
                b = int(round(b * 0.58 + g * 0.42))
            row.append((max(0, min(255, r)), max(0, min(255, g)), max(0, min(255, b)), max(0, min(255, a))))
        out.append(row)
    return out

def decontaminate_foreground_halo_rgb(
    pixel_rgb: tuple[float, float, float],
    bg_rgb: tuple[float, float, float],
    alpha: float,
) -> tuple[float, float, float]:
    """Invert I = a*F + (1-a)*B on semi-transparent hair/shoulder edges (0.04 < a < 0.96) to erase gray room-wall halos."""
    if alpha <= 0.04 or alpha >= 0.96:
        return pixel_rgb
    denom = max(alpha, 0.15)
    return tuple(round(max(0.0, min(1.0, (c - (1.0 - alpha) * b) / denom)), 4) for c, b in zip(pixel_rgb, bg_rgb))  # type: ignore[return-value]

def hd_portrait_restore_filterchain(haldclut_png: str | None = None) -> str:
    """Top-10 perceived HD presenter restoration filterchain (hqdn3d + optional 33^3 HaldCLUT + CAS 0.45 + deband + 1.5% micro-grain)."""
    stages = ["scale=1080:1920:flags=lanczos", "hqdn3d=1.0:1.8:2.0:2.5"]
    if haldclut_png:
        stages.append("haldclut")
    stages.extend(["cas=0.45", "deband=1thr=0.02:2thr=0.02:3thr=0.02", "noise=alls=3:allf=t+u"])
    return ",".join(stages)

def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--static-bg", action="store_true")
    p.add_argument("--uniformity", type=float, default=0.9)
    p.add_argument("--onnx", action="store_true")
    a = p.parse_args(argv)
    print(json.dumps(choose_matting_mode(static_bg=a.static_bg, bg_uniformity=a.uniformity, onnx_available=a.onnx), indent=2))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
