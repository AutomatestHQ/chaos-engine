from __future__ import annotations
def activate_detected_plugins(
    project: Path,
    *,
    runner=subprocess.run,
    which=shutil.which,
    confirmer=None,
) -> dict[str, object]:
    """Register and install the project plugin for detected native clients."""
    project = project.resolve()
    old_root, _, _, _ = activation_contract(project)
    prior_activation = None
    if read_file(project, project / RECEIPT_NAME) is not None:
        prior_receipt, _ = read_receipt(project)
        candidate = prior_receipt.get("clientActivation")
        prior_activation = candidate if isinstance(candidate, dict) else None
    claude_local_before = read_file(project, project / ".claude/settings.local.json")
    original_local = (
        prior_activation.get("claudeLocalBefore")
        if prior_activation is not None and "claudeLocalBefore" in prior_activation
        else (
            base64.b64encode(claude_local_before).decode("ascii")
            if claude_local_before is not None
            else None
        )
    )
    snapshot = old_root.parent / f".{old_root.name}.activation-backup-{secrets.token_hex(8)}"
    if old_root.exists():
        if is_link_or_reparse(old_root) or not old_root.is_dir():
            raise ValueError("ChaosEngine activation marketplace collision")
        shutil.copytree(old_root, snapshot)
    root, marketplace_name, plugin_id, _ = prepare_activation_bundle(project)
    created_marketplaces: list[str] = []
    created_plugins: list[str] = []
    plugins = activation_plugins(project, marketplace_name)
    marketplace_commands = activation_commands(root, str(plugins[PLUGIN_NAME]["id"]))
    touched_clients: list[str] = []
    receipt: dict[str, object] = {
        "createdMarketplaces": created_marketplaces,
        "createdPlugins": created_plugins,
        "marketplaceName": marketplace_name,
        "bundleRoot": str(root),
    }
    try:
        for client in ("codex", "claude"):
            executable = which(client)
            if executable is None:
                continue
            selected_client = lambda name, selected=client, path=executable: path if name == selected else None
            remove_stale_marketplace_before_activation(
                client, executable, project, runner=runner
            )
            current = detected_plugin_status(project, runner=runner, which=selected_client)[client]
            touched_clients.append(client)
            if current["marketplace"] != "healthy":
                if confirmer is not None:
                    confirmer(f"Register {client} plugin marketplace")
                if client == "codex":
                    resolved = log_codex_marketplace_path(root)
                    receipt["codexMarketplacePath"] = str(resolved)
                    if not codex_marketplace_visible(root):
                        message = f"CE-INSTALL-CODEX-MARKETPLACE: child cannot resolve {resolved}"
                        print(message, file=sys.stderr, flush=True)
                        receipt["codexMarketplaceError"] = message
                        continue
                    command = list(marketplace_commands[client]["marketplace"])
                    command[command.index(str(root))] = str(resolved)
                    try:
                        client_command(executable, command, project, runner=runner)
                    except RuntimeError as error:
                        if not codex_marketplace_resolve_failure(error):
                            raise
                        fsync_marketplace_tree(resolved)
                        try:
                            client_command(executable, command, project, runner=runner)
                        except RuntimeError as again:
                            if not codex_marketplace_resolve_failure(again):
                                raise
                            message = f"CE-INSTALL-CODEX-MARKETPLACE: {resolved}: {again}"
                            print(message, file=sys.stderr, flush=True)
                            receipt["codexMarketplaceError"] = message
                            continue
                else:
                    client_command(
                        executable,
                        marketplace_commands[client]["marketplace"],
                        project,
                        runner=runner,
                    )
                created_marketplaces.append(client)
            current = detected_plugin_status(project, runner=runner, which=selected_client)[client]
            plugin_states = current.get("plugins", {})
            for name, contract in plugins.items():
                state = plugin_states.get(name) if isinstance(plugin_states, dict) else "absent"
                commands = activation_commands(root, str(contract["id"]))
                if state == "absent":
                    if confirmer is not None:
                        confirmer(f"Activate {name} plugin for {client}")
                    client_command(executable, commands[client]["install"], project, runner=runner)
                    created_plugins.append(f"{client}:{name}")
                elif state == "stale":
                    if confirmer is not None:
                        confirmer(f"Replace stale {name} plugin for {client}")
                    client_command(executable, commands[client]["remove"], project, runner=runner)
                    client_command(executable, commands[client]["install"], project, runner=runner)
            verified = detected_plugin_status(project, runner=runner, which=selected_client)[client]
            if verified["status"] != "healthy":
                raise RuntimeError(f"{client} plugin activation did not verify")
        verified_clients = detected_plugin_status(project, runner=runner, which=which)
        receipt["ownedClients"] = touched_clients
        receipt["pluginVersion"] = activation_contract(project)[3]
        receipt["clients"] = verified_clients
        receipt["claudeLocalBefore"] = original_local
        record_client_activation(project, receipt)
        if snapshot.exists():
            shutil.rmtree(snapshot)
    except BaseException:
        rollback_errors: list[BaseException] = []
        try:
            remove_client_activation(project, touched_clients, runner=runner, which=which)
        except BaseException as error:
            rollback_errors.append(error)
        try:
            if snapshot.exists():
                if root.exists():
                    shutil.rmtree(root)
                snapshot.replace(root)
                restore_client_activation(
                    project, prior_activation, runner=runner, which=which
                )
            elif root.exists():
                shutil.rmtree(root)
            if prior_activation is None:
                restore_claude_local_before(
                    project, {"claudeLocalBefore": original_local}
                )
        except BaseException as error:
            rollback_errors.append(error)
        if rollback_errors:
            raise rollback_errors[0]
        raise
    return receipt


def deactivate_created_plugins(
    project: Path,
    receipt: dict[str, object],
    *,
    runner=subprocess.run,
    which=shutil.which,
) -> None:
    """Compensate only native registrations created by one activation call."""
    project = project.resolve()
    marketplace_name = receipt.get("marketplaceName")
    if not isinstance(marketplace_name, str):
        _, marketplace_name, _, _ = activation_contract(project)
    plugin_id = f"{PLUGIN_NAME}@{marketplace_name}"
    created_plugins = receipt.get("createdPlugins", [])
    created_marketplaces = receipt.get("createdMarketplaces", [])
    for client in reversed(created_plugins if isinstance(created_plugins, list) else []):
        executable = which(str(client))
        if executable is None:
            continue
        arguments = (
            ["plugin", "remove", plugin_id, "--json"]
            if client == "codex"
            else ["plugin", "uninstall", plugin_id, "--scope", "local"]
        )
        client_command(executable, arguments, project, runner=runner)
    for client in reversed(created_marketplaces if isinstance(created_marketplaces, list) else []):
        executable = which(str(client))
        if executable is None:
            continue
        arguments = ["plugin", "marketplace", "remove", marketplace_name]
        if client == "claude":
            arguments.extend(["--scope", "local"])
        client_command(executable, arguments, project, runner=runner)
START = "<!-- CHAOSENGINE:START -->"
END = "<!-- CHAOSENGINE:END -->"
DIRECTORY_MARKER = ".chaos-engine-owned-directory"
DIRECTORY_CLAIM_PREFIX = ".chaos-engine-directory-claim-"
INSTALLED_TREE = ".chaos-engine"
SOURCE_TREE = "chaos-engine"


