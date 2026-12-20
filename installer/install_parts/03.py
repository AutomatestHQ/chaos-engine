from __future__ import annotations


@contextmanager
def staged_candidate_host_controller(
    project: Path,
    source: Path,
    commit: str,
    source_record: dict[str, str] | None,
    distribution: str,
    addons: tuple[str, ...] = (),
):
    """Load preflight hosts only from an ownership-verified candidate stage."""
    source = source.resolve()
    require_disjoint_trees(source, project)
    desired_source = normalize_source_record({"commit": commit, "kind": "local"})
    if source_record is not None:
        desired_source = normalize_source_record(source_record)
        if desired_source.get("commit") != commit or desired_source.get("kind") not in {
            "git",
            "git-digest",
        }:
            raise ValueError("ChaosEngine source record is invalid")
    if (source / MANIFEST_NAME).exists():
        raise ValueError(f"source contains the reserved manifest path: {MANIFEST_NAME}")
    _, policy_digest = load_distribution(source, distribution)
    capabilities, capability_digest = load_capability_policy(source, distribution)
    files = source_files(source, distribution, tuple(addons))
    ownership, payload_files, receipt_files = payload_ownership(source, files)
    with tempfile.TemporaryDirectory(prefix=f"{INSTALL_DIRECTORY}-candidate-", dir=project) as name:
        stage = Path(name)
        copy_owned_payload(stage, source, payload_files, receipt_files, ownership)
        (stage / MANIFEST_NAME).write_text(
            json.dumps(
                {
                    "schemaVersion": SCHEMA_VERSION,
                    "distribution": {"id": distribution, "policySha256": policy_digest},
                    "capabilities": capabilities,
                    "capabilityPolicySha256": capability_digest,
                    "source": desired_source,
                    "files": ownership,
                    "hostToken": secrets.token_hex(32),
                },
                indent=2,
                sort_keys=True,
            ) + "\n",
            encoding="utf-8",
        )
        verify_install(stage)
        yield load_installed_controller(stage, "hosts")


def load_dependency_controller(installed_root: Path):
    return load_installed_controller(installed_root, "dependencies")


def exit2_capability(capability: object, which=shutil.which) -> str:
    """Probe one host's exit-2 fidelity as ``verified``, ``unsupported`` or ``unknown`` (#6408).

    Hosts that honor exit 2 are verified by the kernel contract tests. A thin host
    whose CLI is installed is unsupported (the GAP-EXIT2 warning applies); when the
    CLI is absent, nothing on this machine can run its hooks, so the state is unknown.
    """
    if getattr(capability, "process_exit2_honored", True):
        return "verified"
    cli = str(getattr(capability, "cli", "") or "")
    return "unsupported" if cli and which(cli) else "unknown"


def installed_kernel_status(installed_root: Path) -> dict[str, object]:
    """Report canonical kernel health and declared host coverage."""
    try:
        kernel = load_installed_controller(installed_root / "hooks", "kernel")
        errors = [*kernel.validate_lifecycle(), *kernel.validate_rules(kernel.RULES)]
        hosts = sorted(kernel.HOST_CAPABILITIES)
        # Tripwire for a partial kernel. Cursor, OpenCode, and Antigravity
        # share this matrix with the original five hosts.
        if hosts != [
            "antigravity",
            "claude",
            "codex",
            "copilot",
            "cursor",
            "gemini",
            "grok",
            "opencode",
        ]:
            errors.append("kernel host capability matrix is incomplete")
        return {
            "status": "healthy" if not errors else "recovery-required",
            "schemaVersion": kernel.SCHEMA_VERSION,
            "hosts": hosts,
            "capabilities": {
                host: {
                    "events": list(kernel.HOST_CAPABILITIES[host].supported_events),
                    "strictJsonStdout": getattr(
                        kernel.HOST_CAPABILITIES[host], "strict_json_stdout", True
                    ),
                    "liveGate": getattr(kernel.HOST_CAPABILITIES[host], "live_gate", False),
                    "staticSurfaces": list(
                        getattr(kernel.HOST_CAPABILITIES[host], "static_surfaces", ())
                    ),
                    "hardBlockMechanism": getattr(
                        kernel.HOST_CAPABILITIES[host],
                        "hard_block_mechanism",
                        "decision_json",
                    ),
                    "denyExitCode": int(
                        getattr(kernel.HOST_CAPABILITIES[host], "deny_exit_code", 2)
                    ),
                    "processExit2Honored": bool(
                        getattr(
                            kernel.HOST_CAPABILITIES[host],
                            "process_exit2_honored",
                            True,
                        )
                    ),
                    "blockingGap": str(
                        getattr(kernel.HOST_CAPABILITIES[host], "blocking_gap", "") or ""
                    ),
                    "exit2": exit2_capability(kernel.HOST_CAPABILITIES[host]),
                }
                for host in hosts
            },
            "errors": errors,
        }
    except (OSError, RuntimeError, ValueError) as error:
        return {"status": "recovery-required", "errors": [str(error)]}


def _reporter_transition_to_provision(reporter, *, detail: str | None = None) -> None:
    """Complete Install core (if active) then start Install tools sequentially."""
    if reporter is None:
        return
    in_flight = list(getattr(reporter, "_in_flight", []) or [])
    remaining = tuple(getattr(reporter, "remaining_operations", ()) or ())
    prov_label = (
        "Provision dependencies"
        if "Provision dependencies" in remaining or "Provision dependencies" in in_flight
        else "Install tools"
    )
    if (
        getattr(reporter, "current_operation", None) == "Install core"
        or "Install core" in in_flight
    ):
        next_remaining = tuple(
            item for item in remaining if item not in {"Install core", prov_label}
        )
        if prov_label not in next_remaining:
            next_remaining = tuple(
                item for item in remaining if item != "Install core"
            )
        reporter.complete("Install core", remaining=next_remaining)
        remaining = tuple(getattr(reporter, "remaining_operations", ()) or ())
    if (
        getattr(reporter, "current_operation", None) != prov_label
        and prov_label not in list(getattr(reporter, "_in_flight", []) or [])
        and prov_label not in list(getattr(reporter, "completed_operations", []) or [])
    ):
        prov_remaining = tuple(
            item for item in remaining if item != prov_label
        )
        reporter.start(
            prov_label,
            remaining=prov_remaining,
            detail=detail,
        )


def _safe_command_trace_line(command: list[str] | tuple[str, ...]) -> str:
    """Format argv for traces without leaking secret-looking values."""
    secret = re.compile(
        r"(?i)(token|secret|password|passwd|api[_-]?key|authorization|bearer)\s*[=:]\s*\S+"
    )
    hexish = re.compile(r"^[0-9a-fA-F]{32,}$")
    parts: list[str] = []
    for part in command:
        value = str(part)
        if secret.search(value):
            value = secret.sub(
                lambda match: match.group(0).split("=", 1)[0].split(":", 1)[0] + "=***",
                value,
            )
        elif hexish.fullmatch(value):
            value = "***"
        parts.append(value)
    return " ".join(parts)


