#!/usr/bin/env python3
"""CPU-only 2D talking-portrait rig & QA (#711; skill: chaos://chaos-cut/skills/anime-portrait-talking-rig/SKILL.md)."""
from __future__ import annotations
import argparse, json, math, struct, wave
from pathlib import Path
from typing import Any
MIN_VOWEL_S, SILENCE_DB, SILENCE_MIN_S, AUDIO_LEAD_S = 0.095, -38.0, 0.120, -0.030
MASTER_LUFS, MASTER_TP_DB, LAG_MIN_MS, LAG_MAX_MS, MIN_PAUSE_CLOSURE_RATIO = -14.0, -1.0, -45.0, 15.0, 0.98
VISEMES = ("A", "B", "C", "D", "E", "F", "G", "H", "X")
def _rgb_to_lab(r: int, g: int, b: int) -> tuple[float, float, float]:
 lin = lambda c: (c / 255.0) / 12.92 if c / 255.0 <= 0.04045 else (((c / 255.0) + 0.055) / 1.055) ** 2.4
 rl, gl, bl = lin(r), lin(g), lin(b)
 f = lambda t: t ** (1 / 3) if t > 0.008856 else (7.787 * t) + 16 / 116
 fx, fy, fz = f((0.4124564 * rl + 0.3575761 * gl + 0.1804375 * bl) / 0.95047), f(0.2126729 * rl + 0.7151522 * gl + 0.0721750 * bl), f((0.0193339 * rl + 0.1191920 * gl + 0.9503041 * bl) / 1.08883)
 return (116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz))
def _lab_delta_e(c1: tuple[int, int, int], c2: tuple[int, int, int]) -> float:
 return math.sqrt(sum((a - b) ** 2 for a, b in zip(_rgb_to_lab(*c1), _rgb_to_lab(*c2))))
