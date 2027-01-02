---
name: lastkv-donor-lse-and-spdx-gate
description: Use when enforcing multi-zone LSE merge, RULER vt anchor retention, B=1/cold-prefill guards, and 4-axis LastKV SPDX provenance.
license: MIT
---

# LastKV Donor LSE & 4-Axis SPDX Gate

Module: `scripts/lastkv_crosslayer_governor.py` (+0 B `always-loaded-budget.json`).

1. `merge_lse_zones`: Online-softmax LSE merge over `(vec, lse, v_scale)` with `-inf` empty-zone guards (`0` NaN).
2. `plan_anchor_augmented_zones`: Retains per-layer `sink + lexical/vt pointer anchors` (`< 3%` extra KV) alongside `1C` local ring and `1L` donor history.
3. `arbitrate_concurrency_crossover`: Blocks `B=1` `0.83x` decode regression, `9.54x` cold-prefill cliffs, and `> 4,740 MiB` `rog` workloads.
4. `audit_lastkv_provenance_and_supply_chain`: Fail-closed 4-axis HF tag-laundering, HTTP 401, `site-packages` monkey-patch, and remote-code execution gate.
