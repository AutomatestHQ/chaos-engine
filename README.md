<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/brand/lockup-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="docs/brand/lockup-light.svg">
    <img alt="ChaosEngine Quantum Mandate lockup" src="docs/brand/lockup-light.svg" width="720">
  </picture>
</p>

<h1 align="center">ChaosEngine</h1>

<p align="center">
  <strong>Turn Any AI Coding Agent Into a Disciplined Software Architect.</strong><br>
  By <a href="https://www.automatest.org/"><strong>Automatest</strong></a> — a portable, provider-neutral working contract, hook pipeline, and memory engine across 8 hook-integrated hosts + 2 instruction-only bots = 10 supported host targets on Python 3.14+ stdlib.
</p>

<p align="center">
  <a href="https://github.com/AutomatestHQ/chaos-engine/actions/workflows/ci.yml"><img src="https://github.com/AutomatestHQ/chaos-engine/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="https://docs.automatest.org/chaos/"><img src="https://img.shields.io/badge/docs-docs.automatest.org%2Fchaos-2F7DFF.svg" alt="ChaosEngine Docs"></a>
  <a href="https://docs.automatest.org/"><img src="https://img.shields.io/badge/portal-docs.automatest.org-0969da.svg" alt="Automatest Docs Portal"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue.svg" alt="License: MIT"></a>
  <a href="docs/brand/BRAND.md"><img src="https://img.shields.io/badge/brand-Quantum%20Mandate-FF3B4D.svg" alt="Brand: Quantum Mandate"></a>
  <a href="https://www.automatest.org/"><img src="https://img.shields.io/badge/by-Automatest-10141C.svg" alt="By Automatest"></a>
</p>

ChaosEngine gives **Claude Code**, **Codex**, **Grok CLI / Grok Build**, **GitHub Copilot CLI**, **OpenCode**, **Antigravity**, **Cursor**, and **Gemini CLI** (plus instruction-only bots **Grok Bot** and **OpenBot**) one deterministic lifecycle: **Research -> Plan -> Implement -> Verify -> Adversarial Review -> Learn**.

<p align="center">
  <img src="docs/assets/chaosengine-hero-demo.svg" alt="ChaosEngine Live Plan TUI and Mechanical Safety Gates" width="920">
</p>

ChaosEngine sends no usage data. Zero telemetry. Works offline after install.

## One-command install

### Default — User-Level Install (Recommended, works across all repos with zero git noise)

macOS or Linux:

```bash
curl -fsSL "https://raw.githubusercontent.com/AutomatestHQ/chaos-engine/main/install.sh" | bash
```

Windows PowerShell:

```powershell
irm "https://raw.githubusercontent.com/AutomatestHQ/chaos-engine/main/install.ps1" | iex
```

### Project-Level Install (Teams / CI / committed repo hooks & packs)

macOS or Linux:

```bash
curl -fsSL "https://raw.githubusercontent.com/AutomatestHQ/chaos-engine/main/install.sh" | bash -s -- --scope project
```

Windows PowerShell:

```powershell
& ([scriptblock]::Create((irm "https://raw.githubusercontent.com/AutomatestHQ/chaos-engine/main/install.ps1"))) -Scope project
```

A project-scope install also adds a daily per-user store-refresh timer; `--no-store-schedule` (`-NoStoreSchedule`) turns it off, and `uninstall` removes it.

**Ask Your AI Agent to Install ChaosEngine:** hand the agent this repository URL and [llms.txt](llms.txt). That page is the self-contained install guide. Reproducible terminal recording: [install-doctor-demo.tape](docs/assets/install-doctor-demo.tape).

Defaults on: `caveman=ultra`, `ponytail=ultra`, radio silence, **MemPalace**, **Graphify**, and the **sticky tracker** (`plan.pane_mode=auto`). A user install and a project install coexist; **project wins automatically**.

## Without vs. With ChaosEngine