def _tracing_dependency_runner(reporter, runner):
    """Wrap a dependency runner so each command is traced at info level."""
    if reporter is None:
        return runner

    def traced(*args, **kwargs):
        command = args[0] if args else kwargs.get("args")
        if isinstance(command, (list, tuple)) and command:
            try:
                reporter.trace(f"run {_safe_command_trace_line(command)}")
            except Exception:
                # Tracing must never fail the dependency command itself.
                pass
        return runner(*args, **kwargs)

    # #6377: dependencies.py swaps the inner subprocess.run for its stall watchdog.
    traced.inner = runner
    traced.rewrap = lambda inner: _tracing_dependency_runner(reporter, inner)
    return traced


RECEIPT_SHIM_HOSTS = ("cursor", "opencode", "antigravity")
GUARD_SURFACE_HOSTS = ("cursor", "opencode", "antigravity")
RECEIPT_SHIM_MARKERS = {
    "cursor": (".cursor",),
    "opencode": (".opencode", "opencode.json", "opencode.jsonc"),
    "antigravity": (".agents/hooks.json",),
}
RECEIPT_SHIM_COMMANDS = {
    "cursor": ("cursor", "cursor-agent"),
    "opencode": ("opencode",),
    "antigravity": ("agy",),
}
RECEIPT_SHIM_TARGETS = {
    "cursor": ".cursor/hooks.json",
    "opencode": ".opencode/plugins/chaos-engine/index.js",
    "antigravity": ".agents/hooks.json",
}


def _resolved_palace(project: Path) -> Path | None:
    """Active palace from source ``stores.resolve_palace``, or None if it cannot be resolved."""
    try:
        palace = load_source_controller("stores").resolve_palace(project)
        return Path(palace).resolve()
    except (OSError, RuntimeError, ValueError, AttributeError, TypeError, ImportError, SyntaxError, KeyError):
        return None


def _external_resolved_palace(project: Path) -> Path | None:
    """Resolved palace directory outside the checkout, even when sqlite is missing."""
    resolved = _resolved_palace(project)
    if resolved is None or not resolved.is_dir():
        return None
    local = Path(project).resolve() / ".chaos-engine-state" / "mempalace"
    try:
        if resolved.resolve() == local.resolve():
            return None
    except OSError:
        return None
    return resolved


def _central_palace_active(project: Path) -> bool:
    """True when a resolved palace outside the checkout already has sqlite_exact.

    A directory with no ``sqlite_exact.sqlite3`` is not active. Install and
    repair must create that file there instead of skipping initialization.
    Documentation pages and the source revision stay beside that palace
    (``palace.parent / mempalace-documentation-pages.json`` and
    ``palace.parent / mempalace-source-revision.json``). ``stores.py`` writes them.
    """
    resolved = _external_resolved_palace(project)
    if resolved is None:
        return False
    return (resolved / "sqlite_exact.sqlite3").is_file()


def _legacy_migration_under_tests() -> bool:
    if os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("PYTEST_XDIST_WORKER"):
        return True
    return _running_under_tests()


