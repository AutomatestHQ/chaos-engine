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
