"""Status surface for the brain node. A later argv wire calls this main."""
from __future__ import annotations
import importlib.util
import json
import os
import re
import stat
import sys
from pathlib import Path
def _ce_load_module(module_name: str, path, *, cache: bool = False, check_mtime: bool = False):
 try:
  from hooks import _part_loader
 except ImportError:
  _r = str(Path(__file__).resolve().parents[1])
  if _r not in sys.path:
   sys.path.insert(0, _r)
  from hooks import _part_loader
 return _part_loader.load_module(module_name, path, cache=cache, check_mtime=check_mtime)
def _resolve_project_dir(explicit: Path | None = None) -> Path:
 if explicit is not None:
  return Path(explicit).expanduser().resolve()
 env_proj = os.environ.get("CHAOS_ENGINE_PROJECT_DIR", "").strip()
 if env_proj:
  cand = Path(env_proj).expanduser().resolve()
  if cand.is_dir():
   return cand
 cwd = Path.cwd().resolve()
 for cand in (cwd, *cwd.parents):
  if (cand / ".chaos-engine").is_dir() or (cand / ".git").exists() or (cand / "harness" / "tool.py").is_file():
   return cand
 return cwd
def state_path_command(argv: list[str] | None = None) -> int:
 """Print the resolved workspace state directory (`tool.py state-path`)."""
 import json
 args = list(argv or ())
 if any(a in {"-h", "--help"} for a in args):
  print("usage: tool.py state-path [--project DIR] [--json]")
  return 0
 explicit: Path | None = None
 want_json = False
 i = 0
 while i < len(args):
  a = args[i]
  if a == "--json":
   want_json = True
  elif a == "--project" and i + 1 < len(args):
   i += 1
   explicit = Path(args[i])
  elif a.startswith("--project="):
   explicit = Path(a.split("=", 1)[1])
  else:
   print("usage: tool.py state-path [--project DIR] [--json]", file=sys.stderr)
   return 2
  i += 1
 project = _resolve_project_dir(explicit)
 try:
  from runtime.user_paths import is_user_scoped_workspace, workspace_state_dir
  resolved = workspace_state_dir(project)
  user_scoped = is_user_scoped_workspace(project)
 except ImportError:
  resolved = project / ".chaos-engine-state"
  user_scoped = False
 if want_json:
  print(json.dumps({"project": str(project), "state_path": str(resolved), "user_scoped": user_scoped}, sort_keys=True))
 else:
  print(str(resolved))
 return 0
def catalog_command(argv: list[str] | None = None) -> int:
 """Render the zero-LLM skill/route catalog directly from `harness-index.json`."""
 import json
 args = list(argv or ())
 if any(a in {"-h", "--help"} for a in args):
  print("usage: tool.py brain catalog [--kind K] [--family F] [--filter TEXT] [--project DIR] [--json] [QUERY...]")
  return 0
 kind = ""
 family = ""
 filter_text = ""
 limit = 0
 explicit: Path | None = None
 want_json = False
 positional: list[str] = []
 i = 0
 while i < len(args):
  a = args[i]
  if a == "--json":
   want_json = True
  elif a == "--limit" and i + 1 < len(args):
   i += 1
   try: limit = int(args[i])
   except ValueError: return 2
  elif a.startswith("--limit="):
   try: limit = int(a.split("=", 1)[1])
   except ValueError: return 2
  elif a == "--kind" and i + 1 < len(args):
   i += 1
   kind = args[i]
  elif a.startswith("--kind="):
   kind = a.split("=", 1)[1]
  elif a == "--family" and i + 1 < len(args):
   i += 1
   family = args[i]
  elif a.startswith("--family="):
   family = a.split("=", 1)[1]
  elif a == "--filter" and i + 1 < len(args):
   i += 1
   filter_text = args[i]
  elif a.startswith("--filter="):
   filter_text = a.split("=", 1)[1]
  elif a == "--project" and i + 1 < len(args):
   i += 1
   explicit = Path(args[i])
  elif a.startswith("--project="):
   explicit = Path(a.split("=", 1)[1])
  elif a.startswith("-"):
   print("usage: tool.py brain catalog [--kind K] [--family F] [--filter TEXT] [--project DIR] [--json] [QUERY...]", file=sys.stderr)
   return 2
  else:
   positional.append(a)
  i += 1
 from runtime.harness_index import filter_catalog_entries, load_index, render_brain_catalog
 from runtime.repo_layout import harness_root
 proj_dir = _resolve_project_dir(explicit)
 tree = harness_root(proj_dir)
 index = load_index(tree)
 custom_skills: list[dict[str, object]] = []
 try:
  from runtime.project_skill_scanner import load_custom_skills_index
  custom_skills = load_custom_skills_index(proj_dir)
 except Exception:
  custom_skills = []
 query = " ".join([filter_text, *positional]).strip()
 eff_limit = limit if limit > 0 else (3 if query else 0)
 if want_json:
  entries = filter_catalog_entries(index, kind=kind, family=family, query=query)
  if eff_limit:
   entries = entries[:eff_limit]
  out_doc: dict[str, object] = {"schemaVersion": index.get("schemaVersion", 1), "entries": entries, "references_count": len(index.get("references") or [])}
  if custom_skills:
   if query:
    ql = query.casefold()
    matched_custom = [s for s in custom_skills if ql in str(s.get("name", "")).casefold() or ql in str(s.get("summary", "")).casefold() or ql in str(s.get("path", "")).casefold()]
   else:
    matched_custom = custom_skills
   out_doc["custom_skills"] = matched_custom
  print(json.dumps(out_doc, sort_keys=True))
  return 0
 rendered = render_brain_catalog(index, kind=kind, family=family, query=query)
 if eff_limit and rendered:
  rlines = rendered.splitlines(keepends=True)
  print("".join(rlines[:eff_limit + 4]), end="")
 else:
  print(rendered, end="")
 return 0