def _path_inside(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
    except (OSError, ValueError):
        return False
    return True


def _palace_dirs_for_migration(project: Path) -> list[Path]:
    """Palace directories whose legacy sidecars may move beside the palace.

    Tests never follow a resolved palace that sits outside the project.
    """
    root = project.resolve()
    candidates = [
        root / ".chaos-engine-state" / "mempalace",
        root / ".git" / "chaos-engine" / "mempalace",
    ]
    resolved = _resolved_palace(root)
    if resolved is not None:
        candidates.append(resolved)
    under_test = _legacy_migration_under_tests()
    found: list[Path] = []
    seen: set[str] = set()
    for candidate in candidates:
        # A gitfile makes ``.git/chaos-engine/...`` ENOTDIR. That is not a palace.
        try:
            if is_link_or_reparse(candidate) or not candidate.is_dir():
                continue
        except OSError:
            continue
        if under_test and not _path_inside(candidate, root):
            continue
        key = os.path.normcase(str(candidate.resolve()))
        if key in seen:
            continue
        seen.add(key)
        found.append(candidate)
    return found


def _rewrite_legacy_pointer_text(text: str) -> str:
    """Rewrite retired paths inside ChaosEngine marker blocks only."""
    pieces: list[str] = []
    cursor = 0
    while True:
        begin = text.find(LEGACY_POINTER_START, cursor)
        if begin < 0:
            pieces.append(text[cursor:])
            break
        pieces.append(text[cursor:begin])
        finish = text.find(LEGACY_POINTER_END, begin + len(LEGACY_POINTER_START))
        if finish < 0:
            pieces.append(text[begin:])
            break
        block_end = finish + len(LEGACY_POINTER_END)
        block = text[begin:block_end]
        for pattern, replacement in _LEGACY_POINTER_REPLACEMENTS:
            block = pattern.sub(replacement, block)
        pieces.append(block)
        cursor = block_end
    return "".join(pieces)


def _prune_orphaned_quarantine(state: Path) -> dict[str, object]:
    """Keep the newest receipt and the newest active anchor. Leave other files."""
    removed_receipts: list[str] = []
    removed_anchors: list[str] = []
    kept_receipt = None
    kept_anchor = None
    if not state.is_dir() or is_link_or_reparse(state):
        return {
            "receiptsRemoved": removed_receipts,
            "receiptKept": kept_receipt,
            "anchorsRemoved": removed_anchors,
            "anchorKept": kept_anchor,
        }
    receipts: list[Path] = []
    anchors: list[Path] = []
    for path in state.iterdir():
        if not (path.is_symlink() or is_link_or_reparse(path) or path.is_file()):
            continue
        name = path.name
        if name == "orphaned-hosts-receipt.json" or (
            name.startswith(LEGACY_STATE_CLEANUP_PREFIXES[0]) and name.endswith(".json")
        ):
            receipts.append(path)
        elif name.startswith(("orphaned-.chaos-engine-hosts.active-", "orphaned-hosts.active-")) or (
            name.startswith(LEGACY_STATE_CLEANUP_PREFIXES[1]) and ".active-" in name
        ):
            anchors.append(path)
    def newest(paths: list[Path]) -> Path | None:
        if not paths:
            return None
        return max(paths, key=lambda item: (item.lstat().st_mtime, item.name))
    keep_receipt = newest(receipts)
    keep_anchor = newest(anchors)
    for path in receipts:
        if keep_receipt is not None and path == keep_receipt:
            kept_receipt = path.name
            continue
        path.unlink()
        removed_receipts.append(path.name)
    for path in anchors:
        if keep_anchor is not None and path == keep_anchor:
            kept_anchor = path.name
            continue
        path.unlink()
        removed_anchors.append(path.name)
    return {
        "receiptsRemoved": removed_receipts,
        "receiptKept": kept_receipt,
        "anchorsRemoved": removed_anchors,
        "anchorKept": kept_anchor,
    }


def _migrate_palace_sidecars(project: Path) -> list[str]:
    """Move in-palace legacy sidecars next to the palace. Never overwrite."""
    moved: list[str] = []
    for palace in _palace_dirs_for_migration(project):
        for legacy_name, sidecar_name in LEGACY_PALACE_SIDECARS:
            legacy = palace / legacy_name
            if is_link_or_reparse(legacy) or legacy.is_symlink() or not legacy.is_file():
                continue
            destination = palace.parent / sidecar_name
            if destination.exists() or is_link_or_reparse(destination):
                legacy.unlink()
                moved.append(f"removed:{palace.name}/{legacy_name}")
                continue
            os.replace(legacy, destination)
            moved.append(f"moved:{palace.name}/{legacy_name}")
    return moved


def _rewrite_legacy_pointers(
    project: Path,
    *,
    skipped_non_utf8: list[str] | None = None,
) -> list[str]:
    rewritten: list[str] = []
    for relative in LEGACY_MANAGED_POINTER_FILES:
        path = project / relative
        if is_link_or_reparse(path) or path.is_symlink() or not path.is_file():
            continue
        raw = path.read_bytes()
        try:
            if b"\x00" in raw:
                nul = raw.index(b"\x00")
                raise UnicodeDecodeError("utf-8", raw, nul, nul + 1, "NUL byte")
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            if skipped_non_utf8 is not None:
                skipped_non_utf8.append(relative)
            continue
        updated = _rewrite_legacy_pointer_text(text)
        if updated == text:
            continue
        path.write_bytes(updated.encode("utf-8"))
        rewritten.append(relative)
    return rewritten


def _real_tree_postorder(root: Path) -> list[Path] | None:
    """Real files and directories under ``root``, children before parents.

    Returns None when any symlink or junction is encountered. Never descends
    into a link, so a swap-to-symlink cannot be walked.
    """
    ordered: list[Path] = []

    def walk(current: Path) -> bool:
        try:
            iterator = os.scandir(current)
        except OSError:
            return False
        with iterator:
            for entry in iterator:
                child = Path(entry.path)
                if entry.is_symlink() or is_link_or_reparse(child):
                    return False
                try:
                    directory = entry.is_dir(follow_symlinks=False)
                except OSError:
                    return False
                if directory and not walk(child):
                    return False
                ordered.append(child)
        return True

    if not walk(root):
        return None
    return ordered


def _entry_is_link(path: Path) -> bool:
    return path.is_symlink() or is_link_or_reparse(path)


def _remove_real_directory(root: Path) -> bool:
    """Remove a real directory bottom-up. Leave it in place if a link appears.

    Each entry is checked again immediately before it is removed. A symlink or
    junction is never unlinked and never descended into.
    """
    ordered = _real_tree_postorder(root)
    if ordered is None:
        return False
    for child in ordered:
        if _entry_is_link(child):
            return False
        try:
            if child.is_dir():
                if _entry_is_link(child):
                    return False
                os.rmdir(child)
            else:
                child.unlink()
        except OSError:
            return False
    if _entry_is_link(root):
        return False
    try:
        os.rmdir(root)
    except OSError:
        return False
    return True


def _remove_legacy_backup(
    path: Path,
    *,
    skipped_nested_links: list[str] | None = None,
) -> bool:
    """Unlink a symlink. Remove a real file or directory only when free of nested links."""
    if not path.exists() and not path.is_symlink() and not is_link_or_reparse(path):
        return False
    if path.is_symlink() or is_link_or_reparse(path):
        path.unlink()
        return True
    if path.is_dir():
        if not _remove_real_directory(path):
            if skipped_nested_links is not None:
                skipped_nested_links.append(path.name)
            return False
        return True
    path.unlink()
    return True


def migrate_legacy_paths(project: Path) -> dict[str, object]:
    """Idempotent upgrade cleanup for retired paths. Never uses a shell.

    Orphan quarantine keeps one newest receipt and one newest active anchor.
    Palace sidecars move beside the palace. Instruction files change only
    inside ``<!-- CHAOSENGINE:START -->`` markers. Stale pre-revamp backups
    go away only after the installed tree verifies.
    """
    project = Path(project)
    skipped_non_utf8: list[str] = []
    summary: dict[str, object] = {
        "orphans": _prune_orphaned_quarantine(project / ".chaos-engine-state"),
        "palaceSidecars": _migrate_palace_sidecars(project),
        "pointersRewritten": _rewrite_legacy_pointers(
            project, skipped_non_utf8=skipped_non_utf8,
        ),
        "pointersSkippedNonUtf8": skipped_non_utf8,
        "backupsRemoved": [],
        "backupsSkippedNestedLink": [],
    }
    if try_verify_install(project / INSTALL_DIRECTORY) is None:
        return summary
    removed: list[str] = []
    skipped_nested: list[str] = []
    for name in (OLD_BACKUP_NAME, UNINSTALL_OLD_BACKUP_NAME):
        path = project / name
        if _remove_legacy_backup(path, skipped_nested_links=skipped_nested):
            removed.append(name)
    summary["backupsRemoved"] = removed
    summary["backupsSkippedNestedLink"] = skipped_nested
    return summary


def initialize_account_project_palace(project: Path, controller, host_controller) -> bool:
    """#6236: create the checkout palace only when no central palace is active.

    Account ``mempalace init`` writes ``stores.resolve_palace``. When that path
    is the checkout palace, the account flow already owns it. When a different
    palace exists, do not create ``.chaos-engine-state/mempalace``. If stores
    cannot resolve, fall back to the account controller.
    """
    local = (project / ".chaos-engine-state/mempalace").resolve()
    if _central_palace_active(project):
        return False
    # A resolver path equal to the checkout palace is not ownership.
    # The account controller owns it only when it says so. Otherwise runtime
    # init still merges owned excludes and creates the empty sqlite.
    resolve = getattr(controller, "mempalace_project_palace", None)
    if callable(resolve):
        try:
            if Path(resolve(project)).resolve() == local:
                return False
        except (OSError, RuntimeError, ValueError, KeyError):
            pass
    host_controller.initialize_mempalace_runtime(project)
    return True


def _prerequisites_module():
    """#7220: host prerequisites helper shipped next to this installer, or None."""
    path = runtime_module(checkout_root(), "prerequisites.py")
    if not path.is_file():
        return None
    spec = importlib.util.spec_from_file_location("ce_prerequisites_installer", path)
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    previous = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    _prev = sys.modules.get(spec.name)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    except Exception:  # noqa: BLE001 - a broken helper never fails the install.
        if _prev is None:
            sys.modules.pop(spec.name, None)
        else:
            sys.modules[spec.name] = _prev
        return None
    except BaseException:
        if _prev is None:
            sys.modules.pop(spec.name, None)
        else:
            sys.modules[spec.name] = _prev
        raise
    finally:
        sys.dont_write_bytecode = previous
    return module


def _attach_prerequisites(args, result: dict[str, object]) -> None:
    """#7220: report or provision host prerequisites after a successful install."""
    if args.skip_tools or getattr(args, "skip_prerequisites", False):
        return
    prerequisites = _prerequisites_module()
    if prerequisites is not None:
        result["prerequisites"] = prerequisites.run(args.project, install_ok=True)


def _consumer_mode_module():
    """#6237: consumer-mode helper shipped next to this installer, or None."""
    path = runtime_module(checkout_root(), "consumer_mode.py")
    if not path.is_file():
        return None
    spec = importlib.util.spec_from_file_location("ce_consumer_mode_installer", path)
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    previous = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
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
    finally:
        sys.dont_write_bytecode = previous
    return module


def _strip_retired_mcp(project: Path) -> None:
    """Upgrade removes an MCP entry a previous install wrote, then drops the list."""
    path = runtime_module(checkout_root(), "mcp_policy.py")
    spec = importlib.util.spec_from_file_location("ce_mcp_policy_upgrade_strip", path)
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
    module.upgrade_strip_retired_mcp(project)


def post_install_housekeeping(project: Path) -> None:
    """#7316: every install, including a store-reuse one that mines nothing,
    prunes excluded/deleted MemPalace drawers and reaps leaked snapshots."""
    with contextlib.suppress(OSError):
        _strip_retired_mcp(project)
    reap_stale_project_setup_snapshots()
    try:
        prune = getattr(load_source_controller("dependencies"), "prune_after_install", None)
    except (ImportError, OSError, RuntimeError, ValueError):
        return
    if prune is not None:
        prune(project)


def report_consumer_tracked_core(project: Path, result: dict) -> list[str]:
    """#7314: a committed core means adopter mode; say so instead of a silent diff."""
    consumer = _consumer_mode_module()
    if consumer is None or not consumer.enabled(project):
        return []
    core = consumer.tracked_core(project)
    if core:
        result.setdefault("consumerMode", {})["trackedCore"] = len(core)
        print(consumer.tracked_core_advice(len(core)), file=sys.stderr)
    return core


def consumer_untouched_files(project: Path) -> list[str]:
    """Tracked host files consumer mode left without ChaosEngine instructions."""
    consumer = _consumer_mode_module()
    if consumer is None or not consumer.enabled(project):
        return []
    hosts = load_source_controller("hosts")
    return sorted(consumer.tracked(project, [*hosts.managed_paths(), ".graphifyignore"]))


def _receipt_shim_module():
    path = source_hooks() / "receipt_shim.py"
    spec = importlib.util.spec_from_file_location("ce_receipt_shim_installer", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"unable to load ChaosEngine receipt shim: {path}")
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


def receipt_shim_hosts(project: Path, *, which=None) -> tuple[str, ...]:
    """Hosts with a project marker or a CLI on PATH that get a receipt shim (#6230)."""
    which = which or shutil.which
    return tuple(
        host
        for host in RECEIPT_SHIM_HOSTS
        if any((project / marker).exists() for marker in RECEIPT_SHIM_MARKERS[host])
        or any(which(command) for command in RECEIPT_SHIM_COMMANDS[host])
    )


def _consumer_tracked_shim_targets(project: Path) -> set[str]:
    """#6330: consumer mode never edits a tracked file, receipt shims included."""
    consumer = _consumer_mode_module()
    if consumer is None or not consumer.enabled(project):
        return set()
    return consumer.tracked(project, RECEIPT_SHIM_TARGETS.values())


def wire_receipt_shims(project: Path, *, which=None) -> dict[str, str]:
    """Write the shared guard on Cursor, OpenCode, and Antigravity.

    A fresh install writes all three. `which` is accepted so callers that
    probe PATH keep a stable signature. Explicit client selection uses
    wire_selected_receipt_shims.
    """
    del which
    module = _receipt_shim_module()
    tracked_targets = _consumer_tracked_shim_targets(project)
    result: dict[str, str] = {}
    for host in GUARD_SURFACE_HOSTS:
        if RECEIPT_SHIM_TARGETS[host] in tracked_targets:
            result[host] = "untouched-tracked"
        else:
            module.install(project, host)
            result[host] = "wired"
    # Shim writers use Path.write_text. On Windows that expands newlines, and a
    # path rewrite after the receipt is sealed is host adapter drift (#192).
    _restore_receipt_owned_shim_files(project)
    return result


def unwire_receipt_shims(project: Path, module=None) -> None:
    """Remove the guard entries install wrote; foreign hooks stay (#6230)."""
    module = module or _receipt_shim_module()
    for host in GUARD_SURFACE_HOSTS:
        module.uninstall(project, host)


COMPLETION_TARGETS_RELATIVE = ".chaos-engine-state/host-completion.json"


def record_completion_targets(project: Path, targets: tuple[str, ...]) -> None:
    path = Path(project) / COMPLETION_TARGETS_RELATIVE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"schemaVersion": 1, "targets": list(targets)}, indent=2) + "\n",
        encoding="utf-8",
    )


