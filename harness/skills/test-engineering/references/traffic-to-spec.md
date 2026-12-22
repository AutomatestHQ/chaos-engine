# Traffic-to-Spec & Replay Hygiene

Use when an owned or owner-authorized live system lacks a current contract and traffic can be captured from a test environment with synthetic data or the owner's own session. Never capture other people's traffic. Deterministic helper: [har_to_openapi.py](../scripts/har_to_openapi.py).

## 1. Scrubbing: What to Keep vs Never Keep

- **Keep:** HTTP `method`, `host`, normalized `path template` (replace numeric/UUID/hash path segments with `{id}`), query parameter **names**, response `status`, header **names** only, JSON schema outlines (keys + JSON types), and sample counts (`x-observed-samples`).
- **Never keep:** cookies, `Authorization` / auth header values, API keys, URL `user:pass@` info, query token values, request/response body values, or PII. Scrub secrets across raw, percent-encoded, and JSON-escaped spellings; if a sensitive credential value appears as a JSON object key, drop that key.

## 2. Inference Rules & Labelling

- One OpenAPI operation = `(method, path template)`, grouped per host.
- A property is `required` **only** when present in 100% of observed samples for that object schema.
- **Array-element rule:** properties inside array item objects are **never** marked `required` (items across samples are merged, so per-element presence is unknown).
- Attach `x-observed-samples` to every operation and property; do not infer enums or narrow formats from a handful of samples.
- Label the draft `"inferred from N samples, not an authoritative contract"`. Hand off to [protocols.md](protocols.md) and [coverage-matrix.md](coverage-matrix.md) for contract/fuzz testing, log unsampled endpoints as unknowns, and update the explore KB only after owner review.

## 3. Replay Stand-In & Committed Fixtures

- A recorded stand-in (see [network-console.md](network-console.md)) follows the captured timeline: a replayed write updates subsequent reads, and any unrecorded request is refused rather than guessed.
- Keep raw captures in a gitignored scratch directory; any committed test fixture must be synthetic or fully scrubbed and carry a provenance line.
