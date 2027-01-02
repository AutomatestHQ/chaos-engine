---
name: long-horizon-sink-and-spdx-gate
description: "Use when gating long-horizon generation models on split SPDX provenance, halo-overlap shard budgets, and safe checkpoint loading."
license: MIT
---

# Long-Horizon Sink and SPDX Gate

Module: `scripts/longlive_horizon_governor.py` (`+0 B` `always-loaded-budget.json`).

1. `evaluate_split_spdx`: Fail-closed verification of 40-hex commit SHA plus separate code, weights, and dataset SPDX allowlists.
2. `plan_balanced_halo_shards`: Balanced clean/noisy frame sharding with halo-overlap budget check (`halo_cost_ratio <= 0.15`).
3. `audit_checkpoint_and_config_parity`: Fail-closed `weights_only=True`, LoRA double-merge, quantized buffer cast, and config deep-copy parity gate.
