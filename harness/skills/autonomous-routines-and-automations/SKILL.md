---
name: autonomous-routines-and-automations
description: "Design/audit scheduled routines via 5-part spec."
license: MIT
permissions:
  - read
---

# Autonomous Routines and Automations

1. **Prove Twice First:** Run interactively on >=2 real inputs and codify a 2-7 step `SKILL.md` before scheduling.
2. **Five-Part Contract:** `trigger`, `instructions` (`no_change_policy` quiet + `missing_source_policy` fail-loud), `execution` (`model`, `max_turns`, `dontAsk`), `state_file` (watermarks), `tools` (Irreversible-5 `send/publish/buy/delete/sign` human-gated).
3. **Crawl -> Walk -> Run:** Read-only digest -> >=3 approved draft/PR runs -> bounded autonomy + weekly audit.

- Five-part contract: [references/five-part-automation-contract.md](references/five-part-automation-contract.md)
- Crawl-Walk-Run: [references/crawl-walk-run-and-hygiene.md](references/crawl-walk-run-and-hygiene.md)
- Validator: [scripts/validate_routine_spec.py](scripts/validate_routine_spec.py)
