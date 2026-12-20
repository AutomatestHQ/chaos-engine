from __future__ import annotations
def known_package_equal_hook(project: Path, relative: str, current: bytes) -> bool:
    """Accept exact plugin hooks that match core, backup, or package copies."""
    name = Path(relative).name
    if name not in PACKAGE_HOOK_FILES:
        return False
    for candidate in (
        project / ".chaos-engine/hooks" / name,
        project / ".chaos-engine.backup/hooks" / name,
        Path(__file__).resolve().parents[1] / "hooks" / name,
    ):
        try:
            if candidate.is_file() and candidate.read_bytes() == current:
                return True
        except OSError:
            continue
    return False


def known_legacy_guard(project: Path, current: bytes) -> bool:
    """Accept only an exact installed-core or package-equal guard plugin copy."""
    return known_package_equal_hook(
        project, "plugins/chaos-engine/hooks/guard.py", current
    )


def role_adapter_desired(relative: str, *, legacy: bool = False, pre_ccbp: bool = False) -> bytes | None:
    """Return the candidate fully-owned role adapter bytes for one managed path.

    Role adapters load the ~2 KB delegate card, not the full router (#6176).
    ``legacy=True`` renders the pre-#6176 router-loading image for upgrades.
    ``pre_ccbp=True`` renders the pre-#1043 image without Claude hardening keys.
    """
    roles = {
        "orchestrator": (
            "Orchestrator",
            "Own planning, architecture, synthesis, and final verification.",
        ),
        "implementer": (
            "Implementer",
            "Implement one bounded specification before consolidated validation. "
            "On this implementation path load Caveman + Ponytail at ultra "
            "(unless installed with --without-caveman/--without-ponytail/--without-icm-architect).",
        ),
        "reviewer": (
            "Reviewer",
            "Perform an independent read-only adversarial review; never edit.",
        ),
        "tester": (
            "Tester",
            "Reproduce behavior and produce regression and acceptance evidence.",
        ),
        "mechanical-helper": (
            "Mechanical helper",
            "Perform deterministic reversible spec-exact work; stop on ambiguity.",
        ),
        "scout": (
            "Scout",
            "Taint-isolated web-only Deep Research Scout; web search/fetch only, zero shell, filesystem, or MCP access.",
        ),
    }
    match = re.fullmatch(
        r"\.(claude|codex|grok)/agents/chaos-engine-([a-z-]+)\.(md|toml)", relative
    )
    if match is None:
        return None
    host, role, kind = match.groups()
    if host == "grok" and role != "scout":
        return None
    named = roles.get(role)
    if named is None:
        return None
    title, responsibility = named
    # #7434: prefer source-tree references so unbootstrapped worktrees resolve
    # policy; overlay paths remain the post-bootstrap fallback for consumers.
    process_owner = (
        " In orchestrated mode also load `chaos-engine/references/process-owner-scrum-master.md` "
        "(fallback: `.chaos-engine/references/process-owner-scrum-master.md`)."
        if role == "orchestrator"
        else ""
    )
    if legacy:
        card = (
            "`chaos-engine/skills/chaos-engine/SKILL.md` "
            "(fallback: `.chaos-engine/skills/chaos-engine/SKILL.md`)"
        )
    else:
        card = (
            "`chaos-engine/references/delegate-card.md` "
            "(fallback: `.chaos-engine/references/delegate-card.md`)"
        )
    roles_path = (
        f"`chaos-engine/references/roles.md#{role}` "
        f"(fallback: `.chaos-engine/references/roles.md#{role}`)"
    )
    body = (
        f"Load {card} and follow the "
        f"{title} role at {roles_path}."
        f"{process_owner} {responsibility}"
    )
    if host in {"claude", "grok"} and kind == "md":
        hardened = host == "claude" and not (legacy or pre_ccbp)
        if role == "scout":
            mcp = "mcpServers: []\nomitClaudeMd: true\npermissionMode: plan\n" if hardened else "mcpInheritance: none\n"
            return (
                f"---\nname: chaos-engine-{role}\ndescription: {responsibility}\n"
                "tools: WebSearch, WebFetch, web_search, web_fetch\n"
                "disallowedTools: Bash, Read, Write, Edit, Glob, Grep, Agent, Task, run_terminal_cmd, run_terminal_command, read_file, search_replace, write, grep, list_dir, task\n"
                f"{mcp}---\n\n{body}\n"
            ).encode()
        tools = (
            "Read, Grep, Glob, Bash"
            if role == "reviewer"
            else "Read, Grep, Glob, Bash, Write, Edit"
        )
        extra = ""
        if hardened and role in {"reviewer", "mechanical-helper"}:
            extra = "omitClaudeMd: true\n" + ("permissionMode: plan\n" if role == "reviewer" else "")
        return (
            f"---\nname: chaos-engine-{role}\ndescription: {responsibility}\n"
            f"tools: {tools}\n{extra}---\n\n{body}\n"
        ).encode()
    if host == "codex" and kind == "toml":
        sandbox = 'sandbox_mode = "read-only"\n' if role in {"reviewer", "scout"} else ""
        return (
            f'name = "chaos-engine-{role}"\n'
            f"description = {json.dumps(responsibility)}\n"
            f"developer_instructions = {json.dumps(body)}\n"
            f"{sandbox}"
        ).encode()
    return None


def created_file_residue(original: bytes | None, residue: bytes | None) -> bytes | None:
    """Keep a file ChaosEngine created absent on uninstall when only an empty skeleton remains (#6407)."""
    if original is not None or residue is None:
        return residue
    if not residue.strip():
        return None
    try:
        document = json.loads(residue)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return residue
    return None if isinstance(document, dict) and not any(document.values()) else residue


def _recognized_marker_residue(observed: bytes) -> bytes | None:
    """User bytes outside one owned marker, or None when the file is not that shape.

    A current or legacy ChaosEngine interior is owned. Text outside the markers
    is the residue an upgrade merges back. A foreign interior is not residue.
    """
    try:
        existing = observed.decode("utf-8")
    except UnicodeDecodeError:
        return None
    if existing.count(START) != 1 or existing.count(END) != 1:
        return None
    begin = existing.index(START)
    finish = existing.index(END, begin) + len(END)
    interior = existing[begin:finish].replace("\r\n", "\n")
    if not _is_current_or_recognized_legacy_owned_span(interior, START, END, instruction_block()):
        return None
    if finish < len(existing) and existing[finish] == "\r":
        finish += 1
    if finish < len(existing) and existing[finish] == "\n":
        finish += 1
    return (existing[:begin] + existing[finish:]).encode()


def _obsolete_skill_shim(relative: str, observed: bytes | None) -> bool:
    """True for a short managed shim that still points at the source tree.

    A pasted router body is not a shim. Foreign text that never names the
    source-tree skill stays drift.
    """
    if relative not in _SKILL_POINTER_PATHS or not isinstance(observed, bytes):
        return False
    if len(observed) > 4000:
        return False
    try:
        text = observed.decode("utf-8")
    except UnicodeDecodeError:
        return False
    if "measure thrice, cut once" in text.casefold():
        return False
    return _LEGACY_SKILL_POINTER.search(text) is not None


