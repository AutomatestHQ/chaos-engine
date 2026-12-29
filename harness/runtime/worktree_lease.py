"""INV-03 symbol-hash leases, 6-stage merge-tree pre-flight, ancestry lock, gotcha harvest."""
from __future__ import annotations
import argparse, ast, datetime as dt, hashlib, json, os, re, shutil, subprocess, sys  # nosec B404
from pathlib import Path
from collections.abc import Callable
SCHEMA_VERSION = 1
_CALVER_TAG_RE = re.compile(r"^v\d+\.\d{8}\.\d+$")
DEFAULT_20261229_BACKFILL: tuple[dict[str, str], ...] = (
    {"repo": "AutomatestHQ/chaos-vr", "tag": "v1.20261229.11", "base_ref": "origin/main"},
    {"repo": "AutomatestHQ/chaos-terminal", "tag": "v4.20261229.9", "base_ref": "origin/main"},
    {"repo": "AutomatestHQ/chaos-control", "tag": "v4.20261229.8", "base_ref": "origin/main"},
)
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_GIT_KEEP = frozenset({"GIT_TERMINAL_PROMPT", "GIT_ASKPASS", "GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL"})
_GIT_REF_OK = re.compile(r"^[A-Za-z0-9._/@^{}~:-]+$")
_LANG = {".py": "py", ".ts": "ts", ".tsx": "ts", ".js": "ts", ".jsx": "ts", ".mjs": "ts", ".cjs": "ts", ".java": "java", ".kt": "java", ".go": "go", ".rs": "rs"}
_DECL = {
    "ts": re.compile(r"^(?:export\s+(?:default\s+)?)?(?:async\s+)?(?:abstract\s+)?(function|class|interface|type|enum)\s+([A-Za-z_$][\w$]*)", re.M),
    "java": re.compile(r"^(?:public|private|protected|abstract|final|sealed|\s)*(class|interface|enum|record)\s+([A-Za-z_]\w*)", re.M),
    "go": re.compile(r"^(func|type)\s+(?:\([^)]*\)\s*)?([A-Za-z_]\w*)", re.M),
    "rs": re.compile(r"^(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?(?:unsafe\s+)?(fn|struct|enum|trait|type)\s+([A-Za-z_]\w*)", re.M),
}
def _safe_ref(ref: str) -> str:
    r = str(ref or "").strip()
    if not r or r.startswith("-") or not _GIT_REF_OK.fullmatch(r):
        raise ValueError(f"invalid git ref: {ref!r}")
    return r
def _sub(cmd: list[str], cwd: Path, timeout: int = 30) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_") or k in _GIT_KEEP}
    try:
        return subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, check=False)  # nosec B603
    except subprocess.TimeoutExpired as exc:
        return subprocess.CompletedProcess(cmd, 124, "", str(exc))
    except OSError as exc:
        return subprocess.CompletedProcess(cmd, 127, "", str(exc))
def run_git(cwd: Path, *args: str, timeout: int = 30) -> subprocess.CompletedProcess[str]:
    g = shutil.which("git")
    from runtime.git_safe import git_safe_argv
    return _sub(git_safe_argv(g, *args), Path(cwd), timeout) if g else subprocess.CompletedProcess(["git", *args], 127, "", "git not found")
def _h(s: str) -> str: return hashlib.sha256(s.encode("utf-8", errors="replace")).hexdigest()
def _norm(p: str) -> str: return p.replace("\\", "/").lstrip("./")
def hash_symbol(salt: str, rel: str, kind: str, sym: str) -> str: return _h(f"{salt}\0{_norm(rel)}\0{kind}\0{sym}")
def hash_path(salt: str, rel: str) -> str: return _h(f"{salt}\0{_norm(rel)}")
def _bodies(rel: str, src: str) -> dict[tuple[str, str], str]:
    lang = _LANG.get(Path(rel).suffix.lower(), "")
    if not lang or not src: return {}
    if lang == "py":
        try: tree = ast.parse(src)
        except SyntaxError: return {}
        return {("class" if isinstance(n, ast.ClassDef) else "function", n.name): _h(ast.dump(n))
                for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))}
    ms = list(_DECL[lang].finditer(src))
    return {(m.group(1), m.group(2)): _h(re.sub(r"\s+", " ", src[m.start():ms[i + 1].start() if i + 1 < len(ms) else len(src)]).strip()) for i, m in enumerate(ms)}
