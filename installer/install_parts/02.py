from __future__ import annotations


def _ce_win_fs():
    here = Path(__file__).resolve()
    harness = None
    for parent in here.parents:
        candidate = parent / "harness"
        if (candidate / "runtime" / "win_fs.py").is_file():
            harness = candidate
            break
    if harness is not None and str(harness) not in sys.path:
        sys.path.insert(0, str(harness))
    from runtime import win_fs

    return win_fs


SKILLS_INTEGRITY_MANIFEST_REL = "manifests/skills-integrity.sha256"

_BASE_IS_GENERATED_RUNTIME_FILE = globals().get("is_generated_runtime_file")


def is_generated_runtime_file(relative: Path) -> bool:
    rel = PurePosixPath(relative).as_posix()
    if rel == SKILLS_INTEGRITY_MANIFEST_REL:
        return True
    if callable(_BASE_IS_GENERATED_RUNTIME_FILE):
        return bool(_BASE_IS_GENERATED_RUNTIME_FILE(relative))
    return rel == "runtime/entry-stamp"


def _chaosskills_sealed_files(tree: Path) -> list[Path]:
    """Return non-symlink immutable ChaosSkills/Identity files under `tree`."""
    files: list[Path] = []
    if not tree.is_dir() or tree.is_symlink():
        return files
    for sub in ("skills", "companions"):
        base = tree / sub
        if base.is_dir() and not base.is_symlink():
            for path in sorted(base.rglob("*")):
                if path.is_file() and not path.is_symlink():
                    files.append(path)
    for extra in (tree / "identity.md", tree / SKILLS_INTEGRITY_MANIFEST_REL):
        if extra.is_file() and not extra.is_symlink():
            files.append(extra)
    return files


def _set_chaosskills_readonly(tree: Path, *, readonly: bool) -> None:
    """Toggle OS read-only permissions on ChaosSkills/Identity files without locking dirs."""
    import stat

    for path in _chaosskills_sealed_files(Path(tree)):
        try:
            mode = path.stat().st_mode
            if os.name == "nt":
                os.chmod(path, stat.S_IREAD if readonly else (stat.S_IWRITE | stat.S_IREAD))
            else:
                if readonly:
                    os.chmod(path, mode & ~0o222)
                else:
                    os.chmod(path, mode | 0o200)
        except OSError:
            continue


def _emit_skills_integrity_manifest(tree: Path) -> Path | None:
    """Write `.chaos-engine/manifests/skills-integrity.sha256` inside atomic install/upgrade."""
    target = Path(tree)
    if not target.is_dir() or target.is_symlink():
        return None
    _set_chaosskills_readonly(target, readonly=False)
    lines: list[str] = []
    entries: list[tuple[str, Path]] = []
    for sub in ("skills", "companions"):
        base = target / sub
        if base.is_dir() and not base.is_symlink():
            for path in sorted(base.rglob("*")):
                if path.is_file() and not path.is_symlink():
                    entries.append((path.relative_to(target).as_posix(), path))
    identity = target / "identity.md"
    if identity.is_file() and not identity.is_symlink():
        entries.append(("identity.md", identity))
    for rel, path in sorted(entries, key=lambda item: item[0]):
        try:
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            lines.append(f"{digest}  {rel}")
        except OSError:
            continue
    out = target / SKILLS_INTEGRITY_MANIFEST_REL
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(f".{out.name}.tmp.{secrets.token_hex(4)}")
    try:
        tmp.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
        tmp.replace(out)
    finally:
        if tmp.exists():
            tmp.unlink(missing_ok=True)
    return out


_BASE_REMOVE_REPAIRABLE_TREE = globals().get("remove_repairable_tree")
if callable(_BASE_REMOVE_REPAIRABLE_TREE):

    def remove_repairable_tree(path: Path) -> None:
        _set_chaosskills_readonly(Path(path), readonly=False)
        _BASE_REMOVE_REPAIRABLE_TREE(path)


def _ce_safe_rmtree(path, ignore_errors: bool = False) -> None:
    _set_chaosskills_readonly(Path(path), readonly=False)
    try:
        _ce_win_fs().safe_rmtree(Path(path))
    except Exception:
        shutil.rmtree(path, ignore_errors=ignore_errors)


def _stop_hook_daemon(
    project: Path | None = None,
    *,
    include_user: bool = True,
    extra_state_dirs: tuple[Path, ...] = (),
) -> None:
    """Stop verified hook_daemon workers (POSIX and Windows) and reap stale PID files (#818)."""
    state_dirs: list[Path] = []
    if project is not None:
        state_dirs.append(Path(project) / ".chaos-engine-state")
    if include_user and "user_scope_paths" in globals():
        with contextlib.suppress(Exception):
            up = user_scope_paths()
            if len(up) >= 3:
                state_dirs.append(Path(up[2]))
    state_dirs.extend(Path(d) for d in extra_state_dirs)
    seen_dirs: list[Path] = []
    for sd in state_dirs:
        if sd not in seen_dirs and sd.is_dir():
            seen_dirs.append(sd)
    if not seen_dirs:
        return
    records: list[tuple[int | None, str, Path]] = []
    for state_dir in seen_dirs:
        legacy_pid = state_dir / "hook-daemon.pid"
        if legacy_pid.is_file():
            pid_val: int | None = None
            with contextlib.suppress(OSError, ValueError):
                pid_val = int(legacy_pid.read_text(encoding="utf-8").strip())
            records.append((pid_val, "", legacy_pid))
        for ep in sorted(state_dir.glob("hook-daemon*.json")):
            pid_val = None
            token = ""
            with contextlib.suppress(OSError, ValueError):
                doc = json.loads(ep.read_text(encoding="utf-8"))
                if (
                    isinstance(doc, dict)
                    and isinstance(doc.get("pid"), int)
                    and not isinstance(doc.get("pid"), bool)
                ):
                    pid_val = doc["pid"]
                    raw_tok = doc.get("startToken") or doc.get("start_token") or ""
                    token = str(raw_tok).strip() if isinstance(raw_tok, str) else ""
            records.append((pid_val, token, ep))
    if not records:
        return
    cands = [runtime_module(checkout_root(), "proc_utils.py")]
    if "__file__" in globals():
        base = Path(__file__).resolve()
        cands.append(base.parent / "runtime" / "proc_utils.py")
        if len(base.parents) > 1:
            cands.append(base.parents[1] / "harness" / "runtime" / "proc_utils.py")
    proc_mod = next((p for p in cands if p.is_file()), None)
    loaded_proc = None
    if proc_mod is not None:
        with contextlib.suppress(Exception):
            spec = importlib.util.spec_from_file_location("_ce_install_proc_utils", proc_mod)
            if spec and spec.loader:
                mod = importlib.util.module_from_spec(spec)
                sys.modules[spec.name] = mod
                spec.loader.exec_module(mod)
                loaded_proc = mod
    handled_pids: set[int] = set()
    for pid, start_token, pid_file in records:
        if pid is None or pid <= 1:
            with contextlib.suppress(OSError):
                pid_file.unlink()
            continue
        if loaded_proc is not None:
            if not loaded_proc.process_matches_daemon(pid, expected_start_token=start_token):
                with contextlib.suppress(OSError):
                    pid_file.unlink()
                continue
            if pid not in handled_pids:
                handled_pids.add(pid)
                loaded_proc.terminate_process(pid, tree=True, timeout=1.5)
            if not loaded_proc.pid_alive(pid):
                with contextlib.suppress(OSError):
                    pid_file.unlink()
            continue
        # Fail closed when proc_utils cannot be loaded: never kill an unverified PID (#818).
        continue


def link_overlay_runtime(target: Path, link_path: Path) -> str:
    """Symlink, NTFS junction, or file copy. Returns the kind that landed."""
    return _ce_win_fs().safe_link(Path(target), Path(link_path))


def _restore_account_mempalace_from_journal(project: Path, pending: dict[str, object]) -> None:
    """Undo only candidate-created palace files after an interrupted upgrade.

    The journal stores digests, not bytes, for the pre-upgrade palace. A live
    MemPalace (an interrupted step-4 mine, or later sessions) rewrites the
    pre-existing SQLite/WAL/SHM files in place. Those bytes cannot be restored
    from a digest, so demanding the old digest wedged every repair forever
    ("candidate MemPalace state changed before rollback"). Pre-existing files
    that still exist keep their current bytes (live data wins); a pre-existing
    file that vanished still fails closed.
    """
    before = pending["priorMempalaceState"]["before"]  # type: ignore[index]
    current = project_setup_output_files(project, MEMPALACE_STATE_OUTPUT)
    before_files = dict(before["files"])  # type: ignore[index]
    for relative in before_files:
        live = current[1].get(relative)
        if live is not None:
            before_files[relative] = live
    restore_candidate_mempalace_state(
        project,
        {
            "before": {"exists": before["exists"], "files": before_files},  # type: ignore[index]
            "after": {"exists": current[0], "files": current[1]},
        },
    )


