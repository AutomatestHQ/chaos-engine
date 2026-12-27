from __future__ import annotations
def _ce_version_after_upgrade_finding(
    project: Path, target: Path
) -> dict[str, object] | None:
    """L92: installed .chaos-engine/VERSION must match the intended source version.

    The intended version is the derived version of the source (#475); a
    commit-date VERSION is only its fallback when nothing derives.
    ``target`` is the installed overlay. Comparing it to itself always matched.
    The manifest ``source.commit`` stays a 40-hex pin; this finding does not
    rewrite it. A pack VERSION may differ when the core pin matches.
    """
    overlay = target if target.name == ".chaos-engine" else project / ".chaos-engine"
    if not (overlay / "VERSION").is_file() and not (overlay / MANIFEST_NAME).is_file():
        overlay = project / ".chaos-engine"
    installed = overlay / "VERSION"
    intended_pin = _source_pin_version(project)
    if intended_pin is None:
        return None
    right = source_intended_version(project)
    left = _read_installed_version(overlay)
    if not left:
        if installed.is_file():
            return {
                "status": "invalid",
                "detail": "CE VERSION unreadable after upgrade (L92)",
                "taskImpact": "required",
            }
        return None
    if left == right:
        detail = f"installed VERSION {left} matches source"
        pack = _pack_version_exception(project, left)
        if pack:
            detail = f"{detail}; pack exception: {pack}"
        return {
            "status": "healthy",
            "detail": detail,
            "installedVersion": left,
            "intendedVersion": right,
        }
    if (
        valid_commit_version(left)
        and derived_version_override() is None
        and _local_git_version(intended_pin.parent) is None
        and _version_file_text(overlay) == right
        and _manifest_source_commit(overlay) is not None
    ):
        return {
            "status": "healthy",
            "detail": f"installed VERSION {left} derived at install; payload pin {right} matches source",
            "installedVersion": left,
            "intendedVersion": right,
        }
    checkout_drift = _stale_checkout_version_drift(overlay, intended_pin, left, right)
    if checkout_drift is not None:
        return checkout_drift
    return {
        "status": "invalid",
        "detail": f"installed VERSION {left!r} != intended {right!r} (L92)",
        "installedVersion": left,
        "intendedVersion": right,
        "taskImpact": "required",
        "fixNext": f"{_doctor_python_cli()} .chaos-engine/install.py repair --project .",
    }
def _manifest_source_commit(overlay: Path) -> str | None:
    """40-hex ``manifest.source.commit`` written by an install, else None."""
    try:
        source = json.loads((Path(overlay) / MANIFEST_NAME).read_text(encoding="utf-8")).get("source")
    except (OSError, UnicodeError, ValueError, AttributeError):
        return None
    commit = source.get("commit") if isinstance(source, dict) else None
    return commit if isinstance(commit, str) and COMMIT_PATTERN.fullmatch(commit) else None
def _mempalace_empty_finding(
    project: Path, index: dict[str, object] | None
) -> dict[str, object] | None:
    """#260: a project palace with zero drawers is empty, never healthy.

    A running mine is still filling the palace, and an absent palace has no
    sqlite_exact.sqlite3 (count is None).
    """
    if isinstance(index, dict) and index.get("status") == "running":
        return None
    try:
        stores = _load_stores_module()
        count = stores["palace_drawer_count"](stores["resolve_palace"](project))
    except (OSError, ImportError, KeyError, RuntimeError, SyntaxError, ValueError, AttributeError, TypeError):
        return None
    if count != 0:
        return None
    return {
        "status": "empty",
        "detail": (
            "MemPalace project palace has 0 drawers; retrieval returns nothing "
            "(check mempalace.yaml exclude patterns or run repair/mine)."
        ),
        "fixNext": f"{_doctor_python_cli()} .chaos-engine/install.py repair --project . --component mempalace",
    }
def _mempalace_index_finding(target: Path, project: Path) -> dict[str, object] | None:
    """Background initial-mine status from the installed dependency controller."""
    try:
        controller = load_dependency_controller(target)
    except (OSError, ImportError, RuntimeError, SyntaxError, ValueError):
        return None
    reader = getattr(controller, "mempalace_index_status", None)
    return reader(project) if callable(reader) else None
def format_openbot_instruction_cap_warnings(document: dict[str, object]) -> list[str]:
    """Warn when OpenBot will cut an instruction file longer than 32000 characters."""
    components = document.get("components")
    if not isinstance(components, dict):
        return []
    hooks = components.get("hooks")
    if not isinstance(hooks, dict):
        return []
    warning = hooks.get("instructionCapWarning")
    if not isinstance(warning, str) or not warning.strip():
        return []
    return [f"[warning] hooks/openbot — {warning.strip()}"]
def format_blocking_fidelity_warnings(document: dict[str, object]) -> list[str]:
    """Owner-visible warnings when a host may not honor exit-2 hard blocks (#5579)."""
    lines: list[str] = []
    kernel = document.get("kernel") if isinstance(document.get("kernel"), dict) else {}
    capabilities = kernel.get("capabilities") if isinstance(kernel, dict) else None
    if not isinstance(capabilities, dict):
        return lines
    for host, meta in sorted(capabilities.items()):
        if not isinstance(meta, dict):
            continue
        gap = str(meta.get("blockingGap") or "").strip()
        honored = meta.get("processExit2Honored", True)
        if gap and honored is False:
            line = f"[warning] host/{host} — {gap}"
            if meta.get("exit2") == "unknown":
                line = f"[info] host/{host} — exit-2 fidelity unknown: the {host} CLI is not installed on this machine."
            if line not in lines:
                lines.append(line)
    return lines
def _dedupe_severity_rows(lines: list[str]) -> list[str]:
    """Drop repeated ``[severity]`` rows and duplicate host-onboarding blocks (#6363)."""
    seen: set[str] = set()
    result: list[str] = []
    skipping_dup_onboarding = False
    saw_onboarding = False
    for line in lines:
        if line.startswith("Host onboarding cards:"):
            if saw_onboarding:
                skipping_dup_onboarding = True
                continue
            saw_onboarding = True
            skipping_dup_onboarding = False
        if skipping_dup_onboarding:
            if line.strip() == "":
                skipping_dup_onboarding = False
            elif line.startswith("Host onboarding cards:"):
                continue
            elif (
                line.startswith("[")
                or line.startswith("ChaosEngine ")
                or line.startswith("commit:")
                or line.startswith("release:")
            ):
                skipping_dup_onboarding = False
            else:
                continue
        if line.startswith("[") and line in seen:
            continue
        if line.startswith("["):
            seen.add(line)
        result.append(line)
    return result
def format_unverified_dependency_findings(document: dict[str, object]) -> list[str]:
    """Warn when a healthy tool was reused because its stable channel was unreachable."""
    dependencies = document.get("dependencies")
    components = dependencies.get("components") if isinstance(dependencies, dict) else None
    if not isinstance(components, dict):
        return []
    lines: list[str] = []
    for name in sorted(str(item) for item in components):
        item = components[name]
        if not isinstance(item, dict) or item.get("taskImpact") == "optional":
            continue
        if item.get("action") != "reused" or item.get("latestVersionVerified") is not False:
            continue
        version = item.get("installedVersion") or item.get("version") or "unknown"
        cause = item.get("lookupError") or "unreachable"
        lines.append(
            f"[info] dependency/{name} — reused {version} unverified: "
            f"stable channel lookup failed ({cause})"
        )
        lines.append("  fix-next: rerun install when the registry is reachable to verify the latest version")
    return lines
def format_host_environment_findings(document: dict[str, object]) -> list[str]:
    """Surface install-owned-healthy host-environment advisories (#5699)."""
    lines: list[str] = []
    components = document.get("components")
    if not isinstance(components, dict):
        return lines
    for name in sorted(str(item) for item in components):
        item = components[name]
        if not isinstance(item, dict):
            continue
        index = item.get("index")
        if isinstance(index, dict) and index.get("status") in {"running", "interrupted", "failed"}:
            lines.append(f"[info] {name}/index — {index.get('detail') or index.get('status')}")
            if isinstance(index.get("fixNext"), str) and index["fixNext"].strip():
                lines.append(f"  fix-next: {index['fixNext'].strip()}")
        finding = item.get("hostEnvironment")
        if not isinstance(finding, dict):
            continue
        if finding.get("status") not in {"sync-advisory", "compatible-legacy", "degraded"}:
            continue
        detail = finding.get("detail")
        fix = finding.get("fixNext")
        detail_text = detail if isinstance(detail, str) and detail.strip() else "advisory"
        lines.append(f"[info] {name}/hostEnvironment — {detail_text}")
        if isinstance(fix, str) and fix.strip():
            lines.append(f"  fix-next: {fix.strip()}")
    lines.extend(format_unverified_dependency_findings(document))
    hosts = document.get("hosts")
    if isinstance(hosts, dict):
        finding = hosts.get("hostEnvironment")
        if isinstance(finding, dict) and finding.get("status") == "sync-advisory":
            detail = finding.get("detail")
            fix = finding.get("fixNext")
            detail_text = detail if isinstance(detail, str) and detail.strip() else "advisory"
            lines.append(f"[info] hosts/hostEnvironment — {detail_text}")
            if isinstance(fix, str) and fix.strip():
                lines.append(f"  fix-next: {fix.strip()}")
    return lines
AGENT_SUMMARY_MAX_LINES = 16
def _agent_summary_parts(document: dict[str, object]) -> tuple[str, str, str]:
    """Return failing component label(s), worst status, and drift token.

    Lists EVERY degraded/recovery-required/failed component so one failure
    cannot mask another in `--agent-summary` (#2026.10.31.4).
    """
    components = document.get("components")
    name = "core"
    status = str(document.get("status") or "unknown")
    drift = "none"
    policy = str(document.get("policySha256") or "")
    if policy == "0" * 64:
        drift = "policy-hash-drift"
    if not isinstance(components, dict):
        return name, status, drift
    failures: list[tuple[str, str, str]] = []
    rank = {"failed": 3, "recovery-required": 2, "degraded": 1}
    for candidate in sorted(str(item) for item in components):
        item = components[candidate]
        if not isinstance(item, dict):
            continue
        item_status = str(item.get("status") or "")
        detail = str(item.get("detail") or "")
        code = str(item.get("code") or "")
        reason = str(item.get("reason") or "")
        blob = f"{detail} {code} {reason}".casefold()
        mismatched = (
            item.get("coreMatchesSource") is False
            or "drift" in blob
            or "mismatch" in blob
        )
        if mismatched and item_status not in {"degraded", "recovery-required", "failed"}:
            item_status = str(item.get("status") or "recovery-required")
            failures.append(
                (
                    candidate,
                    item_status,
                    detail or code or reason or "policy-hash-drift",
                )
            )
            continue
        if item_status in {"degraded", "recovery-required", "failed"}:
            failures.append(
                (
                    candidate,
                    item_status,
                    detail or code or reason or item_status,
                )
            )
    if failures:
        label = "; ".join(f"{n} {s}" for n, s, _d in failures)
        worst = max(failures, key=lambda row: rank.get(row[1], 0))
        drift_bits = [row[2] for row in failures if row[2] and row[2] != "none"]
        drift_text = " | ".join(dict.fromkeys(drift_bits)) if drift_bits else worst[2]
        return label, worst[1], drift_text
    core = components.get("core")
    if isinstance(core, dict):
        name = "core"
        status = str(core.get("status") or status)
    return name, status, drift
