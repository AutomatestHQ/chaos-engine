# External harness study procedure, gates, and worked example

Detailed checklist for [learn-from-external-harnesses](../SKILL.md).

## 1. Intake & inventory

1. Name source URL/path, question, and local target; verify real owner (not fork/impostor).
2. Pin 40-hex commit SHA, date, default branch, release tag; read pinned files only (never run source code, installers, or hooks).
3. Bound scope (`README`, skills, rules, commands, templates, hooks, docs, licence) and note skipped scope. Check maturity, breaking warnings, security notes, audit history, and prior studies (`previous pin: none (first look)` or delta).
4. Inventory local skill index, adjacent owners, and anti-bloat/retirement paths first (failing to do so invalidates any `new` verdict).
5. List source skills/rules/hooks, registration/retirement model, and always-on cost (MCP schemas, always-loaded prompts, SessionStart); pin quotes to `path + SHA`.

## 2. Licence, provenance, and mapping

Record licence + SPDX (`NOASSERTION`/missing blocks vendoring and source copying; keep verbatim SPDX in `LICENSE` and isolate disclaimers in `THIRD_PARTY_NOTICES.md`), copyright holder, and provenance (`source URL + commit SHA + date studied`). Audit transitive/optional platform binaries (`@ffmpeg-installer/*`, `theatric -> @theatre/studio`) and recursive `.gitmodules` / `CUDAExtension` / `CMakeLists.txt` subtrees (`diffoctreerast`, `FlexiCubes`) for copyleft/NC escalation. Never copy prompts, templates, adapters, or constants.

Map ideas: `| Idea | Verdict | Evidence | Proposed local change | Effort / priority |`. A learning request (#417/#418) does not promise a lessons spec; `already-have` and `reject` never become tickets/REQs. If none survive as `improve-existing` or `new`, output a short disposition (safety findings may still file under #417 near-miss). Include a **do-not-adopt** list.

- **Filing gate:** Each REQ needs `use-case:` (incident, current job, or owner ask); otherwise move to do-not-adopt with `reopen-trigger:`. Dedupe against open/closed issues; zero REQs is valid (comment on closest issue).
- **Speaker:** Name speaker for every decision/number/preference (owner: message id + short quote; agent: agent name; source: path + SHA or URL); keep `| Date (Africa/Cairo) | Decided by | Delegated by | Decision |`.

## 3. Anti-bloat gates (§6), output (§7), and prune (§8)

All §6 gates must pass for `new`: (1) prefer merge; (2) dedupe by intent; (3) indexed, linked from call site, `use when...` trigger, owner/family, §8 usage check; (4) no orphans; (5) tight `SKILL.md` (~150 lines) with deep detail in `references/`; (6) zero new always-on routes/MCP schemas/SessionStart dumps; (7) compact tables, no tree dumps.

Output a tracked ticket or draft-PR proposal (comment on open adoption ticket, or linked delta ticket if closed) with pin, local revision, previous pin, mapping table, do-not-adopt list, HOW/acceptance, licence/attribution, unread scope, and phases. Never auto-merge skill mutations. Audit trigger counts on review cadence (or monthly), retire/justify zero-use items, and feed improvements back via ticket-first path.

## Worked example (`github/spec-kit`)

Pin `https://github.com/github/spec-kit` @ `2ee2b1e8005905db05f5717300a469b3068b908f` (v1.4.0, MIT). Headings and constitution-shaped principles: `already-have`; converge/cross-artifact analyze/bounded clarify/live constitution check: `improve-existing`; `specify` CLI, `.specify/`, MCP server, host pack, workflow engine, copied prompts: `reject`. Drafts matched open tickets -> planned REQ count 0; comment on closest issue.
