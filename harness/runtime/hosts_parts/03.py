from __future__ import annotations
def _upgrade_manifest_mod():
    try:
        import runtime.upgrade_manifest as mod
        return mod
    except ImportError:
        return _ce_load_module(
            "runtime.upgrade_manifest",
            Path(__file__).resolve().parent / "upgrade_manifest.py",
            cache=True,
        )


_healed_merges: list[str] = []


def consume_healed_merges() -> list[str]:
    items = list(_healed_merges)
    _healed_merges.clear()
    return items


def merge_instruction(
    before: bytes | None,
    instruction: str,
    *,
    relative: str,
    placement: str | None = None,
    keep_edits: bool = True,
    recorded_fragment: str | None = None,
) -> bytes:
    """Merge one marker-owned instruction file, healing duplicate CE blocks and preserving edits."""
    original = b"" if before is None else before
    try:
        existing = before.decode("utf-8") if before is not None else ""
    except UnicodeDecodeError:
        _note_merge_handoff(relative, "file is not valid UTF-8", instruction)
        return original
    where = _instruction_placement(placement)
    start_count = existing.count(START)
    end_count = existing.count(END)
    if start_count == end_count == 0:
        if where == "bottom":
            separator = "\n" if existing and not existing.endswith("\n") else ""
            return (existing + separator + instruction).encode()
        return _insert_instruction_top(existing, instruction).encode()
    if start_count > 1 and start_count == end_count:
        um = _upgrade_manifest_mod()
        res = um.merge_marker_block_idempotent(
            original,
            instruction,
            start_marker=START,
            end_marker=END,
            recorded_fragment=recorded_fragment,
            placement=where,
            keep_edits=keep_edits,
        )
        if res.status == "healed":
            _healed_merges.append(f"{relative} (removed {res.healed_duplicates} duplicate block(s))")
            return res.content
        if res.status == "handoff":
            _note_merge_handoff(relative, res.handoff_reason or "marker collision", instruction)
        return res.content
    if start_count != 1 or end_count != 1:
        _note_merge_handoff(
            relative,
            "marker count is not a single matching start and end",
            instruction,
        )
        return original
    bounds = _owned_span_end(existing, instruction)
    if bounds is None:
        _note_merge_handoff(
            relative,
            "markers exist but the interior is not the current owned block",
            instruction,
        )
        return original
    begin, span_end = bounds
    if recorded_fragment is not None and keep_edits:
        current_block = existing[begin:span_end].replace("\r\n", "\n").strip()
        if current_block != recorded_fragment.replace("\r\n", "\n").strip() and current_block != instruction.replace("\r\n", "\n").strip():
            return original
    if where == "bottom":
        block = _render_instruction_block(existing, instruction)
        out = (existing[:begin] + block + existing[span_end:]).encode()
        return original if out == original else out
    remainder = existing[:begin] + existing[span_end:]
    out = _insert_instruction_top(remainder, instruction).encode()
    return original if out == original else out


def instruction_content(before: bytes | None, instruction: str) -> bytes:
    return merge_instruction(before, instruction, relative="instruction")


AGENTS_IMPORT = "@AGENTS.md"
IMPORT_POINTER_FILES = ("CLAUDE.md", "GEMINI.md")
_AGENTS_INCLUDE = re.compile(r"^@\[[^\]]*\]\(\.?/?AGENTS\.md\)$")


def _agents_include_line(line: str) -> bool:
    """True for @AGENTS.md and the Gemini labeled include of the same file."""
    stripped = line.strip()
    if stripped in {AGENTS_IMPORT, "@./AGENTS.md"}:
        return True
    return _AGENTS_INCLUDE.fullmatch(stripped) is not None


def claude_pointer_bytes() -> bytes:
    """#6178: CLAUDE.md (and GEMINI.md) only import AGENTS.md; one pointer, one router load."""
    return f"{AGENTS_IMPORT}\n".encode()


def import_pointer_instruction(before: bytes | None, *, relative: str) -> bytes:
    """Rewrite a host file to import AGENTS.md, keeping any user text outside the owned block."""
    if before is None:
        return claude_pointer_bytes()
    try:
        existing = before.decode("utf-8").replace("\r\n", "\n")
    except UnicodeDecodeError:
        _note_merge_handoff(relative, "file is not valid UTF-8", AGENTS_IMPORT)
        return before
    starts, ends = existing.count(START), existing.count(END)
    if (starts, ends) not in {(0, 0), (1, 1)}:
        _note_merge_handoff(relative, "marker count is not a single matching start and end", AGENTS_IMPORT)
        return before
    if starts:
        begin = existing.index(START)
        finish = existing.index(END, begin) + len(END)
        if finish < begin or not _is_current_or_recognized_legacy_owned_span(
            existing[begin:finish], START, END, instruction_block()
        ):
            _note_merge_handoff(relative, "markers exist but the interior is not the current owned block", AGENTS_IMPORT)
            return before
        existing = existing[:begin] + existing[finish:].lstrip("\n")
    rest = [line for line in existing.split("\n") if not _agents_include_line(line)]
    body = "\n".join(rest).strip("\n")
    return (f"{AGENTS_IMPORT}\n" + (f"\n{body}\n" if body else "")).encode()


def user_owned_agents_text(text: str) -> str:
    """Project text outside the owned marker. The marker is not project policy."""
    if text.count(START) == 1 and text.count(END) == 1:
        begin = text.index(START)
        finish = text.index(END, begin) + len(END)
        text = text[:begin] + text[finish:]
    lines = [
        line
        for line in text.replace("\r\n", "\n").split("\n")
        if not _agents_include_line(line)
    ]
    return "\n".join(lines).strip()


def load_project_agents(root: Path, edited: Path | None = None) -> str:
    """Hookless load of user-owned AGENTS.md text. Does not write.

    Root text comes first. The closest AGENTS.md to the edited path comes
    last and wins where they conflict. A missing file yields an empty string.
    Nested files stay user-owned; this function does not rewrite them.
    Iron laws, ethics, and person-only rules still outrank the returned text.
    """
    root = Path(root).resolve()
    ordered = _agents_directories(root, edited)
    parts: list[str] = []
    for directory in ordered:
        candidate = directory / "AGENTS.md"
        if not candidate.is_file():
            continue
        try:
            text = user_owned_agents_text(candidate.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError):
            continue
        if text:
            parts.append(text)
    return "\n\n".join(parts)


def _agents_directories(root: Path, edited: Path | None) -> list[Path]:
    """Directories from the repo root down to the edited file's directory."""
    if edited is None:
        return [root]
    current = Path(edited).resolve()
    if current.is_file() or not current.exists():
        current = current.parent
    chain: list[Path] = []
    while True:
        try:
            current.relative_to(root)
        except ValueError:
            break
        chain.append(current)
        if current == root or current.parent == current:
            break
        current = current.parent
    ordered = list(reversed(chain))
    if not ordered or ordered[0] != root:
        return [root, *ordered]
    return ordered


def _handoff_doctor_command() -> str:
    command = "py -3" if os.name == "nt" else "python3"
    return f"{command} .chaos-engine/install.py doctor --project ."


def write_merge_handoff(project: Path, doctor_command: str) -> Path | None:
    """Overwrite the handoff markdown, or remove a stale one after a clean merge."""
    target = project / MERGE_HANDOFF_RELATIVE
    items = consume_merge_handoffs()
    if not items:
        if target.exists() and target.is_file() and not is_link_or_reparse(target):
            target.unlink()
        return None
    lines = [
        "# Merge handoff",
        "",
        "The portable core is installed. These files were left byte-identical",
        "because deterministic merge was impossible.",
        "",
    ]
    for item in items:
        lines.extend(
            [
                f"## {item['path']}",
                "",
                f"Reason: {item['reason']}",
                "",
                "Desired owned block:",
                "",
                "```",
                item["desired"].rstrip("\n"),
                "```",
                "",
            ]
        )
    lines.extend(["Doctor:", "", f"`{doctor_command}`", ""])
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = ("\n".join(lines)).encode("utf-8")
    target.write_bytes(payload)
    return target


