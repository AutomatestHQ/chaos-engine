from __future__ import annotations
import argparse
import contextlib
import json
import os
import re
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any
LOCAL_INDEX_LATENCY_BUDGET_MS = 200
def _degraded_store_diag(project: Path, store: str, reason: str) -> dict[str, Any]:
 comp = store if store in {"mempalace", "graphify", "memory"} else "mempalace"
 return {
  "store": store,
  "reason": str(reason or "unavailable"),
  "fallback": "local-index",
  "repair": _rewrite_cli_rt(f"python3 .chaos-engine/install.py repair --project . --component {comp}", project),
  "doctor": _rewrite_cli_rt("python3 .chaos-engine/tool.py doctor --project .", project),
 }
def retrieve_health_diagnostics(project: Path) -> dict[str, Any]:
 """Machine-readable degraded-store diagnostics and <=200ms local-index telemetry (#1432)."""
 root = project_root(project)
 t0 = time.perf_counter()
 probe = local_lexical_retrieve(root, "chaos engine retrieve", limit=3)
 elapsed_ms = float(probe.get("latency_ms")) if isinstance(probe, dict) and probe.get("latency_ms") is not None else round((time.perf_counter() - t0) * 1000.0, 2)
 within_budget = elapsed_ms <= LOCAL_INDEX_LATENCY_BUDGET_MS
 local_info = {
  "available": bool(probe and probe.get("hits")),
  "latency_ms": elapsed_ms,
  "budget_ms": LOCAL_INDEX_LATENCY_BUDGET_MS,
  "within_budget": within_budget,
  "hits": len(probe.get("hits") or []) if isinstance(probe, dict) else 0,
 }
 rj_mod = _justification(root)
 rj_path = rj_mod.receipt_path(root) if (rj_mod is not None and hasattr(rj_mod, "receipt_path")) else (root / ".chaos-engine-state" / "retrieve-justification.json")
 recorded_degraded: dict[str, str] = {}
 if rj_path.is_file() and not rj_path.is_symlink():
  try:
   doc = json.loads(rj_path.read_text(encoding="utf-8"))
   raw_outcomes = doc.get("outcomes") if isinstance(doc, dict) else None
   for row in (raw_outcomes if isinstance(raw_outcomes, list) else ()):
    if isinstance(row, dict) and row.get("status") == STATUS_DEGRADED and row.get("store") in {"mempalace", "graphify"}:
     recorded_degraded[str(row["store"])] = str(row.get("reason") or "degraded")
  except (OSError, ValueError):
   pass
 stores_diag: dict[str, dict[str, Any]] = {}
 degraded_list: list[dict[str, Any]] = []
 repairs: list[str] = []
 for st in ("mempalace", "graphify"):
  configured = _store_pointer_configured(root, st)
  rec_reason = recorded_degraded.get(st, "")
  is_deg = (not configured) or bool(rec_reason)
  reason = rec_reason or ("" if configured else "dependency-pointer-missing")
  repair = _rewrite_cli_rt(f"python3 .chaos-engine/install.py repair --project . --component {st}", root)
  row = {"configured": configured, "degraded": is_deg, "reason": reason, "repair": repair if is_deg else ""}
  stores_diag[st] = row
  if is_deg:
   degraded_list.append({"store": st, "reason": reason, "fallback": "local-index", "repair": repair})
   repairs.append(repair)
 status = "degraded" if degraded_list else ("healthy" if within_budget else "slow")
 return {
  "schemaVersion": 1,
  "status": status,
  "project": str(root),
  "local_index": local_info,
  "stores": stores_diag,
  "degraded_stores": degraded_list,
  "repairs": repairs,
 }
def _resolve_mempalace_backend(project: Path) -> str:
 env_b = os.environ.get("CHAOS_ENGINE_MEMPALACE_BACKEND", "").strip().lower()
 if env_b in {"hybrid", "chromadb", "sqlite_exact"}:
  return env_b
 if subprocess.run is _REAL_RUN:
  stores = _load_stores()
  if stores is not None and hasattr(stores, "resolve_palace_backend"):
   with contextlib.suppress(OSError, RuntimeError, ValueError):
    return str(stores.resolve_palace_backend(project))
 common = _git_common_without_process(project)
 palace = (common / "chaos-engine" / "mempalace") if common else (project / ".chaos-engine-state" / "mempalace")
 return "hybrid" if (palace / "chroma.sqlite3").is_file() and not (palace / "chroma.sqlite3").is_symlink() else PALACE_BACKEND
