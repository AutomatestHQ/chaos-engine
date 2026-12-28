_DEFERRED_HEALTHY_STATUSES = frozenset({"healthy", "compatible-legacy", "sync-advisory"})


def _unhealthy_deferred_components(
 components: dict[str, object], cli_prefix: str
) -> list[tuple[str, str, str]]:
 """Return [(name, status, fix_next)] for unhealthy components only (#477-B)."""
 rows: list[tuple[str, str, str]] = []
 for name in sorted(str(k) for k in components):
  item = components[name]
  if not isinstance(item, dict):
   continue
  status = str(item.get("status") or "unknown")
  impact = str(item.get("taskImpact") or "required")
  if status in _DEFERRED_HEALTHY_STATUSES:
   continue
  if status == "absent" and (impact == "optional" or item.get("intentionalSkip") is True):
   continue
  fix = item.get("fixNext")
  fix_text = (
  str(fix).strip()
  if isinstance(fix, str) and fix.strip()
  else f"Run `{cli_prefix} repair --project . --component {name}`, then `{cli_prefix} doctor --project .`."
  )
  rows.append((name, status, fix_text))
 return rows


def emit_upgrade_deferred(
 reporter: InstallReporter,
 report: dict[str, object],
 error: BaseException,
 *,
 project: Path | None = None,
) -> None:
 commit = report.get("commit") if isinstance(report.get("commit"), str) else None
 status = report.get("status") if isinstance(report.get("status"), str) else "unknown"
 components = report.get("components") if isinstance(report.get("components"), dict) else {}
 is_network = _is_network_download_error(error)
 http_status = upstream_http_status(error)
 cause = redact(one_line_cause(error), root=project)
 header = "CE-UPGRADE-DEFERRED" if is_network else "CE-UPGRADE-FAILED"
 if is_network:
  reason = (
  f"GitHub returned HTTP {http_status} ({cause})"
  if http_status is not None
  else f"the upgrade could not be downloaded: {cause}"
  )
  action_suffix = " Rerun the installer later."
 else:
  reason = f"the upgrade failed before install: {cause}"
  action_suffix = ""
 subject = f"ChaosEngine {commit}" if commit else "ChaosEngine"
 if status == "healthy" and commit:
  state = f"Your installed {subject} is unchanged and working."
 else:
  state = f"Your installed {subject} is unchanged."
 cli_prefix = (
 installer_cli_prefix(project)
 if project is not None
 else None
 ) or ("py -3 .chaos-engine/install.py" if os.name == "nt" else "python3 .chaos-engine/install.py")
 lines = [
 header,
 state,
 f"{reason}.{action_suffix}" if not reason.endswith(".") else f"{reason}{action_suffix}",
 ]
 if status != "healthy":
  unhealthy = _unhealthy_deferred_components(components, cli_prefix)
  unhealthy_names = ", ".join(name for name, _st, _fx in unhealthy) or "unknown"
  lines.append(
  f"Doctor status {status}; commit {commit or 'unknown'}; unhealthy components: {unhealthy_names}."
  )
  for name, comp_status, fix_text in unhealthy:
   lines.append(f"  - {name} ({comp_status}): fix-next: {fix_text}")
  first_target = unhealthy[0][0] if unhealthy else "hosts"
  lines.append("Next:")
  lines.append(f"  1. {cli_prefix} repair --project . --component {first_target}")
  lines.append(f"  2. {cli_prefix} doctor --project .")
 else:
  names = ", ".join(sorted(str(name) for name in components)) or "none"
  lines.append(f"Doctor status {status}; commit {commit or 'unknown'}; components {names}.")
 lines.append("")
 reporter.stream.write("\n".join(lines))
 reporter.stream.flush()
 reporter.summary_printed = True
 reporter.trace(f"upgrade deferred {header}: {cause}")


def installed_upgrade_deferred(
 project: Path, reporter: InstallReporter, error: BaseException
) -> dict[str, object]:
 report = existing_core_doctor(project)
 is_network = _is_network_download_error(error)
 emit_upgrade_deferred(reporter, report, error, project=project)
 commit = report.get("commit") if isinstance(report.get("commit"), str) else None
 components = report.get("components") if isinstance(report.get("components"), dict) else {}
 return {
 "status": "upgrade-skipped" if is_network else "upgrade-failed",
 "error": "CE-UPGRADE-DEFERRED" if is_network else "CE-UPGRADE-FAILED",
 "cause": redact(one_line_cause(error), root=project),
 "commit": commit,
 "components": components,
 "doctor": report,
 "root": ".chaos-engine",
 }


def _open_install_terminal(interactive: bool, terminal_factory):
 try:
  terminal_context = terminal_factory() if interactive else None
  if terminal_context is not None:
   return terminal_context, terminal_context.__enter__()
  return None, None
 except OSError as error:
  raise RuntimeError("interactive mode requires a usable controlling terminal") from error


def _install_operations(skip_tools: bool, with_maven_tools: bool, *, user_scope: bool = False) -> list[str]:
 if user_scope:
  operations = [
  "Check project",
  "Resolve source",
  "Download source",
  "Plan changes",
  "Back up",
  "Install core",
  ]
  if not skip_tools:
   operations.append("Install tools")
  operations.extend(["Activate clients", "Verify installation"])
  if not skip_tools:
   operations.append("Optimize")
  operations.append("Clean up")
  return operations
 operations = [
 "Check project",
 "Resolve source",
 "Download source",
 "Plan changes",
 "Back up",
 "Install core",
 "Git hooks",
 "Configure agents",
 ]
 if not skip_tools:
  operations = [
  "Check project",
  "Resolve source",
  "Download source",
  "Plan changes",
  "Back up",
  "Install core",
  "Install tools",
  "Git hooks",
  "Configure agents",
  "Activate clients",
  "Verify",
  "Optimize",
  "Clean up",
  ]
 else:
  operations.append("Clean up")
 if with_maven_tools:
  anchor = "Git hooks"
  operations.insert(operations.index(anchor), "Maven tools")
 return operations


def _optimizer_module(project: Path):
 """Load setup_optimizer from the installed overlay. Ambient sys.path is not required."""
 import importlib.util

 candidates = (
 Path(project) / ".chaos-engine" / "runtime" / "setup_optimizer.py",
 Path(project) / ".chaos-engine-user" / "runtime" / "setup_optimizer.py",
 )
 path = next((item for item in candidates if item.is_file()), None)
 if path is None:
  return None
 spec = importlib.util.spec_from_file_location("ce_setup_optimizer_install", path)
 if spec is None or spec.loader is None:
  return None
 module = importlib.util.module_from_spec(spec)
 runtime = str(path.parent)
 inserted = runtime not in sys.path
 if inserted:
  sys.path.insert(0, runtime)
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
 finally:
  if inserted:
   try:
    sys.path.remove(runtime)
   except ValueError:
    pass
 return module


def _run_optimize_existing(
 project: Path,
 *,
 reporter=None,
 remaining=None,
 scope: str = "user",
 phase: str = "mcp",
 complete: bool = True,
 backup_dir: Path | None = None,
 post_verify: bool = True,
) -> None:
 """Post-verify debris healing and CLI MCP optimization. Never fails the install."""
 label = "Optimize"
 rem = remaining(label) if callable(remaining) else ()
 skipped = os.environ.get("CHAOS_ENGINE_NO_OPTIMIZE", "").strip() in {"1", "true", "yes"}
 if reporter is not None:
  reporter.start(label, remaining=rem)
  if skipped:
   reporter.detail = "skipped (--no-optimize)"
   if complete:
    reporter.complete(label, remaining=rem)
   return
 if skipped:
  return
 try:
  module = _optimizer_module(project)
  if module is None:
   from runtime.setup_optimizer import convert_host_mcps_to_cli, heal_upgrade_debris
  else:
   convert_host_mcps_to_cli = module.convert_host_mcps_to_cli
   heal_upgrade_debris = module.heal_upgrade_debris
  heal_upgrade_debris(Path(project), backup_dir=backup_dir, post_verify=post_verify)
  if phase == "heal":
   if reporter is not None and complete:
    reporter.complete(label, remaining=rem)
   return
  converted = convert_host_mcps_to_cli(Path(project), scope=scope, backup_dir=backup_dir)
  tools = sum(int(item.get("tool_count") or 0) for item in converted.get("converted") or [])
  if reporter is not None:
   reporter.detail = f"converted {len(converted.get('converted') or [])} MCP ({tools} tools) -> tool.py mcp"
 except Exception as error:
  if reporter is not None:
   reporter.detail = f"skipped: {error}"
 if reporter is not None and complete:
  reporter.complete(label, remaining=rem)


_AUTO_REPAIR = frozenset({
 "hosts",
 "plugins",
 "policy-overlay",
 "mempalace-config",
 "companion-caveman",
 "companion-ponytail",
 "companion-icm-architect",
 "git-hooks",
 "hooks",
 "core",
 "mcps",
 "skills",
 "roles",
 "tools",
 "maven-tools-mcp",
 "memory",
 "graphify",
 "mempalace",
 "retrieval-config",
 "mcp-bindings",
 "secret-guard",
})
_AUTO_REPAIR_COMPONENT = {
 "mempalace-config": "mempalace",
 "companion-caveman": "caveman",
 "companion-ponytail": "ponytail",
 "companion-icm-architect": "icm-architect",
 "git-hooks": "hooks",
 "retrieval-config": "mempalace",
 "retrieve-mempalace": "mempalace",
 "retrieve-graphify": "graphify",
 "mempalace-owned-excludes": "mempalace",
 "mempalace-backend": "hosts",
 "mcp-bindings": "mcps",
}


def _blocker_names(doctor: dict) -> list[str]:
 rows = doctor.get("escalatingChecks")
 names: list[str] = []
 if isinstance(rows, list):
  for row in rows:
   if isinstance(row, dict) and row.get("name"):
    names.append(str(row["name"]))
 if names:
  return names
 components = doctor.get("components")
 if isinstance(components, dict):
  for name, item in components.items():
   if isinstance(item, dict) and str(item.get("status") or "") in {
   "recovery-required", "broken", "failed", "invalid",
   }:
    names.append(str(name))
 return names


def _mapped_repair_name(installer, name: str) -> str | None:
 """Map a doctor blocker onto REPAIRABLE_COMPONENTS. None when it cannot be repaired."""
 mapped = _AUTO_REPAIR_COMPONENT.get(name)
 if mapped:
  return mapped
 mapper = getattr(installer, "doctor_check_repair_component", None)
 if callable(mapper):
  try:
   choice = mapper(name)
  except Exception:
   choice = None
  if isinstance(choice, str) and choice:
   return choice
 repairable = getattr(installer, "REPAIRABLE_COMPONENTS", None)
 if isinstance(repairable, (set, frozenset)) and name in repairable:
  return name
 if name in _AUTO_REPAIR:
  return name
 return None


def _one_shot_repair(project: Path, installer, names: list[str]) -> None:
 """One pass: heal debris first, rebind drift, repair mapped components, align mempalace."""
 _run_optimize_existing(project, phase="heal", post_verify=False)
 rebind = getattr(installer, "_rebind_contract_drift", None)
 if not callable(rebind):
  rebind = globals().get("_rebind_contract_drift")
 if callable(rebind):
  try:
   rebind(project)
  except Exception:
   pass
 repair = getattr(installer, "repair_component", None)
 if callable(repair):
  seen: set[str] = set()
  for name in names:
   target = _mapped_repair_name(installer, name)
   if not target or target in seen:
    continue
   seen.add(target)
   try:
    repair(project, target)
   except Exception:
    continue
 try:
  from runtime.stores import ensure_mempalace_project_config
 except Exception:
  ensure_mempalace_project_config = None
 if callable(ensure_mempalace_project_config):
  try:
   ensure_mempalace_project_config(Path(project))
  except Exception:
   pass


def _finish_host_completion(installer, project: Path, targets, *, already_wired: bool) -> None:
 """Keep PATH shims from a locked install. A selected set replaces that wiring."""
 if targets is None:
  clear = getattr(installer, "clear_completion_targets", None)
  if already_wired and callable(clear):
   clear(project)
  return
 if already_wired:
  unwire = getattr(installer, "unwire_receipt_shims", None)
  if callable(unwire):
   unwire(project)
 apply = getattr(installer, "apply_install_host_completion", None)
 if callable(apply):
  apply(project, targets)


def _load_shaft_pack_module(project: Path, source: Path, filename: str, mod_name: str):
 import importlib.util

 try:
  from runtime.repo_layout import packs_root
 except ImportError:
  packs_root = lambda repo: (repo / "harness" / "packs" if (repo / "harness" / "packs").is_dir() else repo / "packs")
 pack_dir = "s" + "haft"
 candidates = (
 packs_root(Path(source)) / pack_dir / filename,
 Path(source) / "packs" / pack_dir / filename,
 packs_root(checkout_root()) / pack_dir / filename,
 checkout_root() / "packs" / pack_dir / filename,
 project / ".chaos-engine" / "packs" / pack_dir / filename,
 project / ".chaos-engine" / "packs" / "engine_skills" / filename,
 )
 module_path = next((item for item in candidates if item.is_file()), None)
 if module_path is None:
  return None
 spec = importlib.util.spec_from_file_location(mod_name, module_path)
 if spec is None or spec.loader is None:
  return None
 module = importlib.util.module_from_spec(spec)
 holder = sys.modules.get(__name__)
 if holder is None:
  holder = types.ModuleType("bootstrap")
  holder.__dict__.update({key: value for key, value in globals().items() if key != "__builtins__"})
 _prev_bs = sys.modules.get("bootstrap")
 _prev = sys.modules.get(mod_name)
 sys.modules["bootstrap"] = holder
 sys.modules[mod_name] = module
 try:
  spec.loader.exec_module(module)
 except BaseException:
  if _prev is None:
   sys.modules.pop(mod_name, None)
  else:
   sys.modules[mod_name] = _prev
  if _prev_bs is None:
   sys.modules.pop("bootstrap", None)
  else:
   sys.modules["bootstrap"] = _prev_bs
  raise
 return module


def _load_shaft_sync_module(project: Path, source: Path):
 return _load_shaft_pack_module(project, source, "sync.py", "ce_shaft_sync")


def _load_shaft_provision_module(project: Path, source: Path):
 return _load_shaft_pack_module(project, source, "provision.py", "ce_shaft_provision")


def _prepare_shaft_addons(
 project: Path,
 source: Path,
 opener,
 *,
 requested: set[str] | None,
 removed: set[str] | None,
) -> None:
 """Version-pinned SHAFT skills. Empty projects do not touch the network."""
 module = _load_shaft_sync_module(project, source)
 if module is None:
  return
 module.prepare(
 project,
 source,
 opener,
 requested=set(requested or ()),
 removed=set(removed or ()),
 )


def _provision_shaft_agentic_tools(
 project: Path,
 source: Path,
 opener,
 *,
 skip_tools: bool,
 skip_pack_post_install: bool,
 clients: tuple[str, ...] | list[str] | None = None,
 scope: str = "project",
 requested: set[str] | None = None,
 removed: set[str] | None = None,
) -> dict | None:
 """Idempotently install/update ``shaft-cli`` & ``shaft-mcp`` in SHAFT-detected projects."""
 try:
  prov = _load_shaft_provision_module(project, source)
  if prov is not None and callable(getattr(prov, "ensure_shaft_provisioned", None)):
   res = prov.ensure_shaft_provisioned(
   project,
   trigger="installer",
   scope=scope,
   source=source,
   opener=opener,
   skip_tools=skip_tools,
   skip_pack_post_install=skip_pack_post_install,
   clients=clients,
   requested=requested,
   removed=removed,
   quiet_stdout=bool(os.environ.get("CHAOS_ENGINE_JSON") == "1"),
   )
   return res if isinstance(res, dict) else None
  module = _load_shaft_sync_module(project, source)
  fn = getattr(module, "provision_agentic_tools", None) if module is not None else None
  if callable(fn):
   fn(
   project,
   opener,
   skip_tools=skip_tools,
   skip_pack_post_install=skip_pack_post_install,
   clients=clients,
   )
 except Exception as error:  # noqa: BLE001 - optional agentic tool provisioning must not fail core install.
  print(f"warning: SHAFT agentic tools provisioning skipped ({error}).", file=sys.stderr)


def _install_args_user_scope(install_args: object | None) -> bool:
 if install_args is None:
  return False
 return bool(
 getattr(install_args, "_user_scope", False)
 or (
 getattr(install_args, "_resolved_scope", None) == "user"
 and not getattr(install_args, "_user_scope_also", False)
 )
 )


def _bootstrap_scope_mode(installer, install_args, project: Path, commit: str, *, source: Path | None = None, reporter: InstallReporter | None = None) -> str | None:
 """Apply one-liner scope and mode. ``user`` means the project install is skipped."""
 if install_args is None:
  return None
 install_args.project = project
 install_args.commit = commit
 if source is not None:
  install_args.source = source
 mode = getattr(install_args, "_resolved_mode", None) or "merge"
 scope = getattr(install_args, "_resolved_scope", None) or "project"
 if mode == "replace" and scope != "user":
  replace = getattr(installer, "_instruction_replace", None)
  if not callable(replace):
   raise RuntimeError("CE_MODE_REPLACE_UNSUPPORTED")
  outcome = replace(install_args)
  if outcome == "dry-run":
   raise DryRunDone([], commit)
 if scope == "user" or getattr(install_args, "_user_scope", False):
  user_install = getattr(installer, "_install_user_scope", None)
  if not callable(user_install):
   raise RuntimeError("CE_SCOPE_USER_UNSUPPORTED")
  progress_cb = (lambda msg: reporter.note_substep("Install core", msg)) if reporter is not None else None
  import inspect
  sig_params = inspect.signature(user_install).parameters
  has_varkw = any(p.kind is inspect.Parameter.VAR_KEYWORD for p in sig_params.values())
  call_kwargs: dict[str, object] = {}
  if has_varkw or "defer_cleanup" in sig_params:
   call_kwargs["defer_cleanup"] = True
  if has_varkw or "progress_cb" in sig_params:
   call_kwargs["progress_cb"] = progress_cb
  install_args._user_layer_result = user_install(install_args, **call_kwargs)
  return "user"
 return None


def _resolve_announced_version(repository: str, branch: str | None, opener, install_args) -> None:
 """F6: a standalone one-liner announces the remote branch version.

    A checkout knows its own version from local git, and an explicit override
    wins everywhere. Only a lone ``bootstrap.py`` (no git, no override, online)
    needs this bounded pre-header lookup; any failure falls back to the
    embedded version.
    """
 if (
 _EXTERNAL_DERIVED_VERSION is not None
 or derived_version_override() is not None
 or startup_commit_version() is not None
 or os.environ.get("CHAOS_ENGINE_OFFLINE") == "1"
 or opener is not urllib.request.urlopen
 or getattr(install_args, "from_bundle", None) is not None
 ):
  return
 version = derive_remote_commit_version(repository, branch or "main", fetcher=opener)
 if version is not None:
  os.environ[_DERIVED_VERSION_ENV] = version


