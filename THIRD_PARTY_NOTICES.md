# Third-party notices

This portable tree is MIT licensed. See [LICENSE](LICENSE). The notices below
cover bundled companions and patterns reimplemented from published sources.
No third-party runtime was copied into this tree.

## Caveman

- License: MIT
- Copyright (c) 2026 Julius Brussee
- Upstream: https://github.com/JuliusBrussee/caveman
- Local pin: [vendor/caveman/PIN.json](harness/vendor/caveman/PIN.json)
- Local license: [vendor/caveman/LICENSE](harness/vendor/caveman/LICENSE)

Only the MIT skill and hook files listed in that pin are vendored. Upstream
Engine-linked directories licensed under Business Source License 1.1 are not
included here.

## Ponytail

- License: MIT
- Copyright (c) 2026 DietrichGebert
- Upstream: https://github.com/DietrichGebert/ponytail
- Local pin: [vendor/ponytail/PIN.json](harness/vendor/ponytail/PIN.json)
- Local license: [vendor/ponytail/LICENSE](harness/vendor/ponytail/LICENSE)

The skill body in that pin is verbatim upstream. `hooks/ponytail-config.js` carries a ChaosEngine project-mode overlay, documented in [vendor/ponytail/INVENTORY.md](harness/vendor/ponytail/INVENTORY.md). The other hook bodies are verbatim upstream.

## ICM Architect

- License: MIT
- Copyright (c) 2026 Jake Van Clief
- Upstream: https://github.com/RinDig/icm-architect
- Local pin: [vendor/icm-architect/PIN.json](harness/vendor/icm-architect/PIN.json)
- Local license: [vendor/icm-architect/LICENSE](harness/vendor/icm-architect/LICENSE)

Skill, references, and templates in that pin are verbatim upstream, nested under
`skills/icm-architect/` for ChaosEngine plugin discovery.

## Task Observer methodology (self-improve skill)

- License: CC BY 4.0
- Copyright / credit: Eoghan Henn / rebelytics
- Upstream: https://github.com/rebelytics/one-skill-to-rule-them-all
- Local adaptation: [skills/self-improve](harness/skills/self-improve) (lean CE-native rewrite; see UPSTREAM.md and references/research-adopt-reject.md)

## Test-driven development adaptation

See [references/test-driven-development.LICENSE](harness/references/test-driven-development.LICENSE).

## DeepSeek Harness patterns

- License: MIT
- Copyright (c) 2026 DeepSeek
- Upstream license: https://github.com/deepseek-ai/deepseek-harness/blob/master/LICENSE
- Architecture reviewed at commit `39163dd30f703a79079e2d2446545cff3c453738`
- Ideas only. No upstream file was copied. The repeat reminder and the unknown-outcome rule are original code and prose.

Capability seams, orthogonal outcomes, tool-result pruning, spill, and code
mode were reimplemented as portable guidance and installer contracts. The
Node runtime, Cordis kernel, session log, agent loop, and UI were not copied.

## CUGA patterns

- License: Apache-2.0
- Upstream: https://github.com/cuga-project/cuga-agent
- Pinned commit: `f6e2335aa326e1cfdeb6e80a350394f6ab8b7b72`
- Studied: 2026-11-14
- Ideas only. No CUGA file was copied.

## Spec Kit (ideas only)

- License: MIT
- Copyright GitHub, Inc.
- Upstream: https://github.com/github/spec-kit
- Researched commit: `2ee2b1e8005905db05f5717300a469b3068b908f`
- No files were copied. ChaosEngine did not vendor the CLI or the templates. The intent checks in this tree are original code.

## Context Mode (ideas only)

- License: Elastic License 2.0
- Upstream: https://github.com/mksglu/context-mode
- Researched commit: `890a3f6b8015b0ca4ab5761db8335c02325b0470`
- No files were copied. ChaosEngine did not vendor the plugin. The manual store in this tree is original code.

## Design skills add-on (optional)

The optional `addons/design-skills/` cards re-express, in their own words and
with attribution, rules from these published sources. No upstream file is
copied. Commits are pinned in `addons/design-skills/INVENTORY.md` (present
when the add-on is installed).

- Anthropic skills (frontend-design, canvas-design, algorithmic-art,
  brand-guidelines, theme-factory): Apache-2.0 (per-skill LICENSE.txt).
  See the anthropics/skills notice below.
- impeccable (`v4.13.20`, engine `0.1.55`): Apache-2.0; its NOTICE terms apply (ideas only; 0 lines copied).
  https://github.com/pbakaus/impeccable
