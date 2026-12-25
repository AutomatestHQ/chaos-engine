# KV Cache Quantization, Hybrid Architecture Sizing, and SSD Checkpointing

> **Read-only rule:** ChaosEngine documents KV sizing and probes `/props` read-only. Never auto-edit host launch scripts, restart a local model server, or call `/slots` without an explicit owner command.

## 1. VRAM KV Formula

For standard full-attention layers, total KV cache memory scales linearly with context window (`n_ctx`) and active slot count (`slots`, parallel request slots):

```text
KV_bytes = n_ctx * KV_layers * 2 * KV_heads * head_dim * bytes_per_element * slots
KV_MiB   = KV_bytes / (1024 * 1024)
```

Notice why hybrid linear/full-attention models save large amounts of VRAM: only **KV_layers** (full attention layers) grow with `n_ctx`. Fixed recurrent/state-space layers (such as Gated DeltaNet) allocate constant state per slot independent of context length.

## 2. KV Quantization Types & Quality Cost

| KV type (`-ctk` / `-ctv`) | Nominal B/elt | Exact GGML B/elt | Memory vs `f16` | Quality cost & guidance |
|---|---|---|---|---|
| `f16` | `2.0` | `2.0` | `1.0x` | Reference precision; use when VRAM allows. |
| `q8_0` | `1.0` | `1.0625` (`34/32`) | `~0.5x` | Near-lossless (`<0.1%` delta on code/retrieval); strong default for 64K local coding. |
| `q4_0` | `0.5` | `0.5625` (`18/32`) | `~0.28x` | ~3.5x–4x smaller than `f16`; noticeable needle/syntax degradation—keep K at `q8_0` or benchmark before using on `V`. |

## 3. Worked Example: 10-of-40 Hybrid (`Qwen3.6-35B-A3B` at `n_ctx = 65536`, `slots = 1`)

`Qwen3.6-35B-A3B` has **40 layers total**, of which only **10 layers** use full softmax attention (`KV_layers = 10`, with `KV_heads = 2`, `head_dim = 256`; the remaining 30 layers are Gated DeltaNet recurrent layers):

- Elements per token per KV layer (K + V): `2 * 2 * 256 = 1,024`
- Elements across 10 KV layers at `65,536` tokens: `65,536 * 10 * 1,024 = 671,088,640` elements

Memory across KV quantizations:
- **`f16` (`2.0` B/elt):** `671,088,640 * 2.0 / 1,048,576 = 1,280.0 MiB` (`1.25 GiB`)
- **`q8_0` nominal (`1.0` B/elt):** `671,088,640 * 1.0 / 1,048,576 = 640.0 MiB` (`680.0 MiB` with `34/32` GGML block scale)
- **`q4_0` nominal (`0.5` B/elt):** `671,088,640 * 0.5 / 1,048,576 = 320.0 MiB` (`360.0 MiB` with `18/32` block scale)

For comparison, a non-hybrid 40-layer model with the same GQA width would require 4x (`5,120.0 MiB` at `f16`). Keeping `total_slots = 1` (`-np 1`) ensures interactive agent sessions never multiply KV cache across unused concurrent slots.

## 4. SSD Prompt Checkpointing (`--ctx-checkpoints` & `--slot-save-path`)

For persistent prompt caches across restarts or multi-turn agent loops, owners can manually configure llama.cpp server flags:
- `--slot-save-path <dir>`: directory on fast NVMe/SSD for persistent slot snapshots; restores warm system/tool-prefix caches in `~200 ms` after stopping and restarting a resident local server across shared-workstation GPU lease handoffs (`gpu_session_guard.py`).
- `--ctx-checkpoints <N>`: automatic context checkpoints per slot for fast prefix rewind/reuse.

### Filesystem placement & multi-agent prefix snapshots

- **Split weights vs slot saves:** Large GGUF shards (`20–40+ GB`, read-mostly `mmap`) can live on any high-capacity NVMe volume (including dual-boot NTFS), whereas `--slot-save-path` (`~200–300 MB`, `~200 ms` restore) belongs on native POSIX (`ext4`/`xfs`/`APFS`), not FUSE `ntfs-3g`.
- **Per-agent snapshots on `-np 1`:** Save separate named slot files per agent persona to switch in `~200 ms` instead of re-prefilling.
- **Hybrid caveat (llama.cpp PR `#26004`):** Gated DeltaNet / hybrid recurrent-attention architectures require recurrent state checkpointing; verify post-restore `timings.cache_n > 0` on a 2-turn prompt before relying on `--ctx-checkpoints` or slot restore.

## 5. Avoid `--no-kv-offload`

Passing `--no-kv-offload` forces all KV cache reads and writes over host PCIe/RAM on every token step. Even for quantized KV caches, host-RAM KV lookup incurs a **3x–9x decode/prefill slowdown** compared to GPU-resident `q8_0` KV (`-ctk q8_0 -ctv q8_0`). Prefer keeping KV cache on GPU (with `q8_0` quantization or lower `-np`) instead of offloading KV to CPU RAM.

## 6. Read-Only Runtime Probe

Inspect a running loopback server without mutating server config or slots via [kv_probe.py](../scripts/local-openai-compat/kv_probe.py):

```bash
python3 .chaos-engine/skills/local-runtimes/scripts/local-openai-compat/kv_probe.py \
  --url http://127.0.0.1:8080 --kv-layers 10 --kv-heads 2 --head-dim 256
```

## 7. Clean-Room NVMe KV Tiering & `3FSK` Verifier

- Validate `3FSK` headers (`CVE-2026-43629`/`43630`/`34159`), hybrid SSM/MTP checkpoint invariants, VRAM/RAM/TBW crossover, and hardened runtime KV configs via [`../scripts/nvme_kv_tiering.py`](../scripts/nvme_kv_tiering.py).
