# Tracker hygiene

One row per opening:

| Field | Rule |
| --- | --- |
| Stable ID | Deterministic per opening (job id or post share id) |
| Status | Found / Applied / Not applied / … — Found at discovery; Applied only after real send/submit |
| Source permalink | Channel B post permalink or job page URL (not only a short link) |
| Contact | Recruiter / apply email when present (live tracker only — never in this skill) |
| Apply method | email / external form / ATS / Easy Apply (usually out of scope for this skill) |
| Route | Channel used for this row: email, Easy Apply, or company form |
| Fit flags | Verbatim eligibility / region / work-mode notes |
| Reapply | `reapply: owner-requested` only when the owner asked for another route |

The ledger is a cache of this tracker. Read back after every write. The sheet location stays in the private store. Before adding a row, search for the same agency +
contact + client to avoid double-apply on repeat postings.

Duplicate key is `company + role + route`. Two rows with the same company, role, and route fail [tracker_lint.py](../scripts/tracker_lint.py). The same company and role on a different route is allowed only when the new row carries `reapply: owner-requested`. Without that marker the lint fails. A different route is not a new opening by itself.
