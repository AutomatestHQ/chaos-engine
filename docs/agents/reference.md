# ChaosEngine agent reference

Version 1.20261218.7.

## Settings

| Key | Default | Flag or env | Source |
| --- | --- | --- | --- |
|`source.repository`|`AutomatestHQ/chaos-engine`|CHAOS_ENGINE_REPOSITORY|[owner](../../harness/runtime/install_options.py#L127)|
|`source.ref`|`main`|--branch|[owner](../../harness/runtime/install_options.py#L138)|
|`source.version`|`latest`|--version|[owner](../../harness/runtime/install_options.py#L151)|
|`source.channel`|`main`|--channel|[owner](../../harness/runtime/install_options.py#L164)|
|`network.offline`|`false`|--offline|[owner](../../harness/runtime/install_options.py#L178)|
|`network.bundle`|``|--from-bundle|[owner](../../harness/runtime/install_options.py#L193)|
|`network.ca_bundle`|``|--ca-bundle|[owner](../../harness/runtime/install_options.py#L207)|
|`network.use_gh_token`|`true`|CHAOS_ENGINE_GH_AUTH|[owner](../../harness/runtime/install_options.py#L221)|
|`install.scope`|`user`|--scope|[owner](../../harness/runtime/install_options.py#L232)|
|`install.optimize`|`true`|--no-optimize|[owner](../../harness/runtime/install_options.py#L249)|
|`install.migrate_to_user`|`false`|--migrate-to-user|[owner](../../harness/runtime/install_options.py#L262)|
|`install.build_dsl`|`false`|--build-dsl, --init-dsl|[owner](../../harness/runtime/install_options.py#L278)|
|`install.distribution`|`portable`|--distribution|[owner](../../harness/runtime/install_options.py#L294)|
|`install.git_visibility`|`tracked`|--consumer, --tracked|[owner](../../harness/runtime/install_options.py#L307)|
|`instructions.mode`|`merge`|--mode|[owner](../../harness/runtime/install_options.py#L325)|
|`instructions.placement`|`top`|--instructions-placement|[owner](../../harness/runtime/install_options.py#L343)|
|`hosts.enabled`|`[]`|--hosts|[owner](../../harness/runtime/install_options.py#L357)|
|`hosts.infer`|`true`|--no-infer-hosts|[owner](../../harness/runtime/install_options.py#L372)|
|`hosts.portable_files`|`all`|--portable-hosts|[owner](../../harness/runtime/install_options.py#L387)|
|`hosts.grok.lean_skills`|`false`|--lean-grok-skills|[owner](../../harness/runtime/install_options.py#L401)|
|`hosts.register_plugins`|`true`|--no-register-plugins|[owner](../../harness/runtime/install_options.py#L416)|
|`components.memory`|`true`|--without-memory, --with-memory|[owner](../../harness/runtime/install_options.py#L32)|
|`components.mempalace`|`true`|--without-mempalace, --with-mempalace|[owner](../../harness/runtime/install_options.py#L33)|
|`components.graphify`|`true`|--without-graphify, --with-graphify|[owner](../../harness/runtime/install_options.py#L34)|
|`components.ponytail`|`true`|--without-ponytail, --with-ponytail|[owner](../../harness/runtime/install_options.py#L35)|
|`components.caveman`|`true`|--without-caveman, --with-caveman|[owner](../../harness/runtime/install_options.py#L36)|
|`components.icm-architect`|`true`|--without-icm-architect, --with-icm-architect|[owner](../../harness/runtime/install_options.py#L37)|
|`addons.enabled`|`[]`|CHAOS_ENGINE_ADDONS|[owner](../../harness/runtime/install_options.py#L432)|
|`addons.auto_detect`|`true`|--no-auto-addons|[owner](../../harness/runtime/install_options.py#L445)|
|`packs.shaft_skills_version`|`auto`|--shaft-skills-version|[owner](../../harness/runtime/install_options.py#L460)|
|`packs.post_install`|`true`|--skip-pack-post-install|[owner](../../harness/runtime/install_options.py#L473)|
|`mcp.publish`|`false`|--with-mcp, --without-mcp|[owner](../../harness/runtime/install_options.py#L488)|
|`mcp.servers`|`[]`|--mcp-servers|[owner](../../harness/runtime/install_options.py#L505)|
|`mcp.maven_tools.enabled`|`false`|--with-maven-tools|[owner](../../harness/runtime/install_options.py#L520)|
|`mcp.maven_tools.mode`|`native`|--maven-tools-mode|[owner](../../harness/runtime/install_options.py#L535)|
|`provision.tools`|`true`|--skip-tools|[owner](../../harness/runtime/install_options.py#L549)|
|`provision.prerequisites`|`auto`|--skip-prerequisites|[owner](../../harness/runtime/install_options.py#L564)|
|`paths.modify_user_path`|`true`|--no-modify-path|[owner](../../harness/runtime/install_options.py#L580)|
|`paths.bin_dir`|``|--bin-dir|[owner](../../harness/runtime/install_options.py#L595)|
|`paths.cache_dir`|``|CHAOS_ENGINE_CACHE_DIR|[owner](../../harness/runtime/install_options.py#L609)|
|`paths.data_dir`|``|CHAOS_ENGINE_USER_DIR|[owner](../../harness/runtime/install_options.py#L620)|
|`cache.max_mb`|`0`|CHAOS_ENGINE_CACHE_MAX_MB|[owner](../../harness/runtime/install_options.py#L631)|
|`edits.policy`|`copy-aside`|--keep-edits|[owner](../../harness/runtime/install_options.py#L642)|
|`backups.keep`|`20`|--backup-keep|[owner](../../harness/runtime/install_options.py#L658)|
|`git_hooks.secret_guard`|`true`|--no-secret-guard|[owner](../../harness/runtime/install_options.py#L672)|
|`locks.project_wait_seconds`|`30`|CHAOS_ENGINE_LOCK_WAIT_SECONDS|[owner](../../harness/runtime/install_options.py#L687)|
|`hooks.guard_wait_ms`|`60000`|CHAOS_ENGINE_GUARD_WAIT_MS|[owner](../../harness/runtime/install_options.py#L698)|
|`stores.schedule`|`true`|--no-store-schedule|[owner](../../harness/runtime/install_options.py#L709)|
|`stores.schedule_at`|`03:15`|CHAOS_ENGINE_STORE_SCHEDULE_AT|[owner](../../harness/runtime/install_options.py#L724)|
|`stores.refresh_on_session`|`true`|CHAOS_ENGINE_STORE_REFRESH|[owner](../../harness/runtime/install_options.py#L735)|
|`stores.stall_seconds`|`120`|CHAOS_ENGINE_STALL_SECONDS|[owner](../../harness/runtime/install_options.py#L746)|
|`stores.graphify.extra_ignore`|`[]`||[owner](../../harness/runtime/install_options.py#L757)|
|`stores.mempalace.mine`|``|CHAOS_ENGINE_MEMPALACE_MINE|[owner](../../harness/runtime/install_options.py#L767)|
|`stores.mempalace.full`|``|CHAOS_ENGINE_MEMPALACE_FULL|[owner](../../harness/runtime/install_options.py#L778)|
|`stores.mempalace.collection`|``|CHAOS_ENGINE_MEMPALACE_COLLECTION|[owner](../../harness/runtime/install_options.py#L789)|
|`session.resume_stale_days`|`7`|CHAOS_ENGINE_RESUME_STALE_DAYS|[owner](../../harness/runtime/install_options.py#L800)|
|`ui.interactive`|`false`|--interactive|[owner](../../harness/runtime/install_options.py#L811)|
|`ui.verbosity`|`normal`|-q, --quiet, --verbose|[owner](../../harness/runtime/install_options.py#L824)|
|`ui.color`|`auto`|--color|[owner](../../harness/runtime/install_options.py#L840)|
|`ui.ascii`|`false`|--ascii|[owner](../../harness/runtime/install_options.py#L854)|
|`overlay.path`|`.chaos-engine-user`||[owner](../../harness/runtime/install_options.py#L869)|
|`overlay.commit`|`false`||[owner](../../harness/runtime/install_options.py#L878)|
|`overlay.vault_mode`|`true`||[owner](../../harness/runtime/install_options.py#L887)|
|`freshness.maxAgeDays`|`30`||[owner](../../harness/runtime/install_options.py#L896)|
|`plan.sticky_comment`|`false`||[owner](../../harness/runtime/install_options.py#L905)|
|`plan.sticky_checklist`|`true`|CHAOS_ENGINE_STICKY_CHECKLIST|[owner](../../harness/runtime/install_options.py#L915)|
|`plan.auto_pane`|`true`|CHAOS_ENGINE_PLAN_AUTO_PANE|[owner](../../harness/runtime/install_options.py#L927)|
|`plan.pane_mode`|`auto`|CHAOS_ENGINE_PLAN_PANE_MODE|[owner](../../harness/runtime/install_options.py#L939)|
|`dry_run`|`false`|-n, --dry-run|[owner](../../harness/runtime/install_options.py#L951)|
|`yes`|`false`|--yes, --no-input|[owner](../../harness/runtime/install_options.py#L952)|
|`json`|`false`|--json|[owner](../../harness/runtime/install_options.py#L953)|
|`if_changed`|`false`|--if-changed|[owner](../../harness/runtime/install_options.py#L954)|
|`force`|`false`|--force|[owner](../../harness/runtime/install_options.py#L955)|
|`include_local`|`false`|--include-local|[owner](../../harness/runtime/install_options.py#L956)|
|`allow_dirty`|`false`|--allow-dirty|[owner](../../harness/runtime/install_options.py#L957)|
|`force_replace_source_tree`|`false`|--force-replace-source-tree|[owner](../../harness/runtime/install_options.py#L958)|
|`no_user_hooks`|`false`|--no-user-hooks|[owner](../../harness/runtime/install_options.py#L959)|
|`user_layer.hosts`|`[]`|--user-hosts|[owner](../../harness/runtime/install_options.py#L960)|
|`user_layer.hooks`|`[]`|--user-hooks|[owner](../../harness/runtime/install_options.py#L961)|
|`identity.policy`|`degrade`|CHAOS_ENGINE_IDENTITY_POLICY|[owner](../../harness/runtime/install_options.py#L962)|
|`hooks.disable_requires_owner_code`|`false`|CHAOS_ENGINE_HOOKS_DISABLE_OWNER_CODE|[owner](../../harness/runtime/install_options.py#L963)|
|`plan.pane_position`|`bottom`|CHAOS_ENGINE_PLAN_PANE_POSITION|[owner](../../harness/runtime/install_options.py#L964)|
|`plan.pane_rows`|`10`|CHAOS_ENGINE_PLAN_PANE_ROWS|[owner](../../harness/runtime/install_options.py#L965)|
|`plan.pane_size`|`0`|CHAOS_ENGINE_PLAN_PANE_SIZE|[owner](../../harness/runtime/install_options.py#L966)|
|`git.branch_prefixes`|`('ChaosEngine/',)`|CHAOS_ENGINE_BRANCH_PREFIXES|[owner](../../harness/runtime/install_options.py#L967)|
|`git.promotion_branches`|`[]`|CHAOS_ENGINE_PROMOTION_BRANCHES|[owner](../../harness/runtime/install_options.py#L968)|

## Environment

Full text: [settings](../reference/settings.md).

| Name | Class | Opt | Default | Effect | Source |
| --- | --- | --- | --- | --- | --- |
|`ANTIGRAVITY_HOME`|user|value|`unset`|Override base direc…|[owner](../../harness/runtime/learn_traces.py#L294)|
|`CE_ALLOW_BOX_LOCAL_AGENCY`|user|opt-in|`unset`|Set to 1 to allow t…|[owner](../../harness/skills/local-agency/scripts/require_rog_freetoken.py#L24)|
|`CE_HOOKS_DISABLED`|user|opt-out|`unset`|Disable ChaosEngine…|[owner](../../harness/hooks/launch.py#L966)|
|`CE_HOOK_DAEMON`|user|opt-in|`unset`|Set to 1 to answer…|[owner](../../harness/hooks/hook_daemon.py#L516)|
|`CE_HOOK_DAEMON_SOCK`|user|value|`unset`|Unix socket path fo…|[owner](../../harness/hooks/hook_daemon.py#L519)|
|`CE_HOOK_SESSION`|user|value|`unset`|Session id used to…|[owner](../../harness/hooks/hook_daemon.py#L518)|
|`CE_HOOK_TRACE`|user|value|`unset`|Write hook dispatch…|[owner](../../harness/hooks/launch.py#L1010)|
|`CE_OPENCODE_GUARD_TIMEOUT_MS`|user|value|`unset`|Timeout in millisec…|[owner](../../harness/runtime/hook_surfaces.py#L211)|
|`CE_OPENCODE_PYTHON`|user|value|`unset`|Explicit Python exe…|[owner](../../harness/runtime/hook_surfaces.py#L217)|
|`CE_OWNER_EMAIL`|user|value|`unset`|Expected owner comm…|[owner](../../harness/runtime/commit_identity.py#L194)|
|`CE_OWNER_IDENTITY`|user|value|`unset`|Combined owner comm…|[owner](../../harness/runtime/commit_identity.py#L190)|
|`CE_OWNER_NAME`|user|value|`unset`|Expected owner comm…|[owner](../../harness/runtime/commit_identity.py#L193)|
|`CE_SAME_ROOT_LIMIT`|user|value|`2`|Repeat threshold be…|[owner](../../harness/packs/java/maven_tools.py#L1491)|
|`CHAOSHUB_ALLOW_LOOPBACK_HTTP`|user|opt-in|`0`|When 1, allow plain…|[owner](../../harness/runtime/chaoshub_sync.py#L17)|
|`CHAOSHUB_RECORD_MODEL_ID`|user|opt-in|`0`|When 1, allow sessi…|[owner](../../harness/runtime/session_token_usage.py#L27)|
|`CHAOSHUB_TOKEN_FILE`|user|value|`unset`|Explicit path to a…|[owner](../../harness/runtime/chaoshub_sync.py#L17)|
|`CHAOSHUB_URL`|user|opt-in|`unset`|Base URL enabling o…|[owner](../../harness/runtime/chaoshub_sync.py#L17)|
|`CHAOS_ALLOW_MAIN_PUSH`|user|opt-in|`unset`|Allows a direct pus…|[owner](../../harness/runtime/secret_guard.py#L988)|
|`CHAOS_CONTROL_HTTP_URL`|user|value|`unset`|Optional loopback H…|[owner](../../addons/chaos-control/scripts/chaos_ctl.py#L41)|
|`CHAOS_ENGINE_ADDON_PATHS`|user|value|`unset`|Search path list fo…|[owner](../../harness/runtime/addon_catalog.py#L34)|
|`CHAOS_ENGINE_ALLOW_DOWNGRADE`|user|opt-in|`0`|Allow installing an…|[owner](../../installer/bootstrap_parts/05.py#L780)|
|`CHAOS_ENGINE_ALLOW_LINKED_WORKTREE`|user|value|`unset`|Set to 1 to allow i…|[owner](../../installer/install_parts/06.py#L70)|
|`CHAOS_ENGINE_ALLOW_MISSING_EVAL`|user|opt-out|`unset`|Set to 1 to skip th…|[owner](../../harness/runtime/silent_verify.py#L129)|
|`CHAOS_ENGINE_ALLOW_NON_PROJECT`|user|opt-in|`0`|Allow project-scope…|[owner](../../installer/bootstrap_parts/05.py#L779)|
|`CHAOS_ENGINE_APPLY_UPDATE`|user|value|`unset`|Set to 1 to apply a…|[owner](../../harness/hooks/lifecycle.py#L656)|
|`CHAOS_ENGINE_BACKUP_MAX_MB`|user|value|`50`|Maximum MiB allowed…|[owner](../../harness/runtime/install_backup.py#L621)|
|`CHAOS_ENGINE_BUILD_DSL`|user|opt-in|`0`|Initialize and buil…|[owner](../../installer/bootstrap_parts/06.py#L560)|
|`CHAOS_ENGINE_CLIENT_NAME_DENYLIST`|user|value|`unset`|Comma-separated cli…|[owner](../../installer/bootstrap_parts/00.py#L1236)|
|`CHAOS_ENGINE_CLIENT_PROBE_TIMEOUT`|user|value|`30`|Timeout in seconds…|[owner](../../harness/runtime/hosts_parts/01.py#L466)|
|`CHAOS_ENGINE_COMMIT_GATE_MODE`|user|value|`enforce`|Commit gate mode fo…|[owner](../../harness/runtime/pre_done_review.py#L1468)|
|`CHAOS_ENGINE_COMPACT_REACK`|user|opt-in|`0`|Set to 1 to reset e…|[owner](../../harness/hooks/lifecycle.py#L873)|
|`CHAOS_ENGINE_CONTEXT_WINDOW`|user|value|`unset`|Explicit context-wi…|[owner](../../harness/runtime/context_budget.py#L229)|
|`CHAOS_ENGINE_DEBUG`|user|value|`unset`|Set to 1 to enable…|[owner](../../installer/bootstrap_parts/06.py#L21)|
|`CHAOS_ENGINE_DRAFT_SKILL_PRS`|user|opt-in|`unset`|Set to 1, with the…|[owner](../../harness/runtime/draft_skill_pr.py#L39)|
|`CHAOS_ENGINE_ENFORCE_PLAN_APPROVAL`|user|opt-in|`0`|When 1, true, yes,…|[owner](../../harness/runtime/plan_gate.py#L25)|
|`CHAOS_ENGINE_ENFORCE_RESEARCH_RECEIPT`|user|opt-in|`unset`|Set to a truthy val…|[owner](../../harness/hooks/guard_parts/02.py#L1987)|
|`CHAOS_ENGINE_EXECUTION_MODE`|user|opt-in|`single`|Override delivery e…|[owner](../../harness/hooks/delegation_gate_parts/01.py#L449)|
|`CHAOS_ENGINE_EXTERNAL_BRAIN`|user|value|``|Root directory of a…|[owner](../../harness/runtime/chaosbrain_heal.py#L755)|
|`CHAOS_ENGINE_FILE_ISSUE`|user|value|`unset`|Set to 1 to enable…|[owner](../../installer/bootstrap_parts/00.py#L1369)|
|`CHAOS_ENGINE_FORCE_PATH_DIRS`|user|opt-in|`unset`|Set to 1 to treat t…|[owner](../../harness/hooks/launch.js#L246)|
|`CHAOS_ENGINE_FORCE_REPROVISION`|owner|opt-in|`unset`|Set to 1 to force d…|[owner](../../harness/runtime/dependencies_parts/04.py#L1517)|
|`CHAOS_ENGINE_GRAPHIFY_NO_CLUSTER`|user|opt-in|`unset`|Set to 1 to extract…|[owner](../../harness/runtime/stores_parts/01.py#L497)|
|`CHAOS_ENGINE_HOOKS`|user|opt-out|`unset`|Set to off to disab…|[owner](../../harness/hooks/launch.js#L398)|
|`CHAOS_ENGINE_HOOKS_DISABLE_OWNER_CODE`|user|opt-in|`0`|Require owner confi…|[owner](../../harness/runtime/hooks_cli.py#L90)|
|`CHAOS_ENGINE_HYPERLINKS`|user|value|`unset`|Set 0 or 1 to disab…|[owner](../../installer/bootstrap_parts/00.py#L1024)|
|`CHAOS_ENGINE_IDENTITY_POLICY`|user|value|`degrade`|Weak-identity hook…|[owner](../../harness/hooks/kernel_parts/01.py#L338)|
|`CHAOS_ENGINE_INSTALL_SCOPE`|user|value|`project`|Host install scope…|[owner](../../installer/install_parts/03.py#L1206)|
|`CHAOS_ENGINE_JSON`|user|value|`unset`|Set to 1 to emit ma…|[owner](../../installer/bootstrap_parts/00.py#L496)|
|`CHAOS_ENGINE_KEEP_BACKUP`|user|opt-in|`0`|Preserve the scoped…|[owner](../../installer/bootstrap_parts/05.py#L697)|
|`CHAOS_ENGINE_LEARNING_PREAUTHORIZED`|user|opt-in|`unset`|Set to 1 to allow a…|[owner](../../harness/hooks/session_scratch.py#L629)|
|`CHAOS_ENGINE_LOCAL_RUNTIME_SERVICE`|user|value|`unset`|Optional path to su…|[owner](../../harness/skills/local-runtimes/scripts/local-openai-compat/budget.py#L476)|
|`CHAOS_ENGINE_LOOPBACK_URL`|user|value|`unset`|Optional loopback b…|[owner](../../harness/runtime/context_budget.py#L174)|
|`CHAOS_ENGINE_MANAGED_PYTHON_VERSION`|user|value|`unset`|Python version uv i…|[owner](../../install.ps1#L664)|
|`CHAOS_ENGINE_MEMORY`|user|opt-out|`unset`|Override or disable…|[owner](../../harness/runtime/retrieve_parts/00.py#L905)|
|`CHAOS_ENGINE_MEMPALACE_BACKEND`|user|value|`unset`|Palace backend. hyb…|[owner](../../harness/runtime/stores_parts/00.py#L292)|
|`CHAOS_ENGINE_MEMPALACE_MINE_CODE`|user|opt-in|`unset`|Set to 0 to keep ra…|[owner](../../harness/runtime/corpus_split.py#L33)|
|`CHAOS_ENGINE_MODEL_SLOTS`|user|value|`unset`|Defers store refres…|[owner](../../harness/runtime/stores_parts/01.py#L1462)|
|`CHAOS_ENGINE_NO_INPUT`|user|value|`unset`|Set to 1 to disable…|[owner](../../installer/bootstrap_parts/02.py#L1775)|
|`CHAOS_ENGINE_NO_OPTIMIZE`|owner|opt-in|`unset`|Set to 1 to skip th…|[owner](../../installer/bootstrap_parts/05.py#L223)|
|`CHAOS_ENGINE_OPENCODE_WINDOWS_MIRROR`|user|opt-in|`unset`|Set to 1 to force O…|[owner](../../harness/runtime/user_layer.py#L1366)|
|`CHAOS_ENGINE_ORG_HUB`|user|opt-out|`unset`|Set to off to disab…|[owner](../../harness/runtime/org_lessons_parts/constants.py#L49)|
|`CHAOS_ENGINE_OVERWRITE_EDITS`|user|opt-in|`0`|Overwrite user edit…|[owner](../../installer/bootstrap_parts/05.py#L781)|
|`CHAOS_ENGINE_OWNER_FINISH_GOAL`|user|value|`unset`|Goal string unlocki…|[owner](../../harness/runtime/task_ledger.py#L112)|
|`CHAOS_ENGINE_PLAN_TASK`|user|value|`session`|Delegation plan tas…|[owner](../../harness/hooks/delegation_gate_parts/03.py#L128)|
|`CHAOS_ENGINE_PLATFORM`|user|value|`unset`|Overrides process.p…|[owner](../../harness/hooks/launch.js#L244)|
|`CHAOS_ENGINE_PLAYWRIGHT_MCP_VERSION`|user|value|`unset`|Playwright MCP pack…|[owner](../../harness/runtime/mcp_cli_config.py#L29)|
|`CHAOS_ENGINE_PROBE_TIMEOUT_SECONDS`|user|value|`30`|Timeout in seconds…|[owner](../../harness/runtime/dependencies_parts/00.py#L87)|
|`CHAOS_ENGINE_PROJECT_ROOT`|user|value|`unset`|Override the detect…|[owner](../../harness/hooks/reflection.py#L1330)|
|`CHAOS_ENGINE_QUIET`|user|value|`unset`|Set to 1 to reduce…|[owner](../../installer/bootstrap_parts/00.py#L229)|
|`CHAOS_ENGINE_RELEASE_FEED`|user|value|`unset`|Override URL for up…|[owner](../../harness/hooks/lifecycle.py#L606)|
|`CHAOS_ENGINE_RELEASE_VERSION`|user|value|`unset`|Pin target release…|[owner](../../harness/hooks/lifecycle.py#L607)|
|`CHAOS_ENGINE_REVIEW_CAP_LIFT`|user|opt-in|`unset`|Owner lift of the t…|[owner](../../harness/hooks/delegation_gate_parts/00.py#L107)|
|`CHAOS_ENGINE_SHAFT_AUTO_TOOLS`|user|value|`unset`|When 1, allow autom…|[owner](../../harness/packs/shaft/sync.py#L1240)|
|`CHAOS_ENGINE_SHAFT_FORCE`|user|opt-in|`unset`|When 1, bypass the…|[owner](../../harness/packs/shaft/provision.py#L195)|
|`CHAOS_ENGINE_SIGNIFICANCE_CAPTURE`|user|opt-in|`unset`|Set to 1 to capture…|[owner](../../harness/runtime/significance.py#L243)|
|`CHAOS_ENGINE_SKIP_CHAOSBRAIN_HEAL`|user|opt-out|`unset`|Set to 1 to skip fi…|[owner](../../harness/hooks/entry_gate.py#L346)|
|`CHAOS_ENGINE_SKIP_UPDATE_CHECK`|user|opt-out|`unset`|Set to 1 to skip un…|[owner](../../harness/hooks/lifecycle.py#L647)|
|`CHAOS_ENGINE_SKIP_WORKER_ENTRY`|user|opt-in|`unset`|Set to 1 to skip th…|[owner](../../harness/hooks/delegation_gate_parts/02.py#L1005)|
|`CHAOS_ENGINE_SMALL_WINDOW_THRESHOLD`|user|value|`256000`|Threshold below whi…|[owner](../../harness/runtime/context_budget.py#L61)|
|`CHAOS_ENGINE_STORE_MAX_WALL_SECONDS`|user|value|`7200`|Upper wall-clock sa…|[owner](../../harness/runtime/stores_parts/00.py#L1805)|
|`CHAOS_ENGINE_STORE_WALL_SECONDS`|user|value|`900`|Base wall-clock bud…|[owner](../../harness/runtime/stores_parts/00.py#L1800)|
|`CHAOS_ENGINE_TICKET`|user|value|`unset`|Explicit ticket key…|[owner](../../harness/runtime/task_ledger.py#L185)|
|`CHAOS_ENGINE_TOKEN_BUDGET`|user|value|`balanced`|Selects ultra-lean…|[owner](../../harness/hooks/lifecycle.py#L116)|
|`CHAOS_ENGINE_TOOL_INSTALL_TIMEOUT`|user|value|`900`|Seconds allowed for…|[owner](../../harness/runtime/dependencies_parts/04.py#L1014)|
|`CHAOS_ENGINE_TRACE`|user|opt-in|`off`|Opt-in local sessio…|[owner](../../harness/runtime/trace_recorder.py#L17)|
|`CHAOS_ENGINE_UPSTREAM_REPO`|user|value|`unset`|Override upstream o…|[owner](../../harness/hooks/session_scratch.py#L347)|
|`CHAOS_ENGINE_USER_HOOKS`|user|value|`unset`|Hosts to wire hooks…|[owner](../../installer/install_parts/07.py#L1726)|
|`CHAOS_ENGINE_USER_LAUNCH`|user|value|`unset`|OpenCode user-layer…|[owner](../../harness/runtime/user_layer.py#L441)|
|`CHAOS_ENGINE_VERBOSE`|user|value|`unset`|Set to 1 to emit fu…|[owner](../../installer/bootstrap_parts/00.py#L273)|
|`CHAOS_ENGINE_WITHOUT`|user|opt-out|`unset`|Comma-separated com…|[owner](../../harness/runtime/install_config.py#L389)|
|`CHAOS_ENGINE_WRITER_HEALTH`|user|value|`unset`|Skips writer launch…|[owner](../../harness/skills/local-agency/scripts/dispatch.py#L1414)|
|`CHAOS_RADIO_SILENCE`|user|opt-in|`unset`|Blocks owner-visibl…|[owner](../../harness/runtime/radio_silence.py#L7)|
|`CHAOS_UNATTENDED`|user|opt-in|`0`|When 1, expire AG-U…|[owner](../../harness/runtime/agui_stream.py#L290)|
|`CURSOR_HOME`|user|value|`unset`|Override base direc…|[owner](../../harness/runtime/learn_traces.py#L293)|
|`OPENCODE_HOME`|user|value|`unset`|Override base direc…|[owner](../../harness/runtime/learn_traces.py#L291)|

## Keywords

Full text: [keywords](../reference/keywords.md).

| Phrase | Kind | Enforced by | Effect | Source |
| --- | --- | --- | --- | --- |
|`--allow-cloud`|owner-phrase|prose|Allows the OmniRoute cl…|[owner](../../harness/references/execution-workflows.md#L1)|
|`babysit and merge it when green`|owner-phrase|prose|Selects the watch, fix,…|[owner](../../harness/references/work-github-playbook.md#L1)|
|`blocking: unverifiable`|status-token|prose|The only allowed stop w…|[owner](../../harness/skills/chaos-engine/SKILL.md#check-and-deliver)|
|`CE_BRIEF_LOCATORS:`|brief-marker|code|Closing line that lists…|[owner](../../harness/skills/local-agency/scripts/design_turn_gate.py#L11)|
|`ce_load: required`|brief-marker|code|A local worker brief mu…|[owner](../../harness/skills/local-agency/scripts/worker_ce_entry.py#L24)|
|`delegate`|owner-phrase|code|Selects a writer. The r…|[owner](../../harness/hooks/delegation_gate.py#L1)|
|`delegate card`|brief-marker|prose|Short card a dispatched…|[owner](../../harness/references/delegate-card.md#L1)|
|`deliver`|owner-phrase|prose|Keep going until the in…|[owner](../../harness/references/execution-workflows.md#L1)|
|`do not merge`|owner-phrase|code|Counts as out of scope…|[owner](../../harness/hooks/guard_parts/00.py#L274)|
|`Done`|status-token|prose|Say Done only after the…|[owner](../../harness/skills/pre-done-self-review/SKILL.md#L1)|
|`HALT`|status-token|prose|Named stop that ends de…|[owner](../../harness/references/execution-workflows.md#L1)|
|`ICM this`|owner-phrase|prose|Routes to the advisory…|[owner](../../harness/runtime/harness_index.py#L161)|
|`Learning Session`|ritual|code|Required after every fi…|[owner](../../harness/hooks/guard_parts/00.py#L252)|
|`NEEDS-HUMAN`|status-token|prose|Human-only blocker rout…|[owner](../../harness/references/execution-workflows.md#L1)|
|`normal mode`|owner-phrase|code|Turns off both companio…|[owner](../../harness/hooks/lifecycle.py#L229)|
|`ORCHESTRATOR + PARALLEL IMPLEMENTERS`|workflow|prose|Owner opt-in for file-d…|[owner](../../harness/references/execution-workflows.md#L1)|
|`ORCHESTRATOR + SINGLE IMPLEMENTER`|workflow|prose|Default orchestrated mo…|[owner](../../harness/references/execution-workflows.md#L1)|
|`out of scope`|owner-phrase|code|Marks a named pull requ…|[owner](../../harness/hooks/guard_parts/00.py#L266)|
|`PDCA cap`|ritual|prose|At most three Plan-Do-C…|[owner](../../harness/references/delivery-cycle.md#L1)|
|`person-only attestation`|principle|prose|The agent will not sit…|[owner](../../harness/companions/ethics-card.md#L1)|
|`chaos-engine:agentic`|pr-marker|code|Marks an agentic pull r…|[owner](../../harness/hooks/guard_parts/00.py#L1270)|
|`proceed unattended`|owner-phrase|prose|Enables adaptive follow…|[owner](../../harness/references/process-owner-scrum-master.md#L1)|
|`process-owner`|role|prose|Scrum-master only when…|[owner](../../harness/references/roles.md#L1)|
|`radio silence`|mode|code|Blocks owner-visible st…|[owner](../../harness/runtime/radio_silence.py#L7)|
|`rung=free`|receipt-token|code|Delegation receipt fiel…|[owner](../../harness/hooks/delegation_gate.py#L1)|
|`retrieve: used`|receipt-token|code|Required record of the…|[owner](../../harness/hooks/guard_parts/00.py#L1)|
|`review_cap`|receipt-token|code|Two adversarial reviews…|[owner](../../harness/hooks/delegation_gate.py#L23)|
|`implementer`|role|code|Implements one bounded…|[owner](../../harness/hooks/kernel.py#L25)|
|`mechanical-helper`|role|code|Deterministic reversibl…|[owner](../../harness/hooks/kernel.py#L28)|
|`orchestrator`|role|code|Plans, synthesizes, and…|[owner](../../harness/hooks/kernel.py#L24)|
|`reviewer`|role|code|Independent read-only a…|[owner](../../harness/hooks/kernel.py#L26)|
|`tester`|role|code|Reproduces behavior and…|[owner](../../harness/hooks/kernel.py#L27)|
|`SOLO`|workflow|prose|One tightly coupled cha…|[owner](../../harness/references/execution-workflows.md#L1)|
|`explicit status request`|owner-phrase|prose|Forces a fresh poll of…|[owner](../../harness/references/execution-workflows.md#L1)|
|`step back`|principle|prose|After two failed attemp…|[owner](../../harness/identity.md#principles)|
|`stop caveman`|owner-phrase|code|Turns off the Caveman c…|[owner](../../harness/hooks/lifecycle.py#L232)|
|`stop ponytail`|owner-phrase|code|Turns off the Ponytail…|[owner](../../harness/hooks/lifecycle.py#L234)|
|`supersede`|owner-phrase|prose|Open one replacing pull…|[owner](../../harness/skills/kanban/SKILL.md#L1)|
|`tool.py entry`|owner-phrase|code|Hookless bots pass a st…|[owner](../../harness/tool.py#L486)|
|`one file`|mode|code|Triage depth selects a…|[owner](../../harness/hooks/lifecycle.py#L38)|
|`work as orchestrator`|owner-phrase|prose|Selects orchestrated mo…|[owner](../../harness/references/execution-workflows.md#L1)|
|`X-turn PDCA loop`|ritual|prose|Runs X consecutive Plan…|[owner](../../harness/references/delivery-cycle.md#x-turn-pdca-loop)|

## Status codes

| Code | Meaning | Source |
| --- | --- | --- |
|`CE_CANCELLED`|Cancelled before finish.|[owner](../../harness/hooks/kernel_parts/00.py#L1712)|
|`CE_CONFIG_INVALID`|Invalid config file.|[owner](../configuration.md#L15)|
|`CE_CONFIG_REPLACE_FROM_FILE`|replace forbidden in co…|[owner](../configuration.md#L5)|
|`CE_CONFIG_SECRET`|Secret key in config fi…|[owner](../configuration.md#L5)|
|`CE_CORE_MISSING`|Core overlay missing.|[owner](../../installer/install_parts/01.py#L609)|
|`CE_DELETE_GUARD`|Unsafe delete blocked.|[owner](../../harness/runtime/instruction_mode.py#L341)|
|`CE_DEPENDENCY_RECEIPT_MISSING`|Deps receipt missing.|[owner](../../installer/install_parts/01.py#L654)|
|`CE_DIAGNOSTIC_UNAVAILABLE`|Diagnostic data missing.|[owner](../../installer/install_parts/08.py#L834)|
|`CE_DUAL_GROK_HOOKS`|Duplicate Grok hooks.|[owner](../../installer/install_parts/05.py#L161)|
|`CE_GROK_INSPECT_FAILED`|grok inspect failed.|[owner](../../harness/runtime/hosts_parts/06.py#L1139)|
|`CE_GROK_PROJECT_UNBOUND`|Grok project hooks unbo…|[owner](../../harness/runtime/hosts_parts/06.py#L1187)|
|`CE_HOOKS_PROBE_FAILED`|Hook runtime probe fail…|[owner](../../installer/install_parts/04.py#L1622)|
|`CE_HOSTS_RECEIPT_MISSING`|Hosts receipt missing.|[owner](../../installer/install_parts/01.py#L417)|
|`CE_HOST_ADAPTER_DRIFT`|Host adapter receipt dr…|[owner](../../installer/install_parts/01.py#L690)|
|`CE_IDENTITY_DEGRADED`|Weak/missing host sessi…|[owner](../../harness/hooks/kernel_parts/01.py#L441)|
|`CE_INVALID_RULESET`|Invalid hook ruleset.|[owner](../../harness/hooks/kernel_parts/01.py#L366)|
|`CE_INVALID_TRANSITION`|Invalid lifecycle trans…|[owner](../../harness/hooks/kernel_parts/01.py#L482)|
|`CE_LIFECYCLE_STATE`|Lifecycle state error.|[owner](../../harness/hooks/kernel_parts/01.py#L740)|
|`CE_LIVESEO_WRITEOUT`|LiveSEO writeout marker.|[owner](../../addons/design-skills/scripts/liveseo_gates.py#L52)|
|`CE_MANAGED_PYTHON_MISSING`|Managed Python missing.|[owner](../../installer/install_parts/04.py#L1620)|
|`CE_MEMORY_ORIGIN_MAIN_DESYNC`|Primary HEAD != origin/…|[owner](../../harness/runtime/hosts_parts/01.py#L426)|
|`CE_MEMPALACE_UNINITIALIZED`|MemPalace uninitialized.|[owner](../../harness/runtime/hosts_parts/01.py#L325)|
|`CE_MODE_CONSUMER_CONFLICT`|--consumer conflicts re…|[owner](../../harness/runtime/instruction_mode.py#L364)|
|`CE_MODE_REPLACE_BACKUP`|Replace backup failed.|[owner](../../harness/runtime/instruction_mode.py#L402)|
|`CE_MODE_REPLACE_DIRTY`|Dirty file blocks repla…|[owner](../../harness/runtime/instruction_mode.py#L380)|
|`CE_MODE_REPLACE_NEEDS_YES`|Non-TTY replace needs -…|[owner](../../harness/runtime/instruction_mode.py#L374)|
|`CE_MODE_REPLACE_SOURCE_TREE`|Refused on source tree.|[owner](../../harness/runtime/instruction_mode.py#L367)|
|`CE_MODE_REPLACE_UNSUPPORTED`|Replace unsupported her…|[owner](../../installer/bootstrap_parts/05.py#L520)|
|`CE_MODE_RESTORE_STAMP`|Bad restore backup stam…|[owner](../../installer/install_parts/08.py#L786)|
|`CE_MODE_SCOPE_CONFLICT`|--scope user conflicts…|[owner](../../harness/runtime/instruction_mode.py#L362)|
|`CE_OK`|Event passed guards.|[owner](../../harness/hooks/kernel_parts/01.py#L429)|
|`CE_OPENBOT_SKILL_MISSING`|OpenBot skill pointer m…|[owner](../../installer/install_parts/04.py#L802)|
|`CE_RETRIEVE_DEGRADED`|Retrieve store degraded.|[owner](../../harness/runtime/overlay_match.py#L536)|
|`CE_SCOPE_USER_UNSUPPORTED`|User scope unsupported.|[owner](../../installer/bootstrap_parts/05.py#L527)|
|`CE_SCOPE_USER_WROTE_PROJECT`|User scope touched proj…|[owner](../../installer/install_parts/07.py#L1748)|
|`CE_SESSION_MISSING_STOP`|Stop missing session id.|[owner](../../harness/hooks/kernel_parts/00.py#L1740)|
|`CE_SESSION_REQUIRED`|Verified session requir…|[owner](../../harness/hooks/kernel_parts/00.py#L1730)|
|`CE_SESSION_REQUIRED_FOR_GATE`|Operation requires a ve…|[owner](../../harness/hooks/guard_parts/03.py#L2047)|
|`CE_STOP_COMPLETE`|Stop passed all gates.|[owner](../../harness/hooks/kernel_parts/00.py#L1749)|
|`CE_STOP_INCOMPLETE`|Stop gate incomplete.|[owner](../../harness/hooks/kernel_parts/01.py#L471)|
|`CE_TERMINAL_REPLAY`|Replayed terminal event.|[owner](../../harness/hooks/kernel_parts/01.py#L388)|
|`CE_TIMEOUT`|Hook timed out.|[owner](../../harness/hooks/kernel_parts/00.py#L1721)|
|`CE_UNKNOWN_EVENT`|Unknown hook event name.|[owner](../../harness/hooks/kernel_parts/01.py#L404)|
|`CE_UNKNOWN_PHASE`|Unknown lifecycle phase.|[owner](../../harness/hooks/kernel_parts/01.py#L377)|
|`CE_USER_CODEX_OVERRIDE`|Codex AGENTS.override a…|[owner](../../harness/runtime/user_layer.py#L1324)|
|`CE_WIPED_RUNTIME`|Runtime tree wiped.|[owner](../../installer/install_parts/01.py#L643)|

## Commands

Subcommands. Routes stay in the keywords glossary.

| Command | Source |
| --- | --- |
|`install`|[owner](../../installer/install_parts/06.py#L96)|
|`repair`|[owner](../../installer/install_parts/06.py#L111)|
|`status`|[owner](../../installer/install_parts/06.py#L127)|
|`doctor`|[owner](../../installer/install_parts/06.py#L127)|
|`rollback`|[owner](../../installer/install_parts/06.py#L127)|
|`uninstall`|[owner](../../installer/install_parts/06.py#L127)|
|`heal`|[owner](../../installer/install_parts/06.py#L172)|
|`addons`|[owner](../../installer/install_parts/06.py#L179)|
|`explain`|[owner](../../installer/install_parts/06.py#L184)|
|`bundle`|[owner](../../installer/install_parts/06.py#L196)|
|`cache`|[owner](../../installer/install_parts/06.py#L200)|
|`cache status`|[owner](../../installer/install_parts/06.py#L202)|
|`cache purge`|[owner](../../installer/install_parts/06.py#L204)|
|`init`|[owner](../../installer/install_parts/06.py#L208)|
|`upgrade`|[owner](../../installer/install_parts/06.py#L228)|
|`verify`|[owner](../../installer/install_parts/06.py#L241)|
|`restore-edits`|[owner](../../installer/install_parts/06.py#L243)|
|`config`|[owner](../../installer/install_parts/06.py#L246)|
|`config show`|[owner](../../installer/install_parts/06.py#L248)|
|`config path`|[owner](../../installer/install_parts/06.py#L249)|
|`config validate`|[owner](../../installer/install_parts/06.py#L250)|
|`config set`|[owner](../../installer/install_parts/06.py#L251)|
|`config migrate-paths`|[owner](../../installer/install_parts/06.py#L252)|
|`restore`|[owner](../../installer/install_parts/06.py#L268)|
|`instructions`|[owner](../../installer/install_parts/06.py#L274)|
