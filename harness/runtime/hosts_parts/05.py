from __future__ import annotations
def desired_content(
    before: dict[str, bytes | None],
    maven_runtime: tuple[Path, Path] | None | bool = False,
    project_name: str = "project",
    plugin_version: str = "1.0.0",
    dependency_runtime: Path | None = None,
    account_commands: dict[str, str] | None = None,
    maven_docker: tuple[str, str] | None = None,
    project: Path | None = None,
    keep_edits: bool = True,
) -> dict[str, bytes]:
    if maven_runtime is False:
        maven_runtime = discover_maven_tools_runtime()
    if engine_source_checkout(project):
        maven_runtime = None
        maven_docker = None
    managed_python = None
    managed_node = None
    if dependency_runtime is not None:
        scripts = "Scripts" if os.name == "nt" else "bin"
        managed_python = dependency_runtime / "uv-tools/mempalace" / scripts / ("python.exe" if os.name == "nt" else "python")
        managed_node = dependency_runtime / ("node/node.exe" if os.name == "nt" else "node/bin/node")
    elif account_commands is not None:
        python = account_commands.get("python3")
        node = account_commands.get("node")
        if not python or not node:
            raise ValueError("account Python/Node executable receipt is incomplete")
        managed_python = Path(python)
        managed_node = Path(node)
    adapters = (
        ".agents/skills/chaos-engine/SKILL.md",
        ".claude/skills/chaos-engine/SKILL.md",
        ".github/skills/chaos-engine/SKILL.md",
    )
    tree = INSTALLED_TREE
    profile = selected_profile_name(project, tree)
    after = {
        relative: skill_adapter_bytes(tree, profile=None) for relative in adapters
    }
    if profile:
        after[".agents/skills/chaos-engine/SKILL.md"] = skill_adapter_bytes(
            tree, profile=profile
        )
    after[GROK_ROUTER_SKILL] = skill_adapter_bytes(tree, profile=None)
    stub_readme = (
        "# Installed agent harness\n\n"
        "- `chaos-engine/`: canonical skill adapter.\n"
        "- `../../plugins/chaos-engine/`: installed plugin and lifecycle hook.\n"
        "- `../../plugins/caveman/`: pinned Caveman skill and hooks.\n"
        "- `../../plugins/ponytail/`: pinned Ponytail skill and hooks.\n- `../../plugins/icm-architect/`: pinned ICM Architect skill (advisory).\n"
        "- `.chaos-engine/`: canonical skills, playbooks, tools, and policy.\n"
    ).encode()
    after[".agents/skills/README.md"] = (
        before.get(".agents/skills/README.md") or stub_readme
    )
    plugin_entry = {
        "name": "chaos-engine",
        "source": {"source": "local", "path": agents_plugin_path("chaos-engine")},
        "policy": {
            "installation": "INSTALLED_BY_DEFAULT",
            "authentication": "ON_INSTALL",
        },
        "category": "Developer Tools",
    }
    marketplace_before = before[".agents/plugins/marketplace.json"]
    if marketplace_before is None:
        marketplace = {
            "name": "chaos-engine-project",
            "interface": {"displayName": "ChaosEngine Project"},
            "plugins": [],
        }
    else:
        try:
            marketplace = json.loads(marketplace_before)
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ValueError("invalid plugin marketplace configuration") from error
        if not isinstance(marketplace, dict) or not isinstance(marketplace.get("plugins"), list):
            raise ValueError("invalid plugin marketplace configuration")
    caveman_entry = {
        "name": CAVEMAN_PLUGIN_NAME,
        "source": {"source": "local", "path": agents_plugin_path("caveman")},
        "policy": {
            "installation": "INSTALLED_BY_DEFAULT",
            "authentication": "ON_INSTALL",
        },
        "category": "Productivity",
    }
    ponytail_entry = {
        "name": PONYTAIL_PLUGIN_NAME,
        "source": {"source": "local", "path": agents_plugin_path("ponytail")},
        "policy": {
            "installation": "INSTALLED_BY_DEFAULT",
            "authentication": "ON_INSTALL",
        },
        "category": "Productivity",
    }
    icm_entry = {
        "name": ICM_ARCHITECT_PLUGIN_NAME,
        "source": {"source": "local", "path": agents_plugin_path("icm-architect")},
        "policy": {
            "installation": codex_plugin_installation(ICM_ARCHITECT_PLUGIN_NAME),
            "authentication": "ON_INSTALL",
        },
        "category": "Productivity",
    }
    existing_plugin = next(
        (item for item in marketplace["plugins"] if isinstance(item, dict) and item.get("name") == "chaos-engine"),
        None,
    )
    existing_caveman = next(
        (
            item
            for item in marketplace["plugins"]
            if isinstance(item, dict) and item.get("name") == CAVEMAN_PLUGIN_NAME
        ),
        None,
    )
    existing_ponytail = next(
        (
            item
            for item in marketplace["plugins"]
            if isinstance(item, dict) and item.get("name") == PONYTAIL_PLUGIN_NAME
        ),
        None,
    )
    existing_icm = next(
        (
            item
            for item in marketplace["plugins"]
            if isinstance(item, dict) and item.get("name") == ICM_ARCHITECT_PLUGIN_NAME
        ),
        None,
    )
    agents_collision = (
        (existing_plugin is not None and not _owned_plugin_row(existing_plugin, plugin_entry))
        or (existing_caveman is not None and not _owned_plugin_row(existing_caveman, caveman_entry))
        or (existing_ponytail is not None and not _owned_plugin_row(existing_ponytail, ponytail_entry))
        or (existing_icm is not None and not _owned_plugin_row(existing_icm, icm_entry))
    )
    desired_agents_marketplace = {
        "name": marketplace.get("name", "chaos-engine-project"),
        "plugins": [plugin_entry, caveman_entry, ponytail_entry, icm_entry],
    }
    if "interface" in marketplace:
        desired_agents_marketplace["interface"] = marketplace["interface"]
    if agents_collision:
        _note_merge_handoff(
            ".agents/plugins/marketplace.json",
            "plugin marketplace entry exists with unknown ownership",
            json.dumps(desired_agents_marketplace, indent=2, sort_keys=True) + "\n",
        )
        _rewrite_agents_collision_sources(marketplace)
        after[".agents/plugins/marketplace.json"] = (
            json.dumps(marketplace, indent=2, sort_keys=True) + "\n"
        ).encode()
    else:
        if existing_plugin is None:
            marketplace["plugins"].append(plugin_entry)
        if existing_caveman is None:
            marketplace["plugins"].append(caveman_entry)
        if existing_ponytail is None:
            marketplace["plugins"].append(ponytail_entry)
        if existing_icm is None:
            marketplace["plugins"].append(icm_entry)
        _adopt_plugin_source(existing_plugin, plugin_entry)
        _adopt_plugin_source(existing_caveman, caveman_entry)
        _adopt_plugin_source(existing_ponytail, ponytail_entry)
        _adopt_plugin_source(existing_icm, icm_entry)
        after[".agents/plugins/marketplace.json"] = (
            json.dumps(marketplace, indent=2, sort_keys=True) + "\n"
        ).encode()
    claude_plugin_entry = {
        "name": "chaos-engine",
        "source": local_plugin_path("chaos-engine"),
        "description": "Neutral project-local agent harness.",
        "version": plugin_version,
    }
    claude_marketplace_before = before[".claude-plugin/marketplace.json"]
    if claude_marketplace_before is None:
        claude_marketplace = {
            "name": "chaos-engine-project",
            "owner": {"name": "ChaosEngine contributors"},
            "description": "Neutral project-local agent harness.",
            "plugins": [],
        }
    else:
        try:
            claude_marketplace = json.loads(claude_marketplace_before)
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ValueError("invalid Claude marketplace configuration") from error
        if (
            not isinstance(claude_marketplace, dict)
            or not isinstance(claude_marketplace.get("name"), str)
            or not claude_marketplace["name"].strip()
            or not isinstance(claude_marketplace.get("plugins"), list)
            or any(
                not isinstance(item, dict) or not isinstance(item.get("name"), str)
                for item in claude_marketplace.get("plugins", [])
            )
        ):
            raise ValueError("invalid Claude marketplace configuration")
    existing_claude_plugin = next(
        (
            item
            for item in claude_marketplace["plugins"]
            if isinstance(item, dict) and item.get("name") == "chaos-engine"
        ),
        None,
    )
    stopped = owned_claude_plugin_version_bytes(
        project,
        claude_marketplace,
        existing_claude_plugin,
        claude_plugin_entry,
        claude_marketplace_before,
        plugin_version,
    )
    if stopped is not None:
        after[".claude-plugin/marketplace.json"] = stopped
        claude_marketplace = None
    if claude_marketplace is not None and existing_claude_plugin is None:
        claude_marketplace["plugins"].append(claude_plugin_entry)
    if claude_marketplace is not None:
        caveman_claude_entry = {
            "name": CAVEMAN_PLUGIN_NAME,
            "source": local_plugin_path("caveman"),
            "description": "Ultra-compressed communication mode.",
            "version": CAVEMAN_PLUGIN_VERSION,
            "skills": ["./caveman"],
        }
        existing_caveman = next(
            (
                item
                for item in claude_marketplace["plugins"]
                if isinstance(item, dict) and item.get("name") == CAVEMAN_PLUGIN_NAME
            ),
            None,
        )
        if existing_caveman is not None and existing_caveman != caveman_claude_entry:
            if existing_caveman.get("skills") in (None, []):
                existing_caveman["skills"] = caveman_claude_entry["skills"]
            _adopt_plugin_source(existing_caveman, caveman_claude_entry)
        ponytail_claude_entry = {
            "name": PONYTAIL_PLUGIN_NAME,
            "source": local_plugin_path("ponytail"),
            "description": "Laziest solution that actually works.",
            "version": PONYTAIL_PLUGIN_VERSION,
            "skills": ["./ponytail"],
        }
        existing_ponytail = next(
            (
                item
                for item in claude_marketplace["plugins"]
                if isinstance(item, dict) and item.get("name") == PONYTAIL_PLUGIN_NAME
            ),
            None,
        )
        if existing_ponytail is not None and existing_ponytail != ponytail_claude_entry:
            if existing_ponytail.get("skills") in (None, []):
                existing_ponytail["skills"] = ponytail_claude_entry["skills"]
            _adopt_plugin_source(existing_ponytail, ponytail_claude_entry)
        icm_claude_entry = {
            "name": ICM_ARCHITECT_PLUGIN_NAME,
            "source": local_plugin_path("icm-architect"),
            "description": "ICM workspaces: folder structure as agent architecture.",
            "version": ICM_ARCHITECT_PLUGIN_VERSION,
            "skills": ["./icm-architect"],
        }
        existing_icm = next(
            (
                item
                for item in claude_marketplace["plugins"]
                if isinstance(item, dict) and item.get("name") == ICM_ARCHITECT_PLUGIN_NAME
            ),
            None,
        )
        if existing_icm is not None and existing_icm != icm_claude_entry:
            if existing_icm.get("skills") in (None, []):
                existing_icm["skills"] = icm_claude_entry["skills"]
            _adopt_plugin_source(existing_icm, icm_claude_entry)
        companion_collision = (
            (existing_caveman is not None and existing_caveman != caveman_claude_entry)
            or (
                existing_ponytail is not None
                and existing_ponytail != ponytail_claude_entry
            )
            or (existing_icm is not None and existing_icm != icm_claude_entry)
        )
        if companion_collision:
            _note_merge_handoff(
                ".claude-plugin/marketplace.json",
                "plugin marketplace entry exists with unknown ownership",
                json.dumps(
                    {
                        "plugins": [
                            claude_plugin_entry,
                            caveman_claude_entry,
                            ponytail_claude_entry,
                            icm_claude_entry,
                        ]
                    },
                    indent=2,
                    sort_keys=True,
                )
                + "\n",
            )
            after[".claude-plugin/marketplace.json"] = (
                b"" if claude_marketplace_before is None else claude_marketplace_before
            )
            claude_marketplace = None
        else:
            if existing_caveman is None:
                claude_marketplace["plugins"].append(caveman_claude_entry)
            if existing_ponytail is None:
                claude_marketplace["plugins"].append(ponytail_claude_entry)
            if existing_icm is None:
                claude_marketplace["plugins"].append(icm_claude_entry)
            after[".claude-plugin/marketplace.json"] = (
                json.dumps(claude_marketplace, indent=2, sort_keys=True) + "\n"
            ).encode()
    plugin_manifest = {
        "name": "chaos-engine",
        "version": plugin_version,
        "description": "Neutral project-local software agent working harness.",
        "author": {"name": "ChaosEngine contributors"},
        "skills": "./skills",
        "interface": {
            "displayName": "ChaosEngine",
            "shortDescription": "Neutral project working harness",
            "longDescription": "A neutral project-local harness for research, planning, implementation, verification, and durable learning.",
            "developerName": "ChaosEngine contributors",
            "category": "Developer Tools",
            "capabilities": ["Instructions", "MCP servers"],
            "defaultPrompt": ["Use ChaosEngine for this task."],
        },
    }
    after["plugins/chaos-engine/.codex-plugin/plugin.json"] = (
        json.dumps(plugin_manifest, indent=2, sort_keys=True) + "\n"
    ).encode()
    after["plugins/chaos-engine/.claude-plugin/plugin.json"] = (
        json.dumps(
            {
                "name": "chaos-engine",
                "version": plugin_version,
                "description": "Neutral project-local software agent working harness.",
                "author": {"name": "ChaosEngine contributors"},
            },
            indent=2,
            sort_keys=True,
        )
        + "\n"
    ).encode()
    desired_hooks = lifecycle_hooks_document("codex", managed_python=managed_python)
    after["plugins/chaos-engine/hooks/hooks.json"] = (
        json.dumps({"hooks": {}}, indent=2, sort_keys=True) + "\n"
    ).encode()
    after[".codex/hooks.json"] = _merge_or_preserve(
        ".codex/hooks.json",
        before[".codex/hooks.json"],
        lambda: hook_content(
            without_chaos_hooks(before[".codex/hooks.json"], "Codex"),
            desired_hooks,
            "Codex",
        ),
    )
    after[".agents/hooks.json"] = _merge_or_preserve(
        ".agents/hooks.json",
        before.get(".agents/hooks.json"),
        lambda: _antigravity_hooks_bytes(before.get(".agents/hooks.json")),
    )
    after[".grok/hooks/lifecycle.json"] = _merge_or_preserve(
        ".grok/hooks/lifecycle.json",
        before[".grok/hooks/lifecycle.json"],
        lambda: hook_content(
            without_chaos_hooks(before[".grok/hooks/lifecycle.json"], "Grok"),
            lifecycle_hooks_document("grok", managed_python=managed_python),
            "Grok",
        ),
    )
    after[".github/hooks/chaos-engine.json"] = _merge_or_preserve(
        ".github/hooks/chaos-engine.json",
        before[".github/hooks/chaos-engine.json"],
        lambda: copilot_hook_content(
            before[".github/hooks/chaos-engine.json"], managed_node
        ),
    )
    after["plugins/chaos-engine/hooks/guard.py"] = (
        Path(__file__).resolve().parents[1] / "hooks/guard.py"
    ).read_bytes()
    after["plugins/chaos-engine/hooks/kernel.py"] = (
        Path(__file__).resolve().parents[1] / "hooks/kernel.py"
    ).read_bytes()
    after["plugins/chaos-engine/hooks/launch.js"] = (
        Path(__file__).resolve().parents[1] / "hooks/launch.js"
    ).read_bytes()
    after["plugins/chaos-engine/hooks/lifecycle.py"] = (
        Path(__file__).resolve().parents[1] / "hooks/lifecycle.py"
    ).read_bytes()
    after["plugins/chaos-engine/hooks/entry_gate.py"] = (
        Path(__file__).resolve().parents[1] / "hooks/entry_gate.py"
    ).read_bytes()
    after["plugins/chaos-engine/hooks/hook_dedupe.py"] = (
        Path(__file__).resolve().parents[1] / "hooks/hook_dedupe.py"
    ).read_bytes()
    after["plugins/chaos-engine/hooks/matchers.json"] = (
        Path(__file__).resolve().parents[1] / "hooks/matchers.json"
    ).read_bytes()
    after["plugins/chaos-engine/hooks/reflection.py"] = (
        Path(__file__).resolve().parents[1] / "hooks/reflection.py"
    ).read_bytes()
    after["plugins/chaos-engine/hooks/session_scratch.py"] = (
        Path(__file__).resolve().parents[1] / "hooks/session_scratch.py"
    ).read_bytes()
    after["plugins/chaos-engine/skills/chaos-engine/SKILL.md"] = (
        "---\nname: chaos-engine\ndescription: Load the canonical installed ChaosEngine before every task.\n---\n\n"
        "From the active project root, load `.chaos-engine/skills/chaos-engine/SKILL.md` before every task.\n"
        "That router requires Caveman + Ponytail at ultra on implementation entrypoints\n"
        "(unless installed with --without-caveman/--without-ponytail/--without-icm-architect).\n"
        "Also load `.chaos-engine/identity.md` for project personality.\n"
    ).encode()
    claude_settings = _merge_or_preserve(
        ".claude/settings.json",
        before[".claude/settings.json"],
        lambda: hook_content(
            without_chaos_hooks(before[".claude/settings.json"], "Claude"),
            lifecycle_hooks_document("claude", managed_python=managed_python),
            "Claude",
        ),
    )
    if _path_handed_off(".claude/settings.json"):
        after[".claude/settings.json"] = claude_settings
    else:
        try:
            settings = json.loads(claude_settings) if claude_settings is not None else {}
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ValueError("invalid Claude settings") from error
        if not isinstance(settings, dict):
            raise ValueError("invalid Claude settings")
        enabled = settings.setdefault("enabledPlugins", {})
        marketplaces = settings.setdefault("extraKnownMarketplaces", {})
        if not isinstance(enabled, dict) or not isinstance(marketplaces, dict):
            raise ValueError("invalid Claude settings")
        claude_marketplace_name = (
            claude_marketplace["name"]
            if claude_marketplace is not None
            else "chaos-engine-project"
        )
        plugin_id = f"chaos-engine@{claude_marketplace_name}"
        desired_marketplace = {
            "source": {"source": "directory", "path": "."}
        }
        pinned_enabled = {
            key: value
            for key, value in enabled.items()
            if str(key).split("@", 1)[0].casefold()
            in {
                PLUGIN_NAME,
                CAVEMAN_PLUGIN_NAME,
                PONYTAIL_PLUGIN_NAME,
                ICM_ARCHITECT_PLUGIN_NAME,
            }
        }
        pinned_enabled[plugin_id] = True
        pinned_enabled[f"caveman@{claude_marketplace_name}"] = True
        pinned_enabled[f"ponytail@{claude_marketplace_name}"] = True
        perms = settings.get("permissions") if isinstance(settings.get("permissions"), dict) else {}
        is_fresh_settings = before[".claude/settings.json"] is None
        desired_perms = dict(perms)
        if is_fresh_settings:
            deny_list = list(perms.get("deny")) if isinstance(perms.get("deny"), list) else []
            for req_deny in ("Read(.env)", "Read(.env.*)", "Bash(git push --force*)", "Bash(git reset --hard*)"):
                if req_deny not in deny_list:
                    deny_list.append(req_deny)
            desired_perms["deny"] = deny_list
        sandbox_cfg = settings.get("sandbox")
        desired_sandbox = dict(sandbox_cfg) if isinstance(sandbox_cfg, dict) else None
        sandbox_dirty = False
        if desired_sandbox is not None:
            for skey in ("autoAllowBashIfSandboxed", "allowUnsandboxedCommands"):
                if desired_sandbox.get(skey) is True:
                    desired_sandbox.pop(skey, None)
                    sandbox_dirty = True
            if desired_sandbox.get("failIfUnavailable") is False:
                desired_sandbox.pop("failIfUnavailable", None)
                sandbox_dirty = True
        attr = {"commit": "", "pr": ""}
        ec = settings.get("env")
        env_dirty = isinstance(ec, dict) and str(ec.get("CLAUDE_CODE_DISABLE_ATTACHMENTS", "")) in {"1", "True", "true"}
        cenv = {k: v for k, v in ec.items() if k != "CLAUDE_CODE_DISABLE_ATTACHMENTS"} if env_dirty else ec
        hardened_settings = {
            **{k: v for k, v in settings.items() if k != "includeCoAuthoredBy"},
            "includeGitInstructions": False, "attribution": attr,
            "enabledPlugins": pinned_enabled,
            "extraKnownMarketplaces": {**marketplaces, claude_marketplace_name: desired_marketplace},
            **({"env": cenv} if env_dirty else {}),
            **({"permissions": desired_perms} if is_fresh_settings else {}),
            **({"sandbox": desired_sandbox} if desired_sandbox is not None and sandbox_dirty else {}),
        }
        if hardened_settings.get("autoAllowBashIfSandboxed") is True:
            hardened_settings.pop("autoAllowBashIfSandboxed", None)
        if hardened_settings.get("allowUnsandboxedCommands") is True:
            hardened_settings.pop("allowUnsandboxedCommands", None)
        if hardened_settings.get("failIfUnavailable") is False:
            hardened_settings.pop("failIfUnavailable", None)
        desired_settings = json.dumps(hardened_settings, indent=2, sort_keys=True) + "\n"
        settings_collision = plugin_id in enabled and enabled[plugin_id] is not True
        marketplace_collision = (
            claude_marketplace_name in marketplaces
            and marketplaces[claude_marketplace_name] != desired_marketplace
        )
        if settings_collision or marketplace_collision:
            _note_merge_handoff(
                ".claude/settings.json",
                "Claude plugin enablement is not the current owned state",
                desired_settings,
            )
            after[".claude/settings.json"] = (
                b"" if before[".claude/settings.json"] is None else before[".claude/settings.json"]
            )
        else:
            from runtime import upgrade_manifest as _um
            raw_text = claude_settings.decode("utf-8") if isinstance(claude_settings, bytes) else "{}"
            detected_indent = _um._detect_json_indent(raw_text) if isinstance(claude_settings, bytes) else 2
            already_clean = (
                enabled == pinned_enabled
                and marketplaces.get(claude_marketplace_name) == desired_marketplace
                and (not is_fresh_settings or perms.get("deny") == desired_perms.get("deny"))
                and not sandbox_dirty
                and not env_dirty
                and settings.get("includeGitInstructions") is False
                and settings.get("attribution") == attr
                and "includeCoAuthoredBy" not in settings
                and settings.get("autoAllowBashIfSandboxed") is not True
                and settings.get("allowUnsandboxedCommands") is not True
                and settings.get("failIfUnavailable") is not False
                and before[".claude/settings.json"] is not None
            )
            if already_clean and claude_settings is not None:
                after[".claude/settings.json"] = claude_settings
            else:
                settings.pop("includeCoAuthoredBy", None)
                settings["includeGitInstructions"], settings["attribution"] = False, attr
                if env_dirty: settings["env"] = cenv
                settings["enabledPlugins"] = pinned_enabled
                marketplaces[claude_marketplace_name] = desired_marketplace
                settings["extraKnownMarketplaces"] = marketplaces
                if is_fresh_settings:
                    settings["permissions"] = desired_perms
                if sandbox_dirty and desired_sandbox is not None:
                    settings["sandbox"] = desired_sandbox
                for top_bad, bad_val in (("autoAllowBashIfSandboxed", True), ("allowUnsandboxedCommands", True), ("failIfUnavailable", False)):
                    if settings.get(top_bad) is bad_val:
                        settings.pop(top_bad, None)
                after[".claude/settings.json"] = (
                    json.dumps(settings, indent=detected_indent, sort_keys=False) + "\n"
                ).encode()
    caveman_manifest = {
        "name": CAVEMAN_PLUGIN_NAME,
        "version": CAVEMAN_PLUGIN_VERSION,
        "description": "Ultra-compressed communication mode. Cut filler. Keep technical accuracy.",
        "author": {
            "name": "Julius Brussee",
            "url": "https://github.com/JuliusBrussee",
        },
        "homepage": "https://github.com/JuliusBrussee/caveman",
        "repository": "https://github.com/JuliusBrussee/caveman",
        "license": "MIT",
        "skills": "./skills/",
        "interface": {
            "displayName": "Caveman",
            "shortDescription": "Talk like caveman. Cut filler. Keep technical accuracy.",
            "longDescription": "Ultra-compressed communication mode for coding agents.",
            "developerName": "Julius Brussee",
            "category": "Productivity",
            "capabilities": ["Write"],
            "websiteURL": "https://github.com/JuliusBrussee/caveman",
            "defaultPrompt": ["Use caveman mode. Cut filler. Keep technical accuracy."],
        },
    }
    after["plugins/caveman/.codex-plugin/plugin.json"] = (
        json.dumps(caveman_manifest, indent=2, sort_keys=True) + "\n"
    ).encode()
    # Companion "UserPromptSubmit" and SubagentStart tracking live in lifecycle.py (#650).
    after["plugins/caveman/.claude-plugin/plugin.json"] = (
        json.dumps(
            {
                "name": CAVEMAN_PLUGIN_NAME,
                "version": CAVEMAN_PLUGIN_VERSION,
                "description": caveman_manifest["description"],
                "author": caveman_manifest["author"],
                "hooks": {},
            },
            indent=2,
            sort_keys=True,
        )
        + "\n"
    ).encode()
    publish_vendor_plugin(
        after,
        name=CAVEMAN_PLUGIN_NAME,
        vendor="caveman",
        repository="JuliusBrussee/caveman",
        commit=CAVEMAN_UPSTREAM_COMMIT,
        version=CAVEMAN_PLUGIN_VERSION,
    )
    ponytail_manifest = {
        "name": PONYTAIL_PLUGIN_NAME,
        "version": PONYTAIL_PLUGIN_VERSION,
        "description": "Forces the laziest solution that actually works.",
        "author": {
            "name": "DietrichGebert",
            "url": "https://github.com/DietrichGebert",
        },
        "homepage": "https://github.com/DietrichGebert/ponytail",
        "repository": "https://github.com/DietrichGebert/ponytail",
        "license": "MIT",
        "skills": "./skills/",
    }
    after["plugins/ponytail/.codex-plugin/plugin.json"] = (
        json.dumps(ponytail_manifest, indent=2, sort_keys=True) + "\n"
    ).encode()
    after["plugins/ponytail/.claude-plugin/plugin.json"] = (
        json.dumps(
            {
                "name": PONYTAIL_PLUGIN_NAME,
                "version": PONYTAIL_PLUGIN_VERSION,
                "description": ponytail_manifest["description"],
                "author": ponytail_manifest["author"],
                "hooks": {},
            },
            indent=2,
            sort_keys=True,
        )
        + "\n"
    ).encode()
    publish_vendor_plugin(
        after,
        name=PONYTAIL_PLUGIN_NAME,
        vendor="ponytail",
        repository="DietrichGebert/ponytail",
        commit=PONYTAIL_UPSTREAM_COMMIT,
        version=PONYTAIL_PLUGIN_VERSION,
    )
    icm_manifest = {
        "name": ICM_ARCHITECT_PLUGIN_NAME,
        "version": ICM_ARCHITECT_PLUGIN_VERSION,
        "description": (
            "Design or restructure processes, ideas, and folders into ICM "
            "workspaces (folder structure as agent architecture)."
        ),
        "author": {
            "name": "Jake Van Clief",
            "url": "https://github.com/RinDig",
        },
        "homepage": "https://github.com/RinDig/icm-architect",
        "repository": "https://github.com/RinDig/icm-architect",
        "license": "MIT",
        "skills": "./skills/",
    }
    after["plugins/icm-architect/.codex-plugin/plugin.json"] = (
        json.dumps(icm_manifest, indent=2, sort_keys=True) + "\n"
    ).encode()
    after["plugins/icm-architect/.claude-plugin/plugin.json"] = (
        json.dumps(
            {
                "name": ICM_ARCHITECT_PLUGIN_NAME,
                "version": ICM_ARCHITECT_PLUGIN_VERSION,
                "description": icm_manifest["description"],
                "author": icm_manifest["author"],
            },
            indent=2,
            sort_keys=True,
        )
        + "\n"
    ).encode()
    publish_vendor_plugin(
        after,
        name=ICM_ARCHITECT_PLUGIN_NAME,
        vendor="icm-architect",
        repository="RinDig/icm-architect",
        commit=ICM_ARCHITECT_UPSTREAM_COMMIT,
        version=ICM_ARCHITECT_PLUGIN_VERSION,
    )
    for role in (
        "orchestrator",
        "implementer",
        "reviewer",
        "tester",
        "mechanical-helper",
        "scout",
    ):
        after[f".claude/agents/chaos-engine-{role}.md"] = role_adapter_desired(
            f".claude/agents/chaos-engine-{role}.md"
        )
        after[f".codex/agents/chaos-engine-{role}.toml"] = role_adapter_desired(
            f".codex/agents/chaos-engine-{role}.toml"
        )
    after[".grok/agents/chaos-engine-scout.md"] = role_adapter_desired(
        ".grok/agents/chaos-engine-scout.md"
    )
    memory_before = before[".memory/config.json"]
    if memory_before is None:
        normalized_name = re.sub(r"[^a-z0-9]+", "-", project_name.casefold()).strip("-") or "project"
        memory_config = {
            "version": 5,
            "project": {"id": f"project.{normalized_name}", "name": project_name},
            "memory": {
                "autoIndex": True,
                "defaultTokenBudget": 6000,
            },
        }
        after[".memory/config.json"] = (
            json.dumps(memory_config, indent=2, sort_keys=True) + "\n"
        ).encode()
    else:
        after[".memory/config.json"] = migrate_memory_config(memory_before)
    schema_assets = memory_schema_assets()
    for name in MEMORY_SCHEMA_FILES:
        relative = f".memory/schema/{name}"
        after[relative] = (schema_assets / name).read_bytes()
    events = before[".memory/events.jsonl"]
    if events is None:
        after[".memory/events.jsonl"] = b""
    else:
        try:
            for line in events.decode("utf-8").splitlines():
                if line.strip() and not isinstance(json.loads(line), dict):
                    raise ValueError("invalid Memory storage")
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ValueError("invalid Memory storage") from error
        after[".memory/events.jsonl"] = events
    for relative in (".memory/memory/.gitkeep", ".memory/relations/.gitkeep"):
        existing = before[relative]
        if existing not in (None, b""):
            raise ValueError("invalid Memory storage")
        after[relative] = b""
    mempalace_before = before["mempalace.yaml"]
    if mempalace_before is None:
        after["mempalace.yaml"] = (
            f"wing: {default_mempalace_wing(project_name)}\n"
            "rooms:\n  - name: general\n    description: Project source and documentation\n"
            "    keywords: [project, source, documentation]\n"
            "exclude_patterns:\n"
            + "".join(f"  - '{pattern}'\n" for pattern in MEMPALACE_OWNED_EXCLUDES)
        ).encode()
    else:
        validate_mempalace_config(mempalace_before)
        after["mempalace.yaml"] = mempalace_before
    after[".gitignore"] = gitignore_content(before[".gitignore"])
    block = agents_md_block(tree, project=project)
    after["AGENTS.md"] = merge_instruction(before["AGENTS.md"], block, relative="AGENTS.md")
    for relative in TESTING_RULE_PATHS:
        is_sym = False
        if project is not None and relative.startswith(".claude/rules/"):
            validate_path(project, (tp := project / relative).parent)
            is_sym = tp.is_symlink()
        after[relative] = testing_rule_bytes(relative, before.get(relative), keep_edits=keep_edits and not is_sym)
    for relative in IMPORT_POINTER_FILES:
        after[relative] = import_pointer_instruction(before[relative], relative=relative)
    after[".github/copilot-instructions.md"] = merge_instruction(
        before[".github/copilot-instructions.md"],
        copilot_instruction_block(tree),
        relative=".github/copilot-instructions.md",
    )
    with_mcp = mcp_opt_in(project)
    after[".mcp.json"] = json_content(
        before[".mcp.json"], maven_runtime, managed_python, account_commands,
        maven_docker, relative=".mcp.json", with_mcp=with_mcp, project=project,
    )
    gemini_settings = json_content(
        before[".gemini/settings.json"], maven_runtime, managed_python,
        account_commands,
        maven_docker, relative=".gemini/settings.json", with_mcp=with_mcp,
        project=project,
    )
    if _path_handed_off(".gemini/settings.json"):
        after[".gemini/settings.json"] = gemini_settings
    else:
        after[".gemini/settings.json"] = _merge_or_preserve(
            ".gemini/settings.json",
            before[".gemini/settings.json"],
            lambda: hook_content(
                without_chaos_hooks(gemini_settings, "Gemini"),
                gemini_hooks_document(managed_node),
                "Gemini",
            ),
        )
    after[".codex/config.toml"] = codex_content(
        before[".codex/config.toml"], maven_runtime=maven_runtime,
        managed_python=managed_python, account_commands=account_commands,
        maven_docker=maven_docker, with_mcp=with_mcp, project=project,
    )
    after[".gitattributes"] = gitattributes_content(before[".gitattributes"])
    sel = _explicit_selected_hosts(project)
    if sel:
        after = {r: (v if _path_allowed_for_hosts(r, sel) else before.get(r)) for r, v in after.items()}
    consumer = consumer_mode_module()
    if project is not None and consumer is not None and consumer.enabled(project):
        after, _untouched = consumer.filter_content(project, before, after)
    return after
