## Worker keep-alive (KEEP-ALIVE)

### Rule

**KEEP-ALIVE:** a bot never ends a turn idle while it still has its **own**
queued board rows.

1. When a row finishes or is handed off, pull the next **own** row in the
   **same turn** (dispatch a worker, or leave a wake / CI listener that
   resumes the queue).
2. **Sequential mode** (one active task per agent) still applies: while the
   current row is waiting on review, CI, or another bot, pull the next
   **independent** own row rather than idling.
3. Do not idle because "CI is running" if another own row is ready and does
   not conflict with the waiting one.
4. Role-neutral: this gate applies to every bot; board ownership decides
   which rows are "own".

### Why

Sessions die at the host cap. A turn that stops after a merge or handoff
while the next own item sits in Next wastes the window and leaves the board
stale. Waiting on a reviewer is not a reason to leave the rest of the own
queue untouched.

### Check

End-of-turn: own queue empty **or** at least one worker / wake / CI listener
is active for the next own item. Micro-retro line names the next dispatch.
Automated: process-card keyword test in
`tests/scripts/test_ce_memory_abstraction_phase1.py` (`KEEP-ALIVE`,
`same turn`, `independent`).

### Follow-up

See [sequential WIP](../execution-workflows.md#sequential-wip-one-item-at-a-time), [bot entry](../bot-entry.md) Keep going,
[durable jobs](../durable-jobs.md), [cleanup at close](../execution-workflows.md#cleanup-at-item-close).

## Work ordering (close open PRs first)

### Rule

Close all currently open PRs before opening new ones. Ticket priority:

0. Open PRs (including Dependabot)
1. Bugs and issues — broken main, security, and red CI at the top of this band
2. Standalone issues
3. New features
4. Maintenance and code coverage
5. Big epics or revamps

**Exception:** lessons that only change gates fold into an already-open
ChaosEngine PR instead of opening a new PR.

### Why

Open PRs accumulate rebase conflict, stale CI, and review debt. Starting new
work while PRs sit open multiplies WIP and delays delivery. Folding gate-only
lessons into an in-flight CE PR keeps the open-PR count from growing for
process fixes.

### Check

Board / queue shows open PRs ahead of bugs, features, and epics. A new feature
branch is not opened while the bot still owns mergeable open PRs. Gate-only
lesson PRs are not filed separately when a CE PR is already open.

### Follow-up

[sequential WIP](../execution-workflows.md#sequential-wip-one-item-at-a-time), [worker keep-alive](../execution-workflows.md#worker-keep-alive-keep-alive),
[cleanup at close](../execution-workflows.md#cleanup-at-item-close).

### L97 MEGA-PR (fewest PRs)

Group related work into the fewest pull requests: one PR per epic, one PR for
all ChaosEngine issues/lessons in a batch, one PR for related product
issues. Never open one PR per sibling ticket when they share an epic or rules
batch. Gate-only lessons still fold into an already-open CE PR (exception
above). Mega-PR grouping is the delivery-cycle rule, not a second dated card.

## Task isolation

For a new task, never treat the process working directory as planning authority
merely because the session started there. Before task-specific planning or
discovery, locate the verified primary checkout and require clean, unlocked,
exclusive state; fetch and prune the configured upstream, verify its configured
default branch, then fast-forward the local default branch to the immutable
upstream tip. SessionStart performs that gate once per session_id: when the
primary checkout is already on the configured default branch, it may discard
uncommitted files there and reset to the upstream tip; when a leftover task
branch is dirty, it halts and preserves that work. Unique commits are never
discarded. Concurrently owned, locked, divergent, unfetched, or unverifiable
state still fails closed for mutation and fail-open as an advisory.

After this gate, freeze the base commit, create a dedicated `ChaosEngine/*`
branch and linked worktree (or a prefix configured in `.chaos-engine.toml` `git.branch_prefixes`) rooted at it, and perform planning, discovery, and
implementation there. Commit the fix on that branch before the next turn.
Uncommitted edits on the primary checkout are not delivery, and the
fresh-primary gate may discard them. SessionStart creates or reuses one sibling detached
session worktree named from the host session_id; the agent then creates the
`ChaosEngine/*` branch (or configured `git.branch_prefixes` branch) inside it. Stop never deletes that worktree. SessionEnd
removes it only after merge is recorded and the tree is clean, keeping the
local branch. Ordinary tasks launch no background store processes and
do not refresh or validate every knowledge store; the configured maintenance
owner remains responsible for derived-store updates.

An explicit continuation of a named local or remote task branch is the sole
fresh-default exception. Fetch when a remote exists, verify the named branch
and its intended base, preserve its work, and isolate the continuation in a
dedicated worktree; never silently restart it from the default branch. Resume
or compact of the same session_id reuses the existing session worktree.

Delivering into a consumer repository (third-party or adopter code where
ChaosEngine was installed for the session) uses a separate worktree by default:
`git worktree add <path> -b <branch> origin/<default>` (host checkout should itself be `git clone --filter=blob:none`). A default install leaves
`.chaos-engine/`, host directories such as `.claude/` and `.grok/`,
`.mcp.json`, and `AGENTS.md`/`.gitignore` edits in the primary checkout;
none of them belong in the consumer PR. Prefer `install --consumer`: it edits
no tracked file and hides the overlay through `.git/info/exclude`. Before each
commit, `git status --porcelain` lists only task files.

Resolve repository identity, upstream, default branch, primary-checkout path,
and store commands from the selected profile, adapters, configuration, or
integration playbooks. Never encode one repository or machine as portable
policy.

