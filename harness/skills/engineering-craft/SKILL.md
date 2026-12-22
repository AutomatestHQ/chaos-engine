---
name: engineering-craft
description: "Language-agnostic code craft: clarity, invariants, APIs."
license: MIT
permissions:
  - read
  - write
---

# Engineering Craft

Construction standards, language-agnostic. Load ONE card.

## Cards

| Need | Load |
| --- | --- |
| Boundaries and types | [boundaries-and-types.md](references/boundaries-and-types.md) |
| OOP & test composition principles | [oop-principles.md](references/oop-principles.md) |
| Java 17/21+ LTS & ThreadLocal hygiene | [java-coding.md](references/java-coding.md) |
| Strict TypeScript & Playwright fixtures | [typescript-coding.md](references/typescript-coding.md) |
| Modularity and refactoring | [modularity-and-refactoring.md](references/modularity-and-refactoring.md) |
| Concurrency, PTY/tmux streaming & perf | [concurrency-and-perf.md](references/concurrency-and-perf.md) |
| Performance profiling & budgets | [performance-and-budgets.md](references/performance-and-budgets.md) |
| Cross-OS & minimal-env portability | [cross-os-portability.md](references/cross-os-portability.md) |
| VS Code & IntelliJ IDEA MCP Server | [vscode.md](references/vscode.md), [intellij-idea-mcp.md](references/intellij-idea-mcp.md) |
| Code review standards | [code-review-standards.md](references/code-review-standards.md) |
| Change-review method (3 lenses & hazards) | [change-review-method.md](references/change-review-method.md) |
| Review finding contract & refutation rules | [finding-contract.md](references/finding-contract.md) |
| Bug-hunt delta (units, cascades, AI hazards) | [bug-hunt-delta.md](references/bug-hunt-delta.md) |

## Rules

- Brain first: run Graphify (`tool.py brain explain` / `tool.py graphify query|affected`) before refactoring boundaries and `tool.py memory query` for module invariants.
- Clarity over cleverness. Minimal public surface.
- Invariants explicit in types/tests, not comments.
- No speculative abstraction (rule of three).
