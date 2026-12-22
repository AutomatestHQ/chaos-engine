## Windows mobile start

Use this recipe for an Android emulator plus Appium on Windows. The same
session on Linux can use the host tools directly. A missing prerequisite is a
one-line failure, not a skip and not a hang.

### Bounded prerequisite checks

Run each check with its own timeout. Do not poll forever.

```bash
adb devices -l
# timeout 15s; a missing or unauthorized device stops the session
```

```bash
curl --max-time 10 -fsS http://127.0.0.1:4723/status
# timeout 10s; Appium must already be listening
```

```bash
java -version
mvn -version
gradle -version
# each invocation is one shot; a missing tool prints its own error and stops
```

A wrapper that waits uses a deadline, for example
`tool.py job wait <name> --timeout 60`, or a counted loop that exits when the
deadline passes. See [durable jobs](../durable-jobs.md).

### Fail loud on Linux-only tools

`getent`, `pgrep`, and `systemd-run` are Linux tools. On Windows and macOS
they must fail with one line and a non-zero status. They must not be skipped,
and they must not be treated as "no memory cap" or "no process".

```bash
case "$(uname -s)" in
  Linux) ;;
  *) echo "unsupported OS for getent/pgrep/systemd-run: $(uname -s)" >&2; exit 1 ;;
esac
```

A memory cap that cannot be applied is a failed start. Do not continue
without it.

### Git Bash path conversion

Set `MSYS2_ARG_CONV_EXCL` on the one command that must keep a Unix path.
Never export it for the whole shell. `MSYS2_ARG_CONV_EXCL="*"` breaks Maven's
launcher.

```bash
MSYS2_ARG_CONV_EXCL="--base-path" appium --base-path /
```

Other commands in the same script keep the default conversion.

## Test plan

Scope, in, out, and one mapping for every acceptance criterion.

### Risk register

Likelihood and impact are integers from 1 to 5. Level is likelihood times impact. A high impact (4 or 5) with no test is an owner decision, not a silent skip (`sdlc_flows.risk_register_gate`).

| Risk | Likelihood | Impact | Level | Minimum techniques | Test |
| --- | --- | --- | --- | --- | --- |
| | | | | | |

### Quality checklist

Mark each characteristic in or out. Names only. Do not quote a standard.

25010: functional suitability; performance efficiency; compatibility; interaction capability; reliability; security; maintainability; flexibility; safety.

25059 (AI system, when the subject is a model): functional correctness; robustness under input shift; controllability of the output; transparency of the decision.

### Requirement matrix

Embed the table from `sdlc_flows.traceability_matrix` (requirement, check, result).

### Techniques

Name the technique and the partition or boundary on each input-bearing check. See [test-design](../test-design.md).

## Completion report

What was tested, what ran, and what remains open. Do not write a pass for a check that did not run.

### Requirement matrix

Embed the table from `sdlc_flows.traceability_matrix`.

| Requirement | Check | Result |
| --- | --- | --- |
| | | |

### Not measured

State what was not run. A fixture scorecard is not a live campaign.

## Incident report

One defect. Observed, expected, and the evidence. The cause stays a hypothesis until a file and a SHA permalink or a reproduction confirm it.

### Record

| Field | Value |
| --- | --- |
| Observed | |
| Expected | |
| Evidence | |
| Cause | hypothesis, or `confirmed: <link>` |
| Impact | |

### Follow-up

The preventive check id, once one exists. A repeated defect type cannot start the next item without it (`task_ledger.defect_ratchet`).

## LSP-lite host proof

Date: 2026-11-28.

No host proved that PostToolUse stdout reaches the model. The host parity matrix
lists PostToolUse tool-output replacement as not proven for Claude Code, Codex,
Grok, Gemini, Copilot, OpenCode, Cursor, Antigravity, Grok Bot, and OpenBot.
This change did not run those hosts.

Hosts where delivery is not proved are unsupported, not pass. The post-edit
syntax advisory stays off. No hook was changed to emit it. There is no
environment switch that turns it on, because the check is not installed.

A later change may enable it only for a host with a recorded run showing the
advisory text in the next model turn. Until then the feature stays off.

## State files a gate reads (#367)

One row per `.chaos-engine-state` file a gate reads when it allows or denies.
The reader is `hooks/delegation_gate.py`, `hooks/guard.py`, or a module that
guard loads for that decision (`hooks/retrieve_justification.py`,
`runtime/owner_gate.py`, `runtime/phase_ledger.py`).

Agent-writable means a host Write or Edit tool can change the file. These
paths are project state, not a sealed store.

A **counter gate** is a gating file whose integer count decides allow or
deny. `tests/scripts/test_state_file_audit_367.py` calls the shipped review
gate for each counter-gate row: invalid JSON, valid JSON plus an unknown
field, and a lowered count. A missing `review-rounds.json` is zero rounds
until a round is recorded. If `review-rounds.jsonl` already has rounds, a
missing counter file does not pass.