def guidance_tree(project: Path | None = None) -> str:
    """Generated host pointers always name the installed overlay."""
    return INSTALLED_TREE


def _load_identity_md():
    import importlib.util as _ilu
    import sys as _sys

    path = Path(__file__).resolve().with_name("identity_md.py")
    if not path.is_file():
        return None
    previous = _sys.dont_write_bytecode
    _sys.dont_write_bytecode = True
    try:
        mod = _ce_load_module("ce_identity_md", path)
    finally:
        _sys.dont_write_bytecode = previous
    return mod


def ensure_project_identity(project: Path) -> dict[str, object]:
    """Create `.chaos-engine/identity.md` from seed when missing (#5807)."""
    mod = _load_identity_md()
    if mod is None:
        return {"status": "skipped", "detail": "identity_md-missing"}
    return mod.ensure_identity_file(project, heal=True)


def _canonical_router_skill() -> str:
    """Installed router path from runtime/rules_source.py."""
    import importlib.util as _ilu

    relative = "runtime/rules_source.py"
    path = Path(__file__).resolve().parents[1] / relative
    fallback = f"{INSTALLED_TREE}/skills/chaos-engine/SKILL.md"
    mod = _ce_load_module("ce_rules_source", path)
    return mod.router_skill_path()


def instruction_block(tree: str = INSTALLED_TREE) -> str:
    """Primary-driver block. The generated set is references/rules-source.md."""
    tree = INSTALLED_TREE
    skill = _canonical_router_skill()
    tool = f"{tree}/tool.py"
    identity = f"{tree}/identity.md"
    return (
        f"{START}\n"
        "Before every task, follow the canonical ChaosEngine skill at "
        f"`{skill}`. Load `harness/identity.md` here, or `{identity}` when installed. "
        f"Use `harness/tool.py` here, or `{tool}` when installed, for the project-local "
        "Memory, MemPalace, and Graphify tools. "
        "Prefer gh for GitHub when gh exists and is configured. "
        "CLI over MCP when both exist. "
        "Default MCP catalog never includes GitHub MCP. 2+ steps: materialize the plan; plan.sticky_checklist and plan.auto_pane default on.\n"
        f"{END}\n"
    )