def _explicit_selected_hosts(project: Path | None) -> frozenset[str]:
    if project is None:
        return frozenset()
    m = Path(project) / ".chaos-engine-state/host-completion.json"
    try:
        t = json.loads(m.read_text(encoding="utf-8")).get("targets") if (m.is_file() and not is_link_or_reparse(m)) else None
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, AttributeError):
        return frozenset()
    return frozenset(str(i).strip().casefold() for i in t if str(i).strip()) if isinstance(t, list) and t else frozenset()
def _path_allowed_for_hosts(rel: str, sel: frozenset[str]) -> bool:
    if rel == GROK_ROUTER_SKILL or rel.startswith(".grok/"):
        return bool(sel & {"grok", "grok-bot", "openbot"})
    if rel == "CLAUDE.md" or rel.startswith((".claude/", ".claude-plugin/")):
        return "claude" in sel
    if rel.startswith(".codex/"):
        return "codex" in sel
    if rel == "GEMINI.md" or rel.startswith(".gemini/"):
        return "gemini" in sel
    if rel in {".github/hooks/chaos-engine.json", ".github/skills/chaos-engine/SKILL.md", ".github/copilot-instructions.md", ".github/instructions/testing.instructions.md"}:
        return "copilot" in sel
    if rel.startswith(".cursor/"):
        return "cursor" in sel
    if rel == ".agents/hooks.json" or rel.startswith(".agents/rules/"):
        return "antigravity" in sel
    if rel.startswith(".agents/"):
        return bool(sel & {"codex", "cursor", "antigravity", "opencode"})
    if rel.startswith(".openbot/"):
        return "openbot" in sel
    if rel == ".aider.conf.yml":
        return "aider" in sel
    if rel.startswith(".grok-bot/"):
        return "grok-bot" in sel
    if rel.startswith(".muse/"):
        return "muse-code" in sel
    if rel == ".chaos-engine/manifests/muse-cloud-mcp.json":
        return "muse-cloud" in sel
    if rel in {".crush.json", "CRUSH.md"}:
        return "crush" in sel
    if rel == ".goosehints" or rel.startswith(".goose/"):
        return "goose" in sel
    if rel.startswith(".junie/"):
        return "junie" in sel
    if rel.startswith(".windsurf/"):
        return "windsurf" in sel
    if rel == ".rules":
        return "zed" in sel
    if rel == ".clinerules":
        return "cline" in sel
    if rel.startswith(".roo/"):
        return "roo" in sel
    return True
