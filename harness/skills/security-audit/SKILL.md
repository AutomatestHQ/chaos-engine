---
name: security-audit
description: "Use when auditing a repository we own or designing executable security tests; a 2nd pass confirms all findings."
license: MIT
---

# Security audit

Load on demand; never paste into the always-loaded card.
License check 2026-11-10: studied Cloudflare skill was MIT; original file, no copy.

## Scope

Brain first: trace call paths and trust boundaries with Graphify (`tool.py graphify path|explain`) and invariants via `tool.py memory query`.
Audit only an owner-named repository we may change. Stop if unowned; never emit attack steps, exploit payloads, or covert access procedures.

## Mode

| Mode | Posture |
| --- | --- |
| `audit` | Read-only review of owned repo. |
| `executable-tests` | In-repo negative tests; `scan_posture` stays `design-only`. |
| `active-scan` | Only when `scan_posture` returns `authorized` for an owner-authorized target. |

Call `scan_posture(repo_owned, target_named, active_requested, authorized_target=False)` in [verify.py](verify.py). `stop` ends the task.

## Findings

Unconfirmed until another reviewer's second pass verifies it; writers never self-confirm.
Flag `.pkl` caches, `pickle.load` on repo files, MIT->GPL imports, unhashed downloaders.
Classifier: `classify(repo_owned, verifier_is_writer, second_pass_verified)` in [verify.py](verify.py).

## Cards

| Need | Load |
| --- | --- |
| Code-reading invariants, trust levels, sabotage checks | [review-method.md](references/review-method.md) |
| Payment/workflow logic & tenant/data delta | [review-logic-and-data.md](references/review-logic-and-data.md) |
| Web auth/ASVS & AI agent/MCP permissions | [review-auth-and-agents.md](references/review-auth-and-agents.md) |

Also: [security pyramid](references/security-pyramid.md); [dast-and-fuzzing](references/dast-and-fuzzing.md); [poc-receipt-contract](references/poc-receipt-contract.md); [zero-trust-tunnels-and-hardware-locks](references/zero-trust-tunnels-and-hardware-locks.md); [wave8-media-supply-chain](references/wave8-media-supply-chain.md); opt-in `addons/secure-by-design/skills/e2e-security-gate/SKILL.md`; [ci-cd/release-and-dependency-hygiene.md](../ci-cd/references/release-and-dependency-hygiene.md).
