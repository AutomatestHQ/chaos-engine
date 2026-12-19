from __future__ import annotations
def activation_proof_from_clients(clients: dict[str, object]) -> dict[str, object]:
    """Build per-host activationProof for doctor JSON (no paths/secrets)."""
    proof: dict[str, object] = {}
    for host in sorted(str(name) for name in clients):
        record = clients.get(host)
        if not isinstance(record, dict):
            continue
        entry: dict[str, object] = {
            "status": record.get("status"),
            "marketplace": record.get("marketplace"),
            "plugin": record.get("plugin"),
        }
        plugins = record.get("plugins")
        if isinstance(plugins, dict):
            entry["plugins"] = {
                str(name): plugins[name]
                for name in sorted(str(item) for item in plugins)
                if isinstance(plugins.get(name), str)
            }
        proof[host] = entry
    return proof


def apply_plugin_client_health(
    result: dict[str, object],
    project: Path,
    host_controller: object,
    *,
    attach_clients: bool = False,
    attach_activation_proof: bool = False,
) -> None:
    """Reconcile required `plugins` with client activation so status ⊆ doctor.

    File presence alone can look healthy while marketplace activation is stale or
    absent for a detected Codex/Claude CLI. Both status and doctor must share this
    identity for the required `plugins` component.
    """
    try:
        clients = host_controller.detected_plugin_status(project.resolve())
    except ValueError as exc:
        if "plugin manifest is unavailable" not in str(exc):
            raise
        cli = _doctor_python_cli()
        fix = f"Run `{cli} .chaos-engine/install.py repair --project . --component hosts`, then `{cli} .chaos-engine/install.py doctor --project .`."
        result["status"] = "recovery-required"
        components = result.get("components")
        if isinstance(components, dict):
            for comp_name in ("plugins", "hosts"):
                comp = components.get(comp_name)
                if isinstance(comp, dict):
                    comp["status"] = "recovery-required"
                    comp["code"] = "CE_PLUGIN_MANIFEST_MISSING"
                    comp["detail"] = str(exc)
                    comp["fixNext"] = fix
        return
    if attach_clients:
        result["clients"] = clients
    if attach_activation_proof:
        result["activationProof"] = activation_proof_from_clients(
            clients if isinstance(clients, dict) else {}
        )
    if not isinstance(clients, dict) or not clients:
        return
    non_healthy = [
        (name, item)
        for name, item in clients.items()
        if isinstance(item, dict) and item.get("status") != "healthy"
    ]
    if not non_healthy:
        return
    unverified_only = all(item.get("status") == "unverified" for _name, item in non_healthy)
    components = result.get("components")
    if unverified_only:
        reasons = "; ".join(
            str(item.get("reason") or f"{name} unverified")
            for name, item in non_healthy
        )
        hints = "; ".join(
            str(item.get("hint"))
            for _name, item in non_healthy
            if isinstance(item.get("hint"), str) and item.get("hint")
        )
        if isinstance(components, dict) and isinstance(components.get("plugins"), dict):
            components["plugins"]["status"] = "degraded"
            components["plugins"]["reason"] = reasons
            if hints:
                components["plugins"]["hint"] = hints
            if "detail" not in components["plugins"]:
                components["plugins"]["detail"] = f"{reasons}. {hints}".strip()
        return
    result["status"] = "recovery-required"
    if isinstance(components, dict) and isinstance(components.get("plugins"), dict):
        components["plugins"]["status"] = "recovery-required"
        if "detail" not in components["plugins"]:
            components["plugins"]["detail"] = (
                "Detected client marketplace/plugin activation is unhealthy. "
                f"Run `{_doctor_python_cli()} .chaos-engine/install.py repair "
                "--component plugins`, restart the client, then rerun doctor."
            )


def required_component_statuses(document: dict[str, object]) -> dict[str, str]:
    """Return required-component name→status map shared by verify/doctor/CE-INSTALL-FAILED."""
    components = document.get("components")
    if not isinstance(components, dict):
        return {}
    result: dict[str, str] = {}
    for name, item in components.items():
        if not isinstance(name, str) or not isinstance(item, dict):
            continue
        if item.get("taskImpact") != "required":
            continue
        status = item.get("status")
        if isinstance(status, str):
            result[name] = status
    return result


DOCTOR_NON_ESCALATING_STATUSES = frozenset({
    "healthy",
    "compatible-legacy",
    "sync-advisory",
    "degraded",
})

# Soft/advisory statuses that must never retain install-failure heal-handoff fixNext (#5831).
DOCTOR_SOFT_STATUSES = frozenset({
    "compatible-legacy",
    "sync-advisory",
    "degraded",
})


def _load_stores_module():
    import runpy

    return runpy.run_path(
        str(runtime_module(checkout_root(), "stores.py")),
        run_name="_chaos_engine_install_stores",
    )


def _apply_shared_store_doctor(project: Path, components: object) -> None:
    """Attach shared-cache freshness. A missing cache stays the setup plan."""
    if not isinstance(components, dict):
        return
    try:
        stores = _load_stores_module()
    except (OSError, RuntimeError, ValueError):
        return
    graphify = components.get("graphify")
    if isinstance(graphify, dict) and graphify.get("status") == "healthy":
        try:
            row = stores["graphify_doctor_row"](project)
        except (OSError, RuntimeError, ValueError):
            row = None
        if isinstance(row, dict) and row.get("status") not in {None, "healthy"}:
            graphify.update(row)
    mempalace = components.get("mempalace")
    if isinstance(mempalace, dict):
        try:
            note = stores["home_palace_note"]()
        except (OSError, RuntimeError, ValueError):
            note = ""
        if note:
            mempalace["homePalace"] = note
        try:
            hint = stores["palace_migration_hint"](project)
        except (OSError, RuntimeError, ValueError, KeyError):
            hint = None
        if hint:
            mempalace["migrationHint"] = hint


def _running_under_tests() -> bool:
    if os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("PYTEST_XDIST_WORKER") or "pytest" in sys.modules:
        return True
    argv = " ".join(sys.argv)
    return "unittest" in argv or "tests/scripts" in argv or "pytest" in argv


def same_consumer_location(left: Path | str, right: Path | str) -> bool:
    """True when two consumer paths name the same directory.

    ``Path.resolve()`` rewrites a Windows 8.3 short account directory to the
    long account name, and prefixes the macOS temporary directory with the
    private alias. Those aliases are the same location. A different directory
    component is not.
    """

    def parts(value: Path | str) -> list[str]:
        text = str(value).replace("\\", "/")
        if text.startswith("/private/"):
            text = text[len("/private") :]
        return [part for part in text.split("/") if part]

    left_parts = parts(left)
    right_parts = parts(right)
    if len(left_parts) != len(right_parts):
        return False
    return all(
        _path_component_equivalent(one, other)
        for one, other in zip(left_parts, right_parts)
    )


def _path_component_equivalent(left: str, right: str) -> bool:
    if left.casefold() == right.casefold():
        return True
    return _windows_short_name_matches(left, right) or _windows_short_name_matches(right, left)


def _windows_short_name_matches(short: str, long: str) -> bool:
    """8.3 stems keep the first six alphanumeric characters of the long name."""
    match = re.fullmatch(r"(.{1,6})~\d+", short)
    if match is None:
        return False
    cleaned = "".join(character for character in long if character.isalnum())
    prefix = match.group(1)
    if len(cleaned) <= len(prefix):
        return False
    return cleaned.casefold().startswith(prefix.casefold())


def refresh_stale_graph(project: Path, *, stores=None) -> str:
    """Rebuild an existing shared graph that no longer matches the default-branch tip.

    An update + reinstall used to leave graphify degraded until a manual
    `repair --component graphify` (#6234). A missing graph stays the setup plan,
    and a refresh failure never fails the install; doctor still reports it.

    When the row is already ``degraded`` after an upgrade, force a rebuild
    (``if_stale=False``) and, if still degraded, reinstall the account graphify
    tool then refresh again so operators are not left with a manual repair.
    """
    try:
        stores = stores if stores is not None else _load_stores_module()
        row = stores["graphify_doctor_row"](project)
        if row is None:
            return "absent"
        if row.get("status") == "healthy":
            return "current"
        degraded = row.get("status") == "degraded"
        stores["refresh"](
            project,
            if_stale=not degraded,
            components=frozenset({"graphify"}),
        )
        row_after = stores["graphify_doctor_row"](project)
        if isinstance(row_after, dict) and row_after.get("status") == "degraded":
            _auto_repair_graphify_after_upgrade(project)
            stores["refresh"](
                project, if_stale=False, components=frozenset({"graphify"})
            )
            return "repaired"
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        return f"skipped: {error}"
    return "refreshed"


