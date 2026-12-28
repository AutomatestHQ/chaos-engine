"""Hosted-assistant bot-compat linter (BOT-01..BOT-09, BOT-12) & safe export adapter (#1302)."""
from __future__ import annotations
import hashlib, json, os, re, secrets, tempfile
from pathlib import Path
from typing import Any
from runtime import client_name_scrub, skill_lint, win_fs
_ALLOWED_TOP_DIRS = frozenset({"scripts", "references", "assets"})
_ASSET_MAP_DIRS = frozenset({"templates", "schemas", "rules", "brand"})
DEFAULT_RESERVED_NAMES = frozenset({"job-search"})
DEFAULT_EXPORT_ALIASES = {"job-search": "job-search-pipeline"}
RESERVED_NAMES_PATH = Path(__file__).resolve().with_name("reserved-names.json")
def load_reserved_names(path: Path | None = None) -> tuple[frozenset[str], dict[str, str]]:
    """Load canonical reserved names and export aliases owned by chaos-engine."""
    cfg = Path(path) if path is not None else RESERVED_NAMES_PATH
    try:
        if _is_link_or_junction(cfg) or not cfg.is_file():
            return DEFAULT_RESERVED_NAMES, dict(DEFAULT_EXPORT_ALIASES)
        doc = json.loads(cfg.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError, TypeError):
        return DEFAULT_RESERVED_NAMES, dict(DEFAULT_EXPORT_ALIASES)
    if not isinstance(doc, dict):
        return DEFAULT_RESERVED_NAMES, dict(DEFAULT_EXPORT_ALIASES)
    raw_res = doc.get("reserved")
    raw_al = doc.get("aliases")
    reserved = frozenset(x.strip() for x in raw_res if isinstance(x, str) and x.strip()) if isinstance(raw_res, list) else DEFAULT_RESERVED_NAMES
    aliases = {k.strip(): v.strip() for k, v in raw_al.items() if isinstance(k, str) and isinstance(v, str) and k.strip() and v.strip()} if isinstance(raw_al, dict) else dict(DEFAULT_EXPORT_ALIASES)
    return reserved, aliases
_SKIP = frozenset({".git", "__pycache__", ".DS_Store", ".pytest_cache", ".chaos-engine-state"})
_EMPTY_SHA256 = hashlib.sha256(b"").hexdigest()
_BAD_END_RE = re.compile(r"(?:,\s*and\.|\band\.|\bor\.|\bwith\.|\bfor\.|\bto\.|,|\.{3})$", re.I)
_BAD_IMP_RE = re.compile(r"^(?:select|create|run|build|check|scan|handle|parse|manage|automate|configure|install|verify|generate|audit|load|export|import|fix|make|write|read|process|find|fetch|query|deploy|test|debug|lint|validate|inspect)\b", re.I)
_BAD_USE_WHEN_IMP_RE = re.compile(r"^use when\s+(?:select|create|run|build|check|scan|handle|parse|manage|automate|configure|install|verify|generate|audit|load|export|import|fix|make|write|read|process|find|fetch|query|deploy|test|debug|lint|validate|inspect|automatest|design judgement:)\b", re.I)
_MUTATE_RE = re.compile(r"\b(?:delete|remove|rm\s+-|publish|send\s+(?:email|message|pr)|post\s+to|deploy|secret|credential|api[-_ ]key)\b", re.I)
_GUARD_RE = re.compile(r"(?:ask\s+(?:the\s+)?(?:owner|first)|explicit\s+(?:yes|approval|confirm)|confirm\s+before|never\s+(?:print|store|commit|publish)\s+(?:secret|token|key|credential|private)|do\s+not\s+(?:delete|send|publish)\s+without)", re.I)
_EXT_LINK_RE = re.compile(r"\[[^\]]*\]\(([^)#\s]+)(?:#[^)\s]*)?(?:\s+[\"'][^\"']*[\"'])?\)")
_CHAOS_URI_RE = re.compile(r"chaos://[a-z0-9._-]+/[^\s)\]`\"'>]+")
_REDIRECT_RE = re.compile(r"(?i)\b(?:moved\s+to|redirect(?:s|ed)?\s+to|alias\s+for|see\s+skill\s+`?[a-z0-9-]+`?\s+instead|pointer\s+to)\b")
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_SAFE_EMAIL_DOMAINS = ("@example.com", "@example.org", "@example.invalid")
_HOME_PATH_RE = re.compile(r"(?:/home/[A-Za-z0-9._-]+/|/Users/[A-Za-z0-9._-]+/|[A-Za-z]:\\Users\\[^\\\s]+\\|/workspace/[A-Za-z0-9._-]+/)")
_SEC_RE = re.compile(r"(?:gh[pousr]_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{20,}|ch(?:p|ci)_[A-Za-z0-9_]{16,}|sk-[A-Za-z0-9_-]{20,}|(?:AKIA|ASIA)[0-9A-Z]{16}|xox[abp]-[A-Za-z0-9-]{10,}|AIza[0-9A-Za-z_-]{30,}|-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----|eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}|\bBearer\s+[A-Za-z0-9._~+/=-]{16,}|https?://[^/\s:@]+:[^/\s@]+@)")
_FALLBACK_RE = re.compile(r"(?i)\b(?:without\s+tool\.py|hookless\s+fallback|if\s+(?:tool\.py|harness)\s+(?:is\s+)?unavailable)\b")
_PARENTS_WALK_RE = re.compile(r"\.parents\[(?:[2-9]|\d{2,})\]")
_FM_SPLIT_RE = re.compile(r"\A(---\r?\n)(.*?)(\r?\n---\r?\n?)(.*)\Z", re.S)
_PRIV_EXTS = frozenset({".md", ".py", ".json", ".txt", ".yaml", ".yml", ".sh", ".ps1", ".toml", ".env", ""})
_MAX_FILES, _WARN_FILES, _MAX_HELPER_BYTES, _MAX_SKILL_MD_BYTES = 100, 80, 102_400, 3584
def _is_link_or_junction(p: Path) -> bool:
    return p.is_symlink() or bool(getattr(p, "is_junction", lambda: False)())
