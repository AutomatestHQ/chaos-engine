# Local Voice/TTS Fine-Tuning and Blind Evaluation

Single-speaker dialect and code-switched TTS cloning on constrained GPUs.

## Rules

- **Commercial-safe provenance:** Require `MIT` / `Apache-2.0` on code and weights. Reject copyleft stacks and `CC-BY-NC` Stage-1 base checkpoints even if downstream cards relabel them.
- **Silence-snapped clauses (`4.0-11.5 s`):** Cut at silences (`>= 250 ms`) with `0.20-0.25 s` breath pads. Drop `< 2.0 s` scraps or `> 12.0 s` clips (`max_speech_len` truncation).
- **Dual-ASR bilingual hygiene:** Cross-check clips with two ASR passes and language-ID checks. Drop silence hallucinations, block classical rewriting of dialect, and keep inline technical nouns in Latin script (lexicon respellings only on multi-seed slips).
- **Hybrid gold corpus (`30-40+ min`):** Pair dry-mic speech with a `12-15 min` expressive recording (`5 x 3 min` emotion blocks, `-12` to `-6 dBFS`, `48 kHz` `24-bit` mono WAV) across calm, excited, question, warning, list, and dry-humour registers.
- **Gate-0 pre-flight:** Assert base loss `< ln(vocab)` (catches double label-shift bugs) and run a `20`-step VRAM dry-run (`<= 4,740 MiB` on `6 GB` cards, single GPU resident, code/venvs on local ext4, weights/data on bulk storage). Screen outputs for zero classical diacritics and exact bilingual technical-term ASR before listening.
- **Architecture bracket + blind ladder:** `ECAPA` and `WER/CER` screen failures only; never pick winners by metric. Compare distinct families (autoregressive LoRA, codec-LLM LoRA, flow-matching DiT) in a `-14 LUFS` blind bracket (`3` pairs, hidden key), then vary one knob per pair on a ladder (`8+` pairs: epoch, rank/alpha, CFG/temp, reference clip, best-of-N seeds, lexicon, post-filter).

## Failure modes

- Single-pass ASR mangles inline English terms or rewrites dialect into formal register.
- `max_speech_len` truncation teaches premature `EOS` cutoffs or tail gibberish.
- Selecting checkpoints by `ECAPA` cosine instead of blind ear picks.
- High learning rates (`1e-4` vs `3e-5`) overfitting small corpora by epoch `2`.

## Checklist

- [ ] Code, weights, and base provenance verified (`MIT` / `Apache-2.0`)
- [ ] Clips in `4.0-11.5 s`, dual-ASR verified, held-out eval clips isolated
- [ ] Base loss `< ln(vocab)` and `20`-step VRAM dry-run logged with `ROLLBACK.md`
- [ ] Gate-0 dialect + inline technical-term ASR check passed before listening
- [ ] `-14 LUFS` blind bracket + single-variable ladder completed with hidden keys
