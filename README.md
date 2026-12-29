<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/brand/chaos-engine-lockup-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="docs/brand/chaos-engine-lockup-light.svg">
    <img alt="Chaos Engine Caliber Design System horizontal lockup" src="docs/brand/chaos-engine-lockup-light.svg" width="720">
  </picture>
</p>

<h1 align="center">Chaos Engine</h1>

<p align="center">
  <strong>Prompts Are Wishes. Hooks Are Laws.</strong><br>
  By <a href="https://www.automatest.org/"><strong>Automatest</strong></a> — mechanical pre-tool safety gates, a <code>&lt;= 9.5 KiB</code> always-loaded context budget, and persistent AST + session memory across 8 hook-integrated hosts + 2 instruction-only bots = 10 supported host targets on Python 3.14+ stdlib.
</p>

<p align="center">
  <a href="https://github.com/AutomatestHQ/chaos-engine/actions/workflows/ci.yml"><img src="https://github.com/AutomatestHQ/chaos-engine/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="https://docs.automatest.org/chaos/"><img src="https://img.shields.io/badge/docs-docs.automatest.org%2Fchaos-00335C.svg" alt="ChaosEngine Docs"></a>
  <a href="https://docs.automatest.org/"><img src="https://img.shields.io/badge/portal-docs.automatest.org-00335C.svg" alt="Automatest Docs Portal"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-526378.svg" alt="License: MIT"></a>
  <a href="docs/brand/BRAND.md"><img src="https://img.shields.io/badge/brand-Caliber%20v2.0-C4162A.svg" alt="Brand: Caliber Design System v2.0"></a>
  <a href="https://www.automatest.org/"><img src="https://img.shields.io/badge/by-Automatest-00335C.svg" alt="By Automatest"></a>
</p>

<p align="center">
  <strong>2-Minute Architecture &amp; Live 03:46 Install Walkthrough:</strong>
  <a href="https://youtu.be/y8qPs1lcnTw">Prompts Suggest. Mechanical Hooks Enforce. | Chaos Engine Caliber 2.0</a>
</p>

Most AI coding setups rely on copy-pasted `CLAUDE.md`, `AGENTS.md`, and `.cursor/rules` files that dump **40–50 KB** into every turn, drift across teammates' tools, and silently lose authority when context fills up.

ChaosEngine gives **Claude Code**, **Codex**, **Grok CLI / Grok Build**, **GitHub Copilot CLI**, **OpenCode**, **Antigravity**, **Cursor**, and **Gemini CLI** (plus instruction-only bots **Grok Bot** and **OpenBot**) one deterministic lifecycle: **Research -> Plan -> Implement -> Verify -> Adversarial Review -> Learn**.

<p align="center">
  <img src="docs/assets/chaos-safety-and-portability.svg" alt="ChaosEngine PreToolUse Exit-2 Safety Gate, 9.5 KiB Context Cap, and 10-Host Portability" width="920">
</p>

<p align="center">
  <img src="docs/assets/chaosengine-hero-demo.svg" alt="ChaosEngine Live Plan TUI and Mechanical Safety Gates" width="920">
</p>

ChaosEngine sends no usage data. **Zero telemetry.** Works offline after install.

## Why Not Just `CLAUDE.md` or `AGENTS.md`?

| What breaks in raw agent setups | Uncontracted AI agent | With ChaosEngine |
| --- | --- | --- |
| **9-second destructive ops** | Runs `rm -rf`, force-pushes, or leaks `.env` tokens when prompt context saturates | **5-layer hook pipeline (`guard.py` `exit 2`)** enforces **66 preventive** and **73 observational** matchers pre-tool |
| **50 KB prompt bloat** | Dumps monolithic instructions into every turn, burning quota and dropping rules | **L0/L1/L2 progressive disclosure** caps always-loaded context at **`<= 9.5 KiB`** (`7,086 B` measured; L2 cards `<= 4.5 KiB`) + `caveman=ultra` |
| **"All tests pass!" hallucinations** | Claims completion or weakens assertions without running real verification gates | **`ponytail=ultra`** minimal diffs + **`test_run_recorder.py` & `pre-done`** fresh receipts + isolated **fresh-context adversarial review** (PDCA cap = 3) |
| **Goldfish repo amnesia** | Re-greps 500k LOC from scratch every session and repeats failed fixes | **`retrieve_justification.py`** queries **Graphify** (AST call graph), **MemPalace** (session decisions), and **Domain Vault** (`[[wikilinks]]`) pre-grep |
| **Multi-host config drift** | Rewrites separate rules per IDE or CLI and pollutes team repos | **Single contract & `tool.py`** portable across all **10 supported host targets** with zero git noise in user scope |