def detect_pack_commands(project: Path | None) -> dict[str, str]:
    """Build, test, lint, and single-test commands from a pack, else this tree."""
    if project is None:
        return {}
    root = Path(project)
    for profile in sorted(root.glob("*/ce-pack/profile.json")):
        try:
            data = json.loads(profile.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            continue
        scripts = data.get("scripts") or data.get("commands")
        if not isinstance(scripts, dict):
            continue
        found: dict[str, str] = {}
        for key, label in (
            ("build", "build"),
            ("test", "test"),
            ("lint", "lint"),
            ("single_test", "single_test"),
            ("test_one", "single_test"),
        ):
            value = scripts.get(key)
            if isinstance(value, str) and value.strip():
                found[label] = value.strip()
        if found:
            return found
    if (root / "tests").is_dir() and (root / "runtime").is_dir():
        cli = _operator_python()
        commands = {"test": f"{cli} -m pytest -q tests"}
        single = "tests/scripts/test_sdlc_flows_8059.py"
        if (root / single).is_file():
            commands["single_test"] = f"{cli} -m pytest -q {single}"
        return commands
    return {}


def _command_line(label: str, command: str | None) -> str:
    if not command:
        return f"- {label}: not detected"
    return f"- {label}: `{command}`"


def agents_md_block(tree: str = INSTALLED_TREE, project: Path | None = None) -> str:
    """AGENTS.md marker: the canonical load, then Commands, Testing, Boundaries, More."""
    del tree
    core = instruction_block(INSTALLED_TREE)
    end = f"{END}\n"
    if not core.endswith(end):
        core = core.rstrip("\n") + "\n"
        if not core.endswith(end):
            raise ValueError("instruction block is missing the end marker")
    commands = detect_pack_commands(project)
    sections = [
        "",
        "## Commands",
        "",
        _command_line("Build", commands.get("build")),
        _command_line("Test", commands.get("test")),
        _command_line("Lint", commands.get("lint")),
        _command_line("Single test", commands.get("single_test")),
        "",
        "## Testing",
        "",
        "- Path-scoped testing rules apply on test files (`.claude/rules/testing.md`, `.github/instructions/testing.instructions.md`); technique notes: `.chaos-engine/references/test-design.md`.",
        "",
        "## Boundaries",
        "",
        "- Ask before delete, force-push, a paid API call, or an outbound send.",
        "- Do not install a new tool or start a live model campaign without an owner yes.",
        "- One doing item and one feature branch per stream unless the named waiver is present.",
        "",
        "## More",
        "",
        f"- Skills and policy: `{INSTALLED_TREE}/skills/chaos-engine/SKILL.md`",
        f"- Test design: `{INSTALLED_TREE}/references/test-design.md`",
        f"- Lean and Agile: `{INSTALLED_TREE}/references/lean-agile.md`",
        f"- Work item: `{INSTALLED_TREE}/skills/work-item/SKILL.md`",
        "",
    ]
    body = core[: -len(end)] + "\n".join(sections) + end
    if len(body.splitlines()) > 60:
        raise ValueError("AGENTS.md marker block exceeds 60 lines")
    return body


TESTING_RULE_PATHS = (
    ".github/instructions/testing.instructions.md",
    ".claude/rules/testing.md",
    ".cursor/rules/testing.mdc",
    ".grok/rules/testing.md",
    ".agents/rules/testing.md",
)


from collections import namedtuple
ScopedRuleSpec = namedtuple("ScopedRuleSpec", ("slug", "description", "globs", "body"))


TESTING_RULE_SPEC = ScopedRuleSpec(
    slug="testing",
    description="Path-scoped testing rules",
    globs=("tests/**", "src/test/**", "*test*.*"),
    body=(
        "# Testing\n\n"
        "Map every acceptance criterion to a check that can fail.\n"
        "An input-bearing criterion needs an invalid partition or a boundary check.\n"
        "Do not overwrite a human-edited test unless the owner named that file.\n"
        "Cite only symbols that exist in the tree. Technique notes: "
        "`.chaos-engine/references/test-design.md`.\n"
    ),
)


def render_scoped_rule(spec: ScopedRuleSpec, relative: str) -> str:
    """Render *spec* using the frontmatter syntax required by *relative*'s host."""
    q, scope = json.dumps, ",".join(spec.globs)
    if relative.endswith(f"{spec.slug}.instructions.md"):
        front = f'---\napplyTo: {q(scope)}\n---\n\n'
    elif relative.startswith(".agents/rules/"):
        front = f'---\ntrigger: glob\nglobs: {q(scope)}\ndescription: {q(spec.description)}\n---\n\n'
    elif relative.endswith(f"{spec.slug}.md"):
        front = "---\npaths:\n" + "".join(f'  - {q(g)}\n' for g in spec.globs) + "---\n\n"
    else:
        front = f'---\ndescription: {q(spec.description)}\nglobs: {q(scope)}\nalwaysApply: false\n---\n\n'
    return front + spec.body


def testing_rule_text(relative: str) -> str:
    """Host-native path scope plus the same short testing rules."""
    return render_scoped_rule(TESTING_RULE_SPEC, relative)


def testing_rule_bytes(relative: str, before: bytes | None, *, keep_edits: bool = True) -> bytes:
    """Write the generated rule, or leave an owner-edited file untouched unless overwriting."""
    desired = testing_rule_text(relative).encode()
    if not keep_edits:
        return desired
    if before in (None, b""):
        return desired
    if before == desired:
        return desired
    _note_merge_handoff(relative, "owner testing rule left untouched", testing_rule_text(relative))
    return before


def copilot_instruction_block(tree: str = INSTALLED_TREE) -> str:
    """Thin single-load pointer to root `AGENTS.md` under `.github/` (<= 10 lines)."""
    del tree
    return (
        f"{START}\n"
        "See [AGENTS.md](../AGENTS.md) for the ChaosEngine contract, commands, and skills.\n"
        f"{END}\n"
    )


def selected_profile_name(project: Path | None, tree: str) -> str | None:
    """Return the installed project pack name when exactly one ships an entrypoint."""
    if project is None:
        return None
    for candidate in (INSTALLED_TREE, SOURCE_TREE, tree):
        packs = project / candidate / "packs"
        if not packs.is_dir():
            continue
        names = sorted(
            path.name
            for path in packs.iterdir()
            if path.is_dir() and (path / "entrypoint.md").is_file()
        )
        if len(names) == 1:
            return names[0]
    # A source repository carries its project pack beside the core (`<dir>/ce-pack`).
    names = []
    for profile in sorted(project.glob("*/ce-pack/profile.json")):
        with contextlib.suppress(OSError, ValueError, AttributeError):
            name = json.loads(profile.read_text(encoding="utf-8")).get("name")
            if isinstance(name, str) and (profile.parent / "entrypoint.md").is_file():
                names.append(name)
    return names[0] if len(names) == 1 else None


def skill_adapter_bytes(tree: str, *, profile: str | None = None) -> bytes:
    """Generated host skill pointer. Never embeds the router contract body."""
    tree = INSTALLED_TREE
    canonical = f"../../../{tree}/skills/chaos-engine/SKILL.md"
    if profile:
        return (
            "---\n"
            "name: chaos-engine\n"
            "description: Load the canonical ChaosEngine policy and this "
            "repository's selected project profile before every task.\n"
            "---\n\n"
            f"Follow the [canonical portable entrypoint]({canonical}),\n"
            f"review the [profiles catalog](../../../{tree}/profiles/README.md), then\n"
            f"load the [selected project pack](../../../{tree}/packs/{profile}/entrypoint.md).\n"
            "The [repository harness map](../README.md) inventories every local adapter and\n"
            "enforcement surface.\n"
        ).encode()
    return (
        "---\n"
        "name: chaos-engine\n"
        "description: Load the canonical installed ChaosEngine before every task.\n"
        "---\n\n"
        f"Follow the [canonical ChaosEngine]({canonical}).\n"
    ).encode()


INSTRUCTION = instruction_block(".chaos-engine")
GITIGNORE_START = "# CHAOSENGINE-RUNTIME:START"
GITIGNORE_END = "# CHAOSENGINE-RUNTIME:END"
ORIGIN_OVERLAY_START = "# CHAOSENGINE-ORIGIN-OVERLAY:START"
ORIGIN_OVERLAY_END = "# CHAOSENGINE-ORIGIN-OVERLAY:END"
ORIGIN_OVERLAY_PATTERNS = (
    ".chaos-engine/",
    ".agents/**",
    "!.agents/skills/",
    "!.agents/skills/README.md",
    ".claude/",
    ".claude-plugin/**",
    "!.claude-plugin/marketplace.json",
    ".codex/",
    ".gemini/",
    ".grok/hooks/",
    ".github/skills/",
    ".github/hooks/",
    ".cursor/hooks.json",
    ".opencode/plugins/chaos-engine/index.js",
    "plugins/chaos-engine/",
    "plugins/caveman/",
    "plugins/ponytail/",
    "plugins/icm-architect/",
)
MARKER_POLICY_FILES = (
    "AGENTS.md",
    "CLAUDE.md",
    "GEMINI.md",
    ".github/copilot-instructions.md",
)
# #6178: hosts that read AGENTS.md but have no project hook runtime ChaosEngine installs.
# The research-receipt `retrieve:` field substitutes for the read gate on these hosts.
BOT_ENTRY = "chaos-engine/references/bot-entry.md"
OPENBOT_SKILL = f"{INSTALLED_TREE}/skills/chaos-engine/SKILL.md"
# Grok discovers .grok/skills/, not project .agents/skills or .claude/skills.
GROK_ROUTER_SKILL = ".grok/skills/chaos-engine/SKILL.md"
INSTRUCTION_ONLY_HOSTS = {
    # #6377: bots that auto-load nothing from the checkout (Grok Bot, GPTs, other
    # independent agents) start from the bot entry instead of AGENTS.md.
    # #260: OpenBot reads AGENTS.md and loads .chaos-engine/skills/chaos-engine/SKILL.md
    # directly with no hook runtime; explicit retrieve receipt substitutes for the read gate.
    # Cursor and OpenCode are hook hosts (#106, #107), not this set.
    "grok-bot": {"instructions": BOT_ENTRY, "gap": "GAP-GROKBOT-HOOKS"},
    "independent-bot": {"instructions": BOT_ENTRY, "gap": "GAP-BOT-ENTRY"},
    "openbot": {
        "instructions": "AGENTS.md",
        "skill": OPENBOT_SKILL,
        "gap": "GAP-OPENBOT-HOOKS",
    },
}
from runtime.install_options import INSTRUCTION_ONLY_HOST_IDS


def openbot_skill_contract_status(project: Path) -> dict[str, object]:
    """Verify OpenBot's instruction-only contract uses the canonical router skill."""
    root = Path(project)
    skill_path = root / OPENBOT_SKILL
    agents_path = root / "AGENTS.md"
    issues: list[str] = []
    skill_text = ""
    if not skill_path.is_file():
        issues.append(f"missing {OPENBOT_SKILL}")
    else:
        try:
            skill_text = skill_path.read_text(encoding="utf-8")
        except OSError:
            issues.append(f"unreadable {OPENBOT_SKILL}")
        else:
            if (
                len(skill_text.strip()) < 400
                or "retrieve" not in skill_text
                or "identity.md" not in skill_text
            ):
                issues.append(
                    f"{OPENBOT_SKILL} is not the canonical router skill body"
                )
    if not agents_path.is_file():
        issues.append("missing AGENTS.md")
    else:
        try:
            agents_text = agents_path.read_text(encoding="utf-8")
        except OSError:
            issues.append("unreadable AGENTS.md")
        else:
            if OPENBOT_SKILL not in agents_text:
                issues.append(f"AGENTS.md does not point to {OPENBOT_SKILL}")
    if issues:
        return {
            "status": "recovery-required",
            "code": "CE_OPENBOT_SKILL_MISSING",
            "host": "openbot",
            "instructions": "AGENTS.md",
            "skill": OPENBOT_SKILL,
            "gap": "GAP-OPENBOT-HOOKS",
            "enforcement": "instruction-only",
            "retrieveMode": "explicit-retrieve-receipt",
            "claimsHookEnforcement": False,
            "detail": (
                "OpenBot contract failed ("
                + "; ".join(issues)
                + "). Instruction-only host requires canonical "
                f"{OPENBOT_SKILL} and explicit retrieve receipt; no hook enforcement."
            ),
        }
    return {
        "status": "healthy",
        "host": "openbot",
        "instructions": "AGENTS.md",
        "skill": OPENBOT_SKILL,
        "gap": "GAP-OPENBOT-HOOKS",
        "enforcement": "instruction-only",
        "retrieveMode": "explicit-retrieve-receipt",
        "claimsHookEnforcement": False,
        "detail": (
            f"OpenBot loads {OPENBOT_SKILL} directly via AGENTS.md "
            "(instruction-only; explicit retrieve receipt; no hook enforcement)."
        ),
    }


def classify_instruction_host(
    project: Path,
    *,
    targets: tuple[str, ...] | list[str] | None = None,
    environ: dict[str, str] | None = None,
) -> str | None:
    """Classify an active OpenBot or bot target without claiming Grok hooks."""
    env = os.environ if environ is None else environ
    target_set = {str(item).strip().casefold() for item in (targets or ())}
    if "openbot" in target_set:
        return "openbot"
    explicit = str(env.get("CHAOS_ENGINE_HOST") or "").strip().casefold()
    if explicit == "openbot":
        return "openbot"
    if any(str(env.get(key) or "").strip() for key in ("OPENBOT_HOME", "OPENBOT_SESSION_ID")):
        return "openbot"
    root = Path(project)
    if (
        not (root / ".git").exists()
        and not (root / ".grok" / "hooks" / "lifecycle.json").is_file()
        and (root / OPENBOT_SKILL).is_file()
        and "grok" not in target_set
        and not target_set
    ):
        return "openbot"
    return None
GITATTRIBUTES_START = "# CHAOSENGINE-EOL:START"
GITATTRIBUTES_END = "# CHAOSENGINE-EOL:END"


def engine_source_checkout(project: Path | None) -> bool:
    """True on the ChaosEngine source tree; consumer installs stay false."""
    if project is None:
        return False
    nested = Path(project) / "chaos-engine"
    return (nested / "runtime" / "hosts.py").is_file() or (nested / "hosts.py").is_file()


def origin_overlay_gitignore_block() -> str:
    body = "\n".join(ORIGIN_OVERLAY_PATTERNS)
    return f"{ORIGIN_OVERLAY_START}\n{body}\n{ORIGIN_OVERLAY_END}\n"


def normalize_marker_policy(text: str) -> str:
    interior = text
    if START in text and END in text:
        begin = text.index(START) + len(START)
        finish = text.index(END, begin)
        interior = text[begin:finish]
    compact = " ".join(interior.replace("\r\n", "\n").split())
    compact = compact.replace("../", "")
    compact = compact.replace(".chaos-engine/", "\0")
    compact = compact.replace("chaos-engine/", ".chaos-engine/")
    return compact.replace("\0", ".chaos-engine/")


EXTRA_POLICY_LOAD = re.compile(
    r"(?is)load\s+\[[^\]]*\]\([^)]*skills/chaos-engine/SKILL\.md\)"
)


def competing_policy_errors(project: Path) -> list[str]:
    bodies: dict[str, str] = {}
    errors: list[str] = []
    consumer = consumer_mode_module()
    consumer_mode = consumer is not None and consumer.enabled(project)
    canonical = normalize_marker_policy(instruction_block())
    for relative in MARKER_POLICY_FILES:
        path = project / relative
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        if consumer_mode and START not in text:
            # #6237: consumer mode leaves tracked instruction files untouched.
            continue
        if relative == ".github/copilot-instructions.md":
            expected_copilot = normalize_marker_policy(copilot_instruction_block())
            normalized = normalize_marker_policy(text)
            if canonical in normalized or "before every task, follow the canonical" in normalized.casefold():
                errors.append(f"{relative}: duplicates AGENTS.md policy")
            elif START in text and normalized != expected_copilot and "agents.md" not in normalized.casefold():
                errors.append(f"{relative}: policy pointer drifted")
            outside = text
            if START in text and END in text:
                begin = text.index(START)
                finish = text.index(END, begin) + len(END)
                outside = text[:begin] + text[finish:]
            if EXTRA_POLICY_LOAD.search(outside):
                errors.append(f"{relative}: extra ChaosEngine Load outside marker")
            continue
        if relative in IMPORT_POINTER_FILES and START not in text:
            if EXTRA_POLICY_LOAD.search(text):
                errors.append(f"{relative}: extra ChaosEngine Load outside marker")
            continue
        normalized = normalize_marker_policy(text)
        # agents_md_block keeps Commands/Testing inside the same marker, so a
        # match is the canonical sentence or a marker that still contains it.
        matches = normalized == canonical or canonical in normalized
        if START in text and not matches:
            errors.append(f"{relative}: policy sentence drifted")
        bodies[relative] = canonical if matches else normalized
        outside = text
        if START in text and END in text:
            begin = text.index(START)
            finish = text.index(END, begin) + len(END)
            outside = text[:begin] + text[finish:]
        if relative == "CLAUDE.md" and "graphify-out/" in outside:
            errors.append(f"{relative}: Graphify essay outside ChaosEngine marker")
        if EXTRA_POLICY_LOAD.search(outside):
            errors.append(f"{relative}: extra ChaosEngine Load outside marker")
    unique = set(bodies.values())
    if len(unique) > 1:
        errors.append(
            "competing marker policy text: " + ", ".join(sorted(bodies))
        )
    return errors


def interpreter(platform_name: str | None = None) -> tuple[str, list[str]]:
    platform_name = platform_name or os.name
    return ("py", ["-3"]) if platform_name == "nt" else ("python3", [])


def plugin_cache_version(core_commit: str | None) -> str:
    """Return a cache-busting SemVer; stale activation is reinstalled, never ordered."""
    if core_commit and re.fullmatch(r"[0-9a-f]{40}", core_commit):
        return f"1.0.{int(core_commit[:8], 16)}"
    return "1.0.0"


def _tools_host_platform() -> tuple[str, str, str]:
    system = "windows" if os.name == "nt" else "macos" if sys.platform == "darwin" else "linux"
    machine = platform.machine().lower()
    architecture = "arm64" if machine in {"arm64", "aarch64"} else "x64"
    return system, architecture, f"{system}-{architecture}"


def _load_dependencies_controller():
    dependencies_path = Path(__file__).resolve().with_name("dependencies.py")
    if not dependencies_path.is_file():
        return None
    import importlib.util

    module = _ce_load_module("chaos_engine_dependencies_managed_runtimes", dependencies_path)
    return module


def _runtime_contract(
    specification: dict[str, object] | None, name: str
) -> dict[str, object] | None:
    if not isinstance(specification, dict):
        return None
    runtimes = specification.get("runtimes")
    selected = runtimes.get(name) if isinstance(runtimes, dict) else None
    return selected if isinstance(selected, dict) else None


def _validate_cache_path(path: Path, anchor: Path) -> None:
    path = path.absolute()
    anchor = anchor.absolute()
    try:
        relative = path.relative_to(anchor)
    except ValueError as error:
        raise ValueError("managed tool cache path escapes its data root") from error
    current = anchor
    for part in (Path(), *relative.parts):
        current = current / part
        if is_link_or_reparse(current):
            raise ValueError(f"managed tool cache path is linked: {current}")


def _cache_anchor(root: Path | None) -> Path:
    selected = maven_tools_cache_root() if root is None else Path(root).absolute()
    return Path(selected.anchor)


def _rename_no_replace(source: Path, target: Path) -> None:
    """Atomically rename a directory and fail if the target exists."""
    if os.name == "nt":
        os.rename(source, target)
        return
    libc = ctypes.CDLL(None, use_errno=True)
    source_bytes = os.fsencode(source)
    target_bytes = os.fsencode(target)
    if sys.platform == "darwin":
        rename = getattr(libc, "renamex_np", None)
        if rename is None:
            raise RuntimeError("atomic no-overwrite rename is unavailable")
        rename.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint]
        rename.restype = ctypes.c_int
        result = rename(source_bytes, target_bytes, 0x00000004)
    else:
        rename = getattr(libc, "renameat2", None)
        if rename is None:
            raise RuntimeError("atomic no-overwrite rename is unavailable")
        rename.argtypes = [
            ctypes.c_int,
            ctypes.c_char_p,
            ctypes.c_int,
            ctypes.c_char_p,
            ctypes.c_uint,
        ]
        rename.restype = ctypes.c_int
        result = rename(-100, source_bytes, -100, target_bytes, 1)
    if result != 0:
        error_number = ctypes.get_errno()
        raise OSError(error_number, os.strerror(error_number), str(target))


