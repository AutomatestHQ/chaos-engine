# Creator Pro Suite: CLI & MCP Reference

Code-verified CLI commands, MCP tools, supporting AI/media engines, and file formats for the 7 flagship creator tools (`2026-12-10`).

## 1. PhotoCraft (`storytold/photocraft`, `v0.24.4`, `ai.storyteller.photocraft`)

- **Binaries:** `photocraft` (GUI), `photocraft-cli` (CLI + MCP; AppImage also accepts `./photocraft-*.AppImage --cli ...`).
- **CLI Commands:**
  - `photocraft-cli convert <IN> <OUT> [--in-place] [--pdf-dpi DPI] [--pdf-pages "2-7"] [--pdf-editable] [--gpu|--no-gpu] [--format EXT] [--quality 1..100] [--tiff-layers] [--metadata all|none|scrub]`
  - `photocraft-cli info <FILE> [--compact] [--detail]`
  - `photocraft-cli run (<FILE> | --new '<JSON>') [--cmd <ID> [--params '<JSON>']]... [--out <FILE>] [--in-place]`
  - `photocraft-cli batch --actions <FILE.json|.pcdroplet|.atn> [--action NAME] --in <DIR> --out <DIR> [--recursive] [--naming TEMPLATE]`
  - `photocraft-cli droplet <FILE.pcdroplet> <PATHS>... [--out <DIR>]`
  - `photocraft-cli commands [ID] [--json] [--filter <TEXT>]`
  - `photocraft-cli mcp [--headless] [--when-closed launch|headless|error] --automation-read-root <DIR> --automation-write-root <DIR>`
- **MCP Tools (25):** `session_list`, `agent_folders`, `doc_select`, `doc_close`, `doc_open`, `doc_new`, `doc_place`, `doc_replace_smart_object`, `doc_save`, `doc_export`, `doc_export_layers`, `doc_export_data_sets`, `doc_import_data_sets`, `doc_inspect`, `render_preview` (`image/png`), `command_list`, `command_run`, `command_batch`, `jobs_list`, `jobs_cancel`, plus live-window `ui_inspect`, `ui_screenshot`, `ui_pointer`, `ui_menu_invoke`, `ui_set`, `control_call`.
- **Formats & Engines:** `.pcraft`, `.psd`/`.psb`, `.ora`, layered `.tiff` (R/W); `.xcf`, `.kra`, `.pdn`, `.afphoto`, `.svg`, `.pdf`, Camera RAW (read); `.png`, `.jpg`, `.webp`, `.jxl`, `.exr`, `.hdr`, `.dds`, `.dpx`; `.atn`, `.abr`, `.wasm` filter plugins; local SAM 2.1 / BEN2+ViTMatte / InSPyReNet segmentation & matting.

## 2. LightCraft (`storytold/lightcraft`, `v0.22.0`, `ai.storyteller.lightcraft`)

- **Binaries:** `lightcraft` (GUI, default library `~/Pictures/LightCraft Library/catalog.snap`), `lightcraft-cli`.
- **CLI Commands:**
  - `lightcraft-cli render <IN> -o <OUT> [--set CONTROL=VALUE]... [--settings FILE.json|.lcpreset|.xmp] [--preset ID] [--size N] [--quality 1..100]`
  - `lightcraft-cli run [--library DIR] [--import PATH]... [--script FILE|-] [--keep-going] [COMMAND '<JSON>'...]`
  - `lightcraft-cli merge hdr|panorama|hdr-panorama|hdr-batch [--deghost none|low|medium|high] [--projection auto|spherical|cylindrical|perspective] [--boundary-warp 0..100] [--auto-crop] <FILES...>`
  - `lightcraft-cli snapshot [--library DIR] [-o OUT.png] [--size WxH]`
  - `lightcraft-cli denoise-serve [--model ID] [--listen 127.0.0.1:7990] [--token-env LIGHTCRAFT_DENOISE_TOKEN] [--run-on auto|gpu|cpu]`
  - `lightcraft-cli commands [--json]` and `lightcraft-cli controls [--json]`
  - `lightcraft-cli mcp [--headless] [--when-closed launch|headless|error] [--library DIR] [--command-tools] [--compact] [FILES/FOLDERS...]`
