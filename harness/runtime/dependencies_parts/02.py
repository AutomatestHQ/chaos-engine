from __future__ import annotations
class DependencyVerificationError(RuntimeError):
    """A failed account dependency verification that names every component."""
    def __init__(
        self,
        message: str,
        *,
        unhealthy: object = (),
        components: dict[str, dict[str, object]] | None = None,
        code: str | None = None,
        fix_next: str | None = None,
    ) -> None:
        super().__init__(message)
        self.unhealthy = tuple(unhealthy)  # type: ignore[arg-type]
        self.components = dict(components or {})
        self.code = code
        if fix_next:
            self.fixNext = fix_next
            self.fix_next = fix_next
def _index_document(state: str, command: list[str], **extra: object) -> dict[str, object]:
    document: dict[str, object] = {
        "schemaVersion": 1,
        "status": state,
        "command": list(command),
        "updatedAt": datetime.now(timezone.utc).isoformat(),
    }
    document.update(extra)
    return document
def _rerun_hint(command: object) -> str:
    if isinstance(command, list) and all(isinstance(part, str) for part in command):
        return (
            "rerun the ChaosEngine installer (the mine resumes incrementally) or run: "
            + shlex.join(command)
        )
    return "rerun the ChaosEngine installer; the mine resumes incrementally"
def mempalace_index_status(project: Path, *, alive=None) -> dict[str, object] | None:
    """Classify the background initial mine for doctor: running/complete/failed/interrupted."""
    status_path, log_path = mempalace_index_paths(project)
    try:
        document = json.loads(status_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(document, dict):
        return None
    state = document.get("status")
    command = document.get("command")
    if state == "complete":
        return {"status": "complete", "detail": "MemPalace initial index complete"}
    if state == "running":
        pid = document.get("pid")
        probe = _process_alive if alive is None else alive
        if not isinstance(pid, int) or probe(pid):
            return {
                "status": "running",
                "detail": (
                    "MemPalace initial index running in background; "
                    "retrieval is partial until it finishes"
                ),
                "fixNext": f"no action needed; runner log: {log_path}",
            }
        return {
            "status": "interrupted",
            "detail": "MemPalace initial index stopped before finishing",
            "fixNext": _rerun_hint(command),
        }
    detail = document.get("detail")
    return {
        "status": "failed",
        "detail": "MemPalace initial index failed"
        + (f": {detail}" if isinstance(detail, str) and detail else ""),
        "fixNext": _rerun_hint(command),
    }
def start_background_mempalace_mine(
    command: list[str], project: Path, *, extra_environment: dict[str, str] | None = None,
    spawner=subprocess.Popen,
) -> None:
    """Prepare the exact palace, then detach the incremental mine from install."""
    prepare_mempalace_mine(project, command)
    prepare_mempalace_project_target(project)
    _status_path, log_path = mempalace_index_paths(project)
    _write_index_status(project, _index_document("running", command, log=str(log_path)))
    environment = os.environ.copy()
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    environment.update(extra_environment or {})
    argv = [sys.executable, str(Path(__file__).resolve()), MEMPALACE_INDEX_SUBCOMMAND,
            str(project.resolve()), "--", *command]
    options: dict[str, object] = {"cwd": str(project), "env": environment,
                                  "stdin": subprocess.DEVNULL, "stderr": subprocess.STDOUT,
                                  "close_fds": True}
    if os.name == "nt":
        options["creationflags"] = 0x00000008 | 0x00000200 | 0x08000000
    else:
        options["start_new_session"] = True
    with open(log_path, "ab") as log:
        spawner(argv, stdout=log, **options)  # nosec B603 - fixed list-form argv.
    _stderr_note(
        f"chaos-engine: MemPalace index running in the background; progress: {log_path}"
    )
def run_mempalace_index(project: Path, command: list[str], *, runner=subprocess.run) -> int:
    """Detached runner body: mine incrementally, then record complete or failed."""
    _status_path, log_path = mempalace_index_paths(project)
    _write_index_status(
        project, _index_document("running", command, pid=os.getpid(), log=str(log_path))
    )
    try:
        started = time.monotonic()
        print(f"chaos-engine: MemPalace index started: {' '.join(command)}", flush=True)
        _run_transient_mempalace_mine(command, project, runner=runner, announce=False)
        mark_mempalace_project_setup(project, mempalace_embedder_version(command[0]))
        print(f"chaos-engine: MemPalace index complete in {time.monotonic() - started:.0f}s",
              flush=True)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        _write_index_status(project, _index_document("failed", command, detail=str(error)[:400]))
        return 1
    _write_index_status(project, _index_document("complete", command))
    return 0
def mempalace_index_entry(argv: list[str]) -> int:
    """``dependencies.py mempalace-index <project> -- <mine argv>``."""
    if len(argv) < 4 or argv[0] != MEMPALACE_INDEX_SUBCOMMAND or argv[2] != "--":
        print("usage: dependencies.py mempalace-index <project> -- <command>", file=sys.stderr)
        return 2
    return run_mempalace_index(Path(argv[1]), argv[3:])
def detected_package_provider(system: str | None = None, *, which=shutil.which) -> str:
    selected = system or ("windows" if os.name == "nt" else "macos" if sys.platform == "darwin" else "linux")
    candidates = {
        "windows": ("winget",),
        "macos": ("brew",),
        "linux": ("apt-get", "dnf", "yum", "pacman", "zypper", "apk"),
    }.get(selected, ())
    names = {"apt-get": "apt"}
    for command in candidates:
        if which(command):
            return names.get(command, command)
    raise RuntimeError(f"no supported {selected} package provider was detected")
def require_user_writable_npm_prefix(
    npm: str, project: Path, *, runner=subprocess.run
) -> Path:
    """Use npm's current writable prefix or configure the standard account prefix."""
    result = _run_account_command([npm, "config", "get", "prefix"], project, runner=runner)
    prefix = Path((result.stdout or "").strip()).expanduser()
    if prefix.is_dir() and os.access(prefix, os.W_OK):
        resolved = prefix.resolve()
        os.environ["NPM_CONFIG_PREFIX"] = str(resolved)
        return resolved
    prefix = _user_home() / ".local"
    prefix.mkdir(parents=True, exist_ok=True)
    _run_account_command(
        [npm, "config", "set", "prefix", str(prefix)], project, runner=runner
    )
    resolved = prefix.resolve()
    os.environ["NPM_CONFIG_PREFIX"] = str(resolved)
    return resolved
def _run_account_command(
    command: list[str],
    project: Path,
    *,
    runner=subprocess.run,
    extra_environment: dict[str, str] | None = None,
    timeout: float = ACCOUNT_COMMAND_TIMEOUT_SECONDS,
    which=shutil.which,
    stdin=None,
) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    search_path = _account_search_path()
    environment["PATH"] = search_path
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    if extra_environment:
        environment.update(extra_environment)
    if os.environ.get("NPM_CONFIG_PREFIX", "").strip():
        environment["NPM_CONFIG_PREFIX"] = os.environ["NPM_CONFIG_PREFIX"]
    if _account_python_preference() == "only-system" or _ADOPTED_SYSTEM_PYTHON is not None:
        environment["UV_PYTHON_INSTALL_DIR"] = ""
    if not command:
        raise ValueError("dependency command is empty")
    resolved = list(command)
    try:
        resolved[0] = resolve_account_launcher(
            command[0], which=which, search_path=search_path
        )
    except FileNotFoundError as error:
        raise RuntimeError(missing_executable_diagnostic(command[0], error)) from error
    if Path(resolved[0]).stem.casefold() in {"powershell", "pwsh"}:
        for key in [k for k in environment if k.casefold() == "psmodulepath"]:
            environment.pop(key, None)
    run_kwargs: dict[str, object] = {
        "cwd": project,
        "env": environment,
        "capture_output": True,
        "text": True,
        "check": False,
        "timeout": timeout,
        "stdin": subprocess.DEVNULL if stdin is None else stdin,
    }
    if runner is run_until_stalled or getattr(runner, "inner", None) is run_until_stalled:
        run_kwargs["wall_clock_seconds"] = (
            timeout if timeout is not None else ACCOUNT_COMMAND_TIMEOUT_SECONDS
        )
    try:
        result = runner(resolved, **run_kwargs)
    except OSError as error:
        fallback = _module_launch_fallback(resolved)
        if fallback and getattr(error, "winerror", None) in {4551, 1260}:
            return _run_account_command(
                fallback,
                project,
                runner=runner,
                extra_environment=extra_environment,
                timeout=timeout,
                which=which,
                stdin=stdin,
            )
        if isinstance(error, FileNotFoundError):
            raise RuntimeError(missing_executable_diagnostic(resolved[0], error)) from error
        if getattr(error, "winerror", None) == 2 or error.errno == errno.ENOENT:
            raise RuntimeError(missing_executable_diagnostic(resolved[0], error)) from error
        raise
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "no process output").strip()
        raise _AccountCommandError(
            f"dependency command failed: {Path(resolved[0]).name}: {_bounded_failure_detail(detail)}",
            stderr=str(result.stderr or ""),
            stdout=str(result.stdout or ""),
        )
    return result
