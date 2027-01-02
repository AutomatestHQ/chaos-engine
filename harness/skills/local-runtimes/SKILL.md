---
name: local-runtimes
description: "Select and probe local inference runtimes (orchestrated)."
license: MIT
permissions:
  - bash
  - read
  - env
  - network
---

# Local runtimes

Model choice is the [delegation ladder](../chaos-engine/SKILL.md#delegation-ladder). This skill only picks a READY local runtime after that ladder has selected a local writer. Pick one row, then open only that route. A local writer never reviews its own diff.

| Need | Route | Open |
| --- | --- | --- |
| Which model size fits this machine | hardware probe | [local-coding-delegate](references/local-coding-delegate.md) |
| Configure, budget, verify & optimize best local model | bring-up & tuning | [local-runtime-bringup](references/local-runtime-bringup.md) |
| Already READY loopback server (Ollama, LM Studio, llamacpp) | loopback | [local-openai-compat](references/local-openai-compat.md) |
| Standalone FreeToken process | FreeToken | [freetoken](references/freetoken.md) |
| Frontier MoE through disk/RAM/VRAM tiers | Colibri | [colibri](references/colibri.md) |
| OmniRoute runner with delegate continuity | OmniRoute | [omniroute](references/omniroute.md) |
| Local agents (OpenCode / OSS agency) | agency | [local-agency](../local-agency/SKILL.md) |

FreeToken and Colibri share the [loopback runtime contract](references/loopback-runtime-contract.md).

Rules:

- A runtime is used only when its READY probe passes; otherwise return to the
  delegation ladder and record `local: skipped(<reason>)` once.
- One-shot jobs only: one short spec in, one digest out. No parent relay.
- Avoided-spend metering and USD/EGP lines are required only when a local
  inference channel was actually used
  ([process owner](../../references/process-owner-scrum-master.md)).
- Descriptions, paths and host exposure live in the
  [catalog](../../references/catalog.md).

Writer selection: the [delegation ladder](../chaos-engine/SKILL.md#delegation-ladder).
KV sizing, SSD checkpointing, and read-only `/props` probe: [kv-cache-and-ssd.md](references/kv-cache-and-ssd.md).
Local runtime bring-up (install, budget, benchmark, service recipes, self-healing `#880` diagnostics UX): [local-runtime-bringup](references/local-runtime-bringup.md). Shared-GPU workstation lease & dead-man watchdog: [gpu-workstation-sharing](references/gpu-workstation-sharing.md). Cross-OS audio guards: [cross-os-pytorch-audio-guards.md](references/cross-os-pytorch-audio-guards.md).

Shared loopback probe helper: `scripts/_probe_common.py` (used by `colibri`, `freetoken`, and `local-openai-compat` probes).
0-VRAM CPU voice profile: pin `Parakeet TDT 0.6B v3` (`CC-BY-4.0`, `transcribe-cpp` GGUF) + `Silero VAD v6.2` (`MIT`, `< 1 ms` / `30 ms` frame, `0 MiB` GPU VRAM so shared `<= 4,740 MiB` GPU cap stays intact); firewall non-commercial legacy non-EN Moonshine weights. For fast code-edit completion, pair with `--spec-draft-n-max` prompt n-gram speculative drafting.
Clean-room speculative/XKV compositor helper: `scripts/inference_compositor.py` (cost-inequality `exit 75` arbitrator, Neural Reflex bandit, OECP-1/XKV1 validator, seqlock snapshot, ABBA receipt auditor).
Offline `.ovsvoice` persona, triple-stack SPDX, zero-hang load & log/proxy hygiene governor: `scripts/ovsvoice_persona_and_runtime_governor.py`.
Egyptian Arabic (`arz`/`avl`) voice refinement, anti-collapse dialect router, Arch 1 VRAM/vocab & MCP schema governor: `scripts/egyptian_voice_refinement_and_dialect_governor.py`.
Bilingual studio corpus curation, tombstoned voice firewall (`KM`/`VN`/`BY`/`AX`) & ROG GPU lease / `tmux` `<= 1,500 B` / CPU Whisper guard: `scripts/bilingual_studio_corpus_and_gpu_lease_governor.py`.
