# Gemini CLI

Host id: `gemini`.

Install following [INSTALL.md](../../install.md). Auto-detection never silently enables Gemini; opt in explicitly via `--hosts gemini` or `CHAOS_ENGINE_HOST=gemini`. Hook dispatch runs natively through the cross-OS Node launcher (`hooks/launch.js`) with 1:1 parity to `hooks/launch.py` (including linked-worktree guard seeding, fast-path `SKILL.md` / L2 reference reads, single-mode budget exemptions, and optional `< 5 ms` `hook_daemon.py` forwarding).

## Installed files & event mapping

- **Instructions:** `GEMINI.md` at repository root and shared `.agents/skills/chaos-engine/SKILL.md` (ChaosEngine intentionally avoids duplicating `.gemini/skills/chaos-engine/SKILL.md`).
- **MCP config (`.gemini/settings.json`):** Emits portable `command` and `args` keys cleanly without overwriting non-ChaosEngine user servers.
- **Hook events:** Registers `SessionStart`, `SessionEnd`, `BeforeAgent` (`UserPromptSubmit`), `AfterAgent` (`Stop`), `BeforeModel` (`PreToolUse`, exit `2` enforces block), `AfterModel` (observe-only), `BeforeTool` (`PreToolUse`), `AfterTool` (`PostToolUse`), `BeforeToolSelection`, `PreCompress` (`PreCompact`), and `Notification`.

Published context and instruction caps are `unknown`. See [capability profiles](../../../harness/references/installer-program.md#capability-profiles) and the [tester start](../start-tester.md) guide (no Java required).

<!-- host-doc-example: gemini
entry: GEMINI.md
paths: GEMINI.md, .gemini/settings.json
config_keys: context, hooks, mcpServers
-->
