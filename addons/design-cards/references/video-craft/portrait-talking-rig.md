# CPU-Only 2D Portrait Talking-Avatar Rig

Turn one commercial-cleared portrait and voice track into a `1080x1080` 60 fps talking presenter on CPU only using `portrait_rig.py prep|render|qa`.

## Architecture & Invariants

1. **Adaptive Border-Background Matting & Clean-Lip Infill (`prep`):**
   - Samples image perimeter border colors in CIE Lab to separate hair/glasses/all skin tones against light or dark backdrops without chroma halo.
   - Multi-scale normalized-convolution clean-lip infill paints a neutral lip canvas before vector visemes draw (zero face-warping GAN/model dependency).
   - Optional `4x` anime/illustration pre-upscale with `INTER_AREA` downsample.
2. **Supersampled Parametric Visemes & 60 fps Spring Kinematics (`render`):**
   - 4x supersampled `A-H, X` vector visemes driven by Rhubarb + float32 word timings: `95 ms` short-vowel floor, `-38 dB` / `120 ms` silence closure, `-30 ms` perceptual audio lead.
   - `960 Hz / 240 Hz` critically damped 60 fps springs (default gentle tilt, blinks, pause glances, optional glasses glint).
   - Loudness master target: `-14 LUFS / -1.0 dBTP`.
3. **Strict Objective Perceptual QA (`qa --strict`):**
   - Waveform-to-aperture cross-correlation lag in `[-45, +15] ms`.
   - Pause-closure ratio `>= 98%` on silence runs `>= 120 ms` (`<= -38 dB`).
   - Halo delta within threshold plus 2x head-tracked mouth contact sheets.
