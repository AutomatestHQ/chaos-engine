---
name: grok-host-hardening
description: "Configure/audit .grok TOML policy, hooks & MCP trust."
license: MIT
permissions:
  - read
---

# Grok Host Hardening (`.grok/`)

1. **Atomic TOML:** Precedence `/etc/grok/requirements.toml` > CLI > env > `.grok/config.toml` > `~/.grok/config.toml`; verify via `tomllib` + atomic `os.replace`.
2. **Isolation & Dedup:** `worktree_inherits_main_approvals = false`, `respect_gitignore = true`, and `[compat.claude]` + `[compat.cursor]` all `false` when co-installed.
3. **Fail-Safe Hooks & MCP Trust:** Emit JSON deny + `exit 2` (skipping Windows Store `exit 9009` stubs to `py -3`); audit `[mcp_servers.*]` shadowing and require `bearer_token_env_var`.

- TOML & sandbox caveats: [references/grok-config-and-sandbox.md](references/grok-config-and-sandbox.md)
- Hooks & MCP trust: [references/mcp-hooks-and-trust.md](references/mcp-hooks-and-trust.md)
- Posture check: [scripts/check_grok_posture.py](scripts/check_grok_posture.py)
