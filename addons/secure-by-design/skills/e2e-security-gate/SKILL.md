---
name: e2e-security-gate
description: Use at the final stage of E2E test suites to passively verify HTTP headers, cookies, CORS, browser exposure, and role/authz status matrices.
license: MIT
---

# Final-Stage Passive E2E Security Posture Gate

Opt-in defensive verification skill (`+0 B` always-loaded L1 growth). Run **after** Playwright, Selenium BiDi, or API functional journeys complete, inspecting captured traffic and browser state passively. Zero exploit payloads, zero fuzzing strings, zero active probing.

## Gate & Scope

1. Confirm target ownership with `scan_posture(repo_owned, target_named, active_requested=False)` in [verify.py](../../../../harness/skills/security-audit/verify.py). Stop immediately on `stop`.
2. Run [verify_e2e_security_posture.py](../../scripts/verify_e2e_security_posture.py) against recorded HAR 1.2 files, Playwright/Selenium BiDi JSON bundles, and declarative role/authz status matrices:
   ```text
   <python> addons/secure-by-design/scripts/verify_e2e_security_posture.py --har <capture.har> --browser-bundle <bundle.json> --oracle-matrix <matrix.json> --format text --repo-owned
   ```
3. Classify findings with `classify(repo_owned, verifier_is_writer, second_pass_verified)` in [verify.py](../../../../harness/skills/security-audit/verify.py). Findings remain `unconfirmed` until an independent second pass verifies them.
4. Emit compact verdicts (`<= 15` lines in `text` mode) or machine-readable `json`, `sarif` (2.1.0), or `ctrf` reports.

## References

| Need | Load |
| --- | --- |
| OWASP ASVS 5.0.0, API Top 10 2023, MASVS passive bars & matrix schema | [passive-posture-oracles.md](references/passive-posture-oracles.md) |
| Parent add-on router | [secure-by-design](../../SKILL.md) |