def main(argv: list[str] | None = None, *, home: Path | None = None) -> int:
 """Unified ChaosBrain CLI: retrieve, explain, skill, catalog, build, impact, explore, status, map, kg-query, kg-add, tunnel."""
 args = list(sys.argv[1:] if argv is None else argv)
 cmd, rest = (args[0], args[1:]) if args else ("status", [])
 if cmd == "status":
  import contextlib, io, json
  from pathlib import Path
  usage = "usage: tool.py brain status [--project DIR] [--json]"
  explicit, want_json, i = None, False, 0
  if any(a in {"-h", "--help"} for a in rest):
   print(usage); return 0
  while i < len(rest):
   a = rest[i]
   if a == "--json": want_json = True
   elif a == "--project" and i + 1 < len(rest) and rest[i + 1].strip() and not rest[i + 1].startswith("-"):
    i += 1; explicit = Path(rest[i])
   elif a.startswith("--project="):
    raw = a.split("=", 1)[1]
    if not raw.strip() or raw.startswith("-"): print(usage, file=sys.stderr); return 2
    explicit = Path(raw)
   else: print(usage, file=sys.stderr); return 2
   i += 1
  from runtime.stores import brain_status
  if want_json:
   with contextlib.redirect_stdout(io.StringIO()): word = brain_status(home=home)
   print(json.dumps({"project": str(_resolve_project_dir(explicit)), "status": word}, sort_keys=True))
  else:
   word = brain_status(home=home)
  return 1 if word == "error" else 0
 if cmd in {"-h", "--help"}:
  print(
   "usage: tool.py brain {retrieve|explain|skill|catalog|build|impact|explore|status|map|kg-query|kg-add|tunnel} [args...]",
   file=sys.stderr,
  )
  return 0
 if cmd == "state-path":
  return state_path_command(rest)
 if cmd == "catalog":
  return catalog_command(rest)
 if cmd == "skill":
  from runtime.skill_brain_index import main_brain_skill
  return main_brain_skill(rest)
 if cmd == "skill-eval":
  import json
  from pathlib import Path
  from runtime.skill_eval import main_skill_eval
  from runtime.skill_eval_5d import score_pair
  if rest[:1] == ["--5d"]:
   if len(rest) < 2: return 2
   report = score_pair(json.loads(Path(rest[1]).read_text(encoding="utf-8")))
   print(json.dumps(report))
   return 0 if report.get("ok") else 1
  return main_skill_eval(rest)
 if cmd == "skill-impact":
  import json
  from runtime.skill_federation import skill_impact
  anchor = rest[0] if rest else ""
  print(json.dumps({"anchor": anchor, "skills": skill_impact(anchor, rest[1:])}))
  return 0
 if cmd == "skill-card":
  import json
  from pathlib import Path
  from runtime.skill_eval_5d import write_card
  if not rest: return 2
  meta = json.loads(Path(rest[0]).read_text(encoding="utf-8"))
  write_card(Path(rest[1] if len(rest) > 1 else "skill-card.json"), meta)
  return 0
 if cmd == "explore" and rest[:1] == ["--benchmark"]:
  import json
  from pathlib import Path
  from runtime.review_backtest import review_backtest
  repo = Path(rest[1]) if len(rest) > 1 else Path(os.getcwd())
  commits = rest[2:]
  print(json.dumps(review_backtest(repo, commits)))
  return 0
 if cmd == "explore" and rest[:1] == ["--overlay"]:
  import json
  from pathlib import Path
  from runtime.dirty_graph_overlay import overlay_dirty
  if len(rest) < 4: return 2
  idx_sha = rest[4] if len(rest) > 4 else ""
  print(json.dumps(overlay_dirty(Path(rest[1]), Path(rest[2]), Path(rest[3]), indexed_sha=idx_sha)))
  return 0
 if cmd == "explore" and rest[:1] == ["--db"]:
  from pathlib import Path
  from runtime.codegraph_wal import graph_slice
  if len(rest) < 3: return 2
  print(graph_slice(" ".join(rest[2:]), Path(os.getcwd()), db_path=Path(rest[1])))
  return 0
 if cmd == "explore" and rest and not rest[0].startswith("-") and rest[0] not in {"add", "lint", "sync", "export", "promote", "crawl", "inventory", "eval", "census"}:
  from pathlib import Path
  from runtime.codegraph_wal import graph_slice
  print(graph_slice(" ".join(rest), Path(os.getcwd())))
  return 0
 if cmd == "explore" and rest[:1] == ["--graph"]:
  import json
  from pathlib import Path
  from runtime.codegraph_wal import open_graph, outward_callers
  if len(rest) < 3: return 2
  con = open_graph(Path(rest[1]))
  print(json.dumps({"callers": outward_callers(con, int(rest[2]))}))
  return 0
 if cmd=="ecr-merge":
  import json;from runtime.atomic_io import read_regular_file;from runtime.ecr_witness import merge_persona_findings;c=4<<20
  try:
   b=read_regular_file(rest[0],c)if rest else sys.stdin.buffer.read(c+1)
   if len(b)>c:raise ValueError(">4MiB")
   d=json.loads(b.decode()or"{}")
  except(OSError,UnicodeDecodeError,ValueError)as e:print(json.dumps({"error":str(e)}));return 1
  tr=d.get("traces",[])if isinstance(d,dict)else None
  if not(isinstance(d,dict)and isinstance(d.get("reports"),list)and isinstance(tr,list)and all(isinstance(t,dict)for t in tr)):print(json.dumps({"error":"bad"}));return 1
  print(json.dumps(merge_persona_findings(d["reports"],tr)));return 0
 if cmd == "retrieve":
  if "--store=skills" in rest or any(rest[i] == "--store" and i + 1 < len(rest) and rest[i + 1] == "skills" for i in range(len(rest))):
   from runtime.skill_brain_index import main_retrieve_skills
   return main_retrieve_skills(rest)
  from runtime.retrieve import main as retrieve_main
  return int(retrieve_main(rest))
 if cmd == "explore":
  from runtime.explore import main as explore_main
  return int(explore_main(rest))
 if cmd == "build":
  from runtime.domain_vault import main as vault_main
  build_sub = rest[:1]
  if build_sub and build_sub[0] in {"build-kb", "build-product-kb", "build-business-kb", "build-technology-kb", "build-dsl", "-h", "--help"}:
   return int(vault_main(rest if build_sub[0] not in {"-h", "--help"} else ["build-kb", *rest]))
  return int(vault_main(["build-kb", *rest]))
 if cmd == "impact":
  from runtime.domain_vault import main as vault_main
  return int(vault_main(["impact", *rest]))
 from runtime.brain_bridge import main as bridge_main
 return bridge_main(args)
def _split_entry_flags(arguments: list[str]) -> tuple[list[str], str, bool, bool, bool]:
 cleaned: list[str] = []
 session_id = ""
 direct = False
 orchestrated = False
 contract = False
 index = 0
 while index < len(arguments):
  arg = arguments[index]
  if arg == "--session-id" and index + 1 < len(arguments):
   index += 1
   session_id = arguments[index].strip()
  elif arg.startswith("--session-id="):
   session_id = arg.split("=", 1)[1].strip()
  elif arg == "--direct":
   direct = True
  elif arg == "--orchestrated":
   orchestrated = True
  elif arg == "--contract":
   contract = True
  else:
   cleaned.append(arg)
  index += 1
 return cleaned, session_id, direct, orchestrated, contract
def entry_contract_line(installed_root: Path, project: Path | None = None) -> str:
 """Turn-1 branch, PR-body, and impact-retrieve contract (outside --full byte cap)."""
 text = (
  "contract: branch=ChaosEngine/<slug> "
  "body=<!-- chaos-engine:agentic -->,## Plan,## Scope,## Riskiest assumption,"
  "retrieve: memory|mempalace|graphify used|skipped(<reason>) "
  'impact=python3 .chaos-engine/tool.py retrieve --mode impact "<query>"\n'
 )
 try:
  from runtime.user_paths import rewrite_cli_paths
  return rewrite_cli_paths(text, installed_root=installed_root, project=project)
 except ImportError:
  return text
def _load_hook_mod(installed_root: Path, filename: str, mod_name: str):
 path = Path(installed_root) / "hooks" / filename
 if not path.is_file():
  path = Path(__file__).resolve().parents[1] / "hooks" / filename
 if not path.is_file():
  return None
 mod = _ce_load_module(mod_name, path)
 return mod
def _is_installed_overlay_dir(path: Path) -> bool:
 return path.name == ".chaos-engine" or (
  path.name == "chaos-engine" and not ((path / "harness").is_dir() or (path / ".git").exists())
 )
def _is_kmw_link(path: Path) -> bool:
 try:
  if path.is_symlink():
   return True
  return bool(getattr(os.lstat(path), "st_file_attributes", 0) & 0x400)
 except FileNotFoundError:
  return False
 except OSError:
  return True
