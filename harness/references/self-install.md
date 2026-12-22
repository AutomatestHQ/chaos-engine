---
description: Use when a user asks to install or upgrade ChaosEngine and the official one-liner must match this operating system.
---

# Self-install and self-upgrade

Official install and upgrade use the same one-liner. Pick the command for this operating system and scope. Do not substitute another repository URL.

Origin docs (repo-only; not in the installed overlay):
- README: https://github.com/AutomatestHQ/chaos-engine
- Install guide: https://github.com/AutomatestHQ/chaos-engine/blob/main/docs/install.md
- Agent install sheet: https://raw.githubusercontent.com/AutomatestHQ/chaos-engine/main/llms.txt

Default scope is user. Use project scope only when the owner asked for a project overlay, a team checkout, or CI.

## User scope (default)

Linux or macOS:

```bash
curl -fsSL "https://raw.githubusercontent.com/AutomatestHQ/chaos-engine/main/install.sh" | bash
```

Windows PowerShell:

```powershell
irm "https://raw.githubusercontent.com/AutomatestHQ/chaos-engine/main/install.ps1" | iex
```

## Project scope

Linux or macOS:

```bash
curl -fsSL "https://raw.githubusercontent.com/AutomatestHQ/chaos-engine/main/install.sh" | bash -s -- --scope project
```

Windows PowerShell:

```powershell
& ([scriptblock]::Create((irm "https://raw.githubusercontent.com/AutomatestHQ/chaos-engine/main/install.ps1"))) -Scope project
```

## Upgrade

Re-run the same one-liner for the current OS and the installed scope. An existing install upgrades in place to the resolved commit.

When the overlay is already present and the delete guard must not see a piped `install.sh`, the in-place path is `python3 .chaos-engine/tool.py upgrade` on Linux or macOS, or `py -3 .chaos-engine/tool.py upgrade` on Windows. Prefer the official one-liner when the owner named it, or when the core is missing.

## After

Project scope: `python3 .chaos-engine/install.py doctor --project .`

User scope: run the same doctor with `--scope user`. A user install writes no `.chaos-engine/` folder in the project.

Windows: `py -3` instead of `python3`. Expect a healthy doctor, or a merge-handoff prompt. Then follow [`heal-route.md`](heal-route.md).