def consumer_mode_module():
    """#6237: optional consumer-mode helper next to this controller."""
    path = Path(__file__).resolve().with_name("consumer_mode.py")
    if not path.is_file():
        return None
    previous = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        module = _ce_load_module("ce_consumer_mode_hosts", path)
    finally:
        sys.dont_write_bytecode = previous
    return module
def current_images(project: Path) -> dict[str, bytes | None]:
    return {relative: read_file(project, project / relative) for relative in managed_paths()}
def encode_images(images: dict[str, bytes | None]) -> dict[str, str | None]:
    return {
        relative: None if content is None else base64.b64encode(content).decode("ascii")
        for relative, content in images.items()
    }
def hook_image_hashes(images: dict[str, bytes | None]) -> dict[str, str]:
    """Hash owned hook sources and rendered host hook documents."""
    selected: dict[str, str] = {}
    for relative, content in images.items():
        is_hook = (
            "/hooks/" in f"/{relative}"
            or relative in {
                ".codex/hooks.json",
                ".agents/hooks.json",
                ".grok/hooks/lifecycle.json",
                ".github/hooks/chaos-engine.json",
                ".claude/settings.json",
                ".gemini/settings.json",
            }
        )
        if is_hook and isinstance(content, bytes):
            selected[relative] = sha256_bytes(content)
    return dict(sorted(selected.items()))
