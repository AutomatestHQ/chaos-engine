# PR Delivery Workflow (#1234 / automatest-brain#20)

Owner-locked delivery rules (`2026-12-23`) across SHAFT, Automatest, and Chaos repos (`+0 B` L1 budget).

## 1. Absolute 2-Review / Max-3-CI Workflow

1. Finalize code + `< 2 min` fast local sanity gate before R1.
2. Fresh-context Adversarial Review Round 1 (R1, unique `review-subject:` slug) -> fix findings -> Push #1 (CI Round 1).
3. Watch CI Round 1 in parallel with fresh-context R2 (FINAL). Fix findings from BOTH in one commit -> Push #2 (CI Round 2).
4. Post-CI Round 2:
   - 100% green (or only stuck/cancelled macOS runner) -> `gh pr merge --merge` (no strategy flag on `merge_queue`).
   - System-breaking P1 failure -> fix once -> Push #3 (CI Round 3 — FINAL).
   - Non-P1 failure (or non-P1 left after Round 3) -> file tracked `ci-followup` bug issue(s) in target repo linking exact run URLs/logs -> `gh pr merge --merge --admin` with verified receipt.
5. **Bug-First Lock:** Next PR on that repo solely fixes filed `ci-followup` bugs before any new feature epic.

## 2. Standing Mac Runner Rule

Ignore or fix stuck/queued macOS GitHub Actions runners; never wait 38+ min when non-macOS checks are green. Executed macOS test/compile failures remain blocking.

## 3. Optimizations A–D

- **A. P1 vs Non-P1 Boundary:** NEVER `--admin` over: (1) compile/build/packaging or broken entrypoint/runtime; (2) security, RLS, secret-leak, SPDX/AGPL/NC, or hard budget regression (`always-loaded-budget.json`, `SIZE_CAP`, `+0` Maven runtime deps, `versionCode=27`); (3) destructive/non-reversible migration or data loss; (4) failing core happy-path contract/E2E suite. Eligible with filed `ci-followup` bugs: flaky/infra/timeout checks, stuck/cancelled macOS runners, minor `codecov/patch` deltas on helper code, non-blocking lint/style/doc defects, unrelated pre-existing failures.
- **B. `< 2 min` Local Sanity Gate:** Syntax, types, compile, imports, budgets, and targeted tests run before R1 so R1/R2 focus on logic, security, and architecture.
- **C. `ci-followup` WIP=1 Lock:** Tag follow-up bugs with `ci-followup` + PR reference so bug cleanup precedes new features.
- **D. Auditable `--admin` Receipt Protocol:** PreToolUse stays fail-closed via `harness/hooks/guard_policies/admin_receipt.py`. `--squash` and `--rebase` are always denied; unreceipted `--admin` is denied. Receipt path: `CHAOS_ENGINE_ADMIN_RECEIPT` or `<state_dir>/admin-merge-receipt.json` (regular non-symlink file `<= 64 KiB`, strict UTF-8 JSON, no duplicate keys, no `NaN`/`Infinity`):
  ```json
  {"repo":"owner/name","pr_number":123,"review_rounds":2,"ci_rounds":2,"p1_failures":0,"followup_issues":["https://github.com/owner/name/issues/124"]}
  ```
  Rules: `repo` matches target (`-R`, PR URL, or `origin`); optional `pr_number` matches PR; `1 <= review_rounds <= 2`; `ci_rounds >= 2`; `p1_failures == 0`; `followup_issues` non-empty HTTPS `github.com` issue URLs in target repo, open, not PRs, labeled `ci-followup`; zero shell injection/piping/chaining.

## 4. 5 Streamlining Rules

1. Medium vertical slices (`~15-30` files / `~1,500-2,500` LOC); avoid 80+ file mega-PRs.
2. Shift-left full local gate + R1 before Push #1.
3. CPU / self-hosted runner admission control: check `load < 6` and idle `rog-chaoshub` / `rog-automatest-website` / `rog-chaoscut` before heavy local builds.
4. Auto-merge immediately on 100% green + reviewed (no idling across competing PRs).
5. Mechanical anti-stall (`#1225` / PR `#1227`): always use `tool.py run --timeout` + `CE-CMD-BOUND-001`.
6. Gradle/JDK: pass `--no-daemon` on `gradle`/`./gradlew` (`CE-CMD-BOUND-001`) and check `test -x "$JAVA_HOME/bin/javac"`.
7. Ignore check: run `git check-ignore -v <paths>` before staging under `scripts/build/`, `scripts/dist/` (`.gitignore` shadows).
