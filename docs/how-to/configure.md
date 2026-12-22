# Configure ChaosEngine

ChaosEngine resolves every setting deterministically using six layers. Explicit CLI flags always override environment variables, which override configuration files.

## Resolution precedence

```mermaid
flowchart TD
    accTitle: Config precedence
    accDescr: A flag wins, then an environment variable, then local, project, and user files, then the default.
    Flag[CLI Flag] --> Env[Environment Var]
    Env --> Local[.chaos-engine-local.toml]
    Local --> Project[.chaos-engine.toml]
    Project --> User[~/.config/chaos-engine/config.toml]
    User --> Default[Built-in Default]
```

## Common TOML settings

Create or edit `.chaos-engine.toml` at your repository root (shared with teammates) or `.chaos-engine-local.toml` (git-ignored personal overrides):

```toml
[execution]
mode = "single"            # "single" (default solo + Draft PR) or "orchestrated"

[components]
caveman = true             # ultra-terse technical replies
ponytail = true            # direct, citation-first prose
memory = true              # persistent cross-session MEMORY.md
mempalace = true           # session transcript search
graphify = true            # repository call-graph index

[overlay]
vault_mode = true          # raw/ (immutable) + wiki/ Domain Vault
commit = false             # true stores compiled KB under docs/business-kb/

[plan]
sticky_checklist = true
auto_pane = true
```

List-valued options (such as `mcp.servers` or `addons.enabled`) union when merged across user and project layers unless documented as overriding. All keys, types, and CLI equivalents live in the generated [settings reference](../reference/settings.md).

## Next steps

- [Opt in or out](opt-in-or-out.md)
- [Settings reference](../reference/settings.md)
- [Agent reference](../agents/reference.md)
