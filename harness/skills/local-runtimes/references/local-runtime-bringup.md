# Local Runtime Bring-Up Guide

Owner approval required for every install, download, build, server-start, and service enable/linger step. The default mode is probe-only; nothing changes on the host without explicit consent.

---

## REQ-1 — Owner approval required (all sections)

Every section below carries an **Owner approval required** marker. The installer and doctor stay probe-only by default:

- **Ask-before-install** — no binaries, weights, or models are downloaded or installed without explicit owner approval.
- **Probe-only default** — `doctor`, `dispatch.py`, and the verifier report status without starting servers or mutating state.
- If a local runtime is absent or `local-runtime-service.json` does not exist, `doctor` and `dispatch.py` outputs stay identical to before: zero new warnings or status changes.
- **Two-tier rollback & sibling binary builds** — snapshot active drop-in/client config (`*.pre-<tag>` + revert/rollback scripts) before promoting flags/binaries, and build candidate `llama-server` versions in sibling dirs (A/B warm before promoting; upstream commits can regress hybrid MoE decode 25–35%).

---

## REQ-2 — Memory budget (`budget.py`)

`skills/local-runtimes/scripts/local-openai-compat/budget.py` computes the usable memory budget for a given model.

### Key rules

| Factor | Rule |
| --- | --- |
| **RAM / VRAM** | Budget is split across host RAM and GPU VRAM. When both are available, prefer VRAM offload first. |
| **Mixed-DIMM dual-channel warning** | If the system reports multiple memory modules on different channels that are not matched (dual-channel mismatch), emit a warning — bandwidth will be reduced. |
| **KV cache** | Reserved KV-cache space is calculated from context length and model dimension; it subtracts from usable RAM before model weight budgeting. |
| **15% headroom** | A 15 % headroom buffer (configurable via `--headroom`) is applied to the final usable budget so the system does not swap under load. |
| **Target model volume (`--model-dir`)** | Probe free disk on the model volume rather than assuming `/` holds 20–40 GB GGUF shards. |
| **Quantization cliff (`>= 3.25 bpw`)** | Below `~3.1–3.25 bpw`, agentic coding/tool-use drops sharply; prefer calibrated `>= 3.25 bpw` with CPU MoE offload. |
| **Fallback** | When no candidate quant fits within the computed budget, `budget.py` prints a fallback recommendation with the smallest available model and notes the shortfall. |

### CLI usage

```text
python3 .chaos-engine/skills/local-runtimes/scripts/local-openai-compat/budget.py --model-dir /path/to/models --context 65536
python3 .chaos-engine/skills/local-runtimes/scripts/local-openai-compat/budget.py --hardware-json /tmp/hw.json
python3 .chaos-engine/skills/local-runtimes/scripts/local-openai-compat/budget.py --context 16384 --headroom 20 --json
```

---

## REQ-3 — MoE vs dense offload & MTP draft-depth regime

| Strategy | Flag | Effect |
| --- | --- | --- |
| **Dense GPU offload** | `-ngl <N>` | Layers 0..N on GPU VRAM; rest on CPU/RAM. Simple, predictable VRAM usage. |
| **MoE expert offload** | `-ot ".ffn_.*_exps.=CPU"` | Routes MoE expert feed-forward sub-layers to CPU RAM instead of VRAM, splitting VRAM/RAM pressure on limited GPU memory. |
| **Hybrid-MoE CPU-expert split** | `-ngl 99 --n-cpu-moe <N> --fit off --lazy-mode on -ot "per_layer_token_embd=CPU" -fa on -ctk q8_0 -ctv q8_0` | Keeps attention, `q8_0` KV, MTP drafter, and `<total - N>` hot MoE blocks in VRAM (`max(768 MiB, 14%)` reserved), pinning `<N>` expert blocks + PLE/n-gram tables in RAM (`35B-A3B` @ `65,536` `-np 1` in `< 5.2 GiB` VRAM). Pair with `--fit off` and A/B `N` vs `N-1`. |
| **Physical-core threads & `-ub` cliff** | `-t <physical_cores> -b 2048 -ub 1024` | CPU-MoE decode is DRAM-bound: use physical cores (not SMT). Keep `-ub 1024` on `<= 8 GiB` GPUs at `64K` (`-ub 2048` spikes startup compute VRAM). |
| **MTP speculative depth crossover** | `--spec-type draft-mtp --spec-draft-n-max <2\|4>` | Unloaded hybrid MoE favors `n_max=2` (`~77–81%` accept, `~28 tok/s` vs `~25 tok/s` at `n_max=3..4`); heavy concurrent CPU contention favors `n_max=4`. Default production to `2`. |

