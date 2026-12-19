# Security Review: Web Auth & AI Agents

Cite web auth findings with OWASP ASVS 5.0.0 (`v5.0.0-V<ch>.<sec>`) and CWE ids per [security-pyramid.md](security-pyramid.md). For AI system design baselines, pair with [ai-llm-agent-architecture.md](../../data-and-ai-systems/references/ai-llm-agent-architecture.md) and [mcp-hooks-and-trust.md](../../grok-host-hardening/references/mcp-hooks-and-trust.md).

## 1. Web Auth & Parsing Boundaries (ASVS 5.0.0)

- **Router vs authorizer parsing (`v5.0.0-V8.2`, `v5.0.0-V8.3`):** Compare how middleware/proxies and route handlers normalize paths, trailing slashes, `%2f` encoding, case sensitivity, and HTTP method overrides (`X-HTTP-Method-Override`). A mismatch lets an unguarded path reach a protected handler.
- **Reset & account recovery (`v5.0.0-V6.4`, CWE-640):** Verify recovery tokens use CSPRNG entropy, short TTL, single-use invalidation on redeem, per-account rate limits, no user-enumeration oracle, and revoke existing sessions after credential reset.
- **Session & token lifecycle (`v5.0.0-V7.2`, `v5.0.0-V7.4`, `v5.0.0-V9.1`, `v5.0.0-V9.2`):** Confirm logout and password/role changes revoke server-side sessions or refresh tokens; check JWTs reject `alg=none`, pin expected algorithms, and validate `iss`, `aud`, and `exp`.
- **OAuth & SSO (`v5.0.0-V10.2`, `v5.0.0-V10.3`, `v5.0.0-V10.5`):** Enforce `state` + PKCE, exact-match `redirect_uri` (no wildcard or prefix match), `iss`/`aud` verification, and verified-email checks before auto-linking an external identity to a local account.
- **Volatile Heap BYOK & Visitor Quota Attribution (`v5.0.0-V7.2`, CWE-922):** Store user-supplied BYOK API keys strictly in volatile JS heap state (`useState`, purging legacy `localStorage`/`sessionStorage` keys on mount). Lazy-load browser-direct Google OAuth (GIS) on interaction (`0 B` initial bundle), hold short-lived OAuth tokens only in `sessionStorage` (never forwarded to proxy endpoints), and pass the visitor's GCP quota project via `x-goog-user-project` (or allowlisted `peruserquota`) so calls never bill the OAuth app owner's project.
- **Stateless Edge `/api/llm-proxy` (`v5.0.0-V8.2`, CWE-209):** Enforce `ALLOWED_PROD_ORIGINS`, per-IP rate limits, server-locked system-prompt RAG context (`HTTP 400` on client prompt/endpoint override attempts), `Cache-Control: no-store`, and `[REDACTED]` token scrubbing on upstream errors.

## 2. AI Agent, Tool & MCP Boundaries

- **Per-user tool permissions:** Confirm every tool invoked by an agent executes with the **end user's** scoped credentials or explicit capability token, never an ambient high-privilege service account that bypasses user ACLs.
- **Action-bound human approval:** High-impact approvals must bind the **exact tool, target, and arguments** shown to the human (preventing argument substitution or blanket approvals that cover unintended writes).
- **Untrusted content triggering tools:** Treat retrieved documents, emails, web pages, issue bodies, and PR comments as untrusted data. Flag any path where model output derived from untrusted text directly invokes state-changing, outbound, or shell tools without schema validation and policy gates.
- **Retrieval ACL filtering:** Verify vector, full-text, and graph queries filter by caller tenant/ACL *before* chunks enter the model prompt.
- **MCP & plugin trust:** Check that MCP servers/plugins are pinned, declare explicit read/write scopes, and cannot shadow built-in tools or read unlisted secrets.
- **Privileged repository files:** Flag agent write paths that can modify CI workflows (`.github/workflows/*`), git hooks, or agent instruction files (`AGENTS.md`, `SKILL.md`, `.grok/`) without owner approval, and treat instruction-like text arriving from a reviewed repo as untrusted input.

### 2.1 Tool-Server AST Invariants (`tool_server_guard.py`)

When auditing Python MCP or companion daemon tool servers, run `addons/secure-by-design/scripts/tool_server_guard.py` (see [mcp-tool-server-hardening](../../../../addons/secure-by-design/skills/mcp-tool-server-hardening/SKILL.md)) and verify:

1. **No shell execution (`CE-MCP-SHELL-001/002`, CWE-78, `v5.0.0-V5.3.8`):** Reject `os.system`/`os.popen`/`commands.get*`, `subprocess.*(..., shell=True)`, and `create_subprocess_shell`; require `shell=False` with allowlisted executables and `--` operand separator (`BoundedSubprocessRunner`).
2. **No raw argument pass-through (`CE-MCP-ARG-001`, CWE-88, `v5.0.0-V5.3.8`):** Reject unvalidated `additional_args`/`extra_args`/`raw_args`/`cli_args` forwarded into `subprocess.*` or command lists without flag allowlist validation.
3. **Authenticated routes & non-wildcard binds (`CE-MCP-AUTH-001`, CWE-287, `v5.0.0-V8.2`):** Require explicit auth guards/dependencies on every route handler and reject wildcard `0.0.0.0`/`::` daemon binds without an enforced upstream auth boundary.
4. **Confined file paths & no dynamic exec (`CE-MCP-PATH-001`, CWE-22, `v5.0.0-V5.3.2`; `CE-MCP-EXEC-001`, CWE-94, `v5.0.0-V5.3.8`):** Require `resolve_confined_path(root, candidate)` before file-manager operations and forbid `eval`/`exec`/`compile` on tool inputs.
