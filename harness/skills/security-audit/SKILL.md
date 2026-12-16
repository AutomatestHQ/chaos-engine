---
name: security-audit
description: "Use when auditing a repository we own or designing executable security tests; a 2nd pass confirms all findings."
license: MIT
---

# Security audit

Route row; load this body on demand. Do not paste the body into the always-loaded card.

License check 2026-11-10: the studied Cloudflare skill was MIT. This file is original and does not copy that skill.

## Scope

Brain first: trace call paths and trust boundaries with Graphify (`tool.py graphify path|explain`) and check security invariants via `tool.py memory query`.

Audit only a repository the owner names and that we are allowed to change. If the target is not a repository we own, stop. Do not produce attack steps.

## Mode

| Mode | Posture |
| --- | --- |
| `audit` | Read-only review of the owned repository. |
| `executable-tests` | In-repo negative tests. `scan_posture` stays `design-only`. |
| `active-scan` | Only when `scan_posture` returns `authorized` for a named local, disposable, or owner-authorized target. |

Call `scan_posture(repo_owned, target_named, active_requested, authorized_target=False)` in [verify.py](verify.py). `stop` ends the task. `design-only` may design tests and must not send active traffic.

## Findings

A finding is unconfirmed until a second pass by someone other than the writer verifies it. The writer cannot confirm their own finding.

Do not include exploit procedures, payloads, or covert access steps.

Classifier: `classify(repo_owned, verifier_is_writer, second_pass_verified)` in [verify.py](verify.py).

## Cards

| Need | Load |
| --- | --- |
| Code-reading invariants, trust levels, false-positive & sabotage checks | [review-method.md](references/review-method.md) |
| Payment/workflow logic & tenant/data-lifecycle delta | [review-logic-and-data.md](references/review-logic-and-data.md) |
| Web auth/ASVS boundaries & AI agent/MCP permissions | [review-auth-and-agents.md](references/review-auth-and-agents.md) |

Standards and the control stack: [security pyramid](references/security-pyramid.md); dynamic scanning & fuzzing: [dast-and-fuzzing](references/dast-and-fuzzing.md); zero-trust tunnels, CGNAT beacons & hardware locks: [zero-trust-tunnels-and-hardware-locks](references/zero-trust-tunnels-and-hardware-locks.md); supply-chain/CVE/release hygiene: [ci-cd/release-and-dependency-hygiene.md](../ci-cd/references/release-and-dependency-hygiene.md).
