# Billing, Subscription & Refund Action Verification

Guardrail playbook for SaaS subscriptions, plan changes, cancellations, invoice lookups, and refund requests. Pairs with [`outbound-send`](../../../references/work-github-playbook.md#outbound-send) and explicit owner approval for irreversible actions. Non-goal: automating chargebacks or payment disputes without explicit human direction.

## Rules

1. **Live-source truth only.** Read current plan tier, price, currency, cadence, scheduled switches, and renewal/expiration date directly from the live billing portal or receipt email opened in the current session. Never rely on memory or prior summaries.
2. **Policy before request.** Read and quote the provider's official Terms of Service / refund policy first — non-refundable clauses, cooling-off/withdrawal windows, jurisdiction limits, and official submission channels — with page dates so the owner weighs odds and risks upfront.
3. **Locate official invoice proof first.** Retrieve downloadable PDF invoices or official transaction IDs from the billing portal before prefilling any refund or support form. Attach verified invoices instead of approximations.
4. **Prefill, show, and get explicit owner approval before any submit.** Cancelling a subscription, confirming a plan switch, submitting a refund/dispute form, or re-enabling auto-renew requires explicit owner confirmation after showing exact target, prefilled fields, attached invoice, and consequences (e.g., whether a scheduled switch drops or access remains until period end).
5. **Handle declines plainly.** Present provider declines or conditional alternatives (e.g., re-enabling renewal to schedule a downgrade) with exact tradeoffs and risks (including account-suspension risk from chargebacks on authorized charges). Never retry or submit duplicate forms unless the owner explicitly directs it.
6. **Capture verification proof & keep financial data private.** Save confirmation screenshots and exact status labels (active-until date, auto-renew off, request/ticket ID). Never commit raw card digits, invoice IDs, or billing amounts into public or shared notes.

## 5-State Lifecycle (Never Collapse States)

| State | Meaning | Required Proof |
| --- | --- | --- |
| `checked` | Read live billing state in current turn | Live portal/email read in this session |
| `prefilled` | Form drafted with verified invoice; awaiting owner approval | Prefilled summary + quoted policy |
| `submitted` | Form sent; pending provider review (NOT refunded) | Request/ticket ID + confirmation capture |
| `approved / refunded` | Provider confirmed approval or issued refund | Provider confirmation email/portal status |
| `declined` | Provider rejected request | Exact refusal message + options/risks |

## Verification Checklist

1. Every reported price, date, and plan state cites a live billing page or email read this turn.
2. Official policy terms were quoted before drafting any refund request.
3. Explicit owner approval preceded final submit, and confirmation proof (status + ID/capture) was recorded afterward.
