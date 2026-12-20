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
_INSTALL_CATALOG_EMBED = {'ce_user_paths': 'z:c-rM$ZFA$c5&o`Ufp8`>lq=E6W!h<-C>@Qh+_`ZrkEFZg>T@ZYf-L4Jl0#5_$<_Vs-315`BtenB_>xZI54KEVU$EGHcCmnMS=Kb7B&944Z)r-_aY~LiUd$%ZO#m<aI9dlc1G4fmZ$Mb)WpqHiXhnR_-%zp&QtD@M8c^o+dS^kjyXSAWo<E)E#7Ol(cF_vhFPHy4bj0K3lGw}TiiR|!?#<3iSMbCOQ|hfA2!3b1Y~y7lODXL;<ixDNj!}}q&m{CR(0yCdh>Rmb?*o<v(M=Ee5afrWQ+gZ3J4U$1LzX>+@X*UPBw*w{O)?Th$kL}@lPJzMK#y;>@hx4E4Na-jvn;FETc`1sxbAwF?NaKxB-kc#nt^&i<Yhq|v0g8Kw(-~|46fy`F_WKCDnGFYCOD!dFjlg=fM0vP-ioe?dly8j_>S3qGW?cY$8mVnBk+|{&>#Y?PULMV8I6b)WtJpbc`48}(127&Sq}-tXhlr#6EL@Z>xDad1PhRIHmFmH4L-0zKI-lWnp-brl}E5#sbJOb_j3uGcuQSaHv0hAHx2ykh-*nk<U229v?31-|0-q~Cv(7|j$e(Zb9Zw7^7MS-zMfBJ?yKoPC*Vr~xHNbRBOZb8VDc0`f$wFh=V!#HVd&r@B2QS?G!0f@I5Z)RZi6(AoEw_imYKaZ06qE+s+-t-&LdbWHbPO&IMRr6fS}0IhuTP-r-M_=xzc+d-Ep>yvS3RmX&R>m4T#JQrXF!tUcjh&f)V|mKA=b2med_5axt5JcX~Fl`ekZZow^x-L4C%W8bDO$VwgOPDd<*daBDI*DtIzGePgmPe(@kRlU<A#uNtU8Lm?1sktk0xnBHDnANa_}4><18(s+nq%;+{*2O;g5R?e1hQ7in6Zr$&bLt^;|szb_Ab%+Zr15BVH4}iL-zlL~`Fe;Jlq2~3+)AR36UrN7EDMv2Gkq#tyyD)pQr)w;q#n%HJy9%0XkC{{%UtFAw7vqN2Oyf8MA}I)Y^icq3MgcJjNa3a*CkbW`3qQ|dZwqK{Rkh|kE6Zdl%_V@=CR-MiXEw{s=zeu$nCg!wFI$XVnJ%#5vqg4>$x0o1t&<b(hlzck^WpnFuE!Da<aG92ekb|;22OW2JszKZI?p?ceJ}hpes>mJr(XJC<s!qt=fww^?-InUC;KB>;F-KJ<g><)Y~!W0vs>~)Z=YZC0ec*Cz8Ehi&*_<p;UC&H`AVYcKfRMyL^ZpsSea+{*Ftm$f91Q8y-B>ZUozzI@$su?^;gC45AUzs^uNeokC6j=dS2&C@JwmFm_!G64C#&MKe)}c<rC|d64$1Z!OXLo0a}<h0)H!a9<PmMPJ9=IvA1&f1?o7>f;Hb9;vh$K2YCB}<(&(BeyH<5l#JPO>4-hS4<bykHL)UDOp;xu#Iqa$!lEJaxgIQ^zk8>1N1n)XAsZpsg<x3_hP*>U?lv?cL55EeD&h#6AuyCTJ(wfs#eXI#T|-2JPNNc9fx(n^Rz22vuO*7Jj{=+jPoNN%aAjx6R+bqwV@P45ey_#~NOL!9WPQXvZIFAp_|2Fpz$3&M$OCeDWmilrD_@c2Qn7}Cs~D06ERsqR!CGJMkrZpT1gc-_M+7n=9U)co1VyD@8TZqIT<>B`=amMAQ4ND>=ac#Tbb9Wdo`A!>alfCuor6o*!ffR#O^vh$`RnP)<VSb$YBm|4Xpg5ClXHA!pctPoPG8Q(Z%!9)aclNwGMkSV6{ct7*GAgo*R%O_)<pJlHvPU#B%5G)1J;G;a2aI`DkC>o+2Hh0C<PgBypjKqa}4nj|G~Wno+{^=2^K`skem+*z_If{Vc8*oa0D;ZTaZYwQ>T0<qxTqaz*>pNzKNlRz>&4Z#D~2~<H@jo1>MscPNrs4E*YNZ4#W+yYO9cDllk=Q%>=z-0!zMlYp#^6BMavsxfY_cfTjcD4hRcSmK@+D9^?_MZEYYeX^s?<JtPxG*KxRl$odTXwJ|~s#u%`x1E}7yE#8ah3WIeqY2=_(G0CW{m>jJ~pQZZ0%v)18A7b<7nF+j_dYPP}??`%%+=w9o3nECYkuP`-a-Q5xdB0du=m27$$JyyN3F($b8C`KS8Aw>E7j#L{I1iYMy=RyCaY9$_U7WsWiHFkD_$P`jXEmv!Lk<zKNOx4=@OGDZ*CEX}p6J{MIqd;qn|K$lNXT1^yNqFZjtLnG`8ZGXJGE(5fu{Ls#ma)O@<3aS<VBjEoB9sSOyoY$s5CGSbe_I4n3Iz{h~e0vG?c%*+1@U4C<?7Y@P0;nBk<J}@bGN>b~3a2{Okd(RCiEZgiic;_vm8$_G~&nX{tn?%5#1UsiMqG4=X^14?=Aiavf(I>#<o@HN$>HD~!jtt(D-1!fHb(D`}8q&QC0k%<F8@Nc7Yncxfyvt&%U6CFMgkRKwG-8WE3tmn-19{SpN7(=$*mr6KJ9A>(DStt-%??-PL_@fhpXTvI@T!T@d0Q9^?OIT#Ru8hik%C*Bw`ajlLEq9G6er6GFq(k_=a6rl9AK)?Lh>eqse#%$0O_>z0YFt`WdHj!0gBjQQ{A1NB^ej(TFb``z){RU-GN3Jlpy0-1)QdqdV;W^!5yK6hOF8@6q{>vNw{KfEZjyt^i69(lFzNt*h&t0)hQWI4%3j_O?M_;|Ts=VidR>2J(PLAXOu>-s07k~bXIya5tbc=9fV?Cx!*9YA2;}x~7UA7+n)q)2bdM|j{AneN*SGwD4HapZb;JIOKeZa{+4nGL;N2`)D_2{&D)(%6u(xPEs);uT^9Pk{;a_7brc@xIhPyliW<E|o39B{K+RHWtNLb*R*@3Mftxo|M-Joa*tPF`MKj`ih08Wef<aZe&F&45pEq@BD}bgsz8#K>WoZ%lWvC5keOr+cMc1yAK*h1Q)gwPvF#c<Kc%=uliWka9$B(xcc=chm>vwy%uKz0mXdtV*6(>fYp7tZjq1vVzXwUOAJZ6`OCfr2`auXmQ|+`BXG^YU`F8hv(h=g*hGbfquN*1~{(Rqsu{tWL@$Y{6eL<zamG6_ababkL>{$H(oY}g&?{aDPX7`)oYcvU^xI&_|?2yQW&8}j1^^ycp-eyv`3RkI`^mnd4o4Ts=2wrCgM>s%m;r7Rs!y;jt!s1a6NA9f}*YR)tp-q_4JYmmf0ZISj%Z7hU6;lWkm0>6BGt4yUcb_y<Dz=BomvTt1FOnc~zpoT}Hz1BI(RCni{wpokrKM*eUP`OgdSouD|0Y35`~^oj90LY+QbKi?>q-B&oRDK6EL&L6ilNR+7s25Ekn-Xu=>qu~RS#z3uhNBVd{B5&wSq#TDk}TbeRDLZIt6-A)m#VEpBmh3#{c)s|l3ZWZF?NbYy}=LX#4bp}FJmzEeGm*?T=HWp`PZeHQFq~cO3D!W2pVz%2t(pA}CG&{jYQA4T@@ahyVKsC&4FGD+}QcN4=Oj_E%7K79-wo7hlE-CYzB}^aPN=vr2h%RQ+e@u=S&BtgOuRYj};36vxjiRsLiZfLK5)xrd1Ey3Etk)&#R9-LX>EB5e9r$Q>FQkfIkLBbWL&U8Dh4JPYu!QXte9sqx?Mrnv5Z~MLD383s#MIE3ZiM?bi<R(6a=4RCf0$0n53aU}o79U*xtT2OE!%dGv!a8AXGlvfW5{JJ2jo4a3EoNFML`r~ffoipLriEzPEq0$Kcrry9}JYWYYNBO3YW>y)~UFZ$Qw+We)6~}{z<yLa`#djP=;V_FV+q4l&AUdK<)?i)5D<C7N&~J`D~k-1GR?0NY|iWGexiG&L%(1P8Sn*F`b^lFJe~-WlMsPm0I@SzxnL)@ZFs=yz0Lzt-&E8+&h4{ch?YCiqGl!d@(+IBCCATb#B;?Kbamcrn9FpWIo_v#t!}95D{$^V=b-N=e=X_5b)3&7jHF}R-$?rxwb!Y8`Dcsem`#$sw`FCJt4|;qEMT&Pt(K7kyA#MnpzQ75?p(wW4Oqcm`lDLk*|0r&7WMpxN6$Q$q`>(H6&YkecNNMzDe`LzzBe4#A}DchK9nj9wMOEk{2u2jF)1O)|tntcsep3pPlltTw|v=9Or0Nb|AF^B@ips{B;N`@(IF<-4V;`xLk+DA~g#giasCLzLqAN>QKy?#Uz@AqUpNj3ZYKRfr3=B<yb=X54-Ew0pz=AxVI4G;C=D-35N>Lp!LTeTKv%tR({D@iembdQx!#o(Nw0BS)d6vHOl7ZRuxh9*je7&+mmc_s77rNpIxX~n)i@T1?uu01aYgW0i=09Lt>^7%?dl{FujyCzYmDUVeN@h*t)*dmeHJ++RSF+uce+2VEQgLQ~9>Kt&?vn+f|rO60_hwXH)K(><<Uk>l5$x97@X(6=8f6oi`;$9}8WjJ$%lLBSNuH7f<_LkI>sFE3;_N5_Wyp)k%+iWECX}Gd7}8uiWCSYbjrJRnIuSq8C=&(zDy@-Aa+#)5?6#qEcQMb8j(NFg4r{RwF8^Hv4M64^o0C$6p(M@*7<P^6LQbHz4rar@(Kn@b3V8^Xv0yc9_7r0;M0oFppMyAq~SSCG;;tbWN+@2+zth>V{;T<{2=oO}3fflj2sJN|ll3+~;Oq3JbO`1p;*?`Q=3IIZzHX;-nPZ4JkD(H1aMe*@1r(a2mC5ouWJg;U4i@6tBhU^pomWjZ8Z-5tVv19q1?E)s!$Y0Sd?;DZG_UXxW7OEsSLB2G&eww3M`CyOo-Re6-C{dY1+n<p#q}JG0dVXpx@zuLt5s2Sch<*<j2;&tOijLe-uhu*?|bA_vBaKXUVev@N_6y)kiFOjxzn;=-HEWg(Whrxmr_<CeQdm_*wKvfc2SC3Bt~Lc1H=!ux@1w{YmjINl+$DtiRQMw(x$HgC=fdkXUEF#x|;mY-X@+atwtfa9yFwLz8!8;#<M(}Jo*jdxk7X2`nC#vp9epmf4eRicok=^+1`$u3iWR-=`Mpmo~$6ipm{<3%$X`61+#=%)1lZ6q}DLWBR!W9U5$2#a^APl>;w{(DekfY2rWo~5q>s`=1?YuFe6o&!F$m#X#iQe-|L2mIKfeqxHXYUzlf+i_`$q;_=L(wN;(ECVUE_T1>&%c0i0Zeh~p8jn_g^!^8y@xsj', 'ce_install_options': 'z:c-qZfZFA$ek^b&qfm5oo(wwRBW;e-|Q%;>m){J!{ONu0CGMU<<X%dpSrbvdQ?9p!azh8F)e3L+lr0Kbv54#o#0^LtH8jVH+Xti2HH;fF&;Q{mf$o5=j8t~g&F~hZ3wB~H-7^{#yc+r}1Hwt#l_iQ%`S-3U=-aR|Jzkl$&D2xKb@A|v@d;0MH-WK)3BPRcZS0?<AT`sq-d3kSGmM-7u)W&@m>e94;`(9{AUXa$MX@21S%*_a%zy~`9WFl!9df>MaG4I(8@y(`t)@rrR&X$3<VY<HDM%#evI<q&v7er92>qQ1~8=jrT&w`b21R;-qd!hK+0ys>^2tyvmpC^w*3Ezm;j{Ok7ox;zvv$LDYe4!7o=j@8L&lvn`!6#dbx6b7+&*ER>AFIH7O#bE@+qKhTzU_EX{L}Nfi(e+Mw?XIy@h`)T>{Vbq+0iarv-Xg$K>X|o5__XzZ$3aWf0dQ2cCE|(x_&zwj^~TnU4Jp0jP=QQ^jVJ?ykybVcla03fOFREc7H;SGwrgL?OGg~wLo0)qnM1&S$}dnos0+Lg+A`x4l;0U_y%+!rW=0whGUpKWz6u`_A)8pd+shWY$rj+c;XwwjepwaMl%9)ZAYL+#C`Aj8d%9m$l{^Ba<%Z$cAPMk0AS3uFxpzSmmnQPW?(EME!;wlNzt|8g_`MsT6zf~KYI^a$g%B22G1_HG$`!4+=1eoP10D%L84rH*lB{6<oOyK<L=6KxwZ{?5a!>Q9(-l-C++~U^s;ky+n?(5!R+sY*`6LEm9nZl$a`<{fFoP{YxL)|FepDY8hM@*Y8%t1X8WU|P>_#<&)6#TkzcqQ@~ABp%nEjTuuWLo@r0M3LoXHBQb&YV+=`zpy@06s4Okn@J`D8H5Hzr;6)-Q*y}R5s9-Op}5bO#MyRq_gfuX?A0cdzEs-6$}vjJ5Lwd%U))VkhoL4i&ega!SPw}V#XJ#zQoAg_Q&|MtNcJbQul??(<`9)33bFrLf?eduT%Fb)5m7?8Fg`)UzvdFPBCF=>z|WQ{Kc*{#;Z<%wkuyyq@hMQ97`p-l#lEhe`k22cLNKyJ~FJ+Ha2kx&@RfK)Wkb#`5{i&!ZXz65I;&<~3*jja=1GVcNHtSA8eHZ9?xa)s&dHFx~<7k8hOcAyi#)sx!bF_3_d$?6~Z47xzH_laQ=D)B=Sr+8zoJ=^5Rs>9~=C&StDm`!*$_FOJ$L`Bh0(Iks0NHZN<M}#k7tn?gs{@!pxQTK)iE3SMV8Ba#AR}qfG?%p%LTmrqBhi7LXGNwb>_M114&oFw0F;^X?{Z*w!ps3rx&A&-L?lAT{7VUf>Q}l)}@KnPGKgDgK?gLsd_P41C#}1<}x!Qh`4SCN%jN&zr{^chj3ol@<vEkqwu)PsL)Dg=cKEZNb@CwivwObkvA9|~kl)~1!hK~bGJ9&uz@{HzQN&UZCwo<0LzhXnbNlTIaCp!oA(!;l?*jFu-t>RPBYpz;%(~;sW_938Q&Lg%&rC^cAEIULEiyMVb%LHLvrfJW1wDz`<CZ4dj@{#=ARWw2ReAQmI_CIc&cT}8)5fCIx>c8S|6(XV=UWxvvM}SK~)1tp!k;)&I$o9FE#$yC#x}T)8m`LhJSKw*@h}%d}Ky<3|0@$k}Rl!cSf1y6gF7vRp9ZQ#HTXY&>SaPZ<OiW_w2TvTFS{&oGrD59cN;>9Ub}c9h*~W;>HCcB%@!k;&=6Vc<>7~75OBkid)}QQ<2^VBc&i1=VD+K??qz)+E@;w;h-qGr9BM&G8Y25tnt#E~eFR}N5=rCZ(_MWGGW$y)blhy}2y4gOkln(UvdGMCZ1M4}V$ND$D$y^_dKMcnMeKwd*=EKEg_IY1$FdSXATLpy=)Gi*pR3r-(`;L_SyS>kZa((v#vNJViXgVdPWs!U~hV3>c3Sel7y(OOJDL8pI>y7(2CBPR2D*-P}23U-Tz;MyE?(B077NQlutRb}W4Av17^zqR4+#*pq)Qy@E){Hyc0MmBS{jvKQ{@vbQUw6k024I8zc%iNNSB6s%J5sR-lZQFX_(}*-maHko1P`Sc<y+l9P~Z}>Y=r+hGL{p(%H2_Tvekrq=fj)=W(cCmONNyri-BOig#6&gcsv*#k)M*TRD=n;N)f8TkWM>%FVJ8uNpP!ES<a^*s3by{M=+mz?0U<kb2x&<GE}%Vh2CHyz>!*jprJT>pi$j4O!zO*u4x!y(jK<1<tRss$@}*s_<src%92Oqs~|d+ZUTf-x@wqCdWjhi@zA%HB1iYlc8g^GGSq6Rgs8TtS1WroMhL5^!$bheL}Tn1+gI`Nem1$)-`$O`M`bi1Q@W;=&cIrr2v|Z_A|&U!SFL{zr`3&kbv$ax)-?2QBHroXHf9B9!i&)y{EUdhs3BebL*Dwmm@_u`ioqprF(YL2`AF{%W()oOu#^%c)znl0(>SgGMF=M12iB{L|F!U{r6e#l(^qSq0)Pd2a%jy?j|&CPn_;olni*S|-BF7KfCY01$1|+3n`ipNjo!Ok++1BSoQj4F+*mNpCDcNGcw%(W;yJOxmS@a0%(e@Cu_oB5B(>Oo4^7W6?AAEjuHlQRM0OZxYJFPsfam5C*xn`MG}B*tj)kjl7_PN(Zf~y9(zPXVoi1w~Rw>uRF2y&ZigU3fhpTphw*{0}=+olD-6fOdX*~@a@8;|5oK%o`e=;4^cMc``N|T|IOzId)%F#CzQerJ+sfL62QZc+3^ICd~jBV^+_^Vr*t;;5|EoLmixRU?&1U@xJ9$in1DLHCeQjurAC=k5s=>^<X@f;OScsW~Cli^xY+~8Vj1gv<v!q&WGKA{xmt@i{xxr~3c!w5r&u`Wt_uooa5jQXBx_`Dr{nDrI|eKFDR=7ZVQ_az3Ay>IGHH6&JA<Y@vcrScp{^kq|zcq!+EZWT^TD#Bk&qeN`k3Y{kBrt09r(6uAmaG)o=rB+!VgS+nnoM2A_&)NcKzi02ZAsEasWY_Z%bBrDKC+byTUU8{a6+pWij;?hmUrN1_(sdP!h}Q@*20v|Ji+-s?hXwfl-)h!7!XIb5C4i5$jRatul<-nd*(}iGz<$_9M`D)fW8=a}#i*rP<*qXgGTTxq&-HM=m<`|EEy~3wv&C!9eex(MwdM#=B|Ma>T-TB%cqsal9oi4JljaE>NHYoy^D)VrsNxi>XS}k$bBxdMucouLz-elmo*QmApsE|s;^%u4xXE~acZ)+$r_8)omOkd9%EpT4wn+i?)K>j{6@$=<SwCPXyATSbB=C2X1qDHB8Ktgs@}8ybR(G3UCb`Ng8f*#Au)9gq+zw;sm{3tCcs?pQWxMg7agdGzZba!YZmhT~2JwVSk=v0@6E1-h?o$pTIsS^d+s1h0VhA13@+g^eKd?6jOhc@|26NqIGT-5nJplS_>z`vO7Z7lG#6|Urs<Fk`>StQ`E@UB(Sli{?3c<JC@lYfPxn3j!DdhR`PUUIg?d19evqB+aWoOHRtSeL@vvMGG0hbO4vg#_{oV1$~?aSp@yW0_M8{oWfWbpjzJx@K#%Ne=MV~`}U2gd_kLOTjo17Ic(b*@iGz5d{KFkX}xA=Dq%SKcgYS_ZY#>RbeI#&RRZ6zGV&P5n?u6Tnt7;A=08_H!=x6{y`&X%8l+RI}QxzGG7dg{}}`-pj_P4%EigTtf@FZ{P&c>U7zFQX*}4$pa<pn95v2gRs~!eF>imm4$#Q&<*)c=~RfkwgNqgGq5YGN5ja~P!X!J!H`zb#1&ehZh);a%GMYA2A=G|bFmA`P!G`~q*OI@J{-Rv%m|423&Q8QxLJmp;?Nlt(vK<6Yevr+fVPI(#B)p?)7!$L5ei1l#zv^XhK><8OIdXxEm`2mOf->SOl#26?7<Hnme8B&WVYzN8x2mX&WUj-Chn-dB*3ZkB^`GNIhZX-172g`sf$+)Wxy>aU56X4p4+g|NFb~zC_!9(fQIFAq{UXohHGzx$F?!Z=@aCr%;jj%8|xotlaKoR<8U;Zmx_Dse^fX8g-~g<FDJ%JsVamh7E{Ce`bizH0&@-h3it|~60otpvxNr328XLr!D6pyko9qI81dStJ!4E#AT4T4m?j@r9kFJE55xHa2CeDn4jwc%Z0*xkJa(Oc_M0sKGy=9-t={DJN}N<T<yNIvbDKr#x8X2oR--s0usX7Fcowr;!wkGIl=Y~(7ww#zmryiOu#(G6B&Y)Ca*RrL?Nv`9YKrelrbNot*hZdiak=@hAv01CI;U2ckt{m-hWRL!8OhKDNmY%;c!IeYlhZOKlVQ70Jcy1Niwr5nc7kAw3w?7FQ47gR+JO~@UE0DaM_c_wW;nLn$O_B+ruTj!$50j-E0w}i899blNCj7YR&&Wk>~0lQo=6fefno_OQ5%*Ta`(Z_h_}EuXcb0<`5ht}nd&k_3WjkujD|S-8oto*g_f*VSF;q;UjHM^ZZI}6o-cZ%Q6v6^nzkZcfWkT!){kKPt&&WdK)sT7ZA`!GZy&%nST~v+P>{<iTB04s{9jue0K?$YZGXx_9y}EUjy??+H#(Flp-*wqy7L~|Q%JkhmAXQk2*u|0=H@vE3wrV9OBEftMZI|M<sn67=1wmZMrAdVmA<ymn$k}}OIq`g8jhRW)fvF)`3Gfu)lBJ{F<!t!OYl(VESbKpMl4B>2G6!2I+H)nq4L1?VhAhi#>RN!u1<$ToS56xF-HZOBJC=>#m3nJ8%OOg*81Mx2V;FPnT+P8O;P&E%S;lIs1ZI#O;ZZvHxI?U1kD%e%dy3O*T6N-#xhf~yaih~veo-?Gpy07cNvqi_sI(u%2QQ2wrHL~@c5c}3?XY-p83dw8j;?*uvPPu0}oS`z&NS&zxfE<G;WV=pU&BI2Sc%Y&c>AD5}$`9kC2HSHzKU6iwtvzX(<bGY9gJIaLf~asqv`m{Wb$<O^xvb9-s>p+R>4vqN3?^9ZNFJws?t~T)cDI_#Z^)IHmMy?IWcy@%^*k!65Abcp-gIX0|mO%m#nE8_tJ|!3$QA4hcCrwK{@rrF=N7t#~zxghPovUO+oQL~)i%xrX6-1u0dW`$uaU;Oym&QrC6G{=vq#cl7BjE$VTUc|PqeZg8{9C#Vh&&=FBBL6wFCRW)f~+=uT!>sW77>j@cZibI4FNCk%9!os}})*6cQV7t0y2aRn|RR;&x_J%<#z@r!J)G@H(t$sb6#VI0NJRgxF9gYz#y<iiQR4QI5>Z*GJi0x{Gh&qp7iB~e;qGl@x2^)l`h6>O|_t#f~Yq={^Zmd7bZ@<^S84$x|wjj&0O&_&WkKh^t!1McFAOAZvDA?3-PH?MLN#x_AO#@$*(n^q%Fky1|Ro^@m0Dhsu+jgUusJm(ScsSjy{jSR{Fha6*9eV>~zXg5z$rc%v@EB8XMb>R;)xYiiL%)4@L<onZSJ(a;^j8uKw`@wta%{736N%~hJIx4ftGQhLOr4Z_9Wo>Yvxx9eRgrLnDb`D{xR}ZfF4_YJgUe;wH70gbigjDl@OzE;D6_-l<6tn=2iL=+xmszJg~L_0h;qcj0=lY>N}jcVpwPF@iiX97t2@)LB#la%h-vg&KkQ-!1)BJWsun`MW{Ud+Hio-nqDef9dgD_LEw+8o&q{1*?Daq1O-Z#XnS+e;LzHNOceMjVC3FQki4!!gZfz<;QAwb<Lv8JOxH3-1>*}km5m-%T3#(1bCtD`Xi)I-$i~A}(+}6(oNy4KSB{Wf@YVb##F#O@JH@j|Xs+6Utc&>B=&cwE4is-;k^HZiqP_Cp;xa|RkDzOBsKO3N4P_yS+MPZ>I8gVG*q7Cd5*e0dHX4isgH%9w=?N1jM9c32dr2kR>)Eh2PV<zM4G7A(3-!$!IG|yDU%uLh{p`9eiO_2<NfQx3V{s&S&;uajLjqNzLR3Fy9(5M|Xuhhc@v$ti0mn+}2;2Pqh+ChjSwi|*!YHgiYKf)wltwMdY4BOd>;Ian(2avI5xJD7griI?blvOt2i^&Yn#JL$<-;D;18SxxVN6a|+e+8(1o6R510R0kW(v89$iWfgze*ed+ho`FNgv4CTmPy79nPWFMm$$ddz)wyy^xmSfHo-TI2SyrTqmHa(i@N8+fEyl3Yiu%yUNC8(N9xGsC6Vm_j|36;Dv0(E8xt(g2JdHsd5sg)a-YBcIcl%MWv%{57x*0ar@sF~GY*w7CBpQ8`T{;UmdUo&YTO%*D!5O%@{PMrFC@Q?bc!xIX(U@q?Jf<lCH6r!EN_#*OOhfU;I4{WOt!bgdG)k^&<N=C8c{I(3o4^YH#C98+Tck_bfHtpeF7!q@Ja;M5l?c-PIps$%5bZhbHH!;W=d@_Y>UqAP$p~)Zl^um{jJ}YJ6JgXLDNH5J*r<Oi{-X3AG>i`U|Yo6ajxFqjYgGZfgik{EUHlbGFh0OgA46Pc0@ESk+j9*%=IUu(V$=Q^eNS6uP2@wEL4+{@G!u?!!v+%@<DXV*cFZce{N)b2I`Na$ElMeNWfqtQK7z315YEO!E~Ts_dd@{ZIRsjrt#I9=D4XOx~<*K92E2FTc&&AW6UKt%yn|84c<~G&Z9eWzDkD7f<sk`7<v87*wc(v70VM39`K5o!qqhJJ~oEa&@siWe{F3ZoikA>r924&4wf;~H6!{2my2RbSWAAhzjBmF@n7PoMe(Ilh_cf93tg%T4z^#!bROM$krb-hnTxTkssv!Uy`bS_MRh(HG_(z*KQ*4<P%xQMQYJ-hhz@XpUFPAA0mFF)d!@{y!0$?(&j;mRaJh)UrQlq?L(C472n7qIy?EerjkV5ZA*-qxMrhjhtJ~}Mc*iE|&HKY4TRA&_t=<TY?@OIsK_%<%l8`Jbg|33*^{sw2cq)k)mBul4-6P4Mt#0;KHLdW_`pV8P=I>}?$zGC?P2}n0v3PV&izDw9-Pqu+xT~(xQnm=-minZ<23jf)rMTAV_0LD{Q#)xAXxx5$VV}HPaAij_guv{m06U?51>n83o$|;%VRibEO*qY+(KVnEm`xr++p-N8uS13|VB@pEcz(<N6HMx({gyqt-m}B46=y`8JPBsAjSO*+tyo764BH7=`*(l(;g6jo5Fg$L8Dsoy$T=+uitl3B2{Ye%D}G%(yZWJ-WzO7;1kWz_9sF}?;JM|=gd|qAA1-S2{+BdSA~(}9+-?}z=Hm{}UpaDyWv%^&>ac+w1h@hY-{DR7NP<XZ@LbO1)sK>vE}JZum=c4rMC`+K4<sJw8Pbgs-Ins;E(g!II>uBP%kfHNR+Pz_n~#cc@@r)B&@p64y#td&mb4tFDNtl&;>K+51>J}JkDvAa&7l7gZy3M2D7A2q|EQYFqY!lgR;6s%>v3OF;B;(@Z@B#RB|Y(J&5JbpnXbjfc5z)L+HAj`vtPL5*gw;pOzz2G3m$B2*Kqb$#-^j*SR8RP?TrUl7x6{Fs?l1t4=eY1ZTS~LS4!~T9*mL-fn*$WC+bdZi;ko~0El&LGv4DRPSZVSp$`MJhCb#wPS*eiaVBB8!%Ywv#N^bD-a{umBjqAI4yUd12w>d%mXM9V1mXA>Ch2u555-MDv@d*;w-xO4V2gKo=11FH7th>YlkA;@@hILQ<B~h|OlHjWVAP=*KsqyYMN|oz(y*z{d3^gq(za?Ucrg7-Z{rX@_hx{Z9fK!m`%a0(4!1^DL*d$^e0;Fe8y`mEKFlJiIRhTM*@!6kN)~i$d*jpPmozMAX3nDN_%K<28>JZ0$+7sPVUS)xx*EQpL$9(HO+cUjXFeG-%QLs=%`nP?u)t*I0TPubpvblw1>_hlYL4xtZqj~2t191PysS#hn6tOSr;}{MfvL5%6F0}pt!VO^;v6paQcFlk(8<x&C`K=#TaDooBQ#avn~4+o<IM~GftK07z~qTM4EH+38y323ftSF^{WIbwgZN<oJff1I1k9MgMsaMIfdch(>GBWV@k|Q-SAzHxW>e&w0Sqv7CUYo!9)xr}<C`uuAUBWXwNp@_NeWU0-J`5gZ0l041`*WTd&a$kxX#lEgis%N@*>uS!WUgNj4wKj5C2!dN#AOcmITZ^h2H|oN*o;N_PVT77Zw7j<&{lAkEqGhNDlNmf3XL6L*f`f;TKAygja~D`oAV?(nK*$P?om|1=KexfF`(83&0iE@QHmpRY8yQiLnNa-sY}dNzV$wV;R9q1zYBNa^r~D5s-u26&D9;l9sINlcTXwXkX5Q8d##3ZguO*v)i)?d$}aN?AlJUV~vj8_h1abm|G+Q$5gIxhc2B*kBAoSAWjaf-#-{FBLgV_c_O_OfJ9$#v46$I;k6cfi*lL0XLXq>0dZb^D?>~bh!gL#bkXz)9ASQhz{$rGs6&BrsOQyQsq+V@x8J0=w~$htGL#a)3t293HZ1U%?P!<mFiv9y7GDJh?OV-<2=ZZpc+lj=qZU_2q%u+CC6o0anRxA<85N*EydI1f!^LNPIvEZ7pZ7#S^ZeKkk?rUS(dmRfrMe|rJA!WsqT?&563po;(N2aLHLk+c$Y_pE2igQY)G5fTn-q~KWxH_^A@QE65*a8qJ$Gpb8_I!USYaISzZZHUo4&_G!@>f@Nip!ML%JVh@@Wjp(wE_ugGgF(iw@MT$BgCpDfXJn5gv!lRSc+6PJ>=Pru5jknQR)<DWShp+eJs70uQ*{beY6xBF{f(fxTKs)YBZkEK=Y!W;LD6hjHp*fexqfsSN3<8mI9nc}EpdfPWwXsZPhir!?TS#|UeSs$y933}I!RZtDcNf%lv>*56;8XBWSec*?tM8GcGOOHlC^8W*%tOsxH*_9IkwL1D4ZNmyr-Py3cxP_PfFB)9;gdbFLuD5Tr9Ge>2dgeVOS5+UuB3NkMy9?;e%IlUz@{YBDp5~lg^pMz2`Nt%l^DNkQQlAuDvk3;tTMZn&&A1}-zgz%#Fhrn>nHJ)a+w7=$}b?sKh9ezthE8Tz$Y~)*mhKovBT&Wls@hU;vWYbxgSnkWL$NjcQ$==O+<Nghv^7elCkAZspFTm-=1Qp_jK|T*ngD&dkrCg>ARx|E!Bjj(Biee&NV*?cOuYBXnOQohWNjdvHb5Q9x_6ut#mbHpTkm+o4J3&h)0j!2x5qVWflK}oi{|z|qwPMlMcX%5$w{v!O*6%HPqsfO$@%W3JM2M>@&RMtH{fS*MaTT>`z$<Un?wq~*tbZJQh8Mp=HC>R(CH4f8EB+tmbF$jspas)0!jS26+DcEGfG5jk+Xz;^5rn+kBY&`SNhG#ft^50fo%i?mN%-ylzVIZ2tBd>lE>v)KCKq;?4kSB{uD3((EYBIW7n}<b`!w|@+(RJ-+#?8%i@UlSgU=`l!ha!;j3^4)neVW|E*gz<hLf^RQr5$hhUo&bFGtQ?KulW~K<OEhX;@Z#K)gs8Z3{{-Sqf6Hq6qF(vhW5qDGC60Ai2Y|zcQpb!LVn^sovTMczTg1Ro(>*>03b6MnJ)diJ%t4hX)|Q`+HejqA9?1M0<?=4#$Kw{jxzG0XMn*B#%=7eBvenGx~C4`oOE;r;Chkw$T<U-|2LdZwTMwRZm;LEigP(p;Qj`l1X)ASAbvkkon8p5))q7fg@cTik#y&o%|Y?2bRa(^8Jbl9wrFrW)pY|YLE3PX&}R<AqAGMM~ds6m-Z^NewAG743GB@5R9!E3O0QjTQ9?+l?w_<k$mxqw@g#BM5SFAH=TIJte8kVev<+$V1lBZ&#$IH%Xyvz+4P74jM-34F7R};jW``nS@Dk-+M0ijYx8aQL}hWpYf%^_e`8v2JRdSD-(^Er+?EQ;YX!zLX8r8&{BdTm#p3hnX4imF;Mi_)2q(9e#xZ4XGVinhV(FL1TFI-7zthB$Rz^3D=9$JRf&PxPVQJXTHsEqyOt2}U#K0_T?<EFLKhwxHU1TmjKZ=J4;o=IL%<VXiiHQHnq8d#Z6Y~_W62Jiec4GvOcvnEHMB^4rpW><Q$);svxC-Gp7N<mc+WA5`(=LC8W{x*X$3%%khmJS+5pQOerxPVPrp#F4C>?H16Lag1H-$9OLT`Lr*Rkd%abXbwj8|eZJyk~FJ96CFGh|1G8z^+ia<0MNn3J`jskMB3h8n|5VBU<rzz_rD>;uXjhreH2X#85_ILMK-g?z{-_~&o?23jyr#y`V<-a3mmzqCYIG16uVCuO;FSg8z2ovu(8RF;#rjS3<_M_W8N?C50Mdw!I%xQqXz(ibO5q!7y?jdH%NCP%)c?=yv~!V&VzYM)5jP+JH+^nrD8KVt!KIG9mAIH2v<BTpYwe<@!kJj&lmSyhjHlk@@b(B6oeI@$h_bt)(xANw=^QRvSc9U$=EoBfIvIX{^q)YYnOS|IZhcgjri%~?)k3VFNwf6p5&Y?3R0H?8p}+uP#h_VKknOvLSSiAU0e(prs}HJtR?$z+0GjF#}H#8nsOl*u|+eAy%IK>%M|)Omk@&cqTkj$4=!9>Cy%%j@LP$8P%4gT8Q?v;mq6e`XwOX?ScmMqU?BGTof2=x%+>h<IDP?dB#&Vd_hh-yT;1jjiN7Njw32uIEa$&Z#$dvfVIOAm0&@U~>)gPNerpxdW={BPG#t0!*dP{uftMf|>', 'ce_install_config': 'z:c-rkf{cq#Aa=-hp(5XM1bkA|KC{PrBb<w<R?k=y{WV^}U>q9P36q`<TktIWtlQmNR@0|~lB1Ot^b~lT=hc0jzn;*mBa5yuZ8PZ`Go}_D0iCK^pb(7|~sDf!(%(L5ZFwfK5VIYc!VX&;q-^8@p%gbq+>#xILRf}pE%)~rh<;`d?_%X{x9i){AF3#Sa1kv?%Q!es6yScuON5Mg`$m%*PZi6|r3#NBzaSP3hvblpotf%r^JcxXdE|+<Rz=C_R4$2~52ak862%5XJ;U?eL@V99I<E#esp$1^4Fp2UusLDqi{p0mD<2bm!eh;5D;@8(F?N^=_Ab5RUiDjNn1=P*U3ce#%s@1f~%Ay`E${E&V^`H`S06PojRk;WNmuk(Z-w5a?7{~fPTaJRmljA)?9%eyUrrZ)~l-(B4dNz2>nmZ_eOsfLvFbKnNFd)!LGG8^TN+d~;EtX}~1Ze@}N(rCAK$iVhmxcOV*6LHet{KP-Xfn;yx&~^>I$bmbY(zfehRd|MgSAqP-ow|ypsCj5K>+`#Nwq4PY#~OHTat1~sHiRxwZwma`FrwTM}Hsc?}rB$2PbDg83iZD$=T@%H9I$o&)&U1J3TtRNKOyl9T^orpPgSM2Pek|=T7PITchON(TAUol9OX7w;`V&9ey~vu(3MkX`In4xHxtviyV|7aXj;!rqer-%(AKl%KOJILxS5SxwuWI>%`YsR`vD)oSV*=OW;UAQhdtl26(8g=(LRo;?q<to8Xuxa#U4iH4cJ*3dAQdT{ViOaVtU3Te0^hxGBp9HbJ@!#Nr0HRg-5bl0G&-h|PK_#*)YXq1XcE?cs>tDgWU(WH2Dn5FFCL#3IozX}%KlF=lB1GU`CiLrQa!OdtURmfSNGr&A>{6-V7b%ci^+#fXF)O<c@D&Sgc`BuP|@d_D}Y+ZdXYZfVjir!R4^_aDJ&S%`6qJ2W3*>tI5i+KSauR8c(Afal>8HrNDD3~>|UME_F@LOJITqAv3XG2<Z~aMtxWm}S%ElF%t{P+?qAZC$Rasa*~K<2otJp)v=0W91c~NU}DP>N1(9)26J}6KoN;v}nqtzAGPz6f|XL^mhKFR3^dYl`cWGg~|^!joe#pYt>@}D<q0pWL4n5C#Qs#8v2A|ggSyxLw_406|_oF8R0S${v)Q~rR;kZ_w;5`LU-yU39Ea#oi<iUtiM$Pv}F-IA<8v?!#~3yRI3s4axiMDFx~(oAmM3K%iV^1I})FOk*8TRCRG^xFEJmG8~>1DlvQQXU4FY6Eg<&hRmkRn0*adgH;m2Dasuzo;bYyENA&kB!3wD|+6l7V=vFjQc=+?d*?Dqw`qT00QF3^8`s49W$<Jr+jzXYI7>@wuY#Fr_gkcmUn{iCc%6fzZ8UcoBF?&d>x>JOtj1-(Wj)Q*=LZ<8p4Z?6>Ky2k(<hJ9Lk#?H3II@h_rbA{ESJ{q0kHF+C>pfB2W`(duAPev-!zY+(6dZ&l?N=RSk6?xd-EjY@S+$#y_Tg9x5E_U-YPQU3(&fcewjBn|YMG1JVNKdV)Fd|1q!KkOoE*R|FQQpFT`fe>@E#eG4$3}}Fb6gT_S+)f5QazcLcb^8{V3^B9`Vp9@YHaltPzVkGH@@_1#S#b0*u0D^aNcuA<mpj0+H9Kp{fWftnJ`Z29b*G-GSJSR!dMPBGS{B&2jL!1&IT>oiDK!&W;IbP!?+yVJnf&66B}|*~eg;9wJKPL>|Ie$5iPf3`3ihz}>7HQAb+HKs5-3v}$TRmP9w<ub;&H*H1S$@ZUT%`GMfT|1bY#%=$+k73hoj)NuW1CQ$W8;i{SM{aeT*Ni+0gkzw6iYC-lzkk)}9v(y+VgS9cuk?>H<vg6ZV!2Ej);tW?8X0;ikJp#PNhcj&NVwacc42<20BFzX3>Ijjx@Ke=zoc$I^!UCXZH+YUQb(rq+hBNt!0V~deQ*Lv&R&qjFTVVU=QlatCWV<OYRmx*DO=~##f@!0<h}&hTir=870q_F<u0@T1KtydE$#PLi#<%<LV~2SPy9PfLCH0@rJpg{hM&=X|Z#BVb{m`8qNjTm$qtWQf61!9fyR2%|EJ@&C0iq@64+<Jo>=4!w1&Pr(*2CV3>3vd*DZoY1BF);)_H79aaM0fYL-0{4U?~?&Kwj1WY>|fDd7J&PSs|Lovbu*=Np4of4A$M-BNyo$RuX!RDmjr6(DqGyx%cKu!E8@QqgtfZ^e)0~F=FLbq2%0=L%Flbpe&GEx|ITKzz9shapyP|Sh~z1Wk;`(4Ve`)q71ULK@6{O$2PIo^l2sY=WM_yY0YlJ*o#|MG&`Y&r0<9bSq%`nh<_oDCZ3YHz^J(gQ%@RXk0~6kfVs<JR)+x?euUba;NPW$zz_erzyIo3-IXO^b-PNd8RN7t(An>zlkC3|N^+3k6`(sjXz~xqNsucj8WDsk8(obe*#)KG>n)68YeI*X!crOD4Tjd&3(gm8gvRlXL_%z)cV#ve;f~b7t%ee4#NFz48r-P}jLP^MuQ_c-u*G+o40#xo-~dS)8BNeumeWNAhhMdVdky|T(;U=}?R>a2-FS3v#dd~WF$_8d9&E2Hkdjtv>403yDQGn#v%h<$v7HJwB%36w;=U*!(IUDeTuh{Rswl~^z~vYRUkPmNxI4ZgGqGJms7Y(^3t&rKjh1AB2BvW;83sQLrH4$KJRX-==jg)rn9}Rm;A(7I#Uuc-nul^vrt(~9+4*Faaj$y4$g|=;`a-5Q3~6~rI6HscGl4qR0+V$PfQ$y4g;1-{zvTFl)*@PTiioo1caz}F=OZcM#`=_wcy&+wvbF^KbG&_pw;kx|RP7w*4O7>#h^2SE$qK_%bBu5{8sjcR^qHFB2a^A`HI5p9KVG6|ax~4e1jBnBrc%7FJgxIk#`*&2pyPo7*}SB^d8e5B)jJdP>`o*Cw8~v)1-X9fj%#o`MoNTz7D8;M<3ZZ6*yRfLP??S0PFR&q1Pu+E$VhDXg5CPz=>5q7eEspm*}LS&<C7!b`J#=KQ0N%AFGOo190%b?vY*(r#qaNp?;In>(vxsQq-P3Q(`&=g%0ElflEsDwp!jvY>k2um@@Ec!2Tu%nqecYPUOtN1bBjjXlK2-Du_U^Z)|QWeT3TYBeVFK1><asTJo(-czBp;=Cu+TC=rM{!F)e2>_la_GS^B{kyCZeYR*_UALyu2v$YcNY{Or^yjlZE6N|E7f`l0?`Z~fu*mJ*H}h4{TFuNPtU$JJnf4Jad5tq>xhyuO0Mu_&pu&dJwNH=%EtY`sHjXOUL-qDpeiQ>#4@vmNxy%l30smM9ynz#CO8rb~=yVD*+b9EMHyplPV27ku_<H6}}lwae8F=*+v22!w8MTy>uJ_z4@Nb+Rn$>{Apg1^_D8AhD_)5K>L|h)oq%s&or#GP`GVn>EP;D1)0U&zd!38G_o%S2I|B6ITt?MVMXDJD|%A_hd?ujAu%uxz2~OWfk-*ZVBL7)$LWxUM1W+Dg_@jEDFQU9AziVIe^fwZ`n;@LA2XTIR4lqI({$!ih9D%qjFshsQP7Fg)@p1`B_FOVgFOCW$ex7VD6a%-z}DaanaPHC+xRj&Y_+r)5tY(S;l9CisB(5+3XDs^yFk1fdMO;CG8v(kkC^($mG`q-E58#s@H(SpJu9s?030;Wd>7~MnmWvTjgjHYKX8OymUG#JlJYzDz}FLv$ta>?y*d(nl+w``T>mCHmRwBR~PSWb^!+LEMl5?d{I2iR;>4AveX_05dWA{$chJ1HNQjT`OLL-0!pC&4zX`FkTEF9$*`%?={;2RPpf`#cM^q&^<;eA>=>P+awHsR6&btIQ7COLrRM<mg+%h4<lM=7f*{=}hbgIC&-JUV=`O<TUWnzMm}O1<dt^$!8Q`+yv|O(D(mGQXm@h*C&Sd?nEv?YC;v{f&^%*uZRgO|<Gf_9sYMYeKGel)R6NKG#AJB7fV6Gw@W~c!VIoGiph=MNO4Px0bm^IN!lkKFls(6Y6j=GM(io??j?Ou!^VslSWuubTwW6zvr2o;V$iON;sb9cf~<xa*4bnYVs**E?GCpN-cHHn={pt&4vtOTLZ9&`sVTKLC#CgH)8aHG1kXld(?Ik!!!=^I4K6P6oBP=1w-K=IvxO$UdDUL-<pBe%s%$LKkt^p9q#1|Lr{4R+yl9q>1{o9w-lZAS}Dd^gKb=-sT46Or?7DlqEr@DmWHhQef-QAK^1&YPsZ&+@!ZWL>y1;?j<M>lxdQ&pXX=A3c-fiO1Y>)u2HhZ8N)jG80|%+0In{+wsNEXCE&(OL<@m6*q~%_7Ky7!S>IoGmX~qcGMherJCD%LfTPNkfQKTCm!r}N^(-!%tKJcmlR|sF-OuZzlc-{oHzdi|1tH4%3){!^DcSpvZ>5SPt+AbPhR|hR^7fw5r&~GkeB7uH9br|3r<puj<A1+lFuJ2kl}$yt2~1W09w;+5s54eRMsP%3vZ>x6CxzGWZ{;}7*fmh-tj;NlA>lT_bVMmJXb6>+wOx{a6$<r^g_{hK$a^rS+JAvW<}M17zSXT-@;eQ)s&p$xhjK>C~Qc=LOO>#m!dlE=v7s*Cxc0(UAE+2j=SQz6EKjy-86C+JZon8z3T|ka5#sB*0wV^7ywnO(A<{G&b@g!mTvym{X-E2XEq;E@`%FTal9zwg^={RTg>bb3E%5h;X384Z7m(EvAl01ovl1o?zk-h-R@-@C+aeetmLl)C6T4r@n1>Nff1cl#Suml#I{@4a<;~9?1V(zN(Mn}Xx4B`ibiq`4r8YoMZH&iWFdKwVi4dI67Jkqind%siH*py(aqzDvj|dF*=<%ZLF_CVHHiuTX~U}%eQ(K6B_E}D7%3?x{>>i`cE{2P0{7l&iFZf&wb3P__TKP`HK{wX{%<h>ksDXSBz8M)CjT_wd$`(|A@TKVPpl^@+BF$HV|K@T&XC%6+tG2)XxA~i2`oP{Z~LyF#v8Y{WB2XFyrjqe_D00E=YBi5nsG^8G2{T1&neNLjY|om`Vi&y=Je-HQa>x^pizksuu`)gfn-jHm6DV2sTG=)_310MQ$IE6c<01SW4XR%a^@EAQGeF7pWc+N%W)Z5=1;6P>Hfm(>XxpiGX*!Ox(ICYqGxtWN?;j%G6X~4p4BceVtdmc#ttxxVr}EycAbU0?hHZ(K5J~*d>)ubFLjn-!CO!GkCLgi)X=q0s>%Z!-iTi(c)F{XDXgS<78|PL9GI1Aq>lLxho8f8xdtvRR6Im?lC~S1lA4k(*#m5HJO+9=eR$eNd1*3DG+^fzwn=)`dSV=CdYz5l#ZarPhwI!F?`{p(HQC)BJ=a$GnE<~p$H@DRcaqqj=PcZYf_50$PPo`7lMVNu_ayNG=bIlT%fHyVvXqA|cIA5B8FpuX+=~!UPCHt1gZFUbZbQm)gKD+sadmzHegFdfs9%Z(!uT>Qq~zMd6SydRQ_AGl&~_j8(4%#^T-uI0c@6NVj|U&#lItqm4|m#2t^2dr-P!ev`rV(7{h}?-Cw{3R42PxzXVYaPCBi&TiZ1TkwlX=Nyu)wUnc&&kTZx0XVLZ>h#<>j*(($bWH*QhVNhHtUuvJ!dvw3X!&7NF!16ATp9;2|0#&$GJPoM8h<$^0F$5hw)YzMtXDCwnd>4j}ZMhlhRg=FFqsQ~ny+2^L#Uao!7?96V?1WmV>YG>Gby3Ba=!`PMQ=O@YG(T5Ap8^oQcJ9yiFIQs98N9Pyk$>Blrmyf4!cj|O{_Vy?_`k#vr2iOgVJKv$#$6u1ugNx%|j*^QLZXdo;Z&cv3K`WfHYX;HWMY@>imsBj9=zRs}rZz>9$UT!!zOZ*GxPun(jrMyw7tMOF60_A5pP-YAs%#@Tm$Hov<KcqVYmk!7OjOnDm`)`4l*h=qX3&voOPpym50%?p-@%$ZwNHHXSyJ(alLGXWjv+nRG=UkLK0%F|`TB#((F$W9LXNmJFqE(=u_zw|Kd}*gFQI)OZ{(AGaMJiQS*?q-nc^dW?3u3H8HVoTKMMPy=Mf<3bs*PYpS~N~!5`l?CpWi_gObMfZEI@wU9SdlmW`H-o-&Y2;&2Qun7cwdW$=-f4}1ZouQ^+JQhw4?HXNTXX5-JH2TP4viEn2mz$JD@Fa<<*f0?N#IBB_#^hs;d4ZP{sB;|k;`M2-(hwr|Idaw%ps4IM+iXN*%QeuiJe5Vfd#u*w!^mbWDv7d-);*FztbhvAmQMylKIZ)&PEI!+?Sr04q?YU?8>$0!kRnPWfbW|{;chuj<?%~);znriqqi;o^M5daZ7LuDHYtV<ypr`#Zt?O{3pM5D8c>+f?QKh-(ktkrZEiXiMp2}!bELNNVWmui^0hfMQ_;`gj?RFiilcwMW+~=B9*j|Rgp8_P{=(jQ}BFgcetrpAL2(fu?#$%@|E0wF$Q@ItG&@%1-mbG<lu8r|xa+BwgLoiSNM$vE-Tof%oEEkv<&S`q6I#D#@Q@9z1z6;D{ukod^wKi?~@7>sUZUVM(^xdGK)uq<;qR+pA^<=+)^2}WtN)hqiqxm{_Xtbk|{AIW{rn?bFH?RM=mxKDBTQH-|hKtDrSBOViFqq!2?e&Jf3y>UkN%P)!yVUiF@Yf2!;fkp)wxltKt<=DDo&)VW(VezE0M>orOZTx}`P!?qTXjp`@+T1fKybVPvAD-a|M*Ki;d?LiK50_kPi&`(94yp#2H&{Yn>jPZj2^X~bR?Xy8qX&R7?MQ}pRAU(s2aY2k7Yv+ajEgzL?uOMMQG<;H2gD?oE>qSA@M?NlyVu?G2~^s#z>#)PIp&2@2U}fDS<{ZNOu82a7i#k0wf*HRuwY0_XMMz_~GT1eg(p_i<~4@CFQ>4)uwNg>ihgl8gAzN=jDmNVt%+giJtuMz87W8Hy?HCoRt#@1&RT>n?tU&q2uH>X%(HeFDNfpzDA}WBa6*<%BY2Ynv7o(282gaZ*%n+>SZt3ezn>t1d&RlyaXF4yDj8JEua&Qv7tmQiQ*<Sa}H@VI}{HD6Q72xbt$BXw<PfOM;gXW%f(_-tm;A8f7Dk!2|dwN8sd^LKwnBbncl2dkRVJZ#tw}aQ+`sZvOimJZg%??ICr3v=sMy&ynG^pZKQof(=so_y@-A-?ex7V9;#zQ%RvaPRdWN{@?IO%)XWhLau7DEn7qJA{+Oyotk8T>!mMB%<F86$L0PT2P<1vjIYqv>6%kMJPr;j^(b$*;O>0Rq)MO>!TfnNR<rKOM*;Ln+fS9bh3Y`e_?3q<j%){<CIU0+A3BO0U??sLKOh`U>R_NLNu>-+*(ZEIkxfa1phCz4bo&jPR|MXsb*Ilvgjp?oV)8(W6j8>#{b8n7YY$T>dhSO$STAQznPLJwOsfx`<^VK0#L!$HsJd9pi3-T1w{c`j~;9vEY9XmV7bjE}rv=6bbZ7Xk_JUa;ko5|FUTDM^xq7K2;s!)@F)BhsH4cfhI1G-ut$oN-5Fv_`H%eBQf?iXM=B4f~xbBuxyG;4nN9>_8kH66>~6s`|uax~|%L1<%R<iM+ROBufCbZeKCYEgqqW!-%<MURXo^<DYceWRe)<>jUtN*|aT{<L$@CjKeX3d?ZKu;)>C?|qw)?uGkr!L+_c<4mrdGU|PO%8CPf1p@|r+K8Q(;as>zAi#xq$?wiz`2)Gi{fXw-<@eC?`>V}_zmUZYUxSFhv$+igu_wNbC`bd`Lc{g@`9_zm#=(>Pq}{7+$RqX%%KbhD>Rci5Qr{;6hr#na@!TRkhZ_(!!$-M0_<=Hmv3s@=JyAn@4lT2-($V{#M(<^|&dG|AaI#Om>6wEq4A8&spTFkZGc51Jm(d%Je;rcun<0*fV^QBqHtQ8F>M@a7*q&*jOrN-lZU=T6I2ju4X!_-^z5%zf!ZyJ2>99Vq{c3avd9>?|B&N3$_&1%BoNd`5BL4OVty1i*=AZrG20jkbs{3VZw8(DpFt8^L1z+DpwvjSrE$Rt63c3jLgX63v;ui#FTJ$;0vSq(Wgx(B{jpM9=PDqtG-mPx;!qqU<BRJM%e;5X9ylBJ^LYw9ZMq4{}VduAkQ17*$P5Z9<+d-UvtG{@fnm^q!w0_9LG60u(S`=hWTt;OMR&*gA*{80)(cKq99e;l$pJA{Bi;*AT>xiwssErUnr7pa(-jL(5x(g|VL0~b~SpD=|(3CX1>*U$jXDk!do<Zh4qdY<14KC9Y^xxRm8P{h1^;TSG)p`$1)gZzMPO!HJJrQrbSRVHwu6_#cZq;P@V7Iv-X<zQ3<sn9hO;ZWcu5<TNxVdtl>DH2j853Pik9613X8nrWOymN1nIePw*YxlOs|3}x^yC@x!Tg0Z3#!>kp457O{0nd7o6WmVLz<OHvv^y?yvq@}m^YHSBA#79vx}d5kxMRCwNOiC37viQt2;1CQi-X^mQB<-i=uJUMyT#Yh4(e5cL6yPE1kcS75GF4?yyw;G#S7Ekodb-{40qWo{F+Om)Rg~(8@V9G7Z#m(Ec^E$d*JN@nnjx5anMFAX7{_lG6ghFIM@XSTfX=s}>ykeK-k6|5luqpqs(}0aUjR1^'}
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

