# Performance and Load Testing

Design repeatable load suites that catch latency/memory regressions before release.

## Test Profiles
- **Smoke:** 1–5 VUs for 1 min; verifies scripts and health endpoints cleanly before bigger runs.
- **Load (SLO):** Expected peak concurrency for 10–30 min; asserts `http_req_duration p(95)` and `p(99)` SLIs.
- **Stress / Breakpoint:** Step-load up to 2–3x peak until error rate or latency breaches thresholds; identify first bottleneck.
- **Soak / Endurance:** 70–80% peak for 2–4h to surface connection-pool, file-descriptor, and heap leaks.
- **Spike:** Sudden 5–10x burst to verify autoscaling, queue buffering, and backpressure.

## k6 Thresholds & Hygiene
```javascript
export const options = {
  thresholds: {
    http_req_failed: ["rate<0.01"],
    http_req_duration: ["p(95)<250", "p(99)<600"],
  },
};
```
- Separate setup/seed calls from timed `group()` transactions and keep realistic `sleep()` pacing.
- Output JSON/CTRF summary artifacts (`--summary-export`) rather than multi-megabyte raw logs.
- Compare against fixed hardware/dataset size; run heavy soak/stress tiers in nightly/release pipelines rather than PR blockers.
