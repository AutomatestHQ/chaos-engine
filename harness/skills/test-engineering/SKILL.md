---
name: test-engineering
description: "Route unit, API, web/mobile E2E, DB, NFR & ISO 29119 tests."
license: MIT
---

# Test engineering

Hub: one spoke/L2 ref.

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
|ECR|[exploratory](references/exploratory-persona-ecr.md)|

Elsewhere: [test-design.md](../../references/test-design.md) · [tdd](../../references/execution-workflows.md#tdd) · [tdd-failure-modes](../../references/workflows/11-tdd.md#tdd-failure-modes) · [static-analysis](../../references/workflows/11-tdd.md#static-analysis-action_required-gate) · [complexity](../../references/complexity-gate.md) · `profiles/ai-sut/README.md`

Run [sdlc_flows.py](../../runtime/sdlc_flows.py) pre-Done (skip!=Done). Report verdict (~150t), counts, 1st fail, oracle, paths (<=15 fail lines, no HTML/SARIF). Never weaken tests/thresholds/analyzers.
CI: targeted local first; split >180s; `--write-timings` shards.