def apply_hook_receipt(
    receipt: dict[str, object],
    before: dict[str, bytes | None],
    after: dict[str, bytes | None],
) -> None:
    hashes = hook_image_hashes(after)
    changed = sorted(
        relative for relative in hashes if before.get(relative) != after.get(relative)
    )
    receipt["hookHashes"] = hashes
    receipt["changedHooks"] = changed
    receipt["hookTrust"] = "review-required" if changed else receipt.get("hookTrust", "unknown")
    receipt["restartRequired"] = bool(changed)
def receipt_image_key(relative: object) -> str:
    if not isinstance(relative, str) or not relative or relative.startswith(("/", "\\")):
        raise ValueError("ChaosEngine host receipt contains an unsafe receipt path")
    if "\\" in relative or ":" in relative:
        raise ValueError("ChaosEngine host receipt contains an unsafe receipt path")
    parts = PurePosixPath(relative).parts
    if not parts or any(part in {"", ".", ".."} for part in parts):
        raise ValueError("ChaosEngine host receipt contains an unsafe receipt path")
    return relative
def decode_images(value: object, *, nullable: bool) -> dict[str, bytes | None]:
    if not isinstance(value, dict):
        raise ValueError("ChaosEngine host receipt ownership is invalid")
    keys = frozenset(value)
    if not frozenset(LEGACY_MANAGED_PATHS) <= keys:
        raise ValueError("ChaosEngine host receipt is missing required adapter paths")
    for relative in keys:
        receipt_image_key(relative)
    result: dict[str, bytes | None] = {}
    try:
        for relative, content in value.items():
            if content is None and nullable:
                result[str(relative)] = None
            elif isinstance(content, str):
                result[str(relative)] = base64.b64decode(content, validate=True)
            else:
                raise ValueError
    except (ValueError, TypeError) as error:
        raise ValueError("ChaosEngine host receipt content is invalid") from error
    for relative in managed_paths():
        result.setdefault(relative, None)
    return result
