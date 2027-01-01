from __future__ import annotations
def preflight_windows_sac_native_extensions(
 *,
 sac_enforced: bool | None = None,
 runner=None,
 python_executable: str | None = None,
) -> dict[str, object]:
 """Preflight Windows Smart App Control / WDAC native extension (.pyd / cygrpc) readiness (#1552)."""
 enforced = windows_app_control_enforced() if sac_enforced is None else bool(sac_enforced)
 if not enforced:
  return {"ok": True, "sacEnforced": False, "nativeExtensionsBlocked": False, "useStdlibSqliteExact": False}
 blocked = False
 detail = "Windows Smart App Control / WDAC enforced; unsigned native .pyd extensions (cygrpc/chromadb) may be blocked"
 if python_executable and runner is not None:
  try:
   proc = runner(
    [python_executable, "-c", "import importlib.util; __import__('grpc._cython.cygrpc') if importlib.util.find_spec('grpc') else None"],
    capture_output=True, text=True, check=False, timeout=15,
   )
   blob = f"{getattr(proc, 'stdout', '') or ''}\n{getattr(proc, 'stderr', '') or ''}"
   if getattr(proc, "returncode", 0) != 0 and _text_is_app_control_block(blob):
    blocked = True
    detail = "Windows Smart App Control blocked unsigned native extension DLL (cygrpc/.pyd)"
  except (OSError, subprocess.SubprocessError) as exc:
   if _command_is_app_control_block(exc):
    blocked = True
    detail = "Windows Smart App Control blocked unsigned native extension DLL (cygrpc/.pyd)"
 return {
  "ok": not blocked,
  "sacEnforced": True,
  "nativeExtensionsBlocked": blocked,
  "useStdlibSqliteExact": blocked,
  "code": "CE-OS-APP-CONTROL-BLOCKED" if blocked else None,
  "detail": detail,
  "fixNext": APP_CONTROL_FIX_NEXT,
 }
def _probe_mempalace_native_dll_ok(
 python: str, runner, environment: dict[str, str]
) -> bool:
 """Detect Windows SAC/WDAC DLL load block on mempalace native extensions (cygrpc/chromadb) (#1552)."""
 try:
  proc = runner(
   [python, "-c", "import importlib.util; __import__('grpc._cython.cygrpc') if importlib.util.find_spec('grpc') else None"],
   capture_output=True, text=True, check=False, timeout=30, env=environment,
  )
 except (OSError, subprocess.SubprocessError) as exc:
  return not _command_is_app_control_block(exc)
 if getattr(proc, "returncode", 0) == 0:
  return True
 blob = f"{getattr(proc, 'stdout', '') or ''}\n{getattr(proc, 'stderr', '') or ''}"
 return not _text_is_app_control_block(blob)
def _text_is_app_control_block(text: str) -> bool:
 low = str(text or "").casefold()
 return any(
  marker in low
  for marker in (
   "application control policy has blocked",
   "app control policy has blocked",
   "smart app control",
   "winerror 4551",
   "0x800711c7",
  )
 )
def _is_mempalace_command(command: list[str], commands: dict[str, str] | None = None) -> bool:
 if not command:
  return False
 head = str(command[0])
 if commands and commands.get("mempalace") and head == str(commands["mempalace"]):
  return True
 return Path(head).name.casefold() in {"mempalace", "mempalace.exe", "mempalace.cmd"} or (
  len(command) >= 3 and command[1] == "-m" and "mempalace" in str(command[2]).casefold()
 )
def _mark_mempalace_sac_degraded(project: Path, local: dict[str, dict[str, object]]) -> None:
 ensure_mempalace_exact_target(project)
 record = local.setdefault("mempalace", {})
 record["status"] = "degraded"
 record["healthy"] = False
 record["taskImpact"] = "advisory"
 record["classification"] = "degraded-policy-blocked"
 record["sacFallbackExhausted"] = True
 record["fallback"] = "sqlite_exact-stdlib"
 record["code"] = "CE-OS-APP-CONTROL-BLOCKED"
 record["fixNext"] = APP_CONTROL_FIX_NEXT
 _stderr_note(
  "chaos-engine: CE-OS-APP-CONTROL-BLOCKED during mempalace setup (unsigned native DLL such as cygrpc); "
  "initialized stdlib sqlite_exact fallback so core installation can continue."
 )
def _run_mempalace_mine_with_sac_fallback(
 project: Path,
 command: list[str],
 *,
 runner,
 environment: dict[str, str],
 local: dict[str, dict[str, object]],
) -> bool:
 try:
  _run_transient_mempalace_mine(command, project, runner=runner, extra_environment=environment)
  return False
 except (_AccountCommandError, OSError) as error:
  if not _command_is_app_control_block(error):
   raise
  _mark_mempalace_sac_degraded(project, local)
  return True
def _run_mempalace_setup_with_sac_fallback(
 project: Path,
 command: list[str],
 *,
 commands: dict[str, str] | None = None,
 runner,
 environment: dict[str, str],
 stdin,
 local: dict[str, dict[str, object]],
) -> bool:
 """Run project setup command; on Windows SAC native DLL block for mempalace (e.g. cygrpc), fall back to stdlib sqlite_exact (#1552)."""
 is_mp = _is_mempalace_command(command, commands)
 if is_mp and local.get("mempalace", {}).get("sacFallbackExhausted"):
  return True
 if is_mp and windows_app_control_enforced():
  mp_py = _mempalace_tool_python(command[0]) if command else None
  pre = preflight_windows_sac_native_extensions(sac_enforced=True, runner=runner, python_executable=mp_py)
  if pre.get("nativeExtensionsBlocked"):
   _mark_mempalace_sac_degraded(project, local)
   return True
 try:
  _run_project_setup_command(
   command,
   project,
   runner=runner,
   extra_environment=environment,
   stdin=stdin,
   host_probes=account_host_probes(local),
  )
  return False
 except (_AccountCommandError, OSError) as error:
  if not is_mp or not _command_is_app_control_block(error):
   raise
  _mark_mempalace_sac_degraded(project, local)
  return True
