---
name: mcp-governance
description: Use when auditing Pregel interrupt checkpoints, pre-trust hook/env firewalls, MCP tools/list rug-pull pins, or portable AgentSkills frontmatter.
license: MIT
---

# Agentic AI & MCP Governance Suite

Opt-in pack (`+0 B` always-loaded L1 growth). Stdlib-only governance helpers live in `scripts/agentic_mcp_suite_governor.py`:

- **Idempotent Pregel Interrupt Checkpoints:** Enforce `"sync"`/`"exit"` JSON-only durability, keyed `interrupt_id`, recursive revival-marker blocking, and `.`-segment namespace isolation (`validate_checkpoint`, `validate_namespace_prefix`).
- **Pre-Trust Hook & Env Firewall:** Block untrusted repo hooks, headless hook execution without `disableAllHooks`, API/telemetry env redirects, sensitive worktree writes (`.git`, shell init files), fail-open sandboxes, and stop-hook loop overflow (`evaluate_pre_trust_firewall`).
- **MCP `tools/list` Rug-Pull & Poisoning Linter:** Lock canonical SHA-256 digests and reject `<IMPORTANT>`/`<SYSTEM>` directives (`compute_tools_list_sha256`, `lint_tools_list`).
- **Portable Frontmatter & Upstream SPDX Policy:** Enforce the 6 AAIF `agentskills.io` keys and permissive clean-room repo boundaries (`validate_portable_skill_frontmatter`, `evaluate_upstream_repo_policy`).