def merge_handoff_prompt(doctor_command: str) -> str:
    return (
        "Merge ChaosEngine host configuration using "
        ".chaos-engine-state/merge-handoff.md. Follow "
        "chaos-engine/references/installer-program.md deterministic merge. "
        "Preserve every foreign handler and MCP server. Apply only the listed "
        f"owned blocks. Then run {doctor_command} and follow each fix-next."
    )


def legacy_owned_python_server(name: str, platform_name: str) -> dict[str, object]:
    command, prefix = interpreter(platform_name)
    args = {
        "chaosengine-memory": [*prefix, ".chaos-engine/tool.py", "memory-mcp"],
        "chaosengine-mempalace": [
            *prefix,
            ".chaos-engine/tool.py",
            "mempalace-mcp",
            "--palace",
            ".chaos-engine-state/mempalace",
            "--backend",
            "sqlite_exact",
        ],
    }[name]
    server: dict[str, object] = {"command": command, "args": args, "cwd": "."}
    if name == "chaosengine-mempalace":
        server["env"] = dict(MEMPALACE_MCP_ENV)
    return server


def _replaceable_chrome_devtools_mcp(existing: object) -> bool:
    """Prior unpinned / missing telemetry flags are replaceable by the pinned shape."""
    if not isinstance(existing, dict) or existing.get("command") != "npx":
        return False
    args = existing.get("args")
    if not isinstance(args, list):
        return False
    return "chrome-devtools-mcp" in " ".join(str(item) for item in args)


def replaceable_owned_server(name: str, existing: object, desired: dict[str, object]) -> bool:
    if existing == desired:
        return True
    if name == "context7":
        return existing in (
            {"command": "npx", "args": ["-y", "@upstash/context7-mcp"]},
            {"command": "npx", "args": ["-y", "@upstash/context7-mcp@latest"]},
        )
    if name == "chrome-devtools-mcp":
        return _replaceable_chrome_devtools_mcp(existing)
    if name == "maven-tools-mcp":
        if exact_legacy_native_maven_server(existing):
            return True
        portable = portable_python_server(
            [".chaos-engine/tool.py", "maven-tools-mcp"]
        )
        if existing == portable or existing == desired:
            return True
        # Prior absolute java/jar shapes are replaceable by the portable launcher.
        if isinstance(existing, dict):
            command = str(existing.get("command") or "")
            args = existing.get("args")
            if isinstance(args, list) and any(
                isinstance(item, str) and item.casefold().endswith(".jar") for item in args
            ):
                return True
            if Path(command).name.casefold() in {"java", "java.exe"}:
                return True
        return False
    if name not in {"chaosengine-memory", "chaosengine-mempalace"}:
        return False
    if name == "chaosengine-memory":
        argument_sets = [[".chaos-engine/tool.py", "memory-mcp"]]
    else:
        # No storage flags, plus the older generated shape that named the palace.
        argument_sets = [
            [".chaos-engine/tool.py", "mempalace-mcp"],
            [
                ".chaos-engine/tool.py",
                "mempalace-mcp",
                "--palace",
                ".chaos-engine-state/mempalace",
                "--backend",
                "sqlite_exact",
            ],
        ]
    owned = []
    for arguments in argument_sets:
        for host_platform in ("posix", "nt"):
            portable = portable_python_server(arguments, platform_name=host_platform)
            if name == "chaosengine-mempalace":
                portable["env"] = dict(MEMPALACE_MCP_ENV)
            owned.append(portable)
    return existing in (
        *owned,
        legacy_owned_python_server(name, "nt"),
        legacy_owned_python_server(name, "posix"),
    )


def exact_legacy_alias(name: str, server: object) -> bool:
    """Recognize only complete historical alias dictionaries.

    The aliases are reserved names but can also be user-owned.  Match the exact
    serialized historical shapes, rather than executable basenames, so an
    absolute custom command or any host-specific setting remains untouched.
    """
    if name == "sha" + "ft-memory":
        direct = tuple(
            {"command": command, "args": []}
            for command in ("memory-mcp", "memory-mcp.exe")
        )
        npx = tuple(
            {
                "command": command,
                "args": ["--yes", "--package", f"@aictx/memory@{version}", "--", "memory-mcp"],
                "cwd": ".",
            }
            for command in ("npx", "npx.cmd", "npx.exe")
            for version in ("0.1.55", "0.2.1")
        )
        return server in (*direct, *npx)
    if name == "mempalace":
        direct_arguments = (
            [],
            ["--palace", ".chaos-engine-state/mempalace"],
            ["--palace", ".chaos-engine-state/mempalace", "--backend", "sqlite_exact"],
        )
        direct = tuple(
            {"command": command, "args": arguments, "cwd": "."}
            for command in ("mempalace-mcp", "mempalace-mcp.exe")
            for arguments in direct_arguments
        )
        wrapped = tuple(
            {
                "command": command,
                "args": [".chaos-engine/tool.py", "mempalace-mcp", *arguments],
                "cwd": ".",
            }
            for command in ("python", "python3", "python.exe", "py", "py.exe")
            for arguments in direct_arguments
        )
        frozen_portable = {
            "command": "python3",
            "args": [
                ".chaos-engine/tool.py", "mempalace-mcp", "--palace",
                ".chaos-engine-state/mempalace", "--backend", "sqlite_exact",
            ],
            "commandWindows": "py",
            "argsWindows": [
                "-3", ".chaos-engine/tool.py", "mempalace-mcp", "--palace",
                ".chaos-engine-state/mempalace", "--backend", "sqlite_exact",
            ],
            "cwd": ".",
            "env": dict(MEMPALACE_MCP_ENV),
        }
        return server in (*direct, *wrapped, frozen_portable)
    return False


def legacy_codex_python_block(platform_name: str) -> str:
    command, prefix = interpreter(platform_name)
    prefix_text = '"-3", ' if prefix else ""
    return (
        "# CHAOSENGINE:START\n"
        f'[mcp_servers."chaosengine-memory"]\ncommand = "{command}"\n'
        f'args = [{prefix_text}".chaos-engine/tool.py", "memory-mcp"]\ncwd = ".."\n\n'
        f'[mcp_servers."chaosengine-mempalace"]\ncommand = "{command}"\n'
        f'args = [{prefix_text}".chaos-engine/tool.py", "mempalace-mcp", "--palace", '
        '".chaos-engine-state/mempalace", "--backend", "sqlite_exact"]\ncwd = ".."\n'
        f"{MEMPALACE_MCP_ENV_TOML}# CHAOSENGINE:END\n"
    )


def legacy_portable_codex_block() -> str:
    """Return the exact historical cross-platform owned wrapper block."""
    memory_args = '".chaos-engine/tool.py", "memory-mcp"'
    mempalace_args = (
        '".chaos-engine/tool.py", "mempalace-mcp", "--palace", '
        '".chaos-engine-state/mempalace", "--backend", "sqlite_exact"'
    )
    return (
        "# CHAOSENGINE:START\n"
        '[mcp_servers."chaosengine-memory"]\ncommand = "python3"\n'
        f"args = [{memory_args}]\ncommandWindows = \"py\"\n"
        f'argsWindows = ["-3", {memory_args}]\ncwd = "."\n\n'
        '[mcp_servers."chaosengine-mempalace"]\ncommand = "python3"\n'
        f"args = [{mempalace_args}]\ncommandWindows = \"py\"\n"
        f'argsWindows = ["-3", {mempalace_args}]\ncwd = "."\n'
        f"{MEMPALACE_MCP_ENV_TOML}# CHAOSENGINE:END\n"
    )


