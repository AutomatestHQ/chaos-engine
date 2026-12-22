# DAST, Security Scanning, and Fuzzing

Extend static audits with dynamic scanning and negative fuzzing on **owner-authorized local or staging targets only**.

## Authorization Gate
- Confirm target posture via `security-audit/verify.py` (`scan_posture(...) == "authorized"`) before active scanning. Never point active scanners at third-party or unapproved production hosts.

## Dynamic & Contract Fuzzing
- **OpenAPI / GraphQL Fuzzing:** Run Schemathesis or REST-ler with bounded examples (`--checks=all`, `--hypothesis-max-examples=50`) to catch 500 crashes, unvalidated schemas, and integer overflows.
- **OWASP ZAP Baseline / API Scan:** Run passive baseline checks (`zap-baseline.py -t <local-url>`) in ephemeral Docker containers to flag missing CSP/HSTS/cookie flags (`HttpOnly`, `SameSite`).
- **Property-Based Input Fuzzing:** Use Hypothesis / fast-check against parsers, JWT validators, and path normalizers to reject malformed UTF-8, NUL bytes, and traversal payloads cleanly.
- Assert SARIF/CTRF failure triage rules remain intact and escalate confirmed findings via a second independent verifier pass.
