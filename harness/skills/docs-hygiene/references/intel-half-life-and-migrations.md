# Intel Half-Life, Security Test Proofs & Migration Immutability

Clean-room guidance for keeping external rules, security claims, migrations, and CI reports accurate over time (`+0 B` L1; ideas only from `everyinfra/seo-skills` `Apache-2.0` and `Zen-Labs-Corp/hatamoto` `Apache-2.0`, zero copied code or marks).

## 1. Self-Updating Intel Loop & P0-P3 Triage

- Classify tracked upstream findings with one severity rubric: `P0` (active break/exploit), `P1` (regression or high-risk drift), `P2` (stale assertion or moderate drift), `P3` (informational update).
- Record `source_id`, `verified_at_utc`, and `assertion_half_life_days` (default `11.0`) for time-sensitive external claims.
- Score decay via `harness/runtime/intel_watch.py::evaluate_half_life`: `ratio = 0.5 ** (age_days / half_life_days)`.
  - `fresh`: `ratio >= 0.5`
  - `decaying`: `0.25 <= ratio < 0.5` (schedule refresh)
  - `decayed`: `ratio < 0.25` (block reliance until re-verified)
- Pre-validate any fetched source URL with `intel_watch.ssrf_guard(url)` (HTTPS-only by default; rejects loopback, RFC1918, link-local, CGNAT, cloud metadata, multicast, reserved, unspecified, NAT64, 6to4, Teredo, and IPv4-mapped IPv6 addresses across all DNS records).

## 2. `SECURITY_MODEL.md` Test-Existence Proof

- Every test identifier cited in `SECURITY.md` or `SECURITY_MODEL.md` (`test_*` or `*Test[#method]`) must exist in test discovery.
- Enforce fail-closed via `intel_watch.verify_cited_security_tests(doc_text, discovered_tests)`; non-empty output fails CI so security claims never outlive deleted or renamed tests.

## 3. Applied-Migration Immutability

- Never edit a migration already applied to a shared branch or environment. Always append a new forward migration.
- Enforce in CI with `intel_watch.find_modified_applied_migrations(changed_paths, applied_migrations)` (normalizes `./` prefixes and POSIX/Windows separators); any match blocks merge.

## 4. Portable CI Output (`SARIF 2.1.0` & `JUnit`)

- Emit findings with `harness/runtime/sarif_junit.py::emit_sarif(findings, tool_name, version)` for code-scanning upload and `emit_junit_xml(findings, suite_name)` for test-summary UIs.
- Keep emitters pure stdlib, normalize URIs to `/`, map `P0`/`P1` -> `error`, `P2` -> `warning`, `P3` -> `note`, and XML-escape via `xml.etree.ElementTree`.
