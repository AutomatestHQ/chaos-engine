from __future__ import annotations
def _require_overlay_tool(result: dict, project: Path) -> None:
    """#7964: deleting `.chaos-engine/tool.py` fails doctor and names that file."""
    if not isinstance(result, dict):
        return
    overlay = Path(project) / ".chaos-engine"
    if not overlay.is_dir() or (overlay / "tool.py").is_file():
        return
    result["status"] = "recovery-required"
    components = result.get("components")
    if not isinstance(components, dict):
        components = {}
        result["components"] = components
    components[".chaos-engine/tool.py"] = {
        "status": "recovery-required",
        "detail": ".chaos-engine/tool.py missing",
        "fixNext": f"{_doctor_python_cli()} .chaos-engine/install.py repair --project .",
    }
def _restore_missing_overlay_tool(project: Path) -> dict[str, object]:
    """Copy `chaos-engine/tool.py` into the overlay without removing the old path first.

    A present overlay tool still needs `--component`.
    """
    project = Path(project).resolve()
    overlay = project / ".chaos-engine" / "tool.py"
    if overlay.is_file():
        raise ValueError(
            "repair needs --component when .chaos-engine/tool.py is present; "
            "choose one of " + ", ".join(sorted(REPAIRABLE_COMPONENTS))
        )
    source = project / "chaos-engine" / "tool.py"
    if not source.is_file():
        raise ValueError(
            ".chaos-engine/tool.py missing and chaos-engine/tool.py is not available to restore it"
        )
    overlay.parent.mkdir(parents=True, exist_ok=True)
    temporary = overlay.with_name(f".tool.py.restore-{os.getpid()}")
    try:
        shutil.copy2(source, temporary)
        os.replace(temporary, overlay)
    finally:
        if temporary.exists():
            temporary.unlink()
    return {"status": "repaired", "component": "tool.py", "action": "restored-tool.py"}
def repair_component(project: Path, component: str | None = None, *, runner=None) -> dict[str, object]:
    """Zero-LLM targeted repair for one component; policy-overlay and secret-guard reinstall outside the lock."""
    if component is None or not str(component).strip():
        result = _restore_missing_overlay_tool(Path(project))
    else:
        name = str(component).strip().casefold()
        if name == "policy-overlay":
            import subprocess
            result = _repair_policy_overlay(Path(project).resolve(), runner or subprocess.run)
        elif name == "secret-guard":
            result = _repair_secret_guard(Path(project).resolve())
        else:
            result = _repair_component_locked(project, component, runner=runner)
    migrate_legacy_paths(Path(project))
    _settle_user_overlay(Path(project))
    return result
def linked_worktree_refusal(project: Path) -> str | None:
    """#6178: install into the primary checkout; worktrees get the overlay materialized."""
    if os.environ.get("CHAOS_ENGINE_ALLOW_LINKED_WORKTREE") == "1":
        return None
    module_path = runtime_module(checkout_root(), "worktree_overlay.py")
    if not module_path.is_file():
        return None
    spec = importlib.util.spec_from_file_location("ce_worktree_overlay_install", module_path)
    if spec is None or spec.loader is None:
        return None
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
    return module.linked_worktree_reason(Path(project))
def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description=__doc__)
    commands = result.add_subparsers(dest="command", required=True)
    install_command = commands.add_parser(
        "install",
        epilog=(
            "Optional add-ons stay opt-in (--with-<addon> / --without-<addon>, or "
            "CHAOS_ENGINE_ADDONS=a,b). The one-liner reidentifies a project pack: "
            "the pack home gets that distribution, a matching project gets its user "
            "skills, and every other project stays portable. "
            "List add-ons with: install.py addons --project ."
        ),
    )
    install_command.add_argument("--project", type=Path, default=Path("."), help="Project root (default: current working directory)")
    install_command.add_argument("--preflight", action="store_true", help="Run stage-0 checks and exit.")
    import runtime.install_options as install_options
    install_options.add_install_flags(install_command, entry="install")
    repair_command = commands.add_parser(
        "repair",
        help="Targeted zero-LLM repair for one component (no full wipe).",
    )
    repair_command.add_argument("--project", type=Path, default=Path("."), help="Project root (default: current working directory)")
    repair_command.add_argument(
        "--component",
        required=False,
        default=None,
        choices=sorted(REPAIRABLE_COMPONENTS),
        help=(
            "One component to repair. Omit it only to restore a missing "
            ".chaos-engine/tool.py from chaos-engine/tool.py."
        ),
    )
    repair_command.add_argument("--json", action="store_true")
    for name in ("status", "doctor", "rollback", "uninstall"):
        command = commands.add_parser(name)
        command.add_argument("--project", type=Path, default=Path("."), help="Project root (default: current working directory)")
        if name == "rollback":
            command.add_argument(
                "--backup",
                type=Path,
                default=None,
                help="Restore from a specific scoped backup directory.",
            )
        if name == "uninstall":
            command.add_argument(
                "--scope",
                choices=("project", "user", "all"),
                default="project",
                help="Remove one scope. Others are untouched.",
            )
        if name in {"status", "doctor"}:
            command.add_argument(
                "--scope",
                choices=("auto", "project", "user"),
                default="auto",
                help="Inspect project overlay, user install, or auto-detect (#655).",
            )
            if name == "doctor":
                command.add_argument("--fix", action="store_true", help="Repair safe issues and emit heal-handoff.md if manual steps remain (#940).")
                command.add_argument("--fast", action="store_true", help="Verify user-receipt hooksProbe without re-running probes (#1235).")
            command.add_argument("--json", action="store_true")
            command.add_argument(
                "--agent-summary",
                action="store_true",
                help="Print at most four lines: pass/fail, component, hash, drift.",
            )
            command.add_argument(
                "--digest",
                action="store_true",
                help="One line when healthy; otherwise only failing checks with fix-next (#6179).",
            )
            command.add_argument(
                "--fix-next-only",
                action="store_true",
                help="Print only fix-next repair lines (zero-LLM / script-first).",
            )
    heal_command = commands.add_parser("heal", help="Deterministically repair safe issues and print consolidated agentic heal prompt (#940).")
    heal_command.add_argument("--project", type=Path, default=Path("."), help="Project root (default: current working directory)")
    heal_command.add_argument("--scope", choices=("auto", "project", "user"), default="auto")
    heal_command.add_argument("--print-prompt", action="store_true", help="Print only the consolidated agentic healing prompt.")
    heal_command.add_argument("--agent", default="", help="Target host label for prompt formatting.")
    heal_command.add_argument("--json", action="store_true")
    addons_command = commands.add_parser(
        "addons", help="List optional add-ons, installed and available (never installs)."
    )
    addons_command.add_argument("--project", type=Path, default=Path("."), help="Project root (default: current working directory)")
    addons_command.add_argument("--source", type=Path, default=checkout_root())
    addons_command.add_argument("--json", action="store_true")
    explain = commands.add_parser("explain")
    explain.add_argument("event")
    explain.add_argument("--project", type=Path, default=Path("."), help="Project root (default: current working directory)")
    explain.add_argument(
        "--host", choices=("codex", "claude", "gemini", "grok", "copilot"), required=True
    )
    explain.add_argument("--session", default="diagnostic-session")
    explain.add_argument("--phase", default="ReadOnly")
    explain.add_argument("--target-phase", default="")
    explain.add_argument("--cancelled", action="store_true")
    explain.add_argument("--timeout", action="store_true")
    explain.add_argument("--json", action="store_true")
    bundle_command = commands.add_parser("bundle", help="Build an offline install bundle (#6415).")
    bundle_command.add_argument("--source", required=True, type=Path)
    bundle_command.add_argument("--commit", required=True)
    bundle_command.add_argument("--output", required=True, type=Path)
    cache = commands.add_parser("cache")
    cache_commands = cache.add_subparsers(dest="cache_command", required=True)
    cache_status = cache_commands.add_parser("status")
    cache_status.add_argument("--component", choices=("maven-tools-mcp", "downloads"), required=True)
    cache_purge = cache_commands.add_parser("purge")
    cache_purge.add_argument("--component", choices=("maven-tools-mcp", "downloads"), required=True)
    cache_purge.add_argument("--version", help="required for maven-tools-mcp")
    init_command = commands.add_parser(
        "init",
        help="Guided portable init: role, tool, thin entry files, then doctor.",
    )
    init_command.add_argument("--project", type=Path, default=Path("."), help="Project root (default: current working directory)")
    init_command.add_argument(
        "--role",
        help="tester, frontend, backend, product-owner, or scrum-master",
    )
    init_command.add_argument("--tool", help="grok, claude, codex, gemini, or cursor")
    init_command.add_argument(
        "--yes",
        action="store_true",
        help="Do not prompt. Required when stdin is not a terminal.",
    )
    init_command.add_argument("--source", type=Path, help="Portable ChaosEngine tree (default: this checkout)")
    init_command.add_argument(
        "--commit",
        help="40-hex pin. HEAD is refused. Default: this checkout's resolved commit.",
    )
    upgrade_command = commands.add_parser(
        "upgrade",
        help="Upgrade the overlay to a 40-hex pin. HEAD is refused.",
    )
    upgrade_command.add_argument("--project", type=Path, default=Path("."), help="Project root (default: current working directory)")
    upgrade_command.add_argument("--source", type=Path)
    upgrade_command.add_argument("--commit", help="40-hex pin. HEAD is refused.")
    upgrade_command.add_argument("--mode", dest="instructions_mode", choices=("merge", "replace"), default=None)
    upgrade_command.add_argument("--scope", dest="scope", choices=("project", "user", "both"), default=None)
    upgrade_command.add_argument("--yes", "--no-input", dest="no_input", action="store_true")
    upgrade_command.add_argument("--dry-run", "-n", dest="dry_run", action="store_true")
    upgrade_command.add_argument("--allow-dirty", dest="allow_dirty", action="store_true")
    upgrade_command.add_argument("--force-replace-source-tree", dest="force_replace_source_tree", action="store_true")
    upgrade_command.add_argument("--include-local", dest="include_local", action="store_true")
    verify_command = commands.add_parser("verify", help="Exit 1 and name drifted payload files.")
    verify_command.add_argument("--project", type=Path, default=Path("."), help="Project root (default: current working directory)")
    restore_command = commands.add_parser("restore-edits", help="Copy one kept-edits stamp back into .chaos-engine.")
    restore_command.add_argument("stamp")
    restore_command.add_argument("--project", type=Path, default=Path("."), help="Project root (default: current working directory)")
    config_command = commands.add_parser("config", help="Show or edit the layered installer config.")
    config_commands = config_command.add_subparsers(dest="config_command", required=True)
    config_show = config_commands.add_parser("show")
    config_path = config_commands.add_parser("path")
    config_validate = config_commands.add_parser("validate")
    config_set = config_commands.add_parser("set")
    config_migrate = config_commands.add_parser("migrate-paths")
    for command in (config_show, config_path, config_validate, config_migrate):
        command.add_argument("--project", type=Path, default=Path("."), help="Project root (default: current working directory)")
        command.add_argument("--config", dest="config_path", default=None)
    config_show.add_argument("--json", action="store_true")
    config_validate.add_argument("file", nargs="?")
    config_set.add_argument("--root", type=Path, default=Path("."), dest="project")
    config_set.add_argument("--config", dest="config_path", default=None)
    config_set.add_argument("key")
    config_set.add_argument("value")
    config_level = config_set.add_mutually_exclusive_group(required=True)
    config_level.add_argument("--user", dest="level", action="store_const", const="user")
    config_level.add_argument("--project", dest="level", action="store_const", const="project")
    config_level.add_argument("--local", dest="level", action="store_const", const="local")
    config_migrate.add_argument("--yes", action="store_true")
    config_migrate.add_argument("--dry-run", action="store_true")
    instruction_restore = commands.add_parser("restore", help="Undo a --mode replace.")
    instruction_restore.add_argument("--project", type=Path, default=Path("."), help="Project root (default: current working directory)")
    instruction_restore.add_argument("--backup", default=None, help="Stamp from restore --list.")
    instruction_restore.add_argument("--list", action="store_true", dest="list_backups")
    instruction_restore.add_argument("--dry-run", action="store_true")
    instructions_command = commands.add_parser(
        "instructions",
        help="Print the inventory and conflict report without installing.",
    )
    instructions_command.add_argument("--project", type=Path, default=Path("."), help="Project root (default: current working directory)")
    return result
