# AI-Generated Asset Provenance Workflow

Operational workflow pairing with [`c2pa_provenance.py`](../../design-skills/scripts/c2pa_provenance.py) whenever AI-generated images, voices, portraits, or video clips enter a commercial deliverable (course, product, landing page, ad, or public launch). Surfaces quoted governing terms and contradictions so `<owner>` can decide — does not provide legal advice.

## Workflow

1. **Probe the untouched original first.** Run `c2pa_provenance.py` on the original file. Record generator, `digitalSourceType`, organization, manifest ID, visible watermarks, whose likeness went in, and account/contract tier (consumer, API, enterprise, third-party) — write `not verified` when unknown.
2. **Audit ALL governing documents with dates.** Read Consumer Terms, FAQ, Brand/Attribution Guidelines, Acceptable Use Policy, and API/Enterprise Terms. Quote exact clauses for ownership, commercial use, attribution/permission, and provenance/watermark removal alongside each page's "last updated" date. Where documents conflict (e.g., permissive FAQ vs restrictive Terms), quote **both sides** explicitly.
3. **Trace derivatives for manifest stripping.** Crops, upscales, animation rigs, and video encodes rewrite pixels and usually drop embedded C2PA manifests — re-run `c2pa_provenance.py` on the final derivative. When terms forbid stripping provenance, keep the original alongside every derivative and add visible credit.
4. **Maintain a `PROVENANCE.md` ledger.** Store `PROVENANCE.md` beside the asset, log it in the project license table, and re-check governing terms before each publish.
5. **Present options cheapest-first:**
   - **(A) Keep with conditions:** exact visible credit text/placement, original retained alongside derivatives, and optional drafted written-confirmation request (never sent without owner approval).
   - **(B) Replace with a locally generated asset:** audit licenses of every component (base weights, text encoder, VAE, LoRA, runtime), note likeness trade-off, and flag GPU approval needs. **Critical:** image-to-image from a restricted original inherits that original's provenance chain and is **NOT** a clean replacement.
6. **Record likeness input grants.** Even when using `<owner>`'s own likeness, consumer terms may grant the provider rights over uploaded inputs — record those clauses explicitly.

## `PROVENANCE.md` Template

```markdown
# Asset Provenance — <asset-name>

- Source / Generator: <generator-or-not-verified>
- Account / Contract Tier: <consumer | api | enterprise | third-party | not verified>
- Likeness Input: <owner | none | third-party (consent path)> (input-grant clause: <quote or not verified>)
- Original Probe (`c2pa_provenance.py`): <digitalSourceType, org, manifest ID, watermarks>
- Final Derivative Probe (`c2pa_provenance.py`): <manifest retained | stripped>

## Governing Terms (Quoted with Dates)
| Document | Last Updated | Clause Topic | Exact Quote |
| --- | --- | --- | --- |
| Consumer Terms / AUP / FAQ / API Terms | <YYYY-MM-DD> | Ownership / Commercial / Attribution / Anti-stripping | "<quote>" |

## FAQ vs Terms Contradictions
- <quote both sides or `none verified`>

## Derivative Chain
- `<original>` -> `<crop/upscale/rig/encode>` -> `<final>` (original retained: yes/no)

## Owner Decision
- Option: <A: keep with conditions | B: clean local replacement>
- Required Credit Text & Placement: <exact string or n/a>
- Re-checked before publish: <YYYY-MM-DD>
```