- **MCP Tools (26):** `import`, `query_photos`, `select_photos`, `list_controls`, `get_develop`, `set_develop`, `apply_preset`, `crop`, `render_photo`, `export`, `render_preview`, `doc_inspect`, `command_list`, `command_run`, `command_batch`, `agent_folders`, plus 10 live-window UI tools (`ui_inspect`, `ui_screenshot`, `set_ui`, `click`, `press_key`, `type_text`, `pointer_gesture`).
- **Formats & Engines:** Pure-Rust RAW demosaic (`.dng`, `.cr2`/`.cr3`, `.arw`, `.nef`, `.raf` Bayer/X-Trans, `.rw2`, `.pef`, `.orf`), `.lrcat` catalog import, `.xmp` sidecars, `.lcpreset`, SAM 3 (`candle`) concept/point AI masks, Bayer RAW AI denoise (`denoise-serve` `:7990`), ISO 21496-1 HDR gain-map JPEG/AVIF/JXL, and AV1 `.mp4`/`.webm` slideshows.

## 3. FilmCraft (`storytold/filmcraft`, `v0.21.1`, `ai.storyteller.filmcraft`)

- **Binaries:** `filmcraft` (GUI), `filmcraft-cli` (self-contained pure-Rust + OS hardware codecs, zero external FFmpeg needed).
- **CLI Commands (global `[--project p.fcproj] [--save] [--save-as out.fcproj] [--bridge 127.0.0.1:PORT]`):**
  - `filmcraft-cli inspect [project|sequence]` and `filmcraft-cli probe <MEDIA> [--image-sequence]`
  - `filmcraft-cli import <FILE>...`
  - `filmcraft-cli exec <ID> [key=value ... | '<JSON>']` and `filmcraft-cli run <SCRIPT.jsonl | ->`
  - `filmcraft-cli commands [FILTER] [--json]` and `filmcraft-cli describe <ID>`
  - `filmcraft-cli render --seconds <S> --out <FILE.png> [--scale <F>]`
  - `filmcraft-cli export <OUT> [--preset <NAME>] [--format h264|hevc|prores|dnxhr|apv|mjpeg|mxf-op1a|mxf-opatom|png|tiff|gif|wav|aiff|aac|mp3] [--range entire|inOut|workArea] [--start <S> --end <S>] [--gpu-rendering auto|off] [--quality 0..100]`
  - `filmcraft-cli export --list-presets [QUERY]`
  - `filmcraft-cli mcp [--headless] [--when-closed launch|headless|error] [--project <p.fcproj>]`
- **MCP Tools (18):** `command_list`, `command_run`, `command_batch`, `doc_inspect`, `project_inspect`, `sequence_inspect`, `media_import`, `render_preview`, `render_frame`, `agent_folders`, plus 8 live-window UI tools.
- **Formats & Engines:** `.fcproj`, `.fcpxml`, `.otio`, `.edl`, `.aaf`, `.omf`, `.mp4`/`.mov`/`.mkv`/`.webm`/`.mxf` (H.264, HEVC, AV1, ProRes, DNxHR, APV), 3D LUTs & scopes, parametric EQ/compressor/loudness DSP, local Whisper ASR captions (`.srt`/`.vtt`/`.scc`), and local Kokoro-82M neural CPU TTS (`filmcraft-tts`).
- **Confinement & store:** `artcraft_ctl.py` validates `.fcproj`/`.otio` paths with `realpath` + `O_NOFOLLOW` inside `--read-root`/`--write-root`, sets isolated `XDG_CONFIG_HOME`, and on Linux injects `MALLOC_ARENA_MAX=2` and `RAYON_NUM_THREADS=7`. `craft-anything` stays a reverse-engineering workbench (`--restricted --project`) and is not an NLE. Shared models use `artcraft_ctl.py models-folder` and `connections.json` under `CRAFT_AI_DIR`. `craft-ai-core` `DEFAULT_MAX_INLINE_BYTES = 32 MiB`. `lightcraft#3493` keeps `lightcraft-cli` on pure-Rust `realesr-general-x4v3`. Batch: `repixel-cli --json --ai-store`.

