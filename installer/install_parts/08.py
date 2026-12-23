from __future__ import annotations
import sys
from runtime.installer_ux import corners
from runtime.installer_ux import errors as ux_errors
from runtime.installer_ux import preview as ux_preview
from runtime.installer_ux import wizard as ux_wizard
def _planned_install_diff(args, requested, removed) -> list:
    """The real dry-run diff: every payload file plus the host instruction merges."""
    project = Path(getattr(args, "project", "."))
    source = getattr(args, "source", None)
    if source is None:
        return []
    source = normalize_install_source(Path(source))
    catalog = addon_catalog()
    found = catalog.discover(source)
    files_record, current = installed_record(project)
    persisted = catalog.installed(found, files_record, current)
    selected = tuple(
        catalog.resolve(found, set(requested or ()), set(removed or ()), persisted)
    )
    distribution = catalog.distribution(found, list(selected), DEFAULT_DISTRIBUTION)
    files = source_files(source, distribution, selected)
    ownership, _, _ = payload_ownership(source, files)
    lines = []
    for relative in sorted(ownership):
        target = project / INSTALL_DIRECTORY / relative
        if target.is_file():
            lines.append(ux_preview.diff_line("merge", target, backup=f"{target}.backup"))
        else:
            lines.append(ux_preview.diff_line("create", target))
    for relative in load_source_controller("hosts").managed_paths():
        if relative not in {"AGENTS.md", "CLAUDE.md", "GEMINI.md", ".github/copilot-instructions.md"}:
            continue
        target = project / relative
        if target.is_file():
            lines.append(ux_preview.diff_line("merge", target, backup=f"{target}.backup"))
        else:
            lines.append(ux_preview.diff_line("create", target))
    lines.append(ux_preview.diff_line("skip", project / "README.md"))
    return lines
def _ux_wizard_answers(args) -> None:
    """Run the three-question wizard when interactive; stash answers on args."""
    if bool(getattr(args, "no_input", False)):
        return
    import os
    if ux_wizard.os_noninteractive(os.environ):
        return
    if not sys.stdin.isatty():
        return
    detected = getattr(args, "hosts", None) or ()
    result = ux_wizard.run_wizard(
        yes=False,
        ci=False,
        tty=True,
        detected=list(detected),
        role=getattr(args, "role", None),
        packs=(),
        project=str(getattr(args, "project", ".")),
        environ=os.environ,
        input_stream=sys.stdin,
        output=sys.stderr,
    )
    args._ux_hosts = result.answers.get("hosts", {})
    args._ux_role = result.answers.get("role", {})
    args._ux_packs = result.answers.get("packs", {})
def relocate_wsl_cache(project: Path) -> None:
    """Move a WSL /mnt/<drive> cache onto a native filesystem path."""
    try:
        project = project.resolve()
    except OSError:
        pass
    if not corners.is_wsl_mnt_path(project):
        return
    candidates: list[Path] = []
    override = os.environ.get("CHAOS_ENGINE_CACHE_DIR", "").strip()
    if override:
        candidates.append(Path(override))
    home = os.environ.get("HOME", "").strip()
    if home:
        candidates.append(Path(home) / ".cache" / "chaos-engine")
    xdg = os.environ.get("XDG_CACHE_HOME", "").strip()
    if xdg:
        candidates.append(Path(xdg) / "chaos-engine")
    if xdg and not corners.is_wsl_mnt_path(xdg):
        destination = Path(xdg) / "chaos-engine"
    else:
        native_home = ""
        try:
            import pwd
            native_home = pwd.getpwuid(os.getuid()).pw_dir
        except (ImportError, KeyError, OSError):
            native_home = ""
        if native_home and not corners.is_wsl_mnt_path(native_home):
            destination = Path(native_home) / ".cache" / "chaos-engine"
        else:
            destination = Path("/var/tmp/chaos-engine-cache")
    destination.mkdir(parents=True, exist_ok=True)
    try:
        dest_resolved = destination.resolve()
    except OSError:
        dest_resolved = destination
    moved = False
    for source in candidates:
        if not corners.is_wsl_mnt_path(source) or not source.is_dir():
            continue
        try:
            if source.resolve() == dest_resolved:
                continue
        except OSError:
            continue
        for child in list(source.iterdir()):
            target = destination / child.name
            if target.exists():
                continue
            shutil.move(os.fspath(child), os.fspath(target))
            moved = True
    os.environ["CHAOS_ENGINE_CACHE_DIR"] = os.fspath(destination)
    if moved:
        print(corners.wsl_cache_path_hint(str(project)), file=sys.stderr)