def clear_completion_targets(project: Path) -> None:
    path = Path(project) / COMPLETION_TARGETS_RELATIVE
    if is_link_or_reparse(path) or path.is_file():
        path.unlink()


def read_completion_targets(project: Path) -> tuple[str, ...]:
    path = Path(project) / COMPLETION_TARGETS_RELATIVE
    try:
        if is_link_or_reparse(path) or not path.is_file():
            return ()
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return ()
    raw = payload.get("targets") if isinstance(payload, dict) else None
    if not isinstance(raw, list) or not all(isinstance(item, str) for item in raw):
        return ()
    return tuple(raw)


def wire_selected_receipt_shims(project: Path, targets: tuple[str, ...]) -> dict[str, str]:
    """Call the shared-guard surface install for selected cursor, opencode, and antigravity targets.

    grok-bot is not a shim host. receipt_shim.install() writes the OpenCode
    plugin for every host other than cursor and antigravity, so this function
    never calls it for grok-bot.
    """
    selected = tuple(host for host in RECEIPT_SHIM_HOSTS if host in targets)
    module = _receipt_shim_module() if selected else None
    tracked = _consumer_tracked_shim_targets(project) if selected else set()
    result: dict[str, str] = {}
    for host in RECEIPT_SHIM_HOSTS:
        if host not in selected or module is None:
            result[host] = "absent"
        elif RECEIPT_SHIM_TARGETS[host] in tracked:
            result[host] = "untouched-tracked"
        else:
            module.install(project, host)
            result[host] = "wired"
    _restore_receipt_owned_shim_files(project, targets=targets)
    return result


def apply_install_host_completion(
    project: Path, targets: tuple[str, ...] | None
) -> dict[str, str]:
    """Unattended keeps PATH/marker shim wiring. A target set wires only itself, then restores receipt-owned shim files such as .agents/hooks.json."""
    if targets is None:
        clear_completion_targets(project)
        wired = wire_receipt_shims(project)
    else:
        record_completion_targets(project, targets)
        wired = wire_selected_receipt_shims(project, targets)
        if "grok-bot" in targets:
            write_grok_bot_private_skill()
    # Completion unwire removes receipt-owned shim paths such as .agents/hooks.json.
    _restore_receipt_owned_shim_files(project, targets=targets)
    return wired


