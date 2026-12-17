_DEFERRED_HEALTHY_STATUSES = frozenset({"healthy", "compatible-legacy", "sync-advisory"})


def _unhealthy_deferred_components(
    components: dict[str, object], cli_prefix: str
) -> list[tuple[str, str, str]]:
    """Return [(name, status, fix_next)] for unhealthy components only (#477-B)."""
    rows: list[tuple[str, str, str]] = []
    for name in sorted(str(k) for k in components):
        item = components[name]
        if not isinstance(item, dict):
            continue
        status = str(item.get("status") or "unknown")
        impact = str(item.get("taskImpact") or "required")
        if status in _DEFERRED_HEALTHY_STATUSES:
            continue
        if status == "absent" and (impact == "optional" or item.get("intentionalSkip") is True):
            continue
        fix = item.get("fixNext")
        fix_text = (
            str(fix).strip()
            if isinstance(fix, str) and fix.strip()
            else f"Run `{cli_prefix} repair --project . --component {name}`, then `{cli_prefix} doctor --project .`."
        )
        rows.append((name, status, fix_text))
    return rows


def emit_upgrade_deferred(
    reporter: InstallReporter,
    report: dict[str, object],
    error: BaseException,
    *,
    project: Path | None = None,
) -> None:
    commit = report.get("commit") if isinstance(report.get("commit"), str) else None
    status = report.get("status") if isinstance(report.get("status"), str) else "unknown"
    components = report.get("components") if isinstance(report.get("components"), dict) else {}
    is_network = _is_network_download_error(error)
    http_status = upstream_http_status(error)
    cause = redact(one_line_cause(error), root=project)
    header = "CE-UPGRADE-DEFERRED" if is_network else "CE-UPGRADE-FAILED"
    if is_network:
        reason = (
            f"GitHub returned HTTP {http_status} ({cause})"
            if http_status is not None
            else f"the upgrade could not be downloaded: {cause}"
        )
        action_suffix = " Rerun the installer later."
    else:
        reason = f"the upgrade failed before install: {cause}"
        action_suffix = ""
    subject = f"ChaosEngine {commit}" if commit else "ChaosEngine"
    if status == "healthy" and commit:
        state = f"Your installed {subject} is unchanged and working."
    else:
        state = f"Your installed {subject} is unchanged."
    cli_prefix = (
        installer_cli_prefix(project)
        if project is not None
        else None
    ) or ("py -3 .chaos-engine/install.py" if os.name == "nt" else "python3 .chaos-engine/install.py")
    lines = [
        header,
        state,
        f"{reason}.{action_suffix}" if not reason.endswith(".") else f"{reason}{action_suffix}",
    ]
    if status != "healthy":
        unhealthy = _unhealthy_deferred_components(components, cli_prefix)
        unhealthy_names = ", ".join(name for name, _st, _fx in unhealthy) or "unknown"
        lines.append(
            f"Doctor status {status}; commit {commit or 'unknown'}; unhealthy components: {unhealthy_names}."
        )
        for name, comp_status, fix_text in unhealthy:
            lines.append(f"  - {name} ({comp_status}): fix-next: {fix_text}")
        first_target = unhealthy[0][0] if unhealthy else "hosts"
        lines.append("Next:")
        lines.append(f"  1. {cli_prefix} repair --project . --component {first_target}")
        lines.append(f"  2. {cli_prefix} doctor --project .")
    else:
        names = ", ".join(sorted(str(name) for name in components)) or "none"
        lines.append(f"Doctor status {status}; commit {commit or 'unknown'}; components {names}.")
    lines.append("")
    reporter.stream.write("\n".join(lines))
    reporter.stream.flush()
    reporter.summary_printed = True
    reporter.trace(f"upgrade deferred {header}: {cause}")


def installed_upgrade_deferred(
    project: Path, reporter: InstallReporter, error: BaseException
) -> dict[str, object]:
    report = existing_core_doctor(project)
    is_network = _is_network_download_error(error)
    emit_upgrade_deferred(reporter, report, error, project=project)
    commit = report.get("commit") if isinstance(report.get("commit"), str) else None
    components = report.get("components") if isinstance(report.get("components"), dict) else {}
    return {
        "status": "upgrade-skipped" if is_network else "upgrade-failed",
        "error": "CE-UPGRADE-DEFERRED" if is_network else "CE-UPGRADE-FAILED",
        "cause": redact(one_line_cause(error), root=project),
        "commit": commit,
        "components": components,
        "doctor": report,
        "root": ".chaos-engine",
    }


def _open_install_terminal(interactive: bool, terminal_factory):
    try:
        terminal_context = terminal_factory() if interactive else None
        if terminal_context is not None:
            return terminal_context, terminal_context.__enter__()
        return None, None
    except OSError as error:
        raise RuntimeError("interactive mode requires a usable controlling terminal") from error


def _install_operations(skip_tools: bool, with_maven_tools: bool, *, user_scope: bool = False) -> list[str]:
    if user_scope:
        operations = [
            "Check project",
            "Resolve source",
            "Download source",
            "Plan changes",
            "Back up",
            "Install core",
        ]
        if not skip_tools:
            operations.append("Install tools")
        operations.extend(["Activate clients", "Verify installation"])
        if not skip_tools:
            operations.append("Optimize")
        operations.append("Clean up")
        return operations
    operations = [
        "Check project",
        "Resolve source",
        "Download source",
        "Plan changes",
        "Back up",
        "Install core",
        "Git hooks",
        "Configure agents",
    ]
    if not skip_tools:
        operations = [
            "Check project",
            "Resolve source",
            "Download source",
            "Plan changes",
            "Back up",
            "Install core",
            "Install tools",
            "Git hooks",
            "Configure agents",
            "Activate clients",
            "Verify",
            "Optimize",
            "Clean up",
        ]
    else:
        operations.append("Clean up")
    if with_maven_tools:
        anchor = "Git hooks"
        operations.insert(operations.index(anchor), "Maven tools")
    return operations


def _optimizer_module(project: Path):
    """Load setup_optimizer from the installed overlay. Ambient sys.path is not required."""
    import importlib.util

    candidates = (
        Path(project) / ".chaos-engine" / "runtime" / "setup_optimizer.py",
        Path(project) / ".chaos-engine-user" / "runtime" / "setup_optimizer.py",
    )
    path = next((item for item in candidates if item.is_file()), None)
    if path is None:
        return None
    spec = importlib.util.spec_from_file_location("ce_setup_optimizer_install", path)
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    runtime = str(path.parent)
    inserted = runtime not in sys.path
    if inserted:
        sys.path.insert(0, runtime)
    try:
        spec.loader.exec_module(module)
    finally:
        if inserted:
            try:
                sys.path.remove(runtime)
            except ValueError:
                pass
    return module


def _run_optimize_existing(
    project: Path,
    *,
    reporter=None,
    remaining=None,
    scope: str = "user",
    phase: str = "mcp",
    complete: bool = True,
    backup_dir: Path | None = None,
    post_verify: bool = True,
) -> None:
    """Post-verify debris healing and CLI MCP optimization. Never fails the install."""
    label = "Optimize"
    rem = remaining(label) if callable(remaining) else ()
    skipped = os.environ.get("CHAOS_ENGINE_NO_OPTIMIZE", "").strip() in {"1", "true", "yes"}
    if reporter is not None:
        reporter.start(label, remaining=rem)
        if skipped:
            reporter.detail = "skipped (--no-optimize)"
            if complete:
                reporter.complete(label, remaining=rem)
            return
    if skipped:
        return
    try:
        module = _optimizer_module(project)
        if module is None:
            from runtime.setup_optimizer import convert_host_mcps_to_cli, heal_upgrade_debris
        else:
            convert_host_mcps_to_cli = module.convert_host_mcps_to_cli
            heal_upgrade_debris = module.heal_upgrade_debris
        heal_upgrade_debris(Path(project), backup_dir=backup_dir, post_verify=post_verify)
        if phase == "heal":
            if reporter is not None and complete:
                reporter.complete(label, remaining=rem)
            return
        converted = convert_host_mcps_to_cli(Path(project), scope=scope, backup_dir=backup_dir)
        tools = sum(int(item.get("tool_count") or 0) for item in converted.get("converted") or [])
        if reporter is not None:
            reporter.detail = f"converted {len(converted.get('converted') or [])} MCP ({tools} tools) -> tool.py mcp"
    except Exception as error:
        if reporter is not None:
            reporter.detail = f"skipped: {error}"
    if reporter is not None and complete:
        reporter.complete(label, remaining=rem)


_AUTO_REPAIR = frozenset({
    "hosts",
    "plugins",
    "policy-overlay",
    "mempalace-config",
    "companion-caveman",
    "companion-ponytail",
    "companion-icm-architect",
    "git-hooks",
    "hooks",
    "core",
    "mcps",
    "skills",
    "roles",
    "tools",
    "maven-tools-mcp",
    "memory",
    "graphify",
    "mempalace",
    "retrieval-config",
    "mcp-bindings",
    "secret-guard",
})
_AUTO_REPAIR_COMPONENT = {
    "mempalace-config": "mempalace",
    "companion-caveman": "caveman",
    "companion-ponytail": "ponytail",
    "companion-icm-architect": "icm-architect",
    "git-hooks": "hooks",
    "retrieval-config": "mempalace",
    "retrieve-mempalace": "mempalace",
    "retrieve-graphify": "graphify",
    "mempalace-owned-excludes": "mempalace",
    "mempalace-backend": "hosts",
    "mcp-bindings": "mcps",
}


def _blocker_names(doctor: dict) -> list[str]:
    rows = doctor.get("escalatingChecks")
    names: list[str] = []
    if isinstance(rows, list):
        for row in rows:
            if isinstance(row, dict) and row.get("name"):
                names.append(str(row["name"]))
    if names:
        return names
    components = doctor.get("components")
    if isinstance(components, dict):
        for name, item in components.items():
            if isinstance(item, dict) and str(item.get("status") or "") in {
                "recovery-required", "broken", "failed", "invalid",
            }:
                names.append(str(name))
    return names


def _mapped_repair_name(installer, name: str) -> str | None:
    """Map a doctor blocker onto REPAIRABLE_COMPONENTS. None when it cannot be repaired."""
    mapped = _AUTO_REPAIR_COMPONENT.get(name)
    if mapped:
        return mapped
    mapper = getattr(installer, "doctor_check_repair_component", None)
    if callable(mapper):
        try:
            choice = mapper(name)
        except Exception:
            choice = None
        if isinstance(choice, str) and choice:
            return choice
    repairable = getattr(installer, "REPAIRABLE_COMPONENTS", None)
    if isinstance(repairable, (set, frozenset)) and name in repairable:
        return name
    if name in _AUTO_REPAIR:
        return name
    return None


def _one_shot_repair(project: Path, installer, names: list[str]) -> None:
    """One pass: heal debris first, rebind drift, repair mapped components, align mempalace."""
    _run_optimize_existing(project, phase="heal", post_verify=False)
    rebind = getattr(installer, "_rebind_contract_drift", None)
    if not callable(rebind):
        rebind = globals().get("_rebind_contract_drift")
    if callable(rebind):
        try:
            rebind(project)
        except Exception:
            pass
    repair = getattr(installer, "repair_component", None)
    if callable(repair):
        seen: set[str] = set()
        for name in names:
            target = _mapped_repair_name(installer, name)
            if not target or target in seen:
                continue
            seen.add(target)
            try:
                repair(project, target)
            except Exception:
                continue
    try:
        from runtime.stores import ensure_mempalace_project_config
    except Exception:
        ensure_mempalace_project_config = None
    if callable(ensure_mempalace_project_config):
        try:
            ensure_mempalace_project_config(Path(project))
        except Exception:
            pass


def _finish_host_completion(installer, project: Path, targets, *, already_wired: bool) -> None:
    """Keep PATH shims from a locked install. A selected set replaces that wiring."""
    if targets is None:
        clear = getattr(installer, "clear_completion_targets", None)
        if already_wired and callable(clear):
            clear(project)
        return
    if already_wired:
        unwire = getattr(installer, "unwire_receipt_shims", None)
        if callable(unwire):
            unwire(project)
    apply = getattr(installer, "apply_install_host_completion", None)
    if callable(apply):
        apply(project, targets)


def _load_shaft_pack_module(project: Path, source: Path, filename: str, mod_name: str):
    import importlib.util

    try:
        from runtime.repo_layout import packs_root
    except ImportError:
        packs_root = lambda repo: (repo / "harness" / "packs" if (repo / "harness" / "packs").is_dir() else repo / "packs")
    pack_dir = "s" + "haft"
    candidates = (
        packs_root(Path(source)) / pack_dir / filename,
        Path(source) / "packs" / pack_dir / filename,
        packs_root(checkout_root()) / pack_dir / filename,
        checkout_root() / "packs" / pack_dir / filename,
        project / ".chaos-engine" / "packs" / pack_dir / filename,
        project / ".chaos-engine" / "packs" / "engine_skills" / filename,
    )
    module_path = next((item for item in candidates if item.is_file()), None)
    if module_path is None:
        return None
    spec = importlib.util.spec_from_file_location(mod_name, module_path)
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    holder = sys.modules.get(__name__)
    if holder is None:
        holder = types.ModuleType("bootstrap")
        holder.__dict__.update({key: value for key, value in globals().items() if key != "__builtins__"})
    sys.modules["bootstrap"] = holder
    sys.modules[mod_name] = module
    spec.loader.exec_module(module)
    return module


def _load_shaft_sync_module(project: Path, source: Path):
    return _load_shaft_pack_module(project, source, "sync.py", "ce_shaft_sync")


def _load_shaft_provision_module(project: Path, source: Path):
    return _load_shaft_pack_module(project, source, "provision.py", "ce_shaft_provision")


def _prepare_shaft_addons(
    project: Path,
    source: Path,
    opener,
    *,
    requested: set[str] | None,
    removed: set[str] | None,
) -> None:
    """Version-pinned SHAFT skills. Empty projects do not touch the network."""
    module = _load_shaft_sync_module(project, source)
    if module is None:
        return
    module.prepare(
        project,
        source,
        opener,
        requested=set(requested or ()),
        removed=set(removed or ()),
    )


def _provision_shaft_agentic_tools(
    project: Path,
    source: Path,
    opener,
    *,
    skip_tools: bool,
    skip_pack_post_install: bool,
    clients: tuple[str, ...] | list[str] | None = None,
    scope: str = "project",
    requested: set[str] | None = None,
    removed: set[str] | None = None,
) -> dict | None:
    """Idempotently install/update ``shaft-cli`` & ``shaft-mcp`` in SHAFT-detected projects."""
    try:
        prov = _load_shaft_provision_module(project, source)
        if prov is not None and callable(getattr(prov, "ensure_shaft_provisioned", None)):
            res = prov.ensure_shaft_provisioned(
                project,
                trigger="installer",
                scope=scope,
                source=source,
                opener=opener,
                skip_tools=skip_tools,
                skip_pack_post_install=skip_pack_post_install,
                clients=clients,
                requested=requested,
                removed=removed,
                quiet_stdout=bool(os.environ.get("CHAOS_ENGINE_JSON") == "1"),
            )
            return res if isinstance(res, dict) else None
        module = _load_shaft_sync_module(project, source)
        fn = getattr(module, "provision_agentic_tools", None) if module is not None else None
        if callable(fn):
            fn(
                project,
                opener,
                skip_tools=skip_tools,
                skip_pack_post_install=skip_pack_post_install,
                clients=clients,
            )
    except Exception as error:  # noqa: BLE001 - optional agentic tool provisioning must not fail core install.
        print(f"warning: SHAFT agentic tools provisioning skipped ({error}).", file=sys.stderr)


def _install_args_user_scope(install_args: object | None) -> bool:
    return bool(install_args is not None and getattr(install_args, "_user_scope", False))


def _bootstrap_scope_mode(installer, install_args, project: Path, commit: str, *, source: Path | None = None) -> str | None:
    """Apply one-liner scope and mode. ``user`` means the project install is skipped."""
    if install_args is None:
        return None
    install_args.project = project
    install_args.commit = commit
    if source is not None:
        install_args.source = source
    mode = getattr(install_args, "_resolved_mode", None) or "merge"
    scope = getattr(install_args, "_resolved_scope", None) or "project"
    if mode == "replace" and scope != "user":
        replace = getattr(installer, "_instruction_replace", None)
        if not callable(replace):
            raise RuntimeError("CE_MODE_REPLACE_UNSUPPORTED")
        outcome = replace(install_args)
        if outcome == "dry-run":
            raise DryRunDone([], commit)
    if scope == "user" or getattr(install_args, "_user_scope", False):
        user_install = getattr(installer, "_install_user_scope", None)
        if not callable(user_install):
            raise RuntimeError("CE_SCOPE_USER_UNSUPPORTED")
        try:
            install_args._user_layer_result = user_install(install_args, defer_cleanup=True)
        except TypeError:
            install_args._user_layer_result = user_install(install_args)
        return "user"
    return None


def _resolve_announced_version(repository: str, branch: str | None, opener, install_args) -> None:
    """F6: a standalone one-liner announces the remote branch version.

    A checkout knows its own version from local git, and an explicit override
    wins everywhere. Only a lone ``bootstrap.py`` (no git, no override, online)
    needs this bounded pre-header lookup; any failure falls back to the
    embedded version.
    """
    if (
        _EXTERNAL_DERIVED_VERSION is not None
        or derived_version_override() is not None
        or startup_commit_version() is not None
        or os.environ.get("CHAOS_ENGINE_OFFLINE") == "1"
        or opener is not urllib.request.urlopen
        or getattr(install_args, "from_bundle", None) is not None
    ):
        return
    version = derive_remote_commit_version(repository, branch or "main", fetcher=opener)
    if version is not None:
        os.environ[_DERIVED_VERSION_ENV] = version


def _resolve_remote_install_version(repository: str, commit: str, opener) -> None:
    """F5: the downloaded commit's version wins over a local startup version."""
    if (
        _EXTERNAL_DERIVED_VERSION is not None
        or os.environ.get("CHAOS_ENGINE_OFFLINE") == "1"
        or opener is not urllib.request.urlopen
    ):
        return
    remote_version = derive_remote_commit_version(repository, commit, fetcher=opener)
    if remote_version is not None:
        os.environ[_DERIVED_VERSION_ENV] = remote_version
    elif _DERIVED_VERSION_FROM_STARTUP:
        os.environ.pop(_DERIVED_VERSION_ENV, None)


class _RefusedTargetError(ValueError):
    def __init__(self, message: str, *, fix_next: str, exit_code: int = 2) -> None:
        self.fix_next = fix_next
        self.exit_code = exit_code
        super().__init__(message)


class _SigTermAbort(KeyboardInterrupt):
    signal_exit_code = 143


def _load_install_backup_mod(source: Path | None = None):
    cands = []
    if source is not None:
        cands.extend((source / "harness" / "runtime" / "install_backup.py", source / "runtime" / "install_backup.py"))
    root = checkout_root()
    cands.extend((root / "harness" / "runtime" / "install_backup.py", root / "runtime" / "install_backup.py"))
    path = next((item for item in cands if item.is_file() and not item.is_symlink()), None)
    if path is None:
        return None
    base = str(path.parents[1])
    if base not in sys.path:
        sys.path.insert(0, base)
    spec = importlib.util.spec_from_file_location("ce_install_backup_bs", path)
    if spec is None or spec.loader is None:
        return None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["ce_install_backup_bs"] = mod
    spec.loader.exec_module(mod)
    return mod


def _requested_source_version(source: Path) -> str:
    for cand in (source / "VERSION", source / "harness" / "VERSION"):
        if cand.is_file() and not cand.is_symlink():
            try:
                return cand.read_text(encoding="utf-8").strip()
            except OSError:
                pass
    return ""


