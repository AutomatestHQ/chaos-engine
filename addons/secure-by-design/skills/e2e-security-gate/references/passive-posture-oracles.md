# Passive E2E Security Posture Oracles

Defensive verification bars mapped to captured E2E artifacts (HAR 1.2, browser JSON bundles, declarative status matrices). No attack procedures or exploit payloads.

## Standards Mapping

| Domain | Bar | Primary Reference |
| --- | --- | --- |
| Transport & headers | `Strict-Transport-Security` on HTTPS, `X-Content-Type-Options: nosniff`, `Content-Security-Policy`, `frame-ancestors` or `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`, `Cache-Control: no-store` on auth endpoints, zero `http://` mixed content | OWASP ASVS 5.0.0 (V3, V14) |
| Session cookies | `HttpOnly`, `Secure`, `SameSite` (`Strict`/`Lax`; `None` requires `Secure`), `__Host-` (`Secure`, `Path=/`, no `Domain`), `__Secure-` (`Secure`) | OWASP ASVS 5.0.0 (V3) |
| CORS | Reject `Access-Control-Allow-Origin: *` or reflected request `Origin` paired with `Access-Control-Allow-Credentials: true` | OWASP ASVS 5.0.0 (V14) / API Top 10 2023 (API8) |
| Browser exposure | Zero sensitive query params (CWE-598), zero JWT/high-entropy secrets in `localStorage`/`sessionStorage` (CWE-922), zero console secret leaks (CWE-532), zero served `.map` files `200 OK` (CWE-200), zero server stack traces (CWE-209) | OWASP ASVS 5.0.0 (V8, V14) / MASVS-STORAGE |
| Authz status matrix | Unauthenticated requests return `401`; cross-role/BOLA/BFLA requests return `403` or `404` | OWASP API Top 10 2023 (API1, API2, API5) |

## Posture & Classification Gates

- Before inspecting artifacts, call `scan_posture(repo_owned, target_named, active_requested=False)` from `harness/skills/security-audit/verify.py`.
  - `stop`: abort with exit code `2` (unowned repo).
  - `design-only`: passive analysis of local captures permitted.
- Every finding is passed through `classify(repo_owned, verifier_is_writer, second_pass_verified)`:
  - `stop` when `repo_owned` is false.
  - `unconfirmed` when `verifier_is_writer` is true or `second_pass_verified` is false.
  - `confirmed` only after an independent second reviewer verifies it.

## Declarative Role Matrix Schema

```json
{
  "rules": [
    {
      "id": "orders-unauth",
      "role": "anonymous",
      "method": "GET",
      "path": "/api/orders/101",
      "expected_statuses": [401],
      "observed_status": 401
    }
  ]
}
```
