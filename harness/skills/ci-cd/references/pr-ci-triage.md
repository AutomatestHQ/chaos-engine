# Full-Scope Multi-Job PR CI Triage & Shard Isolation

Diagnose all failing PR checks together before editing; never whack-a-mole one red job at a time.

## 1. Full-Scope Diagnostic Pass

1. List all checks (`gh pr checks <PR>`, `gh run view <id> --log-failed`) before patching.
2. Cluster failures by root cause; add one proving regression test per cluster.
3. Classify cleanly:

| Class | Signature | Fix Strategy |
| --- | --- | --- |
| Product regression | Fails solo | Fix root cause + table-driven test |
| Shard global leak | Passes solo, fails after peer | Isolate `sys.modules`, `cwd`, `os.environ`, temp dirs |
| Budget/doc drift | Size cap, listing chars, stale index/map | Regenerate artifacts / prune dead code |
| Runner/workflow flake | Timeout, quoting, missing tool, reclaim (`runner lost communication` / `cancelled at 0s`) | Separate reclaim from real failures before rerun; fix quoting; pin external actions (`workflows/*.yml`, `actions/*/action.yml`) to 40-char SHAs |

## 2. Cross-OS & Launcher Failure Signatures

| Signature | Root Cause | Fix Pattern |
| --- | --- | --- |
| `cp1252` `UnicodeError` | Bare `.read_text()` / missing `PYTHONUTF8` | `encoding="utf-8"` + `PYTHONUTF8=1` |
| `WindowsApps\python*.exe` `9009` | 0-byte MS Store stub matched | Filter `Microsoft\WindowsApps` stubs before `py -3` |
| `WinError 5/32/145` | AV/OneDrive lock during swap | `win_fs.safe_replace` / `safe_rmtree` backoff |
| `core.autocrlf=true` drift | CRLF conversion on text adapters | Normalize `\r\n` -> `\n` before hashing |
| `launch.js` != `launch.py` | Divergent fast-path / worktree seed | Sync `launch.js` with `launch.py` + differential tests |
| JUnit `testng-engine` missing/dup report | `JUnitPlatformProvider` runs `TestNG.run()` twice (`-Dtestng.mode.dryrun=true` discovery then exec), firing listeners twice and wiping sibling Jupiter output | Guard listeners on dry-run (recover with `ExecutionListener`), coordinate mixed umbrella plans, pick `ls -1t \| head -n 1`, use `() => ...` in JS `.replace()` |
| `~/.m2/repository` Central `HTTP 429` | Cached Aether `_remote.repositories` markers force online re-checks across matrix jobs | `find ~/.m2/repository -name '_remote.repositories' -delete` post-restore and pre-retry |
| `safaridriver` macOS click/focus/popup | Keychain/AutoFill `NSPopover` intercepts clicks; Safari clamps viewport to `~720px` (real failure, not reclaim) | Suppress AutoFill popovers, keep/scroll controls above `~720px`; block on non-empty-step macOS fail |
| JUnit 6 `TestWatcher` dead driver / no shot | Fires *after* `@AfterEach` (WebDriver already quit); `AfterTestExecutionCallback` runs pre-teardown | Capture browser artifacts in `AfterTestExecutionCallback`; reserve `TestWatcher` for reporting |
| Silent green Maven (`0` tests) | Filter typo/excluded profile exits `0` | Pass `-DfailIfNoTests=true`; verify zero stranded tests outside active suites/profiles |

## 3. Shard Isolation Checks

- Restore mutated `os.environ`, `sys.modules`, `cwd` in `try/finally` or `monkeypatch`.
- Reproduce with `scripts/ci/run_test_shard.py`; run repo budgets/doc gates pre-push.

## 4. Review-Bot Pause & Commit-Limit Comments

- Fetch top-level PR comments (`gh api repos/<owner>/<repo>/issues/<n>/comments`) alongside inline threads; bots like `@coderabbitai` post auto-pause/rate-limit notices requiring `@coderabbitai resume`.

## 5. Live GitHub Pre-Flight & IPv4 Keep-Alive Batching (#946)

Canonical: [backlog-grooming-and-direct-filing.md](../../work-item/references/backlog-grooming-and-direct-filing.md#live-github-api-pre-flight--ipv4-keep-alive-batching).

## 6. Non-Blocking Optional `macos-*` Runner Starvation

- Only for **optional/non-required** hosted `macos-*` jobs: unstarted runner-reclaimed **cancels** (`steps: []`, `stepCount: 0`, or unstarted `Set up job`) are non-blocking when Ubuntu, Windows, and security/governance pass; do not rerun-loop. (Queued/stalled stay pending.)
- Empty-step cancelled `installer-contract` remains **blocking** on installer diffs: rerun once before `runnerReclaimWaiver`.
- Always block on **any** executed macOS failure (compile, assertion, test, runtime, or non-empty-step cancel).