def _unlink_stable_cache_file(path: Path, expected: os.stat_result) -> None:
    current = os.stat(path, follow_symlinks=False)
    if (
        (current.st_dev, current.st_ino, current.st_nlink)
        != (expected.st_dev, expected.st_ino, 1)
        or is_link_or_reparse(path)
    ):
        raise ValueError("managed tool cache changed before purge")
    path.unlink()


def _rmdir_stable_cache_directory(path: Path, expected: os.stat_result) -> None:
    current = os.stat(path, follow_symlinks=False)
    if (
        (current.st_dev, current.st_ino) != (expected.st_dev, expected.st_ino)
        or is_link_or_reparse(path)
    ):
        raise ValueError("managed tool cache directory changed before purge")
    path.rmdir()


def _path_is_under(path: Path, root: Path) -> bool:
    try:
        path.absolute().relative_to(root.absolute())
    except ValueError:
        return False
    return True


def _discard_tree_nofollow(path: Path, cache_root: Path) -> None:
    """Remove a cache subtree without following links out of the cache root."""
    path = path.absolute()
    cache_root = cache_root.absolute()
    if not _path_is_under(path, cache_root):
        raise ValueError("managed tool discard path escapes cache root")
    if is_link_or_reparse(path):
        path.unlink()
        return
    if path.is_file() or path.is_symlink():
        path.unlink()
        return
    if not path.is_dir():
        return
    for child in list(path.iterdir()):
        if not _path_is_under(child, cache_root):
            raise ValueError("managed tool discard path escapes cache root")
        if is_link_or_reparse(child):
            child.unlink()
        elif child.is_dir():
            _discard_tree_nofollow(child, cache_root)
        else:
            child.unlink()
    path.rmdir()