def _resolve_kmw_prefs_root(project: Path, resolve_git_roots=None) -> Path | None:
 if callable(resolve_git_roots):
  wt_root, _common, state = resolve_git_roots(project)
  if wt_root is not None:
   return Path(wt_root)
  if state == "symlink":
   sys.stderr.write(f"warning: kmw prefs ignored (link or reparse point): {project}\n")
   return None
  return Path(project) if state == "not-git" else None
 try:
  lex = Path(os.path.abspath(str(project)))
  wt_root = next(
   (c for c in (lex, *lex.parents) if (c / ".git").is_dir() or (c / ".git").is_file() or _is_kmw_link(c / ".git")),
   None,
  )
  if wt_root is None:
   return lex
  cur = lex
  while True:
   if _is_kmw_link(cur):
    sys.stderr.write(f"warning: kmw prefs ignored (link or reparse point): {cur}\n")
    return None
   if cur == wt_root or cur.parent == cur:
    break
   cur = cur.parent
  if _is_kmw_link(wt_root / ".git"):
   sys.stderr.write(f"warning: kmw prefs ignored (link or reparse point): {wt_root / '.git'}\n")
   return None
  return wt_root
 except OSError as exc:
  sys.stderr.write(f"warning: kmw prefs read skipped: {exc}\n")
  return None
def _read_kmw_prefs(project: Path, *, resolve_git_roots=None) -> tuple[bool, bool]:
 """Read install-time ``[KMW]`` opt-outs from ``.chaos-engine-state/kmw-prefs.json``."""
 import json
 base = _resolve_kmw_prefs_root(project, resolve_git_roots=resolve_git_roots)
 if base is None:
  return True, True
 state_dir = base / ".chaos-engine-state"
 prefs_path = state_dir / "kmw-prefs.json"
 for cand in (state_dir, prefs_path):
  try:
   if cand.is_symlink() or (getattr(os.lstat(cand), "st_file_attributes", 0) & 0x400):
    sys.stderr.write(f"warning: kmw prefs ignored (link or reparse point): {cand}\n")
    return True, True
  except FileNotFoundError:
   return True, True
  except OSError as exc:
   sys.stderr.write(f"warning: kmw prefs read skipped: {exc}\n")
   return True, True
 flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0)
 try:
  fd = os.open(prefs_path, flags)
 except FileNotFoundError:
  return True, True
 except OSError as exc:
  sys.stderr.write(f"warning: kmw prefs read skipped: {exc}\n")
  return True, True
 fd_owned = True
 try:
  st = os.fstat(fd)
  if not stat.S_ISREG(st.st_mode) or st.st_size > 4096:
   sys.stderr.write(f"warning: kmw prefs ignored (not a small regular file): {prefs_path}\n")
   return True, True
  handle = os.fdopen(fd, "rb")
  fd_owned = False
  with handle:
   raw_bytes = handle.read(4097)
  if len(raw_bytes) > 4096:
   sys.stderr.write(f"warning: kmw prefs ignored (exceeds 4096 bytes): {prefs_path}\n")
   return True, True
  data = json.loads(raw_bytes.decode("utf-8"))
 except (OSError, UnicodeError, ValueError) as exc:
  sys.stderr.write(f"warning: kmw prefs read skipped: {exc}\n")
  return True, True
 finally:
  if fd_owned:
   os.close(fd)
 if not isinstance(data, dict):
  sys.stderr.write(f"warning: kmw prefs ignored (expected JSON object): {prefs_path}\n")
  return True, True
 out: list[bool] = []
 for key in ("mempalace", "memory"):
  if key not in data:
   out.append(True)
  elif isinstance(data[key], bool):
   out.append(data[key])
  else:
   sys.stderr.write(f"warning: kmw prefs {key!r} ignored (expected bool, got {type(data[key]).__name__})\n")
   out.append(True)
 return out[0], out[1]
def entry_command(installed_root, arguments, runpy, runtime_module, load_stores, entry_cli, entry_output) -> int:
 if arguments[:1] == ["--bot-paste"]:
  module = runpy(runtime_module(installed_root, "bot_paste.py"), "_chaos_engine_bot_paste")
  return int(module["main"](arguments[1:]))
 ack_nonce = ""
 raw_args = list(arguments)
 if "--ack-nonce" in raw_args:
  idx = raw_args.index("--ack-nonce")
  if idx + 1 >= len(raw_args) or not raw_args[idx + 1].strip():
   print("entry: --ack-nonce requires a nonce value", file=sys.stderr)
   return 2
  ack_nonce = raw_args[idx + 1].strip()
  del raw_args[idx:idx + 2]
 cleaned_args, flag_sid, direct, orchestrated, contract = _split_entry_flags(raw_args)
 if direct and orchestrated:
  print("entry: --direct and --orchestrated are mutually exclusive", file=sys.stderr)
  return 2
 full, project, request, tier, phrase, role = entry_cli(cleaned_args)
 project_path = Path(project) if project else None
 overlay_project = project_path or (
  installed_root.parent if _is_installed_overlay_dir(installed_root.resolve()) else Path.cwd()
 )
 if ack_nonce:
  gate_mod = _load_hook_mod(Path(installed_root), "entry_gate.py", "ce_entry_gate_ack")
  from runtime import session_identity
  host = os.environ.get("CHAOS_ENGINE_HOST", "").strip()
  sid = flag_sid.strip() or session_identity.resolve_strong_session_id() or gate_mod.derive_fallback_session_id(host=host, cwd=overlay_project)
  state = gate_mod.load_entry_state(overlay_project, sid)
  expected = str(state.get("epochNonce") or "").strip()
  if expected and ack_nonce != expected:
   print(json.dumps({"error": "NONCE_MISMATCH", "sessionId": sid, "expected": expected}), file=sys.stderr)
   return 2
  updated = gate_mod.mark_entrypoint_acked(sid, root=overlay_project, epoch_nonce=ack_nonce)
  print(json.dumps({"acked": True, "sessionId": sid, "epochNonce": updated["epochNonce"], "compactionEpoch": updated["compactionEpoch"]}))
  return 0
 if contract:
  print(entry_contract_line(Path(installed_root), overlay_project), end="")
  return 0
 try:
  stores = load_stores(installed_root)
 except (OSError, RuntimeError, ValueError, TypeError) as exc:
  sys.stderr.write(f"warning: stores load skipped: {exc}\n")
  stores = {}
 boot_kmw = stores.get("ensure_kmw_bootstrap") if isinstance(stores, dict) else None
 user_state = stores.get("user_scoped_project_state") if isinstance(stores, dict) else None
 if callable(boot_kmw):
  try:
   if not (callable(user_state) and user_state(overlay_project) is not None):
    init_kg, init_memory = _read_kmw_prefs(
     overlay_project,
     resolve_git_roots=stores.get("_resolve_kmw_git_roots"),
    )
    boot_kmw(overlay_project, init_kg=init_kg, init_memory=init_memory)
  except (OSError, RuntimeError, ValueError, TypeError) as exc:
   sys.stderr.write(f"warning: kmw bootstrap skipped: {exc}\n")
 spawn = stores.get("maybe_spawn_refresh") if isinstance(stores, dict) else None
 if callable(spawn):
  try:
   project = installed_root.resolve()
   if _is_installed_overlay_dir(project):
    project = project.parent
   spawn(project)
  except (OSError, RuntimeError, ValueError, TypeError):
   pass
 text = entry_output(
  installed_root,
  full=full,
  opt_out=phrase,
  request=request,
  project=project_path,
  tier=tier,
  record=project_path is not None,
  role=role,
 )
 gate_mod = None
 try:
  gate_mod = _load_hook_mod(Path(installed_root), "entry_gate.py", "ce_entry_gate_cli")
 except (OSError, RuntimeError, ValueError, TypeError, ImportError):
  gate_mod = None
 session_id = flag_sid.strip() if flag_sid else ""
 if not session_id:
  up_path = runtime_module(installed_root, "user_paths.py")
  if up_path is not None and up_path.is_file():
   try:
    up_mod = _ce_load_module("ce_user_paths_cli", up_path)
    resolver = getattr(up_mod, "resolve_env_session_id", None)
    if callable(resolver):
     session_id = resolver(flag_sid)
   except (OSError, ImportError, AttributeError, RuntimeError, ValueError, TypeError):
    session_id = ""
  if not session_id:
   try:
    from runtime.user_paths import resolve_env_session_id
    session_id = resolve_env_session_id(flag_sid)
   except ImportError:
    pass
 if not session_id and gate_mod is not None and hasattr(gate_mod, "read_latest_session"):
  try:
   session_id = gate_mod.read_latest_session(overlay_project)
  except OSError:
   session_id = ""
 if session_id and gate_mod is not None:
  try:
   gate_mod.mark_entrypoint_acked(session_id, root=overlay_project)
  except (OSError, RuntimeError, ValueError, TypeError):
   pass
 if direct or orchestrated:
  try:
   deleg = _load_hook_mod(Path(installed_root), "delegation_gate.py", "ce_delegation_gate_cli")
   if deleg is not None:
    if direct:
     if hasattr(deleg, "set_execution_mode"):
      deleg.set_execution_mode(overlay_project, "single", session_id=session_id)
     if hasattr(deleg, "write_direct_receipt"):
      deleg.write_direct_receipt(overlay_project, why="tool.py entry --direct", session_id=session_id)
    elif orchestrated and hasattr(deleg, "set_execution_mode"):
     deleg.set_execution_mode(overlay_project, "orchestrated", session_id=session_id)
  except (OSError, RuntimeError, ValueError, TypeError, ImportError):
   pass
 if orchestrated:
  try:
   lc = _load_hook_mod(Path(installed_root), "lifecycle.py", "ce_lifecycle_cli")
   if lc is not None and hasattr(lc, "_ORCHESTRATOR_MODE_DIRECTIVE"):
    text += lc._ORCHESTRATOR_MODE_DIRECTIVE + "\n"
  except (OSError, RuntimeError, ValueError, TypeError, ImportError):
   pass
 try:
  import runtime.user_overlay as user_overlay
  ov_dir = user_overlay.project_overlay(overlay_project)
  if not (ov_dir.is_dir() or (overlay_project / ".chaos-engine-state" / "user-overlay.json").is_file()):
   raise ImportError("no user overlay present")
  text += user_overlay.entry_lines(overlay_project)
 except (OSError, RuntimeError, ValueError, TypeError, ImportError):
  pass
 if not full and role not in {"worker", "delegate"}:
  text += entry_contract_line(Path(installed_root), overlay_project)
 print(text, end="")
 return 0
