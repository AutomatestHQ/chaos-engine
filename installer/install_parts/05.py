from __future__ import annotations
def apply_mcp_doctor_status(
    result: dict[str, object],
    components: object,
    mcp_status: dict[str, object],
) -> None:
    """Map one MCP probe onto required mcps + overall doctor status (#5630/#5680)."""
    mcp_status_value = str(mcp_status.get("status") or "recovery-required")
    if not isinstance(components, dict) or not isinstance(components.get("mcps"), dict):
        if mcp_status_value not in {"healthy", "compatible-legacy", "degraded", "sync-advisory"}:
            result["status"] = "recovery-required"
        return
    mcps = components["mcps"]
    if mcp_status_value == "healthy":
        return
    if mcp_status_value in {"compatible-legacy", "degraded", "sync-advisory"}:
        # Memory default-branch write gate is advisory for required mcps (#5630).
        mcps["status"] = "compatible-legacy"
        _attach_probe_fields(mcps, mcp_status)
        return
    result["status"] = "recovery-required"
    mcps["status"] = "recovery-required"
    _attach_probe_fields(mcps, mcp_status)
    if not mcps.get("fixNext"):
        named = component_fix_next("mcps", mcps)
        if named:
            mcps["fixNext"] = named


def apply_hooks_probe_failure(result: dict[str, object], components: object) -> None:
    """Name a failed hook runtime probe (#5680)."""
    result["status"] = "recovery-required"
    if not isinstance(components, dict) or not isinstance(components.get("hooks"), dict):
        return
    hooks = components["hooks"]
    hooks["status"] = "recovery-required"
    hooks["detail"] = HOOKS_PROBE_FAILED_DETAIL
    hooks["code"] = HOOKS_PROBE_FAILED_CODE
    named = component_fix_next("hooks", hooks)
    if named:
        hooks["fixNext"] = named


def attach_host_environment_finding(
    component: dict[str, object],
    *,
    detail: str,
    fix_next: str,
    code: str | None = None,
) -> None:
    """Record a host-environment advisory without flipping install-owned component health (#5699)."""
    finding: dict[str, object] = {
        "status": "sync-advisory",
        "detail": detail,
        "fixNext": fix_next,
    }
    if isinstance(code, str) and re.fullmatch(r"[A-Z][A-Z0-9_]{0,63}", code):
        finding["code"] = code
    component["hostEnvironment"] = finding


def apply_hooks_host_environment_probe(
    result: dict[str, object],
    components: object,
) -> None:
    """Owned hook files stay healthy; runtime host probe is advisory (#5699)."""
    if not isinstance(components, dict) or not isinstance(components.get("hooks"), dict):
        return
    hooks = components["hooks"]
    if hooks.get("status") != "healthy":
        apply_hooks_probe_failure(result, components)
        return
    named = component_fix_next(
        "hooks",
        {
            "status": "recovery-required",
            "detail": HOOKS_PROBE_FAILED_DETAIL,
            "code": HOOKS_PROBE_FAILED_CODE,
        },
    )
    attach_host_environment_finding(
        hooks,
        detail=HOOKS_PROBE_FAILED_DETAIL,
        fix_next=named
        or (
            f"Run `{_doctor_python_cli()} .chaos-engine/install.py repair "
            "--project . --component hooks`, reload/trust hooks in the active host, "
            f"then `{_doctor_python_cli()} .chaos-engine/install.py doctor --project .`."
        ),
        code=HOOKS_PROBE_FAILED_CODE,
    )


