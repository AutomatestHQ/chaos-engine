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
    _prev = sys.modules.get(spec.name)
    sys.modules[spec.name] = module
    try:
        try:
            spec.loader.exec_module(module)
        except BaseException:
            if _prev is None:
                sys.modules.pop(spec.name, None)
            else:
                sys.modules[spec.name] = _prev
            raise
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
    _prev_bs = sys.modules.get("bootstrap")
    _prev = sys.modules.get(mod_name)
    sys.modules["bootstrap"] = holder
    sys.modules[mod_name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        if _prev is None:
            sys.modules.pop(mod_name, None)
        else:
            sys.modules[mod_name] = _prev
        if _prev_bs is None:
            sys.modules.pop("bootstrap", None)
        else:
            sys.modules["bootstrap"] = _prev_bs
        raise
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
    _prev = sys.modules.get("ce_install_backup_bs")
    sys.modules["ce_install_backup_bs"] = mod
    try:
        spec.loader.exec_module(mod)
    except BaseException:
        if _prev is None:
            sys.modules.pop("ce_install_backup_bs", None)
        else:
            sys.modules["ce_install_backup_bs"] = _prev
        raise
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
_INSTALL_CATALOG_EMBED = {'ce_user_paths': 'z:c-rM$ZFAek5&q6!am7q#K$V0NXWD6%FddG>SZY*JL()!MSp^~RC?W;{3;^mSuKU}&yN5d*-U!H%>rSE%5(V78+}`f9dwVAthA|B|i+K|IcRXh6FlNUaCrl>6tp_jMFj#xH1GaKfXTXxwN%?>|!HT(#yWwo*#oSH9*yD-S>z#YS?t$KJ9d|m<h>_}%?Sd7sUoQW1Xo<(mB{P@H7590{?c1Fbui%N}$J|*xGW?$O(v6d{H0Hc-v6FfQb_r)G{EU1j1>Ls=jo3I~{J~37FSzX?ABOyJbj<I(aF;OBc$lP*K0I{N4f7KAjz=l;0%Ym(Z&(nf8=%KG+whLB*oMd4>KTU7TgTy++4g#u?qY7+%-cp`oPu^h<D^~~B)#m>#z{85cO!od)r*+RPsw8<7@{69R&u+9UwbRQX7;@otit=m?6cu_>?RETqaK5=n1lELcv^w8<!m%!MvxkUWaY#_)j$CfEoC<(6QeUy{t$tg%{#~6@gp#NOiWOl0uy{-f^5{<5;S*CoRl8HGR1;bzuzbRn{dl*SS<4ZS2gzB^oTTMBlf-HC%hyL%zYXrDUn&=M#rb)>D-=Nyga*@*stc3nSDC_#{@jc14jlQNtnanJD56#PvCKB?6@g&x$j%JbjTA{GmgC#m<)}_gF7z{1M8Njrcuw{7=Rvq3)PLxKJoC@ij7cIGmSK%93Uvt_^~n)=V{^8GOql=MJJr?g4EmcNgRi9P6Hw{gQ-Wv%JCAeo?slm<B#aarXh95iCoU6-=CdNjDC?C)~0F(U{Ia0rUnodxztP^#^iLX*t@GUH!65CJ9}McVf>=dtS7r1FHRe%KtmxAY!N9>sxiH}Hr~_75ASi@2Sei_f-vRVXzlsDZsAP%5|zTw=+*r`J7k87NIK*Mr9)g_5nBQP$@{Br{t7}xBBuni$BN4zPcObddnuhh<^)y=fg4D0c7FO~H`iD`i=%rwWaTtBPEx1J`10~(ycjnuWgLbn5J^GEqmKfJ83(w?@q`RNjv`DL27aD}&K3aNC~HkTON(SE%_VYHCR-GgB{QR*(ZlMtW~x7(ylgRcX}Z9MW{d1<CM$L5wN4J54>S2b*TeUF9FM^8<ZSj_UMKl|2A4aZ9*@sIo!^~@uH%0iuRHf{VkdqyGLgRLQn|tAy9nXx$=-+-cqU);Y1a5L**G!p=#*5~?ej_+u*WUui}7OeoPMbo{;nO9))7tr>0PuWs@Yk^$~?Qb=Av7@m9`#x(|2KWRFl2O$EVNgt%~9A-doA^zsg&WkwfzIj804NObI=oM5{CU{MK<F?dF>DiFJ#{v#C_5=U7Jmy{sDnzm+$|X+vof-Uoi@tn7UOI*wCsO?yEcWQi64^(d08J%P^;b?%3fak5-mJ!15u2oLN(tXLYdXqPJSNf!Bj-u3uG50Wq5zSX%SPh`1}-41LuB&p~7)COVq8y+w(#is}nVSpVE7)qUu#FF!(pHa-$5Xqp^sDM&nE~TAOjd5zI1Y!D7AoKqT5W*6+Z2y?bGJ|I9$W7GmRagNjIawp)Bl5FB=HcSE+WY|iAjSat%f*$AFR`e!9?PX-4FgvpqzG6dl^VRYzS<)xw%!h?e5Lu|$!N5MRLu_*m3mdXc^2e)%VIh&bt`Jss63oc=JT`Zg?)Ac&i2~=Ve)1U?qCX|73(rJ(imi~rzex2?8WJ9GCt8BPcJ7I_^O6te6cutIUBz|TfD)I*z3t`K3<fVo{wME(jLE>&8M>_vX`^z4@Dx;?aKPAHpGRU@Fams$o5tyxH}X^UP}En_HTB9!9AiM<T>zEInGS5V3LMqe3%C=orOq}9s=|R@It)>i3}TZ%5PHsfT0Ggm3VBB)Km>Pva*o)uvh9Z)vR7l_q5JZT~{fS49_#?Aw#U%YNFX>K0SXuL7$kwf-m0G*G9&Xfpd^tbJ3~C;{me=Eb&m59AHHbWDu-nO&~33juetTq>+TLLw^NP^#^Rph6pkkU%;*koqAg~e=j1-_tyEOk%LmDPDW+L<Y+zejI7C<IBRZa15E0X)xlO%%aSPimZT@dM)dF!FMxy^xPs>(<4I0RO<_f$Lx*`0rf1v8=UX16d__1ikbqJx;3C-<_Yxc1%XZ?15ntK&Vf-$M9F!f0KXdFWt10CzaEOLQyyF6Yx4YE2@p-n%M8`hJXb)Jj33vXA`P4_;r3n_}n1-Qj53}^XQyWwjWSWnbY%KUH?=#g%D$4YX)VE+}l<_Karw(~Li=il%x-!}uO{Y^pw)63u$;{}}VFAv%>TGD#PW-6vb2)x<J{_Ml)e}$UIX?!_FEZ0Z1fu-CP#cEagz3ik&@8K*DL<l#MX_pXMf9Pt+7OCE?nSBfa}ow(b+CQh00&AV(FlK}0$0{c1>Y)4%7$tPg$Gv^B8p?16tL}n0nX^43zUnw4|{jWUTJ9R3bg3^#ITN>B<WRL69ZgDw6<#~#P)z444A+G8i2})H#Ir6QjK}Rkb-$x6FXUfmPs25i1|h!S$5L&*+8Hz>?QY-VQ?QoHj%YnBYsK&A1NAZcOkdl=}LO_`whyXj-)VIUE4U4l*HfNQg*hI-HjO=SN|Fh|LF{W`EvMI%N}0;5kqna-&D?|LsBew)I?Rp!odF3(bq4oOYce0%Dct$#F0G9wP2U~;!l582c1C}ZxL)vtgMvj`hXg4xZ<X<OV`7{81P`j9|SKGgnjkmT6cQQW`~*v)Qwmh?{TsphVKRW2cwYw^vE<R|N1^(X|b>`10EC!4k+IxnQLRZyY<5xDC7vf$Wg>O0d80G%CcA{DCeiuE(++^mjE@phrL{+ix(G{aK0Eu-~?G=T!Z;}5-iMsCOFd0OG-MIWMfh!2&S#&4z@Kx3aJu2NoiNYQaM;5btgQn*r*JgdZ7wB<hKH(9Fdpw7*4?}tmskCMb$x>?Mvgx2OXE@RPe(>_a(z&Z8Jlv3c4ES%9!LW)NG?Hmp|VHi}P8`q`lfj%Pd0)H+xZ^hiRZ2Znqwe%Qx9_P)(LDxC?%v&g87f(V|v@Dd};4Z{zOCBt-Cn+mXVA^1-@RKns=wu!LJqxCMm~b;MXvpNJR20qZteGCODPG+?jsc1AfVH`qix%7?k&EZ#~Wec7wwvly-ijhR!_yI*Z6D59QT3&Aqih^;N+G?JRUDsE8(@358Qdr5kg?x1YBS_4Tc_AuAiAnEG5K!MwZi0%vN%u^oMaIbY5T|cFj2*0S4b*lPXP89KAWtx$N$;8Cvx3_qgWWb`5yX}LPq8kLM7ihJpj1OV4UV|nHgePwIN4~SYSvd?Wvpu5kS6^OZTE63P!bga5{ieGlf)$Lv`YN}52C>@GOVBOjyBtY=mwj#kJt{E}sk-#EXdI>B;4T!$TXt63wPfK!4JsQuVBlo8g?y{hzUWkfg@T4G?cp^isysEoY_C5%Wl_u+#UzSQVpa#q#M&vXG}n?@x)O#D?xZE#x;&S&>E9>Ei{`U0jn^LJMre^mhDOoX@2}Mr01^;kOar2n@T=D)=2S{A=;_`|6)pH^cCVrGhK*rm`$0sl9E0(e7_fwW6nxJXBH5SdDiGeZYayR0j=aUR)X-OM1p79N70^j?xECFJm`qG3PTR<is#T=iLl(A_Z5zi~-h{&ApC!o{l8ohmz2iK>JEOb63%t~GeD4>C2(7-!D|_bp+zIrqeo?!oV63cfkqj*zi|d1Qw4v!IPm02yrNb*{FLd%`09LkO-QZ67nF|l(Hc&tI^E&Na%9xzZwy7sj=>v>(4f+*R*t5xxv$Ms-UQDOw@Qc_=LctOtT*Zd@w{QP&b@=w)8eaF`7FOU8(d{k3+uIw6DaGgPV!jxkKao{7<tjI9r=LuZ7t`6(7$z=YV457d-XWsdD#RjMv8UEAcn5grt&Mk%3#(AREnL|Y*^P-MFT0<&>r|AgZ<!EZI#H+{*{5k*Wtb@=N=+>fDG95+!ueTXO0;F)jo8<eL$fDWFRq*RZgRv|*9~b_T(Nc%Ti=<vzE=x<MXYNF!iFBgvKk(s)sl*on}iCmKx?eyL>wIxkI&C&ENN`zC)$KlMfXwmFThu!(yxM7o<|T+%#J8lMdT_V<|$d|kT>>7`$~Fjsy;DS=96d^il*z9C4@RH=Lb?rRmkn>2%rw#b?gA|T{PTV01|LtzInnK!ZT?7@n;mjw{w(Vb9ADZKIITa5n(hH>0}OQ0!@vwxuaD^ls$Hqm+bbWS^{d+1<~1tTBUjC_*9rKULFt^ks2VHdKeNhh3F)=f)3J4N%PwPXdKp_CWWo53vJYz(@<O3RQx^D)8R|syQV7JmN#?qZE2GV(}}{wd&t-n`y~5=LG|~<ySj!`v8PfNMqB5s6*2l);419gGiHPb`R-gi?YFkaGHu%^OS5Rt5oUF_)k%+iWF;kXGd5yTuh`bCYAIiIRj+n@NiVFnrDwO*x}^fOr<M4`qEuYeX5M_TU|MsPSB)sC+U%>e15#o*p|1%)=_1yE{cqs+TM+o&Q@}S<_%{H(**$kOJ4|3*0@C+jm=8vK5e>si<@2w@b4{zygl5GVb;B{Dc?JY)lU+~nNl~j!rP9dy%x9-g3=6g|0RnX?^<_lu8Bh+aMM){R8%}CkXyjcmvIGAn*sRsQb&BHDgZ$xh6t4ME^pk2=jZ8Zv5jA=_8R*B|<%BS*gA<THQfMpM&a(0LIZRaB0jwCT)=tuj?KWx>@{tyc`F-rAoXmxt^~6*+mPKNwUk}8O4rWwIvcZ&tUX3wHg|ao@V|g*iL=I}F{eg@N(zftQbi~A+Fk#b5V+*ey7ljz&I#$qf@mlT{VG?Z{$9A)8mdto|2<vWabKeK9-GZST<8X(Vs_fzA8)&)(UB4;I?J3C1jeoj6mYq@C+atwtfaA+awLz8!8I9ud^MSHNjdxL~X2`0{#t>}Opm3&8Rw9?B=^+2Z$S%$P0!AwdLFc&hnVC4~#`|PEaDB)n!ENEc%}7|H0)zf2(RUsPED3k9%bC03?mJLofUqV0^rWxCsri_JH0+Cin*pENOVsMwC^8?g13GA^o{nOTS~yhbb~IWbsT`BGG-LM@%P@+KJr}q3a;WsHTbOjYu%p!-z5fEgKd{;', 'ce_install_options': 'z:c-qZfZFA$ek^b&qfm5oo(wwRBW;e-|Q%;>m){J!{ONu0CGMU<<X%UjRrbvdQ?9p!azh8F)e3L+mr0Kbv54#o#0^LtH8jVH+Xti2HCkPGO=00=1&~hENG~l<pW`<+3aKqWkHr4@qaKjDbPU!EM=UPq}uwY~OynA+bfB)dRVG#O;*Y)=I_w?cYy(Q{}M@;?+ua@vXcDdR)%gcMiG<Eq#r#9}pP?x6p+;amfbp50*P4j&BXTA*K34E|;Kqiuwq6dB(A#<Od0N-r8XRTK2Y~{OKrt7O+xbwNLGi&R)eh8I1ZfGF0!CCakUweih@aVT2h>uMGV`&>fz=P=P_>m~#8R5pZ9-_BX_<43SnJ@I=^_*R?_8EhJE%;z(^47Wh<(m9!^keP2kMZApYdKa@%(HAajDETvcks*j_0A7mKl)`jp|$pnCo9~iYt|mJ6^Nf5L1J$-?9B&A=C87n^}cm^Sl4f7!|{AEyX!B8ld(P-k3Q=WgO@Dac{cw7(m!Y2ZuckTIMps|S&qq}SrbGRJ&MTaob@NS)5&-+Ug+cA?H~o$mTy7+5#8|1Gi+nY6UGd0W3A!>p6l#G!?I&!j3>S|oam>u+-iou+*l!~5OLqTz6Mq@5;A#UtsO0Rv}`*_Bmfw5EeLm}<;F<+;nFu&p%(0*#<=Lla06}Wf=aqEAwRnhTEMaGSO(7yH#I2iINXNf+il!fz(Jy1d)RA&miYMw8{^K}a=5k&xF2NSEM54@<WJlNWa(w+?6yDE=Y!eb2eSh`L@H%fS&$FjWC2IE_}B2yNnucZYBY3RJJ7aEkDBd|hC)F;4nAY6&_jOVPQb&qR4~)u>;5igZO>y~eh%D3U@ILFT5~gcvT}W*<~Lw%F#9mjM?=uSyjH-pK;Q0i$9S-lIs&jMJm^Ns(*=fnLkFPYv8Z}J=+6dJE!3*(qD$*~y9EV0T@V)ZN8a{Zq5H_4e}lYy9{$?{Q}FEi=D!~~fO-7c@WXgA8}y;0b<X}fHXdz3^wq-O@y;1NV$u{($PQl$qFb$r!(*H5yU$&)htLvOLW@itTTE_844(Xjfz-l1d){zi9icFm0hws7WAD3Y5wT7vdkJRLrynL?89O_?WbOkRSWy5vZBoKU%?gs=8*Y2aFYY`kjX)=QtH-s$V@Uy-`-0Cv|HFe%j3t2*JtSF*H_MG{EqPIO*qr`k*gGDv3Gc?P!zGQVCHg6vWHAM4OWV>B;7b@JT^pXiH|#*vz2*LzE1!qPli?p!gafd1@QklkKyT_H2#o1avi;`G<1-9fLBvysX@6Cz5a{U6cd~Edk2{S0j)i*<h!h>+3p~~E!B3(kRC+)P2K+WPU|T`>B~#Z=vKjXoNKw27vcLQ!<ly?uF}55W0(M~fMIDjs;S(&^1y=yAP`jn!xS_W?aVc!AYj`-awBv{PFUw};mDK&KRV!ht`zto|n=}#Wf3jmx2R(j^N`2Krxhg&tJ?5%)HytV7V*dde<~(F8R0tNj%(Md3uBcJyuS^iuWt#SEg&TJlYT^ldD<8?<T}2b5%UA7H>+s{&c}K-*5CTE6r2Z@ZRv{v~;FaimdI-4WG%fnt6{-7iiFAKUXe=Ty)%7Hu`9xA5x&j{qK-`6j0-{5e7r;Rki3)boy$kh`I?Th)vQ1suYtdzdNy#XtFfOr)A3SmJV{vHLR>snD*3uX6vTH$4z_v!X+>lwfVuu}(V2;aRbY59&wt~SaHu8ntG3J2`$=P8CX$9c+EUEiRPy7IcsBg4-yU+#7Ko&QDdn-I3;X)jIAi4|Ku!HAGPdRu&ouu`_3U77~ETID(eD1#`<G^}$;IjTrZ!*^h;}65}K%Wh!llgElnSDMK8w^BO?N(0VBc+RmEfvW^!M-CE|L)*3p<3U)fb3L_DVk1+X_Y6RtzkKhi2@i}VPA=6b_!13&3fbhO$qQt!AihOg8}y9!8aWAs5^&TgMDa4FKY;`JcD(_1bsZPTqjRdHg%(Bgf-(fH^8u6bbsuAhJUxW*Vo-KgW=a;KVE1X{*~d(!wOX_!kl3a6TK2blqG9QF~&nFM)_9vjug0rEF0m!j*R8Ju5x!2K5R81-+3^ZfT@9K@{(cY$f7TpFCjnpF&+;_1@cqUm54BAS1Cd@7}8yb?*$sHB?)eID$Ds41eHYS@DQePk6m}QvX4iwNQMfhCf65?1vpX*5Hu9$4K%7RjV1gSXxB6hD`^iq$F!BB#pM0_5&XY|d}YZ3`6`G`q#FaFl&%`4lRjd~KRouVrO45Fvz$DczYMinDj}-P>($C0jbXuR>M#+2GSL|O#qv~qyq`^O^>=sU>rojENR_T>rBkrxC<2zyl?cgM?p5ob!)bLRULB8GvRxYbHxci2a2v6L^Wep34t_?+VbqYW{xNU;Uc?z2e8rd&H<=Nz`Fy1J2eXC#eppHg;%aKDz|tsIfII|a@dNAC#s6A()lw3en(6C}PI12+Jvp{!r^kgH=glzLdc%wz%<iZ~0>FehgzXw;(9JUa;YRP>EpDzZ7*0e325u~v<`QZlKRhuyXwi&VVarqI8s^%$zE~6NRFYcczXwa#%k9=U+pgh@sYG@hW@>%faGz)964>4)<22J>xweT5ZWyPvaBjccprva|;yPW{I<8VKfnADkL>1>^6%H5be0K*ZuhFN)wYp0t%hM7XHr~zF**U2o^ZsNysP7y~^pz$<C7HxAl$4`yD5S(%$Wjdl@ugyTG3K@O78%=GzwlSLG&_e)WLwNwfpI1O?FoEpj5|867Ew}YTN06{zQ_^0<LWuwRq-4ZPIx(6RFmOaQrzMaY6z^jy294HWImx3=B@h#JUNViwSo{sh><QzdaxHD9gO;(YWTbzewg(Z1AQ^k@8*Nq)%PU^k%MpQPBkP}TIgy5E2Z)jBl@zbN3@7@Lbr0KB^BYXrBNcbYzB6db5nJ2Vdz+)W!TUY-cqZqkHOt{K2ETwzH9D)v){9Ky8sMk5U}g{h}p&-`xEslFt516stTap4M*2HlrN=Tap}5>MZ{|a8H1k|utmSrp~D<}|8F(x9pR6&-4eh@+C~DfmXzdDPuWb+W8Zq%g#|H7^s#Z-q+--kt#a3?2AO55l;?UlU(AN@?iS_Zlj-6$=RR2!lv+~&R0$8ID%Z7S2_B06WChlPWhd!DN74*^WBC}TOH^@+)iYjM-#Nx-_}8VqGr?(UFI^|tZ9!GHuF202CUBGS{O%Tqo=%y0tt?&SqRPhd=eBVH_0(4VeHDYyida8lD7_2{q{Q%dlm!JrY8fT2bNrqq?N)c2UnaTAD(deD&!D?avfGYh=a@=SCwM+8Ic2+XpK*{5eQt!wFm9~5BL?x9N|Du(OcO4F6Yf#kAvykvx!cxw<YEXN(DEpmbI-T7224Xt-vV>pWis30l05+WZ0DV0DF+a+dB{ceimI{2$m*wB_%2`p4_Vvc+zi0C-Sa?X203mh0x9JA@=oPx;qB!51+zjSVr6GbgRCo5A+>TKbODzR2(s!b-kh|X679?7Si9R1ZCl_xcVuwA>OD_A%F7wK%wv!wum{@(TmmZ$R0Cit{dBHRN4@^wb}(L)7$MXj)>qy%YFY}l)9RcDamsQd#uVrX-EI9)M-#wSGT<9G2oF;&4;850QE3k*r&P1rt-fth2ZgQ>V&2QvqYl)@)m%dhxM$!5(d=~DfN~)%XT^Ob>zKh@LW8hak-h{^xynMo<miTcr*tYrR$GpqM2Xjx)uUnLYN!a+*kDL2Z{iBAP&dF<8KvlptpZP$?>g88WvGYf5mKreIv<YT4`u|!`~~6jOx!F*O@8Q%3h714^P17K2B58>HqjhY$Mm)!Z-jzTv#}A%x1eK0%~DofKuZ=lG80YY7t<QFG<)!a2PO1oI+-nc??!`@s&ir-iij)Jml!yez9i!gAqTSsX~1g?JazG^p$xdQq-%4-(KGur8VQ8u1to~9574k&jx^cY*mCWS@YuEnIemg0mAM=ZdSm^=Z1Pc`e;kfR^HOoI!;k8QzYr>ow&O&2DOH6K#bRn$Uq7kiRbZ~6Up`-hQvx>Dvv<&7(BN=2%316c4YEFN2_s(nv{j5r3ZzAi2-D=_sw38H@L@P#z@Rl9-NA##hOI-o^2e?d(0-HUpGLq|tJRy#PKlH1rre?QYHqVg{Wfd{&1w{91Xf2D4$oqCYb<>?2xL8~?nN8s<|PzO6s+Vj6A7xoxg4Y7&3e^Sh??TNk|~k0HFlw^n_TWWY{-n{gwClIX2gq5p0RwC%8X=af~2ZOV?4oJjLB)4lF6`~C+>$u#v(;ZzMUZ0qC(%?MASmEl6GK)L6>%J%F$Lokr|HdHnPGpzv;bS$T5_K##*KDR7Q@W6;i=fpVeG)5t~{Cl_!$KOQ2Z7O4Np>hTJ`HGooGZ4O)d!ZhnV|Mkcz<kb+^94Wl8>o`x?pe4)jw)zvJ;wAcR#vm1;}jOUBqXw-;*p{6ZQ7of0?h4liAzg3b+6R20xuI<w6db<bk4K|G?2jt|kik4_=G5^=j0>Ci1blab@fcsB5fum2u#f=VSO6XHmwC=ozb`;X4bfvD)7DBOSy}5bL(SlyI^-@JgW>GKNd3j7xnYq&og;80}WTmg|vnKRY(2~|Xq=w_Jc6A1Da_m7FUo};_W{el`&|*B)IZI1VS0fguM}udZ6P?MP;!t^DdohHSbz^HhaYv^!Ax_L~>X@S(O_6q$-D2ZxfsLc~=WBiM?}M?vm`q0V(xxc+<YguaNz@3RLerGM_{~ExFG2G~`cky`?-;no*;r;unm2#vgqC_=Zi+Qp^)6#l4nBFoLV2PpMT_Ps1dG?qBM4c`beE6ZuMz333tKfm*>^Ej35=6U|C^7%O{4bM?&+LO_b?PY=WI+VF3}NK^5mGvaU;U2y2vnhn3l32rzX+~2}PdpON~ce@3$E^Yif+=b01xxzzPeNit?t@bu7s=-Qp!~a&gaT<G&xC<CM~)wU30t*!NF=2ZOW?;05$Snc3ECFdO{sZa5z<1}|7eIwquWYE^)3rF=N7Eq^tNghPovu1`BaL~)i#xrX6-1u0dW`-dAE;H=f2QrC6G{=vq#cl7B9E$VTUc|PqeZg8{9C#VjO&k<2AL6wFCRW)f~+=uT!>sW77>j^1p@<W6YNCk%9!os}})*6cQU^%*J`HgK*RR;$*)|Nplz@zK$)iJQ)t$sb6MJXaXJQR^49kvm!Tz?ypR4QI5>Z*GJh~;R6h&qp7iB~+|qGl@x2^)l`h6>O|_t#f~Yq={^Zmcilx8LjE42a<}TaabhrjOdGM{o@R;K6;bkN+JS6l|)P6WnT568WfT)4*4yv=ZbbOqd*g)wd5hfM2Naww&-K>b^8QJeuy-de>za7$Mm?wzY+^--JH>WQmMQc#NsHBI~xa>fiSMq2InM5W+F()wRC{{guSRO^Xt;Y-^djiDc<|d(8+ev$<UTRGpN29WW#Wvxx94RgrLnDb_2nxR}ZfF4_YJgUe;wH70gbigjDl@OzE;D6_-l<6tn=2iL>GT&<+a+~F!+L^)z%0bNx`CC^$wkn3BgMZ==P)t%{Al13#>#5DSy7j&_L98LT~RSThBGsS%ZTf^Bi(Ig%}z4a)E7TZ4RXC<~Y_WB?1rleYx%t6ZeAxbpCyV?Pw61oDN*a;d}w>A}_s3cI_p|){dTp6cRb@lbm@XaQ(h1I6zlO>bpMYD{W#eEenZtG`)B;nDE5}GJcHTWYA7XEP8n_V|GRZ7#7KUXS%Gqx?MB0BKX{FJE?lq=~IZhL^CN-V+Z&jzR$)a*KDURdadMjVQ{XaoBMwn=HQ>9t_mjnV#I`_simN14Sq>3`He^@a=7n92CM%mT&HH%)sP%`;UoGZVE#XeSABn<qmc;G!9;|AEwxxCMu5YuUCX)rYk&G-^l9EA?=}>}?t0Wy&`#xQ4i>b`YY7?FQhFnmhZ|k1&Z=t56?J!?O1xxU7Ny0c30#u2J}rX`wd}WtC0%Vlu-sac&0JccVdLMm$4Pff*<NF9+3cv-zVLpkJa)x{<p>@#2Te@Bdi!@Kp7jkeG|uT9R=?=Ge{6<?XF9@RQLDy|<{WP4G?QfsqE-s3R-cqV75{;06V0jZNmz3nmTpNNu^iB(fdgkstzJ`QhPVV}j+`;QeecuW^D}=JVG-N9|R(tkoas&Yog_>ia)5<4_4xB1{jcFW`e?nQU9F#=X&~g8P&y-?;1aLh|cKC+~ifMzXck?$Q8TVjpC~@+Jwq87bsG?y9)OWP4MbS5Nx~4WCZ05e0+4pfWD$Rwl4mTRcgL?r<u(PoRVxUWvdu;)(Cp>2C8+8E!Rm4)`tKPN^-1ZPB?M%7l%<?X-uxzxCU42McFEXnN?XNA=5OvD)S4V>d1fY>QYc=IZ_3XjDlS_`&PRq6*b7lf}}taiP6nM?}*SNm?vsu0I)#2K|z!PpLk8J@M3Fp_-J0hXMW_o&ltj52BmKK5zX0b0h0BP=6FXPMjP;0tOq23iXW|cp4E6rUU)D_jz7wi{!yKjjz@;$4w>C?W}I<pqN+RGTjRvBQCkI+{B04;N^7UJi3DORZ?W;9IBGX$m?guo@T77Sf055fLFxiuBL(au{G?5jwx>aYiIHBoQX;)<w+25w2Yao8PO-WToh5lTJoF2m7`dS{}M+niZ7Kyl$F+B=u%a1wEZHYvvBK0T&QYi&d0K<5`g7){f3hj)%jr1(9W0s)OdnJ!DL2BnH04lI=}^Xn2S3G4Eq`El`@Y4zbkb<AC!B+<st%?oOAh(F*{Bo6fBVT;(^aK);gPotg2=h!P2r`-Cn=Pt2J3~-X9Lx+TME`^+srXU+U}%Dp_}zgk)JMbQK)0Z}qFeQ%S_AG`6wt79@kVy6IchwA@4MD?7iKzoUsIdr3w*k*ANx;?X%Rw!BbuYk|Asth-7}*&={j>XY^wXsJAu;##NIKOebI?IcN{QTx$_ee!0(wH3+`0<*##?1c8^fcMgN$|LuL)#(MBaGE=#Yd|9~n>+-TX&DaQf(%{2!e_qm{FePEnAAt>Eqip_XPcXA&WJd963liN8sZ>Zv5xE;mL0J6@BZ||A3FsQAKwNUVf<~#IV}l_?_$^qGv9h^ew{zN`k|R+&diJi&o1|D{BvdCx#jVMBvQ2>E^74tmo!l#H`6wpZV+0_$333EQgDW4t^J1Tuz}_KxB?E};pO&7f=Fd>9nR#{kCK)yo2*ut5`(cs?89^qBp&D)(2Ww^mh#{(8_%~YVycYgcqK9`%4EZrkBV^eYh?1!F=R-+4U<C_w;ZJ@P-JA{L~I@e-G}{;pY{IDp#Kps7QebEwQ!LAsG7^85Ooe#rEJ*iabHs4bZm=fIQ;b`J@IJGi!}O~uEoW6aa|?c?!KP0U$|{sKhvB{?#W;a?r$x}un$(orla0i9C0)4jR#j3(KW!T(OR_+EAx46`R74bO7PzvjFJk0WE8m*b*Hv@M^YdF#5%Sa?eP+)>7KK|g8^DYAM+fiYXE~dld#<3CI}2-a%xBKu@jz>avmPX(^h!|Fz$Ve$;MxTaQq9C^g5M?;wB(E6h6t@^!K{I!@E4Qqiv>(r*5x__fEoi6z!04$ens7Gv>H3>d*`znHf4Fssv4G*i`2{x_u#TTQwCtn*JrXafqJ>Gr-i2!4tH7r$l0pTO+HXaP3k)KG^B42P1JGW|7pK0gs(@L==1_6S}pv_2}|T8kSQtXVG+Yn5?%86O8EOSbWkjNG~8=4d2g!TUm=HpwIs^pNyI5E_dk7Fv^24!DMCu5|ziG$hH~<q=*(Z$JR<;(tbj-D&J$gtV+z7)3?GWlWfC=skONmH^<AZX!4rk3@+A6i%E#l$<Wm(MlYdTjo}I-G*#i7i4*yw%?tg3mfF9-<cT~C_c}xy7P@SKm%z#WGvX$L=wSaWqLQE(%!t57acr1@9QAbQ@(<m1mlXW31o0=#rpPt}7+~m3=1_Rt59oNtH(hE#ZXU^Mr=UQS6eJ3IKv|>M)}>qxBB;0fjC%)hou?59p+4~BMXU>jFS=?FU33^7{;z<OzSSfxF_>8jzXg<)I4J1$x~x+d76Pc{l}$m9sL9eu4)i8_u?KiV;ut{T7fPdqSBR+kzb0$aL@`ZJmbD2v)Hf=CCb&}zz!BH*iG4d&L67o@u?CIaX0BaH&I-X}8No{hTjscO<A~T1kb&G07YAyRmbB}Wp|MeDU(SOXSfZG2b?eHr+tUeqnIygR+D^P<jgH-SVGO{STPOm@R4#XiE}ch@i017ejt{IqJQyt{11SJ`BE1xVL|<@mc*Vu>wH619a;d#%b(tywaaMgRLrfKj6YtY>(ew!%VO~Js<l_m{p+Gs*vudx@`6JZZZxY;FNGVPkN(tbFEax~ICV0$NxQ}-jC$R#PuYH5|t!6_6*|0z~XmaCGiz*{hnW*uS$$F4XymoIH=Ab{k9*h^m#b<pw84dfN4@5xo{KyZH?dUPl$%H<kx+PjGz_$d^(G^rN=5&>4C&i2!S7B;oG)JccZG0Z+6y(*H6p<)pyKxaA_MWK{87N-5&dTz)lmo-C!YJT>FZ4t<eUFER1v!Y5V&GMWbU()A(-@ScFT*WIk+k?09jIN87|ZaJ?=_brJPMnu7*L~}1id^=>9I01*(9b@LVu^0gN{4}9&owoGLF%Nu6NFSYrP4nr`dd!r@%?fYC4$@qtwG39Zup?Dbf=)PU2DWjw+%6|3Cr~osNP}Nx<oV5!Mz}MX+QU!pb_`)(LQZ_c?8>zrQ$7FMcWUly})O{FH2#pyDkwE@-2eSo=rqN2u(A!eX71u+Ao*4lT2w;1E(ta1KQEXgh&XK(}kBj><R*Q4$&?LfQ!xWL}ndKwF#S^p?c*7fH)WnC8QO4obl!Y0lH6EPXLaf(i{k4%qh>K6}f4yjbQTgcr3x_=dCG;Av(n>uV-j*KVcU;kQJz(hW$#M!q#@xTusxm5PB8uM)JDY&r{K%YB*lxZma}*}GY9+`qw7-rf)YF;I{HIXJzTpj_NA$mgPI&_&(6l*^RDYQ}AD1pIAWQADI;Y=J`lm2W+Hsnm2PDQCZDHYy#*eqrv#vR2**GM!CsCur#;fYp%8Bd;oH62PD6zdpykRxI3kHgBWmcFy{}MQ=3ua48;sky8k9QN=mycDp~ZD<&?YUK;SqUAH@D?>_4v2cO}^uTV)BWO9l9fTW85huNI0_P4X8Z3F?+=d_KUHULjntG3~<J;M)pw@1EU=aR^4wOaT0N4xIt@8i(h{eA8!23HsN_g$#qOs?rL9q6@fU2g~6UY#>)&OaB@^=Q^lkOx8nxIGYj7H54m26s`?gZ}~^8e!<SQ{Q2QU9=bH4CiB=xU7qZ4Ab3XUkZ*}KtNj;turLjFwN*>c#$dE7Ia>+1R;M-q1&ls;0>x!=mX?HaEEDsWk_)hV9%6uyp7@W<OWZwybA!*w*aYyXoB|=LM?^|4?uSJ_p*2fN?WwY*za&K*w8NvgyHigx1QuV3V=@3Bp^m#ZkHZ#D){LlquX7$gUa_hUEv$Rw|K|X&T9(<kF_U}g0*5&)7TZDmp)zoGPAaXH+A3;*M=hJ_)RCfxaES$ad!N$VuFVW0=ntU-JIGZZHgO6v1v$wB@2<_UgwpyPAy!;_c_Dk!;=FeGlqgqo<?TNFlotxVo@YteB!Q>oGejk7Y0l_S}MyY63^YF$O_n=aPRS}DbRABB|$blqR3)8Mw5v+6}A!O!6_^L@j~11uTgED<(#N2%5=?(pJcB}>y76_M&-L~=!k1lL3vHzc*b;}Jsv#H47ON&KHcmF5b|xy$&cM+7STB7%1!2d_FpXdvZ$4;%6NNCtYxKiqcFiV$_4cHqzx;>vUfh03u1yz5grC+S^FR(c>0-!tmz_k+j$`#B6f>QYci>$7!wirlSMU}E5_z2S{{Ir{q5H9AMuiaR*A+<m^Vdp+LKMo#&G$;wM|YL^0eiJlBFH~49yfbO6Nm~(}s#0{D@aF%VUY+<Wgp=aCi=O%Oxh&6*q-6(F$*LPFGQLlc=x={Y6VKsh%oB?;RR-4$N4=U;~9NS;i+g7;)0}GqIJA&roA<39K)}FEGHs82f-y$D!}n7Mi{mc?@zCZ6O!(3I6%pp?Maplj%=!pS8`R%`YucR*bT#!f{z{A6F_PQKu`E1(oHbWut-!P+^NlXB?eu`@n@#7I*M}RQlp1i4<8mrcq9_)#S*R^nI#uRX75ES?v=^8)^%ohpw+Ku4T*t4u>+T2Zyu6dgP&F>M!NXm`C|LF01OVZ{j`x{@EK*QzzX&(k=ys;UjP6KXSd9!r=k`y*aE{k?NBwLS3!eUIj8PQKwAh+?-`JCYQIX|M$GndL}snc)=QfvfLfsX&>Fz!$i0)lW#-@lon{jeBq?WP6iWvVzh%l#csMVrcBnsq8lD*;{o{LqR#vKb0*f6am>Ora32N^TvI1+K624lF7$-UxDC)-_%r2HOS5A+5$?KplIrACMR(_!M#$UZZ8tM53KBn>eD<gcXlyNKNa6`tb3Id{bxwV`lkS9>0@-ee1TQx*-9&l|${kTnA1R5JvtBBF_P^AZfvN', 'ce_install_config': 'z:c-rkfYjfi`a^LkUxXgzo_he<JQk6>SqEvhy@2)Q%douRy<;v@#X$i8prbrb@*`spw-_s8O1PD-;=T*B`nW|k&cr+S~Mt7sT0fk|Bnr=iTW<gfeO`7MT3Z`W-&+f*-JWub2fhZn^!Kx~M6Vv7(FQ;j)zYc?SEvjKK6Z3SPH>1Je$1E3hkX9nNJb!x{L^n50xy<wI_U0xY1&6^htLv<|3+B)+m@d-d4w@Hbvw%XZr}A7ph<uQ)R(XcNf_t$E$|Bzcj|))*%_42M$@ew<Z5qHhs{wte0hlRFqPz>L@)1Y>aC5^r4sLGV!Do&5&CO~1m8S&=-rQ7Tm8Vkyb@Q@<??{zuJ#DhGs7K3khBa9|sKgw=&VqSWE(5@&+A!+30=fytvA)k%qu}WD<baTeSrC>fw?rCccLlVb4IZ;*0p*WrRUjP(VHgewa+1u~&AJjv5@gF&Sv5gg0JTy=XCRAytII-tE_G?WsTsx$C^F5{x&~UxI$bmbTtq(OhO4w$z)Gn`@8Ij8sW#(50RN~(wJw@$DMpf2l5$0es2&lu#D9PJd-7k$e;?}aM~9b(r{_Nz1*a#;`PnHoyD*B+-@ZFPJ3hNi&JN!m8x=pFUtA`KrzeLOPU*=TqvY-J`=5@J(-SDSAzvIHy+6LRu{z;toYO40ICdwC?2{mEJoB8U(}hT8S=9pN&107#z3q}*+@;e^;%h9cdiwy*O=rv%up=NTK4x_T4AfS1+QtL%aVl0#a6%I~uBx&c2f;rD;-i?Z8^zDKkD%wBICvf0mSqDwAYBDwc?+zn$ukv69~&UVX0sAw$>9G`YytE3a76Ev|8N{aav?aPVTnPaU($Rn=wr;X0L0UwoP`wRB$Yt;1uV2@C`qSESSo(Hg_ccuFNzV$H=4DWgNVzDtVxon7WsS_V6QQ>Cauz>Sx#T#;NU-kv$7E57IA1k!q&lrI<*z+m8hb4qyf*vCv30{o*3dbj0gXzMWCGUdr_D9gP8FE4>;v|9L%z5b4AFMx2PztskScH)zq$r|8bp^;ZT_asj>1J5F{xZNi~_w(`i#yn+djvH6fZZsTbuV(Shdc4Bk$jbjc*Ry4EGAtx)HIf|0wbZLNBYV0A<>i>wO#_vDn&GDDwmj8I4LY3Of5l!8_XY9U-=!hggBypnyd<DTA3N$5_UBwckcx6{@tiS@TifR-$RCq%ghaQJ5!glaKDUJXV~6~@~ElASiQ+-10@Bk>Vfc$zh1(tyGL65j!_@ef%;SydL@wYQtm@?mdYgKQosptv1ytJu6O(SK(SAM36>qQ7Serbm_0CXnq$ccO{Hqn{7YFOuW4pH9w>lcV#qA5VTtem;MD90FCscmybCtEi<P45J{~Y-3_p)*~d)2rx{G*+W{@ogyS<q~OGH9Q<<-GG#|-1@fMk5L>wxx$SUWq-ka?jV$Ap=@8k(RJJ3)Bd{{d`al$SSs@JgWb%Ds=mgUkgN5rC9pivth6c%S<MD9q9;EFzmU4rJ;g6ahvznB5F_mqHL9<@vB6fI^_6;?OO(dy=2Zd7t*x*GpE2rzFC>q`xLsB`}M-tz_oxpWFWE#ToNL%Rl#9JQ48ww#F7^R#VZj?1*Sw{xuMY_cO0Aim}*p8l{>o&xBb4eib8dXviL4~yoT)H4qvArn}+tGRjDnvwj`m#9=9=9NIAh+`sw!+yl84bE(Et9np=`2B3ijZ*(hUp=pv_#}_i(#gZFa~W<f_A%UL>+0t0@WZ0(yFQP{1M%TzkU?+Uq9a7!hiG7WCel)|G)Z|F>4%sETAvqW5e~MnLte&h3jU1@NXfHBu&l_MTT{6s0CRQL0SibOi*K_3>L;TKEfj{zfR760aNb{h%j7QnALWS)(0>apTe-ci(Ou(Gcar?iZUZCs3Sz$!cSG>x%FEh2@8PY++aAy)Zw^K8_r}Z2Fz>)huLPaQ367lR$%4lQiburWTz<xRqA3iO=~#cf+eGQh}&hTdS9b%0q_F<ZbXfLKr(F|k#bo{p11qI!VdEkHVl3!O6otKdjR~1jm!xm-aNf&{m`8o2{zs^qtWQvlC@L^8?0*797)n(0U{-54+<Gn>JZitC5X{DmV++D^ggM@6riF+k@jn6-?qdBDCp9F0r)@^uy6||ASP=7woJqBoXvjNtPss(S>3~mB)98g1}pCEk&AQ=s|dYDm7K;1==wUoI(U7pV76zVQ7zJHx`?n_j99r<C@}ZrP3~;6Cd*+(wNik!7lE-i?i{%SOMN+n?5Hxb7PDeTbU{WoNa2;}*e3RxIjuPUl#TZ!?bdA=dvVK(W-ru`@Ey@0s{uk6@z2E3#8a{s7%}%?)=Bg0F@-Y}uy$F@>M#H!k5GFZ{JWG5_~Bn)z541{Ey@zGx?88!jB#2T=)CHplf3#$D9J&BuK?ZQL6d(-LV{F5p@<+%spx7F$u1}Xzuv+qwkC9FDJ*5--C$^Pz2Gdtc4r*#NhHK(x+t@$2=}B8ZZ(uZBkoqW)8I};U{uE6c+F`ug89AAWXP4E1P4gc$Y_EFvYaj|H~gxV+t=U^w8uf|*lva^(^W@jRBUHh6vLoX;KBCV0x4;wmJZ0J9Di0bvh};i7~6edL$XP-F7Au+5pAI>!o@_2r;3ss3tWzI@Rh*Ej$`8sG85Z0gqpMhKLa*tYP25{G%Jmx$T0X}C>>$a-0^t6I_DL(#FSRY2G?WL7N+f=)jX7Y6qQFo%ep6njC<9aWu6uH(Py%>VLr=~!TH74Jqf6jEU;MT)W>MBNeH$2$V)CBX(^&Lr-&$9em4nTe>##9ZmbXHh*$TJFKbJ%J;%FOc-I-84${u~-7s?<Ygqcvo2)PlHOByFlQHf>MBk_xU?AylTjD7H`QsIOAV<?YOE7xZVJgMz%A-0DWhgIz4m#WykiAQ~n|F%2TfH+u5AH-FK&#yKPmqhZ?l=K=W26MwCn3Z}Iv$@5dtI(z50%-}?L<x4K+w>ji43%cFW9Z`kKdgh!q*?)pTA9hJUKn~oh{l}2t|g0`$DuO!f_COAnS<@Tm1gc_|73<EIkdkM0%!>HN7_4tUR$aEm>^He+p06`>v3)Du3qqcJRcIw`xRC?B%1FJ-2AIEs1|o4NIacX>EB1sHGv~*<p!p#IC6S$CK_I(TkIozM<A*hF+pb6w`7BbDt=;mZcqxu{$!?Y!yi*GW7VthCKFPFV4@5()b&Co)j6rr0?nfwbmbAYbnvlA&1|K>Ut4Ye_Z_q*nlc>l?ovOs_P4=8;g=k=bU~SWfS_A$<;c`w7M5nl4A~9?TL=<p<Z6LovX4$(O?DHsA4%?VGskWcf{N<QgQ%ILnXZ6vrnlpRYI&?t#3hPE<&OY`o3||dEVnEY>?K;s;sk*QLNS<h+Kofs`fxgH9a6MRamLg9jM9VozY#^BoCkqZnHdVHjHHmS}R}AVDU{{HBc8}_CfD~E;l@o8ACF5DUs$nAIg?d(66^8fM+$gS1)^YaPO!TanP_R=sI(Boh;|LLBG0X4}}HMZZF~ZW0C0d!GI^K2|G>7^)jI5mu(f!C{5&N8I^?XPXU&(H)VslXAXR~Tmi;KQ;(jo-<COtdYVil*TiKRR~CrkAtAx+jS2K5UKkMpD}W`99F&gGQ+dYZ*984*js>b$fa9HJK85Ue_3GM;o+@>Q&^egOAtY1}VLy23ZBlr!$<S184+Caz$4<awl~y&YI~nK$7_n_nQv<Ie-rME^4A@J=H1Rm0c$l47AINm51Bw~`F{h9f529**hsg7RYv%-%IR71D-|8P@P?C~iQ>D{;sOX<o{ow8-iVN$>_`2D_IY;40IM6CGcBP|E+Ehu;>FqO#<T=K<llMeFy5S8|Qn@bcuePT92(x=3RtI91HTCb2DLLogWyxu|+8m^HrtB{_DFKdS{faHE(5vF4YIU_4HZv8DQfD(!H_z&tl#Vh)V?GXq-RvIFa&T6zA{=I@0S`Hyu^WGaF5c~7*)W(W(Mf~t<g2PMiUW?ij=+M$gA46l3>;!}Pb{#_;izNJoMq$`PCkiBPT?bW!olQDiV1Y?BL&$u{<tPK!rL;5ok5^^9PO(Fq0kO=2QXUr$9X2t!INR5y0mC%%Z~ZB&7$cWL`oBu8b&OBosB^4-GV&_2ZmlGLT)2B#Y@NNIiB>7W+?_APcjYm;dCA6H@2JXy_aQ23r&1C%TVOqu8|Xw^KL6J=ok12h*LvhvdXBUUZnFTsqeEquM=4pZjErXBi(w&w!`vHbKFNevpMmATdo^4#-m*(cTX0gYdYJh$bUPz{Q3ODC8r?|Y?0z-4%n_?Ix5(XIdz)R`rQtdW35ziJI_XYY6(&j-s!}H{mw^D=30CFsrUkd%ogV0x#bU$3W1a2f8al+?ocV}>~`KKO<gvX3FnEr_UB1^AJCfHcO=3vlm+qvoVt34*=E6MiXjp9>rig_V+Ha%5NVZXPys+|eGLQ;Xp^9<M>^Hr%6cb6NMy;v9TzR6hUvY(f$Ss2%vkPKI)r%cPi%MH^|0WC5=ht!g%aA=W^!OB#m$PO|1b=|F294Xl$R;l#&ZV-{ZH7C<b-qycdj~hoY3p4Vh09ONIPoDsT_ADbtg<9d%L;fE_hbT@_X0+q2X}W3N3ACaM1l#s?gk(u+F`CI2LUF*8M{f1!p!JQM!o2-to66yM>VSdRfeT5DDMwP2oD_qHT>FtFgRGBVDXKRqnVe&)n{1+a>CvjjZIaN*YU{<G*jBqaiwrii3(Igl%W8<zkK9fC&k>wTyh&(5&HB6oTX$9LCNoihA$w$U^cQ#UQ*X3f#Gf6z#ZW5*xu{qnpS7W)Y;Uvb(Hcg4l^OY7!Iv)5cUM`bv_YN<K>QFj7!V{Chth?2n}p`R%>667P@l*G89!+Ixj3)}-!)_rJviL~h*olGyFJnf%jy=izE&hQ!z3Vq$J2v}-MThU^aaoDH?>9;4%x(H>*;4p{DE-t}Ggj5k(q$LrfmcS(=o?Tv!%&h>V1HDi&wV#rY`pD&_6`<4<!_36p$#OcqIq<&VQL8B5OV5MX|^2nSHt0X7EQ>!y8%hOkCr+RA8@!pA;#&UhjWXv5-qy8*uKfNhEmxD2~%%4bY(*1?m)Gb|2FA8o@b;Z}@MbGS%kiatf^!%39t}o(x(+|duFN<Jp<NY?Bg}UwxG6p_tWZ8B$&s^#l!&0}N@E;{mYpI@VpGc*X8s2f=BzUN+S1GKbc?cV-a~v3yYMhSY4yT@@a<u^tEmR0Zcal~c9FLlkuFV5%@-+r}IDKl`MRsW|O*CNVZna5w)p}x_WO_Y}-jz^GtcUB||L$%J*B{y48a=mC`R2dhfn(%&$9qZZPxBD&LP2|pY|mTllgEb7&wGY=fyd2{lI2uv{a4B@7rQb&?+m-Q6YfO_C{G<Nxxst5Yj+`K`98JE^Y}ME13v(P&eP9D17Um~7KYgB;R#$6z7=J1YiRond+5>nTCQyWoV@V&(}%<NZ^&a6z6$r+ORdkd*T>m)hWdS;j_snY%_n|=Aq<D6=VsewBPGH-?ujn$yS6fUoxH<u*^S`Y**l4YxM2v-y|B3p4btze*EViZ(pe+V;ILCxb<=lj`OOYob=OqlO}?VA4ZwCZOi!QhOyz<rCdX7)_-wDdMJVZ-Z|Q|?Mn(&j&xK^-5~%?6?bzq0)?TB1(d^7_&IC<|muhF&dAiJa%){7~7Z<0=(ee9B&J)C)s5^Muzd!!(562gm7s=6K@|O>1Z}#eRcK+r#IsTu^_lMXGhr8IL*N0z{v%|}iUyhT@Q*Ix=<_9S78K5;z*foM^<|18A^!q55Mf9$M6H}XzNW`AWXI$8=6fB?xe52i-&PB61sKjhN#n<HIk}AsxPNZxd!+5xy^#){QGZR(ybqpsGd&*VhTq)>Cv=z=Ynup5Uu5VjSp4#_2`s}E9%UJ;W`o@qRV4A>;O<$l!&3xZMrDTP%4<Scb8W>7gl~|S!f?v>xzL(IxkGJymJvd|hnQYc&+D!31KlVu1?F>WrK_7+v(DSg5^f!>tuTR?z?TC+WlaqT}hdxPP`!+Q-`>t1iILk&$M$Z+<C2=?g7tCFuy%P3F#|OSB(wCgAJR?8pDH|To7qjuF&;w=0ti;E#65tU#{g=WZ`@go-6OXi9M*5UB=|<c1vygJYiTvAl)5CW+Lp?!-?$b3sIYrM;At5oJ6uwgjda?|SA$p1|q=-*MHSyL_Iy%O+&nVr;t{f<G02ZEYtgMHT`gYti+;!F0@49DmF*+&)(mU$!WAAXpq+d$dlhHRIP##mwUJJ=hku~VUcF@y)mDY8*mCw4A%RGU@nW)m-^ZFAo*^Z~5IuByB85L{Jb~5Zu`9MoQEPSFu8+H2*)yYcm0`7B2Dr~R9;7<XPZ}eN46%nO#&(_OTZG_c4_usM8wUxKk>8TtFNM;#o0E^nX9@j>7F_X#jULhDJf1~g>3M~qcAC*hY0OyQ6RGKIh@jcrNW8DQNt=IT`*hU*Q{r79^yEOq@H~J1x&}vcZ8qud;wR*DOIC<vI3}u9P@5_9dyE59lNPaS08`H-Kqnp=!+)F_HPb!%4Wy7^(f-A%$Ef`Gi*Y+Mm-$h4`w4{0On_TK1MEGk3;BduM7hB4h!&YiwI>&+Do#;-x9{1`#-lh9kFL)i)*`2xzZ}|}je;_zsby(ixBYym)p6~@1dS^5#?<cl1MGh9~yMeD=?9CLJVn#1hPdf6=SdHgX0}Qz$hfmh4T2u{Rv&XU_hqcsrZC;Y1vm&(f<{ADONzRVA&5(E@HcGh+>lpGX-C%G}b*D=zoj22nzLYT|8Kk>_AhskJA_0<)W~&OB+k4{APRQ`;TE6t)*+Wjgs*-V^^Dfi3$?1LmtqeCs{?ih|zhWY|JBgk|@V+-=%!eFxo}3jBfdXFs?#7VoZ0I++MOr1NEelG(m2Zvdr^aIQ6*6j}A0FfPfC1f+)Yx1-hI-ixwqC6^2|=V1DJ#MD$?ghy8w;p}V{9oaOQN_9&GbSV&5pbSxx~jIYg`H;;$;YY(vgO7^KY@(6sdYp_8Ik6PeM=hl!mw>4A6hlPNp}#6{H7~iLpbo#gv^?s_f1doSVeH1I_~U5#2eQhgVNTu&uO=Xj<m2w-?c`rJcSW#Y1&$XE_MLwQ6obQ{HPsnwmL+K@P$O6_Xb@$sa?th!vV|Mwk_hWBf%)EGU6B7pl%CCg;KzcOv3R{wa7pG#VSTplPj0f|{)4d)HSrwOm10Asgws5)hMB*P#<}o;|ZFih0=SCP!ltFyYq*UwKjEJ`<7;o)vm_f9yeUUNo=|K(0kFlVQ+Zxo3bFW<S07-gQ#!dM$cqqICIaKav$Gt=yZ?78_Y;k>RM>mBZ%iqI048^QU6-*?V>L)Q~8d0gs?p)^a?Bbb}oI5BOKTRL3q3GMX{{2Q5SFYg@@%C#g=tz-BU$qt<O$gYeO}S{G^xaN=L4xH-EwYCuctgBbs$2Sznl8@aOhO8pWnMq~>5X^m0vp61L?*8@@D=ugKnIC<*>nH<fzQ4reL7^&_mvr>jDI^Eg@rCQXUQcZW?MA0LoDZMBkyKfNmy1Cq}Lh1K%!<}}z*~C9ZT3;ES8TLHQ?!8nK(#3E8RhQPgXq?2gBSyWFPYG~ft6+$LPZ_cE>YEGKaQ(XwulV)&Yk%NYIXux2yZRnlet*54@E5X`;cF1_cQ&)3Aoj$w5d~>@TWGkxKHuoF)i`*PpR_}@4RXXjA^ED0fjaj@ywvvzz+vz_Pdv9s&*27y&G41&4t}7>VC<f4L{HGro<pl_r)>1Tm(hD;t#hJcB%DN3Zzkqo2Ltr4`=_rt_YBMX@MZLdgI|Z#{3eJa;#knPlFfP}i+W6C!nJ2wDA6abn%je&22MssJDPsit8c(vtgs8Pd>E_`Y`+rSLmusW@rdc|1o};9BxhE3h={-7L8}ydtNF(}xPgy@wBmjl8!fXtJO~^}Gr`w4k!_?**@$|AE`lzC{ERqjiTDM<m==8wt?bw@5~0@vW8*k$pp#E!I(Mtvy>K;5e&fcP>JP(UgZGK}sb|wT!RTtoChYvu4{E*kvuWFPfBA<qZS@yVQ}YKnhStw<SjOKfPm6+ViL0p0!G12pBm2?SH@f3OsN=7Q<TDJ9U@>w7d>ygH7qw9VsMLkm)(dewR(BbtC<rXJ8mnK83!0LKcbz-0^y$h(wP%od&nQpOcZ<vP1pT-6oyCorX}uHIS+zL;Lp6vnW)mD7Ku^RQZ;r=(h^yamTdbQb-)|~N*_V4|d4v%n(^NvV%iO*8Z7$p=db1>5#za=r4c+yxSwF!x6S)9Zrcj{%Av}DZDnVT>9e9RtFn`|6f@*e>hqT^b?!r6wX7lc=k7gy(EZ!9$?=nO#=8fd7h-Vkj?BeI1+mee_E!9$466Y2FbPkM>RAMT!RTFg%p=j5%L8*nP@J{A*5s>$=(#bkmfe&!t_DbciiUAA&iN9OLziyb}fhfy!nflSjshrayQ$U>q?H?kGY%%1KO{VM$QTX)$GG(MAHZ36h8kHZ4B|u%FYQdqOc9U@Q&%9~zxgGo;4%Z7d'}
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
    raw = embedded[module_name]
    if isinstance(raw, str) and raw.startswith("z:"):
        import base64
        import zlib

        return zlib.decompress(base64.b85decode(raw[2:].encode("ascii"))).decode("utf-8")
    return raw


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

