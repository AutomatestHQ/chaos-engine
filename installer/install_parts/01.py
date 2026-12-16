from __future__ import annotations
def verify_install(target: Path) -> dict[str, object]:
    manifest = load_manifest(target)
    payload = installed_payload(target)
    expected = manifest["files"]
    expected_record = ownership_record(expected) if isinstance(expected, dict) else {}
    if isinstance(expected, dict) and payload == expected_record:
        return manifest
    missing_tool = (
        isinstance(expected, dict)
        and "tool.py" in expected
        and "tool.py" not in payload
        and target.name == ".chaos-engine"
    )
    if missing_tool:
        raise ValueError(
            "ChaosEngine ownership drift detected: "
            f"{target} missing .chaos-engine/tool.py"
        )
    offending: list[str] = []
    if isinstance(expected, dict):
        unexpected = sorted(set(payload) - set(expected_record))
        missing = sorted(set(expected_record) - set(payload))
        changed = sorted(
            name for name in (set(payload) & set(expected_record))
            if payload[name] != expected_record[name]
        )
        offending.extend(unexpected)
        offending.extend(changed)
        offending.extend(f"missing:{name}" for name in missing)
    detail = f" ({', '.join(offending[:5])})" if offending else ""
    raise ValueError(f"ChaosEngine ownership drift detected: {target}{detail}")


# Uninstall imports these from the installed tree. hosts.py loads pack_binding
# and the java pack at import. A byte change here must refuse before that import.
_UNINSTALL_IMPORTED = frozenset({
    "runtime/dependencies.py",
    "runtime/hosts.py",
    "manifest.json",
    "runtime/pack_binding.py",
    "packs/java/maven_tools.py",
})


def content_edits_allow_uninstall(project: Path) -> bool:
    """True when drift is not in a controller uninstall would import.

    Controller drift raises. A clean tree returns False so removal still verifies.
    """
    report = verify_payload_report(project)
    drifted = report.get("drifted")
    if not isinstance(drifted, list) or not drifted:
        return False
    if any(name in _UNINSTALL_IMPORTED for name in drifted):
        raise ValueError(
            f"ChaosEngine ownership drift detected: {project / INSTALL_DIRECTORY}"
        )
    return True


def _manifest_for_removal(target: Path, *, allow_content_edits: bool) -> dict[str, object]:
    if not allow_content_edits:
        return verify_install(target)
    manifest = load_manifest(target)
    installed_payload(target)
    return manifest


def _is_link_or_reparse_error(error: BaseException) -> bool:
    return str(error).startswith("path is a link or reparse point:")


def try_verify_install(target: Path) -> dict[str, object] | None:
    try:
        return verify_install(target)
    except ValueError as error:
        if _is_link_or_reparse_error(error):
            raise
        return None


def account_dependency_receipt_missing(project: Path) -> bool:
    """True when the account dependency receipt is absent or unsafe to read."""
    path = project / ".chaos-engine-dependencies.json"
    if is_link_or_reparse(path):
        return True
    return not path.is_file()


