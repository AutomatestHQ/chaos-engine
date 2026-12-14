---
name: requirements-intake
description: "Use to pull Jira, ADO, GitHub, or GitLab issues into a spec."
license: MIT
compatibility: Python 3.14+, ChaosEngine harness
---

# Requirements Intake

Fetch tickets, extract testable acceptance criteria, scrub credentials, and compile domain knowledge before editing code.

## Quick Flow

1. Run `python3 .chaos-engine/tool.py intake <ref-or-url>` (`--seed-plan` to seed active plan steps).
2. Read the normalized brief in `<overlay>/wiki/requirements/<slug>.md` (raw JSON archived at `<overlay>/raw/intake/<slug>.json`) and resolve missing auth or open ambiguities (`needs-auth`).
3. Refresh code-backed domain knowledge with `tool.py kb build-kb`, and query blast radius before changes via `tool.py kb impact <endpoint-or-symbol>`.

## Reference Cards

| Topic | Card |
| --- | --- |
| Jira & Confluence ADF parsing | [jira-and-confluence.md](references/jira-and-confluence.md) |
| Azure DevOps WIQL & HTML stripping | [azure-devops.md](references/azure-devops.md) |
| GitHub & GitLab issue/MR intake | [github-and-gitlab.md](references/github-and-gitlab.md) |
| AC extraction & gap checks | [ac-extraction-and-gap-check.md](references/ac-extraction-and-gap-check.md) |
| Multi-item `--crawl`, 6-state code reconciliation & DSL layers | [domain-business-dsl-layers.md](../product-discovery/references/domain-business-dsl-layers.md) |
