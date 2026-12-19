from __future__ import annotations
_PROBE_STDERR_LIMIT = 4096
_APP_CONTROL_MARKERS = (
    "application control policy has blocked",
    "os error 4551",
    "os error 1260",
    "error_system_integrity_policy_violation",
    "error_access_disabled_by_policy",
    "failed to spawn python child process",
)
_REG_APP_CONTROL_PATH = r"SYSTEM\CurrentControlSet\Control\CI\Policy"
_REG_APP_CONTROL_VALUE = "VerifiedAndReputablePolicyState"

def _probe_stderr_tail(*values: object) -> str:
    text = "\n".join(
        rendered
        for value in values
        if value is not None and (rendered := _probe_text(value))
    )
    return _redact_probe_text(text)[-_PROBE_STDERR_LIMIT:].strip()


def classify_probe_failure(
    exit_code: object,
    stderr: object,
    *,
    error: BaseException | None = None,
    sac_state: object = None,
) -> str | None:
    """Classify an OS code-integrity block from ExitCode/stderr evidence."""
    del sac_state
    winerror = getattr(error, "winerror", None) if error is not None else None
    if exit_code in {4551, 1260} or winerror in {4551, 1260}:
        return "code-integrity-blocked"
    chunks = [
        _probe_text(stderr),
        _probe_text(getattr(error, "stderr", None)) if error is not None else "",
        _probe_text(getattr(error, "stdout", None)) if error is not None else "",
        _probe_text(getattr(error, "output", None)) if error is not None else "",
        _probe_text(error) if error is not None else "",
    ]
    blob = "\n".join(chunks).casefold()
    if any(marker in blob for marker in _APP_CONTROL_MARKERS):
        return "code-integrity-blocked"
    return None


def windows_app_control_enforced(*, platform_name: str | None = None, reg_reader=None) -> bool:
    """True when Smart App Control's VerifiedAndReputablePolicyState is 1.

    Safe no-op on non-Windows or when the registry key is absent. ``reg_reader``
    is injectable for tests and may accept (path, value), (root, path, value),
    or (path) returning a mapping.
    """
    host = platform_name if platform_name is not None else sys.platform
    if str(host).casefold() not in {"win32", "windows", "nt"}:
        return False
    reader = reg_reader
    if reader is None:
        try:
            import winreg
        except ImportError:
            return False

        def reader(path, value):
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as key:
                return winreg.QueryValueEx(key, value)[0]

    value = None
    try:
        try:
            value = reader(_REG_APP_CONTROL_PATH, _REG_APP_CONTROL_VALUE)
        except TypeError:
            try:
                value = reader(
                    "HKLM", _REG_APP_CONTROL_PATH, _REG_APP_CONTROL_VALUE
                )
            except TypeError:
                value = reader(_REG_APP_CONTROL_PATH)
    except (OSError, ImportError, KeyError, ValueError, AttributeError):
        return False
    if isinstance(value, dict):
        value = value.get(_REG_APP_CONTROL_VALUE)
    if isinstance(value, (list, tuple)) and value:
        value = value[0]
    try:
        return int(value) == 1
    except (TypeError, ValueError):
        return str(value).strip().casefold() in {"1", "true", "enabled", "on"}


def probe_account_dependency(
    name: str,
    executable_path: str,
    contract: dict[str, object],
    *,
    runner=subprocess.run,
    timeout: float | int | None = None,
    command_prefix: list[str] | None = None,
) -> dict[str, object]:
    """Run bounded version and functional probes for one account executable."""
    probe = contract.get("probe")
    if not isinstance(probe, list) or not all(isinstance(item, str) for item in probe):
        raise ValueError(f"dependency probe contract is invalid: {name}")
    if command_prefix:
        command = [*command_prefix, *probe[1:]]
    else:
        command = [executable_path, *_shim_arguments(_probe_path(executable_path)), *probe[1:]]
    if os.name == "nt" and executable_path.lower().endswith((".cmd", ".bat")):
        command = ["cmd", "/c", *command]
    environment = {
        key: value
        for key, value in os.environ.items()
        if key.upper() not in {"AUTHORIZATION", "TOKEN", "API_KEY"}
        and not _SECRET_KEY.search(key)
    }
    environment["PATH"] = _account_search_path()
    timeout_seconds = _probe_timeout_seconds(timeout)
    evidence: dict[str, object] = {
        "argv": [_redact_probe_text(part) for part in command],
        "executable": _redact_probe_text(executable_path),
    }

    def invoke():
        return runner(
            command,
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout_seconds,
            env=environment,
        )

    def failure(
        detail: str,
        *,
        exit_code: object,
        stderr_tail: str,
        error: BaseException | None = None,
        retried: bool = False,
    ) -> dict[str, object]:
        classification = classify_probe_failure(
            exit_code, stderr_tail, error=error, sac_state=windows_app_control_enforced()
        )
        failed: dict[str, object] = {
            "healthy": False,
            "version": None,
            "detail": detail,
            "exitCode": exit_code,
            "stderrTail": stderr_tail,
            **evidence,
            "classification": classification,
        }
        if retried:
            failed["retriedOnTimeout"] = True
        if error is not None:
            winerror = getattr(error, "winerror", None)
            errno_value = getattr(error, "errno", None)
            if winerror is not None:
                failed["winError"] = winerror
                failed["winerror"] = winerror
            if errno_value is not None:
                failed["errno"] = errno_value
        if classification == "code-integrity-blocked":
            failed["code"] = "CE-OS-APP-CONTROL-BLOCKED"
            failed["fixNext"] = APP_CONTROL_FIX_NEXT
        return _retry_unsigned_launcher(
            name, executable_path, contract, failed,
            runner=runner, timeout=timeout_seconds, command_prefix=command_prefix,
        )

    retried = False
    try:
        result = invoke()
    except subprocess.TimeoutExpired as error:
        retried = True
        first_tail = _probe_stderr_tail(
            getattr(error, "stdout", None), getattr(error, "stderr", None),
            getattr(error, "output", None),
        )
        try:
            result = invoke()
        except subprocess.TimeoutExpired as retry_error:
            tail = first_tail or _probe_stderr_tail(
                getattr(retry_error, "stdout", None),
                getattr(retry_error, "stderr", None),
                getattr(retry_error, "output", None),
            )
            return failure(
                "timeout",
                exit_code=None,
                stderr_tail=tail,
                error=retry_error,
                retried=True,
            )
        except (OSError, subprocess.SubprocessError) as retry_error:
            return failure(
                _failure_text(retry_error),
                exit_code=None,
                stderr_tail=first_tail,
                error=retry_error,
                retried=True,
            )
    except (OSError, subprocess.SubprocessError) as error:
        return failure(
            _failure_text(error),
            exit_code=None,
            stderr_tail=_probe_stderr_tail(
                getattr(error, "stdout", None),
                getattr(error, "stderr", None),
                getattr(error, "output", None),
            ),
            error=error,
        )
    output = f"{result.stdout or ''}\n{result.stderr or ''}".strip()
    version = _version_from_output(output)
    if name == "java":
        build = re.search(r"(?<!\d)(\d+\.\d+(?:\.\d+)+\+\d+)", output)
        if build:
            version = build.group(1)
    extra_import = None
    if name == "graphify" and result.returncode == 0:
        extra_import = _probe_graphify_extra_import(executable_path, runner, environment)
    elif name == "mempalace" and result.returncode == 0:
        extra_import = _probe_mempalace_extra_import(executable_path, runner, environment)
    detail = "passed" if result.returncode == 0 else f"exit-{result.returncode}"
    if extra_import is False:
        detail = "extra-import-failed"
    probed = {
        "healthy": result.returncode == 0,
        "version": version,
        "detail": detail,
        "exitCode": result.returncode,
        **evidence,
        "classification": classify_probe_failure(
            result.returncode
            if result.returncode != 0 else None,
            output if result.returncode != 0 else "",
            sac_state=windows_app_control_enforced(),
        ),
    }
    if result.returncode != 0:
        probed["stderrTail"] = _probe_stderr_tail(result.stderr, result.stdout)
    if retried:
        probed["retriedOnTimeout"] = True
    if probed.get("classification") == "code-integrity-blocked":
        probed["code"] = "CE-OS-APP-CONTROL-BLOCKED"
        probed["fixNext"] = APP_CONTROL_FIX_NEXT
    if extra_import is not None:
        probed["extraImport"] = extra_import
    return _retry_unsigned_launcher(
        name, executable_path, contract, probed,
        runner=runner, timeout=timeout, command_prefix=command_prefix,
    )


def _retry_unsigned_launcher(
    name: str,
    executable_path: str,
    contract: dict[str, object],
    result: dict[str, object],
    *,
    runner,
    timeout,
    command_prefix: list[str] | None,
) -> dict[str, object]:
    """Retry graphify/mempalace via ``.cmd`` or signed ``python -m`` after SAC."""
    if command_prefix is not None or name not in {"graphify", "mempalace"}:
        return result
    if result.get("classification") != "code-integrity-blocked":
        return result
    for prefix in _unsigned_launcher_prefixes(name, executable_path):
        retried = probe_account_dependency(
            name,
            executable_path,
            contract,
            runner=runner,
            timeout=timeout,
            command_prefix=prefix,
        )
        if retried.get("classification") == "code-integrity-blocked":
            continue
        retried["launcherFallback"] = prefix
        retried["executable"] = prefix[0]
        return retried
    result["taskImpact"] = "advisory"
    result["status"] = "degraded"
    result["sacFallbackExhausted"] = True
    result["fixNext"] = _optional_store_fix_next(name)
    return result


