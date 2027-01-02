---
name: chaoscontrol-wave-preflight-and-scrubber-gate
description: Use when auditing ChaosControl single-envelope Wave preflight, 3D/audio lease separation, and receipt redaction integrity.
license: MIT
---

# ChaosControl Wave Preflight and Scrubber Gate

Run `addons/longlive-wave-preflight/scripts/wave_preflight_governor.py` before sealing or publishing any multi-repo Wave Epic envelope:

1. Verify 1-to-1 `(session_id, campaign_id)` isolation and reject inner-task `session_id` or `task_id` keys.
2. Verify sealed envelope size `<= 2,097,152 B` and `batch_timeout_ms <= 300,000`.
3. Enforce command-scoped lease checks: `github.issue_batch` steps never inherit 3D/audio GPU/VRAM markers from unrelated execution steps, and binary uploads use `file://` paths rather than inline LLM Base64 re-transcription.
4. Confirm telemetry scrubbing preserves 40-hex/64-hex SHAs, `backup-*issue-<num>-<epoch>.json` names, and `<code>...</code> (<bytes> B)` summaries while removing Luhn-valid PANs and OTPs.
5. Confirm every Epic Markdown body is `<= 61,500` chars, has zero `U+2014` em-dashes, zero legacy blue hex tokens, and matching SHA-256 across raw `.patch`, inline diff, and Base64 archive metadata.