def upgrade_before_images(
    project: Path,
    before: dict[str, bytes | None],
    after: dict[str, bytes | None],
    current: dict[str, bytes | None],
    *,
    keep_edits: bool = False,
    kept_edited: list[str] | None = None,
) -> dict[str, bytes | None]:
    """Classify authenticated legacy images and retain only their foreign residue."""
    validate_live_persistent_images(current)
    restored = dict(before)
    for relative in managed_paths():
        observed = current[relative]
        if relative in LIVE_PERSISTENT_PATHS:
            restored[relative] = observed
            continue
        if relative == ".mcp.json" and observed is not None:
            restored[relative] = created_file_residue(before[relative], strip_known_json_ownership(
                observed, before[relative], after[relative], label="MCP"
            ))
            continue
        if relative == ".gemini/settings.json" and observed is not None:
            stripped = strip_known_json_ownership(
                observed, before[relative], after[relative], label="Gemini"
            )
            restored[relative] = created_file_residue(before[relative], without_chaos_hooks(stripped, "Gemini"))
            continue
        if relative == ".codex/config.toml" and observed is not None:
            restored[relative] = created_file_residue(before[relative], strip_known_codex_ownership(
                observed, before[relative], after[relative]
            ))
            continue
        if observed in (before[relative], after[relative]):
            continue
        if relative == ".gitignore" and observed is not None:
            restored[relative] = strip_owned_text_block(
                observed,
                after[relative],
                GITIGNORE_START,
                GITIGNORE_END,
                "gitignore",
                (gitignore_content(None),),
            )
            continue
        if relative == ".agents/skills/README.md":
            if keep_edits and observed is not None and observed not in (before[relative], after[relative]):
                if kept_edited is not None:
                    kept_edited.append(relative)
            restored[relative] = observed
            continue
        if relative in PACKAGE_HOOK_PATHS:
            if not isinstance(observed, bytes) or not known_package_equal_hook(
                project, relative, observed
            ):
                if keep_edits:
                    if kept_edited is not None:
                        kept_edited.append(relative)
                    restored[relative] = observed
                    continue
                raise ValueError(
                    f"ChaosEngine host adapter drift detected: {relative}"
                )
            continue
        if relative in ROLE_ADAPTER_PATHS:
            desired = role_adapter_desired(relative)
            legacy = role_adapter_desired(relative, legacy=True)
            prior = role_adapter_desired(relative, pre_ccbp=True)
            if isinstance(observed, bytes) and observed in {desired, legacy, prior} - {None}:
                continue
            if keep_edits:
                if kept_edited is not None:
                    kept_edited.append(relative)
                restored[relative] = observed
                continue
            raise ValueError(
                f"ChaosEngine host adapter drift detected: {relative}"
            )
        if relative in {
            ".codex/hooks.json",
            ".grok/hooks/lifecycle.json",
            ".claude/settings.json",
        }:
            label = {
                ".codex/hooks.json": "Codex",
                ".grok/hooks/lifecycle.json": "Grok",
                ".claude/settings.json": "Claude",
            }[relative]
            restored[relative] = without_chaos_hooks(observed, label)
            continue
        if relative in MARKER_POLICY_FILES and isinstance(observed, bytes):
            residue = _recognized_marker_residue(observed)
            if residue is not None:
                restored[relative] = residue
                continue
        if _obsolete_skill_shim(relative, observed):
            continue
        if keep_edits and observed is not None:
            if kept_edited is not None:
                kept_edited.append(relative)
            restored[relative] = observed
            continue
        raise ValueError(f"ChaosEngine host adapter drift detected: {relative}")
    return restored


def preflight(project: Path, *, keep_edits: bool = False) -> dict[str, object]:
    """Authenticate and snapshot an installed host before an installer swaps cores."""
    project = project.resolve()
    receipt, raw = read_receipt(project)
    if receipt["phase"] != "installed":
        raise ValueError("ChaosEngine host installation recovery is required")
    before = decode_images(receipt["before"], nullable=True)
    after = decode_images(receipt["after"], nullable=True)
    current = current_images(project)
    kept_edited: list[str] = []
    restored = upgrade_before_images(
        project, before, after, current, keep_edits=keep_edits, kept_edited=kept_edited
    )
    # A retired path may still be in an older receipt. The snapshot is the live inventory.
    restored = {relative: restored[relative] for relative in managed_paths()}
    return {
        "receipt": receipt,
        "raw": raw,
        "images": current,
        "before": restored,
        "keptEdited": kept_edited,
    }


def retired_receipt_paths(previous_after: dict[str, bytes | None]) -> tuple[str, ...]:
    """Receipt paths this install no longer ships.

    Live memory files stay. A path still in ``managed_paths`` is reconciled,
    not deleted here. Only bytes are removable; a recorded absence is not.
    """
    managed = frozenset(managed_paths())
    found: list[str] = []
    for relative, content in previous_after.items():
        if not isinstance(relative, str) or not isinstance(content, bytes):
            continue
        if relative in managed or relative in LIVE_PERSISTENT_PATHS:
            continue
        try:
            receipt_image_key(relative)
        except ValueError:
            continue
        found.append(relative)
    return tuple(found)


def remove_retired_receipt_files(
    project: Path,
    previous_after: dict[str, bytes | None],
    removed: list[tuple[str, bytes]],
    *,
    kept_edited: list[str] | None = None,
) -> None:
    """Unlink a retired path only when the file still matches the previous receipt."""
    for relative in retired_receipt_paths(previous_after):
        import runtime.user_overlay as user_overlay

        if user_overlay.is_overlay_relative(project, relative):
            continue
        path = project / relative
        if path.is_dir():
            continue
        current = read_file(project, path)
        expected = previous_after[relative]
        if not isinstance(expected, bytes) or current is None:
            continue
        if current != expected:
            if kept_edited is not None:
                kept_edited.append(relative)
            continue
        atomic_remove(project, path, current)
        removed.append((relative, current))


def restore_retired_receipt_files(project: Path, removed: list[tuple[str, bytes]]) -> None:
    """Put back files removed in this upgrade attempt. Leave a path that reappeared."""
    for relative, content in reversed(removed):
        path = project / relative
        if read_file(project, path) is not None:
            continue
        atomic_write(project, path, content, None)


_TEXT_SUFFIXES = frozenset({".md", ".json", ".toml", ".yaml", ".yml", ".txt", ".sh", ".ps1", ".py", ".js", ".gitignore"})


def _images_match(relative: str, current: bytes | None, expected: bytes | None) -> bool:
    if current == expected:
        return True
    if current is None or expected is None:
        return False
    name = relative.rsplit("/", 1)[-1].casefold()
    is_text = any(name.endswith(sfx) for sfx in _TEXT_SUFFIXES) or (b"\0" not in current and b"\0" not in expected)
    if not is_text:
        return False
    return current.replace(b"\r\n", b"\n") == expected.replace(b"\r\n", b"\n")


def reconcile(  # noqa: MC0001 - one ordered pass retains rollback images for every host.
    project: Path,
    desired: dict[str, bytes | None],
    allowed: tuple[dict[str, bytes | None], ...],
) -> None:
    snapshots = current_images(project)
    validate_live_persistent_images(snapshots)
    for relative, current in snapshots.items():
        if relative in LIVE_PERSISTENT_PATHS:
            continue
        if not any(_images_match(relative, current, candidate[relative]) for candidate in allowed):
            raise ValueError(f"ChaosEngine host adapter drift detected: {relative}")
    changed: list[tuple[str, bytes | None, bytes | None]] = []
    try:
        for relative in managed_paths():
            current = read_file(project, project / relative)
            wanted = desired[relative]
            if (
                relative in LIVE_PERSISTENT_PATHS
                and current is not None
                and not (current == b"" and wanted is None)
            ):
                continue
            if current == wanted:
                continue
            if wanted is None:
                if current is None:
                    continue
                atomic_remove(project, project / relative, current)
            else:
                atomic_write(project, project / relative, wanted, current)
            changed.append((relative, current, wanted))
    except BaseException as mutation_error:
        rollback_errors: list[BaseException] = []
        for relative, prior, published in reversed(changed):
            path = project / relative
            current = read_file(project, path)
            if current != published:
                rollback_errors.append(
                    ValueError(f"ChaosEngine host path changed during rollback: {path}")
                )
                continue
            try:
                if prior is None:
                    if current is not None:
                        atomic_remove(project, path, current)
                elif current != prior:
                    atomic_write(project, path, prior, current)
            except BaseException as rollback_error:
                rollback_errors.append(rollback_error)
        if rollback_errors:
            raise rollback_errors[0] from mutation_error
        raise