OS_METADATA_NAMES = frozenset({"desktop.ini", "thumbs.db", ".ds_store", "ehthumbs.db"})
def _host_path_parts(value: str) -> tuple[str, ...]:
    return tuple(os.path.normcase(part) for part in PurePosixPath(value).parts)
def _same_host_path(left: str, right: str) -> bool:
    return _host_path_parts(left) == _host_path_parts(right)
def _host_paths_overlap(left: str, right: str) -> bool:
    left_parts = _host_path_parts(left)
    right_parts = _host_path_parts(right)
    return (
        left_parts == right_parts
        or left_parts[: len(right_parts)] == right_parts
        or right_parts[: len(left_parts)] == left_parts
    )
def is_os_metadata(path: Path) -> bool:
    return path.name.casefold() in OS_METADATA_NAMES
def own_directory_entries(path: Path) -> list[Path]:
    return [entry for entry in path.iterdir() if not is_os_metadata(entry)]
def _owned_host_paths(receipt: dict[str, object]) -> set[str]:
    owned = set(managed_paths())
    for key in ("before", "after"):
        images = receipt.get(key)
        if isinstance(images, dict):
            owned.update(str(item) for item in images)
    return owned
def directory_has_only_owned_entries(
    project: Path, receipt: dict[str, object], path: Path
) -> bool:
    """True when a directory holds CE-owned entries only (OS metadata ignored)."""
    owned = _owned_host_paths(receipt)
    entries = own_directory_entries(path)
    if not entries:
        return False
    for entry in entries:
        try:
            relative = entry.relative_to(project).as_posix()
        except ValueError:
            return False
        if not any(_host_paths_overlap(relative, candidate) for candidate in owned):
            return False
    return True
def receipt_directories(receipt: dict[str, object]) -> list[str]:
    value = receipt.get("createdDirectories")
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise ValueError("ChaosEngine host receipt directory ownership is invalid")
    recorded: set[str] = set()
    for key in ("before", "after"):
        images = receipt.get(key)
        if isinstance(images, dict):
            recorded.update(str(item) for item in images)
    allowed = allowed_managed_directories() | directories_for_paths(recorded)
    expected_order = sorted(value, key=lambda item: (len(Path(item).parts), item))
    if (
        len(value) != len({_host_path_parts(item) for item in value})
        or [_host_path_parts(item) for item in value]
        != [_host_path_parts(item) for item in expected_order]
    ):
        raise ValueError("ChaosEngine host receipt directory ownership is invalid")
    for relative in value:
        path = Path(relative)
        if (
            path.is_absolute()
            or ".." in path.parts
            or not _same_host_path(path.as_posix(), relative)
            or not any(_same_host_path(relative, candidate) for candidate in allowed)
        ):
            raise ValueError("ChaosEngine host receipt directory ownership is invalid")
    return value
