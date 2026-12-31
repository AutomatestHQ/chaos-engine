---
name: ce-reference
description: ChaosEngine generated agent reference.
---

# ChaosEngine agent reference

Version 2.20261231.4.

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
|`self_heal.auto`|`true`|--no-auto-self-heal|[owner](../../harness/runtime/install_options.py#L673)|
|`locks.project_wait_seconds`|`30`|CHAOS_ENGINE_LOCK_WAIT_SECONDS|[owner](../../harness/runtime/install_options.py#L688)|
|`hooks.guard_wait_ms`|`60000`|CHAOS_ENGINE_GUARD_WAIT_MS|[owner](../../harness/runtime/install_options.py#L699)|
|`stores.schedule`|`true`|--no-store-schedule|[owner](../../harness/runtime/install_options.py#L710)|
|`stores.schedule_at`|`03:15`|CHAOS_ENGINE_STORE_SCHEDULE_AT|[owner](../../harness/runtime/install_options.py#L725)|
|`stores.refresh_on_session`|`true`|CHAOS_ENGINE_STORE_REFRESH|[owner](../../harness/runtime/install_options.py#L736)|
|`stores.stall_seconds`|`120`|CHAOS_ENGINE_STALL_SECONDS|[owner](../../harness/runtime/install_options.py#L747)|
|`stores.graphify.extra_ignore`|`[]`||[owner](../../harness/runtime/install_options.py#L758)|
|`stores.mempalace.mine`|``|CHAOS_ENGINE_MEMPALACE_MINE|[owner](../../harness/runtime/install_options.py#L768)|
|`stores.mempalace.full`|``|CHAOS_ENGINE_MEMPALACE_FULL|[owner](../../harness/runtime/install_options.py#L779)|
|`stores.mempalace.collection`|``|CHAOS_ENGINE_MEMPALACE_COLLECTION|[owner](../../harness/runtime/install_options.py#L790)|
|`session.resume_stale_days`|`7`|CHAOS_ENGINE_RESUME_STALE_DAYS|[owner](../../harness/runtime/install_options.py#L801)|
|`ui.interactive`|`false`|--interactive|[owner](../../harness/runtime/install_options.py#L812)|
|`ui.verbosity`|`normal`|-q, --quiet, --verbose|[owner](../../harness/runtime/install_options.py#L825)|
|`ui.color`|`auto`|--color|[owner](../../harness/runtime/install_options.py#L841)|
|`ui.ascii`|`false`|--ascii|[owner](../../harness/runtime/install_options.py#L855)|
|`overlay.path`|`.chaos-engine-user`||[owner](../../harness/runtime/install_options.py#L870)|
|`overlay.commit`|`false`||[owner](../../harness/runtime/install_options.py#L879)|
|`overlay.vault_mode`|`true`||[owner](../../harness/runtime/install_options.py#L888)|
|`freshness.maxAgeDays`|`30`||[owner](../../harness/runtime/install_options.py#L897)|
|`plan.sticky_comment`|`false`||[owner](../../harness/runtime/install_options.py#L906)|
|`plan.sticky_checklist`|`true`|CHAOS_ENGINE_STICKY_CHECKLIST|[owner](../../harness/runtime/install_options.py#L916)|
|`plan.auto_pane`|`true`|CHAOS_ENGINE_PLAN_AUTO_PANE|[owner](../../harness/runtime/install_options.py#L928)|
|`plan.pane_mode`|`auto`|CHAOS_ENGINE_PLAN_PANE_MODE|[owner](../../harness/runtime/install_options.py#L940)|
|`dry_run`|`false`|-n, --dry-run|[owner](../../harness/runtime/install_options.py#L952)|
|`yes`|`false`|--yes, --no-input|[owner](../../harness/runtime/install_options.py#L953)|
|`json`|`false`|--json|[owner](../../harness/runtime/install_options.py#L954)|
|`if_changed`|`false`|--if-changed|[owner](../../harness/runtime/install_options.py#L955)|
|`force`|`false`|--force|[owner](../../harness/runtime/install_options.py#L956)|
|`include_local`|`false`|--include-local|[owner](../../harness/runtime/install_options.py#L957)|
|`allow_dirty`|`false`|--allow-dirty|[owner](../../harness/runtime/install_options.py#L958)|
|`force_replace_source_tree`|`false`|--force-replace-source-tree|[owner](../../harness/runtime/install_options.py#L959)|
|`no_user_hooks`|`false`|--no-user-hooks|[owner](../../harness/runtime/install_options.py#L960)|
|`user_layer.hosts`|`[]`|--user-hosts|[owner](../../harness/runtime/install_options.py#L961)|
|`user_layer.hooks`|`[]`|--user-hooks|[owner](../../harness/runtime/install_options.py#L962)|
|`identity.policy`|`degrade`|CHAOS_ENGINE_IDENTITY_POLICY|[owner](../../harness/runtime/install_options.py#L963)|
|`hooks.disable_requires_owner_code`|`false`|CHAOS_ENGINE_HOOKS_DISABLE_OWNER_CODE|[owner](../../harness/runtime/install_options.py#L964)|
|`plan.pane_position`|`bottom`|CHAOS_ENGINE_PLAN_PANE_POSITION|[owner](../../harness/runtime/install_options.py#L965)|
|`plan.pane_rows`|`10`|CHAOS_ENGINE_PLAN_PANE_ROWS|[owner](../../harness/runtime/install_options.py#L966)|
|`plan.pane_size`|`0`|CHAOS_ENGINE_PLAN_PANE_SIZE|[owner](../../harness/runtime/install_options.py#L967)|
|`git.branch_prefixes`|`('ChaosEngine/',)`|CHAOS_ENGINE_BRANCH_PREFIXES|[owner](../../harness/runtime/install_options.py#L968)|
|`git.promotion_branches`|`[]`|CHAOS_ENGINE_PROMOTION_BRANCHES|[owner](../../harness/runtime/install_options.py#L969)|

## Environment

Full text: [settings](../reference/settings.md).

| Name | Opt | Default | Effect | Source |
| --- | --- | --- | --- | --- |
|`ANTIGRAVITY_HOME`|value|`unset`|Override ba…|[owner](../../harness/runtime/learn_traces.py#L249)|
|`CE_ALLOW_BOX_LOCAL_AGENCY`|opt-in|`unset`|Set to 1 to…|[owner](../../harness/skills/local-agency/scripts/require_host_freetoken.py#L15)|
|`CE_DESKTOP_LOCK`|opt-in|`unset`|Optional fl…|[owner](../../scripts/agents/launch_headed_session.sh#L36)|
|`CE_EVAL_SAFE_MODE`|opt-in|`unset`|Set to 1 to…|[owner](../../evals/eval_loader.py#L8)|
|`CE_HOOKS_DISABLED`|opt-out|`unset`|Disable Cha…|[owner](../../harness/hooks/launch.py#L872)|
|`CE_HOOK_DAEMON`|opt-in|`unset`|Set to 1 to…|[owner](../../harness/hooks/hook_daemon.py#L1)|
|`CE_HOOK_DAEMON_SOCK`|value|`unset`|Unix socket…|[owner](../../harness/hooks/hook_daemon.py#L560)|
|`CE_HOOK_SESSION`|value|`unset`|Session id…|[owner](../../harness/hooks/hook_daemon.py#L559)|
|`CE_HOOK_TRACE`|value|`unset`|Write hook…|[owner](../../harness/hooks/launch.py#L908)|
|`CE_MAX_HEADED_SESSIONS`|value|`3`|Maximum con…|[owner](../../scripts/agents/launch_headed_session.sh#L35)|
|`CE_OPENCODE_GUARD_TIMEOUT_MS`|value|`unset`|Timeout in…|[owner](../../harness/runtime/hook_surfaces.py#L177)|
|`CE_OPENCODE_PYTHON`|value|`unset`|Explicit Py…|[owner](../../harness/runtime/hook_surfaces.py#L182)|
|`CE_OWNER_EMAIL`|value|`unset`|Expected ow…|[owner](../../harness/runtime/commit_identity.py#L148)|
|`CE_OWNER_IDENTITY`|value|`unset`|Combined ow…|[owner](../../harness/runtime/commit_identity.py#L147)|
|`CE_OWNER_NAME`|value|`unset`|Expected ow…|[owner](../../harness/runtime/commit_identity.py#L148)|
|`CE_SAME_ROOT_LIMIT`|value|`2`|Repeat thre…|[owner](../../harness/packs/java/maven_tools.py#L1302)|
|`CHAOSHUB_ALLOW_LOOPBACK_HTTP`|opt-in|`0`|When 1, all…|[owner](../../harness/runtime/chaoshub_sync.py#L14)|
|`CHAOSHUB_RECORD_MODEL_ID`|opt-in|`0`|When 1, all…|[owner](../../harness/runtime/session_token_usage.py#L20)|
|`CHAOSHUB_TOKEN_FILE`|value|`unset`|Path to 060…|[owner](../../harness/runtime/chaoshub_sync.py#L14)|
|`CHAOSHUB_URL`|opt-in|`unset`|Base URL en…|[owner](../../harness/runtime/chaoshub_sync.py#L14)|
|`CHAOS_ALLOW_MAIN_PUSH`|opt-in|`unset`|Allows a di…|[owner](../../harness/runtime/secret_guard.py#L13)|
|`CHAOS_CONTROL_HTTP_URL`|value|`unset`|Optional lo…|[owner](../../addons/chaos-control-playbooks/scripts/chaos_ctl.py#L39)|
|`CHAOS_DELETE_SHELL_TIMEOUT_S`|value|`60`|Timeout in…|[owner](../../harness/runtime/delete_guard_parts/03.py#L1532)|
|`CHAOS_ENGINE_ADDON_PATHS`|value|`unset`|Search path…|[owner](../../harness/runtime/addon_catalog.py#L25)|
|`CHAOS_ENGINE_ALLOW_DOWNGRADE`|opt-in|`0`|Allow insta…|[owner](../../installer/bootstrap_parts/05.py#L806)|
|`CHAOS_ENGINE_ALLOW_LINKED_WORKTREE`|value|`unset`|Set to 1 to…|[owner](../../installer/install_parts/06.py#L63)|
|`CHAOS_ENGINE_ALLOW_MISSING_EVAL`|opt-out|`unset`|Set to 1 to…|[owner](../../harness/runtime/silent_verify.py#L108)|
|`CHAOS_ENGINE_ALLOW_NON_PROJECT`|opt-in|`0`|Allow proje…|[owner](../../installer/bootstrap_parts/05.py#L805)|
|`CHAOS_ENGINE_APPLY_UPDATE`|value|`unset`|Set to 1 to…|[owner](../../harness/hooks/lifecycle.py#L582)|
|`CHAOS_ENGINE_BACKUP_MAX_MB`|value|`50`|Maximum MiB…|[owner](../../harness/runtime/install_backup.py#L526)|
|`CHAOS_ENGINE_BUILD_DSL`|opt-in|`0`|Build Chaos…|[owner](../../installer/bootstrap_parts/06.py#L563)|
|`CHAOS_ENGINE_CLIENT_NAME_DENYLIST`|value|`unset`|Comma-separ…|[owner](../../installer/bootstrap_parts/00.py#L1236)|
|`CHAOS_ENGINE_CLIENT_PROBE_TIMEOUT`|value|`30`|Timeout in…|[owner](../../harness/runtime/hosts_parts/01.py#L426)|
|`CHAOS_ENGINE_COMMIT_GATE_MODE`|value|`enforce`|Commit gate…|[owner](../../harness/runtime/pre_done_review.py#L1402)|
|`CHAOS_ENGINE_COMPACT_REACK`|opt-in|`0`|Set to 1 to…|[owner](../../harness/hooks/lifecycle.py#L793)|
|`CHAOS_ENGINE_CONTEXT_WINDOW`|value|`unset`|Explicit co…|[owner](../../harness/runtime/context_budget.py#L4)|
|`CHAOS_ENGINE_DEBUG`|value|`unset`|Set to 1 to…|[owner](../../installer/bootstrap_parts/06.py#L22)|
|`CHAOS_ENGINE_DRAFT_SKILL_PRS`|opt-in|`unset`|Set to 1, w…|[owner](../../harness/runtime/draft_skill_pr.py#L7)|
|`CHAOS_ENGINE_ENFORCE_PLAN_APPROVAL`|opt-in|`0`|When 1, tru…|[owner](../../harness/runtime/plan_gate.py#L19)|
|`CHAOS_ENGINE_ENFORCE_RESEARCH_RECEIPT`|opt-in|`unset`|Set to a tr…|[owner](../../harness/hooks/guard_parts/02.py#L1819)|
|`CHAOS_ENGINE_EXECUTION_MODE`|opt-in|`single`|Delivery mo…|[owner](../../harness/hooks/delegation_gate_parts/01.py#L427)|
|`CHAOS_ENGINE_EXTERNAL_BRAIN`|value|``|External sh…|[owner](../../harness/runtime/chaosbrain_heal.py#L684)|
|`CHAOS_ENGINE_FILE_ISSUE`|value|`unset`|Set to 1 to…|[owner](../../installer/bootstrap_parts/00.py#L1460)|
|`CHAOS_ENGINE_FORCE_PATH_DIRS`|opt-in|`unset`|Set to 1 to…|[owner](../../harness/hooks/launch.js#L246)|
|`CHAOS_ENGINE_FORCE_REPROVISION`|opt-in|`unset`|Set to 1 to…|[owner](../../harness/runtime/dependencies_parts/04.py#L1378)|
|`CHAOS_ENGINE_FORCE_TTY`|opt-in|`unset`|When 1, tre…|[owner](../../harness/runtime/ce_ui.py#L642)|
|`CHAOS_ENGINE_GRAPHIFY_NO_CLUSTER`|opt-in|`unset`|Set to 1 to…|[owner](../../harness/runtime/stores_parts/01.py#L520)|
|`CHAOS_ENGINE_HOOKS`|opt-out|`unset`|Set to off…|[owner](../../harness/hooks/launch.js#L398)|
|`CHAOS_ENGINE_HOOKS_DISABLE_OWNER_CODE`|opt-in|`0`|Require own…|[owner](../../harness/runtime/hooks_cli.py#L79)|
|`CHAOS_ENGINE_HYPERLINKS`|value|`unset`|Set 0 or 1…|[owner](../../installer/bootstrap_parts/00.py#L1049)|
|`CHAOS_ENGINE_IDENTITY_POLICY`|value|`degrade`|Weak-identi…|[owner](../../harness/hooks/kernel_parts/01.py#L324)|
|`CHAOS_ENGINE_INSTALL_SCOPE`|value|`project`|Host instal…|[owner](../../installer/install_parts/03.py#L1080)|
|`CHAOS_ENGINE_JSON`|value|`unset`|Set to 1 to…|[owner](../../installer/bootstrap_parts/00.py#L496)|
|`CHAOS_ENGINE_KEEP_BACKUP`|opt-in|`0`|Preserve th…|[owner](../../installer/bootstrap_parts/05.py#L723)|
|`CHAOS_ENGINE_LEARNING_PREAUTHORIZED`|opt-in|`unset`|Set to 1 to…|[owner](../../harness/hooks/session_scratch.py#L531)|
|`CHAOS_ENGINE_LOCAL_RUNTIME_SERVICE`|value|`unset`|Optional pa…|[owner](../../harness/skills/local-runtimes/scripts/local-openai-compat/budget.py#L453)|
|`CHAOS_ENGINE_LOOPBACK_URL`|value|`unset`|Optional lo…|[owner](../../harness/runtime/context_budget.py#L6)|
|`CHAOS_ENGINE_MANAGED_PYTHON_VERSION`|value|`unset`|Python vers…|[owner](../../install.ps1#L665)|
|`CHAOS_ENGINE_MEMORY`|opt-out|`unset`|Override or…|[owner](../../harness/runtime/retrieve_parts/00.py#L774)|
|`CHAOS_ENGINE_MEMORY_DIR`|value|`unset`|External us…|[owner](../../harness/hooks/retrieve_justification_parts/01.py#L1040)|
|`CHAOS_ENGINE_MEMPALACE_BACKEND`|value|`unset`|Palace back…|[owner](../../harness/runtime/stores_parts/00.py#L255)|
|`CHAOS_ENGINE_MEMPALACE_MINE_CODE`|opt-in|`unset`|Set to 0 to…|[owner](../../harness/runtime/corpus_split.py#L27)|
|`CHAOS_ENGINE_MODEL_SLOTS`|value|`unset`|Defers stor…|[owner](../../harness/runtime/stores_parts/01.py#L1415)|
|`CHAOS_ENGINE_NO_INPUT`|value|`unset`|Set to 1 to…|[owner](../../installer/bootstrap_parts/02.py#L1856)|
|`CHAOS_ENGINE_NO_OPTIMIZE`|opt-in|`unset`|Set to 1 to…|[owner](../../installer/bootstrap_parts/05.py#L223)|
|`CHAOS_ENGINE_OPENCODE_WINDOWS_MIRROR`|opt-in|`unset`|Set to 1 to…|[owner](../../harness/runtime/user_layer.py#L1452)|
|`CHAOS_ENGINE_ORG_HUB`|opt-out|`unset`|Set to off…|[owner](../../harness/runtime/org_lessons_parts/constants.py#L44)|
|`CHAOS_ENGINE_OVERWRITE_EDITS`|opt-in|`0`|Overwrite u…|[owner](../../installer/bootstrap_parts/05.py#L807)|
|`CHAOS_ENGINE_OWNER_FINISH_GOAL`|value|`unset`|Goal string…|[owner](../../harness/runtime/task_ledger.py#L96)|
|`CHAOS_ENGINE_PLAN_TASK`|value|`session`|Delegation…|[owner](../../harness/hooks/delegation_gate_parts/03.py#L110)|
|`CHAOS_ENGINE_PLATFORM`|value|`unset`|Overrides p…|[owner](../../harness/hooks/launch.js#L244)|
|`CHAOS_ENGINE_PLAYWRIGHT_MCP_VERSION`|value|`unset`|Playwright…|[owner](../../harness/runtime/mcp_cli_config.py#L24)|
|`CHAOS_ENGINE_PROBE_TIMEOUT_SECONDS`|value|`30`|Timeout in…|[owner](../../harness/runtime/dependencies_parts/00.py#L75)|
|`CHAOS_ENGINE_PROJECT_ROOT`|value|`unset`|Override th…|[owner](../../harness/hooks/reflection.py#L1164)|
|`CHAOS_ENGINE_QUIET`|value|`unset`|Set to 1 to…|[owner](../../installer/bootstrap_parts/00.py#L229)|
|`CHAOS_ENGINE_RELEASE_FEED`|value|`unset`|Override UR…|[owner](../../harness/hooks/lifecycle.py#L540)|
|`CHAOS_ENGINE_RELEASE_VERSION`|value|`unset`|Pin target…|[owner](../../harness/hooks/lifecycle.py#L541)|
|`CHAOS_ENGINE_REVIEW_CAP_LIFT`|opt-in|`unset`|Owner lift…|[owner](../../harness/hooks/delegation_gate_parts/00.py#L93)|
|`CHAOS_ENGINE_SHAFT_AUTO_TOOLS`|value|`unset`|1=auto-prov…|[owner](../../harness/packs/shaft/sync.py#L1109)|
|`CHAOS_ENGINE_SHAFT_FORCE`|opt-in|`unset`|When 1, byp…|[owner](../../harness/packs/shaft/provision.py#L172)|
|`CHAOS_ENGINE_SIGNIFICANCE_CAPTURE`|opt-in|`unset`|Set to 1 to…|[owner](../../harness/runtime/significance.py#L203)|
|`CHAOS_ENGINE_SKILL_CACHE`|value|`unset`|Override th…|[owner](../../harness/runtime/skill_overlay.py#L73)|
|`CHAOS_ENGINE_SKILL_OVERLAY_PATH`|value|`unset`|Optional ov…|[owner](../../harness/runtime/skill_overlay.py#L179)|
|`CHAOS_ENGINE_SKIP_CHAOSBRAIN_HEAL`|opt-out|`unset`|Set to 1 to…|[owner](../../harness/hooks/entry_gate.py#L355)|
|`CHAOS_ENGINE_SKIP_UPDATE_CHECK`|opt-out|`unset`|Set to 1 to…|[owner](../../harness/hooks/lifecycle.py#L573)|
|`CHAOS_ENGINE_SKIP_WORKER_ENTRY`|opt-in|`unset`|Set to 1 to…|[owner](../../harness/hooks/delegation_gate_parts/02.py#L1102)|
|`CHAOS_ENGINE_SMALL_WINDOW_THRESHOLD`|value|`256000`|Threshold b…|[owner](../../harness/runtime/context_budget.py#L46)|
|`CHAOS_ENGINE_SPAWN_GATE_DOCKER`|opt-out|`1`|Set to 0 to…|[owner](../../harness/runtime/spawn_gate.py#L68)|
|`CHAOS_ENGINE_STAGE_DIR`|internal|`unset`|Verified ex…|[owner](../../installer/bootstrap_parts/04.py#L500)|
|`CHAOS_ENGINE_STORE_MAX_WALL_SECONDS`|value|`7200`|Upper wall-…|[owner](../../harness/runtime/stores_parts/00.py#L1535)|
|`CHAOS_ENGINE_STORE_WALL_SECONDS`|value|`900`|Base wall-c…|[owner](../../harness/runtime/stores_parts/00.py#L1532)|
|`CHAOS_ENGINE_THEME`|value|`system`|3-state emb…|[owner](../../harness/runtime/ce_ui.py#L636)|
|`CHAOS_ENGINE_TICKET`|value|`unset`|Explicit ti…|[owner](../../harness/runtime/task_ledger.py#L160)|
|`CHAOS_ENGINE_TOKEN_BUDGET`|value|`balanced`|Selects ult…|[owner](../../harness/hooks/lifecycle.py#L94)|
|`CHAOS_ENGINE_TOOL_INSTALL_TIMEOUT`|value|`900`|Seconds all…|[owner](../../harness/runtime/dependencies_parts/04.py#L926)|
|`CHAOS_ENGINE_TRACE`|opt-in|`off`|Opt-in loca…|[owner](../../harness/runtime/trace_recorder.py#L3)|
|`CHAOS_ENGINE_UPSTREAM_REPO`|value|`unset`|Override up…|[owner](../../harness/hooks/session_scratch.py#L286)|
|`CHAOS_ENGINE_USER_HOOKS`|value|`unset`|Hosts to wi…|[owner](../../installer/install_parts/07.py#L1678)|
|`CHAOS_ENGINE_USER_LAUNCH`|value|`unset`|OpenCode us…|[owner](../../harness/runtime/user_layer.py#L389)|
|`CHAOS_ENGINE_VERBOSE`|value|`unset`|Set to 1 to…|[owner](../../installer/bootstrap_parts/00.py#L273)|
|`CHAOS_ENGINE_WITHOUT`|opt-out|`unset`|Comma-separ…|[owner](../../harness/runtime/install_config.py#L346)|
|`CHAOS_ENGINE_WRITER_HEALTH`|value|`unset`|Skips write…|[owner](../../harness/skills/local-agency/scripts/dispatch.py#L1189)|
|`CHAOS_MEMPALACE_MAX_GIB`|value|`2.0`|Max MemPala…|[owner](../../harness/runtime/state_prune.py#L679)|
|`CHAOS_RADIO_SILENCE`|opt-in|`unset`|Blocks owne…|[owner](../../harness/runtime/radio_silence.py#L5)|
|`CHAOS_UNATTENDED`|opt-in|`0`|When 1, exp…|[owner](../../harness/runtime/agui_stream.py#L262)|
|`CURSOR_HOME`|value|`unset`|Override ba…|[owner](../../harness/runtime/learn_traces.py#L248)|
|`OPENCODE_HOME`|value|`unset`|Override ba…|[owner](../../harness/runtime/learn_traces.py#L246)|

## Keywords

Full text: [keywords](../reference/keywords.md).

| Phrase | Kind | Enforced by | Effect | Source |
| --- | --- | --- | --- | --- |
|`--allow-cloud`|owner-phrase|prose|Allows the OmniRout…|[owner](../../harness/references/execution-workflows.md#L1)|
|`babysit and merge it when green`|owner-phrase|prose|Selects the watch,…|[owner](../../harness/references/work-github-playbook.md#L1)|
|`blocking: unverifiable`|status-token|prose|The only allowed st…|[owner](../../harness/skills/chaos-engine/SKILL.md#check-and-deliver)|
|`CE_BRIEF_LOCATORS:`|brief-marker|code|Closing line that l…|[owner](../../harness/skills/local-agency/scripts/design_turn_gate.py#L11)|
|`ce_load: required`|brief-marker|code|A local worker brie…|[owner](../../harness/skills/local-agency/scripts/worker_ce_entry.py#L24)|
|`delegate`|owner-phrase|code|Selects a writer. T…|[owner](../../harness/hooks/delegation_gate.py#L1)|
|`delegate card`|brief-marker|prose|Short card a dispat…|[owner](../../harness/references/delegate-card.md#L1)|
|`deliver`|owner-phrase|prose|Keep going until th…|[owner](../../harness/references/execution-workflows.md#L1)|
|`do not merge`|owner-phrase|code|Counts as out of sc…|[owner](../../harness/hooks/guard_parts/00.py#L274)|
|`Done`|status-token|prose|Say Done only after…|[owner](../../harness/skills/pre-done-self-review/SKILL.md#L1)|
|`HALT`|status-token|prose|Named stop that end…|[owner](../../harness/references/execution-workflows.md#L1)|
|`ICM this`|owner-phrase|prose|Routes to the advis…|[owner](../../harness/runtime/harness_index.py#L161)|
|`Learning Session`|ritual|code|Required after ever…|[owner](../../harness/hooks/guard_parts/00.py#L252)|
|`NEEDS-HUMAN`|status-token|prose|Human-only blocker…|[owner](../../harness/references/execution-workflows.md#L1)|
|`normal mode`|owner-phrase|code|Turns off both comp…|[owner](../../harness/hooks/lifecycle.py#L234)|
|`ORCHESTRATOR + PARALLEL IMPLEMENTERS`|workflow|prose|Owner opt-in for fi…|[owner](../../harness/references/execution-workflows.md#L1)|
|`ORCHESTRATOR + SINGLE IMPLEMENTER`|workflow|prose|Default orchestrate…|[owner](../../harness/references/execution-workflows.md#L1)|
|`act as orchestrator`|owner-phrase|code|Opt-in 10-host Orch…|[owner](../../harness/hooks/lifecycle.py#L263)|
|`out of scope`|owner-phrase|code|Marks a named pull…|[owner](../../harness/hooks/guard_parts/00.py#L266)|
|`PDCA cap`|ritual|prose|At most three Plan-…|[owner](../../harness/references/delivery-cycle.md#L1)|
|`person-only attestation`|principle|prose|The agent will not…|[owner](../../harness/companions/ethics-card.md#L1)|
|`chaos-engine:agentic`|pr-marker|code|Marks an agentic pu…|[owner](../../harness/hooks/guard_parts/00.py#L1270)|
|`proceed unattended`|owner-phrase|prose|Enables adaptive fo…|[owner](../../harness/references/process-owner-scrum-master.md#L1)|
|`process-owner`|role|prose|Scrum-master only w…|[owner](../../harness/references/roles.md#L1)|
|`radio silence`|mode|code|Blocks owner-visibl…|[owner](../../harness/runtime/radio_silence.py#L7)|
|`rung=free`|receipt-token|code|Delegation receipt…|[owner](../../harness/hooks/delegation_gate.py#L1)|
|`retrieve: used`|receipt-token|code|Required record of…|[owner](../../harness/hooks/guard_parts/00.py#L1)|
|`review_cap`|receipt-token|code|Two adversarial rev…|[owner](../../harness/hooks/delegation_gate.py#L23)|
|`implementer`|role|code|Implements one boun…|[owner](../../harness/hooks/kernel.py#L25)|
|`mechanical-helper`|role|code|Deterministic rever…|[owner](../../harness/hooks/kernel.py#L28)|
|`orchestrator`|role|code|Plans, synthesizes,…|[owner](../../harness/hooks/kernel.py#L24)|
|`reviewer`|role|code|Independent read-on…|[owner](../../harness/hooks/kernel.py#L26)|
|`tester`|role|code|Reproduces behavior…|[owner](../../harness/hooks/kernel.py#L27)|
|`SOLO`|workflow|prose|One tightly coupled…|[owner](../../harness/references/execution-workflows.md#L1)|
|`explicit status request`|owner-phrase|prose|Forces a fresh poll…|[owner](../../harness/references/execution-workflows.md#L1)|
|`step back`|principle|prose|After two failed at…|[owner](../../harness/identity.md#principles)|
|`stop caveman`|owner-phrase|code|Turns off the Cavem…|[owner](../../harness/hooks/lifecycle.py#L237)|
|`stop ponytail`|owner-phrase|code|Turns off the Ponyt…|[owner](../../harness/hooks/lifecycle.py#L239)|
|`supersede`|owner-phrase|prose|Open one replacing…|[owner](../../harness/skills/kanban/SKILL.md#L1)|
|`tool.py entry`|owner-phrase|code|Hookless bots pass…|[owner](../../harness/tool.py#L486)|
|`one file`|mode|code|Triage depth select…|[owner](../../harness/hooks/lifecycle.py#L50)|
|`work as orchestrator`|owner-phrase|code|Selects orchestrate…|[owner](../../harness/hooks/lifecycle.py#L263)|
|`work github`|owner-phrase|code|Runs default max-pa…|[owner](../../harness/hooks/lifecycle.py#L251)|
|`X-turn PDCA loop`|ritual|prose|Runs X consecutive…|[owner](../../harness/references/delivery-cycle.md#x-turn-pdca-loop)|

## Status codes

| Code | Meaning | Source |
| --- | --- | --- |
|`CE_CANCELLED`|Cancelled before fi…|[owner](../../harness/hooks/kernel_parts/00.py#L1542)|
|`CE_CONFIG_INVALID`|Invalid config file.|[owner](../configuration.md#L15)|
|`CE_CONFIG_REPLACE_FROM_FILE`|replace forbidden i…|[owner](../configuration.md#L5)|
|`CE_CONFIG_SECRET`|Secret key in confi…|[owner](../configuration.md#L5)|
|`CE_CORE_MISSING`|Core overlay missin…|[owner](../../installer/install_parts/01.py#L554)|
|`CE_DELETE_GUARD`|Unsafe delete block…|[owner](../../harness/runtime/instruction_mode.py#L283)|
|`CE_DEPENDENCY_RECEIPT_MISSING`|Deps receipt missin…|[owner](../../installer/install_parts/01.py#L597)|
|`CE_DIAGNOSTIC_UNAVAILABLE`|Diagnostic data mis…|[owner](../../installer/install_parts/08.py#L788)|
|`CE_DUAL_GROK_HOOKS`|Duplicate Grok hook…|[owner](../../installer/install_parts/05.py#L149)|
|`CE_GROK_INSPECT_FAILED`|grok inspect failed.|[owner](../../harness/runtime/hosts_parts/06.py#L1074)|
|`CE_GROK_PROJECT_UNBOUND`|Grok project hooks…|[owner](../../harness/runtime/hosts_parts/06.py#L1122)|
|`CE_HOOKS_PROBE_FAILED`|Hook runtime probe…|[owner](../../installer/install_parts/04.py#L1477)|
|`CE_HOSTS_RECEIPT_MISSING`|Hosts receipt missi…|[owner](../../installer/install_parts/01.py#L377)|
|`CE_HOST_ADAPTER_DRIFT`|Host adapter receip…|[owner](../../installer/install_parts/01.py#L631)|
|`CE_IDENTITY_DEGRADED`|Weak/missing host s…|[owner](../../harness/hooks/kernel_parts/01.py#L424)|
|`CE_INVALID_RULESET`|Invalid hook rulese…|[owner](../../harness/hooks/kernel_parts/01.py#L351)|
|`CE_INVALID_TRANSITION`|Invalid lifecycle t…|[owner](../../harness/hooks/kernel_parts/01.py#L465)|
|`CE_LIFECYCLE_STATE`|Lifecycle state err…|[owner](../../harness/hooks/kernel_parts/01.py#L700)|
|`CE_LIVESEO_WRITEOUT`|LiveSEO writeout ma…|[owner](../../addons/design-qc/scripts/liveseo_gates.py#L46)|
|`CE_MANAGED_PYTHON_MISSING`|Managed Python miss…|[owner](../../installer/install_parts/04.py#L1475)|
|`CE_MEMORY_ORIGIN_MAIN_DESYNC`|Primary HEAD != ori…|[owner](../../harness/runtime/hosts_parts/01.py#L392)|
|`CE_MEMPALACE_UNINITIALIZED`|MemPalace uninitial…|[owner](../../harness/runtime/hosts_parts/01.py#L292)|
|`CE_MODE_CONSUMER_CONFLICT`|--consumer conflict…|[owner](../../harness/runtime/instruction_mode.py#L302)|
|`CE_MODE_REPLACE_BACKUP`|Replace backup fail…|[owner](../../harness/runtime/instruction_mode.py#L340)|
|`CE_MODE_REPLACE_DIRTY`|Dirty file blocks r…|[owner](../../harness/runtime/instruction_mode.py#L318)|
|`CE_MODE_REPLACE_NEEDS_YES`|Non-TTY replace nee…|[owner](../../harness/runtime/instruction_mode.py#L312)|
|`CE_MODE_REPLACE_SOURCE_TREE`|Refused on source t…|[owner](../../harness/runtime/instruction_mode.py#L305)|
|`CE_MODE_REPLACE_UNSUPPORTED`|Replace unsupported…|[owner](../../installer/bootstrap_parts/05.py#L528)|
|`CE_MODE_RESTORE_STAMP`|Bad restore backup…|[owner](../../installer/install_parts/08.py#L745)|
|`CE_MODE_SCOPE_CONFLICT`|--scope user confli…|[owner](../../harness/runtime/instruction_mode.py#L300)|
|`CE_OK`|Event passed guards.|[owner](../../harness/hooks/kernel_parts/01.py#L412)|
|`CE_OPENBOT_SKILL_MISSING`|OpenBot skill point…|[owner](../../installer/install_parts/04.py#L714)|
|`CE_RETRIEVE_DEGRADED`|Retrieve store degr…|[owner](../../harness/runtime/overlay_match.py#L445)|
|`CE_SCOPE_USER_UNSUPPORTED`|User scope unsuppor…|[owner](../../installer/bootstrap_parts/05.py#L535)|
|`CE_SCOPE_USER_WROTE_PROJECT`|User scope touched…|[owner](../../installer/install_parts/07.py#L1729)|
|`CE_SESSION_MISSING_STOP`|Stop missing sessio…|[owner](../../harness/hooks/kernel_parts/00.py#L1570)|
|`CE_SESSION_REQUIRED`|Verified session re…|[owner](../../harness/hooks/kernel_parts/00.py#L1560)|
|`CE_SESSION_REQUIRED_FOR_GATE`|Operation requires…|[owner](../../harness/hooks/guard_parts/03.py#L1927)|
|`CE_STOP_COMPLETE`|Stop passed all gat…|[owner](../../harness/hooks/kernel_parts/00.py#L1579)|
|`CE_STOP_INCOMPLETE`|Stop gate incomplet…|[owner](../../harness/hooks/kernel_parts/01.py#L454)|
|`CE_TERMINAL_REPLAY`|Replayed terminal e…|[owner](../../harness/hooks/kernel_parts/01.py#L373)|
|`CE_TIMEOUT`|Hook timed out.|[owner](../../harness/hooks/kernel_parts/00.py#L1551)|
|`CE_UNKNOWN_EVENT`|Unknown hook event…|[owner](../../harness/hooks/kernel_parts/01.py#L389)|
|`CE_UNKNOWN_PHASE`|Unknown lifecycle p…|[owner](../../harness/hooks/kernel_parts/01.py#L362)|
|`CE_USER_CODEX_OVERRIDE`|Codex AGENTS.overri…|[owner](../../harness/runtime/user_layer.py#L1410)|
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
