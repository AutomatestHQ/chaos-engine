#!/usr/bin/env python3
"""Unified Skill Forge CLI (`chaos-engine tool skill <subcommand>`) (#1229)."""
from __future__ import annotations
import argparse, hashlib, io, json, os, re, secrets, shutil, sys, tarfile, urllib.parse
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
_H = Path(__file__).resolve().parents[1]
_R = _H.parent
for _p in (str(_H), str(_R)):
 if _p not in sys.path:
  sys.path.insert(0, _p)
from runtime import skill_lint  # noqa: E402
from runtime import self_modify, skill_compress_audit, skill_eval, skill_overlay, skill_overrides, user_paths, yield_stats  # noqa: E402
EXIT_OK, EXIT_FAIL, EXIT_BLOCK, EXIT_INCONCLUSIVE = 0, 1, 2, 3
TELEMETRY_SCHEMA = "ChaosEngineSkillTelemetryEventV1"
TELEMETRY_MAX_BYTES, TELEMETRY_MAX_LINES = 2 * 1024 * 1024, 5000
MAX_SKILL_MD_BYTES, MAX_REF_MD_BYTES = 3584, 4608
_SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_PID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_SPDX_SAFE = re.compile(r"^[A-Za-z0-9.+() -]{1,64}$")
_HEX40 = re.compile(r"^[0-9a-f]{40}$")
_COPYLEFT = re.compile(r"(?i)\b(?:agpl|gpl|cc-by-nc|nc-sa|non[- ]?commercial)\b")
_EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_SEC = re.compile(r"(?:gh[pousr]_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,})")
_TOK = re.compile(r"[a-z0-9_-]{2,}")
_PICKLE = re.compile(r"(?i)\b(?:import\s+pickle|from\s+pickle|cPickle|pickle\.loads?)\b")
_LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1"})
_STOP = frozenset({"the", "and", "for", "with", "that", "this", "from", "are", "was", "have", "not", "you"})
def _now() -> str: return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
def _proj(root: Path | None = None) -> Path:
 if root: return Path(root).resolve()
 er = os.environ.get("CHAOS_ENGINE_PROJECT_ROOT", "").strip()
 return Path(er).resolve() if er and Path(er).is_dir() else Path.cwd().resolve()
def _sdir(p: Path) -> Path: return Path(p).resolve() / ".chaos-engine-state"
def _tpath(p: Path) -> Path: return _sdir(p) / "skill-telemetry.jsonl"
def _write0600(p: Path, data: bytes) -> None:
 from runtime import atomic_io
 atomic_io.atomic_write_bytes(p, data, fsync=False)
def _salt(p: Path) -> bytes:
 sp = _sdir(p) / ".telemetry-salt"
 if sp.is_file(): return sp.read_bytes().strip()
 s = secrets.token_hex(16).encode("ascii"); _write0600(sp, s + b"\n"); return s
def _scrub(toks: list[str] | str) -> list[str]:
 raw = _TOK.findall(toks.casefold()) if isinstance(toks, str) else [str(t).strip().casefold() for t in toks]
 out: list[str] = []
 for t in raw:
  if not t or t in _STOP or len(t) > 32 or _EMAIL.search(t) or _SEC.search(t) or re.fullmatch(r"[0-9]{6,}", t): continue
  out.append(t)
  if len(out) >= 12: break
 return out
def _sha_dir(d: Path) -> str:
 h, src = hashlib.sha256(), Path(d).resolve()
 for fp in sorted(src.rglob("*")):
  if fp.is_file() and not fp.is_symlink() and "__pycache__" not in fp.parts and ".git" not in fp.parts:
   h.update(fp.relative_to(src).as_posix().encode()); h.update(b"\x00"); h.update(fp.read_bytes()); h.update(b"\x00")
 return h.hexdigest()
def gepa_propose(candidates: list[dict[str, Any]], dest: Path | None = None) -> dict[str, Any]:
 clean = [c for c in candidates if int(c.get("privacy_leak_score", 1)) == 0]
 frontier = [c for c in clean if not any(o is not c and float(o.get("quality", 0)) >= float(c.get("quality", 0)) and int(o.get("token_cost", 0) or 0) <= int(c.get("token_cost", 0) or 0) and (float(o.get("quality", 0)) > float(c.get("quality", 0)) or int(o.get("token_cost", 0) or 0) < int(c.get("token_cost", 0) or 0)) for o in clean)]
 payload = {"frontier": frontier, "rejected_privacy": len(candidates) - len(clean)}
 if dest is not None:
  dp = Path(dest); dp.parent.mkdir(parents=True, exist_ok=True)
  dp.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
 return payload
