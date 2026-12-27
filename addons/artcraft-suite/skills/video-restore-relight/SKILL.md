---
name: video-restore-relight
description: Thin pointer delegating presenter plate cleanup to public chaos-cut (renamed presenter-plate-cleanup on 2026-12-11; no ArtCraft relight stage).
license: MIT
deprecated: true
---

# video-restore-relight
Deprecated ArtCraft relight wrapper. Presenter plate cleanup (denoise, grade, matte, SPDX matrix, no relight) lives in `chaos://chaos-cut/skills/presenter-plate-cleanup/SKILL.md`.
- Delegate CLI: `python3 addons/artcraft-suite/scripts/video_restore_relight.py [args...]` -> `chaos://chaos-cut/shared/scripts/restore_and_relight_presenter.py`.
- Hookless fallback: if harness/overlay is unavailable, load skill `presenter-plate-cleanup` directly instead of this deprecated pointer.
- Pointer notes: [video-restore-relight-pipeline.md](../../references/video-restore-relight-pipeline.md).
