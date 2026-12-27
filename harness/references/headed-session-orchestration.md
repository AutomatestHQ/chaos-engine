# Headed session orchestration

On-demand reference for an orchestrator that delegates tasks to **visible, headed** agent CLI sessions on the owner's workstation, so the owner can watch and track each one. Generic pattern only; owner-specific bindings (which workstation, which launcher path) stay in the owner's private brain. Spec and stuck-point details: epic #1349. Remote headed launcher design: AutomatestHQ/chaos-control#253.

## 1. When and how to delegate

- When there are multiple tasks, the orchestrator delegates each task to its own headed terminal session and only does what those sessions cannot do. Anything it does itself, it then teaches the sessions and distills upstream.
- Each session runs the agent CLI interactively with its autonomous flag (for example `grok --yolo`, or `agy --dangerously-skip-permissions`), on the smartest available model, at the highest reasoning effort, at normal speed.
- One tmux session per task, named `gs-<name>`, shown in a desktop terminal window attached to it (`gnome-terminal -- tmux attach -t gs-<name>` on a Linux desktop).
- Give each session a self-contained brief file: goal, inputs, standing rules, done condition, and the report path.

## 2. Launching

- Do not pass the brief as a CLI argument. On the first run in a new working directory, a first-run or folder-trust prompt can consume it and the session starts with no task.
- Use `scripts/agents/launch_headed_session.sh <name> <workdir> <brief-file>` (repo-only; starts the CLI with no brief, waits for the TUI ready marker such as `always-approve` with timeout -> `LAUNCH_TIMEOUT`, pastes via tmux buffer + Enter, and verifies delivery -> `BRIEF_DELIVERED` or `BRIEF_NOT_SEEN`).
- Before launching another session, check host load (`load1 > cores` -> `LOAD_HIGH`) and running `gs-*` sessions against `CE_MAX_HEADED_SESSIONS` (default `3`, tune via env or `--max-sessions` -> `CAP_REACHED`). If high or capped, wait; never kill, pause, or restart a running GPU/ASR job to make room.
- Keep a dated `.bak` copy before changing an existing launcher (`cp ~/orchestrator/launch.sh ~/orchestrator/launch.sh.bak-$(date +%F)`).

## 3. Tracking & report convention

- Track every delegated session with `python3 scripts/agents/headed_session_status.py --reports-dir <dir>` (repo-only; lists `gs-*` sessions, unchanged-pane minutes, host load, and `BLOCKED:` markers).
- Each session writes `reports/<name>.md` and checkpoints progress after every unit of work so a relaunch after a CLI turn limit resumes without repeating side effects. Judge state from pane capture + report, never the window title.

```markdown
# Session Report: <name>
- Task: <goal>
- Started: <UTC ISO>
- State: running | done | BLOCKED: <site> <reason>
- Steps done:
  - [x] <unit> (<link/evidence>)
- Unblocked by: <none | action>
- Lesson learned: <rule to distill>
```

## 4. Stuck sessions

First check **host load**: a slow step under high load (`load1 > cores`) is not stuck by itself. A session is stuck when its pane is unchanged for `N` minutes (default `10`; lower for interactive tasks) while host load is normal, it shows a `BLOCKED:` line, the same error repeats (e.g. 3x), it waits on an interactive prompt it cannot answer, or the launcher reported `LAUNCH_TIMEOUT` / `BRIEF_NOT_SEEN`.

Loop (owner rule, pre-authorized for all delegated tasks):

1. **Help** the session get unstuck: inspect the pane, find the root cause, and paste the missing instruction via tmux buffer.
2. **Teach** it how to unblock itself next time, and record the rule in its report.
3. **Distill** the lesson upstream.
4. If the orchestrator **cannot** unblock it: `tmux kill-session -t gs-<name>`, do the work itself without asking, work out how future sessions can do that step alone, and distill that too.

Distilling a stuck-session lesson means opening a **self-contained GitHub epic** in this repository with symptoms, root causes, fixes, acceptance criteria, and tasks.

## 5. Owner-only inputs, browser attach & workstation hygiene

- **Delete codes:** print `realpath`-expanded literal absolute paths first, request the code, and wait for the owner to type it into that session's own terminal (relayed codes never count). Never use `$(...)`, backticks, `$VAR`, pipes, `xargs`, `bash -c`, or `eval`.
- **Sign-in (autofill-only):** accept only the browser's saved-password autofill suggestion; never read, reveal, or type passwords or open password managers/credential DBs. After **one** failed autofill (stale password), 2FA, captcha, or no saved login, write `BLOCKED: <site> <reason>` to both pane and `reports/<name>.md` and stop. Sites without saved logins (e.g. Hacker News) are staged for the owner. Always confirm live signed-in identity before posting.
- **Live browser attach (`DevToolsActivePort`):** detect before attaching:
  ```bash
  if [ -s "$profile_dir/DevToolsActivePort" ]; then
    port="$(head -n 1 "$profile_dir/DevToolsActivePort")"
    curl -fsS "http://127.0.0.1:${port}/json/version" >/dev/null && echo "ATTACH_READY port=$port"
  else
    echo "BLOCKED: browser DevToolsActivePort missing (live attach not enabled)"
  fi
  ```
  Fallback order: (1) never kill or restart the owner's running browser; (2) drive the visible headed window via desktop automation if allowed; (3) write `BLOCKED:` and stop. Opt-in setup: launch the browser with `--remote-debugging-port=9222 --user-data-dir=<profile>` on localhost only.
- **Desktop & UI discipline:** serialize window activation, clipboard set, and paste across parallel sessions with a single `flock` lock file (`CE_DESKTOP_LOCK`); prefer accessible names / visual grounding over fixed coordinates and re-screenshot after every click; detect platform owner-identity gates (e.g. channel phone verification for custom thumbnails) and hand off without retrying; freeze CSS keyframe animations at final state before headless screenshots; keep long GPU/CPU jobs resume-safe (skip finished items, clear caches per item, wait for cool-down instead of touching foreign jobs).

## 6. Closing a session

When a session is done **and** has cleaned up after itself (report written, temporary files removed or listed for the owner's delete approval, branches and worktrees tidied), the orchestrator ends it: `tmux kill-session -t gs-<name>` and closes its terminal window. Do not kill a session that is still working or has not written its report.

## 7. Checklist for one delegated task

- [ ] Brief written and self-contained.
- [ ] Load and session count checked; session launched headed; brief pasted after the ready marker and verified.
- [ ] Session tracked until its report says done.
- [ ] Any stuck point helped, taught and distilled (or taken over and distilled).
- [ ] Report read and claims verified against live state.
- [ ] Cleanup confirmed, then session and window closed.