## 4. EffectCraft (`storytold/effectcraft`, `v0.26.0`, `ai.storyteller.effectcraft`)

- **Binaries:** `effectcraft` (GUI), `effectcraft-cli`.
- **CLI Commands (global `[--project F.ecproj | --demo | --empty] [--save | --save-as F.ecproj] [--gpu]`):**
  - `effectcraft-cli info`, `effectcraft-cli commands [--filter TEXT]`, `effectcraft-cli exec <ID> [--params '<JSON>']`
  - `effectcraft-cli props <COMP> <LAYER> [--time S]`, `get <COMP> <LAYER> <PATH> [--time S]`, `set <COMP> <LAYER> <PATH> <VAL> [--time S] [--expression EXPR]`
  - `effectcraft-cli render-frame [--comp C] [--time S | --frame N] [--out F.png] [--transparent] [--template T.ectemplate [--values V.json]]`
  - `effectcraft-cli render [--comp C] --out <FILE> [--format h264|hevc|av1|prores|webm|png|jpeg|tiff|exr|tga|gif|wav|aiff] [--start S] [--end S] [--fps N] [--channels rgb|rgba] [--prores proxy|lt|standard|hq|4444|4444xq]`
  - `effectcraft-cli script <FILE.jsx> [F.ecproj]` or `effectcraft-cli script --eval '<JS>'`
  - `effectcraft-cli mcp [--headless] [--when-closed launch|headless|error] --automation-read-root <DIR> --automation-write-root <DIR>`
- **MCP Tools (36):** `command_list`, `describe_command`, `command_run`, `batch` (`"$1.layer"` cross-step refs), `doc_inspect`, `get_project`, `get_comp`, `get_layer`, `get_property`, `set_property`, `add_keyframe`, `add_effect`, `list_effects`, `list_fonts`, `render_preview` (multi-timestamp contact sheets up to 64 cells!), `render_frame`, `open_project`, `save_project`, `undo`, `redo`, `run_script`, `script_ui`, `agent_folders`, plus 9 UI tools.
- **Formats & Engines:** `.ecproj`, `.ecprojx`, parameterized `.ectemplate`, `.aep`/`.aepx` R/W, Lottie `.json`/`.lottie` R/W, 3D meshes (`.obj`/`.gltf`/`.glb`/`.fbx`/`.stl`), Boa JS expressions & `.jsx`, SAM 2.1 video Roto tracker, 3D camera tracker, OpenEXR half/float, ProRes 4444.

## 5. AniCraft (`storytold/anicraft`, `v0.3.0`, `ai.storyteller.anicraft`)

- **Binaries:** `anicraft` (GUI), `anicraft-cli` (CLI frame flags are **1-based**; MCP frame indices are **0-based**).
- **CLI Commands:**
  - `anicraft-cli new --out <FILE.anicraft> [--width W] [--height H] [--fps F]`
  - `anicraft-cli info <FILE>`, `fla-dump <FILE.fla>`, `formats`, `commands`
  - `anicraft-cli render <FILE> --out <FRAME.png> [--frame N] [--scale S]` and `render-seq <FILE> --out-dir <DIR> [--from N] [--to N]`
  - `anicraft-cli gif|apng|webp <FILE> --out <OUT> [--from N] [--to N] [--scale S]`
  - `anicraft-cli export <FILE> --format png|png-sequence|gif|apng|webp|svg|svg-sequence|sprite-sheet|lottie|html|video --out <PATH>`
  - `anicraft-cli exec <FILE> <COMMAND> ['<JSON>'] [--save OUT.anicraft] [--in-place]` and `run <FILE> <SCRIPT.json> [--save OUT]`
  - `anicraft-cli mcp [<FILE>] [--headless] --automation-read-root <DIR> --automation-write-root <DIR>`
