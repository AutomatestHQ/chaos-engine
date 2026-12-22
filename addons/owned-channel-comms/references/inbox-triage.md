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


## Send Record And Duplicate Guard

- Before replying, re-check that nobody already replied (including a teammate or an earlier run) and that you are in the right thread.
- Record what was sent (thread id, time in the owner's zone, text) so a retry after an interruption never double-sends.
- Payment proofs, payment questions, complaints, refunds, and unclear messages go to the owner.
- A message that says the sender's employer forbids AI help gets no AI-written content; hand it to the owner.
- A public post or public profile is not permission to message or email someone; follow the owner's standing rule for that channel.
