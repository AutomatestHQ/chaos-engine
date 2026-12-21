# AI/LLM/Agent Architecture

Production AI systems.

## Rules

- Prompt as code: versioned, tested.
- Retrieval grounded; cite sources.
- Tool calls sandboxed; least privilege.
- Output validation (schema) before use.
- Guardrails: PII, injection, cost caps.
- Browser-direct user-quota OAuth clients: when a static or client-side web app calls an LLM API directly with a visitor's OAuth 2.0 Bearer token so usage bills the visitor's own quota, discover and attach the visitor's active quota-project header (e.g., `x-goog-user-project` from active cloud projects or provider user-quota equivalent; omitting it silently bills the OAuth client owner's project), keep tokens session-scoped (`sessionStorage`/memory, never `localStorage`), populate selectable models live from the provider's model-list endpoint filtered strictly to text/chat generation capabilities, adapt `systemInstruction` and thinking/reasoning fields per model family, and retry `HTTP 400` capability rejections once without unsupported parameters.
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
