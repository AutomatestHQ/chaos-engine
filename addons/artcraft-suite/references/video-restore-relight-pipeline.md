# Commercial-Safe Video Restoration, OkLCh Grading & 3-Point Relighting Pipeline

Canonical L2 specification for the `< 5.0 GB` peak-VRAM presenter restoration and relighting workflow in `addons/artcraft-suite/`. Upstream tool usage remains documented in [ArtCraft Suite Router](../SKILL.md) and `storytold/craft-ai-integrations` without duplicating upstream `SKILL.md` files.

## 1. SPDX Commercial-License Firewall Matrix

### Approved Commercial-Free Stack (`ALLOW`)
- **ArtCraft Creator Pro (`MIT OR Apache-2.0`):** `lightcraft-cli` (32-bit float linear Rec.2020 + OkLCh HaldCLUT + `denoise-serve :7990`), `filmcraft-cli` (`wgpu` Monotone-Cubic Curves, 3-Way Wheels, HSL Secondary skin lock, Waveform/Vectorscope `~123 deg`, EBU R128 DSP), `effectcraft-cli` (3D Spot/Point/Ambient rigs, `.ectemplate` JSON, SAM 2.1 Roto, MediaPipe pose, `render_preview` contact sheets), `photocraft-cli` (`batch` droplets, `BEN2 + ViTMatte` / `InSPyReNet`).
- **3D Pose & Normals:** `prs-eth/Marigold` (`Apache-2.0`), `google-ai-edge/mediapipe` Face Landmarker (`Apache-2.0`).
- **Quotient Relighting:** `lllyasviel/IC-Light` (`iclight_sd15_fbc`, `Apache-2.0` + `CreativeML OpenRAIL-M`), `Light-A-Video` / `Relit-LiVE` (`Apache-2.0`).
- **Hair Matting:** `PramaLLC/BEN2` (`MIT`), `ZhengPeng7/BiRefNet` (`MIT`), `ZHKKKe/MODNet` (`Apache-2.0`), `hustvl/ViTMatte` Small (`Apache-2.0`), `facebookresearch/sam2` (`Apache-2.0`).
- **Denoise, Pore Detail, Shaders & Voice:** `OpenImageDenoise/oidn` (`Apache-2.0`), `xinntao/Real-ESRGAN` (`realesr-general-x4v3 -dn 0.35`, `BSD-3-Clause`, no `--face_enhance`), `BasicVSR++`/`SeedVR2`/`FlashVSR-v1.1` (`Apache-2.0`), `haasn/libplacebo` (`LGPL-2.1+`) + FidelityFX `CAS` (`MIT`), `OpenColorIO` v2 (`BSD-3-Clause`), `DeepFilterNet3` (`MIT OR Apache-2.0`).

### Denied Non-Commercial & Copyleft Traps (`DENY` — Exit Code `2`)
`CodeFormer` (`S-Lab-NC`), `GFPGAN` (`NVIDIA-FFHQ-NC`), `BRIA RMBG-1.4/2.0` (`CC-BY-NC-4.0`), `jasperai/LBM_relighting` (`CC-BY-NC-4.0`), `RelightVid` (`CC-BY-NC-SA-4.0`), `NVIDIA UniRelight` (`OneWay-NC`), `RobustVideoMatting` (`GPL-3.0`/`NC`), `IC-Light FLUX.1-dev` (`NC`), `Ultralytics YOLO` (`AGPL-3.0`).

## 2. Twelve-Stage `< 5.0 GB` Peak-VRAM Pipeline & Core Equations

