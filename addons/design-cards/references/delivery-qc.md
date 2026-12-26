---
name: delivery-qc
description: Use when a finished video, thumbnail, and captions must be encoded to platform presets, packaged with a manifest, and gated.
---

# D20 Delivery QC

## Use when

The edit, grade, and mix are approved and files must ship: horizontal
masters, a vertical cut, a thumbnail, captions, chapters, and a manifest.

## Encode presets

| Output | Size | Video | Audio |
| --- | --- | --- | --- |
| 16:9 HD | 1920 x 1080 | H.264 High, yuv420p, CRF 18 or 8 to 12 Mbps at 30 fps | AAC-LC 48 kHz, 320 kbps |
| 16:9 UHD | 3840 x 2160 | H.264 High, yuv420p, 35 to 45 Mbps at 30 fps | AAC-LC 48 kHz, 320 kbps |
| 9:16 short | 1080 x 1920 | H.264 High, yuv420p | AAC-LC 48 kHz |
| 9:16 UHD master | 2160 x 3840 | H.264 High, yuv420p, CRF 16 or less, 45 Mbps cap | AAC-LC 48 kHz |
| Web embed | 1920 x 1080 | H.264, 25 MB or less, `+faststart` | AAC |

Common: constant frame rate, closed GOP of half the frame rate (`-g 15` at
30 fps), BT.709 tags (D14), `-movflags +faststart`.

UHD masters: render natively at 2x (D09 device scale factor) and encode the
HD and 9:16 short files as lanczos downscales of the UHD master, never as
separate renders. Flat motion graphics reach visually lossless quality at
CRF 16 well below the 35 to 45 Mbps upload guidance; cap the rate
(`-maxrate 45M`) instead of padding it.

## Vertical safe zone

Keep text and faces out of the top 14% and bottom 20% of a 1080 x 1920 frame,
and away from the right-hand action column of the platform UI.
Source lines, footnotes and burned-in captions are text too: all stay above
the bottom 20% (y 1536 at 1920), with the source line above the caption
band so neither covers the other. Content layouts end above both.

Social feeds autoplay muted: burn in captions and make every beat readable
without sound. Platforms normalise playback loudness down, not up (YouTube
toward about -14 LUFS), so the D15 -16 LUFS speech master stays.

## Manifest (`manifest.json`)

```json
{"title": "...", "assets": [{"path": "master-1080p.mp4", "sha256": "...",
  "licence": "owned"}, {"path": "music/bed.wav", "sha256": "...",
  "licence": "CC0", "source": "https://..."}],
 "voice": {"model": "kokoro-82m", "licence": "Apache-2.0", "synthetic": true}}
```

## Upload limits and web copies

- Check each file against the delivery channel's per-file cap before
  uploading. Connector uploads can stop at 100 MB, while GitHub release
  assets take up to 2 GB. When a review master is over the cap, re-encode it
  one CRF step higher from the same render (re-verify levels) and keep the
  full masters on the release.
- A web embed (user guide, landing page) is re-encoded from the HD
  derivative with the recipe of the previous embed pull request (e.g. CRF 28,
  `+faststart`, AAC 96 kbps). A new version gets new file names (`-v2`)
  for the video, poster and captions, so a cached old video never pairs with
  new captions.
- A media GitHub release is created with `--latest=false`. Read
  `gh api repos/OWNER/REPO/releases/latest` before and after: a newer engine
  release may hold the badge by then. Never move it back to an older one.
- A green GitHub Pages deploy is not yet live: the legacy build serves the
  old site for about 3 minutes. Poll `gh api repos/OWNER/REPO/pages/builds/latest`
  until `built`, then fetch pages and assets with a cache-busting query and
  compare the media hashes with the committed files.
- Final ASR, sync, and per-segment loudness QC run on staged deliverables.
- Stage deliverables by copying them after the final build. A build that
  renames a new master into place leaves earlier hardlinks on the old encode,
  so check the staged hashes against the build output and the manifest.

## Workflow

1. Encode each preset from the graded, mixed master.
2. Mux captions as sidecars (SRT, WebVTT) and chapters as metadata.
3. Export the thumbnail (D07) and the description with chapters.
4. Write `manifest.json` with hashes and licences.
5. Run the full gate on an idle machine with a plan file:
   `design_qc.py all qc-plan.json`, where the plan lists delivery, colortags,
   levels, loudness, captions, flash, blackfreeze, flatframes, static,
   and manifest checks (plus edgeclip for vertical outputs).
6. Independent review: a fresh reviewer per output that did not build it
   watches and listens end to end; every finding is verified with a tool and
   gated by `design_qc.py findings` (runbook stage 4, at most 3 rounds).
   Deliver only when QC passes and no verified moderate or worse finding is
   open; anything earlier is named and sent as DRAFT with its open failures.

Poster frame: pick the strongest settled frame (text fully in), save it as
the poster image, and bake it in as frame 0 by replacing that frame, so the
duration and audio sync stay unchanged and every platform's thumbnail
shows it.

