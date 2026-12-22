---
name: owner-consult
description: "Read-only product decision before cutting scope."
license: MIT
permissions:
  - read
---

# Owner consult

Read-only product decision. The consultant does not edit, commit, push, or post.

## When

Load this when the owner asks for a consultant or a product owner, or a scope cut is not already decided. Also run a read-only consultant subagent gate (#881) before flipping shared cross-cutting execution defaults (e.g., Cloud -> Local in `custom.properties`), pruning tracked visual baselines/assets (`dynamicObjectRepository/*/*/`), or refactoring multi-OS shell/PowerShell harnesses so hidden profile overrides, active asset hashes, and cross-OS breakages surface upfront.

## Rules

- The consultant returns decisions. It does not write code.
- When `user-overlay-pointer.md` (under `chaos-engine tool state-path`) lists a Resident Product Owner / Domain Consultant skill (`*-domain-po`), load it plus `chaos-engine tool kb brief "<topic>"` before deciding ([domain-business-dsl-layers.md](../../references/domain-business-dsl-layers.md)).
- No git writes. No GitHub posts. No pull request.
- Radio silence limits autonomous consultant decisions strictly to non-blocking, reversible trade-offs; `companions/style-card.md` wins for any blocking, irreversible, or external decision.
- When the owner asks for the highest capability, use the strongest model the host lists. Do not hand the decision to a cheaper writer.
- One decision per question. Stop after the record.
- A decision names ship, defer, or close-only, and the behavior.
- Parallel streams keep disjoint files.
- Do not restore FILE_CAP. Do not raise SIZE_CAP or BUNDLE_CAP unless the measured tree is already over and the owner ordered those bytes merged. Name the measured size in the cap comment.
- Billing, subscription, and refund actions follow [billing-action-verification.md](references/billing-action-verification.md) (live source, policy first, 5-state lifecycle, explicit owner approval before submit).

## Prompt

State the decisions required, the facts already verified, the paths live writers own, and the return shape. Do not tell the consultant to edit.