- **MCP Tools (6):** `anicraft_commands`, `anicraft_run` (pass `"confirm": true` on `doc.new`/`doc.open`), `anicraft_run_script`, `anicraft_document`, `anicraft_render`, `agent_folders`.
- **Formats & Engines:** `.anicraft`, `.fla` (CS5+ XFL & Flash 8-CS4 binary CFB), `.xfl`, `.lottie`, `.svg`, `.psd`, IK/spring bone rigging, shape/motion tweens, Z-depth camera, HTML5 Canvas interactive bundle, optional `ANICRAFT_FFMPEG`.

## 6. DeckCraft (`storytold/deckcraft`, `v0.20.0`, `ai.storyteller.deckcraft`)

- **Binaries:** `deckcraft` (`--show` starts slideshow immediately), `deckcraft-cli` (slide indices are **0-based**).
- **CLI Commands:**
  - `deckcraft-cli info <FILE>` and `deckcraft-cli convert <IN> <OUT>`
  - `deckcraft-cli render <FILE> [--slide N | --all] [--scale 2] [--transparent] <OUT>`
  - `deckcraft-cli render-transition <FILE> --slide <N> --t <T[,T...]> [--width PX] <OUT.png>`
  - `deckcraft-cli run [--in FILE | --sample] [--cmd COMMAND[=PARAMS] | --cmd-file FILE]... [--save OUT] [--export OUT]`
  - `deckcraft-cli commands [FILTER]` and `deckcraft-cli describe <COMMAND>`
  - `deckcraft-cli mcp [--headless] --automation-read-root <DIR> --automation-write-root <DIR>`
- **MCP Tools (26):** `new_presentation`, `open_presentation`, `save_presentation`, `export`, `inspect_document`, `inspect_slide`, `render_slide`, `add_slide`, `go_to_slide`, `add_shape`, `add_text_box`, `set_text`, `insert_picture`, `insert_table`, `insert_chart`, `list_commands`, `run_command`, `batch`, `agent_folders`, plus canvas/window tools.
- **Formats & Engines:** `.deckcraft` & `.pptx` round-trip (preserving unedited OOXML parts), `.potx`/`.ppsx` and unencrypted legacy `.ppt`/`.pot`/`.pps` import, searchable vector `.pdf` (slides, speaker notes, 1/2/3/4/6/9-up handouts), `.png`/`.jpg`, animated `.gif`, `.md`/`.txt`/`.rtf` outlines.

## 7. ArtCraft Studio (`storytold/artcraft`, `v0.42.1`, `ai.artcraft.app` & `artcraft_native`)

- **Runtimes:** Desktop Tauri IDE (`artcraft`) + pure-Rust `egui` client (`artcraft_native`, automation env vars `ARTCRAFT_OPEN=<path>`, `ARTCRAFT_PAGE=<route>`, `ARTCRAFT_SCREENSHOT=<out.png>`, `ARTCRAFT_SCREENSHOT_EXIT=1`) + minimal experimental `artcraftx` (`:5183+`).
- **Config & Backend Routing:** `~/Artcraft/settings/env_configs.json` switches between hosted `https://api.storyteller.ai` and self-hosted `storyteller-web` (`http://localhost:12345`); jobs persist in `~/Artcraft/state/native_provider_jobs.json`.
- **Capabilities:** 2D/3D scene compositing, character posing & identity transfer, kitbashing, background removal, inpainting, image-to-3D mesh, Gaussian splat worlds, and image-to-video across OmniGen, FLUX, Gemini, OpenAI/Sora, Seedance, and World Labs.