def _parse_mempalace_output(project: Path, body: str, query: str) -> list[dict[str, Any]]:
 text = str(body or "").strip()
 if not text:
  return []
 try:
  payload = json.loads(text)
 except json.JSONDecodeError:
  payload = None
 rows = payload if isinstance(payload, list) else (
  next((payload[k] for k in ("hits", "results", "items", "documents") if isinstance(payload.get(k), list)), [])
  if isinstance(payload, dict) else []
 )
 if rows:
  anchor, hits = project.resolve(), []
  for row in rows:
   if not isinstance(row, dict):
    continue
   raw = row.get("path") or row.get("source_file") or row.get("source")
   if raw:
    item = dict(row)
    item["path"] = _repository_source(str(raw), anchor) or str(raw).replace("\\", "/")
    hits.append(item)
  if hits:
   return hits
 return _mempalace_hits(project, text, query)
def _sanitize_fts5_query(query: str) -> str:
 return " ".join(f'"{t.replace(chr(34), chr(34)*2)}"' for t in str(query or "").split() if t.strip())
def fts_ranked_hits(
 database: Path, query: str, root: Path, *,
 wing: str | None = None, room: str | None = None, since: str | None = None, limit: int = _HIT_LIMIT,
) -> list[dict[str, Any]]:
 fts_q = _sanitize_fts5_query(query)
 if not fts_q:
  return []
 capped = max(1, min(int(limit or _HIT_LIMIT), 50))
 with contextlib.closing(sqlite3.connect(f"{Path(database).resolve().as_uri()}?mode=ro", uri=True)) as conn:
  try:
   cols = [str(r[1]) for r in conn.execute("PRAGMA table_info(docs_fts)").fetchall()]
  except sqlite3.Error:
   return []
  if not cols:
   return []
  has_map = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='fts_rowid_map'").fetchone() is not None
  scol = next((cols.index(c) for c in ("content", "document", "text", "body") if c in cols), -1)
  if "doc_id" in cols:
   join = "FROM docs_fts JOIN documents AS d ON d.id = docs_fts.doc_id"
  elif has_map:
   join = "FROM docs_fts JOIN fts_rowid_map AS m ON m.fts_rowid = docs_fts.rowid JOIN documents AS d ON d.collection_id = m.collection_id AND d.id = m.doc_id"
  else:
   join = "FROM docs_fts JOIN documents AS d ON d.rowid = docs_fts.rowid"
  where, params = ["docs_fts MATCH ?"], [fts_q]
  if wing:
   where.append("json_extract(d.metadata_json, '$.wing') = ?")
   params.append(str(wing))
  if room:
   where.append("json_extract(d.metadata_json, '$.room') = ?")
   params.append(str(room))
  if since:
   where.append("COALESCE(json_extract(d.metadata_json, '$.created_at'), json_extract(d.metadata_json, '$.timestamp'), json_extract(d.metadata_json, '$.date'), '') >= ?")
   params.append(str(since))
  params.append(max(capped * 3, 24))
  wsql = " AND ".join(where)
  try:
   rows = conn.execute(f"SELECT json_extract(d.metadata_json, '$.source_file'), snippet(docs_fts, {scol}, '', '', '...', 18) {join} WHERE {wsql} ORDER BY bm25(docs_fts) LIMIT ?", params).fetchall()
  except sqlite3.OperationalError:
   try:
    rows = conn.execute(f"SELECT json_extract(d.metadata_json, '$.source_file'), '' {join} WHERE {wsql} ORDER BY bm25(docs_fts) LIMIT ?", params).fetchall()
   except sqlite3.OperationalError:
    return []
  found, seen, anchor = [], set(), root.resolve()
  for src, exc in rows:
   rel = _repository_source(str(src or ""), anchor)
   if rel and rel not in seen:
    seen.add(rel)
    found.append(_source_hit(rel, _bounded_excerpt(str(exc or "").strip(), _SECTION_BYTES)))
    if len(found) >= capped:
     break
  return found
