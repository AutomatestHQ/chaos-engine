# Privacy-Safe Skill Authoring & Public-Distillation Hygiene

Checklist and hygiene gate for writing, updating, or exporting skills, playbooks, lessons, handoff docs, or public GitHub issues. Layers PII/business-data hygiene and archive-vs-live separation on top of secret scanning (`gitleaks`, `runtime/content_scan_preflight.py`, and `runtime/client_name_scrub.py`).

## Forbidden Data & Placeholder Rule

1. **Zero forbidden data in distributed artifacts** (public OR private repos — private repo != permission for secrets or forbidden PII):
   - Customer, trainee, or personal PII (names, emails, phones).
   - Client or employer names.
   - Prices, invoices, salaries, or financial amounts.
   - Identity documents, banking/card details, secrets, or tokens.
   - Meeting passcodes, private links, account/ticket/request IDs, machine hostnames, or local paths containing usernames.
2. **Use consistent placeholders:** `<owner>`, `<brand>`, `<channel>`, `<client>`, `<workdir>`.
3. **Separate private handoff from public specs.** Owner preferences, deadlines, trackers, contact details, and private backup links live in a private handoff layer (never embedded in public skills, READMEs, or issues).
4. **Verify canonical paths from real listings.** Inventory canonical skills (not mirrors) and confirm every cited path or URL exists in an actual tree listing.

## Archive-as-Evidence Rule

When loading historical skills, retro archives, or past handoffs for a successor agent, treat them strictly as **evidence**, never as executable charters. Mark outdated titles, counts, routines, publishing permissions, and actor routes as historical before acting — archived approvals never silently reactivate expired permissions.

## Pre-Publish Two-Layer Scan & Denylist Lint

Run both layers before pushing or filing public issues:

1. **Secret scan:** `gitleaks detect` / `python3 .chaos-engine/runtime/content_scan_preflight.py --self-test` (repo-only source tree: `harness/runtime/content_scan_preflight.py`).
2. **Denylist & pattern lint:** Configure `runtime/client_name_scrub.py` via either:
   - `CHAOS_ENGINE_CLIENT_NAME_DENYLIST` (comma-separated tokens), or
   - `.chaos-engine-state/client-name-denylist.txt` (gitignored, one token per line).
   Also scan the diff for emails, currency/price literals, username home paths, machine hostnames, and private IDs. Zero matches required.

```bash
git diff origin/main...HEAD | grep -nE '([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}|/home/[^/]+|/Users/[^/]+|[A-Za-z]:\\Users\\)' || echo "clean"
```