def extract_symbols(rel: str, src: str) -> list[tuple[str, str]]: return sorted(_bodies(rel, src))
def _changed_files(repo: Path, a: str, b: str) -> list[str]:
    r = run_git(repo, "diff", "--name-only", f"{a}..{b}")
    return sorted({_norm(x.strip()) for x in r.stdout.splitlines() if x.strip()}) if r.returncode == 0 else []
def _changed_syms(repo: Path, a: str, b: str, rel: str) -> set[tuple[str, str]]:
    ba, bb = (_bodies(rel, r.stdout if r.returncode == 0 else "") for r in (run_git(repo, "show", f"{a}:{rel}"), run_git(repo, "show", f"{b}:{rel}")))
    return {k for k in ba.keys() | bb.keys() if ba.get(k) != bb.get(k)}
def build_lease_payload(repo: Path, base_ref: str, head_ref: str = "HEAD", *, repo_salt: str = "") -> dict:
    repo = Path(repo)
    br, hr = run_git(repo, "rev-parse", "--verify", "--end-of-options", _safe_ref(base_ref)), run_git(repo, "rev-parse", "--verify", "--end-of-options", _safe_ref(head_ref))
    base, head = (br.stdout.strip() if br.returncode == 0 else ""), (hr.stdout.strip() if hr.returncode == 0 else "")
    if not base or not head: raise ValueError(f"unresolved ref: {base_ref!r}/{head_ref!r}")
    mb = run_git(repo, "merge-base", base, head).stdout.strip() or base
    touched = _changed_files(repo, mb, head)
    fh = sorted({hash_path(repo_salt, r) for r in touched})
    sh = sorted({hash_symbol(repo_salt, r, k, n) for r in touched for k, n in _changed_syms(repo, mb, head, r)})
    if not all(_HEX64.fullmatch(x) for x in fh + sh): raise RuntimeError("INV-03 digest check failed")
    return {"schema_version": SCHEMA_VERSION, "base_sha": base, "head_sha": head, "file_hashes": fh, "symbol_hashes": sh}
def _conflicts(res: subprocess.CompletedProcess[str]) -> tuple[str, list[str]]:
    lines = [x.strip() for x in res.stdout.splitlines() if x.strip()]
    oid = lines[0] if lines else ""
    if res.returncode == 0: return oid, []
    return oid, sorted({
        _norm(ln.rsplit(" in ", 1)[1].strip()) if ln.startswith(("CONFLICT ", "Auto-merging ")) and " in " in ln else _norm(ln)
        for ln in lines[1:]
        if (ln.startswith(("CONFLICT ", "Auto-merging ")) and " in " in ln) or ("\t" not in ln and " " not in ln and ("/" in ln or "." in ln))
    })
def preflight_merge(repo: Path, worktree_head: str = "HEAD", target_ref: str = "main", *, repo_salt: str = "", verify_cmd: list[str] | None = None) -> dict:
    repo = Path(repo)
    hr, tr = run_git(repo, "rev-parse", "--verify", "--end-of-options", _safe_ref(worktree_head)), run_git(repo, "rev-parse", "--verify", "--end-of-options", _safe_ref(target_ref))
    head, tgt = (hr.stdout.strip() if hr.returncode == 0 else ""), (tr.stdout.strip() if tr.returncode == 0 else "")
    if not head or not tgt: return {"ok": False, "reason": "unresolved-ref", "stages": []}
    base = run_git(repo, "merge-base", tgt, head).stdout.strip()
    if not base: return {"ok": False, "reason": "no-merge-base", "stages": []}
    overlap = sorted(set(_changed_files(repo, base, head)) & set(_changed_files(repo, base, tgt)))
    cols = sorted({hash_symbol(repo_salt, r, k, n) for r in overlap for k, n in (_changed_syms(repo, base, head, r) & _changed_syms(repo, base, tgt, r))})
    mt = run_git(repo, "merge-tree", "--write-tree", "--name-only", tgt, head)
    oid, cfiles = _conflicts(mt)
    mt_ok, auto_ok = mt.returncode == 0, mt.returncode == 0 and not cols
    vrc = _sub(verify_cmd, repo, 120).returncode if verify_cmd else None
    vok, anc = vrc in (None, 0), run_git(repo, "merge-base", "--is-ancestor", head, tgt).returncode == 0
    stages = [
        {"stage": 1, "name": "evolution_delta", "ok": True, "overlap": len(overlap)},
        {"stage": 2, "name": "symbol_overlap", "ok": not cols, "collisions": len(cols)},
        {"stage": 3, "name": "merge_tree_probe", "ok": mt_ok, "conflicts": len(cfiles)},
        {"stage": 4, "name": "hunk_classify", "ok": auto_ok, "ambiguous": len(cfiles)},
        {"stage": 5, "name": "resolver_escalation", "ok": auto_ok, "escalated": not auto_ok},
        {"stage": 6, "name": "receipt_ancestry", "ok": vok, "is_ancestor": anc},
    ]
    return {"schema_version": SCHEMA_VERSION, "ok": auto_ok and vok, "base_sha": base, "head_sha": head, "target_sha": tgt,
            "tree_oid": oid, "merge_tree_ok": mt_ok, "overlap_file_hashes": [hash_path(repo_salt, f) for f in overlap],
            "conflict_file_hashes": [hash_path(repo_salt, f) for f in cfiles], "collision_hashes": cols,
            "symbol_collision_count": len(cols), "auto_resolvable": auto_ok, "escalate_resolver": not auto_ok,
            "is_ancestor": anc, "verify_rc": vrc, "stages": stages}
