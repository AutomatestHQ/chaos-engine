---
description: Use when install, doctor, or repair can run as a script before any host chat. Prefer these deterministic paths.
---

# Zero-LLM catalog (dispositioned)

Consolidated into `chaos-engine tool brain catalog` (`tool.py catalog`) and [`harness-learn.md`](harness-learn.md#script-first):

- Doctor / repair: `chaos-engine doctor --project . --fix-next-only`, `chaos-engine repair --project . --component <id>`, [`heal-route.md`](heal-route.md)
- Tools: `chaos-engine tool upgrade`, `chaos-engine tool brain retrieve`, `chaos-engine tool learning-session`
