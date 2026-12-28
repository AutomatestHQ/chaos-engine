# Local agency hard rails, dispatch modes, and fan-out

Detailed operational procedures for [local-agency](../SKILL.md).

## Hard rails

- Prefer **READY** local runtime: FreeToken (`:1919`), then Ollama/LM Studio/llamacpp ([local-openai-compat](../../local-runtimes/references/local-openai-compat.md)), then Colibri (`:8000`, [colibri](../../local-runtimes/references/colibri.md)).
- Set ephemeral `OPENCODE_CONFIG` / `OPENCODE_CONFIG_CONTENT` with `enabled_providers` to the READY local provider (`--pure` only disables external plugins).
- Never persist user config, run `ft launch`/`ft serve`, start servers, probe non-loopback URLs, silently fall back to cloud OmniRoute, or auto-install OpenCode without hardware check + owner approval. Missing OpenCode/runtime must not fail installer/doctor/status.
- **Workstation FreeToken bind:** Task/box writers must not claim FreeToken (`dispatch.py resolve --prefer freetoken` and `require_host_freetoken.py` fail closed unless workstation hostname, `CE_HOST_CHECKOUT`, or `CE_ALLOW_BOX_LOCAL_AGENCY=1`). Process-owner Shell with `machineId` is mandatory on the workstation.

## Probe, resolve, fan-out, and modes

- `dispatch.py resolve` ranks FreeToken, OpenAI-compat peers, then Colibri (`--prefer colibri` overrides). `argv` defaults to `--pure --variant high`; `--no-pure` skips plugin isolation.
- Rung 1 free fan-out ([delegation](../../../references/execution-workflows.md#delegation), `docs/guides/local-agency.md`, opt-in `orchestrated` mode): probe `$0` models with `opencode models`, stage briefs inside isolated worktrees (e.g. `.ce-brief.md`), record Rung 1 `free` receipt before `opencode run --model <free-model> --variant high`, spread across distinct models (1–2 concurrent/endpoint). On stall/multi-file failure, switch free models or escalate to Rung 4 cheapest-paid subagents (main session records `rung=direct` for its own edits).
- `--mode mechanical` (7B default): bounded apply, no CE brief unless `--with-ce-brief`; OpenCode bash timeout **120s** (re-run idempotent apply from orchestrator). `--mode design`: locator-only CE brief per [design-turn-contract.md](design-turn-contract.md). `allow_abbrev=False` prevents `--mode` abbreviating to `--model`. `dispatch.py chat --session-id` logs coarse `usage` to `session_token_usage.py` (`--channel local`, `--runtime-class`), never model/provider ids. `scripts/worker_ce_entry.py` enforces isolated worker bootstrap/entry rails before task execution.
