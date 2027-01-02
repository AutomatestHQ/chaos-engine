# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

- Link family skill repos through the overlay registry, cache dir, and optional fetch (`#1312`).
- Pin live `SIZE_CAP` to 21,464,064 B after the overlay registry, cache resolver, and skip helper (`#1312`).
- Keep the router catalog phrase and pin the always-loaded bundle at 7083 B (`#1312`).
- Pin owner-accepted `design_qc.py --help` count 174 and live `SIZE_CAP` 21,000,192 B (`#1196`, `#1197`).
- Review binding, quality gates, changelog fragments, and env-file export (`#970`).
- Distilled specs and references (`#960`–`#967`).
- Retrospective distillation and stale store refresh (`#968`).
- Guard, retrieve, and store isolation fixes (`#969`).

## 2.20270102.7 - 2027-01-02

- Sync tree `VERSION` and mirrors to CalVer stamp `2.20270102.7`.
- Remove retired bot names from docs, skills, references and comments; Coach is the only bot (`#1603`).

## 2.20270102.6 - 2027-01-02

- Sync tree `VERSION` and mirrors to CalVer stamp `2.20270102.6`.

## 2.20270102.5 - 2027-01-02

- Sync tree `VERSION` and mirrors to CalVer stamp `2.20270102.5`.

## 2.20270101.9 - 2027-01-01

- Sync tree `VERSION` and mirrors to CalVer stamp `2.20270101.9`.

## 2.20261231.4 - 2026-12-31

- **PDCA-4 SAST, CalVer Parity, Merge Gate & Log Rotation (`#1458`, `#1471`, `#1472`):** Added SHA-pinned least-privilege CodeQL Python/Actions SAST workflow (`.github/workflows/codeql.yml`); added deterministic `VERSION`-vs-tag CalVer parity check in `ce_version.py` / `ci.yml` and automated lag-sync PR in `release-daily.yml`; synced `VERSION` and mirrors to `2.20261231.4`; updated D4-C merge gate to inspect Actions job `labels` / `runs-on` for starved advisory `macos-*` jobs; added lock-safe atomic size-bounded rotation/compaction (`64 MiB` active / `128 MiB` total cap) for `identity-health.jsonl` with `doctor`/`self-heal` surfacing; reclaimed `SIZE_CAP` headroom (`+0 B` L1).

## 2.20261226.20 - 2026-12-26

- **Consolidated Wave Masters (`#1326`, `#1327`, `#1329`, `#1330`, `#1332`, `#1333`, `#1334`, `#1336`, `#1337`, `#1338`, `#1340`, `#1341`, `#1342`):** Added opt-in `+0 B` L1 clean-room add-on packs and governors: `addons/audio-postprod`, `addons/reel-style-task`, `addons/diagram-studio`, `addons/code-review`, `addons/ontology-observability`, `ovsvoice_persona_and_runtime_governor.py`, `remocn_scene_registry_governor.py`, `youtube_creator_skill_governor.py`, `astryx_agent_design_governor.py`, `motion_director_choreography_governor.py`, `spatial_3d_suite_governor.py`, `cross_device_continuity_governor.py`, and `fleet_mesh_target_router.py`.
- **Hygiene & Docs:** Registered `ovsvoice_persona_and_runtime_governor.py` in `module-layers.json`, refreshed `docs/source-inventory.md`, synced `SIZE_CAP` to `22,085,632 B`, and kept `always-loaded-budget.json` at `7,083 B` (`+0 B` L1).

## 2.20261226.14 - 2026-12-26

- **Installer P0 (`#1331`):** Fail closed on `upgrade --scope user --commit <SHA>` without `--source` from non-git sources and on mismatched `payload/<A>` -> `<B>`; flag 40-hex receipt `source` payload != `commit` in `doctor_user_scope` / `status --scope user`.
- **PDCA-1 RSI (`#1328`):** Add `--repo` and adaptive wall-clock deadline to `watch_pr_checks.py`; run `validate_chaos_engine_readme.py --check` and `overlay_pre_push.py --skill-doc` in `pre-pr`; refresh `keywords.json` `code_refs`; tighten `_WORK_GITHUB_RE` and negated prose filtering; deduplicate expired `[ce-stall-alert]` rows by session-tree root; isolate `architect_intake` import in `test_anti_hang_guards.py`; move `__main__` guard to EOF in `test_chaos_engine_identity_companions_5803.py`.

