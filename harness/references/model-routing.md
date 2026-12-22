---
description: Use when configuring user-owned tier routing profiles, cache-stable prefixes, or quota-aware fallback.
---

# Model Routing

Task-tier model routing, overlay profiles, cache-stable prefixes, quota-aware fallback, and the strong-tier review gate.

## Task tiers

| Tier | Purpose | Effort | Retry behaviour |
|------|---------|--------|-----------------|
| `plan` | Architecture, spec, plan decomposition | highest reasoning effort | rate-limit back-off |
| `review` | Independent verification of diffs / PRs | high reasoning effort | rate-limit back-off |
| `execute` | Implementation work on assigned modules | standard effort | rate-limit back-off |
| `routine` | Trivial edits, formatting, small fixes | lowest effort | none needed |
| `bulk` | Parallel writes across many disjoint files | cheapest qualified | none needed |

Tiers are assembled in segment order from the overlay profile. The router selects one candidate per tier using `select_candidate()` and falls back through the segment-ordered list when a candidate is exhausted, on cooldown, or fails data-use validation.

## Overlay profile: `<overlay>/model-routing.json`

Place a JSON file at `.ce-routes/<project>/model-routing.json` (or any overlay path resolved by the harness). It must validate against [`schemas/model-routing.v1.json`](../schemas/model-routing.v1.json).

### Placeholder templates

Three template shapes are documented in the schema:

- **`strong-plus-free`** — one `strong` tier candidate plus one or more `free` candidates for routine/bulk work.
- **`strong-plus-local`** — one `strong` tier candidate paired with a local runtime model for offline use.
- **`single-model`** — a single model entry in one tier (common for projects that delegate everything to one endpoint).

Each template maps to `"tiers"` keys (`plan`, `review`, `execute`, `routine`, `bulk`). The `rates` object uses alias keys matching `"^.+$"` and holds per-alias pricing or metadata.

### Schema fields (subset)

| Field | Type | Description |
|-------|------|-------------|
| `schema` | const | Must be `"ce-model-routing.v1"` |
| `tiers` | object | Tier arrays; each item has `alias`, `transport`, `model`, `service_tier`, `data_use`, `max_concurrency`, `cache_min_tokens`, `cost_class` |
| `rates` | object | Per-alias numeric rates keyed by alias name |
| `routing.private` | boolean | When `true`, the project forbids training on its data |
| `routing.allow_may_train` | boolean | Override to permit `may-train` models when the project is not private |

## Data-use gate

Every candidate passes through `check_data_use()` before selection:

- If `routing.private` is `true`, candidates with `"data_use": "may-train"` are rejected.
- The default for `may-train` is **refuse** when the project is private.
- `secret_or_client_hit` candidates also block `may-train` by default unless `allow_may_train` is set.

## Prompt prefix-hash and segment ordering

The harness assembles prompt prefixes in a **fixed segment order**, independent of schema key ordering:

1. **Identity / core / companions** — identity card, ethics card, style card, AGENTS.md
2. **Role card** — the role-specific instruction block for the current tier
3. **Repo context** — sorted key-value pairs from `repo_context`
4. **Tool schemas** — each tool schema serialized with `json.dumps(sort_keys=True)`, sorted by `name` ascending
5. **Volatile tail** — any transient content (timestamps, run IDs) appended last so it does not affect the hash

The tool chain computes a prefix-hash via `tool.py prompt prefix-hash --kind <brief|review|entry>` so that the same profile and kind always produce the same SHA-256. Changing any of segments 1-4 changes the hash and forces re-selection of candidates. Segment 5 (volatile tail) is excluded from the hash; it only affects the full prompt text.

## Flex / batch durable lane

Service-tier models (`flex`, `batch`) are routed through the same segment logic but carry a caveat: **service-tier support must be probed before use**. The router calls `probe_service_tier()` to check whether the transport actually supports the requested `service_tier` (e.g., OpenCode's `service_tier` parameter or matching response headers). If the probe returns `"unavailable(service-tier)"`, the lane is marked **unavailable** and **never silently downgraded to `standard`**. Batch lanes may have longer latency and should not be used for interactive review gates.

## Error classes and retry behaviour

| Error class | Retry count | Notes |
|-------------|------------|-------|
| `rate-limit` | Back-off | Exponential back-off; respects `cooldown_s` per alias |
| `spend-rate` | Back-off | Per-account spend rate ceiling |
| `spend-cap` | **0** | Hard cap reached; must escalate to next tier |
| `quota-daily` | **0** | Daily quota exhausted; mark alias exhausted-until-reset |
| `capacity` | 2 | Temporary capacity issue on the transport (503) |
| `auth` | **0** | Authentication failure; do not retry same alias |

Zero-retry errors immediately advance to the next candidate in the segment. The router tracks `exhausted_aliases` and their `exhausted-until-reset` timestamps for doctor reporting.

## Doctor usage report

Run `python3 runtime/session_token_usage.py report` (repo-only; or `tool.py usage report`) to see a per-tier breakdown of token usage, cached-token share, fallbacks, retries, and estimated cost. The report accumulates records from task-routing-usage ledger files in the state directory. When no record has numeric `cached_input_tokens`, the report renders `Total cached tokens: unknown` and `Cached share: unknown`.

## Strong-tier review gate

Any change written by a `free` or `cheap` candidate requires a `review`-tier candidate with `cost_class: "strong"` and a **distinct alias** (the reviewer alias must differ from the writer alias) unless the owner explicitly opts in per task via an opt-in reference. The router enforces this through `strong_tier_review_problems()` which returns non-empty lists when the review gate is violated.

## Delegation ladder

This document does **not** restate the delegation ladder. See [delegation-ladder](../skills/chaos-engine/SKILL.md#delegation-ladder) for the full ladder policy. Model routing selects within a single rung; the ladder decides which rung to use.