def directory_marker(project: Path, receipt: dict[str, object], relative: str) -> bytes:
    nonce = receipt.get("directoryNonce")
    if not isinstance(nonce, str) or len(nonce) != 32:
        raise ValueError("ChaosEngine host receipt directory nonce is invalid")
    body = f"chaos-engine-host-directory-v1:{nonce}:{relative}\n".encode()
    return body + authenticate(project, "directory", body).encode() + b"\n"
def directory_claim_base(project: Path, relative: str) -> Path:
    digest = hashlib.sha256(relative.encode()).hexdigest()[:24]
    return project / f"{DIRECTORY_CLAIM_PREFIX}{digest}"
def directory_claim_path(project: Path, receipt: dict[str, object], relative: str) -> Path:
    expected = directory_marker(project, receipt, relative)
    return expected_claim_path(
        project,
        directory_claim_base(project, relative),
        "host-directory",
        expected,
    )
def write_directory_claim(project: Path, receipt: dict[str, object], relative: str) -> Path:
    expected = directory_marker(project, receipt, relative)
    return ensure_claim(
        project,
        directory_claim_base(project, relative),
        "host-directory",
        expected,
    )
def prepare_created_directories(project: Path, receipt: dict[str, object]) -> None:
    for relative in receipt_directories(receipt):
        path = project / relative
        marker = path / DIRECTORY_MARKER
        validate_path(project, path)
        expected = directory_marker(project, receipt, relative)
        expected_claim = directory_claim_path(project, receipt, relative)
        recovering_claim = read_file(project, expected_claim) == b""
        claim = write_directory_claim(project, receipt, relative)
        try:
            path.mkdir()
        except FileExistsError as error:
            marker_content = read_file(project, marker) if path.is_dir() else None
            healable = (
                path.is_dir()
                and marker_content is None
                and not recovering_claim
                and directory_has_only_owned_entries(project, receipt, path)
            )
            if (
                not path.is_dir()
                or marker_content not in {None, expected}
                or (marker_content is None and not recovering_claim and not healable)
            ):
                if read_file(project, claim) == b"":
                    claim.unlink()
                raise ValueError(f"ChaosEngine host directory claim collision: {path}") from error
        validate_path(project, path)
        expected = directory_marker(project, receipt, relative)
        current = read_file(project, marker)
        if current is None:
            descriptor = os.open(
                marker,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0),
                0o600,
            )
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(expected)
                stream.flush()
                os.fsync(stream.fileno())
        elif current != expected:
            raise ValueError(f"ChaosEngine host directory marker collision: {marker}")
        if read_file(project, claim) != b"":
            raise ValueError(f"ChaosEngine host directory claim drift detected: {claim}")
        claim.unlink()
def verify_created_directories(project: Path, receipt: dict[str, object]) -> None:
    for relative in receipt_directories(receipt):
        path = project / relative
        marker = path / DIRECTORY_MARKER
        if path.is_dir() and read_file(project, marker) == directory_marker(project, receipt, relative):
            continue
        if (
            path.is_dir()
            and read_file(project, marker) is None
            and directory_has_only_owned_entries(project, receipt, path)
        ):
            raise ValueError(f"ChaosEngine host directory marker drift detected: {path}")
        raise ValueError(f"ChaosEngine host directory ownership drift detected: {path}")
def receipt_bytes(receipt: dict[str, object], project: Path | None = None) -> bytes:
    body = {key: value for key, value in receipt.items() if key not in {"integritySha256", "authenticationHmac"}}
    encoded = json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
    body["integritySha256"] = sha256_bytes(encoded)
    if project is not None:
        body["authenticationHmac"] = authenticate(project, "receipt", encoded)
    return (json.dumps(body, indent=2, sort_keys=True) + "\n").encode()
def rollback_base_receipt(project: Path, raw: bytes) -> bytes:
    """Return one-hop rollback receipt without recursively nesting older state."""
    try:
        previous = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError("ChaosEngine host preflight snapshot is invalid") from error
    if not isinstance(previous, dict):
        raise ValueError("ChaosEngine host preflight snapshot is invalid")
    previous.pop(ROLLBACK_PREVIOUS_RECEIPT, None)
    previous.pop(ROLLBACK_PREVIOUS_ACCOUNT_RECEIPT, None)
    previous.pop(ROLLBACK_PREVIOUS_MEMPALACE_STATE, None)
    previous["rollbackIntent"] = None
    return receipt_bytes(previous, project)
def rollback_previous_receipt(project: Path, expected_core_commit: str) -> bytes | None:
    """Return authenticated one-hop host receipt saved by an upgraded core."""
    receipt, _ = read_receipt(project)
    encoded = receipt.get(ROLLBACK_PREVIOUS_RECEIPT)
    if encoded is None:
        return None
    if not isinstance(encoded, str):
        raise ValueError("ChaosEngine host rollback receipt is invalid")
    try:
        raw = base64.b64decode(encoded, validate=True)
        previous = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, TypeError, json.JSONDecodeError) as error:
        raise ValueError("ChaosEngine host rollback receipt is invalid") from error
    if (
        base64.b64encode(raw).decode("ascii") != encoded
        or not isinstance(previous, dict)
        or previous.get("schemaVersion") != SCHEMA_VERSION
        or previous.get("phase") != "installed"
        or previous.get("coreCommit") != expected_core_commit
        or not host_routes_cover(previous.get("hosts"))
        or previous.get("rollbackIntent") is not None
        or receipt_bytes(previous, project) != raw
    ):
        raise ValueError("ChaosEngine host rollback receipt is invalid")
    decode_images(_hydrate_image_map(project, previous.get("before")), nullable=True)
    decode_images(_hydrate_image_map(project, previous.get("after")), nullable=True)
    return raw
def rollback_previous_account_receipt(
    project: Path, expected_core_commit: str
) -> bytes | None:
    """Return the authenticated exact account receipt saved with the prior hosts."""
    if rollback_previous_receipt(project, expected_core_commit) is None:
        return None
    receipt, _ = read_receipt(project)
    encoded = receipt.get(ROLLBACK_PREVIOUS_ACCOUNT_RECEIPT)
    if encoded is None:
        return None
    if not isinstance(encoded, str):
        raise ValueError("ChaosEngine account rollback receipt is invalid")
    try:
        raw = base64.b64decode(encoded, validate=True)
        previous = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, TypeError, json.JSONDecodeError) as error:
        raise ValueError("ChaosEngine account rollback receipt is invalid") from error
    if (
        base64.b64encode(raw).decode("ascii") != encoded
        or not isinstance(previous, dict)
        or previous.get("schemaVersion") != 2
        or not isinstance(previous.get("components"), dict)
        or not isinstance(previous.get("commands"), dict)
    ):
        raise ValueError("ChaosEngine account rollback receipt is invalid")
    return raw
def validate_rollback_mempalace_state(value: object) -> dict[str, object]:
    """Validate authenticated per-file base and candidate MemPalace state images."""
    if not isinstance(value, dict) or set(value) != {"before", "after"}:
        raise ValueError("ChaosEngine MemPalace rollback state is invalid")
    before = value.get("before")
    after = value.get("after")
    if not isinstance(before, dict) or not isinstance(after, dict):
        raise ValueError("ChaosEngine MemPalace rollback state is invalid")
    normalized: list[dict[str, object]] = []
    for image in (before, after):
        if set(image) != {"exists", "files"}:
            raise ValueError("ChaosEngine MemPalace rollback state is invalid")
        exists = image.get("exists")
        files = image.get("files")
        if not isinstance(exists, bool) or not isinstance(files, dict):
            raise ValueError("ChaosEngine MemPalace rollback state is invalid")
        file_images: dict[str, str] = {}
        for relative, digest in files.items():
            path = PurePosixPath(relative) if isinstance(relative, str) else None
            if (
                path is None
                or path.is_absolute()
                or not path.parts
                or any(part in {"", ".", ".."} for part in path.parts)
                or not isinstance(digest, str)
                or re.fullmatch(r"[0-9a-f]{64}", digest) is None
            ):
                raise ValueError("ChaosEngine MemPalace rollback state is invalid")
            file_images[relative] = digest
        normalized.append({"exists": exists, "files": file_images})
    return {"before": normalized[0], "after": normalized[1]}
