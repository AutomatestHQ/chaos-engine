# IntelliJ IDEA Built-in MCP Server & Run Configs (2025.2+ / 2026.x)

Load when integrating coding agents with IntelliJ IDEA's built-in Model Context Protocol server (`Settings | Tools | MCP Server` or `Settings | AI | MCP Server`), refactoring Java/Kotlin safely, or committing `.run/*.run.xml`.

## 1. Enable & Connect Built-in MCP Server

JetBrains IDEs (2025.2+ / 2026.x) bundle an integrated MCP Server exposing project PSI, call hierarchies, inspections, refactoring, and run-configuration execution:

1. Open **Settings | Tools | MCP Server** (or **AI | MCP Server** in 2026 builds) and toggle **Enable MCP Server**.
2. Use built-in **Auto-Configure** (global or project scope) when configuring **Claude Code**, **Codex**, **VS Code**, or **GitHub Copilot CLI**.
3. For other hosts (Gemini CLI, Cursor, OpenCode, Grok): configure the IDE SSE / Streamable HTTP / stdio bridge URL manually in that host's MCP settings.
4. **Iron Law 7 Brave-Mode Safety:** leave IDE **Brave Mode** (auto-running terminal/run configs without confirmation) **disabled** unless explicitly approved by the owner.

## 2. Calling IntelliJ MCP from Agents

Prefer CLI mediation over loading raw MCP schemas into every turn (`tool.py mcp`):

```bash
chaos-engine tool mcp call <intellij-server> <tool-name> '<json-args>'
```

Use IDE MCP selectively where grep falls short:
- Cross-module polymorphic call hierarchies (`get_symbol_info` / call-tree inspection).
- Semantic Java/Kotlin renames/safe-delete respecting annotation processors and XML configs.
- Project compiler problems & inspection diagnostics before running full Maven builds.

## 3. Portable Run Configurations (`.run/*.run.xml`)

Commit shared TestNG/JUnit/Maven run templates under `.run/<Name>.run.xml` using `$PROJECT_DIR$` (never local home paths or secrets).

## Linked Skills

- [mcp-cli](../../mcp-cli/SKILL.md) | [java-coding.md](java-coding.md) | [vscode.md](vscode.md)
