# Fail-Safe Hooks and MCP Shadowing Defense

1. **Placement:** Invariants -> `.grok/rules/*.md`; 2-7 step flows -> `SKILL.md`; hard blocks -> `PreToolUse` + CI gate.
2. **`PreToolUse`:** Return `{"decision":"block","reason":"..."}` + `exit 2`; fall through Windows Store `9009` stubs to `py -3`.
3. **MCP Trust:** Project `[mcp_servers.<name>]` overrides user servers; `audit_grok_mcp_shadowing` flags command/URL overrides and literal keys.