## 2.20261226.13 - 2026-12-26

- **IGN-CAL (`#1320`):** Align `VERSION`, `_EMBEDDED_VERSION`, `package.json`, `overview.md`, and plugin docs to `2.20261226.13`; add `RELEASE_META.json` stamping and `target_commitish` update-nag suppression; install `chaos-engine` alias shim alongside `chaosengine-harness`; preserve Tier-4 Caliber v2.0 detection under piped stdin via `CHAOS_ENGINE_FORCE_TTY=1` (suppressed on `--quiet`/`--json`); reuse verified `CHAOS_ENGINE_STAGE_DIR` tarball extract; wrap `install.sh` sunset notice to `<= 52` cols in Space-Separated Title Case; add `has_sixel_raster()` guard; update 8 golden snapshots and `docs/agents/reference.md` / `llms.txt` / `docs/source-inventory.md`.
- **FRG (`#1316`):** Add clean-room pure-stdlib `BashAwareShadowUndo`, `PlanAndHeadlessGuard`, `SwarmWorktreeGuard`, and `AtomicSessionCheckpointer` (`+0 B` L1).
- **CVE (`#1323`):** Add clean-room pure-stdlib CVE composite KEV-override risk engine, SSVC v2.1 deployer tree, Admiralty correlator, MCP `manifest://sha256` audit, threat-intel sanitizer, XXE guard, and JSON/SARIF CLI (`+0 B` L1).

## 2.20261223.22 - 2026-12-23

- Consolidate backlog slices `#1212`, `#1218`, `#1221`, `#1222`, `#1226`, `#1229`, `#1231`, `#1232`, `#1233`, `#1234`, `#1235`, `#1236`: `skill-forge` + `skill_lint` + pack cleanup; parallel installer-contract CI; `2.YYYYMMDD.N` unpin (`major=2`); NTFS/timeout delete-guard hardening; `.chaos-engine-state/` retention & `doctor` size warning; fail-closed `--admin` receipt policy & PR delivery workflow; parallel user-layer hook probe; `video_restore_relight` dedupe to `chaos-cut` + test compaction; `surface_qc` 63-rule SARIF gate & license/CVE firewall; `intel_watch` & `sarif_junit`; Wave-8 media supply-chain guards; `ml_loader_lint` & cross-OS PyTorch/audio guards.

## 2.0.0 - 2026-12-21

- Launch `2.0.0`; later dailies use `2.YYYYMMDD.N`. Deliver `#1149`, `#1158`, `#1151`.

## 1.20261218.7 - 2026-12-18

- Deliver `#948`: hook precision, subagent lineage, payload freshness, worktree cleanup, and retrospective enhancements.

## 1.20261217.3 - 2026-12-17

- Consolidate `#934`, `#936`, `#937`, `#939`, `#940`, and `#941`: installer, doctor, identity, and SHAFT provisioning.

## 1.20261214.4 - 2026-12-14