def _installed_hosts_receipt_payload(project: Path) -> dict[str, object] | None:
    """Return the installed-phase host receipt payload, else None."""
    receipt = project / ".chaos-engine-hosts.json"
    if not receipt.is_file() or is_link_or_reparse(receipt):
        return None
    try:
        payload = json.loads(receipt.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    if isinstance(payload, dict) and payload.get("phase") == "installed":
        return payload
    return None


def missing_core_with_installed_hosts(project: Path) -> bool:
    """True when host receipt claims installed but the portable core tree is absent."""
    target = project / INSTALL_DIRECTORY
    if target.exists() or is_link_or_reparse(target):
        return False
    return _installed_hosts_receipt_payload(project) is not None


def _iter_host_anchors(project: Path) -> list[tuple[Path, str, bool]]:
    """Return ``(path, token, is_active)`` across root legacy and state-dir anchors."""
    anchors: list[tuple[Path, str, bool]] = []
    if not project.is_dir():
        return anchors
    locations: list[tuple[Path, str, str]] = [
        (project, ".chaos-engine-hosts.active-", ".chaos-engine-hosts.removing-"),
    ]
    state = project / ".chaos-engine-state"
    if state.is_dir() and not is_link_or_reparse(state):
        locations.append((state, "hosts.active-", "hosts.removing-"))
    for base, active_prefix, removing_prefix in locations:
        for path in sorted(base.iterdir()):
            name = path.name
            if name.startswith(active_prefix):
                anchors.append((path, name[len(active_prefix) :], True))
            elif name.startswith(removing_prefix):
                anchors.append((path, name[len(removing_prefix) :], False))
    return anchors


def stale_host_state_after_wiped_runtime(project: Path) -> bool:
    """True for rematerialized core with unbound host anchors (#5587).

    Safe class requires a missing account dependency receipt. coreCommit mismatch
    and live adapter drift with deps present are handled by
    upgrade_host_receipt_drift_needed (#5633), not this wiped-runtime gate.
    Quarantine when an active host anchor token does not match the installed
    core hostToken — the wipe/rematerialize leftover that otherwise collides
    after #5606 receipt-only quarantine.
    """
    if not account_dependency_receipt_missing(project):
        return False
    if missing_core_with_installed_hosts(project):
        return True
    target = project / INSTALL_DIRECTORY
    if not target.exists() or is_link_or_reparse(target):
        return False
    if try_verify_install(target) is None:
        return False
    core_token = peek_host_token(target)
    if core_token is None or not project.is_dir():
        return False
    for _path, token, is_active in _iter_host_anchors(project):
        if not is_active:
            continue
        if re.fullmatch(r"[0-9a-f]{64}", token) is None:
            return True
        if token != core_token:
            return True
    return False


def orphan_host_anchors_without_core(project: Path) -> bool:
    """True when active/removing host anchors exist but `.chaos-engine` is absent (#5630).

    Extends wiped-runtime heal so orphan anchors alone (no phase=installed receipt)
    are quarantined instead of colliding on reinstall. Healthy dependency receipt
    with a matching live core is intentionally out of scope (live upgrade).
    """
    target = project / INSTALL_DIRECTORY
    if target.exists() or is_link_or_reparse(target):
        return False
    return bool(_iter_host_anchors(project))


def _core_tracked_in_git(project: Path) -> bool:
    """True when `.chaos-engine/` has at least one tracked file in Git (#910)."""
    git = shutil.which("git")
    if not git or not project.is_dir():
        return False
    try:
        completed = subprocess.run(  # nosec B603 B607 - fixed git argv, no shell.
            [git, "-C", str(project), "ls-files", "-z", "--", INSTALL_DIRECTORY],
            capture_output=True,
            text=False,
            check=False,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    if completed.returncode != 0:
        return False
    return any(entry for entry in (completed.stdout or b"").split(b"\0") if entry)


def _has_provision_journal(project: Path) -> bool:
    """True when an install or rollback transaction journal is present on disk."""
    for name in (
        JOURNAL_NAME,
        CROSS_ROLLBACK_JOURNAL_NAME,
        ACCOUNT_ROLLBACK_JOURNAL_NAME,
    ):
        path = project / name
        if path.exists() or is_link_or_reparse(path):
            return True
    return False


def _gitignored_paths(project: Path, relatives: tuple[str, ...] | list[str]) -> set[str]:
    """Return subset of ``relatives`` ignored by Git in ``project``."""
    git = shutil.which("git")
    if not git or not relatives or not project.is_dir():
        return set()
    try:
        completed = subprocess.run(  # nosec B603 B607 - fixed git argv, no shell.
            [git, "-C", str(project), "check-ignore", "-z", "--stdin"],
            input="\0".join(relatives).encode("utf-8") + b"\0",
            capture_output=True,
            check=False,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return set()
    if completed.returncode not in {0, 1}:
        return set()
    return {
        entry.decode("utf-8", errors="ignore")
        for entry in (completed.stdout or b"").split(b"\0")
        if entry
    }


def _host_adapter_bytes_match(
    host_controller: object,
    relative: str,
    current_bytes: bytes,
    expected_candidates: list[bytes | None],
) -> bool:
    matcher = getattr(host_controller, "_images_match", None)
    for expected_bytes in expected_candidates:
        if expected_bytes is None:
            continue
        if callable(matcher) and matcher(relative, current_bytes, expected_bytes):
            return True
        if current_bytes == expected_bytes:
            return True
        if relative.endswith(".json"):
            try:
                if json.loads(current_bytes.decode("utf-8")) == json.loads(
                    expected_bytes.decode("utf-8")
                ):
                    return True
            except (UnicodeDecodeError, json.JSONDecodeError):
                pass
    return False


def _committed_host_adapters_intact(
    project: Path, target: Path, manifest: dict[str, object]
) -> bool:
    """True when committed host adapters verify against the installed core (#910)."""
    try:
        host_controller = load_installed_controller(target, "hosts")
        before = host_controller.current_images(project)
        validate_live = getattr(host_controller, "validate_live_persistent_images", None)
        if callable(validate_live):
            validate_live(before)
        core_commit = str((manifest.get("source") or {}).get("commit") or "")  # type: ignore[union-attr]
        version_fn = getattr(host_controller, "plugin_cache_version", None)
        plugin_version = version_fn(core_commit) if callable(version_fn) else "1.0.0"
        name_fn = getattr(host_controller, "project_identity_name", None)
        project_name = name_fn(project) if callable(name_fn) else project.name
        ensure_launch = getattr(host_controller, "ensure_launch_py_after", None)
        desired_plans: list[dict[str, bytes]] = []
        for maven_opt in (False, None):
            plan = host_controller.desired_content(
                before,
                maven_runtime=maven_opt,
                project_name=project_name,
                plugin_version=plugin_version,
                project=project,
            )
            if callable(ensure_launch):
                plan = ensure_launch(plan, project=project, before=before)
            desired_plans.append(plan)
        owned = host_controller.receipt_owned_paths()
        ignored = _gitignored_paths(project, owned)
        for relative in owned:
            if relative in ignored:
                continue
            current_bytes = before.get(relative)
            if current_bytes is None:
                return False
            candidates: list[bytes | None] = [plan.get(relative) for plan in desired_plans]
            if relative in {".mcp.json", ".codex/config.toml", ".gemini/settings.json"}:
                discover_fn = getattr(host_controller, "discover_maven_tools_runtime", None)
                mvn_choices: list[object] = [None, (Path("."), Path("."))]
                if callable(discover_fn):
                    discovered = discover_fn()
                    if discovered is not None:
                        mvn_choices.append(discovered)
                for mvn in mvn_choices:
                    for with_mcp_opt in (False, True):
                        try:
                            if relative == ".mcp.json":
                                candidates.append(
                                    host_controller.json_content(
                                        before[relative], mvn, None, None, None,
                                        relative=".mcp.json", with_mcp=with_mcp_opt, project=project,
                                    )
                                )
                            elif relative == ".codex/config.toml":
                                candidates.append(
                                    host_controller.codex_content(
                                        before[relative], maven_runtime=mvn,
                                        managed_python=None, account_commands=None,
                                        maven_docker=None, with_mcp=with_mcp_opt, project=project,
                                    )
                                )
                            else:
                                gemini_base = host_controller.json_content(
                                    before[relative], mvn, None, None, None,
                                    relative=".gemini/settings.json", with_mcp=with_mcp_opt, project=project,
                                )
                                candidates.append(
                                    host_controller.hook_content(
                                        host_controller.without_chaos_hooks(gemini_base, "Gemini"),
                                        host_controller.gemini_hooks_document(None),
                                        "Gemini",
                                    )
                                )
                        except Exception:
                            pass
            if not _host_adapter_bytes_match(host_controller, relative, current_bytes, candidates):
                return False
        return True
    except (OSError, RuntimeError, ValueError, TypeError, ImportError):
        return False


def fresh_tracked_overlay_without_hosts_receipt(project: Path) -> bool:
    """True for a clean fresh clone of a tracked-overlay repo lacking machine-local receipts (#910)."""
    target = project / INSTALL_DIRECTORY
    if not target.exists() or is_link_or_reparse(target):
        return False
    manifest = try_verify_install(target)
    if manifest is None:
        return False
    receipt = project / ".chaos-engine-hosts.json"
    if receipt.exists() or is_link_or_reparse(receipt):
        return False
    if _has_provision_journal(project):
        return False
    if not _core_tracked_in_git(project):
        return False
    return _committed_host_adapters_intact(project, target, manifest)


def orphan_core_without_hosts_receipt(project: Path) -> bool:
    """True when portable core verifies but hosts receipt is absent (#5636, #910)."""
    target = project / INSTALL_DIRECTORY
    if not target.exists() or is_link_or_reparse(target):
        return False
    if try_verify_install(target) is None:
        return False
    receipt = project / ".chaos-engine-hosts.json"
    if receipt.exists() or is_link_or_reparse(receipt):
        return False
    if fresh_tracked_overlay_without_hosts_receipt(project):
        return False
    return True


def missing_hosts_receipt_recovery_status(project: Path) -> dict[str, object]:
    """Doctor/status payload for keep-core without hosts receipt (#5636, #910)."""
    target = project / INSTALL_DIRECTORY
    commit = "missing-hosts-receipt"
    distribution = "missing-hosts-receipt"
    policy = "0" * 64
    if target.exists() and not is_link_or_reparse(target):
        manifest = try_verify_install(target)
        if manifest is not None:
            commit = str(manifest["source"]["commit"])  # type: ignore[index]
            distribution = str(manifest["distribution"]["id"])  # type: ignore[index]
            policy = str(manifest["distribution"]["policySha256"])  # type: ignore[index]
    tracked_fresh = _core_tracked_in_git(project) and not _has_provision_journal(project)
    cli = _doctor_python_cli()
    if tracked_fresh:
        detail = (
            "`.chaos-engine/` is present but `.chaos-engine-hosts.json` is "
            "missing (fresh checkout without local host receipt); run "
            f"`{cli} .chaos-engine/install.py repair --project . --component hosts` "
            "to bind hosts from the current core"
        )
    else:
        detail = (
            "`.chaos-engine/` is present but `.chaos-engine-hosts.json` is "
            "missing (kept core after a provision failure); rerun the "
            "ChaosEngine install one-liner or "
            f"`{cli} .chaos-engine/install.py repair --project . --component hosts` "
            "to bind hosts from the current core"
        )
    return {
        "status": "recovery-required",
        "commit": commit,
        "distribution": distribution,
        "policySha256": policy,
        "kernel": {"status": "healthy"},
        "hosts": {"status": "recovery-required"},
        "dependencies": {"status": "recovery-required"},
        "components": {
            "hosts": {
                "status": "recovery-required",
                "code": "CE_HOSTS_RECEIPT_MISSING",
                "taskImpact": "required",
                "detail": detail,
            }
        },
    }


def upgrade_host_receipt_drift_needed(project: Path) -> bool:
    """True when deps+core healthy but host receipt/anchors drifted (#5633).

    Covers the post-#5631 dogfood upgrade gap: after git FF/restore of
    receipt-owned host adapters, `.chaos-engine/` + the dependency receipt remain
    while `.chaos-engine-hosts.json` still names an old coreCommit/token (or live
    adapters diverge from receipt `after` images). wiped-runtime heal requires a
    missing dependency receipt, so this gate heals the deps-present case by
    quarantining the stale receipt/anchors so install / `repair --component hosts`
    can rebind from the current core without manual surgery or deleting foreign
    user MCP config.
    """
    if account_dependency_receipt_missing(project):
        return False
    # In-flight account upgrade journals own the prior host receipt; do not
    # quarantine out from under recover_account_rollback_journal.
    if read_account_rollback_journal(project) is not None:
        return False
    target = project / INSTALL_DIRECTORY
    if not target.exists() or is_link_or_reparse(target):
        return False
    manifest = try_verify_install(target)
    if manifest is None:
        return False
    core_commit = str(manifest["source"]["commit"])  # type: ignore[index]
    core_token = peek_host_token(target)
    anchors = _iter_host_anchors(project)
    active_anchors = [(p, tok) for p, tok, is_active in anchors if is_active]
    if project.is_dir() and core_token is not None:
        for _path, token in active_anchors:
            if re.fullmatch(r"[0-9a-f]{64}", token) is None or token != core_token:
                return True
    receipt = _installed_hosts_receipt_payload(project)
    if receipt is None:
        return False
    has_after_images = isinstance(receipt.get("after"), dict)
    if has_after_images and not active_anchors:
        return True
    if receipt.get("coreCommit") != core_commit:
        return True
    try:
        host_controller = load_installed_controller(target, "hosts")
        host_controller.verify(project, core_commit=core_commit)
        preflight = getattr(host_controller, "preflight", None)
        if callable(preflight):
            preflight(project)
    except (OSError, RuntimeError, ValueError) as error:
        message = str(error)
        if error.__cause__ is not None:
            message = f"{message} {error.__cause__}"
        healable_tokens = [
            "host adapter drift",
            "host preflight snapshot is invalid",
            "host receipt does not match the installed core",
            "host receipt is missing or invalid",
            "host anchor collision",
            "MCP server collision",
            "Codex configuration collision",
        ]
        if has_after_images:
            healable_tokens.extend(
                (
                    "host anchor is missing",
                    "host anchor is invalid",
                    "host installation recovery is required",
                )
            )
        return any(token in message for token in healable_tokens)
    return False


def wiped_runtime_recovery_needed(project: Path) -> bool:
    """Unified heal gate for missing-core, rematerialized-core, and upgrade drift."""
    return (
        missing_core_with_installed_hosts(project)
        or stale_host_state_after_wiped_runtime(project)
        or orphan_host_anchors_without_core(project)
        or upgrade_host_receipt_drift_needed(project)
    )


def _quarantine_state_path(state: Path, preferred: str) -> Path:
    destination = state / preferred
    if destination.exists() or is_link_or_reparse(destination):
        stem = Path(preferred).stem
        suffix = Path(preferred).suffix
        destination = state / f"{stem}-{secrets.token_hex(4)}{suffix}"
        if destination.exists() or is_link_or_reparse(destination):
            raise ValueError(
                f"ChaosEngine cannot quarantine orphaned host state: {destination}"
            )
    return destination


def _is_healable_host_drift(error: BaseException) -> bool:
    """True when host preflight/verify drift should quarantine and rebind (#5685/#7463/#692)."""
    texts = [str(error)]
    cause = error.__cause__
    if cause is not None:
        texts.append(str(cause))
    blob = " ".join(texts)
    return any(
        token in blob
        for token in (
            "host adapter drift",
            "host preflight snapshot is invalid",
            "host receipt does not match the installed core",
            "host receipt is missing or invalid",
            "host directory marker drift",
            "host anchor is missing",
            "host anchor collision",
            "host anchor is invalid",
            "host installation recovery is required",
            "MCP server collision",
            "Codex configuration collision",
        )
    )


def quarantine_orphaned_host_receipt(
    project: Path, reporter=None, *, force: bool = False
) -> Path | None:
    """Move orphaned/stale host receipt (+ anchors) aside for safe reinstall.

    Covers (#5606): phase=installed host receipt with wiped `.chaos-engine`.
    Extends (#5586/#5587): rematerialized core with missing dependency receipt and
    stale host receipt/anchor (coreCommit or hostToken drift / verify failure).
    Extends (#5633): deps+core present with drifted receipt/adapters (upgrade
    host-adapter drift); quarantine then rebind preserves foreign user MCP.
    Extends (#5685): force=True after a live preflight drift so rematerialize+
    provision can rebind instead of CE-INSTALL-FAILED.
    Quarantining lets install rematerialize core and rebind hosts without
    undocumented file surgery.
    """
    if not force and not wiped_runtime_recovery_needed(project):
        return None
    receipt = project / ".chaos-engine-hosts.json"
    state = project / ".chaos-engine-state"
    state.mkdir(parents=True, exist_ok=True)
    destination: Path | None = None
    if receipt.exists() or is_link_or_reparse(receipt):
        reject_link_or_reparse(receipt)
        destination = _quarantine_state_path(state, "orphaned-hosts-receipt.json")
        destination.write_bytes(receipt.read_bytes())
        receipt.unlink()
    quarantined_anchors = 0
    for path, token, is_active in _iter_host_anchors(project):
        reject_link_or_reparse(path)
        legacy_name = f".chaos-engine-hosts.{'active' if is_active else 'removing'}-{token}"
        moved = _quarantine_state_path(state, f"orphaned-{legacy_name}")
        moved.write_bytes(path.read_bytes() if path.is_file() else b"")
        if path.is_file():
            path.unlink()
        else:
            remove_repairable_tree(path)
        quarantined_anchors += 1
    if reporter is not None:
        # Receipt already moved; deps+core presence distinguishes #5633 from wiped-runtime.
        if not account_dependency_receipt_missing(project) and (
            project / INSTALL_DIRECTORY
        ).exists():
            detail = "quarantined drifted host receipt (upgrade adapter drift)"
        else:
            detail = "quarantined orphaned host receipt"
        if quarantined_anchors:
            detail += f" and {quarantined_anchors} host anchor(s)"
        detail += "; rematerializing/rebinding from current core"
        reporter.trace(detail)
    return destination


def missing_core_recovery_status(project: Path) -> dict[str, object]:
    del project  # project identity is implied by the caller lock scope
    return {
        "status": "recovery-required",
        "commit": "missing-core",
        "distribution": "missing-core",
        "policySha256": "0" * 64,
        "kernel": {"status": "recovery-required"},
        "hosts": {"status": "recovery-required"},
        "dependencies": {"status": "recovery-required"},
        "components": {
            "core": {
                "status": "recovery-required",
                "code": "CE_CORE_MISSING",
                "detail": (
                    "host receipt is installed but .chaos-engine core is missing; "
                    "rerun the ChaosEngine install one-liner to restore core "
                    "(or uninstall, then install fresh)"
                ),
            }
        },
    }


def wiped_runtime_recovery_status(project: Path) -> dict[str, object]:
    """Doctor/status payload for rematerialized core + stale hosts (#5587)."""
    target = project / INSTALL_DIRECTORY
    commit = "wiped-runtime"
    distribution = "wiped-runtime"
    policy = "0" * 64
    if target.exists() and not is_link_or_reparse(target):
        manifest = try_verify_install(target)
        if manifest is not None:
            commit = str(manifest["source"]["commit"])  # type: ignore[index]
            distribution = str(manifest["distribution"]["id"])  # type: ignore[index]
            policy = str(manifest["distribution"]["policySha256"])  # type: ignore[index]
    return {
        "status": "recovery-required",
        "commit": commit,
        "distribution": distribution,
        "policySha256": policy,
        "kernel": {"status": "recovery-required"},
        "hosts": {"status": "recovery-required"},
        "dependencies": {"status": "recovery-required"},
        "components": {
            "hosts": {
                "status": "recovery-required",
                "code": "CE_WIPED_RUNTIME",
                "taskImpact": "required",
                "detail": (
                    "wiped `.chaos-engine` / missing dependency receipt left a stale "
                    "host receipt or anchor; rerun the ChaosEngine install one-liner "
                    "to quarantine orphaned host state, restore the dependency "
                    "receipt, and rebind hosts from the current core"
                ),
            },
            "tools": {
                "status": "recovery-required",
                "code": "CE_DEPENDENCY_RECEIPT_MISSING",
                "taskImpact": "required",
                "detail": (
                    "`.chaos-engine-dependencies.json` is missing; rerun the "
                    "ChaosEngine install one-liner (or "
                    f"`{_doctor_python_cli()} .chaos-engine/install.py install` from a source "
                    "checkout) to restore the dependency receipt and runtime"
                ),
            },
        },
    }


def upgrade_host_receipt_drift_status(project: Path) -> dict[str, object]:
    """Doctor/status payload for deps+core present + drifted hosts (#5633)."""
    target = project / INSTALL_DIRECTORY
    commit = "host-adapter-drift"
    distribution = "host-adapter-drift"
    policy = "0" * 64
    if target.exists() and not is_link_or_reparse(target):
        manifest = try_verify_install(target)
        if manifest is not None:
            commit = str(manifest["source"]["commit"])  # type: ignore[index]
            distribution = str(manifest["distribution"]["id"])  # type: ignore[index]
            policy = str(manifest["distribution"]["policySha256"])  # type: ignore[index]
    return {
        "status": "recovery-required",
        "commit": commit,
        "distribution": distribution,
        "policySha256": policy,
        "kernel": {"status": "healthy"},
        "hosts": {"status": "recovery-required"},
        "dependencies": {"status": "healthy"},
        "components": {
            "hosts": {
                "status": "recovery-required",
                "code": "CE_HOST_ADAPTER_DRIFT",
                "taskImpact": "required",
                "detail": (
                    "host receipt/anchors drifted from the installed core while "
                    "`.chaos-engine/` and `.chaos-engine-dependencies.json` remain; "
                    "rerun the ChaosEngine install one-liner or "
                    f"`{_doctor_python_cli()} .chaos-engine/install.py repair --project . --component hosts` "
                    "to quarantine the stale receipt and rebind hosts (foreign MCP kept)"
                ),
            }
        },
    }


def inspect_current_install(target: Path) -> dict[str, object] | None:
    reject_link_or_reparse(target)
    if not target.is_dir():
        raise ValueError(f"ChaosEngine install path is not a directory: {target}")
    return try_verify_install(target)


def peek_host_token(target: Path) -> str | None:
    try:
        manifest = load_manifest(target)
    except ValueError:
        return None
    token = manifest.get("hostToken")
    if isinstance(token, str) and re.fullmatch(r"[0-9a-f]{64}", token) is not None:
        return token
    return None


def remove_repairable_tree(path: Path) -> None:
    unseal = globals().get("_set_chaosskills_readonly")
    if callable(unseal):
        unseal(Path(path), readonly=False)
    if path.is_dir():
        shutil.rmtree(path)
    elif path.exists():
        path.unlink()


def project_setup_output_files(project: Path, relative: str) -> tuple[bool, dict[str, str]]:
    """Return one Graphify output tree's exact regular-file digests."""
    root = project / relative
    reject_link_or_reparse(root)
    if not root.exists():
        return False, {}
    if not root.is_dir():
        raise ValueError(f"project setup output is not a directory: {root}")
    files: dict[str, str] = {}
    for child in root.rglob("*"):
        reject_link_or_reparse(child)
        if child.is_file():
            files[child.relative_to(root).as_posix()] = file_sha256(child)
        elif not child.is_dir():
            raise ValueError(f"project setup output is not a file or directory: {child}")
    return True, files


SNAPSHOT_PREFIX = "chaos-engine-project-setup-"
SNAPSHOT_DISK_MARGIN = 512 * 1024 * 1024
LEGACY_SNAPSHOT_STALE_SECONDS = 6 * 3600
_LIVE_SNAPSHOTS: set[Path] = set()


def _pid_alive(pid: int) -> bool:
    """Probe a pid safely across POSIX and Windows (no NT snapshot leak)."""
    try:
        from runtime.proc_utils import pid_alive
    except ImportError:
        runtime_dir = Path(__file__).resolve().parents[1] / "harness" / "runtime"
        if not runtime_dir.is_dir():
            runtime_dir = Path(__file__).resolve().parents[1] / "runtime"
        if str(runtime_dir) not in sys.path:
            sys.path.insert(0, str(runtime_dir))
        from proc_utils import pid_alive

    return pid_alive(pid)


def _snapshot_owner(name: str) -> int | None:
    """Owner pid encoded in a snapshot dir name, None for the legacy unnamed form."""
    head = name[len(SNAPSHOT_PREFIX):].split("-", 1)[0]
    return int(head) if head.isdigit() and "-" in name[len(SNAPSHOT_PREFIX):] else None


def snapshot_scan_roots() -> list[Path]:
    """TMPDIR plus the system temp dirs: a run under another TMPDIR leaks there (#7316)."""
    roots: list[Path] = []
    system = [] if os.name == "nt" else [Path("/", "tmp"), Path("/", "var", "tmp")]
    for candidate in (tempfile.gettempdir(), os.environ.get("TMPDIR"), *system):
        if not candidate:
            continue
        with contextlib.suppress(OSError):
            path = Path(candidate).resolve()
            if path.is_dir() and path not in roots:
                roots.append(path)
    return roots


def _stale_snapshot(entry: Path) -> bool:
    if not entry.name.startswith(SNAPSHOT_PREFIX) or entry.is_symlink() or not entry.is_dir():
        return False
    owner = _snapshot_owner(entry.name)
    if owner is not None:
        return owner != os.getpid() and not _pid_alive(owner)
    return time.time() - entry.stat().st_mtime >= LEGACY_SNAPSHOT_STALE_SECONDS


def reap_stale_project_setup_snapshots(root: Path | None = None, *, verbose: bool | None = None) -> list[Path]:
    """Remove snapshots a killed install left behind (#7314): owner pid dead.

    Legacy snapshots without an owner pid are reaped only after six hours.
    Without ``root`` every ``snapshot_scan_roots`` directory is scanned.
    """
    reaped: list[Path] = []
    for base in ([Path(root)] if root else snapshot_scan_roots()):
        with contextlib.suppress(OSError):
            for entry in base.iterdir():
                with contextlib.suppress(OSError):
                    if _stale_snapshot(entry):
                        shutil.rmtree(entry, ignore_errors=True)
                        reaped.append(entry)
    is_verbose = verbose if verbose is not None else (os.environ.get("CHAOS_ENGINE_VERBOSE") == "1")
    if reaped and is_verbose:
        print(f"chaos-engine: removed {len(reaped)} stale install snapshot(s) from killed runs: "
              + ", ".join(str(item) for item in reaped), file=sys.stderr)
    return reaped


def _tree_bytes(path: Path) -> int:
    total = 0
    for current, _dirs, files in os.walk(path):
        for name in files:
            with contextlib.suppress(OSError):
                total += os.lstat(os.path.join(current, name)).st_size
    return total


def require_snapshot_disk_space(project: Path, *, free: int | None = None) -> None:
    """Refuse before copying when the temp volume cannot hold the snapshot (#7314)."""
    need = sum(_tree_bytes(project / relative) for relative in PROJECT_SETUP_OUTPUTS
               if (project / relative).is_dir())
    base = tempfile.gettempdir()
    available = shutil.disk_usage(base).free if free is None else free
    margin = max(SNAPSHOT_DISK_MARGIN, need // 10)
    if available < need + margin:
        mib = 1024 * 1024
        raise ValueError(
            f"not enough free disk space for the install snapshot: need {(need + margin) // mib} MiB "
            f"({need // mib} MiB snapshot + {margin // mib} MiB margin), {available // mib} MiB free "
            f"in {base}; free space or point TMPDIR at a larger volume, then rerun"
        )


def _cleanup_live_snapshots() -> None:
    """Exit trap: never leave a snapshot behind on exit, SIGTERM or SIGHUP."""
    for snapshot in list(_LIVE_SNAPSHOTS):
        shutil.rmtree(snapshot, ignore_errors=True)
        _LIVE_SNAPSHOTS.discard(snapshot)


def _exit_on_signal(signum, _frame) -> None:
    raise SystemExit(128 + signum)


def install_snapshot_trap() -> None:
    """Register the exit trap and ensure SIGTERM/SIGHUP always clean live snapshots."""
    atexit.register(_cleanup_live_snapshots)
    shared = sys.__dict__.setdefault("_ce_live_signal_cleanups", [])
    if _cleanup_live_snapshots not in shared:
        shared.append(_cleanup_live_snapshots)
    register_cleanup = globals().get("register_live_signal_cleanup")
    if callable(register_cleanup):
        register_cleanup(_cleanup_live_snapshots)
    for name in ("SIGTERM", "SIGHUP"):
        number = getattr(signal, name, None)
        if number is not None and signal.getsignal(number) in (signal.SIG_DFL, None):
            with contextlib.suppress(ValueError, OSError):
                signal.signal(number, _exit_on_signal)


def snapshot_project_setup_outputs(
    project: Path,
    *,
    copy_graphify_output: bool = True,
) -> tuple[Path, dict[str, tuple[bool, dict[str, str]]]]:
    """Keep Graphify preimages until host setup commits under the project lock.

    ``copy_graphify_output=False`` records only digests for ``graphify-out`` (#6498):
    an add-on-only rerun reuses the account stores, and only provisioning or a
    store refresh writes that tree, so copying hundreds of MB is waste.
    """
    install_snapshot_trap()
    reap_stale_project_setup_snapshots()
    if copy_graphify_output:
        require_snapshot_disk_space(project)
    snapshot = Path(tempfile.mkdtemp(prefix=f"{SNAPSHOT_PREFIX}{os.getpid()}-"))
    _LIVE_SNAPSHOTS.add(snapshot)
    before: dict[str, tuple[bool, dict[str, str]]] = {}
    try:
        for relative in PROJECT_SETUP_OUTPUTS:
            original = project / relative
            exists, files = project_setup_output_files(project, relative)
            before[relative] = (exists, files)
            if not exists or (relative == "graphify-out" and not copy_graphify_output):
                continue
            saved = snapshot / relative
            saved.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(original, saved)
    except BaseException:
        shutil.rmtree(snapshot, ignore_errors=True)
        raise
    return snapshot, before


def project_setup_after_images(project: Path) -> dict[str, dict[str, str]]:
    """Capture exact setup-owned Graphify files just before host publication."""
    return {
        relative: project_setup_output_files(project, relative)[1]
        for relative in PROJECT_SETUP_OUTPUTS
    }


def mempalace_rollback_image(
    before: tuple[bool, dict[str, str]], after: tuple[bool, dict[str, str]]
) -> dict[str, object]:
    """Record exact per-file state so rollback preserves the immutable base."""
    return {
        "before": {"exists": before[0], "files": dict(before[1])},
        "after": {"exists": after[0], "files": dict(after[1])},
    }


def _mempalace_state_relative(relative: str = "") -> str:
    path = PurePosixPath(MEMPALACE_STATE_OUTPUT)
    if relative:
        child = PurePosixPath(relative)
        if child.is_absolute() or any(part in {"", ".", ".."} for part in child.parts):
            raise ValueError("account rollback has invalid MemPalace state image")
        path = path / child
    return path.as_posix()


def _mempalace_changed_error(
    mismatches: list[dict[str, str | None]],
) -> ValueError:
    capability = legacy_capability_policy()["mempalace"]
    evidence = [
        {
            "path": item["path"],
            "expectedDigest": item.get("expectedDigest"),
            "actualDigest": item.get("actualDigest"),
            "owner": capability["owner"],
            "action": "blocked",
        }
        for item in mismatches
    ]
    payload = evidence[0] if len(evidence) == 1 else {
        "path": _mempalace_state_relative(),
        "expectedDigest": None,
        "actualDigest": None,
        "owner": capability["owner"],
        "action": "blocked",
        "files": evidence,
    }
    return ValueError(
        "candidate MemPalace state changed before rollback: "
        + json.dumps(payload, sort_keys=True, separators=(",", ":"))
    )


def _mempalace_file_mismatches(
    expected_files: dict[str, str],
    actual_files: dict[str, str],
) -> list[dict[str, str | None]]:
    mismatches: list[dict[str, str | None]] = []
    for relative in sorted(set(expected_files) | set(actual_files)):
        expected = expected_files.get(relative)
        actual = actual_files.get(relative)
        if expected != actual:
            mismatches.append(
                {
                    "path": _mempalace_state_relative(relative),
                    "expectedDigest": expected,
                    "actualDigest": actual,
                }
            )
    return mismatches


def restore_candidate_mempalace_state(project: Path, image: dict[str, object]) -> None:
    """Restore a base palace by deleting only unchanged candidate-created files."""
    before = image.get("before")
    after = image.get("after")
    if (
        not isinstance(before, dict)
        or not isinstance(after, dict)
        or set(before) != {"exists", "files"}
        or set(after) != {"exists", "files"}
    ):
        raise ValueError("account rollback has invalid MemPalace state image")
    before_exists = before.get("exists")
    after_exists = after.get("exists")
    before_files = before.get("files")
    after_files = after.get("files")
    if (
        not isinstance(before_exists, bool)
        or not isinstance(after_exists, bool)
        or not isinstance(before_files, dict)
        or not isinstance(after_files, dict)
        or any(
            not isinstance(relative, str)
            or not isinstance(digest, str)
            or re.fullmatch(r"[0-9a-f]{64}", digest) is None
            for files in (before_files, after_files)
            for relative, digest in files.items()
        )
    ):
        raise ValueError("account rollback has invalid MemPalace state image")
    palace = project / MEMPALACE_STATE_OUTPUT
    exists, current = project_setup_output_files(project, MEMPALACE_STATE_OUTPUT)
    mismatches = _mempalace_file_mismatches(after_files, current)
    if exists != after_exists:
        mismatches.insert(
            0,
            {
                "path": _mempalace_state_relative(),
                "expectedDigest": None,
                "actualDigest": None,
            },
        )
    if exists:
        recorded_ancestors: set[str] = set()
        for relative in after_files:
            parts = PurePosixPath(relative).parts
            for depth in range(1, len(parts)):
                recorded_ancestors.add(PurePosixPath(*parts[:depth]).as_posix())
        for child in sorted(
            (item for item in palace.rglob("*") if item.is_dir()),
            key=lambda item: item.relative_to(palace).as_posix(),
        ):
            relative = child.relative_to(palace).as_posix()
            if relative not in recorded_ancestors:
                mismatches.append(
                    {
                        "path": _mempalace_state_relative(relative),
                        "expectedDigest": None,
                        "actualDigest": None,
                    }
                )
    if mismatches:
        raise _mempalace_changed_error(mismatches)
    before_mismatches = [
        {
            "path": _mempalace_state_relative(relative),
            "expectedDigest": digest,
            "actualDigest": after_files.get(relative),
        }
        for relative, digest in sorted(before_files.items())
        if after_files.get(relative) != digest
    ]
    if before_mismatches:
        raise _mempalace_changed_error(before_mismatches)
    for relative in set(after_files) - set(before_files):
        (palace / relative).unlink()
    if not before_exists and after_exists:
        for directory in sorted(
            (item for item in palace.rglob("*") if item.is_dir()),
            key=lambda item: len(item.parts),
            reverse=True,
        ):
            if not any(directory.iterdir()):
                directory.rmdir()
        palace.rmdir()
        state_root = palace.parent
        if state_root.exists() and not any(state_root.iterdir()):
            state_root.rmdir()
    restored_exists, restored_files = project_setup_output_files(
        project, MEMPALACE_STATE_OUTPUT
    )
    restored_mismatches = _mempalace_file_mismatches(before_files, restored_files)
    if restored_exists != before_exists:
        restored_mismatches.insert(
            0,
            {
                "path": _mempalace_state_relative(),
                "expectedDigest": None,
                "actualDigest": None,
            },
        )
    if restored_mismatches:
        raise _mempalace_changed_error(restored_mismatches)


def restore_project_setup_outputs(
    project: Path,
    snapshot: Path,
    before: dict[str, tuple[bool, dict[str, str]]],
    after: dict[str, dict[str, str]],
) -> None:
    """Undo only unchanged transaction output files; foreign residue always wins."""
    for relative in PROJECT_SETUP_OUTPUTS:
        prior_exists, prior_files = before[relative]
        published_files = after[relative]
        _current_exists, current_files = project_setup_output_files(project, relative)
        root = project / relative
        for child, published_digest in published_files.items():
            path = root / child
            current_digest = current_files.get(child)
            prior_digest = prior_files.get(child)
            if prior_digest is None:
                if current_digest == published_digest:
                    path.unlink()
                continue
            if current_digest == published_digest and prior_digest != published_digest:
                saved = snapshot / relative / child
                if not saved.is_file():
                    # #6498: digest-only preimage; keep the newer file, never crash rollback.
                    continue
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(saved.read_bytes())
        if not prior_exists and root.exists() and root.is_dir():
            for directory in sorted(
                (item for item in root.rglob("*") if item.is_dir()),
                key=lambda item: len(item.parts), reverse=True,
            ):
                if not any(directory.iterdir()):
                    directory.rmdir()
            if not any(root.iterdir()):
                root.rmdir()


_LOCK_BUSY_FIX_NEXT = (
    "wait for the listed PID(s) to finish; "
    "do not run install one-liner in parallel with doctor/install/repair; "
    "do not delete `.chaos-engine.lock`"
)
_LOCK_CMDLINE_MAX = 120


def format_lock_holder_detail(holders):
    """Format lock holder tuples for busy-lock errors.

    Each holder is ``(pid, cmdline, elapsed_or_none)``. Empty input yields "".
    """
    parts = []
    for pid, cmdline, elapsed in holders:
        piece = f"pid={pid}"
        text = (cmdline or "").strip()
        if text:
            if len(text) > _LOCK_CMDLINE_MAX:
                text = text[: _LOCK_CMDLINE_MAX - 3] + "..."
            piece += f" cmdline={text}"
        if elapsed:
            piece += f" elapsed={elapsed}"
        parts.append(piece)
    if not parts:
        return ""
    return "holder(s): " + "; ".join(parts)


def _pid_cmdline(pid: int) -> str:
    try:
        raw = Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return ""
    return raw.replace(b"\x00", b" ").decode("utf-8", "replace").strip()


def _pid_elapsed(pid: int):
    try:
        ticks = os.sysconf(os.SYS_SC_CLK_TCK)
        stat_text = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace")
        fields = stat_text[stat_text.rfind(")") + 2 :].split()
        starttime = int(fields[19])
        uptime = float(Path("/proc/uptime").read_text(encoding="utf-8").split()[0])
        elapsed = max(0.0, uptime - (starttime / float(ticks)))
    except (OSError, ValueError, IndexError, AttributeError, TypeError):
        return None
    if elapsed < 60:
        return f"{int(elapsed)}s"
    if elapsed < 3600:
        return f"{int(elapsed // 60)}m"
    return f"{elapsed / 3600:.1f}h"


def _pid_has_open_path(pid: int, lock_path: Path, fd_paths_by_pid=None) -> bool:
    """Whether ``pid`` holds ``lock_path`` open (``/proc/<pid>/fd`` links; test seam)."""
    target = os.path.realpath(lock_path)
    if fd_paths_by_pid is not None:
        return any(os.path.realpath(path) == target for path in fd_paths_by_pid.get(pid, ()))
    try:
        descriptors = list(Path(f"/proc/{pid}/fd").iterdir())
    except OSError:
        return False
    for descriptor in descriptors:
        try:
            if os.path.realpath(os.readlink(descriptor)) == target:
                return True
        except OSError:
            continue
    return False


def linux_flock_holders(lock_path: Path, *, locks_text=None, cmdline_by_pid=None, fd_paths_by_pid=None):
    """Best-effort Linux flock holders for ``lock_path`` via ``/proc/locks``.

    Returns a list of ``(pid, cmdline, elapsed_or_none)``. Empty on race,
    non-Linux, or unreadable ``/proc``. ``locks_text`` / ``cmdline_by_pid``
    are test seams that skip live ``/proc`` reads when provided.
    """
    if locks_text is None and (os.name == "nt" or not Path("/proc/locks").is_file()):
        return []
    try:
        named = os.stat(lock_path, follow_symlinks=False)
    except OSError:
        return []
    # os.major/os.minor are POSIX-only; without them only the open-fd check can match.
    major = os.major(named.st_dev) if hasattr(os, "major") else -1
    minor = os.minor(named.st_dev) if hasattr(os, "minor") else -1
    inode = named.st_ino
    holders = []
    seen = set()
    if locks_text is None:
        try:
            lines = Path("/proc/locks").read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return []
    else:
        lines = str(locks_text).splitlines()
    for line in lines:
        parts = line.split()
        if len(parts) < 6:
            continue
        identity = parts[5]
        if identity.count(":") != 2:
            continue
        maj_s, min_s, ino_s = identity.split(":")
        try:
            if int(ino_s) != inode:
                continue
            pid = int(parts[4])
            same_device = int(maj_s, 16) == major and int(min_s, 16) == minor
        except ValueError:
            continue
        # overlayfs (containers) reports a different st_dev than /proc/locks; confirm by open fd.
        if not same_device and not _pid_has_open_path(pid, lock_path, fd_paths_by_pid):
            continue
        if pid in seen or pid <= 0:
            continue
        seen.add(pid)
        if cmdline_by_pid is not None:
            cmdline = str(cmdline_by_pid.get(pid, ""))
            elapsed = None
        else:
            cmdline = _pid_cmdline(pid)
            elapsed = _pid_elapsed(pid)
        holders.append((pid, cmdline, elapsed))
    return holders


def lock_busy_message(operation: str, lock_path: Path, *, holders=None) -> str:
    """Build the busy-lock RuntimeError text with holder detail and fix-next."""
    if holders is None:
        if os.name == "nt":
            detail = "holder unknown on Windows"
        else:
            detail = format_lock_holder_detail(linux_flock_holders(lock_path))
    else:
        detail = format_lock_holder_detail(holders)
    message = f"another {operation} is already running"
    if detail:
        message = f"{message}; {detail}"
    return f"{message}. fix-next: {_LOCK_BUSY_FIX_NEXT}"


def read_lock_contents(
    stream, magic: bytes, *, lock_path: Path, busy_label: str, wait_budget: float
) -> bytes:
    """Read a lock file, waiting out mandatory locks and a half-written magic.

    Windows byte-range locks are mandatory: while another handle holds the
    lock even reading fails, so that waits for ``wait_budget`` (#6205). Empty
    or partial magic means the creator has not finished its first write, so
    that waits up to ``LOCK_INIT_GRACE_SECONDS`` (#6328). Foreign bytes return
    at once so the caller still reports a collision without delay.
    """
    started = time.monotonic()
    while True:
        stream.seek(0)
        try:
            contents = stream.read()
        except PermissionError as error:
            if time.monotonic() - started >= wait_budget:
                raise RuntimeError(lock_busy_message(busy_label, lock_path)) from error
            time.sleep(PROJECT_LOCK_POLL_SECONDS)
            continue
        initializing = contents != magic and magic.startswith(contents)
        if not initializing or time.monotonic() - started >= LOCK_INIT_GRACE_SECONDS:
            return contents
        time.sleep(LOCK_INIT_POLL_SECONDS)


@contextmanager
def project_lock(project: Path, *, wait_seconds: float | None = None):
    """Exclusive project lock with bounded wait for transient dual-op collisions (#6019).

    ``wait_seconds=0`` keeps the historical non-blocking fail-fast used by tests.
    Default waits up to ``PROJECT_LOCK_WAIT_SECONDS`` with a clear stderr message.
    """
    project = project.resolve()
    lock_path = project / LOCK_NAME
    wait_budget = (
        PROJECT_LOCK_WAIT_SECONDS if wait_seconds is None else max(0.0, float(wait_seconds))
    )
    flags = os.O_RDWR | getattr(os, "O_BINARY", 0)
    created = False
    try:
        descriptor = os.open(lock_path, flags | os.O_CREAT | os.O_EXCL, 0o600)
        created = True
    except FileExistsError:
        reject_link_or_reparse(lock_path)
        descriptor = os.open(lock_path, flags)
    try:
        lock_file = os.fdopen(descriptor, "r+b", closefd=True)
    except BaseException:
        os.close(descriptor)
        raise
    try:
        opened = os.fstat(lock_file.fileno())
        named = os.stat(lock_path, follow_symlinks=False)
        if (opened.st_dev, opened.st_ino) != (named.st_dev, named.st_ino):
            raise ValueError(f"ChaosEngine lock collision: {lock_path}")
        if created:
            lock_file.write(LOCK_MAGIC)
            lock_file.flush()
            os.fsync(lock_file.fileno())
        else:
            lock_contents = read_lock_contents(
                lock_file,
                LOCK_MAGIC,
                lock_path=lock_path,
                busy_label="ChaosEngine operation",
                wait_budget=wait_budget,
            )
            if lock_contents != LOCK_MAGIC:
                raise ValueError(f"ChaosEngine lock collision: {lock_path}")
        lock_file.seek(0)
        deadline = time.monotonic() + wait_budget
        waiting_announced = False
        attempt = 0
        while True:
            try:
                if os.name == "nt":
                    import msvcrt  # pylint: disable=import-outside-toplevel

                    msvcrt.locking(lock_file.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl  # pylint: disable=import-outside-toplevel,import-error

                    fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as error:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    lock_file.close()
                    raise RuntimeError(
                        lock_busy_message("ChaosEngine operation", lock_path)
                    ) from error
                if not waiting_announced:
                    print(
                        "ChaosEngine: waiting for another ChaosEngine operation "
                        f"to finish (up to {wait_budget:g}s)…",
                        file=sys.stderr,
                    )
                    waiting_announced = True
                delay = lock_retry_delay(attempt) if os.name == "nt" else PROJECT_LOCK_POLL_SECONDS
                attempt += 1
                time.sleep(min(delay, remaining))
    except BaseException:
        # OSError from flock is handled in the wait loop; other errors close here.
        if not lock_file.closed:
            lock_file.close()
        raise
    try:
        yield
    finally:
        try:
            lock_file.seek(0)
            if os.name == "nt":
                msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
        finally:
            lock_file.close()


@contextmanager
def dependency_runtime_lock(runtime: Path):
    lock_path = runtime.with_name(f"{runtime.name}.lock")
    flags = os.O_RDWR | getattr(os, "O_BINARY", 0)
    created = False
    try:
        descriptor = os.open(lock_path, flags | os.O_CREAT | os.O_EXCL, 0o600)
        created = True
    except FileExistsError:
        reject_link_or_reparse(lock_path)
        descriptor = os.open(lock_path, flags)
    try:
        stream = os.fdopen(descriptor, "r+b", closefd=True)
    except BaseException:
        os.close(descriptor)
        raise
    try:
        opened = os.fstat(stream.fileno())
        named = os.stat(lock_path, follow_symlinks=False)
        if (opened.st_dev, opened.st_ino) != (named.st_dev, named.st_ino):
            raise ValueError(f"dependency lock collision: {lock_path}")
        if created:
            stream.write(DEPENDENCY_LOCK_MAGIC)
            stream.flush()
            os.fsync(stream.fileno())
        else:
            contents = read_lock_contents(
                stream,
                DEPENDENCY_LOCK_MAGIC,
                lock_path=lock_path,
                busy_label="dependency runtime operation",
                wait_budget=0.0,
            )
            if contents != DEPENDENCY_LOCK_MAGIC:
                raise ValueError(f"dependency lock collision: {lock_path}")
        stream.seek(0)
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as error:
        stream.close()
        raise RuntimeError(
            lock_busy_message("dependency runtime operation", lock_path)
        ) from error
    except BaseException:
        stream.close()
        raise
    try:
        yield
    finally:
        try:
            stream.seek(0)
            if os.name == "nt":
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
        finally:
            stream.close()


def quarantine_stale_journal_scratch(project: Path, temporary: Path) -> Path | None:
    """Move an empty or invalid leftover journal scratch aside, never delete it (#7314).

    Callers hold the project lock, so no live installer owns the scratch; only an
    empty or unparseable file (a killed writer) is stale. A valid journal-shaped
    scratch stays a collision.
    """
    try:
        if temporary.is_symlink() or not temporary.is_file():
            return None
        data = temporary.read_bytes()
    except OSError:
        return None
    if data.strip():
        try:
            json.loads(data)
        except ValueError:
            pass  # unparseable: a killed writer's torn scratch, quarantined below.
        else:
            return None
    stamp = time.strftime("%Y%m%d-%H%M%S")
    target = project / ".chaos-engine-state" / "quarantine" / f"{temporary.name}.{stamp}.{os.getpid()}"
    target.parent.mkdir(parents=True, exist_ok=True)
    os.replace(temporary, target)
    print(f"chaos-engine: quarantined stale transaction journal scratch "
          f"({len(data)} bytes, no live owner) to {target}", file=sys.stderr)
    return target


def write_journal(project: Path, operation: str, commit: str) -> Path:
    journal = project / JOURNAL_NAME
    temporary = journal.with_suffix(journal.suffix + ".tmp")
    reject_link_or_reparse(journal)
    payload = (
        json.dumps({"schemaVersion": 1, "operation": operation, "commit": commit}, sort_keys=True)
        + "\n"
    ).encode()
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    try:
        descriptor = os.open(temporary, flags, 0o600)
    except FileExistsError as error:
        if not quarantine_stale_journal_scratch(project, temporary):
            raise ValueError(f"transaction journal scratch path collision: {temporary}") from error
        descriptor = os.open(temporary, flags, 0o600)
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(payload)
        handle.flush()
        os.fsync(handle.fileno())
        opened = os.fstat(handle.fileno())
        named = os.stat(temporary, follow_symlinks=False)
        if (opened.st_dev, opened.st_ino) != (named.st_dev, named.st_ino):
            raise ValueError(f"transaction journal scratch path collision: {temporary}")
    temporary.replace(journal)
    return journal


def validate_account_rollback_mempalace_state(value: object) -> dict[str, object]:
    """Validate the pre-mutation MemPalace image kept outside host receipts."""
    if not isinstance(value, dict) or set(value) != {"before", "after"}:
        raise ValueError("account rollback journal is invalid")
    normalized: list[dict[str, object]] = []
    for image in (value["before"], value["after"]):
        if not isinstance(image, dict) or set(image) != {"exists", "files"}:
            raise ValueError("account rollback journal is invalid")
        exists = image.get("exists")
        files = image.get("files")
        if type(exists) is not bool or not isinstance(files, dict):
            raise ValueError("account rollback journal is invalid")
        validated_files: dict[str, str] = {}
        for relative, digest in files.items():
            path = PurePosixPath(relative) if isinstance(relative, str) else None
            if (
                path is None
                or path.is_absolute()
                or any(part in {"", ".", ".."} for part in path.parts)
                or path.as_posix() != relative
                or not isinstance(digest, str)
                or re.fullmatch(r"[0-9a-f]{64}", digest) is None
            ):
                raise ValueError("account rollback journal is invalid")
            validated_files[relative] = digest
        normalized.append({"exists": exists, "files": validated_files})
    if normalized[0] != normalized[1]:
        raise ValueError("account rollback journal is invalid")
    return {"before": normalized[0], "after": normalized[1]}


def _account_rollback_journal_body(
    desired_commit: str,
    prior_commit: str,
    prior_host_receipt: bytes | None,
    prior_account_receipt: bytes | None,
    prior_mempalace_state: dict[str, object],
) -> dict[str, object]:
    if (
        COMMIT_PATTERN.fullmatch(desired_commit) is None
        or COMMIT_PATTERN.fullmatch(prior_commit) is None
    ):
        raise ValueError("account rollback journal commits are invalid")
    body: dict[str, object] = {
        "schemaVersion": 1,
        "desiredCommit": desired_commit,
        "priorCommit": prior_commit,
        "priorHostReceipt": (
            base64.b64encode(prior_host_receipt).decode("ascii")
            if prior_host_receipt is not None else None
        ),
        "priorAccountReceipt": (
            base64.b64encode(prior_account_receipt).decode("ascii")
            if prior_account_receipt is not None else None
        ),
        "priorMempalaceState": validate_account_rollback_mempalace_state(
            prior_mempalace_state
        ),
    }
    body["integritySha256"] = hashlib.sha256(
        json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return body


def write_account_rollback_journal(
    project: Path,
    desired_commit: str,
    prior_commit: str,
    *,
    prior_host_receipt: bytes | None,
    prior_account_receipt: bytes | None,
    prior_mempalace_state: dict[str, object],
) -> Path:
    """Durably retain base account data before an account installer can mutate it."""
    transaction = project / ACCOUNT_ROLLBACK_JOURNAL_NAME
    journal = transaction / "journal.json"
    reject_link_or_reparse(transaction)
    if transaction.exists():
        raise ValueError(f"account rollback transaction collision: {transaction}")
    body = _account_rollback_journal_body(
        desired_commit,
        prior_commit,
        prior_host_receipt,
        prior_account_receipt,
        prior_mempalace_state,
    )
    transaction.mkdir(mode=0o700)
    fsync_directory(project)
    descriptor = os.open(
        journal,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0),
        0o600,
    )
    with os.fdopen(descriptor, "wb") as stream:
        stream.write((json.dumps(body, sort_keys=True) + "\n").encode())
        stream.flush()
        os.fsync(stream.fileno())
    fsync_directory(transaction)
    return journal


def fsync_directory(path: Path) -> None:
    """Persist directory-entry changes on POSIX filesystems."""
    if os.name == "nt":
        return
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _decode_account_rollback_journal_bytes(value: object) -> bytes | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("account rollback journal is invalid")
    try:
        decoded = base64.b64decode(value, validate=True)
    except (ValueError, TypeError) as error:
        raise ValueError("account rollback journal is invalid") from error
    if base64.b64encode(decoded).decode("ascii") != value:
        raise ValueError("account rollback journal is invalid")
    return decoded


def read_account_rollback_journal(project: Path) -> dict[str, object] | None:
    transaction = project / ACCOUNT_ROLLBACK_JOURNAL_NAME
    journal = transaction / "journal.json"
    reject_link_or_reparse(transaction)
    if not transaction.exists():
        return None
    if not transaction.is_dir():
        raise ValueError("account rollback transaction is invalid")
    for child in transaction.iterdir():
        reject_link_or_reparse(child)
        if child.name != "journal.json":
            raise ValueError("account rollback transaction contains unknown state")
    try:
        value = json.loads(journal.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError("account rollback journal is invalid") from error
    if not isinstance(value, dict):
        raise ValueError("account rollback journal is invalid")
    integrity = value.get("integritySha256")
    body = {key: item for key, item in value.items() if key != "integritySha256"}
    if (
        set(value) != {
            "schemaVersion", "desiredCommit", "priorCommit", "priorHostReceipt",
            "priorAccountReceipt", "priorMempalaceState", "integritySha256",
        }
        or integrity != hashlib.sha256(
            json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
    ):
        raise ValueError("account rollback journal is invalid")
    expected = _account_rollback_journal_body(
        str(value.get("desiredCommit", "")),
        str(value.get("priorCommit", "")),
        _decode_account_rollback_journal_bytes(value.get("priorHostReceipt")),
        _decode_account_rollback_journal_bytes(value.get("priorAccountReceipt")),
        value.get("priorMempalaceState"),
    )
    if value != expected:
        raise ValueError("account rollback journal is invalid")
    return {
        "desiredCommit": value["desiredCommit"],
        "priorCommit": value["priorCommit"],
        "priorHostReceipt": _decode_account_rollback_journal_bytes(
            value["priorHostReceipt"]
        ),
        "priorAccountReceipt": _decode_account_rollback_journal_bytes(
            value["priorAccountReceipt"]
        ),
        "priorMempalaceState": value["priorMempalaceState"],
    }


def remove_account_rollback_journal(project: Path) -> None:
    transaction = project / ACCOUNT_ROLLBACK_JOURNAL_NAME
    journal = transaction / "journal.json"
    reject_link_or_reparse(transaction)
    if not transaction.exists():
        return
    if not journal.is_file() or len(tuple(transaction.iterdir())) != 1:
        raise ValueError("account rollback transaction is invalid")
    fsync_directory(project)
    journal.unlink()
    fsync_directory(transaction)
    transaction.rmdir()
    fsync_directory(project)


def _restore_account_receipt_from_journal(project: Path, controller, before: bytes | None) -> None:
    path = project / ".chaos-engine-dependencies.json"
    if is_link_or_reparse(path):
        raise ValueError("account rollback receipt is a link or reparse point")
    if path.exists() and not path.is_file():
        raise ValueError("account rollback receipt is not a regular file")
    current = path.read_bytes() if path.exists() else None
    if current == before:
        return
    if before is None:
        if current is not None:
            controller.atomic_remove(project, path, current)
    else:
        controller.atomic_write(project, path, before, current)
    current = path.read_bytes() if path.exists() else None
    if current != before:
        raise ValueError("account rollback receipt changed during recovery")