_PRE_PR_CHECKS: tuple[tuple[str, ...], ...] = (
 ("scripts/ci/check_repo_hygiene.py",),
 ("scripts/ci/docs_drift.py", "--all"),
 ("scripts/docs/gen_reference.py", "--check"),
 ("scripts/ci/validate_skills.py", "--check"),
 ("scripts/ci/validate_chaos_engine_readme.py", "--check"),
 ("scripts/ci/overlay_pre_push.py", "--skill-doc"),
 ("scripts/ci/check_thin_router.py",),
 ("scripts/ci/check_undefined_names.py",),
 ("scripts/ci/dead_reference.py",),
 ("harness/runtime/harness_map.py", "--check"),
)
_PRE_PR_WARN_IF_ABSENT = frozenset({
 "scripts/ci/validate_chaos_engine_readme.py",
 "scripts/ci/overlay_pre_push.py",
})
def pre_pr_command(installed_root: Path, arguments: list[str], resolve_proj, shared_root) -> int:
 """Fast local pre-PR gate running repo hygiene, docs parity, and skill checks."""
 import subprocess
 if any(arg in {"--help", "-h"} for arg in arguments):
  print("usage: tool.py pre-pr [--project DIR]")
  return 0
 raw_project, rem = resolve_proj(installed_root, arguments)
 if rem:
  print("usage: tool.py pre-pr [--project DIR]", file=sys.stderr)
  return 2
 proj = shared_root(raw_project)
 ran = 0
 failed: list[str] = []
 missing_warn: list[str] = []
 for spec in _PRE_PR_CHECKS:
  script = proj / spec[0]
  if not script.is_file():
   if spec[0] in _PRE_PR_WARN_IF_ABSENT:
    missing_warn.append(" ".join(spec))
   continue
  ran += 1
  args = list(spec[1:])
  probe_flag = "--check" if spec[0] == "scripts/ci/validate_skills.py" and "--check" in args else ("--skill-doc" if spec[0] == "scripts/ci/overlay_pre_push.py" and "--skill-doc" in args else "")
  if probe_flag:
   try:
    probe = subprocess.run(  # nosec B603
     [sys.executable, str(script), "--help"],
     cwd=str(proj),
     capture_output=True,
     text=True,
     encoding="utf-8",
     errors="replace",
     stdin=subprocess.DEVNULL,
     timeout=15,
     check=False,
    )
    help_text = (probe.stdout or "") + "\n" + (probe.stderr or "")
    if probe.returncode == 0 and help_text.strip() and not re.search(rf"(?<![A-Za-z0-9-]){re.escape(probe_flag)}(?![A-Za-z0-9-])", help_text):
     args = [a for a in args if a != probe_flag]
   except (OSError, UnicodeDecodeError, subprocess.SubprocessError):
    pass
  proc = subprocess.run([sys.executable, str(script), *args], cwd=str(proj), check=False)  # nosec B603
  label = " ".join((spec[0], *args))
  if proc.returncode != 0:
   failed.append(f"{label} (exit {proc.returncode})")
 if ran == 0:
  print("pre-pr: no repository CI gate scripts found", file=sys.stderr)
  return 0
 sk = proj / "harness" / "skills" / "chaos-engine" / "SKILL.md"
 hi = proj / "harness" / "runtime" / "harness_index.py"
 if sk.is_file() and hi.is_file():
  fm = re.match(r"\A---\r?\n(.*?)\r?\n---(?:\r?\n|\Z)", sk.read_text(encoding="utf-8", errors="replace"), re.S)
  sm = re.search(r'^description:[ \t]*(?:("((?:\\.|[^"\\])*)"|\'((?:\'\'|[^\'])*)\')(?:[ \t]+#[^\r\n]*)?|([^\r\n]+))[ \t]*\r?$', fm.group(1), re.M) if fm else None
  sd = (re.sub(r'\\([\\"])', r'\1', sm.group(2)) if sm.group(2) is not None else sm.group(3).replace("''", "'") if sm.group(3) is not None else re.sub(r"(?:^|[ \t]+)#[^\r\n]*$", "", sm.group(4))).strip() if sm else ""
  im = re.search(r'''\(\s*(?:"chaos-engine"|'chaos-engine')\s*,\s*(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')\s*,\s*(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')\s*,\s*(?:"((?:\\.|[^"\\])+)"|'((?:\\.|[^'\\])+)')''', hi.read_text(encoding="utf-8", errors="replace"))
  if sd and sd[0] not in {">", "|"} and im and sd != (re.sub(r'\\([\\"])', r'\1', im.group(1)) if im.group(1) is not None else re.sub(r"\\([\\'])", r"\1", im.group(2))).strip():
   missing_warn.append("SKILL.md description != harness_index.py")
 if missing_warn:
  print("pre-pr: warn: skipped/drift check(s): " + ", ".join(missing_warn), file=sys.stderr)
 if failed:
  print("pre-pr: FAIL -> " + "; ".join(failed), file=sys.stderr)
  return 1
 print(f"pre-pr: pass ({ran} checks)")
 return 0