- taste-skill: MIT. https://github.com/leonxlnx/taste-skill
- Web Interface Guidelines: MIT.
  https://github.com/vercel-labs/web-interface-guidelines
- HyperFrames: Apache-2.0. https://github.com/heygen-com/hyperframes
- claude-remotion-skill: MIT. https://github.com/haidrrrry/claude-remotion-skill
- ffmpeg-video-editor: MIT. https://github.com/bryanwhl/ffmpeg-video-editor
- video-editor: MIT. https://github.com/naveedharri/video-editor
- brag: MIT (ideas only; bundled music and effects not reused). https://github.com/latent-spaces/brag

Tools the cards call (VHS, Manim, Kokoro, whisper.cpp, DeepFilterNet,
Real-ESRGAN, VMAF, FFmpeg) are installed by the user and are not bundled.

## External Skill & Harness Pattern Inspirations (Ideas Only)

Original ChaosEngine code/prose inspired by MIT-licensed ideas (zero copied upstream code):
- **gstack** (`scope_freeze`, gate-integrity patterns) — MIT, Copyright (c) Garry Tan (`https://github.com/garrytan/gstack`).
- **cnp-review** (gate-relaxation advisory leads, security code-review method, change-review method & finding contract, variant search, CI hardening & zero-tests-ran; ideas only, no file copied, all text and code original; pinned commit `302aaed5ea5c1f6f7a7dcfcfda36a00ff807adac`, studied 2026-12-14) — MIT, Copyright (c) 2026 Poshan Pandey (`https://github.com/poshan0126/cnp-review`). Transitive credits in cnp-review's `NOTICE.md` for studied ideas only: `trailofbits/skills` (CC-BY-SA-4.0; false-positive and variant methods, units checks), `garrytan/gstack` (MIT; gate-integrity patterns), `Pustelto/code-review-skills` (MIT; hazard classes, delegation trace), `EveryInc/compound-engineering-plugin` (MIT; confidence anchors, quote-the-line), `codexstar69/bug-hunter` (MIT; severity rubric), `getsentry/warden` (Apache-2.0; integrity and sabotage review), `getsentry/skills` (Apache-2.0; security model), `wioui/security-review-skill` (MIT; AI-written PR checks), `tanviet12/vbsec` (MIT; input trust levels). Unused: `imbue-ai/vet` (AGPL-3.0) and `ksimback/tech-debt-skill` (no licence).
- **craft-anything** (recovery evidence, observer/implementer barrier, characterization & parity ledger, traffic-to-spec inference, target-scoped rights receipt; ideas only, no file, prompt, schema, or ArtCraft mark copied, all text and code original; pinned commit `ad20226ceb151c5d43390d03b6dbf214de514845`, studied 2026-12-14) — dual `MIT OR Apache-2.0` (`https://github.com/storytold/craft-anything`).
- **pstack** (`blast-radius`, 10-host `disable-model-invocation` compiler, `verify-<app>` scaffolder & AST `deslop`; clean-room ideas only, zero copied lines; pinned `cursor/plugins` @ `200f83121db39557df1aaed3bd11738d6b4f2eff`, `mdsmithaustin/pstack`, `ahmedbenaw/pstack`, `backnotprop/pstack`, `PickleBoxer/pstack`) — MIT, Copyright (c) 2026 Lauren Tan, Cursor & pstack contributors (`https://github.com/cursor/plugins`, `https://github.com/pstack-dev/pstack`).
- **mattpocock/skills** (`GLOSSARY.md` slices) — MIT, Copyright (c) Matt Pocock (`https://github.com/mattpocock/skills`).
- **andrej-karpathy-skills** (surgical scope) — MIT, Copyright (c) Multica AI / Andrej Karpathy (`https://github.com/multica-ai/andrej-karpathy-skills`).
- **jensai-skills** (8-state UI check) — MIT, Copyright (c) Jens (`https://github.com/NulightJens/jensai-skills`).

## ChaosControl & SHAFT Live-Session Patterns (Ideas Only)

