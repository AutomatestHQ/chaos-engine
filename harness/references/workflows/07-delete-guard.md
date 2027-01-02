## Delete guard

Never delete work that exists nowhere else. CLI hosts run the check in the
PreToolUse hook (`hooks/guard.py`, via [delete_guard.py](../../runtime/delete_guard.py)); hookless bots run
`python3 .chaos-engine/tool.py delete-check <paths>` or
`tool.py delete-check --command "<shell command>"` before every delete and stop
on a non-zero exit. That `tool.py delete-check` call is the OS-neutral rule.
`rm -rf` below is the POSIX example of the inner command; on Windows pass
`Remove-Item -Recurse -Force` the same way.

Install and doctor logs belong under `<project>/.chaos-engine-state/logs/` via [`session_logs.py`](../../runtime/session_logs.py). Recording them on the session created-paths manifest lets cleanup-at-close self-delete those logs without an owner code.

### Relayed codes and force

An agent relaying a delete code is not the human's own yes. Refuse it.
A pre-push check refuses `git push --force`, `-f`, `--force-with-lease`, `--force-if-includes`, and `+refspec` unless
the human approved that push. Do not add a git remote to a private working
copy. Secret-scan status files, lessons files, and commit output before they
leave the machine.

### What it refuses

It parses `rm`, `unlink`, `shred`, `mv` (each source path), `rsync --delete*` /
`--remove-source-files`, `git clean -f`, `find ... -delete` or `-exec rm`,
`bash -c`, literal `shutil.rmtree` / `os.remove` / `os.unlink` / `os.rmdir`,
and `Path("...").unlink|rmdir|rmtree` constructor forms (including `python -c`
and heredoc bodies), tracking `cd` and `git -C` across `&&`, `;` and `|`, and
expanding globs. Each target is checked:

- Inside git: refused when `git status --porcelain --ignored` lists any
  untracked, modified or ignored file under it, when the branch has no
  upstream, or when HEAD is ahead of it. Deleting a whole clone also needs
  every local branch pushed and an empty stash. Single explicitly named literal
  non-secret gitignored regular files inside the active repo (verified via
  `git check-ignore`, not directories, globs, symlinks, parent traversals, or
  secret/credential/never-touch paths) pass literal-path `delete-check`
  validation cleanly. Clean tracked repo test scripts invoked directly
  (`bash /abs/path/to/script.sh`) may resolve `SCRIPT_DIR`/`REPO_ROOT` and
  clean untracked build/temp directories inside `EXIT` traps while computed
  caller `cd "$VAR" && rm -rf .` deletes remain blocked.
- Outside git: refused unless it is on the scratch allow-list.
- Unsure parse (`$VAR`, command substitution, `xargs rm`, non-literal Python
  paths): refused. Rewrite with literal paths.

#### Literal-path recipe (`#1349`, `#489`)
Before calling `--request-code` or `git worktree remove`, expand every glob/variable with `realpath` and print the literal absolute paths. Blocked shapes: `$(...)`, backticks, `$VAR`, bash `for` loops (e.g. `for wt in ...; do git worktree remove "$wt"; done`), pipes, `xargs`, `bash -c`, `eval`, subshells. Pass each literal worktree path explicitly per invocation (e.g. `git worktree remove /tmp/wt-<slug>`).
1. `python3 .chaos-engine/tool.py delete-check --request-code /abs/path/one /abs/path/two`
2. Owner types the one-time code directly in that session's own terminal (relayed codes never count).
3. `python3 .chaos-engine/tool.py delete-check --code <code> --command 'rm -rf -- /abs/path/one /abs/path/two'`
- Symlink operands: plain `rm`/`unlink`/`mv` of the link inode are link-only.
  Tree ops that follow links (`find -delete`/`-exec rm`, `rsync --delete*`/
  `--remove-source-files`, `rm -r` with a trailing slash, `shutil.rmtree`/
  `Path.rmtree`, `mv src/`) resolve the realpath and apply the checks to the
  target; resolution failure refuses closed.

