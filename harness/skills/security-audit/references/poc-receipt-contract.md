# PoC-Verified Second-Pass Receipt Contract

No security finding reaches `CONFIRMED` without a machine-verifiable `poc_receipt` JSON record exportable to SARIF `2.1.0` (`verify_e2e_security_posture.py`).

## Required `poc_receipt` Fields

| Field | Contract |
| --- | --- |
| `cwe_id` | Normalized CWE id (`CWE-<digits>`), subject to `apply_cwe_floor`. |
| `loopback_command` | Deterministic non-destructive loopback command or unit test reproducing the violated invariant (`127.0.0.1` / in-process only). |
| `observed_before` | Exact observed failing output or status before the fix. |
| `expected_safe` | Exact expected secure status/output after the fix. |
| `repro_exit_code` | Exit code recorded on reproduction (`0` on trigger + non-zero on benign control via `verify_dual_oracle`). |
| `post_fix_non_repro` | Independent post-fix re-run receipt proving the trigger no longer reproduces. |

Fail closed if `repro_exit_code` is missing, control passes (`tautology`), or `post_fix_non_repro` is absent. Never upload archives or run unapproved root containers.

## Tri-Role Council & CWE Floors (`verify.py`)

- **Tri-Role Council (`judge_council`):** Require verbatim snapshot evidence (`snapshot_sha` + `evidence_in_snapshot`), independent reviewers (`finder_id.casefold() != skeptic_id.casefold()`), both `Advocate` and fresh-context `Skeptic` `validated`, and unanimous non-`low` `{advocate, skeptic, judge}` severity.
- **Deterministic CWE Floors (`apply_cwe_floor`):** Critical: `CWE-77/78/94/95/287/288/347`; High: `CWE-22/89/90/502/611/639/862/863/918`. Reviewers cannot downgrade below floor.
- **Dual-Mode Oracle (`verify_dual_oracle`):** Pair `trigger` (passes + marker seen) with benign `control` (fails + no marker); any control pass or marker yields `tautology`.