def _pre_download_check_project(project: Path, *, scope: str, allow_non_project: bool, enforce_markers: bool) -> str:
    if scope == "user" or allow_non_project:
        return ""
    resolved = Path(project).expanduser().resolve()
    home_ov = os.environ.get("CHAOS_ENGINE_USER_HOME", "").strip()
    r_home = Path(home_ov).expanduser().resolve() if home_ov else Path.home().resolve()
    sys_win = {"c:\\windows", "c:\\program files", "c:\\program files (x86)", "c:\\programdata"}
    sys_posix = {"/", "/tmp", "/private/tmp", "/usr", "/etc", "/bin", "/sbin", "/lib", "/lib64", "/opt", "/var", "/System", "/Library", "/Applications"}
    is_sys = str(resolved).rstrip("\\/").casefold() in sys_win if os.name == "nt" else str(resolved) in sys_posix
    if resolved == resolved.parent or os.path.ismount(resolved) or resolved == r_home or is_sys:
        raise _RefusedTargetError(f"{resolved} is not a project (refused root/home/system directory)", fix_next="cd into your project folder and rerun, or pass --allow-non-project")
    has_git = any((p / ".git").exists() for p in (resolved, *resolved.parents))
    markers = (".git", ".chaos-engine", ".chaos-engine-user", ".chaos-engine.toml", ".chaos-engine.local.toml", "package.json", "pyproject.toml", "pom.xml", "build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts", "go.mod", "Cargo.toml", "AGENTS.md")
    if enforce_markers and not has_git and not any((resolved / m).exists() for m in markers) and not any(list(resolved.glob(g)) for g in ("build.gradle*", "settings.gradle*", "*.csproj", "*.sln")):
        raise _RefusedTargetError(f"{resolved} is not a project (no git repo or project files)", fix_next="cd into your project folder and rerun, or pass --allow-non-project")
    git = shutil.which("git")
    if git and has_git:
        try:
            top = subprocess.run([git, "-C", str(resolved), "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=False, timeout=10)
            if top.returncode == 0 and top.stdout.strip() and Path(top.stdout.strip()).resolve() != resolved:
                return f'not at git top-level; consider cd "{Path(top.stdout.strip()).resolve()}"'
        except (OSError, subprocess.TimeoutExpired):
            pass
    return ""


def _run_install_rollback(
    project: Path,
    scratch: dict,
    error: BaseException,
    *,
    prior_install: bool = False,
    installer=None,
    commit: str = "",
    reporter: InstallReporter | None = None,
) -> None:
    if isinstance(error, InstallHealthError) and prior_install:
        error.observed_upgrade_commit = error.observed_commit
        error.observed_upgrade_components = error.observed_components
        error.observed_upgrade_component_details = error.observed_component_details
    if scratch.get("_rolled_back"):
        return
    backup = scratch.get("backup")
    backup_mod = scratch.get("backup_mod")
    has_core_backup = prior_install and (project / ".chaos-engine.backup").exists() and installer is not None
    if backup is None and not has_core_backup:
        return
    scratch["_rolled_back"] = True
    if reporter is not None:
        try:
            reporter.start("Roll back", remaining=())
        except Exception:
            pass
    if has_core_backup:
        _rollback_replaced_core(project, error, prior_install=prior_install, installer=installer, commit=commit)
    if backup is not None and backup_mod is not None:
        try:
            rb = backup_mod.restore_install_backup(backup.backup_dir)
            if reporter is not None and rb is not None:
                reporter.note_substep("Roll back", f"{rb.restored} restored, {rb.removed} removed")
        except Exception as rb_err:
            sys.stderr.write(f"Rollback warning: {rb_err} (backup kept at {backup.backup_dir})\n")
    if reporter is not None:
        try:
            reporter.complete("Roll back", remaining=())
        except Exception:
            pass


def _finish_cleanup(project: Path, scratch: dict, install_args: object | None, reporter: InstallReporter, remaining) -> None:
    rem = remaining("Clean up") if callable(remaining) else ()
    reporter.start("Clean up", remaining=rem)
    backup = scratch.get("backup")
    backup_mod = scratch.get("backup_mod")
    keep_backup = bool(getattr(install_args, "keep_backup", False) or os.environ.get("CHAOS_ENGINE_KEEP_BACKUP") == "1")
    if backup is not None and backup_mod is not None:
        removed = backup_mod.cleanup_install_backup(backup.backup_dir, keep_backup=keep_backup)
        if keep_backup:
            reporter.note_substep("Clean up", f"kept {backup.backup_dir}")
        elif removed:
            reporter.note_substep("Clean up", "backup removed")
    layer = getattr(install_args, "_user_layer_result", None) if install_args is not None else None
    if isinstance(layer, dict) and layer.get("deferred_finalize"):
        try:
            import runtime.user_layer as _ul
            from runtime.user_paths import home_dir as _home_dir
            _ul.finalize_user_layer_upgrade(
                home=_home_dir(),
                data_root=Path(layer["dataRoot"]),
                commit=str(layer["commit"]),
                previous_commit=str(layer.get("previousCommit") or ""),
            )
        except Exception:
            pass
    if project is not None and not getattr(reporter, "user_scope", False):
        clear_stale_install_failure_artifacts(project, keep_backup=keep_backup)
    reporter.complete("Clean up", remaining=rem)


def _run_core_install(
    project: Path,
    scratch: dict,
    *,
    repository: str,
    branch: str | None,
    skip_tools: bool,
    with_maven_tools: bool,
    maven_tools_mode: str,
    distribution: str | None,
    opener,
    provisioner,
    reporter: InstallReporter,
    bundle_options: dict[str, bool] | None,
    addons_requested: set[str] | None,
    addons_removed: set[str] | None,
    confirm,
    remaining,
    completion_targets: tuple[str, ...] | None = None,
    install_args: object | None = None,
    check_project: bool = False,
) -> tuple[Path, str, object]:
    confirm("Resolve source")
    reporter.start("Resolve source", remaining=remaining("Resolve source"))
    commit, resolved_branch = resolve_latest(repository, branch, opener=opener)
    _resolve_remote_install_version(repository, commit, opener)
    note_commit = getattr(reporter, "note_commit", None)
    if callable(note_commit):
        note_commit(commit)
    reporter.complete("Resolve source", remaining=remaining("Resolve source"))
    scratch["temporary"] = tempfile.TemporaryDirectory(
        prefix="chaos-engine-bootstrap-", dir=disjoint_download_parent(project)
    )
    temporary = scratch["temporary"]
    confirm("Download source")
    reporter.start("Download source", remaining=remaining("Download source"))
    source = download_source(
        repository,
        commit,
        Path(temporary.name),
        opener=opener,
        reporter=reporter,
        project=project,
    )
    root_layout = bool(getattr(download_source, "last_root_layout", False))
    user_scope = _install_args_user_scope(install_args)
    effective_user = user_scope or (install_args is not None and getattr(install_args, "_resolved_scope", None) == "user")
    resolved_scope = (
        "user"
        if effective_user
        else ("both" if (install_args is not None and (getattr(install_args, "_user_scope_also", False) or getattr(install_args, "_resolved_scope", None) == "both")) else "project")
    )
    reporter.user_scope = bool(effective_user)
    source_url = source_tree_url(repository, commit, root_layout=root_layout)
    reporter.detail = source_url
    backup_mod = _load_install_backup_mod(source)
    scratch["backup_mod"] = backup_mod
    allow_non_project = bool(getattr(install_args, "allow_non_project", False) or os.environ.get("CHAOS_ENGINE_ALLOW_NON_PROJECT") == "1")
    allow_downgrade = bool(getattr(install_args, "allow_downgrade", False) or os.environ.get("CHAOS_ENGINE_ALLOW_DOWNGRADE") == "1")
    keep_edits = not bool(getattr(install_args, "overwrite_edits", False) or os.environ.get("CHAOS_ENGINE_OVERWRITE_EDITS") == "1")
    req_ver = _requested_source_version(source)
    if backup_mod is not None and (req_ver or check_project):
        backup_mod.check_project_target(project, scope=resolved_scope, allow_non_project=allow_non_project, requested_commit=commit, requested_version=req_ver or None, allow_downgrade=allow_downgrade, enforce_markers=check_project)
    if not effective_user:
        _prepare_shaft_addons(project, source, opener, requested=addons_requested, removed=addons_removed)
    reporter.complete("Download source", remaining=remaining("Download source"))
    confirm("Plan changes")
    reporter.start("Plan changes", remaining=remaining("Plan changes"))
    dry_run_mode = os.environ.get("CHAOS_ENGINE_DRY_RUN") == "1"
    plan = None
    if backup_mod is not None:
        plan_opts = {"scope": resolved_scope, "commit": commit, "keep_edits": keep_edits, "hosts": completion_targets}
        if dry_run_mode:
            try:
                plan = backup_mod.plan_install_changes(project, source, plan_opts)
            except Exception:
                plan = None
        else:
            plan = backup_mod.plan_install_changes(project, source, plan_opts)
        if plan is not None:
            scratch["plan"] = plan
            counts = plan.summary_counts()
            reporter.note_substep("Plan changes", f"+{counts['create']} ~{counts['modify']} -{counts['delete']}")
    if dry_run_mode and effective_user:
        user_actions = [
            {"path": "user-receipt.json", "action": "create"},
            {"path": "current/launch.py", "action": "create"},
            {"path": "current/tool.py", "action": "create"},
            {"path": "bin/chaosengine-harness", "action": "create"},
        ]
        reporter.complete("Plan changes", remaining=remaining("Plan changes"))
        raise DryRunDone(user_actions, commit)
    if dry_run_mode and not effective_user:
        if getattr(download_source, "last_manifest_used", False):
            actions, reason = list(getattr(download_source, "last_actions", []) or []), None
        else:
            actions, reason = plan_dry_run_file_actions(project, source)
        if reason is not None:
            reporter.complete("Plan changes", remaining=remaining("Plan changes"))
            raise DryRunDone([], commit, missing_reason=reason)
        planned = {str(r.get("path")) for r in actions}
        for row in dry_run_host_surface_actions(project, source, completion_targets):
            if str(row.get("path")) not in planned:
                actions.append(row); planned.add(str(row.get("path")))
        if plan is not None:
            skip_surf = {rel for _h, rel, _u in _HOST_SURFACE_FILES} | {_OPENCODE_LEGACY_PLUGIN}
            for row in plan.dry_run_rows():
                rp = str(row.get("path") or "")
                if rp and rp not in planned and rp not in skip_surf and rp != ".chaos-engine" and not rp.startswith(".chaos-engine/"):
                    actions.append(row); planned.add(rp)
        reporter.complete("Plan changes", remaining=remaining("Plan changes"))
        raise DryRunDone(actions, commit)
    reporter.complete("Plan changes", remaining=remaining("Plan changes"))
    confirm("Back up")
    reporter.start("Back up", remaining=remaining("Back up"))
    if backup_mod is not None and plan is not None and os.environ.get("CHAOS_ENGINE_DRY_RUN") != "1":
        backup = backup_mod.create_install_backup(plan)
        scratch["backup"], scratch["backup_dir"] = backup, backup.backup_dir
        if install_args is not None:
            setattr(install_args, "_backup_dir", backup.backup_dir)
        reporter.note_substep("Back up", f"{backup.file_count} files")
    else:
        reporter.note_substep("Back up", "skipped")
    reporter.complete("Back up", remaining=remaining("Back up"))
    if os.environ.get("CHAOS_ENGINE_KEEP_EDITS") == "1":
        drifted = verify_named_paths(project / ".chaos-engine")
        if drifted:
            raise SyncKeepEdits(drifted)
    installer = load_installer(source)
    scratch["installer"] = installer
    scratch["commit"] = commit
    if effective_user:
        label = "Install core"
        confirm(label)
        rem = remaining(label)
        reporter.start(label, remaining=rem)
        reporter.trace(f"install core commit={commit} scope=user")
        if _bootstrap_scope_mode(installer, install_args, project, commit, source=source) != "user":
            raise RuntimeError("CE_SCOPE_USER_UNSUPPORTED")
        _prepare_shaft_addons(
            project,
            source,
            opener,
            requested=addons_requested,
            removed=addons_removed,
        )
        shaft_res = _provision_shaft_agentic_tools(
            project,
            source,
            opener,
            skip_tools=skip_tools,
            skip_pack_post_install=bool(getattr(install_args, "skip_pack_post_install", False)),
            clients=completion_targets,
            scope="user",
            requested=addons_requested,
            removed=addons_removed,
        )
        if isinstance(shaft_res, dict) and install_args is not None:
            setattr(install_args, "_shaft_provision", shaft_res)
        reporter.complete(label, remaining=rem)
        scratch["_bootstrap_user_only"] = True
        return source, commit, installer
    if _bootstrap_scope_mode(installer, install_args, project, commit, source=source) == "user":
        _provision_shaft_agentic_tools(
            project,
            source,
            opener,
            skip_tools=skip_tools,
            skip_pack_post_install=bool(getattr(install_args, "skip_pack_post_install", False)),
            clients=completion_targets,
            scope="user",
            requested=addons_requested,
            removed=addons_removed,
        )
        scratch["_bootstrap_user_only"] = True
        return source, commit, installer
    addons: tuple[str, ...] = ()
    plan = getattr(installer, "plan_install", None)
    planned = plan(project, source, addons_requested or set(), addons_removed or set()) if callable(plan) else None
    if isinstance(planned, tuple) and len(planned) == 2 and isinstance(planned[0], str):
        distribution = distribution or planned[0]
        addons = tuple(planned[1])
        if addons:
            download_addon_files(
                repository, commit, Path(temporary.name), source, addons, opener=opener, reporter=reporter
            )
    elif addons_requested or addons_removed:
        raise ValueError("this ChaosEngine revision does not support optional add-ons")
    distribution = resolve_distribution(installer, project, source, distribution)
    addon_options = {"addons": addons} if addons else {}
    if distribution == "portable":
        provenance = {"kind": "git-digest", "repositorySha256": hashlib.sha256(repository.casefold().encode()).hexdigest(), "branchSha256": hashlib.sha256(resolved_branch.encode()).hexdigest(), "commit": commit}
    else:
        provenance = {"kind": "git", "repository": repository, "branch": resolved_branch, "commit": commit}
    legacy_layout = getattr(installer, "legacy_profile_layout", None)
    legacy_packs = legacy_layout(project / ".chaos-engine") if callable(legacy_layout) else []
    pre_shaft_clients: tuple[str, ...] | None = completion_targets
    if pre_shaft_clients is None:
        sync_mod = _load_shaft_sync_module(project, source)
        detect_fn = getattr(sync_mod, "_detect_host_clients", None) if sync_mod is not None else None
        if callable(detect_fn):
            pre_shaft_clients = tuple(detect_fn(project, os.environ))
    fn = getattr(installer, "record_completion_targets" if completion_targets is not None else "clear_completion_targets", None)
    if callable(fn):
        fn(project, completion_targets) if completion_targets is not None else fn(project)
    confirm("Install core")
    reporter.start("Install core", remaining=remaining("Install core"))
    reporter.trace(f"install core commit={commit} distribution={distribution}")
    if skip_tools:
        target = installer.install(
            project, source, commit, source_record=provenance, distribution=distribution,
            **addon_options,
        )
        reporter.complete("Install core", remaining=remaining("Install core"))
        # Tool provisioning is skipped. Host adapters still bind so doctor can
        # see a receipt for the core that just installed.
        hosts_py = runtime_module(Path(target), "hosts.py")
        if hosts_py.is_file() and not hosts_py.is_symlink():
            host_controller = installer.load_installed_controller(Path(target), "hosts")
            manifest = json.loads((Path(target) / "manifest.json").read_text(encoding="utf-8"))
            digest = manifest.get("capabilityPolicySha256")
            install_kw = {"core_commit": commit, "capability_policy_digest": digest if isinstance(digest, str) else None}
            try:
                host_controller.install(project, **install_kw, keep_edits=keep_edits)
            except TypeError:
                host_controller.install(project, **install_kw)
        mark = getattr(installer, "mark_tools_skipped", None)
        if callable(mark):
            mark(target)
    else:
        confirm("Install tools")
        if with_maven_tools:
            confirm("Maven tools")
        target = installer.install_with_dependencies(project, source, commit, provisioner=provisioner, source_record=provenance, distribution=distribution, with_maven_tools=with_maven_tools, maven_tools_mode=maven_tools_mode, reporter=reporter, confirmer=confirm, bundle_options=bundle_options, **addon_options)
        _complete_dependency_steps(reporter, remaining, with_maven_tools=with_maven_tools)
    reporter.start("Git hooks", remaining=remaining("Git hooks"))
    _wire_post_install_side_effects(installer, project)
    reporter.complete("Git hooks", remaining=remaining("Git hooks"))
    reporter.start("Configure agents", remaining=remaining("Configure agents"))
    _provision_shaft_agentic_tools(
        project,
        source,
        opener,
        skip_tools=skip_tools,
        skip_pack_post_install=bool(getattr(install_args, "skip_pack_post_install", False)),
        clients=pre_shaft_clients,
        scope=resolved_scope,
        requested=addons_requested,
        removed=addons_removed,
    )
    _finish_host_completion(installer, project, completion_targets, already_wired=not skip_tools)
    reporter.complete("Configure agents", remaining=remaining("Configure agents"))
    if scratch.get("backup") is not None and backup_mod is not None:
        try:
            backup_mod.record_created_hashes(scratch["backup"].backup_dir, project)
        except OSError:
            pass
    suggest = getattr(installer, "suggest_addons", None)
    tips = suggest(project, source, addons) if callable(suggest) else []
    if tips:
        print(installer.addon_tip(tips), file=sys.stderr)
    if legacy_packs:
        # CE-10 hard cut: name the replaced profiles/<name> layout once.
        replaced = not legacy_layout(project / ".chaos-engine")
        print(installer.hard_cut_message(legacy_packs, replaced=replaced), file=sys.stderr)
    if install_args is not None and getattr(install_args, "_user_scope_also", False):
        install_args.project = project
        install_args.commit = commit
        extra = getattr(installer, "_install_user_scope", None)
        if not callable(extra):
            raise RuntimeError("CE_SCOPE_USER_UNSUPPORTED")
        try:
            install_args._user_layer_result = extra(install_args, defer_cleanup=True)
        except TypeError:
            install_args._user_layer_result = extra(install_args)
    return target, commit, installer


def _wire_post_install_side_effects(installer, project: Path) -> None:
    """Re-wire the git secret guard and store timer, as ``install.py install`` does.

    The one-liner upgrade path calls ``install_with_dependencies`` directly, so
    without this the hooks under ``.git/chaos-engine-hooks`` keep the previous
    release's ``secret_guard.py`` and doctor reports ``secret-guard: fail``.
    """
    wire = getattr(installer, "_install_store_schedule", None)
    if callable(wire):
        wire(project)


def _complete_dependency_steps(reporter: InstallReporter, remaining, *, with_maven_tools: bool) -> None:
    def _rem(name: str, alt: str | None = None) -> tuple[str, ...]:
        for cand in (name, alt):
            if not cand:
                continue
            try:
                return tuple(remaining(cand))
            except (ValueError, KeyError):
                continue
        return ()

    for prov_label in ("Install tools", "Provision dependencies"):
        if prov_label in getattr(reporter, "_in_flight", ()) or reporter.current_operation == prov_label:
            prov_rem = _rem(prov_label, "Provision dependencies" if prov_label == "Install tools" else "Install tools")
            if with_maven_tools and (
                "Maven tools" in getattr(reporter, "completed_operations", ())
                or "Install Maven Tools" in getattr(reporter, "completed_operations", ())
            ):
                prov_rem = tuple(op for op in prov_rem if op not in {"Maven tools", "Install Maven Tools"})
            reporter.complete(prov_label, remaining=prov_rem)
    if with_maven_tools:
        completed = set(getattr(reporter, "completed_operations", ()))
        if "Install Maven Tools" in getattr(reporter, "_in_flight", ()) or "Install Maven Tools" in getattr(reporter, "remaining_operations", ()):
            reporter.complete("Install Maven Tools", remaining=_rem("Install Maven Tools", "Maven tools"))
        elif "Maven tools" in getattr(reporter, "_in_flight", ()) or ("Maven tools" not in completed and "Install Maven Tools" not in completed):
            try:
                remaining("Maven tools")
                target_label = "Maven tools"
            except (ValueError, KeyError):
                target_label = "Install Maven Tools"
            reporter.complete(target_label, remaining=_rem(target_label))
    if "Install core" in getattr(reporter, "_in_flight", ()) or (
        reporter.current_operation == "Install core"
    ):
        reporter.complete("Install core", remaining=_rem("Install core"))


def _publish_heal_handoff(
    project: Path,
    *,
    repository: str,
    commit: str,
    target: Path,
    installer,
    host_controller,
    reporter: InstallReporter,
    remaining,
    confirm,
    interactive: bool,
    terminal_context,
    doctor: dict,
    health_error: BaseException,
    completion_targets: tuple[str, ...] | None = None,
    clients: dict | None = None,
) -> dict[str, object]:
    reporter.complete("Verify", remaining=remaining("Verify"))
    if clients is None:
        try:
            confirm("Activate clients")
            reporter.start("Activate clients", remaining=remaining("Activate clients"))
            clients = _activate_resolved_clients(
                installer, host_controller, project, completion_targets, confirm, interactive=interactive
            )
            reporter.complete("Activate clients", remaining=())
        except Exception:
            clients = {"clients": {}}
    prefix = installer_cli_prefix(project) or _installer_cli_text()
    fields = installer_issue_fields(
        "CE-INSTALL-FAILED",
        health_error,
        reporter,
        project,
        f"{prefix} status --project . --json",
        f"{prefix} doctor --project . --json",
    )
    issue_url = publish_installer_issue(repository, "CE-INSTALL-FAILED", fields, root=project)
    write_heal_handoff(project, fields, issue_url)
    doctor["clients"] = clients.get("clients", {})
    if terminal_context is not None:
        terminal_context.__exit__(None, None, None)
    reporter.success(
        project,
        doctor,
        doctor["clients"],
        repository=repository,
        include_heal_handoff=True,
    )
    reporter.close()
    return attach_install_receipt(
        {
            "status": "heal-handoff",
            "root": str(target),
            "commit": commit,
            "clients": clients,
            "doctor": doctor,
            "issueUrl": issue_url,
        },
        reporter,
    )


def _rollback_failed_verify(
    project: Path,
    error: BaseException,
    *,
    prior_install: bool,
    installer,
    commit: str,
    terminal_context,
) -> None:
    if isinstance(error, InstallHealthError) and prior_install:
        error.observed_upgrade_commit = error.observed_commit
        error.observed_upgrade_components = error.observed_components
        error.observed_upgrade_component_details = error.observed_component_details
    if not isinstance(error, (KeyboardInterrupt, InstallCancelled)):
        _rollback_replaced_core(project, error, prior_install=prior_install, installer=installer, commit=commit)
    if terminal_context is not None:
        terminal_context.__exit__(*sys.exc_info())
    raise


def _rollback_replaced_core(
    project: Path,
    error: BaseException,
    *,
    prior_install: bool,
    installer,
    commit: str,
) -> None:
    backup = project / ".chaos-engine.backup"
    keep_core = False
    if prior_install and backup.exists():
        probe = getattr(installer, "account_rollback_has_exact_prior_host_receipt", None)
        if callable(probe):
            try:
                keep_core = probe(project) is False
            except (OSError, ValueError):
                # A probe failure must not replace the verify error.
                keep_core = True
    if prior_install and backup.exists() and not keep_core:
        _swap_back_previous_core(project, error, installer=installer, commit=commit)


def _swap_back_previous_core(project: Path, error: BaseException, *, installer, commit: str) -> None:
    core_marker = project / ".chaos-engine" / "install.py"
    core_before = _regular_file_bytes(core_marker)
    try:
        installer.rollback(project)
    except ValueError as rollback_error:
        # A missing receipt raised before any swap keeps the new core.
        # A swap that already replaced the core must stay visible.
        core_unchanged = core_before is not None and _regular_file_bytes(core_marker) == core_before
        if not (_inexact_prior_rollback(rollback_error) and core_unchanged):
            raise
    else:
        # #6338: say which core is installed after the rollback.
        restored = installed_core_commit(project)
        if restored is not None:
            error.rolled_back_to = restored  # type: ignore[attr-defined]
            error.rolled_back_from = commit  # type: ignore[attr-defined]
            record_install_rollback(project, commit, restored)


def _activate_resolved_clients(installer, host_controller, project: Path, targets, confirm, *, interactive: bool):
    """Today's activation when unattended; selected Claude/Codex only when targets are set."""
    if targets is None:
        if interactive:
            return host_controller.activate_detected_plugins(project, confirmer=confirm)
        return host_controller.activate_detected_plugins(project)
    activate = getattr(installer, "activate_completion_targets", None)
    if not callable(activate):
        return {"clients": {}}
    return activate(
        project,
        targets,
        host_controller=host_controller,
        confirmer=confirm if interactive else None,
    )


def _write_blocker_lines(reporter, rows: list[dict], names: list[str]) -> None:
    """Print each failing component and its reason. Never a bare healthy/total count."""
    stream = reporter.stream
    if rows:
        for row in rows:
            reason = row.get("reason") or "unhealthy"
            stream.write(f"{row['name']}: {reason}\n")
    else:
        for name in names:
            stream.write(f"{name}: unhealthy\n")
    stream.flush()


def _verify_and_activate(
    project: Path,
    *,
    repository: str,
    commit: str,
    target: Path,
    installer,
    reporter: InstallReporter,
    remaining,
    confirm,
    interactive: bool,
    prior_install: bool,
    terminal_context,
    completion_targets: tuple[str, ...] | None = None,
    scope: str = "user",
    install_args: object | None = None,
    scratch: dict | None = None,
) -> dict[str, object]:
    host_controller = installer.load_installed_controller(target, "hosts")
    try:
        confirm("Activate clients")
        reporter.start("Activate clients", remaining=remaining("Activate clients"))
        clients = _activate_resolved_clients(
            installer, host_controller, project, completion_targets, confirm, interactive=interactive
        )
        reporter.complete("Activate clients", remaining=remaining("Activate clients"))
        reporter.start("Verify", remaining=remaining("Verify"))
        migrate = getattr(host_controller, "migrate_legacy_memory_store", None)
        if callable(migrate):
            migrate(project)
        doctor = verify_gate_doctor(installer, target, project)
        if _required_install_unhealthy(doctor):
            before = doctor_blocker_rows(doctor if isinstance(doctor, dict) else {})
            names = [row["name"] for row in before] or _blocker_names(doctor if isinstance(doctor, dict) else {})
            reporter.start("Self-heal failed checks", remaining=remaining("Verify"))
            _write_blocker_lines(reporter, before, names)
            _one_shot_repair(project, installer, names)
            doctor = verify_gate_doctor(installer, target, project)
            after = (
                doctor_blocker_rows(doctor)
                if _required_install_unhealthy(doctor)
                else []
            )
            still = {row["name"] for row in after}
            repaired = [name for name in names if name not in still]
            left = [row["name"] for row in after]
            reporter.stream.write(
                "Self-heal repaired: "
                + (", ".join(repaired) or "none")
                + "; remaining: "
                + (", ".join(left) or "none")
                + "\n"
            )
            reporter.stream.flush()
            reporter.complete("Self-heal failed checks", remaining=remaining("Verify"))
        if _required_install_unhealthy(doctor):
            health_error = InstallHealthError("Verify", doctor)
            if not prior_install and core_install_py(project):
                return _publish_heal_handoff(
                    project,
                    repository=repository,
                    commit=commit,
                    target=target,
                    installer=installer,
                    host_controller=host_controller,
                    reporter=reporter,
                    remaining=remaining,
                    confirm=confirm,
                    interactive=interactive,
                    terminal_context=terminal_context,
                    doctor=doctor,
                    health_error=health_error,
                    completion_targets=completion_targets,
                    clients=clients,
                )
            raise health_error
        reporter.detail = "verifying final doctor health"
        doctor = final_install_doctor(target, project, doctor)
        components = doctor.get("components") if isinstance(doctor, dict) else None
        if (
            isinstance(components, dict)
            and isinstance(components.get("mempalace-config"), dict)
            and components["mempalace-config"].get("status") == "degraded"
        ):
            reporter.detail = "repairing mempalace config"
            _one_shot_repair(project, installer, ["mempalace"])
            doctor = final_install_doctor(target, project, doctor)
            components = doctor.get("components") if isinstance(doctor, dict) else None
        if (
            isinstance(components, dict)
            and isinstance(components.get("graphify"), dict)
            and components["graphify"].get("status") in {"sync-advisory", "degraded"}
            and "not current for this worktree" not in str(components["graphify"].get("detail") or "")
        ):
            reporter.detail = "refreshing graphify index"
            _one_shot_repair(project, installer, ["graphify"])
            doctor = final_install_doctor(target, project, doctor)
        if _required_install_unhealthy(doctor):
            final_blockers = doctor_blocker_rows(doctor if isinstance(doctor, dict) else {})
            final_names = [row["name"] for row in final_blockers] or _blocker_names(
                doctor if isinstance(doctor, dict) else {}
            )
            if "graphify" in final_names:
                reporter.detail = "repairing graphify"
                _one_shot_repair(project, installer, ["graphify"])
                doctor = final_install_doctor(target, project, doctor)
            if "mempalace" in final_names or "mempalace-config" in final_names:
                reporter.detail = "repairing mempalace"
                _one_shot_repair(project, installer, ["mempalace"])
                doctor = final_install_doctor(target, project, doctor)
        if _required_install_unhealthy(doctor):
            reporter.failed_operation = "Verify"
            raise InstallHealthError("Verify", doctor)
        comp_map = doctor.get("components") if isinstance(doctor, dict) else None
        if isinstance(comp_map, dict) and comp_map:
            ok_count = sum(1 for v in comp_map.values() if isinstance(v, dict) and v.get("status") == "healthy")
            reporter.note_substep("Verify", f"doctor {ok_count}/{len(comp_map)}")
        reporter.complete("Verify", remaining=remaining("Verify"))
        _run_optimize_existing(project, reporter=reporter, remaining=remaining, scope=scope, phase="mcp", complete=True, backup_dir=(scratch or {}).get("backup_dir"), post_verify=True)
        doctor["clients"] = clients.get("clients", {})
    except BaseException as error:
        if isinstance(error, KeyboardInterrupt):
            note_keyboard_interrupt(reporter.current_operation or "install")
        elif reporter is not None:
            reporter.fail(one_line_cause(error, root=project))
        reporter.close()
        _run_install_rollback(
            project,
            scratch if scratch is not None else {},
            error,
            prior_install=prior_install,
            installer=(scratch or {}).get("installer") or installer,
            commit=str((scratch or {}).get("commit") or commit or ""),
            reporter=reporter,
        )
        if terminal_context is not None:
            terminal_context.__exit__(*sys.exc_info())
        raise
    pack_state: dict[str, object] = {"commit": commit}
    post_install_fn = globals().get("post_install_packs")
    pack_list_fn = globals().get("pack_post_installs")
    if install_args is not None and callable(post_install_fn):
        entries = pack_list_fn(project) if callable(pack_list_fn) else []
        skip_pack = bool(getattr(install_args, "skip_pack_post_install", False))
        if entries and not skip_pack:
            reporter.start("Pack tools", remaining=())
        pack_code = post_install_fn(install_args, pack_state)
        if entries and not skip_pack:
            reporter.complete("Pack tools", remaining=())
        setattr(install_args, "_pack_post_install_done", True)
        setattr(install_args, "_pack_post_install_code", pack_code)
    _finish_cleanup(project, scratch if scratch is not None else {}, install_args, reporter, remaining)
    if terminal_context is not None:
        terminal_context.__exit__(None, None, None)
    reporter.success(project, doctor, doctor["clients"], repository=repository)
    reporter.close()
    payload: dict[str, object] = {
        "status": "installed",
        "root": str(target),
        "commit": commit,
        "clients": clients,
        "doctor": doctor,
    }
    if isinstance(pack_state.get("packPostInstall"), dict):
        payload["packPostInstall"] = pack_state["packPostInstall"]
    return attach_install_receipt(
        payload,
        reporter,
    )


def lift_consumer_project(project: Path) -> Path:
    """Return the given project directory. The installer does not climb to a parent.

    Standalone curl|bash file: same rule as install.py, without importing it.
    """
    return Path(project).resolve()


def install_latest(
    project: Path,
    *,
    repository: str,
    branch: str | None = None,
    skip_tools: bool = False,
    with_maven_tools: bool = False,
    maven_tools_mode: str = "native",
    distribution: str | None = None,
    opener=urllib.request.urlopen,
    provisioner=None,
    interactive: bool = False,
    reporter: InstallReporter | None = None,
    terminal_factory=interactive_terminal,
    bundle_options: dict[str, bool] | None = None,
    addons_requested: set[str] | None = None,
    addons_removed: set[str] | None = None,
    hosts: str | None = None,
    install_args: object | None = None,
    check_project: bool = False,
) -> dict[str, object]:
    if skip_tools and with_maven_tools:
        raise ValueError("--with-maven-tools cannot be combined with --skip-tools")
    resolution = resolve_install_hosts(explicit=hosts)
    project = lift_consumer_project(Path(project))
    if not project.is_dir():
        raise ValueError(f"project is not a directory: {project}")
    with_maven_tools = wants_maven_tools(
        project, skip_tools=skip_tools, requested=with_maven_tools
    )
    reporter = reporter or InstallReporter()
    guard_scope = str(getattr(install_args, "_resolved_scope", None) or ("user" if _install_args_user_scope(install_args) else "project"))
    resolved_scope = str(getattr(install_args, "_resolved_scope", None) or guard_scope)
    reporter.scope = resolved_scope
    reporter.user_scope = guard_scope == "user"
    allow_non_project = bool((install_args is not None and getattr(install_args, "allow_non_project", False)) or os.environ.get("CHAOS_ENGINE_ALLOW_NON_PROJECT") == "1")
    warn_msg = _pre_download_check_project(project, scope=guard_scope, allow_non_project=allow_non_project, enforce_markers=check_project)
    reporter.announce(project, repository, branch or "default")
    _resolve_announced_version(repository, branch, opener, install_args)
    terminal_context, terminal_input = _open_install_terminal(interactive, terminal_factory)
    if terminal_input is not None:
        completion_targets = run_first_run_wizard(
            project=project,
            repository=repository,
            with_maven_tools=with_maven_tools,
            input_stream=terminal_input,
            output=reporter.stream,
            ask_clients=not resolution.hosts,
            resolved_hosts=resolution.hosts,
        )
    else:
        completion_targets = resolution.hosts or None

    def confirm(name: str) -> None:
        if terminal_input is not None:
            confirm_operation(name, input_stream=terminal_input, output=reporter.stream)

    effective_user = (guard_scope == "user") and not bool(getattr(install_args, "_user_scope_also", False))
    operations = _install_operations(skip_tools, with_maven_tools, user_scope=effective_user)
    remaining = lambda name: tuple(operations[operations.index(name) + 1 :])
    prior_install = core_install_py(project) or (project / ".chaos-engine.backup").is_dir()
    scratch: dict = {"temporary": None}
    prev_term_handler = None
    on_main_thread = threading.current_thread() is threading.main_thread()
    if on_main_thread and hasattr(signal, "SIGTERM"):
        try:
            prev_term_handler = signal.getsignal(signal.SIGTERM)
            def _handle_sigterm(_signum, _frame):
                raise _SigTermAbort("terminated by SIGTERM")
            signal.signal(signal.SIGTERM, _handle_sigterm)
        except (ValueError, OSError):
            prev_term_handler = None
    user_only = False
    try:
        reporter.start("Check project", remaining=remaining("Check project"))
        if warn_msg:
            reporter.note(f"Warning: {warn_msg}")
            reporter.note_substep("Check project", warn_msg)
        else:
            reporter.note_substep("Check project", guard_scope)
        reporter.complete("Check project", remaining=remaining("Check project"))
        target, commit, installer = _run_core_install(
            project,
            scratch,
            repository=repository,
            branch=branch,
            skip_tools=skip_tools,
            with_maven_tools=with_maven_tools,
            maven_tools_mode=maven_tools_mode,
            distribution=distribution,
            opener=opener,
            provisioner=provisioner,
            reporter=reporter,
            bundle_options=bundle_options,
            addons_requested=addons_requested,
            addons_removed=addons_removed,
            confirm=confirm,
            remaining=remaining,
            completion_targets=completion_targets,
            install_args=install_args,
            check_project=check_project,
        )
        user_only = bool(scratch.get("_bootstrap_user_only"))
        if not user_only and scratch["temporary"] is not None:
            scratch["temporary"].cleanup()
            scratch["temporary"] = None
    except DryRunDone as done:
        if scratch["temporary"] is not None:
            scratch["temporary"].cleanup()
        if terminal_context is not None:
            terminal_context.__exit__(None, None, None)
        reporter.close()
        if done.missing_reason is not None:
            summary = f"File plan was not produced: {done.missing_reason}"
            if os.environ.get("CHAOS_ENGINE_QUIET") != "1":
                print(summary, file=sys.stderr)
            return {
                "status": "manifest-missing",
                "commit": done.commit,
                "root": str(project / ".chaos-engine"),
                "summary": summary,
                "message": summary,
            }
        summary = format_sync_counts(done.actions)
        retired = [str(row["path"]) for row in done.actions if row.get("retired")]
        if retired:
            summary += "; retired receipts: " + ", ".join(retired)
        updated_files = [str(row["path"]) for row in done.actions if row.get("action") in {"update", "edited"}]
        if updated_files:
            summary += "; updated files: " + ", ".join(updated_files)
        host_files = [str(row["path"]) for row in done.actions if row.get("host_surface")]
        detected_packs: list[str] = []
        if any((project / m).is_file() for m in ("pom.xml", "build.gradle", "build.gradle.kts", "gradle/libs.versions.toml")):
            for candidate in ("pom.xml", "build.gradle", "build.gradle.kts", "gradle/libs.versions.toml"):
                cp = project / candidate
                try:
                    if cp.is_file() and "shaft" in cp.read_text(encoding="utf-8", errors="ignore").casefold():
                        detected_packs.append("shaft")
                        break
                except OSError:
                    pass
        detected_hosts = [label for _hid, label, found in detect_install_hosts() if found]
        if host_files:
            summary += "; host files: " + ", ".join(host_files)
        summary += (
            f"; os={sys.platform}, scope={guard_scope}"
            + (f", hosts={','.join(detected_hosts)}" if detected_hosts else "")
            + (f", packs={','.join(detected_packs)}" if detected_packs else "")
            + ", update_check=daily-first-prompt"
        )
        if os.environ.get("CHAOS_ENGINE_QUIET") != "1":
            print(summary, file=sys.stderr)
        return {
            "status": "dry-run",
            "commit": done.commit,
            "root": str(project / ".chaos-engine"),
            "scope": guard_scope,
            "os": sys.platform,
            "hosts": detected_hosts,
            "detectedPacks": detected_packs,
            "updateCheck": "daily-first-prompt",
            "summary": summary,
            "sync": sync_counts(done.actions),
            "plan": done.actions,
        }
    except BaseException as error:
        if isinstance(error, SystemExit):
            if scratch["temporary"] is not None:
                scratch["temporary"].cleanup()
            if terminal_context is not None:
                terminal_context.__exit__(*sys.exc_info())
            reporter.close()
            if prev_term_handler is not None:
                with_sig = getattr(signal, "SIGTERM", None)
                if with_sig is not None:
                    signal.signal(with_sig, prev_term_handler)
            raise
        if getattr(error, "exit_code", None) == 2 and hasattr(error, "fix_next"):
            if scratch["temporary"] is not None:
                scratch["temporary"].cleanup()
            if terminal_context is not None:
                terminal_context.__exit__(*sys.exc_info())
            reporter.close()
            if prev_term_handler is not None and hasattr(signal, "SIGTERM"):
                signal.signal(signal.SIGTERM, prev_term_handler)
            raise
        if not isinstance(error, KeyboardInterrupt) and reporter is not None:
            cause_root = None if _install_args_user_scope(install_args) else project
            reporter.fail(one_line_cause(error, root=cause_root))
        _run_install_rollback(project, scratch, error, prior_install=prior_install, installer=scratch.get("installer"), commit=str(scratch.get("commit") or ""), reporter=reporter)
        if not _install_args_user_scope(install_args):
            try:
                write_last_install_failure(project, error, step=getattr(reporter, "current", "") or "install")
            except Exception:
                pass
        trace_upstream_failure(reporter, error)
        defer = _defer_installed_upgrade(prior_install, reporter, error)
        reporter.close()
        if scratch["temporary"] is not None:
            scratch["temporary"].cleanup()
        if terminal_context is not None:
            terminal_context.__exit__(*sys.exc_info())
        if prev_term_handler is not None and hasattr(signal, "SIGTERM"):
            signal.signal(signal.SIGTERM, prev_term_handler)
        if defer:
            return installed_upgrade_deferred(project, reporter, error)
        raise
    if user_only:
        try:
            finish = getattr(installer, "complete_user_scope_install", None)
            if not callable(finish):
                _finish_cleanup(project, scratch, install_args, reporter, remaining)
                reporter.close()
                return {"status": "installed", "scope": "user", "root": str(project), "commit": commit}
            res = finish(project, source=target, commit=commit, installer=installer, reporter=reporter, remaining=remaining, skip_tools=skip_tools, provisioner=provisioner, bundle_options=bundle_options, install_args=install_args, repository=repository)
            backup = scratch.get("backup")
            backup_mod = scratch.get("backup_mod")
            if backup is not None and backup_mod is not None and not getattr(install_args, "_backup_cleaned", False):
                keep_backup = bool(getattr(install_args, "keep_backup", False) or os.environ.get("CHAOS_ENGINE_KEEP_BACKUP") == "1")
                backup_mod.cleanup_install_backup(backup.backup_dir, keep_backup=keep_backup)
            return res
        except BaseException as error:
            if not isinstance(error, KeyboardInterrupt) and reporter is not None:
                cause_root = None if _install_args_user_scope(install_args) else project
                reporter.fail(one_line_cause(error, root=cause_root))
            _run_install_rollback(project, scratch, error, prior_install=prior_install, installer=scratch.get("installer") or installer, commit=str(scratch.get("commit") or commit or ""), reporter=reporter)
            raise
        finally:
            if prev_term_handler is not None and hasattr(signal, "SIGTERM"):
                signal.signal(signal.SIGTERM, prev_term_handler)
            if terminal_context is not None:
                terminal_context.__exit__(None, None, None)
            if scratch["temporary"] is not None:
                scratch["temporary"].cleanup()
    if skip_tools or provisioner is not None:
        try:
            _finish_cleanup(project, scratch, install_args, reporter, remaining)
            if terminal_context is not None:
                terminal_context.__exit__(None, None, None)
            reporter.close()
            return {"status": "installed", "root": str(target), "commit": commit}
        finally:
            if prev_term_handler is not None and hasattr(signal, "SIGTERM"):
                signal.signal(signal.SIGTERM, prev_term_handler)
    try:
        return _verify_and_activate(
            project,
            repository=repository,
            commit=commit,
            target=target,
            installer=installer,
            reporter=reporter,
            remaining=remaining,
            confirm=confirm,
            interactive=interactive,
            prior_install=prior_install,
            terminal_context=terminal_context,
            completion_targets=completion_targets,
            scope=(
                getattr(install_args, "_resolved_scope", None) or "user"
                if install_args is not None
                else "user"
            ),
            install_args=install_args,
            scratch=scratch,
        )
    finally:
        if prev_term_handler is not None and hasattr(signal, "SIGTERM"):
            signal.signal(signal.SIGTERM, prev_term_handler)


# >>> generated: install_catalog
_INSTALL_CATALOG_EMBED = {'ce_user_paths': '"""One resolver for ChaosEngine config, data, state, and cache directories.\n\nLinux and macOS config stay under ``~/.config`` (``delete_guard`` already reads\nthat tree). Data, state, and cache use the platform directories. An existing\ntree at the previous Linux-style path is kept in place; nothing is moved here.\n"""\n\nfrom __future__ import annotations\n\nimport hashlib\nimport os\nimport re\nimport sys\nfrom pathlib import Path\n\n\ndef _windows() -> bool:\n    return os.name == "nt"\n\n\ndef _darwin() -> bool:\n    return sys.platform == "darwin"\n\n\ndef _expand(value: str) -> Path:\n    return Path(os.path.expandvars(os.path.expanduser(value)))\n\n\ndef home_dir(*, strict: bool = False) -> Path:\n    """Host home. ``CHAOS_ENGINE_USER_HOME`` isolates a test or a contract cell."""\n    override = os.environ.get("CHAOS_ENGINE_USER_HOME", "").strip()\n    if override:\n        return _expand(override)\n    try:\n        return Path.home()\n    except RuntimeError:\n        if strict:\n            raise\n        for key in ("HOME", "USERPROFILE"):\n            val = os.environ.get(key, "").strip()\n            if val:\n                return _expand(val)\n        drive = os.environ.get("HOMEDRIVE", "").strip()\n        path = os.environ.get("HOMEPATH", "").strip()\n        if drive or path:\n            return Path(f"{drive}{path}")\n        import tempfile\n\n        return Path(tempfile.gettempdir()) / "chaos-engine-home"\n\n\ndef config_dir() -> Path:\n    """User config directory. ``CHAOS_ENGINE_CONFIG_HOME`` replaces the default."""\n    override = os.environ.get("CHAOS_ENGINE_CONFIG_HOME", "").strip()\n    if override:\n        return _expand(override)\n    if _windows():\n        base = os.environ.get("APPDATA", "").strip()\n        root = _expand(base) if base else home_dir() / "AppData" / "Roaming"\n        return root / "chaos-engine"\n    if _darwin():\n        return home_dir() / ".config" / "chaos-engine"\n    xdg = os.environ.get("XDG_CONFIG_HOME", "").strip()\n    root = _expand(xdg) if xdg else home_dir() / ".config"\n    return root / "chaos-engine"\n\n\ndef data_dir() -> Path:\n    """User data directory. ``CHAOS_ENGINE_USER_DIR`` replaces the default."""\n    override = os.environ.get("CHAOS_ENGINE_USER_DIR", "").strip()\n    if override:\n        return _expand(override)\n    if _windows():\n        base = os.environ.get("LOCALAPPDATA", "").strip()\n        root = _expand(base) if base else home_dir() / "AppData" / "Local"\n        return root / "chaos-engine"\n    if _darwin():\n        return home_dir() / "Library" / "Application Support" / "chaos-engine"\n    xdg = os.environ.get("XDG_DATA_HOME", "").strip()\n    root = _expand(xdg) if xdg else home_dir() / ".local" / "share"\n    return root / "chaos-engine"\n\n\ndef state_dir() -> Path:\n    """User state directory. ``CHAOS_ENGINE_STATE_DIR`` replaces the default."""\n    override = os.environ.get("CHAOS_ENGINE_STATE_DIR", "").strip()\n    if override:\n        return _expand(override)\n    if _windows():\n        base = os.environ.get("LOCALAPPDATA", "").strip()\n        root = _expand(base) if base else home_dir() / "AppData" / "Local"\n        return root / "chaos-engine" / "state"\n    if _darwin():\n        return home_dir() / "Library" / "Application Support" / "chaos-engine" / "state"\n    xdg = os.environ.get("XDG_STATE_HOME", "").strip()\n    root = _expand(xdg) if xdg else home_dir() / ".local" / "state"\n    return root / "chaos-engine"\n\n\ndef cache_dir() -> Path:\n    """User cache directory. ``CHAOS_ENGINE_CACHE_DIR`` replaces the default."""\n    override = os.environ.get("CHAOS_ENGINE_CACHE_DIR", "").strip()\n    if override:\n        return _expand(override)\n    if _windows():\n        base = os.environ.get("LOCALAPPDATA", "").strip()\n        root = _expand(base) if base else home_dir() / "AppData" / "Local"\n        return root / "chaos-engine" / "cache"\n    if _darwin():\n        return home_dir() / "Library" / "Caches" / "chaos-engine"\n    xdg = os.environ.get("XDG_CACHE_HOME", "").strip()\n    root = _expand(xdg) if xdg else home_dir() / ".cache"\n    return root / "chaos-engine"\n\n\ndef legacy_config_dir() -> Path:\n    return home_dir() / ".config" / "chaos-engine"\n\n\ndef legacy_data_dir() -> Path:\n    return home_dir() / ".local" / "share" / "chaos-engine"\n\n\ndef legacy_state_dir() -> Path:\n    return home_dir() / ".local" / "state" / "chaos-engine"\n\n\ndef download_cache_dir() -> Path:\n    """Artifact cache. Linux stays ``~/.cache/chaos-engine/downloads``.\n\n    Windows used to put downloads directly under ``%LOCALAPPDATA%\\\\chaos-engine``.\n    That tree is still read when it is the one that exists.\n    """\n    preferred = cache_dir() / "downloads"\n    if _windows() and not os.environ.get("CHAOS_ENGINE_CACHE_DIR", "").strip():\n        base = os.environ.get("LOCALAPPDATA", "").strip()\n        root = _expand(base) if base else home_dir() / "AppData" / "Local"\n        return prefer_existing(preferred, root / "chaos-engine" / "downloads")\n    return preferred\n\n\ndef prefer_existing(preferred: Path, legacy: Path) -> Path:\n    """Use ``legacy`` when it already exists and ``preferred`` does not."""\n    if preferred == legacy:\n        return preferred\n    try:\n        if legacy.exists() and not preferred.exists():\n            return legacy\n    except OSError:\n        return preferred\n    return preferred\n\n\nSESSION_ID_ENV_KEYS = (\n    "CHAOS_ENGINE_SESSION_ID",\n    "CODEX_THREAD_ID",\n    "OPENCODE_SESSION_ID",\n    "ANTIGRAVITY_CONVERSATION_ID",\n    "CLAUDE_SESSION_ID",\n    "CURSOR_CONVERSATION_ID",\n    "GROK_SESSION_ID",\n)\n\n\ndef resolve_env_session_id(explicit: str | None = None) -> str:\n    """Resolve explicit session id, else host/harness session env vars."""\n    text = str(explicit or "").strip()\n    if text:\n        return text\n    for key in SESSION_ID_ENV_KEYS:\n        val = os.environ.get(key, "").strip()\n        if val:\n            return val\n    resolved = os.environ.get("CHAOS_ENGINE_RESOLVED_IDENTITY", "").strip()\n    if ":" in resolved:\n        tier, _, sid = resolved.partition(":")\n        if tier.strip().casefold() != "none" and sid.strip():\n            return sid.strip()\n    elif resolved and resolved.casefold() != "none":\n        return resolved\n    return ""\n\n\ndef _safe_resolve(path: Path) -> Path:\n    try:\n        return Path(path).resolve() if not isinstance(path, Path) else path.resolve()\n    except (NotImplementedError, OSError):\n        return path\n\n\ndef is_user_scoped_workspace(project: Path) -> bool:\n    """True when mutable state for *project* should live outside the repo under user state."""\n    resolved = _safe_resolve(project)\n    if (resolved / ".chaos-engine").is_dir() or (resolved / "harness" / "tool.py").is_file():\n        return False\n    if (resolved / ".chaos-engine-state").is_dir():\n        return False\n    if os.environ.get("CHAOS_ENGINE_HOOK_LAYER") == "user":\n        return True\n    if os.environ.get("CHAOS_ENGINE_USER_PAYLOAD", "").strip():\n        return True\n    if os.environ.get("CHAOS_ENGINE_SCOPE", "").strip().casefold() in {"user", "both"}:\n        return True\n    try:\n        if os.environ.get("CHAOS_ENGINE_USER_DIR", "").strip() and (data_dir() / "user-receipt.json").is_file():\n            return True\n        payload_root = _safe_resolve(data_dir() / "payload")\n        here = _safe_resolve(Path(__file__))\n        if here.is_relative_to(payload_root):\n            return True\n    except (NotImplementedError, OSError):\n        pass\n    return False\n\n\ndef workspace_state_dir(project: Path, *, user_state_root: Path | None = None) -> Path:\n    """Use in-repo `.chaos-engine-state` when project-scoped; else isolate under user state."""\n    resolved = _safe_resolve(project)\n    if (resolved / ".chaos-engine").is_dir():\n        return resolved / ".chaos-engine-state"\n    if user_state_root is None and not is_user_scoped_workspace(resolved):\n        return resolved / ".chaos-engine-state"\n    base_state = _safe_resolve(Path(user_state_root)) if user_state_root is not None else state_dir()\n    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", resolved.name or "workspace").strip("-")[:32] or "workspace"\n    digest = hashlib.sha256(os.path.normcase(str(resolved)).encode("utf-8")).hexdigest()[:12]\n    return base_state / "workspaces" / f"{slug}-{digest}"\n\n\ndef is_user_payload_root(installed_root: Path) -> bool:\n    """True when *installed_root* lives under the global user-scope data tree."""\n    try:\n        resolved = Path(installed_root).resolve()\n    except OSError:\n        resolved = Path(installed_root)\n    if resolved.name in {".chaos-engine", "harness"}:\n        return False\n    try:\n        data = data_dir().resolve()\n        if resolved == (data / "current") or resolved.is_relative_to(data / "payload"):\n            return True\n    except OSError:\n        pass\n    return resolved.parent.name == "payload" and (resolved / "tool.py").is_file() and (resolved / "install.py").is_file()\n\n\ndef active_user_payload_dir() -> Path | None:\n    """Return active global user-scope payload directory when installed."""\n    import json\n\n    data = data_dir()\n    receipt = data / "user-receipt.json"\n    commit = ""\n    if receipt.is_file():\n        try:\n            loaded = json.loads(receipt.read_text(encoding="utf-8"))\n            if isinstance(loaded, dict):\n                commit = str(loaded.get("commit") or "").strip()\n        except (OSError, ValueError):\n            commit = ""\n    if commit:\n        candidate = data / "payload" / commit\n        if (candidate / "tool.py").is_file():\n            return candidate\n    payload_dir = data / "payload"\n    try:\n        if payload_dir.is_dir():\n            ranked: list[tuple[float, Path]] = []\n            for p in payload_dir.iterdir():\n                try:\n                    if p.is_dir() and (p / "tool.py").is_file():\n                        ranked.append((p.stat().st_mtime, p))\n                except OSError:\n                    continue\n            if ranked:\n                ranked.sort(key=lambda item: item[0], reverse=True)\n                return ranked[0][1]\n        current = data / "current"\n        return current if (current / "tool.py").is_file() else None\n    except OSError:\n        return None\n\n\ndef invocation_project_root(installed_root: Path) -> Path:\n    """Resolve consumer workspace root even when *installed_root* is a user payload dir."""\n    resolved = _safe_resolve(installed_root)\n    if resolved.name == ".chaos-engine" or (resolved.name == "harness" and (resolved / "tool.py").is_file()):\n        return resolved.parent\n    env_project = os.environ.get("CHAOS_ENGINE_PROJECT_DIR", "").strip()\n    if env_project:\n        try:\n            cand = Path(env_project).expanduser().resolve()\n            if cand.is_dir():\n                return cand\n        except OSError:\n            pass\n    try:\n        cwd = Path.cwd().resolve()\n    except OSError:\n        return Path(".")\n    for candidate in (cwd, *cwd.parents):\n        try:\n            if (candidate / ".chaos-engine").is_dir() or (candidate / ".git").exists():\n                return candidate\n        except OSError:\n            continue\n    return cwd\n\n\ndef entry_stamp_path(installed_root: Path, project: Path | None = None) -> Path:\n    """Return path to `entry-stamp`, keeping uninitialized user-scope workspaces clean."""\n    if installed_root.name == ".chaos-engine":\n        return installed_root / "runtime" / "entry-stamp"\n    proj = Path(project).resolve() if project is not None else invocation_project_root(installed_root)\n    forced_state = state_dir() if is_user_payload_root(installed_root) else None\n    return workspace_state_dir(proj, user_state_root=forced_state) / "entry-stamp"\n\n\n_REWRITE_TOOL_RE = re.compile(r"(?<![/\\w.-])\\.chaos-engine/tool\\.py\\b")\n_REWRITE_INSTALL_RE = re.compile(r"(?<![/\\w.-])\\.chaos-engine/install\\.py\\b")\n\n\ndef _running_from_user_payload() -> bool:\n    try:\n        data_resolved = _safe_resolve(data_dir())\n        here = _safe_resolve(Path(__file__))\n        if here.is_relative_to(data_resolved / "payload") or here.is_relative_to(data_resolved / "current"):\n            return True\n    except (NotImplementedError, OSError):\n        pass\n    parents = Path(__file__).resolve().parents\n    return len(parents) >= 3 and parents[2].name == "payload" and (parents[1] / "tool.py").is_file()\n\n\ndef has_active_user_cli(installed_root: Path | None = None, project: Path | None = None) -> bool:\n    """True when `.chaos-engine/tool.py` is absent in *project* and a user-scope CLI is active."""\n    proj = _safe_resolve(\n        Path(project)\n        if project is not None\n        else (invocation_project_root(installed_root) if installed_root is not None else Path.cwd())\n    )\n    if (proj / ".chaos-engine" / "tool.py").is_file() or (\n        installed_root is not None and installed_root.name == ".chaos-engine"\n    ):\n        return False\n    if (proj / "harness" / "tool.py").is_file() and not (\n        installed_root is not None and is_user_payload_root(installed_root)\n    ):\n        return False\n    if os.environ.get("CHAOS_ENGINE_TOOL_PY", "").strip():\n        return True\n    if installed_root is not None and is_user_payload_root(installed_root):\n        return True\n    if os.environ.get("CHAOS_ENGINE_HOOK_LAYER") == "user":\n        return True\n    if os.environ.get("CHAOS_ENGINE_USER_PAYLOAD", "").strip():\n        return True\n    if os.environ.get("CHAOS_ENGINE_SCOPE", "").strip().casefold() in {"user", "both"}:\n        return True\n    if os.environ.get("CHAOS_ENGINE_USER_DIR", "").strip() and (\n        (data_dir() / "user-receipt.json").is_file()\n        or (data_dir() / "current" / "tool.py").is_file()\n        or active_user_payload_dir() is not None\n    ):\n        return True\n    return _running_from_user_payload()\n\n\ndef tool_cli_for_root(installed_root: Path | None = None, project: Path | None = None) -> str:\n    """Render `.chaos-engine/tool.py` for project installs or active user-scope `tool.py`."""\n    proj = _safe_resolve(\n        Path(project)\n        if project is not None\n        else (invocation_project_root(installed_root) if installed_root is not None else Path.cwd())\n    )\n    if not has_active_user_cli(installed_root, proj):\n        return ".chaos-engine/tool.py"\n    env_tool = os.environ.get("CHAOS_ENGINE_TOOL_PY", "").strip()\n    if env_tool:\n        return Path(env_tool).expanduser().as_posix()\n    current = data_dir() / "current" / "tool.py"\n    if current.is_file():\n        return current.as_posix()\n    env_payload = os.environ.get("CHAOS_ENGINE_USER_PAYLOAD", "").strip()\n    if env_payload and (Path(env_payload) / "tool.py").is_file():\n        return (Path(env_payload) / "tool.py").as_posix()\n    if installed_root is not None and (installed_root / "tool.py").is_file():\n        return (installed_root / "tool.py").as_posix()\n    payload = active_user_payload_dir()\n    if payload is not None and (payload / "tool.py").is_file():\n        return (payload / "tool.py").as_posix()\n    here_tool = Path(__file__).resolve().parents[1] / "tool.py"\n    if here_tool.is_file() and is_user_payload_root(here_tool.parent):\n        return here_tool.as_posix()\n    return current.as_posix()\n\n\ndef install_cli_for_root(installed_root: Path | None = None, project: Path | None = None) -> str:\n    """Render `.chaos-engine/install.py` for project installs or active user-scope `install.py`."""\n    proj = _safe_resolve(\n        Path(project)\n        if project is not None\n        else (invocation_project_root(installed_root) if installed_root is not None else Path.cwd())\n    )\n    if (proj / ".chaos-engine" / "install.py").is_file() or not has_active_user_cli(installed_root, proj):\n        return ".chaos-engine/install.py"\n    env_payload = os.environ.get("CHAOS_ENGINE_USER_PAYLOAD", "").strip()\n    if env_payload and (Path(env_payload) / "install.py").is_file():\n        return (Path(env_payload) / "install.py").as_posix()\n    if installed_root is not None and (installed_root / "install.py").is_file():\n        return (installed_root / "install.py").as_posix()\n    payload = active_user_payload_dir()\n    if payload is not None and (payload / "install.py").is_file():\n        return (payload / "install.py").as_posix()\n    current_install = data_dir() / "current" / "install.py"\n    if current_install.is_file():\n        return current_install.as_posix()\n    here_install = Path(__file__).resolve().parents[1] / "install.py"\n    if here_install.is_file() and is_user_payload_root(here_install.parent):\n        return here_install.as_posix()\n    return current_install.as_posix()\n\n\ndef rewrite_cli_paths(\n    text: str,\n    *,\n    installed_root: Path | None = None,\n    project: Path | None = None,\n) -> str:\n    """Rewrite `.chaos-engine/tool.py` and `.chaos-engine/install.py` prompts when user scope is active."""\n    if ".chaos-engine/" not in text:\n        return text\n    tool_cli = tool_cli_for_root(installed_root=installed_root, project=project)\n    install_cli = install_cli_for_root(installed_root=installed_root, project=project)\n    out = text\n    if tool_cli != ".chaos-engine/tool.py":\n        out = _REWRITE_TOOL_RE.sub(lambda _m: tool_cli, out)\n    if install_cli != ".chaos-engine/install.py":\n        out = _REWRITE_INSTALL_RE.sub(lambda _m: install_cli, out)\n    return out\n\n\ndef project_root(start: Path | None = None) -> Path:\n    """Resolve the enclosing ChaosEngine project root (overlay, source checkout, or legacy)."""\n    here = _safe_resolve(Path(start) if start is not None else Path.cwd())\n    for candidate in (here, *here.parents):\n        if (\n            (candidate / ".chaos-engine").is_dir()\n            or (candidate / "harness" / "tool.py").is_file()\n            or (candidate / "installer" / "install.py").is_file()\n            or (candidate / "chaos-engine" / "install.py").is_file()\n        ):\n            return candidate\n    return here\n', 'ce_install_options': '"""Installer option catalog and the flags both entry points share.\n\n``bootstrap.py`` and ``install.py install`` call :func:`add_install_flags`.\n``--repository`` and ``--project`` stay on the entry point that owns them.\n"""\n\nfrom __future__ import annotations\n\nimport argparse\nimport os\nfrom dataclasses import dataclass\nfrom pathlib import Path\n\n\nHOST_IDS = (\n    "claude",\n    "codex",\n    "grok",\n    "gemini",\n    "copilot",\n    "opencode",\n    "cursor",\n    "antigravity",\n    "grok-bot",\n    "openbot",\n)\nHOST_ALIASES = {\n    "agy": "antigravity",\n}\nINSTRUCTION_ONLY_HOST_IDS: tuple[str, ...] = ("grok-bot", "independent-bot", "openbot")\nCOMPONENT_NAMES = (\n    "memory",\n    "mempalace",\n    "graphify",\n    "ponytail",\n    "caveman",\n    "icm-architect",\n)\nADDON_IDS = (\n    "design-skills",\n    "course-studio",\n    "artcraft-suite",\n    "job-search",\n    "owned-channel-comms",\n    "secure-by-design",\n    "shaft-engine-users",\n    "shaft-core-developers",\n)\nMCP_SERVER_IDS = (\n    "chaosengine-memory",\n    "chaosengine-mempalace",\n    "context7",\n    "chrome-devtools-mcp",\n)\nCLI_ONLY_KEYS = frozenset({\n    "dry_run",\n    "yes",\n    "json",\n    "if_changed",\n    "force",\n})\nMERGE_LIST_KEYS = frozenset({\n    "addons.enabled",\n    "stores.graphify.extra_ignore",\n})\nSECRET_KEY = __import__("re").compile(r"token|secret|password|key", __import__("re").IGNORECASE)\n\n\n@dataclass(frozen=True)\nclass InstallOption:\n    """One catalog row. ``key`` is the TOML key; empty when the row is CLI-only."""\n\n    key: str\n    default: object\n    kind: str\n    levels: str\n    help: str\n    env: tuple[str, ...] = ()\n    env_kind: str = ""\n    flags: tuple[str, ...] = ()\n    dest: str = ""\n    action: str = "store"\n    choices: tuple[str, ...] = ()\n    flag_value: object = None\n    enable_flags: tuple[str, ...] = ()\n    enable_dest: str = ""\n    cli_only: bool = False\n    merge: bool = False\n    metavar: str = ""\n    optin: str = ""\n    effect: str = ""\n\n\ndef _opt(**kwargs: object) -> InstallOption:\n    return InstallOption(**kwargs)  # type: ignore[arg-type]\n\n\ndef _components() -> list[InstallOption]:\n    rows: list[InstallOption] = []\n    for name in COMPONENT_NAMES:\n        dest = name.replace("-", "_")\n        rows.append(\n            InstallOption(\n                key=f"components.{name}",\n                default=True,\n                kind="bool",\n                levels="UPL",\n                help=f"Set false to disable default-on {name}. --without-{name} / --with-{name}.",\n                flags=(f"--without-{name}",),\n                dest=f"without_{dest}",\n                action="store_true",\n                flag_value=False,\n                enable_flags=(f"--with-{name}",),\n                enable_dest=f"with_{dest}",\n                optin="opt-out",\n                effect=f"Set false to disable default-on {name}.",\n            )\n        )\n    return rows\n\n\ndef build_catalog() -> tuple[InstallOption, ...]:\n    """Every user-facing option. Defaults match the installer with no config file."""\n    rows: list[InstallOption] = [\n        _opt(\n            key="source.repository",\n            default="AutomatestHQ/chaos-engine",\n            kind="str",\n            levels="UP",\n            help="GitHub repository owner/name. Also CHAOS_ENGINE_REPOSITORY.",\n            env=("CHAOS_ENGINE_REPOSITORY",),\n            env_kind="str",\n            optin=\'value\',\n            effect=\'GitHub repository owner/name. Also CHAOS_ENGINE_REPOSITORY.\',\n        ),\n        _opt(\n            key="source.ref",\n            default="main",\n            kind="str",\n            levels="UP",\n            help="Git ref to install. Also CHAOS_ENGINE_BRANCH.",\n            env=("CHAOS_ENGINE_BRANCH",),\n            env_kind="str",\n            flags=("--branch",),\n            dest="branch",\n            optin=\'value\',\n            effect=\'Git ref to install. Also CHAOS_ENGINE_BRANCH.\',\n        ),\n        _opt(\n            key="source.version",\n            default="latest",\n            kind="str",\n            levels="UP",\n            help="Release 0.4.YYYYMMDD.N or a 40-hex commit. Also CHAOS_ENGINE_VERSION.",\n            env=("CHAOS_ENGINE_VERSION",),\n            env_kind="str",\n            flags=("--version",),\n            dest="version_pin",\n            optin=\'value\',\n            effect=\'Release 0.4.YYYYMMDD.N or a 40-hex commit. Also CHAOS_ENGINE_VERSION.\',\n        ),\n        _opt(\n            key="source.channel",\n            default="main",\n            kind="choice",\n            levels="UP",\n            help="Update channel: main or release.",\n            env=("CHAOS_ENGINE_CHANNEL",),\n            env_kind="choice",\n            flags=("--channel",),\n            dest="channel",\n            choices=("main", "release"),\n            optin=\'value\',\n            effect=\'Update channel: main or release.\',\n        ),\n        _opt(\n            key="network.offline",\n            default=False,\n            kind="bool",\n            levels="UL",\n            help="Use only the cache or --from-bundle. Also CHAOS_ENGINE_OFFLINE.",\n            env=("CHAOS_ENGINE_OFFLINE",),\n            env_kind="bool",\n            flags=("--offline",),\n            dest="offline",\n            action="store_true",\n            flag_value=True,\n            optin=\'opt-in\',\n            effect=\'Use only the cache or --from-bundle. Also CHAOS_ENGINE_OFFLINE.\',\n        ),\n        _opt(\n            key="network.bundle",\n            default="",\n            kind="path",\n            levels="UL",\n            help="Offline bundle zip. Also CHAOS_ENGINE_FROM_BUNDLE.",\n            env=("CHAOS_ENGINE_FROM_BUNDLE",),\n            env_kind="str",\n            flags=("--from-bundle",),\n            dest="from_bundle",\n            metavar="ZIP",\n            optin=\'value\',\n            effect=\'Offline bundle zip. Also CHAOS_ENGINE_FROM_BUNDLE.\',\n        ),\n        _opt(\n            key="network.ca_bundle",\n            default="",\n            kind="path",\n            levels="UL",\n            help="PEM bundle for TLS interception. Also CHAOS_ENGINE_CA_BUNDLE. Exported as SSL_CERT_FILE.",\n            env=("CHAOS_ENGINE_CA_BUNDLE",),\n            env_kind="str",\n            flags=("--ca-bundle",),\n            dest="ca_bundle",\n            metavar="PEM",\n            optin=\'value\',\n            effect=\'PEM bundle for TLS interception. Also CHAOS_ENGINE_CA_BUNDLE. Exported as SSL_CERT_FILE.\',\n        ),\n        _opt(\n            key="network.use_gh_token",\n            default=True,\n            kind="bool",\n            levels="U",\n            help="Read gh auth token for downloads. CHAOS_ENGINE_GH_AUTH=0 turns it off.",\n            env=("CHAOS_ENGINE_GH_AUTH",),\n            env_kind="bool-default-true",\n            optin=\'opt-out\',\n            effect=\'Read gh auth token for downloads. CHAOS_ENGINE_GH_AUTH=0 turns it off.\',\n        ),\n        _opt(\n            key="install.scope",\n            default="user",\n            kind="choice",\n            levels="U",\n            help=(\n                "Where to install. user: every folder on this machine (default). "\n                "project: this folder, shared through git. both: project and user."\n            ),\n            env=("CHAOS_ENGINE_SCOPE",),\n            env_kind="choice",\n            flags=("--scope",),\n            dest="scope",\n            choices=("project", "user", "both"),\n            optin=\'value\',\n            effect=\'Where to install. user: every folder on this machine (default). project: this folder, shared through git. both: project and user.\',\n        ),\n        _opt(\n            key="install.optimize",\n            default=True,\n            kind="bool",\n            levels="U",\n            help="Run Optimize after activate. --no-optimize turns it off.",\n            flags=("--no-optimize",),\n            dest="no_optimize",\n            action="store_true",\n            flag_value=False,\n            optin=\'opt-out\',\n            effect=\'Run Optimize after activate. --no-optimize turns it off.\',\n        ),\n        _opt(\n            key="install.migrate_to_user",\n            default=False,\n            kind="bool",\n            levels="",\n            help="Move an existing project install to user scope. Also CHAOS_ENGINE_MIGRATE_TO_USER=1.",\n            env=("CHAOS_ENGINE_MIGRATE_TO_USER",),\n            env_kind="bool",\n            flags=("--migrate-to-user",),\n            dest="migrate_to_user",\n            action="store_true",\n            flag_value=True,\n            cli_only=False,\n            optin=\'opt-in\',\n            effect=\'Move an existing project install to user scope.\',\n        ),\n        _opt(\n            key="install.build_dsl",\n            default=False,\n            kind="bool",\n            levels="UP",\n            help="Initialize/build ChaosBrain Product & Business DSL layer after verify. Also CHAOS_ENGINE_BUILD_DSL=1.",\n            env=("CHAOS_ENGINE_BUILD_DSL",),\n            env_kind="bool",\n            flags=("--build-dsl", "--init-dsl"),\n            dest="build_dsl",\n            action="store_true",\n            flag_value=True,\n            cli_only=False,\n            optin=\'opt-in\',\n            effect=\'Build the Product & Business DSL layer after install verification.\',\n        ),\n        _opt(\n            key="install.distribution",\n            default="portable",\n            kind="str",\n            levels="P",\n            help="Distribution id. Also CHAOS_ENGINE_DISTRIBUTION.",\n            env=("CHAOS_ENGINE_DISTRIBUTION",),\n            env_kind="str",\n            flags=("--distribution",),\n            dest="distribution",\n            optin=\'value\',\n            effect=\'Distribution id. Also CHAOS_ENGINE_DISTRIBUTION.\',\n        ),\n        _opt(\n            key="install.git_visibility",\n            default="tracked",\n            kind="choice",\n            levels="UL",\n            help="tracked, or excluded (consumer mode, CHAOS_ENGINE_CONSUMER=1).",\n            env=("CHAOS_ENGINE_CONSUMER",),\n            env_kind="consumer",\n            flags=("--consumer",),\n            dest="consumer",\n            action="store_true",\n            flag_value="excluded",\n            enable_flags=("--tracked",),\n            enable_dest="tracked",\n            choices=("tracked", "excluded"),\n            optin=\'value\',\n            effect=\'tracked, or excluded (consumer mode, CHAOS_ENGINE_CONSUMER=1).\',\n        ),\n        _opt(\n            key="instructions.mode",\n            default="merge",\n            kind="choice",\n            levels="UPL",\n            help=(\n                "How to treat existing agent instructions. merge (default): keep them and "\n                "make ChaosEngine the primary driver. replace: back up, then delete them "\n                "and install ChaosEngine\'s set (needs --yes when not interactive)."\n            ),\n            env=("CHAOS_ENGINE_MODE",),\n            env_kind="choice",\n            flags=("--mode",),\n            dest="instructions_mode",\n            choices=("merge", "replace"),\n            optin=\'value\',\n            effect="How to treat existing agent instructions. merge (default): keep them and make ChaosEngine the primary driver. replace: back up, then delete them and install ChaosEngine\'s set (needs --yes when not interactive).",\n        ),\n        _opt(\n            key="instructions.placement",\n            default="top",\n            kind="choice",\n            levels="P",\n            help="Where the instruction block sits. Also CHAOS_ENGINE_INSTRUCTIONS_PLACEMENT.",\n            env=("CHAOS_ENGINE_INSTRUCTIONS_PLACEMENT",),\n            env_kind="choice",\n            flags=("--instructions-placement",),\n            dest="instructions_placement",\n            choices=("top", "bottom"),\n            optin=\'value\',\n            effect=\'Where the instruction block sits. Also CHAOS_ENGINE_INSTRUCTIONS_PLACEMENT.\',\n        ),\n        _opt(\n            key="hosts.enabled",\n            default=(),\n            kind="list",\n            levels="UPL",\n            help="Client ids to complete (comma-separated). Empty infers. Also CHAOS_ENGINE_HOST.",\n            env=("CHAOS_ENGINE_HOST",),\n            env_kind="csv",\n            flags=("--hosts",),\n            dest="hosts",\n            action="append",\n            choices=HOST_IDS,\n            optin=\'value\',\n            effect=\'Client ids to complete (comma-separated). Empty infers. Also CHAOS_ENGINE_HOST.\',\n        ),\n        _opt(\n            key="hosts.infer",\n            default=True,\n            kind="bool",\n            levels="UP",\n            help="Infer the host from the environment. --no-infer-hosts turns it off.",\n            env=("CHAOS_ENGINE_INFER_HOSTS",),\n            env_kind="bool-default-true",\n            flags=("--no-infer-hosts",),\n            dest="no_infer_hosts",\n            action="store_true",\n            flag_value=False,\n            optin=\'opt-out\',\n            effect=\'Infer the host from the environment. --no-infer-hosts turns it off.\',\n        ),\n        _opt(\n            key="hosts.portable_files",\n            default="all",\n            kind="choice",\n            levels="P",\n            help="Write portable files for all hosts, or only enabled ones.",\n            env=("CHAOS_ENGINE_PORTABLE_HOSTS",),\n            env_kind="choice",\n            flags=("--portable-hosts",),\n            dest="portable_hosts",\n            choices=("all", "enabled"),\n            optin=\'value\',\n            effect=\'Write portable files for all hosts, or only enabled ones.\',\n        ),\n        _opt(\n            key="hosts.grok.lean_skills",\n            default=False,\n            kind="bool",\n            levels="U",\n            help="Disable Grok bundled game-* and imagine skills. Also CHAOS_ENGINE_LEAN_GROK_SKILLS=1.",\n            env=("CHAOS_ENGINE_LEAN_GROK_SKILLS",),\n            env_kind="bool",\n            flags=("--lean-grok-skills",),\n            dest="lean_grok_skills",\n            action="store_true",\n            flag_value=True,\n            optin=\'opt-in\',\n            effect=\'Disable Grok bundled game-* and imagine skills. Also CHAOS_ENGINE_LEAN_GROK_SKILLS=1.\',\n        ),\n        _opt(\n            key="hosts.register_plugins",\n            default=True,\n            kind="bool",\n            levels="UL",\n            help="Register Codex and Claude plugins. --no-register-plugins turns it off.",\n            env=("CHAOS_ENGINE_REGISTER_PLUGINS",),\n            env_kind="bool-default-true",\n            flags=("--no-register-plugins",),\n            dest="no_register_plugins",\n            action="store_true",\n            flag_value=False,\n            optin=\'opt-out\',\n            effect=\'Register Codex and Claude plugins. --no-register-plugins turns it off.\',\n        ),\n        *_components(),\n        _opt(\n            key="addons.enabled",\n            default=(),\n            kind="list",\n            levels="UPL",\n            help="Optional add-on ids. Lists merge across levels. Also CHAOS_ENGINE_ADDONS.",\n            env=("CHAOS_ENGINE_ADDONS",),\n            env_kind="csv",\n            merge=True,\n            choices=ADDON_IDS,\n            optin=\'value\',\n            effect=\'Optional add-on ids. Lists merge across levels. Also CHAOS_ENGINE_ADDONS.\',\n        ),\n        _opt(\n            key="addons.auto_detect",\n            default=True,\n            kind="bool",\n            levels="P",\n            help="Detect a project pack. --no-auto-addons turns it off.",\n            env=("CHAOS_ENGINE_NO_AUTO_ADDONS",),\n            env_kind="bool-invert",\n            flags=("--no-auto-addons",),\n            dest="no_auto_addons",\n            action="store_true",\n            flag_value=False,\n            optin=\'opt-out\',\n            effect=\'Detect a project pack. --no-auto-addons turns it off.\',\n        ),\n        _opt(\n            key="packs.shaft_skills_version",\n            default="auto",\n            kind="str",\n            levels="P",\n            help="SHAFT skills tag. Also CHAOS_ENGINE_SHAFT_SKILLS_VERSION.",\n            env=("CHAOS_ENGINE_SHAFT_SKILLS_VERSION",),\n            env_kind="str",\n            flags=("--shaft-skills-version",),\n            dest="shaft_skills_version",\n            optin=\'value\',\n            effect=\'SHAFT skills tag. Also CHAOS_ENGINE_SHAFT_SKILLS_VERSION.\',\n        ),\n        _opt(\n            key="packs.post_install",\n            default=True,\n            kind="bool",\n            levels="PL",\n            help="Run the project pack postInstall. --skip-pack-post-install turns it off.",\n            env=("CHAOS_ENGINE_PACK_POST_INSTALL",),\n            env_kind="bool-default-true",\n            flags=("--skip-pack-post-install",),\n            dest="skip_pack_post_install",\n            action="store_true",\n            flag_value=False,\n            optin=\'opt-out\',\n            effect=\'Run the project pack postInstall. --skip-pack-post-install turns it off.\',\n        ),\n        _opt(\n            key="mcp.publish",\n            default=False,\n            kind="bool",\n            levels="UPL",\n            help="Publish CLI-equivalent MCP servers. Also CHAOS_ENGINE_WITH_MCP.",\n            env=("CHAOS_ENGINE_WITH_MCP",),\n            env_kind="bool",\n            flags=("--with-mcp",),\n            dest="with_mcp",\n            action="store_true",\n            flag_value=True,\n            enable_flags=("--without-mcp",),\n            enable_dest="without_mcp",\n            optin=\'opt-in\',\n            effect=\'Publish CLI-equivalent MCP servers. Also CHAOS_ENGINE_WITH_MCP.\',\n        ),\n        _opt(\n            key="mcp.servers",\n            default=(),\n            kind="list",\n            levels="UPL",\n            help="MCP server ids when publish is on. Also CHAOS_ENGINE_MCP_SERVERS.",\n            env=("CHAOS_ENGINE_MCP_SERVERS",),\n            env_kind="csv",\n            flags=("--mcp-servers",),\n            dest="mcp_servers",\n            metavar="IDS",\n            choices=MCP_SERVER_IDS,\n            optin=\'value\',\n            effect=\'MCP server ids when publish is on. Also CHAOS_ENGINE_MCP_SERVERS.\',\n        ),\n        _opt(\n            key="mcp.maven_tools.enabled",\n            default=False,\n            kind="bool",\n            levels="PL",\n            help="Install Maven Tools MCP. Also CHAOS_ENGINE_WITH_MAVEN_TOOLS.",\n            env=("CHAOS_ENGINE_WITH_MAVEN_TOOLS",),\n            env_kind="bool",\n            flags=("--with-maven-tools",),\n            dest="with_maven_tools",\n            action="store_true",\n            flag_value=True,\n            optin=\'opt-in\',\n            effect=\'Install Maven Tools MCP. Also CHAOS_ENGINE_WITH_MAVEN_TOOLS.\',\n        ),\n        _opt(\n            key="mcp.maven_tools.mode",\n            default="native",\n            kind="choice",\n            levels="UL",\n            help="Maven Tools runtime. Also CHAOS_ENGINE_MAVEN_TOOLS_MODE.",\n            env=("CHAOS_ENGINE_MAVEN_TOOLS_MODE",),\n            env_kind="choice",\n            flags=("--maven-tools-mode",),\n            dest="maven_tools_mode",\n            choices=("native", "docker"),\n            optin=\'value\',\n            effect=\'Maven Tools runtime. Also CHAOS_ENGINE_MAVEN_TOOLS_MODE.\',\n        ),\n        _opt(\n            key="provision.tools",\n            default=True,\n            kind="bool",\n            levels="UL",\n            help="Provision uv, Python, Node, and the stores. --skip-tools turns it off.",\n            env=("CHAOS_ENGINE_SKIP_TOOLS",),\n            env_kind="bool-invert",\n            flags=("--skip-tools",),\n            dest="skip_tools",\n            action="store_true",\n            flag_value=False,\n            optin=\'opt-out\',\n            effect=\'Provision uv, Python, Node, and the stores. --skip-tools turns it off.\',\n        ),\n        _opt(\n            key="provision.prerequisites",\n            default="auto",\n            kind="choice",\n            levels="UL",\n            help="Prerequisites: auto, report, skip, or provision. --skip-prerequisites selects skip.",\n            env=("CHAOS_ENGINE_PREREQUISITES",),\n            env_kind="choice",\n            flags=("--skip-prerequisites",),\n            dest="skip_prerequisites",\n            action="store_true",\n            flag_value="skip",\n            choices=("auto", "report", "skip", "provision"),\n            optin=\'value\',\n            effect=\'Prerequisites: auto, report, skip, or provision. --skip-prerequisites selects skip.\',\n        ),\n        _opt(\n            key="paths.modify_user_path",\n            default=True,\n            kind="bool",\n            levels="U",\n            help="Change the user PATH on Windows. --no-modify-path turns it off.",\n            env=("CHAOS_ENGINE_MODIFY_PATH",),\n            env_kind="bool-default-true",\n            flags=("--no-modify-path",),\n            dest="no_modify_path",\n            action="store_true",\n            flag_value=False,\n            optin=\'opt-out\',\n            effect=\'Change the user PATH on Windows. --no-modify-path turns it off.\',\n        ),\n        _opt(\n            key="paths.bin_dir",\n            default="",\n            kind="path",\n            levels="U",\n            help="Shim directory. Also CHAOS_ENGINE_SHIM_DIR. Empty uses the platform default.",\n            env=("CHAOS_ENGINE_SHIM_DIR",),\n            env_kind="str",\n            flags=("--bin-dir",),\n            dest="bin_dir",\n            metavar="DIR",\n            optin=\'value\',\n            effect=\'Shim directory. Also CHAOS_ENGINE_SHIM_DIR. Empty uses the platform default.\',\n        ),\n        _opt(\n            key="paths.cache_dir",\n            default="",\n            kind="path",\n            levels="U",\n            help="Download cache directory. Also CHAOS_ENGINE_CACHE_DIR.",\n            env=("CHAOS_ENGINE_CACHE_DIR",),\n            env_kind="str",\n            optin=\'value\',\n            effect=\'Download cache directory. Also CHAOS_ENGINE_CACHE_DIR.\',\n        ),\n        _opt(\n            key="paths.data_dir",\n            default="",\n            kind="path",\n            levels="U",\n            help="User data directory. Also CHAOS_ENGINE_USER_DIR.",\n            env=("CHAOS_ENGINE_USER_DIR",),\n            env_kind="str",\n            optin=\'value\',\n            effect=\'User data directory. Also CHAOS_ENGINE_USER_DIR.\',\n        ),\n        _opt(\n            key="cache.max_mb",\n            default=0,\n            kind="int",\n            levels="U",\n            help="Download cache cap in MiB. 0 is unlimited. Eviction is not active.",\n            env=("CHAOS_ENGINE_CACHE_MAX_MB",),\n            env_kind="int",\n            optin=\'value\',\n            effect=\'Download cache cap in MiB. 0 is unlimited. Eviction is not active.\',\n        ),\n        _opt(\n            key="edits.policy",\n            default="copy-aside",\n            kind="choice",\n            levels="UPL",\n            help="copy-aside keeps edited owned files. refuse exits before replacing them (--keep-edits).",\n            env=("CHAOS_ENGINE_KEEP_EDITS",),\n            env_kind="keep-edits",\n            flags=("--keep-edits",),\n            dest="keep_edits",\n            action="store_true",\n            flag_value="refuse",\n            choices=("copy-aside", "refuse"),\n            optin=\'value\',\n            effect=\'copy-aside keeps edited owned files. refuse exits before replacing them (--keep-edits).\',\n        ),\n        _opt(\n            key="backups.keep",\n            default=20,\n            kind="int",\n            levels="UP",\n            help="How many backup stamps to keep. 0 is unlimited.",\n            env=("CHAOS_ENGINE_BACKUP_KEEP",),\n            env_kind="int",\n            flags=("--backup-keep",),\n            dest="backup_keep",\n            metavar="N",\n            optin=\'value\',\n            effect=\'How many backup stamps to keep. 0 is unlimited.\',\n        ),\n        _opt(\n            key="git_hooks.secret_guard",\n            default=True,\n            kind="bool",\n            levels="UPL",\n            help="Wire the secret guard into git hooks. --no-secret-guard turns it off.",\n            env=("CHAOS_ENGINE_SECRET_GUARD",),\n            env_kind="bool-default-true",\n            flags=("--no-secret-guard",),\n            dest="no_secret_guard",\n            action="secret_guard_off",\n            flag_value=False,\n            optin=\'opt-out\',\n            effect=\'Wire the secret guard into git hooks. --no-secret-guard turns it off.\',\n        ),\n        _opt(\n            key="locks.project_wait_seconds",\n            default=30,\n            kind="int",\n            levels="U",\n            help="Seconds to wait for the project lock (1-600). Also CHAOS_ENGINE_LOCK_WAIT_SECONDS.",\n            env=("CHAOS_ENGINE_LOCK_WAIT_SECONDS",),\n            env_kind="int",\n            optin=\'value\',\n            effect=\'Seconds to wait for the project lock (1-600). Also CHAOS_ENGINE_LOCK_WAIT_SECONDS.\',\n        ),\n        _opt(\n            key="hooks.guard_wait_ms",\n            default=60000,\n            kind="int",\n            levels="UP",\n            help="Guard wait in milliseconds (0-600000). Also CHAOS_ENGINE_GUARD_WAIT_MS.",\n            env=("CHAOS_ENGINE_GUARD_WAIT_MS",),\n            env_kind="int",\n            optin=\'value\',\n            effect=\'Guard wait in milliseconds (0-600000). Also CHAOS_ENGINE_GUARD_WAIT_MS.\',\n        ),\n        _opt(\n            key="stores.schedule",\n            default=True,\n            kind="bool",\n            levels="U",\n            help="Install the daily store-refresh timer. --no-store-schedule turns it off.",\n            env=("CHAOS_ENGINE_STORE_SCHEDULE",),\n            env_kind="bool-default-true",\n            flags=("--no-store-schedule",),\n            dest="no_store_schedule",\n            action="store_true",\n            flag_value=False,\n            optin=\'opt-out\',\n            effect=\'Install the daily store-refresh timer. --no-store-schedule turns it off.\',\n        ),\n        _opt(\n            key="stores.schedule_at",\n            default="03:15",\n            kind="str",\n            levels="U",\n            help="Daily refresh clock time HH:MM. Also CHAOS_ENGINE_STORE_SCHEDULE_AT.",\n            env=("CHAOS_ENGINE_STORE_SCHEDULE_AT",),\n            env_kind="str",\n            optin=\'value\',\n            effect=\'Daily refresh clock time HH:MM. Also CHAOS_ENGINE_STORE_SCHEDULE_AT.\',\n        ),\n        _opt(\n            key="stores.refresh_on_session",\n            default=True,\n            kind="bool",\n            levels="UL",\n            help="Refresh a stale store when a session starts. CHAOS_ENGINE_STORE_REFRESH=0 turns it off.",\n            env=("CHAOS_ENGINE_STORE_REFRESH",),\n            env_kind="bool-default-true",\n            optin=\'opt-out\',\n            effect=\'Refresh a stale store when a session starts. CHAOS_ENGINE_STORE_REFRESH=0 turns it off.\',\n        ),\n        _opt(\n            key="stores.stall_seconds",\n            default=120,\n            kind="int",\n            levels="U",\n            help="Store-stall timeout in seconds. Also CHAOS_ENGINE_STALL_SECONDS.",\n            env=("CHAOS_ENGINE_STALL_SECONDS",),\n            env_kind="int",\n            optin=\'value\',\n            effect=\'Store-stall timeout in seconds. Also CHAOS_ENGINE_STALL_SECONDS.\',\n        ),\n        _opt(\n            key="stores.graphify.extra_ignore",\n            default=(),\n            kind="list",\n            levels="P",\n            help="Extra Graphify ignore patterns. Merged with the harness ignores; it cannot remove them.",\n            merge=True,\n            optin=\'value\',\n            effect=\'Extra Graphify ignore patterns. Merged with the harness ignores; it cannot remove them.\',\n        ),\n        _opt(\n            key="stores.mempalace.mine",\n            default="",\n            kind="str",\n            levels="UP",\n            help="MemPalace mine mode. Also CHAOS_ENGINE_MEMPALACE_MINE.",\n            env=("CHAOS_ENGINE_MEMPALACE_MINE",),\n            env_kind="str",\n            optin=\'value\',\n            effect=\'MemPalace mine mode. Also CHAOS_ENGINE_MEMPALACE_MINE.\',\n        ),\n        _opt(\n            key="stores.mempalace.full",\n            default="",\n            kind="str",\n            levels="UP",\n            help="MemPalace full mine. Also CHAOS_ENGINE_MEMPALACE_FULL.",\n            env=("CHAOS_ENGINE_MEMPALACE_FULL",),\n            env_kind="str",\n            optin=\'value\',\n            effect=\'MemPalace full mine. Also CHAOS_ENGINE_MEMPALACE_FULL.\',\n        ),\n        _opt(\n            key="stores.mempalace.collection",\n            default="",\n            kind="str",\n            levels="UP",\n            help="MemPalace collection. Also CHAOS_ENGINE_MEMPALACE_COLLECTION.",\n            env=("CHAOS_ENGINE_MEMPALACE_COLLECTION",),\n            env_kind="str",\n            optin=\'value\',\n            effect=\'MemPalace collection. Also CHAOS_ENGINE_MEMPALACE_COLLECTION.\',\n        ),\n        _opt(\n            key="session.resume_stale_days",\n            default=7,\n            kind="int",\n            levels="U",\n            help="Days before a session resume is stale. Also CHAOS_ENGINE_RESUME_STALE_DAYS.",\n            env=("CHAOS_ENGINE_RESUME_STALE_DAYS",),\n            env_kind="int",\n            optin=\'value\',\n            effect=\'Days before a session resume is stale. Also CHAOS_ENGINE_RESUME_STALE_DAYS.\',\n        ),\n        _opt(\n            key="ui.interactive",\n            default=False,\n            kind="bool",\n            levels="U",\n            help="Ask before each install operation.",\n            flags=("--interactive",),\n            dest="interactive",\n            action="store_true",\n            flag_value=True,\n            optin=\'opt-in\',\n            effect=\'Ask before each install operation.\',\n        ),\n        _opt(\n            key="ui.verbosity",\n            default="normal",\n            kind="choice",\n            levels="U",\n            help="quiet, normal, or verbose.",\n            choices=("quiet", "normal", "verbose"),\n            flags=("-q", "--quiet"),\n            dest="quiet",\n            action="store_true",\n            flag_value="quiet",\n            enable_flags=("--verbose",),\n            enable_dest="verbose",\n            optin=\'value\',\n            effect=\'quiet, normal, or verbose.\',\n        ),\n        _opt(\n            key="ui.color",\n            default="auto",\n            kind="choice",\n            levels="U",\n            help="Colour mode. NO_COLOR and --no-color win over always. Also CHAOS_ENGINE_COLOR.",\n            env=("CHAOS_ENGINE_COLOR",),\n            env_kind="choice",\n            flags=("--color",),\n            dest="color",\n            choices=("auto", "always", "never"),\n            optin=\'value\',\n            effect=\'Colour mode. NO_COLOR and --no-color win over always. Also CHAOS_ENGINE_COLOR.\',\n        ),\n        _opt(\n            key="ui.ascii",\n            default=False,\n            kind="bool",\n            levels="U",\n            help="Force ASCII glyphs. Also CHAOS_ENGINE_ASCII=1.",\n            env=("CHAOS_ENGINE_ASCII",),\n            env_kind="bool",\n            flags=("--ascii",),\n            dest="ascii",\n            action="store_true",\n            flag_value=True,\n            optin=\'opt-in\',\n            effect=\'Force ASCII glyphs. Also CHAOS_ENGINE_ASCII=1.\',\n        ),\n        _opt(\n            key="overlay.path",\n            default=".chaos-engine-user",\n            kind="str",\n            levels="UP",\n            help="User-owned overlay directory. Created only when missing.",\n            optin="value",\n            effect="User-owned overlay directory. Created only when missing.",\n        ),\n        _opt(\n            key="overlay.commit",\n            default=False,\n            kind="bool",\n            levels="UP",\n            help="Commit the user overlay. Default false gitignores it.",\n            optin="opt-in",\n            effect="Commit the user overlay. Default false gitignores it.",\n        ),\n        _opt(\n            key="overlay.vault_mode",\n            default=True,\n            kind="bool",\n            levels="UP",\n            help="Enable Obsidian-compatible raw/ + wiki/ knowledge vault and immutability guardrails (#635).",\n            optin="opt-out",\n            effect="Enable Obsidian-compatible raw/ + wiki/ knowledge vault and immutability guardrails (#635).",\n        ),\n        _opt(\n            key="freshness.maxAgeDays",\n            default=30,\n            kind="int",\n            levels="UP",\n            help="Days before an explore fact is stale. Default 30.",\n            optin="value",\n            effect="Days before an explore fact is stale. Default 30.",\n        ),\n        _opt(\n            key="plan.sticky_comment",\n            default=False,\n            kind="bool",\n            levels="P",\n            help="Mirror tool.py plan into one GitHub comment. Off unless the owner sets this.",\n            dest="plan_sticky_comment",\n            optin="opt-in",\n            effect="Mirror tool.py plan into one GitHub comment. Off unless the owner sets this.",\n        ),\n        _opt(\n            key="plan.sticky_checklist",\n            default=True,\n            kind="bool",\n            levels="UPL",\n            help="Write the live checklist projection. On unless CHAOS_ENGINE_STICKY_CHECKLIST=0.",\n            env=("CHAOS_ENGINE_STICKY_CHECKLIST",),\n            env_kind="bool",\n            dest="plan_sticky_checklist",\n            optin="opt-out",\n            effect="Write the live checklist projection. On unless CHAOS_ENGINE_STICKY_CHECKLIST=0.",\n        ),\n        _opt(\n            key="plan.auto_pane",\n            default=True,\n            kind="bool",\n            levels="UPL",\n            help="Open a plan watch pane in tmux, zellij, or Windows Terminal. CHAOS_ENGINE_PLAN_AUTO_PANE=0 disables it.",\n            env=("CHAOS_ENGINE_PLAN_AUTO_PANE",),\n            env_kind="bool",\n            dest="plan_auto_pane",\n            optin="opt-out",\n            effect="Open a plan watch pane in tmux, zellij, or Windows Terminal. CHAOS_ENGINE_PLAN_AUTO_PANE=0 disables it.",\n        ),\n        _opt(\n            key="plan.pane_mode",\n            default="auto",\n            kind="choice",\n            levels="UPL",\n            help="Plan pane mode: auto, bottom, split-only, window, or off.",\n            env=("CHAOS_ENGINE_PLAN_PANE_MODE",),\n            env_kind="str",\n            dest="plan_pane_mode",\n            choices=("auto", "bottom", "split-only", "window", "off"),\n            optin="value",\n            effect="Plan pane mode: auto, bottom, split-only, window, or off.",\n        ),\n        _opt(key="dry_run", default=False, kind="bool", levels="", help="Print the plan and write nothing.", flags=("-n", "--dry-run"), dest="dry_run", action="store_true", flag_value=True, cli_only=True, optin=\'opt-in\', effect=\'Print the plan and write nothing.\'),\n        _opt(key="yes", default=False, kind="bool", levels="", help="Do not prompt. CI=1 and a non-interactive stdin imply this.", flags=("--yes", "--no-input"), dest="no_input", action="store_true", flag_value=True, cli_only=True, optin=\'opt-in\', effect=\'Do not prompt. CI=1 and a non-interactive stdin imply this.\'),\n        _opt(key="json", default=False, kind="bool", levels="", help="One JSON document on stdout.", flags=("--json",), dest="json", action="store_true", flag_value=True, cli_only=True, optin=\'opt-in\', effect=\'One JSON document on stdout.\'),\n        _opt(key="if_changed", default=False, kind="bool", levels="", help="No-op when the installed overlay already matches the source.", flags=("--if-changed",), dest="if_changed", action="store_true", flag_value=True, cli_only=True, optin=\'opt-in\', effect=\'No-op when the installed overlay already matches the source.\'),\n        _opt(key="force", default=False, kind="bool", levels="", help="Replace edited CE-owned files without copying them. This is not --mode replace.", flags=("--force",), dest="force", action="store_true", flag_value=True, cli_only=True, optin=\'opt-in\', effect=\'Replace edited CE-owned files without copying them. This is not --mode replace.\'),\n        _opt(key="include_local", default=False, kind="bool", levels="", help="With --mode replace, also remove personal *.local files.", flags=("--include-local",), dest="include_local", action="store_true", flag_value=True, cli_only=True, optin=\'opt-in\', effect=\'With --mode replace, also remove personal *.local files.\'),\n        _opt(key="allow_dirty", default=False, kind="bool", levels="", help="With --mode replace, allow uncommitted changes to instruction files.", flags=("--allow-dirty",), dest="allow_dirty", action="store_true", flag_value=True, cli_only=True, optin=\'opt-in\', effect=\'With --mode replace, allow uncommitted changes to instruction files.\'),\n        _opt(key="force_replace_source_tree", default=False, kind="bool", levels="", help="Allow --mode replace in the ChaosEngine or SHAFT_ENGINE source tree.", flags=("--force-replace-source-tree",), dest="force_replace_source_tree", action="store_true", flag_value=True, cli_only=True, optin=\'opt-in\', effect=\'Allow --mode replace in the ChaosEngine or SHAFT_ENGINE source tree.\'),\n        _opt(key="no_user_hooks", default=False, kind="bool", levels="", help="Install user-level instructions and the skill, but no guard hooks.", flags=("--no-user-hooks",), dest="no_user_hooks", action="store_true", flag_value=True, cli_only=True, optin=\'opt-in\', effect=\'Install user-level instructions and the skill, but no guard hooks.\'),\n        _opt(key="user_layer.hosts", default=(), kind="list", levels="U", help="Hosts to wire at user level. Also CHAOS_ENGINE_USER_HOSTS.", env=("CHAOS_ENGINE_USER_HOSTS",), env_kind="csv", flags=("--user-hosts",), dest="user_hosts", action="append", choices=HOST_IDS, optin=\'value\', effect=\'Hosts to wire at user level. Also CHAOS_ENGINE_USER_HOSTS.\'),\n        _opt(key="user_layer.hooks", default=(), kind="list", levels="U", help="Hosts to wire hooks for at user level, or none. Also CHAOS_ENGINE_USER_HOOKS.", env=("CHAOS_ENGINE_USER_HOOKS",), env_kind="csv", flags=("--user-hooks",), dest="user_hooks", action="append", choices=(*HOST_IDS, "none"), optin=\'value\', effect=\'Hosts to wire hooks for at user level, or none. Also CHAOS_ENGINE_USER_HOOKS.\'),\n        _opt(key="identity.policy", default="degrade", kind="choice", levels="UPL", help="Weak-identity hook policy: degrade or strict.", env=("CHAOS_ENGINE_IDENTITY_POLICY",), env_kind="str", dest="identity_policy", choices=("degrade", "strict"), optin=\'value\', effect=\'Weak-identity hook policy: degrade (default at user scope) or strict.\'),\n        _opt(key="hooks.disable_requires_owner_code", default=False, kind="bool", levels="UP", help="Require owner confirmation code before `hooks disable` runs.", env=("CHAOS_ENGINE_HOOKS_DISABLE_OWNER_CODE",), env_kind="bool", dest="hooks_disable_owner_code", optin=\'opt-in\', effect=\'Require owner confirmation code before `tool.py hooks disable` runs.\'),\n        _opt(key="plan.pane_position", default="bottom", kind="choice", levels="UPL", help="Pinned plan edge: bottom, top, right, or left.", env=("CHAOS_ENGINE_PLAN_PANE_POSITION",), env_kind="str", dest="plan_pane_position", choices=("bottom", "top", "right", "left"), optin="value", effect="Pinned plan edge (bottom default, top, right, left)."),\n        _opt(key="plan.pane_rows", default=10, kind="int", levels="UPL", help="Initial rows for bottom/top plan pane (4-40, 0 auto).", env=("CHAOS_ENGINE_PLAN_PANE_ROWS",), env_kind="int", dest="plan_pane_rows", optin="value", effect="Initial rows for bottom/top plan pane (4-40, 0 auto)."),\n        _opt(key="plan.pane_size", default=0, kind="int", levels="UPL", help="Plan pane rows (bottom/top) or cols (right/left); 0 auto.", env=("CHAOS_ENGINE_PLAN_PANE_SIZE",), env_kind="int", dest="plan_pane_size", optin="value", effect="Plan pane rows or cols (0 auto-sizes 10r / 40c)."),\n        _opt(key="git.branch_prefixes", default=("ChaosEngine/",), kind="list", levels="PL", help="Allowed branch prefixes for agentic PRs (default: ChaosEngine/).", env=("CHAOS_ENGINE_BRANCH_PREFIXES",), env_kind="csv", optin="value", effect="Allowed branch prefixes for agentic PRs (default: ChaosEngine/)."),\n        _opt(key="git.promotion_branches", default=(), kind="list", levels="PL", help="Release/promotion branch names exempt from PR prefix & lighter body checks.", env=("CHAOS_ENGINE_PROMOTION_BRANCHES",), env_kind="csv", optin="value", effect="Release/promotion branches exempt from PR prefix & lighter body checks."),\n    ]\n    return tuple(rows)\n\n\nCATALOG: tuple[InstallOption, ...] = build_catalog()\nBY_KEY = {row.key: row for row in CATALOG}\n\n\nclass _SecretGuardOff(argparse.Action):\n    """``--no-secret-guard`` matches ``CHAOS_ENGINE_SECRET_GUARD=0``."""\n\n    def __call__(self, parser, namespace, values, option_string=None):\n        setattr(namespace, self.dest, True)\n        os.environ["CHAOS_ENGINE_SECRET_GUARD"] = "0"\n\n\ndef add_install_flags(parser: argparse.ArgumentParser, *, entry: str) -> None:\n    """Add the shared install flags. ``entry`` is ``bootstrap`` or ``install``."""\n    del entry  # both entries receive the same shared set\n    mcp = parser.add_mutually_exclusive_group()\n    for row in CATALOG:\n        if row.key == "mcp.publish":\n            _add_row(mcp, row)\n            continue\n        if row.flags or row.enable_flags:\n            _add_row(parser, row)\n    parser.add_argument(\n        "--config",\n        dest="config_path",\n        default=None,\n        help="Read this file instead of the user config.toml.",\n    )\n    parser.add_argument("--source", type=Path, default=None, help="Local ChaosEngine source tree.")\n    parser.add_argument("--commit", default=None, help="40-hex source pin.")\n    parser.add_argument("--no-color", action="store_true", help="Disable ANSI color. In-place redraw stays on a TTY.")\n    parser.add_argument("--no-hyperlinks", action="store_true", help="Do not emit OSC 8 hyperlinks.")\n    parser.add_argument(\n        "--copy-prompt",\n        action="store_true",\n        help="Copy the failure prompt on a local TTY (CHAOS_ENGINE_COPY_PROMPT=1).",\n    )\n    parser.add_argument("--allow-non-project", action="store_true", help="Allow project-scope install without git/markers.")\n    parser.add_argument("--allow-downgrade", action="store_true", help="Allow installing older version over newer.")\n    parser.add_argument("--keep-backup", action="store_true", help="Keep backup directory after success.")\n    parser.add_argument("--overwrite-edits", action="store_true", help="Overwrite user-edited ChaosEngine files.")\n\n\ndef _add_row(parser: argparse.ArgumentParser, row: InstallOption) -> None:\n    if row.flags:\n        kwargs: dict[str, object] = {"dest": row.dest, "help": row.help}\n        if row.action == "store_true":\n            kwargs["action"] = "store_true"\n        elif row.action == "append":\n            kwargs["action"] = "append"\n            kwargs["default"] = None\n        elif row.action == "secret_guard_off":\n            kwargs["action"] = _SecretGuardOff\n            kwargs["nargs"] = 0\n            kwargs["default"] = False\n        elif row.choices:\n            kwargs["choices"] = row.choices\n            kwargs["default"] = None\n        else:\n            kwargs["default"] = None\n        if row.dest == "from_bundle":\n            kwargs["type"] = Path\n        if row.metavar:\n            kwargs["metavar"] = row.metavar\n        parser.add_argument(*row.flags, **kwargs)\n    if row.enable_flags and row.key != "mcp.publish":\n        parser.add_argument(\n            *row.enable_flags,\n            dest=row.enable_dest,\n            action="store_true",\n            help=row.help,\n        )\n    elif row.enable_flags and row.key == "mcp.publish":\n        parser.add_argument(\n            *row.enable_flags,\n            dest=row.enable_dest,\n            action="store_true",\n            help="Withdraw a previous --with-mcp opt-in.",\n        )\n\n\ndef flag_strings(parser: argparse.ArgumentParser) -> set[str]:\n    """Option strings registered on ``parser``, including compressed flags."""\n    found: set[str] = set()\n    for action in parser._actions:\n        found.update(action.option_strings)\n        group_actions = getattr(action, "_group_actions", None)\n        if group_actions:\n            for child in group_actions:\n                found.update(child.option_strings)\n    return found\n', 'ce_install_config': '"""Layered installer config: flag, env, project-local, project, user, default.\n\nFiles are TOML (``tomllib``). A missing file changes nothing. A file level\napplies a key only when that level\'s letter is in the catalog row (``U`` user,\n``P`` project, ``L`` project-local). ``replace`` for ``instructions.mode`` is\nrefused from every file before that skip. CLI-only keys in a file are ignored\nwith a warning.\n"""\n\nfrom __future__ import annotations\n\nimport json\nimport os\nimport sys\nfrom dataclasses import dataclass, field\nfrom pathlib import Path\n\ntry:\n    from runtime.install_options import (\n        BY_KEY,\n        CATALOG,\n        CLI_ONLY_KEYS,\n        COMPONENT_NAMES,\n        HOST_ALIASES,\n        HOST_IDS,\n        MERGE_LIST_KEYS,\n        SECRET_KEY,\n        InstallOption,\n    )\n    from runtime.user_paths import (\n        cache_dir,\n        config_dir,\n        data_dir,\n        legacy_config_dir,\n        legacy_data_dir,\n        legacy_state_dir,\n        prefer_existing,\n        state_dir,\n    )\nexcept ImportError:  # executed from the stage-1 bootstrap embed\n    from ce_install_options import (  # type: ignore\n        BY_KEY,\n        CATALOG,\n        CLI_ONLY_KEYS,\n        COMPONENT_NAMES,\n        HOST_ALIASES,\n        HOST_IDS,\n        MERGE_LIST_KEYS,\n        SECRET_KEY,\n        InstallOption,\n    )\n    from ce_user_paths import (  # type: ignore\n        cache_dir,\n        config_dir,\n        data_dir,\n        legacy_config_dir,\n        legacy_data_dir,\n        legacy_state_dir,\n        prefer_existing,\n        state_dir,\n    )\n\n\nclass ConfigError(ValueError):\n    """A config file cannot be applied. ``code`` is the stable token."""\n\n    def __init__(self, code: str, detail: str) -> None:\n        self.code = code\n        super().__init__(f"{code} {detail}")\n\n\n@dataclass\nclass Resolved:\n    values: dict[str, object]\n    sources: dict[str, str]\n    warnings: list[str] = field(default_factory=list)\n\n    def to_show(self) -> dict[str, object]:\n        keys = []\n        for row in CATALOG:\n            keys.append(\n                {\n                    "key": row.key,\n                    "value": _jsonable(self.values[row.key]),\n                    "source": self.sources[row.key],\n                }\n            )\n        return {"keys": keys, "warnings": list(self.warnings)}\n\n\ndef user_config_path(explicit: Path | None = None, environ: dict[str, str] | None = None) -> Path:\n    if explicit is not None:\n        return Path(explicit)\n    if environ is not None:\n        override = environ.get("CHAOS_ENGINE_CONFIG_HOME", "").strip()\n        if override:\n            return Path(os.path.expandvars(os.path.expanduser(override))) / "config.toml"\n    return config_dir() / "config.toml"\n\n\ndef project_config_path(project: Path) -> Path:\n    return Path(project) / ".chaos-engine.toml"\n\n\ndef local_config_path(project: Path) -> Path:\n    return Path(project) / ".chaos-engine.local.toml"\n\ndef state_config_path(project: Path) -> Path:\n    return Path(project) / ".chaos-engine-state" / "config.json"\n\n\ndef _jsonable(value: object) -> object:\n    if isinstance(value, tuple):\n        return list(value)\n    return value\n\n\ndef _flatten(document: dict, prefix: str = "") -> dict[str, object]:\n    flat: dict[str, object] = {}\n    for key, value in document.items():\n        name = f"{prefix}.{key}" if prefix else str(key)\n        if isinstance(value, dict):\n            flat.update(_flatten(value, name))\n        else:\n            flat[name] = value\n    return flat\n\n\ndef _read_toml(path: Path) -> dict[str, object]:\n    import tomllib\n\n    raw = path.read_bytes()\n    if raw.startswith(b"\\xef\\xbb\\xbf"):\n        raw = raw[3:]\n    try:\n        text = raw.decode("utf-8")\n    except UnicodeDecodeError as error:\n        raise ConfigError("CE_CONFIG_INVALID", f"{path}:file") from error\n    try:\n        loaded = tomllib.loads(text)\n    except tomllib.TOMLDecodeError as error:\n        raise ConfigError("CE_CONFIG_INVALID", f"{path}:file") from error\n    if not isinstance(loaded, dict):\n        raise ConfigError("CE_CONFIG_INVALID", f"{path}:file")\n    return loaded\n\n\ndef _truthy(value: str) -> bool | None:\n    token = value.strip().casefold()\n    if token in {"1", "true", "yes", "on"}:\n        return True\n    if token in {"0", "false", "no", "off"}:\n        return False\n    return None\n\n\ndef _csv(value: str) -> tuple[str, ...]:\n    return tuple(part.strip() for part in value.split(",") if part.strip())\n\n\ndef _check_secret(key: str, path: Path) -> None:\n    if key in BY_KEY or key == "schema":\n        return\n    if key == "network.ca_bundle":\n        return\n    leaf = key.rsplit(".", 1)[-1]\n    if SECRET_KEY.search(leaf) or SECRET_KEY.search(key):\n        raise ConfigError("CE_CONFIG_SECRET", f"{path}:{key}")\n\n\ndef _coerce(row: InstallOption, value: object, path: Path) -> object:\n    if row.kind == "bool":\n        if isinstance(value, bool):\n            return value\n        raise ConfigError("CE_CONFIG_INVALID", f"{path}:{row.key}")\n    if row.kind == "int":\n        if isinstance(value, bool) or not isinstance(value, int):\n            raise ConfigError("CE_CONFIG_INVALID", f"{path}:{row.key}")\n        if row.key == "locks.project_wait_seconds" and not 1 <= value <= 600:\n            raise ConfigError("CE_CONFIG_INVALID", f"{path}:{row.key}")\n        if row.key == "hooks.guard_wait_ms" and not 0 <= value <= 600_000:\n            raise ConfigError("CE_CONFIG_INVALID", f"{path}:{row.key}")\n        if value < 0:\n            raise ConfigError("CE_CONFIG_INVALID", f"{path}:{row.key}")\n        return value\n    if row.kind in {"str", "path"}:\n        if not isinstance(value, str):\n            raise ConfigError("CE_CONFIG_INVALID", f"{path}:{row.key}")\n        if row.kind == "path" and value.strip():\n            return str(Path(os.path.expandvars(os.path.expanduser(value))))\n        return value\n    if row.kind == "choice":\n        if not isinstance(value, str) or (row.choices and value not in row.choices):\n            raise ConfigError("CE_CONFIG_INVALID", f"{path}:{row.key}")\n        return value\n    if row.kind == "list":\n        if not isinstance(value, list) or not all(isinstance(item, str) for item in value):\n            raise ConfigError("CE_CONFIG_INVALID", f"{path}:{row.key}")\n        items = (\n            [HOST_ALIASES.get(item.casefold(), item.casefold()) for item in value]\n            if row.choices == HOST_IDS\n            else list(value)\n        )\n        if row.choices:\n            unknown = [item for item in items if item not in row.choices]\n            if unknown:\n                raise ConfigError("CE_CONFIG_INVALID", f"{path}:{row.key}")\n        return tuple(items)\n    raise ConfigError("CE_CONFIG_INVALID", f"{path}:{row.key}")\n\n\ndef _load_file(path: Path, *, source: str, warnings: list[str]) -> dict[str, tuple[object, str]]:\n    if not path.is_file():\n        return {}\n    try:\n        if path.is_symlink():\n            raise ConfigError("CE_CONFIG_INVALID", f"{path}:file")\n    except OSError as error:\n        raise ConfigError("CE_CONFIG_INVALID", f"{path}:file") from error\n    document = _read_toml(path)\n    schema = document.get("schema", 1)\n    if schema != 1:\n        raise ConfigError("CE_CONFIG_INVALID", f"{path}:schema")\n    flat = _flatten(document)\n    found: dict[str, tuple[object, str]] = {}\n    for key, value in flat.items():\n        if key == "schema":\n            continue\n        _check_secret(key, path)\n        if key in CLI_ONLY_KEYS or (key in BY_KEY and BY_KEY[key].cli_only):\n            warnings.append(f"ignored cli-only key {key} in {source}")\n            continue\n        row = BY_KEY.get(key)\n        if row is None:\n            warnings.append(f"ignored unknown key {key} in {source}")\n            continue\n        coerced = _coerce(row, value, path)\n        if key == "instructions.mode" and coerced == "replace":\n            raise ConfigError("CE_CONFIG_REPLACE_FROM_FILE", f"{path}:{key}")\n        letter = {"user": "U", "project": "P", "project-local": "L"}.get(source)\n        if letter is not None and letter not in row.levels:\n            warnings.append(f"ignored {key} in {source}; level {letter} is not allowed")\n            continue\n        found[key] = (coerced, source)\n    return found\n\n\ndef _load_state_json(path: Path, *, warnings: list[str]) -> dict[str, tuple[object, str]]:\n    if not path.is_file():\n        return {}\n    try:\n        if path.is_symlink():\n            raise ConfigError("CE_CONFIG_INVALID", f"{path}:file")\n        document = json.loads(path.read_text(encoding="utf-8"))\n    except ConfigError:\n        raise\n    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:\n        raise ConfigError("CE_CONFIG_INVALID", f"{path}:file") from error\n    if not isinstance(document, dict):\n        raise ConfigError("CE_CONFIG_INVALID", f"{path}:file")\n    schema = document.get("schema", 1)\n    if schema != 1:\n        raise ConfigError("CE_CONFIG_INVALID", f"{path}:schema")\n    flat = _flatten(document)\n    found: dict[str, tuple[object, str]] = {}\n    for key, value in flat.items():\n        if key == "schema":\n            continue\n        _check_secret(key, path)\n        if key in CLI_ONLY_KEYS or (key in BY_KEY and BY_KEY[key].cli_only):\n            warnings.append(f"ignored cli-only key {key} in project-state")\n            continue\n        row = BY_KEY.get(key)\n        if row is None:\n            warnings.append(f"ignored unknown key {key} in project-state")\n            continue\n        coerced = _coerce(row, value, path)\n        if key == "instructions.mode" and coerced == "replace":\n            raise ConfigError("CE_CONFIG_REPLACE_FROM_FILE", f"{path}:{key}")\n        if "L" not in row.levels and "P" not in row.levels:\n            warnings.append(f"ignored {key} in project-state; level L is not allowed")\n            continue\n        found[key] = (coerced, "project-state")\n    return found\n\ndef _marker_layers(project: Path) -> dict[str, tuple[object, str]]:\n    found: dict[str, tuple[object, str]] = {}\n    root = Path(project)\n    mcp = root / ".chaos-engine-state" / "with-mcp"\n    if mcp.is_file():\n        found["mcp.publish"] = (True, f"marker:{mcp.as_posix()}")\n    consumer = root / ".chaos-engine-state" / "consumer-mode"\n    if consumer.is_file():\n        found["install.git_visibility"] = ("excluded", f"marker:{consumer.as_posix()}")\n    bundle = root / ".chaos-engine-state" / "bundle-options.json"\n    if bundle.is_file():\n        try:\n            document = json.loads(bundle.read_text(encoding="utf-8"))\n        except (OSError, json.JSONDecodeError):\n            document = None\n        enabled = document.get("enabled") if isinstance(document, dict) else None\n        if isinstance(enabled, dict):\n            for name in COMPONENT_NAMES:\n                if name in enabled and enabled[name] is False:\n                    found[f"components.{name}"] = (False, f"marker:{bundle.as_posix()}")\n    return found\n\n\ndef _env_value(row: InstallOption, environ: dict[str, str]) -> object | None:\n    if not row.env or not row.env_kind:\n        return None\n    raw = environ.get(row.env[0])\n    if raw is None or raw.strip() == "":\n        return None\n    if row.env_kind == "str":\n        return raw.strip()\n    if row.env_kind == "bool":\n        parsed = _truthy(raw)\n        if parsed is None:\n            raise ConfigError("CE_CONFIG_INVALID", f"env:{row.env[0]}")\n        return parsed\n    if row.env_kind == "bool-default-true":\n        parsed = _truthy(raw)\n        if parsed is None:\n            raise ConfigError("CE_CONFIG_INVALID", f"env:{row.env[0]}")\n        return parsed\n    if row.env_kind == "bool-invert":\n        parsed = _truthy(raw)\n        if parsed is None:\n            raise ConfigError("CE_CONFIG_INVALID", f"env:{row.env[0]}")\n        return not parsed\n    if row.env_kind == "consumer":\n        parsed = _truthy(raw)\n        if parsed is None:\n            raise ConfigError("CE_CONFIG_INVALID", f"env:{row.env[0]}")\n        return "excluded" if parsed else "tracked"\n    if row.env_kind == "csv":\n        return _csv(raw)\n    if row.env_kind == "int":\n        try:\n            return int(raw.strip())\n        except ValueError as error:\n            raise ConfigError("CE_CONFIG_INVALID", f"env:{row.env[0]}") from error\n    if row.env_kind == "choice":\n        if row.choices and raw.strip() not in row.choices:\n            raise ConfigError("CE_CONFIG_INVALID", f"env:{row.env[0]}")\n        return raw.strip()\n    if row.env_kind == "keep-edits":\n        parsed = _truthy(raw)\n        if parsed is None:\n            raise ConfigError("CE_CONFIG_INVALID", f"env:{row.env[0]}")\n        return "refuse" if parsed else "copy-aside"\n    return None\n\n\ndef _cli_value(row: InstallOption, args: object) -> object | None:\n    if args is None or not row.dest:\n        return None\n    if row.action == "append":\n        raw = getattr(args, row.dest, None)\n        if not raw:\n            return None\n        parts: list[str] = []\n        for item in raw:\n            parts.extend(_csv(str(item)))\n        return tuple(parts)\n    if row.action in {"store_true", "secret_guard_off"}:\n        if getattr(args, row.dest, False):\n            return row.flag_value\n        if row.enable_dest and getattr(args, row.enable_dest, False):\n            if row.kind == "bool":\n                return True if row.flag_value is False else False\n            if row.kind == "choice" and row.key == "ui.verbosity":\n                return "verbose"\n            if row.kind == "choice" and row.key == "install.git_visibility":\n                return "tracked"\n        return None\n    value = getattr(args, row.dest, None)\n    if value is None or value == "":\n        return None\n    if row.dest in {"distribution", "branch", "version_pin", "shaft_skills_version"} and value is None:\n        return None\n    if row.kind == "path":\n        return str(value)\n    return value\n\n\ndef _without_env(environ: dict[str, str]) -> dict[str, object]:\n    raw = environ.get("CHAOS_ENGINE_WITHOUT", "")\n    if not raw.strip():\n        return {}\n    found = {}\n    for name in _csv(raw):\n        if name not in COMPONENT_NAMES:\n            raise ConfigError("CE_CONFIG_INVALID", "env:CHAOS_ENGINE_WITHOUT")\n        found[f"components.{name}"] = False\n    return found\n\n\ndef resolve_config(\n    project: Path | None,\n    *,\n    args: object = None,\n    environ: dict[str, str] | None = None,\n    explicit_config: Path | None = None,\n) -> Resolved:\n    """Resolve every catalog key. Later layers overwrite earlier ones."""\n    env = os.environ if environ is None else environ\n    warnings: list[str] = []\n    values: dict[str, object] = {row.key: row.default for row in CATALOG}\n    sources: dict[str, str] = {row.key: "default" for row in CATALOG}\n\n    def put(key: str, value: object, source: str, *, merge: bool = False) -> None:\n        if merge and key in MERGE_LIST_KEYS:\n            current = values.get(key) or ()\n            if not isinstance(current, tuple):\n                current = tuple(current) if isinstance(current, list) else ()\n            extra = value if isinstance(value, tuple) else tuple(value) if isinstance(value, list) else ()\n            merged: list[str] = list(current)\n            for item in extra:\n                if item not in merged:\n                    merged.append(str(item))\n            values[key] = tuple(merged)\n        else:\n            values[key] = value\n        sources[key] = source\n\n    if project is not None:\n        for key, (value, source) in _marker_layers(Path(project)).items():\n            put(key, value, source)\n        for path, source in (\n            (user_config_path(explicit_config, env), "user"),\n            (project_config_path(project), "project"),\n        ):\n            for key, (value, origin) in _load_file(path, source=source, warnings=warnings).items():\n                put(key, value, origin, merge=key in MERGE_LIST_KEYS)\n        for key, (value, origin) in _load_state_json(state_config_path(project), warnings=warnings).items():\n            put(key, value, origin, merge=key in MERGE_LIST_KEYS)\n        for key, (value, origin) in _load_file(local_config_path(project), source="project-local", warnings=warnings).items():\n            put(key, value, origin, merge=key in MERGE_LIST_KEYS)\n    elif explicit_config is not None:\n        for key, (value, origin) in _load_file(Path(explicit_config), source="user", warnings=warnings).items():\n            put(key, value, origin, merge=key in MERGE_LIST_KEYS)\n\n    for key, value in _without_env(env).items():\n        put(key, value, "env:CHAOS_ENGINE_WITHOUT")\n    for row in CATALOG:\n        try:\n            env_value = _env_value(row, env)\n        except ConfigError:\n            raise\n        if env_value is None:\n            continue\n        if row.kind == "int":\n            env_value = _coerce(row, env_value, Path(f"env:{row.env[0]}"))\n        if row.kind == "list" and row.choices:\n            if row.choices == HOST_IDS and isinstance(env_value, (list, tuple)):\n                env_value = tuple(HOST_ALIASES.get(str(item).casefold(), str(item).casefold()) for item in env_value)\n            unknown = [item for item in env_value if item not in row.choices]\n            if unknown:\n                raise ConfigError("CE_CONFIG_INVALID", f"env:{row.env[0]}")\n        if row.kind == "path" and isinstance(env_value, str) and env_value.strip():\n            env_value = str(Path(os.path.expandvars(os.path.expanduser(env_value))))\n        put(row.key, env_value, f"env:{row.env[0]}", merge=row.merge)\n\n    for row in CATALOG:\n        cli_value = _cli_value(row, args)\n        if cli_value is None:\n            continue\n        put(row.key, cli_value, "cli", merge=False)\n\n    return Resolved(values=values, sources=sources, warnings=warnings)\n\n\ndef apply_namespace(args: object, resolved: Resolved) -> None:\n    """Copy non-default resolved values onto the argparse namespace."""\n    for row in CATALOG:\n        source = resolved.sources[row.key]\n        if source == "default" or not row.dest:\n            continue\n        value = resolved.values[row.key]\n        if row.action == "append" and isinstance(value, tuple):\n            setattr(args, row.dest, list(value))\n            continue\n        if row.action in {"store_true", "secret_guard_off"}:\n            setattr(args, row.dest, value == row.flag_value)\n            if row.enable_dest:\n                if row.key == "ui.verbosity":\n                    setattr(args, row.enable_dest, value == "verbose")\n                elif row.key == "install.git_visibility":\n                    setattr(args, row.enable_dest, value == "tracked" and source == "cli")\n                elif row.kind == "bool" and row.flag_value is False:\n                    setattr(args, row.enable_dest, value is True)\n                elif row.kind == "bool" and row.flag_value is True:\n                    setattr(args, row.enable_dest, value is False)\n            if row.key == "git_hooks.secret_guard" and value is False:\n                os.environ["CHAOS_ENGINE_SECRET_GUARD"] = "0"\n            continue\n        if row.dest in {"branch", "version_pin", "distribution", "shaft_skills_version"}:\n            if value in {None, "", row.default} and source == "default":\n                continue\n            setattr(args, row.dest, None if value in {None, ""} else value)\n            continue\n        if row.dest == "from_bundle":\n            setattr(args, row.dest, Path(str(value)) if value else None)\n            continue\n        setattr(args, row.dest, value)\n    bundle = resolved.values.get("network.bundle") or ""\n    if resolved.sources.get("network.bundle") != "default" and bundle and not getattr(args, "from_bundle", None):\n        args.from_bundle = Path(str(bundle))\n    ca_bundle = resolved.values.get("network.ca_bundle") or ""\n    if resolved.sources.get("network.ca_bundle") != "default" and isinstance(ca_bundle, str) and ca_bundle:\n        os.environ["SSL_CERT_FILE"] = ca_bundle\n        os.environ["REQUESTS_CA_BUNDLE"] = ca_bundle\n        os.environ["NODE_EXTRA_CA_CERTS"] = ca_bundle\n        os.environ["UV_NATIVE_TLS"] = "1"\n\n\ndef announce(resolved: Resolved, stream=None) -> None:\n    """Print project-sourced keys, marker hints, and safety-reducing values."""\n    out = stream or sys.stderr\n    for row in CATALOG:\n        source = resolved.sources[row.key]\n        if source in {"project", "project-local"}:\n            print(f"config: {row.key}={_jsonable(resolved.values[row.key])} from {source}", file=out)\n        elif source.startswith("marker:"):\n            print(\n                f"config: {source.removeprefix(\'marker:\')} is in use; the matching key is {row.key}",\n                file=out,\n            )\n    for key in ("git_hooks.secret_guard",):\n        if resolved.values.get(key) is False and resolved.sources.get(key) != "default":\n            print(f"config: {key}=false from {resolved.sources[key]}", file=out)\n    for name in COMPONENT_NAMES:\n        key = f"components.{name}"\n        if resolved.values.get(key) is False and resolved.sources.get(key) not in {"default", "project", "project-local"}:\n            print(f"config: {key}=false from {resolved.sources[key]}", file=out)\n\n\ndef doctor_row(project: Path, *, environ: dict[str, str] | None = None) -> dict[str, object]:\n    try:\n        resolved = resolve_config(project, environ=environ)\n    except ConfigError as error:\n        return {"status": "warn", "code": error.code, "detail": str(error)}\n    if resolved.warnings:\n        return {"status": "warn", "warnings": list(resolved.warnings)}\n    safety = []\n    if resolved.values.get("git_hooks.secret_guard") is False and resolved.sources["git_hooks.secret_guard"] != "default":\n        safety.append("git_hooks.secret_guard")\n    for name in COMPONENT_NAMES:\n        key = f"components.{name}"\n        if resolved.values.get(key) is False and resolved.sources[key] != "default":\n            safety.append(key)\n    if safety:\n        return {"status": "warn", "safety": safety}\n    return {"status": "pass"}\n\n\ndef _toml_literal(value: object) -> str:\n    if isinstance(value, bool):\n        return "true" if value else "false"\n    if isinstance(value, int) and not isinstance(value, bool):\n        return str(value)\n    if isinstance(value, (list, tuple)):\n        return "[" + ", ".join(json.dumps(str(item)) for item in value) + "]"\n    return json.dumps(str(value))\n\n\ndef config_set(path: Path, key: str, raw: str) -> None:\n    """Write one key. Comments and the file\'s line endings stay."""\n    row = BY_KEY.get(key)\n    if row is None or row.cli_only or key in CLI_ONLY_KEYS:\n        raise ConfigError("CE_CONFIG_INVALID", f"{path}:{key}")\n    if key == "instructions.mode" and raw == "replace":\n        raise ConfigError("CE_CONFIG_REPLACE_FROM_FILE", f"{path}:{key}")\n    value = _parse_set_value(row, raw, path)\n    _coerce(row, value if not isinstance(value, tuple) else list(value), path)\n    newline = "\\n"\n    if path.is_file():\n        original = path.read_bytes()\n        if b"\\r\\n" in original:\n            newline = "\\r\\n"\n        bom = original.startswith(b"\\xef\\xbb\\xbf")\n        text = original.decode("utf-8-sig")\n    else:\n        path.parent.mkdir(parents=True, exist_ok=True)\n        text = "schema = 1\\n"\n        bom = False\n    rendered = _toml_literal(list(value) if isinstance(value, tuple) else value)\n    text = _upsert_toml(text, key, rendered)\n    if newline == "\\r\\n":\n        text = text.replace("\\r\\n", "\\n").replace("\\n", "\\r\\n")\n    payload = text.encode("utf-8")\n    path.write_bytes((b"\\xef\\xbb\\xbf" + payload) if bom else payload)\n    _load_file(path, source="user", warnings=[])\n\n\ndef _parse_set_value(row: InstallOption, raw: str, path: Path) -> object:\n    if row.kind == "bool":\n        parsed = _truthy(raw)\n        if parsed is None:\n            raise ConfigError("CE_CONFIG_INVALID", f"{path}:{row.key}")\n        return parsed\n    if row.kind == "int":\n        try:\n            return int(raw)\n        except ValueError as error:\n            raise ConfigError("CE_CONFIG_INVALID", f"{path}:{row.key}") from error\n    if row.kind == "list":\n        return list(_csv(raw))\n    return raw\n\n\ndef _upsert_toml(text: str, key: str, rendered: str) -> str:\n    parts = key.split(".")\n    leaf = parts[-1]\n    table = ".".join(parts[:-1])\n    lines = text.splitlines()\n    assignment = f"{leaf} = {rendered}"\n    if not table:\n        for index, line in enumerate(lines):\n            if line.startswith(f"{leaf} ") or line.startswith(f"{leaf}="):\n                lines[index] = assignment\n                return "\\n".join(lines) + "\\n"\n        lines.append(assignment)\n        return "\\n".join(lines) + "\\n"\n    header = f"[{table}]"\n    start = None\n    for index, line in enumerate(lines):\n        if line.strip() == header:\n            start = index\n            break\n    if start is None:\n        if lines and lines[-1].strip():\n            lines.append("")\n        lines.append(header)\n        lines.append(assignment)\n        return "\\n".join(lines) + "\\n"\n    end = len(lines)\n    for index in range(start + 1, len(lines)):\n        stripped = lines[index].strip()\n        if stripped.startswith("[") and stripped.endswith("]"):\n            end = index\n            break\n        head = stripped.split("=", 1)[0].strip()\n        if head == leaf:\n            lines[index] = assignment\n            return "\\n".join(lines) + "\\n"\n    lines.insert(end, assignment)\n    return "\\n".join(lines) + "\\n"\n\n\ndef config_paths(project: Path, explicit: Path | None = None) -> dict[str, object]:\n    rows = (\n        ("user", user_config_path(explicit)),\n        ("project", project_config_path(project)),\n        ("project-local", local_config_path(project)),\n    )\n    return {\n        "paths": [\n            {"level": level, "path": str(path), "exists": path.is_file()}\n            for level, path in rows\n        ]\n    }\n\n\ndef run_config_command(args: object) -> int:\n    """``install.py config`` implementation. Returns the process status."""\n    command = getattr(args, "config_command", "")\n    project = Path(getattr(args, "project", Path(".")))\n    try:\n        if command == "show":\n            resolved = resolve_config(\n                project,\n                explicit_config=getattr(args, "config_path", None),\n            )\n            if getattr(args, "json", False):\n                print(json.dumps(resolved.to_show(), sort_keys=True))\n            else:\n                for row in resolved.to_show()["keys"]:\n                    print(f"{row[\'key\']}={row[\'value\']} ({row[\'source\']})")\n                for warning in resolved.warnings:\n                    print(f"warning: {warning}", file=sys.stderr)\n            return 0\n        if command == "path":\n            print(json.dumps(config_paths(project, getattr(args, "config_path", None)), sort_keys=True))\n            return 0\n        if command == "validate":\n            target = Path(getattr(args, "file", "") or project_config_path(project))\n            warnings: list[str] = []\n            _load_file(target, source="project", warnings=warnings)\n            for warning in warnings:\n                print(f"warning: {warning}", file=sys.stderr)\n            print("ok")\n            return 0\n        if command == "set":\n            level = getattr(args, "level", "")\n            if level == "user":\n                path = user_config_path(getattr(args, "config_path", None))\n            elif level == "project":\n                path = project_config_path(project)\n            elif level == "local":\n                path = local_config_path(project)\n            else:\n                raise ConfigError("CE_CONFIG_INVALID", "level")\n            config_set(path, str(getattr(args, "key", "")), str(getattr(args, "value", "")))\n            print(str(path))\n            return 0\n        if command == "migrate-paths":\n            return _migrate_paths(yes=bool(getattr(args, "yes", False)))\n    except ConfigError as error:\n        print(str(error), file=sys.stderr)\n        return 1\n    print("CE_CONFIG_INVALID unknown config command", file=sys.stderr)\n    return 1\n\n\ndef _migrate_paths(*, yes: bool) -> int:\n    moves = (\n        (legacy_data_dir(), data_dir()),\n        (legacy_state_dir(), state_dir()),\n        (legacy_config_dir(), config_dir()),\n    )\n    planned = [(old, new) for old, new in moves if old != new and old.exists() and not new.exists()]\n    if not planned:\n        print("config migrate-paths: nothing to move")\n        return 0\n    for old, new in planned:\n        print(f"config migrate-paths: {old} -> {new}")\n    if not yes:\n        print("config migrate-paths: dry-run (pass --yes to copy)")\n        return 0\n    import shutil\n\n    for old, new in planned:\n        new.parent.mkdir(parents=True, exist_ok=True)\n        shutil.copytree(old, new)\n        if not new.exists():\n            raise ConfigError("CE_CONFIG_INVALID", f"migrate:{old}")\n        try:\n            from runtime.delete_guard import allow_listed\n        except ImportError:\n            allow_listed = None  # type: ignore\n        if allow_listed is not None and allow_listed(old):\n            print(f"config migrate-paths: left {old} (delete guard)")\n            continue\n        shutil.rmtree(old)\n    return 0\n\n\ndef path_receipt() -> dict[str, str]:\n    """Where each kind resolved, including a legacy directory that is still in use."""\n    return {\n        "config": str(prefer_existing(config_dir(), legacy_config_dir())),\n        "data": str(prefer_existing(data_dir(), legacy_data_dir())),\n        "state": str(prefer_existing(state_dir(), legacy_state_dir())),\n        "cache": str(cache_dir()),\n    }\n'}
# <<< generated: install_catalog

def _catalog_source(module_name: str) -> str:
    """Sibling runtime file when this checkout is executed in place."""
    filename = {
        "ce_user_paths": "user_paths.py",
        "ce_install_options": "install_options.py",
        "ce_install_config": "install_config.py",
    }[module_name]
    root = checkout_root()
    sibling = root / "harness" / "runtime" / filename
    if not sibling.is_file():
        sibling = root / "runtime" / filename
    if sibling.is_file():
        return sibling.read_text(encoding="utf-8")
    embedded = globals().get("_INSTALL_CATALOG_EMBED", {})
    if module_name not in embedded:
        raise RuntimeError(f"missing install catalog module {filename}")
    return embedded[module_name]


def _load_install_catalog():
    """Exec the shared catalog. This file must not import the runtime package."""
    if "ce_install_options" in sys.modules and "ce_install_config" in sys.modules:
        return sys.modules["ce_install_options"], sys.modules["ce_install_config"]

    def load(module_name: str) -> types.ModuleType:
        filename = module_name.removeprefix("ce_") + ".py"
        if module_name == "ce_user_paths":
            filename = "user_paths.py"
        elif module_name == "ce_install_options":
            filename = "install_options.py"
        elif module_name == "ce_install_config":
            filename = "install_config.py"
        module = types.ModuleType(module_name)
        module.__file__ = filename
        sys.modules[module_name] = module
        exec(compile(_catalog_source(module_name), filename, "exec"), module.__dict__)
        return module

    user = load("ce_user_paths")
    sys.modules["runtime.user_paths"] = user
    options = load("ce_install_options")
    sys.modules["runtime.install_options"] = options
    return options, load("ce_install_config")


def run_preflight(project: Path) -> dict[str, object]:
    """Stage-0 checks. Silent callers ignore the dict. Nothing here raises."""
    root = Path(project)
    writable = True
    try:
        probe = root / ".chaos-engine-state" / ".preflight-write"
        probe.parent.mkdir(parents=True, exist_ok=True)
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except OSError:
        writable = False
    version, fallback = product_version_info(root)
    onedrive = bool(re.search(r"(?i)[\\/]OneDrive(\s*-|[\\/])", str(root)))
    return {
        "writable": writable,
        "git": shutil.which("git") is not None,
        "python": sys.version_info >= (3, 14),
        "version": version,
        "source": "offline-fallback" if fallback else "derived",
        "long_paths": os.name != "nt",
        "onedrive": onedrive,
        "sac": False,
    }


def write_last_install_failure(project: Path, error: BaseException, *, step: str = "install") -> Path:
    """Sanitized diagnostic. Tokens and the user profile path are redacted."""
    text = " ".join(str(error).split()) or error.__class__.__name__
    for name in ("GITHUB_TOKEN", "GH_TOKEN"):
        secret = (os.environ.get(name) or "").strip()
        if secret:
            text = text.replace(secret, "<redacted>")
    home = str(_bootstrap_home_dir())
    if home:
        text = text.replace(home, "<USER>")
    version, fallback = product_version_info()
    try:
        version, fallback = product_version_info(project)
    except Exception:
        pass
    winerror = getattr(error, "winerror", "")
    body = "\n".join(
        [
            f"os={os.name}/{os.uname().machine if hasattr(os, 'uname') else ''}",
            f"python={sys.version.split()[0]}",
            f"version={version}",
            f"source={'offline-fallback' if fallback else 'derived'}",
            f"step={step or 'install'}",
            f"winerror={winerror}",
            "fix-next=python3 .chaos-engine/install.py doctor --project .",
            text,
        ]
    )
    path = Path(project) / ".chaos-engine-state" / "last-install-failure.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body + "\n", encoding="utf-8")
    return path


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument("--project", type=Path, default=Path.cwd())
    result.add_argument("--preflight", action="store_true", help="Run stage-0 checks and exit.")
    result.add_argument("--repository", required=True, type=normalize_repository)
    options, _config = _load_install_catalog()
    options.add_install_flags(result, entry="bootstrap")
    result.epilog = (
        "Optional add-ons stay opt-in (--with-<addon> / --without-<addon>, or "
        "CHAOS_ENGINE_ADDONS=a,b). The one-liner reidentifies a project pack: "
        "the pack home gets that distribution, a matching project gets its user "
        "skills, and every other project stays portable. "
        "Uninstall remains: " + _installer_cli_text() + " uninstall --project ."
    )
    return result


def installer_help_url(repository: str) -> str:
    del repository
    return "https://docs.automatest.org/chaos/#installer-errors"


def installer_user_guide_url(repository: str) -> str:
    del repository
    return "https://docs.automatest.org/chaos/"


def _installer_cli_text() -> str:
    """User-visible install.py command. Windows spells the launcher py -3."""
    command = "py -3" if os.name == "nt" else "python3"
    return f"{command} .chaos-engine/install.py"


def installer_cli_prefix(project: Path | None = None) -> str | None:
    root = Path(project) if project is not None else Path.cwd()
    cli = root / ".chaos-engine" / "install.py"
    if not cli.is_file():
        return None
    return _installer_cli_text()


def failed_install_result(error: BaseException) -> dict[str, object]:
    """Failure payload. ``cause`` is the child reason, not only the error code."""
    result: dict[str, object] = {
        "status": "failed",
        "error": classify_install_error(error),
        "cause": one_line_cause(error),
    }
    components = getattr(error, "components", None)
    if isinstance(components, dict) and components:
        result["components"] = {
            str(name): dict(item)
            for name, item in components.items()
            if isinstance(item, dict)
        }
    unhealthy = getattr(error, "unhealthy", None)
    if isinstance(unhealthy, (list, tuple)):
        result["unhealthy"] = [str(item) for item in unhealthy]
    code = getattr(error, "code", None)
    if isinstance(code, str) and code:
        result["code"] = code
    return result


def app_control_blocked(error: BaseException, code: str | None = None) -> bool:
    """True when the failure is an OS code-integrity block, not a tool bug."""
    if code == "CE-OS-APP-CONTROL-BLOCKED":
        return True
    if getattr(error, "code", None) == "CE-OS-APP-CONTROL-BLOCKED":
        return True
    components = getattr(error, "components", None)
    if isinstance(components, dict):
        for item in components.values():
            if isinstance(item, dict) and item.get("classification") == "code-integrity-blocked":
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


def _plugin_list_timeout(error: BaseException) -> bool:
    """True when ``plugin list --available --json`` is still running past its wait."""
    if not isinstance(error, subprocess.TimeoutExpired):
        return False
    command = error.cmd if isinstance(error.cmd, (list, tuple)) else str(error.cmd).split()
    return {"plugin", "list", "--available", "--json"} <= {str(part) for part in command}


def note_keyboard_interrupt(operation: str | None, stream=None) -> int:
    """Restore the cursor, clear tab progress, and say how to resume. Exit 130."""
    out = sys.stderr if stream is None else stream
    label = operation or "install"
    try:
        out.write("\x1b[?25h\x1b]9;4;0\x07")
        out.write(
            f"Interrupted during {label} — rerun the same command to resume from cache.\n"
        )
        out.flush()
    except (OSError, ValueError):
        return 130
    return 130


def classify_install_error(error: BaseException) -> str:
    if isinstance(error, (KeyboardInterrupt, InstallCancelled)):
        return "CE-INSTALL-CANCELLED"
    # A still-running plugin list is not a failed install (#7826). The upgrade
    # path swallows it; this keeps a bubbled timeout out of CE-INSTALL-FAILED.
    if _plugin_list_timeout(error):
        return "CE-INSTALL-PLUGIN-LIST-RUNNING"
    if app_control_blocked(error):
        return "CE-OS-APP-CONTROL-BLOCKED"
    detail = str(error)
    if "Claude marketplace collision" in detail or "Claude plugin collision" in detail:
        return "CE-CLAUDE-MARKETPLACE-CONFLICT"
    if "interactive mode requires" in detail:
        return "CE-INTERACTIVE-TERMINAL"
    if "checksum" in detail:
        return "CE-INSTALL-CHECKSUM"
    if "unsupported platform" in detail:
        return "CE-INSTALL-UNSUPPORTED-PLATFORM"
    if "entrypoint probe failed" in detail:
        return "CE-INSTALL-PROBE-FAILED"
    if RATE_LIMIT_FAILURE in detail:
        return "CE-GITHUB-RATE-LIMIT"
    return "CE-INSTALL-FAILED"



_BARE_LAUNCHER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]*$")

def _internal_missing_path(value: str) -> bool:
    name = PurePosixPath(value.replace("\\", "/")).name.casefold()
    return "chaos-engine-write-claim" in name or name == "skill.md" or name.endswith((".json", ".py"))

def _spawned_command(error: BaseException) -> bool:
    frame = error.__traceback__
    while frame:
        mod = frame.tb_frame.f_globals.get("__name__", "")
        if mod == "subprocess" or mod.startswith("subprocess."):
            return True
        frame = frame.tb_next
    return False

def _missing_launcher(error: BaseException) -> str | None:
    if not isinstance(error, FileNotFoundError) and getattr(error, "winerror", None) != 2:
        return None
    filename = getattr(error, "filename", None)
    raw = os.fsdecode(filename) if isinstance(filename, bytes) else (str(filename) if filename else (str(error.args[-1]) if error.args else ""))
    if not raw or _internal_missing_path(raw) or (("/" in raw or "\\" in raw) and not _spawned_command(error)):
        return None
    name = PurePosixPath(raw.replace("\\", "/")).name
    return name if name and not _internal_missing_path(name) and _BARE_LAUNCHER.fullmatch(name) else None


def one_line_cause(error: BaseException, *, root: Path | None = None) -> str:
    text = str(error).strip() or error.__class__.__name__
    cause = getattr(error, "__cause__", None)
    if isinstance(cause, BaseException):
        extra = str(cause).strip() or cause.__class__.__name__
        if extra and extra not in text:
            text = f"{text} | cause: {extra}"
    missing = _missing_launcher(error)
    if missing and "dependency launcher not found" not in text:
        text = (
            f"dependency launcher not found: {missing} "
            f"(WinError 2 / file not found). fix-next: install `{missing}` on PATH "
            f"then rerun the ChaosEngine install one-liner"
        )
    text = " ".join(text.split())
    try:
        return redact(text, root=root)
    except Exception:
        return _REDACTION_FAILED


def installer_issue_fields(
    code: str,
    error: BaseException,
    reporter: InstallReporter | None,
    project: Path | None,
    status_command: str,
    doctor_command: str,
) -> dict[str, str]:
    """Build every installer issue-form field from local, redacted evidence."""
    runtime = runtime_environment()
    payload = doctor_failure_payload(error)
    doctor_details = "not reported"
    if payload.get("components"):
        labels: list[str] = []
        components = payload["components"]
        if isinstance(components, dict):
            for name, item in components.items():
                if not isinstance(item, dict):
                    continue
                mark = item.get("code") or item.get("detail") or item.get("status")
                if isinstance(mark, str):
                    label = f"{name}:{mark}"
                    evidence = [
                        f"{key}={item[key]}"
                        for key in (
                            "detail", "exitCode", "classification",
                            "executable", "argv", "stderrTail",
                        )
                        if item.get(key) not in (None, "")
                    ]
                    if evidence:
                        label += " [" + " ".join(evidence) + "]"
                    labels.append(label)
        if labels:
            doctor_details = _bounded_evidence(",".join(labels), 8000)
    hosts_receipt = "unknown"
    core_dir = "unknown"
    install_py = "unknown"
    install_trace = "not available"
    install_trace_snippet = ""
    console_log = ""
    doctor_json = ""
    if project is not None:
        try:
            root = Path(project).resolve()
            hosts_receipt = (
                "present" if (root / ".chaos-engine-hosts.json").is_file() else "absent"
            )
            core_dir = "present" if (root / ".chaos-engine").is_dir() else "absent"
            install_py = (
                "present" if (root / ".chaos-engine" / "install.py").is_file() else "absent"
            )
            trace = install_trace_path(root)
            if trace.is_file():
                install_trace = ".chaos-engine-state/install-trace.json"
                raw = redact_report_text(trace.read_text(encoding="utf-8"), root=root)
                install_trace_snippet = _bounded_evidence(raw, 40000)
            console_rel, doctor_rel = write_failure_artifacts(root, reporter, error)
            console_path = root / console_rel
            if console_path.is_file():
                console_log = redact_report_text(console_path.read_text(encoding="utf-8"), root=root)
            if doctor_rel != "not available":
                doctor_path = root / doctor_rel
                if doctor_path.is_file():
                    doctor_json = redact_report_text(
                        doctor_path.read_text(encoding="utf-8"), root=root
                    )
        except OSError:
            # Keep default field values when install artifacts cannot be read.
            pass
    return {
        "error_code": code,
        "cause": _bounded_evidence(one_line_cause(error), 4000),
        "failed_phase": getattr(error, "phase", None)
        or (reporter.current_operation if reporter else "unknown")
        or "unknown",
        "unhealthy": ", ".join(getattr(error, "unhealthy", ())) or "not reported",
        "platform": sys.platform,
        "os_name": runtime["os_name"] or "unknown",
        "os_version": runtime["os_version"] or "unknown",
        "architecture": runtime["architecture"] or "unknown",
        "python_version": runtime["python_version"] or "unknown",
        "machine": runtime["machine"] or "unknown",
        "doctor_details": doctor_details or "not reported",
        "hosts_receipt": hosts_receipt,
        "core_dir": core_dir,
        "install_py": install_py,
        "install_trace": install_trace,
        "install_trace_snippet": install_trace_snippet,
        "console_log": console_log,
        "doctor_json": doctor_json,
        "status_command": status_command,
        "doctor_command": doctor_command,
        "additional": "\n".join(
            part
            for part in (
                "Auto-filled by the ChaosEngine installer.",
                "The redacted trace, console log, and doctor JSON are in this issue.",
                json.dumps(
                    telemetry_allowlist(
                        {
                            **_telemetry_facts(),
                            "failing_step": str(
                                getattr(error, "phase", None)
                                or (reporter.current_operation if reporter else "")
                                or ""
                            )[:80],
                            "doctor_code": (
                                doctor_details if doctor_details != "not reported" else ""
                            ),
                            "commit": (
                                payload.get("commit")
                                if isinstance(payload.get("commit"), str)
                                and re.fullmatch(r"[0-9a-fA-F]{40}", payload.get("commit", ""))
                                else ""
                            ),
                            "trace_tail": "\n".join(
                                str(message)[:200]
                                for _ended, message in (
                                    reporter.traces[-15:] if reporter is not None else []
                                )
                            ),
                        }
                    ),
                    sort_keys=True,
                ),
                install_rollback_summary(error),
                _exception_chain(error),
                _ssl_report_facts(error),
            )
            if part
        ),
    }


def publish_installer_issue(
    repository: str,
    code: str,
    fields: dict[str, str],
    *,
    opener=urllib.request.urlopen,
    token: str | None = None,
    extra: dict[str, str] | None = None,
    root: Path | None = None,
) -> str:
    title = f"[ChaosEngine installer] {code}"
    repository = normalize_repository(repository)
    resolved = resolve_issue_token(token)
    if resolved:
        created = create_installer_github_issue(
            repository,
            title,
            issue_form_markdown(fields, root=root),
            resolved,
            opener=opener,
        )
        if created:
            return created
    return encode_issue_form_url(repository, title, fields, extra=extra, root=root)


def _process_text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return str(value)


def _graphify_uv_install_timeout(error: BaseException) -> bool:
    """True when ``uv`` was installing graphifyy and the wait expired.

    Prepared, Installed, Downloading, or empty output still means the process
    was killed while work was in progress. That is not a network outage.
    ``TimeoutExpired`` keeps the captured text off ``str(error)``.
    """
    if not isinstance(error, subprocess.TimeoutExpired):
        return False
    command = error.cmd
    text = command if isinstance(command, str) else " ".join(str(part) for part in command)
    folded = text.casefold()
    return "graphifyy" in folded and "uv" in folded and "install" in folded


def _still_unpacking_account_timeout(error: BaseException) -> bool:
    """True when a graphify account command timed out while work was still running.

    A graphifyy ``uv`` install that times out is over budget even when the
    captured text says Prepared, Installed, or Downloading, and when the
    output is empty because the process was killed while still running.
    Other graphify timeouts still need unpacking or wheel output.
    ``TimeoutExpired`` keeps the still-running output off ``str(error)``.
    """
    if _graphify_uv_install_timeout(error):
        return True
    chunks: list[str] = []
    if isinstance(error, subprocess.TimeoutExpired):
        command = error.cmd
        chunks.append(
            command if isinstance(command, str) else " ".join(str(part) for part in command)
        )
        chunks.append(_process_text(error.output))
        chunks.append(_process_text(getattr(error, "stderr", None)))
    else:
        chunks.append(str(error))
        for attr in ("output", "stdout", "stderr", "full_output"):
            chunks.append(_process_text(getattr(error, attr, None)))
    blob = "\n".join(chunks).casefold()
    if "graphifyy" not in blob:
        return False
    if "unpack" not in blob and "wheel" not in blob:
        return False
    if isinstance(error, subprocess.TimeoutExpired):
        return True
    return "exceeded its budget" in blob and "still in progress" in blob


def next_fix_hint(code: str, error: BaseException, prefix: str | None) -> str:
    """Return exactly one actionable fix-next for every failure (#6325)."""
    cause = one_line_cause(error).casefold()
    rerun = "then rerun the same install one-liner."
    if app_control_blocked(error, code):
        return (
            "Windows Smart App Control / WDAC blocked an unsigned Python child "
            "process. Install a signed python.org CPython 3.14 from "
            "https://www.python.org/downloads/windows/, set "
            "UV_PYTHON_PREFERENCE=only-system, then rerun the same install "
            "one-liner. Do not retry the failed repair in a loop."
        )
    if (
        _certificate_verify_failed(error)
        or "certificate_verify_failed" in cause
        or "ssl certificate verification failed" in cause
    ):
        if sys.platform == "darwin":
            hint = (
                "on macOS python.org builds run "
                '"/Applications/Python 3.x/Install Certificates.command", or set SSL_CERT_FILE, '
            )
        else:
            hint = "set SSL_CERT_FILE to a CA bundle this Python trusts, "
        return "SSL certificate verification failed (" + one_line_cause(error) + ") — " + hint + rerun
    if _still_unpacking_account_timeout(error):
        return (
            "the command exceeded its budget while work was still in progress; "
            f"retry when the machine is less busy, {rerun}"
        )
    rules = (
        (
            isinstance(error, InstallHealthError) or "doctor did not report" in cause,
            "paste the heal prompt below into any supported host in this folder.",
        ),
        (
            code == "CE-GITHUB-RATE-LIMIT",
            'export GITHUB_TOKEN="$(gh auth token)" '
            "(PowerShell: $env:GITHUB_TOKEN = gh auth token) "
            "(or GH_TOKEN, or run "
            f"`gh auth login`), {rerun}",
        ),
        (
            "java_home" in cause
            or "environment variable is needed" in cause
            or "mvn path unresolved" in cause
            or "auto-provision" in cause
            or ("jdk" in cause and "javac" in cause and "fix-next" in cause),
            (
                "ChaosEngine already tried to auto-provision JDK/mvn/JAVA_HOME/PATH; "
                "open the prefilled issue link and launch your agent with the printed "
                "prompt so it can fix the install locally. "
                + INSTALLER_ISSUE_AUTHORITY
            ),
        ),
        (
            "maven tools" in cause
            and any(token in cause for token in ("checksum", "crc", "receipt validation")),
            f"run `{prefix or _installer_cli_text()} repair --project . "
            "--component maven-tools-mcp` (discards the corrupt cached JAR, then reuses "
            "a healthy version or reinstalls), then rerun doctor.",
        ),
        ("checksum" in cause, f"check network/proxy interference, {rerun}"),
        (
            "timed out" in cause or "temporary failure" in cause or "network" in cause,
            f"restore network connectivity, {rerun}",
        ),
        (
            "python" in cause and ("not found" in cause or "required" in cause),
            "install Python 3 (or leave it absent so the wrapper bootstraps uv), "
            + rerun,
        ),
        (
            "core is missing" in cause or "ce_core_missing" in cause,
            "rerun the same install one-liner so ChaosEngine can restore "
            ".chaos-engine under the existing host receipt (or uninstall, then install).",
        ),
        (
            "no download found" in cause,
            "the requested runtime is not downloadable yet; update ChaosEngine "
            f"(newer releases fall back to the newest downloadable patch), {rerun}",
        ),
    )
    for matched, hint in rules:
        if matched:
            return hint
    if prefix:
        return f"run `{prefix} doctor --project .` and follow each fix-next, {rerun}"
    return (
        "the issue below already contains the redacted trace, console log, "
        f"and doctor JSON, {rerun}"
    )


def terminal_issue_link(
    issue_url: str,
    *,
    saved: bool,
    live: bool,
    handoff_path: str | None = None,
) -> str:
    """Keep a multi-kilobyte prefilled URL off an interactive screen (#6325)."""
    if not live or not saved or len(issue_url) <= 300:
        return issue_url
    label = issue_url.split("?", 1)[0] + " (prefilled installer report)"
    target_path = handoff_path or HEAL_HANDOFF_RELATIVE
    return (
        f"\x1b]8;;{issue_url}\x1b\\{label}\x1b]8;;\x1b\\\n"
        f"Full URL: {target_path}"
    )


def _clipboard_argv(platform_name: str, finder) -> list[str] | None:
    """Native clipboard tool for this OS. The command is spawned only when copy is opted in."""
    if platform_name == "darwin":
        return ["pbcopy"] if finder("pbcopy") else None
    if platform_name == "win32":
        if finder("clip"):
            return ["clip"]
        ps_exe = finder("pwsh") or finder("powershell")
        if ps_exe:
            return [ps_exe, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", "Set-Clipboard"]
        return None
    if finder("wl-copy"):
        return ["wl-copy"]
    if finder("xclip"):
        return ["xclip", "-selection", "clipboard"]
    if finder("xsel"):
        return ["xsel", "--clipboard"]
    return None


def copy_prompt_mode(environ=None, *, tty: bool) -> str:
    """``off``, ``native``, or ``osc52``. CI and a non-TTY never copy."""
    environ = os.environ if environ is None else environ
    if environ.get("CI") or environ.get("GITHUB_ACTIONS") == "true":
        return "off"
    if not tty:
        return "off"
    value = environ.get("CHAOS_ENGINE_COPY_PROMPT", "")
    if value == "osc52":
        return "osc52"
    if value == "1":
        return "native"
    return "off"


def copy_install_prompt(text: str, *, mode: str, stream) -> bool:
    """Copy the prompt. OSC 52 only for ``CHAOS_ENGINE_COPY_PROMPT=osc52``."""
    if mode == "osc52":
        encoded = base64.b64encode(text.encode("utf-8")).decode("ascii")
        stream.write(f"\x1b]52;c;{encoded}\x1b\\")
        stream.flush()
        return True
    if mode != "native":
        return False
    argv = _clipboard_argv(sys.platform, shutil.which)
    if not argv:
        return False
    try:
        run_env = None
        if sys.platform == "win32" and argv and Path(argv[0]).stem.casefold() in {"powershell", "pwsh"}:
            run_env = {k: v for k, v in os.environ.items() if k.casefold() != "psmodulepath"}
        subprocess.run(
            argv,
            input=text.encode("utf-8"),
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
            **({"env": run_env} if run_env is not None else {}),
        )  # nosec B603 - fixed argv
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return False
    return True


def _gh_issue_hint(repository: str, *, report_path: str = FAILURE_REPORT_RELATIVE) -> str | None:
    """Printed hint. This function never runs ``gh``."""
    if shutil.which("gh") is None:
        return None
    quoted = f'"{report_path}"' if " " in report_path else report_path
    return (
        "gh issue create --repo "
        + repository
        + " --template chaos-engine-installer.yml --body-file "
        + quoted
    )


def _failure_step(reporter: InstallReporter | None) -> tuple[int, int, str]:
    if reporter is None:
        return 0, 0, ""
    name = reporter.failed_operation or ""
    operations = reporter._operations()
    if name and name in operations:
        return operations.index(name) + 1, len(operations), name
    return 0, len(operations), name


def _write_named_artifact(project: Path, relative: str, text: str) -> None:
    path = Path(project) / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    if not text.endswith("\n"):
        text += "\n"
    path.write_text(text, encoding="utf-8")


def format_install_failure_panel(
    *,
    step_index: int,
    step_total: int,
    step_name: str,
    cause: str,
    cause_on_checklist: bool,
    issue_url: str,
    repository: str,
    project: Path | None,
    prompt: str,
    unicode: bool,
    color: bool,
    intensity: bool,
    hyperlinks: bool,
    copied: bool,
    session_id: str | None = None,
) -> str:
    """Failure panel: headline, report option, and a prompt between horizontal rules."""
    glyph = status_glyph("fail", unicode=unicode)
    if step_index and step_total and step_name:
        headline = f"Installation failed at step {step_index}/{step_total}: {step_name}"
    elif step_name:
        headline = f"Installation failed: {step_name}"
    else:
        headline = "Installation failed"
    lines = [
        "",
        "  "
        + _report_style(glyph, "1;91", enabled=color, intensity=intensity)
        + " "
        + _report_style(headline, "1;91", enabled=color, intensity=intensity),
        "",
    ]
    if cause and not cause_on_checklist and step_name != cause:
        prefix = "  └─ " if unicode else "  +- "
        lines.append(prefix + strip_controls(cause.splitlines()[0]))
        lines.append("")
    if step_name != cause:
        for extra in cause.splitlines()[1:] if cause else []:
            if extra.startswith("!") or extra.startswith("Fix:"):
                lines.append("  " + strip_controls(extra))
    short = (
        f"https://github.com/{repository}/issues/new?template=chaos-engine-installer.yml"
    )
    if project is not None:
        if session_id:
            report_display = str(session_failure_report_path(project, session_id))
            prompt_display = str(session_agent_prompt_path(project, session_id))
        else:
            report_display = str((Path(project).resolve() / FAILURE_REPORT_RELATIVE).resolve())
            prompt_display = str((Path(project).resolve() / AGENT_PROMPT_RELATIVE).resolve())
    else:
        report_display = FAILURE_REPORT_RELATIVE
        prompt_display = AGENT_PROMPT_RELATIVE
    if "issues/new?" not in issue_url:
        lines.append("  1. GitHub issue:")
        lines.append(issue_url)
        if project is not None:
            lines.append("     " + report_display)
    elif hyperlinks:
        link = osc8(issue_url, "Open pre-filled GitHub issue")
        lines.append("  1. Report upstream: " + link)
        lines.append("     " + report_display)
    elif project is None:
        lines.append("  1. Report upstream:")
        lines.append(issue_url)
    else:
        lines.append("  1. Report upstream: " + short)
        lines.append("     " + report_display)
        hint = _gh_issue_hint(repository, report_path=report_display)
        if hint:
            lines.append("     " + hint)
    option_head = "2. Fix locally with your agent"
    if copied:
        option_head += " · copied to clipboard" if unicode else " | copied to clipboard"
    option_head += " · paste" if unicode else " | paste"
    if os.name == "nt":
        rerun_hint = "(re-run with '$env:CHAOS_ENGINE_COPY_PROMPT=1' or --copy-prompt to print inline)"
    else:
        rerun_hint = "(re-run with '... | bash -s -- --copy-prompt' or CHAOS_ENGINE_COPY_PROMPT=1 to print inline)"
    term_width = max(40, shutil.get_terminal_size(fallback=(80, 24)).columns)
    lines.extend(
        textwrap.wrap(
            option_head,
            width=term_width,
            initial_indent="  ",
            subsequent_indent="     ",
            break_long_words=False,
            break_on_hyphens=False,
        )
        or ["  " + option_head]
    )
    # Keep resolved absolute path on one unwrapped line so directory spaces never split it.
    lines.append("     " + prompt_display)
    lines.extend(
        textwrap.wrap(
            rerun_hint,
            width=term_width,
            initial_indent="     ",
            subsequent_indent="     ",
            break_long_words=False,
            break_on_hyphens=False,
        )
        or ["     " + rerun_hint]
    )
    inline = os.environ.get("CHAOS_ENGINE_VERBOSE") == "1" or os.environ.get(
        "CHAOS_ENGINE_COPY_PROMPT", ""
    ) in {"1", "inline", "osc52"}
    if inline:
        rule = ("─" if unicode else "-") * 72
        body = prompt if prompt.endswith("\n") else prompt + "\n"
        lines.append(rule)
        lines.append(body.rstrip("\n"))
        lines.append(rule)
    if color and lines:
        lines[-1] = lines[-1] + "\x1b[0m"
    lines.append("")
    return "\n".join(lines)


# detect_install_hosts is defined canonically in bootstrap_parts/03.py.