- Installer UX and user-scope parity (#858): show immediate scope/download progress in `install.sh`/`install.ps1` and paint the ChaosEngine logo (`reporter.announce`) before network version lookups; skip project snapshotting on user-scoped runs; surface normalized `Scope` in header and completion reports; add `tool.py self-heal` for user-scope project git-hook/parity wiring (`commit_identity.py` + `secret_guard.py`) referenced in canonical and user-layer skills; add `tool.py update-check --once` and once-per-session `SessionStart` update offers (2s timeout, subagents skipped).

## 1.20261214.2 - 2026-12-14

- Epic #855 solidification (WS-1..WS-6): harden heredoc boundary scanning across `operation_boundary` and `delete_guard`, share lazy `_prompt_and_ast.py` CLI/AST helpers across delegation and write guards, replace bare `Path.home()` calls with `safe_home()` plus AST hot-path hygiene gates, add terminal fast-red CI watching, hoist diff-scoped docs-drift pre-push checks, add Shannon entropy + `.gitleaks.toml` allowlist support in `secret_guard`, add diff-scoped Graphify refreshes with dangling-edge pruning, unify status/2-tier fast-loop/gitleaks docs, and add the JevEval explicit-question prototype spike.

## 1.20261211.5 - 2026-12-11

- Isolate `operation_boundary_pkg` and sibling helper module caches per resolved checkout path across `operation_boundary.py`, `operation_boundary_pkg/policy.py`, and `guard_parts/00.py` (`_overlay_one_push`), and resolve watcher preflight scripts against the pushed repo root.
- Replace space-splitting `_PASSWORD` / shallow `_CODE_EXPR` matching in `delegation_cycle.py` with single-line balanced RHS extraction, type-annotation unwrapping, context/builtin-validated GitHub Actions / template expression parsing (`${{ ... }}`, `${ ... }`, `{{ ... }}`), and nested code-chain parsing so workflow expressions and nested calls pass while literal credentials remain blocked.

## 1.20261209.9 - 2026-12-09

- Cohesive 10-issue mega release (#715, #720, #719, #718, #714, #716, #717, #710, #712, #711): reclaim `SIZE_CAP` test headroom via duplicate-stem consolidation and AST compaction; add `launch.py` user-scope Python 3.14 re-exec and user-scope `_stop_hook_daemon`; speed up `release-daily.yml` and `credits.py` with GraphQL/bulk batching; preserve pre-#528 `RETAIN_PATHS` and `-m` merge accounting in `prune_parent_repo_history.py`; isolate hermetic CLI discovery and `xdist` determinism; clarify PR-body guard `retrieve:` syntax and pre-validate `## Scope`; add `tool.py perspectives`, empirical `extract_voice_card.py` + `banned_words` preflight, 4 L2 playbooks, and privacy-gated `tool.py skill-sync`; add zero-PII `scan_cv.py` ATS scorecard, cross-OS `gpu_session_guard.py`, `tool.py git-consolidate-plan`, and SHA-256 `tool.py signoff-verify`; add CPU `portrait_rig.py`, Remotion Short `short_pipeline.py` with V07 WCAG auto-tuning, `atempo=1.0` `dub_and_caption.py`, `synth_bgm_sfx.py`, `blind_ab_pair.py`, `presenter_matte.py`, `c2pa_provenance.py`, and optional `--with-course-studio`.

## 1.20261209.1 - 2026-12-09

- Post-#702 mega delivery (#705, #707, #701, #697, #706, #703, #708, #704, #709): isolate hygiene task checkpoints, require Python 3.14+ with rootless `uv`/signed NuGet bootstrap and latest-stable action/dependency pins, resolve `tool.py` dual-scope retrieve with project-scoped mutable stores, replace fixed store timeouts with 4-signal progress stall detection, unify the `9x15` pure half-block brand mark compiler, cut per-PR macOS VMs from 6 to 2 across 6 balanced shards with zero-stranded-test checks, support owner runner-reclaim waivers in `merge_readiness_reason`, and add conditional daily `1.x` releases with issue/commenter attribution.

## 1.20261206.15 - 2026-12-06

- Tip repair: pin project-scope in install scenario runners after the #595 user default, align doctor attention banner pins, fix the install.ps1 iex snippet cutoff, and cover plugin CHANGELOG/COMPATIBILITY for `1.20261206.15`.

## 1.20261206.11 - 2026-12-06

- Tests that pin execution-workflow prose read `execution_workflows_corpus` after the #596 topic split, so the thin router no longer mass-fails the Harness suite. Bootstrap embed, generated reference pages, and the Path.home allowlist stay aligned with `VERSION`.

## 1.20261206.2 - 2026-12-06

- Undefined-names offline gate joins `*_parts` with a single leading `from __future__ import ...` so Python 3.14 no longer treats per-part future imports as mid-file syntax errors.

## 1.20261206.1 - 2026-12-06

- Mega delivery: one Stop retrospective receipt (#593/#591/#592), worktree-remove PreToolUse reasons (#590), offline harness-map/inventory gate (#589), installer UX/warm paths (#594), setup optimizer and user-scope default (#595), audit hardening and workflow split (#596), and default delegate pickup of `ShaftHQ/chaosengine-harness` (#597). Phase 3 hook worker (#555/#548) stays parked as no-go.

- `references/bot-entry.md` now carries the hookless bot-entry rules that were only in the private skill: merge with `gh pr merge --merge` only after required checks are green and the owner has authorized the merge (never `--auto`); `tool.py ethics-check` before an assessment submit or live answer-feed; first in-flight checkpoint needs `--spec`; Definition of Done includes `tool.py dod <PR>`; install or repair a fresh worktree's overlay (helpers under `.chaos-engine/runtime/`); commit identity follows H-IDENTITY. The always-loaded budget is 7775 bytes.
- The installer banner, install receipt, manifest `source.version` and doctor `release:` show the version derived for the installed commit (`1.<UTC YYYYMMDD>.<0-based first-parent index that day>`, #253). A committed `VERSION` or `_EMBEDDED_VERSION` is only the offline fallback and never beats a derivation, so installing `main` no longer shows a stale date and index ([#475](https://github.com/ShaftHQ/chaosengine-harness/issues/475)).
- Explore builds a cited knowledge base in the user-owned overlay (`.chaos-engine-user/` or `overlay.path`). Install, upgrade, rollback, uninstall, and repair create a missing skeleton and do not edit an existing overlay file. `tool.py explore` is the command. `overlay.commit` defaults to false, so the overlay is gitignored. `freshness.maxAgeDays` defaults to 30.
- Installer pins follow the latest stable release: Graphify `graphifyy` 0.9.123, `tree-sitter-sql` 0.3.13, and `anyio` 4.16.0. MemPalace stays 3.12.0 and ChromaDB stays 1.5.9, which are the current stable releases. The project MemPalace config keeps `sqlite_exact` and the embedder the palace was built with. It does not switch a MiniLM palace to EmbeddingGemma 2.
- Two adversarial reviews are the chain for one subject (`#269`, superseding PR `#270`). The gate refuses a third, commits review-round counts only after all PreToolUse checks pass, supports explicit owner session lift, exempts `opencode run --help`, and aligns mechanical/paid effort and subagent edit receipts.
- OpenBot host support (`#260`): dedicated `openbot` instruction-only host across parity matrix, conformance, bootstrap, doctor, and bug template; unbound/failed `grok inspect` fails closed without `/hooks-trust`; doctor fails closed on error components; non-git Graphify refresh hides `.graphify-out.replacing` from fingerprinting; `memory` shim published to user `bin` on `PATH`; 0-drawer project MemPalace reported as `empty`.
- Pre-rebase secret and `.gitignore` guard (`#266`): pure tree-diff check in `runtime/secret_guard.py --pre-rebase`, wired into `runtime/git_hooks.py` (`pre-rebase`) and `hooks/guard.py` PreToolUse, exiting `2` with path names only (never file contents) when a target deletes/renames `.gitignore` or adds `secrets.properties`, `login.json`, `*.apk`, `*.ipa`, or `*.aab`.
- Retrieve fixes (`#263`): Graphify shadow dedupe keeps bare path and line even when a `source/` shadow arrives first, real `source/` files are never rewritten, and `project_root` stops at linked-worktree `.git` boundaries.
- Harness contradiction cleanup and OpenCode parallel delegation workflow: reconciled review counts, delegation ladder fallback/install prose, local runtime ranking, host parity tables, Learning Session triggers, WIP caps, broken Markdown anchors, `guard.py` R8 quote-aware stash parsing and explicit staging, and shrunk always-loaded bundle to 18,573 bytes.

## 1.20261129.26 - 2026-11-29

- The deep-research route description matches the reference page, including the single-fact boundary.

## 1.20261129.25 - 2026-11-29

- Generated pages, the plugin changelog, and the harness map name the same tree the tests check. The plan gate still accepts an approved plan that has no walkthrough. A missing legacy guard module skips the host-contract check.

## 1.20261129.24 - 2026-11-29

- The kernel host-contract check skips when `scripts.agents.guard` is absent, and still compares the portable host with the legacy guard host when that module imports.

## 1.20261129.23 - 2026-11-29

- Generated reference pages name the same version as `VERSION`.

## 1.20261129.22 - 2026-11-29

- The source tree stays a root layout: no wrapping `chaos-engine/` directory. Always-loaded text is `AGENTS.md`, `identity.md`, and `skills/chaos-engine/SKILL.md`.

## 1.20261126.0 - 2026-11-26

- Version stamps use `<major>.<YYYYMMDD>.<index>` from the UTC commit date. The index is the 0-based first-parent count that day. No GitHub Release is cut per commit.
- The installer header no longer prints a `CHAOS ENGINE` wordmark or a blank band around it.

### Removed

- Removed the deja transcript store ([#64](https://github.com/ShaftHQ/chaosengine-harness/issues/64)). Token cost alone is enough. Upgrade strips an MCP entry a previous install wrote, then the strip list drops that store. `--with-deja` is not a flag.

### Added

- Installer contract workflow `.github/workflows/installer-contract.yml`: 16 jobs (OS, fresh or upgrade, and context), including an existing non-Maven project and a Maven project that is not SHAFT, each as fresh and as upgrade. The fast Windows pytest job stays in `install-windows.yml`.
- Issue #45 three-arm measurement is published in `experiments/harness-ab/REPORT.md`. Frozen mean totals: generic AGENTS.md 52.9, bare 50.2, ChaosEngine 20.2. Arm C's quality used the 120000-character bundle, which did not include its test sources.
- Per-file install sync with a verified cache, kept edits, pinned release checks, and version-pinned SHAFT skills for a project that depends on SHAFT_ENGINE.
- Windows installer job `.github/workflows/install-windows.yml`.

### Changed

- The installer draws the Quantum Mandate symbol scanned from `assets/brand/symbol-primary.svg`. At 84 columns or more the eight-row mark sits beside the header. From 60 to 83 columns the five-row mark is stacked above it. Narrower terminals, `LANG=C`, `POSIX`, ASCII mode, and `TERM=dumb` print one line, `[ChaosEngine <version>] <repo>@<ref> (<sha>)`. The core is `#FF3B4D` on a truecolor terminal and ANSI red on a 16-color terminal. The rest of the mark uses the terminal foreground ([#135](https://github.com/ShaftHQ/chaosengine-harness/issues/135), [#154](https://github.com/ShaftHQ/chaosengine-harness/issues/154)).
- Installer options resolve from one catalog (`runtime/install_options.py`) in the order flag, environment, `.chaos-engine.local.toml`, `.chaos-engine.toml`, user config, then default. `install.py config show --json` names each source. `config validate` exits 1 with `CE_CONFIG_INVALID` on a bad file. `instructions.mode = "replace"` in a file is refused. See [docs/configuration.md](docs/configuration.md) ([#114](https://github.com/ShaftHQ/chaosengine-harness/issues/114)).
- `--scope user` writes the user layer under the home directory and nothing in the target folder. `--scope both` installs the project, then the user layer. A user-layer `PreToolUse` defers when the project session already ran, and it blocks `git reset --hard` when no project install is active. `uninstall --scope user` restores the pre-image bytes ([#115](https://github.com/ShaftHQ/chaosengine-harness/issues/115)).
- `--mode merge` is the default. The instruction block sits first, after a BOM or YAML front matter, and a second merge writes nothing. `--mode replace` backs up under `.chaos-engine-state/backups/` and deletes only after the copy hashes match. Without a TTY it exits 2 with `CE_MODE_REPLACE_NEEDS_YES` unless `--yes` is set. `install.py restore --backup <stamp>` puts the prior bytes back ([#116](https://github.com/ShaftHQ/chaosengine-harness/issues/116)).
- A failed install shows the failing step, one cause line, and two options: a redacted pre-filled report (OSC 8 "Open pre-filled GitHub issue", or the short template URL plus `.chaos-engine-state/failure-report.txt`) and the agent prompt between horizontal rules. The same prompt is `.chaos-engine-state/agent-prompt.md`. `heal-handoff.md` lists both. The issue URL cap is 5578. Clipboard copy is opt-in (`--copy-prompt` / `CHAOS_ENGINE_COPY_PROMPT=1`); OSC 52 only when that variable is `osc52`. A non-healthy doctor after the steps uses this panel. `CE-INSTALL-CANCELLED` stays the short resume text ([#134](https://github.com/ShaftHQ/chaosengine-harness/issues/134)).
- The post-install summary is at most 18 lines. A TTY shows a receipt link instead of the four `Receipt` lines. Those four lines still print in log mode for one release; `.chaos-engine-state/install-receipt.json` and the `--json` key `installReceipt` (`commit`, `doctorStatus`, `doctorHealthy`, `doctorTotal`, `clients`, `trace`) replace them. `--verbose` keeps the first-session brief, landed/untracked lines, and host cards. An unhealthy doctor no longer says "Installed with warnings" ([#133](https://github.com/ShaftHQ/chaosengine-harness/issues/133)).
- Installer text uses the terminal foreground. Labels and captions are dim. Done, warning, failure, and the running step use the terminal's green, yellow, red, and cyan. Fixed RGB remains only on the mark's core, and only when `COLORTERM` is `truecolor` or `24bit`. `NO_COLOR` keeps dim on a TTY and still drops colour ([#132](https://github.com/ShaftHQ/chaosengine-harness/issues/132)).
- The installer redraws a TTY checklist in place even when `NO_COLOR` is set, keeps colour and cursor separate, and collapses the live block on success to one header plus the checklist and summary. Stage-0 prints `Installing ChaosEngine` and `Download:` only with `--verbose` or a Stage-0 failure. Tool probes no longer write bare names on stderr. Next is: open a host and invoke `/chaos-engine`, then doctor anytime. New flags: `--color=auto|always|never`, `--ascii`, `--no-hyperlinks`, and `CHAOS_ENGINE_JSON=1` ([#131](https://github.com/ShaftHQ/chaosengine-harness/issues/131)).
- Installer failure artifacts, the heal prompt, and the prefilled issue URL go through one redactor. Home paths, hostnames, `user:pass@` URLs, bearer credentials, known token prefixes, secret env values, and client-name denylist markers are removed. If redaction fails, the artifact says `redaction failed; artifact withheld`. The heal prompt asks before opening or updating an upstream issue or PR, or pushing ([#130](https://github.com/ShaftHQ/chaosengine-harness/issues/130)).
- Upstream pins follow the latest stable release the installer can run: uv 0.13.9, Node.js 26.13.1, Maven 3.10.1 (sha256 measured after the published sha512 matched), Temurin 25.0.5.1+2, MemPalace 3.12.0, Graphify 0.9.113, and Maven Tools 3.3.1. `ci.yml` and `roadmap.yml` use Python 3.14. `install-windows.yml` and `installer-contract.yml` stay on Python 3.11, the hook-launch floor. Product Python stays at maximumSeries 3.14 ([#90](https://github.com/ShaftHQ/chaosengine-harness/issues/90)).
- Adversarial review 1 starts with the push of the self-accepted head, beside CI. The two reviewers do not start in one step. A CI-only repair on the final watch does not open a third reviewer ([#89](https://github.com/ShaftHQ/chaosengine-harness/issues/89)).
- The installer records the absolute path of each tool it accepted. Later probes and store launches use that file, so an older `java` or `python` on `PATH` does not fail a hook after the installer passed. A missing recorded file falls through to `PATH`. Windows `.cmd` and `.bat` launchers go through `cmd /c`.
- Identity adds a step-back principle: name the real goal before work, and after two failed attempts on one approach stop patching, widen the search, and push back with the better option ([identity-step-back](harness/references/workflows/13-identity-fact-grounded-push-back.md#identity-step-back-before-patching)).
- A session that exceeds one hour writes one retrospective at SessionEnd. SessionStart creates one scratch folder for that session and its subagents. The report files enhancement notes as GitHub issues. A live Stop demands that retrospective in the reply once background work has exited. A Stop while a shell, monitor, or subagent is still in flight does not demand it ([#74](https://github.com/ShaftHQ/chaosengine-harness/issues/74)).
- Every SessionEnd report asks what can we learn from what happened so far for our harness or memory modules to avoid such failures in the future? A session at or under one hour writes that question and does not file issues. Enhancement filing stays after one hour, and a prevention note uses that same filing path. The next SessionStart sees an unanswered prevention line or its tracked GitHub URLs.

### Fixed

- The managed gitignore block ignores `.grok/rules/session-scratch.md`, `.claude/**/__pycache__/`, and `.codex/**/__pycache__/` after the host allowlists ([#175](https://github.com/ShaftHQ/chaosengine-harness/issues/175)).
- An invalid managed Maven directory that this installer owns is replaced and provisioned again. A missing Java home still fails without deleting that tree. A link or reparse point is left in place ([#177](https://github.com/ShaftHQ/chaosengine-harness/issues/177)).
- Creating an external palace sqlite file leaves a `sqlite_exact.sqlite3` that another process created between the existence check and the exclusive create, including its `-wal` and `-shm` sidecars ([#178](https://github.com/ShaftHQ/chaosengine-harness/issues/178)).
- Delete-allow patterns are compared after backslashes become forward slashes, so `**/filename` matches a Windows path ([#179](https://github.com/ShaftHQ/chaosengine-harness/issues/179)).
- A fresh install restores receipt-owned host files after completion unwiring and activates detected Claude and Codex plugins, so doctor is not left on host-adapter drift for `.agents/hooks.json`. MemPalace exclude notes and the Graphify extract line go to the active step when a reporter is attached, and stay on stderr otherwise. In-process pytest does not run that plugin activation ([#181](https://github.com/ShaftHQ/chaosengine-harness/issues/181)).
- `tool.py maintain --help`, `-h`, and `help` print usage and do not install. Any other maintain argument exits 2. Doctor names each instruction-merge conflict. A `needs-repair` install prints one stderr row per escalating contract component. Source host controllers load from the source tree. Store refresh keeps documentation and revision sidecars beside the palace. Retrieve, schedules, SQLite read-only opens, and the nine-host exclude list follow the host OS. The always-loaded bundle is at most 18500 bytes.
- Upgrade removes a receipt-owned file this install no longer ships when the bytes on disk still match that receipt. A file the user has changed is left in place. Hook documents drop old ChaosEngine commands before the new groups are written. An instruction block between the ChaosEngine markers is replaced when it still points at `.chaos-engine/` or the canonical task sentence. Text outside the markers stays.
- A live Stop asks for the one-hour learning retrospective once, after background work has exited. Line-leading `Why:`, `Continue:`, `Stop:`, and `Start:` headings count. A later Stop does not ask again. A valid note is still accepted ([#74](https://github.com/ShaftHQ/chaosengine-harness/issues/74)).
- Read-only `tool.py entry`, `ce-version`, and `retrieve` are not treated as an uninspected destructive process, including when `.chaos-engine/tool.py` sits in a child checkout whose git root is a parent. A destructive denial names the branch and the matched fragment. The retrieve Stop demand is once per session, and it is skipped after this guard denies that retrieve ([#168](https://github.com/ShaftHQ/chaosengine-harness/issues/168)).
- The live installer frame hides the cursor until the run ends, clears rows below a shrinking frame, and keeps one header when stderr prints during a step. Step labels stay in one column. A TLS certificate failure keeps the reason and names macOS `Install Certificates.command` or `SSL_CERT_FILE` ([#154](https://github.com/ShaftHQ/chaosengine-harness/issues/154), [#143](https://github.com/ShaftHQ/chaosengine-harness/issues/143)).
- A session past one hour shows the learning retrospective on a live Stop. Grok does not show a SessionEnd `systemMessage`, and the Stop hook had stopped asking, so the note never appeared in the chat. The demand waits until in-flight shells, monitors, and subagents have exited, and a `channel_closed` or `shutdown` Stop does not ask ([#74](https://github.com/ShaftHQ/chaosengine-harness/issues/74)).
- Temurin `25.0.5.1+2` stays one version in the stable-channel match, the `java` probe, and the Adoptium archive URL. A pytest-xdist worker does not write `user.properties` unless `CHAOS_ENGINE_USER_PATHS=1`.
- A `CERTIFICATE_VERIFY_FAILED` download retries that one request with the operating-system trust store and still checks the hostname. The filed installer issue contains the redacted trace, console log, doctor JSON, exception chain, and, for that TLS failure, the OpenSSL trust paths. The form does not ask the reporter to attach those files ([#99](https://github.com/ShaftHQ/chaosengine-harness/issues/99)).
- Install and upgrade print one `needs-repair` line and exit non-zero when doctor would require recovery for hosts, policy-overlay, Graphify, or MemPalace. Upgrade rebinds host and policy receipts before that check. Overlay VERSION is compared with the source pin; the manifest commit stays 40 hex. Graphify and MemPalace share one freshness revision stamped after the write. A broken managed `npm.cmd` names that path. Extract, index, and account commands close stdin and can take a wall-clock bound.
- An escalating contract row (invalid, migration-required), not only the string recovery-required, fails install closed.
- A blocked HTTP error names the status and the request URL path, with query, fragment, and tokens left out. A 403 with Retry-After, or a 429, retries that single request once instead of failing the whole install. MemPalace sqlite handles are checkpointed and closed so a later delete is not blocked by an open database.
- Grok activation follows `grok inspect --json`. A trusted project whose loaded hooks call `launch.py` is activated. `/hooks-trust` is the next step only when the project is not trusted or inspect did not return trust. A trusted project with a missing event names that event. Codex `.codex/hooks.json` is reported as configured, not running, until the operator trusts that hook definition in `/hooks`. `[features] hooks = false` is reported as disabled. Harness defects are filed on `ShaftHQ/chaosengine-harness` and SHAFT_ENGINE product defects on `ShaftHQ/SHAFT_ENGINE` ([#98](https://github.com/ShaftHQ/chaosengine-harness/issues/98), [ShaftHQ/SHAFT_ENGINE#8102](https://github.com/ShaftHQ/SHAFT_ENGINE/issues/8102), [ShaftHQ/SHAFT_ENGINE#8103](https://github.com/ShaftHQ/SHAFT_ENGINE/issues/8103)).
- SessionStart injects the identity Truth and Principles body on Claude, Codex, Gemini, and Copilot (ShaftHQ/chaosengine-harness). Claude reads it from `hookSpecificOutput.additionalContext`, including after compaction via SessionStart `source=compact`. A missing file, or a body that would exceed the SessionStart byte budget, still sends the path locator. PreCompact and PostCompact stay without a Claude context channel.
- Experiment evidence under `experiments/` stays in git and out of the portable adopter payload, including the bootstrap download and the README python-libraries scan. A measurement transcript that names the host no longer fails the distribution token scan. Files over the 2 MiB source cap are not published.
- A doctor store probe does not append a retrieve-usage row, so a second `install.py doctor --json` keeps the same `retrieveUsage.records` count. The README python-libraries inventory includes `packs/java/maven_tools.py` as an `importlib` source.
- Lean Grok config keeps a comment above a foreign table, merges into an existing `[skills]` or `[compat.*]` table, treats `[ui] # comment` as a header, and retries Windows locks with backoff. A Grok sync failure still records project identity. Test sandboxes no longer share one Grok home, and a real config.toml byte change fails the session.
- The Grok companions card a publisher writes into an install overlay points at `.chaos-engine/skills`, `.chaos-engine/references`, and `.chaos-engine/companions`. The retired `chaos-engine/` tree is not a read target.