def _resolve_source_candidates(project: Path, body: str, listed: list[str], limit: int) -> list[dict[str, object]]:
 names = list(dict.fromkeys(m.group("name") for m in _SOURCE_LINE.finditer(body)))
 if not names:
  return []
 listed_set, by_name = set(listed), {}
 for p in listed:
  by_name.setdefault(p.rsplit("/", 1)[-1], []).append(p)
 sections, hits, seen = _source_sections(body), [], set()
 for raw in names:
  norm, sec, res = raw.replace("\\", "/").lstrip("./"), sections.get(raw, ""), None
  if "/" in norm:
   if norm in listed_set or (project / norm).is_file():
    res = norm
   else:
    sm = [p for p in listed if p == norm or p.endswith("/" + norm)]
    res = sm[0] if len(sm) == 1 else None
  else:
   cands = by_name.get(norm, [])
   if len(cands) == 1:
    res = cands[0]
   elif len(cands) > 1:
    exp = [c for c in cands if c in sec or c in body]
    if exp:
     res = exp[0]
    else:
     sl = sec.casefold()
     scored = sorted(((sum(1 for pt in Path(c).parts[:-1] if len(pt) >= 2 and pt.casefold() in sl), len(c), c) for c in cands), key=lambda x: (-x[0], x[1], x[2]))
     if scored and scored[0][0] > 0:
      res = scored[0][2]
  if res and res not in seen:
   seen.add(res)
   hits.append(_source_hit(res, sec))
   if len(hits) >= limit:
    break
 return hits
def _resolve_repo_root(repo: Path) -> Path:
 candidate = Path(repo).expanduser()
 if not candidate.exists():
  raise ValueError(f"repo path does not exist: {repo}")
 if candidate.is_file():
  candidate = candidate.parent
 return project_root(candidate)
def _record_cross_repo_link(caller_root: Path, target_root: Path) -> None:
 try:
  if caller_root.resolve() == target_root.resolve():
   return
 except OSError:
  return
 path = Path(__file__).resolve().parents[1] / "hooks" / "retrieve_justification.py"
 if not path.is_file():
  return
 try:
  mod = _ce_load_module("chaos_engine_retrieve_justification", path)
  fn = getattr(mod, "record_cross_repo", None)
  if not callable(fn):
   return
  up = _user_paths_rt()
  sid = up.resolve_env_session_id() or None if (up is not None and hasattr(up, "resolve_env_session_id")) else None
  fn(caller_root, target_root, session_id=sid)
 except Exception:
  return