Clean-room architectural references studied for `addons/chaos-control-playbooks/` and `mcp_cli` presets (zero upstream code copied, zero AGPL dependencies):
- **playwright-mcp** (accessibility-tree browser session patterns) — Apache-2.0 (`https://github.com/microsoft/playwright-mcp`).
- **Aider RepoMap** (personalized PageRank map ideas; zero copied source) — Apache-2.0 (`https://github.com/Aider-AI/aider`).
- **Goose recipes** (non-nesting sub-recipe and compaction-summary ideas; zero copied source) — Apache-2.0 (`https://github.com/aaif-goose/goose`).
- **Stagehand** (`%secret%` prompt-blind substitution ideas; zero copied source) — MIT (`https://github.com/browserbase/stagehand`).
- **Maestro** (mobile session pattern ideas; zero copied source) — Apache-2.0 (`https://github.com/mobile-dev-inc/Maestro`).
- **chrome-devtools-mcp** (loopback DevToolsActivePort attach patterns) — Apache-2.0 (`https://github.com/ChromeDevTools/chrome-devtools-mcp`).
- **Windows-MCP** (Windows UIA desktop grounding concepts) — MIT (`https://github.com/CursorTouch/Windows-MCP`).
- **Microsoft UFO²** (desktop OS-agent readiness & focus patterns) — MIT (`https://github.com/microsoft/UFO`).
- **OculiX 4.0** (visual grounding & HiDPI normalization concepts) — MIT/BSD-3-Clause clean-room reference via `AutomatestHQ/shaft` (`https://github.com/AutomatestHQ/shaft`).

## Anthropic skill-creator (ideas only, Apache-2.0)

- **anthropics/skills `skills/skill-creator`** (frontmatter angle-bracket/compatibility checks, near-miss trigger/holdout evals, non-discriminating paired assertion diagnostics; ideas only, zero code/templates/prose copied; pinned commit `c82f95bc9d46711013adb11f692bcd915f559ce0`, studied 2026-12-18) — Apache-2.0 (`skills/skill-creator/LICENSE.txt`), Copyright 2026 Anthropic, PBC. (`https://github.com/anthropics/skills`).

## Microsoft Agensh v1.5 (ideas only, MIT)

- **microsoft/Agensh** (clean-room helper primitives — stdlib except PyYAML-backed `validate_skills.py` — inspired by POSIX dir-fsync/`O_NOFOLLOW` regular-file IO, delivery-id/uncertain-delivery receipt & post-truncation placeholder-evidence helpers, MCP UTF-8 byte cap / `structuredContent` flatten / description fallback helpers, headless Claude `--replay-user-messages` arg helper, `context: fork` validator with cycle-safe walk, throttled `activity` heartbeat, and render-snapshot PR diff CI; ideas only, zero code/prompts copied; pinned commit `b1b4a11e67d5dae759240b56c2babbbbf1344f73`, studied 2026-12-18) — MIT, Copyright Microsoft Corporation (`https://github.com/microsoft/Agensh`).

## ArtCraft suite add-on (optional)

Optional `addons/artcraft-suite/` ships `scripts/artcraft_ctl.py` (stdlib Python) and 4 ChaosEngine-only skills (`artcraft-studio`, `artcraft-services`, `tokencraft`, `video-restore-relight`), while pointing to the 26 canonical `MIT OR Apache-2.0` tool skills in `storytold/craft-ai-integrations` (`crates/app/ai-mcp/skills/`) without duplicating them in git; `artcraft_ctl.py sync-skills` caches those upstream guides into user space (`~/.local/opt/artcraft/skills`) on demand.

- Official ArtCraft desktop, CLI, launcher, and MCP gateway repositories
  (`https://github.com/storytold/*`) and approved community repositories
  (`tangency-labs/solidcraft`, `UCSLabs/mailcraft`,
  `AlienTechSoftware/notecraft`) are downloaded by the user on demand into user
  space (`~/.local/opt/artcraft`) from upstream releases or built from upstream
  source.
- `storytold/tokencraft` is licensed upstream under `AGPL-3.0-only`; ChaosEngine
  ships zero TokenCraft code and interacts strictly over external CLI, HTTP, or
  JSON-RPC MCP process boundaries when the user runs their own instance.
- `addons/artcraft-suite/skills/video-restore-relight/` documents commercial-safe
  CLI workflows referencing user-fetched permissive upstream tools (zero weights
  or source bundled): `Marigold`, `MediaPipe`, `Light-A-Video`, `Relit-LiVE`,
  `MODNet`, `ViTMatte`, `SAM 2.1`, `OpenImageDenoise`, `BasicVSR++`, `SeedVR2`,
  `FlashVSR` (`Apache-2.0`); `IC-Light` (`Apache-2.0` + `CreativeML OpenRAIL-M`);
  `BEN2`, `BiRefNet`, `FidelityFX CAS` (`MIT`); `Real-ESRGAN`, `OpenColorIO`
  (`BSD-3-Clause`); `libplacebo` (`LGPL-2.1+`); `DeepFilterNet3` (`MIT OR Apache-2.0`).

## Clean-Room Causal Attribution & Yield Stats (ideas only)

