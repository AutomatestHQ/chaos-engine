# External harness study procedure, gates, and worked example

Detailed checklist for [skill-forge](../SKILL.md).

## 1. Intake & inventory

1. Name source URL/path, question, and local target; verify real owner (not fork/impostor).
2. Pin 40-hex commit SHA, date, default branch, release tag; read pinned files only (never run source code, installers, or hooks).

## 2. Licence, provenance, and mapping

Record licence + SPDX (`NOASSERTION`/missing blocks vendoring and source copying; keep verbatim SPDX in `LICENSE` and isolate disclaimers in `THIRD_PARTY_NOTICES.md`), copyright holder, and provenance (`source URL + commit SHA + date studied`). Audit transitive/optional platform binaries (`@ffmpeg-installer/*`, `theatric -> @theatre/studio`) and recursive `.gitmodules` / `CUDAExtension` / `CMakeLists.txt` subtrees (`diffoctreerast`, `FlexiCubes`) for copyleft/NC escalation. Never copy prompts, templates, adapters, or constants.

- **Filing gate:** Each REQ needs `use-case:` (incident, current job, or owner ask); otherwise move to do-not-adopt with `reopen-trigger:`. Dedupe against open/closed issues; zero REQs is valid (comment on closest issue).
- **Speaker:** Name speaker for every decision/number/preference (owner: message id + short quote; agent: agent name; source: path + SHA or URL); keep `| Date (Africa/Cairo) | Decided by | Delegated by | Decision |`.

## 3. Anti-bloat gates (§6), output (§7), and prune (§8)

## Worked example (`github/spec-kit`)