def retrieve(
 query: str,
 *,
 store: str | None = None,
 project: Path | None = None,
 repo: Path | None = None,
 dry_run: bool = False,
 recheck: bool = False,
 host: str | None = None,
 mode: str = "search",
 account: bool = True,
 wing: str | None = None,
 room: str | None = None,
) -> dict[str, Any]:
 _t0 = time.perf_counter()
 cleaned = " ".join(str(query).split())
 if not cleaned:
  raise ValueError("query required")
 if len(cleaned) > QUERY_MAX:
  raise ValueError(f"query exceeds {QUERY_MAX} characters")
 target_arg = repo if repo is not None else project
 if repo is not None:
  root = _resolve_repo_root(target_arg)
 elif project is not None:
  try:
   root = _resolve_repo_root(project) if Path(project).expanduser().exists() else project_root(project)
  except ValueError:
   root = project_root(project)
 else:
  root = project_root(None)
 if store is None and mode != "impact":
  receipt = _retrieve_routed(
   cleaned,
   root,
   dry_run=dry_run,
   recheck=recheck,
   account=account,
   wing=wing,
   room=room,
  )
  if repo is not None:
   receipt = dict(receipt)
   receipt["repo"] = str(root)
   _record_cross_repo_link(project_root(None), root)
  return receipt
 chosen = "graphify" if mode == "impact" and store in {None, "graphify"} else pick_store(cleaned, store)
 receipt: dict[str, Any] = {
  "schemaVersion": 1,
  "kind": "retrieve-orchestrator",
  "store": chosen,
  "query": cleaned,
  "policy": "one-store-one-attempt",
  "route": {
   "reason": "impact-mode" if mode == "impact" and store in {None, "graphify"} else "explicit-store"
  },
 }
 if dry_run:
  receipt["status"] = STATUS_SKIPPED
  receipt["reason"] = "dry-run"
  if repo is not None:
   receipt["repo"] = str(root)
  return receipt
 recorded = _recorded_mismatch(root, chosen, recheck)
 if recorded is not None:
  receipt.update(recorded)
  return receipt
 direct = _graphify_direct(root, cleaned, mode, chosen)
 docs = _docs_answer(root, cleaned) if chosen == "graphify" else None
 fast_local: dict[str, Any] | None = None
 if (
  subprocess.run is _REAL_RUN
  and direct is None
  and docs is None
  and chosen in {"mempalace", "graphify", "memory"}
  and not _store_pointer_configured(root, chosen)
 ):
  local = local_lexical_retrieve(root, cleaned)
  if local is not None and local.get("hits"):
   fast_local = dict(local)
   diag = _degraded_store_diag(root, chosen, "dependency-pointer-missing")
   fast_local["degraded_external"] = True
   fast_local["degraded_store"] = diag
   fast_local["repair"] = diag["repair"]
 if chosen == "live":
  outcome = _live_store_outcome(root, cleaned)
 elif mode == "impact" and direct is not None:
  outcome = direct
 elif docs is not None:
  outcome = docs
 elif fast_local is not None:
  outcome = fast_local
 elif _skip_no_rare_before_store(chosen, cleaned):
  outcome = {
   "status": STATUS_SKIPPED,
   "reason": "no-rare-token",
   "hits": [],
   "query": cleaned,
   "excerpt": "",
   "bytes": 0,
  }
 elif direct is not None:
  outcome = direct
 else:
  scope = {key: value for key, value in (("wing", wing), ("room", room)) if value}
  outcome = _keep_store_path_or_skip_no_rare(
   chosen, cleaned, _run_store(root, chosen, cleaned, scope or None)
  )
  if (
   subprocess.run is _REAL_RUN
   and chosen in {"mempalace", "graphify", "memory"}
   and not outcome.get("blocking")
   and outcome.get("reason") not in {"backend-mismatch", "corrupt-quarantined", "no-rare-token", "unrelated-in-repo"}
   and (outcome.get("status") == STATUS_DEGRADED or _is_miss(outcome))
  ):
   ext_reason = str(outcome.get("reason") or "degraded")
   local = local_lexical_retrieve(root, cleaned)
   if local is not None and local.get("hits"):
    was_degraded = outcome.get("status") == STATUS_DEGRADED
    outcome = dict(local)
    outcome["degraded_external"] = bool(was_degraded)
    if was_degraded:
     diag = _degraded_store_diag(root, chosen, ext_reason)
     outcome["degraded_store"] = diag
     outcome["repair"] = diag["repair"]
  if outcome.get("status") == STATUS_DEGRADED and "degraded_store" not in outcome:
   diag = _degraded_store_diag(root, chosen, str(outcome.get("reason") or "degraded"))
   outcome = dict(outcome)
   outcome["degraded_store"] = diag
   outcome.setdefault("repair", diag["repair"])
 receipt.update(outcome)
 total_ms = round((time.perf_counter() - _t0) * 1000.0, 2)
 if receipt.get("store") == "local-index":
  if "latency_ms" in receipt:
   receipt["local_latency_ms"] = float(receipt["latency_ms"])
  receipt["latency_ms"] = total_ms
  receipt.setdefault("latency_budget_ms", LOCAL_INDEX_LATENCY_BUDGET_MS)
  receipt["within_budget"] = total_ms <= LOCAL_INDEX_LATENCY_BUDGET_MS
 else:
  receipt["latency_ms"] = total_ms
 mindset = _mindset()
 if (
  account
  and mindset is not None
  and receipt.get("status") in {STATUS_USED, STATUS_SKIPPED}
 ):
  hits = receipt.get("hits") if isinstance(receipt.get("hits"), list) else []
  paths = [str(hit.get("path")) for hit in hits if isinstance(hit, dict) and hit.get("path")]
  try:
   mindset.record_retrieve_usage(
    root,
    store=str(receipt.get("store") or chosen),
    hit_count=len(hits),
    byte_size=int(receipt.get("bytes") or 0),
    paths=paths,
   )
   _note_cited_usage(root, mindset, paths)
  except (OSError, TypeError, ValueError):
   pass
 if chosen == "graphify" and subprocess.run is _REAL_RUN:
  receipt["freshness"] = graph_freshness_field(root)
 if repo is not None:
  receipt["repo"] = str(root)
  _record_cross_repo_link(project_root(None), root)
 _commit_retrieve_receipt(root, chosen, cleaned, receipt)
 return receipt
