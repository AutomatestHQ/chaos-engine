---
name: test-engineering
description: "Route unit, API, web/mobile E2E, DB, NFR & ISO 29119 tests."
license: MIT
---

# Test engineering

Hub. One spoke or L2 reference.

|Level|Load|
|-|-|
|Unit|[unit-and-component-testing](references/unit-and-component-testing.md)|
|API|[api-integration-testing](references/api-integration-testing.md)|
|DB|[database-testing](references/database-testing.md)|
|Journey|[e2e-scenario-orchestration](references/e2e-scenario-orchestration.md)|
|Web|[web-e2e-automation](references/web-e2e-automation.md)|
|Mobile|[mobile-testing](references/mobile-testing.md)|
|NFR/Sec|[non-functional](references/non-functional-testing.md), [security](../security-audit/SKILL.md)|
|Env|[test-env-setup](../test-env-setup/SKILL.md)|

|Need|Load|
|-|-|
|Design/plan|[test-analysis-design.md](references/test-analysis-design.md)|
|Static/coverage|[test-evidence-static.md](references/test-evidence-static.md)|
|Flake/reports|[test-report-flake.md](references/test-report-flake.md)|
|Seed/data|[test-data-builders-and-seeding.md](references/test-data-builders-and-seeding.md)|
|Mindmap/JUnit|[domain-mindmap.md](references/domain-mindmap.md)|
|Legacy/parity|[characterization-and-parity.md](references/characterization-and-parity.md)|
|Traffic/HAR|[traffic-to-spec.md](references/traffic-to-spec.md)|

Elsewhere: [test-design.md](../../references/test-design.md) · [tdd](../../references/execution-workflows.md#tdd) · [tdd-failure-modes](../../references/workflows/11-tdd.md#tdd-failure-modes) · [static-analysis](../../references/workflows/11-tdd.md#static-analysis-action_required-gate) · [complexity](../../references/complexity-gate.md) · `profiles/ai-sut/README.md`

Run [sdlc_flows.py](../../runtime/sdlc_flows.py) before Done; skipped != Done. Report verdict (~150 tokens), counts, first failure, oracle, artifact paths (<=15 failure lines, no raw HTML/SARIF). Never weaken tests, thresholds, or analyzers.
CI velocity: run targeted suites locally first, split monolithic suites (>180s) for balanced shards, and record file-level JUnit timings (`run_test_shard.py --write-timings`).
