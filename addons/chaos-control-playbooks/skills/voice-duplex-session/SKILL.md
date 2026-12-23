---
name: voice-duplex-session
description: Use when running full-duplex voice, ASR/TTS audio sessions, or barge-in checks over ChaosControl loopback leases.
license: MIT
---

# Voice Duplex Session

Parent: [chaos-control-playbooks](../../SKILL.md). Pair: [desktop-live](../desktop-live/SKILL.md), [desktop-bench-doctor](../desktop-bench-doctor/SKILL.md).

1. Loopback only (`127.0.0.1`/`::1`) with `Bearer ${CHAOS_MCP_BEARER_TOKEN}` or TLS `spkiPin`.
2. Check sample rates, mute state, and echo cancellation before streaming.
3. Cancel TTS within one frame on speech onset (barge-in).
4. Probe changed voice/device presets offline before persisting; keep last known-good fallback.
5. Redact tokens, transcripts, and device IDs from logs and project configs.
