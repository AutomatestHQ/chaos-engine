from __future__ import annotations
def _crosscheck_dispatch_ownership(
    ownership: dict[str, object], records: dict[str, dict[str, object]]
) -> None:
    files = ownership.get("files")
    links = ownership.get("links")
    if not isinstance(files, dict) or not valid_link_records(links):
        raise ValueError("dependency sealed ownership files are invalid")
    for name, record in records.items():
        dispatch = record["dispatch"]
        kind = dispatch["kind"]
        if kind == "python":
            path = dispatch.get("interpreterTarget", dispatch["interpreter"])
            digest = dispatch["interpreterSha256"]
            if "interpreterTarget" in dispatch and not any(
                link.get("path") == dispatch["interpreter"]
                and link.get("target") == dispatch["interpreterLinkTarget"]
                for link in links
            ):
                raise ValueError(f"dependency dispatch ownership link drift detected: {name}")
        elif kind == "node":
            path, digest = dispatch["executable"], dispatch["executableSha256"]
        elif kind == "npm":
            path, digest = dispatch["script"], dispatch["scriptSha256"]
        else:
            path, digest = dispatch["path"], dispatch["sha256"]
        if files.get(path) != digest:
            raise ValueError(f"dependency dispatch ownership digest drift detected: {name}")


