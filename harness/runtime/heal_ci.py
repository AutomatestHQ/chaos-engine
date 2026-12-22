"""CI self-heal evidence, RCA, L6+ oracle gate, PR plan (#1040)."""
from __future__ import annotations
import hashlib, json, re, subprocess, sys, tempfile
from pathlib import Path
SCHEMA, MAX_P = "ce-ci-heal.v1", 8192
BUCKETS = ("PRODUCT_REGRESSION", "BENIGN_UI_OR_CONTRACT_DRIFT", "TEST_SYNC_OR_ISOLATION_DEFECT", "INFRA_OR_RUNNER_FLAKE")
_SEC = re.compile(r"(?i)(?:bearer|basic)\s+\S+|\b(?:sk-[A-Za-z0-9_-]{8,}|ghp_[A-Za-z0-9]{8,}|AKIA[0-9A-Z]{8,})|([\"']?(?:passw\w*|pass|pwd|secret|api.?key|token|cookie|auth)\w*[\"']?\s*[:=]\s*)\S+|(\w+://)[^/\s@]+@")
_TRC = re.compile(r"(?i)(?:trace\.zip|1-trace\.\w+|storage[-_]?state\.json|trace\.json|\.har\b)")
_RED = re.compile(r"(?i)\.redacted\.(?:zip|har|json)$|(?:^|/)trace\.redacted$")
_SKP = re.compile(r"@Disabled\b|@Ignore\b|\.skip\s*\(|\b(?:xit|xdescribe)\s*\(|(?:test|it)\.fixme\s*\(|mark\.(?:skip|skipif|xfail)|(?:unittest|pytest)\.skip")
_SLP = re.compile(r"\b(?:Thread|TimeUnit\.\w+|time|asyncio)\.sleep\s*\(|\bwaitForTimeout\s*\(")
_ASR = re.compile(r"^\s*(?:await\s+)?(?:assert\b|expect\(|(?:assert|verify)That\(|(?:self\.|Assert\w*\.)(?:assert\w*|fail)\()")
_JB = lambda d: json.dumps(d, sort_keys=True, separators=(",", ":")).encode()
def redact(x): return _SEC.sub(lambda m: f"{m[1]}[REDACTED]" if m[1] else f"{m[2]}[REDACTED]@" if m[2] else "[REDACTED]", "" if x is None else str(x))
def _sc(o): return {str(k): _sc(v) for k, v in o.items()} if isinstance(o, dict) else [_sc(v) for v in o] if isinstance(o, list) else redact(o) if isinstance(o, str) else o
def _rel(raw):
  s = str(raw or "").replace("\\", "/").strip()
  ps = [p for p in s.split("/") if p not in ("", ".")]
  if not ps or "\x00" in s or s[0] == "/" or re.match(r"^[A-Za-z]:", s) or ".." in ps: raise ValueError("bad_path")
  return "/".join(ps)
def _read_bounded(p: Path, limit: int = 2 << 20) -> bytes:
  with p.open("rb") as fh: return fh.read(limit)
def _ld(src):
  if isinstance(src, dict): return src
  p = Path(str(src))
  if p.is_symlink(): raise ValueError("symlink")
  if p.is_file(): return json.loads(_read_bounded(p).decode("utf-8"))
  out = {"attachments": []}
  for fp in sorted(p.iterdir()):
    if fp.is_symlink() or not fp.is_file(): raise ValueError("symlink")
    if fp.suffix.lower() != ".json": out["attachments"].append(fp.name); continue
    d = json.loads(_read_bounded(fp).decode("utf-8"))
    out["oculix" if "oculix" in fp.name.lower() or "visual_diff" in d else "allure" if "statusDetails" in d or "fullName" in d else "meta"] = d
  return out
