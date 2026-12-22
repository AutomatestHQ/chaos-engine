# Autonomous CI Self-Heal (`tool.py heal-ci`)

On-demand evidence ingestion, 4-bucket root-cause classification, detached replay proof, and Draft PR planning (`MAX_APPROVALS = 1`, `+0 B` L1).

## 4-Bucket RCA Taxonomy

1. **`PRODUCT_REGRESSION`** (HTTP 5xx, DB invariant, business-rule violation): never auto-heal.
2. **`BENIGN_UI_OR_CONTRACT_DRIFT`** (renamed locator/selector with verified drift commit or visual equivalence `IoU >= 0.8`): eligible for repair PR.
3. **`TEST_SYNC_OR_ISOLATION_DEFECT`** (stale element, race, shared state, teardown): eligible for repair PR.
4. **`INFRA_OR_RUNNER_FLAKE`** (`steps=0` VM reclaim, HTTP 429, `EADDRINUSE`): recommend retry/workflow fix; do not edit tests.

## Gates & Contracts

- **L6+ Oracle Gate:** Rejects removed assertions (unless owner-authorized), removed `.knownDefect(...)`, added skips/sleeps, failed witnesses, `< 3` green detached replays, or insensitive mutation scores.
- **Trace Redaction Firewall:** Redacts credentials/tokens before ingest and blocks unredacted `trace.zip`, `storage-state.json`, or `.har` uploads (`UNREDACTED_TRACE_UPLOAD_DENY`).
- **WAL Effect Receipts:** `record_heal_effect()` persists `PENDING` -> `COMMITTED` receipts in `wal_journal.effect_receipts`.
- **Context Enrichment:** `graphify_rca_context()` queries `codegraph_wal.graph_slice()` for caller/blast-radius evidence.
- **Governed PR:** Always Draft unless human-approved, `max_approvals = 1`, blast cap (`<= 3` files, `<= 120` lines), explicit `rollback_sha`.

## CLI (repo-only)

- `python3 harness/tool.py heal-ci --run <DIR|FILE>` (repo-only)
- `python3 harness/tool.py heal-ci {ingest|rca|gate|plan|replay} <PATH|->` (repo-only)
