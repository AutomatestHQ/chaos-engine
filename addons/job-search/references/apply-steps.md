# Job apply steps

The 13-step procedure for [Apply](../SKILL.md#cards). Send authority stays in [outbound-send.md](../../../harness/references/work-github-playbook.md#outbound-send).

Before drafting, run:

```bash
python3 .chaos-engine/tool.py retrieve --store graphify "job apply cover letter posting"
python3 .chaos-engine/tool.py retrieve --store mempalace "job apply cover letter posting"
```

Record `retrieve: used|skipped(<reason>)` in the task receipt. Then run the
abstraction self-check on this skill directory
([check_abstraction.py](../scripts/check_abstraction.py)) and the offline
posting check ([check_posting.py](../scripts/check_posting.py)) on the saved
post text:

```bash
python3 addons/job-search/scripts/check_abstraction.py
python3 addons/job-search/scripts/check_posting.py path/to/posting.txt
```

## Stop conditions

Run `check_posting.py` before any free-text draft. Attach its output to the review packet. The reviewer still reads the application form's rules. Three stops:

1. **AI-prohibited.** The posting or form says answers must be the applicant's own words (for example "do not use AI", "must be your own words", "AI-generated answers will be rejected"). Do not draft the free-text answers. Tell the owner: "This posting forbids AI-assisted answers. I will not draft those answers. This route stays unsubmitted until you supply the words."
2. **Recording-only.** The question needs a video, a voice recording, or a recorded answer. Give the owner a script and stop. Tell the owner: "This question needs your own recording. Here is a script. I will not synthesise an avatar, a cloned voice, or a pre-recorded stand-in in your name." When a posting is both AI-prohibited and recording-only, treat recording-only as the stricter stop and report both hits.
3. **Different-route re-apply.** Company + role + route is the duplicate key ([tracker](tracker.md)). A second route to the same company and role is a new application only when the owner asked and the new row says `reapply: owner-requested`. Otherwise tell the owner: "This company and role already have a row on another route. I will not add it unless you ask and the row says reapply: owner-requested."

## Process

1. **Open each link in a NEW tab**, read-only (no Apply, message, save, or
   reaction). Resolve short links (for example lnkd.in — often a feed post, not
   a job page). Save **verbatim post text** plus location/remote stance (quote
   it; "not mentioned" means no remote), apply route, poster domain, openings,
   years, and must-haves into the run folder so drafting never re-opens the page.
2. **Classify and triage fit** before any drafting: feed post / job page / form /
   ATS, and apply route (email / form URL / ATS / Easy Apply). Report
   `fit: OK | STRETCH (<reasons>) | NO-GO (<reason>)` and wait when any of these
   hold: onsite outside the candidate's base country; prefers local candidates /
   existing work permit / in-country domain experience; remote limited to another
   country. Offer to draft anyway after the user decides.
3. **Extract** role title, hiring/payroll company vs end client, location
   options, contract type/length, experience range, openings, must-haves, the
   apply route, and required application fields (location preference, notice
   period, expected salary, and similar).
4. **Gap check** JD skills vs CV + project READMEs; list gaps to the user; never
   claim them. Flag other constraints (mandatory domain experience, on-site city,
   contract length, salary omitted).
5. **Fill known fields** from the private applicant profile + CV first. Ask
   **all remaining required unknowns in one multi-step question card**
   (allowCustom on; label estimates as such). Offer safe defaults such as
   "Negotiable" / "Leave it out".
6. **Pick the CV**: newest verified version; check it against standing identity
   facts in the private profile before attaching. Lead later copy with
   user-ranked priorities from that profile; omit titles the user excluded and
   flag CV conflicts.
7. **Draft, then the send rule** (email path). An email that needs an attachment
   becomes a draft in the user's own mailbox with the PDF attached. Default is
   draft only. A recorded owner standing send permission that names the channel
   class may send only after the shared gate passes on the exact final text.
   For non-home-country roles, state base country and that they seek a remote
   role near the top of the body.
7b. **Forms path:** fill known fields → screenshot the filled form → get an
    explicit "yes" unless the standing permission names this form channel →
    submit exactly once → capture confirmation text + screenshot
    + any application ID. Duplicate required fields: reuse the first value only
    if required; else leave blank. Missing checkbox option: tick Other and type
    the value. Single-page forms may have no Next; trust viewport capture and
    scroll-check.
8. **Iterate on feedback**: replace the draft so exactly one draft remains;
   report the draft id.
9. **Fact gate on every claim**: verify each number/claim against a live source
   (merged PRs, repo stars, project README) or the CV; replace vague figures
   with a verified number + source; tie projects only to README-stated features;
   drop unsupported wording; flag anything unverified.
10. **Respect exclusions** the user states (titles to omit, topics such as
    domain gaps, prices, client names). Note when the attached CV still contains
    excluded items.
11. **Deliver** the final body in chat plus 1–3 "check before sending" notes
    (for example payroll vendor vs client wording, soft claims).
12. **Update the application ledger** after every state change (one row per
    application: role | source link | route | fit flags | status
    read/flagged/drafted/submitted | draft id or app ID | date). Report it at
    the end.
13. **One browser worker at a time.** Queue posting reads and form fills
    serially; leave a half-filled form tab open (draft auto-saved) while reading
    other postings; acknowledge new links immediately and add them to the queue.

Detail cards: [research](research.md),
[template](template.md), [gate](gate.md),
[lessons](lessons.md).

## Hard rules

- A recorded standing order changes which drafts are produced, inside the scope that order names. The scope text stays in the private store. A draft-scope order is not a send permission.
- Distinct contacts or channels are separate drafts.
- The remote ask goes in the subject and in the body.
- Two independent reviewers must each record PASS on the exact final text, and neither reviewer is the writer. If the text changes, re-review. A review sign-off is not a send license. Read the Sent folder back after a send. The checklist is [outbound-send.md](../../../harness/references/work-github-playbook.md#outbound-send).
- Public-by-link happens through the browser share dialog and is confirmed this turn. The agent does not publish.
- After two identical ATS verification errors, stop and draft the next channel. Do not submit it.
- The ledger is a cache. Read the tracker back after every write. The sheet location stays in the private store.
- Search the Sent folder before any resend.
- Cover letters and emails do not use founder or CEO titles, client names, or tool claims that are not in the CV or a project README.
- Default is draft only. A recorded owner standing send permission that names the channel class may send only after the shared gate passes on the exact final text. A form submit the permission did not name still needs an explicit yes.
- Application forms stay allowed. A hiring quiz or answer-on-your-own assessment is person-only: do not sit it and do not feed answers live ([ethics card](../../../harness/companions/ethics-card.md)).
- Never invent achievements, features, or metrics.
- Never put applicant names, emails, phones, employers, or personal stats into
  this skill tree; keep them in the private per-user applicant profile / live
  draft / vault only.
- Payroll vendor vs end client: use "with" (not "at") when the vendor only runs
  payroll.
- Include salary only when the posting asks; otherwise omit or mark Negotiable.
- Run [check_abstraction.py](../scripts/check_abstraction.py) before claiming the skill content is clean.
