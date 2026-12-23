# Three-Axis Model License & ML Loader Safety

Clean-room governance for commercial AI/voice/vision models and safe local weight loading (`#1226`). Zero AGPL/copyleft source copied.

## Three-Axis SPDX Firewall

A repo's permissive wrapper license (`MIT`/`Apache-2.0`) never governs bundled weights or tokenizers. Record all three axes independently in `harness/contracts/commercial_model_allowlist.json` and model manifests:

| Axis | Meaning |
| --- | --- |
| `code_spdx` | Inference/wrapper source code license |
| `weights_spdx` | Pretrained/base checkpoint license (including Stage-1 ancestors) |
| `tokenizer_spdx` | Codec/audio/text tokenizer license (`"none"` only when no tokenizer exists, e.g., vision matting/VAD/separation) |

Record `backbone_spdx` when a model wraps a separate backbone. Per-download provenance logs carry `hf_commit_sha40` and `file_sha256` (allowlist rows stay digest-free).

Common traps to reject for commercial deliverables:
- Permissive wrapper (`Apache-2.0`) hiding `CC-BY-NC` weights or third-party non-commercial audio tokenizers.
- Non-commercial translation/TTS checkpoints (`CC-BY-NC-4.0`, `CC-BY-NC-SA-4.0`, community-restricted licenses).
- Copyleft G2P/codec/media helpers (`AGPL-3.0-only`, `GPL-3.0` wheels or bundled encoders) linked inside MIT/Apache-2.0 repos.

## ML Loader Firewall

- **Deserialization:** Require `torch.load(..., weights_only=True)` (+ `torch.serialization.add_safe_globals(...)` only for reviewed types). Prefer `safetensors` or `onnx`. Ban bare `torch.load`, `weights_only=False`, and dynamic `weights_only=<expr>`.
- **Remote code:** Ban unpinned `trust_remote_code=True`. If unavoidable, require an audited 40-hex commit SHA `revision="<40-hex>"`.
- **Static check:** Run `python3 .chaos-engine/runtime/ml_loader_lint.py <paths>` (`ML-TORCH-LOAD-UNSAFE`, `ML-TRUST-REMOTE-CODE`, `ML-MODEL-SPDX-MISSING`).
