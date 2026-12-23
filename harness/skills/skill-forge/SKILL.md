---
name: skill-forge
description: Create, lint, distill, or map external harness repo skills.
---

# Skill Forge

Use `chaos-engine tool skill <subcommand>` (`harness/runtime/skill_forge.py`) for the full skill lifecycle.

## Commands

| Subcommand | Purpose |
| --- | --- |
| `init <slug> [--scope project\|user] [--template router\|workflow\|gate]` | Scaffold `.chaos-engine-user/skills/<slug>/` |
| `distill --source <path\|url@40hex> --slug <slug> [--spdx <id>]` | Clean-room distill with SPDX/PII/pickle gates |
| `harvest [--min-runs 2] [--since-days 14]` | Draft proposals from repeated telemetry/corrections |
| `lint [<slug>\|--all] [--strict-v2] [--enforce-placement]` | Run pure-stdlib `skill_lint.py` checks |
| `telemetry [<slug>] [--json] [--compact]` | Summarize `0600` telemetry & `evolution_due` flags |
| `evolve [<slug>\|--due] [--endpoint <loopback>]` | Generate & evaluate up to 4 mutations (`G1..G5`) |
| `promote <slug> --proposal <id> [--export-portable <dir>]` | Atomic promote with `.tar.gz` backup |
| `rollback <slug> [--to <sha256>]` | Restore backup & tombstone candidate digest |

## References

- External intake & §1–§8 checklist: [references/external-intake.md](references/external-intake.md), [references/study-procedure.md](references/study-procedure.md)
- Replay gates (`G1..G5`) & exit codes: [references/replay-gates.md](references/replay-gates.md)

## Trigger Phrases
- inspect another open-source agent harness repo and map clean-room ideas
- scan and map ideas from external repos or agent harnesses
- create, distill, harvest, lint, evolve, promote, or rollback a skill
- survey an external CLI repo to adapt clean-room patterns