| Path | Written by | Agent-writable via Write/Edit | Corrupt or foreign content |
| --- | --- | --- | --- |
| `.chaos-engine-state/delegation-receipt.json` | harness code (`delegation_gate.py record`) | yes | Missing, invalid JSON, or a non-object: `writer_block` denies and tells the caller to record a receipt. Extra keys are ignored when the required fields validate. There is no counter. |
| `.chaos-engine-state/delegation-outcomes.jsonl` | harness code (`delegation_gate.py outcome`) | yes | A bad line is skipped by `load_outcome_rows`. This file does not allow or deny a tool. There is no counter. |
| `.chaos-engine-state/review-rounds.json` | harness code (`record_review_round`) | yes | Counter gate. Invalid JSON or a payload without an integer `subjects` map: `check_review_chain` denies, names this file, and says to restore counts from `review-rounds.jsonl`. An unknown field is kept and the subject counts still apply. A count lower than the append-only log denies. A missing file with an empty log is zero rounds. |
| `.chaos-engine-state/review-rounds.jsonl` | harness code (`record_review_round`, append-only) | yes | Counter gate cross-check. One JSON object per recorded round (`subject`). A corrupt or foreign line: `check_review_chain` denies and names this file. An unknown field on a line still counts. Deleting lines does not lower the effective count while the JSON counter is still at least as high. |
| `.chaos-engine-state/learning-session/<session>.completion.json` | harness code (learning-session finalize) | yes | Invalid JSON is skipped. The file is not treated as a completed learning session. A missing file is not completion. |
| `.chaos-engine-state/out-of-scope-pull-requests.json` | harness code (owner prompt on `guard.py`) | yes | Invalid JSON, a non-object, or a missing `pullRequests` list: `out_of_scope_pull_request` is false, so the stop gate does not skip that pull request. Extra keys are ignored. There is no counter. |
| `.chaos-engine-state/open-pull-request.json` | harness code (`remember_open_pull_request`) | yes | Invalid JSON or a non-object: `_open_pull_request_reason` denies Stop, names this file, and says to remove the corrupt file so the harness can write a fresh one. A missing file does not demand a babysit. Extra keys are ignored when `active`, `state`, and `pullRequest` are valid. There is no counter. |
| `.chaos-engine-state/owner-gate.json` | harness code (`apply_owner_gate`) | yes | Invalid JSON: the recorded blocker is empty. A later matching owner artifact can still end the goal. Extra keys are ignored. There is no counter. |
| `.chaos-engine-state/retrieve-justification.json` | harness code (retrieve ledger) | yes | Invalid JSON or a non-object: `session_retrieve_gap` denies Stop, names this file, and says to remove the corrupt file so the harness can write a fresh one. A missing file leaves no session debt. Extra keys are ignored. There is no review counter. |
| `.chaos-engine-state/research-receipt.md` | both (agent writes the receipt; `receipt_shim` can write the sink) | yes | Unreadable or missing: the impact-edit gate does not treat the receipt as cover. This file is markdown, not a JSON counter. |
| `.chaos-engine-state/phase-ledger.json` | harness code (`phase_ledger.py`) | yes | Invalid JSON or a non-object: `_research_before_mutation_reason` denies the mutation, names this file, and says to remove the corrupt file so the harness can write a fresh one. A missing file leaves `session_triage` unset. Extra keys are ignored. A shorter `phases` list is accepted. There is no counter. |

## Client-name scrub (public repos)

Public remotes must not carry a client or engagement code name in branch
names, commit messages, PR bodies, or **added lines of a PR diff**. Load
markers from a **local** denylist only — never commit the real tokens.

### Configure

- Env: `CHAOS_ENGINE_CLIENT_NAME_DENYLIST=token1,token2`
- Or untracked file: `.chaos-engine-state/client-name-denylist.txt` (one token
  per line; `#` comments allowed). The state directory is gitignored.

When the denylist is empty / unset, the gate is a no-op. When it is set, the
gate **fails closed** on a match.

### Surfaces

1. Current branch name
2. Commit subjects/bodies since merge-base with the remote default branch
3. Open PR body for the current head (when `gh` can see one)
4. Added lines of `merge-base...HEAD` (unified diff `+` lines only; removals
   are ignored so scrub PRs that delete a marker are not blocked by `-` lines)

Library: [`client_name_scrub.py`](../../runtime/client_name_scrub.py). Overlay pre-push
calls it on live pushes. Tests inject a **synthetic** placeholder via env; they
must not embed real client markers.

### Related

Mobile-retro harness helpers: [mobile-retro-harness.md](../mobile-retro-harness.md).

## Mechanical helper

Performs deterministic, reversible, spec-exact work only, at the mechanical
capability level. Does not choose scope, architecture, or delegation. Stops on
ambiguity and returns it upward.

On-demand profiles are not roles and are not always-loaded router routes.
They are not a second policy authority. Load one only when the task asks for that lane.

- Designer: [chaos-engine/references/profiles/designer.md](../installer-program.md#designer-profile)
- Orchestrator: [chaos-engine/references/profiles/orchestrator.md](../profiles/orchestrator.md)

