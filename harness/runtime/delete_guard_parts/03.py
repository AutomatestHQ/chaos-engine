from __future__ import annotations
def _ensure_session_manifest_path(manifest: Path | None) -> Path:
    path = session_manifest_path(manifest)
    if path is not None:
        return Path(path)
    path = Path(tempfile.gettempdir()) / "chaos-engine-sessions" / str(os.getpid()) / SESSION_CREATED_MANIFEST_NAME
    os.environ[SESSION_CREATED_MANIFEST_ENV] = str(path)
    return Path(path)
def _inventory_from_manifest(path: Path, data: dict) -> tuple[object, float, int, list[str], list[str]]:
    """Return started_at, started_f, started_ns, preexist_paths, preexist_inodes after seal check."""
    started_at = data.get("started_at")
    if not isinstance(started_at, (int, float, str)):
        raise PermissionError("session-manifest refused: missing started_at")
    try:
        started_f = float(started_at)
    except (TypeError, ValueError) as exc:
        raise PermissionError("session-manifest refused: bad started_at") from exc
    pre_p = data.get("preexist_paths") if isinstance(data.get("preexist_paths"), list) else None
    pre_i = data.get("preexist_inodes") if isinstance(data.get("preexist_inodes"), list) else None
    if pre_p is None or pre_i is None:
        raise PermissionError("session-manifest refused: missing session-start inventory")
    preexist_paths = [x for x in pre_p if isinstance(x, str) and x.strip()]
    preexist_inodes = [x for x in pre_i if isinstance(x, str) and x.strip()]
    if not _session_seal_ok(path, started_at=str(started_at), preexist_paths=preexist_paths, preexist_inodes=preexist_inodes):
        raise PermissionError("session-manifest refused: seal missing or mismatched")
    try:
        started_ns = int(started_f * 1_000_000_000)
    except (OverflowError, ValueError) as exc:
        raise PermissionError("session-manifest refused: bad started_at") from exc
    return started_at, started_f, started_ns, preexist_paths, preexist_inodes
def _retain_prior_session_entries(path: Path, containment: list[Path]) -> tuple[set[str], dict[str, str]]:
    accepted: set[str] = set()
    proof_by_path: dict[str, str] = {}
    for prior in load_session_created_paths(path):
        if _path_escape_or_symlink_reason(Path(prior), containment):
            continue
        try:
            real = Path(prior)
            st = real.stat()
        except OSError:
            continue
        token = _proof_token(real, st)
        accepted.add(str(real))
        proof_by_path[str(real)] = token
    return accepted, proof_by_path
def _persist_session_manifest(path: Path, *, started_at: object, started_f: float, containment: list[Path], accepted: set[str], proof_by_path: dict[str, str], preexist_path_set: set[str], preexist_inode_set: set[str]) -> Path:
    root_strs = sorted({str(r) for r in containment})
    path_strs = sorted(accepted)
    proof_strs = sorted(proof_by_path[p] for p in path_strs if p in proof_by_path)
    hmac_key = _load_or_create_session_hmac_key(path)
    started_store = started_at if isinstance(started_at, (int, float)) else started_f
    pre_paths_sorted = sorted(preexist_path_set)
    pre_inodes_sorted = sorted(preexist_inode_set)
    payload = {
        "schema": SESSION_MANIFEST_SCHEMA, "started_at": started_store, "roots": root_strs,
        "paths": path_strs, "preexist_paths": pre_paths_sorted, "preexist_inodes": pre_inodes_sorted,
        "proofs": proof_strs,
        "hmac": _sign_manifest(hmac_key, root_strs, path_strs, started_at=str(started_store), preexist_paths=pre_paths_sorted, preexist_inodes=pre_inodes_sorted, proofs=proof_strs),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + chr(10), encoding="utf-8")
    path.chmod(0o600)
    return path
def record_session_created_paths(paths: list, *, manifest: Path | None = None, roots: list | None = None) -> Path:
    """
    Append contained absolute paths to the HMAC-bound session manifest.
    Tool-only writer. Rejects symlinks, traversal, absolute paths outside
    the session scoped dir / worktree containment roots, and any path that
    existed before the session started (inventory / inode / birth-or-ctime).
    Creates parent dirs. Initializes the session-start inventory when missing.
    """
    path = _ensure_session_manifest_path(manifest)
    explicit_roots = [Path(r) for r in (roots or [])]
    if not path.is_file():
        init_session_created_manifest(manifest=path, roots=explicit_roots or None)
    data = _load_manifest_dict(path)
    if data is None:
        raise PermissionError("session-manifest refused: unreadable manifest")
    containment = _resolve_containment_roots(manifest=path, explicit_roots=explicit_roots or None)
    started_at, started_f, started_ns, preexist_paths, preexist_inodes = _inventory_from_manifest(
        path, data
    )
    preexist_path_set = set(preexist_paths)
    preexist_inode_set = set(preexist_inodes)
    accepted, proof_by_path = _retain_prior_session_entries(path, containment)
    for item in paths:
        real_s, token = _refuse_or_proof_new_path(
            Path(os.path.expanduser(str(item))),
            containment=containment,
            preexist_path_set=preexist_path_set,
            preexist_inode_set=preexist_inode_set,
            started_ns=started_ns,
        )
        accepted.add(real_s)
        proof_by_path[real_s] = token
    return _persist_session_manifest(
        path,
        started_at=started_at,
        started_f=started_f,
        containment=containment,
        accepted=accepted,
        proof_by_path=proof_by_path,
        preexist_path_set=preexist_path_set,
        preexist_inode_set=preexist_inode_set,
    )
def session_created_allows(path: Path, *, manifest: Path | None = None) -> bool:
    """
    True when ``path`` is an exact HMAC-verified, contained, session-proven entry.
    Re-checks live floor containment, never-touch, and create-proof at delete
    time, not only at record time. Unproven allowlist entries do not skip
    ``_git_reason``.
    """
    allowed = load_session_created_paths(manifest)
    if not allowed:
        return False
    try:
        real_path = Path(os.path.realpath(path))
        real = str(real_path)
    except OSError:
        return False
    if Path(path).is_symlink():
        return False
    if real not in allowed:
        return False
    manifest_path = session_manifest_path(manifest)
    if manifest_path is None:
        return False
    floors = _floor_containment_roots(manifest_path)
    if _path_escape_or_symlink_reason(real_path, floors):
        return False
    if never_touch(real_path):
        return False
    try:
        st = real_path.stat()
    except OSError:
        return False
    data = _load_manifest_dict(manifest_path)
    if data is None:
        return False
    proofs_raw = data.get("proofs") if isinstance(data.get("proofs"), list) else []
    expected = None
    for item in proofs_raw:
        if isinstance(item, str) and item.startswith(real + "|"):
            expected = item
            break
    if expected is None or expected != _proof_token(real_path, st):
        return False
    return True
def restore_ce_managed_to_primary(
    paths: list,
    *,
    session: Path,
    primary: Path | None = None,
) -> tuple[str, list[str]]:
    """
    Restore CE-managed paths via ``git checkout <primary-sha> -- <paths>``.
    Only paths under ``session/.chaos-engine/``. Never deletes. Never touches
    other worktrees. Returns ``(refusal_or_empty, restored_relpaths)``.
    """
    session = Path(session).resolve()
    session_ce = session / ".chaos-engine"
    if not session_ce.is_dir():
        return f"no .chaos-engine under session `{session}`", []
    if primary is None:
        raw = os.environ.get("CHAOS_ENGINE_PRIMARY", "").strip()
        primary = Path(raw) if raw else None
    if primary is None:
        return "CHAOS_ENGINE_PRIMARY unset", []
    primary = Path(primary).resolve()
    if primary == session:
        return "primary and session are the same checkout; refuse cross-ambiguity", []
    sha = _git(primary, "rev-parse", "HEAD")
    if sha.returncode != 0 or not sha.stdout.strip():
        return f"cannot read primary SHA at `{primary}`", []
    primary_sha = sha.stdout.strip()
    rels: list[str] = []
    for item in paths:
        abs_path = Path(os.path.abspath(os.path.expanduser(str(item))))
        try:
            rel = abs_path.resolve().relative_to(session)
        except ValueError:
            return f"`{abs_path}` is outside session worktree `{session}`", []
        if not str(rel).replace("\\", "/").startswith(".chaos-engine/"):
            return f"`{abs_path}` is not under session .chaos-engine/", []
        if abs_path.resolve().parts[: len(session.parts)] != session.parts:
            return f"`{abs_path}` escapes session worktree", []
        hit = never_touch(abs_path)
        if hit:
            return f"`{abs_path}` is {hit}", []
        rels.append(rel.as_posix())
    if not rels:
        return "no CE-managed paths", []
    git = _git(session, "checkout", primary_sha, "--", *rels)
    if git.returncode != 0:
        detail = (git.stderr or git.stdout or "checkout failed").strip().splitlines()
        return f"git checkout failed: {detail[-1] if detail else 'unknown'}", []
    return "", rels
