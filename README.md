<div align="center">

<p align="center">
  <a href="https://docs.automatest.org/chaos/#gh-light-mode-only"><img src="docs/brand/chaos-engine-lockup-light.svg#gh-light-mode-only" alt="Chaos Engine" width="313" height="72"></a><a href="https://docs.automatest.org/chaos/#gh-dark-mode-only"><img src="docs/brand/chaos-engine-lockup-dark.svg#gh-dark-mode-only" alt="Chaos Engine" width="313" height="72"></a>
  <br>
  <sub>by <a href="https://www.automatest.org/"><strong>Automatest</strong></a></sub>
</p>

<p align="center">
  <strong>Prompts Are Wishes. Hooks Are Laws.</strong><br>
  Mechanical pre-tool safety gates, &lt;= 9.5 KB (9,500 B) context budget, and persistent memory across 10 AI coding hosts.
</p>

<p align="center">
  <a href="https://github.com/AutomatestHQ/chaos-engine/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/AutomatestHQ/chaos-engine/ci.yml?branch=main&style=flat-square&labelColor=0F172A&label=ci" alt="CI"></a>
  <a href="https://docs.automatest.org/chaos/"><img src="https://img.shields.io/badge/docs-docs.automatest.org%2Fchaos-C4162A?style=flat-square&labelColor=0F172A" alt="Docs"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-526378?style=flat-square&labelColor=0F172A" alt="License"></a>
  <a href="https://www.automatest.org/"><img src="https://img.shields.io/badge/ecosystem-Automatest-00335C?style=flat-square&labelColor=0F172A" alt="Automatest Ecosystem"></a>
</p>

<p align="center">
  <a href="https://raw.githubusercontent.com/AutomatestHQ/.github/81038a2463cdfbf7af0df011f43d6778f7169019/profile/assets/heroes/chaos-engine/hero-light.gif#gh-light-mode-only"><img src="https://raw.githubusercontent.com/AutomatestHQ/.github/81038a2463cdfbf7af0df011f43d6778f7169019/profile/assets/heroes/chaos-engine/hero-light.gif#gh-light-mode-only" alt="Chaos Engine live workflow demo" width="820" height="461"></a><a href="https://raw.githubusercontent.com/AutomatestHQ/.github/81038a2463cdfbf7af0df011f43d6778f7169019/profile/assets/heroes/chaos-engine/hero-dark.gif#gh-dark-mode-only"><img src="https://raw.githubusercontent.com/AutomatestHQ/.github/81038a2463cdfbf7af0df011f43d6778f7169019/profile/assets/heroes/chaos-engine/hero-dark.gif#gh-dark-mode-only" alt="Chaos Engine live workflow demo" width="820" height="461"></a>
</p>

<p align="center">
  <sub><strong>Walkthrough:</strong> <a href="https://youtu.be/y8qPs1lcnTw">Prompts Suggest. Mechanical Hooks Enforce. | Chaos Engine Caliber 2.0</a></sub>
</p>

</div>

Most AI coding setups rely on copy-pasted `CLAUDE.md`, `AGENTS.md`, and `.cursor/rules` files that dump **40–50 KB** into every turn, drift across tools, and silently lose authority when context fills up. ChaosEngine gives **8 hook-integrated hosts + 2 instruction-only bots = 10 supported host targets** one deterministic lifecycle on Python 3.14+ stdlib: **Research -> Plan -> Implement -> Verify -> Adversarial Review -> Learn**.

ChaosEngine sends no usage data. **Zero telemetry.** Works offline after install.

## Quickstart

### Deterministic (1-liner)

```bash
curl -fsSL https://raw.githubusercontent.com/AutomatestHQ/chaos-engine/main/install | sh
```

<details>
<summary>Windows PowerShell</summary>

```powershell
irm https://raw.githubusercontent.com/AutomatestHQ/chaos-engine/main/install | iex
```

For project-level installs (teams / CI / committed hooks & packs), append `-s -- --scope project` on POSIX or pass `-Scope project` in PowerShell. See [docs/install.md](docs/install.md) for `--no-store-schedule` and pinning flags.

</details>

### Agentic (1-liner)

Ask Your AI Agent to Install ChaosEngine using this repository and [llms.txt](llms.txt):

```text
Inspect my OS and read https://github.com/AutomatestHQ/chaos-engine and https://raw.githubusercontent.com/AutomatestHQ/chaos-engine/main/llms.txt, run the dry-run check first, then install ChaosEngine in user scope and verify with doctor without committing secrets.
```

Defaults on: `caveman=ultra`, `ponytail=ultra`, radio silence, **MemPalace**, **Graphify**, and the **sticky tracker** (`plan.pane_mode=auto`). A user install and a project install coexist; **project wins automatically**.

## Why Not Just `CLAUDE.md` or `AGENTS.md`?

| What breaks in raw agent setups | Uncontracted AI agent | With ChaosEngine |
| :--- | :--- | :--- |
| **9-second destructive ops** | Runs `rm -rf`, force-pushes, or leaks `.env` tokens when prompt context saturates | **5-layer hook pipeline (`guard.py` `exit 2`)** enforces **66 preventive** and **73 observational** matchers pre-tool |
| **50 KB prompt bloat** | Dumps monolithic instructions into every turn, burning quota and dropping rules | **L0/L1/L2 progressive disclosure** caps always-loaded context at **`<= 9.5 KiB`** (`7,086 B` measured; L2 cards `<= 4.5 KiB`) + `caveman=ultra` |
| **"All tests pass!" hallucinations** | Claims completion or weakens assertions without running real verification gates | **`ponytail=ultra`** minimal diffs + **`test_run_recorder.py` & `pre-done`** fresh receipts + isolated **fresh-context adversarial review** (PDCA cap = 3) |
| **Goldfish repo amnesia** | Re-greps 500k LOC from scratch every session and repeats failed fixes | **`retrieve_justification.py`** queries **Graphify** (AST call graph), **MemPalace** (session decisions), and **Domain Vault** (`[[wikilinks]]`) pre-grep |
| **Multi-host config drift** | Rewrites separate rules per IDE or CLI and pollutes team repos | **Single contract & `tool.py`** portable across all **10 supported host targets** with zero git noise in user scope |