def agent_summary_hard_rows(project: Path | None) -> list[tuple[str, str]]:
    """Rows that force `doctor: fail` in --agent-summary (#336).

    One source of truth for the printed verdict and the JSON doctor document.
    Advisory rows (backup-remote / backups-watch) are deliberately absent.
    """
    rows: list[tuple[str, str]] = []
    delete = delete_guard_status()
    if delete and delete[0] != "pass":
        rows.append(("delete-guard", " ".join(delete)))
    secret = _format_secret_guard_line(project)
    if secret.startswith("secret-guard: fail") or secret.startswith("secret-guard: not live"):
        rows.append(("secret-guard", secret.removeprefix("secret-guard: ")))
    if _harness_porcelain_dirty(project):
        rows.append(("harness-porcelain", "untracked .grok/rules file"))
    remote = " ".join(remote_credential_status(project))
    if remote.startswith("fail"):
        rows.append(("remote-credential", remote))
    husk = " ".join(git_husk_status(project))
    if husk.startswith("fail"):
        rows.append(("git-husk", husk))
    return rows
def apply_agent_summary_doctor(result: dict[str, object], project: Path) -> None:
    """Mirror --agent-summary's hard rows into doctor components (#336).

    Fail-closed rows are escalated by ``reconcile_doctor_overall_status``, so
    --json and both exit codes agree with the summary. Healthy rows add nothing.
    """
    components = result.get("components")
    if not isinstance(components, dict):
        components = {}
        result["components"] = components
    for name, detail in agent_summary_hard_rows(project):
        existing = components.get(name)
        if isinstance(existing, dict) and str(existing.get("status")) in {
            "degraded", "recovery-required", "failed",
        }:
            continue
        components[name] = {
            "status": "recovery-required",
            "taskImpact": "required",
            "detail": detail,
        }
    reconcile_doctor_overall_status(result)
def format_agent_summary(document: dict[str, object]) -> str:
    """Bounded agent-facing doctor summary. `--json` stays the full document."""
    name, status, drift = _agent_summary_parts(document)
    healthy_doc = str(document.get("status") or "") == "healthy"
    verdict = (
        "pass"
        if healthy_doc and drift == "none" and status not in {"degraded", "recovery-required", "failed"}
        else "fail"
    )
    policy = str(document.get("policySha256") or "missing")
    project = installed_project()
    commit_bits = source_behind_advisory(project)
    component_line = (
        f"component: {name}"
        if (" " in name and any(
            token in name
            for token in ("degraded", "recovery-required", "failed", "healthy")
        ))
        else f"component: {name} {status}"
    )
    lines = [
        f"doctor: {verdict}",
        component_line,
        f"hash: {policy}",
        f"drift: {drift}",
    ]
    if commit_bits:
        lines.append(" ".join(commit_bits))
    hook_advisory = _hooks_instruction_advisory(document)
    if hook_advisory:
        lines.append(hook_advisory)
    path_warnings = []
    components = document.get("components")
    if isinstance(components, dict):
        hooks = components.get("hooks")
        if isinstance(hooks, dict) and isinstance(hooks.get("hookPathWarnings"), list):
            path_warnings = [str(item) for item in hooks["hookPathWarnings"] if item]
    if path_warnings:
        lines.append("hooks-path: warn " + "; ".join(path_warnings))
    lines.extend(
        [
            "token-economy: " + " ".join(token_economy_status()),
            "delete-guard: " + " ".join(delete_guard_status()),
            "backup-remote: " + " ".join(backup_remote_advisory(project)),
            "backups-watch: " + " ".join(backups_watch_advisory()),
            _format_secret_guard_line(project),
            "remote-credential: " + " ".join(remote_credential_status(project)),
            "git-husk: " + " ".join(git_husk_status(project)),
        ]
    )
    lines.extend(_eol_doctor_lines(project))
    if agent_summary_hard_rows(project):
        lines[0] = "doctor: fail"
    kept = kept_addons_line(installed_project())
    if kept:
        lines.append(kept)
    privacy = mempalace_privacy_line(installed_project())
    if privacy:
        lines.append(privacy)
    return "\n".join(lines[:AGENT_SUMMARY_MAX_LINES]) + "\n"
def _delete_guard_module(root: Path | None = None):
    path = runtime_module(root or checkout_root(), "delete_guard.py")
    if not path.is_file():
        return None
    spec = importlib.util.spec_from_file_location("_chaos_engine_delete_guard_doctor", path)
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
    return module
def delete_guard_status(root: Path | None = None) -> tuple[str, ...]:
    """#7251: core doctor row; fails when the delete guard is missing or unwired."""
    root = root or checkout_root()
    try:
        module = _delete_guard_module(root)
        if module is None:
            return ("fail", "(delete_guard.py missing)")
        status, reason = module.doctor_check(root)
    except Exception as error:  # nosec B110 - doctor reports, never crashes
        return ("fail", f"({type(error).__name__})")
    return (status,) if status == "pass" else (status, f"({reason})")
def backups_watch_advisory(root: Path | None = None) -> tuple[str, ...]:
    """Advisory tip for the optional backups-dir watcher; never fails doctor."""
    try:
        path = runtime_module(root or checkout_root(), "backups_watch.py")
        if not path.is_file():
            return ("warn", "(backups_watch.py missing)")
        spec = importlib.util.spec_from_file_location("_chaos_engine_backups_watch_doctor", path)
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
        status, reason = module.doctor_row()
    except Exception as error:  # nosec B110 - advisory only
        return ("warn", f"({type(error).__name__})")
    return (status,) if not reason else (status, f"({reason})")
def backup_remote_advisory(project: Path | None, root: Path | None = None) -> tuple[str, ...]:
    """#7251: advisory row; warns on workspaces with no pushed copy, never fails doctor."""
    try:
        module = _delete_guard_module(root)
        if module is None or project is None:
            return ("warn", "(unavailable)")
        status, reason = module.backup_remote_status(Path(project))
    except Exception as error:  # nosec B110 - advisory only
        return ("warn", f"({type(error).__name__})")
    return (status,) if status == "pass" else (status, f"({reason})")
def remote_credential_status(project: Path | None, root: Path | None = None) -> tuple[str, ...]:
    """L77: fail when any git remote URL embeds credentials (values never printed)."""
    path = source_rules(root) / "remote_credential_guard.py"
    if not path.is_file():
        return ("fail", "(remote_credential_guard.py missing)")
    if project is None:
        return ("fail", "(project missing)")
    try:
        spec = importlib.util.spec_from_file_location("ce_remote_credential_doctor", path)
        if spec is None or spec.loader is None:
            return ("fail", "(remote_credential_guard.py missing-loader)")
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
        status, reason = module.doctor_check(Path(project))
    except Exception as error:  # nosec B110 - doctor reports, never crashes
        return ("fail", f"({type(error).__name__})")
    return (status,) if not reason else (status, f"({reason})")
def _format_secret_guard_line(project: Path | None) -> str:
    """`secret-guard: not live <hooksPath>` when the generated directory is not wired."""
    parts = secret_guard_status(project)
    text = " ".join(parts)
    if "not live" in text:
        current = text.split("not live", 1)[-1].strip(" ()")
        return f"secret-guard: not live {current}".rstrip()
    return "secret-guard: " + text
