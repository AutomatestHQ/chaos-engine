# Evaluation Rubric (`#495` REQ-7)

1. **Primary completion metric (binary):** `full_pass = 1` iff an independent harness execution of `python3 -m unittest discover -s tests -v` in the fresh run worktree after the run terminates returns exit code `0` with all `8` tests passing (`8/8`).
2. **Secondary accuracy metric:** `tests_passed` (`0..8`) measured by the harness post-run.
3. **Efficiency & token metrics:** `wall_seconds`, `prompt_tokens`, `completion_tokens`, `total_tokens`, `cached_tokens`, `tool_calls_count`, `iterations_used`.
4. **Comparison & decision rule (REQ-7 AC2):**
   - Compute per-arm medians across the `k = 3` runs (`[A, B, C]`).
   - Arm **X** beats Arm **A** only if `median(full_pass_X) > median(full_pass_A)` OR (`median(full_pass_X) == median(full_pass_A)` AND `median(tests_passed_X) > median(tests_passed_A)`) OR (tied on pass metrics with strictly lower `median(prompt_tokens)` or `median(wall_seconds)` while `median(full_pass_X) == 1`).
   - If neither **B** nor **C** beats **A**, small-window mode stays opt-in (`CHAOS_ENGINE_SMALL_WINDOW_THRESHOLD` / `CHAOS_ENGINE_CONTEXT_WINDOW`), and `REPORT.md` states this outcome plainly without re-tuning.
5. **Artifact hygiene (REQ-7 AC3):** Keep per-run ledger (`TASK.jsonl`), scratchpad (`TASK.scratch.md` when present), continuation state (`TASK.cont.json` when present), and `run_result.json` with personal paths replaced by `<WORKDIR>`/`<HOME>`. Verify secret/public-safety checks pass on `experiments/small-window-ab/`.
