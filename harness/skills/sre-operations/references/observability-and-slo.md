# Observability and SLO

Measure user-visible outcomes.

## Rules

- Structured logs with correlation id.
- RED metrics (rate, errors, duration) per service.
- Distributed tracing across boundaries.
- SLO with error budget; alert on burn rate.

## Failure modes

- Alert fatigue (alert on causes).
- Missing cardinality control.
- No SLO.

## Checklist

- [ ] SLO defined
- [ ] Dashboards exist
- [ ] Alerts on symptoms
- [ ] Runbook linked