GUIDED_ROLES = ("tester", "frontend", "backend", "product-owner", "scrum-master")
GUIDED_TOOLS = ("grok", "claude", "codex", "gemini", "cursor")
GUIDED_STATE = ".chaos-engine-state/guided-init.json"
def _guided_failure(name: str) -> dict[str, str]:
    return {"failure": name, "status": name}
def _prompt_guided_choice(label: str, allowed: tuple[str, ...], current: str | None) -> str:
    selected = (current or "").strip()
    while selected not in allowed:
        selected = input(f"{label} ({', '.join(allowed)}): ").strip()
    return selected
def _validate_guided_choice(args: argparse.Namespace) -> dict[str, str] | None:
    """Non-interactive init needs --role, --tool, and --yes. A TTY may prompt."""
    if not getattr(args, "yes", False):
        if not sys.stdin.isatty():
            return _guided_failure("guided-flags-required")
        args.role = _prompt_guided_choice("Role", GUIDED_ROLES, getattr(args, "role", None))
        args.tool = _prompt_guided_choice("Tool", GUIDED_TOOLS, getattr(args, "tool", None))
        args.yes = True
    role = str(getattr(args, "role", None) or "")
    tool = str(getattr(args, "tool", None) or "")
    if role not in GUIDED_ROLES:
        return _guided_failure("role-invalid")
    if tool not in GUIDED_TOOLS:
        return _guided_failure("tool-invalid")
    return None
def _guided_pin(args: argparse.Namespace) -> tuple[Path, str]:
    """Resolve a 40-hex pin. The string HEAD is refused."""
    raw_source = getattr(args, "source", None)
    if raw_source is not None:
        _reject_url_install_source(raw_source)
    source = normalize_install_source(
        Path(raw_source) if raw_source is not None else checkout_root()
    )
    commit = getattr(args, "commit", None)
    if isinstance(commit, str) and commit.strip().casefold() == "head":
        raise ValueError("pin-required")
    if commit is None or not str(commit).strip():
        resolved = detect_full_commit(source)
        if resolved is None:
            raise ValueError("pin-required")
        return source, resolved
    lowered = str(commit).strip().casefold()
    resolved = lowered if COMMIT_PATTERN.fullmatch(lowered) else resolve_commit_sha(lowered, cwd=source)
    if getattr(args, "command", None) == "upgrade" and any((p / ".git").exists() for p in (source, *source.parents)):
        git = shutil.which("git")
        if not git:
            raise ValueError(f"source-git-unavailable: git is required to verify {source} against {resolved}")
        top_proc = subprocess.run([git, "-C", str(source), "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=False, timeout=30)
        if top_proc.returncode != 0 or not top_proc.stdout.strip():
            raise ValueError(f"source-head-unreadable: {source} ({top_proc.stderr.strip() or 'show-toplevel failed'})")
        toplevel = Path(top_proc.stdout.strip())
        head_proc = subprocess.run([git, "-C", str(toplevel), "rev-parse", "HEAD"], capture_output=True, text=True, check=False, timeout=30)
        if head_proc.returncode != 0:
            raise ValueError(f"source-head-unreadable: {toplevel} ({head_proc.stderr.strip() or 'rev-parse failed'})")
        actual_head = head_proc.stdout.strip().casefold()
        if actual_head != resolved:
            raise ValueError(f"source-commit-mismatch: {toplevel} HEAD is {actual_head}, expected {resolved}")
        if not getattr(args, "allow_dirty", False):
            st_proc = subprocess.run([git, "-C", str(toplevel), "status", "--porcelain"], capture_output=True, text=True, check=False, timeout=30)
            if st_proc.returncode != 0:
                raise ValueError(f"source-status-failed: {toplevel} ({st_proc.stderr.strip() or 'status failed'})")
            if st_proc.stdout.strip():
                raise ValueError(f"source-tree-dirty: {toplevel} has uncommitted changes (pass --allow-dirty to override)")
    return source, resolved
def _write_guided_selection(project: Path, role: str, tool: str) -> None:
    path = project / GUIDED_STATE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"role": role, "tool": tool}, sort_keys=True) + "\n",
        encoding="utf-8",
    )
def _read_guided_tool(project: Path) -> str | None:
    path = project / GUIDED_STATE
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    tool = payload.get("tool") if isinstance(payload, dict) else None
    if tool in GUIDED_TOOLS:
        return str(tool)
    return None
def _merge_entry(project: Path, relative: str, merge) -> None:
    path = project / relative
    before = path.read_bytes() if path.is_file() and not path.is_symlink() else None
    merged = merge(before)
    if before == merged and path.is_file():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(merged)
def _write_thin_entries(project: Path, hosts) -> None:
    """Write thin host pointers through hosts.py and keep text outside the markers."""
    block = hosts.instruction_block()
    _merge_entry(
        project,
        "AGENTS.md",
        lambda before: hosts.merge_instruction(before, block, relative="AGENTS.md"),
    )
    for relative in hosts.IMPORT_POINTER_FILES:
        _merge_entry(
            project,
            relative,
            lambda before, relative=relative: hosts.import_pointer_instruction(
                before, relative=relative
            ),
        )
    copilot = hosts.copilot_instruction_block()
    _merge_entry(
        project,
        ".github/copilot-instructions.md",
        lambda before: hosts.merge_instruction(
            before, copilot, relative=".github/copilot-instructions.md"
        ),
    )
def _publish_guided_overlay(
    project: Path,
    source: Path,
    commit: str,
    tool: str | None,
    *,
    requested: set[str] | None = None,
    removed: set[str] | None = None,
) -> Path:
    planned, addons = plan_install(project, source, requested, removed)
    target = install(
        project,
        source,
        commit,
        distribution=planned,
        addons=addons,
    )
    _write_thin_entries(project, load_installed_controller(target, "hosts"))
    if tool is not None:
        apply_install_host_completion(project, (tool,))
    return target