def check_cleanup_allowed(repo: Path, worktree_path: Path, target_branch: str = "main", *, remote_authorized: bool | None = None) -> tuple[bool, str, str]:
    repo_p, wt = Path(repo), Path(worktree_path)
    if wt.is_symlink() or not wt.is_dir(): return False, "worktree-missing-or-symlink", ""
    if wt.resolve() == repo_p.resolve(): return False, "refuse-main-checkout", ""
    listed = run_git(repo_p, "worktree", "list", "--porcelain")
    wt_paths = {Path(ln[9:]).resolve() for ln in listed.stdout.splitlines() if ln.startswith("worktree ")} if listed.returncode == 0 else set()
    if wt.resolve() not in wt_paths: return False, "not-registered-worktree", ""
    hr = run_git(wt, "rev-parse", "HEAD"); head = hr.stdout.strip()
    if hr.returncode != 0 or not head: return False, "unreadable-head", ""
    if run_git(repo_p, "merge-base", "--is-ancestor", "--", head, _safe_ref(target_branch)).returncode != 0: return False, "unmerged-head", head
    st = run_git(wt, "status", "--porcelain")  # excludes '!!' gitignored caches
    if st.returncode != 0: return False, "status-failed", head
    if st.stdout.strip(): return False, "dirty-worktree", head
    return (False, "remote-receipt-missing", head) if remote_authorized is False else (True, "ok", head)
def cleanup_worktree(repo: Path, worktree_path: Path, target_branch: str = "main", *, remote_authorized: bool | None = None) -> dict:
    repo, wt = Path(repo), Path(worktree_path)
    ok, reason, head = check_cleanup_allowed(repo, wt, target_branch, remote_authorized=remote_authorized)
    if not ok: return {"ok": False, "reason": reason, "head_sha": head, "removed": False}
    res = run_git(repo, "worktree", "remove", str(wt))  # refuse force to avoid TOCTOU dirty wipe
    if res.returncode != 0: return {"ok": False, "reason": res.stderr.strip() or "remove-failed", "head_sha": head, "removed": False}
    run_git(repo, "worktree", "prune")
    return {"ok": True, "reason": "ok", "head_sha": head, "removed": True}