- **NVIDIA/AutoFA** (commit-invariant causal signatures, fault-side attribution, tri-state clause verdicts, self-patch integrity checks, claim-hash invalidation, dev-vs-heldout exposure gating, anti-proxy linting, and pure-stdlib yield statistics; ideas only, zero code copied; pinned commit `1a9ed0615a1332d5e04207470510a020c60cd4c6`, studied 2026-12-19) — `CC-BY-4.0 AND Apache-2.0`, Copyright 2026 NVIDIA Corporation & Affiliates (`https://github.com/NVIDIA/AutoFA`).
- **Scale AI interaction taxonomy (`arXiv:2607.28802`)** (memory-edge fault mode taxonomy; ideas only, zero code copied; Harsh Raj et al.) — `CC-BY-4.0`.

## Clean-Room Agent Harness Study (ideas only)

- **Anthropic `claude.dev/blog` engineering series** (anti-hobble prompt auditing, truthful wall-clock pacing & low-token-budget suppression, honest verifier convergence, and indirect `.env*`/sandbox pre-guards; ideas only, zero prose or code copied; studied 2026-12-19) — © 2026 Anthropic PBC.
- **`anthropics/skills` (`skills/claude-api`)** (audit & held-out hillclimb evaluation concepts; ideas only, zero files vendored; pinned commit `c82f95bc9d46711013adb11f692bcd915f559ce0`) — `Apache-2.0`.

## Clean-Room Wave 1–3 Study References

Alphabetical clean-room study notices (ideas only; 0 code/prompt/schema/weight lines copied). Excluded as adopted deps: `AGPL-3.0`, `CC-BY-NC`, `OmAI-1.0`, `qwen-research`, `lfm1.0`.

