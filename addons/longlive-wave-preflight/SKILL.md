---
name: longlive-wave-preflight
description: Use when auditing ChaosControl preflight equivalence, telemetry redaction integrity, or Wave Epic hygiene (+0 B L1 budget).
license: MIT
---

# LongLive Wave Preflight (LLV-CE-E2)

Pure Python stdlib addon enforcing ChaosControl v4.1 Wave LLV Phase-2 invariants without touching `always-loaded-budget.json` (`+0 B` on `7,083 B`).

- Sub-skill: [chaoscontrol-wave-preflight-and-scrubber-gate](skills/chaoscontrol-wave-preflight-and-scrubber-gate/SKILL.md)
- Script: `scripts/wave_preflight_governor.py` (#1536)
  - `audit_wave_envelope_preflight()`: 1-to-1 `(session_id, campaign_id)` isolation, zero forbidden inner-task `session_id`/`task_id` keys, `<= 2,097,152 B` envelope budget, `batch_timeout_ms <= 300,000`, command-scoped 3D/audio lease separation, and `file://` binary upload verification.
  - `audit_receipt_redaction_integrity()`: preserves 40-hex/64-hex digests, `backup-*issue-<num>-<epoch>.json` filenames, and `<code>...</code> (<bytes> B)` summaries while requiring real Luhn PANs and OTPs to be scrubbed.
  - `audit_wave_epic_hygiene()`: enforces `<= 61,500` chars, `0` `U+2014`, `0` legacy blue hex tokens, and Triple-Format Patch SHA-256 parity.
