## PR scope check (H-PR-SCOPE)

### Rule

Before merge (and before claiming delivery), the PR **diff paths** must match the
**stated scope** in the PR body / plan. Out-of-scope paths → **stop**.

Declare scope with either:

```markdown
<!-- chaos-engine:scope chaos-engine/,scripts/ci/,tests/scripts/ -->
```

or:

```markdown
## Scope
- chaos-engine/
- scripts/ci/
- tests/scripts/
```

This gate id is **H-PR-SCOPE** (PR diff vs stated scope). Do **not** confuse it
with **H-SCOPE** (spoken-lock scope words + one-task / path-claim) —
see [h-scope.md](10-pr-scope-check-h-pr-scope.md#scope-discipline-h-scope).

### Why

PRs that claim a narrow gate but ship unrelated tree churn hide regressions and
defeat review. Scope is a contract with the reviewer.

### Check

```bash
git diff --name-only {upstream-default}...HEAD > changed.txt
python3 scripts/ci/pr_scope_check.py --body pr-body.md --changed changed.txt  # repo-only
```

Missing scope declaration → FAIL. Empty diff → PASS when scope is declared.

Wired into `scripts/ci/overlay_pre_push.py` (`pr_scope_failures`) and
`scripts/ci/harness_pr_gate.py` for agentic PRs (body marker
`<!-- chaos-engine:agentic -->` or label `agentic`).

### Pre-merge checklist

- [ ] PR body has `## Scope` or `<!-- chaos-engine:scope ... -->`
- [ ] `pr_scope_check.py` PASS on `git diff --name-only {base}...HEAD`
- [ ] Out-of-scope findings fixed (trim diff or widen stated scope deliberately)

### See also

- [h-scope.md](10-pr-scope-check-h-pr-scope.md#scope-discipline-h-scope) (H-SCOPE — spoken-lock + WIP/file-claim)
- `overlay_pre_push.py` (push gates)
- `commit-identity.md` (H-IDENTITY)

## Scope discipline (H-SCOPE)

### Rule

**H-SCOPE** covers Designer's scope-discipline brief — **not** PR diff vs `## Scope`
(that is [H-PR-SCOPE](../execution-workflows.md#pr-scope-check-h-pr-scope)).

1. **Spoken-lock titles keep scope words (L41).** Ear-locked titles must retain
   the speaker's scope noun phrase. Do not collapse "penetration testing" →
   "testing". Gate: `title_scope_gate.py` + design-skills lesson L41 `spoken-lock-scope-words` (load from the design-skills add-on index).
2. **One task of a kind.** At most one In progress item per bot/stream —
   [sequential-wip.md](03-delegation-cycle.md#sequential-wip-one-item-at-a-time).
3. **Exclusive file/path claims.** Two active workers must not share a writable
   path glob — [parallel-streams.md](../parallel-streams.md) ownership +
   `scripts/ci/parallel_stream_conflict.py` (`refuse_dispatch_on_ownership_overlap`).

### Why

Near-title similarity alone let a retitle drop the scope noun (Q25 / penetration
testing class). Parallel WIP without path claims multiplies conflicts and missed
retros. Naming the PR-diff gate "H-SCOPE" hid these checks from workers looking
up Designer's brief.

### Check

- [ ] Spoken-lock: `title_scope_gate.py check --title T --srt answer.srt` PASS
- [ ] Board shows ≤1 In progress per bot ([sequential-wip](03-delegation-cycle.md#sequential-wip-one-item-at-a-time))
- [ ] Before dispatch: `parallel_stream_conflict.py` reports no writable overlap
- [ ] Reviewer brief lists L41 / title_scope_gate under spoken-lock (not under H-PR-SCOPE)

### See also

- [pr-scope-check.md](../execution-workflows.md#pr-scope-check-h-pr-scope) (H-PR-SCOPE)
- design L41 in the video checklist spoken-lock bullet

name: explicit-staging
description: Use when writing shell scripts or preparing a git commit; require set -e and explicit path staging, never commit -a.

## set -e and explicit staging

### Rule

1. Shell scripts that create, move, or delete files start with `set -e` or
   `set -euo pipefail`.
2. Stage commits with explicit paths (`git add path1 path2`). Never
   `git commit -a` or `git add -A` for agent work.
3. If overlay pre-push / pre-commit shows a diff far larger than the planned
   change, **stop**, unstage, and restage only the intended paths.

### Why

A near-miss committed unrelated dirt when `-a` swept the worktree. Fail-fast
shells plus explicit staging keep the blast radius to the plan.

## Commit identity (H-IDENTITY)

### Rule

ChaosEngine `<chaosengine@mail.grokbot.com>` may author commits **only** in the
two remotes returned by `allowed_remotes()` — the public **engine** repo and its
**user-guide pages** repo (exactly those two `Owner/Name` strings; print them
with `python3 -c "from commit_identity import allowed_remotes; print(allowed_remotes())"`
or read the origin-only SPEC). Every other remote must use the human **owner**
git identity (`user.name` / `user.email`). Pre-commit and PreToolUse **block**
the commit when ChaosEngine authorship would land outside that map (the
consumer repo miss class that produced six ChaosEngine-authored commits).

### Why

Consumer / personal / client repos that inherit a ChaosEngine `user.email`
pollute history and break attribution. The allow-list is the public engine +
its user-guide pages only (`allowed_remotes()`).

### Check

```python
from commit_identity import (
    allowed_remotes,
    repo_identity_map,
    pre_commit_identity_failures,
    assert_chaosengine_author_allowed,
)
assert len(allowed_remotes()) == 2
# Pre-commit / `commit_identity.py --pre-commit` exits 1 on failures:
assert pre_commit_identity_failures(
    name="ChaosEngine",
    email="chaosengine@mail.grokbot.com",
    remote_url="https://github.com/example/designer-workspace.git",
)
```

Git hook ([`git_hooks.py`](../../runtime/git_hooks.py) pre-commit) runs [`commit_identity.py`](../../runtime/commit_identity.py) `--pre-commit`
after the secret guard. Guard PreToolUse calls
`commit_identity_pre_commit_reason` on `git commit`.

### Owner identity

On any non-allow-listed remote, set the owner's name and email before
committing. ChaosEngine must not remain as the local `user.email` in those
clones.

When the host configures an expected owner (local, **untracked** — never commit
personal name/email into the portable tree):

- Env: `CE_OWNER_IDENTITY="Name <email@example.com>"` (or `CE_OWNER_NAME` +
  `CE_OWNER_EMAIL`)
- Or file: `.chaos-engine-state/owner-identity` (one line, same shape; path is
  gitignored)

…then non-ChaosEngine commits on non-allow-listed remotes must match that
configured identity (email required; name when provided). When unset, any
non-ChaosEngine identity still passes (portable default). Org bot charters may
point operators at the env/file without putting personal addresses in-repo.

### Entry / doctor warning

`entry_identity_warning(project)` emits one line when the **repo-local**
`user.name` / `user.email` is ChaosEngine outside `allowed_remotes()`. Doctor
and `tool.py entry` surface it before more mis-attributed commits land.

### See also

- `bot-entry.md` / `user-guide.md` (identity + push path)
- `git_hooks.py` (pre-commit wiring)
- Origin-only names of both remotes stay in the commit-identity contract (H-IDENTITY). The dated retro spec is not a second copy.

## Content-scan preflight (G-META pattern)

License / banned-stack / forbidden-dependency preflights must not trust
path or filename denylists alone.

### Rule

A preflight that claims an environment is clean must:

1. **Content-scan** (`rg`-equivalent, word-boundary) over the real trees that
   can load code or weights: project `src`, virtualenv `site-packages`, model /
   weight dirs, and `custom_nodes` (or the project's equivalents).
2. Expose a **`--self-test`** (or test helper) that **plants** a banned needle
   under a temp tree and requires the content scan to **detect** it (self-test
   exit 0). Exit nonzero when the plant is missed. A check that cannot fail is
   vacuous ([delegation](../execution-workflows.md#delegation) `vacuous-check`).
3. Run the same gate on the **live work tree** used for receipts, not a
   sanitized copy.

Path/filename denylists are a fast first pass only. They are not enough.

### Why

Name-only checks miss banned stacks still present under `site-packages` or
`custom_nodes` while reporting PASS. Planted self-tests catch that class of
false PASS before a human review round does.

### Check

- `--self-test` plants a banned needle under a temp tree: exit **0** when the
  content scan detects it; exit **2** (nonzero) when the plant is missed
  (name-only / disabled / broken scan). A check that cannot fail is vacuous.
- Live run reports `ok: true` with provenance JSON (or equivalent receipt).
- Reintroducing a banned import / class / weight path ⇒ FAIL.

### Helper

Reusable planted self-test:
[`content_scan_preflight.py`](../../runtime/content_scan_preflight.py).
Run `python3 .chaos-engine/runtime/content_scan_preflight.py --self-test`
(tip_preflight also runs this planted check on CE Python tips).

Project gates keep their own token lists; this module only proves the
content-scan + plant pattern.

## Tip-churn preflight (batch micro-fixes)

Every tip push on a ChaosEngine PR re-runs PR Gate, Security, static analysis, and (when installer paths match) the fresh-installer matrix on ubuntu and Windows (macOS too with the `ci:installer-macos` label) for tens of minutes. paid that four times in one afternoon for Bandit, an inventory rehash, a Memory rehash, and a Windows flake skip. This preflight is portable: Codex, Claude, Grok CLI, Gemini, Copilot, and Grok Bot run the same checks; no host-only memory exception.

### Run before every push

```bash
python3 .chaos-engine/skills/local-agency/scripts/tip_preflight.py
```

The `git push` guard runs the same checks through `scripts/ci/overlay_pre_push.py`. Each failure is one line; fix it in the same tip.

Checks:
- Bandit B607 on changed Python files.
- README inventory drift when a `chaos-engine/**/*.py` file changes, and, in this root-layout repository (`install.py` and `VERSION` at the repo root), when any other packaged `*.py` changes. The scanner skips `tests/`, `scripts/`, `.github/`, and `experiments/`. An added import changes the `python-libraries` table, so refresh with `python3 scripts/ci/validate_chaos_engine_readme.py --write` in the same commit. (repo-only)
- Memory `content_hash` for touched `.memory/memory/**` objects.
- Content-scan planted `--self-test` via [`content_scan_preflight.py`](../../runtime/content_scan_preflight.py) (exit 0 = plant detected; nonzero = miss).

### Tip batching rule

Never push one tip per micro-fix when fresh-installer paths are implicated. Squash inventory, Bandit, Memory-hash, and known-flake fixes into the tip already in flight, or amend before pushing. When only `chaos-engine/**/*.md`, `nosec`, or inventory strings change, prefer the local validators over push-and-babysit. Required CI still runs on GitHub; this rule never skips it.

### macOS installer opt-in

PRs run the fresh installer on ubuntu and Windows only. Add `ci:installer-macos` in the `gh pr create` step when a PR touches `chaos-engine/install.sh`, macOS-only installer branches, or `chaos-engine/distributions.json`. Without the label macOS runs post-merge on `main` (never cancelled; a red leg files a `ci-main-red` issue and a revert PR) and daily. PR Gate reads labels live and ignores label events; adding the label later re-runs the newest PR Gate run automatically (`installer-macos-rerun.yml`; fork PRs need a manual `gh run rerun <id>`).

### Bandit B607

- B607 flags a subprocess argv0 that is a bare executable name such as `"git"`.
- `# nosec B603` alone is insufficient when the executable is a bare name. Resolve once with `shutil.which()` and pass the absolute path (pattern: `stores.py`, `tool.py`).
- `# nosec B607` is allowed only with a justification comment; never mass-nosec, never disable the rule.
- Static-analysis `ACTION_REQUIRED` on B607 blocks merge like unit red; see [Static-analysis ACTION_REQUIRED gate](11-tdd.md#static-analysis-action_required-gate).

### Memory content_hash

- Default write path: `<python> .chaos-engine/tool.py memory save --stdin` (portable `tool.py memory` wrapper).
- When a `.memory/**` body or sidecar changed outside `memory save`, recompute before push: `python3 .chaos-engine/skills/local-agency/scripts/tip_preflight.py --rehash .memory/memory/<type>/<slug>.json`.
- Recipe (mirrors `scripts/ci/validate_agent_setup.py` `memory_content_hash`): sha256 over the sidecar as sorted compact JSON without `content_hash`, a newline, then the LF-normalized body; stored as `sha256:<hex>`.
- The Agent Guidance Gate runs `validate_agent_setup`; a stale hash there is the `memory-content-hash` fingerprint.
- Never hand-author sidecars; `--rehash` rewrites only the stored hash.

### Related

- [CI status economy](../execution-workflows.md#ci-status-economy) (fingerprints, digest, one status channel)
- [Coach loop](../../skills/local-agency/references/coach-loop.md)
- [Delete-check discipline](07-delete-guard.md#delete-check-discipline-d5) (D5 — never bare rm)
- [Content-scan preflight](10-pr-scope-check-h-pr-scope.md#content-scan-preflight-g-meta-pattern) (G-META: content scan + planted `--self-test`)
- Script: [`tip_preflight.py`](../../skills/local-agency/scripts/tip_preflight.py) (also `classify_failure` fingerprints)

- [Worker keep-alive](../execution-workflows.md#worker-keep-alive-keep-alive)
- [Checkpoint resume](../execution-workflows.md#checkpoint-and-resume-after-interruption)
- [Cleanup at close](../execution-workflows.md#cleanup-at-item-close)
- [CE upgrade on release](../ce-upgrade-on-release.md)
- [Work ordering](04-worker-keep-alive-keep-alive.md#work-ordering-close-open-prs-first)
- [Commit identity](10-pr-scope-check-h-pr-scope.md#commit-identity-h-identity)
- [Auto-merge re-arm](08-checkpoint-and-resume-after-interruption.md#dependabot-queue-diagnostic-no-re-arm)
- [Sequential WIP](03-delegation-cycle.md#sequential-wip-one-item-at-a-time)
- [Mobile client automation](11-tdd.md#mobile-client-automation-portable)
- [Design review / video checklist](../design-review-video-checklist.md)
- Script: [`worker_ce_entry.py`](../../skills/local-agency/scripts/worker_ce_entry.py)

