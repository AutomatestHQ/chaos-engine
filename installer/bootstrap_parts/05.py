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
_INSTALL_CATALOG_EMBED = {'ce_user_paths': 'z:c-rM$ZFAek5&n)}aluSxK$WBtXWD6%FddG>*h*AUL()!MSp^~RC?W;{4gl&UuKU}&yLSiN;f0`V+0&$7L=xEB-P_xJ_64wQ+a5=pB|MG8Tb{6GoUr4S7pJ4>CV(4$94&*JE?an+*JWwuWxUJ0Xu*8XUvahw67FYl67aNdodwbMo^Gx^e>|0IanS?YMhoCRpa18uFD}pL%$d&@JmeX7Z?;~tfGb{@aBuOz@Na5mD=%YN!g;69PU_`vQ_eE@+=N~Rs;>=&*f3)JK1j15y0MTCLw-n|@Y^8Xri?W1rP)IW7rku7f|R}Gn~Vh!vh?}4EQ+%gtj9a+_?9o&iYL5p*|u#hlX%Tsce%~B33pu<tT%Czfp)OQ%YrycEqQ6>rK>QwRzKtXM#9y%^dS`tQ4gS1+%Dj!wctzU-UZPjzDu1B>wV9z<2XFBU_Ho=fMGxK)|?Fn%#Jc!&@a3Mmei4htbT4WTq8*3I)1+a13R}~xaCJ+@`N~`9t8*d<$zRFwl5akdP!Qk1gDb-KAld7n6KhBcj1hj13b(m@UtV*jSbijUYK%S6qxu$oMyD953Y0kVmO|<qx0vd=Og#!bTn~ajQ=qLuL;0+!7ozgG58DSP2d}NS(bQy#(W-zeLOA($Co6*0?dR4<I!!9#8Ll-XO3OZ+wOuAojxkMaXJ<YmN^g5PuW5lOx*&)EP2ofa6f(A1@hqcK04TB8)d<okCG%#kQ7);d%zEtctOhH3r6Ex{($c2*h(W*?_x6k;q+`|cZeKJT-_6_E2&RXfR@&jwTJ6SvPgp4Is>8blga6;icLh^)GxRg&R$gLK?flO_O=lxZCJ`#+V6<q{X4w<-ljz&7&5-zEQ64nwsq8Hl#Jie!8#pw$ZQ{>tj7t<dUyoF#{~qDBbGewCAh2tE`=oz74JJ9pZ{?BT=`$Z2`f^<7GUpf!|ZV$r}6t>p9^$|K+<b3trI-FxHuWkhLv+k;y43x#Ti$3kSVd@5SvBtl4*yV4T7?b-zTxR29UH11&Lef0BoV8!X<4xCTE!;?3(rWi<_D){c`ermkCQd10J+7<W;jTCEeP+6?7v^ij7W$H+Q%Yfy~M2<VpNTG5h4sb2dI6o_z`rI*WZTd?Noj3$7C{d9bC7Fz_iGv*~t&DDpVJ!ks>aSB11e{F<)3gzw{CRP8kS7v0_AVAI)fHhMA-%eno*U5pM0E&IuwO_$K@cEa9I>vvLUtKU&+-JBea!oMar4v$|vo!{l${tx_)Ec+pTcZ>_uN9Id1>{FymsdcMch5W|zAKZr8>yed!#;`UE*Rv~w@J_z<@Y~9mqO74_i0`5>_7-kqgbkA{SW?%56n)X4QU{&N<{7Ua>Z}hH*K|JbQ)U0N@OEsD7c7g}W}D@rQyIBo(UO0ud;XVi-ssE~%b9A$u@8oZIt-~tXLl<eu^_{%7~*k+?KqH9+ntKF6z|Y-FCipBp@D%fV5eL)yA-U{=R+_3K?w1`5b0vmu9`tOxe>a}AW&GNW0`zl9eGhB*CTSIuJm8=tBT-o;(`G1SskC6yNF{WyU*u2Um#q>0OD{I0=$Ezex3s*u)J|pShd1|3ah@5p`C6{oZr%0La{3Eo5$0<Wv<GqT$zrh)6?;}dwK%i^2+^b^m+<s>j<|r>zka??#kQalhH5k?8Rg>Jkc(XFGlBht7gUUe0KVLGJJJ9dyVbLtI=dSoRyfK4PVx-J$^Zvjwemao=?U<nTy0YMUL%UaBnx|X$pmh8!Q~~U8qBXjHWm2-|QUYazG#C4{%ku!$hoSY5|i>SO6|6ojuJC0V^Z8k>3Sz497jf8!~>65d%zf!PwiEvo(@w$A&*GeZWz3R!F|@Y(pDuND1)MQWjdY)ftn~bbR(|geN_MW1PLNsW<E+8x>V7QC1f4q|4kcO9K?4ZuK`F06Ery4lI)DA+6#EIG*xl94;UZzQCbfjNy+F0gQAA%SU#_Wr&3^SQb0ORk`3gzM9n)T^=j89Qvi+lDqP*Lt~i=d{l>8MA+%8WrUL$(LowSkh3CRu<A-y<WMvo%va=b?VQKi>3S3LHIFjBpdjz6XxFQtjhcrBsf+VPH}&HUU$}R1@;2RgC^CtE<v3W(Hz22<;H|S{%LVGKx0!bxa@j_qA0Ehs2P|F1+i<}`no@1E6zfz>Z&1$0GHq`27EA<z=4T~a3Z}w?oSck`8y)*Qeb^9X6>YOL6Kz@96BS3x`kl`IVhr$dHhevr*d3Y&<L-2~L9?~9p((`0@b%evcv4Nqk76}F2Anl{=&lV>_)aJZB-e4avfo!k6p7~pMkf?hj#gP73ZwL(cH+S%>;Ia@k+3-q9?e)4^1)LdsMu2#h2a(^Ye`B-fzKBz<P>c#$#UI}1QdD_0U9Jcgq{=9Ko&c?&>E%oj<$`Lrk3eO7<74*Y1Oe2Z(VlKWg;$#0QC@eYVwd-mjqFd0&HI6-m+AYqIx3czZHlg$N!%-Fx#S$n3l|dMKW1H6+Vp!rno;&B37tET)q30)ai5@bVSuiPqMDo1z9W&w>OmL`sw!CN$ksi4SWCedcS?u`&-}bUHu7zs0V-YbVN_3uo%cUm&X_ob}o;;d3II0Z$XE0gO70r>akfLnzd(t{!9LFDT<Rdf`Nl2M{cVQ1i2qCxMOd#W$&*xTv+jY!OH<jUq8Fb9a=Nhp(dMJ=%xJ*xB0&JPON=z8|g+5Fo)7y81jYY=ZzWXz@$E){E|wy#q@F$#@A5o5YCWKh#4}rU9!?r88~-oI#`o$rzX1^RrAip<hbVX5!jkB0mm$BLIZeZx{+#<@&j#1t}CXC!IVRQNDa{zD)%UZL<DY;D^fx^MV#YiBhqO*Hy}-~)IePE_*AhJ89<M^49>K_dC*b6N+iu$q9YH2wjR|tyvP^<NQ6|SIq4}D)wqV_Pz>T^GpCMIc533e8D=Z1dLU>GN@wzFeU`JBAFtN|63OOI-8QnHJavXzk$d6dKDDxrT7X@qi<Q4au?pSmAdgo0d{V0&1*a}-(U-Zb&;&zY+!r}r+z?)4HU=u?Nl)mqSNK4>$aIz6iQjn3hvN+v0#M5?2j2yu@MWi<t#=jOLvvb-X^v1MM6Y5rN+Tn&#Eafy^B+R<e3@+_t6wgGG81L@)fMo)yh1`OayRs9gU%}BNx>^WMIka5BpiLSYj3$GeQ&ej(ZX>yeS}yC55ryK)9x<Yh;y!qPCAGv3nHqW$jijOERAyt&Wz39AoSMP3y*>F>m&Mm`PCJsom-xye1Hhh(I0Y)<v?@!HCjSqjAn3!It7*~8ai9~y#WL$Ph#Zmm{QPf$|KQjEFKZKvI1#IB}I{>x^=Kqx?Mxk$P<?sC&BKchEx;a%Mnx>X}Hl+Ahl-(#7i?VVE8#zB9$!m0@b>zN5Zs)qX%WTwwC^4GX8ONJZpG(pfS?X3qw<-MvbJSztLhQGJ*`aWd@}l>Q=44i*zLA`gcldAHF)RIlO4W?LKx57}^B_;p-y625NEmD@~UgAYDPMrka-y)TF#YoHb{4HNaN4<s!fp{hb(Tf_@1N+}9g-Q>{u=YhiR6JNt=AF)Y9d_?!gvNWi?y-g3Udce=Jw5CvJ_g~4y&jaqUoDnjOm+>7$Dr>R#{6liB;E<pPw;>{l#_G)U;j6D8T`CjgK#&AV>ex*v^4^@Pt`0z`$3HmdRV6P(AfIGR#rmnEk2@Z7eor(qA$>`_F>1^cA#^W>iAzBScvl|44#CHDv-4~aKZ|?fNtIiw4<cEkOZvaT%TthhId`{1&v*FnzS;_rYx#3vyWPCguPaelG^#OLW^w19u5mFX0)@wO?8oz;4fG^&-_y(YH1jg%oT4C)r!gf*Kef%`Rl%yBjhzonI$m{u!9!5wUQxTHuUxbK)I!iomh#Uod?E3+GM#)EBfjXcFUZtWea&n3t)sC@`{7Ho=@Eb$mv#X{aqg9}IbJ9y)y@T+>pcW-fSZv44x=wXojV(}VPF2KpN>x#$jZ1MCo(`YKXQxC<>h|UHKf*TC4=oextOkg)1mrk-f?O4+t9V&tT97J7K%`<N6*d)pm=~>Ga?mRKr3=uYe&(w*%FCx6T`0=kL!mtYzDb>(#TFs<#q0L5?-MBa=xOpFa=!gBgKg_kvu%r<-CU4kW&>o=OW2JA4<oo60d-eaBuqrX2!t+_70q4LV-Zn%Ix60fXh1`1rxjWWxoNR&9S`Sf&F=*Zk)S={2vh3EXV;p_7HwN5-t&JvjO6`VCUTY0|ETMw4h@vw#A$GktIc+Qw-1X6khoEs^3^?E05yuTuO56Th7?_?<V2BLG@{~ar@bg?Tcc~<4#-ZmgJ}`JYk@AiuvjBdSlZyLs+qdcu2L<ft_zm3%0b(z%Tl3csp6T|m$GtgIxC0;N8=^G{GP5}v+q&&kaOn*hYozws~=tV8SwBskoNs!&`@goyTC&E&MI0Jv|N_(?Hz3Wz1>nh0!^uI{7`h&l=<wKWA362ZHW3~ai&>hJ?SUHmS#0dG&L#5&AbH8V^`*ZrFzbhD|V$GMN-8tC2T(gQ<Al{`=Hkz%&UM_)wp#}VpvWG{n=~0;wj#v$~<kEnyrgMwhYkvW5O~>59(k5gb#8!6cbZ5Nc!x?sU2rkOjT<kWxp2dG)eeCTP6H12{KNG!ijJyUI3*R5-Cm6&jazXhXILhhY`D0*^DH=Y{z$)=DSi}w|39($*dr14Y$N>M!er5tZ9x|@C`*%f-PP%iR$0IRNWJ3-PTC8+gT4)V7N!%?!mKgaA3Kg$M3;4-XcZ{8w5oYN$*S6_b+HVv8p_wruSgv!$^01lr!rhy^;4CL})-zBc+&Mmj!8DHCdX$s-haBsz$Ie>MqMJq$ttqpP_Fv`G&eyg@K;QevfR#(@lI6hDUw~X&|~W{x1RrEtK@>pZJ8{LzkuTHt{+0SKNOK8gvnQ#9QMX5g5%gaMG<K{_!<@YpDmT5804&mmSa`Tz|}l1tEOw_lOOxUw+8eGV!Zhq8vZ5cf5yEv#v7jY+Ty(4uh8It^WeJg#nT', 'ce_install_options': 'z:c-qBX|8wFvvj07Qg&tdV3-d6Oz1_Qem8-mZ3}Gg`A;1B-xw)+^#{mJ}7~AJB$*^Dk_t)K$Y}wex5a!-h?M<-dR`*A(R;$&L8jZ%l4I|5Oc)&bAvOSkAEcorMndL57wBc;!SnH5IdeMe)Hwt#l_iQ%`S-7zR-nn>qc=Ws|i~`H=_`8P(`tISu7G&WOlYhdi1^mOVR<XOdda#yDQ@$~&iU*`+7y<Xa(2l$yrDYg?;Qh=O5j=qpb_}>g&NO!5w-qt(#SQVzwsX;FG%i+ww`HceilaE-rpfHB?*$PMb-l<!S;GtUC|LVe5OVd~3&qDvz+&N8VaP-Eb@E7*@U3X$*pKS%1b$xJj%Raoa5H1qta-s2P&!`nMjQY1mi!C-wGO-|@dw}9t}WmCw&O+gx94*gON$qA5PAXqX}OWT4y<Q8+9h<1N9`l=cS|tQ9S*v)J~Hwve!Jc^uJR;)zZi^W^XYwWJ{XV8@o4zjRQzADDE1xxBQ$QCbvm7&P#~>F*09|rhdP(g66%rSp>@$4-%ZA&{%CHFx_5nr#+GlPZHZm@)3+RJ!KEaYzp+>1mG8N`$g&+FzV*zvmP>!zi>+Y=i;W$DK9Hc@n;T#}g?q_Ed+i$GlkGU6#1-)4Mi|9Q+Y=}T(IT)`krBo~NEF&wUT7>l&?!$;`?L3Ggd8gq;J&zgX+Sa8<qj0wZUyy_L-TOsac78{#lsC!=kD5exe<pv2(`xx56Un3Gj{+idegeN>rKpAfBN_SRM#BjNfOa;%RSaGME3cY=r6JuC@57Fd7cv*+l5b6^@an{&L8`qu_n;tU$`6csEJCl40dJ^3n_M7u>EuBN%U7H0<h*w`nmD~s`z){zd!xZH-`hzoI<kD-J!pAxNAK+^6L;fIS)Ik-8;Z|V3~j*JQhS}{ob@s1c9DuiautV%?1=`b)X5Lzwl<zh`cB6{ss*Z@aQ)m`sRxlEPs3A0N4I!gAb$ewBLh%(YpAbq&GJOyVvs|=B*2Q#H48)lU=+5jvI}!%M$|`crP8WPEZZlC7TQnn~(2?44(XzLAyjd_Oju^RzYDb1K1m$>+CvcpRnK+ShV1RE&0ldo#={rk7(%N6?856&OuEH<&O<_eEBDLp9_0vi(Z)t1$c&)k&!L?08}^93tJ14Sv{eqg2#)EXD@gu6|BO1ww#zNLEy#6b2)N^4R2O5A<N`>Sva<dm|ejj<T>#0z2$(ZW?LSt`ToPmdbR@ndmPtX{Q+OCfHmz2pwCPw)_n8k=>^7uP_f@)#((dr0Vr7<xY@_amo3J=VbRV9#)KyS2u}@s@RO(pwH6S85wuCv9XpJE%+UG?>+oKHiGp{)@Q*(M(q6z^Ys+D9WjQ+wUsH2JNi5NU0Tt~-vtgilHo-76BHyumG~Hlla-zTkP|WL9BW1PoE0X#hyRA}H>M8ge_3XNVtw67Zwq7^xCqw#;3JbJmJYp+sA{KdUX@}U-iWKw+CMxJK!+5cyjTc9Tc*5SwNAh=vh>{vzH&=~(@kYDVmhwZT@}2oB{ubN|#l99AZAKtNLQrV#H7OE4(^WRDD_fDKva&wCGSa+j7!pCmn1*Pnd-VaKk6PkCsd(6Uq)U&n?JP}cj)XRej+JRo(Zz)M>OXVvm~cEYR@TCH*V5_hup3cx$hKCr*pSJx6VDLkVy?$vcv;zNwgRgw3|OU_UWh(LW)1*{L3lyhDBU}hOzBdi8%G}049MO7?X4J!#Q=w;goZ(H#UH7D;V;sz#s@pPjUQP`8$CfDye0i-T_^Nd@3uRhnf=j+!KiOe`;+l(Fdt7p6TV<AubYjM5~87%K~2~YP5UjW%(rc2Q?9>#1uIAf>ncQTm4Rz(*=}8AfR`2OnDWRAn0Pnsj(WFcSctbJILO`so#QdETy&LMZ84mHO^{D2(W=j01wNqGp)Gur1S5yksTN98?r;lw;vYMo;eU5`H#eOTYdU;wEq3g(^Mm%d#lZ4f?1xKZ!@n@}0_~`XXK>_Z;82%gDqkN2H4!XDRX#F(p#o*lenpuo8bZ3q70N1Hh_aTr_rW6r7fX=2V)!j`7YJ#};DjHeQGb|+Gp#E{G~qBsRAX8?I8ah>%^I@iMymqrLtGaD=JE)<)TfTOS~=3rDa6zWlpR?UxP}^B(7@;#k-c763;2Ji)-Z5tYCOj7(kV1L<M;1}@NXHK@^v0f#Yl=}!h4FPCQk8CtBthMgOI4=C~3PHSYIby73$*ajGCq@igWrh#K%HDCJ3-!Y`=(w_tWv6`R;ynGb{yJD{{~ZXaeh4<6|?GM7qA$jeia%RhHp+5vq_}Smw!KPWpF>3v_7b!x;<%5eGvey^?*ldR@g7>wm#{9bYmlWV6}O?DeN}^ZlS4^5oltfG?~9xHFO_V1o=*V1F$UtC|G-J9E7;X;!SaitKMCW<?(kttDG;m=%NDM^uRSC3rH9XD!1{mfsJzX7_%6dwt2!Jq;O*>0kxQ8bOvWGA@R4f0eD!ECcw@+0pGBEEa*N{E%?r`B|Mtx4Cj0OAy4^&8H0yc*e28@2?mq7kuS8OANVUaKJ{Vd$GYT*_4&FI;??FFcJ2=5{1M!Z4r3I*lgg%0KpmuYYfj`F<G9%rdV62A>=D)hFNbs>DL)AB@SsfNPtPlN?9)smjWc#K!z&E%-7=cYHX?+ADQ0TzwncKPwcX>{GM4W=<75RK7)sV(_7aw6!rc7lESVP)4_K=Q|ImA5UX5?ik@^LyH)UQF}@rDL!PNRO+DWxMe)vi26kM=zrf@YC#tIbWF4qENSl#57Manz!G~#g-Z$rC^M2N!UVm3+k#YqOyFF4oBk~L(UfMndlGk;ERG6!%&9Z*ck=RtVln5a#L+1$pQ*+k`t{vHy1IqE1D6t++-QNZ1|4ssL83R*)VDI7(I&T=Vo7s>#)(%yS6b-sM27ZgCeD{OljS1z;n=L7FxWR}wgQR5e(*~~Tmo`<^aX5dAy(4hYjje%-YDGfFUeHQaWg{*@4FdZyj`CArbRICSR5}UPn({^?!t7;HqudN;^XcH-{k&pgtCu<GW@Q;qTO%(}*%)#x&s8A8P+>mXq5Wt(a&0YvF$%23lUTGU9s4z}Ru*sLWQBiOIPnrjq~^kN!*~nLyY-g5o%8s{quKo(+Nf5k?<$Mz4cU@x&VNmwYVNC6@}Pz{6yt&&JrD}y6F^$+Ow>LDRq7rj4_QjK$~AZ$fMtyw#3Xds*~(?rG(dq13DpsbVaB(+^<L1%Mgg~?)CyZ`?g|^6R3+9ZQn%#_*x^1cQIjKrPTtmf;=*qBDdI_H!Vm1N1%A*nu)z#;m<-}yu}6T0#eN%0xgdhWBQEGQXmxm*m=BHQw;>C8#F{SW%Mb?j9S_CIl<P%eIzmG}Z&f&qcjKE{{-QuPRXZIIQ$eqVSp@bNXCVoz6ytojp9}NX<9$e3iG?i)n6*frU!|{_S(k3M4ChO-?9uT+q|lDSBAclt1kB9Iu-oh3^+)qE%T!#tj;iQ_8k(Rb%9DXYvo44QO*kTNTW88~4lIg{%*G3&%nG+^u4XG~D_klmvn-9CW0NL>&P2G_vh_*Rni!F_jF9^l`j$(W{PbyY*>+bvDC8P5ILg`!-|e+d_?&GTl0|O``5+xS#Ok5m6e?|`q6N+@VR<XihxKP~8J8BmBqc#gjFNmrveC00crNOnoEK3Y0;yV&kHP4De@cwcYDGUXlR>Sr+<cJUn0xK>iYeh4ASiDc<&&DYiWp|B8d%Y~RxPkWZ4@b5kPImRgoc>vA?JaD$Ff7h4<42^&15{Cci#>B#jR6hyHwr#O_B(hG)Zc!NJ8*}q>ZRFR;P+s4n1aWbsTQFW||yTbIzBUClEs)fS8PIF4@}Ja^sB{4!0JKsG^FZt~=~^N9Kp=_@g=dI2aCR<x{+T$-^@}l+K_GH6>!&FeEv?)5L%E8pT(Eqr3?NzJ?J5`n&JMKsT&!;)Z&BR}f)6Oh+U(dz7QdBvskFRb_^JT+7N$`yXJ+1%_@iyoU!Tn7VwmIeS+G!8zh!X8}dE+?!0EPp&EVbK#El6hxMV<uD*+(A*c;8`@}wh39K60xt~Z$3<F4S(CG}Mig&LyacKtiGfJlmSka8Ej*oz>!SW4LABz@gSn{84z1TW^e6~@$*d%#=7aAqTOLUpqMBMgVKl}?hj9s*)DLVIW*X665727LDL;v)-ke46Pm;K(0r0!9Lm95pz?wyA8A!8EJZg5^eLt6GlSS6LNFAt*G@FMqE{e(?3{Z)DUBN_AE=HNOWj)|zp~?aGVO&s&^z}7<m|d?B)8DlH8B!gng&6}8@C|%n;0q&(GuP+^lWy-L_*XbJfT>h>I6QJdD6Trw2vEYr5@sHYGcAvt1D&D<+%Ei%A3uVn-y9Qu*B8*m*OXSw{}tOH70$2jdJ`7%;JIY(^l31^HK9ydld1QI-7QLpq`dO9IVcHI<eJxZul6F0DyuW0oryB4yiQq5sdM&9c*@#LetXKmomNegU<wLJ6~OfH;)H;7Z$RmQtra;qw+9i7L<DW=YT=ujWJ!VpjOqF$Cc9Cg!q&Z7)H3+D)-!ia+S5?vLsfSly)k4LW_L)C&5<DLM!8OO|K1;&^YM5%tL{2!xw>5lIWS11{jQXXdzKl?YoxBzBzxg?*TPt5-PIGFtsr(IyEt!F<BCGlr5z(zu2u*;ZH>KfwkByoG+T+v8cT2S#DmHi{;84{`T~K6i&xO85=A+BS~yWOSp3{(lO5Ptx6MYh+M+fC$~`-3(4)#~xdGtMOv<}Np(C8uus7P*?+u4X`16Qe-6(#*0~~-tJIcqrGVXA7*O=&3t}yq>Yg49q5Vg^%^eG~g)|$8``gdTH9gsVu4@#Z3X@A=P+x=iRnD=Xi!}jah_t5ef9A1RP?{Wb&f{Rv*ynqspL>ZQXUD@Zp0))k`d9)!*Xs>pZ2x6)<$YZmKdbHh+l#o(7Cf)fhrbT^%4{;NZn5c=G46LM9Zv;Csc>mc%V#mj4w90a`Qz@{L^$eZ!mExDT&7<v_OFO8Ww5rWZH};mnm%yGE?20FFgFEwPFjb2fG439wIfP?HD=*lp8q24ug23S|7q)AV5LzNjDp%sc5vhtv=@}&|2b}V^PlNnMW_8LO@Jd#D-QI1Vcr8r=mIaR7*mD{a<#^!E)6?L%$BuxXS2KaRY*j$0_ebJzZ0$t|5QN|~elfR?y8M@k__iC>Q-+1*;~vO6`(1}!;=Ceu9eWE_dI`$<Y>Opcc#JFWV$r=?G48tmFz?>wF_G-l)QuB(Dnf}bZCWpL>_s*oY2o=h!wT(X?W7g$6Uu}L84|}8Biz(37MC#LVFf)K6DweBd*sluxlDq<Gz&_2Xc`87ZxC;#$x0vl{fXJX8SF2mr5|T4nf^RAX86=hN+0$YgaBEOK?jSe5>+n3SAwdjg)y-t_QMXA(_8qD<sCtbkYYB>)^c}DkinxdwmvPaBfUM<D@&v7_CDTEsL4vSUK?+yB15pNjXCt#R8l14&Zw%-9LaqVe3-Jg@jQ$=)7F1;9b3Wjh*f{BgM6}OYKS1kh!p1Pc$h@aL^Z<O5G4#zqSo9;9Aog|zB|1+-rdrx%lTV*v6CL6JvV`|qus8vpi$Ihm}>(zO$1ZT7YkYt2zc%?Gb{SO&Ok5|-=W4J9a<aLBej&))BMi(^W|l$aNTv>`)GdZ4(8ZC<IzoNOlPm)k)y-;87*EP#x@a6PPlF}kOJ|`T2|!)H6$?#W7yVq99y;!YhD^erkG7qZ^7qXDVCW+N8)%U&I)(0iurvAqxUj)PTKaN!fM#EOUrh4B4}X1NCBi_USe-CsZjJ8dZTKqXG7-WDel_2?cdxF`zKhDOqF>%LL;g!{aLbz&I3q|_A;$(dgSHzSKs}qeCN03OcGy;qXqRu<cr<jUftalPK7e<V0P#A8Vm{^JKs11YZcH*!lvhf0S@!4v`3_p2>vV_za1GU6S01HBnacHAj)sa6WmVw@2CA)-MxdEZ(hBF@T+iMrLA<<S;27k-5+a>ccPDoJ_U*Z@}M1*^okXtI~*Pw-7<xa9ob&VQUzFLr$W_PannY#K7P$UNMiCx9z3)y;sK`g++p6yQXFtX36EAldvZj<@UPgc3py|ky5bi1UD5G!ducFb2z{mcD}YN51nX>b#|kuRorQ77w-frF;rF!JqHtBBe>dr3I<$FLagso`)R7kOG)`(kvx>9H630S=-xF8W486Y}4i7_vrA~(C7*1+Iv+x`YZs*f>jsz&BQq5OyJRJ6WRU68R%ASnY32YUDCWZ$XL~%!wNdt(vw00S*{+BwzEcix+57JRbkj42gQ7%3<2=_aYIqjP_-Osb~bj)1AV?$f#<FE+H*zRciVNOa&?uJi_L2fNJ$$lI>TT$$t%<nqU>eIKHWY~E1GW%h+O7M8*!6Tj>m5uqqaIm$UddCkm{uSFiYBTW-t!N3NBKDca#;6>I#T0eckOe71mSFZTv2RusPa%_^*NMy}MfWm&RE7IlKFOPM?JO6x1Y9rxUU1w3thN>hAIE_lh(=?y65}bY5z{1wXv0wMG7pnpEawIKPT}$ZepkNH6JFLj$ViByZ}60|?Jt)KUZ|z<e1*#R=Xs?pX$LD@*!D@?{XL#J%DS`OV8GVS&fgR#3gi3ojRo}jaBhy|GKDx{`_<;*I5CP)MED(R*U7IeH#++Hc}Disl8V6_7j_I0<d&rM6`mgMxuh*7jy%<LYr|OJt~+V}Y>?;;ZNuhkXqL$<&L=zVyn-Hmn=U6Sn(FvNc_QQ5j-&$){<kimXh&VblPQ*o_l#ee`6Q~^+t>PJLD~2*w3oK!;yJ~jAT~Y=te3a!KcVYB*>BmC>%BO9x#o;2lzUaSab$@N@FL_JShf?g<~M)-{!gtu4)R1x1;kgbI1d+1-f^mg%ZS}IzsY%D-`5IuX1p6bP{Vid&y|ITX(Y~#YRc~~E0z5uVtb3jj^%d3$X-0{a0^L(=kI~!M$Hwsg8<{qPy)|jN3tS*@4-|`9#Sdkci4Ef!lf3Rc%mZHiIup6Ii$mNI*oL1n}eIj_P8tU9p~nv60HqiJgHE?2@629-wrEwzy)LpH5I0(Im6gh9Oj}LgWku_X79G&`-n$iUtg9-Te2m~#-IYYb@9r(;a3o&5Omsz;#)314ehZ{aW+zj7dmkkX<_gv+Qwhn>=*7h_Rr+e$y6UU=K;)fEhiU^n+&@nvCn4G9rdp-)mgfUp)E>p%Y0L#4KmV}ga2=os<2V8w!NX_u!o!3QGmP?*GNZY$cfGMZ5H}qqUiwhHoAZyf!KsvvHb%DK^Y3OZ>2k;A)OIn-;tHO{4wt@VFiB)X6XKb)k<@3_pS7+1WZsT%#)+?bLKhI0kpHNk~B_nVFee8f&<_S^;*{hLr30E>Vvvs>IGF9SXHa7j>t*sE^<ZpJkj*5BJnflmumTu2YCB73jy5_aGdxz9wokjJ=*$U^?TsoQau(tcJ<jgjF?O4I`-D5BS2{g(42Eowb~u;$59Fn?TW`IXGZ50tmkkOH!2(l9Ns<fzq9d(ExkpILnfmYiX|AKEHZ+4f`+W?tVmSxk`q<GGvYXbM|k#JdWC{Ik35}ASPsk}mOF7~xlBov2N7ogu~$aILIO*Mud{;l8oqPj$s0C~!)+=Ku2G3gy}qI4E-|@ziea9UN>=KyIi8{@bJD~iKI;6NER>R=1VzQ*Spht=0C|OU=}0Nl@fH;GIttrQxKfj)55nWbU9QjIjV`pw`Avr^kQrlHeH0uRl7mzwbDW(O)KfXnp$D4my<p-h1}M*h9nb@JR7~r!xkaxG)!CrxoSp(4>03kclAxI7@ZW*qQ4$pOa8nX9g%toc`O&?;OKfDBBiD12J?aYF8L`D!cxck_;GtSYUEPqB3{lJwoMpRz3HN73{v6Wfkaxuyog#(sShQ7k3*DtbZ!;&5r8|dkuQ&LYV6R+H=Fy2%tqj(#I7-xzyy%`xhR3sF`g$31h!U%Glx0UAexonfXIAU=&~B2?O2-I!VBj%=5{ZBsl`G9Kr}KIc%CZFa<UpVNj#v$RiM%|=M<Op_7gFR8z1lzXDi==I(p*m!stVhz!XAw+5fFz7=?u|S2RvC`!P)rZ0l1++J-D-qUZ~}Ja5vwifH#m+^!aNc|4NbbE(G3qXGgmvJ3pOmFZnvKDA_za-_B0A)riQgCqoe<9+{wc#Uvf%4-YwAL?y5fZu+D7VE);hjE95X=N$Gl!B*adtjA24PUqJt*9}oy1+X=kRtGO8VADy&Elrplpu(KUAcsj??E)T}6azHHJ&3jJGX{4PFPMnPI3itL6l^VV#U&0RGE(~>G(%SXfID%+5~xWP@I+ZUDs22|1nSX~QH{O$QF3k`P&bue8F|XR-+GLzsA`b_Ie63P5M4`TXC|L%P^E^(PHY!Faf%LL6#ps-okX7BW`VulMAWGqzA97MG$urMAIXG{60J?6LK^F-;-&#1c@89TfPWwZsTQk1P#Ooy3BsC!l!7HI5E5&38fB>BJy;r|-(9x#wTD6=<<Z%6g%;T*QT<z}RWL;{s^$;I4?yga!c?t;cuvQk^43>ykjGLoT!PJMyp@3y(qZ-5Ca;6oq%k_;pqW-rCS-xTubb2|Z>eGaDw#Nl&us9|el2_?&t<xk<u74LaADxbA^Yw!U~kzEmy11U@KyqGHx_P+UfEwVL9}K=^Jm`@w}pedh8H=<pv;0OQ$)pZho|G(3pSaCiCMnVUFNrCY9+4S!oA?{2mk07kLo1=y_%tYz%c0MVfQx$QC`af(m;|IV!cfWDemxUwvh2Jcw?tH>~b=dEVDl_2i1&Y7g+AZa!T3oFqw|;#&nCWK<+rm%Gf)WHAL>G<gP%v53q?^+Pdg<=iTA>!&Uhuf$Tber{KlA&+_`!U-7zAy08?lGR20ZD@|P{$^I@cO*Ln<A&53>j906sx>~u@C8w?>E+WKBopYOq9v+f-*uz8V{;BKBhX--@Al;^E;+4{-*$la}YBQ=RXp0v0X>v|5hi!S!p^4syyS~OdNs$v=UbLbpXlh>|sSetMHWQb@GUnkyGj#Upj}<$+5WdExxJ`8LcI&3#?TV#%1Z#?%P9)QB+TucMx|ftLb3`r$T-~LdiHYk?R4y4&#ye=~LvahOb{{u9fM!bW;!c5c<ki{ioAh398*mT!g4@q>=NH~CD(eH3F4%VAgMdPe4$8NUqZr8UOgf`Igb(p_&Df`#VE6O`(Y9AiY7x5ztn~A*@HNAe?Qm#n!kac0MexxBf*up|lz_OBTvXA?+$@`+qSQeU(m1yy^mvv#9hSec*A4xkeE7Y0Vgt5D_KGBN^Nj6?5HCLQR%s@PAk%??%Moiw#Vp|A85E-cTY%TZUgH(w?QE^G(ji6V^k_#Wc2iz~N|`C7DzE*Mq<q`0qNEbQ%0dy@Gh(}=*?>{`4jZ`Qh;LA`WnjI~MecYC6tmcT{`o+i8vrJ7Y_~iHl382gn36M|_1J&0^vlvJq!Rc$LoDo+=Xa?jB41odx3X*}4!B$o60(TMDM-Ycxoo(}XBr_Ub9Ku@xx^x_iEB#f%}Nzgi`bYfDlTkFOoR%S!w~v*YXwhu=2_!V&3KKLnhzeVSJp(A$<n1w@*G5wAL#NIyoaj1M%p7S_5fGc_7P9;mz#x?Br<trN*FH|m<v=<4{}3GnQEJPRb69MSj5KEI)v8qWHh=ZE_KdYoC+fkg|4#KE$fzEH*aXl)MeC5m@$jnvc<L3IMV!z7u`n<8jj^~)j;Ou6a4e{)M5%*$?9t2lDQO>{MZmh#3-hf!8?nceJV0EQ%XU;*I!HHL+{0<;Dwa;HZPaek@Gb4QZD{Og)YlDkoSeBEU3H9^$+AT`ammlP^yq$9VjC!6&H1b)cReHnQw7Spbv3eNIz8foa;s9vxHmu8;TV5i8qO=f$yPiFHdw(A5|$3tOoA?C>XelttxwyCzM>xt-T=CEx(wX`lC{4c^7ulWTi}A|35HE%Ud+G;aR%;+4ka)rAK5k5$91CdZXE(xV`X55Bi5>CcqCvGaxVX7WRWl0!$rDO$oK&^$CIx4{auv712OrQf2^#64z46cO-{!<$>N^CDcKC;7{en$)0Ju3P4jlp^iddc4E5zwke)>GM+YS6eF)teFoIm(&-jY@KX9riAI|`NlPeu<`t<sa<$mtg<8PW{_8ALRB)dsIX$AH7ykz$m)%7', 'ce_install_config': 'z:c-rkf?{nj}a^Lk=Anb>bd9r#po#}M^s!shbPU6;QU(de0zHvM>EkQP8iqw$Q`82Nn_wFx%0Dnlni?7L>>4%&}V6j*%7K_F10ttfPG}-7<&sCaNb&_SeRI?&qq<4pEktKIyrSp$twJM8W^{hU~idmA`&#_upx*V&yUL@<Ro{WA-GhL~q)avs5?WqcHZt7y0W$EqBO*BzQYMEA5n%}7fz^U1NlHUP%Uexzci1k#S>5n=aC974IA~N-$H>$|9je5M-xvKAznnAv;;BQ?6!D$85Lk-|eU<}2bDvL+#{lm=-lQ_D$c?Z8O-8VO<%_olv2)wx|^(sqd8tN8B3E#++ay_flBCjUPVvaRwH7fN2(9YGOES3srDK|{|t%hcrX{;X7)kM8HJvkuaVH8AV!jQ<L^ezYJ`RFmN@1guLDRbn*C<uZPVUFX)x?Yz$j#au`6=kiG9JrMbIU_0hwJLJ+yRfCzreYj(;K(dXstR~1b+%{>wCHTkfUBgwhnX@!@8EM(mz%>8kFs3nb-L6O5tF!B5fuhJ9I3zjE&k8rzl}%g&C%u2>G_ZN>+~c(KRcz03;aHR`|kYg`0O%1J9>MJB|n{CT*gPICr1~}=gIf@^X>8bACKeH6DW|@7sqejA74r*CrrmVkpbUPi%y*O7{}z2I7?>tI-aK>5F+LBfh>`qnZ8SAo7k(CvMv<RP#c6RkP7Hie@d$w<`GKV+GwOd&Gf2PCq&J0Sr+A?QvaazCp}x&Mwn2Dq1l~2c&%=Wq6YCxR!T2#K~5NArsJVGKy>wHr4L24{wQ+-B=<~5m)hTTdT2$cH-wjFC;U0d)|!4sunJ&R9tl;Vzi2VSnpdo==BPksMn{;LyamX*c+mL-mo=(NSk`Ht)^QwGI$MktHaP@PQlxc~X7mxMgMU+JMXsT1g@6-;Q&R%RqV-CbVKlMG7Qqu%ZPgQF*#^<*-|bSD;l0;Yk$u#2K>86!R~@Q(I;*d!_u>|{;WaR(SeG-u4*r1(QBhEn0T;368Ym(q63QkJFOpeZl$$9+L_FZSh^zbJk;Y5o>hy_&Bn>%LSI`e>U)15CFhz0^f<Pv~ZJp0U{C>iJ0w@g*5qtu_##BUugTffKBhCT!J>fB53Fvjiz&u=lCKwsK1tOR&{sW^?r3QtZt0(NVf+qN9tOCQBfH}jxnZjs0LN3q}5V^&b5b94LHnX%oBxS4qho&1ifPZM;P0J#0Pl69d+{D(vo^+uMMwCC4O(Q=-^*guMh+A+k?FI$xX=O_CCJ>W5U5CM&pN`Hi;^VU)PtK0xH|J+RoctL7bpG}@03HO<1PDx5A@T`O8yqxqE(Jw3!SPRkk|dvhOv<WNgq#XZ^C*hcKdOKkH$i&>mXV-qv_RMeLY~VG@3CFVnCmVBT^a?5uui~IDXIgV-=(>BkdxW)lBfxx(*Y}}m+Rnw5C#sXaCvZF%}Sv~awsd4`rw}|VrfOYPd*dCv8varOh=BG(F&l-$Pz}M+!2_SV72ApyqK+*I<Hy6$E2XsPo(@n>_D7`GzB8)(Ob~y3Dzm94%7qOC2A1U(Il<)vI>dRJXxY}gVN+~x05Gmv<+~GT%vSVp$0EQs1T9v4j!o>ghbV3y#kG^Lpw%+!rmgpfjBMn6&54e%pAiitYS`;I+@2P4k1pyGwFR?k!@8BZorm20%}@Sgy(is>nh|`4|T9sld`VR_6%=>Uq0!@FQ0C2;lD+|b4ktN->ZK*1dYs=psMw!nu{lMjoVEatn0<WzrbFj#J>5Er&#elRnzXNl1gc^cL;9^Y<0KU;Eh!!Cucu{-SItW6Py?zeS3&oEr<eJ+6ZrH$%<qSX4BLRd4dI1h$J@Dm^wU<d_|Igr>H(1`C#fC0r|3CtW+>QmJ2wN)b|^+P>rzw=3*wh1N28WhmkF#m?yKOf+Gs-)+`4Ml;VE&8dW$T*7$d$EBphxVe72x%Mzv3Z}tk|772(o{>Tezwpe)We!yxw5TuWXF{?hd$3VJ-C3`ZNTsMl1DqtCuwHXU7bSywZWR$S8!6r3^$-!mp07uf}y`DY9m7W1sT-IWCwN{sK5K!RJ6R@)ttyr<BDJZ83FfEgy8Kecr+FaL<Mfm{Sj&Ilb9Olsl%yhDVi2>kADHKnDZLg!NgV)!Dr!lH0l}^gpeTZ!$B%oV`+G($RaWhxESlt=E6dG)v5KNxKmJzSK-JruNcV{4jDb44^0u)9Xb+6XM+Q_vFL<4^IB6$)k4M)<UA<gSOBp^py>sG3vtq}NID6%ApV890d0G5szC65Uh?jVdsKCc2e+RurW*Xmzo)#8tTe)a0*$+#~HAmeVGlyfFx>Gc1q-GBV*rDzbW>Lt+mg5yp-=_Od#sEV*9>!PlPmYGJ?^MWik!bd$5Q#}pr3O(8upJ5QQMHNN6M~{8a?u&G$gT2E>@yA6!;RaPhE;q`RQyG2LNu$*PcH?fM=}c)BEhwqb0YT$VhJ`x=e%hVkMJ5=HN6_1N@Vs(eBy=*uT4#41t5!h|QP+*s82$qnjJHLMMc<fKQKt=!Y@I*k#UpO_SJZ{u7t@V85DU8ViezB5;2?Z2GtInbQ~zkk{05Y?NudQ4qgCWs!(;W`Slkt|m-o0RS|&5w7-mC5fa^nR!O@~iEAGcV)Zo!V3{SEx7_8bXvowDQzf8c4i6^$|`NdbUP0jHKq@#7BfUen)fhv1QqI163H)xd*YXt0@se1h-R0+C>&u&Oa`w)m#1=vc5yC-V!j7O(0=X~c_V~(wc4ud+)$<*i=gKXSHO=EOExz18jm%d4e3X^|cp|5B%%hDL#{VWeg7LChl5s1rQ0h|pBC^E%p+hR%PMdZ?ouCS?eL=)5;Ny$rAS;x(eK8=!iUYBeV;_=F{4u#<zPO-Js3YGBgXYl}tL|20Si{<_CyVE21{Neri+xUl*)8jtVRhjq?2t|NfWN@g0547#Gg@xbmoNo^FVCiYFB|h@#Wh6~B$+*I31XAp1P6|I&d)VD!@t-+trJfk!)^r5>Sn;Umof)9@Kw^cvj_}cFyXIg>V2*}lrxAK{+IsTuQ8l{S3&$jf{Kl<;$Nf;}aI%M?O^r9AQL0XtR&&|PP*m=?$7?a>{{G|Q{LCqhzP{(cjQ9n72mi0#|3KQ^C?R&j{@<zi-TnSu=y~WKRCZSdQ_rB{zg#(c%rP4J^b1vU&|!5~M=z7|L6>ocSr=80KYyPx{)}~076q<GFD5Wj%h?J&xLCI%K7fAV0{{(3LBJ1R^D_eiEMKi}VLQ1Gh!yA}#2MsK9zG#JQpKyHN<W1WO(w9h0;Nzsg9rn9Kw?Ien4(^CBrZO=OY8U}Xw=&@OY03&7J$mn)^nIlmp+TGMI^iJo<Sl59!Ml!;weZdSNLSgCONRDNsHaPT6gE_-KE;ykkb_!Q-o*U*$||h{iefP5uZo}mk%izynqOv(=p6~n$}M;;6o;EeNt}-!}Tn`B{~8tk^INpL}q#cqOn{79eG_%o)B=$vrM4w1PfDJ)7xE^I{z4x&g*r84#Z*|7ii;nmkk|N5i~Q-3i*uD+2NQ@%u9~7xPevyzj}3T12$$0K#Ux}VK+D`+@OO}oCKyz-YV<T1$2<~!&@KjDk&@8A|&zvO(SFNQI)$rJ==VM&iItiBlUa-jCYu>14%bHppeBMmB=*zsLT5IB9D#sVG@n<`@QIERI<|xshFTHli34Q3=m#@bOo6LNlb1Zv<U+k?JKRIICPePqg$K2AJ5qTErV{G{M{jWF59+G)?M#i58lho$X=E3p!MoN&(pg4-Gqj7FS{Z$D^{C>q)N$B=*AksbRX95Nr|W8PR4_$)Dgzj!A7gkbyW|k--OI$;vAcxK@(aBH4lfRGDN&%i)qYhJ&h9_fL*DT%@<>vtt>2?H)R~ZrX|5nz@R`AnAQpg9uUflB{UJ%DryfvLMmW7$0kI~C##r)NH*dN&4$KBTeBDcz&gw^j!pE>N*o#hF*YOV?_zWyJj8=hNH2zMz?#0TmBF$k0c$lBSm8D41k~2)1Qh)(SQub#di@1ljxzatbOUy*kGN5hzHIP-_R5zH$2lS`O?Md-G$|ww^At73?HUCH1>&{@L+~Dd!H_E`j8`dDRQJiEj;n_>%c@xFf~^y4a&$yrmwrgifkH7JPBX$2OtG%fvI}?FZ+*EmU4zWeeEaLk<xl4yE;;LM<SbP;%;$K=$k24W8^-LlJC})iVYw*yK9l*G8k7`hFTv4hp9$?JYcv*e$(f^)jYip*$~(P^vZQoL^&S6l^{Pp1q>5)HHwviaE5_zpLQk^fh-T7BZViG!z9c>0Tnxah3w4^HLzj=>l&1Jtf;v<>DYFzR0At13x@f>pRZ&fBnxvO8NhFZQkiwx1S=7yg`L-w*vic8Yjge{FlLWgR%+2+X1cD*xM?r~^Yc~O=mE_?C)V>=luo3UzlM;+XLcH{3^bjBjt!Z(gwNk~|KesMRK94dpte=Z~Z;`0TmOE4$xp{^zCf>H>yM2DOZ8>mEQ^ozjc338ckX?C=+=zQ&Wz!Gc>47*h_vL_sxrSDAMmGC3kz`NCZnRcV@d=nej7zK8%CT1Ro5eB3L^HgXeCUIj-Pa^OOEG_rI3beOc{@qi`e|)W0f#0?v-y55&j%H`u3RID*5%lQWH`YKgBM(ecv10$gPGJ)NC)-^^dJR=D9bzCkqI0*5hDU_{1@KviZZ=Ra~_@_j5ZWb`A-vSnc5t1Z_J%RGiq6B)BYtCjh;i36aE=YACC4C`1R-`o(*PBN0yVVnBCW+SZ7Y!yil}P&ie=Tu16A`@sKQjtzmRSCT;u2>!#hyPJ^NUE`~WxTgMrm0zEGpufpb7-HODSP@L?kamN;P9qvP^eSY_D0K-;{*#X{ns_e_#q9i11k-I1C;anX8_ne`&?-22sy+jtjOEc@}PCAiQ>t0S#U#Xv1WKl=^(t;e8f2Gu*-c$T=np{8sD4&bH!cyjC(z&es%yhbjReTJ_HDT@$xzf`!5VIVyjD8KS66<y#@pOF<>~s*8G++br?-6IAVd27WOAZ@m)^<1MFl()9%72VPs${RK`cx8G{CKNv6XVICS|u<mt}#D0=K(NqOh2wk2-fqPVzmL8%8jSiwh;3J%<Q_LTXKMyJUPnt#nyK}OT`wLT6~=wTg+1fH+9V69=DClWiwM2bL+lXBfnk8PFsdMmt#~la3FUw{Gxuf_qkq}!LIB9-*<mRj(T%kE7lg><Lc<?&U4T-ZUy5EiC7P2E!;c(9?$Q^ct&VS95KMP((c*w6j`<3;~DxKBA^ZWnZBeiZ1<U6nPuOZDr6(4db?s0_?{PMaLqaQ%6E6jrGp<o9KHXZoCLwEpkGoO_t2m_sO>lEcMq8z*V;2rd@C{t#_kz;+n!^y)a97i5IDFd=n&uA)0U5O%@P?HFZPT6efP4*V0W}bHJ+=e>DmTY+kNd^&0etD*IVqkGM7<=I67+w5?E<z(18ZuxGEI+EghO01HPxxV}-aIkt0|;aq3KF0`h`OQ2p5}Gy8_q+^u>3h}<@vLAh=N1LxQuwv4XFIxFSk;xvA9{Qi>DS8#P$&=%zT<Nx|_d~taZzd4Hk^5N|JJ>X~O-yg@v|9$!X2peD*7dzoU{2ZShU7q}W9ABO?Wbm5rcH%|#H4d!1Y10UGvYgu6#LW)=t^_l?$&ewA&gI54AMe#YK)@F*!epWA%|WT>>lwcBA(KWsIh;e-K!cuewyF*2q<XH)@`ZMJQaR=f-%0pnZL-4Qgp0uV5p9C`^r^Z0I<)miTMpsbeAzKQ0x*S<v1`TB;$EyYX$V2&P(Z$gh6-s_>Sgg!^VQSvTWR-gw3WwAz-0Y18B5Egp5b#T>}RW*Q3T{JHAIc&!nzy`$#pWcA&iatxo^Rdd(MVOXw&LjV+8h1TLE`iPVA=Zg2K+u^dhrc+})E%Lff6{^Jl-zsN`JqWQXRsi=HcLUovi7x$^=aQ;1=X{Zuh>%Rc{wfW8=q9N?{0K5e`B?PEF8&s6^Q=GOXYvF4Ek^gylgQ3QG*0l9@KO7Kmf^r8h?1oU1-K>p^CYND;L&8=5`H}du?44w9fm-Uo5<p;!LXr=6tnX938*PW%oR2VPrV1K`p@UsuNvz&dRIYAZm9u@DI8wSEjrXSl;AMh%vs$eUZoQq`^gZ;0|B<p#T0Ayw8K>~Zbv<a22IbpytwB*wA01CYRY3-Z+J-Cs`UVL3QkfH4=P=8X$pvkXAnunClH(xJTmE+p)xzL7<uA4-MRx@*&L`I626^uylK0p)v!90QXi!-om|CM55s7NSg_NG{3CLrgd;6{Xs3ZLLgF$R`no??X$R&033A4q5RvzZld{Wh;!HJg=}n*Ak7=}*qB;616!6zy%LEx$n4vi19ra|0*9_5MJoHodx=c|Cju(v3<vo&$?3*N-$MFrHr|6}5YDgT2a0*8e~RrLP9Rl+Yfh!T^&BaM7340W5|k21x~K*SiwU0}>Y6dqv`)O7G}CoE%AsHsBuSsV*Pzl^6b~rkrO?Z#l)q!_=I%1$$ucJ-l{Fw4v>MPA}d~TS~@Z=l+PGS?<zhyk1qhtod#omW|mTZ#t7K0mD7RKIcsh{4)^|47qkpa~L_LT!wXkaFuK@`e52py0H5o2eFSr+cLN92>~S{IB3AgB^sM491X^~I?;@)Yq_P_BkY}YE2D9~;5mV>lySD}8fz<s@|k&sFPTr+rLHfZuzQc%eUHbcnluh#_~JQh%dSk0vqgv$H~R!{zmzQ|Z&}!<EF$~F1y%E_7W@zz5I2#Hj_VGg65(M{R7Q>o5tX1a0*fHM%O#B+Sb?awl<goiZ3CNtL!Fq29dJW`8uR`{@eWLN#m9LFwapj9FIQ*TF4(UyR6Ug=9g}`Vo#BzYA=gXRf(6UN=FV~VX3a$3#-eH(y9tj&ZSO&8(>01kaP>q(-=al8#M+eqXL6!pgiR`E^lbMDN<xGMx3FP6u<b`x&YBZUY$q^tV2-_@jW_0iFLJs?+;jBXxT7iID$}OIVFf2g=65<|>i?u(j~z%NlIUHLrg3N3f8opkc}M=MfGtN`36x0Hbzq`a^B!&z$JtFHSb0TF`Ei(6t<D*GN^7lQ>yRYwV;6H8Hat)SA<#Eg9=rE6ckE1h<FS2M-SyJla1vheDDN$VX1f_o{D?4bBXo}CyV5;8SesukoRbjoQ<mnuGUBKu9$2nMaD1UVV|e7mzvj&mKFpF$hT(NIRIq_>ib*!0G{iayz*Zv#I+G7V<vKT1!69#%;7VwxE5n|{MmxV)i!qedMrH(Gqg;aBf-^}k$4=CH8VNs934??KADQlO2xH@2`spN*20k4o{n4Zci9@&5rkN9}#SH@YpytA`?F|jL`{Gfq4G#JxMos47c+^c0oc7a9vm)+j;~eYBR}Sa~mzPv5-W=zMWsl3|VM|K$fE^Tlqil?Fl9>&yI8M%P<12nl@>=3P#(9L>{nfWn_3ia`${%D>!KVuOo2@Y@h$OIu{fJHG_2oKHoGzsJP(8^n>w#)Kw2`AeUUg^8Cgpb7)Ta@~YX9^MaC4XjU`vYc?lB#pi=mGJX{4LcB)7P`@6;0R4bq-ed)GGRE<3qPz3D!q?lk$c^VyTb4T9n!*uy8V%9%xc&9$?<S(C}CmM0Mia4M;ELLe%tX;&FPV`fJtAle|dZ#B5McTG$W4tdwX#W1YS{gwILlxpUU3C+1470%0P4Iba5B}PWQ)%-p!12}VN_l!LgxlHfSfIE<V$N`R}N><%QS5rJYwfpA>{#eOH`yILsb?lz)l|!N6^~eZhhmSTPN%HKPeWZ)dV&hxW-l)DCs|}_=^BZn<|HA-^u^3uULZgOmev<*vej=I^tn7yi<32Mx_8y%T(*Ta=c}{!PRaj(TJi$Sqy>{k{(s+qJd>J>JqjMFDaYo^D!WKf<I31zV7G5`RaBxS>oX9Fuo<tm)H}zFrP_OQB_SL9ESO@E30PPdB+9JcBpyk%N`mo^~xt%o4%gq58Gb%(cuR1t@Hb@`d+lpEQnn&#K*L9lhq!-!rIUXWLIl)frQtM{6nj2Rx=Rfb9E(1O!HnF=)d;{Lo^mCnQ5HoV|+lT$}rGXeX8FV$Mp10x=jSD5_bN3Z>x~%2`wjZ={E0F<FPt2-4d6{0+GW{XbuZaGr^EQHTxLg|kHjDWczsU?3<5JIbx~jvL^^Y5@xS#LgaIbVSyI17cC~d$x&GFVKN_QgfyaNKjhp&$F|9T-sb2iN~37m>Yx-s8*h{i_u--QqT#onU<Xwe6#O$IQyN~fcTxHUf@(BItCNL?+(2<WMNL13TFXMMCC{V%Hu8g2'}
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

