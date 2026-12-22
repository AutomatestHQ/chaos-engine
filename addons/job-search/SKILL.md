---
name: job-search
description: Use when searching for a role, choosing the application channel (email, LinkedIn, or ATS), or drafting one application.
license: MIT
---

# Job search

Find roles, choose a channel, draft one application. Send/share: [outbound-send.md](../../harness/references/work-github-playbook.md#outbound-send).

**Applicant profile (private):** identity, education, experience, form defaults, cover-letter priorities, title exclusions, base country, remote rule, seniority, excluded regions, currency, tracker paths stay in a **private per-user store**. Keep out of this skill tree.

Evidence: [RETRO-job-search.md](references/RETRO-job-search.md) ([reflection](references/reflection.md)).

Before search/draft:

```bash
python3 .chaos-engine/tool.py retrieve --store graphify "job search guest API recruiter posts"
python3 .chaos-engine/tool.py retrieve --store mempalace "job search guest API recruiter posts"
python3 addons/job-search/scripts/check_abstraction.py
```

Record `retrieve: used|skipped(<reason>)`.

## Cards

| Work | Load |
| --- | --- |
| Find openings | [Search process](references/channels.md#search-process), [browser](references/browser.md), [approval-gate](references/approval-gate.md), [tracker](references/tracker.md), [gate](references/gate.md), [lessons](references/lessons.md) |
| Draft / apply | [apply-steps](references/apply-steps.md), [ats-scorecard](references/ats-scorecard.md), [research](references/research.md), [template](references/template.md), [gate](references/gate.md) |

## Channels

Route via [channels](references/channels.md). Email: CV attached to an address on the official posting. LinkedIn: prefer Easy Apply. Forms: leave optional demographics at prefer not to say unless the user chose. Detail: [channels](references/channels.md).

## Iron rules

- Never confirm a LinkedIn share-profile dialog without explicit user approval.
- Never wheel-scroll-loop LinkedIn feeds; use End / Page Down ([browser](references/browser.md)).
- Never invent eligibility or remote status; quote Fit Flags; mark unverified.
- Never put applicant identity, contacts, employers, or personal stats into this skill tree.
- Distinct contacts or channels are separate drafts. Draft-scope is not send permission.
- Two independent reviewers each PASS the exact final text; neither is the writer. Review PASS is not a send license.
- Read Sent after a send. Search Sent before any resend.
- Never invent achievements, features, or metrics.
- Tracker is a cache; read back after every write.
- Run [check_abstraction.py](scripts/check_abstraction.py) before claiming the tree is clean.
- Live exams and form-fill-as-the-applicant work: [ethics card](../../harness/companions/ethics-card.md).
