---
name: sfx-sync-metadata
description: Clean-room perceptual sync-point and voiceover-pocket SFX manifest contract (ce-sfx-manifest/v1).
---

# SFX Sync Metadata Contract (`ce-sfx-manifest/v1`)

Clean-room specification separating acoustic envelope timing from perceptual
sync alignment and speech-overlap ducking. Informed by public `CC0-1.0`
reference metadata conventions (`wyzowl/sfx-kit` `v1.0.0 @ 71815349a59fd9aa157fd61fedb2ae8482c96f39`,
320 procedurally synthesized 24-bit/48 kHz WAVs across 28 categories; `0` copied lines).

## Core Rules

1. **5-point acoustic envelope** (`timing`):
   `0 <= audible_start <= onset <= peak <= body_end <= audible_end <= duration_s`.
2. **Perceptual sync point** (`sync`):
   `sync.at` is independent of `timing.peak` and `timing.onset` (on `135/320`
   `42.2%` of reference SFX, `|sync.at - timing.peak| > 1 ms`).
   `sync.meets` must be one of `instant`, `action-start`, `move-peak`,
   `arrival`, `release`.
3. **Universal placement formula**:
   `start_time = visual_moment_time - (sync.at / playback_rate) + first_transient_offset`.
4. **Two-tier progressive context lookup**:
   Query compact catalogue rows first, then load full per-ID metadata on demand.
   Never dump large catalogue JSON files into LLM context.
5. **Dual-mode pitch/key-safe adaptation**:
   - `untuned` SFX may use varispeed within `adapt.rate`.
   - Tuned SFX (`tuning != "untuned"`) must keep `pitch_preserved: true` when
     `abs(playback_rate - 1.0) > 0.01`, and must match `--bgm-key` or specify
     `transpose_semitones`.
6. **Voiceover pocket & sub-bass masking guard**:
   When `[onset, body_end]` overlaps speech segments, set
   `under_voiceover_db` in `[-12.0, -1.0]`. If `sub_bass_db > -18.0`, set
   `low_shelf_duck_db <= -3.0` (110 Hz shelf attenuation under voice).
7. **Mono fold-down safety**:
   Stereo WAVs must maintain correlation `r >= 0.0` and sample peak `<= -1.0 dBFS`.
8. **Density cap**:
   Enforce max hits per 10 s (`6` default) and minimum same-ID gap (`0.5 s`).

## Verify

```bash
python3 addons/design-skills/scripts/sfx_manifest_qc.py validate manifest.json \
  --wav-root ./sfx --bgm-key "C major pentatonic" --speech-segments vad.json
```