def portable_python_server(
    script_args: list[str], extra: dict[str, object] | None = None,
    managed_python: Path | None = None,
    platform_name: str | None = None,
) -> dict[str, object]:
    # #6179: tracked MCP config never embeds a workstation interpreter; tool.py
    # hands off to the managed runtime itself.
    # Claude and Cursor read `command` and ignore `commandWindows`.
    managed_python = None
    command, prefix = interpreter(platform_name)
    windows_command, windows_prefix = interpreter("nt")
    server: dict[str, object] = {
        "command": command,
        "args": [*prefix, *script_args],
        "commandWindows": windows_command,
        "argsWindows": [*windows_prefix, *script_args],
        "cwd": ".",
    }
    if extra:
        server.update(extra)
    return server


def owned_servers(
    platform_name: str | None = None,
    maven_runtime: tuple[Path, Path] | None = None,
    managed_python: Path | None = None,
    account_commands: dict[str, str] | None = None,
    maven_docker: tuple[str, str] | None = None,
    with_mcp: bool = False,
    project: Path | None = None,
) -> dict[str, dict[str, object]]:
    servers = (
        _optional_servers(managed_python, account_commands, project, platform_name)
        if with_mcp
        else {}
    )
    if with_mcp and not _bundle_component_enabled(project, "mempalace"):
        servers.pop("chaosengine-mempalace", None)
    _add_maven_server(
        servers, maven_runtime, maven_docker, managed_python, platform_name
    )
    return servers


WITH_MCP_ENV = "CHAOS_ENGINE_WITH_MCP"
WITH_MCP_MARKER = ".chaos-engine-state/with-mcp"


def mcp_opt_in(project: Path | None) -> bool:
    """`install --with-mcp` (persisted marker) or the env opt-in (#6199)."""
    if os.environ.get(WITH_MCP_ENV) == "1":
        return True
    return project is not None and (Path(project) / WITH_MCP_MARKER).is_file()


def write_mcp_opt_in(project: Path, enabled: bool) -> None:
    """Persist the MCP opt-in in untracked state so repair keeps the choice."""
    marker = Path(project) / WITH_MCP_MARKER
    if not enabled:
        with contextlib.suppress(FileNotFoundError):
            marker.unlink()
        return
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text("with-mcp\n", encoding="utf-8")


def mempalace_mcp_arguments(project: Path | None, *, light: bool = False) -> list[str]:
    """Host MCP argv. ``tool.py`` injects ``--palace``; hosts must not.

    Pass ``light=True`` to append ``--mcp light`` for the 3-tool light profile.
    """
    argv = [".chaos-engine/tool.py", "mempalace-mcp"]
    if light:
        argv.extend(mempalace_mcp_light_preference(project) or ("--mcp", "light"))
    return argv


MEMPALACE_LIGHT_TOOLS = ("palace_query", "palace_exec", "palace_coordinate")


def mempalace_mcp_light_preference(project: Path | None) -> tuple[str, ...]:
    """Prefer MemPalace light (3 tools) when MCP is opted in.

    Published host argv stays mempalace_mcp_arguments. tool.py rejects extra
    storage arguments, so this preference is not spliced into that argv.
    """
    if not mcp_opt_in(project):
        return ()
    return ("--mcp", "light")


def windows_mcp_python_warning(
    project: Path | None = None,
    *,
    platform_name: str | None = None,
    finder=None,
) -> dict[str, object] | None:
    """Warn when Windows MCP opt-in would launch a missing or Store ``py``.

    Report-only. Does not flip doctor to recovery-required.
    ``command`` is ``py`` (``interpreter('nt')``); a missing python3 is not the launcher.
    """
    if not mcp_opt_in(project):
        return None
    if (platform_name or os.name) != "nt":
        return None
    command, _prefix = interpreter("nt")
    locate = finder or shutil.which
    found = locate(command)
    reasons: list[str] = []
    if not found:
        reasons.append("py-missing")
    else:
        folded = str(found).replace("/", "\\").casefold()
        if "\\windowsapps\\" in folded:
            reasons.append("windows-store-stub")
    if not reasons:
        return None
    return {
        "status": "sync-advisory",
        "taskImpact": "advisory",
        "reportOnly": True,
        "reason": ",".join(reasons),
        "detail": "Windows MCP launcher uses py -3; it is missing or a Store stub",
    }