def _run_guided_init(args: argparse.Namespace) -> dict[str, object]:
    refused = _validate_guided_choice(args)
    if refused is not None:
        return refused
    project = Path(args.project)
    source, commit = _guided_pin(args)
    role = str(args.role)
    tool = str(args.tool)
    target = _publish_guided_overlay(project, source, commit, tool)
    _write_guided_selection(project, role, tool)
    try:
        document = _doctor_result(project)
    except (OSError, RuntimeError, ValueError):
        return _guided_failure("doctor-not-clean")
    if doctor_exit_code(document) != 0:
        return _guided_failure("doctor-not-clean")
    return {
        "status": "installed",
        "root": str(target),
        "commit": commit,
        "role": role,
        "tool": tool,
    }
_CONTRACT_RECOVERY = ("hosts", "policy-overlay", "graphify", "mempalace")
class _EscalatingNames(list):
    """Backward-compatible component names plus the rows those names came from."""
    escalating_rows: list[dict[str, object]]
    def __init__(self, rows: list[dict[str, object]]) -> None:
        super().__init__(str(row["name"]) for row in rows)
        self.escalating_rows = rows
def _escalating_contract_rows(document: dict) -> list[dict[str, object]]:
    """Escalating contract component dicts, each carrying its component name."""
    if not isinstance(document, dict):
        return []
    components = document.get("components")
    if not isinstance(components, dict):
        components = {}
    rows: list[dict[str, object]] = []
    hosts = document.get("hosts")
    host_row = components.get("hosts")
    chosen = None
    if isinstance(host_row, dict) and component_escalates_overall(host_row):
        chosen = host_row
    elif isinstance(hosts, dict) and component_escalates_overall(hosts):
        chosen = hosts
    if chosen is not None:
        rows.append({**chosen, "name": "hosts"})
    for key in _CONTRACT_RECOVERY[1:]:
        row = components.get(key)
        if isinstance(row, dict) and component_escalates_overall(row):
            rows.append({**row, "name": key})
    return rows
def _contract_recovery_names(document: dict) -> list[str]:
    """Contract rows that escalate overall doctor, not only status recovery-required."""
    return [str(row["name"]) for row in _escalating_contract_rows(document)]
def _needs_repair_payload(base: dict[str, object], names: list[str]) -> dict[str, object]:
    merged = dict(base)
    merged["status"] = "needs-repair"
    merged["failure"] = "needs-repair"
    merged["components"] = [str(name) for name in names]
    rows = getattr(names, "escalating_rows", None)
    if isinstance(rows, list):
        merged["escalatingRows"] = rows
    return merged
def _contract_blockers(project: Path) -> list[str] | None:
    """Escalating contract names. None when doctor itself cannot run."""
    try:
        document = _doctor_result(project)
    except (OSError, RuntimeError, ValueError):
        return None
    return _EscalatingNames(_escalating_contract_rows(document))
def _rebind_contract_drift(project: Path) -> None:
    """Rebind host, policy, and stale Graphify receipts when upgrade drift is the cause."""
    repaired_hosts = False
    if upgrade_host_receipt_drift_needed(project):
        repair_component(project, "hosts")
        repaired_hosts = True
    names = _contract_blockers(project)
    if not names:
        return
    repaired_any = False
    if "policy-overlay" in names:
        _repair_policy_overlay(project, subprocess.run)
        repaired_any = True
    if "hosts" in names and not repaired_hosts:
        repair_component(project, "hosts")
        repaired_any = True
    if repaired_any:
        names = _contract_blockers(project)
    if names and "graphify" in names:
        if _refresh_shared_store(project, "graphify") == "current":
            after = _contract_blockers(project)
            if not after or "graphify" not in after:
                return
        try:
            repair_component(project, "graphify")
        except (OSError, RuntimeError, ValueError) as error:
            print(f"upgrade graphify repair warning: {error}", file=sys.stderr)
def _annotate_install_contract(project: Path, result: object) -> object:
    """Fail a CLI install closed when a contract component escalates.

    A doctor exception stays installed. A fresh project raises ValueError when
    the plugin manifest is missing, and that install is still complete. Upgrade
    stays installed on that same exception. Needs-repair is only a non-empty
    escalating name list. Verify still fails closed when doctor cannot run.
    """
    if not isinstance(result, dict) or result.get("status") != "installed":
        return result
    names = _contract_blockers(project)
    if not names:
        return result
    return _needs_repair_payload(result, names)
def _repair_graphify_extra_after_upgrade(project: Path) -> None:
    """Put anyio back on an already-installed graphify. File copy does not.

    Pytest skips this so a unit run cannot rewrite the operator's uv tools.
    The installer-contract cell is not pytest, so the upgrade there still repairs.
    """
    if os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("PYTEST_XDIST_WORKER"):
        return
    if _running_under_tests():
        return
    target = Path(project) / INSTALL_DIRECTORY
    spec_path = target / "dependencies.json"
    if not spec_path.is_file() or is_link_or_reparse(spec_path):
        return
    try:
        controller = load_dependency_controller(target)
    except (OSError, RuntimeError, ValueError, ImportError):
        return
    spec_obj = None
    load_spec = getattr(controller, "load_specification", None)
    if not callable(load_spec):
        return
    for attr in ("repair_graphify_extra_if_present", "repair_mempalace_extra_if_present"):
        repair = getattr(controller, attr, None)
        if callable(repair):
            if spec_obj is None:
                spec_obj = load_spec(spec_path)
            repair(Path(project), spec_obj)
def _extract_stale_payload_commit(cmdline: str, target_commit: str, expected_payload_root: str = "") -> str | None:
    if not cmdline or not re.search(r"\bplan\s+watch\b", cmdline):
        return None
    norm = cmdline.replace("\\", "/")
    cmp_cmd = norm.casefold() if os.name == "nt" else norm
    if expected_payload_root:
        root = expected_payload_root.replace("\\", "/").rstrip("/")
        cmp_root = (root.casefold() if os.name == "nt" else root) + "/"
        idx = cmp_cmd.find(cmp_root)
        m = re.match(r"([0-9a-f]{7,64})/tool\.py(?=[\s\"']|$)", cmp_cmd[idx + len(cmp_root):]) if idx >= 0 else None
    else:
        m = re.search(r"/payload/([0-9a-fA-F]{7,64})/tool\.py(?=[\s\"']|$)", norm)
    found, tgt = (m.group(1).casefold() if m else ""), target_commit.strip().casefold()
    return m.group(1) if (m and tgt and not found.startswith(tgt) and not tgt.startswith(found)) else None
def _watcher_cmdline(pid: int, proc_utils_mod) -> str:
    cmd = str(proc_utils_mod.process_cmdline(pid) or "")
    if os.name == "nt" and "tool.py" not in cmd and (ps := shutil.which("powershell") or shutil.which("pwsh")):
        with contextlib.suppress(OSError, subprocess.TimeoutExpired):
            res = subprocess.run([ps, "-NoProfile", "-Command", f"(Get-CimInstance Win32_Process -Filter 'ProcessId={int(pid)}').CommandLine"], capture_output=True, text=True, timeout=3.0, check=False)  # nosec B603
            if res.returncode == 0 and (res.stdout or "").strip():
                return res.stdout.strip()
    return cmd