## Verify

- `design_qc.py delivery out.mp4 --preset 1080p --fps 30` passes (and
  `2160p`, `vertical`, `vertical-2160` for those outputs).
- `design_qc.py gapfloor master.mp4 --timeline edl.json --allow <deliberate sounds>`
  passes: the mix between narration lines is -60 dBFS or quieter.
- `design_qc.py manifest manifest.json` passes: every asset has a hash and a
  licence.
- `design_qc.py endhold|motionband|hook|cutrhythm out.mp4` pass (end hold
  0.6-1.4 s unless the brief sets `--max`; motion band 0.5-6; poster-worthy
  first frame; no shot over `--max-shot`). Vertical text boxes pass
  `safezones`. Copy passes `copyslop`.
- PNG-sequence encodes carry no BT.709 tags; tag at mux with
  `-bsf:v h264_metadata=colour_primaries=1:transfer_characteristics=1:matrix_coefficients=1`
  before `colortags`.
- `design_qc.py all qc-plan.json` ends `pass`; any `skipped` step is
  reported in the PR with the missing tool.
- Vertical frames inspected against the safe zone overlay, and
  `design_qc.py edgeclip vertical.mp4 --region y0:y1` passes for each text
  region.
- 9:16: the lowest source line and caption pixel sit above y 1536 on
  sampled frames.
- Review notes list no blocker for each delivered output.
- Extended Wave 1/2 checks:
  - `design_qc.py --color-only out.mp4`: dual container `nclx` vs
    `ffmpeg -bsf:v trace_headers` AVC VUI Rec.709 limited `(1,1,1,0)`
    (rejects `(2,2,1)`).
  - `96x54` `4x4` `local_flash` (`<= 3`/s/tile), `8x8` 64-cell
    pop/dead-stop/stepping (`<= 0.50 s` still, `<= 15%` ratio), and
    `0.15/fps` PTS / `0.55/fps` AV skew helpers in `design_qc_pkg/engine.py`.
  - `design_qc.py --check-palette swatches.json` (`CIE Delta-E 2000 <= 2.0`).
  - `design_qc.py --check-motion-html scene.html` (`MS-01..MS-09` seek-safety).
  - `design_qc.py --check-sprite sheet.png` (YCbCr residue `<= 0.025`,
    pitch `mode_share >= 0.50`, centroid jitter `sigma_x`, `9x8` `dHash >= 0.55`).
  - `design_qc.py keyframe-curve-qc tracks.json --fps 30` (Bezier X `[0,1]`,
    bounded-prop overshoot, hold cuts, unit quaternions, zero `@theatre/studio` leaks).
  - `design_qc.py mesh-glb-qc asset.glb --profile web_hero` and
    `design_qc.py splat-qc scene.ply --provenance-json prov.json` (`0 MiB` VRAM,
    permissive SPDX only, `<= 4,740 MiB` runtime splat VRAM budget).
  - Anti-slop rubric: see [Anti-Slop Video & UI Tells](#anti-slop-video--ui-tells) below.

## Anti-Slop Video & UI Tells

Machine-checkable rubric for Judge 2/3 blind comparisons ([D20](delivery-qc.md), [D22](launch-video.md)). Zero source lines copied from external references.

| Tell ID | Pattern | Gate / Fix |
| --- | --- | --- |
| `SLOP-01` | Partial-glyph wordmark reveal spelling unintended substrings | Reveal whole wordmark/words or clip-mask symmetrically; never reveal letter-by-letter across Arabic RTL (`bidiRuns` firewall). |
| `SLOP-02` | Loud SFX transient landing on dead-still frame | Align SFX peak to motion onset/cut within 2 frames; no hits on static holds. |
| `SLOP-03` | End card missing product identity / SHA-verified logo | Require official logo from `brand/MANIFEST.json` + product name + URL/CTA. |
| `SLOP-04` | Stock blue/purple gradient default surface | Use brand tokens in OKLab/OKLCH with `#08090C`–`#141820` shadow floor and `<= 10%` accent coverage. |
| `SLOP-05` | Uppercase monospace eyebrow badges on every slide | Reserve mono for real code/metrics/CLI tokens; drop decorative pill badges. |
| `SLOP-06` | `01 / 02 / 03` decorative section counters | Use numbers only for real ordered steps or chapter indexes cited in narration. |
| `SLOP-07` | Simultaneous un-staggered pop-ins | Stagger related items using power-law offset `i^0.82` (3–6 frames base at 30 fps). |
| `SLOP-08` | Synthetic/stand-in brand logo or `(2,2,1)` unspecified color tags | Non-downgradeable `HB*` hard ban; verify official SHA-256 logo and dual `nclx`/`trace_headers` Rec.709. |

## Sources

Platform recommended upload encoding settings and thumbnail guidance;
ITU-R BT.709.