def apply_ce_plugin_pin_doctor(
    result: dict[str, object],
    components: object,
    project: Path,
    policy_mod: object,
) -> None:
    """Fail/heal when enabledPlugins includes non-CE plugins (#5783)."""
    settings_path = project / ".claude" / "settings.json"
    if not settings_path.is_file():
        return
    try:
        payload = json.loads(settings_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return
    if not isinstance(payload, dict):
        return
    enabled = payload.get("enabledPlugins")
    error_fn = getattr(policy_mod, "enabled_plugins_policy_error", None)
    pin_fn = getattr(policy_mod, "pin_enabled_plugins", None)
    if not callable(error_fn):
        return
    error = error_fn(enabled if isinstance(enabled, dict) else None)
    if not error:
        return
    # Heal: rewrite enable list to CE trio when marketplace name is known.
    marketplace = "chaos-engine-project"
    marketplaces = payload.get("extraKnownMarketplaces")
    if isinstance(marketplaces, dict) and marketplaces:
        marketplace = str(next(iter(marketplaces)))
    if callable(pin_fn) and isinstance(enabled, dict):
        payload["enabledPlugins"] = pin_fn(enabled, marketplace_name=marketplace)
        settings_path.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        plugins = components.get("plugins") if isinstance(components, dict) else None
        if isinstance(plugins, dict):
            plugins["detail"] = f"Healed extra enabled plugins. Was: {error}"
        return
    result["status"] = "recovery-required"
    if isinstance(components, dict) and isinstance(components.get("plugins"), dict):
        components["plugins"]["status"] = "recovery-required"
        components["plugins"]["detail"] = error
        components["plugins"]["fixNext"] = (
            "Enable only chaos-engine, caveman, and ponytail plugins."
        )


def apply_dual_grok_hook_doctor(result: dict[str, object], project: Path) -> None:
    """Report when Claude-compat settings and native .grok hooks are both active."""
    claude = project / ".claude" / "settings.json"
    native = project / ".grok" / "hooks" / "lifecycle.json"
    if not claude.is_file() or not native.is_file():
        return
    try:
        claude_text = claude.read_text(encoding="utf-8", errors="ignore").casefold()
        native_text = native.read_text(encoding="utf-8", errors="ignore").casefold()
    except OSError:
        return
    if "chaos" not in claude_text or "chaos" not in native_text:
        return
    components = result.get("components")
    if not isinstance(components, dict):
        return
    components["grok-hook-surfaces"] = {
        "status": "sync-advisory",
        "taskImpact": "advisory",
        "reason": "both Claude-compat and native .grok hooks are active",
        "code": "CE_DUAL_GROK_HOOKS",
    }


def apply_grok_lean_doctor(result: dict, project: Path) -> None:
    """Attach lean-compat / lean-skills / skill-dedupe advisories (#5802/#5804/#5805)."""
    import importlib.util as _ilu
    import sys as _sys

    path = runtime_module(checkout_root(), "grok_lean_config.py")
    if not path.is_file():
        return
    spec = _ilu.spec_from_file_location("ce_grok_lean_doctor", path)
    if spec is None or spec.loader is None:
        return
    mod = _ilu.module_from_spec(spec)
    previous = _sys.dont_write_bytecode
    _sys.dont_write_bytecode = True
    _prev = _sys.modules.get(spec.name)
    _sys.modules[spec.name] = mod
    try:
        spec.loader.exec_module(mod)
    except BaseException:
        if _prev is None:
            _sys.modules.pop(spec.name, None)
        else:
            _sys.modules[spec.name] = _prev
        raise
    finally:
        _sys.dont_write_bytecode = previous
    hosts = result.get("hosts")
    if not isinstance(hosts, dict):
        hosts = {}
        result["hosts"] = hosts
    compat = mod.doctor_lean_compat(project, heal=True)
    if isinstance(compat, dict) and compat.get("status") != "skipped":
        hosts["grokLeanCompat"] = compat
        if compat.get("status") == "sync-advisory":
            hosts.setdefault("hostEnvironment", {})
            env = hosts["hostEnvironment"]
            if isinstance(env, dict) and env.get("status") != "sync-advisory":
                hosts["hostEnvironment"] = {
                    "status": "sync-advisory",
                    "detail": "grok-lean-compat",
                    "fixNext": compat.get("fixNext") or compat.get("detail"),
                }
    tip = mod.doctor_lean_skills_tip(project)
    if isinstance(tip, dict) and tip.get("status") == "sync-advisory":
        hosts["grokLeanSkills"] = tip
    # skill dedupe best-effort (also inside grok_runtime_status)
    dedupe = mod.doctor_grok_skill_dedupe(project)
    if isinstance(dedupe, dict) and dedupe.get("status") != "skipped":
        hosts["grokSkillDedupe"] = dedupe

def apply_companion_and_identity_doctor(result: dict, project: Path) -> None:
    """Doctor: self-heal companions + identity via official CE publish paths (#5806/#5807/#5811)."""
    import importlib.util as _ilu

    components = result.get("components")
    if not isinstance(components, dict):
        components = {}
        result["components"] = components
    bundle = read_bundle_options(project)
    missing_enabled: list[str] = []
    for name, rel in (
        ("caveman", "plugins/caveman/skills/caveman/SKILL.md"),
        ("ponytail", "plugins/ponytail/skills/ponytail/SKILL.md"),
        ("icm-architect", "plugins/icm-architect/skills/icm-architect/SKILL.md"),
    ):
        enabled = bool(bundle.get(name, True))
        present = (project / rel).is_file()
        if enabled and not present:
            missing_enabled.append(name)

    healed: dict[str, object] = {}
    if missing_enabled:
        # Official CE companion install = rematerialize vendor pins (same bytes as install).
        hosts_path = runtime_module(checkout_root(), "hosts.py")
        if hosts_path.is_file():
            spec = _ilu.spec_from_file_location("ce_hosts_companion_heal", hosts_path)
            if spec is not None and spec.loader is not None:
                hosts_mod = _ilu.module_from_spec(spec)
                try:
                    import sys as _sys

                    previous = _sys.dont_write_bytecode
                    _sys.dont_write_bytecode = True
                    _prev = _sys.modules.get(spec.name)
                    _sys.modules[spec.name] = hosts_mod
                    try:
                        spec.loader.exec_module(hosts_mod)
                    except BaseException:
                        if _prev is None:
                            _sys.modules.pop(spec.name, None)
                        else:
                            _sys.modules[spec.name] = _prev
                        raise
                    finally:
                        _sys.dont_write_bytecode = previous
                    healed = hosts_mod.rematerialize_companions(
                        project, names=tuple(missing_enabled)
                    )
                except (OSError, ValueError, AttributeError) as error:
                    healed = {"status": "failed", "error": str(error), "missing": missing_enabled}

    for name, rel in (
        ("caveman", "plugins/caveman/skills/caveman/SKILL.md"),
        ("ponytail", "plugins/ponytail/skills/ponytail/SKILL.md"),
        ("icm-architect", "plugins/icm-architect/skills/icm-architect/SKILL.md"),
    ):
        enabled = bool(bundle.get(name, True))
        present = (project / rel).is_file()
        key = f"companion-{name}"
        if not enabled:
            components[key] = {
                "status": "absent",
                "taskImpact": "optional",
                "detail": f"{name}-disabled-by-bundle",
            }
            continue
        if present:
            detail = f"{name}-healthy"
            if name in missing_enabled and healed.get("status") == "healthy":
                detail = f"{name}-self-healed-from-vendor"
            components[key] = {
                "status": "healthy",
                "taskImpact": "required",
                "detail": detail,
            }
            continue
        # Heal failed — agentic handoff with official install command, not bare doctor choreography.
        doctor = f"{_doctor_python_cli()} .chaos-engine/install.py doctor --project ."
        repair = f"{_doctor_python_cli()} .chaos-engine/install.py repair --project . --component plugins"
        # Portable tree must not embed origin repo URLs (forbiddenTokens).
        oneliner = "the ChaosEngine install one-liner from INSTALL.md"
        handoff_dir = project / ".chaos-engine-state"
        handoff_dir.mkdir(parents=True, exist_ok=True)
        handoff = handoff_dir / "companion-handoff.md"
        prompt = (
            f"Heal ChaosEngine companion `{name}` using the official CE installer path. "
            f"From the project root run `{repair}` (preferred) or {oneliner} "
            f"without `--without-{name}`. Then run `{doctor}`. "
            f"Do not invent an alternate installer. See #5811."
        )
        try:
            handoff.write_text(
                "\n".join(
                    [
                        "# Companion handoff",
                        "",
                        f"- Missing: `{rel}`",
                        f"- Official repair: `{repair}`",
                        f"- Official install one-liner: `{oneliner}`",
                        "",
                        "Pasteable agent prompt:",
                        "",
                        f"`{prompt}`",
                        "",
                    ]
                ),
                encoding="utf-8",
            )
        except OSError:
            # Best-effort handoff file; doctor still returns sync-advisory + agentPrompt.
            pass
        components[key] = {
            "status": "sync-advisory",
            "taskImpact": "required",
            "detail": f"{name}-missing-after-heal-attempt",
            "fixNext": (
                "Complete companion heal using .chaos-engine-state/companion-handoff.md "
                "(official repair/install), then rerun doctor. (#5806/#5811)"
            ),
            "agentPrompt": prompt,
        }
        # Keep overall status advisory when heal attempted; do not force recovery-required
        # when an official install path is documented for the operator/agent.

    identity_path = runtime_module(checkout_root(), "identity_md.py")
    if identity_path.is_file():
        import sys as _sys

        spec = _ilu.spec_from_file_location("ce_identity_doctor", identity_path)
        if spec is not None and spec.loader is not None:
            mod = _ilu.module_from_spec(spec)
            previous = _sys.dont_write_bytecode
            _sys.dont_write_bytecode = True
            _prev = _sys.modules.get(spec.name)
            _sys.modules[spec.name] = mod
            try:
                spec.loader.exec_module(mod)
            except BaseException:
                if _prev is None:
                    _sys.modules.pop(spec.name, None)
                else:
                    _sys.modules[spec.name] = _prev
                raise
            finally:
                _sys.dont_write_bytecode = previous
            identity = mod.ensure_identity_file(project, heal=True)
            components["identity"] = {
                "status": "healthy" if identity.get("status") == "healthy" else "sync-advisory",
                "taskImpact": "advisory",
                **{k: v for k, v in identity.items() if k != "status"},
            }


def apply_mcp_policy_doctor(
    result: dict[str, object],
    components: object,
    project: Path,
    policy_mod: object,
) -> None:
    """Project-overlay MCP conflicts fail doctor; user/global aliases are advisory (#5699)."""
    if not isinstance(components, dict) or not isinstance(components.get("mcps"), dict):
        return
    mcps = components["mcps"]
    project_error = policy_mod.project_mcp_policy_error(project)
    if project_error:
        result["status"] = "recovery-required"
        mcps["status"] = "recovery-required"
        mcps["detail"] = project_error
        mcps["fixNext"] = policy_mod.HEAL_PROMPT
        return
    # #5781: when gh is healthy, strip user-host GitHub MCP during doctor/repair path.
    repair_fn = getattr(policy_mod, "repair_user_github_mcp", None)
    if callable(repair_fn):
        try:
            repaired = repair_fn()
        except (OSError, subprocess.TimeoutExpired):
            repaired = None
        if isinstance(repaired, dict) and repaired.get("stripped"):
            mcps["githubMcpRepair"] = repaired
            attach_host_environment_finding(
                mcps,
                detail=(
                    "Disabled user-host GitHub MCP because gh auth status is healthy."
                ),
                fix_next=policy_mod.HEAL_PROMPT,
            )
        elif isinstance(repaired, dict) and repaired.get("preserved"):
            mcps["githubMcpRepair"] = repaired
    finding = policy_mod.user_mcp_policy_finding(project)
    if finding and mcps.get("status") in {
        "healthy",
        "compatible-legacy",
        "degraded",
        "sync-advisory",
    }:
        attach_host_environment_finding(
            mcps,
            detail=finding,
            fix_next=policy_mod.HEAL_PROMPT,
        )
    skill_error = policy_mod.user_skill_collision_error()
    if skill_error and mcps.get("status") in {
        "healthy",
        "compatible-legacy",
        "degraded",
        "sync-advisory",
    }:
        attach_host_environment_finding(
            mcps,
            detail=skill_error,
            fix_next=policy_mod.HEAL_PROMPT,
        )
    bundled = getattr(policy_mod, "overlay_bundled_skill_error", lambda _p: None)(project)
    if bundled:
        result["status"] = "recovery-required"
        skills = components.get("skills")
        if isinstance(skills, dict):
            skills["status"] = "recovery-required"
            skills["detail"] = bundled
            skills["fixNext"] = (
                "Remove vendored Grok office/game skills from the overlay catalog."
            )
    # #5780: document unfixable Grok host-product limits when extras cannot be deleted.
    grok_status = getattr(policy_mod, "grok_host_product_status", None)
    if callable(grok_status):
        hosts = components.get("hosts")
        if isinstance(hosts, dict):
            hosts["grokHostProduct"] = grok_status()


def _codex_hook_config_texts(project: Path) -> tuple[str, ...]:
    """Project Codex config plus the user config. Tests pass texts directly."""
    texts: list[str] = []
    candidates = [project / ".codex" / "config.toml"]
    home = os.environ.get("CODEX_HOME")
    candidates.append((Path(home) if home else user_scope_paths()[0] / ".codex") / "config.toml")
    for path in candidates:
        if not path.is_file():
            continue
        try:
            texts.append(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError):
            continue
    return tuple(texts)


def memory_cli_miss_is_absent_store(dependency_status: object, retrieval: object) -> bool:
    """True when a missing runtime's memory CLI failure is absence, not recovery.

    A present store that fails schema checks still returns False so doctor
    keeps recovery-required. A healthy dependency that exits is a real failure.
    """
    if dependency_status != "absent" or not isinstance(retrieval, dict):
        return False
    if str(retrieval.get("status") or "") != "recovery-required":
        return False
    code = str(retrieval.get("code") or "")
    return code not in {"memory-store-schema-invalid", "memory-check-invalid-store"}


def doctor_with_dependencies(
    project: Path, *, verify_clients: bool = True, probe_retrieve: bool = False
) -> dict[str, object]:
    """Verify installed files and actively execute every dependency entrypoint probe."""
    result = status_with_dependencies(project, active_probes=True)
    if (project.resolve() / ACCOUNT_ROLLBACK_JOURNAL_NAME).exists():
        result["clients"] = {}
        result["activationProof"] = {}
        result["phaseLedger"] = {"schemaVersion": 1, "sessions": 0, "status": "absent"}
        result["learningMetrics"] = {"schemaVersion": 1, "status": "absent"}
        result["ceBrief"] = {"schemaVersion": 1, "status": "absent"}
        result["officialSelfHeal"] = {"healed": [], "failed": [], "skipped": []}
        return result
    target = project.resolve() / INSTALL_DIRECTORY
    host_controller = load_installed_controller(target, "hosts")
    dependency = result.get("dependencies")
    generation_path = dependency.get("path") if isinstance(dependency, dict) else None
    if not isinstance(generation_path, str):
        generation_path = None
    account_commands = None
    account_receipt = project.resolve() / ".chaos-engine-dependencies.json"
    if account_receipt.is_file() and not is_link_or_reparse(account_receipt):
        controller = load_dependency_controller(target)
        receipt = controller.read_account_receipt(project.resolve())
        commands = receipt.get("commands")
        if isinstance(commands, dict):
            account_commands = commands
    components = result.get("components")
    dependency_status = dependency.get("status") if isinstance(dependency, dict) else None
    # Skip-tools never creates a runtime. Probing memory then reports
    # recovery-required for a store this install did not create. A wiped runtime
    # still probes, but a CLI miss stays an advisory absence. A provisioned
    # runtime still probes. A missing interpreter still fails closed below.
    if not (dependency_status == "absent" and tools_were_skipped(target)):
        retrieval = host_controller.retrieval_runtime_status(project.resolve(), account_commands)
        retrieval_status = str(retrieval.get("status") or "recovery-required")
        if retrieval_status != "healthy":
            if memory_cli_miss_is_absent_store(dependency_status, retrieval):
                retrieval_status = "absent"
            if isinstance(components, dict) and isinstance(components.get("memory"), dict):
                components["memory"]["status"] = retrieval_status
                if retrieval.get("reason"):
                    components["memory"]["reason"] = retrieval["reason"]
                code = retrieval.get("code")
                if isinstance(code, str) and re.fullmatch(r"[a-z][a-z0-9-]{0,63}", code):
                    components["memory"]["code"] = code
            # compatible-legacy / sync-advisory / degraded, and an absent CLI
            # on a missing runtime, must not flip overall (#G1, #547).
            if retrieval_status not in DOCTOR_NON_ESCALATING_STATUSES | {"absent"}:
                result["status"] = "recovery-required"
    managed_python = resolve_managed_python(generation_path, account_commands)
    if managed_python is None:
        managed_python = heal_managed_python(
            project.resolve(),
            generation_path=generation_path,
            account_commands=account_commands,
        )
    if managed_python is None:
        result["status"] = "recovery-required"
        apply_managed_python_missing(components)
    else:
        apply_mcp_doctor_status(
            result,
            components,
            host_controller.mcp_runtime_status(
                project.resolve(), managed_python, account_commands
            ),
        )
        if not host_controller.hook_runtime_healthy(project.resolve(), managed_python):
            # Owned hook payload stays healthy; host runtime probe is advisory (#5699).
            apply_hooks_host_environment_probe(result, components)
    apply_merge_handoff_fix_next(project.resolve(), components)
    try:
        import importlib.util as _ilu

        policy_path = runtime_module(checkout_root(), "mcp_policy.py")
        if policy_path.is_file() and isinstance(components, dict):
            _spec = _ilu.spec_from_file_location("ce_mcp_policy_doctor", policy_path)
            if _spec is not None and _spec.loader is not None:
                _mod = _ilu.module_from_spec(_spec)
                _prev = sys.modules.get(_spec.name)
                sys.modules[_spec.name] = _mod
                try:
                    _spec.loader.exec_module(_mod)
                except BaseException:
                    if _prev is None:
                        sys.modules.pop(_spec.name, None)
                    else:
                        sys.modules[_spec.name] = _prev
                    raise
                apply_mcp_policy_doctor(result, components, project.resolve(), _mod)
                apply_companion_and_identity_doctor(result, project.resolve())
                apply_ce_plugin_pin_doctor(result, components, project.resolve(), _mod)
                conflict = _mod.user_instruction_conflict_error(project.resolve())
                if conflict and isinstance(components.get("hosts"), dict):
                    result["status"] = "recovery-required"
                    components["hosts"]["status"] = "recovery-required"
                    components["hosts"]["detail"] = conflict
                    components["hosts"]["fixNext"] = (
                        "Remove duplicate ChaosEngine instruction from user/machine host config."
                    )
                policy_fn = getattr(host_controller, "competing_policy_errors", None)
                policy = policy_fn(project.resolve()) if callable(policy_fn) else []
                if policy and isinstance(components.get("hosts"), dict):
                    result["status"] = "recovery-required"
                    components["hosts"]["status"] = "recovery-required"
                    components["hosts"]["detail"] = "; ".join(policy)
                    components["hosts"]["fixNext"] = (
                        "Reinstall host instruction markers so AGENTS.md, CLAUDE.md, "
                        "GEMINI.md, and copilot-instructions share one policy sentence."
                    )
        match_path = runtime_module(checkout_root(), "overlay_match.py")
        if match_path.is_file() and isinstance(components, dict):
            _spec = _ilu.spec_from_file_location("ce_overlay_match_doctor", match_path)
            if _spec is not None and _spec.loader is not None:
                _mod = _ilu.module_from_spec(_spec)
                _prev = sys.modules.get(_spec.name)
                sys.modules[_spec.name] = _mod
                try:
                    _spec.loader.exec_module(_mod)
                except BaseException:
                    if _prev is None:
                        sys.modules.pop(_spec.name, None)
                    else:
                        sys.modules[_spec.name] = _prev
                    raise
                _mod.apply_doctor_overlay_match(result, project.resolve())
                if hasattr(_mod, "apply_policy_hash_doctor"):
                    _mod.apply_policy_hash_doctor(
                        result, project.resolve(), probe_retrieve=probe_retrieve
                    )
                if hasattr(_mod, "apply_mempalace_backend_doctor"):
                    _mod.apply_mempalace_backend_doctor(result, project.resolve())
        heal_path = runtime_module(checkout_root(), "official_self_heal.py")
        if heal_path.is_file() and isinstance(components, dict):
            _spec = _ilu.spec_from_file_location("ce_official_self_heal_doctor", heal_path)
            if _spec is not None and _spec.loader is not None:
                _mod = _ilu.module_from_spec(_spec)
                _prev = sys.modules.get(_spec.name)
                sys.modules[_spec.name] = _mod
                try:
                    _spec.loader.exec_module(_mod)
                except BaseException:
                    if _prev is None:
                        sys.modules.pop(_spec.name, None)
                    else:
                        sys.modules[_spec.name] = _prev
                    raise
                _mod.apply_doctor_official_self_heal(
                    result,
                    project.resolve(),
                    repair=repair_component,
                    bundle=read_bundle_options(project.resolve()),
                )
                _mod.apply_official_self_heal_fix_next(project.resolve(), components)
    except (OSError, RuntimeError, ValueError, AttributeError, ImportError, TypeError):
        # Optional #5689/#5811 probes; missing helpers must not crash doctor.
        pass
    try:
        import errno as _errno

        prereq_path = runtime_module(checkout_root(), "prerequisites.py")
        stale_entries: list[str] = []
        fix_next_msg = ""
        if prereq_path.is_file():
            _pspec = _ilu.spec_from_file_location("ce_prerequisites_doctor", prereq_path)
            if _pspec is not None and _pspec.loader is not None:
                _pmod = _ilu.module_from_spec(_pspec)
                _prev = sys.modules.get(_pspec.name)
                sys.modules[_pspec.name] = _pmod
                try:
                    _pspec.loader.exec_module(_pmod)
                except BaseException:
                    if _prev is None:
                        sys.modules.pop(_pspec.name, None)
                    else:
                        sys.modules[_pspec.name] = _prev
                    raise
                if hasattr(_pmod, "stale_fuse_path_entries"):
                    stale_entries = list(_pmod.stale_fuse_path_entries())
                if stale_entries and hasattr(_pmod, "stale_fuse_path_fix_next"):
                    fix_next_msg = str(_pmod.stale_fuse_path_fix_next(stale_entries))
                if hasattr(_pmod, "chaosengine_cli_advisory") and isinstance(components, dict):
                    cli_advisory = _pmod.chaosengine_cli_advisory()
                    if isinstance(cli_advisory, dict):
                        components["chaosengine-cli"] = cli_advisory
        else:
            enotconn = getattr(_errno, "ENOTCONN", 107)
            for _seg in os.environ.get("PATH", "").split(os.pathsep):
                if _seg.strip():
                    try:
                        os.stat(_seg.strip())
                    except OSError as _exc:
                        if _exc.errno == enotconn:
                            stale_entries.append(_seg.strip())
        if stale_entries and isinstance(components, dict):
            detail_msg = f"Stale FUSE/disconnected mount in PATH (ENOTCONN): {', '.join(stale_entries)}"
            if not fix_next_msg:
                fix_next_msg = f"Unmount/remount or remove stale PATH entry: {', '.join(stale_entries)}"
            components["stale-fuse-path"] = {
                "status": "sync-advisory",
                "taskImpact": "advisory",
                "code": "CE_STALE_FUSE_PATH",
                "detail": detail_msg,
                "fixNext": fix_next_msg,
                "entries": stale_entries,
                "hostEnvironment": {
                    "status": "sync-advisory",
                    "code": "CE_STALE_FUSE_PATH",
                    "detail": detail_msg,
                    "fixNext": fix_next_msg,
                },
            }
    except (OSError, RuntimeError, ValueError, AttributeError, ImportError, TypeError):
        pass
    result.setdefault(
        "officialSelfHeal",
        {"healed": [], "failed": [], "skipped": []},
    )
    reconcile_doctor_overall_status(result)
    if not verify_clients:
        # Still attach activationProof from receipt when available (no live CLI probe).
        result.setdefault("activationProof", {})
        result.setdefault(
            "phaseLedger",
            {"schemaVersion": 1, "sessions": 0, "status": "absent"},
        )
        result.setdefault(
            "learningMetrics",
            {"schemaVersion": 1, "status": "absent"},
        )
        result.setdefault(
            "ceBrief",
            {"schemaVersion": 1, "status": "absent"},
        )
        reconcile_doctor_overall_status(result)
        return result
    apply_plugin_client_health(
        result,
        project,
        host_controller,
        attach_clients=True,
        attach_activation_proof=True,
    )
    try:
        ledger_path = runtime_module(checkout_root(), "phase_ledger.py")
        if ledger_path.is_file():
            import importlib.util as _ilu

            _spec = _ilu.spec_from_file_location("chaos_engine_phase_ledger_doctor", ledger_path)
            if _spec is not None and _spec.loader is not None:
                _mod = _ilu.module_from_spec(_spec)
                _prev = sys.modules.get(_spec.name)
                sys.modules[_spec.name] = _mod
                try:
                    _spec.loader.exec_module(_mod)
                except BaseException:
                    if _prev is None:
                        sys.modules.pop(_spec.name, None)
                    else:
                        sys.modules[_spec.name] = _prev
                    raise
                result["phaseLedger"] = _mod.doctor_phase_ledger_summary(project)
    except (OSError, RuntimeError, ValueError, AttributeError):
        result["phaseLedger"] = {"schemaVersion": 1, "sessions": 0, "status": "absent"}
    try:
        metrics_path = runtime_module(checkout_root(), "learning.py")
        if metrics_path.is_file():
            import importlib.util as _ilu

            _spec = _ilu.spec_from_file_location(
                "chaos_engine_learning_metrics_doctor", metrics_path
            )
            if _spec is not None and _spec.loader is not None:
                _mod = _ilu.module_from_spec(_spec)
                _prev = sys.modules.get(_spec.name)
                sys.modules[_spec.name] = _mod
                try:
                    _spec.loader.exec_module(_mod)
                except BaseException:
                    if _prev is None:
                        sys.modules.pop(_spec.name, None)
                    else:
                        sys.modules[_spec.name] = _prev
                    raise
                result["learningMetrics"] = _mod.doctor_learning_metrics(project)
    except (OSError, RuntimeError, ValueError, AttributeError):
        result["learningMetrics"] = {"schemaVersion": 1, "status": "absent"}
    try:
        brief_path = runtime_module(checkout_root(), "ce_brief.py")
        if brief_path.is_file():
            import importlib.util as _ilu

            _spec = _ilu.spec_from_file_location(
                "chaos_engine_ce_brief_doctor", brief_path
            )
            if _spec is not None and _spec.loader is not None:
                _mod = _ilu.module_from_spec(_spec)
                _prev = sys.modules.get(_spec.name)
                sys.modules[_spec.name] = _mod
                try:
                    _spec.loader.exec_module(_mod)
                except BaseException:
                    if _prev is None:
                        sys.modules.pop(_spec.name, None)
                    else:
                        sys.modules[_spec.name] = _prev
                    raise
                result["ceBrief"] = _mod.doctor_ce_brief(project)
    except (OSError, RuntimeError, ValueError, AttributeError):
        result["ceBrief"] = {"schemaVersion": 1, "status": "absent"}
    reconcile_doctor_overall_status(result)
    return result


_SECRET_FIELD = re.compile(
    r"(?:authorization|credential|password|private.?key|secret|token)", re.IGNORECASE
)
_URL_CREDENTIAL = re.compile(r"(?P<scheme>[a-z][a-z0-9+.-]*://)[^/@\s]+@", re.IGNORECASE)
_DIAGNOSTIC_FIELDS = {
    "status": {
        "schemaVersion", "identity", "kind", "status", "commit", "distribution",
        "policySha256", "kernel", "hosts", "dependencies", "components",
        "reflectionControllerDrift", "lastInstall", "escalatingChecks",
    },
    "doctor": {
        "schemaVersion", "identity", "kind", "status", "commit", "distribution",
        "policySha256", "kernel", "hosts", "dependencies", "components", "clients",
        "activationProof", "phaseLedger", "learningMetrics", "ceBrief", "officialSelfHeal",
        "reflectionControllerDrift", "lastInstall", "escalatingChecks",
    },
    "explain": {
        "schemaVersion", "identity", "kind", "host", "event", "phase", "decision",
        "diagnosticCode", "reason", "remedy", "factsUsed", "effects", "terminalReason",
    },
}
_DIAGNOSTIC_OPTIONAL_FIELDS = {
    "status": frozenset({"reflectionControllerDrift", "lastInstall", "escalatingChecks"}),
    "doctor": frozenset({"reflectionControllerDrift", "lastInstall", "escalatingChecks"}),
}
_DIAGNOSTIC_REQUIRED_FIELDS = {
    kind: frozenset(fields) - _DIAGNOSTIC_OPTIONAL_FIELDS.get(kind, frozenset())
    for kind, fields in _DIAGNOSTIC_FIELDS.items()
}


def _diagnostic_value(value: object, project: Path) -> object:
    """Return bounded, canonical JSON data without paths or credential-shaped fields."""
    if isinstance(value, dict):
        result: dict[str, object] = {}
        for key in sorted(str(item) for item in value):
            if key in {"path", "root"}:
                continue
            child = value[key]
            # A doctor row such as secret-guard carries status. Dropping the key
            # leaves overall recovery-required with no visible component.
            if _SECRET_FIELD.search(key) and not (
                isinstance(child, dict) and "status" in child
            ):
                continue
            result[key] = _diagnostic_value(child, project)
        return result
    if isinstance(value, list):
        return [_diagnostic_value(item, project) for item in value]
    if isinstance(value, tuple):
        return [_diagnostic_value(item, project) for item in value]
    if isinstance(value, str):
        rendered = _URL_CREDENTIAL.sub(r"\g<scheme><redacted>@", value)
        replacements = ((str(project.resolve()), "<project>"), (str(user_scope_paths()[0]), "<home>"))
        for source, replacement in replacements:
            if source:
                rendered = rendered.replace(source, replacement)
                rendered = rendered.replace(source.replace("\\", "/"), replacement)
        return rendered[:2048]
    if value is None or type(value) in {bool, int, float}:
        return value
    return type(value).__name__


def validate_diagnostic_json(document: object) -> dict[str, object]:
    """Reject schema drift in the current diagnostic contract."""
    if not isinstance(document, dict) or document.get("schemaVersion") != 2:
        raise ValueError("diagnostic JSON schema v2 is invalid")
    kind = document.get("kind")
    allowed = _DIAGNOSTIC_FIELDS.get(str(kind))
    if allowed is None or set(document) - allowed:
        raise ValueError("diagnostic JSON contains unknown or removed fields")
    required = {"schemaVersion", "identity", "kind"}
    if not required <= set(document) or document.get("identity") != CANONICAL_IDENTITY:
        raise ValueError("diagnostic JSON identity is invalid")
    missing = _DIAGNOSTIC_REQUIRED_FIELDS[str(kind)] - set(document)
    if missing:
        raise ValueError(
            "diagnostic JSON is missing required fields: " + ", ".join(sorted(missing))
        )
    return document


def apply_static_overlay_doctor(state: dict[str, object], project: Path) -> None:
    """Give status the doctor's static policy-overlay row so --digest agrees (#6225)."""
    match_path = runtime_module(checkout_root(), "overlay_match.py")
    if not match_path.is_file() or not isinstance(state.get("components"), dict):
        return
    spec = importlib.util.spec_from_file_location("ce_overlay_match_status", match_path)
    if spec is None or spec.loader is None:
        return
    module = importlib.util.module_from_spec(spec)
    _prev = sys.modules.get(spec.name)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        if _prev is None:
            sys.modules.pop(spec.name, None)
        else:
            sys.modules[spec.name] = _prev
        raise
    if hasattr(module, "apply_policy_hash_doctor"):
        module.apply_policy_hash_doctor(state, project, probe_retrieve=False)


def status_json(project: Path, *, active_probes: bool = False) -> dict[str, object]:
    """Expose the stable secret-free status JSON v2 contract."""
    if active_probes:
        state = doctor_with_dependencies(project, probe_retrieve=True)
    else:
        state = status_with_dependencies(project)
        # Required `plugins` must never look healthier than doctor when a native
        # client CLI is present (#5619 status ⊆ doctor).
        target = project.resolve() / INSTALL_DIRECTORY
        if target.is_dir() and not (project.resolve() / ACCOUNT_ROLLBACK_JOURNAL_NAME).exists():
            try:
                host_controller = load_installed_controller(target, "hosts")
                apply_plugin_client_health(state, project, host_controller)
            except (OSError, RuntimeError, ValueError):
                # Status stays fail-closed via existing component/file checks.
                pass
        apply_static_overlay_doctor(state, project.resolve())
    apply_git_husk_doctor(state, Path(project).resolve())
    apply_agent_summary_doctor(state, Path(project).resolve())
    payload = {
        "schemaVersion": DIAGNOSTIC_SCHEMA_VERSION,
        "identity": CANONICAL_IDENTITY,
        "kind": "doctor" if active_probes else "status",
        **_diagnostic_value(state, project.resolve()),  # type: ignore[arg-type]
    }
    return validate_diagnostic_json(payload)


def explain_json(
    project: Path,
    event: str,
    *,
    host: str,
    session_id: str = "diagnostic-session",
    phase: str = "ReadOnly",
    target_phase: str = "",
    cancelled: bool = False,
    timed_out: bool = False,
) -> dict[str, object]:
    """Evaluate one declarative event without reading ambient session state."""
    target = project.resolve() / INSTALL_DIRECTORY
    verify_install(target)
    kernel = load_installed_controller(target / "hooks", "kernel")
    if host not in kernel.HOST_CAPABILITIES:
        raise ValueError("unsupported diagnostic host")
    normalized = kernel.normalize_event(
        {
            "hook_event_name": event,
            "session_id": session_id,
            "phase": phase,
            "target_phase": target_phase,
            "cancelled": cancelled,
            "timed_out": timed_out,
        },
        host,
    )
    report = kernel.evaluate(normalized).to_dict()
    return validate_diagnostic_json({
        **_diagnostic_value(report, project.resolve()),  # type: ignore[arg-type]
        "schemaVersion": DIAGNOSTIC_SCHEMA_VERSION,
        "identity": CANONICAL_IDENTITY,
        "kind": "explain",
    })


def uninstall_with_dependencies(
    project: Path,
    *,
    dry_run: bool = False,
    plan_fingerprint: str | None = None,
) -> dict[str, object] | None:
    """Remove ChaosEngine, then its install residue (#6407). Knowledge stores stay.

    ``dry_run`` returns the project removal plan and writes nothing. A
    ``plan_fingerprint`` from that preview stops the uninstall when the tree changed.
    """
    project = project.resolve()
    import runtime.installer_ux.preview as uninstall_preview

    if plan_fingerprint:
        uninstall_preview.refuse_stale_plan(project, plan_fingerprint)
    if dry_run:
        return uninstall_preview.project_uninstall_plan(project)
    retained_blobs = uninstall_preview.snapshot_retained_blobs(project)
    receipt_path = project / ".chaos-engine-hosts.json"
    try:
        receipt_raw = receipt_path.read_bytes() if receipt_path.is_file() else b""
    except OSError:
        receipt_raw = b""
    try:
        _uninstall_with_dependencies(project)
    except Exception:
        # Keep live receipt blobs when teardown aborts mid-flight.
        uninstall_preview.restore_retained_blobs(project, retained_blobs)
        raise
    uninstall_preview.release_uninstalled_blobs(project, receipt_raw)
    uninstall_preview.restore_retained_blobs(project, retained_blobs)
    for residue in (project / BUNDLE_OPTIONS_PATH, project / LOCK_NAME):
        with contextlib.suppress(FileNotFoundError):
            residue.unlink()
    state_dir = project / ".chaos-engine-state"
    prefs = state_dir / "kmw-prefs.json"
    try:
        if is_link_or_reparse(state_dir) or is_link_or_reparse(prefs):
            sys.stderr.write(f"warning: kmw prefs cleanup skipped (link or reparse point): {prefs}\n")
        elif prefs.is_file():
            prefs.unlink()
    except FileNotFoundError:
        pass
    except OSError as exc:
        sys.stderr.write(f"warning: kmw prefs cleanup skipped: {exc}\n")


def _uninstall_with_dependencies(  # noqa: MC0001 - coordinated host, runtime, and core teardown.
    project: Path,
) -> None:
    with project_lock(project):
        _recover_transaction(project)
        if read_account_rollback_journal(project) is not None:
            raise ValueError("account rollback recovery is required before uninstall")
        if read_cross_rollback_journal(project) is not None:
            raise ValueError("rollback recovery is required before uninstall")
        target = project / INSTALL_DIRECTORY
        try:
            # Loaded before core removal deletes the file it lives in (#6230).
            receipt_shim = _receipt_shim_module()
        except (ImportError, OSError):
            receipt_shim = None
        try:
            import runtime.user_overlay as user_overlay
        except (ImportError, OSError):
            user_overlay = None
        try:
            consumer = _consumer_mode_module()
        except (ImportError, OSError):
            consumer = None
        try:
            remove_kmw = _load_stores_module().get("remove_kmw_exclude")
        except (KeyError, OSError, RuntimeError, ValueError, TypeError, ImportError) as exc:
            sys.stderr.write(f"warning: kmw cleanup skipped: {exc}\n")
            remove_kmw = None
        runtime = project / ".chaos-engine-runtime"
        removing = project / ".chaos-engine-runtime.removing"
        backup = project / ".chaos-engine-runtime.backup"
        building = project / ".chaos-engine-runtime.building"
        if any(path.exists() or is_link_or_reparse(path) for path in (backup, building)):
            raise ValueError("dependency recovery is required before uninstall")
        if not target.exists():
            host_receipt = project / ".chaos-engine-hosts.json"
            host_controller = None
            generation_controller = load_source_controller("dependencies")
            generation_pointer = project / generation_controller.POINTER_NAME
            generation_removing = project / generation_controller.POINTER_REMOVING_NAME
            has_runtime_state = any(
                path.exists() or is_link_or_reparse(path)
                for path in (runtime, removing, generation_pointer, generation_removing)
            )
            if host_receipt.exists() or is_link_or_reparse(host_receipt):
                host_controller = load_source_controller("hosts")
                receipt, _ = host_controller.read_receipt(project)
                if receipt["phase"] == "installed" and not has_runtime_state:
                    host_controller.prepare_uninstall(project)
                elif receipt["phase"] != "removing":
                    raise ValueError("host removal is not prepared for absent-core recovery")
            if generation_pointer.exists() or is_link_or_reparse(generation_pointer):
                raise ValueError("dependency generation removal is not prepared")
            if generation_removing.exists() or is_link_or_reparse(generation_removing):
                generation_controller.finalize_generation_remove(project)
            with dependency_runtime_lock(runtime):
                if removing.exists():
                    finalize_dependency_tombstone(removing)
                if runtime.exists():
                    finalize_dependency_tombstone(runtime)
            if host_controller is not None:
                host_controller.assert_host_removal_images(project)
            if receipt_shim is not None:
                unwire_receipt_shims(project, receipt_shim)
            if host_controller is not None:
                host_controller.finalize_uninstall(project, images_confirmed=True)
            try:
                from runtime import setup_optimizer as _so

                _so.heal_orphaned_project_hooks(project)
            except Exception:
                pass
            if callable(remove_kmw):
                try:
                    remove_kmw(project)
                except (OSError, RuntimeError, ValueError, TypeError) as exc:
                    sys.stderr.write(f"warning: kmw cleanup skipped: {exc}\n")
            uninstall(project, _locked=True)
            return
        preserve_owned_edits(project)
        # Controller drift raises here, before those modules are imported.
        allow_edits = content_edits_allow_uninstall(project)
        if not allow_edits:
            verify_install(target)
        else:
            installed_payload(target)
        controller = load_dependency_controller(target)
        host_controller = load_installed_controller(target, "hosts")
        specification = controller.load_specification(target / "dependencies.json")
        generation_pointer = project / controller.POINTER_NAME
        generation_removing = project / controller.POINTER_REMOVING_NAME
        if generation_removing.exists() or is_link_or_reparse(generation_removing):
            raise ValueError("dependency generation removal recovery is required")
        generation_mode = generation_pointer.exists() or is_link_or_reparse(generation_pointer)
        if generation_mode and (runtime.exists() or is_link_or_reparse(runtime)):
            raise ValueError("mixed dependency runtime ownership requires recovery")
        preflight_uninstall(project, allow_content_edits=allow_edits)
        manifest = _manifest_for_removal(target, allow_content_edits=allow_edits)
        commit = str(manifest["source"]["commit"])
        prepared = False
        generation_prepared = False
        host_prepared = False
        host_receipt_path = project / getattr(
            host_controller, "RECEIPT_NAME", ".chaos-engine-hosts.json"
        )
        host_receipt_present = host_receipt_path.exists() or is_link_or_reparse(
            host_receipt_path
        )
        try:
            if host_receipt_present:
                host_controller.prepare_uninstall(project)
                host_prepared = True
            # else: wiped-runtime quarantine already removed host state
            if generation_mode:
                controller.prepare_generation_remove(
                    project,
                    expected_specification_sha256=controller.specification_digest(
                        specification
                    ),
                    expected_core_sha256=file_sha256(target / MANIFEST_NAME),
                )
                generation_prepared = True
            elif runtime.exists() or is_link_or_reparse(runtime):
                controller.prepare_remove(runtime, specification)
                prepared = True
            uninstall(
                project,
                expected_commit=commit,
                _locked=True,
                allow_content_edits=allow_edits,
                restore_project_bytes=False,
            )
        except BaseException as error:
            if isinstance(error, (KeyboardInterrupt, SystemExit)):
                raise
            compensation_errors: list[BaseException] = []
            if generation_prepared:
                try:
                    controller.cancel_generation_remove(project)
                except BaseException as cleanup_error:
                    compensation_errors.append(cleanup_error)
            if prepared:
                try:
                    controller.cancel_remove(runtime)
                except BaseException as cleanup_error:
                    compensation_errors.append(cleanup_error)
            if host_prepared:
                try:
                    host_controller.cancel_uninstall(project)
                except BaseException as cleanup_error:
                    compensation_errors.append(cleanup_error)
            if compensation_errors:
                if len(compensation_errors) == 1:
                    raise compensation_errors[0] from error
                details = "; ".join(str(item) for item in compensation_errors)
                raise RuntimeError(f"ChaosEngine uninstall compensation failures: {details}") from error
            raise
        if prepared or removing.exists():
            controller.finalize_remove(runtime, specification)
        if generation_prepared:
            controller.finalize_generation_remove(project)
        if host_prepared:
            host_controller.assert_host_removal_images(project)
        if receipt_shim is not None:
            unwire_receipt_shims(project, receipt_shim)
        if host_prepared:
            host_controller.finalize_uninstall(project, images_confirmed=True)
        # A second install records the host receipt as changed. Restoring those
        # bytes before finalize rewrites phase "removing" and host removal raises.
        _restore_pre_install_bytes(project)
        if consumer is not None:
            # #6237: remove only our marked info/exclude block.
            consumer.remove_exclude(project)
        if callable(remove_kmw):
            try:
                remove_kmw(project)
            except (OSError, RuntimeError, ValueError, TypeError) as exc:
                sys.stderr.write(f"warning: kmw cleanup skipped: {exc}\n")
        if user_overlay is not None:
            user_overlay.remove_pointer(project)
        _uninstall_store_schedule(project)


def finalize_dependency_tombstone(removing: Path) -> None:
    if is_link_or_reparse(removing):
        raise ValueError("dependency removal path is a link or reparse point")
    if not any(removing.iterdir()):
        removing.rmdir()
        return
    entries = dependency_tombstone_entries(removing)
    for path in entries:
        if is_link_or_reparse(path) and not path.is_symlink():
            raise ValueError("dependency removal contains an unsupported reparse point")
    receipt_path = removing / "receipt.json"
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    integrity = receipt.pop("receiptIntegritySha256", None)
    encoded = json.dumps(receipt, sort_keys=True, separators=(",", ":")).encode()
    if integrity != hashlib.sha256(encoded).hexdigest():
        raise ValueError("dependency removal receipt integrity drift detected")
    ownership = receipt.get("ownership")
    files = ownership.get("files") if isinstance(ownership, dict) else None
    directories = ownership.get("directories") if isinstance(ownership, dict) else None
    links = ownership.get("links", []) if isinstance(ownership, dict) else None
    if (
        not isinstance(files, dict)
        or not isinstance(directories, list)
        or not isinstance(links, list)
        or not all(
            isinstance(link, dict)
            and set(link) == {"path", "target"}
            and isinstance(link["path"], str)
            and isinstance(link["target"], str)
            for link in links
        )
    ):
        raise ValueError("dependency removal ownership record is invalid")
    expected_links = {link["path"]: link["target"] for link in links}
    present_links = {
        path.relative_to(removing).as_posix(): os.readlink(path)
        for path in entries
        if path.is_symlink()
    }
    if not set(present_links) <= set(expected_links) or any(
        expected_links[path] != target for path, target in present_links.items()
    ):
        raise ValueError("dependency removal link ownership drift detected")
    present_files = {
        path.relative_to(removing).as_posix()
        for path in entries
        if not is_link_or_reparse(path) and path.is_file() and path != receipt_path
    }
    if not present_files <= set(files):
        raise ValueError("dependency removal contains an unowned file")
    for relative in sorted(present_files):
        path = removing / relative
        if file_sha256(path) != files[relative]:
            raise ValueError("dependency removal ownership drift detected")
        path.unlink()
    for relative in sorted(present_links):
        (removing / relative).unlink()
    present_directories = {
        path.relative_to(removing).as_posix()
        for path in entries
        if not is_link_or_reparse(path) and path.is_dir()
    }
    if not present_directories <= set(directories):
        raise ValueError("dependency removal directory ownership drift detected")
    for directory in sorted(
        (
            path
            for path in entries
            if not is_link_or_reparse(path) and path.is_dir()
        ),
        key=lambda path: len(path.parts),
        reverse=True,
    ):
        directory.rmdir()
    receipt_path.unlink()
    removing.rmdir()


def stage_project_packs(project: Path, source: Path) -> None:
    """
    Copy project `ce-pack` and `ce-addons` trees beside a chaos-engine snapshot.

    Repair and local reinstall copy only the core tree. Without the sibling
    pack, reidentification cannot see the distribution the host skill pointer
    already selected.
    """
    parent = Path(source).resolve().parent
    project = Path(project).resolve()
    for kind in ("ce-pack", "ce-addons"):
        for path in sorted(project.glob(f"*/{kind}")):
            if is_link_or_reparse(path) or not path.is_dir():
                continue
            destination = parent / path.parent.name / kind
            if destination.exists() or is_link_or_reparse(destination):
                continue
            if path.resolve() == destination.resolve():
                continue
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(path, destination, ignore=shutil.ignore_patterns("__pycache__"))


def _overlay_match_module():
    spec = importlib.util.spec_from_file_location(
        "ce_overlay_match_repair", runtime_module(checkout_root(), "overlay_match.py")
    )
    if spec is None or spec.loader is None:
        raise ValueError("overlay_match.py is missing next to install.py")
    module = importlib.util.module_from_spec(spec)
    _prev = sys.modules.get(spec.name)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        if _prev is None:
            sys.modules.pop(spec.name, None)
        else:
            sys.modules[spec.name] = _prev
        raise
    return module


def _repair_policy_overlay(project: Path, runner) -> dict[str, object]:
    """Heal doctor's policy-overlay drift: reinstall from a snapshot of the checkout's source.

    Runs outside the project lock because the reinstall takes that lock itself.
    """
    import shutil as _shutil
    import subprocess
    import tempfile

    match = _overlay_match_module()
    source, overlay = project / "chaos-engine", project / INSTALL_DIRECTORY
    if not overlay.is_dir():
        raise ValueError("ChaosEngine core is missing; rerun the install one-liner before repair")
    if not match.is_repository_checkout(project):
        # The directory is a forwarding shim, not a tree we can reinstall from.
        removed = (
            remove_nested_install_artifacts(overlay) if match.nested_overlay_drift(overlay) else []
        )
        action = "removed-nested-overlay" if removed else "not-a-repository-checkout"
        return {
            "status": "repaired",
            "component": "policy-overlay",
            "action": action,
            "removed": removed,
        }
    if not (source / "install.py").is_file():
        raise ValueError(
            "policy-overlay drift outside a repository checkout: rerun the ChaosEngine install one-liner"
        )
    mismatches = match.policy_hash_mismatches(source, overlay)
    if (
        mismatches
        and not match.nested_overlay_drift(overlay)
        and match.published_commit_ahead_of_checkout(project, mismatches)
    ):
        return {
            "status": "repaired",
            "component": "policy-overlay",
            "action": "kept-published-commit",
            "mismatches": mismatches,
        }
    if not mismatches:
        removed = remove_nested_install_artifacts(overlay) if match.nested_overlay_drift(overlay) else []
        action = "removed-nested-overlay" if removed else "verified"
        return {"status": "repaired", "component": "policy-overlay", "action": action, "removed": removed}
    refusal = linked_worktree_refusal(project)
    if refusal:
        # #7229: install refuses linked worktrees; give its exact fix instead of "reinstall failed".
        raise ValueError("policy-overlay drift in a " + refusal)
    commit = subprocess.run(  # nosec B603 B607 - fixed git argv, no shell.
        ["git", "-C", str(project), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
        stdin=subprocess.DEVNULL,
        timeout=15,
    ).stdout.strip()
    snapshot = Path(tempfile.mkdtemp(prefix="chaos-engine-repair-")) / "chaos-engine"
    _shutil.copytree(source, snapshot, ignore=_shutil.ignore_patterns("__pycache__"))
    stage_project_packs(project, snapshot)
    installed_id = None
    try:
        manifest = json.loads((overlay / MANIFEST_NAME).read_text(encoding="utf-8"))
        distribution = manifest.get("distribution") if isinstance(manifest, dict) else None
        if isinstance(distribution, dict):
            installed_id = distribution.get("id")
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, TypeError):
        installed_id = None
    # Reidentify against the staged pack. A recorded id must not force the other distribution.
    rematerialize = resolve_rematerialize_distribution(installed_id, snapshot, project)
    argv = [sys.executable, str(snapshot / "install.py"), "install", "--project", str(project),
            "--source", str(snapshot), "--commit", commit, "--distribution", rematerialize, "--no-input"]
    if runner is subprocess.run:
        completed = runner(argv, cwd=project, check=False, stdin=subprocess.DEVNULL, timeout=600)
    else:
        completed = runner(argv, cwd=project, check=False)
    if getattr(completed, "returncode", 1) != 0:
        raise ValueError("policy-overlay reinstall failed: " + " ".join(argv[1:3]))
    left = match.policy_hash_mismatches(source, overlay)
    if left:
        raise ValueError("policy-overlay still drifts after reinstall: " + ", ".join(left[:5]))
    return {"status": "repaired", "component": "policy-overlay",
            "action": "reinstalled-from-local-source", "healed": mismatches}


def _is_app_control_block(error: BaseException) -> bool:
    """True when Windows Smart App Control / WDAC blocked the tool probe."""
    if getattr(error, "code", None) == "CE-OS-APP-CONTROL-BLOCKED":
        return True
    components = getattr(error, "components", None)
    if isinstance(components, dict) and any(
        isinstance(item, dict) and item.get("classification") == "code-integrity-blocked"
        for item in components.values()
    ):
        return True
    detail = str(error).casefold()
    return any(
        marker in detail
        for marker in (
            "application control policy has blocked",
            "os error 4551",
            "os error 1260",
            "error_system_integrity_policy_violation",
            "error_access_disabled_by_policy",
            "failed to spawn python child process",
        )
    )


def _store_runtime_is_healthy(
    project: Path,
    name: str,
    controller: object,
    specification: dict[str, object],
    account_receipt: Path,
) -> bool:
    """True when the existing account receipt or local dependency runtime already has a runnable store CLI (#737)."""
    if account_receipt.is_file() and not is_link_or_reparse(account_receipt):
        reader = getattr(controller, "read_account_receipt", None)
        if not callable(reader):
            return False
        try:
            receipt = reader(project)
        except (OSError, RuntimeError, ValueError):
            return False
        if not isinstance(receipt, dict):
            return False
        components = receipt.get("components")
        comp = components.get(name) if isinstance(components, dict) else None
        if not isinstance(comp, dict) or comp.get("healthy") is not True:
            return False
        commands = receipt.get("commands")
        cmd = commands.get(name) if isinstance(commands, dict) else None
        if isinstance(cmd, str) and cmd.strip():
            return Path(cmd).is_file() or shutil.which(cmd) is not None
        return shutil.which(name) is not None
    runtime = project / ".chaos-engine-runtime"
    if not runtime.is_dir() or is_link_or_reparse(runtime):
        return False
    for suffix in (".removing", ".backup", ".building"):
        if (project / f".chaos-engine-runtime{suffix}").exists():
            return False
    read_fn = getattr(controller, "read_receipt", None)
    state_fn = getattr(controller, "runtime_ownership_state", None)
    if not callable(read_fn) or not callable(state_fn):
        return False
    try:
        current = read_fn(runtime)
        if state_fn(runtime, current, specification) != "healthy":
            return False
    except (OSError, RuntimeError, ValueError):
        return False
    exe_names = (f"{name}.exe", f"{name}.cmd", name) if os.name == "nt" else (name,)
    for sub in ("bin", "Scripts", "tools/bin"):
        if any((runtime / sub / exe).is_file() for exe in exe_names):
            return True
    commands = current.get("commands") if isinstance(current, dict) else None
    cmd = commands.get(name) if isinstance(commands, dict) else None
    if isinstance(cmd, str) and cmd.strip():
        return Path(cmd).is_file()
    return False

def _fast_store_refresh_succeeded(project: Path, name: str, refreshed: str) -> bool:
    if refreshed.startswith("skipped:") or refreshed.startswith("failed"):
        return False
    if name == "graphify" and refreshed != "skipped-test":
        try:
            row = _load_stores_module()["graphify_doctor_row"](project)
            if isinstance(row, dict) and row.get("status") == "degraded":
                return False
        except (KeyError, OSError, RuntimeError, ValueError):
            return False
    return True

def _align_mempalace_repair_payload(
    project: Path, target: Path, host_controller: object, payload: dict[str, object]
) -> None:
    if not _central_palace_active(project):
        try:
            host_controller.initialize_mempalace_runtime(project)
        except ValueError as error:
            payload["palaceError"] = str(error)
    payload["palace"] = str(
        host_controller.mempalace_runtime_status(project).get("status") or "unknown"
    )
    if hasattr(host_controller, "ensure_owned_mempalace_excludes"):
        payload["ownedExcludesMerged"] = bool(
            host_controller.ensure_owned_mempalace_excludes(project)
        )
    else:
        controller = load_dependency_controller(target)
        merge = getattr(controller, "apply_owned_mempalace_excludes", None)
        payload["ownedExcludesMerged"] = bool(merge(project)) if callable(merge) else False
    try:
        config_result = _load_stores_module()["ensure_mempalace_project_config"](project)
    except (KeyError, OSError, RuntimeError, ValueError) as error:
        payload["status"] = "skipped"
        payload["reason"] = f"config-write-failed: {type(error).__name__}"
    else:
        if config_result.get("status") == "skipped":
            payload["status"] = "skipped"
            payload["reason"] = config_result.get("reason") or "config-skipped"
        elif config_result.get("status") == "aligned":
            payload["configWritten"] = bool(config_result.get("wrote"))
            payload["configEmbeddingModel"] = config_result.get("embeddingModel")
            payload["configStatus"] = "aligned"
        else:
            payload["status"] = "skipped"
            payload["reason"] = str(config_result.get("reason") or "config-write-failed")

def _repair_dependency_component(
    project: Path,
    name: str,
    target: Path,
    host_controller: object,
    runner: object,
    repair_core_commit: str,
    repair_capability: str | None,
    account_commands: dict[str, str] | None,
) -> dict[str, object]:
    """Repair memory, mempalace, graphify, and tools, or reject an unknown component."""
    import subprocess

    if name == "retrieval-config":
        # #7465: merge missing owned MemPalace excludes without clobbering user entries.
        if hasattr(host_controller, "ensure_owned_mempalace_excludes"):
            merged = bool(host_controller.ensure_owned_mempalace_excludes(project))
        else:
            controller = load_dependency_controller(target)
            merged = bool(controller.apply_owned_mempalace_excludes(project)) if hasattr(
                controller, "apply_owned_mempalace_excludes"
            ) else False
        return {
            "status": "repaired",
            "component": name,
            "action": "merge-owned-excludes" if merged else "already-complete",
            "merged": merged,
        }
    if name == "memory" and hasattr(host_controller, "migrate_legacy_memory_store"):
        migrated = host_controller.migrate_legacy_memory_store(project)
        if isinstance(migrated, dict) and migrated.get("status") == "migrated":
            return {
                "status": "repaired",
                "component": name,
                "action": "migrate-legacy-objects",
                "objects": migrated.get("objects"),
            }
    if name in {"memory", "mempalace", "graphify", "tools"}:
        if name in {"mempalace", "graphify"} and is_husk_git(project):
            return {
                "status": "blocked",
                "component": name,
                "blockedBy": "git-husk",
                "fixNext": _husk_recovery_advice(project),
            }
        controller = load_dependency_controller(target)
        specification = controller.load_specification(target / "dependencies.json")
        account_receipt = project / ".chaos-engine-dependencies.json"
        if name in {"mempalace", "graphify"} and _store_runtime_is_healthy(
            project, name, controller, specification, account_receipt
        ):
            fast_payload: dict[str, object] = {
                "status": "repaired",
                "component": name,
                "action": "store-refresh",
            }
            if name == "mempalace":
                _align_mempalace_repair_payload(project, target, host_controller, fast_payload)
            if fast_payload.get("status") == "repaired":
                refreshed = _refresh_shared_store(project, name)
                fast_payload["storeRefresh"] = refreshed
                if _fast_store_refresh_succeeded(project, name, refreshed):
                    _install_store_schedule(project)
                    return fast_payload
        if account_receipt.is_file() and hasattr(controller, "install_account_dependencies"):
            repair_kwargs: dict[str, object] = {"runner": runner}
            bundle = read_bundle_options(project)
            disabled = tuple(
                part for part in ("graphify", "mempalace") if not bundle.get(part, True)
            )
            try:
                if (
                    disabled
                    and "disabled_components"
                    in inspect.signature(controller.install_account_dependencies).parameters
                ):
                    repair_kwargs["disabled_components"] = disabled
            except (TypeError, ValueError):
                pass
            try:
                controller.install_account_dependencies(project, specification, **repair_kwargs)
            except BaseException as error:
                if not _is_app_control_block(error):
                    raise
                fix_next = getattr(
                    controller,
                    "APP_CONTROL_FIX_NEXT",
                    "install signed python.org CPython 3.14 and set "
                    "UV_PYTHON_PREFERENCE=only-system, then rerun the install one-liner",
                )
                return {
                    "status": "blocked",
                    "component": name,
                    "code": "CE-OS-APP-CONTROL-BLOCKED",
                    "blockedBy": "code-integrity",
                    "fixNext": fix_next,
                    "stopped": True,
                }
            payload: dict[str, object] = {
                "status": "repaired",
                "component": name,
                "action": "account-reinstall",
            }
        else:
            runtime = project / ".chaos-engine-runtime"
            repair = getattr(controller, "repair", None)
            if not callable(repair):
                raise ValueError("dependency repair is unavailable in this distribution")
            plan_runner = runner
            if plan_runner is None or plan_runner is subprocess.run:
                plan_runner = controller.run_command
            receipt = repair(runtime, specification, runner=plan_runner, force=True)
            payload = {
                "status": "repaired",
                "component": name,
                "action": "runtime-repair",
                "receiptStatus": receipt.get("status") if isinstance(receipt, dict) else None,
            }
        if name == "tools":
            heal = getattr(host_controller, "ensure_managed_temurin_jdk", None)
            if callable(heal):
                produced = heal(specification)
                payload["temurin"] = str(produced) if produced else "absent"
                payload["fixNext"] = getattr(
                    host_controller, "TEMURIN_REPAIR_HINT", "repair --component tools"
                )
        if name == "mempalace":
            _align_mempalace_repair_payload(project, target, host_controller, payload)
        if name in {"mempalace", "graphify"}:
            payload["storeRefresh"] = _refresh_shared_store(project, name)
            _install_store_schedule(project)
        return payload
    raise ValueError(f"repair not implemented for component: {name}")


def _ethics_text_pins() -> dict[str, str]:
    """ETHICS_TEXT_SHA256 from the sibling token_economy module. No second table."""
    path = runtime_module(checkout_root(), "token_economy.py")
    spec = importlib.util.spec_from_file_location("_ce_ethics_text_pins", path)
    if spec is None or spec.loader is None:
        raise ValueError("ethics text hash mismatch: token_economy.py")
    module = importlib.util.module_from_spec(spec)
    _prev = sys.modules.get(spec.name)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        if _prev is None:
            sys.modules.pop(spec.name, None)
        else:
            sys.modules[spec.name] = _prev
        raise
    pins = getattr(module, "ETHICS_TEXT_SHA256", None)
    if not isinstance(pins, dict) or not pins:
        raise ValueError("ethics text hash mismatch: token_economy.py")
    typed: dict[str, str] = {}
    for relative, digest in pins.items():
        if not isinstance(relative, str) or not isinstance(digest, str) or not relative:
            raise ValueError("ethics text hash mismatch: token_economy.py")
        typed[relative] = digest
    return typed


def restore_pinned_ethics_texts(project: Path, target: Path) -> list[str]:
    """Copy pinned ethics texts from the package tree onto the overlay.

    The package is ``project/chaos-engine`` when that tree is present and is
    not the overlay itself. A missing package file is skipped. Links are not
    followed. Every present source is hashed against the pin before any write.
    """
    package = project / "chaos-engine"
    try:
        if not package.is_dir() or package.resolve() == target.resolve():
            return []
    except OSError:
        return []
    pending: list[tuple[str, bytes]] = []
    mismatched: list[str] = []
    for relative, digest in _ethics_text_pins().items():
        source = package / relative
        if is_link_or_reparse(source) or not source.is_file():
            continue
        try:
            source_bytes = source.read_bytes()
        except OSError:
            continue
        if hashlib.sha256(source_bytes).hexdigest() != digest:
            mismatched.append(relative)
            continue
        pending.append((relative, source_bytes))
    if mismatched:
        raise ValueError("ethics text hash mismatch: " + ", ".join(mismatched))
    restored: list[str] = []
    for relative, source_bytes in pending:
        destination = target / relative
        if is_link_or_reparse(destination):
            continue
        try:
            current = destination.read_bytes() if destination.is_file() else None
        except OSError:
            continue
        if current == source_bytes:
            continue
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary = destination.with_name(f"{destination.name}.restore-{os.getpid()}")
        try:
            temporary.write_bytes(source_bytes)
            os.replace(temporary, destination)
        finally:
            if temporary.exists():
                temporary.unlink()
        restored.append(relative)
    return restored


def _repair_core_component(project: Path, target: Path, name: str) -> dict[str, object]:
    """Verify core after putting pinned ethics texts back from the package."""
    if not target.exists():
        raise ValueError(
            "core is missing; rerun the ChaosEngine install one-liner "
            "(repair --component core cannot recreate an absent tree)"
        )
    restored = restore_pinned_ethics_texts(project, target)
    removed = remove_nested_install_artifacts(target)
    verify_install(target)
    if removed:
        payload: dict[str, object] = {
            "status": "repaired",
            "component": name,
            "action": "removed-nested-overlay",
            "removed": removed,
        }
        if restored:
            payload["restored"] = restored
        return payload
    if restored:
        return {
            "status": "repaired",
            "component": name,
            "action": "restored-ethics-texts",
            "restored": restored,
        }
    return {"status": "repaired", "component": name, "action": "verified"}


def repair_component(  # noqa: MC0001 - component switch keeps one operator entrypoint.
    project: Path,
    component: str,
    *,
    runner=None,
) -> dict[str, object]:
    """Zero-LLM targeted repair for one capability component (no full wipe)."""
    import subprocess

    project = project.resolve()
    name = str(component).strip().casefold()
    if name not in REPAIRABLE_COMPONENTS:
        raise ValueError(
            "unsupported repair component: "
            + name
            + "; choose one of "
            + ", ".join(sorted(REPAIRABLE_COMPONENTS))
        )
    runner = runner or subprocess.run
    with project_lock(project):
        _recover_transaction(project)
        target = project / INSTALL_DIRECTORY
        if name == "core":
            return _repair_core_component(project, target, name)
        if not target.exists():
            raise ValueError(
                "ChaosEngine core is missing; rerun the install one-liner before repair"
            )
        manifest = verify_install(target)
        host_controller = load_installed_controller(target, "hosts")
        repair_core_commit = str(manifest["source"]["commit"])  # type: ignore[index]
        repair_capability = manifest.get("capabilityPolicySha256")
        if not isinstance(repair_capability, str):
            repair_capability = None
        account_commands = None
        account_receipt = project / ".chaos-engine-dependencies.json"
        if account_receipt.is_file() and not is_link_or_reparse(account_receipt):
            try:
                account_payload = json.loads(account_receipt.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                account_payload = None
            if isinstance(account_payload, dict) and isinstance(
                account_payload.get("commands"), dict
            ):
                account_commands = {
                    str(key): str(value)
                    for key, value in account_payload["commands"].items()
                    if isinstance(key, str) and isinstance(value, str)
                }
        # Clear stale account journals that block bind when hosts receipt is gone (#5636).
        recover_account_rollback_journal(project)
        if name == "maven-tools-mcp":
            host_receipt = project / ".chaos-engine-hosts.json"

            def rebind() -> None:
                if not host_receipt.exists() and not is_link_or_reparse(host_receipt):
                    return
                quarantine_orphaned_host_receipt(project)
                host_controller.install(
                    project,
                    core_commit=repair_core_commit,
                    capability_policy_digest=repair_capability,
                    account_commands=account_commands,
                )

            return repair_maven_tools(
                project, target, host_controller, runner=runner, rebind=rebind
            )
        if name == "plugins":
            # Republish marketplace/plugins via host install preflight path, then
            # activate detected clients — no full dependency wipe.
            quarantine_orphaned_host_receipt(project)
            host_controller.install(
                project,
                core_commit=repair_core_commit,
                capability_policy_digest=repair_capability,
                account_commands=account_commands,
            )
            activation = host_controller.activate_detected_plugins(project, runner=runner)
            clients = activation.get("clients", {}) if isinstance(activation, dict) else {}
            return {
                "status": "repaired",
                "component": name,
                "action": "republish-activate",
                "clients": {
                    str(k): (v.get("status") if isinstance(v, dict) else v)
                    for k, v in (clients.items() if isinstance(clients, dict) else [])
                },
            }
        if name == "hosts":
            # #5633: quarantine drifted receipt/anchors before rebind when deps+core
            # are healthy so repair is not fail-closed on upgrade adapter drift.
            quarantine_orphaned_host_receipt(project)
            host_controller.install(
                project,
                core_commit=repair_core_commit,
                capability_policy_digest=repair_capability,
                account_commands=account_commands,
            )
            targets = read_completion_targets(project)
            shims = wire_selected_receipt_shims(project, targets) if targets else wire_receipt_shims(project)
            return {"status": "repaired", "component": name, "action": "rebind", "receiptShims": shims}
        if name in {"hooks", "skills", "roles", "mcps"}:
            quarantine_orphaned_host_receipt(project)
            host_controller.install(
                project,
                core_commit=repair_core_commit,
                capability_policy_digest=repair_capability,
                account_commands=account_commands,
            )
            payload = {"status": "repaired", "component": name, "action": "rebind"}
            if name == "hooks":
                targets = read_completion_targets(project)
                payload["receiptShims"] = (
                    wire_selected_receipt_shims(project, targets) if targets else wire_receipt_shims(project)
                )
            return payload
        return _repair_dependency_component(
            project,
            name,
            target,
            host_controller,
            runner,
            repair_core_commit,
            repair_capability,
            account_commands,
        )


_repair_component_locked = repair_component
