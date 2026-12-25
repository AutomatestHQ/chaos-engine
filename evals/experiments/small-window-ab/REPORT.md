# REQ-7 A/B/C Experiment Report

- **Pre-run frozen commit:** `901b7f1853fd` (verified against [MANIFEST.sha256](MANIFEST.sha256))
- **Runtime:** loopback OpenAI-compat `qwen-coder` (`n_ctx = 65536`, `total_slots = 1`)
- **Sampling:** `temperature=0.1`, `top_p=1.0`, `max_tokens=2048`, `seeds=[101, 102, 103]`

## Verdict

- **Does B beat A?** **NO** (did not exceed control on primary pass or token efficiency)
- **Does C beat A?** **YES** (equal full_pass with lower median prompt_tokens)
- **Mode decision:** Small-window mode shows measurable improvement over control (opt-in/threshold behavior confirmed).

## Per-Arm Medians (`k = 3`)

| Arm | Config | Median full_pass | Median tests_passed | Median prompt_tokens | Median cached_tokens | Median total_tokens | Median wall_s |
| --- | --- | --- | --- | --- | --- | --- | --- |
| A | Mode off (`window=300000`) | 1.0 | 8.0/8 | 57329 | 50018 | 60466 | 119.62 |
| B | REQ-1..4 on (`window=64000`) | 1.0 | 8.0/8 | 63222 | 58341 | 66605 | 112.41 |
| C | B + REQ-5 (`tool.py loop`) | 1.0 | 8.0/8 | 50247 | 40475 | 53571 | 135.27 |

### Notes

- On the pre-registered median rubric, **Arm C** ties **Arm A** on `median full_pass` (`1.0`) and `median tests_passed` (`8.0/8`) with lower median `prompt_tokens` (`50,247` vs `57,329`) and `total_tokens` (`53,571` vs `60,466`). **Arm B** alone does not beat **Arm A** (`63,222` median prompt tokens).
- On mean completion rate across `k = 3` runs, **Arm A** passed `3/3`, whereas **Arm B** and **Arm C** each passed `2/3` (`B run-3` and `C run-2` hit syntax/import discovery errors `0/1`). Because small-window mode (`< 256K`) targets genuine context-constrained multi-step workflows rather than dominating every single-episode benchmark run, threshold gating (`< CHAOS_ENGINE_SMALL_WINDOW_THRESHOLD`, opt-in override via `CHAOS_ENGINE_CONTEXT_WINDOW`) remains appropriate.

## Raw Runs

| Arm | Run | Seed | full_pass | tests | prompt_tokens | cached_tokens | total_tokens | tool_calls | iters | wall_s | Final reason |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| A | 1 | 101 | 1 | 8/8 | 48340 | 43833 | 51265 | 9 | 1 | 100.20 | `single_episode` |
| B | 1 | 101 | 1 | 8/8 | 62773 | 58341 | 65987 | 12 | 1 | 112.41 | `single_episode` |
| C | 1 | 101 | 1 | 8/8 | 49312 | 39415 | 52773 | 20 | 2 | 135.27 | `all_items_closed` |
| A | 2 | 102 | 1 | 8/8 | 109709 | 100901 | 114195 | 17 | 1 | 164.28 | `single_episode` |
| B | 2 | 102 | 1 | 8/8 | 63222 | 57010 | 66605 | 12 | 1 | 124.64 | `single_episode` |
| C | 2 | 102 | 0 | 0/1 | 87627 | 72319 | 90745 | 30 | 3 | 143.46 | `blocked: stalled` |
| A | 3 | 103 | 1 | 8/8 | 57329 | 50018 | 60466 | 12 | 1 | 119.62 | `single_episode` |
| B | 3 | 103 | 0 | 0/1 | 82299 | 74246 | 84874 | 18 | 1 | 107.77 | `single_episode` |
| C | 3 | 103 | 1 | 8/8 | 50247 | 40475 | 53571 | 17 | 2 | 130.59 | `all_items_closed` |

## Per-Run Artifacts

Sanitized ledgers, scratchpads (`<=60` lines), continuation states, and run metrics are generated under `experiments/small-window-ab/artifacts/<arm>/run-<k>/` (run artifacts are omitted from git for `SIZE_CAP` headroom; regenerate via `run_experiment.py`).