def _resolve_remote_install_version(repository: str, commit: str, opener) -> None:
 """F5: the downloaded commit's version wins over a local startup version."""
 if (
 _EXTERNAL_DERIVED_VERSION is not None
 or os.environ.get("CHAOS_ENGINE_OFFLINE") == "1"
 or opener is not urllib.request.urlopen
 ):
  return
 remote_version = derive_remote_commit_version(repository, commit, fetcher=opener)
 if remote_version is not None:
  os.environ[_DERIVED_VERSION_ENV] = remote_version
 elif _DERIVED_VERSION_FROM_STARTUP:
  os.environ.pop(_DERIVED_VERSION_ENV, None)


class _RefusedTargetError(ValueError):
 def __init__(self, message: str, *, fix_next: str, exit_code: int = 2) -> None:
  self.fix_next = fix_next
  self.exit_code = exit_code
  super().__init__(message)


class _SigTermAbort(KeyboardInterrupt):
 signal_exit_code = 143


def _load_install_backup_mod(source: Path | None = None):
 cands = []
 if source is not None:
  cands.extend((source / "harness" / "runtime" / "install_backup.py", source / "runtime" / "install_backup.py"))
 root = checkout_root()
 cands.extend((root / "harness" / "runtime" / "install_backup.py", root / "runtime" / "install_backup.py"))
 path = next((item for item in cands if item.is_file() and not item.is_symlink()), None)
 if path is None:
  return None
 base = str(path.parents[1])
 if base not in sys.path:
  sys.path.insert(0, base)
 spec = importlib.util.spec_from_file_location("ce_install_backup_bs", path)
 if spec is None or spec.loader is None:
  return None
 mod = importlib.util.module_from_spec(spec)
 _prev = sys.modules.get("ce_install_backup_bs")
 sys.modules["ce_install_backup_bs"] = mod
 try:
  spec.loader.exec_module(mod)
 except BaseException:
  if _prev is None:
   sys.modules.pop("ce_install_backup_bs", None)
  else:
   sys.modules["ce_install_backup_bs"] = _prev
  raise
 return mod


def _requested_source_version(source: Path) -> str:
 override = derived_version_override()
 file_ver = ""
 for cand in (source / "VERSION", source / "harness" / "VERSION"):
  if cand.is_file() and not cand.is_symlink():
   try:
    file_ver = cand.read_text(encoding="utf-8").strip()
    break
   except OSError:
    pass
 if override and file_ver and valid_commit_version(override) and valid_commit_version(file_ver):
  return file_ver if tuple(int(x) for x in file_ver.split(".")) >= tuple(int(x) for x in override.split(".")) else override
 return override or file_ver