def ce_managed_revert_allows(path: Path, *, primary: Path | None = None) -> bool:
    """
    Deprecated delete allowlist — always False.
    CE-managed dirt must be restored via ``restore_ce_managed_to_primary``
    (git checkout), never deleted through delete-check.
    """
    return False
def _is_ps_git_args(args: str) -> bool:
 s = args.lstrip(); return bool(s and (re.search(r'^(?:["\']?(?:[^\s"\']*[/\\])?git(?:\.exe)?["\']?)(?:\s|$)', s, re.I) or (s[0] in {'"', "'"} and (e := s.find(s[0], 1)) > 1 and Path(s[1:e].replace("\\", "/")).name.casefold() in {"git", "git.exe"}) or (re.match(r"^(?:[A-Za-z]:[/\\]|[/\\])", s) and any(os.path.isfile(s[:m.end()]) or (not os.path.isfile(s.split(None, 1)[0]) and not re.match(r"^/(?:usr/(?:local/)?)?s?bin/[^/\s]+$", s.split(None, 1)[0]) and not re.search(r"\s[-/\\]", s[:m.end()])) for m in re.finditer(r"(?i)[/\\]git(?:\.exe)?(?=\s|$)", s)))))
def _live_git_for_dir(g: Path, s: Path) -> bool:
 roots, tgts = [g, s], set()
 if g.parent.name == "worktrees" and (gd := g / "gitdir").is_file() and not gd.is_symlink():
  try:
   if (raw := gd.read_text(encoding="utf-8", errors="replace").strip()):
    rp = Path(raw); roots.append((rp if rp.is_absolute() else g / rp).parent)
  except OSError: pass
 for p in roots:
  tgts.add(os.path.abspath(p))
  try: tgts.add(str(p.resolve()))
  except OSError: pass
 hit = lambda x: any(x == t or x.startswith(t.rstrip("/\\") + os.sep) for t in tgts)
 tok_hit = lambda ts: any(hit(v) for t in ts for v in (t, t.split("=", 1)[-1], t[2:] if t.startswith("-C") and len(t) > 2 else ""))
 me, proc, sr = os.getpid(), Path("/proc"), lambda cmd: subprocess.run(cmd, capture_output=True, text=True, timeout=2, check=False)
 if proc.is_dir():
  for e in proc.iterdir():
   if not e.name.isdigit() or int(e.name) == me: continue
   try: a = [x.decode("utf-8", "replace") for x in (e / "cmdline").read_bytes().split(b"\0") if x]
   except OSError: continue
   if not a or Path(a[0]).name.casefold() not in {"git", "git.exe"}: continue
   if tok_hit(a): return True
   try:
    if hit(os.readlink(e / "cwd")): return True
   except PermissionError: return True
   except OSError: pass
  return False
 try:
  if os.name == "nt": return (r := sr(["tasklist", "/FI", "IMAGENAME eq git.exe", "/FO", "CSV", "/NH"])).returncode != 0 or "git.exe" in r.stdout.lower()
  if not shutil.which("ps") or (r := sr(["ps", "-ax", "-o", "pid=,args="])).returncode != 0: return True
  pids = []
  for p in (w.strip().split(None, 1) for w in r.stdout.splitlines()):
   if len(p) != 2 or not p[0].isdigit() or int(p[0]) == me or not _is_ps_git_args(p[1]): continue
   try: ts = shlex.split(p[1])
   except ValueError: ts = p[1].split()
   if tok_hit(ts): return True
   pids.append(p[0])
  return bool(pids) and (not (lsof := shutil.which("lsof")) or (c := sr([lsof, "-a", "-d", "cwd", "-Fn", "-p", ",".join(pids)])).returncode != 0 or any(hit(ln[1:]) for ln in c.stdout.splitlines() if ln.startswith("n")))
 except (OSError, subprocess.SubprocessError): return True
def _is_stale_git_index_lock(path: Path, mode: int) -> bool:
 """Allow removing a stale 0-byte git index.lock file only."""
 if path.name != "index.lock" or not stat.S_ISREG(mode) or ".." in path.parts: return False
 p = Path(os.path.abspath(path)); par = p.parent
 if par.name != ".git" and not (par.parent.name == "worktrees" and par.parent.parent.name == ".git"): return False
 stop, cur, st = (par.parent if par.name == ".git" else par.parent.parent.parent), p, None
 while True:
  try:
   ls = os.lstat(cur)
   if stat.S_ISLNK(ls.st_mode) or bool(getattr(cur, "is_junction", lambda: False)()): return False
  except OSError: return False
  st = ls if st is None else st
  if cur == stop or cur.parent == cur: break
  cur = cur.parent
 if not st or not stat.S_ISREG(st.st_mode) or st.st_size or time.time() - st.st_mtime < 30.0: return False
 return (r := _git(par, "rev-parse", "--is-inside-git-dir")).returncode == 0 and r.stdout.strip() == "true" and not _live_git_for_dir(par, stop)
def path_reason(path: Path, project: Path | None = None, rev: str | None = None) -> str:
    """
    Empty string when deleting ``path`` loses nothing; else the refusal reason.
    Never-touch and protected checks run first so callers of ``path_reason``
    alone cannot bypass them via a forged session manifest.
    """
    hit = never_touch(path)
    if hit:
        return hit
    if allow_listed(path, project):
        return ""
    if session_created_allows(path):
        return ""
    try:
        mode = os.lstat(path).st_mode
    except OSError:
        return ""
    link = stat.S_ISLNK(mode)
    if _is_stale_git_index_lock(path, mode):
        return ""
    probe = path.parent if link else _existing(path)
    top = _git(probe, "rev-parse", "--show-toplevel")
    if top.returncode != 0:
        if link:
            inside = _git(probe, "rev-parse", "--is-inside-git-dir")
            if inside.returncode == 0 and inside.stdout.strip() == "true":
                return "symlink inside git dir"
            return ""
        return "outside git and not on the delete allow-list"
    return _git_reason(path, Path(top.stdout.strip()).resolve(), rev)
def _ack_store() -> Path:
    from runtime.user_paths import legacy_state_dir, prefer_existing, state_dir
    return prefer_existing(state_dir(), legacy_state_dir()) / "delete-acks.json"
def _log(entry: dict) -> None:
    log = _ack_store().with_name("delete-overrides.jsonl")
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps({"at": int(time.time()), **entry}, sort_keys=True) + "\n")
def _never_rules() -> tuple[list[str], list[str]]:
    names, patterns = list(NEVER_NAMES), list(NEVER_PATTERNS)
    extra = NEVER_FILE.expanduser()
    if extra.is_file():
        for line in extra.read_text(encoding="utf-8").splitlines():
            item = line.strip()
            if item and not item.startswith("#"):
                (patterns if ("/" in item or "\\" in item) else names).append(os.path.expanduser(item))
    return names, patterns
def _yt_render(path: Path, part: str) -> bool:
    """An old ``*.rN.mp4`` render under yt/ but outside yt/meta/."""
    after = path.parts[path.parts.index(part) + 1 :]
    return bool(after) and "meta" not in after and YT_RENDER.fullmatch(path.name) is not None
def set_youtube_video_verifier(fn: Callable[[str], bool] | None) -> None:
    """Tests inject a verifier; production uses oEmbed (+ cache)."""
    global _youtube_video_verifier
    _youtube_video_verifier = fn
def _oembed_cache_path() -> Path:
    return _ack_store().with_name("yt-oembed-cache.json")
def _load_oembed_cache() -> dict:
    store = _oembed_cache_path()
    try:
        data = json.loads(store.read_text(encoding="utf-8")) if store.is_file() else {}
    except ValueError:
        data = {}
    return data if isinstance(data, dict) else {}
def _save_oembed_cache(cache: dict) -> None:
    store = _oembed_cache_path()
    store.parent.mkdir(parents=True, exist_ok=True)
    store.write_text(json.dumps(cache, sort_keys=True), encoding="utf-8")
    store.chmod(0o600)
def _expected_oembed_authors() -> frozenset[str] | None:
    """Optional channel bind: non-empty CHAOS_YT_EXPECTED_AUTHORS → require oEmbed author_name match."""
    raw = os.environ.get(YT_EXPECTED_AUTHORS_ENV, "")
    if not raw or not raw.strip():
        return None
    names = frozenset(part.strip() for part in raw.split(",") if part.strip())
    return names or None
def _oembed_author_ok(author: str) -> bool:
    expected = _expected_oembed_authors()
    if expected is None:
        return bool(author)
    return author in expected