def _restore_receipt_owned_shim_files(
    project: Path, *, targets: tuple[str, ...] | None = None
) -> None:
    """Completion unwire deletes shim files. Keep receipt after images only for resolved target hosts (#1027)."""
    try:
        hosts = load_source_controller("hosts")
        managed = hosts.managed_paths()
    except (OSError, ValueError, AttributeError, TypeError, ImportError):
        return
    if not isinstance(managed, (tuple, list, set, frozenset)):
        return
    tracked = _consumer_tracked_shim_targets(project)
    if targets is None:
        raw_targets = read_completion_targets(project)
        resolved_targets: tuple[str, ...] | None = raw_targets if raw_targets else None
    else:
        resolved_targets = tuple(targets)
    owned = [
        item
        for host, item in RECEIPT_SHIM_TARGETS.items()
        if item in managed
        and item not in tracked
        and (resolved_targets is None or host in resolved_targets)
    ]
    if not owned:
        return
    try:
        receipt, _raw = hosts.read_receipt(project)
    except (OSError, ValueError):
        return
    if receipt.get("phase") != "installed":
        return
    after = hosts.decode_images(receipt.get("after"), nullable=True)
    for relative in owned:
        wanted = after.get(relative)
        if not isinstance(wanted, bytes):
            continue
        destination = project / relative
        current = hosts.read_file(project, destination)
        if current == wanted:
            continue
        destination.parent.mkdir(parents=True, exist_ok=True)
        hosts.atomic_write(project, destination, wanted, current)


def reconcile_locked_host_completion(
    project: Path, targets: tuple[str, ...] | None
) -> dict[str, str]:
    """install_with_dependencies already wired PATH shims. A selection replaces that."""
    if targets is None:
        clear_completion_targets(project)
        return {}
    unwire_receipt_shims(project)
    wired = apply_install_host_completion(project, targets)
    _restore_receipt_owned_shim_files(project, targets=targets)
    return wired


def with_completion_target_line(body: str, targets: object) -> str:
    """Name selected clients on the human doctor summary without touching its renderer."""
    if not isinstance(targets, (list, tuple)) or not targets:
        return body
    line = "completion targets: " + ", ".join(str(item) for item in targets)
    return body + ("" if body.endswith("\n") else "\n") + line + "\n"


def activate_completion_targets(
    project: Path,
    targets: tuple[str, ...],
    *,
    host_controller,
    which=shutil.which,
    confirmer=None,
) -> dict[str, object]:
    """Claude and Codex marketplace activation when that CLI is on PATH.

    A missing CLI does not fail the install. Grok lean stays on
    should_apply_grok_lean; this function does not merge it.
    """
    native = tuple(host for host in ("codex", "claude") if host in targets and which(host))
    if not native or host_controller is None:
        return {"clients": {}}

    def filtered(name: str, allowed: tuple[str, ...] = native):
        if name not in allowed:
            return None
        return which(name)

    kwargs = {"which": filtered}
    if confirmer is not None:
        kwargs["confirmer"] = confirmer
    result = host_controller.activate_detected_plugins(project, **kwargs)
    return result if isinstance(result, dict) else {"clients": {}}