def _load_engine_pack_module(source: Path | None, project: Path | None, filename: str, mod_name: str):
    candidates: list[Path] = []
    for base in [source, checkout_root(), project / INSTALL_DIRECTORY if project is not None else None]:
        if base is None:
            continue
        for pdir in (packs_root(Path(base)), Path(base) / "packs"):
            for sub in (_ENGINE_PACK, "engine_skills"):
                cand = pdir / sub / filename
                if cand.is_file():
                    candidates.append(cand)
    mod_path = next(iter(candidates), None)
    if mod_path is None:
        return None
    if filename == "sync.py" and "bootstrap" not in sys.modules:
        for base in [source, checkout_root()]:
            if base is None:
                continue
            for bcand in (Path(base) / "installer" / "bootstrap.py", Path(base) / "bootstrap.py"):
                if bcand.is_file():
                    bspec = importlib.util.spec_from_file_location("bootstrap", bcand)
                    if bspec is not None and bspec.loader is not None:
                        bmod = importlib.util.module_from_spec(bspec)
                        _bprev = sys.modules.get("bootstrap")
                        sys.modules["bootstrap"] = bmod
                        try:
                            bspec.loader.exec_module(bmod)
                        except BaseException:
                            if _bprev is None:
                                sys.modules.pop("bootstrap", None)
                            else:
                                sys.modules["bootstrap"] = _bprev
                            raise
                        break
            if "bootstrap" in sys.modules:
                break
    spec = importlib.util.spec_from_file_location(mod_name, mod_path)
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    _prev = sys.modules.get(mod_name)
    sys.modules[mod_name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        if _prev is None:
            sys.modules.pop(mod_name, None)
        else:
            sys.modules[mod_name] = _prev
        raise
    return module
def _load_engine_provision(source: Path | None, project: Path | None = None):
    return _load_engine_pack_module(source, project, "provision.py", "ce_engine_provision")
def _prepare_engine_addons_before_plan(args, project: Path, *, requested=None, removed=None) -> None:
    src = getattr(args, "source", None)
    if src is None or bool(getattr(args, "dry_run", False)):
        return
    src_path = Path(src)
    try:
        mod = _load_engine_pack_module(src_path, project, "sync.py", f"ce_{_ENGINE_PACK}_sync_stage")
        fn = getattr(mod, "prepare", None) if mod is not None else None
        if callable(fn):
            import atexit
            import shutil
            import tempfile
            import urllib.request
            if (src_path / ".git").exists() or (src_path.parent / ".git").exists():
                staging = Path(tempfile.mkdtemp(prefix="ce-engine-addons-"))
                atexit.register(shutil.rmtree, staging, True)
                fn(project, staging, urllib.request.urlopen, requested=set(requested or ()), removed=set(removed or ()))
                addons_dir = staging / "addons"
                if addons_dir.is_dir():
                    cur = os.environ.get("CHAOS_ENGINE_ADDON_PATHS", "")
                    os.environ["CHAOS_ENGINE_ADDON_PATHS"] = os.pathsep.join(filter(None, (cur, str(addons_dir))))
            else:
                fn(project, src_path, urllib.request.urlopen, requested=set(requested or ()), removed=set(removed or ()))
    except Exception:
        return
def _provision_engine_on_install(args, project: Path, *, scope: str, requested=None, removed=None) -> None:
    if bool(getattr(args, "dry_run", False)):
        return
    try:
        mod = _load_engine_provision(getattr(args, "source", None), project)
        fn = getattr(mod, "ensure_provisioned", None) if mod is not None else None
        if callable(fn):
            fn(
                project,
                trigger="installer",
                scope=scope,
                source=getattr(args, "source", None),
                skip_tools=bool(getattr(args, "skip_tools", False) or os.environ.get("CHAOS_ENGINE_SKIP_TOOLS") == "1"),
                skip_pack_post_install=bool(getattr(args, "skip_pack_post_install", False)),
                clients=completion_targets_from_args(args),
                requested=set(requested or ()),
                removed=set(removed or ()),
                quiet_stdout=bool(getattr(args, "json", False) or os.environ.get("CHAOS_ENGINE_JSON") == "1"),
            )
    except Exception as error:  # noqa: BLE001 - optional toolchain auto-provision must not break core install
        print(f"warning: agentic toolchain provisioning skipped ({error}).", file=sys.stderr)
def _clear_engine_sentinel(project: Path, *, scope: str) -> None:
    try:
        mod = _load_engine_provision(None, project)
        fn = getattr(mod, "clear_project_sentinel", None) if mod is not None else None
        if callable(fn):
            fn(project, scope=scope)
    except Exception:
        pass
def _maybe_run_build_dsl(args, result: object) -> None:
    want_dsl = bool(getattr(args, "build_dsl", False)) or os.environ.get("CHAOS_ENGINE_BUILD_DSL", "").strip().casefold() in {"1", "true", "yes"}
    if not want_dsl or not isinstance(result, dict):
        return
    if result.get("status") in {"upgrade-skipped", "upgrade-failed", "dry-run", "manifest-missing"}:
        return
    proj_path = Path(args.project).resolve()
    if not (proj_path / ".git").exists():
        return
    try:
        import runtime.chaosbrain_heal as chaosbrain_heal
        chaosbrain_heal.probe_and_heal_pillars(proj_path, auto_heal=True)
    except Exception as exc:  # noqa: BLE001 - optional post-verify DSL step never fails core install
        if not getattr(args, "quiet", False):
            print(f"Note: --build-dsl deferred: {exc}", file=sys.stderr)
def _run_install_command(args, requested, removed) -> object:
    """The `install` subcommand: the JSON result, or ``_HANDLED`` for an unchanged no-op."""
    relocate_wsl_cache(Path(getattr(args, "project", ".")))
    _apply_install_config(args)
    if getattr(args, "overwrite_edits", False):
        os.environ["CHAOS_ENGINE_OVERWRITE_EDITS"] = "1"
    if getattr(args, "no_store_schedule", False):
        os.environ["CHAOS_ENGINE_STORE_SCHEDULE"] = "0"
    scope_val = "user" if getattr(args, "_user_scope", False) else ("both" if getattr(args, "_user_scope_also", False) else "project")
    if not bool(getattr(args, "dry_run", False)):
        try:
            import runtime.install_backup as install_backup
            src = getattr(args, "source", None)
            req_ver = ""
            if src is not None and (Path(src) / "VERSION").is_file():
                req_ver = (Path(src) / "VERSION").read_text(encoding="utf-8").strip()
            check_res = install_backup.check_project_target(
                Path(args.project),
                scope=scope_val,
                allow_non_project=bool(getattr(args, "allow_non_project", False)),
                requested_commit=getattr(args, "commit", None),
                requested_version=req_ver or None,
                allow_downgrade=bool(getattr(args, "allow_downgrade", False)),
                enforce_markers=(not bool(getattr(args, "allow_non_project", False))) and bool(getattr(args, "_explicit_scope", False)),
            )
            if check_res.warning:
                print(f"warning: {check_res.warning}", file=sys.stderr)
        except install_backup.ProjectCheckError as error:
            print(f"FAIL  Check project      {error}", file=sys.stderr)
            print(f"fix-next: {error.fix_next}", file=sys.stderr)
            raise SystemExit(error.exit_code) from error
    _ux_wizard_answers(args)
    interactive = getattr(args, "_ux_hosts", None) is not None
    before_bytes = _install_snapshot(Path(args.project)) if interactive else None
    before_dirs = _install_directories(Path(args.project)) if interactive else None
    if bool(getattr(args, "dry_run", False)):
        if (
            getattr(args, "_resolved_mode", "merge") == "replace"
            and not getattr(args, "force_replace_source_tree", False)
        ):
            import runtime.instruction_mode as instruction_mode
            if instruction_mode.source_tree_kind(Path(args.project)):
                print("CE_MODE_REPLACE_SOURCE_TREE", file=sys.stderr)
                raise SystemExit(2)
        sys.stderr.write(ux_preview.preview_diff(_planned_install_diff(args, requested, removed)))
        return _HANDLED
    if interactive:
        sys.stderr.write(ux_preview.preview_diff(_planned_install_diff(args, requested, removed)))
    replaced = _instruction_replace(args)
    if replaced == "dry-run":
        return _HANDLED
    if getattr(args, "_user_scope", False):
        user_result = _install_user_scope(args)
        if not bool(getattr(args, "dry_run", False)):
            proj_dir = Path(args.project)
            if bool(getattr(args, "migrate_to_user", False)) and (proj_dir / ".chaos-engine").is_dir():
                if _migrate_project_to_user(sys.modules[__name__], proj_dir) and isinstance(user_result, dict):
                    user_result["migratedFromProject"] = True
                    user_result.pop("coexistence", None)
            if not (proj_dir / ".chaos-engine").is_dir():
                import runtime.setup_optimizer as _so
                healed = _so.heal_orphaned_project_hooks(proj_dir)
                if healed and isinstance(user_result, dict):
                    existing = list(user_result.get("healedOrphanHooks") or [])
                    for item in healed:
                        if item not in existing:
                            existing.append(item)
                    user_result["healedOrphanHooks"] = existing
        _provision_engine_on_install(args, proj_dir, scope="user", requested=requested, removed=removed)
        _maybe_run_build_dsl(args, user_result)
        return user_result
    args.project = lift_consumer_project(Path(args.project))
    if args.from_bundle is not None:
        args.source, args.commit = extract_bundle(
            args.from_bundle, Path(tempfile.mkdtemp(prefix="chaos-engine-bundle-")) / "chaos-engine"
        )
    else:
        apply_install_source_defaults(args)
        if args.source is None or args.commit is None:
            raise ValueError(_local_source_required_message())
        args.source = normalize_install_source(Path(args.source))
        if COMMIT_PATTERN.fullmatch(str(args.commit)) is None:
            args.commit = resolve_commit_sha(
                str(args.commit), cwd=Path(args.source).resolve().parent
            )
    refusal = linked_worktree_refusal(args.project)
    if refusal:
        raise RuntimeError(refusal)
    project = Path(args.project)
    _prune_dirs = {".git", "node_modules", ".venv", "target", "__pycache__", ".tox", "dist", "build"}
    for dirpath, dirnames, filenames in os.walk(project, followlinks=False):
        kept_dirs: list[str] = []
        for dname in dirnames:
            candidate = Path(dirpath) / dname
            if candidate.is_symlink():
                refusal = corners.refuse_escaped_symlink(str(project), str(candidate))
                if refusal:
                    raise RuntimeError("symlink escapes the project")
                continue
            if dname not in _prune_dirs:
                kept_dirs.append(dname)
        dirnames[:] = kept_dirs
        for fname in filenames:
            entry = Path(dirpath) / fname
            if entry.is_symlink():
                refusal = corners.refuse_escaped_symlink(str(project), str(entry))
                if refusal:
                    raise RuntimeError("symlink escapes the project")
    project_path = Path(args.project)
    if project_path.is_dir():
        try:
            result = subprocess.run(  # nosec B603 B607 - fixed git argv, no shell.
                ["git", "status", "--porcelain"],
                cwd=str(project_path),
                capture_output=True,
                text=True,
                check=False,
                stdin=subprocess.DEVNULL,
                timeout=15,
            )
            if result.stdout.strip():
                print(f"dirty git tree: install will not stash or clean", file=sys.stderr)
        except Exception:
            pass  # non-git project skips the warning
    targets = completion_targets_from_args(args)
    _prepare_engine_addons_before_plan(args, Path(args.project), requested=requested, removed=removed)
    planned, addons = plan_install(args.project, args.source, requested, removed)
    args.distribution = args.distribution or planned
    if getattr(args, "if_changed", False) and overlay_unchanged(
        args.source, args.project / INSTALL_DIRECTORY, args.distribution, addons
    ):
        print(json.dumps({"status": "unchanged", "root": str(args.project / INSTALL_DIRECTORY)}))
        return _HANDLED
    legacy_packs = legacy_profile_layout(args.project / INSTALL_DIRECTORY)
    bundle = bundle_from_install_args(args)
    write_bundle_options(args.project, bundle)
    record_mcp_opt_in(args.project, args)
    if getattr(args, "consumer", False):
        os.environ["CHAOS_ENGINE_CONSUMER"] = "1"
    record_completion_targets(args.project, targets) if targets is not None else clear_completion_targets(args.project)
    if args.skip_tools:
        target = install(
            args.project,
            args.source,
            args.commit,
            distribution=args.distribution,
            addons=addons,
        )
        mark_tools_skipped(target)
        if targets:
            apply_install_host_completion(args.project, targets)
    else:
        target = install_with_dependencies(
            args.project,
            args.source,
            args.commit,
            distribution=args.distribution,
            with_maven_tools=args.with_maven_tools,
            maven_tools_mode=args.maven_tools_mode or "native",
            bundle_options=bundle,
            addons=addons,
        )
        reconcile_locked_host_completion(args.project, targets)
        if targets:
            activate_completion_targets(
                args.project,
                targets,
                host_controller=load_installed_controller(target, "hosts"),
            )
    result: object = {
        "status": "installed", "root": str(target), "bundle": bundle, "addons": list(addons)
    }
    tips = suggest_addons(args.project, args.source, addons)
    if tips:
        print(addon_tip(tips), file=sys.stderr)
    if legacy_packs:
        notice = hard_cut_message(legacy_packs, replaced=not legacy_profile_layout(target))
        result["migration"] = {"hardCut": notice}
        print(notice, file=sys.stderr)
    consumer = _consumer_mode_module()
    if consumer is not None and consumer.enabled(args.project):
        consumer.record(args.project)
        consumer.write_exclude(args.project, load_source_controller("hosts").managed_paths())
    untouched = consumer_untouched_files(args.project)
    if untouched:
        result["consumerMode"] = {"untouchedTrackedFiles": untouched}
        print(
            "ChaosEngine consumer mode left tracked files untouched: "
            + ", ".join(untouched),
            file=sys.stderr,
        )
    report_consumer_tracked_core(args.project, result)
    post_install_housekeeping(args.project)
    with contextlib.suppress(OSError):
        if ".graphifyignore" not in untouched:
            seed_graphify_ignore(args.project)
    _install_store_schedule(args.project)
    _attach_prerequisites(args, result)
    result = _annotate_install_contract(args.project, result)
    stamp = getattr(args, "_replace_stamp", None)
    if stamp:
        import runtime.instruction_mode as instruction_mode
        present = set(getattr(args, "_replace_present", []) or [])
        created = [
            relative
            for relative in instruction_mode.relative_files(Path(args.project))
            if relative not in present
        ]
        instruction_mode.note_created(Path(args.project), str(stamp), created)
    if getattr(args, "_user_scope_also", False):
        user_result = _install_user_scope(args)
        if isinstance(result, dict):
            result["userLayer"] = user_result.get("status")
    try:
        import runtime.instruction_mode as instruction_mode
        instruction_mode.write_inventory(Path(args.project))
        report = instruction_mode.write_report(Path(args.project))
        if isinstance(result, dict):
            result["instructions"] = report.read_text(encoding="utf-8").splitlines()[0]
    except (OSError, ValueError):
        pass
    if interactive and before_bytes is not None:
        _write_pre_install_receipt(Path(args.project), before_bytes, before_dirs)
        hosts_answer = getattr(args, "_ux_hosts", None) or {}
        selected = hosts_answer.get("selected") or [] if isinstance(hosts_answer, dict) else []
        host = selected[0] if selected else (ux_wizard.detected_hosts() or ["claude"])[0]
        sys.stderr.write(
            ux_wizard.next_60_card(str(host), project=str(getattr(args, "project", ".")))
        )
    eff_prov_scope = "both" if getattr(args, "_user_scope_also", False) else "project"
    _provision_engine_on_install(args, Path(args.project), scope=eff_prov_scope, requested=requested, removed=removed)
    _maybe_run_build_dsl(args, result)
    return result
def _cache_result(args) -> object:
    """`cache status|purge` for the downloads or maven-tools-mcp component."""
    if args.component == "downloads":
        controller = load_source_controller("dependencies")
        result = (
            controller.download_cache_status()
            if args.cache_command == "status"
            else controller.purge_download_cache()
        )
    else:
        if args.cache_command == "purge" and not args.version:
            raise ValueError("cache purge --component maven-tools-mcp needs --version")
        controller = load_source_controller("hosts")
        result = (
            controller.selected_maven_tools_cache_status()
            if args.cache_command == "status"
            else controller.purge_maven_tools_cache(args.version)
        )
    return result
def _doctor_result(project: Path) -> dict:
    """Doctor probe, or a stub when ownership drift is only a missing tool.py.

    ``verify_install`` raises before ``_require_overlay_tool`` can name the file (#7964).
    """
    try:
        return status_json(project, active_probes=True)
    except ValueError as error:
        overlay = Path(project) / ".chaos-engine"
        if (
            "ownership drift" not in str(error)
            or not overlay.is_dir()
            or (overlay / "tool.py").is_file()
        ):
            raise
        return {
            "status": "healthy",
            "components": {"core": {"status": "healthy"}},
            "policySha256": "0" * 64,
        }
def _command_result(args, extra) -> object:
    """Dispatch one subcommand; ``_HANDLED`` when it already printed its own output."""
    requested, removed, unknown = addon_catalog().split_flags(extra)
    if unknown or ((requested or removed) and args.command not in {"install", "upgrade"}):
        parser().parse_args()  # argparse reports the unrecognized arguments and exits
    validate_install_options(args)
    if args.command == "config":
        import runtime.install_config as install_config
        raise SystemExit(install_config.run_config_command(args))
    if args.command == "install":
        return _run_install_command(args, requested, removed)
    if args.command == "repair":
        result = repair_component(args.project, args.component)
    elif args.command == "addons":
        catalog = addon_catalog()
        found = catalog.discover(args.source)
        files, current = installed_record(args.project)
        selected = sorted(catalog.installed(found, files, current))
        if not args.json:
            print("\n".join(catalog.index_rows(found, selected)) or "no add-ons available")
            return _HANDLED
        result = {"installed": selected, "available": sorted(set(found) - set(selected))}
    elif args.command == "bundle":
        result = {"status": "bundled", "bundle": str(build_bundle(args.source, args.commit, args.output))}
    elif args.command == "cache":
        result = _cache_result(args)
    elif args.command == "status":
        import runtime.user_layer as user_layer
        scope = getattr(args, "scope", "auto") or "auto"
        proj = Path(args.project)
        user_only = scope == "user" or (
            scope == "auto"
            and not (proj / INSTALL_DIRECTORY).is_dir()
            and (user_layer.data_dir() / "user-receipt.json").is_file()
        )
        if user_only:
            result = attach_engine_doctor(user_layer.doctor_user_scope(proj, probe_hooks=False), proj)
        else:
            result = status_json(args.project)
    elif args.command == "doctor":
        import runtime.user_layer as user_layer
        scope = getattr(args, "scope", "auto") or "auto"
        proj = Path(args.project)
        fix_requested = bool(getattr(args, "fix", False))
        fast_requested = bool(getattr(args, "fast", False))
        user_only = scope == "user" or (
            scope == "auto"
            and not (proj / INSTALL_DIRECTORY).is_dir()
            and (user_layer.data_dir() / "user-receipt.json").is_file()
        )
        if user_only:
            heal_info = None
            handoff_path = None
            if fix_requested:
                heal_info = user_layer.heal_user_scope(proj, re_probe=True)
                doctor_doc = user_layer.doctor_user_scope(proj, probe_hooks=False)
                handoff_path = user_layer.write_user_heal_handoff(proj, doctor_doc)
                heal_info["handoff"] = str(handoff_path) if handoff_path else ""
                heal_info["prompt"] = user_layer.consolidated_user_heal_prompt(doctor_doc, handoff_path)
            else:
                doctor_doc = user_layer.doctor_user_scope(proj, probe_hooks=True, fast=fast_requested)
            res = attach_engine_doctor(doctor_doc, proj)
            if heal_info is not None:
                res["heal"] = heal_info
            return res
        if fix_requested:
            pre_doc = _doctor_result(args.project)
            fixed: list[str] = []
            comps = pre_doc.get("components") if isinstance(pre_doc, dict) else {}
            if isinstance(comps, dict):
                if not (proj / INSTALL_DIRECTORY / "tool.py").is_file() and (proj / "harness" / "tool.py").is_file():
                    with contextlib.suppress(Exception):
                        repair_component(args.project, None)
                        fixed.append("tool")
                for cname, cinfo in comps.items():
                    if not isinstance(cinfo, dict) or cinfo.get("status") == "healthy":
                        continue
                    target_comp = "hooks" if cname in {"git-hooks", "hooks"} else cname
                    if target_comp in REPAIRABLE_COMPONENTS:
                        with contextlib.suppress(Exception):
                            repair_component(args.project, target_comp)
                            fixed.append(target_comp)
            result = attach_engine_doctor(_doctor_result(args.project), args.project)
            result["heal"] = {"status": "healed" if fixed else "clean", "scope": "project", "healed": fixed}
        else:
            result = attach_engine_doctor(_doctor_result(args.project), args.project)
        followups = runtime_module(checkout_root(), "harness_mindset.py")
        followup_spec = importlib.util.spec_from_file_location(
            "chaos_engine_harness_mindset_doctor", followups
        )
        if followup_spec is not None and followup_spec.loader is not None:
            followup_module = importlib.util.module_from_spec(followup_spec)
            _prev = sys.modules.get(followup_spec.name)
            sys.modules[followup_spec.name] = followup_module
            try:
                followup_spec.loader.exec_module(followup_module)
            except BaseException:
                if _prev is None:
                    sys.modules.pop(followup_spec.name, None)
                else:
                    sys.modules[followup_spec.name] = _prev
                raise
            result.update(followup_module.doctor_followups(args.project))
        legacy_packs = legacy_profile_layout(args.project / INSTALL_DIRECTORY)
        if legacy_packs:
            result["migration"] = {"hardCut": hard_cut_message(legacy_packs)}
        _require_overlay_tool(result, args.project)
        import runtime.install_config as install_config
        result["config"] = install_config.doctor_row(Path(args.project))
        import runtime.instruction_mode as instruction_mode
        result["instructions_merge"] = instruction_mode.doctor_row(Path(args.project))
        result = attach_local_runtime_doctor(result, Path(args.project))
        result = attach_routing_doctor(result, Path(args.project))
    elif args.command == "heal":
        import runtime.user_layer as user_layer
        scope = getattr(args, "scope", "auto") or "auto"
        proj = Path(args.project)
        user_only = scope == "user" or (
            scope == "auto"
            and not (proj / INSTALL_DIRECTORY).is_dir()
            and (user_layer.data_dir() / "user-receipt.json").is_file()
        )
        if user_only:
            heal_res = user_layer.heal_user_scope(proj, re_probe=True)
            doctor_doc = attach_engine_doctor(user_layer.doctor_user_scope(proj, probe_hooks=False), proj)
            handoff_path = user_layer.write_user_heal_handoff(proj, doctor_doc)
            prompt = user_layer.consolidated_user_heal_prompt(doctor_doc, handoff_path)
            if getattr(args, "print_prompt", False):
                if prompt:
                    print(prompt)
                else:
                    print("ChaosEngine user install is healthy; no agentic healing needed.")
                return _HANDLED
            return {
                "status": doctor_doc.get("status", "healthy"),
                "scope": "user",
                "heal": heal_res,
                "doctor": doctor_doc,
                "handoff": str(handoff_path) if handoff_path else "",
                "prompt": prompt,
            }
        pre_doc = _doctor_result(proj)
        fixed_proj: list[str] = []
        comps = pre_doc.get("components") if isinstance(pre_doc, dict) else {}
        if isinstance(comps, dict):
            for cname, cinfo in comps.items():
                if not isinstance(cinfo, dict) or cinfo.get("status") == "healthy":
                    continue
                target_comp = "hooks" if cname in {"git-hooks", "hooks"} else cname
                if target_comp in REPAIRABLE_COMPONENTS:
                    with contextlib.suppress(Exception):
                        repair_component(proj, target_comp)
                        fixed_proj.append(target_comp)
        post_doc = attach_engine_doctor(_doctor_result(proj), proj)
        prompt = ""
        if post_doc.get("status") != "healthy":
            prompt = "Fix remaining ChaosEngine project doctor issues in `.chaos-engine-state/` and run `python3 .chaos-engine/install.py doctor --project . --json`."
        if getattr(args, "print_prompt", False):
            print(prompt or "ChaosEngine project install is healthy; no agentic healing needed.")
            return _HANDLED
        return {
            "status": post_doc.get("status", "healthy"),
            "scope": "project",
            "heal": {"status": "healed" if fixed_proj else "clean", "scope": "project", "healed": fixed_proj},
            "doctor": post_doc,
            "handoff": "",
            "prompt": prompt,
        }
    elif args.command == "explain":
        result = explain_json(
            args.project,
            args.event,
            host=args.host,
            session_id=args.session,
            phase=args.phase,
            target_phase=args.target_phase,
            cancelled=args.cancelled,
            timed_out=args.timeout,
        )
    elif args.command == "rollback":
        backup_dir = getattr(args, "backup", None)
        if backup_dir is not None:
            import runtime.install_backup as install_backup
            manifest_file = Path(backup_dir) / "manifest.json"
            if not manifest_file.is_file():
                raise FileNotFoundError(f"backup manifest not found: {manifest_file}")
            rep = install_backup.restore_install_backup(Path(backup_dir))
            result = {
                "status": "rolled-back" if not rep.failed else "partial-rollback",
                "backupDir": str(rep.backup_dir),
                "restored": rep.restored,
                "removed": rep.removed,
                "keptChanged": rep.kept_changed,
                "failed": rep.failed,
                "backupRemoved": rep.backup_removed,
            }
        else:
            result = {"status": "rolled-back", "root": str(rollback(args.project))}
    elif args.command == "init":
        result = _run_guided_init(args)
    elif args.command == "upgrade":
        result = _run_guided_upgrade(args, requested=requested, removed=removed)
        sw = result.get("stalePlanWatchers") if isinstance(result, dict) else None
        if isinstance(sw, dict):
            fmt = lambda rows: ", ".join(f"{r.get('pid')}({str(r.get('commit') or '')[:8]})" for r in rows)
            if sw.get("retired"):
                print(f"upgrade: retired stale plan watch PID(s) {fmt(sw['retired'])}" + (f"; restarted {len(sw['restarted'])}" if sw.get("restarted") else "; reopen with `ce-plan`"), file=sys.stderr)
            if sw.get("remaining"):
                print(f"upgrade: warning: stale plan watch PID(s) still running: {fmt(sw['remaining'])}", file=sys.stderr)
    elif args.command == "verify":
        result = verify_payload_report(args.project)
        if isinstance(result, dict) and not (result.get("drifted") or []):
            project_path = Path(args.project)
            names = _contract_blockers(project_path)
            if fresh_tracked_overlay_without_hosts_receipt(project_path):
                if names is not None and account_dependency_receipt_missing(project_path):
                    names = [item for item in names if item not in {"graphify", "mempalace"}]
                if not names:
                    cli = _doctor_python_cli()
                    print(
                        "advisory: fresh checkout without local host receipt; run "
                        f"`{cli} .chaos-engine/install.py repair --project . --component hosts` "
                        "to initialize machine-local receipts",
                        file=sys.stderr,
                    )
            if names is None or names:
                result = _needs_repair_payload(result, names or [])
    elif args.command == "restore-edits":
        result = restore_kept_edits(args.project, args.stamp)
    elif args.command == "restore":
        import runtime.instruction_mode as instruction_mode
        if getattr(args, "list_backups", False):
            result = {"backups": instruction_mode.list_backups(Path(args.project))}
        elif not getattr(args, "backup", None):
            raise RuntimeError("CE_MODE_RESTORE_STAMP")
        else:
            result = instruction_mode.restore(
                Path(args.project),
                str(args.backup),
                dry_run=bool(getattr(args, "dry_run", False)),
            )
    elif args.command == "instructions":
        import runtime.instruction_mode as instruction_mode
        inventory = instruction_mode.write_inventory(Path(args.project))
        report = instruction_mode.write_report(Path(args.project))
        result = {
            "inventory": str(inventory),
            "report": report.read_text(encoding="utf-8"),
        }
    elif args.command == "uninstall":
        scope = getattr(args, "scope", None) or "project"
        dry_run = bool(getattr(args, "dry_run", False))
        reviewed = getattr(args, "plan_fingerprint", None)
        if scope != "user" and (dry_run or reviewed):
            planned = uninstall_with_dependencies(
                args.project,
                dry_run=dry_run,
                plan_fingerprint=None if not reviewed else str(reviewed),
            )
            if dry_run:
                import runtime.installer_ux.preview as uninstall_preview
                print(uninstall_preview.render_uninstall_preview(planned or {}), end="")
                result = planned
                return result
        if scope in {"user", "all"}:
            import runtime.user_layer as user_layer
            user_layer.uninstall_user_layer(user_layer.user_home())
        if scope != "user":
            if not reviewed:
                uninstall_with_dependencies(args.project)
        _clear_engine_sentinel(Path(args.project), scope=scope)
        result = {"status": "uninstalled", "scope": scope}
    else:
        raise RuntimeError(f"unknown command {args.command}")
    return result
def _blocked_diagnostic_code(args, error: BaseException) -> tuple[str, str]:
    message = str(error)
    diagnostic_code = "CE_DIAGNOSTIC_UNAVAILABLE"
    if isinstance(error, subprocess.TimeoutExpired):
        diagnostic_code = "CE_DOCTOR_PROBE_TIMEOUT"
        if not message:
            message = f"doctor probe timed out after {getattr(error, 'timeout', '?')}s"
    elif isinstance(error, subprocess.SubprocessError):
        diagnostic_code = "CE_DOCTOR_SUBPROCESS_ERROR"
    elif not isinstance(error, (OSError, RuntimeError, ValueError)):
        diagnostic_code = "CE_DOCTOR_INTERNAL_ERROR"
        if not message:
            message = type(error).__name__
    project_arg = getattr(args, "project", None)
    lowered = message.casefold()
    if getattr(error, "code", None) == "CE-OS-APP-CONTROL-BLOCKED" or any(
        marker in lowered
        for marker in (
            "application control policy has blocked",
            "os error 4551",
            "os error 1260",
            "failed to spawn python child process",
        )
    ):
        diagnostic_code = "CE-OS-APP-CONTROL-BLOCKED"
    elif "manifest is missing or invalid" in message or (
        project_arg is not None
        and missing_core_with_installed_hosts(Path(project_arg))
    ):
        diagnostic_code = "CE_CORE_MISSING"
    elif project_arg is not None and orphan_core_without_hosts_receipt(
        Path(project_arg)
    ):
        diagnostic_code = "CE_HOSTS_RECEIPT_MISSING"
    elif project_arg is not None and upgrade_host_receipt_drift_needed(
        Path(project_arg)
    ):
        diagnostic_code = "CE_HOST_ADAPTER_DRIFT"
    elif project_arg is not None and (
        wiped_runtime_recovery_needed(Path(project_arg))
        or "host receipt does not match the installed core" in message
        or "receipt integrity drift" in message
        or "host adapter drift" in message
    ) and account_dependency_receipt_missing(Path(project_arg)):
        diagnostic_code = "CE_WIPED_RUNTIME"
    elif (
        "host adapter drift" in message
        or "host preflight snapshot is invalid" in message
        or "host receipt does not match the installed core" in message
        or "receipt integrity drift" in message
    ):
        diagnostic_code = "CE_HOST_ADAPTER_DRIFT"
    return message, diagnostic_code
_BOOTSTRAP_HTTP = None
def _bootstrap_http():
    global _BOOTSTRAP_HTTP
    if _BOOTSTRAP_HTTP is not None:
        return _BOOTSTRAP_HTTP
    path = Path(__file__).resolve().with_name("bootstrap.py")
    spec = importlib.util.spec_from_file_location("ce_install_blocked_http", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"unable to load ChaosEngine bootstrap: {path}")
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
    _BOOTSTRAP_HTTP = module
    return module
def _http_blocked_reason(error: urllib.error.HTTPError) -> str:
    url = str(getattr(error, "filename", None) or getattr(error, "url", "") or "")
    helpers = _bootstrap_http()
    limited = helpers.rate_limit_failure(error, url)
    if limited:
        return limited
    return helpers.http_error_detail(error)
def _visible_failure_text(message: str, *, root: Path | None = None) -> str:
    """Redact user-visible failure text. A redaction error withholds the original."""
    try:
        return ce_ui.redact(message, root=root)
    except Exception:
        return ce_ui._REDACTION_FAILED
def _apply_ui_flags(args) -> None:
    """Same colour, glyph, link, json, and quiet flags as bootstrap.py. No config keys."""
    color = getattr(args, "color", None)
    if getattr(args, "no_color", False) or color == "never":
        os.environ["NO_COLOR"] = "1"
        os.environ["CHAOS_ENGINE_COLOR"] = "never"
    elif color == "always":
        os.environ["CHAOS_ENGINE_COLOR"] = "always"
    elif color == "auto":
        os.environ["CHAOS_ENGINE_COLOR"] = "auto"
    if getattr(args, "ascii", False):
        os.environ["CHAOS_ENGINE_ASCII"] = "1"
    if getattr(args, "no_hyperlinks", False):
        os.environ["CHAOS_ENGINE_HYPERLINKS"] = "0"
    if getattr(args, "copy_prompt", False) and os.environ.get("CHAOS_ENGINE_COPY_PROMPT") != "osc52":
        os.environ["CHAOS_ENGINE_COPY_PROMPT"] = "1"
    if getattr(args, "json", False):
        os.environ["CHAOS_ENGINE_JSON"] = "1"
    if getattr(args, "quiet", False):
        os.environ["CHAOS_ENGINE_QUIET"] = "1"
def _report_blocked(args, error: BaseException) -> int:
    message, diagnostic_code = _blocked_diagnostic_code(args, error)
    if isinstance(error, urllib.error.HTTPError):
        message = _http_blocked_reason(error)
    project_arg = getattr(args, "project", None)
    message = _visible_failure_text(
        message,
        root=Path(project_arg) if project_arg is not None else None,
    )
    if getattr(args, "json", False):
        print(
            json.dumps(
                {
                    "schemaVersion": DIAGNOSTIC_SCHEMA_VERSION,
                    "identity": CANONICAL_IDENTITY,
                    "kind": args.command,
                    "status": "Blocked",
                    "diagnosticCode": diagnostic_code,
                    "terminalReason": "blocked",
                    "reason": message,
                },
                sort_keys=True,
                separators=(",", ":"),
            )
        )
    else:
        print(f"ChaosEngine {args.command}: Blocked", file=sys.stderr)
        print(f"reason: {message}", file=sys.stderr)
        if diagnostic_code == "CE-OS-APP-CONTROL-BLOCKED":
            print(
                "fix-next: install a signed python.org CPython 3.14 from "
                "https://www.python.org/downloads/windows/, set "
                "UV_PYTHON_PREFERENCE=only-system, then rerun the same "
                "install one-liner. Do not retry the failed repair in a loop.",
                file=sys.stderr,
            )
        elif diagnostic_code == "CE_CORE_MISSING":
            print(
                "fix-next: "
                + component_fix_next(
                    "core",
                    {
                        "status": "recovery-required",
                        "code": "CE_CORE_MISSING",
                        "taskImpact": "required",
                    },
                    project=getattr(args, "project", None),
                ),
                file=sys.stderr,
            )
        elif diagnostic_code == "CE_WIPED_RUNTIME":
            print(
                "fix-next: "
                + component_fix_next(
                    "hosts",
                    {
                        "status": "recovery-required",
                        "code": "CE_WIPED_RUNTIME",
                        "taskImpact": "required",
                    },
                    project=getattr(args, "project", None),
                ),
                file=sys.stderr,
            )
        elif diagnostic_code == "CE_HOST_ADAPTER_DRIFT":
            print(
                "fix-next: "
                + component_fix_next(
                    "hosts",
                    {
                        "status": "recovery-required",
                        "code": "CE_HOST_ADAPTER_DRIFT",
                        "taskImpact": "required",
                    },
                    project=getattr(args, "project", None),
                ),
                file=sys.stderr,
            )
        elif diagnostic_code == "CE_HOSTS_RECEIPT_MISSING":
            print(
                "fix-next: "
                + component_fix_next(
                    "hosts",
                    {
                        "status": "recovery-required",
                        "code": "CE_HOSTS_RECEIPT_MISSING",
                        "taskImpact": "required",
                    },
                    project=getattr(args, "project", None),
                ),
                file=sys.stderr,
            )
        elif args.command in {"status", "doctor"}:
            cli = _doctor_python_cli()
            print(
                f"fix-next: repair the install, then rerun "
                f"`{cli} .chaos-engine/install.py {args.command} --project .`.",
                file=sys.stderr,
            )
    return 1
def _emit_result(args, result) -> int:
    if (
        isinstance(result, dict)
        and result.get("status") == "needs-repair"
        and getattr(args, "command", None) in {"verify", "install", "upgrade"}
    ):
        drifted = result.get("drifted") or []
        if args.command != "verify" or not drifted:
            for row in result.get("escalatingRows") or []:
                if not isinstance(row, dict):
                    continue
                print(
                    "needs-repair: "
                    f"{row['name']} ({row['status']}, impact={row.get('taskImpact', 'unknown')}): "
                    f"{row.get('detail', '')}",
                    file=sys.stderr,
                )
            print("needs-repair")
            return 1
    if args.command == "verify" and isinstance(result, dict):
        drifted = result.get("drifted") or []
        if drifted:
            for path in drifted:
                print(path, file=sys.stderr)
            print("fix-next: rerun the install one-liner to restore drifted files", file=sys.stderr)
            return 1
        print("verify: ok")
        return 0
    failure = result.get("failure") if isinstance(result, dict) else None
    if args.command in {"init", "upgrade"} and isinstance(failure, str) and failure:
        print(failure, file=sys.stderr)
        print(json.dumps(result, sort_keys=True, separators=(",", ":")))
        return 1
    if args.command == "repair" and not getattr(args, "json", False):
        if not isinstance(result, dict):
            raise TypeError("repair result must be an object")
        status = result.get("status")
        print(
            f"ChaosEngine repair: {status} "
            f"component={result.get('component')} "
            f"action={result.get('action')}"
        )
        if str(status or "") in {"skipped", "blocked"}:
            reason = result.get("reason")
            if isinstance(reason, str) and reason.strip():
                print(f"reason: {reason}", file=sys.stderr)
            return 1
        refresh = result.get("storeRefresh")
        if isinstance(refresh, str) and refresh.startswith("skipped"):
            print(f"store refresh: {refresh}")
        return 0
    if args.command in {"status", "doctor"} and not getattr(args, "json", False):
        if not isinstance(result, dict):
            raise TypeError("doctor/status result must be an object")
        if getattr(args, "agent_summary", False):
            print(format_agent_summary(result), end="")
            return agent_summary_exit_code(result)
        if getattr(args, "digest", False):
            print(load_source_controller("hosts").doctor_digest(result))
            return agent_summary_exit_code(result)
        if getattr(args, "fix_next_only", False):
            body = format_fix_next_only(result)
        else:
            body = format_health_report(result, kind=args.command)
            body = with_completion_target_line(
                body, read_completion_targets(getattr(args, "project", Path(".")))
            )
        if args.command == "doctor":
            import runtime.user_overlay as user_overlay
            project = Path(getattr(args, "project", Path(".")))
            if user_overlay.core_edited(project) and str(result.get("status") or "") == "healthy":
                body = body.replace("ChaosEngine doctor: healthy", "ChaosEngine doctor: warn", 1)
        print(body, end="")
        if args.command == "doctor" and isinstance(result.get("heal"), dict):
            heal_info = result["heal"]
            if heal_info.get("healed"):
                print("Self-heal repaired: " + ", ".join(str(x) for x in heal_info["healed"]))
            if heal_info.get("handoff"):
                print("Heal handoff: " + str(heal_info["handoff"]))
            if heal_info.get("prompt"):
                print("Heal prompt: " + str(heal_info["prompt"]))
        if args.command == "doctor":
            attachment = user_overlay.doctor_lines(project)
            if attachment:
                print(attachment, end="")
            try:
                import runtime.org_lessons as org_lessons
                org_row = org_lessons.doctor_row(project)
                state = str(org_row.get("state") or "off")
                if state == "off":
                    print("org-hub: off")
                else:
                    reason = f" ({org_row['reason']})" if org_row.get("reason") else ""
                    print(
                        f"org-hub: {state}{reason} hub={org_row.get('hubId') or '-'} "
                        f"pack={org_row.get('pack') or '-'} age={org_row.get('ageDays')} "
                        f"outbox={org_row.get('outbox', 0)} quarantine={org_row.get('quarantine', 0)}"
                    )
            except Exception:  # noqa: BLE001 - doctor never fails on optional org-hub display
                pass
            migration = result.get("migration")
            if isinstance(migration, dict) and migration.get("hardCut"):
                print(f"WARNING: {migration['hardCut']}")
            clients = result.get("clients")
            targets = read_completion_targets(getattr(args, "project", Path(".")))
            host_rows = result.get("hosts") if isinstance(result.get("hosts"), dict) else {}
            probes = {}
            for key, row_key in (("grok", "grok"), ("codex", "codexHooks")):
                row = host_rows.get(row_key)
                if isinstance(row, dict):
                    probes[key] = row
            onboarding = format_doctor_host_onboarding(
                clients if isinstance(clients, dict) else {},
                targets=targets,
                probes=probes,
            )
            if onboarding and "Host onboarding cards:" not in body:
                print(onboarding, end="")
            return doctor_exit_code(result)
        return 0
    if args.command == "heal" and not getattr(args, "json", False) and isinstance(result, dict):
        heal_info = result.get("heal") if isinstance(result.get("heal"), dict) else {}
        print(f"ChaosEngine heal ({result.get('scope', 'auto')}): {result.get('status', 'unknown')}")
        if heal_info.get("healed"):
            print("Repaired: " + ", ".join(str(x) for x in heal_info["healed"]))
        if result.get("handoff"):
            print("Handoff: " + str(result["handoff"]))
        if result.get("prompt"):
            print("Agentic heal prompt:\n" + str(result["prompt"]))
        doc_obj = result.get("doctor") if isinstance(result.get("doctor"), dict) else result
        return doctor_exit_code(doc_obj)
    if args.command == "doctor" and isinstance(result, dict):
        try:
            import runtime.org_lessons as org_lessons
            org_row = dict(org_lessons.doctor_row(Path(getattr(args, "project", Path(".")))))
            state = str(org_row.get("state") or "off")
            org_row.setdefault(
                "status",
                "healthy" if state in {"off", "ok", "opted-out"} else ("sync-advisory" if state == "stale" else "degraded"),
            )
            org_row.setdefault("taskImpact", "advisory")
            if isinstance(result.get("components"), dict):
                result["components"]["org-hub"] = org_row
        except Exception:  # noqa: BLE001
            pass
    print(json.dumps(result, sort_keys=True, separators=(",", ":")))
    return doctor_exit_code(result) if args.command == "doctor" else 0
def content_edit_only(project: Path) -> bool:
    """True when receipt drift is only changed bytes of files that still exist."""
    target = Path(project) / ".chaos-engine"
    manifest_path = target / "manifest.json"
    try:
        document = json.loads(manifest_path.read_text(encoding="utf-8"))
        files = document.get("files") if isinstance(document, dict) else None
        payload = installed_payload(target)
    except (OSError, RuntimeError, ValueError, TypeError):
        return False
    if not isinstance(files, dict) or not isinstance(payload, dict):
        return False
    expected = {
        path: digest
        for path, digest in files.items()
        if isinstance(path, str) and isinstance(digest, str)
    }
    edited = [path for path, digest in expected.items() if path in payload and payload[path] != digest]
    missing = [path for path in expected if path not in payload]
    extra = [path for path in payload if path not in expected]
    return bool(edited) and not missing and not extra
_parser_without_uninstall_preview = parser
def parser() -> argparse.ArgumentParser:
    """Project uninstall accepts ``--dry-run`` and ``--plan-fingerprint`` (#605)."""
    built = _parser_without_uninstall_preview()
    subparsers = next(
        (action for action in built._actions if isinstance(action, argparse._SubParsersAction)),
        None,
    )
    command = subparsers.choices.get("uninstall") if subparsers is not None else None
    if command is not None and not any(item.dest == "plan_fingerprint" for item in command._actions):
        command.add_argument(
            "--dry-run",
            "-n",
            dest="dry_run",
            action="store_true",
            help="Print the project removal plan. Writes nothing.",
        )
        command.add_argument(
            "--plan-fingerprint",
            dest="plan_fingerprint",
            default=None,
            help="Reviewed plan fingerprint. Uninstall stops when the tree no longer matches.",
        )
    return built
def _delegate_migrate_to_bootstrap(raw_argv: list[str]) -> int | None:
    """Route ``install.py [install] --migrate-to-user`` straight to disjoint ``bootstrap.py``."""
    env_mig = os.environ.get("CHAOS_ENGINE_MIGRATE_TO_USER", "").strip().casefold() in {"1", "true", "yes"}
    has_flag = "--migrate-to-user" in raw_argv
    if not has_flag and not env_mig:
        return None
    if raw_argv and not raw_argv[0].startswith("-") and raw_argv[0] != "install":
        return None
    forward = list(raw_argv[1:] if raw_argv and raw_argv[0] == "install" else raw_argv)
    if "--migrate-to-user" not in forward:
        forward.append("--migrate-to-user")
    if "--repository" not in forward and not any(a.startswith("--repository=") for a in forward):
        forward.extend(["--repository", "AutomatestHQ/chaos-engine"])
    if "--project" not in forward and not any(a.startswith("--project=") for a in forward):
        forward.extend(["--project", os.getcwd()])
    candidates: list[Path] = []
    try:
        import runtime.user_layer as user_layer
        pay = user_layer.active_user_payload()
        if pay is not None:
            candidates.extend([pay / "bootstrap.py", pay / "installer" / "bootstrap.py"])
    except Exception:
        pass
    root = checkout_root()
    candidates.extend([root / "installer" / "bootstrap.py", root / "bootstrap.py"])
    boot = next((cand for cand in candidates if cand.is_file()), None)
    if boot is None:
        return None
    work = Path(tempfile.mkdtemp(prefix="ce-migrate-bootstrap-"))
    staged = work / "bootstrap.py"
    try:
        shutil.copyfile(boot, staged)
        completed = subprocess.run([sys.executable, str(staged), *forward], check=False)
        return int(completed.returncode)
    finally:
        shutil.rmtree(work, ignore_errors=True)
def _stderr_is_live_tty() -> bool:
    if os.environ.get("TERM") == "dumb" or os.environ.get("CHAOS_ENGINE_QUIET") == "1":
        return False
    isatty = getattr(sys.stderr, "isatty", None)
    try:
        return bool(isatty()) if callable(isatty) else False
    except (OSError, ValueError):
        return False
_MAIN_ENV_KEYS = (
    "NO_COLOR",
    "CHAOS_ENGINE_COLOR",
    "CHAOS_ENGINE_ASCII",
    "CHAOS_ENGINE_HYPERLINKS",
    "CHAOS_ENGINE_COPY_PROMPT",
    "CHAOS_ENGINE_JSON",
    "CHAOS_ENGINE_QUIET",
    "CHAOS_ENGINE_ADDON_PATHS",
    "CHAOS_ENGINE_OVERWRITE_EDITS",
)
def main() -> int:
    if sys.version_info < MINIMUM_PYTHON:
        located = locate_supported_python()
        if located is not None and os.path.realpath(located) != os.path.realpath(sys.executable):
            os.execv(str(located), [str(located), *sys.argv])  # nosec B606 - managed interpreter + this argv
        sys.stderr.write(python_floor_message())
        return 2
    delegated = _delegate_migrate_to_bootstrap(sys.argv[1:])
    if delegated is not None:
        return delegated
    saved_env = {key: os.environ.get(key) for key in _MAIN_ENV_KEYS}
    try:
        args, extra = parser().parse_known_args()
        _apply_ui_flags(args)
        install_snapshot_trap()
        show_doctor_progress = (
            getattr(args, "command", None) == "doctor"
            and not getattr(args, "json", False)
            and not getattr(args, "quiet", False)
            and _stderr_is_live_tty()
        )
        if show_doctor_progress:
            sys.stderr.write("\rRunning ChaosEngine doctor\u2026")
            sys.stderr.flush()
        try:
            result = _command_result(args, extra)
        except KeyboardInterrupt:
            if _stderr_is_live_tty():
                sys.stderr.write("\r\x1b[2K\x1b[?25h")
            sys.stderr.write("ChaosEngine: interrupted (exit 130).\n")
            sys.stderr.flush()
            return 130
        except Exception as error:  # noqa: BLE001 - doctor/lifecycle never raises raw tracebacks (#477 C-1)
            if getattr(args, "command", None) == "doctor" and "ownership drift" in str(error):
                import runtime.user_overlay as user_overlay
                project = Path(getattr(args, "project", Path(".")))
                if content_edit_only(project):
                    print("ChaosEngine doctor: warn")
                    print(user_overlay.doctor_lines(project), end="")
                    return 0
            if show_doctor_progress:
                sys.stderr.write("\r\x1b[2K")
                sys.stderr.flush()
            return _report_blocked(args, error)
        if show_doctor_progress:
            sys.stderr.write("\r\x1b[2K")
            sys.stderr.flush()
        if result is _HANDLED:
            return 0
        return _emit_result(args, result)
    finally:
        for key, previous in saved_env.items():
            if previous is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = previous
if __name__ == "__main__":
    raise SystemExit(main())
