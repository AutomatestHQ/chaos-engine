# DAST, Security Scanning, and Fuzzing

Extend static audits with dynamic scanning and negative fuzzing on **owner-authorized local or staging targets only**.

## Authorization Gate
- Confirm target posture via `security-audit/verify.py` (`scan_posture(...) == "authorized"`) before active scanning. Never point active scanners at third-party or unapproved production hosts.

## Dynamic & Contract Fuzzing
- **OpenAPI / GraphQL Fuzzing:** Run Schemathesis or REST-ler with bounded examples (`--checks=all`, `--hypothesis-max-examples=50`) to catch 500 crashes, unvalidated schemas, and integer overflows.
- **OWASP ZAP Baseline / API Scan:** Run passive baseline checks (`zap-baseline.py -t <local-url>`) in ephemeral Docker containers to flag missing CSP/HSTS/cookie flags (`HttpOnly`, `SameSite`).
- **Property-Based Input Fuzzing:** Use Hypothesis / fast-check against parsers, JWT validators, and path normalizers to reject malformed UTF-8, NUL bytes, and traversal payloads cleanly.
- Assert SARIF/CTRF failure triage rules remain intact and escalate confirmed findings via a second independent verifier pass.

## Authorized Sandbox Egress Contract
- Run active-scan workers on a Docker `--internal` zero-gateway network (`--read-only`, `--cap-drop ALL`, `--security-opt no-new-privileges:true`, zero Docker socket mount).
- Route authorized HTTP checks through a dedicated egress proxy enforcing `ALLOW_HOSTS`, DNS-resolved IP pinning (anti-rebinding), `Host`-header rewrite (anti-vhost smuggling), token-bucket RPS cap, and fail-closed `X-Chaos-Authorized-Run: <uuid>` header.
- Pin all scanner container images by `@sha256:` digest (reject tag-only or empty `{}` digest maps).
- Require double-consent target verification and fresh-context 2nd-agent reproduction paired with a benign `control` request (`verify_dual_oracle`).