def _retire_stale_plan_watchers(project: Path, target_commit: str, *, data_root: Path | None = None, user_scope: bool = False) -> dict[str, list[dict[str, object]]]:
    """Detect and gracefully retire/restart plan watch PIDs pinned to an older payload commit (#1235)."""
    out: dict[str, list[dict[str, object]]] = {"retired": [], "restarted": [], "remaining": []}
    if not target_commit or len(target_commit.strip()) < 7:
        return out
    try:
        from runtime import proc_utils, user_paths
    except Exception:
        return out
    expected_root = str((Path(data_root).resolve() if data_root else Path()) / "payload") if data_root is not None else ""
    sdirs: list[Path] = [Path(project) / ".chaos-engine-state"]
    with contextlib.suppress(Exception):
        if (ws := user_paths.workspace_state_dir(Path(project))) not in sdirs:
            sdirs.append(ws)
    if user_scope:
        with contextlib.suppress(Exception):
            wr = user_paths.state_dir() / "workspaces"
            if wr.is_dir():
                sdirs.extend(sorted(p for p in wr.iterdir() if p.is_dir()))
    cands: dict[int, tuple[dict, list[Path]]] = {}
    for sdir in sdirs:
        if not sdir.is_dir():
            continue
        files = [sdir / "plan-pane.json", sdir / "plan-mux-ctl.json"]
        for sub in ("plan-panes", "plan-mux"):
            if (sd := sdir / sub).is_dir():
                files.extend(sorted(sd.glob("*.json")))
        for path in files:
            if not path.is_file() or path.is_symlink():
                continue
            with contextlib.suppress(OSError, ValueError):
                doc = json.loads(path.read_text(encoding="utf-8"))
                pid = doc.get("pid") if isinstance(doc, dict) else None
                if isinstance(pid, int) and not isinstance(pid, bool) and pid > 1:
                    prev_doc, prev_paths = cands.get(pid, (doc, []))
                    cands[pid] = (prev_doc, [*prev_paths, path] if path not in prev_paths else prev_paths)
    if os.name != "nt" and expected_root and Path("/proc").is_dir():
        with contextlib.suppress(OSError):
            for entry in Path("/proc").iterdir():
                if not entry.name.isdigit() or (pid := int(entry.name)) <= 1 or pid in cands:
                    continue
                with contextlib.suppress(OSError):
                    cmd = (entry / "cmdline").read_bytes().replace(b"\x00", b" ").decode("utf-8", errors="replace").strip()
                    if _extract_stale_payload_commit(cmd, target_commit, expected_root):
                        cands[pid] = ({}, [])
    plan_pane = None
    with contextlib.suppress(Exception):
        from runtime import plan_pane as plan_pane
    for pid, (doc, paths) in sorted(cands.items()):
        with contextlib.suppress(OSError, ValueError, RuntimeError, subprocess.SubprocessError):
            if proc_utils.is_protected_pid(pid) or not proc_utils.pid_alive(pid):
                continue
            rec_tok = str(doc.get("proc_start") or "")
            if rec_tok and (live_tok := proc_utils.pid_start_token(pid)) and live_tok != rec_tok:
                continue
            old_commit = _extract_stale_payload_commit(_watcher_cmdline(pid, proc_utils), target_commit, expected_root)
            if not old_commit:
                continue
            proc_utils.terminate_process(pid, tree=False, timeout=2.0)
            if proc_utils.pid_alive(pid):
                out["remaining"].append({"pid": pid, "commit": old_commit})
                continue
            for sp in paths:
                with contextlib.suppress(OSError, ValueError):
                    if sp.is_file() and json.loads(sp.read_text(encoding="utf-8")).get("pid") == pid:
                        sp.unlink()
            out["retired"].append({"pid": pid, "commit": old_commit})
            wp, rk = Path(str(doc.get("project") or project)), str(doc.get("key") or "")
            if plan_pane is not None and rk and wp.is_dir():
                with contextlib.suppress(Exception):
                    if plan_pane.resolve_terminal_key(os.environ, wp) == rk and plan_pane.reopen_watch_pane(wp, restart=False) == "launched":
                        out["restarted"].append({"pid": pid, "project": str(wp)})
    return out
def _attach_stale_watchers(out: dict[str, object], project: Path, user: dict[str, object], fallback_commit: str) -> None:
    if user.get("status") != "dry-run":
        import runtime.user_layer as user_layer
        stale = _retire_stale_plan_watchers(project, str(user.get("commit") or fallback_commit), data_root=user_layer.data_dir(), user_scope=True)
        if stale["retired"] or stale["remaining"]:
            out["stalePlanWatchers"] = stale
def _run_guided_upgrade(
    args: argparse.Namespace,
    *,
    requested: set[str] | None = None,
    removed: set[str] | None = None,
) -> dict[str, object]:
    project = Path(args.project)
    _apply_install_config(args)
    replaced = _instruction_replace(args)
    if replaced == "dry-run":
        return {"status": "dry-run"}
    if getattr(args, "_user_scope", False):
        user = _install_user_scope(args)
        out: dict[str, object] = {"status": "installed", "root": str(project), "userLayer": user.get("status")}
        _attach_stale_watchers(out, project, user, _user_layer_commit(args) if user.get("status") != "dry-run" else "")
        return out
    if _bundle_flags_set(args):
        write_bundle_options(project, bundle_from_install_args(args))
    source, commit = _guided_pin(args)
    target = _publish_guided_overlay(
        project,
        source,
        commit,
        _read_guided_tool(project),
        requested=requested,
        removed=removed,
    )
    with contextlib.suppress(OSError):
        _strip_retired_mcp(project)
    _repair_graphify_extra_after_upgrade(project)
    migrate_legacy_paths(project)
    _rebind_contract_drift(project)
    consumer = _consumer_mode_module()
    if consumer is not None and consumer.enabled(project):
        consumer.write_exclude(project, load_installed_controller(target, "hosts").managed_paths())
    payload: dict[str, object] = {"status": "installed", "root": str(target), "commit": commit}
    if getattr(args, "_user_scope_also", False):
        user = _install_user_scope(args)
        payload["userLayer"] = user.get("status")
        _attach_stale_watchers(payload, project, user, commit)
    names = _contract_blockers(project)
    if names:
        return _needs_repair_payload(payload, names)
    return payload
def _doctor_python_cli() -> str:
    """Return the platform-local interpreter token used in fix-next commands."""
    return "py -3" if os.name == "nt" else "python3"
def _self_host_checkout(project: Path) -> bool:
    """True for this harness tree (skill + VERSION + install.py), not a consumer repo."""
    skill = project / "harness" / "skills" / "chaos-engine" / "SKILL.md"
    if not skill.is_file():
        skill = project / "skills" / "chaos-engine" / "SKILL.md"
    return skill.is_file() and (project / "VERSION").is_file() and (project / "install.py").is_file()
def _seal_escalating_checks(result: dict) -> None:
    """Every recovery-required doctor names its blockers. Healthy counts exclude them."""
    if str(result.get("status") or "") != "recovery-required":
        return
    components = result.get("components")
    if not isinstance(components, dict):
        components = {}
        result["components"] = components
    rows: list[dict[str, object]] = []
    seen: set[str] = set()
    def add(name: str, item: dict) -> None:
        if name in seen:
            return
        seen.add(name)
        reason = str(item.get("detail") or item.get("reason") or item.get("status") or "recovery-required")
        fix = str(item.get("fixNext") or f"{_doctor_python_cli()} .chaos-engine/install.py doctor --project .")
        rows.append({"name": name, "status": "recovery-required", "reason": reason, "fixNext": fix})
        current = components.get(name)
        if not isinstance(current, dict) or not component_escalates_overall(current):
            components[name] = {
                "status": "recovery-required",
                "taskImpact": "required",
                "detail": reason,
                "fixNext": fix,
            }
    for name, item in list(components.items()):
        if isinstance(item, dict) and component_escalates_overall(item):
            add(str(name), item)
    hosts = result.get("hosts")
    if isinstance(hosts, dict) and component_escalates_overall(hosts):
        add("hosts", hosts)
    if not rows:
        add("contract", {"detail": "doctor status recovery-required"})
    result["escalatingChecks"] = rows
_reconcile_doctor_overall_status = reconcile_doctor_overall_status
def reconcile_doctor_overall_status(result: dict[str, object]) -> None:
    _reconcile_doctor_overall_status(result)
    if isinstance(result, dict):
        _seal_escalating_checks(result)
def _component_severity(item: dict[str, object]) -> str:
    """Map one component record to a scannable severity for human doctor output."""
    status = str(item.get("status") or "unknown")
    impact = str(item.get("taskImpact") or "required")
    if status == "healthy":
        return "ok"
    if str(item.get("detail") or "").startswith("n/a - not a git repository"):
        return "warning"  # #7303: nothing to repair in a non-git project.
    if status == "absent" and impact == "optional":
        return "ok"
    if status == "absent" and item.get("intentionalSkip") is True:
        return "ok"
    if status == "compatible-legacy":
        return "info"
    if status == "migration-required":
        return "warning"
    if impact == "advisory":
        return "warning"
    if impact == "required-when-indexed":
        return "warning" if status == "absent" else "error"
    if impact == "optional":
        return "info"
    return "error"
def _is_soft_doctor_status(item: dict[str, object]) -> bool:
    """True for soft/non-escalating component statuses (#5831)."""
    return str(item.get("status") or "") in DOCTOR_SOFT_STATUSES
def _is_install_failure_heal_handoff_fix_next(value: object) -> bool:
    """Detect leftover install-failure / heal-handoff operator prompts (#5831)."""
    if not isinstance(value, str):
        return False
    lowered = value.casefold()
    return (
        "heal-handoff.md" in lowered
        or "do not rerun the install one-liner" in lowered
        or "do not invent an alternate companion installer" in lowered
        or "official-self-heal-handoff.md" in lowered
    )
def clear_soft_status_install_failure_fix_next(components: object) -> None:
    """Drop leftover install-failure heal-handoff fixNext from soft components (#5831).

    Soft statuses keep their soft-status-specific messaging via component_fix_next
    when fixNext is absent; they must not print a stale heal handoff after overall
    is already healthy/soft.
    """
    if not isinstance(components, dict):
        return
    for item in components.values():
        if not isinstance(item, dict):
            continue
        if not _is_soft_doctor_status(item):
            continue
        if _is_install_failure_heal_handoff_fix_next(item.get("fixNext")):
            item.pop("fixNext", None)
def _has_targeted_repair_fix_next(item: dict[str, object]) -> bool:
    """Keep a component's own one-command repair over a generic handoff (#6337)."""
    fix_next = item.get("fixNext")
    return isinstance(fix_next, str) and "--component maven-tools-mcp" in fix_next
