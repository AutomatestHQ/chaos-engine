# Settings reference

Generated from the installer catalog and `runtime/env_registry.json`. Version 2.20270101.9.
Do not edit this page by hand. Run `python3 scripts/docs/gen_reference.py`.

## Opt-in and opt-out switches

Bool catalog rows and env rows marked opt-in or opt-out. `opt-out` means the default is on.

| Name | Opt | Default | Flag | Env | Effect | Source |
| --- | --- | --- | --- | --- | --- | --- |
| `network.offline` | opt-in | `false` | --offline | `CHAOS_ENGINE_OFFLINE` | Use only the cache or --from-bundle. Also CHAOS_ENGINE_OFFLINE. | [owner](../../harness/runtime/install_options.py#L164) |
| `network.use_gh_token` | opt-out | `true` |  | `CHAOS_ENGINE_GH_AUTH` | Read gh auth token for downloads. CHAOS_ENGINE_GH_AUTH=0 turns it off. | [owner](../../harness/runtime/install_options.py#L207) |
| `install.optimize` | opt-out | `true` | --no-optimize |  | Run Optimize after activate. --no-optimize turns it off. | [owner](../../harness/runtime/install_options.py#L235) |
| `install.migrate_to_user` | opt-in | `false` | --migrate-to-user | `CHAOS_ENGINE_MIGRATE_TO_USER` | Move an existing project install to user scope. Also CHAOS_ENGINE_MIGRATE_TO_USER=1. | [owner](../../harness/runtime/install_options.py#L248) |
| `install.build_dsl` | opt-in | `false` | --build-dsl, --init-dsl | `CHAOS_ENGINE_BUILD_DSL` | Initialize/build ChaosBrain Product & Business DSL layer after verify. Also CHAOS_ENGINE_BUILD_DSL=1. | [owner](../../harness/runtime/install_options.py#L264) |
| `hosts.infer` | opt-out | `true` | --no-infer-hosts | `CHAOS_ENGINE_INFER_HOSTS` | Infer the host from the environment. --no-infer-hosts turns it off. | [owner](../../harness/runtime/install_options.py#L358) |
| `hosts.grok.lean_skills` | opt-in | `false` | --lean-grok-skills | `CHAOS_ENGINE_LEAN_GROK_SKILLS` | Disable Grok bundled game-* and imagine skills. Also CHAOS_ENGINE_LEAN_GROK_SKILLS=1. | [owner](../../harness/runtime/install_options.py#L387) |
| `hosts.register_plugins` | opt-out | `true` | --no-register-plugins | `CHAOS_ENGINE_REGISTER_PLUGINS` | Register Codex and Claude plugins. --no-register-plugins turns it off. | [owner](../../harness/runtime/install_options.py#L402) |
| `components.memory` | opt-out | `true` | --without-memory, --with-memory |  | Set false to disable default-on memory. --without-memory / --with-memory. | [owner](../../harness/runtime/install_options.py#L27) |
| `components.mempalace` | opt-out | `true` | --without-mempalace, --with-mempalace |  | Set false to disable default-on mempalace. --without-mempalace / --with-mempalace. | [owner](../../harness/runtime/install_options.py#L28) |
| `components.graphify` | opt-out | `true` | --without-graphify, --with-graphify |  | Set false to disable default-on graphify. --without-graphify / --with-graphify. | [owner](../../harness/runtime/install_options.py#L29) |
| `components.ponytail` | opt-out | `true` | --without-ponytail, --with-ponytail |  | Set false to disable default-on ponytail. --without-ponytail / --with-ponytail. | [owner](../../harness/runtime/install_options.py#L30) |
| `components.caveman` | opt-out | `true` | --without-caveman, --with-caveman |  | Set false to disable default-on caveman. --without-caveman / --with-caveman. | [owner](../../harness/runtime/install_options.py#L31) |
| `components.icm-architect` | opt-out | `true` | --without-icm-architect, --with-icm-architect |  | Set false to disable default-on icm-architect. --without-icm-architect / --with-icm-architect. | [owner](../../harness/runtime/install_options.py#L32) |
| `addons.auto_detect` | opt-out | `true` | --no-auto-addons | `CHAOS_ENGINE_NO_AUTO_ADDONS` | Detect a project pack. --no-auto-addons turns it off. | [owner](../../harness/runtime/install_options.py#L431) |
| `packs.post_install` | opt-out | `true` | --skip-pack-post-install | `CHAOS_ENGINE_PACK_POST_INSTALL` | Run the project pack postInstall. --skip-pack-post-install turns it off. | [owner](../../harness/runtime/install_options.py#L459) |
| `mcp.publish` | opt-in | `false` | --with-mcp, --without-mcp | `CHAOS_ENGINE_WITH_MCP` | Publish CLI-equivalent MCP servers. Also CHAOS_ENGINE_WITH_MCP. | [owner](../../harness/runtime/install_options.py#L474) |
| `mcp.maven_tools.enabled` | opt-in | `false` | --with-maven-tools | `CHAOS_ENGINE_WITH_MAVEN_TOOLS` | Install Maven Tools MCP. Also CHAOS_ENGINE_WITH_MAVEN_TOOLS. | [owner](../../harness/runtime/install_options.py#L506) |
| `provision.tools` | opt-out | `true` | --skip-tools | `CHAOS_ENGINE_SKIP_TOOLS` | Provision uv, Python, Node, and the stores. --skip-tools turns it off. | [owner](../../harness/runtime/install_options.py#L535) |
| `paths.modify_user_path` | opt-out | `true` | --no-modify-path | `CHAOS_ENGINE_MODIFY_PATH` | Change the user PATH on Windows. --no-modify-path turns it off. | [owner](../../harness/runtime/install_options.py#L566) |
| `git_hooks.secret_guard` | opt-out | `true` | --no-secret-guard | `CHAOS_ENGINE_SECRET_GUARD` | Wire the secret guard into git hooks. --no-secret-guard turns it off. | [owner](../../harness/runtime/install_options.py#L658) |
| `self_heal.auto` | opt-out | `true` | --no-auto-self-heal | `CHAOS_ENGINE_AUTO_SELF_HEAL` | Auto self-heal projects (#1488). --no-auto-self-heal disables. | [owner](../../harness/runtime/install_options.py#L673) |
| `stores.schedule` | opt-out | `true` | --no-store-schedule | `CHAOS_ENGINE_STORE_SCHEDULE` | Install the daily store-refresh timer. --no-store-schedule turns it off. | [owner](../../harness/runtime/install_options.py#L710) |
| `stores.refresh_on_session` | opt-out | `true` |  | `CHAOS_ENGINE_STORE_REFRESH` | Refresh a stale store when a session starts. CHAOS_ENGINE_STORE_REFRESH=0 turns it off. | [owner](../../harness/runtime/install_options.py#L736) |
| `ui.interactive` | opt-in | `false` | --interactive |  | Ask before each install operation. | [owner](../../harness/runtime/install_options.py#L812) |
| `ui.ascii` | opt-in | `false` | --ascii | `CHAOS_ENGINE_ASCII` | Force ASCII glyphs. Also CHAOS_ENGINE_ASCII=1. | [owner](../../harness/runtime/install_options.py#L855) |
| `overlay.commit` | opt-in | `false` |  |  | Commit the user overlay. Default false gitignores it. | [owner](../../harness/runtime/install_options.py#L879) |
| `overlay.vault_mode` | opt-out | `true` |  |  | Enable Obsidian-compatible raw/ + wiki/ knowledge vault and immutability guardrails (#635). | [owner](../../harness/runtime/install_options.py#L888) |
| `plan.sticky_comment` | opt-in | `false` |  |  | Mirror tool.py plan into one GitHub comment. Off unless the owner sets this. | [owner](../../harness/runtime/install_options.py#L906) |
| `plan.sticky_checklist` | opt-out | `true` |  | `CHAOS_ENGINE_STICKY_CHECKLIST` | Write the live checklist projection. On unless CHAOS_ENGINE_STICKY_CHECKLIST=0. | [owner](../../harness/runtime/install_options.py#L916) |
| `plan.auto_pane` | opt-out | `true` |  | `CHAOS_ENGINE_PLAN_AUTO_PANE` | Open a plan watch pane in tmux, zellij, or Windows Terminal. CHAOS_ENGINE_PLAN_AUTO_PANE=0 disables it. | [owner](../../harness/runtime/install_options.py#L928) |
| `dry_run` | opt-in | `false` | -n, --dry-run |  | Print the plan and write nothing. | [owner](../../harness/runtime/install_options.py#L952) |
| `yes` | opt-in | `false` | --yes, --no-input |  | Do not prompt. CI=1 and a non-interactive stdin imply this. | [owner](../../harness/runtime/install_options.py#L953) |
| `json` | opt-in | `false` | --json |  | One JSON document on stdout. | [owner](../../harness/runtime/install_options.py#L954) |
| `if_changed` | opt-in | `false` | --if-changed |  | No-op when the installed overlay already matches the source. | [owner](../../harness/runtime/install_options.py#L955) |
| `force` | opt-in | `false` | --force |  | Replace edited CE-owned files without copying them. This is not --mode replace. | [owner](../../harness/runtime/install_options.py#L956) |
| `include_local` | opt-in | `false` | --include-local |  | With --mode replace, also remove personal *.local files. | [owner](../../harness/runtime/install_options.py#L957) |
| `allow_dirty` | opt-in | `false` | --allow-dirty |  | With --mode replace, allow uncommitted changes to instruction files. | [owner](../../harness/runtime/install_options.py#L958) |
| `force_replace_source_tree` | opt-in | `false` | --force-replace-source-tree |  | Allow --mode replace in the ChaosEngine or SHAFT_ENGINE source tree. | [owner](../../harness/runtime/install_options.py#L959) |
| `no_user_hooks` | opt-in | `false` | --no-user-hooks |  | Install user-level instructions and the skill, but no guard hooks. | [owner](../../harness/runtime/install_options.py#L960) |
| `hooks.disable_requires_owner_code` | opt-in | `false` |  | `CHAOS_ENGINE_HOOKS_DISABLE_OWNER_CODE` | Require owner confirmation code before `hooks disable` runs. | [owner](../../harness/runtime/install_options.py#L964) |
| `CE_ALLOW_BOX_LOCAL_AGENCY` | opt-in | `unset` |  | `CE_ALLOW_BOX_LOCAL_AGENCY` | Set to 1 to allow the local-agency box path. | [owner](../../harness/skills/local-agency/scripts/require_host_freetoken.py#L15) |
| `CE_DESKTOP_LOCK` | opt-in | `unset` |  | `CE_DESKTOP_LOCK` | Optional flock file path serializing headed terminal attach and tmux brief paste across parallel sessions (#1349). | [owner](../../scripts/agents/launch_headed_session.sh#L36) |
| `CE_EVAL_SAFE_MODE` | opt-in | `unset` |  | `CE_EVAL_SAFE_MODE` | Set to 1 to block inline eval code and oversized derivedMetrics in eval YAML. | [owner](../../evals/eval_loader.py#L8) |
| `CE_HOOKS_DISABLED` | opt-out | `unset` |  | `CE_HOOKS_DISABLED` | Disable ChaosEngine hook execution across Python and Node launchers when set to a truthy value. | [owner](../../harness/hooks/launch.py#L874) |
| `CE_HOOK_DAEMON` | opt-in | `unset` |  | `CE_HOOK_DAEMON` | Set to 1 to answer hook payloads from the session worker. | [owner](../../harness/hooks/hook_daemon.py#L1) |
| `CHAOSHUB_ALLOW_LOOPBACK_HTTP` | opt-in | `0` |  | `CHAOSHUB_ALLOW_LOOPBACK_HTTP` | When 1, allow plain http:// CHAOSHUB_URL only for loopback hosts (127.0.0.1, localhost, ::1). | [owner](../../harness/runtime/chaoshub_sync.py#L14) |
| `CHAOSHUB_RECORD_MODEL_ID` | opt-in | `0` |  | `CHAOSHUB_RECORD_MODEL_ID` | When 1, allow session_token_usage to store and export truncated model_id fields. | [owner](../../harness/runtime/session_token_usage.py#L20) |
| `CHAOSHUB_URL` | opt-in | `unset` |  | `CHAOSHUB_URL` | Base URL enabling opt-in detached ChaosHub FinOps ledger sync. | [owner](../../harness/runtime/chaoshub_sync.py#L14) |
| `CHAOS_ALLOW_MAIN_PUSH` | opt-in | `unset` |  | `CHAOS_ALLOW_MAIN_PUSH` | Allows a direct push to main or master while secret scanning still runs. | [owner](../../harness/runtime/secret_guard.py#L13) |
| `CHAOS_ENGINE_ALLOW_DOWNGRADE` | opt-in | `0` |  | `CHAOS_ENGINE_ALLOW_DOWNGRADE` | Allow installing an older ChaosEngine version over a newer installed version. | [owner](../../installer/bootstrap_parts/05.py#L841) |
| `CHAOS_ENGINE_ALLOW_MISSING_EVAL` | opt-out | `unset` |  | `CHAOS_ENGINE_ALLOW_MISSING_EVAL` | Set to 1 to skip the eval-parity check. | [owner](../../harness/runtime/silent_verify.py#L108) |
| `CHAOS_ENGINE_ALLOW_NON_PROJECT` | opt-in | `0` |  | `CHAOS_ENGINE_ALLOW_NON_PROJECT` | Allow project-scoped installs in directories without git or project markers. | [owner](../../installer/bootstrap_parts/05.py#L840) |
| `CHAOS_ENGINE_BUILD_DSL` | opt-in | `0` |  | `CHAOS_ENGINE_BUILD_DSL` | Build ChaosBrain Product & Business DSL after verify. | [owner](../../installer/bootstrap_parts/06.py#L563) |
| `CHAOS_ENGINE_COMPACT_REACK` | opt-in | `0` |  | `CHAOS_ENGINE_COMPACT_REACK` | Set to 1 to reset entrypoint ack on duplicate SessionStart (compaction). | [owner](../../harness/hooks/lifecycle.py#L811) |
| `CHAOS_ENGINE_DRAFT_SKILL_PRS` | opt-in | `unset` |  | `CHAOS_ENGINE_DRAFT_SKILL_PRS` | Set to 1, with the CLI opt-in, to allow a draft skill pull request. | [owner](../../harness/runtime/draft_skill_pr.py#L7) |
| `CHAOS_ENGINE_ENFORCE_PLAN_APPROVAL` | opt-in | `0` |  | `CHAOS_ENGINE_ENFORCE_PLAN_APPROVAL` | When 1, true, yes, or on, a stateful write is denied until the current plan revision is approved with a one-use owner code. Default stays off. | [owner](../../harness/runtime/plan_gate.py#L19) |
| `CHAOS_ENGINE_ENFORCE_RESEARCH_RECEIPT` | opt-in | `unset` |  | `CHAOS_ENGINE_ENFORCE_RESEARCH_RECEIPT` | Set to a truthy value to require a research receipt before mutation. | [owner](../../harness/hooks/guard_parts/02.py#L1825) |
| `CHAOS_ENGINE_EXECUTION_MODE` | opt-in | `single` |  | `CHAOS_ENGINE_EXECUTION_MODE` | Delivery mode: single (default) or orchestrated (receipt required). | [owner](../../harness/hooks/delegation_gate_parts/01.py#L427) |
| `CHAOS_ENGINE_FORCE_PATH_DIRS` | opt-in | `unset` |  | `CHAOS_ENGINE_FORCE_PATH_DIRS` | Set to 1 to treat the Homebrew and ~/.local/bin directories as present for the macOS PATH prepend. | [owner](../../harness/hooks/launch.js#L246) |
| `CHAOS_ENGINE_FORCE_TTY` | opt-in | `unset` |  | `CHAOS_ENGINE_FORCE_TTY` | When 1, treats stdout/stderr as a TrueColor TTY for Tier-4 Caliber v2.0 rendering even when stdin is piped. | [owner](../../harness/runtime/ce_ui.py#L642) |
| `CHAOS_ENGINE_GRAPHIFY_NO_CLUSTER` | opt-in | `unset` |  | `CHAOS_ENGINE_GRAPHIFY_NO_CLUSTER` | Set to 1 to extract Graphify without clustering. | [owner](../../harness/runtime/stores_parts/01.py#L520) |
| `CHAOS_ENGINE_HOOKS` | opt-out | `unset` |  | `CHAOS_ENGINE_HOOKS` | Set to off to disable all ChaosEngine user-layer hooks immediately. | [owner](../../harness/hooks/launch.js#L398) |
| `CHAOS_ENGINE_HOOKS_DISABLE_OWNER_CODE` | opt-in | `0` |  | `CHAOS_ENGINE_HOOKS_DISABLE_OWNER_CODE` | Require owner confirmation token before `tool.py hooks disable` runs. | [owner](../../harness/runtime/hooks_cli.py#L79) |
| `CHAOS_ENGINE_KEEP_BACKUP` | opt-in | `0` |  | `CHAOS_ENGINE_KEEP_BACKUP` | Preserve the scoped pre-install backup directory after a successful install. | [owner](../../installer/bootstrap_parts/05.py#L758) |
| `CHAOS_ENGINE_LEARNING_PREAUTHORIZED` | opt-in | `unset` |  | `CHAOS_ENGINE_LEARNING_PREAUTHORIZED` | Set to 1 to allow a Learning Session to file issues. | [owner](../../harness/hooks/session_scratch.py#L531) |
| `CHAOS_ENGINE_MEMORY` | opt-out | `unset` |  | `CHAOS_ENGINE_MEMORY` | Override or disable configured memory store pointer during offline retrieval (#700). | [owner](../../harness/runtime/retrieve_parts/00.py#L774) |
| `CHAOS_ENGINE_MEMPALACE_MINE_CODE` | opt-in | `unset` |  | `CHAOS_ENGINE_MEMPALACE_MINE_CODE` | Set to 0 to keep raw source out of MemPalace. | [owner](../../harness/runtime/corpus_split.py#L27) |
| `CHAOS_ENGINE_OPENCODE_WINDOWS_MIRROR` | opt-in | `unset` |  | `CHAOS_ENGINE_OPENCODE_WINDOWS_MIRROR` | Set to 1 to force OpenCode `.opencode/skills/` mirror on non-Windows hosts (#893). | [owner](../../harness/runtime/user_layer.py#L1455) |
| `CHAOS_ENGINE_ORG_HUB` | opt-out | `unset` |  | `CHAOS_ENGINE_ORG_HUB` | Set to off to disable organization lessons hub sync and proposals. | [owner](../../harness/runtime/org_lessons_parts/constants.py#L44) |
| `CHAOS_ENGINE_OVERWRITE_EDITS` | opt-in | `0` |  | `CHAOS_ENGINE_OVERWRITE_EDITS` | Overwrite user edits on ChaosEngine-owned files during upgrade instead of preserving them. | [owner](../../installer/bootstrap_parts/05.py#L842) |
| `CHAOS_ENGINE_PLAYWRIGHT_AUTO_TOOLS` | opt-out | `1` |  | `CHAOS_ENGINE_PLAYWRIGHT_AUTO_TOOLS` | Set to 0 to disable automatic Playwright pack detection and mcp-to-cli provisioning. | [owner](../../harness/packs/playwright/detect.py#L157) |
| `CHAOS_ENGINE_REVIEW_CAP_LIFT` | opt-in | `unset` |  | `CHAOS_ENGINE_REVIEW_CAP_LIFT` | Owner lift of the two-review cap. | [owner](../../harness/hooks/delegation_gate_parts/00.py#L93) |
| `CHAOS_ENGINE_SHAFT_FORCE` | opt-in | `unset` |  | `CHAOS_ENGINE_SHAFT_FORCE` | When 1, bypass the O(1) per-project SHAFT provisioning sentinel and re-verify toolchain installation. | [owner](../../harness/packs/shaft/provision.py#L172) |
| `CHAOS_ENGINE_SIGNIFICANCE_CAPTURE` | opt-in | `unset` |  | `CHAOS_ENGINE_SIGNIFICANCE_CAPTURE` | Set to 1 to capture significance. | [owner](../../harness/runtime/significance.py#L203) |
| `CHAOS_ENGINE_SKIP_CHAOSBRAIN_HEAL` | opt-out | `unset` |  | `CHAOS_ENGINE_SKIP_CHAOSBRAIN_HEAL` | Set to 1 to skip first-prompt ChaosBrain 4-pillar self-heal in entry_gate (#892). | [owner](../../harness/hooks/entry_gate.py#L355) |
| `CHAOS_ENGINE_SKIP_UPDATE_CHECK` | opt-out | `unset` |  | `CHAOS_ENGINE_SKIP_UPDATE_CHECK` | Set to 1 to skip unpinned live SessionStart release update checks (used by isolated test workers). | [owner](../../harness/hooks/lifecycle.py#L573) |
| `CHAOS_ENGINE_SKIP_WORKER_ENTRY` | opt-in | `unset` |  | `CHAOS_ENGINE_SKIP_WORKER_ENTRY` | Set to 1 to skip the compact worker entry. | [owner](../../harness/hooks/delegation_gate_parts/02.py#L1102) |
| `CHAOS_ENGINE_SPAWN_GATE_DOCKER` | opt-out | `1` |  | `CHAOS_ENGINE_SPAWN_GATE_DOCKER` | Set to 0 to skip non-blocking Docker BuildKit reclaimable cache probe in tool.py spawn-gate (#1439). | [owner](../../harness/runtime/spawn_gate.py#L68) |
| `CHAOS_ENGINE_TRACE` | opt-in | `off` |  | `CHAOS_ENGINE_TRACE` | Opt-in local session trace. Unset, empty, or any value other than 1, true, yes, or on leaves recording off. The recorder fails open. | [owner](../../harness/runtime/trace_recorder.py#L3) |
| `CHAOS_ENGINE_WITHOUT` | opt-out | `unset` |  | `CHAOS_ENGINE_WITHOUT` | Comma-separated component names to turn off. | [owner](../../harness/runtime/install_config.py#L346) |
| `CHAOS_RADIO_SILENCE` | opt-in | `unset` |  | `CHAOS_RADIO_SILENCE` | Blocks owner-visible status when set to 1, true, or full. | [owner](../../harness/runtime/radio_silence.py#L5) |
| `CHAOS_UNATTENDED` | opt-in | `0` |  | `CHAOS_UNATTENDED` | When 1, expire AG-UI HITL approval prompts immediately instead of waiting interactive_ttl. | [owner](../../harness/runtime/agui_stream.py#L262) |

## Installer options

| Key | Type | Default | Allowed values | Levels | Flag | Env | Effect | Source |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `source.repository` | str | `AutomatestHQ/chaos-engine` |  | UP |  | CHAOS_ENGINE_REPOSITORY | GitHub repository owner/name. Also CHAOS_ENGINE_REPOSITORY. | [owner](../../harness/runtime/install_options.py#L113) |
| `source.ref` | str | `main` |  | UP | --branch | CHAOS_ENGINE_BRANCH | Git ref to install. Also CHAOS_ENGINE_BRANCH. | [owner](../../harness/runtime/install_options.py#L124) |
| `source.version` | str | `latest` |  | UP | --version | CHAOS_ENGINE_VERSION | Release 2.YYYYMMDD.N (legacy 0.4.YYYYMMDD.N) or a 40-hex commit. Also CHAOS_ENGINE_VERSION. | [owner](../../harness/runtime/install_options.py#L137) |
| `source.channel` | choice | `main` | main, release | UP | --channel | CHAOS_ENGINE_CHANNEL | Update channel: main or release. | [owner](../../harness/runtime/install_options.py#L150) |
| `network.offline` | bool | `false` |  | UL | --offline | CHAOS_ENGINE_OFFLINE | Use only the cache or --from-bundle. Also CHAOS_ENGINE_OFFLINE. | [owner](../../harness/runtime/install_options.py#L164) |
| `network.bundle` | path | `` |  | UL | --from-bundle | CHAOS_ENGINE_FROM_BUNDLE | Offline bundle zip. Also CHAOS_ENGINE_FROM_BUNDLE. | [owner](../../harness/runtime/install_options.py#L179) |
| `network.ca_bundle` | path | `` |  | UL | --ca-bundle | CHAOS_ENGINE_CA_BUNDLE | PEM bundle for TLS interception. Also CHAOS_ENGINE_CA_BUNDLE. Exported as SSL_CERT_FILE. | [owner](../../harness/runtime/install_options.py#L193) |
| `network.use_gh_token` | bool | `true` |  | U |  | CHAOS_ENGINE_GH_AUTH | Read gh auth token for downloads. CHAOS_ENGINE_GH_AUTH=0 turns it off. | [owner](../../harness/runtime/install_options.py#L207) |
| `install.scope` | choice | `user` | project, user, both | U | --scope | CHAOS_ENGINE_SCOPE | Where to install. user: every folder on this machine (default). project: this folder, shared through git. both: project and user. | [owner](../../harness/runtime/install_options.py#L218) |
| `install.optimize` | bool | `true` |  | U | --no-optimize |  | Run Optimize after activate. --no-optimize turns it off. | [owner](../../harness/runtime/install_options.py#L235) |
| `install.migrate_to_user` | bool | `false` |  |  | --migrate-to-user | CHAOS_ENGINE_MIGRATE_TO_USER | Move an existing project install to user scope. Also CHAOS_ENGINE_MIGRATE_TO_USER=1. | [owner](../../harness/runtime/install_options.py#L248) |
| `install.build_dsl` | bool | `false` |  | UP | --build-dsl, --init-dsl | CHAOS_ENGINE_BUILD_DSL | Initialize/build ChaosBrain Product & Business DSL layer after verify. Also CHAOS_ENGINE_BUILD_DSL=1. | [owner](../../harness/runtime/install_options.py#L264) |
| `install.distribution` | str | `portable` |  | P | --distribution | CHAOS_ENGINE_DISTRIBUTION | Distribution id. Also CHAOS_ENGINE_DISTRIBUTION. | [owner](../../harness/runtime/install_options.py#L280) |
| `install.git_visibility` | choice | `tracked` | tracked, excluded | UL | --consumer, --tracked | CHAOS_ENGINE_CONSUMER | tracked, or excluded (consumer mode, CHAOS_ENGINE_CONSUMER=1). | [owner](../../harness/runtime/install_options.py#L293) |
| `instructions.mode` | choice | `merge` | merge, replace | UPL | --mode | CHAOS_ENGINE_MODE | How to treat existing agent instructions. merge (default): keep them and make ChaosEngine the primary driver. replace: back up, then delete them and install ChaosEngine's set (needs --yes when not interactive). | [owner](../../harness/runtime/install_options.py#L311) |
| `instructions.placement` | choice | `top` | top, bottom | P | --instructions-placement | CHAOS_ENGINE_INSTRUCTIONS_PLACEMENT | Where the instruction block sits. Also CHAOS_ENGINE_INSTRUCTIONS_PLACEMENT. | [owner](../../harness/runtime/install_options.py#L329) |
| `hosts.enabled` | list | `[]` | claude, codex, grok, gemini, copilot, opencode, cursor, antigravity, grok-bot, openbot | UPL | --hosts | CHAOS_ENGINE_HOST | Client ids to complete (comma-separated). Empty infers. Also CHAOS_ENGINE_HOST. | [owner](../../harness/runtime/install_options.py#L343) |
| `hosts.infer` | bool | `true` |  | UP | --no-infer-hosts | CHAOS_ENGINE_INFER_HOSTS | Infer the host from the environment. --no-infer-hosts turns it off. | [owner](../../harness/runtime/install_options.py#L358) |
| `hosts.portable_files` | choice | `all` | all, enabled | P | --portable-hosts | CHAOS_ENGINE_PORTABLE_HOSTS | Write portable files for all hosts, or only enabled ones. | [owner](../../harness/runtime/install_options.py#L373) |
| `hosts.grok.lean_skills` | bool | `false` |  | U | --lean-grok-skills | CHAOS_ENGINE_LEAN_GROK_SKILLS | Disable Grok bundled game-* and imagine skills. Also CHAOS_ENGINE_LEAN_GROK_SKILLS=1. | [owner](../../harness/runtime/install_options.py#L387) |
| `hosts.register_plugins` | bool | `true` |  | UL | --no-register-plugins | CHAOS_ENGINE_REGISTER_PLUGINS | Register Codex and Claude plugins. --no-register-plugins turns it off. | [owner](../../harness/runtime/install_options.py#L402) |
| `components.memory` | bool | `true` |  | UPL | --without-memory, --with-memory |  | Set false to disable default-on memory. --without-memory / --with-memory. | [owner](../../harness/runtime/install_options.py#L27) |
| `components.mempalace` | bool | `true` |  | UPL | --without-mempalace, --with-mempalace |  | Set false to disable default-on mempalace. --without-mempalace / --with-mempalace. | [owner](../../harness/runtime/install_options.py#L28) |
| `components.graphify` | bool | `true` |  | UPL | --without-graphify, --with-graphify |  | Set false to disable default-on graphify. --without-graphify / --with-graphify. | [owner](../../harness/runtime/install_options.py#L29) |
| `components.ponytail` | bool | `true` |  | UPL | --without-ponytail, --with-ponytail |  | Set false to disable default-on ponytail. --without-ponytail / --with-ponytail. | [owner](../../harness/runtime/install_options.py#L30) |
| `components.caveman` | bool | `true` |  | UPL | --without-caveman, --with-caveman |  | Set false to disable default-on caveman. --without-caveman / --with-caveman. | [owner](../../harness/runtime/install_options.py#L31) |
| `components.icm-architect` | bool | `true` |  | UPL | --without-icm-architect, --with-icm-architect |  | Set false to disable default-on icm-architect. --without-icm-architect / --with-icm-architect. | [owner](../../harness/runtime/install_options.py#L32) |
| `addons.enabled` | list | `[]` | design-skills, course-studio, artcraft-suite, chaos-control, job-search, owned-channel-comms, secure-by-design, shaft-engine-users, shaft-core-developers | UPL |  | CHAOS_ENGINE_ADDONS | Optional add-on ids. Lists merge across levels. Also CHAOS_ENGINE_ADDONS. | [owner](../../harness/runtime/install_options.py#L418) |
| `addons.auto_detect` | bool | `true` |  | P | --no-auto-addons | CHAOS_ENGINE_NO_AUTO_ADDONS | Detect a project pack. --no-auto-addons turns it off. | [owner](../../harness/runtime/install_options.py#L431) |
| `packs.shaft_skills_version` | str | `auto` |  | P | --shaft-skills-version | CHAOS_ENGINE_SHAFT_SKILLS_VERSION | SHAFT skills tag. Also CHAOS_ENGINE_SHAFT_SKILLS_VERSION. | [owner](../../harness/runtime/install_options.py#L446) |
| `packs.post_install` | bool | `true` |  | PL | --skip-pack-post-install | CHAOS_ENGINE_PACK_POST_INSTALL | Run the project pack postInstall. --skip-pack-post-install turns it off. | [owner](../../harness/runtime/install_options.py#L459) |
| `mcp.publish` | bool | `false` |  | UPL | --with-mcp, --without-mcp | CHAOS_ENGINE_WITH_MCP | Publish CLI-equivalent MCP servers. Also CHAOS_ENGINE_WITH_MCP. | [owner](../../harness/runtime/install_options.py#L474) |
| `mcp.servers` | list | `[]` | chaosengine-memory, chaosengine-mempalace, context7, chrome-devtools-mcp | UPL | --mcp-servers | CHAOS_ENGINE_MCP_SERVERS | MCP server ids when publish is on. Also CHAOS_ENGINE_MCP_SERVERS. | [owner](../../harness/runtime/install_options.py#L491) |
| `mcp.maven_tools.enabled` | bool | `false` |  | PL | --with-maven-tools | CHAOS_ENGINE_WITH_MAVEN_TOOLS | Install Maven Tools MCP. Also CHAOS_ENGINE_WITH_MAVEN_TOOLS. | [owner](../../harness/runtime/install_options.py#L506) |
| `mcp.maven_tools.mode` | choice | `native` | native, docker | UL | --maven-tools-mode | CHAOS_ENGINE_MAVEN_TOOLS_MODE | Maven Tools runtime. Also CHAOS_ENGINE_MAVEN_TOOLS_MODE. | [owner](../../harness/runtime/install_options.py#L521) |
| `provision.tools` | bool | `true` |  | UL | --skip-tools | CHAOS_ENGINE_SKIP_TOOLS | Provision uv, Python, Node, and the stores. --skip-tools turns it off. | [owner](../../harness/runtime/install_options.py#L535) |
| `provision.prerequisites` | choice | `auto` | auto, report, skip, provision | UL | --skip-prerequisites | CHAOS_ENGINE_PREREQUISITES | Prerequisites: auto, report, skip, or provision. --skip-prerequisites selects skip. | [owner](../../harness/runtime/install_options.py#L550) |
| `paths.modify_user_path` | bool | `true` |  | U | --no-modify-path | CHAOS_ENGINE_MODIFY_PATH | Change the user PATH on Windows. --no-modify-path turns it off. | [owner](../../harness/runtime/install_options.py#L566) |
| `paths.bin_dir` | path | `` |  | U | --bin-dir | CHAOS_ENGINE_SHIM_DIR | Shim directory. Also CHAOS_ENGINE_SHIM_DIR. Empty uses the platform default. | [owner](../../harness/runtime/install_options.py#L581) |
| `paths.cache_dir` | path | `` |  | U |  | CHAOS_ENGINE_CACHE_DIR | Download cache directory. Also CHAOS_ENGINE_CACHE_DIR. | [owner](../../harness/runtime/install_options.py#L595) |
| `paths.data_dir` | path | `` |  | U |  | CHAOS_ENGINE_USER_DIR | User data directory. Also CHAOS_ENGINE_USER_DIR. | [owner](../../harness/runtime/install_options.py#L606) |
| `cache.max_mb` | int | `0` |  | U |  | CHAOS_ENGINE_CACHE_MAX_MB | Download cache cap in MiB. 0 is unlimited. Eviction is not active. | [owner](../../harness/runtime/install_options.py#L617) |
| `edits.policy` | choice | `copy-aside` | copy-aside, refuse | UPL | --keep-edits | CHAOS_ENGINE_KEEP_EDITS | copy-aside keeps edited owned files. refuse exits before replacing them (--keep-edits). | [owner](../../harness/runtime/install_options.py#L628) |
| `backups.keep` | int | `20` |  | UP | --backup-keep | CHAOS_ENGINE_BACKUP_KEEP | How many backup stamps to keep. 0 is unlimited. | [owner](../../harness/runtime/install_options.py#L644) |
| `git_hooks.secret_guard` | bool | `true` |  | UPL | --no-secret-guard | CHAOS_ENGINE_SECRET_GUARD | Wire the secret guard into git hooks. --no-secret-guard turns it off. | [owner](../../harness/runtime/install_options.py#L658) |
| `self_heal.auto` | bool | `true` |  | UPL | --no-auto-self-heal | CHAOS_ENGINE_AUTO_SELF_HEAL | Auto self-heal projects (#1488). --no-auto-self-heal disables. | [owner](../../harness/runtime/install_options.py#L673) |
| `locks.project_wait_seconds` | int | `30` |  | U |  | CHAOS_ENGINE_LOCK_WAIT_SECONDS | Seconds to wait for the project lock (1-600). Also CHAOS_ENGINE_LOCK_WAIT_SECONDS. | [owner](../../harness/runtime/install_options.py#L688) |
| `hooks.guard_wait_ms` | int | `60000` |  | UP |  | CHAOS_ENGINE_GUARD_WAIT_MS | Guard wait in milliseconds (0-600000). Also CHAOS_ENGINE_GUARD_WAIT_MS. | [owner](../../harness/runtime/install_options.py#L699) |
| `stores.schedule` | bool | `true` |  | U | --no-store-schedule | CHAOS_ENGINE_STORE_SCHEDULE | Install the daily store-refresh timer. --no-store-schedule turns it off. | [owner](../../harness/runtime/install_options.py#L710) |
| `stores.schedule_at` | str | `03:15` |  | U |  | CHAOS_ENGINE_STORE_SCHEDULE_AT | Daily refresh clock time HH:MM. Also CHAOS_ENGINE_STORE_SCHEDULE_AT. | [owner](../../harness/runtime/install_options.py#L725) |
| `stores.refresh_on_session` | bool | `true` |  | UL |  | CHAOS_ENGINE_STORE_REFRESH | Refresh a stale store when a session starts. CHAOS_ENGINE_STORE_REFRESH=0 turns it off. | [owner](../../harness/runtime/install_options.py#L736) |
| `stores.stall_seconds` | int | `120` |  | U |  | CHAOS_ENGINE_STALL_SECONDS | Store-stall timeout in seconds. Also CHAOS_ENGINE_STALL_SECONDS. | [owner](../../harness/runtime/install_options.py#L747) |
| `stores.graphify.extra_ignore` | list | `[]` |  | P |  |  | Extra Graphify ignore patterns. Merged with the harness ignores; it cannot remove them. | [owner](../../harness/runtime/install_options.py#L758) |
| `stores.mempalace.mine` | str | `` |  | UP |  | CHAOS_ENGINE_MEMPALACE_MINE | MemPalace mine mode. Also CHAOS_ENGINE_MEMPALACE_MINE. | [owner](../../harness/runtime/install_options.py#L768) |
| `stores.mempalace.full` | str | `` |  | UP |  | CHAOS_ENGINE_MEMPALACE_FULL | MemPalace full mine. Also CHAOS_ENGINE_MEMPALACE_FULL. | [owner](../../harness/runtime/install_options.py#L779) |
| `stores.mempalace.collection` | str | `` |  | UP |  | CHAOS_ENGINE_MEMPALACE_COLLECTION | MemPalace collection. Also CHAOS_ENGINE_MEMPALACE_COLLECTION. | [owner](../../harness/runtime/install_options.py#L790) |
| `session.resume_stale_days` | int | `7` |  | U |  | CHAOS_ENGINE_RESUME_STALE_DAYS | Days before a session resume is stale. Also CHAOS_ENGINE_RESUME_STALE_DAYS. | [owner](../../harness/runtime/install_options.py#L801) |
| `ui.interactive` | bool | `false` |  | U | --interactive |  | Ask before each install operation. | [owner](../../harness/runtime/install_options.py#L812) |
| `ui.verbosity` | choice | `normal` | quiet, normal, verbose | U | -q, --quiet, --verbose |  | quiet, normal, or verbose. | [owner](../../harness/runtime/install_options.py#L825) |
| `ui.color` | choice | `auto` | auto, always, never | U | --color | CHAOS_ENGINE_COLOR | Colour mode. NO_COLOR and --no-color win over always. Also CHAOS_ENGINE_COLOR. | [owner](../../harness/runtime/install_options.py#L841) |
| `ui.ascii` | bool | `false` |  | U | --ascii | CHAOS_ENGINE_ASCII | Force ASCII glyphs. Also CHAOS_ENGINE_ASCII=1. | [owner](../../harness/runtime/install_options.py#L855) |
| `overlay.path` | str | `.chaos-engine-user` |  | UP |  |  | User-owned overlay directory. Created only when missing. | [owner](../../harness/runtime/install_options.py#L870) |
| `overlay.commit` | bool | `false` |  | UP |  |  | Commit the user overlay. Default false gitignores it. | [owner](../../harness/runtime/install_options.py#L879) |
| `overlay.vault_mode` | bool | `true` |  | UP |  |  | Enable Obsidian-compatible raw/ + wiki/ knowledge vault and immutability guardrails (#635). | [owner](../../harness/runtime/install_options.py#L888) |
| `freshness.maxAgeDays` | int | `30` |  | UP |  |  | Days before an explore fact is stale. Default 30. | [owner](../../harness/runtime/install_options.py#L897) |
| `plan.sticky_comment` | bool | `false` |  | P |  |  | Mirror tool.py plan into one GitHub comment. Off unless the owner sets this. | [owner](../../harness/runtime/install_options.py#L906) |
| `plan.sticky_checklist` | bool | `true` |  | UPL |  | CHAOS_ENGINE_STICKY_CHECKLIST | Write the live checklist projection. On unless CHAOS_ENGINE_STICKY_CHECKLIST=0. | [owner](../../harness/runtime/install_options.py#L916) |
| `plan.auto_pane` | bool | `true` |  | UPL |  | CHAOS_ENGINE_PLAN_AUTO_PANE | Open a plan watch pane in tmux, zellij, or Windows Terminal. CHAOS_ENGINE_PLAN_AUTO_PANE=0 disables it. | [owner](../../harness/runtime/install_options.py#L928) |
| `plan.pane_mode` | choice | `auto` | auto, bottom, split-only, window, off | UPL |  | CHAOS_ENGINE_PLAN_PANE_MODE | Plan pane mode: auto, bottom, split-only, window, or off. | [owner](../../harness/runtime/install_options.py#L940) |
| `dry_run` | bool | `false` |  |  | -n, --dry-run |  | Print the plan and write nothing. | [owner](../../harness/runtime/install_options.py#L952) |
| `yes` | bool | `false` |  |  | --yes, --no-input |  | Do not prompt. CI=1 and a non-interactive stdin imply this. | [owner](../../harness/runtime/install_options.py#L953) |
| `json` | bool | `false` |  |  | --json |  | One JSON document on stdout. | [owner](../../harness/runtime/install_options.py#L954) |
| `if_changed` | bool | `false` |  |  | --if-changed |  | No-op when the installed overlay already matches the source. | [owner](../../harness/runtime/install_options.py#L955) |
| `force` | bool | `false` |  |  | --force |  | Replace edited CE-owned files without copying them. This is not --mode replace. | [owner](../../harness/runtime/install_options.py#L956) |
| `include_local` | bool | `false` |  |  | --include-local |  | With --mode replace, also remove personal *.local files. | [owner](../../harness/runtime/install_options.py#L957) |
| `allow_dirty` | bool | `false` |  |  | --allow-dirty |  | With --mode replace, allow uncommitted changes to instruction files. | [owner](../../harness/runtime/install_options.py#L958) |
| `force_replace_source_tree` | bool | `false` |  |  | --force-replace-source-tree |  | Allow --mode replace in the ChaosEngine or SHAFT_ENGINE source tree. | [owner](../../harness/runtime/install_options.py#L959) |
| `no_user_hooks` | bool | `false` |  |  | --no-user-hooks |  | Install user-level instructions and the skill, but no guard hooks. | [owner](../../harness/runtime/install_options.py#L960) |
| `user_layer.hosts` | list | `[]` | claude, codex, grok, gemini, copilot, opencode, cursor, antigravity, grok-bot, openbot | U | --user-hosts | CHAOS_ENGINE_USER_HOSTS | Hosts to wire at user level. Also CHAOS_ENGINE_USER_HOSTS. | [owner](../../harness/runtime/install_options.py#L961) |
| `user_layer.hooks` | list | `[]` | claude, codex, grok, gemini, copilot, opencode, cursor, antigravity, grok-bot, openbot, none | U | --user-hooks | CHAOS_ENGINE_USER_HOOKS | Hosts to wire hooks for at user level, or none. Also CHAOS_ENGINE_USER_HOOKS. | [owner](../../harness/runtime/install_options.py#L962) |
| `identity.policy` | choice | `degrade` | degrade, strict | UPL |  | CHAOS_ENGINE_IDENTITY_POLICY | Weak-identity hook policy: degrade or strict. | [owner](../../harness/runtime/install_options.py#L963) |
| `hooks.disable_requires_owner_code` | bool | `false` |  | UP |  | CHAOS_ENGINE_HOOKS_DISABLE_OWNER_CODE | Require owner confirmation code before `hooks disable` runs. | [owner](../../harness/runtime/install_options.py#L964) |
| `plan.pane_position` | choice | `bottom` | bottom, top, right, left | UPL |  | CHAOS_ENGINE_PLAN_PANE_POSITION | Pinned plan edge: bottom, top, right, or left. | [owner](../../harness/runtime/install_options.py#L965) |
| `plan.pane_rows` | int | `10` |  | UPL |  | CHAOS_ENGINE_PLAN_PANE_ROWS | Initial rows for bottom/top plan pane (4-40, 0 auto). | [owner](../../harness/runtime/install_options.py#L966) |
| `plan.pane_size` | int | `0` |  | UPL |  | CHAOS_ENGINE_PLAN_PANE_SIZE | Plan pane rows (bottom/top) or cols (right/left); 0 auto. | [owner](../../harness/runtime/install_options.py#L967) |
| `git.branch_prefixes` | list | `('ChaosEngine/',)` |  | PL |  | CHAOS_ENGINE_BRANCH_PREFIXES | Allowed branch prefixes for agentic PRs (default: ChaosEngine/). | [owner](../../harness/runtime/install_options.py#L968) |
| `git.promotion_branches` | list | `[]` |  | PL |  | CHAOS_ENGINE_PROMOTION_BRANCHES | Release/promotion branch names exempt from PR prefix & lighter body checks. | [owner](../../harness/runtime/install_options.py#L969) |

## Dynamic add-on flags

These `--with-<addon>` and `--without-<addon>` flags are parsed from unknown arguments. They are not all on `install.py install --help`.

- `--with-design-skills` / `--without-design-skills`
- `--with-course-studio` / `--without-course-studio`
- `--with-artcraft-suite` / `--without-artcraft-suite`
- `--with-chaos-control` / `--without-chaos-control`
- `--with-job-search` / `--without-job-search`
- `--with-owned-channel-comms` / `--without-owned-channel-comms`
- `--with-secure-by-design` / `--without-secure-by-design`
- `--with-shaft-engine-users` / `--without-shaft-engine-users`
- `--with-shaft-core-developers` / `--without-shaft-core-developers`

## Environment-only variables

Names read by code and not declared as a catalog env. Class `user`, then `maint`.

| Name | Class | Type | Default | Values | Opt | Effect | Source |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `ANTIGRAVITY_HOME` | user | str | `unset` | directory path | value | Override base directory for Antigravity session trace discovery (defaults to ~/.gemini/antigravity-cli). | [owner](../../harness/runtime/learn_traces.py#L249) |
| `CE_ALLOW_BOX_LOCAL_AGENCY` | user | str | `unset` |  | opt-in | Set to 1 to allow the local-agency box path. | [owner](../../harness/skills/local-agency/scripts/require_host_freetoken.py#L15) |
| `CE_DESKTOP_LOCK` | user | str | `unset` | file path | opt-in | Optional flock file path serializing headed terminal attach and tmux brief paste across parallel sessions (#1349). | [owner](../../scripts/agents/launch_headed_session.sh#L36) |
| `CE_EVAL_SAFE_MODE` | user | str | `unset` | 1, true, yes | opt-in | Set to 1 to block inline eval code and oversized derivedMetrics in eval YAML. | [owner](../../evals/eval_loader.py#L8) |
| `CE_HOOKS_DISABLED` | user | bool | `unset` | 1\|true\|yes\|on | opt-out | Disable ChaosEngine hook execution across Python and Node launchers when set to a truthy value. | [owner](../../harness/hooks/launch.py#L874) |
| `CE_HOOK_DAEMON` | user | str | `unset` | 1 | opt-in | Set to 1 to answer hook payloads from the session worker. | [owner](../../harness/hooks/hook_daemon.py#L1) |
| `CE_HOOK_DAEMON_SOCK` | user | str | `unset` |  | value | Unix socket path for the hook worker. Defaults to the session socket. | [owner](../../harness/hooks/hook_daemon.py#L560) |
| `CE_HOOK_SESSION` | user | str | `unset` |  | value | Session id used to name the hook worker socket. | [owner](../../harness/hooks/hook_daemon.py#L559) |
| `CE_HOOK_TRACE` | user | str | `unset` |  | value | Write hook dispatch trace lines to the named file path. | [owner](../../harness/hooks/launch.py#L910) |
| `CE_MAX_HEADED_SESSIONS` | user | int | `3` | >= 1 | value | Maximum concurrent gs-* headed tmux sessions allowed before launch_headed_session.sh waits (#1349). | [owner](../../scripts/agents/launch_headed_session.sh#L35) |
| `CE_OPENCODE_GUARD_TIMEOUT_MS` | user | str | `unset` |  | value | Timeout in milliseconds for the OpenCode guard subprocess. | [owner](../../harness/runtime/hook_surfaces.py#L177) |
| `CE_OPENCODE_PYTHON` | user | str | `unset` |  | value | Explicit Python executable for the OpenCode guard plugin. | [owner](../../harness/runtime/hook_surfaces.py#L182) |
| `CE_OWNER_EMAIL` | user | str | `unset` |  | value | Expected owner commit email for H-IDENTITY validation. | [owner](../../harness/runtime/commit_identity.py#L148) |
| `CE_OWNER_IDENTITY` | user | str | `unset` |  | value | Combined owner commit identity override (Name <email>). | [owner](../../harness/runtime/commit_identity.py#L147) |
| `CE_OWNER_NAME` | user | str | `unset` |  | value | Expected owner commit name for H-IDENTITY validation. | [owner](../../harness/runtime/commit_identity.py#L148) |
| `CE_SAME_ROOT_LIMIT` | user | int | `2` | >= 1 | value | Repeat threshold before surefire-watch terminates Surefire JVM with exit 5 (#664) | [owner](../../harness/packs/java/maven_tools.py#L1302) |
| `CHAOSHUB_ALLOW_LOOPBACK_HTTP` | user | bool | `0` | 0\|1 | opt-in | When 1, allow plain http:// CHAOSHUB_URL only for loopback hosts (127.0.0.1, localhost, ::1). | [owner](../../harness/runtime/chaoshub_sync.py#L14) |
| `CHAOSHUB_RECORD_MODEL_ID` | user | bool | `0` | 0\|1 | opt-in | When 1, allow session_token_usage to store and export truncated model_id fields. | [owner](../../harness/runtime/session_token_usage.py#L20) |
| `CHAOSHUB_TOKEN_FILE` | user | str | `unset` | file path | value | Path to 0600 ChaosHub HMAC token file (fallback if keyring empty). | [owner](../../harness/runtime/chaoshub_sync.py#L14) |
| `CHAOSHUB_URL` | user | str | `unset` | https:// URL (or loopback http:// with opt-in) | opt-in | Base URL enabling opt-in detached ChaosHub FinOps ledger sync. | [owner](../../harness/runtime/chaoshub_sync.py#L14) |
| `CHAOS_ALLOW_MAIN_PUSH` | user | str | `unset` | 1, true, yes, on | opt-in | Allows a direct push to main or master while secret scanning still runs. | [owner](../../harness/runtime/secret_guard.py#L13) |
| `CHAOS_CONTROL_HTTP_URL` | user | str | `unset` |  | value | Optional loopback HTTP (or SPKI-pinned HTTPS) ChaosControl MCP URL overriding stdio default. | [owner](../../addons/chaos-control-playbooks/scripts/chaos_ctl.py#L39) |
| `CHAOS_DELETE_SHELL_TIMEOUT_S` | user | int | `60` | 1..3600 | value | Timeout in seconds for delete-guard pre-delete shell checks (#1232). | [owner](../../harness/runtime/delete_guard_parts/03.py#L1529) |
| `CHAOS_ENGINE_ADDON_PATHS` | user | str | `unset` |  | value | Search path list for local optional add-on packs. | [owner](../../harness/runtime/addon_catalog.py#L25) |
| `CHAOS_ENGINE_ALLOW_DOWNGRADE` | user | bool | `0` | 0\|1 | opt-in | Allow installing an older ChaosEngine version over a newer installed version. | [owner](../../installer/bootstrap_parts/05.py#L841) |
| `CHAOS_ENGINE_ALLOW_LINKED_WORKTREE` | user | str | `unset` |  | value | Set to 1 to allow install inside a linked git worktree. | [owner](../../installer/install_parts/06.py#L63) |
| `CHAOS_ENGINE_ALLOW_MISSING_EVAL` | user | str | `unset` |  | opt-out | Set to 1 to skip the eval-parity check. | [owner](../../harness/runtime/silent_verify.py#L108) |
| `CHAOS_ENGINE_ALLOW_NON_PROJECT` | user | bool | `0` | 0\|1 | opt-in | Allow project-scoped installs in directories without git or project markers. | [owner](../../installer/bootstrap_parts/05.py#L840) |
| `CHAOS_ENGINE_APPLY_UPDATE` | user | str | `unset` |  | value | Set to 1 to apply an available update during lifecycle check. | [owner](../../harness/hooks/lifecycle.py#L582) |
| `CHAOS_ENGINE_BACKUP_MAX_MB` | user | int | `50` | MiB >= 1 | value | Maximum MiB allowed for a scoped pre-install backup snapshot before refusing. | [owner](../../harness/runtime/install_backup.py#L526) |
| `CHAOS_ENGINE_BUILD_DSL` | user | bool | `0` | 0\|1 | opt-in | Build ChaosBrain Product & Business DSL after verify. | [owner](../../installer/bootstrap_parts/06.py#L563) |
| `CHAOS_ENGINE_CLIENT_NAME_DENYLIST` | user | str | `unset` |  | value | Comma-separated client names redacted from reports and UI. | [owner](../../installer/bootstrap_parts/00.py#L1236) |
| `CHAOS_ENGINE_CLIENT_PROBE_TIMEOUT` | user | str | `30` | positive seconds | value | Timeout in seconds for host CLI probe before failure (larger default on Windows; #477-C). | [owner](../../harness/runtime/hosts_parts/01.py#L426) |
| `CHAOS_ENGINE_COMMIT_GATE_MODE` | user | str | `enforce` | off, observe, enforce | value | Commit gate mode for pre_done_review escape hatch (#1019). | [owner](../../harness/runtime/pre_done_review.py#L1402) |
| `CHAOS_ENGINE_COMPACT_REACK` | user | bool | `0` | 0\|1 | opt-in | Set to 1 to reset entrypoint ack on duplicate SessionStart (compaction). | [owner](../../harness/hooks/lifecycle.py#L811) |
| `CHAOS_ENGINE_CONTEXT_WINDOW` | user | int | `unset` | positive integer tokens | value | Explicit context-window size in tokens used before host config or loopback /props detection (#495 REQ-1). | [owner](../../harness/runtime/context_budget.py#L4) |
| `CHAOS_ENGINE_DEBUG` | user | str | `unset` |  | value | Set to 1 to enable verbose installer debug diagnostics. | [owner](../../installer/bootstrap_parts/06.py#L22) |
| `CHAOS_ENGINE_DRAFT_SKILL_PRS` | user | str | `unset` |  | opt-in | Set to 1, with the CLI opt-in, to allow a draft skill pull request. | [owner](../../harness/runtime/draft_skill_pr.py#L7) |
| `CHAOS_ENGINE_ENFORCE_PLAN_APPROVAL` | user | str | `0` | 0, 1, true, yes, on | opt-in | When 1, true, yes, or on, a stateful write is denied until the current plan revision is approved with a one-use owner code. Default stays off. | [owner](../../harness/runtime/plan_gate.py#L19) |
| `CHAOS_ENGINE_ENFORCE_RESEARCH_RECEIPT` | user | str | `unset` |  | opt-in | Set to a truthy value to require a research receipt before mutation. | [owner](../../harness/hooks/guard_parts/02.py#L1825) |
| `CHAOS_ENGINE_EXECUTION_MODE` | user | str | `single` | single, orchestrated | opt-in | Delivery mode: single (default) or orchestrated (receipt required). | [owner](../../harness/hooks/delegation_gate_parts/01.py#L427) |
| `CHAOS_ENGINE_EXTERNAL_BRAIN` | user | string | `` | directory path | value | External shared brain root (checked vs excludedPaths and private firewall). | [owner](../../harness/runtime/chaosbrain_heal.py#L688) |
| `CHAOS_ENGINE_FILE_ISSUE` | user | str | `unset` |  | value | Set to 1 to enable automatic GitHub issue filing on failure. | [owner](../../installer/bootstrap_parts/00.py#L1520) |
| `CHAOS_ENGINE_FORCE_PATH_DIRS` | user | str | `unset` | 1 | opt-in | Set to 1 to treat the Homebrew and ~/.local/bin directories as present for the macOS PATH prepend. | [owner](../../harness/hooks/launch.js#L246) |
| `CHAOS_ENGINE_FORCE_TTY` | user | str | `unset` | unset, 1 | opt-in | When 1, treats stdout/stderr as a TrueColor TTY for Tier-4 Caliber v2.0 rendering even when stdin is piped. | [owner](../../harness/runtime/ce_ui.py#L642) |
| `CHAOS_ENGINE_GRAPHIFY_NO_CLUSTER` | user | str | `unset` | 1 | opt-in | Set to 1 to extract Graphify without clustering. | [owner](../../harness/runtime/stores_parts/01.py#L520) |
| `CHAOS_ENGINE_HOOKS` | user | str | `unset` | off | opt-out | Set to off to disable all ChaosEngine user-layer hooks immediately. | [owner](../../harness/hooks/launch.js#L398) |
| `CHAOS_ENGINE_HOOKS_DISABLE_OWNER_CODE` | user | bool | `0` | 0, 1 | opt-in | Require owner confirmation token before `tool.py hooks disable` runs. | [owner](../../harness/runtime/hooks_cli.py#L79) |
| `CHAOS_ENGINE_HYPERLINKS` | user | str | `unset` |  | value | Set 0 or 1 to disable or force OSC 8 terminal hyperlinks. | [owner](../../installer/bootstrap_parts/00.py#L1049) |
| `CHAOS_ENGINE_IDENTITY_POLICY` | user | str | `degrade` | degrade, strict | value | Weak-identity hook policy: degrade (user-scope default) or strict. | [owner](../../harness/hooks/kernel_parts/01.py#L324) |
| `CHAOS_ENGINE_INSTALL_SCOPE` | user | str | `project` |  | value | Host install scope stamped on the host receipt. Unset means project. | [owner](../../installer/install_parts/03.py#L1080) |
| `CHAOS_ENGINE_JSON` | user | str | `unset` |  | value | Set to 1 to emit machine-readable JSON installer output. | [owner](../../installer/bootstrap_parts/00.py#L496) |
| `CHAOS_ENGINE_KEEP_BACKUP` | user | bool | `0` | 0\|1 | opt-in | Preserve the scoped pre-install backup directory after a successful install. | [owner](../../installer/bootstrap_parts/05.py#L758) |
| `CHAOS_ENGINE_LEARNING_PREAUTHORIZED` | user | str | `unset` | 1 | opt-in | Set to 1 to allow a Learning Session to file issues. | [owner](../../harness/hooks/session_scratch.py#L531) |
| `CHAOS_ENGINE_LOCAL_RUNTIME_SERVICE` | user | str | `unset` | path to JSON service fixture | value | Optional path to supervised local runtime service status JSON (#483). | [owner](../../harness/skills/local-runtimes/scripts/local-openai-compat/budget.py#L453) |
| `CHAOS_ENGINE_LOOPBACK_URL` | user | url | `unset` | http://127.0.0.1:<port> or http://localhost:<port> | value | Optional loopback base URL for read-only /props n_ctx detection and KV probe (#495 REQ-1/REQ-6). | [owner](../../harness/runtime/context_budget.py#L6) |
| `CHAOS_ENGINE_MANAGED_PYTHON_VERSION` | user | str | `unset` |  | value | Python version uv installs on Windows. Default 3.14. | [owner](../../install.ps1#L665) |
| `CHAOS_ENGINE_MEMORY` | user | str | `unset` | 0\|off\|disabled | opt-out | Override or disable configured memory store pointer during offline retrieval (#700). | [owner](../../harness/runtime/retrieve_parts/00.py#L774) |
| `CHAOS_ENGINE_MEMORY_DIR` | user | str | `unset` | directory path | value | External user memory directory outside the project root exempt from retrieve-gate citation blocks (#1394). | [owner](../../harness/hooks/retrieve_justification_parts/01.py#L1040) |
| `CHAOS_ENGINE_MEMPALACE_BACKEND` | user | str | `unset` | hybrid, chromadb, sqlite_exact | value | Palace backend. hybrid, chromadb, or sqlite_exact. | [owner](../../harness/runtime/stores_parts/00.py#L255) |
| `CHAOS_ENGINE_MEMPALACE_MINE_CODE` | user | str | `unset` | 0 | opt-in | Set to 0 to keep raw source out of MemPalace. | [owner](../../harness/runtime/corpus_split.py#L27) |
| `CHAOS_ENGINE_MODEL_SLOTS` | user | str | `unset` | JSON object or path | value | Defers store refresh while a local slot is processing. JSON or a path to JSON. | [owner](../../harness/runtime/stores_parts/01.py#L1415) |
| `CHAOS_ENGINE_NO_INPUT` | user | str | `unset` |  | value | Set to 1 to disable interactive installer prompts. | [owner](../../installer/bootstrap_parts/02.py#L1940) |
| `CHAOS_ENGINE_OPENCODE_WINDOWS_MIRROR` | user | str | `unset` | 1 | opt-in | Set to 1 to force OpenCode `.opencode/skills/` mirror on non-Windows hosts (#893). | [owner](../../harness/runtime/user_layer.py#L1455) |
| `CHAOS_ENGINE_ORG_HUB` | user | str | `unset` | off | opt-out | Set to off to disable organization lessons hub sync and proposals. | [owner](../../harness/runtime/org_lessons_parts/constants.py#L44) |
| `CHAOS_ENGINE_OVERWRITE_EDITS` | user | bool | `0` | 0\|1 | opt-in | Overwrite user edits on ChaosEngine-owned files during upgrade instead of preserving them. | [owner](../../installer/bootstrap_parts/05.py#L842) |
| `CHAOS_ENGINE_OWNER_FINISH_GOAL` | user | str | `unset` |  | value | Goal string unlocking owner-finish task ledger override. | [owner](../../harness/runtime/task_ledger.py#L96) |
| `CHAOS_ENGINE_PLAN_TASK` | user | str | `session` | [A-Za-z0-9_.-]{1,96} | value | Delegation plan task id. Invalid or empty values become session. | [owner](../../harness/hooks/delegation_gate_parts/03.py#L110) |
| `CHAOS_ENGINE_PLATFORM` | user | str | `unset` |  | value | Overrides process.platform for the macOS PATH prepend. | [owner](../../harness/hooks/launch.js#L244) |
| `CHAOS_ENGINE_PLAYWRIGHT_AUTO_TOOLS` | user | bool | `1` | 0\|1 | opt-out | Set to 0 to disable automatic Playwright pack detection and mcp-to-cli provisioning. | [owner](../../harness/packs/playwright/detect.py#L157) |
| `CHAOS_ENGINE_PLAYWRIGHT_MCP_VERSION` | user | str | `unset` |  | value | Playwright MCP package version. Default 0.0.28. | [owner](../../harness/runtime/mcp_cli_config.py#L24) |
| `CHAOS_ENGINE_PROBE_TIMEOUT_SECONDS` | user | str | `30` | positive seconds | value | Timeout in seconds for account dependency probes before one retry. | [owner](../../harness/runtime/dependencies_parts/00.py#L75) |
| `CHAOS_ENGINE_PROJECT_ROOT` | user | path | `unset` | <path> | value | Override the detected ChaosEngine project root for reflection and runtime state resolution. | [owner](../../harness/hooks/reflection.py#L1164) |
| `CHAOS_ENGINE_QUIET` | user | str | `unset` |  | value | Set to 1 to reduce installer progress output. | [owner](../../installer/bootstrap_parts/00.py#L229) |
| `CHAOS_ENGINE_RELEASE_FEED` | user | str | `unset` |  | value | Override URL for update-check release metadata feed. | [owner](../../harness/hooks/lifecycle.py#L540) |
| `CHAOS_ENGINE_RELEASE_VERSION` | user | str | `unset` |  | value | Pin target release version checked by lifecycle update check. | [owner](../../harness/hooks/lifecycle.py#L541) |
| `CHAOS_ENGINE_REVIEW_CAP_LIFT` | user | str | `unset` |  | opt-in | Owner lift of the two-review cap. | [owner](../../harness/hooks/delegation_gate_parts/00.py#L93) |
| `CHAOS_ENGINE_SHAFT_AUTO_TOOLS` | user | bool | `unset` | 1\|0 | value | 1=auto-provision shaft-cli/shaft-mcp even in CI; 0=skip. | [owner](../../harness/packs/shaft/sync.py#L1109) |
| `CHAOS_ENGINE_SHAFT_FORCE` | user | bool | `unset` | 1\|0 | opt-in | When 1, bypass the O(1) per-project SHAFT provisioning sentinel and re-verify toolchain installation. | [owner](../../harness/packs/shaft/provision.py#L172) |
| `CHAOS_ENGINE_SIGNIFICANCE_CAPTURE` | user | str | `unset` |  | opt-in | Set to 1 to capture significance. | [owner](../../harness/runtime/significance.py#L203) |
| `CHAOS_ENGINE_SKILL_CACHE` | user | str | `unset` | directory path | value | Override the cache directory for optional public skill-repo clones. Unset uses the XDG cache chaos-engine/skill-repos path. | [owner](../../harness/runtime/skill_overlay.py#L59) |
| `CHAOS_ENGINE_SKILL_OVERLAY_PATH` | user | str | `unset` | pathsep-separated directories | value | Optional overlay directories that contribute external skills. Private brains stay unloaded until this or a dedicated brain env var is set. | [owner](../../harness/runtime/skill_overlay.py#L29) |
| `CHAOS_ENGINE_SKIP_CHAOSBRAIN_HEAL` | user | str | `unset` | 1 | opt-out | Set to 1 to skip first-prompt ChaosBrain 4-pillar self-heal in entry_gate (#892). | [owner](../../harness/hooks/entry_gate.py#L355) |
| `CHAOS_ENGINE_SKIP_UPDATE_CHECK` | user | str | `unset` | 1 | opt-out | Set to 1 to skip unpinned live SessionStart release update checks (used by isolated test workers). | [owner](../../harness/hooks/lifecycle.py#L573) |
| `CHAOS_ENGINE_SKIP_WORKER_ENTRY` | user | str | `unset` | 1 | opt-in | Set to 1 to skip the compact worker entry. | [owner](../../harness/hooks/delegation_gate_parts/02.py#L1102) |
| `CHAOS_ENGINE_SMALL_WINDOW_THRESHOLD` | user | int | `256000` | positive integer tokens | value | Threshold below which small-window context-budget mode turns on automatically (#495 REQ-1). | [owner](../../harness/runtime/context_budget.py#L46) |
| `CHAOS_ENGINE_SPAWN_GATE_DOCKER` | user | bool | `1` | 0\|1 | opt-out | Set to 0 to skip non-blocking Docker BuildKit reclaimable cache probe in tool.py spawn-gate (#1439). | [owner](../../harness/runtime/spawn_gate.py#L68) |
| `CHAOS_ENGINE_STAGE_DIR` | user | path | `unset` | path | internal | Verified extracted tarball stage directory passed by install to reuse local files without redundant raw HTTP downloads. | [owner](../../installer/bootstrap_parts/03.py#L866) |
| `CHAOS_ENGINE_STORE_MAX_WALL_SECONDS` | user | int | `7200` | seconds >= 1 | value | Upper wall-clock safety ceiling for long-running active MemPalace/Graphify refreshes (#697). | [owner](../../harness/runtime/stores_parts/00.py#L1535) |
| `CHAOS_ENGINE_STORE_WALL_SECONDS` | user | int | `900` | seconds >= 1 | value | Base wall-clock budget extended while a store refresh/mine command makes forward progress (#697). | [owner](../../harness/runtime/stores_parts/00.py#L1532) |
| `CHAOS_ENGINE_THEME` | user | str | `system` | system, light, dark | value | 3-state emblem theme (#1290). | [owner](../../harness/runtime/ce_ui.py#L636) |
| `CHAOS_ENGINE_TICKET` | user | str | `unset` | owner/repo#N or #N | value | Explicit ticket key override for task ledger and FinOps ticket binding. | [owner](../../harness/runtime/task_ledger.py#L160) |
| `CHAOS_ENGINE_TOKEN_BUDGET` | user | choice | `balanced` | ultra-lean, lean, balanced, deep | value | Selects ultra-lean (alias lean), balanced (default), or deep. | [owner](../../harness/hooks/lifecycle.py#L94) |
| `CHAOS_ENGINE_TOOL_INSTALL_TIMEOUT` | user | int | `900` | positive seconds | value | Seconds allowed for an npm or tool install. Default is 900. A positive integer overrides it. | [owner](../../harness/runtime/dependencies_parts/04.py#L926) |
| `CHAOS_ENGINE_TRACE` | user | bool | `off` | 1\|true\|yes\|on | opt-in | Opt-in local session trace. Unset, empty, or any value other than 1, true, yes, or on leaves recording off. The recorder fails open. | [owner](../../harness/runtime/trace_recorder.py#L3) |
| `CHAOS_ENGINE_UPSTREAM_REPO` | user | str | `unset` |  | value | Override upstream owner/repo slug for session checks. | [owner](../../harness/hooks/session_scratch.py#L286) |
| `CHAOS_ENGINE_USER_HOOKS` | user | csv | `unset` |  | value | Hosts to wire hooks for at user scope, or none. | [owner](../../installer/install_parts/07.py#L1678) |
| `CHAOS_ENGINE_USER_LAUNCH` | user | str | `unset` |  | value | OpenCode user-layer launch script. Unset uses the installed user launch path. | [owner](../../harness/runtime/user_layer.py#L389) |
| `CHAOS_ENGINE_VERBOSE` | user | str | `unset` |  | value | Set to 1 to emit full installer trace and host cards. | [owner](../../installer/bootstrap_parts/00.py#L273) |
| `CHAOS_ENGINE_WITHOUT` | user | str | `unset` | comma-separated component ids | opt-out | Comma-separated component names to turn off. | [owner](../../harness/runtime/install_config.py#L346) |
| `CHAOS_ENGINE_WRITER_HEALTH` | user | str | `unset` | JSON object or path | value | Skips writer launch when health is not the local rung. JSON or a path to JSON. | [owner](../../harness/skills/local-agency/scripts/dispatch.py#L1189) |
| `CHAOS_MEMPALACE_MAX_GIB` | user | float | `2.0` | GiB > 0 | value | Max MemPalace SQLite store size in GiB for opt-in pruning (#1244). | [owner](../../harness/runtime/state_prune.py#L679) |
| `CHAOS_RADIO_SILENCE` | user | str | `unset` | 1, true, full | opt-in | Blocks owner-visible status when set to 1, true, or full. | [owner](../../harness/runtime/radio_silence.py#L5) |
| `CHAOS_UNATTENDED` | user | bool | `0` | 0\|1 | opt-in | When 1, expire AG-UI HITL approval prompts immediately instead of waiting interactive_ttl. | [owner](../../harness/runtime/agui_stream.py#L262) |
| `CURSOR_HOME` | user | str | `unset` | directory path | value | Override base directory for Cursor session trace discovery (defaults to ~/.cursor). | [owner](../../harness/runtime/learn_traces.py#L248) |
| `OPENCODE_HOME` | user | str | `unset` | directory path | value | Override base directory for OpenCode session trace discovery (defaults to ~/.local/share/opencode). | [owner](../../harness/runtime/learn_traces.py#L246) |
| `CE_HOST_CHECKOUT` | maint | str | `unset` |  | value | Path to the workstation checkout used by local-agency probe. | [owner](../../harness/skills/local-agency/scripts/require_host_freetoken.py#L14) |
| `CE_NEUTRAL_TERMS_FILE` | maint | str | `unset` |  | value | Path to neutral-terms JSON override for abstraction check. | [owner](../../addons/job-search/scripts/check_abstraction.py#L6) |
| `CE_WORKSTATION_HOST_HINT` | maint | str | `unset` | hostname substring | value | Hostname substring matched by local-agency workstation bind gate. | [owner](../../harness/skills/local-agency/scripts/require_host_freetoken.py#L16) |
| `CHAOS_BACKUPS_WATCH_PATH` | maint | str | `unset` |  | value | Override root path scanned by backups_watch.py. | [owner](../../harness/runtime/backups_watch.py#L5) |
| `CHAOS_BACKUP_WORKSPACES` | maint | str | `unset` |  | value | Extra workspace roots allowed by delete_guard backup checks. | [owner](../../harness/runtime/delete_guard_parts/03.py#L1358) |
| `CHAOS_CHECKPOINTS_DIR` | maint | str | `unset` |  | value | Override directory storing progress_log checkpoints. | [owner](../../harness/runtime/progress_log.py#L21) |
| `CHAOS_CONTROL_HEALTH_URL` | maint | str | `unset` | http(s) loopback URL | value | Optional Chaos Control daemon loopback health URL probed by tool.py doctor --ecosystem (#1459). | [owner](../../scripts/ci/env_doctor.py#L1247) |
| `CHAOS_CUT_HEALTH_URL` | maint | str | `unset` | http(s) loopback URL | value | Optional Chaos Cut loopback health URL probed by tool.py doctor --ecosystem (#1483). | [owner](../../scripts/ci/env_doctor.py#L1252) |
| `CHAOS_DELETE_ACK` | maint | str | `unset` |  | value | Explicit owner acknowledgment token for guarded deletes. | [owner](../../harness/runtime/delete_guard_parts/00.py#L86) |
| `CHAOS_ENGINE_ADMIN_RECEIPT` | maint | str | `unset` | path | value | Admin-merge receipt path (#1234). | [owner](../../harness/hooks/guard_policies/admin_receipt.py#L8) |
| `CHAOS_ENGINE_ALLOW_LEGACY_RECEIPT` | maint | str | `unset` | 1 | opt-in | Allow session-scoped delegation_gate.live_receipts() callers to fall back to legacy shared root-level receipts when no scoped receipt exists (#992). | [owner](../../harness/hooks/delegation_gate_parts/00.py#L466) |
| `CHAOS_ENGINE_AUTO_SELF_HEAL` | maint | bool | `1` | 0\|1 | opt-out | Set 0 to disable default-on project self-healing (#1488). | [owner](../../harness/runtime/auto_heal.py#L113) |
| `CHAOS_ENGINE_CONSENT_PATH` | maint | str | `unset` |  | value | Override path for the learning-session consent file. | [owner](../../harness/runtime/learning_session.py#L226) |
| `CHAOS_ENGINE_DIAGWAIT` | maint | bool | `0` | 0\|1 | opt-in | When 1, dirty-graph overlay waits for diagnostic settle after a checker-active edit. | [owner](../../harness/runtime/dirty_graph_overlay.py#L63) |
| `CHAOS_ENGINE_DISABLE_T3` | maint | str | `unset` | 1 | opt-in | Set non-empty to disable process-fingerprint T3 identity fallback. | [owner](../../harness/runtime/session_identity.py#L372) |
| `CHAOS_ENGINE_DRY_RUN` | maint | str | `unset` |  | value | Set to 1 to preview installer/sync actions without writing. | [owner](../../installer/bootstrap_parts/04.py#L480) |
| `CHAOS_ENGINE_EVIDENCE_BRANCH` | maint | str | `unset` |  | value | Override branch name recorded in mobile_retro evidence. | [owner](../../harness/runtime/mobile_retro.py#L53) |
| `CHAOS_ENGINE_EVIDENCE_BUILD_ID` | maint | str | `unset` |  | value | Override build id recorded in mobile_retro evidence. | [owner](../../harness/runtime/mobile_retro.py#L47) |
| `CHAOS_ENGINE_FORCE` | maint | str | `unset` |  | value | Set to 1 to force overwrite/sync operations. | [owner](../../installer/bootstrap_parts/04.py#L479) |
| `CHAOS_ENGINE_GRAPHIFY_OUT` | maint | str | `unset` |  | value | Override path to the Graphify output directory. | [owner](../../harness/hooks/retrieve_justification_parts/00.py#L436) |
| `CHAOS_ENGINE_HOOK_LATENCY_N` | maint | str | `30` |  | value | Sample count for scripts/ci/hook_latency.py. | [owner](../../scripts/ci/hook_latency.py#L285) |
| `CHAOS_ENGINE_INSTALL_URL` | maint | str | `unset` |  | value | Override installer download URL in install.sh. | [owner](../../install.sh#L256) |
| `CHAOS_ENGINE_JOBS_DIR` | maint | str | `unset` |  | value | Override directory storing durable job state. | [owner](../../harness/runtime/jobs.py#L13) |
| `CHAOS_ENGINE_LANDLOCK_SELF` | maint | bool | `0` | 0\|1 | opt-in | Apply Linux Landlock task write restriction in current process. | [owner](../../harness/runtime/lease_peer.py#L100) |
| `CHAOS_ENGINE_LAUNCH_JS_DIRECT` | maint | str | `unset` | 1 | opt-in | Force Node hook launcher direct JS path in parity tests (#696). | [owner](../../harness/hooks/launch.js#L797) |
| `CHAOS_ENGINE_LOCAL_CLONE` | maint | str | `unset` |  | value | Path to a local ChaosEngine clone used by bootstrap. | [owner](../../installer/bootstrap_parts/00.py#L226) |
| `CHAOS_ENGINE_MARKETPLACES_ROOT` | maint | str | `unset` | directory path | value | Override parent directory for ChaosEngine client-marketplaces (#1243). | [owner](../../harness/runtime/hosts_parts/01.py#L708) |
| `CHAOS_ENGINE_MAVEN_REPO_LOCAL` | maint | str | `unset` | directory path | value | Shared Maven local repository path injected via MAVEN_OPTS=-Dmaven.repo.local=... inside isolated installer-contract cells (#999). | [owner](../../scripts/ci/installer_contract_cell.py#L397) |
| `CHAOS_ENGINE_MEMPALACE` | maint | str | `unset` |  | value | Override path to the MemPalace store directory. | [owner](../../harness/runtime/retrieve_parts/00.py#L779) |
| `CHAOS_ENGINE_MEMPALACE_MAX_FILE_BYTES` | maint | int | `2097152` | >=1024 | value | Max file bytes scanned by MemPalace fast-mine. | [owner](../../harness/runtime/mempalace_fast_mine.py#L368) |
| `CHAOS_ENGINE_OWNER_CONFIRM_TOKEN` | maint | str | `unset` |  | value | Owner confirmation token used when hooks.disable_requires_owner_code is enabled. | [owner](../../harness/runtime/hooks_cli.py#L98) |
| `CHAOS_ENGINE_PLAN_MUX` | maint | str | `unset` |  | value | Active in-terminal frozen-pane PTY multiplexer session token set for child shells (#756). | [owner](../../harness/runtime/plan_pane.py#L166) |
| `CHAOS_ENGINE_PLAN_TERMINAL_KEY` | maint | str | `unset` |  | value | Explicit terminal-tab or pane isolation key scoping active plan bindings and watch sentinels. | [owner](../../harness/runtime/plan_pane.py#L164) |
| `CHAOS_ENGINE_PREREQ_DISK_PATH` | maint | str | `unset` |  | value | Path checked for free disk space during prerequisite probe. | [owner](../../harness/runtime/task_ledger.py#L839) |
| `CHAOS_ENGINE_PRIMARY` | maint | str | `unset` |  | value | Override primary checkout path for delete_guard checks. | [owner](../../harness/runtime/delete_guard_parts/03.py#L165) |
| `CHAOS_ENGINE_PROBE_TTY` | maint | bool | `0` | 0\|1 | value | When 1, allows plan_pane terminal-key resolution to probe the live controlling TTY even when given an isolated mapping env. | [owner](../../harness/runtime/plan_pane.py#L188) |
| `CHAOS_ENGINE_REQUIRE_SCHEDULER` | maint | bool | `0` | 0\|1\|true\|yes | opt-in | Require commands to run via configured scheduler (CE-SCHEDULER-001). | [owner](../../harness/hooks/guard_policies/w2_barriers.py#L1132) |
| `CHAOS_ENGINE_REQUIRE_TOOL_ENTRY` | maint | bool | `0` | 0 or 1 | 1 | Require entry receipt without session_id. | [owner](../../harness/hooks/entry_gate.py#L614) |
| `CHAOS_ENGINE_SCHEDULER` | maint | str | `gpusched` | scheduler binary name | value | Expected scheduler token when CHAOS_ENGINE_REQUIRE_SCHEDULER is enabled. | [owner](../../harness/hooks/guard_policies/w2_barriers.py#L1133) |
| `CHAOS_ENGINE_SHAFT_FIXTURE_ORIGIN` | maint | str | `unset` |  | value | Override origin URL for SHAFT pack sync fixtures. | [owner](../../harness/packs/shaft/sync.py#L77) |
| `CHAOS_ENGINE_SHAFT_LOCK_TIMEOUT` | maint | str | `30` | float seconds | value | Override bounded lock wait timeout in seconds for concurrent SHAFT cache and provisioning operations. | [owner](../../harness/packs/shaft/sync.py#L150) |
| `CHAOS_ENGINE_SHIM_INTERPRETER` | maint | str | `unset` |  | value | Explicit Python path baked into the Windows py shim. | [owner](../../install.ps1#L1216) |
| `CHAOS_ENGINE_SPEC_DIR` | maint | str | `unset` |  | value | Override directory storing task spec files. | [owner](../../harness/runtime/task_ledger.py#L973) |
| `CHAOS_ENGINE_STORE_REGISTRY` | maint | str | `unset` |  | value | Override path to the local store registry JSON. | [owner](../../harness/runtime/stores_parts/00.py#L357) |
| `CHAOS_ENGINE_TASKS_DIR` | maint | str | `unset` |  | value | Override directory storing task ledger state. | [owner](../../harness/runtime/task_ledger.py#L32) |
| `CHAOS_ENGINE_TOOL_PY` | maint | str | `unset` | path | value | Explicit user-scope tool.py CLI entrypoint path emitted by hooks and store hints (#748). | [owner](../../harness/runtime/user_paths.py#L296) |
| `CHAOS_ENGINE_USER_OVERLAY` | maint | str | `unset` | path | value | Overrides the project-relative user-overlay directory in tests and isolated probes (#753). | [owner](../../harness/runtime/user_overlay.py#L45) |
| `CHAOS_ENGINE_WT_WINDOW` | maint | str | `0` |  | value | Override Windows Terminal window target passed to `wt -w` when spawning a plan watch pane. | [owner](../../harness/runtime/plan_pane.py#L629) |
| `CHAOS_HUB_URL` | maint | str | `unset` | http(s) loopback URL | value | Optional Chaos Hub (mit-client) health URL probed by tool.py doctor --ecosystem (#1459). | [owner](../../scripts/ci/env_doctor.py#L1190) |
| `CHAOS_PROGRESS_LOG` | maint | str | `unset` |  | value | Override path to the progress log file. | [owner](../../harness/runtime/progress_log.py#L6) |
| `CHAOS_READ_ONLY` | maint | bool | `0` | 0\|1 | opt-in | When 1, mark SPEC v2 contract read-only mode active and enforce fail-closed mutation refusal (#1250). | [owner](../../harness/runtime/spec_contract.py#L271) |
| `CHAOS_SKILL_OWNER_REPO` | maint | str | `AutomatestHQ/chaos-engine` | owner/repo | value | Fallback owner repo for skill learning attribution. | [owner](../../harness/runtime/learning.py#L561) |
| `CHAOS_TERMINAL_HEALTH_URL` | maint | str | `unset` | http(s) loopback URL | value | Optional Chaos Terminal daemon loopback health URL probed by tool.py doctor --ecosystem (#1459). | [owner](../../scripts/ci/env_doctor.py#L1248) |
| `CHAOS_VR_HEALTH_URL` | maint | str | `unset` | http(s) loopback URL | value | Optional Chaos VR companion loopback health URL probed by tool.py doctor --ecosystem (#1483). | [owner](../../scripts/ci/env_doctor.py#L1251) |
| `CHAOS_YT_EXPECTED_AUTHORS` | maint | str | `unset` |  | value | Comma-separated expected oEmbed author names for delete guard. | [owner](../../harness/runtime/delete_guard_parts/00.py#L12) |
| `CHAOS_YT_VERIFIED_DELETE` | maint | str | `unset` |  | value | Token confirming verified video deletion in delete_guard. | [owner](../../harness/runtime/delete_guard_parts/00.py#L103) |

## Internal variables

The harness sets these itself. They are not owner switches.

| Name | Effect | Why internal | Source |
| --- | --- | --- | --- |
| `CE_OPENCODE_IDLE_COOLDOWN_MS` | Base cooldown in milliseconds between OpenCode idle continuation prompts (#495 REQ-5). | Set by the harness, not an owner switch. | [owner](../../harness/runtime/hook_surfaces.py#L377) |
| `CHAOS_AGENT_ID` | see read site | Set by the harness, not an owner switch. | [owner](../../harness/runtime/backups_watch.py#L27) |
| `CHAOS_CONTEXT_REMAINING_CHARS` | Remaining context budget in chars capping mcp describe output to 80% of remaining space. | Set by the harness, not an owner switch. | [owner](../../harness/runtime/mcp_cli.py#L181) |
| `CHAOS_CONTROL_ATSPI_PYTHON` | gi-capable Python for chaos-control AT-SPI2 (#1489). | Set by the harness, not an owner switch. | [owner](../../harness/runtime/chaos_control_detect.py#L126) |
| `CHAOS_ENGINE_AGENT_ID` | Subagent id appended as :agent:<id> in resolve_strong_session_id (#1389). | Set by the harness, not an owner switch. | [owner](../../harness/runtime/session_identity.py#L154) |
| `CHAOS_ENGINE_ARGV_ONLY` | see read site | Set by the harness, not an owner switch. | [owner](../../installer/bootstrap_parts/06.py#L736) |
| `CHAOS_ENGINE_BOOT_TIME` | see read site | Set by the harness, not an owner switch. | [owner](../../harness/runtime/task_ledger.py#L104) |
| `CHAOS_ENGINE_BRAND_SHOWN` | see read site | Set by the harness, not an owner switch. | [owner](../../installer/bootstrap_parts/02.py#L629) |
| `CHAOS_ENGINE_CHECK_PAYLOAD_FRESHNESS` | Allow SessionStart payload-freshness notice checks during pytest/unittest test runs. | Set by the harness, not an owner switch. | [owner](../../harness/hooks/lifecycle.py#L618) |
| `CHAOS_ENGINE_COMMIT` | Pinned ChaosEngine commit SHA used to key first-prompt worktree convergence (#1253). | Set by the harness, not an owner switch. | [owner](../../harness/runtime/first_prompt_converger.py#L105) |
| `CHAOS_ENGINE_CONFIG_HOME` | see read site | Set by the harness, not an owner switch. | [owner](../../harness/runtime/install_config.py#L83) |
| `CHAOS_ENGINE_COPY_PROMPT` | see read site | Set by the harness, not an owner switch. | [owner](../../installer/bootstrap_parts/05.py#L2390) |
| `CHAOS_ENGINE_DERIVED_VERSION` | see read site | Set by the harness, not an owner switch. | [owner](../../installer/bootstrap_parts/01.py#L428) |
| `CHAOS_ENGINE_DISABLE_THERMAL_GUARD` | Set to 1 to disable CPU thermal throttling during MemPalace fast-mine (#801). | Set by the harness, not an owner switch. | [owner](../../harness/runtime/mempalace_fast_mine.py#L155) |
| `CHAOS_ENGINE_EFFECTIVE_IDENTITY_POLICY` | Internal resolved identity policy propagated from launch.py to kernel/guard. | Set by the harness, not an owner switch. | [owner](../../harness/hooks/launch.py#L907) |
| `CHAOS_ENGINE_FIXTURE_ORIGIN` | see read site | Set by the harness, not an owner switch. | [owner](../../installer/bootstrap_parts/04.py#L204) |
| `CHAOS_ENGINE_HEADER_SHOWN` | Deduplicates the Scope header row in bootstrap when set by a wrapper; CHAOS_ENGINE_BRAND_SHOWN=1 suppresses the visual logo mark. | Set by the harness, not an owner switch. | [owner](../../installer/bootstrap_parts/02.py#L591) |
| `CHAOS_ENGINE_HOOK_AUTO_TOOLS` | Allows non-interactive hook-triggered SHAFT/Playwright auto-tool provisioning when CHAOS_ENGINE_NO_INPUT=1. | Set by the harness, not an owner switch. | [owner](../../harness/packs/shaft/sync.py#L1114) |
| `CHAOS_ENGINE_HOOK_EVENT` | see read site | Set by the harness, not an owner switch. | [owner](../../harness/hooks/launch.js#L57) |
| `CHAOS_ENGINE_HOOK_LAYER` | Select project vs user hook layer for launch and lifecycle. | Set by the harness, not an owner switch. | [owner](../../harness/hooks/launch.js#L307) |
| `CHAOS_ENGINE_HOOK_PAYLOAD` | see read site | Set by the harness, not an owner switch. | [owner](../../harness/hooks/launch.py#L56) |
| `CHAOS_ENGINE_HOOK_SOURCE` | see read site | Set by the harness, not an owner switch. | [owner](../../harness/runtime/hosts_parts/03.py#L1123) |
| `CHAOS_ENGINE_HOST_CONFIG` | Optional explicit host config path for read-only context-window detection (#495 REQ-1). | Set by the harness, not an owner switch. | [owner](../../harness/runtime/context_budget.py#L85) |
| `CHAOS_ENGINE_INITIATOR_KIND` | Initiator kind used by the unattended run-discipline guard. | Set by the harness, not an owner switch. | [owner](../../harness/runtime/run_discipline.py#L16) |
| `CHAOS_ENGINE_INSTALL_SESSION_ID` | Override the per-run session ID (YYYYMMDDTHHMMSSZ-<hex>) used to name installer logs, failure reports, traces, and prompts. | Set by the harness, not an owner switch. | [owner](../../installer/bootstrap_parts/00.py#L395) |
| `CHAOS_ENGINE_JOB` | see read site | Set by the harness, not an owner switch. | [owner](../../harness/runtime/jobs.py#L38) |
| `CHAOS_ENGINE_JOB_RUN` | see read site | Set by the harness, not an owner switch. | [owner](../../harness/runtime/jobs.py#L37) |
| `CHAOS_ENGINE_LOOP_PROMPT` | Re-trigger prompt exported by `tool.py loop` to headless outer-loop workers (#495 REQ-5). | Set by the harness, not an owner switch. | [owner](../../evals/experiments/small-window-ab/run_experiment.py#L394) |
| `CHAOS_ENGINE_MINE_NICE` | POSIX scheduling priority applied to MemPalace fast-mine workers (#801). | Set by the harness, not an owner switch. | [owner](../../harness/runtime/mempalace_fast_mine.py#L74) |
| `CHAOS_ENGINE_MINE_WORKERS` | Worker thread cap exported to BLAS/OMP/Rayon during MemPalace fast-mine (#801). | Set by the harness, not an owner switch. | [owner](../../harness/runtime/mempalace_fast_mine.py#L69) |
| `CHAOS_ENGINE_NONINTERACTIVE` | Disable interactive prompts in wizard/bounded_exec (#1225). | Set by the harness, not an owner switch. | [owner](../../harness/runtime/installer_ux/wizard.py#L86) |
| `CHAOS_ENGINE_PARENT_SESSION_ID` | Parent session identifier inherited by delegated subagent hooks when the child session ID lacks an inline :agent: suffix. | Set by the harness, not an owner switch. | [owner](../../harness/hooks/delegation_gate_parts/00.py#L332) |
| `CHAOS_ENGINE_PLAN_` | Prefix for CHAOS_ENGINE_PLAN_* terminal/pane env vars forwarded across hook_daemon (#903). | Set by the harness, not an owner switch. | [owner](../../harness/hooks/hook_daemon.py#L35) |
| `CHAOS_ENGINE_PROJECT_DIR` | Preserves caller project root when tool.py retrieve delegates to the shared user-layer payload (#701). | Set by the harness, not an owner switch. | [owner](../../harness/runtime/repo_layout.py#L216) |
| `CHAOS_ENGINE_PROTECTED_CHECKOUTS` | see read site | Set by the harness, not an owner switch. | [owner](../../harness/hooks/guard_parts/03.py#L1499) |
| `CHAOS_ENGINE_PROTECTED_GROK_HOME` | see read site | Set by the harness, not an owner switch. | [owner](../../harness/runtime/grok_lean_config.py#L357) |
| `CHAOS_ENGINE_PROTECTED_GROK_HOME_LOG` | see read site | Set by the harness, not an owner switch. | [owner](../../harness/runtime/grok_lean_config.py#L371) |
| `CHAOS_ENGINE_PYTHON_PROBE_ONLY` | see read site | Set by the harness, not an owner switch. | [owner](../../install.ps1#L1365) |
| `CHAOS_ENGINE_REEXEC_PY` | Internal sentinel preventing duplicate Python 3.14 re-exec loops in launch.py (#720). | Set by the harness, not an owner switch. | [owner](../../harness/hooks/launch.py#L708) |
| `CHAOS_ENGINE_RESOLVED_IDENTITY` | Internal resolved session identity <tier>:<id> from launch.py. | Set by the harness, not an owner switch. | [owner](../../harness/hooks/launch.py#L894) |
| `CHAOS_ENGINE_RESOLVE_ONLY` | see read site | Set by the harness, not an owner switch. | [owner](../../install.ps1#L1252) |
| `CHAOS_ENGINE_RETRIEVE` | see read site | Set by the harness, not an owner switch. | [owner](../../harness/tool.py#L975) |
| `CHAOS_ENGINE_RUN_RECEIPT` | see read site | Set by the harness, not an owner switch. | [owner](../../harness/runtime/session_token_usage.py#L254) |
| `CHAOS_ENGINE_SCRATCH_DIR` | Extra scratch directory outside the repo exempt from Graphify impact receipts. | Set by the harness, not an owner switch. | [owner](../../harness/hooks/retrieve_justification_parts/01.py#L523) |
| `CHAOS_ENGINE_SESSION_ID` | see read site | Set by the harness, not an owner switch. | [owner](../../harness/runtime/session_identity.py#L149) |
| `CHAOS_ENGINE_SESSION_WORKTREE` | see read site | Set by the harness, not an owner switch. | [owner](../../harness/runtime/session_logs.py#L25) |
| `CHAOS_ENGINE_STATE_DIR` | see read site | Set by the harness, not an owner switch. | [owner](../../harness/runtime/user_paths.py#L67) |
| `CHAOS_ENGINE_TEST_REPO_GUARD` | see read site | Set by the harness, not an owner switch. | [owner](../../harness/runtime/stores_parts/01.py#L1396) |
| `CHAOS_ENGINE_THERMAL_PAUSE_C` | CPU temperature threshold in Celsius that pauses MemPalace fast-mine (#801). | Set by the harness, not an owner switch. | [owner](../../harness/runtime/mempalace_fast_mine.py#L159) |
| `CHAOS_ENGINE_THERMAL_RESUME_C` | CPU temperature threshold in Celsius where MemPalace fast-mine resumes (#801). | Set by the harness, not an owner switch. | [owner](../../harness/runtime/mempalace_fast_mine.py#L160) |
| `CHAOS_ENGINE_TOKEN` | Token value scrubbed from probe stderr tails before writing failure reports. | Set by the harness, not an owner switch. | [owner](../../harness/runtime/dependencies_parts/00.py#L123) |
| `CHAOS_ENGINE_USER_HOME` | see read site | Set by the harness, not an owner switch. | [owner](../../harness/runtime/user_paths.py#L19) |
| `CHAOS_ENGINE_USER_PATHS` | see read site | Set by the harness, not an owner switch. | [owner](../../harness/packs/java/installer.py#L390) |
| `CHAOS_ENGINE_USER_PAYLOAD` | see read site | Set by the harness, not an owner switch. | [owner](../../harness/hooks/launch.js#L553) |
| `CHAOS_ENGINE_USER_RECEIPT` | Override the user-receipt.json path inspected by update_check.payload_freshness_notice(). | Set by the harness, not an owner switch. | [owner](../../harness/runtime/update_check.py#L329) |
| `CHAOS_ENGINE_WATCHED` | When 0, false, or no, treat the run as unattended for the run-discipline guard. | Set by the harness, not an owner switch. | [owner](../../harness/runtime/run_discipline.py#L16) |
| `CHAOS_GATE_DISABLED_TOOLS` | Tool names the chaos gate hides from both tools/list and tools/call. | Set by the harness, not an owner switch. | [owner](../../harness/runtime/mcp_entry_gate_server.py#L76) |
| `CHAOS_MCP_BROKER_SOCK` | Socket endpoint for authenticated MCP CLI broker calls. | Set by the harness, not an owner switch. | [owner](../../harness/runtime/mcp_cli_lease.py#L601) |
| `CHAOS_MCP_BROKER_TOKEN` | Bearer token for authenticated MCP CLI broker calls. | Set by the harness, not an owner switch. | [owner](../../harness/runtime/mcp_cli_lease.py#L601) |
| `CHAOS_NICE` | Nice level exported by filmcraft_env on Linux. | Set by the harness, not an owner switch. | [owner](../../addons/artcraft-suite/scripts/artcraft_ctl.py#L473) |
| `CHAOS_SESSION_CONTAINMENT_ROOTS` | see read site | Set by the harness, not an owner switch. | [owner](../../harness/runtime/delete_guard_parts/00.py#L60) |
| `CHAOS_SESSION_CREATED_MANIFEST` | see read site | Set by the harness, not an owner switch. | [owner](../../harness/runtime/delete_guard_parts/00.py#L57) |
| `CHAOS_SESSION_MANIFEST_HMAC` | see read site | Set by the harness, not an owner switch. | [owner](../../harness/runtime/delete_guard_parts/00.py#L59) |
| `CHAOS_SESSION_WORKTREE` | see read site | Set by the harness, not an owner switch. | [owner](../../harness/runtime/delete_guard_parts/00.py#L61) |
| `CHAOS_TURN_ID` | Turn identifier keying cumulative inline MCP tool token spill tracking. | Set by the harness, not an owner switch. | [owner](../../harness/runtime/mcp_cli.py#L109) |
| `CODEX_THREAD_ID` | Codex host thread identifier used as T0 session identity. | Set by the harness, not an owner switch. | [owner](../../harness/runtime/session_identity.py#L27) |
| `OPENCODE_SESSION_ID` | OpenCode host session identifier used as T0 session identity. | Set by the harness, not an owner switch. | [owner](../../harness/runtime/session_identity.py#L28) |