def remove_exact_legacy_codex_mempalace(existing: str) -> str:
    """Remove only the prior owned wrapper alias, preserving foreign TOML."""
    arguments = (
        '[".chaos-engine/tool.py", "mempalace-mcp", "--palace", '
        '".chaos-engine-state/mempalace", "--backend", "sqlite_exact"]'
    )
    windows_arguments = (
        '["-3", ".chaos-engine/tool.py", "mempalace-mcp", "--palace", '
        '".chaos-engine-state/mempalace", "--backend", "sqlite_exact"]'
    )
    for header in ('[mcp_servers.mempalace]', '[mcp_servers."mempalace"]'):
        for environment in (
            'env = { MEMPALACE_EMBEDDING_MODEL = "minilm", MEMPALACE_BACKEND = "sqlite_exact" }\n',
            'env = { MEMPALACE_BACKEND = "sqlite_exact", MEMPALACE_EMBEDDING_MODEL = "minilm" }\n',
        ):
            block = (
                f'{header}\ncommand = "python3"\nargs = {arguments}\n'
                f'commandWindows = "py"\nargsWindows = {windows_arguments}\n'
                f'cwd = "."\n{environment}required = false\n'
            )
            for candidate in (block, block.replace("\n", "\r\n")):
                existing = existing.replace(candidate, "")
    return existing


def remove_exact_legacy_codex_store_aliases(existing: str) -> str:
    """Remove only historical project aliases; preserve every other TOML byte."""
    legacy_memory = "sha" + "ft-memory"
    for header in (f"[mcp_servers.{legacy_memory}]", f'[mcp_servers."{legacy_memory}"]'):
        for version in ("0.1.55", "0.2.1"):
            memory_args = f'["--yes", "--package", "@aictx/memory@{version}", "--", "memory-mcp"]'
            block = f'{header}\ncommand = "npx"\nargs = {memory_args}\ncwd = "."\n'
            for candidate in (block, block.replace("\n", "\r\n")):
                existing = existing.replace(candidate, "")
        for cwd in (".", ".."):
            configured_block = (
                f'{header}\ncommand = "npx"\n'
                'args = ["--yes", "--package", "@aictx/memory@0.2.1", "--", "memory-mcp"]\n'
                f'cwd = "{cwd}"\nenabled_tools = ["load_memory", "search_memory", "inspect_memory", "remember_memory"]\n'
                'default_tools_approval_mode = "auto"\nstartup_timeout_sec = 30\ntool_timeout_sec = 60\n'
                'required = false\n\n'
                f'[{header[1:-1]}.tools.remember_memory]\napproval_mode = "prompt"\n'
            )
            for candidate in (configured_block, configured_block.replace("\n", "\r\n")):
                existing = existing.replace(candidate, "")
    for header in ('[mcp_servers.mempalace]', '[mcp_servers."mempalace"]'):
        block = f'{header}\ncommand = "mempalace-mcp"\nargs = []\ncwd = "."\n'
        for candidate in (block, block.replace("\n", "\r\n")):
            existing = existing.replace(candidate, "")
    return remove_exact_legacy_codex_mempalace(existing)


def managed_codex_block(content: str) -> str | None:
    start = content.find("# CHAOSENGINE:START")
    end = content.find("# CHAOSENGINE:END")
    if start < 0 and end < 0:
        return None
    if start < 0 or end < start or content.find("# CHAOSENGINE:START", start + 1) >= 0 or content.find("# CHAOSENGINE:END", end + 1) >= 0:
        raise ValueError("ChaosEngine Codex configuration collision")
    finish = end + len("# CHAOSENGINE:END")
    if content[finish:finish + 2] == "\r\n":
        finish += 2
    elif content[finish:finish + 1] == "\n":
        finish += 1
    return content[start:finish]


_CODEX_ABSOLUTE_COMMAND = re.compile(
    r'(command(?:Windows)?) = "((?:[A-Za-z]:[\\/]|/|\\\\)[^"\n]*)"'
)
_CODEX_MANAGED_WINDOWS_ARGS = re.compile(
    r'argsWindows = \[(?!("-3", ))'
)
_CODEX_MANAGED_INTERPRETER_NAMES = frozenset(
    {"python", "python3", "python.exe", "python3.exe"}
)


def _codex_absolute_command_paths(block: str) -> frozenset[str]:
    return frozenset(match.group(2) for match in _CODEX_ABSOLUTE_COMMAND.finditer(block))


def _is_known_managed_codex_interpreter(path: str, known_absolutes: frozenset[str]) -> bool:
    if path in known_absolutes:
        return True
    normalized = path.replace("\\", "/")
    if normalized in known_absolutes:
        return True
    base = normalized.rsplit("/", 1)[-1].casefold()
    if base not in _CODEX_MANAGED_INTERPRETER_NAMES:
        return False
    lower = normalized.casefold()
    return "uv-tools/mempalace" in lower or "chaos-engine-runtime" in lower


def normalize_codex_interpreter_spelling(
    block: str, *, known_absolutes: frozenset[str] = frozenset()
) -> str:
    """Map known absolute managed interpreters to python3/py -3 spelling for equivalence."""
    normalized = block.replace("\r\n", "\n")
    rewritten_windows = False
    for match in list(_CODEX_ABSOLUTE_COMMAND.finditer(normalized)):
        key, path = match.group(1), match.group(2)
        if not _is_known_managed_codex_interpreter(path, known_absolutes):
            continue
        text = match.group(0)
        if key == "commandWindows":
            normalized = normalized.replace(text, 'commandWindows = "py"', 1)
            rewritten_windows = True
        else:
            normalized = normalized.replace(text, 'command = "python3"', 1)
    # Managed absolute Windows args omit the py -3 prefix; restore it for compare.
    if rewritten_windows or known_absolutes:
        def restore_windows_prefix(match: re.Match[str]) -> str:
            return 'argsWindows = ["-3", '

        normalized = _CODEX_MANAGED_WINDOWS_ARGS.sub(restore_windows_prefix, normalized)
    return normalized


def strip_known_codex_ownership(
    current: bytes, before: bytes | None, after: bytes | None
) -> bytes:
    """Invert an exact managed block while retaining foreign TOML content."""
    try:
        existing = current.decode("utf-8")
        recorded = after.decode("utf-8") if after is not None else ""
    except UnicodeDecodeError as error:
        raise ValueError("invalid Codex configuration") from error
    existing = remove_known_codex_orphans(
        remove_exact_legacy_codex_store_aliases(existing)
    )
    block = managed_codex_block(existing)
    if block is None:
        return existing.encode()
    before_block = managed_codex_block(
        before.decode("utf-8") if before is not None else ""
    )
    recorded_block = managed_codex_block(recorded)
    legacy = (
        *(legacy_codex_python_block(platform) for platform in ("nt", "posix")),
        legacy_portable_codex_block(),
    )
    known_absolutes = frozenset().union(
        *(
            _codex_absolute_command_paths(item)
            for item in (before_block, recorded_block)
            if item is not None
        )
    )
    normalized = normalize_codex_interpreter_spelling(
        block, known_absolutes=known_absolutes
    )
    accepted = {
        normalize_codex_interpreter_spelling(item, known_absolutes=known_absolutes)
        for item in (*legacy, before_block, recorded_block)
        if item is not None
    }
    if normalized not in accepted:
        raise ValueError("ChaosEngine Codex configuration collision")
    return existing.replace(block, "", 1).encode()


_GEMINI_MCP_OMITTED = frozenset({"commandWindows", "argsWindows"})


def _gemini_mcp_server(server: dict[str, object]) -> dict[str, object]:
    """Gemini CLI rejects Windows launcher keys on mcpServers entries."""
    return {key: value for key, value in server.items() if key not in _GEMINI_MCP_OMITTED}