def _host_home() -> Path:
    """Home from user_paths so the override stays in one module."""
    path = Path(__file__).resolve().parent / "user_paths.py"
    module = _ce_load_module("chaos_engine_hosts_user_paths", path)
    return module.home_dir()


def antigravity_user_mcp_path(home: Path | None = None) -> Path:
    """User-level Antigravity MCP file. Not .mcp.json."""
    root = home or _host_home()
    gemini = Path(os.environ.get("GEMINI_HOME") or root / ".gemini")
    return gemini / "config" / "mcp_config.json"


def antigravity_plugin_manifest(name: str = "chaos-engine") -> dict[str, str]:
    """Flat plugins/<name>/plugin.json body. Reject path segments."""
    chosen = str(name or "").strip()
    if not chosen or chosen != Path(chosen).name or chosen in {".", ".."}:
        raise ValueError("invalid antigravity plugin name")
    return {
        "name": chosen,
        "description": "ChaosEngine host adapter",
    }


def write_antigravity_plugin_bundle(
    project: Path,
    name: str = "chaos-engine",
    *,
    mcp: bool = False,
) -> Path:
    """Write plugins/<name>/plugin.json when a plugin or MCP bundle is requested."""
    manifest = antigravity_plugin_manifest(name)
    directory = Path(project) / "plugins" / manifest["name"]
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "plugin.json"
    path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    if mcp:
        mcp_path = directory / "mcp_config.json"
        mcp_path.write_text(
            json.dumps({"mcpServers": {}}, indent=2) + "\n",
            encoding="utf-8",
        )
    return path


def _optional_servers(
    managed_python: Path | None,
    account_commands: dict[str, str] | None,
    project: Path | None = None,
    platform_name: str | None = None,
) -> dict[str, dict[str, object]]:
    """CLI-equivalent servers published only with the MCP opt-in (#6199)."""
    servers: dict[str, dict[str, object]] = {
        "chaosengine-memory": portable_python_server(
            [".chaos-engine/tool.py", "memory-mcp"],
            managed_python=managed_python,
            platform_name=platform_name,
        ),
        "chaosengine-mempalace": portable_python_server(
            mempalace_mcp_arguments(project),
            extra={"env": dict(MEMPALACE_MCP_ENV)},
            managed_python=managed_python,
            platform_name=platform_name,
        ),
        "context7": {"url": "https://mcp.context7.com/mcp"},
        # Optional live-Chrome DevTools debug aid (not a product-test replacement).
        # Pin + telemetry/CrUX off; published only with --with-mcp (#reel-tools).
        "chrome-devtools-mcp": {
            "command": "npx",
            "args": [
                "-y",
                "chrome-devtools-mcp@1.12.0",
                "--no-usage-statistics",
                "--no-performance-crux",
            ],
        },
    }
    if account_commands is not None:
        mempalace_enabled = _bundle_component_enabled(project, "mempalace")
        memory = account_commands.get("memory-mcp")
        mempalace = account_commands.get("mempalace-mcp")
        if not memory or (mempalace_enabled and not mempalace):
            raise ValueError("account MCP executable receipt is incomplete")
        servers["chaosengine-memory"] = portable_python_server(
            [".chaos-engine/tool.py", "memory-mcp"],
            platform_name=platform_name,
        )
        if mempalace_enabled:
            servers["chaosengine-mempalace"] = portable_python_server(
                mempalace_mcp_arguments(project),
                extra={"env": dict(MEMPALACE_MCP_ENV)},
                platform_name=platform_name,
            )
    return servers


def managed_paths() -> tuple[str, ...]:
    return (
        ".agents/skills/chaos-engine/SKILL.md",
        ".claude/skills/chaos-engine/SKILL.md",
        ".github/skills/chaos-engine/SKILL.md",
        GROK_ROUTER_SKILL,
        ".agents/skills/README.md",
        ".agents/plugins/marketplace.json",
        ".claude-plugin/marketplace.json",
        "plugins/chaos-engine/.codex-plugin/plugin.json",
        "plugins/chaos-engine/.claude-plugin/plugin.json",
        "plugins/chaos-engine/hooks/hooks.json",
        "plugins/chaos-engine/hooks/guard.py",
        "plugins/chaos-engine/hooks/kernel.py",
        "plugins/chaos-engine/hooks/launch.js",
        "plugins/chaos-engine/hooks/launch.py",
        "plugins/chaos-engine/hooks/lifecycle.py",
        "plugins/chaos-engine/hooks/entry_gate.py",
        "plugins/chaos-engine/hooks/hook_dedupe.py",
        "plugins/chaos-engine/hooks/matchers.json",
        "plugins/chaos-engine/hooks/reflection.py",
        "plugins/chaos-engine/hooks/session_scratch.py",
        "plugins/chaos-engine/skills/chaos-engine/SKILL.md",
        *companion_managed_paths(),
        ".codex/hooks.json",
        ".agents/hooks.json",
        ".grok/hooks/lifecycle.json",
        ".github/hooks/chaos-engine.json",
        ".claude/settings.json",
        ".claude/agents/chaos-engine-orchestrator.md",
        ".claude/agents/chaos-engine-implementer.md",
        ".claude/agents/chaos-engine-reviewer.md",
        ".claude/agents/chaos-engine-tester.md",
        ".claude/agents/chaos-engine-mechanical-helper.md",
        ".claude/agents/chaos-engine-scout.md",
        ".codex/agents/chaos-engine-orchestrator.toml",
        ".codex/agents/chaos-engine-implementer.toml",
        ".codex/agents/chaos-engine-reviewer.toml",
        ".codex/agents/chaos-engine-tester.toml",
        ".codex/agents/chaos-engine-mechanical-helper.toml",
        ".codex/agents/chaos-engine-scout.toml",
        ".grok/agents/chaos-engine-scout.md",
        "AGENTS.md",
        *TESTING_RULE_PATHS,
        "CLAUDE.md",
        "GEMINI.md",
        ".github/copilot-instructions.md",
        ".mcp.json",
        ".gemini/settings.json",
        ".codex/config.toml",
        ".memory/config.json",
        ".memory/schema/config.schema.json",
        ".memory/schema/object.schema.json",
        ".memory/schema/relation.schema.json",
        ".memory/schema/event.schema.json",
        ".memory/schema/patch.schema.json",
        ".memory/events.jsonl",
        ".memory/memory/.gitkeep",
        ".memory/relations/.gitkeep",
        "mempalace.yaml",
        ".gitignore",
        ".gitattributes",
    )


LIVE_PERSISTENT_PATHS = frozenset({".memory/events.jsonl", "mempalace.yaml"})


def receipt_owned_paths() -> tuple[str, ...]:
    """Return files ChaosEngine may replace or remove from a receipt."""
    return tuple(path for path in managed_paths() if path not in LIVE_PERSISTENT_PATHS)


def validate_live_persistent_images(images: dict[str, bytes | None]) -> None:
    """Validate project data without making its bytes receipt-owned."""
    events = images[".memory/events.jsonl"]
    if events is not None:
        try:
            for line in events.decode("utf-8").splitlines():
                if line.strip() and not isinstance(json.loads(line), dict):
                    raise ValueError("invalid Memory storage")
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ValueError("invalid Memory storage") from error
    config = images["mempalace.yaml"]
    if config is not None:
        validate_mempalace_config(config)


