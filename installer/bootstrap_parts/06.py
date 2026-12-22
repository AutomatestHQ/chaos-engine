def emit_install_failure(
    code: str,
    error: BaseException,
    repository: str,
    reporter: InstallReporter | None = None,
    project: Path | None = None,
    opener=urllib.request.urlopen,
    token: str | None = None,
    published_url: str | None = None,
) -> str | None:
    """Print the failure panel. Cancellation stays a short resume hint with no report."""
    stream = reporter.stream if reporter is not None else sys.stderr
    unicode = reporter._unicode if reporter is not None else stream_supports_unicode(stream)
    color = reporter._color if reporter is not None else False
    intensity = reporter._intensity if reporter is not None else False
    tty = reporter._tty if reporter is not None else stream_is_tty(stream)
    hyperlinks = reporter._hyperlinks if reporter is not None else False
    if code == "CE-INSTALL-CANCELLED":
        print("Installation interrupted. Last verified generation was kept.", file=stream)
        print("Rerun the same install command to continue.", file=stream)
        if os.environ.get("CHAOS_ENGINE_DEBUG") == "1":
            traceback.print_exc()
        return None
    prefix = installer_cli_prefix(project)
    status_command = f"{prefix} status --project . --json" if prefix else "not available"
    doctor_command = f"{prefix} doctor --project . --json" if prefix else "not available"
    fields = installer_issue_fields(
        code,
        error,
        reporter,
        project,
        status_command,
        doctor_command,
    )
    fields["fix_next"] = next_fix_hint(code, error, prefix)
    if published_url:
        # The heal-handoff path already published this URL. Do not file again.
        issue_url = published_url
    else:
        issue_url = publish_installer_issue(
            repository,
            code,
            fields,
            opener=opener,
            token=token,
            extra=upgrade_query_extras(error),
            root=project,
        )
    blocked = app_control_blocked(error, code)
    prompt = heal_handoff_prompt(
        fields["doctor_command"],
        issue_url,
        artifacts=[],
        app_control_blocked=blocked,
    )
    sid = (
        getattr(reporter, "session_id", None)
        if reporter is not None
        else None
    ) or make_install_session_id()
    if project is not None:
        try:
            report = "Issue: " + issue_url + "\n\n" + issue_form_markdown(fields, root=project)
            _write_named_artifact(project, FAILURE_REPORT_RELATIVE, report)
            session_report = session_failure_report_path(project, sid)
            session_report.parent.mkdir(parents=True, exist_ok=True)
            session_report.write_text(report if report.endswith("\n") else report + "\n", encoding="utf-8")
            log_file = install_session_log_path(Path(project).resolve() / ".chaos-engine-state", sid)
            if not log_file.is_file():
                traces = [f"[+{ended:.3f}] {message}" for ended, message in (reporter.traces if reporter is not None else ())]
                log_lines = [redact(line, root=project) for line in traces]
                if not log_lines:
                    log_lines = [redact(one_line_cause(error), root=project)]
                log_file.parent.mkdir(parents=True, exist_ok=True)
                log_file.write_text("\n".join(log_lines) + "\n", encoding="utf-8")
            artifacts = present_state_artifacts(project, session_id=sid)
            for relative in (
                FAILURE_REPORT_RELATIVE,
                AGENT_PROMPT_RELATIVE,
                f".chaos-engine-state/failure-report-{sid}.txt",
                f".chaos-engine-state/agent-prompt-{sid}.md",
            ):
                if relative not in artifacts:
                    artifacts.append(relative)
            if core_install_py(project):
                for h_rel in (HEAL_HANDOFF_RELATIVE, f".chaos-engine-state/heal-handoff-{sid}.md"):
                    if h_rel not in artifacts:
                        artifacts.append(h_rel)
            prompt = heal_handoff_prompt(
                fields["doctor_command"],
                issue_url,
                artifacts=artifacts,
                app_control_blocked=blocked,
            )
            _write_named_artifact(project, AGENT_PROMPT_RELATIVE, prompt)
            session_prompt = session_agent_prompt_path(project, sid)
            session_prompt.parent.mkdir(parents=True, exist_ok=True)
            session_prompt.write_text(prompt if prompt.endswith("\n") else prompt + "\n", encoding="utf-8")
            if core_install_py(project):
                write_heal_handoff(project, fields, issue_url, session_id=sid)
        except OSError:
            pass
    local_cause = one_line_cause(error, root=project)
    if reporter is not None and not reporter.failure_cause:
        reporter.failure_cause = local_cause
    cause = reporter.failure_cause if reporter is not None and reporter.failure_cause else local_cause
    environ = reporter._env if reporter is not None else os.environ
    mode = copy_prompt_mode(environ, tty=tty)
    copied = copy_install_prompt(prompt, mode=mode, stream=stream)
    step_index, step_total, step_name = _failure_step(reporter)
    if not step_name and cause.startswith("Doctor "):
        step_name = "Verify"
    panel = format_install_failure_panel(
        step_index=step_index,
        step_total=step_total,
        step_name=step_name,
        cause=cause,
        cause_on_checklist=bool(reporter is not None and reporter._tty and reporter.failed_operation),
        issue_url=issue_url,
        repository=repository,
        project=project,
        prompt=prompt,
        unicode=unicode,
        color=color,
        intensity=intensity,
        hyperlinks=hyperlinks,
        copied=copied,
        session_id=sid,
    )
    if reporter is not None:
        reporter.show_failure_panel(panel)
    else:
        stream.write(panel)
        stream.flush()
    if os.environ.get("CHAOS_ENGINE_DEBUG") == "1":
        traceback.print_exc()
    return issue_url


