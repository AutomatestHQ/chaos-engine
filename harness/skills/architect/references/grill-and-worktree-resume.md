# `/grill`, Fail-Closed Worktree Isolation & Safe `/resume`

Clean-room synthesis from Meta Muse Code (`v1.4.13+`, black-box docs only, 0 code) and `obra/superpowers` (MIT, zero-telemetry).

## 1. `/grill` Pre-Execution Plan Stress-Test Gate

Before mutating files, challenge the plan against:
- **Assumptions:** every claim backed by `file:line`, command output, or ticket AC.
- **Blast radius & rollback:** exact owned files, consumers, and single-command revert.
- **Failure modes:** timeout, partial write, cross-OS path/encoding, missing tool.
- **Budget & license:** `+0 B` L1 delta, `SIZE_CAP` impact, SPDX/CVE firewall pass.

## 2. Fail-Closed Child Worktree Isolation

When spawning a writer in an isolated git worktree:
- Require a verified, registered, distinct worktree path (never main checkout).
- If worktree creation, branch checkout, or containment check fails, **refuse spawn** immediately; never silently fall back to a shared checkout.

## 3. Interrupted Side-Effects on `/resume`

Record side-effecting steps in an append-only event log. If a step started without a completion event before crash/compaction:
- Mark it `UNKNOWN_OUTCOME_VERIFY_FIRST`.
- **Never** auto-replay non-idempotent actions (push, deploy, API POST, delete). Probe external state first, then append verified outcome or escalate.

## 4. Workflow & Post-Compaction Bootstrap

Sequence: `brainstorming -> writing-plans -> using-git-worktrees -> test-driven-development -> requesting-code-review`. On `SessionStart` / post-compaction, re-inject the router bootstrap and active plan state. Strip/forbid upstream version-ping telemetry (Zero-Telemetry Iron Law).

Optional host adapter note: Meta Muse Code (`SessionStart` hook, `muse acp` stdio) is L2-only (`+0 B` L0/L1).