def host_routes_cover(stored: object) -> bool:
    """True when stored routes match current routes or only omit newly added hosts."""
    current = host_routes()
    if stored == current:
        return True
    if not isinstance(stored, dict) or not stored or not isinstance(current, dict):
        return False
    return set(stored) <= set(current) and all(stored[key] == current[key] for key in stored)


# Written on every install, including a machine with no named host CLI.
# Any client that reads AGENTS.md or the agents skill shim discovers ChaosEngine.
UNIVERSAL_ENTRY_PATHS = (
    "AGENTS.md",
    ".agents/skills/chaos-engine/SKILL.md",
    ".chaos-engine/skills/chaos-engine/SKILL.md",
)
_SKILL_POINTER_PATHS = frozenset({
    ".agents/skills/chaos-engine/SKILL.md",
    ".claude/skills/chaos-engine/SKILL.md",
    ".github/skills/chaos-engine/SKILL.md",
    GROK_ROUTER_SKILL,
    "plugins/chaos-engine/skills/chaos-engine/SKILL.md",
})
_LEGACY_SKILL_POINTER = re.compile(
    r"(?<!\.)chaos-engine/skills/chaos-engine/SKILL\.md",
    re.IGNORECASE,
)


def universal_entry_paths() -> tuple[str, ...]:
    """Files any AI client can open when no named host CLI is installed.

    ``install`` writes the first two on every project. They point at the third,
    the installed ChaosEngine skill. ``AGENTS.md`` also loads
    ``.chaos-engine/identity.md``.
    """
    return UNIVERSAL_ENTRY_PATHS


# Gemini CLI discovers this path and warns when a second chaos-engine skill exists.
LEGACY_GEMINI_HOST_ROUTE = ".gemini/skills/chaos-engine/SKILL.md"


def host_routes() -> dict[str, str]:
    return {
        "codex": ".agents/skills/chaos-engine/SKILL.md",
        "claude": ".claude/skills/chaos-engine/SKILL.md",
        "grok": "AGENTS.md",
        "antigravity": "AGENTS.md",
        "gemini": ".agents/skills/chaos-engine/SKILL.md",
        "copilot": ".github/skills/chaos-engine/SKILL.md",
    }


def created_directories(project: Path, desired: dict[str, bytes | None] | None = None) -> list[str]:
    directories: set[Path] = set()
    for relative in (tuple(r for r, v in desired.items() if v is not None) if isinstance(desired, dict) else managed_paths()):
        current = (project / relative).parent
        while current != project:
            if not current.exists() and not is_link_or_reparse(current):
                directories.add(current)
            current = current.parent
    return [
        path.relative_to(project).as_posix()
        for path in sorted(directories, key=lambda item: (len(item.parts), item.as_posix()))
    ]


def directories_for_paths(relatives: object) -> set[str]:
    directories: set[str] = set()
    if not isinstance(relatives, (list, tuple, set, frozenset)):
        return directories
    for relative in relatives:
        if not isinstance(relative, str):
            continue
        current = Path(relative).parent
        while current != Path("."):
            directories.add(current.as_posix())
            current = current.parent
    return directories


def allowed_managed_directories() -> set[str]:
    return directories_for_paths(managed_paths())


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def installed_host_token(project: Path) -> str | None:
    manifest = project / ".chaos-engine/manifest.json"
    raw = read_file(project, manifest)
    if raw is None:
        return None
    try:
        value = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError("ChaosEngine core manifest is invalid") from error
    token = value.get("hostToken") if isinstance(value, dict) else None
    if not isinstance(token, str) or ANCHOR_TOKEN.fullmatch(token) is None:
        raise ValueError("ChaosEngine core host token is invalid")
    return token


def _anchor_prefix_match(name: str) -> tuple[str, bool] | None:
    """Return ``(token, is_active)`` for legacy root or ``.chaos-engine-state`` host anchors."""
    for prefix, is_active in (
        (ACTIVE_ANCHOR_PREFIX, True),
        (REMOVING_ANCHOR_PREFIX, False),
        (STATE_ACTIVE_ANCHOR_PREFIX, True),
        (STATE_REMOVING_ANCHOR_PREFIX, False),
    ):
        if name.startswith(prefix):
            return name[len(prefix) :], is_active
    return None


def host_anchor_paths(project: Path, *, allow_unbound: bool = True) -> list[Path]:
    legacy = project / ANCHOR_NAME
    validate_path(project, legacy)
    if legacy.exists() or is_link_or_reparse(legacy):
        raise ValueError(f"ChaosEngine host anchor collision: {legacy}")
    found: list[Path] = []
    expected_token = installed_host_token(project)
    if not project.is_dir():
        return found
    scan_dirs: list[tuple[Path, tuple[str, ...]]] = [
        (project, (ACTIVE_ANCHOR_PREFIX, REMOVING_ANCHOR_PREFIX)),
    ]
    state_dir = project / STATE_ANCHOR_DIR
    if state_dir.is_dir() and not is_link_or_reparse(state_dir):
        scan_dirs.append((state_dir, (STATE_ACTIVE_ANCHOR_PREFIX, STATE_REMOVING_ANCHOR_PREFIX)))
    for base, prefixes in scan_dirs:
        for path in base.iterdir():
            token = None
            is_active = False
            for idx, prefix in enumerate(prefixes):
                if path.name.startswith(prefix):
                    token = path.name[len(prefix) :]
                    is_active = idx == 0
                    break
            if token is None:
                continue
            validate_path(project, path)
            if not ANCHOR_TOKEN.fullmatch(token) or read_file(project, path) != b"":
                raise ValueError(f"ChaosEngine host anchor collision: {path}")
            if (
                is_active
                and not allow_unbound
                and (expected_token is None or token != expected_token)
            ):
                raise ValueError(f"ChaosEngine host anchor collision: {path}")
            found.append(path)
    if len(found) > 1:
        raise ValueError("ChaosEngine host anchor collision")
    return found


def host_anchor_path(project: Path, *, create: bool = False) -> Path:
    found = host_anchor_paths(project)
    if found:
        return found[0]
    if not create:
        raise ValueError("ChaosEngine host anchor is missing")
    token = installed_host_token(project)
    if token is None:
        token = secrets.token_hex(32)
    state_dir = project / STATE_ANCHOR_DIR
    validate_path(project, state_dir)
    state_dir.mkdir(parents=True, exist_ok=True)
    path = state_dir / f"{STATE_ACTIVE_ANCHOR_PREFIX}{token}"
    validate_path(project, path)
    try:
        descriptor = os.open(
            path,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0),
            0o600,
        )
    except FileExistsError as error:
        raise ValueError(f"ChaosEngine host anchor collision: {path}") from error
    os.close(descriptor)
    return path


def host_anchor(project: Path, *, create: bool = False) -> bytes:
    path = host_anchor_path(project, create=create)
    match = _anchor_prefix_match(path.name)
    if match is not None:
        return bytes.fromhex(match[0])
    raise ValueError("ChaosEngine host anchor is invalid")