- **agentclientprotocol/agent-client-protocol** `schema-v1.39.1@50672b4ce6563a90dd0e4a82a2d3a398dc1181ee` — `Apache-2.0`, https://github.com/agentclientprotocol/agent-client-protocol (ideas only; 0 lines copied)
- **agentskills/agentskills** — `Apache-2.0`, https://github.com/agentskills/agentskills
- **Ahmed-Ali/readable-rs** (`v0.2.5@ada65f28467197a02742b47875fca64302e336d8`, `main@6a78494a54d35f5a4b85117f0fe41044d3eb0a80`) — `Apache-2.0`, 0 lines copied
- **algorithmicsuperintelligence/openevolve** `v0.4.1@73448d715968b3578d8458b16295e827edd2b6bf`, `main@fd12748fd00085eaa2b7b23077e7b41518d76072` — `Apache-2.0`, https://github.com/algorithmicsuperintelligence/openevolve (clean-room architecture only; 0 lines copied)
- **Alisa0808/vox-director** `main@6a85a7c341610442a6a5b1885e6e0217ab82a11f` (`MIT`, 0 lines copied; Atlas Cloud & watermark firewalled); **anthropics/claude-code-playground** `main@569c5283d9a0a7ee7938df85bb32e4f48cbb8c86` (`Apache-2.0`); **anthropics/claude-plugins-official** `main@c9308d8f85c0dd11919e9c9620743e5246980241` (`Apache-2.0` root; `plugins/claude-security` proprietary RED-firewalled); **anthropics/knowledge-work-plugins** `main@cda82fc853026cda5cfac488ea6d931cf5c89859` (`Apache-2.0`/`MIT`); **anthropics/skills** `main@719bc4d770751e89b8937629f83a2f87bcdef070` (`frontend-design` `Apache-2.0`; `doc-coauthoring` AMBER-firewalled); **anthropics/launch-your-agent** `main@d5d0ffbca3abe857478165a7c48f4cfc39a50920` (`Apache-2.0`); **anthropics/claude-quickstarts** `main@9089c6a3c9cee90dcc882aacad5a7b79589d890d` (`MIT`); **anthropics/prompt-eng-interactive-tutorial** `master@277b2b93f2c19c7da0523486c7cf62b60862d946` (`AmazonBedrock/` `MIT-0`, root `Anthropic 1P/` AMBER-firewalled).
- **AndyMik90/Aperant** — `AGPL-3.0-only` (excluded study only), `develop@20250db069a849ab001ac6ab9e3e9779886ab9e2`, https://github.com/AndyMik90/Aperant
- **anomalyco/opencode** `v2.6.7@e78283a2217c8c7501c5b45a4687ab1781f8e8c2` — `MIT`, https://github.com/anomalyco/opencode (ideas only; 0 lines copied; hosted Zen/Share firewalled)
- **Anthropic docs** — ©2026 Anthropic PBC (`code.claude.com/docs` v2.1.353; proprietary; 0 lines copied)
- **anthropics/claude-agent-sdk-python** — `MIT`, ©2025 Anthropic, PBC, https://github.com/anthropics/claude-agent-sdk-python
- **anthropics/claude-code-action** — `MIT`, ©2025 Anthropic, PBC, https://github.com/anthropics/claude-code-action
- **anthropics/claude-plugins-official `plugins/claude-code-setup`** (`main@c9308d8f85c0dd11919e9c9620743e5246980241`) — `Apache-2.0`, https://github.com/anthropics/claude-plugins-official (clean-room stack-signal recommender ideas only; 0 lines copied)
- **anthropics/sandbox-runtime** — `Apache-2.0`, https://github.com/anthropics/sandbox-runtime
- **CCT 14-Plugin Content & Motion Clean-Room Study (`2026-12-24`, `0` lines copied)** — `bradautomates/claude-video` (`MIT`, `v0.3.2@03ceb42f7fa2c4439aca01752118044baabffb8f`), `apify/apify-mcp-server` (`MIT`, `master@6a52c0c961c3742c81a6ce7beaf35a041796383c`), `kimtaeyoon83/mcp-server-youtube-transcript` (`MIT`, `main@7bd44028cf541cd73d9a9eb417a2069d8edca349`), `Jakeschincariol/youtube-agent-skill` (`MIT`, `main@a2feb2104981a375ffd4f87ee04f4f5344ac43c6`), `Jakeschincariol/instagram-agent-skill` (`MIT`, `main@d03c56bb598be770c60b201f94237e5d1a4268a6`), `Vincentwei1021/video-shotcraft` (`Apache-2.0`, `main@91678a4e27c034be1143b043f92bb5b7b56951ed`, ©2026 Vincent Wei), `nexu-io/openmotion` (`Apache-2.0`, `main@9911299e962ec668d890d52f465f31ff67fed4f4`, ©2026 OpenDesign / Nexu), `doorlessai/stickman-video-director` (`MIT`, `main@fe587eb7ffb79d36af65e1d264fb1878eefe3f0a`), `nateherkai/herk-edit-kit` (`MIT`, `main@10511e5af86fc47756ea89803b397422e2d89284`), `AgriciDaniel/claude-shorts` (`MIT`, `main@a369fad9d84287edbb8fa3ab515f268e770f683b`), `heygen-com/hyperframes` (`Apache-2.0`, `v0.10.65` / `main@969264f883a8c3e451c8ae44ad9cdeb74667f3e1`, ©2026 HeyGen). Firewalled (`CE-SC13`, not adopted/bundled): `OpenMontageInc/OpenMontage` (`AGPL-3.0`, `4daa0566053be270ee6109dee0b0c940bcce7301`, RED), `remotion-dev/skills` (`NOASSERTION` Issue #31, `2d814248b8204fd4ee081ec67a8d334f020a3b88`, RED), `joeseesun/qiaomu-anything-to-notebooklm` (`fetch_url.sh` paywall-spoof cascade, `cea6ceee8cdcd01a573af5ae75c2d3cffc20650b`, RED).
- **charm.land/catwalk** — `MIT`, `v3.14.0`, 0 lines copied
- **charmbracelet/crush** — `FSL-1.1-MIT`, `7ff8bf3f17bade3bdb4616e0d3205beb27b8f6da`, 0 lines copied, not vendored
- **cjpais/Handy** `v0.10.3@bd77b22ee33231114da09aff91b37810b9d0e955` — `MIT`, https://github.com/cjpais/Handy (0-VRAM CPU Parakeet v3/Silero VAD study; 0 lines copied)
- **cloudspannerecosystem/spannercg** — `MIT`, `b4f30132ff1c80596efc96154861bfd3c344b17d`, Google LLC and Colby Mchenry, 0 lines copied
- **colbymchenry/codegraph** (`main@7e146f14258673120bc8bbe4c52489c9c3fbb6c3`, `v1.6.7@1dd70eb2f9987e2110f8962557f467f6107a94ae`) — `MIT`, Copyright (c) 2026 Colby Mchenry, https://github.com/colbymchenry/codegraph (clean-room governor design study only; 0 lines copied; telemetry/waitlist/pipe-install/hijacked `tree-sitter-erlang` firewalled)
- **ComputerUseAgent/AutoCua** `v4.1.0@0e6e1b3260648177be4c4ac11a12bcbd281dc892` — `MIT`, https://github.com/ComputerUseAgent/AutoCua (ideas only; 0 lines copied)
- **CopilotKit/OpenBot** — `MIT`, `32234bbf7dee2ea042cbfab9edc2e728e6171da1`, 0 lines copied; CopilotKit Intelligence rejected
- **debpalash/omnivoice-gallery** (`main` & `dub-demo-v1@5908cff55421b17ab585dd8873c8b16bd09b9359`, `voices-v1@52698a32875090193b69050e190be421ad4b214e`) — `MIT` tooling study (`OpenRAIL-M` designed presets / `CC-BY-4.0` consented refs; 0 lines copied); `debpalash/VoiceStudio` (`v0.6.3@ff6506738292e7e176636712f827606db72f66bd`, `AGPL-3.0-only`) and `Serveurperso/OmniVoice-GGUF` / `k2-fsa/OmniVoice` (`CC-BY-NC` default weights) strictly firewalled.
- **deepseek-ai/3FS** (`vnext@20e7166e210ee281e4a9994f148545c1e6a21006`, `main@e23f2af4a0c39a4270888737a35a7327a5e59a5d`) — `MIT`, Copyright (c) 2025 DeepSeek, https://github.com/deepseek-ai/3FS (ideas only: CRAQ/USRBIO/4 KiB O_DIRECT tiering; 0 lines copied)
- **EL4CTEO/fast-anything** — `MIT OR Apache-2.0`, ©2026 EL4CTEO, `v3.1.1@54f0e8df12e40df5ce621f507cb07c34edaab89a`, https://github.com/EL4CTEO/fast-anything
- **EL4CTEO/shrink-anything** — `MIT`, ©2026 EL4CTEO, `v0.5.5@49383f36ca29eb0661ff811a4fc7fb868b9d9c9d`, https://github.com/EL4CTEO/shrink-anything
- **enabled404/cvestate** `v1.0.0@10de5e0ed84f48f55ae7d015dd8f058cd561f88d` — `Apache-2.0` (clean-room CVE/SSVC governor ideas only; 0 lines copied)
- **everyinfra/seo-skills** `v0.48.5@c8395223017149886d3af1f6855005745abe1882` — `Apache-2.0`, https://github.com/everyinfra/seo-skills (ideas only; 0 lines copied)
- **Genymobile/scrcpy** — `Apache-2.0`, https://github.com/Genymobile/scrcpy. No server binary is bundled. A referenced release must use that official URL and a SHA-256 pin.
- **google-gemini/gemini-api-cli** `v0.8.0` at `fe2a5f41a460cb5a04792f4b923435d5ad554fdd` — `Apache-2.0`, https://github.com/google-gemini/gemini-api-cli. Ideas only. 0 lines copied.
- **google-gemini/gemini-skills** `v2.16.0` at `f4f25e3c8b55af599231b0a00f97dfd56d031cb2` — `Apache-2.0`, https://github.com/google-gemini/gemini-skills. Ideas only. 0 lines copied.
- **google/elephant-goldfish-model** (`main@b60338cdfbccfd2783ada25473513f3b2a20ac5f`) — `Apache-2.0`, https://github.com/google/elephant-goldfish-model (clean-room 5-stage stateless Goldfish design/drift audit ideas only; 0 lines copied)
- **io.modelcontextprotocol/skills** (`modelcontextprotocol/ext-skills`) — `Apache-2.0`, https://github.com/modelcontextprotocol/ext-skills (ideas only; 0 lines copied)
- **joshuaswarren/neuralsplice** `main@17d71c706a5cb3b1987bbcecacb5042e974075b8`, `v1.1.0@3cf35b7526cbc43489611965587bf49a8ccef7da`, `v1.0.0@14d7c0605e4925b9e715d498b627d41a7d34d5dd` — `Apache-2.0`, Copyright 2026 Joshua Warren, https://github.com/joshuaswarren/neuralsplice (clean-room architecture only; 0 lines copied)
- **juansebsol/re-pixel** — `MIT OR Apache-2.0`, `v0.4.0@a4ff16ad4267f2ca7a805530013e8f25a57077f8`, `main@f17d565da3aff6335e4f3974cc9883424659a4e5`, 0 lines copied, https://github.com/juansebsol/re-pixel
- **kajisho5/ffmpeg-skill** `v4.40.44@6e452fe4f3f1d15787a02c061e4a7736bf1fa2b6` — `MIT`, Copyright (c) 2026 kajisho5, https://github.com/kajisho5/ffmpeg-skill & Kajiyama (2026) VDC (`doi:10.5281/zenodo.23720216`; clean-room SPEC v2 & VDC ideas only; 0 lines copied)
- **Kilo-Org/kilocode** `v7.11.2@162fb5f87d7eae6a20ab92a45e65e8c0d4420633` — `MIT`, https://github.com/Kilo-Org/kilocode (ideas only; 0 lines copied; gateway/telemetry firewalled)
- **lymvista/DeskDive** — `MIT OR Apache-2.0`, ©2026 DeskDive contributors, `v0.4.1@b1b87d6e89bda2c56e8cc65ac1897bc49fd29f28`, https://github.com/lymvista/DeskDive
- **mankidev/antialgorithm** (`main@71e13cd50228f9191d941e969ed5cb4b3f952224`, `v1.1.0@8e00a8ef02820454e02553e4af3f2ab597122455`) — `MIT`, Copyright 2026 mankidev, https://github.com/mankidev/antialgorithm (clean-room ideas only; `cairosvg` `LGPL-3.0-or-later` firewalled; 0 lines copied)
- **Meissner, Kuboth & Meisner (2026)** *npj Comput. Mater.* 12, 298 (`doi:10.1038/s41524-026-02301-9`, `CC-BY-4.0`; Zenodo `10.5281/zenodo.18336672`, `MIT`; 0 lines copied; `transition-state-search/TSAgent` `NOASSERTION` strictly firewalled)
- **Meta Muse Code** `v1.4.13+` — black-box docs only (proprietary; 0 lines copied)
- **milenvk/agentic-eda** — `Apache-2.0`, `main@7ab1e8e7877e8693f2bb3c4730bed5e19e24a33e`, https://github.com/milenvk/agentic-eda
- **mukul975/cve-mcp-server** `v0.2.0@43c33955232306af792806ecee7beafdd1c8600e` — `Apache-2.0` LICENSE / `MIT` README badge drift firewalled (clean-room CVE/SSVC governor ideas only; 0 lines copied)
- **nextlevelbuilder/ui-ux-pro-max-skill** `v2.6.0` — `MIT`, https://github.com/nextlevelbuilder/ui-ux-pro-max-skill (ideas only; 0 lines copied)
- **nexu-io/open-design** `open-design-v0.27.4@ed27ee546ea8a3a99e8842dbf118c4ecce8073e1` — `Apache-2.0`, https://github.com/nexu-io/open-design (portable DESIGN.md ideas only; binaries/telemetry firewalled; 0 lines copied)
- **NVIDIA/NOCA** — `Apache-2.0`, `main@ccf20b80fa8633a611d3690a40a612aca763dc09`, `v0.0.1@9f8e5467dd15b950cb00017c225e88d0e4275787`, 0 lines copied, https://github.com/NVIDIA/NOCA
- **NVIDIA/skills** — `Apache-2.0` build mechanics, `9ff0dca919ab638204b82ecafdfb011d075d10e5`, 0 CC-BY-4.0 prose lines copied
- **NVIDIA/SkillSpector** — `Apache-2.0`, `507556b02a3025923859f9e6bc3b539d46ef8c4e`, 0 lines copied
- **obra/superpowers** — `MIT`, https://github.com/obra/superpowers (ideas only; no version-ping telemetry; 0 lines copied)
- **omkar87796-sudo/forge-cli** `main@75a519eda807d1be667f69fc0ca8b9561c1bdcf3` — `MIT`, https://github.com/omkar87796-sudo/forge-cli (clean-room shadow-undo, plan/headless guard, swarm & checkpoint ideas only; 0 lines copied)
- **onlook-dev/onlook** `v2.0.2@7b17f48c59adb7ac4ec30a6982e4971f22846c2b` — `Apache-2.0`, https://github.com/onlook-dev/onlook (ideas only; 0 lines copied)
- **openai/mcpfs** — `Apache-2.0`, `main@48b359f59fb58b7d679594d42dadaa205fd2e62c`, https://github.com/openai/mcpfs (clean-room FUSE-free projection & encoding invariants only; 0 lines copied)
- **Panniantong/Agent-Reach** (`v1.6.3@aa2aaa64a20200087d14527c0c9c08c230847227`) — `MIT`, https://github.com/Panniantong/Agent-Reach (clean-room tiered channel-probe doctor ideas only; impersonators/remote MCP/cookie theft firewalled; 0 lines copied)
- **pierridotite/explore-compile-replay** — `Apache-2.0`, ©2026 Pierre Raffalli, `v0.1.0@f7a7799f29745d7f44a4ba32f8430c12dd7b7d77`, Zenodo `10.5281/zenodo.24565285` / `10.5281/zenodo.24565053`, https://github.com/pierridotite/explore-compile-replay
- **pierridotite/mobile-agent-testers** — `MIT`, ©2026 Pierre Raffalli, `v0.2+@5d074950fee0af87d59f8dab672f743bbe536191`, https://github.com/pierridotite/mobile-agent-testers
- **pierridotite/web-agent-testers** — `MIT`, ©2026 Pierre Raffalli, `v0.2.0@af8259752a2d8677729275ee9f6a389a05f626a5`, https://github.com/pierridotite/web-agent-testers
- **ReadKnit** (`ReadKnit/chrome-extension` `v0.0.3@f9e550a1d9d674d86a8d02b64aa65d9fcfffce14`; `ReadKnit/rknit` `rknit`, `rknit-api`, `rknit-core`, `rknit-plugins`, `rknit-sources` `v0.0.7@c347714dbec67f0b1f87131f285ec1afa63afaa8`) — `MIT`, 0 lines copied
- **RikkaApps/Shizuku** — `Apache-2.0`, https://github.com/RikkaApps/Shizuku. No APK is bundled. A referenced release must use that official URL and a SHA-256 pin.
- **RinDig/icm-architect** (`8bc2f5610d3843b3ffa31a142effe6b6337fef3c`, `MIT`) & **RinDig/Interpretable-Context-Methodology** (`02ba5d85c7871b75c7c702a2d8da6524723d53d4`, `MIT`; arXiv:2603.16021v2) — Wave ICM (`ICM-CE-E1`, 2026-12-25, clean-room stdlib hardening; 0 lines copied)
- **scip-code/scip** — `Apache-2.0`, https://github.com/scip-code/scip
- **Shizuku-API** — `MIT`, https://github.com/RikkaApps/Shizuku-API. No library is bundled.
- **stablyai/orca** `v1.4.321@b089d42b4c9d304c275ac8aad0e9aeeb91b24f15` — `MIT`, Lovecast Inc., https://github.com/stablyai/orca (ideas only; relay/telemetry firewalled; 0 lines copied)
- **SteelmanLabs/Dexter-1-0.8B** — `Apache-2.0`, https://huggingface.co/SteelmanLabs/Dexter-1-0.8B
- **storytold/filmcraft** — `v0.21.1` study pin; **openfilm/openfilm** `v0.5.8@8c509d6441ac461ea37a049705600dd2296e7309`; **heygen-com/hyperframes** `v0.10.52`; **AcademySoftwareFoundation/OpenTimelineIO** `v0.18.1@94e1ad6c9b3c550b7ef06d999166c99b4be3025a`; 0 lines copied
- **The-PR-Agent/pr-agent** `v0.51.0@e34269a5faca6de7c5ef29b0a8eee417ee3019d0` — `MIT`, https://github.com/The-PR-Agent/pr-agent (2-pass self-reflection & hunk priority ideas only; 0 lines copied)
- **UnderSpecBench** — `arXiv:2607.02294v1`, https://arxiv.org/abs/2607.02294v1
- **usestrix/strix** `v1.8.1@0ac7e0ee646a00a29edbd771ef265141e39dc207` — `Apache-2.0`, https://github.com/usestrix/strix (PoC receipt & 5-day cooldown ideas only; cloud/root container firewalled; 0 lines copied)
- **vercel-labs/skills** `v1.12.2@248fea646fa7fdc2ebee05b7c083550047bc884b` (`main@cf40f6eb937e8ec9212250622e95d59b276f6802`) & **vercel-labs/agent-skills** (`main@18e8440f8e9eebe072fe1617bf19af957e942a97`) — `MIT`, ©2026 Vercel, Inc., https://github.com/vercel-labs/skills (clean-room skills-lock.json v2 test-vector & discovery/0.2.0 interop; 0 lines copied; skills.sh telemetry firewalled)
- **wyzowl/sfx-kit** `v1.0.0@71815349a59fd9aa157fd61fedb2ae8482c96f39` (`CC0-1.0`, 0 lines copied, 0 WAV binaries bundled; perceptual sync-point & voiceover-pocket metadata conventions only).
- **Zen-Labs-Corp/hatamoto** `v1.5.9@fec6fdf0bc373d9ea3eef5359c4df920cadf7d6c` — `Apache-2.0`, https://github.com/Zen-Labs-Corp/hatamoto (ideas only; 0 lines copied)
- Firewall entries (not bundled/adopted): `mcp-for-blender` (`GPL-3.0`, CVE-2026-10688, RED), `GSAP` `3.15.1` (Webflow Standard License, AMBER/RED), `remotion` `v4.0.551` (`<= 3` employees free tier, AMBER), `lottie-web` `v5.13.0` (`MIT`, require `runExpressions: false`).
