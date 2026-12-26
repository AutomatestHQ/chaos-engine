---
name: audio-postprod
description: "Opt-in local-first mobile-mic Voice AutoEQ, keep-music dynamic denoising, dialogue-gated LRA leveling, multitrack bleed/sync, and cut-list governance (+0 B L1)."
license: MIT
---
# Chaos Audio Post-Production Add-On (`addons/audio-postprod`)

Routes presenter, mobile-mic, screencast, and multitrack audio post-production strictly through local deterministic DSP and permissive local models (`MIT` / `Apache-2.0`), preventing third-party cloud training uploads, ambiguous preset-name shadowing, and unverified pipe-to-shell CLI installers.

## Commands

- `python3 addons/audio-postprod/scripts/audio_postprod_ctl.py resolve-preset --ref <scope:slug>`
- `python3 addons/audio-postprod/scripts/audio_postprod_ctl.py audit-command --cmd "<command>"`
- `python3 addons/audio-postprod/scripts/audio_postprod_ctl.py audit-webhook --url "<https-url>" --has-hmac`