When using MoE expert offload, verify that the runtime supports `-ot` and `--n-cpu-moe`. If it does not, fall back to standard `-ngl` partial offload and document the limitation.

---

## REQ-4 — Benchmark gate (`verify.py`)

Before starting a server permanently, run a benchmark gate:

1. **Stop any existing server** so the GPU is free for a clean benchmark measurement.
2. Start the server in foreground mode.
3. Run a short coding prompt through the live server and measure tokens-per-second (TPS).
4. Default threshold: **10 tok/s** generation speed. If below threshold, the verify script emits a warning and suggests fallback models or quant levels.

Use `--passes 3` on unloaded hosts (`host_load.cpu_contended` flags contention) so Pass 1 warms `--lazy-mode` experts and the gate evaluates the warm mean (`Pass 2..N`) plus MTP `draft_acceptance_pct`:

```text
python3 .chaos-engine/skills/local-runtimes/scripts/local-openai-compat/verify.py --base-url http://127.0.0.1:8080 --model <alias> --passes 3
```

---

## REQ-5 — 5-point agentic wire-protocol gate & client alignment (`verify.py`)

A chat-only or non-streaming model is **unusable** for agent delegation. Pass `--full-wire-gate` (alias `--wire-suite`) to verify (1) `/health` + `/v1/models`, (2) `reasoning_effort` `tool_calls`, (3) multi-turn `role="tool"` KV reuse (`cache_n > 0`), (4) SSE `stream: true` `delta.tool_calls`, and (5) strict `response_format: json_schema`:

```text
python3 .chaos-engine/skills/local-runtimes/scripts/local-openai-compat/verify.py --base-url http://127.0.0.1:8080 --model <alias> --passes 3 --full-wire-gate
```

**Client alignment:** (1) inspect the GGUF Jinja `reasoning_effort` enum before registering variants (some accept `{off, low, high, xhigh}` without `"medium"`); (2) cap `client_context_limit <= n_ctx - max_output_tokens`; (3) keep `1` active session against `-np 1`.

---

## REQ-6 — Supervised per-user service recipes

### Linux — systemd --user

```ini
# ~/.config/systemd/user/local-runtime.service
[Unit]
Description=Local OpenAI-compatible runtime
After=network.target

[Service]
Type=simple
MemoryLow=12G
CPUWeight=400
IOWeight=400
ExecStart=/usr/bin/llama-server --model /path/to/model.gguf --host 127.0.0.1 --port 8080
Restart=on-failure
RestartSec=5

[Install]
WantedBy=default.target
```

Enable and start:

```text
systemctl --user enable --now local-runtime.service
```

**Owner approval required** for `--enable` and `--linger`. Linger permits the user service to start before login — verify the operator wants this.

Health probe (loopback-only):

```text
curl -s http://127.0.0.1:8080/v1/models > /dev/null
```

Journal location:

```text
journalctl --user -u local-runtime.service -f
```

When the service is stopped, crashed, or failed, `doctor` emits a loud **UNHEALTHY** warning with the log path.

### macOS — launchd LaunchAgent

```xml
<!-- ~/Library/LaunchAgents/com.localruntime.plist -->
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>com.localruntime</string>
    <key>ProgramArguments</key>
    <array>
        <string>/usr/local/bin/llama-server</string>
        <string>--model</string>
        <string>/path/to/model.gguf</string>
        <string>--host</string>
        <string>127.0.0.1</string>
        <string>--port</string>
        <string>8080</string>
    </array>
    <key>RunAtLoad</key>
    <true/>
    <key>KeepAlive</key>
    <true/>
    <key>StandardErrorPath</key>
    <string>/tmp/localruntime.err</string>
    <key>StandardOutPath</key>
    <string>/tmp/localruntime.out</string>
</dict>
</plist>
```

Load:

```text
launchctl load ~/Library/LaunchAgents/com.localruntime.plist
```

