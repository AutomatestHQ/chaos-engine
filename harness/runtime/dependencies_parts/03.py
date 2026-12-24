from __future__ import annotations
def install_exact_node(
    version: str, *, system: str, opener=urllib.request.urlopen
) -> str:
    """Install one checksum-verified official Node release for this account."""
    machine = platform.machine().casefold()
    architecture = "arm64" if machine in {"arm64", "aarch64"} else "x64"
    platform_name = {"windows": "win", "macos": "darwin", "linux": "linux"}[system]
    suffix = ".zip" if system == "windows" else ".tar.gz" if system == "macos" else ".tar.xz"
    filename = f"node-v{version}-{platform_name}-{architecture}{suffix}"
    base = f"https://nodejs.org/download/release/v{version}"
    with _open_with_retry(opener, f"{base}/SHASUMS256.txt", timeout=30) as response:
        checksums = response.read(MAX_CONTROL_BYTES + 1)
    if len(checksums) > MAX_CONTROL_BYTES:
        raise ValueError("Node checksum manifest exceeds the size limit")
    expected = next(
        (
            line.split()[0]
            for line in checksums.decode("utf-8").splitlines()
            if line.split()[1:] == [filename]
        ),
        None,
    )
    if expected is None or re.fullmatch(r"[0-9a-f]{64}", expected) is None:
        raise ValueError("Node checksum manifest is missing the selected release")
    root = account_runtime_root("node") / version
    executable = root / ("node.exe" if system == "windows" else "bin/node")
    if executable.is_file():
        _ensure_node_siblings(root, system)
        return str(executable.resolve())
    if root.exists() or is_link_or_reparse(root):
        raise ValueError("existing Node account runtime is invalid")
    parent = root.parent
    parent.mkdir(parents=True, exist_ok=True)
    transaction = parent / f".{version}.{secrets.token_hex(8)}.building"
    archive = transaction.with_suffix(suffix)
    try:
        _download_artifact(f"{base}/{filename}", archive, expected, opener)
        _extract_runtime_archive(archive, transaction)
        transaction.rename(root)
    except BaseException:
        archive.unlink(missing_ok=True)
        if transaction.exists() and not is_link_or_reparse(transaction):
            shutil.rmtree(transaction)
        raise
    finally:
        archive.unlink(missing_ok=True)
    if not executable.is_file():
        raise ValueError("installed Node account runtime is incomplete")
    _ensure_node_siblings(root, system)
    return str(executable.resolve())
def _ensure_node_siblings(root: Path, system: str) -> None:
    """Restore safe npm launchers omitted when archive links are rejected."""
    for name in ("npm", "npx"):
        launcher = root / (f"{name}.cmd" if system == "windows" else f"bin/{name}")
        if system == "windows":
            if not launcher.is_file():
                raise ValueError("installed Node account runtime is incomplete")
            continue
        script = root / "lib/node_modules/npm/bin" / f"{name}-cli.js"
        if not script.is_file():
            raise ValueError("installed Node account runtime is incomplete")
        launcher.write_text(
            '#!/bin/sh\nexec "$(dirname "$0")/node" "$(dirname "$0")/../lib/node_modules/npm/bin/'
            f'{name}-cli.js" "$@"\n',
            encoding="utf-8",
        )
        launcher.chmod(launcher.stat().st_mode | stat.S_IXUSR)
def _pinned_temurin_version() -> str:
    path = _specification_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    return str(data.get("runtimes", {}).get("temurin", {}).get("version") or "")
def install_exact_java(
    version: str, *, system: str, opener=urllib.request.urlopen
) -> str:
    """Latest Temurin first; pinned runtime when its binary is not yet published here.
    Adoptium's API lists a GA release before every platform binary is uploaded
    (25.0.5+8: linux 200, windows 404 on Oct 22 2026). Only a 404 falls back.
    """
    try:
        return _install_temurin_release(version, system=system, opener=opener)
    except urllib.error.HTTPError as error:
        pinned = _pinned_temurin_version()
        if error.code != 404 or not pinned or pinned == version:
            raise
        return _install_temurin_release(pinned, system=system, opener=opener)
def _temurin_url(version: str, system: str) -> str:
    """Official Temurin 25 archive URL for this platform."""
    match = re.fullmatch(r"(25\.\d+(?:\.\d+)+)\+(\d+)", version)
    if match is None:
        raise ValueError("Temurin release version is invalid")
    feature, build = match.groups()
    machine = platform.machine().casefold()
    architecture = (
        "aarch64"
        if system != "windows" and machine in {"arm64", "aarch64"}
        else "x64"
    )
    platform_name = {"windows": "windows", "macos": "mac", "linux": "linux"}[system]
    suffix = ".zip" if system == "windows" else ".tar.gz"
    filename = (
        f"OpenJDK25U-jdk_{architecture}_{platform_name}_hotspot_"
        f"{feature}_{build}{suffix}"
    )
    tag = f"jdk-{feature}%2B{build}"
    url = (
        "https://github.com/adoptium/temurin25-binaries/releases/download/"
        f"{tag}/{filename}"
    )
    return url
def _install_temurin_release(
    version: str, *, system: str, opener=urllib.request.urlopen
) -> str:
    """Install one checksum-verified official Temurin 25 release for this account."""
    url = _temurin_url(version, system)
    feature, build = version.split("+", 1)
    suffix = ".zip" if system == "windows" else ".tar.gz"
    with _open_with_retry(opener, f"{url}.sha256.txt", timeout=30) as response:
        checksum = response.read(MAX_CONTROL_BYTES + 1)
    if len(checksum) > MAX_CONTROL_BYTES:
        raise ValueError("Temurin checksum manifest exceeds the size limit")
    expected = checksum.decode("utf-8").split()[0] if checksum.strip() else ""
    if re.fullmatch(r"[0-9a-f]{64}", expected) is None:
        raise ValueError("Temurin checksum manifest is invalid")
    root = account_runtime_root("java") / version
    executable = root / (
        "bin/java.exe"
        if system == "windows"
        else "Contents/Home/bin/java"
        if system == "macos"
        else "bin/java"
    )
    if executable.is_file():
        return str(executable.resolve())
    if root.exists() or is_link_or_reparse(root):
        raise ValueError("existing JDK account runtime is invalid")
    parent = root.parent
    parent.mkdir(parents=True, exist_ok=True)
    transaction = parent / f".{feature}-{build}.{secrets.token_hex(8)}.building"
    archive = transaction.with_suffix(suffix)
    try:
        _download_artifact(url, archive, expected, opener)
        _extract_runtime_archive(archive, transaction)
        transaction.rename(root)
    except BaseException:
        archive.unlink(missing_ok=True)
        if transaction.exists() and not is_link_or_reparse(transaction):
            shutil.rmtree(transaction)
        raise
    finally:
        archive.unlink(missing_ok=True)
    if not executable.is_file():
        raise ValueError("installed JDK account runtime is incomplete")
    return str(executable.resolve())