def heuristics_retrieve(top: int = 3, project: Path | None = None) -> dict[str, Any]:
 """Once-per-task ERL heuristic retrieve (#5656); never SessionStart prose."""
 path = Path(__file__).resolve().with_name("heuristics.py")
 if not path.is_file():
  return {
   "schemaVersion": 1,
   "kind": "heuristics-retrieve",
   "status": STATUS_DEGRADED,
   "reason": "heuristics.py missing",
   "items": [],
  }
 import importlib.util as _ilu
 mod = _ce_load_module("chaos_engine_heuristics_retrieve", path)
 items = mod.retrieve_top(top, project)
 return {
  "schemaVersion": 1,
  "kind": "heuristics-retrieve",
  "status": STATUS_USED if items else STATUS_SKIPPED,
  "store": "heuristics",
  "top": top,
  "items": items,
  "policy": "once-per-task",
 }
_QUERY_FORM = 'tool.py retrieve --store graphify "<query>"'
_OPTION_VALUES = frozenset({"--store", "--project", "--repo", "--host", "--mode", "--top", "--query"})
def _positional_indexes(argv: list[str]) -> list[int]:
 indexes: list[int] = []
 index = 0
 while index < len(argv):
  token = argv[index]
  if token in _OPTION_VALUES:
   index += 2
   continue
  if token.startswith("-"):
   index += 1
   continue
  indexes.append(index)
  index += 1
 return indexes
def _flag_value(argv: list[str], name: str) -> str | None:
 prefix = f"{name}="
 for index, token in enumerate(argv):
  if token == name and index + 1 < len(argv):
   return argv[index + 1]
  if token.startswith(prefix):
   return token[len(prefix) :]
 return None
def _promote_leading_store(argv: list[str]) -> list[str]:
 """A store name plus a following query is ``--store``. A lone store name stays the query."""
 indexes = _positional_indexes(argv)
 if (
  len(indexes) < 2
  or argv[indexes[0]] not in STORES
  or _flag_value(argv, "--store") is not None
 ):
  return argv
 store = argv[indexes[0]]
 query = " ".join(argv[index] for index in indexes[1:])
 drop = set(indexes)
 kept = [token for index, token in enumerate(argv) if index not in drop]
 kept.extend(["--store", store, query])
 return kept
