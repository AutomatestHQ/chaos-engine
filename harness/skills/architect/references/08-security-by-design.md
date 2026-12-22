# 8. Security by Design

Trust boundaries first; STRIDE-lite.

## Rules

- Identify trust boundaries; data crossing needs validation.
- Least privilege for services, users, DB roles.
- Secrets in vault; never in code or logs.
- AuthN/Z at boundary; never rely on client.
- Input validation at edges; output encoding by context.

## STRIDE-lite

| Threat | Mitigation |
| --- | --- |
| Spoofing | Strong auth, MFA |
| Tampering | Integrity checks, signed tokens |
| Repudiation | Audit log |
| Info disclosure | Least privilege, encryption |
| DoS | Rate limit, quotas |
| Elevation | RBAC, sandbox |

## Failure modes

- Secret in repo/log.
- IDOR (no ownership check).
- SSRF (unvalidated URL).
- Overly broad service account.

## Threat model format

Draft from live code; when uncertain, pick the weaker-protection reading and flag it for owner confirmation. Persist a threat model file only with explicit owner yes.

- **Exposure & assets:** public/internal surfaces and high-value data or actions.
- **Actors & trust levels:** unauthenticated, caller-scoped, operator/admin, agent/tool runners.
- **Boundaries & invariants:** one testable security invariant per crossing.
- **Wanted / unwanted finding classes:** in-scope defect classes vs explicit non-goals/operator-controlled items.

## Checklist

- [ ] Threat model drafted using the format above (saved only with owner yes)
- [ ] Secrets scanned in CI
- [ ] AuthZ on every endpoint
- [ ] Dependency audit green