def _parse_oembed_proof(body: bytes) -> tuple[bool, str]:
    """Positive proof: JSON with non-empty author_name (and optional expected-authors match)."""
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return False, ""
    if not isinstance(payload, dict):
        return False, ""
    author = payload.get("author_name")
    if not isinstance(author, str):
        return False, ""
    author = author.strip()
    if not author:
        return False, ""
    return _oembed_author_ok(author), author
def _oembed_cache_hit_result(entry: object, now: float) -> bool | None:
    """Return cached bool on a valid hit; None = miss. Never raises on poison/malformation.
    Positive hits re-validate stored author (non-empty str) against the current
    CHAOS_YT_EXPECTED_AUTHORS bind. Bare ok:true is never trusted alone.
    """
    if not isinstance(entry, dict):
        return None
    expires = entry.get("expires", 0)
    if not isinstance(expires, (int, float)):
        return None
    if expires < now:
        return None
    ok = entry.get("ok")
    if not isinstance(ok, bool):
        return None
    if ok is False:
        return False
    author = entry.get("author")
    if not isinstance(author, str):
        return None
    author = author.strip()
    if not author:
        return False
    return _oembed_author_ok(author)
def _default_youtube_video_exists(video_id: str) -> bool:
    """True only on oEmbed HTTP 200 + JSON author_name proof (optional expected-authors bind).
    HTTP 403/401 from oEmbed means private/unlisted-private (not a box IP block): stay locked.
    Network/5xx use a short negative cache so a brief outage does not lock for a day.
    Warm positive cache hits re-apply author proof and the current expected-authors bind;
    malformed cache entries are treated as misses and never raise into never_touch.
    """
    cache = _load_oembed_cache()
    entry = cache.get(video_id)
    now = time.time()
    hit = _oembed_cache_hit_result(entry, now)
    if hit is not None:
        return hit
    ok = False
    ttl = YT_OEMBED_TTL
    status: int | None = None
    author = ""
    try:
        request = urllib.request.Request(
            YT_OEMBED.format(id=video_id),
            headers={"User-Agent": YT_OEMBED_UA, "Accept": "application/json"},
            method="GET",
        )
        with urllib.request.urlopen(request, timeout=10) as response:  # nosec B310 - fixed YouTube oEmbed URL.
            status = int(getattr(response, "status", 200) or 200)
            body = response.read()
        if status == 200:
            ok, author = _parse_oembed_proof(body)
        else:
            ok = False
            ttl = YT_OEMBED_SOFT_TTL if status >= 500 else YT_OEMBED_TTL
    except urllib.error.HTTPError as error:
        status = int(error.code)
        ok = False
        ttl = YT_OEMBED_SOFT_TTL if status >= 500 else YT_OEMBED_TTL
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        ok = False
        ttl = YT_OEMBED_SOFT_TTL
    cache[video_id] = {
        "ok": ok,
        "expires": now + ttl,
        "checked": int(now),
        "status": status,
        "author": author[:80],
        "ttl": ttl,
    }
    _save_oembed_cache(cache)
    return ok
def youtube_video_exists(video_id: str) -> bool:
    if _youtube_video_verifier is not None:
        try:
            return bool(_youtube_video_verifier(video_id))
        except Exception:
            return False
    return _default_youtube_video_exists(video_id)
def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()
def _owner_only_file(path: Path) -> bool:
    try:
        info = os.stat(path)
    except OSError:
        return False
    if not stat.S_ISREG(info.st_mode):
        return False
    if info.st_uid != os.getuid():
        return False
    return (info.st_mode & 0o777) == 0o600
def _symlink_in_path(path: Path) -> bool:
    """True if any existing component of path is a symlink (lstat)."""
    abs_path = Path(os.path.abspath(os.path.expanduser(path)))
    abs_path = Path(os.path.normpath(abs_path))
    current = Path(abs_path.anchor) if abs_path.anchor else Path("/")
    parts = abs_path.parts[1:] if abs_path.is_absolute() else abs_path.parts
    for part in parts:
        current = current / part
        try:
            if stat.S_ISLNK(os.lstat(current).st_mode):
                return True
        except OSError:
            return False
    return False
def _normalized_abs(path: Path | str) -> Path:
    return Path(os.path.normpath(os.path.abspath(os.path.expanduser(str(path)))))
def _safe_listed_realpath(raw: str) -> str | None:
    """Normalize an allowlist path; reject '..', globs, dirs, escapes, and symlink components."""
    if glob.has_magic(raw) or raw.endswith(("/", os.sep)):
        return None
    expanded = Path(os.path.expanduser(raw))
    if ".." in expanded.parts:
        return None
    abs_path = _normalized_abs(expanded)
    if ".." in abs_path.parts or not abs_path.suffix:
        return None
    if _symlink_in_path(abs_path):
        return None
    if abs_path.exists() and (abs_path.is_dir() or abs_path.is_symlink()):
        return None
    real = Path(os.path.realpath(abs_path))
    if str(real) != str(abs_path):
        return None
    if "yt" not in real.parts:
        return None
    after = real.parts[real.parts.index("yt") + 1 :]
    if not after or "meta" in after:
        return None
    return str(real)
def _yt_verified_path() -> Path | None:
    """Env override (owner-only 0600) or default config when present and owner-only."""
    override = os.environ.get(YT_VERIFIED_ENV, "").strip()
    if override:
        candidate = Path(os.path.expanduser(override))
        if not _owner_only_file(candidate):
            _log({"yt_verified_source": "env-rejected", "path": str(candidate), "reason": "not-owner-only-0600"})
            return None
        _log({"yt_verified_source": "env", "path": str(candidate)})
        return candidate
    default = YT_VERIFIED_FILE.expanduser()
    if not default.is_file():
        return None
    if not _owner_only_file(default):
        _log({"yt_verified_source": "default-rejected", "path": str(default), "reason": "not-owner-only-0600"})
        return None
    _log({"yt_verified_source": "default", "path": str(default)})
    return default
def _load_yt_verified() -> dict[str, dict[str, str]]:
    """realpath -> {video_id, sha256}. Globs, dirs, escapes, and bad proofs are skipped."""
    config = _yt_verified_path()
    if config is None:
        return {}
    out: dict[str, dict[str, str]] = {}
    for line in config.read_text(encoding="utf-8").splitlines():
        item = line.strip()
        if not item or item.startswith("#"):
            continue
        parts = item.split()
        if len(parts) != 3:
            continue
        raw, video_id, digest = parts
        if not YT_VIDEO_ID.fullmatch(video_id) or not YT_SHA256.fullmatch(digest):
            continue
        real = _safe_listed_realpath(raw)
        if real is None:
            continue
        out[real] = {"video_id": video_id, "sha256": digest}
    return out
def _yt_containment_ok(real: Path) -> bool:
    if "yt" not in real.parts:
        return False
    after = real.parts[real.parts.index("yt") + 1 :]
    return bool(after) and "meta" not in after
def _yt_verified_uploaded(path: Path, part: str | None = None) -> bool:
    """#7525: allowlisted yt file with matching sha256 + oEmbed author proof; contained; re-checked live."""
    del part
    if ".." in Path(os.path.expanduser(str(path))).parts:
        return False
    if _symlink_in_path(path):
        return False
    abs_norm = _normalized_abs(path)
    if ".." in abs_norm.parts:
        return False
    try:
        real = Path(os.path.realpath(abs_norm))
    except OSError:
        return False
    if str(real) != str(abs_norm):
        return False
    if not _yt_containment_ok(real):
        return False
    if not real.is_file() or real.is_symlink():
        return False
    entries = _load_yt_verified()
    entry = entries.get(str(real))
    if entry is None:
        return False
    try:
        if _file_sha256(real) != entry["sha256"]:
            return False
    except OSError:
        return False
    return bool(youtube_video_exists(entry["video_id"]))
def never_touch(path: Path) -> str:
    """Non-empty when no code may unlock deleting ``path`` (itself, inside, or directly containing a protected dir)."""
    names, patterns = _never_rules()
    for part in path.parts:
        hit = next((name for name in names if fnmatchcase(part, name)), "")
        if hit == "yt" and (_yt_render(path, part) or _yt_verified_uploaded(path, part)):
            continue
        if hit:
            return f"never-touch `{hit}`"
    text = str(path).replace("\\", "/")
    hit = next((item for item in patterns if _pattern_regex(item.replace("\\", "/")).match(text)), "")
    if hit:
        return f"never-touch `{hit}`"
    if path.is_dir() and not path.is_symlink():
        for depth in ("", "*/"):
            for name in names:
                if any(path.glob(depth + name)):
                    return f"contains never-touch `{name}`"
        if any((path / ".config").glob("google-chrome*")) or (path / ".config" / "chromium").exists():
            return "contains a browser profile"
    return ""