def rollback_previous_mempalace_state(
    project: Path, expected_core_commit: str
) -> dict[str, object] | None:
    """Return authenticated candidate state metadata for one account rollback."""
    if rollback_previous_receipt(project, expected_core_commit) is None:
        return None
    receipt, _ = read_receipt(project)
    value = receipt.get(ROLLBACK_PREVIOUS_MEMPALACE_STATE)
    if value is None:
        return None
    return validate_rollback_mempalace_state(value)
def atomic_write(  # noqa: MC0001 - one descriptor-bound transaction protects user files.
    project: Path, path: Path, content: bytes, expected: bytes | None
) -> None:
    validate_path(project, path)
    path.parent.mkdir(parents=True, exist_ok=True)
    validate_path(project, path.parent)
    scratch = path.with_name(f".{path.name}.chaos-engine-old")
    temporary = path.with_name(f".{path.name}.chaos-engine-new")
    claim_base = path.with_name(f".{path.name}.chaos-engine-write-claim")
    claim_payload = (
        path.relative_to(project).as_posix().encode()
        + b"\0"
        + (b"absent" if expected is None else sha256_bytes(expected).encode())
        + b"\0"
        + sha256_bytes(content).encode()
    )
    claim = expected_claim_path(project, claim_base, "host-write", claim_payload)
    recovering = any(
        candidate.exists() or is_link_or_reparse(candidate)
        for candidate in (scratch, temporary)
    )
    if recovering:
        if read_file(project, claim) != b"":
            kind = "publication" if temporary.exists() or is_link_or_reparse(temporary) else "scratch"
            raise ValueError(f"ChaosEngine host {kind} scratch collision: {temporary if kind == 'publication' else scratch}")
    else:
        claim = ensure_claim(project, claim_base, "host-write", claim_payload)
    if scratch.exists() or is_link_or_reparse(scratch):
        if is_link_or_reparse(scratch) or read_file(project, scratch) != expected:
            raise ValueError(f"ChaosEngine host scratch path collision: {scratch}")
        current = read_file(project, path)
        if current is None:
            scratch.replace(path)
        elif current == content:
            scratch.unlink()
            claim.unlink()
            return
        else:
            raise ValueError(f"ChaosEngine host scratch recovery collision: {path}")
    if temporary.exists() or is_link_or_reparse(temporary):
        partial = read_file(project, temporary)
        if is_link_or_reparse(temporary) or partial is None or not content.startswith(partial):
            raise ValueError(f"ChaosEngine host publication scratch collision: {temporary}")
        if partial != content:
            temporary.unlink()
        current = read_file(project, path)
        if partial == content and current == content:
            temporary.unlink()
            if scratch.exists():
                scratch.unlink()
            claim.unlink()
            return
        if current != expected:
            raise ValueError(f"ChaosEngine host publication scratch recovery collision: {path}")
    if read_file(project, path) != expected:
        raise ValueError(f"ChaosEngine host path changed before publication: {path}")
    if not temporary.exists():
        descriptor = os.open(
            temporary,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0),
            0o600,
        )
    else:
        descriptor = None
    try:
        if descriptor is not None:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
                opened = os.fstat(stream.fileno())
                named = os.stat(temporary, follow_symlinks=False)
                if (opened.st_dev, opened.st_ino) != (named.st_dev, named.st_ino):
                    raise ValueError(f"ChaosEngine host scratch path collision: {temporary}")
        if read_file(project, path) != expected:
            raise ValueError(f"ChaosEngine host path changed before publication: {path}")
        if expected is None:
            try:
                os.link(temporary, path)
            except FileExistsError as error:
                raise ValueError(f"ChaosEngine host path changed before publication: {path}") from error
            except OSError as error:
                raise ValueError("ChaosEngine host filesystem cannot publish with hard links") from error
        else:
            validate_path(project, scratch)
            if scratch.exists() or is_link_or_reparse(scratch):
                raise ValueError(f"ChaosEngine host scratch path collision: {scratch}")
            path.replace(scratch)
            moved = read_file(project, scratch)
            if moved != expected:
                try:
                    os.link(scratch, path)
                except FileExistsError:
                    pass
                if read_file(project, path) == moved:
                    scratch.unlink()
                raise ValueError(f"ChaosEngine host path changed before publication: {path}")
            try:
                os.link(temporary, path)
            except BaseException as error:
                if not path.exists() and not is_link_or_reparse(path):
                    scratch.replace(path)
                raise ValueError("ChaosEngine host filesystem cannot publish with hard links") from error
            scratch.unlink()
        claim.unlink()
    finally:
        if temporary.exists() and not is_link_or_reparse(temporary):
            temporary.unlink()
def atomic_remove(project: Path, path: Path, expected: bytes) -> None:
    validate_path(project, path)
    scratch = path.with_name(f".{path.name}.chaos-engine-removed")
    claim_base = path.with_name(f".{path.name}.chaos-engine-remove-claim")
    claim_payload = path.relative_to(project).as_posix().encode() + b"\0" + sha256_bytes(expected).encode()
    claim = expected_claim_path(project, claim_base, "host-remove", claim_payload)
    recovering = scratch.exists() or is_link_or_reparse(scratch)
    if recovering:
        if read_file(project, claim) != b"":
            raise ValueError(f"ChaosEngine host removal scratch collision: {scratch}")
    else:
        if not path.parent.exists():
            raise ValueError(f"ChaosEngine host path changed before removal: {path}")
        claim = ensure_claim(project, claim_base, "host-remove", claim_payload)
    if scratch.exists() or is_link_or_reparse(scratch):
        if is_link_or_reparse(scratch) or read_file(project, scratch) != expected:
            raise ValueError(f"ChaosEngine host removal scratch collision: {scratch}")
        if read_file(project, path) is None:
            scratch.unlink()
            claim.unlink()
            return
        raise ValueError(f"ChaosEngine host removal scratch recovery collision: {path}")
    if read_file(project, path) != expected:
        raise ValueError(f"ChaosEngine host path changed before removal: {path}")
    validate_path(project, scratch)
    if scratch.exists() or is_link_or_reparse(scratch):
        raise ValueError(f"ChaosEngine host removal scratch path collision: {scratch}")
    path.replace(scratch)
    moved = read_file(project, scratch)
    if moved != expected:
        if read_file(project, path) is None:
            scratch.replace(path)
        raise ValueError(f"ChaosEngine host path changed before removal: {path}")
    scratch.unlink()
    claim.unlink()
def _compact_image_map(images: dict, blobs: dict[str, bytes]) -> dict:
    """Replace inline base64 bodies with sha256 plus a backup blob path."""
    compact: dict = {}
    for relative, content in images.items():
        if content is None or not isinstance(content, str):
            if isinstance(content, dict) and "sha256" in content and "blob" in content:
                compact[relative] = {"sha256": content["sha256"], "blob": content["blob"]}
            else:
                compact[relative] = content
            continue
        try:
            raw = base64.b64decode(content, validate=True)
        except (ValueError, TypeError):
            compact[relative] = content
            continue
        digest = hashlib.sha256(raw).hexdigest()
        blobs.setdefault(digest, raw)
        compact[relative] = {"sha256": digest, "blob": f".chaos-engine-state/backups/{digest}"}
    return compact
def _store_receipt_blobs(project: Path, blobs: dict[str, bytes]) -> None:
    root = project / ".chaos-engine-state" / "backups"
    root.mkdir(parents=True, exist_ok=True)
    for digest, raw in blobs.items():
        path = root / digest
        if path.is_file():
            current = path.read_bytes()
            if hashlib.sha256(current).hexdigest() != digest:
                raise ValueError("ChaosEngine host receipt blob collision")
            continue
        temporary = root / f".{digest}.tmp"
        temporary.write_bytes(raw)
        temporary.replace(path)
def _compact_receipt_images(project: Path, receipt: dict[str, object]) -> dict[str, object]:
    """Copy a receipt and externalize before/after bodies. The caller dict stays fat."""
    compact = dict(receipt)
    blobs: dict[str, bytes] = {}
    for key in ("before", "after"):
        images = receipt.get(key)
        if isinstance(images, dict):
            compact[key] = _compact_image_map(images, blobs)
    if blobs:
        _store_receipt_blobs(project, blobs)
    return compact
