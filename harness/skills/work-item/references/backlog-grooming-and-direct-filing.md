# Backlog Grooming and Direct Filing

Keep the issue backlog verified against code and duplicate-free without extra round trips.

## PR-First Code-Verified Auditing

1. Audit open issues and open PRs against `origin/main` code and recent merged PRs immediately before scheduling or filing work (open PRs share sequential `#N` numbering and lock their linked issues).
2. Consolidate overlapping issues into one canonical issue with full acceptance criteria; close duplicates citing the canonical `#N` and verified file paths.

## Direct Issue Creation

- Check repository labels (`gh label list`) and native GitHub Issue Types (`Bug`, `Feature` / `Enhancement`, `Task`) before filing so every created issue passes triage with valid metadata on the first write.
- Include observed file paths/line ranges, reproduction command, concrete acceptance criteria, and definition of done.
- Do not mention active closing keywords (`Closes #N`, `Fixes #N`) inside intermediate status issues or comments unless closing is intended.

## Mandatory In-Place Issue Body Editing (Never Comments for Specs/Code)

- When enriching, grooming, or refining any non-in-flight issue or Epic, edit the main issue body in place (`gh issue edit <N> --body-file ...`) rather than posting follow-up comments.
- `gh issue view <N>` (without `--comments`) must return the single, complete, unified specification, preserving any existing `## Evidence pack`. Never mutate issues actively linked (`Closes #N`) to an open in-flight PR.

## Self-Contained Zero-Prompt Epic Standard (`<= 59,000` chars soft cap)

- Embed verified drop-in code/assets (`<details>` blocks), `## Autonomous Implementation Steps`, and `## Deterministic Validation & Acceptance Gates` directly inside the main issue body (splitting large waves into dependency-ordered modular Epics at `<= 59,000` chars via `GITHUB_EPIC_BODY_LIMIT` / `validate_epic_body_length()` in `scripts/maint/gh_batch_api.py`, leaving headroom under GitHub's `65,536`-char hard limit for appended `## Evidence pack` blocks) and apply both right-sidebar `Labels` and `Type` (`Feature` / `Bug` / `Task`). Keep every Epic body self-contained so `gh issue view <N>` returns the entire executable contract in one pass.
- Preserve unified-diff empty context lines when embedding `git show`/`git diff` blocks by stripping only `'\n'` (`.strip('\n')`, never whitespace-wide `.rstrip()`), extract fenced ```` ```diff ```` blocks back out to run plain `git apply --check`, and when an open PR is in flight on the target repository, verify `git apply --check` against both `origin/<default_branch>` and `refs/pull/<pr>/head`.
- **Static-only backlog grooming (zero test execution):** During backlog grooming, perform static code, manifest, open-PR, and patch-context inspection only — never provision test virtualenvs or execute `pytest`, `unittest`, or CI test suites while grooming. Record exact verification commands inside `## Deterministic Validation & Acceptance Gates` of each Wave Epic for the delivery PR, track remaining work directly inside the Epic bodies in place, confirm zero active subagents/background tasks remain before closing out, and re-embed any stage-1 standalone bootstrap catalog copies whenever shared path or option modules change.

## Live GitHub API Pre-Flight & IPv4 Keep-Alive Batching

- **Post-compaction live state & merge-strategy discovery:** Never trust pre-compaction transcript summaries for issue/PR open state or merge methods. Before editing an issue body, updating an open PR, or calling `PUT /repos/{owner}/{repo}/pulls/{number}/merge`, query:
  - `GET /repos/{owner}/{repo}/issues/{number}` -> assert `state == "open"` (if already closed by a merged PR, open a follow-up ticket referencing the merged PR instead of mutating closed history).
  - `GET /repos/{owner}/{repo}/pulls/{number}` -> verify `state == "open"`, `mergeable`, and head SHA.
  - `GET /repos/{owner}/{repo}` -> read `allow_squash_merge`, `allow_merge_commit`, `allow_rebase_merge`, `delete_branch_on_merge`, and `default_branch` so `PUT /pulls/{n}/merge` selects a permitted `merge_method` (avoiding `HTTP 405 Method Not Allowed`), then confirm remote branch deletion (`HTTP 404` on `GET /git/ref/heads/<branch>`) and clean up temporary local worktrees.
- **Single-socket IPv4 `http.client.HTTPSConnection` keep-alive batching:** In cloud container VMs with unrouted IPv6, `urllib.request.urlopen("https://api.github.com/...")` stalls `80–120s` per TCP connection. For multi-step REST/Git Data batches (`blobs -> trees -> commits -> refs -> pulls -> check-runs -> merge`), resolve `socket.gethostbyname("api.github.com")` once to IPv4 and reuse one TLS-wrapped `http.client.HTTPSConnection` (`Connection: keep-alive`, `Accept-Encoding: gzip`).

## Pre-Publish Drift, Immutability & Transitive Attribution

- **Pre-publish live drift sweep:** Re-query `GET /repos/{owner}/{repo}/issues?state=open&per_page=100` (and open PRs) immediately before publishing a groomed batch so already-closed or duplicate items are skipped rather than rewritten from stale snapshots.
- **Protected-issue immutability:** Never mutate in place or auto-close (a) `OPEN`-PR-locked items (`pull_request` key or `Closes #N` in an open PR), (b) `blocked` pin-hold issues, or (c) `nightly-failure:*` bot trackers (`check_issue_mutable()` / `ProtectedIssueError` in `scripts/maint/gh_batch_api.py`).
- **Transitive `Co-authored-by:` harvesting:** When squashing or consolidating superseded PRs/commits, harvest and deduplicate `Co-authored-by: Name <email>` trailers case-insensitively by email (`harvest_coauthors()`, optionally excluding the primary author email) so transitive attribution is preserved.