def _iter_skill_files(sdir: Path) -> list[Path]:
    out: list[Path] = []
    for root, dirs, files in os.walk(sdir, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d not in _SKIP and not _is_link_or_junction(Path(root) / d))
        for fn in sorted(files):
            if fn in _SKIP or fn.endswith(".pyc"): continue
            fp = Path(root) / fn
            if not _is_link_or_junction(fp) and fp.is_file(): out.append(fp)
    return out
def _desc_issues(desc: str, raw_desc: str, body: str, *, require_do_not_use: bool = False) -> tuple[list[str], list[str]]:
    errs: list[str] = []; warns: list[str] = []
    if "\n" in raw_desc or "\r" in raw_desc: errs.append("BOT-02: description must be single-line")
    elif not (len(raw_desc) >= 2 and raw_desc[0] == raw_desc[-1] and raw_desc[0] in "\"'"):
        warns.append("BOT-02: description should be single-line quoted scalar")
    if len(desc) > 160: errs.append(f"BOT-02: description length {len(desc)} > 160")
    if _BAD_END_RE.search(desc): errs.append("BOT-02: description ends mid-sentence or with dangling conjunction")
    if _BAD_USE_WHEN_IMP_RE.match(desc):
        errs.append("BOT-02: description ungrammatical after mechanical 'Use when ' prefix")
    elif not desc.casefold().startswith("use when "):
        if _BAD_IMP_RE.match(desc) or re.match(r"^[A-Z][a-z]+(?:\s+[a-z]+){0,3}:\s", desc):
            errs.append("BOT-02: description starts with bare imperative or noun-phrase prefix")
        else:
            warns.append("BOT-02: description does not start with 'Use when '")
    if len(desc) < 40: warns.append("BOT-02: description < 40 chars (low trigger signal)")
    if require_do_not_use and "do not use" not in desc.casefold() and "do not use" not in body.casefold():
        warns.append("BOT-12: missing 'Do NOT use' boundary")
    return errs, warns