def install_with_dependencies(  # noqa: MC0001 - owned resources share one compensation boundary.
    project: Path,
    source: Path,
    commit: str,
    provisioner=None,
    source_record: dict[str, str] | None = None,
    distribution: str = DEFAULT_DISTRIBUTION,
    with_maven_tools: bool = False,
    maven_tools_mode: str = "native",
    reporter=None,
    confirmer=None,
    bundle_options: dict[str, bool] | None = None,
    addons: tuple[str, ...] = (),
) -> Path:
    project = project.resolve()
    reject_nested_project(project)
    source = source.absolute()
    reject_link_or_reparse(source)
    source = source.resolve()
    with_maven_tools = with_maven_tools or java_pack_enabled(project)
    bundle = normalize_bundle_options(bundle_options)
    addon_change_only = addons_changed_only(project, source, bundle, addons)
    write_bundle_options(project, bundle)
    consumer = _consumer_mode_module()
    if consumer is not None:
        consumer.record(project)
    source_dependencies = load_dependency_controller(source)
    account_mode = provisioner is None and hasattr(
        source_dependencies, "install_account_dependencies"
    )
    generation_mode = provisioner is None and not account_mode
    with project_lock(project):
        # Finish any in-flight account/host upgrade journal BEFORE quarantine.
        # #5633 upgrade-drift quarantine would otherwise remove the prior host
        # receipt that recover_account_rollback_journal needs to authenticate.
        recover_account_rollback_journal(project)
        # Heal: wiped .chaos-engine and/or rematerialized core with a stale
        # host receipt/anchor + missing dependency receipt must not block
        # curl|bash reinstall (#5606/#5586/#5587). Also #5633 deps+core present
        # with drifted receipt/adapters. Quarantine then rematerialize/rebind.
        quarantine_orphaned_host_receipt(project, reporter=reporter)
        if read_cross_rollback_journal(project) is not None:
            raise ValueError("rollback recovery is required before install")
        current = project / INSTALL_DIRECTORY
        old_commit = None
        old_manifest = None
        host_snapshot = None
        old_specification_sha256 = None
        old_core_sha256 = None
        account_receipt_path = project / ".chaos-engine-dependencies.json"
        account_receipt_before = (
            account_receipt_path.read_bytes()
            if account_mode and account_receipt_path.is_file()
            and not is_link_or_reparse(account_receipt_path) else None
        )
        project_setup_snapshot = None
        project_setup_copy_deferred = False
        project_setup_before: dict[str, tuple[bool, dict[str, str]]] = {}
        project_setup_after: dict[str, dict[str, str]] | None = None
        mempalace_state_before = (False, {})
        rollback_mempalace_state = None
        if current.exists():
            old_manifest = inspect_current_install(current)
            if old_manifest is not None:
                old_commit = str(old_manifest["source"]["commit"])
                with staged_candidate_host_controller(
                    project, source, commit, source_record, distribution, tuple(addons)
                ) as candidate_host_controller:
                    host_receipt_path = project / candidate_host_controller.RECEIPT_NAME
                    if host_receipt_path.exists() or is_link_or_reparse(host_receipt_path):
                        try:
                            keep_edits = os.environ.get("CHAOS_ENGINE_OVERWRITE_EDITS") != "1"
                            try:
                                host_snapshot = candidate_host_controller.preflight(
                                    project, keep_edits=keep_edits
                                )
                            except TypeError:
                                host_snapshot = candidate_host_controller.preflight(project)
                        except ValueError as error:
                            if not _is_healable_host_drift(error):
                                raise ValueError(
                                    "ChaosEngine host adapter drift detected "
                                    "(receipt integrity drift)"
                                ) from error
                            captured = _prior_host_receipt_image(host_receipt_path)
                            quarantine_orphaned_host_receipt(
                                project, reporter=reporter, force=True
                            )
                            host_snapshot = captured
                if generation_mode:
                    try:
                        old_dependencies = load_dependency_controller(current)
                        old_specification = old_dependencies.load_specification(
                            current / "dependencies.json"
                        )
                        old_specification_sha256 = old_dependencies.specification_digest(
                            old_specification
                        )
                        old_core_sha256 = file_sha256(current / MANIFEST_NAME)
                        old_dependencies.active_generation(
                            project,
                            expected_specification_sha256=old_specification_sha256,
                            expected_core_sha256=old_core_sha256,
                        )
                    except (OSError, ValueError):
                        old_specification_sha256 = None
                        old_core_sha256 = None
        if account_mode:
            # #6498: an add-on-only rerun copies Graphify output only if it must provision.
            project_setup_copy_deferred = addon_change_only and old_commit == commit
            project_setup_snapshot, project_setup_before = snapshot_project_setup_outputs(
                project, copy_graphify_output=not project_setup_copy_deferred
            )
            mempalace_state_before = project_setup_output_files(
                project, MEMPALACE_STATE_OUTPUT
            )
        try:
            if reporter is not None:
                reporter.trace(
                    f"rematerialize core commit={commit} distribution={distribution}"
                )
            target = install(
                project,
                source,
                commit,
                _locked=True,
                source_record=source_record,
                distribution=distribution,
                addons=tuple(addons),
            )
        except BaseException:
            if project_setup_snapshot is not None:
                shutil.rmtree(project_setup_snapshot, ignore_errors=True)
            raise
        installed_manifest = verify_install(target)
        # #5635: core and provision are sequential — never leave both "running".
        _reporter_transition_to_provision(
            reporter, detail=f"core={commit[:12]}… ready; provisioning tools"
        )
        core_changed = old_manifest is None or {
            key: value
            for key, value in installed_manifest.items()
            if key not in {"capabilities", "capabilityPolicySha256", "provisioning"}
        } != {
            key: value
            for key, value in old_manifest.items()
            if key not in {"capabilities", "capabilityPolicySha256", "provisioning"}
        }
        host_controller = load_installed_controller(target, "hosts")
        host_receipt = project / host_controller.RECEIPT_NAME
        host_existed = host_receipt.exists() or is_link_or_reparse(host_receipt)
        host_created = False
        runtime = project / ".chaos-engine-runtime"
        runtime_existed = runtime.exists() or is_link_or_reparse(runtime)
        controller = None
        specification = None
        candidate = None
        retired_generation = None
        candidate_published = False
        account_receipt_after = None
        account_rollback_journal = None
        try:
            controller = load_dependency_controller(target)
            specification = controller.load_specification(target / "dependencies.json")
            maven_docker = None
            if with_maven_tools:
                maven_setup = ensure_maven_tools(
                    target, specification, reporter=reporter, confirmer=confirmer,
                    mode=maven_tools_mode,
                )
                if isinstance(maven_setup, dict):
                    maven_docker = (
                        str(maven_setup["command"]), str(maven_setup["image"])
                    )
            dependency_generation = None
            account_commands = None
            if generation_mode:
                specification_sha256 = controller.specification_digest(specification)
                core_sha256 = file_sha256(target / MANIFEST_NAME)
                try:
                    controller.active_generation(
                        project,
                        expected_specification_sha256=specification_sha256,
                        expected_core_sha256=core_sha256,
                    )
                except (OSError, ValueError):
                    callback_options = {}
                    if reporter is not None:
                        callback_options["reporter"] = reporter
                    if confirmer is not None:
                        callback_options["confirmer"] = confirmer
                    candidate = controller.prepare_candidate(
                        project, specification, core_sha256, **callback_options
                    )
                if candidate is not None:
                    dependency_generation = project / getattr(
                        controller,
                        "GENERATIONS_NAME",
                        ".chaos-engine-runtime-generations",
                    ) / candidate["generationId"]
                else:
                    dependency_generation = controller.active_generation(
                        project,
                        expected_specification_sha256=specification_sha256,
                        expected_core_sha256=core_sha256,
                    )[0]
            elif account_mode:
                if old_manifest is not None and old_commit != commit:
                    prior_host_receipt = (
                        host_snapshot.get("raw") if isinstance(host_snapshot, dict) else None
                    )
                    # When hosts were quarantined for upgrade adapter drift (#5633),
                    # host_snapshot is None — skip the account/host pairing journal so
                    # recover cannot treat the rebound receipt as an incomplete upgrade
                    # and roll the core back. Normal upgrades keep host_snapshot.raw.
                    if host_snapshot is not None:
                        account_rollback_journal = write_account_rollback_journal(
                            project,
                            old_commit,
                            commit,
                            prior_host_receipt=(
                                prior_host_receipt
                                if isinstance(prior_host_receipt, bytes) else None
                            ),
                            prior_account_receipt=account_receipt_before,
                            prior_mempalace_state=mempalace_rollback_image(
                                mempalace_state_before, mempalace_state_before
                            ),
                        )
                if reporter is not None:
                    reporter.trace("provision account dependencies (uv/python/node/java/tools)")
                # #6494: an add-on change on the same core reuses the account tools
                # and project stores; doctor still verifies them afterwards.
                account_receipt = (
                    reusable_account_receipt(controller, project, reporter)
                    if addon_change_only and old_commit == commit else None
                )
                if account_receipt is None and project_setup_copy_deferred:
                    shutil.rmtree(project_setup_snapshot, ignore_errors=True)
                    project_setup_snapshot = None
                    project_setup_snapshot, project_setup_before = (
                        snapshot_project_setup_outputs(project)
                    )
                    project_setup_copy_deferred = False
                if account_receipt is None:
                    account_receipt = provision_account_dependencies(
                        project, controller, host_controller, specification,
                        bundle=bundle, reporter=reporter, upgrade=old_manifest is not None,
                        background_mine=background_mine_allowed_for(
                            project, controller, old_manifest, old_commit, commit
                        ),
                    )
                account_receipt_after = (
                    account_receipt_path.read_bytes()
                    if account_receipt_path.is_file() else None
                )
                account_commands = account_receipt.get("commands")
                project_setup_after = project_setup_after_images(project)
                mempalace_state_after = project_setup_output_files(
                    project, MEMPALACE_STATE_OUTPUT
                )
                if old_manifest is not None:
                    rollback_mempalace_state = mempalace_rollback_image(
                        mempalace_state_before, mempalace_state_after
                    )
            host_bind = {
                "core_commit": commit,
                "capability_policy_digest": installed_manifest.get("capabilityPolicySha256"),
                "dependency_runtime": dependency_generation,
                "account_commands": account_commands,
                "maven_docker": maven_docker,
            }
            if account_mode and account_receipt_before is not None:
                host_bind["rollback_account_receipt"] = account_receipt_before
            if rollback_mempalace_state is not None:
                host_bind["rollback_mempalace_state"] = rollback_mempalace_state
            try:
                install_scope = str(os.environ.get("CHAOS_ENGINE_INSTALL_SCOPE") or "project")
                host_bind["install_scope"] = install_scope
                keep_edits = os.environ.get("CHAOS_ENGINE_OVERWRITE_EDITS") != "1"
                install_kwargs = dict(host_bind)
                if host_snapshot is not None:
                    install_kwargs["upgrade_snapshot"] = host_snapshot
                try:
                    host_controller.install(project, **install_kwargs, keep_edits=keep_edits)
                except TypeError:
                    host_controller.install(project, **install_kwargs)
                receipt_path = project / ".chaos-engine-hosts.json"
                if receipt_path.is_file():
                    try:
                        receipt, raw = host_controller.read_receipt(project)
                        if receipt.get("installScope") != install_scope:
                            receipt["installScope"] = install_scope
                            host_controller.write_receipt(project, receipt, raw)
                    except Exception:
                        pass
            except ValueError as error:
                if not _is_healable_host_drift(error):
                    raise
                prior_snapshot = host_snapshot if isinstance(host_snapshot, dict) else None
                if prior_snapshot is None or not isinstance(prior_snapshot.get("raw"), bytes):
                    prior_snapshot = _prior_host_receipt_image(host_receipt)
                quarantine_orphaned_host_receipt(project, reporter=reporter, force=True)
                rebound = dict(host_bind)
                if prior_snapshot is not None:
                    rebound["upgrade_snapshot"] = prior_snapshot
                try:
                    host_controller.install(project, **rebound, keep_edits=keep_edits)
                except TypeError:
                    host_controller.install(project, **rebound)
            if account_rollback_journal is not None:
                recover_account_rollback_journal(project)
                if account_rollback_journal.exists():
                    raise ValueError("account rollback journal was not finalized")
                account_rollback_journal = None
            host_created = not host_existed
            if not account_mode and not generation_mode:
                provisioner(runtime, specification)
            consumer = _consumer_mode_module()
            if consumer is not None and consumer.enabled(project):
                consumer.write_exclude(project, host_controller.managed_paths())
            if (
                not account_mode
                and bundle.get("mempalace", True)
                and not _central_palace_active(project)
            ):
                host_controller.initialize_mempalace_runtime(project)
                try:
                    _load_stores_module()["ensure_mempalace_project_config"](project)
                except (KeyError, OSError, RuntimeError, ValueError, TypeError):
                    pass
            if candidate is not None:
                try:
                    retired_generation = controller.pointer_records(project).get(
                        "previous"
                    )
                except (OSError, ValueError):
                    retired_generation = None
                published_pointer = controller.publish_pointer(
                    project,
                    candidate,
                    expected_specification_sha256=specification_sha256,
                    expected_core_sha256=core_sha256,
                )
                candidate_published = True
                if retired_generation is not None and retired_generation not in (
                    published_pointer["active"],
                    published_pointer.get("previous"),
                ):
                    controller.remove_generation(project, retired_generation)
            if old_commit is not None:
                client_plugins = host_controller.detected_plugin_status(project)
                if any(item.get("plugin") == "stale" for item in client_plugins.values()):
                    host_controller.activate_detected_plugins(project)
        except BaseException as error:
            if isinstance(error, (KeyboardInterrupt, SystemExit)):
                raise
            compensation_errors: list[BaseException] = []
            account_rollback_recovered = False
            if account_rollback_journal is not None:
                try:
                    recover_account_rollback_journal(project)
                    account_rollback_recovered = True
                except BaseException as cleanup_error:
                    compensation_errors.append(cleanup_error)
            restore_generation = None
            if candidate is not None and not candidate_published:
                try:
                    pointer = controller.pointer_records(project)
                    candidate_published = pointer.get("active") == candidate
                except (OSError, ValueError):
                    # Compensation continues from the last authenticated state.
                    pass
            if candidate_published and old_specification_sha256 and old_core_sha256:
                try:
                    restore_generation = controller.validated_previous(
                        project,
                        expected_specification_sha256=old_specification_sha256,
                        expected_core_sha256=old_core_sha256,
                    )
                except BaseException as cleanup_error:
                    compensation_errors.append(cleanup_error)
            can_compensate = not candidate_published or restore_generation is not None
            if candidate is not None and not candidate_published:
                try:
                    controller.remove_generation(project, candidate)
                except BaseException as cleanup_error:
                    compensation_errors.append(cleanup_error)
            if can_compensate and (
                not runtime_existed
                and runtime.exists()
                and controller is not None
                and specification is not None
            ):
                try:
                    controller.remove(runtime, specification)
                except BaseException as cleanup_error:
                    compensation_errors.append(cleanup_error)
            if can_compensate and host_snapshot is not None:
                try:
                    _restore_captured_host_snapshot(project, host_controller, host_snapshot)
                except BaseException as cleanup_error:
                    compensation_errors.append(cleanup_error)
            if (
                can_compensate
                and not account_rollback_recovered
                and account_mode
                and account_receipt_after is not None
            ):
                try:
                    if account_receipt_path.read_bytes() != account_receipt_after:
                        raise ValueError("account dependency receipt changed during compensation")
                    if account_receipt_before is None:
                        account_receipt_path.unlink()
                    else:
                        account_receipt_path.write_bytes(account_receipt_before)
                except BaseException as cleanup_error:
                    compensation_errors.append(cleanup_error)
            elif can_compensate and host_created:
                try:
                    host_controller.uninstall(project)
                except BaseException as cleanup_error:
                    compensation_errors.append(cleanup_error)
            if (
                can_compensate
                and not account_rollback_recovered
                and project_setup_snapshot is not None
                and project_setup_after is not None
            ):
                try:
                    restore_project_setup_outputs(
                        project,
                        project_setup_snapshot,
                        project_setup_before,
                        project_setup_after,
                    )
                except BaseException as cleanup_error:
                    compensation_errors.append(cleanup_error)
            core_marker = project / INSTALL_DIRECTORY / "install.py"
            try:
                core_before = (
                    None
                    if is_link_or_reparse(core_marker) or not core_marker.is_file()
                    else core_marker.read_bytes()
                )
            except OSError:
                core_before = None
            if can_compensate:
                try:
                    backup_path = project / BACKUP_NAME
                    if old_commit is None and try_verify_install(backup_path) is not None:
                        rollback(project, _locked=True)
                    elif old_commit is None and not generation_mode:
                        # Keep portable core after first-install dependency/provision
                        # failure so `.chaos-engine/install.py` remains for doctor/heal
                        # (#5629/#5630, #564). Re-run rematerializes hosts.
                        # Generation mode still uninstalls below.
                        if reporter is not None:
                            reporter.trace(
                                "kept installed core after provision failure for self-heal"
                            )
                    elif old_commit is None:
                        uninstall(project, expected_commit=commit, _locked=True)
                    elif core_changed and backup_path.exists():
                        rollback(project, _locked=True)
                    if restore_generation is not None:
                        controller.publish_pointer(
                            project,
                            restore_generation,
                            expected_specification_sha256=old_specification_sha256,
                            expected_core_sha256=old_core_sha256,
                        )
                except BaseException as cleanup_error:
                    try:
                        core_after = (
                            None
                            if is_link_or_reparse(core_marker) or not core_marker.is_file()
                            else core_marker.read_bytes()
                        )
                    except OSError:
                        core_after = None
                    note_inexact_rollback_compensation(
                        compensation_errors,
                        cleanup_error,
                        reporter,
                        core_unchanged=(
                            core_before is not None and core_before == core_after
                        ),
                    )
            elif old_commit is not None:
                try:
                    prior_host_receipt = (
                        host_snapshot.get("raw") if isinstance(host_snapshot, dict) else None
                    )
                    write_cross_rollback_journal(
                        project,
                        old_commit,
                        commit,
                        prior_host_receipt=(
                            prior_host_receipt if isinstance(prior_host_receipt, bytes) else None
                        ),
                    )
                except BaseException as cleanup_error:
                    compensation_errors.append(cleanup_error)
            if compensation_errors:
                if len(compensation_errors) == 1:
                    raise compensation_errors[0] from error
                details = "; ".join(str(item) for item in compensation_errors)
                raise RuntimeError(f"ChaosEngine compensation failures: {details}") from error
            raise
        finally:
            if project_setup_snapshot is not None:
                shutil.rmtree(project_setup_snapshot, ignore_errors=True)
        sync_repository_overlay_from_source(project, commit)
        wire_receipt_shims(project)
        clear_install_rollback(project)
        if not _running_under_tests():
            refresh_stale_graph(project)
        # Doctor runs before the one-liner's client step, and a cursor-only
        # selection never activates Claude or Codex. Register them here.
        # In-process pytest imports pytest; CI's `python -m pytest tests` does not
        # match the argv guard above. A real install and the proof child do not.
        if "pytest" not in sys.modules:
            host_controller.activate_detected_plugins(project, which=shutil.which)
        migrate_legacy_paths(project)
        init_kg = bool(bundle.get("mempalace", True))
        init_memory = bool(bundle.get("memory", True))
        try:
            _write_kmw_prefs(project, init_kg=init_kg, init_memory=init_memory)
        except (OSError, ValueError, TypeError) as exc:
            sys.stderr.write(f"warning: kmw prefs skipped: {exc}\n")
        try:
            boot_kmw = _load_stores_module().get("ensure_kmw_bootstrap")
            if callable(boot_kmw):
                boot_kmw(project, init_kg=init_kg, init_memory=init_memory)
        except (KeyError, OSError, RuntimeError, ValueError, TypeError, ImportError) as exc:
            sys.stderr.write(f"warning: kmw bootstrap skipped: {exc}\n")
        return target