def harvest_gotcha(reason: str, *, symbols: list[str] | None = None, conflict_files: list[str] | None = None, strike_count: int = 2, repo_salt: str = "", out_path: Path | None = None) -> dict:
    summary = re.sub(r"\s+", " ", str(reason)).strip()[:240]
    sh = sorted({hash_symbol(repo_salt, "*", "symbol", s) for s in (symbols or []) if s})
    fh = sorted({hash_path(repo_salt, f) for f in (conflict_files or []) if f})
    cap = {"schema_version": SCHEMA_VERSION, "kind": "merge_hazard", "strike_count": int(strike_count), "summary": summary,
           "symbol_hashes": sh, "file_hashes": fh, "fingerprint_sha256": _h(json.dumps([summary, sh, fh], separators=(",", ":"))),
           "created_at": dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z")}
    if out_path is not None:
        t = Path(out_path); t.parent.mkdir(parents=True, exist_ok=True)
        with t.open("a", encoding="utf-8", errors="replace") as f: f.write(json.dumps(cap, sort_keys=True) + "\n")
    return cap
def _status_non_state_lines(stdout: str) -> tuple[list[str], list[str]]:
 u, s = [], []
 for raw in (stdout or "").splitlines():
  if not raw.strip(): continue
  rel = raw[3:].strip().strip('"').replace("\\", "/")
  (s if rel == ".chaos-engine-state" or rel.startswith(".chaos-engine-state/") else u).append(raw)
 return u, s
def _check_delete_guard_safe(repo: Path, wt: Path) -> tuple[bool, str]:
 try:
  from runtime import delete_guard as dg
  if hasattr(dg, "is_protected_path") and dg.is_protected_path(wt): return False, "delete-guard-protected"
 except Exception: pass
 return (False, "delete-guard-protected") if (".chaos-engine" in wt.parts or wt.name in {".git", ".chaos-engine", ".chaos-engine-state"}) else (True, "ok")
def prune_stale_merged_worktrees(repo: Path, target_branch: str = "origin/main", *, dry_run: bool = False, include_prefixes: tuple[str, ...] = ()) -> dict:
 """Safely prune stale merged secondary worktrees without --force, respecting delete guards."""
 rp = Path(repo).resolve()
 lst = run_git(rp, "worktree", "list", "--porcelain")
 if lst.returncode != 0: return {"ok": False, "reason": lst.stderr.strip() or "worktree-list-failed", "pruned": [], "skipped": []}
 pruned, skipped, primary = [], [], None
 pfx = tuple(Path(p).resolve() for p in include_prefixes if str(p).strip())
 for ln in lst.stdout.splitlines():
  if not ln.startswith("worktree "): continue
  wt = Path(ln[9:].strip())
  try: res = wt.resolve()
  except OSError: skipped.append({"path": str(wt), "reason": "unresolvable"}); continue
  if primary is None: primary = res
  if res == rp or res == primary: continue
  if pfx and not any(res.is_relative_to(px) for px in pfx): skipped.append({"path": str(wt), "reason": "outside-prefix"}); continue
  dg_ok, dg_r = _check_delete_guard_safe(rp, res)
  if not dg_ok: skipped.append({"path": str(wt), "reason": dg_r}); continue
  if wt.is_symlink() or not wt.is_dir(): skipped.append({"path": str(wt), "reason": "worktree-missing-or-symlink"}); continue
  hr = run_git(wt, "rev-parse", "HEAD"); head = hr.stdout.strip()
  if hr.returncode != 0 or not head: skipped.append({"path": str(wt), "reason": "unreadable-head"}); continue
  if run_git(rp, "merge-base", "--is-ancestor", "--", head, _safe_ref(target_branch)).returncode != 0: skipped.append({"path": str(wt), "reason": "unmerged-head", "head_sha": head}); continue
  st = run_git(wt, "status", "--porcelain")
  if st.returncode != 0: skipped.append({"path": str(wt), "reason": "status-failed", "head_sha": head}); continue
  ud, so = _status_non_state_lines(st.stdout)
  if ud: skipped.append({"path": str(wt), "reason": "dirty-worktree", "head_sha": head}); continue
  if so: skipped.append({"path": str(wt), "reason": "state-dir-present-no-force", "head_sha": head}); continue
  if dry_run: pruned.append({"path": str(wt), "head_sha": head, "removed": False, "dry_run": True}); continue
  rem = run_git(rp, "worktree", "remove", str(wt))
  if rem.returncode != 0: skipped.append({"path": str(wt), "reason": rem.stderr.strip() or "remove-failed", "head_sha": head}); continue
  pruned.append({"path": str(wt), "head_sha": head, "removed": True})
 if not dry_run and pruned: run_git(rp, "worktree", "prune")
 return {"ok": True, "dry_run": bool(dry_run), "target_branch": target_branch, "pruned": pruned, "skipped": skipped}
def _atomic_write_bytes(path: Path, raw: bytes) -> None:
 path.parent.mkdir(parents=True, exist_ok=True)
 tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
 try:
  tmp.write_bytes(raw)
  os.replace(tmp, path)
 except BaseException:
  tmp.unlink(missing_ok=True)
  raise
def _atomic_write_json(path: Path, data: dict) -> None:
 _atomic_write_bytes(path, (json.dumps(data, indent=2, sort_keys=True) + "\n").encode("utf-8"))
def calver_atomic_release(repo: Path, tag: str, commit: str = "HEAD", *, remote: str = "origin", base_ref: str = "origin/main", message: str = "", meta_path: Path | None = None, upload_fn: Callable[[dict], None] | None = None, rollback_on_upload_fail: bool = True, dry_run: bool = False, allow_local_remote: bool = False) -> dict:
 """Verify commit on base_ref, create+push annotated CalVer tag, write RELEASE_META.json before Drive upload."""
 rp, ts = Path(repo), str(tag or "").strip()
 if not _CALVER_TAG_RE.fullmatch(ts): return {"ok": False, "reason": "invalid-calver-tag", "tag": ts, "uploaded": False}
 cr, br = run_git(rp, "rev-parse", "--verify", "--end-of-options", _safe_ref(commit)), run_git(rp, "rev-parse", "--verify", "--end-of-options", _safe_ref(base_ref))
 csha, bsha = (cr.stdout.strip() if cr.returncode == 0 else ""), (br.stdout.strip() if br.returncode == 0 else "")
 if not csha or not bsha: return {"ok": False, "reason": "unresolved-ref", "tag": ts, "uploaded": False}
 if run_git(rp, "merge-base", "--is-ancestor", "--", csha, bsha).returncode != 0: return {"ok": False, "reason": "commit-not-on-base", "tag": ts, "commit_sha": csha, "base_ref": base_ref, "uploaded": False}
 lt = run_git(rp, "tag", "-l", "--", ts)
 if lt.returncode == 0 and ts in {ln.strip() for ln in lt.stdout.splitlines() if ln.strip()}: return {"ok": False, "reason": "duplicate-tag", "tag": ts, "uploaded": False}
 po = ("-c", "protocol.file.allow=always") if allow_local_remote else ()
 rt = run_git(rp, *po, "ls-remote", "--tags", _safe_ref(remote), f"refs/tags/{ts}")
 if rt.returncode != 0: return {"ok": False, "reason": f"remote-query-failed: {rt.stderr.strip()}", "tag": ts, "uploaded": False}
 if rt.stdout.strip(): return {"ok": False, "reason": "duplicate-tag", "tag": ts, "uploaded": False}
 if dry_run: return {"ok": True, "dry_run": True, "tag": ts, "commit_sha": csha, "base_ref": base_ref, "uploaded": False}
 tg = run_git(rp, "tag", "-a", ts, "-m", message.strip() or f"Release {ts}", csha)
 if tg.returncode != 0: return {"ok": False, "reason": tg.stderr.strip() or "tag-create-failed", "tag": ts, "uploaded": False}
 tr = run_git(rp, "rev-parse", "--verify", f"refs/tags/{ts}")
 tsha = tr.stdout.strip() if tr.returncode == 0 else ""
 if not tsha:
  dl = run_git(rp, "tag", "-d", ts)
  return {"ok": False, "reason": "tag-sha-unresolvable", "tag": ts, "rolled_back": dl.returncode == 0, "uploaded": False}
 ps = run_git(rp, *po, "push", _safe_ref(remote), f"refs/tags/{ts}")
 if ps.returncode != 0:
  dl = run_git(rp, "tag", "-d", ts)
  return {"ok": False, "reason": f"tag-push-failed: {ps.stderr.strip()}", "tag": ts, "tag_sha": tsha, "rolled_back": dl.returncode == 0, "uploaded": False}
 meta = {"schema_version": SCHEMA_VERSION, "tag": ts, "tag_sha": tsha, "commit_sha": csha, "base_ref": base_ref, "remote": remote, "tagged_at": dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z")}
 tm = Path(meta_path) if meta_path is not None else (rp / "RELEASE_META.json")
 prior_meta = tm.read_bytes() if tm.is_file() else None
 _atomic_write_json(tm, meta)
 if upload_fn is not None:
  try: upload_fn(meta)
  except Exception as exc:
   rolled = False
   if rollback_on_upload_fail:
    r1, r2 = run_git(rp, *po, "push", _safe_ref(remote), f":refs/tags/{ts}"), run_git(rp, "tag", "-d", ts)
    meta_ok = True
    try:
     if prior_meta is not None: _atomic_write_bytes(tm, prior_meta)
     else: tm.unlink(missing_ok=True)
    except OSError: meta_ok = False
    rolled = (r1.returncode == 0 and r2.returncode == 0 and meta_ok)
   return {"ok": False, "reason": f"upload-failed: {exc}", "tag": ts, "tag_sha": tsha, "meta_path": str(tm), "rolled_back": rolled, "uploaded": False}
 return {"ok": True, "tag": ts, "tag_sha": tsha, "commit_sha": csha, "meta_path": str(tm), "uploaded": upload_fn is not None}
def backfill_calver_tags(entries: list[dict] | tuple[dict, ...] = DEFAULT_20261229_BACKFILL, *, dry_run: bool = True, allow_local_remote: bool = False) -> dict:
 out = []
 for it in entries:
  rp, tag = it.get("repo_path"), str(it.get("tag") or "")
  if not rp or not Path(rp).is_dir(): out.append({"repo": it.get("repo", ""), "tag": tag, "ok": False, "reason": "repo-path-missing"}); continue
  r = calver_atomic_release(Path(rp), tag, str(it.get("commit") or it.get("base_ref") or "origin/main"), base_ref=str(it.get("base_ref") or "origin/main"), dry_run=dry_run, allow_local_remote=allow_local_remote)
  out.append({"repo": it.get("repo", str(rp)), "tag": tag, "ok": True, "skipped": "already-tagged"} if (not r["ok"] and r.get("reason") == "duplicate-tag") else {"repo": it.get("repo", str(rp)), **r})
 return {"ok": all(r.get("ok") for r in out), "dry_run": bool(dry_run), "results": out}
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="tool.py worktree")
    sp = ap.add_subparsers(dest="cmd", required=True)
    for nm, req in (("lease", ("--base",)), ("preflight", ()), ("cleanup", ("--worktree",)), ("prune-stale", ()), ("release", ("--tag",)), ("backfill-tags", ()), ("harvest", ("--reason",))):
        p = sp.add_parser(nm); p.add_argument("--repo", default="."); p.add_argument("--salt", default=""); p.add_argument("--out", default="")
        for r in req: p.add_argument(r, required=True)
        if nm in ("lease", "preflight"): p.add_argument("--head", default="HEAD")
        if nm in ("preflight", "cleanup", "prune-stale"): p.add_argument("--target", default="origin/main" if nm == "prune-stale" else "main")
        if nm == "cleanup": p.add_argument("--remote-authorized", choices=("yes", "no", "offline"), default="offline")
        if nm == "prune-stale":
            p.add_argument("--dry-run", action="store_true")
            p.add_argument("--prefix", action="append", default=[])
        if nm == "release":
            p.add_argument("--commit", default="HEAD")
            p.add_argument("--remote", default="origin")
            p.add_argument("--base-ref", default="origin/main")
            p.add_argument("--message", default="")
            p.add_argument("--meta-path", default="")
            p.add_argument("--dry-run", action="store_true")
        if nm == "backfill-tags":
            p.add_argument("--spec-json", default="")
            p.add_argument("--execute", action="store_true")
        if nm == "harvest": p.add_argument("--symbol", action="append", default=[]); p.add_argument("--file", action="append", default=[]); p.add_argument("--strikes", type=int, default=2)
    a = ap.parse_args(argv)
    if a.cmd == "lease": res = build_lease_payload(Path(a.repo), a.base, a.head, repo_salt=a.salt)
    elif a.cmd == "preflight": res = preflight_merge(Path(a.repo), a.head, a.target, repo_salt=a.salt)
    elif a.cmd == "cleanup": res = cleanup_worktree(Path(a.repo), Path(a.worktree), a.target, remote_authorized={"yes": True, "no": False, "offline": None}[a.remote_authorized])
    elif a.cmd == "prune-stale": res = prune_stale_merged_worktrees(Path(a.repo), a.target, dry_run=a.dry_run, include_prefixes=tuple(a.prefix))
    elif a.cmd == "release": res = calver_atomic_release(Path(a.repo), a.tag, a.commit, remote=a.remote, base_ref=a.base_ref, message=a.message, meta_path=Path(a.meta_path) if a.meta_path else None, dry_run=a.dry_run)
    elif a.cmd == "backfill-tags":
        entries = json.loads(Path(a.spec_json).read_text(encoding="utf-8")) if a.spec_json else DEFAULT_20261229_BACKFILL
        res = backfill_calver_tags(entries, dry_run=not a.execute)
    else: res = harvest_gotcha(a.reason, symbols=a.symbol, conflict_files=a.file, strike_count=a.strikes, repo_salt=a.salt, out_path=Path(a.out) if a.out else None)
    txt = json.dumps(res, indent=2)
    if a.out and a.cmd != "harvest": Path(a.out).write_text(txt + "\n", encoding="utf-8")
    print(txt)
    return 0 if a.cmd in ("lease", "harvest") or res.get("ok") else 1
if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