def record_skill_event(project: Path, slug: str, *, intent: str = "", matched_tokens: list[str] | str | None = None, wrong_trigger: bool = False, two_strike: bool = False, gate_code: str = "", l2_bytes_read: int = 0, outcome: str = "ok", correction: str = "") -> dict[str, Any]:
 proj = _proj(project); tp = _tpath(proj)
 clean_slug = str(slug).strip().casefold()
 if not _SLUG.fullmatch(clean_slug) or len(clean_slug) > 64: raise ValueError(f"invalid slug: {slug!r}")
 fp = hashlib.sha256(_salt(proj) + b":" + intent.encode("utf-8", errors="replace")).hexdigest()[:16]
 ev: dict[str, Any] = {"schema": TELEMETRY_SCHEMA, "ts": _now(), "slug": clean_slug, "intent_fp": fp, "matched_tokens": _scrub(matched_tokens if matched_tokens is not None else intent), "wrong_trigger": bool(wrong_trigger), "two_strike": bool(two_strike), "gate_code": str(gate_code).strip(), "l2_bytes_read": int(max(0, l2_bytes_read)), "outcome": str(outcome).strip() or "ok"}
 if correction: ev["correction"] = _EMAIL.sub("[redacted-email]", _SEC.sub("[redacted-secret]", correction))[:240]
 lines = [ln for ln in tp.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()] if tp.is_file() else []
 lines.append(json.dumps(ev, separators=(",", ":")))
 if len(lines) > TELEMETRY_MAX_LINES: lines = lines[-TELEMETRY_MAX_LINES:]
 blob = ("\n".join(lines) + "\n").encode("utf-8")
 while len(blob) > TELEMETRY_MAX_BYTES and len(lines) > 1: lines = lines[len(lines) // 4:]; blob = ("\n".join(lines) + "\n").encode("utf-8")
 _write0600(tp, blob); return ev
def _load_tel(proj: Path, slug: str | None = None) -> list[dict[str, Any]]:
 tp = _tpath(proj)
 if not tp.is_file(): return []
 out = []
 for ln in tp.read_text(encoding="utf-8", errors="replace").splitlines():
  if not ln.strip(): continue
  try: r = json.loads(ln)
  except json.JSONDecodeError: continue
  if isinstance(r, dict) and (not slug or str(r.get("slug", "")).casefold() == slug.casefold()): out.append(r)
 return out
def compute_telemetry_summary(project: Path, slug: str | None = None) -> dict[str, Any]:
 events = _load_tel(project, slug)
 by: dict[str, list[dict[str, Any]]] = defaultdict(list)
 for e in events: by[str(e.get("slug") or "unknown")].append(e)
 skills, due = {}, []
 for sl, rows in sorted(by.items()):
  u = len(rows); wr = round(sum(bool(r.get("wrong_trigger")) for r in rows) / u, 4); tr = round(sum(bool(r.get("two_strike")) for r in rows) / u, 4)
  gc = {g: c for g, c in Counter(str(r.get("gate_code")) for r in rows if r.get("gate_code")).items() if c >= 2}
  l2 = max((int(r.get("l2_bytes_read") or 0) for r in rows), default=0)
  rsn = [x for cond, x in ((u >= 5 and wr > 0.15, f"wrong_trigger_rate={wr}>0.15"), (u >= 5 and tr > 0.10, f"two_strike_rate={tr}>0.10"), (u >= 5 and bool(gc), f"repeated_gate_code={sorted(gc)}"), (u >= 5 and l2 > MAX_SKILL_MD_BYTES, f"l2_bytes_read={l2}>{MAX_SKILL_MD_BYTES}")) if cond]
  if rsn: due.append(sl)
  skills[sl] = {"uses": u, "wrong_trigger_rate": wr, "two_strike_rate": tr, "repeated_gate_codes": gc, "max_l2_bytes_read": l2, "evolution_due": bool(rsn), "evolution_reasons": rsn}
 return {"schema": TELEMETRY_SCHEMA, "total_events": len(events), "evolution_due": due, "skills": skills}
def _user_dir(proj: Path, slug: str, scope: str = "project") -> Path:
 return (user_paths.home_dir() if scope == "user" else Path(proj).resolve()) / ".chaos-engine-user/skills" / slug
def _find_skill(proj: Path, slug: str) -> Path | None:
 p = Path(proj).resolve()
 for rel in (".chaos-engine-user/skills", "harness/skills", ".chaos-engine/skills", "skills"):
  c = p / rel / slug
  if c.is_dir() and (c / "SKILL.md").is_file(): return c
 h = skill_overlay.resolve_skill_path(slug, repo_root=p); return h.parent if h else None
def _exists_core(proj: Path, slug: str) -> bool:
 p = Path(proj).resolve()
 return any((p / rel / slug).exists() for rel in ("harness/skills", ".chaos-engine/skills", "skills", "addons")) or bool(skill_overlay.discover_external_skills(p).get(slug))
def _emit(obj: dict[str, Any], rc: int = EXIT_OK) -> int:
 print(json.dumps(obj, indent=2)); return rc
def cmd_init(args: argparse.Namespace) -> int:
 proj, slug = _proj(args.root), args.slug.strip().casefold()
 if not _SLUG.fullmatch(slug) or len(slug) > 64: return _emit({"ok": False, "error": f"invalid slug: {args.slug!r}"}, EXIT_BLOCK)
 if _exists_core(proj, slug): return _emit({"ok": False, "error": f"slug collision with core/spoke skill: {slug}"}, EXIT_BLOCK)
 sd = _user_dir(proj, slug, args.scope)
 if (sd / "SKILL.md").exists(): return _emit({"ok": False, "error": f"skill already exists: {sd}"}, EXIT_BLOCK)
 (sd / "scripts").mkdir(parents=True, exist_ok=True); (sd / "evals").mkdir(parents=True, exist_ok=True)
 inv = "\n<!-- invariant: deterministic precheck gate -->\n" if args.template == "gate" else "\n"
 desc = f"Use when running {slug} {args.template} tasks. Do NOT use for unrelated work."[:160]
 (sd / "SKILL.md").write_text(f'---\nname: {slug}\ndescription: "{desc}"\n---\n\n# {slug}\n{inv}Template: `{args.template}`.\n\n1. Run `python3 scripts/precheck.py` before mutating state.\n', encoding="utf-8")
 (sd / "scripts/precheck.py").write_text('#!/usr/bin/env python3\nimport json\nif __name__ == "__main__": print(json.dumps({"ok": True}))\n', encoding="utf-8")
 cases = [{"id": f"{slug}-p{i}", "query": f"run {slug} task {i}", "should_trigger": True} for i in range(1, 11)] + [{"id": f"{slug}-n{i}", "query": f"unrelated weather query {i}", "should_trigger": False} for i in range(1, 11)]
 (sd / "evals/cases.json").write_text(json.dumps({"skill": slug, "cases": cases}, indent=2) + "\n", encoding="utf-8")
 ptr = _sdir(proj) / "user-overlay-pointer.md"; ptr.parent.mkdir(parents=True, exist_ok=True)
 lines = [ln for ln in ptr.read_text(encoding="utf-8", errors="replace").splitlines() if not ln.startswith(f"- `{slug}` ")] if ptr.is_file() else ["# User Overlay Skills", ""]
 lines.append(f"- `{slug}` -> `{sd.as_posix()}`"); ptr.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
 return _emit({"ok": True, "slug": slug, "path": str(sd), "template": args.template, "scope": args.scope})
def _split_chunks(text: str, max_b: int) -> list[str]:
 chunks, cur = [], ""
 for para in re.split(r"\n\s*\n", text.strip()):
  cand = f"{cur}\n\n{para}" if cur else para
  if len(cand.encode("utf-8")) <= max_b: cur = cand; continue
  if cur: chunks.append(cur)
  while len(para.encode("utf-8")) > max_b: chunks.append(para[: max(1, max_b // 2)]); para = para[max(1, max_b // 2):]
  cur = para
 if cur: chunks.append(cur)
 return chunks
def cmd_distill(args: argparse.Namespace) -> int:
 proj, slug, src, spdx = _proj(args.root), args.slug.strip().casefold(), str(args.source).strip(), (args.spdx or "").strip()
 if not _SLUG.fullmatch(slug) or len(slug) > 64: return _emit({"ok": False, "error": "invalid slug"}, EXIT_BLOCK)
 if src.startswith(("http://", "https://")):
  if "@" not in src or not _HEX40.fullmatch(src.rsplit("@", 1)[1].strip()): return _emit({"ok": False, "error": "URL source requires @<40-hex> commit pin"}, EXIT_BLOCK)
  return _emit({"ok": False, "error": "offline distill: pass local checked-out path after pinning"}, EXIT_BLOCK)
 sp = Path(src).expanduser().resolve()
 if not sp.exists(): return _emit({"ok": False, "error": f"source not found: {src}"}, EXIT_BLOCK)
 texts: list[str] = []
 if sp.is_file(): texts.append(sp.read_text(encoding="utf-8", errors="replace"))
 else:
  for lic in ("LICENSE", "LICENSE.md", "LICENSE.txt"):
   lp = sp / lic
   if lp.is_file():
    lt = lp.read_text(encoding="utf-8", errors="replace")
    if _COPYLEFT.search(lt): return _emit({"ok": False, "error": f"disallowed license in {lic}"}, EXIT_BLOCK)
    if not spdx: spdx = "MIT" if "mit license" in lt.casefold() else ("Apache-2.0" if "apache license" in lt.casefold() else "")
  for fp in sorted(sp.rglob("*")):
   if fp.is_file() and not fp.is_symlink() and ".git" not in fp.parts and fp.suffix.lower() in {".md", ".txt", ".py"}:
    texts.append(fp.read_text(encoding="utf-8", errors="replace"))
 if not spdx: return _emit({"ok": False, "error": "missing SPDX license"}, EXIT_BLOCK)
 if not _SPDX_SAFE.fullmatch(spdx): return _emit({"ok": False, "error": f"invalid SPDX license: {spdx!r}"}, EXIT_BLOCK)
 if _COPYLEFT.search(spdx): return _emit({"ok": False, "error": f"disallowed SPDX license: {spdx}"}, EXIT_BLOCK)
 blob = "\n\n".join(texts)
 if _PICKLE.search(blob): return _emit({"ok": False, "error": "unsafe pickle usage detected"}, EXIT_BLOCK)
 if _EMAIL.search(blob) or _SEC.search(blob): return _emit({"ok": False, "error": "PII or secret token detected"}, EXIT_BLOCK)
 od = _user_dir(proj, slug, "project"); (od / "references").mkdir(parents=True, exist_ok=True)
 desc = f"Use when applying distilled {slug} guidance. Do NOT use for unrelated tasks."[:160]
 fm = f'---\nname: {slug}\ndescription: "{desc}"\nlicense: "{spdx}"\n---\n\n# {slug}\n\nDistilled from `{sp.name}` ({spdx}).\n\n'
 refs = []
 for i, ch in enumerate(_split_chunks(blob, MAX_REF_MD_BYTES), 1):
  rn = f"part-{i:02d}.md"; rp = od / "references" / rn; rp.write_text(ch[:MAX_REF_MD_BYTES], encoding="utf-8")
  while len(rp.read_bytes()) > MAX_REF_MD_BYTES: rp.write_text(rp.read_text(encoding="utf-8", errors="replace")[:-64], encoding="utf-8")
  refs.append(f"references/{rn}")
 body = fm + "\n".join(f"- [{r}]({r})" for r in refs) + "\n"
 if len(body.encode("utf-8")) > MAX_SKILL_MD_BYTES: body = fm + "- [references/part-01.md](references/part-01.md)\n"
 (od / "SKILL.md").write_text(body, encoding="utf-8")
 lr = skill_lint.lint_skill(od, root=proj, strict_v2=True)
 return _emit({"ok": lr["ok"], "slug": slug, "path": str(od), "spdx": spdx, "references": refs, "lint": lr}, EXIT_OK if lr["ok"] else EXIT_FAIL)
def cmd_harvest(args: argparse.Namespace) -> int:
 proj = _proj(args.root); cutoff = datetime.now(timezone.utc) - timedelta(days=max(1, args.since_days))
 grp: dict[str, list[dict[str, Any]]] = defaultdict(list)
 for ev in _load_tel(proj):
  try: ts = datetime.fromisoformat(str(ev.get("ts") or "").replace("Z", "+00:00"))
  except ValueError: ts = datetime.now(timezone.utc)
  if ts >= cutoff and (ev.get("correction") or ev.get("two_strike") or ev.get("wrong_trigger") or ev.get("gate_code")):
   grp[str(ev.get("slug") or "general")].append(ev)
 proot = (_sdir(proj) / "skill-proposals").resolve()
 props = []
 for sl, rows in sorted(grp.items()):
  clean_sl = str(sl).strip().casefold()
  if not _SLUG.fullmatch(clean_sl) or len(clean_sl) > 64 or len(rows) < args.min_runs: continue
  pid = hashlib.sha256(f"{clean_sl}:{len(rows)}:{rows[-1].get('intent_fp','')}".encode()).hexdigest()[:8]
  pd = (proot / f"{clean_sl}-{pid}").resolve()
  if not pd.is_relative_to(proot) or pd == proot: continue
  pd.mkdir(parents=True, exist_ok=True)
  fix = [{"id": f"reg-{i}", "intent_fp": r.get("intent_fp", ""), "matched_tokens": _scrub(r.get("matched_tokens") or []), "gate_code": r.get("gate_code", ""), "wrong_trigger": bool(r.get("wrong_trigger")), "two_strike": bool(r.get("two_strike"))} for i, r in enumerate(rows, 1)]
  (pd / "regression-fixtures.json").write_text(json.dumps({"slug": clean_sl, "fixtures": fix}, indent=2) + "\n", encoding="utf-8")
  (pd / "proposal.json").write_text(json.dumps({"proposal_id": pid, "slug": clean_sl, "source": "harvest", "run_count": len(rows), "created_at": _now()}, indent=2) + "\n", encoding="utf-8")
  props.append({"slug": clean_sl, "proposal_id": pid, "path": str(pd), "runs": len(rows)})
 return _emit({"ok": True, "min_runs": args.min_runs, "since_days": args.since_days, "proposals": props})
def cmd_lint(args: argparse.Namespace) -> int:
 proj = _proj(args.root)
 if args.all:
  dirs = [c for rel in ("harness/skills", ".chaos-engine-user/skills") if (proj / rel).is_dir() for c in sorted((proj / rel).iterdir()) if c.is_dir() and not c.is_symlink() and (c / "SKILL.md").is_file()]
  rep = skill_lint.lint_catalog(dirs, root=proj, strict_v2=args.strict_v2, enforce_placement=args.enforce_placement, max_zip_entries=args.max_zip_entries)
  return _emit(rep, EXIT_OK if rep["ok"] else EXIT_FAIL)
 if not args.slug: return _emit({"ok": False, "error": "provide <slug> or --all"}, EXIT_BLOCK)
 sd = _find_skill(proj, args.slug)
 if not sd: return _emit({"ok": False, "error": f"skill not found: {args.slug}"}, EXIT_FAIL)
 rep = skill_lint.lint_skill(sd, root=proj, strict_v2=args.strict_v2, enforce_placement=args.enforce_placement, max_zip_entries=args.max_zip_entries)
 return _emit(rep, EXIT_OK if rep["ok"] else EXIT_FAIL)
def cmd_telemetry(args: argparse.Namespace) -> int:
 rep = compute_telemetry_summary(_proj(args.root), args.slug)
 if args.json: print(json.dumps(rep, separators=(",", ":") if args.compact else None, indent=None if args.compact else 2))
 else:
  print(f"telemetry events={rep['total_events']} evolution_due={rep['evolution_due']}")
  for sl, i in rep["skills"].items(): print(f"  {sl}: uses={i['uses']} wrong={i['wrong_trigger_rate']} 2strike={i['two_strike_rate']} l2={i['max_l2_bytes_read']}B{' [DUE]' if i['evolution_due'] else ''}")
 return EXIT_OK
def _paired_gate(cases: list[dict[str, Any]]) -> dict[str, Any]:
 reg = gain = disc = tot = 0
 for c in cases:
  for a in c.get("assertions") or []:
   tot += 1; ws, wo = bool(a.get("with_skill")), bool(a.get("without_skill"))
   if wo and not ws: reg += 1
   elif ws and not wo: gain += 1; disc += 1
   elif ws != wo: disc += 1
 dr = (disc / tot) if tot else 1.0
 return {"total": tot, "treatment_regresses": reg, "discriminating": disc, "discriminating_ratio": round(dr, 4), "uplift_excluding_always_pass_both": round((gain / disc) if disc else 0.0, 4), "ok": reg == 0 and (tot == 0 or dr >= 0.25)}
def _mutations(slug: str, md: str) -> list[dict[str, str]]:
 vs, _, body, _ = skill_lint.parse_frontmatter_strict(md)
 desc = vs.get("description", f"Use when running {slug} tasks.")
 d1 = (desc if "do not use" in desc.casefold() else f"{desc.rstrip('.')}. Do NOT use for unrelated queries.")[:160]
 b2 = (body[:400].rstrip() + "\n\nSee [references/details.md](references/details.md).\n") if len(md.encode()) > MAX_SKILL_MD_BYTES and len(body) > 400 else body
 b3 = "\n".join(ln for ln in body.splitlines() if not skill_compress_audit.FILLER.match(ln)).strip() + "\n"
 b4 = body if "scripts/precheck.py" in body else body.rstrip() + "\n\nRun `python3 scripts/precheck.py` before mutating state.\n"
 return [{"id": "neg-trigger", "kind": "negative-trigger-sharpen", "description": d1, "body": body}, {"id": "l2-to-l3", "kind": "l2-to-l3-split", "description": desc, "body": b2}, {"id": "filler-trim", "kind": "skill-compress-trim", "description": desc, "body": b3}, {"id": "precheck-stub", "kind": "prose-to-precheck", "description": desc, "body": b4}]
def _evolve_one(proj: Path, slug: str, ep: str | None, model: str) -> tuple[int, dict[str, Any]]:
 sd = _find_skill(proj, slug)
 if not sd: return EXIT_FAIL, {"ok": False, "slug": slug, "error": "skill not found"}
 cp = sd / "evals/cases.json"
 try: raw_c = json.loads(cp.read_text(encoding="utf-8")) if cp.is_file() else {}
 except (OSError, ValueError): raw_c = {}
 cases = raw_c.get("cases") or raw_c.get("queries") or raw_c.get("tasks") or []
 if len(cases) < 20: return EXIT_INCONCLUSIVE, {"ok": False, "status": "INCONCLUSIVE", "slug": slug, "reason": f"need >= 20 eval cases (found {len(cases)})"}
 orig_md = (sd / "SKILL.md").read_text(encoding="utf-8", errors="replace")
 bdesc, bsha, pg = skill_lint.parse_frontmatter_strict(orig_md)[0].get("description", ""), _sha_dir(sd), _paired_gate(cases)
 ev_cands = []
 for c in _mutations(slug, orig_md):
  try: skill_overrides.validate_override_payload(slug, {"append_notes": [c["description"], c["body"][:200]]}); g1 = True
  except (ValueError, skill_overrides.CoreInvariantError): g1 = False
  leak = int(bool(_EMAIL.search(c["description"] + c["body"]) or _SEC.search(c["description"] + c["body"])))
  ev = skill_eval.evaluate_suite({"skill": slug, "baseline_description": bdesc, "candidate_description": c["description"], "cases": cases}, root=proj, endpoint=ep, model=model, min_queries=20)
  cs, bs = float(ev["candidate"]["held_out_score"]), float(ev["baseline"]["held_out_score"])
  ci = ev["candidate"].get("heldOutCi") or yield_stats.wilson_interval(int(ev["candidate"]["held_out_passed"]), int(ev["candidate"]["held_out_total"]))
  cost = int(max(0, len(c["description"].encode()) + len(c["body"].encode())))
  ev_cands.append({**c, "quality": round(cs, 4), "baseline_quality": round(bs, 4), "wilson_95_lb": round(float(ci[0]) if ci else 0.0, 4), "privacy_leak_score": leak, "token_cost": cost, "accepted": g1 and leak == 0 and bool(ev["ok"]) and pg["ok"] and cs > bs})
 winners = [c for c in gepa_propose(ev_cands)["frontier"] if c.get("accepted")]
 if not winners: return EXIT_INCONCLUSIVE, {"ok": False, "status": "INCONCLUSIVE", "slug": slug, "reason": "no candidate beat baseline across G1..G5", "base_sha256": bsha}
 best = sorted(winners, key=lambda c: (-float(c["quality"]), int(c["token_cost"]), c["id"]))[0]
 pid = hashlib.sha256(f"{slug}:{best['id']}:{bsha}".encode()).hexdigest()[:8]
 pd = _sdir(proj) / "skill-proposals" / f"{slug}-{pid}"; pd.mkdir(parents=True, exist_ok=True)
 esc_desc = best["description"].replace("\\", "\\\\").replace('"', '\\"')
 nmd = f'---\nname: {slug}\ndescription: "{esc_desc}"\n---\n\n{best["body"].lstrip()}'
 (pd / "SKILL.md").write_text(nmd, encoding="utf-8")
 sc = {"ok": True, "slug": slug, "proposal_id": pid, "base_sha256": bsha, "candidate_sha256": hashlib.sha256(nmd.encode()).hexdigest(), "mutation": best["kind"], "quality": best["quality"], "baseline_quality": best["baseline_quality"], "wilson_95_lb": best["wilson_95_lb"], "token_cost": best["token_cost"], "paired_assertions": pg, "created_at": _now()}
 (pd / "scorecard.json").write_text(json.dumps(sc, indent=2) + "\n", encoding="utf-8")
 return EXIT_OK, sc
def cmd_evolve(args: argparse.Namespace) -> int:
 proj = _proj(args.root)
 if args.endpoint:
  u = urllib.parse.urlparse(args.endpoint)
  if u.scheme not in {"http", "https"} or (u.hostname or "").casefold() not in _LOOPBACK:
   return _emit({"ok": False, "error": f"evolve --endpoint must be loopback, got {args.endpoint!r}"}, EXIT_BLOCK)
 slugs = list(compute_telemetry_summary(proj)["evolution_due"]) if args.due else ([args.slug.strip().casefold()] if args.slug else [])
 if not slugs: return _emit({"ok": False, "status": "INCONCLUSIVE", "reason": "no skills selected or evolution_due"}, EXIT_INCONCLUSIVE if args.due else EXIT_BLOCK)
 reps, rc_f = [], EXIT_OK
 for sl in slugs:
  rc, rep = _evolve_one(proj, sl, args.endpoint, args.model); reps.append(rep)
  if rc != EXIT_OK and rc_f == EXIT_OK: rc_f = rc
 return _emit(reps[0] if len(reps) == 1 else {"results": reps}, rc_f)
def _sm_load(proj: Path) -> dict[str, Any]:
 ip = _sdir(proj) / "self-modify/index.json"
 try: d = json.loads(ip.read_text(encoding="utf-8")) if ip.is_file() else {}
 except (OSError, ValueError): d = {}
 return {"archives": d.get("archives", {}), "tombstones": d.get("tombstones", {})}
def _sm_save(proj: Path, idx: dict[str, Any]) -> None:
 _write0600(_sdir(proj) / "self-modify/index.json", (json.dumps(idx, indent=2) + "\n").encode())
def cmd_promote(args: argparse.Namespace) -> int:
 proj, slug, pid = _proj(args.root), args.slug.strip().casefold(), args.proposal.strip()
 if not _SLUG.fullmatch(slug) or len(slug) > 64: return _emit({"ok": False, "error": f"invalid slug: {args.slug!r}"}, EXIT_BLOCK)
 if not _PID.fullmatch(pid) or ".." in pid: return _emit({"ok": False, "error": f"invalid proposal id: {args.proposal!r}"}, EXIT_BLOCK)
 proot = (_sdir(proj) / "skill-proposals").resolve()
 prefixed = (proot / f"{slug}-{pid}").resolve()
 pd = prefixed if prefixed.is_dir() else (proot / pid).resolve()
 if not pd.is_relative_to(proot) or pd == proot: return _emit({"ok": False, "error": f"proposal escapes root: {pid!r}"}, EXIT_BLOCK)
 scp = pd / "scorecard.json"
 if not scp.is_file(): return _emit({"ok": False, "error": f"missing scorecard.json in {pd}"}, EXIT_BLOCK)
 try: sc = json.loads(scp.read_text(encoding="utf-8"))
 except (OSError, ValueError): return _emit({"ok": False, "error": "malformed scorecard.json"}, EXIT_BLOCK)
 if not isinstance(sc, dict) or not sc.get("ok"): return _emit({"ok": False, "error": "scorecard is not passing"}, EXIT_BLOCK)
 sc_slug = str(sc.get("slug") or "").strip().casefold()
 if (sc_slug and sc_slug != slug) or (pd != prefixed and sc_slug != slug):
  return _emit({"ok": False, "error": f"scorecard slug mismatch: {sc.get('slug')!r} != {slug!r}"}, EXIT_BLOCK)
 sd = _find_skill(proj, slug)
 if not sd: return _emit({"ok": False, "error": f"skill not found: {slug}"}, EXIT_FAIL)
 cmd_md = pd / "SKILL.md"
 if not cmd_md.is_file() or cmd_md.is_symlink(): return _emit({"ok": False, "error": "missing candidate SKILL.md"}, EXIT_BLOCK)
 cmd_bytes = cmd_md.read_bytes()
 idx, csha = _sm_load(proj), str(sc.get("candidate_sha256") or "").strip().casefold()
 actual_csha = hashlib.sha256(cmd_bytes).hexdigest()
 if not csha or actual_csha != csha: return _emit({"ok": False, "error": "candidate_sha256 mismatch"}, EXIT_BLOCK)
 if csha in idx["tombstones"].get(slug, []): return _emit({"ok": False, "error": f"refusing tombstoned candidate digest: {csha}"}, EXIT_BLOCK)
 lsha = _sha_dir(sd)
 bsha_exp = str(sc.get("base_sha256") or "").strip().casefold()
 if not bsha_exp or lsha != bsha_exp: return _emit({"ok": False, "error": "base_sha256 mismatch"}, EXIT_BLOCK)
 ap = _sdir(proj) / "self-modify/archive" / slug / f"{lsha}.tar.gz"
 buf = io.BytesIO()
 with tarfile.open(fileobj=buf, mode="w:gz") as tf:
  for fp in sorted(sd.rglob("*")):
   if fp.is_file() and not fp.is_symlink() and "__pycache__" not in fp.parts: tf.add(fp, arcname=fp.relative_to(sd).as_posix())
 _write0600(ap, buf.getvalue())
 from runtime import atomic_io
 atomic_io.atomic_write_bytes(sd / "SKILL.md", cmd_bytes, fsync=False, mode=0o644)
 idx["archives"].setdefault(slug, []).append({"base_sha256": lsha, "candidate_sha256": csha, "archive": str(ap), "proposal_id": pid, "promoted_at": _now()})
 _sm_save(proj, idx)
 out: dict[str, Any] = {"ok": True, "slug": slug, "proposal_id": pid, "backup": str(ap), "base_sha256": lsha, "candidate_sha256": csha}
 if args.export_portable: out["portable_export"] = skill_overlay.export_portable_skill(sd, Path(args.export_portable))
 return _emit(out)
def _safe_tar_rel(name: str) -> Path:
 if not name or "\\" in name or name.startswith("/") or re.match(r"^[A-Za-z]:", name): raise ValueError(f"unsafe archive member: {name}")
 rel = Path(name)
 if rel.is_absolute() or any(p in {"", ".", ".."} for p in rel.parts): raise ValueError(f"unsafe archive member: {name}")
 return rel
def cmd_rollback(args: argparse.Namespace) -> int:
 proj, slug = _proj(args.root), args.slug.strip().casefold()
 if not _SLUG.fullmatch(slug) or len(slug) > 64: return _emit({"ok": False, "error": f"invalid slug: {args.slug!r}"}, EXIT_BLOCK)
 idx = _sm_load(proj); ents = list(idx["archives"].get(slug, []))
 if not ents: return _emit({"ok": False, "error": f"no archive found for {slug}"}, EXIT_FAIL)
 ent = next((e for e in reversed(ents) if e.get("base_sha256") == args.to), None) if args.to else ents[-1]
 if not ent: return _emit({"ok": False, "error": f"backup digest not found: {args.to}"}, EXIT_FAIL)
 ap = Path(str(ent["archive"]))
 if not ap.is_file(): return _emit({"ok": False, "error": f"archive file missing: {ap}"}, EXIT_FAIL)
 sd = _find_skill(proj, slug) or _user_dir(proj, slug, "project")
 sd.parent.mkdir(parents=True, exist_ok=True)
 stg = sd.parent / f".{sd.name}.rollback.{os.getpid()}"
 if stg.exists(): shutil.rmtree(stg)
 stg.mkdir(parents=True, exist_ok=True)
 try:
  with tarfile.open(ap, mode="r:gz") as tf:
   members = tf.getmembers()
   for m in members:
    if not (m.isfile() or m.isdir()): raise ValueError(f"unsafe archive member type: {m.name}")
    _safe_tar_rel(m.name)
   stg_res = stg.resolve()
   for m in members:
    rel = _safe_tar_rel(m.name)
    t = (stg / rel).resolve()
    if not t.is_relative_to(stg_res): raise ValueError(f"unsafe archive member: {m.name}")
    if m.isdir(): t.mkdir(parents=True, exist_ok=True)
    else:
     t.parent.mkdir(parents=True, exist_ok=True)
     f = tf.extractfile(m)
     if f is None: raise ValueError(f"unreadable archive member: {m.name}")
     t.write_bytes(f.read())
 except (OSError, tarfile.TarError, ValueError) as exc:
  shutil.rmtree(stg, ignore_errors=True)
  return _emit({"ok": False, "error": str(exc)}, EXIT_BLOCK)
 bak = sd.parent / f".{sd.name}.pre-rollback.{os.getpid()}"
 if bak.exists(): shutil.rmtree(bak)
 had_sd = sd.exists()
 try:
  if had_sd: os.replace(sd, bak)
  os.replace(stg, sd)
 except OSError:
  if had_sd and bak.exists() and not sd.exists(): os.replace(bak, sd)
  shutil.rmtree(stg, ignore_errors=True)
  raise
 if bak.exists(): shutil.rmtree(bak, ignore_errors=True)
 csha = str(ent.get("candidate_sha256") or "")
 if csha and csha not in idx["tombstones"].setdefault(slug, []): idx["tombstones"][slug].append(csha)
 _sm_save(proj, idx)
 return _emit({"ok": True, "slug": slug, "restored_sha256": ent["base_sha256"], "tombstoned": csha})
def cmd_find(args: argparse.Namespace) -> int:
 from runtime import skills_lock_v2
 proj = _proj(args.root)
 hits = skills_lock_v2.find_capabilities_offline(" ".join(args.query), proj, limit=args.limit)
 return _emit({"ok": True, "count": len(hits), "telemetry_disabled": True, "results": hits})
def cmd_lock(args: argparse.Namespace) -> int:
 from runtime import skills_lock_v2
 proj = _proj(args.root)
 if args.verify:
  res = skills_lock_v2.reconcile_skills_lock_v2(proj, lock_rel=args.lock_file)
  return _emit(res, EXIT_OK if res["ok"] else EXIT_FAIL)
 res = skills_lock_v2.write_skills_lock_v2(proj, lock_rel=args.lock_file, source=args.source, source_type=args.source_type, commit=args.commit)
 return _emit(res)
def cmd_wellknown(args: argparse.Namespace) -> int:
 from runtime import skills_lock_v2
 proj = _proj(args.root)
 sdirs = [p for p in sorted((proj / "harness/skills").iterdir()) if (p / "SKILL.md").is_file()]
 doc = skills_lock_v2.emit_wellknown_index_v2(sdirs)
 if args.output:
  out = Path(args.output); out.parent.mkdir(parents=True, exist_ok=True)
  out.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
 return _emit({"ok": True, "schema": doc["$schema"], "count": len(doc["skills"]), "output": str(args.output or "")})
def cmd_export_bot(args: argparse.Namespace) -> int:
 from runtime import skill_bot_compat, skill_lint
 proj = _proj(args.root)
 cand = Path(args.slug)
 if cand.exists() or cand.is_symlink():
  if skill_bot_compat._is_link_or_junction(cand) or skill_bot_compat._is_link_or_junction(cand / "SKILL.md"):
   return _emit({"ok": False, "error": f"refusing symlinked skill path: {args.slug}"}, EXIT_FAIL)
  sdir = cand if cand.is_dir() and (cand / "SKILL.md").is_file() else None
 else:
  if not skill_lint._SLUG.fullmatch(args.slug):
   return _emit({"ok": False, "error": f"invalid skill slug: {args.slug}"}, EXIT_FAIL)
  sdir = _find_skill(proj, args.slug)
 if sdir is None:
  return _emit({"ok": False, "error": f"skill not found: {args.slug}"}, EXIT_FAIL)
 if skill_bot_compat._is_link_or_junction(sdir) or skill_bot_compat._is_link_or_junction(sdir / "SKILL.md"):
  return _emit({"ok": False, "error": f"refusing symlinked skill path: {sdir}"}, EXIT_FAIL)
 resolved = sdir.resolve()
 vals, _, _, _ = skill_lint.parse_frontmatter_strict((sdir / "SKILL.md").read_text(encoding="utf-8", errors="replace"))
 fm_slug = vals.get("name", "").strip() or resolved.name
 reserved_cfg, aliases_cfg = skill_bot_compat.load_reserved_names()
 aliases_ci = {k.casefold(): v for k, v in aliases_cfg.items()}
 alias = args.alias or aliases_ci.get(fm_slug.casefold()) or aliases_ci.get(resolved.name.casefold())
 reserved = set(reserved_cfg) | set(args.reserved or ())
 try:
  prov = skill_bot_compat.export_bot_skill(
  sdir, Path(args.dest), source_repo=args.source_repo, commit_sha=args.commit,
  alias=alias, enforce_lint=not args.no_lint, reserved_names=reserved,
  )
 except ValueError as exc:
  return _emit({"ok": False, "error": str(exc)}, EXIT_FAIL)
 return _emit({"ok": True, "provenance": prov})
def cmd_eval_cleanroom(args: argparse.Namespace) -> int:
 from runtime import skill_bot_compat
 from runtime import skill_evaluator_cleanroom
 from runtime import skill_frontmatter_rsi_codemod
 target = Path(args.file)
 _sys_links = frozenset({"/var", "/tmp", "/etc"}) if sys.platform == "darwin" else frozenset()
 if skill_bot_compat._is_link_or_junction(target) or any(
  p.as_posix() not in _sys_links and skill_bot_compat._is_link_or_junction(p) for p in target.parents
 ):
  return _emit({"ok": False, "error": f"refusing symlinked skill path: {target}"}, EXIT_FAIL)
 if not target.is_file():
  return _emit({"ok": False, "error": f"skill file missing: {target}"}, EXIT_FAIL)
 try:
  if target.stat().st_size > 262144:
   return _emit({"ok": False, "error": f"skill file exceeds 256 KiB cap: {target}"}, EXIT_FAIL)
  md = target.read_text(encoding="utf-8", errors="replace")
 except OSError as exc:
  return _emit({"ok": False, "error": f"cannot read skill file: {exc}"}, EXIT_FAIL)
 parsed = skill_evaluator_cleanroom.parse_frontmatter_strict(md)
 tier1 = skill_evaluator_cleanroom.score_tier1(parsed)
 h15 = skill_evaluator_cleanroom.harness_check_15(parsed, strict_harness=args.strict)
 desc_issues = skill_frontmatter_rsi_codemod.audit_description_portability(parsed.frontmatter.get("description", ""))
 if "OUTER_QUOTED_VALUE:description" in parsed.warnings and "OUTER_QUOTE_WRAPPER" not in desc_issues:
  desc_issues.append("OUTER_QUOTE_WRAPPER")
 if "BLOCK_SCALAR_VALUE:description" in parsed.warnings and "BLOCK_SCALAR_DESCRIPTION" not in desc_issues:
  desc_issues.append("BLOCK_SCALAR_DESCRIPTION")
 ok = bool(tier1["pass"]) and h15["exit_code"] == 0 and not desc_issues
 rc = EXIT_OK if ok else (EXIT_BLOCK if h15["exit_code"] == 2 and bool(tier1["pass"]) and not desc_issues else EXIT_FAIL)
 return _emit({"ok": ok, "tier1": tier1, "harness15": h15, "description_issues": desc_issues}, rc)
def main(argv: list[str] | None = None) -> int:
 ap = argparse.ArgumentParser(prog="chaos-engine tool skill")
 ap.add_argument("--root", type=Path, default=None)
 sub = ap.add_subparsers(dest="cmd", required=True)
 p = sub.add_parser("init"); p.add_argument("slug"); p.add_argument("--scope", choices=("project", "user"), default="project"); p.add_argument("--template", choices=("router", "workflow", "gate"), default="workflow"); p.set_defaults(func=cmd_init)
 p = sub.add_parser("distill"); p.add_argument("--source", required=True); p.add_argument("--slug", required=True); p.add_argument("--spdx", default=""); p.set_defaults(func=cmd_distill)
 p = sub.add_parser("harvest"); p.add_argument("--min-runs", type=int, default=2); p.add_argument("--since-days", type=int, default=14); p.set_defaults(func=cmd_harvest)
 p = sub.add_parser("lint"); p.add_argument("slug", nargs="?"); p.add_argument("--all", action="store_true"); p.add_argument("--strict-v2", action="store_true"); p.add_argument("--enforce-placement", action="store_true"); p.add_argument("--max-zip-entries", type=int, default=88); p.set_defaults(func=cmd_lint)
 p = sub.add_parser("telemetry"); p.add_argument("slug", nargs="?"); p.add_argument("--json", action="store_true"); p.add_argument("--compact", action="store_true"); p.set_defaults(func=cmd_telemetry)
 p = sub.add_parser("evolve"); p.add_argument("slug", nargs="?"); p.add_argument("--due", action="store_true"); p.add_argument("--endpoint", default=None); p.add_argument("--model", default="local"); p.set_defaults(func=cmd_evolve)
 p = sub.add_parser("promote"); p.add_argument("slug"); p.add_argument("--proposal", required=True); p.add_argument("--export-portable", default=None); p.set_defaults(func=cmd_promote)
 p = sub.add_parser("rollback"); p.add_argument("slug"); p.add_argument("--to", default=None); p.set_defaults(func=cmd_rollback)
 p = sub.add_parser("find"); p.add_argument("query", nargs="+"); p.add_argument("--limit", type=int, default=8); p.set_defaults(func=cmd_find)
 p = sub.add_parser("lock"); p.add_argument("--verify", action="store_true"); p.add_argument("--lock-file", default="skills-lock.json"); p.add_argument("--source", default="local"); p.add_argument("--source-type", default="local"); p.add_argument("--commit", default=""); p.set_defaults(func=cmd_lock)
 p = sub.add_parser("well-known"); p.add_argument("--output", default=""); p.set_defaults(func=cmd_wellknown)
 p = sub.add_parser("export-bot"); p.add_argument("slug"); p.add_argument("--dest", required=True); p.add_argument("--alias", default=None); p.add_argument("--source-repo", default="AutomatestHQ/chaos-engine"); p.add_argument("--commit", default="HEAD"); p.add_argument("--reserved", nargs="*", default=[]); p.add_argument("--no-lint", action="store_true"); p.set_defaults(func=cmd_export_bot)
 p = sub.add_parser("eval-cleanroom"); p.add_argument("file"); p.add_argument("--strict", action="store_true"); p.set_defaults(func=cmd_eval_cleanroom)
 ns = ap.parse_args(argv)
 return int(ns.func(ns))
if __name__ == "__main__": raise SystemExit(main())