### Allow-list

Defaults: the system temp dir; `~/.cache`; `__pycache__`, `.pytest_cache`,
`.mypy_cache`, `.ruff_cache`, `node_modules/.cache`, `.gradle/caches`,
`target`, `build`, `dist`, `.next`, `.turbo`; video render output
(`render`, `renders`, `out`, `frames`, `clips` under a path segment containing
`video`). Add patterns, one per line, to `.chaos-engine-state/delete-allow.txt`
in the project or home dir (`**/` spans directories, `*` stays in one).
Allow patterns are compared with forward slashes on every OS. Patterns are
matched against the resolved absolute path after `\` is normalized to `/`,
so a filename alone never matches; `**/filename` is the portable form.

### Owner override

The owner approves in chat with a one-time code; no terminal is needed.

1. Bot: `python3 .chaos-engine/tool.py delete-check --request-code <paths...>`
   prints a 6-char code (one use, 30 min, with an absolute UTC expiry timestamp
   `expires YYYY-MM-DDTHH:MM:SSZ`) bound to the exact resolved path
   list. Only its sha256 is stored, in
   `~/.local/state/chaos-engine/delete-acks.json` (`XDG_STATE_HOME`).
2. Bot shows the code to the owner in chat with the path list. The owner
   pastes it back. A code relayed by another agent is not approval.
3. Bot: `python3 .chaos-engine/tool.py delete-check --code <code> --command 'rm -rf -- <same paths>'`
   (or `<same paths>` / `CHAOS_DELETE_ACK=<code>`). Hosts that refuse `--code` on argv
   (the `relayed-delete-code` hook) use `CHAOS_DELETE_ACK`. Passing
   `--code <code> --command '<delete cmd>'` validates and consumes the code
   and executes the delete command in one step; `PreToolUse` (`block_reason`)
   verifies the code and inner targets with `consume=False` so `tool.py delete-check`
   can spend the code and remove the paths. The host hook allows this documented
   `tool.py delete-check` consumption; it still refuses `cleanup --delete-code`
   and other relayed codes. A `#` comment ends at that line, including inside
   parentheses or a here-document. A quoted `--command` payload may
   contain parentheses and `&&` (provided every segment is a delete or `cd`/`pushd`),
   while an unquoted substitution, backtick, or process substitution is still a
   relay. It passes only for the same path list, unexpired and unused, then the
   code is spent (`code unknown`, `code already used`, `code expired at <UTC ISO>`,
   and `code was issued for a different path list` report distinct reasons).
   Git and allow-list refusals print as
   `warning:` lines instead of blocking.

   > **Note (`#1308`, Option A — no trust relaxation):** The `relayed-delete-code`
   > hook check stays **shape-based** (it inspects the command string, not chat
   > provenance) and pairs refusals with `relayed_delete_hint()`. Accepted bare
   > literal-path form: `python3 .chaos-engine/tool.py delete-check --code <code> --command 'rm -rf -- <literal paths>'`
   > (optional leading bare `FOO=1` is allowed; pipeline stages are checked per
   > statement). Wrapped or dynamic shapes lose the exemption and trigger
   > `relayed-delete-code`: `if/then`, subshells, `env FOO=1` wrapper prefixes,
   > `bash -c`, `$(cat ...)`, backticks, `$VAR` path lists, and non-check
   > invocations such as `cleanup --delete-code`.
   >
   > **`CHAOS_DELETE_ACK` entry-gate caveat:** In a fresh probe session before
   > session entry injection finishes, `CHAOS_DELETE_ACK=<value> python3 .chaos-engine/tool.py delete-check --command ...`
   > can be stopped earlier by the entry gate; wait until session entry
   > injection completes before running it.

Requests and uses are logged to
`~/.local/state/chaos-engine/delete-overrides.jsonl`. Never route around a
refusal (variable, `xargs`, a script file): commit and push, or `cp -a` a
backup and get the owner's code.