def _auto_repair_graphify_after_upgrade(project: Path) -> None:
    """Best-effort account graphify reinstall used when refresh left it degraded."""
    target = Path(project) / INSTALL_DIRECTORY
    receipt = Path(project) / ".chaos-engine-dependencies.json"
    if not (target / "dependencies.json").is_file() or not receipt.is_file():
        return
    try:
        controller = load_dependency_controller(target)
    except (OSError, RuntimeError, ValueError, ImportError):
        return
    if not hasattr(controller, "install_account_dependencies"):
        return
    try:
        specification = controller.load_specification(target / "dependencies.json")
        controller.install_account_dependencies(project, specification)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
        return


def _refresh_shared_store(project: Path, component: str) -> str:
    """Refresh one shared store after CLI repair. Failure does not undo the CLI repair."""
    argv = " ".join(sys.argv)
    if "unittest" in argv or "tests/scripts" in argv:
        return "skipped-test"
    try:
        stores = _load_stores_module()
        stores["refresh"](project, if_stale=True, components=frozenset({component}), sync_origin=False)
    except (OSError, RuntimeError, ValueError) as error:
        return f"skipped: {error}"
    return "current"


def _install_secret_guard(project: Path, target: Path) -> dict[str, object] | None:
    """#7177: wire the secret guard into git pre-commit and pre-push. Tests do not touch real clones."""
    argv = " ".join(sys.argv)
    if "unittest" in argv or "tests/scripts" in argv:
        return None
    path = runtime_module(target, "git_hooks.py")
    guard = runtime_module(target, "secret_guard.py")
    if not path.is_file() or not guard.is_file():
        return None
    spec = importlib.util.spec_from_file_location("ce_git_hooks_installer", path)
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    previous = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    _prev = sys.modules.get(spec.name)
    sys.modules[spec.name] = module
    try:
        try:
            spec.loader.exec_module(module)
        except BaseException:
            if _prev is None:
                sys.modules.pop(spec.name, None)
            else:
                sys.modules[spec.name] = _prev
            raise
        return module.install_secret_guard(project, guard)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        print(f"ChaosEngine secret guard was not installed: {error}", file=sys.stderr)
        return {"status": "failed", "reason": type(error).__name__}
    finally:
        sys.dont_write_bytecode = previous


def _repair_secret_guard(project: Path) -> dict[str, object]:
    """Point core.hooksPath at the generated directory, chaining the previous path."""
    hooks = runtime_module(checkout_root(), "git_hooks.py")
    guard = runtime_module(checkout_root(), "secret_guard.py")
    spec = importlib.util.spec_from_file_location("ce_git_hooks_repair", hooks)
    if spec is None or spec.loader is None:
        return {"status": "failed", "component": "secret-guard", "reason": "git_hooks.py missing"}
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
    result = module.install_secret_guard(Path(project), guard)
    return {"status": "repaired", "component": "secret-guard", "action": "hooks-path", "guard": result}


class _NoSecretGuard(argparse.Action):
    """``--no-secret-guard``: the same switch as ``CHAOS_ENGINE_SECRET_GUARD=0``."""

    def __call__(self, parser, namespace, values, option_string=None):
        setattr(namespace, self.dest, True)
        os.environ["CHAOS_ENGINE_SECRET_GUARD"] = "0"


def _install_store_schedule(project: Path) -> None:
    """Real-install side effects that tests never touch: the secret guard hooks, then the daily timer.

    The guard is idempotent, so install and the store repairs that also land here simply re-wire it.
    """
    guard = _install_secret_guard(project, project / INSTALL_DIRECTORY)
    if guard is not None and guard.get("status") not in {None, "installed", "skipped"}:
        reason = guard.get("reason") or guard.get("status")
        print(f"ChaosEngine secret guard: {guard.get('status')} ({reason})", file=sys.stderr)
        raise RuntimeError(f"ChaosEngine secret guard {guard.get('status')}: {reason}")
    if guard is not None and guard.get("status") == "skipped":
        if os.environ.get("CHAOS_ENGINE_QUIET") != "1" and os.environ.get("CHAOS_ENGINE_JSON") != "1":
            print(f"ChaosEngine secret guard: skipped ({guard.get('reason')})", file=sys.stderr)
    if os.environ.get("CHAOS_ENGINE_STORE_SCHEDULE", "1").strip().casefold() in {
        "0", "false", "no", "off",
    }:
        return
    argv = " ".join(sys.argv)
    if "unittest" in argv or "tests/scripts" in argv:
        return
    try:
        _load_stores_module()["install_schedule"](project)
    except (OSError, RuntimeError, ValueError):
        return


def _uninstall_store_schedule(project: Path) -> None:
    """Remove the daily store-refresh timer when uninstalling the last scheduled project (#807)."""
    if os.environ.get("CHAOS_ENGINE_STORE_SCHEDULE", "1").strip().casefold() in {
        "0", "false", "no", "off",
    }:
        return
    argv = " ".join(sys.argv)
    if "unittest" in argv or "tests/scripts" in argv:
        return
    try:
        fn = _load_stores_module().get("uninstall_schedule")
        if callable(fn):
            fn(project)
    except (OSError, RuntimeError, ValueError):
        return


def account_dependency_records_healthy(records: object) -> bool:
    """True when every required account tool is healthy.

    An optional dependency that was not provisioned must not flip
    the tools component to recovery-required.
    """
    if not isinstance(records, dict):
        return False

    def _ok(item: object) -> bool:
        if not isinstance(item, dict):
            return False
        if item.get("taskImpact") == "optional" and item.get("status") in {"absent", "skipped"}:
            return item.get("action") != "blocked"
        return item.get("status") == "healthy" and item.get("action") != "blocked"

    return all(_ok(item) for item in records.values())


def component_escalates_overall(item: dict[str, object]) -> bool:
    """Return True when one component should flip overall doctor to recovery-required.

    Soft statuses (compatible-legacy / sync-advisory, and advisory degraded)
    never escalate overall health (#G1). Any component with error severity
    (including degraded required or required-when-indexed components such as
    graphify) fails closed and escalates overall doctor (#260).
    """
    status = str(item.get("status") or "unknown")
    impact = str(item.get("taskImpact") or "required")
    if status in {"healthy", "compatible-legacy", "sync-advisory"}:
        return False
    if impact == "optional":
        return False
    if status == "degraded":
        return _component_severity(item) == "error"
    if status == "empty" and impact == "advisory":
        return False
    if status in DOCTOR_NON_ESCALATING_STATUSES:
        return False
    # Advisory absences (e.g. gh CLI) are info-only; hard advisory fails still escalate.
    if status == "absent" and impact in {"advisory", "required-when-indexed"}:
        return False
    return True


def reconcile_doctor_overall_status(result: dict[str, object]) -> None:
    """Recompute overall status from components; soft/advisory never force recovery."""
    components = result.get("components")
    if not isinstance(components, dict):
        return
    if any(
        isinstance(item, dict) and component_escalates_overall(item)
        for item in components.values()
    ):
        result["status"] = "recovery-required"
        return
    # Hosts top-level may still be hard-failed (receipt drift etc.).
    hosts = result.get("hosts")
    if isinstance(hosts, dict):
        host_status = str(hosts.get("status") or "healthy")
        if host_status not in DOCTOR_NON_ESCALATING_STATUSES and host_status != "not-detected":
            # Keep existing recovery when hosts themselves are hard-failed.
            if host_status in {"recovery-required", "broken", "absent"}:
                result["status"] = "recovery-required"
                return
    current = str(result.get("status") or "healthy")
    if current == "recovery-required":
        # Downgrade false escalations caused solely by soft/advisory component states.
        result["status"] = "healthy"