def json_content(
    before: bytes | None, maven_runtime: tuple[Path, Path] | None = None,
    managed_python: Path | None = None,
    account_commands: dict[str, str] | None = None,
    maven_docker: tuple[str, str] | None = None,
    relative: str = ".mcp.json",
    with_mcp: bool | None = None,
    project: Path | None = None,
) -> bytes:
    original = b"" if before is None else before
    if with_mcp is None:
        with_mcp = mcp_opt_in(None)
    if engine_source_checkout(project):
        maven_runtime = None
        maven_docker = None
    desired = owned_servers(
        maven_runtime=maven_runtime, managed_python=managed_python,
        account_commands=account_commands,
        maven_docker=maven_docker,
        with_mcp=with_mcp,
        project=project,
    )
    # Never publish GitHub MCP or the consumer product MCP into CE overlay (#5943).
    _ce_forbidden_mcp = {
        "github",
        "github-gh",
        "github_gh",
        "sha" + "ft-mcp",
        "sha" + "ft_mcp",
    }
    desired = {
        name: server
        for name, server in desired.items()
        if str(name).strip().casefold() not in _ce_forbidden_mcp
    }
    if relative == ".gemini/settings.json":
        desired = {
            name: _gemini_mcp_server(server) if isinstance(server, dict) else server
            for name, server in desired.items()
        }
    snippet = json.dumps({"mcpServers": desired}, indent=2, sort_keys=True) + "\n"
    try:
        value = json.loads(before.decode("utf-8")) if before is not None else {}
    except (UnicodeDecodeError, json.JSONDecodeError):
        _note_merge_handoff(relative, "file is not valid UTF-8 or does not parse", snippet)
        return original
    if not isinstance(value, dict):
        _note_merge_handoff(relative, "file is not valid UTF-8 or does not parse", snippet)
        return original
    servers = value.setdefault("mcpServers", {})
    if not isinstance(servers, dict):
        _note_merge_handoff(relative, "file is not valid UTF-8 or does not parse", snippet)
        return original
    if servers.get("maven-tools-mcp") == LEGACY_MAVEN_TOOLS_SERVER:
        del servers["maven-tools-mcp"]
    for legacy_name in ("sha" + "ft-memory", "mempalace"):
        if legacy_name in servers and exact_legacy_alias(
            legacy_name, servers[legacy_name]
        ):
            del servers[legacy_name]
    if not with_mcp:
        _drop_opted_out_servers(servers, managed_python, account_commands, project)
    for name, server in desired.items():
        if str(name).strip().casefold() in _ce_forbidden_mcp:
            continue
        if name in servers and not replaceable_owned_server(name, servers[name], server):
            _note_merge_handoff(
                relative,
                "same-name MCP server exists with unknown ownership",
                snippet,
            )
            return original
        servers[name] = server
    return (json.dumps(value, indent=2, sort_keys=True) + "\n").encode()


def _drop_opted_out_servers(
    servers: dict[str, object],
    managed_python: Path | None,
    account_commands: dict[str, str] | None,
    project: Path | None = None,
) -> None:
    """Remove ChaosEngine-owned optional servers; keep same-name foreign ones (#6199)."""
    owned = _optional_servers(managed_python, account_commands, project)
    for name, desired in owned.items():
        if name in servers and replaceable_owned_server(name, servers[name], desired):
            del servers[name]


_OWNED_CODEX_MCP_SERVERS = frozenset(
    {
        "chaosengine-memory",
        "chaosengine-mempalace",
        "context7",
        "chrome-devtools-mcp",
        "maven-tools-mcp",
    }
)
_CODEX_MCP_SERVER_HEADER = re.compile(
    r'^\[mcp_servers\.(?:"(?P<quoted>[^"\n]+)"|(?P<plain>[^\].\s]+))'
    r'(?P<rest>(?:\.[^\]]+)*)\]\s*$'
)


def strip_owned_codex_server_sections(
    content: str, owned: frozenset[str] | None = None
) -> str:
    """Remove CE-owned `[mcp_servers.NAME]` tables (and nested tables); keep foreign servers."""
    names = owned or _OWNED_CODEX_MCP_SERVERS
    lines = content.splitlines(keepends=True)
    kept: list[str] = []
    skipping = False
    owned_name: str | None = None
    index = 0
    while index < len(lines):
        line = lines[index]
        bare = line.splitlines()[0] if line else ""
        match = _CODEX_MCP_SERVER_HEADER.match(bare)
        if match is not None:
            server = match.group("quoted") or match.group("plain")
            if server in names:
                skipping = True
                owned_name = server
                index += 1
                continue
            skipping = False
            owned_name = None
            kept.append(line)
            index += 1
            continue
        if skipping:
            if bare.startswith("[") and bare.rstrip().endswith("]"):
                nested = _CODEX_MCP_SERVER_HEADER.match(bare)
                if nested is not None:
                    nested_name = nested.group("quoted") or nested.group("plain")
                    if nested_name == owned_name:
                        index += 1
                        continue
                skipping = False
                owned_name = None
                continue
            index += 1
            continue
        kept.append(line)
        index += 1
    return "".join(kept)


def _codex_non_owned_interior(managed_block: str) -> str:
    """Return foreign mcp_servers tables that were wrapped inside CE markers."""
    body = managed_block
    for marker in (
        "# CHAOSENGINE:START\r\n",
        "# CHAOSENGINE:START\n",
        "# CHAOSENGINE:END\r\n",
        "# CHAOSENGINE:END\n",
        "# CHAOSENGINE:START",
        "# CHAOSENGINE:END",
    ):
        body = body.replace(marker, "")
    preserved = strip_owned_codex_server_sections(body)
    return preserved.strip()


def heal_replace_codex_managed_block(existing: str, block: str) -> str:
    """Replace a drifted CE managed Codex stanza; preserve non-owned keys outside it."""
    managed = managed_codex_block(existing)
    if managed is None:
        raise ValueError("ChaosEngine Codex configuration collision")
    start = existing.find(managed)
    if start < 0:
        raise ValueError("ChaosEngine Codex configuration collision")
    finish = start + len(managed)
    before = strip_owned_codex_server_sections(existing[:start])
    after = strip_owned_codex_server_sections(existing[finish:])
    preserved = _codex_non_owned_interior(managed)
    pieces = [before.rstrip("\n\r")]
    if preserved:
        pieces.append(preserved)
    pieces.append(block.rstrip("\n\r") + "\n")
    if after.lstrip("\n\r"):
        pieces.append(after.lstrip("\n\r"))
    merged = "\n".join(part for part in pieces if part)
    if not merged.endswith("\n"):
        merged += "\n"
    return merged


def remove_known_codex_orphans(existing: str) -> str:
    """Remove exact residue emitted by the historical context7 migration."""
    for orphan in (
        "\n\nrequired = false\n# CHAOSENGINE:START",
        "\r\n\r\nrequired = false\r\n# CHAOSENGINE:START",
    ):
        existing = existing.replace(
            orphan,
            orphan.rsplit("required = false", 1)[0] + "# CHAOSENGINE:START",
        )
    return existing


def _path_handed_off(relative: str) -> bool:
    return any(item["path"] == relative for item in _merge_handoffs)


def _antigravity_hooks_bytes(before: bytes | None) -> bytes:
    """Render .agents/hooks.json, keeping foreign handlers."""
    import importlib.util as _ilu

    path = Path(__file__).resolve().with_name("hook_surfaces.py")
    module = _ce_load_module("ce_hosts_antigravity_hooks", path)
    existing = None
    if before:
        try:
            parsed = json.loads(before)
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ValueError("invalid antigravity hooks configuration") from error
        if not isinstance(parsed, dict):
            raise ValueError("invalid antigravity hooks configuration")
        existing = parsed
    merged = module.merge_antigravity_hooks(existing)
    return (json.dumps(merged, indent=2) + "\n").encode()