### Never-touch

No code unlocks a path with a segment named `WORKSTATION*`, `yt` or
`designer-ws.git.retired`, a Chrome/Chromium profile
(`.config/google-chrome*`, `.config/chromium`, `*chrome*-profile*`), or a dir
that directly contains one. Add names or `/` (or `\`) patterns, one per line, to
`~/.config/chaos-engine/never-delete.txt`. Like the allow-list, `never-touch`
patterns normalize `\` to `/` on every OS before matching.

Inside `yt/`, two exact-file exceptions are not never-touch and need the
owner's code like any other refusal:

- an old render named `*.rN.mp4` (N digits) outside `yt/meta/`
- a file listed in the verified-upload allowlist that passes live checks.
  Allowlist path: `CHAOS_YT_VERIFIED_DELETE` (must be owner-only mode `0600`
  and owned by the current user) or else
  `~/.config/chaos-engine/yt-verified-delete.txt` under the same owner-only
  rule. The source used is logged. Each line is
  `absolute/path.mp4 <11-char-video-id> <sha256>`. At `request_code` and
  `check` time the guard requires: (1) exact path with no `..` and no
  symlink components; (2) `realpath(path)` equals the normalized listed
  path, lies under the `yt` root, and is not under `yt/meta`; (3) file
  sha256 matches the entry; (4) YouTube oEmbed
  (`/oembed?url=...watch?v=<id>&format=json`) returns HTTP 200 **and** a
  JSON body with a non-empty `author_name` (status alone is not enough).
  Optional `CHAOS_YT_EXPECTED_AUTHORS` (comma-separated oEmbed
  `author_name` values) binds the unlock to those channels; when unset,
  any non-empty author counts. Results are cached under state: positives
  and definitive HTTP 4xx (including **403 = private / unlisted-private**,
  not a box IP block — public ids still return 200 from the same host)
  use a long TTL; network errors and HTTP 5xx use a short negative TTL so
  a brief outage does not lock public files for a day. A warm **positive**
  cache hit still re-checks the stored non-empty `author` against the
  current `CHAOS_YT_EXPECTED_AUTHORS` bind (bare `ok: true` is never enough);
  malformed cache entries (`expires` / `ok` / types) are treated as misses
  and never raise into `never_touch`. Private videos stay locked without an
  owner YouTube Data API credential (none required for public proof).
  noembed and thumbnail checks are not used: noembed proxies oEmbed, and
  private thumbs look like missing. Globs, directories, escapes, and
  malformed proofs are ignored. The allowlist is local/env-only; never
  commit real paths or titles. Env override cannot widen unlocks without
  those checks.

`yt/` itself, `yt/meta/**`, and any unlisted or unverified yt file stay
never-touch with no code override. `wt-relblock`, `wt-ls` and `ce-src-*` use
the owner-code flow too.

### Doctor

- `delete-guard: pass|fail`: the hook calls this module and `tool.py`
  exposes `delete-check`. A fail fails doctor.
- `backup-remote: pass|warn`: advisory only. Lists workspaces (the project,
  `.chaos-engine-state/backup-workspaces.txt`, `CHAOS_BACKUP_WORKSPACES`)
  that have no remote, no upstream, unpushed commits, or non-CE uncommitted
  files. Consumer mode and dirt that is only under `.chaos-engine/` are
  silent (the harness hides its own state on purpose).

- `backups-watch: pass|warn`: advisory only. Documents the optional
  backups-directory watcher ([backups_watch.py](../../runtime/backups_watch.py)).
  Doctor never starts it. Start by hand:
  `python3 .chaos-engine/tool.py backups-watch --path <backups-root>`
  (or set `CHAOS_BACKUPS_WATCH_PATH`). Uses `inotifywait` when installed,
  otherwise a poll loop. Logs JSON lines to
  `~/.local/state/chaos-engine/backups-watch.log` with timestamp, event,
  path, watcher pid/cmdline, and agent env when present. Tests may call
  `tool.py backups-watch --self-test` or `--once --force-poll`; they must
  not leave a daemon running.

### Lessons

- **Backup dir = push to remote before parking.** A folder under a local
  backups parking directory that has never been pushed (or copied to a
  verified remote) is not a backup — it is a single copy. Push or sync it
  before ending the session. Unpushed backup folders surface as a
  `backup-remote: warn` (or an explicit warning in the parking checklist);
  do not treat "it is under backups/" as durable. Incident 2026-10-29: an
  unpushed `designer-cleanup-*` parking folder vanished with no delete-guard
  log because a raw `mv`/`rm` path had bypassed the old shell-word trigger.

### Reviewer scratch (L78)

Create reviewer copies with `scripts/ci/review_scratch.py` (`archive` under
temp, or `detach` at a pushed sha). Dirty linked worktrees need an owner
delete code (Ev: review-7661).

## Delete-check discipline (D5)

Field lesson: never delete outside ChaosEngine's delete-check. Generic CE rule;
project-specific allowlists stay in the delete-guard implementation and its
dedicated reference.

### Rule

Before every `rm` / `unlink` / `git clean` / `find -delete` / `rmtree` / moving
data out of a workspace:

1. Install ChaosEngine in **that** worktree (not only a sibling checkout).
2. Run `python3 .chaos-engine/install.py doctor --project . --agent-summary`
   until it reports `pass` (including `delete-guard: pass`).
3. Run `python3 .chaos-engine/tool.py delete-check <paths>` (or
   `--command "…"`).
4. **Stop on refusal.** Do not route around with a variable, `xargs`, a wrapper
   script, or a renamed command.
5. Prefer commit+push first, or `cp -a` to a backups directory outside the worktree and get owner
   OK. Owner override is only `--request-code` → the owner pastes the one-use
   code in chat. An agent-relayed code is not approval. After that paste,
   run `tool.py delete-check` with `CHAOS_DELETE_ACK` when the host refuses
   `--code` on argv, and spend the code on the same invocation as
   `--command 'rm …'` because the code is one-use.

Hookless bots load this via [bot entry](../bot-entry.md) (`references/bot-entry.md`). Implementation detail:
[delete guard](../execution-workflows.md#delete-guard).

### Why

Lesson: backup dir = push (a local backup is not safe until remote-backed).

Cleanup that used a bare `rm -rf` in a worktree with no CE overlay bypassed the
guard entirely. `rm -rf` is the POSIX example of a delete. The OS-neutral rule
on every host is `tool.py delete-check` before the delete (`Remove-Item -Recurse -Force`
on Windows is the same check). Doctor + delete-check in the **same** tree is the only safe
path.

- **Remote backup check & archival first:** exit-`0` syncs can skip excluded paths; verify destination files remotely before cleanup and prefer reversible repo archival over deletion.

### Check

- Doctor row `delete-guard: pass`.
- Adversarial: attempt delete of a modified, uncommitted path → refusal.
- Never-touch paths refuse even with a code.

### Follow-up (owned elsewhere)

Verified-upload unlocks, allowlist hardening, and `delete_guard.py` changes are
owned by the dedicated delete-guard PR stream. Do **not** edit
`delete_guard.py`, `references/delete-guard.md`, or
`tests/scripts/test_chaos_engine_delete_guard_7251.py` from a lessons PR.

### Cross-repo split backup check

Before deleting decoupled files, run `.chaos-engine/runtime/skill_overlay.py --verify-backup <paths...> --backup-root <overlay>` and `--validate-import-manifest <manifest.json>` to confirm regular-file SHA-256 parity at the destination before requesting a delete code.

### Backup verification
- Confirm exact target, owner approval, and destination parity before delete (`git bundle verify` + scratch restore, not exit-0 alone); prefer reversible archive/rename, dry-run batch scripts, and inspect state before retry.
