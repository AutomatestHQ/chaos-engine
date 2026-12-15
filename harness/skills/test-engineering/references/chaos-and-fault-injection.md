# Chaos Engineering, Toxiproxy, and Fault Injection

Verify graceful degradation under dependency latency, packet loss, and partial outages.

## Guardrails & Blast Radius
- Define steady-state hypothesis first (e.g., checkout returns cached recommendations `p99 < 400ms` when recommendation service is down).
- Restrict fault injection to disposable local Docker/Toxiproxy or tagged staging targets with automatic abort conditions.

## Common Fault Scenarios
- **Latency / Jitter:** Inject 3–10s upstream delays via Toxiproxy/WireMock to test client read/connect timeouts and retry budgets.
- **Connection Reset / 503:** Assert circuit breaker opens, fallback path responds, and non-idempotent POSTs are not blindly retried.
- **Clock Skew / Pool Exhaustion:** Saturate DB/HTTP pool sizes to confirm bounded queuing and `503 Retry-After` instead of OOM hangs.
- Clean up injected toxics in `finally` teardown hooks so subsequent tests inherit a healthy topology.