def apply_merge_handoff_fix_next(project: Path, components: object) -> None:
    """Point doctor fix-next at the merge handoff instead of a blind reinstall."""
    if not isinstance(components, dict):
        return
    companion = Path(project) / ".chaos-engine-state" / "companion-handoff.md"
    if companion.is_file() and not is_link_or_reparse(companion):
        message = (
            "Complete the agent heal using .chaos-engine-state/companion-handoff.md, "
            "then rerun doctor. Do not invent an alternate companion installer."
        )
        for key, item in components.items():
            if not isinstance(item, dict):
                continue
            if _is_soft_doctor_status(item):
                continue
            if str(key).startswith("companion-") and _component_severity(item) != "ok":
                item["fixNext"] = message
    official = Path(project) / ".chaos-engine-state" / "official-self-heal-handoff.md"
    if official.is_file() and not is_link_or_reparse(official):
        message = (
            "Complete the agent heal using "
            ".chaos-engine-state/official-self-heal-handoff.md (exact official "
            "install command), then rerun doctor."
        )
        for name in ("memory", "mempalace", "graphify"):
            item = components.get(name)
            if not isinstance(item, dict):
                continue
            if _is_soft_doctor_status(item):
                continue
            if _component_severity(item) != "ok":
                item["fixNext"] = message
    heal = Path(project) / ".chaos-engine-state" / "heal-handoff.md"
    if heal.is_file() and not is_link_or_reparse(heal):
        message = (
            "Complete the agent heal using .chaos-engine-state/heal-handoff.md, "
            "then rerun doctor. Do not rerun the install one-liner."
        )
        for item in components.values():
            if not isinstance(item, dict):
                continue
            if _component_severity(item) == "ok" or _is_soft_doctor_status(item):
                continue
            if _has_targeted_repair_fix_next(item):
                continue
            item["fixNext"] = message
        clear_soft_status_install_failure_fix_next(components)
        return
    overlay = Path(project) / ".chaos-engine-state" / "overlay-handoff.md"
    if overlay.is_file() and not is_link_or_reparse(overlay):
        message = (
            "Complete the agent overlay heal using .chaos-engine-state/overlay-handoff.md, "
            "then rerun doctor. Do not rerun the install one-liner."
        )
        for item in components.values():
            if not isinstance(item, dict):
                continue
            if _component_severity(item) == "ok" or _is_soft_doctor_status(item):
                continue
            if _has_targeted_repair_fix_next(item):
                continue
            item["fixNext"] = message
        clear_soft_status_install_failure_fix_next(components)
        return
    handoff = Path(project) / ".chaos-engine-state" / "merge-handoff.md"
    if not handoff.is_file() or is_link_or_reparse(handoff):
        clear_soft_status_install_failure_fix_next(components)
        return
    message = (
        "Complete the agent merge using .chaos-engine-state/merge-handoff.md, "
        "then rerun doctor."
    )
    for item in components.values():
        if not isinstance(item, dict):
            continue
        if _component_severity(item) == "ok" or _is_soft_doctor_status(item):
            continue
        if _has_targeted_repair_fix_next(item):
            continue
        item["fixNext"] = message
    clear_soft_status_install_failure_fix_next(components)
def _looks_like_fix_next(detail: object) -> bool:
    if not isinstance(detail, str):
        return False
    lowered = detail.casefold()
    return any(
        token in lowered
        for token in ("run ", "rerun ", "restore ", "reinstall", "install ", "`", "python")
    ) and len(detail) <= 320
def _has_installed_core(project: Path | None) -> bool:
    if project is None:
        return False
    return (Path(project) / ".chaos-engine" / "install.py").is_file()
def _has_user_install() -> bool:
    try:
        import runtime.user_layer as user_layer
        return (user_layer.data_dir() / "user-receipt.json").is_file()
    except Exception:
        return False
def component_fix_next(
    name: str,
    item: dict[str, object],
    *,
    project: Path | None = None,
) -> str | None:
    """Return one actionable fix-next string for an unhealthy component, else None."""
    status = str(item.get("status") or "")
    impact = str(item.get("taskImpact") or "required")
    if status == "healthy" or (status == "absent" and impact == "optional"):
        return None
    if status == "absent" and item.get("intentionalSkip") is True:
        return None
    fix_next = item.get("fixNext")
    if (
        name in {"plugins", "tools"}
        and _is_install_failure_heal_handoff_fix_next(fix_next)
        and not (isinstance(fix_next, str) and "--component" in fix_next)
    ):
        fix_next = None
    if isinstance(fix_next, str) and fix_next.strip():
        return fix_next.strip()
    detail = item.get("detail")
    if _looks_like_fix_next(detail):
        return str(detail).strip()
    reason = item.get("reason")
    if _looks_like_fix_next(reason):
        return str(reason).strip()
    code = item.get("code")
    cli = _doctor_python_cli()
    core_present = _has_installed_core(project)
    user_only = (
        name.startswith(("identity:", "handoff:", "user-link", "orphan-project-hooks", "dual-layer"))
        or (
            not core_present
            and _has_user_install()
            and code not in {"CE_CORE_MISSING", "CE_WIPED_RUNTIME", "CE_DEPENDENCY_RECEIPT_MISSING"}
            and name != "core"
        )
    )
    if name.startswith("identity:"):
        host = name.split(":", 1)[1]
        if user_only:
            return f"Run `chaosengine-harness heal` or `chaosengine-harness doctor --scope user --fix` (or inspect `{host}` hook config)."
        return f"Run `{cli} .chaos-engine/tool.py doctor --host {host}` or start a live {host} session."
    if name.startswith("handoff:"):
        target_path = str(item.get("path") or name.split(":", 1)[1])
        return f"Inspect and merge ChaosEngine config in `{target_path}`, or run `chaosengine-harness heal`."
    if user_only:
        return "Run `chaosengine-harness heal` or `chaosengine-harness doctor --scope user --fix` (or rerun user-scope installer `--scope user`)."
    repair_suffix = (
        f"Run `{cli} .chaos-engine/install.py repair --project . --component {name}`, "
        f"then `{cli} .chaos-engine/install.py doctor --project .`."
    )
    if code == MANAGED_PYTHON_MISSING_CODE or detail == MANAGED_PYTHON_MISSING_DETAIL:
        return managed_python_missing_fix_next()
    if code == "CE_MEMPALACE_UNINITIALIZED":
        return (
            f"Run `{cli} .chaos-engine/install.py repair --project . --component mempalace` "
            f"(initializes the empty sqlite_exact palace), then "
            f"`{cli} .chaos-engine/install.py doctor --project .`."
        )
    if code == HOOKS_PROBE_FAILED_CODE or detail == HOOKS_PROBE_FAILED_DETAIL:
        return (
            f"Run `{cli} .chaos-engine/install.py repair --project . --component hooks`, "
            "reload/trust hooks in the active host, then "
            f"`{cli} .chaos-engine/install.py doctor --project .`."
        )
    if code == "CE_CORE_MISSING" or name == "core":
        if core_present:
            return (
                f"Run `{cli} .chaos-engine/install.py repair --project . --component core`, "
                f"then `{cli} .chaos-engine/install.py doctor --project .`."
            )
        return (
            "Rerun the ChaosEngine install one-liner to restore `.chaos-engine/` "
            "under the existing project (orphaned host receipts are quarantined "
            f"automatically), then `{cli} .chaos-engine/install.py doctor --project .`."
        )
    if code in {"CE_WIPED_RUNTIME", "CE_DEPENDENCY_RECEIPT_MISSING"}:
        if core_present:
            return (
                f"Run `{cli} .chaos-engine/install.py repair --project . --component core` and "
                f"`{cli} .chaos-engine/install.py repair --project . --component hosts` to "
                "quarantine stale host receipt/anchors, restore `.chaos-engine-dependencies.json`, "
                f"and rebind hosts from the current core, then `{cli} .chaos-engine/install.py doctor --project .`."
            )
        return (
            "Rerun the ChaosEngine install one-liner to quarantine stale host "
            "receipt/anchors, restore `.chaos-engine-dependencies.json`, and "
            "rebind hosts from the current core (no manual receipt surgery), then "
            f"`{cli} .chaos-engine/install.py doctor --project .`."
        )
    if code == "CE_HOST_ADAPTER_DRIFT":
        return (
            f"Run `{cli} .chaos-engine/install.py repair --project . --component hosts` "
            "to quarantine the drifted host receipt/anchors and rebind from the "
            "current core (foreign user MCP config is preserved), then "
            f"`{cli} .chaos-engine/install.py doctor --project .`."
        )
    if code == "CE_HOSTS_RECEIPT_MISSING":
        return (
            f"Run `{cli} .chaos-engine/install.py repair --project . --component hosts` "
            "to bind hosts under the kept `.chaos-engine/` core (no manual "
            f"receipt surgery), then `{cli} .chaos-engine/install.py doctor --project .`."
        )
    if name == "mempalace" and status == "migration-required":
        return (
            "Supply a fresh or valid SQLite-exact MemPalace palace "
            "(operator-owned migration; ChaosEngine will not convert legacy "
            "Chroma state). Then rerun doctor."
        )
    if name in {"tools", "memory", "mempalace", "graphify"} and status in {
        "recovery-required",
        "absent",
        "broken",
    }:
        official = item.get("officialCommand")
        if isinstance(official, str) and official.strip():
            return (
                f"Run the official install for `{name}`: `{official.strip()}`, "
                f"or `{cli} .chaos-engine/install.py repair --project . "
                f"--component {name}`, then "
                f"`{cli} .chaos-engine/install.py doctor --project .`."
            )
        return (
            f"Repair the `{name}` dependency/runtime via official install "
            f"(`{cli} .chaos-engine/install.py repair --project . --component {name}`), "
            f"then rerun `{cli} .chaos-engine/install.py doctor --project .`."
        )
    if str(name).startswith("companion-") and status in {"absent", "recovery-required", "broken"}:
        official = item.get("officialCommand")
        if isinstance(official, str) and official.strip():
            return (
                f"Rematerialize companion via official CE vendor publish: "
                f"`{official.strip()}`, then "
                f"`{cli} .chaos-engine/install.py doctor --project .`."
            )
        return (
            "Rematerialize Caveman/Ponytail from chaos-engine/vendor via "
            "hosts.rematerialize_companions (or repair --component plugins), then "
            f"`{cli} .chaos-engine/install.py doctor --project .`."
        )
    if name == "hooks":
        return (
            "Reinstall ChaosEngine hooks, then reload/trust hooks in the active "
            "host (for Grok: `grok inspect --json`, `/hooks-trust` if needed) "
            f"and rerun `{cli} .chaos-engine/install.py doctor --project .`."
        )
    if name == "plugins" or name == "skills" or name == "roles":
        return (
            f"Run `{cli} .chaos-engine/install.py repair --project . "
            f"--component {name}`, restart the client, then rerun "
            f"`{cli} .chaos-engine/install.py doctor --project .`."
        )
    if name == "mcps":
        detail = item.get("detail")
        if isinstance(detail, str) and "git fetch origin" in detail:
            return detail.strip()
        if item.get("code") == "CE_MEMORY_ORIGIN_MAIN_DESYNC" or status == "compatible-legacy":
            return (
                "Primary checkout HEAD is not synchronized with the default branch "
                f"(Memory write gate). Fix-next: {item.get('fixNext') or DESYNC_FIX_NEXT_FALLBACK} — then rerun "
                f"`{cli} .chaos-engine/install.py doctor --project .`. "
                "Required mcps stay installable; memory/memory-mcp writes still hard-fail."
            )
        return (
            f"Run `{cli} .chaos-engine/install.py repair --project . --component mcps` "
            f"to repair MCP launchers (`.mcp.json` / Codex config), then rerun `{cli} .chaos-engine/install.py doctor --project .`."
        )
    if name in {"retrieval-config", "projection-policy", "playbooks"}:
        return (
            f"Run `{cli} .chaos-engine/install.py repair --project . --component {name}` "
            f"to restore missing `{name}` files, then rerun `{cli} .chaos-engine/install.py doctor --project .`."
        )
    if name == "maven-tools-mcp":
        return (
            "For projects the java pack enables, rerun install with "
            "`--with-maven-tools` (see packs/java/pack.md); otherwise optional "
            "absence is fine."
        )
    if status == "migration-required":
        return (
            f"Complete the operator-owned migration for `{name}`, then rerun "
            f"`{cli} .chaos-engine/install.py doctor --project .`."
        )
    if status == "compatible-legacy":
        return (
            f"`{name}` is compatible-legacy: uninstall then reinstall the portable "
            "bootstrap when you are ready to leave the legacy payload."
        )
    return (
        f"Inspect `{name}` (`status={status}`). {repair_suffix}"
    )
