# Small-Window A/B/C Experiment (`#495` REQ-7)

Evaluates ChaosEngine small-window mode (`#495` REQ-1..5) against a local 64K OpenAI-compatible runtime (`http://127.0.0.1:8080/v1`, model alias `qwen-coder`, `n_ctx = 65536`, `total_slots = 1`) using the falsifiable `#45` method.

## Arms

1. **Arm A (mode off):** `CHAOS_ENGINE_CONTEXT_WINDOW=300000` (above 256K threshold; full `tool.py entry --full` card, no item decomposition, no scratchpad/Check gate, no REQ-5 continuation loop).
2. **Arm B (REQ-1..4 on, REQ-5 off):** `CHAOS_ENGINE_CONTEXT_WINDOW=64000` (`ultra-lean` compact entry + `micro-worker.md`, static prefix before dynamic state, 3-item `<=3`-file ledger decomposition, working-tree Check verification, `<=60`-line atomic scratchpad), single worker episode without REQ-5 re-prompting.
3. **Arm C (B + REQ-5 on):** Identical to Arm B plus `tool.py loop` (`hooks/continuation_gate.py:evaluate_continuation`), re-prompting on `resume TASK` until all open items pass Check or continuation halts.

## Procedure

1. Freeze and commit `README.md`, `PROMPT.md`, `RUBRIC.md`, `run_experiment.py`, and `fixture/` alongside `MANIFEST.sha256` before Run 1.
2. Execute `k = 3` sequential runs per arm (`seeds = [101, 102, 103]`, `temperature = 0.1`, `top_p = 1.0`, `max_tokens = 2048`) in fresh temporary git repositories copied cleanly from the committed `fixture/`.
3. Record raw per-run metrics and sanitized ledgers/scratchpads under `artifacts/<arm>/run-<k>/`.
4. Compute per-arm medians and raw tables in `REPORT.md`, stating plainly whether **B** or **C** beats **A**.
