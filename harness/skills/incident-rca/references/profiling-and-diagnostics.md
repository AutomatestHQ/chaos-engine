# Profiling and Diagnostics

Measure, don't guess.

## Steps

- Collect logs/metrics/traces with correlation id.
- Profile CPU/memory/IO at peak.
- Capture thread dumps / core on hang.
- Compare good vs bad (diff config, data, traffic).

## Failure modes

- Logging sensitive data.
- Profiling in prod without sampling.
- Ignoring tail latency.

## Checklist

- [ ] Correlation id present
- [ ] Profile captured
- [ ] Good/bad diff done
- [ ] Evidence attached
