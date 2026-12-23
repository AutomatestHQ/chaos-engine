---
name: artcraft-studio
description: 2D/3D AI image, video, mesh & splat IDE.
license: MIT
---

# artcraft-studio
- Launch: `artcraft` (`ai.artcraft.app`)|`cargo run -p artcraft_native --release` (`ARTCRAFT_OPEN`,`ARTCRAFT_PAGE`,`ARTCRAFT_SCREENSHOT`,`ARTCRAFT_SCREENSHOT_EXIT=1`)|`./script/artcraft/unix_dev.sh` (`:5193+`)|ArtCraft-X `./script/unix_dev.sh` (`:5183+`).
- Config: `~/Artcraft/settings/env_configs.json` (`https://api.storyteller.ai` or `http://localhost:12345`), `~/Artcraft/credentials/`,`~/Artcraft/state/native_provider_jobs.json`.
- Workflows: 2D/3D compositing, character posing/identity transfer, kitbashing, bg removal, inpainting, image-to-3D/video (OmniGen, FLUX, Gemini, OpenAI/Sora, Seedance, World Labs Marble).
- Commercial-Safe Video Restoration & Relighting: enforce SPDX allowlist (`chaos://chaos-cut/skills/presenter-plate-cleanup/SKILL.md` / `video_restore_relight.py`, exit `2` on NC/GPL weights) via [video-restore-relight](../video-restore-relight/SKILL.md) and [pipeline reference](../../references/video-restore-relight-pipeline.md).
