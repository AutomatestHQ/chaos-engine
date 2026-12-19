# Settings reference

Generated from the installer catalog and `runtime/env_registry.json`. Version 1.20261218.7.
Do not edit this page by hand. Run `python3 scripts/docs/gen_reference.py`.

## Opt-in and opt-out switches

Bool catalog rows and env rows marked opt-in or opt-out. `opt-out` means the default is on.

| Name | Opt | Default | Flag | Env | Effect | Source |
| --- | --- | --- | --- | --- | --- | --- |
| `network.offline` | opt-in | `false` | --offline | `CHAOS_ENGINE_OFFLINE` | Use only the cache or --from-bundle. Also CHAOS_ENGINE_OFFLINE. | [owner](../../harness/runtime/install_options.py#L177) |
| `network.use_gh_token` | opt-out | `true` |  | `CHAOS_ENGINE_GH_AUTH` | Read gh auth token for downloads. CHAOS_ENGINE_GH_AUTH=0 turns it off. | [owner](../../harness/runtime/install_options.py#L220) |
| `install.optimize` | opt-out | `true` | --no-optimize |  | Run Optimize after activate. --no-optimize turns it off. | [owner](../../harness/runtime/install_options.py#L248) |
| `install.migrate_to_user` | opt-in | `false` | --migrate-to-user | `CHAOS_ENGINE_MIGRATE_TO_USER` | Move an existing project install to user scope. Also CHAOS_ENGINE_MIGRATE_TO_USER=1. | [owner](../../harness/runtime/install_options.py#L261) |
| `install.build_dsl` | opt-in | `false` | --build-dsl, --init-dsl | `CHAOS_ENGINE_BUILD_DSL` | Initialize/build ChaosBrain Product & Business DSL layer after verify. Also CHAOS_ENGINE_BUILD_DSL=1. | [owner](../../harness/runtime/install_options.py#L277) |
| `hosts.infer` | opt-out | `true` | --no-infer-hosts | `CHAOS_ENGINE_INFER_HOSTS` | Infer the host from the environment. --no-infer-hosts turns it off. | [owner](../../harness/runtime/install_options.py#L371) |
| `hosts.grok.lean_skills` | opt-in | `false` | --lean-grok-skills | `CHAOS_ENGINE_LEAN_GROK_SKILLS` | Disable Grok bundled game-* and imagine skills. Also CHAOS_ENGINE_LEAN_GROK_SKILLS=1. | [owner](../../harness/runtime/install_options.py#L400) |
| `hosts.register_plugins` | opt-out | `true` | --no-register-plugins | `CHAOS_ENGINE_REGISTER_PLUGINS` | Register Codex and Claude plugins. --no-register-plugins turns it off. | [owner](../../harness/runtime/install_options.py#L415) |
| `components.memory` | opt-out | `true` | --without-memory, --with-memory |  | Set false to disable default-on memory. --without-memory / --with-memory. | [owner](../../harness/runtime/install_options.py#L1) |
| `components.mempalace` | opt-out | `true` | --without-mempalace, --with-mempalace |  | Set false to disable default-on mempalace. --without-mempalace / --with-mempalace. | [owner](../../harness/runtime/install_options.py#L1) |
| `components.graphify` | opt-out | `true` | --without-graphify, --with-graphify |  | Set false to disable default-on graphify. --without-graphify / --with-graphify. | [owner](../../harness/runtime/install_options.py#L1) |
| `components.ponytail` | opt-out | `true` | --without-ponytail, --with-ponytail |  | Set false to disable default-on ponytail. --without-ponytail / --with-ponytail. | [owner](../../harness/runtime/install_options.py#L1) |
| `components.caveman` | opt-out | `true` | --without-caveman, --with-caveman |  | Set false to disable default-on caveman. --without-caveman / --with-caveman. | [owner](../../harness/runtime/install_options.py#L1) |
| `components.icm-architect` | opt-out | `true` | --without-icm-architect, --with-icm-architect |  | Set false to disable default-on icm-architect. --without-icm-architect / --with-icm-architect. | [owner](../../harness/runtime/install_options.py#L1) |
| `addons.auto_detect` | opt-out | `true` | --no-auto-addons | `CHAOS_ENGINE_NO_AUTO_ADDONS` | Detect a project pack. --no-auto-addons turns it off. | [owner](../../harness/runtime/install_options.py#L444) |
| `packs.post_install` | opt-out | `true` | --skip-pack-post-install | `CHAOS_ENGINE_PACK_POST_INSTALL` | Run the project pack postInstall. --skip-pack-post-install turns it off. | [owner](../../harness/runtime/install_options.py#L472) |
| `mcp.publish` | opt-in | `false` | --with-mcp, --without-mcp | `CHAOS_ENGINE_WITH_MCP` | Publish CLI-equivalent MCP servers. Also CHAOS_ENGINE_WITH_MCP. | [owner](../../harness/runtime/install_options.py#L487) |
| `mcp.maven_tools.enabled` | opt-in | `false` | --with-maven-tools | `CHAOS_ENGINE_WITH_MAVEN_TOOLS` | Install Maven Tools MCP. Also CHAOS_ENGINE_WITH_MAVEN_TOOLS. | [owner](../../harness/runtime/install_options.py#L519) |
| `provision.tools` | opt-out | `true` | --skip-tools | `CHAOS_ENGINE_SKIP_TOOLS` | Provision uv, Python, Node, and the stores. --skip-tools turns it off. | [owner](../../harness/runtime/install_options.py#L548) |
| `paths.modify_user_path` | opt-out | `true` | --no-modify-path | `CHAOS_ENGINE_MODIFY_PATH` | Change the user PATH on Windows. --no-modify-path turns it off. | [owner](../../harness/runtime/install_options.py#L579) |
| `git_hooks.secret_guard` | opt-out | `true` | --no-secret-guard | `CHAOS_ENGINE_SECRET_GUARD` | Wire the secret guard into git hooks. --no-secret-guard turns it off. | [owner](../../harness/runtime/install_options.py#L671) |
| `stores.schedule` | opt-out | `true` | --no-store-schedule | `CHAOS_ENGINE_STORE_SCHEDULE` | Install the daily store-refresh timer. --no-store-schedule turns it off. | [owner](../../harness/runtime/install_options.py#L708) |
| `stores.refresh_on_session` | opt-out | `true` |  | `CHAOS_ENGINE_STORE_REFRESH` | Refresh a stale store when a session starts. CHAOS_ENGINE_STORE_REFRESH=0 turns it off. | [owner](../../harness/runtime/install_options.py#L734) |
| `ui.interactive` | opt-in | `false` | --interactive |  | Ask before each install operation. | [owner](../../harness/runtime/install_options.py#L810) |
| `ui.ascii` | opt-in | `false` | --ascii | `CHAOS_ENGINE_ASCII` | Force ASCII glyphs. Also CHAOS_ENGINE_ASCII=1. | [owner](../../harness/runtime/install_options.py#L853) |
| `overlay.commit` | opt-in | `false` |  |  | Commit the user overlay. Default false gitignores it. | [owner](../../harness/runtime/install_options.py#L877) |
| `overlay.vault_mode` | opt-out | `true` |  |  | Enable Obsidian-compatible raw/ + wiki/ knowledge vault and immutability guardrails (#635). | [owner](../../harness/runtime/install_options.py#L886) |
| `plan.sticky_comment` | opt-in | `false` |  |  | Mirror tool.py plan into one GitHub comment. Off unless the owner sets this. | [owner](../../harness/runtime/install_options.py#L904) |
| `plan.sticky_checklist` | opt-out | `true` |  | `CHAOS_ENGINE_STICKY_CHECKLIST` | Write the live checklist projection. On unless CHAOS_ENGINE_STICKY_CHECKLIST=0. | [owner](../../harness/runtime/install_options.py#L914) |
| `plan.auto_pane` | opt-out | `true` |  | `CHAOS_ENGINE_PLAN_AUTO_PANE` | Open a plan watch pane in tmux, zellij, or Windows Terminal. CHAOS_ENGINE_PLAN_AUTO_PANE=0 disables it. | [owner](../../harness/runtime/install_options.py#L926) |
| `dry_run` | opt-in | `false` | -n, --dry-run |  | Print the plan and write nothing. | [owner](../../harness/runtime/install_options.py#L950) |
| `yes` | opt-in | `false` | --yes, --no-input |  | Do not prompt. CI=1 and a non-interactive stdin imply this. | [owner](../../harness/runtime/install_options.py#L951) |
| `json` | opt-in | `false` | --json |  | One JSON document on stdout. | [owner](../../harness/runtime/install_options.py#L952) |
| `if_changed` | opt-in | `false` | --if-changed |  | No-op when the installed overlay already matches the source. | [owner](../../harness/runtime/install_options.py#L953) |
| `force` | opt-in | `false` | --force |  | Replace edited CE-owned files without copying them. This is not --mode replace. | [owner](../../harness/runtime/install_options.py#L954) |
| `include_local` | opt-in | `false` | --include-local |  | With --mode replace, also remove personal *.local files. | [owner](../../harness/runtime/install_options.py#L955) |
| `allow_dirty` | opt-in | `false` | --allow-dirty |  | With --mode replace, allow uncommitted changes to instruction files. | [owner](../../harness/runtime/install_options.py#L956) |
| `force_replace_source_tree` | opt-in | `false` | --force-replace-source-tree |  | Allow --mode replace in the ChaosEngine or SHAFT_ENGINE source tree. | [owner](../../harness/runtime/install_options.py#L957) |
| `no_user_hooks` | opt-in | `false` | --no-user-hooks |  | Install user-level instructions and the skill, but no guard hooks. | [owner](../../harness/runtime/install_options.py#L958) |
| `hooks.disable_requires_owner_code` | opt-in | `false` |  | `CHAOS_ENGINE_HOOKS_DISABLE_OWNER_CODE` | Require owner confirmation code before `hooks disable` runs. | [owner](../../harness/runtime/install_options.py#L962) |
| `CE_ALLOW_BOX_LOCAL_AGENCY` | opt-in | `unset` |  | `CE_ALLOW_BOX_LOCAL_AGENCY` | Set to 1 to allow the local-agency box path. | [owner](../../harness/skills/local-agency/scripts/require_rog_freetoken.py#L24) |
| `CE_HOOK_DAEMON` | opt-in | `unset` |  | `CE_HOOK_DAEMON` | Set to 1 to answer hook payloads from the session worker. | [owner](../../harness/hooks/hook_daemon.py#L116) |
| `CHAOS_ALLOW_MAIN_PUSH` | opt-in | `unset` |  | `CHAOS_ALLOW_MAIN_PUSH` | Allows a direct push to main or master while secret scanning still runs. | [owner](../../harness/runtime/secret_guard.py#L876) |
| `CHAOS_ENGINE_ALLOW_DOWNGRADE` | opt-in | `0` |  | `CHAOS_ENGINE_ALLOW_DOWNGRADE` | Allow installing an older ChaosEngine version over a newer installed version. | [owner](../../harness/runtime/install_options.py#L1) |
| `CHAOS_ENGINE_ALLOW_MISSING_EVAL` | opt-out | `unset` |  | `CHAOS_ENGINE_ALLOW_MISSING_EVAL` | Set to 1 to skip the eval-parity check. | [owner](../../harness/runtime/silent_verify.py#L126) |
| `CHAOS_ENGINE_ALLOW_NON_PROJECT` | opt-in | `0` |  | `CHAOS_ENGINE_ALLOW_NON_PROJECT` | Allow project-scoped installs in directories without git or project markers. | [owner](../../harness/runtime/install_options.py#L1) |
| `CHAOS_ENGINE_BUILD_DSL` | opt-in | `0` |  | `CHAOS_ENGINE_BUILD_DSL` | Initialize and build the ChaosBrain Product & Business DSL layer for the target project after verify. | [owner](../../harness/runtime/install_options.py#L276) |
| `CHAOS_ENGINE_COMPACT_REACK` | opt-in | `0` |  | `CHAOS_ENGINE_COMPACT_REACK` | Set to 1 to reset entrypoint ack on duplicate SessionStart (compaction). | [owner](../../harness/hooks/lifecycle.py#L673) |
| `CHAOS_ENGINE_DRAFT_SKILL_PRS` | opt-in | `unset` |  | `CHAOS_ENGINE_DRAFT_SKILL_PRS` | Set to 1, with the CLI opt-in, to allow a draft skill pull request. | [owner](../../harness/runtime/draft_skill_pr.py#L28) |
| `CHAOS_ENGINE_ENFORCE_PLAN_APPROVAL` | opt-in | `0` |  | `CHAOS_ENGINE_ENFORCE_PLAN_APPROVAL` | When 1, true, yes, or on, a stateful write is denied until the current plan revision is approved with a one-use owner code. Default stays off. | [owner](../../harness/runtime/plan_gate.py#L21) |
| `CHAOS_ENGINE_ENFORCE_RESEARCH_RECEIPT` | opt-in | `unset` |  | `CHAOS_ENGINE_ENFORCE_RESEARCH_RECEIPT` | Set to a truthy value to require a research receipt before mutation. | [owner](../../harness/hooks/guard.py#L3873) |
| `CHAOS_ENGINE_EXECUTION_MODE` | opt-in | `single` |  | `CHAOS_ENGINE_EXECUTION_MODE` | Override delivery execution mode (single default allows direct edits; orchestrated requires delegation receipt). | [owner](../../harness/hooks/delegation_gate.py#L1096) |
| `CHAOS_ENGINE_FORCE_PATH_DIRS` | opt-in | `unset` |  | `CHAOS_ENGINE_FORCE_PATH_DIRS` | Set to 1 to treat the Homebrew and ~/.local/bin directories as present for the macOS PATH prepend. | [owner](../../harness/hooks/launch.js#L190) |
| `CHAOS_ENGINE_GRAPHIFY_NO_CLUSTER` | opt-in | `unset` |  | `CHAOS_ENGINE_GRAPHIFY_NO_CLUSTER` | Set to 1 to extract Graphify without clustering. | [owner](../../harness/runtime/stores_parts/01.py#L260) |
| `CHAOS_ENGINE_HOOKS` | opt-out | `unset` |  | `CHAOS_ENGINE_HOOKS` | Set to off to disable all ChaosEngine user-layer hooks immediately. | [owner](../../harness/hooks/launch.py#L786) |
| `CHAOS_ENGINE_HOOKS_DISABLE_OWNER_CODE` | opt-in | `0` |  | `CHAOS_ENGINE_HOOKS_DISABLE_OWNER_CODE` | Require owner confirmation token before `tool.py hooks disable` runs. | [owner](../../harness/runtime/hooks_cli.py#L92) |
| `CHAOS_ENGINE_KEEP_BACKUP` | opt-in | `0` |  | `CHAOS_ENGINE_KEEP_BACKUP` | Preserve the scoped pre-install backup directory after a successful install. | [owner](../../harness/runtime/install_options.py#L1) |
| `CHAOS_ENGINE_LEARNING_PREAUTHORIZED` | opt-in | `unset` |  | `CHAOS_ENGINE_LEARNING_PREAUTHORIZED` | Set to 1 to allow a Learning Session to file issues. | [owner](../../harness/hooks/session_scratch.py#L574) |
| `CHAOS_ENGINE_MEMORY` | opt-out | `unset` |  | `CHAOS_ENGINE_MEMORY` | Override or disable configured memory store pointer during offline retrieval (#700). | [owner](../../harness/runtime/retrieve_parts/00.py#L887) |
| `CHAOS_ENGINE_MEMPALACE_MINE_CODE` | opt-in | `unset` |  | `CHAOS_ENGINE_MEMPALACE_MINE_CODE` | Set to 0 to keep raw source out of MemPalace. | [owner](../../harness/runtime/corpus_split.py#L21) |
| `CHAOS_ENGINE_OPENCODE_WINDOWS_MIRROR` | opt-in | `unset` |  | `CHAOS_ENGINE_OPENCODE_WINDOWS_MIRROR` | Set to 1 to force OpenCode `.opencode/skills/` mirror on non-Windows hosts (#893). | [owner](../../harness/runtime/user_layer.py#L1324) |
| `CHAOS_ENGINE_ORG_HUB` | opt-out | `unset` |  | `CHAOS_ENGINE_ORG_HUB` | Set to off to disable organization lessons hub sync and proposals. | [owner](../../harness/runtime/org_lessons_parts/constants.py#L49) |
| `CHAOS_ENGINE_OVERWRITE_EDITS` | opt-in | `0` |  | `CHAOS_ENGINE_OVERWRITE_EDITS` | Overwrite user edits on ChaosEngine-owned files during upgrade instead of preserving them. | [owner](../../harness/runtime/hosts_parts/06.py#L579) |
| `CHAOS_ENGINE_REVIEW_CAP_LIFT` | opt-in | `unset` |  | `CHAOS_ENGINE_REVIEW_CAP_LIFT` | Owner lift of the two-review cap. | [owner](../../harness/hooks/delegation_gate.py#L23) |
| `CHAOS_ENGINE_SHAFT_FORCE` | opt-in | `unset` |  | `CHAOS_ENGINE_SHAFT_FORCE` | When 1, bypass the O(1) per-project SHAFT provisioning sentinel and re-verify toolchain installation. | [owner](../../harness/packs/shaft/provision.py#L1) |
| `CHAOS_ENGINE_SIGNIFICANCE_CAPTURE` | opt-in | `unset` |  | `CHAOS_ENGINE_SIGNIFICANCE_CAPTURE` | Set to 1 to capture significance. | [owner](../../harness/runtime/significance.py#L241) |
| `CHAOS_ENGINE_SKIP_CHAOSBRAIN_HEAL` | opt-out | `unset` |  | `CHAOS_ENGINE_SKIP_CHAOSBRAIN_HEAL` | Set to 1 to skip first-prompt ChaosBrain 4-pillar self-heal in entry_gate (#892). | [owner](../../harness/hooks/entry_gate.py#L342) |
| `CHAOS_ENGINE_SKIP_UPDATE_CHECK` | opt-out | `unset` |  | `CHAOS_ENGINE_SKIP_UPDATE_CHECK` | Set to 1 to skip unpinned live SessionStart release update checks (used by isolated test workers). | [owner](../../harness/hooks/lifecycle.py#L632) |
| `CHAOS_ENGINE_SKIP_WORKER_ENTRY` | opt-in | `unset` |  | `CHAOS_ENGINE_SKIP_WORKER_ENTRY` | Set to 1 to skip the compact worker entry. | [owner](../../harness/hooks/delegation_gate.py#L1524) |
| `CHAOS_ENGINE_WITHOUT` | opt-out | `unset` |  | `CHAOS_ENGINE_WITHOUT` | Comma-separated component names to turn off. | [owner](../../harness/runtime/install_config.py#L348) |
| `CHAOS_RADIO_SILENCE` | opt-in | `unset` |  | `CHAOS_RADIO_SILENCE` | Blocks owner-visible status when set to 1, true, or full. | [owner](../../harness/runtime/radio_silence.py#L7) |

## Installer options

| Key | Type | Default | Allowed values | Levels | Flag | Env | Effect | Source |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `source.repository` | str | `AutomatestHQ/chaos-engine` |  | UP |  | CHAOS_ENGINE_REPOSITORY | GitHub repository owner/name. Also CHAOS_ENGINE_REPOSITORY. | [owner](../../harness/runtime/install_options.py#L126) |
| `source.ref` | str | `main` |  | UP | --branch | CHAOS_ENGINE_BRANCH | Git ref to install. Also CHAOS_ENGINE_BRANCH. | [owner](../../harness/runtime/install_options.py#L137) |
| `source.version` | str | `latest` |  | UP | --version | CHAOS_ENGINE_VERSION | Release 0.4.YYYYMMDD.N or a 40-hex commit. Also CHAOS_ENGINE_VERSION. | [owner](../../harness/runtime/install_options.py#L150) |
| `source.channel` | choice | `main` | main, release | UP | --channel | CHAOS_ENGINE_CHANNEL | Update channel: main or release. | [owner](../../harness/runtime/install_options.py#L163) |
| `network.offline` | bool | `false` |  | UL | --offline | CHAOS_ENGINE_OFFLINE | Use only the cache or --from-bundle. Also CHAOS_ENGINE_OFFLINE. | [owner](../../harness/runtime/install_options.py#L177) |
| `network.bundle` | path | `` |  | UL | --from-bundle | CHAOS_ENGINE_FROM_BUNDLE | Offline bundle zip. Also CHAOS_ENGINE_FROM_BUNDLE. | [owner](../../harness/runtime/install_options.py#L192) |
| `network.ca_bundle` | path | `` |  | UL | --ca-bundle | CHAOS_ENGINE_CA_BUNDLE | PEM bundle for TLS interception. Also CHAOS_ENGINE_CA_BUNDLE. Exported as SSL_CERT_FILE. | [owner](../../harness/runtime/install_options.py#L206) |
| `network.use_gh_token` | bool | `true` |  | U |  | CHAOS_ENGINE_GH_AUTH | Read gh auth token for downloads. CHAOS_ENGINE_GH_AUTH=0 turns it off. | [owner](../../harness/runtime/install_options.py#L220) |
| `install.scope` | choice | `user` | project, user, both | U | --scope | CHAOS_ENGINE_SCOPE | Where to install. user: every folder on this machine (default). project: this folder, shared through git. both: project and user. | [owner](../../harness/runtime/install_options.py#L231) |
| `install.optimize` | bool | `true` |  | U | --no-optimize |  | Run Optimize after activate. --no-optimize turns it off. | [owner](../../harness/runtime/install_options.py#L248) |
| `install.migrate_to_user` | bool | `false` |  |  | --migrate-to-user | CHAOS_ENGINE_MIGRATE_TO_USER | Move an existing project install to user scope. Also CHAOS_ENGINE_MIGRATE_TO_USER=1. | [owner](../../harness/runtime/install_options.py#L261) |
| `install.build_dsl` | bool | `false` |  | UP | --build-dsl, --init-dsl | CHAOS_ENGINE_BUILD_DSL | Initialize/build ChaosBrain Product & Business DSL layer after verify. Also CHAOS_ENGINE_BUILD_DSL=1. | [owner](../../harness/runtime/install_options.py#L277) |
| `install.distribution` | str | `portable` |  | P | --distribution | CHAOS_ENGINE_DISTRIBUTION | Distribution id. Also CHAOS_ENGINE_DISTRIBUTION. | [owner](../../harness/runtime/install_options.py#L293) |
| `install.git_visibility` | choice | `tracked` | tracked, excluded | UL | --consumer, --tracked | CHAOS_ENGINE_CONSUMER | tracked, or excluded (consumer mode, CHAOS_ENGINE_CONSUMER=1). | [owner](../../harness/runtime/install_options.py#L306) |
| `instructions.mode` | choice | `merge` | merge, replace | UPL | --mode | CHAOS_ENGINE_MODE | How to treat existing agent instructions. merge (default): keep them and make ChaosEngine the primary driver. replace: back up, then delete them and install ChaosEngine's set (needs --yes when not interactive). | [owner](../../harness/runtime/install_options.py#L324) |
| `instructions.placement` | choice | `top` | top, bottom | P | --instructions-placement | CHAOS_ENGINE_INSTRUCTIONS_PLACEMENT | Where the instruction block sits. Also CHAOS_ENGINE_INSTRUCTIONS_PLACEMENT. | [owner](../../harness/runtime/install_options.py#L342) |
| `hosts.enabled` | list | `[]` | claude, codex, grok, gemini, copilot, opencode, cursor, antigravity, grok-bot, openbot | UPL | --hosts | CHAOS_ENGINE_HOST | Client ids to complete (comma-separated). Empty infers. Also CHAOS_ENGINE_HOST. | [owner](../../harness/runtime/install_options.py#L356) |
| `hosts.infer` | bool | `true` |  | UP | --no-infer-hosts | CHAOS_ENGINE_INFER_HOSTS | Infer the host from the environment. --no-infer-hosts turns it off. | [owner](../../harness/runtime/install_options.py#L371) |
| `hosts.portable_files` | choice | `all` | all, enabled | P | --portable-hosts | CHAOS_ENGINE_PORTABLE_HOSTS | Write portable files for all hosts, or only enabled ones. | [owner](../../harness/runtime/install_options.py#L386) |
| `hosts.grok.lean_skills` | bool | `false` |  | U | --lean-grok-skills | CHAOS_ENGINE_LEAN_GROK_SKILLS | Disable Grok bundled game-* and imagine skills. Also CHAOS_ENGINE_LEAN_GROK_SKILLS=1. | [owner](../../harness/runtime/install_options.py#L400) |
| `hosts.register_plugins` | bool | `true` |  | UL | --no-register-plugins | CHAOS_ENGINE_REGISTER_PLUGINS | Register Codex and Claude plugins. --no-register-plugins turns it off. | [owner](../../harness/runtime/install_options.py#L415) |
| `components.memory` | bool | `true` |  | UPL | --without-memory, --with-memory |  | Set false to disable default-on memory. --without-memory / --with-memory. | [owner](../../harness/runtime/install_options.py#L1) |
| `components.mempalace` | bool | `true` |  | UPL | --without-mempalace, --with-mempalace |  | Set false to disable default-on mempalace. --without-mempalace / --with-mempalace. | [owner](../../harness/runtime/install_options.py#L1) |
| `components.graphify` | bool | `true` |  | UPL | --without-graphify, --with-graphify |  | Set false to disable default-on graphify. --without-graphify / --with-graphify. | [owner](../../harness/runtime/install_options.py#L1) |
| `components.ponytail` | bool | `true` |  | UPL | --without-ponytail, --with-ponytail |  | Set false to disable default-on ponytail. --without-ponytail / --with-ponytail. | [owner](../../harness/runtime/install_options.py#L1) |
| `components.caveman` | bool | `true` |  | UPL | --without-caveman, --with-caveman |  | Set false to disable default-on caveman. --without-caveman / --with-caveman. | [owner](../../harness/runtime/install_options.py#L1) |
| `components.icm-architect` | bool | `true` |  | UPL | --without-icm-architect, --with-icm-architect |  | Set false to disable default-on icm-architect. --without-icm-architect / --with-icm-architect. | [owner](../../harness/runtime/install_options.py#L1) |
| `addons.enabled` | list | `[]` | design-skills, course-studio, artcraft-suite, job-search, owned-channel-comms, secure-by-design, shaft-engine-users, shaft-core-developers | UPL |  | CHAOS_ENGINE_ADDONS | Optional add-on ids. Lists merge across levels. Also CHAOS_ENGINE_ADDONS. | [owner](../../harness/runtime/install_options.py#L431) |
| `addons.auto_detect` | bool | `true` |  | P | --no-auto-addons | CHAOS_ENGINE_NO_AUTO_ADDONS | Detect a project pack. --no-auto-addons turns it off. | [owner](../../harness/runtime/install_options.py#L444) |
| `packs.shaft_skills_version` | str | `auto` |  | P | --shaft-skills-version | CHAOS_ENGINE_SHAFT_SKILLS_VERSION | SHAFT skills tag. Also CHAOS_ENGINE_SHAFT_SKILLS_VERSION. | [owner](../../harness/runtime/install_options.py#L459) |
| `packs.post_install` | bool | `true` |  | PL | --skip-pack-post-install | CHAOS_ENGINE_PACK_POST_INSTALL | Run the project pack postInstall. --skip-pack-post-install turns it off. | [owner](../../harness/runtime/install_options.py#L472) |
| `mcp.publish` | bool | `false` |  | UPL | --with-mcp, --without-mcp | CHAOS_ENGINE_WITH_MCP | Publish CLI-equivalent MCP servers. Also CHAOS_ENGINE_WITH_MCP. | [owner](../../harness/runtime/install_options.py#L487) |
| `mcp.servers` | list | `[]` | chaosengine-memory, chaosengine-mempalace, context7, chrome-devtools-mcp | UPL | --mcp-servers | CHAOS_ENGINE_MCP_SERVERS | MCP server ids when publish is on. Also CHAOS_ENGINE_MCP_SERVERS. | [owner](../../harness/runtime/install_options.py#L504) |
| `mcp.maven_tools.enabled` | bool | `false` |  | PL | --with-maven-tools | CHAOS_ENGINE_WITH_MAVEN_TOOLS | Install Maven Tools MCP. Also CHAOS_ENGINE_WITH_MAVEN_TOOLS. | [owner](../../harness/runtime/install_options.py#L519) |
| `mcp.maven_tools.mode` | choice | `native` | native, docker | UL | --maven-tools-mode | CHAOS_ENGINE_MAVEN_TOOLS_MODE | Maven Tools runtime. Also CHAOS_ENGINE_MAVEN_TOOLS_MODE. | [owner](../../harness/runtime/install_options.py#L534) |
| `provision.tools` | bool | `true` |  | UL | --skip-tools | CHAOS_ENGINE_SKIP_TOOLS | Provision uv, Python, Node, and the stores. --skip-tools turns it off. | [owner](../../harness/runtime/install_options.py#L548) |
| `provision.prerequisites` | choice | `auto` | auto, report, skip, provision | UL | --skip-prerequisites | CHAOS_ENGINE_PREREQUISITES | Prerequisites: auto, report, skip, or provision. --skip-prerequisites selects skip. | [owner](../../harness/runtime/install_options.py#L563) |
| `paths.modify_user_path` | bool | `true` |  | U | --no-modify-path | CHAOS_ENGINE_MODIFY_PATH | Change the user PATH on Windows. --no-modify-path turns it off. | [owner](../../harness/runtime/install_options.py#L579) |
| `paths.bin_dir` | path | `` |  | U | --bin-dir | CHAOS_ENGINE_SHIM_DIR | Shim directory. Also CHAOS_ENGINE_SHIM_DIR. Empty uses the platform default. | [owner](../../harness/runtime/install_options.py#L594) |
| `paths.cache_dir` | path | `` |  | U |  | CHAOS_ENGINE_CACHE_DIR | Download cache directory. Also CHAOS_ENGINE_CACHE_DIR. | [owner](../../harness/runtime/install_options.py#L608) |
| `paths.data_dir` | path | `` |  | U |  | CHAOS_ENGINE_USER_DIR | User data directory. Also CHAOS_ENGINE_USER_DIR. | [owner](../../harness/runtime/install_options.py#L619) |
| `cache.max_mb` | int | `0` |  | U |  | CHAOS_ENGINE_CACHE_MAX_MB | Download cache cap in MiB. 0 is unlimited. Eviction is not active. | [owner](../../harness/runtime/install_options.py#L630) |
| `edits.policy` | choice | `copy-aside` | copy-aside, refuse | UPL | --keep-edits | CHAOS_ENGINE_KEEP_EDITS | copy-aside keeps edited owned files. refuse exits before replacing them (--keep-edits). | [owner](../../harness/runtime/install_options.py#L641) |
| `backups.keep` | int | `20` |  | UP | --backup-keep | CHAOS_ENGINE_BACKUP_KEEP | How many backup stamps to keep. 0 is unlimited. | [owner](../../harness/runtime/install_options.py#L657) |
| `git_hooks.secret_guard` | bool | `true` |  | UPL | --no-secret-guard | CHAOS_ENGINE_SECRET_GUARD | Wire the secret guard into git hooks. --no-secret-guard turns it off. | [owner](../../harness/runtime/install_options.py#L671) |
| `locks.project_wait_seconds` | int | `30` |  | U |  | CHAOS_ENGINE_LOCK_WAIT_SECONDS | Seconds to wait for the project lock (1-600). Also CHAOS_ENGINE_LOCK_WAIT_SECONDS. | [owner](../../harness/runtime/install_options.py#L686) |
| `hooks.guard_wait_ms` | int | `60000` |  | UP |  | CHAOS_ENGINE_GUARD_WAIT_MS | Guard wait in milliseconds (0-600000). Also CHAOS_ENGINE_GUARD_WAIT_MS. | [owner](../../harness/runtime/install_options.py#L697) |
| `stores.schedule` | bool | `true` |  | U | --no-store-schedule | CHAOS_ENGINE_STORE_SCHEDULE | Install the daily store-refresh timer. --no-store-schedule turns it off. | [owner](../../harness/runtime/install_options.py#L708) |
| `stores.schedule_at` | str | `03:15` |  | U |  | CHAOS_ENGINE_STORE_SCHEDULE_AT | Daily refresh clock time HH:MM. Also CHAOS_ENGINE_STORE_SCHEDULE_AT. | [owner](../../harness/runtime/install_options.py#L723) |
| `stores.refresh_on_session` | bool | `true` |  | UL |  | CHAOS_ENGINE_STORE_REFRESH | Refresh a stale store when a session starts. CHAOS_ENGINE_STORE_REFRESH=0 turns it off. | [owner](../../harness/runtime/install_options.py#L734) |
| `stores.stall_seconds` | int | `120` |  | U |  | CHAOS_ENGINE_STALL_SECONDS | Store-stall timeout in seconds. Also CHAOS_ENGINE_STALL_SECONDS. | [owner](../../harness/runtime/install_options.py#L745) |
| `stores.graphify.extra_ignore` | list | `[]` |  | P |  |  | Extra Graphify ignore patterns. Merged with the harness ignores; it cannot remove them. | [owner](../../harness/runtime/install_options.py#L756) |
| `stores.mempalace.mine` | str | `` |  | UP |  | CHAOS_ENGINE_MEMPALACE_MINE | MemPalace mine mode. Also CHAOS_ENGINE_MEMPALACE_MINE. | [owner](../../harness/runtime/install_options.py#L766) |
| `stores.mempalace.full` | str | `` |  | UP |  | CHAOS_ENGINE_MEMPALACE_FULL | MemPalace full mine. Also CHAOS_ENGINE_MEMPALACE_FULL. | [owner](../../harness/runtime/install_options.py#L777) |
| `stores.mempalace.collection` | str | `` |  | UP |  | CHAOS_ENGINE_MEMPALACE_COLLECTION | MemPalace collection. Also CHAOS_ENGINE_MEMPALACE_COLLECTION. | [owner](../../harness/runtime/install_options.py#L788) |
| `session.resume_stale_days` | int | `7` |  | U |  | CHAOS_ENGINE_RESUME_STALE_DAYS | Days before a session resume is stale. Also CHAOS_ENGINE_RESUME_STALE_DAYS. | [owner](../../harness/runtime/install_options.py#L799) |
| `ui.interactive` | bool | `false` |  | U | --interactive |  | Ask before each install operation. | [owner](../../harness/runtime/install_options.py#L810) |
| `ui.verbosity` | choice | `normal` | quiet, normal, verbose | U | -q, --quiet, --verbose |  | quiet, normal, or verbose. | [owner](../../harness/runtime/install_options.py#L823) |
| `ui.color` | choice | `auto` | auto, always, never | U | --color | CHAOS_ENGINE_COLOR | Colour mode. NO_COLOR and --no-color win over always. Also CHAOS_ENGINE_COLOR. | [owner](../../harness/runtime/install_options.py#L839) |
| `ui.ascii` | bool | `false` |  | U | --ascii | CHAOS_ENGINE_ASCII | Force ASCII glyphs. Also CHAOS_ENGINE_ASCII=1. | [owner](../../harness/runtime/install_options.py#L853) |
| `overlay.path` | str | `.chaos-engine-user` |  | UP |  |  | User-owned overlay directory. Created only when missing. | [owner](../../harness/runtime/install_options.py#L868) |
| `overlay.commit` | bool | `false` |  | UP |  |  | Commit the user overlay. Default false gitignores it. | [owner](../../harness/runtime/install_options.py#L877) |
| `overlay.vault_mode` | bool | `true` |  | UP |  |  | Enable Obsidian-compatible raw/ + wiki/ knowledge vault and immutability guardrails (#635). | [owner](../../harness/runtime/install_options.py#L886) |
| `freshness.maxAgeDays` | int | `30` |  | UP |  |  | Days before an explore fact is stale. Default 30. | [owner](../../harness/runtime/install_options.py#L895) |
| `plan.sticky_comment` | bool | `false` |  | P |  |  | Mirror tool.py plan into one GitHub comment. Off unless the owner sets this. | [owner](../../harness/runtime/install_options.py#L904) |
| `plan.sticky_checklist` | bool | `true` |  | UPL |  | CHAOS_ENGINE_STICKY_CHECKLIST | Write the live checklist projection. On unless CHAOS_ENGINE_STICKY_CHECKLIST=0. | [owner](../../harness/runtime/install_options.py#L914) |
| `plan.auto_pane` | bool | `true` |  | UPL |  | CHAOS_ENGINE_PLAN_AUTO_PANE | Open a plan watch pane in tmux, zellij, or Windows Terminal. CHAOS_ENGINE_PLAN_AUTO_PANE=0 disables it. | [owner](../../harness/runtime/install_options.py#L926) |
| `plan.pane_mode` | choice | `auto` | auto, bottom, split-only, window, off | UPL |  | CHAOS_ENGINE_PLAN_PANE_MODE | Plan pane mode: auto, bottom, split-only, window, or off. | [owner](../../harness/runtime/install_options.py#L938) |
| `dry_run` | bool | `false` |  |  | -n, --dry-run |  | Print the plan and write nothing. | [owner](../../harness/runtime/install_options.py#L950) |
| `yes` | bool | `false` |  |  | --yes, --no-input |  | Do not prompt. CI=1 and a non-interactive stdin imply this. | [owner](../../harness/runtime/install_options.py#L951) |
| `json` | bool | `false` |  |  | --json |  | One JSON document on stdout. | [owner](../../harness/runtime/install_options.py#L952) |
| `if_changed` | bool | `false` |  |  | --if-changed |  | No-op when the installed overlay already matches the source. | [owner](../../harness/runtime/install_options.py#L953) |
| `force` | bool | `false` |  |  | --force |  | Replace edited CE-owned files without copying them. This is not --mode replace. | [owner](../../harness/runtime/install_options.py#L954) |
| `include_local` | bool | `false` |  |  | --include-local |  | With --mode replace, also remove personal *.local files. | [owner](../../harness/runtime/install_options.py#L955) |
| `allow_dirty` | bool | `false` |  |  | --allow-dirty |  | With --mode replace, allow uncommitted changes to instruction files. | [owner](../../harness/runtime/install_options.py#L956) |
| `force_replace_source_tree` | bool | `false` |  |  | --force-replace-source-tree |  | Allow --mode replace in the ChaosEngine or SHAFT_ENGINE source tree. | [owner](../../harness/runtime/install_options.py#L957) |
| `no_user_hooks` | bool | `false` |  |  | --no-user-hooks |  | Install user-level instructions and the skill, but no guard hooks. | [owner](../../harness/runtime/install_options.py#L958) |
| `user_layer.hosts` | list | `[]` | claude, codex, grok, gemini, copilot, opencode, cursor, antigravity, grok-bot, openbot | U | --user-hosts | CHAOS_ENGINE_USER_HOSTS | Hosts to wire at user level. Also CHAOS_ENGINE_USER_HOSTS. | [owner](../../harness/runtime/install_options.py#L959) |
| `user_layer.hooks` | list | `[]` | claude, codex, grok, gemini, copilot, opencode, cursor, antigravity, grok-bot, openbot, none | U | --user-hooks | CHAOS_ENGINE_USER_HOOKS | Hosts to wire hooks for at user level, or none. Also CHAOS_ENGINE_USER_HOOKS. | [owner](../../harness/runtime/install_options.py#L960) |
| `identity.policy` | choice | `degrade` | degrade, strict | UPL |  | CHAOS_ENGINE_IDENTITY_POLICY | Weak-identity hook policy: degrade or strict. | [owner](../../harness/runtime/install_options.py#L961) |
| `hooks.disable_requires_owner_code` | bool | `false` |  | UP |  | CHAOS_ENGINE_HOOKS_DISABLE_OWNER_CODE | Require owner confirmation code before `hooks disable` runs. | [owner](../../harness/runtime/install_options.py#L962) |
| `plan.pane_position` | choice | `bottom` | bottom, top, right, left | UPL |  | CHAOS_ENGINE_PLAN_PANE_POSITION | Pinned plan edge: bottom, top, right, or left. | [owner](../../harness/runtime/install_options.py#L963) |
| `plan.pane_rows` | int | `10` |  | UPL |  | CHAOS_ENGINE_PLAN_PANE_ROWS | Initial rows for bottom/top plan pane (4-40, 0 auto). | [owner](../../harness/runtime/install_options.py#L964) |
| `plan.pane_size` | int | `0` |  | UPL |  | CHAOS_ENGINE_PLAN_PANE_SIZE | Plan pane rows (bottom/top) or cols (right/left); 0 auto. | [owner](../../harness/runtime/install_options.py#L965) |
| `git.branch_prefixes` | list | `('ChaosEngine/',)` |  | PL |  | CHAOS_ENGINE_BRANCH_PREFIXES | Allowed branch prefixes for agentic PRs (default: ChaosEngine/). | [owner](../../harness/runtime/install_options.py#L966) |
| `git.promotion_branches` | list | `[]` |  | PL |  | CHAOS_ENGINE_PROMOTION_BRANCHES | Release/promotion branch names exempt from PR prefix & lighter body checks. | [owner](../../harness/runtime/install_options.py#L967) |

## Dynamic add-on flags

These `--with-<addon>` and `--without-<addon>` flags are parsed from unknown arguments. They are not all on `install.py install --help`.

- `--with-design-skills` / `--without-design-skills`
- `--with-course-studio` / `--without-course-studio`
- `--with-artcraft-suite` / `--without-artcraft-suite`
- `--with-job-search` / `--without-job-search`
- `--with-owned-channel-comms` / `--without-owned-channel-comms`
- `--with-secure-by-design` / `--without-secure-by-design`
- `--with-shaft-engine-users` / `--without-shaft-engine-users`
- `--with-shaft-core-developers` / `--without-shaft-core-developers`

## Environment-only variables

Names read by code and not declared as a catalog env. Class `user`, then `maint`.

| Name | Class | Type | Default | Values | Opt | Effect | Source |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `CE_ALLOW_BOX_LOCAL_AGENCY` | user | str | `unset` |  | opt-in | Set to 1 to allow the local-agency box path. | [owner](../../harness/skills/local-agency/scripts/require_rog_freetoken.py#L24) |
| `CE_HOOK_DAEMON` | user | str | `unset` | 1 | opt-in | Set to 1 to answer hook payloads from the session worker. | [owner](../../harness/hooks/hook_daemon.py#L116) |
| `CE_HOOK_DAEMON_SOCK` | user | str | `unset` |  | value | Unix socket path for the hook worker. Defaults to the session socket. | [owner](../../harness/hooks/hook_daemon.py#L118) |
| `CE_HOOK_SESSION` | user | str | `unset` |  | value | Session id used to name the hook worker socket. | [owner](../../harness/hooks/hook_daemon.py#L119) |
| `CE_HOOK_TRACE` | user | str | `unset` |  | value | unknown — see read site | [owner](../../harness/hooks/launch.py#L396) |
| `CE_OPENCODE_GUARD_TIMEOUT_MS` | user | str | `unset` |  | value | unknown — see read site | [owner](../../harness/runtime/hook_surfaces.py#L210) |
| `CE_OPENCODE_PYTHON` | user | str | `unset` |  | value | unknown — see read site | [owner](../../harness/runtime/hook_surfaces.py#L216) |
| `CE_OWNER_EMAIL` | user | str | `unset` |  | value | unknown — see read site | [owner](../../harness/runtime/commit_identity.py#L188) |
| `CE_OWNER_IDENTITY` | user | str | `unset` |  | value | unknown — see read site | [owner](../../harness/runtime/commit_identity.py#L184) |
| `CE_OWNER_NAME` | user | str | `unset` |  | value | unknown — see read site | [owner](../../harness/runtime/commit_identity.py#L187) |
| `CE_SAME_ROOT_LIMIT` | user | int | `2` | >= 1 | value | Repeat threshold before surefire-watch terminates Surefire JVM with exit 5 (#664) | [owner](../../harness/packs/java/maven_tools.py#L1) |
| `CHAOS_ALLOW_MAIN_PUSH` | user | str | `unset` | 1, true, yes, on | opt-in | Allows a direct push to main or master while secret scanning still runs. | [owner](../../harness/runtime/secret_guard.py#L876) |
| `CHAOS_ENGINE_ADDON_PATHS` | user | str | `unset` |  | value | unknown — see read site | [owner](../../harness/runtime/addon_catalog.py#L34) |
| `CHAOS_ENGINE_ALLOW_DOWNGRADE` | user | bool | `0` | 0\|1 | opt-in | Allow installing an older ChaosEngine version over a newer installed version. | [owner](../../harness/runtime/install_options.py#L1) |
| `CHAOS_ENGINE_ALLOW_LINKED_WORKTREE` | user | str | `unset` |  | value | unknown — see read site | [owner](../../install.py#L8905) |
| `CHAOS_ENGINE_ALLOW_MISSING_EVAL` | user | str | `unset` |  | opt-out | Set to 1 to skip the eval-parity check. | [owner](../../harness/runtime/silent_verify.py#L126) |
| `CHAOS_ENGINE_ALLOW_NON_PROJECT` | user | bool | `0` | 0\|1 | opt-in | Allow project-scoped installs in directories without git or project markers. | [owner](../../harness/runtime/install_options.py#L1) |
| `CHAOS_ENGINE_APPLY_UPDATE` | user | str | `unset` |  | value | unknown — see read site | [owner](../../harness/hooks/lifecycle.py#L471) |
| `CHAOS_ENGINE_BACKUP_MAX_MB` | user | int | `50` | MiB >= 1 | value | Maximum MiB allowed for a scoped pre-install backup snapshot before refusing. | [owner](../../harness/runtime/install_backup.py#L1191) |
| `CHAOS_ENGINE_BUILD_DSL` | user | bool | `0` | 0\|1 | opt-in | Initialize and build the ChaosBrain Product & Business DSL layer for the target project after verify. | [owner](../../harness/runtime/install_options.py#L276) |
| `CHAOS_ENGINE_CLIENT_NAME_DENYLIST` | user | str | `unset` |  | value | unknown — see read site | [owner](../../bootstrap.py#L1058) |
| `CHAOS_ENGINE_CLIENT_PROBE_TIMEOUT` | user | str | `30` | positive seconds | value | Timeout in seconds for host CLI probe before failure (larger default on Windows; #477-C). | [owner](../../harness/runtime/hosts_parts/01.py#L469) |
| `CHAOS_ENGINE_COMPACT_REACK` | user | bool | `0` | 0\|1 | opt-in | Set to 1 to reset entrypoint ack on duplicate SessionStart (compaction). | [owner](../../harness/hooks/lifecycle.py#L673) |
| `CHAOS_ENGINE_CONTEXT_WINDOW` | user | int | `unset` | positive integer tokens | value | Explicit context-window size in tokens used before host config or loopback /props detection (#495 REQ-1). | [owner](../../harness/runtime/context_budget.py#L42) |
| `CHAOS_ENGINE_DEBUG` | user | str | `unset` |  | value | unknown — see read site | [owner](../../bootstrap.py#L7669) |
| `CHAOS_ENGINE_DRAFT_SKILL_PRS` | user | str | `unset` |  | opt-in | Set to 1, with the CLI opt-in, to allow a draft skill pull request. | [owner](../../harness/runtime/draft_skill_pr.py#L28) |
| `CHAOS_ENGINE_ENFORCE_PLAN_APPROVAL` | user | str | `0` | 0, 1, true, yes, on | opt-in | When 1, true, yes, or on, a stateful write is denied until the current plan revision is approved with a one-use owner code. Default stays off. | [owner](../../harness/runtime/plan_gate.py#L21) |
| `CHAOS_ENGINE_ENFORCE_RESEARCH_RECEIPT` | user | str | `unset` |  | opt-in | Set to a truthy value to require a research receipt before mutation. | [owner](../../harness/hooks/guard.py#L3873) |
| `CHAOS_ENGINE_EXECUTION_MODE` | user | str | `single` | single, orchestrated | opt-in | Override delivery execution mode (single default allows direct edits; orchestrated requires delegation receipt). | [owner](../../harness/hooks/delegation_gate.py#L1096) |
| `CHAOS_ENGINE_EXTERNAL_BRAIN` | user | string | `` | directory path | user | Root directory of an external shared ecosystem brain (checked against manifest.json excludedPaths and hrsd-* firewall before confirmed retrospective writeback). | [owner](../../harness/runtime/chaosbrain_heal.py#L1) |
| `CHAOS_ENGINE_FILE_ISSUE` | user | str | `unset` |  | value | unknown — see read site | [owner](../../bootstrap.py#L1174) |
| `CHAOS_ENGINE_FORCE_PATH_DIRS` | user | str | `unset` | 1 | opt-in | Set to 1 to treat the Homebrew and ~/.local/bin directories as present for the macOS PATH prepend. | [owner](../../harness/hooks/launch.js#L190) |
| `CHAOS_ENGINE_GRAPHIFY_NO_CLUSTER` | user | str | `unset` | 1 | opt-in | Set to 1 to extract Graphify without clustering. | [owner](../../harness/runtime/stores_parts/01.py#L260) |
| `CHAOS_ENGINE_HOOKS` | user | str | `unset` | off | opt-out | Set to off to disable all ChaosEngine user-layer hooks immediately. | [owner](../../harness/hooks/launch.py#L786) |
| `CHAOS_ENGINE_HOOKS_DISABLE_OWNER_CODE` | user | bool | `0` | 0, 1 | opt-in | Require owner confirmation token before `tool.py hooks disable` runs. | [owner](../../harness/runtime/hooks_cli.py#L92) |
| `CHAOS_ENGINE_HYPERLINKS` | user | str | `unset` |  | value | unknown — see read site | [owner](../../bootstrap.py#L845) |
| `CHAOS_ENGINE_IDENTITY_POLICY` | user | str | `degrade` | degrade, strict | value | Weak-identity hook policy: degrade (user-scope default) or strict. | [owner](../../harness/runtime/identity_audit.py#L157) |
| `CHAOS_ENGINE_INSTALL_SCOPE` | user | str | `project` |  | value | Host install scope stamped on the host receipt. Unset means project. | [owner](../../installer/install_parts/03.py#L1160) |
| `CHAOS_ENGINE_JSON` | user | str | `unset` |  | value | unknown — see read site | [owner](../../bootstrap.py#L790) |
| `CHAOS_ENGINE_KEEP_BACKUP` | user | bool | `0` | 0\|1 | opt-in | Preserve the scoped pre-install backup directory after a successful install. | [owner](../../harness/runtime/install_options.py#L1) |
| `CHAOS_ENGINE_LEARNING_PREAUTHORIZED` | user | str | `unset` | 1 | opt-in | Set to 1 to allow a Learning Session to file issues. | [owner](../../harness/hooks/session_scratch.py#L574) |
| `CHAOS_ENGINE_LOCAL_RUNTIME_SERVICE` | user | str | `unset` | path to JSON service fixture | value | Optional path to supervised local runtime service status JSON (#483). | [owner](../../harness/skills/local-runtimes/scripts/local-openai-compat/budget.py#L1) |
| `CHAOS_ENGINE_LOOPBACK_URL` | user | url | `unset` | http://127.0.0.1:<port> or http://localhost:<port> | value | Optional loopback base URL for read-only /props n_ctx detection and KV probe (#495 REQ-1/REQ-6). | [owner](../../harness/runtime/context_budget.py#L92) |
| `CHAOS_ENGINE_MANAGED_PYTHON_VERSION` | user | str | `unset` |  | value | Python version uv installs on Windows. Default 3.12. | [owner](../../install.ps1#L371) |
| `CHAOS_ENGINE_MEMORY` | user | str | `unset` | 0\|off\|disabled | opt-out | Override or disable configured memory store pointer during offline retrieval (#700). | [owner](../../harness/runtime/retrieve_parts/00.py#L887) |
| `CHAOS_ENGINE_MEMPALACE_BACKEND` | user | str | `unset` | hybrid, chromadb, sqlite_exact | value | Palace backend. hybrid, chromadb, or sqlite_exact. | [owner](../../harness/runtime/stores_parts/00.py#L195) |
| `CHAOS_ENGINE_MEMPALACE_MINE_CODE` | user | str | `unset` | 0 | opt-in | Set to 0 to keep raw source out of MemPalace. | [owner](../../harness/runtime/corpus_split.py#L21) |
| `CHAOS_ENGINE_MODEL_SLOTS` | user | str | `unset` | JSON object or path | value | Defers store refresh while a local slot is processing. JSON or a path to JSON. | [owner](../../harness/runtime/stores_parts/01.py#L910) |
| `CHAOS_ENGINE_NO_INPUT` | user | str | `unset` |  | value | unknown — see read site | [owner](../../bootstrap.py#L3535) |
| `CHAOS_ENGINE_OPENCODE_WINDOWS_MIRROR` | user | str | `unset` | 1 | opt-in | Set to 1 to force OpenCode `.opencode/skills/` mirror on non-Windows hosts (#893). | [owner](../../harness/runtime/user_layer.py#L1324) |
| `CHAOS_ENGINE_ORG_HUB` | user | str | `unset` | off | opt-out | Set to off to disable organization lessons hub sync and proposals. | [owner](../../harness/runtime/org_lessons_parts/constants.py#L49) |
| `CHAOS_ENGINE_OVERWRITE_EDITS` | user | bool | `0` | 0\|1 | opt-in | Overwrite user edits on ChaosEngine-owned files during upgrade instead of preserving them. | [owner](../../harness/runtime/hosts_parts/06.py#L579) |
| `CHAOS_ENGINE_OWNER_FINISH_GOAL` | user | str | `unset` |  | value | unknown — see read site | [owner](../../harness/runtime/task_ledger.py#L101) |
| `CHAOS_ENGINE_PLAN_TASK` | user | str | `session` | [A-Za-z0-9_.-]{1,96} | value | Delegation plan task id. Invalid or empty values become session. | [owner](../../harness/hooks/delegation_gate.py#L1646) |
| `CHAOS_ENGINE_PLATFORM` | user | str | `unset` |  | value | Overrides process.platform for the macOS PATH prepend. | [owner](../../harness/hooks/launch.js#L188) |
| `CHAOS_ENGINE_PLAYWRIGHT_MCP_VERSION` | user | str | `unset` |  | value | Playwright MCP package version. Default 0.0.28. | [owner](../../harness/runtime/mcp_cli_config.py#L23) |
| `CHAOS_ENGINE_PROBE_TIMEOUT_SECONDS` | user | str | `30` | positive seconds | value | Timeout in seconds for account dependency probes before one retry. | [owner](../../harness/runtime/dependencies_parts/00.py#L76) |
| `CHAOS_ENGINE_QUIET` | user | str | `unset` |  | value | unknown — see read site | [owner](../../bootstrap.py#L172) |
| `CHAOS_ENGINE_RELEASE_FEED` | user | str | `unset` |  | value | unknown — see read site | [owner](../../harness/hooks/lifecycle.py#L434) |
| `CHAOS_ENGINE_RELEASE_VERSION` | user | str | `unset` |  | value | unknown — see read site | [owner](../../harness/hooks/lifecycle.py#L435) |
| `CHAOS_ENGINE_REVIEW_CAP_LIFT` | user | str | `unset` |  | opt-in | Owner lift of the two-review cap. | [owner](../../harness/hooks/delegation_gate.py#L23) |
| `CHAOS_ENGINE_SHAFT_AUTO_TOOLS` | user | bool | `unset` | 1\|0 | value | When 1, allow automatic SHAFT agentic tool provisioning (shaft-cli and shaft-mcp) even in CI; when 0, skip automatic SHAFT toolchain provisioning. | [owner](../../harness/packs/shaft/sync.py#L1) |
| `CHAOS_ENGINE_SHAFT_FORCE` | user | bool | `unset` | 1\|0 | opt-in | When 1, bypass the O(1) per-project SHAFT provisioning sentinel and re-verify toolchain installation. | [owner](../../harness/packs/shaft/provision.py#L1) |
| `CHAOS_ENGINE_SIGNIFICANCE_CAPTURE` | user | str | `unset` |  | opt-in | Set to 1 to capture significance. | [owner](../../harness/runtime/significance.py#L241) |
| `CHAOS_ENGINE_SKIP_CHAOSBRAIN_HEAL` | user | str | `unset` | 1 | opt-out | Set to 1 to skip first-prompt ChaosBrain 4-pillar self-heal in entry_gate (#892). | [owner](../../harness/hooks/entry_gate.py#L342) |
| `CHAOS_ENGINE_SKIP_UPDATE_CHECK` | user | str | `unset` | 1 | opt-out | Set to 1 to skip unpinned live SessionStart release update checks (used by isolated test workers). | [owner](../../harness/hooks/lifecycle.py#L632) |
| `CHAOS_ENGINE_SKIP_WORKER_ENTRY` | user | str | `unset` | 1 | opt-in | Set to 1 to skip the compact worker entry. | [owner](../../harness/hooks/delegation_gate.py#L1524) |
| `CHAOS_ENGINE_SMALL_WINDOW_THRESHOLD` | user | int | `256000` | positive integer tokens | value | Threshold below which small-window context-budget mode turns on automatically (#495 REQ-1). | [owner](../../harness/runtime/context_budget.py#L34) |
| `CHAOS_ENGINE_STORE_MAX_WALL_SECONDS` | user | int | `7200` | seconds >= 1 | value | Upper wall-clock safety ceiling for long-running active MemPalace/Graphify refreshes (#697). | [owner](../../harness/runtime/stores_parts/00.py#L1492) |
| `CHAOS_ENGINE_STORE_WALL_SECONDS` | user | int | `900` | seconds >= 1 | value | Base wall-clock budget extended while a store refresh/mine command makes forward progress (#697). | [owner](../../harness/runtime/stores_parts/00.py#L1487) |
| `CHAOS_ENGINE_TOKEN_BUDGET` | user | choice | `balanced` | ultra-lean, lean, balanced, deep | value | Selects ultra-lean (alias lean), balanced (default), or deep. | [owner](../../harness/hooks/lifecycle.py#L69) |
| `CHAOS_ENGINE_TOOL_INSTALL_TIMEOUT` | user | int | `900` | positive seconds | value | Seconds allowed for an npm or tool install. Default is 900. A positive integer overrides it. | [owner](../../harness/runtime/dependencies_parts/04.py#L1014) |
| `CHAOS_ENGINE_UPSTREAM_REPO` | user | str | `unset` |  | value | unknown — see read site | [owner](../../harness/hooks/session_scratch.py#L254) |
| `CHAOS_ENGINE_USER_HOOKS` | user | csv | `unset` |  | value | Hosts to wire hooks for at user scope, or none. | [owner](../../harness/runtime/user_layer.py#L890) |
| `CHAOS_ENGINE_USER_LAUNCH` | user | str | `unset` |  | value | OpenCode user-layer launch script. Unset uses the installed user launch path. | [owner](../../harness/runtime/user_layer.py#L240) |
| `CHAOS_ENGINE_VERBOSE` | user | str | `unset` |  | value | unknown — see read site | [owner](../../bootstrap.py#L218) |
| `CHAOS_ENGINE_WITHOUT` | user | str | `unset` | comma-separated component ids | opt-out | Comma-separated component names to turn off. | [owner](../../harness/runtime/install_config.py#L348) |
| `CHAOS_ENGINE_WRITER_HEALTH` | user | str | `unset` | JSON object or path | value | Skips writer launch when health is not the local rung. JSON or a path to JSON. | [owner](../../harness/skills/local-agency/scripts/dispatch.py#L1348) |
| `CHAOS_RADIO_SILENCE` | user | str | `unset` | 1, true, full | opt-in | Blocks owner-visible status when set to 1, true, or full. | [owner](../../harness/runtime/radio_silence.py#L7) |
| `CE_NEUTRAL_TERMS_FILE` | maint | str | `unset` |  | value | unknown — see read site | [owner](../../addons/job-search/scripts/check_abstraction.py#L24) |
| `CE_ROG_CHECKOUT` | maint | str | `unset` |  | value | unknown — see read site | [owner](../../harness/skills/local-agency/scripts/require_rog_freetoken.py#L23) |
| `CHAOS_BACKUPS_WATCH_PATH` | maint | str | `unset` |  | value | unknown — see read site | [owner](../../harness/runtime/backups_watch.py#L242) |
| `CHAOS_BACKUP_WORKSPACES` | maint | str | `unset` |  | value | unknown — see read site | [owner](../../harness/runtime/delete_guard.py#L5556) |
| `CHAOS_CHECKPOINTS_DIR` | maint | str | `unset` |  | value | unknown — see read site | [owner](../../harness/runtime/progress_log.py#L25) |
| `CHAOS_DELETE_ACK` | maint | str | `unset` |  | value | unknown — see read site | [owner](../../harness/runtime/delete_guard.py#L94) |
| `CHAOS_ENGINE_ALLOW_LEGACY_RECEIPT` | maint | str | `unset` | 1 | opt-in | Allow session-scoped delegation_gate.live_receipts() callers to fall back to legacy shared root-level receipts when no scoped receipt exists (#992). | [owner](../../harness/hooks/delegation_gate.py#L505) |
| `CHAOS_ENGINE_CONSENT_PATH` | maint | str | `unset` |  | value | unknown — see read site | [owner](../../harness/runtime/learning_session.py#L237) |
| `CHAOS_ENGINE_DISABLE_T3` | maint | str | `unset` | 1 | opt-in | Set non-empty to disable process-fingerprint T3 identity fallback. | [owner](../../harness/runtime/session_identity.py#L322) |
| `CHAOS_ENGINE_DRY_RUN` | maint | str | `unset` |  | value | unknown — see read site | [owner](../../bootstrap.py#L5405) |
| `CHAOS_ENGINE_EVIDENCE_BRANCH` | maint | str | `unset` |  | value | unknown — see read site | [owner](../../harness/runtime/mobile_retro.py#L65) |
| `CHAOS_ENGINE_EVIDENCE_BUILD_ID` | maint | str | `unset` |  | value | unknown — see read site | [owner](../../harness/runtime/mobile_retro.py#L59) |
| `CHAOS_ENGINE_FORCE` | maint | str | `unset` |  | value | unknown — see read site | [owner](../../bootstrap.py#L5404) |
| `CHAOS_ENGINE_GRAPHIFY_OUT` | maint | str | `unset` |  | value | unknown — see read site | [owner](../../harness/hooks/retrieve_justification.py#L229) |
| `CHAOS_ENGINE_HOOK_LATENCY_N` | maint | str | `30` |  | value | Sample count for scripts/ci/hook_latency.py. | [owner](../../scripts/ci/hook_latency.py#L209) |
| `CHAOS_ENGINE_INSTALL_URL` | maint | str | `unset` |  | value | unknown — see read site | [owner](../../install.sh#L105) |
| `CHAOS_ENGINE_JOBS_DIR` | maint | str | `unset` |  | value | unknown — see read site | [owner](../../harness/runtime/jobs.py#L45) |
| `CHAOS_ENGINE_LAUNCH_JS_DIRECT` | maint | str | `unset` | 1 | opt-in | Force Node hook launcher direct JS path in parity tests (#696). | [owner](../../harness/hooks/launch.js#L697) |
| `CHAOS_ENGINE_LOCAL_CLONE` | maint | str | `unset` |  | value | unknown — see read site | [owner](../../bootstrap.py#L169) |
| `CHAOS_ENGINE_MAVEN_REPO_LOCAL` | maint | str | `unset` | directory path | value | Shared Maven local repository path injected via MAVEN_OPTS=-Dmaven.repo.local=... inside isolated installer-contract cells (#999). | [owner](../../scripts/ci/installer_contract_cell.py#L407) |
| `CHAOS_ENGINE_MEMPALACE` | maint | str | `unset` |  | value | unknown — see read site | [owner](../../harness/runtime/hosts.py#L1043) |
| `CHAOS_ENGINE_OWNER_CONFIRM_TOKEN` | maint | str | `unset` |  | value | Owner confirmation token used when hooks.disable_requires_owner_code is enabled. | [owner](../../harness/runtime/hooks_cli.py#L110) |
| `CHAOS_ENGINE_PLAN_MUX` | maint | str | `unset` |  | value | Active in-terminal frozen-pane PTY multiplexer session token set for child shells (#756). | [owner](../../harness/runtime/plan_pane.py#L121) |
| `CHAOS_ENGINE_PLAN_TERMINAL_KEY` | maint | str | `unset` |  | value | Explicit terminal-tab or pane isolation key scoping active plan bindings and watch sentinels. | [owner](../../harness/runtime/plan_pane.py#L217) |
| `CHAOS_ENGINE_PREREQ_DISK_PATH` | maint | str | `unset` |  | value | unknown — see read site | [owner](../../harness/runtime/task_ledger.py#L692) |
| `CHAOS_ENGINE_PRIMARY` | maint | str | `unset` |  | value | unknown — see read site | [owner](../../harness/runtime/delete_guard.py#L4617) |
| `CHAOS_ENGINE_PROBE_TTY` | maint | bool | `0` | 0\|1 | value | When 1, allows plan_pane terminal-key resolution to probe the live controlling TTY even when given an isolated mapping env. | [owner](../../harness/runtime/plan_pane.py#L231) |
| `CHAOS_ENGINE_SHAFT_FIXTURE_ORIGIN` | maint | str | `unset` |  | value | unknown — see read site | [owner](../../harness/packs/shaft/sync.py#L55) |
| `CHAOS_ENGINE_SHAFT_LOCK_TIMEOUT` | maint | str | `30` | float seconds | value | Override bounded lock wait timeout in seconds for concurrent SHAFT cache and provisioning operations. | [owner](../../harness/packs/shaft/sync.py#L1) |
| `CHAOS_ENGINE_SHIM_INTERPRETER` | maint | str | `unset` |  | value | unknown — see read site | [owner](../../install.ps1#L508) |
| `CHAOS_ENGINE_SPEC_DIR` | maint | str | `unset` |  | value | unknown — see read site | [owner](../../harness/runtime/task_ledger.py#L847) |
| `CHAOS_ENGINE_STORE_REGISTRY` | maint | str | `unset` |  | value | unknown — see read site | [owner](../../harness/runtime/stores.py#L238) |
| `CHAOS_ENGINE_TASKS_DIR` | maint | str | `unset` |  | value | unknown — see read site | [owner](../../harness/runtime/task_ledger.py#L116) |
| `CHAOS_ENGINE_TOOL_PY` | maint | str | `unset` | path | value | Explicit user-scope tool.py CLI entrypoint path emitted by hooks and store hints (#748). | [owner](../../harness/runtime/user_paths.py#L304) |
| `CHAOS_ENGINE_USER_OVERLAY` | maint | str | `unset` | path | value | Overrides the project-relative user-overlay directory in tests and isolated probes (#753). | [owner](../../harness/runtime/user_overlay.py#L53) |
| `CHAOS_ENGINE_WT_WINDOW` | maint | str | `0` |  | value | Override Windows Terminal window target passed to `wt -w` when spawning a plan watch pane. | [owner](../../harness/runtime/plan_pane.py#L690) |
| `CHAOS_PROGRESS_LOG` | maint | str | `unset` |  | value | unknown — see read site | [owner](../../harness/runtime/progress_log.py#L8) |
| `CHAOS_YT_EXPECTED_AUTHORS` | maint | str | `unset` |  | value | unknown — see read site | [owner](../../harness/runtime/delete_guard.py#L121) |
| `CHAOS_YT_VERIFIED_DELETE` | maint | str | `unset` |  | value | unknown — see read site | [owner](../../harness/runtime/delete_guard.py#L114) |

## Internal variables

The harness sets these itself. They are not owner switches.

| Name | Effect | Why internal | Source |
| --- | --- | --- | --- |
| `CE_OPENCODE_IDLE_COOLDOWN_MS` | Base cooldown in milliseconds between OpenCode idle continuation prompts (#495 REQ-5). | Set by the harness, not an owner switch. | [owner](../../harness/runtime/hook_surfaces.py#L417) |
| `CHAOS_AGENT_ID` | see read site | Set by the harness, not an owner switch. | [owner](../../harness/runtime/backups_watch.py#L33) |
| `CHAOS_ENGINE_ARGV_ONLY` | see read site | Set by the harness, not an owner switch. | [owner](../../bootstrap.py#L8060) |
| `CHAOS_ENGINE_BOOT_TIME` | see read site | Set by the harness, not an owner switch. | [owner](../../harness/runtime/task_ledger.py#L109) |
| `CHAOS_ENGINE_BRAND_SHOWN` | see read site | Set by the harness, not an owner switch. | [owner](../../bootstrap.py#L2692) |
| `CHAOS_ENGINE_CHECK_PAYLOAD_FRESHNESS` | Allow SessionStart payload-freshness notice checks during pytest/unittest test runs. | Set by the harness, not an owner switch. | [owner](../../harness/hooks/lifecycle.py#L694) |
| `CHAOS_ENGINE_CONFIG_HOME` | see read site | Set by the harness, not an owner switch. | [owner](../../harness/runtime/install_config.py#L95) |
| `CHAOS_ENGINE_COPY_PROMPT` | see read site | Set by the harness, not an owner switch. | [owner](../../bootstrap.py#L7520) |
| `CHAOS_ENGINE_DERIVED_VERSION` | see read site | Set by the harness, not an owner switch. | [owner](../../bootstrap.py#L1672) |
| `CHAOS_ENGINE_DISABLE_THERMAL_GUARD` | Set to 1 to disable CPU thermal throttling during MemPalace fast-mine (#801). | Set by the harness, not an owner switch. | [owner](../../harness/runtime/mempalace_fast_mine.py#L169) |
| `CHAOS_ENGINE_EFFECTIVE_IDENTITY_POLICY` | Internal resolved identity policy propagated from launch.py to kernel/guard. | Set by the harness, not an owner switch. | [owner](../../harness/hooks/launch.py#L820) |
| `CHAOS_ENGINE_FIXTURE_ORIGIN` | see read site | Set by the harness, not an owner switch. | [owner](../../bootstrap.py#L5134) |
| `CHAOS_ENGINE_HEADER_SHOWN` | Deduplicates the Scope header row in bootstrap when set by a wrapper; CHAOS_ENGINE_BRAND_SHOWN=1 suppresses the visual logo mark. | Set by the harness, not an owner switch. | [owner](../../installer/bootstrap_parts/02.py#L1) |
| `CHAOS_ENGINE_HOOK_EVENT` | see read site | Set by the harness, not an owner switch. | [owner](../../harness/hooks/launch.py#L66) |
| `CHAOS_ENGINE_HOOK_LAYER` | Select project vs user hook layer for launch and lifecycle. | Set by the harness, not an owner switch. | [owner](../../harness/hooks/launch.py#L596) |
| `CHAOS_ENGINE_HOOK_PAYLOAD` | see read site | Set by the harness, not an owner switch. | [owner](../../harness/hooks/launch.py#L23) |
| `CHAOS_ENGINE_HOOK_SOURCE` | see read site | Set by the harness, not an owner switch. | [owner](../../harness/runtime/hosts.py#L5526) |
| `CHAOS_ENGINE_HOST_CONFIG` | Optional explicit host config path for read-only context-window detection (#495 REQ-1). | Set by the harness, not an owner switch. | [owner](../../harness/runtime/context_budget.py#L61) |
| `CHAOS_ENGINE_INSTALL_SESSION_ID` | Override the per-run session ID (YYYYMMDDTHHMMSSZ-<hex>) used to name installer logs, failure reports, traces, and prompts. | Set by the harness, not an owner switch. | [owner](../../installer/bootstrap.py#L1) |
| `CHAOS_ENGINE_JOB` | see read site | Set by the harness, not an owner switch. | [owner](../../harness/runtime/jobs.py#L44) |
| `CHAOS_ENGINE_JOB_RUN` | see read site | Set by the harness, not an owner switch. | [owner](../../harness/runtime/jobs.py#L43) |
| `CHAOS_ENGINE_LOOP_PROMPT` | Re-trigger prompt exported by `tool.py loop` to headless outer-loop workers (#495 REQ-5). | Set by the harness, not an owner switch. | [owner](../../evals/experiments/small-window-ab/run_experiment.py#L436) |
| `CHAOS_ENGINE_MINE_NICE` | POSIX scheduling priority applied to MemPalace fast-mine workers (#801). | Set by the harness, not an owner switch. | [owner](../../harness/runtime/mempalace_fast_mine.py#L86) |
| `CHAOS_ENGINE_MINE_WORKERS` | Worker thread cap exported to BLAS/OMP/Rayon during MemPalace fast-mine (#801). | Set by the harness, not an owner switch. | [owner](../../harness/runtime/mempalace_fast_mine.py#L81) |
| `CHAOS_ENGINE_PARENT_SESSION_ID` | Parent session identifier inherited by delegated subagent hooks when the child session ID lacks an inline :agent: suffix. | Set by the harness, not an owner switch. | [owner](../../harness/hooks/delegation_gate.py#L315) |
| `CHAOS_ENGINE_PLAN_` | Prefix for CHAOS_ENGINE_PLAN_* terminal/pane env vars forwarded across hook_daemon (#903). | Set by the harness, not an owner switch. | [owner](../../harness/hooks/hook_daemon.py#L33) |
| `CHAOS_ENGINE_PROJECT_DIR` | Preserves caller project root when tool.py retrieve delegates to the shared user-layer payload (#701). | Set by the harness, not an owner switch. | [owner](../../harness/runtime/repo_layout.py#L255) |
| `CHAOS_ENGINE_PROTECTED_CHECKOUTS` | see read site | Set by the harness, not an owner switch. | [owner](../../harness/hooks/guard_parts/03.py#L1519) |
| `CHAOS_ENGINE_PROTECTED_GROK_HOME` | see read site | Set by the harness, not an owner switch. | [owner](../../harness/runtime/grok_lean_config.py#L459) |
| `CHAOS_ENGINE_PROTECTED_GROK_HOME_LOG` | see read site | Set by the harness, not an owner switch. | [owner](../../harness/runtime/grok_lean_config.py#L472) |
| `CHAOS_ENGINE_PYTHON_PROBE_ONLY` | see read site | Set by the harness, not an owner switch. | [owner](../../install.sh#L387) |
| `CHAOS_ENGINE_REEXEC_PY` | Internal sentinel preventing duplicate Python 3.14 re-exec loops in launch.py (#720). | Set by the harness, not an owner switch. | [owner](../../harness/hooks/launch.py#L570) |
| `CHAOS_ENGINE_RESOLVED_IDENTITY` | Internal resolved session identity <tier>:<id> from launch.py. | Set by the harness, not an owner switch. | [owner](../../harness/hooks/launch.py#L806) |
| `CHAOS_ENGINE_RESOLVE_ONLY` | see read site | Set by the harness, not an owner switch. | [owner](../../install.ps1#L540) |
| `CHAOS_ENGINE_RETRIEVE` | see read site | Set by the harness, not an owner switch. | [owner](../../tool.py#L868) |
| `CHAOS_ENGINE_RUN_RECEIPT` | see read site | Set by the harness, not an owner switch. | [owner](../../harness/runtime/session_token_usage.py#L260) |
| `CHAOS_ENGINE_SCRATCH_DIR` | Extra scratch directory outside the repo exempt from Graphify impact receipts. | Set by the harness, not an owner switch. | [owner](../../harness/hooks/retrieve_justification_parts/01.py#L403) |
| `CHAOS_ENGINE_SESSION_ID` | see read site | Set by the harness, not an owner switch. | [owner](../../harness/hooks/retrieve_justification.py#L483) |
| `CHAOS_ENGINE_SESSION_WORKTREE` | see read site | Set by the harness, not an owner switch. | [owner](../../harness/runtime/session_logs.py#L19) |
| `CHAOS_ENGINE_STATE_DIR` | see read site | Set by the harness, not an owner switch. | [owner](../../harness/runtime/user_paths.py#L69) |
| `CHAOS_ENGINE_TEST_REPO_GUARD` | see read site | Set by the harness, not an owner switch. | [owner](../../harness/runtime/stores.py#L2118) |
| `CHAOS_ENGINE_THERMAL_PAUSE_C` | CPU temperature threshold in Celsius that pauses MemPalace fast-mine (#801). | Set by the harness, not an owner switch. | [owner](../../harness/runtime/mempalace_fast_mine.py#L173) |
| `CHAOS_ENGINE_THERMAL_RESUME_C` | CPU temperature threshold in Celsius where MemPalace fast-mine resumes (#801). | Set by the harness, not an owner switch. | [owner](../../harness/runtime/mempalace_fast_mine.py#L174) |
| `CHAOS_ENGINE_TOKEN` | Token value scrubbed from probe stderr tails before writing failure reports. | Set by the harness, not an owner switch. | [owner](../../harness/runtime/dependencies_parts/00.py#L116) |
| `CHAOS_ENGINE_USER_HOME` | see read site | Set by the harness, not an owner switch. | [owner](../../harness/runtime/user_paths.py#L29) |
| `CHAOS_ENGINE_USER_PATHS` | see read site | Set by the harness, not an owner switch. | [owner](../../harness/packs/java/installer.py#L453) |
| `CHAOS_ENGINE_USER_PAYLOAD` | see read site | Set by the harness, not an owner switch. | [owner](../../harness/hooks/launch.py#L527) |
| `CHAOS_ENGINE_USER_RECEIPT` | Override the user-receipt.json path inspected by update_check.payload_freshness_notice(). | Set by the harness, not an owner switch. | [owner](../../harness/runtime/update_check.py#L339) |
| `CHAOS_SESSION_CONTAINMENT_ROOTS` | see read site | Set by the harness, not an owner switch. | [owner](../../harness/runtime/delete_guard.py#L66) |
| `CHAOS_SESSION_CREATED_MANIFEST` | see read site | Set by the harness, not an owner switch. | [owner](../../harness/runtime/delete_guard.py#L63) |
| `CHAOS_SESSION_MANIFEST_HMAC` | see read site | Set by the harness, not an owner switch. | [owner](../../harness/runtime/delete_guard.py#L65) |
| `CHAOS_SESSION_WORKTREE` | see read site | Set by the harness, not an owner switch. | [owner](../../harness/hooks/retrieve_justification.py#L1701) |
| `CODEX_THREAD_ID` | Codex host thread identifier used as T0 session identity. | Set by the harness, not an owner switch. | [owner](../../harness/runtime/session_identity.py#L30) |
| `OPENCODE_SESSION_ID` | OpenCode host session identifier used as T0 session identity. | Set by the harness, not an owner switch. | [owner](../../harness/runtime/session_identity.py#L31) |