def _merge_or_preserve(relative: str, original: bytes | None, builder):
    """Apply a host merge; impossible files stay byte-identical and record a handoff."""
    preserved = b"" if original is None else original
    try:
        return builder()
    except ValueError as error:
        detail = str(error)
        if "collision" not in detail and not detail.startswith("invalid "):
            raise
        if "UTF-8" in detail or detail.startswith("invalid "):
            reason = "file is not valid UTF-8 or does not parse"
        elif "plugin" in detail or "marketplace" in detail:
            reason = "plugin marketplace entry exists with unknown ownership"
        elif "MCP" in detail or "hook" in detail:
            reason = "same-name MCP server or hook exists with unknown ownership"
        else:
            reason = "marker count is not a single matching start and end"
        _note_merge_handoff(relative, reason, "")
        return preserved



def _append_optional_codex_mcp_servers(block: str) -> str:
    """Insert Context7 + Chrome DevTools MCP tables before the CE end marker."""
    optional = (
        '\n[mcp_servers.context7]\nurl = "https://mcp.context7.com/mcp"\n'
        '\n[mcp_servers."chrome-devtools-mcp"]\n'
        'command = "npx"\n'
        'args = ["-y", "chrome-devtools-mcp@1.12.0", '
        '"--no-usage-statistics", "--no-performance-crux"]\n'
        "# CHAOSENGINE:END\n"
    )
    return block.replace("# CHAOSENGINE:END\n", optional, 1)


def _strip_legacy_codex_mcp_blocks(existing: str) -> str:
    """Drop known legacy Context7 / package-index Codex tables before re-emitting CE."""
    legacy_blocks = (
        '[mcp_servers.maven-tools-mcp]\ncommand = "docker"\n'
        'args = ["run", "-i", "--rm", "arvindand/maven-tools-mcp:3.2.0"]\n'
        "required = false\n",
        '[mcp_servers."maven-tools-mcp"]\ncommand = "docker"\n'
        'args = ["run", "-i", "--rm", "arvindand/maven-tools-mcp:3.2.0"]\n'
        "required = false\n",
        '[mcp_servers.context7]\ncommand = "npx"\n'
        'args = ["-y", "@upstash/context7-mcp"]\nrequired = false\n',
        '[mcp_servers.context7]\ncommand = "npx"\n'
        'args = ["-y", "@upstash/context7-mcp"]\n',
        '[mcp_servers."context7"]\ncommand = "npx"\n'
        'args = ["-y", "@upstash/context7-mcp"]\nrequired = false\n',
        '[mcp_servers."context7"]\ncommand = "npx"\n'
        'args = ["-y", "@upstash/context7-mcp"]\n',
    )
    for legacy in legacy_blocks:
        for newline_variant in (legacy, legacy.replace("\n", "\r\n")):
            existing = existing.replace(newline_variant, "")
    existing = remove_exact_legacy_native_maven_codex_block(existing)
    return remove_exact_legacy_codex_store_aliases(existing)


def _append_codex_maven_mcp(
    block: str,
    *,
    posix_command: str,
    windows_command: str,
    windows_prefix: str,
    maven_runtime: tuple | None,
    maven_docker: tuple | None,
) -> str:
    """Append portable or Docker package-index MCP before the CE end marker."""
    if maven_runtime is not None:
        maven_args = '".chaos-engine/tool.py", "maven-tools-mcp"'
        return block.replace(
            "# CHAOSENGINE:END\n",
            "\n"
            '[mcp_servers."maven-tools-mcp"]\n'
            f'command = "{posix_command}"\n'
            f"args = [{maven_args}]\n"
            f'commandWindows = "{windows_command}"\n'
            f'argsWindows = [{windows_prefix}{maven_args}]\n'
            'cwd = "."\n'
            "# CHAOSENGINE:END\n",
        )
    if maven_docker is not None:
        _docker, image = maven_docker
        return block.replace(
            "# CHAOSENGINE:END\n",
            "\n[mcp_servers.\"maven-tools-mcp\"]\n"
            'command = "docker"\n'
            f'args = ["run", "-i", "--rm", {json.dumps(image)}]\n'
            "# CHAOSENGINE:END\n",
        )
    return block


def _merge_codex_managed_block(
    existing: str, block: str, original: bytes
) -> bytes | None:
    """Replace an existing CE Codex stanza; None means append path instead."""
    if "# CHAOSENGINE:START" not in existing and "# CHAOSENGINE:END" not in existing:
        return None
    for candidate in (block, block.replace("\n", "\r\n")):
        if candidate in existing:
            return existing.replace(candidate, block).encode()
    for os_family in ("nt", "posix"):
        legacy = legacy_codex_python_block(os_family)
        for candidate in (legacy, legacy.replace("\n", "\r\n")):
            if candidate in existing:
                return existing.replace(candidate, block).encode()
    legacy = legacy_portable_codex_block()
    for candidate in (legacy, legacy.replace("\n", "\r\n")):
        if candidate in existing:
            return existing.replace(candidate, block).encode()
    try:
        return heal_replace_codex_managed_block(existing, block).encode()
    except ValueError as error:
        if "collision" not in str(error):
            raise
        _note_merge_handoff(
            ".codex/config.toml",
            "marker count is not a single matching start and end",
            block,
        )
        return original


def codex_content(
    before: bytes | None,
    platform_name: str | None = None,
    maven_runtime: tuple[Path, Path] | None = None,
    managed_python: Path | None = None,
    account_commands: dict[str, str] | None = None,
    maven_docker: tuple[str, str] | None = None,
    with_mcp: bool | None = None,
    project: Path | None = None,
) -> bytes:
    original = b"" if before is None else before
    if with_mcp is None:
        with_mcp = mcp_opt_in(None)
    try:
        existing = original.decode("utf-8") if before is not None else ""
    except UnicodeDecodeError:
        _note_merge_handoff(
            ".codex/config.toml",
            "file is not valid UTF-8 or does not parse",
            "",
        )
        return original
    existing = remove_known_codex_orphans(existing)
    existing = _strip_legacy_codex_mcp_blocks(existing)
    del platform_name
    posix_command, _posix_prefix = interpreter("posix")
    windows_command, _windows_prefix = interpreter("nt")
    # #6199: tracked Codex config never embeds the managed interpreter; tool.py
    # hands off to it. Legacy absolute spellings stay recognized for upgrade.
    windows_prefix = '"-3", '
    memory_args = '".chaos-engine/tool.py", "memory-mcp"'
    mempalace_args = ", ".join(json.dumps(part) for part in mempalace_mcp_arguments(project))
    mempalace_enabled = _bundle_component_enabled(project, "mempalace")
    if account_commands is not None:
        memory = account_commands.get("memory-mcp")
        mempalace = account_commands.get("mempalace-mcp")
        if not memory or (mempalace_enabled and not mempalace):
            raise ValueError("account MCP executable receipt is incomplete")
    block = (
        "# CHAOSENGINE:START\n"
        f'[mcp_servers."chaosengine-memory"]\ncommand = "{posix_command}"\n'
        f"args = [{memory_args}]\n"
        f'commandWindows = "{windows_command}"\n'
        f'argsWindows = [{windows_prefix}{memory_args}]\n'
        'cwd = "."\n\n'
    )
    if mempalace_enabled:
        codex_posix = "python3" if account_commands is not None else posix_command
        codex_win = "py" if account_commands is not None else windows_command
        codex_win_prefix = '"-3", ' if account_commands is not None else windows_prefix
        block += (
            f'[mcp_servers."chaosengine-mempalace"]\ncommand = "{codex_posix}"\n'
            f"args = [{mempalace_args}]\n"
            f'commandWindows = "{codex_win}"\n'
            f'argsWindows = [{codex_win_prefix}{mempalace_args}]\n'
            'cwd = "."\n'
            f"{MEMPALACE_MCP_ENV_TOML}"
        )
    block += "# CHAOSENGINE:END\n"
    block = _append_optional_codex_mcp_servers(block)
    if not with_mcp:
        block = "# CHAOSENGINE:START\n# CHAOSENGINE:END\n"
    block = _append_codex_maven_mcp(
        block,
        posix_command=posix_command,
        windows_command=windows_command,
        windows_prefix=windows_prefix,
        maven_runtime=maven_runtime,
        maven_docker=maven_docker,
    )
    merged = _merge_codex_managed_block(existing, block, original)
    if merged is not None:
        return merged
    existing = strip_owned_codex_server_sections(existing)
    separator = "\n" if existing and not existing.endswith("\n") else ""
    return (existing + separator + block).encode()



