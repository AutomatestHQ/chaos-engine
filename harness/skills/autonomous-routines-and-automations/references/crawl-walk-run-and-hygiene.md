# Crawl-Walk-Run Promotion

- **`crawl`:** Read-only digest (0 false alarms / hallucinations over 3 runs).
- **`walk`:** Draft PRs or review packets (>=3 clean human-approved runs).
- **`run`:** Bounded reversible actions + weekly token/failure audit; Irreversible-5 stay human-gated.

## Subagent Anti-Churn Kill-Budget, Epic-First Takeover & Post-Delivery Reflection

- **Step-1 Runtime & Existing-Card Discovery:** Verify the required interpreter (`/usr/local/uv/python/cpython-3.14*/bin/python3.14`) and existing `addons/*` / `harness/skills/*` cards before authoring new files (`tracked_file_delta == +0 -0` when extending existing modules/tests avoids shard-registration and boilerplate ratchets).
- **Zero Byte-Shaving Loops & Hard Takeover:** Stop shrinking Epic bodies immediately once `<= 62,000` chars (`< 65,536`). If any delegated Builder subagent exceeds `50%` turn/wall-clock budget, stalls on optional env setup, or falls behind live `origin/main` commits, terminate all active subagents immediately and track remaining verified work directly into the open Wave Epic in place (`PATCH` via `gh_batch_api.py`).
- **Automatic Post-Delivery Dual-Surface Reflection:** At the end of every delivery or expedited Epic takeover—without waiting for a prompt—distill concrete technical lessons, update both portable packs and persistent skills (keeping raw OAuth/API secrets out-of-band via read-only disk/Drive references), and propagate brand-neutral L2 rules upstream (`+0 B` L1 growth).
- **Zero-Pollution Python 3.14 Pytest & Zombie-Subagent Guard:** Execute Python `3.14` test suites via `uv run --no-project --python /usr/local/uv/python/cpython-3.14*/bin/python3.14 --with pytest pytest -q ...` so `.venv/`, `uv.lock`, and `*.egg-info` never dirty the checkout before round-trip `diff -qr`; before emitting `WAITING_FOR_SUBAGENTS`, verify via transcript read that any formerly-`BLOCKED` subagent actually advanced a step after `send_message` rather than remaining an inert session.
