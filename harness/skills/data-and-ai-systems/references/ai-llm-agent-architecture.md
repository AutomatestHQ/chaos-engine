# AI/LLM/Agent Architecture

Production AI systems.

## Rules

- Prompt as code: versioned, tested.
- Retrieval grounded; cite sources.
- Tool calls sandboxed; least privilege.
- Output validation (schema) before use.
- Guardrails: PII, injection, cost caps.
- Browser-direct user-quota OAuth: attach the visitor's quota-project header (e.g. `x-goog-user-project`; omitted, the client owner pays), keep tokens in `sessionStorage`/memory (never `localStorage`), list models live filtered to text/chat, adapt `systemInstruction`/thinking fields per family, retry `HTTP 400` once without unsupported params.
- Paid realtime/duplex sessions: call explicit `complete()`/stop and stop media tracks on teardown; `detach()`, leaving `async with`, or `track.enabled = false` can keep billing.
- Embeddings: check one vector per input vs one pooled vector per list; re-L2-normalize truncated (MRL) dimensions.
- Server state: audit default retention (`store=True`) against tenant ZDR (`store=False`); ZDR drops session-resumption handles.
- Eval harness with golden set.
- Local VLM opt-in: `FlatActionSchema` and `[0..1000]` coordinates for `<= 4,740 MiB` models; `PlanStep` keeps required fields only so optional schema keys cannot burn `invalid_plan` retries.

## Failure modes

- Hallucination acted on.
- Prompt injection.
- Unbounded token cost or silent app-owner quota billing when `x-goog-user-project` / user-quota attribution is omitted on browser OAuth requests.
- Hardcoded model IDs or unguarded `thinkingConfig`/`systemInstruction` fields causing `HTTP 400` rejections across heterogeneous model families.
- No eval regression.

## Checklist

- [ ] Eval set exists
- [ ] Output validated
- [ ] Cost cap & user-quota attribution header verified
- [ ] Live model-capability filtering & `HTTP 400` fallback tested
- [ ] Guardrails tested

## Activation and prompt edits

One framework-blind `Activator` is the single publish choke-point. `code_answers` fails closed on empty drift. A prompt changes as a whole; do not patch one failing case in isolation.
