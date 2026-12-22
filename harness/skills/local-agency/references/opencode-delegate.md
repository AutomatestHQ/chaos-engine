# OpenCode delegate

In opt-in `orchestrated` mode, the orchestrator delegates a free writer instead of editing the tree directly (default execution mode is `single`). Do these steps in order:

1. Write the brief.
2. Preflight it.
3. Record the free receipt.
4. Run `dispatch.py argv` once.
5. Run the printed opencode command.

`dispatch.py argv` uses context budget `context_budget.DEFAULT_MICRO_BRIEF_CONTEXT` (65536) unless the chosen runtime reports `served_context`. Preflight calls `validate_brief_check` and `validate_small_context_brief` from `harness/skills/local-agency/scripts/dispatch.py` with budget 65536 on the brief file text.

The gate sentence "the free writer command must name the brief file" also means a required brief phrase is missing. Fix the brief and re-run preflight. Do not launch until preflight exits 0.

Record the receipt on the worktree and on the session project root: rung free, free selected, effort high. Create a `.chaos-engine` directory in the worktree so the receipt root resolves. Do not commit that directory.

Prefer llamacpp and model qwen-coder, with `--pure --auto`, and `OPENCODE_CONFIG` from the argv JSON only. Do not write a durable OpenCode config.

The writer does not commit. The orchestrator reviews the diff and commits.

The launch prompt must contain `brief_path` and the absolute brief path. The shell command must contain `--variant high`.

## Watch the run

`opencode run` does not exit when the writer finishes a turn. Starting the command is not enough.

Watch it with a shell poll, not a model. A subagent that polls spends a model turn every cycle. The shell prints nothing until one line:

- the opencode pid is gone
- the terminal log size is unchanged for 8 minutes

Ignore an untracked `.agents/` pointer. Do not stop the process while the log is still growing.

When that line prints, read the diff. If the writer has stopped and the process is still alive, stop that process before committing. One local endpoint, one live run.

## Example brief

```text
goal: add the free-receipt call
file scope:
files harness/skills/local-agency/SKILL.md
preserve: leave the always-loaded core card untouched
symbol record_free_receipt
harness/skills/local-agency/SKILL.md:L30-L34
frozen_files: [do-not-touch.json]
acceptance: the receipt call is present
test command: python3 -m pytest -q tests/scripts/test_harness_optimization_invariants.py
verify: python3 -m pytest -q tests/scripts/test_harness_optimization_invariants.py
stop: stop when that test passes
brief_path <tmp>/ce-opencode-delegate-example-brief.md
The launch prompt must contain brief_path and the absolute brief path <tmp>/ce-opencode-delegate-example-brief.md.
The shell command must contain --variant high.
```