def anchor_token(path: Path) -> str:
    match = _anchor_prefix_match(path.name)
    if match is not None and ANCHOR_TOKEN.fullmatch(match[0]):
        return match[0]
    raise ValueError("ChaosEngine host anchor is invalid")


def move_anchor(project: Path, source: Path, prefix: str) -> Path:
    token = anchor_token(source)
    if source.parent.name == STATE_ANCHOR_DIR:
        mapped = STATE_REMOVING_ANCHOR_PREFIX if prefix in (REMOVING_ANCHOR_PREFIX, STATE_REMOVING_ANCHOR_PREFIX) else STATE_ACTIVE_ANCHOR_PREFIX
        destination = source.parent / f"{mapped}{token}"
    else:
        destination = project / f"{prefix}{token}"
    validate_path(project, destination)
    if destination.exists() or is_link_or_reparse(destination):
        raise ValueError(f"ChaosEngine host anchor collision: {destination}")
    source.replace(destination)
    if read_file(project, destination) != b"":
        raise ValueError("ChaosEngine host anchor is invalid")
    return destination


def authenticate(project: Path, purpose: str, payload: bytes) -> str:
    return hmac.new(host_anchor(project), purpose.encode() + b"\0" + payload, hashlib.sha256).hexdigest()


def transaction_auth(project: Path, purpose: str, payload: bytes) -> bytes:
    return (f"chaos-engine-{purpose}-v1:" + authenticate(project, purpose, payload) + "\n").encode()


def expected_claim_path(project: Path, base: Path, purpose: str, payload: bytes) -> Path:
    token = authenticate(project, purpose, payload)
    return base.with_name(f"{base.name}.{token}")


def ensure_claim(project: Path, base: Path, purpose: str, payload: bytes) -> Path:
    claim = expected_claim_path(project, base, purpose, payload)
    validate_path(project, base)
    candidates = [path for path in base.parent.glob(f"{base.name}.*")]
    if base.exists() or is_link_or_reparse(base) or any(path != claim for path in candidates):
        raise ValueError(f"ChaosEngine transaction claim collision: {base}")
    current = read_file(project, claim)
    if current == b"":
        return claim
    if current is not None or is_link_or_reparse(claim):
        raise ValueError(f"ChaosEngine transaction claim collision: {claim}")
    descriptor = os.open(
        claim,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0),
        0o600,
    )
    os.close(descriptor)
    return claim


def validate_path(project: Path, path: Path) -> None:
    current = path
    while current != project:
        if is_link_or_reparse(current):
            raise ValueError(f"ChaosEngine host path is a link or reparse point: {current}")
        parent = current.parent
        if parent == current:
            raise ValueError(f"ChaosEngine host path escapes the project: {path}")
        current = parent
    if is_link_or_reparse(project):
        raise ValueError(f"ChaosEngine host path escapes the project: {path}")


def read_file(project: Path, path: Path) -> bytes | None:
    validate_path(project, path)
    if not path.exists():
        return None
    if not path.is_file():
        raise ValueError(f"ChaosEngine host path is not a file: {path}")
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags)
    with os.fdopen(descriptor, "rb") as stream:
        opened = os.fstat(stream.fileno())
        named = os.stat(path, follow_symlinks=False)
        if not stat.S_ISREG(opened.st_mode) or (opened.st_dev, opened.st_ino) != (
            named.st_dev,
            named.st_ino,
        ):
            raise ValueError(f"ChaosEngine host path changed during read: {path}")
        return stream.read()


MERGE_HANDOFF_RELATIVE = ".chaos-engine-state/merge-handoff.md"
_merge_handoffs: list[dict[str, str]] = []


def consume_merge_handoffs() -> list[dict[str, str]]:
    items = list(_merge_handoffs)
    _merge_handoffs.clear()
    return items


def _note_merge_handoff(relative: str, reason: str, desired: str) -> None:
    _merge_handoffs.append(
        {"path": relative, "reason": reason, "desired": desired}
    )


def _normalized_owned_span(block: str, start: str, end: str) -> str | None:
    if block.count(start) != 1 or block.count(end) != 1:
        return None
    begin = block.index(start)
    finish = block.index(end, begin)
    if finish < begin:
        return None
    return block[begin : finish + len(end)].replace("\r\n", "\n")


def _is_current_or_recognized_legacy_owned_span(
    interior: str, start: str, end: str, desired_block: str
) -> bool:
    """True when the owned span is current or a fingerprint-recognized CE legacy."""
    current = _normalized_owned_span(desired_block, start, end)
    if current is not None and interior == current:
        return True
    if start == START and end == END:
        folded = interior.casefold()
        # Either fingerprint is an owned ChaosEngine block, including the
        # pre-overlay `chaos-engine/...` spelling. Owner text outside the
        # markers stays. A marker pair with neither fingerprint is a handoff.
        return (
            ".chaos-engine/" in folded
            or "before every task, follow the canonical" in folded
            or "chaos-engine/skills/chaos-engine/skill.md" in folded
            or "chaos-engine/identity.md" in folded
            or "[agents.md](../agents.md)" in folded
        )
    if start == GITIGNORE_START and end == GITIGNORE_END:
        return (
            ".chaos-engine-runtime/" in interior
            and ".chaos-engine-state/" in interior
        )
    if start == GITATTRIBUTES_START and end == GITATTRIBUTES_END:
        return ".chaos-engine/** text eol=lf" in interior
    return False


def _instruction_placement(placement: str | None) -> str:
    chosen = placement or os.environ.get("CHAOS_ENGINE_INSTRUCTIONS_PLACEMENT", "top")
    return chosen if chosen in {"top", "bottom"} else "top"


def _split_instruction_preamble(text: str) -> tuple[str, str]:
    """BOM and a leading YAML front-matter block stay ahead of the CE block."""
    preamble = ""
    rest = text
    if rest.startswith("\ufeff"):
        preamble = "\ufeff"
        rest = rest[1:]
    if rest.startswith("---\n") or rest.startswith("---\r\n"):
        newline = "\r\n" if rest.startswith("---\r\n") else "\n"
        close = f"{newline}---{newline}"
        end = rest.find(close, 3)
        if end != -1:
            cut = end + len(close)
            preamble += rest[:cut]
            rest = rest[cut:]
    return preamble, rest


def _render_instruction_block(existing: str, instruction: str) -> str:
    block = instruction if instruction.endswith("\n") else instruction + "\n"
    if "\r\n" in existing:
        block = block.replace("\r\n", "\n").replace("\n", "\r\n")
    return block


def _insert_instruction_top(existing: str, instruction: str) -> str:
    preamble, rest = _split_instruction_preamble(existing)
    return preamble + _render_instruction_block(existing, instruction) + rest


def _owned_span_end(existing: str, instruction: str) -> tuple[int, int] | None:
    """Return the owned span bounds, or None when the file must be left alone."""
    begin = existing.index(START)
    finish = existing.index(END, begin)
    if finish < begin:
        return None
    span_end = finish + len(END)
    interior = existing[begin:span_end].replace("\r\n", "\n")
    if not _is_current_or_recognized_legacy_owned_span(interior, START, END, instruction):
        return None
    if span_end < len(existing) and existing[span_end] == "\r":
        span_end += 1
    if span_end < len(existing) and existing[span_end] == "\n":
        span_end += 1
    return begin, span_end


