---
name: digital-twin-lipsync
description: Commercial-safe under 5 GB VRAM digital twin lip-sync, CPU MediaPipe, 6x6 optics, single-span bidi captions, and studio director.
license: MIT
---

# digital-twin-lipsync
Commercial-safe `< 4.85 GB` VRAM 4-pass digital twin lip-sync, `6x6` cinema optics compiler, single-`<span>` `<bdi>` + frosted-pill captions, mentioned-only logo firewall, and `9:16` / `16:9` broadcast studio director (`scripts/digital_twin_studio_ctl.py`). Router: [ArtCraft Suite](../../SKILL.md).

## Guardrails & Commands
- **SPDX Firewall:** 27 permissive models (`MuseTalk 1.5`, `Ditto`, `LivePortrait-MediaPipe`, `Chatterbox-TTS`, `Qwen3-TTS`, `Kokoro-82M`, `Faster-Whisper`, `stable-diffusion.cpp`, `Wan 2.1 1.3B`, `Real-ESRGAN`, `DeepFilterNet3`, ArtCraft); 16 non-commercial/copyleft traps (`Wav2Lip`, `V-Express`, `InsightFace-buffalo_l`, `CodeFormer`, `GFPGAN`, `RMBG-1.4/2.0`, `RVM`, `Ultralytics-YOLO`) exit `2`.
- **4-Pass `<= 4.85 GB` Pipeline:** `8-12` `10-15s` base plates; Pass 1 TTS + `DeepFilterNet3 --atten-lim 14` (`16 kHz` dry / `-14.0 LUFS` `48 kHz`), Pass 2 `MuseTalk 1.5` (`--use_float16 --batch_size 4`) / `Ditto` + `0 MB` GPU CPU `MediaPipe` (`478->106/5` `SO(2)` `2.2x` crop + jaw paste-back), Pass 3 `Real-ESRGAN -dn 0.35` (`38%` pore residual), Pass 4 `libplacebo cas=0.40` + `1.5%` grain.

```bash
python3 addons/artcraft-suite/scripts/digital_twin_studio_ctl.py audit-licenses --tools musetalk-1.5 ditto-talkinghead-mediapipe chatterbox-tts mediapipe real-esrgan deepfilternet3 libplacebo
python3 addons/artcraft-suite/scripts/digital_twin_studio_ctl.py plan-twin --vram-gb 6.0
python3 addons/artcraft-suite/scripts/digital_twin_studio_ctl.py compile-cinema-prompt --camera full_frame_cine_digital --lens cooke_warm_prime --target sd-cli --subject "studio presenter"
python3 addons/artcraft-suite/scripts/digital_twin_studio_ctl.py plan-director --format 16:9 --state guided_scope_stage
```
