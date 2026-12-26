---
name: noise-removal
description: Use when recorded speech has hiss, hum, room noise, or clicks that must be reduced without damaging the voice.
---

# D16 Noise removal

## Use when

A human recording (a narration take, a screen-share mic) has audible noise.
Synthetic voice from D17 is already clean; skip this card for it.

## Tools

- FFmpeg `afftdn` (spectral denoise, learns a noise profile) and `highpass`,
  `equalizer` notches, `adeclick`.
- DeepFilterNet (MIT or Apache-2.0) for stronger speech enhancement.
- FFmpeg `arnndn` needs an RNNoise model file: use only a model with a
  clear licence. Unlicensed community models are not shipped or downloaded.

## Rules

- Locate the noise before removing it: measure each stem (narration,
  music or bed, effects) in the narration gaps and under speech
  (`design_qc.py gapfloor` per stem, a spectrogram per stem). Noise that
  lives in a generated bed is removed at its source, not with a denoiser on
  the mix. A denoiser on clean synthetic speech only adds artifacts.
- Profile first: record or find two seconds of room tone and measure it.
- Remove hum with notches at the mains frequency and harmonics (50 or 60 Hz,
  then 100/120, 150/180); if the peak sits elsewhere, find it with a
  spectrum and notch that.
- High-pass at 70 to 90 Hz for speech.
- Reduce gently: `afftdn=nr=10:nf=-40` as a starting point, raising in small
  steps. Musical noise (watery chirps) means too much.
- Blend dry and wet when a stronger model sounds processed.
- Over-processing fails: speech loudness must not drop by more than 1 LU.

## Workflow

1. Cut a room-tone sample and a speech sample.
2. Apply de-hum, high-pass, then denoise; listen on headphones.
3. Export spectrogram images before and after
   (`showspectrumpic=s=1280x480`).
4. Pass the cleaned stem to D15.

## Verify

- `design_qc.py noisefloor before.wav after.wav` passes (noise floor
  improves by 10 dB or more).
- `design_qc.py loudness` on a speech-only span changes by 1 LU or less
  between before and after.
- Spectrogram images attached; DNSMOS 3.5 or more when that tool is
  installed.

## Sources

FFmpeg audio filter documentation; DeepFilterNet (MIT or Apache-2.0);
RNNoise (BSD-3-Clause engine; model files vary).

## Natural Treated-Studio Parallel Blend (`85% Wet / 15% Dry`)

- Avoid brickwall neural noise gating that strips vocal air: cap `DeepFilterNet3` attenuation at `--atten-lim 14`, notch boxy small-room reflections (`-2.0 dB` at `280 Hz`, `width=1.2` octaves + `afftdn=nf=-16`), apply transparent `2.0:1` soft-knee compression (`attack=12ms:release=90ms`) + `+1.2 dB` high-shelf air at `4.2 kHz`, and parallel-blend `85%` processed wet vocal with `15%` high-passed dry mic signal before normalizing to `-14.0 LUFS` (`TP <= -1.5 dBTP`) on a single continuous zero-click master audio bus.

## 10-Stage Commercial-Safe `48 kHz` Podcast Voice Isolation (`0%` Dry Room Bleed)

- When isolating presenter dialogue recorded in untreated or reverberant rooms (where an `85/15` dry mix leaks room slap and noise floor), switch to `0%` dry-mic bleed: `NARA-WPE` (`MIT`, `size=2048, shift=512, delay=3, taps=18` late-reverb dereverberation) -> chunked `ClearerVoice MossFormer2_SE_48K` (`Apache-2.0`, `15s` Hann-windowed chunks under `<= 2.4 GB` VRAM) -> `DeepFilterNet3` (`--pf`, `42 dB` post-filter ceiling) -> soft RMS downward expander (`-12 dB` floor) -> 3-pole `80 Hz` Butterworth HPF + `155 Hz` (`+2.4 dB`) anechoic chest-warmth shelf -> `290/310 Hz` room-mode cut -> `3.6/3.8 kHz` dynamic presence + `9 kHz` air -> wideband `6.6 kHz` de-esser -> serial `4:1` peak + `2.5:1` body compression -> two-pass linear EBU R128 `-14.0 LUFS` / `-1.5 dBTP` `192 kHz` oversampled `alimiter` (`level=0`). See [D19 video restoration and upscaling](video-restoration-upscaling.md).