def hook_content(before: bytes | None, rendered: bytes, label: str) -> bytes:
    """Drop owned ChaosEngine handlers, then append the desired groups.

    Preserves existing indentation and key order; returns *before* unchanged
    when the resulting document already matches (zero writes on no-op).
    """
    stripped = without_chaos_hooks(before, label)
    try:
        existing = json.loads(stripped)
        desired = json.loads(rendered)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError(f"invalid {label} hook configuration") from error
    if not isinstance(existing, dict) or not isinstance(existing.get("hooks"), dict):
        raise ValueError(f"invalid {label} hook configuration")
    for event, groups in desired["hooks"].items():
        current = existing["hooks"].setdefault(event, [])
        if not isinstance(current, list):
            raise ValueError(f"invalid {label} hook configuration")
        for group in groups:
            if group not in current:
                current.append(group)
    if before is not None:
        try:
            orig_text = before.decode("utf-8")
            if json.loads(orig_text) == existing:
                return before
            indent = _upgrade_manifest_mod()._detect_json_indent(orig_text)
        except (UnicodeDecodeError, json.JSONDecodeError):
            indent = 2
    else:
        indent = 2
    return (json.dumps(existing, indent=indent, sort_keys=False) + "\n").encode("utf-8")


REQUIRED_HOOK_EVENTS = (
    "SessionStart",
    "SubagentStart",
    "UserPromptSubmit",
    "PreToolUse",
    "PostToolUse",
    "PostToolUseFailure",
    "Stop",
    "SubagentStop",
    "SessionEnd",
)
GROK_OBSERVE_EVENTS = ("PermissionDenied", "StopFailure", "Notification")
CLAUDE_DENY_EVENTS = (
    "PreSkillShellCommand",
    "UserPromptExpansion",
    "PermissionRequest",
)
CLAUDE_OBSERVE_EVENTS = (
    "Setup",
    "InstructionsLoaded",
    "MessageDisplay",
    "PostToolBatch",
    "PermissionDenied",
    "Notification",
    "TaskCreated",
    "TaskCompleted",
    "StopFailure",
    "TeammateIdle",
    "ConfigChange",
    "CwdChanged",
    "DirectoryAdded",
    "FileChanged",
    "WorktreeCreate",
    "WorktreeRemove",
    "PreModelSwitch",
    "PostModelSwitch",
    "Elicitation",
    "ElicitationResult",
    "Interrupt",
)
CLAUDE_HOOK_EVENTS = (
    *REQUIRED_HOOK_EVENTS,
    "PreCompact",
    "PostCompact",
    *CLAUDE_DENY_EVENTS,
    *CLAUDE_OBSERVE_EVENTS,
)
# Codex extras (Interrupt is shared with Claude v2.1.353); keep out of REQUIRED_HOOK_EVENTS.
CODEX_EXTRA_EVENTS = (
    "PermissionRequest",
    "PreModelRequest",
    "PostModelRequest",
    "Interrupt",
)


def lifecycle_event_names(host: str) -> tuple[str, ...]:
    """Events a generated lifecycle document registers.

    Codex has no official PostToolUseFailure. Failure stays on PostToolUse.
    Codex and Grok also register PreCompact and PostCompact: both pages list
    them, and the guard already emits the compact locator.
    Codex also registers PermissionRequest, the model pair, and Interrupt.
    """
    if host == "claude":
        return CLAUDE_HOOK_EVENTS
    compact = ("PreCompact", "PostCompact")
    if host == "codex":
        base = tuple(event for event in REQUIRED_HOOK_EVENTS if event != "PostToolUseFailure")
        return base + compact + CODEX_EXTRA_EVENTS
    if host == "grok":
        return REQUIRED_HOOK_EVENTS + compact + GROK_OBSERVE_EVENTS
    return REQUIRED_HOOK_EVENTS


def _tool_matchers() -> tuple[str, str]:
    policy = json.loads(
        (Path(__file__).resolve().parents[1] / "hooks/matchers.json").read_text(encoding="utf-8")
    )
    preventive = tuple(policy["preventive"])
    observational = tuple(policy["observational"])
    return "|".join(preventive), "|".join(observational)


PRE_TOOL_MATCHER, POST_TOOL_MATCHER = _tool_matchers()

LAUNCH_CWD_UNAVAILABLE = (
    "repository working directory unavailable; restore the original mount or checkout, then retry"
)
LAUNCH_GUARD_UNAVAILABLE = (
    "ChaosEngine guard unavailable; repair the original installation, then retry"
)
# #7425: distinct from permanent deny so a parent can retry while bootstrap rewrites.
LAUNCH_GUARD_TEMPORARILY_UNAVAILABLE = (
    "ChaosEngine guard temporarily unavailable while install rewrites the harness; "
    "retry shortly; do not repair from this child"
)


def guard_wait_budget_seconds(raw: str | None = None) -> float:
    """#7492: parse CHAOS_ENGINE_GUARD_WAIT_MS safely (default 60s, clamp 0..600s)."""
    if raw is None:
        raw = __import__("os").environ.get("CHAOS_ENGINE_GUARD_WAIT_MS", "60000")
    try:
        value = float(raw)
    except (TypeError, ValueError):
        value = 60000.0
    if value != value:  # NaN
        value = 60000.0
    return max(0.0, min(value, 600000.0)) / 1000.0


LAUNCH_PYTHON_UNAVAILABLE = (
    "ChaosEngine hook found no Python 3.14 or newer; install Python 3.14+ or rerun the ChaosEngine installer, then start a new session"
)
# Short reason for #7667 shell fail-closed JSON (keeps command <= HOOK_COMMAND_MAX_CHARS).
# #7766: what is missing, why, and the one fix. Kept short so the hook
# command stays within HOOK_COMMAND_MAX_CHARS.
# Short enough that the unix polyglot, including the Stop receipt and the zsh
# heredoc, stays within HOOK_COMMAND_MAX_CHARS. What is missing, and the fix.
HOOK_LAUNCH_PYTHON_BLOCK = "no Python 3.14+; reinstall"
_CWD_UNAVAILABLE_ERRNOS = {
    errno.ENOENT,
    getattr(errno, "ESTALE", 116),
    getattr(errno, "ENOTCONN", 107),
}


def is_cwd_unavailable_errno(code: int | None) -> bool:
    return code in _CWD_UNAVAILABLE_ERRNOS


def is_unusable_launch_cwd(start: Path) -> bool:
    """True when a cwd path is already gone (ghost cwd) (#7515 / #5519).

    Some OS/FS combinations return a path from getcwd after the directory was
    removed. Walking parents from that path can find an unrelated checkout's
    guard; treat a missing cwd path as unavailable before any parent walk.
    """
    try:
        return not start.exists()
    except OSError as error:
        return is_cwd_unavailable_errno(error.errno)


DIGEST_OK_STATUSES = frozenset({"healthy", "ok", "compatible-legacy", "sync-advisory"})