| Failure mode | Uncontracted AI agent | With ChaosEngine |
| --- | --- | --- |
| Context amnesia | Re-discovers the repo from scratch every turn | **MemPalace + Graphify + Domain Vault** recall verified symbols, decisions, and `[[wikilinks]]` |
| Silent destructive ops | Runs `rm -rf`, force-pushes, or edits secrets | **5-layer hook pipeline** blocks unsafe deletes, leaked credentials, and unapproved plans pre-tool |
| Prompt bloat | Dumps 50 KB of instructions into every turn | **L0/L1/L2 progressive disclosure** keeps always-loaded context <= 9.5 KiB and L2 domain cards <= 4.5 KiB |
| Unverified "done" | Claims tests pass without running gates | **Pre-done & reflection gates** enforce fresh evidence, PDCA cap, and isolated adversarial review |
| Host lock-in | Rewrites rules per IDE or CLI | **Single contract & `tool.py`** portable across all 10 supported host targets plus CI parity matrix |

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
| Official Docs Portal | [ChaosEngine Docs (`docs.automatest.org/chaos`)](https://docs.automatest.org/chaos/) · [Unified Automatest Docs (`docs.automatest.org`)](https://docs.automatest.org/) |
| Get started (in-repo) | [Docs home](docs/README.md) |
| Golden path & flags | [docs/install.md](docs/install.md#golden-path-first-run) |
| Architecture & trust boundaries | [docs/guides/architecture.md](docs/guides/architecture.md) |
| Delivery loop | [docs/explanation/delivery-loop.md](docs/explanation/delivery-loop.md) |
| Settings & keywords | [Settings](docs/reference/settings.md), [Keywords](docs/reference/keywords.md) |
| Brand & Social Preview export | [Quantum Mandate spec](docs/brand/BRAND.md#social-preview-export), [Social Preview SVG](docs/assets/social-preview-1280x640.svg) |
| For AI agents | [AGENTS.md](AGENTS.md), [llms.txt](llms.txt), [agent reference](docs/agents/reference.md) |

## Directory map

| Path | What |
| --- | --- |
| `harness/` | Canonical skills, L2 references, hooks, runtime, and `tool.py` |
| `installer/` | Zero-dependency stdlib bootstrap and install sources |
| `docs/` | Human docs, **Quantum Mandate** brand assets, animated SVGs, layout map |
| `evals/` | Evaluation fixtures |
| `scripts/` | CI validators, budget checkers, and generators |
| `tests/` | Cross-OS test suite |
| `addons/` | Optional add-on trees |

Root `tool.py`, `bootstrap.py`, and `install.py` forward into `harness/` and `installer/`. Full map: [docs/layout.md](docs/layout.md).

## Pin, verify, uninstall

`--version <40-hex>` pins a commit. A release pin is refused when its `.sha256` does not match. Upgrades create a scoped pre-install backup, default to keeping user edits (`.chaos-engine-state/upgrade-report.md`), and roll back automatically on failure. `verify` names drift. `uninstall` keeps edited files. See [docs/install.md](docs/install.md).

Optional companion: **ICM Architect**. Opt out with `--without-icm-architect`.

## Automatest Open-Source Ecosystem

**ChaosEngine** is built and maintained by **[Automatest](https://www.automatest.org/)** ([GitHub @AutomatestHQ](https://github.com/AutomatestHQ) · [Unified Docs Portal](https://docs.automatest.org/)) alongside two open-source sibling projects:

- **[SHAFT Engine](https://github.com/AutomatestHQ/shaft)** ([User Guide](https://docs.automatest.org/shaft/) · [JavaDocs](https://automatesthq.github.io/shaft/)) — Unified Java 25 & agentic test automation engine across Web, Mobile, API, CLI, Database, and Desktop.
- **[ChaosTerminal](https://github.com/AutomatestHQ/chaos-terminal)** — Zero-trust hardware-locked mobile & cross-OS workstation terminal multiplexer for remote AI coding sessions.

## Contributing and license

See [CONTRIBUTING.md](CONTRIBUTING.md), [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md), [SECURITY.md](SECURITY.md), and [LICENSE](LICENSE). MIT licensed.
