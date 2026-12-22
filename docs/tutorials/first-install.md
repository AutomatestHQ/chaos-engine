# First install

Source of truth: [INSTALL.md](../install.md). Reproducible terminal demo: [install-doctor-demo.tape](../assets/install-doctor-demo.tape).

## 1. Run the installer from your project root

ChaosEngine installs a project-local harness core (`.chaos-engine/`) alongside thin host adapters (`.claude/`, `.codex/`, `.gemini/`, `.cursor/`, `.opencode/`, `.agents/`, `.grok/`) without overwriting existing user config files or tracked code.

```bash
# Linux / macOS / WSL (user-scoped default; add --scope project for shared repo hooks)
curl -fsSL https://raw.githubusercontent.com/AutomatestHQ/chaos-engine/main/install.sh | bash
```

```powershell
# Windows PowerShell 5.1 / 7+
irm https://raw.githubusercontent.com/AutomatestHQ/chaos-engine/main/install.ps1 | iex
```

On Windows, the installer filters out 0-byte `Microsoft\WindowsApps` stubs before selecting CPython 3.14+ and wraps staged swaps with file-lock retries (`WinError 5/32/145`). On Linux/macOS with `noexec /tmp`, staging falls back automatically to `${XDG_CACHE_HOME:-$HOME/.cache}/chaos-engine/tmp` while preserving corporate proxy (`HTTPS_PROXY`) and CA (`SSL_CERT_FILE`, `REQUESTS_CA_BUNDLE`) variables.

## 2. Architecture & installed layout

```mermaid
flowchart LR
    accTitle: Install architecture
    accDescr: The source tree installs an overlay, and hosts read that overlay.
    Source[GitHub Source Pin] --> Core[.chaos-engine core + tool.py]
    Core --> Hosts[8 Host Adapters + Shims]
    Core --> Stores[Memory, MemPalace, Graphify, Vault]
    Core --> Bins[~/.local/bin/ce-plan]
```

## 3. Verify your installation (`doctor` + first commands)

```bash
python3 .chaos-engine/tool.py doctor        # Expect healthy receipt, host anchors, and context stores
python3 .chaos-engine/tool.py plan open     # Reopen live visual plan viewport (or run `ce-plan`)
python3 .chaos-engine/tool.py retrieve "authentication"  # Sub-15ms offline BM25 + store retrieval
```

Missing host anchor files from interrupted upgrades self-heal automatically during `upgrade` / `repair --component hosts` by quarantining drifting receipts without deleting MCP definitions. ChaosEngine sends **zero usage telemetry**.

## Next steps

- [Configure ChaosEngine](../how-to/configure.md)
- [Choose a workflow](../how-to/choose-a-workflow.md)
- [Troubleshooting](../guides/troubleshooting.md)
