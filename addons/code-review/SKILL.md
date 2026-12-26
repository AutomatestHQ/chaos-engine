---
name: code-review
description: Use when running hybrid deterministic-pipeline and bounded-agentic code reviews across PR ranges, workspaces, or cold-start folders with 100% file-coverage ledgers and diff-only falsification.
license: MIT
---

# Hybrid Deterministic & Agentic Code Review (`+0 B` L1)

Opt-in pure-stdlib review governor separating hard deterministic selection, secret quarantine, stackable rule resolution, and diff-only falsification from bounded LLM reasoning.

## Entrypoints

- Deterministic zero-token preview & coupled bundle plan:
  `python3 addons/code-review/scripts/ocr_hybrid_review_governor.py --preview --mode workspace`
- Stackable rule-pack inspection with prompt-injection & supply-chain audit:
  `python3 addons/code-review/scripts/ocr_hybrid_review_governor.py --check-rules <rule.json>`

## Clean-Room Firewalls

1. **6-Gate Non-LLM Selector**: `binary -> secret_exclude (non-overridable) -> untracked_quarantine -> user_exclude -> user_include -> unsupported_ext / default_path / 80% token cap`, returning `NO_REVIEWABLE_FILES` instead of silent zero-file green exits.
2. **4-Layer Stackable Rules & Injection Guard**: Stacks `core-security + language + repo-architecture + brand-overlay`, refuses PR-head rule overrides, forces `--` on every Git argv call, and blocks unpinned `npx skills add` or `npm i -g @latest` commands.
3. **65K KV Budget Clamp & Truncation Fail-Closed**: Clamps local 65K `llama-server` prompt budgets to `<= 48,000` tokens and raises `TRUNCATED_REASONING_BUDGET` on length-truncated completions.
4. **External Line Re-Anchoring & Diff-Only Falsifier**: Re-anchors drifted LLM line numbers against diff hunk context and drops ungrounded hallucinations via a diff-only falsifier while preserving Stage-1 zero-token static defects at 100% recall.