def doctor_digest(report: dict[str, object]) -> str:
    """#6179: one line when healthy; otherwise only failing checks and their fix-next."""
    items: list[tuple[str, dict]] = []
    checks = report.get("checks")
    if isinstance(checks, list):
        items.extend((str(item.get("id") or "?"), item) for item in checks if isinstance(item, dict))
    components = report.get("components")
    if isinstance(components, dict):
        items.extend((str(name), item) for name, item in components.items() if isinstance(item, dict))
    failing = [
        (name, item) for name, item in items
        if str(item.get("status") or "unknown") not in DIGEST_OK_STATUSES
        and not (item.get("status") == "absent" and item.get("taskImpact") in {"optional", "advisory", "required-when-indexed"})
    ]
    status = str(report.get("status") or ("healthy" if not failing else "recovery-required"))
    hint = ""
    if isinstance(components, dict):
        mempalace = components.get("mempalace")
        if isinstance(mempalace, dict) and mempalace.get("migrationHint"):
            hint = "\n" + str(mempalace["migrationHint"])
    if not failing:
        return f"ChaosEngine doctor: {status} ({len(items)} checks)" + hint
    lines = [f"ChaosEngine doctor: {status}; {len(failing)} failing"]
    for name, item in failing:
        lines.extend(doctor_digest_row(name, item))
    return "\n".join(lines) + hint


DIGEST_SEVERITY_BY_IMPACT = {"advisory": "warning", "optional": "info"}


def doctor_digest_row(name: str, item: dict) -> list[str]:
    """#6325: one failing check in the same row grammar as human `doctor`."""
    impact = str(item.get("taskImpact") or "required")
    severity = DIGEST_SEVERITY_BY_IMPACT.get(impact, "error")
    suffix = f" ({impact})" if impact != "required" else ""
    rows = [f"[{severity}] {name} — {item.get('status')}{suffix}"]
    fix = item.get("fixNext") or item.get("fix_next") or item.get("detail") or ""
    if fix:
        rows.append(f"  fix-next: {fix}")
    return rows


HOOK_PYTHON_POINTER = ".chaos-engine-state/hook-python"
HOOK_SOURCE_ENV = "CHAOS_ENGINE_HOOK_SOURCE"
HOOK_PAYLOAD_ENV = "CHAOS_ENGINE_HOOK_PAYLOAD"

# The sh/PowerShell polyglot plus one hook-python exec (#550, #7831). Not an inline guard.
HOOK_COMMAND_MAX_CHARS = 1200
HOOK_LAUNCH_PY = ".chaos-engine/hooks/launch.py"


def _locator_script(host: str, event: str | None = None) -> str:
    """Inline guard locator. No single quotes: the Windows form is cmd.exe-quoted.

    Copilot CLI runs `.claude/settings.json` hooks from cwd `/` and does not set
    `CLAUDE_PROJECT_DIR` (github/copilot-cli#4001). When walking up from the
    working directory finds no guard, try `CLAUDE_PROJECT_DIR`, then the `cwd`
    field of the hook payload, and hand the already-read payload to the guard,
    which resolves the project from that same `cwd` field (#6632).
    """
    if not re.fullmatch(r"[a-z0-9-]+", host):
        raise ValueError(f"unsupported hook host: {host}")
    if event is not None and not re.fullmatch(r"[A-Za-z]+", event):
        raise ValueError(f"unsupported hook event: {event}")
    pointer = HOOK_PYTHON_POINTER
    if "'" in pointer or '"' in pointer:
        raise ValueError("hook pointer must be quote-free")
    for message in (
        LAUNCH_CWD_UNAVAILABLE,
        LAUNCH_GUARD_UNAVAILABLE,
        LAUNCH_GUARD_TEMPORARILY_UNAVAILABLE,
    ):
        if "'" in message or '"' in message:
            raise ValueError("hook locator message must be quote-free")
    # Hosts without per-tool matchers (Copilot `.github/hooks`) pass the
    # native event: the payload omits it, and tools outside matchers.json are
    # answered `{}` here, exactly as launch.js did, without a Node runtime.
    read_first = (
        "if data is None:\n"
        "    try:\n"
        '        data=sys.stdin.buffer.read().decode("utf-8","replace").lstrip(chr(65279))\n'
        "    except OSError:\n"
        '        data=""\n'
    ) if event else ""
    event_filter = (
        "try:\n"
        '    ev=json.loads(data or "{}")\n'
        "except ValueError:\n"
        "    ev=None\n"
        "if isinstance(ev,dict):\n"
        '    if not ev.get("hook_event_name") and not ev.get("hookEventName"):\n'
        f'        ev["hook_event_name"]="{event}"\n'
        "        data=json.dumps(ev)\n"
        '    name=str(ev.get("hook_event_name") or ev.get("hookEventName") or "")\n'
        '    tool=str(ev.get("tool_name") or ev.get("toolName") or "")\n'
        '    key="preventive" if name in ("PreToolUse","preToolUse","BeforeTool") else "observational" if name in ("PostToolUse","postToolUse","PostToolUseFailure","postToolUseFailure","AfterTool") else ""\n'
        "    try:\n"
        '        pol=json.loads((path.parent/"matchers.json").read_text(encoding="utf-8")) if key else None\n'
        "    except (OSError,ValueError):\n"
        "        pol=None\n"
        '    if pol and not re.fullmatch("(?:"+"|".join(pol[key])+")",tool,re.I):\n'
        '        print("{}")\n'
        "        raise SystemExit(0)\n"
    ) if event else ""
    return (
        "import errno,io,json,os,pathlib,re,runpy,sys,tempfile,time\n"
        f'os.environ["CHAOS_ENGINE_HOST"]="{host}"\n'
        f'CWD="{LAUNCH_CWD_UNAVAILABLE}"\n'
        f'GUARD="{LAUNCH_GUARD_UNAVAILABLE}"\n'
        f'GUARD_TEMP="{LAUNCH_GUARD_TEMPORARILY_UNAVAILABLE}"\n'
        'E={errno.ENOENT,getattr(errno,"ESTALE",116),getattr(errno,"ENOTCONN",107)}\n'
        "def deny(message):\n"
        '    print(json.dumps({"decision":"block","reason":message}))\n'
        "    raise SystemExit(2)\n"
        'cands=(".chaos-engine/hooks/guard.py","plugins/chaos-engine/hooks/guard.py","chaos-engine/hooks/guard.py")\n'
        "def locate(start):\n"
        "    return next(((root,root/rel) for root in (start,*start.parents) for rel in cands if (root/rel).is_file()),None)\n"
        # #7515: ghost cwd (getcwd returns a deleted path) must deny before parent walk.
        "def usable_cwd():\n"
        "    try:\n"
        "        start=pathlib.Path.cwd()\n"
        "    except OSError as error:\n"
        "        deny(CWD) if error.errno in E else (_ for _ in ()).throw(error)\n"
        "    try:\n"
        "        missing=not start.exists()\n"
        "    except OSError as error:\n"
        "        deny(CWD) if error.errno in E else (_ for _ in ()).throw(error)\n"
        "    if missing:\n"
        "        deny(CWD)\n"
        "    return start\n"
        "data=None\n"
        # #6632: the Windows PowerShell branch hands the payload over in an
        # untracked temporary file; Windows PowerShell 5.1 does not deliver a
        # string piped to a native program intact.
        f'src=os.environ.pop("{HOOK_PAYLOAD_ENV}","")\n'
        "if src:\n"
        "    try:\n"
        '        data=pathlib.Path(src).read_bytes().decode("utf-8","replace").lstrip(chr(65279))\n'
        "    except OSError:\n"
        "        data=None\n"
        f"{read_first}"
        "try:\n"
        "    found=locate(usable_cwd())\n"
        "except OSError as error:\n"
        "    deny(CWD) if error.errno in E else (_ for _ in ()).throw(error)\n"
        "if found is None:\n"
        '    hints=[os.environ.get("CLAUDE_PROJECT_DIR","")]\n'
        "    try:\n"
        "        if data is None:\n"
        '            data=sys.stdin.buffer.read().decode("utf-8","replace").lstrip(chr(65279))\n'
        '        hints.append(str(json.loads(data or "{}").get("cwd") or ""))\n'
        "    except (OSError,ValueError,AttributeError):\n"
        "        pass\n"
        "    for hint in filter(None,hints):\n"
        "        try:\n"
        "            found=locate(pathlib.Path(hint))\n"
        "        except OSError:\n"
        "            found=None\n"
        "        if found is not None:\n"
        "            break\n"
        "def installing(start):\n"
        "    for root in (start,*start.parents):\n"
        "        try:\n"
        '            if (root/".chaos-engine.transaction.json").is_file(): return True\n'
        '            if (root/".chaos-engine.backup.next").exists(): return True\n'
        '            if next(root.glob(".chaos-engine-stage-*"),None) is not None: return True\n'
        "        except OSError:\n"
        "            pass\n"
        "    return False\n"
        "def wait_budget_s():\n"
        '    raw=os.environ.get("CHAOS_ENGINE_GUARD_WAIT_MS","60000")\n'
        "    try:\n"
        "        value=float(raw)\n"
        "    except (TypeError,ValueError):\n"
        "        value=60000.0\n"
        "    if value!=value:\n"
        "        value=60000.0\n"
        "    return max(0.0,min(value,600000.0))/1000.0\n"
        "if found is None:\n"
        "    start=usable_cwd()\n"
        "    if installing(start):\n"
        "        deadline=time.monotonic()+wait_budget_s()\n"
        "        while found is None and time.monotonic()<deadline:\n"
        "            time.sleep(0.2)\n"
        "            try:\n"
        "                found=locate(usable_cwd())\n"
        "            except OSError as error:\n"
        "                deny(CWD) if error.errno in E else (_ for _ in ()).throw(error)\n"
        "            if found is None:\n"
        '                for hint in filter(None,[os.environ.get(\"CLAUDE_PROJECT_DIR\",\"\"),os.environ.get(\"GEMINI_PROJECT_DIR\",\"\")]):\n'
        "                    try:\n"
        "                        found=locate(pathlib.Path(hint))\n"
        "                    except OSError:\n"
        "                        found=None\n"
        "                    if found is not None: break\n"
        "    if found is None:\n"
        "        deny(GUARD_TEMP if installing(start) else GUARD)\n"
        "base,path=found\n"
        f"{event_filter}"
        f'ptr=base/"{pointer}"\n'
        'py=ptr.read_text(encoding="utf-8").strip() if os.name!="nt" and ptr.is_file() else ""\n'
        "if py and os.path.isfile(py) and os.path.realpath(py)!=os.path.realpath(sys.executable):\n"
        "    if data is not None:\n"
        "        tmp=tempfile.TemporaryFile()\n"
        '        tmp.write(data.encode("utf-8"))\n'
        "        tmp.flush()\n"
        "        tmp.seek(0)\n"
        "        os.dup2(tmp.fileno(),0)\n"
        "    os.execv(py,[py,str(path)])\n"
        "if data is not None:\n"
        "    sys.stdin=io.StringIO(data)\n"
        "try:\n"
        '    runpy.run_path(str(path),run_name="__main__")\n'
        "except OSError as error:\n"
        "    deny(CWD) if error.errno in E else (_ for _ in ()).throw(error)\n"
    )