def release_optional_store_blocks(
    local: dict[str, dict[str, object]], unhealthy: list[str]
) -> list[str]:
    """SAC blocks on optional stores stay advisory so core install can finish."""
    advisory = [
        name
        for name in unhealthy
        if name in {"graphify", "mempalace", "memory"}
        and local.get(name, {}).get("classification") == "code-integrity-blocked"
        and local.get(name, {}).get("sacFallbackExhausted") is True
    ]
    for name in advisory:
        record = local.get(name)
        if not isinstance(record, dict):
            record = {}
            local[name] = record
        record["status"] = "degraded"
        record["healthy"] = False
        record["taskImpact"] = "advisory"
        record["classification"] = "degraded-policy-blocked"
        record["code"] = "CE-OS-APP-CONTROL-BLOCKED"
        record["fixNext"] = _optional_store_fix_next(name)
        executable = record.get("executable")
        python = record.get("python")
        if isinstance(executable, str) and isinstance(python, str):
            write_optional_store_cmd_shim(executable, python)
    return [name for name in unhealthy if name not in advisory]
def _module_launch_fallback(command: list[str]) -> list[str] | None:
    """Swap an unsigned uv ``.exe`` for ``.cmd`` or signed ``python -m``."""
    if not command:
        return None
    stem = Path(command[0]).name.casefold()
    if stem.endswith(".exe"):
        stem = stem[:-4]
    if stem not in {"graphify", "mempalace"}:
        return None
    tail = list(command[1:])
    for prefix in _unsigned_launcher_prefixes(stem, command[0]):
        if prefix != command[: len(prefix)]:
            return [*prefix, *tail]
    return None
def _bounded_failure_detail(detail: str, limit: int = 500) -> str:
    """Bound public error text; keep the tail so the real failure is not masked."""
    if len(detail) <= limit:
        return detail
    return detail[-limit:]
class _AccountCommandError(RuntimeError):
    """Keep full process streams private while presenting a bounded error."""
    def __init__(self, message: str, *, stderr: str, stdout: str) -> None:
        super().__init__(message)
        self.stderr = stderr
        self.stdout = stdout
        self.full_output = f"{stderr}\n{stdout}"
def account_host_probes(local: dict[str, dict[str, object]]) -> list[dict[str, str]]:
    """Probe facts for the provision decision. A Store stub and a miss stay in the list."""
    probes: list[dict[str, str]] = []
    for name, record in local.items():
        if not isinstance(record, dict):
            continue
        raw_path = record.get("executable")
        path = raw_path if isinstance(raw_path, str) else ""
        kind = record.get("probeKind")
        if kind in {"store-stub", "missing"}:
            probes.append({"name": name, "path": path, "kind": str(kind)})
            continue
        if not path:
            continue
        if kind != "real":
            kind = executable_probe_kind(path)
        probes.append({"name": name, "path": path, "kind": str(kind)})
    return probes
def launcher_name(command: str) -> str:
    """Last path segment, whether the host writes ``\\`` or ``/``."""
    normalized = str(command).replace("\\", "/")
    return normalized.rsplit("/", 1)[-1]
def executable_probe_kind(path: str | None) -> str:
    """Classify one launcher path. A Store alias and a missing path are equally unusable.
    POSIX ``which`` already returns nothing for a missing binary. Windows
    ``which`` returns the ``WindowsApps`` app-execution alias, which is not an
    interpreter. Callers treat both kinds with one rule.
    """
    if path is None or not str(path).strip():
        return "missing"
    folded = str(path).replace("/", "\\").casefold()
    if "\\windowsapps\\" in folded:
        return "store-stub"
    if _macos_clt_python_stub(str(path)):
        return "clt-stub"
    return "real"
def _macos_clt_python_stub(path: str) -> bool:
    """Apple's ``/usr/bin/python3`` shim that only offers the CLT installer."""
    if sys.platform != "darwin":
        return False
    if path not in {"/usr/bin/python3", "/usr/bin/python"}:
        return False
    try:
        text = Path(path).read_bytes()[:4096]
    except OSError:
        return False
    return b"xcode-select" in text