def provision_generation_runtimes(
    generation: Path, transaction: Path, specification: dict[str, object], *,
    opener=urllib.request.urlopen, reporter=None, confirmer=None,
) -> None:
    platform_key()
    for name in ("uv", "node"):
        artifact = select_runtime_artifact(specification, name)
        suffix = ".zip" if str(artifact["url"]).endswith(".zip") else (
            ".tar.xz" if str(artifact["url"]).endswith(".tar.xz") else ".tar.gz"
        )
        archive = transaction / f"{name}{suffix}"
        if confirmer is not None:
            confirmer(f"Download {name} runtime from {artifact['url']}")
        _download_artifact(
            str(artifact["url"]), archive, str(artifact["sha256"]), opener,
            reporter=reporter,
        )
        destination = (
            generation / "bootstrap" / ("Scripts" if os.name == "nt" else "bin")
            if name == "uv" else generation / "node"
        )
        _extract_runtime_archive(archive, destination)
class DanglingRuntimeLink(ValueError):
    pass
def runtime_entries(runtime: Path) -> list[Path]:
    """List a runtime tree without traversing links or reparse points."""
    entries: list[Path] = []
    pending = [runtime]
    while pending:
        directory = pending.pop()
        with os.scandir(directory) as children:
            paths = sorted((Path(child.path) for child in children), reverse=True)
        for path in paths:
            entries.append(path)
            if not is_link_or_reparse(path) and path.is_dir():
                pending.append(path)
    return sorted(entries)
def executable(directory: Path, name: str) -> str:
    suffix = ".exe" if os.name == "nt" else ""
    return str(directory / f"{name}{suffix}")
def npm_executable(directory: Path, name: str) -> str:
    suffix = ".cmd" if os.name == "nt" else ""
    return str(directory / f"{name}{suffix}")
@contextmanager
def runtime_lock(runtime: Path):
    lock = runtime.with_name(f"{runtime.name}.lock")
    flags = os.O_RDWR | getattr(os, "O_BINARY", 0)
    created = False
    try:
        descriptor = os.open(lock, flags | os.O_CREAT | os.O_EXCL, 0o600)
        created = True
    except FileExistsError:
        if is_link_or_reparse(lock):
            raise ValueError(f"dependency lock is a link or reparse point: {lock}")
        descriptor = os.open(lock, flags)
    try:
        stream = os.fdopen(descriptor, "r+b", closefd=True)
    except (Exception, KeyboardInterrupt, SystemExit):
        os.close(descriptor)
        raise
    try:
        opened = os.fstat(stream.fileno())
        named = os.stat(lock, follow_symlinks=False)
        if (opened.st_dev, opened.st_ino) != (named.st_dev, named.st_ino):
            raise ValueError(f"dependency lock collision: {lock}")
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (OSError, BlockingIOError) as error:
        stream.close()
        raise RuntimeError(f"dependency runtime is locked: {runtime}") from error
    except (Exception, KeyboardInterrupt, SystemExit):
        stream.close()
        raise
    try:
        stream.seek(0)
        existing = stream.read()
        if created:
            stream.seek(0)
            stream.write(LOCK_MAGIC)
            stream.truncate()
            stream.flush()
        elif existing != LOCK_MAGIC:
            raise ValueError(f"dependency lock is not ChaosEngine-owned: {lock}")
        yield
    finally:
        try:
            if os.name == "nt":
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
        finally:
            stream.close()
def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()
def json_integrity(value: dict[str, object]) -> str:
    body = {
        key: item
        for key, item in value.items()
        if key not in {"integritySha256", "receiptIntegritySha256"}
    }
    encoded = json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()
def _validate_generation_record(value: object) -> dict[str, str]:
    fields = {
        "generationId",
        "specificationSha256",
        "coreSha256",
        "receiptSha256",
    }
    if not isinstance(value, dict) or set(value) != fields:
        raise ValueError("dependency generation record is invalid")
    record = {key: item for key, item in value.items() if isinstance(item, str)}
    if set(record) != fields or HEX_ID.fullmatch(record["generationId"]) is None:
        raise ValueError("dependency generation identifier is invalid")
    if any(
        HEX_DIGEST.fullmatch(record[name]) is None
        for name in fields - {"generationId"}
    ):
        raise ValueError("dependency generation digest is invalid")
    return record
def _select_previous(project: Path, active: dict[str, str]) -> dict[str, str] | None:
    pointer_path = project / POINTER_NAME
    if not (pointer_path.exists() or is_link_or_reparse(pointer_path)):
        return None
    current = _read_pointer(project)
    current_active = _validate_generation_record(current["active"])
    try:
        _validate_selected_generation(
            project,
            current_active,
            current_active["specificationSha256"],
            current_active["coreSha256"],
            verify_installed_core=False,
        )
    except (OSError, ValueError):
        current_active = active
    if current_active != active:
        return current_active
    if current.get("previous") is None:
        return None
    previous = _validate_generation_record(current["previous"])
    try:
        _validate_selected_generation(
            project,
            previous,
            previous["specificationSha256"],
            previous["coreSha256"],
            verify_installed_core=False,
        )
    except (OSError, ValueError):
        return None
    return previous