def _paths_digest(paths: list[Path]) -> str:
    return hashlib.sha256("\n".join(sorted({str(path) for path in paths})).encode("utf-8")).hexdigest()
def _code_digest(code: str) -> str:
    return hashlib.sha256(code.strip().upper().encode("utf-8")).hexdigest()
def _iso_utc(ts: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))
def _load_all_codes() -> dict[str, dict[str, object]]:
    store = _ack_store()
    try:
        codes = json.loads(store.read_text(encoding="utf-8")) if store.is_file() else {}
    except ValueError:
        codes = {}
    if not isinstance(codes, dict):
        return {}
    cutoff = time.time() - 86400
    return {
        key: value
        for key, value in codes.items()
        if isinstance(value, dict)
        and isinstance(value.get("expires", 0), (int, float))
        and float(value.get("expires", 0)) >= cutoff
        and "paths" in value
    }
def _load_codes() -> dict:
    now = time.time()
    return {
        key: value
        for key, value in _load_all_codes().items()
        if not value.get("used") and float(value.get("expires", 0)) >= now
    }
def _save_codes(codes: dict) -> None:
    store = _ack_store()
    store.parent.mkdir(parents=True, exist_ok=True)
    store.write_text(json.dumps(codes, sort_keys=True), encoding="utf-8")
    store.chmod(0o600)
def request_code(paths: list[Path], ttl: float = CODE_TTL) -> str:
    """Mint a one-time code for exactly ``paths``; the bot shows it to the owner in chat."""
    if not paths:
        raise PermissionError("no paths")
    for path in paths:
        hit = never_touch(path)
        if hit:
            raise PermissionError(f"`{path}` is {hit}; no code unlocks it")
    code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(6))
    codes = _load_all_codes()
    codes[_code_digest(code)] = {
        "paths": _paths_digest(paths),
        "count": len(set(paths)),
        "expires": time.time() + ttl,
        "used": False,
    }
    _save_codes(codes)
    _log({"issued": True, "paths": _paths_digest(paths)[:12], "count": len(set(paths))})
    return code
def verify_code(code: str, paths: list[Path], *, consume: bool = True) -> str:
    """'' when ``code`` matches ``paths`` (and is spent when ``consume=True``); else why it was rejected."""
    if not code:
        return "no code"
    codes = _load_all_codes()
    digest = _code_digest(code)
    entry = codes.get(digest)
    if entry is None:
        return "code unknown"
    if entry.get("used"):
        return "code already used"
    expires = float(entry.get("expires", 0))
    if expires < time.time():
        return f"code expired at {_iso_utc(expires)}"
    if entry.get("paths") != _paths_digest(paths):
        return "code was issued for a different path list"
    if consume:
        entry["used"] = True
        _save_codes(codes)
        _log({"used": True, "codeDigest": digest, "paths": [str(path) for path in paths]})
    return ""
def consume_code(code: str, paths: list[Path]) -> str:
    """'' when ``code`` matches ``paths`` (then it is spent); else why it was rejected."""
    return verify_code(code, paths, consume=True)
def _checkout_rev(command: str) -> str | None:
    """Rev named by ``git switch`` or ``git checkout``.
    ``switch -c <name> <start>`` and ``checkout -b <name> <start>`` keep the
    start point. A new branch name does not hold the bytes being recreated.
    """
    match = re.search(
        r"\bgit\s+(?:switch|checkout)\s+(?:-\S+\s+)*(\S+)(?:\s+(\S+))?",
        command or "",
    )
    if match is None:
        return None
    first, second = match.group(1), match.group(2)
    if first.startswith("-"):
        return None
    if second and not second.startswith("-"):
        return second
    return first
def _only_delete_segments(command: str, cwd: Path) -> bool:
    """True when every shell segment in ``command`` is a cd/pushd or a recognized delete segment."""
    if UNSURE.search(command):
        return False
    try:
        events = _parse_shell(command)
    except ValueError:
        return False
    if not events:
        return False
    has_delete = False
    for kind, payload in events:
        if kind == "sep":
            continue
        if kind != "cmd" or not isinstance(payload, _SimpleCommand):
            return False
        if payload.cmd_subs or not payload.words:
            return False
        arguments = payload.words
        head, rest, _wc, _hf = _head_ex(arguments)
        if _hf: return False
        seg_cwd, seg_comp = _apply_wrapper_chdirs(_wc, cwd, False)
        if seg_comp: return False
        if head in {"cd", "pushd"}:
            target = _cd_target(rest)
            if target == "-" or UNSURE.search(target):
                return False
            cwd = (cwd / os.path.expanduser(target)).resolve()
            continue
        if head in SHELLS:
            script = _shell_c_script(rest)
            if script is None or payload.heredocs or payload.here_strings or _scan_shell_options(rest)[3]:
                return False
            if not _only_delete_segments(script, seg_cwd):
                return False
            has_delete = True
            continue
        if _is_python(head):
            sources: list[str] = []
            c_code = _python_code_from_args(rest)
            if c_code is not None:
                sources.append(c_code)
            sources.extend(hd.body for hd in payload.heredocs)
            sources.extend(payload.here_strings)
            if not sources:
                return False
            for src in sources:
                if re.search(r"\bos\.system\b|\bsubprocess\b|\bos\.popen\b|\beval\s*\(|\bexec\s*\(", src):
                    return False
                try:
                    if not _python_entries(src):
                        return False
                except Unsure:
                    return False
            has_delete = True
            continue
        if head == "find" and any(item in {"-exec", "-execdir", "-ok", "-okdir"} for item in arguments):
            return False
        try:
            targets = _segment_targets(arguments, cwd, quote_masks=payload.word_masks)
        except Unsure:
            return False
        if not targets:
            return False
        has_delete = True
    return has_delete
def _delete_check_cli_args(command: str) -> list[str] | None:
    """Return CLI arguments when ``command`` is a single tool.py delete-check / delete_guard.py invocation."""
    if "\n" in command.strip() or UNSURE.search(command):
        return None
    try:
        segments = _segments(command)
    except ValueError:
        return None
    if len(segments) != 1:
        return None
    head, rest, _, _hf = _head_ex(segments[0])
    if _hf: return None
    if head.startswith("python"):
        idx = 0
        while idx < len(rest) and rest[idx].startswith("-"):
            idx += 1
        if idx >= len(rest):
            return None
        script = os.path.basename(rest[idx])
        tail = rest[idx + 1 :]
    else:
        script = head
        tail = rest
    if script == "tool.py" and tail[:1] == ["delete-check"]:
        return tail[1:]
    if script == "delete_guard.py":
        return tail
    return None