def ingest_evidence(src):
  r = _ld(src); al, ox = r.get("allure") or r, r.get("oculix") or r; sd = al.get("statusDetails") or {}
  rn = lambda u: n if not _TRC.search(n := _rel(u)) or _RED.search(n) else (Path(n).parent / (f"{Path(n).stem}.redacted{e}" if (e := Path(n).suffix.lower()) in (".zip", ".har", ".json") else "trace.redacted")).as_posix().lstrip("./")
  at = [rn(x["source"] if isinstance(x, dict) else x) for x in (r.get("attachments") or []) + (al.get("attachments") or []) if x]
  pk = _sc({"schema": SCHEMA, "test_name": str(al.get("fullName") or r.get("test_name") or "")[:300], "message": str(sd.get("message") or r.get("message") or "")[:2000], "trace": str(sd.get("trace") or r.get("trace") or "")[:3000], "http_status": r.get("http_status"), "job_steps": r.get("job_steps"), "db_invariant_broken": bool(r.get("db_invariant_broken")), "business_rule_violation": bool(r.get("business_rule_violation")), "verified_drift_commit": bool(r.get("verified_drift_commit")), "oculix": {"ui_equivalent": bool(ox.get("ui_equivalent")), "iou": ox.get("iou")}, "bidi_logs": list(r.get("bidi_logs") or ())[:16], "attachments": at[:24], "truncated": False})
  if len(_JB(pk)) > MAX_P:
    pk["truncated"] = True
    for k in ("trace", "message", "bidi_logs", "attachments"):
      while len(_JB(pk)) > MAX_P and pk[k]: pk[k] = pk[k][:len(pk[k]) // 2]
  return pk
def build_rca_packet(ev):
  e = _sc(dict(ev)); oc = e.get("oculix") or {}; m = str(e.get("message") or ""); tx = f"{m}\n{e.get('trace') or ''}\n{' '.join(map(str, e.get('bidi_logs') or ()))}"
  hs, st, iu = e.get("http_status"), e.get("job_steps"), oc.get("iou")
  dr = e.get("verified_drift_commit") or oc.get("ui_equivalent") or (isinstance(iu, (int, float)) and not isinstance(iu, bool) and iu >= 0.8)
  i = 0 if (type(hs) is int and 500 <= hs <= 599) or e.get("db_invariant_broken") or e.get("business_rule_violation") or re.search(r"(?i)\b(?:http[/ ]*5\d\d|invariant|constraint|integrity|business[ _.-]rule)\b", tx) else 3 if (type(st) is int and st == 0) or re.search(r"(?i)\b(?:vm reclaim|runner lost|steps=0|429|rate.limit|eaddrinuse|econnreset|enotfound)\b", tx) else 1 if re.search(r"(?i)\b(?:nosuchelement|locator|selector|aria-label|data-testid|drift|renamed)\b", tx) and dr else 2 if re.search(r"(?i)\b(?:stale|intercepted|not interactable|race|shared state|teardown|explicit wait)\b", tx) else 0
  return {"schema": SCHEMA, "fingerprint": hashlib.sha256(_JB([e.get("test_name") or "", m.splitlines()[0] if m else ""])).hexdigest(), "bucket": BUCKETS[i], "eligible_for_pr": i in (1, 2), "auto_heal_allowed": i in (1, 2)}
def check_oracle_and_proof(pt, *, patch_sha256, witnesses=(), green_passes=0, owner_authorized=False, planted_killed=None, planted_total=None):
  t = str(pt or ""); sh = hashlib.sha256(t.encode()).hexdigest(); rs = []
  ad = [l[1:] for l in t.splitlines() if l.startswith("+") and not l.startswith("+++")]
  rm = [l[1:] for l in t.splitlines() if l.startswith("-") and not l.startswith("---")]
  aa, ar = sum(bool(_ASR.search(l)) for l in ad), sum(bool(_ASR.search(l)) for l in rm)
  wok = bool(witnesses) and all(isinstance(w, dict) and w.get("ok") is True for w in witnesses)
  for b, k in ((not t.strip(), "empty_patch"), (str(patch_sha256 or "").lower() != sh, "sha_mismatch"), (aa < ar and not owner_authorized, "l6_oracle"), (sum(l.count(".knownDefect(") for l in rm) > sum(l.count(".knownDefect(") for l in ad), "known_defect_removed"), (any(_SKP.search(l) for l in ad), "skip_added"), (any(_SLP.search(l) for l in ad), "sleep_added"), (not wok, "witness_failed"), (type(green_passes) is not int or green_passes < 3, "min_green_3"), ((planted_killed is not None or planted_total is not None) and not (type(planted_killed) is int and type(planted_total) is int and planted_total > 0 and planted_killed >= planted_total), "oracle_insensitive")):
    if b: rs.append(k)
  return {"allow": not rs, "reasons": rs, "patch_sha256": sh, "touched_files": list(dict.fromkeys(re.findall(r"(?m)^\+\+\+ b/(\S+)", t)))}
def build_pr_plan(rca, proof, *, rollback_sha, patch_text="", artifacts=(), max_files=3, max_lines=120, draft=True, auto_merge=False, human_approved=False, max_approvals=1):
  fs = list(dict.fromkeys(re.findall(r"(?m)^\+\+\+ b/(\S+)", patch_text))) if patch_text else list(proof.get("touched_files") or ())
  ln = sum(1 for l in patch_text.splitlines() if l[:1] in "+-" and l[:3] not in ("+++", "---"))
  rs = [k for b, k in ((rca.get("eligible_for_pr") is not True, "rca_blocked"), (proof.get("allow") is not True, "proof_failed"), (not re.fullmatch(r"[0-9a-fA-F]{7,40}", str(rollback_sha or "")), "bad_rollback_sha"), (type(max_approvals) is not int or max_approvals != 1, "max_approvals"), (len(fs) > max_files or ln > max_lines, "blast_cap"), (not draft and not human_approved, "draft_required"), (auto_merge and not human_approved, "approval_required")) if b]
  if any((_TRC.search(n := _rel(x["name"] if isinstance(x, dict) else x)) and not _RED.search(n)) for x in artifacts): rs.append("UNREDACTED_TRACE_UPLOAD_DENY")
  return {"schema": SCHEMA, "eligible": not rs, "draft": bool(draft), "max_approvals": 1, "rollback_sha": rollback_sha, "bucket": rca.get("bucket"), "reasons": rs}
def record_heal_effect(wal_db: Path, *, act_id: str, step_seq: int, payload: dict, digest: str) -> dict:
  from runtime.wal_journal import assert_nothing_lost, begin_mutating_effect, complete_mutating_effect, open_journal, tool_call_digest
  con = open_journal(wal_db)
  try:
    sha = tool_call_digest("heal_ci", payload)
    beg = begin_mutating_effect(con, act_id, step_seq, sha)
    if not beg.get("replay"):
      complete_mutating_effect(con, act_id, step_seq, sha, digest)
    return {"call_sha": sha, "replay": bool(beg.get("replay")), "summary": assert_nothing_lost(con)}
  finally:
    con.close()
def graphify_rca_context(ev: dict, *, db_path: Path | None = None, root: Path | None = None) -> str:
  from runtime.codegraph_wal import graph_slice
  return graph_slice(str(ev.get("test_name") or ev.get("message") or ""), Path(root or Path.cwd()), db_path=db_path)
def detached_replay(repo: Path, patch_text: str, test_cmd: list[str], *, runs: int = 3, timeout_s: float = 60.0) -> dict:
  repo = Path(repo)
  rb = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
  with tempfile.TemporaryDirectory() as td:
    wt = Path(td) / "wt"
    subprocess.check_call(["git", "-C", str(repo), "worktree", "add", "--detach", str(wt), rb], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
      if patch_text.strip():
        pf = Path(td) / "fix.patch"; pf.write_text(patch_text, encoding="utf-8")
        subprocess.check_call(["git", "-C", str(wt), "apply", str(pf)])
      ok = 0
      for _ in range(max(1, int(runs))):
        try:
          if subprocess.run(test_cmd, cwd=str(wt), capture_output=True, check=False, timeout=timeout_s).returncode == 0:
            ok += 1
        except subprocess.TimeoutExpired:
          pass
      return {"rollback_sha": rb, "green_passes": ok, "runs": max(1, int(runs))}
    finally:
      subprocess.run(["git", "-C", str(repo), "worktree", "remove", "--force", str(wt)], capture_output=True, check=False)
def main(argv=None):
  a = list(sys.argv[1:] if argv is None else argv)
  if not a or a[0] in ("-h", "--help"): print("usage: tool.py heal-ci [--run DIR|FILE | ingest|rca|gate|plan|replay PATH]"); return 0 if a else 2
  cmd, tgt = ("rca", a[1]) if a[0] == "--run" and len(a) > 1 else (a[0], a[1] if len(a) > 1 else None)
  d = _ld(tgt) if tgt and tgt != "-" else json.loads(sys.stdin.read() or "{}")
  if cmd in ("ingest", "rca"):
    ev = ingest_evidence(d)
    if cmd == "ingest": print(json.dumps(ev)); return 0
    pkt = build_rca_packet(ev); pkt["graph_context"] = graphify_rca_context(ev, db_path=Path(d["db_path"]) if d.get("db_path") else None)
    print(json.dumps(pkt)); return 0
  if cmd == "gate": r = check_oracle_and_proof(d.get("patch_text", ""), patch_sha256=d.get("patch_sha256", ""), witnesses=d.get("witnesses", ()), green_passes=d.get("green_passes", 0), owner_authorized=bool(d.get("owner_authorized")), planted_killed=d.get("planted_killed"), planted_total=d.get("planted_total")); print(json.dumps(r)); return 0 if r["allow"] else 1
  if cmd == "plan":
    r = build_pr_plan(d["rca"], d["proof"], rollback_sha=d.get("rollback_sha", ""), patch_text=d.get("patch_text", ""), artifacts=d.get("artifacts", ()))
    if d.get("wal_db"): record_heal_effect(Path(d["wal_db"]), act_id=str(d.get("act_id") or "heal-plan"), step_seq=1, payload=r, digest=hashlib.sha256(_JB(r)).hexdigest())
    print(json.dumps(r)); return 0 if r["eligible"] else 1
  if cmd == "replay":
    r = detached_replay(Path(d["repo"]), d.get("patch_text", ""), list(d["test_cmd"]), runs=int(d.get("runs", 3)))
    if d.get("wal_db"): record_heal_effect(Path(d["wal_db"]), act_id=str(d.get("act_id") or "heal-replay"), step_seq=1, payload=r, digest=hashlib.sha256(_JB(r)).hexdigest())
    print(json.dumps(r)); return 0 if r["green_passes"] >= 3 else 1
  return 2
if __name__ == "__main__": raise SystemExit(main())
