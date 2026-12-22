# Advisory Panel — 5-Lens Committed Council

Use `tool.py perspectives` when stress-testing product, architecture, or strategy choices before execution.

## 5 Default Lenses

1. **Operator**: Execution feasibility, runbooks, single points of failure, rollback complexity.
2. **Skeptic**: Downside exposure, blast radius, second-order failure modes, cost of being wrong.
3. **Visionary**: 2-3 year architectural unlock, compounding leverage, optionality created.
4. **Customer Advocate**: Real user value, friction removed, clarity, onboarding burden.
5. **Finance Mind**: Unit economics, engineering ROI, build-vs-buy margin, maintenance drag.

Override or extend lenses per user in `user_paths.config_dir() / "advisory-panel.json"` (falling back to `.chaos-engine-user/advisory-panel.json`), or enable opt-in specialist seats via `--seats architect,security,qa,legal,gtm`. See [advisory-panel-perspectives.md](advisory-panel-perspectives.md) for the full `SPECIALIST_SEATS`, `domain_primary_seats`, and `5-0` unanimous `blind_spot_check` protocol.

```json
{
  "advisors": [
    {"name": "Operator", "weight": 1.2, "default_stance": "yes-with-conditions"}
  ],
  "short_circuit_trivial": true
}
```

## Decision Contract

- **Top-first Executive Summary:** `Vote: X for, Y against, Z conditional`, `Consensus`, `Key condition`.
- **Hard Commitment Only:** Each lens commits to `yes`, `no`, or `yes-with-conditions` (`"it depends"` is forbidden).
- **Fault Lines & Blind Spots:** Name explicit cross-advisor disagreements; flag unanimous panels with a Shared Blind Spot check.
- **Trivial Short-Circuit:** Pass `--trivial` on low-stakes reversible decisions to skip full panel ceremony.
