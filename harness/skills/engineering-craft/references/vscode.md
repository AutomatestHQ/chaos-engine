# VS Code Workspace, Debug & MCP Integration

Load when configuring `.vscode/` project ergonomics for TypeScript, Playwright, Python, or Java/Maven teams.

## 1. Committed vs Gitignored Files

| File | Track in Git? | Purpose |
| --- | --- | --- |
| `.vscode/extensions.json` | Yes | Recommended formatter, test runner, language extensions |
| `.vscode/tasks.json` | Yes | Cross-OS build, lint, Maven/pytest/Playwright tasks |
| `.vscode/launch.json` | Yes | Debug profiles (single pytest/JUnit/Playwright spec, attach JVM) |
| `.vscode/mcp.json` | Yes (stdio CLI only, zero secrets) | Project MCP servers referencing `${workspaceFolder}` / env vars |
| `.vscode/settings.json` | Shared baseline only | Formatter-on-save, strict test discovery, excluding build outputs |
| `.vscode/*.local.json` | **Never** (gitignore) | Personal workstation paths or secrets |

## 2. Cross-OS & Test Runner Setup

- Use `${workspaceFolder}` and `${config:...}` variables in `tasks.json` / `launch.json`—never absolute user home paths.
- Specify explicit `windows` / `osx` / `linux` blocks in `tasks.json` when invoking Maven (`mvnw.cmd` vs `./mvnw`) or Python venvs.
- For Playwright debugging: use the official Playwright VS Code extension (`ms-playwright.playwright`) or `launch.json` `--debug` task cleanly.
- For Java/Maven: pair `vscjava.vscode-java-pack` with `surefire-watch` args and JVM `-agentlib:jdwp=transport=dt_socket,...` attach targets.
- Dev Containers (`.devcontainer/devcontainer.json`): pin base image digest, forward `DISPLAY`/Playwright browsers cache if needed, never mount secrets into image build layers.

## 3. Anti-Patterns

- Never commit workstation-absolute interpreter paths (`C:\Users\...`, `/Users/...`) or inline API tokens into `.vscode/settings.json` or `.vscode/mcp.json`.

## Linked Skills

- [cross-os-portability.md](cross-os-portability.md) | [intellij-idea-mcp.md](intellij-idea-mcp.md)
