| Section | Lines |
| --- | --- |
| ChaosEngine installer program | 27 |
| Contents | 35 |
| Goal | 55 |
| Profiles | 67 |
| Current root owners (live files, 2026-09-08) | 81 |
| Deterministic merge | 109 |
| Success with agent prompt | 176 |
| Branded installers | 214 |
| Install guide | 225 |
| Agentic one-command prompt | 267 |
| Child work streams | 281 |
| Official self-heal | 302 |
| Out of scope | 305 |
| Proof for this spec PR | 314 |
| Installer program executable specification | 323 |
| Harness maintenance | 368 |
| Profile slow installs | 520 |
| Gemini quota-wait | 549 |
| Moving-channel version pin policy | 571 |
| Capability profiles | 602 |
| Designer profile | 630 |
| Bot entry, on demand | 661 |
| Playbook: promotion and orchestrated runtime | 683 |

# ChaosEngine installer program

Spec-only contract for the installer rewrite. This file does not implement
`install.py`, `hosts.py`, or the wrappers. Delivery PRs for the children
implement it. Live operator steps today remain in [`self-install.md`](self-install.md).
Caller matrices and acceptance proof live in
[`installer-program-executable-spec.md`](installer-program.md#installer-program-executable-specification).

## Contents

- [Goal](#goal)
- [Profiles](#profiles)
- [Current root owners (live files, 2026-09-08)](#current-root-owners-live-files-2026-09-08)
- [Deterministic merge](#deterministic-merge)
- [Success with agent prompt](#success-with-agent-prompt)
- [Branded installers](#branded-installers)
- [Install guide](#install-guide)
- [Agentic one-command prompt](#agentic-one-command-prompt)
- [Child work streams](#child-work-streams)
- [Official self-heal](#official-self-heal)
- [Out of scope](#out-of-scope)
- [Proof for this spec PR](#proof-for-this-spec-pr)

Triggered by Windows verify failure (`CE-INSTALL-FAILED`, unhealthy
`hooks` + `mcps`, `win32`, `distribution=repository`, core rematerialized).
Those closed items repaired other failure classes; they do not cover this
program.

## Goal

One official one-liner installs or upgrades ChaosEngine in three project
shapes (empty, pack-matched (repository profile), unmatched) and
leaves the operator with either:

1. **Healthy doctor**, or
2. **Success with an agent merge prompt** when a deterministic merge of
   existing agent configuration is impossible.

Unmergeable foreign agent configuration is not an install failure.

## Profiles

The shipped [java pack](../packs/java/pack.md) is the only pack matcher today:
it matches root build-manifest artifact ids and requires its tool server.

| Profile | Target shape | Distribution | Pack tool server |
| --- | --- | --- | --- |
| Empty | New directory, no build manifest, no prior ChaosEngine or host files | `portable` | Absent; optional, not required for health |
| Pack-matched | Root build manifest whose project, module, or dependency artifact ids include a profile `installWhen.mavenArtifactIds` value | `repository` | Required when a root build manifest exists |
| Unmatched | Existing project files, no matching pack artifact id (Python, Node, mixed, or a build manifest that does not match) | `portable` | Optional; absence is not unhealthy |

Upgrade of a profile is the same one-liner on a tree that already has a verified
`.chaos-engine/` from that profile.

## Current root owners (live files, 2026-09-08)

These are the behaviors the rewrite must change or keep. Live code outranks this
paragraph if they drift; re-read before implementing.

- Host instruction merge (`hosts.py` `instruction_content`): if
  `<!-- CHAOSENGINE:START -->` / `END` already exist and the desired block is
  not an exact substring, raise `ChaosEngine instruction collision` and fail
  the install. Foreign prose without markers is appended.
- Marker-owned text (`replace_owned_text_block`): zero markers append; exactly
  one start and one end replace the owned span; any other count raises
  `{label} collision`.
- MCP / Codex: unknown same-name servers raise `ChaosEngine MCP server
  collision` / `Codex configuration collision`. Foreign servers outside owned
  markers are kept (`without_chaos_hooks`, Codex CE-owned table strip).
- Verify (`install.py` `doctor_with_dependencies`): if managed Python is
  missing, **both** `hooks` and `mcps` become `recovery-required` with **no**
  component `detail` or `code`. That is the cheapest shared explanation for
  listing both names after a successful core rematerialize.
- Hook probe (`hosts.py` `hook_runtime_healthy`): run `UserPromptSubmit`,
  `PreToolUse`, `PostToolUse` through
  `{managed_python} .chaos-engine/hooks/guard.py`. Any non-zero exit, invalid
  JSON, timeout, or missing interpreter returns `False`.
- MCP probe (`hosts.py` `mcp_runtime_status`): palace health, then
  `memory-mcp` + `mempalace-mcp` initialize/tools-list. Memory
  `HEAD != origin/<default>` is already `compatible-legacy` . Other probe
  failures fail verify.

## Deterministic merge

Merge is a pure function of `(existing bytes, desired owned bytes, file class)`.
Same inputs, same outputs, no LLM, no interactive prompt during the one-liner.

### File classes

| Class | Examples | Merge rule |
| --- | --- | --- |
| Marker-owned text | `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `.github/copilot-instructions.md`, `.gitignore` runtime block, `.gitattributes` EOL block | Replace the single `START`/`END` span with the current owned block. Append the block when markers are absent. Keep all bytes outside the span. Owned instruction markers always name `.chaos-engine/` (Copilot uses `../.chaos-engine/`); never source `chaos-engine/`. |
| Marker-owned JSON/TOML sections | generated Codex config `# CHAOSENGINE:START`…`END`, Claude/Grok/Gemini/Copilot hook documents | Same span rule. Foreign keys, handlers, and MCP servers outside the span stay. |
| Named owned records | CE MCP servers `chaosengine-memory`, `chaosengine-mempalace`, `context7`, `chrome-devtools-mcp`, `maven-tools-mcp`; CE hook commands that `chaos_hook_command` recognizes | Upsert exact owned records. Delete only exact recognized legacy names already covered by tests (legacy Memory server id, bare `mempalace`, local-npx Context7, covered Docker/JAR shapes). |
| Receipt-owned whole files | `.chaos-engine/**`, plugin manifests ChaosEngine publishes, role adapters it writes | Replace from the verified payload. |
| Persistent data | tracked durable `.memory/**` + `mempalace.yaml`; untracked palace indexes / `graphify-out` / `.memory` runtime | Never delete or convert on install/upgrade. |
| Foreign | Anything else in those files | Byte-preserve. |

### Mergeable

A file is mergeable when every owned span and named record can be applied
without dropping or rewriting foreign bytes, and the result still parses as
that file's format (Markdown, JSON, TOML, hook JSON).

Idempotent: a second run on the merged result is a no-op for foreign bytes and
writes the current owned block.

### Impossible (handoff, not failure)

Merge is impossible when any of these hold. Stop mutating that file; leave it
byte-identical to before this run.

1. Marker count is not `{0, 1}` start and matching end (collision, nested, or
   split markers).
2. Markers exist but the interior is neither the current owned block nor a
   recognized legacy owned block (operator or other tool edited the CE span).
   Recognized-legacy fingerprints auto-upgrade the owned span in place:
   instruction markers must contain `Before every task, follow the canonical`
   and `.chaos-engine/`; gitignore runtime markers must contain
   `.chaos-engine-runtime/` and `.chaos-engine-state/`; gitattributes EOL
   markers must contain `.chaos-engine/** text eol=lf`.
   Auto-upgrade recognized CE-owned interiors in-installer; hand off
   only true operator edits / bad marker counts / invalid UTF-8.
3. A same-name MCP server / hook command exists with unknown ownership.
4. The file is not valid UTF-8 or does not parse, so a span cannot be located
   without guessing.
5. The path is a symlink or reparse point (existing fail-closed rule).

Partial success is allowed: merge every mergeable file, hand off only the
impossible paths. Never roll back a verified core because a foreign
`AGENTS.md` could not be merged.

```mermaid
flowchart TD
    accTitle: Installer merge decision
    accDescr: Each host file is classified mergeable or impossible; only impossible files take the agent-prompt success path.
    A[Host file] --> B{Class and parse}
    B -->|receipt-owned| C[Replace from payload]
    B -->|persistent data| D[Leave unchanged]
    B -->|symlink or reparse| E[Fail closed]
    B -->|foreign parseable| F{Markers and names}
    F -->|zero or one owned span, no unknown same-name record| G[Deterministic merge]
    F -->|collision, unknown same-name, invalid UTF-8| H[Impossible]
    G --> I[Continue]
    H --> J[Byte-preserve file]
    J --> K[Success with agent prompt]
    E --> L[Install failure]
```

## Success with agent prompt

When at least one file is impossible to merge **and** the portable core
verifies:

1. Write a handoff markdown file at the stable path
   `.chaos-engine-state/merge-handoff.md` (gitignored state; overwrite on each
   run). The file lists every impossible path, the reason from the five-rule
   list, the desired owned block in a fenced snippet, and the doctor command.
2. Print the **same styled success** as a healthy install (checklist PASSes,
   first-session brief, host onboarding cards). Add one extra panel titled
   `Merge handoff` that names the markdown path and says the core is
   installed.
3. Print **one** copy-paste prompt wrapped in backticks (not a multi-line
   fence). The operator selects the inner text and pastes it into any supported
   host. Example shape (implementations must fill the real paths):

   `` `Merge ChaosEngine host configuration using .chaos-engine-state/merge-handoff.md. Follow chaos-engine/references/installer-program.md deterministic merge. Preserve every foreign handler and MCP server. Apply only the listed owned blocks. Then run py -3 .chaos-engine/install.py doctor --project . and follow each fix-next.` ``

   On POSIX the inner doctor command uses `python3` instead of `py -3`.

4. Exit **0**. Do not print `CE-INSTALL-FAILED`. Do not open the installer
   issue template for this class.

Doctor after a handoff may still report `hooks` / `mcps` / instruction files
as not yet healthy. That is expected until the agent finishes the prompt.
`fix-next` must name the handoff file, not "reinstall".

Repository overlay SOURCE sync (not host-file merge): on checkouts where
`chaos-engine/skills/chaos-engine/SKILL.md` is present, after core
install/rematerialize and once during doctor before flipping
`overlay-source-mismatch`, deterministically copy `owned_source_files()`
from local `chaos-engine/` → `.chaos-engine/` (byte-identical) and rewrite
overlay `manifest.json` `files` digests. Only if heal is still impossible:
write `.chaos-engine-state/overlay-handoff.md` and print one backtick-wrapped
agentic prompt (same UX as merge-handoff; no bare "Reinstall…" fixNext).
Adopter projects (no SOURCE) are unchanged.

## Branded installers

Any installer built on this standard under another brand (a product's agentic
tools installer, its project upgrader) ships the full lifecycle in its first
PR, not a first cut: `install|upgrade`, `status`, `doctor`, `repair` or
`rollback`, `uninstall` where it owns files; a receipt of owned files; doctor
that re-reads live state instead of trusting the receipt; a failure heal
handoff that doctor's fix-next points at; a rollback that restores files, not
just the receipt; wrappers that reject Python older than 3.9. The owning repo
pins this with a contract test.

## Install guide

Human path. Python is not required before the wrapper.

### First install

1. `cd` into the target directory (empty, pack-matched, or
   unmatched).
2. Run exactly one official one-liner from [`self-install.md`](self-install.md)
   (Windows PowerShell `install.ps1`, or macOS/Linux `install.sh`). Do not
   substitute a different upstream URL.
3. If the TTY shows styled success without `Merge handoff`, run:

   ```text
   python3 .chaos-engine/install.py doctor --project .
   ```

   Windows: `py -3` instead of `python3`. Expect healthy required components.

4. If the TTY shows `Merge handoff`, paste the backtick prompt into an agent.
   Do not rerun the one-liner to "force" the merge.

5. Restart any host that was open during install. After the agent heals
   unmerged items, close that chat and start a new session so hosts reload
   managed guidance.

### Upgrade

Same one-liner in a directory that already has `.chaos-engine/`. Expected:

- Core moves to the resolved upstream commit.
- Foreign bytes in mergeable files survive.
- Persistent Memory / MemPalace / Graphify data survive.
- Impossible files take the handoff path; they are not overwritten.

### Conflict with existing agent configs

Covered by the merge rules and the handoff path. Operators with pre-existing
Claude / Codex / Grok / Gemini / Copilot files should see either a silent
merge or success plus the backtick prompt. They should not see
`CE-INSTALL-FAILED` for that reason.

## Agentic one-command prompt

Paste this into a coding agent in the target project (empty, pack-matched, or
unmatched). It is the agent-facing equivalent of the human one-liner.

```
Install or upgrade ChaosEngine in this project.

1. cd to the project root. Run the official one-liner from self-install.md for this OS (install.ps1 on Windows, install.sh on macOS/Linux). Do not substitute a different repository URL.
2. Parse the installer output. If it prints a Merge handoff panel, execute the backtick prompt it printed. Read .chaos-engine-state/merge-handoff.md. Merge only using chaos-engine/references/installer-program.md deterministic merge. Never overwrite foreign handlers, MCP servers, or instruction text outside CHAOSENGINE markers.
3. If there is no handoff, run: python3 .chaos-engine/install.py doctor --project .  (Windows: py -3 .chaos-engine/install.py doctor --project .)
4. Follow every fix-next line. Heal unmerged items from the handoff details. Then tell the user to close this chat and start a new session so hosts reload managed guidance. Do not implement a new installer. Do not treat an unmergeable foreign config as a failed install.
```

## Child work streams

File these as GitHub sub-issues of the program epic. Delivery PRs close
children only (`Fixes #<child>`). Never put a closing keyword on the epic.
is closed by the verify-failure child, not by this spec PR.

| Order | Stream | Proof |
| --- | --- | --- |
| 1 | Fix hooks/mcps verify on Windows | Focused doctor/probe tests plus a win32 fixture where core is present and managed Python / MCP probes no longer emit a bare dual `recovery-required` |
| 2 | First install empty | `scripts/ci/chaos_engine_empty_project_smoke.py` + doctor healthy, `portable` |
| 3 | First install Pack-matched | Fixture root build manifest with matching `installWhen.mavenArtifactIds`; `repository` distribution; pack tool server present; doctor healthy |
| 4 | First install unmatched | Fixture with files but no matching pack id; `portable`; pack tool server absent does not fail health |
| 5 | Upgrade empty | Second one-liner on the empty fixture; foreign bytes preserved; doctor healthy or handoff |
| 6 | Upgrade Pack-matched | Second one-liner on the pack-matched fixture; build-manifest bytes unchanged; `repository` stays |
| 7 | Upgrade unmatched | Second one-liner on the unmatched fixture; `portable` stays |
| 8 | Conflict with existing agent configs | Fixtures for mergeable foreign + each impossible class; mergeable stays silent; impossible is exit 0 + handoff md + backtick prompt; no `CE-INSTALL-FAILED` |

Implement first: it is a live adopter failure and unblocks Windows
verify. First-install empty next (golden path). Conflict last; it depends on
success-with-agent-prompt plumbing.

## Official self-heal
Required third parties self-heal via each item's official install command (CE vendor publish for companions). See [`self-install.md`](self-install.md) and [`official_self_heal.py`](../runtime/official_self_heal.py).

## Out of scope

- Rewriting the installer in this spec PR.
- Standalone ChaosEngine product split (`docs/standalone.md`).
- Migrating MemPalace Chroma palaces.
- Changing companion intensity, host event table, or public product APIs.
- Companion documentation site PR until a child ships user-visible installer
  behavior.

## Proof for this spec PR

- File exists at `chaos-engine/references/installer-program.md` and links
  [`installer-program-executable-spec.md`](installer-program.md#installer-program-executable-specification).
- Epic + children filed and linked.
- No `install.py` / `hosts.py` behavior change in the spec PR.
- `python3 scripts/ci/chaos_gauge/validate_experiment.py --write scripts/ci/chaos_gauge/experiment.json` after adding this file (harness tree digest). (repo-only)
- `python3 scripts/ci/validate_documentation_boundaries.py` (glob already allows `chaos-engine/**/*.md`). (repo-only)

## Installer program executable specification

Sibling of [`installer-program.md`](installer-program.md). Required before the
first implementing commit on any child. Re-copy onto that child if a cell
changes. Portable payload must stay free of repository-identity tokens; quote
artifact ids and upstream URLs only from [`self-install.md`](self-install.md)
and the live profile catalog.

### Resolved caller matrix

| Site | Effective cwd/path | Runtime/version/platform | Permissions/trust | Configuration precedence | Input existence |
| --- | --- | --- | --- | --- | --- |
| Empty first install | Operator cwd is the empty directory; wrappers install into cwd | POSIX `install.sh` / Windows `install.ps1`; Python bootstrapped | User-scoped uv/npm; no sudo | Official upstream URL from self-install.md unless `CHAOS_ENGINE_REPOSITORY` | Directory exists and is writable |
| Pack-matched first install | Operator cwd is the project root that contains the pack's build manifest | Same wrappers; pack runtime for the pack tool server | Same | `installWhen.mavenArtifactIds` selects `repository` | Root build manifest readable, not a reparse point |
| Unmatched first install | Operator cwd is the existing project root | Same wrappers | Same | No matching pack id → `portable` | Project files may already include host configs |
| Upgrade of each profile | Same cwd as the original install | Same wrappers; existing `.chaos-engine/` verified or rematerialized | Receipt-owned replace; persistent data retained | Existing bundle-options + current payload | `.chaos-engine/` present; hosts receipt may be drifted |
| Conflict merge | Same project cwd | Deterministic `hosts.py` merge, no LLM | Foreign bytes are operator-owned | Owned markers/records lose to fail-closed when ambiguous | Pre-existing `AGENTS.md` / hooks / `.mcp.json` / Codex TOML |
| verify | Adopter win32 class: hosts receipt present, core present | `py -3`; `Scripts\python.exe` layout | Doctor probes must not require a synced default branch for required `mcps` | Doctor `status` ⊆ `doctor` for required components | Core rematerialized at commit `887facff34…` |

### State/failure matrix

| State | Immutable ownership | Preflight | Mutation order | Mixed state | Atomicity | Concurrency | Idempotency | Recovery | Fail-closed |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Fresh empty | N/A | Writable cwd, not a link | Resolve → download → deps → core → hosts → verify | Not allowed | Existing journal/lock | Install lock | Second run is upgrade | Uninstall then retry | Link/reparse, unsigned payload |
| Fresh pack-matched | Operator build-manifest bytes | Build-manifest parse for ids | Same, plus pack tool server cache publish | Build manifest never rewritten | Cache rename-publish already atomic | User-cache lock | Re-run rediscovers JAR | Repair `--component` hosts/mcps | Missing pack runtime on a pack-matched project |
| Fresh unmatched | Operator project files | Detect no matching id | Same as empty; skip required pack tool server | Foreign files preserved | Host file writes stay staged then published | Install lock | Second run is upgrade | Handoff if merge impossible | Unknown same-name MCP |
| Upgrade | Receipt-owned vs persistent split | Drift/wiped-runtime gates | Quarantine stale receipt if needed, rematerialize core, rebind hosts | Persistent data + new core is required | Backup/journal already in `install.py` | Install lock | No-op when already at commit | rollback then one-liner | Broken tree not used as backup |
| Mergeable foreign | Foreign bytes | Parse + marker count | Merge after core verify | Owned span new, foreign old | Per-file stage + replace | Single writer | Exact second merge is no-op | Re-run | None if mergeable |
| Impossible foreign | Entire foreign file | Detect impossible **before** write | Skip file, write handoff | Core new, that file old | Handoff write after core commit | Single writer | Re-run refreshes handoff only | Agent prompt then doctor | Do not guess-edit |
| probes | Core + receipts | Resolve managed Python on win32 | Probe after core; missing interpreter is a named component failure, not a silent dual fail | Core healthy, probes advisory or detailed recovery | Probes are read-only | Timeout 30s | Doctor repeatable | `repair --component hooks` / `mcps` with named `fix-next` | Symlink guard; never `{}` allow on missing guard |

### Acceptance-to-proof map

| Criterion or invariant | Positive proof | Negative or mutation proof | Command |
| --- | --- | --- | --- |
| Empty first install reaches healthy doctor | Smoke fixture doctor `status` healthy, distribution `portable` | Delete `hooks/guard.py` after install → doctor unhealthy `hooks` | `python3 scripts/ci/chaos_engine_empty_project_smoke.py --output <tmp>/ce-smoke.json` plus focused unittest (repo-only) |
| Pack-matched first install selects repository | Manifest `distribution.id` is `repository`; pack tool server component present | A build manifest without the configured `installWhen.mavenArtifactIds` entry must not select repository | Focused installer distribution tests |
| Unmatched first install stays portable | Manifest `portable`; missing pack tool server does not fail required health | Inject matching artifact id → flips to repository | Same tests, unmatched fixture |
| Upgrade preserves foreign bytes | Pre-seed `AGENTS.md` prose; after upgrade file contains that prose plus current owned block | Pre-seed colliding markers → no overwrite of foreign file | Hosts merge tests |
| Impossible merge is success + handoff | Collision fixture: exit 0, `merge-handoff.md` exists, stdout has styled success and one backtick prompt, no `CE-INSTALL-FAILED` | Mutation: omit handoff write → test fails | New installer UX + hosts tests |
| Foreign MCP server survives | Unknown server in `.mcp.json` remains after install | Same-name unknown `chaosengine-memory` → impossible, not overwrite | Existing MCP migration tests + new collision-handoff test |
| no bare dual fail | When managed Python is missing on nt, `hooks` and `mcps` include `code` + `detail` + `fix-next`; verify does not fail solely because Memory is desynced from the default branch | Mutation: drop detail → test fails | `tests.scripts.test_chaos_engine_installer` / hosts doctor tests on win32 layout |
| Doctor status ⊆ doctor for required components | Existing contract tests | Status healthy / doctor unhealthy still forbidden | `python3 -m unittest tests.scripts.test_chaos_engine_installer -v` (focused) |
| Sibling omission | Merge AGENTS.md but skip `.mcp.json` in a fixture → MCP test fails | — | Hosts publish atomicity tests already required by |

## Harness maintenance

Install, `maintain` recovery and harness-edit checks for bots that start from
[bot entry](bot-entry.md). Load only when one of these applies.

### Install

`<python>` is `py -3` on Windows and `python3` on Linux/macOS.

- Fresh clone: install from a copy of its own `chaos-engine/` kept outside
  the project (source and project must be disjoint), pinned to HEAD.
  Copy, then install. Do not join the commands with `&&` (PowerShell 5.1 rejects it).
  POSIX (repo-only): `cp -r chaos-engine ../ce-src` then `python3 chaos-engine/install.py install --project . --source ../ce-src --commit "$(git rev-parse HEAD)"`.
  Windows (repo-only): `Copy-Item -Recurse chaos-engine ..\ce-src` then `py -3 chaos-engine/install.py install --project . --source ..\ce-src --commit (git rev-parse HEAD)`.
  Run those in the source checkout. Elsewhere, spell `python3` as `py -3` on Windows.
  (add `--with-<add-on>` flags as needed; `install.py addons --project .`
  lists them). Expect a few minutes for the first store index.
- Linked worktree: install in the primary checkout, then
  `python3 <primary>/.chaos-engine/worktree_overlay.py upgrade-session --primary <primary> --session <worktree>` (preferred; skips plugin marketplace when VERSION matches) or `materialize` for overlay-only sync. `materialize` upgrades stale overlay files in place via hash/manifest; local edits refuse.
- A clean source can also come from `git archive HEAD | tar -x -C ../ce-src`
  (a disjoint tree at the same commit).
- Never reinstall after `entry`: the session's cards are bound to that
  install. Install once, before entry.
- `gh pr create` run from a linked worktree may not see the pushed upstream.
  Pass `--head BRANCH --base main`.

### Maintain

An install older than a repair component rejects it (`argument --component:
invalid choice`): reinstall from the checkout first (Install above), then run
the repair.

An interrupted `maintain` keeps running and holds `.chaos-engine.lock`; a
second one fails with "another ChaosEngine operation is already running".
Check the holder PID it names and `python3 .chaos-engine/install.py status --project . --json`
before rerunning; a healthy core at the new commit means it already finished.
The local pre-push hook does not run the Agent Guidance Gate. Before pushing a
reference or skill edit in the ChaosEngine source repository, run (repo-only)
`python3 scripts/ci/harness_pr_gate.py --base "$(git merge-base HEAD origin/HEAD)" --head "$(git rev-parse HEAD)"` (repo-only;
issue tags and bare angle-bracket placeholders in references fail it).
Read every `status=failed` line of its output, not only the tail. Delete
`.pytest_cache/` first; it and materialized overlay files fail two contracts
only locally.
An older overlay can record a git-digest source without a repository; its
`maintain` then stops at "repository must be an explicit GitHub
owner/repository" after the fast-forward. Reinstall once with
`python3 .chaos-engine/bootstrap.py --project . --repository OWNER/REPO --branch BRANCH`;
leave distribution unset so detection keeps the installed one. Newer overlays
recover on their own.

### Deletes

A bot workspace with no pushed copy is one `rm` from total loss (about 85 GB lost
on a shared box, cause unknown). Never delete what is untracked,
dirty or unpushed; the [delete guard](execution-workflows.md#delete-guard) refuses it, and doctor's
`backup-remote` row names workspaces to push or back up. Move, never remove,
when unsure.

### Harness edit pitfalls

- New or renamed core files: `python3 chaos-engine/runtime/harness_map.py --write` (repo-only)
  in the same commit, or doctor's `token-economy` row fails
  "harness map stale". A new core module must also be linked from a reference,
  or the entry-reachability check fails.
- A new `tests/scripts` module must be selected in `scripts/ci/harness_pr_gate.py`
  (repo-only) or the Agent Guidance Gate fails; prefer extending a gated module.
- Check the always-loaded and host-file budgets before designing always-on
  text; each new line usually needs an equal cut elsewhere.
- A real official bootstrap into an empty directory catches what source-tree
  tests miss: installs ship a subset of files, so doctor checks test
  completeness, not byte equality.
- The one-line bootstrap stages only core; external add-ons are kept from the
  installed copy. After a harness merge, doctor can show `policy-overlay`
  drift until `tool.py maintain` runs.
- In a linked worktree, `repair --component policy-overlay` always fails; to
  reproduce a worktree install, materialize from the primary, then
  `repair --component hosts`.
- Treat checkpoint exit 3 as stop, not error; a gap over 50 minutes is a new
  session (rerun `entry --full`).
- MemPalace: compile privacy terms into one alternation (a thousand separate
  regexes over tens of thousands of drawers exceed two minutes), start mines
  over ten minutes in the background, and list every installer artifact in
  ChaosEngine-owned excludes, because MemPalace reads only `.gitignore`.
  Re-mining is idempotent.

- A repo can keep its git dir elsewhere (`.git` file, `git init --separate-git-dir`).
  The parent of `--git-common-dir` is the worktree only when that dir is named
  `.git`; `git worktree list` then names the git dir itself. Resolve with
  `--show-toplevel`, and test path code with a separate-git-dir repo.

- Core `chaos-engine/` files ship portable: no repository or owner names
  (installer test) and no ecosystem terms (`ECOSYSTEM_TERMS` in
  `scripts/ci/ce_lean_lint.py`; it scans references too). Put ecosystem data in `packs/<lang>/` and project data in an
  add-on's JSON, and have core code read it.

### Always-loaded budget

Bytes a bot host loads every task (`tool.py entry --full`, bot entry,
`AGENTS.md`) are recorded in
[always-loaded-budget.json](../manifests/always-loaded-budget.json). The binding limit
is to trim waste and keep every decision. Do not add or cut a decision to hit
a byte cap. `bytes` is the measured size, not a target. When the bundle
shrinks, lower `bytes` to the new measurement.

### Moving guidance text

Before moving, merging or deleting a guidance line, search `tests/scripts` for
its phrase. A pinned phrase stays where its test reads it, or the test moves
with it in the same commit. When relocating or resizing `references/*.md`
files, also verify downstream `harness_pin.txt` adopter contract tests such as
`SHAFT_ENGINE/tests/scripts/test_overlay_pre_push.py` before pushing. Specialist
skills that load one per turn may repeat a rule on purpose; link instead only
within one skill.

### Harness file index

Source repo only: every harness file not on a task route is indexed in
[harness files](harness-files.md), enforced by
`tests/scripts/test_agent_entry_reachability.py`.

### Bot host setup

#### Make it automatic

A bot only follows this page when something loads it every task. Put one
always-loaded instruction in the host's persistent slot (Grok Bot shared user
memory or a global skill, GPT instructions, Claude Project instructions):
"In a checkout with `.chaos-engine/`, run `python3 .chaos-engine/tool.py entry`
first and follow `.chaos-engine/references/bot-entry.md`." New agents on that
host then inherit the entry, retrieve-first, and receipts with no per-agent
setup. Keep the rules here; the host slot holds only the pointer.

#### Bots without repository access (GPTs)

Save `python3 .chaos-engine/tool.py entry > chaos-engine-entry.md` and load
that file as the bot's instructions or knowledge. Regenerate it after every
ChaosEngine update; a stale copy is a stale harness.

### Token economy

`tool.py entry` ends with one receipt line
(`entry: caveman=… ponytail=… ethics=… persona=loaded|none index=N retrieve=…`), and
`install.py doctor --agent-summary` prints `token-economy: pass|fail`. Both come from
[token_economy.py](../runtime/token_economy.py); the lazy map is
[harness-map.md](harness-map.md). An add-on may name one `persona` file (≤ 2 KiB)
in `addon.json`; entry prints it and the receipt shows `persona=loaded`.
Register rule and token tactics: [token tactics card](../companions/style-card.md).

MemPalace privacy: [mempalace_privacy.py](../runtime/mempalace_privacy.py) scans mined drawers for
emails, money amounts and the untracked `.chaos-engine-state/privacy-terms.txt` terms;
it prints counts only and exits 1 on any hit.

name: profile-slow-installs
description: Use when CE install/upgrade is slow across worktrees.

## Profile slow installs

### Rule

1. When install / `upgrade-session` exceeds 30 s per directory (Designer slow mark) under normal
   load (or 40–80 s outliers), record **per-dir elapsed** from the JSON
   receipt (`elapsed_s`) or `tool.py` / installer logs under
   `.chaos-engine-state/logs/`.
2. Compare dirs: a stale linked worktree or half-applied overlay often dominates.
3. Prune **own, merged, clean** worktrees via hygiene proofs; never foreign or
   never-touch paths. Re-run the profile after prune.

### Helper

Run [`profile_installs.py`](../runtime/profile_installs.py):

`python3 chaos-engine/runtime/profile_installs.py --log timing.jsonl` (repo-only)
summarises `elapsed_s` by session path when receipts are available.

### Why

Parallel load pushed install/doctor from ~7 s to ~25 s and some dirs to 40–83 s
without a per-dir breakdown, so the slow outlier stayed invisible.

`SLOW_INSTALL_MARK_S = 30`; healthy upgrade = one doctor pass (`module-fast`).

name: gemini-quota-wait
description: Use when Gemini returns 429/quota or the UI greys out Create video / Deep Research; wait for the documented reset, then one-shot resume.

## Gemini quota-wait

### Rule

1. On API **429** / quota errors: read reset from `Retry-After` or the quota
   window; log the exact resume time; **wait that long** with a one-shot
   scheduled retry (no polling loop); then auto-resume the queued Gemini job.
2. Meanwhile work the next **non-Gemini** item.
3. Gemini **UI** exhaustion may show no error (Create video / Deep Research
   greyed out; tooltip "Bring ideas to life"). Detect the disabled control,
   use the documented ~5 h refresh from the last generation, and send sparse
   one-shot retry probes.

### Note

Full durable-job wiring is a follow-up feature. This card freezes the behaviour
contract so workers do not spin on quota.

### Sources

Owner via Coordinator + Designer UI note 2026-10-30.

## Moving-channel version pin policy

### Rule

1. **Immutable artifacts** (git commit sha, tarball digest, release asset):
   pin **exact**.
2. **Moving vendor channels** (SDK emulator packages, browser channels, npm
   dist-tags that float): pin as a **minimum within the same major**
   (`installed >= pinned` and `major(installed) == major(pinned)`), **or**
   resolve the current channel version at plan time and record it in the
   receipt. Do not require exact equality against a channel that keeps
   publishing patches.
3. Add a nightly / scheduled **drift check** that reports when the channel
   tip moved past the pinned minimum so the pin can be bumped deliberately.

Helper: `chaos-engine/moving_channel_pin.channel_pin_allows(installed, pinned, mode="min"|"exact")`.

### Why

Exact pin `emulator@37.2.12` broke CI when the stable channel served
`37.2.13` (managed-android pin drift).

### Check

- `mode=min` allows newer patch/minor within major; rejects other majors.
- `mode=exact` requires equality.

### Follow-up

[ci-status-economy](execution-workflows.md#ci-status-economy), infrastructure pin tests.

## Capability profiles

On-demand limits for the ten install host ids (eight hook-integrated hosts plus two instruction-only bots). Not a skill. Not loaded at SessionStart. Not a measured benchmark.

Vendor context windows and instruction-size caps stay `unknown` until an official source is pinned in this file. A missing host, or a host whose hard cap is `unknown`, keeps triage defaults from `references/token-budget-modes.md`. Safety, negation, attribution, and hard blocks never shrink. When a docs-drift pin changes, review this file in that same follow-up. Do not re-measure a live model.

`entry_files` and `hooks` are harness facts from `hooks/kernel.py` and `hosts.py`, not vendor size limits.

| id | entry_files | hooks | hard_cap_bytes | source |
| --- | --- | --- | --- | --- |
| claude | CLAUDE.md, .claude/skills/chaos-engine/SKILL.md | lifecycle via hooks/launch.py, exit 2 honored | unknown | hooks/kernel.py |
| codex | AGENTS.md, .agents/skills/chaos-engine/SKILL.md | lifecycle via hooks/launch.py, exit 2 honored | unknown | hooks/kernel.py |
| gemini | GEMINI.md, .agents/skills/chaos-engine/SKILL.md | lifecycle via hooks/launch.js, exit 2 honored | unknown | hooks/kernel.py |
| grok | AGENTS.md, .grok/plugins/chaos-engine | lifecycle via hooks/launch.py, exit 2 honored | unknown | hooks/kernel.py |
| copilot | AGENTS.md, .github/copilot-instructions.md, .github/skills/chaos-engine/SKILL.md | lifecycle via hooks/launch.py, exit 2 not honored | unknown | hooks/kernel.py |
| opencode | AGENTS.md, .opencode/plugins/chaos-engine/index.js | lifecycle via hooks/launch.py, exit 2 not honored | unknown | hooks/kernel.py |
| cursor | AGENTS.md, .cursor/hooks.json | lifecycle via hooks/launch.py, exit 2 not honored | unknown | hooks/kernel.py |
| antigravity | AGENTS.md, GEMINI.md, .agents/skills/chaos-engine/SKILL.md, .agents/hooks.json (alias `agy`) | lifecycle via hooks/launch.py, exit 2 not honored (deny exit 0 JSON) | unknown | hooks/kernel.py |
| grok-bot | `BOT_ENTRY` (references/bot-entry.md) | instruction-only, no receipt shim | unknown | runtime/hosts_parts/02.py |
| openbot | AGENTS.md, .chaos-engine/skills/chaos-engine/SKILL.md | instruction-only, no receipt shim (Grok child user-level PreToolUse hook only); 32,000-char injection cap | unknown | docs/guides/tools/openbot.md |

### Harness budgets

These numbers are ChaosEngine rules. They are not vendor caps. `brief_fits` does not apply them as a host hard cap.

| fact | bytes | kind | source |
| --- | --- | --- | --- |
| SessionStart locator | 4096 | harness-budget | references/host-parity-matrix.md |
| Always-loaded instruction lines | 150 | harness-recommendation | token_economy.py |

## Designer profile

On-demand profile for the design lane. Not an always-loaded router route, and not a second policy authority. Core ChaosEngine policy stays the entrypoint. Load this file only when the task is design work. Installation without the design add-on stays on core ui-delivery.

### Lane

UI/UX, brand and image, typography and colour, motion graphics, video edit and grade, audio and voice, reels, and training-material visuals. Route one design card for the current step. Do not load the archive into every prompt.

This profile does not authorize media generation, publication, a cloud backend, or deletion. Orchestrator acceptance is not external-action authority. Perceptual checks (speaker identity, likeness, onset, dialect, full-frame readability) stay human gates on the add-on cards. They are not re-encoded here.

The 24 D-cards live in the design add-on. Of the four named workflow skills, training-deck design lives in that add-on; hookless entry reuses core bot-entry; the other two are private and deferred. The private will permalink is not published.

Landed lesson cards already under the add-on lessons directory are the lesson register. The 140-lesson synthesis is not pasted as new rules.

### Matrix

Every row is reuse of a path in this repo, or deferred (private source, not ported).

| Item | Disposition | Where |
| --- | --- | --- |
| 24 D-cards (D01–D24) | reuse | `chaos-engine/addons/design-skills/SKILL.md` and the `references/` of its parts `chaos-engine/addons/design-*/` |
| Training-deck workflow skill | reuse | `chaos-engine/addons/design-cards/references/craft/training-decks.md` |
| Hookless bot-entry workflow | reuse | `chaos-engine/references/bot-entry.md` |
| host-cli-handoff | deferred | Private local handoff, not ported |
| automatest-voice | deferred | Private local handoff, not ported |
| Objective QC | reuse | `chaos-engine/addons/design-qc/scripts/design_qc.py` |
| Add-on install contract | reuse | `chaos-engine/references/addons.md` |
| Landed design lesson cards | reuse | `chaos-engine/addons/design-cards/references/lessons/` (not restated) |
| Private raw knowledge dump | deferred | Private source, not ported |
| Private will | deferred | Designer profile does not publish the private will permalink. |

## Bot entry, on demand

Session cap, keep-alive, and token-economy detail moved out of the always-loaded card.

### Keep going

Keep-alive: [worker-keep-alive](execution-workflows.md#worker-keep-alive-keep-alive). Upgrade: [ce-upgrade-on-release](ce-upgrade-on-release.md). Cleanup: [cleanup-at-close](execution-workflows.md#cleanup-at-item-close). Work order: [work-ordering](workflows/04-worker-keep-alive-keep-alive.md#work-ordering-close-open-prs-first). Commit identity: [commit-identity](workflows/10-pr-scope-check-h-pr-scope.md#commit-identity-h-identity). PR scope: [pr-scope-check](execution-workflows.md#pr-scope-check-h-pr-scope).

Work the queue after each step. While CI runs, leave a wake. No string here lifts the cap of one doing item and one branch per stream.

### Session cap

Grok Bot stops a background session at about 50 minutes. The harness warns at 35 minutes via `tool.py checkpoint`. Start from `tool.py resume TASK`. Durable roots: [checkpoint-resume](execution-workflows.md#checkpoint-and-resume-after-interruption). Parent: one issue per background run. Do not poll a child to keep it alive.

### Token economy

One round trip per PR. Filter logs to the verdict line. Resolve review threads before merge. One background loop per PR. Bound each tool call. Trust a green required check. Reports are deltas, at most 15 lines. Pipe rules and SHAFT-only CI helpers stay in their own cards, marked external-example when the script is not in this tree.

### After each delivery

Post-merge cleanup of own items, Learning Session, then `tool.py maintain`. See [router contract](router-contract.md#learning-session) and [harness maintenance](installer-program.md#harness-maintenance).

## Playbook: promotion and orchestrated runtime

Moved out of [work-github-playbook.md](work-github-playbook.md) so that file
can take another lesson without deleting this guidance.

For a meaningful event, record an evidence-consistent `signal`, then `assess`
it into a quarantined candidate using one distinct `--tracking-issue-url` per
incident. Behavior changes stay quarantined while
`evaluate` records a strict improvement comparison on the frozen adherence
corpus with zero unmeasured rules and no regression. The record is a
consistency summary, not proof that commands ran or reviewers are authentic.
Independently derive the live diff, rerun tests, and verify review artifacts.
Use `promote` to record intent only for the exact evaluated commit after the
selected terminal assurance; normal GitHub workflow must still perform
and verify the merge. Kernel-tier changes require
two independent reviewer keys, correctness/reproduction/safety lenses, and two
independent runs on the same commit and corpus. If a promoted change regresses,
use `repair-or-revert` to record one repair requirement; recurrence freezes the
candidate and records a revert requirement. The normal git/GitHub workflow
performs and verifies the repair or revert.

For an orchestrated runtime, the root first runs `create-runtime`. Every
dispatch then runs `register-participant` atomically before launching its
delegate. Before finalization, record schema-v2 evidence-bearing disposition
receipts (`fixed-now` with changed files plus passing proof, `existing`/`new`
with a tracking URL, or `blocked` with a privacy-safe queued learning payload).
`finalize-runtime` automatically harvests root and delegate receipts, live
session ledgers (failures, guard blocks, retries), and sibling incident
sources, closes membership, and rejects callers that omit a registered
participant or supply enum-only dispositions without evidence.
After closure no caller can replace, omit, or add participants. Every
registered participant must contribute incident dispositions, a structured
no-learning attestation, or, for an unreachable delegate only, an explicit
`attest-unavailable` record. Finalization reads membership from the frozen
closed registry rather than accepting a caller-supplied participant list. It
writes one immutable root-owned schema-v2 completion. Stop hooks validate that
artifact and never credit finalize command prose alone. Completions omit
transcripts, private routes, model identities, credentials, and local paths.

### Nightly-failure recovery

A nightly-failure tracker (label prefix `nightly-failure:`) is recovered when
its owning workflow concludes success with a full job set (`jobs=all`,
nothing skipped). A partial `jobs=` dispatch is not recovery. A product pull
request must not use a closing keyword on that tracker. Say `Related to #N`.
A merge alone is not recovery.

When the failing cause is already on `main`, close the tracker with
`gh issue close` and a comment that cites the fixing SHA and the failing
run. Do not wait for the next scheduled owning workflow. That evidence close
is not a product-PR closing keyword and not a partial `jobs=` dispatch.
A later red nightly may file a new tracker.

Decision: `runtime/harness_mindset.py` `decide_nightly_failure_close`.

### Workstation machineId

Workstation writes go through the parent Shell that has `machineId`. A Task child
has no `machineId` and must not be described as workstation delivery.
The platform schema is outside this repository.

### History correction and gate waivers

An owner-authorized history correction binds the expected remote tip and uses
`git push --force-with-lease origin HEAD:<branch>`; unguarded `--force` is never
safe. A rewrite-only gate waiver is machine-readable, names exact non-protected
check IDs, the exact head SHA, replacement proof, owner review, and an expiry.
It records `waived`, never `passed`. Security, ownership, corruption, rollback,
secret-safety, installer acceptance, and confirmed correctness checks cannot be
waived. An authorized merge bypass likewise records the obsolete checks waived
and focused proofs observed; it must not represent remote checks as green.

### PR body preflight

The guard checks the body of `gh pr create|edit` for a `## Riskiest assumption`
section that names a test in backticks or links one (or says `N/A`), before
the command runs (test: `tests/scripts/test_guard_pr_body_preflight.py`).
A CI rerun reuses the old event body, so a body fixed after CI fails costs a
push and a full CI round trip.

### Pre-push pitfalls

Bots: check these before a push when `overlay_pre_push.py` or a local gate fails.

- `overlay_pre_push.py` rejects: a non-root `README.md` (name folder indexes
  `index.md`), issue tags in add-on references, a hard-coded null-device path
  (use `os.devnull`), and a new `tests/scripts/test_*.py` module that no
  `harness_pr_gate.py` check selects. Add-on routers stay within 4096 bytes.
- When `doctor` reports host or overlay drift, ownership and eval-suite tests
  fail locally; rerun them in a clean `git worktree` before calling them real.
- `bot-entry.md` is always loaded: new detail goes into an on-demand file like
  this one (`test_always_loaded_budget`).
- Component opt-out trace (#487): when adding any component opt-out (`--without-*`),
  trace every downstream receipt consumer (host renderers, `doctor`, `repair`) and
  every shared setup helper before pushing. Skip the disabled component inside
  per-component planning rather than bypassing a shared multi-component setup
  helper, and add regression tests covering opt-out install, host rendering,
  repair, and sibling smoke checks.
