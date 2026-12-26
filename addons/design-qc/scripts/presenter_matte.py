#!/usr/bin/env python3
"""Presenter matting router (#711; skill: chaos://chaos-cut/skills/presenter-matting/SKILL.md)."""
from __future__ import annotations
import argparse, json
from typing import Any
def choose_matting_mode(*, static_bg: bool, bg_uniformity: float, onnx_available: bool = False) -> dict[str, Any]:
 if static_bg and bg_uniformity >= 0.85:
  return {"mode": "framing-fast-path", "ema_alpha": 0.0, "engine": "bbox-feather"}
 return {"mode": "temporal-rvm-onnx-cpu", "ema_alpha": 0.72, "engine": "rvm-mobilenetv3-cpu" if onnx_available else "cpu-temporal-alpha-fallback"}
def smooth_alpha_temporal(frames_alpha: list[float], *, ema_alpha: float = 0.72) -> list[float]:
 if not frames_alpha: return []
 out = [float(frames_alpha[0])]
 for val in frames_alpha[1:]:
  out.append(round(ema_alpha * float(val) + (1.0 - ema_alpha) * out[-1], 4))
 return out
def chroma_key_rgba_grid(grid: list[list[tuple[int, int, int, int]]]) -> list[list[tuple[int, int, int, int]]]:
 h, w = len(grid), len(grid[0]) if grid else 0
 is_bg = [[(r > 202 and b > 202 and g < 75 and abs(r - b) < 44 and (min(r, b) - g) > 135) for r, g, b, _ in row] for row in grid]
 clamp = lambda v: max(0, min(255, v))
 out: list[list[tuple[int, int, int, int]]] = []
 for y in range(h):
  row: list[tuple[int, int, int, int]] = []
  for x in range(w):
   r, g, b, a = grid[y][x]
   if is_bg[y][x]:
    row.append((r, g, b, 0)); continue
   near = any(is_bg[ny][nx] for ny in range(max(0, y - 2), min(h, y + 3)) for nx in range(max(0, x - 2), min(w, x + 3)))
   dom, diff = min(r, b) - g, abs(r - b)
   if near and r > 175 and b > 175 and g < 105 and diff < 52 and dom > 85: a = int(round(a * 0.25))
   if near and a > 0 and r > 150 and b > 150 and diff < 45 and dom > 55:
    r, b = int(round(r * 0.58 + g * 0.42)), int(round(b * 0.58 + g * 0.42))
   row.append((clamp(r), clamp(g), clamp(b), clamp(a)))
  out.append(row)
 return out
def decontaminate_foreground_halo_rgb(pixel_rgb: tuple[float, float, float], bg_rgb: tuple[float, float, float], alpha: float) -> tuple[float, float, float]:
 if alpha <= 0.04 or alpha >= 0.96: return pixel_rgb
 denom = max(alpha, 0.15)
 return tuple(round(max(0.0, min(1.0, (c - (1.0 - alpha) * b) / denom)), 4) for c, b in zip(pixel_rgb, bg_rgb))  # type: ignore[return-value]
def hd_portrait_restore_filterchain(haldclut_png: str | None = None) -> str:
 return ",".join(["scale=1080:1920:flags=lanczos", "hqdn3d=1.0:1.8:2.0:2.5", *(["haldclut"] if haldclut_png else []), "cas=0.45", "deband=1thr=0.02:2thr=0.02:3thr=0.02", "noise=alls=3:allf=t+u"])
def main(argv: list[str] | None = None) -> int:
 p = argparse.ArgumentParser(description=__doc__)
 p.add_argument("--static-bg", action="store_true"); p.add_argument("--uniformity", type=float, default=0.9); p.add_argument("--onnx", action="store_true")
 a = p.parse_args(argv)
 print(json.dumps(choose_matting_mode(static_bg=a.static_bg, bg_uniformity=a.uniformity, onnx_available=a.onnx), indent=2))
 return 0
if __name__ == "__main__":
 raise SystemExit(main())