def _persist_pointer(
    project: Path, pointer: dict[str, object], transaction: str
) -> dict[str, object]:
    path = project / POINTER_NAME
    temporary = project / f"{POINTER_NAME}.tmp.{transaction}.{secrets.token_hex(8)}"
    if is_link_or_reparse(path):
        raise ValueError("dependency pointer is a link or reparse point")
    directory = None
    if os.name != "nt":
        directory = os.open(project, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    descriptor = os.open(
        temporary,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0),
        0o600,
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(pointer, stream, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(path)
        if directory is not None:
            try:
                os.fsync(directory)
            except OSError:
                persisted, _ = _bounded_json(project, POINTER_NAME, "pointer")
                if persisted != pointer:
                    raise
                result = dict(pointer)
                result["publicationStatus"] = "committed-not-durable"
                return result
    finally:
        if temporary.exists() and not is_link_or_reparse(temporary):
            temporary.unlink()
        if directory is not None:
            os.close(directory)
    result = dict(pointer)
    result["publicationStatus"] = "durable"
    return result
def publish_pointer(
    project: Path,
    active: dict[str, str],
    *,
    transaction_id: str | None = None,
    expected_specification_sha256: str,
    expected_core_sha256: str,
) -> dict[str, object]:
    """Atomically select immutable generations using identifiers, never paths."""
    project = project.absolute()
    active = _validate_generation_record(active)
    if (
        active["specificationSha256"] != expected_specification_sha256
        or active["coreSha256"] != expected_core_sha256
    ):
        raise ValueError("dependency candidate does not match requested specification or core")
    _validate_selected_generation(
        project,
        active,
        expected_specification_sha256,
        expected_core_sha256,
        verify_installed_core=True,
    )
    previous = _select_previous(project, active)
    transaction = transaction_id or secrets.token_hex(16)
    if HEX_ID.fullmatch(transaction) is None:
        raise ValueError("dependency transaction identifier is invalid")
    persisted_pointer: dict[str, object] = {
        "schemaVersion": POINTER_SCHEMA,
        "transactionId": transaction,
        "active": active,
        "previous": previous,
    }
    persisted_pointer["integritySha256"] = json_integrity(persisted_pointer)
    return _persist_pointer(project, persisted_pointer, transaction)
def _relative_parts(relative: str, label: str) -> tuple[str, ...]:
    path = Path(relative)
    if (
        path.is_absolute()
        or path.anchor
        or path.drive
        or path.root
        or not path.parts
        or ".." in path.parts
    ):
        raise ValueError(f"dependency {label} path is unsafe")
    return path.parts
def _trusted_root(root: Path, label: str) -> Path:
    lexical = _lexical_path(root)
    try:
        resolved = root.resolve(strict=True)
    except OSError as error:
        raise ValueError(f"dependency {label} root is missing or unsafe") from error
    if is_link_or_reparse(lexical) or os.path.normcase(str(lexical)) != os.path.normcase(
        str(resolved)
    ):
        raise ValueError(f"dependency {label} root has an unsafe ancestor or link")
    return lexical
@contextmanager
def _hold_directory(path: Path, label: str):
    """Hold directory identity; Windows handle denies rename/delete while in use."""
    path = _trusted_root(path, label)
    if os.name == "nt":
        class FILE_ATTRIBUTE_TAG_INFO(ctypes.Structure):
            _fields_ = [
                ("FileAttributes", ctypes.wintypes.DWORD),
                ("ReparseTag", ctypes.wintypes.DWORD),
            ]
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        create_file = kernel32.CreateFileW
        create_file.argtypes = [
            ctypes.wintypes.LPCWSTR,
            ctypes.wintypes.DWORD,
            ctypes.wintypes.DWORD,
            ctypes.wintypes.LPVOID,
            ctypes.wintypes.DWORD,
            ctypes.wintypes.DWORD,
            ctypes.wintypes.HANDLE,
        ]
        create_file.restype = ctypes.wintypes.HANDLE
        handle = create_file(
            str(path),
            0x80000000,
            0x00000001 | 0x00000002,
            None,
            3,
            0x00200000 | 0x02000000,
            None,
        )
        if handle == ctypes.c_void_p(-1).value:
            raise ValueError(f"dependency {label} directory cannot be held safely")
        try:
            attributes = FILE_ATTRIBUTE_TAG_INFO()
            if not kernel32.GetFileInformationByHandleEx(
                handle, 9, ctypes.byref(attributes), ctypes.sizeof(attributes)
            ) or attributes.FileAttributes & 0x400:
                raise ValueError(f"dependency {label} directory is a reparse point")
            value = os.stat(path, follow_symlinks=False)
            yield (None, (value.st_dev, value.st_ino))
        finally:
            kernel32.CloseHandle(handle)
        return
    descriptor = os.open(
        path,
        os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0),
    )
    try:
        value = os.fstat(descriptor)
        yield (descriptor, (value.st_dev, value.st_ino))
    finally:
        os.close(descriptor)
def _assert_held_directory(path: Path, held: tuple[object, tuple[int, int]], label: str) -> None:
    if is_link_or_reparse(path):
        raise ValueError(f"dependency {label} directory became unsafe")
    try:
        value = os.stat(path, follow_symlinks=False)
    except OSError as error:
        raise ValueError(f"dependency {label} directory identity changed") from error
    if (value.st_dev, value.st_ino) != held[1]:
        raise ValueError(f"dependency {label} directory identity changed")
def _delete_fd_contents(directory: int) -> None:
    for name in os.listdir(directory):
        value = os.stat(name, dir_fd=directory, follow_symlinks=False)
        if stat.S_ISDIR(value.st_mode):
            child = os.open(
                name,
                os.O_RDONLY
                | getattr(os, "O_DIRECTORY", 0)
                | getattr(os, "O_NOFOLLOW", 0),
                dir_fd=directory,
            )
            try:
                opened = os.fstat(child)
                if (opened.st_dev, opened.st_ino) != (value.st_dev, value.st_ino):
                    raise ValueError("dependency cleanup directory identity changed")
                _delete_fd_contents(child)
                after = os.fstat(child)
                if (after.st_dev, after.st_ino) != (opened.st_dev, opened.st_ino):
                    raise ValueError("dependency cleanup directory identity changed")
            finally:
                os.close(child)
            os.rmdir(name, dir_fd=directory)
        else:
            os.unlink(name, dir_fd=directory)
def _delete_held_child(
    parent: tuple[object, tuple[int, int]],
    name: str,
    child: tuple[object, tuple[int, int]],
    expected: tuple[int, int],
) -> None:
    parent_fd, child_identity = parent[0], child[1]
    child_fd = child[0]
    if not isinstance(parent_fd, int) or not isinstance(child_fd, int):
        raise ValueError("descriptor-relative cleanup is unavailable")
    named = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
    opened = os.fstat(child_fd)
    identities = {
        (named.st_dev, named.st_ino),
        (opened.st_dev, opened.st_ino),
        child_identity,
    }
    if identities != {expected}:
        raise ValueError("dependency cleanup identity changed; quarantine retained")
    _delete_fd_contents(child_fd)
    os.rmdir(name, dir_fd=parent_fd)
def _delete_windows_tree(
    path: Path, expected: tuple[int, int], runtime: Path | None = None
) -> None:
    runtime = runtime or path
    if is_link_or_reparse(path):
        raise ValueError("dependency cleanup path is unsafe; quarantine retained")
    value = os.stat(path, follow_symlinks=False)
    if (value.st_dev, value.st_ino) != expected:
        raise ValueError("dependency cleanup identity changed; quarantine retained")
    children = sorted(path.iterdir(), reverse=True)
    for child in children:
        if is_link_or_reparse(child):
            if child.is_symlink():
                child.unlink()
                continue
            _windows_uv_junction_record(runtime, child)
            child.rmdir()
    for child in children:
        if not child.exists() and not is_link_or_reparse(child):
            continue
        if child.is_dir():
            state = os.stat(child, follow_symlinks=False)
            _delete_windows_tree(child, (state.st_dev, state.st_ino), runtime)
        else:
            child.unlink()
    path.rmdir()
def _open_regular_relative(root: Path, relative: str, label: str) -> int:
    """Open a regular descendant without following POSIX links in any component."""
    root = _trusted_root(root, label)
    parts = _relative_parts(relative, label)
    nofollow = getattr(os, "O_NOFOLLOW", 0)
    binary = getattr(os, "O_BINARY", 0)
    if os.name != "nt" and os.open in os.supports_dir_fd:
        directory = os.open(
            root,
            os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | nofollow,
        )
        try:
            for part in parts[:-1]:
                child = os.open(
                    part,
                    os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | nofollow,
                    dir_fd=directory,
                )
                previous = directory
                directory = child
                os.close(previous)
            descriptor = os.open(
                parts[-1], os.O_RDONLY | binary | nofollow, dir_fd=directory
            )
        except OSError as error:
            if error.errno == errno.ENOENT:
                raise ValueError(f"dependency {label} is missing") from error
            raise ValueError(f"dependency {label} has an unsafe ancestor or link") from error
        finally:
            os.close(directory)
    elif os.name == "nt":
        current = root
        for part in parts:
            current /= part
            if is_link_or_reparse(current):
                raise ValueError(f"dependency {label} has an unsafe ancestor or link")
        descriptor = _open_windows_regular(root, current, label)
    else:
        raise ValueError("safe no-follow file traversal is unavailable on this platform")
    try:
        opened = os.fstat(descriptor)
        if not stat.S_ISREG(opened.st_mode):
            raise ValueError(f"dependency {label} is not a regular file")
    except (Exception, KeyboardInterrupt, SystemExit):
        os.close(descriptor)
        raise
    return descriptor
def _open_windows_regular(root: Path, path: Path, label: str) -> int:
    """Open final Windows file without following it; validate kernel-resolved location."""
    import msvcrt
    class FILE_ATTRIBUTE_TAG_INFO(ctypes.Structure):
        _fields_ = [
            ("FileAttributes", ctypes.wintypes.DWORD),
            ("ReparseTag", ctypes.wintypes.DWORD),
        ]
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    create_file = kernel32.CreateFileW
    create_file.argtypes = [
        ctypes.wintypes.LPCWSTR,
        ctypes.wintypes.DWORD,
        ctypes.wintypes.DWORD,
        ctypes.wintypes.LPVOID,
        ctypes.wintypes.DWORD,
        ctypes.wintypes.DWORD,
        ctypes.wintypes.HANDLE,
    ]
    create_file.restype = ctypes.wintypes.HANDLE
    invalid = ctypes.c_void_p(-1).value
    handle = invalid
    error_number = 0
    for delay in (0.0, 0.02, 0.05, 0.1, 0.2):
        if delay:
            time.sleep(delay)
        handle = create_file(
            str(path),
            0x80000000,
            0x00000001 | 0x00000002 | 0x00000004,
            None,
            3,
            0x00200000 | 0x08000000,
            None,
        )
        if handle != invalid:
            break
        error_number = ctypes.get_last_error()
        if error_number not in {5, 32, 33}:
            break
    if handle == invalid:
        raise ValueError(
            f"dependency {label} is missing or unsafe (Windows error {error_number})"
        ) from OSError(error_number, ctypes.FormatError(error_number))
    try:
        attributes = FILE_ATTRIBUTE_TAG_INFO()
        if not kernel32.GetFileInformationByHandleEx(
            handle, 9, ctypes.byref(attributes), ctypes.sizeof(attributes)
        ):
            raise ValueError(f"dependency {label} identity cannot be verified")
        if attributes.FileAttributes & 0x400:
            raise ValueError(f"dependency {label} is a link or reparse point")
        size = kernel32.GetFinalPathNameByHandleW(handle, None, 0, 0)
        if not size:
            raise ValueError(f"dependency {label} final path cannot be verified")
        buffer = ctypes.create_unicode_buffer(size + 1)
        if not kernel32.GetFinalPathNameByHandleW(handle, buffer, len(buffer), 0):
            raise ValueError(f"dependency {label} final path cannot be verified")
        final_path = _lexical_path(Path(buffer.value))
        if not final_path.is_relative_to(root):
            raise ValueError(f"dependency {label} escaped its trusted root")
        named = os.stat(path, follow_symlinks=False)
        descriptor = msvcrt.open_osfhandle(handle, os.O_RDONLY | getattr(os, "O_BINARY", 0))
        handle = None
        opened = os.fstat(descriptor)
        if (opened.st_dev, opened.st_ino) != (named.st_dev, named.st_ino):
            os.close(descriptor)
            raise ValueError(f"dependency {label} identity changed during open")
        return descriptor
    finally:
        if handle is not None:
            kernel32.CloseHandle(handle)
def _read_regular_relative(
    root: Path, relative: str, label: str, limit: int | None = None
) -> bytes:
    descriptor = _open_regular_relative(root, relative, label)
    try:
        opened = os.fstat(descriptor)
        if limit is not None and opened.st_size > limit:
            raise ValueError(f"dependency {label} is too large")
        chunks: list[bytes] = []
        remaining = None if limit is None else limit + 1
        while remaining is None or remaining > 0:
            chunk = os.read(descriptor, 1024 * 1024 if remaining is None else min(1024 * 1024, remaining))
            if not chunk:
                break
            chunks.append(chunk)
            if remaining is not None:
                remaining -= len(chunk)
        data = b"".join(chunks)
        if limit is not None and len(data) > limit:
            raise ValueError(f"dependency {label} is too large")
        return data
    finally:
        os.close(descriptor)
def _capture_regular_relative(
    root: Path,
    relative: str,
    label: str,
    expected_size: int | None = None,
) -> tuple[str, dict[str, int]]:
    if expected_size is not None and (
        not isinstance(expected_size, int) or not 0 <= expected_size <= MAX_EXECUTABLE_BYTES
    ):
        raise ValueError(f"dependency {label} size is invalid")
    descriptor = _open_regular_relative(root, relative, label)
    digest = hashlib.sha256()
    try:
        before = os.fstat(descriptor)
        if before.st_size > MAX_EXECUTABLE_BYTES:
            raise ValueError(f"dependency {label} is too large")
        if expected_size is not None and before.st_size != expected_size:
            raise ValueError(f"dependency {label} size drift detected")
        remaining = before.st_size
        while remaining > 0:
            chunk = os.read(descriptor, min(1024 * 1024, remaining))
            if not chunk:
                break
            digest.update(chunk)
            remaining -= len(chunk)
        if os.read(descriptor, 1):
            raise ValueError(f"dependency {label} changed while hashing")
        after = os.fstat(descriptor)
        identity = lambda item: (
            item.st_dev,
            item.st_ino,
            item.st_size,
            item.st_mtime_ns,
            item.st_ctime_ns,
            item.st_mode,
        )
        if identity(before) != identity(after):
            raise ValueError(f"dependency {label} changed while hashing")
    finally:
        os.close(descriptor)
    return digest.hexdigest(), _identity_from_stat(after)
def _digest_regular_relative(
    root: Path, relative: str, label: str, expected_size: int
) -> str:
    return _capture_regular_relative(root, relative, label, expected_size)[0]
def _bounded_json(
    root: Path,
    relative: str,
    label: str,
    limit: int = MAX_CONTROL_BYTES,
) -> tuple[dict[str, object], bytes]:
    try:
        data = _read_regular_relative(root, relative, label, limit)
        value = json.loads(data)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError(f"dependency {label} is missing or invalid") from error
    if not isinstance(value, dict):
        raise ValueError(f"dependency {label} is invalid")
    return value, data
def _validate_generation_receipt(receipt: dict[str, object]) -> None:
    required = {
        "schemaVersion",
        "runtimeContractVersion",
        "checkedAt",
        "specificationSha256",
        "coreSha256",
        "environment",
        "installed",
        "tools",
        "ownership",
        "receiptIntegritySha256",
    }
    modern = receipt.get("schemaVersion") == 3 and receipt.get("runtimeContractVersion") == 4
    if modern:
        required.add("runtimes")
    if (
        not (modern or (receipt.get("schemaVersion") == 2 and receipt.get("runtimeContractVersion") == 3))
        or set(receipt) != required
        or HEX_DIGEST.fullmatch(str(receipt.get("specificationSha256", ""))) is None
        or HEX_DIGEST.fullmatch(str(receipt.get("coreSha256", ""))) is None
        or not isinstance(receipt.get("environment"), dict)
        or not isinstance(receipt.get("installed"), dict)
        or not isinstance(receipt.get("ownership"), dict)
    ):
        raise ValueError("dependency generation receipt schema is invalid")
    if modern and not isinstance(receipt.get("runtimes"), dict):
        raise ValueError("dependency generation runtime metadata is invalid")
    ownership = receipt["ownership"]
    if (
        set(ownership) != {"directories", "files", "links", "sha256", "identities"}
        or not isinstance(ownership.get("directories"), list)
        or not isinstance(ownership.get("files"), dict)
        or not isinstance(ownership.get("links"), list)
        or not isinstance(ownership.get("identities"), dict)
        or HEX_DIGEST.fullmatch(str(ownership.get("sha256", ""))) is None
    ):
        raise ValueError("dependency generation receipt ownership is invalid")
    try:
        checked = datetime.fromisoformat(str(receipt["checkedAt"]))
    except ValueError as error:
        raise ValueError("dependency generation receipt timestamp is invalid") from error
    if checked.tzinfo is None:
        raise ValueError("dependency generation receipt timestamp is invalid")
    tools = receipt.get("tools")
    if not isinstance(tools, dict) or set(tools) != REQUIRED_DISPATCHES:
        raise ValueError("dependency generation tool metadata is invalid")
    for name, record in tools.items():
        dispatch = record.get("dispatch") if isinstance(record, dict) else None
        _validate_dispatch_metadata(name, dispatch)
def _validate_dispatch_metadata(name: str, value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        raise ValueError(f"dependency generation tool metadata is invalid: {name}")
    scripts = "Scripts" if os.name == "nt" else "bin"
    python_name = "python.exe" if os.name == "nt" else "python"
    uv_name = "uv.exe" if os.name == "nt" else "uv"
    if name == "uv":
        expected = {
            "kind": "executable",
            "path": f"bootstrap/{scripts}/{uv_name}",
        }
        fields = {**expected, "sha256": value.get("sha256"), "size": value.get("size")}
        if set(value) != set(fields) or any(value.get(key) != item for key, item in expected.items()):
            raise ValueError("dependency generation tool metadata is invalid: uv")
        digest, size = value.get("sha256"), value.get("size")
    elif name in {"mempalace", "mempalace-mcp", "graphify"}:
        environment = "graphifyy" if name == "graphify" else "mempalace"
        expected = {
            "kind": "python",
            "interpreter": f"uv-tools/{environment}/{scripts}/{python_name}",
            "distribution": environment,
            "entrypoint": name,
        }
        required = set(expected) | {"interpreterSha256", "interpreterSize"}
        linked = {"interpreterLinkTarget", "interpreterTarget"}
        if set(value) not in {frozenset(required), frozenset(required | linked)} or any(
            value.get(key) != item for key, item in expected.items()
        ):
            raise ValueError(f"dependency generation tool metadata is invalid: {name}")
        if linked <= set(value) and (
            not all(isinstance(value.get(key), str) and value.get(key) for key in linked)
            or Path(str(value["interpreterLinkTarget"])).is_absolute()
            or Path(str(value["interpreterTarget"])).is_absolute()
        ):
            raise ValueError(f"dependency generation tool metadata is invalid: {name}")
        digest, size = value.get("interpreterSha256"), value.get("interpreterSize")
    elif name in {"memory", "memory-mcp"}:
        suffix = "dist/cli/main.js" if name == "memory" else "dist/mcp/server.js"
        script = str(value.get("script", "")).replace("\\", "/")
        if "node_modules/.bin/" in script or not script.endswith(".js"):
            raise ValueError(f"dependency generation tool metadata is invalid: {name}")
        if value.get("kind") == "npm":
            expected = {
                "kind": "npm", "script": f"npm/node_modules/@aictx/memory/{suffix}",
                "entrypoint": name,
            }
            required = set(expected) | {"scriptSha256", "scriptSize"}
            if set(value) != required or any(value.get(key) != item for key, item in expected.items()):
                raise ValueError(f"dependency generation tool metadata is invalid: {name}")
            digest, size = value.get("scriptSha256"), value.get("scriptSize")
            if not isinstance(digest, str) or HEX_DIGEST.fullmatch(digest) is None or not isinstance(size, int) or not 0 < size <= MAX_EXECUTABLE_BYTES:
                raise ValueError(f"dependency generation tool metadata is invalid: {name}")
            return value
        expected = {
            "kind": "node",
            "executable": "node/node.exe" if os.name == "nt" else "node/bin/node",
            "script": f"npm/node_modules/@aictx/memory/{suffix}",
            "entrypoint": name,
        }
        required = set(expected) | {"executableSha256", "executableSize", "scriptSha256", "scriptSize"}
        if set(value) != required or any(value.get(key) != item for key, item in expected.items()):
            raise ValueError(f"dependency generation tool metadata is invalid: {name}")
        digest, size = value.get("executableSha256"), value.get("executableSize")
    else:
        raise ValueError(f"dependency generation tool metadata is invalid: {name}")
    if (
        not isinstance(digest, str)
        or HEX_DIGEST.fullmatch(digest) is None
        or not isinstance(size, int)
        or not 0 < size <= MAX_EXECUTABLE_BYTES
    ):
        raise ValueError(f"dependency generation tool metadata is invalid: {name}")
    return value
def _read_pointer_at(project: Path, relative: str) -> dict[str, object]:
    pointer, _ = _bounded_json(project, relative, "pointer")
    if (
        pointer.get("schemaVersion") != POINTER_SCHEMA
        or HEX_ID.fullmatch(str(pointer.get("transactionId", ""))) is None
        or pointer.get("integritySha256") != json_integrity(pointer)
        or set(pointer) != {
            "schemaVersion",
            "transactionId",
            "active",
            "previous",
            "integritySha256",
        }
    ):
        raise ValueError("dependency pointer schema or integrity is invalid")
    _validate_generation_record(pointer.get("active"))
    if pointer.get("previous") is not None:
        _validate_generation_record(pointer["previous"])
    return pointer
def _read_pointer(project: Path) -> dict[str, object]:
    return _read_pointer_at(project, POINTER_NAME)
def _authenticate_selected_generation(
    project: Path,
    active: dict[str, str],
    expected_specification_sha256: str,
    expected_core_sha256: str,
) -> tuple[Path, dict[str, object]]:
    if (
        HEX_DIGEST.fullmatch(expected_specification_sha256) is None
        or HEX_DIGEST.fullmatch(expected_core_sha256) is None
        or active["specificationSha256"] != expected_specification_sha256
        or active["coreSha256"] != expected_core_sha256
    ):
        raise ValueError("dependency generation does not match tracked specification or core")
    generation = project / GENERATIONS_NAME / active["generationId"]
    receipt, receipt_bytes = _bounded_json(
        project,
        f"{GENERATIONS_NAME}/{active['generationId']}/{RECEIPT_NAME}",
        "generation receipt",
        MAX_RECEIPT_BYTES,
    )
    if hashlib.sha256(receipt_bytes).hexdigest() != active["receiptSha256"]:
        raise ValueError("dependency generation receipt digest drift detected")
    _validate_generation_receipt(receipt)
    if receipt.get("receiptIntegritySha256") != json_integrity(receipt):
        raise ValueError("dependency generation receipt integrity drift detected")
    if receipt.get("specificationSha256") != expected_specification_sha256:
        raise ValueError("dependency generation specification digest drift detected")
    if receipt.get("coreSha256") != expected_core_sha256:
        raise ValueError("dependency generation core digest drift detected")
    return generation, receipt
def _validate_selected_generation(
    project: Path,
    active: dict[str, str],
    expected_specification_sha256: str,
    expected_core_sha256: str,
    *,
    verify_installed_core: bool,
) -> Path:
    generation, receipt = _authenticate_selected_generation(
        project,
        active,
        expected_specification_sha256,
        expected_core_sha256,
    )
    verify_sealed_ownership(generation, receipt["ownership"])
    if verify_installed_core:
        core = _read_regular_relative(
            project,
            ".chaos-engine/manifest.json",
            "installed core manifest",
            MAX_CONTROL_BYTES,
        )
        if hashlib.sha256(core).hexdigest() != expected_core_sha256:
            raise ValueError("dependency installed core digest drift detected")
    return generation
def active_generation(
    project: Path,
    *,
    expected_specification_sha256: str,
    expected_core_sha256: str,
) -> tuple[Path, dict[str, object]]:
    project = project.absolute()
    pointer = _read_pointer(project)
    active = _validate_generation_record(pointer.get("active"))
    generation = _validate_selected_generation(
        project,
        active,
        expected_specification_sha256,
        expected_core_sha256,
        verify_installed_core=True,
    )
    return generation, pointer
def pointer_records(project: Path) -> dict[str, object]:
    """Return authenticated active/previous records without accepting paths."""
    return _read_pointer(project.absolute())
def validated_previous(
    project: Path,
    expected_specification_sha256: str,
    expected_core_sha256: str,
    *,
    runner=None,
) -> dict[str, str]:
    """Validate and probe the compatible previous generation before rollback."""
    project = project.absolute()
    pointer = _read_pointer(project)
    previous = _validate_generation_record(pointer.get("previous"))
    generation = _validate_selected_generation(
        project,
        previous,
        expected_specification_sha256,
        expected_core_sha256,
        verify_installed_core=False,
    )
    receipt, _ = _bounded_json(
        project,
        f"{GENERATIONS_NAME}/{previous['generationId']}/{RECEIPT_NAME}",
        "generation receipt",
        MAX_RECEIPT_BYTES,
    )
    environment = os.environ.copy()
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    execute = runner or run_command
    probes = {
        "uv": ["--version"],
        "mempalace": ["--version"],
        "mempalace-mcp": ["--help"],
        "graphify": ["--version"],
        "memory": ["--help"],
        "memory-mcp": ["--help"],
    }
    for name, arguments in probes.items():
        execute(dispatch_command(generation, receipt, name, arguments), environment)
    return previous
def probe_active(
    project: Path,
    expected_specification_sha256: str,
    expected_core_sha256: str,
    *,
    runner=None,
) -> None:
    """Actively probe every exact dispatch from the selected generation."""
    project = project.absolute()
    generation, pointer = active_generation(
        project,
        expected_specification_sha256=expected_specification_sha256,
        expected_core_sha256=expected_core_sha256,
    )
    active = _validate_generation_record(pointer["active"])
    receipt, _ = _bounded_json(
        project,
        f"{GENERATIONS_NAME}/{active['generationId']}/{RECEIPT_NAME}",
        "generation receipt",
        MAX_RECEIPT_BYTES,
    )
    environment = os.environ.copy()
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    execute = runner or run_command
    for name, arguments in {
        "uv": ["--version"],
        "mempalace": ["--version"],
        "mempalace-mcp": ["--help"],
        "graphify": ["--version"],
        "memory": ["--help"],
        "memory-mcp": ["--help"],
    }.items():
        execute(dispatch_command(generation, receipt, name, arguments), environment)
def dependency_heal_fix_next() -> str:
    """Actionable restore path when the dependency receipt/pointer is missing (#5586)."""
    cli = python_cli()
    return (
        f"run the ChaosEngine install one-liner from self-install.md "
        f"(or `{cli} chaos-engine/bootstrap.py` / `{cli} .chaos-engine/install.py install` "
        f"from a source checkout), then `{cli} .chaos-engine/install.py doctor --project .`"
    )
def _shared_account_receipt(project: Path) -> Path | None:
    """Receipt recorded for this origin by another checkout. Missing stores stay local."""
    finder = _stores_namespace().get("registered_account_receipt")
    if not callable(finder):
        return None
    found = finder(project)
    return found if isinstance(found, Path) else None
_PROJECT_SCOPE_MARKERS = (".chaos-engine", ".chaos-engine-hosts.json", ".chaos-engine-state", ACCOUNT_RECEIPT_NAME)
def _user_account_receipt(project: Path) -> Path | None:
    if any(os.path.lexists(project / m) or is_link_or_reparse(project / m) for m in _PROJECT_SCOPE_MARKERS):
        return None
    try:
        cand = user_data_dir() / ACCOUNT_RECEIPT_NAME
    except (ImportError, OSError, RuntimeError, ValueError, NotImplementedError):
        return None
    return cand if cand.is_file() and not is_link_or_reparse(cand) else None
def active_dispatch(project: Path, tool: str, arguments: list[str]) -> list[str]:
    """Resolve one account command, falling back to authenticated legacy generations."""
    project = project.absolute()
    account_path = project / ACCOUNT_RECEIPT_NAME
    shared = None
    has_local = account_path.is_file() and not is_link_or_reparse(account_path)
    if not has_local:
        shared = _shared_account_receipt(project)
    pointer_path = project / POINTER_NAME
    if not has_local and shared is None and not (pointer_path.exists() or is_link_or_reparse(pointer_path)):
        shared = _user_account_receipt(project)
    if has_local or shared is not None:
        receipt = read_account_receipt(project) if shared is None else read_account_receipt(project, path=shared)
        commands = receipt["commands"]
        command = commands.get(tool) if isinstance(commands, dict) else None
        if not isinstance(command, str) or not Path(command).is_absolute():
            raise ValueError(f"account dependency tool dispatch is missing: {tool}")
        resolved = Path(command).resolve(strict=True)
        if not resolved.is_file() or (os.name != "nt" and not os.access(resolved, os.X_OK)):
            raise ValueError(f"account dependency tool dispatch is unhealthy: {tool}")
        return [str(resolved), *arguments]
    if not (pointer_path.exists() or is_link_or_reparse(pointer_path)):
        raise ValueError(
            "dependency pointer is missing or invalid. "
            f"fix-next: {dependency_heal_fix_next()}"
        )
    try:
        pointer = _read_pointer(project)
        active = _validate_generation_record(pointer.get("active"))
        generation, receipt = _authenticate_selected_generation(
            project,
            active,
            active["specificationSha256"],
            active["coreSha256"],
        )
    except (OSError, ValueError) as error:
        message = str(error)
        if "fix-next:" in message.casefold():
            raise
        raise ValueError(
            f"{message}. fix-next: {dependency_heal_fix_next()}"
        ) from error
    return dispatch_command(generation, receipt, tool, arguments)
def dispatch_command(
    generation: Path,
    receipt: dict[str, object],
    tool: str,
    arguments: list[str],
) -> list[str]:
    tools = receipt.get("tools")
    record = tools.get(tool) if isinstance(tools, dict) else None
    dispatch = record.get("dispatch") if isinstance(record, dict) else None
    if not isinstance(dispatch, dict):
        raise ValueError(f"dependency tool dispatch is missing: {tool}")
    dispatch = _validate_dispatch_metadata(tool, dispatch)
    if dispatch.get("kind") == "python":
        relative = dispatch.get("interpreter")
        distribution = dispatch.get("distribution")
        entrypoint = dispatch.get("entrypoint")
        expected_digest = dispatch.get("interpreterSha256")
        expected_size = dispatch.get("interpreterSize")
        if not all(
            isinstance(item, str) and item
            for item in (relative, distribution, entrypoint, expected_digest)
        ) or HEX_DIGEST.fullmatch(str(expected_digest)) is None:
            raise ValueError(f"dependency Python dispatch is invalid: {tool}")
        interpreter = generation / str(relative)
        try:
            target = str(relative)
            if "interpreterLinkTarget" in dispatch:
                if not interpreter.is_symlink():
                    raise ValueError("recorded interpreter link is missing")
                link_target = os.readlink(interpreter)
                if link_target != dispatch["interpreterLinkTarget"]:
                    raise ValueError("recorded interpreter link target drift detected")
                resolved = _managed_link_target(generation, interpreter)
                target = resolved.relative_to(generation).as_posix()
                if target != dispatch["interpreterTarget"]:
                    raise ValueError("recorded interpreter terminal target drift detected")
            actual_digest = _digest_regular_relative(
                generation, target, f"Python interpreter for {tool}", expected_size  # type: ignore[arg-type]
            )
        except ValueError as error:
            raise ValueError(
                f"dependency Python interpreter is unsafe or a link: {tool}"
            ) from error
        if actual_digest != expected_digest:
            raise ValueError(f"dependency Python interpreter drift detected: {tool}")
        return [
            str(interpreter),
            "-c",
            PYTHON_DISPATCH,
            str(distribution),
            str(entrypoint),
            *arguments,
        ]
    if dispatch.get("kind") == "executable":
        relative = str(dispatch["path"])
        digest = _digest_regular_relative(
            generation,
            relative,
            f"executable for {tool}",
            dispatch["size"],  # type: ignore[arg-type]
        )
        if digest != dispatch["sha256"]:
            raise ValueError(f"dependency executable drift detected: {tool}")
        return [str(generation / relative), *arguments]
    if dispatch.get("kind") == "node":
        executable_relative = str(dispatch["executable"])
        executable_digest = _digest_regular_relative(
            generation, executable_relative, f"Node executable for {tool}", dispatch["executableSize"]  # type: ignore[arg-type]
        )
        if executable_digest != dispatch["executableSha256"]:
            raise ValueError(f"dependency Node executable drift detected: {tool}")
        relative = str(dispatch["script"])
        script = generation / relative
        require_javascript_entrypoint(script, relative)
        digest = _digest_regular_relative(
            generation,
            relative,
            f"npm script for {tool}",
            dispatch["scriptSize"],  # type: ignore[arg-type]
        )
        if digest != dispatch["scriptSha256"]:
            raise ValueError(f"dependency npm script drift detected: {tool}")
        return [str(generation / executable_relative), str(script), *arguments]
    if dispatch.get("kind") == "npm":
        relative = str(dispatch["script"])
        script = generation / relative
        require_javascript_entrypoint(script, relative)
        digest = _digest_regular_relative(
            generation, relative, f"npm script for {tool}", dispatch["scriptSize"]  # type: ignore[arg-type]
        )
        if digest != dispatch["scriptSha256"]:
            raise ValueError(f"dependency npm script drift detected: {tool}")
        return [shutil.which("node") or "node", str(script), *arguments]
    raise ValueError(f"dependency tool dispatch kind is unsupported: {tool}")
def generation_environment(generation: Path, transaction: Path) -> dict[str, str]:
    return {
        "UV_TOOL_DIR": str(generation / "uv-tools"),
        "UV_TOOL_BIN_DIR": str(transaction / "bin"),
        "UV_CACHE_DIR": str(transaction / "uv-cache"),
        "UV_PYTHON_INSTALL_DIR": str(generation / "uv-python"),
        "UV_PYTHON_BIN_DIR": str(transaction / "python-bin"),
        "UV_LINK_MODE": "copy",
        "NPM_CONFIG_PREFIX": str(generation / "npm"),
        "NPM_CONFIG_CACHE": str(transaction / "npm-cache"),
        "PIP_NO_CACHE_DIR": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
def graphify_with_flags(extras: object) -> list[str]:
    """One ``--with`` argument per Graphify extra. One extra stays one flag."""
    if not isinstance(extras, (list, tuple)) or not extras:
        raise ValueError("tool dependency specification is invalid")
    flags: list[str] = []
    for dependency in extras:
        if not isinstance(dependency, str) or not dependency.strip():
            raise ValueError("tool dependency specification is invalid")
        flags.extend(("--with", dependency))
    return flags
def generation_install_plan(
    generation: Path, specification: dict[str, object]
) -> dict[str, list[list[str]]]:
    if specification.get("schemaVersion") == 3:
        validate_runtime_specification(specification)
    tools = specification.get("tools")
    if specification.get("schemaVersion") not in {2, 3} or not isinstance(tools, dict):
        raise ValueError("dependency specification schema is unsupported")
    scripts = "Scripts" if os.name == "nt" else "bin"
    bootstrap = generation / "bootstrap"
    uv = executable(bootstrap / scripts, "uv")
    node = str(owned_node(generation))
    npm_cli = generation / (
        "node/node_modules/npm/bin/npm-cli.js" if os.name == "nt"
        else "node/lib/node_modules/npm/bin/npm-cli.js"
    )
    graphify = tools.get("graphify")
    mempalace = tools.get("mempalace")
    python_runtime = specification.get("runtimes", {}).get("python", {})
    python_version = python_runtime.get("version") if isinstance(python_runtime, dict) else None
    if not isinstance(python_version, str) or re.fullmatch(r"3\.\d+", python_version) is None:
        raise ValueError("Python runtime specification is invalid")
    if not isinstance(graphify, dict) or not isinstance(mempalace, dict):
        raise ValueError("tool dependency specification is invalid")
    uv_commands = [[uv, "--version"]] if os.path.isfile(uv) else [
        [sys.executable, "-m", "venv", "--copies", str(bootstrap)],
        [executable(bootstrap / scripts, "python"), "-m", "pip", "install", "--no-cache-dir", "--upgrade", str(tools["uv"]["package"])],  # type: ignore[index]
    ]
    return {
        "uv": uv_commands,
        "mempalace": [[
            uv,
            "tool",
            "install",
            "--no-cache",
            "--managed-python",
            "--python",
            python_version,
            "--link-mode",
            "copy",
            *graphify_with_flags(mempalace.get("with")),
            str(mempalace["package"]),
        ]],
        "graphify": [[
            uv,
            "tool",
            "install",
            "--no-cache",
            "--managed-python",
            "--python",
            python_version,
            "--link-mode",
            "copy",
            *graphify_with_flags(graphify.get("with")),
            str(graphify["package"]),
        ]],
        "memory": [[
            node,
            str(npm_cli),
            "install",
            "--ignore-scripts",
            "--prefix",
            str(generation / "npm"),
            str(tools["memory"]["package"]),  # type: ignore[index]
        ]],
    }
def _generation_dispatches(generation: Path) -> dict[str, dict[str, object]]:
    scripts = "Scripts" if os.name == "nt" else "bin"
    python_name = "python.exe" if os.name == "nt" else "python"
    uv_name = "uv.exe" if os.name == "nt" else "uv"
    def file_record(path: Path) -> tuple[str, int]:
        if is_link_or_reparse(path) or not path.is_file():
            raise ValueError(f"dependency entrypoint is missing or unsafe: {path}")
        return sha256(path), path.stat().st_size
    uv = generation / f"bootstrap/{scripts}/{uv_name}"
    uv_digest, uv_size = file_record(uv)
    records: dict[str, dict[str, object]] = {
        "uv": {"dispatch": {"kind": "executable", "path": uv.relative_to(generation).as_posix(), "sha256": uv_digest, "size": uv_size}}
    }
    for name, environment, distribution in (
        ("mempalace", "mempalace", "mempalace"),
        ("mempalace-mcp", "mempalace", "mempalace"),
        ("graphify", "graphifyy", "graphifyy"),
    ):
        interpreter = generation / f"uv-tools/{environment}/{scripts}/{python_name}"
        link_metadata: dict[str, object] = {}
        if interpreter.is_symlink():
            link_target = os.readlink(interpreter)
            if Path(link_target).is_absolute():
                raise ValueError(f"dependency entrypoint link is not canonical: {interpreter}")
            target = _managed_link_target(generation, interpreter)
            digest, size = file_record(target)
            link_metadata = {
                "interpreterLinkTarget": link_target,
                "interpreterTarget": target.relative_to(generation).as_posix(),
            }
        else:
            digest, size = file_record(interpreter)
        records[name] = {"dispatch": {
            "kind": "python",
            "interpreter": interpreter.relative_to(generation).as_posix(),
            "interpreterSha256": digest,
            "interpreterSize": size,
            "distribution": distribution,
            "entrypoint": name,
            **link_metadata,
        }}
    for name, suffix in (
        ("memory", "dist/cli/main.js"),
        ("memory-mcp", "dist/mcp/server.js"),
    ):
        script = memory_javascript(generation, name)
        require_javascript_entrypoint(script, script.relative_to(generation).as_posix())
        digest, size = file_record(script)
        node = owned_node(generation)
        records[name] = {"dispatch": (
            {**node_dispatch(generation, script), "entrypoint": name}
            if node.is_file() else {
                "kind": "npm", "script": script.relative_to(generation).as_posix(),
                "scriptSha256": digest, "scriptSize": size, "entrypoint": name,
            }
        )}
    return records
def _verify_dispatch_set(
    generation: Path, records: dict[str, dict[str, object]]
) -> None:
    for name in REQUIRED_DISPATCHES:
        dispatch = _validate_dispatch_metadata(name, records[name]["dispatch"])
        if dispatch["kind"] == "python":
            path, digest, size = (
                dispatch.get("interpreterTarget", dispatch["interpreter"]),
                dispatch["interpreterSha256"],
                dispatch["interpreterSize"],
            )
        elif dispatch["kind"] == "node":
            path, digest, size = (
                dispatch["executable"],
                dispatch["executableSha256"],
                dispatch["executableSize"],
            )
        elif dispatch["kind"] == "npm":
            path, digest, size = dispatch["script"], dispatch["scriptSha256"], dispatch["scriptSize"]
        else:
            path, digest, size = dispatch["path"], dispatch["sha256"], dispatch["size"]
        actual = _digest_regular_relative(
            generation,
            str(path),
            f"dispatch target for {name}",
            size,  # type: ignore[arg-type]
        )
        if actual != digest:
            raise ValueError(f"dependency dispatch digest drift detected: {name}")