def remove(
 runtime: Path,
 specification: dict[str, object],
 removal_path: Path | None = None,
 already_locked: bool = False,
) -> None:
 runtime = runtime.absolute()
 removing = removal_path or runtime.with_name(f"{runtime.name}.removing")
 with (nullcontext() if already_locked else runtime_lock(runtime)):
  if is_link_or_reparse(runtime) or is_link_or_reparse(removing):
   raise ValueError("dependency removal path is a link or reparse point")
  if removal_path is None and runtime.exists() and removing.exists():
   raise ValueError(f"dependency removal collision: {removing}")
  if removal_path is None and runtime.exists():
   receipt = read_receipt(runtime)
   verify_receipt(runtime, receipt, specification)
   runtime.replace(removing)
  elif not removing.exists():
   return
  if not any(removing.iterdir()):
   removing.rmdir()
   return
  receipt = read_receipt(removing)
  if removal_path is not None or not runtime.exists():
   verify_receipt_integrity(receipt)
  else:
   verify_receipt(removing, receipt, specification)
  ownership = normalized_ownership_record(receipt["ownership"])
  files = ownership.get("files") if isinstance(ownership, dict) else None
  directories = ownership.get("directories") if isinstance(ownership, dict) else None
  links = ownership.get("links", []) if isinstance(ownership, dict) else None
  if (
   not isinstance(files, dict)
   or not isinstance(directories, list)
   or not valid_link_records(links)
  ):
   raise ValueError("dependency removal ownership record is invalid")
  expected_links = {item["path"]: item["target"] for item in links}
  entries = runtime_entries(removing)
  present_links = {
   path.relative_to(removing).as_posix(): os.readlink(path)
   for path in entries
   if path.is_symlink()
  }
  if not set(present_links) <= set(expected_links) or any(
   expected_links[path] != target for path, target in present_links.items()
  ):
   raise ValueError("dependency removal link ownership drift detected")
  present = {
   path.relative_to(removing).as_posix()
   for path in entries
   if not is_link_or_reparse(path) and path.is_file()
  }
  generated_files = {
   relative for relative in present if is_generated_python_cache(relative)
  }
  allowed = set(files) | generated_files | {RECEIPT_NAME}
  if not present <= allowed:
   raise ValueError("dependency removal contains an unowned file")
  for relative in sorted(present - {RECEIPT_NAME}):
   path = removing / relative
   if relative not in generated_files and sha256(path) != files[relative]:
    raise ValueError("dependency removal ownership drift detected")
   path.unlink()
  for relative in sorted(present_links):
   (removing / relative).unlink()
  present_directories = {
   path.relative_to(removing).as_posix()
   for path in entries
   if not is_link_or_reparse(path) and path.is_dir()
  }
  expected_directories = set(directories) | {
   relative
   for relative in present_directories
   if is_generated_python_cache(relative, directory=True)
  }
  if not present_directories <= expected_directories:
   raise ValueError("dependency removal directory ownership drift detected")
  for directory in sorted(
   (
    path
    for path in entries
    if not is_link_or_reparse(path) and path.is_dir()
   ),
   key=lambda path: len(path.parts),
   reverse=True,
  ):
   directory.rmdir()
  (removing / RECEIPT_NAME).unlink()
  removing.rmdir()
def prepare_remove(runtime: Path, specification: dict[str, object]) -> Path:
 runtime = runtime.absolute()
 removing = runtime.with_name(f"{runtime.name}.removing")
 with runtime_lock(runtime):
  if is_link_or_reparse(runtime) or is_link_or_reparse(removing):
   raise ValueError("dependency removal path is a link or reparse point")
  if removing.exists():
   raise ValueError(f"dependency removal collision: {removing}")
  verify_receipt(runtime, read_receipt(runtime), specification)
  runtime.replace(removing)
 return removing
def cancel_remove(runtime: Path) -> None:
 runtime = runtime.absolute()
 removing = runtime.with_name(f"{runtime.name}.removing")
 with runtime_lock(runtime):
  if runtime.exists() or not removing.exists():
   raise ValueError("dependency removal cannot be cancelled")
  verify_receipt(removing, read_receipt(removing))
  removing.replace(runtime)
def finalize_remove(runtime: Path, specification: dict[str, object]) -> None:
 removing = runtime.absolute().with_name(f"{runtime.name}.removing")
 remove(runtime, specification, removal_path=removing)
def parser() -> argparse.ArgumentParser:
 result = argparse.ArgumentParser(description=__doc__)
 result.add_argument("command", choices=("doctor", "repair", "upgrade"))
 result.add_argument("--runtime", required=True, type=Path)
 result.add_argument(
  "--specification", type=Path, default=_specification_path()
 )
 return result
def main() -> int:
 args = parser().parse_args()
 try:
  if args.command == "doctor":
   with runtime_lock(args.runtime.absolute()):
    result = doctor(
     args.runtime,
     specification=load_specification(args.specification),
    )
  else:
   result = repair(
    args.runtime,
    load_specification(args.specification),
    force=args.command == "upgrade",
   )
 except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
  print(str(error), file=sys.stderr)
  return 1
 print(json.dumps(result, sort_keys=True))
 return 0
if __name__ == "__main__":
 if sys.argv[1:2] == [MEMPALACE_INDEX_SUBCOMMAND]:
  raise SystemExit(mempalace_index_entry(sys.argv[1:]))
 raise SystemExit(main())
