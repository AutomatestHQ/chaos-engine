---
name: local-agency
description: "Orchestrated OpenCode free/local writer delegation."
license: MIT
permissions:
  - bash
  - read
  - write
  - env
  - network
---

# Local agency (OpenCode)

Opt-in `orchestrated`-mode free-first writer path under the [delegation ladder](../chaos-engine/SKILL.md#delegation-ladder) (default execution mode is `single`); select workflow in [execution workflows](../../references/execution-workflows.md) first. Full rails & modes: [dispatch-and-rails.md](references/dispatch-and-rails.md).

|Path / Mode|Use when|Reference|
|-|-|-|
|Local agency (OpenCode)|Opt-in `orchestrated` writer when free model or READY local runtime exists|[dispatch-and-rails.md](references/dispatch-and-rails.md)|
|Session subagents / Task|Paid rung of delegation ladder after ask rung|[delegation](../../references/execution-workflows.md#delegation)|
|`--mode mechanical` / `design`|7B bounded apply default vs locator-only design turn|[mechanical-dispatch.md](references/mechanical-dispatch.md), [design-turn-contract.md](references/design-turn-contract.md)|
|Coach loop & direct edit|Supervising local writer or small reversible direct edit|[coach-loop.md](references/coach-loop.md), [when-to-use-local.md](references/when-to-use-local.md)|

## Hard rails & receipt commands

- Use ephemeral `OPENCODE_CONFIG` / `OPENCODE_CONFIG_CONTENT` (`enabled_providers` to READY local provider); never persist user OpenCode config, launch servers, probe non-loopback, or auto-install OpenCode without hardware check + explicit owner approval.
- Workstation FreeToken gate: [`require_host_freetoken.py`](scripts/require_host_freetoken.py), [`assert_parent_host_shell.py`](scripts/assert_parent_host_shell.py), [parent-workstation-shell.md](references/parent-workstation-shell.md).
- Rung 1 free fan-out: `delegation_gate.py record --root <worktree> --rung free --free selected --effort high --brief <brief-path>`.
- Mandatory micro-brief: [brief-and-preflight.md](references/brief-and-preflight.md). A small-writer brief names at most 2 files, one invariant, pre-sliced line ranges, `frozen_files`, one `verify_cmd`, and stops after 2 failed verifies.
- Rung 4 paid escalation: `delegation_gate.py record --root <worktree> --rung paid --free too-complex --effort low --tier cheapest`. Omitting `--root` writes the receipt for the process cwd.
- Scoped worktree disposal & ACP quota (`harness/tools/worktree_ops.py`): track worker PIDs/sockets by worktree realpath so cleanup never disrupts sibling worktrees; emit multi-root first-folder warnings; map ACP `-32003` quota errors directly to paid fallback without consuming Two-Strike retries; block deprecated `/secret` `env_secrets` storage.

On demand: [opencode-delegate](references/opencode-delegate.md), [brief-and-preflight.md](references/brief-and-preflight.md), [grok-opencode-delegate](references/grok-opencode-delegate.md), [mega-pr-wave-synthesis.md](../kanban/references/mega-pr-wave-synthesis.md), [freetoken](../local-runtimes/references/freetoken.md), [omniroute](../local-runtimes/references/omniroute.md), [local-coding-delegate](../local-runtimes/references/local-coding-delegate.md), [identity-push-back.md](../../references/execution-workflows.md#identity-fact-grounded-push-back).