def resolve_git_common_dir(project: Path) -> Path | None:
    """Return the git common directory for ``project``, or None when absent."""
    marker = Path(project) / ".git"
    if not marker.exists():
        return None
    if marker.is_file():
        try:
            raw = marker.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None
        for line in raw.splitlines():
            if line.startswith("gitdir:"):
                target = Path(line.split(":", 1)[1].strip())
                target = (marker.parent / target).resolve() if not target.is_absolute() else target.resolve()
                if target.parent.name == "worktrees" and (target.parent.parent / "objects").is_dir():
                    return target.parent.parent
                return target
        return None
    return marker.resolve()
def _git_head_text(common: Path) -> str:
    head = common / "HEAD"
    if not head.is_file():
        return ""
    try:
        return head.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""
def _packed_ref_sha(common: Path, ref: str) -> str | None:
    packed = common / "packed-refs"
    if not packed.is_file():
        return None
    try:
        lines = packed.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    for line in lines:
        if not line or line.startswith("#") or line.startswith("^"):
            continue
        parts = line.split()
        if len(parts) >= 2 and parts[-1] == ref:
            return parts[0]
    return None
def git_head_is_unborn_dir(common: Path) -> bool:
    """True when HEAD is a symbolic ref whose target does not exist yet (valid empty repo)."""
    text = _git_head_text(common)
    if not text.startswith("ref:"):
        return False
    ref = text[4:].strip()
    if not ref:
        return False
    if (common / ref).is_file():
        return False
    return _packed_ref_sha(common, ref) is None
def _git_head_target_sha(common: Path) -> str | None:
    """Resolve HEAD to an object id when the repo is born; None when unborn/unreadable."""
    text = _git_head_text(common)
    if not text:
        return None
    if text.startswith("ref:"):
        ref = text[4:].strip()
        ref_path = common / ref
        if ref_path.is_file():
            try:
                return ref_path.read_text(encoding="utf-8", errors="replace").strip() or None
            except OSError:
                return None
        return _packed_ref_sha(common, ref)
    return text if len(text) >= 7 else None
def _git_object_exists(common: Path, sha: str) -> bool:
    sha = (sha or "").strip()
    if len(sha) < 4:
        return False
    loose = common / "objects" / sha[:2] / sha[2:]
    if loose.is_file():
        return True
    pack_dir = common / "objects" / "pack"
    if not pack_dir.is_dir():
        return False
    return any(pack_dir.glob("*.pack"))
_REMOTE_CONFIG_LINE = re.compile(r"^\s*\[remote\s+\"", re.MULTILINE)
def _git_config_declares_remote(project: Path) -> bool:
    """True when git config text names a remote. Used when ``git remote`` cannot run."""
    candidates: list[Path] = []
    common = resolve_git_common_dir(project)
    if common is not None:
        candidates.append(common / "config")
    candidates.append(Path(project) / ".git" / "config")
    seen: set[Path] = set()
    for path in candidates:
        try:
            key = path.resolve()
        except OSError:
            key = path
        if key in seen:
            continue
        seen.add(key)
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if _REMOTE_CONFIG_LINE.search(text):
            return True
    return False
