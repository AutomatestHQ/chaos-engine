# Acceptance Criteria Extraction and Gap Check

Extraction rules:
- Scans explicit `Acceptance Criteria`, `AC`, `Requirements`, and `Definition of Done` headings plus Gherkin (`Given`/`When`/`Then`) blocks and checklist items (`- [ ]`).
- Assigns stable IDs (`AC-1`, `AC-2`, ...) and classifies testability (`measurable` vs `vague`).

Ambiguity & gap detection:
- Flags unquantified adjectives (`fast`, `clean`, `proper`, `seamless`, `appropriate`) without thresholds or target symbols.
- Flags missing error/boundary expectations or undefined actors as open questions (`ambiguities`).
- With `--seed-plan`, populates structured plan steps mapped directly to `AC-*` items so delivery and `pre-done-review` trace every requirement.