def _account_upgrade_host_receipt_is_durable(
    project: Path, controller, pending: dict[str, object]
) -> bool:
    try:
        receipt, _raw = controller.read_receipt(project)
    except ValueError:
        # Missing/invalid hosts receipt: not durable (#5636 keep-core orphan).
        return False
    if receipt.get("phase") != "installed" or receipt.get("coreCommit") != pending["priorCommit"]:
        return False
    expected_host = pending["priorHostReceipt"]
    encoded_host = receipt.get(controller.ROLLBACK_PREVIOUS_RECEIPT)
    actual_host = (
        base64.b64decode(encoded_host, validate=True)
        if isinstance(encoded_host, str)
        else None
    )
    if actual_host != expected_host:
        normalize = getattr(controller, "rollback_base_receipt", None)
        if (
            not callable(normalize)
            or not isinstance(actual_host, bytes)
            or not isinstance(expected_host, bytes)
        ):
            return False
        try:
            if normalize(project, actual_host) != normalize(project, expected_host):
                return False
        except (UnicodeDecodeError, json.JSONDecodeError, TypeError, ValueError):
            return False
    expected_account = pending["priorAccountReceipt"]
    encoded_account = receipt.get(controller.ROLLBACK_PREVIOUS_ACCOUNT_RECEIPT)
    actual_account = (
        base64.b64decode(encoded_account, validate=True)
        if isinstance(encoded_account, str)
        else None
    )
    if actual_account != expected_account:
        return False
    expected_state = pending["priorMempalaceState"]
    try:
        actual_state = controller.validate_rollback_mempalace_state(
            receipt.get(controller.ROLLBACK_PREVIOUS_MEMPALACE_STATE)
        )
    except ValueError:
        return False
    return actual_state.get("before") == expected_state["before"]  # type: ignore[index]


def recover_account_rollback_journal(project: Path) -> None:
    """Idempotently finish or reverse a crash between account and host publication."""
    pending = read_account_rollback_journal(project)
    if pending is None:
        return
    target = project / INSTALL_DIRECTORY
    backup = project / BACKUP_NAME
    host_receipt = project / ".chaos-engine-hosts.json"
    # #5636: post-#5631 keep-core can leave an account journal with no hosts
    # receipt (provision failed before bind). recover must not fail-closed on
    # read_receipt — drop the journal so install/repair can rematerialize/bind.
    if not host_receipt.exists() and not is_link_or_reparse(host_receipt):
        remove_account_rollback_journal(project)
        return
    target_manifest = verify_install(target)
    target_commit = str(target_manifest["source"]["commit"])
    desired_commit = pending["desiredCommit"]
    prior_commit = pending["priorCommit"]
    if target_commit not in (desired_commit, prior_commit):
        raise ValueError("account rollback target does not match a recorded generation")
    controller = load_installed_controller(target, "hosts")
    if target_commit == prior_commit and _account_upgrade_host_receipt_is_durable(
        project, controller, pending
    ):
        remove_account_rollback_journal(project)
        return
    if not backup.exists() and not is_link_or_reparse(backup):
        # Cannot pair-swap without a backup; clear journal and let install rebind.
        remove_account_rollback_journal(project)
        return
    backup_manifest = verify_install(backup)
    backup_commit = str(backup_manifest["source"]["commit"])
    if {target_commit, backup_commit} != {desired_commit, prior_commit}:
        raise ValueError("account rollback trees do not match the recorded generations")
    if target_commit == prior_commit:
        expected_host = pending["priorHostReceipt"]
        if expected_host is not None:
            _receipt, current_host = controller.read_receipt(project)
            if current_host != expected_host:
                raise ValueError("account rollback host receipt changed during recovery")
        _restore_account_receipt_from_journal(
            project, controller, pending["priorAccountReceipt"]
        )
        _restore_account_mempalace_from_journal(project, pending)
        rollback(project, _locked=True)
        target = project / INSTALL_DIRECTORY
        controller = load_installed_controller(target, "hosts")
    if str(verify_install(target)["source"]["commit"]) != desired_commit:
        raise ValueError("account rollback did not restore the recorded base")
    expected_host = pending["priorHostReceipt"]
    if expected_host is not None and controller.read_receipt(project)[1] != expected_host:
        raise ValueError("account rollback host receipt changed during recovery")
    _restore_account_receipt_from_journal(project, controller, pending["priorAccountReceipt"])
    _restore_account_mempalace_from_journal(project, pending)
    remove_account_rollback_journal(project)


def write_cross_rollback_journal(
    project: Path,
    desired_commit: str,
    prior_commit: str,
    *,
    prior_host_receipt: bytes | None = None,
) -> Path:
    if COMMIT_PATTERN.fullmatch(desired_commit) is None or COMMIT_PATTERN.fullmatch(prior_commit) is None:
        raise ValueError("rollback commits are invalid")
    transaction = project / CROSS_ROLLBACK_JOURNAL_NAME
    journal = transaction / "journal.json"
    reject_link_or_reparse(transaction)
    if transaction.exists():
        raise ValueError(f"cross-resource rollback transaction collision: {transaction}")
    target = project / INSTALL_DIRECTORY
    host_controller = load_installed_controller(target, "hosts") if target.exists() else None
    if prior_host_receipt is None and host_controller is not None:
        historical_receipt = getattr(host_controller, "rollback_previous_receipt", None)
        if callable(historical_receipt):
            prior_host_receipt = historical_receipt(project, desired_commit)
    if prior_host_receipt is not None:
        if not target.exists():
            raise ValueError("cross-resource rollback journal has no installed controller")
        validate_prior_host_receipt(
            project,
            host_controller,
            prior_host_receipt,
            desired_commit,
        )
    if host_controller is not None:
        host_controller.set_rollback_intent(
            project, desired_commit, prior_commit
        )
    body: dict[str, object] = {
        "schemaVersion": 1,
        "desiredCommit": desired_commit,
        "priorCommit": prior_commit,
    }
    if prior_host_receipt is not None:
        body["priorHostReceipt"] = base64.b64encode(prior_host_receipt).decode("ascii")
    body["integritySha256"] = hashlib.sha256(
        json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    payload = (json.dumps(body, sort_keys=True) + "\n").encode()
    transaction.mkdir()
    descriptor = os.open(
        journal,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0),
        0o600,
    )
    with os.fdopen(descriptor, "wb") as stream:
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())
    return journal


def _images_for_decode(controller, project: Path, images: object) -> object:
    """Hydrate blob refs when this controller can. An older hosts module stored inline base64."""
    hydrate = getattr(controller, "_hydrate_image_map", None)
    if not callable(hydrate):
        return images
    return hydrate(project, images)


def validate_prior_host_receipt(
    project: Path, controller, raw: bytes, desired_commit: str
) -> dict[str, object]:
    """Validate exact pre-upgrade receipt retained for rollback recovery."""
    try:
        receipt = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError("cross-resource rollback journal is invalid") from error
    if (
        not isinstance(receipt, dict)
        or receipt.get("schemaVersion") != controller.SCHEMA_VERSION
        or receipt.get("phase") != "installed"
        or receipt.get("coreCommit") != desired_commit
        or receipt.get("hosts") != controller.host_routes()
        or receipt.get("rollbackIntent") is not None
        or controller.receipt_bytes(receipt, project) != raw
    ):
        raise ValueError("cross-resource rollback journal is invalid")
    controller.decode_images(
        _images_for_decode(controller, project, receipt.get("before")), nullable=True
    )
    controller.decode_images(
        _images_for_decode(controller, project, receipt.get("after")), nullable=True
    )
    return receipt