def _is_gh_body_command(command: str) -> bool:
    """Linear-time check: is there an unquoted gh issue/pr create|comment|edit command?"""
    def _basename(token: str) -> str:
        name = token.split("/")[-1].split("\\")[-1]
        lower = name.lower()
        if lower.endswith(".exe"):
            lower = lower[:-4]
        return lower
    def _is_env_assignment(token: str) -> bool:
        if "=" not in token:
            return False
        name, _ = token.split("=", 1)
        if not name or not (name[0].isalpha() or name[0] == "_"):
            return False
        return all(c.isalnum() or c == "_" for c in name[1:])
    def _segments(text: str):
        out = []
        cur = []
        i = 0
        n = len(text)
        quote = None  # None, "'", '"'
        while i < n:
            c = text[i]
            if quote is None:
                if c == "\\" and i + 1 < n:
                    cur.append(c)
                    cur.append(text[i + 1])
                    i += 2
                    continue
                if c in ("'", '"'):
                    quote = c
                    cur.append(c)
                    i += 1
                    continue
                if c == "#" and (not cur or cur[-1] in " \t\r\f\v"):
                    while i < n and text[i] != "\n":
                        i += 1
                    continue
                if c in (";", "&", "|", "\n", "(", ")"):
                    out.append("".join(cur))
                    cur = []
                    i += 1
                    continue
                cur.append(c)
                i += 1
            else:
                cur.append(c)
                if c == "\\" and quote == '"' and i + 1 < n:
                    cur.append(text[i + 1])
                    i += 2
                    continue
                if c == quote:
                    quote = None
                i += 1
        out.append("".join(cur))
        return out
    def _tokenize(seg: str):
        tokens = []
        i = 0
        n = len(seg)
        while i < n:
            while i < n and seg[i] in " \t\r\f\v":
                i += 1
            if i >= n:
                break
            buf = []
            quote = None
            while i < n and not (quote is None and seg[i] in " \t\r\f\v"):
                c = seg[i]
                if quote is None:
                    if c == "\\" and i + 1 < n:
                        buf.append(c)
                        buf.append(seg[i + 1])
                        i += 2
                        continue
                    if c in ("'", '"'):
                        quote = c
                        buf.append(c)
                        i += 1
                        continue
                    buf.append(c)
                    i += 1
                else:
                    buf.append(c)
                    if c == "\\" and quote == '"' and i + 1 < n:
                        buf.append(seg[i + 1])
                        i += 2
                        continue
                    if c == quote:
                        quote = None
                    i += 1
            if quote is not None:
                tokens.append("".join(buf))
                break
            tokens.append("".join(buf))
        return tokens
    stripped_command, _ = _strip_top_level_gh_heredocs(command)
    for seg in _segments(stripped_command):
        tokens = _tokenize(seg)
        idx = 0
        while idx < len(tokens) and _is_env_assignment(tokens[idx]):
            idx += 1
        if idx >= len(tokens):
            continue
        if _basename(tokens[idx]) != "gh":
            continue
        idx += 1
        first_pos = None
        end_flags = False
        while idx < len(tokens):
            tok = tokens[idx]
            if end_flags:
                first_pos = (idx, tok)
                break
            if tok == "--":
                end_flags = True
                idx += 1
                continue
            if tok.startswith("--"):
                if "=" in tok:
                    idx += 1
                    continue
                if tok in ("--repo", "--hostname"):
                    if idx + 1 < len(tokens) and tokens[idx + 1] not in ("issue", "pr"):
                        idx += 2
                    else:
                        idx += 1
                    continue
                idx += 1
                continue
            if tok.startswith("-") and len(tok) > 1:
                if tok.startswith("-R") and len(tok) > 2:
                    idx += 1
                    continue
                if tok.startswith("-H") and len(tok) > 2:
                    idx += 1
                    continue
                if tok in ("-R", "-H"):
                    if idx + 1 < len(tokens) and tokens[idx + 1] not in ("issue", "pr"):
                        idx += 2
                    else:
                        idx += 1
                    continue
                idx += 1
                continue
            first_pos = (idx, tok)
            break
        if first_pos is None:
            continue
        fp_idx, fp_tok = first_pos
        if fp_tok not in ("issue", "pr"):
            continue
        if fp_idx + 1 >= len(tokens):
            continue
        if tokens[fp_idx + 1] in ("create", "comment", "edit", "close"):
            return True
    return False
def _remote_default_branch_ref(repo: Path) -> str | None:
    remote = _remote_default_rev(repo)
    if remote:
        return remote
    for candidate in ("refs/remotes/origin/main", "refs/remotes/origin/master"):
        if _git(repo, "rev-parse", "--verify", "--quiet", candidate).returncode == 0:
            return candidate
    return None
def _worktree_locked(path: Path) -> bool:
    git_dir_proc = _git(path, "rev-parse", "--path-format=absolute", "--git-dir")
    if git_dir_proc.returncode != 0:
        return False
    git_dir = Path(git_dir_proc.stdout.strip())
    return (git_dir / "locked").is_file()
def _is_ce_store_snapshot_worktree(wt_path: Path) -> bool:
    """True when *wt_path* is ChaosEngine's own detached ``<git-common-dir>/chaos-engine/store-snapshot``."""
    try:
        if wt_path.is_symlink():
            return False
        resolved = wt_path.resolve()
        if resolved.name != "store-snapshot" or resolved.parent.name != "chaos-engine":
            return False
        proc = _git(wt_path, "rev-parse", "--path-format=absolute", "--git-common-dir")
        if proc.returncode != 0 or not proc.stdout.strip():
            return False
        expected = (Path(proc.stdout.strip()).resolve() / "chaos-engine" / "store-snapshot").resolve()
        if resolved != expected or not _is_linked_worktree(wt_path):
            return False
        return _git(wt_path, "symbolic-ref", "--quiet", "HEAD").returncode != 0
    except OSError:
        return False