def _install_candidate_payload(
    project: Path,
    generation: Path,
    transaction: Path,
    specification: dict[str, object],
    core_sha256: str,
    generation_name: str,
    command_runner,
    validate_holds,
    checked_at: datetime,
    confirmer=None,
) -> dict[str, str]:
    environment = generation_environment(generation, transaction)
    completed: dict[str, list[str]] = {}
    for tool, commands in generation_install_plan(generation, specification).items():
        completed[tool] = []
        for command in commands:
            if confirmer is not None:
                package = next((item for item in reversed(command) if not item.startswith("-")), tool)
                confirmer(f"Install {tool} package {package}")
            validate_holds()
            try:
                result = command_runner(command, environment)
            except (OSError, subprocess.SubprocessError) as error:
                raise RuntimeError(
                    f"{tool} install command failed: {command[0]}{_command_failure_suffix(error)}"
                ) from error
            validate_holds()
            completed[tool].append((result.stdout or result.stderr).strip())
    canonicalize_runtime_links(generation)
    records = _generation_dispatches(generation)
    for name, arguments in {
        "uv": ["--version"],
        "mempalace": ["--version"],
        "mempalace-mcp": ["--help"],
        "graphify": ["--version"],
        "memory": ["--help"],
        "memory-mcp": ["--help"],
    }.items():
        validate_holds()
        try:
            result = command_runner(
                dispatch_command(generation, {"tools": records}, name, arguments),
                environment,
            )
        except (OSError, subprocess.SubprocessError) as error:
            raise RuntimeError(
                f"{name} entrypoint probe failed: {_command_failure_suffix(error)}"
            ) from error
        validate_holds()
        _verify_dispatch_set(generation, records)
        records[name]["resolved"] = (result.stdout or result.stderr).strip()
    ownership = sealed_ownership_record(generation)
    _crosscheck_dispatch_ownership(ownership, records)
    receipt: dict[str, object] = {
        "schemaVersion": 3,
        "runtimeContractVersion": 4,
        "checkedAt": checked_at.isoformat(),
        "specificationSha256": specification_digest(specification),
        "coreSha256": core_sha256,
        "environment": {
            key: (
                value
                if key in {"UV_LINK_MODE", "PIP_NO_CACHE_DIR", "PYTHONDONTWRITEBYTECODE"}
                else Path(value).relative_to(generation).as_posix()
            )
            for key, value in environment.items()
            if key
            not in {"UV_CACHE_DIR", "UV_TOOL_BIN_DIR", "UV_PYTHON_BIN_DIR", "NPM_CONFIG_CACHE"}
        },
        "installed": completed,
        "runtimes": {
            name: {
                "version": specification["runtimes"][name]["version"],  # type: ignore[index]
                "platform": platform_key(),
                **select_runtime_artifact(specification, name),
            }
            for name in ("uv", "node")
        },
        "tools": records,
        "ownership": ownership,
    }
    receipt["receiptIntegritySha256"] = json_integrity(receipt)
    receipt_path = generation / RECEIPT_NAME
    receipt_path.write_text(
        json.dumps(receipt, sort_keys=True, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
    record = {
        "generationId": generation_name,
        "specificationSha256": specification_digest(specification),
        "coreSha256": core_sha256,
        "receiptSha256": sha256(receipt_path),
    }
    _validate_selected_generation(
        project,
        record,
        record["specificationSha256"],
        core_sha256,
        verify_installed_core=True,
    )
    return record


def _cleanup_candidate_paths(removals, holds: ExitStack, failed: bool) -> None:
    try:
        if os.name != "nt":
            try:
                for _, name, parent_hold, child_hold, identity in removals:
                    if identity is None or parent_hold is None:
                        continue
                    opened_here = None
                    if child_hold is None:
                        descriptor = os.open(
                            name,
                            os.O_RDONLY
                            | getattr(os, "O_DIRECTORY", 0)
                            | getattr(os, "O_NOFOLLOW", 0),
                            dir_fd=parent_hold[0],
                        )
                        state = os.fstat(descriptor)
                        child_hold = (descriptor, (state.st_dev, state.st_ino))
                        opened_here = descriptor
                    try:
                        _delete_held_child(parent_hold, name, child_hold, identity)
                    finally:
                        if opened_here is not None:
                            os.close(opened_here)
            finally:
                holds.close()
        else:
            holds.close()
            for path, _, _, _, identity in removals:
                if identity is not None:
                    _delete_windows_tree(path, identity)
    except Exception:
        if not failed:
            raise


def prepare_candidate(
    project: Path,
    specification: dict[str, object],
    core_sha256: str,
    *,
    runner=None,
    now: datetime | None = None,
    generation_id: str | None = None,
    transaction_id: str | None = None,
    reporter=None,
    confirmer=None,
) -> dict[str, str]:
    """Build once at the final path with held no-follow identities."""
    project = _trusted_root(project.absolute(), "project")
    command_runner = runner or run_command
    generation_name = generation_id or secrets.token_hex(16)
    transaction_name = transaction_id or secrets.token_hex(16)
    if HEX_ID.fullmatch(generation_name) is None or HEX_ID.fullmatch(transaction_name) is None:
        raise ValueError("dependency generation or transaction identifier is invalid")
    if HEX_DIGEST.fullmatch(core_sha256) is None:
        raise ValueError("dependency core digest is invalid")
    core = _read_regular_relative(
        project, ".chaos-engine/manifest.json", "installed core manifest", MAX_CONTROL_BYTES
    )
    if hashlib.sha256(core).hexdigest() != core_sha256:
        raise ValueError("dependency installed core digest drift detected")
    generations = project / GENERATIONS_NAME
    transactions = project / ".chaos-engine-runtime-transactions"
    generation = generations / generation_name
    transaction = transactions / transaction_name
    holds = ExitStack()
    created_generation: tuple[int, int] | None = None
    created_transaction: tuple[int, int] | None = None
    generation_hold = None
    transaction_hold = None
    candidate_hold = None
    candidate_transaction_hold = None
    succeeded = False
    try:
        project_hold = holds.enter_context(_hold_directory(project, "project"))
        project_descriptor = project_hold[0]
        container_holds = []
        for path in (generations, transactions):
            if os.name != "nt" and project_descriptor is not None:
                try:
                    os.mkdir(path.name, dir_fd=project_descriptor)
                except FileExistsError:
                    # Re-entry authenticates the existing directory immediately below.
                    pass
                expected = os.stat(
                    path.name, dir_fd=project_descriptor, follow_symlinks=False
                )
            else:
                path.mkdir(exist_ok=True)
                expected = os.stat(path, follow_symlinks=False)
            held = holds.enter_context(_hold_directory(path, path.name))
            if held[1] != (expected.st_dev, expected.st_ino):
                raise ValueError("dependency container identity changed during open")
            container_holds.append((path, held, path.name))
        generation_hold = container_holds[0][1]
        transaction_hold = container_holds[1][1]
        if os.name != "nt":
            os.mkdir(generation_name, dir_fd=generation_hold[0])
            created = os.stat(
                generation_name, dir_fd=generation_hold[0], follow_symlinks=False
            )
            created_generation = (created.st_dev, created.st_ino)
            os.mkdir(transaction_name, dir_fd=transaction_hold[0])
            created = os.stat(
                transaction_name, dir_fd=transaction_hold[0], follow_symlinks=False
            )
            created_transaction = (created.st_dev, created.st_ino)
        else:
            generation.mkdir()
            created = os.stat(generation, follow_symlinks=False)
            created_generation = (created.st_dev, created.st_ino)
            transaction.mkdir()
            created = os.stat(transaction, follow_symlinks=False)
            created_transaction = (created.st_dev, created.st_ino)
        candidate_hold = holds.enter_context(
            _hold_directory(generation, "candidate generation")
        )
        candidate_transaction_hold = holds.enter_context(
            _hold_directory(transaction, "candidate transaction")
        )
        if candidate_hold[1] != created_generation or candidate_transaction_hold[1] != created_transaction:
            raise ValueError("dependency candidate identity changed during open")
        held_paths = [
            (project, project_hold, "project"),
            *container_holds,
            (generation, candidate_hold, "candidate generation"),
            (transaction, candidate_transaction_hold, "candidate transaction"),
        ]

        def validate_holds() -> None:
            for path, held, label in held_paths:
                _assert_held_directory(path, held, label)

        if runner is None:
            provision_generation_runtimes(
                generation, transaction, specification, reporter=reporter,
                confirmer=confirmer,
            )
            validate_holds()

        result = _install_candidate_payload(
            project,
            generation,
            transaction,
            specification,
            core_sha256,
            generation_name,
            command_runner,
            validate_holds,
            now or datetime.now(timezone.utc),
            confirmer=confirmer,
        )
        succeeded = True
        return result
    finally:
        failed = not succeeded
        removals = (
            (
                transaction,
                transaction_name,
                transaction_hold,
                candidate_transaction_hold,
                created_transaction,
            ),
            (
                generation,
                generation_name,
                generation_hold,
                candidate_hold,
                created_generation if failed else None,
            ),
        )
        _cleanup_candidate_paths(removals, holds, failed)


def unlink_owned_marker(path: Path, identity: tuple[int, int]) -> None:
    if is_link_or_reparse(path):
        raise ValueError("dependency build marker ownership drift detected")
    scratch = path.with_name(f"{path.name}{BUILD_MARKER_OWNED_SUFFIX}")
    if scratch.exists() or is_link_or_reparse(scratch):
        raise ValueError(f"dependency build marker scratch collision: {scratch}")
    path.replace(scratch)
    try:
        named = os.stat(scratch, follow_symlinks=False)
        if (named.st_dev, named.st_ino) != identity:
            raise ValueError("dependency build marker ownership drift detected")
        if scratch.read_text(encoding="utf-8") != BUILD_MARKER_MAGIC:
            raise ValueError("dependency build marker ownership drift detected")
        scratch.unlink()
    except (Exception, KeyboardInterrupt, SystemExit):
        if scratch.exists() and not path.exists():
            scratch.replace(path)
        raise


def specification_digest(specification: dict[str, object]) -> str:
    tool_specification = {key: value for key, value in specification.items() if key != "components"}
    encoded = json.dumps(tool_specification, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def capability_policy_digest(specification: dict[str, object]) -> str:
    components = specification.get("components")
    if not isinstance(components, dict):
        raise ValueError("dependency capability policy is missing or invalid")
    encoded = json.dumps(components, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def is_generated_python_cache(relative: str, *, directory: bool = False) -> bool:
    parts = relative.split("/")
    if directory:
        return bool(parts) and parts[-1] == "__pycache__"
    return len(parts) >= 2 and parts[-2] == "__pycache__" and parts[-1].endswith(".pyc")


def ownership_digest(
    files: dict[str, str], links: list[dict[str, str]] | None = None
) -> str:
    digest = hashlib.sha256()
    for relative, file_digest in sorted(files.items()):
        digest.update(relative.encode())
        digest.update(b"\0")
        digest.update(bytes.fromhex(file_digest))
    for link in sorted(links or [], key=lambda item: item["path"]):
        digest.update(b"link\0")
        digest.update(link["path"].encode())
        digest.update(b"\0")
        digest.update(link["target"].encode())
        digest.update(b"\0")
        digest.update(str(link.get("type", "symlink")).encode())
        digest.update(b"\0")
        digest.update(str(link.get("tag", "")).encode())
    return digest.hexdigest()


def valid_link_records(value: object) -> bool:
    return isinstance(value, list) and all(
        isinstance(link, dict)
        and set(link) in (
            {"path", "target"},
            {"path", "target", "type", "tag"},
        )
        and isinstance(link["path"], str)
        and isinstance(link["target"], str)
        and (
            set(link) == {"path", "target"}
            or (link["type"] == "junction" and link["tag"] == "0xa0000003")
        )
        for link in value
    )


def _lexical_path(path: Path) -> Path:
    value = os.path.abspath(path)
    if os.name == "nt" and value.startswith("\\\\?\\UNC\\"):
        value = f"\\\\{value[8:]}"
    elif os.name == "nt" and value.startswith("\\\\?\\"):
        value = value[4:]
    return Path(value)


def _windows_uv_junction_record(runtime: Path, path: Path) -> dict[str, str]:
    if os.name != "nt":
        raise ValueError("dependency runtime contains an unsupported reparse point")
    relative = path.relative_to(runtime).as_posix()
    alias = WINDOWS_UV_ALIAS.fullmatch(relative)
    state = os.lstat(path)
    if alias is None or getattr(state, "st_reparse_tag", 0) != WINDOWS_UV_JUNCTION_TAG:
        raise ValueError(f"dependency runtime contains an unsupported reparse point: {relative}")
    try:
        target = _lexical_path(Path(os.readlink(path)))
    except OSError as error:
        raise ValueError(f"dependency runtime junction is unreadable: {relative}") from error
    root = _lexical_path(runtime)
    if not target.is_relative_to(root) or target.parent != _lexical_path(path.parent):
        raise ValueError(f"dependency runtime junction escapes the runtime: {relative}")
    expected = re.fullmatch(
        rf"cpython-{re.escape(alias.group('version'))}\.\d+-windows-"
        rf"{re.escape(alias.group('arch'))}-none",
        target.name,
    )
    if expected is None or is_link_or_reparse(target) or not target.is_dir():
        raise ValueError(f"dependency runtime junction target is invalid: {relative}")
    return {
        "path": relative,
        "target": target.relative_to(root).as_posix(),
        "type": "junction",
        "tag": "0xa0000003",
    }


def _managed_link_target(
    runtime: Path, path: Path, active: set[Path] | None = None
) -> Path:
    root = _lexical_path(runtime)
    candidate = _lexical_path(path)
    if not candidate.is_relative_to(root):
        raise ValueError(f"dependency runtime link escapes the runtime: {path}")
    seen = active or set()
    current = root
    for part in candidate.relative_to(root).parts:
        current /= part
        if current.is_symlink():
            identity = _lexical_path(current)
            if identity in seen:
                raise ValueError(f"dependency runtime link cycle detected: {path}")
            raw_target = Path(os.readlink(current))
            target = _lexical_path(
                raw_target if raw_target.is_absolute() else current.parent / raw_target
            )
            if not target.is_relative_to(root):
                raise ValueError(f"dependency runtime link escapes the runtime: {current}")
            current = _managed_link_target(root, target, seen | {identity})
        elif is_link_or_reparse(current):
            raise ValueError(f"dependency runtime contains an unsupported reparse point: {current}")
        elif not current.exists():
            raise DanglingRuntimeLink(f"dependency runtime link is dangling: {path}")
    return current


def canonicalize_runtime_links(runtime: Path) -> None:
    """Validate every managed link, then rewrite safe targets for relocation."""
    runtime = _lexical_path(runtime)
    links: list[tuple[Path, str, Path]] = []
    for path in runtime_entries(runtime):
        if path.is_symlink():
            resolved = _managed_link_target(runtime, path)
            raw = Path(os.readlink(path))
            immediate = _lexical_path(raw if raw.is_absolute() else path.parent / raw)
            relative = os.path.relpath(immediate, path.parent)
            links.append((path, relative, resolved))
        elif is_link_or_reparse(path):
            _windows_uv_junction_record(runtime, path)
    for path, target, resolved in links:
        if os.readlink(path) == target:
            continue
        path.unlink()
        path.symlink_to(target, target_is_directory=resolved.is_dir())
    for path, _, _ in links:
        _managed_link_target(runtime, path)


def normalized_ownership_record(ownership: object) -> object:
    if not isinstance(ownership, dict):
        return ownership
    directories = ownership.get("directories")
    files = ownership.get("files")
    if (
        not isinstance(directories, list)
        or not all(isinstance(path, str) for path in directories)
        or not isinstance(files, dict)
        or not all(isinstance(path, str) and isinstance(digest, str) for path, digest in files.items())
    ):
        return ownership
    normalized = dict(ownership)
    links = ownership.get("links", [])
    if not valid_link_records(links):
        return ownership
    normalized["directories"] = [
        path for path in directories if not is_generated_python_cache(path, directory=True)
    ]
    normalized_files = {
        path: digest
        for path, digest in files.items()
        if not is_generated_python_cache(path)
    }
    normalized["files"] = normalized_files
    normalized["links"] = links
    normalized["sha256"] = ownership_digest(normalized_files, links)
    return normalized


def ownership_record(
    runtime: Path, expected_links: dict[str, str] | None = None
) -> dict[str, object]:
    if is_link_or_reparse(runtime):
        raise ValueError(f"dependency runtime is a link or reparse point: {runtime}")
    files: dict[str, str] = {}
    directories: list[str] = []
    links: list[dict[str, str]] = []
    for path in runtime_entries(runtime):
        relative = path.relative_to(runtime).as_posix()
        if path.is_symlink():
            target = os.readlink(path)
            if Path(target).is_absolute():
                raise ValueError(f"dependency runtime link target is not relative: {relative}")
            try:
                _managed_link_target(runtime, path)
            except DanglingRuntimeLink:
                if expected_links is None or expected_links.get(relative) != target:
                    raise
            links.append({"path": relative, "target": target})
        elif is_link_or_reparse(path):
            links.append(_windows_uv_junction_record(runtime, path))
        elif path.is_dir():
            if not is_generated_python_cache(relative, directory=True):
                directories.append(relative)
        elif path.is_file() and relative != RECEIPT_NAME:
            if not is_generated_python_cache(relative):
                files[relative] = sha256(path)
    return {
        "directories": directories,
        "files": files,
        "links": links,
        "sha256": ownership_digest(files, links),
    }


def _identity_from_stat(value) -> dict[str, int]:
    return {
        "size": value.st_size,
        "mtimeNs": value.st_mtime_ns,
        "ctimeNs": value.st_ctime_ns,
        "mode": value.st_mode,
        "device": value.st_dev,
        "inode": value.st_ino,
    }


def _file_identity(path: Path) -> dict[str, int]:
    return _identity_from_stat(os.stat(path, follow_symlinks=False))


def sealed_ownership_record(runtime: Path) -> dict[str, object]:
    if is_link_or_reparse(runtime):
        raise ValueError(f"dependency runtime is a link or reparse point: {runtime}")
    files: dict[str, str] = {}
    identities: dict[str, dict[str, int]] = {}
    directories: list[str] = []
    links: list[dict[str, str]] = []
    for path in runtime_entries(runtime):
        relative = path.relative_to(runtime).as_posix()
        if path.is_symlink():
            target = os.readlink(path)
            if Path(target).is_absolute():
                raise ValueError(f"dependency runtime link target is not relative: {relative}")
            _managed_link_target(runtime, path)
            links.append({"path": relative, "target": target})
        elif is_link_or_reparse(path):
            links.append(_windows_uv_junction_record(runtime, path))
        elif path.is_dir():
            if not is_generated_python_cache(relative, directory=True):
                directories.append(relative)
        elif path.is_file() and relative != RECEIPT_NAME:
            if not is_generated_python_cache(relative):
                digest, identity = _capture_regular_relative(
                    runtime, relative, f"sealed generation file {relative}"
                )
                files[relative] = digest
                identities[relative] = identity
    return {
        "directories": directories,
        "files": files,
        "links": links,
        "sha256": ownership_digest(files, links),
        "identities": identities,
    }


def verify_sealed_ownership(
    runtime: Path, expected: object, *, full: bool = False
) -> None:
    if not isinstance(expected, dict):
        raise ValueError("dependency sealed generation ownership is invalid")
    files = expected.get("files")
    identities = expected.get("identities")
    directories = expected.get("directories")
    links = expected.get("links")
    if (
        not isinstance(files, dict)
        or not isinstance(identities, dict)
        or set(files) != set(identities)
        or not isinstance(directories, list)
        or not valid_link_records(links)
    ):
        raise ValueError("dependency sealed generation ownership is invalid")
    actual_files: set[str] = set()
    actual_directories: list[str] = []
    actual_links: list[dict[str, str]] = []
    for path in runtime_entries(runtime):
        relative = path.relative_to(runtime).as_posix()
        if path.is_symlink():
            target = os.readlink(path)
            _managed_link_target(runtime, path)
            actual_links.append({"path": relative, "target": target})
        elif is_link_or_reparse(path):
            actual_links.append(_windows_uv_junction_record(runtime, path))
        elif path.is_dir() and not is_generated_python_cache(relative, directory=True):
            actual_directories.append(relative)
        elif path.is_file() and relative != RECEIPT_NAME and not is_generated_python_cache(relative):
            actual_files.add(relative)
    if (
        actual_directories != directories
        or actual_links != links
        or actual_files != set(files)
    ):
        raise ValueError("dependency sealed generation contains unexpected or missing content")
    for relative, expected_identity in identities.items():
        if not isinstance(expected_identity, dict):
            raise ValueError("dependency sealed generation identity is invalid")
        current = _file_identity(runtime / relative)
        if not full and os.name != "nt" and current == expected_identity:
            continue
        digest, captured = _capture_regular_relative(
            runtime,
            relative,
            f"sealed generation file {relative}",
            current["size"],
        )
        immutable = {"size", "mode", "device", "inode"}
        if any(captured.get(key) != expected_identity.get(key) for key in immutable):
            raise ValueError("dependency sealed generation identity drift detected")
        if digest != files[relative]:
            raise ValueError("dependency sealed generation content drift detected")


def _capture_removal_files(
    generation: Path, files: dict, identities: dict
) -> dict[str, dict[str, int]]:
    captured: dict[str, dict[str, int]] = {}
    for relative, expected_digest in files.items():
        expected_identity = identities.get(relative)
        if not isinstance(relative, str) or not isinstance(expected_identity, dict):
            raise ValueError("dependency sealed generation ownership is invalid")
        digest, identity = _capture_regular_relative(
            generation,
            relative,
            f"sealed generation removal file {relative}",
            expected_identity.get("size"),
        )
        immutable = {"size", "mode", "device", "inode"}
        if digest != expected_digest or any(
            identity.get(key) != expected_identity.get(key) for key in immutable
        ):
            raise ValueError("dependency sealed generation changed before removal")
        captured[relative] = identity
    return captured


def _validate_removal_links(generation: Path, links: list[dict[str, str]]) -> None:
    for link in links:
        relative = str(link["path"])
        path = generation / relative
        if path.is_symlink():
            if os.readlink(path) != link["target"]:
                raise ValueError("dependency sealed generation link changed before removal")
            _managed_link_target(generation, path)
        elif is_link_or_reparse(path):
            if _windows_uv_junction_record(generation, path) != link:
                raise ValueError("dependency sealed generation link changed before removal")
        else:
            raise ValueError("dependency sealed generation link is missing before removal")


def _remove_captured_files(
    generation: Path, captured: dict[str, dict[str, int]]
) -> None:
    for relative, identity in captured.items():
        path = generation / relative
        current = _file_identity(path)
        if any(current.get(key) != identity.get(key) for key in ("size", "device", "inode")):
            raise ValueError("dependency sealed generation changed during removal")
        path.unlink()


def _remove_owned_links(generation: Path, links: list[dict[str, str]]) -> None:
    for link in sorted(links, key=lambda item: str(item["path"]), reverse=True):
        path = generation / str(link["path"])
        if path.is_symlink():
            path.unlink()
        else:
            path.rmdir()


def _remove_generated_caches(generation: Path) -> set[str]:
    generated_directories: set[str] = set()
    for path in reversed(runtime_entries(generation)):
        relative = path.relative_to(generation).as_posix()
        if is_link_or_reparse(path):
            continue
        if path.is_file() and is_generated_python_cache(relative):
            path.unlink()
        elif path.is_dir() and is_generated_python_cache(relative, directory=True):
            generated_directories.add(relative)
    return generated_directories


def _remove_empty_directories(generation: Path, directories: set[str]) -> bool:
    for relative in sorted(
        directories, key=lambda value: (value.count("/"), value), reverse=True
    ):
        path = generation / relative
        if path.is_dir() and not is_link_or_reparse(path):
            try:
                path.rmdir()
            except OSError as error:
                if error.errno not in {errno.ENOTEMPTY, errno.EEXIST}:
                    raise
    try:
        generation.rmdir()
    except OSError as error:
        if error.errno not in {errno.ENOTEMPTY, errno.EEXIST}:
            raise
        return False
    return True


def _remove_sealed_generation_contents(
    generation: Path,
    ownership: dict[str, object],
    receipt_sha256: str,
) -> bool:
    """Remove only receipt-owned entries; retain a nonempty generation as quarantine."""
    files = ownership["files"]
    identities = ownership["identities"]
    directories = ownership["directories"]
    links = ownership["links"]
    if not isinstance(files, dict) or not isinstance(identities, dict):
        raise ValueError("dependency sealed generation ownership is invalid")
    if not isinstance(directories, list) or not valid_link_records(links):
        raise ValueError("dependency sealed generation ownership is invalid")

    captured = _capture_removal_files(generation, files, identities)

    receipt_bytes = _read_regular_relative(
        generation, RECEIPT_NAME, "generation removal receipt", MAX_RECEIPT_BYTES
    )
    if hashlib.sha256(receipt_bytes).hexdigest() != receipt_sha256:
        raise ValueError("dependency generation receipt changed before removal")
    receipt_identity = _file_identity(generation / RECEIPT_NAME)

    _validate_removal_links(generation, links)
    _remove_captured_files(generation, captured)
    _remove_owned_links(generation, links)

    if _file_identity(generation / RECEIPT_NAME) != receipt_identity:
        raise ValueError("dependency generation receipt changed during removal")
    (generation / RECEIPT_NAME).unlink()

    generated_directories = _remove_generated_caches(generation)

    removable_directories = {
        str(relative) for relative in directories if isinstance(relative, str)
    } | generated_directories
    return _remove_empty_directories(generation, removable_directories)


def remove_generation(project: Path, record: dict[str, str]) -> None:
    """Delete one unselected verified generation without following path links."""
    project = _trusted_root(project.absolute(), "project")
    record = _validate_generation_record(record)
    pointer_path = project / POINTER_NAME
    if pointer_path.exists() or is_link_or_reparse(pointer_path):
        pointer = _read_pointer(project)
        if record in (pointer.get("active"), pointer.get("previous")):
            raise ValueError("dependency selected generation cannot be removed")
    generation = _validate_selected_generation(
        project,
        record,
        record["specificationSha256"],
        record["coreSha256"],
        verify_installed_core=False,
    )
    receipt, _ = _bounded_json(
        project,
        f"{GENERATIONS_NAME}/{record['generationId']}/{RECEIPT_NAME}",
        "generation receipt",
        MAX_RECEIPT_BYTES,
    )
    generations = project / GENERATIONS_NAME
    with ExitStack() as holds:
        parent = holds.enter_context(_hold_directory(generations, "generation container"))
        child = holds.enter_context(_hold_directory(generation, "retired generation"))
        expected = child[1]
        named = os.stat(record["generationId"], dir_fd=parent[0], follow_symlinks=False) if (
            os.name != "nt" and isinstance(parent[0], int)
        ) else os.stat(generation, follow_symlinks=False)
        if (named.st_dev, named.st_ino) != expected:
            raise ValueError("dependency generation identity changed before removal")
        verify_sealed_ownership(generation, receipt["ownership"], full=True)
    _remove_sealed_generation_contents(
        generation,
        receipt["ownership"],
        record["receiptSha256"],
    )


def _pointer_generation_records(pointer: dict[str, object]) -> list[dict[str, str]]:
    records = [_validate_generation_record(pointer["active"])]
    if pointer.get("previous") is not None:
        previous = _validate_generation_record(pointer["previous"])
        if previous not in records:
            records.append(previous)
    return records


def prepare_generation_remove(
    project: Path,
    *,
    expected_specification_sha256: str,
    expected_core_sha256: str,
) -> list[dict[str, str]]:
    """Authenticate selected generations and tombstone the active pointer."""
    project = _trusted_root(project.absolute(), "project")
    pointer_path = project / POINTER_NAME
    removing_path = project / POINTER_REMOVING_NAME
    if is_link_or_reparse(pointer_path) or is_link_or_reparse(removing_path):
        raise ValueError("dependency pointer removal path is a link or reparse point")
    if removing_path.exists():
        raise ValueError("dependency generation removal recovery is required")
    pointer = _read_pointer(project)
    records = _pointer_generation_records(pointer)
    for record in records:
        generation = _validate_selected_generation(
            project,
            record,
            record["specificationSha256"],
            record["coreSha256"],
            verify_installed_core=False,
        )
        receipt, _ = _bounded_json(
            project,
            f"{GENERATIONS_NAME}/{record['generationId']}/{RECEIPT_NAME}",
            "generation receipt",
            MAX_RECEIPT_BYTES,
        )
        verify_sealed_ownership(generation, receipt["ownership"], full=True)
    active = records[0]
    if (
        active["specificationSha256"] != expected_specification_sha256
        or active["coreSha256"] != expected_core_sha256
    ):
        raise ValueError("dependency active generation does not match installed core")
    pointer_path.replace(removing_path)
    return records


def cancel_generation_remove(project: Path) -> None:
    """Restore a prepared pointer after another uninstall resource failed."""
    project = _trusted_root(project.absolute(), "project")
    pointer_path = project / POINTER_NAME
    removing_path = project / POINTER_REMOVING_NAME
    if pointer_path.exists() or is_link_or_reparse(pointer_path):
        raise ValueError("dependency generation removal cannot be cancelled")
    pointer = _read_pointer_at(project, POINTER_REMOVING_NAME)
    for record in _pointer_generation_records(pointer):
        _validate_selected_generation(
            project,
            record,
            record["specificationSha256"],
            record["coreSha256"],
            verify_installed_core=False,
        )
    removing_path.replace(pointer_path)


def finalize_generation_remove(project: Path) -> None:
    """Remove only authenticated selected generations, leaving foreign files intact."""
    project = _trusted_root(project.absolute(), "project")
    pointer_path = project / POINTER_NAME
    removing_path = project / POINTER_REMOVING_NAME
    if pointer_path.exists() or is_link_or_reparse(pointer_path):
        raise ValueError("dependency generation removal is not prepared")
    if not removing_path.exists():
        return
    pointer = _read_pointer_at(project, POINTER_REMOVING_NAME)
    for record in _pointer_generation_records(pointer):
        generation = project / GENERATIONS_NAME / record["generationId"]
        if generation.exists() or is_link_or_reparse(generation):
            remove_generation(project, record)
    generations = project / GENERATIONS_NAME
    transactions = project / TRANSACTIONS_NAME
    for container in (generations, transactions):
        if is_link_or_reparse(container):
            raise ValueError("dependency runtime container is a link or reparse point")
        if container.is_dir() and not any(container.iterdir()):
            container.rmdir()
    removing_path.unlink()


def _project_runtime_python_pin(specification: dict[str, object]) -> str:
    """Series passed to project-runtime ``uv tool install --python`` (#6782)."""
    dependencies = specification.get("dependencies")
    contract = dependencies.get("python") if isinstance(dependencies, dict) else None
    series = contract.get("maximumSeries") if isinstance(contract, dict) else None
    if not isinstance(series, str) or re.fullmatch(r"3\.\d+", series.strip()) is None:
        raise ValueError("project runtime install requires the Python maximum series")
    return series.strip()


def install_plan(runtime: Path, specification: dict[str, object]) -> dict[str, list[list[str]]]:
    if specification.get("schemaVersion") == 3:
        validate_runtime_specification(specification)
    tools = specification.get("tools")
    if specification.get("schemaVersion") not in {2, 3} or not isinstance(tools, dict):
        raise ValueError("dependency specification schema is unsupported")
    environment = runtime / "bootstrap"
    scripts = environment / ("Scripts" if os.name == "nt" else "bin")
    uv = executable(scripts, "uv")
    npm_prefix = runtime / "npm"
    npm = npm_executable(runtime / ("node" if os.name == "nt" else "node/bin"), "npm")
    graphify = tools["graphify"]
    mempalace = tools["mempalace"]
    if not isinstance(graphify, dict) or not isinstance(mempalace, dict):
        raise ValueError("tool dependency specification is invalid")
    # Pin the interpreter series. An unpinned install follows the newest CPython
    # ABI, and chromadb/onnxruntime have no wheel for that ABI (#6782).
    python_pin = _project_runtime_python_pin(specification)
    return {
        "uv": [
            [sys.executable, "-m", "venv", "--copies", str(environment)],
            [executable(scripts, "python"), "-m", "pip", "install", "--upgrade", str(tools["uv"]["package"])],  # type: ignore[index]
        ],
        "mempalace": [
            [uv, "tool", "install", "--managed-python", "--python", python_pin, "--link-mode", "copy", *graphify_with_flags(mempalace.get("with")), str(mempalace["package"])],
        ],
        "graphify": [
            [uv, "tool", "install", "--managed-python", "--python", python_pin, "--link-mode", "copy", *graphify_with_flags(graphify.get("with")), str(graphify["package"])],
        ],
        "memory": [
            [npm, "install", "--prefix", str(npm_prefix), str(tools["memory"]["package"])],  # type: ignore[index]
        ],
    }


def tool_environment(runtime: Path) -> dict[str, str]:
    return {
        "UV_TOOL_DIR": str(runtime / "uv-tools"),
        "UV_TOOL_BIN_DIR": str(runtime / "bin"),
        "UV_CACHE_DIR": str(runtime / "uv-cache"),
        "UV_PYTHON_INSTALL_DIR": str(runtime / "uv-python"),
        "UV_PYTHON_BIN_DIR": str(runtime / "python-bin"),
        "UV_LINK_MODE": "copy",
        "NPM_CONFIG_PREFIX": str(runtime / "npm"),
        "PYTHONDONTWRITEBYTECODE": "1",
    }


def freshness(receipt: dict[str, object], now: datetime | None = None) -> str:
    current = now or datetime.now(timezone.utc)
    try:
        checked = datetime.fromisoformat(str(receipt["checkedAt"]))
    except (KeyError, ValueError) as error:
        raise ValueError("dependency receipt has no valid checkedAt timestamp") from error
    if checked.tzinfo is None:
        raise ValueError("dependency receipt timestamp must include a timezone")
    if checked > current + timedelta(minutes=5):
        raise ValueError("dependency receipt timestamp is in the future")
    return "stale" if current - checked > STALE_AFTER else "fresh"


def load_specification(path: Path) -> dict[str, object]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("dependency specification must be an object")
    validate_runtime_specification(value)
    return value


def probe_plan(runtime: Path) -> dict[str, list[list[str]]]:
    bootstrap = runtime / "bootstrap" / ("Scripts" if os.name == "nt" else "bin")
    bin_dir = runtime / "bin"
    node = str(owned_node(runtime))
    return {
        "uv": [[executable(bootstrap, "uv"), "--version"]],
        "mempalace": [
            [executable(bin_dir, "mempalace"), "--version"],
            [executable(bin_dir, "mempalace-mcp"), "--help"],
        ],
        "graphify": [[executable(bin_dir, "graphify"), "--version"]],
        "memory": [
            [node, str(memory_javascript(runtime, "memory")), "--help"],
            [node, str(memory_javascript(runtime, "memory-mcp")), "--help"],
        ],
    }


_TOOL_INSTALL_TIMEOUT_ENV = "CHAOS_ENGINE_TOOL_INSTALL_TIMEOUT"
_DEFAULT_TOOL_INSTALL_TIMEOUT = 900


def tool_install_timeout() -> int:
    """Npm and tool install limit. Default is above 300s; the env var overrides it."""
    raw = (os.environ.get(_TOOL_INSTALL_TIMEOUT_ENV) or "").strip()
    if raw:
        try:
            value = int(raw)
        except ValueError:
            value = 0
        if value > 0:
            return value
    return _DEFAULT_TOOL_INSTALL_TIMEOUT


def _command_failure_suffix(error: BaseException) -> str:
    """Timeout, exit code, or stderr tail. The command path alone is not the failure."""
    details: list[str] = []
    if isinstance(error, subprocess.TimeoutExpired):
        details.append(f"timed out after {error.timeout} seconds")
    elif isinstance(error, subprocess.CalledProcessError):
        details.append(f"exit code {error.returncode}")
    stderr = getattr(error, "stderr", None)
    if isinstance(stderr, bytes):
        stderr = stderr.decode("utf-8", errors="replace")
    if isinstance(stderr, str) and stderr.strip():
        tail = stderr.strip()
        if len(tail) > 400:
            tail = tail[-400:]
        details.append(tail)
    if not details:
        details.append(str(error).strip() or error.__class__.__name__)
    return " (" + "; ".join(details) + ")"


def run_command(command: list[str], environment: dict[str, str]) -> subprocess.CompletedProcess[str]:
    merged = os.environ.copy()
    merged.update(environment)
    return subprocess.run(  # nosec B603
        command,
        check=True,
        capture_output=True,
        text=True,
        env=merged,
        stdin=subprocess.DEVNULL,
        timeout=tool_install_timeout(),
    )


def invoke_tool_runner(runner, command: list[str], environment: dict[str, str]):
    """Call (command, environment) runners; adapt subprocess.run (env= kwargs)."""
    try:
        return runner(command, environment)
    except TypeError as error:
        if "bufsize" not in str(error):
            raise
        merged = os.environ.copy()
        merged.update(environment)
        extra = {"stdin": subprocess.DEVNULL} if runner is subprocess.run else {}
        return runner(  # nosec B603
            command,
            check=True,
            capture_output=True,
            text=True,
            env=merged,
            timeout=tool_install_timeout(),
            **extra,
        )


def execute_plan(
    runtime: Path,
    specification: dict[str, object],
    runner=run_command,
    now: datetime | None = None,
) -> dict[str, object]:
    environment = tool_environment(runtime)
    completed: dict[str, list[str]] = {}
    for tool, commands in install_plan(runtime, specification).items():
        completed[tool] = []
        for command in commands:
            try:
                result = invoke_tool_runner(runner, command, environment)
            except (OSError, subprocess.SubprocessError) as error:
                raise RuntimeError(
                    f"{tool} install command failed: {command[0]}{_command_failure_suffix(error)}"
                ) from error
            completed[tool].append((result.stdout or result.stderr).strip())
    canonicalize_runtime_links(runtime)
    probes: dict[str, list[str]] = {}
    for tool, commands in probe_plan(runtime).items():
        probes[tool] = []
        for command in commands:
            try:
                result = invoke_tool_runner(runner, command, environment)
            except (OSError, subprocess.SubprocessError) as error:
                raise RuntimeError(
                    f"{tool} entrypoint probe failed: {command[0]}{_command_failure_suffix(error)}"
                ) from error
            probes[tool].append((result.stdout or result.stderr).strip())
    records = {}
    tools = specification["tools"]  # validated by install_plan
    for tool, commands in probe_plan(runtime).items():
        records[tool] = {
            "requested": tools[tool]["package"],  # type: ignore[index]
            "commands": [relative_command(runtime, command) for command in commands],
            "entrypoints": {
                Path(command[0]).relative_to(runtime).as_posix(): sha256(Path(command[0]))
                for command in commands
            },
            "resolved": probes[tool],
        }
    receipt: dict[str, object] = {
        "schemaVersion": RECEIPT_SCHEMA,
        "runtimeContractVersion": RUNTIME_CONTRACT_VERSION,
        "checkedAt": (now or datetime.now(timezone.utc)).isoformat(),
        "specificationSha256": specification_digest(specification),
        "capabilityPolicySha256": capability_policy_digest(specification),
        "environment": {
            key: value
            if key in {"PYTHONDONTWRITEBYTECODE", "UV_LINK_MODE"}
            else Path(value).relative_to(runtime).as_posix()
            for key, value in environment.items()
        },
        "installed": completed,
        "tools": records,
    }
    metadata = json.dumps(receipt, sort_keys=True, separators=(",", ":")).encode()
    ownership = ownership_record(runtime)
    if not ownership["links"]:
        del ownership["links"]
    ownership["metadataSha256"] = hashlib.sha256(metadata).hexdigest()
    receipt["ownership"] = ownership
    integrity = json.dumps(receipt, sort_keys=True, separators=(",", ":")).encode()
    receipt["receiptIntegritySha256"] = hashlib.sha256(integrity).hexdigest()
    (runtime / RECEIPT_NAME).write_text(
        json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return receipt


def relative_command(runtime: Path, command: list[str]) -> list[str]:
    result = command.copy()
    for index, item in enumerate(result):
        try:
            result[index] = Path(item).relative_to(runtime).as_posix()
        except ValueError:
            # External system executables remain absolute; only runtime-owned paths relocate.
            pass
    return result


def runtime_ownership_state(
    runtime: Path,
    receipt: dict[str, object],
    specification: dict[str, object],
) -> str:
    """Classify authenticated runtime content without following foreign links."""
    verify_receipt_integrity(receipt)
    ownership = normalized_ownership_record(receipt.get("ownership"))
    if not isinstance(ownership, dict):
        raise ValueError("dependency runtime ownership record is invalid")
    metadata_receipt = {
        key: value
        for key, value in receipt.items()
        if key not in {"ownership", "receiptIntegritySha256"}
    }
    metadata = json.dumps(metadata_receipt, sort_keys=True, separators=(",", ":")).encode()
    expected_files = ownership.get("files")
    expected_directories = ownership.get("directories")
    expected_links = ownership.get("links", [])
    if (
        not isinstance(expected_files, dict)
        or not isinstance(expected_directories, list)
        or not valid_link_records(expected_links)
    ):
        raise ValueError("dependency runtime ownership record is invalid")
    expected_link_map = {item["path"]: item["target"] for item in expected_links}
    actual = ownership_record(runtime, expected_links=expected_link_map)
    actual["metadataSha256"] = hashlib.sha256(metadata).hexdigest()
    if actual == ownership:
        specification_changed = receipt.get("specificationSha256") != specification_digest(
            specification
        )
        capability_changed = (
            "capabilityPolicySha256" in receipt
            and receipt.get("capabilityPolicySha256")
            != capability_policy_digest(specification)
        )
        contract_changed = receipt.get("runtimeContractVersion") != RUNTIME_CONTRACT_VERSION
        return (
            "specification-stale"
            if specification_changed or capability_changed or contract_changed
            else "healthy"
        )
    actual_files = actual["files"]
    actual_directories = actual["directories"]
    actual_links = actual["links"]
    actual_link_map = {item["path"]: item["target"] for item in actual_links}
    if (
        not set(actual_files) <= set(expected_files)
        or not set(actual_directories) <= set(expected_directories)
        or not set(actual_link_map) <= set(expected_link_map)
    ):
        raise ValueError("dependency runtime contains foreign content")
    if (
        any(expected_files[path] != digest for path, digest in actual_files.items())
        or any(expected_link_map[path] != target for path, target in actual_link_map.items())
        or actual.get("metadataSha256") != ownership.get("metadataSha256")
    ):
        raise ValueError("dependency runtime ownership drift detected")
    return "missing-only"


def repair(  # noqa: MC0001 - one locked transaction keeps recovery and publication atomic.
    runtime: Path,
    specification: dict[str, object],
    runner=run_command,
    now: datetime | None = None,
    force: bool = False,
) -> dict[str, object]:
    runtime = runtime.absolute()
    if is_link_or_reparse(runtime):
        raise ValueError(f"dependency runtime is a link or reparse point: {runtime}")
    runtime.parent.mkdir(parents=True, exist_ok=True)
    with runtime_lock(runtime):
        backup = runtime.with_name(f"{runtime.name}.backup")
        removing = runtime.with_name(f"{runtime.name}.removing")
        building = runtime.with_name(f"{runtime.name}.building")
        building_owned = building.with_name(f"{building.name}{BUILD_MARKER_OWNED_SUFFIX}")
        if any(
            is_link_or_reparse(path)
            for path in (backup, removing, building, building_owned)
        ):
            raise ValueError("dependency recovery path is a link or reparse point")
        if building_owned.exists():
            if building.exists():
                raise ValueError("dependency build marker recovery collision")
            with building_owned.open("r", encoding="utf-8") as marker:
                if marker.read() != BUILD_MARKER_MAGIC:
                    raise ValueError(
                        f"dependency build marker scratch collision: {building_owned}"
                    )
                opened = os.fstat(marker.fileno())
                named = os.stat(building_owned, follow_symlinks=False)
                owned_identity = (opened.st_dev, opened.st_ino)
                if owned_identity != (named.st_dev, named.st_ino):
                    raise ValueError(
                        "dependency build marker scratch ownership drift detected"
                    )
            building_owned.replace(building)
            named = os.stat(building, follow_symlinks=False)
            if (named.st_dev, named.st_ino) != owned_identity:
                building.replace(building_owned)
                raise ValueError("dependency build marker scratch ownership drift detected")
        if removing.exists():
            if runtime.exists():
                remove(runtime, specification, removal_path=removing, already_locked=True)
            else:
                raise ValueError("dependency removal recovery is required before repair")
        if building.exists():
            if building.read_text(encoding="utf-8") != BUILD_MARKER_MAGIC:
                raise ValueError(f"dependency build marker collision: {building}")
            if runtime.exists() and not backup.exists():
                try:
                    verify_receipt(runtime, read_receipt(runtime), specification)
                except (OSError, ValueError):
                    shutil.rmtree(runtime)
                else:
                    building.unlink()
                    return read_receipt(runtime)
            elif runtime.exists():
                shutil.rmtree(runtime)
            if backup.exists():
                verify_receipt(backup, read_receipt(backup))
                backup.replace(runtime)
            building.unlink()
        if backup.exists() and not runtime.exists():
            verify_receipt(backup, read_receipt(backup))
            backup.replace(runtime)
        elif backup.exists():
            verify_receipt(runtime, read_receipt(runtime))
            backup.replace(removing)
            remove(runtime, specification, removal_path=removing, already_locked=True)
        previous = runtime.exists()
        if previous:
            current = read_receipt(runtime)
            state = runtime_ownership_state(runtime, current, specification)
            if state == "healthy" and not force:
                doctor(runtime, runner=runner, now=now, specification=specification)
                return upgrade_capability_receipt(runtime, current, specification)
        marker_created = False
        marker_identity: tuple[int, int] | None = None
        try:
            if previous:
                runtime.replace(backup)
            descriptor = os.open(
                building,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0),
                0o600,
            )
            marker_created = True
            with os.fdopen(descriptor, "w", encoding="utf-8") as marker:
                marker.write(BUILD_MARKER_MAGIC)
                marker.flush()
                os.fsync(marker.fileno())
                opened = os.fstat(marker.fileno())
                marker_identity = (opened.st_dev, opened.st_ino)
            runtime.mkdir()
            receipt = execute_plan(runtime, specification, runner=runner, now=now)
        except (Exception, KeyboardInterrupt, SystemExit):
            if runtime.exists():
                shutil.rmtree(runtime, ignore_errors=True)
            if previous and backup.exists() and not runtime.exists():
                backup.replace(runtime)
            if marker_created and building.exists() and not backup.exists():
                unlink_owned_marker(building, marker_identity)  # type: ignore[arg-type]
            raise
        else:
            unlink_owned_marker(building, marker_identity)  # type: ignore[arg-type]
            if backup.exists():
                backup.replace(removing)
                try:
                    remove(runtime, specification, removal_path=removing, already_locked=True)
                except OSError:
                    # The verified tombstone is durable recovery state for the next call.
                    pass
            return receipt


def read_receipt(runtime: Path) -> dict[str, object]:
    try:
        receipt = json.loads((runtime / RECEIPT_NAME).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError("ChaosEngine dependency receipt is missing or invalid") from error
    required = {"schemaVersion", "checkedAt", "specificationSha256", "environment", "installed", "tools", "ownership", "receiptIntegritySha256"}
    if (
        not isinstance(receipt, dict)
        or receipt.get("schemaVersion") != RECEIPT_SCHEMA
        or not required <= set(receipt)
        or set(receipt.get("tools", {})) != {"uv", "mempalace", "graphify", "memory"}
    ):
        raise ValueError("ChaosEngine dependency receipt schema is unsupported")
    return receipt


def verify_receipt(
    runtime: Path,
    receipt: dict[str, object],
    specification: dict[str, object] | None = None,
) -> None:
    verify_receipt_integrity(receipt)
    if specification is not None and receipt["specificationSha256"] != specification_digest(specification):
        raise ValueError("dependency runtime specification drift detected")
    if (
        specification is not None
        and receipt.get("runtimeContractVersion") != RUNTIME_CONTRACT_VERSION
    ):
        raise ValueError("dependency runtime contract drift detected")
    if (
        specification is not None
        and "capabilityPolicySha256" in receipt
        and receipt["capabilityPolicySha256"] != capability_policy_digest(specification)
    ):
        raise ValueError("dependency capability policy drift detected")
    ownership = normalized_ownership_record(receipt["ownership"])
    metadata_receipt = {
        key: value
        for key, value in receipt.items()
        if key not in {"ownership", "receiptIntegritySha256"}
    }
    metadata = json.dumps(metadata_receipt, sort_keys=True, separators=(",", ":")).encode()
    expected = ownership_record(runtime)
    expected["metadataSha256"] = hashlib.sha256(metadata).hexdigest()
    if not isinstance(ownership, dict) or ownership != expected:
        raise ValueError("dependency runtime ownership drift detected")
    tools = receipt["tools"]
    if not isinstance(tools, dict):
        raise ValueError("dependency tool receipt is invalid")
    for record in tools.values():
        if not isinstance(record, dict) or not {"requested", "commands", "entrypoints", "resolved"} <= set(record):
            raise ValueError("dependency tool receipt is invalid")
        entrypoints = record["entrypoints"]
        if not isinstance(entrypoints, dict):
            raise ValueError("dependency entrypoint receipt is invalid")
        for path, expected_digest in entrypoints.items():
            candidate = runtime / path if isinstance(path, str) else runtime
            if not isinstance(path, str) or not isinstance(expected_digest, str) or sha256(candidate) != expected_digest:
                raise ValueError("dependency entrypoint drift detected")


def verify_receipt_integrity(receipt: dict[str, object]) -> None:
    integrity_receipt = {key: value for key, value in receipt.items() if key != "receiptIntegritySha256"}
    integrity = json.dumps(integrity_receipt, sort_keys=True, separators=(",", ":")).encode()
    if receipt["receiptIntegritySha256"] != hashlib.sha256(integrity).hexdigest():
        raise ValueError("dependency receipt integrity drift detected")


def upgrade_capability_receipt(
    runtime: Path, receipt: dict[str, object], specification: dict[str, object]
) -> dict[str, object]:
    if "capabilityPolicySha256" in receipt:
        return receipt
    upgraded = dict(receipt)
    upgraded["capabilityPolicySha256"] = capability_policy_digest(specification)
    ownership = dict(upgraded["ownership"])  # type: ignore[arg-type]
    upgraded["ownership"] = ownership
    metadata_receipt = {
        key: value
        for key, value in upgraded.items()
        if key not in {"ownership", "receiptIntegritySha256"}
    }
    metadata = json.dumps(metadata_receipt, sort_keys=True, separators=(",", ":")).encode()
    ownership["metadataSha256"] = hashlib.sha256(metadata).hexdigest()
    integrity_receipt = {
        key: value for key, value in upgraded.items() if key != "receiptIntegritySha256"
    }
    integrity = json.dumps(integrity_receipt, sort_keys=True, separators=(",", ":")).encode()
    upgraded["receiptIntegritySha256"] = hashlib.sha256(integrity).hexdigest()
    receipt_path = runtime / RECEIPT_NAME
    temporary = runtime / f".{RECEIPT_NAME}.capability-upgrade"
    if temporary.exists() or is_link_or_reparse(temporary):
        raise ValueError("dependency capability receipt upgrade collision")
    descriptor = os.open(
        temporary,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0),
        0o600,
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(upgraded, stream, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(receipt_path)
    finally:
        if temporary.exists() and not is_link_or_reparse(temporary):
            temporary.unlink()
    verify_receipt(runtime, upgraded, specification)
    return upgraded


def doctor(
    runtime: Path,
    runner=run_command,
    now: datetime | None = None,
    specification: dict[str, object] | None = None,
) -> dict[str, object]:
    receipt = read_receipt(runtime)
    verify_receipt(runtime, receipt, specification)
    environment = tool_environment(runtime)
    for commands in probe_plan(runtime).values():
        for command in commands:
            invoke_tool_runner(runner, command, environment)
    return {
        "status": "healthy",
        "freshness": freshness(receipt, now),
        "checkedAt": receipt["checkedAt"],
    }


def status(
    runtime: Path,
    specification: dict[str, object],
    now: datetime | None = None,
) -> dict[str, object]:
    receipt = read_receipt(runtime)
    verify_receipt(runtime, receipt, specification)
    return {
        "status": "healthy",
        "freshness": freshness(receipt, now),
        "checkedAt": receipt["checkedAt"],
    }


def deps_fingerprint(specification: dict[str, object] | None = None) -> str:
    """SHA-256 of pinned dependency bytes, Python minor, and OS/arch."""
    parts: list[str] = []
    manifest = Path(__file__).resolve().parents[2] / "manifests" / "dependencies.json"
    try:
        parts.append(hashlib.sha256(manifest.read_bytes()).hexdigest())
    except OSError:
        parts.append("no-manifest")
    tools = specification.get("tools") if isinstance(specification, dict) else None
    if isinstance(tools, dict):
        for name in sorted(tools):
            parts.append(f"{name}={tools[name]}")
    runtimes = specification.get("runtimes") if isinstance(specification, dict) else None
    if isinstance(runtimes, dict):
        for name in sorted(runtimes):
            item = runtimes[name]
            version = item.get("version") if isinstance(item, dict) else item
            parts.append(f"runtime:{name}={version}")
    parts.append(f"{sys.version_info.major}.{sys.version_info.minor}")
    parts.append(platform.system())
    parts.append(platform.machine())
    return hashlib.sha256("|".join(parts).encode()).hexdigest()


def deps_cache_hit(generation: Path, fingerprint: str, entrypoints: list[Path]) -> bool:
    """True when this generation already recorded the fingerprint and pins exist."""
    if os.environ.get("CHAOS_ENGINE_FORCE_REPROVISION") == "1":
        return False
    mark = generation / ".deps-fingerprint"
    try:
        recorded = mark.read_text(encoding="utf-8").strip()
    except OSError:
        return False
    if recorded != fingerprint:
        return False
    return all(path.is_file() for path in entrypoints)


_provision_generation_runtimes = provision_generation_runtimes


def provision_generation_runtimes(
    generation: Path, transaction: Path, specification: dict[str, object], *,
    opener=urllib.request.urlopen, reporter=None, confirmer=None,
) -> None:
    """Skip uv download when the warm fingerprint and the uv binary are present."""
    fingerprint = deps_fingerprint(specification)
    scripts = generation / "bootstrap" / ("Scripts" if os.name == "nt" else "bin")
    uv_name = "uv.exe" if os.name == "nt" else "uv"
    entry = scripts / uv_name
    if deps_cache_hit(generation, fingerprint, [entry]):
        if reporter is not None:
            reporter.detail = "uv ✓ · graphify ✓ · mempalace ✓ · memory ✓ (cached)"
        return
    if reporter is not None:
        reporter.detail = "uv"
    _provision_generation_runtimes(
        generation,
        transaction,
        specification,
        opener=opener,
        reporter=reporter,
        confirmer=confirmer,
    )
    if entry.is_file():
        try:
            (generation / ".deps-fingerprint").write_text(fingerprint + "\n", encoding="utf-8")
        except OSError:
            return
