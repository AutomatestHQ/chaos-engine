# External Review Triage

Evidence-first workflow for inbound feedback from independent human reviewers, stakeholders, or automated/AI review tools on code, media, decks, UI, or documents. Complements — does not replace — ChaosEngine's internal adversarial reviewer role.

## 5-Step Triage Workflow

1. **Stage all inputs in the workspace.** Copy attachments into a durable workspace path (for example `inputs/review_<ver>.md` or `inputs/<pack>.zip`) and extract into a task scratch directory inside the workspace (avoid ephemeral `/tmp`, which subagents or later sessions may not access). Treat bundled configs, scripts, or drop-in components as proposals — never auto-install or overwrite shared rules.
2. **Build the Claim Table.** Record one row per claim, including every concrete number (timestamps, sizes, scales, counts). Put paraphrased or second-hand claims on separate rows so wording drift is verified independently:
   - Columns: `id` | `severity` | `location/timestamp` | `claim` | `prescribed_fix` | `verdict` | `evidence_path` | `action_taken`
3. **Verify each claim on objective evidence before editing.** Inspect the exact artifact revision the reviewer saw. Measure directly (frame crops with zone guides, luma/flash scans, segment loudness, DOM/layout geometry, font/fallback renders, or source-of-truth text). Assign exactly one verdict per row:
   - `CONFIRMED` — defect reproduces as stated.
   - `PARTLY CONFIRMED` — state explicitly which part holds and which does not.
   - `REJECTED` — defect does not reproduce; cite an inspectable evidence artifact path. Prose-only rejection is forbidden.
4. **Apply the intent, not the blind literal patch.** Fix the root cause while meeting the reviewer's acceptance target. When measurement disproves the reviewer's exact timestamp, scale, or anchor (or shows a collision), use the measured value and log why. Adopt diagnostic overlays as-is when helpful; re-implement functional fixes in project conventions rather than dropping in conflicting external files. Fold only generalized, privacy-scrubbed rules into shared skills.
5. **Log, re-gate, and report honestly.** Write `review_findings_log.md` beside the evidence artifacts, re-run the **entire** QA gate on the updated revision (never only the single previously failing check), and list anything still unproven (human listening, likeness, licensing). Keep owner approval gates on rights, publishing, or spend.

## Don't Rules

- Never patch an unverified claim: reviewers and AI tools hallucinate glitches or misreport causes/timestamps.
- Never reject a claim with prose alone: every `REJECTED` row requires an inspectable workspace evidence path.
- Never install bundled reviewer configs/skills verbatim without stripping project specifics and checking shared conventions.
- Never re-run only the single check that failed: one fix can regress neighboring checks.
- **Hard-ban non-downgrade invariant:** refute false-positive `P0`/`P1` claims from primary evidence, **except** verified `HB*` hard-ban hits, which cannot be downgraded to `P2`/minor or waived regardless of duration or visual size.
- **Delta re-review & calibration:** pass `{changed_files_or_frames, fixed_issue_ids}` on re-reviews (focus on changed regions; do not re-litigate closed items). Tag each claim `measured` or `eyeballed`, and apply persisted `calibration_offset` when evaluating critic medians.

## Reusable `review_findings_log.md` Template

```markdown
# Review Findings Log — <deliverable> (<revision>)

- Source: <reviewer-or-tool> (`inputs/review_<ver>.md`)
- Verified against revision: <sha-or-version>

| id | severity | location/timestamp | claim | prescribed_fix | verdict | evidence_path | action_taken |
| --- | --- | --- | --- | --- | --- | --- | --- |
| R1 | high | <loc> | <claim> | <fix> | CONFIRMED / PARTLY CONFIRMED / REJECTED | `<workspace-evidence-path>` | <root-cause fix or rationale> |

## Full QA Re-gate
- Command(s): `<full-gate-command>`
- Result: <pass / fail / unproven>

## Still Unproven
- <human listening, likeness, licensing, or `none` (verified: <how>)>
```
