---
name: ce-bot-router
description: "Use when routing ChaosEngine workflows on a hookless hosted assistant bot."
---

# ChaosEngine Bot Router

Private router for hookless hosted assistant bots (no repo checkout, hooks, or MCP bootstrap required). Do not publish it to a team.

Route tasks by skill name: `chaos-engine` (core rules), `work-item` (issues/PRs), `pre-done-self-review` (pre-merge audit), `docs-hygiene` (public/private hygiene), `skill-forge` (creating/linting skills). When a checkout is available, also consult `skills/chaos-engine/SKILL.md`, `references/bot-entry.md`, and `references/bot-runtime-contract.md`.

## Execution Mode

- `default=single`: `single` is the strict default execution mode across all 10 supported hosts (including hookless bots Grok Bot & OpenBot) whenever orchestrator mode is not explicitly requested or is negated (`do not act/ask/work as orchestrator`, `single mode`).
- Opt-in orchestrator / parallel-implementation triggers (`"orchestrator mode"`, `"work github"`, `act/ask/work as orchestrator`, `parallel implementation mode`, `orchestrator in parallel`): route to `references/bot-entry.md` and `references/work-github-playbook.md#orchestrator-parallel-implementation-protocol` (when a repo checkout is available, run `tool.py entry --full --orchestrated`; hookless fallback without `tool.py`: follow the same inline protocol without claiming tool execution).

## Guardrails (always apply)

- Ask the owner and require confirmation before any delete, destructive overwrite, or irreversible action.
- Never print, commit, or store secrets, tokens, or credentials.
- Never publish, send, or post externally without explicit owner approval.
- Keep private owner or client data strictly out of public repositories.