def _write_kmw_prefs(project: Path, *, init_kg: bool, init_memory: bool) -> None:
    """Persist install-time ``[KMW]`` opt-outs atomically without modifying ``.chaos-engine/``."""
    state_dir = project / ".chaos-engine-state"
    prefs_path = state_dir / "kmw-prefs.json"
    if is_link_or_reparse(state_dir) or is_link_or_reparse(prefs_path):
        raise ValueError("kmw prefs path is a link or reparse point")
    if init_kg and init_memory and not prefs_path.exists():
        return
    if state_dir.exists() and not state_dir.is_dir():
        raise ValueError("kmw prefs state path is not a directory")
    if prefs_path.exists() and not prefs_path.is_file():
        raise ValueError("kmw prefs path is not a regular file")
    state_dir.mkdir(parents=True, exist_ok=True)
    if is_link_or_reparse(state_dir) or is_link_or_reparse(prefs_path):
        raise ValueError("kmw prefs path is a link or reparse point")
    payload = json.dumps({"mempalace": bool(init_kg), "memory": bool(init_memory)}, sort_keys=True) + "\n"
    writer = None
    try:
        writer = _load_stores_module().get("_atomic_write_text")
    except (KeyError, OSError, RuntimeError, ValueError, TypeError, ImportError):
        writer = None
    if callable(writer):
        writer(prefs_path, payload)
        return
    import stat

    existing_mode: int | None = None
    try:
        st = os.lstat(prefs_path)
        if stat.S_ISREG(st.st_mode):
            existing_mode = stat.S_IMODE(st.st_mode) & 0o777
    except FileNotFoundError:
        pass
    mode = 0o644 if existing_mode is None else existing_mode
    tmp = state_dir / f".kmw-prefs.json.{os.getpid()}.{secrets.token_hex(6)}.tmp"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    fd = os.open(tmp, flags, mode)
    try:
        try:
            if existing_mode is not None and hasattr(os, "fchmod"):
                os.fchmod(fd, existing_mode)
            handle = os.fdopen(fd, "w", encoding="utf-8", newline="")
        except BaseException:
            os.close(fd)
            raise
        with handle:
            handle.write(payload)
        os.replace(tmp, prefs_path)
    except BaseException:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        raise