def pre_push_command(installed_root: Path, tool: str, arguments: list[str], resolve_proj, shared_root, overlay_file, load_mod) -> int:
 """Dispatch `tool.py pre-push|pre-pr|operation-boundary` (#899; keeps tool.py under 1700 lines)."""
 import json
 if tool == "pre-pr":
  return pre_pr_command(installed_root, arguments, resolve_proj, shared_root)
 if arguments and arguments[0] in {"--help", "-h"}:
  print(f"usage: tool.py {tool} [--explain] [--json] [--project DIR]")
  return 0
 raw_project, rem = resolve_proj(installed_root, arguments)
 proj = shared_root(raw_project)
 policy_path = overlay_file(installed_root, "rules/operation_boundary_pkg/policy.py")
 if not policy_path.is_file():
  policy_path = installed_root.parent / "harness" / "rules" / "operation_boundary_pkg" / "policy.py"
 if not policy_path.is_file():
  print("operation_boundary_pkg/policy.py missing", file=sys.stderr)
  return 1
 boundary_path = overlay_file(installed_root, "rules/operation_boundary.py")
 if not boundary_path.is_file():
  boundary_path = installed_root.parent / "harness" / "rules" / "operation_boundary.py"
 bmod = load_mod("_chaos_engine_operation_boundary_cli", boundary_path)
 cli_fn = getattr(bmod, "explain_pre_push_cli", None)
 if cli_fn is None:
  policy_mod_name = getattr(getattr(bmod, "disk_blocks", None), "__module__", "")
  policy_mod = sys.modules.get(policy_mod_name) if policy_mod_name else None
  cli_fn = getattr(policy_mod, "explain_pre_push_cli", None)
 if callable(cli_fn):
  return int(cli_fn(proj, tool, rem))
 explain_fn = getattr(bmod, "explain_pre_push", None)
 if not callable(explain_fn):
  print("explain_pre_push unavailable", file=sys.stderr)
  return 1
 report = explain_fn(proj)
 print(json.dumps(report, sort_keys=True) if "--json" in rem else f"{tool}: {'pass' if report.get('ok') else 'fail'} (root={report.get('root')})")
 return 0 if report.get("ok") else 1
def _prompt_audit_paths(proj: Path) -> list[Path]:
 paths: list[Path] = []
 for base in (proj / "harness", proj / ".chaos-engine", proj):
  skills = base / "skills"
  if skills.is_dir():
   paths.extend(sorted(skills.glob("*/SKILL.md")))
  for rel in ("identity.md", "CLAUDE.md", "AGENTS.md"):
   cand = base / rel
   if cand.is_file():
    paths.append(cand)
  comp = base / "companions"
  if comp.is_dir():
   paths.extend(sorted(comp.glob("*.md")))
 addons = proj / "addons"
 if addons.is_dir():
  paths.extend(sorted(addons.glob("*/skills/*/SKILL.md")))
 seen: set[Path] = set()
 unique: list[Path] = []
 for p in paths:
  rp = p.resolve()
  if rp not in seen:
   seen.add(rp)
   unique.append(p)
 return unique
_ECO_VAL_FLAGS = {
 "--chaos-control-url": "chaos_control_url",
 "--chaos-terminal-url": "chaos_terminal_url",
 "--chaos-hub-url": "chaos_hub_url",
 "--chaos-vr-url": "chaos_vr_url",
 "--chaos-cut-url": "chaos_cut_url",
 "--shaft-mcp-url": "shaft_mcp_url",
 "--timeout": "timeout",
 "--probe-timeout": "timeout",
}
_ECO_BOOL_FLAGS = frozenset({"--ecosystem", "--strict-parity", "--allow-remote-status", "--text"})
def _parse_ecosystem_doctor_args(rem: list[str]) -> tuple[dict[str, object], list[str], str]:
 opts: dict[str, object] = {"ecosystem": False, "strict": False, "strict_parity": False, "allow_remote": False, "text": False, "chaos_control_url": "", "chaos_terminal_url": "", "chaos_hub_url": "", "chaos_vr_url": "", "chaos_cut_url": "", "shaft_mcp_url": "", "timeout": None}
 rest: list[str] = []
 eco_mode = ("--ecosystem" in rem) or ("--strict-parity" in rem)
 i = 0
 while i < len(rem):
  arg = rem[i]
  if arg in _ECO_BOOL_FLAGS:
   key = {"--ecosystem": "ecosystem", "--strict-parity": "strict_parity", "--allow-remote-status": "allow_remote", "--text": "text"}[arg]
   opts[key] = True
   i += 1
   continue
  if arg == "--strict" and eco_mode:
   opts["strict"] = True
   i += 1
   continue
  matched = False
  for flag, field in _ECO_VAL_FLAGS.items():
   if arg == flag:
    if i + 1 >= len(rem):
     return opts, rest, f"{flag} requires a value"
    opts[field] = rem[i + 1]
    i += 2
    matched = True
    break
   if arg.startswith(flag + "="):
    opts[field] = arg.split("=", 1)[1]
    i += 1
    matched = True
    break
  if not matched:
   rest.append(arg)
   i += 1
 if opts["timeout"] is not None:
  try:
   opts["timeout"] = float(str(opts["timeout"]))
  except ValueError:
   return opts, rest, f"CE-CMD-BOUND-001: invalid numeric timeout {opts['timeout']!r}"
 return opts, rest, ""
def _load_env_doctor(installed_root: Path, load_mod):
 for cand in (installed_root / "scripts" / "ci" / "env_doctor.py", installed_root.parent / "scripts" / "ci" / "env_doctor.py"):
  if cand.is_file():
   return load_mod("_ce_env_doctor_cli", cand)
 return None