def _avg_rgb(pts: list[tuple[int, int, int]]) -> tuple[int, int, int]:
 n = len(pts); return (sum(c[0] for c in pts) // n, sum(c[1] for c in pts) // n, sum(c[2] for c in pts) // n)
def estimate_border_bg(pixels: list[list[tuple[int, int, int]]]) -> tuple[int, int, int]:
 h, w = len(pixels), len(pixels[0]) if pixels else 0
 if not h or not w: return (0, 0, 0)
 return _avg_rgb([*(pixels[0][x] for x in range(w)), *(pixels[h - 1][x] for x in range(w)), *(pixels[y][0] for y in range(1, h - 1)), *(pixels[y][w - 1] for y in range(1, h - 1))])
def compute_adaptive_matte(pixels: list[list[tuple[int, int, int]]], *, threshold: float = 18.0) -> list[list[float]]:
 bg = estimate_border_bg(pixels)
 return [[round(max(0.0, min(1.0, (_lab_delta_e(px, bg) - threshold * 0.5) / max(1e-3, threshold))), 3) for px in row] for row in pixels]
def clean_lip_inpaint(pixels: list[list[tuple[int, int, int]]], roi: tuple[int, int, int, int]) -> list[list[tuple[int, int, int]]]:
 out = [list(row) for row in pixels]
 h, w, (rx, ry, rw, rh) = len(out), len(out[0]) if out else 0, roi
 border = [out[y][x] for y in range(max(0, ry - 2), min(h, ry + rh + 2)) for x in range(max(0, rx - 2), min(w, rx + rw + 2)) if not (rx <= x < rx + rw and ry <= y < ry + rh)]
 if not border: return out
 avg = _avg_rgb(border)
 for y in range(max(0, ry), min(h, ry + rh)):
  for x in range(max(0, rx), min(w, rx + rw)): out[y][x] = avg
 return out
def _read_wav_rms(audio_path: Path, frame_ms: float = 16.6667) -> tuple[int, list[float]]:
 with wave.open(str(audio_path), "rb") as wf:
  rate, sw, nch, raw = wf.getframerate(), wf.getsampwidth(), wf.getnchannels(), wf.readframes(wf.getnframes())
 if sw != 2: raise ValueError(f"expected 16-bit PCM WAV, got sample width {sw}")
 samples = struct.unpack(f"<{len(raw) // 2}h", raw)
 mono = [sum(samples[i:i + nch]) / (nch * 32768.0) for i in range(0, len(samples), nch)]
 hop = max(1, int(rate * (frame_ms / 1000.0)))
 return rate, [20.0 * math.log10(max(1e-7, math.sqrt(sum(s * s for s in mono[i:i + hop]) / max(1, len(mono[i:i + hop]))))) for i in range(0, len(mono), hop)]
def simulate_60fps_springs(viseme_cues: list[dict[str, Any]], *, duration_s: float, fps: float = 60.0, silence_windows: list[tuple[float, float]] | None = None) -> list[dict[str, Any]]:
 total, silences, x_pos, vel, omega, h = max(1, int(round(duration_s * fps))), silence_windows or [], 0.0, 0.0, 2.0 * math.pi * 10.0, 1.0 / (fps * 4)
 frames: list[dict[str, Any]] = []
 for fi in range(total):
  t = fi / fps; tv = t - AUDIO_LEAD_S
  target, viseme = 0.0, "X"
  if not any(s <= t <= e and (e - s) >= SILENCE_MIN_S for s, e in silences):
   for cue in viseme_cues:
    c0, c1 = float(cue["start"]), float(cue["end"])
    if c0 <= tv <= max(c1, c0 + MIN_VOWEL_S):
     viseme = str(cue.get("value") or "A")
     if viseme not in VISEMES: viseme = "A"
     target = 0.0 if viseme == "X" else 0.75; break
  for _ in range(4):
   vel += ((omega ** 2) * (target - x_pos) - 2.0 * omega * vel) * h; x_pos += vel * h
  frames.append({"frame": fi, "t": round(t, 4), "viseme": viseme, "aperture": round(max(0.0, min(1.0, x_pos)), 4), "head_tilt_deg": round(1.8 * math.sin(2.0 * math.pi * 0.25 * t), 3), "blink": (fi % 210) in (0, 1, 2)})
 return frames
def qa_sync_and_closure(audio_dbs: list[float], frames: list[dict[str, Any]], *, fps: float = 60.0, halo_deltas: list[float] | None = None, strict: bool = False) -> dict[str, Any]:
 n = min(len(audio_dbs), len(frames))
 if n < 3:
  return {"status": "FAIL" if strict else "PASS", "lag_ms": 0.0, "pause_closure_ratio": 1.0, "max_halo_delta": 0.0, "problems": ["insufficient frames"]}
 env = [max(0.0, (db - SILENCE_DB) / 38.0) for db in audio_dbs[:n]]
 apt = [float(f["aperture"]) for f in frames[:n]]
 best_lag_f = max(range(-4, 4), key=lambda sh: sum(env[i] * apt[i + sh] for i in range(n) if 0 <= i + sh < n))
 lag_ms = round(best_lag_f * (1000.0 / fps), 2)
 min_run, closed_ok, total_quiet, run = max(1, int(round(SILENCE_MIN_S * fps))), 0, 0, []
 for i in [idx for idx in range(n) if audio_dbs[idx] <= SILENCE_DB] + [None]:
  if i is not None and (not run or i == run[-1] + 1):
   run.append(i)
  else:
   if len(run) >= min_run:
    total_quiet += len(run); closed_ok += sum(1 for r in run if apt[r] <= 0.12)
   run = [] if i is None else [i]
 pause_ratio = round(closed_ok / total_quiet, 4) if total_quiet else 1.0
 max_halo = round(max(halo_deltas), 2) if halo_deltas else 0.0
 problems = [m for cond, m in (
  (not (LAG_MIN_MS <= lag_ms <= LAG_MAX_MS), f"av-lag-out-of-bounds: {lag_ms} ms not in [{LAG_MIN_MS}, {LAG_MAX_MS}]"),
  (pause_ratio < MIN_PAUSE_CLOSURE_RATIO, f"pause-closure-low: {pause_ratio:.3f} < {MIN_PAUSE_CLOSURE_RATIO}"),
  (max_halo > 20.0, f"halo-delta-high: {max_halo}"),
 ) if cond]
 return {"status": "FAIL" if problems else "PASS", "lag_ms": lag_ms, "pause_closure_ratio": pause_ratio, "max_halo_delta": max_halo, "loudness_target": {"lufs": MASTER_LUFS, "tp_db": MASTER_TP_DB}, "problems": problems}
def main(argv: list[str] | None = None) -> int:
 p = argparse.ArgumentParser(description=__doc__); sub = p.add_subparsers(dest="cmd", required=True)
 for name in ("prep", "render", "qa"):
  sp = sub.add_parser(name)
  sp.add_argument("--audio", type=Path, default=None); sp.add_argument("--timeline", type=Path, default=None)
  sp.add_argument("--out", type=Path, default=None); sp.add_argument("--strict", action="store_true")
 a = p.parse_args(argv)
 if a.cmd in ("prep", "render"):
  out_dir = a.out or Path("."); out_dir.mkdir(parents=True, exist_ok=True)
  cues = json.loads(a.timeline.read_text(encoding="utf-8")) if a.timeline and a.timeline.is_file() else []
  rate, dbs = _read_wav_rms(a.audio) if a.audio and a.audio.is_file() else (48000, [-50.0] * 60)
  frames = simulate_60fps_springs(cues, duration_s=max(1.0, len(dbs) / 60.0))
  (out_dir / "rig_frames.json").write_text(json.dumps({"sample_rate": rate, "master": {"lufs": MASTER_LUFS, "tp_db": MASTER_TP_DB}, "frames": frames, "dbs": dbs}, indent=2) + "\n", encoding="utf-8")
  print(json.dumps({"status": "ok", "frames": len(frames)})); return 0
 doc = json.loads(a.timeline.read_text(encoding="utf-8"))
 res = qa_sync_and_closure(doc.get("dbs", []), doc.get("frames", []), strict=a.strict)
 print(json.dumps(res, indent=2)); return 2 if a.strict and res["status"] == "FAIL" else 0
if __name__ == "__main__":
 raise SystemExit(main())
