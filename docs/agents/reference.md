# ChaosEngine agent reference

Version 2.20261226.1.

## Settings

| Key | Default | Flag or env | Source |
| --- | --- | --- | --- |
|`source.repository`|`AutomatestHQ/chaos-engine`|CHAOS_ENGINE_REPOSITORY|[owner](../../harness/runtime/install_options.py#L113)|
|`source.ref`|`main`|--branch|[owner](../../harness/runtime/install_options.py#L124)|
|`source.version`|`latest`|--version|[owner](../../harness/runtime/install_options.py#L137)|
|`source.channel`|`main`|--channel|[owner](../../harness/runtime/install_options.py#L150)|
|`network.offline`|`false`|--offline|[owner](../../harness/runtime/install_options.py#L164)|
|`network.bundle`|``|--from-bundle|[owner](../../harness/runtime/install_options.py#L179)|
|`network.ca_bundle`|``|--ca-bundle|[owner](../../harness/runtime/install_options.py#L193)|
|`network.use_gh_token`|`true`|CHAOS_ENGINE_GH_AUTH|[owner](../../harness/runtime/install_options.py#L207)|
|`install.scope`|`user`|--scope|[owner](../../harness/runtime/install_options.py#L218)|
|`install.optimize`|`true`|--no-optimize|[owner](../../harness/runtime/install_options.py#L235)|
|`install.migrate_to_user`|`false`|--migrate-to-user|[owner](../../harness/runtime/install_options.py#L248)|
|`install.build_dsl`|`false`|--build-dsl, --init-dsl|[owner](../../harness/runtime/install_options.py#L264)|
|`install.distribution`|`portable`|--distribution|[owner](../../harness/runtime/install_options.py#L280)|
|`install.git_visibility`|`tracked`|--consumer, --tracked|[owner](../../harness/runtime/install_options.py#L293)|
|`instructions.mode`|`merge`|--mode|[owner](../../harness/runtime/install_options.py#L311)|
|`instructions.placement`|`top`|--instructions-placement|[owner](../../harness/runtime/install_options.py#L329)|
|`hosts.enabled`|`[]`|--hosts|[owner](../../harness/runtime/install_options.py#L343)|
|`hosts.infer`|`true`|--no-infer-hosts|[owner](../../harness/runtime/install_options.py#L358)|
|`hosts.portable_files`|`all`|--portable-hosts|[owner](../../harness/runtime/install_options.py#L373)|
|`hosts.grok.lean_skills`|`false`|--lean-grok-skills|[owner](../../harness/runtime/install_options.py#L387)|
|`hosts.register_plugins`|`true`|--no-register-plugins|[owner](../../harness/runtime/install_options.py#L402)|
|`components.memory`|`true`|--without-memory, --with-memory|[owner](../../harness/runtime/install_options.py#L27)|
|`components.mempalace`|`true`|--without-mempalace, --with-mempalace|[owner](../../harness/runtime/install_options.py#L28)|
|`components.graphify`|`true`|--without-graphify, --with-graphify|[owner](../../harness/runtime/install_options.py#L29)|
|`components.ponytail`|`true`|--without-ponytail, --with-ponytail|[owner](../../harness/runtime/install_options.py#L30)|
|`components.caveman`|`true`|--without-caveman, --with-caveman|[owner](../../harness/runtime/install_options.py#L31)|
|`components.icm-architect`|`true`|--without-icm-architect, --with-icm-architect|[owner](../../harness/runtime/install_options.py#L32)|
|`addons.enabled`|`[]`|CHAOS_ENGINE_ADDONS|[owner](../../harness/runtime/install_options.py#L418)|
|`addons.auto_detect`|`true`|--no-auto-addons|[owner](../../harness/runtime/install_options.py#L431)|
|`packs.shaft_skills_version`|`auto`|--shaft-skills-version|[owner](../../harness/runtime/install_options.py#L446)|
|`packs.post_install`|`true`|--skip-pack-post-install|[owner](../../harness/runtime/install_options.py#L459)|
|`mcp.publish`|`false`|--with-mcp, --without-mcp|[owner](../../harness/runtime/install_options.py#L474)|
|`mcp.servers`|`[]`|--mcp-servers|[owner](../../harness/runtime/install_options.py#L491)|
|`mcp.maven_tools.enabled`|`false`|--with-maven-tools|[owner](../../harness/runtime/install_options.py#L506)|
|`mcp.maven_tools.mode`|`native`|--maven-tools-mode|[owner](../../harness/runtime/install_options.py#L521)|
|`provision.tools`|`true`|--skip-tools|[owner](../../harness/runtime/install_options.py#L535)|
|`provision.prerequisites`|`auto`|--skip-prerequisites|[owner](../../harness/runtime/install_options.py#L550)|
|`paths.modify_user_path`|`true`|--no-modify-path|[owner](../../harness/runtime/install_options.py#L566)|
|`paths.bin_dir`|``|--bin-dir|[owner](../../harness/runtime/install_options.py#L581)|
|`paths.cache_dir`|``|CHAOS_ENGINE_CACHE_DIR|[owner](../../harness/runtime/install_options.py#L595)|
|`paths.data_dir`|``|CHAOS_ENGINE_USER_DIR|[owner](../../harness/runtime/install_options.py#L606)|
|`cache.max_mb`|`0`|CHAOS_ENGINE_CACHE_MAX_MB|[owner](../../harness/runtime/install_options.py#L617)|
|`edits.policy`|`copy-aside`|--keep-edits|[owner](../../harness/runtime/install_options.py#L628)|
|`backups.keep`|`20`|--backup-keep|[owner](../../harness/runtime/install_options.py#L644)|
|`git_hooks.secret_guard`|`true`|--no-secret-guard|[owner](../../harness/runtime/install_options.py#L658)|
|`locks.project_wait_seconds`|`30`|CHAOS_ENGINE_LOCK_WAIT_SECONDS|[owner](../../harness/runtime/install_options.py#L673)|
|`hooks.guard_wait_ms`|`60000`|CHAOS_ENGINE_GUARD_WAIT_MS|[owner](../../harness/runtime/install_options.py#L684)|
|`stores.schedule`|`true`|--no-store-schedule|[owner](../../harness/runtime/install_options.py#L695)|
|`stores.schedule_at`|`03:15`|CHAOS_ENGINE_STORE_SCHEDULE_AT|[owner](../../harness/runtime/install_options.py#L710)|
|`stores.refresh_on_session`|`true`|CHAOS_ENGINE_STORE_REFRESH|[owner](../../harness/runtime/install_options.py#L721)|
|`stores.stall_seconds`|`120`|CHAOS_ENGINE_STALL_SECONDS|[owner](../../harness/runtime/install_options.py#L732)|
|`stores.graphify.extra_ignore`|`[]`||[owner](../../harness/runtime/install_options.py#L743)|
|`stores.mempalace.mine`|``|CHAOS_ENGINE_MEMPALACE_MINE|[owner](../../harness/runtime/install_options.py#L753)|
|`stores.mempalace.full`|``|CHAOS_ENGINE_MEMPALACE_FULL|[owner](../../harness/runtime/install_options.py#L764)|
|`stores.mempalace.collection`|``|CHAOS_ENGINE_MEMPALACE_COLLECTION|[owner](../../harness/runtime/install_options.py#L775)|
|`session.resume_stale_days`|`7`|CHAOS_ENGINE_RESUME_STALE_DAYS|[owner](../../harness/runtime/install_options.py#L786)|
|`ui.interactive`|`false`|--interactive|[owner](../../harness/runtime/install_options.py#L797)|
|`ui.verbosity`|`normal`|-q, --quiet, --verbose|[owner](../../harness/runtime/install_options.py#L810)|
|`ui.color`|`auto`|--color|[owner](../../harness/runtime/install_options.py#L826)|
|`ui.ascii`|`false`|--ascii|[owner](../../harness/runtime/install_options.py#L840)|
|`overlay.path`|`.chaos-engine-user`||[owner](../../harness/runtime/install_options.py#L855)|
|`overlay.commit`|`false`||[owner](../../harness/runtime/install_options.py#L864)|
|`overlay.vault_mode`|`true`||[owner](../../harness/runtime/install_options.py#L873)|
|`freshness.maxAgeDays`|`30`||[owner](../../harness/runtime/install_options.py#L882)|
|`plan.sticky_comment`|`false`||[owner](../../harness/runtime/install_options.py#L891)|
|`plan.sticky_checklist`|`true`|CHAOS_ENGINE_STICKY_CHECKLIST|[owner](../../harness/runtime/install_options.py#L901)|
|`plan.auto_pane`|`true`|CHAOS_ENGINE_PLAN_AUTO_PANE|[owner](../../harness/runtime/install_options.py#L913)|
|`plan.pane_mode`|`auto`|CHAOS_ENGINE_PLAN_PANE_MODE|[owner](../../harness/runtime/install_options.py#L925)|
|`dry_run`|`false`|-n, --dry-run|[owner](../../harness/runtime/install_options.py#L937)|
|`yes`|`false`|--yes, --no-input|[owner](../../harness/runtime/install_options.py#L938)|
|`json`|`false`|--json|[owner](../../harness/runtime/install_options.py#L939)|
|`if_changed`|`false`|--if-changed|[owner](../../harness/runtime/install_options.py#L940)|
|`force`|`false`|--force|[owner](../../harness/runtime/install_options.py#L941)|
|`include_local`|`false`|--include-local|[owner](../../harness/runtime/install_options.py#L942)|
|`allow_dirty`|`false`|--allow-dirty|[owner](../../harness/runtime/install_options.py#L943)|
|`force_replace_source_tree`|`false`|--force-replace-source-tree|[owner](../../harness/runtime/install_options.py#L944)|
|`no_user_hooks`|`false`|--no-user-hooks|[owner](../../harness/runtime/install_options.py#L945)|
|`user_layer.hosts`|`[]`|--user-hosts|[owner](../../harness/runtime/install_options.py#L946)|
|`user_layer.hooks`|`[]`|--user-hooks|[owner](../../harness/runtime/install_options.py#L947)|
|`identity.policy`|`degrade`|CHAOS_ENGINE_IDENTITY_POLICY|[owner](../../harness/runtime/install_options.py#L948)|
|`hooks.disable_requires_owner_code`|`false`|CHAOS_ENGINE_HOOKS_DISABLE_OWNER_CODE|[owner](../../harness/runtime/install_options.py#L949)|
|`plan.pane_position`|`bottom`|CHAOS_ENGINE_PLAN_PANE_POSITION|[owner](../../harness/runtime/install_options.py#L950)|
|`plan.pane_rows`|`10`|CHAOS_ENGINE_PLAN_PANE_ROWS|[owner](../../harness/runtime/install_options.py#L951)|
|`plan.pane_size`|`0`|CHAOS_ENGINE_PLAN_PANE_SIZE|[owner](../../harness/runtime/install_options.py#L952)|
|`git.branch_prefixes`|`('ChaosEngine/',)`|CHAOS_ENGINE_BRANCH_PREFIXES|[owner](../../harness/runtime/install_options.py#L953)|
|`git.promotion_branches`|`[]`|CHAOS_ENGINE_PROMOTION_BRANCHES|[owner](../../harness/runtime/install_options.py#L954)|

## Environment

Full text: [settings](../reference/settings.md).

| Name | Class | Opt | Default | Effect | Source |
| --- | --- | --- | --- | --- | --- |
|`ANTIGRAVITY_HOME`|user|value|`unset`|Override base d…|[owner](../../harness/runtime/learn_traces.py#L249)|
|`CE_ALLOW_BOX_LOCAL_AGENCY`|user|opt-in|`unset`|Set to 1 to all…|[owner](../../harness/skills/local-agency/scripts/require_rog_freetoken.py#L18)|
|`CE_EVAL_SAFE_MODE`|user|opt-in|`unset`|Set to 1 to blo…|[owner](../../evals/eval_loader.py#L8)|
|`CE_HOOKS_DISABLED`|user|opt-out|`unset`|Disable ChaosEn…|[owner](../../harness/hooks/launch.py#L866)|
|`CE_HOOK_DAEMON`|user|opt-in|`unset`|Set to 1 to ans…|[owner](../../harness/hooks/hook_daemon.py#L1)|
|`CE_HOOK_DAEMON_SOCK`|user|value|`unset`|Unix socket pat…|[owner](../../harness/hooks/hook_daemon.py#L465)|
|`CE_HOOK_SESSION`|user|value|`unset`|Session id used…|[owner](../../harness/hooks/hook_daemon.py#L464)|
|`CE_HOOK_TRACE`|user|value|`unset`|Write hook disp…|[owner](../../harness/hooks/launch.py#L906)|
|`CE_OPENCODE_GUARD_TIMEOUT_MS`|user|value|`unset`|Timeout in mill…|[owner](../../harness/runtime/hook_surfaces.py#L177)|
|`CE_OPENCODE_PYTHON`|user|value|`unset`|Explicit Python…|[owner](../../harness/runtime/hook_surfaces.py#L182)|
|`CE_OWNER_EMAIL`|user|value|`unset`|Expected owner…|[owner](../../harness/runtime/commit_identity.py#L148)|
|`CE_OWNER_IDENTITY`|user|value|`unset`|Combined owner…|[owner](../../harness/runtime/commit_identity.py#L147)|
|`CE_OWNER_NAME`|user|value|`unset`|Expected owner…|[owner](../../harness/runtime/commit_identity.py#L148)|
|`CE_SAME_ROOT_LIMIT`|user|value|`2`|Repeat threshol…|[owner](../../harness/packs/java/maven_tools.py#L1302)|
|`CHAOSHUB_ALLOW_LOOPBACK_HTTP`|user|opt-in|`0`|When 1, allow p…|[owner](../../harness/runtime/chaoshub_sync.py#L14)|
|`CHAOSHUB_RECORD_MODEL_ID`|user|opt-in|`0`|When 1, allow s…|[owner](../../harness/runtime/session_token_usage.py#L20)|
|`CHAOSHUB_TOKEN_FILE`|user|value|`unset`|Path to 0600 Ch…|[owner](../../harness/runtime/chaoshub_sync.py#L14)|
|`CHAOSHUB_URL`|user|opt-in|`unset`|Base URL enabli…|[owner](../../harness/runtime/chaoshub_sync.py#L14)|
|`CHAOS_ALLOW_MAIN_PUSH`|user|opt-in|`unset`|Allows a direct…|[owner](../../harness/runtime/secret_guard.py#L13)|
|`CHAOS_CONTROL_HTTP_URL`|user|value|`unset`|Optional loopba…|[owner](../../addons/chaos-control-playbooks/scripts/chaos_ctl.py#L39)|
|`CHAOS_DELETE_SHELL_TIMEOUT_S`|user|value|`60`|Timeout in seco…|[owner](../../harness/runtime/delete_guard_parts/03.py#L1538)|
|`CHAOS_ENGINE_ADDON_PATHS`|user|value|`unset`|Search path lis…|[owner](../../harness/runtime/addon_catalog.py#L25)|
|`CHAOS_ENGINE_ALLOW_DOWNGRADE`|user|opt-in|`0`|Allow installin…|[owner](../../installer/bootstrap_parts/05.py#L804)|
|`CHAOS_ENGINE_ALLOW_LINKED_WORKTREE`|user|value|`unset`|Set to 1 to all…|[owner](../../installer/install_parts/06.py#L63)|
|`CHAOS_ENGINE_ALLOW_MISSING_EVAL`|user|opt-out|`unset`|Set to 1 to ski…|[owner](../../harness/runtime/silent_verify.py#L108)|
|`CHAOS_ENGINE_ALLOW_NON_PROJECT`|user|opt-in|`0`|Allow project-s…|[owner](../../installer/bootstrap_parts/05.py#L803)|
|`CHAOS_ENGINE_APPLY_UPDATE`|user|value|`unset`|Set to 1 to app…|[owner](../../harness/hooks/lifecycle.py#L557)|
|`CHAOS_ENGINE_BACKUP_MAX_MB`|user|value|`50`|Maximum MiB all…|[owner](../../harness/runtime/install_backup.py#L523)|
|`CHAOS_ENGINE_BUILD_DSL`|user|opt-in|`0`|Build ChaosBrai…|[owner](../../installer/bootstrap_parts/06.py#L570)|
|`CHAOS_ENGINE_CLIENT_NAME_DENYLIST`|user|value|`unset`|Comma-separated…|[owner](../../installer/bootstrap_parts/00.py#L1236)|
|`CHAOS_ENGINE_CLIENT_PROBE_TIMEOUT`|user|value|`30`|Timeout in seco…|[owner](../../harness/runtime/hosts_parts/01.py#L426)|
|`CHAOS_ENGINE_COMMIT_GATE_MODE`|user|value|`enforce`|Commit gate mod…|[owner](../../harness/runtime/pre_done_review.py#L1395)|
|`CHAOS_ENGINE_COMPACT_REACK`|user|opt-in|`0`|Set to 1 to res…|[owner](../../harness/hooks/lifecycle.py#L757)|
|`CHAOS_ENGINE_CONTEXT_WINDOW`|user|value|`unset`|Explicit contex…|[owner](../../harness/runtime/context_budget.py#L4)|
|`CHAOS_ENGINE_DEBUG`|user|value|`unset`|Set to 1 to ena…|[owner](../../installer/bootstrap_parts/06.py#L21)|
|`CHAOS_ENGINE_DRAFT_SKILL_PRS`|user|opt-in|`unset`|Set to 1, with…|[owner](../../harness/runtime/draft_skill_pr.py#L7)|
|`CHAOS_ENGINE_ENFORCE_PLAN_APPROVAL`|user|opt-in|`0`|When 1, true, y…|[owner](../../harness/runtime/plan_gate.py#L19)|
|`CHAOS_ENGINE_ENFORCE_RESEARCH_RECEIPT`|user|opt-in|`unset`|Set to a truthy…|[owner](../../harness/hooks/guard_parts/02.py#L1819)|
|`CHAOS_ENGINE_EXECUTION_MODE`|user|opt-in|`single`|Delivery mode:…|[owner](../../harness/hooks/delegation_gate_parts/01.py#L397)|
|`CHAOS_ENGINE_EXTERNAL_BRAIN`|user|value|``|External shared…|[owner](../../harness/runtime/chaosbrain_heal.py#L684)|
|`CHAOS_ENGINE_FILE_ISSUE`|user|value|`unset`|Set to 1 to ena…|[owner](../../installer/bootstrap_parts/00.py#L1460)|
|`CHAOS_ENGINE_FORCE_PATH_DIRS`|user|opt-in|`unset`|Set to 1 to tre…|[owner](../../harness/hooks/launch.js#L246)|
|`CHAOS_ENGINE_FORCE_REPROVISION`|owner|opt-in|`unset`|Set to 1 to for…|[owner](../../harness/runtime/dependencies_parts/04.py#L1378)|
|`CHAOS_ENGINE_FORCE_TTY`|user|opt-in|`unset`|When 1, treats…|[owner](../../harness/runtime/ce_ui.py#L642)|
|`CHAOS_ENGINE_GRAPHIFY_NO_CLUSTER`|user|opt-in|`unset`|Set to 1 to ext…|[owner](../../harness/runtime/stores_parts/01.py#L517)|
|`CHAOS_ENGINE_HOOKS`|user|opt-out|`unset`|Set to off to d…|[owner](../../harness/hooks/launch.js#L398)|
|`CHAOS_ENGINE_HOOKS_DISABLE_OWNER_CODE`|user|opt-in|`0`|Require owner c…|[owner](../../harness/runtime/hooks_cli.py#L79)|
|`CHAOS_ENGINE_HYPERLINKS`|user|value|`unset`|Set 0 or 1 to d…|[owner](../../installer/bootstrap_parts/00.py#L1049)|
|`CHAOS_ENGINE_IDENTITY_POLICY`|user|value|`degrade`|Weak-identity h…|[owner](../../harness/hooks/kernel_parts/01.py#L324)|
|`CHAOS_ENGINE_INSTALL_SCOPE`|user|value|`project`|Host install sc…|[owner](../../installer/install_parts/03.py#L1080)|
|`CHAOS_ENGINE_JSON`|user|value|`unset`|Set to 1 to emi…|[owner](../../installer/bootstrap_parts/00.py#L496)|
|`CHAOS_ENGINE_KEEP_BACKUP`|user|opt-in|`0`|Preserve the sc…|[owner](../../installer/bootstrap_parts/05.py#L721)|
|`CHAOS_ENGINE_LEARNING_PREAUTHORIZED`|user|opt-in|`unset`|Set to 1 to all…|[owner](../../harness/hooks/session_scratch.py#L531)|
|`CHAOS_ENGINE_LOCAL_RUNTIME_SERVICE`|user|value|`unset`|Optional path t…|[owner](../../harness/skills/local-runtimes/scripts/local-openai-compat/budget.py#L453)|
|`CHAOS_ENGINE_LOOPBACK_URL`|user|value|`unset`|Optional loopba…|[owner](../../harness/runtime/context_budget.py#L6)|
|`CHAOS_ENGINE_MANAGED_PYTHON_VERSION`|user|value|`unset`|Python version…|[owner](../../install.ps1#L665)|
|`CHAOS_ENGINE_MEMORY`|user|opt-out|`unset`|Override or dis…|[owner](../../harness/runtime/retrieve_parts/00.py#L775)|
|`CHAOS_ENGINE_MEMPALACE_BACKEND`|user|value|`unset`|Palace backend.…|[owner](../../harness/runtime/stores_parts/00.py#L255)|
|`CHAOS_ENGINE_MEMPALACE_MINE_CODE`|user|opt-in|`unset`|Set to 0 to kee…|[owner](../../harness/runtime/corpus_split.py#L27)|
|`CHAOS_ENGINE_MODEL_SLOTS`|user|value|`unset`|Defers store re…|[owner](../../harness/runtime/stores_parts/01.py#L1413)|
|`CHAOS_ENGINE_NO_INPUT`|user|value|`unset`|Set to 1 to dis…|[owner](../../installer/bootstrap_parts/02.py#L1789)|
|`CHAOS_ENGINE_NO_OPTIMIZE`|owner|opt-in|`unset`|Set to 1 to ski…|[owner](../../installer/bootstrap_parts/05.py#L223)|
|`CHAOS_ENGINE_OPENCODE_WINDOWS_MIRROR`|user|opt-in|`unset`|Set to 1 to for…|[owner](../../harness/runtime/user_layer.py#L1448)|
|`CHAOS_ENGINE_ORG_HUB`|user|opt-out|`unset`|Set to off to d…|[owner](../../harness/runtime/org_lessons_parts/constants.py#L44)|
|`CHAOS_ENGINE_OVERWRITE_EDITS`|user|opt-in|`0`|Overwrite user…|[owner](../../installer/bootstrap_parts/05.py#L805)|
|`CHAOS_ENGINE_OWNER_FINISH_GOAL`|user|value|`unset`|Goal string unl…|[owner](../../harness/runtime/task_ledger.py#L96)|
|`CHAOS_ENGINE_PLAN_TASK`|user|value|`session`|Delegation plan…|[owner](../../harness/hooks/delegation_gate_parts/03.py#L109)|
|`CHAOS_ENGINE_PLATFORM`|user|value|`unset`|Overrides proce…|[owner](../../harness/hooks/launch.js#L244)|
|`CHAOS_ENGINE_PLAYWRIGHT_MCP_VERSION`|user|value|`unset`|Playwright MCP…|[owner](../../harness/runtime/mcp_cli_config.py#L24)|
|`CHAOS_ENGINE_PROBE_TIMEOUT_SECONDS`|user|value|`30`|Timeout in seco…|[owner](../../harness/runtime/dependencies_parts/00.py#L75)|
|`CHAOS_ENGINE_PROJECT_ROOT`|user|value|`unset`|Override the de…|[owner](../../harness/hooks/reflection.py#L1164)|
|`CHAOS_ENGINE_QUIET`|user|value|`unset`|Set to 1 to red…|[owner](../../installer/bootstrap_parts/00.py#L229)|
|`CHAOS_ENGINE_RELEASE_FEED`|user|value|`unset`|Override URL fo…|[owner](../../harness/hooks/lifecycle.py#L515)|
|`CHAOS_ENGINE_RELEASE_VERSION`|user|value|`unset`|Pin target rele…|[owner](../../harness/hooks/lifecycle.py#L516)|
|`CHAOS_ENGINE_REVIEW_CAP_LIFT`|user|opt-in|`unset`|Owner lift of t…|[owner](../../harness/hooks/delegation_gate_parts/00.py#L93)|
|`CHAOS_ENGINE_SHAFT_AUTO_TOOLS`|user|value|`unset`|1=auto-provisio…|[owner](../../harness/packs/shaft/sync.py#L1109)|
|`CHAOS_ENGINE_SHAFT_FORCE`|user|opt-in|`unset`|When 1, bypass…|[owner](../../harness/packs/shaft/provision.py#L172)|
|`CHAOS_ENGINE_SIGNIFICANCE_CAPTURE`|user|opt-in|`unset`|Set to 1 to cap…|[owner](../../harness/runtime/significance.py#L203)|
|`CHAOS_ENGINE_SKILL_CACHE`|user|value|`unset`|Override the ca…|[owner](../../harness/runtime/skill_overlay.py#L73)|
|`CHAOS_ENGINE_SKILL_OVERLAY_PATH`|user|value|`unset`|Optional overla…|[owner](../../harness/runtime/skill_overlay.py#L179)|
|`CHAOS_ENGINE_SKIP_CHAOSBRAIN_HEAL`|user|opt-out|`unset`|Set to 1 to ski…|[owner](../../harness/hooks/entry_gate.py#L340)|
|`CHAOS_ENGINE_SKIP_UPDATE_CHECK`|user|opt-out|`unset`|Set to 1 to ski…|[owner](../../harness/hooks/lifecycle.py#L548)|
|`CHAOS_ENGINE_SKIP_WORKER_ENTRY`|user|opt-in|`unset`|Set to 1 to ski…|[owner](../../harness/hooks/delegation_gate_parts/02.py#L925)|
|`CHAOS_ENGINE_SMALL_WINDOW_THRESHOLD`|user|value|`256000`|Threshold below…|[owner](../../harness/runtime/context_budget.py#L46)|
|`CHAOS_ENGINE_STAGE_DIR`|user|internal|`unset`|Verified extrac…|[owner](../../installer/bootstrap_parts/04.py#L500)|
|`CHAOS_ENGINE_STORE_MAX_WALL_SECONDS`|user|value|`7200`|Upper wall-cloc…|[owner](../../harness/runtime/stores_parts/00.py#L1535)|
|`CHAOS_ENGINE_STORE_WALL_SECONDS`|user|value|`900`|Base wall-clock…|[owner](../../harness/runtime/stores_parts/00.py#L1532)|
|`CHAOS_ENGINE_THEME`|user|value|`system`|3-state emblem…|[owner](../../harness/runtime/ce_ui.py#L636)|
|`CHAOS_ENGINE_TICKET`|user|value|`unset`|Explicit ticket…|[owner](../../harness/runtime/task_ledger.py#L160)|
|`CHAOS_ENGINE_TOKEN_BUDGET`|user|value|`balanced`|Selects ultra-l…|[owner](../../harness/hooks/lifecycle.py#L94)|
|`CHAOS_ENGINE_TOOL_INSTALL_TIMEOUT`|user|value|`900`|Seconds allowed…|[owner](../../harness/runtime/dependencies_parts/04.py#L926)|
|`CHAOS_ENGINE_TRACE`|user|opt-in|`off`|Opt-in local se…|[owner](../../harness/runtime/trace_recorder.py#L3)|
|`CHAOS_ENGINE_UPSTREAM_REPO`|user|value|`unset`|Override upstre…|[owner](../../harness/hooks/session_scratch.py#L286)|
|`CHAOS_ENGINE_USER_HOOKS`|user|value|`unset`|Hosts to wire h…|[owner](../../installer/install_parts/07.py#L1632)|
|`CHAOS_ENGINE_USER_LAUNCH`|user|value|`unset`|OpenCode user-l…|[owner](../../harness/runtime/user_layer.py#L395)|
|`CHAOS_ENGINE_VERBOSE`|user|value|`unset`|Set to 1 to emi…|[owner](../../installer/bootstrap_parts/00.py#L273)|
|`CHAOS_ENGINE_WITHOUT`|user|opt-out|`unset`|Comma-separated…|[owner](../../harness/runtime/install_config.py#L346)|
|`CHAOS_ENGINE_WRITER_HEALTH`|user|value|`unset`|Skips writer la…|[owner](../../harness/skills/local-agency/scripts/dispatch.py#L1189)|
|`CHAOS_MEMPALACE_MAX_GIB`|user|value|`2.0`|Max MemPalace S…|[owner](../../harness/runtime/state_prune.py#L679)|
|`CHAOS_RADIO_SILENCE`|user|opt-in|`unset`|Blocks owner-vi…|[owner](../../harness/runtime/radio_silence.py#L5)|
|`CHAOS_UNATTENDED`|user|opt-in|`0`|When 1, expire…|[owner](../../harness/runtime/agui_stream.py#L262)|
|`CURSOR_HOME`|user|value|`unset`|Override base d…|[owner](../../harness/runtime/learn_traces.py#L248)|
|`OPENCODE_HOME`|user|value|`unset`|Override base d…|[owner](../../harness/runtime/learn_traces.py#L246)|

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
|`work github`|owner-phrase|code|Runs default max-parall…|[owner](../../harness/hooks/lifecycle.py#L251)|
|`X-turn PDCA loop`|ritual|prose|Runs X consecutive Plan…|[owner](../../harness/references/delivery-cycle.md#x-turn-pdca-loop)|

## Status codes

| Code | Meaning | Source |
| --- | --- | --- |
|`CE_CANCELLED`|Cancelled before finish.|[owner](../../harness/hooks/kernel_parts/00.py#L1542)|
|`CE_CONFIG_INVALID`|Invalid config file.|[owner](../configuration.md#L15)|
|`CE_CONFIG_REPLACE_FROM_FILE`|replace forbidden in co…|[owner](../configuration.md#L5)|
|`CE_CONFIG_SECRET`|Secret key in config fi…|[owner](../configuration.md#L5)|
|`CE_CORE_MISSING`|Core overlay missing.|[owner](../../installer/install_parts/01.py#L554)|
|`CE_DELETE_GUARD`|Unsafe delete blocked.|[owner](../../harness/runtime/instruction_mode.py#L283)|
|`CE_DEPENDENCY_RECEIPT_MISSING`|Deps receipt missing.|[owner](../../installer/install_parts/01.py#L597)|
|`CE_DIAGNOSTIC_UNAVAILABLE`|Diagnostic data missing.|[owner](../../installer/install_parts/08.py#L788)|
|`CE_DUAL_GROK_HOOKS`|Duplicate Grok hooks.|[owner](../../installer/install_parts/05.py#L149)|
|`CE_GROK_INSPECT_FAILED`|grok inspect failed.|[owner](../../harness/runtime/hosts_parts/06.py#L1058)|
|`CE_GROK_PROJECT_UNBOUND`|Grok project hooks unbo…|[owner](../../harness/runtime/hosts_parts/06.py#L1106)|
|`CE_HOOKS_PROBE_FAILED`|Hook runtime probe fail…|[owner](../../installer/install_parts/04.py#L1477)|
|`CE_HOSTS_RECEIPT_MISSING`|Hosts receipt missing.|[owner](../../installer/install_parts/01.py#L377)|
|`CE_HOST_ADAPTER_DRIFT`|Host adapter receipt dr…|[owner](../../installer/install_parts/01.py#L631)|
|`CE_IDENTITY_DEGRADED`|Weak/missing host sessi…|[owner](../../harness/hooks/kernel_parts/01.py#L424)|
|`CE_INVALID_RULESET`|Invalid hook ruleset.|[owner](../../harness/hooks/kernel_parts/01.py#L351)|
|`CE_INVALID_TRANSITION`|Invalid lifecycle trans…|[owner](../../harness/hooks/kernel_parts/01.py#L465)|
|`CE_LIFECYCLE_STATE`|Lifecycle state error.|[owner](../../harness/hooks/kernel_parts/01.py#L700)|
|`CE_LIVESEO_WRITEOUT`|LiveSEO writeout marker.|[owner](../../addons/design-qc/scripts/liveseo_gates.py#L46)|
|`CE_MANAGED_PYTHON_MISSING`|Managed Python missing.|[owner](../../installer/install_parts/04.py#L1475)|
|`CE_MEMORY_ORIGIN_MAIN_DESYNC`|Primary HEAD != origin/…|[owner](../../harness/runtime/hosts_parts/01.py#L392)|
|`CE_MEMPALACE_UNINITIALIZED`|MemPalace uninitialized.|[owner](../../harness/runtime/hosts_parts/01.py#L292)|
|`CE_MODE_CONSUMER_CONFLICT`|--consumer conflicts re…|[owner](../../harness/runtime/instruction_mode.py#L302)|
|`CE_MODE_REPLACE_BACKUP`|Replace backup failed.|[owner](../../harness/runtime/instruction_mode.py#L340)|
|`CE_MODE_REPLACE_DIRTY`|Dirty file blocks repla…|[owner](../../harness/runtime/instruction_mode.py#L318)|
|`CE_MODE_REPLACE_NEEDS_YES`|Non-TTY replace needs -…|[owner](../../harness/runtime/instruction_mode.py#L312)|
|`CE_MODE_REPLACE_SOURCE_TREE`|Refused on source tree.|[owner](../../harness/runtime/instruction_mode.py#L305)|
|`CE_MODE_REPLACE_UNSUPPORTED`|Replace unsupported her…|[owner](../../installer/bootstrap_parts/05.py#L528)|
|`CE_MODE_RESTORE_STAMP`|Bad restore backup stam…|[owner](../../installer/install_parts/08.py#L745)|
|`CE_MODE_SCOPE_CONFLICT`|--scope user conflicts…|[owner](../../harness/runtime/instruction_mode.py#L300)|
|`CE_OK`|Event passed guards.|[owner](../../harness/hooks/kernel_parts/01.py#L412)|
|`CE_OPENBOT_SKILL_MISSING`|OpenBot skill pointer m…|[owner](../../installer/install_parts/04.py#L714)|
|`CE_RETRIEVE_DEGRADED`|Retrieve store degraded.|[owner](../../harness/runtime/overlay_match.py#L445)|
|`CE_SCOPE_USER_UNSUPPORTED`|User scope unsupported.|[owner](../../installer/bootstrap_parts/05.py#L535)|
|`CE_SCOPE_USER_WROTE_PROJECT`|User scope touched proj…|[owner](../../installer/install_parts/07.py#L1654)|
|`CE_SESSION_MISSING_STOP`|Stop missing session id.|[owner](../../harness/hooks/kernel_parts/00.py#L1570)|
|`CE_SESSION_REQUIRED`|Verified session requir…|[owner](../../harness/hooks/kernel_parts/00.py#L1560)|
|`CE_SESSION_REQUIRED_FOR_GATE`|Operation requires a ve…|[owner](../../harness/hooks/guard_parts/03.py#L1920)|
|`CE_STOP_COMPLETE`|Stop passed all gates.|[owner](../../harness/hooks/kernel_parts/00.py#L1579)|
|`CE_STOP_INCOMPLETE`|Stop gate incomplete.|[owner](../../harness/hooks/kernel_parts/01.py#L454)|
|`CE_TERMINAL_REPLAY`|Replayed terminal event.|[owner](../../harness/hooks/kernel_parts/01.py#L373)|
|`CE_TIMEOUT`|Hook timed out.|[owner](../../harness/hooks/kernel_parts/00.py#L1551)|
|`CE_UNKNOWN_EVENT`|Unknown hook event name.|[owner](../../harness/hooks/kernel_parts/01.py#L389)|
|`CE_UNKNOWN_PHASE`|Unknown lifecycle phase.|[owner](../../harness/hooks/kernel_parts/01.py#L362)|
|`CE_USER_CODEX_OVERRIDE`|Codex AGENTS.override a…|[owner](../../harness/runtime/user_layer.py#L1406)|
|`CE_WIPED_RUNTIME`|Runtime tree wiped.|[owner](../../installer/install_parts/01.py#L586)|

## Commands

Subcommands. Routes stay in the keywords glossary.

| Command | Source |
| --- | --- |
|`install`|[owner](../../installer/install_parts/06.py#L87)|
|`repair`|[owner](../../installer/install_parts/06.py#L101)|
|`status`|[owner](../../installer/install_parts/06.py#L117)|
|`doctor`|[owner](../../installer/install_parts/06.py#L117)|
|`rollback`|[owner](../../installer/install_parts/06.py#L117)|
|`uninstall`|[owner](../../installer/install_parts/06.py#L117)|
|`heal`|[owner](../../installer/install_parts/06.py#L159)|
|`addons`|[owner](../../installer/install_parts/06.py#L166)|
|`explain`|[owner](../../installer/install_parts/06.py#L171)|
|`bundle`|[owner](../../installer/install_parts/06.py#L183)|
|`cache`|[owner](../../installer/install_parts/06.py#L187)|
|`cache status`|[owner](../../installer/install_parts/06.py#L189)|
|`cache purge`|[owner](../../installer/install_parts/06.py#L191)|
|`init`|[owner](../../installer/install_parts/06.py#L195)|
|`upgrade`|[owner](../../installer/install_parts/06.py#L215)|
|`verify`|[owner](../../installer/install_parts/06.py#L228)|
|`restore-edits`|[owner](../../installer/install_parts/06.py#L230)|
|`config`|[owner](../../installer/install_parts/06.py#L233)|
|`config show`|[owner](../../installer/install_parts/06.py#L235)|
|`config path`|[owner](../../installer/install_parts/06.py#L236)|
|`config validate`|[owner](../../installer/install_parts/06.py#L237)|
|`config set`|[owner](../../installer/install_parts/06.py#L238)|
|`config migrate-paths`|[owner](../../installer/install_parts/06.py#L239)|
|`restore`|[owner](../../installer/install_parts/06.py#L255)|
|`instructions`|[owner](../../installer/install_parts/06.py#L261)|