def doctor_command(installed_root: Path, arguments: list[str], resolve_proj, shared_root, runtime_module, load_mod) -> int:
 """Dispatch `tool.py doctor` with --ecosystem (#1459), --prompt-audit (#1019), and plan-pane (#903)."""
 import json
 import subprocess
 raw_project, rem = resolve_proj(installed_root, arguments)
 proj = shared_root(raw_project)
 if "--mesh" in rem:
  from runtime.mesh_onboard import doctor_mesh
  report = doctor_mesh(live=True)
  print(json.dumps(report))
  return 0 if report.get("status") == "HEALTHY" else 1
 if "--prompt-audit" in rem:
  crot_path = runtime_module(installed_root, "context_rot.py")
  crot = load_mod("_chaos_engine_context_rot_audit", crot_path)
  report = crot.audit_prompt_hobbles(_prompt_audit_paths(proj), strict_ci=False)
  if "--json" in rem:
   print(json.dumps(report, sort_keys=True))
  else:
   print(f"prompt-audit: errors={report['errorCount']} warnings={report['warningCount']}")
   for item in report["findings"]:
    print(f"  [{item['severity']}] {item['rule']}: {item['path']} ({item['detail']})")
  return 0 if report["ok"] else 1
 dm = load_mod("_ce_dr", runtime_module(installed_root, "host_spec_drift.py"))
 if "--host-spec-drift" in rem:
  rep = dm.audit_host_spec_drift(proj / "harness/runtime")
  print(json.dumps(rep) if "--json" in rem else f"drift:{rep['status']}")
  return 0 if rep["ok"] else 1
 if "--retrieve-health" in rem:
  ret_path = runtime_module(installed_root, "retrieve.py")
  if not ret_path.is_file():
   err_doc = {"status": "error", "error": "retrieve.py missing"}
   print(json.dumps(err_doc, sort_keys=True) if "--json" in rem else "retrieve-health: error (retrieve.py missing)")
   return 1
  ret_mod = load_mod("_ce_retrieve_health_doc", ret_path)
  rep = ret_mod.retrieve_health_diagnostics(proj)
  if "--json" in rem:
   print(json.dumps(rep, sort_keys=True))
  else:
   li = rep["local_index"]
   print(f"retrieve-health: {rep['status']} (local-index={li['latency_ms']}ms/{li['budget_ms']}ms within_budget={li['within_budget']} hits={li['hits']})")
   for ds in rep["degraded_stores"]:
    print(f"  [degraded] {ds['store']}: {ds['reason']} -> fallback={ds['fallback']}; repair: {ds['repair']}")
  return 1 if ("--strict" in rem and rep["status"] != "healthy") else 0
 eco_opts, install_rem, eco_err = _parse_ecosystem_doctor_args(rem)
 if eco_err:
  print(f"error: {eco_err}", file=sys.stderr)
  return 2
 eco_active = bool(eco_opts["ecosystem"] or eco_opts["strict_parity"])
 if eco_active and any(a in {"--help", "-h"} for a in install_rem):
  print("usage: tool.py doctor --ecosystem [--json|--text] [--strict] [--strict-parity] [--timeout SEC] [--chaos-control-url URL] [--chaos-terminal-url URL] [--chaos-hub-url URL] [--chaos-vr-url URL] [--chaos-cut-url URL] [--shaft-mcp-url URL] [--allow-remote-status]")
  return 0
 if eco_active:
  unknown = [a for a in install_rem if a != "--json"]
  if unknown:
   print(f"error: unrecognized ecosystem doctor argument: {unknown[0]}", file=sys.stderr)
   return 2
 eco_mod = _load_env_doctor(installed_root, load_mod)
 default_t = 1.5 if ("--fast" in install_rem and not eco_active) else (eco_mod.DEFAULT_PROBE_TIMEOUT if eco_mod else 3.0)
 eco_timeout = eco_opts["timeout"] if eco_opts["timeout"] is not None else default_t
 explicit_urls = any(eco_opts[k] for k in ("chaos_control_url", "chaos_terminal_url", "chaos_hub_url", "chaos_vr_url", "chaos_cut_url", "shaft_mcp_url"))
 if eco_mod is not None and (eco_active or eco_opts["timeout"] is not None or explicit_urls):
  t_err = eco_mod.validate_timeout(eco_timeout)
  if t_err:
   print(f"error: {t_err}", file=sys.stderr)
   return 2
  eco_urls = eco_mod.resolve_ecosystem_urls(
   chaos_control_url=str(eco_opts["chaos_control_url"]),
   chaos_terminal_url=str(eco_opts["chaos_terminal_url"]),
   chaos_hub_url=str(eco_opts["chaos_hub_url"]),
   chaos_vr_url=str(eco_opts["chaos_vr_url"]),
   chaos_cut_url=str(eco_opts["chaos_cut_url"]),
   shaft_mcp_url=str(eco_opts["shaft_mcp_url"]),
  )
  if eco_active or explicit_urls:
   bad_k, bad_r = eco_mod.validate_ecosystem_urls(eco_urls, bool(eco_opts["allow_remote"]))
   if bad_r:
    print(f"error: {bad_k} URL: {bad_r}", file=sys.stderr)
    return 2
 else:
  eco_urls = None
 repo_root = installed_root.parent if (installed_root.parent / "VERSION").is_file() else installed_root
 if eco_active:
  if eco_mod is None:
   print("error: env_doctor.py missing", file=sys.stderr)
   return 1
  if "--json" in install_rem and eco_opts["text"]:
   print("error: choose either --json or --text", file=sys.stderr)
   return 2
  rep = eco_mod.build_ecosystem_report(
   chaos_control_url=eco_urls["chaos-control"] if eco_urls else "",
   chaos_terminal_url=eco_urls["chaos-terminal"] if eco_urls else "",
   chaos_hub_url=eco_urls["chaos-hub"] if eco_urls else "",
   chaos_vr_url=eco_urls["chaos-vr"] if eco_urls else "",
   chaos_cut_url=eco_urls["chaos-cut"] if eco_urls else "",
   shaft_mcp_url=eco_urls["shaft-engine"] if eco_urls else "",
   timeout=float(eco_timeout),
   strict=bool(eco_opts["strict"]),
   project=proj,
   repo_root=repo_root,
  )
  if "--json" in install_rem:
   print(json.dumps(rep, sort_keys=True))
  else:
   sys.stdout.write(eco_mod.render_ecosystem_text(rep))
  return int(eco_mod.ecosystem_exit_code(rep, strict=bool(eco_opts["strict"]), strict_parity=bool(eco_opts["strict_parity"])))
 rc = 0
 json_mode = "--json" in install_rem
 for inst in (installed_root / "install.py", installed_root.parent / "installer" / "install.py"):
  if inst.is_file():
   cmd = [sys.executable, str(inst), "doctor", "--project", str(proj), *install_rem]
   if json_mode and eco_mod is not None:
    try:
     proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", timeout=120.0, check=False)  # nosec B603
    except subprocess.TimeoutExpired:
     print(json.dumps({"status": "unhealthy", "error": "CE-CMD-BOUND-001: install.py doctor timed out after 120s"}, sort_keys=True))
     return 124
    rc = int(proc.returncode)
    raw_out = proc.stdout or ""
    try:
     doc = json.loads(raw_out)
    except ValueError:
     doc = None
    if isinstance(doc, dict):
     comps = doc.get("components")
     if not isinstance(comps, dict):
      comps = {}
      doc["components"] = comps
     try:
      urls_use = eco_urls if eco_urls is not None else eco_mod.resolve_ecosystem_urls()
      bad_k, bad_r = eco_mod.validate_ecosystem_urls(urls_use, bool(eco_opts["allow_remote"]))
      if bad_r:
       comps["ecosystem"] = {"status": "unready", "taskImpact": "advisory", "error": f"{bad_k} URL: {bad_r}"}
      else:
       eco_rep = eco_mod.build_ecosystem_report(
        chaos_control_url=urls_use["chaos-control"],
        chaos_terminal_url=urls_use["chaos-terminal"],
        chaos_hub_url=urls_use["chaos-hub"],
        shaft_mcp_url=urls_use["shaft-engine"],
        timeout=float(eco_timeout),
        strict=False,
        project=proj,
        repo_root=repo_root,
       )
       comps["ecosystem"] = {
        "status": eco_rep["status"],
        "taskImpact": "advisory",
        "product": eco_rep["product"],
        "timeoutSeconds": eco_rep["timeoutSeconds"],
        "calverParity": eco_rep["calverParity"],
        "workspaceExclusion": eco_rep["workspaceExclusion"],
        "products": eco_rep["products"],
       }
     except Exception:
      pass
     try:
      from runtime.auto_heal import known_projects_parity_report
      comps["knownProjects"] = known_projects_parity_report()
     except Exception:
      pass
     try:
      from runtime.chaos_control_detect import detect_chaos_control
      comps["chaosControl"] = detect_chaos_control()
     except Exception:
      pass
     print(json.dumps(doc, sort_keys=True, separators=(",", ":")))
    else:
     sys.stdout.write(raw_out)
   else:
    try:
     rc = subprocess.call(cmd, stdin=subprocess.DEVNULL, timeout=120.0)  # nosec B603
    except subprocess.TimeoutExpired:
     print("CE-CMD-BOUND-001: install.py doctor timed out after 120s", file=sys.stderr)
     return 124
   break
 if not json_mode:
  ret_path = runtime_module(installed_root, "retrieve.py")
  if ret_path.is_file():
   try:
    rep = load_mod("_ce_retrieve_health_doc", ret_path).retrieve_health_diagnostics(proj)
    li = rep["local_index"]
    deg = ",".join(d["store"] for d in rep["degraded_stores"]) or "none"
    print(f"retrieve-health: {rep['status']} local-index={li['latency_ms']}ms/{li['budget_ms']}ms degraded={deg}")
    for ds in rep["degraded_stores"]:
     print(f"  [repair] {ds['store']}: {ds['repair']}")
   except Exception:
    pass
  for w in dm.check_claude_env_and_rules(proj): print(f"  [warn] {w}")
  pre_path = runtime_module(installed_root, "host_preflight.py")
  if pre_path.is_file():
   pre_mod = load_mod("_ce_host_preflight", pre_path)
   for issue in pre_mod.doctor_issues(proj):
    print(f"  [warn] {issue}")
   if hasattr(pre_mod, "host_tuning_hints"):
    for hint in pre_mod.host_tuning_hints(proj):
     print(f"  [hint] {hint}")
  pane_mod = runtime_module(installed_root, "plan_pane.py")
  if pane_mod.is_file():
   try:
    line = load_mod("_chaos_engine_plan_pane_doc", pane_mod).doctor_line(proj)
    if line:
     print(line)
   except Exception:
    pass
  try:
   from runtime import identity_audit as _id_audit, user_paths as _up
   ihl = _id_audit.identity_health_log_status(_up.state_dir())
   if ihl.get("needsRotation") or int(ihl.get("rotated") or 0) > 0:
    print(f"identity-health-log: status={ihl['status']} rotated={ihl['rotated']} active_bytes={ihl['activeBytes']} total_bytes={ihl['totalBytes']}")
  except Exception:
   pass
  if eco_mod is not None:
   try:
    urls_use = eco_urls if eco_urls is not None else eco_mod.resolve_ecosystem_urls()
    _bk, bad_r = eco_mod.validate_ecosystem_urls(urls_use, bool(eco_opts["allow_remote"]))
    if not bad_r:
     eco_rep = eco_mod.build_ecosystem_report(
      chaos_control_url=urls_use["chaos-control"],
      chaos_terminal_url=urls_use["chaos-terminal"],
      chaos_hub_url=urls_use["chaos-hub"],
      shaft_mcp_url=urls_use["shaft-engine"],
      timeout=float(eco_timeout),
      strict=False,
      project=proj,
      repo_root=repo_root,
     )
     prods = eco_rep.get("products") or []
     ready_n = sum(1 for item in prods if isinstance(item, dict) and item.get("state") == "ready")
     active_n = sum(1 for item in prods if isinstance(item, dict) and item.get("state") != "skipped")
     par = eco_rep.get("calverParity") if isinstance(eco_rep.get("calverParity"), dict) else {}
     print(f"ecosystem: status={eco_rep['status']} parity={par.get('status', 'unknown')} ready={ready_n}/{active_n} policy=automatest-only")
   except Exception:
    pass
 return rc