Execute sequential stages with explicit GPU memory unload barriers (`< 5.0 GB` peak):
1. **4:4:4 Pre-Upscale:** `libplacebo` `Spline36` + `KrigBilateral` chroma upsampling to `1080x1920` linear float.
2. **Albedo+Normal Linear Denoise:** `lightcraft-cli denoise-serve` (`:7990`) or `OIDN` preserving skin pores.
3. **Frequency-Separated Pore Detail (`Real-ESRGAN -dn 0.35`):** `I_detail = I_base + 0.38 * clamp(I_sr - G_1.6(I_sr), -0.06, 0.06)`.
4. **Hair-Strand Alpha Matting:** `BEN2`/`BiRefNet` + `10px` `ViTMatte` hair trimap + `0.82/0.18` optical-flow EMA.
5. **Guided-Filter Snap & `7px` Decontamination:** `GuidedFilter(luma, alpha, r=4, eps=1e-3)` + `7px` outward interior (`alpha > 0.92`) RGB erosion.
6. **Log-Luminance Overhead-Shadow Delighting:** `S = GuidedFilter(log(Y+eps), log(Y+eps), r=36, eps=0.015)`; `I_delit = I_detail * exp(-0.40 * (S - median_face(S)))`.
7. **3-Point 2.5D/3D Studio Relighting & Glasses Glare Knee:** `Marigold` normals + `MediaPipe` pose + `EffectCraft` `.ectemplate` 3D rig (`5200K` `-42 deg` Rembrandt Spot Key, `0.32` Cool Bounce Fill, `0.26` `(1 - N_z)^3.2` Fresnel Rim, and `Y' = 0.78 + 0.22 * tanh((Y - 0.78)/0.22)` eyeglass glare knee above `0.78` linear luma).
8. **Albedo-Preserving Quotient Diffusion Harmonization:** `R_env = GuidedFilter(Y_delit, (I_iclight + 0.02)/(I_delit + 0.02), r=12, eps=1e-3)`; `I_relit = mix(I_3pt, I_delit * R_env, 0.35)`.
9. **LightCraft 32-Bit Float OkLCh HaldCLUT Bake:** `lightcraft-cli render identity_hald_8.png -o studio_oklch_haldclut.png` (`highlights=-35, shadows=+28, blacks=-12, dehaze=+14, clarity=+16, texture=+12, vibrance=+18`) -> tetrahedral `haldclut`.
10. **FilmCraft Linear Scopes & HSL Secondary:** Lock `60-68 IRE` facial key, `3-5 IRE` blacks, and `~123 deg` vectorscope skin-tone line.
11. **2.5px Exponential Light-Wrap Composite:** `0.14` opacity background edge wrap.
12. **Vulkan `libplacebo` CAS (`0.40`) + 16-Bit Deband + `1.5%` Temporal Grain + Broadcast Voice:** `DeepFilterNet3 --atten-lim 14` (`85/15` wet/dry) + EBU R128 (`-14.0 LUFS`, `<= -1.5 dBTP`).

## 3. Unified Dual-Stack Parity (`--stack native|artcraft|both`), Zero-Glow Matting & 10-Stage Voice Isolation

- **Raw-Source Lock & ProRes 4444 Parity (`SSIM >= 0.97`):** Enforce Stage-1 raw-footage verification (rejecting `output/` paths or `pipeline_rendered=true`), exchange straight-alpha 16-bit PNG / `yuva444p10le` BT.709 cutouts (`toneMapped={false}`), align neutral portrait curves (`highlights=-10, shadows=+6, blacks=-3, dehaze=+2, clarity=+3, vibrance=+6`), cap interior-masked CAS at `<= 0.28`, lock `3.8 IRE` shadow toe, and apply shared `1.5%` post-composite sensor grain.
- **Zero-Glow Variational Matting & Bottom-Anchored Framing (`0.0px` Gap):** Add `pymatting` (`MIT`) variational `estimate_foreground_ml` + Euclidean SDF sub-pixel choke (`-0.85px` torso / `-0.25px` hair, `0.0` outer rim / zero CSS `drop-shadow`) and anchor `transformOrigin: '50% 100%'` with `+2px` bottom bleed (or `y = 1580` desk ledge when scale `> 1.05x`), cutting split-screen frames strictly at bottom-of-sternum MCU lines.
- **Headless 3D & DCC Confinement:** Run headless DCC tools with `--background --factory-startup`, build watertight CAD `.glb` exports via `CadQuery + manifold3d`, and gate 3D/splat assets through `design_qc.py mesh-glb-qc` / `splat-qc` (`<= 4,740 MiB` ROG VRAM).
- **10-Stage `48 kHz` Podcast Voice Isolation (`0%` Dry Bleed):** Add `NARA-WPE` (`MIT`) + `ClearerVoice MossFormer2_SE_48K` (`Apache-2.0`, `<= 2.4 GB` VRAM) + `DeepFilterNet3 --pf` (`42 dB`) + `155 Hz` anechoic warmth + `192 kHz` `alimiter` (`level=0`) for `-14.0 LUFS` / `<= -1.5 dBTP` studio masters.
