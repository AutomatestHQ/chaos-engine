## ci status economy continued


- Before blaming your PR for a red check, check the same check on the default
  branch: a red that is also on main is drift, not your change.
- Wait only on your own queue's PRs; another stream's open PR is not a blocker.
- Every human-format PR needs exactly one release-note classification as a
  label (for example `skip-release-notes`); text in the body is not enough.
  Add it at create time.
- Run `scripts/ci/code_quality_preflight.py` before the first push. Touching a
  function already over the complexity gate fails diff-scoped static analysis;
  wrap it (a new caller or helper) instead of editing it.
- `mvn` and `code_quality_preflight.py` read the process cwd.
  A pass from the primary checkout does not prove the worktree.
  Run them in the worktree, or pass `mvn -f` that pom.
- Code-quality bots flag `import subprocess` (B404) without a `nosec` reason,
  bare `assert` (B101), `xml.etree` parsing (use `re` on known text), partial
  executable paths (B607: `shutil.which`), and D213 docstrings, in tests too.
- `python3 -I -m unittest` cannot import the repo's `tests` package (`-I`
  drops the cwd); run the test file by path with `python3 -I`, or set
  `PYTHONPATH=.` where `-I` is not needed.
- Run preflight, then push only after it succeeds. Do not join with `;`. Bash and zsh may use `&&` under `set -o pipefail`. PowerShell 5.1 has no `&&`: use separate lines and stop when preflight fails.
- Verify a workflow fix with `workflow_dispatch` on the branch before merging;
  a targeted dispatch (named jobs and tests) is minutes, not a nightly.
- Windows `mvn` in pwsh is `mvn.cmd` through `cmd.exe` (8191-character command
  line); long test selections need `shell: bash`.
- A test report's `total` can count ignored methods; use
  passed + failed + skipped to decide whether anything ran.
- A single gate flake that a rerun clears is noise; file an issue if it recurs.
- A dry run that computes "tomorrow" collides with a version already bumped
  today; such gates must accept or move past the head version.

### Digest only

- Agent-facing CI status comes from `python3 scripts/agents/watch_pr_checks.py --pr <n> --until-merged --digest` (one blocking watch). (repo-only)
- Never paste a raw `statusCheckRollup` or a full check-runs list into chat, an executor prompt, or a status report.
- Digest schema:

```json
{
  "sha": "<head>",
  "state": "green|red|pending|merged",
  "failing": [{"name": "...", "url": "..."}],
  "failing_total": 0,
  "pending_count": 0,
  "static_analysis_action_required": [],
  "updated_at": "<UTC>"
}
```

`failing` is capped at 10; the whole digest stays under 4096 bytes (`DIGEST_MAX_BYTES`). RED keeps `failingJobs` in the same JSON object.
- The watch emits only on state change or terminal state; no heartbeat tokens.
- `rollup_is_waste()` in the same script flags a tool result that pastes a rollup above the digest budget.

### One status channel

- Exactly one status channel per in-flight PR: the armed watch. Start it with `--status-lease --digest-out .chaos-engine/runtime/digest-<pr>.json`; it records `.chaos-engine/runtime/status-lease-<pr>.json`.
- Scheduled process-owner status routines run `python3 scripts/agents/status_lease.py routine --pr <n> --last-reported <state>`; it prints nothing while the lease is live and unchanged, and one line on `red` / `merged` or when no live watch exists. (repo-only)
- A scheduled status run reports directly in one capped table of changed rows; no relay turn, no unchanged rows, silence when nothing changed.
- Bots wait with the armed watch only: no ad-hoc wait or poll scripts, and no automatic update-branch (each one restarts every check).
- Parent re-entry does not re-narrate unless the watch returned RED/MERGED or the owner asked (`--owner-asked`).
- Link: [process-owner](../process-owner-scrum-master.md), [orchestrator follow-through](03-delegation-cycle.md#orchestrator-follow-through).

### Fingerprint-first failed logs

- If the job summary, annotation, or evidence JSON already names a fingerprint, read at most 40 lines around it:

  ```bash
  python3 .chaos-engine/skills/local-agency/scripts/executor_brief.py log-budget <log> --fingerprint <text>
  ```

- Otherwise spill the full log to disk and keep only path + fingerprint + tail in context. `tip_preflight.classify_failure()` maps a summary line to a known fingerprint.

### Known fingerprints

| Fingerprint | Meaning | Babysit move |
|-------------|---------|--------------|
| `graphify-empty-output-after-version` | Windows graphify.exe exited non-zero with empty streams after a healthy `--version`; installer retries once, then absorbs and emits the fingerprint | Known flake: do not open a tip; the installer on `main` absorbs it |
| `inventory-drift` | `source-derived inventory drift: <section>` | Refresh README inventory in the same tip ([tip-churn preflight](10-pr-scope-check-h-pr-scope.md#tip-churn-preflight-batch-micro-fixes)) |
| `bandit-b607` | partial executable path | Resolve with `shutil.which`; see [tip-churn preflight](10-pr-scope-check-h-pr-scope.md#tip-churn-preflight-batch-micro-fixes) |
| `memory-content-hash` | stale Memory `content_hash` | `tip_preflight.py --rehash` in the same tip |
| `unresolved-review-threads` | all checks green but merge state `BLOCKED` by unresolved review threads; the watch goes RED | Fix or reply, then resolve each thread before enqueue; run `scripts/ci/unresolved_review_threads.py` (repo-only); see [Static-analysis gate](11-tdd.md#static-analysis-action_required-gate) (`scripts/ci/mega-pr-throughput-20261102b.md`, `scripts/ci/mega-pr-throughput-20261102c.md`) |
| `static-analysis-action-required` | static-analysis ≥medium finding | Blocking; see [Static-analysis ACTION_REQUIRED gate](11-tdd.md#static-analysis-action_required-gate) |
| `codecov-patch-partial` | `codecov/patch` FAILURE while another check is still pending | Not RED. The same check often updates after a later shard uploads. A FAILURE after every other check has completed stays RED. |

### Executor prompt schema

Task / executor / `codex exec` prompts carry a pointer plus the delta slice only; lint with `executor_brief.py lint` (cap 4096 inline bytes; no completed todos from another wave). `<temp-dir>` is the system temp directory.

```text
brief_path: <temp-dir>/<wave>/brief.md
goal: <one sentence>
constraints: <budgets, forbidden paths>
files: <paths this slice may touch>
red: python3 -m unittest <module> -v
```

### Related

- `scripts/agents/watch_pr_checks.py` (repo-only), `scripts/agents/status_lease.py` (repo-only), [`executor_brief.py`](../../skills/local-agency/scripts/executor_brief.py)
- [Tip-churn preflight](10-pr-scope-check-h-pr-scope.md#tip-churn-preflight-batch-micro-fixes) · [Static-analysis ACTION_REQUIRED gate](11-tdd.md#static-analysis-action_required-gate)

### Local gates CI ratchets

- Before pushing new or changed code in a module with an Error Prone profile, run `mvn -Perrorprone -pl <module> -am compile`
  and fix every new warning; the Error Prone / NullAway ratchet counts
  warnings that `code_quality_preflight.py` and SpotBugs do not see.
- A bot-blocked link in a research reference stays linked: add the host to
  `lychee.toml` `exclude` instead of unlinking it, since link-count contract
  tests count linked references.