## Supported Hosts

8 hook-integrated hosts + 2 instruction-only bots (**Grok Bot** and **OpenBot**) = 10 supported host targets.

| Host | Native Hook Mechanism | Shared Contract & Skills | Guide |
| :--- | :--- | :--- | :--- |
| **Claude Code** | `settings.json` (`SessionStart`..`Stop`) | `CLAUDE.md` + `.claude/skills/` | [claude.md](docs/guides/tools/claude.md) |
| **Codex** | `.codex/hooks.json` (`matchers.json`) | `AGENTS.md` + `.agents/skills/` | [codex.md](docs/guides/tools/codex.md) |
| **Grok CLI / Grok Build** | `.grok/hooks/chaos-engine.json` | `AGENTS.md` + `.grok/plugins/` | [grok.md](docs/guides/tools/grok.md) |
| **Cursor** | `.cursor/hooks.json` (`failClosed` guards) | `AGENTS.md` + `.agents/skills/` | [cursor.md](docs/guides/tools/cursor.md) |
| **Antigravity** | `.agents/hooks.json` (`injectSteps`) | `AGENTS.md` + `GEMINI.md` | [antigravity.md](docs/guides/tools/antigravity.md) |
| **GitHub Copilot CLI** | `.github/hooks/chaos-engine.json` | `.github/copilot-instructions.md` | [copilot.md](docs/guides/tools/copilot.md) |
| **OpenCode** | `.opencode/plugins/chaos-engine/index.js` | `AGENTS.md` + plugin tools | [opencode.md](docs/guides/tools/opencode.md) |
| **Gemini CLI** | `.gemini/settings.json` (`launch.js`) | `GEMINI.md` + `.agents/skills/` | [gemini.md](docs/guides/tools/gemini.md) |

Full measured host capability matrix: [host-parity-matrix.md](harness/references/host-parity-matrix.md).

## How It Works

### 5-Layer Portable Hook & Safety Pipeline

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

## Directory Map

| Path | What |
| :--- | :--- |
| `harness/` | Canonical skills, L2 references, hooks, runtime, and `tool.py` |
| `installer/` | Zero-dependency stdlib bootstrap and install sources |
| `docs/` | Human docs, Caliber Design System v2.1 brand assets, and layout map |
| `evals/` | Evaluation fixtures |
| `scripts/` | CI validators, budget checkers, and generators |
| `tests/` | Cross-OS test suite |
| `addons/` | Optional add-on trees |

Root `tool.py`, `bootstrap.py`, and `install.py` forward into `harness/` and `installer/`. Full map: [docs/layout.md](docs/layout.md).

## Pin, verify, uninstall

`--version <40-hex>` pins an immutable commit. A release pin is refused when its `.sha256` does not match. Upgrades create a scoped pre-install backup, default to keeping user edits (`.chaos-engine-state/upgrade-report.md`), and roll back automatically on failure. `verify` names drift. `uninstall` keeps edited files. See [docs/install.md](docs/install.md).

Optional companion: **ICM Architect**. Opt out with `--without-icm-architect`.

<details>
<summary>Legacy direct wrappers (supported until 2027-01-23)</summary>

```bash
curl -fsSL "https://raw.githubusercontent.com/AutomatestHQ/chaos-engine/main/install.sh" | bash
```

```powershell
irm "https://raw.githubusercontent.com/AutomatestHQ/chaos-engine/main/install.ps1" | iex
```

</details>

## Documentation & Ecosystem

| Guide | Where |
| :--- | :--- |
| Official Docs | [ChaosEngine Docs](https://docs.automatest.org/chaos/) · [Automatest Hub](https://docs.automatest.org/) |
| Get started & flags | [Docs home](docs/README.md) · [Golden path](docs/install.md#golden-path-first-run) |
| Architecture & delivery loop | [Architecture](docs/guides/architecture.md) · [Delivery loop](docs/explanation/delivery-loop.md) |
| Reference | [Settings](docs/reference/settings.md) · [Keywords](docs/reference/keywords.md) · [Brand spec](docs/brand/BRAND.md#social-preview-export) |
| For AI agents | [AGENTS.md](AGENTS.md) · [llms.txt](llms.txt) · [Agent reference](docs/agents/reference.md) |
| Terminal recordings | [chaos-safety-and-portability.tape](docs/assets/chaos-safety-and-portability.tape) · [install-doctor-demo.tape](docs/assets/install-doctor-demo.tape) |

[Docs](https://docs.automatest.org/chaos/) · [SHAFT Engine](https://github.com/AutomatestHQ/shaft) · [ChaosCut](https://github.com/AutomatestHQ/chaos-cut) · [ChaosTerminal](https://github.com/AutomatestHQ/chaos-terminal) · [Contributing](CONTRIBUTING.md) · [Code of Conduct](CODE_OF_CONDUCT.md) · [Security](SECURITY.md) · [License (MIT)](LICENSE) · [AutomatestHQ](https://github.com/AutomatestHQ) · [automatest.org](https://www.automatest.org/)