_install_with_dependencies_body = install_with_dependencies


def _lifted_install_with_dependencies(project, *args, **kwargs):
    """Install into the given directory, then run the dependency install."""
    return _install_with_dependencies_body(lift_consumer_project(Path(project)), *args, **kwargs)


install_with_dependencies = _lifted_install_with_dependencies


def default_bundle_options() -> dict[str, bool]:
    """Return bundle enablement. Default-on components are true; opt-in stays false."""
    options = {name: True for name in DEFAULT_BUNDLE_COMPONENTS}
    for name in OPT_IN_BUNDLE_COMPONENTS:
        options[name] = False
    return options


def normalize_bundle_options(
    raw: object | None = None, *, honor_env: bool = True
) -> dict[str, bool]:
    """Merge operator flags onto bundle defaults."""
    del honor_env  # callers still pass it; no env opt-in remains
    options = default_bundle_options()
    if isinstance(raw, dict):
        for name in (*DEFAULT_BUNDLE_COMPONENTS, *OPT_IN_BUNDLE_COMPONENTS):
            if name in raw:
                options[name] = bool(raw[name])
            if raw.get(f"with_{name}"):
                options[name] = True
            if raw.get(f"without_{name}"):
                options[name] = False
    return options


def _bundle_flags_set(args: argparse.Namespace) -> bool:
    """True when a resolved component flag differs from the built-in default."""
    for name in (*DEFAULT_BUNDLE_COMPONENTS, *OPT_IN_BUNDLE_COMPONENTS):
        attr = name.replace("-", "_")
        if getattr(args, f"without_{attr}", False) or getattr(args, f"with_{attr}", False):
            return True
    return False


def bundle_from_install_args(args: argparse.Namespace) -> dict[str, bool]:
    """Resolve install CLI flags. Explicit CLI wins over a stored file."""
    raw: dict[str, object] = {}
    for name in (*DEFAULT_BUNDLE_COMPONENTS, *OPT_IN_BUNDLE_COMPONENTS):
        attr = name.replace("-", "_")
        if getattr(args, f"without_{attr}", False):
            raw[f"without_{name}"] = True
        if getattr(args, f"with_{attr}", False):
            raw[f"with_{name}"] = True
    return normalize_bundle_options(raw, honor_env=True)


def write_bundle_options(project: Path, options: dict[str, bool]) -> Path:
    """Persist operator bundle enablement under `.chaos-engine-state/`."""
    project = project.resolve()
    target = project / BUNDLE_OPTIONS_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schemaVersion": 1,
        "identity": CANONICAL_IDENTITY,
        "defaultOn": list(DEFAULT_BUNDLE_COMPONENTS),
        "optIn": {name: {"defaultOn": False} for name in OPT_IN_BUNDLE_COMPONENTS},
        "enabled": normalize_bundle_options(options, honor_env=False),
    }
    target.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return target


def read_bundle_options(project: Path) -> dict[str, bool]:
    """Load persisted bundle options; missing file means full default-on."""
    path = project.resolve() / BUNDLE_OPTIONS_PATH
    if not path.is_file():
        return default_bundle_options()
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default_bundle_options()
    enabled = document.get("enabled") if isinstance(document, dict) else None
    return normalize_bundle_options(enabled)
