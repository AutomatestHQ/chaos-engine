# Non-functional testing

Covers quality attributes outside functional correctness. Hub: [test-engineering](../SKILL.md). Load ONE L2 card per turn.

| Attribute | Reference |
| --- | --- |
| Performance, k6, JMeter, p95/p99 SLIs, soak & spike testing | [performance-and-load.md](performance-and-load.md) |
| Accessibility, WCAG 2.2 AA, axe-core, keyboard & contrast | [accessibility-wcag.md](accessibility-wcag.md) |
| Visual regression, snapshot baselines, dynamic masking | [visual-regression.md](visual-regression.md) |
| Chaos engineering, fault injection, blast-radius guards | [chaos-and-fault-injection.md](chaos-and-fault-injection.md) |
| Passive E2E security posture (headers, cookies, CORS, exposure, authz matrix) | [e2e-security-gate](../../../../addons/secure-by-design/skills/e2e-security-gate/SKILL.md) |

## Rules

- Quantify pass/fail thresholds (e.g., `p95 < 250ms`, `error_rate < 0.5%`, zero critical axe violations) before running.
- Isolate load/chaos traffic to staging or ephemeral test targets; never target production without an owner-signed runbook.
- Record baseline hardware/dataset specs alongside latency numbers so regressions stay comparable across runs.