def status_subset_of_doctor(
    status_doc: dict[str, object], doctor_doc: dict[str, object]
) -> list[str]:
    """Return required component ids where status is healthier than doctor (violations)."""
    rank = {
        "healthy": 3,
        "compatible-legacy": 2,
        "absent": 1,
        "migration-required": 0,
        "recovery-required": 0,
        "broken": 0,
        "unknown": 0,
    }
    status_map = required_component_statuses(status_doc)
    doctor_map = required_component_statuses(doctor_doc)
    violations: list[str] = []
    for name, doctor_status in doctor_map.items():
        status_value = status_map.get(name, "unknown")
        if rank.get(status_value, 0) > rank.get(doctor_status, 0):
            violations.append(name)
    return sorted(violations)



def _promote_hosts_into_components(result: dict[str, object], components: dict[str, dict[str, object]]) -> None:
    """Surface top-level hosts failures as a component row (#2026.10.31.4)."""
    hosts = result.get("hosts")
    if not isinstance(hosts, dict):
        return
    host_status = str(hosts.get("status") or "")
    if not host_status or host_status in DOCTOR_NON_ESCALATING_STATUSES | {"not-detected", "healthy"}:
        return
    row: dict[str, object] = {
        "status": host_status,
        "taskImpact": "required",
    }
    for key in ("code", "detail", "fixNext", "reason"):
        if key in hosts:
            row[key] = hosts[key]
    components["hosts"] = row


def _finalize_doctor_component_rows(
    result: dict[str, object],
    project: Path,
    components: dict[str, dict[str, object]],
) -> None:
    """Apply drift/handoff notes and escalate overall status from component rows."""
    result["components"] = components
    drift = reflection_controller_drift(project)
    if drift:
        result["reflectionControllerDrift"] = drift
    apply_merge_handoff_fix_next(project, components)
    if any(component_escalates_overall(item) for item in components.values()):
        result["status"] = "recovery-required"
    elif result.get("status") == "recovery-required":
        # Soft/advisory-only findings must not keep a prior false overall escalation.
        result["status"] = "healthy"


def _apply_host_adapter_drift(
    result: dict[str, object],
    *,
    host_adapter_drift: bool,
    host_error: BaseException | None = None,
) -> None:
    """Mark hosts recovery-required for CE_HOST_ADAPTER_DRIFT without short-circuiting doctor."""
    if not host_adapter_drift and host_error is None:
        return
    result["status"] = "recovery-required"
    hosts_row = result.get("hosts")
    if not isinstance(hosts_row, dict):
        hosts_row = {}
        result["hosts"] = hosts_row
    hosts_row["status"] = "recovery-required"
    hosts_row.setdefault("code", "CE_HOST_ADAPTER_DRIFT")
    if host_error is not None:
        hosts_row.setdefault("detail", str(host_error))


def _verify_hosts_into_doctor_result(
    result: dict[str, object],
    project: Path,
    host_controller: object,
    manifest: dict[str, object],
    *,
    host_adapter_drift: bool,
    pending_rollback: object | None,
) -> None:
    """Populate result['hosts']; on healable drift mark recovery-required and continue."""
    if pending_rollback is None and fresh_tracked_overlay_without_hosts_receipt(project):
        cli = _doctor_python_cli()
        result["hosts"] = {
            "status": "sync-advisory",
            "code": "CE_HOSTS_RECEIPT_MISSING",
            "detail": "fresh checkout without local host receipt",
            "fixNext": (
                f"Run `{cli} .chaos-engine/install.py repair --project . --component hosts` "
                "to initialize machine-local host receipts."
            ),
        }
        return
    try:
        if pending_rollback is not None:
            result["hosts"] = host_controller.verify(project)
            result["hosts"]["status"] = "recovery-required"  # type: ignore[index]
        else:
            result["hosts"] = host_controller.verify(
                project,
                core_commit=str(manifest["source"]["commit"]),  # type: ignore[index]
            )
    except (OSError, RuntimeError, ValueError) as host_error:
        if host_adapter_drift or _is_healable_host_drift(host_error):
            _apply_host_adapter_drift(
                result, host_adapter_drift=True, host_error=host_error
            )
        else:
            raise
    if host_adapter_drift:
        _apply_host_adapter_drift(result, host_adapter_drift=True)
    if result["hosts"]["status"] != "healthy":  # type: ignore[index]
        result["status"] = "recovery-required"




_HOOK_SURFACES = None
_KERNEL_CAPS = None
_CORE_HOOK_SCRIPTS = (
    "hooks/guard.py",
    "hooks/kernel.py",
    "hooks/_part_loader.py",
    "hooks/launch.js",
    "hooks/launch.py",
    "hooks/lifecycle.py",
    "hooks/reflection.py",
)
_INSTRUCTION_ONLY_GAPS = {
    "grok-bot": "GAP-GROKBOT-HOOKS",
    "independent-bot": "GAP-BOT-ENTRY",
    "openbot": "GAP-OPENBOT-HOOKS",
}
GROK_BOT_PRIVATE_SKILL_NAME = "ce-bot-router"
GROK_BOT_PRIVATE_SKILL_RELATIVE = "runtime/grok_bot_skill/SKILL.md"
_SELF_ENFORCED_COMMANDS = (
    "entry --full",
    "retrieve",
    "delete-check",
    "ethics-check",
    "pre-done",
    "dod",
    "checkpoint",
    "resume",
    "maintain",
)


