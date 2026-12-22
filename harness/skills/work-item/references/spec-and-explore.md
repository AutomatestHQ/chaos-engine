# Work-item speaker, explore, and self-review rules

Detailed checklists for [work-item](../SKILL.md).

## Speaker & Required Spec Kit sections

Every decision/number/preference names its speaker (owner: message id + short quote; agent: name; source: path + SHA or URL) in `| Date (Africa/Cairo) | Decided by | Delegated by | Decision |`. Lessons REQs require `use-case:` (otherwise move to do-not-adopt with `reopen-trigger:`); only `improve-existing` or `new` become tickets.

Include `User Scenarios & Testing`, `Edge Cases`, `Functional Requirements`, `Success Criteria`, `Assumptions` or `Out of scope` (preserve adopter template fields). On rewrites, specialize User Story, `FR-*`, and `SC-*` from the issue's acceptance (`scripts.agents.issue_filing.rewrite_body_spec_kit` lives in `AutomatestHQ/shaft`, not here).

## Explore before writing (K1–K8)

Check duplicates, parents, and prior lessons first.
- **K1:** Inventory observable defects before cause (visual/terminal: counts vs total, code-block text, duplicates, cursor, alignment/width, asset proportions, truncation, wrapping, leftover rows as `found` or `checked-clean`; non-visual skips in 1 line); list `D1..Dn`.
- **K2:** Label causes `hypothesis` or `confirmed: <permalink or repro>`.
- **K3–K6:** Verify maps 1:1 to `D*`/`SC-*`; cite existing tests/linters/checks; name exit/error/interrupt cleanup; run inspect/confirm -> fix -> verify -> finalize.
- **K7–K8:** Cover or exclude non-TTY/CI, `NO_COLOR`, `LANG=C`, resize, Windows parity; name pre-fix failing golden/snapshot per visual defect.

Write from [spec template](../../../references/lean-agile.md#spec-template) with SHA permalinks; linked research docs never duplicate the brief.

## Spec self-review

- [ ] K1 complete; causes labelled `hypothesis`/`confirmed` with link.
- [ ] Verify maps 1:1 to `D*`/`SC-*`; regression tests, existing gates, cleanup, K7 covered/excluded.
- [ ] Fresh agent can start step 1 (cheap-model dry run required for public-contract/hard-to-reverse); finalization lists doc moves, link updates, branch+SHA deletes.

A multi-file work item decomposes into steps of at most 2 files, under 20K context, with one verify command, whenever a small or local writer may implement it.