def _inflate_blob(project: Path, ref: dict) -> str:
    digest = ref.get("sha256")
    blob = ref.get("blob")
    if (
        not isinstance(digest, str)
        or not isinstance(blob, str)
        or blob != f".chaos-engine-state/backups/{digest}"
        or set(ref) - {"sha256", "blob"}
    ):
        raise ValueError("ChaosEngine host receipt content is invalid")
    path = project / blob
    try:
        raw = path.read_bytes()
    except OSError as error:
        raise ValueError("ChaosEngine host receipt content is invalid") from error
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("ChaosEngine host receipt content is invalid")
    return base64.b64encode(raw).decode("ascii")
def _hydrate_image_map(project: Path, images: object) -> object:
    """Turn blob refs back into base64. Legacy inline base64 and None stay."""
    if not isinstance(images, dict):
        return images
    hydrated: dict = {}
    for relative, content in images.items():
        if isinstance(content, dict) and "sha256" in content:
            hydrated[relative] = _inflate_blob(project, content)
        else:
            hydrated[relative] = content
    return hydrated
def write_receipt(project: Path, receipt: dict[str, object], expected: bytes | None) -> bytes:
    content = receipt_bytes(_compact_receipt_images(project, receipt), project)
    atomic_write(project, project / RECEIPT_NAME, content, expected)
    return content
def read_receipt(project: Path) -> tuple[dict[str, object], bytes]:
    raw = read_file(project, project / RECEIPT_NAME)
    if raw is None:
        raise ValueError("ChaosEngine host receipt is missing or invalid")
    try:
        value = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError("ChaosEngine host receipt is missing or invalid") from error
    if not isinstance(value, dict) or value.get("schemaVersion") != SCHEMA_VERSION:
        raise ValueError("ChaosEngine host receipt schema is unsupported")
    integrity = value.get("integritySha256")
    authentication = value.get("authenticationHmac")
    body = {key: item for key, item in value.items() if key not in {"integritySha256", "authenticationHmac"}}
    encoded = json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
    if integrity != sha256_bytes(encoded) or authentication != authenticate(project, "receipt", encoded):
        raise ValueError("ChaosEngine host receipt integrity drift detected")
    for key in ("before", "after"):
        if key in value:
            value[key] = _hydrate_image_map(project, value[key])
    if value.get("phase") not in {"installing", "installed", "removing"}:
        raise ValueError("ChaosEngine host receipt phase is invalid")
    capability_digest = value.get("capabilityPolicySha256")
    if capability_digest is not None and (
        not isinstance(capability_digest, str)
        or re.fullmatch(r"[0-9a-f]{64}", capability_digest) is None
    ):
        raise ValueError("ChaosEngine host receipt capability policy is invalid")
    stored_hosts = value.get("hosts")
    current_hosts = host_routes()
    if (
        isinstance(stored_hosts, dict)
        and stored_hosts.get("gemini") == LEGACY_GEMINI_HOST_ROUTE
        and current_hosts.get("gemini") != LEGACY_GEMINI_HOST_ROUTE
    ):
        stored_hosts = dict(stored_hosts)
        stored_hosts["gemini"] = current_hosts["gemini"]
        value["hosts"] = stored_hosts
    if stored_hosts != current_hosts:
        if not host_routes_cover(stored_hosts) or not isinstance(stored_hosts, dict) or set(stored_hosts) == set(current_hosts):
            raise ValueError("ChaosEngine host receipt routes are invalid")
        value["hosts"] = dict(current_hosts)
    decode_images(value.get("before"), nullable=True)
    decode_images(value.get("after"), nullable=True)
    before_value = value.get("before")
    after_value = value.get("after")
    if isinstance(before_value, dict) and isinstance(after_value, dict):
        missing = set(managed_paths()) - set(after_value)
        if missing:
            current = current_images(project)
            for relative in missing:
                if current[relative] is not None:
                    encoded = base64.b64encode(current[relative]).decode("ascii")
                    before_value[relative] = encoded
                    after_value[relative] = encoded
    directories = receipt_directories(value)
    if directories:
        directory_marker(project, value, directories[0])
    intent = value.get("rollbackIntent")
    if intent is not None and (
        not isinstance(intent, dict)
        or set(intent) != {"desiredCommit", "priorCommit"}
        or any(not isinstance(item, str) or len(item) != 40 for item in intent.values())
    ):
        raise ValueError("ChaosEngine host rollback intent is invalid")
    return value, raw
def strip_known_json_ownership(
    current: bytes, before: bytes | None, after: bytes | None, *, label: str
) -> bytes:
    """Invert exact owned MCP entries and leave unrelated servers untouched."""
    try:
        value = json.loads(current)
        original = json.loads(before) if before is not None else {}
        recorded = json.loads(after) if after is not None else {}
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError(f"invalid {label} configuration") from error
    if not isinstance(value, dict) or not isinstance(original, dict) or not isinstance(recorded, dict):
        raise ValueError(f"invalid {label} configuration")
    servers = value.get("mcpServers", {})
    original_servers = original.get("mcpServers", {})
    recorded_servers = recorded.get("mcpServers", {})
    if not isinstance(servers, dict) or not isinstance(original_servers, dict) or not isinstance(recorded_servers, dict):
        raise ValueError("invalid MCP server configuration")
    for name in ("chaosengine-memory", "chaosengine-mempalace", "context7", "chrome-devtools-mcp", "maven-tools-mcp"):
        if name not in servers:
            continue
        expected = [
            collection[name]
            for collection in (original_servers, recorded_servers)
            if name in collection
        ]
        legacy_server = name in {"chaosengine-memory", "chaosengine-mempalace"} and servers[name] in (
            legacy_owned_python_server(name, "nt"),
            legacy_owned_python_server(name, "posix"),
        )
        owned_shape = replaceable_owned_server(name, servers[name], {}) or legacy_server or (
            name == "maven-tools-mcp" and servers[name] == LEGACY_MAVEN_TOOLS_SERVER
        )
        wrote_entry = (
            name in recorded_servers
            and recorded_servers[name] != original_servers.get(name)
            and servers[name] == recorded_servers[name]
        )
        if servers[name] in expected:
            if owned_shape or wrote_entry:
                del servers[name]
            continue
        raise ValueError(f"ChaosEngine MCP server collision: {name}")
    for name in ("sha" + "ft-memory", "mempalace"):
        if name not in servers:
            continue
        if not exact_legacy_alias(name, servers[name]):
            raise ValueError(f"ChaosEngine MCP server collision: {name}")
        del servers[name]
    return (json.dumps(value, indent=2, sort_keys=True) + "\n").encode()
PACKAGE_HOOK_FILES = (
    "guard.py",
    "kernel.py",
    "_part_loader.py",
    "_prompt_and_ast.py",
    "launch.js",
    "launch.py",
    "run.sh",
    "run.ps1",
    "run.py",
    "lifecycle.py",
    "entry_gate.py",
    "hook_dedupe.py",
    "matchers.json",
    "reflection.py",
    "session_scratch.py",
)
PACKAGE_HOOK_PATHS = tuple(
    f"plugins/chaos-engine/hooks/{name}" for name in PACKAGE_HOOK_FILES
)
ROLE_ADAPTER_PATHS = tuple(
    f"{root}/chaos-engine-{role}{suffix}"
    for root, suffix in ((".claude/agents", ".md"), (".codex/agents", ".toml"))
    for role in (
        "orchestrator",
        "implementer",
        "reviewer",
        "tester",
        "mechanical-helper",
        "scout",
    )
) + (".grok/agents/chaos-engine-scout.md",)
def package_hook_bytes(name: str) -> bytes:
    """Return the candidate package hook bytes shipped beside this module."""
    return (Path(__file__).resolve().parents[1] / "hooks" / name).read_bytes()
def ensure_launch_py_after(
    after: dict[str, bytes | None],
    *,
    project: Path | None = None,
    before: dict[str, bytes | None] | None = None,
) -> dict[str, bytes | None]:
    """#7667/#1211: ship launch.py and static run.* launchers with plugin hooks."""
    after = dict(after)
    sel = _explicit_selected_hosts(project) if project is not None else None
    for name in ("launch.py", "run.sh", "run.ps1", "run.py"):
        rel = f"plugins/chaos-engine/hooks/{name}"
        after[rel] = package_hook_bytes(name)
        if sel and not _path_allowed_for_hosts(rel, sel):
            after[rel] = (before or {}).get(rel)
    if project is not None:
        consumer = consumer_mode_module()
        if consumer is not None and consumer.enabled(project) and before is not None:
            after, _ = consumer.filter_content(project, before, after)
    return after
