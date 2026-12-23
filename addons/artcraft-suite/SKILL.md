---
name: artcraft-suite
description: Use when editing or generating photos, RAW, video, motion, 2D animation, decks, vectors, layouts, UI, PDFs, docs, sheets, CAD, 3D, or audio with ArtCraft.
license: MIT
---

# ArtCraft Suite Router
Load **one** skill below. Per [prefer-cli-over-mcp.md](../../harness/references/prefer-cli-over-mcp.md), prefer `<app>-cli` for batch/render; use `craft-ai-mcp --stdio` (`ArtCraft`) or `--headless` root-confined `<app>-cli mcp` for stateful edits.

The 26 `MIT OR Apache-2.0` skills live in [`storytold/craft-ai-integrations`](https://github.com/storytold/craft-ai-integrations/tree/e44d3a1ac48b8e3336741469a6e0c6cd2dd1ffc1/crates/app/ai-mcp/skills) (not duplicated locally); run `artcraft_ctl.py sync-skills --verify` or `skill <id>`. Only ChaosEngine-only skills/pointers (`artcraft-studio`, `artcraft-services`, `tokencraft`, `video-restore-relight`, `digital-twin-lipsync`) live under `skills/`.

- **Gateway (`craft-ai-mcp`):** Empty `craft_find_tools` results may include a `hint` tool (e.g. `photocraft/command_list`); inspect via `craft_describe_tool`. Removing `ArtCraft/mcp/apps.json` stops idle children and rejects the next call immediately (in-flight calls finish, then stop if still disabled).
- **NLE boundary:** `filmcraft` owns `.fcproj`/`.otio`; `effectcraft` stays experimental; `craft-anything` is RE-only. Linux headless runs: `MALLOC_ARENA_MAX=2 RAYON_NUM_THREADS=7 nice -n 10`.
- **Headless confinement:** Always pass `--headless` + explicit roots (`--automation-read-root`/`--automation-write-root` on 18 apps incl. `materialcraft`; `--read-root`/`--write-root` on `texturecraft`; `--root --compact` on `pdfcraft`; `--allow-path` on `solidcraft`). `craft-anything` falls back to `--restricted --project <dir>` (never `--allow-run`; warns weaker than file-root confinement) unless `mcp --help` lists `--headless` and read/write roots.
- **Exceptions:** `indd-utils` builds from Cargo (`indd`), no MCP daemon, no `.idml` RelaxNG validation. `autocraft` uses Node `>=24` (`node src/cli.ts`, `artcraft_ctl.py install autocraft`, `dash serve` on `:8993`/`:8994`, `worker serve`). `mailcraft-cli mcp` requires `--files <DIR>` + explicit `--allow <class>`.

## Quickstart (`scripts/artcraft_ctl.py`)
```bash
python3 addons/artcraft-suite/scripts/artcraft_ctl.py doctor --json
python3 addons/artcraft-suite/scripts/artcraft_ctl.py sync-skills --verify
python3 addons/artcraft-suite/scripts/artcraft_ctl.py skill photocraft
python3 addons/artcraft-suite/scripts/artcraft_ctl.py install --preset creator-pro --user-dir ~/.local/opt/artcraft --bin-dir ~/.local/bin
python3 addons/artcraft-suite/scripts/artcraft_ctl.py mcp-setup --headless --apps photocraft,lightcraft,filmcraft,effectcraft,anicraft,deckcraft,materialcraft --read-root . --write-root ./out --host-format codex-toml
python3 addons/artcraft-suite/scripts/artcraft_ctl.py services status --json
python3 addons/artcraft-suite/scripts/artcraft_ctl.py exec photocraft -- convert in.psd out.png --quality 92
python3 addons/artcraft-suite/scripts/video_restore_relight.py --help
python3 addons/artcraft-suite/scripts/digital_twin_studio_ctl.py plan-twin --vram-gb 6.0
```

## 1. Creator Pro
- Refs: [Creator Pro apps](references/creator-pro-cli-mcp.md) | [Full catalog](references/full-suite-catalog.md)
- Upstream: [photocraft](https://github.com/storytold/craft-ai-integrations/blob/e44d3a1ac48b8e3336741469a6e0c6cd2dd1ffc1/crates/app/ai-mcp/skills/photocraft/SKILL.md) | [lightcraft](https://github.com/storytold/craft-ai-integrations/blob/e44d3a1ac48b8e3336741469a6e0c6cd2dd1ffc1/crates/app/ai-mcp/skills/lightcraft/SKILL.md) | [filmcraft](https://github.com/storytold/craft-ai-integrations/blob/e44d3a1ac48b8e3336741469a6e0c6cd2dd1ffc1/crates/app/ai-mcp/skills/filmcraft/SKILL.md) | [effectcraft](https://github.com/storytold/craft-ai-integrations/blob/e44d3a1ac48b8e3336741469a6e0c6cd2dd1ffc1/crates/app/ai-mcp/skills/effectcraft/SKILL.md) | [anicraft](https://github.com/storytold/craft-ai-integrations/blob/e44d3a1ac48b8e3336741469a6e0c6cd2dd1ffc1/crates/app/ai-mcp/skills/anicraft/SKILL.md) | [deckcraft](https://github.com/storytold/craft-ai-integrations/blob/e44d3a1ac48b8e3336741469a6e0c6cd2dd1ffc1/crates/app/ai-mcp/skills/deckcraft/SKILL.md)
- Local: [artcraft-studio](skills/artcraft-studio/SKILL.md) | [video-restore-relight](skills/video-restore-relight/SKILL.md) ([pointer](references/video-restore-relight-pipeline.md)) | [digital-twin-lipsync](skills/digital-twin-lipsync/SKILL.md) | [AI provenance](references/ai-asset-provenance.md)

## 2. Design, Publishing & Office
- Upstream: [vectorcraft](https://github.com/storytold/craft-ai-integrations/blob/e44d3a1ac48b8e3336741469a6e0c6cd2dd1ffc1/crates/app/ai-mcp/skills/vectorcraft/SKILL.md) | [designcraft](https://github.com/storytold/craft-ai-integrations/blob/e44d3a1ac48b8e3336741469a6e0c6cd2dd1ffc1/crates/app/ai-mcp/skills/designcraft/SKILL.md) | [indd-utils](https://github.com/storytold/craft-ai-integrations/blob/e44d3a1ac48b8e3336741469a6e0c6cd2dd1ffc1/crates/app/ai-mcp/skills/indd-utils/SKILL.md) | [figcraft](https://github.com/storytold/craft-ai-integrations/blob/e44d3a1ac48b8e3336741469a6e0c6cd2dd1ffc1/crates/app/ai-mcp/skills/figcraft/SKILL.md) | [pdfcraft](https://github.com/storytold/craft-ai-integrations/blob/e44d3a1ac48b8e3336741469a6e0c6cd2dd1ffc1/crates/app/ai-mcp/skills/pdfcraft/SKILL.md) | [wordcraft](https://github.com/storytold/craft-ai-integrations/blob/e44d3a1ac48b8e3336741469a6e0c6cd2dd1ffc1/crates/app/ai-mcp/skills/wordcraft/SKILL.md) | [gridcraft](https://github.com/storytold/craft-ai-integrations/blob/e44d3a1ac48b8e3336741469a6e0c6cd2dd1ffc1/crates/app/ai-mcp/skills/gridcraft/SKILL.md)

## 3. CAD, 3D, Audio, Cutting & RE
- Upstream: [cadcraft](https://github.com/storytold/craft-ai-integrations/blob/e44d3a1ac48b8e3336741469a6e0c6cd2dd1ffc1/crates/app/ai-mcp/skills/cadcraft/SKILL.md) | [texturecraft](https://github.com/storytold/craft-ai-integrations/blob/e44d3a1ac48b8e3336741469a6e0c6cd2dd1ffc1/crates/app/ai-mcp/skills/texturecraft/SKILL.md) | [materialcraft](https://github.com/storytold/craft-ai-integrations/blob/e44d3a1ac48b8e3336741469a6e0c6cd2dd1ffc1/crates/app/ai-mcp/skills/materialcraft/SKILL.md) | [soundcraft](https://github.com/storytold/craft-ai-integrations/blob/e44d3a1ac48b8e3336741469a6e0c6cd2dd1ffc1/crates/app/ai-mcp/skills/soundcraft/SKILL.md) | [loopcraft](https://github.com/storytold/craft-ai-integrations/blob/e44d3a1ac48b8e3336741469a6e0c6cd2dd1ffc1/crates/app/ai-mcp/skills/loopcraft/SKILL.md) | [stencilcraft](https://github.com/storytold/craft-ai-integrations/blob/e44d3a1ac48b8e3336741469a6e0c6cd2dd1ffc1/crates/app/ai-mcp/skills/stencilcraft/SKILL.md) | [craft-anything](https://github.com/storytold/craft-ai-integrations/blob/e44d3a1ac48b8e3336741469a6e0c6cd2dd1ffc1/crates/app/ai-mcp/skills/craft-anything/SKILL.md)

## 4. Platform, MCP & Community
- Upstream: [craft-launcher](https://github.com/storytold/craft-ai-integrations/blob/e44d3a1ac48b8e3336741469a6e0c6cd2dd1ffc1/crates/app/ai-mcp/skills/craft-launcher/SKILL.md) | [craft-ai-mcp](https://github.com/storytold/craft-ai-integrations/blob/e44d3a1ac48b8e3336741469a6e0c6cd2dd1ffc1/crates/app/ai-mcp/skills/craft-ai-mcp/SKILL.md) | [autocraft](https://github.com/storytold/craft-ai-integrations/blob/e44d3a1ac48b8e3336741469a6e0c6cd2dd1ffc1/crates/app/ai-mcp/skills/autocraft/SKILL.md) | [solidcraft](https://github.com/storytold/craft-ai-integrations/blob/e44d3a1ac48b8e3336741469a6e0c6cd2dd1ffc1/crates/app/ai-mcp/skills/solidcraft/SKILL.md) | [mailcraft](https://github.com/storytold/craft-ai-integrations/blob/e44d3a1ac48b8e3336741469a6e0c6cd2dd1ffc1/crates/app/ai-mcp/skills/mailcraft/SKILL.md) | [notecraft](https://github.com/storytold/craft-ai-integrations/blob/e44d3a1ac48b8e3336741469a6e0c6cd2dd1ffc1/crates/app/ai-mcp/skills/notecraft/SKILL.md)
- Local: [artcraft-services](skills/artcraft-services/SKILL.md) | [tokencraft](skills/tokencraft/SKILL.md)