def _git_has_remote(project: Path) -> bool:
    git = shutil.which("git")
    if git is not None:
        try:
            result = subprocess.run(  # nosec B603
                [git, "remote"],
                cwd=project, capture_output=True, text=True, timeout=15, check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            result = None
        else:
            if result.returncode == 0:
                return bool(result.stdout.strip())
    return _git_config_declares_remote(project)
def _secret_guard_blocked_by_git(project: Path) -> bool:
    """True when secret-guard install would fail because git metadata is broken."""
    common = resolve_git_common_dir(project)
    if common is None:
        return False
    objects = common / "objects"
    refs = common / "refs"
    return not objects.is_dir() or not refs.is_dir()
def is_husk_git(project: Path) -> bool:
    """True for a real husk ``.git``, not a valid empty (unborn HEAD) repository.

    A husk is: missing ``objects/`` or ``refs/`` directories, or a born HEAD whose
    target object is missing. A fresh ``git init`` (unborn HEAD with empty
    objects/refs dirs present) is valid and returns False.
    """
    common = resolve_git_common_dir(project)
    if common is None:
        return False
    objects = common / "objects"
    refs = common / "refs"
    if not objects.is_dir() or not refs.is_dir():
        return True
    if git_head_is_unborn_dir(common):
        return False
    sha = _git_head_target_sha(common)
    if sha is None:
        has_object = any(
            path.is_file()
            for path in objects.rglob("*")
            if path.is_file() and "info" not in path.parts[-2:]
        )
        return not has_object
    return not _git_object_exists(common, sha)
def _husk_recovery_advice(project: Path) -> str:
    if _git_has_remote(project):
        return (
            "git-husk: remote history is configured. Re-clone or fetch into a fresh "
            "clone and copy the working tree across. Do not git init over lost "
            "remote history. See references/box-durability.md."
        )
    return (
        "git-husk: local-only branch. Back up .git, run git init in place, and make "
        "one baseline commit of explicit tracked-safe paths. "
        "See references/box-durability.md."
    )
def git_husk_status(project: Path | None = None) -> tuple[str, ...]:
    """Doctor tip: detect a husk ``.git`` and explain recovery (warn, not hard fail)."""
    root = Path(project) if project is not None else installed_project()
    if root is None:
        return ("pass",)
    try:
        root = Path(root).resolve()
    except OSError:
        return ("pass",)
    if not (root / ".git").exists():
        return ("pass", "(no .git)")
    if not is_husk_git(root):
        return ("pass",)
    level = "fail" if _secret_guard_blocked_by_git(root) else "warn"
    return (level, f"husk .git. {_husk_recovery_advice(root)}")
def _runtime_piece(name: str):
    module_path = runtime_module(checkout_root(), name)
    if not module_path.is_file():
        return None
    spec = importlib.util.spec_from_file_location("ce_doctor_" + name.replace(".", "_"), module_path)
    if spec is None or spec.loader is None:
        return None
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
def _plan_terminal(env: dict) -> str:
    if env.get("CHAOS_ENGINE_PLAN_MUX"):
        return "frozen-pty"
    if env.get("TMUX"):
        return "tmux"
    if env.get("ZELLIJ"):
        return "zellij"
    if env.get("KITTY_WINDOW_ID"):
        return "kitty"
    if env.get("WEZTERM_PANE"):
        return "wezterm"
    if env.get("WT_SESSION"):
        return "wt"
    program = str(env.get("TERM_PROGRAM") or "").casefold()
    if program in {"vscode", "cursor", "antigravity", "jetbrains-jediterm"}:
        return "ide"
    if env.get("DISPLAY") or env.get("WAYLAND_DISPLAY"):
        return "gnome-terminal"
    return "none"
def attach_plan_tracker_doctor(result: dict, project: Path) -> None:
    """Informational sticky-tracker row. Never changes the doctor verdict."""
    if not isinstance(result, dict):
        return
    components = result.get("components")
    if not isinstance(components, dict):
        components = {}
        result["components"] = components
    env = dict(os.environ)
    raw = str(env.get("CHAOS_ENGINE_PLAN_PANE_MODE") or "auto").strip().casefold()
    mode = raw if raw in {"auto", "bottom", "split-only", "window", "off"} else "auto"
    raw_pos = str(env.get("CHAOS_ENGINE_PLAN_PANE_POSITION") or "bottom").strip().casefold()
    pos = raw_pos if raw_pos in {"bottom", "top", "right", "left"} else "bottom"
    sticky = str(env.get("CHAOS_ENGINE_STICKY_CHECKLIST") or "1").strip().casefold()
    enabled = sticky not in {"0", "false", "no", "off"}
    watcher = "idle"
    pane = _runtime_piece("plan_pane.py")
    if pane is not None:
        try:
            live = pane.live_watchers(Path(project)) if hasattr(pane, "live_watchers") else []
            if len(live) == 1:
                watcher = "running pid=%s" % int(live[0]["pid"])
            elif len(live) > 1:
                watcher = "running (%d panes)" % len(live)
        except Exception:
            watcher = "idle"
    components["plan-tracker"] = {
        "status": "healthy",
        "taskImpact": "advisory",
        "detail": "enabled=%s; pane_mode=%s; pane_position=%s; detected_terminal=%s; %s"
        % (str(enabled).lower(), mode, pos, _plan_terminal(env), watcher),
    }
def attach_dual_layer_doctor(result: dict, project: Path) -> None:
    """Informational coexistence row. Calls user_layer.project_skill_wins and flags commit skew."""
    if not isinstance(result, dict):
        return
    components = result.get("components")
    if not isinstance(components, dict):
        components = {}
        result["components"] = components
    detail = "audit unavailable"
    status = "healthy"
    fix_next = None
    layer = _runtime_piece("user_layer.py")
    if layer is not None and hasattr(layer, "project_skill_wins"):
        try:
            skill = layer.project_skill_wins(Path(project))
            receipt_path = layer.data_dir() / "user-receipt.json"
            user_on = receipt_path.is_file()
            project_on = Path(skill).is_file()
            if user_on and project_on:
                detail = "project wins; zero duplicate firing"
                proj_commit = installed_commit_of(Path(project)) or ""
                user_commit = ""
                try:
                    udoc = json.loads(receipt_path.read_text(encoding="utf-8"))
                    user_commit = str((udoc if isinstance(udoc, dict) else {}).get("commit") or "")
                except (OSError, ValueError):
                    user_commit = ""
                if proj_commit and user_commit and proj_commit != user_commit:
                    status = "warn"
                    detail = f"commit skew: project {proj_commit[:12]} vs user {user_commit[:12]}; project wins"
                    fix_next = f"{_doctor_python_cli()} .chaos-engine/install.py upgrade --project ."
            elif project_on:
                detail = "project-only; project wins"
            elif user_on:
                detail = "user-only"
            else:
                detail = "neither layer"
        except Exception:
            detail = "audit unavailable"
    row: dict[str, object] = {
        "status": status,
        "taskImpact": "advisory",
        "detail": detail,
    }
    if fix_next:
        row["fixNext"] = fix_next
    components["dual-layer"] = row
def apply_git_husk_doctor(result: dict[str, object], project: Path) -> None:
    """Attach a git-husk row. WARN by default; recovery-required only if secret guard cannot run."""
    attach_plan_tracker_doctor(result, project)
    attach_dual_layer_doctor(result, project)
    if not is_husk_git(project):
        return
    components = result.get("components")
    if not isinstance(components, dict):
        components = {}
        result["components"] = components
    secret_blocked = _secret_guard_blocked_by_git(project)
    advice = _husk_recovery_advice(project)
    components["git-husk"] = {
        "status": "recovery-required" if secret_blocked else "warn",
        "taskImpact": "required" if secret_blocked else "advisory",
        "detail": (
            "husk .git: missing objects/refs dirs or born HEAD with missing objects "
            "(typical after a box restart that did not preserve git objects). "
            "Valid empty repos (unborn HEAD) are not husks."
        ),
        "fixNext": advice,
    }
    if secret_blocked:
        result["status"] = "recovery-required"
        for name in ("graphify", "mempalace"):
            row = components.get(name)
            if not isinstance(row, dict):
                row = {}
                components[name] = row
            row["status"] = "degraded"
            row["blockedBy"] = "git-husk"
            row["fixNext"] = advice
def format_doctor_host_onboarding(
    clients: dict[str, object] | None = None,
    *,
    targets: tuple[str, ...] | None = None,
    probes: dict[str, dict] | None = None,
) -> str:
    """Load bootstrap host onboarding cards for human doctor output."""
    bootstrap_path = Path(__file__).resolve().with_name("bootstrap.py")
    spec = importlib.util.spec_from_file_location(
        "chaos_engine_bootstrap_onboarding", bootstrap_path
    )
    if spec is None or spec.loader is None:
        return ""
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
    return module.format_host_onboarding_cards(
        detected=module.detect_install_hosts(),
        activated=clients if isinstance(clients, dict) else {},
        targets=targets,
        probes=probes,
    )
def reflection_controller_drift(project: Path) -> str:
    """Doctor view of installed-vs-source hooks/reflection.py.

    Compare the two project copies directly. Do not import the hook module:
    doctor can run before that file sits beside install.py.
    """
    installed = project / ".chaos-engine" / "hooks" / "reflection.py"
    source = project / "chaos-engine" / "hooks" / "reflection.py"
    if not installed.is_file() or not source.is_file():
        return ""
    try:
        left = installed.read_bytes()
        right = source.read_bytes()
    except OSError:
        return ""
    if left == right:
        return ""
    return (
        "Reflection controller drift: `.chaos-engine/hooks/reflection.py` and "
        "`chaos-engine/hooks/reflection.py` differ. Receipts must use the "
        "controller the gate executes."
    )
def _attach_l84_l92_doctor_findings(
    project: Path, target: Path, components: dict[str, object]
) -> None:
    """L84/L92: attach mempalace sqlite/previous findings and VERSION mismatch on core.

    Do not invent a new component key (status capability set is closed). Skip
    sqlite overwrite when mempalace is already migration/recovery classified.
    """
    mempalace = components.get("mempalace")
    if isinstance(mempalace, dict):
        status = str(mempalace.get("status") or "")
        if status in {"healthy", "initialization-required", "degraded", "empty", "absent"}:
            sqlite_miss = _mempalace_sqlite_missing_finding(project)
            if sqlite_miss is not None:
                components["mempalace"] = {**mempalace, **sqlite_miss}
                mempalace = components["mempalace"]
                status = str(mempalace.get("status") or status)
        if status in {"healthy", "initialization-required", "degraded", "empty", "invalid", "absent"}:
            previous_empty = _mempalace_empty_previous_finding(project)
            if previous_empty is not None and isinstance(mempalace, dict):
                if str(mempalace.get("status") or "") != "invalid":
                    components["mempalace"] = {**mempalace, **previous_empty}
                else:
                    components["mempalace"] = {
                        **mempalace,
                        "detail": str(mempalace.get("detail") or "")
                        + "; "
                        + str(previous_empty.get("detail") or ""),
                    }
    version_row = _ce_version_after_upgrade_finding(project, target)
    drift = _core_commit_drift_detail(project, target)
    if drift:
        core = components.get("core")
        if isinstance(core, dict) and str(core.get("status") or "") not in {"invalid", "recovery-required"}:
            if _self_host_checkout(project):
                components["core"] = {
                    **core,
                    "status": "sync-advisory",
                    "taskImpact": "advisory",
                    "detail": drift,
                }
            else:
                components["core"] = {**core, "status": "degraded", "detail": drift}
    if version_row is not None and version_row.get("status") == "invalid":
        core = components.get("core")
        if isinstance(core, dict):
            components["core"] = {
                **core,
                "status": "invalid",
                "detail": version_row["detail"],
                "fixNext": version_row.get("fixNext"),
                "installedVersion": version_row.get("installedVersion"),
                "intendedVersion": version_row.get("intendedVersion"),
            }
    elif version_row is not None and version_row.get("checkoutDrift"):
        core = components.get("core")
        if (
            isinstance(core, dict)
            and str(core.get("status") or "") == "healthy"
            and not core.get("detail")
        ):
            components["core"] = {
                **core,
                "detail": version_row["detail"],
                "installedVersion": version_row.get("installedVersion"),
                "intendedVersion": version_row.get("intendedVersion"),
            }
def _mempalace_sqlite_missing_finding(project: Path) -> dict[str, object] | None:
    """L84: palace directory present without sqlite_exact.sqlite3 is a doctor FAIL."""
    palace = _external_resolved_palace(project)
    if palace is None:
        palace = project / ".chaos-engine-state" / "mempalace"
    if not palace.is_dir():
        return None
    if (palace / "sqlite_exact.sqlite3").is_file():
        return None
    if is_kg_only_palace(palace):
        return None
    return {
        "status": "invalid",
        "detail": "MemPalace palace is missing sqlite_exact.sqlite3 (L84)",
        "fixNext": f"{_doctor_python_cli()} .chaos-engine/install.py repair --project . --component mempalace",
    }
def _mempalace_empty_previous_finding(project: Path) -> dict[str, object] | None:
    """L84: empty mempalace.previous-* dirs left by repair are a doctor FAIL."""
    parent = project / ".chaos-engine-state"
    if not parent.is_dir():
        return None
    empties: list[str] = []
    for child in parent.iterdir():
        if not child.is_dir() or not child.name.startswith("mempalace.previous-"):
            continue
        try:
            if not any(child.iterdir()):
                empties.append(child.name)
        except OSError:
            continue
    if not empties:
        return None
    return {
        "status": "degraded",
        "detail": "Empty mempalace.previous-* left behind: " + ", ".join(empties),
        "fixNext": f"{_doctor_python_cli()} .chaos-engine/install.py repair --project . --component mempalace",
    }
def _source_pin_version(project: Path) -> Path | None:
    """Source VERSION for the overlay pin. A consumer ``project/VERSION`` is not it."""
    repo = project / "chaos-engine" / "VERSION"
    if repo.is_file():
        return repo
    harness = project / "VERSION"
    skill = project / "skills" / "chaos-engine" / "SKILL.md"
    harness_skill = project / "harness" / "skills" / "chaos-engine" / "SKILL.md"
    if harness.is_file() and (skill.is_file() or harness_skill.is_file()) and (project / "install.py").is_file():
        return harness
    return None
def source_intended_version(project: Path) -> str:
    """L92 intended version.

    The source's derived version (override, then a full-history ``derive(HEAD)``)
    wins over its commit-date VERSION (#475). Legacy quarter/calver pins stay static.
    """
    pin = _source_pin_version(project)
    if pin is None:
        return ""
    try:
        static = pin.read_text(encoding="utf-8").strip()
    except OSError:
        return ""
    return source_version(pin.parent) or static
def _pack_version_exception(project: Path, core: str) -> str:
    diffs: list[str] = []
    for root in (project / "chaos-engine" / "packs", project / ".chaos-engine" / "packs"):
        if not root.is_dir():
            continue
        for path in sorted(root.rglob("VERSION")):
            if not path.is_file() or path.is_symlink():
                continue
            try:
                text = path.read_text(encoding="utf-8").strip()
            except OSError:
                continue
            if text != core:
                diffs.append(path.relative_to(project).as_posix())
    return ", ".join(diffs)
def _core_commit_drift_detail(project: Path, overlay: Path) -> str:
    """Name manifest vs receipt commit drift when the source pin VERSION matches.

    Empty when the commits match, or when a ChaosEngine source pin VERSION
    exists and differs from the overlay VERSION. A consumer ``project/VERSION``
    is not the source pin.
    """
    try:
        manifest = json.loads((overlay / "manifest.json").read_text(encoding="utf-8"))
        receipt = json.loads((project / ".chaos-engine-hosts.json").read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError, TypeError):
        return ""
    source = manifest.get("source") if isinstance(manifest, dict) else None
    pinned = source.get("commit") if isinstance(source, dict) else ""
    recorded = receipt.get("coreCommit") if isinstance(receipt, dict) else ""
    if not isinstance(pinned, str) or not isinstance(recorded, str) or not pinned or not recorded:
        return ""
    if pinned == recorded:
        return ""
    installed = _read_installed_version(overlay)
    pin = _source_pin_version(project)
    intended = source_intended_version(project) if pin is not None else ""
    if installed and intended and installed != intended:
        return ""
    return (
        f"coreCommit drift while VERSION matches: manifest source.commit {pinned} "
        f"receipt coreCommit {recorded}"
    )
def _parse_numeric_version_tuple(version: str) -> tuple[int, ...] | None:
    """Parse dot-separated non-negative integer versions like 1.20261126.0."""
    parts = version.strip().split(".")
    if not parts or any(not (part.isascii() and part.isdigit()) for part in parts):
        return None
    return tuple(int(part) for part in parts)
def _version_is_strictly_newer(installed: str, checkout: str) -> bool:
    """True when ``installed`` is strictly greater than ``checkout`` as numeric tuples."""
    left = _parse_numeric_version_tuple(installed)
    right = _parse_numeric_version_tuple(checkout)
    if left is None or right is None:
        return False
    width = max(len(left), len(right))
    return (left + (0,) * (width - len(left))) > (right + (0,) * (width - len(right)))
def _git_checkout_head_if_root(repo: Path) -> str | None:
    """Return 40-hex HEAD sha iff ``repo`` is itself the top-level git work tree."""
    git = shutil.which("git")
    if not git:
        return None
    resolved = repo.resolve()
    try:
        completed = subprocess.run(  # nosec B603
            [git, "-C", str(resolved), "rev-parse", "--show-toplevel", "HEAD"],
            capture_output=True,
            text=True,
            check=False,
            timeout=15,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if completed.returncode != 0:
        return None
    lines = [line.strip() for line in (completed.stdout or "").splitlines() if line.strip()]
    if len(lines) != 2:
        return None
    toplevel, head_sha = lines
    try:
        if Path(toplevel).resolve() != resolved:
            return None
    except OSError:
        return None
    return head_sha if COMMIT_PATTERN.fullmatch(head_sha) else None
def _stale_checkout_version_drift(
    overlay: Path, intended: Path, installed_version: str, checkout_version: str
) -> dict[str, object] | None:
    """Detect when a harness git checkout HEAD lags a newer installed overlay (#241).

    Returns a healthy advisory finding only when:
    - ``intended.parent`` is a git checkout root whose HEAD != manifest source.commit,
    - ``installed_version`` is strictly newer than ``checkout_version``, and
    - if ``manifest_commit`` exists in local git objects, ``git show <commit>:VERSION``
      equals ``installed_version``.
    Otherwise returns None so L92 fails closed.
    """
    try:
        manifest = json.loads((overlay / MANIFEST_NAME).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError, TypeError):
        return None
    source = manifest.get("source") if isinstance(manifest, dict) else None
    manifest_commit = source.get("commit") if isinstance(source, dict) else None
    if not isinstance(manifest_commit, str) or not COMMIT_PATTERN.fullmatch(manifest_commit):
        return None
    repo = intended.parent
    head_sha = _git_checkout_head_if_root(repo)
    if head_sha is None or manifest_commit == head_sha:
        return None
    if not _version_is_strictly_newer(installed_version, checkout_version):
        return None
    git = shutil.which("git")
    if not git:
        return None
    resolved = repo.resolve()
    try:
        shown = subprocess.run(  # nosec B603
            [git, "-C", str(resolved), "show", f"{manifest_commit}:VERSION"],
            capture_output=True,
            text=True,
            check=False,
            timeout=15,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if shown.returncode == 0:
        shown_text = (shown.stdout or "").strip()
        if shown_text and not valid_commit_version(shown_text) and shown_text != "2.0.0":
            if installed_version != shown_text:
                return None
        else:
            expected = commit_version_or_none(resolved, ref=manifest_commit) or shown_text
            if installed_version not in {shown_text, expected}:
                return None
    else:
        try:
            exists = subprocess.run(  # nosec B603
                [git, "-C", str(resolved), "cat-file", "-e", f"{manifest_commit}^{{commit}}"],
                capture_output=True,
                text=True,
                check=False,
                timeout=15,
            )
            anc = subprocess.run(  # nosec B603
                [git, "-C", str(resolved), "merge-base", "--is-ancestor", manifest_commit, head_sha],
                capture_output=True,
                text=True,
                check=False,
                timeout=15,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        if exists.returncode == 0 and anc.returncode == 0:
            return None
    return {
        "status": "healthy",
        "detail": (
            f"installed VERSION {installed_version} matches manifest commit {manifest_commit[:12]} "
            f"while local checkout HEAD {head_sha[:12]} has VERSION {checkout_version}; "
            "fast-forward checkout with `git checkout main && git pull --ff-only`"
        ),
        "installedVersion": installed_version,
        "intendedVersion": checkout_version,
        "checkoutDrift": True,
    }
