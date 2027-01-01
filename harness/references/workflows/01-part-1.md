| Section | Lines |
| --- | --- |
| Execution workflows | 48 |
| Select one workflow | 53 |
| Transport is orthogonal | 81 |
| Delegation | 130 |
| Delegation cycle | 381 |
| Orchestrator bootstrap | 433 |
| Orchestrator follow-through | 474 |
| Sequential WIP (one item at a time) | 569 |
| Worker keep-alive (KEEP-ALIVE) | 596 |
| Work ordering (close open PRs first) | 634 |
| Task isolation | 676 |
| Cleanup scopes | 722 |
| Cleanup at item close | 868 |
| Delete guard | 986 |
| Delete-check discipline (D5) | 1159 |
| Checkpoint and resume after interruption | 1210 |
| Dependabot queue diagnostic (no re-arm) | 1283 |
| CI status economy | 1344 |
| PR scope check (H-PR-SCOPE) | 1561 |
| Scope | 1577 |
| Scope discipline (H-SCOPE) | 1617 |
| set -e and explicit staging | 1655 |
| Commit identity (H-IDENTITY) | 1671 |
| Pre-commit / `commit_identity.py --pre-commit` exits 1 on failures: | 1700 |
| Content-scan preflight (G-META pattern) | 1743 |
| Tip-churn preflight (batch micro-fixes) | 1788 |
| Tdd | 1849 |
| TDD failure modes | 1883 |
| Static-analysis ACTION_REQUIRED gate | 1972 |
| Test environment doctor | 1996 |
| Mobile client automation (portable) | 2040 |
| Windows mobile start | 2086 |
| timeout 15s; a missing or unauthorized device stops the session | 2098 |
| timeout 10s; Appium must already be listening | 2103 |
| each invocation is one shot; a missing tool prints its own error and stops | 2110 |
| Test plan | 2145 |
| Completion report | 2173 |
| Incident report | 2189 |
| LSP-lite host proof | 2207 |
| State files a gate reads (#367) | 2223 |
| Client-name scrub (public repos) | 2254 |
| Mechanical helper | 2285 |
| Identity: fact-grounded push-back | 2297 |
| Identity: step back before patching | 2403 |

# Execution workflows

This file is the sole normative owner of execution-workflow selection. Roles,
delegation, transports, and host adapters link here rather than redefining it.

## Select one workflow

| Workflow | Select when | Main orchestrator duties |
| --- | --- | --- |
| `SOLO` | One tightly coupled change whose brief would cost more than the edit (record `rung=direct`). | Plan, implement, verify, review, and complete the Learning Session. |
| `ORCHESTRATOR + SINGLE IMPLEMENTER` | One bounded implementation unit, or dependent units that must remain serial, has a qualified implementer. | Plan, specify, inspect, unblock, verify, integrate, review, and complete the Learning Session; do not implement. |
| `ORCHESTRATOR + PARALLEL IMPLEMENTERS` | Two to four independent, file-disjoint implementation units have qualified implementers. | Retain the single-implementer duties; assign isolated worktrees and integrate only after independent verification. |

Select from work shape and qualified capacity, never from a provider, model, or
marketing label. Across all 10 supported hosts, `single` is the strict overall
default execution mode. When orchestrated mode is opted into,
`ORCHESTRATOR + SINGLE IMPLEMENTER` stays valid when there is only one unit, and
Sequential orchestrated mode (`ORCHESTRATOR + SINGLE IMPLEMENTER`) is the default
unless the owner selects parallelized implementation
(`ORCHESTRATOR + PARALLEL IMPLEMENTERS`).
Select `ORCHESTRATOR + PARALLEL IMPLEMENTERS` only for that owner choice, on independent
file scopes, and cap writers at four (or three when constrained by box RAM/disk). Parallel writers use strictly file-disjoint
ownership: isolated worktrees or branches and zero overlapping writable paths,
so they do not override, conflict, duplicate, or waste each other's work.
When the owner says to work as orchestrator
and parallelize, select that workflow for file-disjoint streams and do not
implement every stream on the main thread. This is an explicit cap of four parallel
agents (or three when constrained by box RAM/disk), not a transport-specific default. Use
`SOLO` only for one tightly coupled change whose brief would cost more than the edit (record `rung=direct`). Review is not an implementation
stream. Finish or hand over owned implementation before switching workflows.
Every orchestrated workflow loads and enforces
[process-owner / Scrum-master](../process-owner-scrum-master.md).

Overlapping edits of one file use a single implementer and still delegate adversarial reviewers and consultants when needed. When the owner selects parallelized implementation, file-disjoint work uses parallel implementers, capped by the resource check. A resource monitor runs while parallel work is in flight and is shut down when the session ends.

## Transport is orthogonal

After workflow selection, choose the first available transport permitted by
the selected host and task boundary. This table is the comparative port list
for these peers. Skills link here. A missing peer does not weaken the workflow.

| Order | Transport | Loopback port | Skill |
| --- | --- | --- | --- |
| 1 | FreeToken | 1919 | [FreeToken](../../skills/local-runtimes/references/freetoken.md) |
| 2 | `ollama` (local OpenAI-compat) | 11434 | [local OpenAI-compat](../../skills/local-runtimes/references/local-openai-compat.md) |
| 3 | `lmstudio` (local OpenAI-compat) | 1234 | [local OpenAI-compat](../../skills/local-runtimes/references/local-openai-compat.md) |
| 4 | `llamacpp` (local OpenAI-compat) | 8080 | [local OpenAI-compat](../../skills/local-runtimes/references/local-openai-compat.md) |
| 5 | Colibri | 8000 | [Colibri](../../skills/local-runtimes/references/colibri.md) |
| Optional cloud | OmniRoute (only with `--allow-cloud` / explicit cloud permission) | 20128 | [OmniRoute](../../skills/local-runtimes/references/omniroute.md) |

Prefer FreeToken for coding agency; Colibri when the operator hosts frontier MoE; OmniRoute only when `--allow-cloud` / explicit cloud permission is granted.
Colibri does not replace FreeToken or OmniRoute and is not a workflow owner.
FreeToken does not replace OmniRoute, does not require OmniRoute, and is not a workflow owner.

5. Who writes is the delegation ladder in the router. This transport list does not choose the writer.

The transport does not change the selected workflow, role boundaries, tests,
review, learning, or completion duties. Canonical orchestration must probe the
fixed loopback endpoint following the delegation ladder, with no endpoint prompt. If
`omniroute` is installed and `http://127.0.0.1:20128/api/health` fails, start
loopback only with `OMNIROUTE_SERVER_HOST=127.0.0.1 omniroute serve --port 20128 --no-open`.
Never install OmniRoute. Missing operator config is normal: use the PATH
launcher (`chaosengine-omniroute` or `omniroute`). Before every dispatch, query
`omniroute --output json models` and `omniroute --output json usage quota`
(no cache files). CLI catalog `id` values may be display names; launch native
ids. Rank remaining free candidates first from live ids, then any
other model the endpoint can call; architecture/review uses most-intelligent
only. Receipts and repository files never persist route, model, or provider IDs.
`RUNTIME_EXHAUSTED`, an empty remaining catalog, or sealed-launcher exit code
`78` follows the delegation ladder. OmniRoute is absent,
unhealthy, unauthenticated, or unqualified does the same. This is
normal fallback, not harness failure. Do not open a host session writer in that turn. When the adopter or process-owner
**requires** OmniRoute for a delivery, absence of an `omniroute run` receipt
(or coding completion call_log) is a failed OmniRoute attempt / explicit
blocker — catalog, candidates, and CredentialHealth probes alone never count
([proof-of-dispatch](../../skills/local-runtimes/scripts/omniroute/references/proof-of-dispatch.md)).
OmniRoute loopback is host-local; box agents must Shell on the serve host. FreeToken is the local-weights
sibling, still not a workflow owner. Probe only
`http://127.0.0.1:1919/v1/models` through the FreeToken skill. `READY` may
set that loopback base URL for one bounded dispatch. `ABSENT` and
`UNHEALTHY` are normal. Never install FreeToken, never run `ft launch` or
`ft serve` from the harness, and never fail the selected workflow because
FreeToken is missing.

