# Guided Video & Walkthrough Docs (`tool.py guide-video`)

Record repeatable UI flows once (`ce-web-flow/v1`) and emit synchronized video, `.vtt`/`.srt` captions, `cue-sheet.json`, `quantum-mandate-v4` branded slates, and an illustrated `<slug>-guide.md`.

## CLI Workflow

1. Author a `ce-web-flow/v1` YAML/JSON spec using `${ENV_VAR}` placeholders for passwords/tokens and `redactSelectors` for PII DOM elements.
2. Review/edit narration copy first: `python3 .chaos-engine/tool.py guide-video flow.yaml --out-dir dist/guide --script-only`.
3. Render screenshots, captions, `-16 LUFS` audio muxing, and Markdown guide: `python3 .chaos-engine/tool.py guide-video flow.yaml --out-dir dist/guide --script dist/guide/narration-script.json`.

## Guardrails

- **Privacy & secrets:** Injects blur/mask CSS before screenshot capture and scrubs env secrets + tokens before writing `cue-sheet.json`, captions, or guides.
- **Fail-fast:** Any broken locator or assertion aborts immediately, emits `failure-report.json`, and exits non-zero.
- **Audio & brand parity:** Normalizes speech tracks to `-16 LUFS` and embeds verbatim `data-geometry="quantum-mandate-v4"` tokens (`docs/brand/palette.json`). Paid TTS adapters (`elevenlabs`, `openai`) stay disabled unless `--paid-tts` is passed explicitly.
