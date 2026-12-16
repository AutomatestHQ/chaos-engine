# ChaosEngine documentation

Official hosted documentation: **[docs.automatest.org/chaos](https://docs.automatest.org/chaos/)** ([Unified Automatest Docs Portal](https://docs.automatest.org/) · [Automatest](https://www.automatest.org/) · [GitHub @AutomatestHQ](https://github.com/AutomatestHQ)).

Human documentation follows the four Diátaxis quadrants. Agents read one minimal entrypoint (`AGENTS.md` + `tool.py entry`) and load Level 2 skill reference cards on demand via `tool.py retrieve`.

## Learning & Reference Map

| Quadrant | Purpose | Start here |
| --- | --- | --- |
| **Tutorials** | Step-by-step onboarding from clean repo to first verified run | [First install](tutorials/first-install.md), [Product owner (5 min)](guides/start-product-owner.md), [Scrum master (5 min)](guides/start-scrum-master.md), [Developer (5 min)](guides/start-developer.md) |
| **How-to Guides** | Task-oriented recipes for configuration, intake, plans, & videos | [Configure](how-to/configure.md), [Opt in or out](how-to/opt-in-or-out.md), [Choose a workflow](how-to/choose-a-workflow.md), [Troubleshooting](guides/troubleshooting.md) |
| **Explanation** | Why gates, delegation, memory, and safety boundaries exist | [How ChaosEngine thinks](explanation/how-chaosengine-thinks.md), [Delivery loop](explanation/delivery-loop.md), [Delegation](explanation/delegation.md), [Memory & retrieval](explanation/memory-and-retrieval.md), [Safety gates](explanation/safety-gates.md) |
| **Reference** | Exact flags, env vars, settings, keywords, & host adapters | [Install & flags](install.md), [Settings](reference/settings.md), [Keywords](reference/keywords.md), [Repo layout](layout.md), [Source inventory](source-inventory.md) |

## Core Capabilities

- **Visual Plan TUI (`ce-plan` / `tool.py plan`):** Auto-expanding zero-scrollbar alternate-screen viewport with live progress counters, per-plan timer, and instant reopen via `ce-plan` or `tool.py plan open`.
- **Single-Link Requirements Intake (`tool.py intake`):** Hydrates Jira, Azure DevOps, GitHub, and GitLab URLs/keys into scrubbed `<overlay>/raw/intake/` JSON and structured `AC-1..AC-n` Markdown briefs, optionally seeding `ce-plan`.
- **Business Knowledge Base (`tool.py kb`):** Extracts routes, entities, business rules, and tests from your source tree into linked Markdown notes (`build-kb`), queries change blast radius (`impact`), and lints citations (`lint`).
- **Automated Video & Guide Docs (`tool.py guide-video`):** Executes `ce-web-flow/v1` Playwright specs fail-fast with `${ENV_VAR}` secret scrubbing, DOM PII blur redaction, `-16 LUFS` narration audio, `.vtt`/`.srt` captions, and `<slug>-guide.md`.

## Agents & Visual Media

- **Agent Surfaces:** [AGENTS.md](../AGENTS.md), [llms.txt](../llms.txt), [Agent reference](agents/reference.md), [Brain node](guides/brain-node.md), [Grok Bot](guides/tools/grok-bot.md), and [OpenBot](guides/tools/openbot.md).
- **Visual Brand & Media:** [Quantum Mandate brand guide](brand/BRAND.md), [Hero demo SVG](assets/chaosengine-hero-demo.svg), and [Hook pipeline SVG](assets/chaosengine-hook-pipeline.svg).
- **Architecture & Loop:** [Overview](guides/overview.md) and [Architecture & trust boundaries](guides/architecture.md).
