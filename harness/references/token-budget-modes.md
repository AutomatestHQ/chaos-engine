---
description: Use when triage or the environment selects an ultra-lean, balanced, or deep token budget.
---

# Token budget modes

Owner-selectable context budgets for ChaosEngine sessions. Set
`CHAOS_ENGINE_TOKEN_BUDGET` to one of `ultra-lean`, `balanced` (default), or
`deep` before starting a host session. SessionStart echoes the active mode as
one compact locator line; agents load this page only when the mode requires
deeper guidance.

| Mode | Intent | Read/search bound | When to use |
| --- | --- | --- | --- |
| `ultra-lean` | Minimum tokens that still preserve safety | Prefer ≤80-line excerpts; one discriminating search | Routine edits, doctor/status, single-file fixes |
| `balanced` | Default high-signal set | Prefer ≤200-line excerpts; narrow once after truncation | Normal delivery work (default) |
| `deep` | Broader evidence before deciding | Prefer ≤400-line excerpts; allow a second discriminating pass | Incidents, unfamiliar subsystems, adversarial review |

## Invariants (all modes)

- Safety, negation, attribution, and hard blocks never shrink with the budget.
- Prefer [script-first](harness-learn.md#script-first) and [context economy](work-github-playbook.md#context-economy) before spending the budget.
- SessionStart stays inside `SESSION_START_MAX_BYTES` regardless of mode. Companion and mode lines stay locators. The identity Truth and Principles bullets are inlined, and fall back to the path line when the body would not fit.
- Progressive disclosure: do not dump this whole page into the transcript; follow the active mode row.

## How hosts pick it up

1. Export `CHAOS_ENGINE_TOKEN_BUDGET=ultra-lean` (or `balanced` / `deep`).
2. Start or restart the host so SessionStart re-runs.
3. Confirm the SessionStart line names the mode; if unset, ChaosEngine uses `balanced`.

Machine-readable labels live in `hooks/lifecycle.py` (`TOKEN_BUDGET_MODES`).

## Triage → token budget defaults

When `CHAOS_ENGINE_TOKEN_BUDGET` is **unset**, pick the default from triage
(blast radius). Env override always wins.

| Triage (worse of blast radius / reversibility) | Default budget |
| --- | --- |
| One file, reversible | `ultra-lean` |
| One module, reversible | `balanced` |
| Public contract, many callers, or hard to reverse | `deep` |

Machine map: `hooks/lifecycle.py` → `TRIAGE_TO_TOKEN_BUDGET` /
`triage_token_budget()`.

## Default writer

Writer selection is the delegation ladder in the router. A same-model delegate loads a second system
prompt, tool list, and the files it reads. Caveman ultra shortens bot-to-bot
wording only.

