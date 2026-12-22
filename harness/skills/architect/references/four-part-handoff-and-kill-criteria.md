# Four-Part Handoff Contract, JTBD, and Subagent Escalation

1. **Types:** **KTLO** (repro), **Refactor** (green baseline), **Innovate** (slices), **Moonshot** (hypothesis + **kill criteria**).
2. **4-Part Brief:** `<Verb> <object> in <context>` -> **Outcome**, **Sources** (`@`), **Constraints**, **Deliverable** (diff + tests + Keep/Reject).
3. **Mid-Run Subagent-to-Owner Escalation:** Every delegated subagent brief must authorize and require reporting back to its delegating owner mid-run with `(Completed, Exact Blocker, 2 Unblock Options)` on the first policy/auth error, live scope drift, or 50% budget mark—never spinning silently.
4. **Builder vs. Publisher Split:** Separate pure local-VM build/test/hygiene subagents from thin `<30s` stateless external API publishers.