def _graphify_uv_tool_roots() -> list[Path]:
    """Candidate uv tool roots. Windows uv defaults to %APPDATA%\\uv\\tools."""
    roots: list[Path] = []
    seen: set[str] = set()

    def add(path: Path | None) -> None:
        if path is None:
            return
        key = os.path.normcase(str(path))
        if not key or key in seen:
            return
        seen.add(key)
        roots.append(path)

    tool_dir = os.environ.get("UV_TOOL_DIR", "").strip()
    if tool_dir:
        add(Path(tool_dir))
    appdata = os.environ.get("APPDATA", "").strip()
    if appdata:
        add(Path(appdata) / "uv" / "tools")
    local_appdata = os.environ.get("LOCALAPPDATA", "").strip()
    if local_appdata:
        add(Path(local_appdata) / "uv" / "tools")
    home = _user_home()
    add(home / "AppData" / "Roaming" / "uv" / "tools")
    add(home / ".local" / "share" / "uv" / "tools")
    return roots


def _graphifyy_venv_python(tool_root: Path) -> str | None:
    """Interpreter inside one ``graphifyy`` uv tool environment."""
    for relative in (Path("Scripts") / "python.exe", Path("bin") / "python"):
        candidate = tool_root / relative
        if candidate.is_file():
            return str(candidate)
    return None


def _graphifyy_root_containing(path: Path) -> Path | None:
    """``graphifyy`` directory that contains this launcher, if any."""
    parts = path.parts
    for index, part in enumerate(parts):
        if part.casefold() == "graphifyy":
            return Path(*parts[: index + 1])
    return None


def _graphify_sibling_python(path: Path) -> str | None:
    """Sibling interpreter only when the launcher sits inside ``graphifyy``."""
    names = {parent.name.casefold() for parent in path.parents}
    parent_name = path.parent.parent.name.casefold() if path.parent != path.parent.parent else ""
    if "graphifyy" not in names and parent_name != "graphifyy":
        return None
    for name in ("python.exe", "python"):
        candidate = path.parent / name
        if candidate.is_file():
            return str(candidate)
    return None


def _graphify_tool_python(executable_path: str) -> str | None:
    """Interpreter from a uv tool shim. ``--version`` does not import extras.

    A Windows ``graphify.exe`` is a binary launcher with no shebang. A
    ``python.exe`` beside that shim in ``~/.local/bin`` is not the tool
    environment. uv on Windows keeps the environment under ``%APPDATA%\\uv\\tools``.
    """
    path = Path(executable_path)
    try:
        with path.open("rb") as handle:
            first = handle.readline(512)
    except OSError:
        first = b""
    if first.startswith(b"#!"):
        line = first[2:].decode("utf-8", "replace").strip()
        if line:
            parts = shlex.split(line)
            if parts:
                if Path(parts[0]).name in {"env", "env.exe"} and len(parts) >= 2:
                    return parts[-1]
                return parts[0]
    for root in _graphify_uv_tool_roots():
        found = _graphifyy_venv_python(root / "graphifyy")
        if found:
            return found
    contained = _graphifyy_root_containing(path)
    if contained is not None:
        found = _graphifyy_venv_python(contained)
        if found:
            return found
    return _graphify_sibling_python(path)


def _signed_module_python(tool_name: str, executable_path: str) -> str | None:
    """Signed venv interpreter beside an unsigned uv console-script launcher."""
    parent = Path(executable_path).parent
    if parent.name.casefold() == "scripts":
        for item in ("python.exe", "python"):
            candidate = parent / item
            if candidate.is_file():
                return str(candidate)
    if tool_name == "graphify":
        return _graphify_tool_python(executable_path)
    return None


def optional_store_cmd_path(executable_path: str) -> Path | None:
    """Sibling ``.cmd`` shim for an optional-store uv ``.exe``."""
    path = Path(executable_path)
    stem = path.stem.casefold()
    if stem not in {"graphify", "mempalace"}:
        return None
    if path.suffix.casefold() == ".exe":
        return path.with_suffix(".cmd")
    return path.parent / f"{path.stem}.cmd"


def write_optional_store_cmd_shim(executable_path: str, python: str) -> str | None:
    """Write a ``.cmd`` shim that launches the store via signed ``python -m``.

    An existing shim is reused. A write failure stays non-fatal.
    """
    cmd = optional_store_cmd_path(executable_path)
    if cmd is None or not python:
        return None
    if cmd.is_file():
        return str(cmd)
    stem = Path(executable_path).stem
    body = f'@echo off\r\n"{python}" -m {stem} %*\r\n'
    try:
        cmd.write_text(body, encoding="utf-8")
    except OSError:
        return None
    return str(cmd)


def _unsigned_launcher_prefixes(tool_name: str, executable_path: str) -> list[list[str]]:
    """``.cmd`` then ``python -m`` when SAC blocks an unsigned uv ``.exe``."""
    prefixes: list[list[str]] = []
    path = Path(executable_path)
    if path.suffix.casefold() == ".exe":
        cmd = path.with_suffix(".cmd")
        if cmd.is_file():
            prefixes.append([str(cmd)])
    python = _signed_module_python(tool_name, executable_path)
    if python:
        prefixes.append([python, "-m", tool_name])
    return prefixes


def _optional_store_fix_next(tool_name: str) -> str:
    flag = tool_name[:1].upper() + tool_name[1:]
    return (
        f"Windows: rerun with -Without{flag} (PowerShell) or --without-{tool_name} (bash), "
        "or use signed python.org Python."
    )


