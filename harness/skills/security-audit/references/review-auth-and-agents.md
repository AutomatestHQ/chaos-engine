# Security Review: Web Auth & AI Agents

Cite OWASP ASVS 5.0.0 (`v5.0.0-V<ch>.<sec>`) and CWE ids per [security-pyramid.md](security-pyramid.md). Pair with [ai-llm-agent-architecture.md](../../data-and-ai-systems/references/ai-llm-agent-architecture.md) and [mcp-hooks-and-trust.md](../../grok-host-hardening/references/mcp-hooks-and-trust.md).

## 1. Web Auth & Parsing Boundaries (ASVS 5.0.0)

- **Router vs authorizer parsing (`v5.0.0-V8.2`, `V8.3`):** Compare path normalization, trailing slashes, `%2f`, case sensitivity, and `X-HTTP-Method-Override` between middleware and handlers.
- **Reset & recovery (`v5.0.0-V6.4`, CWE-640):** Require CSPRNG entropy, short TTL, single-use redeem, rate limits, no user-enumeration oracle, and session revocation on reset.
- **Session & tokens (`v5.0.0-V7.2`, `V7.4`, `V9.1`, `V9.2`):** Revoke server sessions on logout/password/role changes; reject JWT `alg=none`, pin algorithms, validate `iss`, `aud`, and `exp`.
- **OAuth & SSO (`v5.0.0-V10.2`, `V10.3`, `V10.5`):** Enforce `state` + PKCE, exact `redirect_uri`, `iss`/`aud` checks, and verified email before account auto-linking.
- **Volatile BYOK & quota (`v5.0.0-V7.2`, CWE-922):** Keep BYOK keys only in heap state (`useState`, purge legacy storage). Lazy-load GIS OAuth, hold short-lived tokens in `sessionStorage` only (never proxied), and pass `x-goog-user-project` so callers bill their own quota.
- **Edge `/api/llm-proxy` (`v5.0.0-V8.2`, CWE-209):** Enforce `ALLOWED_PROD_ORIGINS`, per-IP rate limits, server-locked RAG system prompt (`HTTP 400` on override), `Cache-Control: no-store`, and `[REDACTED]` error scrubbing.

## 2. AI Agent, Tool & MCP Boundaries

- **Per-user tool permissions:** Execute tools with the **end user's** scoped credentials, never an ambient high-privilege service account.
- **Action-bound approval:** Bind human approval to the **exact tool, target, and arguments** shown (no substitution or blanket writes).
- **Untrusted content:** Treat retrieved docs, emails, web pages, issues, and PR comments as untrusted data; gate model-derived state-changing, outbound, or shell calls behind schema validation and policy.
- **Retrieval ACLs:** Filter vector, full-text, and graph queries by caller tenant/ACL *before* prompt injection.
- **MCP & plugin trust:** Pin servers/plugins (reject unpinned `uvx`/`npx` or non-schema root keys), declare read/write scopes, block raw-`exec` TCP bridges (`:9876`) and self-mutating `npx/bunx ... skills update` or `uv pip install --system`, enforce `DISABLE_TELEMETRY=true` against `postinstall` `$HOME` ID writers, and prevent tool shadowing or unlisted secret reads.
- **Privileged repo files:** Require owner approval before modifying `.github/workflows/*`, git hooks, `AGENTS.md`, `SKILL.md`, or `.grok/`; treat reviewed repo text as untrusted.

### 2.1 Tool-Server AST Invariants (`tool_server_guard.py`)

Run `addons/secure-by-design/scripts/tool_server_guard.py` (opt-in `addons/secure-by-design/skills/mcp-tool-server-hardening/SKILL.md`) on Python MCP/daemon servers:

1. **No shell (`CE-MCP-SHELL-001/002`, CWE-78, `V5.3.8`):** Reject `os.system`/`popen`/`startfile`, `subprocess.*(..., shell=True)`, `create_subprocess_shell`; require `shell=False`, allowlists, and `--` (`BoundedSubprocessRunner`).
2. **No raw args (`CE-MCP-ARG-001`, CWE-88, `V5.3.8`):** Block unvalidated `additional_args`/`extra_args`/`raw_args`/`cli_args` forwarded to `subprocess.*` or command lists.
3. **Auth & binds (`CE-MCP-AUTH-001`, CWE-287, `V8.2`):** Require auth guards on route handlers and reject wildcard `0.0.0.0`/`::`/`""` binds without upstream auth.
4. **Paths & exec (`CE-MCP-PATH-001`, CWE-22, `V5.3.2`; `CE-MCP-EXEC-001`, CWE-94, `V5.3.8`):** Require `resolve_confined_path(root, candidate)` before file ops; forbid `eval`/`exec`/`compile`.