def main(argv: list[str] | None = None) -> int:
 raw = list(sys.argv[1:] if argv is None else argv)
 if raw and raw[0] == "heuristics":
  parser = argparse.ArgumentParser(description="ERL heuristic retrieve once per task")
  parser.add_argument("--top", type=int, default=3)
  parser.add_argument("--project", type=Path, default=None)
  parser.add_argument("--repo", type=Path, default=None)
  args = parser.parse_args(raw[1:])
  try:
   target_proj = _resolve_repo_root(args.repo) if args.repo is not None else args.project
   receipt = heuristics_retrieve(args.top, target_proj)
  except ValueError as error:
   print(str(error), file=sys.stderr)
   return 2
  print(json.dumps(receipt, sort_keys=True))
  return 0
 raw = _promote_leading_store(raw)
 class _RetrieveParser(argparse.ArgumentParser):
  def error(self, message):  # noqa: D102
   has_conv = any(
    tok == "--conversation" or tok.startswith("--conversation=") or tok == "-conversation"
    for tok in raw
   )
   if has_conv:
    hint = (
     "retrieve is not a conversation store; use:\n"
     '  tool.py retrieve --store graphify|mempalace "<query>"\n'
     "  tool.py resume [TASK]"
    )
    for stream in (sys.stdout, sys.stderr):
     print(hint, file=stream)
    raise SystemExit(2)
   self.print_usage(sys.stderr)
   legal = (
    'legal forms: tool.py retrieve --store graphify|mempalace "<query>"\n'
    "             tool.py resume [TASK]"
   )
   for stream in (sys.stdout, sys.stderr):
    print(legal, file=stream)
   raise SystemExit(2)
 parser = _RetrieveParser(description=__doc__)
 parser.add_argument("query", nargs="?", default="")
 parser.add_argument(
  "--query",
  dest="query_flag",
  default=None,
  help="alias of the positional query",
 )
 parser.add_argument("--store", default=None)
 parser.add_argument("--wing", default=None)
 parser.add_argument("--room", default=None)
 parser.add_argument("--project", type=Path, default=None, help="target repository or external shared-brain path (parity with --repo)")
 parser.add_argument("--repo", type=Path, default=None, help="target sibling repository or external shared-brain path for cross-repo retrieval")
 parser.add_argument("--dry-run", action="store_true")
 parser.add_argument("--host", default=os.environ.get("CHAOS_ENGINE_HOST"))
 parser.add_argument("--mode", choices=RETRIEVE_MODES, default="search")
 parser.add_argument("--scope", choices=("overlay", "mix"), default=None)
 parser.add_argument(
  "--recheck", action="store_true", help="re-probe MemPalace after a backend repair"
 )
 try:
  args = parser.parse_args(raw)
 except SystemExit as exc:
  raise SystemExit(exc.code) from None
 if args.query_flag is not None and args.query and args.query != args.query_flag:
  print(_QUERY_FORM, file=sys.stderr)
  return 2
 query = args.query_flag if args.query_flag is not None else args.query
 target_proj = args.project
 if args.repo is not None:
  try:
   target_proj = _resolve_repo_root(args.repo)
  except ValueError as error:
   print(str(error), file=sys.stderr)
   return 2
 elif args.project is not None and Path(args.project).expanduser().exists():
  try:
   target_proj = _resolve_repo_root(args.project)
  except ValueError as error:
   print(str(error), file=sys.stderr)
   return 2
 if args.scope == "overlay":
  import runtime.explore as explore_mod
  print(json.dumps(explore_mod.retrieve_overlay(target_proj or Path("."), query), sort_keys=True))
  return 0
 try:
  receipt = retrieve(
   query,
   store=args.store,
   project=args.project,
   repo=args.repo,
   dry_run=args.dry_run,
   recheck=args.recheck,
   host=args.host,
   mode=args.mode,
   wing=args.wing,
   room=args.room,
  )
 except ValueError as error:
  print(str(error), file=sys.stderr)
  return 2
 if args.scope in {None, "mix"} and query:
  try:
   import runtime.explore as explore_mod
   extra = explore_mod.retrieve_overlay(target_proj or Path("."), query)
   hits = extra.get("hits") or []
   if hits:
    receipt = dict(receipt)
    receipt["overlayHits"] = hits
  except (OSError, RuntimeError, ValueError, TypeError, ImportError):
   pass
 print(json.dumps(receipt, sort_keys=True))
 return 0
if __name__ == "__main__":
 raise SystemExit(main())
def _token_budget() -> tuple[int, int]:
 raw = os.environ.get("CHAOS_ENGINE_TOKEN_BUDGET", "balanced").strip().casefold().replace("_", "-")
 raw = {"lean": "ultra-lean", "ultra": "ultra-lean", "default": "balanced"}.get(raw, raw)
 return {"ultra-lean": (800, 4), "balanced": (1500, 8), "deep": (2500, 12)}.get(raw, (1500, 8))
def _retrieve_env(project: Path) -> dict[str, str]:
 """Config dir follows the git common dir. Reading `.git` text never spawns git."""
 env = {
  **os.environ,
  "PYTHONDONTWRITEBYTECODE": "1",
  "CHAOS_ENGINE_RETRIEVE": "1",
  "GRAPHIFY_QUERY_LOG_DISABLE": "1",
  "CHAOS_ENGINE_PROJECT_DIR": str(project.resolve()),
 }
 common = _git_common_without_process(project)
 config = (common / "chaos-engine" / "mempalace-config") if common else (project / "chaos-engine" / "mempalace-config")
 env["MEMPALACE_CONFIG_DIR"] = str(config)
 return env
def _repository_source(source: str, anchor: Path) -> str | None:
 """Repo-relative path. A store-snapshot or other checkout maps back; a stranger path does not."""
 raw = str(source or "").replace("\\", "/").strip()
 marker = "/store-snapshot/"
 if marker in raw:
  raw = raw.split(marker, 1)[1]
 if not raw or any(part == ".." for part in Path(raw).parts):
  return None
 while raw.startswith("./"):
  raw = raw[2:]
 path = Path(raw)
 if not path.is_absolute():
  return raw or None
 try:
  return path.resolve().relative_to(anchor.resolve()).as_posix()
 except (ValueError, OSError):
  stores = _load_stores()
  if stores is None:
   return None
  try:
   relative = stores.repository_relative(str(path), stores.registered_roots(anchor))
  except (OSError, RuntimeError, ValueError, TypeError):
   return None
  if not isinstance(relative, str) or not relative or relative.startswith(".git/"):
   return None
  if "/store-snapshot/" in relative.replace("\\", "/"):
   return None
  return relative