def _post_install_entry(profile: Path) -> dict | None:
    try:
        document = json.loads(profile.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(document, dict):
        return None
    value = document.get("postInstall")
    script = value.get("script") if isinstance(value, dict) else None
    arguments = value.get("args", []) if isinstance(value, dict) else []
    script_path = PurePosixPath(script) if isinstance(script, str) else None
    if not (
        isinstance(script, str)
        and script_path is not None
        and not script_path.is_absolute()
        and script_path.parts[:1] != ("/",)
        and re.fullmatch(r"[A-Za-z0-9_./-]+\.py", script)
        and ".." not in script.split("/")
        and isinstance(arguments, list)
        and all(isinstance(item, str) and item.startswith("--") for item in arguments)
    ):
        return None
    name = document.get("name") if isinstance(document.get("name"), str) else profile.parent.name
    repository = document.get("repository") if isinstance(document.get("repository"), str) else ""
    ref = document.get("defaultBranch") if isinstance(document.get("defaultBranch"), str) else ""
    return {"pack": name, "script": script, "args": arguments, "repository": repository, "ref": ref}


def pack_post_installs(project: Path) -> list[dict]:
    """``postInstall`` entries of the project packs the installer selected.

    The pack home distribution installs that pack, so its ``postInstall`` runs.
    A portable install does not include the pack. Optional add-ons have no
    ``postInstall``. A ShaftHQ/SHAFT_ENGINE checkout keeps the profile in its
    own ``shaft-skills/ce-pack`` tree, which is the source when the harness
    checkout is not nested beside that pack. That home profile is marked
    ``home`` and may only run a script already in the checkout.
    """
    profiles = [(path, False) for path in (project / ".chaos-engine" / "packs").glob("*/profile.json")]
    homes = [
        path
        for path in sorted(project.glob("*/ce-pack/profile.json"))
        if (path.parent / "entrypoint.md").is_file() and not path.is_symlink()
    ]
    if len(homes) == 1:
        profiles.append((homes[0], True))
    found = []
    seen: set[tuple[str, tuple[str, ...]]] = set()
    for profile, home in profiles:
        entry = _post_install_entry(profile)
        if entry is None:
            continue
        key = (entry["script"], tuple(entry["args"]))
        if key in seen:
            continue
        seen.add(key)
        entry["home"] = home
        found.append(entry)
    return found


RAW_GITHUB_ORIGIN = "https://raw.githubusercontent.com"


def _format_migrate_to_user_hint(repository: str = "AutomatestHQ/chaos-engine") -> str:
    if os.name == "nt":
        raw_ps1 = f"{RAW_GITHUB_ORIGIN}/{repository}/main/install.ps1"
        pipe_cmd = f'$env:CHAOS_ENGINE_MIGRATE_TO_USER=1; irm "{raw_ps1}" | iex'
    else:
        raw_sh = f"{RAW_GITHUB_ORIGIN}/{repository}/main/install.sh"
        pipe_cmd = f'curl -fsSL "{raw_sh}" | bash -s -- --migrate-to-user'
    if shutil.which("chaosengine-harness"):
        cmd = f"chaosengine-harness --migrate-to-user\n    # or: {pipe_cmd}"
    else:
        cmd = pipe_cmd
    return (
        "Existing .chaos-engine/ detected; keeping project scope.\n"
        f"  To switch this project to global user scope, run:\n    {cmd}"
    )


def _pack_script_invocation(script_path: Path, entry: dict) -> tuple[list[str], dict[str, str]]:
    args = list(entry.get("args") or ())
    env = dict(os.environ)
    if PurePosixPath(entry["script"]).name == "install_shaft_agentic_tools.py":
        try:
            script_text = script_path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            script_text = ""
        if "--ensure-up-to-date" in script_text:
            if "--ensure-up-to-date" not in args:
                args.append("--ensure-up-to-date")
            if "--json" not in args:
                args.append("--json")
            env["SHAFT_MCP_BOOTSTRAP_BANNER_SHOWN"] = "1"
    return [sys.executable, str(script_path), *args], env


def _write_pack_post_install_log(project: Path, pack: str, stdout: str | None, stderr: str | None) -> Path | None:
    safe_pack = re.sub(r"[^A-Za-z0-9._-]+", "-", str(pack or "pack")).strip("-") or "pack"
    log_path = project / ".chaos-engine-state" / "logs" / f"pack-post-install-{safe_pack}.log"
    chunks = [part for part in (stdout or "", stderr or "") if part]
    if not chunks:
        return None
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text("\n".join(chunks), encoding="utf-8")
        return log_path
    except OSError:
        return None


def _run_pack_command(
    runner,
    argv: list[str],
    *,
    cwd: Path,
    env: dict[str, str],
    capture: bool,
    pack: str,
    verbose: bool,
):
    if runner is subprocess.run and capture:
        try:
            completed = runner(  # nosec B603 - fixed interpreter, validated pack script and flag list.
                argv,
                cwd=cwd,
                check=False,
                capture_output=True,
                text=True,
                env=env,
                stdin=subprocess.DEVNULL,
                timeout=300,
            )
        except subprocess.TimeoutExpired:
            completed = subprocess.CompletedProcess(
                argv, returncode=124, stdout="", stderr="pack postInstall timed out after 300s"
            )
        stdout = getattr(completed, "stdout", None)
        stderr = getattr(completed, "stderr", None)
        _write_pack_post_install_log(cwd, pack, stdout, stderr)
        if verbose:
            if stdout:
                sys.stdout.write(stdout)
                sys.stdout.flush()
            if stderr:
                sys.stderr.write(stderr)
                sys.stderr.flush()
        elif int(getattr(completed, "returncode", 0)) != 0 and stderr:
            tail = "\n".join(stderr.strip().splitlines()[-10:])
            if tail:
                print(tail, file=sys.stderr)
        return completed
    if runner is subprocess.run:
        try:
            return runner(  # nosec B603 - fixed interpreter, project script, validated flag list.
                argv,
                cwd=cwd,
                check=False,
                stdin=subprocess.DEVNULL,
                timeout=300,
            )
        except subprocess.TimeoutExpired:
            return subprocess.CompletedProcess(
                argv, returncode=124, stdout="", stderr="pack postInstall timed out after 300s"
            )
    return runner(  # nosec B603 - fixed interpreter, project script, validated flag list.
        argv,
        cwd=cwd,
        check=False,
    )


def run_pack_post_install(
    project: Path,
    repository: str,
    commit: str,
    entry: dict,
    *,
    opener=urllib.request.urlopen,
    runner=subprocess.run,
    capture: bool = True,
    verbose: bool = False,
) -> int:
    """Run the local pack installer, or a sealed script from this install commit."""
    relative = PurePosixPath(entry["script"])
    if relative.is_absolute() or ".." in relative.parts or not relative.parts or relative.parts[0] == "/":
        raise ValueError("CE-INSTALL-FAILED: pack postInstall script escapes the project")
    local = project.joinpath(*relative.parts)
    try:
        if not local.resolve().is_relative_to(project.resolve()):
            raise ValueError("CE-INSTALL-FAILED: pack postInstall script escapes the project")
    except OSError:
        pass
    pack_name = str(entry.get("pack") or "pack")
    if local.is_file() and not local.is_symlink():
        argv, env = _pack_script_invocation(local, entry)
        completed = _run_pack_command(
            runner,
            argv,
            cwd=project,
            env=env,
            capture=capture,
            pack=pack_name,
            verbose=verbose,
        )
        return int(completed.returncode)
    if os.environ.get("CHAOS_ENGINE_OFFLINE") == "1":
        raise ValueError("CE-INSTALL-FAILED: offline pack postInstall has no local script")
    # A home profile is not sealed payload. Its repository and defaultBranch
    # must not choose a URL. The script runs only when it is already local.
    if entry.get("home"):
        raise ValueError("CE-INSTALL-FAILED: pack postInstall has no local script")
    # Sealed pack payload downloads from this install's commit only.
    if COMMIT.fullmatch(str(commit)) is None:
        raise ValueError("CE-INSTALL-FAILED: pack postInstall ref is invalid")
    encoded_repository = "/".join(urllib.parse.quote(part, safe="") for part in str(repository).split("/"))
    encoded_ref = urllib.parse.quote(str(commit), safe="")
    content = read_response(
        opener,
        f"https://raw.githubusercontent.com/{encoded_repository}/{encoded_ref}/{entry['script']}",
        purpose="download",
    )
    with tempfile.TemporaryDirectory(prefix="ce-pack-post-install-") as temporary:
        script = Path(temporary) / Path(entry["script"]).name
        script.write_bytes(content)
        argv, env = _pack_script_invocation(script, entry)
        completed = _run_pack_command(
            runner,
            argv,
            cwd=project,
            env=env,
            capture=capture,
            pack=pack_name,
            verbose=verbose,
        )
    return int(completed.returncode)


def _run_framework_offers(project: Path) -> dict[str, object] | None:
    """Offer add-on agentic installers after the core is in place.

    ``--skip-tools`` skips dependency provisioning only. The consumer offer
    still runs, and it defaults to No in CI and without a TTY.
    """
    path = runtime_module(project / ".chaos-engine", "prerequisites.py")
    if not path.is_file() or path.is_symlink():
        return None
    import importlib.util

    spec = importlib.util.spec_from_file_location("ce_prerequisites_offer", path)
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
    runner = getattr(module, "run", None)
    if not callable(runner):
        return None
    try:
        out = runner(project, install_ok=True)
        return out if isinstance(out, dict) else None
    except Exception as error:  # noqa: BLE001 - the offer never fails the core install.
        print(f"ChaosEngine prerequisite offer failed: {error}", file=sys.stderr)
        return None


def post_install_packs(args, result: dict) -> int:
    project = Path(args.project).resolve()
    commit = str(result.get("commit") or args.branch or "main")
    verbose = bool(getattr(args, "verbose", False))
    worst = 0
    for entry in pack_post_installs(project):
        if args.skip_pack_post_install:
            print(f"Skipped {entry['pack']} pack postInstall (--skip-pack-post-install).", file=sys.stderr)
            continue
        if verbose:
            print(f"Running {entry['pack']} pack postInstall: {entry['script']}", file=sys.stderr)
        try:
            code = run_pack_post_install(
                project,
                args.repository,
                commit,
                entry,
                capture=True,
                verbose=verbose,
            )
        except (OSError, ValueError, urllib.error.URLError, RuntimeError) as error:
            code = 1
            print(f"{entry['pack']} pack postInstall could not start: {error}", file=sys.stderr)
        result.setdefault("packPostInstall", {})[entry["pack"]] = code
        if code:
            print(f"{entry['pack']} pack postInstall failed (exit {code}); ChaosEngine itself is installed. "
                  f"Rerun the installer, or run {entry['script']} {' '.join(entry['args'])}.", file=sys.stderr)
        worst = worst or code
    return worst


MINIMUM_PYTHON = (3, 14)


def python_floor_message(version: tuple[int, ...] | None = None) -> str:
    """What is missing, why, and the one fix (#7766)."""
    found = ".".join(str(part) for part in (version or sys.version_info)[:3])
    return (
        f"ChaosEngine requires Python {MINIMUM_PYTHON[0]}.{MINIMUM_PYTHON[1]} or newer; found {found}. "
        "Hooks and the installer refuse an older interpreter. "
        "Rerun the install one-liner, which provisions a supported Python through uv before any prompt.\n"
    )


def _run_bundled_install(args) -> int:
    """Install from a verified bundle without a blob download."""
    import zipfile

    bundle = Path(args.from_bundle)
    with zipfile.ZipFile(bundle) as archive:
        raw = archive.read("install.py")
    work = Path(tempfile.mkdtemp(prefix="ce-bundle-installer-"))
    script = work / "install.py"
    script.write_bytes(raw)
    argv = [
        str(script),
        "install",
        "--from-bundle",
        str(bundle),
        "--project",
        str(args.project),
        "--skip-tools",
    ]
    for flag, attr in (
        ("--dry-run", "dry_run"),
        ("--yes", "yes"),
        ("--quiet", "quiet"),
        ("--json", "json"),
        ("--allow-non-project", "allow_non_project"),
        ("--allow-downgrade", "allow_downgrade"),
        ("--keep-backup", "keep_backup"),
        ("--overwrite-edits", "overwrite_edits"),
        ("--build-dsl", "build_dsl"),
    ):
        if getattr(args, attr, False):
            argv.append(flag)
    if getattr(args, "scope", None) or getattr(args, "_explicit_scope", False):
        argv.extend(["--scope", str(getattr(args, "scope", None) or getattr(args, "_resolved_scope", "project"))])
    old = sys.argv
    try:
        sys.argv = argv
        runpy.run_path(str(script), run_name="__main__")
    except SystemExit as error:
        code = error.code
        return int(code) if isinstance(code, int) else (0 if code is None else 1)
    finally:
        sys.argv = old
    return 0


def apply_install_flags(args) -> dict[str, str | None]:
    """Copy one-liner flags into the environment the download plan already reads."""
    global _EXTERNAL_DERIVED_VERSION, _DERIVED_VERSION_FROM_STARTUP, _DERIVED_VERSION_STATE_STACK
    previous: dict[str, str | None] = {}
    _DERIVED_VERSION_STATE_STACK.append(
        (_EXTERNAL_DERIVED_VERSION, _DERIVED_VERSION_FROM_STARTUP)
    )

    def assign(key: str, value: str | None) -> None:
        if key not in previous:
            previous[key] = os.environ.get(key)
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value

    if getattr(args, "quiet", False):
        assign("CHAOS_ENGINE_QUIET", "1")
    color = getattr(args, "color", None)
    if getattr(args, "no_color", False) or color == "never":
        assign("NO_COLOR", "1")
        assign("CHAOS_ENGINE_COLOR", "never")
    elif color == "always":
        assign("CHAOS_ENGINE_COLOR", "always")
    elif color == "auto":
        assign("CHAOS_ENGINE_COLOR", "auto")
    if getattr(args, "ascii", False):
        assign("CHAOS_ENGINE_ASCII", "1")
    if getattr(args, "no_hyperlinks", False):
        assign("CHAOS_ENGINE_HYPERLINKS", "0")
    if getattr(args, "copy_prompt", False) and os.environ.get("CHAOS_ENGINE_COPY_PROMPT") != "osc52":
        assign("CHAOS_ENGINE_COPY_PROMPT", "1")
    if getattr(args, "dry_run", False):
        assign("CHAOS_ENGINE_DRY_RUN", "1")
    if getattr(args, "keep_edits", False):
        assign("CHAOS_ENGINE_KEEP_EDITS", "1")
    if getattr(args, "offline", False):
        assign("CHAOS_ENGINE_OFFLINE", "1")
    if getattr(args, "force", False):
        assign("CHAOS_ENGINE_FORCE", "1")
    if getattr(args, "no_input", False) or os.environ.get("CI") == "1":
        assign("CHAOS_ENGINE_NO_INPUT", "1")
    if getattr(args, "json", False):
        assign("CHAOS_ENGINE_JSON", "1")
    if getattr(args, "no_auto_addons", False):
        assign("CHAOS_ENGINE_NO_AUTO_ADDONS", "1")
    if getattr(args, "allow_non_project", False):
        assign("CHAOS_ENGINE_ALLOW_NON_PROJECT", "1")
    if getattr(args, "allow_downgrade", False):
        assign("CHAOS_ENGINE_ALLOW_DOWNGRADE", "1")
    if getattr(args, "keep_backup", False):
        assign("CHAOS_ENGINE_KEEP_BACKUP", "1")
    if getattr(args, "overwrite_edits", False):
        assign("CHAOS_ENGINE_OVERWRITE_EDITS", "1")
    if getattr(args, "build_dsl", False):
        assign("CHAOS_ENGINE_BUILD_DSL", "1")
    if getattr(args, "no_store_schedule", False):
        assign("CHAOS_ENGINE_STORE_SCHEDULE", "0")
    skills = getattr(args, "shaft_skills_version", None)
    if isinstance(skills, str) and skills.strip():
        assign("CHAOS_ENGINE_SHAFT_SKILLS_VERSION", skills.strip())
    external = derived_version_override()
    if _EXTERNAL_DERIVED_VERSION is None:
        _EXTERNAL_DERIVED_VERSION = external
    startup = None if _EXTERNAL_DERIVED_VERSION else startup_commit_version()
    assign(_DERIVED_VERSION_ENV, _EXTERNAL_DERIVED_VERSION or startup)
    _DERIVED_VERSION_FROM_STARTUP = bool(startup) and not bool(_EXTERNAL_DERIVED_VERSION)
    return previous


def restore_install_flags(previous: dict[str, str | None]) -> None:
    global _EXTERNAL_DERIVED_VERSION, _DERIVED_VERSION_FROM_STARTUP, _DERIVED_VERSION_STATE_STACK
    for key, value in previous.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value
    if _DERIVED_VERSION_STATE_STACK:
        _EXTERNAL_DERIVED_VERSION, _DERIVED_VERSION_FROM_STARTUP = _DERIVED_VERSION_STATE_STACK.pop()
    else:
        _EXTERNAL_DERIVED_VERSION, _DERIVED_VERSION_FROM_STARTUP = None, False


def resolve_version_pin(repository: str, pin: str | None, opener) -> str | None:
    """A release pin checks ``.sha256`` before any blob download. A 40-hex pin is the commit."""
    chosen = (pin or os.environ.get("CHAOS_ENGINE_VERSION") or "").strip()
    if not chosen:
        return None
    if COMMIT.fullmatch(chosen):
        return chosen
    if RELEASE_VERSION.fullmatch(chosen):
        document = verify_release_manifest(repository, chosen, opener)
        commit = str(document.get("commit") or "")
        if COMMIT.fullmatch(commit) is None:
            raise ValueError("CE-INSTALL-FAILED: release manifest commit is invalid")
        return commit
    raise ValueError("version must be 1.YYYYMMDD.N (or 0.4.YYYYMMDD.N) or a 40-hex commit")


def utf8_text_stream(stream) -> None:
    """cp1252 pipes encode U+2192 as ANSI unless the stream is UTF-8 first."""
    reconfigure = getattr(stream, "reconfigure", None)
    if callable(reconfigure):
        try:
            reconfigure(encoding="utf-8")
        except (AttributeError, OSError, ValueError):
            pass



def _log():
 try:return load_installer(checkout_root()).user_scope_paths()[2]
 except Exception:_load_install_catalog();return sys.modules["ce_user_paths"].state_dir()
def _trace(result, traces, *, session_id: str | None = None):
 try:
  written = load_installer(checkout_root()).write_user_scope_trace(result, traces)
  if session_id:
   sp = _log() / f"install-trace-{session_id}.json"
   sp.parent.mkdir(parents=True, exist_ok=True)
   sp.write_text(json.dumps({"result": result, "trace": list(traces)}, sort_keys=True, default=str) + "\n", encoding="utf-8")
  return written
 except Exception:
  try:
   p=_log()/"install-trace.json"
   p.parent.mkdir(parents=True,exist_ok=True)
   text = json.dumps({"result":result,"trace":list(traces)},sort_keys=True,default=str)+"\n"
   p.write_text(text,encoding="utf-8")
   if session_id:
    (_log() / f"install-trace-{session_id}.json").write_text(text, encoding="utf-8")
   return p
  except Exception:return

def _bootstrap_data_and_state_roots() -> tuple[list[Path], list[Path]]:
    raw_home = next((os.environ.get(k, "").strip() for k in ("CHAOS_ENGINE_USER_HOME", "HOME", "USERPROFILE") if os.environ.get(k, "").strip()), "")
    home = Path(os.path.expandvars(os.path.expanduser(raw_home))) if raw_home else Path(os.path.expanduser("~"))
    xdg_data = os.environ.get("XDG_DATA_HOME", "").strip()
    xdg_state = os.environ.get("XDG_STATE_HOME", "").strip()
    local_app = os.environ.get("LOCALAPPDATA", "").strip()
    data_roots: list[Path] = []
    state_roots: list[Path] = []
    if os.name == "nt":
        data_roots.append(Path(local_app) / "chaos-engine" if local_app else home / "AppData" / "Local" / "chaos-engine")
        state_roots.append(Path(local_app) / "chaos-engine" / "state" if local_app else home / "AppData" / "Local" / "chaos-engine" / "state")
    elif sys.platform == "darwin":
        data_roots.append(home / "Library" / "Application Support" / "chaos-engine")
        state_roots.append(home / "Library" / "Application Support" / "chaos-engine" / "state")
    data_roots.append(Path(xdg_data) / "chaos-engine" if xdg_data else home / ".local" / "share" / "chaos-engine")
    state_roots.append(Path(xdg_state) / "chaos-engine" if xdg_state else home / ".local" / "state" / "chaos-engine")
    if os.environ.get("CHAOS_ENGINE_USER_DIR", "").strip():
        data_roots.insert(0, Path(os.environ["CHAOS_ENGINE_USER_DIR"].strip()))
    if os.environ.get("CHAOS_ENGINE_STATE_DIR", "").strip():
        state_roots.insert(0, Path(os.environ["CHAOS_ENGINE_STATE_DIR"].strip()))
    return data_roots, state_roots


def _bootstrap_find_or_install_py314() -> str | None:
    """Resolve or auto-provision managed Python 3.14+ via stdlib before failing floor (#906)."""
    data_roots, state_roots = _bootstrap_data_and_state_roots()

    cands: list[str] = []
    for st in [Path.cwd() / ".chaos-engine-state", *state_roots]:
        ptr = st / "hook-python"
        if ptr.is_file() and not ptr.is_symlink():
            try:
                raw = ptr.read_text(encoding="utf-8").strip()
                if raw:
                    cands.append(raw)
            except OSError:
                pass
    for dr in data_roots:
        for exe in ("python3.14", "python3", "python", "python.exe"):
            cands.append(str(dr / "bin" / exe))
        if (dr / "python").is_dir():
            for exe in ("python.exe", "python3", "python"):
                cands.extend(str(m) for m in sorted((dr / "python").rglob(exe)))
    for exe in ("python3.14", "python3", "python"):
        if w := shutil.which(exe):
            cands.append(w)

    def _usable(exe: str) -> bool:
        if not exe or "\\microsoft\\windowsapps\\" in exe.replace("/", "\\").lower() or not Path(exe).is_file():
            return False
        if os.path.realpath(exe) == os.path.realpath(sys.executable):
            return False
        try:
            r = subprocess.run([exe, "-c", "import sys; raise SystemExit(0 if sys.version_info >= (3, 14) else 1)"], capture_output=True, timeout=15, check=False)
            return r.returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False

    for cand in cands:
        if _usable(cand):
            return cand
    uv_bin = next((str(dr / "bin" / n) for dr in data_roots for n in ("uv.exe", "uv") if (dr / "bin" / n).is_file()), None) or shutil.which("uv")
    if uv_bin:
        try:
            if subprocess.run([uv_bin, "python", "install", "3.14", "--no-progress"], capture_output=True, timeout=300, check=False).returncode == 0:
                found = subprocess.run([uv_bin, "python", "find", "3.14"], capture_output=True, text=True, timeout=30, check=False)
                resolved = found.stdout.strip().splitlines()[0].strip() if found.returncode == 0 and found.stdout.strip() else ""
                if resolved and _usable(resolved):
                    for st in state_roots[:1]:
                        try:
                            st.mkdir(parents=True, exist_ok=True)
                            (st / "hook-python").write_text(resolved + "\n", encoding="utf-8")
                        except OSError:
                            pass
                    return resolved
        except (OSError, subprocess.SubprocessError):
            pass
    return None


def main() -> int:
    global _EXTERNAL_DERIVED_VERSION, _DERIVED_VERSION_FROM_STARTUP
    _EXTERNAL_DERIVED_VERSION = derived_version_override()
    _DERIVED_VERSION_FROM_STARTUP = False
    utf8_text_stream(sys.stdout)
    harden_stream_encoding(sys.stderr)
    if sys.version_info < MINIMUM_PYTHON:
        if __name__ == "__main__" and not os.environ.get("CHAOS_ENGINE_REEXEC_PY") and not os.environ.get("PYTEST_CURRENT_TEST"):
            py314 = _bootstrap_find_or_install_py314()
            if py314:
                os.environ["CHAOS_ENGINE_REEXEC_PY"] = os.path.realpath(py314)
                if os.name == "nt":
                    return int(subprocess.run([py314, *sys.argv], check=False).returncode)
                os.execv(py314, [py314, *sys.argv])  # nosec B606 - managed Python 3.14 + this argv
        sys.stderr.write(python_floor_message())
        return 2
    if os.environ.get("CHAOS_ENGINE_ARGV_ONLY") == "1":
        print(json.dumps(sys.argv[1:]))
        return 0
    args, extra = parser().parse_known_args()
    _options, config = _load_install_catalog()
    try:
        resolved = config.resolve_config(
            Path(args.project),
            args=args,
            explicit_config=getattr(args, "config_path", None),
        )
    except config.ConfigError as error:
        print(str(error), file=sys.stderr)
        return 1
    config.apply_namespace(args, resolved)
    config.announce(resolved)
    mode = str(resolved.values.get("instructions.mode") or "merge")
    mode_source = str(resolved.sources.get("instructions.mode") or "default")
    scope = str(resolved.values.get("install.scope") or "user")
    scope_source = str(resolved.sources.get("install.scope") or "default")
    migrate = bool(getattr(args, "migrate_to_user", False)) or bool(resolved.values.get("install.migrate_to_user"))
    overlay = (Path(args.project) / ".chaos-engine").is_dir()
    if scope_source == "default" and overlay and not migrate:
        scope = "project"
        print(
            _format_migrate_to_user_hint(getattr(args, "repository", None) or "AutomatestHQ/chaos-engine"),
            file=sys.stderr,
        )
    elif migrate:
        scope = "user"
        scope_source = "cli"
    elif overlay and scope == "user" and not getattr(args, "quiet", False) and not getattr(args, "json", False):
        print(
            "Note: unpinned .chaos-engine/ overlay present alongside user scope; "
            "run --migrate-to-user or `tool.py upgrade --scope project` if versions skew.",
            file=sys.stderr,
        )
    args._resolved_mode = mode
    args._resolved_scope = scope
    args._explicit_scope = scope_source != "default"
    args._user_scope = scope == "user" and (scope_source != "default" or migrate)
    args._user_scope_also = scope == "both" and scope_source != "default"
    if resolved.values.get("install.optimize") is False:
        os.environ["CHAOS_ENGINE_NO_OPTIMIZE"] = "1"
    if mode == "replace" and os.environ.get("CI") == "1":
        args.no_input = True
    if mode == "replace" and scope == "user" and scope_source == "default":
        scope = "project"
        args._resolved_scope = scope
        args._user_scope = False
        print(
            "Replace mode keeps project scope; pass --scope user only for merge installs.",
            file=sys.stderr,
        )
    if mode == "replace" and scope == "user":
        print("CE_MODE_SCOPE_CONFLICT", file=sys.stderr)
        return 2
    if (
        mode == "replace"
        and mode_source != "default"
        and not getattr(args, "dry_run", False)
        and not getattr(args, "no_input", False)
        and not sys.stdin.isatty()
    ):
        print("CE_MODE_REPLACE_NEEDS_YES", file=sys.stderr)
        return 2
    addons_requested, addons_removed, unknown = split_addon_flags(extra)
    if unknown:
        parser().parse_args()  # argparse reports the unrecognized arguments and exits
    if (
        args.interactive
        and not args.no_input
        and os.environ.get("CI") != "1"
        and not sys.stdin.isatty()
    ):
        print("a prompt is required. fix-next: pass --yes or --no-input", file=sys.stderr)
        return 2
    flag_env = apply_install_flags(args)
    post_install_code = 0
    reporter = InstallReporter()
    if getattr(args, "verbose", False):
        reporter.enable_verbose()
    if getattr(args, "consumer", False):
        os.environ["CHAOS_ENGINE_CONSUMER"] = "1"
    try:
        args.project = lift_consumer_project(Path(args.project))
        if args.from_bundle is not None:
            return _run_bundled_install(args)
        allow_non_proj = bool(getattr(args, "allow_non_project", False) or os.environ.get("CHAOS_ENGINE_ALLOW_NON_PROJECT") == "1")
        eff_scope = str(getattr(args, "_resolved_scope", "user") or "user")
        if not args._user_scope and eff_scope != "user":
            _pre_download_check_project(Path(args.project), scope=eff_scope, allow_non_project=allow_non_proj, enforce_markers=True)
        pinned = resolve_version_pin(args.repository, args.version_pin, urllib.request.urlopen)
        if pinned:
            args.branch = pinned
        bundle_options = {}
        for name in (
            "memory",
            "mempalace",
            "graphify",
            "ponytail",
            "caveman",
            "icm-architect",
        ):
            attr = name.replace("-", "_")
            if getattr(args, f"without_{attr}", False):
                bundle_options[f"without_{name}"] = True
            if getattr(args, f"with_{attr}", False):
                bundle_options[f"with_{name}"] = True
        result = install_latest(
            args.project,
            repository=args.repository,
            branch=args.branch,
            skip_tools=args.skip_tools or os.environ.get("CHAOS_ENGINE_SKIP_TOOLS") == "1",
            with_maven_tools=args.with_maven_tools,
            maven_tools_mode=args.maven_tools_mode or "native",
            distribution=args.distribution,
            interactive=args.interactive and os.environ.get("CHAOS_ENGINE_NO_INPUT") != "1",
            reporter=reporter,
            bundle_options=bundle_options,
            addons_requested=addons_requested,
            addons_removed=addons_removed,
            hosts=",".join(args.hosts) if args.hosts else None,
            install_args=args,
            check_project=not bool(getattr(args, "allow_non_project", False)),
        )
        user=isinstance(result,dict)and result.get("scope")=="user"
        if not user and isinstance(result,dict)and result.get("status")not in{"upgrade-skipped","upgrade-failed","dry-run","manifest-missing"}:
            if getattr(args,"_pack_post_install_done",False):
                post_install_code=int(getattr(args,"_pack_post_install_code",0))
            else:
                post_install_code=post_install_packs(args,result)
            offers=_run_framework_offers(Path(args.project).resolve())
            if isinstance(offers,dict):
                result["frameworkOffers"]=offers
        if user:_trace(result,reporter.traces)
        elif not(isinstance(result,dict)and result.get("status")in{"dry-run","manifest-missing"}):
            root=Path(args.project).resolve();write_install_trace(root,result,reporter.traces);record_install_source(root,args.repository,args.branch)
        want_dsl = bool(getattr(args, "build_dsl", False)) or os.environ.get("CHAOS_ENGINE_BUILD_DSL", "").strip().casefold() in {"1", "true", "yes"}
        if want_dsl and isinstance(result, dict) and result.get("status") not in {"upgrade-skipped", "upgrade-failed", "dry-run", "manifest-missing"}:
            proj_path = Path(args.project).resolve()
            if (proj_path / ".git").exists():
                try:
                    import importlib.util as _ilu
                    heal_cands: list[Path] = []
                    if isinstance(result.get("payload"), str) and result["payload"]:
                        heal_cands.append(Path(result["payload"]) / "runtime" / "chaosbrain_heal.py")
                    heal_cands.append(proj_path / ".chaos-engine" / "runtime" / "chaosbrain_heal.py")
                    for dr in _bootstrap_data_and_state_roots()[0]:
                        rcp = dr / "user-receipt.json"
                        if rcp.is_file():
                            try:
                                cmt = str(json.loads(rcp.read_text(encoding="utf-8")).get("commit", "")).strip()
                                if cmt:
                                    heal_cands.append(dr / "payload" / cmt / "runtime" / "chaosbrain_heal.py")
                            except (OSError, ValueError):
                                pass
                    heal_file = next((p for p in heal_cands if p.is_file()), None)
                    if heal_file is not None:
                        _sp = _ilu.spec_from_file_location("_ce_cb_heal_boot", heal_file)
                        if _sp is not None and _sp.loader is not None:
                            _cb_heal = _ilu.module_from_spec(_sp)
                            _prev = sys.modules.get(_sp.name)
                            sys.modules[_sp.name] = _cb_heal
                            try:
                                _sp.loader.exec_module(_cb_heal)
                            except BaseException:
                                if _prev is None:
                                    sys.modules.pop(_sp.name, None)
                                else:
                                    sys.modules[_sp.name] = _prev
                                raise
                            _cb_heal.probe_and_heal_pillars(proj_path, auto_heal=True)
                    else:
                        import runtime.chaosbrain_heal as _cb_heal
                        _cb_heal.probe_and_heal_pillars(proj_path, auto_heal=True)
                except Exception as exc:  # noqa: BLE001 - optional post-verify DSL step never fails core install
                    if not getattr(args, "quiet", False):
                        print(f"Note: --build-dsl deferred: {exc}", file=sys.stderr)
    except SyncKeepEdits as error:
        reporter.close()
        for path in error.paths:
            print(path, file=sys.stderr)
        print("fix-next: review those files, then rerun without --keep-edits", file=sys.stderr)
        sid = getattr(reporter, "session_id", None) or make_install_session_id()
        state_base = Path(getattr(reporter, "state_root", None) or (Path(args.project).resolve() / ".chaos-engine-state"))
        log_file = install_session_log_path(state_base, sid)
        try:
            log_file.parent.mkdir(parents=True, exist_ok=True)
            if not log_file.is_file():
                log_file.write_text("\n".join(str(p) for p in error.paths) + "\n", encoding="utf-8")
        except OSError:
            pass
        print(f"log: {log_file.resolve()}", file=sys.stderr)
        return 3
    except BaseException as error:
        if isinstance(error, SystemExit):
            raise
        if getattr(error, "exit_code", None) == 2 and hasattr(error, "fix_next"):
            reporter.close()
            sys.stderr.write(f"ChaosEngine: refused — {error}\nfix-next: {error.fix_next}\n")
            sys.stderr.flush()
            return 2
        if isinstance(error, KeyboardInterrupt):
            reporter.close()
            if stream_is_tty(sys.stderr):
                sys.stderr.write("\x1b]9;4;0\x07\r\x1b[2K\x1b[?25h")
            code_sig = getattr(error, "signal_exit_code", 130)
            msg = (
                "ChaosEngine: terminated (exit 143). Previous installation was restored.\n"
                if code_sig == 143
                else "ChaosEngine: interrupted (exit 130). Last verified generation was kept.\n"
            )
            sys.stderr.write(msg)
            sys.stderr.flush()
            return int(code_sig)
        user=_install_args_user_scope(args)
        root=None if user else Path(args.project).resolve()
        reporter.fail(one_line_cause(error, root=root))
        reporter.close()
        code = classify_install_error(error)
        failed=failed_install_result(error)
        sid = getattr(reporter, "session_id", None) or make_install_session_id()
        (_trace(failed, reporter.traces, session_id=sid) if user else write_install_trace(root, failed, reporter.traces, session_id=sid))
        emit_install_failure(code,error,args.repository,reporter=reporter,project=root)
        try:
            state_dir = _log() if user else (Path(args.project).resolve() / ".chaos-engine-state")
            log_file = install_session_log_path(state_dir, sid)
            if not log_file.is_file():
                log_file.parent.mkdir(parents=True, exist_ok=True)
                lines = [redact(f"[+{ended:.3f}] {message}", root=root) for ended, message in reporter.traces]
                if not lines:
                    lines = [redact(one_line_cause(error), root=root)]
                log_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
            print(f"log: {log_file.resolve()}", file=sys.stderr)
        except Exception:
            if not user:raise
        return 1
    finally:
        restore_install_flags(flag_env)
    reporter.close()
    if isinstance(result, dict):
        actions = list(getattr(download_source, "last_actions", []) or [])
        if actions and "summary" not in result:
            result = dict(result)
            result["summary"] = format_sync_counts(actions)
            result["sync"] = sync_counts(actions)
    isatty = getattr(sys.stdout, "isatty", None)
    stdout_tty = bool(isatty()) if callable(isatty) else True
    json_mode = bool(args.json) or os.environ.get("CHAOS_ENGINE_JSON") == "1"
    quiet_mode = bool(args.quiet) or os.environ.get("CHAOS_ENGINE_QUIET") == "1"
    want_json = json_mode or not stdout_tty
    if want_json:
        print(json.dumps(result, sort_keys=True))
    elif isinstance(result,dict)and result.get("scope")=="user"and result.get("status")=="installed"and not quiet_mode and not getattr(reporter,"summary_printed",False):
        print("Next:",file=sys.stderr)
        print(f"  1. {PLAIN_NEXT_HOST_LINE}",file=sys.stderr)
        if result.get("coexistence")=="project-wins":
            print("  2. This folder has .chaos-engine/. The project install wins over the user layer.",file=sys.stderr)
    elif not quiet_mode and not getattr(reporter, "summary_printed", False):
        detected_hosts = detect_install_hosts()
        any_agent = any(found for _host, _label, found in detected_hosts) or bool(
            isinstance(result, dict) and result.get("clients")
        )
        doctor_cli = "py -3 .chaos-engine/install.py" if os.name == "nt" else "python3 .chaos-engine/install.py"
        print("Next:", file=sys.stderr)
        if any_agent:
            print("  1. open a host and invoke `/chaos-engine`", file=sys.stderr)
            print("  2. doctor anytime", file=sys.stderr)
        else:
            print(
                "  1. No supported AI agent was detected. Install or open a supported host "
                "(Claude Code, Codex, Cursor, Grok, Gemini CLI, OpenCode, or Antigravity) in this project.",
                file=sys.stderr,
            )
            print(
                f"  2. Run `{doctor_cli} doctor --project .` to verify and register hosts once installed.",
                file=sys.stderr,
            )
    if isinstance(result, dict):
        status_val = result.get("status")
        doctor_status = (
            result.get("doctor", {}).get("status")
            if isinstance(result.get("doctor"), dict)
            else None
        )
        if status_val == "upgrade-failed":
            return 1
        if status_val == "upgrade-skipped" and doctor_status not in {None, "healthy"}:
            return 1
    return 1 if post_install_code else 0


def _rebind_shared_helpers() -> None:
    """Use runtime.common when the tree is present. A lone curl|bash file keeps its copies."""
    root = checkout_root()
    common = root / "runtime" / "common.py"
    if not common.is_file():
        common = root / "harness" / "runtime" / "common.py"
    if not common.is_file():
        return
    harness = root / "harness"
    if harness.is_dir() and str(harness) not in sys.path:
        sys.path.insert(0, str(harness))
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    from runtime.common import python_floor_message as _floor
    from runtime.common import runtime_module as _runtime_module
    from runtime.common import valid_branch as _valid_branch

    globals()["python_floor_message"] = _floor
    globals()["runtime_module"] = _runtime_module
    globals()["valid_branch"] = _valid_branch


_rebind_shared_helpers()


if __name__ == "__main__":
    raise SystemExit(main())