def _git_common_dir(path: Path) -> Path | None:
    proc = _git(path, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if proc.returncode != 0 or not proc.stdout.strip():
        return None
    try:
        return Path(proc.stdout.strip()).resolve()
    except OSError:
        return None
_GH_CROSS_REPO_FLAGS = frozenset({"-R", "--repo", "-H", "--hostname"})
_GH_DISALLOWED_MERGE_FLAGS = frozenset({"--auto", "--disable-auto", "--help", "-h"})
_GH_PREFIX_OVERRIDES = (
    "-C", "--chdir", "GH_REPO=", "GH_HOST=", "GH_CONFIG_DIR=",
    "GH_TOKEN=", "GH_ENTERPRISE_TOKEN=", "GITHUB_TOKEN=",
    "GIT_DIR=", "GIT_WORK_TREE=", "GIT_COMMON_DIR=",
)
def _is_gh_pr_merge_no_auto(words: list[str]) -> tuple[bool, bool]:
    """Return ``(is_merge_without_auto, has_repo_override)`` for a direct ``gh ... pr merge``."""
    head, _rw, rest, _wc, _hf, _sd = _head_full(words)
    if _hf:
        return False, (lambda ts: any((lambda b: b == "gh" or b.endswith(("/gh", "\\gh")))(t.removesuffix(".exe")) for t in ts) and "pr" in ts and "merge" in ts)([t.strip("'\"`{}").lstrip("$").lower() for w in words for t in re.split(r"[\s;&|()`{}]+", w) if t.strip("'\"`{}").lstrip("$")])
    if head != "gh": return False, False
    if _gh_merge_prefix_unsafe(words, rest, _wc, _sd, _GH_PREFIX_OVERRIDES): return False, True
    for tok in rest:
        if tok in _GH_DISALLOWED_MERGE_FLAGS or tok.startswith(("--auto=", "--disable-auto=", "--help=")):
            return False, False
        if (
            tok in _GH_CROSS_REPO_FLAGS
            or tok.startswith(("--repo=", "--hostname="))
            or (tok.startswith(("-R", "-H")) and len(tok) > 2)
        ):
            return False, True
    value_flags = _GH_CROSS_REPO_FLAGS | frozenset({"-h"})
    idx = 0
    while idx < len(rest):
        tok = rest[idx]
        if "=" not in tok and tok in value_flags:
            idx += 2
            continue
        if tok.startswith("-"):
            idx += 1
            continue
        if tok != "pr" or idx + 1 >= len(rest) or rest[idx + 1] != "merge":
            return False, False
        tail = rest[idx + 2 :]
        for arg in tail:
            if UNSURE.search(arg):
                return False, True
            if not arg.startswith("-") and ("://" in arg or "/" in arg):
                return False, True
        return True, False
    return False, False
def _worktree_remove_reason(wt_path: Path, *, forced: bool, allow_unmerged: bool = False) -> str:
    hit = never_touch(wt_path)
    if hit:
        return hit
    if not wt_path.exists() and not wt_path.is_symlink():
        return ""
    if not _is_linked_worktree(wt_path):
        return "refused `git worktree remove` on primary checkout or non-worktree path"
    if _worktree_locked(wt_path):
        return f"refused `git worktree remove`: `{wt_path}` is locked (another session)"
    if _is_ce_store_snapshot_worktree(wt_path):
        if forced:
            snap_status = _git(wt_path, "status", "--porcelain", "--untracked-files=all")
            if snap_status.returncode != 0:
                return f"refused `git worktree remove --force`: git status failed for `{wt_path}`"
            if snap_status.stdout.strip():
                return f"refused `git worktree remove --force`: `{wt_path}` has local changes"
        return ""
    status = _git(wt_path, "status", "--porcelain", "--ignored", "--untracked-files=all")
    if status.returncode != 0:
        return f"refused `git worktree remove`: git status failed for `{wt_path}`"
    dirty = [line for line in status.stdout.splitlines() if line.strip()]
    remaining = _remaining_non_ce_dirty(wt_path, lines=dirty, allow_gitignored=True, allow_build_artifacts=True, allow_tracked_ephemeral=True) if dirty else []
    if remaining:
        ce_hint = "; for tracked .chaos-engine-state/ files run `git restore --source=HEAD --staged --worktree -- <path>` first (never `rm -rf .chaos-engine-state/`)" if any(".chaos-engine-state/" in r for r in remaining) else ""
        return f"refused `git worktree remove`: `{wt_path}` has {len(remaining)} dirty/untracked file(s), e.g. {remaining[0]}{ce_hint}"
    if not forced and dirty and not (wt_path / STATE_DIR).is_symlink() and not getattr(wt_path / STATE_DIR, "is_junction", lambda: False)():
        ce_tracked = sorted({rel for line in dirty if len(line) > 3 and line[:2] in {" M", "M ", "MM"} and (rel := line[3:].strip().strip('"').replace("\\", "/").removeprefix("./")) in _CE_TRACKED_TELEMETRY})
        if ce_tracked:
            return f"refused `git worktree remove`: restore tracked hook-state first (`git -C {shlex.quote(str(wt_path))} restore --source=HEAD --staged --worktree -- {' '.join(ce_tracked)}`, never `rm -rf .chaos-engine-state/`)"
    if allow_unmerged:
        if wt_path.is_symlink():
            return f"refused `git worktree remove`: `{wt_path}` is a symlink"
        if _git(wt_path, "symbolic-ref", "--quiet", "HEAD").returncode != 0:
            return f"refused `git worktree remove`: `{wt_path}` HEAD is detached"
    else:
        remote_ref = _remote_default_branch_ref(wt_path)
        if remote_ref is None:
            return f"refused `git worktree remove`: cannot verify `{wt_path}` is merged (no origin default branch)"
        if _git(wt_path, "merge-base", "--is-ancestor", "HEAD", remote_ref).returncode != 0:
            head_branch = _git(wt_path, "symbolic-ref", "--short", "--quiet", "HEAD")
            branch_name = head_branch.stdout.strip() if head_branch.returncode == 0 else ""
            if not (branch_name and _branch_squash_merged_ok(wt_path, branch_name, remote_ref)):
                return f"refused `git worktree remove`: `{wt_path}` HEAD is not merged into `{remote_ref}` (run `git fetch origin` + FF primary checkout in a separate command first, then rerun `git worktree remove`)"
    if forced and not dirty:
        return f"refused `git worktree remove --force` on `{wt_path}`; check `git status -s` / merge status and omit `--force` for clean merged worktrees (`tool.py delete-check --request-code` is only for individual files/non-git deletions)"
    return ""
def _branch_squash_merged_ok(repo: Path, branch: str, remote_ref: str) -> bool:
    """True when *branch* tip is proven squash- or rebase-merged via ``git cherry`` or ``gh pr list`` (#934)."""
    tip_res = _git(repo, "rev-parse", "--verify", f"refs/heads/{branch}")
    if tip_res.returncode != 0:
        return False
    local_tip = tip_res.stdout.strip()
    if not local_tip:
        return False
    cherry = _git(repo, "cherry", remote_ref, f"refs/heads/{branch}")
    if cherry.returncode == 0:
        lines = [ln.strip() for ln in cherry.stdout.splitlines() if ln.strip()]
        if lines and all(ln.startswith("- ") for ln in lines):
            return True
    gh_exe = shutil.which("gh")
    if not gh_exe:
        return False
    try:
        proc = subprocess.run(  # nosec B603 - fixed gh argv, no shell
            [
                gh_exe,
                "pr",
                "list",
                "--head",
                branch,
                "--state",
                "merged",
                "--json",
                "number,headRefOid,mergeCommit",
                "--limit",
                "5",
            ],
            cwd=str(repo),
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    if proc.returncode != 0:
        return False
    try:
        prs = json.loads(proc.stdout or "[]")
    except ValueError:
        return False
    if not isinstance(prs, list):
        return False
    for pr in prs:
        if not isinstance(pr, dict):
            continue
        if str(pr.get("headRefOid") or "").strip() == local_tip:
            return True
    return False
def _branch_force_delete_reason(repo: Path, branch: str) -> str:
    remote_ref = _remote_default_branch_ref(repo)
    if remote_ref is None:
        return f"refused `git branch -D {branch}`: cannot verify merge without origin default branch"
    if _git(repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}").returncode != 0:
        return ""
    if _git(repo, "merge-base", "--is-ancestor", f"refs/heads/{branch}", remote_ref).returncode != 0:
        if _branch_squash_merged_ok(repo, branch, remote_ref):
            return ""
        return f"refused `git branch -D {branch}`: unmerged commits (never use -D on unmerged commits)"
    return ""
def _git_session_cleanup_reason(command: str, cwd: Path | None) -> str:
    base_cwd = (cwd or Path.cwd()).resolve()
    try:
        events = _parse_shell(command)
    except ValueError:
        return ""
    cur_cwd = base_cwd
    cwd_computed = False
    pending_cd = None
    merge_ctx: tuple[Path, bool] | None = None
    for kind, payload in events:
        if kind == "sep":
            if pending_cd is not None:
                cur_cwd, cwd_computed = _commit_cd(pending_cd, str(payload), cur_cwd, cwd_computed)
                pending_cd = None
            if str(payload) != "&&":
                merge_ctx = None
            continue
        if not isinstance(payload, _SimpleCommand):
            merge_ctx = None
            continue
        if payload.words and payload.words[0] in {"cd", "pushd"} and len(payload.words) >= 2:
            pending_cd = _plan_cd(payload.words[1:], cur_cwd, cwd_computed)
            continue
        is_merge, has_repo = _is_gh_pr_merge_no_auto(payload.words)
        if is_merge:
            merge_ctx = (cur_cwd, has_repo) if (not has_repo and not cwd_computed) else None
            continue
        head, rest, _wc, _hf = _head_ex(payload.words)
        if _hf: return "unverifiable wrapper invocation"
        if head != "git":
            merge_ctx = None
            continue
        _gc, _gco = _apply_wrapper_chdirs(_wc, cur_cwd, cwd_computed)
        seg_cwd, seg_computed = _git_effective_cwd(rest, _gc, _gco)
        rest_masks = _suffix_masks(payload.words, rest, payload.word_masks)
        clean_args = _drop_git_options(rest, rest_masks)
        wt_targets, forced = _git_worktree_remove_targets(clean_args)
        if not wt_targets and (not clean_args or clean_args[0][0] != "fetch"):
            merge_ctx = None
        for raw_wt, mask in wt_targets:
            if seg_computed and _needs_computed_cwd([raw_wt]):
                return "cannot verify computed git worktree path"
            for expanded in _expand(raw_wt, seg_cwd, mask):
                allow_chained = False
                if merge_ctx is not None and not forced and not seg_computed:
                    merge_cwd, merge_has_repo = merge_ctx
                    if not merge_has_repo:
                        m_common = _git_common_dir(merge_cwd)
                        w_common = _git_common_dir(expanded)
                        allow_chained = m_common is not None and m_common == w_common
                merge_ctx = None
                reason = _worktree_remove_reason(expanded, forced=forced, allow_unmerged=allow_chained)
                if reason:
                    return reason
        for branch in _git_branch_force_delete_targets(clean_args):
            if seg_computed: return "cannot verify computed git branch repo cwd"
            reason = _branch_force_delete_reason(seg_cwd, branch)
            if reason:
                return reason
    return ""
def leftover_session_worktrees(
    project: Path, session_worktrees: list[str] | tuple[str, ...] | None = None
) -> list[str]:
    """Return any session-created temporary worktrees still registered/present (#489)."""
    if not session_worktrees:
        return []
    listed = _git(project, "worktree", "list", "--porcelain")
    registered: set[Path] = set()
    if listed.returncode == 0:
        for line in listed.stdout.splitlines():
            if line.startswith("worktree "):
                registered.add(Path(line[len("worktree ") :].strip()).resolve())
    leftovers: list[str] = []
    for raw in session_worktrees:
        candidate = Path(raw)
        if not candidate.is_absolute():
            candidate = project / candidate
        resolved = candidate.resolve()
        if resolved.exists() or resolved in registered:
            leftovers.append(str(raw))
    return leftovers
def leftover_merged_branches(
    project: Path, session_branches: list[str] | tuple[str, ...] | None = None
) -> list[str]:
    """Return any session local branches still present after PR merge (#489)."""
    if not session_branches:
        return []
    leftovers: list[str] = []
    for branch in session_branches:
        if _git(project, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}").returncode == 0:
            leftovers.append(branch)
    return leftovers
def check(
    command: str | list[Path],
    cwd: Path | None = None,
    project: Path | None = None,
    code: str | None = None,
    *,
    consume: bool = True,
) -> tuple[str, list[str]]:
    """(refusal or '', warnings). A matching owner code turns git/allow-list refusals into warnings."""
    if isinstance(command, (list, tuple)):
        if not command:
            return ("Delete guard (#7251): refused: no delete targets.", []) if code is not None else ("", [])
        command = _rm([str(item) for item in command])
    resolved_cwd = (cwd or Path.cwd()).resolve()
    command_token = _COMMAND.set(command)
    cwd_token = _CWD.set(resolved_cwd)
    span_token = _SPAN.set("")
    try:
        git_cleanup_reason = _git_session_cleanup_reason(command, cwd or project)
        if git_cleanup_reason:
            return (
                f"Delete guard (#489): {git_cleanup_reason}. "
                "Commit/clean or merge the worktree/branch first (for individual files, "
                "run `tool.py delete-check --request-code <explicit paths>` and ask the owner to paste the one-time code back in chat)."
            ), []
        try:
            targets = command_targets(command, cwd)
        except Unsure as error:
            et = str(error)
            gh_hint = " For GitHub issue/PR bodies containing quotes or code snippets, write the Markdown to a file and pass `--body-file <path>` instead of inline `--body`." if et.startswith("unparsable delete:") and _is_gh_body_command(command) else ""
            lit_hint = " Expand paths to literal absolute paths and retry." if (any(k in et.casefold() for k in ("substitution", "variable", "xargs", "computed", "non-literal", "pipe", "$", "`", "dynamic", "expansion")) or any(t in command for t in ("$(", "`", "$", "|"))) else ""
            return f"Delete guard (#7251): refused, cannot tell what this deletes ({error}). {_matched_clause(command)} Name literal paths and run `tool.py delete-check <paths>`.{lit_hint}{gh_hint}", []
        if code is not None and not targets:
            return "Delete guard (#7251): refused: no delete targets.", []
        for target in targets:
            hit = never_touch(target)
            if hit:
                return (
                    f"Delete guard (#7343): refused `{target}`: {hit}. "
                    f"{_matched_clause(command)} No code unlocks it."
                ), []
        rev = _checkout_rev(command)
        reasons = [(target, reason) for target in targets for reason in [path_reason(target, project, rev)] if reason]
        if not reasons:
            if code is None:
                return "", []
            rejected = verify_code(code, targets, consume=consume)
            if not rejected:
                return "", [f"`{target}`: (owner code accepted)" for target in targets]
            target = targets[0]
            return (
                f"Delete guard (#7251): refused `{target}`: owner code rejected: {rejected}. "
                f"{_matched_clause(command)} "
                f"Run `tool.py delete-check --request-code <same paths>` and ask the owner to paste the code back in chat."
            ), []
        effective_code = code if code is not None else os.environ.get(ACK_ENV, "")
        rejected = verify_code(effective_code, targets, consume=consume) if effective_code else "no code"
        if not rejected:
            return "", [f"`{target}`: {reason} (owner code accepted)" for target, reason in reasons]
        target, reason = reasons[0]
        hint = f"owner code rejected: {rejected}. " if effective_code else ""
        return (
            f"Delete guard (#7251): refused `{target}`: {reason}. {hint}{_matched_clause(command)} "
            f"Commit and push it, back it up, "
            f"add a scratch pattern to {STATE_DIR}/{ALLOW_FILE}, or run `tool.py delete-check --request-code <same paths>` "
            f"and ask the owner to paste the code back in chat."
        ), []
    finally:
        _COMMAND.reset(command_token)
        _CWD.reset(cwd_token)
        _SPAN.reset(span_token)
TOOL_REPAIR_COMMAND = "python3 .chaos-engine/install.py repair --project ."
def _overlay_dir(start: Path) -> Path | None:
    """The installed overlay at ``start`` or the nearest parent that has one."""
    current = start.resolve()
    for candidate in (current, *current.parents):
        overlay = candidate / ".chaos-engine"
        if overlay.is_dir():
            return overlay
    return None
def denial_with_tool_repair(reason: str, project: Path | None) -> str:
    """Point a tool.py denial at repair when that installed file is already gone (#7964)."""
    if not reason or "tool.py" not in reason or TOOL_REPAIR_COMMAND in reason:
        return reason
    overlay = _overlay_dir(Path(project) if project is not None else Path.cwd())
    if overlay is None or (overlay / "tool.py").is_file():
        return reason
    return f"{reason} .chaos-engine/tool.py is missing. Run `{TOOL_REPAIR_COMMAND}`."
def block_reason(command: str, cwd: Path | None = None, project: Path | None = None) -> str:
    """Hook entry point: '' to allow, else a refusal message."""
    cli_args = _delete_check_cli_args(command)
    if cli_args is not None:
        if "--code" not in cli_args:
            return ""
        if cli_args[:1] == ["--code"] and len(cli_args) >= 2:
            code, rest = cli_args[1], cli_args[2:]
            if rest[:1] == ["--command"] and len(rest) == 2:
                inner_cmd = rest[1]
                base_cwd = (cwd or Path.cwd()).resolve()
                if not _only_delete_segments(inner_cmd, base_cwd):
                    return denial_with_tool_repair(
                        "Delete guard (#7251): refused: --command with --code must contain only delete commands.",
                        project or cwd,
                    )
                reason, _ = check(inner_cmd, cwd=cwd, project=project, code=code, consume=False)
                return denial_with_tool_repair(reason, project or cwd) if reason else ""
            if rest and not rest[0].startswith("--"):
                reason, _ = check([Path(p) for p in rest], cwd=cwd, project=project, code=code, consume=False)
                return denial_with_tool_repair(reason, project or cwd) if reason else ""
        return denial_with_tool_repair(
            "Delete guard (#7251): refused: invalid tool.py delete-check --code invocation.",
            project or cwd,
        )
    return denial_with_tool_repair(check(command, cwd, project)[0], project or cwd)
def _checkout_file(root: Path, relative: str) -> Path:
    """Prefer harness/<relative> on a source checkout, then the flat package root."""
    preferred = root / "harness" / relative
    if preferred.is_file():
        return preferred
    return root / relative
def doctor_check(root: Path) -> tuple[str, str]:
    """`delete-guard` row: the hook calls this module and tool.py exposes delete-check."""
    hook = _checkout_file(root, "hooks/guard.py")
    tool = _checkout_file(root, "tool.py")
    hook_text = hook.read_text(encoding="utf-8") if hook.is_file() else ""
    part_dir = hook.parent / "guard_parts"
    if part_dir.is_dir():
        hook_text += "".join(
            item.read_text(encoding="utf-8") for item in sorted(part_dir.glob("*.py"))
        )
    if not hook.is_file() or "delete_guard" not in hook_text:
        return "fail", "hook not wired"
    if not tool.is_file():
        label = ".chaos-engine/tool.py" if root.name == ".chaos-engine" else "tool.py"
        return "fail", f"{label} missing"
    if "delete-check" not in tool.read_text(encoding="utf-8"):
        return "fail", "tool.py delete-check missing"
    return "pass", ""
def _workspaces(project: Path) -> list[Path]:
    listed = project / STATE_DIR / "backup-workspaces.txt"
    extra = os.environ.get("CHAOS_BACKUP_WORKSPACES", "")
    paths = [project]
    if listed.is_file():
        paths += [Path(line.strip()).expanduser() for line in listed.read_text(encoding="utf-8").splitlines() if line.strip() and not line.startswith("#")]
    paths += [Path(item).expanduser() for item in extra.split(os.pathsep) if item]
    return [path for path in dict.fromkeys(paths) if path.is_dir()]
CONSUMER_MARKER = ".chaos-engine-state/consumer-mode"
def _is_chaos_engine_rel(rel: str) -> bool:
    """True for harness paths that should not trigger backup-remote alone."""
    normalized = rel.replace("\\", "/")
    prefixes = (
        ".chaos-engine",
        ".chaos-engine-state",
        ".memory",
        ".mempalace",
        "graphify-out",
        ".graphifyignore",
        "mempalace.yaml",
    )
    for prefix in prefixes:
        if normalized == prefix or normalized.startswith(prefix + "/"):
            return True
    return False
def _only_chaos_engine_dirt(porcelain: str) -> bool:
    """True when every porcelain path is harness/CE state (uncommitted CE tree)."""
    lines = [line for line in porcelain.splitlines() if line.strip()]
    if not lines:
        return False
    for line in lines:
        rel = line[3:] if len(line) > 3 else line
        rel = rel.strip().strip('"')
        if " -> " in rel:
            rel = rel.split(" -> ", 1)[-1]
        if not _is_chaos_engine_rel(rel):
            return False
    return True
def _is_linked_worktree(path: Path) -> bool:
    result = _git(path, "rev-parse", "--path-format=absolute", "--git-dir", "--git-common-dir")
    if result.returncode != 0:
        return False
    lines = result.stdout.strip().splitlines()
    if len(lines) != 2:
        return False
    return Path(lines[0]).resolve() != Path(lines[1]).resolve()
def backup_remote_issue(path: Path) -> str:
    if _git(path, "rev-parse", "--show-toplevel").returncode != 0:
        return "not in git"
    consumer = (path / CONSUMER_MARKER).is_file()
    if not consumer:
        state_cfg = path / ".chaos-engine-state" / "config.json"
        if state_cfg.is_file() and not state_cfg.is_symlink():
            try:
                cfg_doc = json.loads(state_cfg.read_text(encoding="utf-8"))
                inst_doc = cfg_doc.get("install") if isinstance(cfg_doc, dict) else None
                vis = inst_doc.get("git_visibility") if isinstance(inst_doc, dict) else (cfg_doc.get("install.git_visibility") if isinstance(cfg_doc, dict) else None)
                consumer = vis == "excluded"
            except (OSError, UnicodeDecodeError, ValueError):
                pass
    if not _git(path, "remote").stdout.strip():
        return "no remote"
    if _git(path, "rev-parse", "--abbrev-ref", "@{u}").returncode != 0:
        return "no upstream"
    if _git(path, "rev-list", "--count", "@{u}..HEAD").stdout.strip() not in {"", "0"}:
        return "unpushed commits"
    porcelain = _git(path, "status", "--porcelain", "--untracked-files=normal").stdout.strip()
    if porcelain:
        if _only_chaos_engine_dirt(porcelain):
            return ""
        if consumer:
            return "uncommitted files"
        return "uncommitted files"
    return ""
def backup_remote_status(project: Path) -> tuple[str, str]:
    """Advisory only: never fails doctor."""
    issues = []
    for path in _workspaces(project):
        issue = backup_remote_issue(path)
        if issue:
            issues.append(f"{path.name}: {issue}")
    if not issues:
        return "pass", ""
    return "warn", "; ".join(issues[:3]) + (f" (+{len(issues) - 3})" if len(issues) > 3 else "") + "; push or back up"
def _rm(paths: list[str]) -> str:
    return "rm -rf -- " + " ".join(shlex.quote(item) for item in paths)
def main(arguments: list[str] | None = None) -> int:
    if arguments is None:
        arguments = sys.argv[1:]
    code = None
    if arguments[:1] == ["--restore-ce"] and len(arguments) >= 2:
        session = Path(os.environ.get(SESSION_WORKTREE_ENV) or Path.cwd()).resolve()
        reason, restored = restore_ce_managed_to_primary(arguments[1:], session=session)
        if reason:
            print(f"ce-restore: refused: {reason}", file=sys.stderr)
            return 1
        print("ce-restore: restored " + ", ".join(restored))
        return 0
    if arguments[:1] == ["--code"] and len(arguments) >= 2:
        code, arguments = arguments[1], arguments[2:]
    if arguments[:1] == ["--request-code"] and len(arguments) >= 2 and code is None:
        raw_args = arguments[1:]
        if "--" in raw_args:
            sep_idx = raw_args.index("--")
            pre_flags, req_paths = raw_args[:sep_idx], raw_args[sep_idx + 1 :]
        else:
            pre_flags, req_paths = raw_args, []
        bad = next((a for a in pre_flags if a.startswith("-")), None)
        if bad is not None:
            print(f"delete-code: refused: --request-code takes explicit paths, not flags (cannot issue a code for {bad})", file=sys.stderr)
            return 2
        final_paths = pre_flags + req_paths
        if not final_paths:
            print("delete-code: refused: no paths", file=sys.stderr)
            return 2
        try:
            paths = list(dict.fromkeys(command_targets(_rm(final_paths), Path.cwd())))
            code = request_code(paths)
        except (PermissionError, Unsure) as error:
            print(f"delete-code: refused: {error}", file=sys.stderr)
            return 2
        expires_iso = _iso_utc(float(_load_all_codes()[_code_digest(code)]["expires"]))
        print(
            f"delete-code: {code} (one use, {CODE_TTL // 60} min, expires {expires_iso}, {len(paths)} path(s)). "
            "Show it to the owner; after they paste it back run: "
            "tool.py delete-check --code <code> --command 'rm -rf -- <same paths>'"
        )
        return 0
    is_command_mode = arguments[:1] == ["--command"] and len(arguments) == 2
    if is_command_mode:
        cmd = arguments[1]
        if code is not None and not _only_delete_segments(cmd, Path.cwd()):
            print(
                "Delete guard (#7251): refused: --command with --code must contain only delete commands.",
                file=sys.stderr,
            )
            return 1
        reason, warnings = check(cmd, Path.cwd(), Path.cwd(), code)
    elif arguments and not arguments[0].startswith("--"):
        reason, warnings = check(_rm(arguments), Path.cwd(), Path.cwd(), code)
    else:
        print("usage: tool.py delete-check [--code CODE] <paths...> | [--code CODE] --command '<cmd>' | --request-code <paths...> | --restore-ce <CE-paths...>", file=sys.stderr)
        return 2
    if reason:
        print(reason, file=sys.stderr)
        print("code required: yes", file=sys.stderr)
        if is_command_mode:
            if _only_delete_segments(cmd, Path.cwd()):
                try:
                    tpaths = list(dict.fromkeys(command_targets(cmd, Path.cwd())))
                except Unsure:
                    tpaths = []
                nxt = "tool.py delete-check --request-code " + " ".join(shlex.quote(str(p)) for p in tpaths) if tpaths else "request codes only for explicit delete paths"
            else:
                nxt = "--code applies only to delete-only commands; request codes only for explicit delete paths or fix non-literal deletes inside the script"
            print(f"next: {nxt}", file=sys.stderr)
        else:
            print(f"next: tool.py delete-check --request-code {' '.join(shlex.quote(a) for a in arguments)}", file=sys.stderr)
        return 1
    for warning in warnings:
        print(f"delete-check: warning: {warning}", file=sys.stderr)
    if code is not None and is_command_mode:
        shell_timeout = _configured_shell_timeout_s()
        try:
            completed = _run_configured_shell_check(cmd, cwd=Path.cwd(), timeout=shell_timeout)
        except subprocess.TimeoutExpired:
            print(f"delete-check: command timed out after {shell_timeout}s", file=sys.stderr)
            return 1
        if completed.returncode != 0:
            return completed.returncode
    print("delete-check: allowed")
    print("code required: no")
    return 0
SHELL_CHECK_TIMEOUT_ENV = "CHAOS_DELETE_SHELL_TIMEOUT_S"
_DEFAULT_SHELL_CHECK_TIMEOUT_S = 60
_MIN_SHELL_CHECK_TIMEOUT_S = 1
_MAX_SHELL_CHECK_TIMEOUT_S = 3600
def _configured_shell_timeout_s() -> int:
    raw = os.environ.get(SHELL_CHECK_TIMEOUT_ENV, "").strip()
    if not raw:
        return _DEFAULT_SHELL_CHECK_TIMEOUT_S
    try:
        value = int(raw)
    except ValueError:
        print(
            f"delete-check: warning: ignoring invalid {SHELL_CHECK_TIMEOUT_ENV}={raw!r}; "
            f"using {_DEFAULT_SHELL_CHECK_TIMEOUT_S}s",
            file=sys.stderr,
        )
        return _DEFAULT_SHELL_CHECK_TIMEOUT_S
    if value < _MIN_SHELL_CHECK_TIMEOUT_S:
        print(
            f"delete-check: warning: ignoring non-positive {SHELL_CHECK_TIMEOUT_ENV}={value}; "
            f"using {_DEFAULT_SHELL_CHECK_TIMEOUT_S}s",
            file=sys.stderr,
        )
        return _DEFAULT_SHELL_CHECK_TIMEOUT_S
    if value > _MAX_SHELL_CHECK_TIMEOUT_S:
        print(
            f"delete-check: warning: clamping {SHELL_CHECK_TIMEOUT_ENV}={value} "
            f"to {_MAX_SHELL_CHECK_TIMEOUT_S}s",
            file=sys.stderr,
        )
        return _MAX_SHELL_CHECK_TIMEOUT_S
    return value
def _run_configured_shell_check(command: str, *, cwd: Path, timeout: int | None = None):
    """User delete-check command. Shell syntax stays in this helper."""
    if timeout is None:
        effective_timeout = _configured_shell_timeout_s()
    elif isinstance(timeout, bool) or not isinstance(timeout, int) or timeout < _MIN_SHELL_CHECK_TIMEOUT_S:
        effective_timeout = _DEFAULT_SHELL_CHECK_TIMEOUT_S
    else:
        effective_timeout = min(_MAX_SHELL_CHECK_TIMEOUT_S, timeout)
    if os.name == "nt" and ("\n" in command or "\r" in command):
        res = subprocess.CompletedProcess([], 0)
        for line in (ln.strip() for ln in command.splitlines() if ln.strip()):
            res = _run_configured_shell_check(line, cwd=cwd, timeout=effective_timeout)
            if res.returncode != 0: return res
        return res
    if any(token in command for token in ("|", "&&", ";", ">", "<", "`", "\n", "\r")):
        return subprocess.run(command, shell=True, cwd=cwd, check=False, timeout=effective_timeout)  # nosec B602
    argv = shlex.split(command, posix=(os.name != "nt"))
    if os.name == "nt": argv = [t[1:-1] if len(t) >= 2 and t[0] == t[-1] and t[0] in ("'", '"') else t for t in argv]
    return subprocess.run(argv, shell=False, cwd=cwd, check=False, timeout=effective_timeout)
if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
