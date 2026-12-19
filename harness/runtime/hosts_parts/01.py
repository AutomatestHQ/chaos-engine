from __future__ import annotations
def _cleanup_failed_mempalace_initialization(
    *,
    connection,
    descriptor: int | None,
    database: Path,
    identity: tuple[int, int] | None,
    palace: Path,
    palace_created: bool,
    state_root: Path,
    state_root_created: bool,
) -> None:
    """Remove only state created by the failed initializer transaction."""
    if connection is not None:
        connection.close()
    if descriptor is not None:
        os.close(descriptor)
    try:
        current = os.stat(database, follow_symlinks=False)
    except OSError:
        current = None
    if current is not None and identity == (current.st_dev, current.st_ino):
        database.unlink()
    if palace_created and palace.exists() and not any(palace.iterdir()):
        palace.rmdir()
    if state_root_created and state_root.exists() and not any(state_root.iterdir()):
        state_root.rmdir()


_EMPTY_SQLITE_EXACT_SQL = """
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


def _write_empty_exact_sqlite(database: Path) -> None:
    """Create one empty sqlite_exact file. The parent directory must already exist."""
    descriptor = os.open(
        database,
        os.O_RDWR | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0),
        0o600,
    )
    os.close(descriptor)
    connection = sqlite3.connect(database)
    try:
        connection.executescript(_EMPTY_SQLITE_EXACT_SQL)
        connection.commit()
    finally:
        connection.close()


def _drop_created_exact_sqlite(database: Path) -> None:
    for suffix in ("", "-wal", "-shm"):
        path = Path(f"{database}{suffix}") if suffix else database
        try:
            if path.is_file() and not is_link_or_reparse(path):
                path.unlink()
        except OSError:
            continue


def _create_missing_external_sqlite(palace: Path) -> None:
    """Write sqlite_exact into a resolved palace that sits outside the checkout.

    The directory must already exist. This does not create a second
    ``.chaos-engine-state/mempalace`` and does not initialize over a link.
    """
    if is_link_or_reparse(palace) or not palace.is_dir():
        return
    database = palace / "sqlite_exact.sqlite3"
    if database.exists() or is_link_or_reparse(database):
        return
    try:
        _write_empty_exact_sqlite(database)
    except FileExistsError:
        return  # O_EXCL lost; another process owns sqlite_exact and its sidecars.
    except (OSError, sqlite3.Error, ValueError):
        _drop_created_exact_sqlite(database)
        return
    if mempalace_directory_status(palace).get("status") != "healthy":
        _drop_created_exact_sqlite(database)


def _align_mempalace_project_config(project: Path) -> None:
    """Point the project MemPalace config at sqlite_exact and the palace embedder."""
    module = _stores_status_module()
    align = getattr(module, "ensure_mempalace_project_config", None) if module is not None else None
    if not callable(align):
        return
    try:
        align(project)
    except (OSError, RuntimeError, ValueError, sqlite3.Error):
        return


def initialize_mempalace_runtime(project: Path) -> None:
    """Create only a fresh empty sqlite_exact collection; never migrate user state."""
    project = project.resolve()
    # #7465: merge owned excludes whenever runtime init is consulted (healthy or not).
    ensure_owned_mempalace_excludes(project)
    _align_mempalace_project_config(project)
    status = mempalace_runtime_status(project)["status"]
    if status == "healthy":
        return
    if status != "initialization-required":
        return
    palace = _status_palace(project)
    try:
        inside = palace.resolve().is_relative_to(project)
    except (OSError, ValueError):
        inside = False
    if not inside:
        _create_missing_external_sqlite(palace)
        return
    state_root = palace.parent

    validate_path(project, palace)
    state_root_created = not state_root.exists()
    palace_created = not palace.exists()
    state_root.mkdir(exist_ok=True)
    validate_path(project, palace)
    palace.mkdir(exist_ok=True)
    validate_path(project, palace)
    palace_stat = os.stat(palace, follow_symlinks=False)
    if not stat.S_ISDIR(palace_stat.st_mode):
        raise ValueError("ChaosEngine MemPalace state path is not a directory")
    palace_identity = (palace_stat.st_dev, palace_stat.st_ino)
    database = palace / "sqlite_exact.sqlite3"
    descriptor = None
    connection = None
    identity: tuple[int, int] | None = None
    try:
        kg_companions = {
            "knowledge_graph.sqlite3",
            "knowledge_graph.sqlite3-wal",
            "knowledge_graph.sqlite3-shm",
        }
        if any(child.name not in kg_companions or is_link_or_reparse(child) or not child.is_file() for child in palace.iterdir()):
            raise ValueError("ChaosEngine will not initialize over existing MemPalace state")
        validate_path(project, palace)
        named_palace = os.stat(palace, follow_symlinks=False)
        if palace_identity != (named_palace.st_dev, named_palace.st_ino):
            raise ValueError("ChaosEngine MemPalace state path changed before initialization")
        descriptor = os.open(
            database,
            os.O_RDWR | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0),
            0o600,
        )
        opened = os.fstat(descriptor)
        identity = (opened.st_dev, opened.st_ino)
        named_palace = os.stat(palace, follow_symlinks=False)
        if palace_identity != (named_palace.st_dev, named_palace.st_ino):
            raise ValueError("ChaosEngine MemPalace state path changed during initialization")
        os.close(descriptor)
        descriptor = None
        connection = sqlite3.connect(database)
        connection.executescript(_EMPTY_SQLITE_EXACT_SQL)
        connection.commit()
        connection.close()
        connection = None
        if mempalace_runtime_status(project)["status"] != "healthy":
            raise ValueError("fresh SQLite-exact MemPalace state failed validation")
    except BaseException:
        _cleanup_failed_mempalace_initialization(
            connection=connection,
            descriptor=descriptor,
            database=database,
            identity=identity,
            palace=palace,
            palace_created=palace_created,
            state_root=state_root,
            state_root_created=state_root_created,
        )
        raise


def parse_mcp_stdout_frames(stdout: str) -> list[dict[str, object]]:
    """Parse every non-empty stdio frame as one valid JSON-RPC 2.0 message."""
    frames: list[dict[str, object]] = []
    for line in stdout.splitlines():
        if not line.strip():
            continue
        value = json.loads(line)
        if not isinstance(value, dict) or value.get("jsonrpc") != "2.0":
            raise ValueError("invalid MCP stdout frame")
        if "id" in value and (
            isinstance(value["id"], bool)
            or not isinstance(value["id"], (str, int, type(None)))
        ):
            raise ValueError("invalid MCP stdout frame")
        if "params" in value and not isinstance(value["params"], (dict, list)):
            raise ValueError("invalid MCP stdout frame")
        if "error" in value:
            error = value["error"]
            if (
                not isinstance(error, dict)
                or isinstance(error.get("code"), bool)
                or not isinstance(error.get("code"), int)
                or not isinstance(error.get("message"), str)
            ):
                raise ValueError("invalid MCP stdout frame")
        if "method" in value:
            if (
                not isinstance(value["method"], str)
                or not value["method"]
                or "result" in value
                or "error" in value
            ):
                raise ValueError("invalid MCP stdout frame")
        elif (
            "id" not in value
            or ("result" in value) == ("error" in value)
        ):
            raise ValueError("invalid MCP stdout frame")
        frames.append(value)
    return frames


def _memory_origin_main_desync_output(stderr: str | None, stdout: str | None) -> bool:
    """Fingerprint the Memory default-branch hard-fail without treating other crashes as sync."""
    text = f"{stderr or ''}\n{stdout or ''}"
    return (
        "not synchronized with origin/" in text
        and "fix-next:" in text.casefold()
    )


DESYNC_FIX_NEXT_FALLBACK = (
    "git fetch origin main\n"
    "git merge --ff-only origin/main"
)


def _two_git_commands(text: str) -> str:
    """PowerShell 5.1 rejects ``&&``. Keep each git command on its own line."""
    if "&&" not in text:
        return text.strip()
    return "\n".join(part.strip() for part in text.split("&&") if part.strip())


def _sync_fix_next_text(project: Path) -> str:
    """Branch names come from tool.py ``sync_fix_next`` when that helper is on disk."""
    tool_path = Path(__file__).resolve().parent.parent / "tool.py"
    if not tool_path.is_file():
        return DESYNC_FIX_NEXT_FALLBACK
    try:
        module = _ce_load_module("_chaos_engine_sync_fix_next", tool_path)
        helper = getattr(module, "sync_fix_next", None)
        if not callable(helper):
            return DESYNC_FIX_NEXT_FALLBACK
        return _two_git_commands(str(helper(project)))
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
        return DESYNC_FIX_NEXT_FALLBACK


def _desync_fix_next(stderr: str | None, stdout: str | None, project: Path | None = None) -> str:
    """Reuse the fix-next the Memory tool printed (it names the resolved default branch)."""
    text = f"{stderr or ''}\n{stdout or ''}"
    match = re.search(r"fix-next:\s*([^\r\n]+)", text, re.IGNORECASE)
    if not match:
        return _sync_fix_next_text(project) if project is not None else DESYNC_FIX_NEXT_FALLBACK
    first = _two_git_commands(match.group(1))
    if "\n" in first:
        return first
    second = re.match(r"\r?\n[ \t]*(git [^\r\n]+)", text[match.end():])
    if second:
        return first + "\n" + second.group(1).strip()
    return first


def _bundle_component_enabled(project: Path | None, name: str) -> bool:
    """True unless .chaos-engine-state/bundle-options.json disables the component."""
    if project is None:
        return True
    path = Path(project) / ".chaos-engine-state" / "bundle-options.json"
    if not path.is_file():
        return True
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return True
    enabled = document.get("enabled") if isinstance(document, dict) else None
    return not (isinstance(enabled, dict) and enabled.get(name) is False)


def mcp_runtime_status(
    project: Path,
    managed_python: Path | None = None,
    account_commands: dict[str, str] | None = None,
) -> dict[str, str]:
    """Return one bounded MCP runtime result without retaining child output."""
    if not mcp_opt_in(project):
        # #6199: CLI-equivalent servers are not published, so nothing to probe.
        return {"status": "healthy", "detail": "mcp-opted-out"}
    mempalace_enabled = _bundle_component_enabled(project, "mempalace")
    if mempalace_enabled:
        palace = (
            resolved_central_palace(project)
            if repository_map_resolver_present(project)
            else _status_palace(project)
        )
        palace_status = None if palace is None else mempalace_directory_status(palace).get("status")
        if palace_status == "initialization-required" and not repository_map_resolver_present(project):
            # #6236: a missing store is fixable by `repair --component mempalace`.
            return {
                "status": "recovery-required",
                "detail": "mempalace-state",
                "code": "CE_MEMPALACE_UNINITIALIZED",
            }
        if palace_status != "healthy":
            return {"status": "recovery-required", "detail": "mempalace-state"}
        if account_commands is not None and not (project / "mempalace.yaml").is_file():
            return {"status": "recovery-required", "detail": "account-config"}
    required_commands = {"memory-mcp", "mempalace-mcp"} if mempalace_enabled else {"memory-mcp"}
    if account_commands is not None and not required_commands <= set(account_commands):
        return {"status": "recovery-required", "detail": "account-commands"}
    initialize = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-11-25",
                "capabilities": {},
                "clientInfo": {"name": "chaos-engine-doctor", "version": "1"},
            },
        }
    ) + "\n"
    protocol_probe = (
        initialize
        + json.dumps(
            {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}}
        )
        + "\n"
        + json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/list",
                "params": {},
            }
        )
        + "\n"
    )
    tool = project / ".chaos-engine/tool.py"
    environment = account_command_environment(account_commands)
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    environment.update(MEMPALACE_MCP_ENV)
    python = str(managed_python) if managed_python is not None else sys.executable
    probes = (
        (("memory-mcp", [python, str(tool), "memory-mcp"]), ("mempalace-mcp", [python, str(tool), "mempalace-mcp"]))
        if mempalace_enabled
        else (("memory-mcp", [python, str(tool), "memory-mcp"]),)
    )
    memory_origin_main_desync = False
    memory_origin_main_desync_fix_next = DESYNC_FIX_NEXT_FALLBACK
    for name, command in probes:
        try:
            result = subprocess.run(  # nosec B603 - fixed owned launcher and arguments.
                command,
                cwd=project,
                input=protocol_probe,
                capture_output=True,
                text=True,
                check=False,
                env=environment,
                timeout=30,
            )
        except subprocess.TimeoutExpired:
            return {"status": "recovery-required", "detail": f"{name}-timeout"}
        except OSError:
            return {"status": "recovery-required", "detail": f"{name}-unavailable"}
        if result.returncode != 0:
            if name == "memory-mcp" and _memory_origin_main_desync_output(
                result.stderr, result.stdout
            ):
                # Keep probing mempalace-mcp; required mcps stay non-blocking (#5630).
                memory_origin_main_desync = True
                memory_origin_main_desync_fix_next = _desync_fix_next(
                    result.stderr, result.stdout, project
                )
                continue
            return {"status": "recovery-required", "detail": f"{name}-exit"}
        try:
            responses = parse_mcp_stdout_frames(result.stdout)
        except (TypeError, ValueError, json.JSONDecodeError):
            return {"status": "recovery-required", "detail": f"{name}-invalid-json"}
        if not any(
            isinstance(response, dict)
            and response.get("id") == 1
            and isinstance(response.get("result"), dict)
            for response in responses
        ):
            return {"status": "recovery-required", "detail": f"{name}-initialize"}
        listed = next(
            (response for response in responses if isinstance(response, dict)
             and response.get("id") == 2),
            None,
        )
        listed_result = listed.get("result") if isinstance(listed, dict) else None
        if not isinstance(listed_result, dict) or not isinstance(
            listed_result.get("tools"), list
        ):
            return {"status": "recovery-required", "detail": f"{name}-tools-list"}
    if memory_origin_main_desync:
        return {
            "status": "compatible-legacy",
            "detail": "memory-origin-main-desync",
            "code": "CE_MEMORY_ORIGIN_MAIN_DESYNC",
            "fixNext": memory_origin_main_desync_fix_next,
        }
    return {"status": "healthy"}


def mcp_runtime_healthy(
    project: Path,
    managed_python: Path | None = None,
    account_commands: dict[str, str] | None = None,
) -> bool:
    """Retain the historical MCP health predicate for existing callers."""
    return mcp_runtime_status(project, managed_python, account_commands)["status"] == "healthy"


def hook_runtime_healthy(project: Path, managed_python: Path) -> bool:
    """Run changed-sensitive hook events through generated managed Python."""
    guard = project / ".chaos-engine/hooks/guard.py"
    if not managed_python.is_file() or not guard.is_file():
        return False
    for event in ("UserPromptSubmit", "PreToolUse", "PostToolUse"):
        payload = {"hook_event_name": event, "session_id": "chaos-engine-doctor"}
        if event != "UserPromptSubmit":
            payload.update({"tool_name": "Bash", "tool_input": {"command": "true"}})
        try:
            result = subprocess.run(  # nosec B603 - receipt-owned interpreter and hook.
                [str(managed_python), str(guard)], cwd=project, input=json.dumps(payload),
                capture_output=True, text=True, check=False, timeout=30,
                env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
            )
            if result.returncode or not isinstance(json.loads(result.stdout or "{}"), dict):
                return False
        except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
            return False
    return True


def client_probe_timeout() -> int:
    """Configurable host-CLI probe timeout in seconds (larger default on Windows; #477-C)."""
    default = 60 if os.name == "nt" else 30
    raw = os.environ.get("CHAOS_ENGINE_CLIENT_PROBE_TIMEOUT", "").strip()
    if not raw:
        return default
    try:
        parsed = int(raw)
        return parsed if parsed > 0 else default
    except ValueError:
        return default


def client_command(
    executable: str,
    arguments: list[str],
    project: Path,
    runner=subprocess.run,
    timeout: int | None = None,
) -> subprocess.CompletedProcess[str]:
    effective_timeout = client_probe_timeout() if timeout is None else timeout
    extra = {"stdin": subprocess.DEVNULL} if runner is subprocess.run else {}
    result = runner(  # nosec B603 - executable is resolved by shutil.which.
        [executable, *arguments],
        cwd=project,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        timeout=effective_timeout,
        **extra,
    )
    # Windows can hand back stdout/stderr as None (#6975: json.loads(None)
    # failed "Activate clients"). Normalize so callers see text.
    result.stdout = result.stdout or ""
    result.stderr = result.stderr or ""
    if result.returncode != 0:
        if _codex_marketplace_already_added(arguments, result.stdout):
            return result
        detail = (result.stderr or result.stdout).strip()
        raise RuntimeError(f"client plugin command failed: {detail}")
    return result


def _codex_marketplace_already_added(arguments: list[str], stdout: str) -> bool:
    if arguments[:3] != ["plugin", "marketplace", "add"]:
        return False
    try:
        payload = json.loads(stdout or "")
    except (json.JSONDecodeError, TypeError):
        return False
    return isinstance(payload, dict) and payload.get("alreadyAdded") is True


def log_codex_marketplace_path(root: Path) -> Path:
    """Log the absolute marketplace path Codex is about to receive."""
    resolved = Path(os.path.abspath(root))
    print(f"ChaosEngine Codex marketplace path: {resolved}", file=sys.stderr, flush=True)
    return resolved


def fsync_marketplace_tree(root: Path) -> None:
    """Flush a just-created marketplace so a child process can open it."""
    for dirpath, _dirnames, filenames in os.walk(root):
        for name in filenames:
            _fsync_marketplace_entry(os.path.join(dirpath, name))
        _fsync_marketplace_entry(dirpath)


def _fsync_marketplace_entry(path: str) -> None:
    try:
        descriptor = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(descriptor)
    except OSError:
        pass
    finally:
        os.close(descriptor)


_CODEX_CHILD_EXISTS = "import os,sys; sys.exit(0 if os.path.exists(sys.argv[1]) else 2)"


def codex_child_sees_path(path: Path) -> bool:
    """Ask a fresh interpreter whether the marketplace path exists."""
    try:
        result = subprocess.run(  # nosec B603 - local interpreter existence probe.
            [sys.executable, "-c", _CODEX_CHILD_EXISTS, os.path.abspath(path)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


def codex_marketplace_visible(root: Path) -> bool:
    """True when a child can open the marketplace manifest after a dir flush."""
    resolved = Path(os.path.abspath(root))
    manifest = resolved / ".codex-plugin" / "marketplace.json"
    target = manifest if manifest.is_file() else resolved
    if codex_child_sees_path(target):
        return True
    fsync_marketplace_tree(resolved)
    return codex_child_sees_path(target)


def codex_marketplace_resolve_failure(error: BaseException) -> bool:
    text = str(error)
    return (
        "failed to resolve local marketplace source path" in text
        or "os error 2" in text
        or "child cannot resolve" in text
    )


def client_json(
    executable: str,
    arguments: list[str],
    project: Path,
    runner=subprocess.run,
    timeout: int | None = None,
) -> object:
    result = client_command(executable, arguments, project, runner=runner, timeout=timeout)
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError as error:
        name = Path(executable).name
        raise RuntimeError(
            f"client plugin command `{name} {' '.join(arguments)}` returned invalid JSON"
        ) from error


_STALE_MARKETPLACE_HEADER = re.compile(
    r"^(?:client plugin command failed:\s*)?(?:Error:\s*)?"
    r"failed to load (?:configured )?marketplace(?: snapshot)?\(s\):\s*",
)
_STALE_MARKETPLACE_BULLET = re.compile(
    r"[-\u2022*]\s*`(?P<name>chaos-engine-[0-9a-f]{12})`\s+at\s+(?P<root>[^\n]+?)"
    r"(?::\s*|\s+)marketplace root does not contain a supported manifest\.?",
)
_SUPPORTED_MARKETPLACE_MANIFESTS = (
    ".agents/plugins/marketplace.json",
    ".agents/plugins/api_marketplace.json",
    ".claude-plugin/marketplace.json",
    ".cursor-plugin/marketplace.json",
)
_MAX_STALE_MARKETPLACE_PRUNES = 64
_HASHED_MARKETPLACE = re.compile(r"chaos-engine-[0-9a-f]{12}")


def strip_unsupported_plugin_hook_fields(doc: dict) -> tuple[dict, int]:
    """Drop ``statusMessage``. Grok's plugin hook schema rejects it."""
    removed = 0

    def walk(node: object) -> None:
        nonlocal removed
        if isinstance(node, dict):
            if "statusMessage" in node:
                node.pop("statusMessage", None)
                removed += 1
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(doc)
    return doc, removed


def _receipt_keeps_project_skill(project: Path, relative: str) -> bool:
    """Keep a project skill dir the host receipt still requires."""
    if not (project / RECEIPT_NAME).is_file():
        return False
    skill = f"{relative}/SKILL.md"
    if skill in receipt_owned_paths():
        return True
    try:
        document = json.loads((project / RECEIPT_NAME).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return False
    if not isinstance(document, dict):
        return False
    created = document.get("createdDirectories")
    if isinstance(created, list) and relative in created:
        return True
    after = document.get("after")
    return isinstance(after, dict) and skill in after


def deduplicate_host_skills(
    project: Path,
    home: Path,
    active_marketplaces: set[str],
) -> list[str]:
    """Drop local chaos-engine skill copies when the plugin marketplace is loaded."""
    plugin_loaded = bool(active_marketplaces & {"chaos-engine-project", "chaos-engine"})
    if not plugin_loaded:
        return []
    removed: list[str] = []
    roots = [project, home]
    for root in roots:
        for relative in (
            ".claude/skills/chaos-engine",
            ".agents/skills/chaos-engine",
            ".codex/skills/chaos-engine",
            ".grok/skills/chaos-engine",
            ".cursor/skills/chaos-engine",
        ):
            if root == project and _receipt_keeps_project_skill(project, relative):
                continue
            path = root / relative
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
                removed.append(str(path))
    return removed


def _owned_stale_marketplace_name(name: str, root: Path) -> str | None:
    if not root.is_absolute():
        return None
    try:
        if any(is_link_or_reparse(path) for path in (root, *root.parents)):
            return None
    except OSError:
        return None
    parts = tuple(os.path.normcase(part) for part in root.parts)
    durable = parts[-3:] == (
        os.path.normcase("ChaosEngine"),
        os.path.normcase("client-marketplaces"),
        os.path.normcase(name),
    )
    legacy = parts[-2:] == (
        os.path.normcase(".chaos-engine-state"),
        os.path.normcase("client-marketplace"),
    )
    if legacy:
        try:
            root.parent.parent.resolve()
        except OSError:
            return None
        legacy = _HASHED_MARKETPLACE.fullmatch(name) is not None
    if not durable and not legacy:
        return None
    try:
        supported_manifest = any(
            (root / relative).exists() or is_link_or_reparse(root / relative)
            for relative in _SUPPORTED_MARKETPLACE_MANIFESTS
        )
    except OSError:
        return None
    if supported_manifest:
        return None
    return name


def stale_owned_marketplaces(error: RuntimeError) -> list[str]:
    """Return every CE-owned stale marketplace named in a Claude load error."""
    text = str(error).strip()
    if _STALE_MARKETPLACE_HEADER.match(text) is None:
        return []
    names: list[str] = []
    seen: set[str] = set()
    for match in _STALE_MARKETPLACE_BULLET.finditer(text):
        name = match.group("name")
        if name in seen:
            continue
        owned = _owned_stale_marketplace_name(name, Path(match.group("root").strip()))
        if owned is None:
            continue
        seen.add(owned)
        names.append(owned)
    return names


def stale_owned_marketplace(error: RuntimeError) -> str | None:
    names = stale_owned_marketplaces(error)
    return names[0] if names else None


def remove_stale_marketplace_before_activation(
    client: str,
    executable: str,
    project: Path,
    *,
    runner=subprocess.run,
) -> None:
    arguments = ["plugin", "marketplace", "list", "--json"]
    removed: set[str] = set()
    for _ in range(_MAX_STALE_MARKETPLACE_PRUNES):
        try:
            client_json(executable, arguments, project, runner=runner)
            return
        except RuntimeError as error:
            names = [name for name in stale_owned_marketplaces(error) if name not in removed]
            if not names:
                raise
            for marketplace_name in names:
                remove = ["plugin", "marketplace", "remove", marketplace_name]
                if client == "claude":
                    remove.extend(["--scope", "local"])
                client_command(executable, remove, project, runner=runner)
                removed.add(marketplace_name)
    raise RuntimeError(
        "client plugin command failed: exhausted stale ChaosEngine marketplace prune attempts"
    )


def same_path(left: object, right: Path) -> bool:
    if not isinstance(left, str):
        return False
    try:
        return os.path.normcase(str(Path(left).resolve())) == os.path.normcase(str(right.resolve()))
    except OSError:
        return False


def activation_contract(project: Path) -> tuple[Path, str, str, str]:
    project = project.resolve()
    digest = hashlib.sha256(os.path.normcase(str(project)).encode()).hexdigest()[:12]
    marketplace_name = f"chaos-engine-{digest}"
    root = maven_tools_data_root() / "ChaosEngine/client-marketplaces" / marketplace_name
    manifest_path = project / "plugins/chaos-engine/.codex-plugin/plugin.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError("ChaosEngine plugin manifest is unavailable") from error
    version = manifest.get("version") if isinstance(manifest, dict) else None
    if not isinstance(version, str) or re.fullmatch(r"\d+\.\d+\.\d+", version) is None:
        raise ValueError("ChaosEngine plugin version is invalid")
    return root, marketplace_name, f"{PLUGIN_NAME}@{marketplace_name}", version


def activation_bundle_root(activation: dict[str, object]) -> Path:
    """Return the exact receipt-owned durable marketplace path."""
    name = activation.get("marketplaceName")
    encoded_root = activation.get("bundleRoot")
    if not isinstance(name, str) or re.fullmatch(r"chaos-engine-[0-9a-f]{12}", name) is None:
        raise ValueError("ChaosEngine client activation receipt is invalid")
    if not isinstance(encoded_root, str):
        raise ValueError("ChaosEngine client activation receipt has no bundle root")
    root = Path(encoded_root)
    if not root.is_absolute() or root.name != name or root.parent.name != "client-marketplaces":
        raise ValueError("ChaosEngine client activation receipt bundle root is invalid")
    return root


def activation_plugins(project: Path, marketplace_name: str) -> dict[str, dict[str, object]]:
    plugins: dict[str, dict[str, object]] = {}
    for name in (PLUGIN_NAME, *COMPANION_PLUGIN_NAMES):
        manifest_path = project / f"plugins/{name}/.codex-plugin/plugin.json"
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ValueError(f"{name} plugin manifest is unavailable") from error
        version = manifest.get("version") if isinstance(manifest, dict) else None
        if (
            not isinstance(version, str)
            or re.fullmatch(r"\d+\.\d+\.\d+", version) is None
            or manifest.get("name") != name
        ):
            raise ValueError(f"{name} plugin manifest is invalid")
        plugins[name] = {
            "id": f"{name}@{marketplace_name}",
            "version": version,
            "source": project / f"plugins/{name}",
        }
    return plugins


def activation_plugins_from_root(root: Path, marketplace_name: str) -> dict[str, dict[str, object]]:
    plugins: dict[str, dict[str, object]] = {}
    source_root = root / "plugins"
    for name in (PLUGIN_NAME, *COMPANION_PLUGIN_NAMES):
        manifest_path = source_root / name / ".codex-plugin/plugin.json"
        if not manifest_path.is_file():
            continue
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ValueError(f"{name} plugin manifest is unavailable") from error
        version = manifest.get("version") if isinstance(manifest, dict) else None
        if (
            not isinstance(version, str)
            or re.fullmatch(r"\d+\.\d+\.\d+", version) is None
            or manifest.get("name") != name
        ):
            raise ValueError(f"{name} plugin manifest is invalid")
        plugins[name] = {
            "id": f"{name}@{marketplace_name}",
            "version": version,
            "source": root / f"plugins/{name}",
        }
    return plugins


def _index_codex_defaults() -> dict[str, str]:
    """Codex install policy per vendor plugin, from harness-index.json (#6177)."""
    from runtime.repo_layout import find_manifest

    path = find_manifest(Path(__file__).resolve(), "harness-index.json")
    try:
        entries = json.loads(path.read_text(encoding="utf-8")).get("entries", [])
    except (OSError, ValueError, AttributeError):
        entries = []
    defaults = {
        str(entry.get("name")): str(entry.get("codexDefault"))
        for entry in entries
        if isinstance(entry, dict) and entry.get("kind") == "vendor" and entry.get("codexDefault")
    }
    return {ICM_ARCHITECT_PLUGIN_NAME: "AVAILABLE", **defaults}


def codex_plugin_installation(name: str) -> str:
    """Advisory companions are AVAILABLE on Codex; core companions install by default."""
    return _index_codex_defaults().get(name, "INSTALLED_BY_DEFAULT")


def _canonical_plugin_source(value: object) -> object:
    """Plugin source with a collapsed ``.`` segment, for ownership compares."""
    if isinstance(value, str):
        return PurePosixPath(value).as_posix()
    if isinstance(value, dict):
        copied = dict(value)
        path = copied.get("path")
        if isinstance(path, str):
            copied["path"] = PurePosixPath(path).as_posix()
        return copied
    return value


def _owned_plugin_row(existing: dict, entry: dict) -> bool:
    """True when the catalog row is ours aside from a ``./`` source prefix."""
    left = dict(existing)
    right = dict(entry)
    if _canonical_plugin_source(left.get("source")) == _canonical_plugin_source(right.get("source")):
        left["source"] = right.get("source")
    return left == right


def _adopt_plugin_source(existing: dict | None, entry: dict) -> None:
    if isinstance(existing, dict) and _owned_plugin_row(existing, entry):
        existing["source"] = entry.get("source", existing.get("source"))


def local_plugin_path(name: str) -> str:
    """Claude and Codex marketplace source. Keep the ``./`` prefix.

    Codex lists no plugins when the path is ``plugins/<name>``, and
    ``plugin add`` then fails with plugin-not-found. Claude rejects a
    source string that does not start with ``./``. ``PurePosixPath``
    collapses that prefix, so do not use it here. The project
    ``.agents`` marketplace uses ``agents_plugin_path`` instead.
    """
    return f"./plugins/{name}"


def agents_plugin_path(name: str) -> str:
    """Project ``.agents`` marketplace source with no ``.`` path segment.

    Grok joins this path onto the repo and does not normalize ``./``,
    so ``<repo>/./plugins/<name>`` fails to open. Codex and Claude
    install from the activation bundle, which keeps ``local_plugin_path``.
    """
    return f"plugins/{name}"


def marketplace_documents(marketplace_name: str, version: str) -> dict[str, dict]:
    """Codex and Claude marketplace manifests generated from one plugin table."""
    table = (
        (PLUGIN_NAME, "Developer Tools", "Neutral project-local agent harness.", version),
        (CAVEMAN_PLUGIN_NAME, "Productivity", "Ultra-compressed communication mode.", CAVEMAN_PLUGIN_VERSION),
        (PONYTAIL_PLUGIN_NAME, "Productivity", "Laziest solution that actually works.", PONYTAIL_PLUGIN_VERSION),
        (ICM_ARCHITECT_PLUGIN_NAME, "Productivity",
         "ICM workspaces: folder structure as agent architecture.", ICM_ARCHITECT_PLUGIN_VERSION),
    )
    codex = {
        "name": marketplace_name,
        "interface": {"displayName": "ChaosEngine Project"},
        "plugins": [
            {
                "name": name,
                "source": {"source": "local", "path": local_plugin_path(name)},
                "policy": {"installation": codex_plugin_installation(name), "authentication": "ON_INSTALL"},
                "category": category,
            }
            for name, category, _description, _version in table
        ],
    }
    claude = {
        "name": marketplace_name,
        "owner": {"name": "ChaosEngine contributors"},
        "description": "Neutral project-local agent harness.",
        "plugins": [
            {"name": name, "source": local_plugin_path(name), "description": description, "version": plugin_version}
            for name, _category, description, plugin_version in table
        ],
    }
    return {
        ".agents/plugins/marketplace.json": codex,
        ".codex-plugin/marketplace.json": codex,
        ".claude-plugin/marketplace.json": claude,
    }


def prepare_activation_bundle(project: Path) -> tuple[Path, str, str, str]:
    """Publish one path-unique generated marketplace without tracked machine paths."""
    project = project.resolve()
    root, marketplace_name, plugin_id, version = activation_contract(project)
    plugins = activation_plugins(project, marketplace_name)
    for name, contract in plugins.items():
        source_plugin = contract["source"]
        if (
            not isinstance(source_plugin, Path)
            or not source_plugin.is_dir()
            or is_link_or_reparse(source_plugin)
        ):
            raise ValueError(f"{name} plugin source is unavailable")
    state_root = root.parent
    state_root.mkdir(parents=True, exist_ok=True)
    building = state_root / f".{root.name}.building-{secrets.token_hex(8)}"
    backup = state_root / f".{root.name}.backup-{secrets.token_hex(8)}"
    building.mkdir()
    try:
        for name, contract in plugins.items():
            shutil.copytree(contract["source"], building / f"plugins/{name}")
        # Codex joins ./plugins/<name> onto the manifest directory (os error 2 if missing).
        for manifest_dir in (building / ".codex-plugin", building / ".agents" / "plugins"):
            for name in plugins:
                destination = manifest_dir / "plugins" / name
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copytree(building / f"plugins/{name}", destination)
        for relative, document in marketplace_documents(marketplace_name, version).items():
            path = building / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        if root.exists() or is_link_or_reparse(root):
            if is_link_or_reparse(root) or not root.is_dir():
                raise ValueError("ChaosEngine activation marketplace collision")
            root.replace(backup)
        building.replace(root)
        if backup.exists():
            shutil.rmtree(backup)
    except BaseException:
        if building.exists():
            shutil.rmtree(building)
        if backup.exists() and not root.exists():
            backup.replace(root)
        raise
    return root, marketplace_name, plugin_id, version


def detected_plugin_status(
    project: Path,
    *,
    runner=subprocess.run,
    which=shutil.which,
) -> dict[str, dict[str, object]]:
    """Read back native plugin registration for every client installed on the host."""
    project = project.resolve()
    root, marketplace_name, plugin_id, version = activation_contract(project)
    plugins = activation_plugins(project, marketplace_name)
    timeout = client_probe_timeout()
    status: dict[str, dict[str, object]] = {}
    for client in ("codex", "claude"):
        executable = which(client)
        if executable is None:
            continue
        try:
            # Doctor calls this without activate; prune CE-owned stale marketplaces
            # first so marketplace list is not Blocked by missing manifests (#7559).
            remove_stale_marketplace_before_activation(
                client, executable, project, runner=runner
            )
            if client == "codex":
                marketplace_document = client_json(
                    executable, ["plugin", "marketplace", "list", "--json"], project, runner=runner, timeout=timeout
                )
                marketplaces = (
                    marketplace_document.get("marketplaces", [])
                    if isinstance(marketplace_document, dict)
                    else []
                )
                plugin_document = client_json(
                    executable,
                    ["plugin", "list", "--marketplace", marketplace_name, "--available", "--json"],
                    project,
                    runner=runner,
                    timeout=timeout,
                )
                records = plugin_document.get("installed", []) if isinstance(plugin_document, dict) else []
                marketplace_ok = any(
                    isinstance(item, dict)
                    and item.get("name") == marketplace_name
                    and same_path(item.get("root"), root)
                    for item in marketplaces
                )
                plugin_states = {}
                for name, contract in plugins.items():
                    present = any(
                        isinstance(item, dict)
                        and item.get("pluginId") == contract["id"]
                        and item.get("installed") is True
                        and item.get("enabled") is True
                        and isinstance(item.get("source"), dict)
                        and same_path(item["source"].get("path"), root / f"plugins/{name}")
                        for item in records
                    )
                    healthy = present and any(
                        isinstance(item, dict)
                        and item.get("pluginId") == contract["id"]
                        and item.get("version") == contract["version"]
                        for item in records
                    )
                    plugin_states[name] = "healthy" if healthy else ("stale" if present else "absent")
            else:
                marketplaces = client_json(
                    executable, ["plugin", "marketplace", "list", "--json"], project, runner=runner, timeout=timeout
                )
                # Use installed-only `claude plugin list --json` to avoid slow network-wide
                # marketplace fetches (#477-C).
                plugin_document = client_json(
                    executable, ["plugin", "list", "--json"], project, runner=runner, timeout=timeout
                )
                if isinstance(plugin_document, list):
                    records = plugin_document
                elif isinstance(plugin_document, dict):
                    records = plugin_document.get("installed", [])
                else:
                    records = []
                marketplace_ok = isinstance(marketplaces, list) and any(
                    isinstance(item, dict)
                    and item.get("name") == marketplace_name
                    and same_path(item.get("path"), root)
                    for item in marketplaces
                )
                plugin_states = {}
                for name, contract in plugins.items():
                    present = any(
                        isinstance(item, dict)
                        and item.get("id") == contract["id"]
                        and item.get("enabled") is True
                        and same_path(item.get("projectPath"), project)
                        for item in records
                    )
                    healthy = present and any(
                        isinstance(item, dict)
                        and item.get("id") == contract["id"]
                        and item.get("version") == contract["version"]
                        and same_path(item.get("projectPath"), project)
                        and cached_plugin_matches(item.get("installPath"), root / f"plugins/{name}")
                        for item in records
                    )
                    plugin_states[name] = "healthy" if healthy else ("stale" if present else "absent")
            plugin_ok = all(item == "healthy" for item in plugin_states.values())
            plugin_present = any(item != "absent" for item in plugin_states.values())
            status[client] = {
                "status": "healthy" if marketplace_ok and plugin_ok else "absent",
                "marketplace": "healthy" if marketplace_ok else "absent",
                "plugin": "healthy" if plugin_ok else ("stale" if plugin_present else "absent"),
                "plugins": plugin_states,
            }
        except subprocess.TimeoutExpired as exc:
            wait_s = getattr(exc, "timeout", timeout) or timeout
            status[client] = {
                "status": "unverified",
                "marketplace": "unverified",
                "plugin": "unverified",
                "plugins": {},
                "reason": f"{client} plugin list timed out after {wait_s}s",
                "hint": f"Set CHAOS_ENGINE_CLIENT_PROBE_TIMEOUT to a higher value or run `{client} plugin list --json` directly.",
            }
        except (subprocess.SubprocessError, OSError, RuntimeError, ValueError) as exc:
            detail = str(exc).strip() or f"{client} plugin probe failed"
            status[client] = {
                "status": "unverified",
                "marketplace": "unverified",
                "plugin": "unverified",
                "plugins": {},
                "reason": detail,
                "hint": f"Run `{client} plugin list --json` or `install.py repair --project . --component plugins`.",
            }
    return status


def publish_vendor_plugin(
    after: dict[str, bytes],
    *,
    name: str,
    vendor: str,
    repository: str,
    commit: str,
    version: str,
) -> None:
    try:
        from runtime.repo_layout import plugin_adapters_root, vendor_root as _vendor_root
    except ImportError:
        from repo_layout import plugin_adapters_root, vendor_root as _vendor_root
    repo = Path(__file__).resolve().parents[2] if Path(__file__).resolve().parents[1].name == "harness" else Path(__file__).resolve().parents[1]
    root = _vendor_root(repo) / vendor
    skip = {"PIN.json", "INVENTORY.md"}
    for path in root.rglob("*"):
        if not path.is_file() or path.name in skip:
            continue
        relative = path.relative_to(root).as_posix()
        after[f"plugins/{name}/{relative}"] = path.read_bytes()
    # #6198: a short adapter replaces the listed body; the pinned body stays in vendor/.
    adapter = plugin_adapters_root(repo) / vendor / "SKILL.md"
    if adapter.is_file():
        after[f"plugins/{name}/skills/{vendor}/SKILL.md"] = adapter.read_bytes()
    after[f"plugins/{name}/UPSTREAM.md"] = (
        f"# {name.capitalize()} provenance\n\n"
        f"Bundled from `{repository}` under the MIT license.\n\n"
        f"- Upstream commit: `{commit}`\n"
        f"- Skill version: `{version}`\n"
        "- Install is project-local. Companion hooks do not deny tools or hold completion.\n"
    ).encode()


def companion_managed_paths() -> tuple[str, ...]:
    paths: list[str] = []
    try:
        from runtime.repo_layout import vendor_root as _vendor_root
    except ImportError:
        from repo_layout import vendor_root as _vendor_root
    here = Path(__file__).resolve()
    repo = here.parents[2] if here.parents[1].name == "harness" else here.parents[1]
    for name, vendor in (
        (CAVEMAN_PLUGIN_NAME, "caveman"),
        (PONYTAIL_PLUGIN_NAME, "ponytail"),
        (ICM_ARCHITECT_PLUGIN_NAME, "icm-architect"),
    ):
        paths.extend(
            (
                f"plugins/{name}/.codex-plugin/plugin.json",
                f"plugins/{name}/.claude-plugin/plugin.json",
                f"plugins/{name}/UPSTREAM.md",
            )
        )
        root = _vendor_root(repo) / vendor
        for path in sorted(root.rglob("*")):
            if path.is_file() and path.name not in {"PIN.json", "INVENTORY.md"}:
                paths.append(f"plugins/{name}/{path.relative_to(root).as_posix()}")
    return tuple(paths)


def companion_plugin_images() -> dict[str, bytes]:
    """Build project-local Caveman/Ponytail plugin bytes from CE vendor pins."""
    after: dict[str, bytes] = {}
    caveman_manifest = {
        "name": CAVEMAN_PLUGIN_NAME,
        "version": CAVEMAN_PLUGIN_VERSION,
        "description": "Talk like caveman. Cut filler. Keep technical accuracy.",
        "author": {
            "name": "Julius Brussee",
            "url": "https://github.com/JuliusBrussee",
        },
        "homepage": "https://github.com/JuliusBrussee/caveman",
        "repository": "https://github.com/JuliusBrussee/caveman",
        "license": "MIT",
        "skills": "./skills/",
    }
    after["plugins/caveman/.codex-plugin/plugin.json"] = (
        json.dumps(caveman_manifest, indent=2, sort_keys=True) + "\n"
    ).encode()
    after["plugins/caveman/.claude-plugin/plugin.json"] = (
        json.dumps(
            {
                "name": CAVEMAN_PLUGIN_NAME,
                "version": CAVEMAN_PLUGIN_VERSION,
                "description": caveman_manifest["description"],
                "author": caveman_manifest["author"],
                "hooks": {},
            },
            indent=2,
            sort_keys=True,
        )
        + "\n"
    ).encode()
    publish_vendor_plugin(
        after,
        name=CAVEMAN_PLUGIN_NAME,
        vendor="caveman",
        repository="JuliusBrussee/caveman",
        commit=CAVEMAN_UPSTREAM_COMMIT,
        version=CAVEMAN_PLUGIN_VERSION,
    )
    ponytail_manifest = {
        "name": PONYTAIL_PLUGIN_NAME,
        "version": PONYTAIL_PLUGIN_VERSION,
        "description": "Forces the laziest solution that actually works.",
        "author": {
            "name": "DietrichGebert",
            "url": "https://github.com/DietrichGebert",
        },
        "homepage": "https://github.com/DietrichGebert/ponytail",
        "repository": "https://github.com/DietrichGebert/ponytail",
        "license": "MIT",
        "skills": "./skills/",
    }
    after["plugins/ponytail/.codex-plugin/plugin.json"] = (
        json.dumps(ponytail_manifest, indent=2, sort_keys=True) + "\n"
    ).encode()
    after["plugins/ponytail/.claude-plugin/plugin.json"] = (
        json.dumps(
            {
                "name": PONYTAIL_PLUGIN_NAME,
                "version": PONYTAIL_PLUGIN_VERSION,
                "description": ponytail_manifest["description"],
                "author": ponytail_manifest["author"],
                "hooks": {},
            },
            indent=2,
            sort_keys=True,
        )
        + "\n"
    ).encode()
    publish_vendor_plugin(
        after,
        name=PONYTAIL_PLUGIN_NAME,
        vendor="ponytail",
        repository="DietrichGebert/ponytail",
        commit=PONYTAIL_UPSTREAM_COMMIT,
        version=PONYTAIL_PLUGIN_VERSION,
    )

    icm_manifest = {
        "name": ICM_ARCHITECT_PLUGIN_NAME,
        "version": ICM_ARCHITECT_PLUGIN_VERSION,
        "description": (
            "Design or restructure processes, ideas, and folders into ICM "
            "workspaces (folder structure as agent architecture)."
        ),
        "author": {
            "name": "Jake Van Clief",
            "url": "https://github.com/RinDig",
        },
        "homepage": "https://github.com/RinDig/icm-architect",
        "repository": "https://github.com/RinDig/icm-architect",
        "license": "MIT",
        "skills": "./skills/",
    }
    after["plugins/icm-architect/.codex-plugin/plugin.json"] = (
        json.dumps(icm_manifest, indent=2, sort_keys=True) + "\n"
    ).encode()
    after["plugins/icm-architect/.claude-plugin/plugin.json"] = (
        json.dumps(
            {
                "name": ICM_ARCHITECT_PLUGIN_NAME,
                "version": ICM_ARCHITECT_PLUGIN_VERSION,
                "description": icm_manifest["description"],
                "author": icm_manifest["author"],
            },
            indent=2,
            sort_keys=True,
        )
        + "\n"
    ).encode()
    publish_vendor_plugin(
        after,
        name=ICM_ARCHITECT_PLUGIN_NAME,
        vendor="icm-architect",
        repository="RinDig/icm-architect",
        commit=ICM_ARCHITECT_UPSTREAM_COMMIT,
        version=ICM_ARCHITECT_PLUGIN_VERSION,
    )
    
    return after


def companion_required_files(name: str) -> tuple[str, ...]:
    if name == CAVEMAN_PLUGIN_NAME:
        return (
            "skills/caveman/SKILL.md",
            "LICENSE",
            "src/hooks/caveman-activate.js",
            "UPSTREAM.md",
        )
    if name == PONYTAIL_PLUGIN_NAME:
        return (
            "skills/ponytail/SKILL.md",
            "LICENSE",
            "hooks/ponytail-activate.js",
            "UPSTREAM.md",
        )
    if name == ICM_ARCHITECT_PLUGIN_NAME:
        return (
            "skills/icm-architect/SKILL.md",
            "LICENSE",
            "UPSTREAM.md",
        )
    raise ValueError(f"unknown companion plugin: {name}")


def companion_plugin_payload(name: str) -> dict[str, bytes]:
    """Build receipt-bound companion plugin bytes from CE vendor (official publish)."""
    after: dict[str, bytes] = {}
    if name == CAVEMAN_PLUGIN_NAME:
        caveman_manifest = {
            "name": CAVEMAN_PLUGIN_NAME,
            "version": CAVEMAN_PLUGIN_VERSION,
            "description": (
                "Ultra-compressed communication mode. Cut filler. Keep technical accuracy."
            ),
            "author": {
                "name": "Julius Brussee",
                "url": "https://github.com/JuliusBrussee",
            },
            "homepage": "https://github.com/JuliusBrussee/caveman",
            "repository": "https://github.com/JuliusBrussee/caveman",
            "license": "MIT",
            "skills": "./skills/",
        }
        after["plugins/caveman/.codex-plugin/plugin.json"] = (
            json.dumps(caveman_manifest, indent=2, sort_keys=True) + "\n"
        ).encode()
        after["plugins/caveman/.claude-plugin/plugin.json"] = (
            json.dumps(
                {
                    "name": CAVEMAN_PLUGIN_NAME,
                    "version": CAVEMAN_PLUGIN_VERSION,
                    "description": caveman_manifest["description"],
                    "author": caveman_manifest["author"],
                    "hooks": {},
                },
                indent=2,
                sort_keys=True,
            )
            + "\n"
        ).encode()
        publish_vendor_plugin(
            after,
            name=CAVEMAN_PLUGIN_NAME,
            vendor="caveman",
            repository="JuliusBrussee/caveman",
            commit=CAVEMAN_UPSTREAM_COMMIT,
            version=CAVEMAN_PLUGIN_VERSION,
        )
        return after
    if name == PONYTAIL_PLUGIN_NAME:
        ponytail_manifest = {
            "name": PONYTAIL_PLUGIN_NAME,
            "version": PONYTAIL_PLUGIN_VERSION,
            "description": "Forces the laziest solution that actually works.",
            "author": {
                "name": "DietrichGebert",
                "url": "https://github.com/DietrichGebert",
            },
            "homepage": "https://github.com/DietrichGebert/ponytail",
            "repository": "https://github.com/DietrichGebert/ponytail",
            "license": "MIT",
            "skills": "./skills/",
        }
        after["plugins/ponytail/.codex-plugin/plugin.json"] = (
            json.dumps(ponytail_manifest, indent=2, sort_keys=True) + "\n"
        ).encode()
        after["plugins/ponytail/.claude-plugin/plugin.json"] = (
            json.dumps(
                {
                    "name": PONYTAIL_PLUGIN_NAME,
                    "version": PONYTAIL_PLUGIN_VERSION,
                    "description": ponytail_manifest["description"],
                    "author": ponytail_manifest["author"],
                    "hooks": {},
                },
                indent=2,
                sort_keys=True,
            )
            + "\n"
        ).encode()
        publish_vendor_plugin(
            after,
            name=PONYTAIL_PLUGIN_NAME,
            vendor="ponytail",
            repository="DietrichGebert/ponytail",
            commit=PONYTAIL_UPSTREAM_COMMIT,
            version=PONYTAIL_PLUGIN_VERSION,
        )
        return after
    if name == ICM_ARCHITECT_PLUGIN_NAME:
        icm_manifest = {
            "name": ICM_ARCHITECT_PLUGIN_NAME,
            "version": ICM_ARCHITECT_PLUGIN_VERSION,
            "description": (
                "Design or restructure processes, ideas, and folders into ICM "
                "workspaces (folder structure as agent architecture)."
            ),
            "author": {
                "name": "Jake Van Clief",
                "url": "https://github.com/RinDig",
            },
            "homepage": "https://github.com/RinDig/icm-architect",
            "repository": "https://github.com/RinDig/icm-architect",
            "license": "MIT",
            "skills": "./skills/",
        }
        after["plugins/icm-architect/.codex-plugin/plugin.json"] = (
            json.dumps(icm_manifest, indent=2, sort_keys=True) + "\n"
        ).encode()
        after["plugins/icm-architect/.claude-plugin/plugin.json"] = (
            json.dumps(
                {
                    "name": ICM_ARCHITECT_PLUGIN_NAME,
                    "version": ICM_ARCHITECT_PLUGIN_VERSION,
                    "description": icm_manifest["description"],
                    "author": icm_manifest["author"],
                },
                indent=2,
                sort_keys=True,
            )
            + "\n"
        ).encode()
        publish_vendor_plugin(
            after,
            name=ICM_ARCHITECT_PLUGIN_NAME,
            vendor="icm-architect",
            repository="RinDig/icm-architect",
            commit=ICM_ARCHITECT_UPSTREAM_COMMIT,
            version=ICM_ARCHITECT_PLUGIN_VERSION,
        )
        return after
    raise ValueError(f"unknown companion plugin: {name}")


def rematerialize_companions(
    project: Path,
    *,
    names: tuple[str, ...] | None = None,
) -> dict[str, object]:
    """Rematerialize enabled companions from CE vendor (official publish path, #5811)."""
    project = Path(project).resolve()
    selected = tuple(names) if names is not None else COMPANION_PLUGIN_NAMES
    written: list[str] = []
    for name in selected:
        if name not in COMPANION_PLUGIN_NAMES:
            raise ValueError(f"unknown companion plugin: {name}")
        payload = companion_plugin_payload(name)
        for relative, body in sorted(payload.items()):
            path = project / relative
            if path.exists() and path.is_symlink():
                raise ValueError(f"companion path is a symlink: {relative}")
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.is_file() and path.read_bytes() == body:
                continue
            path.write_bytes(body)
            written.append(relative)
    present = [
        (project / f"plugins/{name}/skills/{name}/SKILL.md").is_file() for name in selected
    ]
    # "healthy" matches #5806/#5810 doctor contract; "healed" alias for #5811 callers.
    ok = all(present)
    return {
        "status": "healthy" if ok else "failed",
        "written": written,
        "names": list(selected),
        "officialCommand": (
            "CE vendor rematerialize via hosts.rematerialize_companions "
            "(chaos-engine/vendor/{caveman,ponytail,icm-architect} → plugins/)"
        ),
    }


def cached_plugin_matches(installed_path: object, source: Path) -> bool:
    if not isinstance(installed_path, str):
        return False
    installed = Path(installed_path)
    required = (
        (
            "hooks/guard.py",
            "hooks/kernel.py",
            "hooks/launch.js",
            "hooks/launch.py",
            "hooks/lifecycle.py",
            "hooks/entry_gate.py",
            "hooks/hook_dedupe.py",
            "hooks/matchers.json",
            "hooks/reflection.py",
            "hooks/session_scratch.py",
            "skills/chaos-engine/SKILL.md",
        )
        if source.name == PLUGIN_NAME
        else companion_required_files(source.name)
    )
    for relative in required:
        cached = installed / relative
        expected = source / relative
        try:
            if not cached.is_file() or cached.read_bytes() != expected.read_bytes():
                return False
        except OSError:
            return False
    return True


def activation_commands(root: Path, plugin_id: str) -> dict[str, dict[str, list[str]]]:
    return {
        "codex": {
            "marketplace": ["plugin", "marketplace", "add", str(root), "--json"],
            "install": ["plugin", "add", plugin_id, "--json"],
            "remove": ["plugin", "remove", plugin_id, "--json"],
            "removeMarketplace": ["plugin", "marketplace", "remove", plugin_id.split("@", 1)[1]],
        },
        "claude": {
            "marketplace": ["plugin", "marketplace", "add", "--scope", "local", str(root)],
            "install": ["plugin", "install", plugin_id, "--scope", "local"],
            "remove": ["plugin", "uninstall", plugin_id, "--scope", "local"],
            "removeMarketplace": [
                "plugin", "marketplace", "remove", plugin_id.split("@", 1)[1], "--scope", "local"
            ],
        },
    }


def record_client_activation(project: Path, activation: dict[str, object]) -> None:
    receipt_path = project / RECEIPT_NAME
    if read_file(project, receipt_path) is None:
        return
    receipt, raw = read_receipt(project)
    if receipt.get("phase") != "installed":
        raise ValueError("ChaosEngine host activation requires an installed receipt")
    receipt["clientActivation"] = {
        "marketplaceName": activation["marketplaceName"],
        "bundleRoot": activation["bundleRoot"],
        "ownedClients": activation["ownedClients"],
        "pluginVersion": activation["pluginVersion"],
        "claudeLocalBefore": activation["claudeLocalBefore"],
    }
    write_receipt(project, receipt, raw)


def restore_claude_local_before(project: Path, activation: dict[str, object]) -> None:
    encoded = activation.get("claudeLocalBefore")
    if encoded is not None and not isinstance(encoded, str):
        raise ValueError("ChaosEngine client activation receipt is invalid")
    before = base64.b64decode(encoded, validate=True) if isinstance(encoded, str) else None
    path = project / ".claude/settings.local.json"
    current = read_file(project, path)
    if before is None:
        if current is not None:
            atomic_remove(project, path, current)
    elif current != before:
        atomic_write(project, path, before, current)


def remove_client_activation(
    project: Path,
    clients: list[str],
    *,
    runner=subprocess.run,
    which=shutil.which,
) -> None:
    root, marketplace_name, _, _ = activation_contract(project)
    plugins = activation_plugins(project, marketplace_name)
    for client in reversed(clients):
        executable = which(client)
        if executable is None:
            continue
        selected = lambda name, chosen=client, path=executable: path if name == chosen else None
        current = detected_plugin_status(project, runner=runner, which=selected).get(client, {})
        plugin_states = current.get("plugins", {})
        for name in reversed(tuple(plugins)):
            if isinstance(plugin_states, dict) and plugin_states.get(name) in {"healthy", "stale"}:
                commands = activation_commands(root, str(plugins[name]["id"]))
                client_command(executable, commands[client]["remove"], project, runner=runner)
        current = detected_plugin_status(project, runner=runner, which=selected).get(client, {})
        if current.get("marketplace") == "healthy":
            commands = activation_commands(root, str(plugins[PLUGIN_NAME]["id"]))
            client_command(executable, commands[client]["removeMarketplace"], project, runner=runner)


def restore_client_activation(
    project: Path,
    activation: dict[str, object] | None,
    *,
    runner=subprocess.run,
    which=shutil.which,
) -> None:
    if activation is None:
        return
    clients = activation.get("ownedClients")
    if not isinstance(clients, list) or not all(item in {"codex", "claude"} for item in clients):
        raise ValueError("ChaosEngine client activation receipt is invalid")
    root, marketplace_name, _, _ = activation_contract(project)
    plugins = activation_plugins_from_root(root, marketplace_name)
    if PLUGIN_NAME not in plugins:
        raise ValueError(f"{PLUGIN_NAME} plugin manifest is unavailable")
    for client in clients:
        executable = which(client)
        if executable is None:
            continue
        commands = activation_commands(root, str(plugins[PLUGIN_NAME]["id"]))
        client_command(executable, commands[client]["marketplace"], project, runner=runner)
        for contract in plugins.values():
            plugin_commands = activation_commands(root, str(contract["id"]))
            client_command(executable, plugin_commands[client]["install"], project, runner=runner)