def _cpython_version_token(executable: str, runner) -> str | None:
    """``major.minor.micro`` from one interpreter, or None when it cannot run."""
    try:
        result = runner(
            [executable, "-c", "import sys; print('%d.%d.%d' % sys.version_info[:3])"],
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    text = (getattr(result, "stdout", "") or "").strip()
    if getattr(result, "returncode", 1) != 0:
        return None
    if re.fullmatch(r"\d+\.\d+\.\d+", text):
        return text
    return None


def _which_on_path(which, name: str, search_path: str) -> str | None:
    """Call ``which`` with ``path=search_path``, keeping 1-arg test fakes working."""
    try:
        found = which(name, path=search_path)
    except TypeError:
        found = which(name)
    return found if isinstance(found, str) and found else None


def _locate_repair_command(project: Path, name: str, which, search_path: str) -> str | None:
    """Resolve an account CLI even when ``~/.local/bin`` is not on the runner PATH."""
    found = _which_on_path(which, name, search_path)
    if not found and os.name == "nt":
        found = _which_on_path(which, f"{name}.exe", search_path)
    if found:
        return found
    try:
        receipt = read_account_receipt(project)
    except ValueError:
        receipt = None
    if isinstance(receipt, dict):
        commands = receipt.get("commands")
        recorded = commands.get(name) if isinstance(commands, dict) else None
        if isinstance(recorded, str) and recorded.strip() and Path(recorded).is_file():
            return recorded
    if which is shutil.which:
        candidate = account_tool_bin() / (f"{name}.exe" if os.name == "nt" else name)
        if candidate.is_file():
            return str(candidate)
    return None


def _repair_account_tool_extra_if_present(
    tool_name: str,
    project: Path,
    specification: dict[str, object],
    *,
    runner=subprocess.run,
    which=shutil.which,
) -> str:
    """Reinstall pinned extras for an already-installed tool when its extraImport probe fails."""
    validate_runtime_specification(specification)
    search_path = _account_search_path()
    executable = _locate_repair_command(project, tool_name, which, search_path)
    if not isinstance(executable, str) or not executable:
        return "absent"
    contracts = specification.get("dependencies")
    contract = contracts.get(tool_name) if isinstance(contracts, dict) else None
    if not isinstance(contract, dict):
        return "absent"
    probed = probe_account_dependency(tool_name, executable, contract, runner=runner)
    if probed.get("classification") == "code-integrity-blocked":
        raise DependencyVerificationError(
            f"dependency verification failed: {tool_name}: broken "
            "(App Control block) at " + _redact_probe_text(executable),
            unhealthy=(tool_name,),
            components={
                tool_name: {
                    key: probed.get(key)
                    for key in (
                        "status", "detail", "exitCode", "executable",
                        "classification", "stderrTail", "argv",
                    )
                }
            },
            code="CE-OS-APP-CONTROL-BLOCKED",
            fix_next=APP_CONTROL_FIX_NEXT,
        )
    if probed.get("healthy") is not True:
        return "absent"
    if probed.get("extraImport") is not False:
        return "current"
    uv = _locate_repair_command(project, "uv", which, search_path)
    if not isinstance(uv, str) or not uv:
        raise RuntimeError(f"dependency verification failed: {tool_name}")
    python = (
        _graphify_tool_python(executable)
        if tool_name == "graphify"
        else _mempalace_tool_python(executable)
    )
    python_version = _cpython_version_token(python, runner) if python else None
    if not python_version:
        python_version = _pinned_runtime_version(specification, "python")
    if not python_version:
        raise RuntimeError(f"dependency verification failed: {tool_name}")
    npm = _locate_repair_command(project, "npm", which, search_path) or "npm"
    python_executable, _python_status, python_preference = _resolve_account_python(
        specification
    )
    plan = account_tool_plan(
        project,
        specification,
        actions={tool_name: "repaired"},
        executables={"uv": uv, "npm": npm},
        resolved_versions={"python": python_version, tool_name: None},
        python_executable=python_executable,
        python_preference=python_preference,
    )
    for command in plan.get(tool_name, []):
        if is_uv_tool_install_command(command):
            run_uv_tool_install_with_lock(command, project, runner=runner)
        else:
            _run_account_command(command, project, runner=runner)
    checked = probe_account_dependency(tool_name, executable, contract, runner=runner)
    if checked.get("extraImport") is False:
        raise RuntimeError(f"dependency verification failed: {tool_name}")
    return "repaired"


def repair_graphify_extra_if_present(
    project: Path,
    specification: dict[str, object],
    *,
    runner=subprocess.run,
    which=shutil.which,
) -> str:
    """Reinstall graphify extras when the tool is present and anyio does not import."""
    return _repair_account_tool_extra_if_present(
        "graphify", project, specification, runner=runner, which=which
    )


def repair_mempalace_extra_if_present(
    project: Path,
    specification: dict[str, object],
    *,
    runner=subprocess.run,
    which=shutil.which,
) -> str:
    """Reinstall mempalace extras when the tool is present and tokenizers lacks enable_truncation."""
    return _repair_account_tool_extra_if_present(
        "mempalace", project, specification, runner=runner, which=which
    )


def _mempalace_tool_python(executable_path: str) -> str | None:
    """Interpreter from a mempalace uv tool shim, if a local Python binary is identifiable."""
    path = Path(executable_path)
    if path.suffix.casefold() in {".cmd", ".bat"}:
        return None
    try:
        with path.open("rb") as handle:
            first = handle.readline(512)
    except OSError:
        first = b""
    if first.startswith(b"#!"):
        line = first[2:].decode("utf-8", "replace").strip()
        if line:
            parts = shlex.split(line)
            if parts:
                cand = parts[-1] if Path(parts[0]).name in {"env", "env.exe"} and len(parts) >= 2 else parts[0]
                if Path(cand).is_file():
                    return cand
    if path.suffix.casefold() != ".exe":
        return None
    try:
        roots = _graphify_uv_tool_roots()
    except (OSError, NotImplementedError, ValueError):
        return None
    for root in roots:
        found = _graphifyy_venv_python(root / "mempalace")
        if found:
            return found
    return None


def _probe_mempalace_extra_import(
    executable_path: str, runner, environment: dict[str, str]
) -> bool | None:
    """Return False when mempalace's venv has tokenizers>=1.0 without Tokenizer.enable_truncation."""
    python = _mempalace_tool_python(executable_path)
    if not python:
        return None
    try:
        result = runner(
            [
                python,
                "-c",
                "import importlib.util, sys; "
                "sys.exit(1 if importlib.util.find_spec('tokenizers') is not None "
                "and not hasattr(__import__('tokenizers').Tokenizer, 'enable_truncation') else 0)",
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
            env=environment,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return getattr(result, "returncode", 0) == 0


def _probe_graphify_extra_import(
    executable_path: str, runner, environment: dict[str, str]
) -> bool:
    python = _graphify_tool_python(executable_path)
    if not python:
        return False
    try:
        result = runner(
            [python, "-c", "import anyio"],
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
            env=environment,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return getattr(result, "returncode", 1) == 0


def _account_search_path() -> str:
    home = _user_home()
    node_bins = sorted(
        (
            root if os.name == "nt" else root / "bin"
            for base in account_runtime_roots("node")
            if base.is_dir()
            for root in base.glob("*")
            if root.is_dir()
        ),
        key=lambda path: tuple(
            int(part)
            for part in re.findall(
                r"\d+", path.name if os.name == "nt" else path.parent.name
            )
        ),
        reverse=True,
    )
    uv_tool_bin = Path(os.environ.get("UV_TOOL_BIN_DIR") or home / ".local/bin")
    npm_prefix = Path(os.environ.get("NPM_CONFIG_PREFIX") or home / ".local")
    npm_bin = npm_prefix / ("Scripts" if os.name == "nt" else "bin")
    greenlit_bins: list[Path] = []
    for recorded in load_greenlit_commands().values():
        if usable_executable(recorded) is None:
            continue
        parent = Path(recorded).parent
        if parent not in greenlit_bins:
            greenlit_bins.append(parent)
    java_bins = []
    for base in account_runtime_roots("java"):
        if not base.is_dir():
            continue
        for root in base.glob("*"):
            for relative in (Path("bin"), Path("Contents/Home/bin")):
                candidate = root / relative
                if candidate.is_dir():
                    java_bins.append(candidate)
    extra_uv_bins: list[Path] = []
    for env_key in ("HOME", "USERPROFILE"):
        raw_home = os.environ.get(env_key, "").strip()
        if raw_home:
            env_home = Path(os.path.expandvars(os.path.expanduser(raw_home)))
            extra_uv_bins.extend((env_home / ".local/bin", env_home / ".cargo/bin"))
    candidates = [
        *greenlit_bins,
        *java_bins,
        *node_bins,
        uv_tool_bin,
        *((npm_prefix,) if os.name == "nt" else ()),
        npm_bin,
        home / ".local/bin",
        home / ".cargo/bin",
        *extra_uv_bins,
    ]
    if sys.platform == "darwin":
        brew_bins = [
            path for path in (Path("/opt/homebrew/bin"), Path("/usr/local/bin"))
            if path.is_dir()
        ]
        candidates = [*brew_bins, *candidates]
    current = os.environ.get("PATH", "")
    return os.pathsep.join([*(str(path) for path in candidates), current])


def _remember_unusable(
    notes: dict[str, tuple[str, str | None]], command: str, selected: str | None
) -> str | None:
    """Return a real launcher path, or record a Store stub or a missing one."""
    if not selected:
        notes.setdefault(command, ("missing", None))
        return None
    kind = executable_probe_kind(selected)
    if kind != "real":
        notes[command] = (kind, selected)
        return None
    notes.pop(command, None)
    return selected


def _stamp_unusable_probe(
    record: dict[str, object], notes: dict[str, tuple[str, str | None]]
) -> None:
    """Attach the unusable probe so provision can see a Store stub or a miss."""
    if not notes:
        return
    kind, path = next(iter(notes.values()))
    for candidate_kind, candidate_path in notes.values():
        if candidate_kind == "store-stub":
            kind, path = candidate_kind, candidate_path
            break
    record["probeKind"] = kind
    if path:
        record["executable"] = path


def _under_account_node_root(executable: Path) -> bool:
    resolved = executable.resolve()
    for root in account_runtime_roots("node"):
        try:
            if resolved.is_relative_to(root.resolve()):
                return True
        except (OSError, ValueError):
            continue
    return False


def _managed_node_launcher_pair(node_executable: str) -> tuple[Path, Path] | None:
    """npm and npx beside a Node that lives under the account Node root."""
    node_path = Path(node_executable)
    if not _under_account_node_root(node_path):
        return None
    npm_name, npx_name = ("npm.cmd", "npx.cmd") if os.name == "nt" else ("npm", "npx")
    parent = node_path.parent
    return parent / npm_name, parent / npx_name


def _bind_managed_node_siblings(
    commands: dict[str, str], components: dict[str, dict[str, object]]
) -> None:
    """Record the managed Node's npm and npx. A missing sibling fails closed."""
    node = commands.get("node")
    if not isinstance(node, str) or not node:
        return
    pair = _managed_node_launcher_pair(node)
    if pair is None:
        return
    npm, npx = pair
    if not npm.is_file() or not npx.is_file():
        raise ValueError("installed Node account runtime is incomplete")
    commands["npm"] = str(npm.resolve())
    commands["npx"] = str(npx.resolve())
    node_record = components.get("node")
    if not isinstance(node_record, dict):
        return
    siblings = node_record.get("siblings")
    if not isinstance(siblings, dict):
        siblings = {}
        node_record["siblings"] = siblings
    siblings["node"] = commands["node"]
    siblings["npm"] = commands["npm"]
    siblings["npx"] = commands["npx"]


def _published_command_versions(
    components: dict[str, dict[str, object]],
) -> dict[str, str]:
    versions: dict[str, str] = {}
    for component_name, component in components.items():
        version = component.get("version")
        if not isinstance(version, str) or not version:
            continue
        versions[component_name] = version
        siblings = component.get("siblings")
        if isinstance(siblings, dict):
            for command_name in siblings:
                if isinstance(command_name, str):
                    versions[command_name] = version
    return versions


def discover_account_commands(
    specification: dict[str, object], *, preferred_commands: dict[str, str] | None = None,
    which=shutil.which, runner=subprocess.run
) -> tuple[dict[str, dict[str, object]], dict[str, str]]:
    """Discover and probe every dependency, including required sibling commands."""
    contracts = specification.get("dependencies")
    if specification.get("schemaVersion") != 3 or not isinstance(contracts, dict):
        raise ValueError("dependency specification schema is unsupported")
    commands: dict[str, str] = {}
    components: dict[str, dict[str, object]] = {}
    recorded = load_greenlit_commands()
    search_path = _account_search_path()
    for name, value in contracts.items():
        if not isinstance(value, dict):
            raise ValueError(f"dependency contract is invalid: {name}")
        names = value.get("executables")
        if not isinstance(names, list) or not all(isinstance(item, str) for item in names):
            raise ValueError(f"dependency executable contract is invalid: {name}")
        sibling_paths: dict[str, str] = {}
        unusable: dict[str, tuple[str, str | None]] = {}
        for command in names:
            preferred = (preferred_commands or {}).get(command)
            if not isinstance(preferred, str) or not preferred:
                preferred = recorded.get(command)
            selected = _remember_unusable(
                unusable, command, preferred if isinstance(preferred, str) else None
            )
            if not selected or not Path(selected).is_file():
                found = _which_account_command(
                    command, which=which, search_path=search_path, runner=runner
                )
                selected = _remember_unusable(
                    unusable, command, found if isinstance(found, str) else None
                )
            if selected:
                resolved = Path(selected).resolve()
                if any(part.startswith(".chaos-engine-runtime") for part in resolved.parts):
                    continue
                sibling_paths[command] = str(resolved)
                commands[command] = sibling_paths[command]
        primary = names[0] if names else None
        if primary is None:
            components[name] = {"status": "not-applicable", "siblings": sibling_paths}
            continue
        if len(sibling_paths) != len(names):
            if name in OPTIONAL_ACCOUNT_DEPENDENCIES:
                components[name] = {
                    "status": "absent",
                    "healthy": False,
                    "version": None,
                    "taskImpact": "optional",
                    "detail": "optional-absent",
                    "siblings": sibling_paths,
                }
                continue
            missing = {
                "status": "missing",
                "healthy": False,
                "version": None,
                "siblings": sibling_paths,
            }
            _stamp_unusable_probe(missing, unusable)
            components[name] = missing
            continue
        probed = probe_account_dependency(
            name, sibling_paths[primary], value, runner=runner
        )
        # The installer upgrades a tool to the latest stable it can run.
        # A later probe, including a hook, does not fail that tool for a
        # version that differs from the pin. PATH may still hold an older copy.
        fallback = probed.get("launcherFallback")
        chosen = sibling_paths[primary]
        if isinstance(fallback, list) and fallback and isinstance(fallback[0], str):
            chosen = fallback[0]
            commands[primary] = chosen
            sibling_paths[primary] = chosen
        components[name] = {
            "status": "healthy" if probed["healthy"] else "broken",
            **probed,
            "executable": chosen,
            "siblings": sibling_paths,
        }
        if probed.get("status") == "degraded":
            components[name]["status"] = "degraded"
    _bind_managed_node_siblings(commands, components)
    publish_user_tool_paths(commands, _published_command_versions(components))
    return components, commands


def _resolve_stable_version_or_error(
    name: str, contract: dict[str, object], *, opener=urllib.request.urlopen
) -> tuple[str | None, str | None]:
    """Resolve the stable version, or return the lookup error after network retries."""
    try:
        version = resolve_stable_version(name, contract, opener=opener)
    except (OSError, ValueError, json.JSONDecodeError) as error:
        return None, _failure_text(error)
    if name == "java":
        version = _published_temurin_or_pinned(version, opener=opener)
    return version, None


def _current_system() -> str:
    return "windows" if os.name == "nt" else "macos" if sys.platform == "darwin" else "linux"


def _published_temurin_or_pinned(version: str, *, opener=urllib.request.urlopen) -> str:
    """Resolve to the pinned Temurin when the latest GA has no binary for this platform yet.

    Keeps resolve and install in agreement, so a healthy rerun reuses the pinned JDK
    instead of planning an upgrade it cannot download (Temurin 25.0.5+8, Oct 22 2026).
    """
    pinned = _pinned_temurin_version()
    if not pinned or pinned == version:
        return version
    try:
        url = _temurin_url(version, _current_system())
        with _open_with_retry(opener, f"{url}.sha256.txt", timeout=30):
            return version
    except urllib.error.HTTPError as error:
        return pinned if error.code == 404 else version
    except (OSError, ValueError):
        return version


def describe_blocked_dependencies(actions: dict[str, dict[str, object]]) -> str:
    """Name each blocked required dependency with its cause."""
    parts = []
    for name in sorted(actions):
        record = actions[name]
        if record.get("action") != "blocked" or record.get("taskImpact") == "optional":
            continue
        error = record.get("lookupError")
        parts.append(f"{name} (stable-channel lookup failed: {error})" if error else name)
    return ", ".join(parts)


def resolve_account_actions(
    specification: dict[str, object],
    local: dict[str, dict[str, object]],
    *,
    opener=urllib.request.urlopen,
) -> dict[str, dict[str, object]]:
    """Combine local health with independently attempted stable-channel resolution."""
    validate_runtime_specification(specification)
    contracts = specification["dependencies"]
    pinned_mempalace_version = _pinned_package_identity(
        specification["tools"]["mempalace"]["package"]
    )[1]
    resolved: dict[str, dict[str, object]] = {}
    for name, contract in contracts.items():  # type: ignore[union-attr]
        if name in {"maven-tools-mcp", "chrome-devtools-mcp"}:
            continue
        record = local.get(name, {})
        if name == "gh":
            present = record.get("healthy") is True
            pinned = _pinned_runtime_version(specification, "gh")
            if not pinned:
                raise ValueError("GitHub CLI version pin is missing")
            resolved[name] = {
                **record,
                "provider": contract.get("provider"),
                "source": contract.get("stableChannel"),
                "installedVersion": record.get("version") if present else None,
                "resolvedVersion": pinned,
                "latestVersionVerified": True,
                "action": "reused" if present else "installed",
                "probe": record.get("detail", "passed" if present else "not-run"),
            }
            continue
        if name in OPTIONAL_ACCOUNT_DEPENDENCIES:
            present = record.get("healthy") is True and record.get("status") != "absent"
            resolved[name] = {
                **record,
                "provider": contract.get("provider"),
                "source": contract.get("stableChannel"),
                "installedVersion": record.get("version") if present else None,
                "resolvedVersion": record.get("version") if present else None,
                "latestVersionVerified": bool(present),
                "action": "reused" if present else "skipped",
                "status": "healthy" if present else "absent",
                "taskImpact": "optional",
                "probe": record.get("detail", "optional-absent"),
            }
            continue
        latest = None
        verified = False
        lookup_error = None
        if name == "mempalace":
            latest = pinned_mempalace_version
            verified = True
        else:
            latest, lookup_error = _resolve_stable_version_or_error(
                name, contract, opener=opener
            )
            verified = lookup_error is None
        installed = record.get("version") if isinstance(record.get("version"), str) else None
        healthy = record.get("healthy") is True
        # A missing tool with a pinned runtime still installs when the channel
        # lookup fails (#7823). A healthy tool keeps the unverified reuse.
        if latest is None and not (installed and healthy):
            pinned_runtime = _pinned_runtime_version(specification, name)
            if pinned_runtime:
                latest = pinned_runtime
                verified = True
                lookup_error = None
        action = dependency_action(
            installed_version=installed,
            resolved_version=latest,
            healthy=healthy,
            latest_version_verified=verified,
        )
        extra_import = record.get("extraImport")
        extra_import_ok = extra_import if isinstance(extra_import, bool) else None
        if name in {"graphify", "mempalace"}:
            action = graphify_import_action(
                action,
                installed_version=installed,
                resolved_version=latest if isinstance(latest, str) else None,
                extra_import_ok=extra_import_ok,
            )
        probe = record.get("detail", "not-run")
        if name in {"graphify", "mempalace"} and extra_import_ok is False:
            probe = "extra-import-failed"
        resolved[name] = {
            **record,
            "provider": contract.get("provider"),
            "source": contract.get("stableChannel"),
            "installedVersion": installed,
            "resolvedVersion": latest,
            "latestVersionVerified": verified,
            "action": action,
            "probe": probe,
            **({"lookupError": lookup_error} if lookup_error else {}),
        }
    return resolved


def read_account_receipt(project: Path, *, path: Path | None = None) -> dict[str, object]:
    path = project.resolve() / ACCOUNT_RECEIPT_NAME if path is None else path
    try:
        receipt = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError("account dependency receipt is missing or invalid") from error
    if not isinstance(receipt, dict):
        raise ValueError("account dependency receipt schema is unsupported")
    if receipt.get("schemaVersion") == 1:
        receipt = {
            **receipt,
            "schemaVersion": ACCOUNT_RECEIPT_SCHEMA,
            "scope": "user",
            "migration": "migrated-v1",
        }
    if (
        receipt.get("schemaVersion") != ACCOUNT_RECEIPT_SCHEMA
        or not isinstance(receipt.get("components"), dict)
        or not isinstance(receipt.get("commands"), dict)
    ):
        raise ValueError("account dependency receipt schema is unsupported")
    return receipt


def optional_account_dependency_enabled(project: Path, name: str) -> bool:
    """True only when the operator opted in. Missing bundle options stay off."""
    if name not in OPTIONAL_ACCOUNT_DEPENDENCIES:
        return True
    path = project / ".chaos-engine-state" / "bundle-options.json"
    if not path.is_file():
        return False
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return False
    enabled = document.get("enabled") if isinstance(document, dict) else None
    return isinstance(enabled, dict) and enabled.get(name) is True


def select_account_receipt_components(
    project: Path,
    actions: dict[str, dict[str, object]],
    local: dict[str, dict[str, object]],
) -> dict[str, dict[str, object]]:
    """Receipt rows for required tools, plus an opt-in tool only when it is healthy."""
    selected: dict[str, dict[str, object]] = {}
    for name, record in actions.items():
        observed = local.get(name, {})
        if name in OPTIONAL_ACCOUNT_DEPENDENCIES:
            installed_healthy = (
                observed.get("healthy") is True and observed.get("status") == "healthy"
            )
            if not optional_account_dependency_enabled(project, name) or not installed_healthy:
                continue
        probe = observed.get("detail", "passed")
        if observed.get("extraImport") is False or (
            record.get("extraImport") is False and observed.get("extraImport") is not True
        ):
            probe = "extra-import-failed"
        selected[name] = {
            **record,
            **observed,
            "installedVersion": observed.get("version"),
            "scope": "user",
            "action": record["action"],
            "probe": probe,
        }
    return selected


def account_receipt_commands(
    components: dict[str, dict[str, object]], commands: dict[str, str]
) -> dict[str, str]:
    """Drop an opt-in executable when its component was omitted from the receipt."""
    published = dict(commands)
    for name in OPTIONAL_ACCOUNT_DEPENDENCIES:
        if name not in components:
            published.pop(name, None)
    return published


def write_account_receipt(
    project: Path,
    components: dict[str, dict[str, object]],
    commands: dict[str, str],
    *,
    now: datetime | None = None,
    python_executable: str | None = None,
    python_signature_status: str | None = None,
) -> dict[str, object]:
    """Publish a secret-free account receipt without claiming global package ownership."""
    receipt_document: dict[str, object] = {
        "schemaVersion": ACCOUNT_RECEIPT_SCHEMA,
        "checkedAt": (now or datetime.now(timezone.utc)).isoformat(),
        "scope": "user",
        "components": components,
        "commands": commands,
    }
    if python_executable:
        receipt_document["pythonExecutable"] = python_executable
    if python_signature_status:
        receipt_document["pythonSignatureStatus"] = python_signature_status
    receipt = sanitize_receipt(receipt_document)
    if not isinstance(receipt, dict):
        raise ValueError("account dependency receipt is invalid")
    receipt["commands"] = {
        name: str(Path(command).resolve()) for name, command in commands.items()
    }
    path = project.resolve() / ACCOUNT_RECEIPT_NAME
    scratch = path.with_name(f".{path.name}.{secrets.token_hex(8)}.tmp")
    scratch.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    scratch.replace(path)
    return receipt


def mempalace_project_palace(project: Path) -> Path:
    """Return the shared sqlite_exact palace, or the project palace outside Git."""
    import runpy

    path = Path(__file__).resolve().with_name("stores.py")
    if path.is_file():
        namespace = runpy.run_path(str(path), run_name="_chaos_engine_stores_palace")
        return namespace["resolve_palace"](project)
    return project.resolve() / ".chaos-engine-state/mempalace"


def _display_managed_path(path: Path, project: Path) -> str:
    """Format ``path`` as ``<project>/...`` or ``<home>/...`` for warnings."""
    abs_path = Path(os.path.abspath(path))
    project_abs = Path(os.path.abspath(project))
    try:
        rel = abs_path.relative_to(project_abs)
        return f"<project>/{rel.as_posix()}" if rel.parts else "<project>"
    except ValueError:
        pass
    try:
        home_abs = Path(os.path.abspath(_user_home()))
        rel = abs_path.relative_to(home_abs)
        return f"<home>/{rel.as_posix()}" if rel.parts else "<home>"
    except ValueError:
        return abs_path.name


def _managed_palace_root(project: Path, palace_abs: Path) -> Path:
    """Return the deepest managed container root enclosing ``palace_abs``."""
    project_abs = Path(os.path.abspath(project))
    candidates: list[Path] = [project_abs / ".chaos-engine-state"]
    try:
        stores = _stores_namespace("_chaos_engine_stores_managed_root")
        resolve_common = stores.get("resolve_common_dir")
        if callable(resolve_common):
            common = resolve_common(project)
            if common is not None:
                candidates.append(Path(os.path.abspath(common)) / "chaos-engine")
    except Exception:
        pass
    try:
        from runtime.user_paths import data_dir as _user_data_dir

        candidates.append(Path(os.path.abspath(_user_data_dir())))
    except Exception:
        pass
    for root in candidates:
        try:
            palace_abs.relative_to(root)
            return root
        except ValueError:
            continue
    return palace_abs


def preflight_mempalace_palace_path(project: Path) -> Path:
    """Ensure ``palace`` and its ancestors can hold directories before invoking ``mempalace`` (#901/#902)."""
    project_abs = Path(os.path.abspath(project))
    if os.path.lexists(project_abs) and not project_abs.is_dir():
        raise RuntimeError(
            f"MemPalace palace ancestor is not a directory: "
            f"{_display_managed_path(project_abs, project)} "
            f"(expected project directory)"
        )
    for ancestor in reversed(project_abs.parents):
        if ancestor == ancestor.parent:
            continue
        if os.path.lexists(ancestor) and not ancestor.is_dir():
            raise RuntimeError(
                f"MemPalace palace ancestor is not a directory: "
                f"{_display_managed_path(ancestor, project)} "
                f"(expected directory)"
            )
    palace = mempalace_project_palace(project)
    palace_abs = Path(os.path.abspath(palace))
    managed_root = _managed_palace_root(project, palace_abs)
    for ancestor in reversed(managed_root.parents):
        if ancestor == ancestor.parent:
            continue
        if os.path.lexists(ancestor) and not ancestor.is_dir():
            raise RuntimeError(
                f"MemPalace palace ancestor is not a directory: "
                f"{_display_managed_path(ancestor, project)} "
                f"(cannot prepare {_display_managed_path(palace_abs, project)})"
            )
    rel = palace_abs.relative_to(managed_root)
    walk = [managed_root]
    cur = managed_root
    for part in rel.parts:
        cur = cur / part
        walk.append(cur)
    for comp in walk:
        if os.path.lexists(comp) and not comp.is_dir():
            base = f"{comp.name}.pre-dir-backup.{time.strftime('%Y%m%d%H%M%S')}"
            backup = comp.with_name(base)
            if os.path.lexists(backup):
                backup = comp.with_name(f"{base}-{secrets.token_hex(3)}")
            comp.parent.mkdir(parents=True, exist_ok=True)
            comp.replace(backup)
            _stderr_note(
                f"chaos-engine: moved colliding MemPalace path "
                f"{_display_managed_path(comp, project)} aside to "
                f"{_display_managed_path(backup, project)}"
            )
            break
    return palace


def mempalace_project_cli(executable: str, action: str, project: Path) -> list[str]:
    """Pin init/mine to sqlite_exact at the exact project palace (#5854).

    ``--palace`` / global ``--backend`` must precede the subcommand (MemPalace
    argparse). Do not pass ``--auto-mine``: empty or Downloads-like folders must
    not be mined as a corpus. Init without ``--auto-mine`` still prompts to mine;
    account runners use ``stdin=DEVNULL`` so that prompt EOFs and declines.
    ``ensure_mempalace_exact_target`` heals the database when the CLI skips it.
    """
    if action not in {"init", "mine"}:
        raise ValueError(f"unsupported MemPalace project action: {action}")
    palace = str(preflight_mempalace_palace_path(project))
    command = [
        executable,
        "--palace",
        palace,
        "--backend",
        "sqlite_exact",
        action,
        ".",
    ]
    if action == "init":
        command.extend(["--yes", "--no-llm"])
    return command


def mempalace_project_setup_action(command: list[str]) -> str | None:
    """Return init/mine when argv is a project-owned palace setup command."""
    if len(command) < 3:
        return None
    index = 1
    while index < len(command) and command[index].startswith("-"):
        flag = command[index]
        if flag in {"--palace", "--backend"}:
            index += 2
            continue
        index += 1
    if index + 1 >= len(command):
        return None
    action = command[index]
    if action in {"init", "mine"} and command[index + 1] == ".":
        return action
    return None


def project_setup_plan(project: Path, commands: dict[str, str]) -> list[list[str]]:
    """Plan current-folder initialization without resetting existing project data."""
    project = project.resolve()
    planned: list[list[str]] = []
    mempalace = commands.get("mempalace")
    if mempalace:
        configured = mempalace_project_configuration_exists(project)
        if configured:
            adopt_relocated_mempalace_palace(project)
        index = mempalace_index_status(project) if configured else None
        resume = index is not None and index["status"] in {"failed", "interrupted"}
        if configured and (resume or not mempalace_project_setup_complete(project)):
            if index is None or index["status"] != "running":
                planned.append(mempalace_project_cli(mempalace, "mine", project))
        elif not configured:
            planned.append(mempalace_project_cli(mempalace, "init", project))
    graphify = commands.get("graphify")
    if graphify:
        graph_out = project / "graphify-out"
        store_path = Path(__file__).resolve().with_name("stores.py")
        if store_path.is_file():
            import runpy

            namespace = runpy.run_path(str(store_path), run_name="_chaos_engine_stores_graph")
            graph_out = namespace["resolve_graph_out"](project)
        if not (graph_out / "graph.json").is_file():
            command = [graphify, "extract", ".", "--code-only"]
            if graph_out.resolve() != (project / "graphify-out").resolve():
                command.extend(["--out", str(graph_out.parent)])
            planned.append(command)
    memory = commands.get("memory")
    if memory and not (project / ".memory/config.json").is_file():
        planned.append([memory, "init", "--no-view"])
    return planned


def git_head_is_unborn(project: Path) -> bool:
    """True inside a Git work tree whose HEAD has no commit yet (``git init`` only)."""
    git = shutil.which("git")
    if git is None:
        return False
    try:
        inside = subprocess.run(  # nosec B603 - fixed git argv, no shell.
            [git, "rev-parse", "--git-dir"],
            cwd=project, capture_output=True, text=True, check=False, timeout=30,
        )
        if inside.returncode != 0:
            return False
        head = subprocess.run(  # nosec B603 - fixed git argv, no shell.
            [git, "rev-parse", "--verify", "--quiet", "HEAD"],
            cwd=project, capture_output=True, text=True, check=False, timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return head.returncode != 0


def memory_init_environment(project: Path) -> dict[str, str]:
    """Let ``memory init`` succeed in a repository with no commits (#6496).

    Memory reads ``git rev-parse HEAD`` during init and fails with
    MemoryGitOperationFailed on an unborn HEAD. Hiding Git for that one call
    makes Memory initialize exactly as in a plain folder; the files it writes
    match a Git-mode init, and the runtime ignore rules come from the
    ChaosEngine-owned .gitignore block.
    """
    if not git_head_is_unborn(project):
        return {}
    return {"GIT_DIR": os.devnull}


def mempalace_project_setup_complete(project: Path) -> bool:
    """Return whether a valid configuration already has mined exact state (#6377)."""
    import runpy

    palace = mempalace_project_palace(project)
    path = Path(__file__).resolve().with_name("stores.py")
    if not path.is_file():
        return (palace / "sqlite_exact.sqlite3").is_file()
    namespace = runpy.run_path(str(path), run_name="_chaos_engine_stores_count")
    return bool(namespace["palace_drawer_count"](palace))


def mempalace_project_configuration_exists(project: Path) -> bool:
    """Reject unsafe config entries and report a regular legacy configuration."""
    configuration = project.resolve() / "mempalace.yaml"
    if is_link_or_reparse(configuration):
        raise ValueError("MemPalace project configuration is a link or reparse point")
    if not configuration.exists():
        return False
    if not configuration.is_file():
        raise ValueError("MemPalace project configuration is not a regular file")
    return True


def mempalace_project_setup_environment(
    project: Path, command: list[str]
) -> dict[str, str]:
    """Bind non-resolver initialization to its one exact project-owned palace."""
    if mempalace_project_setup_action(command) is None:
        return {}
    palace = str(mempalace_project_palace(project))
    return {
        "MEMPALACE_PALACE_PATH": palace,
        "MEMPALACE_BACKEND": "sqlite_exact",
        "MEMPALACE_BACKEND_EXPLICIT": "sqlite_exact",
    }


def _close_sqlite(connection) -> None:
    """Checkpoint the WAL, then close. A checkpoint error must not skip close."""
    try:
        connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    except sqlite3.Error:
        pass
    finally:
        connection.close()


def ensure_mempalace_exact_target(project: Path) -> Path:
    """Create sqlite_exact when CLI init/mine did not (#5854).

    ``mempalace init`` writes ``mempalace.yaml`` and may add ``.mempalace/origin.json``
    without creating the sqlite_exact database. User config.json ``backend`` also
    outranks ``MEMPALACE_BACKEND``, so mine can persist Chroma instead. Heal by
    creating the empty exact schema next to any allowed sidecar files.
    """
    palace = mempalace_project_palace(project)
    for ancestor in reversed(Path(os.path.abspath(palace)).parents):
        if ancestor == ancestor.parent:
            continue
        if os.path.lexists(ancestor) and not ancestor.is_dir():
            raise RuntimeError(
                f"MemPalace init did not create the exact target: ancestor is a symlink or non-directory ({ancestor})"
            )
    database = palace / "sqlite_exact.sqlite3"
    if database.is_file() and not is_link_or_reparse(database):
        return database
    if palace.exists() or is_link_or_reparse(palace):
        if is_link_or_reparse(palace) or not palace.is_dir():
            raise RuntimeError(
                "MemPalace init did not create the exact target: palace path is a symlink or non-directory"
            )
        if not _project_palace_accepts_home_adopt(palace):
            allowed = {".mined", ".mempalace", ".quick-check-stamp.json", ".chaos-engine-quarantine"}
            kg_companions = {"knowledge_graph.sqlite3", "knowledge_graph.sqlite3-wal", "knowledge_graph.sqlite3-shm"}
            unexpected = sorted(
                child.name
                for child in palace.iterdir()
                if child.name not in allowed
                and not (child.name in kg_companions and child.is_file() and not is_link_or_reparse(child))
            )
            sample = ", ".join(unexpected[:5]) if unexpected else "non-empty palace"
            if len(unexpected) > 5:
                sample += f", +{len(unexpected) - 5} more"
            raise RuntimeError(
                f"MemPalace init did not create the exact target: unexpected leftover entries in palace ({sample})"
            )
    palace.mkdir(parents=True, exist_ok=True)
    if is_link_or_reparse(palace) or not palace.is_dir():
        raise RuntimeError(
            "MemPalace init did not create the exact target: palace path invalid after mkdir"
        )
    if database.exists() or is_link_or_reparse(database):
        raise RuntimeError(
            "MemPalace init did not create the exact target: sqlite_exact.sqlite3 target exists as non-file or symlink"
        )
    connection = sqlite3.connect(database)
    try:
        connection.executescript(
            """
            PRAGMA journal_mode=WAL;
            CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE collections (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                dimension INTEGER,
                created_at TEXT NOT NULL
            );
            CREATE TABLE documents (
                collection_id INTEGER NOT NULL,
                id TEXT NOT NULL,
                document TEXT NOT NULL,
                metadata_json TEXT NOT NULL,
                embedding BLOB NOT NULL,
                dim INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (collection_id, id),
                FOREIGN KEY(collection_id) REFERENCES collections(id) ON DELETE CASCADE
            );
            CREATE INDEX idx_documents_collection ON documents(collection_id);
            INSERT INTO collections(name, created_at)
            VALUES ('mempalace_drawers', CURRENT_TIMESTAMP);
            """
        )
        connection.commit()
    finally:
        # Checkpoint then close once. Do not also wrap with closing().
        _close_sqlite(connection)
    if not database.is_file():
        raise RuntimeError(
            "MemPalace init did not create the exact target: sqlite_exact.sqlite3 missing after schema creation"
        )
    return database


def default_mempalace_palace() -> Path:
    """MemPalace default palace when CLI/env palace binding is ignored."""
    return _user_home() / ".mempalace" / "palace"


def _project_palace_accepts_home_adopt(palace: Path) -> bool:
    if not palace.exists():
        return True
    if is_link_or_reparse(palace) or not palace.is_dir():
        return False
    allowed = {".mined", ".mempalace", ".quick-check-stamp.json", ".chaos-engine-quarantine"}
    kg_companions = {"knowledge_graph.sqlite3", "knowledge_graph.sqlite3-wal", "knowledge_graph.sqlite3-shm"}
    return all(
        child.name in allowed or (child.name in kg_companions and child.is_file() and not is_link_or_reparse(child))
        for child in palace.iterdir()
    )


def adopt_mempalace_default_palace(project: Path) -> None:
    """Copy sqlite_exact files from ~/.mempalace/palace when the project target is vacant."""
    palace = mempalace_project_palace(project)
    if (palace / "sqlite_exact.sqlite3").is_file():
        return
    if not _project_palace_accepts_home_adopt(palace):
        return
    source = default_mempalace_palace()
    exact = source / "sqlite_exact.sqlite3"
    if is_link_or_reparse(source) or not exact.is_file() or is_link_or_reparse(exact):
        return
    palace.mkdir(parents=True, exist_ok=True)
    for name in (
        "sqlite_exact.sqlite3",
        "sqlite_exact.sqlite3-wal",
        "sqlite_exact.sqlite3-shm",
    ):
        candidate = source / name
        if candidate.is_file() and not is_link_or_reparse(candidate):
            shutil.copy2(candidate, palace / name)


def prepare_mempalace_project_target(project: Path) -> Path:
    """Adopt or create the exact palace so retrieval works before any mine."""
    preflight_mempalace_palace_path(project)
    adopt_mempalace_default_palace(project)
    palace = mempalace_project_palace(project)
    if not (palace / "sqlite_exact.sqlite3").is_file():
        ensure_mempalace_exact_target(project)
    if not (palace / "sqlite_exact.sqlite3").is_file():
        raise RuntimeError(
            "MemPalace init did not create the exact target: sqlite_exact.sqlite3 missing after target preparation"
        )
    return palace


def apply_owned_mempalace_excludes(project: Path) -> bool:
    """Ensure every owned exclude is listed; append missing ones, keep user entries (#7465).

    Installer-created configs and user/consumer configs are both merged. Existing
    ``exclude_patterns`` entries are preserved; only absent owned patterns are added.
    An owned pattern the user removed is re-added by design on the next install, mine,
    repair, or doctor-driven merge — private harness paths must stay out of the palace.
    """
    configuration = project.resolve() / "mempalace.yaml"
    if is_link_or_reparse(configuration) or not configuration.is_file():
        return False
    text = configuration.read_text(encoding="utf-8")
    missing = missing_owned_mempalace_excludes(project)
    if not missing:
        return False
    addition = "".join(f"  - '{pattern}'\n" for pattern in missing)
    if not re.search(r"(?m)^exclude_patterns\s*:", text):
        block = "exclude_patterns:\n" + "".join(
            f"  - '{pattern}'\n" for pattern in MEMPALACE_OWNED_EXCLUDES
        )
        separator = "" if not text or text.endswith("\n") else "\n"
        configuration.write_text(text + separator + block, encoding="utf-8")
        return True
    # Flow-style list on one line: expand to a block, keep prior items, then owned.
    flow = re.search(r"(?m)^(exclude_patterns\s*:\s*)\[([^\]]*)\]\s*$", text)
    if flow is not None:
        prior = [item.strip().strip("'\"") for item in flow.group(2).split(",") if item.strip()]
        seen = set(prior)
        ordered = list(prior)
        for pattern in MEMPALACE_OWNED_EXCLUDES:
            if pattern not in seen:
                ordered.append(pattern)
                seen.add(pattern)
        block = "exclude_patterns:\n" + "".join(f"  - '{pattern}'\n" for pattern in ordered)
        configuration.write_text(text[: flow.start()] + block + text[flow.end() :].lstrip("\n"), encoding="utf-8")
        return True
    # Block-style: insert missing entries just before the next top-level key (or EOF).
    match = re.search(r"(?ms)^exclude_patterns\s*:\s*\n((?:[ \t]+.*\n?|\s*\n)*)", text)
    if match is None:
        return False
    body_end = match.end()
    configuration.write_text(text[:body_end] + addition + text[body_end:], encoding="utf-8")
    return True



def missing_owned_mempalace_excludes(project: Path) -> list[str]:
    """Owned patterns a configuration does not list (advisory for user configs)."""
    configuration = project.resolve() / "mempalace.yaml"
    try:
        text = configuration.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return []
    return [
        pattern for pattern in MEMPALACE_OWNED_EXCLUDES
        if not re.search(rf"(?m)^\s*-\s*['\"]?{re.escape(pattern)}['\"]?\s*$", text)
    ]


def _stores_namespace(run_name: str = "_chaos_engine_stores_index") -> dict:
    import runpy

    return runpy.run_path(str(Path(__file__).resolve().with_name("stores.py")), run_name=run_name)


def mempalace_embedder_version(executable: str | None) -> str:
    """MemPalace distribution version beside ``executable``; empty when unknown."""
    if not executable:
        return ""
    try:
        base = Path(executable).resolve().parent.parent
    except OSError:
        return ""
    for pattern in ("lib/python*/site-packages/mempalace-*.dist-info", "Lib/site-packages/mempalace-*.dist-info"):
        for match in sorted(base.glob(pattern)):
            return match.name[len("mempalace-"):-len(".dist-info")]
    return ""


def read_mempalace_index_meta(palace: Path) -> dict | None:
    """Recorded schema/embedder of the last completed mine; None for legacy markers."""
    try:
        text = (palace.parent / MEMPALACE_INDEX_META_NAME).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    try:
        meta = json.loads(text)
    except ValueError:
        return None
    return meta if isinstance(meta, dict) else None


def adopt_relocated_mempalace_palace(project: Path) -> Path | None:
    """Reuse a populated palace left at the other state location; copy, never move."""
    stores = _stores_namespace("_chaos_engine_stores_relocate")
    target = mempalace_project_palace(project)
    if stores["palace_drawer_count"](target):
        return None
    for candidate in stores["palace_candidates"](project):
        try:
            if candidate.resolve() == target.resolve() or is_link_or_reparse(candidate):
                continue
        except OSError:
            continue
        if not stores["palace_drawer_count"](candidate):
            continue
        target.mkdir(parents=True, exist_ok=True)
        for name in ("sqlite_exact.sqlite3", "sqlite_exact.sqlite3-wal", "sqlite_exact.sqlite3-shm", ".mined"):
            source = candidate / name
            if source.is_file() and not is_link_or_reparse(source):
                shutil.copy2(source, target / name)
        meta = candidate.parent / MEMPALACE_INDEX_META_NAME
        if meta.is_file() and not is_link_or_reparse(meta):
            shutil.copy2(meta, target.parent / MEMPALACE_INDEX_META_NAME)
        _stderr_note(
            f"chaos-engine: MemPalace index reused from {candidate} (state location moved)"
        )
        return candidate
    return None


def mempalace_mine_decision(project: Path, command: list[str] | None = None,
                            environ=None) -> tuple[str, str]:
    """Return (``full``|``incremental``, reason) for the next project mine."""
    environ = os.environ if environ is None else environ
    # #7436: always merge owned harness excludes before deciding to mine, so a
    # user-owned mempalace.yaml cannot leave .chaos-engine/** indexable.
    apply_owned_mempalace_excludes(project)
    if str(environ.get(MEMPALACE_FULL_ENV, "")).strip().lower() in {"1", "true", "yes", "full"}:
        return "full", f"explicit request ({MEMPALACE_FULL_ENV})"
    palace = mempalace_project_palace(project)
    if not (palace / "sqlite_exact.sqlite3").is_file():
        return "full", "index missing"
    count = _stores_namespace("_chaos_engine_stores_decision")["palace_drawer_count"](palace)
    if count is None:
        return "full", "index unreadable or corrupt"
    if count == 0:
        return "full", "index empty"
    meta = read_mempalace_index_meta(palace)
    if meta is not None:
        if meta.get("schema") != MEMPALACE_INDEX_SCHEMA:
            return "full", f"index schema changed ({meta.get('schema')} -> {MEMPALACE_INDEX_SCHEMA})"
        embedder = mempalace_embedder_version(command[0] if command else None)
        if embedder and meta.get("embedder") and meta["embedder"] != embedder:
            return "full", f"embedder changed ({meta['embedder']} -> {embedder})"
    return "incremental", f"reusing index with {count} drawers; only changed files are mined"


def set_aside_mempalace_index(project: Path) -> Path | None:
    """Before a full mine, keep the old index and leftover entries beside the palace (never delete)."""
    palace = mempalace_project_palace(project)
    if os.path.lexists(palace) and (not palace.is_dir() or is_link_or_reparse(palace)):
        base_name = f"{palace.name}.previous-{time.strftime('%Y%m%d%H%M%S')}"
        aside = palace.with_name(base_name)
        if aside.exists() or is_link_or_reparse(aside):
            aside = palace.with_name(f"{base_name}-{secrets.token_hex(3)}")
        palace.replace(aside)
        _remove_empty_mempalace_previous(palace.parent)
        return aside
    if not palace.is_dir():
        _remove_empty_mempalace_previous(palace.parent)
        return None
    present: list[Path] = []
    for child in sorted(palace.iterdir(), key=lambda p: p.name):
        if child.name == ".mempalace":
            continue
        if is_link_or_reparse(child):
            raise RuntimeError(
                f"MemPalace init did not create the exact target: symlink or reparse entry in palace ({child.name})"
            )
        present.append(child)
    if not present:
        # L84: never leave empty previous-* dirs from a prior aborted repair.
        _remove_empty_mempalace_previous(palace.parent)
        return None
    base_name = f"{palace.name}.previous-{time.strftime('%Y%m%d%H%M%S')}"
    aside = palace.with_name(base_name)
    if aside.exists() or is_link_or_reparse(aside):
        aside = palace.with_name(f"{base_name}-{secrets.token_hex(3)}")
    aside.mkdir(parents=True, exist_ok=False)
    for path in present:
        dest = aside / path.name
        path.replace(dest)
    # L84: if move left the aside empty, remove it; also prune other empty previous-* dirs.
    try:
        if aside.is_dir() and not any(aside.iterdir()):
            aside.rmdir()
            aside = None
    except OSError:
        # Best-effort cleanup; a busy aside must not fail the full mine.
        pass
    _remove_empty_mempalace_previous(palace.parent)
    return aside


def _remove_empty_mempalace_previous(parent: Path) -> list[str]:
    """L84: delete empty mempalace.previous-* directories left by aborted repair."""
    removed: list[str] = []
    if not parent.is_dir():
        return removed
    for child in list(parent.iterdir()):
        if not child.is_dir() or not child.name.startswith("mempalace.previous-"):
            continue
        try:
            if not any(child.iterdir()):
                child.rmdir()
                removed.append(child.name)
        except OSError:
            # Skip unreadable previous-* dirs; doctor will still flag leftovers.
            continue
    return removed


_stderr_note = _stores_namespace("_chaos_engine_stores_stderr_note")["_stderr_note"]


def apply_nested_repository_excludes(project: Path) -> list[str]:
    """Keep nested repositories/worktrees out of the mine (installer-owned config only)."""
    nested = _stores_namespace("_chaos_engine_stores_nested")["nested_repository_roots"](project)
    configuration = project.resolve() / "mempalace.yaml"
    if is_link_or_reparse(configuration) or not configuration.is_file():
        return nested
    text = configuration.read_text(encoding="utf-8")
    # #7465: merge owned excludes first so nested marker updates can run on a complete list.
    apply_owned_mempalace_excludes(project)
    text = configuration.read_text(encoding="utf-8")
    if missing_owned_mempalace_excludes(project):
        if nested:
            _stderr_note(
                "chaos-engine: mempalace.yaml still lacks owned exclude_patterns after merge; "
                "add exclude_patterns for nested repositories to keep them out of the index: "
                + ", ".join(f"{path}/**" for path in nested)
            )
        return nested
    lines = text.splitlines()
    if MEMPALACE_NESTED_MARKER in lines:
        start = lines.index(MEMPALACE_NESTED_MARKER)
        end = start + 1
        while end < len(lines) and lines[end].startswith("  - "):
            end += 1
        del lines[start:end]
    else:
        start = None
    if nested:
        block = [MEMPALACE_NESTED_MARKER, *(f"  - '{path}/**'" for path in nested)]
        if start is None:
            last = max(i for i, line in enumerate(lines)
                       if line.startswith("  - ") and any(
                           line.strip("- '\"") == pattern for pattern in MEMPALACE_OWNED_EXCLUDES))
            start = last + 1
            while start < len(lines) and lines[start].startswith("  - "):
                start += 1
        lines[start:start] = block
    updated = "\n".join(lines) + "\n"
    if updated != text:
        configuration.write_text(updated, encoding="utf-8")
    return nested


def mempalace_exclude_patterns(project: Path) -> list[str]:
    """Return the ``exclude_patterns`` list items of the project's mempalace.yaml."""
    try:
        text = (project.resolve() / "mempalace.yaml").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return []
    block = re.search(r"(?ms)^exclude_patterns\s*:\s*\n((?:[ \t]+.*\n?|\s*\n)*)", text)
    if block is None:
        return []
    items = re.findall(r"(?m)^\s*-\s*['\"]?([^'\"#\n]+?)['\"]?\s*$", block.group(1))
    return [item for item in items if item]


def _exclude_regex(pattern: str) -> re.Pattern[str]:
    """Translate a MemPalace glob (``**``, ``*``, ``?``) into an anchored regex."""
    out, index = [], 0
    while index < len(pattern):
        if pattern.startswith("**/", index):
            out.append("(?:.*/)?")
            index += 3
        elif pattern.startswith("**", index):
            out.append(".*")
            index += 2
        else:
            char = pattern[index]
            out.append("[^/]*" if char == "*" else "[^/]" if char == "?" else re.escape(char))
            index += 1
    return re.compile("".join(out) + r"\Z")


def _foreign_repository_relative(project: Path, source: str) -> str | None:
    """Map another checkout's absolute ``source_file`` onto this one, or None."""
    namespace = _stores_namespace()
    relative_fn = namespace.get("repository_relative")
    roots_fn = namespace.get("registered_roots")
    if not callable(relative_fn) or not callable(roots_fn):
        return None
    relative = relative_fn(source, roots_fn(project))
    return relative if isinstance(relative, str) else None


def _prunable_source(project: Path, source: str, patterns: list[re.Pattern[str]]) -> bool:
    """True when a drawer source under ``project`` is deleted or now excluded."""
    text = str(source).replace("\\", "/")
    marker = "/store-snapshot/"
    if marker in text:
        relative = text.split(marker, 1)[1]
        if not relative or any(part == ".." for part in Path(relative).parts):
            return False
        if not (project / relative).exists():
            return True
        return any(pattern.match(relative) for pattern in patterns)
    try:
        relative = Path(source).resolve().relative_to(project).as_posix()
    except (ValueError, OSError):
        relative = _foreign_repository_relative(project, source)
        if relative is None:
            return False  # outside this repository: not ours to judge.
        if not (project / relative).exists():
            return True
        return any(pattern.match(relative) for pattern in patterns)
    if not Path(source).exists():
        return True
    return any(pattern.match(relative) for pattern in patterns)


def prune_mempalace_drawers(project: Path) -> tuple[int, int]:
    """Drop drawers whose source is deleted or now excluded, without a reindex (#7314).

    ``mempalace sync`` ignores ``exclude_patterns``, and its per-id
    ``DELETE FROM docs_fts WHERE doc_id=?`` scans the whole FTS table per row.
    One transaction joins the doomed ids against ``docs_fts`` by rowid instead.
    Returns ``(sources, drawers)`` removed.
    """
    project = project.resolve()
    database = mempalace_project_palace(project) / "sqlite_exact.sqlite3"
    if not database.is_file():
        return 0, 0
    patterns = [_exclude_regex(item) for item in mempalace_exclude_patterns(project)]
    with closing(sqlite3.connect(database, timeout=30)) as connection:
        try:
            rows = connection.execute(
                "SELECT DISTINCT json_extract(metadata_json, '$.source_file') FROM documents"
            ).fetchall()
            doomed = [row[0] for row in rows if row[0] and _prunable_source(project, row[0], patterns)]
            if not doomed:
                return 0, 0
            with connection:
                connection.execute("CREATE TEMP TABLE IF NOT EXISTS ce_prune_sources(source TEXT PRIMARY KEY)")
                connection.execute("DELETE FROM ce_prune_sources")
                connection.executemany(
                    "INSERT OR IGNORE INTO ce_prune_sources VALUES (?)",
                    [(item,) for item in doomed],
                )
                connection.execute(
                    "CREATE TEMP TABLE ce_prune_ids AS SELECT d.collection_id AS cid, d.id AS id "
                    "FROM documents d JOIN ce_prune_sources s "
                    "ON json_extract(d.metadata_json, '$.source_file') = s.source"
                )
                connection.execute("CREATE INDEX temp.ce_prune_ids_key ON ce_prune_ids(id, cid)")
                connection.execute(
                    "DELETE FROM docs_fts WHERE rowid IN (SELECT f.rowid FROM docs_fts f "
                    "JOIN ce_prune_ids g ON f.doc_id = g.id AND f.collection_id = g.cid)"
                )
                removed = connection.execute(
                    "DELETE FROM documents WHERE (collection_id, id) IN (SELECT cid, id FROM ce_prune_ids)"
                ).rowcount
                connection.execute("DROP TABLE ce_prune_ids")
            return len(doomed), removed
        finally:
            _close_sqlite(connection)


def _prune_before_incremental_mine(project: Path) -> None:
    """Best-effort prune so an incremental mine never keeps excluded drawers."""
    try:
        sources, drawers = prune_mempalace_drawers(project)
    except (sqlite3.Error, OSError) as error:
        _stderr_note(f"chaos-engine: MemPalace prune skipped: {error}")
        return
    if drawers:
        _stderr_note(f"chaos-engine: MemPalace pruned {drawers} drawers from {sources} "
                     "deleted or excluded sources")


def prune_after_install(project: Path) -> None:
    """#7316: prune on a reuse install too, once an index exists (never mid full mine)."""
    if mempalace_mine_decision(project)[0] == "incremental":
        _prune_before_incremental_mine(project)


def prepare_mempalace_mine(project: Path, command: list[str]) -> tuple[str, str]:
    """Skip nested repos, pick full vs incremental, and log the mode and reason."""
    preflight_mempalace_palace_path(project)
    nested = apply_nested_repository_excludes(project)
    _LAST_MINE_EMBEDDER[str(project.resolve())] = mempalace_embedder_version(command[0] if command else None)
    mode, reason = mempalace_mine_decision(project, command)
    if mode == "full":
        aside = set_aside_mempalace_index(project)
        if aside is not None:
            reason += f"; previous index kept at {aside}"
    else:
        _prune_before_incremental_mine(project)
    _stderr_note(f"chaos-engine: MemPalace index mode={mode} reason={reason}")
    if nested:
        _stderr_note(f"chaos-engine: MemPalace skips {len(nested)} nested repositories: "
                     + ", ".join(nested))
    return mode, reason


def mark_mempalace_project_setup(project: Path, embedder: str | None = None) -> None:
    """Mark only a successful sqlite_exact project setup as mined."""
    palace = prepare_mempalace_project_target(project)
    (palace / ".mined").write_bytes(b"current\n")
    if embedder is None:
        embedder = _LAST_MINE_EMBEDDER.get(str(project.resolve()), "")
    meta = {"schema": MEMPALACE_INDEX_SCHEMA, "embedder": embedder}
    (palace.parent / MEMPALACE_INDEX_META_NAME).write_text(json.dumps(meta, sort_keys=True) + "\n",
                                                    encoding="utf-8")


def mempalace_index_paths(project: Path) -> tuple[Path, Path]:
    """Return the background index status and log beside (never inside) the palace."""
    parent = mempalace_project_palace(project).parent
    return parent / MEMPALACE_INDEX_STATUS_NAME, parent / MEMPALACE_INDEX_LOG_NAME


def mempalace_mine_mode(environ=None) -> str:
    """Return background (default) or the explicit foreground override."""
    value = (os.environ if environ is None else environ).get(MEMPALACE_MINE_MODE_ENV, "")
    return "foreground" if value.strip().casefold() == "foreground" else "background"


def _process_alive(pid: int) -> bool:
    """Probe a pid using shared cross-OS proc_utils."""
    try:
        from runtime.proc_utils import pid_alive as _shared_pid_alive
    except ImportError:
        import proc_utils as _pu

        _shared_pid_alive = _pu.pid_alive
    return _shared_pid_alive(pid)


def _write_index_status(project: Path, document: dict[str, object]) -> None:
    status_path, _log = mempalace_index_paths(project)
    status_path.parent.mkdir(parents=True, exist_ok=True)
    scratch = status_path.with_name(f".{status_path.name}.{os.getpid()}.tmp")
    scratch.write_text(json.dumps(document, sort_keys=True) + "\n", encoding="utf-8")
    scratch.replace(status_path)