def fts_source_hits(
 database: Path,
 query: str,
 root: Path,
 *,
 wing: str | None = None,
 room: str | None = None,
 since: str | None = None,
 limit: int = _HIT_LIMIT,
) -> list[str]:
 """Repo-relative source paths from the palace FTS index. Missing index is a miss."""
 hits = fts_ranked_hits(
  database,
  query,
  root,
  wing=wing,
  room=room,
  since=since,
  limit=limit,
 )
 return [str(item["path"]) for item in hits if item.get("path")]
def _has_overlay(candidate: Path) -> bool:
 return (
  (candidate / ".chaos-engine" / "install.py").is_file()
  or (candidate / "installer" / "install.py").is_file()
  or (candidate / "harness" / "tool.py").is_file()
 )
def _git_main_root(start: Path) -> Path | None:
 """Main worktree root from `.git` text, including a commondir worktree (#258)."""
 here = start.resolve()
 for candidate in (here, *here.parents):
  if (candidate / ".git").is_file() or (candidate / ".git").is_dir():
   common = _git_common_without_process(candidate)
   return common.parent.resolve() if common is not None else None
 return None
def _tool_py_in_root(root: Path | None) -> Path | None:
 if root is None:
  return None
 for relative in (".chaos-engine/tool.py", "harness/tool.py", "tool.py"):
  path = root / relative
  if path.is_file():
   return path
 return None
_SECTION_BYTES = 512
def _source_sections(body: str) -> dict[str, str]:
 """Bounded MemPalace snippet under each ``Source:`` line (#257)."""
 sections: dict[str, str] = {}
 name: str | None = None
 lines: list[str] = []
 def keep() -> None:
  if name is None:
   return
  text = _bounded_excerpt("\n".join(lines).strip(), _SECTION_BYTES)
  if text and (name not in sections or len(text) > len(sections[name])):
   sections[name] = text
 for line in body.splitlines():
  match = _SOURCE_LINE.match(line)
  if match:
   keep()
   name = match.group("name")
   lines = []
  elif name is not None:
   lines.append(line)
 keep()
 return sections
def _source_hit(path: str, section: str) -> dict[str, object]:
 return {"path": path, "section": section} if section else {"path": path}
def _normalize_graphify_paths(
 project: Path, hits: list[dict[str, Any]]
) -> list[dict[str, Any]]:
 """Rewrite `source/` shadows without hiding distinct labels in one file (#257, #7179)."""
 shadow = "source/"
 bare = {
  (str(hit.get("path") or ""), hit.get("label")): hit
  for hit in hits
  if not str(hit.get("path") or "").startswith(shadow)
 }
 seen: set[tuple[str, Any]] = set()
 kept: list[dict[str, Any]] = []
 for hit in hits:
  path = str(hit.get("path") or "")
  label = hit.get("label")
  stripped = path[len(shadow) :] if path.startswith(shadow) else path
  if not stripped:
   continue
  item = dict(hit)
  if (
   stripped != path
   and not (project / path).is_file()
   and ((project / stripped).is_file() or (stripped, label) in bare)
  ):
   bare_hit = bare.get((stripped, label))
   if bare_hit is not None:
    item = dict(bare_hit)
   else:
    item["path"] = stripped
  key = (str(item["path"]), label)
  if key in seen:
   continue
  seen.add(key)
  kept.append(item)
 return kept
def _mempalace_hybrid_receipt(project: Path, query: str, scoped: dict[str, Any]) -> dict[str, Any] | None:
 if subprocess.run is not _REAL_RUN:
  return None
 hits = _run_mempalace_hybrid(project, query, scoped.get("wing"), scoped.get("room"), int(scoped.get("results") or _HIT_LIMIT))
 if not hits:
  return None
 exc = _bounded_excerpt("\n".join(str(h.get("section") or h["path"]) for h in hits), _EXCERPT_WITH_HITS)
 return {"store": "mempalace", "status": STATUS_USED, "reason": "hits", "hits": hits, "query": query, "excerpt": exc, "bytes": len(exc.encode("utf-8"))}
