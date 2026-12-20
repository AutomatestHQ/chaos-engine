# ChaosEngine agent reference

Version 1.20261218.7.

## Settings

| Key | Default | Flag or env | Source |
| --- | --- | --- | --- |
| `source.repository` | `AutomatestHQ/chaos-engine` | CHAOS_ENGINE_REPOSITORY | [owner](../../harness/runtime/install_options.py#L126) |
| `source.ref` | `main` | --branch | [owner](../../harness/runtime/install_options.py#L137) |
| `source.version` | `latest` | --version | [owner](../../harness/runtime/install_options.py#L150) |
| `source.channel` | `main` | --channel | [owner](../../harness/runtime/install_options.py#L163) |
| `network.offline` | `false` | --offline | [owner](../../harness/runtime/install_options.py#L177) |
| `network.bundle` | `` | --from-bundle | [owner](../../harness/runtime/install_options.py#L192) |
| `network.ca_bundle` | `` | --ca-bundle | [owner](../../harness/runtime/install_options.py#L206) |
| `network.use_gh_token` | `true` | CHAOS_ENGINE_GH_AUTH | [owner](../../harness/runtime/install_options.py#L220) |
| `install.scope` | `user` | --scope | [owner](../../harness/runtime/install_options.py#L231) |
| `install.optimize` | `true` | --no-optimize | [owner](../../harness/runtime/install_options.py#L248) |
| `install.migrate_to_user` | `false` | --migrate-to-user | [owner](../../harness/runtime/install_options.py#L261) |
| `install.build_dsl` | `false` | --build-dsl, --init-dsl | [owner](../../harness/runtime/install_options.py#L277) |
| `install.distribution` | `portable` | --distribution | [owner](../../harness/runtime/install_options.py#L293) |
| `install.git_visibility` | `tracked` | --consumer, --tracked | [owner](../../harness/runtime/install_options.py#L306) |
| `instructions.mode` | `merge` | --mode | [owner](../../harness/runtime/install_options.py#L324) |
| `instructions.placement` | `top` | --instructions-placement | [owner](../../harness/runtime/install_options.py#L342) |
| `hosts.enabled` | `[]` | --hosts | [owner](../../harness/runtime/install_options.py#L356) |
| `hosts.infer` | `true` | --no-infer-hosts | [owner](../../harness/runtime/install_options.py#L371) |
| `hosts.portable_files` | `all` | --portable-hosts | [owner](../../harness/runtime/install_options.py#L386) |
| `hosts.grok.lean_skills` | `false` | --lean-grok-skills | [owner](../../harness/runtime/install_options.py#L400) |
| `hosts.register_plugins` | `true` | --no-register-plugins | [owner](../../harness/runtime/install_options.py#L415) |
| `components.memory` | `true` | --without-memory, --with-memory | [owner](../../harness/runtime/install_options.py#L32) |
| `components.mempalace` | `true` | --without-mempalace, --with-mempalace | [owner](../../harness/runtime/install_options.py#L33) |
| `components.graphify` | `true` | --without-graphify, --with-graphify | [owner](../../harness/runtime/install_options.py#L34) |
| `components.ponytail` | `true` | --without-ponytail, --with-ponytail | [owner](../../harness/runtime/install_options.py#L35) |
| `components.caveman` | `true` | --without-caveman, --with-caveman | [owner](../../harness/runtime/install_options.py#L36) |
| `components.icm-architect` | `true` | --without-icm-architect, --with-icm-architect | [owner](../../harness/runtime/install_options.py#L37) |
| `addons.enabled` | `[]` | CHAOS_ENGINE_ADDONS | [owner](../../harness/runtime/install_options.py#L431) |
| `addons.auto_detect` | `true` | --no-auto-addons | [owner](../../harness/runtime/install_options.py#L444) |
| `packs.shaft_skills_version` | `auto` | --shaft-skills-version | [owner](../../harness/runtime/install_options.py#L459) |
| `packs.post_install` | `true` | --skip-pack-post-install | [owner](../../harness/runtime/install_options.py#L472) |
| `mcp.publish` | `false` | --with-mcp, --without-mcp | [owner](../../harness/runtime/install_options.py#L487) |
| `mcp.servers` | `[]` | --mcp-servers | [owner](../../harness/runtime/install_options.py#L504) |
| `mcp.maven_tools.enabled` | `false` | --with-maven-tools | [owner](../../harness/runtime/install_options.py#L519) |
| `mcp.maven_tools.mode` | `native` | --maven-tools-mode | [owner](../../harness/runtime/install_options.py#L534) |
| `provision.tools` | `true` | --skip-tools | [owner](../../harness/runtime/install_options.py#L548) |
| `provision.prerequisites` | `auto` | --skip-prerequisites | [owner](../../harness/runtime/install_options.py#L563) |
| `paths.modify_user_path` | `true` | --no-modify-path | [owner](../../harness/runtime/install_options.py#L579) |
| `paths.bin_dir` | `` | --bin-dir | [owner](../../harness/runtime/install_options.py#L594) |
| `paths.cache_dir` | `` | CHAOS_ENGINE_CACHE_DIR | [owner](../../harness/runtime/install_options.py#L608) |
| `paths.data_dir` | `` | CHAOS_ENGINE_USER_DIR | [owner](../../harness/runtime/install_options.py#L619) |
| `cache.max_mb` | `0` | CHAOS_ENGINE_CACHE_MAX_MB | [owner](../../harness/runtime/install_options.py#L630) |
| `edits.policy` | `copy-aside` | --keep-edits | [owner](../../harness/runtime/install_options.py#L641) |
| `backups.keep` | `20` | --backup-keep | [owner](../../harness/runtime/install_options.py#L657) |
| `git_hooks.secret_guard` | `true` | --no-secret-guard | [owner](../../harness/runtime/install_options.py#L671) |
| `locks.project_wait_seconds` | `30` | CHAOS_ENGINE_LOCK_WAIT_SECONDS | [owner](../../harness/runtime/install_options.py#L686) |
| `hooks.guard_wait_ms` | `60000` | CHAOS_ENGINE_GUARD_WAIT_MS | [owner](../../harness/runtime/install_options.py#L697) |
| `stores.schedule` | `true` | --no-store-schedule | [owner](../../harness/runtime/install_options.py#L708) |
| `stores.schedule_at` | `03:15` | CHAOS_ENGINE_STORE_SCHEDULE_AT | [owner](../../harness/runtime/install_options.py#L723) |
| `stores.refresh_on_session` | `true` | CHAOS_ENGINE_STORE_REFRESH | [owner](../../harness/runtime/install_options.py#L734) |
| `stores.stall_seconds` | `120` | CHAOS_ENGINE_STALL_SECONDS | [owner](../../harness/runtime/install_options.py#L745) |
| `stores.graphify.extra_ignore` | `[]` |  | [owner](../../harness/runtime/install_options.py#L756) |
| `stores.mempalace.mine` | `` | CHAOS_ENGINE_MEMPALACE_MINE | [owner](../../harness/runtime/install_options.py#L766) |
| `stores.mempalace.full` | `` | CHAOS_ENGINE_MEMPALACE_FULL | [owner](../../harness/runtime/install_options.py#L777) |
| `stores.mempalace.collection` | `` | CHAOS_ENGINE_MEMPALACE_COLLECTION | [owner](../../harness/runtime/install_options.py#L788) |
| `session.resume_stale_days` | `7` | CHAOS_ENGINE_RESUME_STALE_DAYS | [owner](../../harness/runtime/install_options.py#L799) |
| `ui.interactive` | `false` | --interactive | [owner](../../harness/runtime/install_options.py#L810) |
| `ui.verbosity` | `normal` | -q, --quiet, --verbose | [owner](../../harness/runtime/install_options.py#L823) |
| `ui.color` | `auto` | --color | [owner](../../harness/runtime/install_options.py#L839) |
| `ui.ascii` | `false` | --ascii | [owner](../../harness/runtime/install_options.py#L853) |
| `overlay.path` | `.chaos-engine-user` |  | [owner](../../harness/runtime/install_options.py#L868) |
| `overlay.commit` | `false` |  | [owner](../../harness/runtime/install_options.py#L877) |
| `overlay.vault_mode` | `true` |  | [owner](../../harness/runtime/install_options.py#L886) |
| `freshness.maxAgeDays` | `30` |  | [owner](../../harness/runtime/install_options.py#L895) |
| `plan.sticky_comment` | `false` |  | [owner](../../harness/runtime/install_options.py#L904) |
| `plan.sticky_checklist` | `true` | CHAOS_ENGINE_STICKY_CHECKLIST | [owner](../../harness/runtime/install_options.py#L914) |
| `plan.auto_pane` | `true` | CHAOS_ENGINE_PLAN_AUTO_PANE | [owner](../../harness/runtime/install_options.py#L926) |
| `plan.pane_mode` | `auto` | CHAOS_ENGINE_PLAN_PANE_MODE | [owner](../../harness/runtime/install_options.py#L938) |
| `dry_run` | `false` | -n, --dry-run | [owner](../../harness/runtime/install_options.py#L950) |
| `yes` | `false` | --yes, --no-input | [owner](../../harness/runtime/install_options.py#L951) |
| `json` | `false` | --json | [owner](../../harness/runtime/install_options.py#L952) |
| `if_changed` | `false` | --if-changed | [owner](../../harness/runtime/install_options.py#L953) |
| `force` | `false` | --force | [owner](../../harness/runtime/install_options.py#L954) |
| `include_local` | `false` | --include-local | [owner](../../harness/runtime/install_options.py#L955) |
| `allow_dirty` | `false` | --allow-dirty | [owner](../../harness/runtime/install_options.py#L956) |
| `force_replace_source_tree` | `false` | --force-replace-source-tree | [owner](../../harness/runtime/install_options.py#L957) |
| `no_user_hooks` | `false` | --no-user-hooks | [owner](../../harness/runtime/install_options.py#L958) |
| `user_layer.hosts` | `[]` | --user-hosts | [owner](../../harness/runtime/install_options.py#L959) |
| `user_layer.hooks` | `[]` | --user-hooks | [owner](../../harness/runtime/install_options.py#L960) |
| `identity.policy` | `degrade` | CHAOS_ENGINE_IDENTITY_POLICY | [owner](../../harness/runtime/install_options.py#L961) |
| `hooks.disable_requires_owner_code` | `false` | CHAOS_ENGINE_HOOKS_DISABLE_OWNER_CODE | [owner](../../harness/runtime/install_options.py#L962) |
| `plan.pane_position` | `bottom` | CHAOS_ENGINE_PLAN_PANE_POSITION | [owner](../../harness/runtime/install_options.py#L963) |
| `plan.pane_rows` | `10` | CHAOS_ENGINE_PLAN_PANE_ROWS | [owner](../../harness/runtime/install_options.py#L964) |
| `plan.pane_size` | `0` | CHAOS_ENGINE_PLAN_PANE_SIZE | [owner](../../harness/runtime/install_options.py#L965) |
| `git.branch_prefixes` | `('ChaosEngine/',)` | CHAOS_ENGINE_BRANCH_PREFIXES | [owner](../../harness/runtime/install_options.py#L966) |
| `git.promotion_branches` | `[]` | CHAOS_ENGINE_PROMOTION_BRANCHES | [owner](../../harness/runtime/install_options.py#L967) |

## Environment

| Name | Class | Opt | Default | Effect | Source |
| --- | --- | --- | --- | --- | --- |
| `CE_ALLOW_BOX_LOCAL_AGENCY` | user | opt-in | `unset` | Set to 1… | [owner](../../harness/skills/local-agency/scripts/require_rog_freetoken.py#L24) |
| `CE_HOOKS_DISABLED` | user | opt-out | `unset` | Disable C… | [owner](../../harness/hooks/launch.py#L961) |
| `CE_HOOK_DAEMON` | user | opt-in | `unset` | Set to 1… | [owner](../../harness/hooks/hook_daemon.py#L500) |
| `CE_HOOK_DAEMON_SOCK` | user | value | `unset` | Unix sock… | [owner](../../harness/hooks/hook_daemon.py#L503) |
| `CE_HOOK_SESSION` | user | value | `unset` | Session i… | [owner](../../harness/hooks/hook_daemon.py#L502) |
| `CE_HOOK_TRACE` | user | value | `unset` | Write hoo… | [owner](../../harness/hooks/launch.py#L1010) |
| `CE_OPENCODE_GUARD_TIMEOUT_MS` | user | value | `unset` | Timeout i… | [owner](../../harness/runtime/hook_surfaces.py#L211) |
| `CE_OPENCODE_PYTHON` | user | value | `unset` | Explicit… | [owner](../../harness/runtime/hook_surfaces.py#L217) |
| `CE_OWNER_EMAIL` | user | value | `unset` | Expected… | [owner](../../harness/runtime/commit_identity.py#L194) |
| `CE_OWNER_IDENTITY` | user | value | `unset` | Combined… | [owner](../../harness/runtime/commit_identity.py#L190) |
| `CE_OWNER_NAME` | user | value | `unset` | Expected… | [owner](../../harness/runtime/commit_identity.py#L193) |
| `CE_SAME_ROOT_LIMIT` | user | value | `2` | Repeat th… | [owner](../../harness/packs/java/maven_tools.py#L1485) |
| `CHAOS_ALLOW_MAIN_PUSH` | user | opt-in | `unset` | Allows a… | [owner](../../harness/runtime/secret_guard.py#L988) |
| `CHAOS_ENGINE_ADDON_PATHS` | user | value | `unset` | Search pa… | [owner](../../harness/runtime/addon_catalog.py#L34) |
| `CHAOS_ENGINE_ALLOW_DOWNGRADE` | user | opt-in | `0` | Allow ins… | [owner](../../installer/bootstrap_parts/05.py#L750) |
| `CHAOS_ENGINE_ALLOW_LINKED_WORKTREE` | user | value | `unset` | Set to 1… | [owner](../../installer/install_parts/06.py#L70) |
| `CHAOS_ENGINE_ALLOW_MISSING_EVAL` | user | opt-out | `unset` | Set to 1… | [owner](../../harness/runtime/silent_verify.py#L130) |
| `CHAOS_ENGINE_ALLOW_NON_PROJECT` | user | opt-in | `0` | Allow pro… | [owner](../../installer/bootstrap_parts/05.py#L749) |
| `CHAOS_ENGINE_APPLY_UPDATE` | user | value | `unset` | Set to 1… | [owner](../../harness/hooks/lifecycle.py#L656) |
| `CHAOS_ENGINE_BACKUP_MAX_MB` | user | value | `50` | Maximum M… | [owner](../../harness/runtime/install_backup.py#L621) |
| `CHAOS_ENGINE_BUILD_DSL` | user | opt-in | `0` | Initializ… | [owner](../../installer/bootstrap_parts/06.py#L860) |
| `CHAOS_ENGINE_CLIENT_NAME_DENYLIST` | user | value | `unset` | Comma-sep… | [owner](../../installer/bootstrap_parts/00.py#L1224) |
| `CHAOS_ENGINE_CLIENT_PROBE_TIMEOUT` | user | value | `30` | Timeout i… | [owner](../../harness/runtime/hosts_parts/01.py#L466) |
| `CHAOS_ENGINE_COMPACT_REACK` | user | opt-in | `0` | Set to 1… | [owner](../../harness/hooks/lifecycle.py#L873) |
| `CHAOS_ENGINE_CONTEXT_WINDOW` | user | value | `unset` | Explicit… | [owner](../../harness/runtime/context_budget.py#L229) |
| `CHAOS_ENGINE_DEBUG` | user | value | `unset` | Set to 1… | [owner](../../installer/bootstrap_parts/06.py#L21) |
| `CHAOS_ENGINE_DRAFT_SKILL_PRS` | user | opt-in | `unset` | Set to 1,… | [owner](../../harness/runtime/draft_skill_pr.py#L39) |
| `CHAOS_ENGINE_ENFORCE_PLAN_APPROVAL` | user | opt-in | `0` | When 1, t… | [owner](../../harness/runtime/plan_gate.py#L25) |
| `CHAOS_ENGINE_ENFORCE_RESEARCH_RECEIPT` | user | opt-in | `unset` | Set to a… | [owner](../../harness/hooks/guard_parts/02.py#L1987) |
| `CHAOS_ENGINE_EXECUTION_MODE` | user | opt-in | `single` | Override… | [owner](../../harness/hooks/delegation_gate.py#L1652) |
| `CHAOS_ENGINE_EXTERNAL_BRAIN` | user | value | `` | Root dire… | [owner](../../harness/runtime/chaosbrain_heal.py#L746) |
| `CHAOS_ENGINE_FILE_ISSUE` | user | value | `unset` | Set to 1… | [owner](../../installer/bootstrap_parts/00.py#L1358) |
| `CHAOS_ENGINE_FORCE_PATH_DIRS` | user | opt-in | `unset` | Set to 1… | [owner](../../harness/hooks/launch.js#L246) |
| `CHAOS_ENGINE_FORCE_REPROVISION` | owner | opt-in | `unset` | Set to 1… | [owner](../../harness/runtime/dependencies_parts/04.py#L1517) |
| `CHAOS_ENGINE_GRAPHIFY_NO_CLUSTER` | user | opt-in | `unset` | Set to 1… | [owner](../../harness/runtime/stores_parts/01.py#L497) |
| `CHAOS_ENGINE_HOOKS` | user | opt-out | `unset` | Set to of… | [owner](../../harness/hooks/launch.js#L398) |
| `CHAOS_ENGINE_HOOKS_DISABLE_OWNER_CODE` | user | opt-in | `0` | Require o… | [owner](../../harness/runtime/hooks_cli.py#L90) |
| `CHAOS_ENGINE_HYPERLINKS` | user | value | `unset` | Set 0 or… | [owner](../../installer/bootstrap_parts/00.py#L1014) |
| `CHAOS_ENGINE_IDENTITY_POLICY` | user | value | `degrade` | Weak-iden… | [owner](../../harness/hooks/kernel_parts/01.py#L338) |
| `CHAOS_ENGINE_INSTALL_SCOPE` | user | value | `project` | Host inst… | [owner](../../installer/install_parts/03.py#L1207) |
| `CHAOS_ENGINE_JSON` | user | value | `unset` | Set to 1… | [owner](../../installer/bootstrap_parts/00.py#L959) |
| `CHAOS_ENGINE_KEEP_BACKUP` | user | opt-in | `0` | Preserve… | [owner](../../installer/bootstrap_parts/05.py#L667) |
| `CHAOS_ENGINE_LEARNING_PREAUTHORIZED` | user | opt-in | `unset` | Set to 1… | [owner](../../harness/hooks/session_scratch.py#L629) |
| `CHAOS_ENGINE_LOCAL_RUNTIME_SERVICE` | user | value | `unset` | Optional… | [owner](../../harness/skills/local-runtimes/scripts/local-openai-compat/budget.py#L492) |
| `CHAOS_ENGINE_LOOPBACK_URL` | user | value | `unset` | Optional… | [owner](../../harness/runtime/context_budget.py#L174) |
| `CHAOS_ENGINE_MANAGED_PYTHON_VERSION` | user | value | `unset` | Python ve… | [owner](../../install.ps1#L664) |
| `CHAOS_ENGINE_MEMORY` | user | opt-out | `unset` | Override… | [owner](../../harness/runtime/retrieve_parts/00.py#L905) |
| `CHAOS_ENGINE_MEMPALACE_BACKEND` | user | value | `unset` | Palace ba… | [owner](../../harness/runtime/stores_parts/00.py#L292) |
| `CHAOS_ENGINE_MEMPALACE_MINE_CODE` | user | opt-in | `unset` | Set to 0… | [owner](../../harness/runtime/corpus_split.py#L33) |
| `CHAOS_ENGINE_MODEL_SLOTS` | user | value | `unset` | Defers st… | [owner](../../harness/runtime/stores_parts/01.py#L1462) |
| `CHAOS_ENGINE_NO_INPUT` | user | value | `unset` | Set to 1… | [owner](../../installer/bootstrap_parts/02.py#L1775) |
| `CHAOS_ENGINE_NO_OPTIMIZE` | owner | opt-in | `unset` | Set to 1… | [owner](../../installer/bootstrap_parts/05.py#L214) |
| `CHAOS_ENGINE_OPENCODE_WINDOWS_MIRROR` | user | opt-in | `unset` | Set to 1… | [owner](../../harness/runtime/user_layer.py#L1385) |
| `CHAOS_ENGINE_ORG_HUB` | user | opt-out | `unset` | Set to of… | [owner](../../harness/runtime/org_lessons_parts/constants.py#L49) |
| `CHAOS_ENGINE_OVERWRITE_EDITS` | user | opt-in | `0` | Overwrite… | [owner](../../installer/bootstrap_parts/05.py#L751) |
| `CHAOS_ENGINE_OWNER_FINISH_GOAL` | user | value | `unset` | Goal stri… | [owner](../../harness/runtime/task_ledger.py#L112) |
| `CHAOS_ENGINE_PLAN_TASK` | user | value | `session` | Delegatio… | [owner](../../harness/hooks/delegation_gate.py#L3497) |
| `CHAOS_ENGINE_PLATFORM` | user | value | `unset` | Overrides… | [owner](../../harness/hooks/launch.js#L244) |
| `CHAOS_ENGINE_PLAYWRIGHT_MCP_VERSION` | user | value | `unset` | Playwrigh… | [owner](../../harness/runtime/mcp_cli_config.py#L23) |
| `CHAOS_ENGINE_PROBE_TIMEOUT_SECONDS` | user | value | `30` | Timeout i… | [owner](../../harness/runtime/dependencies_parts/00.py#L87) |
| `CHAOS_ENGINE_PROJECT_ROOT` | user | value | `unset` | Override… | [owner](../../harness/hooks/reflection.py#L1330) |
| `CHAOS_ENGINE_QUIET` | user | value | `unset` | Set to 1… | [owner](../../installer/bootstrap_parts/00.py#L220) |
| `CHAOS_ENGINE_RELEASE_FEED` | user | value | `unset` | Override… | [owner](../../harness/hooks/lifecycle.py#L606) |
| `CHAOS_ENGINE_RELEASE_VERSION` | user | value | `unset` | Pin targe… | [owner](../../harness/hooks/lifecycle.py#L607) |
| `CHAOS_ENGINE_REVIEW_CAP_LIFT` | user | opt-in | `unset` | Owner lif… | [owner](../../harness/hooks/delegation_gate.py#L107) |
| `CHAOS_ENGINE_SHAFT_AUTO_TOOLS` | user | value | `unset` | When 1, a… | [owner](../../harness/packs/shaft/sync.py#L1234) |
| `CHAOS_ENGINE_SHAFT_FORCE` | user | opt-in | `unset` | When 1, b… | [owner](../../harness/packs/shaft/provision.py#L178) |
| `CHAOS_ENGINE_SIGNIFICANCE_CAPTURE` | user | opt-in | `unset` | Set to 1… | [owner](../../harness/runtime/significance.py#L243) |
| `CHAOS_ENGINE_SKIP_CHAOSBRAIN_HEAL` | user | opt-out | `unset` | Set to 1… | [owner](../../harness/hooks/entry_gate.py#L346) |
| `CHAOS_ENGINE_SKIP_UPDATE_CHECK` | user | opt-out | `unset` | Set to 1… | [owner](../../harness/hooks/lifecycle.py#L647) |
| `CHAOS_ENGINE_SKIP_WORKER_ENTRY` | user | opt-in | `unset` | Set to 1… | [owner](../../harness/hooks/delegation_gate.py#L3363) |
| `CHAOS_ENGINE_SMALL_WINDOW_THRESHOLD` | user | value | `256000` | Threshold… | [owner](../../harness/runtime/context_budget.py#L61) |
| `CHAOS_ENGINE_STORE_MAX_WALL_SECONDS` | user | value | `7200` | Upper wal… | [owner](../../harness/runtime/stores_parts/00.py#L1805) |
| `CHAOS_ENGINE_STORE_WALL_SECONDS` | user | value | `900` | Base wall… | [owner](../../harness/runtime/stores_parts/00.py#L1800) |
| `CHAOS_ENGINE_TOKEN_BUDGET` | user | value | `balanced` | Selects u… | [owner](../../harness/hooks/lifecycle.py#L116) |
| `CHAOS_ENGINE_TOOL_INSTALL_TIMEOUT` | user | value | `900` | Seconds a… | [owner](../../harness/runtime/dependencies_parts/04.py#L1014) |
| `CHAOS_ENGINE_TRACE` | user | opt-in | `off` | Opt-in lo… | [owner](../../harness/runtime/trace_recorder.py#L17) |
| `CHAOS_ENGINE_UPSTREAM_REPO` | user | value | `unset` | Override… | [owner](../../harness/hooks/session_scratch.py#L347) |
| `CHAOS_ENGINE_USER_HOOKS` | user | value | `unset` | Hosts to… | [owner](../../installer/install_parts/07.py#L1726) |
| `CHAOS_ENGINE_USER_LAUNCH` | user | value | `unset` | OpenCode… | [owner](../../harness/runtime/user_layer.py#L457) |
| `CHAOS_ENGINE_VERBOSE` | user | value | `unset` | Set to 1… | [owner](../../installer/bootstrap_parts/00.py#L266) |
| `CHAOS_ENGINE_WITHOUT` | user | opt-out | `unset` | Comma-sep… | [owner](../../harness/runtime/install_config.py#L389) |
| `CHAOS_ENGINE_WRITER_HEALTH` | user | value | `unset` | Skips wri… | [owner](../../harness/skills/local-agency/scripts/dispatch.py#L1410) |
| `CHAOS_RADIO_SILENCE` | user | opt-in | `unset` | Blocks ow… | [owner](../../harness/runtime/radio_silence.py#L7) |

## Keywords

| Phrase | Kind | Enforced by | Effect | Source |
| --- | --- | --- | --- | --- |
| `--allow-cloud` | owner-phrase | prose | Allows the Om… | [owner](../../harness/references/execution-workflows.md#L1) |
| `babysit and merge it when green` | owner-phrase | prose | Selects the w… | [owner](../../harness/references/work-github-playbook.md#L1) |
| `blocking: unverifiable` | status-token | prose | The only allo… | [owner](../../harness/skills/chaos-engine/SKILL.md#check-and-deliver) |
| `CE_BRIEF_LOCATORS:` | brief-marker | code | Closing line… | [owner](../../harness/skills/local-agency/scripts/design_turn_gate.py#L11) |
| `ce_load: required` | brief-marker | code | A local worke… | [owner](../../harness/skills/local-agency/scripts/worker_ce_entry.py#L24) |
| `delegate` | owner-phrase | code | Selects a wri… | [owner](../../harness/hooks/delegation_gate.py#L1) |
| `delegate card` | brief-marker | prose | Short card a… | [owner](../../harness/references/delegate-card.md#L1) |
| `deliver` | owner-phrase | prose | Keep going un… | [owner](../../harness/references/execution-workflows.md#L1) |
| `do not merge` | owner-phrase | code | Counts as out… | [owner](../../harness/hooks/guard_parts/00.py#L274) |
| `Done` | status-token | prose | Say Done only… | [owner](../../harness/skills/pre-done-self-review/SKILL.md#L1) |
| `HALT` | status-token | prose | Named stop th… | [owner](../../harness/references/execution-workflows.md#L1) |
| `ICM this` | owner-phrase | prose | Routes to the… | [owner](../../harness/runtime/harness_index.py#L161) |
| `Learning Session` | ritual | code | Required afte… | [owner](../../harness/hooks/guard_parts/00.py#L252) |
| `NEEDS-HUMAN` | status-token | prose | Human-only bl… | [owner](../../harness/references/execution-workflows.md#L1) |
| `normal mode` | owner-phrase | code | Turns off bot… | [owner](../../harness/hooks/lifecycle.py#L229) |
| `ORCHESTRATOR + PARALLEL IMPLEMENTERS` | workflow | prose | Owner opt-in… | [owner](../../harness/references/execution-workflows.md#L1) |
| `ORCHESTRATOR + SINGLE IMPLEMENTER` | workflow | prose | Default orche… | [owner](../../harness/references/execution-workflows.md#L1) |
| `out of scope` | owner-phrase | code | Marks a named… | [owner](../../harness/hooks/guard_parts/00.py#L266) |
| `PDCA cap` | ritual | prose | At most three… | [owner](../../harness/references/delivery-cycle.md#L1) |
| `person-only attestation` | principle | prose | The agent wil… | [owner](../../harness/companions/ethics-card.md#L1) |
| `chaos-engine:agentic` | pr-marker | code | Marks an agen… | [owner](../../harness/hooks/guard_parts/00.py#L1270) |
| `proceed unattended` | owner-phrase | prose | Enables adapt… | [owner](../../harness/references/process-owner-scrum-master.md#L1) |
| `process-owner` | role | prose | Scrum-master… | [owner](../../harness/references/roles.md#L1) |
| `radio silence` | mode | code | Blocks owner-… | [owner](../../harness/runtime/radio_silence.py#L7) |
| `rung=free` | receipt-token | code | Delegation re… | [owner](../../harness/hooks/delegation_gate.py#L1) |
| `retrieve: used` | receipt-token | code | Required reco… | [owner](../../harness/hooks/guard_parts/00.py#L1) |
| `review_cap` | receipt-token | code | Two adversari… | [owner](../../harness/hooks/delegation_gate.py#L23) |
| `implementer` | role | code | Implements on… | [owner](../../harness/hooks/kernel.py#L25) |
| `mechanical-helper` | role | code | Deterministic… | [owner](../../harness/hooks/kernel.py#L28) |
| `orchestrator` | role | code | Plans, synthe… | [owner](../../harness/hooks/kernel.py#L24) |
| `reviewer` | role | code | Independent r… | [owner](../../harness/hooks/kernel.py#L26) |
| `tester` | role | code | Reproduces be… | [owner](../../harness/hooks/kernel.py#L27) |
| `SOLO` | workflow | prose | One tightly c… | [owner](../../harness/references/execution-workflows.md#L1) |
| `explicit status request` | owner-phrase | prose | Forces a fres… | [owner](../../harness/references/execution-workflows.md#L1) |
| `step back` | principle | prose | After two fai… | [owner](../../harness/identity.md#principles) |
| `stop caveman` | owner-phrase | code | Turns off the… | [owner](../../harness/hooks/lifecycle.py#L232) |
| `stop ponytail` | owner-phrase | code | Turns off the… | [owner](../../harness/hooks/lifecycle.py#L234) |
| `supersede` | owner-phrase | prose | Open one repl… | [owner](../../harness/skills/kanban/SKILL.md#L1) |
| `tool.py entry` | owner-phrase | code | Hookless bots… | [owner](../../harness/tool.py#L486) |
| `one file` | mode | code | Triage depth… | [owner](../../harness/hooks/lifecycle.py#L38) |
| `work as orchestrator` | owner-phrase | prose | Selects orche… | [owner](../../harness/references/execution-workflows.md#L1) |
| `X-turn PDCA loop` | ritual | prose | Runs X consec… | [owner](../../harness/references/delivery-cycle.md#x-turn-pdca-loop) |

## Status codes

| Code | Meaning | Source |
| --- | --- | --- |
| `CE_CANCELLED` | Cancelled b… | [owner](../../harness/hooks/kernel_parts/00.py#L1712) |
| `CE_CONFIG_INVALID` | Invalid con… | [owner](../configuration.md#L15) |
| `CE_CONFIG_REPLACE_FROM_FILE` | replace for… | [owner](../configuration.md#L5) |
| `CE_CONFIG_SECRET` | Secret key… | [owner](../configuration.md#L5) |
| `CE_CORE_MISSING` | Core overla… | [owner](../../installer/install_parts/01.py#L609) |
| `CE_DELETE_GUARD` | Unsafe dele… | [owner](../../harness/runtime/instruction_mode.py#L341) |
| `CE_DEPENDENCY_RECEIPT_MISSING` | Deps receip… | [owner](../../installer/install_parts/01.py#L654) |
| `CE_DIAGNOSTIC_UNAVAILABLE` | Diagnostic… | [owner](../../installer/install_parts/08.py#L834) |
| `CE_DUAL_GROK_HOOKS` | Duplicate G… | [owner](../../installer/install_parts/05.py#L161) |
| `CE_GROK_INSPECT_FAILED` | grok inspec… | [owner](../../harness/runtime/hosts_parts/06.py#L1139) |
| `CE_GROK_PROJECT_UNBOUND` | Grok projec… | [owner](../../harness/runtime/hosts_parts/06.py#L1187) |
| `CE_HOOKS_PROBE_FAILED` | Hook runtim… | [owner](../../installer/install_parts/04.py#L1622) |
| `CE_HOSTS_RECEIPT_MISSING` | Hosts recei… | [owner](../../installer/install_parts/01.py#L417) |
| `CE_HOST_ADAPTER_DRIFT` | Host adapte… | [owner](../../installer/install_parts/01.py#L690) |
| `CE_IDENTITY_DEGRADED` | Weak/missin… | [owner](../../harness/hooks/kernel_parts/01.py#L441) |
| `CE_INVALID_RULESET` | Invalid hoo… | [owner](../../harness/hooks/kernel_parts/01.py#L366) |
| `CE_INVALID_TRANSITION` | Invalid lif… | [owner](../../harness/hooks/kernel_parts/01.py#L482) |
| `CE_LIFECYCLE_STATE` | Lifecycle s… | [owner](../../harness/hooks/kernel_parts/01.py#L740) |
| `CE_LIVESEO_WRITEOUT` | LiveSEO wri… | [owner](../../addons/design-skills/scripts/liveseo_gates.py#L52) |
| `CE_MANAGED_PYTHON_MISSING` | Managed Pyt… | [owner](../../installer/install_parts/04.py#L1620) |
| `CE_MEMORY_ORIGIN_MAIN_DESYNC` | Primary HEA… | [owner](../../harness/runtime/hosts_parts/01.py#L426) |
| `CE_MEMPALACE_UNINITIALIZED` | MemPalace u… | [owner](../../harness/runtime/hosts_parts/01.py#L325) |
| `CE_MODE_CONSUMER_CONFLICT` | --consumer… | [owner](../../harness/runtime/instruction_mode.py#L364) |
| `CE_MODE_REPLACE_BACKUP` | Replace bac… | [owner](../../harness/runtime/instruction_mode.py#L402) |
| `CE_MODE_REPLACE_DIRTY` | Dirty file… | [owner](../../harness/runtime/instruction_mode.py#L380) |
| `CE_MODE_REPLACE_NEEDS_YES` | Non-TTY rep… | [owner](../../harness/runtime/instruction_mode.py#L374) |
| `CE_MODE_REPLACE_SOURCE_TREE` | Refused on… | [owner](../../harness/runtime/instruction_mode.py#L367) |
| `CE_MODE_REPLACE_UNSUPPORTED` | Replace uns… | [owner](../../installer/bootstrap_parts/05.py#L498) |
| `CE_MODE_RESTORE_STAMP` | Bad restore… | [owner](../../installer/install_parts/08.py#L786) |
| `CE_MODE_SCOPE_CONFLICT` | --scope use… | [owner](../../harness/runtime/instruction_mode.py#L362) |
| `CE_OK` | Event passe… | [owner](../../harness/hooks/kernel_parts/01.py#L429) |
| `CE_OPENBOT_SKILL_MISSING` | OpenBot ski… | [owner](../../installer/install_parts/04.py#L802) |
| `CE_RETRIEVE_DEGRADED` | Retrieve st… | [owner](../../harness/runtime/overlay_match.py#L537) |
| `CE_SCOPE_USER_UNSUPPORTED` | User scope… | [owner](../../installer/bootstrap_parts/05.py#L505) |
| `CE_SCOPE_USER_WROTE_PROJECT` | User scope… | [owner](../../installer/install_parts/07.py#L1748) |
| `CE_SESSION_MISSING_STOP` | Stop missin… | [owner](../../harness/hooks/kernel_parts/00.py#L1740) |
| `CE_SESSION_REQUIRED` | Verified se… | [owner](../../harness/hooks/kernel_parts/00.py#L1730) |
| `CE_SESSION_REQUIRED_FOR_GATE` | Operation r… | [owner](../../harness/hooks/guard_parts/03.py#L2781) |
| `CE_STOP_COMPLETE` | Stop passed… | [owner](../../harness/hooks/kernel_parts/00.py#L1749) |
| `CE_STOP_INCOMPLETE` | Stop gate i… | [owner](../../harness/hooks/kernel_parts/01.py#L471) |
| `CE_TERMINAL_REPLAY` | Replayed te… | [owner](../../harness/hooks/kernel_parts/01.py#L388) |
| `CE_TIMEOUT` | Hook timed… | [owner](../../harness/hooks/kernel_parts/00.py#L1721) |
| `CE_UNKNOWN_EVENT` | Unknown hoo… | [owner](../../harness/hooks/kernel_parts/01.py#L404) |
| `CE_UNKNOWN_PHASE` | Unknown lif… | [owner](../../harness/hooks/kernel_parts/01.py#L377) |
| `CE_USER_CODEX_OVERRIDE` | Codex AGENT… | [owner](../../harness/runtime/user_layer.py#L1343) |
| `CE_WIPED_RUNTIME` | Runtime tre… | [owner](../../installer/install_parts/01.py#L643) |

## Commands

Subcommands. Routes stay in the keywords glossary.

| Command | Source |
| --- | --- |
| `status` | [owner](../../installer/install_parts/06.py#L127) |
| `doctor` | [owner](../../installer/install_parts/06.py#L127) |
| `rollback` | [owner](../../installer/install_parts/06.py#L127) |
| `uninstall` | [owner](../../installer/install_parts/06.py#L127) |
| `install` | [owner](../../installer/install_parts/06.py#L96) |
| `repair` | [owner](../../installer/install_parts/06.py#L111) |
| `heal` | [owner](../../installer/install_parts/06.py#L172) |
| `addons` | [owner](../../installer/install_parts/06.py#L179) |
| `explain` | [owner](../../installer/install_parts/06.py#L184) |
| `bundle` | [owner](../../installer/install_parts/06.py#L196) |
| `cache` | [owner](../../installer/install_parts/06.py#L200) |
| `status` | [owner](../../installer/install_parts/06.py#L202) |
| `purge` | [owner](../../installer/install_parts/06.py#L204) |
| `init` | [owner](../../installer/install_parts/06.py#L208) |
| `upgrade` | [owner](../../installer/install_parts/06.py#L228) |
| `verify` | [owner](../../installer/install_parts/06.py#L241) |
| `restore-edits` | [owner](../../installer/install_parts/06.py#L243) |
| `config` | [owner](../../installer/install_parts/06.py#L246) |
| `show` | [owner](../../installer/install_parts/06.py#L248) |
| `path` | [owner](../../installer/install_parts/06.py#L249) |
| `validate` | [owner](../../installer/install_parts/06.py#L250) |
| `set` | [owner](../../installer/install_parts/06.py#L251) |
| `migrate-paths` | [owner](../../installer/install_parts/06.py#L252) |
| `restore` | [owner](../../installer/install_parts/06.py#L268) |
| `instructions` | [owner](../../installer/install_parts/06.py#L274) |
