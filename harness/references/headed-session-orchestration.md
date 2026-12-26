# Headed session orchestration

On-demand reference for an orchestrator that delegates tasks to **visible, headed** agent CLI sessions on the owner's workstation, so the owner can watch and track each one. Generic pattern only; owner-specific bindings (which workstation, which launcher path) stay in the owner's private brain. Spec and stuck-point details: epic #1349. Remote headed launcher design: AutomatestHQ/chaos-control#253.

## 1. When and how to delegate

- When there are multiple tasks, the orchestrator delegates each task to its own headed terminal session and only does what those sessions cannot do. Anything it does itself, it then teaches the sessions and distills upstream.
- Each session runs the agent CLI interactively with its autonomous flag (for example `grok --yolo`, or `agy --dangerously-skip-permissions`), on the smartest available model, at the highest reasoning effort, at normal speed.
- One tmux session per task, named `gs-<name>`, shown in a desktop terminal window attached to it (`gnome-terminal -- tmux attach -t gs-<name>` on a Linux desktop).
- Give each session a self-contained brief file: goal, inputs, standing rules, done condition, and the report path.

## 2. Launching

- Do not pass the brief as a CLI argument. On the first run in a new working directory, a first-run or folder-trust prompt can consume it and the session starts with no task.
- Start the CLI with no brief, wait until the TUI shows its ready marker, then paste the brief through a tmux buffer (bracketed paste) and press Enter. Capture the pane to verify the brief arrived.
- Before launching another session, check host load and how many `gs-*` sessions are running. If load is above the core count or the session cap is reached, wait. Never stop a running job to make room.
- Keep a dated `.bak` copy before changing an existing launcher.

## 3. Tracking

- Track every delegated session: name, task, brief, start time, and state.
- Each session writes a report (for example `reports/<name>.md`) with what it did, exact links, `BLOCKED:` lines, and what is left for the owner. It checkpoints progress to that report after every unit of work, so a relaunch after a turn limit resumes without repeating side effects.
- Judge state from the pane capture plus the report, not from the window title.

## 4. Stuck sessions

A session is stuck when its pane is unchanged for several minutes while host load is normal, it shows a `BLOCKED:` line, the same error repeats, it waits on a prompt it cannot answer, or the launcher reported that the brief was not delivered.

Loop (owner rule, pre-authorized for all delegated tasks):

1. **Help** the session get unstuck: inspect the pane, find the root cause, and paste the missing instruction.
2. **Teach** it how to unblock itself next time, and record the rule in its report.
3. **Distill** the lesson upstream.
4. If the orchestrator **cannot** unblock it: kill the session, do the work itself without asking, work out how future sessions can do that step alone, and distill that too.

Distilling a stuck-session lesson means opening a **self-contained GitHub epic** in this repository with the symptoms, root causes, fixes, acceptance criteria and tasks.

## 5. Owner-only inputs

- **Delete codes:** the owner types or pastes a delete-guard code directly into that session's own terminal. Codes are never relayed through chat or another agent, and a relayed code is not approval. Codes are bound to exact paths and expire, so request one only after the final path list is frozen. Use literal absolute paths in both the check and the delete command; no `$(...)`, backticks, variables, pipes or `xargs`.
- **Sign-in:** a session signs in only by accepting the browser's own saved-password autofill suggestion. It never reads, reveals or types a password, and never opens the password manager or the browser credential store. After one failed autofill, or on 2FA or a captcha, it writes `BLOCKED: <site> <reason>` to its pane and report and stops.

## 6. Closing a session

When a session is done **and** has cleaned up after itself (report written, temporary files removed or listed for the owner's delete approval, branches and worktrees tidied), the orchestrator ends it: `tmux kill-session -t gs-<name>` and closes its terminal window. Do not kill a session that is still working or has not written its report.

## 7. Checklist for one delegated task

- [ ] Brief written and self-contained.
- [ ] Load and session count checked; session launched headed; brief pasted after the ready marker and verified.
- [ ] Session tracked until its report says done.
- [ ] Any stuck point helped, taught and distilled (or taken over and distilled).
- [ ] Report read and claims verified against live state.
- [ ] Cleanup confirmed, then session and window closed.
