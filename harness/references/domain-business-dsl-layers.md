# Built-In Product, Business & Executable DSL Knowledge Layer Studio

Use ChaosEngine's built-in `tool.py kb` + `tool.py intake` + `deep_research.py` pipeline whenever a user asks to build a **Business Layer**, **Domain-Specific Language (DSL) Layer**, **Product Knowledge Layer**, or **Domain Knowledge Base** for any repository or monorepo.

## Architecture & Truth Precedence

1. **Zero-Pollution Git Isolation:** All raw snapshots, compiled `L0/L1/L2` trees, `ce-learning-syllabus/v1` Scout packets, DSL specs, and Resident Product Owner skills live in the user-owned overlay (`.chaos-engine-user/wiki/` unless `overlay.commit=true`), excluded via `.git/info/exclude` without dirtying tracked `.gitignore`.
2. **Dual-Authority Truth Law:**
   - **Implemented Behavior:** Live source code + passing tests are the authoritative Source of Truth.
   - **Planned Delta:** External requirement trackers (`Jira`, `GitHub`, `GitLab`, `Azure Boards`, OpenAPI/local bundles) and `wiki/changes/` are the Source of Truth strictly for `planned-unimplemented` work.
3. **One Ubiquitous Language & DSL Per Bounded Context:** Never flatten distinct subprojects into one global vocabulary. Isolate each Bounded Context's canonical nouns, fluent DSL verbs (`dslVerbs`), banned cross-context synonyms (`avoidAliases`), and consumer layer-encapsulation guards (`forbidPatterns`).

## End-to-End 6-Stage Built-In Workflow

### Stage 1 — Brain Init & Bounded-Context Cartography
- Ensure Graphify, MemPalace, and Memory stores are healthy (`python3 .chaos-engine/tool.py self-heal`), then map monorepo workspaces, modules, entities, routes, verbs, and cross-context imports:
  - `python3 .chaos-engine/tool.py kb discover-contexts`

### Stage 2 — Multi-Ticket Backlog Crawl & 6-State Truth Reconciliation (`Product L0 -> L1 -> L2`)
- Batch-hydrate an entire project board, repo issue queue, Jira project/JQL URL, or local JSON/Markdown backlog bundle with resume watermarks:
  - `python3 .chaos-engine/tool.py intake <project-or-board-url-or-file> --crawl --state all`
- Compile the OKF v0.3 `L0 -> L1 -> L2` Product Knowledge tree and run the deterministic 6-state reconciler (`implemented`, `partial-divergent`, `planned-unimplemented`, `superseded-by-code`, `deprecated`, `orphaned-code`) backed by `git log` commit chronology:
  - `python3 .chaos-engine/tool.py kb build-product-kb`
  - `python3 .chaos-engine/tool.py kb reconcile`

### Stage 3 — Project-Specific Business DSL Authoring & AST Ratchet
- Scaffold the editable DSL specification (`wiki/dsl/spec.json`), refine `ubiquitous_terms`, `dsl_verbs`, `avoid_aliases`, `consumer_globs`, and `forbid_patterns` with the user (`DETECT -> PROPOSE -> DECIDE -> RECORD -> RENAME`), compile Contextive YAML glossaries + Strategic Context Map CML (`wiki/dsl/context-map.cml.md`), and enforce via AST/pattern lint:
  - `python3 .chaos-engine/tool.py kb init-dsl`
  - `python3 .chaos-engine/tool.py kb build-dsl`
  - `python3 .chaos-engine/tool.py kb lint-dsl --ratchet`

### Stage 4 — `ce-learning-syllabus/v1` Deep Research Scouts & `Business L0 -> L1 -> L2`
- Compile `wiki/business/learning-syllabus.json` (`ce-learning-syllabus/v1`) and materialize taint-isolated Deep Research Scout packets (`raw/research-runs/<track_id>/scout-prompt.md`, web search/browse ONLY, `<= 10` steps across `plan -> research -> verify -> report`):
  - `python3 .chaos-engine/tool.py kb syllabus --seed-scouts`
- Dispatch isolated Scout subagents per track, then verify, SHA-256-pin (`raw/domain-sources/<track_id>.md`), compile `Business L0 -> L1 -> L2`, and wire symmetric `business_domains <-> product_capabilities` tags:
  - `python3 .chaos-engine/tool.py kb ingest-scout --track <track_id> --url <primary-url> --report-file <path>`
  - `python3 .chaos-engine/tool.py kb build-business-kb`
  - `python3 .chaos-engine/tool.py kb link-bidirectional`

### Stage 5 — Untracked Graphify + MemPalace Folding & Resident PO / DSL Steward Skill
- Fold untracked overlay `L0/L1/L2` + DSL trees, `[[wikilinks]]`, and `code_anchors` directly into Graphify `graph.json` and MemPalace (`kb_product`, `kb_business`, `kb_dsl` wings + cross-room `tunnels`), and promote the repo's Resident Product Owner, Business Consultant & DSL Steward skill:
  - `python3 .chaos-engine/tool.py kb generate-skill`
  - `python3 .chaos-engine/tool.py kb sync`
- Or run the full deterministic bootstrap in one command: `python3 .chaos-engine/tool.py kb bootstrap-layers --seed-scouts`.

### Stage 6 — 4-Tier Competency Eval & Business-As-Usual (BAU) Delta Loop
- Validate comprehension across zero-row graph invariants, subproject/audience rubric, counterfactual multi-hop blast-radius recall, and unimplemented-delta abstention:
  - `python3 .chaos-engine/tool.py kb eval`
- **BAU Lifecycle (Every New Ticket or Feature):**
  1. Open an OpenSpec-style spec-anchored delta: `python3 .chaos-engine/tool.py kb bau-delta "<title>" --ticket <ID> --context <ctx>`
  2. Emit the **Pre-Code Domain & DSL Impact Brief** before writing code (`tool.py kb brief` / `tool.py vault brief` searches both native Domain Vault dirs `wiki/{domain,entities,concepts,decisions,technical}/` and 3-arm KB dirs `business/`, `product/`, `technology/`, `dsl/`, `changes/`, `requirements/`): `python3 .chaos-engine/tool.py kb brief "<feature-or-path>"`
  3. Implement behind the Business DSL layer and verify `python3 .chaos-engine/tool.py kb lint-dsl`
  4. Promote and archive post-merge: `python3 .chaos-engine/tool.py kb bau-delta "<title>" --ticket <ID> --context <ctx> --archive`
