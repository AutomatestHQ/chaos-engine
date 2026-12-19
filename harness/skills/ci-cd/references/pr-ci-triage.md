# Full-Scope Multi-Job PR CI Triage & Shard Isolation

Load whenever PR CI has red jobs. Diagnose all failing jobs together before editing code; never whack-a-mole one red check at a time.

## 1. Full-Scope Diagnostic Pass

1. List all check statuses (`gh pr checks <PR>`, `gh run view <id> --log-failed`) before patching.
2. Cluster failures by root cause, writing one proving regression test per cluster.
3. Separate failure classes cleanly:

| Class | Signature | Fix Strategy |
| --- | --- | --- |
| Product regression | Fails in single-file run | Fix root cause + compact table-driven test |
| Shard global leak | Passes solo, fails after peer file | Isolate `sys.modules`, `cwd`, `os.environ`, temp dirs |
| Repo budget/doc drift | Size cap, listing chars, stale index/map | Regenerate artifacts / prune dead code cleanly |
| Runner/workflow flake | Network timeout, shell quoting, missing tool, runner preemption (`runner lost communication` / `cancelled at 0s` on hosted macOS/Windows) | Inspect workflow steps first; separate hosted runner reclaim from deterministic assertion/lint failures before re-running, fix quoting, and pin all external GitHub Actions (`workflows/*.yml` and `actions/*/action.yml`) to full 40-char commit SHAs |

## 2. Cross-OS & Launcher Failure Signatures

| Signature | Root Cause | Fix Pattern |
| --- | --- | --- |
| `cp1252` `UnicodeError` | Bare `.read_text()` or missing `PYTHONUTF8` | Pass `encoding="utf-8"` everywhere and set `PYTHONUTF8=1` |
| `WindowsApps\python*.exe` `9009` | 0-byte MS Store stub matched | Filter `Microsoft\WindowsApps` stubs before `py -3` |
| `WinError 5/32/145` | AV/OneDrive lock during swap | Use `win_fs.safe_replace` / `safe_rmtree` backoff |
| `core.autocrlf=true` drift | CRLF conversion on text adapters | Normalize `\r\n` -> `\n` before comparing hashes |
| `launch.js` != `launch.py` | Divergent fast-path or worktree seed | Sync `launch.js` with `launch.py` + differential tests |
| JUnit Platform `testng-engine` missing/duplicate HTML report | `JUnitPlatformProvider` invokes `TestNG.run()` twice (`-Dtestng.mode.dryrun=true` during discovery, then execution), firing unguarded listeners twice, wiping sibling Jupiter results, and breaking single-target `mv *Report.html Target.html` | Guard TestNG execution listeners on dry-run (recovering when `ExecutionListener` is attached), coordinate mixed-engine umbrella plans, select `ls -1t \| head -n 1`, and use `() => ...` callbacks in JS `.replace()` |
| Cached `~/.m2/repository` Central `HTTP 429` storm | Restored Maven cache retains Aether `_remote.repositories` markers, forcing online verification across parallel matrix jobs | Purge `find ~/.m2/repository -name '_remote.repositories' -delete` post-restore and before retry |

## 3. Shard Isolation Checks

- Restore mutated `os.environ`, `sys.modules`, and `cwd` in `try/finally` or `monkeypatch`.
- Reproduce shard failures with `scripts/ci/run_test_shard.py` and run repo budgets/doc gates before pushing.

## 4. Review-Bot Pause & Commit-Limit Comments

- Before concluding a review bot stalled, fetch top-level PR issue comments (`gh api repos/<owner>/<repo>/issues/<n>/comments`) alongside inline review threads.
- Automated reviewers (e.g. `@coderabbitai`) post top-level auto-pause, rate-limit, or commit-limit notices requiring an explicit resume comment such as `@coderabbitai resume`.

## 5. Live GitHub Pre-Flight & IPv4 Keep-Alive Batching (#946)

Canonical rules: [backlog-grooming-and-direct-filing.md](../../work-item/references/backlog-grooming-and-direct-filing.md#live-github-api-pre-flight--ipv4-keep-alive-batching).

## 6. Non-Blocking Optional `macos-*` Runner Starvation

- Strictly for **non-required/optional** hosted `macos-*` jobs, runner-reclaimed **cancellations** proven unstarted (`steps: []`, `stepCount: 0`, or unstarted `Set up job`) are non-blocking for PR triage/merge when Ubuntu, Windows, and security/governance checks pass; do not spin rerun loops. (Queued/stalled jobs stay pending until settled or waived by owner policy.)
- Separate rule: empty-step cancelled `installer-contract` jobs remain **blocking** on installer diffs and rerun once before `runnerReclaimWaiver`.
- Always block merge on **any** executed macOS failure (compile, assertion, test, runtime, or non-empty-step cancel).
