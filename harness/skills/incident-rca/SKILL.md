---
name: incident-rca
description: "Scientific debugging: isolate, prove root cause, regress."
license: MIT
permissions:
  - read
  - write
---

# Incident RCA

Scientific debugging loop. Load ONE card.

## Cards

| Need | Load |
| --- | --- |
| Minimal repro and bisect | [minimal-repro-and-bisect.md](references/minimal-repro-and-bisect.md) |
| Profiling and diagnostics | [profiling-and-diagnostics.md](references/profiling-and-diagnostics.md) |
| Postmortem and prevention | [postmortem-and-prevention.md](references/postmortem-and-prevention.md) |
| 5-layer forensic pipeline audit | [pipeline-forensic-audit.md](references/pipeline-forensic-audit.md) |
| Local repro, rewind & blast radius | [repro-artifacts-rewind-and-blast-radius.md](references/repro-artifacts-rewind-and-blast-radius.md) |
| Variant search after confirmed bug | [variant-search.md](references/variant-search.md) |

## Rules

- Brain first: MemPalace (`tool.py retrieve --store mempalace`) for prior incidents, Graphify (`tool.py graphify affected|path`) for blast radius, Native Memory (`tool.py memory query`) for known failure constraints.
- Root cause before fix. Two-Strike: 2 failed hotfixes lock edits until Architect RCA + `tool.py architect replan`.
- Minimal repro first; bisect for regressions.
- Regression test mandatory.