def extra_tool_command(installed_root: Path, tool: str, arguments: list[str], resolve_proj, shared_root, runtime_module, runpy_fn, load_mod) -> int:
 """Dispatch `self-heal`, `update-check`, and `siblings` (#894; keeps tool.py under 1700 lines)."""
 import json
 if tool == "self-heal":
  raw_project, rem = resolve_proj(installed_root, arguments)
  proj = shared_root(raw_project)
  if "--all-known" in rem:
   ah = runtime_module(installed_root, "auto_heal.py")
   if ah.is_file():
    return int(load_mod("_chaos_engine_auto_heal_cli", ah).self_heal_cli(proj, rem, runtime_module(installed_root, "secret_guard.py")))
  p = runtime_module(installed_root, "git_hooks.py")
  rc = int(runpy_fn(p, "_chaos_engine_git_hooks")["self_heal_cli"](proj, rem, runtime_module(installed_root, "secret_guard.py"))) if p.is_file() else 1
  if rc == 0 and "--check" not in rem and not any(a in {"--help", "-h", "help"} for a in rem):
   try:
    ah = runtime_module(installed_root, "auto_heal.py")
    if ah.is_file():
     load_mod("_chaos_engine_auto_heal_cli", ah).ensure_project_healed(proj, trigger="cli", payload_root=installed_root)
   except Exception:
    pass
  return rc
 if tool == "update-check":
  raw_project, rem = resolve_proj(installed_root, arguments)
  p = runtime_module(installed_root, "update_check.py")
  return int(load_mod("_chaos_engine_update_check_cli", p).update_check_cli(installed_root, shared_root(raw_project), rem)) if p.is_file() else 0
 if not arguments:
  print("usage: tool.py siblings nightly-failure:<workflow>", file=sys.stderr)
  return 2
 mindset = runpy_fn(runtime_module(installed_root, "harness_mindset.py"), "_chaos_engine_harness_mindset")
 signature = arguments[0]
 print(mindset["sibling_tracker_query"](signature))
 rows = mindset["sibling_trackers"](signature)
 if rows:
  print(json.dumps(rows, sort_keys=True))
 return 0