## 60-Second Quickstart

### Option A — Zero-Git-Noise User-Level Install (Recommended for solo evaluation)

Works across every repository on your machine without adding a single untracked file to `git status`.

macOS or Linux:

```bash
curl -fsSL https://raw.githubusercontent.com/AutomatestHQ/chaos-engine/main/install | sh
```

Windows PowerShell:

```powershell
irm https://raw.githubusercontent.com/AutomatestHQ/chaos-engine/main/install | iex
```

> **Supply-Chain Pinning & Rollback:** Pin an immutable 40-hex commit with `.sha256` verification, scoped pre-install backup, and automatic rollback via `--version <40-hex>` (mutable `HEAD` or mismatched checksums are refused; see [docs/install.md](docs/install.md)).

### Option B — Project-Level Install (Teams / CI / committed repo hooks & packs)

Append `-s -- --scope project` to the POSIX command above (for example, `... | sh -s -- --scope project`), or run on Windows PowerShell:

```powershell
& ([scriptblock]::Create((irm https://raw.githubusercontent.com/AutomatestHQ/chaos-engine/main/install))) -Scope project
```

Legacy direct wrappers (supported until `2027-01-23`; append `-s -- --scope project` for project scope):

```bash
curl -fsSL "https://raw.githubusercontent.com/AutomatestHQ/chaos-engine/main/install.sh" | bash
```

```powershell
irm "https://raw.githubusercontent.com/AutomatestHQ/chaos-engine/main/install.ps1" | iex
```

A project-scope install also adds a daily per-user store-refresh timer; `--no-store-schedule` (`-NoStoreSchedule`) turns it off, and `uninstall` removes it.

### Option C — Ask Your AI Agent to Install ChaosEngine

Hand your coding agent this repository URL and [llms.txt](llms.txt) (the self-contained install guide):

> `Read https://github.com/AutomatestHQ/chaos-engine and https://raw.githubusercontent.com/AutomatestHQ/chaos-engine/main/llms.txt, install ChaosEngine in user scope, and run doctor.`

Reproducible terminal recordings: [chaos-safety-and-portability.tape](docs/assets/chaos-safety-and-portability.tape) · [install-doctor-demo.tape](docs/assets/install-doctor-demo.tape).

Defaults on: `caveman=ultra`, `ponytail=ultra`, radio silence, **MemPalace**, **Graphify**, and the **sticky tracker** (`plan.pane_mode=auto`). A user install and a project install coexist; **project wins automatically**.

## 8 hook-integrated hosts + 2 instruction-only bots = 10 supported host targets

| Host | Native Hook Mechanism | Shared Contract & Skills | Guide |
| --- | --- | --- | --- |
| **Claude Code** | `settings.json` (`SessionStart`..`Stop`) | `CLAUDE.md` + `.claude/skills/` | [claude.md](docs/guides/tools/claude.md) |
| **Codex** | `.codex/hooks.json` (`matchers.json`) | `AGENTS.md` + `.agents/skills/` | [codex.md](docs/guides/tools/codex.md) |
| **Grok CLI / Grok Build** | `.grok/hooks/chaos-engine.json` | `AGENTS.md` + `.grok/plugins/` | [grok.md](docs/guides/tools/grok.md) |
| **Cursor** | `.cursor/hooks.json` (`failClosed` guards) | `AGENTS.md` + `.agents/skills/` | [cursor.md](docs/guides/tools/cursor.md) |
| **Antigravity** | `.agents/hooks.json` (`injectSteps`) | `AGENTS.md` + `GEMINI.md` | [antigravity.md](docs/guides/tools/antigravity.md) |
| **GitHub Copilot CLI** | `.github/hooks/chaos-engine.json` | `.github/copilot-instructions.md` | [copilot.md](docs/guides/tools/copilot.md) |
| **OpenCode** | `.opencode/plugins/chaos-engine/index.js` | `AGENTS.md` + plugin tools | [opencode.md](docs/guides/tools/opencode.md) |
| **Gemini CLI** | `.gemini/settings.json` (`launch.js`) | `GEMINI.md` + `.agents/skills/` | [gemini.md](docs/guides/tools/gemini.md) |

Full measured host capability matrix: [host-parity-matrix.md](harness/references/host-parity-matrix.md).

## How it works

### 5-Layer Portable Hook & Safety Pipeline

