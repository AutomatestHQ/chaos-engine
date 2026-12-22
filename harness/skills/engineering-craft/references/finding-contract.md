# Review Finding Contract

Use with [code-review-standards.md](code-review-standards.md) and [change-review-method.md](change-review-method.md). Every finding must satisfy this contract before it is reported as confirmed.

## 1. Required Finding Fields & Evidence Rule

- **Severity & Floor:** `Blocker`, `Major`, `Minor`, or `Nit`. Auth/tenant bypass, data loss/corruption, silent secret exposure, or gate bypass has a severity floor of `Blocker` (never downgraded to Minor/Nit).
- **Location & Quoted Line:** Repository-relative `file:line` plus the **verbatim quoted line** from the inspected file. Without a quoted line from live code, severity is capped and status stays `needs-validation` with the explicit blocker named.
- **Concrete Trigger:** Exact input sequence, state, or caller interaction that triggers the defect.
- **Root-Cause Grouping:** Group duplicate symptoms under one root cause. When a defect is confirmed, check [variant-search.md](../../incident-rca/references/variant-search.md).

## 2. Confidence, Refutation & Vocabulary Mapping

| Review status | Rule | Delegation mapping ([02-delegation-b.md](../../../references/workflows/02-delegation-b.md)) |
| --- | --- | --- |
| `confirmed` | Quoted `file:line`, verified trigger, no refuting guard on path | `confirmed` |
| `needs-validation` | Unverified assumption, missing caller/runtime check, or no quoted line (blocker named) | `unproven` |
| `set-aside` | Refuted by a **cited `file:line`** showing the invariant holds ("unlikely" is never valid) | `refuted` |

- **Doubt is lowered, never deleted silently:** If evidence is incomplete, downgrade to `needs-validation` rather than inventing certainty or dropping the concern without a refuting line.
- **Compounding defects:** Multiple `Minor` or `Major` issues along one flow can chain into a `Blocker` (e.g., missing validation + stale cache + silent fallback). Record the combined chain explicitly.

## 3. Chat Summary Format (<= 10 Lines)

Keep chat output crisp:

1. `Verdict:` `approve | request-changes | needs-validation` + coverage status (`complete | partial`)
2. Ranked findings: `- [Severity] file:line — root cause + trigger` (up to 6 lines)
3. `Set-aside:` count + key cited lines
4. `Not reviewed:` excluded/blocked paths or unrun checks