def _stamp_exact_rollback_fields(
    project: Path,
    receipt: dict[str, object],
    *,
    upgrade_snapshot: dict[str, object] | None,
    rollback_account_receipt: bytes | None,
    rollback_mempalace_state: dict[str, object] | None,
) -> None:
    """Keep an exact prior host receipt when a drifted receipt is rebound.

    Quarantine removes the live receipt before rebind (#6126). The snapshot
    captured before unlink is the only authenticated rollback image.
    """
    if isinstance(upgrade_snapshot, dict):
        snapshot_raw = upgrade_snapshot.get("raw")
        if isinstance(snapshot_raw, bytes):
            try:
                previous = rollback_base_receipt(project, snapshot_raw)
            except ValueError:
                previous = None
            if previous is not None:
                receipt[ROLLBACK_PREVIOUS_RECEIPT] = base64.b64encode(previous).decode("ascii")
    if ROLLBACK_PREVIOUS_RECEIPT not in receipt:
        return
    if rollback_account_receipt is not None:
        try:
            account_receipt = json.loads(rollback_account_receipt.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ValueError("ChaosEngine account rollback receipt is invalid") from error
        if (
            not isinstance(account_receipt, dict)
            or account_receipt.get("schemaVersion") != 2
            or not isinstance(account_receipt.get("components"), dict)
            or not isinstance(account_receipt.get("commands"), dict)
        ):
            raise ValueError("ChaosEngine account rollback receipt is invalid")
        receipt[ROLLBACK_PREVIOUS_ACCOUNT_RECEIPT] = base64.b64encode(
            rollback_account_receipt
        ).decode("ascii")
    if rollback_mempalace_state is not None:
        receipt[ROLLBACK_PREVIOUS_MEMPALACE_STATE] = validate_rollback_mempalace_state(
            rollback_mempalace_state
        )


def _attach_account_rollback_receipt(
    next_receipt: dict[str, object], rollback_account_receipt: bytes
) -> None:
    """Validate and stamp ROLLBACK_PREVIOUS_ACCOUNT_RECEIPT on an upgrade receipt."""
    try:
        account_receipt = json.loads(rollback_account_receipt.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError("ChaosEngine account rollback receipt is invalid") from error
    if (
        not isinstance(account_receipt, dict)
        or account_receipt.get("schemaVersion") != 2
        or not isinstance(account_receipt.get("components"), dict)
        or not isinstance(account_receipt.get("commands"), dict)
    ):
        raise ValueError("ChaosEngine account rollback receipt is invalid")
    next_receipt[ROLLBACK_PREVIOUS_ACCOUNT_RECEIPT] = base64.b64encode(
        rollback_account_receipt
    ).decode("ascii")



def _write_project_install_manifest(
    project: Path,
    *,
    core_commit: str | None,
    after: dict[str, bytes | None],
    kept_edited: list[str] | tuple[str, ...] = (),
    retired_removed: list[str] | tuple[str, ...] = (),
) -> None:
    um = _upgrade_manifest_mod()
    version = um._detect_installed_version(project / ".chaos-engine")
    entries: list[dict[str, object]] = []
    for rel, content in sorted(after.items()):
        if content is None:
            continue
        kind = "owned-file"
        if rel in MARKER_POLICY_FILES:
            kind = "merged-block"
        elif (
            rel in {".gitignore", ".gitattributes", ".mcp.json", ".gemini/settings.json", ".codex/config.toml"}
            or rel.endswith(("hooks.json", "settings.json", "lifecycle.json", "marketplace.json"))
        ):
            kind = "merged-entry"
        entries.append({
            "path": rel,
            "scope": "project",
            "kind": kind,
            "sha256": um.sha256_bytes(content),
            "ownerVersion": version,
            "fragment": None,
        })
    core_manifest = project / ".chaos-engine" / "manifest.json"
    if core_manifest.is_file() and not core_manifest.is_symlink():
        try:
            cdoc = json.loads(core_manifest.read_text(encoding="utf-8"))
            for rel, digest in sorted((cdoc.get("files") or {}).items()):
                if isinstance(rel, str) and isinstance(digest, str):
                    entries.append({
                        "path": f".chaos-engine/{rel}",
                        "scope": "project",
                        "kind": "owned-file",
                        "sha256": digest,
                        "ownerVersion": version,
                        "fragment": None,
                    })
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            pass
    um.write_install_manifest(
        um.project_manifest_path(project),
        scope="project",
        commit=core_commit or "",
        version=version,
        entries=entries,
    )
    healed = consume_healed_merges()
    if kept_edited or healed or retired_removed:
        um.write_upgrade_report(
            project,
            to_commit=core_commit or "",
            to_version=version,
            kept_edited=list(kept_edited),
            healed=healed,
            retired_removed=list(retired_removed),
        )


def _install_with_existing_receipt(
    project: Path,
    *,
    core_commit: str | None,
    capability_policy_digest: str | None,
    dependency_runtime: Path | None,
    account_commands: dict[str, str] | None,
    rollback_account_receipt: bytes | None,
    rollback_mempalace_state: dict[str, object] | None,
    maven_docker: tuple[str, str] | None,
    upgrade_snapshot: dict[str, object] | None,
    receipt_path: Path,
    install_scope: str | None = None,
    keep_edits: bool | None = None,
) -> dict[str, object]:
    """Resume or upgrade when a host receipt already exists."""
    host_anchor(project)
    receipt, raw = read_receipt(project)
    if install_scope is not None:
        receipt["installScope"] = install_scope
    effective_keep = False if keep_edits is None else bool(keep_edits)
    um = _upgrade_manifest_mod()
    legacy_synth = None
    if effective_keep and not um.project_manifest_path(project).is_file():
        legacy_synth = um.synthesize_legacy_manifest(project, scope="project")
    before = decode_images(receipt["before"], nullable=True)
    after = decode_images(receipt["after"], nullable=True)
    if receipt["phase"] == "installed":
        if upgrade_snapshot is None:
            try:
                snapshot = preflight(project, keep_edits=effective_keep)
            except ValueError as error:
                raise ValueError(
                    "ChaosEngine host adapter drift detected"
                ) from error
        else:
            snapshot = upgrade_snapshot
        kept_edited = list(snapshot.get("keptEdited") or [])
        snapshot_raw = snapshot.get("raw")
        snapshot_images = snapshot.get("images")
        snapshot_before = snapshot.get("before")
        if (
            snapshot_raw != raw
            or not isinstance(snapshot_images, dict)
            or not isinstance(snapshot_before, dict)
            or set(snapshot_images) != set(managed_paths())
            or set(snapshot_before) != set(managed_paths())
        ):
            raise ValueError("ChaosEngine host preflight snapshot is invalid")
        current = {relative: snapshot_images[relative] for relative in managed_paths()}
        migration_before = {relative: snapshot_before[relative] for relative in managed_paths()}
        if any(content is not None and not isinstance(content, bytes) for content in (*current.values(), *migration_before.values())):
            raise ValueError("ChaosEngine host preflight snapshot is invalid")
        desired_capability_digest = capability_policy_digest or receipt.get("capabilityPolicySha256")
        version = plugin_cache_version(core_commit)
        wanted = ensure_launch_py_after(
            desired_content(
                migration_before,
                project_name=project_identity_name(project),
                plugin_version=version,
                dependency_runtime=dependency_runtime,
                account_commands=account_commands,
                maven_docker=maven_docker,
                project=project,
                keep_edits=effective_keep,
            ),
            project=project,
            before=migration_before,
        )
        for relative in kept_edited:
            if relative in current and current[relative] is not None:
                wanted[relative] = current[relative]
        for relative in LIVE_PERSISTENT_PATHS:
            wanted[relative] = current[relative]
        receipt_before = dict(migration_before)
        receipt_after = dict(wanted)
        for relative in LIVE_PERSISTENT_PATHS:
            receipt_before[relative] = before[relative]
            receipt_after[relative] = after[relative]
        live_matches = all(
            read_file(project, project / relative) == receipt_after[relative]
            for relative in managed_paths()
        )
        directories_owned = all(
            (directory := project / relative).is_dir()
            and read_file(project, directory / DIRECTORY_MARKER)
            == directory_marker(project, receipt, relative)
            for relative in receipt_directories(receipt)
        )
        if (
            after == receipt_after
            and live_matches
            and directories_owned
            and receipt.get("coreCommit") == core_commit
            and receipt.get("capabilityPolicySha256") == desired_capability_digest
        ):
            apply_hook_receipt(receipt, after, receipt_after)
            write_receipt(project, receipt, raw)
            with contextlib.suppress(OSError):
                write_hook_python_pointer(project, managed_python_for(dependency_runtime, account_commands))
            write_merge_handoff(project, _handoff_doctor_command())
            _write_project_install_manifest(project, core_commit=core_commit, after=receipt_after, kept_edited=kept_edited)
            return receipt
        next_receipt = dict(receipt)
        next_receipt[ROLLBACK_PREVIOUS_RECEIPT] = base64.b64encode(
            rollback_base_receipt(project, snapshot_raw)
        ).decode("ascii")
        if rollback_account_receipt is not None:
            _attach_account_rollback_receipt(next_receipt, rollback_account_receipt)
        if rollback_mempalace_state is not None:
            next_receipt[ROLLBACK_PREVIOUS_MEMPALACE_STATE] = (
                validate_rollback_mempalace_state(rollback_mempalace_state)
            )
        next_receipt["phase"] = "installing"
        next_receipt["coreCommit"] = core_commit
        if desired_capability_digest is not None:
            next_receipt["capabilityPolicySha256"] = desired_capability_digest
        next_receipt["before"] = encode_images(receipt_before)
        next_receipt["after"] = encode_images(receipt_after)
        apply_hook_receipt(next_receipt, after, receipt_after)
        new_directories = created_directories(project, wanted)
        recorded_paths = set(receipt_before) | set(receipt_after)
        allowed_dirs = allowed_managed_directories() | directories_for_paths(recorded_paths)
        next_receipt["createdDirectories"] = sorted(
            (set(receipt_directories(receipt)) | set(new_directories)) & allowed_dirs,
            key=lambda item: (len(Path(item).parts), item),
        )
        next_raw = write_receipt(project, next_receipt, raw)
        retired_removed: list[tuple[str, bytes]] = []
        if isinstance(legacy_synth, dict) and effective_keep:
            managed_now = set(managed_paths())
            for item in legacy_synth.get("entries") or ():
                if not isinstance(item, dict) or not item.get("path"):
                    continue
                rel = str(item["path"])
                if rel.startswith(".chaos-engine/") or rel in managed_now or rel in kept_edited or rel in after:
                    continue
                target = project / rel
                if target.is_file() and not is_link_or_reparse(target) and item.get("sha256"):
                    try:
                        if um.sha256_bytes(target.read_bytes()) != item.get("sha256"):
                            kept_edited.append(rel)
                    except OSError:
                        pass
        try:
            prepare_created_directories(project, next_receipt)
            remove_retired_receipt_files(project, after, retired_removed, kept_edited=kept_edited)
            reconcile(project, wanted, (current, wanted))
            next_receipt["phase"] = "installed"
            if kept_edited:
                next_receipt["keptEdited"] = kept_edited
            write_receipt(project, next_receipt, next_raw)
            with contextlib.suppress(OSError):
                write_hook_python_pointer(project, managed_python_for(dependency_runtime, account_commands))
            write_merge_handoff(project, _handoff_doctor_command())
            _record_grok_and_identity(next_receipt, project)
            _write_project_install_manifest(
                project,
                core_commit=core_commit,
                after=receipt_after,
                kept_edited=kept_edited,
                retired_removed=[rel for rel, _b in retired_removed],
            )
            return next_receipt
        except BaseException:
            restore_retired_receipt_files(project, retired_removed)
            reconcile(project, current, (current, wanted))
            if new_directories:
                cleanup_receipt = dict(next_receipt)
                cleanup_receipt["createdDirectories"] = new_directories
                remove_created_directories(project, cleanup_receipt)
            atomic_write(project, receipt_path, raw, read_file(project, receipt_path))
            raise
    prepare_created_directories(project, receipt)
    reconcile(project, after, (before, after))
    receipt["phase"] = "installed"
    write_receipt(project, receipt, raw)
    with contextlib.suppress(OSError):
        write_hook_python_pointer(project, managed_python_for(dependency_runtime, account_commands))
    write_merge_handoff(project, _handoff_doctor_command())
    _record_grok_and_identity(receipt, project)
    _write_project_install_manifest(project, core_commit=core_commit, after=after)
    return receipt



def install(
    project: Path,
    core_commit: str | None = None,
    capability_policy_digest: str | None = None,
    dependency_runtime: Path | None = None,
    account_commands: dict[str, str] | None = None,
    rollback_account_receipt: bytes | None = None,
    rollback_mempalace_state: dict[str, object] | None = None,
    maven_docker: tuple[str, str] | None = None,
    upgrade_snapshot: dict[str, object] | None = None,
    install_scope: str | None = None,
    keep_edits: bool | None = None,
) -> dict[str, object]:
    project = project.resolve()
    consume_merge_handoffs()
    consume_healed_merges()
    if capability_policy_digest is not None and re.fullmatch(r"[0-9a-f]{64}", capability_policy_digest) is None:
        raise ValueError("ChaosEngine capability policy digest is invalid")
    receipt_path = project / RECEIPT_NAME
    receipt_exists = receipt_path.exists() or is_link_or_reparse(receipt_path)
    existing_anchors = host_anchor_paths(project, allow_unbound=receipt_exists)
    anchor_existed = bool(existing_anchors)
    canonical = project / ".chaos-engine/skills/chaos-engine/SKILL.md"
    if not canonical.is_file() or is_link_or_reparse(canonical):
        raise ValueError(f"installed ChaosEngine skill is missing: {canonical}")
    validate_path(project, receipt_path)
    if receipt_path.exists() or is_link_or_reparse(receipt_path):
        return _install_with_existing_receipt(
            project,
            core_commit=core_commit,
            capability_policy_digest=capability_policy_digest,
            dependency_runtime=dependency_runtime,
            account_commands=account_commands,
            rollback_account_receipt=rollback_account_receipt,
            rollback_mempalace_state=rollback_mempalace_state,
            maven_docker=maven_docker,
            upgrade_snapshot=upgrade_snapshot,
            receipt_path=receipt_path,
            install_scope=install_scope,
            keep_edits=keep_edits,
        )

    before = current_images(project)
    version = plugin_cache_version(core_commit)
    after = ensure_launch_py_after(
        desired_content(
            before,
            project_name=project_identity_name(project),
            plugin_version=version,
            dependency_runtime=dependency_runtime,
            account_commands=account_commands,
            maven_docker=maven_docker,
            project=project,
            keep_edits=keep_edits,
        ),
        project=project,
        before=before,
    )
    if existing_anchors and existing_anchors[0].name.startswith((REMOVING_ANCHOR_PREFIX, STATE_REMOVING_ANCHOR_PREFIX)):
        raise ValueError("ChaosEngine host removal recovery is required")
    anchor_path = host_anchor_path(project, create=True)
    receipt: dict[str, object] = {
        "schemaVersion": SCHEMA_VERSION,
        "phase": "installing",
        "hosts": host_routes(),
        "coreCommit": core_commit,
        **({"capabilityPolicySha256": capability_policy_digest} if capability_policy_digest else {}),
        "createdDirectories": created_directories(project, after),
        "directoryNonce": secrets.token_hex(16),
        "rollbackIntent": None,
        "before": encode_images(before),
        "after": encode_images(after),
        **({"installScope": install_scope} if install_scope is not None else {}),
    }
    _stamp_exact_rollback_fields(
        project,
        receipt,
        upgrade_snapshot=upgrade_snapshot,
        rollback_account_receipt=rollback_account_receipt,
        rollback_mempalace_state=rollback_mempalace_state,
    )
    apply_hook_receipt(receipt, before, after)
    raw = write_receipt(project, receipt, None)
    try:
        prepare_created_directories(project, receipt)
        reconcile(project, after, (before, after))
        receipt["phase"] = "installed"
        write_receipt(project, receipt, raw)
        with contextlib.suppress(OSError):
            write_hook_python_pointer(project, managed_python_for(dependency_runtime, account_commands))
        write_merge_handoff(project, _handoff_doctor_command())
        _record_grok_and_identity(receipt, project)
        _write_project_install_manifest(project, core_commit=core_commit, after=after)
        return receipt
    except BaseException:
        consume_merge_handoffs()
        reconcile(project, before, (before, after))
        remove_created_directories(project, receipt)
        if read_file(project, receipt_path) is not None:
            receipt_path.unlink()
        if not anchor_existed and anchor_path.exists() and read_file(project, anchor_path) == b"":
            anchor_path.unlink()
        raise


def verify(
    project: Path,
    receipt: dict[str, object] | None = None,
    core_commit: str | None = None,
) -> dict[str, object]:
    project = project.resolve()
    if receipt is None:
        receipt, _ = read_receipt(project)
    if receipt.get("phase") != "installed":
        return {"status": "recovery-required"}
    verify_created_directories(project, receipt)
    if core_commit is not None and receipt.get("coreCommit") != core_commit:
        raise ValueError("ChaosEngine host receipt does not match the installed core")
    after = decode_images(receipt.get("after"), nullable=True)
    current = current_images(project)
    validate_live_persistent_images(current)
    for relative in receipt_owned_paths():
        if not _images_match(relative, current[relative], after[relative]):
            raise ValueError(f"ChaosEngine host adapter drift detected: {relative}")
    return {
        "status": "healthy",
        "hookSourceCommit": receipt.get("coreCommit"),
        "hookHashes": receipt.get("hookHashes", {}),
        "hookTrust": receipt.get("hookTrust", "unknown"),
        "restartRequired": receipt.get("restartRequired", False),
        "changedHooks": receipt.get("changedHooks", []),
    }


def _load_grok_lean_config():
    """Load installer-owned Grok lean-config helper (optional module)."""
    import importlib.util as _ilu
    import sys as _sys

    path = Path(__file__).resolve().with_name("grok_lean_config.py")
    if not path.is_file():
        return None
    previous = _sys.dont_write_bytecode
    _sys.dont_write_bytecode = True
    try:
        mod = _ce_load_module("ce_grok_lean_config", path)
    finally:
        _sys.dont_write_bytecode = previous
    return mod


def _record_grok_and_identity(
    receipt: dict, project: Path, managed_python: Path | None = None
) -> None:
    """A raised Grok sync must not skip project identity."""
    with contextlib.suppress(Exception):
        receipt["grokLeanConfig"] = sync_grok_user_lean_config(project)
    with contextlib.suppress(Exception):
        receipt["grokUserHooks"] = sync_grok_user_hooks(
            project, managed_python=managed_python
        )
    with contextlib.suppress(Exception):
        receipt["grokUserPlugin"] = sync_grok_user_plugin(project)
    with contextlib.suppress(Exception):
        receipt["identity"] = ensure_project_identity(project)


def sync_grok_user_lean_config(
    project: Path,
    *,
    lean_skills: bool | None = None,
    uninstall: bool = False,
) -> dict[str, object]:
    """Merge or remove lean Grok user config around host install/uninstall (#5802/#5805)."""
    mod = _load_grok_lean_config()
    if mod is None:
        return {"status": "skipped", "detail": "grok_lean_config-missing"}
    if lean_skills is None:
        lean_skills = bool(mod.lean_skills_flag_enabled())
    return mod.sync_project_grok_lean(
        project,
        lean_skills=lean_skills,
        uninstall=uninstall,
    )


GROK_USER_HOOK_NAME = "chaos-engine.json"
GROK_USER_PLUGIN_NAME = "chaos-engine"


def grok_user_home(home: Path | None = None) -> Path:
    configured = os.environ.get("GROK_HOME")
    if configured:
        return Path(configured).expanduser()
    return (home if home is not None else _host_home()) / ".grok"


def grok_user_launch_path(project: Path) -> Path | None:
    """Absolute launch.py a user hook can run outside the installing repo."""
    for relative in (
        Path(".chaos-engine") / "hooks" / "launch.py",
        Path("hooks") / "launch.py",
        Path("chaos-engine") / "hooks" / "launch.py",
    ):
        candidate = project / relative
        if candidate.is_file() and not is_link_or_reparse(candidate):
            return candidate.resolve()
    return None


def grok_user_hook_command(launch: Path, *, windows: bool) -> str:
    """One interpreter, or none when this workspace already has a project launcher.

    A parent ``.chaos-engine/hooks/launch.py`` means the project hook will run.
    The user layer then exits in the shell and does not start Python (#546).
    No ``-c`` wrapper and no encoded path. A missing pinned launcher exits 0
    so an unrelated directory is not denied.
    """
    text = str(launch)
    if any(char in text for char in ("\n", "\r", '"', "'", "$")):
        raise ValueError("grok user hook path must stay quote-safe")
    if windows:
        # cmd builtin `if` is not a CreateProcess target. One `py -3` starts launch.py.
        return f'py -3 "{text}" grok PreToolUse --layer user'
    quoted = shlex.quote(text)
    command = (
        'd=$(pwd); while [ -n "$d" ] && [ ! -f "$d/.chaos-engine/hooks/launch.py" ]; do '
        'n=${d%/*}; [ "$n" = "$d" ] && break; d=$n; done; '
        '[ -n "$d" ] && [ -f "$d/.chaos-engine/hooks/launch.py" ] && exit 0; '
        f"[ -f {quoted} ] || exit 0; exec python3 {quoted} grok PreToolUse --layer user"
    )
    unresolved = grok_unresolved_env_refs(command)
    if unresolved:
        raise ValueError("grok user hook command still requires env vars: " + ", ".join(unresolved))
    return command


def grok_user_hooks_document(launch: Path, managed_python: Path | None = None) -> bytes:
    del managed_python
    handler = {
        "type": "command",
        "command": grok_user_hook_command(launch, windows=False),
        "commandWindows": grok_user_hook_command(launch, windows=True),
        "timeout": 30,
    }
    document = {"hooks": {"PreToolUse": [{"matcher": PRE_TOOL_MATCHER, "hooks": [handler]}]}}
    return (json.dumps(document, indent=2, sort_keys=True) + "\n").encode()


def sync_grok_user_hooks(
    project: Path,
    *,
    home: Path | None = None,
    managed_python: Path | None = None,
) -> dict[str, object]:
    """Merge a user-level PreToolUse guard so a non-git Grok still loads it (#276)."""
    path = grok_user_home(home) / "hooks" / GROK_USER_HOOK_NAME
    launch = grok_user_launch_path(project)
    if launch is None:
        return {"status": "skipped", "detail": "launch-missing", "path": str(path)}
    if is_link_or_reparse(path):
        return {"status": "skipped", "detail": "user-hook-path-is-link", "path": str(path)}
    before = path.read_bytes() if path.is_file() else None
    rendered = grok_user_hooks_document(launch, managed_python)
    try:
        merged = hook_content(before, rendered, "Grok user")
    except ValueError:
        return {"status": "skipped", "detail": "invalid-existing-user-hook-file", "path": str(path)}
    if merged == before:
        return {"status": "healthy", "path": str(path), "changed": False}
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{secrets.token_hex(8)}.tmp")
    try:
        temporary.write_bytes(merged)
        os.replace(temporary, path)
    finally:
        with contextlib.suppress(FileNotFoundError):
            temporary.unlink()
    return {"status": "healthy", "path": str(path), "changed": True}


def sync_grok_user_plugin(
    project: Path,
    *,
    home: Path | None = None,
    executable: str | None = None,
    which=None,
    runner=None,
) -> dict[str, object]:
    """Install the user plugin only when agent-plugins publishes plugin.json (#276)."""
    # plugins/chaos-engine is absent. agent-plugins/chaos-engine has no plugin.json.
    plugin = project / "agent-plugins" / GROK_USER_PLUGIN_NAME
    manifest = plugin / "plugin.json"
    if not manifest.is_file():
        return {"status": "skipped", "detail": "plugin-missing", "path": str(plugin)}
    find = shutil.which if which is None else which
    command = executable or find("grok")
    if not command:
        return {"status": "skipped", "detail": "grok-missing"}
    run = subprocess.run if runner is None else runner
    env = dict(os.environ)
    env["GROK_HOME"] = str(grok_user_home(home))
    extra = {"stdin": subprocess.DEVNULL} if run is subprocess.run else {}
    try:
        completed = run(
            [command, "plugin", "install", str(plugin), "--trust"],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
            env=env,
            **extra,
        )
    except (OSError, subprocess.SubprocessError) as error:
        return {"status": "skipped", "detail": f"grok-plugin-install-failed: {error}"}
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "").strip()
        return {
            "status": "skipped",
            "detail": f"grok-plugin-install-failed: {detail[:300]}",
        }
    return {"status": "healthy", "path": str(plugin), "home": env["GROK_HOME"]}


def _grok_rules_omit_agents(payload: dict) -> bool:
    rules = payload.get("rules")
    if rules is None:
        return True
    try:
        rendered = json.dumps(rules)
    except (TypeError, ValueError):
        rendered = str(rules)
    return "AGENTS.md" not in rendered


def _grok_chaos_event_loaded(payload: dict, event_name: str) -> bool:
    hooks = payload.get("hooks")
    if not isinstance(hooks, list):
        return False
    for item in hooks:
        if not isinstance(item, dict):
            continue
        if _grok_event_name(str(item.get("event") or "")) != event_name:
            continue
        if chaos_hook_command(str(item.get("target") or "")):
            return True
    return False


def _grok_event_name(value: str) -> str:
    """Normalize Grok inspect event names to the snake_case set doctor requires."""
    text = value.strip()
    if not text:
        return ""
    if "_" in text or text.islower():
        return text.casefold()
    return re.sub(r"(?<!^)(?=[A-Z])", "_", text).casefold()


def grok_runtime_status(
    project: Path, *, executable: str | None = None, runner=None
) -> dict[str, object]:
    """Verify detected Grok project trust and loaded lifecycle hooks without mutation."""
    command = executable or shutil.which("grok")
    if not command:
        return {"status": "not-detected"}
    run = subprocess.run if runner is None else runner
    extra = {"stdin": subprocess.DEVNULL} if run is subprocess.run else {}
    try:
        completed = run(
            [command, "inspect", "--json"],
            cwd=project.resolve(),
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
            **extra,
        )
    except (OSError, subprocess.SubprocessError):
        return {
            "status": "failed",
            "code": "CE_GROK_INSPECT_FAILED",
            "hooksLoaded": False,
            "detail": (
                "Grok CLI probe (`grok inspect --json`) failed; "
                "hooks did not load and runtime state is unverified."
            ),
        }
    if completed.returncode != 0:
        return {
            "status": "failed",
            "code": "CE_GROK_INSPECT_FAILED",
            "hooksLoaded": False,
            "detail": (
                f"Grok CLI probe (`grok inspect --json`) exited {completed.returncode}; "
                "hooks did not load and runtime state is unverified."
            ),
        }
    try:
        payload = json.loads(completed.stdout or "")
    except ValueError:
        payload = None
    if not isinstance(payload, dict) or not payload:
        return {
            "status": "failed",
            "code": "CE_GROK_INSPECT_FAILED",
            "hooksLoaded": False,
            "detail": (
                "Grok CLI probe (`grok inspect --json`) returned empty or invalid JSON; "
                "hooks did not load and runtime state is unverified."
            ),
        }
    if "projectRoot" in payload and payload.get("projectRoot") is None:
        loaded = _grok_chaos_event_loaded(payload, "pre_tool_use")
        if loaded:
            detail = (
                "Grok has no projectRoot for this directory (for example, a non-git or "
                "OpenBot workspace), so project hooks cannot bind. "
                "A ChaosEngine PreToolUse hook is loaded."
            )
        else:
            detail = (
                "Grok has no projectRoot for this directory (for example, a non-git or "
                "OpenBot workspace), so Grok project hooks cannot bind and did not load."
            )
        if _grok_rules_omit_agents(payload):
            detail += " rules were not loaded."
        return {
            "status": "failed",
            "code": "CE_GROK_PROJECT_UNBOUND",
            "projectRoot": None,
            "hooksLoaded": loaded,
            "detail": detail,
        }
    recovery = (
        "Run `grok inspect --json` from the project. If projectTrusted is false, "
        "review the project then run `/hooks-trust`; reload hooks and rerun doctor."
    )
    if payload.get("projectTrusted") is not True:
        return {"status": "sync-advisory", "detail": recovery}
    hooks = payload.get("hooks")
    loaded: set[str] = set()
    if isinstance(hooks, list):
        for item in hooks:
            if not isinstance(item, dict):
                continue
            if not chaos_hook_command(str(item.get("target") or "")):
                continue
            event = _grok_event_name(str(item.get("event") or ""))
            if event:
                loaded.add(event)
    required = {
        "session_start", "subagent_start", "user_prompt_submit", "pre_tool_use", "post_tool_use",
        "post_tool_use_failure", "stop", "subagent_stop", "session_end",
    }
    missing = sorted(required - loaded)
    if missing:
        advisory: dict[str, object] = {
            "status": "sync-advisory",
            "detail": (
                "Grok project is trusted. Loaded hooks are missing: "
                + ", ".join(missing)
                + ". Reinstall the host adapter and reload hooks."
            ),
        }
        if hooks == []:
            advisory["hooks"] = []
            advisory["hooksLoaded"] = False
        return advisory
    result: dict[str, object] = {"status": "healthy"}
    lean = _load_grok_lean_config()
    if lean is not None:
        compat = lean.doctor_lean_compat(project, heal=True)
        if isinstance(compat, dict) and compat.get("status") == "sync-advisory":
            result = {
                "status": "sync-advisory",
                "detail": compat.get("fixNext") or compat.get("detail") or recovery,
                "leanCompat": compat,
            }
        else:
            result["leanCompat"] = compat
        dedupe = lean.doctor_grok_skill_dedupe(
            project, executable=command, runner=run
        )
        if isinstance(dedupe, dict):
            result["skillDedupe"] = dedupe
            if dedupe.get("status") == "sync-advisory" and result.get("status") == "healthy":
                result = {
                    "status": "sync-advisory",
                    "detail": dedupe.get("fixNext") or dedupe.get("detail"),
                    "leanCompat": result.get("leanCompat"),
                    "skillDedupe": dedupe,
                }
    return result  # type: ignore[return-value]


_CODEX_HOOKS_DOC = "https://learn.chatgpt.com/docs/hooks"


def _codex_features_hooks_disabled(text: str) -> bool:
    """True when a Codex config turns hooks off. Official key is ``hooks``."""
    in_features = False
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            in_features = line == "[features]"
            continue
        if not in_features or "=" not in line:
            continue
        key, value = (part.strip() for part in line.split("=", 1))
        if key in {"hooks", "codex_hooks"} and value.casefold() == "false":
            return True
    return False


def codex_hook_status(
    project: Path, *, config_texts: tuple[str, ...] | list[str] | None = None
) -> dict[str, object]:
    """Distinguish a generated Codex hook file from an enabled, trusted hook.

    Codex runs ``.codex/hooks.json`` only after the operator trusts that exact
    definition in ``/hooks``. ``[features] hooks = false`` disables every hook.
    This does not execute a hook and does not bypass that review.
    """
    path = project / ".codex" / "hooks.json"
    if not path.is_file():
        return {"status": "absent"}
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return {
            "status": "unsupported",
            "detail": (
                ".codex/hooks.json is not valid JSON. Regenerate the Codex adapter."
            ),
        }
    configured = False
    groups = document.get("hooks") if isinstance(document, dict) else None
    if isinstance(groups, dict):
        for event_groups in groups.values():
            if not isinstance(event_groups, list):
                continue
            for group in event_groups:
                handlers = group.get("hooks") if isinstance(group, dict) else None
                if not isinstance(handlers, list):
                    continue
                for handler in handlers:
                    command = handler.get("command") if isinstance(handler, dict) else None
                    if chaos_hook_command(command):
                        configured = True
    if not configured:
        return {"status": "absent"}
    if config_texts is None:
        texts: list[str] = []
        config_path = project / ".codex" / "config.toml"
        if config_path.is_file():
            try:
                texts.append(config_path.read_text(encoding="utf-8"))
            except (OSError, UnicodeError):
                pass
    else:
        texts = list(config_texts)
    if any(_codex_features_hooks_disabled(text) for text in texts):
        return {
            "status": "disabled",
            "detail": (
                "Codex hooks are turned off. Set [features] hooks = true in "
                "config.toml. See " + _CODEX_HOOKS_DOC
            ),
        }
    return {
        "status": "configured",
        "detail": (
            "Codex has ChaosEngine hooks in .codex/hooks.json. That file is not "
            "execution. Codex skips a non-managed hook until you review and trust "
            "that exact definition in /hooks. A changed hook stays skipped until "
            "trusted again. See " + _CODEX_HOOKS_DOC
        ),
    }


def snapshot(project: Path) -> dict[str, object]:
    project = project.resolve()
    receipt, raw = read_receipt(project)
    return {"receipt": receipt, "raw": raw}


def set_rollback_intent(project: Path, desired_commit: str, prior_commit: str) -> None:
    project = project.resolve()
    receipt, raw = read_receipt(project)
    wanted = {"desiredCommit": desired_commit, "priorCommit": prior_commit}
    current = receipt.get("rollbackIntent")
    if current is not None and current != wanted:
        raise ValueError("ChaosEngine host rollback intent collision")
    if current == wanted:
        return
    receipt["rollbackIntent"] = wanted
    write_receipt(project, receipt, raw)


def clear_rollback_intent(project: Path, desired_commit: str, prior_commit: str) -> None:
    project = project.resolve()
    receipt, raw = read_receipt(project)
    wanted = {"desiredCommit": desired_commit, "priorCommit": prior_commit}
    if receipt.get("rollbackIntent") != wanted:
        raise ValueError("ChaosEngine host rollback intent drift detected")
    receipt["rollbackIntent"] = None
    write_receipt(project, receipt, raw)


def restore_snapshot(project: Path, saved: dict[str, object]) -> None:
    project = project.resolve()
    previous = saved.get("receipt")
    raw = saved.get("raw")
    if not isinstance(previous, dict) or not isinstance(raw, bytes):
        raise ValueError("ChaosEngine host snapshot is invalid")
    current, current_raw = read_receipt(project)
    previous_after = decode_images(previous.get("after"), nullable=True)
    current_after = decode_images(current.get("after"), nullable=True)
    actual = saved.get("images")
    if actual is None:
        actual = previous_after
    if not isinstance(actual, dict) or set(actual) != set(managed_paths()):
        raise ValueError("ChaosEngine host snapshot is invalid")
    preflight = {relative: actual[relative] for relative in managed_paths()}
    if any(content is not None and not isinstance(content, bytes) for content in preflight.values()):
        raise ValueError("ChaosEngine host snapshot is invalid")
    reconcile(project, preflight, (current_after, preflight))
    atomic_write(project, project / RECEIPT_NAME, raw, current_raw)


def prepare_uninstall(
    project: Path,
    *,
    runner=subprocess.run,
    which=shutil.which,
) -> dict[str, object]:
    project = project.resolve()
    receipt, raw = read_receipt(project)
    before = decode_images(receipt["before"], nullable=True)
    after = decode_images(receipt["after"], nullable=True)
    if receipt["phase"] == "installed":
        verify(project, receipt)
        activation = receipt.get("clientActivation")
        removed_activation = False
        try:
            if isinstance(activation, dict):
                clients = activation.get("ownedClients")
                if not isinstance(clients, list):
                    raise ValueError("ChaosEngine client activation receipt is invalid")
                remove_client_activation(project, clients, runner=runner, which=which)
                removed_activation = True
                restore_claude_local_before(project, activation)
            receipt["clientActivationRemoved"] = removed_activation
            receipt["phase"] = "removing"
            write_receipt(project, receipt, raw)
        except BaseException:
            if removed_activation and isinstance(activation, dict):
                restore_client_activation(project, activation, runner=runner, which=which)
            raise
    elif receipt["phase"] != "removing":
        raise ValueError("ChaosEngine host installation recovery is required")
    try:
        reconcile(project, before, (before, after))
    except BaseException:
        cancel_uninstall(project, runner=runner, which=which)
        raise
    return receipt


def _remove_os_metadata(path: Path) -> None:
    for entry in path.iterdir():
        if is_os_metadata(entry) and entry.is_file() and not is_link_or_reparse(entry):
            entry.unlink()


def remove_created_directories(project: Path, receipt: dict[str, object]) -> None:
    for relative in reversed(receipt_directories(receipt)):
        path = project / relative
        marker = path / DIRECTORY_MARKER
        claim = directory_claim_path(project, receipt, relative)
        expected = directory_marker(project, receipt, relative)
        validate_path(project, path)
        if path.exists():
            if not path.is_dir():
                raise ValueError(f"ChaosEngine host directory ownership drift detected: {path}")
            marker_content = read_file(project, marker)
            claim_content = read_file(project, claim)
            if marker_content is None and claim_content is None:
                continue
            if marker_content is None and claim_content == b"" and not own_directory_entries(path):
                _remove_os_metadata(path)
                path.rmdir()
                claim.unlink()
                continue
            if marker_content != expected:
                raise ValueError(f"ChaosEngine host directory ownership drift detected: {path}")
            write_directory_claim(project, receipt, relative)
            marker.unlink()
            if not own_directory_entries(path):
                _remove_os_metadata(path)
            try:
                path.rmdir()
            except OSError as error:
                if own_directory_entries(path):
                    if relative == ".memory":
                        claim.unlink()
                        continue
                    atomic_write(project, marker, directory_marker(project, receipt, relative), None)
                    if claim.exists():
                        claim.unlink()
                    raise ValueError(
                        f"ChaosEngine host directory ownership drift detected: {path}"
                    ) from error
                raise
            claim.unlink()


def cancel_uninstall(
    project: Path,
    *,
    runner=subprocess.run,
    which=shutil.which,
) -> None:
    project = project.resolve()
    receipt, raw = read_receipt(project)
    if receipt["phase"] != "removing":
        raise ValueError("ChaosEngine host removal is not prepared")
    before = decode_images(receipt["before"], nullable=True)
    after = decode_images(receipt["after"], nullable=True)
    prepare_created_directories(project, receipt)
    reconcile(project, after, (before, after))
    activation = receipt.get("clientActivation")
    if receipt.get("clientActivationRemoved") is True and isinstance(activation, dict):
        restore_client_activation(project, activation, runner=runner, which=which)
    receipt["clientActivationRemoved"] = False
    receipt["phase"] = "installed"
    write_receipt(project, receipt, raw)
    anchor = host_anchor_path(project)
    if anchor.name.startswith((REMOVING_ANCHOR_PREFIX, STATE_REMOVING_ANCHOR_PREFIX)):
        move_anchor(project, anchor, ACTIVE_ANCHOR_PREFIX)


def _walk_receipt_blob_refs(node: object, refs: list[str], depth: int = 0) -> None:
    """Collect backup blob paths, including base64 ``rollbackPreviousReceipt`` bodies."""
    if depth > 8:
        return
    if isinstance(node, dict):
        digest = node.get("sha256")
        blob = node.get("blob")
        if (
            isinstance(digest, str)
            and isinstance(blob, str)
            and re.fullmatch(r"[0-9a-f]{64}", digest)
            and blob == f".chaos-engine-state/backups/{digest}"
            and set(node) <= {"sha256", "blob"}
        ):
            refs.append(blob)
        previous = node.get(ROLLBACK_PREVIOUS_RECEIPT)
        if isinstance(previous, str) and previous:
            try:
                nested = json.loads(base64.b64decode(previous, validate=True).decode("utf-8"))
            except (ValueError, UnicodeDecodeError, json.JSONDecodeError):
                nested = None
            if nested is not None:
                _walk_receipt_blob_refs(nested, refs, depth + 1)
        for key, value in node.items():
            if key == ROLLBACK_PREVIOUS_RECEIPT:
                continue
            _walk_receipt_blob_refs(value, refs, depth + 1)
    elif isinstance(node, list):
        for item in node:
            _walk_receipt_blob_refs(item, refs, depth + 1)


def _remove_uninstalled_receipt_blobs(project: Path, raw: bytes) -> None:
    """Delete blob files named by the on-disk receipt, then empty backup dirs."""
    refs: list[str] = []
    try:
        parsed: object = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        parsed = None
    if parsed is not None:
        _walk_receipt_blob_refs(parsed, refs)
    for relative in dict.fromkeys(refs):
        path = project / relative
        if path.is_file() and not is_link_or_reparse(path):
            path.unlink()
    backups = project / ".chaos-engine-state" / "backups"
    state = project / ".chaos-engine-state"
    for name in ("install-manifest.json", "upgrade-report.md"):
        mfile = state / name
        if (mfile.is_file() or mfile.is_symlink()) and not is_link_or_reparse(mfile):
            with contextlib.suppress(OSError):
                mfile.unlink()
    if backups.is_dir() and not is_link_or_reparse(backups) and not any(backups.iterdir()):
        backups.rmdir()
    if state.is_dir() and not is_link_or_reparse(state) and not any(state.iterdir()):
        state.rmdir()


def assert_host_removal_images(project: Path) -> None:
    project = project.resolve()
    receipt, _ = read_receipt(project)
    if receipt["phase"] != "removing":
        raise ValueError("ChaosEngine host removal is not prepared")
    before = decode_images(receipt["before"], nullable=True)
    observed = {
        relative: read_file(project, project / relative)
        for relative in before
        if relative not in LIVE_PERSISTENT_PATHS
    }
    expected = {
        relative: content for relative, content in before.items()
        if relative not in LIVE_PERSISTENT_PATHS
    }
    if observed != expected:
        raise ValueError("ChaosEngine host removal state drift detected")


def finalize_uninstall(project: Path, *, images_confirmed: bool = False) -> None:
    project = project.resolve()
    receipt_path = project / RECEIPT_NAME
    validate_path(project, receipt_path)
    if read_file(project, receipt_path) is None:
        anchors = host_anchor_paths(project)
        if len(anchors) == 1 and anchors[0].name.startswith((REMOVING_ANCHOR_PREFIX, STATE_REMOVING_ANCHOR_PREFIX)):
            anchors[0].unlink()
            return
        raise ValueError("ChaosEngine host receipt is missing or invalid")
    receipt, raw = read_receipt(project)
    if receipt["phase"] != "removing":
        raise ValueError("ChaosEngine host removal is not prepared")
    if not images_confirmed:
        assert_host_removal_images(project)
    remove_created_directories(project, receipt)
    anchor = host_anchor_path(project)
    if anchor.name.startswith((ACTIVE_ANCHOR_PREFIX, STATE_ACTIVE_ANCHOR_PREFIX)):
        anchor = move_anchor(project, anchor, REMOVING_ANCHOR_PREFIX)
    activation = receipt.get("clientActivation")
    activation_root = activation_bundle_root(activation) if isinstance(activation, dict) else None
    if activation_root is not None and activation_root.exists():
        if is_link_or_reparse(activation_root) or not activation_root.is_dir():
            raise ValueError("ChaosEngine activation marketplace collision")
        activation_plugins_from_root(activation_root, str(activation["marketplaceName"]))
        shutil.rmtree(activation_root)
    with contextlib.suppress(Exception):
        sync_grok_user_lean_config(project, uninstall=True)
    receipt_path.unlink()
    anchor.unlink()
    _remove_uninstalled_receipt_blobs(project, raw)


def uninstall(
    project: Path,
    *,
    runner=subprocess.run,
    which=shutil.which,
) -> None:
    project = project.resolve()
    receipt_path = project / RECEIPT_NAME
    if read_file(project, receipt_path) is None:
        finalize_uninstall(project)
        return
    prepare_uninstall(project, runner=runner, which=which)
    try:
        finalize_uninstall(project)
    except BaseException:
        if read_file(project, receipt_path) is not None:
            cancel_uninstall(project, runner=runner, which=which)
        raise
