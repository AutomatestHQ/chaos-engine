# Developer, five minutes

Frontend and backend teams follow the same evidence-driven loop. Specs, Business KB rules, and test plans live beside code diffs.

- **Backend start:** Hydrate the ticket (`tool.py intake <ref> --seed-plan`), check impacted domain rules (`tool.py kb impact <endpoint-or-symbol>`), and write a failing test checking status, payload schema, and error boundaries before editing production code.
- **Frontend start:** Seed deterministic state, fail on observable DOM/WCAG/state checks first, and automate repeatable walkthroughs with `tool.py guide-video <flow.yaml>`.

## Loop

1. Confirm the story is `ready`: single problem, falsifiable `AC-*` criteria aligned with [product owner](start-product-owner.md) and [scrum master](start-scrum-master.md) gates.
2. Agree failing automated checks across the right pyramid layers ([tester guide](start-tester.md), `test-engineering`) before baking implementation assumptions.
3. Build minimal, clean code on a fresh branch from `origin/main`, track progress in `ce-plan`, and sync `<overlay>/wiki/` or `docs/business-kb/` (`tool.py kb build-kb && tool.py vault lint`) when domain rules/routes change.
4. Open one Draft PR, pass one fresh-context adversarial review + all CI budgets/shards, fix every finding, and promote to Ready.

See host configuration under [tools](tools/) and installer details in [INSTALL.md](../install.md).

## Proof in this repo

```bash
python3 -m unittest tests.scripts.test_sdlc_flows_8059
```
