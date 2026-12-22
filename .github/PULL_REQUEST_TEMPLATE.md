## Plan / scope

What this change does, and what it leaves alone.

## Linked issue

Fixes #

## Proof

Commands you ran and what they printed.

For Python edits, include `python3 -m py_compile` on each file you changed. When install or doctor behavior changes, include `python3 install.py doctor --project .` from this source tree, or `python3 .chaos-engine/install.py doctor --project .` in an installed project. On Windows, use `py -3`.

## retrieve

If this change used retrieval, paste the receipt line (`retrieve: ...`). If it did not, write `retrieve: not used`.

## Review floor

Request one independent adversarial review. Request two for a public contract, an irreversible change, or an outbound action. The author is not a reviewer.

- [ ] One review requested
- [ ] Two reviews requested

## No secrets

- [ ] This pull request has no secrets, tokens, credentials, or private paths.
- [ ] New setting, keyword, or status code: registry entry added and docs regenerated
- [ ] Install, platform, contract, or VERSION change: matching docs/mirrors updated in the same PR (`ce_version.py check`, `docs_drift.py --all`).