def read_cross_rollback_journal(project: Path) -> dict[str, str | bytes] | None:
    transaction = project / CROSS_ROLLBACK_JOURNAL_NAME
    journal = transaction / "journal.json"
    reject_link_or_reparse(transaction)
    if not transaction.exists():
        return None
    if not transaction.is_dir():
        raise ValueError("cross-resource rollback transaction is invalid")
    for child in transaction.iterdir():
        reject_link_or_reparse(child)
        if child.name != "journal.json":
            raise ValueError("cross-resource rollback transaction contains unknown state")
    target = project / INSTALL_DIRECTORY
    if not target.exists():
        raise ValueError("cross-resource rollback journal has no installed controller")
    verify_install(target)
    host_controller = load_installed_controller(target, "hosts")
    receipt, _ = host_controller.read_receipt(project)
    intent = receipt.get("rollbackIntent")
    if not journal.exists():
        if not isinstance(intent, dict):
            raise ValueError("cross-resource rollback transaction has no authenticated intent")
        body: dict[str, object] = {"schemaVersion": 1, **intent}
        body["integritySha256"] = hashlib.sha256(
            json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        journal.write_text(json.dumps(body, sort_keys=True) + "\n", encoding="utf-8")
    try:
        value = json.loads(journal.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        if not isinstance(intent, dict):
            raise ValueError("cross-resource rollback journal is invalid") from error
        body = {"schemaVersion": 1, **intent}
        body["integritySha256"] = hashlib.sha256(
            json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        journal.write_text(json.dumps(body, sort_keys=True) + "\n", encoding="utf-8")
        value = body
    integrity = value.get("integritySha256") if isinstance(value, dict) else None
    body = {key: item for key, item in value.items() if key != "integritySha256"} if isinstance(value, dict) else {}
    if (
        not isinstance(value, dict)
        or value.get("schemaVersion") != 1
        or COMMIT_PATTERN.fullmatch(str(value.get("desiredCommit", ""))) is None
        or COMMIT_PATTERN.fullmatch(str(value.get("priorCommit", ""))) is None
        or integrity
        != hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    ):
        raise ValueError("cross-resource rollback journal is invalid")
    if receipt.get("rollbackIntent") != {
        "desiredCommit": str(value["desiredCommit"]),
        "priorCommit": str(value["priorCommit"]),
    }:
        raise ValueError("cross-resource rollback journal intent is not authenticated")
    result: dict[str, str | bytes] = {
        "desiredCommit": str(value["desiredCommit"]),
        "priorCommit": str(value["priorCommit"]),
    }
    prior_host_receipt = value.get("priorHostReceipt")
    if prior_host_receipt is not None:
        if not isinstance(prior_host_receipt, str):
            raise ValueError("cross-resource rollback journal is invalid")
        try:
            decoded = base64.b64decode(prior_host_receipt, validate=True)
        except (ValueError, TypeError) as error:
            raise ValueError("cross-resource rollback journal is invalid") from error
        if base64.b64encode(decoded).decode("ascii") != prior_host_receipt:
            raise ValueError("cross-resource rollback journal is invalid")
        validate_prior_host_receipt(
            project, host_controller, decoded, str(value["desiredCommit"])
        )
        result["priorHostReceipt"] = decoded
    return result


def _antivirus_file_lock(error: BaseException) -> bool:
    if not isinstance(error, OSError):
        return False
    if getattr(error, "winerror", None) in {5, 32, 33, 145}:
        return True
    message = str(error).casefold()
    return any(
        needle in message
        for needle in (
            "used by another process",
            "sharing violation",
            "lock violation",
            "antivirus",
        )
    )


def replace_sharing(source: Path, destination: Path) -> None:
    """Retry an antivirus share lock, then replace. Other OSErrors propagate."""
    from runtime.installer_ux import corners

    delays = corners.antivirus_retry_delays()
    for delay in delays:
        try:
            os.replace(source, destination)
            return
        except OSError as error:
            if not _antivirus_file_lock(error):
                raise
            time.sleep(delay)
    try:
        os.replace(source, destination)
    except OSError as error:
        if _antivirus_file_lock(error):
            print(corners.antivirus_exclusion_hint(), file=sys.stderr)
        raise


def publish_staged_tree(stage: Path, target: Path, displaced: Path) -> None:
    previous = target.exists()
    if previous:
        require_absent(displaced, "update displaced-tree path")
        replace_sharing(target, displaced)
    try:
        replace_sharing(stage, target)
    except BaseException:
        if previous and displaced.exists() and not target.exists():
            replace_sharing(displaced, target)
        raise


def archive_install(source: Path, archive: Path) -> None:
    require_absent(archive, "uninstall recovery archive")
    temporary = archive.with_suffix(archive.suffix + ".tmp")
    require_absent(temporary, "uninstall recovery archive scratch path")
    manifest = verify_install(source)
    try:
        with zipfile.ZipFile(temporary, "x", compression=zipfile.ZIP_DEFLATED) as bundle:
            bundle.writestr(MANIFEST_NAME, (source / MANIFEST_NAME).read_bytes())
            expected_files = (
                ownership_record(manifest["files"])
                if isinstance(manifest.get("files"), dict)
                else {}
            )
            for relative in expected_files:
                bundle.write(source / str(relative), str(relative))
        with zipfile.ZipFile(temporary) as bundle:
            archived = {
                name: hashlib.sha256(bundle.read(name)).hexdigest()
                for name in bundle.namelist()
                if name != MANIFEST_NAME
            }
        expected = (
            ownership_record(manifest["files"])
            if isinstance(manifest.get("files"), dict)
            else {}
        )
        if archived != expected:
            raise ValueError("uninstall recovery archive failed verification")
        temporary.replace(archive)
    finally:
        temporary.unlink(missing_ok=True)


def restore_archive(archive: Path, target: Path) -> None:
    require_absent(target, "uninstall restore target")
    stage = Path(tempfile.mkdtemp(prefix=f"{INSTALL_DIRECTORY}-restore-", dir=target.parent))
    try:
        with zipfile.ZipFile(archive) as bundle:
            bundle.extractall(stage)
        verify_install(stage)
        stage.replace(target)
    finally:
        if stage.exists():
            _ce_safe_rmtree(stage)


def _recover_transaction(  # noqa: MC0001 - one auditable recovery state machine.
    project: Path,
) -> None:
    journal = project / JOURNAL_NAME
    _stop_hook_daemon(project)
    if not journal.exists():
        return
    reject_link_or_reparse(journal)
    try:
        record = json.loads(journal.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError("transaction journal is invalid") from error
    operation = record.get("operation") if isinstance(record, dict) else None
    target = project / INSTALL_DIRECTORY
    backup = project / BACKUP_NAME
    swap = project / f"{INSTALL_DIRECTORY}-rollback"
    displaced = project / NEXT_BACKUP_NAME
    old_backup = project / OLD_BACKUP_NAME
    uninstall_archive = project / UNINSTALL_ARCHIVE_NAME
    uninstall_current = project / UNINSTALL_CURRENT_NAME
    uninstall_old_backup = project / UNINSTALL_OLD_BACKUP_NAME
    for path in (
        target,
        backup,
        swap,
        displaced,
        old_backup,
        uninstall_archive,
        uninstall_current,
        uninstall_old_backup,
    ):
        reject_link_or_reparse(path)
    if operation in ("install", "update"):
        if not target.exists() and displaced.exists():
            if try_verify_install(displaced) is None:
                remove_repairable_tree(displaced)
            else:
                displaced.replace(target)
        if not target.exists() and backup.exists() and not displaced.exists():
            verify_install(backup)
            backup.replace(target)
        if not target.exists() and not backup.exists() and not displaced.exists():
            journal.unlink()
            return
        if try_verify_install(target) is None:
            if displaced.exists() and try_verify_install(displaced) is not None:
                remove_repairable_tree(target)
                displaced.replace(target)
            else:
                if displaced.exists():
                    remove_repairable_tree(displaced)
                journal.unlink()
                return
        if backup.exists():
            verify_install(backup)
        if displaced.exists():
            if try_verify_install(displaced) is None:
                remove_repairable_tree(displaced)
            else:
                if backup.exists():
                    require_absent(old_backup, "obsolete backup path")
                    backup.replace(old_backup)
                displaced.replace(backup)
                verify_install(backup)
        if old_backup.exists():
            _ce_safe_rmtree(old_backup)
    elif operation == "rollback":
        if swap.exists() and not target.exists() and backup.exists():
            verify_install(swap)
            verify_install(backup)
            swap.replace(target)
        elif swap.exists() and target.exists() and not backup.exists():
            verify_install(swap)
            verify_install(target)
            swap.replace(backup)
        elif swap.exists():
            raise ValueError("rollback recovery has an ambiguous mixed state")
        verify_install(target)
        verify_install(backup)
    elif operation == "uninstall":
        if target.exists():
            verify_install(target)
        elif uninstall_current.exists():
            try:
                verify_install(uninstall_current)
            except ValueError:
                if not uninstall_archive.exists():
                    raise
                _ce_safe_rmtree(uninstall_current)
                restore_archive(uninstall_archive, target)
            else:
                uninstall_current.replace(target)
        elif uninstall_archive.exists():
            restore_archive(uninstall_archive, target)
        else:
            raise ValueError("uninstall recovery has no verified tree")
        verify_install(target)
        if uninstall_old_backup.exists() and not backup.exists():
            _ce_safe_rmtree(uninstall_old_backup)
        if uninstall_current.exists():
            _ce_safe_rmtree(uninstall_current)
        if uninstall_archive.exists():
            uninstall_archive.unlink()
    else:
        raise ValueError("transaction journal operation is unsupported")
    journal.unlink()


def recover_transaction(project: Path) -> None:
    project = project.resolve()
    with project_lock(project):
        _recover_transaction(project)


def sync_repository_overlay_from_source(project: Path, commit: str | None = None) -> None:
    """After core publish, heal `.chaos-engine` from local SOURCE on origin checkouts.

    When ``commit`` is a git object and local SOURCE bytes are not that commit,
    keep the published payload (#6121).
    """
    _set_chaosskills_readonly(project / INSTALL_DIRECTORY, readonly=False)
    match_path = runtime_module(checkout_root(), "overlay_match.py")
    if not match_path.is_file():
        return
    try:
        import importlib.util as _ilu

        spec = _ilu.spec_from_file_location("ce_overlay_match_install_sync", match_path)
        if spec is None or spec.loader is None:
            return
        module = _ilu.module_from_spec(spec)
        spec.loader.exec_module(module)
        if not getattr(module, "is_repository_checkout", lambda _p: False)(project):
            return
        differs = getattr(module, "owned_tree_differs_from_commit", None)
        if commit and callable(differs) and differs(project, project / "chaos-engine", commit):
            return
        module.sync_overlay_from_source(project)
    except (OSError, RuntimeError, ValueError, AttributeError, ImportError):
        # Install-time sync is best-effort; doctor heal-once is the backstop.
        pass





def _prepare_install_inputs(
    project: Path,
    source: Path,
    commit: str,
    source_record: dict[str, str] | None,
) -> tuple[Path, Path, dict[str, object]]:
    """Resolve/validate project+source and build the desired source record."""
    project = lift_consumer_project(project)
    reject_link_or_reparse(source.absolute())
    source = source.resolve()
    if not project.is_dir():
        raise ValueError(f"project is not a directory: {project}")
    if COMMIT_PATTERN.fullmatch(commit) is None:
        raise ValueError("commit must be a lowercase 40-hex revision")
    desired_source = normalize_source_record({"commit": commit, "kind": "local"})
    if source_record is not None:
        desired_source = normalize_source_record(source_record)
        if desired_source.get("commit") != commit or desired_source.get("kind") not in {
            "git",
            "git-digest",
        }:
            raise ValueError("ChaosEngine source record is invalid")
    require_disjoint_trees(source, project)
    reject_nested_project(project)
    if (source / MANIFEST_NAME).exists():
        raise ValueError(f"source contains the reserved manifest path: {MANIFEST_NAME}")
    return project, source, desired_source


def _distribution_in_catalog(source: Path, distribution: str) -> bool:
    try:
        return distribution in distribution_catalog(source)
    except ValueError:
        return False


def _require_compatible_distribution(
    current_distribution: object, distribution: str, source: Path
) -> bool:
    """Raise when installed distribution cannot rematerialize as `distribution`.

    Returns True when the id changes. A catalog distribution may replace the
    installed one so reidentification can move between portable and a pack
    distribution without an uninstall. Unknown ids still fail closed.
    """
    if not isinstance(current_distribution, dict):
        raise ValueError(
            "installed ChaosEngine distribution differs; uninstall before changing it"
        )
    installed_id = current_distribution.get("id")
    if installed_id == distribution:
        return False
    migrating = migrates_to_default_distribution(installed_id, distribution, source)
    if migrating or _distribution_in_catalog(source, distribution):
        return True
    raise ValueError(
        "installed ChaosEngine distribution differs; uninstall before changing it"
    )


def _source_hook(source: Path, name: str) -> Path | None:
    for relative in (Path("harness") / "hooks" / name, Path("hooks") / name):
        candidate = source / relative
        if candidate.is_file() and not candidate.is_symlink():
            return candidate
    return None


def ensure_cached_part_loader(target: Path, source: Path) -> list[str]:
    """Copy the cached part loader when an overlay still compiles part text (#551)."""
    dest_dir = target / "hooks"
    loader = _source_hook(source, "_part_loader.py")
    if loader is None or not dest_dir.is_dir():
        return []
    copied: list[str] = []
    dest = dest_dir / "_part_loader.py"
    try:
        stale_loader = not dest.is_file() or dest.read_bytes() != loader.read_bytes()
    except OSError:
        stale_loader = True
    if stale_loader:
        dest.write_bytes(loader.read_bytes())
        copied.append("hooks/_part_loader.py")
    for name in ("guard.py", "kernel.py"):
        installed = dest_dir / name
        if not installed.is_file():
            continue
        try:
            text = installed.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if "compile(" not in text or "read_text" not in text:
            continue
        origin = _source_hook(source, name)
        if origin is None:
            continue
        installed.write_bytes(origin.read_bytes())
        copied.append(f"hooks/{name}")
    if not copied:
        return []
    manifest_path = target / MANIFEST_NAME
    try:
        document = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return copied
    files = document.get("files") if isinstance(document, dict) else None
    if not isinstance(files, dict):
        return copied
    for relative in copied:
        path = target / relative
        try:
            files[relative] = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError:
            continue
    temporary = manifest_path.with_name(manifest_path.name + ".loader")
    temporary.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(manifest_path)
    return copied


def _upgrade_same_commit_in_place(
    project: Path,
    source: Path,
    target: Path,
    current: dict[str, object],
    *,
    commit: str,
    distribution: str,
    policy_digest: str,
    capabilities: dict[str, object],
    capability_digest: str,
    ownership: dict[str, str],
    desired_source: dict[str, object],
    migrating_distribution: bool,
) -> Path | None:
    """Return target when same-commit install is a no-op/in-place upgrade; else None."""
    if ensure_cached_part_loader(target, source):
        reloaded = inspect_current_install(target)
        if isinstance(reloaded, dict):
            current = reloaded
    current_distribution = current.get("distribution")
    if not isinstance(current_distribution, dict):
        return None
    same_policy = migrating_distribution or (
        current_distribution.get("policySha256") == policy_digest
    )
    same_payload = current["files"] == ownership
    same_source = current["source"] == desired_source
    if not (same_policy and same_payload and same_source):
        return None
    current_capabilities = current.get("capabilities")
    current_capability_digest = current.get("capabilityPolicySha256")
    manifest_changed = False
    if migrating_distribution:
        current["distribution"] = {
            "id": distribution,
            "policySha256": policy_digest,
        }
        manifest_changed = True
    if current_capabilities is None and current_capability_digest is None:
        current["capabilities"] = capabilities
        current["capabilityPolicySha256"] = capability_digest
        manifest_changed = True
    elif (
        current_capabilities != capabilities
        or current_capability_digest != capability_digest
    ):
        raise ValueError("same commit resolved to a different capability policy")
    if "provisioning" in current:
        # The skip marker lasts only until the next install rewrites this
        # manifest. A skip-tools install records it again after install().
        current.pop("provisioning", None)
        manifest_changed = True
    if manifest_changed:
        temporary_manifest = target / f"{MANIFEST_NAME}.upgrade-{secrets.token_hex(8)}"
        try:
            temporary_manifest.write_text(
                json.dumps(current, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
            temporary_manifest.replace(target / MANIFEST_NAME)
        finally:
            if temporary_manifest.exists():
                temporary_manifest.unlink()
    sync_repository_overlay_from_source(project, commit)
    migrate_legacy_paths(project)
    precompile_hook_bytecode(project)
    _emit_skills_integrity_manifest(target)
    _set_chaosskills_readonly(target, readonly=True)
    return target


def install(  # noqa: MC0001 - publication and compensation form one transaction.
    project: Path,
    source: Path,
    commit: str,
    _locked: bool = False,
    source_record: dict[str, str] | None = None,
    distribution: str = DEFAULT_DISTRIBUTION,
    addons: tuple[str, ...] = (),
) -> Path:
    project, source, desired_source = _prepare_install_inputs(
        project, source, commit, source_record
    )
    _, policy_digest = load_distribution(source, distribution)
    capabilities, capability_digest = load_capability_policy(source, distribution)
    files = source_files(source, distribution, tuple(addons))
    ownership, payload_files, receipt_files = payload_ownership(source, files)
    resolved_version = resolved_source_version(source)
    desired_source = dict(desired_source)
    if resolved_version:
        desired_source["version"] = resolved_version
    target = project / INSTALL_DIRECTORY
    backup = project / BACKUP_NAME
    displaced = project / NEXT_BACKUP_NAME
    old_backup = project / OLD_BACKUP_NAME
    with (nullcontext() if _locked else project_lock(project)):
        _recover_transaction(project)
        if read_cross_rollback_journal(project) is not None:
            raise ValueError("rollback recovery is required before install")
        # Heal wiped runtime leftovers before rematerializing core so a new
        # hostToken is not published under a stale receipt/anchor (#5586/#5587).
        quarantine_orphaned_host_receipt(project)
        current = inspect_current_install(target) if target.exists() else None
        if current is not None:
            current_commit = current["source"]["commit"]  # type: ignore[index]
            current_distribution = current.get("distribution")
            migrating_distribution = _require_compatible_distribution(
                current_distribution, distribution, source
            )
            if current_commit == commit:
                # Identical no-op / in-place migrate when policy + payload + provenance
                # match; otherwise fall through to rematerialize (#5839/#7564).
                upgraded = _upgrade_same_commit_in_place(
                    project,
                    source,
                    target,
                    current,
                    commit=commit,
                    distribution=distribution,
                    policy_digest=policy_digest,
                    capabilities=capabilities,
                    capability_digest=capability_digest,
                    ownership=ownership,
                    desired_source=desired_source,
                    migrating_distribution=migrating_distribution,
                )
                if upgraded is not None:
                    migrate_legacy_paths(project)
                    _settle_user_overlay(project)
                    return upgraded
        if backup.exists():
            require_absent(old_backup, "obsolete backup path")
        stage = Path(tempfile.mkdtemp(prefix=f"{INSTALL_DIRECTORY}-stage-", dir=project))
        try:
            copy_owned_payload(stage, source, payload_files, receipt_files, ownership)
            manifest = {
                "schemaVersion": SCHEMA_VERSION,
                "distribution": {"id": distribution, "policySha256": policy_digest},
                "capabilities": capabilities,
                "capabilityPolicySha256": capability_digest,
                "source": desired_source,
                "files": ownership,
                "hostToken": (
                    str(current["hostToken"])
                    if current is not None
                    else (peek_host_token(target) if target.exists() else None)
                    or secrets.token_hex(32)
                ),
            }
            (stage / MANIFEST_NAME).write_text(
                json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
            )
            journal = write_journal(project, "update" if target.exists() else "install", commit)
            publish_staged_tree(stage, target, displaced)
            verify_install(target)
            if displaced.exists():
                if try_verify_install(displaced) is None:
                    remove_repairable_tree(displaced)
                else:
                    if backup.exists():
                        verify_install(backup)
                        require_absent(old_backup, "obsolete backup path")
                        backup.replace(old_backup)
                    displaced.replace(backup)
                    verify_install(backup)
            if old_backup.exists():
                _ce_safe_rmtree(old_backup)
            journal.unlink()
        finally:
            if stage.exists():
                _ce_safe_rmtree(stage)
    sync_repository_overlay_from_source(project, commit)
    migrate_legacy_paths(project)
    ensure_cached_part_loader(target, source)
    precompile_hook_bytecode(project)
    _settle_user_overlay(project)
    _emit_skills_integrity_manifest(target)
    _set_chaosskills_readonly(target, readonly=True)
    return target


def status(project: Path) -> dict[str, str]:
    project = project.resolve()
    with project_lock(project):
        manifest = verify_install(project / INSTALL_DIRECTORY)
        state = "recovery-required" if (project / JOURNAL_NAME).exists() else "healthy"
        commit = str(manifest["source"]["commit"])  # type: ignore[index]
        result: dict[str, object] = {
            "status": state,
            "commit": commit,
            "distribution": str(manifest["distribution"]["id"]),  # type: ignore[index]
        }
        last_install = read_install_rollback(project, commit)
        if last_install is not None:
            result["lastInstall"] = last_install
        return result


def read_install_rollback(project: Path, installed_commit: str) -> dict[str, str] | None:
    """Return the last failed install's rollback record when it matches the installed core.

    The bootstrap writes it after a failed verify rolls `.chaos-engine` back, so
    status/doctor can say the requested core was not kept (#6338). A record for a
    different installed core is stale and ignored.
    """
    path = Path(project) / INSTALL_ROLLBACK_RELATIVE
    try:
        if is_link_or_reparse(path) or not path.is_file():
            return None
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(record, dict) or record.get("status") != "rolled-back":
        return None
    requested = record.get("requestedCommit")
    restored = record.get("restoredCommit")
    if not all(
        isinstance(value, str) and COMMIT_PATTERN.fullmatch(value) is not None
        for value in (requested, restored)
    ):
        return None
    if restored != installed_commit:
        return None
    return {"status": "rolled-back", "requestedCommit": requested, "restoredCommit": restored}


def clear_install_rollback(project: Path) -> None:
    """Drop a stale rollback record once a later install completes."""
    path = Path(project) / INSTALL_ROLLBACK_RELATIVE
    with contextlib.suppress(OSError):
        if not is_link_or_reparse(path) and path.is_file():
            path.unlink()


def _restore_captured_host_snapshot(project: Path, controller, saved: object) -> None:
    """Put a pre-upgrade host image back during compensation.

    A full preflight snapshot uses restore_snapshot. The quarantine path keeps
    only the receipt bytes (#6127). Writing those bytes back must not require
    the image map, and must not raise "host snapshot is invalid" over the
    original failure.
    """
    if not isinstance(saved, dict):
        raise ValueError("ChaosEngine host snapshot is invalid")
    images = saved.get("images")
    receipt = saved.get("receipt")
    raw = saved.get("raw")
    if isinstance(images, dict) and isinstance(receipt, dict) and isinstance(raw, bytes):
        try:
            controller.restore_snapshot(project, saved)
        except ValueError as error:
            # A pre-swap snapshot can miss paths the new core manages. Keep the
            # receipt bytes and let the original failure surface.
            if "host snapshot is invalid" not in str(error):
                raise
            path = project / ".chaos-engine-hosts.json"
            reject_link_or_reparse(path)
            path.write_bytes(raw)
        return
    if not isinstance(raw, bytes) or not raw:
        raise ValueError("ChaosEngine host snapshot is invalid")
    path = project / ".chaos-engine-hosts.json"
    reject_link_or_reparse(path)
    path.write_bytes(raw)


def _prior_host_receipt_image(path: Path) -> dict[str, object] | None:
    """Read the live host receipt before quarantine unlinks it (#6126).

    Compensation calls hosts.restore_snapshot, which requires both the parsed
    receipt and the exact bytes. A raw-only image raises
    "ChaosEngine host snapshot is invalid" and hides the original failure.
    """
    if not path.is_file() or is_link_or_reparse(path):
        return None
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    if not raw:
        return None
    image: dict[str, object] = {"raw": raw}
    try:
        receipt = json.loads(raw.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError):
        return image
    if isinstance(receipt, dict):
        image["receipt"] = receipt
    return image


def account_rollback_has_exact_prior_host_receipt(project: Path) -> bool:
    """True when account rollback can read an exact prior host receipt."""
    project = project.resolve()
    target = project / INSTALL_DIRECTORY
    backup = project / BACKUP_NAME
    host_receipt = project / ".chaos-engine-hosts.json"
    if not target.exists() or not backup.exists():
        return False
    if not host_receipt.exists() and not is_link_or_reparse(host_receipt):
        return False
    try:
        previous_commit = str(verify_install(backup)["source"]["commit"])
        receipt_controller = load_installed_controller(target, "hosts")
        previous_receipt = getattr(receipt_controller, "rollback_previous_receipt", None)
        if not callable(previous_receipt):
            return False
        raw = previous_receipt(project, previous_commit)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False
    return isinstance(raw, bytes)


def note_inexact_rollback_compensation(
    errors: list[BaseException],
    cleanup_error: BaseException,
    reporter,
    *,
    core_unchanged: bool,
) -> None:
    """Keep the new core when rollback failed before it swapped anything.

    Direct rollback() stays fail-closed. A missing-receipt error raised after
    the core directory changed is still a compensation failure.
    """
    if (
        core_unchanged
        and isinstance(cleanup_error, ValueError)
        and "no exact prior" in str(cleanup_error)
    ):
        if reporter is not None:
            reporter.trace("kept installed core; rollback has no exact prior receipt")
        return
    errors.append(cleanup_error)


def _reconcile_rollback_client_plugins(
    project: Path, host_controller: object
) -> bool:
    """Best-effort reconcile detected client plugins after core rollback (#241).

    Activates only when a detected client reports stale or drifted plugin state
    against the restored core so absent/already-synced clients leave prior host
    receipts byte-identical. Never raises so rollback stays fail-safe.
    """
    detect = getattr(host_controller, "detected_plugin_status", None)
    activate = getattr(host_controller, "activate_detected_plugins", None)
    if not callable(detect) or not callable(activate):
        return False
    try:
        client_plugins = detect(project)
    except Exception:  # nosec B110 - best-effort rollback plugin reconciliation
        return False
    if not isinstance(client_plugins, dict) or not client_plugins:
        return False
    needs_sync = False
    for item in client_plugins.values():
        if not isinstance(item, dict):
            continue
        plugin_state = item.get("plugin")
        plugins_map = item.get("plugins")
        if plugin_state == "stale":
            needs_sync = True
            break
        if isinstance(plugins_map, dict) and any(
            state == "stale" for state in plugins_map.values()
        ):
            needs_sync = True
            break
        if plugin_state == "healthy" and item.get("status") not in (None, "healthy"):
            needs_sync = True
            break
    if not needs_sync:
        return False
    try:
        activate(project)
    except Exception:  # nosec B110 - best-effort rollback plugin reconciliation
        return False
    return True


def rollback(  # noqa: MC0001 - cross-resource rollback is one journaled state machine.
    project: Path, _locked: bool = False, provisioner=None
) -> Path:
    project = project.resolve()
    target = project / INSTALL_DIRECTORY
    backup = project / BACKUP_NAME
    swap = project / f"{INSTALL_DIRECTORY}-rollback"
    if not _locked:
        with project_lock(project):
            _recover_transaction(project)
            pending = read_cross_rollback_journal(project)
            receipt_controller = None
            receipt_value = None
            if target.exists():
                verify_install(target)
                receipt_controller = load_installed_controller(target, "hosts")
                host_receipt_path = project / ".chaos-engine-hosts.json"
                if host_receipt_path.exists() or is_link_or_reparse(host_receipt_path):
                    receipt_value, _ = receipt_controller.read_receipt(project)
                    if pending is None and receipt_value.get("rollbackIntent") is not None:
                        pending = receipt_value["rollbackIntent"]
            if pending is None and (not target.exists() or not backup.exists()):
                return rollback(project, _locked=True)
            verify_install(target)
            verify_install(backup)
            host_receipt = project / ".chaos-engine-hosts.json"
            if not host_receipt.exists() and not is_link_or_reparse(host_receipt):
                return rollback(project, _locked=True)
            if pending is None:
                current_commit = str(verify_install(target)["source"]["commit"])
                previous_commit = str(verify_install(backup)["source"]["commit"])
                previous_dependencies = load_dependency_controller(backup)
                account_receipt_path = project / ".chaos-engine-dependencies.json"
                account_rollback = (
                    hasattr(previous_dependencies, "install_account_dependencies")
                    and account_receipt_path.is_file()
                )
                previous_receipt = getattr(
                    receipt_controller, "rollback_previous_receipt", None
                )
                if account_rollback:
                    if is_link_or_reparse(account_receipt_path):
                        raise ValueError(
                            "account rollback has no exact prior dependency receipt"
                        )
                    if not callable(previous_receipt):
                        raise ValueError("account rollback has no exact prior host receipt")
                    raw = previous_receipt(project, previous_commit)
                    if not isinstance(raw, bytes):
                        raise ValueError("account rollback has no exact prior host receipt")
                    previous_account_receipt = getattr(
                        receipt_controller, "rollback_previous_account_receipt", None
                    )
                    if not callable(previous_account_receipt):
                        raise ValueError(
                            "account rollback has no exact prior dependency receipt"
                        )
                    account_raw = previous_account_receipt(project, previous_commit)
                    if not isinstance(account_raw, bytes):
                        raise ValueError(
                            "account rollback has no exact prior dependency receipt"
                        )
                    previous_mempalace_state = getattr(
                        receipt_controller, "rollback_previous_mempalace_state", None
                    )
                    if not callable(previous_mempalace_state):
                        raise ValueError("account rollback has no prior MemPalace state image")
                    mempalace_state = previous_mempalace_state(project, previous_commit)
                    if not isinstance(mempalace_state, dict):
                        raise ValueError("account rollback has no prior MemPalace state image")
                    pending = {
                        "desiredCommit": previous_commit,
                        "priorCommit": current_commit,
                        "priorHostReceipt": raw,
                        "priorAccountReceipt": account_raw,
                        "priorMempalaceState": mempalace_state,
                    }
                else:
                    write_cross_rollback_journal(project, previous_commit, current_commit)
                    pending = {"desiredCommit": previous_commit, "priorCommit": current_commit}
            desired_commit = pending["desiredCommit"]
            prior_commit = pending["priorCommit"]
            target_commit = str(verify_install(target)["source"]["commit"])
            backup_commit = str(verify_install(backup)["source"]["commit"])
            if {target_commit, backup_commit} != {desired_commit, prior_commit}:
                raise ValueError("rollback trees do not match the recorded generations")
            host_controller = load_installed_controller(target, "hosts")
            host_receipt_value, _ = host_controller.read_receipt(project)
            host_commit = host_receipt_value.get("coreCommit")
            intent = host_receipt_value.get("rollbackIntent")
            if intent is None and target_commit == prior_commit and host_commit == prior_commit:
                host_controller.set_rollback_intent(project, desired_commit, prior_commit)
                host_receipt_value, _ = host_controller.read_receipt(project)
                intent = host_receipt_value.get("rollbackIntent")
            if intent != {"desiredCommit": desired_commit, "priorCommit": prior_commit}:
                raise ValueError("rollback state does not match the recorded phase")
            valid_phase = (
                target_commit == prior_commit and backup_commit == desired_commit and host_commit == prior_commit
            ) or (
                target_commit == desired_commit
                and backup_commit == prior_commit
                and host_commit in {prior_commit, desired_commit}
            )
            if not valid_phase:
                raise ValueError("rollback state does not match the recorded phase")
            generation_previous = None
            generation_pointer_already_published = False
            previous_specification_sha256 = None
            previous_core_sha256 = None
            current_dependencies = load_dependency_controller(target)
            desired_root = target if target_commit == desired_commit else backup
            previous_dependencies = load_dependency_controller(desired_root)
            account_receipt_path = project / ".chaos-engine-dependencies.json"
            previous_account_mode = (
                hasattr(previous_dependencies, "install_account_dependencies")
                and account_receipt_path.is_file()
            )
            if previous_account_mode and is_link_or_reparse(account_receipt_path):
                raise ValueError("account rollback has no exact prior dependency receipt")
            if (
                not previous_account_mode
                and (project / ".chaos-engine-runtime-current.json").is_file()
                and hasattr(current_dependencies, "validated_previous")
                and hasattr(previous_dependencies, "publish_pointer")
            ):
                previous_specification = previous_dependencies.load_specification(
                    desired_root / "dependencies.json"
                )
                previous_specification_sha256 = (
                    previous_dependencies.specification_digest(previous_specification)
                )
                previous_core_sha256 = file_sha256(desired_root / MANIFEST_NAME)
                pointer = current_dependencies.pointer_records(project)
                active_record = pointer["active"]
                if (
                    active_record["specificationSha256"]
                    == previous_specification_sha256
                    and active_record["coreSha256"] == previous_core_sha256
                ):
                    _, authenticated_pointer = current_dependencies.active_generation(
                        project,
                        expected_specification_sha256=previous_specification_sha256,
                        expected_core_sha256=previous_core_sha256,
                    )
                    if authenticated_pointer["active"] != active_record:
                        raise ValueError("dependency pointer changed during rollback recovery")
                    generation_previous = active_record
                    generation_pointer_already_published = True
                else:
                    generation_previous = current_dependencies.validated_previous(
                        project,
                        previous_specification_sha256,
                        previous_core_sha256,
                    )
            if target_commit != desired_commit:
                # The previous core rejects a receipt whose host map gained a route.
                # Restore that core's exact receipt before the tree swap loads it.
                prior_raw = pending.get("priorHostReceipt") if isinstance(pending, dict) else None
                if isinstance(prior_raw, bytes):
                    current_hosts = load_installed_controller(target, "hosts")
                    _current_receipt, current_raw = current_hosts.read_receipt(project)
                    if current_raw != prior_raw:
                        receipt_name = getattr(
                            current_hosts, "RECEIPT_NAME", ".chaos-engine-hosts.json"
                        )
                        current_hosts.atomic_write(
                            project, project / receipt_name, prior_raw, current_raw
                        )
                rollback(project, _locked=True)
            try:
                previous_hosts = load_installed_controller(target, "hosts")
                prior_host_receipt = pending.get("priorHostReceipt")
                prior_host_receipt_value = (
                    validate_prior_host_receipt(
                        project, previous_hosts, prior_host_receipt, desired_commit
                    )
                    if isinstance(prior_host_receipt, bytes)
                    else None
                )
                prior_account_receipt = pending.get("priorAccountReceipt")
                prior_account_receipt_value = (
                    prior_account_receipt
                    if isinstance(prior_account_receipt, bytes)
                    else None
                )
                if previous_account_mode and prior_account_receipt_value is None:
                    raise ValueError("account rollback has no exact prior dependency receipt")
                prior_mempalace_state = pending.get("priorMempalaceState")
                if previous_account_mode and not isinstance(prior_mempalace_state, dict):
                    raise ValueError("account rollback has no prior MemPalace state image")
                restored_prior_host_receipt = (
                    previous_account_mode and prior_host_receipt_value is not None
                )
                if restored_prior_host_receipt:
                    restore_candidate_mempalace_state(project, prior_mempalace_state)
                    _current_receipt, current_raw = previous_hosts.read_receipt(project)
                    current_images = previous_hosts.current_images(project)
                    prior_after = previous_hosts.decode_images(
                        _images_for_decode(
                            previous_hosts, project, prior_host_receipt_value["after"]
                        ),
                        nullable=True,
                    )
                    previous_hosts.reconcile(
                        project, prior_after, (current_images, prior_after)
                    )
                    if current_raw != prior_host_receipt:
                        receipt_name = getattr(
                            previous_hosts, "RECEIPT_NAME", ".chaos-engine-hosts.json"
                        )
                        previous_hosts.atomic_write(
                            project, project / receipt_name, prior_host_receipt, current_raw
                        )
                else:
                    desired_manifest = verify_install(target)
                    previous_hosts.install(
                        project,
                        core_commit=desired_commit,
                        capability_policy_digest=desired_manifest.get("capabilityPolicySha256"),
                        dependency_runtime=(
                            project / getattr(previous_dependencies, "GENERATIONS_NAME", ".chaos-engine-runtime-generations") / generation_previous["generationId"]
                            if generation_previous is not None else None
                        ),
                    )
                    restored_host_receipt, _ = previous_hosts.read_receipt(project)
                    if isinstance(restored_host_receipt.get("clientActivation"), dict):
                        previous_hosts.activate_detected_plugins(project)
                    if generation_previous is not None:
                        restored_host_receipt, restored_host_raw = previous_hosts.read_receipt(
                            project
                        )
                        previous_hosts.apply_hook_receipt(
                            restored_host_receipt,
                            previous_hosts.decode_images(
                                restored_host_receipt["before"], nullable=True
                            ),
                            previous_hosts.decode_images(
                                restored_host_receipt["after"], nullable=True
                            ),
                        )
                        previous_hosts.write_receipt(
                            project, restored_host_receipt, restored_host_raw
                        )
                previous_dependencies = load_dependency_controller(target)
                if previous_account_mode:
                    current_account_receipt = account_receipt_path.read_bytes()
                    previous_hosts.atomic_write(
                        project,
                        account_receipt_path,
                        prior_account_receipt_value,
                        current_account_receipt,
                    )
                    if account_receipt_path.read_bytes() != prior_account_receipt_value:
                        raise ValueError("account dependency receipt changed during rollback")
                if (
                    generation_previous is not None
                    and not generation_pointer_already_published
                ):
                    previous_dependencies.publish_pointer(
                        project,
                        generation_previous,
                        expected_specification_sha256=previous_specification_sha256,
                        expected_core_sha256=previous_core_sha256,
                    )
                elif (
                    not previous_account_mode
                    and (project / ".chaos-engine-runtime-current.json").is_file()
                ):
                    runtime = project / ".chaos-engine-runtime"
                    removed_newer_runtime = False
                    if not hasattr(previous_dependencies, "RUNTIME_CONTRACT_VERSION"):
                        removed_newer_runtime = not runtime.exists()
                        if runtime.exists():
                            current_dependencies = load_dependency_controller(backup)
                            current_receipt = current_dependencies.read_receipt(runtime)
                            ownership = current_receipt.get("ownership")
                            links = (
                                ownership.get("links", [])
                                if isinstance(ownership, dict)
                                else None
                            )
                            if links:
                                current_dependencies.remove(
                                    runtime,
                                    current_dependencies.load_specification(
                                        backup / "dependencies.json"
                                    ),
                                )
                                removed_newer_runtime = True
                    if not removed_newer_runtime:
                        repair = provisioner or previous_dependencies.repair
                        repair(
                            runtime,
                            previous_dependencies.load_specification(
                                target / "dependencies.json"
                            ),
                        )
            except BaseException:
                raise
            transaction_path = project / CROSS_ROLLBACK_JOURNAL_NAME
            journal_path = transaction_path / "journal.json"
            if journal_path.exists():
                journal_path.unlink()
            if transaction_path.exists():
                transaction_path.rmdir()
            if restored_prior_host_receipt:
                pass
            elif prior_host_receipt_value is not None:
                prior_after = previous_hosts.decode_images(
                    _images_for_decode(
                        previous_hosts, project, prior_host_receipt_value["after"]
                    ),
                    nullable=True,
                )
                if previous_hosts.current_images(project) == prior_after:
                    _, current_raw = previous_hosts.read_receipt(project)
                    previous_hosts.write_receipt(
                        project, prior_host_receipt_value, current_raw
                    )
                else:
                    previous_hosts.clear_rollback_intent(
                        project, desired_commit, prior_commit
                    )
            else:
                previous_hosts.clear_rollback_intent(project, desired_commit, prior_commit)
            _reconcile_rollback_client_plugins(project, previous_hosts)
            _emit_skills_integrity_manifest(target)
            _set_chaosskills_readonly(target, readonly=True)
            return target
    with (nullcontext() if _locked else project_lock(project)):
        _recover_transaction(project)
        if not target.exists() and backup.exists():
            verify_install(backup)
            backup.replace(target)
            return target
        current = verify_install(target)
        previous = verify_install(backup)
        require_absent(swap, "rollback scratch path")
        journal = write_journal(project, "rollback", str(previous["source"]["commit"]))  # type: ignore[index]
        target.replace(swap)
        try:
            backup.replace(target)
            swap.replace(backup)
        except BaseException:
            raise
        verify_install(target)
        verify_install(backup)
        journal.unlink()
        del current
    _emit_skills_integrity_manifest(target)
    _set_chaosskills_readonly(target, readonly=True)
    return target


def preserve_owned_edits(project: Path) -> list[str]:
    """Copy owned files whose bytes differ from the manifest into kept-edits.

    This reads files only. It does not import a controller.
    """
    project = Path(project)
    target = project / INSTALL_DIRECTORY
    manifest_path = target / MANIFEST_NAME
    if not manifest_path.is_file() or manifest_path.is_symlink():
        return []
    try:
        document = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return []
    files = document.get("files") if isinstance(document, dict) else None
    if not isinstance(files, dict):
        return []
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    kept: list[str] = []
    for rel, digest in files.items():
        if not isinstance(rel, str) or not isinstance(digest, str):
            continue
        path = target / rel
        if path.is_symlink() or not path.is_file():
            continue
        try:
            raw = path.read_bytes()
        except OSError:
            continue
        if hashlib.sha256(raw).hexdigest() == digest:
            continue
        destination = project / ".chaos-engine-state" / "kept-edits" / stamp / rel
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, destination)
        kept.append(rel)
    return kept


def verify_payload_report(project: Path) -> dict[str, object]:
    """Name every drifted payload path. Does not import project code."""
    project = Path(project).resolve()
    target = project / INSTALL_DIRECTORY
    manifest_path = target / MANIFEST_NAME
    if not manifest_path.is_file() or manifest_path.is_symlink():
        return {"status": "drift", "drifted": ["manifest.json"]}
    try:
        document = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {"status": "drift", "drifted": ["manifest.json"]}
    files = document.get("files") if isinstance(document, dict) else None
    if not isinstance(files, dict):
        return {"status": "drift", "drifted": ["manifest.json"]}
    drifted: list[str] = []
    seen: set[str] = set()
    for rel, digest in files.items():
        if not isinstance(rel, str) or not isinstance(digest, str):
            drifted.append(str(rel))
            continue
        if is_addon_receipt(PurePosixPath(rel)) or is_retro_export_file(PurePosixPath(rel)):
            seen.add(rel)
            continue
        seen.add(rel)
        path = target / rel
        if path.is_symlink() or not path.is_file():
            drifted.append(rel)
            continue
        try:
            raw = path.read_bytes()
        except OSError:
            drifted.append(rel)
            continue
        if hashlib.sha256(raw).hexdigest() != digest:
            drifted.append(rel)
    if target.is_dir():
        for path in sorted(target.rglob("*")):
            if path.is_symlink():
                rel = path.relative_to(target).as_posix()
                drifted.append(rel)
                continue
            if not path.is_file():
                continue
            rel = path.relative_to(target).as_posix()
            if rel in seen or rel == MANIFEST_NAME or rel.endswith(".pyc"):
                continue
            if "__pycache__" in PurePosixPath(rel).parts or rel == ".overlay-materialize.json":
                continue
            if is_generated_runtime_file(PurePosixPath(rel)):
                continue
            if is_addon_receipt(PurePosixPath(rel)) or is_retro_export_file(PurePosixPath(rel)):
                continue
            drifted.append(rel)
    names = sorted(set(drifted))
    return {"status": "ok" if not names else "drift", "drifted": names}


def restore_kept_edits(project: Path, stamp: str) -> dict[str, object]:
    if not re.fullmatch(r"[0-9]{8}T[0-9]{6}Z", stamp or ""):
        raise ValueError("edit stamp is invalid")
    project = Path(project).resolve()
    root = project / ".chaos-engine-state" / "kept-edits" / stamp
    if not root.is_dir() or root.is_symlink():
        raise ValueError(f"kept edits not found: {stamp}")
    copied: list[str] = []
    target = project / INSTALL_DIRECTORY
    _set_chaosskills_readonly(target, readonly=False)
    for path in sorted(root.rglob("*")):
        if path.is_symlink() or not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        if ".." in PurePosixPath(rel).parts:
            raise ValueError("unsafe kept edit")
        destination = target / rel
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, destination)
        copied.append(rel)
    _emit_skills_integrity_manifest(target)
    _set_chaosskills_readonly(target, readonly=True)
    return {"status": "restored", "stamp": stamp, "files": copied}


PRE_INSTALL_RECEIPT = ".chaos-engine-state/pre-install-bytes.json"
_RETAINED_STATE_PREFIXES = (".chaos-engine-state/mempalace/",)


def _planned_project_paths(project: Path) -> list[Path]:
    """Return project paths from the scoped install plan (never walks unrelated user trees)."""
    try:
        import runtime.install_backup as install_backup

        plan = install_backup.plan_install_changes(project, None, {"scope": "project"})
        candidates: list[Path] = []
        for entry in plan.entries:
            if entry.scope != "project" or entry.kind in {"git-config", "registry", "scheduled-job"}:
                continue
            target = project / entry.path if not Path(entry.path).is_absolute() else Path(entry.path)
            candidates.append(target)
        for extra_rel in (".chaos-engine-runtime.lock", ".chaos-engine-install.lock", ".chaos-engine-state/install-manifest.json", ".chaos-engine-state/upgrade-report.md"):
            extra_target = project / extra_rel
            if extra_target not in candidates:
                candidates.append(extra_target)
        return candidates
    except Exception:
        from runtime.hosts import managed_paths

        return [project / rel for rel in (*managed_paths(), ".chaos-engine", ".chaos-engine-hosts.json", ".chaos-engine-dependencies.json", ".chaos-engine-runtime.lock", ".chaos-engine-install.lock")]


def _install_directories(project: Path) -> set[str]:
    """Relative planned directories that exist now, excluding git's private tree."""
    directories: set[str] = set()
    for target in _planned_project_paths(project):
        if target.is_dir() and not target.is_symlink():
            try:
                rel = target.relative_to(project).as_posix()
                if rel != ".git" and not rel.startswith(".git/"):
                    directories.add(rel)
            except ValueError:
                pass
        parent = target.parent
        while parent != project and parent != parent.parent:
            if parent.is_dir() and not parent.is_symlink():
                try:
                    rel = parent.relative_to(project).as_posix()
                    if rel != ".git" and not rel.startswith(".git/"):
                        directories.add(rel)
                except ValueError:
                    break
            parent = parent.parent
    return directories


def _install_snapshot(project: Path) -> dict[str, bytes]:
    """Bytes of planned project files before an interactive install (scoped, never whole-tree)."""
    snapshot: dict[str, bytes] = {}
    for target in _planned_project_paths(project):
        if not target.exists() or target.is_symlink():
            continue
        files = [target] if target.is_file() else [p for p in sorted(target.rglob("*")) if p.is_file() and not p.is_symlink()]
        for path in files:
            try:
                relative = path.relative_to(project).as_posix()
            except ValueError:
                continue
            if relative == ".git" or relative.startswith(".git/"):
                continue
            if relative.startswith(_RETAINED_STATE_PREFIXES) or relative == "mempalace.yaml":
                continue
            snapshot[relative] = path.read_bytes()
    return snapshot


def _write_pre_install_receipt(
    project: Path, before: dict[str, bytes], before_dirs: set[str] | None = None
) -> None:
    """Record exactly what the installer created and which bytes it replaced."""
    after = _install_snapshot(project)
    created_dirs = _install_directories(project) - (before_dirs or set())
    payload = {
        "schemaVersion": 1,
        "created": sorted(set(after) - set(before)),
        "created_dirs": sorted(created_dirs),
        "changed": {
            relative: base64.b64encode(before[relative]).decode("ascii")
            for relative in sorted(before)
            if relative in after and before[relative] != after[relative]
        },
    }
    receipt = project / PRE_INSTALL_RECEIPT
    receipt.parent.mkdir(parents=True, exist_ok=True)
    receipt.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _settle_user_overlay(project: Path) -> None:
    """Create a missing user overlay skeleton and run best-effort org-hub sync."""
    import runtime.user_overlay as user_overlay

    user_overlay.settle(project)
    try:
        import runtime.org_lessons as org_lessons

        org_lessons.sync_on_upgrade(project)
    except Exception:  # noqa: BLE001 - best-effort sync never blocks install/upgrade
        pass


def _overlay_restore_skip(project: Path, relative: object) -> bool:
    import runtime.user_overlay as user_overlay

    return user_overlay.is_overlay_relative(project, str(relative))


def _restore_pre_install_bytes(project: Path) -> None:
    """Undo only the files this installer created or rewrote, then drop the receipt."""
    receipt = project / PRE_INSTALL_RECEIPT
    if not receipt.is_file() or receipt.is_symlink():
        return
    try:
        payload = json.loads(receipt.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    changed = payload.get("changed") or {}
    if isinstance(changed, dict):
        for relative, encoded in changed.items():
            if _overlay_restore_skip(project, relative):
                continue
            target = project / str(relative)
            if target.is_file() and not target.is_symlink() and isinstance(encoded, str):
                target.write_bytes(base64.b64decode(encoded))
    created = payload.get("created") or []
    if isinstance(created, list):
        for relative in created:
            if _overlay_restore_skip(project, relative):
                continue
            target = project / str(relative)
            with contextlib.suppress(OSError):
                if target.is_file() or target.is_symlink():
                    target.unlink()
    created_dirs = payload.get("created_dirs") or []
    if isinstance(created_dirs, list):
        managed_dirs = {
            name for name in created_dirs
            if name == ".chaos-engine-state" or str(name).startswith(".chaos-engine-state/")
        }
        for directory in sorted(managed_dirs, key=lambda name: str(name).count("/"), reverse=True):
            candidate = project / str(directory)
            for path in sorted(candidate.rglob("*")) if candidate.is_dir() else ():
                with contextlib.suppress(OSError):
                    if path.is_file() or path.is_symlink():
                        path.unlink()
            with contextlib.suppress(OSError):
                if candidate.is_dir() and not any(candidate.iterdir()):
                    candidate.rmdir()
    with contextlib.suppress(OSError):
        receipt.unlink()


def uninstall(
    project: Path,
    expected_commit: str | None = None,
    _locked: bool = False,
    *,
    allow_content_edits: bool = False,
    restore_project_bytes: bool = True,
) -> None:
    project = project.resolve()
    target = project / INSTALL_DIRECTORY
    backup = project / BACKUP_NAME
    archive = project / UNINSTALL_ARCHIVE_NAME
    removed = project / UNINSTALL_CURRENT_NAME
    old_backup = project / UNINSTALL_OLD_BACKUP_NAME
    with (nullcontext() if _locked else project_lock(project)):
        _recover_transaction(project)
        if not target.exists():
            if backup.exists():
                verify_install(backup)
            if restore_project_bytes:
                _restore_pre_install_bytes(project)
            _uninstall_store_schedule(project)
            return
        preserve_owned_edits(project)
        manifest = _manifest_for_removal(target, allow_content_edits=allow_content_edits)
        if expected_commit is not None and manifest["source"]["commit"] != expected_commit:  # type: ignore[index]
            raise RuntimeError("installed ChaosEngine changed before uninstall commit")
        require_absent(archive, "uninstall recovery archive")
        require_absent(
            archive.with_suffix(archive.suffix + ".tmp"),
            "uninstall recovery archive scratch path",
        )
        require_absent(removed, "uninstall current-tree path")
        require_absent(old_backup, "uninstall old-backup path")
        if backup.exists():
            verify_install(backup)
        if allow_content_edits:
            _ce_safe_rmtree(target)
            if backup.exists():
                backup.replace(old_backup)
                _ce_safe_rmtree(old_backup)
            if restore_project_bytes:
                _restore_pre_install_bytes(project)
            _uninstall_store_schedule(project)
            return
        journal = write_journal(project, "uninstall", str(manifest["source"]["commit"]))  # type: ignore[index]
        target.replace(removed)
        verify_install(removed)
        archive_install(removed, archive)
        if backup.exists():
            backup.replace(old_backup)
        try:
            _ce_safe_rmtree(removed)
        except BaseException:
            if not target.exists():
                restore_archive(archive, target)
            if old_backup.exists() and not backup.exists():
                old_backup.replace(backup)
            raise
        if old_backup.exists():
            _ce_safe_rmtree(old_backup)
        archive.unlink()
        journal.unlink()
        if restore_project_bytes:
            _restore_pre_install_bytes(project)
        _uninstall_store_schedule(project)


def preflight_uninstall(project: Path, *, allow_content_edits: bool = False) -> None:
    project = project.resolve()
    target = project / INSTALL_DIRECTORY
    if not target.exists():
        return
    _manifest_for_removal(target, allow_content_edits=allow_content_edits)
    require_absent(project / UNINSTALL_ARCHIVE_NAME, "uninstall recovery archive")
    archive = project / UNINSTALL_ARCHIVE_NAME
    require_absent(
        archive.with_suffix(archive.suffix + ".tmp"),
        "uninstall recovery archive scratch path",
    )
    require_absent(project / UNINSTALL_CURRENT_NAME, "uninstall current-tree path")
    require_absent(project / UNINSTALL_OLD_BACKUP_NAME, "uninstall old-backup path")


def load_installed_controller(installed_root: Path, name: str):
    path = runtime_module(installed_root, f"{name}.py")
    return types.SimpleNamespace(**runpy.run_path(str(path)))


def load_source_controller(name: str):
    """Load a sibling runtime module from this source tree, not an installed overlay."""
    path = runtime_module(checkout_root(), f"{name}.py")
    return types.SimpleNamespace(**runpy.run_path(str(path)))
