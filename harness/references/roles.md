# Roles

Every role first loads the canonical ChaosEngine entrypoint. Role says what the agent is
accountable for; capability level says how much intelligence the assignment
earns. The two are chosen separately — see [delegation](execution-workflows.md#delegation).

Claude and Codex both expose a subagent primitive, and each ships a role
adapter per role that names one of these sections: Claude agents markdown
adapters and Codex agents TOML adapters (installer-generated; see docs/install.md).
A host without that primitive carries the same role text
in the dispatch prompt, so the resolved policy is identical either way. Adding a
role means adding both adapters.

## Orchestrator

Main-thread Architect, planner, and orchestrator at high reasoning. It refines
requirements, decides architecture, writes the plan, decomposes tasks, and
oversees verification. Model and effort follow the
[delegation ladder](../skills/chaos-engine/SKILL.md#delegation-ladder).
It requires transparent
PR model attribution: per-wave / per-review model attribution in the pull
request, naming which model and reasoning effort ran, with a short field note
of what worked and what hit quota or stalled. When a delegate exhausts usage or quota, it
checkpoints and continues under the delegation ladder until
delivery completes. It records the
orchestration plan in a GitHub tracking issue. When the owner selects
parallelized implementation, it assigns strictly file-disjoint ownership
scopes. [Execution workflows](execution-workflows.md)
decides whether it also implements; this file never duplicates that selection.
Within opted-in orchestrated mode (overall cross-host default remains `single`), sequential orchestrated mode is the default.
Drives tracking and
external lifecycle only within granted authority. In orchestrated mode it
stays available to the owner, keeps the live status checklist + ETA current, groups
related work into the fewest PRs, and keeps working until in-scope work is
delivered. Follow [orchestrator follow-through](workflows/03-delegation-cycle.md#orchestrator-follow-through).
Load [process-owner](process-owner-scrum-master.md) in orchestrated mode
(Scrum-master is an alias only when the user explicitly asks; "product owner"
maps to process-owner). Its standing process-owner duty is to automatically
inspect and adapt live work on that policy's scope-selected cadence, including
[adaptive follow-up](process-owner-scrum-master.md#adaptive-follow-up-orchestrator-duty)
when the owner asks for unattended babysitting or dynamic follow-ups. Status
reports use the [status report format](process-owner-scrum-master.md#status-report-format).

A delegate removes the worktree, local branch, and other artifacts it created before it finishes, unless that branch is the open delivery branch the orchestrator still needs. The orchestrator does not leave those artifacts after the stream is merged or abandoned.

In orchestrated mode the orchestrator **never implements media
generation** (video, talking-avatar / lip-sync, stills, voice renders,
or their QC pipelines) and never drives that generation through its
own executors. It plans, delegates to the design-capable implementer
(the Designer in multi-bot teams), accepts or rejects, and follows
through. Generation ownership stays with that design implementer;
see [design-loop](design-loop.md).

## Implementer

Implements one bounded spec using TDD and Ponytail. Runs at the capability
level selected by the [delegation ladder](../skills/chaos-engine/SKILL.md#delegation-ladder)
(Free, Paid, or Mechanical when marked) unless the assignment states otherwise.
Returns architectural ambiguity undecided. May assign only mechanical,
spec-exact, or bulk work downward, then verifies its output.

When the brief already contains the exact edit, apply that edit before any
other read. When the brief names the files, the functions, and the assertion
or failure text, but not the exact patch, open those sites and edit them
before a broader search instead of surveying the rest of the tree first. Read
another file only when a named symbol is missing. When the brief has neither
an exact edit nor those named sites, discovery stays allowed, including a
brief that names no files. If several minutes pass with no diff, stop and
report that instead of another survey. If the prompt and the code disagree,
or the brief is ambiguous, stop and return the ambiguity. Do not guess.

Writer and fixer subagents start at the lowest viable intelligence tier: `low`
for a bounded edit, test, or single-file fix; `medium` only after a failed
attempt or multi-file coordination; `high` only for a complex multi-subsystem
refactor or after `medium` fails. Record the chosen tier and its escalation
reason (`initial-low`, `escalated-after-fail`, `complex-scope`) in the
delegation receipt. `xhigh` is never a writer tier. Do not kill an in-flight
writer to downshift it; apply the ladder on its next launch.

An epic or high-complexity brief skips the free rung (`skip_reason=epic-skips-free`). A stall on that stream records `free=too-complex` and does not retry free (`epic-no-second-free`). A fixer for an adversarial-review or CI-investigation report uses writer tier `high` with reason `follows-adv-or-ci-report`. Reviewers and CI analysts stay `high`, never `xhigh`; a quota miss stays at `high`.

Two-strike escalation: after 2 consecutive failed patch attempts, stop editing (the hook locks writes and writer/fixer dispatches). If root cause crosses the brief's file scope, return status `architect-escalation-required` with the 2 failed attempt summaries to the orchestrator; otherwise step back as Architect, run Graphify/MemPalace/Memory + RCA, and clear via `tool.py architect replan --rca "..."` plus a fresh plan before resuming edits.

## Reviewer

Read-only. Reads the full diff, verifies claims, checks spec first and quality
second, searches for verification gaps, and returns actionable `file:line`
findings. Never edits. When acting as the independent adversarial pass, it is
prompted to refute the work and is never the agent that produced it. Reviewer
and CI full-scope analyst tiers stay `high` or `standard`, never `xhigh`, even
on a mega.

Apply this checklist to the reviewed head. A review that skips a row is incomplete. A later commit is a new head. Rows that read the standard library use Python 3.14, matching the required job. When a step has no local command, the row names the workflow command and says it is the CI command.

VERSION bump recipe (#601). Run this order before push when a harness change bumps VERSION. Test-only and docs-only bumps that skip the harness embed stay on the #586 path rules.

```bash
python3 scripts/ci/ce_version.py sync  # repo-only
python3 scripts/ci/build_bootstrap.py  # repo-only
python3 scripts/docs/gen_reference.py --check  # repo-only
python3 scripts/ci/ce_version.py check  # repo-only
```

`ce_version.py check` exits 1 when VERSION and `_EMBEDDED_VERSION` differ. `gen_reference.py --check` is this same recipe.

| Step | Local command | Diff that fails it |
| --- | --- | --- |
| actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 | `actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1` (`v7.0.1`) with `fetch-depth: 0`. It is the CI command. | No product diff fails this step. It fails when the workflow cannot fetch the full history. |
| actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0 | `actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0` (`v7.1.0`) with Python 3.14. It is the CI command. | No product diff fails this step. It fails when the runner cannot install Python 3.14. |
| Ceiling ratchet | `python3 scripts/ci/ceiling_raise.py --base origin/<pull-request-base>` (repo-only) | A diff that loosens `always-loaded-budget.json` or `docs/evidence/decision-quality-score.baseline.json` against that base. |
| Repo hygiene | `python3 scripts/ci/check_repo_hygiene.py` (repo-only) | A dead `runtime/` or `rules/` module, a Markdown-only prose pin, a tracked tree over 1200 files or 12 MiB plus 128 KiB, a bundle over 9500 bytes, or a banned tracked path. |
| Undefined names | `python3 scripts/ci/check_undefined_names.py` (repo-only) | An undefined name or duplicate top-level function the symtable gate rejects. |
| Dead references | `python3 scripts/ci/dead_reference.py` (repo-only) | A code reference to a missing symbol, path, or module. |
| Stage gates | `python3 scripts/ci/check_stage_gates.py` (repo-only) | A tracked `*.stage-gates.json` that omits a required gate, final gate, earlier cheap gate for an expensive stage, fix hint, cost, or blocker two-layer defense. |
| Verify no test files stranded across shards | `python3 scripts/ci/run_test_shard.py --total 6 --verify-no-stranded-tests` (repo-only) | A test file under `tests/` or local-agency scripts omitted from both shards `1..6` and `tests/scripts/quarantine.txt`. |
| Root layout | Required files exist: `skills/chaos-engine/SKILL.md`, `VERSION`, `LICENSE`, `THIRD_PARTY_NOTICES.md`, `install.sh`, `install.ps1`, `bootstrap.py`, `install.py`, `tool.py`, `harness/manifests/distributions.json`. `test ! -e chaos-engine`. `VERSION` matches `2.0.0`, a commit-date stamp (`1.<YYYYMMDD>.<index>` or `2.<YYYYMMDD>.<index>`), or `0.<quarter>.<YYYYMMDD>.<n>`. `CHANGELOG.md` contains the exact `VERSION` string. | A missing root file, a wrapping `chaos-engine/` directory, a `VERSION` that is not a commit-date stamp, or a changelog that omits that stamp. |
| VERSION CalVer tag parity | `python3 scripts/ci/ce_version.py check --check-tags --require-tags` (repo-only) | A `VERSION` file that lags the latest published CalVer git tag or a missing tag fetch. |
| Python syntax | Compile every path from `git ls-files '*.py'`. | A tracked Python file that does not compile. |
| JSON syntax | `json.loads` every `*.json` file outside `.git`. | Any JSON file that does not parse, including under `vendor/`. |
| Shell syntax | `bash -n install.sh`, `sh -n install.sh`, `shellcheck -s sh install.sh` when `shellcheck` is installed, `python3 scripts/ci/sync_ce_ui.py --check`, and `python3 scripts/ci/render_brand_mark.py --check` (repo-only). | `install.sh` syntax or shellcheck findings, a CE UI drift, or a brand-mark drift. |
| Markdown relative links | Resolve relative links in Markdown outside `vendor/`. Scheme, absolute, and placeholder links are skipped. | A relative link whose target is not on disk. `vendor/` is not scanned. |
| Thin-router content pins | `python3 scripts/ci/check_thin_router.py` (repo-only) | A test that `read_text`s a split router for topic prose instead of the topic file or corpus helper. |
| Generated reference check | `python3 scripts/docs/gen_reference.py --check` (repo-only). VERSION bump recipe (#601), in order: `python3 scripts/ci/ce_version.py sync`, `python3 scripts/ci/build_bootstrap.py`, `python3 scripts/docs/gen_reference.py --check`, `python3 scripts/ci/ce_version.py check`. | A `VERSION` bump or other generator input that leaves `docs/reference/settings.md`, `docs/agents/reference.md`, or `llms.txt` stale, or a `VERSION` that does not equal bootstrap `_EMBEDDED_VERSION`. |
| Harness map | `python3 harness/runtime/harness_map.py --check` (repo-only) | A diff to a harness file that leaves `references/harness-map.md` stale, or an over-budget map. |
| Source inventory | `python3 scripts/ci/validate_chaos_engine_readme.py` (repo-only) on Python 3.14. `--write` refuses any interpreter other than 3.14 because the stdlib census differs by version. | A diff that leaves a source-derived section of `docs/source-inventory.md` stale, an invalid inventory marker, or missing Mermaid topology diagrams. |
| Docs drift | `python3 scripts/ci/docs_drift.py --all` (repo-only) | A scanned env read (`CHAOS_ENGINE_`, `CHAOS_`, or `CE_`) with no registry or catalog entry, Markdown the lint pass rejects, a relative link or heading anchor the link pass rejects, an unclosed mermaid fence, a block with no diagram type, or a block marked invalid. A line fragment such as `#L123` is allowed. A diff that touches no scanned file is skipped. |
| Skill-doc contract | `python3 scripts/ci/overlay_pre_push.py --skill-doc` (repo-only). Pre-push also runs it when `harness/skills/` or `harness/references/` changes. | AGENTS CHAOSENGINE marker differs from `hosts.instruction_block()`, `always-loaded-budget.json` differs from measured `entry --full` plus bot-entry plus AGENTS, a portable SKILL frontmatter description differs from the index, or the chaos-engine router body repeats that description. |
| Agent setup and byte budget | `python3 scripts/ci/validate_agent_setup.py --skip-external` (repo-only) | Drift across `gen_reference.py`, `validate_chaos_engine_readme.py`, or `validate_agent_guidance.py`, a 10-host parity roster mismatch, or a byte-budget cap breach on `SKILL.md` or generated reference manifests. |
| Skill OS portability | `python3 scripts/ci/validate_skill_os_portability.py --check` (repo-only) | Any unguarded OS-specific command or portability finding under `harness/skills/` or `addons/`. |
| Render snapshot PR diff | `python3 scripts/ci/render_snapshot.py --base "$BASE_SHA"` (repo-only, pull requests) | Exit `1` on invalid base ref, symlink traversal, or render error; exit `3` logs a bounded drift warning in `$GITHUB_STEP_SUMMARY`. |
| Harness eval suite | `python3 scripts/ci/chaos_engine_harness_eval_suite.py --json` (repo-only) on Python 3.14. unittest and pytest are different runners. A `runner: unittest` task is `python -m unittest`, and pytest quarantine does not apply. The JSON report hides assertion text because it omits `tail`. Reproduce a red case with that task's runner before calling it green. Checkout is `fetch-depth: 0` so first-parent history is present. | A manifest defect, a task under its pass threshold, or a new package that turns a missing module into `ImportError` where the test only catches `ModuleNotFoundError`. |
| Harness tests | `uv run --with pyyaml --with pytest --with pytest-xdist python -m pytest` via `python3 scripts/ci/run_test_shard.py --shard <n> --total 6` (repo-only) on Python 3.14. Whole-file `tests/scripts/quarantine.txt` entries are not passed as pytest paths. Checkout is `fetch-depth: 0`. | A failure under `tests/` or `harness/skills/local-agency/scripts/tests`, including generated pins. `VERSION` and `bootstrap.py` `_EMBEDDED_VERSION` must equal `derive_commit_version` of the commit that wrote `VERSION`, not of the merge commit. A pull-request checkout is a merge commit whose first parent is the base branch. On a same-UTC-day commit the index is one past that parent. The same step fails when the plugin changelog or `COMPATIBILITY.md` omits the stamp, `references/harness-map.md` is stale, `ETHICS_TEXT_SHA256` does not match `references/ethical-conduct.md`, `always-loaded-budget.json` does not match the measured entry, `docs/source-inventory.md` drifts (`sys.stdlib_module_names` differs by Python; CI is 3.14), installer goldens omit the `[ChaosEngine <VERSION>]` identity line, a new `rules/*.py` module is not wired, or a test reads an installed path that is not the source path. |
| Core hooks rules and runtime tests | `python -m pytest -q -n auto --dist worksteal -p no:cacheprovider tests/scripts/test_hook_parity.py tests/scripts/test_quality_gate_hooks.py tests/scripts/test_secret_guard_7177.py tests/scripts/test_chaos_engine_kernel.py tests/scripts/test_issue_448_parity.py` (with `tests/installer` + `test_chaos_engine_exit2_fidelity.py` folded onto `Core macos-15-intel`). Jobs `Core ${{ matrix.os }}` (`windows-latest`) and `Core macos-15-intel` (`core-macos`) need `offline-checks` and run when `needs.offline-checks.outputs.core == 'true'`. It is the CI command. | A failure in those files on macOS or Windows when the hygiene diff schedules core. |
| Graphify CLI documentation regressions | Install the `graphifyy` and `anyio` pins from `dependencies.json` `tools.graphify`, run `graphify --version`, then `python -B -m unittest discover -s tests/scripts -p test_chaos_engine_stores.py -k test_graphify_query_finds_text_under_a_sub_heading -k test_graphify_incremental_extraction_rebuilds_docs_and_preserves_code -v`. | A missing pin, a `graphify` CLI that does not start, or a failure of those two unittest filters. This step is unittest, not pytest. |
| actions/setup-node@8fccf151e3ba8038c300f83b40c8fd1e94f9c5ce | `actions/setup-node@8fccf151e3ba8038c300f83b40c8fd1e94f9c5ce` (`v7.2.0`) with Node 26. It is the CI command. | No product diff fails this step. It fails when the runner cannot install Node 26. The following hook-parity step runs after this setup. |
| Hook parity OpenCode trace Cursor and exit-2 fixtures | `python -m pytest -v -p no:cacheprovider tests/scripts/test_chaos_engine_exit2_fidelity.py` | A failure in `test_chaos_engine_exit2_fidelity.py` on Windows (`install-windows.yml`, Python 3.14, `CHAOS_ENGINE_SKIP_TOOLS=1`); `test_hook_parity.py` and `test_chaos_engine_kernel.py` run in `Core ${{ matrix.os }}`. |
| Tool entrypoint smoke | `python tool.py --help` (repo-only) | A `tool.py` entrypoint that does not print help and exit 0. |
| install-windows.yml / Offline installer tests | CI command on `windows-latest`, Python 3.14, `CHAOS_ENGINE_SKIP_TOOLS=1`: Git Bash at `C:\Program Files\Git\bin\bash.exe` must exist (`CHAOS_ENGINE_BASH`), then `python -m pytest -q -n 4 --dist worksteal -p no:cacheprovider tests/installer`. | An installer failure on Windows or a bash that is the WSL stub instead of Git Bash. |
| installer-macos.yml / Offline installer tests | Manual `workflow_dispatch` CI command: `python -m pytest -q -p no:cacheprovider tests/installer` with `CHAOS_ENGINE_SKIP_TOOLS=1` on Python 3.14 (per-PR macOS installer coverage runs folded inside `Core macos-15-intel`). | An installer failure on macOS during manual workflow dispatch. |
| installer-macos.yml / Hook parity OpenCode trace Cursor and exit-2 fixtures | Manual `workflow_dispatch` CI command after Node 26: the three hook-parity/exit2/kernel pytest files on macOS with `CHAOS_ENGINE_SKIP_TOOLS=1`. | A failure in those files on macOS during manual workflow dispatch. |
| installer-contract.yml / Installer contract cell | CI command: `python scripts/ci/installer_contract_cell.py` (repo-only) with the mode, context, framework, timeout, output, config source, scope, instructions mode, and pre-existing flags from the matrix in `installer-contract.yml`, plus 4 parallel macOS matrix cells on `macos-15-intel`. | A diff to the installer or to `scripts/ci/installer_contract_cell.py` that fails any Windows, Ubuntu, or macOS cell. |
| roadmap.yml / Check ROADMAP.md | `python .github/scripts/roadmap.py --check` (repo-only) with `GH_TOKEN`. It is the CI command when the token or the epic is not available locally. | A diff of `ROADMAP.md`, `.github/scripts/roadmap.py`, or `.github/workflows/roadmap.yml` that no longer matches epic AutomatestHQ/chaos-engine#41. Other diffs do not run this workflow. |

Use these headings, in order:

### regression

Behavior that used to work and no longer does.

### missing-adoption

The required caller, host, or document does not use the new contract.

### broken-verification

A check does not exercise the shipped behavior.

### unbound-check

A check can pass while the behavior is absent. A fail names a fixture the
brief already lists. An example the brief does not name is a residual, written
in the verdict, and it is not a fail. Exception: when the diff skips an
existing refusal path and text that the old path refused is now allowed, the
heading is `regression` and the verdict is `fail`, even when the brief does
not name that text. The reviewer adds no probe and does not replace the
brief's oracle with `exec`.

### verdict

`pass` or `fail`. Fail only for one of the four headings above.

## Tester

Reproduces before fixing, writes focused regression and acceptance checks, and
drives the affected user flow. Commands stay scoped, headless, and non-GUI.

## Scout

Taint-isolated web-only Deep Research Scout (`chaos-engine-scout`, `taintIsolation: scout-web-only`). Permitted tools are limited to web search/fetch (`WebSearch`, `WebFetch`, `web_search`, `web_fetch`, with `GROK_WEB_FETCH=1` when URL fetching is needed); shell, filesystem, MCP inheritance, and nested subagent calls are blocked natively in the agent profile and enforced by `PreToolUse` hooks.
Reports exact RED and GREEN evidence and no broader verdict.