_ENGINE_PACK = "s" + "haft"
_SKIP_AUTO_PROVISION_TOOLS = frozenset({
 "help", "issues", "upstream-issues", "state-path", "ce-version",
 "doctor", "env-doctor", "self-heal", "update-check", "uninstall", "rollback",
 "mempalace-mcp", "memory-mcp", "maven-tools-mcp",
})
def maybe_provision_user_engine(installed_root: Path, tool: str, arguments: list[str], resolve_proj, shared_root) -> None:
 """Trigger B: auto-provision engine toolchain once per project for user-scope CLI runs."""
 auto_env = f"CHAOS_ENGINE_{_ENGINE_PACK.upper()}_AUTO_TOOLS"
 if os.environ.get(auto_env, "").strip().casefold() in {"0", "false", "no", "off"}:
  return
 if tool in _SKIP_AUTO_PROVISION_TOOLS or any(a in {"--help", "-h", "help"} for a in arguments):
  return
 try:
  from runtime.user_paths import has_active_user_cli
  raw_project, _rem = resolve_proj(installed_root, arguments)
  proj = shared_root(raw_project)
  if not has_active_user_cli(installed_root, proj):
   return
  try:
   from runtime.auto_heal import ensure_project_healed
   ensure_project_healed(proj, trigger="cli-first-run", payload_root=installed_root)
  except Exception:
   pass
  for cand in (
   installed_root / "packs" / _ENGINE_PACK / "provision.py",
   installed_root / "packs" / "engine_skills" / "provision.py",
   installed_root.parent / "harness" / "packs" / _ENGINE_PACK / "provision.py",
  ):
   if cand.is_file() and not cand.is_symlink():
    mod = _ce_load_module("_chaos_engine_engine_provision", cand, cache=True)
    fn = getattr(mod, "maybe_auto_provision_for_command", None)
    if callable(fn):
     fn(proj, installed_root=installed_root, trigger="cli-first-run")
    return
 except Exception:  # noqa: BLE001 - auto-provision must never break normal CLI usage
  return
def _default_runtime_module(root: Path, name: str) -> Path:
 root = Path(root)
 for nested in (root / "runtime" / name, root / "harness" / "runtime" / name):
  if nested.is_file():
   return nested
 return root / name
def _layout_fns(runpy_fn=None):
 rl_path = Path(__file__).resolve().parent / "repo_layout.py"
 if rl_path.is_file():
  if runpy_fn is not None:
   return runpy_fn(rl_path, "_ce_repo_layout")
  mod = _ce_load_module("_ce_repo_layout", rl_path)
  return {"harness_root": mod.harness_root, "manifest_path": mod.manifest_path}
 from runtime import repo_layout
 return {"harness_root": repo_layout.harness_root, "manifest_path": repo_layout.manifest_path}
def search_local_tools(
 query: str,
 limit: int = 5,
 root: Path | None = None,
 *,
 runtime_module_fn=None,
 runpy_fn=None,
) -> list[dict]:
 """Rank harness index, MCP names, and the level-1 catalog. Never more than ``limit``."""
 import json
 import re
 if root is not None:
  project = Path(root)
 else:
  here = Path(__file__).resolve()
  project = here.parents[2 if here.parents[1].name == "harness" else 1]
 tokens = [token for token in re.findall(r"[a-z0-9]+", query.casefold()) if len(token) > 1]
 _layout = _layout_fns(runpy_fn)
 _hroot = _layout["harness_root"](project)
 documents: list[dict] = []
 index = Path(_layout["manifest_path"](project, "harness-index.json"))
 if index.is_file():
  try:
   payload = json.loads(index.read_text(encoding="utf-8"))
  except (OSError, ValueError):
   payload = {}
  for entry in payload.get("entries") or []:
   if not isinstance(entry, dict):
    continue
   text = " ".join(
    str(entry.get(key) or "") for key in ("name", "description", "path", "kind", "family")
   )
   documents.append(
    {"name": entry.get("name"), "path": entry.get("path"), "source": "harness-index", "text": text}
   )
  for ref in payload.get("references") or []:
   if not isinstance(ref, dict):
    continue
   keywords = " ".join(str(k) for k in (ref.get("keywords") or []))
   text = " ".join(
    str(ref.get(key) or "") for key in ("title", "parent_skill", "path", "kind")
   ) + " " + keywords
   documents.append(
    {
     "name": ref.get("title") or ref.get("path"),
     "path": ref.get("path"),
     "parent_skill": ref.get("parent_skill"),
     "kind": ref.get("kind") or "skill-reference",
     "source": "harness-index",
     "text": text,
    }
   )
 catalog = _hroot / "references" / "level-1-catalog.md"
 if not catalog.is_file():
  catalog = project / ".chaos-engine" / "references" / "level-1-catalog.md"
 if catalog.is_file():
  try:
   lines = catalog.read_text(encoding="utf-8", errors="replace").splitlines()
  except OSError:
   lines = []
  for line in lines:
   stripped = line.strip()
   if stripped:
    documents.append(
     {"name": stripped[:80], "path": "references/level-1-catalog.md", "source": "catalog", "text": stripped}
    )
 rm = runtime_module_fn if runtime_module_fn is not None else _default_runtime_module
 policy = rm(project / "harness" if (project / "harness" / "runtime").is_dir() else project, "mcp_policy.py")
 if not policy.is_file():
  for fallback in (project / "runtime" / "mcp_policy.py", project / ".chaos-engine" / "runtime" / "mcp_policy.py"):
   if fallback.is_file():
    policy = fallback
    break
 if policy.is_file():
  try:
   if runpy_fn is not None:
    namespace = runpy_fn(policy, "_chaos_engine_tool_search")
   else:
    try:
     namespace = dict(vars(_ce_load_module("_chaos_engine_tool_search", policy)))
    finally:
     sys.modules.pop("_chaos_engine_tool_search", None)
  except (OSError, RuntimeError, ValueError):
   namespace = {}
  table = namespace.get("EXPECTED_MCP_TOOL_NAMES") or {}
  if isinstance(table, dict):
   for server, names in table.items():
    documents.append({"name": str(server), "path": "runtime/mcp_policy.py", "source": "mcp", "text": str(server)})
    for name in names or []:
     documents.append(
      {"name": str(name), "path": "runtime/mcp_policy.py", "source": "mcp", "text": f"{server} {name}"}
     )
 ranked = []
 for document in documents:
  folded = str(document["text"]).casefold()
  word_counts: dict[str, int] = {}
  for word in re.findall(r"[a-z0-9]+", folded):
   word_counts[word] = word_counts.get(word, 0) + 1
  score = sum(word_counts.get(token, 0) * 3 + folded.count(token) for token in tokens)
  if score <= 0:
   continue
  ranked.append((score, {key: value for key, value in document.items() if key != "text"}))
 ranked.sort(key=lambda item: (-item[0], str(item[1].get("name") or "")))
 return [row for _score, row in ranked[: max(0, int(limit))]]
def tools_command(
 installed_root: Path,
 arguments: list[str],
 *,
 runtime_module_fn=None,
 runpy_fn=None,
) -> int:
 """`tool.py tools search <query> --limit N`."""
 import json
 if not arguments or arguments[0] != "search":
  print("usage: tool.py tools search <query> [--limit N]", file=sys.stderr)
  return 2
 limit = 5
 words: list[str] = []
 pending = arguments[1:]
 index = 0
 while index < len(pending):
  if pending[index] == "--limit" and index + 1 < len(pending):
   limit = int(pending[index + 1])
   index += 2
   continue
  words.append(pending[index])
  index += 1
 project = installed_root.resolve()
 _mp = _layout_fns(runpy_fn)["manifest_path"]
 if not Path(_mp(project, "harness-index.json")).is_file():
  project = project.parent
 rows = search_local_tools(" ".join(words), limit=limit, root=project, runtime_module_fn=runtime_module_fn, runpy_fn=runpy_fn)
 print(json.dumps(rows[:limit]))
 return 0
if __name__ == "__main__":
 raise SystemExit(main())