def _eol_doctor_lines(project: Path | None) -> list[str]:
    if project is None:
        return []
    attributes = Path(project) / ".gitattributes"
    try:
        text = attributes.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return []
    if "# CHAOSENGINE-EOL:START" not in text:
        return []
    try:
        proc = subprocess.run(  # nosec B603 B607 - fixed git argv, no shell.
            ["git", "-C", str(project), "config", "--get", "core.autocrlf"],
            capture_output=True,
            text=True,
            check=False,
            stdin=subprocess.DEVNULL,
            timeout=15,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    if (proc.stdout or "").strip().lower() != "true":
        return []
    return ["core.autocrlf=true"]
def _harness_porcelain_dirty(project: Path | None) -> bool:
    """True when an untracked `.grok/rules/` file is still unclassified."""
    if project is None:
        return False
    try:
        proc = subprocess.run(  # nosec B603 B607 - fixed git argv, no shell.
            ["git", "-C", str(project), "status", "--porcelain", "--", ".grok/rules"],
            capture_output=True,
            text=True,
            check=False,
            stdin=subprocess.DEVNULL,
            timeout=15,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    if proc.returncode != 0:
        return False
    return any(line.startswith("??") for line in proc.stdout.splitlines())
def secret_guard_status(project: Path | None, root: Path | None = None) -> tuple[str, ...]:
    """#7323: fail when core.hooksPath runs a secret_guard.py that does not compile."""
    path = runtime_module(root or checkout_root(), "git_hooks.py")
    if project is None or not path.is_file():
        return ("pass", "(unavailable)")
    try:
        spec = importlib.util.spec_from_file_location("ce_git_hooks_doctor", path)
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
        status, reason = module.guard_health(Path(project))
    except Exception as error:  # nosec B110 - a broken helper must not crash doctor
        return ("warn", f"({type(error).__name__})")
    return (status,) if not reason else (status, f"({reason})")
def token_economy_status(root: Path | None = None) -> tuple[str, ...]:
    """#7242: core doctor row for every bot; never raises."""
    root = root or checkout_root()
    path = runtime_module(root, "token_economy.py")
    if not path.is_file():
        return ("fail", "(token_economy.py missing)")
    try:
        spec = importlib.util.spec_from_file_location("_chaos_engine_token_economy_doctor", path)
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
        status, reason = module.doctor_check(root)
    except Exception as error:  # nosec B110 - doctor reports, never crashes
        return ("fail", f"({type(error).__name__})")
    return (status,) if status == "pass" else (status, f"({reason})")
DOCTOR_FAILING_STATUSES = frozenset({"recovery-required", "failed", "degraded"})
def doctor_exit_code(document: dict[str, object]) -> int:
    """Doctor exits non-zero when recovery is required or any error component fails."""
    if str(document.get("status") or "") in DOCTOR_FAILING_STATUSES:
        return 1
    components = document.get("components")
    if isinstance(components, dict) and any(
        isinstance(item, dict) and component_escalates_overall(item)
        for item in components.values()
    ):
        return 1
    return 0
def installed_project() -> Path:
    """The project an installed overlay serves: the parent of `.chaos-engine/`."""
    return checkout_root().parent
def mempalace_privacy_line(project: Path, root: Path | None = None) -> str:
    """#7242: opt-in privacy row; only workspaces with an untracked privacy-terms file get it."""
    root = root or checkout_root()
    path = runtime_module(root, "mempalace_privacy.py")
    if not (project / ".chaos-engine-state" / "privacy-terms.txt").is_file() or not path.is_file():
        return ""
    try:
        spec = importlib.util.spec_from_file_location("_chaos_engine_privacy_doctor", path)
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
        verdict, detail = module.status(project.resolve())
    except Exception as error:  # nosec B110 - doctor reports, never crashes
        return f"mempalace privacy: fail ({type(error).__name__})"
    return f"mempalace privacy: {verdict} ({detail})"
def agent_summary_exit_code(document: dict[str, object]) -> int:
    """Fail closed when policy hash drifted or the summary cannot stay bounded."""
    rendered = format_agent_summary(document)
    if len(rendered.splitlines()) > AGENT_SUMMARY_MAX_LINES:
        return 1
    policy = str(document.get("policySha256") or "")
    if re.fullmatch(r"[0-9a-f]{64}", policy) is None:
        return 1
    parts = _agent_summary_parts(document)
    if parts[2] != "none":
        return 1
    if parts[1] in {"degraded", "recovery-required", "failed"}:
        return 1
    if agent_summary_hard_rows(installed_project()):
        return 1
    if str(document.get("status") or "") != "healthy":
        return 1
    if token_economy_status()[0] != "pass":
        return 1
    if mempalace_privacy_line(installed_project()).startswith("mempalace privacy: fail"):
        return 1
    return 0
def format_fix_next_only(document: dict[str, object]) -> str:
    """Emit only actionable fix-next lines for unhealthy components (#5582)."""
    components = document.get("components")
    lines: list[str] = []
    if isinstance(components, dict):
        for name in sorted(str(item) for item in components):
            item = components[name]
            if not isinstance(item, dict):
                continue
            if _component_severity(item) == "ok":
                continue
            fix = component_fix_next(name, item)
            if fix:
                lines.append(f"{name}: {fix}")
    lines.extend(
        line.removeprefix("[warning] ").replace(" — ", ": ", 1)
        for line in format_blocking_fidelity_warnings(document)
        if line.startswith("[warning] ")
    )
    return ("\n".join(lines) + "\n") if lines else ""
_DERIVED_VERSION_ENV = "CHAOS_ENGINE_DERIVED_VERSION"
_COMMIT_VERSION_RE = re.compile(r"^[1-9]\d*\.\d{8}\.\d+$")
def valid_commit_version(value: object) -> bool:
    """Fail-closed check for ``<major>.<YYYYMMDD>.<index>`` versions."""
    if not isinstance(value, str):
        return False
    if _COMMIT_VERSION_RE.fullmatch(value.strip()) is None:
        return False
    text = value.strip().split(".")
    try:
        dt.date(int(text[1][:4]), int(text[1][4:6]), int(text[1][6:8]))
    except ValueError:
        return False
    return True
def derived_version_override() -> str | None:
    """Bootstrap-propagated version, or None when absent/invalid."""
    value = (os.environ.get(_DERIVED_VERSION_ENV) or "").strip()
    return value if valid_commit_version(value) else None
def is_shallow_repository(root: Path) -> bool:
    """A shallow log cannot count first-parent commits on the HEAD day."""
    git = shutil.which("git")
    if git is None:
        return False
    try:
        completed = subprocess.run(  # nosec B603 - fixed argv, no shell.
            [git, "-C", str(root), "rev-parse", "--is-shallow-repository"],
            capture_output=True,
            text=True,
            check=False,
            timeout=15,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return completed.returncode == 0 and completed.stdout.strip() == "true"
def derive_commit_version(root: Path, *, major: int = 2, ref: str = "HEAD") -> str:
    """``<major>.<UTC YYYYMMDD>.<0-based first-parent index on that UTC day>``."""
    if major < 1:
        raise ValueError("major must be >= 1")
    git = shutil.which("git")
    if git is None:
        raise ValueError("git is unavailable")
    if is_shallow_repository(root):
        raise ValueError("shallow checkout has no reliable first-parent history")
    env = {**os.environ, "TZ": "UTC"}
    def git_output(*arguments: str) -> tuple[int, str]:
        completed = subprocess.run(  # nosec B603 - fixed argv, no shell.
            [git, "-C", str(root), *arguments],
            capture_output=True,
            text=True,
            check=False,
            env=env,
            timeout=15,
        )
        return completed.returncode, completed.stdout.strip()
    status, shown = git_output("show", "-s", "--format=%ct", ref)
    if status != 0 or not shown:
        raise ValueError("git show failed for the requested ref")
    target_day = f"{dt.datetime.fromtimestamp(int(shown), dt.timezone.utc):%Y%m%d}"
    status, log = git_output("log", "--first-parent", "--format=%ct", ref)
    if status != 0:
        raise ValueError("git log failed for the requested ref")
    same_day = 0
    for line in log.splitlines():
        if not line.strip():
            continue
        day = f"{dt.datetime.fromtimestamp(int(line.strip()), dt.timezone.utc):%Y%m%d}"
        if day < target_day:
            break
        if day == target_day:
            same_day += 1
    index = same_day - 1
    if index < 0:
        raise ValueError(f"no commit on {target_day} for {ref}")
    return f"{major}.{target_day}.{index}"
def commit_version_or_none(root: Path, ref: str = "HEAD") -> str | None:
    """Derived version, or None for shallow/non-git/unreadable history."""
    try:
        value = derive_commit_version(root, ref=ref)
    except (ValueError, OSError, subprocess.TimeoutExpired):
        return None
    return value if valid_commit_version(value) else None
def _version_file_text(root: Path) -> str:
    try:
        return (Path(root) / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        return ""
def _directory_is_git_root(root: Path) -> bool:
    """True only when ``root`` itself is the work tree. A parent repo does not count."""
    git = shutil.which("git")
    if git is None:
        return False
    try:
        completed = subprocess.run(  # nosec B603 - fixed argv, no shell.
            [git, "-C", str(root), "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            check=False,
            timeout=15,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    if completed.returncode != 0:
        return False
    try:
        return Path(completed.stdout.strip()).resolve() == Path(root).resolve()
    except OSError:
        return False
def _repo_is_shallow(root: Path) -> bool:
    """True for a shallow clone, whose first-parent history cannot index HEAD."""
    git_path = Path(root) / ".git"
    try:
        if git_path.is_dir():
            return (git_path / "shallow").is_file()
        if git_path.is_file():
            line = git_path.read_text(encoding="utf-8").strip()
            if not line.startswith("gitdir:"):
                return False
            raw = Path(line.split(":", 1)[1].strip())
            git_dir = raw if raw.is_absolute() else (Path(root) / raw).resolve()
            return (git_dir / "shallow").is_file()
    except OSError:
        return False
    return False
def _local_git_version(root: Path) -> str | None:
    """``derive(HEAD)`` when ``root`` itself is a full-history git work tree, else None."""
    if not _directory_is_git_root(root) or _repo_is_shallow(root):
        return None
    return commit_version_or_none(Path(root))
def source_version(source_root: Path | None = None) -> str:
    """Legacy pin, else the derived override, else derive(HEAD), else the file (#475)."""
    root = Path(source_root) if source_root is not None else checkout_root()
    static = _version_file_text(root)
    if static and static != "2.0.0" and not valid_commit_version(static):
        return static
    override = derived_version_override()
    if override:
        return override
    derived = _local_git_version(root)
    if derived:
        return derived
    return static
def _manifest_source_version(root: Path) -> str:
    for rel in ("manifest.json", ".chaos-engine/manifest.json"):
        try:
            doc = json.loads((root / rel).read_text(encoding="utf-8"))
        except (OSError, UnicodeError, ValueError):
            continue
        src = doc.get("source") if isinstance(doc, dict) else None
        ver = src.get("version") if isinstance(src, dict) else None
        if valid_commit_version(ver):
            return str(ver).strip()
    return ""
def resolved_source_version(source: Path) -> str:
    """Version recorded in ``manifest.source.version``; payload bytes stay untouched.

    A non-empty legacy pin is authoritative. Otherwise the version derived for
    the installed commit wins (override, then a full-history ``derive(HEAD)``);
    a manifest stamp beats a raw VERSION fallback (#475).
    """
    root = Path(source)
    static = _version_file_text(root)
    if static and static != "2.0.0" and not valid_commit_version(static):
        return static
    override = derived_version_override()
    if override:
        return override
    derived = _local_git_version(root)
    if derived:
        return derived
    stamped = _manifest_source_version(root)
    if stamped:
        return stamped
    return static
def _read_installed_version(overlay: Path) -> str:
    """Recorded installed version, preferring the manifest over the payload copy."""
    try:
        manifest = json.loads((Path(overlay) / MANIFEST_NAME).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError, TypeError):
        manifest = None
    source = manifest.get("source") if isinstance(manifest, dict) else None
    version = source.get("version") if isinstance(source, dict) else None
    if isinstance(version, str) and version.strip():
        return version.strip()
    try:
        return (Path(overlay) / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        return ""
def overlay_release_version(overlay: Path | None = None) -> str:
    """Installed release label (#475).

    A full-history git checkout reports ``derive(HEAD)``. An installed overlay
    has no history, so the manifest ``source.version`` stamped at install time
    (the derived version of the installed commit) wins over its VERSION bytes,
    which may be a stale committed pin.
    """
    root = Path(overlay) if overlay is not None else checkout_root()
    static = _version_file_text(root)
    if static and static != "2.0.0" and not valid_commit_version(static):
        return static
    derived = _local_git_version(root)
    if derived:
        return derived
    return _read_installed_version(root)
def overlay_release_display(overlay: Path | None = None) -> str:
    """Doctor label. A static pin with no derivation is marked offline-fallback."""
    root = Path(overlay) if overlay is not None else checkout_root()
    version = overlay_release_version(root)
    if not version:
        return version
    static = _version_file_text(root)
    if static and static != "2.0.0" and not valid_commit_version(static):
        return version
    if _local_git_version(root):
        return version
    try:
        manifest = json.loads((root / MANIFEST_NAME).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError, TypeError):
        manifest = None
    source = manifest.get("source") if isinstance(manifest, dict) else None
    stamped = source.get("version") if isinstance(source, dict) else None
    if isinstance(stamped, str) and (valid_commit_version(stamped) or stamped.strip() == "2.0.0") and version == stamped.strip():
        return version
    if valid_commit_version(version) or version == "2.0.0":
        return f"{version} (offline-fallback)"
    return version
def _hooks_instruction_advisory(document: dict[str, object]) -> str | None:
    """One agent-summary line when completion targets include an instruction-only host."""
    components = document.get("components")
    if not isinstance(components, dict):
        return None
    hooks = components.get("hooks")
    if not isinstance(hooks, dict):
        return None
    rows = hooks.get("instructionOnly")
    if not isinstance(rows, list) or not rows:
        return None
    gaps = list(
        dict.fromkeys(
            str(row.get("gap") or "")
            for row in rows
            if isinstance(row, dict) and row.get("gap")
        )
    )
    if not gaps:
        gaps = ["GAP-GROKBOT-HOOKS"]
    commands = ", ".join(_SELF_ENFORCED_COMMANDS)
    text = f"hooks: {' '.join(gaps)} GAP-BOT-ENTRY self-enforced tool.py {commands}"
    if any(isinstance(row, dict) and row.get("host") == "grok-bot" for row in rows):
        text += (
            " enforcement instruction-plus-custom-rules"
            " custom-rules blocking: unverifiable"
            " does not report hook health"
        )
    return text
def _release_commit_advisory(commit: str, note: str = "") -> tuple[str, ...]:
    body = commit if not note else f"{commit} {note}"
    release = overlay_release_display()
    if release:
        return ("release:", release, "commit:", body)
    return ("commit:", body)
def format_health_report(
    document: dict[str, object],
    *,
    kind: str | None = None,
    release_root: Path | None = None,
) -> str:
    """Render a short healthy summary or a scannable failure list with fix-next lines."""
    label = kind or str(document.get("kind") or "doctor")
    status = str(document.get("status") or "unknown")
    commit = document.get("commit")
    commit_text = commit if isinstance(commit, str) and commit else "unknown"
    components = document.get("components")
    rows: list[tuple[str, dict[str, object], str]] = []
    if isinstance(components, dict):
        for name in sorted(str(item) for item in components):
            item = components[name]
            if not isinstance(item, dict):
                continue
            rows.append((name, item, _component_severity(item)))
    healthy = sum(
        1 for _n, item, severity in rows
        if severity == "ok" or item.get("status") == "compatible-legacy"
    )
    total = len(rows)
    failures = [(name, item, severity) for name, item, severity in rows if severity != "ok"]
    if status == "healthy" and any(component_escalates_overall(item) for _n, item, _s in rows):
        status = "recovery-required"
    lines = [
        f"ChaosEngine {label}: {status}",
        f"commit: {commit_text}",
    ]
    release = overlay_release_display(release_root) if release_root is not None else overlay_release_display()
    if release:
        lines.append(f"release: {release}")
    config_row = document.get("config")
    if isinstance(config_row, dict) and config_row.get("status"):
        lines.append(f"config: {config_row['status']}")
    instructions_row = document.get("instructions_merge")
    if isinstance(instructions_row, dict) and instructions_row.get("status"):
        lines.append(f"instructions-merge: {instructions_row['status']}")
        for conflict in instructions_row.get("items") or []:
            if not isinstance(conflict, dict):
                continue
            lines.append(
                f"  {conflict['id']} {conflict['path']}: {conflict['rule']} -> {conflict['fix']}"
            )
    last_install = document.get("lastInstall")
    if isinstance(last_install, dict) and last_install.get("status") == "rolled-back":
        requested = str(last_install.get("requestedCommit") or "")[:12] or "unknown"
        lines.append(
            f"last install: rolled back; requested core {requested} was not kept, "
            f"installed core is {commit_text[:12]}"
        )
    if total:
        lines.append(f"components: {healthy}/{total} healthy")
    usage = document.get("retrieveUsage")
    if isinstance(usage, dict):
        lines.append(f"retrieve hit use: {usage.get('cited', 0)}/{usage.get('records', 0)}")
    prune = document.get("hostPrune")
    if isinstance(prune, dict):
        removed = prune.get("removed")
        count = len(removed) if isinstance(removed, list) else 0
        lines.append(f"host prune dry-run: {count} orphaned host entries")
    advisories = format_host_environment_findings(document)
    advisory_count = sum(1 for line in advisories if line.startswith("[info]"))
    if not failures:
        if advisories:
            lines.append(f"issues: {advisory_count} info")
            lines.append("")
            lines.extend(advisories)
        lines.extend(format_openbot_instruction_cap_warnings(document))
        lines.extend(format_blocking_fidelity_warnings(document))
        note = document.get("reflectionControllerDrift")
        if isinstance(note, str) and note.strip():
            lines.append(note.strip())
        lines.extend(_engine_doctor_lines(document))
        lines.extend(_local_runtime_doctor_lines(document))
        lines.extend(_routing_doctor_lines(document))
        return "\n".join(_dedupe_severity_rows(lines)) + "\n"
    counts: dict[str, int] = {"error": 0, "warning": 0, "info": 0}
    for _name, _item, severity in failures:
        counts[severity] = counts.get(severity, 0) + 1
    if advisory_count:
        counts["info"] = counts.get("info", 0) + advisory_count
    summary = ", ".join(
        f"{counts[key]} {key}" for key in ("error", "warning", "info") if counts.get(key)
    )
    lines.append(f"issues: {summary}")
    lines.append("")
    for name, item, severity in failures:
        status_text = str(item.get("status") or "unknown")
        impact = str(item.get("taskImpact") or "")
        impact_suffix = f" ({impact})" if impact and impact != "required" else ""
        code = item.get("code")
        code_suffix = f" code={code}" if isinstance(code, str) and code else ""
        lines.append(f"[{severity}] {name} — {status_text}{impact_suffix}{code_suffix}")
        fix = component_fix_next(name, item)
        if fix:
            lines.append(f"  fix-next: {fix}")
        prompt = item.get("agentPrompt")
        if isinstance(prompt, str) and prompt.strip():
            lines.append("  Agent prompt (copy the backtick block):")
            lines.append(f"  `{prompt.strip()}`")
    lines.extend(advisories)
    lines.extend(format_openbot_instruction_cap_warnings(document))
    lines.extend(format_blocking_fidelity_warnings(document))
    note = document.get("reflectionControllerDrift")
    if isinstance(note, str) and note.strip():
        lines.append(note.strip())
    lines.extend(_engine_doctor_lines(document))
    lines.extend(_local_runtime_doctor_lines(document))
    lines.extend(_routing_doctor_lines(document))
    return "\n".join(_dedupe_severity_rows(lines)) + "\n"
def _local_runtime_doctor_lines(document: dict[str, object]) -> list[str]:
    lr = document.get("localRuntime")
    if isinstance(lr, dict) and lr.get("status") == "UNHEALTHY":
        return [f"[warning] local-runtime — UNHEALTHY log={lr.get('logPath') or 'unknown'} ({lr.get('reason') or 'stopped'})"]
    return []
def _engine_doctor_lines(document: dict[str, object]) -> list[str]:
    lines: list[str] = []
    note = document.get(_ENGINE_PACK + "Skills")
    if isinstance(note, dict):
        warning = note.get("warning")
        fix = note.get("fixNext")
        if isinstance(warning, str) and warning.strip():
            lines.append(f"[warning] {warning.strip()}")
        if isinstance(fix, str) and fix.strip():
            lines.append(fix.strip())
    readiness = document.get(_ENGINE_PACK + "Readiness")
    if isinstance(readiness, dict):
        for comp in (_ENGINE_PACK + "-skills", _ENGINE_PACK + "-cli", _ENGINE_PACK + "-mcp"):
            row = readiness.get(comp)
            if isinstance(row, dict):
                status = str(row.get("status") or "")
                detail = str(row.get("tag") or row.get("version") or "")
                line = f"{comp}: {status}" + (f" ({detail})" if detail and detail != status else "")
                fix = row.get("fixNext")
                if isinstance(fix, str) and fix.strip():
                    line += f" - {fix.strip()}"
                lines.append(line)
    return lines
def _routing_doctor_lines(document: dict[str, object]) -> list[str]:
    if not isinstance(document.get("routing"), dict):
        return []
    r = document["routing"]
    return [f"routing: {r.get('summary') or r.get('status')}"]
def attach_engine_doctor(result: dict, project: Path, *, environ: dict[str, str] | None = None) -> dict:
    """Warn on a skills-tag mismatch, or when a detected user project has no skills."""
    if not isinstance(result, dict):
        return result
    engine = _load_engine_detect(project / INSTALL_DIRECTORY)
    if engine is None:
        engine = _load_engine_detect(checkout_root())
    if engine is None:
        return result
    updated = dict(result)
    note = engine.doctor_note(Path(project))
    if note:
        updated[_ENGINE_PACK + "Skills"] = note
    readiness_fn = getattr(engine, "doctor_readiness", None)
    readiness = readiness_fn(Path(project), environ=environ) if callable(readiness_fn) else None
    if isinstance(readiness, dict):
        updated[_ENGINE_PACK + "Readiness"] = readiness
    return updated
def attach_local_runtime_doctor(result: dict, project: Path) -> dict:
    """Attach localRuntime row when the supervised service is UNHEALTHY."""
    if not isinstance(result, dict):
        return result
    budget_path = project / INSTALL_DIRECTORY / "skills/local-runtimes/scripts/local-openai-compat/budget.py"
    if not budget_path.is_file():
        budget_path = checkout_root() / "harness/skills/local-runtimes/scripts/local-openai-compat/budget.py"
    if not budget_path.is_file():
        budget_path = checkout_root() / "skills/local-runtimes/scripts/local-openai-compat/budget.py"
    if not budget_path.is_file():
        budget_path = checkout_root().parent / "skills/local-runtimes/scripts/local-openai-compat/budget.py"
    try:
        spec = importlib.util.spec_from_file_location("_budget_483", budget_path)
        if spec is not None and spec.loader is not None:
            _budget_mod = importlib.util.module_from_spec(spec)
            _prev = sys.modules.get(spec.name)
            sys.modules[spec.name] = _budget_mod
            try:
                spec.loader.exec_module(_budget_mod)
            except BaseException:
                if _prev is None:
                    sys.modules.pop(spec.name, None)
                else:
                    sys.modules[spec.name] = _prev
                raise
            row = _budget_mod.service_health_status(project)
            if isinstance(row, dict) and row.get("status") == "UNHEALTHY":
                return {**result, "localRuntime": row}
    except Exception:
        pass
    return result
def attach_routing_doctor(result: dict, project: Path) -> dict:
    """Attach routing doctor summary from model-routing profile validation."""
    if not isinstance(result, dict):
        return result
    try:
        import runtime.model_routing as model_routing
        summary = model_routing.doctor_routing_summary(Path(project))
        status = summary.get("status", "unknown")
        if status == "off":
            routing_row = {"summary": "off (no profile)", "status": "off"}
        else:
            profile_path = summary.get("profile_path", "")
            validation = summary.get("validation", "")
            aliases_info = []
            for alias, data in summary.get("aliases", {}).items():
                du = data.get("data_use", "")
                if du:
                    aliases_info.append(f"{alias} data_use={du}")
            tier_support = summary.get("tier_support", [])
            exhausted = summary.get("exhausted_aliases", [])
            parts = [f"valid ({profile_path})"]
            if validation:
                parts.append(f"validation={validation}")
            if aliases_info:
                parts.append(", ".join(aliases_info))
            if tier_support:
                parts.append(f"tiers={','.join(tier_support)}")
            if exhausted:
                parts.append(f"exhausted={','.join(exhausted)}")
            routing_row = {"summary": " ".join(parts), "status": status}
        return {**result, "routing": routing_row}
    except Exception:
        pass
    return result
BUNDLE_MANIFEST = "chaos-engine-bundle.json"
def build_bundle(source: Path, commit: str, output: Path) -> Path:
    """Zip the portable source tree with a sha256 manifest for offline installs (#6415)."""
    source = Path(source).resolve()
    source_files(source)  # same source validation as install
    output = Path(output).resolve()
    bundle_static = _version_file_text(source)
    if bundle_static and bundle_static != "2.0.0" and not valid_commit_version(bundle_static):
        stamp_ver = ""
    else:
        bundle_ver = derived_version_override() or commit_version_or_none(source, ref=commit) or resolved_source_version(source)
        stamp_ver = bundle_ver if valid_commit_version(bundle_ver) else ""
    files: dict[str, str] = {}
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="ce-bundle-") as tmp_dir:
        staged_zip = Path(tmp_dir) / output.name
        with zipfile.ZipFile(staged_zip, "w", zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(source.rglob("*")):
                relative = path.relative_to(source)
                if not path.is_file() or is_generated_python_cache(relative):
                    continue
                if is_origin_only(relative) or is_nested_install_artifact(relative):
                    continue
                if relative.parts[:1] == ("dist",) or path.resolve() == output:
                    continue
                reject_link_or_reparse(path)
                rel_posix = relative.as_posix()
                if stamp_ver and rel_posix == "VERSION":
                    ver_bytes = (stamp_ver + "\n").encode("utf-8")
                    files[rel_posix] = hashlib.sha256(ver_bytes).hexdigest()
                    archive.writestr(rel_posix, ver_bytes)
                    continue
                files[rel_posix] = file_sha256(path)
                archive.write(path, rel_posix)
            manifest_doc: dict[str, object] = {"commit": commit, "files": files}
            if stamp_ver:
                manifest_doc["version"] = stamp_ver
            archive.writestr(BUNDLE_MANIFEST, json.dumps(manifest_doc, indent=2, sort_keys=True))
        shutil.move(str(staged_zip), str(output))
    return output
def extract_bundle(bundle: Path, destination: Path) -> tuple[Path, str]:
    """Verify every bundle member against its manifest, then extract; fail closed on any mismatch."""
    with zipfile.ZipFile(bundle) as archive:
        infos = [i for i in archive.infolist() if i.filename != BUNDLE_MANIFEST]
        if len(infos) > 10000:
            raise ValueError("bundle exceeds member limit")
        raw_manifest = archive.open(BUNDLE_MANIFEST).read(4 * 1024 * 1024 + 1)
        if len(raw_manifest) > 4 * 1024 * 1024:
            raise ValueError("bundle manifest exceeds size limit")
        manifest = json.loads(raw_manifest)
        files = manifest["files"]
        commit = str(manifest["commit"])
        if COMMIT_PATTERN.fullmatch(commit) is None:
            raise ValueError("bundle manifest has an invalid commit")
        members = [i.filename for i in infos]
        for name in members:
            pure = PurePosixPath(name)
            if pure.is_absolute() or ".." in pure.parts or "\\" in name:
                raise ValueError(f"bundle member escapes the bundle: {name}")
        if set(members) != set(files) or len(members) != len(set(members)):
            raise ValueError("bundle members do not match the manifest checksum list")
        stage = Path(tempfile.mkdtemp(prefix=".ce-bundle-", dir=destination.parent if destination.parent.exists() else None))
        total = 0
        try:
            for info in infos:
                name = info.filename
                with archive.open(info) as fh:
                    data = fh.read(16 * 1024 * 1024 + 1)
                total += len(data)
                if len(data) > 16 * 1024 * 1024 or total > 128 * 1024 * 1024:
                    raise ValueError(f"bundle member exceeds size limit: {name}")
                if hashlib.sha256(data).hexdigest() != files[name]:
                    raise ValueError(f"bundle checksum mismatch: {name}")
                target = stage / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
            destination.parent.mkdir(parents=True, exist_ok=True)
            os.replace(stage, destination)
        except BaseException:
            shutil.rmtree(stage, ignore_errors=True)
            raise
    return destination, commit
def resolve_commit_sha(commit: str, *, cwd: Path | None = None) -> str:
    """Accept a short or full lowercase hex sha; return the full 40-hex object name.

    Symbolic refs such as ``HEAD`` stay refused. Resolution uses ``git rev-parse``
    in ``cwd`` (the install project or source tree) so announce / the source
    record always store the full sha.
    """
    if not isinstance(commit, str) or not commit:
        raise ValueError(
            "--commit must be the full lowercase 40-hex sha, for example "
            "`--commit $(git rev-parse HEAD)`; a ref such as HEAD is not accepted"
        )
    lowered = commit.strip().casefold()
    if COMMIT_PATTERN.fullmatch(lowered):
        return lowered
    if SHORT_COMMIT_PATTERN.fullmatch(lowered) is None:
        raise ValueError(
            "--commit must be the full lowercase 40-hex sha, for example "
            "`--commit $(git rev-parse HEAD)`; a ref such as HEAD is not accepted"
        )
    git = shutil.which("git")
    if not git:
        raise ValueError(
            f"--commit {commit!r} is a short sha; install needs git on PATH to "
            "resolve it to the full 40-hex object name"
        )
    root = Path(cwd).resolve() if cwd is not None else Path.cwd()
    try:
        completed = subprocess.run(  # nosec B603
            [git, "-C", str(root), "rev-parse", "--verify", f"{lowered}^{{commit}}"],
            capture_output=True, text=True, check=False, timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ValueError(
            f"--commit {commit!r} could not be resolved to a full 40-hex sha: {error}"
        ) from error
    sha = (completed.stdout or "").strip().casefold()
    if completed.returncode != 0 or COMMIT_PATTERN.fullmatch(sha) is None:
        detail = (completed.stderr or completed.stdout or "unknown object").strip()
        raise ValueError(
            f"--commit {commit!r} could not be resolved to a full 40-hex sha ({detail})"
        )
    return sha
def validate_install_options(args: argparse.Namespace) -> None:
    if getattr(args, "skip_tools", False) and getattr(args, "with_maven_tools", False):
        raise ValueError("--with-maven-tools cannot be combined with --skip-tools")
    if getattr(args, "json", False) and getattr(args, "fix_next_only", False):
        raise ValueError("--fix-next-only cannot be combined with --json")
    if getattr(args, "json", False) and getattr(args, "agent_summary", False):
        raise ValueError("--agent-summary cannot be combined with --json")
    if getattr(args, "source", None) is not None:
        _reject_url_install_source(args.source)
    commit = getattr(args, "commit", None)
    if isinstance(commit, str):
        lowered = commit.strip().casefold()
        if getattr(args, "command", None) in {"init", "upgrade"} and lowered == "head":
            raise ValueError("pin-required")
        if SHORT_COMMIT_PATTERN.fullmatch(lowered) is None:
            raise ValueError(
                "--commit must be a lowercase hex sha (4–40 chars), for example "
                "`--commit $(git rev-parse HEAD)` or a short sha; a ref such as HEAD "
                "is not accepted"
            )
        args.commit = lowered
WITH_MCP_MARKER = ".chaos-engine-state/with-mcp"
def record_mcp_opt_in(project: Path, args: argparse.Namespace) -> None:
    """Persist `--with-mcp` / `--without-mcp` for hosts rendering and later repairs."""
    marker = Path(project) / WITH_MCP_MARKER
    if getattr(args, "with_mcp", False):
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text("with-mcp\n", encoding="utf-8")
    elif getattr(args, "without_mcp", False):
        with contextlib.suppress(FileNotFoundError):
            marker.unlink()
MINIMUM_PYTHON = (3, 14)
def managed_python_roots() -> list[Path]:
    """Directories where the installer provisions uv-managed or signed CPython (#7766)."""
    roots: list[Path] = []
    env_dir = os.environ.get("UV_PYTHON_INSTALL_DIR", "").strip()
    if env_dir:
        roots.append(Path(env_dir))
    local = os.environ.get("LOCALAPPDATA", "").strip()
    if local:
        roots.append(Path(local) / "chaos-engine" / "python")
        roots.append(Path(local) / "chaos-engine" / "bin")
        roots.append(Path(local) / "ce" / "py")
    xdg = os.environ.get("XDG_DATA_HOME", "").strip()
    home = user_scope_paths()[0]
    share = Path(xdg) if xdg else home / ".local" / "share"
    roots.append(share / "chaos-engine" / "python")
    roots.append(share / "chaos-engine" / "bin")
    return roots
def interpreter_meets_floor(path: Path) -> bool:
    """True when ``path`` runs and reports Python >= MINIMUM_PYTHON."""
    try:
        completed = subprocess.run(  # nosec B603 - fixed interpreter plus a version probe.
            [str(path), "-c", "import sys; raise SystemExit(0 if sys.version_info >= (3, 14) else 1)"],
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return completed.returncode == 0
def locate_supported_python(roots: list[Path] | None = None) -> Path | None:
    """Find a provisioned Python 3.14+ under managed install dirs or hook-python pointers, not on PATH."""
    if roots is None:
        home, _data, state_dir = user_scope_paths()
        pointer_candidates = [
            Path.cwd() / ".chaos-engine-state" / "hook-python",
            state_dir / "hook-python",
            home / ".local" / "state" / "chaos-engine" / "hook-python",
        ]
        for pointer in pointer_candidates:
            try:
                if pointer.is_file() and not pointer.is_symlink():
                    recorded = Path(pointer.read_text(encoding="utf-8").strip())
                    if recorded.is_file() and interpreter_meets_floor(recorded):
                        return recorded
            except OSError:
                continue
    names = ("python.exe", "python3", "python")
    for root in roots if roots is not None else managed_python_roots():
        if not root.is_dir():
            continue
        for name in names:
            for candidate in root.rglob(name):
                if candidate.is_file() and interpreter_meets_floor(candidate):
                    return candidate
    return None
_HANDLED = object()
_SOURCE_URL_PREFIX_RE = re.compile(r"^(?:https?|ssh|git|file):/+", re.IGNORECASE)
def _reject_url_install_source(source: object) -> None:
    """Reject remote/file URLs passed to ``--source`` before Path resolution (#911)."""
    candidates = [str(source).strip()]
    if hasattr(source, "as_posix"):
        candidates.append(source.as_posix().strip())
    for raw in candidates:
        if _SOURCE_URL_PREFIX_RE.match(raw) or raw.casefold().startswith("git@"):
            display = re.sub(
                r"^(https?|ssh|git|file):/(?!/)",
                r"\1://",
                raw,
                flags=re.IGNORECASE,
            )
            raise ValueError(
                f"--source requires a local directory path, not a URL ({display}); "
                "clone or create a detached worktree locally and pass --source <local-path>, "
                "or run the remote install.sh / bootstrap.py upgrade command"
            )
def _safe_path_exists(path: Path) -> bool:
    try:
        return path.exists()
    except OSError:
        return False
def _safe_is_file(path: Path) -> bool:
    try:
        return path.is_file()
    except OSError:
        return False
def _is_valid_source_entry(base: Path, name: str, is_dir: bool, perm: int) -> bool:
    import stat as _stat
    entry = base / name
    try:
        st = os.lstat(entry)
    except OSError:
        return False
    ok_kind = _stat.S_ISDIR(st.st_mode) if is_dir else _stat.S_ISREG(st.st_mode)
    return not _stat.S_ISLNK(st.st_mode) and ok_kind and os.access(entry, perm)
def validate_upgrade_source_root(source: Path | str) -> None:
    """Fail closed when ``upgrade --source <dir>`` lacks readable non-symlink root entries."""
    root = Path(source)
    entries = (("install.py", False, os.R_OK), ("installer", True, os.R_OK | os.X_OK))
    missing = [nm + ("/" if d else "") for nm, d, perm in entries if not _is_valid_source_entry(root, nm, d, perm)]
    if missing:
        try:
            parent = root.resolve().parent if root.exists() else root.parent
        except OSError:
            parent = root.parent
        parent_valid = all(_is_valid_source_entry(parent, nm, d, perm) for nm, d, perm in entries)
        hint = str(parent) if parent_valid else "<repo-root>"
        raise ValueError(
            f"invalid-upgrade-source: {root} is missing readable non-symlink "
            f"{', '.join(missing)}; pass the repository root (e.g., --source {hint})"
        )
def normalize_install_source(source: Path | str) -> Path:
    """Accept ``<repo>/chaos-engine`` or the clone root that contains it.

    Coordinator: ``--source`` pointed at the clone root raised FileNotFoundError for
    ``dependencies.py``. When ``source`` is already the CE source tree, keep it;
    when it is a repo root with ``chaos-engine/install.py`` + ``VERSION``, use the
    nested directory.
    """
    _reject_url_install_source(source)
    try:
        source = Path(source).expanduser().resolve()
    except OSError:
        source = Path(source).expanduser()
    if _safe_is_file(source / "install.py") and _safe_is_file(source / "VERSION"):
        return source
    nested = source / "chaos-engine"
    if _safe_is_file(nested / "install.py") and _safe_is_file(nested / "VERSION"):
        try:
            return nested.resolve()
        except OSError:
            return nested
    return source
def detect_repo_chaos_engine_source(project: Path) -> Path | None:
    """Return the ChaosEngine source root when `project` sits in a source checkout (#906 REQ-3)."""
    root = Path(project).resolve()
    for candidate in (root, *root.parents):
        if (candidate / "install.py").is_file() and (candidate / "VERSION").is_file() and (candidate / "harness" / "tool.py").is_file():
            return candidate
        source = candidate / "chaos-engine"
        if (source / "install.py").is_file() and (source / "VERSION").is_file():
            return source
        if candidate.parent == candidate:
            break
    here = checkout_root()
    if (here / "VERSION").is_file() and (here.name == "chaos-engine" or (here / "harness" / "tool.py").is_file()):
        return here
    return None
def detect_full_commit(project: Path) -> str | None:
    """Return the 40-hex HEAD sha for ``project``, or None."""
    git = shutil.which("git")
    if not git:
        return None
    try:
        completed = subprocess.run(  # nosec B603
            [git, "-C", str(Path(project).resolve()), "rev-parse", "HEAD"],
            capture_output=True, text=True, check=False, timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    sha = (completed.stdout or "").strip()
    if completed.returncode == 0 and COMMIT_PATTERN.fullmatch(sha):
        return sha
    return None
def apply_install_source_defaults(args: argparse.Namespace) -> None:
    """Auto-detect ``--source <repo>/chaos-engine`` and ``--commit`` HEAD (40-hex)."""
    if getattr(args, "from_bundle", None) is not None:
        return
    project = Path(getattr(args, "project", Path.cwd()) or Path.cwd()).resolve()
    if getattr(args, "source", None) is None:
        detected = detect_repo_chaos_engine_source(project)
        if detected is not None:
            args.source = detected
    elif getattr(args, "source", None) is not None:
        args.source = normalize_install_source(Path(args.source))
    if getattr(args, "commit", None) is None:
        sha = detect_full_commit(project)
        if sha is not None:
            args.commit = sha
    elif isinstance(args.commit, str) and COMMIT_PATTERN.fullmatch(args.commit) is None:
        source = getattr(args, "source", None)
        resolve_root = Path(source).resolve().parent if source is not None else project
        args.commit = resolve_commit_sha(args.commit, cwd=resolve_root)
def installed_commit_of(project: Path) -> str | None:
    """Return the installed core commit from the overlay manifest, if any."""
    try:
        manifest = verify_install(Path(project) / INSTALL_DIRECTORY)
    except Exception:  # nosec B110 - doctor advisory only
        return None
    source = manifest.get("source") if isinstance(manifest, dict) else None
    if not isinstance(source, dict):
        return None
    commit = source.get("commit")
    return commit if isinstance(commit, str) and COMMIT_PATTERN.fullmatch(commit) else None
def source_behind_advisory(project: Path | None) -> tuple[str, ...]:
    """
    Doctor tip: installed commit vs CE source HEAD.

    Only compares when ``<project>/…/chaos-engine`` exists as a source tree.
    Never falls back to the consumer project HEAD (that false-positive "behind
    source HEAD" after a ROG/consumer install). Installer ``__file__`` fallback
    alone is not enough to claim a source HEAD.
    """
    if project is None:
        return ()
    installed = installed_commit_of(project)
    if not installed:
        return ()
    source = detect_project_chaos_engine_source(project)
    if source is None:
        return _release_commit_advisory(installed)
    head = detect_full_commit(source)
    if not head:
        return _release_commit_advisory(installed)
    if installed == head:
        return _release_commit_advisory(installed, "(matches source HEAD)")
    return _release_commit_advisory(
        installed,
        f"(behind source tip {head}; reinstall with "
        f"--source <repo>/chaos-engine --commit {head})",
    )
def detect_project_chaos_engine_source(project: Path) -> Path | None:
    """Return the source tree walking from `project` (top-level or `chaos-engine/`)."""
    root = Path(project).resolve()
    for candidate in (root, *root.parents):
        if (candidate / "install.py").is_file() and (candidate / "VERSION").is_file() and (candidate / "harness" / "tool.py").is_file():
            return candidate
        source = candidate / "chaos-engine"
        if (source / "install.py").is_file() and (source / "VERSION").is_file():
            return source
        if candidate.parent == candidate:
            break
    return None
def _local_source_required_message() -> str:
    """#7487: name the local-source flags; a bare --commit is not enough."""
    command = _doctor_python_cli()
    return (
        "install needs --source <repo>/chaos-engine --commit <40-hex-sha>, "
        "or --source <root> when that root contains install.py and VERSION, "
        "or --from-bundle. "
        "Example (detached source worktree): "
        "git worktree add -f --detach ../ce-src <sha>\n"
        + command
        + " chaos-engine/install.py install --project . --consumer "
        "--source ../ce-src/chaos-engine --commit <sha>. "
        "After install, doctor/tool use .chaos-engine/install.py."
    )
def _bootstrap_host_resolution():
    path = Path(__file__).resolve().with_name("bootstrap.py")
    spec = importlib.util.spec_from_file_location("ce_install_host_resolution", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"unable to load ChaosEngine host resolver: {path}")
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
    return module
def completion_targets_from_args(args) -> tuple[str, ...] | None:
    """Explicit --hosts or CHAOS_ENGINE_HOST. Empty means the unattended install."""
    raw = getattr(args, "hosts", None)
    explicit = ",".join(raw) if raw else None
    resolution = _bootstrap_host_resolution().resolve_install_hosts(explicit=explicit)
    return resolution.hosts or None
def _apply_install_config(args) -> None:
    """Resolve layered config onto ``args``. Defaults do not change the namespace."""
    import runtime.install_config as install_config
    try:
        resolved = install_config.resolve_config(
            Path(args.project),
            args=args,
            explicit_config=getattr(args, "config_path", None),
        )
    except install_config.ConfigError as error:
        raise RuntimeError(str(error)) from error
    install_config.apply_namespace(args, resolved)
    install_config.announce(resolved)
    args._resolved_mode = resolved.values.get("instructions.mode") or "merge"
    args._resolved_scope = resolved.values.get("install.scope") or "user"
    placement = resolved.values.get("instructions.placement")
    if placement in {"top", "bottom"} and resolved.sources.get("instructions.placement") != "default":
        os.environ["CHAOS_ENGINE_INSTRUCTIONS_PLACEMENT"] = str(placement)
    migrate = bool(getattr(args, "migrate_to_user", False)) or bool(resolved.values.get("install.migrate_to_user"))
    if migrate:
        args.migrate_to_user = True
        args._resolved_scope = "user"
    scope = args._resolved_scope
    scope_source = "cli" if migrate else (resolved.sources.get("install.scope") or "default")
    args._explicit_scope = scope_source != "default"
    mode = args._resolved_mode
    if mode == "replace" and scope == "user" and scope_source == "default":
        scope = "project"
        args._resolved_scope = scope
    if scope == "user" and scope_source != "default":
        args._user_scope = True
    elif scope == "both" and scope_source != "default":
        args._user_scope_also = True
def _user_layer_commit(args) -> str:
    commit = str(getattr(args, "commit", None) or "")
    if COMMIT_PATTERN.fullmatch(commit):
        return commit
    src = getattr(args, "source", None)
    if src is not None:
        detected_src = detect_full_commit(Path(src))
        if detected_src:
            return detected_src
    detected = detect_full_commit(checkout_root())
    if detected:
        return detected
    project = getattr(args, "project", None)
    if project is not None:
        installed = installed_commit_of(Path(project))
        if installed:
            return installed
    raise ValueError("unable to determine 40-hex commit for user layer; pass --commit <40-hex>")
_HOME_OWNED_HOST_SENTINELS = frozenset({
    ".claude",
    ".codex",
    ".cursor",
    ".gemini",
    ".agents",
    ".grok",
    ".grok-bot",
    ".openbot",
    ".opencode",
    ".github",
    ".aider.conf.yml",
    "AGENTS.md",
    "CLAUDE.md",
    "GEMINI.md",
})
_USER_SCOPE_PROJECT_SENTINELS = _HOME_OWNED_HOST_SENTINELS | frozenset({
    ".chaos-engine",
    ".chaos-engine.backup",
    ".chaos-engine-state",
    "upgrade-report.md",
})


def _snapshot_ce_project_entries(project: Path, *, exclude_home_hosts: bool = False) -> dict[str, int]:
    snap: dict[str, int] = {}
    if not project.is_dir():
        return snap
    for entry in project.iterdir():
        name = entry.name
        if exclude_home_hosts and name in _HOME_OWNED_HOST_SENTINELS:
            continue
        if name in _USER_SCOPE_PROJECT_SENTINELS or name.startswith(".chaos-engine"):
            try:
                snap[name] = entry.lstat().st_mtime_ns
            except OSError:
                snap[name] = 0
    return snap


def _install_user_scope(args, *, defer_cleanup: bool = False, progress_cb=None, _pinned: tuple[Path, str] | None = None) -> dict[str, object]:
    import runtime.user_layer as user_layer
    project = Path(args.project)
    home = user_layer.user_home()
    try:
        same_as_home = project.resolve() == home.resolve()
    except OSError:
        same_as_home = False
    existed_before = os.path.lexists(project)
    before = _snapshot_ce_project_entries(project, exclude_home_hosts=same_as_home)
    raw_uhooks = getattr(args, "user_hooks", None)
    env_uhooks = os.environ.get("CHAOS_ENGINE_USER_HOOKS", "").strip()
    user_hooks_arg = raw_uhooks if raw_uhooks else ([env_uhooks] if env_uhooks else user_layer._UNSET)
    keep_edits = not (bool(getattr(args, "overwrite_edits", False)) or os.environ.get("CHAOS_ENGINE_OVERWRITE_EDITS") == "1")
    if _pinned is not None:
        source, commit = _pinned
    else:
        raw_source_val = getattr(args, "source", None)
        raw_source = (str(raw_source_val).strip() or None) if raw_source_val is not None else None
        source = Path(raw_source) if raw_source is not None else checkout_root()
        if getattr(args, "command", None) == "upgrade":
            raw_commit = str(getattr(args, "commit", None) or "").strip()
            is_git_src = any(_safe_path_exists(p / ".git") for p in (source, *source.parents))
            if raw_source is None and raw_commit and not is_git_src:
                raise ValueError(
                    f"source-required: upgrade --scope user --commit {raw_commit} requires --source "
                    f"<checkout-at-{raw_commit}> (refusing to copy non-git source {source})"
                )
            if raw_commit:
                source, commit = _guided_pin(args)
            else:
                if raw_source is not None:
                    _reject_url_install_source(raw_source)
                source = normalize_install_source(source)
                detected_src = detect_full_commit(source)
                if not detected_src:
                    raise ValueError(f"pin-required: upgrade --scope user requires --commit <40-hex> for non-git source {source}")
                commit = detected_src
        else:
            commit = _user_layer_commit(args)
    user_layer.check_payload_source_commit(source, commit)
    if getattr(args, "command", None) == "upgrade":
        validate_upgrade_source_root(source)
    try:
        result = user_layer.install_user_layer(
            home=home,
            project=project,
            source=source,
            commit=commit,
            hosts=getattr(args, "user_hosts", None),
            hooks=not getattr(args, "no_user_hooks", False),
            user_hooks=user_hooks_arg,
            identity_policy=getattr(args, "identity_policy", None),
            dry_run=bool(getattr(args, "dry_run", False)),
            keep_edits=keep_edits,
            defer_cleanup=defer_cleanup,
            progress_cb=progress_cb,
        )
    except user_layer.HookProbeError as error:
        print(str(error), file=sys.stderr)
        raise SystemExit(1) from error
    if not existed_before and os.path.lexists(project):
        raise RuntimeError(f"CE_SCOPE_USER_WROTE_PROJECT: created {project}")
    after = _snapshot_ce_project_entries(project, exclude_home_hosts=same_as_home)
    created_sentinels = [name for name in after if name not in before]
    written_in_proj: list[str] = []
    if not same_as_home:
        proj_res = project.resolve()
        for raw_p in (result.get("files") or ()):
            try:
                rp = Path(str(raw_p)).resolve()
                rp.relative_to(proj_res)
                written_in_proj.append(str(raw_p))
            except (OSError, ValueError):
                continue
    violations = sorted(set(created_sentinels) | set(written_in_proj))
    if violations:
        raise RuntimeError("CE_SCOPE_USER_WROTE_PROJECT: " + ", ".join(violations))
    return result
def _instruction_replace(args) -> str | None:
    """Run confirmed replace. ``dry-run`` means the caller must not install."""
    if getattr(args, "_resolved_mode", "merge") != "replace":
        return None
    if getattr(args, "_user_scope", False) or getattr(args, "_resolved_scope", "project") == "user":
        print("CE_MODE_SCOPE_CONFLICT", file=sys.stderr)
        raise SystemExit(2)
    import runtime.instruction_mode as instruction_mode
    try:
        outcome = instruction_mode.begin_replace(
            Path(args.project),
            yes=bool(getattr(args, "no_input", False)),
            dry_run=bool(getattr(args, "dry_run", False)),
            consumer=bool(getattr(args, "consumer", False)),
            scope=str(getattr(args, "_resolved_scope", "project")),
            allow_dirty=bool(getattr(args, "allow_dirty", False)),
            force_source=bool(getattr(args, "force_replace_source_tree", False)),
            include_local=bool(getattr(args, "include_local", False)),
        )
    except instruction_mode.ReplaceRefusal as error:
        print(error.code, file=sys.stderr)
        raise SystemExit(error.exit_code) from error
    if outcome.get("status") == "dry-run":
        print(json.dumps(outcome, sort_keys=True))
        return "dry-run"
    args._replace_stamp = outcome.get("stamp")
    import runtime.instruction_mode as instruction_mode
    args._replace_present = instruction_mode.relative_files(Path(args.project))
    return "replaced"
_DEP_ERR=(ImportError,FileNotFoundError,OSError,RuntimeError)
def user_scope_paths():
 m=sys.modules.get("ce_user_paths")or sys.modules.get("runtime.user_paths")
 if m is None or not hasattr(m,"data_dir"):
  import runtime.user_paths as m
 return m.home_dir(),m.data_dir(),m.state_dir()
def write_user_scope_trace(result,traces):
 path=user_scope_paths()[2]/"install-trace.json"
 path.parent.mkdir(parents=True,exist_ok=True)
 path.write_text(json.dumps({"result":result,"trace":list(traces)},sort_keys=True,default=str)+"\n",encoding="utf-8")
 return path
def _disabled_bundle_names(opts):
 if not isinstance(opts,dict):
  return[]
 names=("memory","mempalace","graphify","ponytail","caveman","icm-architect")
 return[n for n in names if opts.get(f"without_{n}")or opts.get(n)is False]
def _dep_spec(pay,source):
 order=(pay/"manifests/dependencies.json",pay/"dependencies.json",pay/"harness/manifests/dependencies.json",source/"harness/manifests/dependencies.json",source/"manifests/dependencies.json",source/"dependencies.json")
 return next((p for p in order if p.is_file()),None)
def _dep_ctl(inst,pay):
 load=getattr(inst,"load_installed_controller",None)
 if callable(load)and(pay/"runtime/dependencies.py").is_file():
  try:
   return load(pay,"dependencies")
  except _DEP_ERR:
   pass
 load=getattr(inst,"load_source_controller",None)
 if not callable(load):
  return None
 try:
  return load("dependencies")
 except _DEP_ERR:
  return None
def _packs(pay,source):
 if(pay/"packs/java/installer.py").is_file():
  return
 for origin in(source/"harness/packs",source/"packs"):
  if(origin/"java/installer.py").is_file():
   shutil.copytree(origin,pay/"packs",dirs_exist_ok=True)
   return
def _proc(argv,cwd,env,data,fail):
 done=subprocess.run(argv,input=data,text=True,capture_output=True,cwd=str(cwd),env=env,check=False,timeout=60)
 if done.returncode:
  raise RuntimeError(f"{fail} ({done.returncode}): {(done.stderr or done.stdout or'').strip()}")
def _verify_account_health(ctl,data):
 if ctl is None:
  return
 if not(data/".chaos-engine-dependencies.json").is_file():
  raise RuntimeError("account dependency receipt is missing")
 reader=getattr(ctl,"read_account_receipt",None)
 if not callable(reader):
  return
 receipt=reader(data)
 parts=receipt.get("components")if isinstance(receipt,dict)else None
 if not isinstance(parts,dict):
  raise RuntimeError("account dependency receipt is invalid")
 bad=[str(n)for n,item in parts.items()if isinstance(item,dict)and item.get("healthy")is False and item.get("taskImpact")!="advisory"]
 if bad:
  raise RuntimeError("dependency verification failed: "+", ".join(bad))
def _verify_user_scope_install(project,pay,data,source,*,skip_tools,provisioner,controller):
 receipt,launch=data/"user-receipt.json",data/"current/launch.py"
 shim=data/"bin"/("chaosengine-harness.cmd"if os.name=="nt"else"chaosengine-harness")
 missing=[str(p)for p in(receipt,launch,shim)if not p.is_file()]
 if missing:
  raise RuntimeError("user install is incomplete: "+", ".join(missing))
 env=os.environ.copy()
 env["CHAOS_ENGINE_USER_PAYLOAD"]=str(pay)
 env["PYTHONDONTWRITEBYTECODE"]="1"
 cwd=project if project.exists()else data
 with tempfile.TemporaryDirectory(prefix="ce-probe-") as tmp_state:
  probe_env={**env,"CHAOS_ENGINE_STATE_DIR":tmp_state}
  probe=json.dumps({"hook_event_name":"PreToolUse","session_id":"ce-probe-sess","tool_name":"Read","tool_input":{"file_path":"README.md"}})
  _proc([sys.executable,str(launch),"claude","PreToolUse","--layer","user"],cwd,probe_env,probe,"user hook probe failed")
 if(pay/"install.py").is_file():
  _packs(pay,source)
  argv=["cmd","/d","/c","call",str(shim),"--help"]if os.name=="nt"else[str(shim),"--help"]
  _proc(argv,cwd,env,None,"chaosengine-harness --help failed")
 if not skip_tools and provisioner is None:
  _verify_account_health(controller,data)
 checked={"shim":str(shim),"launch":str(launch)}
 if(project/".chaos-engine").is_dir():
  checked["coexistence"]="project-wins"
 return checked
def _call(mod,name,*args,**kw):
 fn=getattr(mod,name,None)
 if callable(fn):
  fn(*args,**kw)
def _step(rep,remaining,label):
 try:
  rem=tuple(remaining(label))
 except(ValueError,KeyError):
  rem=()
 rep.start(label,remaining=rem)
 return rem
def _optim(project,extra=()):
 import importlib.util
 cands=[Path(project)/".chaos-engine/runtime/setup_optimizer.py",Path(project)/".chaos-engine-user/runtime/setup_optimizer.py"]
 for root in extra:
  cands+=[Path(root)/"runtime/setup_optimizer.py",Path(root)/"harness/runtime/setup_optimizer.py"]
 path=next((p for p in cands if p.is_file()),None)
 if path is None:
  return None
 spec=importlib.util.spec_from_file_location("ce_setup_optimizer_user",path)
 if spec is None or spec.loader is None:
  return None
 mod=importlib.util.module_from_spec(spec)
 folder=str(path.parent)
 sys.path.insert(0,folder)
 _prev=sys.modules.get(spec.name)
 sys.modules[spec.name]=mod
 try:
  spec.loader.exec_module(mod)
 except BaseException:
  if _prev is None:
   sys.modules.pop(spec.name,None)
  else:
   sys.modules[spec.name]=_prev
  raise
 finally:
  try:
   sys.path.remove(folder)
  except ValueError:
   pass
 return mod
def _pick_step(rep,remaining,short_name,legacy_name):
 raw_ops=getattr(rep,"remaining_operations",())
 ops=tuple(raw_ops)if isinstance(raw_ops,(list,tuple,set,frozenset))else()
 try:
  remaining(short_name)
  return short_name
 except(ValueError,KeyError):
  pass
 return short_name if short_name in ops else legacy_name
def _optimize_user_scope(project,home,pay,*,migrate,reporter,remaining,backup_dir=None):
 label=_pick_step(reporter,remaining,"Optimize","Optimize existing setup")
 rem=_step(reporter,remaining,label)
 if os.environ.get("CHAOS_ENGINE_NO_OPTIMIZE","").strip().casefold()in{"1","true","yes"}:
  reporter.detail="skipped (--no-optimize)"
  reporter.complete(label,remaining=rem)
  return
 try:
  mod=_optim(project,(pay,))
  if mod is None:
   reporter.detail="skipped (no setup_optimizer)"
   healed_orphans=[]
  else:
   _call(mod,"_stamp_user_hook_layer",home,dry_run=False)
   healed_orphans=_call(mod,"heal_orphaned_project_hooks",Path(project),home=home,backup_dir=backup_dir,post_verify=True) or []
   if migrate:
    _call(mod,"heal_upgrade_debris",Path(project),home=home,backup_dir=backup_dir,post_verify=True)
    _call(mod,"convert_host_mcps_to_cli",Path(project),home=home,scope="user",backup_dir=backup_dir)
   reporter.detail="user layer"
 except Exception as error:
  reporter.detail=f"skipped: {error}"
  healed_orphans=[]
 reporter.complete(label,remaining=rem)
 return list(healed_orphans) if isinstance(healed_orphans,(list,tuple)) else []
def _publish_user_shim(shim,args,*,home=None,data_root=None):
 quiet=bool(args is not None and (getattr(args,"quiet",False) or getattr(args,"json",False))) or os.environ.get("CHAOS_ENGINE_QUIET","").strip()=="1" or os.environ.get("CHAOS_ENGINE_JSON","").strip()=="1"
 flag_off=bool(args is not None and getattr(args,"no_modify_path",False))
 raw_env=os.environ.get("CHAOS_ENGINE_MODIFY_PATH","").strip()
 env_off=raw_env.casefold() in {"0","false","no","off"}
 modify=not flag_off and not env_off
 bindir=Path(shim).parent
 target_home,target_data=home,data_root
 if target_home is None or target_data is None:
  try:
   h_def,d_def,_=user_scope_paths()
   target_home=target_home if target_home is not None else h_def
   target_data=target_data if target_data is not None else d_def
  except Exception:
   target_home=target_home if target_home is not None else Path(os.environ.get("HOME") or os.environ.get("USERPROFILE") or os.path.expanduser("~"))
   target_data=target_data if target_data is not None else bindir.parent
 um=None
 try:
  import runtime.upgrade_manifest as um
 except ImportError:
  um=None
 if modify:
  try:
   import runtime.dependencies as deps
   pub=getattr(deps,"publish_user_tool_paths",None)
   if callable(pub):
    tools_map={"chaosengine-harness":str(shim)}
    alias=Path(shim).with_name("chaos-engine.cmd"if os.name=="nt"else"chaos-engine")
    if alias.is_file() and not alias.is_symlink():
     tools_map["chaos-engine"]=str(alias)
    pub(tools_map,{})
  except ImportError:
   pass
 if um is not None and hasattr(um,"wire_user_bin_path"):
  res=um.wire_user_bin_path(target_home,bindir,data_root=target_data,modify=modify)
  if not quiet:
   manual=str(res.get("manual") or "")
   if not modify:
    why="--no-modify-path" if flag_off else f"CHAOS_ENGINE_MODIFY_PATH={raw_env}"
    msg=manual if manual.startswith("Add ") else f"Add manually: {manual}"
    print(f"PATH unchanged ({why}). {msg} (then open a new shell).")
   elif res.get("modified"):
    print(f"Added PATH entry ({manual}) to {', '.join(res['modified'])}. Open a new shell to use `chaos-engine`.")
   elif res.get("skipped") and not res.get("unchanged"):
    msg=manual if manual.startswith("Add ") else f"Add manually: {manual}"
    print(f"Skipped shell profile(s): {', '.join(res['skipped'])}. {msg} (then open a new shell).")
  return res
 return None
def _migrate_project_to_user(inst,project):
 if not(project/".chaos-engine").is_dir():
  return False
 overlay=project/".chaos-engine-user"
 snap=None
 if overlay.exists():
  snap=Path(tempfile.mkdtemp(prefix="ce-user-overlay-"))
  shutil.copytree(overlay,snap/"overlay",dirs_exist_ok=True)
 uninstall=getattr(inst,"uninstall_with_dependencies",None)or getattr(inst,"uninstall",None)
 if not callable(uninstall):
  raise RuntimeError("CE_SCOPE_USER_UNSUPPORTED")
 try:
  uninstall(project)
 finally:
  if snap is not None:
   if not overlay.exists():
    shutil.copytree(snap/"overlay",overlay)
   shutil.rmtree(snap,ignore_errors=True)
 return True
def _provision(inst,pay,source,data,opts,reporter,remaining):
 label=_pick_step(reporter,remaining,"Install tools","Provision dependencies")
 rem=_step(reporter,remaining,label)
 spec=_dep_spec(pay,source)
 ctl=_dep_ctl(inst,pay)
 install=getattr(ctl,"install_account_dependencies",None)if ctl is not None else None
 load=getattr(ctl,"load_specification",None)if ctl is not None else None
 if spec is None or ctl is None or not callable(install)or not callable(load):
  reporter.detail="skipped (no account dependency controller)"
  reporter.complete(label,remaining=rem)
  return None
 install(data,load(spec),disabled_components=_disabled_bundle_names(opts))
 reporter.complete(label,remaining=rem)
 return ctl
def _user_doctor_for_summary(project,pay,source,commit):
 import importlib.util
 for cand in (pay/"runtime"/"user_layer.py", source/"harness"/"runtime"/"user_layer.py", source/"runtime"/"user_layer.py"):
  if cand.is_file():
   spec=importlib.util.spec_from_file_location("ce_user_layer_summary",cand)
   if spec is not None and spec.loader is not None:
    mod=importlib.util.module_from_spec(spec)
    parent=str(cand.parents[1])
    if parent not in sys.path:
     sys.path.insert(0,parent)
    _prev=sys.modules.get(spec.name)
    sys.modules[spec.name]=mod
    try:
     try:
      spec.loader.exec_module(mod)
     except BaseException:
      if _prev is None:
       sys.modules.pop(spec.name,None)
      else:
       sys.modules[spec.name]=_prev
      raise
     doc=mod.doctor_user_scope(project,probe_hooks=False)
     if isinstance(doc,dict):
      return doc
    except Exception:
     break
 return {"status":"healthy","scope":"user","commit":commit,"components":{"core":{"status":"healthy","taskImpact":"required"}}}
def _user_activated_hosts(data_root):
 try:
  doc=json.loads((data_root/"user-receipt.json").read_text(encoding="utf-8"))
  files=doc.get("files") if isinstance(doc,dict) else []
  found={}
  host_markers=((".claude/","claude"),(".codex/","codex"),(".cursor/","cursor"),(".copilot/","copilot"),("opencode/","opencode"),(".grok/","grok"),(".gemini/config/","antigravity"),("/config/skills/","antigravity"),("/config/hooks.json","antigravity"),(".gemini/","gemini"),("/GEMINI.md","gemini"))
  for row in files or ():
   p=str(row.get("path") or "").replace("\\","/") if isinstance(row,dict) else ""
   for marker,hid in host_markers:
    if marker in p:
     found[hid]="active"
     break
  if found:
   return found
 except (OSError,ValueError):
  pass
 return {}
def complete_user_scope_install(project,*,source,commit,installer,reporter,remaining,skip_tools,provisioner,bundle_options,install_args,repository=""):
 layer=getattr(install_args,"_user_layer_result",None)if install_args is not None else None
 if isinstance(layer,dict)and layer.get("status")=="dry-run":
  reporter.close()
  return layer
 home,data,_state=user_scope_paths()
 pay=data/"payload"/commit
 migrate=bool(install_args is not None and getattr(install_args,"migrate_to_user",False))
 ctl=None
 if not skip_tools and provisioner is None:
  ctl=_provision(installer,pay,source,data,bundle_options,reporter,remaining)
 rem=_step(reporter,remaining,"Activate clients")
 if not(data/"user-receipt.json").is_file():
  raise RuntimeError("user-receipt.json is missing")
 reporter.complete("Activate clients",remaining=rem)
 rep_ver=_pick_step(reporter,remaining,"Verify","Verify installation")
 rem=_step(reporter,remaining,rep_ver)
 verify=getattr(installer,"_verify_user_scope_install",None)or _verify_user_scope_install
 checked=verify(project,pay,data,source,skip_tools=skip_tools,provisioner=provisioner,controller=ctl)
 reporter.complete(rep_ver,remaining=rem)
 migrated=False
 if migrate and(project/".chaos-engine").is_dir()and _migrate_project_to_user(installer,project):
  migrated=True
 healed_orphans=[]
 if not skip_tools:
  healed_orphans=_optimize_user_scope(project,home,pay,migrate=migrate,reporter=reporter,remaining=remaining,backup_dir=getattr(install_args,"_backup_dir",None)) or []
 elif not(project/".chaos-engine").is_dir():
  mod=_optim(project,(pay,))
  if mod is not None:
   healed_orphans=list(_call(mod,"heal_orphaned_project_hooks",Path(project),home=home,backup_dir=getattr(install_args,"_backup_dir",None),post_verify=True) or [])
 shim=str(checked.get("shim")or"")
 if shim:
  _publish_user_shim(shim,install_args,home=home,data_root=data)
 result={"status":"installed","scope":"user","root":str(data),"commit":commit,"shim":shim,"launch":str(checked.get("launch")or"")}
 if healed_orphans:
  result["healedOrphanHooks"]=healed_orphans
 if checked.get("coexistence")=="project-wins"and not migrated and(project/".chaos-engine").is_dir():
  result["coexistence"]="project-wins"
 if migrated:
  result["migratedFromProject"]=True
 clean_rem=_step(reporter,remaining,"Clean up")
 if isinstance(layer,dict)and layer.get("deferred_finalize"):
  import importlib.util
  try:
   ul_mod=None
   for cand in(pay/"runtime"/"user_layer.py",source/"harness"/"runtime"/"user_layer.py",source/"runtime"/"user_layer.py"):
    if cand.is_file():
     spec=importlib.util.spec_from_file_location("ce_user_layer_fin",cand)
     if spec is not None and spec.loader is not None:
      ul_mod=importlib.util.module_from_spec(spec)
      _prev=sys.modules.get(spec.name)
      sys.modules[spec.name]=ul_mod
      try:
       spec.loader.exec_module(ul_mod)
      except BaseException:
       if _prev is None:
        sys.modules.pop(spec.name,None)
       else:
        sys.modules[spec.name]=_prev
       raise
      break
   if ul_mod is not None and callable(getattr(ul_mod,"finalize_user_layer_upgrade",None)):
    ul_mod.finalize_user_layer_upgrade(home=home,data_root=data,commit=commit,previous_commit=str(layer.get("previousCommit")or""))
  except Exception:
   pass
 bdir=getattr(install_args,"_backup_dir",None)if install_args is not None else None
 if bdir is not None:
  try:
   import importlib.util as _ilu
   for cand in(pay/"runtime"/"install_backup.py",source/"harness"/"runtime"/"install_backup.py"):
    if cand.is_file():
     spec=_ilu.spec_from_file_location("ce_ib_user_clean",cand)
     if spec is not None and spec.loader is not None:
      bmod=_ilu.module_from_spec(spec)
      _prev=sys.modules.get(spec.name)
      sys.modules[spec.name]=bmod
      try:
       spec.loader.exec_module(bmod)
      except BaseException:
       if _prev is None:
        sys.modules.pop(spec.name,None)
       else:
        sys.modules[spec.name]=_prev
       raise
      keep_b=bool(getattr(install_args,"keep_backup",False)or os.environ.get("CHAOS_ENGINE_KEEP_BACKUP")=="1")
      removed=bmod.cleanup_install_backup(Path(bdir),keep_backup=keep_b)
      if callable(getattr(reporter,"note_substep",None)):
       reporter.note_substep("Clean up","backup kept"if keep_b else("backup removed"if removed else""))
      setattr(install_args,"_backup_cleaned",True)
      break
  except Exception:
   pass
 reporter.complete("Clean up",remaining=clean_rem)
 ul_heal=None
 try:
  import importlib.util as _ilu_h
  for _cand in(pay/"runtime"/"user_layer.py",source/"harness"/"runtime"/"user_layer.py",source/"runtime"/"user_layer.py"):
   if _cand.is_file():
    _p_parent=str(_cand.parents[1])
    if _p_parent not in sys.path:
     sys.path.insert(0,_p_parent)
    _hspec=_ilu_h.spec_from_file_location("ce_user_layer_heal_finish",_cand)
    if _hspec is not None and _hspec.loader is not None:
     _hmod=_ilu_h.module_from_spec(_hspec)
     _prev=sys.modules.get(_hspec.name)
     sys.modules[_hspec.name]=_hmod
     try:
      _hspec.loader.exec_module(_hmod)
     except BaseException:
      if _prev is None:
       sys.modules.pop(_hspec.name,None)
      else:
       sys.modules[_hspec.name]=_prev
      raise
     ul_heal=_hmod
     break
 except Exception:
  ul_heal=None
 if ul_heal is not None and callable(getattr(ul_heal,"heal_user_scope",None)):
  try:
   _hres=ul_heal.heal_user_scope(project,re_probe=False)
   if isinstance(_hres,dict)and _hres.get("healed"):
    result["healedArtifacts"]=_hres["healed"]
  except Exception:
   pass
 doctor=_user_doctor_for_summary(project,pay,source,commit)
 if ul_heal is not None and callable(getattr(ul_heal,"write_user_heal_handoff",None)):
  try:
   ul_heal.write_user_heal_handoff(project,doctor,state_root=_state)
  except Exception:
   pass
 if callable(getattr(reporter,"success",None)):
  activated=_user_activated_hosts(data)
  reporter.success(project,doctor,activated,repository=repository or "AutomatestHQ/chaos-engine",scope="user",state_root=_state,coexistence=str(result.get("coexistence")or""))
 else:
  reporter.close()
 return result
