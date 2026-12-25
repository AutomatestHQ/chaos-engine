---
name: inbox-triage
description: Classify and triage inbound messages on owned channels into four classes.
---

# Inbox triage

## Rule

Load the entire message thread before classifying. Never classify based on the last
message alone.

## Classes

Class every inbound item into exactly one of:

| Class | Action |
|---|---|
| `answered` | Mark resolved; no further action needed. |
| `needs-reply` | Draft a reply using the active voice profile; hold for owner confirmation per [outbound-send.md](../../../harness/references/work-github-playbook.md#outbound-send). |
| `wrong-automated-answer` | Draft a correction that replaces the wrong automated response; hold for owner confirmation. |
| `spam` | Flag or discard; no reply required. |

## Drafting corrections

For `wrong-automated-answer`:
1. Identify what the automated system got wrong.
2. Draft the correct response using the active voice profile.
3. Never auto-send — owner authority is required per [outbound-send.md](../../../harness/references/work-github-playbook.md#outbound-send).

## Owner to-do

Always finish with an explicit `## Owner to-do` section listing items only the
owner can execute, such as:

- Confirm and approve drafted replies.
- Approve or override automated responses.
- Escalate issues outside bot scope.
- Update voice profile or channel configuration.

## Double-send guard

Reload the thread right before send and pass `--thread-id` and `--recent-sends-json` to `scripts/preflight.py` so duplicate thread replies fail with `double-send`.

- Log thread ID, owner-zone timestamp, and sent text so retries never double-send; escalate payments, refunds, complaints, and employer AI-ban notices to the owner; public profiles are not cold-outreach permission.