def _is_redirect_only_pointer(body: str, vals: dict[str, str]) -> bool:
    if vals.get("deprecated", "").strip().casefold() == "true": return False
    lines = [ln.strip() for ln in body.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    return 0 < len(lines) <= 4 and len(body.encode("utf-8")) <= 600 and bool(_REDIRECT_RE.search(body))
def _link_escapes_skill(sdir: Path, doc_path: Path, target: str) -> bool:
    norm = target.replace("\\", "/")
    low = norm.casefold()
    if low.startswith(("http://", "https://", "mailto:", "tel:", "chaos://", "#")): return False
    if low.startswith(("file://", "/", "//")) or re.match(r"^[A-Za-z]:/", norm): return True
    return not (doc_path.parent / norm).resolve().is_relative_to(sdir)
def lint_bot_compat(
    skill_dir: Path, *, reserved_names: frozenset[str] | set[str] = frozenset(),
    seen_slugs: set[str] | None = None, check_privacy: bool = True,
    overlapping_slugs: frozenset[str] | set[str] = frozenset(),
    allow_asset_remap: bool = False,
) -> dict[str, Any]:
    """Check one skill folder against BOT-01..BOT-09 & BOT-12."""
    sdir = Path(skill_dir).resolve(); smd = sdir / "SKILL.md"
    if not sdir.is_dir() or not smd.is_file() or _is_link_or_junction(smd):
        return {"ok": False, "slug": sdir.name, "path": str(sdir), "errors": ["BOT-03: missing SKILL.md"], "warnings": [], "file_count": 0}
    raw = smd.read_bytes(); text = raw.decode("utf-8", errors="replace")
    vals, raws, body, fm_errs = skill_lint.parse_frontmatter_strict(text)
    errs: list[str] = [f"BOT-01: {e}" for e in fm_errs]; warns: list[str] = []
    slug = vals.get("name", "").strip()
    if not slug or len(slug) > 64 or not skill_lint._SLUG.fullmatch(slug): errs.append(f"BOT-01: invalid slug '{slug}'")
    if slug.casefold() in {n.casefold() for n in reserved_names}: errs.append(f"BOT-01: reserved name collision '{slug}'")
    if seen_slugs is not None:
        if slug.casefold() in seen_slugs: errs.append(f"BOT-01: duplicate slug '{slug}'")
        elif slug: seen_slugs.add(slug.casefold())
    desc = vals.get("description", "").strip()
    if not desc: errs.append("BOT-02: missing description")
    else:
        is_overlap = bool(slug) and slug.casefold() in {n.casefold() for n in overlapping_slugs}
        de, dw = _desc_issues(desc, raws.get("description", ""), body, require_do_not_use=is_overlap); errs.extend(de); warns.extend(dw)
    files = _iter_skill_files(sdir); nfiles = len(files)
    if nfiles > _MAX_FILES: errs.append(f"BOT-03: file count {nfiles} > {_MAX_FILES}")
    elif nfiles > _WARN_FILES: warns.append(f"BOT-03: file count {nfiles} > {_WARN_FILES}")
    if len(raw) > _MAX_SKILL_MD_BYTES: warns.append(f"BOT-03: SKILL.md {len(raw)} B > {_MAX_SKILL_MD_BYTES} B")
    hashes: dict[str, str] = {}
    has_fallback = bool(_FALLBACK_RE.search(body))
    deny = client_name_scrub.load_denylist(sdir) if check_privacy else ()
    for fp in files:
        rel = fp.relative_to(sdir).as_posix()
        data = fp.read_bytes()
        sha = hashlib.sha256(data).hexdigest()
        if rel != "SKILL.md":
            parts = rel.split("/")
            if len(parts) == 1 or (parts[0] not in _ALLOWED_TOP_DIRS and not (allow_asset_remap and parts[0] in _ASSET_MAP_DIRS)):
                errs.append(f"BOT-04: non-canonical helper path '{rel}'")
            if len(data) > _MAX_HELPER_BYTES: warns.append(f"BOT-03: helper '{rel}' {len(data)} B > {_MAX_HELPER_BYTES} B")
            if sha != _EMPTY_SHA256:
                if sha in hashes: errs.append(f"BOT-04: duplicate content at '{rel}' and '{hashes[sha]}'")
                else: hashes[sha] = rel
        elif sha != _EMPTY_SHA256:
            hashes[sha] = rel
        if fp.suffix.lower() == ".md":
            md_txt = body if rel == "SKILL.md" else data.decode("utf-8", errors="replace")
            for tgt in _EXT_LINK_RE.findall(md_txt):
                if _link_escapes_skill(sdir, fp, tgt): errs.append(f"BOT-05: out-of-folder link '{tgt}' in '{rel}'")
            if _CHAOS_URI_RE.search(md_txt) and not has_fallback:
                errs.append(f"BOT-05: chaos:// URI without hookless fallback in '{rel}'")
        if fp.suffix.lower() == ".py" and _PARENTS_WALK_RE.search(data.decode("utf-8", errors="replace")):
            warns.append(f"BOT-09: repo-root parents[] walk in '{rel}'")
        if check_privacy and (fp.suffix.lower() in _PRIV_EXTS or fp.name.startswith(".env")):
            ptxt = data.decode("utf-8", errors="replace")
            for em in _EMAIL_RE.findall(ptxt):
                if not em.casefold().endswith(_SAFE_EMAIL_DOMAINS):
                    errs.append(f"BOT-07: email address in '{rel}'"); break
            if _SEC_RE.search(ptxt): errs.append(f"BOT-07: secret token in '{rel}'")
            if _HOME_PATH_RE.search(ptxt): errs.append(f"BOT-07: machine/home path in '{rel}'")
            if deny:
                for hit in client_name_scrub.findings_in_text(ptxt, deny, surface=rel):
                    errs.append(f"BOT-07: {hit}")
    if "tool.py" in body and not has_fallback: warns.append("BOT-05: references tool.py without hookless fallback")
    if _MUTATE_RE.search(body) and not _GUARD_RE.search(body): errs.append("BOT-06: mutating skill missing inline hookless safety guardrail")
    if _is_redirect_only_pointer(body, vals): errs.append("BOT-08: redirect-only pointer skill (use Absorb->Deprecate->Verify->Remove)")
    return {"ok": not errs, "slug": slug or sdir.name, "path": str(sdir), "errors": errs, "warnings": warns, "file_count": nfiles}
def _canonical_export_rel(rel: str) -> str:
    parts = rel.split("/")
    if rel == "SKILL.md": return "SKILL.md"
    if len(parts) >= 2 and parts[0] in _ALLOWED_TOP_DIRS: return rel
    if len(parts) >= 2 and parts[0] in _ASSET_MAP_DIRS: return f"assets/{rel}"
    return f"references/{rel}"
def _rewrite_frontmatter(text: str, alias: str | None, description_override: str | None) -> str:
    m = _FM_SPLIT_RE.match(text)
    if not m: raise ValueError("cannot rewrite malformed SKILL.md frontmatter")
    open_d, fm, close_d, body = m.groups()
    if alias is not None:
        if len(alias) > 64 or not skill_lint._SLUG.fullmatch(alias): raise ValueError(f"invalid alias '{alias}'")
        fm, n = re.subn(r"(?m)^name:\s*[^\r\n]*", lambda _x: f"name: {alias}", fm, count=1)
        if n != 1: raise ValueError("SKILL.md frontmatter missing 'name:' key")
    if description_override is not None:
        if "\n" in description_override or "\r" in description_override: raise ValueError("description_override must be single-line")
        q = json.dumps(description_override, ensure_ascii=False)
        fm, n = re.subn(r"(?m)^description:\s*(?:[|>][-+]?(?:\r?\n(?:[ \t]+[^\r\n]*|[ \t]*))*|[^\r\n]*)", lambda _x: f"description: {q}", fm, count=1)
        if n != 1: raise ValueError("SKILL.md frontmatter missing 'description:' key")
    return open_d + fm + close_d + body
def export_bot_skill(
    skill_dir: Path, dest_dir: Path, *, source_repo: str, commit_sha: str,
    alias: str | None = None, description_override: str | None = None,
    enforce_lint: bool = True, reserved_names: frozenset[str] | set[str] = frozenset(),
) -> dict[str, Any]:
    """Safely stage & atomically export a bot-ready skill folder with PROVENANCE.json."""
    raw_src, raw_dst = Path(skill_dir), Path(dest_dir)
    if _is_link_or_junction(raw_dst): raise ValueError(f"refusing symlinked/junction dest_dir: {raw_dst}")
    src, dst = raw_src.resolve(), raw_dst.resolve()
    if dst == src or src.is_relative_to(dst) or dst.is_relative_to(src):
        raise ValueError(f"dest_dir {dst} must be disjoint from skill_dir {src}")
    if dst.exists() and not dst.is_dir(): raise ValueError(f"dest_dir exists and is not a directory: {dst}")
    smd = src / "SKILL.md"
    if not smd.is_file() or _is_link_or_junction(smd): raise ValueError(f"missing SKILL.md in {src}")
    if enforce_lint:
        rep = lint_bot_compat(src, reserved_names=set() if alias else reserved_names, allow_asset_remap=True)
        if not rep["ok"]: raise ValueError(f"bot-compat lint failed for {rep['slug']}: {rep['errors'][0]}")
    vals, _, _, _ = skill_lint.parse_frontmatter_strict(smd.read_text(encoding="utf-8", errors="replace"))
    export_slug = alias or vals.get("name", src.name).strip()
    if len(export_slug) > 64 or not skill_lint._SLUG.fullmatch(export_slug): raise ValueError(f"invalid export slug '{export_slug}'")
    files = _iter_skill_files(src)
    files.sort(key=lambda p: (0 if (r := p.relative_to(src).as_posix()) == "SKILL.md" else (1 if r.split("/")[0] in _ALLOWED_TOP_DIRS and "/" in r else 2), r))
    dst.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=f".{dst.name}.stage.", dir=str(dst.parent)))
    emitted: list[dict[str, str]] = []; dropped: list[dict[str, str]] = []; seen_sha: dict[str, str] = {}; seen_dst: set[str] = set()
    try:
        for fp in files:
            rel = fp.relative_to(src).as_posix()
            target_rel = _canonical_export_rel(rel)
            if target_rel.casefold() == "references/provenance.json":
                dropped.append({"src": rel, "reason": "regenerated by export adapter"}); continue
            data = fp.read_bytes()
            if rel == "SKILL.md":
                out_bytes = _rewrite_frontmatter(data.decode("utf-8", errors="replace"), alias, description_override).encode("utf-8")
                (stage / "SKILL.md").write_bytes(out_bytes)
                sha = hashlib.sha256(out_bytes).hexdigest()
                if sha != _EMPTY_SHA256: seen_sha[sha] = "SKILL.md"
                seen_dst.add("skill.md")
                emitted.append({"src": rel, "dst": "SKILL.md", "sha256": sha})
                continue
            if len(data) > _MAX_HELPER_BYTES:
                dropped.append({"src": rel, "reason": f"exceeds {_MAX_HELPER_BYTES} B"}); continue
            sha = hashlib.sha256(data).hexdigest()
            if sha != _EMPTY_SHA256 and sha in seen_sha:
                dropped.append({"src": rel, "reason": f"duplicate of {seen_sha[sha]}"}); continue
            if target_rel.casefold() in seen_dst:
                dropped.append({"src": rel, "reason": f"path collision with {target_rel}"}); continue
            if len(emitted) >= _MAX_FILES - 1:
                dropped.append({"src": rel, "reason": f"exceeds {_MAX_FILES}-file cap"}); continue
            out_path = (stage / target_rel).resolve()
            if not out_path.is_relative_to(stage.resolve()):
                dropped.append({"src": rel, "reason": "path escape blocked"}); continue
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_bytes(data)
            if sha != _EMPTY_SHA256: seen_sha[sha] = target_rel
            seen_dst.add(target_rel.casefold())
            emitted.append({"src": rel, "dst": target_rel, "sha256": sha})
        prov = {"schema": "ce.bot-provenance/v1", "slug": export_slug, "source_repo": source_repo, "commit_sha": commit_sha, "files": emitted, "dropped": dropped}
        prov_path = stage / "references" / "PROVENANCE.json"
        prov_path.parent.mkdir(parents=True, exist_ok=True)
        prov_path.write_text(json.dumps(prov, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        if enforce_lint and (alias is not None or description_override is not None):
            post = lint_bot_compat(stage, reserved_names=reserved_names)
            if not post["ok"]: raise ValueError(f"exported skill failed bot-compat lint: {post['errors'][0]}")
        backup = dst.with_name(f".{dst.name}.bak.{secrets.token_hex(6)}") if dst.exists() else None
        if backup is not None and backup.exists():
            if backup.is_dir(): win_fs.safe_rmtree(backup)
            else: backup.unlink(missing_ok=True)
        if dst.exists(): win_fs.safe_replace(dst, backup)
        try:
            win_fs.safe_replace(stage, dst)
        except BaseException:
            if backup is not None and backup.exists() and not dst.exists(): win_fs.safe_replace(backup, dst)
            raise
        if backup is not None and backup.exists(): win_fs.safe_rmtree(backup)
        return prov
    except BaseException:
        if stage.exists(): win_fs.safe_rmtree(stage)
        raise


def check_store_drift(skill_dir: Path) -> dict[str, Any]:
    """Detect dual canonical/remapped paths, diverged duplicates, leftover .tmp/.stage/.bak & symlinks (BOT-11)."""
    raw_dir = Path(skill_dir)
    if _is_link_or_junction(raw_dir):
        return {"ok": False, "path": str(raw_dir), "duplicates": [], "tmp_files": [], "symlinks": [str(raw_dir)], "error": "symlinked skill_dir"}
    sdir = raw_dir.resolve()
    if not sdir.is_dir():
        return {"ok": False, "path": str(sdir), "duplicates": [], "tmp_files": [], "symlinks": [], "error": "not a directory"}
    symlinks: list[str] = []
    tmp_files: list[str] = []
    rel_map: dict[str, Path] = {}
    for root, dirs, files_in in os.walk(sdir, followlinks=False):
        kept_dirs: list[str] = []
        for d in sorted(dirs):
            if d in _SKIP: continue
            dp = Path(root) / d
            rel_d = dp.relative_to(sdir).as_posix()
            if _is_link_or_junction(dp):
                symlinks.append(rel_d); continue
            if ".stage." in d or ".bak." in d:
                tmp_files.append(rel_d); continue
            kept_dirs.append(d)
        dirs[:] = kept_dirs
        for fn in sorted(files_in):
            if fn in _SKIP or fn.endswith(".pyc"): continue
            fp = Path(root) / fn
            rel_f = fp.relative_to(sdir).as_posix()
            if _is_link_or_junction(fp):
                symlinks.append(rel_f); continue
            if fp.is_file():
                rel_map[rel_f] = fp
    ci_map: dict[str, list[tuple[str, Path]]] = {}
    for rel, fp in sorted(rel_map.items()):
        ci_map.setdefault(rel.casefold(), []).append((rel, fp))
    duplicates: list[dict[str, Any]] = []
    for entries in ci_map.values():
        if len(entries) > 1:
            base_rel, base_fp = entries[0]
            b0 = base_fp.read_bytes()
            for alt_rel, alt_fp in entries[1:]:
                b1 = alt_fp.read_bytes()
                duplicates.append({"legacy_path": alt_rel, "canonical_path": base_rel, "status": "identical" if b0 == b1 else "diverged", "legacy_bytes": len(b1), "canonical_bytes": len(b0)})
    for rel, fp in sorted(rel_map.items()):
        if rel.endswith(".tmp") or ".tmp." in fp.name:
            tmp_files.append(rel)
            continue
        if rel == "SKILL.md":
            continue
        canon = _canonical_export_rel(rel)
        hits = ci_map.get(canon.casefold())
        if canon.casefold() != rel.casefold() and hits:
            canon_rel, canon_fp = hits[0]
            b1, b2 = fp.read_bytes(), canon_fp.read_bytes()
            duplicates.append({
                "legacy_path": rel,
                "canonical_path": canon_rel,
                "status": "identical" if b1 == b2 else "diverged",
                "legacy_bytes": len(b1),
                "canonical_bytes": len(b2),
            })
    return {"ok": not duplicates and not tmp_files and not symlinks, "path": str(sdir), "duplicates": duplicates, "tmp_files": tmp_files, "symlinks": symlinks}