**Owner approval required** for `launchctl load`. Health probe uses `curl` against `http://127.0.0.1:8080/v1/models`.

### Windows — Task Scheduler

Create a scheduled task that runs the server binary on user logon:

```powershell
$action = New-ScheduledTaskAction -Execute "llama-server.exe" `
    -Argument "--model C:\models\model.gguf --host 127.0.0.1 --port 8080"
$trigger = New-ScheduledTaskTrigger -AtLogOn
Register-ScheduledTask -TaskName "LocalRuntime" `
    -Action $action -Trigger $trigger `
    -User "$env:USERNAME" -RunLevel Limited
```

**Owner approval required** for `Register-ScheduledTask`. Health probe uses `Invoke-WebRequest` against `http://127.0.0.1:8080/v1/models`. Event Viewer logs at `Application\LocalRuntime`.

### Service state tracking

When a service is registered, ChaosEngine writes its metadata to `.chaos-engine-state/local-runtime-service.json`:

```json
{
  "configured": true,
  "state": "running",
  "service": "local-runtime",
  "log_path": "/var/log/llama-server.log",
  "active": true
}
```

The `doctor` command reads this file (or the `CHAOS_ENGINE_LOCAL_RUNTIME_SERVICE` env var pointing to an alternative path) and emits **UNHEALTHY** when `state` is `stopped`, `crashed`, `failed`, or `inactive`.

---

## REQ-7 — Park, don't delete

**Owner approval required** for any park or archival action.

When deprecating a local runtime or model variant:

1. Move the weights or binary to a park directory (e.g., `.chaos-engine-state/parked/`).
2. Create a park receipt summarising why it was parked and when it may be re-evaluated.
3. Never delete weights or binaries without explicit owner approval — see [delete-guard](../../../references/execution-workflows.md#delete-guard) for the broader deletion policy. Use `build_park_receipt` to create the archival record.

---

## REQ-8 — Keyless local & env-only cloud

| Pattern | Example | Rule |
| --- | --- | --- |
| **Keyless local** | `"apiKey": "local-dummy"` on loopback (`127.0.0.1`) | Allowed. No secret is transmitted. |
| **Env-only cloud** | `"apiKey": "{env:OPENAI_API_KEY}"` in `cloud_env_vars` | Allowed. The literal placeholder `{env:NAME}` is stored; the actual key comes from the environment at runtime. |
| **Literal cloud secrets** | `"apiKey": "sk-..."` pointing to a non-loopback URL | **Forbidden.** Never store or reference literal cloud API keys in config files. |

---

## REQ-9 — Verify command

Run the full bring-up verification suite:

```text
chaos-engine tool local-runtime verify
```

This runs the benchmark gate (REQ-4), tool-call smoke test (REQ-5), and a health probe against any registered service. Results are written to `.chaos-engine-state/verify-latest.json`.

---

## REQ-10 — Self-healing diagnostic banner & 1-click remediation (#880)

**Owner approval required** before executing any mutating install, build, download, or server-start setup action. Pair passive readiness checks with self-service recovery across local runners and mobile/test dashboards:

1. **Structured `diagnostics` payload (`GET /api/system`):** return normalized items `{id, severity ("error"|"warn"), scope ("global"|"android"|"ios"), title, detail, fixType ("action"|"command"|"tab"), fixAction, fixLabel, fixCommand}` alongside `checks`.
2. **Scoped 1-click remediation (`POST /api/setup/action`):** expose idempotent fix actions (`install-appium`, `install-appium-drivers`, `appium-start`, `create-default-avd`, `boot-emulator`, `xcode-first-launch`, `download-ios-runtime`, `build-ios-sim-app`, session refresh) while keeping privileged actions (`sudo xcode-select`) as copyable commands (`fixType: "command"`).
3. **Global banner + SSE auto-clear:** render a dismissible top-of-shell banner across all tabs (`role="alert"`), a counter badge on the setup tab, inline Fix buttons on prerequisite cards and run-preview warnings, and automatically re-probe + clear the banner over SSE once a `setup` task completes.
4. **Copyable one-line AI agentic setup prompt (`LOCAL-SETUP-GUIDE.md` + UI Copy button):** provide a single copyable prompt so any AI coding assistant can audit JDK/Maven/Node/Appium/SDK/Xcode, verify scripts, and leave the local runner ready without touching secrets.
