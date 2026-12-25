# Cross-OS PyTorch & Audio Runtime Guards

Six practitioner guards for Python/PyTorch/audio workers on Linux, macOS, and Windows (`#1226`).

| # | Hazard | Guard |
| --- | --- | --- |
| 1 | `pedalboard >= 0.9.21` Linux `x86_64` wheels built with `-march=native` raise `SIGILL` on older CPUs | Pin `pedalboard<0.9.21` or build portable from source (check commercial policy before bundling) |
| 2 | `setuptools >= 80` removes `pkg_resources`, breaking `whisperx` and legacy `faster-whisper` plugins | Pin `setuptools>=75,<80` whenever a runtime imports `pkg_resources` |
| 3 | Windows Intel MKL Fortran RTL aborts with `forrtl: error (200)` on `Ctrl+C` | Set `FOR_DISABLE_CONSOLE_CTRL_HANDLER=1` before importing NumPy/SciPy/Torch |
| 4 | Windows hosts without Triton crash `torch.compile` | Set `TORCH_COMPILE_DISABLE=1`, `TORCHDYNAMO_DISABLE=1`, and `TORCHINDUCTOR_DISABLE=1` at worker init |
| 5 | Detached/orphaned CLI or daemon workers crash on `BrokenPipeError` during `stdout`/`stderr` flushes | Wrap stream writes/flushes to catch `BrokenPipeError` (`EPIPE`) or redirect cleanly |
| 6 | Non-portable artifact filenames break Windows or exceed filesystem limits | Validate basenames with `validate_safe_basename()` (`harness/runtime/ml_loader_lint.py`): reject `CON`, `PRN`, `AUX`, `NUL`, `COM1..9`, `LPT1..9` (case-insensitive, with/without extension), trailing `.`/space, ASCII control chars (`<0x20`, `0x7F`), `/` or `\`, empty/`.`/`..`, and `>240` UTF-8 bytes |

## Minimal Worker Pre-Init

```python
import os, sys

if sys.platform == "win32":
    os.environ.setdefault("FOR_DISABLE_CONSOLE_CTRL_HANDLER", "1")
    for key in ("TORCH_COMPILE_DISABLE", "TORCHDYNAMO_DISABLE", "TORCHINDUCTOR_DISABLE"):
        os.environ.setdefault(key, "1")
```

Set env flags **before** importing `numpy`, `scipy`, or `torch`. For stdio wrappers, catch `BrokenPipeError` around flush/write without retrying infinitely.

## Speech Runtime, `skills-lock.json` & Voice MCP Governor

- Verify 40-hex `skills-lock.json` pins, Vulkan/CPU GGUF quant tiering (`<= 4,740 MiB` shared clamp), checksum-before-`chmod` bundles, offline HF test env, and file-backed Voice MCP configs via [`../scripts/voicestudio_runtime_governor.py`](../scripts/voicestudio_runtime_governor.py).
