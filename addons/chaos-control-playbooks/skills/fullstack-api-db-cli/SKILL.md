---
name: fullstack-api-db-cli
description: Use when combining stateless API/DB checks, scoped CLI commands, and SHAFT 4-verb gateway MCP calls.
license: MIT
---

# Full-Stack API, DB, CLI & Gateway

Parent router: [chaos-control-playbooks](../../SKILL.md).

## Workflow

1. Run `shaft.list_toolsets` -> `shaft.find_tools` -> `shaft.describe_tool` before calling `shaft.call_tool` (keeps tool schemas small under `SHAFT_MCP_TOOLSETS=gateway`).
2. Prefer stateless API, DB, and CLI checks (`cli.exec_scoped`) for deterministic assertions before opening GUI/device leases.
3. Validate mutating endpoints against the upfront approval lease (`MAX_APPROVALS = 1`) and keep secrets in `${ENV}` references only.
4. Record exact exit codes, response status, and query counts as verification evidence.
