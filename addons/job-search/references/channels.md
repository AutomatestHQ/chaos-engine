# Two-channel discovery

## Channel A — guest jobs API (seed)

- Endpoint shape: `jobs-guest/jobs/api/seeMoreJobPostings/search` with
  `f_WT=2` for remote.
- No login required; cheapest first pass.
- Limitation: "remote" ≈ remote within the posting's country. Combine with
  outside-home-country rules; filter on **stated eligible countries** early.
- Output: seed IDs / titles / locations only — not final eligibility.

## Channel B — recruiter posts (email / external apply)

- Hiring posts ("send CV to …") are where email-apply and many external-apply
  roles live.
- Posts search UI does not reliably expose stable permalinks.
- Permalink path: poster profile → Activity → Posts → Copy link to post →
  `posts/{slug}-share-{id}`.
- Tracker primary URL = that permalink; short links are secondary.

## Order of work

1. Seed via Channel A.
2. Budget Channel B from the start (do not wait until Channel A is empty).
3. Eligibility-first filter on both channels before deep reading.

## Search process

Load when the deliverable is find job openings (guest jobs API, recruiter posts, external apply URLs) before apply/draft work.

1. **Two-channel discovery**
   - **Channel A — guest jobs API seed:** LinkedIn guest endpoint `jobs-guest/jobs/api/seeMoreJobPostings/search` with `f_WT=2` (remote) works without login. Treat it as a seed list only. The remote flag usually means remote within the posting's country; combine with the candidate's "outside home country" rule and filter early on stated eligible countries, not the remote flag alone.
   - **Channel B — recruiter posts:** email-apply and external-apply roles often live in hiring posts. Posts search results rarely expose stable permalinks. Open the poster's profile → Activity → Posts, then use Copy link to post for a `posts/{slug}-share-{id}` permalink. Store that permalink as the primary tracker URL; short links (for example lnkd.in) are secondary references only.
2. **Eligibility-first filter.** Extract nationality / residency / country-list lines verbatim into Fit Flags. Do not drop a role silently; mark it. Before adding a row, check the tracker for the same agency + contact + client to avoid double-apply on repeat postings.
3. **Verify work mode on the job page.** Listing cards and snippets can disagree with the current job page. The job detail page — and ideally the employer's external apply page — is the source of truth. Record work mode as `unverified` when sources disagree; never claim remote eligibility in the tracker or a later cover letter until the employer page confirms it.
4. **Browser scroll: End / Page Down, never wheel loops.** On infinite feeds and search results, repeated mouse-wheel scroll hangs the remote desktop browser. Prefer the End key or Page Down, wait briefly, extract in batches. See [browser](browser.md).
5. **Share-profile apply dialog = write step.** Do not confirm it. Follow [approval-gate](approval-gate.md) and outbound-send. Read the external URL without applying when the user has not approved the share.
6. **Tracker hygiene.** One row per opening: stable ID | status (Found / Applied / Not applied / ...) | source permalink | contact | apply method | fit flags. Add rows as Found at discovery; move to Applied only after an actual send/submit with read-back verification. Read back after every write to the tracker.
7. **Hand off to Apply** only for roles that pass eligibility and verified work mode and that the user wants drafted or submitted. Apply procedure lives in [apply-steps](apply-steps.md).
