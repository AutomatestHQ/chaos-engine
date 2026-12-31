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
_INSTALL_CATALOG_EMBED = {'ce_user_paths': 'z:c-rM$ZFAek5&n)}aluSxK$WBtXWD6%FddG>*h*AUL()!MSp^~RC?W;{4gl&UuKU}&yLSiN;f0`V+0&$7L=xEB-P_xJ_64wQ+a5=pB|MG8Tb{6GoUr4S7pJ4>CV(4$94&*JE?an+*JWwuWxUJ0Xu*8XUvahw67FYl67aNdodwbMo^Gx^e>|0IanS?YMhoCRpa18uFD}pL%$d&@JmeX7Z?;~tfGb{@aBuOz@Na5mD=%YN!g;69PU_`vQ_eE@+=N~Rs;>=&*f3)JK1j15y0MTCLw-n|@Y^8Xri?W1rP)IW7rku7f|R}Gn~Vh!vh?}4EQ+%gtj9a+_?9o&iYL5p*|u#hlX%Tsce%~B33pu<tT%Czfp)OQ%YrycEqQ6>rK>QwRzKtXM#9y%^dS`tQ4gS1+%Dj!wctzU-UZPjzDu1B>wV9z<2XFBU_Ho=fMGxK)|?Fn%#Jc!&@a3Mmei4htbT4WTq8*3I)1+a13R}~xaCJ+@`N~`9t8*d<$zRFwl5akdP!Qk1gDb-KAld7n6KhBcj1hj13b(m@UtV*jSbijUYK%S6qxu$oMyD953Y0kVmO|<qx0vd=Og#!bTn~ajQ=qLuL;0+!7ozgG58DSP2d}NS(bQy#(W-zeLOA($Co6*0?dR4<I!!9#8Ll-XO3OZ+wOuAojxkMaXJ<YmN^g5PuW5lOx*&)EP2ofa6f(A1@hqcK04TB8)d<okCG%#kQ7);d%zEtctOhH3r6Ex{($c2*h(W*?_x6k;q+`|cZeKJT-_6_E2&RXfR@&jwTJ6SvPgp4Is>8blga6;icLh^)GxRg&R$gLK?flO_O=lxZCJ`#+V6<q{X4w<-ljz&7&5-zEQ64nwsq8Hl#Jie!8#pw$ZQ{>tj7t<dUyoF#{~qDBbGewCAh2tE`=oz74JJ9pZ{?BT=`$Z2`f^<7GUpf!|ZV$r}6t>p9^$|K+<b3trI-FxHuWkhLv+k;y43x#Ti$3kSVd@5SvBtl4*yV4T7?b-zTxR29UH11&Lef0BoV8!X<4xCTE!;?3(rWi<_D){c`ermkCQd10J+7<W;jTCEeP+6?7v^ij7W$H+Q%Yfy~M2<VpNTG5h4sb2dI6o_z`rI*WZTd?Noj3$7C{d9bC7Fz_iGv*~t&DDpVJ!ks>aSB11e{F<)3gzw{CRP8kS7v0_AVAI)fHhMA-%eno*U5pM0E&IuwO_$K@cEa9I>vvLUtKU&+-JBea!oMar4v$|vo!{l${tx_)Ec+pTcZ>_uN9Id1>{FymsdcMch5W|zAKZr8>yed!#;`UE*Rv~w@J_z<@Y~9mqO74_i0`5>_7-kqgbkA{SW?%56n)X4QU{&N<{7Ua>Z}hH*K|JbQ)U0N@OEsD7c7g}W}D@rQyIBo(UO0ud;XVi-ssE~%b9A$u@8oZIt-~tXLl<eu^_{%7~*k+?KqH9+ntKF6z|Y-FCipBp@D%fV5eL)yA-U{=R+_3K?w1`5b0vmu9`tOxe>a}AW&GNW0`zl9eGhB*CTSIuJm8=tBT-o;(`G1SskC6yNF{WyU*u2Um#q>0OD{I0=$Ezex3s*u)J|pShd1|3ah@5p`C6{oZr%0La{3Eo5$0<Wv<GqT$zrh)6?;}dwK%i^2+^b^m+<s>j<|r>zka??#kQalhH5k?8Rg>Jkc(XFGlBht7gUUe0KVLGJJJ9dyVbLtI=dSoRyfK4PVx-J$^Zvjwemao=?U<nTy0YMUL%UaBnx|X$pmh8!Q~~U8qBXjHWm2-|QUYazG#C4{%ku!$hoSY5|i>SO6|6ojuJC0V^Z8k>3Sz497jf8!~>65d%zf!PwiEvo(@w$A&*GeZWz3R!F|@Y(pDuND1)MQWjdY)ftn~bbR(|geN_MW1PLNsW<E+8x>V7QC1f4q|4kcO9K?4ZuK`F06Ery4lI)DA+6#EIG*xl94;UZzQCbfjNy+F0gQAA%SU#_Wr&3^SQb0ORk`3gzM9n)T^=j89Qvi+lDqP*Lt~i=d{l>8MA+%8WrUL$(LowSkh3CRu<A-y<WMvo%va=b?VQKi>3S3LHIFjBpdjz6XxFQtjhcrBsf+VPH}&HUU$}R1@;2RgC^CtE<v3W(Hz22<;H|S{%LVGKx0!bxa@j_qA0Ehs2P|F1+i<}`no@1E6zfz>Z&1$0GHq`27EA<z=4T~a3Z}w?oSck`8y)*Qeb^9X6>YOL6Kz@96BS3x`kl`IVhr$dHhevr*d3Y&<L-2~L9?~9p((`0@b%evcv4Nqk76}F2Anl{=&lV>_)aJZB-e4avfo!k6p7~pMkf?hj#gP73ZwL(cH+S%>;Ia@k+3-q9?e)4^1)LdsMu2#h2a(^Ye`B-fzKBz<P>c#$#UI}1QdD_0U9Jcgq{=9Ko&c?&>E%oj<$`Lrk3eO7<74*Y1Oe2Z(VlKWg;$#0QC@eYVwd-mjqFd0&HI6-m+AYqIx3czZHlg$N!%-Fx#S$n3l|dMKW1H6+Vp!rno;&B37tET)q30)ai5@bVSuiPqMDo1z9W&w>OmL`sw!CN$ksi4SWCedcS?u`&-}bUHu7zs0V-YbVN_3uo%cUm&X_ob}o;;d3II0Z$XE0gO70r>akfLnzd(t{!9LFDT<Rdf`Nl2M{cVQ1i2qCxMOd#W$&*xTv+jY!OH<jUq8Fb9a=Nhp(dMJ=%xJ*xB0&JPON=z8|g+5Fo)7y81jYY=ZzWXz@$E){E|wy#q@F$#@A5o5YCWKh#4}rU9!?r88~-oI#`o$rzX1^RrAip<hbVX5!jkB0mm$BLIZeZx{+#<@&j#1t}CXC!IVRQNDa{zD)%UZL<DY;D^fx^MV#YiBhqO*Hy}-~)IePE_*AhJ89<M^49>K_dC*b6N+iu$q9YH2wjR|tyvP^<NQ6|SIq4}D)wqV_Pz>T^GpCMIc533e8D=Z1dLU>GN@wzFeU`JBAFtN|63OOI-8QnHJavXzk$d6dKDDxrT7X@qi<Q4au?pSmAdgo0d{V0&1*a}-(U-Zb&;&zY+!r}r+z?)4HU=u?Nl)mqSNK4>$aIz6iQjn3hvN+v0#M5?2j2yu@MWi<t#=jOLvvb-X^v1MM6Y5rN+Tn&#Eafy^B+R<e3@+_t6wgGG81L@)fMo)yh1`OayRs9gU%}BNx>^WMIka5BpiLSYj3$GeQ&ej(ZX>yeS}yC55ryK)9x<Yh;y!qPCAGv3nHqW$jijOERAyt&Wz39AoSMP3y*>F>m&Mm`PCJsom-xye1Hhh(I0Y)<v?@!HCjSqjAn3!It7*~8ai9~y#WL$Ph#Zmm{QPf$|KQjEFKZKvI1#IB}I{>x^=Kqx?Mxk$P<?sC&BKchEx;a%Mnx>X}Hl+Ahl-(#7i?VVE8#zB9$!m0@b>zN5Zs)qX%WTwwC^4GX8ONJZpG(pfS?X3qw<-MvbJSztLhQGJ*`aWd@}l>Q=44i*zLA`gcldAHF)RIlO4W?LKx57}^B_;p-y625NEmD@~UgAYDPMrka-y)TF#YoHb{4HNaN4<s!fp{hb(Tf_@1N+}9g-Q>{u=YhiR6JNt=AF)Y9d_?!gvNWi?y-g3Udce=Jw5CvJ_g~4y&jaqUoDnjOm+>7$Dr>R#{6liB;E<pPw;>{l#_G)U;j6D8T`CjgK#&AV>ex*v^4^@Pt`0z`$3HmdRV6P(AfIGR#rmnEk2@Z7eor(qA$>`_F>1^cA#^W>iAzBScvl|44#CHDv-4~aKZ|?fNtIiw4<cEkOZvaT%TthhId`{1&v*FnzS;_rYx#3vyWPCguPaelG^#OLW^w19u5mFX0)@wO?8oz;4fG^&-_y(YH1jg%oT4C)r!gf*Kef%`Rl%yBjhzonI$m{u!9!5wUQxTHuUxbK)I!iomh#Uod?E3+GM#)EBfjXcFUZtWea&n3t)sC@`{7Ho=@Eb$mv#X{aqg9}IbJ9y)y@T+>pcW-fSZv44x=wXojV(}VPF2KpN>x#$jZ1MCo(`YKXQxC<>h|UHKf*TC4=oextOkg)1mrk-f?O4+t9V&tT97J7K%`<N6*d)pm=~>Ga?mRKr3=uYe&(w*%FCx6T`0=kL!mtYzDb>(#TFs<#q0L5?-MBa=xOpFa=!gBgKg_kvu%r<-CU4kW&>o=OW2JA4<oo60d-eaBuqrX2!t+_70q4LV-Zn%Ix60fXh1`1rxjWWxoNR&9S`Sf&F=*Zk)S={2vh3EXV;p_7HwN5-t&JvjO6`VCUTY0|ETMw4h@vw#A$GktIc+Qw-1X6khoEs^3^?E05yuTuO56Th7?_?<V2BLG@{~ar@bg?Tcc~<4#-ZmgJ}`JYk@AiuvjBdSlZyLs+qdcu2L<ft_zm3%0b(z%Tl3csp6T|m$GtgIxC0;N8=^G{GP5}v+q&&kaOn*hYozws~=tV8SwBskoNs!&`@goyTC&E&MI0Jv|N_(?Hz3Wz1>nh0!^uI{7`h&l=<wKWA362ZHW3~ai&>hJ?SUHmS#0dG&L#5&AbH8V^`*ZrFzbhD|V$GMN-8tC2T(gQ<Al{`=Hkz%&UM_)wp#}VpvWG{n=~0;wj#v$~<kEnyrgMwhYkvW5O~>59(k5gb#8!6cbZ5Nc!x?sU2rkOjT<kWxp2dG)eeCTP6H12{KNG!ijJyUI3*R5-Cm6&jazXhXILhhY`D0*^DH=Y{z$)=DSi}w|39($*dr14Y$N>M!er5tZ9x|@C`*%f-PP%iR$0IRNWJ3-PTC8+gT4)V7N!%?!mKgaA3Kg$M3;4-XcZ{8w5oYN$*S6_b+HVv8p_wruSgv!$^01lr!rhy^;4CL})-zBc+&Mmj!8DHCdX$s-haBsz$Ie>MqMJq$ttqpP_Fv`G&eyg@K;QevfR#(@lI6hDUw~X&|~W{x1RrEtK@>pZJ8{LzkuTHt{+0SKNOK8gvnQ#9QMX5g5%gaMG<K{_!<@YpDmT5804&mmSa`Tz|}l1tEOw_lOOxUw+8eGV!Zhq8vZ5cf5yEv#v7jY+Ty(4uh8It^WeJg#nT', 'ce_install_options': 'z:c-qZfdz0cglK;Oxg^rEbfj&&vJoXW_Q5Q#3bQjkYut05Z@5F@51p+)}Y_A_x&CJeszs!_m%f>c_qW5kiX1lQEROU~qR4SE{8jZ%l4I|5Oc)&bAvOSkAEcorMndL57wBc;!SnH5IdeMe)Hwt#l_iQ%`S-7zR-nn>qc=Ws|i~`H=_`8P(`tISu7G&WOlYhdi1^mOVR<XOdda#yDQ@$~&iU*`+7y<Xa(2l$yrDYg?;Qh=O5j=qpb_}>g&NO!5w-qt(#SQVzwsX;FG%i+ww`HceilaE-rpfHB?*$PMb-l<!S;GtUC|LVe5OVd~3&qDvz+&N8VaP-Eb@E7*@U3X$*pKS%1b$xJj%Raoa5H1qta-s2P&!`nMjQY1mi!C-wGO-|@dw}9t}WmCw&O+gx94*gON$qA5PAXqX}OWT4y<Q8+9h<1N9`l=cS|tQ9S*v)J~Hwve!Jc^uJR;)yBLgS^XYwWJ{XV8@o4zjRQzADDE1xxBQ$QCbvm7&P#~>F*09|rhdP(g66%rSp>@$4-%ZA&{%CHFx_5nr#+GlPZHZm@)3+RJ!KEaYzp+>1mG8N`$g&+FzV*zvmP>!zi>+Y=i;W$DK9Hc@n;T#}g?q_Ed+i$GlkGU6#1-)4Mi|9Q+Y=}T(IT)`krBo~NEF&wUT7>l&?!$;`?L3Ggd8gq;J&zgX+Sa8<qj0wZUyy_L-TOsac78{#lsC!=kD5exe<pv2(`xx56Un3Gj{+idegeN>rKpAfBLunRM#BjNfOa;%RSaGME3cY=ufg3C@57Fd7cv*+l5b6^@an{&L8`qu_n;tU$`6csEJCl40dJ^3n_M7u>EuBN%U7H0<h*w`nmD~s`xkHzd!xZH-`hzoI<kD-J!pAxNAK+^6L;fIS)Ik-8;Z|V3~j*JQhS}{ob@s1c9DuiautV%?1=`b)X5Lzwl<zh`cB6{tFr+;L*Q)=$kKIu>98(2e|e>8+;gzr~MxEi`K<|C%w5T*u9<yF>hVaBPLDbnC#*eaNKB&U7i@oz<cR{b%JWZF4<&w*nE69WbouK4B92yv6l@Owh9Vk8NlA~TxZuo`-BCrz@h~gY{^$v>_k`0dqhJAub^wmcMfVwD1U6Y<I6v}`&`&VTlC6ID8MtUjErpA2cWu<Uf5cY%<2g>6+B*SJbS@QsbCf6v*pBG2?8%hp39LVY<RPh30Wr3%fhiu#Ow+NA<uz_?=1&RHQVxF&G#Qh*0UAp-{ZLE>JRv81*~aL0DWdcvF4jMPcJYQgo^zZGyZE&4M54_z|B5RzHBk}I~MJHU`%N8kMPvM2S15wP-_7Z7(tsv-Lb>y#|*8XunzA9m?(G$4FC8OAngUrwYD4vSC+H0@HI6jl*AGp7*NqZG#dt*XA=xFBk~=~N7D^<CMOC!0L8psHBwePzapvMu-htCrJjPnQO~X$*b4MoXzO+3eln!rsIWk5#v``ECSsAtmUf6Otw=$SV4{K!GmIBI+IVqfh$rl=d?bH&h$yMib#v9o7jLv%Z7DxgD&LvE;%~vdQ0!}=(PjiPBm{-#UXvo>GhJoVy0R5%Dl6;LD<jRjh9MC|jA@9Lx>p|%`lu!TlZuCpN4oSF+s@LI=16Fh=vbNd6kSZ1ul_R!j|s;kV`VLDcP*X14!aRGhiq#_iw&79JMj!rF6Md+hL@GSW-G9|!hlt(>4oT1Waa>H7=#z3jnchC$&@ZNx^d(|&4AqPU*C$MSPXDjN@y7LR{W9b7ycscYJ9Mx+xU^Cw9ymf!CTUQ)^$RU^=`Z4nb{wG7>xSnv_Bco2J`XsGvN!?^19h5DIpqK8PtRg(X`)?%6!vSHs$)8SFnO)u&zSXRvEaqmhIL>26$Pajwz44fQfh0?x=TLhJ|=rf`jZG&^aCh%SBhI)fU4E*aZ2c60Q2|Rp0|^9ooW2NicFqoob;p<qo%?Cw|xY4F9{kySeF%SkvKaYq4XOogcKvEe4j?Vn19O8~%l%7idRCJcA=Q1Bbc{Q~CNJsEJ@Hs`8QP3l%7X_AAO%(Gb!-u25FtLX@?{y$>E4xLAVB6~k|lyFf@&1}FR&jrzkpoM~Mtq6vp7q8iiE!GV&3Yu1o8H(C`~AL6<QFqcQ*r9O4M)yk1}P9dg7pzO$+z%|t1f(Ay{i0t*kTEPE9wT6LHQ{ypqmrkM48NYu&gn!G>l&|w>Dn?Q)6W&uSHF1iET5Y729)v^{M@iew!1_Ars!$hSXVf%RQJmA4AwCxJF+qU+V*5obyq}Km%y;*rn_(%)T9JcRKoeNU8XudfB+~W0Zv0~~sj>{mi%^B+!ZJ?=bJD+4T%bccAI@MHh&UJ$>6PrW)$1yzSpN&o>-dscA)C#HX0Jb;o9_qZkSE_B1bkr?z@3pa0UKnf0{d%;Sk)xp-<j);NwZ?TRb+oFF)R9TXf4@#!>kzGKB7XrFTs;>JZl+tviyFyHM{ro+v`h)?rF$iOb07a)(En6k#RAU`>Sk)W*NYL&W>*9V6g~9<%fg|&(G>Ky3Lj2Sb`wNZa!^zz%z~wet*R{x!^0$Sz^c)g9A1?-HQ!&$)>EV)nN^cf{C!_l_(^>X^X%s#%2RA1_;(TSYvqhipla6HpSXH4Iy7aGt7G9Nx#l`DRD@<K>|!VR?2#DxD+6<1~ODRX1*4mS7TGv_{j9u{)L~^dt#T3<@d~5L0_kl@EJS=oZh;gp{VcomlSrbm=3<{nL2L=hgjuGRP>}1*{y<ai}B?M81hWjY3lhlDT;UAGqB?_{sktNI8jyYC+k4XLE4PevB-?x4L(e}^S(JBoA<N+^!nQ}i<B#P*zJ+x8IflQ@zVAwki4!Nq{3W9ZI<<mj>M*_r9=o}89GP!pPIWqaP7#p98iw8M2Yoq>i#Z3|9292%NUsYJ$o02(0Rj<-OPr}v396pq-fC9G4NY7<+~pYZ%im(-fT&c!wp8f86+ixpEht!zqF~Uj>Gv|>>YuFZfp%yR4WoX_JUTbDjRVLY7p3uag?6|qw|1qrP4{T)|59I5oRxo8s%m%n@<Pt?&lQ~TfNLdH!I6{+8TL*%Epjmd9DHxh6?l94(&(Vk!x!Sj8R}Mp2VU>>DaG%wX%2{CoBBR!ikqKA~hGD8^&8`-mSOf?VQIq9?kCW&_=aNeOFmzZ^)KpbN*}cRC8aok_R=sp%@qJ=z&lmp8(QoXQK8Qs8aVJdB{?-Rj$G704!_dASR*1&Q>m~rU43ENT`lb3^Tsnt@na9HVU{ErB>Klb642lq$;sSk-9Bczz+9miJBY{bn>>=6Bl-~PZ3Wt6MkTCE%1YufemJ$!(<Tuiai1}EcV-2$^{V|9&tghL94^d#C&KZzX@5$Bi3{|UxqNK?|3Lyrd%%)(-9i-d8@)<yc^%t@)rfVsoLpym<oC=%p$PII15Qwr5NYK{al#89`8fSN-S(az^p~`{3?Cb%(`^5WjJ4wWsi;rB87Go7THWKAz)@shTUHOu0NWWS*GIBbyP(c)X)SiQJxGGnsq@eXu=VB+d5N@b6`<qWHw$HWmdRVb2VE@Tj5eknPqA89Gf&5bSA>ZmaR{k*2IXcWrW<f(6?N|<fl)I%eK4XK_S<e!BN&;_-?Ot!sl$$kSuyj$Oq}rAyyCdrch}k6)kXP3Cml7KCC}`%eb`gB`FC~VwB_~l8v72z;jXm<h+RL5J=UEd<;hK`%_|kRxA3EnG9-`<>rI*#@uV4S4;`d06}@nD4*2CRm3o3)xe6@wQ7M4YNJTef@DYmAT-2O4>=DMJeD02e(<oYX(r?8y!&q0FK(S8+okH>Z<0j7q)Ad+MG}G+ByB{cu{u@6a_BL0tK)FXHPhs%nsdI)Jb@Vc0K{ZubII1$mK$%xaJaQ-L={yOb=_gVJ2F2^#~;nv$H8zoE1%-!OCFx-p>zgis3{TCh9SxEohJUP*C@UU9OX?I@HLDe(BFM02D)K=6F1c3yMhSoVLBqQ*`pjqCaKEattvC*<62g3+W!DkE--YH;XOP!!PMoe&Dpym2+k1)I}0eP<=$lSd~!{>p9^=ary#N{EQbLpgXX@#-q1!fEIeOp5qM!JKQ7Wb%9@;&HKKT1;w4ZGNeo2Vwj>L)YT@ZzTo?5Z391!G9?V5$c4)o6p+`aJOJ*e@H6MI`+44x*5Y^P`38OJCI*d!eq<&z#Fw=<kdVp3_PWeeZ_2w*kf0D#S4S?T;9m;T(2G%S}%RriS;!(5P?)$kkn=G={Me0Chq}e=_aZyzEV1P>G>k1}{axu!JE$aa%3snxd595MLq_3~>!|Zy6nEs~i&yeasEzB5*fN$Un178?PoVi9Xm~?v|!N0<(0ZgU3!{LzwLUGlZMt~9~mN4^JoN0OF9Ox7^;CA76{P+<p{pOhPyS{)fzNWNd{?FJ3sc?RE*PF1A2hSyQr%!|VtqEnynoPYv>~2v)B;}Q-%|S_!BG<gOd$ku~R9T$~?M#$W<#ozhN}aP;!c*2}^4n7e?zC!}1XEB*ssN^k7bgUydjm=bY^}(_xjl$rBqC@_R}0_NBuf$;U`*F1G1-j@6}IlxqL#tGwVt_a(w>GQAF8_h=#3$}FuOy7Y>os`H_COQ`?vncoR7!DS#{S*%hl~d$bms3?RTYA+_TJBUL$p#CfN(GyB5Ye>#m;YYz46!*~NLY8dnsWF6|h(a<xL(X>06-vo%QzqS;DR)>wLrCmvMJ@K2Sr&=&|iT)cu#l_<*5)53|O!Q$sOo9w{Gx@|V1)fTlGQ101LgC12@%MAd3W>VfI3LW9JhP~0ges4HD!k<U%>PGPc9^e2J+EG5{m2rowyT(MPa)r51UYjz_gQ$&8rB4x|wAREm(Z2(m?10=MeNgJOP5aaSU+)LA!MtB99JXK2zK52_;P4_OewPcN5nQxd<OP&)B+9T9?8-j(6(B5j&7%!jLVLBNL=aP@K^~h;)T8Zoq=b~xG3m~4F)iv7e2ANP#6(ThWMCz=dL!78!TZl95<5OVqg9rhol1d~tY_$)uN1$$Z60mcT-rh1q*ZNRy0Nzmz6AEXU{^eW8{C;UgQ;4?h;jEY%^@5sT6w`%)mT1N6$B1%xv*V>gwPUMQn?Zjj!0EZO3x@!IpCDPeH!F9GOJVOfLF5G>-KK@#A|61uq<%o#-7udD8~bLo}LEBJ$3~AyqXEjWvc>0y+0C%V{0!$fFJ~?@r${A)aAcS#JAn3o-!;fANN4s+3z~+66Y1M>)2bc(o0a*XIm`s!ed-{7mM!IigDNdyLtC6kBMZbrf!_TQxQshY14X{V=uD#NDI&38CGa7YbUK}pHL=5$dEX$7~!UNvABc@4=d=|m{<X0+argL&1Dh<rdd$JL(?$udxLl@O;-BY?@!GB&0v2iE&Vua$@J%`F~g^3Qu?sJAOy&I3_4g$m8fzNz7kYLEsTjJu^)D@oZiCUm3IU!LW<ciTg%-sK?aY;*!r}vj`a3auPlwS+xvJwp(ZQQdTqR+iVVT7Hs;V{Q%RAGJEN*Tb0qgg@L|f{#`7@hOk4lWb!-L8BUb&j4)V#CsUd<CBT|^F<6#mx6V(WBLzFN?iCS|Xag4!-`|kAScy~*$F6VFM#ZG#N_S^)<j&{4wf=1ysLGG-~4Y!<*n)n>wRJd0dUGSBGgj8fUWX<1w`@^6A+|t)B(o%AVb!i3wt<=o=!}sQGzdJm>m9o_pt=c4_XR>HAZ%%5f5;zXPP}De>2n7R<AYi^&(7m8_J$IRzvVLD@l%9$2usb6iN?g#x=#+ES{MPv6<z=gIQGDF{XnyJr=Gb}0qnpxz+g`yVhwk$;TD*9V9Y*v=!gZU06o_BeGWj2<ml31jU~Fy2v1JRf=A}VoirFOFBlx^4#WGXqNF2|^S)t7k!IuzRt7Yt*v?oW!Jh5e$mhJ3BM8|+(97w~Y(cWUlr!Z*rM%7l&z|Y51+){PhzqudwPcZSBD)UC3+#Ox|v!r;P2ap==Wm?(X)ywa%zWqb_wtUUgC%zO%3+jo;7rVW^y1Of!r)Jv0?9S^o7!*8qGI$2oDxi~uP0s}b9OjqMkI3^8{8{K+IWmeV7GmI$AdIhqD8FA)a69e4pY~^UH+E*edG+?ruflniw$ed#1;gF9-_;uLL?01-3KRk4K|3hv6)Qw{I6O4EWeOcTvb~a}3b4wK?5eXIs*PrS{F;4`#N>HNc%oj!1I)L&!=#|4IDLk)QLTVBOo@WwU$9vhbebP@#Vu}%qqG0^a+Jyt`bzaz0GFKB*4gIHd}!1<sN{}sC-gnT?`bDY;gV7RZqmhEb@Q&`n1^hsBQ4-*oYaD56=yS9j)exlC$6d)dVfD09)<=>oea$}oYaD5;W@bSkk6?)5}=eyHDA5)aM<rv?e;4wdoo%luvI+8q~QSuQQR(O(g0#EtzE{d|EW%-5x!BeopjU@WHC5Fl#9=F!p&%8PW$Ff_w%egS2kDh*tp~QI4nXkwmaHprIWJ7yWx{!kXwsQvRMibz7!i<^IL+n`t*H388%*>196zG5<H%H@Q4R{WdpJ>9BeJ8-q{e1f5tYC+Dv>y%Z-Al2u!DeODcykOGTYEWI+mFCYb$GY-$$8Q^@4!b;71e(Y-V*RpEXLR`RA?JIe(v0T&E_7aX@bt}T?p$8jJBqR|+w#CS>z_%w+j+Ax&6%)^W%%XxvmQ@D16-<9veg_pHXnG&MtyKkjz`)k>P7iwud{Gu{AeO@U`+QAAJwtZ4}e~$;kvhJ)m7_hao^Ebs=-1xqH*9W~moH!-9Od(F#ezkcxPK+WH5q`(ob@I#pjgEe}p^-gOreg5MRX0PdKuFU1@>>r##M1sBM;<x5wP7r9*PXO~Hc0e_wwv}fG|S`_hsT|Em_(1hP1pJrO?5V<JT7x>N74ZY|63POw4*NJ$rQ`Pd&aNKe1==?y@h?UpltjY+DqGV@epZH5F4Kb*2`P=pU`!m?6>U6^<EslTysVh%8f+ZII_g)1R@?EShj;v?>~P3hgKd3dEBT1;wx92hl?ifI90+m-tL;;<h-x%YXv(q-VL61;yd`~%EFUQ66Z!W<@cAB%6<~Dy_I{%aywyUFP?U|zbC&f`#|QY=8D@vfN^Fhfd}LxS+Tg{!Bk3~AS&s1*m$+VbugTGq9W6AqPV?0q?3<2jdbIogFE~7xGU`)=jNgktqos1sZhWPt8=s&5-WDV1!M^|6{e>-!`M|E=As&d-p9{o@3!Cji06}EUzSH(vL(yLpaQsc@yfg5R}iBRbXryNEtj8$_SmO58!5yK9S4lGFnAPg<1cOY3wIp*XY%M|9u}MP0Oq-tlZ(bphTV}^TAOr7{p-tQ{Ye?xqTIvGH#OQIBW*eO|3;|_8wG3I8#)eqxS8!9$UAY3bX5AHIQgK>LLW>toi5)-7Z4;6JA^Ct=Aa-bLt$#PbVoF#Ga~FevhoN9Ov+4H!C!(Ix*TG)(%jp9EBz_~6VwUw<Q{{ZdCqhI?clK_$5z}X!iA#X0Qf?^*7d;9k@u7OpstvDK~)A;)oQEri;}vFT+uyGG(AX4{LJ~KTJq`v-oD8~K-V`MC;p8`SxI1zwmw+>9{9IZj|GoieRd8b<`TM&z4hsQRvH2{=Uh~+jxO-yC<TX(EWjscM&}i*=Wr9(T^t7-UJUU+v+;;6y+w>eCZiRKB^aSBGJ<%5hOFzXNL2BX6IH*^<2ZpwcrajkzlAz1KAlTg4$L5yJ8_`A%omlXL}vi8S4P4@0!xOkvx4&)zH{Ko>raluZ7NO`QdwoazM&<SF}bsiVG^3kB<rv_9&srX2E_?W>Tsegl#-zYMaAG*0X(w+d4+W8yf4%778LV33foV(Qj?_*!sEnUuFv3gJG2A+O@}Iw>3msz6dV|mgH$DRoShZaQ#sF}2b%1?U{)~(D9?f&&;xf=OzW|^MXwCi!L8~Lr2-u3TSM}apqS<G-+|##5)}1tQxY?U6#zE*(Y?M)Y-E`u*K?CShYZ{qvHx3mXwvZDiDyM!-H?<FQOppWWxIa~_h&`^9Ma{Gcf|p!BER!kv{iNsU35ZkGsnZF+q!TgKKPeluUt<iIf_)R4A!nV=hcwB=$=f5$FpMkdKq$v603C1Xh)t*q%YTJR_pc9Zjx+FXFPde;4y*{iGUiFD^35W!;}!pvfT&CX-oO-${P3*d3nf^L|(!!q{yF0wtpa5E}X9AAfGB!6}DN0JsMjgAWnMH8KS8Uc(S~Lv+>6Ra6^H5aAy_0P|Nq=ZoWwYZy=}W^VdTDl_KX|2)vHaj&{k`iFCHT<m<qqodDVSc6Pe0MnrBs8HyP3$OOeJCg~u5cmnMrDuI1)(;v+T^UvmFJRI~s=dh;<w(>4yJ!ZmmI=@c2Ziw0{fUUu_Iu$bkn~sTYX~N_H73M?+IZWCI8Sv1g7@#RGsjOw6F}Ry}!9+yH5$Rs3U~7r{M{y95k=h5L8M5jJ+$J5CKuxNE$NkbdZsSiQP>-IBYV5_2l0yxFx~T-q$W!k9)?-{nRf`13!J9^h=*}oRGx<z|Dm65AV!P;xQ*;2M_*Y5jB=Y<=3+(kKqE6-TRhi1BF(JB`N+xuaXl)u5(pXOwHw_5MLpq5A`~w+CwO9p$(l}5~5Y`l=6f9YRkXWnJC_@!5Dbo=B_Oh+7Jrn{d&o!s}&B!i^>fb`Gf+>noHGeRE0AiOErfMC;b2|Q%x4wddJeHE-5^PT6tqh!yZW7RT;2p#!jnNSY&9r(lAq(6Z-=vm#OAYfE$;3f?W`lq9YvCh#F4LVXe+f&13j;q6*|(Pgd&_>fT<k%ES4N17%W%i~%KnlGqBR?uKl_%rEgal6yvR8QWfnx4A}WSEJi6Fku*oz`%<`4)GQTZTD{&_pZq$E2_<O&2R4)PO)eP+ehCw$EyT2)j@>(8{29mt3>}^6wafkQjg^Yi}>r}-_q?4&+nf;zQsAe3yz;Y*+Q_6;i$#i@-rYnvGa>qed#@?~4A#y(@7dg^pjZM_j)<v&7?+(WwuF7w4WY_r%A1~g0mUrX+ig(e{ZL)aJEH)(FH|sJ<_BVN>tvRFJTC`bXyjnHYz1N*CIdv^@OC;X7o!i;<@Q}pA9v(_Jw_RU8Jcx@S>8eu`@B22*CT>4!GpZ<Pix%~1a!xRZZFvc$iQb31zQzk<krP~Aw4x|zYF{9!4%&k@6F2oT=HV$obTI9Y72EC*zQ$!k;eeZ_W<cwfTh2isvU{k?p~&tb`~L+-ZhxDC16kX<iM=VfyJ9IS!I}ce6Up|Qwzzzq?$D)+N0CnfT6ZZYrs66dm0CxX@xEmGP~4cT-5n1PKx>nG<5TDydCfcfU3v$-4cG^K!R=?cOA&9vmGuEm7i_!mK|mo!2j$zwQ4C~vCfz3x!iRVgZ0ysm#e3Za@wQh?b}DuaSm|fA;cJGcFyctvgg0$0itwXD2nHnPDFKq3i7GmoTaYtUltKtX8t0aT9`7BXiyc<>x}jg{0KfN67s1xZUgsrlNwOUg@x~|KDou<LWI8a8J7OuVm<2rOg+ex98u3cwYrO8hovl??I;0?_9{kCKvdSw^8AOFt<rS5ZlyAFLlvF-kS!5=Ao^f|H8!#&0VFOnjM-NK246GN-4%y*}Wz1sp`R4<5ZUC6TvEA~JP-dx(V}{ar)?<HW>6fKdNG0%hhFIq+Pj^!}Rlc}Bab?*~9B{cjCS(zTWRQq8bIE~|&op38=ITb0a*0Kl7nj)5Tfi!$7NJ5}R9r5Wm<Y9Y03OBLtra}s`FxE-HRF|UYI=OIURe`ed`uUN$um1ex}?ir@XoaI8fibj*soq)+ef@@LT+qNa_Z#uK4H9AU}{uFJ;)8M?5ZOXs_Gi6!Xi|tmSwb_Cxi1XaRGVO;#3%UD0G#*8eF&Zx_LuWrY=rj+KWis>@KcQ$C2jO23o5Ic_(tfY9RCS3I6$8YB7bZWOX%h$y|y`er$*$VieQL;QiXpJ{1|MDy1Ob>#wEpq4(kf`$Ecl8|};L$T?nmDHs2tLYHM6$h+-}h1=gjUdlwy>v=5~a-yH9PCla#v@!>=4f)l9GO|)}wLJ)~-+r3;7Dp!f5J#u<LwPJkrl@?Da4Ua9k)odYCQ*3sfZhlit)wUDV>?CXmHY4?1@1$!ZD()tgp$kbwHMTZ%CE8~tDw4-ygfc?vQj3m{|}g?HAfm?@$_l_Y<n@@mZJ`pWg_@S;|~+YixyLaXME60C1VBNAR42eglj6S7?T8;I?A20oWb`L1RoySOsw_dFoBt}0hnuC;3f~2+|rc?dUusj2kn7Bl`knfr|l{LP4R>}3Vqp$>B8uyc;3l){HRfkd{gxqP+v>uUpxWpX=X|^+SEx}LfJE~NZpaE#RjjS1E%(0XPKgc`#i}xD;2%?UkBsow*', 'ce_install_config': 'z:c-rkf?{nL@a^Lk=;MfmG-jms6I@9U+Rh{}J&YfGwPGjd@-}pQ<EkPE~6saL8I~rI2d-oSW@R#J|oZh{eez;f!7K_DVu~_UbaGvL##v5JenM$&<iqljVYMN*B<nB<-)A(+zboMY-t0MnZPpgA8pT?>E9IJJyi?N#NdAv@maP%%ob*bV)tIPBEr^>&%sq$r-Cbu^?L8y+@GAYX>yHj(3Q`1G9-2r%(R|_b_dMZ!#gHA{BYLzC4Ox^2^%CmH%9v3=O)grDK<ogo-RuvGOlt4Yy0L~c3kl(2yf5hHD-P|yVqnn!#@Y~XTb8}jM@~D8oo0~$f(s-(&Zk`wLjZ7)l(<;fcGF;{}tVzmIq33{hrshSyR6t9yVbX6kG}BCDd7rF8_2%^CfQW}t5S1}QB9D^044`MD$D~?7`D0vU$cK^Vc_YFcMe}vFE_4*BWVy<VO2rv)D<*PAQuJ$?XXbZqOUq5kIA*|+X&RR$@KWk*(HLma>5KtaakYS%GC&{Tb5s?Z!x4|NSZ7tT)S-w;l&^>i1MZL1U;Y;T=kedhBlYI!^62#ZNBnhq5}lu&QpE*+pTGZbes+9z8J!)yKgN=u&Mz*bqtlb4i~95AE&hCe{PD-*==1~%r1iz|n~%qr(#Z+aaZY5wchI5}r#-?kxg<{G=|V@d1O!5)Tt1K`@-x+U@pKb4s->(81vFF!;R>Vz`qZD3vVwVp61O%O>CaQWs?-Tlb6ga8aj4WkDE(Pa*Od__6k=$0rw?AM+dQv8{Nk0;%Uh5WhM4MTXbuovwOQ#y5v@PUoB+u^)6u2&cby(u5$X-$rP=X+j?=ZKp8>1_Sd~XYmFO>8jIibv>#7+lkg3rTW+ra|vdZsu7UHr-RSC;F$&xCH{8Fd$vBD;Y07{Cqij$N+0(J0j>MYMRbgd9DL^w4ea4cG{bm0e~MK<@IuxhKG7|YfRM*nV?x(x55F7xz3&j9HIj;=gZvt(LbQSbRJYQt+_OujCr%{ur8Dnvy=O$uDZnronll!z~zKs1l1RbFf+2odmrt2`<f`6G>&#?|Q)2T2-oqOPDH(!Qv}L1BvIA_Reiz-^t)eEfdGe>^Dl4iP+rUt=nw!9ih!+7ah~`VM)_R|0w+Ffb1npb16>Z-EGAi~qoARG~p3XX*(%Eujhi87t2)#$(QKZ>BKVj*ttq1VnCeCHVR?h|M&q4oTUn|Dovy4&Wc!catK|+LO=(BW_}AU{5kv1|!NJ%BGPYq56Z{YrrkImv)03_Ov1)c@v26PFKG7=BK0ci|F|5$CI<;=*{`ryOSTIpU&SOd%y!P2!X(4<s+W}wZTC%=TeZDA&x%;O5$wx5Eo^u2s!1O=0Omse^eebE<}3*mXV;VwSeCRLY~VG-(b6xG1pxNx-<$9VGY4j$;$(s-6ffJkdxW)lBfxx(*Y}}m+Rnw5PA-$aCvZF^-7^dawsd4`rw}|Vo6E6Pc{|6v8vXqR0ocj(F&l-z!FBE+!2_SV6|obET68II;&X1$E2W>&!qf7>_D7`GzB8)(Ob~y3Dzm94%7qOC2A1UQJ7SES^7k37B5k_L1}Wg+wch*Z9N<!mnfZ<sKE;#Dnz8agGVX|AyE~sSD<mVZ^tN5*js=&5T}K{!eS(wnPXUmRm`bE$Fm5<!N<vWCcTd<vaO224cOvGKuxQP@Z4@HUHZK0p$^t+TvR36p8l=(%V$0R<@4<={5SV_E~z>Ed-YF;ppn@URF(c*ad9})xZU{Px|$#S3+y#Y?3+(nf)#J6ns!eWmr9epLwFNltGms5Z>%agIr|yxj<=vqaAJV;?ICWpAPQ`0BfO<0&EpxEO%pTZ5DQ8lNvx?cb$A~6h9m(`QGGh{!PGed@^!sfsbG987jPu078|orjj;gcVk)}>^hY*_ku9T`!)aW?5e0T@mIDS#a6fyEDjX1N{JYU5{sG;vb=LJ|fl}IR_6p(VF^Dz($Z~2npEugQ!)iMaq>qO&Eg#xrAYH<e9fsj`t=OmnmO)XOvCu-t0whF62|F8XQe&7LT*eM?AU!Vh^gb%}6tLp57PG6hx`cy(0*{`6ovmoaibYL8IhBBE8GH30EjZR@x_Zoud*F6-yUu1Xk1k-U<2g(W0EdN890J>32UiELuL)0WREMRGi|NA0HUSdQtwQazSH8HJD_*Sb3}12$HjfV`&tc1mSB>4E!zy=YAcHB%X2b#%MjCam*2LPtwF^W8e(@rC5-SZy(xD;Asy!qiM_cPws-dkA_**ElB#B_a27eEhju<76F&OS3jCnRIJviFWh?dvtUuD(ekAHsk>gCB;<T;RWw~mV$6R~vqf7R|kdi7E?2v+qH=$eA#PCe-*Sl6hEuqErFu7;MGM%D9zEH=VNJrh$K8rT(jv@O2CAZCjy2zHMi`<^cHWU9Tr!$$GPMIUm5vL=@sWy+}xzUidV>HxcOH_>#aG>aCLl<$C`aVNvVodG}X&hR1=jK(AAZ9I5hxh@hq8DXunyN*?>poggIT51gcfeXglBF19Vm{vij4UKG_-DmkDZueKzh1(a?jXDquy7P);V71^Nd@nQ2yk}GYXvh2pl(b2q1r(uG<XFRF^}|@)6|$H2xF}jCGus$uLqmY;Lu<j&qDxBd$34{G(LxMQvMm^_+$_^1yZ66Nz>J9}w(9xCH?d94@du=%b)tZ-*^q%Mdq|>lzSuWtl@MzL?7NA2{WVkxx`5AaNJ#q-h*de*N{72AYVeFlr!VJx=U8Kot%eSRD#^&y=oo`++yr%FbUwMxQc{;qlModq|GYw9Q8-PL2;KcG4@MS^%WCe4%U=PU4GSnT#c11NN#;f5(u%IIiF8C0R3AynOIBLP&5k~el6YR1Y!c$}%CQcG;T=w~wbcrh@a|{v0Ek3ay#0&i<MD^nBlvvx@%(-C?&S2i&vaEL{sThc;TGu~D(@3*`)pz1_Xp>j13g%J>TQXSJbD>P9ZfQ>FdBgrJDQWiPvstVcUb&q4qK@wMz}Q{!9JEh>RD$7Xg!cv;jSZmG}^8{7!sJHA=zn!-ki3c{CiZ5uJ*z)$sxaXYv6I;*BPAbVQ3TMji{BX)1}p1w$c}sJMQsXjJd!6xHvy^N`r6jIWQxB0pG#@Yxh5pb~j3hov{CRDt>pre;0Zlx(AirRl(FVsQ9l}&JE@m4So8Rs@dzXx~rp?adEGUD8;Ocvd5plPZ@u~Ix6xUS7Re4FjC9u3O%@3w<A7)e&GWE^+-X$kEZ5l26$M$THnHUvhau%=pw`!<WU|zAwXP4tGrA;`vFZRu(1TCP&|VO1A0JWMwFPMUUDQZ9^NHY^Z*+5Hc69e!<2cT^3(MUCex+QqH7V!Zo6lY$bbhDiI;c^63P`#GG&t-*wduN?p>|BbM@|0?QY2F3XLhkGwW;!QqF$U;jM^Iq=KsnDHs|75j>}3m<2U$Gs%DtnYi^yy&(+Ov;3Cm2&_c%A9E9#={bnTas_l`RT(}Z;Ff2ZK-~!zrnaWHyDW9~5RuO7b%GAWVjUM~?Rb|B9aRxDGtLV6jL_NPm`=<~j<vXfRsp|yb!`JSW(z=!9KT^VI4WGPgHoIXrc2%`tHK3zko3b_AMPqHO5P$Q@&HW(W9?CuyFESIe1OjQl+Pn=_zoEFFkJ_dZg4;$i$5xnN%o+N>h~g#jrL&@jq>}w=&Mz-(+jB>uPWl{JyZ-3UOu>jOo1dOw-4Hc0gU#QR#5CaOTf{sb>2_I*#9kqZkznwAvIjKZJ(^W-n$;Wmz$BjD&b!1)q$QRRr$LK4d-5VMP{0>HV1K;kfqR#HG=6rtl#4TPsN>#hlWx|7*_`ytv=IbHKcxHGLwmOY=U}qXdTo%9Fhtj@s2H~F{ky^PH+HrrB*gyjBU2Eux#Fxar~N=1RH`ufhI7m6%0HeR3ny9M_9|CJpc)*fax5W5HX*uA`T*9#23oqHD-G0bRI2qoJKYd49JE?OB;40DuQ*Gc^sLTpp`>33nFYrYod$MfoLEej7>Ho+Xk%e+u9y1VG_nxL*W))sZN+}orIwNZ^7;WBec<<$K@!g&qp_4-8K=|inA#(JfOW&XM=Q(pi9$TW(G|P3CS!${c*cSu|bizEx<fn;4c_*35C%rp^9=5&#S1sPtvrEq|Vzq5hzD<^mW+`v^h{H+{4L7c&^FU7213LE~~CD!=`JdHS^*AdUE;G`KL?Hg&R2w*bV+UJ~J{u9iN9WhV6c4VqsV=YQN8rex_a}wc1N?FxqEWH&ZxjySd<eQpr)HoJ`d?(~1hEBue!I|8cdgNq3}*XQey}sAMrl=CVRh3gw7q(n)#sJWswPY2REIz+4P<8l#(+59XA-_*j6FR5~uw1S$Yy$vM1e)=yMkhBkS!kw-}+kj9Y0p}bkt*n?TPC>OH&4`q#!!P}D>yB*BfZ6NUkgV&FO(k0h!T1+eTqY-BNVXVM%yn|0lI}!<LBrT)g06}O?i({>oK+ayfby4ssm6>6^U*wSsL`Aloq|(UEK6EkhW+vb5Q>|^w;bfXB?guu>A~uBV%68;N+zTt4e&|jQ#F1H34k*NHXf-Eivx^f+_Pp%Ia0L~gi}}Miy6O!cYbEPh+*M38!#7eAn_y=5HR;e&%%3AplcaUtP93)1TbpUX0SnS>P48F3GZnZFUL%Rt5m^UnIPD8V8eE2WQStbL`PEWL$M^vBAccx3_uJo*9~?MwBm%Cz8ja!QMRJ#9JiKOz+E6&*KXm|RVl%@VW9|%^QOio3^e>@c^c<R;pwM7aaj=)bZ$}^TY%rfXu$*i~^1c<tI(3rig`&N3-an`hJ(B2*hh*_v4Wk=KY1==IZrZ)<G#L7CXqYp$b*JIku;E+dRahUkTk$y)pp!i{>ezy=8-6I^ui3pD*02?0c8m9&HT$x;C^gAi<nFn9ID?148!l4Yw~zSDULuR%rI~efC&|dF^+u*qUuiSl$f6GRB?~z$|3(Qzy=VL3<hg$SQI;3`ilwZPU+1#&3zO_>R`KB&*MzxQ<VsJ^K+JN)GWs>RN~|-2#MAXmuq#4XQiBc1e}gy+4GR~3TXNViv$nf2hgoZt6aHfqQYm{?*{71o;>Wvgn+Q(^<tm0*agF)0IS+t=WBPGTLa?6S<f{$HRA&6QwuP7<U}jf2-JJu(<lj-YFSfq>St_=`#NzAR<6@o~xQSy9_c(K0E}NOMm|M5VYWeNDd)hMGxiX{5fdjdd_ZRf5y_fOL3=&|E{Y|Gx;3z%E;bJY+Jr0nb?iy~J+Sy=SBmry3w1s=8H{|)f7=H;(lp`Ftg4#Vd{6}^(=<yeQ2@%i+y-#1$7q<Jtu8cD1Ock<`)52Zh@tXb^XK?lD_p0dxkqZhxemeU2mRtwkE3c<ND~TZr=2!G{^y%^(Iy-$A{d9bE>h{!KDYbiQ&>hwGTlKrA%#LsEsVBax>3L)KjJ|D4lTkHtOsxqVTz%w3=<R9C$H{sz4vZK3#i)aO1!b^1+97MtSx|RvL%!|4cIu5r2)(H{*>PsB$Ov(C*7qdb)6(Dr4Zd?#IPzOMH1`;qp3Vj<#NCM;!P?NNGx-w83ob$RYcKNb8%}-W=lLUY+jIuyx-ATxWB=GPy0q)8m5Ynh=*{uROHQi6)nP$fkROl#>(lYY<wf-7DEiB%v$uP|&(7Z-N5}tt`SA!FU>6rV;XnNxogH1C{Cpf;o-(BOns1!q_4zdptZOvT2z9)i*gMX(1@WN(Gr!K;A&$=E9yYrd)B+&jixy!#*VX2r(6jXvUmlT3BTE9#L2MvGPdHoU2DD!_(?#(@RtBjY<3s4Ap|Unv;c)!9XZ)Bp?S1l8U&$RZJ%TL<7Ht;qn4Tt>z{uFOV`*`(dz$13FK{Rz-$qS^v?}y6f6#m(*8g7GeIIP)$rUh}|4hc(GOnihhztAq%6b$YxoZtkW4T5z2UBw03~fDQ<NoejaO57e;ThT<`_>qNeb-jN9hMWj=@O%`vopQO>=t+Tq_@yUr~3TqFEc7Rmp$2`Iqs_GirUwV8&~cu$0r^lnB!&w8@Yv_|87BFj71y>_Ea!whZyV=KGM%b{`O}4Hj{PD(+%hWTjNs=^lSri3lpc{n?UKE4YUa86%CL4-9FU>+om?RUj5z3+iyd3+9O`pQxX&y5RajivPWjFhT2_smIhN{yvT$7{Z7KqKIqPJZW7IDv#9r|c+cE05Kc1v*pB*uS8-W-Te*6jFVhH48oG$no|h6pR)(HQuy<bTQ0<!27#u@Ou2K)6z)PvtzS-Y{8wu^j*L6b~+O9nHCxr|Of6bH3ryRrCdbui{&_d5OJ8X1ar(d+1nbRyXQoOuiL^f_I)WIjrUTD9A1H1NLDJF-CgkpAY@+Iaca+VBkM5w6nVXy>aa2aM#miUauhIjmdB<p65wc@ScW_zo8vuY%ae@&|VlXF*jPeL_Cn_J1$FOW-Z{Z8au!3l7^Ptd7N`tIg~4`0l5qhgNd!s5#GBTWg6=NCzk?OrEguXddFKU+abwcalUw8yD1z@!3P^aXVQi(!dDT7la2+C}}Wg@tasZE;X0cXUfn4y8mJa1XO*m-qPg41bgp&VHsBrlS0QV$St~-LtnbUb`gP(0VqbclahPCF8Jje?-zOcj+=(uS#81eB%$x#vBhYok^C0;htfi^U??Y2}J~bt{u}H22LrLVI3e`#T$%%n6{L}>^>7h?4!`S%x!x@K#2$r8ZdH+#%2mfgK@S_H0A1A?vC~ddnXCZXq>Nj<lr0S!R@+S+e++wX13!?W;u4L>&tTN-tKl^39_j!wSyYIc+T3gE0g1F5hBI)KEc~B<*>;M8}@;Xz&^Y|)%?~5KhFllg|g9c-62#WJS>XR$T1<J5>!TD5hQn+B-aBg5cQU_Erh16XA^*^6B986Zs^Zr-k&Jmf(f|zWDudY`D*y(>MYv@`xS<&Cvv1?(yyp9JaX6MHj>3)!Sb-VbKJdIGtsxPsOrXU8s<>j1t@L0+%fmAo@nS>v<Qe;dlBK8oTwRLQ{5Ro+kJwP5MjYBY#8@!`%#s%<^&Vl3CtXr<3`Y^F=mgim%2sVbMV`^qbcDl)uzH>1*dFgciLy_|D;}z9Y`XQ=v|Sfac8*s?wSE=9Qm(2wj6CGP$E^=o{5^xdbmj(XE%vp<rOvICu?4{I%nt!t+kr1Lz1|UUCe3N@IVpxK;Kw3*uAH@V`tLKlkLOmuJ`wblK}Hac?H5Z+s$C&Nq~7HzH=<!m2T32wfPOhIS~OruxZXKBaWKlf#qrh#}~TEhDT2PYhFU(!z|fk7~V%i1sgO?G08@hhFB*7;BuruXYxU)SZ9VRIOHv3TnX(YYS?qwXy<oyF<P_Q$c*3{nM<%+a3<+J+faR^k?_NrFi1G?k?9VHFgD($pH331*QCRwUz+qJap<<%)N?|$xIy3^R9|DZy`kZ@$RFi0<Dg$+RA)YpN8JR)Nk7drE8>ne&as|+X^-xeHIkaeo8ug@>~YyVw@GOxu!Ev+l#NkNa<jn|$I01ke8o>(UQ2|@IFE3<zxp1kzQ5j1_=8L;_*6cBvo!_<frQYoAF;_AeYp-4rwb`QR8R8DdZ20#ZQ!VnSKS%2Nx@w<^=X8$+CM!5+#IF>*plFDfJ_JIV(4Q)8tJ|^$t~{gJGF#+ueIj_fNL9bmz~_H-gKi;cbb~B^Tm_H4ZQr`+ruZY%9%xc`L?sXS(C}CmWLV$a3ZOELLe%tNmm&^V`fJt^jagfFG#q!cTG$W4tZ_D#W1YSn=A9VDc#H)6Pj~9Dx4S88a%#~ON<P9tNGPj25{!k?iqU~a+%zr0e2w#kOLe^m8`mrE+=?)YWL624ziL9_B(WI>exNoD~CeC>yZ)24j*kol;ru<`$!j^#m0BJ8>9MRtTvc}%`eN@{SN~u#$sqaRE-+C{!Ioz`{8O%@UkB+jQjZQxbYOOm<Dh>&obJpuKYX&;|UJ>?6osrltxVS;d{O544tc3j57+KAzKK3?R11nTX<c+48k4Nb0VuuH6-HDy!5ZCoO*SSv#&-S!a7*z18AS1)fO541TDAD)r$@1=<TFwR%{Nym{C4@dDX!Iv_bmtHd)Xj&^)cbSXW89lU`)gmw1R6Wr&?th1T_K)%U<$&VSiCT?TweY+`qp_y!se=FfDhLCna-Z~u1#`2InJn+&=dRL=|ch{lBy^SS%BJ6)l30o%{)xRuC&peJV4p1f4gE17<u=~qO5(0Q>zI9x0Zf9u8kieHKbj8UPdI$2eI%lgL+R@~1EINU28PZx?D8-)#6CmG&lMd^;^^?5)5`0y=s{vSdlXwD{SDuGk+NY~~&57F4@&DZMv=3?*B0JP{m)FuNMT&2^|L)@C5HRx~N&`4b^#R%vDe?ed$^Jjgu9sMspU`k#'}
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

