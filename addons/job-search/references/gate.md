# Gate checklist

Search and apply stay separate checks. One file, not two copies.

## Search (before handing search results over)

- [ ] Both channels considered (guest API seed + recruiter posts), or Channel B
      explicitly skipped with a reason.
- [ ] Eligibility lines captured verbatim in Fit Flags; no silent drops.
- [ ] Work mode verified on the job (or employer) page; disagreements marked
      `unverified`; no remote claim without confirmation.
- [ ] Tracker rows use stable IDs + permalinks; status Found until real apply;
      read-back after writes; duplicate agency/contact/client checked.
- [ ] Browser used End / Page Down (no wheel-scroll loops).
- [ ] No share-profile dialog confirmed without explicit user approval.
- [ ] Nothing personal written into this skill tree; private per-user store only.
- [ ] Abstraction check passes ([check_abstraction.py](../scripts/check_abstraction.py)).

## Apply (before handing a draft over)

- [ ] Read the application form's rules. Attach `check_posting.py` output. Stop on AI-prohibited or recording-only before drafting.
- [ ] Fit triaged; STRETCH/NO-GO flags reported to the user before drafting.
- [ ] Abroad / non-home-country role: base country + remote intent stated near the top.
- [ ] JD gaps listed to the user; none claimed in the draft.
- [ ] All 10 research criteria met (map each to a line in the draft).
- [ ] Every fact has a live or CV source; no vague numbers; unsupported wording removed.
- [ ] User priority order followed; omitted titles absent; CV conflicts flagged.
- [ ] Payroll vendor vs end client worded correctly ("with", not "at", when the vendor only runs payroll).
- [ ] User exclusions honoured in the body.
- [ ] Forms (if used): all required filled; screenshot shown; explicit yes unless the standing permission names this form channel; one submit; confirmation + ID captured.
- [ ] Exactly one email draft exists when the route is email. Default is draft only. A recorded owner standing send permission that names the channel class may send only after the shared gate passes on the exact final text. See [outbound-send.md](../../../harness/references/work-github-playbook.md#outbound-send).
- [ ] Application ledger updated, then read back. The ledger is a cache of the tracker.
- [ ] Distinct contacts or channels are separate rows.
- [ ] Remote ask is in the subject and the body when the role is remote.
- [ ] Two independent reviewers each recorded PASS, neither is the writer, a single signature is present, and Sent is read back after a send the rule allowed. Authorization evidence is a recorded id, not a bare flag.
- [ ] Public-by-link used the share dialog and was confirmed this turn.
- [ ] Sent folder searched before any resend.
- [ ] Cover letter has no founder/CEO title, no client name, and no unsourced tool claim.
- [ ] Applicant profile reads/writes stayed in the private per-user store (nothing personal added to this skill tree).
- [ ] Abstraction check on the skill tree still passes ([check_abstraction.py](../scripts/check_abstraction.py)).
