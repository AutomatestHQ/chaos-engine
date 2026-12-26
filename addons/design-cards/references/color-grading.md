---
name: color-grading
description: Use when footage and graphics must be conformed to BT.709, matched to each other and the brand, and tagged correctly.
---

# D14 Color grading

## Use when

Captures, renders, and graphics come from different sources and must match,
or a master shows wrong levels, washed-out blacks, or shifted brand colors.

## Pipeline

1. Identify each source: screen captures are usually sRGB full range;
   renders may be full range; camera footage varies.
2. Correct first: convert to BT.709 limited range with explicit parameters,
   for example
   `zscale=matrixin=709:matrix=709:rangein=full:range=limited,format=yuv420p`.
3. Grade second: small, global adjustments (`eq`, `curves`, or a `.cube` LUT
   via `lut3d`) toward the brand palette.
4. Tag the output: `-color_primaries bt709 -color_trc bt709 -colorspace bt709
   -color_range tv` (for x264 also `-x264-params
   colorprim=bt709:transfer=bt709:colormatrix=bt709`).

## Rules

- Correction before grade; one LUT at most, committed with its licence.
- Mixed sources (car, studio, screen-cam) are matched on skin: sampled skin
  patches differ by about 2 Lab points or less (`design_qc.py skin`).
- Keep luma inside 16 to 235 (limited range) on the master; clamp graphics
  that use pure white.
- Brand colors after encode stay close to their tokens; check a sampled frame
  per scene.
- Use scopes, not eyes: `waveform`, `vectorscope`, and `histogram` filters
  produce images for the PR.
- A mis-tagged full-range source is fixed at ingest, never compensated later.
- Burned-in white text makes x264 overshoot: after burn-in, add a soft luma
  knee and tag with `setparams=range=tv:...bt709`. Verify levels after every
  final encode and re-encode one CRF step lower (three tries at most) when a
  stray frame is out of range; `levels` names the offending timestamps.
- Size the de-ring luma blur to the render scale (`gblur` sigma 0.9 x the D09
  device scale factor): a 1x sigma on a 2x render leaves 4K text ringing past
  Y 235. Each downscaled derivative (1080p from a 2160p master) is its own
  encode: give it its own soft knee and the same verify-and-retry loop, since
  lanczos plus x264 re-creates the overshoot (Y 245 seen).

## Workflow

1. Probe each input's color tags with ffprobe; list mismatches.
2. Apply the correction chain per source in the D12 normalize step.
3. Grade the master; export scope images for two or three key frames.

## Verify

- `design_qc.py skin --pair <hexA>:<hexB>` passes for every source pair.
- `design_qc.py colortags master.mp4` passes (BT.709 primaries, transfer,
  matrix, limited range).
- `design_qc.py levels master.mp4` passes (YMIN 16 or more, YMAX 235 or
  less).
- Scope images attached; brand swatch frames compared against the tokens.
- Anti-banding: apply subtle `feTurbulence` dither on gradients with grain
  cutoff at `Y_709 >= 0.60`.
- Dual check: `design_qc.py --color-only master.mp4` verifies container
  `nclx` matches `ffmpeg -bsf:v trace_headers` AVC VUI Rec.709 limited
  range `(1,1,1,0)` (rejects `(2,2,1)`).
- Token drift: `design_qc.py --check-palette swatches.json` passes
  `CIE Delta-E 2000 <= 2.0` (`oklab_palette.py`).

## Sources

ITU-R BT.709; FFmpeg `zscale`, `colorspace`, `lut3d`, and scope filters;
ACES and DaVinci Resolve documentation (concepts only).

Grade order and AI clips: [V09](video-craft/video-craft-cards.md#v09-grade-order-and-loudness-map). Commercial-safe 32-bit OkLCh HaldCLUT & 3-point virtual relighting pipeline: `addons/artcraft-suite/references/video-restore-relight-pipeline.md`.
