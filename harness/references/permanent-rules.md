# Permanent rules (single home)

Lasting harness rules live in the portable overlay, never only in one
assistant's memory or routine ([harness parity](host-parity-matrix.md)).
Assistant memory keeps only this pointer: "Follow the ChaosEngine core card
(`.chaos-engine/skills/chaos-engine/SKILL.md`); permanent rules are in
`.chaos-engine/references/permanent-rules.md`."

| Rule | CE home |
| --- | --- |
| One portable implementation for every host; a new rule is one parity row | [host-parity-matrix](host-parity-matrix.md) |
| Learning Session after every final delivery (owner approval, publish done, final PR merged), automatic: lessons diff, one spec issue, ONE PR (`skip-release-notes`) babysat to merged. When the base branch ruleset includes a `merge_queue` rule, enqueue with `gh pr merge` and pass no strategy flag (`--merge`, `--squash`, or `--rebase`). Otherwise merge with `gh pr merge --merge` only after required checks are green and review threads are resolved. Never arm `gh pr merge --auto`. Nothing new = one report line | [router contract](router-contract.md#learning-session) |
| No traffic proxy of any kind (Headroom-style included); nothing installs one by default | [no-proxy](no-proxy.md) |
| Token optimization is Kanban eliminate-waste | [eliminate-waste](eliminate-waste.md) |
| Retrieve before read, once per task area; harness files are exempt | [retrieve-first](retrieve-first.md) |
| Step back before retrieve or a patch: goal, context, and what a local hotfix would miss | [bigger picture first](work-github-playbook.md#bigger-picture-first) |
| Prefer `gh` for GitHub; CLI over MCP; no GitHub MCP in defaults | [prefer-cli-over-mcp](prefer-cli-over-mcp.md) |
| Static-analysis `ACTION_REQUIRED` is a hard blocker, never "pending" | [static-analysis gate](workflows/11-tdd.md#static-analysis-action_required-gate) |
| One watch per PR, bounded polls, digest only, silence when unchanged | [CI status economy](execution-workflows.md#ci-status-economy) |
| Wait for CI by event wake, never an LLM poll: end the turn while checks run; the only exception to single thread is a zero-token waiter | [CI status economy](workflows/09-ci-status-economy.md#wait-by-event-wake-never-by-llm-poll) |
| Learned memory carries origin + trust; untrusted stays quarantined until verified | [memory provenance](harness-learn.md#memory-provenance-trust-and-quarantine) |
| Evolving playbook items keep helpful/harmful counters and take delta updates | [evolving playbook](harness-learn.md#evolving-playbook-helpful--harmful--deltas) |
| Insight bank extracts from success/failure pairs with ExpeL votes and failure distill | [insight extract](harness-learn.md#insight-extraction-success--failure-pairs) |
| Repeated successful step windows induce a workflow; skill publish stays behind the eval suite | [workflow induction](harness-learn.md#workflow-induction) |
| Reflections are kept only from tests, CI, or doctor, never from self-report | [external reflection](harness-learn.md#external-signal-reflection) |
| Prompt and skill candidates are accepted only after the harness eval suite passes them | [prompt evolution](harness-learn.md#prompt-and-skill-evolution-eval-scored) |
| A harness body is replaced only after the eval suite passes, and the previous body stays archived | [self-modify](harness-learn.md#harness-self-modification-with-an-archive) |
| Context over the character budget is rot; compaction keeps marked text and must shrink under the budget | [context rot](harness-learn.md#context-rot-budget-and-compaction) |
| Agent runs emit OpenTelemetry GenAI invoke_agent and execute_tool spans behind the eval suite | [genai spans](harness-learn.md#opentelemetry-genai-agent-spans) |
| Delta-only status; full report only on a RAG change or owner request | [process owner](process-owner-scrum-master.md) |
| Cost and avoided-spend lines only when a local channel was actually used | [process owner](process-owner-scrum-master.md) |
| Writer selection is the delegation ladder in the router | [router](../skills/chaos-engine/SKILL.md#delegation-ladder) |
| Work-machine writes are parent-run one-shot jobs | [parent shell](../skills/local-agency/references/parent-rog-shell.md) |
| Task isolation, fresh primary, cleanup scopes | [task isolation](workflows/04-worker-keep-alive-keep-alive.md#task-isolation), [cleanup scopes](execution-workflows.md#cleanup-scopes) |
| Delegates load the delegate card, not the router | [delegate card](delegate-card.md) |
| Repository changes are not done until pushed, a pull request is open, and that pull request is merged to the default branch | [delivery phase gates](work-github-playbook.md#delivery-workflow-phase-gates) |
| Owner autonomy: routine in-scope work proceeds after plan approval; irreversible, destructive, paid-campaign, or externally visible actions still need explicit owner approval | [kanban](../skills/kanban/SKILL.md) |
| Writer dispatch follows the delegation ladder. A direct edit is only that ladder's one-change exception. A bounded read-only firewall stays [consult-first](work-github-playbook.md#consult) and [context firewall](context-firewall.md) | [delegation ladder](../skills/chaos-engine/SKILL.md#delegation-ladder) |
| Default delivery is a small vertical slice (~90 changed lines or a named size_waiver). One grouped pull request is allowed when an epic or batch waiver names it | [kanban](../skills/kanban/SKILL.md) |
| After each delivery run `tool.py maintain` (fast-forward keeping edits, reinstall, doctor, refresh, reload) | [kanban](../skills/kanban/SKILL.md) |
| Status reports use emoji checklist + ETA | [process owner](process-owner-scrum-master.md#status-report-format), [kanban](../skills/kanban/SKILL.md) |
| Each pull request carries exactly one release-note label and uses the merge rule above; static analysis blocks | [static-analysis gate](workflows/11-tdd.md#static-analysis-action_required-gate) |
| Work in the agent's own sandbox when cost is equal; the owner workstation only runs the final install and doctor | [task isolation](workflows/04-worker-keep-alive-keep-alive.md#task-isolation) |
| Short messages; no duplicate verification; one cheap call per status check | [CI status economy](execution-workflows.md#ci-status-economy) |
| Retrieve and load companion cards at task start; store runs stop only on a stall, never a fixed timeout | [retrieve-first](retrieve-first.md) |
| Non-TTY shells: always pass a path to `rg` (it otherwise waits on stdin) | [eliminate-waste](eliminate-waste.md) |
| Nothing reusable stays only in one agent's memory: distill generic rules/skills upstream to public repos and private brand/owner rules to private overlays | [skill-overlay-loader](../skills/skill-overlay-loader/SKILL.md) |