def _pre_download_check_project(project: Path, *, scope: str, allow_non_project: bool, enforce_markers: bool) -> str:
 if scope == "user" or allow_non_project:
  return ""
 resolved = Path(project).expanduser().resolve()
 home_ov = os.environ.get("CHAOS_ENGINE_USER_HOME", "").strip()
 r_home = Path(home_ov).expanduser().resolve() if home_ov else Path.home().resolve()
 sys_win = {"c:\\windows", "c:\\program files", "c:\\program files (x86)", "c:\\programdata"}
 sys_posix = {"/", "/tmp", "/private/tmp", "/usr", "/etc", "/bin", "/sbin", "/lib", "/lib64", "/opt", "/var", "/System", "/Library", "/Applications"}
 is_sys = str(resolved).rstrip("\\/").casefold() in sys_win if os.name == "nt" else str(resolved) in sys_posix
 if resolved == resolved.parent or os.path.ismount(resolved) or resolved == r_home or is_sys:
  raise _RefusedTargetError(f"{resolved} is not a project (refused root/home/system directory)", fix_next="cd into your project folder and rerun, or pass --allow-non-project")
 has_git = any((p / ".git").exists() for p in (resolved, *resolved.parents))
 markers = (".git", ".chaos-engine", ".chaos-engine-user", ".chaos-engine.toml", ".chaos-engine.local.toml", "package.json", "pyproject.toml", "pom.xml", "build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts", "go.mod", "Cargo.toml", "AGENTS.md")
 if enforce_markers and not has_git and not any((resolved / m).exists() for m in markers) and not any(list(resolved.glob(g)) for g in ("build.gradle*", "settings.gradle*", "*.csproj", "*.sln")):
  raise _RefusedTargetError(f"{resolved} is not a project (no git repo or project files)", fix_next="cd into your project folder and rerun, or pass --allow-non-project")
 git = shutil.which("git")
 if git and has_git:
  try:
   top = subprocess.run([git, "-C", str(resolved), "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=False, timeout=10)
   if top.returncode == 0 and top.stdout.strip() and Path(top.stdout.strip()).resolve() != resolved:
    return f'not at git top-level; consider cd "{Path(top.stdout.strip()).resolve()}"'
  except (OSError, subprocess.TimeoutExpired):
   pass
 return ""


def _run_install_rollback(
 project: Path,
 scratch: dict,
 error: BaseException,
 *,
 prior_install: bool = False,
 installer=None,
 commit: str = "",
 reporter: InstallReporter | None = None,
) -> None:
 if isinstance(error, InstallHealthError) and prior_install:
  error.observed_upgrade_commit = error.observed_commit
  error.observed_upgrade_components = error.observed_components
  error.observed_upgrade_component_details = error.observed_component_details
 if scratch.get("_rolled_back"):
  return
 backup = scratch.get("backup")
 backup_mod = scratch.get("backup_mod")
 has_core_backup = prior_install and (project / ".chaos-engine.backup").exists() and installer is not None
 if backup is None and not has_core_backup:
  return
 scratch["_rolled_back"] = True
 if reporter is not None:
  try:
   reporter.start("Roll back", remaining=())
  except Exception:
   pass
 if has_core_backup:
  _rollback_replaced_core(project, error, prior_install=prior_install, installer=installer, commit=commit)
 rb_ok = True
 if backup is not None and backup_mod is not None:
  try:
   rb = backup_mod.restore_install_backup(backup.backup_dir)
   if reporter is not None and rb is not None:
    reporter.note_substep("Roll back", f"{rb.restored} restored, {rb.removed} removed")
  except Exception as rb_err:
   rb_ok = False
   sys.stderr.write(f"Rollback warning: {rb_err} (backup kept at {backup.backup_dir})\n")
   if reporter is not None:
    try:
     reporter.note_substep("Roll back", "incomplete (backup kept)")
    except Exception:
     pass
 if reporter is not None and rb_ok:
  try:
   reporter.complete("Roll back", remaining=())
  except Exception:
   pass


def _finish_cleanup(project: Path, scratch: dict, install_args: object | None, reporter: InstallReporter, remaining) -> None:
 rem = remaining("Clean up") if callable(remaining) else ()
 reporter.start("Clean up", remaining=rem)
 backup = scratch.get("backup")
 backup_mod = scratch.get("backup_mod")
 keep_backup = bool(getattr(install_args, "keep_backup", False) or os.environ.get("CHAOS_ENGINE_KEEP_BACKUP") == "1")
 if backup is not None and backup_mod is not None:
  removed = backup_mod.cleanup_install_backup(backup.backup_dir, keep_backup=keep_backup)
  if keep_backup:
   reporter.note_substep("Clean up", f"kept {backup.backup_dir}")
  elif removed:
   reporter.note_substep("Clean up", "backup removed")
 layer = getattr(install_args, "_user_layer_result", None) if install_args is not None else None
 if isinstance(layer, dict) and layer.get("deferred_finalize"):
  try:
   import runtime.user_layer as _ul
   from runtime.user_paths import home_dir as _home_dir
   _ul.finalize_user_layer_upgrade(
   home=_home_dir(),
   data_root=Path(layer["dataRoot"]),
   commit=str(layer["commit"]),
   previous_commit=str(layer.get("previousCommit") or ""),
   )
  except Exception as exc:
   reporter.note_substep("Clean up", f"user finalize skipped: {type(exc).__name__}")
 if project is not None and not getattr(reporter, "user_scope", False):
  clear_stale_install_failure_artifacts(project, keep_backup=keep_backup)
 reporter.complete("Clean up", remaining=rem)


def _run_core_install(
 project: Path,
 scratch: dict,
 *,
 repository: str,
 branch: str | None,
 skip_tools: bool,
 with_maven_tools: bool,
 maven_tools_mode: str,
 distribution: str | None,
 opener,
 provisioner,
 reporter: InstallReporter,
 bundle_options: dict[str, bool] | None,
 addons_requested: set[str] | None,
 addons_removed: set[str] | None,
 confirm,
 remaining,
 completion_targets: tuple[str, ...] | None = None,
 install_args: object | None = None,
 check_project: bool = False,
) -> tuple[Path, str, object]:
 confirm("Resolve source")
 reporter.start("Resolve source", remaining=remaining("Resolve source"))
 commit, resolved_branch = resolve_latest(repository, branch, opener=opener)
 _resolve_remote_install_version(repository, commit, opener)
 reporter.complete("Resolve source", remaining=remaining("Resolve source"))
 note_commit = getattr(reporter, "note_commit", None)
 if callable(note_commit):
  note_commit(commit)
 scratch["temporary"] = tempfile.TemporaryDirectory(
 prefix="chaos-engine-bootstrap-", dir=disjoint_download_parent(project)
 )
 temporary = scratch["temporary"]
 confirm("Download source")
 reporter.start("Download source", remaining=remaining("Download source"))
 source = download_source(
 repository,
 commit,
 Path(temporary.name),
 opener=opener,
 reporter=reporter,
 project=project,
 )
 root_layout = bool(getattr(download_source, "last_root_layout", False))
 user_scope = _install_args_user_scope(install_args)
 effective_user = user_scope or (install_args is not None and getattr(install_args, "_resolved_scope", None) == "user")
 resolved_scope = (
 "user"
 if effective_user
 else ("both" if (install_args is not None and (getattr(install_args, "_user_scope_also", False) or getattr(install_args, "_resolved_scope", None) == "both")) else "project")
 )
 reporter.user_scope = bool(effective_user)
 source_url = source_tree_url(repository, commit, root_layout=root_layout)
 reporter.detail = source_url
 backup_mod = _load_install_backup_mod(source)
 scratch["backup_mod"] = backup_mod
 allow_non_project = bool(getattr(install_args, "allow_non_project", False) or os.environ.get("CHAOS_ENGINE_ALLOW_NON_PROJECT") == "1")
 allow_downgrade = bool(getattr(install_args, "allow_downgrade", False) or os.environ.get("CHAOS_ENGINE_ALLOW_DOWNGRADE") == "1")
 keep_edits = not bool(getattr(install_args, "overwrite_edits", False) or os.environ.get("CHAOS_ENGINE_OVERWRITE_EDITS") == "1")
 req_ver = _requested_source_version(source)
 if backup_mod is not None and (req_ver or check_project):
  backup_mod.check_project_target(project, scope=resolved_scope, allow_non_project=allow_non_project, requested_commit=commit, requested_version=req_ver or None, allow_downgrade=allow_downgrade, enforce_markers=check_project)
 if not effective_user:
  _prepare_shaft_addons(project, source, opener, requested=addons_requested, removed=addons_removed)
 reporter.complete("Download source", remaining=remaining("Download source"))
 confirm("Plan changes")
 reporter.start("Plan changes", remaining=remaining("Plan changes"))
 dry_run_mode = os.environ.get("CHAOS_ENGINE_DRY_RUN") == "1"
 plan = None
 if backup_mod is not None:
  plan_opts = {"scope": resolved_scope, "commit": commit, "keep_edits": keep_edits, "hosts": completion_targets}
  if dry_run_mode:
   try:
    plan = backup_mod.plan_install_changes(project, source, plan_opts)
   except Exception:
    plan = None
  else:
   plan = backup_mod.plan_install_changes(project, source, plan_opts)
  if plan is not None:
   scratch["plan"] = plan
   counts = plan.summary_counts()
   reporter.note_substep("Plan changes", f"+{counts['create']} ~{counts['modify']} -{counts['delete']}")
 if dry_run_mode and effective_user:
  user_actions = [
  {"path": "user-receipt.json", "action": "create"},
  {"path": "current/launch.py", "action": "create"},
  {"path": "current/tool.py", "action": "create"},
  {"path": "bin/chaosengine-harness", "action": "create"},
  ]
  reporter.complete("Plan changes", remaining=remaining("Plan changes"))
  raise DryRunDone(user_actions, commit)
 if dry_run_mode and not effective_user:
  if getattr(download_source, "last_manifest_used", False):
   actions, reason = list(getattr(download_source, "last_actions", []) or []), None
  else:
   actions, reason = plan_dry_run_file_actions(project, source)
  if reason is not None:
   reporter.complete("Plan changes", remaining=remaining("Plan changes"))
   raise DryRunDone([], commit, missing_reason=reason)
  planned = {str(r.get("path")) for r in actions}
  for row in dry_run_host_surface_actions(project, source, completion_targets):
   if str(row.get("path")) not in planned:
    actions.append(row); planned.add(str(row.get("path")))
  if plan is not None:
   skip_surf = {rel for _h, rel, _u in _HOST_SURFACE_FILES} | {_OPENCODE_LEGACY_PLUGIN}
   for row in plan.dry_run_rows():
    rp = str(row.get("path") or "")
    if rp and rp not in planned and rp not in skip_surf and rp != ".chaos-engine" and not rp.startswith(".chaos-engine/"):
     actions.append(row); planned.add(rp)
  reporter.complete("Plan changes", remaining=remaining("Plan changes"))
  raise DryRunDone(actions, commit)
 reporter.complete("Plan changes", remaining=remaining("Plan changes"))
 confirm("Back up")
 reporter.start("Back up", remaining=remaining("Back up"))
 if backup_mod is not None and plan is not None and os.environ.get("CHAOS_ENGINE_DRY_RUN") != "1":
  backup = backup_mod.create_install_backup(plan)
  scratch["backup"], scratch["backup_dir"] = backup, backup.backup_dir
  if install_args is not None:
   setattr(install_args, "_backup_dir", backup.backup_dir)
  reporter.note_substep("Back up", f"{backup.file_count} files")
 else:
  reporter.note_substep("Back up", "skipped")
 reporter.complete("Back up", remaining=remaining("Back up"))
 if os.environ.get("CHAOS_ENGINE_KEEP_EDITS") == "1":
  drifted = verify_named_paths(project / ".chaos-engine")
  if drifted:
   raise SyncKeepEdits(drifted)
 installer = load_installer(source)
 scratch["installer"] = installer
 scratch["commit"] = commit
 if effective_user:
  label = "Install core"
  confirm(label)
  rem = remaining(label)
  reporter.start(label, remaining=rem)
  reporter.trace(f"install core commit={commit} scope=user")
  if _bootstrap_scope_mode(installer, install_args, project, commit, source=source, reporter=reporter) != "user":
   raise RuntimeError("CE_SCOPE_USER_UNSUPPORTED")
  _explicit_shaft = bool(getattr(install_args, "with_shaft", False)) or any(
   "shaft" in str(a).lower() for a in (addons_requested or ())
  )
  if _explicit_shaft:
   _prepare_shaft_addons(
   project,
   source,
   opener,
   requested=addons_requested,
   removed=addons_removed,
   )
   shaft_res = _provision_shaft_agentic_tools(
   project,
   source,
   opener,
   skip_tools=skip_tools,
   skip_pack_post_install=bool(getattr(install_args, "skip_pack_post_install", False)),
   clients=completion_targets,
   scope="user",
   requested=addons_requested,
   removed=addons_removed,
   )
   if isinstance(shaft_res, dict) and install_args is not None:
    setattr(install_args, "_shaft_provision", shaft_res)
  reporter.complete(label, remaining=rem)
  scratch["_bootstrap_user_only"] = True
  return source, commit, installer
 if _bootstrap_scope_mode(installer, install_args, project, commit, source=source) == "user":
  _provision_shaft_agentic_tools(
  project,
  source,
  opener,
  skip_tools=skip_tools,
  skip_pack_post_install=bool(getattr(install_args, "skip_pack_post_install", False)),
  clients=completion_targets,
  scope="user",
  requested=addons_requested,
  removed=addons_removed,
  )
  scratch["_bootstrap_user_only"] = True
  return source, commit, installer
 addons: tuple[str, ...] = ()
 plan = getattr(installer, "plan_install", None)
 planned = plan(project, source, addons_requested or set(), addons_removed or set()) if callable(plan) else None
 if isinstance(planned, tuple) and len(planned) == 2 and isinstance(planned[0], str):
  distribution = distribution or planned[0]
  addons = tuple(planned[1])
  if addons:
   download_addon_files(
   repository, commit, Path(temporary.name), source, addons, opener=opener, reporter=reporter
   )
 elif addons_requested or addons_removed:
  raise ValueError("this ChaosEngine revision does not support optional add-ons")
 distribution = resolve_distribution(installer, project, source, distribution)
 addon_options = {"addons": addons} if addons else {}
 if distribution == "portable":
  provenance = {"kind": "git-digest", "repositorySha256": hashlib.sha256(repository.casefold().encode()).hexdigest(), "branchSha256": hashlib.sha256(resolved_branch.encode()).hexdigest(), "commit": commit}
 else:
  provenance = {"kind": "git", "repository": repository, "branch": resolved_branch, "commit": commit}
 legacy_layout = getattr(installer, "legacy_profile_layout", None)
 legacy_packs = legacy_layout(project / ".chaos-engine") if callable(legacy_layout) else []
 pre_shaft_clients: tuple[str, ...] | None = completion_targets
 if pre_shaft_clients is None:
  sync_mod = _load_shaft_sync_module(project, source)
  detect_fn = getattr(sync_mod, "_detect_host_clients", None) if sync_mod is not None else None
  if callable(detect_fn):
   pre_shaft_clients = tuple(detect_fn(project, os.environ))
 fn = getattr(installer, "record_completion_targets" if completion_targets is not None else "clear_completion_targets", None)
 if callable(fn):
  fn(project, completion_targets) if completion_targets is not None else fn(project)
 confirm("Install core")
 reporter.start("Install core", remaining=remaining("Install core"))
 reporter.trace(f"install core commit={commit} distribution={distribution}")
 if skip_tools:
  target = installer.install(
  project, source, commit, source_record=provenance, distribution=distribution,
  **addon_options,
  )
  reporter.complete("Install core", remaining=remaining("Install core"))
  # Tool provisioning is skipped. Host adapters still bind so doctor can
  # see a receipt for the core that just installed.
  hosts_py = runtime_module(Path(target), "hosts.py")
  if hosts_py.is_file() and not hosts_py.is_symlink():
   host_controller = installer.load_installed_controller(Path(target), "hosts")
   manifest = json.loads((Path(target) / "manifest.json").read_text(encoding="utf-8"))
   digest = manifest.get("capabilityPolicySha256")
   install_kw = {"core_commit": commit, "capability_policy_digest": digest if isinstance(digest, str) else None}
   try:
    host_controller.install(project, **install_kw, keep_edits=keep_edits)
   except TypeError:
    host_controller.install(project, **install_kw)
  mark = getattr(installer, "mark_tools_skipped", None)
  if callable(mark):
   mark(target)
 else:
  confirm("Install tools")
  if with_maven_tools:
   confirm("Maven tools")
  target = installer.install_with_dependencies(project, source, commit, provisioner=provisioner, source_record=provenance, distribution=distribution, with_maven_tools=with_maven_tools, maven_tools_mode=maven_tools_mode, reporter=reporter, confirmer=confirm, bundle_options=bundle_options, **addon_options)
  _complete_dependency_steps(reporter, remaining, with_maven_tools=with_maven_tools)
 reporter.start("Git hooks", remaining=remaining("Git hooks"))
 _wire_post_install_side_effects(installer, project)
 reporter.complete("Git hooks", remaining=remaining("Git hooks"))
 reporter.start("Configure agents", remaining=remaining("Configure agents"))
 _provision_shaft_agentic_tools(
 project,
 source,
 opener,
 skip_tools=skip_tools,
 skip_pack_post_install=bool(getattr(install_args, "skip_pack_post_install", False)),
 clients=pre_shaft_clients,
 scope=resolved_scope,
 requested=addons_requested,
 removed=addons_removed,
 )
 _finish_host_completion(installer, project, completion_targets, already_wired=not skip_tools)
 reporter.complete("Configure agents", remaining=remaining("Configure agents"))
 if scratch.get("backup") is not None and backup_mod is not None:
  try:
   backup_mod.record_created_hashes(scratch["backup"].backup_dir, project)
  except OSError:
   pass
 suggest = getattr(installer, "suggest_addons", None)
 tips = suggest(project, source, addons) if callable(suggest) else []
 if tips:
  print(installer.addon_tip(tips), file=sys.stderr)
 if legacy_packs:
 # CE-10 hard cut: name the replaced profiles/<name> layout once.
  replaced = not legacy_layout(project / ".chaos-engine")
  print(installer.hard_cut_message(legacy_packs, replaced=replaced), file=sys.stderr)
 if install_args is not None and getattr(install_args, "_user_scope_also", False):
  install_args.project = project
  install_args.commit = commit
  extra = getattr(installer, "_install_user_scope", None)
  if not callable(extra):
   raise RuntimeError("CE_SCOPE_USER_UNSUPPORTED")
  try:
   install_args._user_layer_result = extra(install_args, defer_cleanup=True)
  except TypeError:
   install_args._user_layer_result = extra(install_args)
 return target, commit, installer


def _wire_post_install_side_effects(installer, project: Path) -> None:
 """Re-wire the git secret guard and store timer, as ``install.py install`` does.

    The one-liner upgrade path calls ``install_with_dependencies`` directly, so
    without this the hooks under ``.git/chaos-engine-hooks`` keep the previous
    release's ``secret_guard.py`` and doctor reports ``secret-guard: fail``.
    """
 wire = getattr(installer, "_install_store_schedule", None)
 if callable(wire):
  wire(project)


def _complete_dependency_steps(reporter: InstallReporter, remaining, *, with_maven_tools: bool) -> None:
 def _rem(name: str, alt: str | None = None) -> tuple[str, ...]:
  for cand in (name, alt):
   if not cand:
    continue
   try:
    return tuple(remaining(cand))
   except (ValueError, KeyError):
    continue
  return ()

 for prov_label in ("Install tools", "Provision dependencies"):
  if prov_label in getattr(reporter, "_in_flight", ()) or reporter.current_operation == prov_label:
   prov_rem = _rem(prov_label, "Provision dependencies" if prov_label == "Install tools" else "Install tools")
   if with_maven_tools and (
   "Maven tools" in getattr(reporter, "completed_operations", ())
   or "Install Maven Tools" in getattr(reporter, "completed_operations", ())
   ):
    prov_rem = tuple(op for op in prov_rem if op not in {"Maven tools", "Install Maven Tools"})
   reporter.complete(prov_label, remaining=prov_rem)
 if with_maven_tools:
  completed = set(getattr(reporter, "completed_operations", ()))
  if "Install Maven Tools" in getattr(reporter, "_in_flight", ()) or "Install Maven Tools" in getattr(reporter, "remaining_operations", ()):
   reporter.complete("Install Maven Tools", remaining=_rem("Install Maven Tools", "Maven tools"))
  elif "Maven tools" in getattr(reporter, "_in_flight", ()) or ("Maven tools" not in completed and "Install Maven Tools" not in completed):
   try:
    remaining("Maven tools")
    target_label = "Maven tools"
   except (ValueError, KeyError):
    target_label = "Install Maven Tools"
   reporter.complete(target_label, remaining=_rem(target_label))
 if "Install core" in getattr(reporter, "_in_flight", ()) or (
 reporter.current_operation == "Install core"
 ):
  reporter.complete("Install core", remaining=_rem("Install core"))


def _publish_heal_handoff(
 project: Path,
 *,
 repository: str,
 commit: str,
 target: Path,
 installer,
 host_controller,
 reporter: InstallReporter,
 remaining,
 confirm,
 interactive: bool,
 terminal_context,
 doctor: dict,
 health_error: BaseException,
 completion_targets: tuple[str, ...] | None = None,
 clients: dict | None = None,
) -> dict[str, object]:
 reporter.complete("Verify", remaining=remaining("Verify"))
 if clients is None:
  try:
   confirm("Activate clients")
   reporter.start("Activate clients", remaining=remaining("Activate clients"))
   clients = _activate_resolved_clients(
   installer, host_controller, project, completion_targets, confirm, interactive=interactive
   )
   reporter.complete("Activate clients", remaining=())
  except Exception:
   clients = {"clients": {}}
 prefix = installer_cli_prefix(project) or _installer_cli_text()
 fields = installer_issue_fields(
 "CE-INSTALL-FAILED",
 health_error,
 reporter,
 project,
 f"{prefix} status --project . --json",
 f"{prefix} doctor --project . --json",
 )
 issue_url = publish_installer_issue(repository, "CE-INSTALL-FAILED", fields, root=project)
 write_heal_handoff(project, fields, issue_url)
 doctor["clients"] = clients.get("clients", {})
 if terminal_context is not None:
  terminal_context.__exit__(None, None, None)
 reporter.success(
 project,
 doctor,
 doctor["clients"],
 repository=repository,
 include_heal_handoff=True,
 )
 reporter.close()
 return attach_install_receipt(
 {
 "status": "heal-handoff",
 "root": str(target),
 "commit": commit,
 "clients": clients,
 "doctor": doctor,
 "issueUrl": issue_url,
 },
 reporter,
 )


def _rollback_failed_verify(
 project: Path,
 error: BaseException,
 *,
 prior_install: bool,
 installer,
 commit: str,
 terminal_context,
) -> None:
 if isinstance(error, InstallHealthError) and prior_install:
  error.observed_upgrade_commit = error.observed_commit
  error.observed_upgrade_components = error.observed_components
  error.observed_upgrade_component_details = error.observed_component_details
 if not isinstance(error, (KeyboardInterrupt, InstallCancelled)):
  _rollback_replaced_core(project, error, prior_install=prior_install, installer=installer, commit=commit)
 if terminal_context is not None:
  terminal_context.__exit__(*sys.exc_info())
 raise


def _rollback_replaced_core(
 project: Path,
 error: BaseException,
 *,
 prior_install: bool,
 installer,
 commit: str,
) -> None:
 backup = project / ".chaos-engine.backup"
 keep_core = False
 if prior_install and backup.exists():
  probe = getattr(installer, "account_rollback_has_exact_prior_host_receipt", None)
  if callable(probe):
   try:
    keep_core = probe(project) is False
   except (OSError, ValueError):
   # A probe failure must not replace the verify error.
    keep_core = True
 if prior_install and backup.exists() and not keep_core:
  _swap_back_previous_core(project, error, installer=installer, commit=commit)


def _swap_back_previous_core(project: Path, error: BaseException, *, installer, commit: str) -> None:
 core_marker = project / ".chaos-engine" / "install.py"
 core_before = _regular_file_bytes(core_marker)
 try:
  installer.rollback(project)
 except ValueError as rollback_error:
 # A missing receipt raised before any swap keeps the new core.
 # A swap that already replaced the core must stay visible.
  core_unchanged = core_before is not None and _regular_file_bytes(core_marker) == core_before
  if not (_inexact_prior_rollback(rollback_error) and core_unchanged):
   raise
 else:
 # #6338: say which core is installed after the rollback.
  restored = installed_core_commit(project)
  if restored is not None:
   error.rolled_back_to = restored  # type: ignore[attr-defined]
   error.rolled_back_from = commit  # type: ignore[attr-defined]
   record_install_rollback(project, commit, restored)


def _activate_resolved_clients(installer, host_controller, project: Path, targets, confirm, *, interactive: bool):
 """Today's activation when unattended; selected Claude/Codex only when targets are set."""
 if targets is None:
  if interactive:
   return host_controller.activate_detected_plugins(project, confirmer=confirm)
  return host_controller.activate_detected_plugins(project)
 activate = getattr(installer, "activate_completion_targets", None)
 if not callable(activate):
  return {"clients": {}}
 return activate(
 project,
 targets,
 host_controller=host_controller,
 confirmer=confirm if interactive else None,
 )


def _write_blocker_lines(reporter, rows: list[dict], names: list[str]) -> None:
 """Print each failing component and its reason. Never a bare healthy/total count."""
 stream = reporter.stream
 if rows:
  for row in rows:
   reason = row.get("reason") or "unhealthy"
   stream.write(f"{row['name']}: {reason}\n")
 else:
  for name in names:
   stream.write(f"{name}: unhealthy\n")
 stream.flush()


def _verify_and_activate(
 project: Path,
 *,
 repository: str,
 commit: str,
 target: Path,
 installer,
 reporter: InstallReporter,
 remaining,
 confirm,
 interactive: bool,
 prior_install: bool,
 terminal_context,
 completion_targets: tuple[str, ...] | None = None,
 scope: str = "user",
 install_args: object | None = None,
 scratch: dict | None = None,
) -> dict[str, object]:
 host_controller = installer.load_installed_controller(target, "hosts")
 try:
  confirm("Activate clients")
  reporter.start("Activate clients", remaining=remaining("Activate clients"))
  clients = _activate_resolved_clients(
  installer, host_controller, project, completion_targets, confirm, interactive=interactive
  )
  reporter.complete("Activate clients", remaining=remaining("Activate clients"))
  reporter.start("Verify", remaining=remaining("Verify"))
  migrate = getattr(host_controller, "migrate_legacy_memory_store", None)
  if callable(migrate):
   migrate(project)
  doctor = verify_gate_doctor(installer, target, project)
  if _required_install_unhealthy(doctor):
   before = doctor_blocker_rows(doctor if isinstance(doctor, dict) else {})
   names = [row["name"] for row in before] or _blocker_names(doctor if isinstance(doctor, dict) else {})
   reporter.start("Self-heal failed checks", remaining=remaining("Verify"))
   _write_blocker_lines(reporter, before, names)
   _one_shot_repair(project, installer, names)
   doctor = verify_gate_doctor(installer, target, project)
   after = (
   doctor_blocker_rows(doctor)
   if _required_install_unhealthy(doctor)
   else []
   )
   still = {row["name"] for row in after}
   repaired = [name for name in names if name not in still]
   left = [row["name"] for row in after]
   reporter.stream.write(
   "Self-heal repaired: "
   + (", ".join(repaired) or "none")
   + "; remaining: "
   + (", ".join(left) or "none")
   + "\n"
   )
   reporter.stream.flush()
   reporter.complete("Self-heal failed checks", remaining=remaining("Verify"))
  if _required_install_unhealthy(doctor):
   health_error = InstallHealthError("Verify", doctor)
   if not prior_install and core_install_py(project):
    return _publish_heal_handoff(
    project,
    repository=repository,
    commit=commit,
    target=target,
    installer=installer,
    host_controller=host_controller,
    reporter=reporter,
    remaining=remaining,
    confirm=confirm,
    interactive=interactive,
    terminal_context=terminal_context,
    doctor=doctor,
    health_error=health_error,
    completion_targets=completion_targets,
    clients=clients,
    )
   raise health_error
  reporter.detail = "verifying final doctor health"
  doctor = final_install_doctor(target, project, doctor)
  components = doctor.get("components") if isinstance(doctor, dict) else None
  if (
  isinstance(components, dict)
  and isinstance(components.get("mempalace-config"), dict)
  and components["mempalace-config"].get("status") == "degraded"
  ):
   reporter.detail = "repairing mempalace config"
   _one_shot_repair(project, installer, ["mempalace"])
   doctor = final_install_doctor(target, project, doctor)
   components = doctor.get("components") if isinstance(doctor, dict) else None
  if (
  isinstance(components, dict)
  and isinstance(components.get("graphify"), dict)
  and components["graphify"].get("status") in {"sync-advisory", "degraded"}
  and "not current for this worktree" not in str(components["graphify"].get("detail") or "")
  ):
   reporter.detail = "refreshing graphify index"
   _one_shot_repair(project, installer, ["graphify"])
   doctor = final_install_doctor(target, project, doctor)
  if _required_install_unhealthy(doctor):
   final_blockers = doctor_blocker_rows(doctor if isinstance(doctor, dict) else {})
   final_names = [row["name"] for row in final_blockers] or _blocker_names(
   doctor if isinstance(doctor, dict) else {}
   )
   if "graphify" in final_names:
    reporter.detail = "repairing graphify"
    _one_shot_repair(project, installer, ["graphify"])
    doctor = final_install_doctor(target, project, doctor)
   if "mempalace" in final_names or "mempalace-config" in final_names:
    reporter.detail = "repairing mempalace"
    _one_shot_repair(project, installer, ["mempalace"])
    doctor = final_install_doctor(target, project, doctor)
  if _required_install_unhealthy(doctor):
   reporter.failed_operation = "Verify"
   raise InstallHealthError("Verify", doctor)
  comp_map = doctor.get("components") if isinstance(doctor, dict) else None
  if isinstance(comp_map, dict) and comp_map:
   ok_count = sum(1 for v in comp_map.values() if isinstance(v, dict) and v.get("status") == "healthy")
   reporter.note_substep("Verify", f"doctor {ok_count}/{len(comp_map)}")
  reporter.complete("Verify", remaining=remaining("Verify"))
  _run_optimize_existing(project, reporter=reporter, remaining=remaining, scope=scope, phase="mcp", complete=True, backup_dir=(scratch or {}).get("backup_dir"), post_verify=True)
  doctor["clients"] = clients.get("clients", {})
 except BaseException as error:
  if isinstance(error, KeyboardInterrupt):
   note_keyboard_interrupt(reporter.current_operation or "install")
  elif reporter is not None:
   reporter.fail(one_line_cause(error, root=project))
  reporter.close()
  _run_install_rollback(
  project,
  scratch if scratch is not None else {},
  error,
  prior_install=prior_install,
  installer=(scratch or {}).get("installer") or installer,
  commit=str((scratch or {}).get("commit") or commit or ""),
  reporter=reporter,
  )
  if terminal_context is not None:
   terminal_context.__exit__(*sys.exc_info())
  raise
 pack_state: dict[str, object] = {"commit": commit}
 post_install_fn = globals().get("post_install_packs")
 pack_list_fn = globals().get("pack_post_installs")
 if install_args is not None and callable(post_install_fn):
  entries = pack_list_fn(project) if callable(pack_list_fn) else []
  skip_pack = bool(getattr(install_args, "skip_pack_post_install", False))
  if entries and not skip_pack:
   reporter.start("Pack tools", remaining=())
  pack_code = post_install_fn(install_args, pack_state)
  if entries and not skip_pack:
   reporter.complete("Pack tools", remaining=())
  setattr(install_args, "_pack_post_install_done", True)
  setattr(install_args, "_pack_post_install_code", pack_code)
 _finish_cleanup(project, scratch if scratch is not None else {}, install_args, reporter, remaining)
 if terminal_context is not None:
  terminal_context.__exit__(None, None, None)
 reporter.success(project, doctor, doctor["clients"], repository=repository)
 reporter.close()
 payload: dict[str, object] = {
 "status": "installed",
 "root": str(target),
 "commit": commit,
 "clients": clients,
 "doctor": doctor,
 }
 if isinstance(pack_state.get("packPostInstall"), dict):
  payload["packPostInstall"] = pack_state["packPostInstall"]
 return attach_install_receipt(
 payload,
 reporter,
 )


def lift_consumer_project(project: Path) -> Path:
 """Return the given project directory. The installer does not climb to a parent.

    Standalone curl|bash file: same rule as install.py, without importing it.
    """
 return Path(project).resolve()


def install_latest(
 project: Path,
 *,
 repository: str,
 branch: str | None = None,
 skip_tools: bool = False,
 with_maven_tools: bool = False,
 maven_tools_mode: str = "native",
 distribution: str | None = None,
 opener=urllib.request.urlopen,
 provisioner=None,
 interactive: bool = False,
 reporter: InstallReporter | None = None,
 terminal_factory=interactive_terminal,
 bundle_options: dict[str, bool] | None = None,
 addons_requested: set[str] | None = None,
 addons_removed: set[str] | None = None,
 hosts: str | None = None,
 install_args: object | None = None,
 check_project: bool = False,
) -> dict[str, object]:
 if skip_tools and with_maven_tools:
  raise ValueError("--with-maven-tools cannot be combined with --skip-tools")
 resolution = resolve_install_hosts(explicit=hosts)
 project = lift_consumer_project(Path(project))
 if not project.is_dir():
  raise ValueError(f"project is not a directory: {project}")
 with_maven_tools = wants_maven_tools(
 project, skip_tools=skip_tools, requested=with_maven_tools
 )
 reporter = reporter or InstallReporter()
 guard_scope = str(getattr(install_args, "_resolved_scope", None) or ("user" if _install_args_user_scope(install_args) else "project"))
 resolved_scope = str(getattr(install_args, "_resolved_scope", None) or guard_scope)
 reporter.scope = resolved_scope
 reporter.user_scope = guard_scope == "user"
 allow_non_project = bool((install_args is not None and getattr(install_args, "allow_non_project", False)) or os.environ.get("CHAOS_ENGINE_ALLOW_NON_PROJECT") == "1")
 warn_msg = _pre_download_check_project(project, scope=guard_scope, allow_non_project=allow_non_project, enforce_markers=check_project)
 reporter.announce(project, repository, branch or "default")
 _resolve_announced_version(repository, branch, opener, install_args)
 terminal_context, terminal_input = _open_install_terminal(interactive, terminal_factory)
 if terminal_input is not None:
  completion_targets = run_first_run_wizard(
  project=project,
  repository=repository,
  with_maven_tools=with_maven_tools,
  input_stream=terminal_input,
  output=reporter.stream,
  ask_clients=not resolution.hosts,
  resolved_hosts=resolution.hosts,
  )
 else:
  completion_targets = resolution.hosts or None

 def confirm(name: str) -> None:
  if terminal_input is not None:
   confirm_operation(name, input_stream=terminal_input, output=reporter.stream)

 effective_user = (guard_scope == "user") and not bool(getattr(install_args, "_user_scope_also", False))
 operations = _install_operations(skip_tools, with_maven_tools, user_scope=effective_user)
 remaining = lambda name: tuple(operations[operations.index(name) + 1 :])
 prior_install = core_install_py(project) or (project / ".chaos-engine.backup").is_dir()
 scratch: dict = {"temporary": None}
 prev_term_handler = None
 on_main_thread = threading.current_thread() is threading.main_thread()
 if on_main_thread and hasattr(signal, "SIGTERM"):
  try:
   prev_term_handler = signal.getsignal(signal.SIGTERM)
   def _handle_sigterm(_signum, _frame):
    raise _SigTermAbort("terminated by SIGTERM")
   signal.signal(signal.SIGTERM, _handle_sigterm)
  except (ValueError, OSError):
   prev_term_handler = None
 user_only = False
 try:
  reporter.start("Check project", remaining=remaining("Check project"))
  if warn_msg:
   reporter.note(f"Warning: {warn_msg}")
   reporter.note_substep("Check project", warn_msg)
  else:
   reporter.note_substep("Check project", f"scope={guard_scope}")
  reporter.complete("Check project", remaining=remaining("Check project"))
  target, commit, installer = _run_core_install(
  project,
  scratch,
  repository=repository,
  branch=branch,
  skip_tools=skip_tools,
  with_maven_tools=with_maven_tools,
  maven_tools_mode=maven_tools_mode,
  distribution=distribution,
  opener=opener,
  provisioner=provisioner,
  reporter=reporter,
  bundle_options=bundle_options,
  addons_requested=addons_requested,
  addons_removed=addons_removed,
  confirm=confirm,
  remaining=remaining,
  completion_targets=completion_targets,
  install_args=install_args,
  check_project=check_project,
  )
  user_only = bool(scratch.get("_bootstrap_user_only"))
  if not user_only and scratch["temporary"] is not None:
   scratch["temporary"].cleanup()
   scratch["temporary"] = None
 except DryRunDone as done:
  if scratch["temporary"] is not None:
   scratch["temporary"].cleanup()
  if terminal_context is not None:
   terminal_context.__exit__(None, None, None)
  reporter.close()
  if done.missing_reason is not None:
   summary = f"File plan was not produced: {done.missing_reason}"
   if os.environ.get("CHAOS_ENGINE_QUIET") != "1":
    print(summary, file=sys.stderr)
   return {
   "status": "manifest-missing",
   "commit": done.commit,
   "root": str(project / ".chaos-engine"),
   "summary": summary,
   "message": summary,
   }
  summary = format_sync_counts(done.actions)
  retired = [str(row["path"]) for row in done.actions if row.get("retired")]
  if retired:
   summary += "; retired receipts: " + ", ".join(retired)
  updated_files = [str(row["path"]) for row in done.actions if row.get("action") in {"update", "edited"}]
  if updated_files:
   summary += "; updated files: " + ", ".join(updated_files)
  host_files = [str(row["path"]) for row in done.actions if row.get("host_surface")]
  detected_packs: list[str] = []
  if any((project / m).is_file() for m in ("pom.xml", "build.gradle", "build.gradle.kts", "gradle/libs.versions.toml")):
   for candidate in ("pom.xml", "build.gradle", "build.gradle.kts", "gradle/libs.versions.toml"):
    cp = project / candidate
    try:
     if cp.is_file() and "shaft" in cp.read_text(encoding="utf-8", errors="ignore").casefold():
      detected_packs.append("shaft")
      break
    except OSError:
     pass
  detected_hosts = [label for _hid, label, found in detect_install_hosts() if found]
  if host_files:
   summary += "; host files: " + ", ".join(host_files)
  summary += (
  f"; os={sys.platform}, scope={guard_scope}"
  + (f", hosts={','.join(detected_hosts)}" if detected_hosts else "")
  + (f", packs={','.join(detected_packs)}" if detected_packs else "")
  + ", update_check=daily-first-prompt"
  )
  if os.environ.get("CHAOS_ENGINE_QUIET") != "1":
   print(summary, file=sys.stderr)
  return {
  "status": "dry-run",
  "commit": done.commit,
  "root": str(project / ".chaos-engine"),
  "scope": guard_scope,
  "os": sys.platform,
  "hosts": detected_hosts,
  "detectedPacks": detected_packs,
  "updateCheck": "daily-first-prompt",
  "summary": summary,
  "sync": sync_counts(done.actions),
  "plan": done.actions,
  }
 except BaseException as error:
  if isinstance(error, SystemExit):
   if scratch["temporary"] is not None:
    scratch["temporary"].cleanup()
   if terminal_context is not None:
    terminal_context.__exit__(*sys.exc_info())
   reporter.close()
   if prev_term_handler is not None:
    with_sig = getattr(signal, "SIGTERM", None)
    if with_sig is not None:
     signal.signal(with_sig, prev_term_handler)
   raise
  if getattr(error, "exit_code", None) == 2 and hasattr(error, "fix_next"):
   if scratch["temporary"] is not None:
    scratch["temporary"].cleanup()
   if terminal_context is not None:
    terminal_context.__exit__(*sys.exc_info())
   reporter.close()
   if prev_term_handler is not None and hasattr(signal, "SIGTERM"):
    signal.signal(signal.SIGTERM, prev_term_handler)
   raise
  if not isinstance(error, KeyboardInterrupt) and reporter is not None:
   cause_root = None if _install_args_user_scope(install_args) else project
   reporter.fail(one_line_cause(error, root=cause_root))
  _run_install_rollback(project, scratch, error, prior_install=prior_install, installer=scratch.get("installer"), commit=str(scratch.get("commit") or ""), reporter=reporter)
  if not _install_args_user_scope(install_args):
   try:
    write_last_install_failure(project, error, step=getattr(reporter, "current", "") or "install")
   except Exception:
    pass
  trace_upstream_failure(reporter, error)
  defer = _defer_installed_upgrade(prior_install, reporter, error)
  reporter.close()
  if scratch["temporary"] is not None:
   scratch["temporary"].cleanup()
  if terminal_context is not None:
   terminal_context.__exit__(*sys.exc_info())
  if prev_term_handler is not None and hasattr(signal, "SIGTERM"):
   signal.signal(signal.SIGTERM, prev_term_handler)
  if defer:
   return installed_upgrade_deferred(project, reporter, error)
  raise
 if user_only:
  try:
   finish = getattr(installer, "complete_user_scope_install", None)
   if not callable(finish):
    _finish_cleanup(project, scratch, install_args, reporter, remaining)
    reporter.close()
    return {"status": "installed", "scope": "user", "root": str(project), "commit": commit}
   res = finish(project, source=target, commit=commit, installer=installer, reporter=reporter, remaining=remaining, skip_tools=skip_tools, provisioner=provisioner, bundle_options=bundle_options, install_args=install_args, repository=repository)
   doc_res = res.get("doctor") if isinstance(res, dict) and isinstance(res.get("doctor"), dict) else None
   if (isinstance(res, dict) and res.get("status") == "verify-failed") or (doc_res is not None and str(doc_res.get("status") or "") in UNHEALTHY_DOCTOR_STATUSES):
    doc_dict = doc_res or {"status": "recovery-required", "components": {}}
    if reporter is not None:
     dc = format_doctor_failure_cause(doc_dict)
     reporter.fail(dc.splitlines()[0])
     reporter.failure_cause = dc
    raise InstallHealthError((reporter.failed_operation if reporter is not None else None) or "Verify installation", doc_dict)
   backup = scratch.get("backup")
   backup_mod = scratch.get("backup_mod")
   if backup is not None and backup_mod is not None and not getattr(install_args, "_backup_cleaned", False):
    keep_backup = bool(getattr(install_args, "keep_backup", False) or os.environ.get("CHAOS_ENGINE_KEEP_BACKUP") == "1")
    backup_mod.cleanup_install_backup(backup.backup_dir, keep_backup=keep_backup)
   return res
  except BaseException as error:
   if not isinstance(error, KeyboardInterrupt) and reporter is not None:
    cause_root = None if _install_args_user_scope(install_args) else project
    reporter.fail(one_line_cause(error, root=cause_root))
   _run_install_rollback(project, scratch, error, prior_install=prior_install, installer=scratch.get("installer") or installer, commit=str(scratch.get("commit") or commit or ""), reporter=reporter)
   raise
  finally:
   if prev_term_handler is not None and hasattr(signal, "SIGTERM"):
    signal.signal(signal.SIGTERM, prev_term_handler)
   if terminal_context is not None:
    terminal_context.__exit__(None, None, None)
   if scratch["temporary"] is not None:
    scratch["temporary"].cleanup()
 if skip_tools or provisioner is not None:
  try:
   _finish_cleanup(project, scratch, install_args, reporter, remaining)
   if terminal_context is not None:
    terminal_context.__exit__(None, None, None)
   reporter.close()
   return {"status": "installed", "root": str(target), "commit": commit}
  finally:
   if prev_term_handler is not None and hasattr(signal, "SIGTERM"):
    signal.signal(signal.SIGTERM, prev_term_handler)
 try:
  return _verify_and_activate(
  project,
  repository=repository,
  commit=commit,
  target=target,
  installer=installer,
  reporter=reporter,
  remaining=remaining,
  confirm=confirm,
  interactive=interactive,
  prior_install=prior_install,
  terminal_context=terminal_context,
  completion_targets=completion_targets,
  scope=(
  getattr(install_args, "_resolved_scope", None) or "user"
  if install_args is not None
  else "user"
  ),
  install_args=install_args,
  scratch=scratch,
  )
 finally:
  if prev_term_handler is not None and hasattr(signal, "SIGTERM"):
   signal.signal(signal.SIGTERM, prev_term_handler)


# >>> generated: install_catalog
_INSTALL_CATALOG_EMBED = {'ce_user_paths': 'z:c-rM$ZFAek5&q6!am7q#K$V0NXWD6%FddG>SZY*JL()!MSp^~RC?W;{3;^mSuKU}&yN5d*-U!H%>rSE%5(V78+}`f9dwVAthA|B|i+K|IcRXh6FlNUaCrl>6tp_jMFj#xH1GaKfXTXxwN%?>|!HT(#yWwo*#oSH9*yD-SJNJU!1HIfj?sT5fBGDt;1uNjbT>j_K5|5WlW-ga2?(>w}w>u|Z!4t=ixwCp?_&w>R8z*IH%z58pC-w4o31=z%jC>~r)wczO*f?PP!Anvvxa}byhWv1J%<sH#moU<Jn52(BJap0x^Ah%sM=A3HWa;v6SP-TgpvO1c@Q$z8hR59M8HUkY$KjUQ_Ij7@Vs6{a+eTrWf_6aTq+S>#z3kD(NjAQBBYzFmi<rw#$zviIq8>0-a=V0Idn>+X_PrOZ!u!PRv*CB_CJg<f9)qu#gZKb=T7k3WY&2p<kQ#zy<-|bMKmighWj7=fqcc+e5P_M^JICMgBQShSOi-Hw6MSHTY}DEkG<Qy%lpet{#e!A8-zWZ?aLa92Eb{<YHTK-}h%{s)_PygLyd(|GeHtbyky+qI$EV}z+@4&#JiD0KujZ4PeLDTe1U$$CKL#I3n8V;Zm^y|};Bjf}xG8hF?_0QZ$P-pGj=dF_42{QwJ1-6c>z1dcQP18OfF6Ad)s4(P@$lA)jZjoGjWnSgASlxKu`&|pY2nl|uKdA8C!Fnq)Z6k&9EWjE10pknsYk@h@e;0{U>LvSkLbsyA$7-zT+XK7pPf&Pevum1rfLRYP@S=+1`rjw)Jz`6<aDdpyQ?!dDtIzGdtGN?{G!mTC%YUkP8+B|Lm?1s5h+iqF}=Aq-qXkr?{VA*L*pTWFy-55?fJZJ;Y|4wmBP>H)%`v@WQL1CI^=|;LtI}GTLJ*d`>SsL3PMF9rv$Udipw8QFTOu}DV;v%1Xc-w8%S_=e)?oL*H}J_qkB4J<uo@=Qm4xJ^73T77&k0s9EK?nNkPb?j{=Ap2e`=bgbY89B1{+tex8NS769BRYfU^$i)1LxC303KTNIQfGozl-!|JwXsz05)Y%z9ey1<5Ji|lG9D|P6#P7a+96Zt;Z!}og}kHGNcZ1!AUC;5E_mph*xkIz4y-<^l9<9`~jJNIs4Cw??Ck-q0rxxwbU2;u6<-iQ`>CSUYv*7z~mI5F?&lvLO4^GX`9$1UfJ@nZ6veyJG#t{s!s5l#Q;U9=>s*;&QPJiE8%qFcR{wjO)acVTZ-lfB2sr_buGisA3xTgmjl%3F_-L-O>DPD}7i2|b@gt26ri)^Q*0=9=<}b&JNcsZ^-vSVsQ6tQ!Hpl{dv{LunJ<2Y%?R?0o?`j#F<<dqEszi539$D3Yu_fzJ<h?uU|bvRqok=SLA8*nU{CG-S~(Rnn6z@cq2$@r52EU%Y**GnXtEve|*1h9vcTpSmFIe!~OirT7#PA`GzM0Yj;=kyvtC^fQY28Uh(~8WlhatfjOwsv%DOlpst$3S<61@j+O^mfasyS!U1-9l446y$UNJB_C^Kd_-<G$Q)e!R+}EcAH)~{f4R7_?<E$M)?>L;tYP3PgbV>oq%woI)>nHZ#n#&am9O+3JQ<9ZkgEBCqEfGF_s)V`?^sOdrDjE~8kL9h$$Wk`y|B+tz}a5gKTO`t!5vItv|?GNMjC_c_4H)&lf5{dO~xnM<LTw(0$<foj4u{vFK6S|XNxzu4|_eC&Bu!p)ARAGTH51Rv-xz^MD}tv{h>%Cnq66U)rPpR6P_ec2-)7s1b2tJ$V;ic#{SJNFt|tbgFFYGD#w`#7EIExj1Tj`rLz!8(nCPr0A8rKAdz7|PWesBA28H_wGxm0k(#0bM^+XRANEQOrkd5u>7LeDs%t7`lHqygJY<MfTS+vV%%|tCC+HIsSn$Q0`qIcaGH?!(Yc4wVcsyYCfF&Nvk^`*Bfdqo3tO=wA&5=T~hb)rtb?C1ks{Vi-*$_bn;|thTp;Pb5=I=#h`QAF8G;&a?)XAu<m>jJ~o{{x<6KBosY=B8EvO3sm>R1v*-;(r%*oYop;suaT16S}IWIV}9sVA%`bm%ZI!t`t#`FzWRl&=U!1`<%J^;;y{;$C87ciB$dFybrwK8)Wbk%O}1@Mn%~Wi_R|0}j!!h<9Az?{=3uH$KnynCRFC8SMc}HsQ`+F`wFqyEMUC9MdpV?O~SQcWQsCf=u(#l8psl<$b0aNi~_Ck@^<Qj51zj?$jV}XE7ADQddTMqv>=C$aX${GnpBEIxE0gSDg)w+KC^veJ;mu&Zpy(rh4M3Jm<#%`bB1Xh(MIT7iz<hn=suNADU&AGv!D0uqakdt%g1nRvSWb$h|1Feon$btPXaM8{j}`B>LcwRNu;aso+~hN!d^hq43<QLPT+FlLEHgFTfd{bAfU(_hIV}*((iAU4a&TpBUDWlO(;0Yhr+_h}Jd@h1edjg8>s5Km$-Y@unuHR;n>C7*a4VYhouW&@yR50WseQB+Cw(J{t(Mg}vlnG7Rn`$R@JZYs60};3Gw2?JnfjJ6%bye!oFk)R7b>t84p4l9KqlTguK>vb!;3<LY1I;Xj?>FJBJ-YT3i<KVnD@;hV~tbViB=kD928SQyy9I{Ny>b?H3`T6wp4oH&w4xfX14U;OFM>YOtO<1K=XiItTyT^~@x4OiSWcIkTf7Xuz__=DhOg0Qb%T<cD++3Zl$fSM6&<2_FH!|=Tz|6ml-pB|Ye<zL_DD=ilGWx#_X!2#vFBy(*{cej3c1BD#H7deVJCcy1#URf5)1m*m++C>5V`VydK_pq0Xbn)Wi63!RH2%I1*jB7AIPlAOR&;&=?aY;$%l59+h1i`em+`+acNFh~%Cn@bpSSklAr0#^L6&sa-Q!i9Ohx}52lq2$z9>Xbkg%v&Oxu`lQvwdkC`Jm&{oC<zeXuf1PtZimURY6zdTp5$RgPLuW<?`pdU~xQ)nY35CXqjaw;bt%D^Dqr`!|m3?arq`&4ywu01$V(O)R~+WIa<_8FeN?i?`_;YnS=;la63|%P(D}J3TVM{0G4pe3AdmyqK+6V>J#xoIAGmIOJ?WHod)bRUd|{d<p!IGNBJ-poW)xSq%V6ld=|s?pfPibdiSdh1x3`;Yav+X8nLxSoJLZUSH&fY;2pMdd@o6_(jAm7S8E_i#UAGR8YEp^7btMM5YcrZoq5XR8t%1DqwA-%65$thvQAZh%ZVZ$tV}bqFqxRR{Pq^Fk_=c>a<_fZQgnkL^#ZLHmGL1g)@#rtf$+rb{>XQ>H!FvMWwuB3{p!nWOv`sXPWT8>uHST(M6iPKS6}6}&mdM?dI`E^e3v81@3PMgphqPJB2|~37LB769NdNCbj!|4yOu0ms6l082MnC-wvcaC+83Qluu#yDr9HgmM3tuonC<mvr!0yYqnJbyO3dmYnOHlemF8M9OIO11!JV{ZTbJi@HvRkLc+q_HrSaN>+z2hQ$j~VI`t`NC0zd*HjA=lW5`Oi%#GFd$1wGw+siFlR&F(c+-mo#OY(I#om18ho5(Ad7kAm;nLL~bVT?N9Mb}i&H#gVs|mKyrXjbPtqu>v|t4)>yC50i=Mz-b%VQMHPcd&t6;vTfry%bQSm{Iet(Lz1x^uy>qCcx7}Kc!8ICj_>^f5uw#Ld1cRBpF4rx)h}w-6pWSiEs~+7V{v<sjy5#?<VjKZvvhdn?1fIA48Y13tQ*`ZKXc)M+y?5WeqN`&OBs{1**5hADt&;Fu0g+I3VSyBadx(t*o*1(9DWg7Nhnw%gsa#v|Mu-4t`6VcTf^)A+rkPQBD%c=czb&TF{SvNUCbBb^Cz;(rd;KQ?evrB@nSlA8pFf|3`~<l*E>WsTZLFeEB4g-1@8dwytVPlabXq8mxU{vBD*oM<Yo8scAbh+^(_<POD77oBl|Q>s|+(`M5(FeAthn8r;gqNQz9+<Zp2<t{>+|0p_2!`R6VN+)ri*Ousk_+YFCu}bwTor>!uxJt7LJn+evJFKj`{iE#MXrwjF*OIv2}oP=Z!VDvfRuD*FPhosSc7bR<4LKclgvv6Y{r6FL^1R@t=xnuYyE6*BYeg)nAz#Lj9SsKRhw2nZeWb|PtCNy<$%FJ|a`63s%<blq~3P^ab8LMo}s$31-r)S<hM9g<2H4fmFvlrApcJmKWx8MOZRlab%s>CLY>uu)8(a&)7JFq(>V3cedaQ=@F|qm>b*9p(2WcmitF1<~1t3aNR&`c#-MURe;=pBf;VIwuk_h3F)=f)3J4N%PwPXdKp_CWWo53vJYz(@-1dRQwUu)8R|sF{diqmbZ}dZE0%^(}}{wd&t-nyEFTPL3I_yyFHbR98nTR8}_ULGWuBHD)b97W`qZMPe45FcdfhHC`+?w&k<&IkJm|$ePksiax*q!QLorct!gP>bXBi*d`T~?@ug?CRoJBhwWn<?h()QmsLj0jV8OKJ{;(QRQnlGvY2T&9a6(@be$w@?0sG&;@3$cEyQhF}rtoh7db7**Xm*&ux&)-}!7v|;_97aFmCEN|hv%ABp9#&1GwOz8MDq*?)+W22;FF?On@XjT^_kC3ofsBuUjhW`QtHcy+B2XWSc{TUa5tRPw9v@AU}OjWO|V(3ed`p(Squ5Y=O|qB1Mnx+t{RzkG$U&Cax%~l*~<xGR0k&@f27b>G`nTH?{k=_w(nRmSgoC;729ppB;+G47W4bqOF5Yf`}v8f?n#TpOurt8A05o7l4OG^2fZ3&k_u&OzQ^)nkck}BPWuBH7o=_BmFS3xn`pwOmBtoccrFSt#3itx<+``rEy5()HjeFP*DRUw>=4%7*yg?uT)PEBH^$)(F;&^a%Qw(;_qu*lmfKU1mya9h(pq*hZf}ni%K?rrC)Ea78e}wz%TFcB5;fjMp_(D9G8;p%QG>!sMp=nmmZpRJw<fzZ`@0*hBm|w~&L?%^cpY!C@xb*Vmjt(k|8OH=i3$w*OGw{&9IzzZ#V%*=hP&@Ti2=fv_=A_e3a9474breL{#OTlYA;c%C$h+Vzz*nmqk1NbHEQ7~quYUOfuwRc+tQ5PPb|YIHuhW>+smQSuWn(|<(iOIcl7=X?~T<G', 'ce_install_options': 'z:c-qZfZFA$ek^b&qfm5oo(wwRBW;e-|Q%;>m){J!{ONu0CGMU<<X%dpSrbvdQ?9p!azh8F)e3L+lr0Kbv54#o#0^LtH8jVH+Xti2HH;fF&;Q{mf$o5=j8t~g&F~hZ3wB~H-7^{#yc+r}1Hwt#l_iQ%`S-3U=-aWg&fAG90i~_^&`n&sk`tJVT7S+NdCjW$2Cj5_GF1N0Ed2d*jF5l?X#68xfX#w}W(2l$ytxMDV!26k-5j=qpb_}RQ$};4@ZzE#fvm4@@P4}$TYMm_uZ^LwbxsA2~*L7xZd@qQgQrC+N<TX5t9|bGl2tpqJ_CoQo1z4Dl5r#aBzfK;B621|w9s41EJB6QTH<S57A70Pd6>Fa{_}79Dwia)l%U_<wzs5gSf%lmF%{R7dr^S5R@uK*r=W`doOkQt;&<o;Uh8x+dz<9EwUAAWJAzy*`*%2i6M#J8GfMotED_QMYm-}`7b~YT(7qh$mVmKM=lkw=Y9y55!qOI@nFChJM*6ntGLXI=-vX<>y9GbO2RPm#jjLunqayy-j2jhi4?%fVDaBcVo<R8-wzkI_nOrA1k_-lKa6!1NF7a6vbAY(l7jp4>WZF8d;fw{ILP$A;JcYO`4<RoPA&|bM(_-H#$m`VUJ=2{qSE!#_w4k9x!mXQ{2p~j@>+VDcn^gt!Ogpi-T2QB2-b|Qmkms=VXc3tj3@y#Y_EaV_ju08BDK}+&{jg4`4WxHJ4hCB%KZ%hxqviK8s09kt3IlJvo_4#1-_rYvW50Oe)RUYKMH+jI3E&et7b6OZwpBjxk&k41S=~J`)(NHMJ$H8Z86?(`o+zolumI`JCJ3ZJYtnGNh%g>>g3T&w(LMv{?PnKRl)cgjl4Q3w(`e+CmSkwxb7U<hu?ivqHT1N;rg@@f(dAh(*VCVoeJQh{Y2mRTAs)bs0U36((Z?~X8rwhV@{>a-wEAk$>`)`m}z@vZrU<#hS!20(i2QUvm8-5s1W`jO-w9eUoC&r^Kh`w3`Ti!XNM@(Ac37O$bL3FD%ad~2r1Mj&D_7GYEOK6j+V~fe{h{2P;FpyfbW6x_YtRoc0G9VMpbDdomEh5$lWiP>u2K2+?OJnOqm&|)W11kzZr%g*Zs99n9d(9m`{l(oUr4i`FZ}p@$cq}O(bARMB(En)f6T>7>;)f(l@y1+xw#koGht26vhO^}{oA7Szxm?nSTB4t#NfuL(W;(Wx0AIow={fNHz2StS?hOxCT=_gQo{V6xA{>9+y=Q#61bQ<ML10XWlI=Hd9-m>@3S*u+O#7=!g+NEQft!DmeB5E|cP!fZK&0phU*M^R4}KCYq0$3VFy6PR0mlxbFS)vYlFfL}K#Jlukp1N+AqOvDuCd|Z5U@SdFY1V851(MUF1P|{h1x9*#|^#JNlIaBUBkzbrJX#)e|a`@ucYo@En6v5-Cwbx-=vAi{*xVpI_TkBRO+i1%2n~H=rLEVyXi>r7W)s-Fy|3lqC&99W0oDFcEycCe`SKOF4MGUJ6e0&NE1)kTlq--?kbufUA}5BTl*ik&O0hj!w3kHCG}tNw+a!_1+PTk(<8v8plQ+9u1MVvOJw_7O5-sCGhI*8SxhALp)2q)0K{#iC?Gmic>(NIk*Z)P+q+O7slz;MZO783y%t?Yn3SAi3geQP_`wqgKNg2}ZE2XcyOOSWmt6~bLbfp?b4_O5PW*L5g1H`p(RpdF*b)Y(#K<4*jtLKBNY3^<NGk-l$E5BjJ@Gvd;=a-9Z6gmT16kbs?XB>DgbT6vf#@z^!}gx1J!S6&b&}QxJG$9Eu#^sT@Oki-j05XAp~w0+y~$i3j6V#=1AR7_PUgeKWcGPqY%maAwOa*+50ow*wp1hw1^bRv{JXu+glc{F0<tqTW@tJkre%?QHiqpsCJJC^iG3xW*(o@AH|vf2HzmLq1uFqB4F=eYhrn>rqwef;4fdfGzpNp&@(k7y6ZG-W_S_;-In<4s5!Q@5+yKM&hwf+icYAw%-5s;G!&ip6V;9{YGmkqA24#c&c%iNNSBCQuJ5n(YGl@A&|4N8fmaHk;1SO?#<y+l9Q0o#BennL3=!2XCR_?mO->s$)cRox!U>YHsykuB8vKR<RN=OxcjK_n~5veNaN(Gy+s}!sn4C&g#_W}*pk_5Lpm8E|Qf=VKEc?46w$F8?rI)|fOEJK9@ROmM*0vxFY2zrZi4DtX>!-W3=?V5%mDD7eET8?sLnY@2Lg8!G0uPk{)z6zpK=_WuZrK^VNq(7PQB@exDDROl5Y_~|}FGH=CN{DKUdbP4gV+gUDI!pwhOf<%Rv3(UE?`M-+{oUR8dQ?UOGNo(U?hLF2ihw0_B|>sWeAW8ra9Z88SI484Y)wP|CgPnAZevz(&b%1S!6%70j2d!UaL8M~7jwo2Uorl~EoOvlJ|F4*!EB+wAC^*rq?(#4U>e62pa{W4{J?s3@xK;cwUh*=ar$blQ;e`cPY$iw>2aaJ(K9TzS~Ft{GeK&R0I*=b;dq7>cJoYsxY2uei<_$phLhHify)b~xrAEC4^NB^T0DDJ*z%0IhIx6Rht>o;m82H?`l0Fhh20uw<~4jVmB<c5Qms#G9`M|}1KYb~oT36t&#`cA4r97D#sSPVTDrC*uG3|$!z$%+*`@eKRB<jA>~Kvl@V0>R3Vm8!*1Ke~JT13j<K29nos$YO?@y+K`p%(5UuiN_l1UvyNjdt4LQ1TKEY)xjUn+(dV_r*dk+F^a3x9P>vvt`-w#AGk7+3P&p1`NZ7^UlJF(pTBODgir7X^ZMJ-vXtDxRal2`^`hYBF3)iW^*Rjer$TSJ;}D%qNt>y!D=dCztWBb{Ju}G1f&%5B372gHhj84WGBe53}B4pf4u+-Fz^+`o6><viD8hsfNT#i#$zWrBt5dh`wy<5ij_h(5=F0Nk#Z;X_SaVTcOkB+*BQ07`k?38xHh@x6~@@V<7llfD`O#;8|PX?Dy>5HUxtihU|JiVve!H{zSbB%qy<Os)B8I!_l=4<x8noQo62U5%C&9#^9$7Y|$@un6Uug|69#^NBHAxw*>I9wvhmAlM-U;DVqg)9M})r=tz7MeQaD}sTko@tK4;_L1tSj<+&ct7qj8JyG6OEWwv<DxlbMirPdq)s)UD9mFrrv1P?`jvP1j9cG6U$18GKqVLm3Q6;+&K^^8~6caHHH{?&B07C239({sb^22^$9S^Ru&0yi1Y?{0DE>6Dq*%F@SNRM}YZ+%_qop4zIvuVN5dG3y5mWtU8Wlmz~cvY;SHEu++RPTsS$-Rf@h%OqD>MT0Hj8Fn{mCfs4{9Mdl91kXn$r))RgGY-;Gz>O#!#*Gzs#UP$gDKbFPX~HFN!hK3nB*$MdciR|`TnwQDT1q8z?g#e9fN6*o*kG=^OlC%0vIjt)ZT)jB<pKf@kGQB_Q8l(0Tm4K6--RsX5o^1gTOs(iJ06NGBG-#VAcZ_%-l;q-yq#RXU{)wZtn6%AkadMBWL6G@F5uDuK~`PGo0E1^qJ6m>Yj-=MZ3CPajtrh(z2~V%c{wAOIS-Nq_TYGcOK3--Y5>fns?PQ4sMjCd4#tZTBZT_H`pTO{P0OHmTAhm^&RA~5m;xP<x2YfMXad+u27K*>(SBOyz5=y7D(%5UmTFeJ)pu;_pwJZ}%#qpn)PdT#nrmnw_YIsNTAeN%P~N2NE_tA29kZQFXb=`VrZ3@Bp|TJ#1-c>MDV++D0au_Wagugr^=KHm8Y)6HHW<<>nz%wM)D5szM(O-wTfvhZcrJE98R{W=gp{g=&WGdogBbxae?j;>7dOjLQye;@Li#b~dCllq1JKq`n|O|?V=7!&G(y3s+1Lmb*w8WJW+?+Nq$LX+nTaOyi)js7nmzcz!xDNkoy-=!ccZ~c)j2T^#l#)emjpPKzNF(0AqTSsX~1g?JazG^p$xbSrR#9R)pL6~8VQ6I1to~9574k&j<ndy*l_KQ@Yps6Iemg0mAM=ZdSm^=Z1Pc`e;kfR^HOoI{g3K~zYr>ow(i7uDOH6K#bRn$Uq7kiRbZ~6Ujbi%Qvx>Dcec=A*x+zADp>3l4YEFNA0uA-w5^Ou3ZzAi3De}`sw38H@L@P#z@Rl9-NA##hOK?NipQ=K(0-HUpGLq|tJRy_u8NcDrrgc+YHqVg6E_?N&1w{91Xf2j4$oqCYnXu-hO!=2_oB^p^Ad_C3RZHNi3C;PT#ix6#=hz)L{0Hs$&^Uh8r#UzEiU&bHe^N$Lg&;9Gm=Fo-!LDgG9ww9AgQX+7*8-4V{%%iWHM~`i3ia!W04`H*iH~^aiMQ+B5EO7NjtE@uuHo<<!Gy)$Rfvf8(CqQ-}K%u<QU2#W2I7fDkI0x3JKz>&uT8Yhz+oU$`h&MB~UD3C2GS`L+(Df8SxJJ2Cc%VFuy}YBU4>wNWn19hS3mbU&9v~zR;4@>S~r^+UtLW*$u`f#`8sQG-|}ZP}5eV3s6|c!uk=6zg3b+6R20xu8rw;{p|zz2J1$X0}66kMN6~|ng45R17H|jy6sO{$b+YXz|p7S;zoxuCG;sST6f+<yANptyHZzZyP??M-rPLrU_me5rm3PMx2PBI(mbT7%-rdP!l<lfveMV~SyTEcXh~}xQp0fvygCCoJtCouubL@cGsX*eXbB$boF&uO)rckO(csw@L}&6RK2#pqUJPMn-PjmU+|}v)h!b<0I_9WAQ>0yGx7avaVB@I$#aiF{`(UguCX>;;v?)qId6`K<5;el-sA)=J{N|yUm!SC~eL1%H?;5zq*;r;umbYN*Mz(qnZ-zBm^)6#l_C9&RLV2nx#}>^q2p(TEk0E3&%QGK&P$SY?7q)7Ca^PXA5*R0y{x=_io5t<2?bA7%?qDc(&)Jw#T;kKR<S8?;<3@y4b&+B2FfC<4PEDj!5{`MoFEt)@z29cwtf?`6zyoxFLOVLLR8%ybu4752*%mKxlZ$swhXe%CIZi2kTKh;TOnm?BcQ8mh0A5HRl$mYK2D8E6?uPT>V(@}hq(efEPOXk$TPYt7Yb#!jBH>VCj~CDm5K)|^Qm$dRUO`F~=l;=}1~_}Uqtta>v461f?HzqOZi{*xWu8xaiyPeR@(HTLqjp48OHidDK~+r}8291(&pOuI)OtdOn&J?l1X6+Fx3F+8gtdm^JlL*o*+F9)RMo-3wY_1`3h?L!J9P|fc&lFzXK{+i77tLQNQYxYOE1{OB$bL6in{8a7Gk>^A)?OXSK^h-x2W05LBa;%si6Y2(f#$6;9Bm=lpE`h^4stAZwAD0nJvh&Y}3c`)FZft0Pv8%*T?@34GK1OoD<w?RTBBQXw$$~rL+>{Butnbe$_V*1%O|u@V4FPCF*V(J|1ItYrpHV3yhF#UB}+Q*l$6fezHYIB|OH|Tak5JTJ>*x|IlyW9TCDI>D9Hr2K|-9!Y!K;vK-qi+(cq}{!TMO+iEUXKT{{=UWW_`!7L&?cU2@DVT$z<EH0*UgNydS!QgV4c8!VMlw#f1H2hv8KFaJc`8XI%^}+S<Xs%XTW#Mp@EutK;uz;?rqmpMWASm>$v!Y>f;p)!xD@mi0CSn@>)(^W_L4hXzp{j*YubJXLfsNtrm}nA@s^0jNLyK)6^s^FM8hibZcT-ZWO6DNr{17FY;9cziQ3+jvPT~ZOt6Q6jP*f5q?oeBM9<Gej3B3AhYXnx4*}`hm^2wG-^P*Ws&Emca54ZI*L6Y$3MF~xms2cnchY)|b>&>p4nkr@KDV{4Gfitl!nIbyy)BKdF5tJ+G6K;Eep-L>l>dywK7u4*zR#8~!hejNVxo89X1hz?Ou-Ua>+KtivUi;I<MMs&%IO%`XKlO$S)R@Wmy37K_!8c8N8O<|QF*6gjLue-na#JKjAmE}ItN(%2kGKVgYGXT&E!Bs$FEnaL%`5eA!R&1r;pNIVEx3lbsCE#di0y{pk6K&j)sHZVSF2DTEyH$pBDk!9{{dvI8Lm+Tv1y?<F=dra_+m1{GjVPP*LR~qV@5nj(-AXH{$ByA-)8eiGeEyYnRKIYhvLN#m*4-f>OrgOIUz9@vt^QTL+04c&E@T_GVqhr486CgtWEGu<AIR|*r+2b*`n^bFyMwq(i)r0p%+XV=#e^dc}ZkDz#~Bfz6zrK!^Q;5v%&k>U|!<{wcO{ge~#L#a9OKA()~Wi{i*N&(2PSROo=c(puT_)j%BiKwHo(EqYCa*u6*OJ(+kP3Bb}nVP#VeBQoBn7Y>9o44a-|6@D`<r2e_-^7L)BQakf3}A2b3wy+#xa|ANYB(hW{vu{L;;65aPya-Tp6IlK~qb;Oh0!_(aqpEBHP=FIS0zL`>64BMh}JCq3<gWG8jcYo`*<qj6kf6(;MRgdbI$zr)J%*SqA7T6ZCcATsCccW1yS>Ok+CyOdnzf2aU=ioy7ksT3DOC)XaICK5UXf)`TJbg;_+3Sg?1`E}sBs>i8@9+#DoqQ18GImAd|DPLKpMm=0=yB@g2of;ZNK~kA-@wy|XfPe<*S*j4Qd=bVzG-~5ra5jZiEe9mGY7@I`j+Wl_!x7^4Rf6wYJ(TqiSy`=oUf80v*1vbB1T?6GxjuNRmJkeg9p4$rf@Y4ypN6HG;~aH>t9=&N9RmbN-0l*fP-bsbj^r9!R4Zu64sL6?5`XpQv8=VYEgWt6r!xO{z8|kf`jcBF`Y-ZUL=L8cIIL%t11ClZZBv!Sy7!21`TZk=}(O(I224~l$1$P8=?bTV3&EgW595p!CoozDDb;d=kr0i7hEnPa49&K?+~-YBtpRgX)hl5Tw|@XS;(qth7p>!{p$AmJzm4fdh`Bp$X3qIU#mAl<NH!)S5V2iyCfvbN};RZczvs14W3FOMx}9#UH3>bXsesOflVtsw7#<Qi}^d6ShAO7WD|M%cq|^B)8fd>M>jUOEAFbRw3ICZxTQX6uYs1zLn*Fxdj0c}`_xXF1RA#=U+yPwAzay!3?VQ(D!@)?UjcY8ZKphPPgtFPWD`zvXLJo{1ZI<m(6(&D#T%2M3)uK9FrMGC{{)lzXuoBTuJ`P4YsDE6Cr^UeY$HP)WGmK@1H*Pg*8bg}e)wbO2*igsN5&X`8*)xdg5tXvcEZfJ-ilur&#r!GW|=cLBf+!FeFy(s8hCDbG9igo?T3pRz5gXml*r9=47VFbw)wcj^H+|XVOeXxp*n0}2LY~t!*^YOhuOWZNM-O`&g3<bl9n!;ESH!PgRw;H!*pjP9_Sg;jS}6K^58B9&$l|pR2j?hN@P})$(oywig5C4Wb)84WJtXOlS7uY9H%KzWMtyTZ0-f!hy9PA_5RJE{}C@Czq%;3aFG9~n#-dQbpckTY}o5@UsB+7Y>RKW{PiV0@oCMAH2RsY(8YFfT_xIVzn-&SxZ~JA)0|B1$zTf}Y;4zX_EyHGquy8?aWn0W2Ui#ImBFgfTD1==_jzsk7eQA_@ZTPck_v%j9CIh?PHl^hq(A_Ob!;=<<0VehJ!hd01GI)d<~dH+00wa;VY$Oi5E#Vd)Q;XmCp;tNB0LVKt?~$9-20Z0jlTrp_!lPWbt(_VO+d6Se3G{n?DSxZcX{SV+gumV++LIHorLiy-XY_XJM~Ov%=KW@p&39rGjv5%37XQdsm^(P`$E#TYASdz{Y!7-5I^^3fSDbGCusXliNp@KMpi@N+M|4Yu+tkKM&drqBB?n89=q9yDELYibZdL#)8&^mEN5oUqUrcBS$`X)7}3eG_@rTwUO>7UzMn&{vKCE1pZ{k*88gc>x9H6<%7d`LWaa@9l_#Lcwi*TG7%gg!?WJzgenP7%-($S2O3awEH^`@xY{P-6wY3ws%*(B4@|xltF7{GONJ!Ah(bXtMFQHqF;SwV>RpFb76ZzxK3;ltX*}uT#i98JVI>Z|mx@>`$z{&kH;wFRmVE;U#lAr|4n7~GHY?y%p^>pd-58d%h3jSAu_!DMR<eLEuFmxt!D107-bUfpmE;S%GkL0yeP@qW)QU%?ktWj+1QmzIO)Z2T;y@R;U(+Gr6A9(U2)`h|sT{Vm^I*bqhSHMZ%YLb=&%shqP0?JAp9O?GDtWy^j0;uJcO+k;S$<s&<^g4gB2Y5r`7(n3{N~45Vh^YF%CTr3}F-=gGw+RK*H!6T8xKj(j71!{IeLGb_kMoJK294h4u3bsb3c+I;!Ak{O=6Z7Dh}aR3gWMGt2Wpa*tm~7bu~BGW&Vw3QqL^-V>&mm+vk7~-B)#m~PO@W-j@|cQ48WLMBm&1&u5gDgokx#|7VRKT4y@ll7%d|MDFAsQy%c~%UvRO1#l_*Z7JG|wnZ0LqnJNKsUVSS=OcjU|@3VB#^a&hceuTiu#}lYSfpVzl)n2Ld2dKB-q`0?`Qk*iB62J>tE^sz1@R;prm+UZ3V+9sp1qSU~&4&o`VS#wi<i?{GS4N~VQR5|(^&pve?VcGGpg+7Gj2FYjXMH*u4f~(>L_qWW*bkBI=n2v3gg&LZC0aXzZwaE~E2t98=_=7qh8Z=k!qmuUj!p;K1U%F!$g7(aktk)maS<W$o~aTUC^kKJX$Kq1fniu-9PqyvdLo;?$3w%y0>nu%@Tx<)A7k=q49e1%;g*9)T5^jH)UL;j<@hP~n#&O$hs{+Cs8LRXUOuMu*twZ(8q+DEzf;>qN1g%?xZHG^#AqVVKWBlxT1V8=9KI}4;5246oy>=E>S2Knr}3!_>8Tp0@hEvm6;XhHAOWdP$HAvG;IzjGYm2I4Sn>>EWu0#81h|3soHf?pUz}$bzm#~&yKEVLN;XSS@fI2vv{6i~{iF6HRCYmOvCc_YXOmC+mRV4+52+-$0HS)doxmuh+qE-CWt@a44Gj_@?UV{KFD4$))+RZ<B{BU)(sB}}`S72EQZPxHi!>=uUqX_gLc@<k_Web`-m)Jr%p!#FqV|WtaLqNIX127y=Aw1&R>mEEOGGQ(fDCNpTZ4v+N?BZ~7#Q&?LEB{0S(sSv%dE%!wn)j|&3fbh4W9D$e)x}pdi*cI>BR&U;)X#!4^4wE>gJ_frVLgy?r<aIZ<C5*B3)wx6!Ncp<I78>rZY)7`#p0|={WWaYbTbqibjy>Y;rq6OD6%WhFlSORY{Wo{zU%`IPSG#(bji(8#T9c*6%HPqsfO$@$ieBLWqkh&RMtH{fS*MaS^p?z$<Un?wq~*tbZJQh8Mp=C0&roCH4c7D*hj4bF$js&P>M$L#EGZ8$E3Ro-CJbBUt%H5b|!1e8J8ok=JUq?(YwF-QV9Qp||_{!cz>cF7EHUP{Em8(_uQ$>o~gJ4!N^DXVhG9E~M+zte+qcg#>VWAowiq>S_$`qNE4^g*-B%C}?NC!wS1-FU}dx$2v(_4-XlpyT`s9Ic@;~ZC$j^kVwO_;*;S;rf6HxdC5|Qf)#~sr;>p;s6tTykORRTru~&6#R-5tOV07uM!?e>JgM?707%~gq&A`n-b)0v7(P4z+1=mE;yEZC(H>*J!@*!pzibdjz)fyH$#WC{ow!LrjK18MK5#1d=^~?>ZM22TcRF3+8^X7E$J5qt3j`0fCzXP|WKz@E6`+?rUH&q+wuCoz;1Jh_BIo!`C%?Gmfyr^Ve7|CXhY13@+05O7+GA}>8pyC|NP(pbk>XzGrM=25TqXB8!{hyv17kCWf=!>sX3MZ>$%0~0Bwu{uEz_JVQE3+jOebC{D<%@p-K5A0*q&(T^Q$S)a-JtaHa()qVm3yTi#Q!^BhG_UR{Z0Iw&q{s+I-tRQCXbnS`<IYUzOGy&xef4ciGSt*QA2-T7mJ5={`F=c$^t*vG{zt*)<>(IJR3HyU8u0am<yQ%=_%WSo-C$R`M$2?=-QNmC=o(38rx_puZz+SQ@so4Y*to6Ksm`Ffhy7dl|vg&opFB7n$46kK!R>x45(>lRA!LA_9N1s77<e#5~2z12D3`-59|mUJ}qM(YOWkrg%<!vT4~EE<bpV#VJFcw!BcXw9B8Nnd6Pp`B37tq2mpH#4DNQu|!F7DKnNhJcnD;#H708O(9LR!W*B{b*#BbTv&wu;w6|&PnDtf4vji{X6(pd1BEVG&L`L#akBO^wUv+0P-A!rteepn7+_$GeL$(>(D!Q#O<#*V204nhkPG<)|NL#=JPX#z^k=xw+h)<`mzF3iM%hf^q%3z1E0vL`(-q2s%5u`OQ9%UgXp0AD9Gz@?&xKMJckzEz`r;&s6j?c>QBJef<j9xweWq|#I6{6|?Gs5GY73!<uCFexWh?*=hcc=MhqL{9<e_8gFXhXGNBKJ`tLm?Bl0E?b*&9()C)+==E(L|*V{hg^3cZ=5!vp?%vtO|y)hAPgx>~ip3S?a3PMOKMIm>BGA#Ydz?|Gy3OmYP9f;IkRdt1EIKEADoiEv#m--rw-EzpSh!by*v3?}%*Xa|2v+;m|~nXH4wH$2kD1MtH|o%i?WOsp&8n1yNJ0Sp|trcT~`?4mC{=n0oe8=$xFXU3_PX2*78+;#CJ)5)od?$)=Ah_}VtZf;r>rhYW}>~R&)*h<cj#1pXQdagw4oceMn+X-_8^4$;#HrFuSM0$^uJD{3AQW7m^y;S<_e*q`!j&J', 'ce_install_config': 'z:c-rkfYjfi`a^LkUxXgzo_he<JQk6>SqEvhy@2)Q%douRy<;v@#X$i8prbrb@*`spw-_s8O1PD-;=T*B`nW|k&cr+S~Mt7sT0fk|Bnr=iTW<gfeO`7MT3Z`W-&+f*-JWub2fhZn^!Kx~M6Vv7(FQ;j)zYc?SEvjKK6Z3SPH>1IiSuW}ztweBn{`NG8Zf=@#ndjN<%}qQC4ufS@*I98F%%NQ{U8KbwG%w0#0fksk<+*qe`5;}b@(h6m_hJ*2MZO6h7orH7McQza?`!zmG=Okc1NKk@FjJUAc^6dWBaZ&z=7v!m+}yl_&l>NWo746y&k7K{xv9h|Pp1Ov=4A!nkto%A+GJ%>kCx>OYqEM!i8+9s1@o$027pVoVbpI0bQ6qYeV?sH!O`i-0U-~wAS_dEi8RXY3TQnWJZ8-T${*9JKspS<FdPu%B$=<9btRG{$d;?JYJ#)?YNdqEKo<R0mxcOV>e6~sGmIHfWSXaS4YZVXx@ZWvh<wHkS820=l~Rq~!Ph}kZN`HD{!xo+T{PKJj3lQd<%$qdJtAs}|Nip#<iC#pKGffj4lfT+&wnxsPEV5avr}qzVHBUgeRqC#e0G_f9lkv_Dt<n{xJ(XDPYy4f(vvqv$=l=iKOHBhCs1xfzBoR5e|%|Ub;8p)r&(}u>`oThCqdeH<~dEL3z5vSss+k>$1X#9+a<ZUOQ)N}*H~8d_5qxm&X_A;M?g}1%<2XhsIBO<jR)f6RIHldgeG!aRb@2}f`1CcM=@PDil1>GLC-sJ@H)6H%LaBpx(dYd7Fbo2XDX6DHb98YW+ldw!T+Jy0_N@Eh~6px;W&ikLU2UG5`#p)r1@IV$CzaSh^Iq23n|D+DuM6|SZL2sl1`PdRQz-cEt~RQ6eE;xG;1*j5tkKNlO$0s^7$~pUSnuYN~KA&oW8`t!G8p2Wg*5b;?R7At%C`5YAe<&QAP1c1D=OZ*kBtxF~n^c5B^h&Ksn*}qAv3XG2;OqaLV;Km}S%EijXO9QBhn|ZC$Rbsa*~K<2otBp)v<jW92m<NK!VES~8iZ)26I86KoM{LNsMkFUm)v1I^bNyq!Ghl1XrNtxHf_q0R#ZBX?EXTJ;#g>WE?%Srz#2$tj^_hCbmKp^o6w(BFnA1+5a)Lb$|)|A+~ACHr2-J-wNd(49I-y6RqTr>#{I>u;3+Em;Ilh;j|!@Xs&^)nbIa8jPAMjJE?MJ8fpU%WzLe;v=x|G;7AB0fYY~z5`<8A2Norsw}!|Z#Sdm!`{3G**s7{aXa8vv3Xgd|IQpf)?Il-f6o$3k1C^0Alr@ZL=%NaKOdf7B*$kzotzyfN9Sihp8S;jeE#-01geDb2vE*eQA<A<MnSUK#>A|wM@XO%V3-!OhqS6YMM%m>!HMHI_~#&G%8t+q<UKDTwsI|U+u^!M)67~LS;i~VA+m|7Y)61cU}cu|fhg{>LKyJL<om+V38pay3)e3?#sR?$4U*x;<KfypNZW5L<pvGIA2mN_H7W06D%%c&X1&Tq?C>P*8)_1pNKy$83Wo%+!HZ~CPS;COG`uy2q;j&4B))+=f$Mh2G=$-iw$Sg1w>*kB6hb^ON;x&$C~L&BjttC;bcy=`#6F|29X&zUZHV*cl0f7&s-!A{3Tqd*bU~zIds85`qxA|@h=}y`Wpf-nZb9NeZs#j(g|lNa8g#{4CTk_qS%Rz-A>$Yf(?ddOiOAy?!%QDx4BDUs?RL|MI?{p#szDH>Ra4{nBf1TL{V3+Ye!RVf|K_2|3IqrKfAue8);RiDKwreihU-T&ftof7*UkLk-$EWqnw%es4C~%d3$iAHv<?KBpvFiUER1P<ghyI_ot*swrrsM6VYsv~tL+%A4`3`lg<*RaySz+iVAxI+Wky&~M~JkApQ^@l>$gA>768S$!ElVJ!*QQBoXJ!SnAr*rv&~|o1cWlJz{=013gdyvPE!o3)Wv9;)^NTBOGfh$x64rVzDC^w;06BOh#LQZWZF6+<+74IZ})$N9p)))82nI_)PFwr0QeCbnG;03d3w|Op*uGcY`kGcqtUe`YpD)4Sk<UGlBB@`L`u#c6f&sPA*>-v5TkJ{2VIEieNu}lKt+in?bpt}ZHWs|(4_$b@PQ~`;TB9lOx6HwnTFjtoBgm^A)3dsx`!1>Zr8;OR@~bo7wH^U5qga(IgJs}^>uu8@cLT8Y|lWWTBOx<5n;C&v2v?WVD8DA+}UJJmcxo_r2uO$0%LF7IdTP-`f>=_QDtN;X2p!?f{bjC!Yk3SP3$#uT5<d-8}CWlt=lm6;+7T7UZ^4AJEB2W1B5Q(pNXT1r(`WKV(!7LljhfB3TG%_?XsBFVE{%Rq4qlXcPSh2!@s_I_0_RjlqFzww@#}W<Fqu;dDTTHdG(c0l7j?a0lLG3CjXFx1gU~T5kZ(z(bXi9T~Gpky@gS1P3X{4Sjxh?!O-M-!C8Xs&N$waNQljJQD##S?nxcoYAAt5+^ue>!JUf0sEohyn$u<k^LwAkkSjq64v?gg(F6@-IbBq4_*E;nufZQ^kAu>&-3(WztB%g7*v_yhhC!#mgYC5iQqoE-9gs^o{;XzX>vxYaw)?<_WRqlF+!y5|+Co=^i-{CZ6(u<qxE$l)D}jw2$Ho_ACbnq^HE9KY25i#QXg?-sRvJf<VerFHI>My6<MDiT&MRz*DXoqTuE(Y=Oxr)Jc_{ZNDvyGebx#Hv_o_F`JS*;_&tz%Ce3mDJ^NX*05>O{uV6o1rkI`V05Nh?2ms~v3QbcP`5mC1MZW6rybR;F*SRc$0ukImV)|Oy<j(4x{t}{Fxq@DA-Vdgs4u=JldSz#DzjsealW88&^zELy4K+@l~#8Lk9$1C(ej;48*VDzrTREpP?M|B>`P+kBXbhs}ddzW-K?-X;ldS`+j+=)bhR=Mk+AQx}laRTnfNC~h{LWqrYJU$!tx?I5?DzmBEiJG#3prJt%8E6e(uv_0BzdJpIuRp#&f1CVxa(e7LTePtdiVOqyg=kBJ;~@M%))O1H`2C&nokPG_dKzwt^h_aZdTq2>d17f=ve=OS6rQg4T_I;x{><_1;E5q`)rg?j%SSPLZqaC4691wamPA+5+VTugOGC)B!xG(yT~Ys!C*3=u7bh)!L#@XQy+n~HrsWLgK2dHhOFI~2cVw>FDw0ZM=<$OMdF;PloSzw`@i+85DKdOX-_!qVtv|fhQlgPV4!;-G^&+hPxcUpQ0afHG6+#45*B4MX7A2L=IsG!qCiE?nt96!XbuX$U#}u^M6CK+_y}WEYS7nK!!3wfb#d5mBAO=?Nh`C{;<N%t6N_fF%pHgG0gjl;;--60qghU_oedD6@yvI-2Agz;CS!W-kSgk)0xdwq%?SYVLdO%#Nuu`QvP?O0!qr0q09zYk|W_i|Z7|Rf}R=%FW;+wc?pf1AfgWdyOZg?OwhGgtgBF%L^lr5v6UvEnQ&uVV3UiRwX-cc#ypkYzab>`?gS<Z2Tes#+p3Jap$Uc&LmBGKoA0Z&vDcAAvyWkAg@+bWz<n#j*GDhb=40xV;1$_8`K9Qbaz0*s5M9z9{dEpra_G?_-OiOVvsED*&*LW0>F6X;32Fd_n0081J<C>^1v@{Gx^3HsL@3skQF$2-k@3fb@K)wLNtRq70(b1;=dNT?pde(=)Ur0`&qp{d*+2F%`$oq)$Gt!h?xGSCMwV%wgk23|$Hx6K6@u$PEw;&DRpFgvk6km*nd6f^u|P9ZBEMAiHbk>>-~&Iu@S{yW6J)j!6dBqhV9N~iZw(Lb&F!QDv|7uJ*Ub+dzWj>3^}pjBk-N=Kcvsgj=4+h-EVbBuE*?}>hN!yBfga$VM6ZB6$PX7@s@4#X^L>fa+%a?ZcYlGAdvIY{eF*<Wr_0vyNs6<b=NSH(%y>S{A=W-1(|&Ss)+p4Bxe9c75dd>jb7**&1;;H+FlILuH39&$QkH~s`&yxYUFVK7mmlLp(#S5;vY2OM=Bfdz*L7uvfRIK<|jSYVsOQOBM+%g8C5d=izM!bk3egUOu~6X@JW3bJkdaZPN5mt_(=gFy2*+E)oep&jTBV6^a$^Gu$DC&NZ{Y0=V_9rJCQMbkHklqM`Sj9C0S8-d!p1$zz-482H%+(vGSmyXeMJn0|JQVc$xWE$+l={nADY&Y3^FUyV=n)q&(p~$;kBPSx~-Bw`GFYpr(r-s60l~F~#Nasyb-)DJVC$cWw8sTV1y7i20hvl8-xQ}*bbK(KFTsLTpN4re!o-9PybhcBG|8{cu^ZAEMPD38pBE`)duwBD+RInX$>NKPEyB#XWTB+i8o{jd@5~L)&(}@TBosXQ%wf6W^@dX5#EzH4l%O4^Y0w=})z<*5Lp;FY@?YvK#x@;;F&J%U(&y)5(pf$JeNQ7Z13*-ejb@dLj&4SYuLn7?gq1^Jv3gmYn(kjoO0)W=~8VDZHCP7(`bgH|R^-hS8$dZLSE?P(p(|dmd*++_*vD~Y42=UyX*zUUPVZjL{kgyjDCA6>2<iJjfn-xj_VHkj2eg|JEFH^FO=MD_|pRggx3F#8<Ty^R=q1RQ#4h*J{cGQwnIqpj8PMARUc5}sD@T`>O_pbj#!{MwITH4Owp!=&-p}8wzoqO|eEZF?5`-dV5&TKZKbP<KU<8M)R3nA(CvY7cG628})!gb0;+Zs7mV|kZGx>$Lt+;LZ)x!udQOVmXhS;=3OG?qfgf8Rt$Lv$7u2Ng*O+s<6e#TvT-6B2N18TqiGS;MU;1j#ixjGb2$_1@o+h2%MkL3mRXxN{LH+HuPyHiE@QH;@0#B1l<fcUi#%u@h(1Bqsc)jj2xbl_Wove3as0q@bAi_kKLsA4?<h+k0yz-XG<!jV=+j_X<y}N!<zWe~Sr-+_>*0vD<Sq`KS5L!_~$NiLbxK#N0?|*IM)p*&XgV8*0}*M#n3oJ;vxAu-wPI>$~n5Z>-*q*SDAMk{-j`8wJ~)>+Rrb#v*makfTyQUqpZQEhUKR)05YU)1N0v{j5NPMkPYPO38ZUkvSb!Nlt>NR%ce0r?1pb_0*u_y%RBw<@%P%m^++C{aMm}dQ*BX2V-QJKatv``wO$FTe_NF6x^Wdim%Cwp4llOfo1gR`7NtmU&QsMAB-Je7Qx!a`)xW4b=?_c41Ctevh8f1xzsU+rEWdpKT4q1Qa#r`kxC~uyyLz}@K9H;QdmXv5H?ijI4~&HI32?sPCZBEY6Bcvs1S(mB&{|$9yKLhn+MqBYYg;o`qZ?G?9y7AXu!_hYLo7&^~5;I^m-V*E1{NH57)W>-Q5<hKeD?udTyoi&40fG$H?)H_mbA1<{{jLg7y;Gp10U1j}4!n_YCm@kDDJQ%c<D<uasLZc4d0r8Fp_c+=~!Uo;q4`gZFUP?n27)eQK5G@o#<xegFcUr=N=k!uUKa46)V26SydRE6U{7(DoVj(4+OWT-p9PdExJ;4~OsHkjE-~74Ef{TAydHkF)Cx_4_;>+eKTOPy7Ny7!FO(&9=)%N`!gb6J6YQZDsO0d57P!8^N=)cM=D2!w{Z(VRIK6q~BYwZQP=yvqql5VW+I>rtjGDn;p37uBpVEd_`d!fbD3Qo<851$^}<Uj;XHj*<N{zP|`Ku(hJ*+j20@N3(3SKQUU1OvCmDdy+-?@*_qv(37QTs)y}Z<beZv(hp{U!E>4r9<M)@GCx|;ycks4<fBfGcjxR1RlB2`qFCWg{?A7V){LOK4{6ClP53w5#cd<vW55FX5hnFY694D8j+&+BG4^ZGUKx>?^YXs5EMY^2m_fag1=v@UTrZypwh&_|fxUgF(SU?N-M!P+oi)M3BiP?IJugS?JRhAK)NZC4u@o+io4amr5CaUV|7)~Vil&i?OQqYlTE1YRG50$rF-?o}OweNTI*-`P9vjFt<jUhe2G=UkLzCewd`M!fn$qHj1LXNOBFqE(=u`C}1zn~F)FQI)OZ{_QIaK`vE*{sX7nc{nX?2)e98HVnIJ_`Gx=V2e|Zy=vvpSBy?5g*?sC-=4veUiTRZE9-vU9bLdmW`H-o-2?`;&2Qun7cxICG3%o4}4LiFF9LzMt;&$Hawm$X5&wx2g;0DiH~6=z$140FNHz&e{HEJ9%;FZ^eJo7jkf7$A?1J*`M2+;hwpBNdV&hwr)zw2ik_cBLSjBCe5VfdWEmPm^b}c05ub=^;;o}}bc}1CQM!*^IZ)&PEIiv-Sq~%i?YL*S>#DEcb<gHvbW{kWchuj<-r<Nzzm%{iqi;Z<Jf@nx7LuDHYtV=7pr`#Rt?O_rpLHphc>;$sQKh-(^(SDm9Zx@X9>i!fD%PCsWZ0YXftG$)_(X*^>h>L~la=5F+~<%~*j|Ofp8_P`=(jQ}B1-3;t(U9X2&;MSzhkFsD{rgQQ#lln%revf7PWOfu8rzqCX?sALNHAJM&WN1S`;2XDwmi6&KY^AG*Kwxd$t+Ix(iHNukrb?jW%lf@7LIOYXY`z^c|p})uPrlqEEkS^<=+s^30tX$_Vk^m-#YxWwdvZ{A9Q`rjHRuH?R4)mw@`8R50VqhHJ?LSBOViFqq!2?LCIRi;f&=N%P(}xzs&~@Yf2!;fkp)wv;i4t<=DDjsv|r(VccZ?$v#~OZTx}@H(ioJ9QV{@*@!bKybY3u)N1d{P;^f;R`PG&S+BJPi$w394yp#17Ew?n<+BIj2@<*bmW_{8qcQ&7;;4ppR8B4s2aXzk7Yv+YpL<tyd*_uMQG>EGyF4>oE>qSA@M?NlyVu?G2~Uc!Qh_iPM1_VZ>AA_DPu-5NOu82Y)LRg0wf*HRuwY0_r#x_km1#}eCffnhn##>CF4HlU8Zl7)BF5e8E%UFrzM1c#YAv-5<Q9FeQ(B?4>{^QIV&In1-$&-jUm_B&~I{!v`S7}7L<T1-x||Tjm73GWYj`GJjU+<1G*!rvAKE-^|BXiy;^M&f=DG&R)X!5-4*gS7ElSt*iu%OL~$FM>4h|!9eD?GiH}3pxD-Of%MkdaBMsx`-(s;TQuUzhGwQ3Jgr4Xr4RJ*np#P+uOmBKCNDn3xV~1voDLbiD*_|yoH;H`*oCWA3x^p-WubzltTWJ~5w9H#?FQQ*dJAFNhhw9kQau9-R)!c%nyw`>_HFE@m9E1%jCNFT3KZa@%D>UDXFe@0x_=}QQPy%Z%RGm#s&V?`TM8uQ)Q}B9dG&W{I(^`=PHCf5`uCHopxq_}jHqvz^ASSD>Lnq=qduCM>^RUxRj>aNj!mka!@}kClCL|v`EA;IC*n{A_XkZ_JT#H~P!=Srz&j2yZetPk}>!jHATJ+9D>GIKjBr8%{xi_ILHnPwn!%?#<ht1bT=R)=8PsQf5_v+}WAyF~|9zn0H<#-C|208j4@UMEQj$IsNG-LV?T87xywvx9_Qk{f>&151+t=q5$;iGT0F4Pp@#J@~&b9QgkfR@$=G5$#pjB2hna%J(A`XyM5$Q1O`8l&Jn&6%IB2cp2ypN?a2^4143Ihu2$AhfYDQr%T%r3_bey0r^RwWvL%n(n@dqDMwkdQm=h-yrC9bGccC((mPlJMDC{iGPZ;zA`*B?0K5qd#NU*i{JjMF0FUbIEiaVjCv)X65zmA!4LtTGGgb|Hy5tq`gb8-@$2!|{=ltrc%mV8^*yxw{(3v%FJvpj*C68WY-U42?1^V13exbl&~SZyzR_i?aquKRX@_bX<cNJj@>L%Lb?%9HsqYhj!{B+Icy5uN!wm?V;Vau6{6LYx*ge~bo}i&UhgR86+30;QqxZ&I=S0OwIEkj-Ow7R!2Iyb+PhWHH8J73q%jgXUzYeMSO%O-Kv7m1yoApK(^_a+nYtOV$qEB2kw+A~7oQ#ZiH2tnu-+;SVVHaTeFjybhekHnxJlgl-5!2fV^qbB|&aCVZ5r4shRw?#Y^N)9M10M%z#r-liT4r~65IB%#g0F8P+en$R5%mOJ1YHFA8FAJU@e6`6E&3c<*|A?FLaztL#&Om_C!fl6?pC*Z;cA%t#*H=AABMpO?-TJ;&!%yL(bbMk*!iU&)Ozh_)3)pW@(*X)>Mx$A<_~ZTt)JttjK5W$76sW7S5cXR{alDg_M@wBbjO8I$6pc2XBZyAV&n$+I%112YNG;BsSB^I7vgxV?lMYI5Lj$AR=*k-G$jr1I(J^_)0K&8&mi-jQJ$dh7MJM>`fu$!iyJf3dMB>4YI6XFY7k+}CO9~No`^Tz9FO}DSHI)7ST|X|-&ByYFZasw2qQ$Msf1{kxqI!~T)0p4W=Xn?iL9m@y6a!Feu8Z#asjMNp+NmZc=$Y3g1TBd@C@N#{=At5)$Ak>X}!PPg?H}F=G|8x%}S(MyemN7Wr$qN8_8P{&n}?Z#m_yrB^Rq&s-?0d&MW@u92g_1#8hOfCh8nQ(XMHOQVUVxoy_SXAn#$NlXbEJAK<|4mC9cg0~i1jf47Q%-7v!gQI_X2^`nhbIj2RYfI0`-KSUPUV#p(#OxYEp@aq9&%1B3ST0r<UDnArUfVx7}f<r&;CgJFxdDG%^JNQ3zo(n7'}
# <<< generated: install_catalog

def _catalog_source(module_name: str) -> str:
 """Sibling runtime file when this checkout is executed in place."""
 filename = {
 "ce_user_paths": "user_paths.py",
 "ce_install_options": "install_options.py",
 "ce_install_config": "install_config.py",
 }[module_name]
 root = checkout_root()
 sibling = root / "harness" / "runtime" / filename
 if not sibling.is_file():
  sibling = root / "runtime" / filename
 if sibling.is_file():
  return sibling.read_text(encoding="utf-8")
 embedded = globals().get("_INSTALL_CATALOG_EMBED", {})
 if module_name not in embedded:
  raise RuntimeError(f"missing install catalog module {filename}")
 raw = embedded[module_name]
 if isinstance(raw, str) and raw.startswith("z:"):
  import base64
  import zlib

  return zlib.decompress(base64.b85decode(raw[2:].encode("ascii"))).decode("utf-8")
 return raw


def _load_install_catalog():
 """Exec the shared catalog. This file must not import the runtime package."""
 if "ce_install_options" in sys.modules and "ce_install_config" in sys.modules:
  return sys.modules["ce_install_options"], sys.modules["ce_install_config"]

 def load(module_name: str) -> types.ModuleType:
  filename = module_name.removeprefix("ce_") + ".py"
  if module_name == "ce_user_paths":
   filename = "user_paths.py"
  elif module_name == "ce_install_options":
   filename = "install_options.py"
  elif module_name == "ce_install_config":
   filename = "install_config.py"
  module = types.ModuleType(module_name)
  module.__file__ = filename
  sys.modules[module_name] = module
  exec(compile(_catalog_source(module_name), filename, "exec"), module.__dict__)
  return module

 user = load("ce_user_paths")
 sys.modules["runtime.user_paths"] = user
 options = load("ce_install_options")
 sys.modules["runtime.install_options"] = options
 return options, load("ce_install_config")


def run_preflight(project: Path) -> dict[str, object]:
 """Stage-0 checks. Silent callers ignore the dict. Nothing here raises."""
 root = Path(project)
 writable = True
 try:
  probe = root / ".chaos-engine-state" / ".preflight-write"
  probe.parent.mkdir(parents=True, exist_ok=True)
  probe.write_text("ok", encoding="utf-8")
  probe.unlink()
 except OSError:
  writable = False
 version, fallback = product_version_info(root)
 onedrive = bool(re.search(r"(?i)[\\/]OneDrive(\s*-|[\\/])", str(root)))
 return {
 "writable": writable,
 "git": shutil.which("git") is not None,
 "python": sys.version_info >= (3, 14),
 "version": version,
 "source": "offline-fallback" if fallback else "derived",
 "long_paths": os.name != "nt",
 "onedrive": onedrive,
 "sac": False,
 }


def write_last_install_failure(project: Path, error: BaseException, *, step: str = "install") -> Path:
 """Sanitized diagnostic. Tokens and the user profile path are redacted."""
 text = " ".join(str(error).split()) or error.__class__.__name__
 for name in ("GITHUB_TOKEN", "GH_TOKEN"):
  secret = (os.environ.get(name) or "").strip()
  if secret:
   text = text.replace(secret, "<redacted>")
 home = str(_bootstrap_home_dir())
 if home:
  text = text.replace(home, "<USER>")
 version, fallback = product_version_info()
 try:
  version, fallback = product_version_info(project)
 except Exception:
  pass
 winerror = getattr(error, "winerror", "")
 body = "\n".join(
 [
 f"os={os.name}/{os.uname().machine if hasattr(os, 'uname') else ''}",
 f"python={sys.version.split()[0]}",
 f"version={version}",
 f"source={'offline-fallback' if fallback else 'derived'}",
 f"step={step or 'install'}",
 f"winerror={winerror}",
 "fix-next=python3 .chaos-engine/install.py doctor --project .",
 text,
 ]
 )
 path = Path(project) / ".chaos-engine-state" / "last-install-failure.txt"
 path.parent.mkdir(parents=True, exist_ok=True)
 path.write_text(body + "\n", encoding="utf-8")
 return path


def parser() -> argparse.ArgumentParser:
 result = argparse.ArgumentParser(description=__doc__)
 result.add_argument("--project", type=Path, default=Path.cwd())
 result.add_argument("--preflight", action="store_true", help="Run stage-0 checks and exit.")
 result.add_argument("--repository", default=os.environ.get("CHAOS_ENGINE_REPOSITORY") or "AutomatestHQ/chaos-engine", type=normalize_repository)
 options, _config = _load_install_catalog()
 options.add_install_flags(result, entry="bootstrap")
 result.epilog = (
 "Optional add-ons stay opt-in (--with-<addon> / --without-<addon>, or "
 "CHAOS_ENGINE_ADDONS=a,b). The one-liner reidentifies a project pack: "
 "the pack home gets that distribution, a matching project gets its user "
 "skills, and every other project stays portable. "
 "Uninstall remains: " + _installer_cli_text() + " uninstall --project ."
 )
 return result


def installer_help_url(repository: str) -> str:
 del repository
 return "https://docs.automatest.org/chaos/#installer-errors"


def installer_user_guide_url(repository: str) -> str:
 del repository
 return "https://docs.automatest.org/chaos/"


def _installer_cli_text() -> str:
 """User-visible install.py command. Windows spells the launcher py -3."""
 command = "py -3" if os.name == "nt" else "python3"
 return f"{command} .chaos-engine/install.py"


def installer_cli_prefix(project: Path | None = None) -> str | None:
 root = Path(project) if project is not None else Path.cwd()
 cli = root / ".chaos-engine" / "install.py"
 if not cli.is_file():
  return None
 return _installer_cli_text()


def failed_install_result(error: BaseException) -> dict[str, object]:
 """Failure payload. ``cause`` is the child reason, not only the error code."""
 result: dict[str, object] = {
 "status": "failed",
 "error": classify_install_error(error),
 "cause": one_line_cause(error),
 }
 components = getattr(error, "components", None)
 if isinstance(components, dict) and components:
  result["components"] = {
  str(name): dict(item)
  for name, item in components.items()
  if isinstance(item, dict)
  }
 unhealthy = getattr(error, "unhealthy", None)
 if isinstance(unhealthy, (list, tuple)):
  result["unhealthy"] = [str(item) for item in unhealthy]
 code = getattr(error, "code", None)
 if isinstance(code, str) and code:
  result["code"] = code
 return result


def app_control_blocked(error: BaseException, code: str | None = None) -> bool:
 """True when the failure is an OS code-integrity block, not a tool bug."""
 if code == "CE-OS-APP-CONTROL-BLOCKED":
  return True
 if getattr(error, "code", None) == "CE-OS-APP-CONTROL-BLOCKED":
  return True
 components = getattr(error, "components", None)
 if isinstance(components, dict):
  for item in components.values():
   if isinstance(item, dict) and item.get("classification") == "code-integrity-blocked":
    return True
 detail = str(error).casefold()
 return any(
 marker in detail
 for marker in (
 "application control policy has blocked",
 "os error 4551",
 "os error 1260",
 "error_system_integrity_policy_violation",
 "error_access_disabled_by_policy",
 "failed to spawn python child process",
 )
 )


def _plugin_list_timeout(error: BaseException) -> bool:
 """True when ``plugin list --available --json`` is still running past its wait."""
 if not isinstance(error, subprocess.TimeoutExpired):
  return False
 command = error.cmd if isinstance(error.cmd, (list, tuple)) else str(error.cmd).split()
 return {"plugin", "list", "--available", "--json"} <= {str(part) for part in command}


def note_keyboard_interrupt(operation: str | None, stream=None) -> int:
 """Restore the cursor, clear tab progress, and say how to resume. Exit 130."""
 out = sys.stderr if stream is None else stream
 label = operation or "install"
 try:
  out.write("\x1b[?25h\x1b]9;4;0\x07")
  out.write(
  f"Interrupted during {label} — rerun the same command to resume from cache.\n"
  )
  out.flush()
 except (OSError, ValueError):
  return 130
 return 130


def classify_install_error(error: BaseException) -> str:
 if isinstance(error, (KeyboardInterrupt, InstallCancelled)):
  return "CE-INSTALL-CANCELLED"
  # A still-running plugin list is not a failed install (#7826). The upgrade
  # path swallows it; this keeps a bubbled timeout out of CE-INSTALL-FAILED.
 if _plugin_list_timeout(error):
  return "CE-INSTALL-PLUGIN-LIST-RUNNING"
 if app_control_blocked(error):
  return "CE-OS-APP-CONTROL-BLOCKED"
 detail = str(error)
 if "Claude marketplace collision" in detail or "Claude plugin collision" in detail:
  return "CE-CLAUDE-MARKETPLACE-CONFLICT"
 if "interactive mode requires" in detail:
  return "CE-INTERACTIVE-TERMINAL"
 if "checksum" in detail:
  return "CE-INSTALL-CHECKSUM"
 if "unsupported platform" in detail:
  return "CE-INSTALL-UNSUPPORTED-PLATFORM"
 if "entrypoint probe failed" in detail:
  return "CE-INSTALL-PROBE-FAILED"
 if RATE_LIMIT_FAILURE in detail:
  return "CE-GITHUB-RATE-LIMIT"
 return "CE-INSTALL-FAILED"



_BARE_LAUNCHER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]*$")

def _internal_missing_path(value: str) -> bool:
 name = PurePosixPath(value.replace("\\", "/")).name.casefold()
 return "chaos-engine-write-claim" in name or name == "skill.md" or name.endswith((".json", ".py"))

def _spawned_command(error: BaseException) -> bool:
 frame = error.__traceback__
 while frame:
  mod = frame.tb_frame.f_globals.get("__name__", "")
  if mod == "subprocess" or mod.startswith("subprocess."):
   return True
  frame = frame.tb_next
 return False

def _missing_launcher(error: BaseException) -> str | None:
 if not isinstance(error, FileNotFoundError) and getattr(error, "winerror", None) != 2:
  return None
 filename = getattr(error, "filename", None)
 raw = os.fsdecode(filename) if isinstance(filename, bytes) else (str(filename) if filename else (str(error.args[-1]) if error.args else ""))
 if not raw or _internal_missing_path(raw) or (("/" in raw or "\\" in raw) and not _spawned_command(error)):
  return None
 name = PurePosixPath(raw.replace("\\", "/")).name
 return name if name and not _internal_missing_path(name) and _BARE_LAUNCHER.fullmatch(name) else None


def one_line_cause(error: BaseException, *, root: Path | None = None) -> str:
 text = str(error).strip() or error.__class__.__name__
 cause = getattr(error, "__cause__", None)
 if isinstance(cause, BaseException):
  extra = str(cause).strip() or cause.__class__.__name__
  if extra and extra not in text:
   text = f"{text} | cause: {extra}"
 missing = _missing_launcher(error)
 if missing and "dependency launcher not found" not in text:
  text = (
  f"dependency launcher not found: {missing} "
  f"(WinError 2 / file not found). fix-next: install `{missing}` on PATH "
  f"then rerun the ChaosEngine install one-liner"
  )
 text = " ".join(text.split())
 try:
  return redact(text, root=root)
 except Exception:
  return _REDACTION_FAILED


def installer_issue_fields(
 code: str,
 error: BaseException,
 reporter: InstallReporter | None,
 project: Path | None,
 status_command: str,
 doctor_command: str,
) -> dict[str, str]:
 """Build every installer issue-form field from local, redacted evidence."""
 runtime = runtime_environment()
 payload = doctor_failure_payload(error)
 doctor_details = "not reported"
 if payload.get("components"):
  labels: list[str] = []
  components = payload["components"]
  if isinstance(components, dict):
   for name, item in components.items():
    if not isinstance(item, dict):
     continue
    mark = item.get("code") or item.get("detail") or item.get("status")
    if isinstance(mark, str):
     label = f"{name}:{mark}"
     evidence = [
     f"{key}={item[key]}"
     for key in (
     "detail", "exitCode", "classification",
     "executable", "argv", "stderrTail",
     )
     if item.get(key) not in (None, "")
     ]
     if evidence:
      label += " [" + " ".join(evidence) + "]"
     labels.append(label)
  if labels:
   doctor_details = _bounded_evidence(",".join(labels), 8000)
 hosts_receipt = "unknown"
 core_dir = "unknown"
 install_py = "unknown"
 install_trace = "not available"
 install_trace_snippet = ""
 console_log = ""
 doctor_json = ""
 if project is not None:
  try:
   root = Path(project).resolve()
   hosts_receipt = (
   "present" if (root / ".chaos-engine-hosts.json").is_file() else "absent"
   )
   core_dir = "present" if (root / ".chaos-engine").is_dir() else "absent"
   install_py = (
   "present" if (root / ".chaos-engine" / "install.py").is_file() else "absent"
   )
   trace = install_trace_path(root)
   if trace.is_file():
    install_trace = ".chaos-engine-state/install-trace.json"
    raw = redact_report_text(trace.read_text(encoding="utf-8"), root=root)
    install_trace_snippet = _bounded_evidence(raw, 40000)
   console_rel, doctor_rel = write_failure_artifacts(root, reporter, error)
   console_path = root / console_rel
   if console_path.is_file():
    console_log = redact_report_text(console_path.read_text(encoding="utf-8"), root=root)
   if doctor_rel != "not available":
    doctor_path = root / doctor_rel
    if doctor_path.is_file():
     doctor_json = redact_report_text(
     doctor_path.read_text(encoding="utf-8"), root=root
     )
  except OSError:
  # Keep default field values when install artifacts cannot be read.
   pass
 return {
 "error_code": code,
 "cause": _bounded_evidence(one_line_cause(error), 4000),
 "failed_phase": getattr(error, "phase", None)
 or (reporter.current_operation if reporter else "unknown")
 or "unknown",
 "unhealthy": ", ".join(getattr(error, "unhealthy", ())) or "not reported",
 "platform": sys.platform,
 "os_name": runtime["os_name"] or "unknown",
 "os_version": runtime["os_version"] or "unknown",
 "architecture": runtime["architecture"] or "unknown",
 "python_version": runtime["python_version"] or "unknown",
 "machine": runtime["machine"] or "unknown",
 "doctor_details": doctor_details or "not reported",
 "hosts_receipt": hosts_receipt,
 "core_dir": core_dir,
 "install_py": install_py,
 "install_trace": install_trace,
 "install_trace_snippet": install_trace_snippet,
 "console_log": console_log,
 "doctor_json": doctor_json,
 "status_command": status_command,
 "doctor_command": doctor_command,
 "additional": "\n".join(
 part
 for part in (
 "Auto-filled by the ChaosEngine installer.",
 "The redacted trace, console log, and doctor JSON are in this issue.",
 json.dumps(
 telemetry_allowlist(
 {
 **_telemetry_facts(),
 "failing_step": str(
 getattr(error, "phase", None)
 or (reporter.current_operation if reporter else "")
 or ""
 )[:80],
 "doctor_code": (
 doctor_details if doctor_details != "not reported" else ""
 ),
 "commit": (
 payload.get("commit")
 if isinstance(payload.get("commit"), str)
 and re.fullmatch(r"[0-9a-fA-F]{40}", payload.get("commit", ""))
 else ""
 ),
 "trace_tail": "\n".join(
 str(message)[:200]
 for _ended, message in (
 reporter.traces[-15:] if reporter is not None else []
 )
 ),
 }
 ),
 sort_keys=True,
 ),
 install_rollback_summary(error),
 _exception_chain(error),
 _ssl_report_facts(error),
 )
 if part
 ),
 }


def publish_installer_issue(
 repository: str,
 code: str,
 fields: dict[str, str],
 *,
 opener=urllib.request.urlopen,
 token: str | None = None,
 extra: dict[str, str] | None = None,
 root: Path | None = None,
) -> str:
 title = f"[ChaosEngine installer] {code}"
 repository = normalize_repository(repository)
 resolved = resolve_issue_token(token)
 if resolved:
  created = create_installer_github_issue(
  repository,
  title,
  issue_form_markdown(fields, root=root),
  resolved,
  opener=opener,
  )
  if created:
   return created
 return encode_issue_form_url(repository, title, fields, extra=extra, root=root)


def _process_text(value: object) -> str:
 if value is None:
  return ""
 if isinstance(value, bytes):
  return value.decode("utf-8", "replace")
 return str(value)


def _graphify_uv_install_timeout(error: BaseException) -> bool:
 """True when ``uv`` was installing graphifyy and the wait expired.

    Prepared, Installed, Downloading, or empty output still means the process
    was killed while work was in progress. That is not a network outage.
    ``TimeoutExpired`` keeps the captured text off ``str(error)``.
    """
 if not isinstance(error, subprocess.TimeoutExpired):
  return False
 command = error.cmd
 text = command if isinstance(command, str) else " ".join(str(part) for part in command)
 folded = text.casefold()
 return "graphifyy" in folded and "uv" in folded and "install" in folded


def _still_unpacking_account_timeout(error: BaseException) -> bool:
 """True when a graphify account command timed out while work was still running.

    A graphifyy ``uv`` install that times out is over budget even when the
    captured text says Prepared, Installed, or Downloading, and when the
    output is empty because the process was killed while still running.
    Other graphify timeouts still need unpacking or wheel output.
    ``TimeoutExpired`` keeps the still-running output off ``str(error)``.
    """
 if _graphify_uv_install_timeout(error):
  return True
 chunks: list[str] = []
 if isinstance(error, subprocess.TimeoutExpired):
  command = error.cmd
  chunks.append(
  command if isinstance(command, str) else " ".join(str(part) for part in command)
  )
  chunks.append(_process_text(error.output))
  chunks.append(_process_text(getattr(error, "stderr", None)))
 else:
  chunks.append(str(error))
  for attr in ("output", "stdout", "stderr", "full_output"):
   chunks.append(_process_text(getattr(error, attr, None)))
 blob = "\n".join(chunks).casefold()
 if "graphifyy" not in blob:
  return False
 if "unpack" not in blob and "wheel" not in blob:
  return False
 if isinstance(error, subprocess.TimeoutExpired):
  return True
 return "exceeded its budget" in blob and "still in progress" in blob


def next_fix_hint(code: str, error: BaseException, prefix: str | None) -> str:
 """Return exactly one actionable fix-next for every failure (#6325)."""
 cause = one_line_cause(error).casefold()
 rerun = "then rerun the same install one-liner."
 if app_control_blocked(error, code):
  return (
  "Windows Smart App Control / WDAC blocked an unsigned Python child "
  "process. Install a signed python.org CPython 3.14 from "
  "https://www.python.org/downloads/windows/, set "
  "UV_PYTHON_PREFERENCE=only-system, then rerun the same install "
  "one-liner. Do not retry the failed repair in a loop."
  )
 if (
 _certificate_verify_failed(error)
 or "certificate_verify_failed" in cause
 or "ssl certificate verification failed" in cause
 ):
  if sys.platform == "darwin":
   hint = (
   "on macOS python.org builds run "
   '"/Applications/Python 3.x/Install Certificates.command", or set SSL_CERT_FILE, '
   )
  else:
   hint = "set SSL_CERT_FILE to a CA bundle this Python trusts, "
  return "SSL certificate verification failed (" + one_line_cause(error) + ") — " + hint + rerun
 if _still_unpacking_account_timeout(error):
  return (
  "the command exceeded its budget while work was still in progress; "
  f"retry when the machine is less busy, {rerun}"
  )
 rules = (
 (
 isinstance(error, InstallHealthError) or "doctor did not report" in cause,
 "paste the heal prompt below into any supported host in this folder.",
 ),
 (
 code == "CE-GITHUB-RATE-LIMIT",
 'export GITHUB_TOKEN="$(gh auth token)" '
 "(PowerShell: $env:GITHUB_TOKEN = gh auth token) "
 "(or GH_TOKEN, or run "
 f"`gh auth login`), {rerun}",
 ),
 (
 "java_home" in cause
 or "environment variable is needed" in cause
 or "mvn path unresolved" in cause
 or "auto-provision" in cause
 or ("jdk" in cause and "javac" in cause and "fix-next" in cause),
 (
 "ChaosEngine already tried to auto-provision JDK/mvn/JAVA_HOME/PATH; "
 "open the prefilled issue link and launch your agent with the printed "
 "prompt so it can fix the install locally. "
 + INSTALLER_ISSUE_AUTHORITY
 ),
 ),
 (
 "maven tools" in cause
 and any(token in cause for token in ("checksum", "crc", "receipt validation")),
 f"run `{prefix or _installer_cli_text()} repair --project . "
 "--component maven-tools-mcp` (discards the corrupt cached JAR, then reuses "
 "a healthy version or reinstalls), then rerun doctor.",
 ),
 ("checksum" in cause, f"check network/proxy interference, {rerun}"),
 (
 "timed out" in cause or "temporary failure" in cause or "network" in cause,
 f"restore network connectivity, {rerun}",
 ),
 (
 "python" in cause and ("not found" in cause or "required" in cause),
 "install Python 3 (or leave it absent so the wrapper bootstraps uv), "
 + rerun,
 ),
 (
 "core is missing" in cause or "ce_core_missing" in cause,
 "rerun the same install one-liner so ChaosEngine can restore "
 ".chaos-engine under the existing host receipt (or uninstall, then install).",
 ),
 (
 "no download found" in cause,
 "the requested runtime is not downloadable yet; update ChaosEngine "
 f"(newer releases fall back to the newest downloadable patch), {rerun}",
 ),
 )
 for matched, hint in rules:
  if matched:
   return hint
 if prefix:
  return f"run `{prefix} doctor --project .` and follow each fix-next, {rerun}"
 return (
 "the issue below already contains the redacted trace, console log, "
 f"and doctor JSON, {rerun}"
 )


def terminal_issue_link(
 issue_url: str,
 *,
 saved: bool,
 live: bool,
 handoff_path: str | None = None,
) -> str:
 """Keep a multi-kilobyte prefilled URL off an interactive screen (#6325)."""
 if not live or not saved or len(issue_url) <= 300:
  return issue_url
 label = issue_url.split("?", 1)[0] + " (prefilled installer report)"
 target_path = handoff_path or HEAL_HANDOFF_RELATIVE
 return (
 f"\x1b]8;;{issue_url}\x1b\\{label}\x1b]8;;\x1b\\\n"
 f"Full URL: {target_path}"
 )


def _clipboard_argv(platform_name: str, finder) -> list[str] | None:
 """Native clipboard tool for this OS. The command is spawned only when copy is opted in."""
 if platform_name == "darwin":
  return ["pbcopy"] if finder("pbcopy") else None
 if platform_name == "win32":
  if finder("clip"):
   return ["clip"]
  ps_exe = finder("pwsh") or finder("powershell")
  if ps_exe:
   return [ps_exe, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", "Set-Clipboard"]
  return None
 if finder("wl-copy"):
  return ["wl-copy"]
 if finder("xclip"):
  return ["xclip", "-selection", "clipboard"]
 if finder("xsel"):
  return ["xsel", "--clipboard"]
 return None


def copy_prompt_mode(environ=None, *, tty: bool) -> str:
 """``off``, ``native``, or ``osc52``. CI and a non-TTY never copy."""
 environ = os.environ if environ is None else environ
 if environ.get("CI") or environ.get("GITHUB_ACTIONS") == "true":
  return "off"
 if not tty:
  return "off"
 value = environ.get("CHAOS_ENGINE_COPY_PROMPT", "")
 if value == "osc52":
  return "osc52"
 if value == "1":
  return "native"
 return "off"


def copy_install_prompt(text: str, *, mode: str, stream) -> bool:
 """Copy the prompt. OSC 52 only for ``CHAOS_ENGINE_COPY_PROMPT=osc52``."""
 if mode == "osc52":
  encoded = base64.b64encode(text.encode("utf-8")).decode("ascii")
  stream.write(f"\x1b]52;c;{encoded}\x1b\\")
  stream.flush()
  return True
 if mode != "native":
  return False
 argv = _clipboard_argv(sys.platform, shutil.which)
 if not argv:
  return False
 try:
  run_env = None
  if sys.platform == "win32" and argv and Path(argv[0]).stem.casefold() in {"powershell", "pwsh"}:
   run_env = {k: v for k, v in os.environ.items() if k.casefold() != "psmodulepath"}
  subprocess.run(
  argv,
  input=text.encode("utf-8"),
  check=False,
  stdout=subprocess.DEVNULL,
  stderr=subprocess.DEVNULL,
  timeout=5,
  **({"env": run_env} if run_env is not None else {}),
  )  # nosec B603 - fixed argv
 except (OSError, ValueError, subprocess.TimeoutExpired):
  return False
 return True


def _gh_issue_hint(repository: str, *, report_path: str = FAILURE_REPORT_RELATIVE) -> str | None:
 """Printed hint. This function never runs ``gh``."""
 if shutil.which("gh") is None:
  return None
 quoted = f'"{report_path}"' if " " in report_path else report_path
 return (
 "gh issue create --repo "
 + repository
 + " --template chaos-engine-installer.yml --body-file "
 + quoted
 )


def _failure_step(reporter: InstallReporter | None) -> tuple[int, int, str]:
 if reporter is None:
  return 0, 0, ""
 name = reporter.failed_operation or ""
 operations = [op for op in reporter._operations() if op != "Roll back"]
 denom = max(getattr(reporter, "_planned_total", 0), len(operations))
 if name and name in operations:
  return operations.index(name) + 1, denom, name
 return 0, denom, name




def format_install_failure_panel(
 *,
 step_index: int,
 step_total: int,
 step_name: str,
 cause: str,
 cause_on_checklist: bool,
 issue_url: str,
 repository: str,
 project: Path | None,
 prompt: str,
 unicode: bool,
 color: bool,
 intensity: bool,
 hyperlinks: bool,
 copied: bool,
 session_id: str | None = None,
 state_root: Path | None = None,
) -> str:
 """Failure panel: headline, report option, and a prompt between horizontal rules."""
 glyph = status_glyph("fail", unicode=unicode)
 if step_index and step_total and step_name:
  headline = f"Installation failed at step {step_index}/{step_total}: {step_name}"
 elif step_name:
  headline = f"Installation failed: {step_name}"
 else:
  headline = "Installation failed"
 lines = [
 "",
 "  "
 + _report_style(glyph, "1;91", enabled=color, intensity=intensity)
 + " "
 + _report_style(headline, "1;91", enabled=color, intensity=intensity),
 "",
 ]
 if cause and not cause_on_checklist and step_name != cause:
  prefix = "  └─ " if unicode else "  +- "
  lines.append(prefix + strip_controls(cause.splitlines()[0]))
  lines.append("")
 if step_name != cause:
  for extra in cause.splitlines()[1:] if cause else []:
   if extra.startswith("!") or extra.startswith("Fix:"):
    lines.append("  " + strip_controls(extra))
 short = (
 f"https://github.com/{repository}/issues/new?template=chaos-engine-installer.yml"
 )
 tgt = Path(state_root).resolve() if state_root is not None else ((Path(project).resolve() / ".chaos-engine-state").resolve() if project is not None else None)
 has_target = tgt is not None
 suf = f"-{session_id}" if session_id else ""
 report_display = str(tgt / f"failure-report{suf}.txt") if tgt is not None else FAILURE_REPORT_RELATIVE
 prompt_display = str(tgt / f"agent-prompt{suf}.md") if tgt is not None else AGENT_PROMPT_RELATIVE
 if "issues/new?" not in issue_url:
  lines.append("  1. GitHub issue:")
  lines.append(issue_url)
  if has_target:
   lines.append("     " + report_display)
 elif hyperlinks:
  link = osc8(issue_url, "Open pre-filled GitHub issue")
  lines.append("  1. Report upstream: " + link)
  lines.append("     " + report_display)
 elif not has_target:
  lines.append("  1. Report upstream:")
  lines.append(issue_url)
 else:
  lines.append("  1. Report upstream: " + short)
  lines.append("     " + report_display)
  hint = _gh_issue_hint(repository, report_path=report_display)
  if hint:
   lines.append("     " + hint)
 option_head = "2. Fix locally with your agent"
 if copied:
  option_head += " · copied to clipboard" if unicode else " | copied to clipboard"
 option_head += " · paste" if unicode else " | paste"
 if os.name == "nt":
  rerun_hint = "(re-run with '$env:CHAOS_ENGINE_COPY_PROMPT=1' or --copy-prompt to print inline)"
 else:
  rerun_hint = "(re-run with '... | bash -s -- --copy-prompt' or CHAOS_ENGINE_COPY_PROMPT=1 to print inline)"
 term_width = max(40, shutil.get_terminal_size(fallback=(80, 24)).columns)
 lines.extend(
 textwrap.wrap(
 option_head,
 width=term_width,
 initial_indent="  ",
 subsequent_indent="     ",
 break_long_words=False,
 break_on_hyphens=False,
 )
 or ["  " + option_head]
 )
 # Keep resolved absolute path on one unwrapped line so directory spaces never split it.
 lines.append("     " + prompt_display)
 lines.extend(
 textwrap.wrap(
 rerun_hint,
 width=term_width,
 initial_indent="     ",
 subsequent_indent="     ",
 break_long_words=False,
 break_on_hyphens=False,
 )
 or ["     " + rerun_hint]
 )
 inline = os.environ.get("CHAOS_ENGINE_VERBOSE") == "1" or os.environ.get(
 "CHAOS_ENGINE_COPY_PROMPT", ""
 ) in {"1", "inline", "osc52"}
 if inline:
  rule = ("─" if unicode else "-") * 72
  body = prompt if prompt.endswith("\n") else prompt + "\n"
  lines.append(rule)
  lines.append(body.rstrip("\n"))
  lines.append(rule)
 if color and lines:
  lines[-1] = lines[-1] + "\x1b[0m"
 lines.append("")
 return "\n".join(lines)


# detect_install_hosts is defined canonically in bootstrap_parts/03.py.