def _quote_free_exec(script: str) -> str:
    """`exec(bytes((...)))`: digits, commas, and parentheses only.

    Windows PowerShell 5.1 does not escape embedded double quotes when it
    passes an argument to a native program, so `python3 -c 'exec("...")'`
    parses but reaches Python with its quotes stripped: SyntaxError, exit 1,
    and Copilot's preToolUse fail-closes every tool as "hook errored" (#6632).
    An argument with no quotes, backslashes, or spaces reaches Python
    byte-for-byte from bash, PowerShell 5.1, and PowerShell 7.
    """
    return "exec(bytes((" + ",".join(str(byte) for byte in script.encode("ascii")) + ")))"


HOOK_PYTHON_FLOOR = (3, 14)


def _polyglot_unsafe(text: str) -> bool:
    """Text that would end the PowerShell block comment or a single-quoted string."""
    return "'" in text or "#>" in text or "<#" in text


_GROK_SINGLE_QUOTED = re.compile(r"'[^']*'", re.DOTALL)
_GROK_ASSIGNMENT = re.compile(r"(?<![A-Za-z0-9_])([A-Za-z_][A-Za-z0-9_]*)=")
_GROK_BRACED_ENV = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
_GROK_PLAIN_ENV = re.compile(r"\$([A-Za-z_][A-Za-z0-9_]*)")
_GROK_ENCODED_POWERSHELL = re.compile(
    r"^Invoke-Expression \(\[Text\.Encoding\]::Unicode\.GetString\(\[Convert\]::FromBase64String\('([A-Za-z0-9+/=]+)'\)\)\)$"
)


def grok_unresolved_env_refs(command: str) -> list[str]:
    """`$NAME` refs Grok refuses to execute because they are not assigned in the command.

    Confirmed against Grok's hook runner: a real `NAME=` statement (anywhere,
    including after the use) satisfies `$NAME`. A `#` comment or a single-quoted
    `NAME=` does not. `${NAME:-...}` and `$(...)` are not plain refs. `$env:NAME`
    is the ref `env`.
    """
    stripped = _GROK_SINGLE_QUOTED.sub("''", command)
    visible: list[str] = []
    quoted = False
    index = 0
    while index < len(stripped):
        character = stripped[index]
        if character == '"':
            quoted = not quoted
            visible.append(character)
            index += 1
            continue
        if character == "#" and not quoted:
            newline = stripped.find("\n", index)
            if newline < 0:
                break
            index = newline
            continue
        visible.append(character)
        index += 1
    text = "".join(visible)
    assigned = set(_GROK_ASSIGNMENT.findall(text))
    referenced = set(_GROK_BRACED_ENV.findall(text)) | set(_GROK_PLAIN_ENV.findall(text))
    return sorted(referenced - assigned)


def _grok_powershell_tail(body: str) -> str:
    """Run the PowerShell branch in-process without putting `$` names in the command.

    Grok rewrites bare `$NAME` in a Windows PowerShell hook command. Encoding the
    branch keeps those names out of the scanned text. `Invoke-Expression` applies
    the script's own `exit` to the hook process.
    """
    encoded = base64.b64encode(body.encode("utf-16le")).decode("ascii")
    return (
        "Invoke-Expression ([Text.Encoding]::Unicode.GetString([Convert]::FromBase64String('"
        + encoded
        + "')))\n"
    )


def _decoded_powershell_branch(lines: list[str]) -> list[str] | None:
    if len(lines) != 1:
        return None
    match = _GROK_ENCODED_POWERSHELL.fullmatch(lines[0])
    if match is None:
        return None
    return base64.b64decode(match.group(1)).decode("utf-16le").splitlines()


def _antigravity_fail_json(event: str | None, reason: str) -> str:
    if event == "PreInvocation":
        payload: dict[str, object] = {
            "injectSteps": [{"errorMessage": {"userMessage": reason}}],
            "terminationBehavior": "terminate",
        }
    elif event == "Stop":
        payload = {"decision": "continue", "reason": reason}
    elif event in {"PostToolUse", "SessionStart", "PostInvocation"}:
        payload = {}
    else:
        payload = {"decision": "deny", "reason": reason}
    return json.dumps(payload, separators=(",", ":"))