def _grok_bot_user_skill_root(home: Path | None = None) -> Path:
    """Use the existing grok-bot user skill root. Do not add another home path."""
    path = runtime_module(checkout_root(), "mcp_policy.py")
    spec = importlib.util.spec_from_file_location("ce_install_grok_bot_skill_root", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("mcp_policy.py is required")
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
    for host, root in module.user_skill_roots(home):
        if host == "grok-bot":
            return root
    raise RuntimeError("grok-bot user skill root is missing")


def write_grok_bot_private_skill(home: Path | None = None) -> str:
    """Write the private skill once. An existing file stays. Do not publish it."""
    destination = _grok_bot_user_skill_root(home) / GROK_BOT_PRIVATE_SKILL_NAME / "SKILL.md"
    if is_link_or_reparse(destination) or is_link_or_reparse(destination.parent):
        return "refused"
    if destination.is_file():
        return "present"
    template = checkout_root() / "harness" / GROK_BOT_PRIVATE_SKILL_RELATIVE
    if not template.is_file():
        template = checkout_root() / GROK_BOT_PRIVATE_SKILL_RELATIVE
    body = template.read_text(encoding="utf-8")
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(body, encoding="utf-8")
    return "written"


def _hook_surfaces():
    """Load the canonical 8-host surface map without importing hosts.py."""
    global _HOOK_SURFACES
    if _HOOK_SURFACES is None:
        path = runtime_module(checkout_root(), "hook_surfaces.py")
        spec = importlib.util.spec_from_file_location("ce_install_hook_surfaces", path)
        if spec is None or spec.loader is None:
            raise RuntimeError("hook_surfaces.py is required")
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
        _HOOK_SURFACES = module
    return _HOOK_SURFACES


def _kernel_capabilities():
    """Host Stop support from hooks/kernel.py. Read-only."""
    global _KERNEL_CAPS
    if _KERNEL_CAPS is None:
        path = source_hooks() / "kernel.py"
        spec = importlib.util.spec_from_file_location("ce_install_kernel_caps", path)
        if spec is None or spec.loader is None:
            raise RuntimeError("hooks/kernel.py is required")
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
        _KERNEL_CAPS = module.HOST_CAPABILITIES
    return _KERNEL_CAPS


def _hook_host_supports_stop(host: str) -> bool:
    capability = _kernel_capabilities().get(host)
    if capability is None:
        return False
    if "Stop" in tuple(getattr(capability, "supported_events", ()) or ()):
        return True
    aliases = getattr(capability, "event_aliases", {}) or {}
    return any(value == "Stop" for value in aliases.values())


def _instruction_only_rows(targets: tuple[str, ...]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for host in targets:
        gap = _INSTRUCTION_ONLY_GAPS.get(host)
        if gap is None:
            continue
        row: dict[str, object] = {
            "host": host,
            "gap": gap,
            "residualRisk": "GAP-BOT-ENTRY",
            "selfEnforced": list(_SELF_ENFORCED_COMMANDS),
        }
        if host == "grok-bot":
            row["enforcement"] = "instruction-plus-custom-rules"
            row["customRules"] = "blocking: unverifiable"
            row["claimsHookHealth"] = False
            row["claimsRulesInstalled"] = False
        rows.append(row)
    return rows


def _instruction_only_detail(rows: list[dict[str, object]]) -> str:
    named: list[str] = []
    for row in rows:
        for key in ("gap", "residualRisk"):
            value = str(row.get(key) or "")
            if value and value not in named:
                named.append(value)
    commands = ", ".join(_SELF_ENFORCED_COMMANDS)
    detail = "instruction-only " + " ".join(named) + f"; self-enforced tool.py {commands}"
    hosts = {str(row.get("host") or "") for row in rows}
    if "openbot" in hosts:
        detail += "; a healthy doctor does not mean hooks ran"
    if "grok-bot" in hosts:
        detail += (
            "; enforcement instruction-plus-custom-rules"
            "; custom rules blocking: unverifiable"
            "; a missing Custom rule is not a healthy enforcement report"
            "; does not report hook health"
        )
    return detail


def _core_hook_scripts_present(target: Path) -> bool:
    return all((target / relative).is_file() for relative in _CORE_HOOK_SCRIPTS)


def _set_learning_enforcement(hooks: dict[str, object], hosts: list[str]) -> None:
    """Stop only when an expected hook host can fire it. Otherwise the operator self-enforces."""
    session = hooks.get("learningSession")
    if not isinstance(session, dict):
        session = {}
        hooks["learningSession"] = session
    if hosts and any(_hook_host_supports_stop(host) for host in hosts):
        session["enforcedBy"] = "Stop"
        return
    session["status"] = "advisory"
    session["enforcedBy"] = "self"
    session["gateInstalled"] = False


def _openbot_contract_check(project: Path, target: Path, host_controller: object | None = None) -> dict[str, object]:
    """Verify OpenBot's canonical router skill contract (#260)."""
    checker = getattr(host_controller, "openbot_skill_contract_status", None) if host_controller is not None else None
    if callable(checker):
        return checker(project)
    try:
        loaded = load_installed_controller(target, "hosts")
        checker = getattr(loaded, "openbot_skill_contract_status", None)
        if callable(checker):
            return checker(project)
    except (OSError, ImportError, RuntimeError, SyntaxError, ValueError):
        pass
    skill_path = target / "skills/chaos-engine/SKILL.md"
    agents_path = project / "AGENTS.md"
    if not skill_path.is_file() or not agents_path.is_file():
        return {
            "status": "recovery-required",
            "code": "CE_OPENBOT_SKILL_MISSING",
            "host": "openbot",
            "enforcement": "instruction-only",
            "retrieveMode": "explicit-retrieve-receipt",
            "claimsHookEnforcement": False,
            "detail": (
                "OpenBot canonical router skill .chaos-engine/skills/chaos-engine/SKILL.md "
                "or AGENTS.md is missing (instruction-only; explicit retrieve receipt; no hook enforcement)."
            ),
        }
    return {
        "status": "healthy",
        "host": "openbot",
        "enforcement": "instruction-only",
        "retrieveMode": "explicit-retrieve-receipt",
        "claimsHookEnforcement": False,
    }


OPENBOT_INSTRUCTION_CAP = 32000


def _grok_probe_denies_openbot_health(grok_probe: object) -> bool:
    """True when an OpenBot Grok inspect failed or returned hooks []."""
    if not isinstance(grok_probe, dict):
        return False
    if grok_probe.get("hooks") == []:
        return True
    if grok_probe.get("hooksLoaded") is True:
        return False
    return grok_probe.get("status") == "failed" or grok_probe.get("code") == "CE_GROK_INSPECT_FAILED"


def _openbot_instruction_cap_warning(project: Path) -> str | None:
    """Warn when OpenBot would cut the injected instruction file. Do not raise the cap."""
    agents = project / "AGENTS.md"
    claude = project / "CLAUDE.md"
    path = agents if agents.is_file() else claude if claude.is_file() else None
    if path is None:
        return None
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    if len(text) <= OPENBOT_INSTRUCTION_CAP:
        return None
    return (
        f"{path.name} is {len(text)} characters. OpenBot injects at most "
        f"{OPENBOT_INSTRUCTION_CAP} characters and cuts the rest."
    )


def _stamp_openbot_instruction_cap(
    project: Path, components: dict[str, dict[str, object]]
) -> None:
    hooks = components.get("hooks")
    if not isinstance(hooks, dict) or "openbot" not in read_completion_targets(project):
        return
    warning = _openbot_instruction_cap_warning(project)
    if not warning:
        return
    hooks["instructionCapWarning"] = warning
    detail = str(hooks.get("detail") or "")
    if warning not in detail:
        hooks["detail"] = (detail + " " + warning).strip()


def _apply_openbot_grok_hook_denial(
    result: dict[str, object], components: dict[str, dict[str, object]]
) -> None:
    """Failed or empty Grok inspect is not a healthy OpenBot hook result."""
    hosts = result.get("hosts")
    if not isinstance(hosts, dict):
        return
    denial = hosts.get("openbotHookHealth")
    if not isinstance(denial, dict):
        return
    hooks = components.get("hooks")
    if not isinstance(hooks, dict):
        hooks = {}
        components["hooks"] = hooks
    prior = str(hooks.get("detail") or "")
    reason = str(denial.get("detail") or "grok inspect failed or returned hooks []")
    hooks["status"] = "degraded"
    hooks["taskImpact"] = "required"
    hooks["code"] = str(denial.get("code") or "CE_GROK_HOOKS_EMPTY")
    notice = (
        "OpenBot Grok provider is not a healthy hook result: "
        + reason
        + ". A healthy doctor does not mean hooks ran."
    )
    if notice not in prior:
        hooks["detail"] = (notice + " " + prior).strip()
    result["status"] = "recovery-required"


def hook_path_warnings(project: Path, target: Path | None = None) -> list[str]:
    """Warn-only hook path checks. Empty means the installed loader and bytecode look current."""
    project = Path(project)
    overlay = target if target is not None else project / ".chaos-engine"
    warnings: list[str] = []
    loader = overlay / "hooks" / "_part_loader.py"
    if (overlay / "hooks").is_dir() and not loader.is_file():
        warnings.append("cached part loader missing; run upgrade")
    for name in ("guard.py", "kernel.py"):
        path = overlay / "hooks" / name
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if "compile(" in text and "read_text" in text:
            warnings.append(f"{name} still compiles part text; run upgrade")
    pointer = project / ".chaos-engine-state" / "hook-python"
    if (overlay / "hooks" / "launch.py").is_file() and not pointer.is_file():
        warnings.append("hook-python pointer missing; doctor cannot prove the managed interpreter")
    user_hook = Path(os.environ.get("GROK_HOME", "")).expanduser() / "hooks" / "chaos-engine.json" if os.environ.get("GROK_HOME") else None
    project_hook = project / ".grok" / "hooks" / "chaos-engine.json"
    if user_hook is not None and user_hook.is_file() and project_hook.is_file():
        try:
            command = user_hook.read_text(encoding="utf-8")
        except OSError:
            command = ""
        if "b64decode" in command or " -c " in command:
            warnings.append("overlapping user and project PreToolUse layers; reinstall the user hook")
    manifest = project / ".chaos-engine-state" / "hook-bytecode.json"
    if (overlay / "hooks").is_dir():
        try:
            recorded = json.loads(manifest.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            recorded = None
        if not isinstance(recorded, dict):
            warnings.append("hook bytecode manifest missing; first-call compile may be slow")
        elif recorded.get("skipped") == "read-only":
            warnings.append("install could not write hook bytecode; first-call compile will be slow")
        else:
            files = recorded.get("files")
            if isinstance(files, dict):
                for relative, digest in files.items():
                    path = overlay / str(relative)
                    try:
                        current = hashlib.sha256(path.read_bytes()).hexdigest()
                    except OSError:
                        warnings.append(f"hook bytecode stale; missing {relative}")
                        break
                    if current != digest:
                        warnings.append("hook bytecode stale relative to source; run upgrade")
                        break
            recorded_python = str(recorded.get("executable") or "")
            if recorded_python and pointer.is_file():
                try:
                    current_python = pointer.read_text(encoding="utf-8").strip()
                except OSError:
                    current_python = ""
                if current_python and current_python != recorded_python:
                    warnings.append("hook bytecode python does not match hook-python")
    return warnings


def precompile_hook_bytecode(project: Path) -> str:
    """Write checked-hash pyc for the hook tree. Install writes even when the env disables import caches."""
    project = Path(project)
    overlay = project / ".chaos-engine"
    hooks = overlay / "hooks"
    if not hooks.is_dir():
        return ""
    files: list[Path] = []
    for root_name in ("hooks", "runtime"):
        root = overlay / root_name
        if not root.is_dir():
            continue
        for path in root.rglob("*.py"):
            if "__pycache__" in path.parts or path.is_symlink():
                continue
            files.append(path)
    pointer = project / ".chaos-engine-state" / "hook-python"
    python = sys.executable
    try:
        recorded = pointer.read_text(encoding="utf-8").strip()
    except OSError:
        recorded = ""
    if recorded and Path(recorded).is_file():
        python = recorded
    state = project / ".chaos-engine-state"
    try:
        state.mkdir(parents=True, exist_ok=True)
    except OSError:
        return "read-only"
    digests: dict[str, str] = {}
    for path in files:
        try:
            digests[path.relative_to(overlay).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError:
            continue
    if python == sys.executable:
        import py_compile

        wrote = True
        for path in files:
            try:
                py_compile.compile(
                    str(path),
                    invalidation_mode=py_compile.PycInvalidationMode.CHECKED_HASH,
                    quiet=1,
                )
            except OSError:
                wrote = False
                break
        if not wrote:
            (state / "hook-bytecode.json").write_text(
                json.dumps({"skipped": "read-only"}) + "\n",
                encoding="utf-8",
            )
            return "read-only"
    else:
        script = (
            "import pathlib,py_compile,sys\n"
            "root=pathlib.Path(sys.argv[1])\n"
            "mode=py_compile.PycInvalidationMode.CHECKED_HASH\n"
            "for name in ('hooks','runtime'):\n"
            "  base=root/name\n"
            "  if not base.is_dir():\n"
            "    continue\n"
            "  for path in base.rglob('*.py'):\n"
            "    if '__pycache__' in path.parts or path.is_symlink():\n"
            "      continue\n"
            "    py_compile.compile(str(path), invalidation_mode=mode, quiet=1)\n"
        )
        try:
            completed = subprocess.run(
                [python, "-c", script, str(overlay)],
                check=False,
                capture_output=True,
                text=True,
                stdin=subprocess.DEVNULL,
                timeout=60,
            )
        except (OSError, subprocess.TimeoutExpired):
            completed = subprocess.CompletedProcess(args=[], returncode=1)
        if completed.returncode != 0:
            (state / "hook-bytecode.json").write_text(
                json.dumps({"skipped": "read-only"}) + "\n",
                encoding="utf-8",
            )
            return "read-only"
    tag = f"{sys.version_info[0]}.{sys.version_info[1]}"
    if python != sys.executable:
        try:
            probed = subprocess.run(
                [python, "-c", "import sys; print(f'{sys.version_info[0]}.{sys.version_info[1]}')"],
                check=False,
                capture_output=True,
                text=True,
                stdin=subprocess.DEVNULL,
                timeout=15,
            )
        except (OSError, subprocess.TimeoutExpired):
            probed = subprocess.CompletedProcess(args=[], returncode=1)
        if probed.returncode == 0 and probed.stdout.strip():
            tag = probed.stdout.strip()
    (state / "hook-bytecode.json").write_text(
        json.dumps({"python": tag, "executable": python, "files": digests}, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return ""


def _apply_completion_hook_health(
    project: Path,
    target: Path,
    components: dict[str, dict[str, object]],
    *,
    host_controller: object | None = None,
) -> None:
    """Scope hook health to completion targets. Instruction-only hosts stay advisory."""
    hooks = components.get("hooks")
    if not isinstance(hooks, dict):
        return
    hooks["hookPathWarnings"] = hook_path_warnings(project, target)
    surfaces = _hook_surfaces()
    paths = dict(surfaces.HOOK_SURFACE_PATHS)
    hosts = tuple(surfaces.HOOK_SURFACE_HOSTS)
    targets = read_completion_targets(project)
    expected = [host for host in hosts if host in targets] if targets else list(hosts)
    rows = _instruction_only_rows(targets)
    if "openbot" in targets:
        contract = _openbot_contract_check(project, target, host_controller=host_controller)
        hooks["openbotContract"] = contract
        if contract.get("status") != "healthy":
            hooks["status"] = "recovery-required"
            hooks["taskImpact"] = "required"
            hooks["scope"] = "completion-target"
            hooks["completionTargets"] = list(targets)
            hooks["hookHostsExpected"] = [paths[host] for host in expected if host in paths]
            if rows:
                hooks["instructionOnly"] = rows
            hooks["code"] = str(contract.get("code") or "CE_OPENBOT_SKILL_MISSING")
            hooks["detail"] = str(contract.get("detail") or "OpenBot canonical router skill is missing.")
            hooks["fixNext"] = f"{_doctor_python_cli()} .chaos-engine/install.py repair --project . --component core"
            return
    missing = [
        paths[host]
        for host in expected
        if host in paths and not (project / paths[host]).is_file()
    ]
    if rows and not expected:
        hooks["status"] = "sync-advisory"
        hooks["taskImpact"] = "advisory"
        hooks["scope"] = "completion-target"
        hooks["completionTargets"] = list(targets)
        hooks["hookHostsExpected"] = []
        hooks["instructionOnly"] = rows
        detail = _instruction_only_detail(rows)
        if "openbot" in targets:
            detail += (
                "; explicit retrieve receipt; no hook enforcement"
                "; a healthy doctor does not mean hooks ran"
                "; a grok inspect or OpenBot prompt capture that cannot be made"
                " is blocking: unverifiable, not a pass"
            )
        hooks["detail"] = detail
        hooks["learningSession"] = {
            "status": "advisory",
            "enforcedBy": "self",
            "gateInstalled": False,
        }
        hooks.pop("hookHostsMissing", None)
        return
    if missing:
        hooks["status"] = "degraded"
        hooks["hookHostsMissing"] = missing
        hooks["fixNext"] = "repair --project . --component hooks"
        hooks["hookHostsExpected"] = [paths[host] for host in expected if host in paths]
        # No selected host: the row stays visible and must not fail the install.
        # A completion target that is missing still keeps taskImpact required.
        if not targets:
            hooks["taskImpact"] = "advisory"
        if rows:
            hooks["instructionOnly"] = rows
            hooks["completionTargets"] = list(targets)
            hooks["scope"] = "completion-target"
        _set_learning_enforcement(hooks, expected)
        return
    if not _core_hook_scripts_present(target):
        hooks["status"] = "absent"
        hooks["hookPathWarnings"] = hook_path_warnings(project, target)
        return
    if not targets:
        if hooks.get("status") == "healthy":
            _set_learning_enforcement(hooks, expected)
        return
    hooks["status"] = "healthy"
    hooks.pop("hookHostsMissing", None)
    if rows:
        hooks["instructionOnly"] = rows
        hooks["completionTargets"] = list(targets)
        hooks["scope"] = "completion-target"
    _set_learning_enforcement(hooks, expected)


def _attach_learning_session_gate(
    components: dict[str, dict[str, object]], target: Path
) -> None:
    """Annotate hooks with Learning Session Stop-gate visibility."""
    skill = target / "skills/self-improve/SKILL.md"
    finalize = runtime_module(target, "learning_session.py")
    guard = target / "hooks/guard.py"
    try:
        gate_source = guard.read_text(encoding="utf-8") if guard.is_file() else ""
    except OSError:
        gate_source = ""
    gate_installed = (
        "def learning_session_reason" in gate_source
        and "def confirmed_delivery_command" in gate_source
        and "delivery-complete" in gate_source
    )
    learning_status = (
        "healthy"
        if skill.is_file() and finalize.is_file() and gate_installed
        else "absent"
    )
    hooks = components.get("hooks")
    if isinstance(hooks, dict):
        hooks["learningSession"] = {
            "status": learning_status,
            "enforcedBy": "Stop",
            "skillPresent": skill.is_file(),
            "finalizePresent": finalize.is_file(),
            "gateInstalled": gate_installed,
            "detail": (
                "Stop requires Learning Session after delivery-complete "
                "(delivery-status or gh pr merge); chaos-engine untouched is not a skip"
            ),
        }



_ROLE_HOST_PREFIXES = (
    (".claude/agents/", "claude", ".claude/agents"),
    (".codex/agents/", "codex", ".codex/agents"),
    (".grok/agents/", "grok", ".grok/agents"),
)


def _derive_role_expectations(
    project: Path,
    completion_targets: set[str],
    adapter_paths: tuple[str, ...] | list[str],
) -> tuple[list[Path], int]:
    """Derive role globs and expected counts directly from shared ROLE_ADAPTER_PATHS (#887)."""
    role_paths: list[Path] = []
    expected_roles = 0
    if not isinstance(adapter_paths, (list, tuple, set, frozenset)):
        return role_paths, expected_roles
    seen_dirs: set[str] = set()
    for rel in adapter_paths:
        for prefix, host_key, agent_dir in _ROLE_HOST_PREFIXES:
            if not str(rel).startswith(prefix):
                continue
            if not completion_targets or host_key in completion_targets:
                expected_roles += 1
                if agent_dir not in seen_dirs:
                    seen_dirs.add(agent_dir)
                    role_paths.extend((project / agent_dir).glob("chaos-engine-*"))
            break
    return role_paths, expected_roles


def attach_component_status(
    result: dict[str, object],
    project: Path,
    target: Path,
    dependency_health: str,
    host_controller: object,
    *,
    inspect_retrieval_state: bool = True,
) -> None:
    manifest = load_manifest(target)
    capabilities = manifest.get("capabilities")
    if not isinstance(capabilities, dict):
        capabilities = legacy_capability_policy()
    completion_targets = {t.strip().casefold() for t in read_completion_targets(project) if t.strip()}
    plugin_paths = [
        project / "plugins/chaos-engine/.codex-plugin/plugin.json",
        project / "plugins/chaos-engine/.claude-plugin/plugin.json",
        project / "plugins/caveman/.codex-plugin/plugin.json",
        project / "plugins/caveman/.claude-plugin/plugin.json",
        project / "plugins/ponytail/.codex-plugin/plugin.json",
        project / "plugins/ponytail/.claude-plugin/plugin.json",
        project / "plugins/icm-architect/.codex-plugin/plugin.json",
        project / "plugins/icm-architect/.claude-plugin/plugin.json",
    ]
    if not completion_targets or bool(completion_targets & {"codex", "cursor", "antigravity", "opencode"}):
        plugin_paths.append(project / ".agents/plugins/marketplace.json")
    if not completion_targets or "claude" in completion_targets:
        plugin_paths.append(project / ".claude-plugin/marketplace.json")
    adapter_paths = getattr(host_controller, "ROLE_ADAPTER_PATHS", None)
    if not adapter_paths:
        try:
            from runtime.hosts import ROLE_ADAPTER_PATHS as _default_role_paths

            adapter_paths = _default_role_paths
        except ImportError:
            adapter_paths = ()
    role_paths, expected_roles = _derive_role_expectations(project, completion_targets, adapter_paths)
    component_paths = {
        "core": [
            target / "skills/chaos-engine/SKILL.md",
            target / "vendor/caveman/PIN.json",
            target / "vendor/ponytail/PIN.json",
            target / "vendor/icm-architect/PIN.json",
        ],
        "skills": [
            project / ".agents/skills/chaos-engine/SKILL.md",
            project / "plugins/caveman/skills/caveman/SKILL.md",
            project / "plugins/ponytail/skills/ponytail/SKILL.md",
            project / "plugins/icm-architect/skills/icm-architect/SKILL.md",
            target / "skills/self-improve/SKILL.md",
        ],
        "playbooks": [target / "references/work-github-playbook.md"],
        "hooks": [
            target / "hooks/guard.py",
            target / "hooks/kernel.py",
            target / "hooks/_part_loader.py",
            target / "hooks/launch.js",
            target / "hooks/launch.py",
            target / "hooks/lifecycle.py",
            target / "hooks/reflection.py",
            project / "plugins/chaos-engine/hooks/hooks.json",
            project / "plugins/chaos-engine/hooks/launch.js",
            project / "plugins/chaos-engine/hooks/launch.py",
            project / "plugins/caveman/src/hooks/caveman-activate.js",
            project / "plugins/caveman/src/hooks/caveman-mode-tracker.js",
            project / "plugins/ponytail/hooks/ponytail-activate.js",
            project / "plugins/ponytail/hooks/ponytail-mode-tracker.js",
        ],
        "plugins": plugin_paths,
        "roles": role_paths,
        "mcps": [project / ".mcp.json", project / ".codex/config.toml"],
        "retrieval-config": [
            project / ".memory/config.json",
            project / "mempalace.yaml",
        ],
        "projection-policy": [target / MANIFEST_NAME],
    }
    components: dict[str, dict[str, object]] = {}
    for name, paths in component_paths.items():
        expected_count = expected_roles if name == "roles" else len(paths)
        healthy = len(paths) == expected_count and all(path.is_file() for path in paths)
        if name == "retrieval-config" and healthy:
            healthy = bool(host_controller.retrieval_configs_healthy(project))
        components[name] = {"status": "healthy" if healthy else "absent", **capabilities[name]}
    # Learning Session Stop-gate visibility (parity with companion doctor surfaces).
    _attach_learning_session_gate(components, target)
    for name in ("tools", "memory", "mempalace", "graphify"):
        row = {"status": dependency_health, **capabilities[name]}
        # Skip-tools records provisioning.tools=skipped. A missing runtime without
        # that marker is a wiped install, not an intentional skip. Store impact
        # stays real so an invalid palace still escalates.
        if dependency_health == "absent" and tools_were_skipped(target):
            if name == "tools":
                row["taskImpact"] = "optional"
            else:
                row["intentionalSkip"] = True
        components[name] = row
    if inspect_retrieval_state:
        mempalace_state = host_controller.mempalace_runtime_status(project)
        if mempalace_state.get("status") != "healthy":
            components["mempalace"] = {**mempalace_state, **capabilities["mempalace"]}
        index = _mempalace_index_finding(target, project)
        if index is not None:
            components["mempalace"] = {**components["mempalace"], "index": index}
        empty = _mempalace_empty_finding(project, index)
        if empty is not None and components["mempalace"].get("status") == "healthy":
            components["mempalace"] = {**components["mempalace"], **empty}
    _attach_l84_l92_doctor_findings(project, target, components)
    _apply_shared_store_doctor(project, components)
    # #6336: judge the version runtime discovery selects (configured JAR, then the
    # newest verified cache), never a pinned release the installer did not pick.
    selected = getattr(host_controller, "selected_maven_tools_cache_status", None)
    cache_state = (
        selected() if callable(selected) else host_controller.maven_tools_cache_status()
    )
    components["maven-tools-mcp"] = {
        **cache_state,
        **capabilities["maven-tools-mcp"],
    }
    # A missing Maven Tools JAR is optional. A present but broken cache on a
    # repository checkout is required, so doctor names the repair.
    if result.get("distribution") == "repository" and components["maven-tools-mcp"].get("status") != "absent":
        components["maven-tools-mcp"]["taskImpact"] = "required"
    maven_row = components["maven-tools-mcp"]
    if maven_row.get("status") == "invalid" or (
        maven_row.get("status") == "absent" and maven_row.get("taskImpact") == "required"
    ):
        # #6337: a corrupt (checksum/CRC) or missing JAR has one targeted repair.
        maven_row["fixNext"] = maven_tools_repair_fix_next()
    bundle = read_bundle_options(project)
    for name in ("memory", "mempalace", "graphify"):
        if not bundle.get(name, True) and name in components:
            components[name] = {
                **components[name],
                "status": "absent",
                "detail": f"Disabled via --without-{name} (default-on bundle opt-out).",
                "taskImpact": "optional",
            }
    # Surface top-level hosts failures as a component row so they cannot mask
    # later checks (and later checks cannot hide hosts) (#2026.10.31.4).
    _promote_hosts_into_components(result, components)
    _apply_completion_hook_health(project, target, components, host_controller=host_controller)
    _stamp_openbot_instruction_cap(project, components)
    _apply_openbot_grok_hook_denial(result, components)
    _finalize_doctor_component_rows(result, project, components)


def _record_grok_doctor_probe(
    result: dict[str, object],
    project: Path,
    host_controller: object,
    completion_targets: tuple[str, ...],
) -> None:
    """Record the Grok probe. OpenBot stays healthy only when inspect did not fail and hooks are not empty."""
    classifier = getattr(host_controller, "classify_instruction_host", None)
    instruction_host = (
        classifier(project, targets=completion_targets) if callable(classifier) else None
    )
    grok_probe = host_controller.grok_runtime_status(project)  # type: ignore[attr-defined]
    hosts = result["hosts"]
    hosts["grok"] = grok_probe  # type: ignore[index]
    completion_openbot = "openbot" in completion_targets and "grok" not in completion_targets
    classified_openbot = instruction_host == "openbot" and "grok" not in completion_targets
    failed_or_unbound = isinstance(grok_probe, dict) and grok_probe.get("status") == "failed"
    denies = _grok_probe_denies_openbot_health(grok_probe)
    if (completion_openbot or classified_openbot) and denies and isinstance(grok_probe, dict):
        hosts["openbotHookHealth"] = {  # type: ignore[index]
            "status": "failed",
            "code": str(grok_probe.get("code") or "CE_GROK_HOOKS_EMPTY"),
            "detail": str(
                grok_probe.get("detail") or "grok inspect failed or returned hooks []"
            ),
        }
    # This OpenBot branch kept the rollup healthy. It must not when inspect failed or hooks are [].
    if (
        isinstance(grok_probe, dict)
        and grok_probe.get("status") in {"sync-advisory", "failed"}
        and not (completion_openbot and not denies)
        and not (classified_openbot and failed_or_unbound and not denies)
        and hosts.get("status") == "healthy"  # type: ignore[attr-defined]
    ):
        hosts["hostEnvironment"] = {  # type: ignore[index]
            "status": "sync-advisory",
            "detail": "grok-hooks-probe",
            "fixNext": str(
                grok_probe.get("detail")
                or "Trust and reload Grok project hooks, then rerun doctor."
            ),
        }


def status_with_dependencies(project: Path, *, active_probes: bool = False) -> dict[str, object]:
    project = project.resolve()
    runtime = project / ".chaos-engine-runtime"
    with project_lock(project):
        with dependency_runtime_lock(runtime):
            target = project / INSTALL_DIRECTORY
            if missing_core_with_installed_hosts(project):
                return missing_core_recovery_status(project)
            if stale_host_state_after_wiped_runtime(project):
                return wiped_runtime_recovery_status(project)
            # Host-adapter drift must not short-circuit the rest of doctor: continue
            # and mark hosts below so mempalace/other rows still appear (#2026.10.31.4).
            host_adapter_drift = upgrade_host_receipt_drift_needed(project)
            if orphan_core_without_hosts_receipt(project):
                return missing_hosts_receipt_recovery_status(project)
            manifest = verify_install(target)
            state = (
                "recovery-required"
                if (project / JOURNAL_NAME).exists()
                or (project / CROSS_ROLLBACK_JOURNAL_NAME).exists()
                or (project / ACCOUNT_ROLLBACK_JOURNAL_NAME).exists()
                else "healthy"
            )
            result: dict[str, object] = {
                "status": state,
                "commit": str(manifest["source"]["commit"]),  # type: ignore[index]
                "distribution": str(manifest["distribution"]["id"]),  # type: ignore[index]
                "policySha256": str(manifest["distribution"]["policySha256"]),  # type: ignore[index]
            }
            last_install = read_install_rollback(project, str(result["commit"]))
            if last_install is not None:
                result["lastInstall"] = last_install
            result["kernel"] = installed_kernel_status(target)
            if result["kernel"]["status"] != "healthy":  # type: ignore[index]
                result["status"] = "recovery-required"
            host_controller = load_installed_controller(target, "hosts")
            if (project / ACCOUNT_ROLLBACK_JOURNAL_NAME).exists():
                result["status"] = "recovery-required"
                result["hosts"] = {"status": "recovery-required"}
                result["dependencies"] = {"status": "recovery-required"}
                attach_component_status(
                    result,
                    project,
                    target,
                    "recovery-required",
                    host_controller,
                    inspect_retrieval_state=False,
                )
                return result
            pending_rollback = read_cross_rollback_journal(project)
            _verify_hosts_into_doctor_result(
                result,
                project,
                host_controller,
                manifest,
                host_adapter_drift=host_adapter_drift,
                pending_rollback=pending_rollback,
            )
            if active_probes:
                completion_targets = read_completion_targets(project)
                openbot_checker = getattr(host_controller, "openbot_skill_contract_status", None)
                if "openbot" in completion_targets and callable(openbot_checker):
                    result["hosts"]["openbot"] = openbot_checker(project)  # type: ignore[index]
                # Grok CLI trust/loaded-hooks probe is host-environment, not install-owned (#5699).
                # Untrusted/incomplete hooks are sync-advisory only; never flip overall/hosts
                # to recovery-required solely for Grok trust.
                _record_grok_doctor_probe(result, project, host_controller, completion_targets)
                codex_status = getattr(host_controller, "codex_hook_status", None)
                if callable(codex_status):
                    codex_probe = codex_status(
                        project, config_texts=_codex_hook_config_texts(project)
                    )
                    result["hosts"]["codexHooks"] = codex_probe  # type: ignore[index]
                    if (
                        isinstance(codex_probe, dict)
                        and codex_probe.get("status") in {"configured", "disabled", "unsupported"}
                        and result["hosts"].get("status") == "healthy"  # type: ignore[index]
                        and "hostEnvironment" not in result["hosts"]  # type: ignore[index]
                    ):
                        result["hosts"]["hostEnvironment"] = {  # type: ignore[index]
                            "status": "sync-advisory",
                            "detail": "codex-hooks-probe",
                            "fixNext": str(codex_probe.get("detail") or ""),
                        }
            apply_grok_lean_doctor(result, project.resolve())
            apply_dual_grok_hook_doctor(result, project.resolve())
            removing = project / ".chaos-engine-runtime.removing"
            backup = project / ".chaos-engine-runtime.backup"
            building = project / ".chaos-engine-runtime.building"
            if any(
                path.exists() or is_link_or_reparse(path)
                for path in (removing, backup, building)
            ):
                result["dependencies"] = {"status": "recovery-required"}
                attach_component_status(
                    result, project, target, "recovery-required", host_controller
                )
                return result
            controller = load_dependency_controller(target)
            account_receipt = project / getattr(
                controller,
                "ACCOUNT_RECEIPT_NAME",
                ".chaos-engine-dependencies.json",
            )
            if account_receipt.is_file() and not is_link_or_reparse(account_receipt):
                controller = load_dependency_controller(target)
                receipt = controller.read_account_receipt(project)
                records = receipt.get("components", {})
                healthy = account_dependency_records_healthy(records)
                result["dependencies"] = {
                    "status": "healthy" if healthy else "recovery-required",
                    "schemaVersion": receipt["schemaVersion"],
                    "checkedAt": receipt.get("checkedAt"),
                    "scope": receipt.get("scope"),
                    "components": records,
                }
                attach_component_status(
                    result,
                    project,
                    target,
                    str(result["dependencies"]["status"]),
                    host_controller,
                    inspect_retrieval_state=False,
                )
                return result
            pointer_path = project / ".chaos-engine-runtime-current.json"
            if pointer_path.exists() or is_link_or_reparse(pointer_path):
                controller = load_dependency_controller(target)
                specification = controller.load_specification(
                    target / "dependencies.json"
                )
                generation, pointer = controller.active_generation(
                    project,
                    expected_specification_sha256=controller.specification_digest(
                        specification
                    ),
                    expected_core_sha256=file_sha256(target / MANIFEST_NAME),
                )
                if active_probes:
                    controller.probe_active(
                        project,
                        controller.specification_digest(specification),
                        file_sha256(target / MANIFEST_NAME),
                    )
                result["dependencies"] = {
                    "status": "healthy",
                    "generationId": pointer["active"]["generationId"],
                    "path": str(generation),
                }
                receipt = json.loads((generation / getattr(controller, "RECEIPT_NAME", "receipt.json")).read_text(encoding="utf-8"))
                if isinstance(receipt.get("runtimes"), dict):
                    result["dependencies"]["runtimes"] = receipt["runtimes"]
                attach_component_status(
                    result, project, target, "healthy", host_controller
                )
                return result
            if not runtime.exists():
                skipped = tools_were_skipped(target)
                # The dependency record is absent in both cases. Only a wiped runtime
                # (no skip marker) escalates overall health, and only that case still
                # classifies the palace so a legacy Chroma store stays migration-required.
                result["dependencies"] = {"status": "absent"}
                if skipped:
                    # No runtime was provisioned. Do not classify an empty palace as
                    # initialization-required; that absence is not a broken install.
                    attach_component_status(
                        result,
                        project,
                        target,
                        "absent",
                        host_controller,
                        inspect_retrieval_state=False,
                    )
                else:
                    result["status"] = "recovery-required"
                    attach_component_status(
                        result,
                        project,
                        target,
                        "absent",
                        host_controller,
                        inspect_retrieval_state=True,
                    )
                return result
            controller = load_dependency_controller(target)
            dependency_check = controller.doctor if active_probes else controller.status
            result["dependencies"] = dependency_check(
                runtime,
                specification=controller.load_specification(target / "dependencies.json"),
            )
            dependency_health = str(result["dependencies"].get("status"))  # type: ignore[union-attr]
            attach_component_status(
                result, project, target, dependency_health, host_controller
            )
            return result


MANAGED_PYTHON_MISSING_DETAIL = "managed-python-missing"
MANAGED_PYTHON_MISSING_CODE = "CE_MANAGED_PYTHON_MISSING"
HOOKS_PROBE_FAILED_DETAIL = "hooks-probe-failed"
HOOKS_PROBE_FAILED_CODE = "CE_HOOKS_PROBE_FAILED"


def resolve_managed_python(
    generation_path: str | None,
    account_commands: dict[str, str] | None,
    *,
    windows: bool | None = None,
) -> Path | None:
    """Resolve generation, account, then installer Python for hooks/MCP probes (#5680/#5703)."""
    nt = os.name == "nt" if windows is None else bool(windows)
    scripts = "Scripts" if nt else "bin"
    names = (
        ("python.exe", "python", "python3.exe", "python3")
        if nt
        else ("python", "python3")
    )
    if isinstance(generation_path, str) and generation_path.strip():
        root = Path(generation_path) / "uv-tools" / "mempalace" / scripts
        candidates: list[Path] = [root / name for name in names]
        if nt:
            for stem in ("python", "python3"):
                for suffix in os.environ.get("PATHEXT", ".EXE;.CMD;.BAT;.COM").split(";"):
                    if not suffix:
                        continue
                    candidates.append(root / f"{stem}{suffix}")
                    candidates.append(root / f"{stem}{suffix.lower()}")
        seen: set[str] = set()
        for candidate in candidates:
            key = str(candidate)
            if key in seen:
                continue
            seen.add(key)
            try:
                resolved = candidate.resolve(strict=True)
            except (OSError, RuntimeError):
                continue
            if resolved.is_file():
                return resolved
    if isinstance(account_commands, dict):
        account_python = account_commands.get("python3")
        if isinstance(account_python, str) and account_python.strip():
            try:
                candidate_python = Path(account_python).resolve(strict=True)
            except (OSError, RuntimeError):
                candidate_python = None
            if candidate_python is not None and candidate_python.is_file():
                return candidate_python
    try:
        installer_python = Path(sys.executable).resolve(strict=True)
    except (OSError, RuntimeError):
        installer_python = None
    if installer_python is not None and installer_python.is_file():
        return installer_python
    return None


def managed_python_missing_fix_next() -> str:
    """Operator fix-next when the managed probe interpreter is absent."""
    cli = _doctor_python_cli()
    return (
        f"Restore the managed MemPalace Python interpreter via "
        f"`{cli} .chaos-engine/install.py repair --project . --component tools` "
        f"(or re-run the ChaosEngine install one-liner), then "
        f"`{cli} .chaos-engine/install.py doctor --project .`."
    )


def apply_managed_python_missing(components: object) -> None:
    """Name both hooks and mcps when the shared interpreter is missing (#5667)."""
    if not isinstance(components, dict):
        return
    fix = managed_python_missing_fix_next()
    for name in ("hooks", "mcps"):
        item = components.get(name)
        if not isinstance(item, dict):
            continue
        item["status"] = "recovery-required"
        item["detail"] = MANAGED_PYTHON_MISSING_DETAIL
        item["code"] = MANAGED_PYTHON_MISSING_CODE
        item["fixNext"] = fix


def heal_managed_python(
    project: Path,
    *,
    generation_path: str | None,
    account_commands: dict[str, str] | None,
) -> Path | None:
    """One deterministic attempt to restore the probe interpreter (#5680)."""
    project = project.resolve()
    refreshed = account_commands
    account_receipt = project / ".chaos-engine-dependencies.json"
    if account_receipt.is_file() and not is_link_or_reparse(account_receipt):
        try:
            payload = json.loads(account_receipt.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            payload = None
        if isinstance(payload, dict) and isinstance(payload.get("commands"), dict):
            refreshed = {
                str(key): str(value)
                for key, value in payload["commands"].items()
                if isinstance(key, str) and isinstance(value, str)
            }
    resolved = resolve_managed_python(generation_path, refreshed)
    if resolved is not None:
        return resolved
    if not (project / INSTALL_DIRECTORY).is_dir():
        return None
    pointer = project / ".chaos-engine-runtime-current.json"
    runtime = project / ".chaos-engine-runtime"
    has_repair_surface = (
        (isinstance(generation_path, str) and Path(generation_path).is_dir())
        or (refreshed is not None and bool(refreshed.get("python3")))
        or pointer.is_file()
        or runtime.is_dir()
    )
    if not has_repair_surface:
        return None
    if tools_were_skipped(project / INSTALL_DIRECTORY):
        return None
    try:
        repair_component(project, "tools")
    except Exception:
        return resolve_managed_python(generation_path, refreshed)
    refreshed_after = refreshed
    if account_receipt.is_file() and not is_link_or_reparse(account_receipt):
        try:
            payload = json.loads(account_receipt.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            payload = None
        if isinstance(payload, dict) and isinstance(payload.get("commands"), dict):
            refreshed_after = {
                str(key): str(value)
                for key, value in payload["commands"].items()
                if isinstance(key, str) and isinstance(value, str)
            }
    generation_after = generation_path
    if pointer.is_file() and not is_link_or_reparse(pointer):
        try:
            pointer_payload = json.loads(pointer.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            pointer_payload = None
        active = (
            pointer_payload.get("active")
            if isinstance(pointer_payload, dict)
            else None
        )
        generation_id = active.get("generationId") if isinstance(active, dict) else None
        if isinstance(generation_id, str) and generation_id.strip():
            candidate = project / ".chaos-engine-runtime-generations" / generation_id
            if candidate.is_dir():
                generation_after = str(candidate)
    return resolve_managed_python(generation_after, refreshed_after)


def _attach_probe_fields(item: dict[str, object], probe: dict[str, object]) -> None:
    """Copy bounded detail/code/fixNext from a probe result onto a component."""
    fix_next = probe.get("fixNext")
    detail = probe.get("detail")
    if isinstance(fix_next, str) and fix_next.strip():
        item["detail"] = fix_next.strip()
        item["fixNext"] = fix_next.strip()
    elif isinstance(detail, str) and re.fullmatch(r"[a-z][a-z0-9-]{0,63}", detail):
        item["detail"] = detail
    code = probe.get("code")
    if isinstance(code, str) and re.fullmatch(r"[A-Z][A-Z0-9_]{0,63}", code):
        item["code"] = code
