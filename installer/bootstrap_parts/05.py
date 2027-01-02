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
 finally:
  try:
   h_root = (Path(project) / ".chaos-engine") if (Path(project) / ".chaos-engine" / "runtime" / "tech_agentic_hydrator.py").is_file() else (Path(source) / "harness" if (Path(source) / "harness" / "runtime" / "tech_agentic_hydrator.py").is_file() else Path(source))
   tah_file = h_root / "runtime" / "tech_agentic_hydrator.py"
   if not skip_tools and not skip_pack_post_install and scope != "user" and tah_file.is_file():
    if str(h_root) not in sys.path:
     sys.path.insert(0, str(h_root))
    from runtime import tech_agentic_hydrator as _tah
    _tah.hydrate_and_configure_project(
     project,
     scope=scope,
     trigger="installer",
     offline=(os.environ.get("CHAOS_ENGINE_OFFLINE") == "1"),
    )
  except Exception:  # noqa: BLE001
   pass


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
  _hook_summary: list[str] = []
  def _on_core_progress(msg: str) -> None:
   m = re.search(r"\((\d+/\d+),\s*(\d+ms)\)", str(msg))
   if m and " ok " in f" {msg} ":
    _hook_summary[:] = [f"{m.group(1)} hooks ok ({m.group(2)})"]
   if reporter is not None:
    reporter.note_substep("Install core", msg)
  progress_cb = _on_core_progress if reporter is not None else None
  import inspect
  sig_params = inspect.signature(user_install).parameters
  has_varkw = any(p.kind is inspect.Parameter.VAR_KEYWORD for p in sig_params.values())
  call_kwargs: dict[str, object] = {}
  if has_varkw or "defer_cleanup" in sig_params:
   call_kwargs["defer_cleanup"] = True
  if has_varkw or "progress_cb" in sig_params:
   call_kwargs["progress_cb"] = progress_cb
  install_args._user_layer_result = user_install(install_args, **call_kwargs)
  if reporter is not None:
   if _hook_summary:
    reporter.step_details["Install core"] = _hook_summary[-1]
   elif str(reporter.step_details.get("Install core") or "").startswith("probing hooks:"):
    reporter.step_details["Install core"] = "core installed"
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
 ref = branch or "main"
 if "_resolve_from_stage_meta" in globals():
  staged = _resolve_from_stage_meta(normalize_repository(repository), branch)
  if staged is not None:
   ref = staged[0]
 version = derive_remote_commit_version(repository, ref, fetcher=opener)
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
 resolved = _local_git_version(source) or _release_meta_stamp(source) or ""
 file_ver = ""
 for cand in (source / "VERSION", source / "harness" / "VERSION"):
  if cand.is_file() and not _is_reparse(cand):
   try:
    file_ver = cand.read_text(encoding="utf-8").strip()
    break
   except OSError:
    pass
 preferred = override or resolved
 if preferred and file_ver and valid_commit_version(preferred) and valid_commit_version(file_ver):
  return file_ver if tuple(int(x) for x in file_ver.split(".")) >= tuple(int(x) for x in preferred.split(".")) else preferred
 return preferred or file_ver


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
 _resolve_announced_version(repository, branch, opener, install_args)
 _ann_ref = branch
 if not _ann_ref:
  _st_res = _resolve_from_stage_meta(normalize_repository(repository), None) if "_resolve_from_stage_meta" in globals() else None
  if _st_res is not None:
   _ann_ref = _st_res[1]
 reporter.announce(project, repository, _ann_ref or "default")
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
_INSTALL_CATALOG_EMBED = {'ce_user_paths': 'z:c-rM$ZFAek5&n)}aluSxK$WBtXWD6%FddG>*h*AUL()!MSp^~RC?W;{4gl&UuKU}&yLSiN;f0`V+0&$7L=xEB-P_xJ_64wQ+a5=pB|MG8Tb{6GoUr4S7pJ4>CV(4$94&*JE?an+*JWwuWxUJ0Xu*8XUvahw67FYl67aNdodwbMo^Gx^e>|0IanS?YMhoCRpa18uFD}pL%$d&@JmeX7Z?;~tfGb{@aBuOz@Na5mD=%YN!g;69PU_`vQ_eE@+=N~Rs;>=&*f3)JK1j15y0MTCLw-n|@Y^8Xri?W1rP)IW7rku7f|R}Gn~Vh!vh?}4EQ+%gtj9a+_?9o&iYL5p*|u#hlX%Tsce%~B33pu<tT%Czfp)OQ%YrycEqQ6>rK>QwRzKtXM#9y%^dS`tQ4gS1+%Dj!wctzU-UZPjzDu1B>wV9z<2XFBU_Ho=fMGxK)|?Fn%#Jc!&@a3Mmei4htbT4WTq8*3I)1+a13R}~xaCJ+@`N~`9t8*d<$zRFwl5akdP!Qk1gDb-KAld7n6KhBcj1hj13b(m@UtV*jSbijUYK%S6qxu$oMyD953Y0kVmO|<qx0vd=Og#!bTn~ajQ=qLuL;0+!7ozgG58DSP2d}NS(bQy#(W-zeLOA($Co6*0?dR4<I!!9#8Ll-XO3OZ+wOuAojxkMaXJ<YmN^g5PuW5lOx*&)EP2ofa6f(A1@hqcK04TB8)d<okCG%#kQ7);d%zEtctOhH3r6Ex{($c2*h(W*?_x6k;q+`|cZeKJT-_6_E2&RXfR@&jwTJ6SvPgp4Is>8blga6;icLh^)GxRg&R$gLK?flO_O=lxZCJ`#+V6<q{X4w<-ljz&7&5-zEQ64nwsq8Hl#Jie!8#pw$ZQ{>tj7t<dUyoF#{~qDBbGewCAh2tE`=oz74JJ9pZ{?BT=`$Z2`f^<7GUpf!|ZV$r}6t>p9^$|K+<b3trI-FxHuWkhLv+k;y43x#Ti$3kSVd@5SvBtl4*yV4T7?b-zTxR29UH11&Lef0BoV8!X<4xCTE!;?3(rWi<_D){c`ermkCQd10J+7<W;jTCEeP+6?7v^ij7W$H+Q%Yfy~M2<VpNTG5h4sb2dI6o_z`rI*WZTd?Noj3$7C{d9bC7Fz_iGv*~t&DDpVJ!ks>aSB11e{F<)3gzw{CRP8kS7v0_AVAI)fHhMA-%eno*U5pM0E&IuwO_$K@cEa9I>vvLUtKU&+-JBea!oMar4v$|vo!{l${tx_)Ec+pTcZ>_uN9Id1>{FymsdcMch5W|zAKZr8>yed!#;`UE*Rv~w@J_z<@Y~9mqO74_i0`5>_7-kqgbkA{SW?%56n)X4QU{&N<{7Ua>Z}hH*K|JbQ)U0N@OEsD7c7g}W}D@rQyIBo(UO0ud;XVi-ssE~%b9A$u@8oZIt-~tXLl<eu^_{%7~*k+?KqH9+ntKF6z|Y-FCipBp@D%fV5eL)yA-U{=R+_3K?w1`5b0vmu9`tOxe>a}AW&GNW0`zl9eGhB*CTSIuJm8=tBT-o;(`G1SskC6yNF{WyU*u2Um#q>0OD{I0=$Ezex3s*u)J|pShd1|3ah@5p`C6{oZr%0La{3Eo5$0<Wv<GqT$zrh)6?;}dwK%i^2+^b^m+<s>j<|r>zka??#kQalhH5k?8Rg>Jkc(XFGlBht7gUUe0KVLGJJJ9dyVbLtI=dSoRyfK4PVx-J$^Zvjwemao=?U<nTy0YMUL%UaBnx|X$pmh8!Q~~U8qBXjHWm2-|QUYazG#C4{%ku!$hoSY5|i>SO6|6ojuJC0V^Z8k>3Sz497jf8!~>65d%zf!PwiEvo(@w$A&*GeZWz3R!F|@Y(pDuND1)MQWjdY)ftn~bbR(|geN_MW1PLNsW<E+8x>V7QC1f4q|4kcO9K?4ZuK`F06Ery4lI)DA+6#EIG*xl94;UZzQCbfjNy+F0gQAA%SU#_Wr&3^SQb0ORk`3gzM9n)T^=j89Qvi+lDqP*Lt~i=d{l>8MA+%8WrUL$(LowSkh3CRu<A-y<WMvo%va=b?VQKi>3S3LHIFjBpdjz6XxFQtjhcrBsf+VPH}&HUU$}R1@;2RgC^CtE<v3W(Hz22<;H|S{%LVGKx0!bxa@j_qA0Ehs2P|F1+i<}`no@1E6zfz>Z&1$0GHq`27EA<z=4T~a3Z}w?oSck`8y)*Qeb^9X6>YOL6Kz@96BS3x`kl`IVhr$dHhevr*d3Y&<L-2~L9?~9p((`0@b%evcv4Nqk76}F2Anl{=&lV>_)aJZB-e4avfo!k6p7~pMkf?hj#gP73ZwL(cH+S%>;Ia@k+3-q9?e)4^1)LdsMu2#h2a(^Ye`B-fzKBz<P>c#$#UI}1QdD_0U9Jcgq{=9Ko&c?&>E%oj<$`Lrk3eO7<74*Y1Oe2Z(VlKWg;$#0QC@eYVwd-mjqFd0&HI6-m+AYqIx3czZHlg$N!%-Fx#S$n3l|dMKW1H6+Vp!rno;&B37tET)q30)ai5@bVSuiPqMDo1z9W&w>OmL`sw!CN$ksi4SWCedcS?u`&-}bUHu7zs0V-YbVN_3uo%cUm&X_ob}o;;d3II0Z$XE0gO70r>akfLnzd(t{!9LFDT<Rdf`Nl2M{cVQ1i2qCxMOd#W$&*xTv+jY!OH<jUq8Fb9a=Nhp(dMJ=%xJ*xB0&JPON=z8|g+5Fo)7y81jYY=ZzWXz@$E){E|wy#q@F$#@A5o5YCWKh#4}rU9!?r88~-oI#`o$rzX1^RrAip<hbVX5!jkB0mm$BLIZeZx{+#<@&j#1t}CXC!IVRQNDa{zD)%UZL<DY;D^fx^MV#YiBhqO*Hy}-~)IePE_*AhJ89<M^49>K_dC*b6N+iu$q9YH2wjR|tyvP^<NQ6|SIq4}D)wqV_Pz>T^GpCMIc533e8D=Z1dLU>GN@wzFeU`JBAFtN|63OOI-8QnHJavXzk$d6dKDDxrT7X@qi<Q4au?pSmAdgo0d{V0&1*a}-(U-Zb&;&zY+!r}r+z?)4HU=u?Nl)mqSNK4>$aIz6iQjn3hvN+v0#M5?2j2yu@MWi<t#=jOLvvb-X^v1MM6Y5rN+Tn&#Eafy^B+R<e3@+_t6wgGG81L@)fMo)yh1`OayRs9gU%}BNx>^WMIka5BpiLSYj3$GeQ&ej(ZX>yeS}yC55ryK)9x<Yh;y!qPCAGv3nHqW$jijOERAyt&Wz39AoSMP3y*>F>m&Mm`PCJsom-xye1Hhh(I0Y)<v?@!HCjSqjAn3!It7*~8ai9~y#WL$Ph#Zmm{QPf$|KQjEFKZKvI1#IB}I{>x^=Kqx?Mxk$P<?sC&BKchEx;a%Mnx>X}Hl+Ahl-(#7i?VVE8#zB9$!m0@b>zN5Zs)qX%WTwwC^4GX8ONJZpG(pfS?X3qw<-MvbJSztLhQGJ*`aWd@}l>Q=44i*zLA`gcldAHF)RIlO4W?LKx57}^B_;p-y625NEmD@~UgAYDPMrka-y)TF#YoHb{4HNaN4<s!fp{hb(Tf_@1N+}9g-Q>{u=YhiR6JNt=AF)Y9d_?!gvNWi?y-g3Udce=Jw5CvJ_g~4y&jaqUoDnjOm+>7$Dr>R#{6liB;E<pPw;>{l#_G)U;j6D8T`CjgK#&AV>ex*v^4^@Pt`0z`$3HmdRV6P(AfIGR#rmnEk2@Z7eor(qA$>`_F>1^cA#^W>iAzBScvl|44#CHDv-4~aKZ|?fNtIiw4<cEkOZvaT%TthhId`{1&v*FnzS;_rYx#3vyWPCguPaelG^#OLW^w19u5mFX0)@wO?8oz;4fG^&-_y(YH1jg%oT4C)r!gf*Kef%`Rl%yBjhzonI$m{u!9!5wUQxTHuUxbK)I!iomh#Uod?E3+GM#)EBfjXcFUZtWea&n3t)sC@`{7Ho=@Eb$mv#X{aqg9}IbJ9y)y@T+>pcW-fSZv44x=wXojV(}VPF2KpN>x#$jZ1MCo(`YKXQxC<>h|UHKf*TC4=oextOkg)1mrk-f?O4+t9V&tT97J7K%`<N6*d)pm=~>Ga?mRKr3=uYe&(w*%FCx6T`0=kL!mtYzDb>(#TFs<#q0L5?-MBa=xOpFa=!gBgKg_kvu%r<-CU4kW&>o=OW2JA4<oo60d-eaBuqrX2!t+_70q4LV-Zn%Ix60fXh1`1rxjWWxoNR&9S`Sf&F=*Zk)S={2vh3EXV;p_7HwN5-t&JvjO6`VCUTY0|ETMw4h@vw#A$GktIc+Qw-1X6khoEs^3^?E05yuTuO56Th7?_?<V2BLG@{~ar@bg?Tcc~<4#-ZmgJ}`JYk@AiuvjBdSlZyLs+qdcu2L<ft_zm3%0b(z%Tl3csp6T|m$GtgIxC0;N8=^G{GP5}v+q&&kaOn*hYozws~=tV8SwBskoNs!&`@goyTC&E&MI0Jv|N_(?Hz3Wz1>nh0!^uI{7`h&l=<wKWA362ZHW3~ai&>hJ?SUHmS#0dG&L#5&AbH8V^`*ZrFzbhD|V$GMN-8tC2T(gQ<Al{`=Hkz%&UM_)wp#}VpvWG{n=~0;wj#v$~<kEnyrgMwhYkvW5O~>59(k5gb#8!6cbZ5Nc!x?sU2rkOjT<kWxp2dG)eeCTP6H12{KNG!ijJyUI3*R5-Cm6&jazXhXILhhY`D0*^DH=Y{z$)=DSi}w|39($*dr14Y$N>M!er5tZ9x|@C`*%f-PP%iR$0IRNWJ3-PTC8+gT4)V7N!%?!mKgaA3Kg$M3;4-XcZ{8w5oYN$*S6_b+HVv8p_wruSgv!$^01lr!rhy^;4CL})-zBc+&Mmj!8DHCdX$s-haBsz$Ie>MqMJq$ttqpP_Fv`G&eyg@K;QevfR#(@lI6hDUw~X&|~W{x1RrEtK@>pZJ8{LzkuTHt{+0SKNOK8gvnQ#9QMX5g5%gaMG<K{_!<@YpDmT5804&mmSa`Tz|}l1tEOw_lOOxUw+8eGV!Zhq8vZ5cf5yEv#v7jY+Ty(4uh8It^WeJg#nT', 'ce_install_options': 'z:c-qBX|8wFvvj07Qg&tRR3-d6Ox!wCxxyq}@5N5&~0vwQ=o7>uQ91!4*v3>rM47<1g`|EB=wrp%;2=m@m?M<-dR`*A(R;$&L8jZ%l4I|5Oc)&bAvOSkAEcorMndL57wBc;!SnH5IdeMe)Hwt#l_iQ%`S-7zR-nn>qc=Ws|i~`H=_`8P(`tISu7G&WOlYhdi1^mOVR<XOdda#yDQ@$~&iU*`+7y<Xa(2l$yrDYg?;Qh=O5j=qpb_}>g&NO!5w-qt(#SQVzwsX;FG%i+ww`HceilaE-rpfHB?*$PMb-l<!S;GtUC|LVe5OVd~3&qDvz+&N8VaP-Eb@E7*@U3X$*pKS%1b$xJj%Raoa5H1qta-s2P&!`nMjQY1mi#OIwGO-|@dw}9t}WmCw&O+gx94*gON$qA5PAXqX}OWT4y<Q8+9h<1N9`l=cS|tQ9S*v)J~Hwve!Jc^uJR;)yBLgS^XYwWJ{XV8@o4zPRQzADDE1xxBQ$QCbvm7&P#~>F*09|rhdP(g66%rSp>@$4-%ZA&{%CHFx_5nr#+GlPZHZm@)3+RJ!KEaYzp+>1mG8N`$g&+FzV*zvmP>!zi>+Y=i;W$DK9Hc@n;T#}g?q_Ed+i$GlkGU6#1-)4Mi|9Q+Y=}T(IT)`krBo~NEF&wUT7>l&?!$;`?L3Ggd8gq;J&zgX+Sa8<qj0wZUyy_L-TOsac78{#lsC!=kD5exe<pv2(`xx56Un3Gj{+idegeN>rKpAfBN_SRM#BjNfOa;%RSaGME3dD=+CkkC@57Fd7cv*+l5b6^@an{&Y${UuqM#sU$`6csEJCl40dJ^3n_M7u>EuBN%U7H0<h*w`nmD~s`xkHzd!xhH-`hzoI<kD-J!pAxNAK+^6L;fIS)Ik-8;Z|V3~j*JQhS}{ob@s1c9DuiautV%?1=`b)X5Lzwl<zh`cB6{u>%1;L*Q*=$kKIu>AKE2e|e>8+;s%r~MxEi`K<|C%w5T*u9<yF>hVaBPLDbnC#*eaNKB&U7i@oz<cR{b%JWZF4<&w*nE69Wbov#4B92yv6l@Owh9Vk8NlA~TxZuo`-BCrz@h~gY{^$v>_k`0dqhJAub^wmcMfVwD1U6Y<I6v}`&`&VTlC6ID8MtUjErpA2cWu<Uf5cY%<2g>6+B*SJbS@QsbCf6v*pBG2?8%hp39LVY<RPh30Wr3%fhiu#Ow+NA<uz_A1nt<HQVxF&G#Qh*0UAp-{ZLE>JRv81*~aL0DWdcvF4jMPcJYQgo^zZGyZE&4M54_z|B5RzHBk}I~MJHU`%N8kMPvM2S15wP-_7Z7(tsv-Lb>y#|*8XunzA9m?(G$4FC8OAngUrwYD4vSC+H0@HI6jl*AGp7*NqZG#dt*XA=xFBk~=~N7D^<CMOC!0L8psHBwePzapvMu-htCrJjPnQO~X$*b4MoXzO+3eln!rsIWk5#v``ECSsAtmUf6Otw=$SV4{K!GmIBI+IVqfh$rl=d?bH&h$yMib#v9o7jLv%Z7DxgD&LvE;%~vdQ0!}=(PjiPBm{-#UXvo>GhJoVy0R5%Dl6;LD<jRjh9MC|jA@9Lx>p|%`lu!TlZuCpN4oSF+s@LI=16Fh=vbNd6kSZ1ul_R!j|s;kV`VLDcP*X14!aRGhiq#_iw&79JMj!rF6Md+hL@GSW-G9|!hlt(>4oT1Waa>H7=#z3jnchC$&@ZNx^d(|&4AqP-`<L$SPXDjN@y7LR{W9b7ycscYJ9Y#+xU^Cw9ymf!CTUQ)^$RU^=`Z4nb{wG9E|$rv_Bco2J`Xs3*iga^19h5DIpqK8PtRg(X`)@%6!*WHs$)eSFnO)u&zSXRvEaqmhIL>26$Pajwz44fQk3h?x=TLhJ|=rf`jZG&^aCh%SBhI)fU4E*aZ2c60Q2|Rp0|^9ooW2NicFqoob;p<qo%?C;p-H1^#z;cXQJjv8Kb<)?&vlJ3nZTTMR6(#eTRnHvB6?FVK#Pcm_vq1`c%@rt<YcP!qvYROKVn7b;K&?KhOEq9LSvT%oMOg(z!@dmlV9aIplLD~8`9cY%<m3{Lnl8uf>HIMcdPL=z5EL^Y<Rg99Z6*Q_CHZnP?}KE!nqU@niqOMU8itCb_|oI*^EK-rNsforJ21r3a@5!vg7wSfPJY7GOYrp9CJE}cT7Gyd>l2>+I$DPQN&RE(rpCcLLuYT^_Rwc1E4JqU>^j*_;Uf%SFLRiQ4v&ZudsqBy57LwqdcV}bzt#rBI>_%I#cneXpMH^WkpwIT<tfF`hxH9j^|Nu=w0-T3EVQe_#A7oiHtg=L-$=A?h8xIl+?KAgcY5OFXh(kt0#tJhUbvHn+_*YPE@LN=QX&0c>xH$M!@Ay2+N2>8M(fIA~;0yfA{1@^ZRv8qYHzcbexlV-(wtH}OVVpjCw&|0$fhFLMVeME(LUxFv&c-AuPWcmGgYj*GFx7U{p-P4f4m=0E;tPy1CBI9Bx_gC2p%`$-hoE_cH!D11J$`1(_o}blebek*3u>?Vk-F)8gfM*;V{Qin@a=}-gv&4`q1_x|(x)&Sll1*7ztHT-?1ruS<D^W;%(-whOjLimK3=phwu*UH06_e#DY>KsY8bZE;W|;NHlYX7?QsR(yg9Mm#td#ZQa4A4y4P>Zt%zQ0Aug0dT@sa7R{R=;-_rxw6%kP=Bg1$~8;WKy$IK6c}Ls8%FFDdL=F&%u@Gj-k$4zbFWsOU*2vReh;7URniFyxu4)70~AQWWpJXJE%={3}c@aiXf)Pu78&gR~i`W04uX8+@F0=Y4ZNHt%Qs>GiuZi<B#P*zJ+x8IflQ@zVAwki4!Nq{3W9ZI<<mj>M*_r9=o}89GP!pPIWqaP7#p98iw8M2Yoq>i#}J|9292%NUsYJ$oOA(0Rj<-OPr}v396pq-fC9G4NY7<+~pYZ%im(-fT&c!wp8f86+ixpEht!zqF~Uj>Gv|>^*^lZfp%yR4WoX_JUTbDjRVLY7p3uag?6|qw|1qrP4{T)|59I5oRxo8s%m%n@<Pt@8=a0TfNLdH!I6{+8TL*%Epjmd9DHxh6?l94(&(Vk!x!Sj8R}Mp2VU>>DaG%wX%2{CoBBx!ikqKA~hGD8^&8`-mSOf?VQIq9?kCW&_=aNeOFmzZ^)KpbN*}cRC8aok_R=sp%@qJ=z&lmp8(QoXQK8Qs8aVJdB{?-Rj$G704!_dASR*1&Q>m~rU43ENT`lb3^Tsnt@na9HVU{ErB>Klb642lq$;sSk-9Bczz+9miJBY{bn>>=6Bl-~PZ3Wt6MkTCE%1YufemJ$!(<Tuiai1}EcV-2$^{V|9&tghL94^d#C&KZzYAH&Bi3{|UxqNK?|3Lyrd%%)(-9i-d8@)<yc^%t@)rfVsoLpym<oC=%p$PII15Qwr5NYK{al#89`8fSN-S(az^p~`{3?Cb%(`^5WjJ4wWsi;rB87Go7THWKAz)@shTUHOu0NWWS*GIBbyP(c)X)SiQJxGGnsq@eXu=VB+d5N@b6`<qWHw$HWmdRVb2VE@Tj5eknPqA89Gf&5bSA>ZmaR{k*2IXcWrW<f(6?N|<fl)I%eK4XK_S<e!BN&;_-?Ot!sl$$kSuyj$Oq}rAyyCdrch}k6)kXP3Cml7KCC}`%eb`gB`FC~VwB_~l8v72z;jXm<h+RL5J=UEd<;e(`cq<jRxA3EnG9-`<>rI*#@uV4S4;`d06}@nD4*2CRm3o3)xe6@wQ7M4YNJTef@DYmAT-2O4>=DMJeD02e(<oYX(r?8y!(FGFK(S8+okH>Z<0j7q)Ad+MG}G+ByB{cu{u@6a_BL0tK)FXHPhs%nsdI)Jb@Vc2*hM$bII1$mK$%xaJaQ-L={yOb=_gVJ2F2`$DhpEr@?SIE1%-!OCFx-p>zgis3{TCh9SxEohJUP*C@UT9OX?I@HLDe(BFM02D)K=6F1c3yMhSoVLBqQ*`pjqCaKEattvC*<62g3+W!bsE--YH;XOP!!PMoe&Dpym2+k1)I}0eP<=$lSd~!{>p9^=ary#N{EQbLpgXX@#-q1!fEIeOp5qM!JKQ7Wb%9@;&HKKT1;w4ZGNeo2Vwj>L)YT@ZzTo?5Z391!G9?V5$c4)o6p+`aJOJ*e@H6MI`+44x*5Y^P`38OJCI*d!eq<&z#Fw=<kdVp3_PWeeZ_2w*kf0D#S4S?T;9m;T(2G%S}%RriS;!(5P?uWTFn=G={Me0Chq}e=_aZyzEV1P>G>k1}{axu!JE$aa%3snxd595MLq_3~>!|Zy6nEs~i&yeasEzB5*fN$Un178?PoVi9Xm~?xez`w$&0ZgU3!{LzwLUGlZMt~9~mN4^JoN0OF9Ox7^;CA76{P+<p{pOhPyS{)fzNWNd{;${usc?RE*PF1A2hSyQr_Y1=tqEnynoPYv>~2v)B;}Q-%|S_!BG<gOd$ku~R9T$~?M#$W<#ozhN}aP;!c*2}^4n7e?zC!}1XEB*ssN^k7bgUydjm=bY^}(_xjl$rBqC@_R}0_NBuf$;U`*F1G1-j@6}IlxqL#tGwVt_a(w>GQAF8_h=#3$}FuOy7Y>os`H_COQ`}h9HoR7!DS#{S*%hl~d$bms3?RTYA+_TJBUL$p#CfN(GyB5Ye>#m;YYz46!*~NLY8dnsWF6|h(a<xL(X>06-vo%QzqS;DR)>wLrCmvMJ@K2Sr&=&|iT)cu#l_<*5)53|O!Q$sOo9w{Gx@|V1)fTlGQ101LgC12@%MAd3W>VfI3LW9JhP~0ges4HD!k<U%>PGPc9^e2J+EG5{m2rowyT(MPa)r51UYjz_gQ$&8rB4x|wAREm(Z2(m?10=MeNgJOP5aaS-|h#q!MtB99JXK2zK52_;P4_OewPcN5nQxd<OP&)B+9T9?8-j(4InIb&7%!jLVLBNL=aP@K^~h;)T8Zoq=b~xG3m~4F)ivde2ANP#6(ThWMCz=dL!78!G|v<5<5OVqg9rhol1d~tY_$)uN1$$Z60mcT-rh1q*ZNRy0Nzmz6AEXU{^eW8{C;UgQ;4?h;jEY%^@5sT6w`%)mT1N6$B1%xv*V>gwPUMQn?Zjj!0EZO3x@!IpCDPeH!F9GOJVOfLF5G>-KK@#A|61uq<%o#-7udD8~bLo}LEBJ$3~AyqXEjWvc>0y+0C%V{0!$fFJ~?@vFIg)aAcS#JAn3o-!;fANN4s+3!2-66Y1M>)2bc(o0a*XIm`s!ed-{7mM!IigDNdhk5rtkBMZbrf!_TQxQshY14X{V=uD#NDI&38CGa7YbUK}pHL=5$dEX$7~!UNvABc@4=d=|m{<X0+argL&1Dh<rdd$JL(?$udxLl@O;-BU?@!GB&0v2iE&Vua$@J%`F~g^3Qu?sJAOy&I3_4g$m8fzNz7bSKEsTjJu^)D@oZiBJDDMbbgcP%3wwAkNf(#ywvGr+T9qH|<URfGtxA*COLQPhp_1btt6&ZqEZOoy^rjjBVcScox=1A^~;KP)?jpt$1nYR9$>(~mGN38m59ptkuQ$qwPMx-!T$HOFYCaMwMhA3f(61C<&;uwRE_uc8u@$QyhUC!Uii=Ffk?YRkz9qo3V1&zXOg4|h|8*VurHSsyVsc^3_y5K7V38~0z$eO=<_rqWQ($d#1(o%AVb!i3wt<=o=!w=?dzdJm>m9o_pt=c4_pUE{YfuRs~OmTvtL=-V!Ea*7UZl1f$Oh&)2GycxRci2&p4y7dM0dmTwYQ8i6ba~k-T<#wCKAE4pgE@AK@#v;Bl(tv!$U%9cGeoRPkrVEUm)TLZMb9Cewi$@vyUSX}`6KlQsuo;<t?f8=QvIbtWQy@2D<R~*E5#;L=tx{N&bAq53j3=Fe1zcEEMw=S{V*!th)S}wY-cB;DFzIoKpG}&_7<}(g)yNws<wK@bv~ZrcBb3@&Hb={f_cqUnK!W1J$32Nl3sNlKx(v?X=U?9FTcNf_s8-r@tT)Sd?}6=)Q6BSc6)nucUL$^%(R2qo!4tHD0u8d><p|`Kqm>Co(m>2%r9Rbkz*tHv(T||WCT$xg1{p|7+(cZey^h7cG~|i?a%6Ns?2=z>aCUEg!3wGr9<Ef2Bdd?s5K&qJ|g-QC<4fXHdoRsR*3F!cxe2|6gtwzzLup5u*#0hs<RZSjZc02nthbS<XJ^{nq9;L%yqiMgq)=~`Gqn;t$;QwiGtx@u~`>%k{)!$EpAAobNBZ0gUS&4M)g+!mz<Q=+2+n$Xw*6+<c@DA^gYAxX%|Z2a!vnk(#1S+^RD8Eg>0!KE#PUK)PiOeXR}C-g$BPTuBsXOa6cR#h6YQW49zi|)PiQ=IT-cN=QAA%P)enmuikh#?Dwj6+7*>O8Lbo8DxTia@Bo7-Zq+hr05O-=E@RdITqnv0->A4sI_e0r7#JYR#pfyEMldp`ee<UKWmcZ2nk#s0%<p_079kni9c`n~NtxQ+@JTVqt;HtUsDy`3icO{Y?KoO}`W~DN8?VkkILuZF9?v{@#6z{R!B7|uww6=xT!zNKVw*>8CcdGiK0#Cjh0~xRmBV<UqRtw!AcYPS%>E@d6pP|1Wb*SmA<LxbUJ8_|a6kPic~h>P<${)g3kJXoj$4`57AfK5IFJL;XpB~3Jf+2Rn#2%o7|LDdVK$KEyg=V6TsOh*%6GuR%UUNq2~qT&uTr-Cb!5Q{wKN_)Q5hIMuaqV2V1*0YKB>EZz{6Nsch(yW*xK3oo8k;=d|$rff?gj^T9RC*5GQQE+B_U5MiGh#zhmt>`6c&8M?YB5$R6iXF?i#Omm#A6lC-|`)x*uGwD-o5$GvWC7z^BWC+(jN61}1AWPJ_IGI_<pZKoaN(4%kDb#_HloeL?Cs$AQVbil#?)&&&ps7rV<#WL}p@hdZ*T~>QvU!N=}8$X8j(zaYYz!?<8#%F=`@|OK4bloTWEqijk7l$v`oKb~x6VEn|EO9b`h=m81?O??DPv8HsmB&FI^{IgP#uew`qRBf>m2iEvyXH4J@9X<o;meG7gC~vn4*t2a@RX6nxlv8|{bi-HpG0hL)!eb%P8ivXrycIC$#021koBp#;&u>V$QnxE;q*vWENpl%m6E4-O8Ol(UafEq3MZbZ$aIt^ZtV`~)S*rz-Sp?+uDU($N_)q-xu`^I!xv8~6mY`I7;QwviXCtPSwc-k{AtcGb`^)YsK%i8>5JLB?e{+6+2Gfg<<XXG$+9u10B&8p@^1JI#3%%v)_Q!)<)@)N_9@Or3h_cm@ggk@9!1;uYn%PT9moEeJUW>J#pXPKd9LN;qH&X9cO;gzCf!m0`Z8GpQ--!E?=SOBjW)<gTMqvJp;U#9g0<}p9fv*K%vKBJow!CiDs@ntI?!gJ4<?#Uc5kB#2oi|hxfT0jP!N=%FfCcSBO1~f5%wKfdHew;L?*1@FTo65%&=N%?(M#newBa;>V$c6hd|CeXF7m(=vR{8DsJ-NLQ!x4e4$?JdSK|t`$>IJS4_R2Dg&!(wbj`{N!>-R=$<E<9^xc^=KNA^HSqv%-(?}7s}qhB|Hh+?Ah1VUAFO^4{9CHWg2%2tJBJZ-30=qD`gArb4FQ^SE~-|?2KaH5f<wmz;FB|>^9t5;xQVMKjsp%aW%!@jc*K_8BE}(;(F(;9j8GOCK|Dc2)^%1Ss(8tXs$ZsYoWLVIlrOzoLLJne&Lu1dW)RDrILuw<YRVIuGl1ADBVi$dCBxTQ!FdheIq>AwBgf%36({<rjILha(2}~C+*QUf0Ze6ab=Vw_mz2qR;&dZ*Fi;js$xwo#V(_d0o>_prLb`O;mg#s4ig_J{?Ppx6$<hbmapEr5XYi^U+Wq~eLlwwWx~x754h+dbs**X*&I;<OoafL3P4-?eqZb2|XTc8WfjcUu_1N5^SBC1)RCRz+0gm*oA$dtq%yRgDf#FdS6!maZ5;KJr05<v2y}nCqWSJw^bCW#-4BQ#9_gZ*p((vGEV?|xvkdzEj%n+PqyMGDyXGQ)T(&dnM#o?tQxAIuDRdx$qGD2@NN3*3{s&ErL_?KX>Tu&w#isY*d)~+~X)sVdCo=k?vvts&s8FGjct8~U^N1h6#FV|;Q>-ErXlITn4D|ukxF@h3_fEtx6O}(dsj1bDQ%>U%1qx@E34Sb2bJm5$oFJTu_<WB?JKMX7vPS^5(PZg>P+pNMKjV%!nr!46V(NqUKSzf`}_|pNnp+G&jvx;7*<$G{9-=u&ykW=*eYa#zik@GGDUIl1JyJXu!I@@0Ibzo5zes;c{oo=fUky}rOB1SwiLGg-7I>;ZM{<?@tU?1G{NAtn_i#Zt&2fZ&j>}i6nybD>6nJ}HsuT!oYqP7ZPYcQ=&q)fo3Bbr;9FgZYlIgvpQllCA6JTxf=Xo?FWYuRTE?j~L^5s`63y3;AxTH@|c97JTK_CaWdtoi}BD2F9blPcg*yL5)y`11(VqbH*pd-0>>KtZ5xD#0@HlzYGR7*|o%A^~#nrqLm~ugT6#KGUE|4UL`HE_&h=9l$95RT4UhJipBXd%cOMQ#pK9rm|^Fh%SYa2^}R`n?{8+)>Fkz148nEOyU6lKn7ARR)L^24wMswH3caJOI9Ex*6K9MP{j+vG(_KBw)M4#LLlXt;&itd*(Fi^Tc}kqMKP-855^Bb?2^J%t%G<@$Di}oS8$NWQZihE&1t-qffLdx{@U)hgV>}oI^v+2R!=5mf!orX)G}|WVg4$aIEc?|@XvlNd?e3hx|8KEVM%ad;Kw0*cNws^?1#(69yEAegSa#dcZ;v=ubCiPv!VI3Z;9K&!Ck|PoMTXCL6j+?Vz|R&gY5;IOvA)1U+FIM+cLEh_mSZy`45AC^ovLJ5`bRK&^}-obn~$Ln}R5><pF6R$(zF7CWI7scxPS6_*cBjRGb1jnM#(~@0o*Y#<2@5cVaoEY<QSV$9H48URWS^9Aste9m^Ub_fv9-B3+c&L@jMy^t$uzaQyMA{Psk4oxg1H;{6wSFYT{*4=ml}ig&zXL(*NZE|X+`lefv5GukOd+b_neRa4zL-RY83*Ah20;%(QtT~!YcNj&V~p>$)}_2t8ZxRjBu88z{)ZPRSx2B9{iih{OiQJ*H~1asJy7eJcmeYopuysQ;D!R19Oih`#01(NEZJ!ms=OD<y`p1?zg!v0vX<qhF$T#9Q}_pbeJ3f`_*ibt@f$mv8f{iZE$`lbt8>6T06Qoz++%9)tB_eJHB5oNrbmp&BN^J*8B!vkoh<dX6fI7i+o&VH9(cy0sk0bg+YS#F8LYgc7`fYJrqE_@JBh|xj$ws8~#*_}y;*N5;S9y=QQbVcr-ejwWRib*YE*MOCNFc`jOc;p`rO-*>y#-a#5dO*-)VxAHZceRTuI+-hXGgOp12tpd?mV_P;xu;tMR`$A~-yi_L_l~l_*2vx+C9dSL9TDQiC*CT}1QBF9FmO3y?WmXqJXM5Z6krSR{@iQ4TfLpFRaQErsGJ_{$i!~SD^Mvjg;eEzh?10VyH%7_0$5onB71mlcQhL?D&JuPSDbwgO12EF7rNmdkH=ybo6o--sB;6r1di>N$3QY`OB_>j#<L##3roK&twJh+zca+bPI-QpN+R;bU41LdcH)4`^&laOh@65%teMM(n|z@WVlr3PUzAHM;+nXolwLViA+?B&$)e&WtHea8U^xt-Z?{(PgonX34%LkJi>dkG!Fpv)bjvQ?W+e}Z6#0QJf58j7%4?*}<6?7kb#0&UY6H28I!PjvcgckDVu86p74;xDw3Mm#-&fT&R)s}uOszv`Jx@lXTjI9sti`D?@=)k1dk?j4>2>plrcB+^y@VOFxJF#u*Nr31uMM<T4H}N+aMeKO<rDn#x71<^S;^{Z;*z-(mHgNcMZ_qkmBGuLoqZ}YG*e1JzSmz%<3sPoZRv%S_jYxc)sgcw^inSVLxnEOIFJ{qr!1&T-}MjVGx|U)b5N>~UmYkTD-}1GgVg#Zmzi&IOrQ^OTu47u7r^U9<+Fra`5TH9^@%r$s)6sJu60jzP#;w(5Ud97|0o!^i>)eqlP8qiS+2bx)h)lVocg0uXn9F^(qyGfUjIKZNy}R_wBaGc{Mq*6kfmpbG7;xdH=U!|pt!y8NDumlWG285Lo*<6IT!YWNdior*i8ww;PnZD4-ai7mKD)JV^U@Sh7#9O$#*1&aOHvCT_w~(d*Dyy#mSy&y9z*4JfV(4Uv^@;7q}^&cQT$fY7`@{P<;l}*V5@0Prz=OnG%gQb&{4)_RK3%cjRiZ!JEc_sr}bkrl{aPPjY%hMKAsrtYA0g', 'ce_install_config': 'z:c-rkfYjfL3a^LwYW|0pI>`{nasY<1EVJbRX-c=$?jwSEqN~?k(awuX20xSTO%u@K@)2|r}UZm`mvwKzfuof|o?w+2Wo}TWWS<mxM<Bcx#OeI-a#c8SwHO;ema(AfaX?!<UI(rzaRgwRyr`184Pvg{nj@7!<#aPYsJYJ_&IC__)x>RwY)#ds7Q{~^>RQWPZliQn{AXG<cnUrOc-KjaWQ`1G9-9hs#uNF{<^;Dkf2c3@M)hbO8n7Y>+m1pTjJuY;nszqFJlkZFTTU9`CQUdi*12AJ4Lw=`<{1LH#y18KzM>jVg;J2mw=H|5i<WT{EH#db|rSVil-8?Vg8<|q9r&W??Ww^{|Sd)~aLeBy0OwEgYseqPZ!=&G8=%$&*@;+IG>dooN0TB<QASz>Si9AZ~GH5*;Jtoxx${*t*Lq3c=&l?fsD4MUUb)ln3CCgP_R4UGZTQQL{lA>SBJTt#@TUu^PhA{(<Ow+h5ftONei^f2UPG{V36;}(GDbwf!e2%JOb2#Er7VE4^mO2zMiSiXuVVe6R^_Raz|9Skk@kqTnx;#2P{}F$ko<!$or&Mu)-{<c?oSz+^T}Ed|?~k$Mr}K-;=;-w1=%W5Sd5b^aAAkJuI66In0_lBm{O05Fr64(BI?jm<_zqfh;<QINCYQu%JYDE$mViKrl*<RQM1H3FE}m|pMzxf6TLBG~0k{IG0G#@BQdTgJP~z4GBmH@*SCu*;YL1H{FAkOZ2c<vj>AEt)ghCA6?)1THb(`lEh+n)?dU*?S!Y!sc8kz$HS8Z1MP(<sGGABTC&vbOD{avSrR)l&(aA|h@pW}3`>1P0|09NIZP$l|{79*^A#ky*S3S??@gqg`(Xj$d=Ity`GqpE~uon%QBMSiK%`B-6>Lug8hw2G6IJ_2>{Z|W@1G@w@4FvNChLd~&gz0!prgcjJ`d%~)%dSWPBFBtv1UFtHtkGjm$2R#Fz4>-E=P|cEQbw$|oThxZvz?ghpOq+G^4^)VXf|?Y#h&9(h5h)R0Hi2j!PpiDxOt3}31FrI@T;z{5UK&>iCk~P{<V0No9@4(3!$Dz+<YEhI5(2k%HuLfO3IFk+)H}rHA^aLs5e*IsBh-#K2ZTH1F<(j3>wp{caG^D|k-^(W)MktSz-UyVK_O@A36Yl21^<kdXBgu#XBe9)47MZW0xbcNTU-gg{tRL>O{zmuw(5Uqx`6}uhxXm1$g}n&G@B7Ou{W?MnJWVk<qu`k$d6F{!NnSI5605&ki(u<BqVRrBD~X;@4fly==>r&KKt?H>^ORJe)jI<$LOc?_s1UazzaekFj@J?Cjf0=(9F3M<YkEC4}p?6n?1xu*(yR#`KEgi1nM7^$BYZno`7W};A$=4cN-zkWruIDUCNm2E(2W}r4d05!BWY~1D)L^nRbAa+3=E}37~_371YZiI3R$Y!zo-IjH_NLv`7wRWfBhl$s(4NwEJXJX*gEZdX?(H5i?o=R2f*p=#vqFSqWBK=Fjr!da1LDC45W@I{8e>55x|{X-HEbfF8XCot|KwqUu0Bz$j6J7(`)G>1F8?sad>4;RdD2Xt&`LblQ42L@rS}Em4CPK2(TEcL$GD5I~|TT(3amYTu4gS|PRoVIWM~`U;DYY-WyO6;?5)3LVcP6bBzC-<kA2uE@431~)*99|1J2DuQ#nsdVY{s)ssQt8r14XnXp%-Y=i^{Fl$SxA5QG<GG~n@bA?>9fC$?OHft%bH&BsOyhRrd+Ta`@Gr2}D6wxoWeHZirE1zeRa`1f_71^KfUWK}>%Fn6<mBvUushy@Ho=Jj(zl1W)q*InrH$<^EomOlz-*eBA%|E{`bc6;jj6-)$TuVjc#7)Nkq@TM5s<ILVx@xNv0T8Bq*`puLN&$$n2V|G4uFqr4kKGeF^AK*gd+;<)+`6yD8c>gHL7p`tnu$gm-q*C!`4~Xmjy~`v)e0dH;+NA@kf?ZxB0x$?;Td#fgpW6jA{AM9s}tTmh3PLuWQ9d6|fA7%8Z2;Iu;-yGD_IlV3Qid<lr)P8V7=Lp{Mszsiy!Hm$jH(t<@zQ1Q2-i1n6u<D^@IO0?MfbNXyu(2WgvQZKkWoytoH$N4M*22J`4POm#emiGjvpAryzew%5Vc!Ru>+QybM`spDe0@Uc&T1azxVJMEP(?&gXYt2@J&T!YQygUNH)GU8QZH|Vg+-5JPWO0pTT0ELl8-K#aRHgN3%(STpPNS?$>!;y4oNU~}V3CPjbx|M3^D+K-)iY!SY7_h<LgQX)z$zu$LI|yT*%}NiB_A{d8wfa|CwfN(oU%h&HG8TCbWZbReV#Y))9sIA__@h@ZMT0<9F9EJ8IPTPwUV?Rvst9|sF6wG%nQ2r#FUVpee1w^p+R(tR(4%ef1qLx&R6($N^oV=9$djq|_6{4x9~XVd9m<+q?vyE~GWe#GMymtt#@$5InbIs;P*T3r1dTfx7VZrAX?KPfnP4;?L2u*1^U8IR(8&mEo!xb;S_M5sUDr}$_zzq#-WD+yo5r*XI(=wl>+C+uA91_CA`~tzrW<u27Ifzo$-ruXLGWH?nt9JA{AkDg29UH#p#>D7RpeO1WA(#W+!eBy_qZrpCNtX@W<$dU*N4`EqeYjLjK@9H;L$=1PqHnzS-DxJNp|mloq!n=Pi)omi*I6^n&S^hN9#lZsM(N#DtkzxbH3O&Xq6Caq}g{9_4;e55^w>Z-H?#>ArPx_u$2yXPt@QUk4|6C`OdM%99s<?233-gsnIb8*|-Vn&ggt{ou#BMn<gPDO#XR=zM^oNCK0;(Sssim8kg1F6PLe&b~Y@a$P}Y(izS&CkxMJO!X|=<Ca6A=l9#Nsj+-4gjgojCN;V1cc;#4!!tf5K*xG7^N_h9PaG;4qSG@g;<>T>((<AtN_woFF^zP*JxX*M|CjJ9L;o%nP9V+h=ZToCt;r9pUn*%*qdg^V7k34!ANgYixt}q&b6g!%e!cXNMc6V6(XAWDbCkD7Rh+rSfAN8y=1GFAUtZ>&6J{oOT9}KCPqaoR8gx;LCp8R`Mjjr~>G07pnc5C2q-`5$O>|tmV<Bh15s)N#ME?en~${qK3Eyj%RKQ7MCoYLUidk)NqU%+?p|JwZzq}`1YVkhkXor>R$_wPc_1A0)|T@_52LB)T)a&9okXz0_gRLx$8)m<IEjEj3+L@8!nls*3ZeaiR?)=`n?xEdQVfstBHSLngTx*hQW^a~$AQ;!q`{Ag-^W`Kv~tMx5xCku~Qfi6OvK_2Dd6E=v;XqA`AXFs6H1U8nS6pCjMVVWM0m=PtWsFxgxi-&hf6+M7Py-m`j+Aw7vsQh$2gUNL1v*21pvfJ(%Byz(8iNs4h1qtPfCYiEH4(w^tWB0Ds-MM;qsWuvNx<Y4)@XR_Jf|Rr0ba*S`6RE&zwiF1BfC!$`G0cLRwwYwWhfLi1q}~vQ>sfwFbOcr+`H#7a%=8>YW4Qu4vZ@T9u;G?xnVPy2EKF@pZ+BVh>>(nZ*Xslwh{ZZC(Ax1X8#<~Y=w_T1@)@DC!!ezhmmF(x1Fh2h>eaOk*qAK<A#(hN-QcKjy$(om5*U=cRaS-D&;iol-uiG?aZ&OXA(02@8W?Mjs@(1A+2#Wv<5ND5wBb8oxWjZENV>rRg)IK4L?+pTE~?*)JT}^gNi@pu_oA;>$qp7$F<w=~(|f2GAiR8V1(^a#Om1Im69zEaS9(FQ?<@gFx7K+-4P*be47zRdcZbw)*|vSM?t1Tf@Lq04_Ns(?tyc$nmQ>~MCN!LT*%g^-zS<nbWkQxhH`WNI`>=kG3p^EfG9DUA9ox7%*l6{cE~_E+8<Uw#oMRKzt3&Ic=HZZ3_y~7wA&oh$r*?uvV^?Zr^TpU^D+|l!O&Q0p=}B!vFeuOjrnQ2B2W-`dCDaktGH4G#LMmW7M<ztfC##5qNH*dN-G;_RTXQ4+fpwT;9GU2!l{hp2BJ4)e--YP3XaF9JLN;R9rdf^KS{W=$60lZ7ffZhpPC#v)grMke!NLG@vw_d!a+JyEgB!48n}BN-*^~_)&|dkn;W$U6rRy$(f+mH;VV0n#xLu=wpg`OfU<fYo7Yw<C!f2IHMY)LQRaD+5X<9~7=WU%>lcOX0P&PwqPAe4S;WQ&W!Q|@-Ejxdg{nnRD(>2JNnQwnRx%}z;(<NuUjhv<GhWQ-t7#W(5cf**ycIPrtFDw@Y-)AyEQ-hKM?Ik!E?K7d9$r`nVTyW;7WTR2`rD~jBMOjk1r22vXxO&wjHd4j2k{hL|<SRzzT0&2<<cMa{NpAH#Prf8Q-&_p9tP6D-qeGXE;FPBLSb#cIIxf-#Dga{1*}7=JPgGupHchgTF-atl#*o6H3|Z98gZZ{77qa>fWsQ+(+mi&l9n8&b0PzHZ*AIdcBiC*MOe@Kw5m5VKtiVRRgHK8@5(#OfC!>b|o6wpT7g{S-oc(j_qTur=GsF71$oCeAifp+<rIVXy=tAOcOTOFZSKF5Z$23)p2e!i^HiYcTYvfLhg_TWz>kbCu$gC*`6wEcWnlrN5uZbjkGIpc20*X(-{9#;L^;V9xlHV+jDJGiRH<AyV&CKp=5}&1*KS!JpN$b3wBy9b(Hm86?6QtRiey)ZODsWx7MiQ;du@1>_f)@raxD4T<;_(MFsilw(>;dRO3JOt{x4$D3IB+6H)VTIvG=`TK$z781@S4GBL*az~)S;G%%>i$Wxie@6Eh}x(zl4I(b7*qHKZEJR!CnHt9eu>J!OZEva<Ub(`&Ja|)JdBciuTHR|DZnfNTM?ylErT|jBd!JZT~dTw6W|o82ayGnA5a%oZ%_3;YH(BSRbofkvJ2IlRY)+*n+OZeJHiBiQWxh*orYb!23>>eR*4ygk&vp_k=y1t3%Bj&QOcnM|fs0k;U)Q%sRT0PGr@3Bd4gZw3%3BK?nQNf*h8Aqtu|@Q~Yq6TtELPpNqZ1Qr5_%b6NR?>2x)#_!x|9!rUQprKe{gW;tRR{Tf^)*6l#z>G~kp=^!krn+?c+gE-q77B2j@<gj68ZFgf1v(_pn{KqJyQueB{PbHDXkGI-35uOanRSdJ@8uMdw9smQ!;Bietu%6%Ks}0ChW<0gFhnOE=W>-1gk^{ix$x#*;Ti^XG6<c6p;dO3oF;7jqiDM4;xNTf6o0+nZTld9k`RzJ(+A`d^9HYvC1G$so7xb&WFZIF<qOu44ru!ps)SKg4v9{<QS4R)JhJ&VdD;Q@;z<Mxk!QScjcs>^68KEh0!~oYy8*{@`WYvC;XXs0afIjGF`Wjr=?+a0xW#5@9WFx0~yJF%sJulAS>T~W@)7>GL4u1S}^zkh@3A|Tc4?eu~7%g<1hVi<}zXH$Er^|CdcKR;*>G<f>#nfFBwIgcK@znNE^*f@>-fk_YC%%8_d1Lo9zHLjBQ7UpEtqB}ledI3a#kA#vW4#y$#*26{lHgt|8AL~WVeKOeYScE2+s3t1Z#2T<O%2H|GIQ-kh@(@zCn21ct{&*{ovW;o--6KGO=$Ww8>|q=CUOL8L#NK<Kp-!;1Qo5loU?B@^(~&~kI3!Q8I<dwFzp;m$ClAWTxYFZT%1O4jz3;<q71GM+qBj4<MDreI=;BPh~6AUfBAIwc2D!O^S8&*@qb@_Ji-o$;$mm}Pd`UzN0%o*A4iv`+|ql^w@C3y{2B+=H4kWnI$lofz2(|g_)vgBU+3ZwM`v=knjHyh0WIK*7GXTs)#jkkv-K2T6Ol<Hn*mNdYzhJ<oUL*L+OL}FqIe;Df>e(27IaceS(~hIIR4x-9!s0bK6$FI*$x>Q!Ip!CHZylj&kamqWbDMTw76F|O~Qj0I24c<qozW76?&OJXujm?e=q&M54Q4*3K++KCbMiAS5thLg*|#@JqnK;vxca#T#c6_C^>0{ww|$ZboVVdas=8y3~i5nYmAzG*H*wCmJ_?_Vxq9KGrh>{7I*igtk6cM`aI_^Gb%ZOJ=vi-j;ZI0+SiO5SMDswXB#4z<7QGCIe?%47C~P$MO+2e{-3mi3HDhY!84J+y;;1?1YGkR1Nyqw`1}Gr#em$xWGMKiru23OS_JemhDV-lpK5|_Q=41={chmx_Z~X^5iaW~asLm9$IwdIBQsY+{jNJpgQ+n7;z4}Blkl^*xwD*`L~|-E>OCsnGdJ7_Cz*b1M}3V~aanp>xlWxg(+Ex)x`@-B*AGBehMqpK_gL$o?3z;(979X4M-PC&i>B7T*^j}EdG^BVI-Cq`SDyNlLI#Du=1JyL-r#J#T$N4`q37xxcDk-pDq7vlxfK~H{#-C38#fQ?FcW4ZwBNRYUHh*TeM3b;(YZJI5_1kY^945|R8;ubSAx;D3^O82d>UiJJN`i8bTe;S@z!rMxK+JbHIl%;CjI@%xqrMTNt)uytpw>8$d9%jCUT?T1h{@CKxz}YyE)#&mo44+m*b<burmEfQv&1pMUq~-S47x<9jE<IQBb0+_e%l&aVkt>QUNabf)K!BSYkL<TJ3tlqJFBvwr;#vaZo0Abn{LQr9>NW4>Mwy_xPR+f0Pr>Xr@=AqWpeh&h-M_vo|bWyCm8mdN!lC^(HMP<FIpo?9nWDK^d)Ar7kMI#fN2M_WT=Ul8<1xXV~Yw-hqEY5ka48$25n5Q_5vn2LM;`2ICy2FC`|sPk#{mD2Og|+nx|mA_9X3j9j9znZnUvM6DAyxw@A7pgqFgN$fHj=PMpA_(r*HyDrSOk~N>1!T6Gyi(TsaG8elyw%wP1Y*I_@iiR(qv$pKY<TzV|NO8SS@b*i2Y4U1@eKaGmk7-afzn{TRt^skOY;;_A2$k3#7DZ{~m;g};DkHE6lDkY2=7ALmdP{i~Leti>sXm0n#0G&I`tz9gCyK0KQY}6MM4)YE8h*Jt%c5Yv!cg@@j&w}=6(PeTcTH|1EesYc51WzW?#-HszKumycXm@Nhx#r+Y14&`xp(zML*JrBK*ZY11<&L}%?O*m&fwYZ6OaT53vOY<xM$mss+=_^kl0RO=D-{`!b6QQdwgZoEn>{UZ{v=p)UH&U3WpV(hMC=IpQ-<odOdbp5|KpjiZqQo!_BwUOryq;|H@;_(N+Q_Qg!W__}Hw6o5XQ;lL%B^Q4@ZK=2Z(hx1P{itJyjviTl{aoQ4e#6oC))ja7r)d%8PzCcP%vKCJF~Q*SukFMpJm9elIh45pX_m?7dj$MRi?C5^T=lVLdfA>c<d&3R?S@liamT#exPLbucK$ccZ=>n41dC7TQb`DmzMho&hed56*w>m<}$juhxjJ_r@-%uoe~yk(3lp`92Fdk!1z{5CE|YgQYX5q$S@33dz4B)w4^s*f}hehd=^2?sth-Qf_%#=GF@q^o*OI!vOaNkkHdZmUl{Csd0Y1nxog)ntne4Yx)9C>In5{Su=($8kLBrXo)IX{K2bceHVi^<+kSbXTmAzAWAx=ZIyG%jOA9N+^LH6n&#?jB+}g4X!v&&Ti)`ezx*jB2314gxmeq_fYly^>)G^WKzMW^7)&sF(?Qmgob#;CTrkw9ViY8DLzzB^2>UlY7cGTsE=3O8MEoXT{iV;gt6K`Jp<evrUBTJ;0u3D2k2tJF(8d}2b<&;clVuI!o927lhp6p#*DI)CDof)H0n-Mb9TOXa=3$+-+O!b1Xek-h%eN3mN#oMS=I9R0yUgS(w-2AifYnT#?P49kqN!lfbFXgF6><s(*r|ZkZ>UktMlf{d~WhK^TvecT#pK80JR2>uip|QgWhU>36~o<b7=RBJrlW1?$CfckbTH$97&a|x{WR;cy?;z=cfc&$p!lzx;1s|p6!)Gq2Tq%2xNzkHuXs|`s#h83(i90``L|A{V-M=Ot$9N;_Uv10Tg2~v>u;E4PE~x1EBpFHK%gf54Vl`pzXNvysel9a6Hd4+N-YoJO$$k4*Kl1GhdW2O!VO!yy*;`t5}RP3ZEfc2!8E!gi2d@UBC9hi0V0!Ri+veacExeS5;0}-Q(=5QHQV&)cF9|C+M|BhCe~it#ip@!`XN{X_^(A12ATkk6vDNZ~%RfKD;3ov<NiM<uBG%lJ2Az+4LnIA_f^E(yGw9o~`<Bm&^GtJEzNl4~b3e?h@ZX;}QIsPBn-bx%ln>LIB@1h;WlZSA*(#l^(&kt;BrpzSmCI;@pPqr*qs&WI)gpvuaOXs^^tVzt8k5qCe=o!XO+jmWIFeVt&Q1KLf<5&{LhPD!*m@;|444=LH<@m5!$iMUIWa2CS0|@28@4$MT{)004OSzB&I-9uhQXlQfmUsd%Jo^PPuiZ1m;}^nP=(_h<lG^d4%H0SK<r>F6Qu%}*8dcW-E<u9ji|^eDdoun+XJKH84{7tb_0lm'}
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
  "process or native extension DLL (.pyd / cygrpc / chromadb in a uv tool "
  "venv). Install signed python.org CPython 3.14 from "
  "https://www.python.org/downloads/windows/, set "
  "UV_PYTHON_PREFERENCE=only-system, or use stdlib sqlite_exact fallback "
  "(--without-mempalace / -WithoutMempalace), then rerun the same install "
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