def clear_macos_quarantine(path: Path) -> None:
    """Best-effort ``xattr -d com.apple.quarantine``. Failure does not fail install."""
    if sys.platform != "darwin":
        return
    xattr = shutil.which("xattr")
    if not xattr or not path.exists():
        return
    try:
        subprocess.run(
            [xattr, "-d", "com.apple.quarantine", str(path)],
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return
_CORPUS_EMPTY_MARKERS = ("graph is empty", "extraction produced no nodes")
_UNUSABLE_LAUNCH_MARKERS = (
    "microsoft store",
    "windowsapps",
    "not recognized as an internal or external command",
    "no such file or directory",
    "cannot find the file",
    "the system cannot find",
    "winerror 2",
)
def _probe_kind_for_launcher(
    command: list[str], probes: list[dict[str, str]] | None
) -> str | None:
    """Kind of this command's own launcher. A sibling tool's probe does not match."""
    if not command:
        return None
    launched = launcher_name(command[0]).casefold()
    stem = launched[:-4] if launched.endswith(".exe") else launched
    for item in probes or []:
        if not isinstance(item, dict):
            continue
        labels: list[str] = []
        path = item.get("path")
        path_label = launcher_name(path) if isinstance(path, str) and path else ""
        for raw in (item.get("name"), path_label):
            if not isinstance(raw, str) or not raw.strip():
                continue
            folded = raw.casefold()
            labels.append(folded)
            if folded.endswith(".exe"):
                labels.append(folded[:-4])
        if launched in labels or stem in labels:
            kind = item.get("kind")
            if kind in {"real", "store-stub", "missing"}:
                return str(kind)
    return None
def decide_provision_child(
    *,
    command: list[str],
    returncode: int,
    stdout: str,
    stderr: str,
    probes: list[dict[str, str]] | None = None,
) -> tuple[str, str]:
    """Decide whether one provision child failed for a real reason.
    ``continue`` is the false failure: graphify had nothing to index, or
    graphify's own launcher is a Windows Store stub or a POSIX missing binary
    and the child never started a real extract. A sibling probe does not absorb
    a real extract diagnostic. ``fail`` keeps the child text so the install
    report is not only ``CE-INSTALL-FAILED``.
    """
    reason = ((stderr or "").strip() or (stdout or "").strip())[:500]
    name = launcher_name(command[0]) if command else "command"
    graphify_setup = (
        bool(command)
        and name.casefold() in {"graphify", "graphify.exe"}
        and len(command) >= 2
        and command[1] in GRAPHIFY_ABSORBED_SUBCOMMANDS
    )
    if returncode == 0:
        return "ok", reason
    folded = reason.casefold()
    if graphify_setup and any(marker in folded for marker in _CORPUS_EMPTY_MARKERS):
        return "continue", reason
    launcher_kind = _probe_kind_for_launcher(command, probes)
    if graphify_setup and launcher_kind in {"store-stub", "missing"} and (
        not reason or any(marker in folded for marker in _UNUSABLE_LAUNCH_MARKERS)
    ):
        return "continue", reason or f"executable probe is unusable for {name}"
    detail = reason or "no process output"
    return "fail", f"dependency command failed: {name}: {detail}"
def run_until_stalled(args: list[str], **kwargs: Any) -> subprocess.CompletedProcess:
    """Run without a wall-clock cap; stores.py stops it only when it stalls (#6377)."""
    module = _ce_load_module("chaos_engine_stores_watchdog", Path(__file__).with_name("stores.py"))
    return module.run_until_stalled(args, **kwargs)
def _run_transient_mempalace_mine(
    command: list[str], project: Path, *, runner=subprocess.run,
    extra_environment: dict[str, str] | None = None,
    budget: float = float("inf"),
    announce: bool = True,
) -> subprocess.CompletedProcess[str]:
    """Mine with no wall-clock cap (stall watchdog, #6377); retry a transient TLS EOF."""
    if announce:
        prepare_mempalace_mine(project, command)
    if runner is subprocess.run:
        runner = run_until_stalled
    elif getattr(runner, "inner", None) is subprocess.run and callable(getattr(runner, "rewrap", None)):
        runner = runner.rewrap(run_until_stalled)
    deadline = time.monotonic() + budget
    for attempt in range(3):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise RuntimeError("MemPalace setup retry budget exhausted")
        try:
            return _run_account_command(
                command,
                project,
                runner=runner,
                extra_environment=extra_environment,
                timeout=remaining if math.isfinite(remaining) else None,
            )
        except _AccountCommandError as error:
            if attempt == 2 or TRANSIENT_MEMPALACE_TLS_EOF not in error.full_output.upper():
                raise
            delay = (1, 2)[attempt]
            if deadline - time.monotonic() <= delay:
                raise
            time.sleep(delay)
    raise AssertionError("bounded MemPalace retry did not return or raise")
GRAPHIFY_EMPTY_OUTPUT_FINGERPRINT = "graphify-empty-output-after-version"
GRAPHIFY_ABSORBED_SUBCOMMANDS = frozenset({"extract", "install"})
def is_graphify_empty_output(command: list[str], error: BaseException) -> bool:
    """#6166 classifier: graphify(.exe) extract/install exited non-zero with empty streams."""
    if not command:
        return False
    name = Path(command[0]).name.casefold()
    return (
        name in {"graphify", "graphify.exe"}
        and len(command) >= 2
        and command[1] in GRAPHIFY_ABSORBED_SUBCOMMANDS
        and "no process output" in str(error)
    )
def record_known_flake(fingerprint: str, *, environ=None) -> str:
    """Emit one fingerprint line (stderr + GitHub job summary) so babysitters skip full logs."""
    environ = os.environ if environ is None else environ
    line = f"chaos-engine: known flake absorbed: {fingerprint} (#6166)"
    print(line, file=sys.stderr)
    summary = environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        try:
            with open(summary, "a", encoding="utf-8") as handle:
                handle.write(line + "\n")
        except OSError:
            return line
    return line
def _run_project_setup_command(
    command: list[str],
    project: Path,
    *,
    runner=subprocess.run,
    extra_environment: dict[str, str] | None = None,
    stdin=None,
    host_probes: list[dict[str, str]] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run one project-setup command.
    Windows reupgrade can launch graphify.exe for ``extract`` or
    ``install --platform agents`` and get a non-zero exit with empty streams
    even though ``--version`` still works (#6127, #6166). Retry once (after
    clearing a partial graphify-out for ``extract``, including a shared
    ``--out`` target). If the launcher is still healthy, keep the upgrade
    moving and emit the ``graphify-empty-output-after-version`` fingerprint;
    graphify output is derived data. A non-zero exit that prints a diagnostic
    stays red, and that diagnostic is the child reason (#6934). An empty
    corpus and an unusable graphify launcher (Store stub or missing binary)
    are the same false failure on every host and do not abort provision.
    A sibling tool's probe does not absorb a real extract diagnostic.
    """
    try:
        return _run_account_command(
            command,
            project,
            runner=runner,
            extra_environment=extra_environment,
            stdin=stdin,
        )
    except _AccountCommandError as error:
        decision, detail = decide_provision_child(
            command=command,
            returncode=1,
            stdout=error.stdout,
            stderr=error.stderr,
            probes=host_probes,
        )
        if decision == "continue":
            _stderr_note(f"chaos-engine: graphify setup continued: {detail}")
            return subprocess.CompletedProcess(command, 0, error.stdout, error.stderr)
        if not is_graphify_empty_output(command, error):
            raise
        partial = project / "graphify-out"
        if "--out" in command:
            try:
                out_parent = Path(command[command.index("--out") + 1])
            except (ValueError, IndexError):
                out_parent = None
            if out_parent is not None:
                partial = out_parent / "graphify-out"
        if (
            command[1] == "extract"
            and partial.exists()
            and not (partial / "graph.json").is_file()
        ):
            shutil.rmtree(partial, ignore_errors=True)
        try:
            return _run_account_command(
                command,
                project,
                runner=runner,
                extra_environment=extra_environment,
                stdin=stdin,
            )
        except _AccountCommandError as retry_error:
            if "no process output" not in str(retry_error):
                raise
            version = _run_account_command(
                [command[0], "--version"],
                project,
                runner=runner,
                extra_environment=extra_environment,
            )
            if version.returncode != 0:
                raise retry_error
            record_known_flake(GRAPHIFY_EMPTY_OUTPUT_FINGERPRINT)
            return version
_USER_DATA_DIR_MEMPALACE_EXCLUDES = ("node/**", "java/**", "cache/**", "payload/**", "projects/**", "store-registry/**")
def _apply_user_data_dir_mempalace_excludes(project: Path) -> bool:
    try:
        if project.resolve() != user_data_dir().resolve(): return False
    except (ImportError, OSError, RuntimeError, ValueError, NotImplementedError): return False
    cfg = project.resolve() / "mempalace.yaml"
    if is_link_or_reparse(cfg) or not cfg.is_file(): return False
    text = cfg.read_text(encoding="utf-8")
    if not re.search(r"(?m)^exclude_patterns\s*:", text):
        sep = "" if not text or text.endswith("\n") else "\n"
        cfg.write_text(text + sep + "exclude_patterns:\n" + "".join(f"  - '{p}'\n" for p in _USER_DATA_DIR_MEMPALACE_EXCLUDES), encoding="utf-8")
        return True
    flow = re.search(r"(?m)^exclude_patterns\s*:\s*\[([^\]]*)\]([ \t]*(?:#[^\n]*)?)(\n?)", text)
    if flow is not None:
        prior = [s for raw in flow.group(1).split(",") if (s := raw.strip().strip("'\""))]
        miss = [p for p in _USER_DATA_DIR_MEMPALACE_EXCLUDES if p not in prior]
        if not miss: return False
        rebuilt = f"exclude_patterns:{flow.group(2)}\n" + "".join(f"  - '{p}'\n" for p in (*prior, *miss))
        cfg.write_text(text[: flow.start()] + rebuilt + text[flow.end() :], encoding="utf-8")
        return True
    block = re.search(r"(?ms)^exclude_patterns\s*:[ \t]*(?:#[^\n]*)?(?:\n((?:[ \t]+[^\n]*\n?|[ \t]*\n)*)|\Z)", text)
    if block is None: return False
    body = block.group(1) or ""
    present = {(m.group(1) or m.group(2) or m.group(3)).strip() for m in re.finditer(r"(?m)^[ \t]+-\s*(?:'([^'\n]+)'|\"([^\"\n]+)\"|([^#\n]+?))\s*(?:#[^\n]*)?$", body)}
    miss = [p for p in _USER_DATA_DIR_MEMPALACE_EXCLUDES if p not in present]
    if not miss: return False
    head = text[: block.end()]
    sep = "" if head.endswith("\n") else "\n"
    cfg.write_text(head + sep + "".join(f"  - '{p}'\n" for p in miss) + text[block.end() :], encoding="utf-8")
    return True
def _run_account_mempalace_setup(
    project: Path,
    commands: dict[str, str],
    *,
    runner,
    local: dict[str, dict[str, object]],
    background_mine: bool,
    mine_spawner,
) -> None:
    """Init/mine project palace; merge owned excludes (#7465)."""
    user_configuration = mempalace_project_configuration_exists(project)
    for command in project_setup_plan(project, commands):
        environment = mempalace_project_setup_environment(project, command)
        if command[0] == commands.get("memory") and command[1:2] == ["init"]:
            environment.update(memory_init_environment(project))
        action = mempalace_project_setup_action(command)
        stdin = subprocess.DEVNULL if action == "init" else None
        if action == "mine" and background_mine:
            if apply_owned_mempalace_excludes(project) | _apply_user_data_dir_mempalace_excludes(project):
                _stderr_note(
                    "chaos-engine: merged missing MemPalace owned exclude_patterns into mempalace.yaml"
                )
            start_background_mempalace_mine(
                command, project, extra_environment=environment,
                spawner=mine_spawner or subprocess.Popen,
            )
            continue
        if action == "mine":
            if apply_owned_mempalace_excludes(project) | _apply_user_data_dir_mempalace_excludes(project):
                _stderr_note(
                    "chaos-engine: merged missing MemPalace owned exclude_patterns into mempalace.yaml"
                )
            _run_transient_mempalace_mine(
                command, project, runner=runner, extra_environment=environment
            )
        else:
            _run_project_setup_command(
                command,
                project,
                runner=runner,
                extra_environment=environment,
                stdin=stdin,
                host_probes=account_host_probes(local),
            )
        if action in {"init", "mine"}:
            if apply_owned_mempalace_excludes(project) | _apply_user_data_dir_mempalace_excludes(project):
                _stderr_note(
                    "chaos-engine: merged missing MemPalace owned exclude_patterns into mempalace.yaml"
                )
            mark_mempalace_project_setup(project)
def _managed_npm_unusable(path: Path, runner, cwd: Path) -> str | None:
    """Probe the managed npm. A broken file must not fall through to system npm."""
    command = [str(path), "--version"]
    if os.name == "nt" and str(path).lower().endswith((".cmd", ".bat")):
        command = ["cmd", "/c", *command]
    try:
        result = runner(
            command,
            cwd=cwd,
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
            stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError) as error:
        return (
            f"managed npm failed: {path}: {error}. "
            f"fix-next: repair the managed Node install at {path.parent}"
        )
    if getattr(result, "returncode", 1) != 0:
        return (
            f"managed npm failed: {path} exit {getattr(result, 'returncode', 1)}. "
            f"fix-next: repair the managed Node install at {path.parent}"
        )
    return None
def _reprobe_managed_account_runtimes(
    project: Path,
    specification: dict[str, object],
    actions: dict[str, dict[str, object]],
    commands: dict[str, str],
    local: dict[str, dict[str, object]],
    prerequisite_actions: dict[str, str],
    selected_system: str,
    *,
    runner,
    opener,
    which=shutil.which,
) -> tuple[dict[str, dict[str, object]], dict[str, str]]:
    """Install exact java/node and re-probe after non-reused prerequisite installs."""
    managed_python = None
    if prerequisite_actions["python"] != "reused":
        uv_command = commands.get("uv", "uv")
        try:
            found = _run_account_command(
                [uv_command, "python", "find", str(actions["python"]["resolvedVersion"])],
                project,
                runner=runner,
            )
        except _AccountCommandError as error:
            chosen = _system_python_after_uv_block(
                specification, selected_system, error
            )
            if chosen is None:
                raise
            _bind_reused_system_python(
                actions, commands, prerequisite_actions, chosen
            )
            found = None
        if found is None:
            candidate = None
        else:
            candidate = Path((found.stdout or "").strip()).resolve()
            if not candidate.is_file():
                raise RuntimeError("latest stable Python executable was not found after installation")
            managed_python = str(candidate)
    managed_java = None
    if prerequisite_actions["java"] != "reused":
        managed_java = install_exact_java(
            str(actions["java"].get("resolvedVersion") or ""),
            system=selected_system,
            opener=opener,
        )
    managed_node = None
    if prerequisite_actions["node"] != "reused":
        managed_node = install_exact_node(
            str(actions["node"].get("resolvedVersion") or ""),
            system=selected_system,
            opener=opener,
        )
        commands.pop("node", None)
    local, commands = discover_account_commands(
        specification, preferred_commands=commands, which=which, runner=runner
    )
    if managed_python is not None:
        python_contract = specification["dependencies"]["python"]  # type: ignore[index]
        probed = probe_account_dependency(
            "python", managed_python, python_contract, runner=runner  # type: ignore[arg-type]
        )
        local["python"] = {
            "status": "healthy" if probed["healthy"] else "broken",
            **probed,
            "executable": managed_python,
            "siblings": {"python3": managed_python},
        }
        commands["python3"] = managed_python
    if managed_java is not None:
        java_contract = specification["dependencies"]["java"]  # type: ignore[index]
        probed = probe_account_dependency(
            "java", managed_java, java_contract, runner=runner  # type: ignore[arg-type]
        )
        local["java"] = {
            "status": "healthy" if probed["healthy"] else "broken",
            **probed,
            "executable": managed_java,
            "siblings": {"java": managed_java},
        }
        commands["java"] = managed_java
    if managed_node is not None:
        node_root = Path(managed_node).parent if selected_system == "windows" else Path(managed_node).parent.parent
        managed_npm = node_root / ("npm.cmd" if selected_system == "windows" else "bin/npm")
        managed_npx = node_root / ("npx.cmd" if selected_system == "windows" else "bin/npx")
        if not managed_npm.is_file() or not managed_npx.is_file():
            raise RuntimeError("latest stable Node sibling executables are incomplete")
        npm_failure = _managed_npm_unusable(managed_npm, runner, project)
        if npm_failure:
            raise RuntimeError(npm_failure)
        node_contract = specification["dependencies"]["node"]  # type: ignore[index]
        probed = probe_account_dependency(
            "node", managed_node, node_contract, runner=runner  # type: ignore[arg-type]
        )
        local["node"] = {
            "status": "healthy" if probed["healthy"] else "broken",
            **probed,
            "executable": managed_node,
            "siblings": {
                "node": managed_node,
                "npm": str(managed_npm.resolve()),
                "npx": str(managed_npx.resolve()),
            },
        }
        commands.update(
            node=managed_node,
            npm=str(managed_npm.resolve()),
            npx=str(managed_npx.resolve()),
        )
        publish_user_tool_paths(commands, _published_command_versions(local))
    missing = [
        name for name in ("uv", "python", "node", "java")
        if local.get(name, {}).get("healthy") is not True
    ]
    if missing:
        raise RuntimeError(
            "dependency prerequisite verification failed: " + ", ".join(missing)
        )
    return local, commands
_WINDOWS_UV_BINARIES = ("uv.exe", "uvx.exe", "uvw.exe")
_WINDOWS_UV_STALE_MARKER = ".ce-stale-"
def _is_windows_system(system: str) -> bool:
    return system.strip().casefold() in {"windows", "nt", "win32"}
def _uv_install_dir() -> Path:
    return _user_home() / ".local" / "bin"
def _is_windows_file_in_use_error(error: BaseException) -> bool:
    """True when Windows blocked overwriting an executable held open by another process."""
    if getattr(error, "winerror", None) == 32:
        return True
    chunks = [
        str(error),
        str(getattr(error, "stderr", "") or ""),
        str(getattr(error, "stdout", "") or ""),
        str(getattr(error, "full_output", "") or ""),
    ]
    blob = "\n".join(chunks).casefold()
    return any(
        marker in blob
        for marker in (
            "being used by another process",
            "sharing violation",
            "winerror 32",
            "os error 32",
        )
    )
def _cleanup_stale_windows_uv_backups(install_dir: Path) -> None:
    """Best-effort cleanup of prior rename-aside backups once processes release them."""
    if not install_dir.is_dir():
        return
    for name in _WINDOWS_UV_BINARIES:
        for candidate in install_dir.glob(f"{name}{_WINDOWS_UV_STALE_MARKER}*"):
            try:
                if not is_link_or_reparse(candidate) and candidate.is_file():
                    candidate.unlink(missing_ok=True)
            except OSError:
                pass
def _restore_windows_uv_backups(renamed: list[tuple[Path, Path]]) -> bool:
    """Restore rename-aside backups; return False if any backup failed to restore."""
    restored_all = True
    for source, backup in reversed(renamed):
        if backup.exists():
            try:
                backup.replace(source)
            except OSError:
                restored_all = False
    return restored_all
def _rename_aside_windows_uv_binaries(install_dir: Path) -> list[tuple[Path, Path]]:
    """Rename existing uv binaries aside so Windows uv-installer.ps1 can write fresh ones."""
    if not install_dir.is_dir():
        return []
    renamed: list[tuple[Path, Path]] = []
    suffix = f"{_WINDOWS_UV_STALE_MARKER}{os.getpid()}-{secrets.token_hex(4)}"
    for name in _WINDOWS_UV_BINARIES:
        source = install_dir / name
        try:
            is_regular = source.exists() and not is_link_or_reparse(source) and source.is_file()
        except OSError:
            is_regular = False
        if not is_regular:
            continue
        backup = install_dir / f"{name}{suffix}"
        try:
            source.replace(backup)
        except OSError:
            _restore_windows_uv_backups(renamed)
            return []
        renamed.append((source, backup))
    return renamed
def _run_windows_uv_install_command(
    command: list[str],
    project: Path,
    actions: dict[str, dict[str, object]],
    commands: dict[str, str],
    local: dict[str, dict[str, object]],
    prerequisite_actions: dict[str, str],
    *,
    runner,
) -> bool:
    """Install/upgrade uv on Windows; return True if installed, False if healthy uv reused."""
    install_dir = _uv_install_dir()
    _cleanup_stale_windows_uv_backups(install_dir)
    try:
        _run_account_command(command, project, runner=runner)
        return True
    except (_AccountCommandError, OSError) as error:
        if not _is_windows_file_in_use_error(error):
            raise
        active_error: BaseException = error
        restore_ok = True
        renamed = _rename_aside_windows_uv_binaries(install_dir)
        if renamed:
            try:
                _run_account_command(command, project, runner=runner)
            except BaseException as retry_error:
                restore_ok = _restore_windows_uv_backups(renamed)
                if (
                    not isinstance(retry_error, (_AccountCommandError, OSError))
                    or not _is_windows_file_in_use_error(retry_error)
                ):
                    raise
                active_error = retry_error
            else:
                for _, backup in renamed:
                    try:
                        backup.unlink(missing_ok=True)
                    except OSError:
                        pass
                return True
        local_uv = local.get("uv") if isinstance(local.get("uv"), dict) else {}
        existing_uv = commands.get("uv")
        if (
            restore_ok
            and local_uv.get("healthy") is True
            and isinstance(existing_uv, str)
            and bool(existing_uv.strip())
        ):
            prerequisite_actions["uv"] = "reused"
            uv_action = actions.get("uv")
            resolved_uv = (
                str(uv_action.get("resolvedVersion") or "latest")
                if isinstance(uv_action, dict)
                else "latest"
            )
            installed_uv = (
                str(local_uv.get("version") or "existing")
                if local_uv.get("version")
                else "existing"
            )
            if isinstance(uv_action, dict):
                uv_action["action"] = "reused"
                uv_action["upgradeDeferredReason"] = "executable-in-use"
            display_uv = _display_managed_path(install_dir / "uv.exe", project)
            _stderr_note(
                f"chaos-engine: uv upgrade to {resolved_uv} deferred because "
                f"{display_uv} is in use by another process; "
                f"reusing healthy uv {installed_uv}"
            )
            return False
        display_uv = _display_managed_path(install_dir / "uv.exe", project)
        redacted_error = _redact_probe_text(active_error)
        raise _AccountCommandError(
            f"uv installation failed because {display_uv} is locked by another process "
            f"({redacted_error}). fix-next: close terminals, IDEs, or background uv/MCP processes "
            f"using uv.exe and rerun the ChaosEngine installer",
            stderr=_redact_probe_text(getattr(active_error, "stderr", "")),
            stdout=_redact_probe_text(getattr(active_error, "stdout", "")),
        ) from active_error
def _install_non_reused_account_prerequisites(
    project: Path,
    specification: dict[str, object],
    actions: dict[str, dict[str, object]],
    commands: dict[str, str],
    local: dict[str, dict[str, object]],
    prerequisite_actions: dict[str, str],
    selected_system: str,
    *,
    runner,
    which,
    opener,
    provider: str | None,
) -> tuple[dict[str, dict[str, object]], dict[str, str]]:
    """Download and bind uv/python/node/java when account actions require it."""
    selected_provider = provider or ""
    prerequisite_commands = prerequisite_command_plan(
        selected_system,
        selected_provider,
        prerequisite_actions,
        node_major=int(str(actions["node"].get("resolvedVersion") or "22").split(".", 1)[0]),
        node_version=str(actions["node"].get("resolvedVersion") or ""),
        python_version=str(actions["python"].get("resolvedVersion") or ""),
        uv_version=str(actions["uv"].get("resolvedVersion") or ""),
        which=which,
    )
    for name in ("uv", "python", "node", "java"):
        if name == "python" and prerequisite_actions["python"] != "reused":
            chosen = _system_python_before_uv_download(specification, selected_system)
            if chosen is not None:
                _bind_reused_system_python(
                    actions, commands, prerequisite_actions, chosen
                )
                prerequisite_commands["python"] = []
            else:
                prerequisite_actions["python"], prerequisite_commands["python"] = (
                    plan_downloadable_python(
                        actions["python"], specification, commands.get("uv", "uv"),
                        project, runner=runner,
                    )
                )
        for command in prerequisite_commands[name]:
            if command[0] == "uv" and commands.get("uv"):
                command = [commands["uv"], *command[1:]]
            if name == "uv" and _is_windows_system(selected_system):
                if not _run_windows_uv_install_command(
                    command,
                    project,
                    actions,
                    commands,
                    local,
                    prerequisite_actions,
                    runner=runner,
                ):
                    break
                continue
            try:
                _run_account_command(command, project, runner=runner)
            except _AccountCommandError as error:
                if name != "python":
                    raise
                chosen = _system_python_after_uv_block(
                    specification, selected_system, error
                )
                if chosen is None:
                    raise
                _bind_reused_system_python(
                    actions, commands, prerequisite_actions, chosen
                )
                break
        if name == "uv" and prerequisite_actions["uv"] != "reused":
            selected_uv = which("uv", path=_account_search_path())
            if not selected_uv:
                raise RuntimeError("latest stable uv executable was not found after installation")
            commands["uv"] = str(Path(selected_uv).resolve())
    return _reprobe_managed_account_runtimes(
        project,
        specification,
        actions,
        commands,
        local,
        prerequisite_actions,
        selected_system,
        runner=runner,
        opener=opener,
        which=which,
    )
def _gh_system(system: str) -> str:
    folded = system.casefold()
    if folded == "linux":
        return "linux"
    if folded in {"darwin", "macos"}:
        return "darwin"
    if folded in {"win32", "windows"}:
        return "win32"
    raise ValueError(f"unsupported platform: {system}")
def _gh_arch(machine: str) -> str:
    folded = machine.casefold()
    if folded in {"x86_64", "amd64", "x64"}:
        return "amd64"
    if folded in {"aarch64", "arm64"}:
        return "arm64"
    raise ValueError(f"unsupported architecture: {machine}")
def gh_release_asset(version: str, system: str, machine: str) -> str:
    """Official cli/cli asset name for linux, darwin, or win32."""
    if not isinstance(version, str) or re.fullmatch(r"\d+(?:\.\d+)+", version) is None:
        raise ValueError("GitHub CLI version pin is invalid")
    system_name = _gh_system(system)
    arch = _gh_arch(machine)
    if system_name == "linux":
        return f"gh_{version}_linux_{arch}.tar.gz"
    if system_name == "darwin":
        return f"gh_{version}_macOS_{arch}.zip"
    if arch != "amd64":
        raise ValueError(f"unsupported platform: {system}/{machine}")
    return f"gh_{version}_windows_amd64.zip"
def gh_release_url(version: str, system: str, machine: str) -> str:
    asset = gh_release_asset(version, system, machine)
    return f"https://github.com/cli/cli/releases/download/v{version}/{asset}"
def account_tool_bin() -> Path:
    """Bin directory uv tool shims already use (``UV_TOOL_BIN_DIR`` or ``~/.local/bin``)."""
    override = os.environ.get("UV_TOOL_BIN_DIR", "").strip()
    if override:
        return Path(override)
    return _user_home() / ".local" / "bin"
def gh_account_plan(
    *,
    found: str | None,
    system: str,
    machine: str,
    version: str,
    bin_dir: Path,
) -> dict[str, object]:
    """Plan a GitHub CLI install. A found binary downloads nothing.
    ``commands`` is an argv list, never a shell string. The probe is ``gh --version``.
    """
    asset = gh_release_asset(version, system, machine)
    url = gh_release_url(version, system, machine)
    destination = bin_dir / ("gh.exe" if _gh_system(system) == "win32" else "gh")
    probe = ["gh", "--version"]
    if isinstance(found, str) and found.strip():
        return {
            "action": "reused",
            "asset": asset,
            "url": url,
            "destination": destination,
            "commands": [],
            "probe": probe,
        }
    return {
        "action": "installed",
        "asset": asset,
        "url": url,
        "destination": destination,
        "commands": [[url, "--output", str(destination)]],
        "probe": probe,
    }
def _gh_checksum(version: str, asset: str, *, opener) -> str:
    url = (
        f"https://github.com/cli/cli/releases/download/v{version}/"
        f"gh_{version}_checksums.txt"
    )
    with _open_with_retry(opener, url, timeout=30) as response:
        payload = response.read(MAX_CONTROL_BYTES + 1)
    if len(payload) > MAX_CONTROL_BYTES:
        raise ValueError("GitHub CLI checksum manifest exceeds the size limit")
    for line in payload.decode("utf-8", "replace").splitlines():
        parts = line.split()
        if len(parts) < 2:
            continue
        digest = parts[0].lower()
        if parts[-1].lstrip("*") == asset and re.fullmatch(r"[0-9a-f]{64}", digest):
            return digest
    raise ValueError("GitHub CLI checksum manifest is missing the selected release")
def install_gh_release(
    bin_dir: Path,
    *,
    version: str,
    system: str,
    machine: str,
    opener=urllib.request.urlopen,
) -> Path:
    """Download one official cli/cli archive and copy ``gh`` into ``bin_dir``."""
    asset = gh_release_asset(version, system, machine)
    url = gh_release_url(version, system, machine)
    expected = _gh_checksum(version, asset, opener=opener)
    windows = _gh_system(system) == "win32"
    binary_name = "gh.exe" if windows else "gh"
    bin_dir.mkdir(parents=True, exist_ok=True)
    archive = bin_dir / asset
    destination = bin_dir / binary_name
    staging = bin_dir / f".gh-extract-{secrets.token_hex(4)}"
    archive.unlink(missing_ok=True)
    try:
        _download_artifact(url, archive, expected, opener)
        _extract_runtime_archive(archive, staging)
        matches = [
            path for path in staging.rglob(binary_name)
            if path.is_file() and path.name == binary_name
        ]
        preferred = [path for path in matches if path.parent.name == "bin"]
        source = preferred or matches
        if not source:
            raise ValueError("GitHub CLI archive is missing gh")
        shutil.copyfile(source[0], destination)
        if not windows:
            destination.chmod(destination.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    finally:
        archive.unlink(missing_ok=True)
        if staging.exists() and not is_link_or_reparse(staging):
            shutil.rmtree(staging, ignore_errors=True)
    if not destination.is_file():
        raise ValueError("GitHub CLI archive is missing gh")
    return destination
def provision_gh(
    bin_dir: Path,
    *,
    version: str,
    system: str,
    machine: str,
    which=shutil.which,
    opener=urllib.request.urlopen,
) -> dict[str, object]:
    """Reuse ``gh`` when ``which`` finds it. Otherwise install the pinned release."""
    found = which("gh")
    plan = gh_account_plan(
        found=found if isinstance(found, str) else None,
        system=system,
        machine=machine,
        version=version,
        bin_dir=bin_dir,
    )
    if plan["action"] == "reused":
        return plan
    plan["destination"] = install_gh_release(
        bin_dir, version=version, system=system, machine=machine, opener=opener
    )
    return plan
def _ensure_account_prerequisites(
    project: Path,
    specification: dict[str, object],
    actions: dict[str, dict[str, object]],
    commands: dict[str, str],
    local: dict[str, dict[str, object]],
    *,
    runner,
    which,
    opener,
    system: str | None,
    provider: str | None,
) -> tuple[dict[str, dict[str, object]], dict[str, str]]:
    """Install uv/python/node/java when the account action is not reused."""
    selected_system = system or (
        "windows" if os.name == "nt" else "macos" if sys.platform == "darwin" else "linux"
    )
    if _is_windows_system(selected_system):
        selected_system = "windows"
    prerequisite_actions = {
        name: str(actions[name]["action"])
        for name in ("uv", "python", "node", "java")
    }
    if any(value != "reused" for value in prerequisite_actions.values()):
        local, commands = _install_non_reused_account_prerequisites(
            project,
            specification,
            actions,
            commands,
            local,
            prerequisite_actions,
            selected_system,
            runner=runner,
            which=which,
            opener=opener,
            provider=provider,
        )
    return local, commands
_ADOPTED_SYSTEM_PYTHON: tuple[str, str | None, str] | None = None
def _account_python_preference() -> str:
    """UV_PYTHON_PREFERENCE when it requests a system interpreter."""
    preference = os.environ.get("UV_PYTHON_PREFERENCE", "").strip().casefold()
    return preference if preference in {"system", "only-system"} else ""
def _command_is_app_control_block(error: BaseException) -> bool:
    """True when uv reported Windows error 4551/1260 while inspecting a child."""
    return classify_probe_failure(
        getattr(error, "winerror", None),
        getattr(error, "stderr", None) or error,
        error=error,
    ) == "code-integrity-blocked"
def _arm_empty_uv_python_install_dir() -> None:
    """Empty ``UV_PYTHON_INSTALL_DIR`` tells uv not to download a managed CPython."""
    os.environ["UV_PYTHON_INSTALL_DIR"] = ""
def _bind_reused_system_python(
    actions: dict[str, dict[str, object]],
    commands: dict[str, str],
    prerequisite_actions: dict[str, str],
    chosen: tuple[str, str | None, str],
) -> None:
    """Keep a signed system interpreter and skip the uv-managed download."""
    global _ADOPTED_SYSTEM_PYTHON
    path, status, preference = chosen
    _arm_empty_uv_python_install_dir()
    _ADOPTED_SYSTEM_PYTHON = (path, status, preference or "system")
    prerequisite_actions["python"] = "reused"
    record = actions.get("python")
    if isinstance(record, dict):
        record["action"] = "reused"
        record["executable"] = path
        record["pythonSignatureStatus"] = status
    commands["python3"] = path
def _system_python_before_uv_download(
    specification: dict[str, object], system: str
) -> tuple[str, str | None, str] | None:
    """Signed or requested system CPython, so uv does not download an unsigned build."""
    preference = _account_python_preference()
    folded = system.casefold()
    is_windows = folded in {"windows", "nt", "win32"}
    sac = is_windows and windows_app_control_enforced(platform_name="win32")
    if preference not in {"system", "only-system"} and not sac:
        return None
    if preference == "only-system" or sac:
        _arm_empty_uv_python_install_dir()
    path, status, chosen = _resolve_account_python(specification, system=system)
    if not path:
        return None
    return path, status, chosen or "system"
def _system_python_after_uv_block(
    specification: dict[str, object], system: str, error: BaseException
) -> tuple[str, str | None, str] | None:
    """After os error 4551, use a signed system interpreter when one exists."""
    if not _command_is_app_control_block(error):
        return None
    path, status, chosen = _resolve_account_python(
        specification, system=system, force=True
    )
    if not path:
        return None
    return path, status, chosen or "system"
def _find_system_python_path() -> str | None:
    """First usable system interpreter path, independent of the uv tool root."""
    for candidate in (
        shutil.which("python3"),
        shutil.which("python"),
        sys.executable,
    ):
        if not isinstance(candidate, str) or not candidate:
            continue
        try:
            path = Path(candidate).resolve()
        except OSError:
            continue
        if path.is_file():
            return str(path)
    return None
def _resolve_account_python(
    specification: dict[str, object],
    *,
    system: str | None = None,
    force: bool = False,
) -> tuple[str | None, str | None, str]:
    """R4/R5 interpreter choice for uv tool install on Windows and opt-ins.
    ``force`` looks for a signed system CPython after uv's managed interpreter
    was blocked (os error 4551) even when Smart App Control's registry bit is off.
    """
    if not force and _ADOPTED_SYSTEM_PYTHON is not None:
        return _ADOPTED_SYSTEM_PYTHON
    selected = (system or "").strip().casefold()
    if not selected:
        selected = (
            "windows" if os.name == "nt"
            else "macos" if sys.platform == "darwin"
            else "linux"
        )
    is_windows = selected in {"windows", "nt", "win32"}
    preference = _account_python_preference()
    sac_state = windows_app_control_enforced(
        platform_name="win32" if is_windows else sys.platform
    )
    if not force and not preference and not (is_windows and sac_state):
        return None, None, ""
    pin = _pinned_runtime_version(specification, "python") or "3.14"
    series = "3.14" if is_windows else (".".join(pin.split(".")[:2]) or "3.14")
    if is_windows:
        global _SIGNED_PYTHON_PROBE_ERROR
        _SIGNED_PYTHON_PROBE_ERROR = None
        signed = find_signed_system_python(series)
        probe_error = _SIGNED_PYTHON_PROBE_ERROR
        if signed:
            return signed, "Valid", "system"
        if probe_error:
            raise DependencyVerificationError(
                "dependency verification failed: python: missing "
                "(Authenticode signature check failed to run ("
                + probe_error
                + "); not an unsigned Python result). "
                "Verify PowerShell Get-AuthenticodeSignature works or run from Windows PowerShell.",
                unhealthy=("python",),
                components={
                    "python": {
                        "status": "missing",
                        "detail": "Authenticode signature check failed to run (" + probe_error + ")",
                        "exitCode": 1,
                        "executable": None,
                        "classification": "signature-probe-failed",
                        "stderrTail": probe_error,
                        "argv": [],
                    }
                },
            )
        if sac_state:
            evidence = {
                "status": "missing",
                "detail": "no signed system CPython satisfying the pin",
                "exitCode": None,
                "executable": None,
                "classification": "code-integrity-blocked",
                "stderrTail": APP_CONTROL_FIX_NEXT,
                "argv": [],
            }
            raise DependencyVerificationError(
                "dependency verification failed: python: missing "
                "(no signed system CPython " + series + " found). "
                + APP_CONTROL_FIX_NEXT,
                unhealthy=("python",),
                components={"python": evidence},
                code="CE-OS-APP-CONTROL-BLOCKED",
                fix_next=APP_CONTROL_FIX_NEXT,
            )
    if force and not preference and not sac_state:
        return None, None, ""
    fallback = _find_system_python_path()
    if fallback:
        return fallback, ("not-applicable" if not is_windows else "unverified"), "system"
    if preference == "only-system":
        raise DependencyVerificationError(
            "dependency verification failed: python: missing "
            "(UV_PYTHON_PREFERENCE=only-system but no system CPython was found). "
            "Install Python or change UV_PYTHON_PREFERENCE.",
            unhealthy=("python",),
            components={
                "python": {
                    "status": "missing",
                    "detail": "no system CPython",
                    "exitCode": None,
                    "executable": None,
                    "classification": None,
                    "stderrTail": "",
                    "argv": [],
                }
            },
        )
    return None, None, "system"
def _dependency_component_evidence(record: object) -> dict[str, object]:
    item = record if isinstance(record, dict) else {}
    status = item.get("status")
    if not isinstance(status, str) or not status:
        status = "healthy" if item.get("healthy") is True else "broken"
    executable = item.get("executable")
    redacted_exec = _redact_probe_text(executable) if isinstance(executable, str) else executable
    raw_argv = item.get("argv")
    redacted_argv = (
        [_redact_probe_text(part) if isinstance(part, str) else part for part in raw_argv]
        if isinstance(raw_argv, (list, tuple))
        else raw_argv
    )
    return {
        "status": status,
        "detail": item.get("detail"),
        "exitCode": item.get("exitCode"),
        "executable": redacted_exec,
        "classification": item.get("classification"),
        "stderrTail": item.get("stderrTail"),
        "argv": redacted_argv,
    }
def _dependency_failure_message(
    unhealthy: list[str], components: dict[str, dict[str, object]]
) -> str:
    """Keep the historical prefix and name every failing component."""
    parts: list[str] = []
    for name in unhealthy:
        item = components.get(name, {})
        status = str(item.get("status") or "broken")
        detail = item.get("detail")
        descriptor = str(detail or status)
        if item.get("classification") == "code-integrity-blocked":
            descriptor += ", App Control block"
        if descriptor and descriptor != status:
            rendered = f"{name}: {status} ({descriptor})"
        else:
            rendered = f"{name}: {status}"
        executable = item.get("executable")
        if isinstance(executable, str) and executable:
            rendered += f" at {_redact_probe_text(executable)}"
        parts.append(rendered)
    return "dependency verification failed: " + ", ".join(parts)
def install_account_dependencies(  # noqa: MC0001 - preflight then ordered account mutation.
    project: Path,
    specification: dict[str, object],
    *,
    runner=subprocess.run,
    opener=urllib.request.urlopen,
    which=shutil.which,
    system: str | None = None,
    provider: str | None = None,
    allow_root: bool = False,
    now: datetime | None = None,
    mine_spawner=None,
    background_mine_allowed: bool = True,
    disabled_components: Collection[str] = (),
) -> dict[str, object]:
    """Install/upgrade required tools for the invoking account, then initialize cwd."""
    global _ADOPTED_SYSTEM_PYTHON
    _ADOPTED_SYSTEM_PYTHON = None
    project = project.resolve()
    validate_runtime_specification(specification)
    if os.name != "nt" and hasattr(os, "geteuid") and os.geteuid() == 0 and not allow_root:
        raise RuntimeError("ChaosEngine installer must not run as root")
    prior_commands: dict[str, str] = {}
    try:
        prior_receipt = read_account_receipt(project)
        prior = prior_receipt.get("commands")
        if isinstance(prior, dict):
            prior_commands = {
                name: command for name, command in prior.items()
                if isinstance(name, str) and isinstance(command, str)
            }
    except ValueError:
        pass  # no usable account receipt yet; discover commands from the environment
    local, commands = discover_account_commands(
        specification, preferred_commands=prior_commands, which=which, runner=runner
    )
    disabled = {
        str(name).strip().casefold()
        for name in disabled_components
        if str(name).strip()
    }
    actions = resolve_account_actions(
        specification, local, opener=opener
    )
    apply_graphify_extra_repair(actions)
    for name in disabled:
        actions.pop(name, None)
    blocked = describe_blocked_dependencies(actions)
    if blocked:
        raise RuntimeError("dependency setup blocked: " + blocked)
    local, commands = _ensure_account_prerequisites(
        project,
        specification,
        actions,
        commands,
        local,
        runner=runner,
        which=which,
        opener=opener,
        system=system,
        provider=provider,
    )
    tool_actions = {
        name: str(actions.get(name, {}).get("action"))
        for name in ("mempalace", "graphify", "memory", "context7")
        if name in actions
    }
    resolved_versions = {
        name: actions.get(name, {}).get("resolvedVersion")
        if isinstance(actions.get(name, {}).get("resolvedVersion"), str) else None
        for name in (*tool_actions, "python")
    }
    if any(tool_actions.get(name) == "repaired" for name in ("graphify", "mempalace")) and not resolved_versions.get("python"):
        python_record = actions.get("python")
        installed_python = None
        if isinstance(python_record, dict):
            for key in ("installedVersion", "version"):
                candidate = python_record.get(key)
                if isinstance(candidate, str) and candidate.strip():
                    installed_python = candidate.strip()
                    break
        resolved_versions["python"] = (
            installed_python or _pinned_runtime_version(specification, "python")
        )
    if "uv" not in commands or "npm" not in commands:
        raise RuntimeError("dependency prerequisite siblings are incomplete")
    if any(value in {"installed", "upgraded", "repaired"} for value in (
        tool_actions.get("memory"), tool_actions.get("context7")
    )):
        require_user_writable_npm_prefix(commands["npm"], project, runner=runner)
    python_executable, python_signature_status, python_preference = _resolve_account_python(
        specification, system=system
    )
    for name, planned in account_tool_plan(
        project,
        specification,
        actions=tool_actions,
        executables={"uv": commands["uv"], "npm": commands["npm"]},
        resolved_versions=resolved_versions,
        python_executable=python_executable,
        python_preference=python_preference,
        disabled_components=disabled,
    ).items():
        for command in planned:
            try:
                if is_uv_tool_install_command(command):
                    run_uv_tool_install_with_lock(command, project, runner=runner)
                else:
                    _run_account_command(command, project, runner=runner)
            except (_AccountCommandError, OSError) as error:
                if name not in {"graphify", "mempalace"} or not _command_is_app_control_block(error):
                    raise
                python = commands.get("python3") or commands.get("python") or ""
                if command and isinstance(python, str) and python:
                    shim = write_optional_store_cmd_shim(command[0], python)
                    if shim:
                        try:
                            _run_account_command([shim, *command[1:]], project, runner=runner)
                            continue
                        except (_AccountCommandError, OSError):
                            pass
                record = local.setdefault(name, {})
                record["status"] = "degraded"
                record["healthy"] = False
                record["taskImpact"] = "advisory"
                record["classification"] = "degraded-policy-blocked"
                record["sacFallbackExhausted"] = True
                record["code"] = "CE-OS-APP-CONTROL-BLOCKED"
                record["fixNext"] = _optional_store_fix_next(name)
    gh_record = actions.get("gh")
    if isinstance(gh_record, dict) and gh_record.get("action") in {"installed", "upgraded", "repaired"}:
        gh_version = gh_record.get("resolvedVersion")
        if not isinstance(gh_version, str) or not gh_version.strip():
            raise ValueError("GitHub CLI version pin is missing")
        gh_system = system or (
            "windows" if os.name == "nt" else "macos" if sys.platform == "darwin" else "linux"
        )
        found_gh = which("gh")
        gh_plan = provision_gh(
            account_tool_bin(),
            version=gh_version.strip(),
            system=gh_system,
            machine=platform.machine(),
            which=which,
            opener=opener,
        )
        if gh_plan.get("action") == "reused" and isinstance(found_gh, str) and found_gh:
            commands["gh"] = found_gh
        elif gh_plan.get("action") != "reused":
            commands["gh"] = str(gh_plan["destination"])
            _prepend_process_path([str(Path(commands["gh"]).parent)])
    local, commands = discover_account_commands(
        specification, preferred_commands=commands, which=which, runner=runner
    )
    contracts = specification.get("dependencies")
    for name in disabled:
        contracts_map = contracts if isinstance(contracts, dict) else {}
        contract = contracts_map.get(name)
        executables = contract.get("executables") if isinstance(contract, dict) else None
        if isinstance(executables, list):
            for executable_name in executables:
                if isinstance(executable_name, str):
                    commands.pop(executable_name, None)
        local.pop(name, None)
    unhealthy = [
        name
        for name in ("uv", "python", "node", "java", "mempalace", "graphify", "memory", "context7")
        if name not in disabled and local.get(name, {}).get("healthy") is not True
    ]
    for extra_tool in ("graphify", "mempalace"):
        if extra_tool not in disabled and local.get(extra_tool, {}).get("extraImport") is False and extra_tool not in unhealthy:
            unhealthy.append(extra_tool)
    gh_record = actions.get("gh")
    if (
        isinstance(gh_record, dict)
        and gh_record.get("action") in {"installed", "upgraded", "repaired"}
        and local.get("gh", {}).get("healthy") is not True
        and "gh" not in unhealthy
    ):
        unhealthy.append("gh")
    unhealthy = release_optional_store_blocks(local, unhealthy)
    if unhealthy:
        components = {
            name: _dependency_component_evidence(local.get(name, {}))
            for name in unhealthy
        }
        code = (
            "CE-OS-APP-CONTROL-BLOCKED"
            if any(
                item.get("classification") == "code-integrity-blocked"
                for item in components.values()
            )
            else None
        )
        raise DependencyVerificationError(
            _dependency_failure_message(unhealthy, components),
            unhealthy=unhealthy,
            components=components,
            code=code,
            fix_next=APP_CONTROL_FIX_NEXT if code else None,
        )
    background_mine = background_mine_allowed and mempalace_mine_mode() == "background" and (
        mine_spawner is not None
        or runner is subprocess.run
        or getattr(runner, "inner", None) is subprocess.run
    )
    _run_account_mempalace_setup(
        project,
        commands,
        runner=runner,
        local=local,
        background_mine=background_mine,
        mine_spawner=mine_spawner,
    )
    final_components = select_account_receipt_components(project, actions, local)
    return write_account_receipt(
        project,
        final_components,
        account_receipt_commands(final_components, commands),
        now=now,
        python_executable=python_executable,
        python_signature_status=python_signature_status,
    )
def platform_key(*, system: str | None = None, machine: str | None = None) -> str:
    systems = {"windows": "windows", "linux": "linux", "darwin": "macos", "macos": "macos"}
    machines = {"x86_64": "x64", "amd64": "x64", "x64": "x64", "aarch64": "arm64", "arm64": "arm64"}
    system_name = systems.get((system or platform.system()).casefold())
    machine_name = machines.get((machine or platform.machine()).casefold())
    key = f"{system_name}-{machine_name}"
    if system_name is None or machine_name is None or key not in SUPPORTED_PLATFORMS:
        raise ValueError(f"unsupported platform: {system or platform.system()}/{machine or platform.machine()}")
    return key
def select_runtime_artifact(
    specification: dict[str, object], runtime: str, *, system: str | None = None,
    machine: str | None = None,
) -> dict[str, object]:
    runtimes = specification.get("runtimes")
    selected = runtimes.get(runtime) if isinstance(runtimes, dict) else None
    artifacts = selected.get("artifacts") if isinstance(selected, dict) else None
    artifact = artifacts.get(platform_key(system=system, machine=machine)) if isinstance(artifacts, dict) else None
    if not isinstance(artifact, dict):
        raise ValueError(f"runtime artifact is missing: {runtime}")
    url, digest = artifact.get("url"), artifact.get("sha256")
    if not isinstance(url, str) or not url.startswith("https://") or not isinstance(digest, str) or HEX_DIGEST.fullmatch(digest) is None:
        raise ValueError(f"runtime artifact is invalid: {runtime}")
    return dict(artifact)
def _pinned_runtime_version(specification: dict[str, object], name: str) -> str | None:
    """Pinned runtime version for ``name``, when the specification ships one."""
    runtimes = specification.get("runtimes")
    runtime = runtimes.get(name) if isinstance(runtimes, dict) else None
    version = runtime.get("version") if isinstance(runtime, dict) else None
    if isinstance(version, str) and version.strip():
        return version.strip()
    return None
def _pinned_package_identity(package: object) -> tuple[str, str] | None:
    """Return (name, version) for a uv ``name==version`` or npm ``name@version`` pin."""
    if not isinstance(package, str) or not package or any(character.isspace() for character in package):
        return None
    if "==" in package:
        name, version = package.split("==", 1)
    elif package.startswith("@") and package.count("@") >= 2:
        name, version = package.rsplit("@", 1)
    elif "@" in package and not package.startswith("@"):
        name, version = package.rsplit("@", 1)
    else:
        return None
    if not name or not version:
        return None
    return name, version
def _schema3_tools_match(tools: dict[str, object]) -> bool:
    """Same tool set, commands, and extras. Package versions may move; names may not."""
    if set(tools) != set(SCHEMA3_TOOLS):
        return False
    for name, expected in SCHEMA3_TOOLS.items():
        actual = tools.get(name)
        if not isinstance(actual, dict) or set(actual) != set(expected):
            return False
        for key, value in expected.items():
            if key == "package":
                expected_identity = _pinned_package_identity(value)
                actual_identity = _pinned_package_identity(actual.get("package"))
                if (
                    expected_identity is None
                    or actual_identity is None
                    or expected_identity[0] != actual_identity[0]
                ):
                    return False
                continue
            if actual.get(key) != value:
                return False
    return True
def validate_runtime_specification(specification: dict[str, object]) -> None:
    if specification.get("schemaVersion") not in {2, 3}:
        raise ValueError("dependency specification schema is unsupported")
    if specification.get("schemaVersion") == 3:
        dependencies = specification.get("dependencies")
        tools = specification.get("tools")
        if not isinstance(dependencies, dict) or not {
            "uv", "python", "node", "java", "mempalace", "graphify", "memory", "context7",
            "maven-tools-mcp",
        } <= set(dependencies):
            raise ValueError("account dependency specification is invalid")
        if not isinstance(tools, dict):
            raise ValueError("tool dependency specification is invalid")
        if not _schema3_tools_match(tools):
            raise ValueError("tool dependency specification is not the exact schema v3 contract")
        for name, contract in dependencies.items():
            if (
                not isinstance(contract, dict)
                or not isinstance(contract.get("minimumVersion"), str)
                or not isinstance(contract.get("provider"), str)
                or not isinstance(contract.get("stableChannel"), str)
                or not isinstance(contract.get("executables"), list)
                or not isinstance(contract.get("probe"), list)
            ):
                raise ValueError(f"account dependency specification is invalid: {name}")
        return
    runtimes = specification.get("runtimes")
    if not isinstance(runtimes, dict):
        raise ValueError("dependency runtime specification is invalid")
    for name in ("uv", "node", "temurin"):
        runtime = runtimes.get(name)
        artifacts = runtime.get("artifacts") if isinstance(runtime, dict) else None
        if not isinstance(artifacts, dict) or set(artifacts) != set(SUPPORTED_PLATFORMS):
            raise ValueError(f"dependency runtime artifact matrix is invalid: {name}")
        for key in SUPPORTED_PLATFORMS:
            select_runtime_artifact(
                specification, name, system=key.split("-")[0], machine=key.split("-")[1]
            )
    platform_key()
def owned_node(root: Path) -> Path:
    return root / ("node/node.exe" if os.name == "nt" else "node/bin/node")
def memory_javascript(root: Path, name: str) -> Path:
    suffix = "dist/cli/main.js" if name == "memory" else "dist/mcp/server.js"
    return root / f"npm/node_modules/@aictx/memory/{suffix}"
def require_javascript_entrypoint(path: Path, relative: str) -> None:
    posix = relative.replace("\\", "/")
    name = Path(posix).name.casefold()
    if "node_modules/.bin/" in posix or name.endswith((".cmd", ".ps1")):
        raise ValueError(f"dependency entrypoint is an npm launcher shim: {relative}")
    if not posix.endswith(".js"):
        raise ValueError(f"dependency entrypoint is not JavaScript: {relative}")
    try:
        head = path.read_bytes()[:64]
    except OSError as error:
        raise ValueError(f"dependency entrypoint is unreadable: {relative}") from error
    shebang = head.split(b"\n", 1)[0]
    if head.startswith(b"#!") and b"node" not in shebang.lower():
        raise ValueError(f"dependency entrypoint is a POSIX shim: {relative}")
def node_dispatch(generation: Path, script: Path) -> dict[str, object]:
    node = owned_node(generation)
    relative = script.relative_to(generation).as_posix()
    require_javascript_entrypoint(script, relative)
    return {
        "kind": "node",
        "executable": node.relative_to(generation).as_posix(),
        "executableSha256": sha256(node),
        "executableSize": node.stat().st_size,
        "script": relative,
        "scriptSha256": sha256(script),
        "scriptSize": script.stat().st_size,
    }
def download_cache_root() -> Path:
    """Return the user-level, project-independent artifact cache keyed by sha256 (#6416)."""
    from runtime.user_paths import download_cache_dir
    return download_cache_dir()
def download_cache_status() -> dict[str, object]:
    """Report the shared download cache size."""
    root = download_cache_root()
    entries = [path for path in root.glob("*") if path.is_file()] if root.is_dir() else []
    return {"root": str(root), "artifacts": len(entries), "bytes": sum(path.stat().st_size for path in entries)}
def purge_download_cache() -> dict[str, object]:
    """Empty the shared download cache."""
    root = download_cache_root()
    removed = 0
    for path in root.glob("*") if root.is_dir() else ():
        if path.is_file():
            path.unlink()
            removed += 1
    return {"root": str(root), "removed": removed}
def _cached_artifact(expected: str, destination: Path) -> bool:
    entry = download_cache_root() / expected
    if not entry.is_file() or hashlib.sha256(entry.read_bytes()).hexdigest() != expected:
        return False
    shutil.copyfile(entry, destination)
    return True
def _remember_artifact(expected: str, source: Path) -> None:
    root = download_cache_root()
    try:
        root.mkdir(parents=True, exist_ok=True)
        partial = root / f".{expected}.{os.getpid()}.part"
        shutil.copyfile(source, partial)
        os.replace(partial, root / expected)
    except OSError:
        return  # the cache is an optimisation; a read-only home must not fail the install
def _download_artifact(
    url: str, destination: Path, expected: str, opener=urllib.request.urlopen, *, reporter=None
) -> None:
    if _cached_artifact(expected, destination):
        if reporter is not None:
            reporter.trace(f"cache hit {expected[:12]} → {destination.name}")
        return
    if reporter is not None:
        if getattr(reporter, "current_operation", None) != "Provision dependencies":
            reporter.start("Provision dependencies", detail=url)
        else:
            reporter.trace(f"download {url}")
        reporter.trace(f"download artifact → {destination.name} ({url})")
    digest = hashlib.sha256()
    total = 0
    try:
        with _open_with_retry(opener, url, timeout=60) as response, destination.open("xb") as stream:
            length = None
            headers = getattr(response, "headers", None)
            if headers is not None:
                try:
                    candidate = int(headers.get("Content-Length", ""))
                    length = (
                        candidate
                        if 0 < candidate <= MAX_RUNTIME_ARCHIVE_BYTES
                        else None
                    )
                except (TypeError, ValueError):
                    length = None
            if reporter is not None:
                reporter.begin_download(length, detail=url)
            while chunk := response.read(1024 * 1024):
                total += len(chunk)
                if total > MAX_RUNTIME_ARCHIVE_BYTES:
                    raise ValueError("runtime artifact exceeds the download limit")
                digest.update(chunk)
                stream.write(chunk)
                if reporter is not None:
                    reporter.downloaded(len(chunk))
        if digest.hexdigest() != expected:
            raise ValueError("runtime artifact checksum verification failed")
        clear_macos_quarantine(destination)
    except BaseException:
        destination.unlink(missing_ok=True)
        raise
    _remember_artifact(expected, destination)
def _safe_archive_members(archive: Path) -> list[tuple[str, bytes, int]]:
    result: list[tuple[str, bytes, int]] = []
    total = 0
    if archive.suffix == ".zip":
        with zipfile.ZipFile(archive) as bundle:
            for member in bundle.infolist():
                mode = member.external_attr >> 16
                if stat.S_ISLNK(mode):
                    raise ValueError("runtime archive contains a link")
                if member.is_dir():
                    continue
                total += member.file_size
                if total > MAX_RUNTIME_EXPANDED_BYTES:
                    raise ValueError("runtime archive expands beyond the size limit")
                result.append((member.filename, bundle.read(member), mode))
    else:
        with tarfile.open(archive, "r:*") as bundle:
            for member in bundle.getmembers():
                if member.issym() or member.islnk():
                    base = PurePosixPath(member.name).parent if member.issym() else PurePosixPath()
                    target = PurePosixPath(os.path.normpath(str(base / member.linkname)).replace("\\", "/"))
                    if target.is_absolute() or not target.parts or ".." in target.parts:
                        raise ValueError("runtime archive contains an unsafe link")
                    continue
                if not (member.isfile() or member.isdir()):
                    raise ValueError("runtime archive contains an unsafe entry")
                if member.isdir():
                    continue
                total += member.size
                if total > MAX_RUNTIME_EXPANDED_BYTES:
                    raise ValueError("runtime archive expands beyond the size limit")
                stream = bundle.extractfile(member)
                if stream is None:
                    raise ValueError("runtime archive entry is unreadable")
                result.append((member.name, stream.read(), member.mode))
    return result
def _extract_runtime_archive(archive: Path, destination: Path) -> None:
    members = _safe_archive_members(archive)
    if not members:
        raise ValueError("runtime archive is empty")
    split = [Path(name.replace("\\", "/")).parts for name, _, _ in members]
    if any(not parts or Path(*parts).is_absolute() or ".." in parts for parts in split):
        raise ValueError("runtime archive contains an unsafe path")
    strip = 1 if len({parts[0] for parts in split}) == 1 and all(len(parts) > 1 for parts in split) else 0
    destination.mkdir(parents=True)
    for (name, payload, mode), parts in zip(members, split):
        relative = Path(*parts[strip:])
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)
        if os.name != "nt" and mode & stat.S_IXUSR:
            target.chmod(target.stat().st_mode | stat.S_IXUSR)
        clear_macos_quarantine(target)