<p align="center">
  <img src="docs/assets/chaosengine-hook-pipeline.svg" alt="ChaosEngine 5-Layer Portable Hook and Guard Pipeline" width="920">
</p>

```mermaid
flowchart LR
  H["1. Host Config (8 hook-integrated hosts + matchers.json)"] --> L["2. Launcher (launch.py + fast_path)"]
  L --> K["3. Kernel (TOOL_ALIASES + Output Adapters)"]
  K --> G["4. Guard Core (entry / delete / secret / plan / reflection)"]
  G --> S["5. CLI & Atomic State (tool.py / vault / JSONL)"]
```

### Default Single-Mode Delivery Lifecycle

```mermaid
flowchart LR
  P["1. Plan + Goal"] --> B["2. git fetch & Fresh Branch"]
  B --> I["3. Solo Slice + Local Checks"]
  I --> C["4. Commit & Push"]
  C -->|"More slices"| I
  C -->|"Final push"| D["5. Draft PR"]
  D --> R["6. Fresh-Context Adversarial Review + CI"]
  R -->|"Findings"| I
  R -->|"Green & Approved"| M["7. Ready for Review"]
```

### Persistent Context Engine

```mermaid
flowchart TB
  Q["Agent Query (tool.py retrieve / brain explain)"] --> MP["MemPalace (Session & Project Memory)"]
  Q --> GF["Graphify (Code Symbol & Call Graph)"]
  Q --> DV["Domain Vault (Obsidian raw/ + wiki/)"]
  MP --> CTX["Compact Grounded Context"]
  GF --> CTX
  DV --> CTX
```

## Documentation

| Guide | Where |
| --- | --- |
| Official Docs | [ChaosEngine Docs](https://docs.automatest.org/chaos/) · [Automatest Hub](https://docs.automatest.org/) |
| Get started | [Docs home](docs/README.md) |
| Golden path & flags | [docs/install.md](docs/install.md#golden-path-first-run) |
| Architecture & trust boundaries | [docs/guides/architecture.md](docs/guides/architecture.md) |
| Delivery loop | [docs/explanation/delivery-loop.md](docs/explanation/delivery-loop.md) |
| Settings & keywords | [Settings](docs/reference/settings.md), [Keywords](docs/reference/keywords.md) |
| Brand & Social Preview export | [Caliber Design System v2.0 spec](docs/brand/BRAND.md#social-preview-export), [Social Preview SVG](docs/assets/social-preview-1280x640.svg) |
| For AI agents | [AGENTS.md](AGENTS.md), [llms.txt](llms.txt), [agent reference](docs/agents/reference.md) |

## Directory map

| Path | What |
| --- | --- |
| `harness/` | Canonical skills, L2 references, hooks, runtime, and `tool.py` |
| `installer/` | Zero-dependency stdlib bootstrap and install sources |
| `docs/` | Human docs, **Caliber Design System v2.0** brand assets, animated SVGs, layout map |
| `evals/` | Evaluation fixtures |
| `scripts/` | CI validators, budget checkers, and generators |
| `tests/` | Cross-OS test suite |
| `addons/` | Optional add-on trees |

Root `tool.py`, `bootstrap.py`, and `install.py` forward into `harness/` and `installer/`. Full map: [docs/layout.md](docs/layout.md).

## Pin, verify, uninstall

`--version <40-hex>` pins a commit. A release pin is refused when its `.sha256` does not match. Upgrades create a scoped pre-install backup, default to keeping user edits (`.chaos-engine-state/upgrade-report.md`), and roll back automatically on failure. `verify` names drift. `uninstall` keeps edited files. See [docs/install.md](docs/install.md).

Optional companion: **ICM Architect**. Opt out with `--without-icm-architect`.

## Automatest Open-Source Ecosystem

Maintained by **[Automatest](https://www.automatest.org/)** ([GitHub @AutomatestHQ](https://github.com/AutomatestHQ) · [Docs Hub](https://docs.automatest.org/)) alongside **[SHAFT Engine](https://github.com/AutomatestHQ/shaft)** ([Guide](https://docs.automatest.org/shaft/) · [JavaDocs](https://automatesthq.github.io/shaft/)), **[ChaosCut](https://github.com/AutomatestHQ/chaos-cut)** (commercial-safe modular AI video & studio production engine), and **[ChaosTerminal](https://github.com/AutomatestHQ/chaos-terminal)**.

## Contributing and license

See [CONTRIBUTING.md](CONTRIBUTING.md), [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md), [SECURITY.md](SECURITY.md), and [LICENSE](LICENSE). MIT licensed.
