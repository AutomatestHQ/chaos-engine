---
name: video-restore-relight
description: Commercial-safe 12-stage presenter video restoration, OkLCh grading, and 3-point virtual studio relighting under 5 GB VRAM.
license: MIT
---

# video-restore-relight
12-stage, `< 5.0 GB` peak-VRAM presenter restoration, scene-referred OkLCh color grading, and 3-point virtual relighting pipeline pairing ArtCraft Creator Pro (`lightcraft-cli`, `filmcraft-cli`, `effectcraft-cli`, `photocraft-cli`; `MIT OR Apache-2.0`) with strictly commercial-safe AI models. Full equations and SPDX matrix: [video-restore-relight-pipeline.md](../../references/video-restore-relight-pipeline.md).

## Guardrails & Helper CLI (`scripts/video_restore_relight.py`)
- **SPDX Firewall:** Run `audit-licenses` before adding or invoking models; any non-commercial or copyleft model (`CodeFormer`, `GFPGAN`, `BRIA RMBG`, `LBM_relighting`, `RelightVid`, `UniRelight`, `RobustVideoMatting`, `IC-Light FLUX.1-dev`, `YOLO`) exits `2`.
- **Identity Lock:** Never enable `--face_enhance` in `Real-ESRGAN`; preserve pores via frequency-separated detail (`I_detail`) and blend `IC-Light` quotient illumination (`R_env`, `0.35` weight) rather than replacing faces.
- **Commands:**
  ```bash
  python3 addons/artcraft-suite/scripts/video_restore_relight.py audit-licenses --tools lightcraft filmcraft effectcraft photocraft marigold mediapipe ic-light ben2 vitmatte oidn real-esrgan libplacebo deepfilternet3
  python3 addons/artcraft-suite/scripts/video_restore_relight.py generate-hald --level 8 --out studio_oklch_haldclut.png
  python3 addons/artcraft-suite/scripts/video_restore_relight.py emit-effectcraft-rig --out studio_3pt.ectemplate
  python3 addons/artcraft-suite/scripts/video_restore_relight.py plan-pipeline --vram-gb 6
  python3 addons/artcraft-suite/scripts/video_restore_relight.py qc-metrics --facial-key-ire 64 --blacks-ire 4 --skin-angle-deg 123 --lufs -14.0 --true-peak-dbtp -1.6 --vram-peak-gb 4.6
  ```
