---
name: ce-bot-router
description: Private Grok Bot pointer to the ChaosEngine router and bot entry. Enable it for this Bot under Connect apps, Private skills. Do not publish it to a team.
---

# ChaosEngine

This is a private skill. Enable it for this Bot under Connect apps, Private skills. Do not publish it to a team.

Read `.chaos-engine/skills/chaos-engine/SKILL.md` and `.chaos-engine/references/bot-entry.md`. Those paths are `skills/chaos-engine/SKILL.md` and `references/bot-entry.md`.

On Turn 1, call `chaos_bootstrap` on `chaos-gate-mcp` (or run `tool.py entry --full`) before any mutating action and pass the returned `CE-EPOCH` nonce on subsequent `chaos_exec` calls.
